import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import OrderDetail, { timelineSteps } from "../screens/OrderDetail.jsx";
import { filterOrders } from "../screens/Orders.jsx";
import { mockFetch, renderUi } from "./helpers.jsx";

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

const order = (over = {}) => ({
  id: "T7", external_ref: "SO-7", source: "erp", state: "running", priority: 7, robot: "robot2", picked: true,
  pick: { kind: "station", station: "IN_1", erp_location: "FAC-IN-01" },
  drop: { kind: "station", station: "ST_3", erp_location: "FAC-ST-03" },
  pallet: { id: "pallet_1", sku: "SKU-1", weight_kg: 300, location: { kind: "robot", robot: "robot2" } },
  failure_code: null, message: "", metadata: {}, created: "2027-01-15T08:00:00Z", deadline: null, ...over,
});
const ev = (type, min) => ({ type, occurred_at: `2027-01-15T08:${String(min).padStart(2, "0")}:00Z`, data: {} });

describe("zaman cizelgesi", () => {
  it("calisan sipariste gelecek adimlar bekliyor", () => {
    const s = timelineSteps(order(), [ev("order.accepted", 0), ev("order.assigned", 1), ev("order.picked", 3)]);
    expect(s.map((x) => [x.type, x.status])).toEqual([
      ["order.accepted", "done"], ["order.assigned", "done"], ["order.picked", "done"], ["order.delivered", "pending"]]);
  });
  it("iptal/hata ile biter", () => {
    const s = timelineSteps(order({ state: "cancelled" }), [ev("order.accepted", 0), ev("order.assigned", 1), ev("order.cancelled", 2)]);
    expect(s.map((x) => x.status)).toEqual(["done", "done", "bad"]);
  });
});

it("filtreler: durum, kaynak, robot", () => {
  const items = [order(), order({ id: "T8", state: "done", source: "operator", robot: "robot1" })];
  expect(filterOrders(items, { states: ["done"], sources: [], robot: "" }).map((o) => o.id)).toEqual(["T8"]);
  expect(filterOrders(items, { states: [], sources: ["erp"], robot: "" }).map((o) => o.id)).toEqual(["T7"]);
  expect(filterOrders(items, { states: [], sources: [], robot: "robot1" }).map((o) => o.id)).toEqual(["T8"]);
});

describe("iptal akisi", () => {
  const backend = (state) => {
    let current = order({ state });
    return mockFetch((url, opts) => {
      if (opts.method === "DELETE") {
        current = order({ state: state === "queued" ? "cancelled" : "cancelling" });
        return { status: state === "queued" ? 200 : 202, body: current };
      }
      if (url.endsWith("/timeline")) return { body: { items: [ev("order.accepted", 0), ev("order.assigned", 1)] } };
      return { body: current };
    });
  };

  it("calisan siparis: uyarili onay, DELETE, iptal ediliyor bildirimi", async () => {
    const fetch = backend("running");
    renderUi(<OrderDetail id="T7" onClose={() => {}} />);
    await screen.findByText("Yürütülüyor");
    expect(screen.getByText(/FAC-IN-01/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "İptal et" }));
    const dlg = screen.getByRole("dialog", { name: "T7 iptal edilsin mi?" });
    expect(within(dlg).getByText(/Palet robottaysa robotta kalır/)).toBeTruthy();
    expect(document.activeElement.textContent).toBe("Vazgeç");
    fireEvent.click(within(dlg).getByRole("button", { name: "Evet, iptal et" }));
    await waitFor(() => expect(fetch.mock.calls.some(([u, o]) => o.method === "DELETE" && u === "/api/v2/orders/T7")).toBe(true));
    expect(await screen.findByText("T7 için iptal robota iletildi")).toBeTruthy();
  });

  it("siradaki siparis: kuyruktan cikarilir metni", async () => {
    backend("queued");
    renderUi(<OrderDetail id="T7" onClose={() => {}} />);
    await screen.findByText("Sırada");
    fireEvent.click(screen.getByRole("button", { name: "İptal et" }));
    expect(screen.getByText("Sipariş kuyruktan çıkarılacak.")).toBeTruthy();
  });

  it("bitmis sipariste iptal yok; erp rolu de iptal edebilir", async () => {
    backend("done");
    renderUi(<OrderDetail id="T7" onClose={() => {}} />, { role: "erp" });
    await screen.findByText("Tamamlandı");
    expect(screen.queryByRole("button", { name: "İptal et" })).toBeNull();
    cleanup();
    backend("running");
    renderUi(<OrderDetail id="T7" onClose={() => {}} />, { role: "erp" });
    expect(await screen.findByRole("button", { name: "İptal et" })).toBeTruthy();
  });
});
