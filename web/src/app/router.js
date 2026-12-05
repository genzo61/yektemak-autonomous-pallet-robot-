import { useEffect, useState } from "react";

// Hash yonlendirici: #/orders/T12 -> { path: "/orders", params: ["T12"] }
export const ROUTES = ["/overview", "/orders", "/alarms", "/robots", "/inventory", "/integration", "/analytics"];

export function parse(hash) {
  const raw = (hash || "").replace(/^#/, "") || "/overview";
  const parts = raw.split("/").filter(Boolean);
  const path = `/${parts[0] || "overview"}`;
  return { path: ROUTES.includes(path) ? path : "/overview", params: parts.slice(1).map(decodeURIComponent) };
}

export function navigate(to) {
  if (window.location.hash !== `#${to}`) window.location.hash = to;
}

export function useRoute() {
  const [route, setRoute] = useState(() => parse(window.location.hash));
  useEffect(() => {
    const on = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}
