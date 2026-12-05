import type { CSSProperties } from "react";
import { useState } from "react";
import { gotoRobot, setEstop } from "@/api/generated/movera";
import type { Autopilot as AutopilotT, Detection, Gnss, StateRobot, StateTask } from "@/api/live";
import { Can } from "@/app/auth";
import { useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { cn } from "@/lib/utils";
import { ConfirmDialog, DialogActions, Modal } from "./Dialog";
import Icon from "./Icon";
import { Battery, RobotStateBadge, robotColor, robotLabel } from "./Status";
import { Badge, type BadgeTone } from "./ui/badge";
import { Button } from "./ui/button";
import { Field, NativeSelect } from "./ui/form";
import { useAction } from "./useAction";

const dist = (v?: number | null) => (v == null ? null : v < 0.1 ? `${(v * 100).toFixed(1)} cm` : `${v.toFixed(2)} m`);

function Rtk({ g }: { g?: Gnss | null }) {
  const { t } = useI18n();
  if (!g) return null;
  const tone = ({ FIX: "ok", FLOAT: "warn", SINGLE: "err", NONE: "err" } as Record<string, BadgeTone>)[g.mode] || "muted";
  return (
    <Badge tone={tone} title="RTK-GNSS">
      <Icon name="satellite" size={14} />{t(`rtk.${g.mode}`)} · {g.sigma != null ? `±${dist(g.sigma)}` : t("rtk.nopos")}
      · {t("rtk.sats", { n: g.sats })}{g.zone ? ` · ${g.zone}` : ""}
    </Badge>
  );
}

function Autopilot({ a }: { a?: AutopilotT | null }) {
  const { t } = useI18n();
  if (!a) return null;
  const ok = a.connected && a.armed && a.ekf_ok && a.fence;
  return (
    <Badge tone={ok ? "ok" : "warn"} title="ArduPilot">
      <Icon name="chip" size={14} />{t("ap.label", { mode: a.mode || "—" })} ·
      {" "}{a.connected ? (a.armed ? t("ap.arm") : t("ap.disarm")) : t("ap.noconn")} ·
      {" "}{a.ekf_ok ? t("ap.ekf_ok") : t("ap.ekf_wait")} ·
      {" "}{a.pos_err == null ? t("ap.pos_wait") : t("ap.pos", { v: dist(a.pos_err) })}
    </Badge>
  );
}

function Row({ label, children, className }: { label: string; children: React.ReactNode; className?: string }) {
  return (
    <div>
      <dt className="text-[0.76rem] text-faint">{label}</dt>
      <dd className={cn("m-0 [overflow-wrap:anywhere]", className)}>{children}</dd>
    </div>
  );
}

export default function RobotCard({ r, i = 0, task, hold, tags, policy, compact, selected, onSelect }: {
  r: StateRobot; i?: number; task?: StateTask; hold?: { by?: string } | null; tags?: Detection[];
  policy?: string | null; compact?: boolean; selected?: boolean; onSelect?: () => void }) {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState<"estop" | "goto" | null>(null);
  const [target, setTarget] = useState("");
  const stations = (state?.stations || []).filter((s) => !s.pallet || s.type === "charge");
  const label = robotLabel(r.name);
  return (
    <section className={cn("flex flex-col gap-2.5 rounded-md border border-t-4 border-t-[var(--rc)] bg-card px-3.5 py-3",
                           selected && "outline-2 outline-primary")}
             style={{ "--rc": robotColor(r.name, i) } as CSSProperties} aria-label={label} onClick={onSelect}>
      <header className="flex items-center gap-2">
        <h3 className="flex flex-1 items-center gap-2 text-base">
          <span className="size-3 rounded-[3px] bg-[var(--rc)]" aria-hidden="true" />{label}
        </h3>
        <RobotStateBadge robot={r} hold={hold} />
      </header>
      <p className="m-0 min-h-[1.3em] text-[0.86rem] text-muted-foreground">
        {r.state === "offline" ? t("robot.no_news") : r.step || "—"}
      </p>
      <Battery value={r.battery} />
      {!compact && (r.gnss || r.autopilot) && <div className="flex flex-wrap gap-1.5"><Rtk g={r.gnss} /><Autopilot a={r.autopilot} /></div>}
      <dl className="m-0 grid grid-cols-2 gap-x-3 gap-y-1.5 text-[0.86rem]">
        <Row label={t("robot.task")}>
          {task ? `${task.id} · ${task.kind === "transport" ? `${task.pick} → ${task.drop}` : task.target}` : t("common.none")}
        </Row>
        <Row label={t("robot.load")}>
          {r.loaded ? <Badge tone="warn"><Icon name="pallet" size={14} />{r.pallet || t("robot.pallet")}</Badge> : t("robot.empty")}
        </Row>
        {!compact && <Row label={t("robot.done")} className="num">{r.tasks_done ?? 0}</Row>}
        {!compact && <Row label={t("robot.payload")} className="num">{r.payload_kg ? `${r.payload_kg} kg` : "—"}</Row>}
        {!compact && (
          <Row label={t("robot.last_seen")}>
            {r.last_seen && state?.t ? t("common.seconds_ago", { n: Math.max(0, Math.round(state.t - r.last_seen)) }) : "—"}
          </Row>
        )}
        {!compact && policy && <Row label={t("robot.policy")}>{policy}</Row>}
      </dl>
      {tags && tags.length > 0 && (
        <small className="text-muted-foreground">{t("robot.camera")}: {tags.map((d) => `${d.id} (${d.range} m)`).join(", ")}</small>
      )}
      <Can role="operator">
        <div className="flex flex-wrap items-center gap-2" onClick={(e) => e.stopPropagation()}>
          <Button size="sm" variant={r.estop ? "default" : "destructive"} onClick={() => setAsk("estop")}>
            <Icon name={r.estop ? "play" : "stop"} size={16} />{r.estop ? t("robot.release") : t("robot.stop")}
          </Button>
          <Button size="sm" disabled={stale || r.state !== "idle" || r.estop}
                  onClick={() => run(() => gotoRobot(r.name, {}), t("common.done")).catch(() => {})}>
            <Icon name="bolt" size={16} />{t("robot.charge")}
          </Button>
          {!compact && (
            <Button size="sm" variant="ghost" disabled={stale || r.state !== "idle" || r.estop} onClick={() => setAsk("goto")}>
              <Icon name="route" size={16} />{t("robot.goto")}
            </Button>
          )}
        </div>
      </Can>
      {ask === "estop" && (
        <ConfirmDialog danger={!r.estop} busy={busy}
                       title={r.estop ? t("estop.robot_release_title", { robot: label }) : t("estop.robot_title", { robot: label })}
                       body={r.estop ? t("estop.release_body") : null}
                       confirmLabel={r.estop ? t("estop.release_ok") : t("robot.stop")} onCancel={() => setAsk(null)}
                       onConfirm={() => run(() => setEstop({ robot: r.name, on: !r.estop })).catch(() => {}).finally(() => setAsk(null))} />
      )}
      {ask === "goto" && (
        <Modal title={t("robot.goto_title", { robot: label })} onClose={() => setAsk(null)}>
          <Field>{t("inv.station")}
            <NativeSelect value={target} onChange={(e) => setTarget(e.target.value)} data-autofocus>
              <option value="">{t("new.choose")}</option>
              {stations.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
            </NativeSelect>
          </Field>
          <DialogActions>
            <Button onClick={() => setAsk(null)}>{t("common.cancel")}</Button>
            <Button variant="primary" disabled={!target || busy}
                    onClick={() => run(() => gotoRobot(r.name, { target }), t("common.done")).catch(() => {}).finally(() => setAsk(null))}>
              {t("robot.goto")}
            </Button>
          </DialogActions>
        </Modal>
      )}
    </section>
  );
}
