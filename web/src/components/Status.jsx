import React from "react";
import Icon from "./Icon.jsx";
import { useT } from "../app/i18n.jsx";

// Durum her zaman ikon + metin + renkle anlatilir (renk tek basina anlam tasimaz).
export const ROBOT_STATE_ICON = { busy: "play", idle: "dot", charging: "bolt", estop: "stop", error: "x",
                                  offline: "x", reserve: "pause" };
export const TASK_BADGE = {
  queued: ["b-muted", "clock"], assigned: ["b-info", "route"], running: ["b-busy", "play"],
  cancelling: ["b-warn", "pause"], done: ["b-ok", "check"], failed: ["b-err", "err"], cancelled: ["b-muted", "x"],
};

export function RobotStateBadge({ robot, hold }) {
  const t = useT();
  if (hold) {
    return <span className="badge b-warn"><Icon name="pause" size={14} />{t("state.hold", { robot: robotLabel(hold.by) })}</span>;
  }
  const s = robot.estop ? "estop" : robot.state;
  return <span className={`badge b-${s}`}><Icon name={ROBOT_STATE_ICON[s] || "dot"} size={14} />{t(`state.${s}`)}</span>;
}

export function TaskBadge({ state }) {
  const t = useT();
  const [cls, ico] = TASK_BADGE[state] || ["b-muted", "dot"];
  return <span className={`badge ${cls}`}><Icon name={ico} size={14} />{t(`task.${state}`)}</span>;
}

export function LevelBadge({ level }) {
  const t = useT();
  const cls = level === "error" ? "b-err" : level === "warn" ? "b-warn" : "b-info";
  return <span className={`badge ${cls}`}><Icon name={level === "error" ? "err" : level === "warn" ? "warn" : "info"} size={14} />{t(`lv.${level}`)}</span>;
}

export function Battery({ value }) {
  const t = useT();
  const v = Math.max(0, Math.min(100, value ?? 0));
  const cls = v < 30 ? "low" : v < 60 ? "mid" : "ok";
  return (
    <div className={`battery ${cls}`} title={t("robot.battery")}>
      <Icon name="bolt" size={16} />
      <div className="bar" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(v)}
           aria-label={t("robot.battery")}><i style={{ width: `${v}%` }} /></div>
      <span className="num">%{v.toFixed(0)}{v < 30 ? " ⚠" : ""}</span>
    </div>
  );
}

export const robotLabel = (n) => (n || "").replace(/^robot/, "Robot ");
const PALETTE = ["#3d8bfd", "#f59f00", "#2fbf71", "#b07cf0", "#22b8cf", "#ff6b6b", "#94d82d", "#f783ac", "#ffd43b", "#74c0fc"];
export const robotColor = (name, i = 0) => {
  const m = /(\d+)$/.exec(name || "");
  return PALETTE[((m ? parseInt(m[1], 10) - 1 : i) % PALETTE.length + PALETTE.length) % PALETTE.length];
};
