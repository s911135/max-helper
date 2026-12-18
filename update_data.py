# -*- coding: utf-8 -*-
import os, re, json, time, hashlib, urllib.request, urllib.parse, requests
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
from google import genai
from google.genai import types

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, 'data.json')
HISTORY_FILE = os.path.join(BASE_DIR, 'history_prices.json')
NEWS_CACHE_FILE = os.path.join(BASE_DIR, 'news_cache.json')
DM_CACHE_FILE = os.path.join(BASE_DIR, 'dm_cache.json')
CONFIG_FILE = os.path.join(BASE_DIR, 'config.json')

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
RSS_GROUPS = {
    'px': ['全聯 買一送一 OR 5折', '萬家福 OR 樂家康 OR 家樂福 買一送一 OR 5折', '大全聯 OR 愛買 OR 美廉社 買一送一 OR 5折'],
    'cvs': ['7-11 OR 全家 買一送一 OR 5折', '星巴克 OR 路易莎 OR 85度C 買一送一'],
    'delivery': ['Uber Eats OR foodpanda 優惠碼 6折 OR 5折'],
    'free': ['免費 兌換 OR 領取 0元'],
    'local': ['site:' + 'ptt' + '.cc/bbs/Lifeismoney 情報 OR 省錢', 'site:' + 'threads' + '.net 買一送一 OR 5折', '生活 優惠 5折 OR 買一送一 台灣']
}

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

def norm_brand(raw_store):
    s = str(raw_store or '').strip()
    return BRAND_ALIAS.get(s, next((v for k, v in BRAND_ALIAS.items() if k in s), s))

