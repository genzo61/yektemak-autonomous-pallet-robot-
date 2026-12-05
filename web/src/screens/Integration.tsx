import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { health, listEvents, listOutbox, retryOutbox, setMode } from "@/api/generated/movera";
import type { ModeRequestMode } from "@/api/generated/model";
import { Can } from "@/app/auth";
import { fmtDateTime, useI18n } from "@/app/i18n";
import { useLive } from "@/app/live";
import { ConfirmDialog } from "@/components/Dialog";
import Icon from "@/components/Icon";
import { Grow, Kv, PageHead } from "@/components/Page";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle, Empty } from "@/components/ui/card";
import { NativeSelect } from "@/components/ui/form";
import { Table, Td, Th } from "@/components/ui/table";
import { Segmented, SegmentedItem } from "@/components/ui/toggle";
import { useAction } from "@/components/useAction";

const MODES: ModeRequestMode[] = ["manual", "auto", "erp"];
const EVENT_TYPES = ["", "order.accepted", "order.assigned", "order.picked", "order.delivered", "order.failed",
  "order.cancelled", "pallet.moved", "alarm.raised", "alarm.resolved"];
const POLL = 10000;

function IntegrationBody() {
  const { t, lang } = useI18n();
  const { state } = useLive();
  const { run, busy } = useAction();
  const [type, setType] = useState("");
  const [mode, setModeAsk] = useState<ModeRequestMode | null>(null);
  const healthQ = useQuery({ queryKey: ["health"], queryFn: ({ signal }) => health({ signal }).catch(() => ({ ok: false, db: false,
    version: "" })), refetchInterval: POLL });
  const outbox = useQuery({ queryKey: ["outbox"], queryFn: ({ signal }) => listOutbox({ limit: 50 }, { signal }), refetchInterval: POLL });
  const dead = useQuery({ queryKey: ["outbox", "dead"], queryFn: ({ signal }) => listOutbox({ status: "dead", limit: 100 }, { signal }),
                          refetchInterval: POLL });
  const events = useQuery({
    queryKey: ["events", "recent", type],
    queryFn: async ({ signal }) => {
      const head = await listEvents({ after_seq: 0, limit: 1 }, { signal });
      const from = Math.max(0, head.last_seq - 50);
      const r = await listEvents({ after_seq: from, limit: 50, ...(type ? { type } : {}) }, { signal });
      return [...r.items].reverse();
    },
    refetchInterval: POLL,
  });
  const refresh = () => [healthQ, outbox, dead, events].forEach((q) => void q.refetch());
  const retry = (id: number) => run(() => retryOutbox(id), t("int.retried")).catch(() => {});
  const ok = (v?: boolean) => (
    <Badge tone={v ? "ok" : "err"}><Icon name={v ? "check" : "err"} size={14} />{v ? t("int.ok") : t("int.down")}</Badge>
  );
  const h = healthQ.data;
  const deadItems = dead.data?.items || [];
  return (
    <>
      <PageHead><h1>{t("int.title")}</h1><Grow />
        <Button size="sm" onClick={refresh}><Icon name="refresh" size={16} />{t("common.refresh")}</Button></PageHead>
      <div className="grid grid-cols-2 items-start gap-4 max-lg:grid-cols-1">
        <Card>
          <CardHeader><CardTitle>{t("int.api")}</CardTitle></CardHeader>
          <CardContent>
            <Kv>
              <dt>{t("int.api")}</dt><dd>{h ? ok(h.ok) : "…"}</dd>
              <dt>{t("int.db")}</dt><dd>{h ? ok(h.db) : "…"}</dd>
              <dt>{t("int.version")}</dt><dd className="font-mono">{h?.version || "—"}</dd>
            </Kv>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>{t("int.mode")}</CardTitle></CardHeader>
          <CardContent className="flex flex-col gap-2.5">
            <Segmented role="group" aria-label={t("int.mode")}>
              {MODES.map((m) => (
                <SegmentedItem key={m} aria-pressed={state?.mode === m} onClick={() => state?.mode !== m && setModeAsk(m)}>
                  {t(`mode.${m}`)}
                </SegmentedItem>
              ))}
            </Segmented>
            <small className="text-muted-foreground">{t("int.mode_body")}</small>
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader><CardTitle>{t("int.webhooks")}</CardTitle></CardHeader>
        {outbox.data?.subscribers?.length ? (
          <Table>
            <thead><tr><Th>{t("int.subscriber")}</Th><Th>{t("int.pending")}</Th><Th>{t("int.dead")}</Th>
              <Th>{t("int.last_seq")}</Th><Th>{t("int.last_error")}</Th></tr></thead>
            <tbody>{outbox.data.subscribers.map((s) => (
              <tr key={s.name}><Td>{s.name}</Td>
                <Td className="num">{s.pending > 0 ? <Badge tone="warn">{s.pending}</Badge> : 0}</Td>
                <Td className="num">{s.dead > 0 ? <Badge tone="err">{s.dead}</Badge> : 0}</Td>
                <Td className="num">{s.last_sent_seq}</Td><Td className="font-mono">{s.last_error || "—"}</Td></tr>
            ))}</tbody>
          </Table>
        ) : <Empty>{t("int.no_webhooks")}</Empty>}
      </Card>
      {deadItems.length > 0 && (
        <Card>
          <CardHeader><CardTitle>{t("int.dead_events")} ({deadItems.length})</CardTitle></CardHeader>
          <Table>
            <thead><tr><Th>#</Th><Th>{t("int.subscriber")}</Th><Th>{t("int.event_type")}</Th><Th>seq</Th>
              <Th>{t("int.last_error")}</Th><Th /></tr></thead>
            <tbody>{deadItems.map((d) => (
              <tr key={d.id}><Td className="num">{d.id}</Td><Td>{d.subscriber}</Td><Td>{t(`ev.${d.event_type}`)}</Td>
                <Td className="num">{d.event_seq}</Td><Td className="font-mono">{d.last_error}</Td>
                <Td><Button size="sm" disabled={busy} onClick={() => retry(d.id)}><Icon name="refresh" size={16} />{t("int.retry")}</Button></Td></tr>
            ))}</tbody>
          </Table>
        </Card>
      )}
      <Card>
        <CardHeader><CardTitle className="flex-1">{t("int.events")}</CardTitle>
          <NativeSelect value={type} onChange={(e) => setType(e.target.value)} aria-label={t("int.event_type")}>
            {EVENT_TYPES.map((x) => <option key={x} value={x}>{x ? t(`ev.${x}`) : t("common.all")}</option>)}
          </NativeSelect></CardHeader>
        <Table>
          <thead><tr><Th>seq</Th><Th>{t("int.event_type")}</Th><Th>{t("orders.id")}</Th><Th>{t("orders.ref")}</Th><Th>{t("orders.created")}</Th></tr></thead>
          <tbody>{(events.data || []).map((e) => {
            const d = e.data as { order_id?: string; external_ref?: string; pallet?: { id?: string } };
            return (
              <tr key={e.id}><Td className="num">{e.seq}</Td><Td>{t(`ev.${e.type}`)}</Td>
                <Td className="font-mono">{d.order_id || d.pallet?.id || "—"}</Td><Td>{d.external_ref || "—"}</Td>
                <Td>{fmtDateTime(e.occurred_at, lang)}</Td></tr>
            );
          })}</tbody>
        </Table>
        {!events.data?.length && <Empty>{t("common.empty")}</Empty>}
      </Card>
      {mode && (
        <ConfirmDialog title={t("int.mode_title", { mode: t(`mode.${mode}`) })} body={t("int.mode_body")} busy={busy}
                       onCancel={() => setModeAsk(null)}
                       onConfirm={() => run(() => setMode({ mode }), t("common.done")).catch(() => {}).finally(() => setModeAsk(null))} />
      )}
    </>
  );
}

export default function Integration() {
  const { t } = useI18n();
  return (
    <Can role="admin" fallback={<Empty>{t("err.FORBIDDEN")}</Empty>}>
      <IntegrationBody />
    </Can>
  );
}
