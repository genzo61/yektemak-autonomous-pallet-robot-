import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  getBatteryHealth, getDemandForecast, getEtaPredictions, getFleetSizing, getGetBatteryHealthQueryKey,
  getGetDemandForecastQueryKey, getGetEtaPredictionsQueryKey, getGetFleetSizingQueryKey, getGetHeatmapQueryKey,
  getGetInsightsSummaryQueryKey, getHeatmap, getInsightsSummary, getListAnomaliesQueryKey, listAnomalies, retrainModels,
} from "@/api/generated/movera";
import type {
  AnomalyReport, BatteryReport, DemandForecast, FleetSizing, InsightsSummary,
} from "@/api/generated/model";
import { Can } from "@/app/auth";
import { type Lang, type TFn, useI18n } from "@/app/i18n";
import { HBars } from "@/charts/Bars";
import { ForecastChart, HeatGrid, Spark } from "@/charts/Insights";
import Icon from "@/components/Icon";
import { Grow, Kpi, KpiRow, PageHead } from "@/components/Page";
import { robotLabel } from "@/components/Status";
import { useAction } from "@/components/useAction";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Empty } from "@/components/ui/card";
import { Field, Input } from "@/components/ui/form";
import { Sub, Table, Td, Th } from "@/components/ui/table";

const REFRESH = 60000;

export interface Rec { severity: "critical" | "warning" | "info"; key: string; title: string; text: string }

const locale = (lang: Lang) => (lang === "en" ? "en-GB" : "tr-TR");
export const num = (v: number | null | undefined, lang: Lang, digits = 1) =>
  v == null ? "—" : v.toLocaleString(locale(lang), { maximumFractionDigits: digits });

/** Oneriler istemcide yapisal veriden kurulur (dil secimi her metne uygulanir). */
export function buildRecommendations(
  d: { anomalies?: AnomalyReport; battery?: BatteryReport; sizing?: FleetSizing; forecast?: DemandForecast },
  t: TFn, lang: Lang, hourFmt: (iso: string) => string,
): Rec[] {
  const out: Rec[] = [];
  for (const a of d.anomalies?.robots ?? []) {
    if (a.level === "normal") continue;
    const f = a.findings[0];
    out.push({
      severity: a.level === "anomaly" ? "critical" : "warning",
      key: `an-${a.robot}`,
      title: t("ins.rec.anomaly", { robot: robotLabel(a.robot), score: num(a.score, lang) }),
      text: f ? t(`ins.find.${f.feature}${f.z > 0 ? "" : "_down"}`, { value: num(f.value, lang, 2), base: num(f.baseline, lang, 2) }) : "",
    });
  }
  for (const b of d.battery?.robots ?? []) {
    if (b.status !== "watch" && b.status !== "replace") continue;
    out.push({
      severity: b.status === "replace" ? "critical" : "warning",
      key: `bat-${b.robot}`,
      title: t("ins.rec.battery", { robot: robotLabel(b.robot), soh: num(b.soh, lang) }),
      text: t(b.days_to_eol != null ? "ins.rec.battery_eol" : "ins.rec.battery_text",
              { trend: num(b.trend_per_day, lang, 2), days: num(b.days_to_eol, lang, 0) }),
    });
  }
  const s = d.sizing;
  if (s?.recommended_robots != null && s.recommended_robots !== s.current_robots) {
    const more = s.recommended_robots > s.current_robots;
    out.push({
      severity: more ? "warning" : "info",
      key: "capacity",
      title: t("ins.rec.capacity", { n: s.recommended_robots, current: s.current_robots }),
      text: t(more ? "ins.rec.capacity_more" : "ins.rec.capacity_less", { rate: num(s.rate_per_h, lang), service: num(s.service_s, lang, 0) }),
    });
  }
  const peak = d.forecast?.peak;
  if (peak) {
    out.push({ severity: "info", key: "demand", title: t("ins.rec.peak", { hour: hourFmt(peak.hour), n: num(peak.orders, lang) }),
               text: t("ins.rec.peak_text") });
  }
  const order = { critical: 0, warning: 1, info: 2 };
  return out.sort((a, b) => order[a.severity] - order[b.severity]);
}

const SEV: Record<Rec["severity"], { tone: BadgeTone; icon: string }> = {
  critical: { tone: "err", icon: "err" }, warning: { tone: "warn", icon: "warn" }, info: { tone: "info", icon: "info" },
};
const LEVEL: Record<string, BadgeTone> = { anomaly: "err", warning: "warn", normal: "ok" };
const BATTERY: Record<string, BadgeTone> = { good: "ok", watch: "warn", replace: "err", insufficient_data: "muted" };

