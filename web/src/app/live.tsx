// Canli filo durumu: filo backend'inin WebSocket'i (/api/v2/ws, SADECE OKUMA, ayni koken + oturum cerezi).
// Komutlar REST API v2 uzerinden gider (docs/api/asyncapi.yaml).
import { createContext, type ReactNode, useContext, useEffect, useRef, useState } from "react";
import {
  type FleetMetrics,
  type FleetPerception,
  type FleetState,
  type LightStatus,
  parseLiveMessage,
  type Plan,
} from "@/api/live";

export const STALE_MS = 3000;
export type ConnStatus = "baglaniyor" | "bagli" | "kopuk" | "hata";

export interface Live {
  status: ConnStatus;
  state: FleetState | null;
  plans: Record<string, Plan>;
  metrics?: FleetMetrics | null;
  perception?: FleetPerception | null;
  lightStatus?: LightStatus | null;
  lastUpdate?: number | null;
  now: number;
  ageMs?: number | null;
  stale: boolean;
}

const LiveContext = createContext<Live | null>(null);
const OFFLINE: Live = { status: "baglaniyor", state: null, plans: {}, stale: true, now: 0 };

export const liveUrl = () => {
  const q = new URLSearchParams(window.location.search).get("ws");
  if (q) return q;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host || "localhost:8080"}/api/v2/ws`;
};

export function computeStale(status: ConnStatus, lastUpdate: number | null | undefined, now: number) {
  const ageMs = lastUpdate ? now - lastUpdate : null;
  return { ageMs, stale: status !== "bagli" || ageMs == null || ageMs > STALE_MS };
}

export function useFleetLive(): Live {
  const [status, setStatus] = useState<ConnStatus>("baglaniyor");
  const [state, setState] = useState<FleetState | null>(null);
  const [lastUpdate, setLastUpdate] = useState<number | null>(null);
  const [plans, setPlans] = useState<Record<string, Plan>>({});
  const [metrics, setMetrics] = useState<FleetMetrics | null>(null);
  const [perception, setPerception] = useState<FleetPerception | null>(null);
  const [lightStatus, setLightStatus] = useState<LightStatus | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let closed = false;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const connect = () => {
      if (closed) return;
      const ws = new WebSocket(liveUrl());
      wsRef.current = ws;
      ws.onopen = () => setStatus("bagli");
      ws.onerror = () => setStatus("hata");
      ws.onclose = () => {
        setStatus("kopuk");
        if (!closed) retry = setTimeout(connect, 2000);
      };
      ws.onmessage = (ev: MessageEvent<string>) => {
        const m = parseLiveMessage(ev.data);
        if (!m) return;
        switch (m.type) {
          case "fleet.state":
            setState(m.data as FleetState);
            setLastUpdate(Date.now());
            break;
          case "robot.plan":
            setPlans((old) => ({ ...old, [m.robot]: { pts: m.data?.pts || [], t: Date.now() } }));
            break;
          case "fleet.metrics":
            setMetrics(m.data as FleetMetrics);
            break;
          case "fleet.perception":
            setPerception(m.data as FleetPerception);
            break;
          case "fleet.light_status":
            setLightStatus(m.data as LightStatus);
            break;
          default:
            break;
        }
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(retry);
      wsRef.current?.close();
    };
  }, []);

  return { status, state, plans, metrics, perception, lightStatus, lastUpdate, now, ...computeStale(status, lastUpdate, now) };
}

export function LiveProvider({ value, children }: { value: Live; children: ReactNode }) {
  return <LiveContext.Provider value={value}>{children}</LiveContext.Provider>;
}

export function FleetLiveProvider({ children }: { children: ReactNode }) {
  const live = useFleetLive();
  return <LiveContext.Provider value={live}>{children}</LiveContext.Provider>;
}

export function useLive(): Live {
  return useContext(LiveContext) || OFFLINE;
}
