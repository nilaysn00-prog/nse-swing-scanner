import io
import os
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import requests
import yfinance as yf

# === GITHUB SECRETS THEKE AUTOMATICALLY LOAD HOBE ===
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

IST = timezone(timedelta(hours=5, minutes=30))
TOP_PICKS_LIMIT = 5
BATCH_SIZE = 100


def get_ist_now() -> datetime:
    return datetime.now(IST)


def send_telegram_message(text: str):
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("Telegram credentials missing! Printing message instead:\n", text)
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=15)
        if resp.status_code != 200:
            print(f"Telegram API error: {resp.text}")
    except Exception as e:
        print(f"Telegram send failed: {e}")


def fetch_all_nse_symbols() -> list[str]:
    """NSE-er official EQUITY_L.csv theke shob EQ series stock-er list ane."""
    url = "https://archives.nseindia.com/content/equities/EQUITY_L.csv"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        resp = requests.get(url, headers=headers, timeout=20)
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.text))
        df.columns = [c.strip().upper() for c in df.columns]
        if "SERIES" in df.columns:
            df = df[df["SERIES"].str.strip() == "EQ"]
        symbols = df["SYMBOL"].dropna().str.strip().unique().tolist()
        return [s for s in symbols if s.isalnum() or "-" in s or "&" in s]
    except Exception as e:
        print(f"NSE CSV fetch failed ({e}), using fallback Nifty 50 list.")
        return [
            "RELIANCE", "TCS", "HDFCBANK", "ICICIBANK", "INFY", "SBIN", "BHARTIARTL",
            "ITC", "LTIM", "LT", "AXISBANK", "KOTAKBANK", "BAJFINANCE", "MARUTI",
            "SUNPHARMA", "TITAN", "TRENT", "BEL", "HAL", "BSE", "NATCOPHARM", "TATAMOTORS"
        ]


