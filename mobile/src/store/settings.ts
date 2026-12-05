// Kalici ayarlar (Zustand + AsyncStorage): backend adresi. API anahtari gizli oldugu icin SecureStore'da (bkz. lib/secret).
import AsyncStorage from "@react-native-async-storage/async-storage";
import { create } from "zustand";
import { createJSONStorage, persist } from "zustand/middleware";
import { configureApi, normalizeBaseUrl } from "@/api/fetcher";
import { secret } from "@/lib/secret";

export const DEFAULT_BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://127.0.0.1:8091";
const API_KEY_ITEM = "movera.apiKey";

export function isValidBaseUrl(url: string): boolean {
  return /^https?:\/\/[^\s/]+(:\d+)?(\/[^\s]*)?$/i.test(url.trim());
}

type SettingsState = {
  baseUrl: string;
  apiKey: string | null;
  hydrated: boolean;
  setBaseUrl: (url: string) => void;
  setApiKey: (key: string | null) => Promise<void>;
  loadSecrets: () => Promise<void>;
};

export const useSettings = create<SettingsState>()(
  persist(
    (set) => ({
      baseUrl: DEFAULT_BASE_URL,
      apiKey: null,
      hydrated: false,
      setBaseUrl: (url) => {
        const baseUrl = normalizeBaseUrl(url);
        configureApi({ baseUrl });
        set({ baseUrl });
      },
      setApiKey: async (key) => {
        const apiKey = key?.trim() || null;
        if (apiKey) await secret.set(API_KEY_ITEM, apiKey);
        else await secret.remove(API_KEY_ITEM);
        configureApi({ apiKey });
        set({ apiKey });
      },
      loadSecrets: async () => {
        let apiKey: string | null = null;
        try {
          apiKey = await secret.get(API_KEY_ITEM);
        } catch {
          // okunamayan anahtar yok sayilir; kullanici adi/parola ile giris yine calisir
        }
        configureApi({ apiKey });
        set({ apiKey, hydrated: true });
      },
    }),
    {
      name: "movera.settings",
      storage: createJSONStorage(() => AsyncStorage),
      partialize: (s) => ({ baseUrl: s.baseUrl }),
      onRehydrateStorage: () => (state) => {
        configureApi({ baseUrl: state?.baseUrl ?? DEFAULT_BASE_URL });
        void state?.loadSecrets();
      },
    },
  ),
);

configureApi({ baseUrl: DEFAULT_BASE_URL });
