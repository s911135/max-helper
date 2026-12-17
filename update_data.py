from page1_helper import get_article_text, find_direct_claim_url
# -*- coding: utf-8 -*-
import os, re, glob, json, hashlib, subprocess
from datetime import datetime, timedelta
import requests, feedparser

BASE_DIR = r"D:\max-helper"
DM_DIR = os.path.join(BASE_DIR, "dm")
os.makedirs(DM_DIR, exist_ok=True)
os.chdir(BASE_DIR)

def load_json(name, default):
    p = os.path.join(BASE_DIR, name)
    if os.path.exists(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default

def save_json(name, data):
    with open(os.path.join(BASE_DIR, name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

CFG = load_json("config.json", {})
HIST = load_json("history_prices.json", {})
CACHE = load_json("news_cache.json", {})
DEAL_CACHE = load_json("deal_cache.json", {})

def get_gemini():
    ky = CFG.get("gemini_api_key", "")
    if not ky:
        return None
    from google import genai
    return genai.Client(api_key=ky)

def send_tg(msg):
    tk, cid = CFG.get("tg_token", ""), CFG.get("tg_chat_id", "")
    if not tk or not cid:
        return
    try:
        u = "https://api." + "telegram.org/bot" + tk + "/sendMessage"
        requests.post(u, json={"chat_id": cid, "text": msg}, timeout=8)
    except Exception:
        pass

def fetch_market():
    idx = {"tse": {"val": "0.00", "chg": "0.00", "pct": "0.00%"},
           "otc": {"val": "0.00", "chg": "0.00", "pct": "0.00%"},
           "vol": "0億", "up_down": "0 / 0"}
    try:
        u = "https://mis." + "twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_t00.tw|otc_o00.tw"
        r = requests.get(u, timeout=8).json()
        for m in r.get("msgArray", []):
            z, y = float(m.get("z") or m.get("y") or 0), float(m.get("y") or 0)
            diff = z - y
            pct = (diff / y * 100) if y else 0
            k = "tse" if m.get("c") == "t00" else "otc"
            idx[k] = {"val": f"{z:,.2f}", "chg": f"{diff:+.2f}", "pct": f"{pct:+.2f}%"}
            if k == "tse":
                idx["vol"] = f"{int(float(m.get('v', 0))/100)}億"
    except Exception:
        pass

    stocks = []
    watch = CFG.get("watchlist", ["2330", "0050"])
    alerts = CFG.get("price_alerts", {})
    try:
        import shioaji as sj
        api = sj.Shioaji(simulation=False)
        api.login(api_key=CFG["sj_api_key"], secret_key=CFG["sj_secret_key"])
        contracts = []
        for code in watch:
            c = api.Contracts.Stocks.TSE.get(code) or api.Contracts.Stocks.OTC.get(code)
            if c:
                contracts.append(c)
        snaps = api.snapshots(contracts) if contracts else []
        for s in snaps:
            c_obj = api.Contracts.Stocks.TSE.get(s.code) or api.Contracts.Stocks.OTC.get(s.code)
            mkt = "TSE" if api.Contracts.Stocks.TSE.get(s.code) else "OTC"
            name = c_obj.name if c_obj else s.code
            price, ref = float(s.close), float(s.reference)
            diff = price - ref
            pct = (diff / ref * 100) if ref else 0
            stocks.append({"code": s.code, "name": name, "mkt": mkt,
                           "price": f"{price:,.1f}", "diff": diff, "pct": f"{pct:+.2f}%"})
            if s.code in alerts:
                rule = alerts[s.code]
                if ("high" in rule and price >= rule["high"]) or ("low" in rule and price <= rule["low"]):
                    send_tg(f"📈 股價到價警報：{name}({s.code}) 現價 {price} ({pct:+.2f}%)")
        api.logout()
    except Exception:
        pass
    return idx, stocks

BAN_DEAL = ["Uber One", "pandapro", "蝦皮VIP", "付費會員", "訂閱制", "香菸", "紙菸", "電子煙", "內行主婦", "店員偷偷", "網友推爆"]
TW_CITIES = ["台北", "新北", "基隆", "桃園", "新竹", "苗栗", "台中", "彰化", "南投", "雲林", "嘉義", "台南", "高雄", "屏東", "宜蘭", "花蓮", "台東", "澎湖", "金門", "馬祖"]

def gnews_rss(q):
    b = "https://news.google" + ".com/rss/search?q="
    return b + requests.utils.quote(q) + "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"
def detect_city(text):
    for c in TW_CITIES:
        if c in text:
            return c
    return ""

def fetch_market_low(kw, ref_u):
    ps = []
    hdr = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    clean = re.sub(r"[！!？?「」【】()（）\d+元折買一送1/件杯串盒包]", " ", kw).strip()[:14]
    q = requests.utils.quote(clean)
    if not q or ref_u <= 0:
        return None
    urls = [
        "https://biggo" + ".com.tw/s/" + q,
        "https://feebee" + ".com.tw/s/" + q
    ]
    for u in urls:
        try:
            t = requests.get(u, headers=hdr, timeout=5).text
            for m in re.findall(r'(?:"price"|data-price)\s*[:=]\s*["\']?(\d+(?:\.\d+)?)', t):
                v = float(m)
                if ref_u * 0.55 <= v <= ref_u * 1.35:
                    ps.append(v)
        except Exception:
            pass
    try:
        feed = feedparser.parse(gnews_rss(clean + " 歷史低價 特價"))
        for e in feed.entries[:4]:
            for m in re.findall(r"(\d{2,4})\s*元", e.title):
                v = float(m)
                if ref_u * 0.55 <= v <= ref_u * 1.35:
                    ps.append(v)
    except Exception:
        pass
    return min(ps) if ps else None

def parse_dm_images(client):
    items = []
    if not client:
        return items
    imgs = []
    for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
        imgs.extend(glob.glob(os.path.join(DM_DIR, ext)))
    for img_path in imgs[:5]:
        raw_bytes = open(img_path, "rb").read()
        fhash = "dm_" + hashlib.md5(raw_bytes).hexdigest()[:12]
        if fhash in DEAL_CACHE:
            items.extend(DEAL_CACHE[fhash])
            continue
        try:
            from google.genai import types
            mime = "image/png" if img_path.lower().endswith(".png") else "image/jpeg"
            prompt = (
                "你是台灣精打細算採購專家。請解析這張大賣場 DM 圖片，只挑出「買一送一」或「實算 5 折以內」的具體單項商品。"
                "嚴格回傳 JSON 陣列，每項格式為："
                "{\"store\":\"全聯或家樂福或大潤發\",\"city\":\"若有限定縣市填2字縣市名否則空字串\",\"title\":\"完整品牌品名與規格\",\"orig\":原價數字,\"unit\":純活動折後單件均價數字,\"unit_name\":\"件或串或盒或瓶\",\"pay_tip\":\"例如全支付再折4%\"}"
            )
            resp = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=[types.Part.from_bytes(data=raw_bytes, mime_type=mime), prompt]
            )
            txt = re.sub(r"^```json|```$", "", resp.text.strip()).strip()
            parsed = json.loads(txt)
            DEAL_CACHE[fhash] = parsed
            items.extend(parsed)
        except Exception as ex:
            print("DM 視覺解析略過:", ex)
    return items

def fetch_deals(client):
    cache = load_json('deal_cache.json', [])
    hist = load_json('history_prices.json', {})
    qs = [('px','全聯買一送一'),('px','家樂福買一送一'),('cvs','7-11買一送一'),('cvs','全家買一送一'),('free','LINE POINTS免費領'),('delivery','UberEats優惠碼'),('delivery','foodpanda優惠碼'),('local','台灣平日買一送一'),('gamefree','Steam限免'),('gamefree','Epic限免')]
    raw = []
    for c, q in qs:
        items = gnews_rss(q) or gnews_rss(urllib.parse.quote(q))
        for it in items[:6]:
            t = it if isinstance(it, str) else it.get('title', '')
            if t and not any(x in t for x in ['Uber One','pandapro','訂閱']):
                raw.append(f'[{c}] {t}')
    print('RAW_COUNT:', len(raw))
    deals = []
    if client and raw:
        prompt = '你是台灣優惠整理助手。請從以下60則新聞標題中，抽出15~25筆真實買一送一、半價、免費領或遊戲限免情報，返回純JSON陣列(不得為空)。規則：1.cat沿用標題前的分類代碼(px/cvs/free/delivery/local/gamefree)；2.store寫實際店名或平台(local僅寫縣市簡稱如台中、苗栗；gamefree寫Steam/Epic/iOS/Android)；3.title寫標題裡的真實商品、餐點或遊戲名(若標題寫全館或咖啡就寫精選商品/美式咖啡)；4.price寫單價或折扣(如$22.5/杯、買一送一、6折、$0限免，delivery需含運費達6折內且台中可用)；5.detail寫搭配何種支付或優惠碼更省錢(delivery註明台中台用)，tags寫1~2標籤。欄位:cat,store,title,price,unit_price(數字無則0),detail,tags\n'+'\n'.join(raw[:60])
        try:
            r = client.models.generate_content(model='gemini-3.5-flash-lite', contents=prompt).text.strip()
            arr = json.loads(r[r.find('['):r.rfind(']')+1])
            for idx, it in enumerate(arr):
                tt = str(it.get('title','')).strip()
                pr = str(it.get('price','')).strip()
                if not tt or tt in ('品名','商品名') or not pr: continue
                k = f'{it.get("store")}_{tt}'
                up = float(it.get('unit_price',0) or 0)
                atl = False
                if up > 0:
                    old = hist.get(k)
                    if old is None or up < old:
                        hist[k] = up
                        if old is not None:
                            atl = True
                deals.append({'id':f'd_{idx}','cat':it.get('cat','px'),'store':it.get('store',''),'title':tt,'price':pr,'detail':it.get('detail',''),'tags':it.get('tags',[])[:2],'is_atl':atl})
        except Exception as e:
            print('DEAL_ERR:', e)
    print('DEALS_COUNT:', len(deals))
    if deals:
        save_json('deal_cache.json', deals)
        save_json('history_prices.json', hist)
    return deals or cache

BLACK_NEWS = ['星座','運勢','八卦','緋聞','葉配','廣編']
WHITE_NEWS = ['股','台積電','ETF','AI','半導體','聯準會','央行','台灣','台中','美股','優惠']

def pass_news_filter(title):
    if any(w in title for w in WHITE_NEWS):
        return True
    if any(b in title for b in BLACK_NEWS):
        return False
    return True

def fetch_news(client):
    sources = [
        ("tw", gnews_rss("台灣 財經 政策 新制")),
        ("tw", "https://news.pts." + "org.tw/xml/newsfeed.xml"),
        ("intl", "https://feeds.bbci." + "co.uk/zhongwen/trad/rss.xml"),
        ("yt", gnews_rss("財經 趨勢 深度解析 YouTube"))
    ]
    now = datetime.now()
    cutoff = (now - timedelta(hours=72)).timestamp()
    pool = [n for n in load_json("data.json", {}).get("news", []) if n.get("ts", 0) >= cutoff]
    seen_ids = {n["id"] for n in pool}
    seen_titles = [n["title"][:12] for n in pool]

    fresh = []
    for cat, rss in sources:
        feed = feedparser.parse(rss)
        for e in feed.entries[:10]:
            t = e.title.split(" - ")[0].strip()
            if not pass_news_filter(t) or any(t[:12] == st for st in seen_titles):
                continue
            nid = hashlib.md5(t.encode()).hexdigest()[:12]
            if nid in seen_ids:
                continue
            seen_ids.add(nid)
            seen_titles.append(t[:12])
            raw_desc = re.sub(r"<[^>]+>", "", getattr(e, "summary", ""))[:180]
            fresh.append({"id": nid, "cat": cat, "title": t, "raw": raw_desc, "ts": now.timestamp(),
                          "time": now.strftime("%m/%d %H:%M")})

    to_ai = [x for x in fresh if x["id"] not in CACHE][:10]
    if to_ai and client:
        try:
            prompt = ("請將以下台灣與國際新聞轉為台灣日常白話文，禁止翻譯腔與金融八股。"
                      "嚴格回傳 JSON 陣列，每項格式為 {\"id\":\"...\",\"summary\":\"30字內白話結論\",\"points\":[\"重點1\",\"重點2\",\"重點3\"]}：\n"
                      + json.dumps([{"id": x["id"], "title": x["title"], "text": x["raw"]} for x in to_ai], ensure_ascii=False))
            resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
            txt = re.sub(r"^```json|```$", "", resp.text.strip()).strip()
            for item in json.loads(txt):
                CACHE[item["id"]] = {"summary": item.get("summary", ""), "points": item.get("points", [])}
            save_json("news_cache.json", CACHE)
        except Exception as ex:
            print("AI 打包備援模式:", ex)

    new_cards = []
    for x in fresh:
        ai = CACHE.get(x["id"])
        summary = ai["summary"] if ai and ai.get("summary") else (x["raw"][:65] + "..." if x["raw"] else "點擊檢視重點快訊")
        points = ai["points"] if ai and ai.get("points") else [x["raw"][:90] or x["title"]]
        new_cards.append({"id": x["id"], "cat": x["cat"], "title": x["title"],
                          "summary": summary, "points": points, "ts": x["ts"], "time": x["time"]})
    return (new_cards + pool)[:220]

def main():
    client = get_gemini()
    idx, stocks = fetch_market()
    deals = fetch_deals(client)
    news = fetch_news(client)
    data = {
        "updated_at": datetime.now().strftime("%Y/%m/%d %H:%M"),
        "indices": idx,
        "stocks": stocks,
        "deals": deals,
        "news": news
    }
    save_json("data.json", data)
    try:
        subprocess.run(["git", "add", "data.json", "index.html", "update_data.py", ".gitignore"], check=False)
        subprocess.run(["git", "commit", "-m", f"update {data['updated_at']}"], check=False)
        subprocess.run(["git", "push"], check=False)
    except Exception:
        pass
    print("v0.2.1 資料更新與雲端推送完成:", data["updated_at"])

if __name__ == "__main__":
    main()
