import { useState } from 'react';
import Head from 'next/head';
import Link from 'next/link';
import { useRouter } from 'next/router';
import useSWR from 'swr';
import PriceSentimentChart from './PriceSentimentChart';
import { fetcher, money, mood, plural, signed, useCompanies } from '../lib/api';

const RANGES = [
  { label: '6 hours', hours: 6, bucket: '15 minutes' },
  { label: '24 hours', hours: 24, bucket: '15 minutes' },
  { label: '2 days', hours: 48, bucket: '1 hour' },
];

const change = (c) => (c.price != null && c.price_24h_ago ? (c.price / c.price_24h_ago - 1) * 100 : null);

function Watchlist({ companies, selected }) {
  if (!companies) {
    return <div className="watch" aria-busy="true">{[0, 1, 2, 3, 4, 5].map((i) => <div key={i} className="skeleton row" />)}</div>;
  }
  return (
    <nav className="watch" aria-label="Tracked companies">
      {companies.map((c) => {
        const pct = change(c);
        return (
          <Link key={c.ticker} href={`/${c.ticker.toLowerCase()}`} scroll={false}
            className="row" aria-current={c.ticker === selected ? 'page' : undefined}>
            <span className="ticker">{c.ticker}</span>
            <span className="num">{money(c.price)}</span>
            <span className="name">{c.name}</span>
            <span className="num sub">{pct == null ? '' : `${signed(pct)}%`}</span>
          </Link>
        );
      })}
    </nav>
  );
}

function News({ ticker }) {
  const { data, error } = useSWR(`/api/v1/company/${ticker}/news?limit=12`, fetcher, { refreshInterval: 30000 });
  if (error) return <p className="error">Headlines did not load: {error.message}</p>;
  if (!data) return <div className="skeleton news-skeleton" />;
  if (!data.length) return <p className="empty">No headlines have mentioned {ticker} yet. New ones appear here as they are scored.</p>;
  return (
    <ul className="news">
      {data.map((n) => (
        <li key={n.url}>
          <span className={`score ${mood(n.score).toLowerCase()}`}><i aria-hidden="true" />{mood(n.score)} {signed(n.score)}</span>
          {n.source === 'simulated' ? <span>{n.title}</span> : <a href={n.url} target="_blank" rel="noreferrer">{n.title}</a>}
          <time dateTime={n.time}>{new Date(n.time).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' })}</time>
        </li>
      ))}
    </ul>
  );
}

function Company({ ticker, company }) {
  const [range, setRange] = useState(RANGES[1]);
  // The key is stable; the start time is computed on each request so the window moves.
  const { data, error } = useSWR([ticker, range.hours, range.bucket], () => {
    const start = new Date(Date.now() - range.hours * 3600e3).toISOString();
    return fetcher(`/api/v1/company/${ticker}/history?${new URLSearchParams({ start, bucket: range.bucket })}`);
  }, { refreshInterval: 30000 });
  const pct = company && change(company);
  return (
    <>
      <header className="head">
        <div>
          <h1>{company?.name || ticker}</h1>
          <p className="price"><span className="num">{company ? money(company.price) : ' '}</span>
            {pct != null && <span className="sub"><span className="num">{signed(pct)}%</span> in 24 hours</span>}</p>
        </div>
        <div className="ranges" role="group" aria-label="Time range">
          {RANGES.map((r) => <button key={r.label} aria-pressed={r === range} onClick={() => setRange(r)}>{r.label}</button>)}
        </div>
      </header>
      {error ? <p className="error">The chart did not load: {error.message}</p>
        : !data ? <div className="skeleton chart-skeleton" />
        : data.some((d) => d.close != null) ? <PriceSentimentChart rows={data} bucket={range.bucket} />
        : <p className="empty">No prices in this range yet. The price worker writes one bar a minute.</p>}
      <h2>Headlines{company ? `, ${mood(company.avg_sentiment).toLowerCase()} over 24 hours (${plural(company.article_count, 'article')})` : ''}</h2>
      <News ticker={ticker} />
    </>
  );
}

export default function Dashboard() {
  const { query, isReady } = useRouter();
  const { companies, offline } = useCompanies();
  const ticker = (query.ticker || companies?.[0]?.ticker || '').toUpperCase();
  const company = companies?.find((c) => c.ticker === ticker);
  const unknown = companies && ticker && !company;
  return (
    <>
      <Head><title>{ticker ? `${ticker} | marketwatch` : 'marketwatch'}</title><meta name="viewport" content="width=device-width,initial-scale=1" /></Head>
      <div className="bar">
        <Link href="/" className="brand">marketwatch</Link>
        {company?.source === 'simulated' && <span className="notice">Simulated data. Add API keys for live prices and news.</span>}
        {offline && <span className="notice bad" role="status">Can’t reach the API. Retrying.</span>}
      </div>
      <div className="layout">
        <Watchlist companies={companies} selected={ticker} />
        <main>
          {unknown ? <p className="empty">{ticker} isn’t tracked. Pick a company from the list.</p>
            : isReady && ticker ? <Company key={ticker} ticker={ticker} company={company} />
            : offline ? <p className="empty">Start the stack with <code>docker compose up</code>, then this page fills in by itself.</p>
            : <div className="skeleton chart-skeleton" />}
        </main>
      </div>
    </>
  );
}
