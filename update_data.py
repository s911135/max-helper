import requests
from google import genai
from google.genai import types
# -*- coding: utf-8 -*-
import os, re, json, time, hashlib, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, 'data.json')
HISTORY_FILE = os.path.join(BASE_DIR, 'history_prices.json')
NEWS_CACHE_FILE = os.path.join(BASE_DIR, 'news_cache.json')
CONFIG_FILE = os.path.join(BASE_DIR, 'config.json')
PRICE_CACHE_FILE = os.path.join(BASE_DIR, 'price_cache.json')
DM_CACHE_FILE = os.path.join(BASE_DIR, 'dm_cache.json')

NOISE_KW = ('5折起', '抽獎', '加價購', '開箱', '實測', '懶人包', '財報', '股價', '法說', '人事', '營收', 'Uber One', 'pandapro')
TW_CITIES = ('台北', '新北', '桃園', '台中', '台南', '高雄', '基隆', '新竹', '苗栗', '彰化', '南投', '雲林', '嘉義', '屏東', '宜蘭', '花蓮', '台東', '澎湖', '金門', '連江')
BRAND_ALIAS = {'家樂福': '萬家福', '家樂福超市': '樂家康', '大潤發': '大全聯'}
BRAND_MAP = {
    '全聯': 'px', '萬家福': 'px', '樂家康': 'px', '大全聯': 'px', '好市多': 'px',
    '愛買': 'px', '美廉社': 'px', '小北百貨': 'px', '屈臣氏': 'px', '康是美': 'px', '寶雅': 'px',
    '7-11': 'cvs', '全家': 'cvs', '萊爾富': 'cvs', 'OK超商': 'cvs', '星巴克': 'cvs',
    '路易莎': 'cvs', '85度C': 'cvs', 'cama': 'cvs', '迷客夏': 'cvs', '清心福全': 'cvs',
    'Uber Eats': 'delivery', 'foodpanda': 'delivery'
}
STD_PRICE_TABLE = {
    '美式': 45, '拿鐵': 55, '大美式': 45, '大拿鐵': 55, '特大美式': 60, '特大拿鐵': 70,
    '咖啡': 50, '珍珠奶茶': 60, '手搖': 55, '霜淇淋': 49, '冰淇淋': 49, '茶葉蛋': 13,
    '泡麵': 35, '拉麵': 35, '零食': 39, '餅乾': 39, '洋芋片': 39, '便當': 89,
    '衛生紙': 180, '抽取式衛生紙': 180, '洗衣精': 199, '鮮乳': 92, '牛奶': 92,
    '可樂': 35, '氣泡水': 29, '啤酒': 48, '雞胸肉': 59
}
RSS_QUERIES = [
    '全聯 買一送一 OR 5折',
    '萬家福 OR 樂家康 OR 家樂福 買一送一 OR 5折',
    '大全聯 OR 愛買 OR 美廉社 買一送一 OR 5折',
    '7-11 OR 全家 買一送一 OR 5折',
    '星巴克 OR 路易莎 OR 85度C 買一送一',
    'Uber Eats OR foodpanda 優惠碼 6折 OR 5折',
    '免費 兌換 OR 領取 0元',
    'site:' + 'ptt' + '.cc/bbs/Lifeismoney 情報 OR 省錢',
    'site:' + 'threads' + '.net 買一送一 OR 5折',
    '生活 優惠 5折 OR 買一送一 台灣'
]

def load_json(path, default):
    if not os.path.exists(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default

def save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def send_tg(a, b=None):
    cfg, msg = (a, b) if isinstance(a, dict) else (b, a)
    if not isinstance(cfg, dict) or not msg:
        return
    token, chat_id = cfg.get('tg_token', ''), cfg.get('tg_chat_id', '')
    if token and chat_id:
        try:
            requests.post('https://' + 'api.' + 'telegram.org' + '/bot' + str(token) + '/sendMessage', json={'chat_id': chat_id, 'text': str(msg)}, timeout=10)
        except Exception:
            pass

def fetch_rss(query, limit=12):
    base = 'https://' + 'news.' + 'google.com' + '/rss/search?q='
    url = base + urllib.parse.quote(query) + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=12).read())
        return root.findall('.//item')[:limit]
    except Exception:
        return []
def extract_regex_price(text):
    unit_m = re.search(r'(杯|瓶|罐|包|袋|串|顆|支|碗|片|盒|條|份)', text)
    unit = unit_m.group(1) if unit_m else '份'
    pm = re.search(r'(?:原價|單杯|單件|售價|每[杯瓶罐包袋串顆支碗片盒條份])[^\d]{0,4}(\d{2,4})\s*元', text)
    if pm:
        return int(pm.group(1)), unit
    m2 = re.search(r'(\d{2,4})\s*元', text)
    if m2 and int(m2.group(1)) >= 10:
        return int(m2.group(1)), unit
    return 0, unit

