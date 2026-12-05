export const STATE_LABELS: Record<string, string> = {
  idle: "Boşta",
  busy: "Görevde",
  charging: "Şarjda",
  estop: "Acil durdu",
  offline: "Çevrimdışı",
  error: "Hata",
};
export const stateLabel = (s: string) => STATE_LABELS[s] ?? s;

export type Tone = "ok" | "warn" | "err" | "muted" | "info";
export function stateTone(s: string, estop?: boolean): Tone {
  if (estop || s === "estop" || s === "error") return "err";
  if (s === "offline") return "muted";
  if (s === "charging") return "warn";
  if (s === "busy") return "info";
  return "ok";
}

export const levelTone = (level: string): Tone => (level === "critical" || level === "error" ? "err" : level === "warn" || level === "warning" ? "warn" : "info");

export function fmtTime(sec?: number | null): string {
  if (!sec) return "–";
  const d = new Date(sec * 1000);
  return d.toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export const fmtBattery = (b?: number) => (b == null ? "–" : `%${Math.round(b)}`);

export function errorText(e: unknown): string {
  const code = (e as { code?: string })?.code;
  const map: Record<string, string> = {
    INVALID_CREDENTIALS: "Kullanıcı adı ya da parola hatalı.",
    TOO_MANY_ATTEMPTS: "Çok fazla deneme. 1 dakika sonra tekrar deneyin.",
    NETWORK: "Backend'e ulaşılamıyor. Ayarlar'daki adresi kontrol edin.",
    NO_BACKEND: "Backend adresi ayarlanmadı.",
    FORBIDDEN: "Bu işlem için yetkiniz yok.",
  };
  if (code && map[code]) return map[code];
  return (e as Error)?.message || "Beklenmeyen hata";
}
