import { useEffect, useRef, useState } from 'react';
import { money, mood, plural, signed } from '../lib/api';

const PRICE_H = 260;
const GAP = 44;
const SENT_H = 96;
const PAD = { top: 12, right: 64, bottom: 26, left: 4 };
const H = PAD.top + PRICE_H + GAP + SENT_H + PAD.bottom;
const STEP = { '15 minutes': 15 * 60e3, '1 hour': 3600e3, '1 day': 86400e3 };

function niceTicks(lo, hi, count = 4) {
  const raw = (hi - lo) / count || 1;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const ticks = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) ticks.push(t);
  return { ticks, digits: Math.max(0, -Math.floor(Math.log10(step))) };
}

// A bar with a rounded data end and a square end on the zero line.
function barPath(x, w, y0, y1) {
  const r = Math.min(4, w / 2, Math.abs(y1 - y0));
  const d = y1 < y0 ? 1 : -1;
  return `M${x},${y0}V${y1 + d * r}Q${x},${y1} ${x + r},${y1}H${x + w - r}Q${x + w},${y1} ${x + w},${y1 + d * r}V${y0}Z`;
}

export default function PriceSentimentChart({ rows, bucket }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [active, setActive] = useState(null);
  useEffect(() => {
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    ro.observe(box.current);
    return () => ro.disconnect();
  }, []);

  const step = STEP[bucket];
  const pts = rows.map((r) => ({ ...r, t: Date.parse(r.time) }));
  const priced = pts.filter((p) => p.close != null);
  const t0 = pts[0].t;
  const t1 = pts[pts.length - 1].t + step;
  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const x = (t) => PAD.left + ((t - t0) / (t1 - t0)) * plotW;
  const mid = (p) => x(p.t + step / 2);

  const lows = Math.min(...priced.map((p) => p.low));
  const highs = Math.max(...priced.map((p) => p.high));
  const pad = (highs - lows) * 0.06 || 1;
  const lo = lows - pad;
  const hi = highs + pad;
  const y = (v) => PAD.top + (1 - (v - lo) / (hi - lo)) * PRICE_H;
  const { ticks, digits } = niceTicks(lo, hi);

  const zero = PAD.top + PRICE_H + GAP + SENT_H / 2;
  const sy = (s) => zero - (s * SENT_H) / 2;
  const barW = Math.max(2, Math.min(24, (step / (t1 - t0)) * plotW - 2));

  // Break the line where buckets are missing instead of drawing across the gap.
  const line = priced.map((p, i) => `${i && p.t - priced[i - 1].t <= step ? 'L' : 'M'}${mid(p)},${y(p.close)}`).join('');
  const last = priced[priced.length - 1];
  const tickCount = Math.max(2, Math.floor(plotW / 130));
  const times = Array.from({ length: tickCount }, (_, i) => t0 + ((t1 - t0) * (i + 0.5)) / tickCount);
  const fmt = (t) => new Date(t).toLocaleString([], { weekday: 'short', hour: 'numeric', minute: '2-digit' });
  const sel = active == null ? null : pts[Math.min(active, pts.length - 1)];

  const locate = (e) => {
    const px = e.clientX - box.current.getBoundingClientRect().left;
    let best = 0;
    pts.forEach((p, i) => { if (Math.abs(mid(p) - px) < Math.abs(mid(pts[best]) - px)) best = i; });
    setActive(best);
  };
  const onKey = (e) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (!move) return;
    e.preventDefault();
    setActive((a) => Math.max(0, Math.min(pts.length - 1, (a ?? pts.length - 1) + move)));
  };

  return (
    <figure className="chart">
      <div ref={box} className="plot" tabIndex={0} role="group"
        aria-label="Price and news sentiment. Use the left and right arrow keys to read each point."
        onPointerMove={locate} onPointerDown={locate} onPointerLeave={() => setActive(null)}
        onKeyDown={onKey} onBlur={() => setActive(null)}>
        {width > 0 && (
          <svg width={width} height={H} aria-hidden="true">
            {ticks.map((t) => (
              <g key={t}><line className="grid" x1={PAD.left} x2={PAD.left + plotW} y1={y(t)} y2={y(t)} />
                <text x={PAD.left + plotW + 8} y={y(t) + 4}>{t.toFixed(digits)}</text></g>
            ))}
            <path className="price-line" d={line} />
            <circle className="dot" cx={mid(last)} cy={y(last.close)} r="4" />
            <text className="title" x={PAD.left} y={zero - SENT_H / 2 - 14}>News sentiment</text>
            <line className="axis" x1={PAD.left} x2={PAD.left + plotW} y1={zero} y2={zero} />
            <text x={PAD.left + plotW + 8} y={sy(1) + 8}>Positive</text>
            <text x={PAD.left + plotW + 8} y={sy(-1)}>Negative</text>
            {pts.filter((p) => p.avg_sentiment != null).map((p) => (
              <path key={p.t} className={p.avg_sentiment < 0 ? 'neg' : 'pos'}
                d={barPath(mid(p) - barW / 2, barW, zero, sy(p.avg_sentiment) === zero ? zero - 1 : sy(p.avg_sentiment))} />
            ))}
            {times.map((t) => <text key={t} x={x(t)} y={H - 6} textAnchor="middle">{fmt(t)}</text>)}
            {sel && <line className="cross" x1={mid(sel)} x2={mid(sel)} y1={PAD.top} y2={H - PAD.bottom} />}
            {sel?.close != null && <circle className="dot" cx={mid(sel)} cy={y(sel.close)} r="5" />}
          </svg>
        )}
        {sel && (
          <div className="tip" role="status" style={mid(sel) > width / 2 ? { right: width - mid(sel) + 12 } : { left: mid(sel) + 12 }}>
            <b>{money(sel.close)}</b>
            <span>{fmt(sel.t)}</span>
            <span>{sel.avg_sentiment == null ? 'No news' : `${mood(sel.avg_sentiment)} ${signed(sel.avg_sentiment)}, ${plural(sel.article_count, 'article')}`}</span>
          </div>
        )}
      </div>
      <details>
        <summary>Show as a table</summary>
        <div className="table">
          <table>
            <thead><tr><th>Time</th><th>Open</th><th>High</th><th>Low</th><th>Close</th><th>Sentiment</th><th>Articles</th></tr></thead>
            <tbody>
              {[...pts].reverse().map((p) => (
                <tr key={p.t}><td>{fmt(p.t)}</td>
                  {['open', 'high', 'low', 'close'].map((k) => <td key={k}>{p[k]?.toFixed(2) ?? ''}</td>)}
                  <td>{p.avg_sentiment == null ? '' : signed(p.avg_sentiment)}</td><td>{p.article_count}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
