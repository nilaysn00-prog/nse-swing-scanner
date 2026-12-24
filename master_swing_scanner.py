import os
import io
import time
from datetime import datetime, timedelta
import pytz
import requests
import numpy as np
import pandas as pd
import yfinance as yf

# ==========================================
# CONFIGURATION (Capital & Risk Settings)
# ==========================================
TOTAL_CAPITAL = 50000          # ₹50,000
RISK_PERCENT = 1.0             # 1% max risk per trade
MAX_RISK_AMOUNT = TOTAL_CAPITAL * (RISK_PERCENT / 100.0)  # ₹500 per trade
RR_RATIO = 2.5                 # 1:2.5 Risk-Reward
MIN_DELIVERY_PCT = 45.0        # Minimum Delivery % (50%+ strong)
EARNINGS_BLOCK_DAYS = 10       # Next 10 dine result thakle skip korbe

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
IST = pytz.timezone("Asia/Kolkata")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept": "*/*"
}

SECTOR_INDICES = {
    "IT": "^CNXIT",
    "BANK": "^NSEBANK",
    "AUTO": "^CNXAUTO",
    "PHARMA": "^CNXPHARMA",
    "METAL": "^CNXMETAL",
    "FMCG": "^CNXFMCG",
    "REALTY": "^CNXREALTY"
}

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

def get_market_and_vix():
    """Nifty 50 20/50 EMA mood & India VIX check kore."""
    mood_text = "Unknown"
    is_bullish = True
    vix_val = None
    nifty_ret_20d = 0.0

    try:
        n_df = yf.download("^NSEI", period="6mo", progress=False)
        if hasattr(n_df.columns, "levels"):
            n_df.columns = n_df.columns.get_level_values(0)
        if len(n_df) >= 50:
            close = n_df["Close"].dropna()
            cmp = float(close.iloc[-1])
            ema20 = float(close.ewm(span=20).mean().iloc[-1])
            ema50 = float(close.ewm(span=50).mean().iloc[-1])
            nifty_ret_20d = ((cmp / float(close.iloc[-21])) - 1) * 100

            if cmp > ema20 and cmp > ema50:
                mood_text = f"🟢 BULLISH (Nifty {cmp:.0f} > 20/50 EMA)"
                is_bullish = True
            elif cmp > ema50:
                mood_text = f"🟡 SIDEWAYS/CAUTIOUS (Nifty {cmp:.0f} > 50 EMA)"
                is_bullish = True
            else:
                mood_text = f"🔴 BEARISH (Nifty {cmp:.0f} < 20 & 50 EMA)"
                is_bullish = False
    except Exception as e:
        print("Nifty fetch error:", e)

    try:
        v_df = yf.download("^INDIAVIX", period="1mo", progress=False)
        if hasattr(v_df.columns, "levels"):
            v_df.columns = v_df.columns.get_level_values(0)
        if not v_df.empty:
            vix_val = float(v_df["Close"].dropna().iloc[-1])
    except Exception as e:
        print("VIX fetch error:", e)

    return mood_text, is_bullish, vix_val, nifty_ret_20d

def get_top_sectors(nifty_ret_20d):
    """Nifty 50-ke outperform kora top 3 sector ber kore."""
    results = []
    for name, ticker in SECTOR_INDICES.items():
        try:
            df = yf.download(ticker, period="2mo", progress=False)
            if hasattr(df.columns, "levels"):
                df.columns = df.columns.get_level_values(0)
            close = df["Close"].dropna()
            if len(close) >= 21:
                ret_20d = ((float(close.iloc[-1]) / float(close.iloc[-21])) - 1) * 100
                rs = ret_20d - nifty_ret_20d
                results.append((name, round(ret_20d, 2), round(rs, 2)))
        except Exception:
            continue
    results.sort(key=lambda x: x[2], reverse=True)
    return results[:3]

def fetch_lm250_symbols():
    url = "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv"
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200 and "Symbol" in r.text:
            df = pd.read_csv(io.StringIO(r.text))
            return [f"{s.strip()}.NS" for s in df["Symbol"].dropna().unique()]
    except Exception:
        pass
    return []

def fetch_delivery_map():
    """NSE official sec_bhavdata_full CSV theke Delivery % ber kore (last 4 days try kore)."""
    now_ist = datetime.now(IST)
    for days_back in range(0, 5):
        dt = now_ist - timedelta(days=days_back)
        date_str = dt.strftime("%d%m%Y")
        url = f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{date_str}.csv"
        try:
            r = requests.get(url, headers=HEADERS, timeout=15)
            if r.status_code == 200 and "DELIV_PER" in r.text:
                df = pd.read_csv(io.StringIO(r.text))
                df.columns = [c.strip() for c in df.columns]
                if "SERIES" in df.columns:
                    df = df[df["SERIES"].str.strip() == "EQ"]
                deliv_map = {}
                for _, row in df.iterrows():
                    sym = str(row["SYMBOL"]).strip().upper()
                    try:
                        deliv_map[sym] = float(str(row["DELIV_PER"]).strip())
                    except Exception:
                        continue
                if deliv_map:
                    print(f"Loaded Delivery % data for {date_str} ({len(deliv_map)} stocks)")
                    return deliv_map
        except Exception:
            continue
    print("Delivery % CSV pawa jayni — technical scan chaliye jabe.")
    return {}

def has_upcoming_earnings(sym_ns):
    """Samner 10 diner moddhe quarterly result thakle True return kore."""
    try:
        t = yf.Ticker(sym_ns)
        cal = t.calendar
        if not cal:
            return False
        now_date = datetime.now(IST).date()
        limit_date = now_date + timedelta(days=EARNINGS_BLOCK_DAYS)

        if isinstance(cal, dict) and "Earnings Date" in cal:
            dates = cal["Earnings Date"]
            if not isinstance(dates, list):
                dates = [dates]
            for d in dates:
                if hasattr(d, "date"):
                    d = d.date()
                if isinstance(d, datetime):
                    d = d.date()
                if now_date <= d <= limit_date:
                    return True
    except Exception:
        pass
    return False

def calculate_atr(df, period=14):
    high_low = df["High"] - df["Low"]
    high_close = (df["High"] - df["Close"].shift()).abs()
    low_close = (df["Low"] - df["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1])

def main():
    now_ist = datetime.now(IST)
    mood_text, is_bullish, vix_val, nifty_ret_20d = get_market_and_vix()
    top_sectors = get_top_sectors(nifty_ret_20d)
    deliv_map = fetch_delivery_map()
    symbols = fetch_lm250_symbols()

    if not symbols:
        print("LM250 list load hoyni.")
        return

    candidates = []
    batch_size = 100
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i + batch_size]
        try:
            data = yf.download(batch, period="6mo", group_by="ticker", progress=False, threads=True)
            for sym in batch:
                try:
                    clean_sym = sym.replace(".NS", "").upper()
                    df = data[sym].dropna() if len(batch) > 1 else data.dropna()
                    if len(df) < 55:
                        continue

                    close = df["Close"]
                    cmp = float(close.iloc[-1])
                    if cmp < 50:
                        continue

                    ema20 = float(close.ewm(span=20).mean().iloc[-1])
                    ema50 = float(close.ewm(span=50).mean().iloc[-1])
                    vol = float(df["Volume"].iloc[-1])
                    avg_vol = float(df["Volume"].iloc[-21:-1].mean())
                    if avg_vol <= 0:
                        continue

                    vol_ratio = vol / avg_vol
                    stock_ret_20d = ((cmp / float(close.iloc[-21])) - 1) * 100
                    rs_vs_nifty = stock_ret_20d - nifty_ret_20d

                    # Trend + Relative Strength + Near 20 EMA / Breakout
                    if not (cmp > ema20 and ema20 > ema50 and rs_vs_nifty > 0):
                        continue

                    # Tight range or strong volume pullback
                    dist_from_20ema = ((cmp - ema20) / ema20) * 100
                    if dist_from_20ema > 6.5:  # Anti-chasing filter
                        continue

                    # Delivery % check (data thakle filter korbe)
                    deliv_pct = deliv_map.get(clean_sym, None)
                    if deliv_pct is not None and deliv_pct < MIN_DELIVERY_PCT:
                        continue

                    atr = calculate_atr(df, 14)
                    if np.isnan(atr) or atr <= 0:
                        continue

                    # SL = max(1.5 * ATR, 2.5% of CMP) capped reasonably
                    sl_dist = max(atr * 1.5, cmp * 0.025)
                    sl_price = round(cmp - sl_dist, 2)
                    target_price = round(cmp + (sl_dist * RR_RATIO), 2)

                    # Auto Position Sizing (₹50,000 capital, 1% = ₹500 max risk)
                    qty = int(MAX_RISK_AMOUNT // sl_dist)
                    if qty < 1:
                        continue
                    capital_used = round(qty * cmp, 2)

                    # Capital cap safety (1 ta stock-e puro ₹50k-er beshi lagbe na)
                    if capital_used > TOTAL_CAPITAL:
                        qty = int(TOTAL_CAPITAL // cmp)
                        if qty < 1:
                            continue
                        capital_used = round(qty * cmp, 2)

                    score = round(rs_vs_nifty + (vol_ratio * 2) + ((deliv_pct or 50) / 20), 2)
                    candidates.append({
                        "symbol": clean_sym,
                        "sym_ns": sym,
                        "cmp": round(cmp, 2),
                        "sl": sl_price,
                        "target": target_price,
                        "qty": qty,
                        "cap_used": capital_used,
                        "risk_amt": round(qty * sl_dist, 0),
                        "deliv_pct": deliv_pct,
                        "vol_ratio": round(vol_ratio, 2),
                        "rs": round(rs_vs_nifty, 2),
                        "score": score
                    })
                except Exception:
                    continue
        except Exception as e:
            print("Batch error:", e)

    candidates.sort(key=lambda x: x["score"], reverse=True)

    # Top candidates-er moddhe upcoming result check kore top 5 select kora
    final_picks = []
    for c in candidates:
        if len(final_picks) >= 5:
            break
        if has_upcoming_earnings(c["sym_ns"]):
            print(f"Skipping {c['symbol']} (upcoming earnings within {EARNINGS_BLOCK_DAYS} days)")
            continue
        final_picks.append(c)
        time.sleep(0.2)

    vix_str = f"{vix_val:.2f}" if vix_val is not None else "N/A"
    vix_flag = "🟢 Safe" if (vix_val and vix_val < 16) else ("🟡 Elevated" if (vix_val and vix_val < 18) else "🔴 High Risk")
    sector_str = " | ".join([f"<b>{s[0]}</b> ({s[2]:+.1f}%)" for s in top_sectors]) if top_sectors else "N/A"

    lines = [
        f"🛡 <b>MASTER SWING SCANNER (LM250)</b>",
        f"📅 {now_ist.strftime('%d %b %Y, %I:%M %p IST')}",
        f"━━━━━━━━━━━━━━━━━━",
        f"<b>Market Mood:</b> {mood_text}",
        f"<b>India VIX:</b> {vix_str} ({vix_flag})",
        f"<b>Top Sectors (vs Nifty):</b> {sector_str}",
        f"<b>Capital:</b> ₹{TOTAL_CAPITAL:,} | <b>Risk (1%):</b> ₹{int(MAX_RISK_AMOUNT)}/trade",
        f"━━━━━━━━━━━━━━━━━━\n"
    ]

    if not final_picks:
        lines.append("<i>Ajke sob filter (Trend + Delivery % + No Earnings + ₹50k Sizing) pass kore emon kono stock pawa jayni.</i>")
    else:
        for idx, p in enumerate(final_picks, 1):
            d_txt = f"{p['deliv_pct']:.1f}%" if p['deliv_pct'] is not None else "N/A"
            lines.append(
                f"<b>{idx}. {p['symbol']}</b> — ₹{p['cmp']} (RS: <b>{p['rs']:+.1f}%</b>)\n"
                f"📦 Deliv: <b>{d_txt}</b> | Vol: <b>{p['vol_ratio']}x</b>\n"
                f"🎯 Entry: <b>₹{p['cmp']}</b> | SL: <b>₹{p['sl']}</b> | Tgt: <b>₹{p['target']}</b> (1:{RR_RATIO})\n"
                f"🧮 <b>Buy Qty: {p['qty']}</b> | Cap: ₹{p['cap_used']:,.0f} | Risk: ~₹{int(p['risk_amt'])}\n"
                f"📊 <a href='https://www.tradingview.com/chart/?symbol=NSE:{p['symbol']}'>Chart</a> | "
                f"<a href='https://www.screener.in/company/{p['symbol']}/consolidated/'>Screener</a>\n"
            )

    send_telegram("\n".join(lines))
    print(f"Sent {len(final_picks)} Master Swing Picks to Telegram.")

if __name__ == "__main__":
    main()
