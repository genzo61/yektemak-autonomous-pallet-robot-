import { fireEvent, screen, waitFor } from "@testing-library/react-native";
import AlarmsScreen from "@/screens/AlarmsScreen";
import LoginScreen from "@/screens/LoginScreen";
import OrderScreen from "@/screens/OrderScreen";
import RobotsScreen from "@/screens/RobotsScreen";
import SettingsScreen from "@/screens/SettingsScreen";
import { useSession } from "@/store/session";
import { useSettings } from "@/store/settings";
import { BASE, bodyOf, live, mockFetch, renderUi } from "@/test/utils";

const mockPush = jest.fn();
const mockBack = jest.fn();
jest.mock("expo-router", () => ({ useRouter: () => ({ push: mockPush, back: mockBack }) }));

const stations = {
  items: [
    { name: "IN_1", type: "inbound", pallet: "P-1", reserved_by: null },
    { name: "IN_2", type: "inbound", pallet: "P-2", reserved_by: "T-9" },
    { name: "ST_3", type: "storage", pallet: null, reserved_by: null },
  ],
};

describe("giris", () => {
  test("hatali parola mesaj gosterir, basarili giris oturumu acar", async () => {
    let ok = false;
    const f = mockFetch((url) => {
      if (url.endsWith("/api/v2/auth/login"))
        return ok
          ? { body: { user: "ops", role: "operator", expires: 1 } }
          : { status: 401, body: { error: { code: "INVALID_CREDENTIALS" } } };
    });
    await renderUi(<LoginScreen />, { user: null });
    expect(screen.getByRole("button", { name: "Giriş yap" })).toBeDisabled();

    await fireEvent.changeText(screen.getByLabelText("Kullanıcı adı"), " ops ");
    await fireEvent.changeText(screen.getByLabelText("Parola"), "yanlis");
    await fireEvent.press(screen.getByRole("button", { name: "Giriş yap" }));
    expect(await screen.findByText("Kullanıcı adı ya da parola hatalı.")).toBeOnTheScreen();
    expect(useSession.getState().user).toBeNull();

    ok = true;
    await fireEvent.press(screen.getByRole("button", { name: "Giriş yap" }));
    await waitFor(() => expect(useSession.getState().user).toEqual({ user: "ops", role: "operator" }));
    const [url, init] = f.mock.calls.at(-1)!;
    expect(url).toBe(`${BASE}/api/v2/auth/login`);
    expect(bodyOf(init)).toEqual({ username: "ops", password: "yanlis" });
  });

  test("backend adresi dugmesi ayar modalini acar", async () => {
    await renderUi(<LoginScreen />, { user: null });
    await fireEvent.press(screen.getByTestId("login-backend"));
    expect(mockPush).toHaveBeenCalledWith("/backend");
  });
});

describe("robotlar", () => {
  test("canli durumdaki robotlari listeler", async () => {
    await renderUi(<RobotsScreen />);
    expect(screen.getByText("robot1")).toBeOnTheScreen();
    expect(screen.getByText("Görevde")).toBeOnTheScreen();
    expect(screen.getByText("%87")).toBeOnTheScreen();
    expect(screen.getByText("P-0001")).toBeOnTheScreen();
    expect(screen.getByText("Şarjda")).toBeOnTheScreen();
    expect(screen.getByText("Canlı")).toBeOnTheScreen();
  });

  test("veri yokken bekleme mesaji ve baglanti durumu", async () => {
    await renderUi(<RobotsScreen />, { liveValue: live({ status: "offline", state: null }) });
    expect(screen.getByText("Canlı veri bekleniyor…")).toBeOnTheScreen();
    expect(screen.getByText("Bağlantı yok")).toBeOnTheScreen();
  });
});

describe("siparis", () => {
  test("paletli istasyondan bos istasyona siparis olusturur", async () => {
    const f = mockFetch((url, init) => {
      if (url.endsWith("/api/v2/stations")) return { body: stations };
      if (url.endsWith("/api/v2/operator/orders") && init.method === "POST") return { status: 201, body: { id: "O-42" } };
    });
    await renderUi(<OrderScreen />);
    const pick = await screen.findByTestId("pick-IN_1");
    expect(screen.getByTestId("pick-IN_2")).toBeDisabled(); // rezerve
    expect(screen.getByTestId("pick-ST_3")).toBeDisabled(); // bos
    expect(screen.getByTestId("drop-IN_1")).toBeDisabled(); // dolu
    expect(screen.getByRole("button", { name: "Siparişi oluştur" })).toBeDisabled();

    await fireEvent.press(pick);
    await fireEvent.press(screen.getByTestId("drop-ST_3"));
    await fireEvent.press(screen.getByTestId("robot-robot2"));
    await fireEvent.changeText(screen.getByLabelText("Öncelik (0–9)"), "7");
    await fireEvent.press(screen.getByRole("button", { name: "Siparişi oluştur" }));

    expect(await screen.findByText("O-42 oluşturuldu")).toBeOnTheScreen();
    const post = f.mock.calls.find(([, i]) => i?.method === "POST")!;
    expect(post[0]).toBe(`${BASE}/api/v2/operator/orders`);
    expect(bodyOf(post[1])).toEqual({ pick: "IN_1", drop: "ST_3", priority: 7, robot: "robot2" });
  });

  test("gecersiz oncelik istemcide reddedilir", async () => {
    const f = mockFetch((url) => (url.endsWith("/api/v2/stations") ? { body: stations } : undefined));
    await renderUi(<OrderScreen />);
    await fireEvent.press(await screen.findByTestId("pick-IN_1"));
    await fireEvent.press(screen.getByTestId("drop-ST_3"));
    await fireEvent.changeText(screen.getByLabelText("Öncelik (0–9)"), "12");
    await fireEvent.press(screen.getByRole("button", { name: "Siparişi oluştur" }));
    expect(await screen.findByText("Öncelik 0 ile 9 arasında olmalı.")).toBeOnTheScreen();
    expect(f.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);
  });

  test("ERP rolu siparis olusturamaz", async () => {
    mockFetch(() => ({ body: stations }));
    await renderUi(<OrderScreen />, { user: { user: "erp", role: "erp" } });
    expect(screen.getByText("Sipariş oluşturmak için operatör yetkisi gerekir.")).toBeOnTheScreen();
  });
});

