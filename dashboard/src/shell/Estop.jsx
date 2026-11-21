import React, { useState } from "react";
import { api } from "../app/api.js";
import { Can } from "../app/auth.jsx";
import { useT } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { ConfirmDialog } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import { robotLabel } from "../components/Status.jsx";
import { useAction } from "../components/useAction.js";

export const stoppedRobots = (state) => (state?.robots || []).filter((r) => r.estop).map((r) => r.name);

// GENEL ACIL STOP: her ekranda gorunur, onay ister. Veri bayat olsa da calisir (API uzerinden).
export function EstopButton() {
  const t = useT();
  const { state } = useLive();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState(false);
  const active = stoppedRobots(state).length > 0;
  const allStopped = active && stoppedRobots(state).length === (state?.robots || []).length;
  const on = !allStopped;
  return (
    <Can role="operator">
      <button className={`estop-btn${allStopped ? " active" : ""}`} onClick={() => setAsk(true)}
              aria-label={on ? t("estop.button") : t("estop.release_all")}>
        <Icon name="stop" size={24} />{on ? t("estop.button") : t("estop.release_all")}
      </button>
      {ask && (
        <ConfirmDialog danger={on} busy={busy}
                       title={on ? t("estop.confirm_title") : t("estop.release_title")}
                       body={on ? t("estop.confirm_body") : t("estop.release_body")}
                       confirmLabel={on ? t("estop.confirm_ok") : t("estop.release_ok")}
                       onCancel={() => setAsk(false)}
                       onConfirm={() => run(() => api.post("/estop", { robot: "all", on })).finally(() => setAsk(false))} />
      )}
    </Can>
  );
}

export function EstopBand() {
  const t = useT();
  const { state } = useLive();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState(false);
  const stopped = stoppedRobots(state);
  if (!stopped.length) return null;
  return (
    <div className="band band-estop" role="alert">
      <Icon name="stop" size={22} />
      <span className="grow">{t("estop.band", { robots: stopped.map(robotLabel).join(", ") })}</span>
      <Can role="operator">
        <button className="btn btn-light btn-sm" onClick={() => setAsk(true)}>{t("estop.release_all")}</button>
      </Can>
      {ask && (
        <ConfirmDialog title={t("estop.release_title")} body={t("estop.release_body")} busy={busy}
                       confirmLabel={t("estop.release_ok")} onCancel={() => setAsk(false)}
                       onConfirm={() => run(() => api.post("/estop", { robot: "all", on: false })).finally(() => setAsk(false))} />
      )}
    </div>
  );
}