export default function Insights() {
  const { t, lang } = useI18n();
  const { run, busy } = useAction();
  const [rate, setRate] = useState("");
  const [wait, setWait] = useState("120");
  const hourFmt = (iso: string) => new Date(iso).toLocaleTimeString(locale(lang), { hour: "2-digit", minute: "2-digit" });
  const timeFmt = (iso: string) => new Date(iso).toLocaleTimeString(locale(lang), { hour: "2-digit", minute: "2-digit" });
  const q = { refetchInterval: REFRESH };
  const summary = useQuery({ queryKey: getGetInsightsSummaryQueryKey(), queryFn: ({ signal }) => getInsightsSummary({ signal }), ...q });
  const forecast = useQuery({ queryKey: getGetDemandForecastQueryKey(), queryFn: ({ signal }) => getDemandForecast(undefined, { signal }), ...q });
  const anomalies = useQuery({ queryKey: getListAnomaliesQueryKey(), queryFn: ({ signal }) => listAnomalies({ signal }), ...q });
  const battery = useQuery({ queryKey: getGetBatteryHealthQueryKey(), queryFn: ({ signal }) => getBatteryHealth({ signal }), ...q });
  const eta = useQuery({ queryKey: getGetEtaPredictionsQueryKey(), queryFn: ({ signal }) => getEtaPredictions({ signal }), refetchInterval: 15000 });
  const heat = useQuery({ queryKey: getGetHeatmapQueryKey(), queryFn: ({ signal }) => getHeatmap({ signal }), ...q });
  const params = { ...(rate ? { rate: Number(rate) } : {}), target_wait_s: Number(wait) || 120 };
  const sizing = useQuery({ queryKey: getGetFleetSizingQueryKey(params), queryFn: ({ signal }) => getFleetSizing(params, { signal }), ...q });

  const s: InsightsSummary | undefined = summary.data;
  const recs = buildRecommendations({ anomalies: anomalies.data, battery: battery.data, sizing: sizing.data, forecast: forecast.data },
                                    t, lang, hourFmt);
  const k = s?.kpis;
  const m = eta.data?.model;
  return (
    <>
      <PageHead>
        <h1>{t("ins.title")}</h1>
        {s?.demo && <Badge tone="info" title={t("ins.demo_hint")}><Icon name="chip" size={14} />{t("ins.demo")}</Badge>}
        <Grow />
        {s && <span className="text-muted-foreground">{t("ins.trained", { time: timeFmt(s.trained_at), ms: num(s.train_ms, lang, 0) })}</span>}
        <Can role="operator">
          <Button size="sm" disabled={busy} onClick={() => void run(() => retrainModels(), t("ins.retrained"))}>
            <Icon name="refresh" size={16} />{t("ins.retrain")}
          </Button>
        </Can>
      </PageHead>
      {!s ? <Empty>{t("common.loading")}</Empty> : (
        <>
          <KpiRow>
            <Kpi icon={<Icon name="analytics" />} value={num(k?.orders_next_24h, lang, 0)}
                 label={t("ins.kpi.orders", { method: t(`ins.method.${k?.forecast_method ?? "mean"}`) })} />
            <Kpi icon={<Icon name="clock" />} value={k?.eta_mae_s != null ? t("an.sec", { n: num(k.eta_mae_s, lang) }) : "—"}
                 label={k?.eta_improvement != null ? t("ins.kpi.eta", { pct: Math.round(k.eta_improvement * 100) }) : t("ins.kpi.eta_none")} />
            <Kpi icon={<Icon name="warn" />} value={`${k?.anomalies ?? 0} / ${k?.warnings ?? 0}`} label={t("ins.kpi.anomalies")}
                 alert={!!k?.anomalies} />
            <Kpi icon={<Icon name="robot" />} value={`${k?.recommended_robots ?? "—"} / ${k?.current_robots ?? 0}`}
                 label={t("ins.kpi.sizing", { pct: Math.round((k?.availability ?? 0) * 100) })} />
          </KpiRow>

          <Card>
            <CardHeader><CardTitle>{t("ins.recs")}</CardTitle></CardHeader>
            {recs.length === 0 ? <Empty>{t("ins.no_recs")}</Empty> : (
              <ul className="m-0 flex list-none flex-col gap-2 p-3.5" aria-label={t("ins.recs")}>
                {recs.map((r) => (
                  <li key={r.key} className="flex items-start gap-3 rounded-md border bg-surface-2 px-3 py-2.5">
                    <Badge tone={SEV[r.severity].tone}><Icon name={SEV[r.severity].icon} size={14} />{t(`ins.sev.${r.severity}`)}</Badge>
                    <div><b>{r.title}</b><Sub>{r.text}</Sub></div>
                  </li>
                ))}
              </ul>
            )}
          </Card>

          <Card>
            <CardHeader className="flex flex-wrap items-center gap-3">
              <CardTitle>{t("ins.forecast")}</CardTitle>
              <Grow />
              {forecast.data?.backtest && (
                <span className="text-[0.85rem] text-muted-foreground">
                  {t("ins.backtest")}:{" "}
                  {Object.entries(forecast.data.backtest).map(([name, v]) => (
                    <span key={name} className={name === forecast.data?.method ? "font-semibold text-foreground" : ""}>
                      {t(`ins.method.${name}`)} {num(v, lang, 2)}{"  "}
                    </span>
                  ))}
                </span>
              )}
            </CardHeader>
            <CardContent>
              {forecast.data ? (
                <ForecastChart data={forecast.data} title={t("ins.forecast")} hourFmt={(i) => new Date(i).toLocaleTimeString(locale(lang), { hour: "2-digit" })}
                               nowLabel={t("ins.now")} />
              ) : <Empty>{t("common.loading")}</Empty>}
            </CardContent>
          </Card>

          <div className="grid grid-cols-2 items-start gap-4 max-xl:grid-cols-1">
            <Card>
              <CardHeader><CardTitle>{t("ins.anomalies")}</CardTitle></CardHeader>
              <Table aria-label={t("ins.anomalies")}>
                <thead><tr><Th>{t("orders.robot")}</Th><Th>{t("ins.level")}</Th><Th>{t("ins.score")}</Th><Th>{t("ins.finding")}</Th><Th>{t("ins.exec_trend")}</Th></tr></thead>
                <tbody>
                  {(anomalies.data?.robots ?? []).map((a) => {
                    const f = a.findings[0];
                    return (
                      <tr key={a.robot}>
                        <Td><b>{robotLabel(a.robot)}</b></Td>
                        <Td><Badge tone={LEVEL[a.level]}>{t(`ins.lvl.${a.level}`)}</Badge></Td>
                        <Td className="num">{num(a.score, lang)}</Td>
                        <Td>{f ? <>{t(`ins.feat.${f.feature}`)}<Sub>{num(f.value, lang, 2)} / {t("ins.normal")} {num(f.baseline, lang, 2)} · z {num(f.z, lang)}</Sub></> : <span className="text-faint">—</span>}</Td>
                        <Td><Spark values={a.trend.map((d) => d.exec_ratio).filter((v): v is number => v != null)} title={t("ins.exec_trend")}
                                   tone={a.level === "anomaly" ? "err" : "accent"} /></Td>
                      </tr>
                    );
                  })}
                </tbody>
              </Table>
            </Card>
            <Card>
              <CardHeader><CardTitle>{t("ins.battery")}</CardTitle></CardHeader>
              <Table aria-label={t("ins.battery")}>
                <thead><tr><Th>{t("orders.robot")}</Th><Th>SoH</Th><Th>{t("ins.trend")}</Th><Th>{t("ins.eol")}</Th><Th>{t("ins.cycles")}</Th><Th>{t("ins.history")}</Th></tr></thead>
                <tbody>
                  {(battery.data?.robots ?? []).map((b) => (
                    <tr key={b.robot}>
                      <Td><b>{robotLabel(b.robot)}</b><Sub><Badge tone={BATTERY[b.status]}>{t(`ins.bat.${b.status}`)}</Badge></Sub></Td>
                      <Td className="num">{b.soh != null ? `%${num(b.soh, lang)}` : "—"}</Td>
                      <Td className="num">{b.trend_per_day != null ? t("ins.per_day", { v: num(b.trend_per_day, lang, 2) }) : "—"}</Td>
                      <Td className="num">{b.days_to_eol != null ? t("ins.days", { n: num(b.days_to_eol, lang, 0) }) : b.status === "replace" ? t("ins.now_eol") : "—"}</Td>
                      <Td className="num">{b.cycles}</Td>
                      <Td><Spark values={b.history.map((h) => h.soh)} min={60} max={100} title={t("ins.history")}
                                 tone={b.status === "replace" ? "err" : b.status === "watch" ? "warn" : "accent"} /></Td>
                    </tr>
                  ))}
                </tbody>
              </Table>
            </Card>
          </div>

          <div className="grid grid-cols-2 items-start gap-4 max-xl:grid-cols-1">
            <Card>
              <CardHeader><CardTitle>{t("ins.eta")}</CardTitle></CardHeader>
              {m?.status !== "ok" ? <Empty>{t("ins.eta_insufficient", { n: m?.samples ?? 0, min: m?.min_samples ?? 20 })}</Empty> : (
                <CardContent className="flex flex-col gap-3">
                  <p className="m-0 text-muted-foreground">
                    {t("ins.eta_metrics", { mae: num(m.mae_s, lang), base: num(m.baseline_mae_s, lang), r2: num(m.r2, lang, 2), n: m.samples })}
                  </p>
                  <HBars data={(m.importance ?? []).map((f) => ({ label: t(`ins.f.${f.feature}`), value: f.weight }))} max={1}
                         title={t("ins.importance")} format={(v) => `%${Math.round(v * 100)}`} />
                  {eta.data?.predictions.length ? (
                    <Table aria-label={t("ins.open_eta")}>
                      <thead><tr><Th>{t("orders.id")}</Th><Th>{t("orders.route")}</Th><Th>{t("ins.eta_col")}</Th><Th>{t("ins.range")}</Th></tr></thead>
                      <tbody>
                        {eta.data.predictions.slice(0, 8).map((p) => (
                          <tr key={p.order}>
                            <Td><b>{p.order}</b><Sub>{t(`task.${p.state}`)}</Sub></Td>
                            <Td>{p.pick} → {p.drop}</Td>
                            <Td className="num">{timeFmt(p.eta)}</Td>
                            <Td className="num text-muted-foreground">{timeFmt(p.eta_low)}–{timeFmt(p.eta_high)}</Td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  ) : <Sub>{t("ins.no_open")}</Sub>}
                </CardContent>
              )}
            </Card>
            <Card>
              <CardHeader><CardTitle>{t("ins.sizing")}</CardTitle></CardHeader>
              <CardContent className="flex flex-col gap-3">
                <div className="flex flex-wrap gap-3">
                  <Field>{t("ins.rate")}<Input type="number" min={0} inputMode="decimal" value={rate}
                                               placeholder={sizing.data ? num(sizing.data.rate_per_h, lang) : ""} onChange={(e) => setRate(e.target.value)} /></Field>
                  <Field>{t("ins.target_wait")}<Input type="number" min={1} value={wait} onChange={(e) => setWait(e.target.value)} /></Field>
                </div>
                {sizing.data && (
                  <>
                    <Sub>{t("ins.sizing_basis", { rate: num(sizing.data.rate_per_h, lang), service: num(sizing.data.service_s, lang, 0),
                                                 avail: Math.round(sizing.data.availability * 100) })}</Sub>
                    <Table aria-label={t("ins.sizing")}>
                      <thead><tr><Th>{t("nav.robots")}</Th><Th>{t("an.utilization")}</Th><Th>{t("ins.mean_wait")}</Th><Th>{t("ins.p_late")}</Th></tr></thead>
                      <tbody>
                        {sizing.data.table.filter((r) => r.utilization < 1.5).slice(0, 8).map((r) => (
                          <tr key={r.robots} className={r.robots === sizing.data?.recommended_robots ? "bg-surface-2 font-semibold" : ""}>
                            <Td className="num">{r.robots}{r.robots === sizing.data?.recommended_robots && <> <Badge tone="ok">{t("ins.recommended")}</Badge></>}
                              {r.robots === sizing.data?.current_robots && <> <Badge tone="muted">{t("ins.current")}</Badge></>}</Td>
                            <Td className="num">%{Math.round(r.utilization * 100)}</Td>
                            <Td className="num">{r.mean_wait_s != null ? t("an.sec", { n: num(r.mean_wait_s, lang) }) : "∞"}</Td>
                            <Td className="num">%{Math.round(r.p_wait_over_target * 100)}</Td>
                          </tr>
                        ))}
                      </tbody>
                    </Table>
                  </>
                )}
              </CardContent>
            </Card>
          </div>

          <Card>
            <CardHeader className="flex flex-wrap items-center gap-3">
              <CardTitle>{t("ins.heatmap")}</CardTitle>
              <Grow />
              {heat.data?.hotspots[0] && <span className="text-muted-foreground">{t("ins.hotspot", { near: heat.data.hotspots[0].near ?? "—" })}</span>}
            </CardHeader>
            <CardContent>{heat.data ? <HeatGrid data={heat.data} title={t("ins.heatmap")} /> : <Empty>{t("common.loading")}</Empty>}</CardContent>
          </Card>
        </>
      )}
    </>
  );
}
