import { useMemo, useState } from "react";
import { setAuto, simCommand } from "@/api/generated/movera";
import type { SimCommand } from "@/api/generated/model";
import type { StateStation } from "@/api/live";
import { Can, useAuth } from "@/app/auth";
import { fmtTime, useI18n } from "@/app/i18n";
import { kpis } from "@/app/kpi";
import { useLive } from "@/app/live";
import { Drawer } from "@/components/Dialog";
import Icon from "@/components/Icon";
import NewOrderForm from "@/components/NewOrderForm";
import { Grow, Kpi, KpiRow, PageHead, Split } from "@/components/Page";
import RobotCard from "@/components/RobotCard";
import { robotColor } from "@/components/Status";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Empty } from "@/components/ui/card";
import { Checkbox, NativeSelect } from "@/components/ui/form";
import { useAction } from "@/components/useAction";
import { cn } from "@/lib/utils";
import FleetMap, { MapLegend, type Selection } from "@/map/FleetMap";

export function Kpis() {
  const { t } = useI18n();
  const { state, now } = useLive();
  const k = kpis(state, now);
  return (
    <KpiRow aria-label="KPI">
      <Kpi icon={<Icon name="orders" size={22} />} value={k.activeOrders} label={t("kpi.active_orders")} />
      <Kpi icon={<Icon name="pallet" size={22} />} value={k.palletsHour} label={t("kpi.pallets_hour")} />
      <Kpi icon={<Icon name="robot" size={22} />} value={`%${Math.round(k.utilization * 100)}`} label={t("kpi.utilization")} />
      <Kpi icon={<Icon name={k.alarmLevel === "error" ? "err" : "alarm"} size={22} />} value={k.openAlarms}
           label={t("kpi.open_alarms")} alert={k.openAlarms > 0} />
    </KpiRow>
  );
}

function SimControls() {
  const { t } = useI18n();
  const { state, stale } = useLive();
  const { run } = useAction();
  if (!state || (!state.has_gnss && state.scenario !== "port")) return null;
  const env = (b: SimCommand) => run(() => simCommand("environment", b), t("common.done")).catch(() => {});
  return (
    <Can role="operator">
      <Card>
        <CardHeader><CardTitle>{t("overview.sim")}</CardTitle></CardHeader>
        <CardContent className="flex flex-wrap items-center gap-2">
          {state.has_gnss && (
            <Button size="sm" variant={state.base_down ? "warn" : "default"} disabled={stale}
                    onClick={() => run(() => simCommand("base_station", { down: !state.base_down }), t("common.done")).catch(() => {})}>
              <Icon name="satellite" size={16} />{state.base_down ? t("overview.base_off") : t("overview.base_on")}
            </Button>
          )}
          {state.scenario === "port" && (
            <>
              <label className="flex items-center gap-2 text-muted-foreground">{t("overview.weather")}
                <NativeSelect value={state.environment?.weather || "clear"} disabled={stale}
                              onChange={(e) => env({ weather: e.target.value as SimCommand["weather"] })}>
                  <option value="clear">{t("overview.clear")}</option><option value="rain">{t("overview.rain")}</option>
                  <option value="fog">{t("overview.fog")}</option>
                </NativeSelect>
              </label>
              <Button size="sm" disabled={stale} onClick={() => env({ obstacle: "spawn", x: 2.5, y: 10.0 })}>{t("overview.obstacle")}</Button>
              <Button size="sm" disabled={stale} onClick={() => env({ obstacle: "remove" })}>{t("overview.obstacle_remove")}</Button>
              <Button size="sm" disabled={stale} onClick={() => env({ actors: !state.environment?.actors })}>
                {state.environment?.actors ? t("overview.actors_on") : t("overview.actors_off")}
              </Button>
            </>
          )}
        </CardContent>
      </Card>
    </Can>
  );
}

const LV_COLOR: Record<string, string> = { warn: "text-warn", error: "text-err", info: "text-faint" };

