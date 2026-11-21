import React, { useMemo, useState } from "react";
import { useI18n } from "../app/i18n.jsx";
import { useLive } from "../app/live.js";
import { getPref, setPref } from "../app/prefs.js";
import RobotCard from "../components/RobotCard.jsx";

export default function Robots() {
  const { t } = useI18n();
  const { state, perception, lightStatus } = useLive();
  const [compact, setCompactState] = useState(getPref("robots.compact", false));
  const setCompact = (v) => { setCompactState(v); setPref("robots.compact", v); };
  const tasks = useMemo(() => Object.fromEntries((state?.tasks || []).map((x) => [x.id, x])), [state?.tasks]);
  const policy = (name) => {
    if (!lightStatus) return null;
    if (lightStatus.charging?.includes(name)) return t("overview.charging");
    if (lightStatus.charge_queue?.includes(name)) return t("overview.charge_queue");
    if (lightStatus.active?.includes(name)) return t("overview.active");
    return t("state.reserve");
  };
  const robots = state?.robots || [];
  return (
    <>
      <div className="page-head">
        <h1>{t("nav.robots")}</h1>
        <span className="muted">{robots.length}</span>
        <span className="grow" />
        <div className="seg" role="group">
          <button aria-pressed={compact} onClick={() => setCompact(true)}>{t("robot.compact")}</button>
          <button aria-pressed={!compact} onClick={() => setCompact(false)}>{t("robot.wide")}</button>
        </div>
      </div>
      <div className={`grid-cards${compact ? " compact" : ""}`}>
        {robots.map((r, i) => (
          <RobotCard key={r.name} r={r} i={i} task={tasks[r.task_id]} hold={state?.holds?.[r.name]}
                     tags={perception?.detections?.[r.name]} policy={policy(r.name)} compact={compact} />
        ))}
      </div>
      {!robots.length && <div className="empty">{t("common.empty")}</div>}
    </>
  );
}
