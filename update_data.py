# -*- coding: utf-8 -*-
import os, re, json, time, hashlib, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, 'data.json')
HISTORY_FILE = os.path.join(BASE_DIR, 'history_prices.json')
NEWS_CACHE_FILE = os.path.join(BASE_DIR, 'news_cache.json')
CONFIG_FILE = os.path.join(BASE_DIR, 'config.json')

NOISE_KW = ('5折起', '折起', '抽獎', '有機會', '加價購', '滿額贈', 'Uber One', 'pandapro', '訂閱制', '會員制')
BASE_PRICE_DB = {
    '大杯美式': (45, '杯'), '大杯拿鐵': (55, '杯'), '特大美式': (60, '杯'), '特大拿鐵': (70, '杯'),
    '濃萃美式': (50, '杯'), '濃萃拿鐵': (60, '杯'), '那堤': (135, '杯'), '美式咖啡': (115, '杯'),
    '星冰樂': (150, '杯'), '衛生紙': (210, '串'), '鮮乳': (92, '瓶'), '茶葉蛋': (13, '顆'),
    '霜淇淋': (49, '支'), '思樂冰': (39, '杯'), '珍珠奶茶': (65, '杯'), '泡麵': (55, '碗'),
    '水餃': (120, '包'), '哈根達斯': (129, '杯'), '礦泉水': (20, '瓶'), '可樂': (29, '瓶'),
    '啤酒': (45, '罐'), '威士忌': (750, '瓶'), '紅酒': (450, '瓶'), '高粱': (550, '瓶')
}
TW_CITIES = ('台北', '新北', '桃園', '台中', '台南', '高雄', '基隆', '新竹', '苗栗', '彰化', '南投', '雲林', '嘉義', '屏東', '宜蘭', '花蓮', '台東', '澎湖', '金門', '連江')
BRAND_MAP = {
    'px': [('全聯', ['全聯', 'PX Mart']), ('家樂福', ['家樂福', 'Carrefour']), ('大潤發', ['大潤發']), ('好市多', ['好市多', 'Costco'])],
    'cvs': [('7-11', ['7-11', '7-ELEVEN', '小七']), ('全家', ['全家', 'FamilyMart']), ('萊爾富', ['萊爾富']), ('OK超商', ['OK超商']), ('星巴克', ['星巴克', 'Starbucks'])],
    'delivery': [('Uber Eats', ['Uber Eats', 'UberEats']), ('foodpanda', ['foodpanda', '熊貓'])],
    'gamefree': [('Steam', ['Steam']), ('Epic', ['Epic Games', 'Epic']), ('iOS', ['iOS', 'App Store']), ('Android', ['Android', 'Google Play'])]
}
RSS_QUERIES = [
    ('px', '全聯 OR 家樂福 OR 好市多 買一送一 OR 半價 OR 5折'),
    ('cvs', '7-11 OR 全家 OR 星巴克 買一送一 OR 5折 OR 半價'),
    ('delivery', 'Uber Eats OR foodpanda 優惠碼 OR 折扣 OR 買一送一'),
    ('free', '免費領 OR 0元 OR 免費兌換 優惠'),
    ('gamefree', 'Steam OR Epic 限免 OR 限時免費'),
    ('local', '台中 OR 苗栗 OR 高雄 OR 台北 半價 OR 優惠券 OR 折抵')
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

def parse_deal_item(cat, raw, history, cfg):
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
    m = re.search(r'(\d+)\s*元', title)
    raw_p, unit = (int(m.group(1)), '份') if m else (0, '份')
    for kw, (bp, u_name) in BASE_PRICE_DB.items():
        if kw in title:
            raw_p, unit = bp, u_name
            break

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
        val = float(raw_p)
        price_str = ('$' + str(raw_p) + ' / ' + unit) if raw_p > 0 else '依活動實付均價'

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
    return {'category': cat, 'store': store, 'title': title, 'unit_price': price_str, 'tip': tip, 'tags': tags, 'is_low': is_low}
def fetch_deals(history, cfg):
    deals, seen = [], set()
    for cat, q in RSS_QUERIES:
        for it in fetch_rss(q, 10):
            raw = (it.findtext('title') or '').split(' - ')[0].strip()
            if not raw or raw in seen:
                continue
            seen.add(raw)
            parsed = parse_deal_item(cat, raw, history, cfg)
            if parsed:
                deals.append(parsed)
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

def summarize_batch_gemini(items, api_key):
    if not items or not api_key:
        return {}
    try:
        from google import genai
        client = genai.Client(api_key=api_key)
        lines = [f'[{i}] {it["title"]} ({it.get("desc","")[:50]})' for i, it in enumerate(items)]
        nl = chr(10)
        prompt = '你是台灣財經與國際新聞編輯，請為每則新聞寫白話精準摘要，禁重複標題、禁翻譯腔。嚴格每行一則輸出格式：編號|35字內白話結論|重點1;重點2;重點3' + nl + nl.join(lines)
        resp = None
        for attempt in range(2):
            try:
                resp = client.models.generate_content(model='gemini-3.5-flash-lite', contents=prompt)
                break
            except Exception as e:
                if attempt == 0 and ('503' in str(e) or 'UNAVAILABLE' in str(e).upper()):
                    time.sleep(4)
                    continue
                raise e
        out = {}
        for ln in (resp.text or '').splitlines():
            ln = ln.strip().lstrip('[').replace(']|', '|')
            parts = ln.split('|')
            if len(parts) >= 3 and parts[0].strip().isdigit():
                idx = int(parts[0].strip())
                summ = parts[1].strip()
                pts = [p.strip() for p in re.split(r'[;；]', parts[2]) if p.strip()][:3]
                if summ:
                    out[idx] = {'summary': summ, 'points': pts or [summ]}
        return out
    except Exception as e:
        print(f'[GEMINI_WARN] {type(e).__name__}: {str(e)[:80]}')
        return {}

def fetch_news(cfg, old_news, cache):
    from email.utils import parsedate_to_datetime
    now_ts = int(time.time())
    cutoff_72h = now_ts - 72 * 3600
    seen_ids = set(cache.get('news_ids', []))
    kept = [n for n in old_news if n.get('ts', 0) >= cutoff_72h and 'Today is my day' not in n.get('title', '')]
    kept_ids = {n['id'] for n in kept}
    queries = [
        ('tw', '台灣 政經 科技 民生 新制 停水 停電 when:1d'),
        ('intl', '國際 美國 財經 半導體 AI 科技 when:1d'),
        ('yt', '關鍵時刻 財經 國際 專題 深度報導 when:2d')
    ]
    noise_kw = ('Today is my day', '頻道', 'LIVE', '直播', '首頁', '訂閱', '互嗆', '砲轟', '酸爆', '怒批', '網軍', '側翼', '穿搭', '私生活', '花邊', '緋聞')
    rescue_kw = ('通過', '三讀', '新制', '辭職', '逝世', '辭世', '調查', '股價', '董事會', '國安', '併購', '財報', '停水', '停電', '高鐵', '台鐵')
    pri_src = ('中央社', '經濟日報', 'BBC', '工商時報', '路透', '彭博')
    cands = []
    for cat, q in queries:
        for el in fetch_rss(q, limit=15):
            title = (el.findtext('title') or '').strip()
            core_t = re.sub(r'\s*[-|｜]\s*[^-|｜]+$', '', title).strip()
            if len(core_t) < 10:
                continue
            nid = hashlib.md5(core_t.encode('utf-8')).hexdigest()[:12]
            if nid in seen_ids or nid in kept_ids:
                continue
            if any(k in title for k in noise_kw) and not any(k in title for k in rescue_kw):
                continue
            pub = (el.findtext('pubDate') or '').strip()
            try:
                ts = int(parsedate_to_datetime(pub).timestamp())
            except Exception:
                ts = now_ts
            if ts < cutoff_72h:
                continue
            desc = re.sub(r'<[^>]+>', '', __import__('html').unescape(el.findtext('description') or '')).strip()
            cands.append({'id': nid, 'cat': cat, 'title': title, 'core': core_t, 'desc': desc, 'ts': ts, 'pri': 1 if any(s in title for s in pri_src) else 0})
    cands.sort(key=lambda x: (x['pri'], x['ts']), reverse=True)
    deduped = []
    for c in cands:
        head = c['core'][:14]
        if any(head and head in d['core'] for d in deduped):
            continue
        deduped.append(c)
        if len(deduped) >= 30:
            break
    ai_map = summarize_batch_gemini(deduped, cfg.get('gemini_api_key', ''))
    new_items = []
    for i, c in enumerate(deduped):
        ai = ai_map.get(i, {})
        summary = ai.get('summary') or (c['desc'][:45] if c['desc'] else c['core'])
        points = ai.get('points') or [c['core']]
        new_items.append({'id': c['id'], 'cat': c['cat'], 'title': c['title'], 'ts': c['ts'], 'time': datetime.fromtimestamp(c['ts']).strftime('%m/%d %H:%M'), 'summary': summary, 'points': points})
        seen_ids.add(c['id'])
    cache['news_ids'] = list(seen_ids)[-1000:]
    return sorted(new_items[:30] + kept, key=lambda x: x.get('ts', 0), reverse=True)[:150]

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

