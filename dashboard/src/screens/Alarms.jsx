import React, { useCallback, useEffect, useState } from "react";
import { api } from "../app/api.js";
import { Can, useAuth } from "../app/auth.jsx";
import { ago, fmtDateTime, useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { Modal } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import { LevelBadge, robotLabel } from "../components/Status.jsx";
import { useAction } from "../components/useAction.js";
import RecoveryWizard from "./RecoveryWizard.jsx";

const RECOVERABLE = ["pallet_recovery", "pallet_unknown"];
const sortAlarms = (list) => [...list].sort((a, b) => (a.level === "error" ? 0 : 1) - (b.level === "error" ? 0 : 1)
  || (b.created_at || 0) - (a.created_at || 0));

function AlarmItem({ a, onResolve, onRecover, resolved }) {
  const { t, lang } = useI18n();
  const { now } = useLive();
  const when = typeof a.created_at === "number" ? a.created_at * 1000 : a.created || null;
  return (
    <div className={`alarm-item ${a.level}`}>
      <div className="ico"><Icon name={a.level === "error" ? "err" : "warn"} /></div>
      <div className="body stack" style={{ gap: 4 }}>
        <div className="row"><b>{t(`alarm.${a.kind}`)}</b><LevelBadge level={a.level} />
          <span className="faint">{when ? ago(t, when, now) : ""}</span></div>
        <div className="muted">{a.message}</div>
        <div className="row">
          {a.robot && <span className="badge b-muted"><Icon name="robot" size={14} />{robotLabel(a.robot)}</span>}
          {a.pallet_id && <span className="badge b-muted"><Icon name="pallet" size={14} />{a.pallet_id}</span>}
          {a.task_id && <a className="badge b-info" href={`#/orders/${a.task_id}`}>{a.task_id}</a>}
        </div>
        {resolved && <div className="faint">{a.resolution} · {t("alarms.by", { who: a.by || "—",
          when: fmtDateTime(typeof a.resolved === "string" ? a.resolved : a.resolved_at ? a.resolved_at * 1000 : null, lang) })}</div>}
      </div>
      {!resolved && (
        <Can role="operator">
          <div className="row">
            {RECOVERABLE.includes(a.kind) && a.pallet_id && (
              <button className="btn btn-sm btn-primary" onClick={() => onRecover(a)}><Icon name="pallet" size={16} />{t("alarms.recover")}</button>
            )}
            <button className="btn btn-sm" onClick={() => onResolve(a)}><Icon name="check" size={16} />{t("alarms.resolve")}</button>
          </div>
        </Can>
      )}
    </div>
  );
}

export default function Alarms() {
  const { t } = useI18n();
  const { can } = useAuth();
  const { state } = useLive();
  const { run, busy } = useAction();
  const [tab, setTab] = useState("open");
  const [history, setHistory] = useState([]);
  const [resolving, setResolving] = useState(null);
  const [note, setNote] = useState("");
  const [wizard, setWizard] = useState(null);
  const [codes, setCodes] = useState({});
  const open = sortAlarms((state?.alarms || []).filter((a) => a.resolved == null));
  const loadHistory = useCallback(() => {
    if (can("operator")) api.get("/alarms?state=resolved").then((r) => setHistory(r.items.reverse())).catch(() => {});
  }, [can]);
  useEffect(() => { if (tab === "resolved") loadHistory(); }, [tab, loadHistory]);
  useEffect(() => {
    api.get("/stations").then((r) => setCodes(Object.fromEntries(r.items.map((s) => [s.name, s.erp_location])))).catch(() => {});
  }, []);
  const resolve = () => run(() => api.post(`/alarms/${resolving.id}/resolve`, { resolution: note }), t("common.done"))
    .finally(() => { setResolving(null); setNote(""); });
  return (
    <>
      <div className="page-head"><h1>{t("alarms.title")}</h1></div>
      <div className="seg" role="tablist">
        <button role="tab" aria-selected={tab === "open"} aria-pressed={tab === "open"} onClick={() => setTab("open")}>
          {t("alarms.open")} ({open.length})</button>
        {can("operator") && <button role="tab" aria-selected={tab === "resolved"} aria-pressed={tab === "resolved"}
                                    onClick={() => setTab("resolved")}>{t("alarms.resolved")}</button>}
      </div>
      <section className="card">
        {tab === "open" && (open.length ? open.map((a) => (
          <AlarmItem key={a.id} a={a} onResolve={setResolving} onRecover={setWizard} />
        )) : <div className="empty"><Icon name="check" size={28} /><div>{t("alarms.none")}</div></div>)}
        {tab === "resolved" && (history.length ? history.map((a) => <AlarmItem key={a.id} a={a} resolved />)
          : <div className="empty">{t("common.empty")}</div>)}
      </section>
      {resolving && (
        <Modal title={t("alarms.resolve_title")} onClose={() => setResolving(null)}>
          <p className="muted" style={{ margin: 0 }}>{resolving.message}</p>
          <label className="field">{t("alarms.resolution")}
            <textarea value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="actions">
            <button className="btn" data-autofocus onClick={() => setResolving(null)}>{t("common.cancel")}</button>
            <button className="btn btn-primary" disabled={busy} onClick={resolve}>{t("alarms.resolve")}</button>
          </div>
        </Modal>
      )}
      {wizard && <RecoveryWizard alarm={wizard} erpCodes={codes} onClose={() => setWizard(null)} />}
    </>
  );
}
