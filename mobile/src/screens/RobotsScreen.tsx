import { FlatList, Text, View } from "react-native";
import type { LiveRobot } from "@/api/live";
import { LiveBadge } from "@/components/LiveBadge";
import { useLive } from "@/components/LiveProvider";
import { Badge, Card, Empty } from "@/components/ui";
import { fmtBattery, stateLabel, stateTone } from "@/lib/format";

export function RobotRow({ robot }: { robot: LiveRobot }) {
  const tone = stateTone(robot.state, robot.estop);
  return (
    <Card className="gap-2">
      <View className="flex-row items-center justify-between">
        <Text className="text-lg font-semibold text-fg">{robot.name}</Text>
        <Badge tone={tone}>{robot.estop ? "Acil durdu" : stateLabel(robot.state)}</Badge>
      </View>
      <View className="flex-row flex-wrap gap-x-4 gap-y-1">
        <Text className="text-muted">Batarya: <Text className="text-fg">{fmtBattery(robot.battery)}</Text></Text>
        <Text className="text-muted">Yük: <Text className="text-fg">{robot.loaded ? robot.pallet ?? "var" : "yok"}</Text></Text>
        {robot.task_id ? <Text className="text-muted">Görev: <Text className="text-fg">{robot.task_id}</Text></Text> : null}
        {robot.step ? <Text className="text-muted">Adım: <Text className="text-fg">{robot.step}</Text></Text> : null}
      </View>
    </Card>
  );
}

export default function RobotsScreen() {
  const { state, status } = useLive();
  const robots = state?.robots ?? [];
  return (
    <View className="flex-1 bg-bg">
      <View className="flex-row items-center justify-between px-4 pt-3">
        <Text className="text-muted">{robots.length} robot · mod: {state?.mode ?? "–"}</Text>
        <LiveBadge />
      </View>
      <FlatList
        testID="robot-list"
        data={robots}
        keyExtractor={(r) => r.name}
        contentContainerClassName="gap-3 p-4"
        renderItem={({ item }) => <RobotRow robot={item} />}
        ListEmptyComponent={<Empty>{status === "live" ? "Robot yok." : "Canlı veri bekleniyor…"}</Empty>}
      />
    </View>
  );
}