function Events() {
  const { t, lang } = useI18n();
  const { state, now } = useLive();
  const evs = [...(state?.events || [])].reverse().slice(0, 10);
  const base = state?.t;
  return (
    <Card>
      <CardHeader><CardTitle>{t("overview.events")}</CardTitle></CardHeader>
      {evs.length ? (
        <ul className="m-0 flex list-none flex-col p-0">
          {evs.map((e, i) => (
            <li key={i} className="flex items-start gap-2.5 border-b px-3.5 py-2 text-[0.88rem] last:border-b-0">
              <time className="num min-w-16 flex-none text-faint">{base != null ? fmtTime(now - (base - e.t) * 1000, lang) : ""}</time>
              <span className={cn("mt-0.5 flex-none", LV_COLOR[e.level])}>
                <Icon name={e.level === "error" ? "err" : e.level === "warn" ? "warn" : "info"} size={16} />
              </span>
              {e.robot && <i aria-hidden="true" className="mt-1.5 size-2 flex-none rounded-[2px]" style={{ background: robotColor(e.robot) }} />}
              <span>{e.text}</span>
            </li>
          ))}
        </ul>
      ) : <Empty>{t("common.empty")}</Empty>}
    </Card>
  );
}

function Summaries() {
  const { t } = useI18n();
  const { metrics, lightStatus } = useLive();
  if (!metrics && !lightStatus) return null;
  return (
    <Card>
      <CardContent className="flex flex-col gap-2.5">
        {metrics && (
          <div><h3>{t("overview.metrics")}</h3>
            <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
              <b className="num">{metrics.completed}</b> {t("overview.completed")} ·
              <b className="num">{metrics.mean_mission_s}s</b> {t("overview.mean_mission")} ·
              <b className="num">{Object.values(metrics.distance_m || {}).reduce((a, b) => a + b, 0).toFixed(1)} m</b> {t("overview.distance")}
            </div>
          </div>
        )}
        {lightStatus && (
          <div><h3>{t("overview.light")}</h3>
            <div className="flex flex-wrap items-center gap-2 text-muted-foreground">
              <b className="num">{lightStatus.active?.length || 0}</b> {t("overview.active")} ·
              <b className="num">{lightStatus.charging?.length || 0}</b> {t("overview.charging")} ·
              <b className="num">{lightStatus.charge_queue?.length || 0}</b> {t("overview.charge_queue")}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default function Overview() {
  const { t } = useI18n();
  const { can } = useAuth();
  const { state, plans, perception, stale } = useLive();
  const { run } = useAction();
  const [robot, setRobot] = useState<string | null>(null);
  const [sel, setSel] = useState<Selection>({});
  const [orderOpen, setOrderOpen] = useState(false);
  const tasks = useMemo(() => Object.fromEntries((state?.tasks || []).map((x) => [x.id, x])), [state?.tasks]);
  const r = (state?.robots || []).find((x) => x.name === robot);
  const onStation = can("operator") && !stale ? (s: StateStation) => {
    if (s.reserved_by) return;
    const next = s.pallet ? { pick: s.name, drop: sel.drop } : { ...sel, drop: s.name };
    setSel(next);
    if (next.pick && next.drop) setOrderOpen(true);
  } : null;
  const closeOrder = () => {
    setOrderOpen(false);
    setSel({});
  };
  return (
    <>
      <PageHead>
        <h1>{t("nav.overview")}</h1>
        <Grow />
        <Can role="operator">
          <label className="inline-flex min-h-touch cursor-pointer items-center gap-2.5">
            <Checkbox checked={!!state?.auto} disabled={!state || stale || state.mode !== "manual"}
                      onChange={(e) => run(() => setAuto({ on: e.target.checked }), t("common.done")).catch(() => {})} />
            {t("overview.auto")}
          </label>
          <Button variant="primary" disabled={stale} onClick={() => setOrderOpen(true)}><Icon name="plus" />{t("orders.new")}</Button>
        </Can>
      </PageHead>
      <Kpis />
      <Split>
        <Card className="relative overflow-hidden">
          <CardHeader><CardTitle>{t("overview.map")}</CardTitle></CardHeader>
          <FleetMap state={state} plans={plans} selection={sel} onStation={onStation} selectedRobot={robot}
                    onRobot={(n) => setRobot(n === robot ? null : n)} />
          <MapLegend />
        </Card>
        <div className="flex flex-col gap-2.5">
          {r ? (
            <RobotCard r={r} i={(state?.robots || []).indexOf(r)} task={r.task_id ? tasks[r.task_id] : undefined}
                       hold={state?.holds?.[r.name]} tags={perception?.detections?.[r.name]} selected />
          ) : <Card><Empty>{t("overview.select_robot")}</Empty></Card>}
          <Events />
          <SimControls />
          <Summaries />
        </div>
      </Split>
      {orderOpen && (
        <Drawer title={t("new.title")} onClose={closeOrder}>
          <NewOrderForm initial={sel} onCreated={closeOrder} onCancel={closeOrder} />
        </Drawer>
      )}
    </>
  );
}