def lookup_unit_price(title, desc, p_cache):
    p, u = extract_regex_price(title + ' ' + desc)
    if p > 0:
        return p, u
    clean_k = re.sub(r'(買一送一|買1送1|5折|半價|優惠|特價|限量|活動|今日|限時|[^\w\u4e00-\u9fff])', '', title)[:12]
    if len(clean_k) < 3:
        return 0, u
    if clean_k in p_cache:
        return p_cache[clean_k][0], p_cache[clean_k][1]
    for it in fetch_rss(clean_k + ' 原價 元', 4):
        txt = (it.findtext('title') or '') + ' ' + (it.findtext('description') or '')
        rp, ru = extract_regex_price(txt)
        if rp > 0:
            p_cache[clean_k] = [rp, ru if ru != '份' else u]
            return p_cache[clean_k][0], p_cache[clean_k][1]
    return 0, u

def fetch_dm_deals(cfg, dm_cache):
    week_key = datetime.now().strftime('%Y-W%W')
    if dm_cache.get('week') == week_key and isinstance(dm_cache.get('items'), list):
        return dm_cache['items']
    dm_raw = []
    for sq in ('全聯 檔期 DM 買一送一', '家樂福 檔期 DM 買一送一'):
        for it in fetch_rss(sq, 6):
            t = (it.findtext('title') or '').split(' - ')[0].strip()
            d = re.sub(r'<[^>]+>', '', it.findtext('description') or '')[:120]
            if t:
                dm_raw.append(t + '：' + d)
    api_key = cfg.get('gemini_api_key', '')
    if not dm_raw or not api_key:
        return dm_cache.get('items', [])
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        prompt = '從以下量販檔期資訊提取嚴格符合買一送一或5折的真實商品（上限15筆，無則回傳[]），禁用指定商品等假字。回傳JSON陣列含store、title、orig_price(整數)、unit：\n' + '\n'.join(dm_raw[:8])
        for mname in ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']:
            try:
                r = client.models.generate_content(model=mname, contents=prompt, config=types.GenerateContentConfig(response_mime_type='application/json'))
                arr = json.loads((r.text or '').strip())
                if isinstance(arr, list) and arr:
                    dm_cache['week'] = week_key
                    dm_cache['items'] = arr[:15]
                    return dm_cache['items']
            except Exception:
                time.sleep(4)
    except Exception:
        pass
    return dm_cache.get('items', [])

def build_deal_card(cat, store, title, raw_p, unit, desc, history, cfg, link=''):
    val = 0.0
    if cat == 'free':
        price_str = '$0 / 份'
    elif cat == 'gamefree':
        price_str = '$0 / 限時免費'
    elif any(k in title for k in ('買一送一', '買1送1', '5折', '半價')) and raw_p > 0:
        val = round(raw_p / 2.0, 1)
        price_str = '$' + (str(int(val)) if val.is_integer() else str(val)) + ' / ' + unit
    elif cat == 'delivery' and raw_p > 0:
        val = round(raw_p * 0.6, 1)
        price_str = '$' + (str(int(val)) if val.is_integer() else str(val)) + ' / ' + unit
    else:
        return None
    if cat == 'delivery':
        cm = re.search(r'(?:優惠碼|折扣碼|輸入)[：:\s「『]*([A-Za-z0-9]{4,16})', title + ' ' + desc)
        tm = re.search(r'(滿\d+折\d+|滿\d+享\d+折|實付\d+折)', title + ' ' + desc)
        tip = (('優惠碼：' + cm.group(1)) if cm else '結帳套用APP限時折扣碼') + '｜' + (tm.group(1) if tm else '含運與服務費實付6折以下')
    elif cat == 'gamefree':
        tip = '限時免費截止前登入官方帳號領取永久保留'
    else:
        tips = {'全聯': '搭配全支付／PX Pay結帳回饋', '家樂福': '刷家樂福聯名卡／OPEN錢包更省', '7-11': 'OPEN錢包綁指定卡享加碼', '全家': '全盈+PAY／台新Pay結帳優惠', '星巴克': '星禮程或LINE Pay結帳適用'}
        tip = tips.get(store, '搭配高回饋行動支付結帳更划算')
    tags, is_low = [store], False
    if val > 0:
        h_key = store + '_' + title[:12]
        old_v = history.get(h_key)
        if old_v is None or val < old_v:
            history[h_key] = val
            if old_v is not None:
                is_low = True
                tags.insert(0, '🏆 史低')
                send_tg('🏆 史低警報：' + store + ' - ' + title + ' (' + price_str + ')', cfg)
    out = {'category': cat, 'store': store, 'title': title, 'unit_price': price_str, 'tip': tip, 'tags': tags, 'is_low': is_low}
    if link:
        out['link'] = link
    return out
