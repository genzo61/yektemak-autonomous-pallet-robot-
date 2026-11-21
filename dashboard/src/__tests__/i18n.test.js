import { describe, expect, it } from "vitest";
import tr from "../i18n/tr.js";
import en from "../i18n/en.js";
import { computeStale } from "../app/live.js";
import { parse } from "../app/router.js";
import { format } from "../app/i18n.jsx";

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
  it("yonlendirici", () => {
    expect(parse("#/orders/T12")).toEqual({ path: "/orders", params: ["T12"] });
    expect(parse("")).toEqual({ path: "/overview", params: [] });
    expect(parse("#/bilinmeyen").path).toBe("/overview");
  });
});
