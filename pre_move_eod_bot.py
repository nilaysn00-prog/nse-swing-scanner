import html
import io
import os
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests
import yfinance as yf

# ============================================================
# CONFIG
# ============================================================
NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
BATCH_SIZE = 50
MIN_PRICE = 50.0
MIN_AVG_TURNOVER_INR = 50_000_000.0  # Rs 5 Cr 20-day avg traded value
MIN_MARKET_CAP_INR = 5_000_000_000.0  # Rs 500 Cr (checked when Yahoo provides it)
MAX_RISK_PCT = 5.5
MAX_FUNDAMENTAL_CHECKS = 25
TOP_ALERTS = 6

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
IST = timezone(timedelta(hours=5, minutes=30))


# ============================================================
# DATA FETCHERS
# ============================================================
def fetch_nse_symbols() -> list[str]:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        ),
        "Accept": "text/csv,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    resp = requests.get(NSE_EQUITY_URL, headers=headers, timeout=30)
    resp.raise_for_status()

    df = pd.read_csv(io.StringIO(resp.text))
    df.columns = [str(c).strip().upper() for c in df.columns]

    if "SYMBOL" not in df.columns:
        raise ValueError(f"Unexpected EQUITY_L.csv columns: {list(df.columns)}")

    if "SERIES" in df.columns:
        df = df[df["SERIES"].astype(str).str.strip().str.upper() == "EQ"]

    symbols = sorted(
        {str(s).strip().upper() for s in df["SYMBOL"].dropna().tolist() if str(s).strip()}
    )
    return symbols


def extract_ticker_df(batch_data: pd.DataFrame, ticker: str) -> pd.DataFrame | None:
    if batch_data is None or batch_data.empty:
        return None

    try:
        if isinstance(batch_data.columns, pd.MultiIndex):
            lvl0 = batch_data.columns.get_level_values(0)
            if ticker not in lvl0:
                return None
            df = batch_data[ticker].copy()
        else:
            df = batch_data.copy()
    except Exception:
        return None

    required = ["Open", "High", "Low", "Close", "Volume"]
    if not all(col in df.columns for col in required):
        return None

    df = df[required].copy()
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df["Volume"] = df["Volume"].fillna(0.0)
    df = df.sort_index()
    return df


def fetch_nifty_returns() -> tuple[float | None, float | None, str]:
    try:
        data = yf.download(
            "^NSEI",
            period="6mo",
            interval="1d",
            auto_adjust=True,
            progress=False,
            multi_level_index=False,
        )
        if data is None or data.empty or "Close" not in data.columns:
            return None, None, "N/A"
        close = data["Close"].dropna().astype(float)
        if len(close) < 65:
            return None, None, str(data.index[-1].date())
        ret_20 = (float(close.iloc[-1]) / float(close.iloc[-21]) - 1.0) * 100.0
        ret_63 = (float(close.iloc[-1]) / float(close.iloc[-64]) - 1.0) * 100.0
        as_of = str(close.index[-1].date())
        return round(ret_20, 2), round(ret_63, 2), as_of
    except Exception as exc:
        print(f"[Nifty RS warning] {exc}")
        return None, None, "N/A"


