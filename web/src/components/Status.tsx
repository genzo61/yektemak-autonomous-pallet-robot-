import type { StateRobot } from "@/api/live";
import { useT } from "@/app/i18n";
import { cn } from "@/lib/utils";
import Icon from "./Icon";
import { Badge, type BadgeTone } from "./ui/badge";

// Durum her zaman ikon + metin + renkle anlatilir (renk tek basina anlam tasimaz).
export const ROBOT_STATE_ICON: Record<string, string> = { busy: "play", idle: "dot", charging: "bolt", estop: "stop",
  error: "x", offline: "x", reserve: "pause" };
export const TASK_BADGE: Record<string, [BadgeTone, string]> = {
  queued: ["muted", "clock"], assigned: ["info", "route"], running: ["busy", "play"], cancelling: ["warn", "pause"],
  done: ["ok", "check"], failed: ["err", "err"], cancelled: ["muted", "x"],
};
const ROBOT_TONES = new Set(["busy", "idle", "charging", "estop", "offline", "error", "reserve"]);

export function RobotStateBadge({ robot, hold }: { robot: StateRobot; hold?: { by?: string } | null }) {
  const t = useT();
  if (hold) {
    return <Badge tone="warn"><Icon name="pause" size={14} />{t("state.hold", { robot: robotLabel(hold.by) })}</Badge>;
  }
  const s = robot.estop ? "estop" : robot.state;
  const tone = (ROBOT_TONES.has(s) ? s : "muted") as BadgeTone;
  return <Badge tone={tone}><Icon name={ROBOT_STATE_ICON[s] || "dot"} size={14} />{t(`state.${s}`)}</Badge>;
}

export function TaskBadge({ state }: { state: string }) {
  const t = useT();
  const [tone, ico] = TASK_BADGE[state] || ["muted", "dot"];
  return <Badge tone={tone}><Icon name={ico} size={14} />{t(`task.${state}`)}</Badge>;
}

export function LevelBadge({ level }: { level: string }) {
  const t = useT();
  const tone: BadgeTone = level === "error" ? "err" : level === "warn" ? "warn" : "info";
  return (
    <Badge tone={tone}>
      <Icon name={level === "error" ? "err" : level === "warn" ? "warn" : "info"} size={14} />{t(`lv.${level}`)}
    </Badge>
  );
}

export function Battery({ value }: { value?: number | null }) {
  const t = useT();
  const v = Math.max(0, Math.min(100, value ?? 0));
  const color = v < 30 ? "bg-err" : v < 60 ? "bg-warn" : "bg-ok";
  return (
    <div className="flex items-center gap-2 text-[0.84rem]" title={t("robot.battery")}>
      <Icon name="bolt" size={16} />
      <div className="h-2.5 flex-1 overflow-hidden rounded-[5px] bg-surface-3" role="meter" aria-valuemin={0}
           aria-valuemax={100} aria-valuenow={Math.round(v)} aria-label={t("robot.battery")}>
        <i className={cn("block h-full", color)} style={{ width: `${v}%` }} />
      </div>
      <span className="num">%{v.toFixed(0)}{v < 30 ? " ⚠" : ""}</span>
    </div>
  );
}

export const robotLabel = (n?: string | null) => (n || "").replace(/^robot/, "Robot ");
const PALETTE = ["#3d8bfd", "#f59f00", "#2fbf71", "#b07cf0", "#22b8cf", "#ff6b6b", "#94d82d", "#f783ac", "#ffd43b",
  "#74c0fc"];
export const robotColor = (name?: string | null, i = 0) => {
  const m = /(\d+)$/.exec(name || "");
  return PALETTE[((((m ? parseInt(m[1], 10) - 1 : i) % PALETTE.length) + PALETTE.length) % PALETTE.length)];
};
