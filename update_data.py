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

NOISE_KW = ('5折起', '折起', '抽獎', '有機會', '加價購', '滿額贈', 'Uber One', 'pandapro', '訂閱制', '會員制', '指定商品', '特選飲品')
BASE_PRICE_DB = {
    '大杯美式': (45, '杯'), '大杯拿鐵': (55, '杯'), '特大美式': (60, '杯'), '特大拿鐵': (70, '杯'),
    '濃萃美式': (50, '杯'), '濃萃拿鐵': (60, '杯'), '那堤': (135, '杯'), '美式咖啡': (115, '杯'),
    '星冰樂': (150, '杯'), '衛生紙': (210, '串'), '鮮乳': (92, '瓶'), '茶葉蛋': (13, '顆'),
    '霜淇淋': (49, '支'), '思樂冰': (39, '杯'), '珍珠奶茶': (65, '杯'), '泡麵': (55, '碗'),
    '水餃': (120, '包'), '哈根達斯': (129, '杯'), '礦泉水': (20, '瓶'), '可樂': (29, '瓶'),
    '啤酒': (45, '罐'), '威士忌': (750, '瓶'), '紅酒': (450, '瓶'), '高粱': (550, '瓶'),
    '雞胸肉': (59, '片'), '地瓜': (35, '顆'), '御飯糰': (35, '顆'), '便當': (89, '份'),
    '洗衣精': (169, '瓶'), '洗髮精': (199, '瓶'), '牙膏': (89, '條'), '食用油': (159, '瓶')
}
TW_CITIES = ('台北', '新北', '桃園', '台中', '台南', '高雄', '基隆', '新竹', '苗栗', '彰化', '南投', '雲林', '嘉義', '屏東', '宜蘭', '花蓮', '台東', '澎湖', '金門', '連江')
BRAND_MAP = {
    'px': [('全聯', ['全聯', 'PX Mart']), ('家樂福', ['家樂福', 'Carrefour']), ('大潤發', ['大潤發']), ('好市多', ['好市多', 'Costco'])],
    'cvs': [('7-11', ['7-11', '7-ELEVEN', '小七']), ('全家', ['全家', 'FamilyMart']), ('萊爾富', ['萊爾富']), ('OK超商', ['OK超商']), ('星巴克', ['星巴克', 'Starbucks'])],
    'delivery': [('Uber Eats', ['Uber Eats', 'UberEats']), ('foodpanda', ['foodpanda', '熊貓'])],
    'gamefree': [('Steam', ['Steam']), ('Epic', ['Epic Games', 'Epic']), ('iOS', ['iOS', 'App Store'])]
}
RSS_QUERIES = [
    ('px', '全聯 OR 家樂福 OR 好市多 買一送一 OR 半價 OR 5折'),
    ('cvs', '7-11 OR 全家 OR 星巴克 買一送一 OR 5折 OR 半價'),
    ('delivery', 'Uber Eats OR foodpanda 優惠碼 OR 折扣 OR 買一送一'),
    ('free', '免費領 OR 0元 OR 免費兌換 優惠'),
    ('gamefree', 'Steam OR Epic OR iOS 限免 OR 限時免費'),
    ('local', '台中 OR 苗栗 OR 高雄 OR 台北 半價 OR 優惠券 OR 折抵')
]

def lookup_unit_price(title, p_cache):
    m = re.search(r'(\d+)\s*元', title)
    if m and int(m.group(1)) > 5:
        return int(m.group(1)), '份'
    for kw, (bp, u_name) in BASE_PRICE_DB.items():
        if kw in title:
            return bp, u_name
    key = re.sub(r'[^\w\u4e00-\u9fff]', '', title)[:12]
    if key in p_cache:
        return p_cache[key][0], p_cache[key][1]
    if len(key) >= 3:
        for it in fetch_rss(key + ' 原價 元', 4):
            txt = (it.findtext('title') or '') + ' ' + (it.findtext('description') or '')
            pm = re.search(r'原價[^\d]{0,4}(\d{2,4})\s*元', txt)
            if pm:
                val = int(pm.group(1))
                p_cache[key] = [val, '份']
                return val, '份'
    return 0, '份'

def fetch_dm_deals(cfg, dm_cache):
    week_key = datetime.now().strftime('%Y-W%W')
    if dm_cache.get('week') == week_key and isinstance(dm_cache.get('items'), list):
        return dm_cache['items']
    dm_raw = []
    for store_q in ('全聯 檔期 DM 買一送一', '家樂福 檔期 DM 買一送一'):
        for it in fetch_rss(store_q, 6):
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
        prompt = (
            '從以下量販檔期資訊提取嚴格符合「買一送一」或「5折」的真實商品（上限15筆，無則回傳[]），禁用「指定商品」等假字。'
            '回傳 JSON 陣列，每筆含 store(全聯或家樂福)、title(純品名)、orig_price(整數原價)、unit(量詞如串/瓶/包)。\n'
            + '\n'.join(dm_raw[:8])
        )
        for mname in ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']:
            try:
                r = client.models.generate_content(
                    model=mname, contents=prompt,
                    config=types.GenerateContentConfig(response_mime_type='application/json')
                )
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

