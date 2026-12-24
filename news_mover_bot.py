import os
import io
import json
import time
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime
import pytz
import requests
import pandas as pd
import yfinance as yf

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
IST = pytz.timezone("Asia/Kolkata")
CACHE_FILE = "sent_news_today.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

IGNORE_KEYWORDS = [
    "forecast", "prediction", "price target", "target price",
    "share price target", "analysis", "buy sell", "outlook 202"
]

def send_telegram(msg):
    if not BOT_TOKEN or not CHAT_ID:
        print(msg)
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": msg,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code != 200:
            print("Telegram API Error:", r.text)
    except Exception as e:
        print("Telegram Error:", e)

def load_sent_cache(today_str):
    """Ajke kon kon stock-er news pathano hoyeche tar list load kore."""
    if os.path.exists(CACHE_FILE):
        try:
            with open(CACHE_FILE, "r") as f:
                data = json.load(f)
            if data.get("date") == today_str:
                return set(data.get("symbols", []))
        except Exception:
            pass
    return set()

def save_sent_cache(today_str, symbols_set):
    """Ajke pathano stock-gulor nam cache file-e save kore."""
    with open(CACHE_FILE, "w") as f:
        json.dump({
            "date": today_str,
            "symbols": sorted(list(symbols_set))
        }, f, indent=2)

def fetch_lm250_symbols():
    url = "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200 and "Symbol" in r.text:
            df = pd.read_csv(io.StringIO(r.text))
            return [f"{s.strip()}.NS" for s in df["Symbol"].dropna().unique()]
    except Exception:
        pass
    return [
        "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
        "SBIN.NS", "BEL.NS", "HAL.NS", "TRENT.NS", "BSE.NS", "BAJFINANCE.NS",
        "TATAMOTORS.NS", "MARUTI.NS", "SUNPHARMA.NS", "DIXON.NS", "POLYCAB.NS"
    ]

def fetch_latest_news(symbol_name):
    """Google News RSS theke generic forecast bad diye asol news headline ane."""
    query = urllib.parse.quote(f"{symbol_name} NSE stock news")
    rss_url = f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"
    headlines = []
    try:
        r = requests.get(rss_url, headers=HEADERS, timeout=10)
        if r.status_code == 200:
            root = ET.fromstring(r.content)
            for item in root.findall(".//item")[:10]:
                title = item.find("title").text if item.find("title") is not None else ""
                link = item.find("link").text if item.find("link") is not None else ""
                if not title:
                    continue
                clean_title = title.split(" - ")[0].strip()
                title_lower = clean_title.lower()

                if any(bad in title_lower for bad in IGNORE_KEYWORDS):
                    continue

                headlines.append((clean_title, link))
                if len(headlines) >= 2:
                    break
    except Exception:
        pass
    return headlines

def main():
    now_ist = datetime.now(IST)
    today_str = now_ist.strftime("%Y-%m-%d")
    sent_today = load_sent_cache(today_str)

    symbols = fetch_lm250_symbols()
    movers = []

    batch_size = 100
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i + batch_size]
        try:
            data = yf.download(batch, period="1mo", group_by="ticker", progress=False, threads=True)
            for sym in batch:
                try:
                    clean_sym = sym.replace(".NS", "")
                    # Ajke agei pathano hoye thakle skip korbe
                    if clean_sym in sent_today:
                        continue

                    df = data[sym].dropna() if len(batch) > 1 else data.dropna()
                    if len(df) < 21:
                        continue
                    cmp = float(df["Close"].iloc[-1])
                    prev = float(df["Close"].iloc[-2])
                    vol = float(df["Volume"].iloc[-1])
                    avg_vol = float(df["Volume"].iloc[-21:-1].mean())
                    if prev <= 0 or avg_vol <= 0:
                        continue

                    pct_chg = ((cmp - prev) / prev) * 100
                    vol_ratio = vol / avg_vol

                    # Sudden big move (+3% ba beshi) othoba heavy volume (>= 1.8x)
                    if pct_chg >= 3.0 or (pct_chg >= 1.5 and vol_ratio >= 1.8):
                        movers.append({
                            "symbol": clean_sym,
                            "cmp": round(cmp, 2),
                            "pct_chg": round(pct_chg, 2),
                            "vol_ratio": round(vol_ratio, 2)
                        })
                except Exception:
                    continue
        except Exception as e:
            print("Batch error:", e)

    # Top 10 notun movers
    movers = sorted(movers, key=lambda x: x["pct_chg"], reverse=True)[:10]

    if not movers:
        print("Ei scan-e kono notun big news mover pawa jayni.")
        save_sent_cache(today_str, sent_today)
        return

    lines = [
        f"🚨 <b>BIG MOVER + NEWS RADAR (Mid & Large Cap)</b>",
        f"📅 {now_ist.strftime('%d %b %Y, %I:%M %p IST')} | New Found: <b>{len(movers)}</b>",
        f"━━━━━━━━━━━━━━━━━━\n"
    ]

    for idx, m in enumerate(movers, 1):
        news = fetch_latest_news(m["symbol"])
        if news:
            t, l = news[0]
            news_text = f"📰 <a href='{l}'>{t}</a>\n"
        else:
            news_text = "📰 <i>Direct news headline pawa jayni (Volume/Block Deal hote pare)</i>\n"

        lines.append(
            f"<b>{idx}. {m['symbol']}</b> — ₹{m['cmp']} (<b>+{m['pct_chg']}%</b>) | Vol: <b>{m['vol_ratio']}x</b>\n"
            f"{news_text}"
            f"📊 <a href='https://www.tradingview.com/chart/?symbol=NSE:{m['symbol']}'>Chart</a>\n"
        )
        sent_today.add(m["symbol"])
        time.sleep(0.3)

    send_telegram("\n".join(lines))
    save_sent_cache(today_str, sent_today)
    print(f"Sent {len(movers)} new news movers to Telegram. Total sent today: {len(sent_today)}")

if __name__ == "__main__":
    main()
