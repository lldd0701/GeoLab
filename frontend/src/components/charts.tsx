import React, { useEffect, useRef, useState } from 'react';

export function useChartWidth(defaultW = 640): [React.RefObject<HTMLDivElement | null>, number] {
  const ref = useRef<HTMLDivElement | null>(null);
  const [w, setW] = useState(defaultW);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver(() => {
      if (ref.current) setW(Math.max(260, ref.current.clientWidth));
    });
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

interface Series {
  label: string;
  color: string;
  points: [number, number][];
  kind?: 'line' | 'scatter' | 'dash';
}

export const XYChart: React.FC<{
  series: Series[];
  xLabel?: string;
  yLabel?: string;
  height?: number;
  diagonal?: boolean;
  xDomain?: [number, number];
  yDomain?: [number, number];
}> = ({ series, xLabel = '', yLabel = '', height = 220, diagonal = false, xDomain, yDomain }) => {
  const [ref, w] = useChartWidth();
  const h = height;
  const padL = 56, padR = 16, padT = 18, padB = 34;
  let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
  for (const s of series) {
    for (const [x, y] of s.points) {
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      if (x < xmin) xmin = x; if (x > xmax) xmax = x;
      if (y < ymin) ymin = y; if (y > ymax) ymax = y;
    }
  }
  if (xDomain) { xmin = xDomain[0]; xmax = xDomain[1]; }
  if (yDomain) { ymin = yDomain[0]; ymax = yDomain[1]; }
  if (!Number.isFinite(xmin)) { xmin = 0; xmax = 1; ymin = 0; ymax = 1; }
  if (xmax <= xmin) xmax = xmin + 1;
  if (ymax <= ymin) ymax = ymin + 1;
  const spanX = xmax - xmin, spanY = ymax - ymin;
  const nonNegY = ymin >= 0 && !yDomain;
  xmin -= spanX * 0.03; xmax += spanX * 0.03;
  ymin = nonNegY ? Math.max(0, ymin - spanY * 0.05) : ymin - spanY * 0.05; ymax += spanY * 0.08;

  const X = (v: number) => padL + ((v - xmin) / (xmax - xmin)) * (w - padL - padR);
  const Y = (v: number) => h - padB - ((v - ymin) / (ymax - ymin)) * (h - padT - padB);
  const gridColor = 'var(--border)';
  const txtColor = 'var(--text-2)';

  const ticks = (lo: number, hi: number, n = 5) => {
    const out: number[] = [];
    for (let i = 0; i <= n; i++) out.push(lo + ((hi - lo) * i) / n);
    return out;
  };

  return (
    <div ref={ref} style={{ width: '100%' }}>
      <svg width={w} height={h} style={{ display: 'block', fontFamily: 'var(--font-mono)', fontSize: 10 }}>
        {ticks(ymin, ymax).map((t, i) => (
          <g key={`yt${i}`}>
            <line x1={padL} x2={w - padR} y1={Y(t)} y2={Y(t)} stroke={gridColor} strokeWidth={0.7} />
            <text x={padL - 6} y={Y(t) + 3} textAnchor="end" fill={txtColor}>{Math.abs(t) >= 10000 ? t.toExponential(1) : t.toFixed(Math.abs(ymax - ymin) < 5 ? 2 : 1)}</text>
          </g>
        ))}
        {ticks(xmin, xmax).map((t, i) => (
          <g key={`xt${i}`}>
            <line x1={X(t)} x2={X(t)} y1={padT} y2={h - padB} stroke={gridColor} strokeWidth={0.5} />
            <text x={X(t)} y={h - padB + 14} textAnchor="middle" fill={txtColor}>{t.toFixed(Math.abs(xmax - xmin) < 20 ? 1 : 0)}</text>
          </g>
        ))}
        <rect x={padL} y={padT} width={w - padL - padR} height={h - padT - padB} fill="none" stroke={gridColor} />
        {diagonal && (
          <line x1={X(Math.max(xmin, ymin))} y1={Y(Math.max(xmin, ymin))} x2={X(Math.min(xmax, ymax))} y2={Y(Math.min(xmax, ymax))} stroke="var(--accent)" strokeDasharray="4 3" strokeWidth={1.2} />
        )}
        {series.map((s, si) => {
          const pts = s.points.filter(([x, y]) => Number.isFinite(x) && Number.isFinite(y));
          if (s.kind === 'scatter') {
            return (
              <g key={si}>
                {pts.map(([x, y], i) => (
                  <circle key={i} cx={X(x)} cy={Y(y)} r={3} fill={s.color} fillOpacity={0.75}>
                    <title>({x.toFixed(3)}, {y.toFixed(3)})</title>
                  </circle>
                ))}
              </g>
            );
          }
          const d = pts.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${X(x).toFixed(1)},${Y(y).toFixed(1)}`).join(' ');
          return <path key={si} d={d} fill="none" stroke={s.color} strokeWidth={1.8} strokeDasharray={s.kind === 'dash' ? '5 3' : undefined} />;
        })}
        {xLabel && <text x={(w + padL) / 2} y={h - 3} textAnchor="middle" fill={txtColor}>{xLabel}</text>}
        {yLabel && <text x={11} y={h / 2} transform={`rotate(-90 11 ${h / 2})`} textAnchor="middle" fill={txtColor}>{yLabel}</text>}
      </svg>
      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', paddingLeft: 52, fontSize: 10.5, color: 'var(--text-1)' }}>
        {series.map((s, i) => (
          <span key={i} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <span style={{ width: 12, height: 2, background: s.color, display: 'inline-block' }} /> {s.label}
          </span>
        ))}
      </div>
    </div>
  );
};

export const HistogramChart: React.FC<{ counts: number[]; edges: number[]; height?: number }> = ({ counts, edges, height = 210 }) => {
  const [ref, w] = useChartWidth();
  const h = height;
  const padL = 44, padR = 12, padT = 12, padB = 28;
  const maxC = Math.max(1, ...counts);
  const bw = (w - padL - padR) / Math.max(1, counts.length);
  return (
    <div ref={ref} style={{ width: '100%' }}>
      <svg width={w} height={h} style={{ display: 'block', fontFamily: 'var(--font-mono)', fontSize: 10 }}>
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <g key={t}>
            <line x1={padL} x2={w - padR} y1={padT + (h - padT - padB) * (1 - t)} y2={padT + (h - padT - padB) * (1 - t)} stroke="var(--border)" strokeWidth={0.6} />
            <text x={padL - 5} y={padT + (h - padT - padB) * (1 - t) + 3} textAnchor="end" fill="var(--text-2)">{Math.round(maxC * t)}</text>
          </g>
        ))}
        {counts.map((c, i) => (
          <rect key={i} x={padL + i * bw + 0.5} y={padT + (h - padT - padB) * (1 - c / maxC)} width={Math.max(1, bw - 1.5)} height={(h - padT - padB) * (c / maxC)} fill="#4f9cf7" fillOpacity={0.85}>
            <title>{edges[i]?.toFixed(3)} – {edges[i + 1]?.toFixed(3)}: {c}</title>
          </rect>
        ))}
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <text key={t} x={padL + t * (w - padL - padR)} y={h - 9} textAnchor="middle" fill="var(--text-2)">
            {((edges[0] || 0) + t * ((edges[edges.length - 1] || 1) - (edges[0] || 0))).toFixed(2)}
          </text>
        ))}
      </svg>
    </div>
  );
};
