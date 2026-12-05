import { useQueryClient } from "@tanstack/react-query";
import { FlatList, RefreshControl, Text, View } from "react-native";
import type { Alarm } from "@/api/generated/model";
import { getListAlarmsQueryKey, useListAlarms, useResolveAlarm } from "@/api/generated/movera";
import { Badge, Button, Card, Empty, ErrorText } from "@/components/ui";
import { errorText, levelTone } from "@/lib/format";
import { hasRole, useSession } from "@/store/session";

function AlarmRow({ alarm, canResolve }: { alarm: Alarm; canResolve: boolean }) {
  const qc = useQueryClient();
  const resolve = useResolveAlarm({
    mutation: { onSuccess: () => qc.invalidateQueries({ queryKey: getListAlarmsQueryKey() }) },
  });
  return (
    <Card className="gap-2">
      <View className="flex-row items-center justify-between">
        <Badge tone={levelTone(alarm.level)}>{alarm.level === "error" ? "Hata" : "Uyarı"}</Badge>
        <Text className="text-xs text-muted">{alarm.created ?? ""}</Text>
      </View>
      <Text className="text-fg">{alarm.message}</Text>
      <Text className="text-sm text-muted">
        {alarm.kind}
        {alarm.robot ? ` · ${alarm.robot}` : ""}
      </Text>
      {resolve.error ? <ErrorText>{errorText(resolve.error)}</ErrorText> : null}
      {canResolve ? (
        <Button
          testID={`alarm-resolve-${alarm.id}`}
          variant="ghost"
          title="Çözüldü olarak işaretle"
          busy={resolve.isPending}
          onPress={() => resolve.mutate({ id: String(alarm.id), data: { resolution: "mobil" } })}
        />
      ) : null}
    </Card>
  );
}

export default function AlarmsScreen() {
  const role = useSession((s) => s.user?.role);
  const alarms = useListAlarms({ state: "open" }, { query: { refetchInterval: 5_000 } });
  const items = alarms.data?.items ?? [];
  return (
    <FlatList
      testID="alarm-list"
      className="flex-1 bg-bg"
      data={items}
      keyExtractor={(a) => String(a.id)}
      contentContainerClassName="gap-3 p-4"
      refreshControl={<RefreshControl refreshing={alarms.isRefetching} onRefresh={() => void alarms.refetch()} />}
      ListHeaderComponent={alarms.error ? <ErrorText>{errorText(alarms.error)}</ErrorText> : undefined}
      renderItem={({ item }) => <AlarmRow alarm={item} canResolve={hasRole(role, "operator")} />}
      ListEmptyComponent={alarms.isLoading ? undefined : <Empty>Açık alarm yok.</Empty>}
    />
  );
}
