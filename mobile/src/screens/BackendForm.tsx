// Backend adresi ve (istege bagli) API anahtari. Hem girisdeki modalde hem Ayarlar sekmesinde kullanilir.
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Text, View } from "react-native";
import { probeBackend } from "@/api/fetcher";
import { Button, ErrorText, Field } from "@/components/ui";
import { errorText } from "@/lib/format";
import { useSession } from "@/store/session";
import { isValidBaseUrl, useSettings } from "@/store/settings";

export default function BackendForm({ onSaved }: { onSaved?: () => void }) {
  const qc = useQueryClient();
  const { baseUrl, apiKey, setBaseUrl, setApiKey } = useSettings();
  const [url, setUrl] = useState(baseUrl);
  const [key, setKey] = useState(apiKey ?? "");
  const [err, setErr] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const save = async () => {
    setInfo(null);
    if (!isValidBaseUrl(url)) {
      setErr("Geçerli bir adres girin (http://… ya da https://…).");
      return;
    }
    setErr(null);
    setBusy(true);
    try {
      setBaseUrl(url);
      await setApiKey(key);
      qc.clear();
      // Yeni adres/anahtarla oturum yeniden dogrulanir (API anahtari varsa dogrudan giris yapilmis olur)
      useSession.setState({ checked: false, user: null });
      onSaved?.();
      setInfo("Kaydedildi.");
    } finally {
      setBusy(false);
    }
  };

  const test = async () => {
    setInfo(null);
    if (!isValidBaseUrl(url)) {
      setErr("Geçerli bir adres girin (http://… ya da https://…).");
      return;
    }
    setErr(null);
    setBusy(true);
    try {
      const h = await probeBackend(url);
      setInfo(h.ok ? `Bağlantı tamam (sürüm ${h.version}).` : "Backend yanıt verdi ama sağlıksız.");
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <View className="gap-4">
      <Field
        label="Backend adresi"
        testID="settings-url"
        autoCapitalize="none"
        autoCorrect={false}
        keyboardType="url"
        placeholder="http://192.168.1.10:8091"
        value={url}
        onChangeText={setUrl}
      />
      <Field
        label="API anahtarı (isteğe bağlı)"
        testID="settings-apikey"
        autoCapitalize="none"
        autoCorrect={false}
        secureTextEntry
        placeholder="mv_…"
        value={key}
        onChangeText={setKey}
      />
      <Text className="text-sm text-muted">
        API anahtarı girilirse istekler kullanıcı oturumu yerine anahtarla yapılır (Bearer). Anahtar cihazın güvenli
        deposunda saklanır.
      </Text>
      {err ? <ErrorText>{err}</ErrorText> : null}
      {info ? <Text className="text-ok">{info}</Text> : null}
      <View className="flex-row gap-3">
        <View className="flex-1">
          <Button testID="settings-test" variant="ghost" title="Bağlantıyı dene" onPress={test} busy={busy} />
        </View>
        <View className="flex-1">
          <Button testID="settings-save" title="Kaydet" onPress={save} busy={busy} />
        </View>
      </View>
    </View>
  );
}