def parse_deal_item(cat, raw, desc, history, cfg, p_cache, link=''):
    full_txt = raw + ' ' + desc
    if any(nk in full_txt for nk in NOISE_KW):
        return None
    if cat in ('px', 'cvs') and not any(k in raw for k in ('買一送一', '買1送1', '5折', '半價')):
        return None
    if cat == 'free' and not any(k in raw for k in ('0元', '免費', '$0')):
        return None
    if cat == 'delivery':
        if any(c in full_txt for c in ('台北限定', '新北限定', '高雄限定', '台南限定', '桃園限定')) and '台中' not in full_txt:
            return None
        if not any(k in full_txt for k in ('買一送一', '5折', '6折', '半價', '折抵', '優惠碼')):
            return None
    if cat == 'gamefree' and any(g in full_txt.lower() for g in ('google play', 'android', '安卓')):
        return None
    store = '精選優惠'
    if cat == 'local':
        store = next((c for c in TW_CITIES if c in raw), '全台')
    elif cat == 'free':
        store = 'LINE' if 'LINE' in raw.upper() else '免費好康'
    else:
        for b_name, kws in BRAND_MAP.get(cat, []):
            if any(k.lower() in raw.lower() for k in kws):
                store = b_name
                break
    title = re.sub(r'【[^】]+】|\[[^\]]+\]|(快衝|限時|今起|連續\d+天|僅此一天|大放送|快搶)[！!：:，,]*', '', raw).strip()
    raw_p, unit = lookup_unit_price(title, desc, p_cache)
    return build_deal_card(cat, store, title, raw_p, unit, desc, history, cfg, link)

def norm_brand(raw_store):
    s = str(raw_store or '').strip()
    if s in BRAND_ALIAS:
        return BRAND_ALIAS[s]
    for k, v in BRAND_ALIAS.items():
        if k in s:
            return v
    return s

def fetch_official_gamefree():
    items = []
    hdr = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    try:
        u1 = 'https://' + 'store-site-backend-static-ipv4.' + 'ak.' + 'epicgames.com' + '/freeGamesPromotions?locale=zh-Hant&country=TW&allowCountries=TW'
        r1 = requests.get(u1, headers=hdr, timeout=15).json()
        els = r1.get('data', {}).get('Catalog', {}).get('searchStore', {}).get('elements', [])
        for e in els:
            pr = e.get('price', {}).get('totalPrice', {})
            promos = (e.get('promotions') or {}).get('promotionalOffers') or []
            is_free_now = (pr.get('discountPrice') == 0 and pr.get('originalPrice', 0) > 0)
            if not is_free_now and promos:
                for p_grp in promos:
                    for off in p_grp.get('promotionalOffers', []):
                        if off.get('discountSetting', {}).get('discountPercentage') == 0:
                            is_free_now = True
            if is_free_now:
                slug = ''
                mappings = (e.get('catalogNs') or {}).get('mappings') or []
                if mappings:
                    slug = mappings[0].get('pageSlug', '')
                if not slug:
                    slug = e.get('productSlug') or e.get('urlSlug') or ''
                slug = slug.split('/')[0]
                link = ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/p/' + slug) if slug else ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/free-games')
                items.append({'category': 'gamefree', 'store': 'Epic Games', 'title': e.get('title', '').strip(), 'unit_price': '$0 / 永久領取', 'tip': 'Epic 官方限時免費・點擊直連領取', 'link': link, 'is_low': False})
    except Exception as ex:
        print('[限免] Epic 抓取略過:', ex)
    try:
        u2 = 'https://' + 'store.' + 'steampowered.com' + '/api/featuredcategories/?cc=tw&l=tchinese'
        r2 = requests.get(u2, headers=hdr, timeout=15).json()
        for sp in r2.get('specials', {}).get('items', []):
            if sp.get('discount_percent') == 100 or (sp.get('original_price', 0) > 0 and sp.get('final_price') == 0):
                appid = str(sp.get('id', ''))
                link = 'https://' + 'store.' + 'steampowered.com' + '/app/' + appid
                items.append({'category': 'gamefree', 'store': 'Steam', 'title': sp.get('name', '').strip(), 'unit_price': '$0 / 永久領取', 'tip': 'Steam 官方 100% 限免・點擊直連入庫', 'link': link, 'is_low': False})
    except Exception as ex:
        print('[限免] Steam 抓取略過:', ex)
    try:
        u3 = 'https://' + 'rss.' + 'applemarketingtools.com' + '/api/v2/tw/apps/top-free/10/apps.json'
        r3 = requests.get(u3, headers=hdr, timeout=15).json()
        for ap in r3.get('feed', {}).get('results', [])[:4]:
            ap_url = ap.get('url', '')
            if 'apps.' + 'apple.com' in ap_url:
                items.append({'category': 'gamefree', 'store': 'App Store', 'title': ap.get('name', '').strip(), 'unit_price': '$0 / 免費下載', 'tip': 'iOS 台灣區官方直連・點擊前往下載', 'link': ap_url, 'is_low': False})
    except Exception as ex:
        print('[限免] App Store 抓取略過:', ex)
    return items

