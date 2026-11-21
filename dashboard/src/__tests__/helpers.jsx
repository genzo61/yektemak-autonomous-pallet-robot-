import React from "react";
import { render } from "@testing-library/react";
import { vi } from "vitest";
import { AuthProvider } from "../app/auth.jsx";
import { I18nProvider } from "../app/i18n.jsx";
import { LiveProvider } from "../app/live.js";
import { ToastProvider } from "../components/Toasts.jsx";

export const NOW = 1_800_000_000_000;

export function liveState(over = {}) {
  return {
    scenario: "factory", mode: "manual", auto: false, dispatch_enabled: true, dispatch_paused_reason: null,
    robots: [
      { name: "robot1", state: "idle", estop: false, battery: 88, x: 1, y: 1, yaw: 0, loaded: false, tasks_done: 3, home: "CH_1" },
      { name: "robot2", state: "busy", estop: false, battery: 25, x: 5, y: 2, yaw: 1, loaded: true, pallet: "pallet_2",
        task_id: "T2", tasks_done: 1, home: "CH_2" },
    ],
    tasks: [], stations: [], alarms: [], pallets: [], events: [], locks: {}, holds: {}, stats: { done: 0 },
    ...over,
  };
}

export function live(over = {}) {
  return { status: "bagli", plans: {}, lastUpdate: NOW - 500, now: NOW,
           ageMs: 500, stale: false, ...over, state: liveState(over.state) };
}

export function renderUi(ui, { role = "operator", liveValue = live(), lang = "tr" } = {}) {
  const user = role ? { user: `${role}-user`, role, via: "session" } : null;
  return render(
    <I18nProvider initial={lang}>
      <ToastProvider>
        <AuthProvider initialUser={user}>
          <LiveProvider value={liveValue}>{ui}</LiveProvider>
        </AuthProvider>
      </ToastProvider>
    </I18nProvider>,
  );
}

export function mockFetch(handler) {
  const fn = vi.fn(async (url, opts = {}) => {
    const { status = 200, body = {} } = (await handler(url, opts)) || {};
    return { ok: status < 400, status, text: async () => JSON.stringify(body) };
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}