# ============================================================
# PRE-MOVE TECHNICAL ENGINE
# ============================================================
def check_pre_move_setup(
    symbol: str,
    df: pd.DataFrame,
    nifty_ret_20: float | None,
    nifty_ret_63: float | None,
) -> dict | None:
    if df is None or len(df) < 220:
        return None

    close = df["Close"].astype(float)
    high = df["High"].astype(float)
    low = df["Low"].astype(float)
    open_ = df["Open"].astype(float)
    vol = df["Volume"].astype(float)

    c = float(close.iloc[-1])
    o = float(open_.iloc[-1])
    h = float(high.iloc[-1])
    l = float(low.iloc[-1])
    prev_c = float(close.iloc[-2])

    if c < MIN_PRICE or prev_c <= 0 or o <= 0:
        return None

    # Liquidity filter
    turnover_20 = float((close * vol).rolling(20).mean().iloc[-1])
    if np.isnan(turnover_20) or turnover_20 < MIN_AVG_TURNOVER_INR:
        return None

    # Circuit-lock guard (skip stocks flat High == Low in last 3 sessions)
    if ((high.iloc[-3:] - low.iloc[-3:]).abs() < 1e-6).any():
        return None

    # Stage 2 Trend alignment
    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1])

    if not (c > ema50 and ema50 > ema200):
        return None

    # Anti-chasing filter: must NOT have moved big today
    day_chg = (c / prev_c - 1.0) * 100.0
    body_pct = abs(c - o) / o * 100.0
    dist_ema20 = (c / ema20 - 1.0) * 100.0

    if not (-1.5 <= day_chg <= 2.5):
        return None

    # Relative Strength vs Nifty 50 (avoid sharp laggards)
    ret_20 = (c / float(close.iloc[-21]) - 1.0) * 100.0
    ret_63 = (c / float(close.iloc[-64]) - 1.0) * 100.0
    rs_20 = (ret_20 - nifty_ret_20) if nifty_ret_20 is not None else 0.0
    rs_63 = (ret_63 - nifty_ret_63) if nifty_ret_63 is not None else 0.0

    if nifty_ret_63 is not None and rs_63 < -5.0:
        return None

    # Volatility Contraction metrics
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr5 = float(tr.rolling(5).mean().iloc[-1])
    atr20 = float(tr.rolling(20).mean().iloc[-1])
    if atr20 <= 0 or np.isnan(atr5) or np.isnan(atr20):
        return None
    atr_ratio = atr5 / atr20

    ranges = high - low
    is_nr7 = bool(ranges.iloc[-1] <= ranges.iloc[-7:].min() * 1.05)

    sma20 = close.rolling(20).mean()
    std20 = close.rolling(20).std()
    bb_width = ((4.0 * std20) / sma20).dropna()
    bb_squeeze = False
    if len(bb_width) >= 60:
        window = bb_width.tail(100)
        bb_squeeze = bool(bb_width.iloc[-1] <= window.quantile(0.25))

    # Silent volume dry-up metrics
    vol20 = float(vol.rolling(20).mean().iloc[-1])
    if vol20 <= 0 or np.isnan(vol20):
        return None
    vol3 = float(vol.iloc[-3:].mean())
    vol_dry_ratio = vol3 / vol20
    vol_today_ratio = float(vol.iloc[-1]) / vol20

    # Resistance & 52-week high proximity (exclude today's bar for pivot)
    pivot_20 = float(high.iloc[-21:-1].max())
    dist_to_pivot = (pivot_20 - c) / c * 100.0
    high_52w = float(high.tail(252).max())
    dist_52w = (high_52w - c) / high_52w * 100.0

    setup = None
    trigger = None
    sl = None

    # Setup A: Tight Pre-Breakout Coil (VCP / Squeeze just under resistance)
    if (
        c > ema20
        and 0.0 <= dist_ema20 <= 5.0
        and 0.3 <= dist_to_pivot <= 4.5
        and dist_52w <= 18.0
        and body_pct <= 2.2
        and (atr_ratio < 0.80 or is_nr7 or bb_squeeze)
        and (vol_dry_ratio <= 0.78 or vol_today_ratio <= 0.85)
    ):
        setup = "PRE-BREAKOUT COIL"
        trigger = round(float(high.iloc[-3:].max()) * 1.002, 2)
        sl = round(float(low.iloc[-5:].min()) * 0.995, 2)

    # Setup B: Quiet Demand / EMA20 Liquidity Sweep before expansion
    elif -2.0 <= dist_ema20 <= 2.5:
        recent_low = float(low.iloc[-6:-1].min())
        lower_wick = min(c, o) - l
        body = abs(c - o)
        swept = (l < recent_low) and (c > recent_low)
        if swept and lower_wick >= max(body * 0.8, 0.01) and vol_today_ratio <= 1.15:
            setup = "PRE-MOVE SWEEP"
            trigger = round(h * 1.002, 2)
            sl = round(l * 0.995, 2)

    if setup is None or trigger is None or sl is None:
        return None

    risk_pct = (trigger - sl) / trigger * 100.0
    if risk_pct <= 0.3 or risk_pct > MAX_RISK_PCT:
        return None

    target_1 = round(trigger + 2.0 * (trigger - sl), 2)
    target_2 = round(trigger + 3.0 * (trigger - sl), 2)

    # Build human-readable contraction tags
    tags = []
    if is_nr7:
        tags.append("NR7")
    if bb_squeeze:
        tags.append("BB-Sqz")
    if atr_ratio < 0.80:
        tags.append("ATR-Tight")
    if vol_dry_ratio <= 0.78:
        tags.append("Vol-Dry")
    if rs_20 > 0:
        tags.append("RS+")

    # Pre-Move Score (tighter, quieter, stronger RS -> higher score)
    score = 0.0
    score += max(0.0, (1.0 - atr_ratio) * 50.0)
    score += max(0.0, (1.0 - vol_dry_ratio) * 35.0)
    score += 20.0 if is_nr7 else 0.0
    score += 20.0 if bb_squeeze else 0.0
    score += max(0.0, (MAX_RISK_PCT - risk_pct) * 6.0)
    score += min(20.0, max(0.0, rs_20 * 1.5))
    score += min(15.0, max(0.0, rs_63 * 0.6))
    if setup == "PRE-BREAKOUT COIL":
        score += max(0.0, (4.5 - dist_to_pivot) * 5.0)

    return {
        "symbol": symbol,
        "setup": setup,
        "tags": " | ".join(tags) if tags else "Tight Base",
        "close": round(c, 2),
        "day_chg": round(day_chg, 2),
        "buy_above": trigger,
        "sl": sl,
        "risk_pct": round(risk_pct, 2),
        "target_1": target_1,
        "target_2": target_2,
        "atr_ratio": round(atr_ratio, 2),
        "vol_dry": round(vol_dry_ratio, 2),
        "rs_20": round(rs_20, 1),
        "turnover_cr": round(turnover_20 / 1e7, 1),
        "score": round(score, 1),
        "ocf_tag": "N/A",
        "mcap_tag": "N/A",
    }


