import React, { useCallback, useEffect, useState } from "react";
import { api } from "../app/api.js";
import { Can } from "../app/auth.jsx";
import { fmtDateTime, fmtTime, useI18n } from "../app/i18n.jsx";
import { ConfirmDialog, Drawer } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import { robotLabel, TaskBadge } from "../components/Status.jsx";
import { useAction } from "../components/useAction.js";

export const OPEN = ["queued", "assigned", "running", "cancelling"];
const STEPS = ["order.accepted", "order.assigned", "order.picked", "order.delivered"];

// Zaman cizelgesi: kabul -> atandi -> alindi -> teslim (ya da basarisiz / iptal ile biter)
export function timelineSteps(order, events) {
  const at = {};
  for (const e of events) if (!at[e.type]) at[e.type] = e.occurred_at;
  const end = at["order.failed"] ? "order.failed" : at["order.cancelled"] ? "order.cancelled" : null;
  const steps = STEPS.map((type) => ({ type, at: at[type] || null, status: at[type] ? "done" : "pending" }));
  if (end) {
    return [...steps.filter((s) => s.at), { type: end, at: at[end], status: "bad" }];
  }
  if (!OPEN.includes(order.state)) return steps.filter((s) => s.at);
  return steps;
}

const loc = (t, l) => (!l ? "—" : l.kind === "robot" ? t("loc.robot", { robot: robotLabel(l.robot) })
  : l.kind === "unknown" ? t("loc.unknown") : `${l.station}${l.erp_location ? ` · ${l.erp_location}` : ""}`);

export default function OrderDetail({ id, onClose, onChanged }) {
  const { t, lang } = useI18n();
  const { run, busy } = useAction();
  const [order, setOrder] = useState(null);
  const [events, setEvents] = useState([]);
  const [ask, setAsk] = useState(false);
  const load = useCallback(async () => {
    const [o, tl] = await Promise.all([api.get(`/orders/${encodeURIComponent(id)}`),
                                       api.get(`/orders/${encodeURIComponent(id)}/timeline`)]);
    setOrder(o);
    setEvents(tl.items || []);
  }, [id]);
  useEffect(() => {
    load().catch(() => setOrder(false));
    const iv = setInterval(() => load().catch(() => {}), 5000);
    return () => clearInterval(iv);
  }, [load]);
  const cancel = () => run(() => api.del(`/orders/${encodeURIComponent(id)}`),
    (o) => t(o.state === "cancelling" ? "orders.cancelling_toast" : "orders.cancelled_toast", { id }))
    .then(() => { setAsk(false); load(); onChanged && onChanged(); })
    .catch(() => setAsk(false));
  return (
    <Drawer title={t("orders.detail", { id })} onClose={onClose}>
      {order === null && <div className="empty">{t("common.loading")}</div>}
      {order === false && <div className="empty">{t("common.empty")}</div>}
      {order && (
        <>
          <div className="row"><TaskBadge state={order.state} />
            {order.external_ref && <span className="badge b-muted">{order.external_ref}</span>}
            <span className="badge b-info">{t(`src.${order.source}`)}</span>
            <span className="grow" />
            {OPEN.includes(order.state) && order.state !== "cancelling" && (
              <Can role="erp">
                <button className="btn btn-sm btn-danger" onClick={() => setAsk(true)}><Icon name="x" size={16} />{t("orders.cancel")}</button>
              </Can>
            )}
          </div>
          <dl className="kv">
            <dt>{t("orders.route")}</dt><dd>{loc(t, order.pick)} → {loc(t, order.drop)}</dd>
            <dt>{t("orders.robot")}</dt><dd>{order.robot ? robotLabel(order.robot) : "—"}</dd>
            <dt>{t("orders.priority")}</dt><dd className="num">{order.priority}</dd>
            <dt>{t("orders.deadline")}</dt><dd>{fmtDateTime(order.deadline, lang)}</dd>
            <dt>{t("orders.created")}</dt><dd>{fmtDateTime(order.created, lang)}</dd>
            {order.pallet && <><dt>{t("orders.pallet")}</dt>
              <dd>{order.pallet.id}{order.pallet.sku ? ` · ${order.pallet.sku}` : ""}{order.pallet.lot ? ` · ${order.pallet.lot}` : ""}
                {order.pallet.weight_kg != null ? ` · ${order.pallet.weight_kg} kg` : ""}<span className="sub faint"> {loc(t, order.pallet.location)}</span></dd></>}
            {order.failure_code && <><dt>{t("orders.failure")}</dt>
              <dd><span className="badge b-err">{t(`fail.${order.failure_code}`)}</span> <span className="faint mono">{order.failure_code}</span></dd></>}
            {order.message && <><dt>{t("orders.message")}</dt><dd>{order.message}</dd></>}
            {order.metadata && Object.keys(order.metadata).length > 0 && <><dt>{t("orders.metadata")}</dt>
              <dd className="mono">{JSON.stringify(order.metadata)}</dd></>}
          </dl>
          <h3>{t("orders.timeline")}</h3>
          <ol className="timeline" aria-label={t("orders.timeline")}>
            {timelineSteps(order, events).map((s) => (
              <li key={s.type} className={s.status}>
                <div>{t(`ev.${s.type}`)}</div>
                <div className="t">{s.at ? `${fmtTime(s.at, lang)} · ${fmtDateTime(s.at, lang)}` : "…"}</div>
              </li>
            ))}
          </ol>
        </>
      )}
      {ask && order && (
        <ConfirmDialog danger busy={busy} title={t("orders.cancel_title", { id })}
                       body={order.state === "queued" ? t("orders.cancel_queued") : t("orders.cancel_running")}
                       confirmLabel={t("orders.cancel_ok")} onCancel={() => setAsk(false)} onConfirm={cancel} />
      )}
    </Drawer>
  );
}
