import { useMemo, useState } from "react";
import { useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { getPref, setPref } from "@/app/prefs";
import { Grow, PageHead } from "@/components/Page";
import RobotCard from "@/components/RobotCard";
import { Empty } from "@/components/ui/card";
import { Segmented, SegmentedItem } from "@/components/ui/toggle";
import { cn } from "@/lib/utils";

export default function Robots() {
  const { t } = useI18n();
  const { state, perception, lightStatus } = useLive();
  const [compact, setCompactState] = useState(getPref("robots.compact", false));
  const setCompact = (v: boolean) => {
    setCompactState(v);
    setPref("robots.compact", v);
  };
  const tasks = useMemo(() => Object.fromEntries((state?.tasks || []).map((x) => [x.id, x])), [state?.tasks]);
  const policy = (name: string) => {
    if (!lightStatus) return null;
    if (lightStatus.charging?.includes(name)) return t("overview.charging");
    if (lightStatus.charge_queue?.includes(name)) return t("overview.charge_queue");
    if (lightStatus.active?.includes(name)) return t("overview.active");
    return t("state.reserve");
  };
  const robots = state?.robots || [];
  return (
    <>
      <PageHead>
        <h1>{t("nav.robots")}</h1>
        <span className="text-muted-foreground">{robots.length}</span>
        <Grow />
        <Segmented role="group">
          <SegmentedItem aria-pressed={compact} onClick={() => setCompact(true)}>{t("robot.compact")}</SegmentedItem>
          <SegmentedItem aria-pressed={!compact} onClick={() => setCompact(false)}>{t("robot.wide")}</SegmentedItem>
        </Segmented>
      </PageHead>
      <div className={cn("grid gap-3", compact ? "grid-cols-[repeat(auto-fill,minmax(230px,1fr))]"
                                               : "grid-cols-[repeat(auto-fill,minmax(300px,1fr))]")}>
        {robots.map((r, i) => (
          <RobotCard key={r.name} r={r} i={i} task={r.task_id ? tasks[r.task_id] : undefined} hold={state?.holds?.[r.name]}
                     tags={perception?.detections?.[r.name]} policy={policy(r.name)} compact={compact} />
        ))}
      </div>
      {!robots.length && <Empty>{t("common.empty")}</Empty>}
    </>
  );
}
