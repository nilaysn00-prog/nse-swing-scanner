import os
import io
import csv
import json
import yfinance as yf
import pandas as pdimport os
import io
import csv
import json
import time
import pytz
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

def send_telegram_chunks(messages):
    if not BOT_TOKEN or not CHAT_ID:
        for m in messages:
            print(m)
        return
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    for msg in messages:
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
            time.sleep(0.5)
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
                return syms
        except Exception:
            continue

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
        "RECLTD.NS", "PFC.NS", "MAZDOCK.NS", "RVNL.NS", "IRCTC.NS", "MUTHOOTFIN.NS",
        "EICHERMOT.NS", "MOTHERSON.NS", "TVSMOTOR.NS", "BAJAJ-AUTO.NS", "HEROMOTOCO.NS",
        "CHOLAFIN.NS", "SHRIRAMFIN.NS", "MUTHOOTFIN.NS", "SBICARD.NS", "HDFCLIFE.NS",
        "ICICIPRULI.NS", "SBILIFE.NS", "DLF.NS", "GODREJPROP.NS", "LODHA.NS",
        "PRESTIGE.NS", "PHOENIXLTD.NS", "INDHOTEL.NS", "JUBLFOOD.NS", "DEVYANI.NS",
        "UNITDSPR.NS", "VBL.NS", "TATACONSUM.NS", "MARICO.NS", "DABUR.NS",
        "GODREJCP.NS", "COLPAL.NS", "BRITANNIA.NS", "NESTLEIND.NS", "HINDUNILVR.NS",
        "ASIANPAINT.NS", "BERGEPAINT.NS", "PIDILITIND.NS", "HAVELLS.NS", "CROMPTON.NS",
        "BLUESTARCO.NS", "WHIRLPOOL.NS", "AMBER.NS", "KAYNES.NS", "SYRMA.NS",
        "SOLARINDS.NS", "APLAPOLLO.NS", "JINDALSTEL.NS", "JSWSTEEL.NS", "TATASTEEL.NS",
        "HINDALCO.NS", "VEDL.NS", "NATIONALUM.NS", "COALINDIA.NS", "ONGC.NS",
        "GAIL.NS", "IOC.NS", "BPCL.NS", "HINDPETRO.NS", "POWERGRID.NS",
        "TATAPOWER.NS", "ADANIPOWER.NS", "ADANIENT.NS", "ADANIPORTS.NS", "AMBUJACEM.NS",
        "ULTRACEMCO.NS", "SHREECEM.NS", "DALBHARAT.NS", "ACC.NS", "JKCEMENT.NS",
        "GRASIM.NS", "SRF.NS", "NAVINFLUOR.NS", "DEEPAKNTR.NS", "TATACHEM.NS",
        "UPL.NS", "COROMANDEL.NS", "CHAMBLFERT.NS", "CIPLA.NS", "DRREDDY.NS",
        "DIVISLAB.NS", "TORNTPHARM.NS", "ZYDUSLIFE.NS", "ALKEM.NS", "BIOCON.NS",
        "LAURUSLABS.NS", "GLENMARK.NS", "APOLLOHOSP.NS", "FORTIS.NS", "SYNGENE.NS",
        "LTIM.NS", "TECHM.NS", "WIPRO.NS", "HCLTECH.NS", "LTTS.NS",
        "TATAELXSI.NS", "OFSS.NS", "NAUKRI.NS", "ZOMATO.NS", "POLICYBZR.NS",
        "PAYTM.NS", "DELHIVERY.NS", "IRFC.NS", "HUDCO.NS", "NBCC.NS",
        "SJVN.NS", "NHPC.NS", "BHEL.NS", "CGPOWER.NS", "SIEMENS.NS",
        "ABB.NS", "BHARATFORG.NS", "SONACOMS.NS", "UNOMINDA.NS", "EXIDEIND.NS",
        "ARE&M.NS", "MRF.NS", "BALKRISIND.NS", "APOLLOTYRE.NS", "CEATLTD.NS",
        "BANKBARODA.NS", "PNB.NS", "CANBK.NS", "UNIONBANK.NS", "INDIANB.NS",
        "INDUSINDBK.NS", "KOTAKBANK.NS", "BANDHANBNK.NS", "YESBANK.NS", "RBLBANK.NS"
    ]

