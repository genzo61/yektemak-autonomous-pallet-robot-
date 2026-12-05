// Canli filo durumu: filo backend'inin WebSocket'i (/api/v2/ws, SADECE OKUMA, ayni koken + oturum
// cerezi). Komutlar REST API v2 uzerinden gider. Mesajlar: {"type": "fleet.state" | "robot.plan" |
// "fleet.metrics" | "fleet.perception" | "fleet.light_status" | "fleet.event" | "hello", "data": ...}
// (docs/api/asyncapi.yaml).
import { createContext, createElement, useContext, useEffect, useRef, useState } from "react";

export const STALE_MS = 3000;
const LiveContext = createContext(null);

export const liveUrl = () => {
  const q = new URLSearchParams(window.location.search).get("ws");
  if (q) return q;
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host || "localhost:8080"}/api/v2/ws`;
};

export function computeStale(status, lastUpdate, now) {
  const ageMs = lastUpdate ? now - lastUpdate : null;
  return { ageMs, stale: status !== "bagli" || ageMs == null || ageMs > STALE_MS };
}

export function useFleetLive() {
  const [status, setStatus] = useState("baglaniyor");
  const [state, setState] = useState(null);
  const [lastUpdate, setLastUpdate] = useState(null);
  const [plans, setPlans] = useState({});
  const [metrics, setMetrics] = useState(null);
  const [perception, setPerception] = useState(null);
  const [lightStatus, setLightStatus] = useState(null);
  const [now, setNow] = useState(Date.now());
  const wsRef = useRef(null);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let closed = false;
    let retry;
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
      ws.onmessage = (ev) => {
        let m;
        try { m = JSON.parse(ev.data); } catch (_) { return; }
        switch (m.type) {
          case "fleet.state": setState(m.data); setLastUpdate(Date.now()); break;
          case "robot.plan":
            setPlans((old) => ({ ...old, [m.robot]: { pts: m.data?.pts || [], t: Date.now() } }));
            break;
          case "fleet.metrics": setMetrics(m.data); break;
          case "fleet.perception": setPerception(m.data); break;
          case "fleet.light_status": setLightStatus(m.data); break;
          default: break;
        }
      };
    };
    connect();
    return () => { closed = true; clearTimeout(retry); wsRef.current && wsRef.current.close(); };
  }, []);

  return { status, state, plans, metrics, perception, lightStatus, lastUpdate, now,
           ...computeStale(status, lastUpdate, now) };
}

export function LiveProvider({ value, children }) {
  return createElement(LiveContext.Provider, { value }, children);
}

export function FleetLiveProvider({ children }) {
  const live = useFleetLive();
  return createElement(LiveContext.Provider, { value: live }, children);
}

export function useLive() {
  return useContext(LiveContext) || { status: "baglaniyor", state: null, plans: {}, stale: true, now: Date.now() };
}
