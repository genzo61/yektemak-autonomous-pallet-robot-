// Canli filo durumu (rosbridge, SADECE OKUMA). Komutlar API v2 uzerinden gider.
//   /fleet/state (2 Hz)  /<robot>/plan  /fleet/metrics  /fleet/perception  /fleet/light_status
import { createContext, createElement, useContext, useEffect, useRef, useState } from "react";

export const STALE_MS = 3000;
const LiveContext = createContext(null);

const rosUrl = () => {
  const q = new URLSearchParams(window.location.search).get("ros");
  return q || `ws://${window.location.hostname || "localhost"}:9090`;
};

export function computeStale(status, lastUpdate, now) {
  const ageMs = lastUpdate ? now - lastUpdate : null;
  return { ageMs, stale: status !== "bagli" || ageMs == null || ageMs > STALE_MS };
}

export function useRosFleet() {
  const [status, setStatus] = useState("baglaniyor");
  const [state, setState] = useState(null);
  const [lastUpdate, setLastUpdate] = useState(null);
  const [plans, setPlans] = useState({});
  const [metrics, setMetrics] = useState(null);
  const [perception, setPerception] = useState(null);
  const [lightStatus, setLightStatus] = useState(null);
  const [now, setNow] = useState(Date.now());
  const rosRef = useRef(null);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, []);

  useEffect(() => {
    let closed = false;
    let retry;
    let ROSLIB;
    const planSubs = {};
    const sub = (ros, name, type, rate, fn) => {
      const t = new ROSLIB.Topic({ ros, name, messageType: type, throttle_rate: rate });
      t.subscribe(fn);
      return t;
    };
    const json = (setter) => (m) => { try { setter(JSON.parse(m.data)); } catch (_) { /* bozuk */ } };
    const connect = async () => {
      ROSLIB = ROSLIB || (await import("roslib")).default;
      if (closed) return;
      const ros = new ROSLIB.Ros({ url: rosUrl() });
      rosRef.current = ros;
      ros.on("connection", () => setStatus("bagli"));
      ros.on("error", () => setStatus("hata"));
      ros.on("close", () => {
        setStatus("kopuk");
        Object.keys(planSubs).forEach((k) => delete planSubs[k]);
        if (!closed) retry = setTimeout(connect, 2000);
      });
      sub(ros, "/fleet/state", "std_msgs/String", 400, (m) => {
        let s;
        try { s = JSON.parse(m.data); } catch (_) { return; }
        setState(s);
        setLastUpdate(Date.now());
        for (const r of s.robots || []) {
          if (planSubs[r.name]) continue;
          planSubs[r.name] = sub(ros, `/${r.name}/plan`, "nav_msgs/Path", 1000, (p) => {
            const pts = p.poses.filter((_, i) => i % 4 === 0).map((ps) => [ps.pose.position.x, ps.pose.position.y]);
            setPlans((old) => ({ ...old, [r.name]: { pts, t: Date.now() } }));
          });
        }
      });
      sub(ros, "/fleet/metrics", "std_msgs/String", 1000, json(setMetrics));
      sub(ros, "/fleet/perception", "std_msgs/String", 500, json(setPerception));
      sub(ros, "/fleet/light_status", "std_msgs/String", 1000, json(setLightStatus));
    };
    connect();
    return () => { closed = true; clearTimeout(retry); rosRef.current && rosRef.current.close(); };
  }, []);

  return { status, state, plans, metrics, perception, lightStatus, lastUpdate, now,
           ...computeStale(status, lastUpdate, now) };
}

export function LiveProvider({ value, children }) {
  return createElement(LiveContext.Provider, { value }, children);
}

export function RosLiveProvider({ children }) {
  const live = useRosFleet();
  return createElement(LiveContext.Provider, { value: live }, children);
}

export function useLive() {
  return useContext(LiveContext) || { status: "baglaniyor", state: null, plans: {}, stale: true, now: Date.now() };
}