# ============================================================
# FUNDAMENTAL SAFETY FILTER (ONLY ON TOP MATCHES)
# ============================================================
def apply_fundamental_filter(candidates: list[dict]) -> list[dict]:
    shortlist = sorted(candidates, key=lambda x: x["score"], reverse=True)[:MAX_FUNDAMENTAL_CHECKS]
    passed = []

    for item in shortlist:
        sym = item["symbol"]
        try:
            info = yf.Ticker(f"{sym}.NS").info or {}
            mcap = info.get("marketCap")
            ocf = info.get("operatingCashflow")
            dte = info.get("debtToEquity")
            rev_g = info.get("revenueGrowth")

            if mcap is not None and mcap < MIN_MARKET_CAP_INR:
                continue
            if ocf is not None and ocf < 0:
                continue

            if mcap is not None:
                item["mcap_tag"] = f"Rs {mcap / 1e7:,.0f} Cr"
            if ocf is not None:
                item["ocf_tag"] = f"+Rs {ocf / 1e7:,.0f} Cr"

            bonus = 0.0
            if ocf is not None and ocf > 0:
                bonus += 10.0
            if dte is not None and 0 <= dte <= 100:  # Yahoo D/E is in %
                bonus += 8.0
            if rev_g is not None and rev_g > 0:
                bonus += 8.0

            item["score"] = round(item["score"] + bonus, 1)
            passed.append(item)
        except Exception as exc:
            print(f"[Fundamental skip warning] {sym}: {exc}")
            passed.append(item)

        time.sleep(0.15)

    passed.sort(key=lambda x: x["score"], reverse=True)
    return passed


# ============================================================
# TELEGRAM ALERT
# ============================================================
def send_telegram_message(text: str) -> None:
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("[Telegram Error] TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is missing.")
        return

    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    try:
        resp = requests.post(url, json=payload, timeout=20)
        if resp.status_code != 200:
            print(f"[Telegram Error] HTTP {resp.status_code}: {resp.text[:300]}")
        else:
            print("Telegram alert sent successfully.")
    except Exception as exc:
        print(f"[Telegram Error] {exc}")


