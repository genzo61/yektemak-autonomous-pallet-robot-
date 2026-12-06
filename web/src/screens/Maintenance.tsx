import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { completeWorkOrder, createWorkOrder, getGetMaintenanceQueryKey, getMaintenance } from "@/api/generated/movera";
import type { WorkOrder, WorkOrderCreate } from "@/api/generated/model";
import { Can } from "@/app/auth";
import { type Lang, useI18n } from "@/app/i18n";
import { Meter } from "@/charts/Insights";
import Icon from "@/components/Icon";
import { Grow, Kpi, KpiRow, PageHead } from "@/components/Page";
import { robotLabel } from "@/components/Status";
import { useAction } from "@/components/useAction";
import { Badge, type BadgeTone } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardHeader, CardTitle, Empty } from "@/components/ui/card";
import { Field, Input, NativeSelect } from "@/components/ui/form";
import { Sub, Table, Td, Th } from "@/components/ui/table";

const KINDS = ["inspection", "battery", "drive", "repair", "other"] as const;
const PRIORITIES = ["low", "normal", "high"] as const;
const PRIO: Record<string, BadgeTone> = { high: "err", normal: "info", low: "muted" };
const SOURCE: Record<string, BadgeTone> = { predictive: "warn", schedule: "info", manual: "muted" };
const PLAN: Record<string, BadgeTone> = { ok: "ok", due_soon: "warn", overdue: "err" };

