import html
import io
import json
import os
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests
import yfinance as yf

# === GITHUB SECRETS THEKE AUTOMATICALLY LOAD HOBE ===
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

IST = timezone(timedelta(hours=5, minutes=30))
TOP_PICKS_LIMIT = 15          # Top 15 Mid + Large Cap stocks
CHUNK_SIZE = 5                # Telegram 4096-char limit bachate 5-ta kore split
BATCH_SIZE = 100
MIN_MARKET_CAP_CR = 5000      # ₹5,000 Cr+ (small-cap bad dite)
LARGE_CAP_CR = 20000          # Large vs Mid tag threshold
MAX_FUNDAMENTAL_CHECKS = 200  # 15-ta Mid/Large-Cap khujte max candidate check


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
            print(f"Telegram API error ({resp.status_code}): {resp.text}")
    except Exception as e:
        print(f"Telegram send failed: {e}")


def save_latest_alerts(symbols: list[str], out_file: str = "latest_alerts.json") -> None:
    clean_symbols = sorted(set(s.replace(".NS", "").upper().strip() for s in symbols if s))
    payload = {
        "date": get_ist_now().strftime("%Y-%m-%d"),
        "symbols": clean_symbols,
    }
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"Saved {out_file} with {len(clean_symbols)} symbols: {clean_symbols}")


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
        print(f"NSE CSV fetch failed ({e}), using fallback Nifty list.")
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
        nifty = yf.download("^NSEI", period="3mo", interval="1d", auto_adjust=True, progress=False)
        if isinstance(nifty.columns, pd.MultiIndex):
            nifty.columns = nifty.columns.get_level_values(0)
        nifty = nifty.dropna(subset=["Close"]).sort_index()
        if len(nifty) >= 21 and float(nifty["Close"].iloc[-21]) > 0:
            return float((nifty["Close"].iloc[-1] / nifty["Close"].iloc[-21] - 1) * 100)
    except Exception as e:
        print(f"Nifty fetch error: {e}")
    return 0.0


def check_stage2_fundamentals(
    symbol: str, turnover_cr: float
) -> tuple[bool, bool | None, float | None]:
    """Stage 2 Check: Market Cap >= MIN_MARKET_CAP_CR + Operating Cash Flow (OCF)."""
    mcap_cr: float | None = None
    ocf_positive: bool | None = None
    try:
        ticker = yf.Ticker(f"{symbol}.NS")

        # 1. Age Market Cap check (fast_info -> info fallback)
        try:
            mcap = getattr(ticker.fast_info, "market_cap", None)
        except Exception:
            mcap = None

        if not mcap:
            try:
                mcap = (ticker.info or {}).get("marketCap")
            except Exception:
                mcap = None

        if mcap and mcap > 0:
            mcap_cr = float(mcap) / 1e7
            if mcap_cr < MIN_MARKET_CAP_CR:
                return False, None, mcap_cr  # Small-cap hole cashflow call skip korbe
        elif turnover_cr < 50.0:
            return False, None, None

        # 2. Qualified stock-er jonno OCF check
        cf = ticker.cashflow
        if cf is not None and not cf.empty:
            for row_name in ["Operating Cash Flow", "Total Cash From Operating Activities"]:
                if row_name in cf.index:
                    vals = cf.loc[row_name].dropna()
                    if not vals.empty:
                        ocf_positive = bool(vals.iloc[0] > 0)
                        break
    except Exception as e:
        print(f"Fundamental check failed for {symbol}: {e}")
        if mcap_cr is None and turnover_cr < 50.0:
            return False, None, None

    return True, ocf_positive, mcap_cr


