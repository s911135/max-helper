import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from google import genai
from google.genai import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(BASE_DIR, 'deal_ai_cache.json')
MODELS = ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']
BAN_WORDS = ['指定商品', '暢銷飲品', '特選飲品', '指定飲品', '精選商品', '部分商品']


def _http_get_json(url, timeout=12):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8', errors='ignore'))


def _fetch_rss_items(query, limit=12):
    base = 'https://' + 'news.' + 'google.com' + '/rss/search?q='
    url = base + urllib.parse.quote(query) + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant'
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    items = []
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            root = ET.fromstring(resp.read())
        for it in root.findall('.//item'):
            title = (it.findtext('title') or '').strip()
            if not title or 'Today is my day' in title or '直播' in title:
                continue
            desc = re.sub(r'<[^>]+>', ' ', it.findtext('description') or '')
            desc = re.sub(r'\s+', ' ', desc).strip()
            pub = it.findtext('pubDate') or ''
            ts = int(parsedate_to_datetime(pub).timestamp()) if pub else int(time.time())
            if time.time() - ts <= 86400 * 4:
                items.append({'title': title, 'desc': desc[:160], 'ts': ts})
            if len(items) >= limit:
                break
    except Exception:
        pass
    return items


def fetch_gamefree():
    res = []
    try:
        u1 = 'https://' + 'store-site-backend-static.' + 'ak.' + 'epicgames.com' + '/freeGamesPromotions?locale=zh-Hant&country=TW&allowCountries=TW'
        data = _http_get_json(u1)
        games = data.get('data', {}).get('Catalog', {}).get('searchStore', {}).get('elements', [])
        for g in games:
            promos = (g.get('promotions') or {}).get('promotionalOffers') or []
            price_info = g.get('price', {}).get('totalPrice', {})
            if promos and price_info.get('discountPrice') == 0 and price_info.get('originalPrice', 0) > 0:
                slug = g.get('productSlug') or g.get('urlSlug') or ''
                if not slug and g.get('catalogNs', {}).get('mappings'):
                    slug = g['catalogNs']['mappings'][0].get('pageSlug', '')
                link = ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/p/' + slug) if slug else ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/free-games')
                res.append({'category': 'gamefree', 'store': 'Epic Games', 'title': g.get('title', ''), 'unit_price': '$0 / 永久領取', 'tip': '官方限時免費入庫', 'tags': ['限免', 'PC'], 'is_low': True, 'link': link})
    except Exception:
        pass
    try:
        u2 = 'https://' + 'store.' + 'steampowered.com' + '/api/featuredcategories?cc=tw&l=tchinese'
        sdata = _http_get_json(u2)
        for sp in sdata.get('specials', {}).get('items', []):
            if sp.get('discount_percent') == 100 and sp.get('original_price', 0) > 0:
                appid = str(sp.get('id', ''))
                link = 'https://' + 'store.' + 'steampowered.com' + '/app/' + appid + '/'
                res.append({'category': 'gamefree', 'store': 'Steam', 'title': sp.get('name', ''), 'unit_price': '$0 / 永久領取', 'tip': 'Steam 官方 100% 折扣', 'tags': ['限免', 'PC'], 'is_low': True, 'link': link})
    except Exception:
        pass
    try:
        u3 = 'https://' + 'itunes.' + 'apple.com' + '/search?term=限時免費&country=tw&entity=software&limit=10'
        adata = _http_get_json(u3)
        for app in adata.get('results', []):
            turl = app.get('trackViewUrl', '')
            if app.get('price') == 0 and ('apps.' + 'apple.com') in turl:
                res.append({'category': 'gamefree', 'store': 'App Store', 'title': app.get('trackName', ''), 'unit_price': '$0 / 限免下載', 'tip': 'iOS 官方商店限時免費', 'tags': ['限免', 'iOS'], 'is_low': True, 'link': turl})
    except Exception:
        pass
    return res[:8]
