import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { getListAlarmsQueryKey, getListStationsQueryKey, listAlarms, listStations, resolveAlarm } from "@/api/generated/movera";
import type { StateAlarm } from "@/api/live";
import { Can, useAuth } from "@/app/auth";
import { ago, fmtDateTime, useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { DialogActions, Modal } from "@/components/Dialog";
import Icon from "@/components/Icon";
import { PageHead } from "@/components/Page";
import { LevelBadge, robotLabel } from "@/components/Status";
import { Badge, badgeVariants } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, Empty } from "@/components/ui/card";
import { Field, Textarea } from "@/components/ui/form";
import { Segmented, SegmentedItem } from "@/components/ui/toggle";
import { useAction } from "@/components/useAction";
import { cn } from "@/lib/utils";
import RecoveryWizard from "./RecoveryWizard";

const RECOVERABLE = ["pallet_recovery", "pallet_unknown"];
const sortAlarms = (list: StateAlarm[]) => [...list].sort((a, b) => (a.level === "error" ? 0 : 1) - (b.level === "error" ? 0 : 1)
  || (b.created_at || 0) - (a.created_at || 0));

function AlarmItem({ a, onResolve, onRecover, resolved }: { a: StateAlarm; onResolve?: (a: StateAlarm) => void;
  onRecover?: (a: StateAlarm) => void; resolved?: boolean }) {
  const { t, lang } = useI18n();
  const { now } = useLive();
  const when = typeof a.created_at === "number" ? a.created_at * 1000 : a.created || null;
  const resolvedAt = typeof a.resolved === "string" ? a.resolved : a.resolved_at ? a.resolved_at * 1000 : null;
  return (
    <div className="flex items-start gap-3 border-b p-3.5 last:border-b-0">
      <div className={cn("grid size-9 flex-none place-items-center rounded-[9px]",
                         a.level === "error" ? "bg-[color-mix(in_srgb,var(--err)_18%,transparent)] text-err"
                           : "bg-[color-mix(in_srgb,var(--warn)_18%,transparent)] text-warn")}>
        <Icon name={a.level === "error" ? "err" : "warn"} />
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2"><b>{t(`alarm.${a.kind}`)}</b><LevelBadge level={a.level} />
          <span className="text-faint">{when ? ago(t, when, now) : ""}</span></div>
        <div className="text-muted-foreground">{a.message}</div>
        <div className="flex flex-wrap items-center gap-2">
          {a.robot && <Badge tone="muted"><Icon name="robot" size={14} />{robotLabel(a.robot)}</Badge>}
          {a.pallet_id && <Badge tone="muted"><Icon name="pallet" size={14} />{a.pallet_id}</Badge>}
          {a.task_id && <a className={badgeVariants({ tone: "info" })} href={`#/orders/${a.task_id}`}>{a.task_id}</a>}
        </div>
        {resolved && <div className="text-faint">{a.resolution} · {t("alarms.by", { who: a.by || "—", when: fmtDateTime(resolvedAt, lang) })}</div>}
      </div>
      {!resolved && (
        <Can role="operator">
          <div className="flex flex-wrap items-center gap-2">
            {RECOVERABLE.includes(a.kind || "") && a.pallet_id && (
              <Button size="sm" variant="primary" onClick={() => onRecover?.(a)}><Icon name="pallet" size={16} />{t("alarms.recover")}</Button>
            )}
            <Button size="sm" onClick={() => onResolve?.(a)}><Icon name="check" size={16} />{t("alarms.resolve")}</Button>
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
  const [tab, setTab] = useState<"open" | "resolved">("open");
  const [resolving, setResolving] = useState<StateAlarm | null>(null);
  const [note, setNote] = useState("");
  const [wizard, setWizard] = useState<StateAlarm | null>(null);
  const history = useQuery({
    queryKey: getListAlarmsQueryKey({ state: "resolved" }),
    queryFn: ({ signal }) => listAlarms({ state: "resolved" }, { signal }),
    enabled: tab === "resolved" && can("operator"),
    select: (r) => [...r.items].reverse() as StateAlarm[],
  });
  const codes = useQuery({
    queryKey: getListStationsQueryKey(),
    queryFn: ({ signal }) => listStations({ signal }),
    select: (r) => Object.fromEntries(r.items.map((s) => [s.name, s.erp_location])),
  });
  const open = sortAlarms((state?.alarms || []).filter((a) => a.resolved == null));
  const resolve = () => {
    if (!resolving) return;
    run(() => resolveAlarm(String(resolving.id), { resolution: note }), t("common.done")).catch(() => {})
      .finally(() => { setResolving(null); setNote(""); });
  };
  return (
    <>
      <PageHead><h1>{t("alarms.title")}</h1></PageHead>
      <Segmented role="tablist">
        <SegmentedItem role="tab" aria-selected={tab === "open"} aria-pressed={tab === "open"} onClick={() => setTab("open")}>
          {t("alarms.open")} ({open.length})</SegmentedItem>
        {can("operator") && (
          <SegmentedItem role="tab" aria-selected={tab === "resolved"} aria-pressed={tab === "resolved"}
                         onClick={() => setTab("resolved")}>{t("alarms.resolved")}</SegmentedItem>
        )}
      </Segmented>
      <Card>
        {tab === "open" && (open.length ? open.map((a) => (
          <AlarmItem key={a.id} a={a} onResolve={setResolving} onRecover={setWizard} />
        )) : <Empty><Icon name="check" size={28} className="mx-auto" /><div>{t("alarms.none")}</div></Empty>)}
        {tab === "resolved" && (history.data?.length ? history.data.map((a) => <AlarmItem key={a.id} a={a} resolved />)
          : <Empty>{t("common.empty")}</Empty>)}
      </Card>
      {resolving && (
        <Modal title={t("alarms.resolve_title")} onClose={() => setResolving(null)}>
          <p className="m-0 text-muted-foreground">{resolving.message}</p>
          <Field>{t("alarms.resolution")}
            <Textarea value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
          </Field>
          <DialogActions>
            <Button data-autofocus onClick={() => setResolving(null)}>{t("common.cancel")}</Button>
            <Button variant="primary" disabled={busy} onClick={resolve}>{t("alarms.resolve")}</Button>
          </DialogActions>
        </Modal>
      )}
      {wizard && <RecoveryWizard alarm={wizard} erpCodes={codes.data || {}} onClose={() => setWizard(null)} />}
    </>
  );
}
