import React, { useMemo, useState } from "react";
import { api } from "../app/api.js";
import { Can, useAuth } from "../app/auth.jsx";
import { fmtTime, useI18n } from "../app/i18n.jsx";
import { kpis } from "../app/kpi.js";
import { useLive } from "../app/live.js";
import { Drawer } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import NewOrderForm from "../components/NewOrderForm.jsx";
import RobotCard from "../components/RobotCard.jsx";
import { robotColor } from "../components/Status.jsx";
import { useAction } from "../components/useAction.js";
import FleetMap, { MapLegend } from "../map/FleetMap.jsx";

function Kpi({ icon, value, label, alert }) {
  return (
    <div className={`kpi${alert ? " alert" : ""}`}>
      <div className="ico"><Icon name={icon} size={22} /></div>
      <div><b className="num">{value}</b><span>{label}</span></div>
    </div>
  );
}

export function Kpis() {
  const { t } = useI18n();
  const { state, now } = useLive();
  const k = kpis(state, now);
  return (
    <section className="kpis" aria-label="KPI">
      <Kpi icon="orders" value={k.activeOrders} label={t("kpi.active_orders")} />
      <Kpi icon="pallet" value={k.palletsHour} label={t("kpi.pallets_hour")} />
      <Kpi icon="robot" value={`%${Math.round(k.utilization * 100)}`} label={t("kpi.utilization")} />
      <Kpi icon={k.alarmLevel === "error" ? "err" : "alarm"} value={k.openAlarms} label={t("kpi.open_alarms")}
           alert={k.openAlarms > 0} />
    </section>
  );
}

function SimControls() {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run } = useAction();
  if (!state || (!state.has_gnss && state.scenario !== "port")) return null;
  const env = (b) => run(() => api.post("/sim/environment", b), t("common.done"));
  return (
    <Can role="operator">
      <section className="card">
        <div className="card-h"><h2>{t("overview.sim")}</h2></div>
        <div className="card-b row">
          {state.has_gnss && (
            <button className={`btn btn-sm ${state.base_down ? "btn-warn" : ""}`} disabled={stale}
                    onClick={() => run(() => api.post("/sim/base_station", { down: !state.base_down }), t("common.done"))}>
              <Icon name="satellite" size={16} />{state.base_down ? t("overview.base_off") : t("overview.base_on")}
            </button>
          )}
          {state.scenario === "port" && (
            <>
              <label className="row muted">{t("overview.weather")}
                <select className="input" value={state.environment?.weather || "clear"} disabled={stale}
                        onChange={(e) => env({ weather: e.target.value })}>
                  <option value="clear">{t("overview.clear")}</option><option value="rain">{t("overview.rain")}</option>
                  <option value="fog">{t("overview.fog")}</option>
                </select>
              </label>
              <button className="btn btn-sm" disabled={stale} onClick={() => env({ obstacle: "spawn", x: 2.5, y: 10.0 })}>{t("overview.obstacle")}</button>
              <button className="btn btn-sm" disabled={stale} onClick={() => env({ obstacle: "remove" })}>{t("overview.obstacle_remove")}</button>
              <button className="btn btn-sm" disabled={stale} onClick={() => env({ actors: !state.environment?.actors })}>
                {state.environment?.actors ? t("overview.actors_on") : t("overview.actors_off")}
              </button>
            </>
          )}
        </div>
      </section>
    </Can>
  );
}

function Events() {
  const { t, lang } = useI18n();
  const { state } = useLive();
  const evs = [...(state?.events || [])].reverse().slice(0, 10);
  const base = state?.t;
  return (
    <section className="card">
      <div className="card-h"><h2>{t("overview.events")}</h2></div>
      {evs.length ? (
        <ul className="events">
          {evs.map((e, i) => (
            <li key={i}>
              <time>{base != null ? fmtTime(Date.now() - (base - e.t) * 1000, lang) : ""}</time>
              <span className={`lv lv-${e.level}`}><Icon name={e.level === "error" ? "err" : e.level === "warn" ? "warn" : "info"} size={16} /></span>
              {e.robot && <i aria-hidden="true" style={{ width: 8, height: 8, borderRadius: 2, marginTop: 6, background: robotColor(e.robot), flex: "none" }} />}
              <span>{e.text}</span>
            </li>
          ))}
        </ul>
      ) : <div className="empty">{t("common.empty")}</div>}
    </section>
  );
}

