# -*- coding: utf-8 -*-
import os, re, json, time, hashlib, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEAL_CACHE_FILE = os.path.join(BASE_DIR, 'deal_ai_cache.json')

NOISE_KW = ('5折起', '折起', '抽獎', '有機會', '加價購', '滿額贈', 'Uber One', 'pandapro', '訂閱制', '會員制', '指定商品', '特選飲品', '指定飲品', '懶人包', '總整理', '優惠接力', '超多半價', '盤點', '一次看')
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

def _ai_clean_deals(items, api_key):
    if not items or not api_key:
        return {}
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
    except Exception:
        return {}
    lines = [f'[{i}] 分類:{it["cat"]}｜標題:{it["raw"]}｜內文:{it["desc"]}' for i, it in enumerate(items)]
    prompt = (
        '你是台灣精準省錢資料清洗專家。請嚴格篩選以下優惠，【剔除】新聞合輯懶人包、多品牌大雜燴、假半價(5折起)或非台中可用之外送優惠，且嚴禁生成「指定商品」等假字。'
        '若為合格單一商品/活動，輸出 JSON 陣列，每筆含：id(整數)、valid(布林)、store(商家簡稱如全聯/7-11/星巴克/Uber Eats，local類僅寫純縣市簡稱如台中/苗栗)、'
        'title(14字內純品名，勿重複商家名)、unit_price(依常識原價實算之最小單位均價，如 $22.5 / 杯、$88 / 串、$0 / 份，禁止把特價當原價再除2)、tip(20字內第4行攻略，外送僅寫優惠碼與門檻)。\n\n'
        + '\n'.join(lines)
    )
    res = {}
    for mname in ['gemini-3.5-flash-lite', 'gemini-3.8-flash', 'gemini-3.5-flash-lite']:
        try:
            r = client.models.generate_content(model=mname, contents=prompt, config=types.GenerateContentConfig(response_mime_type='application/json'))
            arr = json.loads((r.text or '').strip())
            if isinstance(arr, list):
                for o in arr:
                    idx = int(o.get('id', -1))
                    if 0 <= idx < len(items) and o.get('valid'):
                        res[idx] = o
            if res:
                break
        except Exception:
            time.sleep(4)
    return res

def fetch_deals(history, cfg):
    cache = _load(DEAL_CACHE_FILE, {})
    raw_list, need_ai, seen = [], [], set()
    for cat, q in RSS_QUERIES:
        for it in _rss(q, 8):
            raw = (it.findtext('title') or '').split(' - ')[0].strip()
            desc = re.sub(r'<[^>]+>', '', it.findtext('description') or '').strip()[:120]
            if not raw or raw in seen or any(nk in (raw + desc) for nk in NOISE_KW):
                continue
            if cat == 'gamefree' and any(g in (raw + desc).lower() for g in ('google play', 'android', '安卓')):
                continue
            seen.add(raw)
            did = hashlib.md5(raw.encode('utf-8')).hexdigest()[:12]
            lnk = (it.findtext('link') or '').strip() if cat == 'gamefree' else ''
            item = {'id': did, 'cat': cat, 'raw': raw, 'desc': desc, 'link': lnk}
            raw_list.append(item)
            if did not in cache:
                need_ai.append(item)
    ai_out = _ai_clean_deals(need_ai[:18], cfg.get('gemini_api_key', ''))
    if ai_out:
        for i, it in enumerate(need_ai[:18]):
            cache[it['id']] = ai_out.get(i, {'valid': False})

    deals = []
    for it in raw_list:
        c = cache.get(it['id'])
        if not c or not c.get('valid'):
            continue
        st, tt, up, tp = str(c.get('store', '')), str(c.get('title', '')), str(c.get('unit_price', '')), str(c.get('tip', ''))
        if not st or not tt or not up:
            continue
        tags, is_low = [st], False
        pm = re.search(r'\$(\d+(?:\.\d+)?)', up)
        val = float(pm.group(1)) if pm else 0.0
        if val > 0:
            hk = st + '_' + tt[:10]
            ov = history.get(hk)
            if ov is None or val < ov:
                history[hk] = val
                if ov is not None:
                    is_low = True
                    tags.insert(0, '🏆 史低')
                    _tg('🏆 史低警報：' + st + ' - ' + tt + ' (' + up + ')', cfg)
        card = {'category': it['cat'], 'store': st, 'title': tt, 'unit_price': up, 'tip': tp, 'tags': tags, 'is_low': is_low}
        if it['link']:
            card['link'] = it['link']
        deals.append(card)
    _save(DEAL_CACHE_FILE, dict(list(cache.items())[-300:]))
    return deals
