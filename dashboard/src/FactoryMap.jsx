import React, { useEffect, useState } from "react";
import { ROBOT_LABEL, ZONE_NAME, robotColor } from "./labels.js";

// Bolge cerceveleri (dunyadaki renkli zeminlerle ayni, metre cinsinden: cx, cy, sx, sy)
const ZONES = [
  { key: "inbound", cx: 7.5, cy: -8.6, sx: 11, sy: 6.4 },
  { key: "storage", cx: 21.5, cy: -8.6, sx: 13, sy: 6.4 },
  { key: "production", cx: 20.5, cy: 6.0, sx: 15, sy: 3.8 },
  { key: "outbound", cx: 31.3, cy: 0, sx: 5, sy: 9 },
  { key: "charge", cx: 0.6, cy: 0, sx: 2.6, sy: 5.4 },
];

export default function FactoryMap({ state, plans, selection, onStation }) {
  const [meta, setMeta] = useState(null);
  const mapName = state?.map || "map";
  useEffect(() => {
    fetch(`${mapName}.json`).then((r) => r.json()).then(setMeta).catch(() => {});
  }, [mapName]);
  if (!meta) return <div className="map-empty">Harita yükleniyor</div>;

  const [ox, oy] = meta.origin;
  const w = meta.width * meta.resolution;
  const h = meta.height * meta.resolution;
  const top = oy + h;
  const Y = (y) => top - y;               // SVG ekseni asagi bakar, harita yukari
  const deg = (yaw) => (-yaw * 180) / Math.PI;
  const locks = state?.locks || {};
  // Robot ve yuk olculeri robot profilinden (fleet_manager state.dims); eski surum icin varsayilan
  const dm = state?.dims || { robot_length: 0.8, robot_width: 0.38, load_length: 1.2, load_width: 0.8 };
  const RL = dm.robot_length, RW = dm.robot_width + 0.12, LL = dm.load_length, LW = dm.load_width;
  // Senaryo kendi bolgelerini gonderiyorsa (liman) onlari kullan, yoksa fabrika bolgeleri
  const zones = state?.zones
    ? Object.entries(state.zones).map(([key, z]) => ({
        key, label: z.label, cx: z.rect[0], cy: z.rect[1], sx: z.rect[2], sy: z.rect[3] }))
    : ZONES.map((z) => ({ ...z, label: ZONE_NAME[z.key] }));
  const robots = state?.robots || [];

  return (
    <svg className="map" viewBox={`${ox} 0 ${w} ${h}`} role="img" aria-label="Fabrika haritası">
      <rect x={ox} y={0} width={w} height={h} className="map-floor" />
      {zones.map((z) => {
        const owner = locks[z.key];
        return (
          <g key={z.key} className={`zone zone-${z.key}${owner ? " locked" : ""}`}>
            <rect x={z.cx - z.sx / 2} y={Y(z.cy + z.sy / 2)} width={z.sx} height={z.sy} rx={0.25} />
            {z.key !== "charge" && <text x={z.cx - z.sx / 2 + 0.3} y={Y(z.cy + z.sy / 2) + 0.75} className="zone-label">
              {z.label}{owner ? `  ·  ${ROBOT_LABEL(owner)} çalışıyor` : ""}
            </text>}
          </g>
        );
      })}
      <image href={`${mapName}.png`} x={ox} y={0} width={w} height={h} preserveAspectRatio="none" />

      {(state?.stations || []).map((s) => {
        const sel = selection.pick === s.name ? "pick" : selection.drop === s.name ? "drop" : "";
        const clickable = s.type !== "charge";
        return (
          <g key={s.name} transform={`translate(${s.x} ${Y(s.y)}) rotate(${deg(s.yaw)})`}
             className={`station st-${s.type} ${s.pallet ? "full" : "empty"} ${s.reserved_by ? "reserved" : ""} ${sel}`}
             onClick={() => clickable && onStation(s)} style={{ cursor: clickable ? "pointer" : "default" }}>
            <title>{`${s.name}${s.pallet ? ` · ${s.pallet}` : " · boş"}${s.reserved_by ? ` · ${s.reserved_by}` : ""}`}</title>
            <rect x={-(LL / 2 + 0.12)} y={-(LW / 2 + 0.12)} width={LL + 0.24} height={LW + 0.24} className="st-frame" />
            {s.pallet && <rect x={-LL / 2} y={-LW / 2} width={LL} height={LW} className="st-pallet" />}
          </g>
        );
      })}
      {(state?.stations || []).map((s) => (
        <text key={s.name + "l"} x={s.x} y={Y(s.y) + (s.type === "charge" ? 1.05 : LL / 2 + 0.65)} className="st-label">{s.name}</text>
      ))}

      {robots.map((r, i) => {
        const p = plans[r.name];
        if (!p || r.state === "idle" || r.state === "charging" || Date.now() - p.t > 30000) return null;
        return <polyline key={r.name + "p"} className="plan" stroke={robotColor(r.name, i)}
                         points={p.pts.map(([x, y]) => `${x},${Y(y)}`).join(" ")} />;
      })}

      {robots.map((r, i) => (
        <g key={r.name} className={`robot ${r.state}`} transform={`translate(${r.x} ${Y(r.y)}) rotate(${deg(r.yaw)})`}>
          {state?.holds?.[r.name] && <circle r={Math.max(0.95, RL * 0.75)} className="robot-hold" />}
          {r.loaded && <rect x={-(LL / 2 + 0.02)} y={-(LW / 2 + 0.02)} width={LL + 0.04} height={LW + 0.04} className="robot-load" />}
          <rect x={-RL / 2} y={-RW / 2} width={RL} height={RW} rx={0.08} fill={robotColor(r.name, i)} className="robot-body" />
          <path d={`M ${RL / 2 + 0.12} 0 L ${RL / 2 - 0.2} ${-RW * 0.4} L ${RL / 2 - 0.2} ${RW * 0.4} Z`} className="robot-nose" />
        </g>
      ))}
      {robots.map((r) => (
        <text key={r.name + "t"} x={r.x} y={Y(r.y) - Math.max(0.85, RL * 0.65)} className="robot-tag">{ROBOT_LABEL(r.name)}</text>
      ))}
    </svg>
  );
}
