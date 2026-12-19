"""
===============================================================================
TradePulse IN — NSE Swing Trade EOD (ALL NSE Stocks) Telegram Scanner Bot v2.0
===============================================================================
Upgrades:
  - Stage 1: Liquidity + Circuit Filter + ATR Anti-Chasing + Nifty 50 RS
  - Setups : Setup A (Breakout), Setup B (20 EMA Pullback) + SMC Bonus Tags
             (Liquidity Sweep, Bullish FVG, VCP Squeeze)
  - Stage 2: Fundamental Quality Check (Operating Cash Flow, Market Cap, Debt)
             run ONLY on Stage 1 shortlisted stocks to avoid rate limits.
===============================================================================
"""

import io
import os
import time
from datetime import datetime, timedelta, timezone
import requests
import numpy as np
import pandas as pd
import yfinance as yf


# =============================================================================
# 1. USER CONFIGURATION
# =============================================================================

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "YOUR_TELEGRAM_CHAT_ID_HERE")

# "ALL_NSE" (~2,000+ EQ stocks) or "NIFTY_500" (Top 500 stocks)
SCAN_UNIVERSE = "ALL_NSE"

# Batch size for parallel downloading (100 is fast & safe on GitHub Actions)
BATCH_SIZE = 100

AUTO_SCHEDULE_DAILY = False
DAILY_SCAN_HOUR_IST = 16
DAILY_SCAN_MINUTE_IST = 0

MAX_TOP_PICKS = 5

# Quality & Liquidity Filters
MIN_STOCK_PRICE = 50.0
MIN_DAILY_TURNOVER_CR = 5.0  # Minimum ₹5 Crore avg daily turnover

FALLBACK_NSE_WATCHLIST = [
    "HAL.NS", "MAZDOCK.NS", "COCHINSHIP.NS", "BDL.NS", "IRCTC.NS",
    "RVNL.NS", "IRFC.NS", "PFC.NS", "RECLTD.NS", "BHEL.NS",
    "DLF.NS", "GODREJPROP.NS", "INDIGO.NS", "ZOMATO.NS", "DIXON.NS",
    "POLYCAB.NS", "CUMMINSIND.NS", "ABB.NS", "SIEMENS.NS", "CGPOWER.NS",
    "TVSMOTOR.NS", "CHOLAFIN.NS", "BANKBARODA.NS", "CANBK.NS", "PNB.NS"
]

IST = timezone(timedelta(hours=5, minutes=30))


# =============================================================================
# 2. HELPER FUNCTIONS: NSE LIST, NIFTY BENCHMARK, TIME & TELEGRAM
# =============================================================================

