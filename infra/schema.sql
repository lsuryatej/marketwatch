-- TimescaleDB schema for marketwatch.
--
-- Hypertable rule that shapes everything below: TimescaleDB partitions by time, so
-- every primary key and unique constraint on a hypertable has to include `time`.

CREATE EXTENSION IF NOT EXISTS timescaledb;

CREATE TABLE IF NOT EXISTS company (
  id SERIAL PRIMARY KEY,
  ticker TEXT UNIQUE NOT NULL,
  name TEXT,
  exchange TEXT
);

-- The tracked universe. News is only matched against these symbols, so ordinary
-- capitalised words such as CEO or US can never become "companies".
INSERT INTO company (ticker, name, exchange) VALUES
  ('AAPL', 'Apple',     'NASDAQ'),
  ('AMZN', 'Amazon',    'NASDAQ'),
  ('GOOG', 'Alphabet',  'NASDAQ'),
  ('MSFT', 'Microsoft', 'NASDAQ'),
  ('NFLX', 'Netflix',   'NASDAQ'),
  ('TSLA', 'Tesla',     'NASDAQ')
ON CONFLICT (ticker) DO NOTHING;

-- One bar per company per minute. `source` says whether it is simulated.
CREATE TABLE IF NOT EXISTS price_bar (
  time TIMESTAMPTZ NOT NULL,
  company_id INT NOT NULL REFERENCES company(id),
  open DOUBLE PRECISION NOT NULL,
  high DOUBLE PRECISION NOT NULL,
  low DOUBLE PRECISION NOT NULL,
  close DOUBLE PRECISION NOT NULL,
  volume BIGINT,
  source TEXT NOT NULL,
  PRIMARY KEY (time, company_id)
);
SELECT create_hypertable('price_bar', 'time', if_not_exists => TRUE);

-- An article keeps its publish time forever, so (url, time) still deduplicates it
-- when the same story comes back on the next poll.
CREATE TABLE IF NOT EXISTS news_raw (
  time TIMESTAMPTZ NOT NULL,
  source TEXT NOT NULL,
  url TEXT NOT NULL,
  title TEXT,
  description TEXT,
  tickers TEXT[],
  PRIMARY KEY (url, time)
);
SELECT create_hypertable('news_raw', 'time', if_not_exists => TRUE);

-- One row per article per company it mentions. s_score = s_pos - s_neg, in [-1, 1].
CREATE TABLE IF NOT EXISTS news_sentiment (
  time TIMESTAMPTZ NOT NULL,
  company_id INT NOT NULL REFERENCES company(id),
  source TEXT NOT NULL,
  s_score REAL NOT NULL,
  s_pos REAL NOT NULL,
  s_neu REAL NOT NULL,
  s_neg REAL NOT NULL,
  url TEXT NOT NULL,
  PRIMARY KEY (company_id, url, time)
);
SELECT create_hypertable('news_sentiment', 'time', if_not_exists => TRUE);

-- 15-minute rollups, maintained incrementally by TimescaleDB. materialized_only is
-- off, so a query also sees rows newer than the last refresh.
CREATE MATERIALIZED VIEW IF NOT EXISTS ca_sentiment_15m
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT
  time_bucket('15 minutes', time) AS bucket,
  company_id,
  sum(s_score::float8) AS score_sum,   -- a sum re-aggregates correctly; an average does not
  count(*) AS article_count
FROM news_sentiment
GROUP BY bucket, company_id
WITH NO DATA;

CREATE MATERIALIZED VIEW IF NOT EXISTS ca_price_15m
WITH (timescaledb.continuous, timescaledb.materialized_only = false) AS
SELECT
  time_bucket('15 minutes', time) AS bucket,
  company_id,
  first(open, time) AS open,
  max(high) AS high,
  min(low) AS low,
  last(close, time) AS close,
  sum(volume)::bigint AS volume,
  bool_or(source = 'simulated') AS simulated
FROM price_bar
GROUP BY bucket, company_id
WITH NO DATA;

SELECT add_continuous_aggregate_policy('ca_sentiment_15m',
  start_offset => INTERVAL '7 days', end_offset => INTERVAL '15 minutes',
  schedule_interval => INTERVAL '1 minute', if_not_exists => TRUE);
SELECT add_continuous_aggregate_policy('ca_price_15m',
  start_offset => INTERVAL '7 days', end_offset => INTERVAL '15 minutes',
  schedule_interval => INTERVAL '1 minute', if_not_exists => TRUE);
