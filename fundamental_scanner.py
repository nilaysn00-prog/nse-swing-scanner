import os
import re
import time
import requests
import pandas as pd
import yfinance as yf
from bs4 import BeautifulSoup
from datetime import datetime

# --- CONFIGURATION ---
# Environment variable (GitHub Secrets) ba niche direct link bosate paren
SCREENER_URL = os.environ.get(
    "SCREENER_URL", 
    "https://www.screener.in/screens/YOUR_SCREEN_ID/YOUR_SCREEN_NAME/"
)
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}

def send_telegram_message(text):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram credentials missing! Printing output:\n", text)
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code != 200:
            print("Telegram error:", resp.text)
    except Exception as e:
        print("Failed to send Telegram message:", e)

def fetch_screener_stocks(url):
    """Screener.in public screen theke NSE stock symbols fetch kore."""
    print(f"Fetching stocks from: {url}")
    symbols = []
    # Prothom 2 page scan korbe (up to 50 stocks)
    for page in range(1, 3):
        page_url = f"{url}?page={page}"
        try:
            resp = requests.get(page_url, headers=HEADERS, timeout=20)
            if resp.status_code != 200:
                print(f"Screener HTTP {resp.status_code} on page {page}")
                break
            soup = BeautifulSoup(resp.text, "html.parser")
            table = soup.find("table", class_="data-table")
            if not table:
                break

            rows = table.find_all("tr")[1:]  # Header bad diye
            if not rows:
                break

            for row in rows:
                link = row.find("a", href=re.compile(r"^/company/"))
                if not link:
                    continue
                href = link.get("href", "")
                # /company/RELIANCE/consolidated/ -> RELIANCE
                parts = [p for p in href.split("/") if p]
                if len(parts) >= 2:
                    sym = parts[1].strip().upper()
                    # BSE numeric code bad diye sudhu NSE ticker neya
                    if not sym.isdigit() and sym not in [s["symbol"] for s in symbols]:
                        cols = [td.get_text(strip=True) for td in row.find_all("td")]
                        cmp_val = cols[2] if len(cols) > 2 else "N/A"
                        pe_val = cols[3] if len(cols) > 3 else "N/A"
                        mcap_val = cols[4] if len(cols) > 4 else "N/A"
                        roce_val = cols[7] if len(cols) > 7 else "N/A"
                        symbols.append({
                            "symbol": sym,
                            "cmp": cmp_val,
                            "pe": pe_val,
                            "mcap": mcap_val,
                            "roce": roce_val
                        })
            time.sleep(1)
        except Exception as e:
            print(f"Error scraping page {page}: {e}")
            break
    return symbols

def check_technical_uptrend(stocks):
    """yfinance diye check korbe stock-ti 200 EMA er upore o strong trend-e ache ki na."""
    if not stocks:
        return []
    
    tickers = [f"{s['symbol']}.NS" for s in stocks]
    print(f"Downloading price data for {len(tickers)} stocks...")
    try:
        data = yf.download(
            tickers,
            period="1y",
            interval="1d",
            group_by="ticker",
            threads=True,
            progress=False
        )
    except Exception as e:
        print("yfinance download error:", e)
        return []

    qualified = []
    for s in stocks:
        sym = s["symbol"]
        ticker = f"{sym}.NS"
        try:
            df = data[ticker] if len(tickers) > 1 else data
            df = df.dropna(subset=["Close"])
            if len(df) < 200:
                continue

            close = df["Close"]
            last_close = float(close.iloc[-1])
            ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
            ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1])
            high_52w = float(df["High"].max())
            dist_from_high = ((high_52w - last_close) / high_52w) * 100

            # Filter: Price 200 EMA er upore thakte hobe
            if last_close > ema200:
                trend_tag = "🚀 Strong Uptrend" if last_close > ema50 else "🟡 Pullback (Near 200 EMA)"
                s["ltp"] = round(last_close, 2)
                s["ema50"] = round(ema50, 2)
                s["ema200"] = round(ema200, 2)
                s["dist_high"] = round(dist_from_high, 1)
                s["trend"] = trend_tag
                qualified.append(s)
        except Exception:
            continue

    # 52-week high er kache thaka strong stock-gulo upore sort kora
    qualified.sort(key=lambda x: x["dist_high"])
    return qualified

def main():
    if "YOUR_SCREEN_ID" in SCREENER_URL:
        print("Please set your actual SCREENER_URL in GitHub Secrets or inside the script.")
        return

    raw_stocks = fetch_screener_stocks(SCREENER_URL)
    print(f"Found {len(raw_stocks)} fundamental stocks from Screener.")
    if not raw_stocks:
        send_telegram_message("⚠️ <b>Fundamental Scanner:</b> Screener theke kono stock fetch kora jayni. Screen link-ti Public ache ki na check korun.")
        return

    final_stocks = check_technical_uptrend(raw_stocks)
    print(f"Qualified after 200 EMA filter: {len(final_stocks)}")

    today_str = datetime.now().strftime("%d %b %Y")
    if not final_stocks:
        send_telegram_message(f"📊 <b>Weekly Fundamental + Tech Scan ({today_str})</b>\n\nKonotai 200 EMA er upore nei.")
        return

    lines = [
        f"🏛 <b>Fundamental + Uptrend Scanner</b>",
        f"📅 <i>{today_str} | Mid & Large Cap</i>",
        f"Filter: ROCE>15% | ROE>15% | D/E<0.5 | OCF>0 | Above 200 EMA",
        "━━━━━━━━━━━━━━━━━━"
    ]

    for idx, s in enumerate(final_stocks[:15], 1):
        lines.append(
            f"<b>{idx}. {s['symbol']}</b> — ₹{s['ltp']} ({s['trend']})\n"
            f"   P/E: {s['pe']} | ROCE: {s['roce']}% | MCap: ₹{s['mcap']} Cr\n"
            f"   52W High theke: -{s['dist_high']}% | 200 EMA: ₹{s['ema200']}"
        )

    lines.append("━━━━━━━━━━━━━━━━━━")
    lines.append(f"🔗 Total Found: {len(final_stocks)} | Showing top 15 closest to breakout")

    send_telegram_message("\n".join(lines))

if __name__ == "__main__":
    main()
