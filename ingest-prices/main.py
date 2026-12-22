#!/usr/bin/env python3
"""Write one-minute price bars.

Two modes, and every bar records which one produced it:

- no FINNHUB_API_KEY: a simulated random walk (source = 'simulated')
- FINNHUB_API_KEY set: live quotes from Finnhub (source = 'finnhub')

A live fetch that fails writes nothing for that minute. A gap in the chart is honest;
a made-up price in a live chart is not.
"""

import datetime as dt
import logging
import os
import random
import time
from typing import Dict, List, NamedTuple, Optional

import psycopg2
import psycopg2.extras
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ingest-prices")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/market")
FINNHUB_API_KEY = os.getenv("FINNHUB_API_KEY", "")
POLLING_INTERVAL = int(os.getenv("PRICE_POLLING_INTERVAL_SECONDS", "60"))
BACKFILL_HOURS = int(os.getenv("SIMULATED_BACKFILL_HOURS", "48"))
VOLATILITY = 0.0006  # one-minute standard deviation, as a fraction of price


class Bar(NamedTuple):
    time: dt.datetime
    company_id: int
    open: float
    high: float
    low: float
    close: float
    volume: Optional[int]
    source: str


def minute(now: dt.datetime) -> dt.datetime:
    return now.replace(second=0, microsecond=0)


def simulate_bar(when: dt.datetime, company_id: int, prev_close: float, rng=random) -> Bar:
    close = max(0.01, prev_close * (1 + rng.gauss(0, VOLATILITY)))
    wick = prev_close * VOLATILITY / 2
    high = max(prev_close, close) + abs(rng.gauss(0, wick))
    low = max(0.01, min(prev_close, close) - abs(rng.gauss(0, wick)))
    return Bar(when, company_id, prev_close, high, low, close, rng.randint(1000, 10000), "simulated")


def quote_bar(when: dt.datetime, company_id: int, price: float, prev_close: Optional[float]) -> Bar:
    """A bar from a single quote. Only the last price is known, so volume stays empty."""
    start = prev_close if prev_close is not None else price
    return Bar(when, company_id, start, max(start, price), min(start, price), price, None, "finnhub")


def fetch_quote(ticker: str) -> Optional[float]:
    try:
        resp = requests.get(
            "https://finnhub.io/api/v1/quote",
            params={"symbol": ticker},
            headers={"X-Finnhub-Token": FINNHUB_API_KEY},  # a header, so errors never log the key
            timeout=10,
        )
        resp.raise_for_status()
        price = float(resp.json().get("c") or 0)
    except (requests.RequestException, ValueError) as e:
        logger.warning("quote for %s failed: %s", ticker, e)
        return None
    return price if price > 0 else None


def get_companies(conn) -> Dict[int, str]:
    with conn.cursor() as cur:
        cur.execute("SELECT id, ticker FROM company ORDER BY id")
        return dict(cur.fetchall())


def last_closes(conn, source: str) -> Dict[int, float]:
    """Latest close per company from this source; live and simulated never chain together."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DISTINCT ON (company_id) company_id, close FROM price_bar"
            " WHERE source = %s ORDER BY company_id, time DESC",
            (source,),
        )
        return dict(cur.fetchall())


def save_bars(conn, bars: List[Bar]) -> None:
    """Upsert, so restarting inside the same minute is safe."""
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO price_bar (time, company_id, open, high, low, close, volume, source)"
            " VALUES %s ON CONFLICT (time, company_id) DO UPDATE SET"
            " open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,"
            " close = EXCLUDED.close, volume = EXCLUDED.volume, source = EXCLUDED.source",
            bars,
            page_size=1000,
        )
    conn.commit()
    logger.info("saved %d bars", len(bars))


def backfill(company_ids: List[int], now: dt.datetime, hours: int, rng=random) -> List[Bar]:
    """Simulated history, so the chart has something to show on first start."""
    bars = []
    for cid in company_ids:
        close = rng.uniform(100.0, 500.0)
        for i in range(hours * 60, 0, -1):
            bar = simulate_bar(now - dt.timedelta(minutes=i), cid, close, rng)
            close = bar.close
            bars.append(bar)
    return bars


def tick(conn, now: dt.datetime) -> None:
    companies = get_companies(conn)
    live = bool(FINNHUB_API_KEY)
    closes = last_closes(conn, "finnhub" if live else "simulated")
    bars = []
    if not live:
        missing = [cid for cid in companies if cid not in closes]
        if missing:
            history = backfill(missing, now, BACKFILL_HOURS)
            save_bars(conn, history)
            closes.update({b.company_id: b.close for b in history})
    for cid, ticker in companies.items():
        if live:
            price = fetch_quote(ticker)
            if price is not None:
                bars.append(quote_bar(now, cid, price, closes.get(cid)))
        else:
            bars.append(simulate_bar(now, cid, closes.get(cid, 100.0)))
    if bars:
        save_bars(conn, bars)


def main():
    logger.info("starting, prices are %s", "live from Finnhub" if FINNHUB_API_KEY else "SIMULATED")
    conn = psycopg2.connect(DATABASE_URL)
    try:
        while True:
            tick(conn, minute(dt.datetime.now(dt.timezone.utc)))
            time.sleep(POLLING_INTERVAL)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
