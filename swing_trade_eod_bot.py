"""
===============================================================================
TradePulse IN — NSE Swing Trade EOD (ALL NSE Stocks) Telegram Scanner Bot
===============================================================================
Description:
    Automatically fetches the official NSE Equity list (~2,000+ EQ stocks)
    and scans ALL stocks in fast parallel batches on the DAILY (1D) timeframe
    after market close to find the #1 BEST & Top-Ranked BULLISH SWING setups
    for the next trading day.
    Checks two proven Swing Setups:
      SETUP A — Fresh Breakout Momentum:
        1. Strong Uptrend: Close > 20 EMA > 50 EMA (and Close > 200 EMA)
        2. Breakout: Today's Close > Highest High of previous 10 trading days
        3. Volume Accumulation: Today's Volume >= 1.5x of 20-Day Avg Volume
        4. Strong Daily Candle: Green candle closing in the top 30% of its range
        5. Healthy RSI (14): Between 55 and 72 (strong, not overbought)

      SETUP B — Demand / 20 EMA Pullback Bounce:
        1. Uptrend: Close > 20 EMA > 50 EMA > 200 EMA
        2. Pullback Test: Today's Low touched near 20 EMA (within 1.5%)
        3. Bullish Reversal Candle: Strong green close above previous day's high
        4. Volume Confirmation: Volume >= 1.2x of 20-Day Avg Volume
        5. Healthy RSI (14): Between 50 and 68

    Sends a ranked "Tomorrow's Swing Watchlist" directly to your Telegram with:
      - Trigger Entry (Above Today's High)
      - Reference Stop-Loss (Below Today's Low)
      - 1:2 Risk-Reward Reference Target
      - Direct TradingView Daily Chart Link

Requirements (Install once via Command Prompt / Terminal):
    pip install yfinance pandas requests

Disclaimer:
    For educational & technical scanning purposes only. Not SEBI-registered
    investment advice. Always check the Daily chart & NIFTY 50 trend before entry.
===============================================================================
"""

import io
import os
import time
from datetime import datetime, timedelta, timezone
import requests
import pandas as pd
import yfinance as yf


# =============================================================================
# 1. USER CONFIGURATION (EDIT THESE TWO VALUES)
# =============================================================================

# Paste your Telegram Bot Token (from @BotFather) & Chat ID (from @userinfobot)
# Automatically reads from GitHub Actions Secrets when running in the cloud
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "YOUR_TELEGRAM_BOT_TOKEN_HERE")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "YOUR_TELEGRAM_CHAT_ID_HERE")

# Scan Universe Options:
#   "ALL_NSE"   -> Scans ALL ~2,000+ NSE EQ-series stocks (Official NSE List)
#   "NIFTY_500" -> Scans Top 500 NSE stocks (Faster: ~45 seconds)
SCAN_UNIVERSE = "ALL_NSE"

# Batch size for parallel downloading (50 is fast & safe from rate limits)
BATCH_SIZE = 50

# If False: Runs ONE full scan immediately and exits (Best for manual evening run)
# If True : Keeps running and automatically scans Mon-Fri at 04:00 PM IST
AUTO_SCHEDULE_DAILY = False
DAILY_SCAN_HOUR_IST = 16    # 16 = 4:00 PM IST (After NSE closes at 3:30 PM)
DAILY_SCAN_MINUTE_IST = 0

# Maximum number of top-ranked stocks to send in your Telegram alert
# (Set to 1 if you ONLY want the single #1 Best Stock, or 5 for Top 5)
MAX_TOP_PICKS = 5

# Quality & Liquidity Filters (Avoids penny stocks & illiquid operator stocks)
MIN_STOCK_PRICE = 50.0
MIN_DAILY_TURNOVER_CR = 5.0  # Minimum ₹5 Crore avg daily turnover

# Fallback Watchlist (Used only if NSE official CSV cannot be reached)
FALLBACK_NSE_WATCHLIST = [
    "HAL.NS", "MAZDOCK.NS", "COCHINSHIP.NS", "BDL.NS", "IRCTC.NS",
    "RVNL.NS", "IRFC.NS", "PFC.NS", "RECLTD.NS", "BHEL.NS",
    "DLF.NS", "GODREJPROP.NS", "INDIGO.NS", "ZOMATO.NS", "DIXON.NS",
    "POLYCAB.NS", "CUMMINSIND.NS", "ABB.NS", "SIEMENS.NS", "CGPOWER.NS",
    "TVSMOTOR.NS", "CHOLAFIN.NS", "BANKBARODA.NS", "CANBK.NS", "PNB.NS"
]

