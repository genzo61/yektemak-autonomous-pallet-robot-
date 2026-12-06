// Bakim: saha teknisyeni icin acik is emirleri (tamamla), hizli is emri acma ve plan durumlari.
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { RefreshControl, ScrollView, Text, View } from "react-native";
import type { WorkOrder, WorkOrderCreateKind } from "@/api/generated/model";
import { getGetMaintenanceQueryKey, useCompleteWorkOrder, useCreateWorkOrder, useGetMaintenance } from "@/api/generated/movera";
import { Badge, Button, Card, ChipSelect, Empty, ErrorText, Field } from "@/components/ui";
import { errorText, type Tone } from "@/lib/format";
import { hasRole, useSession } from "@/store/session";

const KIND: Record<string, string> = {
  inspection: "Muayene",
  battery: "Batarya",
  drive: "Tahrik",
  repair: "Onarım",
  other: "Diğer",
};
const SOURCE: Record<string, { tone: Tone; label: string }> = {
  predictive: { tone: "warn", label: "ML" },
  schedule: { tone: "info", label: "Plan" },
  manual: { tone: "muted", label: "Elle" },
};
const PLAN: Record<string, { tone: Tone; label: string }> = {
  ok: { tone: "ok", label: "Uygun" },
  due_soon: { tone: "warn", label: "Yaklaşıyor" },
  overdue: { tone: "err", label: "Gecikti" },
};
const UNIT: Record<string, string> = { hours: "sa", km: "km", cycles: "çevrim" };

function WorkOrderRow({ wo, canEdit }: { wo: WorkOrder; canEdit: boolean }) {
  const qc = useQueryClient();
  const complete = useCompleteWorkOrder({
    mutation: { onSuccess: () => qc.invalidateQueries({ queryKey: getGetMaintenanceQueryKey() }) },
  });
  return (
    <Card className="gap-2">
      <View className="flex-row items-center justify-between">
        <Text className="font-semibold text-fg">
          {wo.id} · {wo.robot}
        </Text>
        <View className="flex-row gap-1">
          <Badge tone={SOURCE[wo.source]?.tone ?? "muted"}>{SOURCE[wo.source]?.label ?? wo.source}</Badge>
          {wo.priority === "high" ? <Badge tone="err">Yüksek</Badge> : null}
        </View>
      </View>
      <Text className="text-fg">{wo.title}</Text>
      <Text className="text-xs text-muted">{KIND[wo.kind] ?? wo.kind}</Text>
      {complete.error ? <ErrorText>{errorText(complete.error)}</ErrorText> : null}
      {canEdit ? (
        <Button
          testID={`wo-complete-${wo.id}`}
          variant="ghost"
          title="Tamamlandı"
          busy={complete.isPending}
          onPress={() => complete.mutate({ id: wo.id, data: { resolution: "mobil" } })}
        />
      ) : null}
    </Card>
  );
}

function NewWorkOrder({ robots }: { robots: string[] }) {
  const qc = useQueryClient();
  const [robot, setRobot] = useState<string | null>(robots[0] ?? null);
  const [kind, setKind] = useState<WorkOrderCreateKind>("repair");
  const [title, setTitle] = useState("");
  const create = useCreateWorkOrder({
    mutation: {
      onSuccess: () => {
        setTitle("");
        void qc.invalidateQueries({ queryKey: getGetMaintenanceQueryKey() });
      },
    },
  });
  return (
    <Card className="gap-3">
      <Text className="font-semibold text-fg">Yeni iş emri</Text>
      <ChipSelect label="Robot" options={robots.map((r) => ({ value: r, label: r }))} value={robot} onChange={setRobot} testIDPrefix="wo-robot" />
      <ChipSelect
        label="Tür"
        options={(Object.keys(KIND) as WorkOrderCreateKind[]).map((k) => ({ value: k, label: KIND[k] ?? k }))}
        value={kind}
        onChange={setKind}
        testIDPrefix="wo-kind"
      />
      <Field label="Başlık" value={title} onChangeText={setTitle} placeholder="örn. Lidar temizliği" maxLength={120} />
      {create.error ? <ErrorText>{errorText(create.error)}</ErrorText> : null}
      {create.isSuccess ? <Text className="text-ok">{create.data.id} açıldı</Text> : null}
      <Button
        testID="wo-create"
        title="İş emri aç"
        disabled={!robot || !title.trim()}
        busy={create.isPending}
        onPress={() => robot && create.mutate({ data: { robot, kind, title: title.trim(), priority: "normal" } })}
      />
    </Card>
  );
}

export default function MaintenanceScreen() {
  const role = useSession((s) => s.user?.role);
  const canEdit = hasRole(role, "operator");
  const q = useGetMaintenance({ query: { refetchInterval: 30_000 } });
  const data = q.data;
  const open = (data?.work_orders ?? []).filter((w) => w.status === "open");
  return (
    <ScrollView
      testID="maintenance"
      className="flex-1 bg-bg"
      contentContainerClassName="gap-3 p-4"
      refreshControl={<RefreshControl refreshing={q.isRefetching} onRefresh={() => void q.refetch()} />}
    >
      {q.error ? <ErrorText>{errorText(q.error)}</ErrorText> : null}
      {q.isLoading ? <Empty>Yükleniyor…</Empty> : null}
      {data ? (
        <>
          <Text className="text-base font-semibold text-fg">Açık iş emirleri ({open.length})</Text>
          {open.length === 0 ? <Empty>Açık iş emri yok.</Empty> : null}
          {open.map((w) => (
            <WorkOrderRow key={w.id} wo={w} canEdit={canEdit} />
          ))}
          {canEdit ? <NewWorkOrder robots={data.robots.map((r) => r.robot)} /> : null}
          <Text className="mt-2 text-base font-semibold text-fg">Bakım planları</Text>
          {data.robots.map((r) => (
            <Card key={r.robot} className="gap-2">
              <Text className="font-semibold text-fg">{r.robot}</Text>
              <Text className="text-xs text-muted">
                {Math.round(r.counters.hours)} sa · {r.counters.km.toLocaleString("tr-TR", { maximumFractionDigits: 1 })} km ·{" "}
                {r.counters.cycles} çevrim
              </Text>
              {r.plans.map((p) => (
                <View key={p.plan} className="gap-1">
                  <View className="flex-row items-center justify-between">
                    <Text className="text-sm text-fg">{KIND[p.kind] ?? p.title}</Text>
                    <Badge tone={PLAN[p.status]?.tone ?? "muted"}>{PLAN[p.status]?.label ?? p.status}</Badge>
                  </View>
                  <View
                    accessibilityRole="progressbar"
                    accessibilityLabel={`${r.robot} ${KIND[p.kind] ?? p.title}`}
                    accessibilityValue={{ min: 0, max: 100, now: Math.round(Math.min(1, p.ratio) * 100) }}
                    className="h-2 overflow-hidden rounded-full bg-surface-2"
                  >
                    <View
                      className={p.status === "overdue" ? "h-full bg-err" : p.status === "due_soon" ? "h-full bg-warn" : "h-full bg-ok"}
                      style={{ width: `${Math.min(100, p.ratio * 100)}%` }}
                    />
                  </View>
                  <Text className="text-xs text-muted">
                    {p.remaining >= 0
                      ? `${Math.round(p.remaining)} ${UNIT[p.metric] ?? ""} kaldı`
                      : `${Math.round(-p.remaining)} ${UNIT[p.metric] ?? ""} gecikti`}
                  </Text>
                </View>
              ))}
            </Card>
          ))}
        </>
      ) : null}
    </ScrollView>
  );
}