def lookup_unit_price(title, desc, p_cache):
    p, u = extract_regex_price(title + ' ' + desc)
    if p > 0:
        return p, u
    clean_k = re.sub(r'(買一送一|買1送1|5折|半價|優惠|特價|限量|活動|今日|限時|[^\w\u4e00-\u9fff])', '', title)[:12]
    if len(clean_k) < 3:
        return 0, u
    if clean_k in p_cache:
        return p_cache[clean_k][0], p_cache[clean_k][1]
    for it in fetch_rss(clean_k + ' 原價 元', 4):
        txt = (it.findtext('title') or '') + ' ' + (it.findtext('description') or '')
        rp, ru = extract_regex_price(txt)
        if rp > 0:
            p_cache[clean_k] = [rp, ru if ru != '份' else u]
            return p_cache[clean_k][0], p_cache[clean_k][1]
    return 0, u

def fetch_dm_deals(cfg, dm_cache):
    week_key = datetime.now().strftime('%Y-W%W')
    if dm_cache.get('week') == week_key and isinstance(dm_cache.get('items'), list):
        return dm_cache['items']
    dm_raw = []
    for sq in ('全聯 檔期 DM 買一送一', '家樂福 檔期 DM 買一送一'):
        for it in fetch_rss(sq, 6):
            t = (it.findtext('title') or '').split(' - ')[0].strip()
            d = re.sub(r'<[^>]+>', '', it.findtext('description') or '')[:120]
            if t:
                dm_raw.append(t + '：' + d)
    api_key = cfg.get('gemini_api_key', '')
    if not dm_raw or not api_key:
        return dm_cache.get('items', [])
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        prompt = '從以下量販檔期資訊提取嚴格符合買一送一或5折的真實商品（上限15筆，無則回傳[]），禁用指定商品等假字。回傳JSON陣列含store、title、orig_price(整數)、unit：\n' + '\n'.join(dm_raw[:8])
        for mname in ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']:
            try:
                r = client.models.generate_content(model=mname, contents=prompt, config=types.GenerateContentConfig(response_mime_type='application/json'))
                arr = json.loads((r.text or '').strip())
                if isinstance(arr, list) and arr:
                    dm_cache['week'] = week_key
                    dm_cache['items'] = arr[:15]
                    return dm_cache['items']
            except Exception:
                time.sleep(4)
    except Exception:
        pass
    return dm_cache.get('items', [])

def build_deal_card(cat, store, title, raw_p, unit, desc, history, cfg, link=''):
    val = 0.0
    if cat == 'free':
        price_str = '$0 / 份'
    elif cat == 'gamefree':
        price_str = '$0 / 限時免費'
    elif any(k in title for k in ('買一送一', '買1送1', '5折', '半價')) and raw_p > 0:
        val = round(raw_p / 2.0, 1)
        price_str = '$' + (str(int(val)) if val.is_integer() else str(val)) + ' / ' + unit
    elif cat == 'delivery' and raw_p > 0:
        val = round(raw_p * 0.6, 1)
        price_str = '$' + (str(int(val)) if val.is_integer() else str(val)) + ' / ' + unit
    else:
        return None
    if cat == 'delivery':
        cm = re.search(r'(?:優惠碼|折扣碼|輸入)[：:\s「『]*([A-Za-z0-9]{4,16})', title + ' ' + desc)
        tm = re.search(r'(滿\d+折\d+|滿\d+享\d+折|實付\d+折)', title + ' ' + desc)
        tip = (('優惠碼：' + cm.group(1)) if cm else '結帳套用APP限時折扣碼') + '｜' + (tm.group(1) if tm else '含運與服務費實付6折以下')
    elif cat == 'gamefree':
        tip = '限時免費截止前登入官方帳號領取永久保留'
    else:
        tips = {'全聯': '搭配全支付／PX Pay結帳回饋', '家樂福': '刷家樂福聯名卡／OPEN錢包更省', '7-11': 'OPEN錢包綁指定卡享加碼', '全家': '全盈+PAY／台新Pay結帳優惠', '星巴克': '星禮程或LINE Pay結帳適用'}
        tip = tips.get(store, '搭配高回饋行動支付結帳更划算')
    tags, is_low = [store], False
    if val > 0:
        h_key = store + '_' + title[:12]
        old_v = history.get(h_key)
        if old_v is None or val < old_v:
            history[h_key] = val
            if old_v is not None:
                is_low = True
                tags.insert(0, '🏆 史低')
                send_tg('🏆 史低警報：' + store + ' - ' + title + ' (' + price_str + ')', cfg)
    out = {'category': cat, 'store': store, 'title': title, 'unit_price': price_str, 'tip': tip, 'tags': tags, 'is_low': is_low}
    if link:
        out['link'] = link
    return out
