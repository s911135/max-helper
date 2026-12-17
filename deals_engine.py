# -*- coding: utf-8 -*-
import os, re, json, time, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PRICE_CACHE_FILE = os.path.join(BASE_DIR, 'price_cache.json')
DM_CACHE_FILE = os.path.join(BASE_DIR, 'dm_cache.json')

NOISE_KW = ('5折起', '折起', '抽獎', '有機會', '加價購', '滿額贈', 'Uber One', 'pandapro', '訂閱制', '會員制', '指定商品', '特選飲品', '指定飲品', '懶人包', '總整理', '優惠接力', '超多半價', '盤點', '一次看', '百項商品', '140項')
TW_CITIES = ('台北', '新北', '桃園', '台中', '台南', '高雄', '基隆', '新竹', '苗栗', '彰化', '南投', '雲林', '嘉義', '屏東', '宜蘭', '花蓮', '台東', '澎湖', '金門', '連江')
BRAND_MAP = {
    'px': [('全聯', ['全聯', 'PX Mart']), ('家樂福', ['家樂福', 'Carrefour']), ('大潤發', ['大潤發']), ('好市多', ['好市多', 'Costco']), ('美廉社', ['美廉社'])],
    'cvs': [('7-11', ['7-11', '7-ELEVEN', '小七']), ('全家', ['全家', 'FamilyMart']), ('萊爾富', ['萊爾富']), ('OK超商', ['OK超商']), ('星巴克', ['星巴克', 'Starbucks']), ('85度C', ['85度C', '85度c'])],
    'delivery': [('Uber Eats', ['Uber Eats', 'UberEats']), ('foodpanda', ['foodpanda', '熊貓'])],
    'gamefree': [('Steam', ['Steam']), ('Epic', ['Epic Games', 'Epic']), ('iOS', ['iOS', 'App Store'])]
}
RSS_QUERIES = [
    ('px', '全聯 OR 家樂福 OR 好市多 OR 美廉社 買一送一 OR 半價 OR 5折'),
    ('cvs', '7-11 OR 全家 OR 星巴克 OR 85度C 買一送一 OR 5折 OR 半價'),
    ('delivery', 'Uber Eats OR foodpanda 優惠碼 OR 折扣 OR 買一送一'),
    ('free', '免費領 OR 0元 OR 免費兌換 優惠'),
    ('gamefree', 'Steam OR Epic OR iOS 限免 OR 限時免費'),
    ('local', '台中 OR 苗栗 OR 高雄 OR 台北 半價 OR 優惠券 OR 折抵')
]

def _load(p, d):
    try:
        with open(p, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return d

def _save(p, d):
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)

def _rss(q, limit=10):
    url = 'https://' + 'news.' + 'google.com' + '/rss/search?q=' + urllib.parse.quote(q) + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant'
    try:
        root = ET.fromstring(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=12).read())
        return root.findall('.//item')[:limit]
    except Exception:
        return []

def _tg(msg, cfg):
    tk, cid = cfg.get('tg_token', ''), cfg.get('tg_chat_id', '')
    if tk and cid:
        try:
            url = 'https://' + 'api.' + 'telegram.org' + '/bot' + tk + '/sendMessage'
            urllib.request.urlopen(urllib.request.Request(url, data=urllib.parse.urlencode({'chat_id': cid, 'text': msg}).encode('utf-8')), timeout=10)
        except Exception:
            pass

def _lookup_price(title, desc, p_cache):
    txt = title + ' ' + desc
    um = re.search(r'(杯|瓶|罐|包|袋|串|顆|支|碗|片|盒|條|份)', txt)
    unit = um.group(1) if um else '份'
    pm = re.search(r'(?:原價|定價|市價|單杯原價|單件原價)[^\d]{0,4}(\d{2,4})\s*元', txt)
    if pm and int(pm.group(1)) >= 20:
        return int(pm.group(1)), unit
    ck = re.sub(r'(買一送一|買1送1|5折|半價|優惠|特價|限量|活動|今日|限時|[^\w\u4e00-\u9fff])', '', title)[:12]
    if len(ck) < 3:
        return 0, unit
    if ck in p_cache:
        return p_cache[ck][0], p_cache[ck][1]
    for it in _rss(ck + ' 原價 元', 4):
        st = (it.findtext('title') or '') + ' ' + (it.findtext('description') or '')
        m = re.search(r'(?:原價|定價|市價)[^\d]{0,4}(\d{2,4})\s*元', st)
        if m and int(m.group(1)) >= 20:
            p_cache[ck] = [int(m.group(1)), unit]
            return p_cache[ck][0], unit
    return 0, unit

