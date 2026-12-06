// Ongoruler: ML ozet KPI'lari, oneriler, talep tahmini, anomali ve batarya sagligi (salt okunur).
import { RefreshControl, ScrollView, Text, View } from "react-native";
import type { DemandForecast } from "@/api/generated/model";
import { useGetBatteryHealth, useGetDemandForecast, useGetInsightsSummary, useListAnomalies } from "@/api/generated/movera";
import { Badge, Card, Empty, ErrorText } from "@/components/ui";
import { errorText, type Tone } from "@/lib/format";

const REFRESH = { query: { refetchInterval: 60_000 } };
const SEV: Record<string, { tone: Tone; label: string }> = {
  critical: { tone: "err", label: "Kritik" },
  warning: { tone: "warn", label: "Uyarı" },
  info: { tone: "info", label: "Bilgi" },
};
const LEVEL: Record<string, { tone: Tone; label: string }> = {
  anomaly: { tone: "err", label: "Anomali" },
  warning: { tone: "warn", label: "Uyarı" },
  normal: { tone: "ok", label: "Normal" },
};
const BATTERY: Record<string, { tone: Tone; label: string }> = {
  good: { tone: "ok", label: "İyi" },
  watch: { tone: "warn", label: "İzle" },
  replace: { tone: "err", label: "Değiştir" },
  insufficient_data: { tone: "muted", label: "Veri yok" },
};
const METHOD: Record<string, string> = {
  holt_winters: "Holt-Winters",
  profile_regression: "Profil regresyonu",
  seasonal_naive: "Mevsimsel naif",
  mean: "Ortalama",
};

export const fmt = (v: number | null | undefined, digits = 1) =>
  v == null ? "–" : v.toLocaleString("tr-TR", { maximumFractionDigits: digits });
const hour = (iso: string) => new Date(iso).toLocaleTimeString("tr-TR", { hour: "2-digit" });

function Stat({ value, label, alert }: { value: string; label: string; alert?: boolean }) {
  return (
    <View className="min-w-[46%] flex-1 rounded-xl border border-border bg-surface p-3">
      <Text className={alert ? "text-2xl font-bold text-err" : "text-2xl font-bold text-fg"}>{value}</Text>
      <Text className="text-xs text-muted">{label}</Text>
    </View>
  );
}

/** Sonraki 12 saatin tahmini: basit dikey cubuklar (View tabanli, SVG bagimliligi yok). */
export function ForecastBars({ data }: { data: DemandForecast }) {
  const pts = data.forecast.slice(0, 12);
  const max = Math.max(1, ...pts.map((p) => p.high));
  return (
    <View accessibilityLabel="Talep tahmini grafiği" className="h-32 flex-row items-end gap-1">
      {pts.map((p) => (
        <View key={p.hour} className="flex-1 items-center gap-1">
          <View className="w-full justify-end" style={{ height: 96 }}>
            <View className="w-full rounded-t bg-primary" style={{ height: Math.max(2, (p.orders / max) * 96) }} />
          </View>
          <Text className="text-[10px] text-muted">{hour(p.hour)}</Text>
        </View>
      ))}
    </View>
  );
}

