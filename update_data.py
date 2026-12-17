# -*- coding: utf-8 -*-
import os, re, json, hashlib, subprocess
from datetime import datetime, timedelta
import requests, feedparser

BASE_DIR = r"D:\max-helper"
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

def send_tg(msg):
    tk, cid = CFG.get("tg_token", ""), CFG.get("tg_chat_id", "")
    if not tk or not cid:
        return
    try:
        api_url = "https://" + "api.telegram.org/bot" + tk + "/sendMessage"
        requests.post(api_url, json={"chat_id": cid, "text": msg}, timeout=8)
    except Exception:
        pass

# --- 1. 大盤與永豐 Shioaji 報價 + 到價推播 ---
def fetch_market():
    idx = {"tse": {"val": "0.00", "chg": "0.00", "pct": "0.00%"},
           "otc": {"val": "0.00", "chg": "0.00", "pct": "0.00%"},
           "vol": "0億", "up_down": "0 / 0"}
    try:
        twse_url = "https://twse.com.tw/stock/api/getStockInfo.jsp?ex_ch=tse_t00.tw|otc_o00.tw"
        r = requests.get(twse_url, timeout=8).json()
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

# --- 2. 每日優惠（零售5折/外送6折/疊加回饋/排除訂閱制/史低TG推播） ---
BAN_DEAL = ["Uber One", "pandapro", "蝦皮VIP", "付費會員", "訂閱制", "香菸", "紙菸", "電子煙"]

def gnews_rss(q):
    base = "https://news."+"https://google.com"
    return base + requests.utils.quote(q) + "&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"

def fetch_deals():
    queries = [
        ("px", "全聯", "全聯 買一送一 5折"),
        ("cvs", "7-11", "7-11 買一送一 咖啡 優惠"),
        ("cvs", "全家", "全家 買一送一 霜淇淋 咖啡"),
        ("free", "免費好康", "LINE POINTS 免費領 兌換碼 0元"),
        ("delivery", "Uber Eats", "Uber Eats 優惠碼 5折 6折"),
        ("local", "台中/苗栗", "台中 苗栗 買一送一 平日優惠"),
        ("freebie", "限免情報", "Steam Epic iOS 限時免費 領取")
    ]
    deals = []
    for cat, store, q in queries:
        feed = feedparser.parse(gnews_rss(q))
        for e in feed.entries[:6]:
            title = e.title.split(" - ")[0].strip()
            if any(b in title for b in BAN_DEAL):
                continue
            m = re.search(r"(\d{2,4})\s*元", title)
            orig = float(m.group(1)) if m else 0
            ratio = 0.6 if cat == "delivery" else 0.5
            bonus = 0.96 if "全聯" in store else (0.95 if cat == "cvs" else 1.0)
            unit = round(orig * ratio, 1) if orig > 0 else 0; pay_unit = round(unit * bonus, 1) if bonus < 1.0 else 0
            is_atl = False
            key = hashlib.md5(title[:14].encode()).hexdigest()[:10]
            if unit > 0 and unit <= HIST.get(key, 99999):
                is_atl = True
                if unit < HIST.get(key, 99999):
                    send_tg(f"🏆 史低優惠警報：【{store}】{title}\n實算均價：${unit}")
                HIST[key] = unit
            
            tags = []
            if is_atl and cat != "freebie":
                tags.append("🏆 史低")
            if "全聯" in store:
                tags.append("全支付再折4%")
            elif cat == "cvs":
                tags.append("全盈+PAY/LINE Pay再折5%")
            elif cat == "delivery":
                tags.append("含運6折內")
            elif cat == "free":
                tags.append("$0免任務")
            deals.append({
                "id": key, "cat": cat, "store": store, "title": title,
                "price": f"${unit} / 件" if unit > 0 else ("免費領取" if cat in ["free", "freebie"] else "5折起"),
                "detail": f"原價 ${int(orig)} 折後均價" + (f"｜搭支付約 ${pay_unit}" if pay_unit > 0 else "") if orig > 0 else "免訂閱制・門市/活動優惠",
                "tags": tags, "is_atl": is_atl, "url": e.link if cat == "freebie" else ""
            })
    save_json("history_prices.json", HIST)
    deals.sort(key=lambda x: (0 if "全聯" in x["store"] else 1, 0 if x["is_atl"] else 1))
    return deals

# --- 3. 要聞速讀（三道規則過濾 + 單次打包 Gemini 2.5 Flash + 72H保留池） ---
BLACK_NEWS = ["互嗆", "砲轟", "酸爆", "怒批", "網軍", "側翼", "穿搭", "私生活花邊", "緋聞"]
WHITE_NEWS = ["通過", "三讀", "新制", "辭職", "逝世", "辭世", "調查", "股價", "董事會", "國安", "併購", "財報"]

def pass_news_filter(title):
    if any(w in title for w in WHITE_NEWS):
        return True
    if any(b in title for b in BLACK_NEWS):
        return False
    return True

def fetch_news():
    sources = [
        ("tw", gnews_rss("台灣 財經 政策 新制")),
        ("tw", "https://" + "news.pts.org.tw/xml/newsfeed.xml"),
        ("intl", "https://" + "feeds.bbci.co.uk/zhongwen/trad/rss.xml"),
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
    if to_ai and CFG.get("gemini_api_key"):
        try:
            from google import genai
            client = genai.Client(api_key=CFG["gemini_api_key"])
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
    idx, stocks = fetch_market()
    deals = fetch_deals()
    news = fetch_news()
    data = {
        "updated_at": datetime.now().strftime("%Y/%m/%d %H:%M"),
        "indices": idx,
        "stocks": stocks,
        "deals": deals,
        "news": news
    }
    save_json("data.json", data)
    try:
        subprocess.run(["git", "add", "data.json", "index.html"], check=False)
        subprocess.run(["git", "commit", "-m", f"update {data['updated_at']}"], check=False)
        subprocess.run(["git", "push"], check=False)
    except Exception:
        pass
    print("v0.2.0 資料更新與雲端推送完成:", data["updated_at"])

if __name__ == "__main__":
    main()