function Summaries() {
  const { t } = useI18n();
  const { metrics, lightStatus } = useLive();
  if (!metrics && !lightStatus) return null;
  return (
    <section className="card">
      <div className="card-b stack">
        {metrics && <div><h3>{t("overview.metrics")}</h3>
          <div className="row muted"><b className="num">{metrics.completed}</b> {t("overview.completed")} ·
            <b className="num">{metrics.mean_mission_s}s</b> {t("overview.mean_mission")} ·
            <b className="num">{Object.values(metrics.distance_m || {}).reduce((a, b) => a + b, 0).toFixed(1)} m</b> {t("overview.distance")}</div></div>}
        {lightStatus && <div><h3>{t("overview.light")}</h3>
          <div className="row muted"><b className="num">{lightStatus.active?.length || 0}</b> {t("overview.active")} ·
            <b className="num">{lightStatus.charging?.length || 0}</b> {t("overview.charging")} ·
            <b className="num">{lightStatus.charge_queue?.length || 0}</b> {t("overview.charge_queue")}</div></div>}
      </div>
    </section>
  );
}

export default function Overview() {
  const { t } = useI18n();
  const { can } = useAuth();
  const { state, plans, perception, stale } = useLive();
  const { run } = useAction();
  const [robot, setRobot] = useState(null);
  const [sel, setSel] = useState({});
  const [orderOpen, setOrderOpen] = useState(false);
  const tasks = useMemo(() => Object.fromEntries((state?.tasks || []).map((x) => [x.id, x])), [state?.tasks]);
  const r = (state?.robots || []).find((x) => x.name === robot);
  const onStation = can("operator") && !stale ? (s) => {
    if (s.reserved_by) return;
    const next = s.pallet ? { pick: s.name, drop: sel.drop } : { ...sel, drop: s.name };
    setSel(next);
    if (next.pick && next.drop) setOrderOpen(true);
  } : null;
  return (
    <>
      <div className="page-head">
        <h1>{t("nav.overview")}</h1>
        <span className="grow" />
        <Can role="operator">
          <label className="check">
            <input type="checkbox" checked={!!state?.auto} disabled={!state || stale || state.mode !== "manual"}
                   onChange={(e) => run(() => api.post("/admin/auto", { on: e.target.checked }), t("common.done"))} />
            {t("overview.auto")}
          </label>
          <button className="btn btn-primary" disabled={stale} onClick={() => setOrderOpen(true)}><Icon name="plus" />{t("orders.new")}</button>
        </Can>
      </div>
      <Kpis />
      <div className="split">
        <section className="card map-card">
          <div className="card-h"><h2>{t("overview.map")}</h2></div>
          <FleetMap state={state} plans={plans} selection={sel} onStation={onStation} selectedRobot={robot}
                    onRobot={(n) => setRobot(n === robot ? null : n)} />
          <MapLegend />
        </section>
        <div className="stack">
          {r ? (
            <RobotCard r={r} i={(state?.robots || []).indexOf(r)} task={tasks[r.task_id]} hold={state?.holds?.[r.name]}
                       tags={perception?.detections?.[r.name]} selected />
          ) : <section className="card"><div className="empty">{t("overview.select_robot")}</div></section>}
          <Events />
          <SimControls />
          <Summaries />
        </div>
      </div>
      {orderOpen && (
        <Drawer title={t("new.title")} onClose={() => { setOrderOpen(false); setSel({}); }}>
          <NewOrderForm initial={sel} onCreated={() => { setOrderOpen(false); setSel({}); }}
                        onCancel={() => { setOrderOpen(false); setSel({}); }} />
        </Drawer>
      )}
    </>
  );
}
