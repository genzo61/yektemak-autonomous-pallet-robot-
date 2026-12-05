import { createContext, type ReactNode, useCallback, useContext, useMemo, useState } from "react";
import en from "@/i18n/en";
import tr from "@/i18n/tr";
import { getPref, setPref } from "./prefs";

export type Lang = "tr" | "en";
export type Vars = Record<string, string | number | null | undefined>;
export type TFn = (key: string, vars?: Vars) => string;

export const MESSAGES: Record<Lang, Record<string, string>> = { tr, en };

interface I18n {
  lang: Lang;
  setLang: (l: Lang) => void;
  t: TFn;
}

const I18nContext = createContext<I18n | null>(null);

export function format(lang: Lang, key: string, vars?: Vars): string {
  const s = MESSAGES[lang]?.[key] ?? MESSAGES.tr[key] ?? key;
  return vars ? s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? "")) : s;
}

export function I18nProvider({ children, initial }: { children: ReactNode; initial?: Lang }) {
  const [lang, setLangState] = useState<Lang>(initial || getPref<Lang>("lang", "tr"));
  const setLang = useCallback((l: Lang) => {
    setLangState(l);
    setPref("lang", l);
    document.documentElement.lang = l;
  }, []);
  const value = useMemo<I18n>(() => ({ lang, setLang, t: (k, v) => format(lang, k, v) }), [lang, setLang]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18n {
  const ctx = useContext(I18nContext);
  if (!ctx) return { lang: "tr", setLang: () => {}, t: (k, v) => format("tr", k, v) };
  return ctx;
}

export const useT = () => useI18n().t;

const locale = (lang: Lang) => (lang === "en" ? "en-GB" : "tr-TR");
type Ts = number | string | null | undefined;

export function fmtTime(ts: Ts, lang: Lang = "tr") {
  if (!ts) return "—";
  return new Date(ts).toLocaleTimeString(locale(lang), { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fmtDateTime(ts: Ts, lang: Lang = "tr") {
  if (!ts) return "—";
  return new Date(ts).toLocaleString(locale(lang), { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export function ago(t: TFn, ts: Ts, now = Date.now()) {
  if (!ts) return "—";
  const s = Math.max(0, Math.round((now - new Date(ts).getTime()) / 1000));
  if (s < 90) return t("common.seconds_ago", { n: s });
  if (s < 5400) return t("common.minutes_ago", { n: Math.round(s / 60) });
  return t("common.hours_ago", { n: Math.round(s / 3600) });
}
