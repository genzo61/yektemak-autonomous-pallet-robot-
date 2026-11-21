import React, { useState } from "react";
import { api } from "../app/api.js";
import { Can } from "../app/auth.jsx";
import { useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { ConfirmDialog, Modal } from "./Dialog.jsx";
import Icon from "./Icon.jsx";
import { Battery, RobotStateBadge, robotColor, robotLabel } from "./Status.jsx";
import { useAction } from "./useAction.js";

const dist = (v) => (v == null ? null : v < 0.1 ? `${(v * 100).toFixed(1)} cm` : `${v.toFixed(2)} m`);

function Rtk({ g }) {
  const { t } = useI18n();
  if (!g) return null;
  const cls = { FIX: "b-ok", FLOAT: "b-warn", SINGLE: "b-err", NONE: "b-err" }[g.mode] || "b-muted";
  return (
    <span className={`badge ${cls}`} title="RTK-GNSS">
      <Icon name="satellite" size={14} />{t(`rtk.${g.mode}`)} · {g.sigma != null ? `±${dist(g.sigma)}` : t("rtk.nopos")}
      · {t("rtk.sats", { n: g.sats })}{g.zone ? ` · ${g.zone}` : ""}
    </span>
  );
}

function Autopilot({ a }) {
  const { t } = useI18n();
  if (!a) return null;
  const ok = a.connected && a.armed && a.ekf_ok && a.fence;
  return (
    <span className={`badge ${ok ? "b-ok" : "b-warn"}`} title="ArduPilot">
      <Icon name="chip" size={14} />{t("ap.label", { mode: a.mode || "—" })} ·
      {" "}{a.connected ? (a.armed ? t("ap.arm") : t("ap.disarm")) : t("ap.noconn")} ·
      {" "}{a.ekf_ok ? t("ap.ekf_ok") : t("ap.ekf_wait")} ·
      {" "}{a.pos_err == null ? t("ap.pos_wait") : t("ap.pos", { v: dist(a.pos_err) })}
    </span>
  );
}

export default function RobotCard({ r, i = 0, task, hold, tags, policy, compact, selected, onSelect }) {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState(null);       // "estop" | "goto"
  const [target, setTarget] = useState("");
  const stations = (state?.stations || []).filter((s) => !s.pallet || s.type === "charge");
  const label = robotLabel(r.name);
  return (
    <section className={`robot-card${selected ? " selected" : ""}`} style={{ "--rc": robotColor(r.name, i) }}
             aria-label={label} onClick={onSelect}>
      <header>
        <h3><span className="swatch" aria-hidden="true" />{label}</h3>
        <RobotStateBadge robot={r} hold={hold} />
      </header>
      <p className="step" style={{ margin: 0 }}>{r.state === "offline" ? t("robot.no_news") : r.step || "—"}</p>
      <Battery value={r.battery} />
      {!compact && (r.gnss || r.autopilot) && <div className="subsys"><Rtk g={r.gnss} /><Autopilot a={r.autopilot} /></div>}
      <dl>
        <div><dt>{t("robot.task")}</dt><dd>{task ? `${task.id} · ${task.kind === "transport" ? `${task.pick} → ${task.drop}` : task.target}` : t("common.none")}</dd></div>
        <div><dt>{t("robot.load")}</dt><dd>{r.loaded ? <span className="badge b-warn"><Icon name="pallet" size={14} />{r.pallet || t("robot.pallet")}</span> : t("robot.empty")}</dd></div>
        {!compact && <div><dt>{t("robot.done")}</dt><dd className="num">{r.tasks_done ?? 0}</dd></div>}
        {!compact && <div><dt>{t("robot.payload")}</dt><dd className="num">{r.payload_kg ? `${r.payload_kg} kg` : "—"}</dd></div>}
        {!compact && <div><dt>{t("robot.last_seen")}</dt>
          <dd>{r.last_seen && state?.t ? t("common.seconds_ago", { n: Math.max(0, Math.round(state.t - r.last_seen)) }) : "—"}</dd></div>}
        {!compact && policy && <div><dt>{t("robot.policy")}</dt><dd>{policy}</dd></div>}
      </dl>
      {tags?.length > 0 && <small className="muted">{t("robot.camera")}: {tags.map((d) => `${d.id} (${d.range} m)`).join(", ")}</small>}
      <Can role="operator">
        <div className="row" onClick={(e) => e.stopPropagation()}>
          <button className={`btn btn-sm ${r.estop ? "" : "btn-danger"}`} onClick={() => setAsk("estop")}>
            <Icon name={r.estop ? "play" : "stop"} size={16} />{r.estop ? t("robot.release") : t("robot.stop")}
          </button>
          <button className="btn btn-sm" disabled={stale || r.state !== "idle" || r.estop}
                  onClick={() => run(() => api.post(`/robots/${r.name}/goto`, {}), t("common.done"))}>
            <Icon name="bolt" size={16} />{t("robot.charge")}
          </button>
          {!compact && (
            <button className="btn btn-sm btn-ghost" disabled={stale || r.state !== "idle" || r.estop} onClick={() => setAsk("goto")}>
              <Icon name="route" size={16} />{t("robot.goto")}
            </button>
          )}
        </div>
      </Can>
      {ask === "estop" && (
        <ConfirmDialog danger={!r.estop} busy={busy}
                       title={r.estop ? t("estop.robot_release_title", { robot: label }) : t("estop.robot_title", { robot: label })}
                       body={r.estop ? t("estop.release_body") : null}
                       confirmLabel={r.estop ? t("estop.release_ok") : t("robot.stop")} onCancel={() => setAsk(null)}
                       onConfirm={() => run(() => api.post("/estop", { robot: r.name, on: !r.estop })).finally(() => setAsk(null))} />
      )}
      {ask === "goto" && (
        <Modal title={t("robot.goto_title", { robot: label })} onClose={() => setAsk(null)}>
          <label className="field">{t("inv.station")}
            <select value={target} onChange={(e) => setTarget(e.target.value)} data-autofocus>
              <option value="">{t("new.choose")}</option>
              {stations.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
            </select>
          </label>
          <div className="actions">
            <button className="btn" onClick={() => setAsk(null)}>{t("common.cancel")}</button>
            <button className="btn btn-primary" disabled={!target || busy}
                    onClick={() => run(() => api.post(`/robots/${r.name}/goto`, { target }), t("common.done")).finally(() => setAsk(null))}>
              {t("robot.goto")}
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
