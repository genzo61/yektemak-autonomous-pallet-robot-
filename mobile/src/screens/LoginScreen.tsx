import { useRouter } from "expo-router";
import { useState } from "react";
import { KeyboardAvoidingView, Platform, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useLogin } from "@/api/generated/movera";
import { Button, Card, ErrorText, Field } from "@/components/ui";
import { errorText } from "@/lib/format";
import { useSession, type Role } from "@/store/session";
import { useSettings } from "@/store/settings";

export default function LoginScreen() {
  const router = useRouter();
  const signIn = useSession((s) => s.signIn);
  const baseUrl = useSettings((s) => s.baseUrl);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const login = useLogin({
    mutation: { onSuccess: (r) => signIn({ user: r.user, role: r.role as Role }) },
  });
  const submit = () => {
    if (!username || !password) return;
    login.mutate({ data: { username: username.trim(), password } });
  };

  return (
    <SafeAreaView className="flex-1 bg-bg">
      <KeyboardAvoidingView behavior={Platform.OS === "ios" ? "padding" : undefined} className="flex-1 justify-center p-6">
        <Card className="gap-4">
          <View className="gap-1">
            <Text accessibilityRole="header" className="text-2xl font-bold text-fg">
              Movera
            </Text>
            <Text className="text-muted">Operatör girişi</Text>
          </View>
          <Field
            label="Kullanıcı adı"
            testID="login-username"
            autoCapitalize="none"
            autoCorrect={false}
            autoComplete="username"
            value={username}
            onChangeText={setUsername}
          />
          <Field
            label="Parola"
            testID="login-password"
            secureTextEntry
            autoComplete="password"
            value={password}
            onChangeText={setPassword}
            onSubmitEditing={submit}
          />
          {login.error ? <ErrorText>{errorText(login.error)}</ErrorText> : null}
          <Button testID="login-submit" title="Giriş yap" onPress={submit} busy={login.isPending} disabled={!username || !password} />
          <Button testID="login-backend" variant="ghost" title={`Backend: ${baseUrl}`} onPress={() => router.push("/backend")} />
        </Card>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