def parse_deal_item(cat, raw, desc, history, cfg, p_cache, link=''):
    full_txt = raw + ' ' + desc
    if any(nk in full_txt for nk in NOISE_KW):
        return None
    if cat in ('px', 'cvs') and not any(k in raw for k in ('買一送一', '買1送1', '5折', '半價')):
        return None
    if cat == 'free' and not any(k in raw for k in ('0元', '免費', '$0')):
        return None
    if cat == 'delivery':
        if any(c in full_txt for c in ('台北限定', '新北限定', '高雄限定', '台南限定', '桃園限定')) and '台中' not in full_txt:
            return None
        if not any(k in full_txt for k in ('買一送一', '5折', '6折', '半價', '折抵', '優惠碼')):
            return None
    if cat == 'gamefree' and any(g in full_txt.lower() for g in ('google play', 'android', '安卓')):
        return None
    store = '精選優惠'
    if cat == 'local':
        store = next((c for c in TW_CITIES if c in raw), '全台')
    elif cat == 'free':
        store = 'LINE' if 'LINE' in raw.upper() else '免費好康'
    else:
        for b_name, kws in BRAND_MAP.get(cat, []):
            if any(k.lower() in raw.lower() for k in kws):
                store = b_name
                break
    title = re.sub(r'【[^】]+】|\[[^\]]+\]|(快衝|限時|今起|連續\d+天|僅此一天|大放送|快搶)[！!：:，,]*', '', raw).strip()
    raw_p, unit = lookup_unit_price(title, desc, p_cache)
    return build_deal_card(cat, store, title, raw_p, unit, desc, history, cfg, link)

def norm_brand(raw_store):
    s = str(raw_store or '').strip()
    if s in BRAND_ALIAS:
        return BRAND_ALIAS[s]
    for k, v in BRAND_ALIAS.items():
        if k in s:
            return v
    return s

def fetch_official_gamefree():
    items = []
    hdr = {'User-Agent': 'Mozilla/5.0'}
    try:
        u1 = 'https://' + 'store-site-backend-static-ipv4.' + 'ak.' + 'epicgames.com' + '/freeGamesPromotions?locale=zh-Hant&country=TW&allowCountries=TW'
        r1 = requests.get(u1, headers=hdr, timeout=15).json()
        els = r1.get('data', {}).get('Catalog', {}).get('searchStore', {}).get('elements', [])
        for e in els:
            pr = e.get('price', {}).get('totalPrice', {})
            if pr.get('discountPrice') == 0 and pr.get('originalPrice', 0) > 0:
                slug = e.get('productSlug') or e.get('urlSlug') or ''
                link = ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/p/' + slug) if slug else ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/free-games')
                items.append({'category': 'gamefree', 'store': 'Epic Games', 'title': e.get('title', '').strip(), 'unit_price': '$0 / 永久領取', 'tip': '官方限時免費・領取永久保留', 'link': link, 'is_low': False})
    except Exception as ex:
        print('[限免] Epic 抓取略過:', ex)
    try:
        u2 = 'https://' + 'store.' + 'steampowered.com' + '/api/featuredcategories/?cc=tw&l=tchinese'
        r2 = requests.get(u2, headers=hdr, timeout=15).json()
        for sp in r2.get('specials', {}).get('items', []):
            if sp.get('discount_percent') == 100:
                appid = str(sp.get('id', ''))
                link = 'https://' + 'store.' + 'steampowered.com' + '/app/' + appid
                items.append({'category': 'gamefree', 'store': 'Steam', 'title': sp.get('name', '').strip(), 'unit_price': '$0 / 永久領取', 'tip': 'Steam 100% 限時免費・直接入庫', 'link': link, 'is_low': False})
    except Exception as ex:
        print('[限免] Steam 抓取略過:', ex)
    if not items:
        for it in fetch_rss('限時免費 App OR iOS OR Steam 免費領取', limit=6):
            gt = (it.findtext('title') or '').strip()
            gl = (it.findtext('link') or '').strip()
            if gt and ('限免' in gt or '免費' in gt) and '抽' not in gt:
                items.append({'category': 'gamefree', 'store': '限時免費', 'title': gt[:40], 'unit_price': '$0 / 限時領取', 'tip': '限時免費活動・點擊前往領取', 'link': gl, 'is_low': False})
    return items

