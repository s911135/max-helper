import os
import re
import json
import time
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, 'data.json')
HISTORY_FILE = os.path.join(BASE_DIR, 'history_prices.json')
CONFIG_FILE = os.path.join(BASE_DIR, 'config.json')

# 嚴格剔除的雜訊關鍵字（不設菸酒過濾限制）
NOISE_KEYWORDS = [
    '5折起', '折起', '抽獎', '有機會', '加價購', '滿額贈',
    'Uber One', 'pandapro', '訂閱制', '會員制', '指定商品'
]

def load_json(path, default_val):
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    return default_val

def save_json(path, data):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def is_noise(title):
    t_low = title.lower()
    for kw in NOISE_KEYWORDS:
        if kw.lower() in t_low:
            return True
    return False

def fetch_web_text(url, timeout=8):
    req = urllib.request.Request(
        url,
        headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0'}
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode('utf-8', errors='ignore')

def query_orig_price_online(product_name):
    """標題與內文未寫原價時，即時線上反查該商品台灣通路定價"""
    try:
        q = urllib.parse.quote(f'{product_name} 原價 OR 定價 OR 售價')
        url = f'https://duckduckgo.com{q}'
        html = fetch_web_text(url, timeout=6)
        clean = re.sub(r'<[^>]+>', ' ', html)
        # 提取搜尋摘要中緊跟在 原價/定價/售價/$ 後方的合理價格 (10 ~ 9999 元)
        matches = re.findall(r'(?:原價|定價|售價|NT\$|\$)\s*(\d{2,4})\s*(?:元)?', clean)
        prices = [int(x) for x in matches if 10 <= int(x) <= 9999]
        if prices:
            # 取出現頻率最高的眾數作為真實原價
            return float(max(set(prices), key=prices.count))
    except Exception:
        pass
    return 0.0

def resolve_orig_price(title, summary_text, clean_name):
    # 1. 優先從標題與文章摘要抓取明確標示的「原價/定價」
    combined = f'{title} {summary_text}'
    m = re.search(r'(?:原價|定價|市價)[^\d]{0,3}(\d{2,4})', combined)
    if m:
        return float(m.group(1))
    # 2. 若內文也沒寫，即時上網反查該純品名原價
    return query_orig_price_online(clean_name)

def calc_unit_price(title, summary_text, clean_name, category):
    if category in ('free', 'gamefree'):
        return '$0 免費領', 0.0

    orig = resolve_orig_price(title, summary_text, clean_name)
    if orig <= 0:
        return '', 0.0

    # 判定最小可用單位
    unit = '件'
    if any(k in clean_name for k in ['咖啡', '美式', '拿鐵', '那堤', '飲品', '紅茶', '奶茶', '手搖']):
        unit = '杯'
    elif '衛生紙' in clean_name:
        unit = '串'
    elif any(k in clean_name for k in ['鮮乳', '牛奶', '茶', '汽水', '礦泉水']):
        unit = '瓶'
    elif any(k in clean_name for k in ['泡麵', '麵', '水餃', '便當', '炸雞', '漢堡']):
        unit = '份'

    # 計算包裝內含入數（如 12包、18入、6瓶，有標示則再除以入數得最小單位）
    pack_count = 1
    m_pack = re.search(r'(\d+)\s*(?:入|包|瓶|罐|杯)', clean_name)
    if m_pack and unit != '串':
        pack_count = max(1, int(m_pack.group(1)))

    # 買一送一（實算 5 折）
    if '買一送一' in title or '買1送1' in title:
        avg = round((orig / 2.0) / pack_count, 1)
        return f'${int(avg) if avg.is_integer() else avg} / {unit}', avg

    # 半價 / 5折
    if '半價' in title or '5折' in title:
        avg = round((orig * 0.5) / pack_count, 1)
        return f'${int(avg) if avg.is_integer() else avg} / {unit}', avg

    # 明確折數（量販/超商限 <= 5折，外送限 <= 6折）
    m_disc = re.search(r'(\d(?:\.\d)?)\s*折', title)
    if m_disc:
        disc = float(m_disc.group(1))
        max_disc = 6.0 if category == 'delivery' else 5.0
        if disc <= max_disc:
            avg = round((orig * (disc / 10.0)) / pack_count, 1)
            return f'${int(avg) if avg.is_integer() else avg} / {unit}', avg

    return '', 0.0
# 台灣本島純縣市白名單（已排除外島，不加區名、不加「縣/市」）
TW_CITIES = [
    '台北', '新北', '桃園', '台中', '台南', '高雄',
    '基隆', '新竹', '嘉義', '苗栗', '彰化', '南投',
    '雲林', '屏東', '宜蘭', '花蓮', '台東'
]

# 量販與超商真實品牌對照（舊名自動正規化為最新品牌名）
BRAND_MAP = {
    'px': [
        ('全聯', ['全聯']),
        ('萬家福', ['萬家福', '家樂福']),
        ('大潤發', ['大潤發']),
        ('愛買', ['愛買']),
        ('好市多', ['好市多', 'Costco'])
    ],
    'cvs': [
        ('7-11', ['7-11', '7-ELEVEN', '小七']),
        ('全家', ['全家', 'FamilyMart']),
        ('萊爾富', ['萊爾富', 'Hi-Life']),
        ('OK超商', ['OK超商', 'OKmart']),
        ('星巴克', ['星巴克', 'Starbucks'])
    ],
    'delivery': [
        ('Uber Eats', ['Uber Eats', 'UberEats', '吳柏毅']),
        ('foodpanda', ['foodpanda', '熊貓'])
    ],
    'gamefree': [
        ('Steam', ['Steam']),
        ('Epic Games', ['Epic Games', 'Epic']),
        ('iOS App Store', ['iOS', 'App Store']),
        ('Android Google Play', ['Android', 'Google Play'])
    ]
}

def detect_category_and_store(title, summary):
    text = f'{title} {summary}'
    low = text.lower()

    if any(k in low for k in ['限免', '限時免費', '喜加一']) and any(
        p in low for p in ['steam', 'epic', 'ios', 'app store', 'android', 'google play', '遊戲', 'app']
    ):
        for brand, kws in BRAND_MAP['gamefree']:
            if any(k.lower() in low for k in kws):
                return 'gamefree', brand
        return 'gamefree', '限時免費'

    for brand, kws in BRAND_MAP['delivery']:
        if any(k.lower() in low for k in kws):
            return 'delivery', brand

    if any(k in text for k in ['免費領', '免費兌換', '0元', '$0', '免費送']) and not any(
        x in text for x in ['買一送一', '買1送1', '滿', '抽']
    ):
        for cat in ('px', 'cvs'):
            for brand, kws in BRAND_MAP[cat]:
                if any(k.lower() in low for k in kws):
                    return 'free', brand
        if 'line' in low:
            return 'free', 'LINE 禮物'
        return 'free', '官方活動'

    for brand, kws in BRAND_MAP['px']:
        if any(k.lower() in low for k in kws):
            return 'px', brand

    for brand, kws in BRAND_MAP['cvs']:
        if any(k.lower() in low for k in kws):
            return 'cvs', brand

    for city in TW_CITIES:
        alt = city.replace('台', '臺')
        if city in text or alt in text:
            return 'local', city

    return '', ''

def extract_clean_title(raw_title, store):
    t = re.sub(r'^【[^】]+】\s*', '', raw_title)
    t = re.sub(r'^\[[^\]]+\]\s*', '', t)
    for prefix in [store, '家樂福']:
        if prefix and t.startswith(prefix):
            t = t[len(prefix):].lstrip(' ：:｜|-')
    t = re.split(r'[！!｜|]', t)[0].strip()
    return t[:42]

def build_tip_and_tags(title, summary, category, is_low):
    text = f'{title} {summary}'
    tags = []
    if is_low:
        tags.append('🏆 史低')

    if '買一送一' in text or '買1送1' in text:
        tags.append('買一送一')
    elif '半價' in text or '5折' in text:
        tags.append('5折')
    elif category == 'delivery':
        m = re.search(r'(\d(?:\.\d)?)\s*折', text)
        if m:
            tags.append(f'{m.group(1)}折')

    pay_tools = ['全支付', 'PX Pay', '全盈+PAY', 'OPEN錢包', 'LINE Pay', '街口支付', '台新Pay', '聯邦吉鶴卡', '玉山Wallet']
    found_pays = [p for p in pay_tools if p.lower() in text.lower()]
    for fp in found_pays[:2]:
        tags.append(fp)

    tips = []
    if found_pays:
        pay_str = '/'.join(found_pays[:2])
        # 從內文抓取支付工具實際加碼 % 數或折抵金額，不瞎編
        m_pct = re.search(r'(?:再折|回饋|現折|享)\s*(\d+(?:\.\d+)?%)', text)
        m_amt = re.search(r'(?:再折|現折|折抵)\s*(\d+\s*元)', text)
        if m_pct:
            tips.append(f'搭配 {pay_str} 再折{m_pct.group(1)}')
        elif m_amt:
            tips.append(f'搭配 {pay_str} 再折{m_amt.group(1)}')
        else:
            tips.append(f'搭配 {pay_str} 享額外點數回饋')

    if category == 'delivery':
        m_code = re.search(r'(?:優惠碼|折扣碼|輸入)[：:\s【\[]*([A-Za-z0-9]{4,15})', text)
        if m_code:
            tips.append(f'輸入優惠碼【{m_code.group(1)}】')
        tips.append('台中地區可使用')
    elif category == 'free':
        tips.append('免消費直接領取・數量有限')
    elif '平日' in text or '週一至週四' in text:
        tips.append('限平日指定時段使用')

    return '｜'.join(tips), tags
RSS_FEEDS = [
    'https://https://google.com' + urllib.parse.quote('全聯 OR 萬家福 OR 買一送一 OR 5折 when:2d') + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant',
    'https://https://google.com' + urllib.parse.quote('7-11 OR 全家 OR 星巴克 買一送一 OR 咖啡 when:2d') + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant',
    'https://https://google.com' + urllib.parse.quote('Uber Eats OR foodpanda 優惠碼 OR 折 when:2d') + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant',
    'https://https://google.com' + urllib.parse.quote('LINE POINTS 免費 OR 免費領 when:2d') + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant',
    'https://https://google.com' + urllib.parse.quote('Steam OR Epic OR iOS OR Android 限時免費 OR 喜加一 when:2d') + '&hl=zh-TW&gl=TW&ceid=TW:zh-Hant'
]

def send_tg_alert(msg):
    cfg = load_json(CONFIG_FILE, {})
    token = cfg.get('tg_bot_token', '')
    chat_id = cfg.get('tg_chat_id', '')
    if not token or not chat_id:
        return
    try:
        url = f'https://api.telegram.org/bot{token}/sendMessage'
        payload = urllib.parse.urlencode({'chat_id': chat_id, 'text': msg}).encode('utf-8')
        req = urllib.request.Request(url, data=payload)
        urllib.request.urlopen(req, timeout=8)
    except Exception:
        pass

def check_and_record_low(store, clean_name, avg_price, unit_str):
    if avg_price <= 0:
        return False
    history = load_json(HISTORY_FILE, {})
    key = f'{store}_{clean_name}'
    record = history.get(key)
    is_new_low = False

    if record is None:
        history[key] = {'min_price': avg_price, 'notified': False}
    elif avg_price < record.get('min_price', 999999):
        history[key] = {'min_price': avg_price, 'notified': True}
        is_new_low = True
        send_tg_alert(f'🏆 歷史低價警報\n通路：{store}\n品項：{clean_name}\n實算均價：{unit_str}')

    save_json(HISTORY_FILE, history)
    return is_new_low

def parse_rss_items():
    deals = []
    seen = set()
    for feed_url in RSS_FEEDS:
        try:
            xml_text = fetch_web_text(feed_url, timeout=10)
            root = ET.fromstring(xml_text)
        except Exception:
            continue

        for item in root.findall('.//item'):
            raw_title = (item.findtext('title') or '').strip()
            link = (item.findtext('link') or '').strip()
            desc_html = item.findtext('description') or ''
            summary = re.sub(r'<[^>]+>', ' ', desc_html).strip()

            if not raw_title or is_noise(raw_title):
                continue

            cat, store = detect_category_and_store(raw_title, summary)
            if not cat:
                continue

            clean_name = extract_clean_title(raw_title, store)
            dedup_key = f'{store}_{clean_name}'
            if not clean_name or dedup_key in seen:
                continue
            seen.add(dedup_key)

            unit_str, avg_val = calc_unit_price(raw_title, summary, clean_name, cat)
            if not unit_str:
                continue

            is_low = check_and_record_low(store, clean_name, avg_val, unit_str) if cat in ('px', 'cvs') else False
            tip, tags = build_tip_and_tags(raw_title, summary, cat, is_low)

            deadline = ''
            m_end = re.search(r'(\d{1,2}/\d{1,2}(?:\s*\d{1,2}:\d{2})?)\s*(?:止|截止)', f'{raw_title} {summary}')
            if m_end:
                deadline = f'{m_end.group(1)} 止'

            deals.append({
                'category': cat,
                'store': store,
                'title': clean_name,
                'unit_price': unit_str,
                'tip': tip,
                'tags': tags,
                'deadline': deadline,
                'url': link if cat == 'gamefree' else ''
            })
    return deals

def main():
    old_data = load_json(DATA_FILE, {})
    deals = parse_rss_items()
    now_str = datetime.now().strftime('%m/%d %H:%M')
    out = {
        'updated_at': now_str,
        'deals': deals,
        'stocks': old_data.get('stocks', {}),
        'news': old_data.get('news', [])
    }
    save_json(DATA_FILE, out)
    print(f'[{now_str}] 完成更新，共收錄 {len(deals)} 筆有效優惠')

if __name__ == '__main__':
    main()
