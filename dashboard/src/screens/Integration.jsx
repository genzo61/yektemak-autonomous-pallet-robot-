import React, { useCallback, useEffect, useState } from "react";
import { api } from "../app/api.js";
import { Can } from "../app/auth.jsx";
import { fmtDateTime, useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { ConfirmDialog } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import { useAction } from "../components/useAction.js";

const MODES = ["manual", "auto", "erp"];
const EVENT_TYPES = ["", "order.accepted", "order.assigned", "order.picked", "order.delivered", "order.failed",
                     "order.cancelled", "pallet.moved", "alarm.raised", "alarm.resolved"];

export default function Integration() {
  const { t, lang } = useI18n();
  const { state } = useLive();
  const { run, busy } = useAction();
  const [health, setHealth] = useState(null);
  const [outbox, setOutbox] = useState(null);
  const [dead, setDead] = useState([]);
  const [events, setEvents] = useState([]);
  const [type, setType] = useState("");
  const [mode, setMode] = useState(null);
  const load = useCallback(async () => {
    api.get("/healthz").then(setHealth).catch(() => setHealth({ ok: false }));
    api.get("/admin/outbox?limit=50").then(setOutbox).catch(() => {});
    api.get("/admin/outbox?status=dead&limit=100").then((r) => setDead(r.items)).catch(() => {});
    try {
      const head = await api.get("/events?after_seq=0&limit=1");
      const from = Math.max(0, head.last_seq - 50);
      const r = await api.get(`/events?after_seq=${from}&limit=50${type ? `&type=${type}` : ""}`);
      setEvents(r.items.reverse());
    } catch (_) { /* gosterilecek olay yok */ }
  }, [type]);
  useEffect(() => { load(); const iv = setInterval(load, 10000); return () => clearInterval(iv); }, [load]);
  const retry = (id) => run(() => api.post(`/admin/outbox/${id}/retry`), t("int.retried")).then(load).catch(() => {});
  const ok = (v) => <span className={`badge ${v ? "b-ok" : "b-err"}`}><Icon name={v ? "check" : "err"} size={14} />{v ? t("int.ok") : t("int.down")}</span>;
  return (
    <Can role="admin" fallback={<div className="empty">{t("err.FORBIDDEN")}</div>}>
      <div className="page-head"><h1>{t("int.title")}</h1><span className="grow" />
        <button className="btn btn-sm" onClick={load}><Icon name="refresh" size={16} />{t("common.refresh")}</button></div>
      <div className="split" style={{ gridTemplateColumns: "1fr 1fr" }}>
        <section className="card">
          <div className="card-h"><h2>{t("int.api")}</h2></div>
          <dl className="card-b kv">
            <dt>{t("int.api")}</dt><dd>{health ? ok(health.ok) : "…"}</dd>
            <dt>{t("int.db")}</dt><dd>{health ? ok(health.db) : "…"}</dd>
            <dt>{t("int.version")}</dt><dd className="mono">{health?.version || "—"}</dd>
          </dl>
        </section>
        <section className="card">
          <div className="card-h"><h2>{t("int.mode")}</h2></div>
          <div className="card-b stack">
            <div className="seg" role="group" aria-label={t("int.mode")}>
              {MODES.map((m) => <button key={m} aria-pressed={state?.mode === m} onClick={() => state?.mode !== m && setMode(m)}>{t(`mode.${m}`)}</button>)}
            </div>
            <small className="muted">{t("int.mode_body")}</small>
          </div>
        </section>
      </div>
      <section className="card">
        <div className="card-h"><h2>{t("int.webhooks")}</h2></div>
        {outbox?.subscribers?.length ? (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>{t("int.subscriber")}</th><th>{t("int.pending")}</th><th>{t("int.dead")}</th>
              <th>{t("int.last_seq")}</th><th>{t("int.last_error")}</th></tr></thead>
            <tbody>{outbox.subscribers.map((s) => (
              <tr key={s.name}><td>{s.name}</td>
                <td className="num">{s.pending > 0 ? <span className="badge b-warn">{s.pending}</span> : 0}</td>
                <td className="num">{s.dead > 0 ? <span className="badge b-err">{s.dead}</span> : 0}</td>
                <td className="num">{s.last_sent_seq}</td><td className="mono">{s.last_error || "—"}</td></tr>
            ))}</tbody>
          </table></div>
        ) : <div className="empty">{t("int.no_webhooks")}</div>}
      </section>
      {dead.length > 0 && (
        <section className="card">
          <div className="card-h"><h2>{t("int.dead_events")} ({dead.length})</h2></div>
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>#</th><th>{t("int.subscriber")}</th><th>{t("int.event_type")}</th><th>seq</th>
              <th>{t("int.last_error")}</th><th /></tr></thead>
            <tbody>{dead.map((d) => (
              <tr key={d.id}><td className="num">{d.id}</td><td>{d.subscriber}</td><td>{t(`ev.${d.event_type}`)}</td>
                <td className="num">{d.event_seq}</td><td className="mono">{d.last_error}</td>
                <td><button className="btn btn-sm" disabled={busy} onClick={() => retry(d.id)}><Icon name="refresh" size={16} />{t("int.retry")}</button></td></tr>
            ))}</tbody>
          </table></div>
        </section>
      )}
      <section className="card">
        <div className="card-h"><h2 className="grow">{t("int.events")}</h2>
          <select className="input" value={type} onChange={(e) => setType(e.target.value)} aria-label={t("int.event_type")}>
            {EVENT_TYPES.map((x) => <option key={x} value={x}>{x ? t(`ev.${x}`) : t("common.all")}</option>)}
          </select></div>
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>seq</th><th>{t("int.event_type")}</th><th>{t("orders.id")}</th><th>{t("orders.ref")}</th><th>{t("orders.created")}</th></tr></thead>
          <tbody>{events.map((e) => (
            <tr key={e.id}><td className="num">{e.seq}</td><td>{t(`ev.${e.type}`)}</td>
              <td className="mono">{e.data.order_id || e.data.pallet?.id || "—"}</td><td>{e.data.external_ref || "—"}</td>
              <td>{fmtDateTime(e.occurred_at, lang)}</td></tr>
          ))}</tbody>
        </table></div>
        {!events.length && <div className="empty">{t("common.empty")}</div>}
      </section>
      {mode && (
        <ConfirmDialog title={t("int.mode_title", { mode: t(`mode.${mode}`) })} body={t("int.mode_body")} busy={busy}
                       onCancel={() => setMode(null)}
                       onConfirm={() => run(() => api.post("/admin/mode", { mode }), t("common.done")).finally(() => setMode(null))} />
      )}
    </Can>
  );
}
