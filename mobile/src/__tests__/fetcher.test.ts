import { apiFetch, ApiError, configureApi, liveUrl, setUnauthorizedHandler } from "@/api/fetcher";
import { parseLiveMessage } from "@/api/live";
import { mockFetch } from "@/test/utils";

afterEach(() => {
  configureApi({ baseUrl: "", apiKey: null });
  setUnauthorizedHandler(null);
});

test("kok adres ve CSRF basligiyla istek atar, bos govdede Content-Type gondermez", async () => {
  configureApi({ baseUrl: "http://h:8091///" });
  const f = mockFetch(() => ({ body: { ok: true } }));
  await expect(apiFetch("/api/v2/healthz", { headers: { "Content-Type": "application/json" } })).resolves.toEqual({ ok: true });
  const [url, init] = f.mock.calls[0]!;
  expect(url).toBe("http://h:8091/api/v2/healthz");
  expect(init!.headers).toMatchObject({ "X-Requested-With": "movera-mobile", Accept: "application/json" });
  expect(init!.headers).not.toHaveProperty("Content-Type");
  expect(init!.headers).not.toHaveProperty("Authorization");
  expect(init!.credentials).toBe("include");
});

test("API anahtari varsa Bearer ekler (giris uclari haric) ve WS adresine access_token koyar", async () => {
  configureApi({ baseUrl: "https://fleet.example", apiKey: "mv_abc/1" });
  const f = mockFetch(() => ({ body: {} }));
  await apiFetch("/api/v2/robots");
  await apiFetch("/api/v2/auth/login", { method: "POST", body: "{}" });
  await apiFetch("/api/v2/auth/me");
  expect(f.mock.calls[0]![1]!.headers).toMatchObject({ Authorization: "Bearer mv_abc/1" });
  expect(f.mock.calls[1]![1]!.headers).not.toHaveProperty("Authorization");
  expect(f.mock.calls[0]![1]!.credentials).toBe("omit");
  expect(f.mock.calls[2]![1]!.headers).toMatchObject({ Authorization: "Bearer mv_abc/1" });
  expect(liveUrl()).toBe("wss://fleet.example/api/v2/ws?access_token=mv_abc%2F1");
  configureApi({ apiKey: null });
  expect(liveUrl()).toBe("wss://fleet.example/api/v2/ws");
});

test("hata govdesini ApiError'a cevirir, 401'de oturum kapatma isleyicisini cagirir", async () => {
  configureApi({ baseUrl: "http://h" });
  const onUnauth = jest.fn();
  setUnauthorizedHandler(onUnauth);
  mockFetch(() => ({ status: 422, body: { error: { code: "INVALID_FIELD", message: "pick", field: "pick" } } }));
  const err = await apiFetch("/api/v2/orders").catch((e: unknown) => e);
  expect(err).toBeInstanceOf(ApiError);
  expect(err).toMatchObject({ status: 422, code: "INVALID_FIELD", field: "pick", message: "pick" });

  mockFetch(() => ({ status: 401, body: { error: { code: "UNAUTHORIZED" } } }));
  await expect(apiFetch("/api/v2/auth/login", { method: "POST" })).rejects.toMatchObject({ code: "UNAUTHORIZED" });
  expect(onUnauth).not.toHaveBeenCalled();
  await expect(apiFetch("/api/v2/robots")).rejects.toMatchObject({ status: 401 });
  expect(onUnauth).toHaveBeenCalledTimes(1);
});

test("ag hatasi ve ayarlanmamis backend", async () => {
  await expect(apiFetch("/x")).rejects.toMatchObject({ code: "NO_BACKEND" });
  configureApi({ baseUrl: "http://h" });
  global.fetch = jest.fn(async () => {
    throw new Error("offline");
  }) as unknown as typeof fetch;
  await expect(apiFetch("/x")).rejects.toMatchObject({ status: 0, code: "NETWORK", message: "offline" });
});

test("canli mesajlar dogrulanir", () => {
  expect(parseLiveMessage('{"type":"fleet.state","data":{"robots":[]}}')).toEqual({ type: "fleet.state", data: { robots: [] } });
  expect(parseLiveMessage('{"type":"hello","data":{"user":"ops","role":"operator"}}')?.type).toBe("hello");
  expect(parseLiveMessage('{"type":"bilinmeyen","data":{}}')).toBeNull();
  expect(parseLiveMessage("{bozuk")).toBeNull();
});
