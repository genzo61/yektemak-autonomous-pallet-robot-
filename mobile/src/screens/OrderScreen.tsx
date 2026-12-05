import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ScrollView, Text } from "react-native";
import { CreateOperatorOrderBody } from "@/api/generated/movera.zod";
import { getListOrdersQueryKey, useCreateOperatorOrder, useListStations } from "@/api/generated/movera";
import { useLive } from "@/components/LiveProvider";
import { Button, Card, ChipSelect, ErrorText, Field } from "@/components/ui";
import { errorText } from "@/lib/format";
import { hasRole, useSession } from "@/store/session";

const AUTO = "__auto__";

export default function OrderScreen() {
  const qc = useQueryClient();
  const role = useSession((s) => s.user?.role);
  const { state } = useLive();
  const stations = useListStations({ query: { refetchInterval: 5_000 } });
  const [pick, setPick] = useState<string | null>(null);
  const [drop, setDrop] = useState<string | null>(null);
  const [robot, setRobot] = useState<string>(AUTO);
  const [priority, setPriority] = useState("5");
  const [formErr, setFormErr] = useState<string | null>(null);
  const [created, setCreated] = useState<string | null>(null);
  const create = useCreateOperatorOrder({
    mutation: {
      onSuccess: (o) => {
        setCreated(o.id);
        setPick(null);
        setDrop(null);
        void qc.invalidateQueries({ queryKey: getListOrdersQueryKey() });
        void stations.refetch();
      },
    },
  });

  if (!hasRole(role, "operator")) {
    return (
      <Card className="m-4">
        <ErrorText>Sipariş oluşturmak için operatör yetkisi gerekir.</ErrorText>
      </Card>
    );
  }

  const items = stations.data?.items ?? [];
  const robots = state?.robots ?? [];
  const submit = () => {
    setCreated(null);
    const body = { pick, drop, priority: Number(priority), ...(robot !== AUTO ? { robot } : {}) };
    const parsed = CreateOperatorOrderBody.safeParse(body);
    if (!parsed.success) {
      const field = parsed.error.issues[0]?.path.join(".");
      setFormErr(field === "priority" ? "Öncelik 0 ile 9 arasında olmalı." : "Form alanlarını kontrol edin.");
      return;
    }
    setFormErr(null);
    create.mutate({ data: body });
  };

  return (
    <ScrollView className="flex-1 bg-bg" contentContainerClassName="gap-4 p-4" keyboardShouldPersistTaps="handled">
      <Card className="gap-4">
        {stations.error ? <ErrorText>{errorText(stations.error)}</ErrorText> : null}
        <ChipSelect
          label="Alınacak palet"
          testIDPrefix="pick"
          value={pick}
          onChange={setPick}
          options={items.map((s) => ({
            value: s.name,
            label: s.name,
            disabled: !s.pallet || !!s.reserved_by || s.name === drop,
          }))}
        />
        <ChipSelect
          label="Bırakılacak yer"
          testIDPrefix="drop"
          value={drop}
          onChange={setDrop}
          options={items.map((s) => ({
            value: s.name,
            label: s.name,
            disabled: !!s.pallet || !!s.reserved_by || s.name === pick,
          }))}
        />
        <ChipSelect
          label="Robot"
          testIDPrefix="robot"
          value={robot}
          onChange={setRobot}
          options={[{ value: AUTO, label: "Otomatik" }, ...robots.map((r) => ({ value: r.name, label: r.name }))]}
        />
        <Field label="Öncelik (0–9)" testID="order-priority" keyboardType="number-pad" value={priority} onChangeText={setPriority} />
        {formErr ? <ErrorText>{formErr}</ErrorText> : null}
        {create.error ? <ErrorText>{errorText(create.error)}</ErrorText> : null}
        {created ? <Text testID="order-created" className="text-ok">{created} oluşturuldu</Text> : null}
        <Button testID="order-submit" title="Siparişi oluştur" onPress={submit} busy={create.isPending} disabled={!pick || !drop} />
      </Card>
    </ScrollView>
  );
}