def _collect_raw_deals():
    queries = [
        '全聯 買一送一 OR 5折 when:3d',
        '家樂福 大潤發 好市多 買一送一 when:3d',
        '7-11 全家 咖啡 買一送一 when:2d',
        '萊爾富 OK超商 買一送一 when:3d',
        '星巴克 85度C 路易莎 買一送一 when:3d',
        '免費兌換 0元 免費送 優惠 when:2d',
        'Uber Eats foodpanda 優惠碼 折抵 when:3d',
        '台中 苗栗 彰化 優惠 折扣 when:3d'
    ]
    seen, pool = set(), []
    for q in queries:
        for it in _fetch_rss_items(q, limit=6):
            key = re.sub(r'\W+', '', it['title'])[:18]
            if key and key not in seen:
                seen.add(key)
                pool.append(it)
    pool.sort(key=lambda x: -x['ts'])
    return pool[:28]


def _extract_with_gemini(raw_list, api_key):
    if not raw_list or not api_key:
        return []
    client = genai.Client(api_key=api_key, http_options={'timeout': 60})
    lines = [f"{i+1}. {x['title']} | {x['desc']}" for i, x in enumerate(raw_list)]
    prompt = (
        "你是台灣精算省錢專家。請從以下新聞摘要中，嚴格篩選出符合門檻的真實優惠，回傳 JSON 陣列。\n"
        "分類(category)僅限: px(量販5折/買一送一), cvs(超商5折/買一送一), free($0免費好康), delivery(外送實付<=6折且台中可用), local(地區/連鎖生活折扣)。\n"
        "嚴格規則:\n"
        "1. store: 品牌簡稱(全聯/家樂福/7-11/全家/星巴克等)，local填純縣市簡稱(如台中/苗栗)。\n"
        "2. title: 真實具體商品或活動名(<=22字)，嚴禁輸出「指定商品」「暢銷飲品」「特選飲品」等模糊詞，無具體品名直接捨棄。\n"
        "3. unit_price: 必算最小單位均價(如 '$22.5 / 杯' 或 '$88 / 串')。若原文未寫原價，請依台灣市售常見定價反推計算；除 free 外嚴禁出現 $0！無法估算直接捨棄。\n"
        "4. tip: 省錢搭配攻略(支付工具/優惠碼/門檻，<=24字)；delivery 僅寫優惠碼與門檻。\n"
        "5. 排除5折起、抽獎、加價購、付費會員訂閱(Uber One/pandapro)。\n"
        "資料:\n" + "\n".join(lines)
    )
    cfg = types.GenerateContentConfig(response_mime_type='application/json')
    for idx, model_name in enumerate(MODELS):
        try:
            resp = client.models.generate_content(model=model_name, contents=prompt, config=cfg)
            data = json.loads(resp.text or '[]')
            if isinstance(data, list):
                return data
        except Exception as e:
            if '503' in str(e) and idx == len(MODELS) - 1:
                time.sleep(4)
    return []


def _sanitize_deals(items, history):
    valid_cats = {'px', 'cvs', 'free', 'delivery', 'local'}
    cleaned, seen_titles = [], set()
    for d in items:
        if not isinstance(d, dict):
            continue
        cat = str(d.get('category', '')).strip()
        store = str(d.get('store', '')).strip()[:10]
        title = str(d.get('title', '')).strip()[:28]
        uprice = str(d.get('unit_price', '')).strip()[:20]
        tip = str(d.get('tip', '')).strip()[:32]
        if cat not in valid_cats or not store or not title or not uprice:
            continue
        if any(bw in title or bw in uprice for bw in BAN_WORDS):
            continue
        nums = re.findall(r'\d+(?:\.\d+)?', uprice)
        if not nums:
            continue
        val = float(nums[0])
        if cat != 'free' and val <= 0:
            continue
        if cat == 'free' and val > 0:
            continue
        tkey = f"{store}_{title[:12]}"
        if tkey in seen_titles:
            continue
        seen_titles.add(tkey)
        is_low = False
        if val > 0:
            prev = history.get(tkey)
            if prev is None or val <= float(prev):
                is_low = True
                history[tkey] = val
        cleaned.append({'category': cat, 'store': store, 'title': title, 'unit_price': uprice, 'tip': tip or '依門市公告為準', 'tags': [cat], 'is_low': is_low})
    return cleaned


def fetch_deals(history, cfg):
    api_key = (cfg or {}).get('gemini_api_key', '').strip()
    gamefree_list = fetch_gamefree()
    raw_pool = _collect_raw_deals()
    ai_deals = _extract_with_gemini(raw_pool, api_key)
    regular_list = _sanitize_deals(ai_deals, history)
    return regular_list + gamefree_list