def fetch_deals(history, cfg):
    p_cache = _load(PRICE_CACHE_FILE, {})
    deals, seen = [], set()
    for cat, q in RSS_QUERIES:
        for it in _rss(q, 10):
            raw = (it.findtext('title') or '').split(' - ')[0].strip()
            desc = re.sub(r'<[^>]+>', '', it.findtext('description') or '').strip()
            ft = raw + ' ' + desc
            if not raw or raw in seen or any(nk in ft for nk in NOISE_KW):
                continue
            seen.add(raw)
            if cat in ('px', 'cvs') and not any(k in raw for k in ('買一送一', '買1送1', '5折', '半價')):
                continue
            if cat == 'free' and not any(k in raw for k in ('0元', '免費', '$0')):
                continue
            if cat == 'delivery' and ((any(c in ft for c in ('台北限定', '新北限定', '高雄限定', '台南限定', '桃園限定')) and '台中' not in ft) or not any(k in ft for k in ('買一送一', '5折', '6折', '半價', '折抵', '優惠碼'))):
                continue
            if cat == 'gamefree' and any(g in ft.lower() for g in ('google play', 'android', '安卓')):
                continue
            store, bkws = '精選優惠', []
            if cat == 'local':
                store = next((c for c in TW_CITIES if c in raw), '全台')
            elif cat == 'free':
                store = 'LINE' if 'LINE' in raw.upper() else '免費好康'
            else:
                for bn, kws in BRAND_MAP.get(cat, []):
                    if any(k.lower() in raw.lower() for k in kws):
                        store, bkws = bn, kws
                        break
            title = re.sub(r'【[^】]+】|\[[^\]]+\]|(快衝|限時|今起|連續?\d+天|僅此一天|大放送|快搶|周末|週末)[！!：:，,]*', '', raw).strip()
            for bk in bkws:
                title = re.sub(r'^' + re.escape(bk) + r'[！!：:，,\s]*', '', title, flags=re.I).strip()
            rp, unit = _lookup_price(title, desc, p_cache)
            val, p_str = 0.0, '$0 / 份' if cat == 'free' else ('$0 / 限時免費' if cat == 'gamefree' else '')
            if cat not in ('free', 'gamefree'):
                if rp <= 0:
                    continue
                val = round(rp * (0.6 if cat == 'delivery' else 0.5), 1)
                p_str = '$' + (str(int(val)) if val.is_integer() else str(val)) + ' / ' + unit
            tip = '限時免費截止前登入官方帳號領取永久保留' if cat == 'gamefree' else ('結帳套用APP限時折扣碼｜含運與服務費實付6折以下' if cat == 'delivery' else '搭配高回饋行動支付結帳更划算')
            tags, is_low = [store], False
            if val > 0:
                hk = store + '_' + title[:12]
                ov = history.get(hk)
                if ov is None or val < ov:
                    history[hk] = val
                    if ov is not None:
                        is_low = True
                        tags.insert(0, '🏆 史低')
                        _tg('🏆 史低警報：' + store + ' - ' + title + ' (' + p_str + ')', cfg)
            card = {'category': cat, 'store': store, 'title': title, 'unit_price': p_str, 'tip': tip, 'tags': tags, 'is_low': is_low}
            if cat == 'gamefree':
                card['link'] = (it.findtext('link') or '').strip()
            deals.append(card)
    _save(PRICE_CACHE_FILE, p_cache)
    return deals
