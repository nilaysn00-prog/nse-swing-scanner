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

# ============================================================
# CONFIG (LARGE + MID CAP ONLY)
# ============================================================
LARGEMID_250_URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_niftylargemidcap250list.csv",
]
NIFTY_100_URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_nifty100list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv",
]
NIFTY_MIDCAP_150_URLS = [
    "https://nsearchives.nseindia.com/content/indices/ind_niftymidcap150list.csv",
    "https://www.niftyindices.com/IndexConstituent/ind_niftymidcap150list.csv",
]
NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

BATCH_SIZE = 50
MIN_PRICE = 30.0
MIN_AVG_TURNOVER_INR = 100_000_000.0       # Rs 10 Cr 20-day avg traded value
FALLBACK_MIN_MCAP_INR = 250_000_000_000.0  # Approx Rs 25,000 Cr (only if index CSVs fail)
MAX_RISK_PCT = 6.5
MAX_FUNDAMENTAL_CHECKS = 40
MAX_FUNDAMENTAL_CHECKS_FALLBACK = 80
TOP_ALERTS = 15
TELEGRAM_CHUNK_SIZE = 5
ALERTS_OUTPUT_FILE = "latest_alerts.json"

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
IST = timezone(timedelta(hours=5, minutes=30))

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/csv,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Referer": "https://www.nseindia.com/",
}


# ============================================================
# ALERT JSON EXPORT (FOR personal-stock-assistant SYNC)
# ============================================================
def save_latest_alerts(picks: list[dict], out_file: str = ALERTS_OUTPUT_FILE) -> None:
    selected = picks[:TOP_ALERTS]
    clean_symbols = []
    for p in selected:
        sym = str(p.get("symbol", "")).replace(".NS", "").upper().strip()
        if sym and sym not in clean_symbols:
            clean_symbols.append(sym)
    payload = {
        "date": datetime.now(IST).strftime("%Y-%m-%d"),
        "symbols": clean_symbols,
    }
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    print(f"Saved {out_file} with {len(clean_symbols)} symbols: {clean_symbols}")


# ============================================================
# DATA FETCHERS (UNIVERSE: LARGE + MID CAP)
# ============================================================
def _parse_symbol_csv(url: str) -> list[str]:
    resp = requests.get(url, headers=HTTP_HEADERS, timeout=25)
    resp.raise_for_status()

    df = pd.read_csv(io.StringIO(resp.text))
    df.columns = [str(c).strip().upper() for c in df.columns]

    if "SYMBOL" not in df.columns:
        raise ValueError(f"Unexpected CSV columns from {url}: {list(df.columns)}")

    if "SERIES" in df.columns:
        df = df[df["SERIES"].astype(str).str.strip().str.upper() == "EQ"]

    symbols = []
    for raw in df["SYMBOL"].dropna().tolist():
        sym = str(raw).strip().upper()
        if sym and not sym.startswith("DUMMY"):
            symbols.append(sym)
    return sorted(set(symbols))


def _try_urls(urls: list[str], label: str) -> list[str]:
    for url in urls:
        try:
            syms = _parse_symbol_csv(url)
            if syms:
                print(f"Fetched {len(syms)} symbols for {label} from {url}")
                return syms
        except Exception as exc:
            print(f"[{label} fetch warning] {url}: {exc}")
    return []


def fetch_large_midcap_symbols() -> tuple[list[str], str]:
    # 1) Primary: Official Nifty LargeMidcap 250 constituent list (Large + Mid)
    lm250 = _try_urls(LARGEMID_250_URLS, "Nifty LargeMidcap 250")
    if len(lm250) >= 200:
        return lm250, "NIFTY_LARGEMIDCAP_250"

    # 2) Secondary: Union of Nifty 100 (Large) + Nifty Midcap 150 (Mid)
    n100 = _try_urls(NIFTY_100_URLS, "Nifty 100")
    m150 = _try_urls(NIFTY_MIDCAP_150_URLS, "Nifty Midcap 150")
    combined = sorted(set(n100) | set(m150))
    if len(combined) >= 200:
        return combined, "NIFTY_LARGEMIDCAP_250"

    # 3) Last-resort fallback: EQUITY_L.csv + strict ~Rs 25,000 Cr marketCap check
    print("[Universe warning] Index CSVs unavailable; falling back to EQUITY_L.csv + marketCap filter.")
    eq_all = _try_urls([NSE_EQUITY_URL], "EQUITY_L Fallback")
    if not eq_all:
        raise RuntimeError("Could not fetch NSE symbol list from any source.")
    return eq_all, "EQUITY_L_FALLBACK"


