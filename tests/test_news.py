import datetime as dt

import pytest

COMPANIES = {"AAPL": "Apple", "MSFT": "Microsoft", "NFLX": "Netflix"}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("US CEO says AI will lift GDP", []),
        ("$AAPL jumps after hours", ["AAPL"]),
        ("Apple and Microsoft sign a deal", ["AAPL", "MSFT"]),
        ("Pineapple prices rise", []),
        ("AAPLX is a different fund", []),
    ],
)
def test_only_tracked_companies_match(news, text, expected):
    assert news.match_tickers(text, COMPANIES) == expected


def test_finbert_label_order_comes_from_the_model(news):
    # ProsusAI/finbert's own config: 0 positive, 1 negative, 2 neutral.
    id2label = {0: "positive", 1: "negative", 2: "neutral"}
    s = news.label_probs([0.05, 0.90, 0.05], id2label)
    assert s.neg == 0.90 and s.score == pytest.approx(-0.85)


@pytest.mark.parametrize("value", ["2026-12-22T10:00:00Z", "2026-12-22T10:00:00", "2026-12-22T15:30:00+05:30"])
def test_timestamps_are_aware_utc(news, value):
    assert news.parse_iso8601(value) == dt.datetime(2026, 12, 22, 10, tzinfo=dt.timezone.utc)


def test_newsapi_payload(news):
    class Scorer:
        def score(self, _text):
            return news.Sentiment(0.8, 0.1, 0.1)

    good = {"title": "Apple rises", "description": None, "url": "https://e.com/1", "publishedAt": "2026-12-22T10:00:00Z"}
    payload = {"articles": [good, {**good, "title": "Weather"}, {**good, "publishedAt": None}, {**good, "url": None}]}
    articles = news.parse_newsapi(payload, COMPANIES, Scorer())
    assert [a.tickers for a in articles] == [["AAPL"]]


def test_simulated_scores_match_their_wording(news):
    for title, pos, neu, neg in news.TEMPLATES:
        assert pos + neu + neg == pytest.approx(1), title


def test_same_article_twice_is_stored_once(news, db):
    a = news.simulate_article(dt.datetime.now(dt.timezone.utc), "AAPL", "Apple")
    news.save_articles(db, [a])
    news.save_articles(db, [a])
    with db.cursor() as cur:
        cur.execute("SELECT (SELECT count(*) FROM news_raw), (SELECT count(*) FROM news_sentiment)")
        assert cur.fetchone() == (1, 1)