def send_tg(msg, cfg):
    token, chat_id = cfg.get('tg_token', ''), cfg.get('tg_chat_id', '')
    if not token or not chat_id:
        return
    try:
        url = 'https://' + 'api.' + 'telegram.org' + '/bot' + token + '/sendMessage'
        data = urllib.parse.urlencode({'chat_id': chat_id, 'text': msg}).encode('utf-8')
        urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=10)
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

def build_deal_card(cat, store, title, raw_p, unit, history, cfg, link=''):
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

    tips = {'全聯': '搭配全支付／PX Pay結帳回饋', '家樂福': '刷家樂福聯名卡／OPEN錢包更省', '7-11': 'OPEN錢包綁指定卡享加碼', '全家': '全盈+PAY／台新Pay結帳優惠', '星巴克': '星禮程或LINE Pay結帳適用', 'Uber Eats': '台中地區可使用｜結帳輸入優惠碼實付6折以下', 'foodpanda': '台中地區可使用｜套用外送折扣碼享均價'}
    tip = '限時免費截止前登入官方帳號領取永久保留' if cat == 'gamefree' else tips.get(store, '搭配高回饋行動支付結帳更划算')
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

def parse_deal_item(cat, raw, history, cfg, p_cache, link=''):
    if any(nk in raw for nk in NOISE_KW):
        return None
    if cat in ('px', 'cvs') and not any(k in raw for k in ('買一送一', '買1送1', '5折', '半價')):
        return None
    if cat == 'free' and not any(k in raw for k in ('0元', '免費', '$0')):
        return None
    if cat == 'delivery' and not any(k in raw for k in ('買一送一', '5折', '6折', '半價', '折抵', '優惠碼')):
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
    raw_p, unit = lookup_unit_price(title, p_cache)
    return build_deal_card(cat, store, title, raw_p, unit, history, cfg, link)

def fetch_deals(history, cfg):
    p_cache = load_json(PRICE_CACHE_FILE, {})
    dm_cache = load_json(DM_CACHE_FILE, {})
    deals, seen = [], set()
    for dm in fetch_dm_deals(cfg, dm_cache):
        st, tt = str(dm.get('store', '全聯')).strip(), str(dm.get('title', '')).strip()
        op, un = int(dm.get('orig_price', 0)), str(dm.get('unit', '件')).strip()
        if tt and op > 0 and tt not in seen:
            seen.add(tt)
            card = build_deal_card('px', st, tt + ' 買一送一', op, un, history, cfg)
            if card:
                deals.append(card)
    for cat, q in RSS_QUERIES:
        for it in fetch_rss(q, 10):
            raw = (it.findtext('title') or '').split(' - ')[0].strip()
            if not raw or raw in seen:
                continue
            seen.add(raw)
            lnk = ''
            if cat == 'gamefree':
                desc = it.findtext('description') or ''
                m = re.search(r'href="(https?://[^"]+)"', desc)
                lnk = m.group(1) if m else (it.findtext('link') or '').strip()
            parsed = parse_deal_item(cat, raw, history, cfg, p_cache, lnk)
            if parsed:
                deals.append(parsed)
    save_json(PRICE_CACHE_FILE, p_cache)
    save_json(DM_CACHE_FILE, dm_cache)
    return deals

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
        stk_contracts = []
        for c in codes:
            stk = api.Contracts.Stocks[c]
            if stk:
                stk_contracts.append(stk)
        snaps = api.snapshots(stk_contracts) if stk_contracts else []
        stocks = []
        for s in snaps:
            chg = round(s.close - s.reference_price, 2)
            pct = round((chg / s.reference_price) * 100, 2) if s.reference_price else 0.0
            stocks.append({'code': s.code, 'name': getattr(s, 'name', s.code), 'price': s.close, 'chg': chg, 'pct': pct})
        return {'updated': datetime.now().strftime('%H:%M'), 'tse': tse_info, 'stocks': stocks}
    except Exception:
        return old_mkt
    finally:
        if api:
            try:
                api.logout()
            except Exception:
                pass

def fetch_article_body(url):
    return ''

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
    lines = []
    for i, it in enumerate(items):
        lines.append(f'[{i}] 標題：{it["title"]}｜摘要：{it["body"]}')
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
            r = client.models.generate_content(
                model=mname,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type='application/json')
            )
            txt = (r.text or '').strip()
            arr = json.loads(txt)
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
    import html, hashlib, email.utils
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
            candidates.append({'id': nid, 'cat': cat, 'title': title, 'body': desc[:200], 'ts': ts})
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