def extract_ticker_df(batch_data: pd.DataFrame, ticker: str, batch_len: int) -> pd.DataFrame | None:
    if batch_data is None or batch_data.empty:
        return None

    try:
        if isinstance(batch_data.columns, pd.MultiIndex):
            lvl0 = batch_data.columns.get_level_values(0)
            if ticker not in lvl0:
                return None
            df = batch_data[ticker].copy()
        else:
            if batch_len != 1:
                return None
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
        )
        if data is None or data.empty:
            return None, None, "N/A"

        if isinstance(data.columns, pd.MultiIndex):
            if "Close" in data.columns.get_level_values(0):
                close_part = data["Close"]
            else:
                close_part = data.xs("Close", axis=1, level=1)
            close = close_part.iloc[:, 0] if isinstance(close_part, pd.DataFrame) else close_part
        else:
            if "Close" not in data.columns:
                return None, None, "N/A"
            close = data["Close"]

        close = close.dropna().astype(float)
        if len(close) < 65:
            return None, None, str(close.index[-1].date()) if len(close) else "N/A"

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

    if any(np.isnan(v) for v in (c, o, h, l, prev_c)) or c < MIN_PRICE or prev_c <= 0 or o <= 0:
        return None

    # Liquidity filter (higher floor suited for Large & Mid caps)
    turnover_20 = float((close * vol).rolling(20).mean().iloc[-1])
    if np.isnan(turnover_20) or turnover_20 < MIN_AVG_TURNOVER_INR:
        return None

    # Circuit-lock guard (skip flat High == Low bars in last 3 sessions)
    if ((high.iloc[-3:] - low.iloc[-3:]).abs() < 1e-6).any():
        return None

    # Stage 2 trend alignment
    ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
    ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
    ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1])

    if not (c > ema50 and ema50 > ema200):
        return None

    # Anti-chasing filter: must still be quiet before expansion
    day_chg = (c / prev_c - 1.0) * 100.0
    body_pct = abs(c - o) / o * 100.0
    dist_ema20 = (c / ema20 - 1.0) * 100.0

    if not (-2.0 <= day_chg <= 2.8):
        return None

    # Relative Strength vs Nifty 50 (avoid sharp laggards)
    ret_20 = (c / float(close.iloc[-21]) - 1.0) * 100.0
    ret_63 = (c / float(close.iloc[-64]) - 1.0) * 100.0
    rs_20 = (ret_20 - nifty_ret_20) if nifty_ret_20 is not None else 0.0
    rs_63 = (ret_63 - nifty_ret_63) if nifty_ret_63 is not None else 0.0

    if nifty_ret_63 is not None and rs_63 < -8.0:
        return None

    # Volatility contraction metrics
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

    # Setup A: Pre-Breakout Coil (tight base right under 20-day resistance)
    if (
        c >= ema20 * 0.985
        and -1.5 <= dist_ema20 <= 6.0
        and 0.0 <= dist_to_pivot <= 6.5
        and dist_52w <= 25.0
        and body_pct <= 2.8
        and (atr_ratio < 0.88 or is_nr7 or bb_squeeze)
        and (vol_dry_ratio <= 0.90 or vol_today_ratio <= 0.95)
    ):
        setup = "PRE-BREAKOUT COIL"
        trigger = round(float(high.iloc[-3:].max()) * 1.002, 2)
        sl = round(float(low.iloc[-5:].min()) * 0.995, 2)

    # Setup B: Quiet Demand / EMA20 Liquidity Sweep before expansion
    elif -2.5 <= dist_ema20 <= 3.0:
        recent_low = float(low.iloc[-6:-1].min())
        lower_wick = min(c, o) - l
        body = abs(c - o)
        swept = (l < recent_low) and (c > recent_low)
        if swept and lower_wick >= max(body * 0.7, 0.01) and vol_today_ratio <= 1.25:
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

    tags = []
    if is_nr7:
        tags.append("NR7")
    if bb_squeeze:
        tags.append("BB-Sqz")
    if atr_ratio < 0.85:
        tags.append("ATR-Tight")
    if vol_dry_ratio <= 0.85:
        tags.append("Vol-Dry")
    if rs_20 > 0:
        tags.append("RS+")

    score = 0.0
    score += max(0.0, (1.0 - atr_ratio) * 50.0)
    score += max(0.0, (1.0 - vol_dry_ratio) * 35.0)
    score += 20.0 if is_nr7 else 0.0
    score += 20.0 if bb_squeeze else 0.0
    score += max(0.0, (MAX_RISK_PCT - risk_pct) * 5.0)
    score += min(20.0, max(0.0, rs_20 * 1.5))
    score += min(15.0, max(0.0, rs_63 * 0.6))
    if setup == "PRE-BREAKOUT COIL":
        score += max(0.0, (6.5 - dist_to_pivot) * 4.0)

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
# FUNDAMENTAL SAFETY FILTER
# ============================================================
def apply_fundamental_filter(candidates: list[dict], universe_mode: str) -> list[dict]:
    limit = (
        MAX_FUNDAMENTAL_CHECKS_FALLBACK
        if universe_mode == "EQUITY_L_FALLBACK"
        else MAX_FUNDAMENTAL_CHECKS
    )
    shortlist = sorted(candidates, key=lambda x: x["score"], reverse=True)[:limit]
    passed = []

    for item in shortlist:
        sym = item["symbol"]
        try:
            info = yf.Ticker(f"{sym}.NS").info or {}
            mcap = info.get("marketCap")
            ocf = info.get("operatingCashflow")
            dte = info.get("debtToEquity")
            rev_g = info.get("revenueGrowth")
            sector = str(info.get("sector") or "")

            # Strict small-cap block when running on EQUITY_L fallback
            if universe_mode == "EQUITY_L_FALLBACK":
                if mcap is None or mcap < FALLBACK_MIN_MCAP_INR:
                    print(f"[Filtered MCap] {sym}: mcap={mcap}")
                    continue

            # Skip negative OCF for non-financial firms (banks/NBFCs handle OCF differently)
            if ocf is not None and ocf < 0 and sector != "Financial Services":
                print(f"[Filtered OCF] {sym}: ocf={ocf}")
                continue

            if mcap is not None:
                item["mcap_tag"] = f"Rs {mcap / 1e7:,.0f} Cr"
            if ocf is not None:
                sign = "+Rs" if ocf >= 0 else "-Rs"
                item["ocf_tag"] = f"{sign} {abs(ocf) / 1e7:,.0f} Cr"
            elif sector == "Financial Services":
                item["ocf_tag"] = "Fin/NBFC"

            bonus = 0.0
            if ocf is not None and ocf > 0:
                bonus += 10.0
            if sector != "Financial Services" and dte is not None and 0 <= dte <= 100:
                bonus += 8.0
            if rev_g is not None and rev_g > 0:
                bonus += 8.0

            item["score"] = round(item["score"] + bonus, 1)
            passed.append(item)
        except Exception as exc:
            print(f"[Fundamental warning] {sym}: {exc}")
            if universe_mode != "EQUITY_L_FALLBACK":
                passed.append(item)

        time.sleep(0.15)

    passed.sort(key=lambda x: x["score"], reverse=True)
    return passed


