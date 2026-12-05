import * as SecureStore from "expo-secure-store";
import { getApiConfig } from "@/api/fetcher";
import { errorText, fmtBattery, stateTone } from "@/lib/format";
import { hasRole } from "@/store/session";
import { isValidBaseUrl, useSettings } from "@/store/settings";

test("backend adresi dogrulamasi", () => {
  expect(isValidBaseUrl("http://192.168.1.10:8091")).toBe(true);
  expect(isValidBaseUrl("https://fleet.example.com/")).toBe(true);
  expect(isValidBaseUrl("ftp://x")).toBe(false);
  expect(isValidBaseUrl("fleet:8091")).toBe(false);
  expect(isValidBaseUrl("http://a b")).toBe(false);
});

test("adres ve API anahtari istemciye uygulanir, anahtar SecureStore'da saklanir", async () => {
  useSettings.getState().setBaseUrl("http://fleet.local:8091/");
  expect(useSettings.getState().baseUrl).toBe("http://fleet.local:8091");
  expect(getApiConfig().baseUrl).toBe("http://fleet.local:8091");

  await useSettings.getState().setApiKey("  mv_key  ");
  expect(SecureStore.setItemAsync).toHaveBeenCalledWith("movera.apiKey", "mv_key");
  expect(getApiConfig().apiKey).toBe("mv_key");

  useSettings.setState({ apiKey: null });
  await useSettings.getState().loadSecrets();
  expect(useSettings.getState()).toMatchObject({ apiKey: "mv_key", hydrated: true });

  await useSettings.getState().setApiKey("");
  expect(SecureStore.deleteItemAsync).toHaveBeenCalledWith("movera.apiKey");
  expect(getApiConfig().apiKey).toBeNull();
});

test("rol ve bicim yardimcilari", () => {
  expect(hasRole("admin", "operator")).toBe(true);
  expect(hasRole("erp", "operator")).toBe(false);
  expect(hasRole(undefined, "erp")).toBe(false);
  expect(stateTone("idle")).toBe("ok");
  expect(stateTone("busy", true)).toBe("err");
  expect(stateTone("offline")).toBe("muted");
  expect(fmtBattery(55.6)).toBe("%56");
  expect(fmtBattery()).toBe("–");
  expect(errorText({ code: "INVALID_CREDENTIALS" })).toMatch(/hatalı/);
  expect(errorText(new Error("x"))).toBe("x");
});

test("anahtar okunamazsa yine de hazir olur", async () => {
  (SecureStore.getItemAsync as jest.Mock).mockRejectedValueOnce(new Error("keystore"));
  useSettings.setState({ hydrated: false, apiKey: "eski" });
  await useSettings.getState().loadSecrets();
  expect(useSettings.getState()).toMatchObject({ hydrated: true, apiKey: null });
});