IST = timezone(timedelta(hours=5, minutes=30))


# =============================================================================
# 2. HELPER FUNCTIONS: NSE FULL STOCK LIST, TIME & TELEGRAM
# =============================================================================

def fetch_nse_stock_universe() -> list[str]:
    """
    Fetches the official live NSE stock symbol list from NSE Archives.
    - ALL_NSE   : All active EQ-series equity stocks (~2,000+ stocks)
    - NIFTY_500 : Top 500 liquid NSE stocks
    Falls back to FALLBACK_NSE_WATCHLIST if offline/blocked.
    """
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

        # Keep only normal EQ-series stocks (skips BE/SM/BZ/illiquid segments)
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

        # Convert to Yahoo Finance NSE format (e.g., RELIANCE -> RELIANCE.NS)
        yf_symbols = [f"{s}.NS" for s in symbols if s and s.isalnum() or "-" in s or "&" in s]
        if len(yf_symbols) >= 100:
            print(f"Loaded {len(yf_symbols)} active NSE EQ stocks successfully!")
            return yf_symbols

    except Exception as err:
        print(f"[Warning] Could not fetch NSE live list ({err}). Using fallback watchlist.")

    return FALLBACK_NSE_WATCHLIST


def get_ist_now() -> datetime:
    """Returns current timestamp in Indian Standard Time (IST)."""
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
# 3. TECHNICAL INDICATOR HELPERS (RSI & DATAFRAME CLEANER)
# =============================================================================

def calculate_rsi(close_series: pd.Series, period: int = 14) -> pd.Series:
    """Computes Wilder-style Exponential RSI (14)."""
    delta = close_series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)

    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()

    rs = avg_gain / avg_loss.replace(0, float("nan"))
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(50.0)


