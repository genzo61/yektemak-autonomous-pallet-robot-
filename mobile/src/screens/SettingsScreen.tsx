import { useQueryClient } from "@tanstack/react-query";
import Constants from "expo-constants";
import { ScrollView, Text } from "react-native";
import { logout } from "@/api/generated/movera";
import { Button, Card } from "@/components/ui";
import BackendForm from "@/screens/BackendForm";
import { useSession } from "@/store/session";

const ROLE_LABEL: Record<string, string> = { admin: "Yönetici", operator: "Operatör", erp: "ERP" };

export default function SettingsScreen() {
  const qc = useQueryClient();
  const { user, signOut } = useSession();
  const out = async () => {
    try {
      await logout();
    } catch {
      // oturum zaten bitmis olabilir; yerelde yine de cikis yapilir
    }
    qc.clear();
    signOut();
  };
  return (
    <ScrollView className="flex-1 bg-bg" contentContainerClassName="gap-4 p-4">
      <Card className="gap-3">
        <Text className="text-fg">
          {user?.user} · {ROLE_LABEL[user?.role ?? ""] ?? user?.role}
        </Text>
        <Button testID="settings-logout" variant="danger" title="Çıkış yap" onPress={() => void out()} />
      </Card>
      <Card>
        <BackendForm />
      </Card>
      <Text className="text-center text-xs text-muted">Movera {Constants.expoConfig?.version ?? ""}</Text>
    </ScrollView>
  );
}