def analyze_stock(symbol: str, df: pd.DataFrame, nifty_ret_20d: float) -> dict | None:
    if df is None or len(df) < 65:
        return None

    df = df.dropna(subset=["Open", "High", "Low", "Close", "Volume"]).sort_index().copy()
    if len(df) < 65:
        return None

    close = float(df["Close"].iloc[-1])
    prev_close = float(df["Close"].iloc[-2])
    open_p = float(df["Open"].iloc[-1])
    high = float(df["High"].iloc[-1])
    low = float(df["Low"].iloc[-1])
    vol = float(df["Volume"].iloc[-1])
    close_20d_ago = float(df["Close"].iloc[-21])

    if prev_close <= 0 or close_20d_ago <= 0:
        return None

    # 1. Price & Liquidity Filter (Min ₹50 & Min ₹10 Cr daily turnover)
    if close < 50 or close > 20000:
        return None
    turnover_cr = (close * vol) / 1e7
    if turnover_cr < 10.0:
        return None

    # 2. Anti-Chasing Filter (-1.5% to +5.0% — boro 8-9% spike skip, tight base allow)
    day_chg_pct = ((close - prev_close) / prev_close) * 100
    if day_chg_pct < -1.5 or day_chg_pct > 5.0:
        return None
    if high == low:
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

    # 4. Trend & Balanced Pre-Breakout Filters
    if not (close >= e20 * 0.99 and close > e50):
        return None
    if close > e20 + (2.2 * atr):  # Extended stock anti-chasing guard
        return None
    if not (45 <= rsi <= 68):
        return None
    if vol_ratio < 0.7:            # Tight base volume dry-up allow
        return None

    # 5. Relative Strength vs Nifty 50 (20-day)
    stock_ret_20d = float((close / close_20d_ago - 1) * 100)
    rs_score = stock_ret_20d - nifty_ret_20d
    if rs_score < -1.0:
        return None

    # 6. Pre-Breakout & Pullback Setup Classification (Tier 1 -> Tier 2)
    prev_20_high = float(df["High"].iloc[-21:-1].max())
    prev_10_low = float(df["Low"].iloc[-11:-1].min())
    if prev_20_high <= 0:
        return None
    dist_to_20h_pct = ((prev_20_high - close) / prev_20_high) * 100

    setup = None
    score = 45.0

    # Tier 1: A+ High-Priority Setups
    if 0.0 <= dist_to_20h_pct <= 4.0 and close >= open_p * 0.995 and vol_ratio >= 0.8:
        setup = "Pre-Breakout Tight Base"
        score += 25
    elif low <= e20 * 1.02 and close > e20 and close >= open_p * 0.995:
        setup = "20 EMA Pullback Bounce"
        score += 22
    elif low < prev_10_low and close > prev_10_low and close > open_p:
        setup = "SMC Liquidity Sweep"
        score += 24
    elif close > prev_20_high and vol_ratio >= 1.3:
        setup = "Fresh Breakout (Controlled)"
        score += 22
    # Tier 2: Non-extended swing bases (slow dine Top 15 fill korte)
    elif 0.0 <= dist_to_20h_pct <= 8.0 and abs(day_chg_pct) <= 2.5 and close > e50:
        setup = "Consolidation / Base Build"
        score += 14
    elif close >= e20 * 0.99 and close > e50 and vol_ratio >= 1.0:
        setup = "Trend Continuation Watch"
        score += 12
    else:
        return None

    # Scoring Bonuses (Max 100 -> 10.0 Rating; leaders opore thakbe)
    if close > e20 and e20 > e50:
        score += 5
    if 1.3 <= vol_ratio <= 3.5:
        score += 7
    elif vol_ratio > 3.5:
        score += 4
    if rs_score >= 8.0:
        score += 9
    elif rs_score >= 4.0:
        score += 6
    elif rs_score >= 1.5:
        score += 3
    if turnover_cr >= 50.0:
        score += 4
    if 52 <= rsi <= 62:
        score += 5

    # Risk Management Levels
    buy_above = round(high * 1.002, 2)
    sl = round(max(low - (0.5 * atr), buy_above * 0.94), 2)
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