def fetch_official_gamefree():
    items, seen, hdr = [], set(), {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    for cc in ('TW', 'US'):
        try:
            u1 = 'https://' + 'store-site-backend-static.' + 'ak.' + 'epicgames.com' + '/freeGamesPromotions?locale=zh-Hant&country=' + cc + '&allowCountries=' + cc
            els = requests.get(u1, headers=hdr, timeout=15).json().get('data', {}).get('Catalog', {}).get('searchStore', {}).get('elements', [])
            for e in els:
                t = (e.get('title') or '').strip()
                if not t or t in seen or 'Mystery Game' in t:
                    continue
                pr = e.get('price', {}).get('totalPrice', {})
                if pr.get('discountPrice') == 0 and (pr.get('originalPrice', 0) > 0 or (e.get('promotions') or {}).get('promotionalOffers')):
                    seen.add(t)
                    ms = (e.get('catalogNs') or {}).get('mappings') or []
                    sg = (ms[0].get('pageSlug', '') if ms else (e.get('productSlug') or e.get('urlSlug') or '')).split('/')[0]
                    lk = ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/p/' + sg) if sg else ('https://' + 'store.' + 'epicgames.com' + '/zh-Hant/free-games')
                    items.append({'category': 'gamefree', 'store': 'Epic Games', 'maker': '', 'title': t, 'unit_price': '$0 / 永久領取', 'tip': 'Epic 官方限時免費・點擊直連領取', 'link': lk, 'is_low': False})
        except Exception as ex:
            print('[限免] Epic_' + cc + ' 略過:', ex)
    try:
        u2 = 'https://' + 'store.' + 'steampowered.com' + '/search/results/?query&start=0&count=25&maxprice=free&specials=1&cc=tw&l=tchinese&json=1'
        for sp in requests.get(u2, headers=hdr, timeout=15).json().get('items', []):
            t = (sp.get('name') or '').strip()
            m = re.search(r'/apps/(\d+)/', sp.get('logo') or '')
            if t and m and t not in seen:
                seen.add(t)
                items.append({'category': 'gamefree', 'store': 'Steam', 'maker': '', 'title': t, 'unit_price': '$0 / 永久領取', 'tip': 'Steam 100% 限時免費・點擊直連入庫', 'link': 'https://' + 'store.' + 'steampowered.com' + '/app/' + m.group(1), 'is_low': False})
    except Exception as ex:
        print('[限免] Steam 略過:', ex)
    try:
        u3 = 'https://' + 'feeds.' + 'feedburner.com' + '/appshopper/ios/free'
        r3 = requests.get(u3, headers=hdr, timeout=12)
        if r3.status_code == 200 and r3.content:
            root3 = ET.fromstring(r3.content)
            for it in root3.findall('.//item')[:12]:
                raw_t = (it.findtext('title') or '').strip()
                lk = (it.findtext('link') or '').strip()
                desc = re.sub(r'<[^>]+>', ' ', it.findtext('description') or '')
                pm = re.search(r'\$(\d+(?:\.\d+)?)\s*->\s*Free', raw_t + ' ' + desc, re.I)
                clean_t = re.sub(r'\s*\([^)]*\)\s*$', '', raw_t).strip()
                if clean_t and pm and float(pm.group(1)) > 0 and clean_t not in seen:
                    seen.add(clean_t)
                    items.append({'category': 'gamefree', 'store': 'iOS / Mac', 'maker': '', 'title': clean_t, 'unit_price': '$0 / 原價 US$' + pm.group(1), 'tip': 'App Store 限時轉免費・點擊前往查看', 'link': lk, 'is_low': False})
    except Exception as ex:
        print('[限免] iOS 來源略過:', ex)
    return items

def lookup_unit_price(title, raw_unit):
    u = str(raw_unit or '').strip()
    if re.match(r'^\$\d+(?:\.\d+)?\s*/', u):
        return u
    for kw, bp in STD_PRICE_TABLE.items():
        if kw in title:
            if any(k in title for k in ('買一送一', '買1送1', '5折', '半價')):
                return f'${round(bp / 2, 1):g} / 件'
            if any(k in title for k in ('第二件5折', '第2件5折')):
                return f'${round(bp * 0.75, 1):g} / 件'
    return ''

def is_not_expired(tip_text):
    today = datetime.now().date()
    m = re.findall(r'(?:(\d{4})[/-])?(\d{1,2})[/-](\d{1,2})', str(tip_text or ''))
    if not m:
        return True
    last = m[-1]
    try:
        yr = int(last[0]) if last[0] else today.year
        dt = datetime(yr, int(last[1]), int(last[2])).date()
        if not last[0] and (dt - today).days < -180:
            dt = datetime(yr + 1, int(last[1]), int(last[2])).date()
        return dt >= today
    except Exception:
        return True

def fetch_ptt_lifeismoney(limit=15):
    posts = []
    ptt_url = 'https://' + 'www.' + 'ptt.cc' + '/atom/Lifeismoney.xml'
    hdr = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36', 'Cookie': 'over18=1'}
    proto = 'http'
    try:
        r = requests.get(ptt_url, headers=hdr, timeout=12)
        if r.status_code != 200:
            return posts
        root = ET.fromstring(r.content)
        ns = {'a': proto + '://www.w3.org/2005/Atom'}
        img_pat = re.compile(r'(' + proto + r's?://[^\s"<>]+?\.(?:jpg|jpeg|png|webp))', re.I)
        for ent in root.findall('a:entry', ns)[:limit]:
            t = (ent.findtext('a:title', default='', namespaces=ns) or '').strip()
            if not t or any(nk in t for nk in NOISE_KW) or '[公告]' in t or '[問題]' in t:
                continue
            lk_el = ent.find('a:link', ns)
            lk = lk_el.attrib.get('href', '') if lk_el is not None else ''
            c_raw = ent.findtext('a:content', default='', namespaces=ns) or ''
            imgs = []
            for iu in img_pat.findall(c_raw):
                iu_clean = iu.rstrip("'")
                if iu_clean not in imgs:
                    imgs.append(iu_clean)
            txt = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', c_raw)).strip()
            posts.append({'title': t, 'desc': txt[:360], 'link': lk, 'imgs': imgs[:3]})
    except Exception as ex:
        print('[PTT直連] 略過:', ex)
    return posts

def fetch_dm_ocr_deals(px_posts, client, dm_cache):
    today_str = datetime.now().strftime('%Y-%m-%d')
    out = []
    hdr = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    for art in px_posts[:4]:
        title = art.get('title', '')
        img_urls = art.get('imgs') or []
        if not img_urls:
            continue
        aid = hashlib.md5(title.encode('utf-8')).hexdigest()[:12]
        cached = dm_cache.get(aid)
        if cached and cached.get('date') == today_str:
            out.extend(cached.get('items', []))
            continue
        img_parts = []
        for iu in img_urls:
            try:
                ir = requests.get(iu, headers=hdr, timeout=10)
                ct = ir.headers.get('Content-Type', 'image/jpeg').split(';')[0].strip()
                if ir.status_code == 200 and len(ir.content) >= 35000 and ct.startswith('image/'):
                    img_parts.append(types.Part.from_bytes(data=ir.content, mime_type=ct))
            except Exception:
                pass
        if not img_parts:
            continue
        dm_prompt = (
            f'今天日期是 {today_str}。請直接讀取圖片中的賣場 DM 或優惠截圖情報，嚴格遵守：'
            '1.只提取圖片上明確寫出「買一送一」或「5折」且活動截止日 >= 今天的商品（上限15筆），若活動已過期或無商品請回傳空陣列 []。'
            '2.家樂福一律改「萬家福」(超市改「樂家康」)、大潤發改「大全聯」。'
            '3.照抄圖片上的製造品牌(maker)與完整商品名稱規格(title)，嚴禁推測圖片沒寫的字。'
            '4.unit_price 必須換算為最小單件紅字均價「$數字 / 單位」，tip 必須寫出圖片上的活動日期與條件。'
            '輸出純JSON陣列：[{"cat":"px","store":"通路商","maker":"製造品牌","title":"完整品名規格","unit_price":"$數字 / 單位","tip":"活動日期與條件"}]'
        )
        parsed = []
        for idx_m, m in enumerate(['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']):
            try:
                res = client.models.generate_content(model=m, contents=[dm_prompt] + img_parts, config=types.GenerateContentConfig(response_mime_type='application/json'))
                arr = json.loads(res.text or '[]')
                if isinstance(arr, list):
                    parsed = arr[:15]
                    break
            except Exception as ex:
                print(f'[DM視覺] {m} 重試:', ex)
                if idx_m == 1:
                    time.sleep(4)
        dm_cache[aid] = {'date': today_str, 'items': parsed}
        out.extend(parsed)
    return out

def fetch_deals(history, cfg):
    gf = fetch_official_gamefree()
    dm_cache = load_json(DM_CACHE_FILE, {})
    ptt_posts = fetch_ptt_lifeismoney(limit=15)
    buckets = {k: [] for k in RSS_GROUPS}
    seen = set()
    for p in ptt_posts:
        seen.add(p['title'])
        buckets['px'].append(p)
    for cat_key, q_list in RSS_GROUPS.items():
        for q in q_list:
            for it in fetch_rss(q, limit=8):
                t = (it.findtext('title') or '').strip()
                if not t or t in seen or any(nk in t for nk in NOISE_KW):
                    continue
                seen.add(t)
                desc = re.sub(r'<[^>]+>', '', it.findtext('description') or '')[:320]
                lk = (it.findtext('link') or '').strip()
                buckets[cat_key].append({'title': t, 'desc': desc, 'link': lk, 'imgs': []})
    pool = []
    for idx in range(8):
        for cat_key in ('px', 'cvs', 'delivery', 'free', 'local'):
            if idx < len(buckets[cat_key]):
                pool.append({'title': buckets[cat_key][idx]['title'], 'desc': buckets[cat_key][idx]['desc']})
    api_key = cfg.get('gemini_api_key', '')
    if not api_key:
        print('[分頁1警告] config.json 缺少 gemini_api_key，略過 AI 解析')
        return gf
    client = genai.Client(api_key=api_key, http_options={'timeout': 60000})
    dm_raw = fetch_dm_ocr_deals([x for x in ptt_posts if x.get('imgs')], client, dm_cache)
    save_json(DM_CACHE_FILE, dm_cache)
    today_str = datetime.now().strftime('%Y-%m-%d')
    prompt = (
        f'今天日期是 {today_str}。你是台灣省錢情報精算師，請從以下情報篩選符合門檻且未過期的真實優惠輸出JSON陣列：'
        '1.量販(px)與超商(cvs)限5折或買一送一 2.免費(free)限$0好康 3.外送(delivery)含運費實付6折以下(註明優惠碼與台中可使用) 4.地區(local)純縣市簡稱(如台中、苗栗)。'
        '【規則】：'
        'A.家樂福改「萬家福」(超市改「樂家康」)、大潤發改「大全聯」。'
        'B.maker 填寫製造品牌(如「CITY CAFE」「星巴克」，無獨立品牌填空字串 "")，嚴禁推測未出現在原文的品牌。'
        'C.title 照抄原文出現的真實商品或優惠活動名稱（如「特大杯美式買一送一」「全品項好友分享日買一送一」），嚴禁寫「指定商品」等空泛字眼。'
        'D.活動日期若已早於今天直接捨棄；unit_price 必須是「$數字 / 單位」(如 $22.5 / 杯)，tip 須寫出活動日期或支付/優惠碼條件。'
        '格式：[{"cat":"px|cvs|free|delivery|local","store":"商家或純縣市","maker":"製造品牌或空字串","title":"真實商品或活動名稱","unit_price":"$數字 / 單位","tip":"活動日期與攻略條件"}]\n情報清單：\n'
        + json.dumps(pool[:30], ensure_ascii=False)
    )
    ai_items = []
    for idx_m, m in enumerate(['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']):
        try:
            res = client.models.generate_content(model=m, contents=prompt, config=types.GenerateContentConfig(response_mime_type='application/json'))
            d = json.loads(res.text or '[]')
            if isinstance(d, list):
                ai_items = d
                break
        except Exception as ex:
            print(f'[優惠AI] {m} 錯誤:', ex)
            if idx_m == 1:
                time.sleep(4)
    valid, seen_cards = [], set()
    ban_sub = ('指定商品', '暢銷飲品', '特選飲品', '精選商品', '部分商品')
    ban_exact = ('咖啡', '汽水', '餅乾', '洗衣精', '泡麵', '拉麵', '零食', '瓜子', '五香瓜子', '氣泡水', '啤酒', '鮮乳', '牛奶', '不倒翁拉麵')
    for d in (dm_raw + ai_items):
        cat = str(d.get('cat', '')).strip()
        store = norm_brand(d.get('store', ''))
        maker = str(d.get('maker', '')).strip()
        title = str(d.get('title', '')).strip()
        tip = str(d.get('tip', '')).strip()
        if cat not in ('px', 'cvs', 'free', 'delivery', 'local') or not store or not title:
            continue
        if title in ban_exact or any(b in title for b in ban_sub) or any(nk in (title + tip) for nk in NOISE_KW):
            continue
        if not is_not_expired(tip):
            continue
        if cat == 'local':
            store = next((c for c in TW_CITIES if c in store), '')
            if not store:
                continue
        up = '$0 / 免費' if cat == 'free' else lookup_unit_price(title, d.get('unit_price', ''))
        if not up or not re.match(r'^\$\d+(?:\.\d+)?\s*/', up):
            continue
        if cat == 'delivery' and '台中' not in tip:
            tip = (tip + '・台中地區可使用').strip('・')
        dedup_k = f'{cat}_{store}_{maker}_{title[:14]}'
        if dedup_k in seen_cards:
            continue
        seen_cards.add(dedup_k)
        nm = re.search(r'(\d+(?:\.\d+)?)', up)
        pv = float(nm.group(1)) if nm else 0.0
        key = f'{store}_{title[:12]}'
        old_key = key.replace('萬家福_', '家樂福_').replace('樂家康_', '家樂福超市_').replace('大全聯_', '大潤發_')
        prev = history.get(key) if key in history else history.get(old_key)
        is_low = False
        if pv > 0 and (prev is None or pv < float(prev)):
            history[key] = pv
            is_low = True
            send_tg(cfg, f'🏆 史低快報｜{store}\n{maker + " " if maker else ""}{title}\n均價：{up}\n攻略：{tip}')
        valid.append({'category': cat, 'store': store, 'maker': maker, 'title': title, 'unit_price': up, 'tip': tip, 'link': '', 'is_low': is_low})
    print(f'[分頁1日誌] 限免:{len(gf)} 筆 | PTT直連:{len(ptt_posts)} 筆 | RSS池:{len(pool)} 筆 | DM視覺:{len(dm_raw)} 筆 | 文字AI:{len(ai_items)} 筆 | 守門員放行:{len(valid)} 筆')
    return valid + gf

def fetch_market(cfg, old_mkt):
    ak, sk = cfg.get('sinopac_api_key') or cfg.get('sj_api_key'), cfg.get('sinopac_secret_key') or cfg.get('sj_secret_key')
    if not ak or not sk:
        return old_mkt
    api = None
    try:
        import shioaji as sj
        api = sj.Shioaji(simulation=False)
        api.login(ak, sk)
        idx_c = [api.Contracts.Indexs.TSE['001'], api.Contracts.Indexs.OTC['101']]
        snaps = api.snapshots([c for c in idx_c if c])
        tse_info, otc_pct = {'price': 0, 'chg': 0, 'pct': 0, 'vol': '0億', 'up_down': '--'}, 0.0
        for s in snaps:
            chg = round(s.close - s.reference_price, 2)
            pct = round((chg / s.reference_price) * 100, 2) if s.reference_price else 0.0
            if s.code == '001':
                tse_info = {'price': round(s.close, 2), 'chg': chg, 'pct': pct, 'vol': f'{round(getattr(s, "total_amount", 0)/1e8, 1)}億', 'up_down': f'{getattr(s, "up_count", "--")}/{getattr(s, "down_count", "--")}'}
            elif s.code == '101':
                otc_pct = pct
        tse_info['otc_pct'] = otc_pct
        codes = cfg.get('watchlist', ['2330', '0050', '00922', '009816', '2883'])[:10]
        stk_s = api.snapshots([api.Contracts.Stocks[c] for c in codes if api.Contracts.Stocks[c]])
        stocks = [{'code': s.code, 'name': getattr(s, 'name', s.code), 'price': s.close, 'chg': round(s.close - s.reference_price, 2), 'pct': round(((s.close - s.reference_price) / s.reference_price) * 100, 2) if s.reference_price else 0.0} for s in stk_s]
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
    client = genai.Client(api_key=api_key, http_options={'timeout': 60000})
    lines = [f'[{i}] 標題：{it["title"]}｜摘要：{it["body"]}' for i, it in enumerate(items)]
    prompt = (
        '請用【平實正常的台灣白話文】分析以下新聞，讓一般投資人一眼看懂對錢包與市場的實際影響。'
        '【嚴格禁令】：1.嚴禁複誦標題；2.嚴禁新聞文言腔（如顯著回檔、避險情緒、經濟韌性）；3.嚴禁政論口號與社群誇張語氣。'
        '請輸出 JSON 陣列，每筆包含 id(整數)、summary(30字內平實結論)、'
        'points(陣列，嚴格3點實務分析：第1點白話說明具體改變；第2點點出對台股/美股/日股產業或匯率影響；第3點評估偏利多或利空及好處風險)。\n\n'
        + '\n'.join(lines)
    )
    res = {}
    for mname in ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']:
        try:
            r = client.models.generate_content(model=mname, contents=prompt, config=types.GenerateContentConfig(response_mime_type='application/json'))
            arr = json.loads((r.text or '').strip())
            if isinstance(arr, list):
                for obj in arr:
                    idx = int(obj.get('id', -1))
                    if 0 <= idx < len(items):
                        res[idx] = obj
            if res:
                break
        except Exception:
            time.sleep(4)
    return res

def fetch_news(cfg, old_news, cache):
    import html, email.utils
    seen_ids = set(cache.get('news_ids', []))
    clean_old = [x for x in old_news if x.get('ai_done') is True and len(x.get('bullets') or []) >= 2]
    existing_titles = [x.get('title', '')[:16] for x in clean_old]
    queries = [('tw', '台灣經濟 政策 民生'), ('tw', '台股 半導體 產業'), ('intl', '美股 聯準會 匯率'), ('intl', '日本 歐洲 國際財經'), ('yt', '科技 AI 供應鏈趨勢')]
    bad_words = ['互嗆', '砲轟', '酸爆', '怒批', '網軍', '側翼', '穿搭', '私生活花邊', '緋聞', '頻道', '直播', 'LIVE', '首頁', '訂閱']
    candidates = []
    for cat, q in queries:
        for it in fetch_rss(q, limit=15):
            title = html.unescape(it.findtext('title') or '').strip()
            if len(title) < 10 or any(w in title for w in bad_words) or any(title[:9] == t for t in existing_titles):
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
            candidates.append({'id': nid, 'cat': cat, 'title': title, 'body': desc[:200], 'ts': ts})
    batch = candidates[:15]
    ai_map = summarize_batch_gemini(batch, cfg.get('gemini_api_key', ''))
    new_items = []
    for i, it in enumerate(batch):
        if i in ai_map:
            ai = ai_map[i]
            sum_txt, pts = str(ai.get('summary', '')).strip(), [str(p).strip() for p in ai.get('points', []) if str(p).strip()][:3]
            if sum_txt and pts:
                seen_ids.add(it['id'])
                new_items.append({'id': it['id'], 'cat': it['cat'], 'title': it['title'], 'ts': it['ts'], 'summary': sum_txt, 'bullets': pts, 'ai_done': True})
                continue
        new_items.append({'id': it['id'], 'cat': it['cat'], 'title': it['title'], 'ts': it['ts'], 'summary': '目前大腦忙線排隊中，將於下一輪排程自動補上深度重點分析。', 'bullets': [], 'ai_done': False})
    cut = int(time.time()) - 72 * 3600
    merged = [x for x in (new_items + clean_old) if x.get('ts', 0) >= cut]
    merged.sort(key=lambda x: (not x.get('ai_done', False), -x.get('ts', 0)))
    cache['time'], cache['news_ids'] = int(time.time()), list(seen_ids)[-500:]
    return merged[:40]

def main():
    cfg, history, cache, old_data = load_json(CONFIG_FILE, {}), load_json(HISTORY_FILE, {}), load_json(NEWS_CACHE_FILE, {}), load_json(DATA_FILE, {})
    deals = fetch_deals(history, cfg)
    news = fetch_news(cfg, old_data.get('news', []), cache)
    save_json(HISTORY_FILE, history)
    save_json(NEWS_CACHE_FILE, cache)
    out = {'updated_at': datetime.now().strftime('%m/%d %H:%M'), 'deals': deals if deals else old_data.get('deals', []), 'market': fetch_market(cfg, old_data.get('market', {})), 'news': news}
    save_json(DATA_FILE, out)
    print('Updated:', out['updated_at'], '| Deals:', len(out['deals']), '| News:', len(out['news']))

if __name__ == '__main__':
    main()
