import { useMemo, useState } from "react";
import { relocatePallet } from "@/api/generated/movera";
import type { StateAlarm, StateStation } from "@/api/live";
import { useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { DialogActions, Modal } from "@/components/Dialog";
import { robotLabel } from "@/components/Status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Field, FieldGroup, Textarea } from "@/components/ui/form";
import { Chip } from "@/components/ui/toggle";
import { useAction } from "@/components/useAction";
import { cn } from "@/lib/utils";
import FleetMap from "@/map/FleetMap";

// Palet kurtarma: 1) durum (robot hala yuklu mu?)  2) paletin konuldugu istasyon  3) onay -> relocate
export function freeStations(stations?: StateStation[]) {
  return (stations || []).filter((s) => s.type !== "charge" && !s.pallet && !s.reserved_by);
}

export default function RecoveryWizard({ alarm, erpCodes = {}, onClose, onDone }: {
  alarm: StateAlarm; erpCodes?: Record<string, string | null | undefined>; onClose: () => void; onDone?: () => void }) {
  const { t } = useI18n();
  const { state, plans } = useLive();
  const { run, busy } = useAction();
  const [step, setStep] = useState(1);
  const [station, setStation] = useState("");
  const [note, setNote] = useState("");
  const pallet = alarm.pallet_id || "";
  const p = (state?.pallets || []).find((x) => x.id === pallet);
  const robotName = p?.location?.startsWith("robot:") ? p.location.slice(6) : alarm.robot;
  const robot = (state?.robots || []).find((r) => r.name === robotName);
  const stillLoaded = !!(robot && robot.loaded && p?.location === `robot:${robot.name}`);
  const free = freeStations(state?.stations);
  const highlight = useMemo(() => new Set(free.map((s) => s.name)), [free]);
  const vars = { pallet, robot: robotLabel(robotName), station, erp: erpCodes[station] || "—" };
  const submit = () => run(() => relocatePallet(pallet, { station, note }), t("wiz.done", vars))
    .then(() => { onDone?.(); onClose(); }).catch(() => {});
  return (
    <Modal title={t("wiz.title", { pallet })} onClose={onClose} wide>
      <ol className="m-0 flex list-none gap-2 p-0" aria-label="Adımlar">
        {[1, 2, 3].map((n) => (
          <li key={n} className={cn("flex flex-1 items-center gap-2 text-[0.85rem] text-faint", step === n && "text-foreground")}
              aria-current={step === n ? "step" : undefined}>
            <b className={cn("grid size-[26px] place-items-center rounded-full border-2 border-border-strong",
                             step === n && "border-primary bg-primary text-white", step > n && "border-ok bg-ok text-white")}>
              {step > n ? "✓" : n}
            </b>{t(`wiz.s${n}`)}
          </li>
        ))}
      </ol>
      {step === 1 && (
        <div className="flex flex-col gap-2.5">
          {robotName && <p className="m-0">{t("wiz.on_robot", vars)}</p>}
          {!robotName && <p className="m-0">{t("wiz.unknown", vars)}</p>}
          {robotName && (stillLoaded
            ? <Badge tone="warn" role="alert" className="whitespace-normal">{t("wiz.still_loaded", vars)}</Badge>
            : <Badge tone="ok" className="whitespace-normal">{t("wiz.unloaded", vars)}</Badge>)}
        </div>
      )}
      {step === 2 && (
        <div className="flex flex-col gap-2.5">
          <FieldGroup>{t("wiz.pick_station")}
            <div className="flex flex-wrap gap-1.5" role="radiogroup">
              {free.map((s) => (
                <Chip key={s.name} role="radio" aria-checked={station === s.name} aria-pressed={station === s.name}
                      onClick={() => setStation(s.name)}>
                  {s.name}{erpCodes[s.name] ? ` · ${erpCodes[s.name]}` : ""}
                </Chip>
              ))}
            </div>
          </FieldGroup>
          <Card className="overflow-hidden">
            <FleetMap state={state} plans={plans} highlight={highlight} selection={{ drop: station }}
                      onStation={(s) => highlight.has(s.name) && setStation(s.name)} height={300} />
          </Card>
        </div>
      )}
      {step === 3 && (
        <div className="flex flex-col gap-2.5">
          <p className="m-0">{t("wiz.summary", vars)}</p>
          <Field>{t("wiz.note")}
            <Textarea value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
          </Field>
        </div>
      )}
      <DialogActions>
        <Button data-autofocus onClick={step === 1 ? onClose : () => setStep(step - 1)}>
          {step === 1 ? t("common.cancel") : t("common.back")}
        </Button>
        {step < 3 && (
          <Button variant="primary" disabled={(step === 1 && stillLoaded) || (step === 2 && !station)}
                  onClick={() => setStep(step + 1)}>{t("common.next")}</Button>
        )}
        {step === 3 && <Button variant="primary" disabled={busy} onClick={submit}>{t("wiz.submit")}</Button>}
      </DialogActions>
    </Modal>
  );
}
