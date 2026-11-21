import React, { useMemo, useState } from "react";
import { api } from "../app/api.js";
import { useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { Modal } from "../components/Dialog.jsx";
import { robotLabel } from "../components/Status.jsx";
import { useAction } from "../components/useAction.js";
import FleetMap from "../map/FleetMap.jsx";

// Palet kurtarma: 1) durum (robot hala yuklu mu?)  2) paletin konuldugu istasyon  3) onay -> relocate
export function freeStations(stations) {
  return (stations || []).filter((s) => s.type !== "charge" && !s.pallet && !s.reserved_by);
}

export default function RecoveryWizard({ alarm, erpCodes = {}, onClose, onDone }) {
  const { t } = useI18n();
  const { state, plans } = useLive();
  const { run, busy } = useAction();
  const [step, setStep] = useState(1);
  const [station, setStation] = useState("");
  const [note, setNote] = useState("");
  const pallet = alarm.pallet_id;
  const p = (state?.pallets || []).find((x) => x.id === pallet);
  const robotName = p?.location?.startsWith("robot:") ? p.location.slice(6) : alarm.robot;
  const robot = (state?.robots || []).find((r) => r.name === robotName);
  const stillLoaded = !!(robot && robot.loaded && p?.location === `robot:${robot.name}`);
  const free = freeStations(state?.stations);
  const highlight = useMemo(() => new Set(free.map((s) => s.name)), [free]);
  const vars = { pallet, robot: robotLabel(robotName), station, erp: erpCodes[station] || "—" };
  const submit = () => run(() => api.post(`/pallets/${encodeURIComponent(pallet)}/relocate`, { station, note }),
    t("wiz.done", vars)).then(() => { onDone && onDone(); onClose(); }).catch(() => {});
  return (
    <Modal title={t("wiz.title", { pallet })} onClose={onClose} wide labelledBy="wiz-title">
      <ol className="steps" aria-label="Adımlar">
        {[1, 2, 3].map((n) => (
          <li key={n} className={step === n ? "on" : step > n ? "done" : ""} aria-current={step === n ? "step" : undefined}>
            <b>{step > n ? "✓" : n}</b>{t(`wiz.s${n}`)}
          </li>
        ))}
      </ol>
      {step === 1 && (
        <div className="stack">
          {robotName && <p style={{ margin: 0 }}>{t("wiz.on_robot", vars)}</p>}
          {!robotName && <p style={{ margin: 0 }}>{t("wiz.unknown", vars)}</p>}
          {robotName && (stillLoaded
            ? <div className="badge b-warn" role="alert" style={{ whiteSpace: "normal" }}>{t("wiz.still_loaded", vars)}</div>
            : <div className="badge b-ok" style={{ whiteSpace: "normal" }}>{t("wiz.unloaded", vars)}</div>)}
        </div>
      )}
      {step === 2 && (
        <div className="stack">
          <div className="field">{t("wiz.pick_station")}
            <div className="chips" role="radiogroup">
              {free.map((s) => (
                <button key={s.name} className="chip" role="radio" aria-checked={station === s.name}
                        aria-pressed={station === s.name} onClick={() => setStation(s.name)}>
                  {s.name}{erpCodes[s.name] ? ` · ${erpCodes[s.name]}` : ""}
                </button>
              ))}
            </div>
          </div>
          <div className="card" style={{ overflow: "hidden" }}>
            <FleetMap state={state} plans={plans} highlight={highlight} selection={{ drop: station }}
                      onStation={(s) => highlight.has(s.name) && setStation(s.name)} height={300} />
          </div>
        </div>
      )}
      {step === 3 && (
        <div className="stack">
          <p style={{ margin: 0 }}>{t("wiz.summary", vars)}</p>
          <label className="field">{t("wiz.note")}
            <textarea value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
          </label>
        </div>
      )}
      <div className="actions">
        <button className="btn" data-autofocus onClick={step === 1 ? onClose : () => setStep(step - 1)}>
          {step === 1 ? t("common.cancel") : t("common.back")}
        </button>
        {step < 3 && (
          <button className="btn btn-primary" disabled={(step === 1 && stillLoaded) || (step === 2 && !station)}
                  onClick={() => setStep(step + 1)}>{t("common.next")}</button>
        )}
        {step === 3 && <button className="btn btn-primary" disabled={busy} onClick={submit}>{t("wiz.submit")}</button>}
      </div>
    </Modal>
  );
}
