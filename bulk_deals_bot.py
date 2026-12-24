import os
import io
import time
from datetime import datetime
import pytz
import requests
import pandas as pd

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
IST = pytz.timezone("Asia/Kolkata")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/report-detail/display-bulk-and-block-deals"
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

def get_nse_session():
    """NSE cookie pawar jonno session toiri kore."""
    s = requests.Session()
    s.headers.update(HEADERS)
    try:
        s.get("https://www.nseindia.com", timeout=15)
        time.sleep(1)
    except Exception:
        pass
    return s

def fetch_lm250_symbols(session):
    """Nifty LargeMidcap 250 stock list load kore."""
    url = "https://nsearchives.nseindia.com/content/indices/ind_niftylargemidcap250list.csv"
    try:
        r = session.get(url, timeout=15)
        if r.status_code == 200 and "Symbol" in r.text:
            df = pd.read_csv(io.StringIO(r.text))
            return set(df["Symbol"].dropna().str.strip().str.upper())
    except Exception:
        pass
    return None

def format_value_cr(qty, price):
    try:
        val_cr = (float(qty) * float(price)) / 1e7
        return f"₹{val_cr:.2f} Cr"
    except Exception:
        return "N/A"

def fetch_large_deals(session):
    """NSE snapshot API theke Bulk & Block deals ane."""
    url = "https://www.nseindia.com/api/snapshot-capital-market-largedeal"
    for attempt in range(2):
        try:
            r = session.get(url, timeout=15)
            if r.status_code == 200:
                return r.json()
            time.sleep(2)
        except Exception as e:
            print(f"NSE API attempt {attempt+1} error:", e)
            time.sleep(2)
    return None

def main():
    now_ist = datetime.now(IST)
    session = get_nse_session()
    lm250 = fetch_lm250_symbols(session)

    data = fetch_large_deals(session)
    if not data:
        print("NSE Bulk/Block Deals data pawa jayni (IP block ba holiday hote pare).")
        return

    bulk_list = data.get("BULK_DEALS_DATA", []) or []
    block_list = data.get("BLOCK_DEALS_DATA", []) or []

    all_deals = []
    for d in bulk_list:
        d["_deal_type"] = "BULK"
        all_deals.append(d)
    for d in block_list:
        d["_deal_type"] = "BLOCK"
        all_deals.append(d)

    # Sudhu Mid & Large Cap (LM250) filter
    filtered = []
    for d in all_deals:
        sym = str(d.get("symbol", "")).strip().upper()
        if not sym:
            continue
        if lm250 and sym not in lm250:
            continue
        filtered.append(d)

    if not filtered:
        msg = (
            f"🏛 <b>FII/DII BULK &amp; BLOCK DEALS (LM250)</b>\n"
            f"📅 {now_ist.strftime('%d %b %Y, %I:%M %p IST')}\n\n"
            f"<i>Ajke kono Mid/Large Cap stock-e Bulk/Block deal report hoyni.</i>"
        )
        send_telegram_chunks([msg])
        return

    header = (
        f"🏛 <b>FII/DII BULK &amp; BLOCK DEALS (Mid &amp; Large Cap)</b>\n"
        f"📅 {now_ist.strftime('%d %b %Y, %I:%M %p IST')} | Deals: <b>{len(filtered)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
    )

    chunks = []
    current_msg = header

    for d in filtered[:25]:
        sym = str(d.get("symbol", "")).strip().upper()
        client = str(d.get("clientName", "Unknown")).strip()
        buy_sell = str(d.get("buySell", "")).strip().upper()
        qty = d.get("qty", 0)
        watp = d.get("watp", 0)
        deal_type = d.get("_deal_type", "BULK")
        emoji = "🟢" if buy_sell == "BUY" else "🔴"
        val_str = format_value_cr(qty, watp)

        block = (
            f"{emoji} <b>{sym}</b> ({deal_type} — <b>{buy_sell}</b>)\n"
            f"👤 Client: <b>{client}</b>\n"
            f"📦 Qty: {int(qty):,} @ ₹{float(watp):.2f} (~<b>{val_str}</b>)\n"
            f"📊 <a href='https://www.tradingview.com/chart/?symbol=NSE:{sym}'>Chart</a>\n\n"
        )

        if len(current_msg) + len(block) > 3800:
            chunks.append(current_msg)
            current_msg = block
        else:
            current_msg += block

    if current_msg.strip():
        chunks.append(current_msg)

    send_telegram_chunks(chunks)
    print(f"Sent {len(filtered)} LM250 bulk/block deals to Telegram.")

if __name__ == "__main__":
    main()
