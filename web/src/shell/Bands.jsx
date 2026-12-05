import React, { useState } from "react";
import { api } from "../app/api.js";
import { Can } from "../app/auth.jsx";
import { fmtTime, useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { ConfirmDialog } from "../components/Dialog.jsx";
import Icon from "../components/Icon.jsx";
import { useAction } from "../components/useAction.js";
import { EstopBand } from "./Estop.jsx";

export function PausedBand() {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState(false);
  if (!state || state.dispatch_enabled !== false) return null;
  const reason = state.dispatch_paused_reason === "restore" ? "paused.restore" : "paused.operator";
  return (
    <div className="band band-paused" role="status">
      <Icon name="pause" size={22} />
      <span className="grow">{t(reason)}</span>
      <Can role="operator">
        <button className="btn btn-warn btn-sm" disabled={stale} onClick={() => setAsk(true)}>
          <Icon name="play" size={16} />{t("paused.start")}
        </button>
      </Can>
      {ask && (
        <ConfirmDialog title={t("paused.confirm_title")} body={t("paused.confirm_body")} busy={busy}
                       confirmLabel={t("paused.start")} onCancel={() => setAsk(false)}
                       onConfirm={() => run(() => api.post("/admin/dispatch", { on: true }), t("common.done"))
                         .finally(() => setAsk(false))} />
      )}
    </div>
  );
}

export function StaleBand() {
  const { t, lang } = useI18n();
  const { stale, lastUpdate } = useLive();
  if (!stale) return null;
  return (
    <div className="band band-stale" role="alert">
      <Icon name="clock" size={22} />
      <span>{t("stale.band", { time: lastUpdate ? fmtTime(lastUpdate, lang) : t("stale.never") })}</span>
    </div>
  );
}

export default function Bands() {
  return (
    <div className="bands">
      <EstopBand />
      <StaleBand />
      <PausedBand />
    </div>
  );
}
