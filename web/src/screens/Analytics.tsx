import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { getAnalytics, getGetAnalyticsQueryKey } from "@/api/generated/movera";
import type { Analytics as AnalyticsData } from "@/api/generated/model";
import { type Lang, type TFn, useI18n } from "@/app/i18n";
import { Bars, DataTable, type Datum, HBars } from "@/charts/Bars";
import { Grow, Kpi, KpiRow, PageHead } from "@/components/Page";
import { robotLabel } from "@/components/Status";
import { Card, CardContent, CardHeader, CardTitle, Empty } from "@/components/ui/card";
import { Segmented, SegmentedItem } from "@/components/ui/toggle";

const WINDOWS = [6, 24, 72, 168];

type SeriesInput = Pick<AnalyticsData, "throughput" | "robots" | "failure_codes"> | null | undefined;

export function series(data: SeriesInput, t: TFn, lang: Lang): Record<"throughput" | "utilization" | "failures", Datum[]> {
  const hourFmt = (iso: string) => new Date(iso).toLocaleTimeString(lang === "en" ? "en-GB" : "tr-TR", { hour: "2-digit" });
  return {
    throughput: (data?.throughput || []).map((h) => ({ label: hourFmt(h.hour), value: h.done })),
    utilization: (data?.robots || []).map((r) => ({ label: robotLabel(r.name), value: r.utilization,
                                                    text: `%${Math.round(r.utilization * 100)}` })),
    failures: Object.entries(data?.failure_codes || {}).map(([k, v]) => ({ label: t(`fail.${k}`), value: Number(v) })),
  };
}

export default function Analytics() {
  const { t, lang } = useI18n();
  const [hours, setHours] = useState(24);
  const { data } = useQuery({ queryKey: getGetAnalyticsQueryKey({ hours }), queryFn: ({ signal }) => getAnalytics({ hours }, { signal }),
                              refetchInterval: 30000 });
  const s = series(data, t, lang);
  const secs = (v?: number | null) => (v == null ? "—" : v < 120 ? t("an.sec", { n: Math.round(v) })
    : t("an.min", { n: (v / 60).toLocaleString(lang === "en" ? "en-GB" : "tr-TR", { maximumFractionDigits: 1 }) }));
  const tbl = (title: string) => ({ title: `${t("an.table")} · ${title}`, a: t("an.hour"), b: t("an.count") });
  return (
    <>
      <PageHead>
        <h1>{t("an.title")}</h1>
        <Grow />
        <span className="text-muted-foreground">{t("an.window")}</span>
        <Segmented role="group" aria-label={t("an.window")}>
          {WINDOWS.map((h) => <SegmentedItem key={h} aria-pressed={hours === h} onClick={() => setHours(h)}>{t("an.h", { n: h })}</SegmentedItem>)}
        </Segmented>
      </PageHead>
      {!data ? <Empty>{t("common.loading")}</Empty> : (
        <>
          <KpiRow>
            <Kpi value={data.done} label={t("an.done")} />
            <Kpi value={data.failed} label={t("an.failed")} alert={!!data.failed} />
            <Kpi value={data.cancelled} label={t("an.cancelled")} />
            <Kpi value={secs(data.duration_s.mean)}
                 label={`${t("an.mean")} · ${t("an.p50")} ${secs(data.duration_s.p50)} · ${t("an.p90")} ${secs(data.duration_s.p90)}`} />
          </KpiRow>
          <Card>
            <CardHeader><CardTitle>{t("an.throughput")}</CardTitle></CardHeader>
            <CardContent><Bars data={s.throughput} title={t("an.throughput")} labelEvery={Math.ceil(s.throughput.length / 12)} /></CardContent>
            <DataTable rows={s.throughput} headers={tbl(t("an.throughput"))} />
          </Card>
          <div className="grid grid-cols-2 items-start gap-4 max-lg:grid-cols-1">
            <Card>
              <CardHeader><CardTitle>{t("an.utilization")}</CardTitle></CardHeader>
              <CardContent><HBars data={s.utilization} max={1} title={t("an.utilization")} format={(v) => `%${Math.round(v * 100)}`} /></CardContent>
              <DataTable rows={s.utilization} headers={{ ...tbl(t("an.utilization")), a: t("orders.robot"), b: "%" }} />
            </Card>
            <Card>
              <CardHeader><CardTitle>{t("an.failures")}</CardTitle></CardHeader>
              {s.failures.length ? (
                <>
                  <CardContent><HBars data={s.failures} err title={t("an.failures")} /></CardContent>
                  <DataTable rows={s.failures} headers={{ ...tbl(t("an.failures")), a: t("orders.failure") }} />
                </>
              ) : <Empty>{t("an.no_failures")}</Empty>}
            </Card>
          </div>
        </>
      )}
    </>
  );
}