describe("alarmlar", () => {
  const alarm = {
    id: 5, kind: "battery", message: "robot2 batarya dusuk", level: "warn", robot: "robot2", pallet_id: null,
    task_id: null, resolution: null, by: null, subject: null, created: "2026-12-05T10:00:00Z", resolved: null,
  };

  test("acik alarmlari listeler ve cozer", async () => {
    let open = [alarm];
    const f = mockFetch((url, init) => {
      if (url.includes("/api/v2/alarms?state=open")) return { body: { items: open } };
      if (url.endsWith("/api/v2/alarms/5/resolve") && init.method === "POST") {
        open = [];
        return { body: { ok: true } };
      }
    });
    await renderUi(<AlarmsScreen />);
    expect(await screen.findByText("robot2 batarya dusuk")).toBeOnTheScreen();
    expect(screen.getByText("Uyarı")).toBeOnTheScreen();
    await fireEvent.press(screen.getByTestId("alarm-resolve-5"));
    expect(await screen.findByText("Açık alarm yok.")).toBeOnTheScreen();
    const post = f.mock.calls.find(([, i]) => i?.method === "POST")!;
    expect(bodyOf(post[1])).toEqual({ resolution: "mobil" });
  });

  test("ERP rolu cozme dugmesini gormez", async () => {
    mockFetch(() => ({ body: { items: [alarm] } }));
    await renderUi(<AlarmsScreen />, { user: { user: "erp", role: "erp" } });
    expect(await screen.findByText("robot2 batarya dusuk")).toBeOnTheScreen();
    expect(screen.queryByTestId("alarm-resolve-5")).toBeNull();
  });
});

describe("ayarlar", () => {
  test("gecersiz adres reddedilir, gecerli adres kaydedilir ve baglanti denenir", async () => {
    const f = mockFetch((url) => ({ body: url.endsWith("/api/v2/healthz") ? { ok: true, db: true, version: "2.0.0" } : { ok: true } }));
    await renderUi(<SettingsScreen />);
    const BASE_BEFORE = useSettings.getState().baseUrl;
    expect(screen.getByText(/ops · Operatör/)).toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText("Backend adresi"), "fleet:8091");
    await fireEvent.press(screen.getByRole("button", { name: "Kaydet" }));
    expect(await screen.findByText(/Geçerli bir adres girin/)).toBeOnTheScreen();

    await fireEvent.changeText(screen.getByLabelText("Backend adresi"), "http://10.0.0.5:8091/");
    await fireEvent.press(screen.getByRole("button", { name: "Bağlantıyı dene" }));
    expect(await screen.findByText("Bağlantı tamam (sürüm 2.0.0).")).toBeOnTheScreen();
    expect(f.mock.calls.at(-1)![0]).toBe("http://10.0.0.5:8091/api/v2/healthz");
    expect(f.mock.calls.at(-1)![1]).toMatchObject({ credentials: "omit" });
    expect(useSettings.getState().baseUrl).toBe(BASE_BEFORE); // deneme kaydetmez

    await fireEvent.press(screen.getByRole("button", { name: "Kaydet" }));
    expect(await screen.findByText("Kaydedildi.")).toBeOnTheScreen();
    expect(useSettings.getState().baseUrl).toBe("http://10.0.0.5:8091");
    expect(useSession.getState().checked).toBe(false); // oturum yeni adreste yeniden dogrulanir
  });

  test("cikis oturumu kapatir", async () => {
    const f = mockFetch(() => ({ body: { ok: true } }));
    await renderUi(<SettingsScreen />);
    await fireEvent.press(screen.getByRole("button", { name: "Çıkış yap" }));
    await waitFor(() => expect(useSession.getState().user).toBeNull());
    expect(f.mock.calls[0]![0]).toMatch(/\/api\/v2\/auth\/logout$/);
  });
});
