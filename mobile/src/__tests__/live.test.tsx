import { act, renderHook } from "@testing-library/react-native";
import { configureApi } from "@/api/fetcher";
import { useFleetLive } from "@/lib/live";

class FakeWs {
  static all: FakeWs[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  closed = false;
  constructor(public url: string) {
    FakeWs.all.push(this);
  }
  close() {
    this.closed = true;
  }
  emit(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

beforeEach(() => {
  FakeWs.all = [];
  (global as unknown as { WebSocket: unknown }).WebSocket = FakeWs;
  configureApi({ baseUrl: "http://fleet:8091", apiKey: null });
  jest.useFakeTimers();
});
afterEach(() => jest.useRealTimers());

test("baglanir, durumu gunceller, kopunca yeniden dener", async () => {
  const { result, unmount } = await renderHook(() => useFleetLive(true));
  expect(result.current.status).toBe("connecting");
  const ws = FakeWs.all[0]!;
  expect(ws.url).toBe("ws://fleet:8091/api/v2/ws");

  await act(async () => {
    ws.onopen?.();
    ws.emit({ type: "hello", data: { user: "ops", role: "operator" } });
  });
  expect(result.current.status).toBe("live");
  await act(async () => ws.emit({ type: "fleet.state", data: { robots: [{ name: "robot1", state: "idle" }] } }));
  expect(result.current.state?.robots?.[0]?.name).toBe("robot1");

  await act(async () => ws.onclose?.({ code: 1006 }));
  expect(result.current.status).toBe("offline");
  expect(result.current.state).not.toBeNull(); // son durum korunur
  await act(async () => {
    jest.advanceTimersByTime(1000);
  });
  expect(FakeWs.all).toHaveLength(2);

  await unmount();
  expect(FakeWs.all[1]!.closed).toBe(true);
});

test("4401 ile kapanirsa yetkisiz olur ve yeniden denemez; kapaliyken baglanmaz", async () => {
  const { result } = await renderHook(() => useFleetLive(true));
  await act(async () => FakeWs.all[0]!.onclose?.({ code: 4401 }));
  expect(result.current.status).toBe("unauthorized");
  await act(async () => {
    jest.advanceTimersByTime(20000);
  });
  expect(FakeWs.all).toHaveLength(1);

  FakeWs.all = [];
  await renderHook(() => useFleetLive(false));
  expect(FakeWs.all).toHaveLength(0);
});
