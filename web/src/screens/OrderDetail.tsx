import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  cancelOrder, getGetOrderQueryKey, getOrder, getOrderTimelineQueryKey, orderTimeline,
} from "@/api/generated/movera";
import type { Event as FleetEvent, LocationRef, Order } from "@/api/generated/model";
import { Can } from "@/app/auth";
import { fmtDateTime, fmtTime, type TFn, useI18n } from "@/app/i18n";
import { ConfirmDialog, Drawer } from "@/components/Dialog";
import Icon from "@/components/Icon";
import { Kv } from "@/components/Page";
import { robotLabel, TaskBadge } from "@/components/Status";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Empty } from "@/components/ui/card";
import { useAction } from "@/components/useAction";

export const OPEN = ["queued", "assigned", "running", "cancelling"];
const STEPS = ["order.accepted", "order.assigned", "order.picked", "order.delivered"];

type TimelineEvent = { type: FleetEvent["type"] | string; occurred_at: string };
export interface Step { type: string; at: string | null; status: "done" | "pending" | "bad" }

// Zaman cizelgesi: kabul -> atandi -> alindi -> teslim (ya da basarisiz / iptal ile biter)
export function timelineSteps(order: Pick<Order, "state">, events: TimelineEvent[]): Step[] {
  const at: Record<string, string> = {};
  for (const e of events) if (!at[e.type]) at[e.type] = e.occurred_at;
  const end = at["order.failed"] ? "order.failed" : at["order.cancelled"] ? "order.cancelled" : null;
  const steps: Step[] = STEPS.map((type) => ({ type, at: at[type] || null, status: at[type] ? "done" : "pending" }));
  if (end) return [...steps.filter((s) => s.at), { type: end, at: at[end], status: "bad" }];
  if (!OPEN.includes(order.state)) return steps.filter((s) => s.at);
  return steps;
}

const loc = (t: TFn, l?: LocationRef | null) => (!l ? "—" : l.kind === "robot" ? t("loc.robot", { robot: robotLabel(l.robot) })
  : l.kind === "unknown" ? t("loc.unknown") : `${l.station}${l.erp_location ? ` · ${l.erp_location}` : ""}`);

export default function OrderDetail({ id, onClose, onChanged }: { id: string; onClose: () => void; onChanged?: () => void }) {
  const { t, lang } = useI18n();
  const { run, busy } = useAction();
  const [ask, setAsk] = useState(false);
  const orderQ = useQuery({ queryKey: getGetOrderQueryKey(id), queryFn: ({ signal }) => getOrder(id, { signal }),
                            refetchInterval: 5000 });
  const tlQ = useQuery({ queryKey: getOrderTimelineQueryKey(id), queryFn: ({ signal }) => orderTimeline(id, { signal }),
                         refetchInterval: 5000 });
  const order = orderQ.data;
  const events = (tlQ.data?.items || []) as TimelineEvent[];
  const cancel = () => run(() => cancelOrder(id),
    (o) => t(o.state === "cancelling" ? "orders.cancelling_toast" : "orders.cancelled_toast", { id }))
    .then(() => { setAsk(false); onChanged?.(); })
    .catch(() => setAsk(false));
  return (
    <Drawer title={t("orders.detail", { id })} onClose={onClose}>
      {orderQ.isPending && <Empty>{t("common.loading")}</Empty>}
      {orderQ.isError && !order && <Empty>{t("common.empty")}</Empty>}
      {order && (
        <>
          <div className="flex flex-wrap items-center gap-2"><TaskBadge state={order.state} />
            {order.external_ref && <Badge tone="muted">{order.external_ref}</Badge>}
            <Badge tone="info">{t(`src.${order.source}`)}</Badge>
            <span className="flex-1" />
            {OPEN.includes(order.state) && order.state !== "cancelling" && (
              <Can role="erp">
                <Button size="sm" variant="destructive" onClick={() => setAsk(true)}><Icon name="x" size={16} />{t("orders.cancel")}</Button>
              </Can>
            )}
          </div>
          <Kv>
            <dt>{t("orders.route")}</dt><dd>{loc(t, order.pick)} → {loc(t, order.drop)}</dd>
            <dt>{t("orders.robot")}</dt><dd>{order.robot ? robotLabel(order.robot) : "—"}</dd>
            <dt>{t("orders.priority")}</dt><dd className="num">{order.priority}</dd>
            <dt>{t("orders.deadline")}</dt><dd>{fmtDateTime(order.deadline, lang)}</dd>
            <dt>{t("orders.created")}</dt><dd>{fmtDateTime(order.created, lang)}</dd>
            {order.pallet && <><dt>{t("orders.pallet")}</dt>
              <dd>{order.pallet.id}{order.pallet.sku ? ` · ${order.pallet.sku}` : ""}{order.pallet.lot ? ` · ${order.pallet.lot}` : ""}
                {order.pallet.weight_kg != null ? ` · ${order.pallet.weight_kg} kg` : ""}
                <span className="block text-faint"> {loc(t, order.pallet.location)}</span></dd></>}
            {order.failure_code && <><dt>{t("orders.failure")}</dt>
              <dd><Badge tone="err">{t(`fail.${order.failure_code}`)}</Badge> <span className="font-mono text-faint">{order.failure_code}</span></dd></>}
            {order.message && <><dt>{t("orders.message")}</dt><dd>{order.message}</dd></>}
            {order.metadata && Object.keys(order.metadata).length > 0 && <><dt>{t("orders.metadata")}</dt>
              <dd className="font-mono">{JSON.stringify(order.metadata)}</dd></>}
          </Kv>
          <h3>{t("orders.timeline")}</h3>
          <ol className="timeline" aria-label={t("orders.timeline")}>
            {timelineSteps(order, events).map((s) => (
              <li key={s.type} className={s.status}>
                <div>{t(`ev.${s.type}`)}</div>
                <div className="t">{s.at ? `${fmtTime(s.at, lang)} · ${fmtDateTime(s.at, lang)}` : "…"}</div>
              </li>
            ))}
          </ol>
        </>
      )}
      {ask && order && (
        <ConfirmDialog danger busy={busy} title={t("orders.cancel_title", { id })}
                       body={order.state === "queued" ? t("orders.cancel_queued") : t("orders.cancel_running")}
                       confirmLabel={t("orders.cancel_ok")} onCancel={() => setAsk(false)} onConfirm={cancel} />
      )}
    </Drawer>
  );
}
