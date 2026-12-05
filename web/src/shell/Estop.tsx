import { useState } from "react";
import type { FleetState } from "@/api/live";
import { setEstop } from "@/api/generated/movera";
import { Can } from "@/app/auth";
import { useT } from "@/app/i18n";
import { useLive } from "@/app/live";
import { ConfirmDialog } from "@/components/Dialog";
import Icon from "@/components/Icon";
import { robotLabel } from "@/components/Status";
import { Button } from "@/components/ui/button";
import { useAction } from "@/components/useAction";
import { cn } from "@/lib/utils";

export const stoppedRobots = (state?: FleetState | null) => (state?.robots || []).filter((r) => r.estop).map((r) => r.name);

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
      <button className={cn("estop-btn inline-flex min-h-14 items-center gap-2.5 rounded-xl border-[3px] border-[#ff8a8a] px-[22px] font-extrabold tracking-wide text-white hover:brightness-110",
                            allStopped && "active")}
              onClick={() => setAsk(true)} aria-label={on ? t("estop.button") : t("estop.release_all")}>
        <Icon name="stop" size={24} />{on ? t("estop.button") : t("estop.release_all")}
      </button>
      {ask && (
        <ConfirmDialog danger={on} busy={busy}
                       title={on ? t("estop.confirm_title") : t("estop.release_title")}
                       body={on ? t("estop.confirm_body") : t("estop.release_body")}
                       confirmLabel={on ? t("estop.confirm_ok") : t("estop.release_ok")}
                       onCancel={() => setAsk(false)}
                       onConfirm={() => run(() => setEstop({ robot: "all", on })).catch(() => {}).finally(() => setAsk(false))} />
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
    <div className="band-estop flex flex-wrap items-center gap-3 px-[18px] py-2.5 font-semibold" role="alert">
      <Icon name="stop" size={22} />
      <span className="flex-1">{t("estop.band", { robots: stopped.map(robotLabel).join(", ") })}</span>
      <Can role="operator">
        <Button variant="light" size="sm" onClick={() => setAsk(true)}>{t("estop.release_all")}</Button>
      </Can>
      {ask && (
        <ConfirmDialog title={t("estop.release_title")} body={t("estop.release_body")} busy={busy}
                       confirmLabel={t("estop.release_ok")} onCancel={() => setAsk(false)}
                       onConfirm={() => run(() => setEstop({ robot: "all", on: false })).catch(() => {}).finally(() => setAsk(false))} />
      )}
    </div>
  );
}
