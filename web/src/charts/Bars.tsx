// Kucuk SVG grafikler (kutuphanesiz). Veriler: [{ label, value }]
export interface Datum { label: string; value: number; text?: string; err?: boolean }
type Fmt = (v: number) => string | number;

export function niceMax(v: number) {
  if (!v || v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

export function Bars({ data, height = 300, width = 1400, title, format = (v) => v, labelEvery = 1 }: {
  data: Datum[]; height?: number; width?: number; title: string; format?: Fmt; labelEvery?: number }) {
  const W = width, H = height, L = 44, B = 30, T = 18;
  const max = niceMax(Math.max(0, ...data.map((d) => d.value)));
  const bw = (W - L - 8) / Math.max(1, data.length);
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
      {[0, 0.5, 1].map((f) => (
        <g key={f}><line className="gridline" x1={L} x2={W - 4} y1={y(max * f)} y2={y(max * f)} />
          <text x={L - 6} y={y(max * f) + 4} textAnchor="end">{format(max * f)}</text></g>
      ))}
      <line className="axis" x1={L} x2={W - 4} y1={H - B} y2={H - B} />
      {data.map((d, i) => {
        const h = (H - T - B) * (d.value / max);
        const x = L + i * bw + bw * 0.15;
        return (
          <g key={i}>
            <rect className={`bar${d.err ? " err" : ""}`} x={x} y={H - B - h} width={bw * 0.7} height={Math.max(0, h)} rx={2}>
              <title>{`${d.label}: ${format(d.value)}`}</title>
            </rect>
            {d.value > 0 && data.length <= 30 && <text className="val" x={x + bw * 0.35} y={H - B - h - 4} textAnchor="middle">{format(d.value)}</text>}
            {i % labelEvery === 0 && <text x={x + bw * 0.35} y={H - 8} textAnchor="middle">{d.label}</text>}
          </g>
        );
      })}
    </svg>
  );
}

export function HBars({ data, title, format = (v) => v, max: fixedMax, err }: {
  data: Datum[]; title: string; format?: Fmt; max?: number; err?: boolean }) {
  const row = 30, L = 210, W = 760, H = Math.max(1, data.length) * row + 8;
  const max = fixedMax || niceMax(Math.max(0, ...data.map((d) => d.value)));
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
      {data.map((d, i) => {
        const w = (W - L - 70) * (d.value / max);
        return (
          <g key={d.label} transform={`translate(0 ${i * row + 4})`}>
            <text x={L - 8} y={row / 2 + 4} textAnchor="end">{d.label}</text>
            <rect x={L} y={5} width={W - L - 70} height={row - 10} rx={3} fill="var(--surface-3)" />
            <rect className={`bar${err ? " err" : ""}`} x={L} y={5} width={Math.max(0, w)} height={row - 10} rx={3} />
            <text className="val" x={L + Math.max(0, w) + 6} y={row / 2 + 4}>{format(d.value)}</text>
          </g>
        );
      })}
    </svg>
  );
}

export function DataTable({ rows, headers }: { rows: Datum[]; headers: { title: string; a: string; b: string } }) {
  return (
    <details className="p-3.5">
      <summary className="cursor-pointer text-muted-foreground">{headers.title}</summary>
      <table className="w-full border-collapse text-[0.9rem]">
        <thead><tr><th className="border-b px-3 py-2 text-left">{headers.a}</th><th className="border-b px-3 py-2 text-left">{headers.b}</th></tr></thead>
        <tbody>{rows.map((r) => <tr key={r.label}><td className="border-b px-3 py-2">{r.label}</td><td className="num border-b px-3 py-2">{r.text ?? r.value}</td></tr>)}</tbody>
      </table>
    </details>
  );
}
