import { useState } from "react";
import { setDispatch } from "@/api/generated/movera";
import { Can } from "@/app/auth";
import { fmtTime, useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { ConfirmDialog } from "@/components/Dialog";
import Icon from "@/components/Icon";
import { Button } from "@/components/ui/button";
import { useAction } from "@/components/useAction";
import { EstopBand } from "./Estop";

const band = "flex flex-wrap items-center gap-3 px-[18px] py-2.5 font-semibold";

export function PausedBand() {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState(false);
  if (!state || state.dispatch_enabled !== false) return null;
  const reason = state.dispatch_paused_reason === "restore" ? "paused.restore" : "paused.operator";
  return (
    <div className={`${band} border-b border-warn bg-[color-mix(in_srgb,var(--warn)_22%,var(--surface))]`} role="status">
      <Icon name="pause" size={22} />
      <span className="flex-1">{t(reason)}</span>
      <Can role="operator">
        <Button variant="warn" size="sm" disabled={stale} onClick={() => setAsk(true)}>
          <Icon name="play" size={16} />{t("paused.start")}
        </Button>
      </Can>
      {ask && (
        <ConfirmDialog title={t("paused.confirm_title")} body={t("paused.confirm_body")} busy={busy}
                       confirmLabel={t("paused.start")} onCancel={() => setAsk(false)}
                       onConfirm={() => run(() => setDispatch({ on: true }), t("common.done")).catch(() => {})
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
    <div className={`${band} border-b border-border-strong bg-[color-mix(in_srgb,var(--text-faint)_25%,var(--surface))]`} role="alert">
      <Icon name="clock" size={22} />
      <span>{t("stale.band", { time: lastUpdate ? fmtTime(lastUpdate, lang) : t("stale.never") })}</span>
    </div>
  );
}

export default function Bands() {
  return (
    <div className="flex flex-col">
      <EstopBand />
      <StaleBand />
      <PausedBand />
    </div>
  );
}