def compute_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def compute_atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    high_low = df["High"] - df["Low"]
    high_close = (df["High"] - df["Close"].shift()).abs()
    low_close = (df["Low"] - df["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return tr.rolling(window=period).mean()


def get_nifty_return_20d() -> float:
    try:
        nifty = yf.download("^NSEI", period="3mo", interval="1d", progress=False)
        if isinstance(nifty.columns, pd.MultiIndex):
            nifty.columns = nifty.columns.get_level_values(0)
        if len(nifty) >= 21:
            return float((nifty["Close"].iloc[-1] / nifty["Close"].iloc[-21] - 1) * 100)
    except Exception as e:
        print(f"Nifty fetch error: {e}")
    return 0.0


def check_stage2_ocf(symbol: str) -> bool:
    """Stage 2 Fundamental Check: Operating Cash Flow (OCF) positive kina check kore."""
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        cf = ticker.cashflow
        if cf is not None and not cf.empty:
            for row_name in ["Operating Cash Flow", "Total Cash From Operating Activities"]:
                if row_name in cf.index:
                    val = cf.loc[row_name].dropna().iloc[0]
                    return bool(val > 0)
    except Exception:
        pass
    return True  # Data unavailable hole benefit of doubt


def analyze_stock(symbol: str, df: pd.DataFrame, nifty_ret_20d: float) -> dict | None:
    if df is None or len(df) < 65:
        return None

    df = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"]).copy()
    if len(df) < 65:
        return None

    close = float(df["Close"].iloc[-1])
    prev_close = float(df["Close"].iloc[-2])
    open_p = float(df["Open"].iloc[-1])
    high = float(df["High"].iloc[-1])
    low = float(df["Low"].iloc[-1])
    vol = float(df["Volume"].iloc[-1])

    # 1. Price & Liquidity Filter (Min ₹50 & Min ₹10 Cr daily turnover)
    if close < 50 or close > 15000:
        return None
    turnover_cr = (close * vol) / 1e7
    if turnover_cr < 10.0:
        return None

    # 2. Circuit / Over-extended Filter
    day_chg_pct = ((close - prev_close) / prev_close) * 100
    if day_chg_pct < 1.0 or day_chg_pct > 12.0:
        return None
    if high == low:  # Upper circuit locked
        return None

    # 3. Moving Averages & Indicators
    ema20 = df["Close"].ewm(span=20, adjust=False).mean()
    ema50 = df["Close"].ewm(span=50, adjust=False).mean()
    rsi_series = compute_rsi(df["Close"], 14)
    atr_series = compute_atr(df, 14)

    e20 = float(ema20.iloc[-1])
    e50 = float(ema50.iloc[-1])
    rsi = float(rsi_series.iloc[-1])
    atr = float(atr_series.iloc[-1])
    avg_vol20 = float(df["Volume"].iloc[-21:-1].mean())

    if np.isnan(rsi) or np.isnan(atr) or avg_vol20 <= 0:
        return None

    vol_ratio = vol / avg_vol20

    # 4. Trend & Anti-Chasing Filter
    if not (close > e20 and e20 > e50):
        return None
    if close > e20 + (2.5 * atr):  # Too extended from 20 EMA
        return None
    if not (55 <= rsi <= 75):
        return None
    if vol_ratio < 1.5:
        return None

    # 5. Relative Strength vs Nifty 50 (20-day)
    stock_ret_20d = float((close / df["Close"].iloc[-21] - 1) * 100)
    rs_score = stock_ret_20d - nifty_ret_20d
    if rs_score < 2.0:
        return None

    # 6. Setup Classification
    prev_20_high = float(df["High"].iloc[-21:-1].max())
    prev_10_low = float(df["Low"].iloc[-11:-1].min())

    setup = None
    score = 50.0

    if close > prev_20_high and vol_ratio >= 2.0:
        setup = "Breakout + Volume"
        score += 20
    elif low <= e20 * 1.015 and close > e20 and close > open_p:
        setup = "20 EMA Pullback Bounce"
        score += 18
    elif low < prev_10_low and close > prev_10_low and close > open_p:
        setup = "SMC Liquidity Sweep"
        score += 22
    else:
        return None

    # Scoring Bonuses (Max 100 -> 10.0 Rating)
    if vol_ratio >= 3.0:
        score += 10
    elif vol_ratio >= 2.0:
        score += 6
    if rs_score >= 10.0:
        score += 10
    elif rs_score >= 5.0:
        score += 6
    if turnover_cr >= 50.0:
        score += 5
    if 60 <= rsi <= 70:
        score += 5

    # Risk Management Levels
    buy_above = round(high * 1.002, 2)
    sl = round(max(low - (0.5 * atr), buy_above * 0.93), 2)
    risk = max(buy_above - sl, 1.0)
    target_1_2 = round(buy_above + (2.0 * risk), 2)

    return {
        "symbol": symbol,
        "close": close,
        "day_chg_pct": day_chg_pct,
        "setup": setup,
        "vol_ratio": vol_ratio,
        "rsi": rsi,
        "turnover_cr": turnover_cr,
        "rs_score": rs_score,
        "buy_above": buy_above,
        "sl": sl,
        "target": target_1_2,
        "score": min(score, 100.0),
    }


def build_telegram_watchlist(picks: list[dict], total_scanned: int, total_matched: int) -> str:
    today_str = get_ist_now().strftime("%d %b %Y (%a)")

    if not picks:
        return (
            f"📅 <b>ALL-NSE Swing Scan – {today_str}</b>\n"
            f"🔎 Scanned: <b>{total_scanned} NSE Stocks</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"No A+ high-probability bullish swing setups qualified today.\n"
            f"<i>Discipline Tip: Protecting capital on slow days is also an edge!</i>"
        )

    lines = [
        f"🏆 <b>BEST BULLISH SWING STOCKS (ALL NSE v2.0)</b>",
        f"📅 Date: <b>{today_str}</b> | Scanned: <b>{total_scanned}</b> | Matched: <b>{total_matched}</b>",
        f"━━━━━━━━━━━━━━━━━━",
    ]

    for idx, p in enumerate(picks, start=1):
        tv_url = f"https://www.tradingview.com/chart/?symbol=NSE%3A{p['symbol']}"
        rank_badge = "👑 #1 BEST PICK" if idx == 1 else f"#{idx}"
        rating = round(min(max(p["score"] / 10.0, 1.0), 10.0), 1)
        ocf_status = "Positive ✅" if p.get("ocf_positive", True) else "Negative ⚠️"

        lines.append(
            f"\n<b>{rank_badge} | <a href='{tv_url}'>{p['symbol']}</a></b> — ₹{p['close']:.2f} (+{p['day_chg_pct']:.2f}%)\n"
            f"⭐ <b>Rating:</b> {rating}/10 | 💵 <b>OCF:</b> {ocf_status}\n"
            f"🎯 <b>Setup:</b> {p['setup']}\n"
            f"📊 <b>RS vs Nifty:</b> {p['rs_score']:+.1f}% | 🔥 <b>Vol:</b> {p['vol_ratio']:.1f}x | <b>RSI:</b> {p['rsi']:.1f}\n"
            f"🟢 <b>Buy Above:</b> ₹{p['buy_above']:.2f}\n"
            f"🛑 <b>SL:</b> ₹{p['sl']:.2f} | 🏆 <b>1:2 Target:</b> ₹{p['target']:.2f}"
        )

    lines.append(
        "\n━━━━━━━━━━━━━━━━━━\n"
        "⚠️ <i>Enter ONLY after 9:30 AM if price crosses 'Buy Above' with healthy NIFTY 50 trend. Log in TradePulse!</i>"
    )
    return "\n".join(lines)


def run_eod_swing_scan():
    print("Starting ALL-NSE Swing Scan v2.0...")
    symbols = fetch_all_nse_symbols()
    nifty_ret_20d = get_nifty_return_20d()
    print(f"Total NSE symbols: {len(symbols)} | Nifty 20D Return: {nifty_ret_20d:.2f}%")

    candidates = []
    total_scanned = 0

    for i in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[i : i + BATCH_SIZE]
        yf_tickers = [f"{s}.NS" for s in batch]
        try:
            data = yf.download(
                yf_tickers,
                period="6mo",
                interval="1d",
                group_by="ticker",
                threads=True,
                progress=False,
            )
            for sym in batch:
                tk = f"{sym}.NS"
                total_scanned += 1
                try:
                    df_sym = data[tk] if len(batch) > 1 else data
                    res = analyze_stock(sym, df_sym, nifty_ret_20d)
                    if res:
                        candidates.append(res)
                except Exception:
                    continue
        except Exception as e:
            print(f"Batch {i} error: {e}")

    # Score onujayi sort kore Top picks-e Stage 2 OCF check
    candidates.sort(key=lambda x: x["score"], reverse=True)
    top_picks = []
    for c in candidates[: TOP_PICKS_LIMIT * 2]:
        c["ocf_positive"] = check_stage2_ocf(c["symbol"])
        if c["ocf_positive"]:
            c["score"] = min(c["score"] + 3.0, 100.0)
        top_picks.append(c)
        if len(top_picks) >= TOP_PICKS_LIMIT:
            break

    top_picks.sort(key=lambda x: x["score"], reverse=True)
    msg = build_telegram_watchlist(top_picks, total_scanned, len(candidates))
    send_telegram_message(msg)
    print(f"Scan complete! Scanned: {total_scanned}, Matched: {len(candidates)}")


if __name__ == "__main__":
    run_eod_swing_scan()

import json
from datetime import datetime, timezone, timedelta

def save_latest_alerts(symbols: list[str], out_file: str = "latest_alerts.json") -> None:
    ist = timezone(timedelta(hours=5, minutes=30))
    payload = {
        "date": datetime.now(ist).strftime("%Y-%m-%d"),
        "symbols": sorted(set(s.replace(".NS", "").upper().strip() for s in symbols if s)),
    }
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