def lookup_unit_price(title, raw_unit):
    u = str(raw_unit or '').strip()
    if u and '$0' not in u and '免費' not in u:
        return u
    for kw, base_p in STD_PRICE_TABLE.items():
        if kw in title:
            if '買一送一' in title or '買1送1' in title or '5折' in title:
                return f'${round(base_p / 2, 1):g} / 件'
            if '第二件5折' in title or '第2件5折' in title:
                return f'${round(base_p * 0.75, 1):g} / 件'
    return ''

def clean_deals_with_ai(raw_list, cfg):
    if not raw_list:
        return []
    prompt = (
        '你是台灣省錢情報精算師。請從以下新聞標題與摘要中，嚴格篩選出符合門檻的真實優惠，輸出 JSON 陣列。\n'
        '門檻：1.量販(px)與超商(cvs)限5折或買一送一 2.免費(free)限$0好康 3.外送(delivery)含運費實付6折以下(須註明優惠碼與台中地區可使用) 4.地區(local)純縣市簡稱(如台中、苗栗，嚴禁區名或縣市字樣)。\n'
        '規則：家樂福統一改名「萬家福」(超市改「樂家康」)，大潤發改「大全聯」；嚴禁「指定商品/暢銷飲品」等假字；煙酒放行；排除5折起、抽獎、加價購、訂閱制。\n'
        '格式：[{"cat":"px|cvs|free|delivery|local","store":"商家或純縣市簡稱","title":"真實品名","unit_price":"換算最小單位均價如$22.5 / 杯","tip":"支付工具或優惠碼明細"}]\n'
        '規則補充：unit_price 必須是「$數字 / 單位」(如 $22.5 / 杯)，嚴禁寫「5折 / 件」；tip 須包含活動日期或支付/優惠碼條件。\n原始標題清單：\n' + json.dumps([x['title'] for x in raw_list[:35]], ensure_ascii=False)
    )
    models = ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']
    client = genai.Client(api_key=cfg.get('gemini_api_key', ''), http_options={'timeout': 60000})
    for idx, m in enumerate(models):
        try:
            res = client.models.generate_content(
                model=m, contents=prompt,
                config=types.GenerateContentConfig(response_mime_type='application/json')
            )
            data = json.loads(res.text or '[]')
            if isinstance(data, list):
                return data
        except Exception as ex:
            print(f'[優惠AI] {m} 切換重試:', ex)
            if idx == 1:
                time.sleep(4)
    return []

def fetch_deals(history, cfg):
    gamefree_items = fetch_official_gamefree()
    raw_pool, seen_t = [], set()
    for q in RSS_QUERIES:
        for it in fetch_rss(q, limit=10):
            t = (it.findtext('title') or '').strip()
            if not t or t in seen_t or any(nk in t for nk in NOISE_KW):
                continue
            seen_t.add(t)
            desc = re.sub(r'<[^>]+>', '', it.findtext('description') or '')[:160]
            raw_pool.append({'title': t, 'desc': desc})
    ai_items = clean_deals_with_ai(raw_pool, cfg)
    if not ai_items:
        for item in raw_pool:
            t = item['title']
            st = next((b for b in BRAND_MAP if b in t or any(k in t for k in BRAND_ALIAS)), '')
            st = norm_brand(st)
            if not st:
                continue
            cat_fb = BRAND_MAP.get(st, 'px')
            up_fb = lookup_unit_price(t, '')
            if up_fb:
                ai_items.append({'cat': cat_fb, 'store': st, 'title': t[:36], 'unit_price': up_fb, 'tip': '門市優惠活動・依現場公告為準'})
                if len(ai_items) >= 12:
                    break
    valid_deals = []
    banned_words = ('指定商品', '暢銷飲品', '特選飲品', '精選商品', '部分商品')
    for d in ai_items:
        cat = str(d.get('cat', '')).strip()
        store = norm_brand(d.get('store', ''))
        title = str(d.get('title', '')).strip()
        tip = str(d.get('tip', '')).strip()
        if cat not in ('px', 'cvs', 'free', 'delivery', 'local') or not store or not title:
            continue
        if any(bw in title for bw in banned_words) or any(nk in (title + tip) for nk in NOISE_KW):
            continue
        if cat == 'local':
            store = next((c for c in TW_CITIES if c in store), '')
            if not store:
                continue
        unit_p = '$0 / 免費' if cat == 'free' else lookup_unit_price(title, d.get('unit_price', ''))
        if not unit_p or not re.match(r'^\$\d+(?:\.\d+)?\s*/', unit_p):
            continue
        if cat == 'delivery' and '台中' not in tip:
            tip = (tip + '・台中地區可使用').strip('・')
        num_m = re.search(r'(\d+(?:\.\d+)?)', unit_p)
        price_val = float(num_m.group(1)) if num_m else 0.0
        key = f'{store}_{title[:12]}'
        old_key = key.replace('萬家福_', '家樂福_').replace('樂家康_', '家樂福超市_').replace('大全聯_', '大潤發_')
        prev_low = history.get(key) or history.get(old_key)
        is_low = False
        if price_val > 0 and (prev_low is None or price_val < float(prev_low)):
            history[key] = price_val
            is_low = True
            send_tg(cfg, f'🏆 史低快報｜{store}\n{title}\n均價：{unit_p}\n攻略：{tip}')
        valid_deals.append({'category': cat, 'store': store, 'title': title, 'unit_price': unit_p, 'tip': tip, 'link': '', 'is_low': is_low})
    final_list = valid_deals + gamefree_items
    print(f'[分頁1日誌] 限免:{len(gamefree_items)} 筆 | RSS原始:{len(raw_pool)} 筆 | AI初篩:{len(ai_items)} 筆 | 守門員放行:{len(valid_deals)} 筆')
    return final_list

