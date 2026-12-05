import { useInfiniteQuery } from "@tanstack/react-query";
import { useNavigate, useParams } from "@tanstack/react-router";
import { useMemo, useState } from "react";
import { listOrders } from "@/api/generated/movera";
import type { Order } from "@/api/generated/model";
import { Can } from "@/app/auth";
import { fmtDateTime, useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { Drawer } from "@/components/Dialog";
import Icon from "@/components/Icon";
import NewOrderForm from "@/components/NewOrderForm";
import { Grow, PageHead } from "@/components/Page";
import { robotLabel, TaskBadge } from "@/components/Status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, Empty } from "@/components/ui/card";
import { Field, FieldGroup, Input, NativeSelect } from "@/components/ui/form";
import { Sub, Table, Td, Th } from "@/components/ui/table";
import { Chip } from "@/components/ui/toggle";
import { cn } from "@/lib/utils";
import OrderDetail, { OPEN } from "./OrderDetail";

const STATES = ["queued", "assigned", "running", "cancelling", "done", "failed", "cancelled"];
const SOURCES = ["erp", "operator", "auto"];

export interface OrderFilter { states: string[]; sources: string[]; robot: string }

export function filterOrders<T extends Pick<Order, "state" | "source" | "robot">>(items: T[], f: OrderFilter) {
  return items.filter((o) => (!f.states.length || f.states.includes(o.state))
    && (!f.sources.length || f.sources.includes(o.source))
    && (!f.robot || o.robot === f.robot));
}

export default function Orders({ openId }: { openId?: string }) {
  const { t, lang } = useI18n();
  const { state, stale, now } = useLive();
  const navigate = useNavigate();
  const [f, setF] = useState({ states: [] as string[], sources: [] as string[], robot: "", ref: "" });
  const [creating, setCreating] = useState(false);
  const ref = f.ref.trim();
  const q = useInfiniteQuery({
    queryKey: ["orders", { ref }],
    queryFn: ({ pageParam, signal }) =>
      listOrders({ limit: 200, ...(pageParam ? { after: pageParam } : {}), ...(ref ? { external_ref: ref } : {}) }, { signal }),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next ?? undefined,
    refetchInterval: 5000,
  });
  const items = useMemo(() => (q.data?.pages || []).flatMap((p) => p.items), [q.data]);
  const toggle = (key: "states" | "sources", v: string) =>
    setF((x) => ({ ...x, [key]: x[key].includes(v) ? x[key].filter((y) => y !== v) : [...x[key], v] }));
  const rows = useMemo(() => filterOrders(items, f), [items, f]);
  const nowS = now / 1000;
  const sel = (id: string) => navigate({ to: "/orders/$id", params: { id } });
  const errCode = q.error && "code" in q.error ? String(q.error.code) : q.error ? "INTERNAL" : null;
  return (
    <>
      <PageHead>
        <h1>{t("orders.title")}</h1>
        <span className="text-faint">{t("orders.auto_refresh")}</span>
        <Grow />
        <Can role="operator">
          <Button variant="primary" disabled={stale} onClick={() => setCreating(true)}><Icon name="plus" />{t("orders.new")}</Button>
        </Can>
      </PageHead>
      <Card>
        <CardContent className="flex flex-wrap items-end gap-2.5">
          <FieldGroup>{t("orders.filter_state")}
            <div className="flex flex-wrap gap-1.5">{STATES.map((s) => (
              <Chip key={s} aria-pressed={f.states.includes(s)} onClick={() => toggle("states", s)}>{t(`task.${s}`)}</Chip>
            ))}</div>
          </FieldGroup>
          <FieldGroup>{t("orders.filter_source")}
            <div className="flex flex-wrap gap-1.5">{SOURCES.map((s) => (
              <Chip key={s} aria-pressed={f.sources.includes(s)} onClick={() => toggle("sources", s)}>{t(`src.${s}`)}</Chip>
            ))}</div>
          </FieldGroup>
          <Field>{t("orders.robot")}
            <NativeSelect value={f.robot} onChange={(e) => setF({ ...f, robot: e.target.value })}>
              <option value="">{t("common.all")}</option>
              {(state?.robots || []).map((r) => <option key={r.name} value={r.name}>{robotLabel(r.name)}</option>)}
            </NativeSelect>
          </Field>
          <Field>{t("orders.search")}
            <Input type="search" value={f.ref} placeholder="SO-…" onChange={(e) => setF({ ...f, ref: e.target.value })} />
          </Field>
        </CardContent>
        {errCode && (
          <div className="border-b border-err bg-[color-mix(in_srgb,var(--err)_18%,var(--surface))] px-[18px] py-2.5 font-semibold">
            {t(`err.${errCode}`) !== `err.${errCode}` ? t(`err.${errCode}`) : errCode}
          </div>
        )}
        <Table>
          <thead><tr>
            <Th>{t("orders.id")}</Th><Th>{t("orders.ref")}</Th><Th>{t("orders.state")}</Th><Th>{t("orders.priority")}</Th>
            <Th>{t("orders.source")}</Th><Th>{t("orders.robot")}</Th><Th>{t("orders.route")}</Th>
            <Th>{t("orders.deadline")}</Th><Th>{t("orders.created")}</Th>
          </tr></thead>
          <tbody>
            {rows.map((o) => {
              const overdue = o.deadline && OPEN.includes(o.state) && new Date(o.deadline).getTime() / 1000 < nowS;
              return (
                <tr key={o.id} className={cn("cursor-pointer hover:bg-surface-2", openId === o.id && "bg-surface-2")} tabIndex={0}
                    onClick={() => sel(o.id)} onKeyDown={(e) => e.key === "Enter" && sel(o.id)}>
                  <Td className="font-mono">{o.id}</Td>
                  <Td>{o.external_ref || "—"}</Td>
                  <Td><TaskBadge state={o.state} />{o.failure_code && <Sub>{t(`fail.${o.failure_code}`)}</Sub>}</Td>
                  <Td className="num">{o.priority}</Td>
                  <Td>{t(`src.${o.source}`)}</Td>
                  <Td>{o.robot ? robotLabel(o.robot) : "—"}</Td>
                  <Td>{o.pick?.station} → {o.drop?.station}
                    <Sub>{o.pick?.erp_location || "—"} → {o.drop?.erp_location || "—"}</Sub></Td>
                  <Td>{overdue
                    ? <Badge tone="err" title={t("orders.overdue")}><Icon name="clock" size={14} />{fmtDateTime(o.deadline, lang)}</Badge>
                    : fmtDateTime(o.deadline, lang)}</Td>
                  <Td>{fmtDateTime(o.created, lang)}</Td>
                </tr>
              );
            })}
          </tbody>
        </Table>
        {!rows.length && <Empty>{t("common.empty")}</Empty>}
        {q.hasNextPage && <CardContent><Button onClick={() => q.fetchNextPage()}>{t("common.more")}</Button></CardContent>}
      </Card>
      {openId && <OrderDetail id={openId} onClose={() => navigate({ to: "/orders" })} />}
      {creating && (
        <Drawer title={t("new.title")} onClose={() => setCreating(false)}>
          <NewOrderForm onCreated={(o) => { setCreating(false); sel(o.id); }} onCancel={() => setCreating(false)} />
        </Drawer>
      )}
    </>
  );
}

export function OrdersWithDetail() {
  const { id } = useParams({ from: "/orders/$id" });
  return <Orders openId={id} />;
}
