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
    queries = [
        ("px", "全聯", "全聯 買一送一 買1送1 5折"),
        ("px", "量販賣場", "家樂福 大潤發 愛買 買一送一 5折"),
        ("cvs", "7-11", "7-11 買一送一 咖啡 優惠"),
        ("cvs", "全家", "全家 買一送一 霜淇淋 咖啡"),
        ("free", "免費好康", "LINE POINTS 免費領 兌換碼 0元"),
        ("delivery", "Uber Eats", "Uber Eats 優惠碼 5折 6折"),
        ("local", "地區限定", "台北 新北 桃園 新竹 買一送一 平日優惠"),
        ("local", "地區限定", "台中 彰化 南投 苗栗 買一送一 平日優惠"),
        ("local", "地區限定", "台南 高雄 屏東 嘉義 買一送一 平日優惠"),
        ("local", "地區限定", "宜蘭 花蓮 台東 買一送一 平日優惠"),
        ("freebie", "限免情報", "Steam Epic iOS 限時免費 領取")
    ]
    raw_lines = []
    for cat, store, q in queries:
        feed = feedparser.parse(gnews_rss(q))
        for e in feed.entries[:6]:
            title = e.title.split(" - ")[0].strip()
            if any(b in title for b in BAN_DEAL):
                continue
            if cat not in ["free", "freebie"] and not any(k in title for k in ["買一送一", "買1送1", "5折", "半價", "6折", "優惠碼"]):
                continue
            rid = hashlib.md5(title.encode()).hexdigest()[:12]
            raw_lines.append({"id": rid, "cat": cat, "store": store, "title": title, "url": find_direct_claim_url(store, title) if cat == "freebie" else ""})
    need_ai = [r for r in raw_lines if r["id"] not in DEAL_CACHE and r["cat"] != "freebie"][:18]
    if need_ai and client:
        try:
            prompt = (
                "請將以下台灣優惠新聞標題拆解成「具體單項商品卡」，只挑具體單項商品，嚴禁百項/多款/全館籠統標題！且必須數學實算折扣<=55折(如買1送1/買2送2/半價)，買5送2或第2件8折或10元多一杯這類超過55折的一律丟棄！"
                "若優惠限特定台灣縣市（如台北/台中/南投/高雄等），請填入 city 欄位（2字縣市名，全國通用則填空字串）。"
                "嚴格回傳 JSON 陣列，每項格式為："
                "{\"id\":\"原id\",\"city\":\"縣市名或空字串\",\"store\":\"真實商家如7-11/全家/全聯/星巴克/Uber Eats/具體店名\",\"title\":\"乾淨單項商品名稱與規格(18字內)\",\"orig\":原價數字(無則0),\"unit\":純活動折後單件均價數字(無則0),\"unit_name\":\"杯或件或串或餐\",\"pay_tip\":\"可疊加支付與%數如全支付再折4%\"}"
                + "\n" + json.dumps([{"id": x["id"], "store": x["store"], "title": x["title"]} for x in need_ai], ensure_ascii=False)
            )
            resp = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt)
            txt = re.sub(r"^```json|```$", "", resp.text.strip()).strip()
            for item in json.loads(txt):
                DEAL_CACHE[item["id"]] = item
        except Exception as ex:
            print("優惠單品拆解備援:", ex)

    candidates = []
    for dm in parse_dm_images(client):
        st = dm.get("store", "全聯")
        city = dm.get("city", "") or detect_city(st + dm.get("title", ""))
        candidates.append({
            "cat": "local" if city else "px",
            "city": city, "store": st, "title": dm.get("title", ""),
            "orig": float(dm.get("orig") or 0), "unit": float(dm.get("unit") or 0),
            "unit_name": dm.get("unit_name", "件"), "pay_tip": dm.get("pay_tip", "全支付再折4%"), "url": ""
        })

    for r in raw_lines:
        if r["cat"] == "freebie":
            candidates.append({"cat": "freebie", "city": "", "store": r["store"], "title": r["title"], "orig": 0, "unit": 0, "unit_name": "", "pay_tip": "", "url": r["url"]})
            continue
        ai = DEAL_CACHE.get(r["id"])
        if isinstance(ai, dict) and ai.get("title"):
            st = ai.get("store") or r["store"]
            city = (ai.get("city") or "").strip() or detect_city(r["title"] + st)
            cat = "local" if city else ("cvs" if any(x in st for x in ["7-11","全家","萊爾富","OK","美廉社","超商"]) else ("px" if any(x in st for x in ["全聯","家樂福","大潤發","愛買","好市多","賣場","超市"]) else r["cat"]))
            candidates.append({
                "cat": cat, "city": city, "store": st, "title": ai["title"],
                "orig": float(ai.get("orig") or 0), "unit": float(ai.get("unit") or 0),
                "unit_name": ai.get("unit_name", "件"), "pay_tip": ai.get("pay_tip", ""), "url": ""
            })

    deals = []
    seen_titles = set()
    for c in candidates:
        t = c["title"].strip()
        if not t or t in seen_titles or any(x in t for x in ["百項","百款","多款","全館","買5送","第2件8折","8折","9折","10元多一杯"]): continue
        if c["cat"] not in ["free","freebie"] and c["orig"]>0 and c["unit"]>0 and (c["unit"]/c["orig"])>0.55: continue
        seen_titles.add(t)
        unit, orig, st, cat, city = c["unit"], c["orig"], c["store"], c["cat"], c["city"]
        disp_store = f"{city}｜{st}" if (city and city not in st) else st
        key = hashlib.md5((st + "_" + t[:12]).encode()).hexdigest()[:10]
        is_atl = False
        hist_note = ""

        if unit > 0 and cat != "freebie":
            if key not in HIST:
                mkt_low = fetch_market_low(t, unit)
                HIST[key] = mkt_low if mkt_low else unit
            old_low = HIST[key]
            if unit < old_low:
                is_atl = True
                hist_note = f"破全市場史低 ${old_low}"
                HIST[key] = unit
                send_tg(f"🏆 史低優惠警報：【{disp_store}】{t}\n純活動均價：${unit}（原全市場史低 ${old_low}）")
            else:
                hist_note = f"史低 ${old_low}"

        tags = []
        if is_atl:
            tags.append("🏆 史低")
        tip=c["pay_tip"] or ("全支付再折4%" if "全聯" in st else ("全盈+PAY/LINE Pay再折5%" if cat=="cvs" else ("外送卡再折5%" if cat=="delivery" else "")))
        if tip:
            tags.append(tip)
        elif cat == "free":
            tags.append("$0免任務")

        price_str = f"${unit:g} / {c['unit_name'] or '件'}" if unit > 0 else ("$0 免費領" if cat == "free" else ("限時免費" if cat == "freebie" else "5折起"))
        tip_txt = c["pay_tip"] or ("全支付再折4%" if cat=="px" else ("全盈+PAY/LINE Pay再折5%" if cat=="cvs" else ("外送卡再折5%" if cat=="delivery" else "免訂閱制")))
        base_txt = f"原價 ${int(orig)}｜" if orig > 0 else ""
        detail_str = ("🏆 史低｜" if is_atl else "") + (f"原價 ${int(orig)}" if orig>0 else "限時領取")

        deals.append({
            "id": key, "cat": cat, "store": disp_store, "title": t,
            "price": price_str, "detail": detail_str,
            "tags": tags, "is_atl": is_atl, "url": c["url"]
        })

    save_json("history_prices.json", HIST)
    save_json("deal_cache.json", DEAL_CACHE)
    deals.sort(key=lambda x: (0 if "全聯" in x["store"] else 1, 0 if x["is_atl"] else 1))
    return deals
BLACK_NEWS = ["互嗆", "砲轟", "酸爆", "怒批", "網軍", "側翼", "穿搭", "私生活花邊", "緋聞"]
WHITE_NEWS = ["通過", "三讀", "新制", "辭職", "逝世", "辭世", "調查", "股價", "董事會", "國安", "併購", "財報"]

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