def fetch_market(cfg, old_mkt):
    ak = cfg.get('sinopac_api_key') or cfg.get('sj_api_key')
    sk = cfg.get('sinopac_secret_key') or cfg.get('sj_secret_key')
    if not ak or not sk:
        return old_mkt
    api = None
    try:
        import shioaji as sj
        api = sj.Shioaji(simulation=False)
        api.login(ak, sk)
        idx_contracts = []
        for idx_code in ('001', '101'):
            try:
                c = api.Contracts.Indexs.TSE[idx_code] if idx_code == '001' else api.Contracts.Indexs.OTC[idx_code]
                if c:
                    idx_contracts.append(c)
            except Exception:
                pass
        idx_snaps = api.snapshots(idx_contracts) if idx_contracts else []
        tse_info, otc_pct = {'price': 0, 'chg': 0, 'pct': 0, 'vol': '0億', 'up_down': '--'}, 0.0
        for s in idx_snaps:
            chg = round(s.close - s.reference_price, 2)
            pct = round((chg / s.reference_price) * 100, 2) if s.reference_price else 0.0
            if s.code == '001':
                vol_b = round(getattr(s, 'total_amount', 0) / 100000000.0, 1)
                tse_info = {'price': round(s.close, 2), 'chg': chg, 'pct': pct, 'vol': str(vol_b) + '億', 'up_down': str(getattr(s, 'up_count', '--')) + '/' + str(getattr(s, 'down_count', '--'))}
            elif s.code == '101':
                otc_pct = pct
        tse_info['otc_pct'] = otc_pct
        codes = cfg.get('watchlist', ['2330', '0050', '00922', '009816', '2883'])[:10]
        stk_contracts = [api.Contracts.Stocks[c] for c in codes if api.Contracts.Stocks[c]]
        snaps = api.snapshots(stk_contracts) if stk_contracts else []
        stocks = [{'code': s.code, 'name': getattr(s, 'name', s.code), 'price': s.close, 'chg': round(s.close - s.reference_price, 2), 'pct': round(((s.close - s.reference_price) / s.reference_price) * 100, 2) if s.reference_price else 0.0} for s in snaps]
        return {'updated': datetime.now().strftime('%H:%M'), 'tse': tse_info, 'stocks': stocks}
    except Exception:
        return old_mkt
    finally:
        if api:
            try:
                api.logout()
            except Exception:
                pass
def summarize_batch_gemini(items, api_key):
    if not items or not api_key:
        return {}
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
    except Exception as e:
        print('GEMINI_INIT_WARN:', e)
        return {}
    lines = [f'[{i}] 標題：{it["title"]}｜摘要：{it["body"]}' for i, it in enumerate(items)]
    prompt = (
        '請用【平實正常的台灣白話文】分析以下新聞，讓一般投資人一眼看懂對錢包與市場的實際影響。'
        '【嚴格禁令】：1.嚴禁複誦標題；2.嚴禁新聞文言腔（如顯著回檔、避險情緒、經濟韌性）；3.嚴禁政論口號與社群誇張語氣（如找靠山、卡位、互相照應、更有底氣）。'
        '請輸出 JSON 陣列，每筆包含 id(整數)、summary(30字內平實結論，直接點出這件事對經濟或市場是變好還是變差)、'
        'points(陣列，嚴格3點實務分析：第1點用白話說清楚具體發生什麼改變；第2點直接點出對台股/美股/日股哪個產業族群、或對台幣/日圓/美元匯率有什麼影響；第3點明確評估整體偏利多或偏利空，以及對投資人或民生的實際好處與風險)。\n\n'
        + '\n'.join(lines)
    )
    res = {}
    for mname in ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']:
        try:
            r = client.models.generate_content(model=mname, contents=prompt, config=types.GenerateContentConfig(response_mime_type='application/json'))
            arr = json.loads((r.text or '').strip())
            if isinstance(arr, dict):
                for v in arr.values():
                    if isinstance(v, list):
                        arr = v
                        break
            if isinstance(arr, list):
                for obj in arr:
                    idx = int(obj.get('id', -1))
                    if 0 <= idx < len(items):
                        res[idx] = obj
            if res:
                break
        except Exception as e:
            print(f'GEMINI_WARN_{mname}:{e}')
            time.sleep(4)
    return res

