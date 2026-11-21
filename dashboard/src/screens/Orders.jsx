import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../app/api.js";
import { Can } from "../app/auth.jsx";
import { fmtDateTime, useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { navigate } from "../app/router.js";
import { Drawer } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import NewOrderForm from "../components/NewOrderForm.jsx";
import { robotLabel, TaskBadge } from "../components/Status.jsx";
import OrderDetail, { OPEN } from "./OrderDetail.jsx";

const STATES = ["queued", "assigned", "running", "cancelling", "done", "failed", "cancelled"];
const SOURCES = ["erp", "operator", "auto"];

export function filterOrders(items, f) {
  return items.filter((o) => (!f.states.length || f.states.includes(o.state))
    && (!f.sources.length || f.sources.includes(o.source))
    && (!f.robot || o.robot === f.robot));
}

export default function Orders({ params = [] }) {
  const { t, lang } = useI18n();
  const { state, stale } = useLive();
  const [items, setItems] = useState([]);
  const [next, setNext] = useState(null);
  const [f, setF] = useState({ states: [], sources: [], robot: "", ref: "" });
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState(null);
  const query = f.ref.trim() ? `&external_ref=${encodeURIComponent(f.ref.trim())}` : "";
  const load = useCallback(async () => {
    try {
      const r = await api.get(`/orders?limit=200${query}`);
      setItems(r.items);
      setNext(r.next);
      setError(null);
    } catch (e) { setError(e.code); }
  }, [query]);
  useEffect(() => {
    load();
    const iv = setInterval(load, 5000);
    return () => clearInterval(iv);
  }, [load]);
  const more = async () => {
    const r = await api.get(`/orders?limit=200&after=${next}${query}`);
    setItems((x) => [...x, ...r.items]);
    setNext(r.next);
  };
  const toggle = (key, v) => setF((x) => ({ ...x, [key]: x[key].includes(v) ? x[key].filter((y) => y !== v) : [...x[key], v] }));
  const rows = useMemo(() => filterOrders(items, f), [items, f]);
  const nowS = Date.now() / 1000;
  const openId = params[0];
  const sel = (id) => navigate(`/orders/${id}`);
  return (
    <>
      <div className="page-head">
        <h1>{t("orders.title")}</h1>
        <span className="faint">{t("orders.auto_refresh")}</span>
        <span className="grow" />
        <Can role="operator">
          <button className="btn btn-primary" disabled={stale} onClick={() => setCreating(true)}><Icon name="plus" />{t("orders.new")}</button>
        </Can>
      </div>
      <section className="card">
        <div className="card-b filters">
          <div className="field">{t("orders.filter_state")}
            <div className="chips">{STATES.map((s) => (
              <button key={s} className="chip" aria-pressed={f.states.includes(s)} onClick={() => toggle("states", s)}>{t(`task.${s}`)}</button>
            ))}</div>
          </div>
          <div className="field">{t("orders.filter_source")}
            <div className="chips">{SOURCES.map((s) => (
              <button key={s} className="chip" aria-pressed={f.sources.includes(s)} onClick={() => toggle("sources", s)}>{t(`src.${s}`)}</button>
            ))}</div>
          </div>
          <label className="field">{t("orders.robot")}
            <select value={f.robot} onChange={(e) => setF({ ...f, robot: e.target.value })}>
              <option value="">{t("common.all")}</option>
              {(state?.robots || []).map((r) => <option key={r.name} value={r.name}>{robotLabel(r.name)}</option>)}
            </select>
          </label>
          <label className="field">{t("orders.search")}
            <input type="search" value={f.ref} placeholder="SO-…" onChange={(e) => setF({ ...f, ref: e.target.value })} />
          </label>
        </div>
        {error && <div className="band band-error">{t(`err.${error}`) !== `err.${error}` ? t(`err.${error}`) : error}</div>}
        <div className="table-wrap">
          <table className="tbl">
            <thead><tr>
              <th>{t("orders.id")}</th><th>{t("orders.ref")}</th><th>{t("orders.state")}</th><th>{t("orders.priority")}</th>
              <th>{t("orders.source")}</th><th>{t("orders.robot")}</th><th>{t("orders.route")}</th>
              <th>{t("orders.deadline")}</th><th>{t("orders.created")}</th>
            </tr></thead>
            <tbody>
              {rows.map((o) => {
                const overdue = o.deadline && OPEN.includes(o.state) && new Date(o.deadline).getTime() / 1000 < nowS;
                return (
                  <tr key={o.id} className={`clickable${openId === o.id ? " selected" : ""}`} tabIndex={0}
                      onClick={() => sel(o.id)} onKeyDown={(e) => e.key === "Enter" && sel(o.id)}>
                    <td className="mono">{o.id}</td>
                    <td>{o.external_ref || "—"}</td>
                    <td><TaskBadge state={o.state} />{o.failure_code && <span className="sub">{t(`fail.${o.failure_code}`)}</span>}</td>
                    <td className="num">{o.priority}</td>
                    <td>{t(`src.${o.source}`)}</td>
                    <td>{o.robot ? robotLabel(o.robot) : "—"}</td>
                    <td>{o.pick?.station} → {o.drop?.station}
                      <span className="sub">{o.pick?.erp_location || "—"} → {o.drop?.erp_location || "—"}</span></td>
                    <td>{overdue ? <span className="badge b-err" title={t("orders.overdue")}><Icon name="clock" size={14} />{fmtDateTime(o.deadline, lang)}</span>
                      : fmtDateTime(o.deadline, lang)}</td>
                    <td>{fmtDateTime(o.created, lang)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!rows.length && <div className="empty">{t("common.empty")}</div>}
        </div>
        {next && <div className="card-b"><button className="btn" onClick={more}>{t("common.more")}</button></div>}
      </section>
      {openId && <OrderDetail id={openId} onClose={() => navigate("/orders")} onChanged={load} />}
      {creating && (
        <Drawer title={t("new.title")} onClose={() => setCreating(false)}>
          <NewOrderForm onCreated={(o) => { setCreating(false); load(); navigate(`/orders/${o.id}`); }}
                        onCancel={() => setCreating(false)} />
        </Drawer>
      )}
    </>
  );
}