def fetch_fundamentals(clean_sym):
    """Market Cap ও Operating Cash Flow (Cr-এ) বের করে।"""
    try:
        tk = yf.Ticker(f"{clean_sym}.NS")
        info = tk.info
        mcap = info.get("marketCap")
        ocf = info.get("operatingCashflow")
        mcap_cr = round(mcap / 1e7) if mcap else None
        ocf_cr = round(ocf / 1e7) if ocf else None
        return mcap_cr, ocf_cr
    except Exception:
        return None, None

def analyze_stock(symbol, df, nifty_ret_20d):
    if df is None or len(df) < 210:
        return None

    clean_sym = symbol.replace(".NS", "")
    close = df["Close"]
    high = df["High"]
    low = df["Low"]
    vol = df["Volume"]

    cmp = float(close.iloc[-1])
    prev_close = float(close.iloc[-2])
    if cmp < 50:
        return None

    avg_vol_20 = float(vol.rolling(20).mean().iloc[-1])
    if pd.isna(avg_vol_20) or (cmp * avg_vol_20) < 5_00_00_000:
        return None

    pct_chg = round((cmp / prev_close - 1) * 100, 2)

    # EMAs
    ema20 = float(close.ewm(span=20).mean().iloc[-1])
    ema50 = float(close.ewm(span=50).mean().iloc[-1])
    ema200 = float(close.ewm(span=200).mean().iloc[-1])

    # RS20 vs Nifty
    stock_ret_20d = float((cmp / close.iloc[-20] - 1) * 100)
    rs20 = round(stock_ret_20d - nifty_ret_20d, 1)

    # ATR(14) & ATR Ratio (ATR14 / ATR50)
    tr = pd.concat([
        high - low,
        (high - close.shift(1)).abs(),
        (low - close.shift(1)).abs()
    ], axis=1).max(axis=1)
    atr14 = float(tr.rolling(14).mean().iloc[-1])
    atr50 = float(tr.rolling(50).mean().iloc[-1])
    atr_ratio = round(atr14 / atr50, 2) if atr50 > 0 else 1.0

    # NR7 (Narrowest Range in last 7 days)
    daily_range = high - low
    is_nr7 = bool(daily_range.iloc[-1] <= daily_range.iloc[-7:].min() * 1.02)

    # Bollinger Band Squeeze (20D BB Width in bottom 25% of 100D)
    sma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std()
    bb_width = (4 * std20) / sma20
    bb_sqz = bool(bb_width.iloc[-1] <= bb_width.iloc[-100:].quantile(0.25))

    # Volume Dry-Up (3D avg vol / 20D avg vol)
    vol_3d = float(vol.iloc[-3:].mean())
    vol_dry_ratio = round(vol_3d / avg_vol_20, 2)
    is_vol_dry = vol_dry_ratio <= 0.80

    # 10D Tightness
    range_10d = float((high.iloc[-10:].max() - low.iloc[-10:].min()) / cmp * 100)

    tags = []
    score = 0.0
    setup_type = None

    # Check PRE-BREAKOUT COIL
    if cmp > ema50 and ema50 > ema200 and range_10d <= 7.5:
        setup_type = "PRE-BREAKOUT COIL"
        score += 55.0
        if is_nr7:
            tags.append("NR7")
            score += 18.0
        if bb_sqz:
            tags.append("BB-Sqz")
            score += 16.0
        if atr_ratio <= 0.90:
            tags.append("ATR-Tight")
            score += 14.0
        if is_vol_dry:
            tags.append("Vol-Dry")
            score += 12.0
        if rs20 > 0:
            tags.append("RS+")
            score += min(rs20 * 1.5, 15.0)

    # Check PRE-MOVE SWEEP
    prev_20_low = float(low.iloc[-21:-1].min())
    today_low = float(low.iloc[-1])
    if today_low < prev_20_low and cmp > prev_close and cmp > ema200:
        setup_type = "PRE-MOVE SWEEP"
        tags = ["Liq-Sweep", "Reclaim"]
        score = 72.0
        if float(vol.iloc[-1]) > avg_vol_20 * 1.1:
            tags.append("Vol-Spike")
            score += 18.0
        if rs20 > 0:
            tags.append("RS+")
            score += min(rs20 * 1.5, 15.0)

    if not setup_type or score < 70:
        return None

    # Buy Above, SL, Risk %, 2R & 3R Targets
    buy_above = round(float(high.iloc[-5:].max()) * 1.001, 2)
    sl = round(float(low.iloc[-5:].min()) * 0.998, 2)
    risk = buy_above - sl
    if risk <= 0:
        return None

    risk_pct = round((risk / buy_above) * 100, 2)
    if risk_pct > 6.5:
        return None

    t2r = round(buy_above + (2 * risk), 2)
    t3r = round(buy_above + (3 * risk), 2)

    return {
        "symbol": clean_sym,
        "score": round(score, 1),
        "setup_type": setup_type,
        "tags": tags,
        "cmp": round(cmp, 2),
        "pct_chg": pct_chg,
        "rs20": rs20,
        "buy_above": buy_above,
        "sl": sl,
        "risk_pct": risk_pct,
        "t2r": t2r,
        "t3r": t3r,
        "atr_ratio": atr_ratio,
        "vol_dry": vol_dry_ratio
    }