const fmtDate = (t: number | null | undefined, lang: Lang) =>
  t ? new Date(t * 1000).toLocaleString(lang === "en" ? "en-GB" : "tr-TR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—";

function NewWorkOrder({ robots, onDone }: { robots: string[]; onDone: () => void }) {
  const { t } = useI18n();
  const { run, busy } = useAction();
  const [form, setForm] = useState<WorkOrderCreate>({ robot: robots[0] ?? "", kind: "inspection", title: "", priority: "normal" });
  const set = (k: keyof WorkOrderCreate) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  return (
    <form className="flex flex-wrap items-end gap-3 p-3.5" aria-label={t("mt.new")}
          onSubmit={(e) => {
            e.preventDefault();
            void run(() => createWorkOrder(form), (wo) => t("mt.created", { id: (wo as WorkOrder).id })).then(() => {
              setForm({ ...form, title: "" });
              onDone();
            });
          }}>
      <Field>{t("orders.robot")}
        <NativeSelect value={form.robot} onChange={set("robot")}>{robots.map((r) => <option key={r} value={r}>{robotLabel(r)}</option>)}</NativeSelect>
      </Field>
      <Field>{t("mt.kind")}
        <NativeSelect value={form.kind} onChange={set("kind")}>{KINDS.map((k) => <option key={k} value={k}>{t(`mt.kind.${k}`)}</option>)}</NativeSelect>
      </Field>
      <Field>{t("orders.priority")}
        <NativeSelect value={form.priority} onChange={set("priority")}>{PRIORITIES.map((p) => <option key={p} value={p}>{t(`mt.prio.${p}`)}</option>)}</NativeSelect>
      </Field>
      <Field className="min-w-64 flex-1">{t("mt.title_field")}
        <Input required maxLength={120} value={form.title} onChange={set("title")} placeholder={t("mt.title_ph")} />
      </Field>
      <Button type="submit" variant="primary" disabled={busy || !form.title.trim()}><Icon name="plus" size={16} />{t("mt.create")}</Button>
    </form>
  );
}

export default function Maintenance() {
  const { t, lang } = useI18n();
  const { run, busy } = useAction();
  const [show, setShow] = useState<"open" | "all">("open");
  const [adding, setAdding] = useState(false);
  const { data } = useQuery({ queryKey: getGetMaintenanceQueryKey(), queryFn: ({ signal }) => getMaintenance({ signal }), refetchInterval: 30000 });
  if (!data) return <Empty>{t("common.loading")}</Empty>;
  const plans = data.robots.flatMap((r) => r.plans);
  const orders = data.work_orders.filter((w) => show === "all" || w.status === "open");
  const metric = (m: string, v: number) => t(`mt.metric.${m}`, { v: v.toLocaleString(lang === "en" ? "en-GB" : "tr-TR", { maximumFractionDigits: 1 }) });
  return (
    <>
      <PageHead>
        <h1>{t("mt.page")}</h1>
        {data.demo && <Badge tone="info"><Icon name="chip" size={14} />{t("ins.demo")}</Badge>}
        <Grow />
        <Can role="operator">
          <Button size="sm" variant={adding ? "default" : "primary"} onClick={() => setAdding(!adding)}>
            <Icon name={adding ? "x" : "plus"} size={16} />{adding ? t("common.cancel") : t("mt.new")}
          </Button>
        </Can>
      </PageHead>
      <KpiRow>
        <Kpi icon={<Icon name="list" />} value={data.work_orders.filter((w) => w.status === "open").length} label={t("mt.kpi.open")} />
        <Kpi icon={<Icon name="chip" />} value={data.work_orders.filter((w) => w.status === "open" && w.source === "predictive").length}
             label={t("mt.kpi.predictive")} />
        <Kpi icon={<Icon name="clock" />} value={plans.filter((p) => p.status === "due_soon").length} label={t("mt.kpi.due")} />
        <Kpi icon={<Icon name="warn" />} value={plans.filter((p) => p.status === "overdue").length} label={t("mt.kpi.overdue")}
             alert={plans.some((p) => p.status === "overdue")} />
      </KpiRow>
      {adding && (
        <Card>
          <CardHeader><CardTitle>{t("mt.new")}</CardTitle></CardHeader>
          <NewWorkOrder robots={data.robots.map((r) => r.robot)} onDone={() => setAdding(false)} />
        </Card>
      )}
      <Card>
        <CardHeader><CardTitle>{t("mt.plans")}</CardTitle></CardHeader>
        <Table aria-label={t("mt.plans")}>
          <thead>
            <tr><Th>{t("orders.robot")}</Th><Th>{t("mt.counters")}</Th>{data.plans.map((p) => <Th key={p.id}>{t(`mt.plan.${p.id}`)}<Sub>{metric(p.metric, p.interval)}</Sub></Th>)}</tr>
          </thead>
          <tbody>
            {data.robots.map((r) => (
              <tr key={r.robot}>
                <Td><b>{robotLabel(r.robot)}</b>{r.open_orders > 0 && <Sub>{t("mt.open_n", { n: r.open_orders })}</Sub>}</Td>
                <Td className="num">{metric("hours", r.counters.hours)}<Sub>{metric("km", r.counters.km)} · {metric("cycles", r.counters.cycles)}</Sub></Td>
                {r.plans.map((p) => (
                  <Td key={p.plan}>
                    <Meter ratio={p.ratio} label={`${robotLabel(r.robot)} · ${t(`mt.plan.${p.plan}`)}`} />
                    <Sub><Badge tone={PLAN[p.status]}>{t(`mt.status.${p.status}`)}</Badge>{" "}
                      {p.remaining >= 0 ? t("mt.remaining", { v: metric(p.metric, p.remaining) }) : t("mt.over", { v: metric(p.metric, -p.remaining) })}</Sub>
                  </Td>
                ))}
              </tr>
            ))}
          </tbody>
        </Table>
      </Card>
      <Card>
        <CardHeader className="flex items-center gap-3">
          <CardTitle>{t("mt.orders")}</CardTitle>
          <Grow />
          <NativeSelect aria-label={t("orders.filter_state")} value={show} onChange={(e) => setShow(e.target.value as "open" | "all")}>
            <option value="open">{t("mt.show_open")}</option>
            <option value="all">{t("common.all")}</option>
          </NativeSelect>
        </CardHeader>
        {orders.length === 0 ? <Empty>{t("mt.no_orders")}</Empty> : (
          <Table aria-label={t("mt.orders")}>
            <thead><tr><Th>ID</Th><Th>{t("orders.robot")}</Th><Th>{t("mt.title_field")}</Th><Th>{t("mt.source")}</Th><Th>{t("orders.priority")}</Th><Th>{t("orders.created")}</Th><Th /></tr></thead>
            <tbody>
              {orders.map((w) => (
                <tr key={w.id} className={w.status === "done" ? "text-muted-foreground" : ""}>
                  <Td className="num"><b>{w.id}</b></Td>
                  <Td>{robotLabel(w.robot)}<Sub>{t(`mt.kind.${w.kind}`)}</Sub></Td>
                  <Td>{w.title}{w.resolution && <Sub>✓ {w.resolution}</Sub>}</Td>
                  <Td><Badge tone={SOURCE[w.source]}>{t(`mt.src.${w.source}`)}</Badge></Td>
                  <Td><Badge tone={PRIO[w.priority]}>{t(`mt.prio.${w.priority}`)}</Badge></Td>
                  <Td className="num">{fmtDate(w.created_at, lang)}<Sub>{w.created_by ?? ""}</Sub></Td>
                  <Td>
                    {w.status === "open" ? (
                      <Can role="operator">
                        <Button size="sm" disabled={busy} onClick={() => void run(() => completeWorkOrder(w.id, {}), t("mt.completed", { id: w.id }))}>
                          <Icon name="check" size={16} />{t("mt.complete")}
                        </Button>
                      </Can>
                    ) : <Badge tone="ok"><Icon name="check" size={14} />{fmtDate(w.completed_at, lang)}</Badge>}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Card>
    </>
  );
}
