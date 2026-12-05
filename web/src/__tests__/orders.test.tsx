import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Order } from "@/api/generated/model";
import OrderDetail, { timelineSteps } from "@/screens/OrderDetail";
import { filterOrders } from "@/screens/Orders";
import { calls, mockFetch, renderUi } from "@/test/helpers";

const order = (over: Partial<Order> = {}): Order => ({
  id: "T7", external_ref: "SO-7", source: "erp", state: "running", priority: 7, robot: "robot2", picked: true,
  pick: { kind: "station", station: "IN_1", erp_location: "FAC-IN-01" },
  drop: { kind: "station", station: "ST_3", erp_location: "FAC-ST-03" },
  pallet: { id: "pallet_1", sku: "SKU-1", lot: null, weight_kg: 300, since: null,
            location: { kind: "robot", robot: "robot2" } },
  failure_code: null, message: "", metadata: {}, created: "2027-01-15T08:00:00Z", deadline: null, started: null,
  finished: null, ...over,
} as Order);
const ev = (type: string, min: number) => ({ type, occurred_at: `2027-01-15T08:${String(min).padStart(2, "0")}:00Z`, data: {} });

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
  const backend = (state: Order["state"]) => {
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
    await renderUi(<OrderDetail id="T7" onClose={() => {}} />);
    await screen.findByText("Yürütülüyor");
    expect(screen.getByText(/FAC-IN-01/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "İptal et" }));
    const dlg = screen.getByRole("dialog", { name: "T7 iptal edilsin mi?" });
    expect(within(dlg).getByText(/Palet robottaysa robotta kalır/)).toBeInTheDocument();
    expect(document.activeElement?.textContent).toBe("Vazgeç");
    fireEvent.click(within(dlg).getByRole("button", { name: "Evet, iptal et" }));
    await waitFor(() => expect(calls(fetch).some(([u, o]) => o.method === "DELETE" && u === "/api/v2/orders/T7")).toBe(true));
    expect(await screen.findByText("T7 için iptal robota iletildi")).toBeInTheDocument();
  });

  it("siradaki siparis: kuyruktan cikarilir metni", async () => {
    backend("queued");
    await renderUi(<OrderDetail id="T7" onClose={() => {}} />);
    await screen.findByText("Sırada");
    fireEvent.click(screen.getByRole("button", { name: "İptal et" }));
    expect(screen.getByText("Sipariş kuyruktan çıkarılacak.")).toBeInTheDocument();
  });

  it("bitmis sipariste iptal yok; erp rolu de iptal edebilir", async () => {
    backend("done");
    const { unmount } = await renderUi(<OrderDetail id="T7" onClose={() => {}} />, { role: "erp" });
    await screen.findByText("Tamamlandı");
    expect(screen.queryByRole("button", { name: "İptal et" })).toBeNull();
    unmount();
    backend("running");
    await renderUi(<OrderDetail id="T7" onClose={() => {}} />, { role: "erp" });
    expect(await screen.findByRole("button", { name: "İptal et" })).toBeInTheDocument();
  });
});
