// Ongoru grafikleri (kutuphanesiz SVG): talep tahmini, kucuk egilim cizgisi, isi haritasi, oran cubugu.
import { niceMax } from "@/charts/Bars";
import { cn } from "@/lib/utils";

export interface ForecastInput {
  history: { hour: string; orders: number }[];
  forecast: { hour: string; orders: number; low: number; high: number }[];
}

/** Gecmis (cubuk) + tahmin (cizgi ve %80 araligi bandi). */
export function ForecastChart({ data, title, hourFmt, nowLabel }: {
  data: ForecastInput; title: string; hourFmt: (iso: string) => string; nowLabel: string }) {
  const W = 1400, H = 300, L = 44, B = 30, T = 18;
  const hist = data.history.slice(-36);
  const fc = data.forecast;
  const n = hist.length + fc.length;
  const max = niceMax(Math.max(1, ...hist.map((h) => h.orders), ...fc.map((f) => f.high)));
  const bw = (W - L - 8) / Math.max(1, n);
  const x = (i: number) => L + i * bw + bw / 2;
  const y = (v: number) => T + (H - T - B) * (1 - v / max);
  const off = hist.length;
  const line = fc.map((f, i) => `${i ? "L" : "M"}${x(off + i).toFixed(1)},${y(f.orders).toFixed(1)}`).join(" ");
  const band = fc.length
    ? `M${fc.map((f, i) => `${x(off + i).toFixed(1)},${y(f.high).toFixed(1)}`).join(" L")} ` +
      `L${[...fc].reverse().map((f, i) => `${x(off + fc.length - 1 - i).toFixed(1)},${y(f.low).toFixed(1)}`).join(" L")} Z`
    : "";
  const every = Math.ceil(n / 14);
  const labels = [...hist.map((h) => h.hour), ...fc.map((f) => f.hour)];
  return (
    <svg className="chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
      {[0, 0.5, 1].map((f) => (
        <g key={f}>
          <line className="gridline" x1={L} x2={W - 4} y1={y(max * f)} y2={y(max * f)} />
          <text x={L - 6} y={y(max * f) + 4} textAnchor="end">{Math.round(max * f * 10) / 10}</text>
        </g>
      ))}
      <line className="axis" x1={L} x2={W - 4} y1={H - B} y2={H - B} />
      {hist.map((h, i) => {
        const hh = (H - T - B) * (h.orders / max);
        return (
          <rect key={h.hour} className="bar" opacity={0.55} x={x(i) - bw * 0.35} y={H - B - hh} width={bw * 0.7}
                height={Math.max(0, hh)} rx={2}>
            <title>{`${hourFmt(h.hour)}: ${h.orders}`}</title>
          </rect>
        );
      })}
      {off > 0 && (
        <g>
          <line className="axis" x1={x(off) - bw / 2} x2={x(off) - bw / 2} y1={T} y2={H - B} strokeDasharray="4 4" />
          <text x={x(off) - bw / 2 + 6} y={T + 12}>{nowLabel}</text>
        </g>
      )}
      <path d={band} fill="var(--accent)" opacity={0.15} />
      <path d={line} fill="none" stroke="var(--accent)" strokeWidth={3} />
      {fc.map((f, i) => (
        <circle key={f.hour} cx={x(off + i)} cy={y(f.orders)} r={3.5} fill="var(--accent)">
          <title>{`${hourFmt(f.hour)}: ${f.orders} (${f.low}–${f.high})`}</title>
        </circle>
      ))}
      {labels.map((l, i) => (i % every === 0 ? <text key={l} x={x(i)} y={H - 8} textAnchor="middle">{hourFmt(l)}</text> : null))}
    </svg>
  );
}

/** Kucuk egilim cizgisi (or. batarya sagligi). */
export function Spark({ values, min, max, title, tone = "accent" }: {
  values: number[]; min?: number; max?: number; title: string; tone?: "accent" | "err" | "warn" }) {
  const W = 120, H = 32;
  if (values.length < 2) return <span className="text-faint">—</span>;
  const lo = min ?? Math.min(...values), hi = max ?? Math.max(...values);
  const span = hi - lo || 1;
  const pts = values.map((v, i) => `${((i / (values.length - 1)) * (W - 4) + 2).toFixed(1)},${(H - 3 - ((v - lo) / span) * (H - 6)).toFixed(1)}`);
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
      <polyline points={pts.join(" ")} fill="none" stroke={`var(--${tone})`} strokeWidth={2} />
    </svg>
  );
}

export interface HeatInput {
  cell: number; x0: number; y0: number; width: number; height: number;
  occupancy: number[]; congestion: number[]; max_occupancy: number;
  stations: { name: string; x: number; y: number; zone?: string | null }[];
  hotspots: { x: number; y: number; congestion: number; near?: string | null }[];
}

/** Trafik isi haritasi: hucre yogunlugu (karekok olcek), istasyonlar ve sikisiklik noktalari. Y ekseni yukari. */
export function HeatGrid({ data, title }: { data: HeatInput; title: string }) {
  const S = 22;
  const W = data.width * S, H = data.height * S;
  const max = Math.sqrt(Math.max(1, data.max_occupancy));
  const px = (x: number) => ((x - data.x0) / data.cell) * S;
  const py = (y: number) => H - ((y - data.y0) / data.cell) * S;
  return (
    <svg className="chart" viewBox={`-4 -4 ${W + 8} ${H + 8}`} role="img" aria-label={title}>
      <rect x={0} y={0} width={W} height={H} fill="var(--surface-2)" rx={4} />
      {data.occupancy.map((v, i) => {
        if (!v) return null;
        const col = i % data.width, row = Math.floor(i / data.width);
        const a = Math.sqrt(v) / max;
        const hot = (data.congestion[i] ?? 0) > 0;
        return (
          <rect key={i} x={col * S} y={H - (row + 1) * S} width={S} height={S}
                fill={hot && a > 0.5 ? "var(--err)" : a > 0.6 ? "var(--warn)" : "var(--accent)"} opacity={0.15 + 0.8 * a}>
            <title>{`${v}`}</title>
          </rect>
        );
      })}
      {data.stations.map((s) => (
        <g key={s.name}>
          <rect x={px(s.x) - 6} y={py(s.y) - 6} width={12} height={12} rx={2} fill="var(--surface)" stroke="var(--text)" strokeWidth={1.5} />
          <text x={px(s.x)} y={py(s.y) - 10} textAnchor="middle" style={{ fontSize: 12 }}>{s.name}</text>
        </g>
      ))}
      {data.hotspots.filter((h) => h.congestion > 0).map((h, i) => (
        <circle key={i} cx={px(h.x)} cy={py(h.y)} r={S * 0.9} fill="none" stroke="var(--err)" strokeWidth={2.5} strokeDasharray="5 3" />
      ))}
    </svg>
  );
}

/** 0..1+ oran cubugu (bakim plani, kullanim). */
export function Meter({ ratio, label, className }: { ratio: number; label: string; className?: string }) {
  const tone = ratio >= 1 ? "bg-err" : ratio >= 0.85 ? "bg-warn" : "bg-ok";
  return (
    <div className={cn("flex min-w-28 items-center gap-2", className)}>
      <div className="h-2 flex-1 overflow-hidden rounded-full bg-surface-3" role="meter" aria-label={label}
           aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(Math.min(ratio, 1) * 100)}>
        <div className={cn("h-full rounded-full", tone)} style={{ width: `${Math.min(100, ratio * 100)}%` }} />
      </div>
      <span className="num w-11 text-right text-[0.8rem]">%{Math.round(ratio * 100)}</span>
    </div>
  );
}
