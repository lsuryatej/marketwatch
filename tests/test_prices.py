import datetime as dt
import random

import requests

NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=dt.timezone.utc)


def test_simulated_bars_are_valid_and_chain(prices):
    bars = prices.backfill([1], NOW, 3, random.Random(1))
    assert len(bars) == 180 and bars[-1].time == NOW - dt.timedelta(minutes=1)
    for prev, bar in zip(bars, bars[1:]):
        assert bar.open == prev.close
        assert 0 < bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high
        assert bar.source == "simulated"


def test_live_bar_keeps_the_quoted_price_exactly(prices):
    bar = prices.quote_bar(NOW, 1, 187.42, 188.0)
    assert (bar.open, bar.high, bar.low, bar.close) == (188.0, 188.0, 187.42, 187.42)
    assert bar.volume is None and bar.source == "finnhub"


def test_failed_quote_is_none_and_does_not_log_the_key(prices, monkeypatch, caplog):
    monkeypatch.setattr(prices, "FINNHUB_API_KEY", "sekrit")

    def boom(url, **kwargs):
        raise requests.ConnectionError(f"cannot reach {url}?{kwargs['params']}")

    monkeypatch.setattr(prices.requests, "get", boom)
    assert prices.fetch_quote("AAPL") is None
    assert "sekrit" not in caplog.text


def test_restart_in_the_same_minute_and_new_company(prices, db):
    prices.tick(db, NOW)
    prices.tick(db, NOW)
    with db.cursor() as cur:
        cur.execute("INSERT INTO company (ticker) VALUES ('NVDA')")
    prices.tick(db, NOW + dt.timedelta(minutes=1))
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM price_bar p JOIN company c ON c.id = company_id WHERE ticker = 'NVDA'")
        assert cur.fetchone()[0] == prices.BACKFILL_HOURS * 60 + 1


def test_live_mode_writes_nothing_when_quotes_fail(prices, db, monkeypatch):
    monkeypatch.setattr(prices, "FINNHUB_API_KEY", "x")
    monkeypatch.setattr(prices, "fetch_quote", lambda _t: None)
    prices.tick(db, NOW)
    with db.cursor() as cur:
        cur.execute("SELECT count(*) FROM price_bar")
        assert cur.fetchone()[0] == 0
