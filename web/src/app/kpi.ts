import type { FleetState, StateStation } from "@/api/live";

// Genel bakis KPI'lari (saf fonksiyonlar, testli). Gorev zamanlari (created_at/finished_at) duvar saati (s).
export const OPEN = ["queued", "assigned", "running", "cancelling"];

export function kpis(state: FleetState | null | undefined, nowMs: number) {
  const tasks = (state?.tasks || []).filter((t) => t.kind === "transport");
  const robots = state?.robots || [];
  const online = robots.filter((r) => r.state !== "offline" && r.state !== "reserve");
  const busy = online.filter((r) => r.state === "busy" || r.task_id);
  const hourAgo = nowMs / 1000 - 3600;
  const alarms = (state?.alarms || []).filter((a) => a.resolved == null);
  return {
    activeOrders: tasks.filter((t) => OPEN.includes(t.state)).length,
    palletsHour: tasks.filter((t) => t.state === "done" && (t.finished_at || 0) >= hourAgo).length,
    utilization: online.length ? busy.length / online.length : 0,
    openAlarms: alarms.length,
    alarmLevel: alarms.some((a) => a.level === "error") ? "error" : alarms.length ? "warn" : null,
  };
}

export const stationOptions = (stations?: StateStation[]) => (stations || []).filter((s) => s.type !== "charge");
