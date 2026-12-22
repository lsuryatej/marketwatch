#!/usr/bin/env python3
"""marketwatch API: price and news-sentiment history per company, plus a live stream."""

import asyncio
import datetime as dt
import json
import os
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Literal, Optional

import asyncpg
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/market")
WEB_ORIGINS = os.getenv("WEB_ORIGINS", "http://localhost:3000").split(",")
STREAM_INTERVAL = 5  # seconds
MAX_RANGE = dt.timedelta(days=90)

# History reads the 15-minute rollups, so buckets are whole multiples of 15 minutes.
BUCKETS = {
    "15 minutes": dt.timedelta(minutes=15),
    "1 hour": dt.timedelta(hours=1),
    "1 day": dt.timedelta(days=1),
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = await asyncpg.create_pool(dsn=DATABASE_URL)
    yield
    await app.state.pool.close()


app = FastAPI(title="marketwatch API", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=WEB_ORIGINS, allow_methods=["GET"])


def parse_iso8601(value: str, field: str) -> dt.datetime:
    """Parse a timestamp into an aware datetime. No offset means UTC."""
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(400, f"{field} is not an ISO 8601 timestamp")
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def resolve_range(start: Optional[str], end: Optional[str]):
    end_dt = parse_iso8601(end, "end") if end else dt.datetime.now(dt.timezone.utc)
    start_dt = parse_iso8601(start, "start") if start else end_dt - dt.timedelta(days=1)
    if start_dt >= end_dt:
        raise HTTPException(400, "start must be before end")
    if end_dt - start_dt > MAX_RANGE:
        raise HTTPException(400, f"range is limited to {MAX_RANGE.days} days")
    return start_dt, end_dt


def to_json(row: asyncpg.Record) -> Dict[str, Any]:
    return {k: v.isoformat() if isinstance(v, dt.datetime) else v for k, v in row.items()}


async def company_id(conn, ticker: str) -> int:
    cid = await conn.fetchval("SELECT id FROM company WHERE ticker = $1", ticker.upper())
    if cid is None:
        raise HTTPException(404, f"{ticker.upper()} is not tracked")
    return cid


SNAPSHOT_SQL = """
SELECT c.ticker, c.name, p.time, p.close AS price, p.source,
       prev.close AS price_24h_ago, s.avg_sentiment, COALESCE(s.article_count, 0) AS article_count
FROM company c
LEFT JOIN LATERAL (
  SELECT time, close, source FROM price_bar WHERE company_id = c.id ORDER BY time DESC LIMIT 1
) p ON TRUE
LEFT JOIN LATERAL (
  SELECT close FROM price_bar
  WHERE company_id = c.id AND source = p.source AND time <= p.time - INTERVAL '24 hours'
  ORDER BY time DESC LIMIT 1
) prev ON TRUE
LEFT JOIN LATERAL (
  SELECT avg(s_score::float8) AS avg_sentiment, count(*) AS article_count FROM news_sentiment
  WHERE company_id = c.id AND time > now() - INTERVAL '24 hours'
) s ON TRUE
ORDER BY c.ticker
"""

HISTORY_SQL = """
WITH price AS (
  SELECT time_bucket($1::interval, bucket) AS time,
         first(open, bucket) AS open, max(high) AS high, min(low) AS low,
         last(close, bucket) AS close, sum(volume)::bigint AS volume,
         bool_or(simulated) AS simulated
  FROM ca_price_15m WHERE company_id = $2 AND bucket >= $3 AND bucket < $4 GROUP BY 1
), news AS (
  SELECT time_bucket($1::interval, bucket) AS time,
         sum(score_sum) / sum(article_count) AS avg_sentiment,
         sum(article_count)::bigint AS article_count
  FROM ca_sentiment_15m WHERE company_id = $2 AND bucket >= $3 AND bucket < $4 GROUP BY 1
)
SELECT time, open, high, low, close, volume, simulated,
       avg_sentiment, COALESCE(article_count, 0) AS article_count
FROM price FULL JOIN news USING (time) ORDER BY time
"""


@app.get("/healthz")
async def healthz():
    async with app.state.pool.acquire() as conn:
        await conn.fetchval("SELECT 1")
    return {"ok": True}


@app.get("/api/v1/companies")
async def list_companies() -> List[Dict[str, Any]]:
    """Every tracked company with its latest price and the last 24 hours of sentiment."""
    async with app.state.pool.acquire() as conn:
        return [to_json(r) for r in await conn.fetch(SNAPSHOT_SQL)]


@app.get("/api/v1/company/{ticker}/history")
async def company_history(
    ticker: str,
    start: Optional[str] = None,
    end: Optional[str] = None,
    bucket: Literal["15 minutes", "1 hour", "1 day"] = "15 minutes",
) -> List[Dict[str, Any]]:
    """Bars and sentiment per bucket, for the last 24 hours by default.

    avg_sentiment is null when no article landed in a bucket: no news is not neutral news.
    """
    start_dt, end_dt = resolve_range(start, end)
    async with app.state.pool.acquire() as conn:
        cid = await company_id(conn, ticker)
        rows = await conn.fetch(HISTORY_SQL, BUCKETS[bucket], cid, start_dt, end_dt)
    return [to_json(r) for r in rows]


@app.get("/api/v1/company/{ticker}/news")
async def company_news(ticker: str, limit: int = Query(20, ge=1, le=100)) -> List[Dict[str, Any]]:
    """Latest scored headlines for a company."""
    async with app.state.pool.acquire() as conn:
        cid = await company_id(conn, ticker)
        rows = await conn.fetch(
            "SELECT s.time, r.title, s.url, s.source, s.s_score AS score"
            " FROM news_sentiment s JOIN news_raw r ON r.url = s.url AND r.time = s.time"
            " WHERE s.company_id = $1 ORDER BY s.time DESC LIMIT $2",
            cid,
            limit,
        )
    return [to_json(r) for r in rows]


@app.get("/api/v1/stream")
async def stream(request: Request):
    """Server-sent events: the same snapshot as /companies, every few seconds."""

    async def events():
        while not await request.is_disconnected():
            yield f"data: {json.dumps(await list_companies())}\n\n"
            await asyncio.sleep(STREAM_INTERVAL)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )
