import { createMemoryHistory } from "@tanstack/react-router";
import { describe, expect, it } from "vitest";
import { ApiError, apiFetch, setBaseUrl } from "@/api/fetcher";
import { parseLiveMessage } from "@/api/live";
import { format } from "@/app/i18n";
import { computeStale } from "@/app/live";
import { makeRouter, ROUTES } from "@/app/router";
import en from "@/i18n/en";
import tr from "@/i18n/tr";
import { mockFetch } from "@/test/helpers";

describe("i18n", () => {
  it("TR ve EN ayni anahtarlara sahip, bos metin yok", () => {
    expect(Object.keys(en).sort()).toEqual(Object.keys(tr).sort());
    for (const d of [tr, en]) for (const [k, v] of Object.entries(d)) expect(v.trim(), k).not.toBe("");
  });
  it("degisken yerlestirme ve eksik anahtarda geri donus", () => {
    expect(format("en", "estop.band", { robots: "Robot 1" })).toBe("EMERGENCY STOP ACTIVE: Robot 1");
    expect(format("tr", "yok.anahtar")).toBe("yok.anahtar");
  });
});

describe("yardimcilar", () => {
  it("bayatlik: 3 sn esigi ve baglanti durumu", () => {
    expect(computeStale("bagli", 1000, 3500).stale).toBe(false);
    expect(computeStale("bagli", 1000, 4100).stale).toBe(true);
    expect(computeStale("kopuk", 1000, 1200).stale).toBe(true);
    expect(computeStale("bagli", null, 1200).stale).toBe(true);
  });

  it("yonlendirici: ekranlar, siparis parametresi, bilinmeyen yol", async () => {
    const at = async (path: string) => {
      const router = makeRouter(createMemoryHistory({ initialEntries: [path] }));
      await router.load();
      return router.state;
    };
    for (const r of ROUTES) expect((await at(r)).location.pathname).toBe(r);
    const s = await at("/orders/T12");
    expect(s.matches.at(-1)?.params).toEqual({ id: "T12" });
    expect((await at("/")).location.pathname).toBe("/overview");
    expect((await at("/bilinmeyen")).location.pathname).toBe("/overview");
  });

  it("canli mesaj Zod ile dogrulanir", () => {
    expect(parseLiveMessage('{"type":"robot.plan","robot":"robot1","data":{"pts":[[1,2]]}}')).toEqual(
      { type: "robot.plan", robot: "robot1", data: { pts: [[1, 2]] } });
    expect(parseLiveMessage('{"type":"robot.plan","data":{}}')).toBeNull();
    expect(parseLiveMessage("bozuk")).toBeNull();
    expect(parseLiveMessage('{"type":"bilinmeyen","data":{}}')).toBeNull();
  });
});

describe("API istemcisi", () => {
  it("hata govdesi ApiError'a cevrilir, kok adres eklenir", async () => {
    const fetch = mockFetch(() => ({ status: 409, body: { error: { code: "PICK_EMPTY", message: "yok", field: "pick" } } }));
    setBaseUrl("http://filo:8091/");
    const err = await apiFetch("/api/v2/orders", { method: "POST", body: "{}" }).catch((e: unknown) => e);
    setBaseUrl("");
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "PICK_EMPTY", field: "pick" });
    expect(fetch.mock.calls[0][0]).toBe("http://filo:8091/api/v2/orders");
  });
  it("ag hatasi NETWORK kodu", async () => {
    globalThis.fetch = (() => Promise.reject(new Error("kapali"))) as typeof fetch;
    await expect(apiFetch("/api/v2/robots")).rejects.toMatchObject({ code: "NETWORK", status: 0 });
  });
});