def fetch_news(cfg, old_news, cache):
    import html, email.utils
    seen_ids = set(cache.get('news_ids', []))
    clean_old = [x for x in old_news if x.get('ai_done') is True and len(x.get('bullets') or []) >= 2]
    existing_titles = [x.get('title', '')[:16] for x in clean_old]
    queries = [('tw', '台灣經濟 政策 民生'), ('tw', '台股 半導體 產業'), ('intl', '美股 聯準會 匯率'), ('intl', '日本 歐洲 國際財經'), ('yt', '科技 AI 供應鏈趨勢')]
    bad_words = ['互嗆', '砲轟', '酸爆', '怒批', '網軍', '側翼', '穿搭', '私生活花邊', '緋聞', 'Today is my day', '頻道', '直播', 'LIVE', '首頁', '訂閱']
    save_words = ['通過', '三讀', '新制', '辭職', '逝世', '辭世', '調查', '股價', '董事會', '國安', '併購', '財報']
    candidates = []
    for cat, q in queries:
        for it in fetch_rss(q, limit=15):
            title = html.unescape(it.findtext('title') or '').strip()
            if len(title) < 10:
                continue
            if any(w in title for w in bad_words) and not any(s in title for s in save_words):
                continue
            if any(title[:9] == t for t in existing_titles):
                continue
            existing_titles.append(title[:9])
            nid = hashlib.md5(title.encode('utf-8')).hexdigest()[:12]
            if nid in seen_ids:
                continue
            desc = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', html.unescape(it.findtext('description') or ''))).strip()
            ts = int(time.time())
            try:
                ts = int(email.utils.parsedate_to_datetime(it.findtext('pubDate') or '').timestamp())
            except Exception:
                pass
            candidates.append({'id': nid, 'category': cat, 'title': title, 'body': desc[:200], 'ts': ts})
    batch = candidates[:15]
    ai_map = summarize_batch_gemini(batch, cfg.get('gemini_api_key', ''))
    new_items = []
    for i, it in enumerate(batch):
        if i in ai_map:
            ai = ai_map[i]
            sum_txt = str(ai.get('summary', '')).strip()
            pts = [str(p).strip() for p in ai.get('points', []) if str(p).strip()][:3]
            if sum_txt and pts:
                seen_ids.add(it['id'])
                new_items.append({'id': it['id'], 'cat': it['cat'], 'title': it['title'], 'ts': it['ts'], 'summary': sum_txt, 'bullets': pts, 'ai_done': True})
                continue
        new_items.append({'id': it['id'], 'cat': it['cat'], 'title': it['title'], 'ts': it['ts'], 'summary': '目前大腦忙線排隊中，將於下一輪排程自動補上深度重點分析。', 'bullets': [], 'ai_done': False})
    cut = int(time.time()) - 72 * 3600
    merged = [x for x in (new_items + clean_old) if x.get('ts', 0) >= cut]
    merged.sort(key=lambda x: (not x.get('ai_done', False), -x.get('ts', 0)))
    cache['time'] = int(time.time())
    cache['news_ids'] = list(seen_ids)[-500:]
    return merged[:40]


def main():
    cfg = load_json(CONFIG_FILE, {})
    history = load_json(HISTORY_FILE, {})
    cache = load_json(NEWS_CACHE_FILE, {})
    old_data = load_json(DATA_FILE, {})
    deals = fetch_deals(history, cfg)
    news = fetch_news(cfg, old_data.get('news', []), cache)
    save_json(HISTORY_FILE, history)
    save_json(NEWS_CACHE_FILE, cache)
    out = {
        'updated_at': datetime.now().strftime('%m/%d %H:%M'),
        'deals': deals if deals else old_data.get('deals', []),
        'market': fetch_market(cfg, old_data.get('market', {})),
        'news': news
    }
    save_json(DATA_FILE, out)
    print('Updated:', out['updated_at'], '| Deals:', len(out['deals']), '| News:', len(out['news']))

if __name__ == '__main__':
    main()
