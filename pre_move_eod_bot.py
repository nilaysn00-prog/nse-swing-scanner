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
    ema200 = float(close.ewm(span=200).mean().
