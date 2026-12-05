// Canli filo durumu: /api/v2/ws'ye baglanir, kopunca artan gecikmeyle yeniden dener.
import { useEffect, useState } from "react";
import { liveUrl } from "@/api/fetcher";
import { parseLiveMessage, type LiveState } from "@/api/live";

export type LiveStatus = "connecting" | "live" | "offline" | "unauthorized";

export type Live = { status: LiveStatus; state: LiveState | null; updatedAt: number | null };

export function useFleetLive(enabled: boolean, deps: unknown[] = []): Live {
  const [live, setLive] = useState<Live>({ status: "connecting", state: null, updatedAt: null });

  useEffect(() => {
    if (!enabled) return;
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;
    let stopped = false;

    const connect = () => {
      setLive((l) => ({ ...l, status: l.state ? l.status : "connecting" }));
      ws = new WebSocket(liveUrl());
      ws.onopen = () => {
        attempt = 0;
      };
      ws.onmessage = (ev: MessageEvent) => {
        const msg = parseLiveMessage(String(ev.data));
        if (!msg) return;
        if (msg.type === "hello") setLive((l) => ({ ...l, status: "live" }));
        else if (msg.type === "fleet.state")
          setLive({ status: "live", state: msg.data as LiveState, updatedAt: Date.now() });
      };
      ws.onclose = (ev: CloseEvent) => {
        if (stopped) return;
        if (ev.code === 4401 || ev.code === 4403) {
          setLive((l) => ({ ...l, status: "unauthorized" }));
          return;
        }
        setLive((l) => ({ ...l, status: "offline" }));
        attempt += 1;
        timer = setTimeout(connect, Math.min(1000 * 2 ** (attempt - 1), 15000));
      };
    };
    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, ...deps]);

  return live;
}
