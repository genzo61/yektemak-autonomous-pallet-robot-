import React, { useEffect, useState } from "react";
import { api } from "../app/api.js";
import { useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { robotLabel } from "./Status.jsx";
import { useAction } from "./useAction.js";

// Elle siparis (operator+). Kodlu API reddi ilgili alanin altinda gosterilir.
export default function NewOrderForm({ initial = {}, onCreated, onCancel }) {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run, busy, errorText } = useAction();
  const [f, setF] = useState({ pick: "", drop: "", robot: "", priority: 5, deadline: "", weight: "", ...initial });
  const [err, setErr] = useState(null);
  useEffect(() => { setF((x) => ({ ...x, ...initial })); }, [initial.pick, initial.drop]);   // eslint-disable-line
  const stations = (state?.stations || []).filter((s) => s.type !== "charge");
  const tag = (s) => (s.reserved_by ? t("new.reserved") : s.pallet ? t("new.full") : t("new.free"));
  const submit = async (e) => {
    e.preventDefault();
    setErr(null);
    const body = { pick: f.pick, drop: f.drop, priority: Number(f.priority) };
    if (f.robot) body.robot = f.robot;
    if (f.deadline) body.deadline = new Date(f.deadline).toISOString();
    if (f.weight) body.pallet = { weight_kg: Number(f.weight) };
    try {
      const o = await run(() => api.post("/operator/orders", body), (o) => t("new.created", { id: o.id }));
      onCreated && onCreated(o);
    } catch (ex) {
      setErr({ field: ex.field || null, text: errorText(ex) });
    }
  };
  const fieldErr = (name) => err && (err.field === name || (name === "pallet.weight_kg" && err.field?.startsWith("pallet")))
    ? <span className="err" role="alert">{err.text}</span> : null;
  return (
    <form className="stack" onSubmit={submit} aria-label={t("new.title")}>
      <p className="muted" style={{ margin: 0 }}>{t("new.hint")}</p>
      <div className="form-grid">
        <label className="field">{t("new.pick")}
          <select required value={f.pick} onChange={(e) => setF({ ...f, pick: e.target.value })}>
            <option value="">{t("new.choose")}</option>
            {stations.map((s) => <option key={s.name} value={s.name} disabled={!s.pallet || !!s.reserved_by}>{s.name} · {tag(s)}</option>)}
          </select>
          {fieldErr("pick")}
        </label>
        <label className="field">{t("new.drop")}
          <select required value={f.drop} onChange={(e) => setF({ ...f, drop: e.target.value })}>
            <option value="">{t("new.choose")}</option>
            {stations.map((s) => <option key={s.name} value={s.name} disabled={!!s.pallet || !!s.reserved_by}>{s.name} · {tag(s)}</option>)}
          </select>
          {fieldErr("drop")}
        </label>
        <label className="field">{t("new.robot")}
          <select value={f.robot} onChange={(e) => setF({ ...f, robot: e.target.value })}>
            <option value="">{t("new.robot_auto")}</option>
            {(state?.robots || []).map((r) => <option key={r.name} value={r.name}>{robotLabel(r.name)}</option>)}
          </select>
          {fieldErr("robot")}
        </label>
        <label className="field">{t("new.priority")}
          <input type="number" min={0} max={9} value={f.priority} onChange={(e) => setF({ ...f, priority: e.target.value })} />
          {fieldErr("priority")}
        </label>
        <label className="field">{t("new.deadline")}
          <input type="datetime-local" value={f.deadline} onChange={(e) => setF({ ...f, deadline: e.target.value })} />
          {fieldErr("deadline")}
        </label>
        <label className="field">{t("new.weight")}
          <input type="number" min={0} step="1" value={f.weight} onChange={(e) => setF({ ...f, weight: e.target.value })} />
          {fieldErr("pallet.weight_kg")}
        </label>
      </div>
      {err && !err.field && <span className="badge b-err" role="alert">{err.text}</span>}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        {onCancel && <button type="button" className="btn" onClick={onCancel}>{t("common.cancel")}</button>}
        <button className="btn btn-primary" disabled={busy || stale || !f.pick || !f.drop}>{t("new.submit")}</button>
      </div>
    </form>
  );
}