# ============================================================
# TELEGRAM ALERT (MULTI-PART SAFE)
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


def send_all_alerts(
    picks: list[dict],
    total_scanned: int,
    raw_matches: int,
    universe_mode: str,
    as_of: str,
    elapsed_s: int,
) -> None:
    now_ist = datetime.now(IST).strftime("%d %b %Y, %I:%M %p IST")
    showing = min(len(picks), TOP_ALERTS)
    uni_label = (
        "Large + Mid Cap (Nifty LM250)"
        if universe_mode == "NIFTY_LARGEMIDCAP_250"
        else "Large + Mid Cap (Fallback >= ~Rs 25,000 Cr)"
    )
    header = (
        f"<b>PRE-MOVE RADAR ({html.escape(uni_label)})</b>\n"
        f"Data: {html.escape(as_of)} | Run: {html.escape(now_ist)}\n"
        f"Scanned: {total_scanned} | Raw Matches: {raw_matches} | Showing: {showing} | Time: {elapsed_s}s\n"
        f"<i>Rule: Place GTT / Buy-Above trigger (avoid blind market buy).</i>\n"
    )

    if not picks:
        send_telegram_message(
            header + "\nAj kono Large/Mid cap tight pre-move setup (coil/sweep) match hoyni."
        )
        return

    selected = picks[:TOP_ALERTS]
    total_parts = (len(selected) + TELEGRAM_CHUNK_SIZE - 1) // TELEGRAM_CHUNK_SIZE

    for part_idx in range(total_parts):
        start_i = part_idx * TELEGRAM_CHUNK_SIZE
        chunk = selected[start_i : start_i + TELEGRAM_CHUNK_SIZE]
        lines = (
            [header]
            if part_idx == 0
            else [f"<b>PRE-MOVE RADAR — Large/Mid Cap (Part {part_idx + 1}/{total_parts})</b>\n"]
        )

        for offset, p in enumerate(chunk):
            rank = start_i + offset + 1
            sym = html.escape(p["symbol"])
            setup = html.escape(p["setup"])
            tags = html.escape(p["tags"])
            tv_sym = quote(f"NSE:{p['symbol']}", safe=":")
            tv_link = f"https://www.tradingview.com/chart/?symbol={tv_sym}"
            lines.append(
                f"\n<b>{rank}. {sym}</b> — Score: <b>{p['score']}</b>\n"
                f"Setup: {setup} ({tags})\n"
                f"CMP: Rs {p['close']} ({p['day_chg']:+.2f}%) | RS20: {p['rs_20']:+.1f}%\n"
                f"Buy Above: <b>Rs {p['buy_above']}</b> | SL: Rs {p['sl']} (Risk {p['risk_pct']}%)\n"
                f"Targets: Rs {p['target_1']} (2R) / Rs {p['target_2']} (3R)\n"
                f"ATR Ratio: {p['atr_ratio']} | Vol Dry: {p['vol_dry']}x | MCap: {html.escape(p['mcap_tag'])} | OCF: {html.escape(p['ocf_tag'])}\n"
                f"Chart: {tv_link}"
            )

        if part_idx == total_parts - 1:
            lines.append(
                "\n<i>Rule-based watchlist alert only — verify chart & position sizing before entry.</i>"
            )

        send_telegram_message("\n".join(lines))
        if part_idx < total_parts - 1:
            time.sleep(1.2)


