import { useLive } from "@/components/LiveProvider";
import { Badge } from "@/components/ui";

const LABEL = { live: "Canlı", connecting: "Bağlanıyor", offline: "Bağlantı yok", unauthorized: "Yetkisiz" } as const;

export function LiveBadge() {
  const { status } = useLive();
  return <Badge tone={status === "live" ? "ok" : status === "connecting" ? "warn" : "err"}>{LABEL[status]}</Badge>;
}
