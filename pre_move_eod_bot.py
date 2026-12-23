import os
import io
import csv
import json
import yfinance as yf
import pandas as pd
import numpy as np
import requests
from datetime import datetime

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://www.nseindia.com/"
}

def send_telegram(message):
    if not BOT_TOKEN or not CHAT_ID:
        print("Telegram credentials missing:\n", message)
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": CHAT_ID, "text": message, "parse_mode": "HTML"}
    try:
        r = requests.post(url, json=payload, timeout=15)
        if r.status_code != 200:
            print("Telegram API Error:", r.text)
    except Exception as e:
        print("Telegram Error:", e)

def fetch_lm250_symbols():
    """NSE থেকে Nifty LargeMidcap 250 লিস্ট আনে; ব্লক হলে Fallback লিস্ট দেয়।"""
    urls = [
        "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv",
        "https://nsearchives.nseindia.com/content/indices/ind_niftymidcap150list.csv"
    ]
    for url in urls:
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code == 200 and "Symbol" in r.text:
                df = pd.read_csv(io.StringIO(r.text))
                syms = [f"{s.strip()}.NS" for s in df["Symbol"].dropna().unique()]
                print(f"Loaded {len(syms)} LM250 symbols from NSE.")
                return syms
        except Exception:
            continue

    print("NSE CSV blocked, using Large + Midcap fallback list.")
    return [
        "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "ICICIBANK.NS", "INFY.NS",
        "SBIN.NS", "BHARTIARTL.NS", "LT.NS", "BAJFINANCE.NS", "SUNPHARMA.NS",
        "MARUTI.NS", "AXISBANK.NS", "NTPC.NS", "TITAN.NS", "BEL.NS", "HAL.NS",
        "TRENT.NS", "BSE.NS", "PERSISTENT.NS", "DIXON.NS", "POLYCAB.NS",
        "CUMMINSIND.NS", "BHARATFORG.NS", "ASTRAL.NS", "PIIND.NS", "COFORGE.NS",
        "MAXHEALTH.NS", "KPITTECH.NS", "TATACOMM.NS", "FEDERALBNK.NS",
        "IDFCFIRSTB.NS", "VOLTAS.NS", "AUBANK.NS", "CONCOR.NS", "MPHASIS.NS",
        "TORNTPOWER.NS", "SUZLON.NS", "ESCORTS.NS", "OBEROIRLTY.NS", "PAGEIND.NS",
        "SUPREMEIND.NS", "THERMAX.NS", "KEI.NS", "JSWENERGY.NS", "NMDC.NS",
        "LUPIN.NS", "AUROPHARMA.NS", "PETRONET.NS", "SAIL.NS", "BHEL.NS",
        "RECLTD.NS", "PFC.NS", "MAZDOCK.NS", "RVNL.NS", "IRCTC.NS", "MUTHOOTFIN.NS"
    ]

def analyze_premove(symbol, df, nifty_ret_20d):
    if df is None or len(df) < 210:
        return None

    clean_sym = symbol.replace(".NS", "")
    close = df["Close"]
    high = df["High"]
    low = df["Low"]
    vol = df["Volume"]

    cmp = float(close.iloc[-1])
    if cmp < 50:
        return None

    avg_vol_20 = float(vol.rolling(20).mean().iloc[-1])
    if pd.isna(avg_vol_20) or (cmp * avg_vol_20) < 5_00_00_000:
        return None

    # Volatility Contraction & Volume Dry-Up
    range_10d = float((high.iloc[-10:].max() - low.iloc[-10:].min()) / cmp * 100)
    range_30d = float((high.iloc[-30:].max() - low.iloc[-30:].min()) / cmp * 100)
    vol_3d = float(vol.iloc[-3:].mean())

    ema20 = float(close.ewm(span=20).mean().iloc[-1])
    ema50 = float(close.ewm(span=50).mean().iloc[-1])
    ema200 = float(close.ewm(span=200).mean().iloc[-1])

    stock_ret_20d = float((cmp / close.iloc[-20] - 1) * 100)
    rs_diff = round(stock_ret_20d - nifty_ret_20d, 2)

    setup = None
    score = 0

    # 1. PRE-BREAKOUT COIL (Tight range + Volume dry-up + Uptrend)
    if range_10d <= 6.5 and vol_3d < avg_vol_20 * 0.85 and cmp > ema50:
        setup = "PRE-BREAKOUT COIL"
        score += 40
        if range_10d <= 4.5:
            score += 15
        if cmp > ema20 and ema50 > ema200:
            score += 15
        if rs_diff > 2:
            score += 15

    # 2. PRE-MOVE SWEEP (Recent low sweep below 20D low & strong close back above EMA20)
    prev_20_low = float(low.iloc[-21:-1].min())
    today_low = float(low.iloc[-1])
    if today_low < prev_20_low and cmp > float(close.iloc[-2]) and cmp > ema200:
        setup = "PRE-MOVE SWEEP"
        score += 45
        if vol.iloc[-1] > avg_vol_20 * 1.1:
            score += 20
        if rs_diff > 0:
            score += 15

    if not setup or score < 60:
        return None

    breakout_lvl = round(float(high.iloc[-10:].max()), 2)
    sl_lvl = round(float(low.iloc[-10:].min()), 2)

    return {
        "symbol": clean_sym,
        "setup": setup,
        "cmp": round(cmp, 2),
        "score": min(score, 100),
        "rs": rs_diff,
        "range_10d": round(range_10d, 1),
        "breakout": breakout_lvl,
        "sl": sl_lvl
    }

