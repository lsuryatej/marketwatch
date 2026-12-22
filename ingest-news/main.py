#!/usr/bin/env python3
"""Fetch business news, score it, and store one sentiment row per company mentioned.

- no NEWS_API_KEY: simulated headlines with scores to match (source = 'simulated')
- NEWS_API_KEY set: NewsAPI headlines scored by FinBERT (source = 'newsapi')

FinBERT needs torch, which is large, so it is only installed when the image is built
with WITH_FINBERT=true.
"""

import datetime as dt
import logging
import os
import random
import re
import time
from typing import Any, Dict, List, NamedTuple, Optional

import psycopg2
import psycopg2.extras
import requests

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("ingest-news")

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/market")
NEWS_API_KEY = os.getenv("NEWS_API_KEY", "")
POLLING_INTERVAL = int(os.getenv("NEWS_POLLING_INTERVAL_SECONDS", "300"))
BACKFILL_HOURS = int(os.getenv("SIMULATED_BACKFILL_HOURS", "48"))
MODEL_NAME = "ProsusAI/finbert"


class Sentiment(NamedTuple):
    pos: float
    neu: float
    neg: float

    @property
    def score(self) -> float:
        return self.pos - self.neg


class Article(NamedTuple):
    time: dt.datetime
    source: str
    url: str
    title: str
    description: str
    tickers: List[str]
    sentiment: Sentiment


def parse_iso8601(value: str) -> dt.datetime:
    """Parse a timestamp into an aware datetime. No offset means UTC."""
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)


def match_tickers(text: str, companies: Dict[str, Optional[str]]) -> List[str]:
    """Tracked tickers this text mentions, by symbol (AAPL, $AAPL) or company name.

    Only tracked companies can match. Treating any capitalised word as a ticker, as an
    earlier version did, turns CEO, US and AI into companies.
    """
    found = []
    for ticker, name in companies.items():
        by_symbol = re.search(rf"(?<![A-Za-z0-9]){re.escape(ticker)}(?![A-Za-z0-9])", text)
        by_name = name and re.search(rf"\b{re.escape(name)}\b", text)
        if by_symbol or by_name:
            found.append(ticker)
    return found


class FinBert:
    def __init__(self):
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        logger.info("loading %s", MODEL_NAME)
        self.tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
        self.model = AutoModelForSequenceClassification.from_pretrained(MODEL_NAME)
        self.model.eval()

    def score(self, text: str) -> Sentiment:
        import torch

        inputs = self.tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
        with torch.no_grad():
            probs = torch.softmax(self.model(**inputs).logits, dim=1).squeeze(0).tolist()
        return label_probs(probs, self.model.config.id2label)


def label_probs(probs: List[float], id2label: Dict[int, str]) -> Sentiment:
    """Read the class order from the model. FinBERT's is positive, negative, neutral."""
    by_label = {id2label[i].lower(): p for i, p in enumerate(probs)}
    return Sentiment(by_label["positive"], by_label["neutral"], by_label["negative"])


# (headline, positive, neutral, negative). The score matches the wording, so the demo
# never shows a red mark beside good news.
TEMPLATES = [
    ("{name} raises full-year guidance after a strong quarter", 0.91, 0.07, 0.02),
    ("Analysts lift price targets for {name}", 0.78, 0.18, 0.04),
    ("{name} wins a multi-year supply contract", 0.66, 0.31, 0.03),
    ("{name} to present at an industry conference next week", 0.06, 0.91, 0.03),
    ("{name} names a new head of operations", 0.09, 0.86, 0.05),
    ("{name} delays a product launch", 0.03, 0.29, 0.68),
    ("Regulators open an inquiry into {name}", 0.02, 0.17, 0.81),
    ("{name} shares slip as costs rise faster than sales", 0.02, 0.08, 0.90),
]