def log_premove_to_csv(results, data_date):
    """প্রতিদিনের সিলেক্টেড ১৫টি স্টক pre_move_history.csv ফাইলে সেভ করে।"""
    file_path = "pre_move_history.csv"
    file_exists = os.path.exists(file_path)

    with open(file_path, mode="a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow([
                "Date", "Symbol", "Score", "Setup", "Tags",
                "CMP", "Chg_Pct", "RS20_Pct", "Buy_Above",
                "SL", "Risk_Pct", "Target_2R", "Target_3R",
                "ATR_Ratio", "Vol_Dry", "MCap_Cr", "OCF_Cr"
            ])
        for r in results:
            writer.writerow([
                data_date,
                r["symbol"],
                r["score"],
                r["setup_type"],
                " | ".join(r["tags"]),
                r["cmp"],
                r["pct_chg"],
                r["rs20"],
                r["buy_above"],
                r["sl"],
                r["risk_pct"],
                r["t2r"],
                r["t3r"],
                r["atr_ratio"],
                r["vol_dry"],
                r.get("mcap_cr") if r.get("mcap_cr") is not None else "",
                r.get("ocf_cr") if r.get("ocf_cr") is not None else ""
            ])
    print(f"Logged {len(results)} pre-move picks to {file_path}")

def main():
    start_time = time.time()
    ist = pytz.timezone("Asia/Kolkata")
    now_ist = datetime.now(ist)

    symbols = fetch_lm250_symbols()
    scanned_count = len(symbols)

    nifty = yf.download("^NSEI", period="6mo", progress=False)
    if isinstance(nifty.columns, pd.MultiIndex):
        nifty.columns = nifty.columns.get_level_values(0)
    nifty_ret_20d = float((nifty["Close"].iloc[-1] / nifty["Close"].iloc[-20] - 1) * 100)
    data_date = nifty.index[-1].strftime("%Y-%m-%d")

    raw_results = []
    batch_size = 100
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i + batch_size]
        try:
            data = yf.download(batch, period="1y", group_by="ticker", progress=False, threads=True)
            for sym in batch:
                try:
                    df = data[sym].dropna() if len(batch) > 1 else data.dropna()
                    res = analyze_stock(sym, df, nifty_ret_20d)
                    if res:
                        raw_results.append(res)
                except Exception:
                    continue
        except Exception as e:
            print(f"Batch {i} error:", e)

    raw_matches = len(raw_results)
    top_picks = sorted(raw_results, key=lambda x: x["score"], reverse=True)[:15]

    # টপ ১৫টি স্টকের MCap ও OCF যুক্ত করা
    for r in top_picks:
        mcap_cr, ocf_cr = fetch_fundamentals(r["symbol"])
        r["mcap_cr"] = mcap_cr
        r["ocf_cr"] = ocf_cr

    elapsed = int(round(time.time() - start_time))

    # latest_alerts.json ও pre_move_history.csv সেভ করা
    with open("latest_alerts.json", "w") as f:
        json.dump({
            "date": data_date,
            "picks": top_picks
        }, f, indent=2)

    if top_picks:
        log_premove_to_csv(top_picks, data_date)

    if not top_picks:
        send_telegram_chunks([
            f"<b>PRE-MOVE RADAR (Large + Mid Cap (Nifty LM250))</b>\n"
            f"Data: {data_date} | Run: {now_ist.strftime('%d %b %Y, %I:%M %p IST')}\n"
            f"Scanned: {scanned_count} | Raw Matches: 0 | Time: {elapsed}s\n\n"
            f"আজ কোনো হাই-স্কোর সেটআপ পাওয়া যায়নি।"
        ])
        return

    header = (
        f"<b>PRE-MOVE RADAR (Large + Mid Cap (Nifty LM250))</b>\n"
        f"Data: {data_date} | Run: {now_ist.strftime('%d %b %Y, %I:%M %p IST')}\n"
        f"Scanned: {scanned_count} | Raw Matches: {raw_matches} | Showing: {len(top_picks)} | Time: {elapsed}s\n"
        f"<i>Rule: Place GTT / Buy-Above trigger (avoid blind market buy).</i>\n\n"
    )

    chunks = []
    current_msg = header

    for idx, r in enumerate(top_picks, 1):
        tags_str = f" ({' | '.join(r['tags'])})" if r["tags"] else ""
        mcap_str = f"Rs {r['mcap_cr']:,} Cr" if r["mcap_cr"] is not None else "N/A"
        if r["ocf_cr"] is not None:
            sign = "+" if r["ocf_cr"] >= 0 else "-"
            ocf_str = f"{sign}Rs {abs(r['ocf_cr']):,} Cr"
        else:
            ocf_str = "N/A"

        block = (
            f"<b>{idx}. {r['symbol']}</b> — Score: <b>{r['score']}</b>\n"
            f"Setup: {r['setup_type']}{tags_str}\n"
            f"CMP: Rs {r['cmp']} ({r['pct_chg']:+}%) | RS20: {r['rs20']:+}%\n"
            f"Buy Above: <b>Rs {r['buy_above']}</b> | SL: Rs {r['sl']} (Risk {r['risk_pct']}%)\n"
            f"Targets: Rs {r['t2r']} (2R) / Rs {r['t3r']} (3R)\n"
            f"ATR Ratio: {r['atr_ratio']} | Vol Dry: {r['vol_dry']}x | MCap: {mcap_str} | OCF: {ocf_str}\n"
            f"Chart: https://www.tradingview.com/chart/?symbol=NSE:{r['symbol']}\n\n"
        )

        if len(current_msg) + len(block) > 3800:
            chunks.append(current_msg)
            current_msg = block
        else:
            current_msg += block

    if current_msg.strip():
        chunks.append(current_msg)

    send_telegram_chunks(chunks)
    print(f"Pre-Move Radar complete! Showing {len(top_picks)} of {raw_matches} matches in {elapsed}s.")

if __name__ == "__main__":
    main()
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

    # 2. PRE-MOVE SWEEP (Recent low sweep below 20D low & strong close back above EMA200)
    prev_20_low = float(low.iloc[-21:-1].min())
    today_low = float(low.iloc[-1])
    if today_low < prev_20_low and cmp > float(close.iloc[-2]) and cmp > ema200:
        setup = "PRE-MOVE SWEEP"
        score += 45
        if float(vol.iloc[-1]) > avg_vol_20 * 1.1:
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

    results = sorted(results, key=lambda x: x["score"], reverse=True)[:15]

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