def normalize_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Flattens MultiIndex columns and drops incomplete rows."""
    if df is None or df.empty:
        return pd.DataFrame()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    required_cols = ["Open", "High", "Low", "Close", "Volume"]
    if not all(col in df.columns for col in required_cols):
        return pd.DataFrame()

    return df[required_cols].dropna().copy()


# =============================================================================
# 4. SWING TRADE DAILY ANALYZER (FAST BATCH ENGINE)
# =============================================================================

def analyze_swing_dataframe(symbol: str, raw_df: pd.DataFrame) -> dict | None:
    """
    Evaluates a single stock's Daily (1D) DataFrame to check if it qualifies
    for a high-probability next-day Bullish Swing Trade.
    """
    try:
        df = normalize_dataframe(raw_df)

        # Need at least 60 trading days (200+ ideal for 200 EMA)
        if len(df) < 60:
            return None

        # Calculate Daily Swing Indicators
        df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
        df["EMA50"] = df["Close"].ewm(span=50, adjust=False).mean()
        df["EMA200"] = df["Close"].ewm(span=200, adjust=False).mean()
        df["RSI14"] = calculate_rsi(df["Close"], period=14)
        df["VolSMA20"] = df["Volume"].rolling(window=20).mean()

        # Latest completed daily candle & previous day's candle
        curr = df.iloc[-1]
        prev = df.iloc[-2]
        prev_10_high = float(df["High"].iloc[-11:-1].max())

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

        if close_p < MIN_STOCK_PRICE or avg_vol <= 0 or high_p <= low_p:
            return None

        # Liquidity Filter: Skip low-volume / operator stocks (< ₹5 Cr avg daily turnover)
        avg_turnover_cr = (close_p * avg_vol) / 1e7
        if avg_turnover_cr < MIN_DAILY_TURNOVER_CR:
            return None

        vol_ratio = volume / avg_vol
        day_change_pct = ((close_p - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0

        # Skip circuit-locked or overextended 15%+ spikes (poor risk-reward next day)
        if day_change_pct > 14.0 or day_change_pct < 0.5:
            return None

        # Candle Psychology: Close position within the day's range (1.0 = closed right at High)
        candle_range = high_p - low_p
        close_position = (close_p - low_p) / candle_range
        is_strong_green = (close_p > open_p) and (close_position >= 0.65)

        # Core Uptrend Alignment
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

        # Reference Swing Levels for Tomorrow
        entry_trigger = round(high_p * 1.001, 2)
        ref_sl = round(max(low_p * 0.998, entry_trigger * 0.95), 2)
        risk = max(entry_trigger - ref_sl, 0.5)
        ref_target_1_2 = round(entry_trigger + (risk * 2.0), 2)

        clean_name = symbol.replace(".NS", "")
        return {
            "symbol": clean_name,
            "setup": setup_tag,
            "close": close_p,
            "day_pct": day_change_pct,
            "vol_ratio": vol_ratio,
            "turnover_cr": avg_turnover_cr,
            "rsi": rsi,
            "ema20": ema20,
            "entry": entry_trigger,
            "sl": ref_sl,
            "target": ref_target_1_2,
            "score": score
        }

    except Exception:
        return None


def build_telegram_watchlist(picks: list[dict], total_scanned: int, total_matched: int) -> str:
    """Formats the #1 Best Stock & Top-Ranked Swing Watchlist into a Telegram message."""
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
        f"🏆 <b>BEST BULLISH SWING STOCKS (ALL NSE)</b>",
        f"📅 Date: <b>{today_str}</b> | Scanned: <b>{total_scanned}</b> | Matched: <b>{total_matched}</b>",
        f"━━━━━━━━━━━━━━━━━━━━"
    ]

    for idx, p in enumerate(picks, start=1):
        tv_url = f"https://www.tradingview.com/chart/?symbol=NSE%3A{p['symbol']}"
        rank_badge = "👑 #1 BEST PICK" if idx == 1 else f"#{idx}"
        lines.append(
            f"\n<b>{rank_badge}: {p['symbol']}</b> — ₹{p['close']:.2f} (+{p['day_pct']:.2f}%)\n"
            f"   🎯 <b>Setup:</b> {p['setup']}\n"
            f"   📊 <b>Vol:</b> {p['vol_ratio']:.1f}x Avg | <b>RSI:</b> {p['rsi']:.1f} | <b>Turnover:</b> ₹{p['turnover_cr']:.0f}Cr\n"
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
    """Fetches ALL NSE stocks, scans them in fast parallel batches, and sends the best picks to Telegram."""
    start_ts = time.time()
    start_time = get_ist_now().strftime("%d-%b-%Y %I:%M %p IST")
    watchlist = fetch_nse_stock_universe()
    total_stocks = len(watchlist)
    total_batches = (total_stocks + BATCH_SIZE - 1) // BATCH_SIZE

    print(f"\n[{start_time}] Scanning {total_stocks} NSE stocks in {total_batches} fast batches...")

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

                result = analyze_swing_dataframe(symbol, stock_df)
                if result:
                    candidates.append(result)
                    batch_matches += 1
            except Exception:
                continue

        print(f"Found {batch_matches} match(es)")
        time.sleep(0.5)

    # Sort all matched stocks across NSE by highest Swing Strength Score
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


# =============================================================================
# 5. MAIN EXECUTION
# =============================================================================

def main():
    print("==========================================================")
    print("  TradePulse IN — ALL-NSE Swing Trade EOD Scanner Bot")
    print("==========================================================")
    print(f"Scan Universe    : {SCAN_UNIVERSE} (Batch Size: {BATCH_SIZE})")
    print(f"Min Turnover     : ₹{MIN_DAILY_TURNOVER_CR} Cr | Min Price: ₹{MIN_STOCK_PRICE}")
    print(f"Top Picks Sent   : Top {MAX_TOP_PICKS} Best Ranked Stock(s)")
    print(f"Mode             : {'Daily Auto-Schedule (4:00 PM IST)' if AUTO_SCHEDULE_DAILY else 'Run Once Immediately'}")

    if not AUTO_SCHEDULE_DAILY:
        run_eod_swing_scan()
        return

    # Optional: Keep running in background and scan every Mon-Fri at 4:00 PM IST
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
