import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRootRoute, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, render } from "@testing-library/react";
import type { ReactNode } from "react";
import { vi } from "vitest";
import type { FleetState } from "@/api/live";
import { AuthProvider, type Role } from "@/app/auth";
import { I18nProvider, type Lang } from "@/app/i18n";
import { type Live, LiveProvider } from "@/app/live";
import { ToastProvider } from "@/components/Toasts";

export const NOW = 1_800_000_000_000;

export function liveState(over: Partial<FleetState> = {}): FleetState {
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

export function live(over: Partial<Omit<Live, "state">> & { state?: Partial<FleetState> } = {}): Live {
  return { status: "bagli", plans: {}, lastUpdate: NOW - 500, now: NOW, ageMs: 500, stale: false, ...over,
           state: liveState(over.state) };
}

/** Uygulama saglayicilari + bellek gecmisli TanStack Router icinde cizer (Link/useNavigate calisir). */
export async function renderUi(ui: ReactNode, { role = "operator", liveValue = live(), lang = "tr", path = "/" }: {
  role?: Role | null; liveValue?: Live; lang?: Lang; path?: string } = {}) {
  const user = role ? { user: `${role}-user`, role, via: "session" } : null;
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } } });
  const rootRoute = createRootRoute({ component: () => <>{ui}</> });
  const router = createRouter({ routeTree: rootRoute, history: createMemoryHistory({ initialEntries: [path] }) });
  await router.load();
  let result!: ReturnType<typeof render>;
  await act(async () => {
    result = render(
      <QueryClientProvider client={qc}>
        <I18nProvider initial={lang}>
          <ToastProvider>
            <AuthProvider initialUser={user}>
              <LiveProvider value={liveValue}>
                <RouterProvider router={router} />
              </LiveProvider>
            </AuthProvider>
          </ToastProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );
  });
  return result;
}

type Handler = (url: string, opts: RequestInit & { headers: Record<string, string>; body?: string }) =>
  { status?: number; body?: unknown } | void | Promise<{ status?: number; body?: unknown } | void>;

export function mockFetch(handler: Handler) {
  const fn = vi.fn(async (url: string, opts: RequestInit = {}) => {
    const { status = 200, body = {} } = (await handler(url, opts as Parameters<Handler>[1])) || {};
    return { ok: status < 400, status, text: async () => JSON.stringify(body) };
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** fetch cagrisinin (url, istek) ikilisi */
export const call = (fn: ReturnType<typeof mockFetch>, i: number) =>
  fn.mock.calls[i] as unknown as [string, { method?: string; body: string; headers: Record<string, string> }];
export const calls = (fn: ReturnType<typeof mockFetch>) =>
  fn.mock.calls as unknown as [string, { method?: string; body: string; headers: Record<string, string> }][];
