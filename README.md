# marketwatch

Stock prices next to the mood of the news about them.

Two workers collect prices and business headlines, a finance-tuned language model
([FinBERT](https://huggingface.co/ProsusAI/finbert)) scores each headline from negative to
positive, and a dashboard shows both on one timeline.

![Apple's price over 24 hours with news sentiment bars underneath](docs/dashboard.jpg)

The screenshot uses simulated data, and so does a fresh install: no keys needed.

## Run it

```bash
docker compose up --build
```

Open http://localhost:3000. The first start creates the database and fills in two days of
simulated history.

For live data, copy `.env.example` to `.env`, add a [Finnhub](https://finnhub.io) key for
prices and a [NewsAPI](https://newsapi.org) key plus `WITH_FINBERT=true` for news, then
rebuild. Switching an existing database from simulated to live keeps the old rows, so start
clean with `docker compose down -v` (this deletes the stored data).

## How it fits together

```
Finnhub  ──> ingest-prices ─┐
                            ├─> TimescaleDB ──> FastAPI ──> Next.js
NewsAPI ──> ingest-news ────┘   15-minute       REST and    dashboard
            (FinBERT)           rollups         live stream
```

| Folder | What it does |
|---|---|
| `ingest-prices/` | Writes one bar per company per minute |
| `ingest-news/` | Matches headlines to tracked companies, scores them, stores each once |
| `infra/schema.sql` | Hypertables plus two continuous aggregates that keep 15-minute rollups current |
| `api/` | `/api/v1/companies`, `/company/{ticker}/history`, `/company/{ticker}/news`, `/stream` (server-sent events); docs at `:8000/docs` |
| `web/` | The dashboard. The chart is plain SVG, no chart library |

## Decisions worth explaining

- **Simulated data says so.** Every row stores its source and the page shows a notice. If a
  live quote fails, that minute stays empty; it is never filled with a made-up price.
- **No news is not neutral news.** Buckets without articles return `null`, not 0.
- **Rollups store sums, not averages.** An average of 15-minute averages is wrong when one
  bucket has one article and the next has ten. Sums and counts combine correctly into hours.
- **Only tracked companies can match a headline.** Treating every capitalised word as a
  ticker turns CEO, US and AI into companies.
- **The model's label order is read from the model.** FinBERT returns positive, negative,
  neutral. An earlier version assumed neutral came second and scored bad news as neutral.

## Tests

```bash
docker compose up -d database
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql://postgres:postgres@localhost:5434/market_test .venv/bin/pytest
```

The database tests run the real schema on TimescaleDB, in a separate `market_test` database.
CI runs the same tests and builds the web app.

## Limits

- Six companies, listed in `infra/schema.sql`.
- Live bars come from polling one quote a minute, so they have no volume and miss moves
  inside the minute.
- It shows price and sentiment together. It does not claim that one predicts the other.
- `infra/k8s/` is an example manifest that has not been deployed.