def simulate_article(when: dt.datetime, ticker: str, name: Optional[str], rng=random) -> Article:
    title, pos, neu, neg = rng.choice(TEMPLATES)
    url = f"https://example.com/simulated/{ticker}/{int(when.timestamp())}"
    return Article(when, "simulated", url, title.format(name=name or ticker),
                   "Simulated headline for the demo.", [ticker], Sentiment(pos, neu, neg))


def simulate_history(companies, now: dt.datetime, hours: int, rng=random) -> List[Article]:
    """About one headline per company every three hours."""
    return [
        simulate_article(now - dt.timedelta(seconds=rng.uniform(0, hours * 3600)), t, name, rng)
        for t, name in companies.items()
        for _ in range(hours // 3)
    ]


def parse_newsapi(payload: Dict[str, Any], companies, scorer) -> List[Article]:
    articles = []
    for item in payload.get("articles", []):
        title, desc, url = item.get("title") or "", item.get("description") or "", item.get("url")
        text = f"{title}\n{desc}"
        tickers = match_tickers(text, companies)
        if not tickers or not url:
            continue
        try:
            when = parse_iso8601(item.get("publishedAt") or "")
        except ValueError:
            # The publish time is part of the row's identity. A made-up one would let the
            # same story in again on every poll.
            logger.warning("skipping article with bad publishedAt: %r", item.get("publishedAt"))
            continue
        articles.append(Article(when, "newsapi", url, title, desc, tickers, scorer.score(text)))
    return articles


def fetch_newsapi() -> Dict[str, Any]:
    try:
        resp = requests.get(
            "https://newsapi.org/v2/top-headlines",
            params={"category": "business", "language": "en", "pageSize": 100},
            headers={"X-Api-Key": NEWS_API_KEY},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as e:
        logger.error("news fetch failed: %s", e)
        return {}


def get_companies(conn) -> Dict[str, Optional[str]]:
    with conn.cursor() as cur:
        cur.execute("SELECT ticker, name FROM company ORDER BY ticker")
        return dict(cur.fetchall())


def has_simulated_news(conn) -> bool:
    with conn.cursor() as cur:
        cur.execute("SELECT EXISTS (SELECT 1 FROM news_raw WHERE source = 'simulated')")
        return cur.fetchone()[0]


def save_articles(conn, articles: List[Article]) -> None:
    """Store articles and scores in one transaction; repeats are ignored."""
    with conn.cursor() as cur:
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO news_raw (time, source, url, title, description, tickers)"
            " VALUES %s ON CONFLICT DO NOTHING",
            [(a.time, a.source, a.url, a.title, a.description, a.tickers) for a in articles],
        )
        cur.execute("SELECT ticker, id FROM company")
        ids = dict(cur.fetchall())
        psycopg2.extras.execute_values(
            cur,
            "INSERT INTO news_sentiment (time, company_id, source, s_score, s_pos, s_neu, s_neg, url)"
            " VALUES %s ON CONFLICT DO NOTHING",
            [
                (a.time, ids[t], a.source, a.sentiment.score, *a.sentiment, a.url)
                for a in articles
                for t in a.tickers
            ],
        )
    conn.commit()
    logger.info("processed %d articles", len(articles))


def main():
    live = bool(NEWS_API_KEY)
    logger.info("starting, news is %s", "live from NewsAPI" if live else "SIMULATED")
    scorer = FinBert() if live else None
    conn = psycopg2.connect(DATABASE_URL)
    try:
        while True:
            companies = get_companies(conn)
            now = dt.datetime.now(dt.timezone.utc)
            if live:
                articles = parse_newsapi(fetch_newsapi(), companies, scorer)
            elif not has_simulated_news(conn):
                articles = simulate_history(companies, now, BACKFILL_HOURS)
            else:
                articles = [simulate_article(now, *random.choice(list(companies.items())))]
            if articles:
                save_articles(conn, articles)
            conn.rollback()  # do not sit idle inside a transaction between polls
            time.sleep(POLLING_INTERVAL)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