# ============================================================
# MAIN
# ============================================================
def main() -> None:
    start = time.time()
    print("Fetching Large + Mid Cap NSE symbol list...")
    symbols, universe_mode = fetch_large_midcap_symbols()
    print(f"Loaded {len(symbols)} Large+Mid cap symbols (mode: {universe_mode}).")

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
                df = extract_ticker_df(data, tkr, len(batch))
                hit = check_pre_move_setup(sym, df, nifty_ret_20, nifty_ret_63)
                if hit is not None:
                    matches.append(hit)
                    batch_hits += 1
        except Exception as exc:
            print(f"[Batch {idx}/{len(batches)} error] {exc}")

        print(f"Batch {idx}/{len(batches)} ({len(batch)} stocks)... Found {batch_hits} pre-move match(es)")
        time.sleep(0.4)

    print(f"\nTechnical scan finished. Raw pre-move matches: {len(matches)}")
    final_picks = apply_fundamental_filter(matches, universe_mode) if matches else []
    elapsed = int(time.time() - start)

    if final_picks:
        top = final_picks[0]
        print(f"#1 PRE-MOVE PICK: {top['symbol']} ({top['setup']}, Score: {top['score']})")
    else:
        print("No Large/Mid cap stocks passed all pre-move + fundamental filters today.")

    save_latest_alerts(final_picks)
    send_all_alerts(
        picks=final_picks,
        total_scanned=len(symbols),
        raw_matches=len(matches),
        universe_mode=universe_mode,
        as_of=nifty_as_of,
        elapsed_s=elapsed,
    )
    print(f"Done in {elapsed}s!")


if __name__ == "__main__":
    main()
