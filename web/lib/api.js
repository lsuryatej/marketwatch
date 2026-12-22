import { useEffect, useState } from 'react';

export const API = process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8000';

export async function fetcher(path) {
  const res = await fetch(API + path);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(typeof body.detail === 'string' ? body.detail : `The API answered ${res.status}`);
  }
  return res.json();
}

// The watchlist, pushed by the server. EventSource reconnects by itself.
export function useCompanies() {
  const [companies, setCompanies] = useState(null);
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    const source = new EventSource(`${API}/api/v1/stream`);
    source.onmessage = (e) => {
      setCompanies(JSON.parse(e.data));
      setOffline(false);
    };
    source.onerror = () => setOffline(true);
    return () => source.close();
  }, []);
  return { companies, offline };
}

export const money = (n) =>
  n == null ? 'no price' : n.toLocaleString('en-US', { style: 'currency', currency: 'USD' });
export const signed = (n, digits = 2) => (n > 0 ? '+' : n < 0 ? '\u2212' : '') + Math.abs(n).toFixed(digits);
export const mood = (s) => (s == null ? 'No news' : s > 0.15 ? 'Positive' : s < -0.15 ? 'Negative' : 'Neutral');
export const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
