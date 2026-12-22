import datetime as dt
import json
import os

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


def test_bad_ranges_are_400(api):
    for start, end in [("nope", None), ("2026-02-01", "2026-01-01"), ("2020-01-01", "2026-01-01")]:
        with pytest.raises(HTTPException) as e:
            api.resolve_range(start, end)
        assert e.value.status_code == 400


@pytest.fixture
def client(api, prices, news, db, monkeypatch):
    now = dt.datetime.now(dt.timezone.utc)
    prices.tick(db, prices.minute(now))
    apple = news.simulate_article(now - dt.timedelta(minutes=40), "AAPL", "Apple")
    apple = apple._replace(sentiment=news.Sentiment(0.9, 0.1, 0.0))
    news.save_articles(db, [apple])
    monkeypatch.setattr(api, "DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    with TestClient(api.app) as c:
        yield c


def test_snapshot(client):
    rows = {r["ticker"]: r for r in client.get("/api/v1/companies").json()}
    assert len(rows) == 6
    assert rows["AAPL"]["price"] > 0 and rows["AAPL"]["price_24h_ago"] > 0
    assert rows["AAPL"]["avg_sentiment"] == pytest.approx(0.9) and rows["AAPL"]["article_count"] == 1
    assert rows["TSLA"]["avg_sentiment"] is None


@pytest.mark.parametrize(("bucket", "at_least"), [("15 minutes", 90), ("1 hour", 23), ("1 day", 1)])
def test_history(client, bucket, at_least):
    rows = client.get("/api/v1/company/aapl/history", params={"bucket": bucket}).json()
    assert len(rows) >= at_least
    scored = [r for r in rows if r["article_count"]]
    assert len(scored) == 1 and scored[0]["avg_sentiment"] == pytest.approx(0.9)
    if bucket != "1 day":
        assert any(r["avg_sentiment"] is None for r in rows)


def test_errors(client):
    assert client.get("/api/v1/company/ZZZZ/history").status_code == 404
    assert client.get("/api/v1/company/AAPL/history?start=x").status_code == 400
    assert client.get("/api/v1/company/AAPL/history?bucket=1%20second").status_code == 422


def test_news_and_cors(client):
    r = client.get("/api/v1/company/AAPL/news", headers={"Origin": "http://localhost:3000"})
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert r.json()[0]["score"] == pytest.approx(0.9)


def test_snapshot_is_json_serialisable(client):
    json.dumps(client.get("/api/v1/companies").json())