export default function InsightsScreen() {
  const summary = useGetInsightsSummary(REFRESH);
  const forecast = useGetDemandForecast({ hours: 12 }, REFRESH);
  const anomalies = useListAnomalies(REFRESH);
  const battery = useGetBatteryHealth(REFRESH);
  const s = summary.data;
  const k = s?.kpis;
  const refreshing = summary.isRefetching || anomalies.isRefetching;
  const refresh = () => {
    void summary.refetch();
    void forecast.refetch();
    void anomalies.refetch();
    void battery.refetch();
  };
  return (
    <ScrollView
      testID="insights"
      className="flex-1 bg-bg"
      contentContainerClassName="gap-3 p-4"
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={refresh} />}
    >
      {summary.error ? <ErrorText>{errorText(summary.error)}</ErrorText> : null}
      {!s ? (
        summary.isLoading ? <Empty>Yükleniyor…</Empty> : null
      ) : (
        <>
          {s.demo ? <Badge tone="info">Demo verisi (sentetik geçmiş)</Badge> : null}
          <View className="flex-row flex-wrap gap-2">
            <Stat value={fmt(k?.orders_next_24h, 0)} label={`24 saat sipariş tahmini · ${METHOD[k?.forecast_method ?? "mean"]}`} />
            <Stat value={k?.eta_mae_s != null ? `${fmt(k.eta_mae_s)} sn` : "–"} label="ETA hatası (MAE)" />
            <Stat value={`${k?.anomalies ?? 0} / ${k?.warnings ?? 0}`} label="anomali / uyarı" alert={!!k?.anomalies} />
            <Stat value={`${k?.recommended_robots ?? "–"} / ${k?.current_robots ?? 0}`} label="önerilen / mevcut robot" />
          </View>

          <Text className="mt-2 text-base font-semibold text-fg">Öneriler</Text>
          {s.recommendations.length === 0 ? <Empty>Öneri yok, filo normal çalışıyor.</Empty> : null}
          {s.recommendations.map((r, i) => (
            <Card key={`${r.kind}-${r.robot ?? i}`} className="gap-1">
              <Badge tone={SEV[r.severity]?.tone ?? "info"}>{SEV[r.severity]?.label ?? r.severity}</Badge>
              <Text className="font-semibold text-fg">{r.title}</Text>
              {r.text ? <Text className="text-sm text-muted">{r.text}</Text> : null}
            </Card>
          ))}
        </>
      )}

      {forecast.data && forecast.data.forecast.length ? (
        <Card className="gap-2">
          <Text className="font-semibold text-fg">Talep tahmini (sonraki 12 saat)</Text>
          <ForecastBars data={forecast.data} />
          {forecast.data.peak ? (
            <Text className="text-sm text-muted">
              Tepe {hour(forecast.data.peak.hour)}:00 · ~{fmt(forecast.data.peak.orders)} sipariş/saat
            </Text>
          ) : null}
        </Card>
      ) : null}

      {anomalies.data?.robots.length ? (
        <Card className="gap-2">
          <Text className="font-semibold text-fg">Anomali tespiti</Text>
          {anomalies.data.robots.map((a) => (
            <View key={a.robot} className="flex-row items-center justify-between gap-2 border-t border-border pt-2">
              <View className="flex-1">
                <Text className="text-fg">{a.robot}</Text>
                {a.findings[0] ? <Text className="text-xs text-muted">{a.findings[0].text}</Text> : null}
              </View>
              <Text className="text-xs text-muted">skor {fmt(a.score)}</Text>
              <Badge tone={LEVEL[a.level]?.tone ?? "muted"}>{LEVEL[a.level]?.label ?? a.level}</Badge>
            </View>
          ))}
        </Card>
      ) : null}

      {battery.data?.robots.length ? (
        <Card className="gap-2">
          <Text className="font-semibold text-fg">Batarya sağlığı</Text>
          {battery.data.robots.map((b) => (
            <View key={b.robot} className="flex-row items-center justify-between gap-2 border-t border-border pt-2">
              <View className="flex-1">
                <Text className="text-fg">{b.robot}</Text>
                <Text className="text-xs text-muted">
                  {b.trend_per_day != null ? `${fmt(b.trend_per_day, 2)}/gün` : "eğilim yok"}
                  {b.days_to_eol != null ? ` · %80 eşiğine ~${fmt(b.days_to_eol, 0)} gün` : ""}
                </Text>
              </View>
              <Text className="font-semibold text-fg">{b.soh != null ? `%${fmt(b.soh)}` : "–"}</Text>
              <Badge tone={BATTERY[b.status]?.tone ?? "muted"}>{BATTERY[b.status]?.label ?? b.status}</Badge>
            </View>
          ))}
        </Card>
      ) : null}
    </ScrollView>
  );
}