def fetch_nse_stock_universe() -> list[str]:
    """Fetches the official live NSE stock symbol list from NSE Archives."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Accept": "text/csv,application/csv,text/plain,*/*"
    }

    if SCAN_UNIVERSE == "NIFTY_500":
        url = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
    else:
        url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"

    try:
        print(f"Fetching official NSE stock list ({SCAN_UNIVERSE})...")
        resp = requests.get(url, headers=headers, timeout=20)
        resp.raise_for_status()

        df_list = pd.read_csv(io.StringIO(resp.text))
        df_list.columns = [c.strip().upper() for c in df_list.columns]

        if "SERIES" in df_list.columns:
            df_list = df_list[df_list["SERIES"].astype(str).str.strip().str.upper() == "EQ"]

        symbol_col = "SYMBOL" if "SYMBOL" in df_list.columns else df_list.columns[0]
        symbols = (
            df_list[symbol_col]
            .dropna()
            .astype(str)
            .str.strip()
            .unique()
            .tolist()
        )

        yf_symbols = [f"{s}.NS" for s in symbols if s and (s.isalnum() or "-" in s or "&" in s)]
        if len(yf_symbols) >= 100:
            print(f"Loaded {len(yf_symbols)} active NSE EQ stocks successfully!")
            return yf_symbols

    except Exception as err:
        print(f"[Warning] Could not fetch NSE live list ({err}). Using fallback watchlist.")

    return FALLBACK_NSE_WATCHLIST


def get_nifty_20d_return() -> float:
    """Fetches Nifty 50 20-day return (%) for Relative Strength comparison."""
    try:
        nifty = yf.download("^NSEI", period="3mo", interval="1d", progress=False, auto_adjust=False)
        if isinstance(nifty.columns, pd.MultiIndex):
            nifty.columns = nifty.columns.get_level_values(0)
        if len(nifty) >= 21:
            return float(((nifty["Close"].iloc[-1] - nifty["Close"].iloc[-21]) / nifty["Close"].iloc[-21]) * 100.0)
    except Exception as err:
        print(f"[Warning] Could not fetch Nifty 50 benchmark: {err}")
    return 0.0


def get_ist_now() -> datetime:
    return datetime.now(IST)


def send_telegram_message(message: str) -> bool:
    """Sends a formatted HTML message to Telegram."""
    if "YOUR_TELEGRAM" in TELEGRAM_BOT_TOKEN or "YOUR_TELEGRAM" in TELEGRAM_CHAT_ID:
        print("\n[TELEGRAM NOT CONFIGURED] Alert Preview:\n" + message + "\n")
        return False

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    try:
        response = requests.post(url, json=payload, timeout=15)
        if response.status_code == 200:
            return True
        print(f"[Telegram Error] HTTP {response.status_code}: {response.text}")
        return False
    except requests.RequestException as err:
        print(f"[Telegram Network Error] {err}")
        return False


# =============================================================================
# 3. TECHNICAL INDICATOR HELPERS
# =============================================================================

def calculate_rsi(close_series: pd.Series, period: int = 14) -> pd.Series:
    delta = close_series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50.0)


def calculate_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    tr = pd.concat([
        df["High"] - df["Low"],
        (df["High"] - df["Close"].shift()).abs(),
        (df["Low"] - df["Close"].shift()).abs()
    ], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


def normalize_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    required_cols = ["Open", "High", "Low", "Close", "Volume"]
    if not all(col in df.columns for col in required_cols):
        return pd.DataFrame()

    return df[required_cols].dropna().copy()


# =============================================================================
# 4. STAGE 1: SWING TRADE TECHNICAL + SMC ANALYZER
# =============================================================================

def analyze_swing_dataframe(symbol: str, raw_df: pd.DataFrame, nifty_20d_ret: float) -> dict | None:
    try:
        df = normalize_dataframe(raw_df)
        if len(df) < 60:
            return None

        # Indicators
        df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
        df["EMA50"] = df["Close"].ewm(span=50, adjust=False).mean()
        df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()
        df["RSI14"] = calculate_rsi(df["Close"], period=14)
        df["ATR14"] = calculate_atr(df, period=14)
        df["VolSMA20"] = df["Volume"].rolling(window=20).mean()

        curr = df.iloc[-1]
        prev = df.iloc[-2]
        prev_10_high = float(df["High"].iloc[-11:-1].max())
        prev_10_low = float(df["Low"].iloc[-11:-1].min())

        close_p = float(curr["Close"])
        open_p = float(curr["Open"])
        high_p = float(curr["High"])
        low_p = float(curr["Low"])
        prev_close = float(prev["Close"])
        prev_high = float(prev["High"])

        volume = float(curr["Volume"])
        avg_vol = float(curr["VolSMA20"]) if pd.notna(curr["VolSMA20"]) else 0.0
        ema20 = float(curr["EMA20"])
        ema50 = float(curr["EMA50"])
        ema200 = float(curr["EMA200"])
        rsi = float(curr["RSI14"])
        atr14 = float(curr["ATR14"]) if pd.notna(curr["ATR14"]) else 0.0

        if close_p < MIN_STOCK_PRICE or avg_vol <= 0 or high_p <= low_p or atr14 <= 0:
            return None

        # 1. Liquidity Filter (< ₹5 Cr avg daily turnover)
        avg_turnover_cr = (close_p * avg_vol) / 1e7
        if avg_turnover_cr < MIN_DAILY_TURNOVER_CR:
            return None

        # 2. Circuit Filter (Skip stocks with >2 circuit days in last 10 sessions)
        if (df["High"].tail(10) == df["Low"].tail(10)).sum() > 2:
            return None

        # 3. ATR Anti-Chasing Filter (Avoid stocks > 2x ATR above 20 EMA)
        if (close_p - ema20) > (2.0 * atr14):
            return None

        vol_ratio = volume / avg_vol
        day_change_pct = ((close_p - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0

        if day_change_pct > 14.0 or day_change_pct < 0.5:
            return None

        candle_range = high_p - low_p
        close_position = (close_p - low_p) / candle_range
        is_strong_green = (close_p > open_p) and (close_position >= 0.65)
        in_uptrend = (close_p > ema20) and (ema20 > ema50) and (close_p > ema200)

        setup_tag = None
        score = 0.0

        # ---- SETUP A: 10-Day Breakout + Volume Surge ----
        if (
            in_uptrend
            and is_strong_green
            and close_p > prev_10_high
            and vol_ratio >= 1.8
            and 55.0 <= rsi <= 72.0
        ):
            setup_tag = "Breakout + Volume"
            score = (min(vol_ratio, 6.0) * 25.0) + (close_position * 25.0) + (rsi * 0.5) + min(avg_turnover_cr, 50.0) * 0.2

        # ---- SETUP B: 20 EMA Demand Pullback Bounce ----
        elif (
            in_uptrend
            and ema50 > ema200
            and is_strong_green
            and low_p <= (ema20 * 1.015)
            and close_p > prev_high
            and vol_ratio >= 1.3
            and 50.0 <= rsi <= 68.0
        ):
            setup_tag = "20 EMA Pullback Bounce"
            score = (min(vol_ratio, 6.0) * 22.0) + (close_position * 25.0) + (rsi * 0.45) + min(avg_turnover_cr, 50.0) * 0.2

        if not setup_tag:
            return None

        # ---- BONUS 1: Relative Strength vs Nifty 50 ----
        bonus_tags = []
        stock_20d_ret = ((close_p - float(df["Close"].iloc[-21])) / float(df["Close"].iloc[-21])) * 100.0
        rs_diff = stock_20d_ret - nifty_20d_ret
        if rs_diff > 0 and stock_20d_ret > 0:
            score += min(rs_diff * 1.5, 25.0)
            bonus_tags.append(f"RS +{rs_diff:.1f}%")

        # ---- BONUS 2: SMC / Price Action Triggers ----
        liq_sweep = (low_p < prev_10_low) and (close_p > prev_10_low)
        bullish_fvg = low_p > float(df["High"].iloc[-3])
        vcp_squeeze = float((df["High"] - df["Low"]).tail(5).mean()) < (0.75 * float((df["High"] - df["Low"]).tail(20).mean()))

        if liq_sweep:
            score += 20.0
            bonus_tags.append("LiqSweep")
        elif bullish_fvg:
            score += 15.0
            bonus_tags.append("Bullish FVG")
        elif vcp_squeeze:
            score += 15.0
            bonus_tags.append("VCP Squeeze")

        # Reference Swing Levels for Tomorrow
        entry_trigger = round(high_p * 1.001, 2)
        ref_sl = round(max(low_p * 0.998, entry_trigger - (1.5 * atr14)), 2)
        risk = max(entry_trigger - ref_sl, 0.5)
        ref_target_1_2 = round(entry_trigger + (risk * 2.0), 2)

        return {
            "yf_symbol": symbol,
            "symbol": symbol.replace(".NS", ""),
            "setup": setup_tag,
            "bonus_tags": bonus_tags,
            "close": close_p,
            "day_pct": day_change_pct,
            "vol_ratio": vol_ratio,
            "turnover_cr": avg_turnover_cr,
            "rsi": rsi,
            "entry": entry_trigger,
            "sl": ref_sl,
            "target": ref_target_1_2,
            "score": score,
            "ocf": "N/A"
        }

    except Exception:
        return None


# =============================================================================
# 5. STAGE 2: FUNDAMENTAL QUALITY CHECK (RUNS ONLY ON SHORTLISTED STOCKS)
# =============================================================================

def enrich_with_fundamentals(candidates: list[dict]) -> list[dict]:
    """Checks Operating Cash Flow, Market Cap & Debt only for Stage 1 survivors."""
    for item in candidates:
        try:
            info = yf.Ticker(item["yf_symbol"]).info
            ocf = info.get("operatingCashflow")
            mcap = info.get("marketCap", 0)
            dte = info.get("debtToEquity")
            rev_growth = info.get("revenueGrowth")

            if ocf is not None and ocf > 0:
                item["ocf"] = "Positive ✅"
                item["score"] += 20.0
            elif ocf is not None:
                item["ocf"] = "Negative ⚠️"
                item["score"] -= 10.0

            if mcap and mcap >= 5_00_00_00_000:  # >= ₹500 Cr
                item["score"] += 10.0

            if (dte is not None and dte < 100) or (rev_growth is not None and rev_growth > 0.10):
                item["score"] += 10.0

        except Exception:
            pass
        time.sleep(0.3)

    return candidates


# =============================================================================
# 6. TELEGRAM MESSAGE FORMATTER & MAIN SCANNER
# =============================================================================

def build_telegram_watchlist(picks: list[dict], total_scanned: int, total_matched: int) -> str:
    today_str = get_ist_now().strftime("%d %b %Y (%a)")

    if not picks:
        return (
            f"📅 <b>ALL-NSE Swing Scan — {today_str}</b>\n"
            f"🔎 Scanned: <b>{total_scanned} NSE Stocks</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"No A+ high-probability bullish swing setups qualified today.\n"
            f"<i>Discipline Tip: Protecting capital on slow days is also an edge!</i>"
        )

    lines = [
        f"🏆 <b>BEST BULLISH SWING STOCKS (ALL NSE v2.0)</b>",
        f"📅 Date: <b>{today_str}</b> | Scanned: <b>{total_scanned}</b> | Matched: <b>{total_matched}</b>",
        f"━━━━━━━━━━━━━━━━━━━━"
    ]

    for idx, p in enumerate(picks, start=1):
        tv_url = f"https://www.tradingview.com/chart/?symbol=NSE%3A{p['symbol']}"
        rank_badge = "👑 #1 BEST PICK" if idx == 1 else f"#{idx}"
        tags_line = f" | 🏷️ {' · '.join(p['bonus_tags'])}" if p["bonus_tags"] else ""

        # Convert internal strength score into a clean 1.0 - 10.0 rating
        rating = min(max(round((p["score"] / 220.0) * 10.0, 1), 1.0), 10.0)
        rating_badge = "🔥 A+" if rating >= 8.5 else ("✅ A" if rating >= 7.0 else "⚡ B+")

        lines.append(
            f"\n<b>{rank_badge}: {p['symbol']}</b> — ₹{p['close']:.2f} (+{p['day_pct']:.2f}%)\n"
            f"   ⭐ <b>Rating:</b> {rating}/10 ({rating_badge})\n"
            f"   🎯 <b>Setup:</b> {p['setup']}{tags_line}\n"
            f"   📊 <b>Vol:</b> {p['vol_ratio']:.1f}x | <b>RSI:</b> {p['rsi']:.1f} | <b>OCF:</b> {p['ocf']}\n"
            f"   🟢 <b>Buy Above:</b> ₹{p['entry']:.2f}\n"
            f"   🛡️ <b>Ref SL:</b> ₹{p['sl']:.2f} | 🏆 <b>1:2 Target:</b> ₹{p['target']:.2f}\n"
            f"   🔍 <a href='{tv_url}'>View Daily Chart</a>"
        )

    lines.append(
        "\n━━━━━━━━━━━━━━━━━━━━\n"
        "<i>⚠️ Enter ONLY if price crosses 'Buy Above' tomorrow with healthy NIFTY 50 trend. "
        "Log your trade in TradePulse IN!</i>"
    )
    return "\n".join(lines)


def run_eod_swing_scan():
    start_ts = time.time()
    start_time = get_ist_now().strftime("%d-%b-%Y %I:%M %p IST")
    watchlist = fetch_nse_stock_universe()
    nifty_20d_ret = get_nifty_20d_return()
    total_stocks = len(watchlist)
    total_batches = (total_stocks + BATCH_SIZE - 1) // BATCH_SIZE

    print(f"\n[{start_time}] Nifty 20D Return: {nifty_20d_ret:+.2f}%")
    print(f"Scanning {total_stocks} NSE stocks in {total_batches} fast batches...")

    candidates = []
    for batch_num in range(total_batches):
        batch = watchlist[batch_num * BATCH_SIZE : (batch_num + 1) * BATCH_SIZE]
        print(f"  Batch {batch_num + 1}/{total_batches} ({len(batch)} stocks)...", end=" ", flush=True)

        try:
            batch_data = yf.download(
                tickers=batch,
                period="1y",
                interval="1d",
                group_by="ticker",
                threads=True,
                progress=False,
                auto_adjust=False
            )
        except Exception as err:
            print(f"[Batch Error: {err}]")
            continue

        batch_matches = 0
        for symbol in batch:
            try:
                if len(batch) == 1:
                    stock_df = batch_data
                elif isinstance(batch_data.columns, pd.MultiIndex) and symbol in batch_data.columns.get_level_values(0):
                    stock_df = batch_data[symbol]
                else:
                    continue

                result = analyze_swing_dataframe(symbol, stock_df, nifty_20d_ret)
                if result:
                    candidates.append(result)
                    batch_matches += 1
            except Exception:
                continue

        print(f"Found {batch_matches} match(es)")
        time.sleep(1.0)

    # Stage 2: Check Fundamentals ONLY for top 25 Stage 1 technical survivors
    candidates.sort(key=lambda x: x["score"], reverse=True)
    if candidates:
        print(f"\nRunning Stage 2 Fundamental Check (OCF/Debt) on top {min(len(candidates), 25)} candidates...")
        candidates = enrich_with_fundamentals(candidates[:25])
        candidates.sort(key=lambda x: x["score"], reverse=True)

    top_picks = candidates[:MAX_TOP_PICKS]
    elapsed_sec = int(time.time() - start_ts)

    print(f"\nFull NSE Scan complete in {elapsed_sec}s! Matched {len(candidates)} stocks.")
    if top_picks:
        print(f"👑 #1 BEST STOCK: {top_picks[0]['symbol']} (Score: {top_picks[0]['score']:.1f})")
    print(f"Sending top {len(top_picks)} best pick(s) to Telegram...")

    msg = build_telegram_watchlist(top_picks, total_stocks, len(candidates))
    send_telegram_message(msg)
    print("Done!\n")


def main():
    print("==========================================================")
    print("  TradePulse IN — ALL-NSE Swing Trade EOD Scanner v2.0")
    print("==========================================================")
    if not AUTO_SCHEDULE_DAILY:
        run_eod_swing_scan()
        return

    last_run_date = None
    print("Waiting for 4:00 PM IST (Mon–Fri)... Press Ctrl + C to stop.")
    try:
        while True:
            now = get_ist_now()
            is_weekday = now.weekday() <= 4
            is_scan_time = (now.hour == DAILY_SCAN_HOUR_IST and now.minute >= DAILY_SCAN_MINUTE_IST)
            if is_weekday and is_scan_time and last_run_date != now.date():
                run_eod_swing_scan()
                last_run_date = now.date()
            time.sleep(30)
    except KeyboardInterrupt:
        print("\nSwing EOD Bot stopped safely. Happy Trading!")


if __name__ == "__main__":
    main()