def log_premove_to_csv(results):
    """প্রতিদিনের সিলেক্টেড স্টকগুলো pre_move_history.csv ফাইলে সেভ করে।"""
    file_path = "pre_move_history.csv"
    file_exists = os.path.exists(file_path)
    today = datetime.now().strftime("%Y-%m-%d")

    with open(file_path, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow([
                "Date", "Symbol", "Setup_Type", "CMP",
                "Score", "RS_vs_Nifty", "Range_10D_Pct",
                "Breakout_Level", "SL_Level"
            ])
        for r in results:
            writer.writerow([
                today,
                r["symbol"],
                r["setup"],
                r["cmp"],
                r["score"],
                r["rs"],
                r["range_10d"],
                r["breakout"],
                r["sl"]
            ])
    print(f"Logged {len(results)} pre-move picks to {file_path}")

def main():
    symbols = fetch_lm250_symbols()

    print("Downloading Nifty 50 data...")
    nifty = yf.download("^NSEI", period="6mo", progress=False)
    if isinstance(nifty.columns, pd.MultiIndex):
        nifty.columns = nifty.columns.get_level_values(0)
    nifty_ret_20d = float((nifty["Close"].iloc[-1] / nifty["Close"].iloc[-20] - 1) * 100)

    results = []
    batch_size = 100
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i + batch_size]
        try:
            data = yf.download(batch, period="1y", group_by="ticker", progress=False, threads=True)
            for sym in batch:
                try:
                    df = data[sym].dropna() if len(batch) > 1 else data.dropna()
                    res = analyze_premove(sym, df, nifty_ret_20d)
                    if res:
                        results.append(res)
                except Exception:
                    continue
        except Exception as e:
            print(f"Batch {i} error:", e)

    results = sorted(results, key=lambda x: x["score"], reverse=True)[:10]

    # latest_alerts.json ও pre_move_history.csv সেভ করা
    with open("latest_alerts.json", "w") as f:
        json.dump({
            "date": datetime.now().strftime("%Y-%m-%d"),
            "picks": results
        }, f, indent=2)

    if results:
        log_premove_to_csv(results)

    if not results:
        send_telegram("📡 <b>PRE-MOVE RADAR (Nifty LM250)</b>\nআজ কোনো স্টকে Coil বা Sweep সেটআপ পাওয়া যায়নি।")
        return

    msg = f"📡 <b>PRE-MOVE RADAR (Nifty LM250) — {datetime.now().strftime('%d %b %Y')}</b>\n"
    msg += f"<i>Nifty 20D Return: {nifty_ret_20d:.2f}%</i>\n\n"

    for i, r in enumerate(results, 1):
        badge = "🌀" if r["setup"] == "PRE-BREAKOUT COIL" else "⚡"
        msg += (
            f"<b>{i}. {r['symbol']}</b> {badge} <i>{r['setup']}</i>\n"
            f"CMP: ₹{r['cmp']} | Score: <b>{r['score']}</b> | RS: <b>{r['rs']:+}%</b>\n"
            f"10D Range: {r['range_10d']}% | BO: ₹{r['breakout']} | SL: ₹{r['sl']}\n\n"
        )

    send_telegram(msg)
    print(f"Pre-Move scan complete! Found {len(results)} setups.")

if __name__ == "__main__":
    main()
