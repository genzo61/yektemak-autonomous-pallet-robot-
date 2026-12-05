import { useRouter } from "expo-router";
import { ScrollView } from "react-native";
import BackendForm from "@/screens/BackendForm";

export default function BackendModal() {
  const router = useRouter();
  return (
    <ScrollView className="flex-1 bg-bg" contentContainerClassName="p-6">
      <BackendForm onSaved={() => router.back()} />
    </ScrollView>
  );
}