def send_telegram_watchlist(picks: list[dict], total_scanned: int, total_matched: int):
    today_str = get_ist_now().strftime("%d %b %Y (%a)")

    if not picks:
        msg = (
            f"📅 <b>PRE-BREAKOUT SWING SCAN – {today_str}</b>\n"
            f"🔎 Scanned: <b>{total_scanned} NSE Stocks</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"No A+ Mid/Large-Cap pre-breakout setups qualified today.\n"
            f"<i>Discipline Tip: Protecting capital on slow days is also an edge!</i>"
        )
        send_telegram_message(msg)
        return

    total_parts = (len(picks) + CHUNK_SIZE - 1) // CHUNK_SIZE

    for part_idx in range(total_parts):
        start = part_idx * CHUNK_SIZE
        chunk = picks[start : start + CHUNK_SIZE]

        if part_idx == 0:
            lines = [
                f"🏆 <b>TOP {len(picks)} PRE-BREAKOUT SWING PICKS (MID &amp; LARGE CAP)</b>",
                f"📅 Date: <b>{today_str}</b> | Scanned: <b>{total_scanned}</b> | Matched: <b>{total_matched}</b>",
                f"📄 Part <b>1/{total_parts}</b>",
                f"━━━━━━━━━━━━━━━━━━",
            ]
        else:
            lines = [
                f"🏆 <b>PRE-BREAKOUT SWING PICKS (Part {part_idx + 1}/{total_parts})</b>",
                f"━━━━━━━━━━━━━━━━━━",
            ]

        for offset, p in enumerate(chunk):
            rank = start + offset + 1
            safe_symbol = html.escape(p["symbol"])
            tv_url = f"https://www.tradingview.com/chart/?symbol=NSE%3A{quote(p['symbol'], safe='')}"
            rank_badge = "👑 #1 BEST PICK" if rank == 1 else f"#{rank}"
            rating = round(min(max(p["score"] / 10.0, 1.0), 10.0), 1)

            ocf_val = p.get("ocf_positive")
            if ocf_val is True:
                ocf_status = "Positive ✅"
            elif ocf_val is False:
                ocf_status = "Negative ⚠️"
            else:
                ocf_status = "N/A"

            mcap_cr = p.get("mcap_cr")
            if mcap_cr is None:
                cap_tag = "Cap N/A"
            elif mcap_cr >= LARGE_CAP_CR:
                cap_tag = "Large"
            else:
                cap_tag = "Mid"

            lines.append(
                f"\n<b>{rank_badge} | <a href='{tv_url}'>{safe_symbol}</a></b> ({cap_tag}) — ₹{p['close']:.2f} ({p['day_chg_pct']:+.2f}%)\n"
                f"⭐ <b>Rating:</b> {rating}/10 | 💵 <b>OCF:</b> {ocf_status}\n"
                f"🎯 <b>Setup:</b> {p['setup']}\n"
                f"📊 <b>RS vs Nifty:</b> {p['rs_score']:+.1f}% | 🔥 <b>Vol:</b> {p['vol_ratio']:.1f}x | <b>RSI:</b> {p['rsi']:.1f}\n"
                f"🟢 <b>Buy Above:</b> ₹{p['buy_above']:.2f}\n"
                f"🛑 <b>SL:</b> ₹{p['sl']:.2f} | 🏆 <b>1:2 Target:</b> ₹{p['target']:.2f}"
            )

        if part_idx == total_parts - 1:
            lines.append(
                "\n━━━━━━━━━━━━━━━━━━\n"
                "⚠️ <i>Enter ONLY after 9:30 AM if price crosses 'Buy Above' with healthy NIFTY 50 trend. Log in TradePulse!</i>"
            )

        send_telegram_message("\n".join(lines))
        if part_idx < total_parts - 1:
            time.sleep(0.5)


def run_eod_swing_scan():
    print("Starting ALL-NSE Pre-Breakout Swing Scan (Top 15 Mid & Large Cap)...")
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
                auto_adjust=True,
                threads=True,
                progress=False,
            )
            if data is None or data.empty:
                continue

            is_multi = isinstance(data.columns, pd.MultiIndex)
            for sym in batch:
                tk = f"{sym}.NS"
                total_scanned += 1
                try:
                    if is_multi:
                        if tk not in data.columns.get_level_values(0):
                            continue
                        df_sym = data[tk].copy()
                    else:
                        if len(batch) > 1:
                            continue
                        df_sym = data.copy()

                    res = analyze_stock(sym, df_sym, nifty_ret_20d)
                    if res:
                        candidates.append(res)
                except Exception:
                    continue
        except Exception as e:
            print(f"Batch {i} error: {e}")

    # Score onujayi sort kore Stage 2 (Market Cap + OCF) check
    candidates.sort(key=lambda x: x["score"], reverse=True)
    top_picks = []
    checked_count = 0

    for c in candidates[:MAX_FUNDAMENTAL_CHECKS]:
        checked_count += 1
        is_mid_large, ocf_pos, mcap_cr = check_stage2_fundamentals(
            c["symbol"], c["turnover_cr"]
        )
        if not is_mid_large:
            continue  # Small-cap skip
        c["ocf_positive"] = ocf_pos
        c["mcap_cr"] = mcap_cr
        if ocf_pos is True:
            c["score"] = min(c["score"] + 3.0, 100.0)
        top_picks.append(c)
        if len(top_picks) >= TOP_PICKS_LIMIT:
            break
        time.sleep(0.1)

    top_picks.sort(key=lambda x: x["score"], reverse=True)
    save_latest_alerts([p["symbol"] for p in top_picks])
    send_telegram_watchlist(top_picks, total_scanned, len(candidates))
    print(
        f"Scan complete! Scanned: {total_scanned}, Technical Matched: {len(candidates)}, "
        f"Fundamental Checked: {checked_count}, Final Picks: {len(top_picks)}"
    )


if __name__ == "__main__":
    run_eod_swing_scan()
