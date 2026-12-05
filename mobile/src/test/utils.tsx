import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react-native";
import type { ReactElement } from "react";
import { configureApi } from "@/api/fetcher";
import type { LiveState } from "@/api/live";
import { LiveContext } from "@/components/LiveProvider";
import type { Live } from "@/lib/live";
import { useSession, type SessionUser } from "@/store/session";

export const BASE = "http://fleet.test:8091";

export const liveState: LiveState = {
  t: 100,
  mode: "manual",
  robots: [
    { name: "robot1", state: "busy", battery: 87.4, loaded: true, pallet: "P-0001", task_id: "T-7", step: "drop" },
    { name: "robot2", state: "charging", battery: 31, estop: false },
  ],
  alarms: [{ id: 1, level: "warn", message: "Batarya dusuk", resolved: null }],
};

export const live = (over: Partial<Live> = {}): Live => ({ status: "live", state: liveState, updatedAt: 1, ...over });

const clients: QueryClient[] = [];
afterEach(() => {
  clients.splice(0).forEach((c) => c.clear());
});

type Opts = { user?: SessionUser | null; liveValue?: Live };

export async function renderUi(ui: ReactElement, { user = { user: "ops", role: "operator" }, liveValue = live() }: Opts = {}) {
  configureApi({ baseUrl: BASE, apiKey: null });
  useSession.setState({ user, checked: true });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } },
  });
  clients.push(client);
  const result = await render(
    <QueryClientProvider client={client}>
      <LiveContext.Provider value={liveValue}>{ui}</LiveContext.Provider>
    </QueryClientProvider>,
  );
  return { ...result, client };
}

type Handler = (url: string, init: RequestInit) => { status?: number; body?: unknown } | undefined;

/** global.fetch sahtesi: handler {status, body} dondurur (tanimsiz: 404). */
export function mockFetch(handler: Handler) {
  const fn = jest.fn(async (url: string, init: RequestInit = {}) => {
    const r = handler(url, init) ?? { status: 404, body: { error: { code: "NOT_FOUND" } } };
    const status = r.status ?? 200;
    return {
      ok: status >= 200 && status < 300,
      status,
      text: async () => (r.body === undefined ? "" : JSON.stringify(r.body)),
    } as Response;
  });
  global.fetch = fn as unknown as typeof fetch;
  return fn;
}

export const bodyOf = (init?: RequestInit) => (init?.body ? JSON.parse(String(init.body)) : undefined);