def format_alert(
    picks: list[dict],
    total_scanned: int,
    raw_matches: int,
    as_of: str,
    elapsed_s: int,
) -> str:
    now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")
    header = (
        f"<b>PRE-MOVE RADAR (ALL-NSE)</b>\n"
        f"Data: {html.escape(as_of)} | Run: {html.escape(now_ist)}\n"
        f"Scanned: {total_scanned} EQ | Matches: {raw_matches} | Time: {elapsed_s}s\n"
        f"<i>Rule: Place GTT / Buy-Above trigger (avoid blind market buy).</i>\n"
    )

    if not picks:
        return (
            header
            + "\nAj kono tight pre-move setup (coil/sweep + silent volume) match hoyni."
        )

    lines = [header]
    for idx, p in enumerate(picks[:TOP_ALERTS], start=1):
        sym = html.escape(p["symbol"])
        setup = html.escape(p["setup"])
        tags = html.escape(p["tags"])
        tv_link = f"https://www.tradingview.com/chart/?symbol=NSE:{p['symbol']}"
        block = (
            f"\n<b>{idx}. {sym}</b> — Score: <b>{p['score']}</b>\n"
            f"Setup: {setup} ({tags})\n"
            f"CMP: Rs {p['close']} ({p['day_chg']:+.2f}%) | RS20: {p['rs_20']:+.1f}%\n"
            f"Buy Above: <b>Rs {p['buy_above']}</b> | SL: Rs {p['sl']} (Risk {p['risk_pct']}%)\n"
            f"Targets: Rs {p['target_1']} (2R) / Rs {p['target_2']} (3R)\n"
            f"ATR Ratio: {p['atr_ratio']} | Vol Dry: {p['vol_dry']}x | MCap: {html.escape(p['mcap_tag'])} | OCF: {html.escape(p['ocf_tag'])}\n"
            f"Chart: {tv_link}"
        )
        lines.append(block)

    lines.append("\n<i>Rule-based watchlist alert only — verify chart & position sizing before entry.</i>")
    return "\n".join(lines)[:4000]


# ============================================================
# MAIN
# ============================================================
def main() -> None:
    start = time.time()
    print("Fetching NSE EQ symbol list...")
    symbols = fetch_nse_symbols()
    print(f"Loaded {len(symbols)} NSE EQ symbols.")

    nifty_ret_20, nifty_ret_63, nifty_as_of = fetch_nifty_returns()
    print(f"Nifty 50 as of {nifty_as_of} -> 20D: {nifty_ret_20}% | 63D: {nifty_ret_63}%")

    matches: list[dict] = []
    batches = [symbols[i : i + BATCH_SIZE] for i in range(0, len(symbols), BATCH_SIZE)]

    for idx, batch in enumerate(batches, start=1):
        tickers = [f"{s}.NS" for s in batch]
        batch_hits = 0
        try:
            data = yf.download(
                tickers=tickers,
                period="2y",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                threads=True,
                progress=False,
            )
            for sym, tkr in zip(batch, tickers):
                df = extract_ticker_df(data, tkr)
                hit = check_pre_move_setup(sym, df, nifty_ret_20, nifty_ret_63)
                if hit is not None:
                    matches.append(hit)
                    batch_hits += 1
        except Exception as exc:
            print(f"[Batch {idx}/{len(batches)} error] {exc}")

        print(f"Batch {idx}/{len(batches)} ({len(batch)} stocks)... Found {batch_hits} pre-move match(es)")
        time.sleep(0.4)

    print(f"\nTechnical scan finished. Raw pre-move matches: {len(matches)}")
    final_picks = apply_fundamental_filter(matches) if matches else []
    elapsed = int(time.time() - start)

    if final_picks:
        top = final_picks[0]
        print(f"#1 PRE-MOVE PICK: {top['symbol']} ({top['setup']}, Score: {top['score']})")
    else:
        print("No stocks passed all pre-move + fundamental filters today.")

    msg = format_alert(
        picks=final_picks,
        total_scanned=len(symbols),
        raw_matches=len(matches),
        as_of=nifty_as_of,
        elapsed_s=elapsed,
    )
    send_telegram_message(msg)
    print(f"Done in {elapsed}s!")


if __name__ == "__main__":
    main()
