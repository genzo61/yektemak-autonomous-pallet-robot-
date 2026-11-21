import React, { createContext, useCallback, useContext, useMemo, useState } from "react";
import tr from "../i18n/tr.js";
import en from "../i18n/en.js";
import { getPref, setPref } from "./prefs.js";

export const MESSAGES = { tr, en };
const I18nContext = createContext(null);

export function format(lang, key, vars) {
  const s = MESSAGES[lang]?.[key] ?? MESSAGES.tr[key] ?? key;
  return vars ? s.replace(/\{(\w+)\}/g, (_, k) => (vars[k] ?? "")) : s;
}

export function I18nProvider({ children, initial }) {
  const [lang, setLangState] = useState(initial || getPref("lang", "tr"));
  const setLang = useCallback((l) => {
    setLangState(l);
    setPref("lang", l);
    document.documentElement.lang = l;
  }, []);
  const value = useMemo(() => ({ lang, setLang, t: (k, v) => format(lang, k, v) }), [lang, setLang]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n() {
  const ctx = useContext(I18nContext);
  if (!ctx) return { lang: "tr", setLang: () => {}, t: (k, v) => format("tr", k, v) };
  return ctx;
}

export const useT = () => useI18n().t;

export function fmtTime(ts, lang = "tr") {
  if (!ts) return "—";
  const d = typeof ts === "number" ? new Date(ts) : new Date(ts);
  return d.toLocaleTimeString(lang === "en" ? "en-GB" : "tr-TR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export function fmtDateTime(ts, lang = "tr") {
  if (!ts) return "—";
  return new Date(ts).toLocaleString(lang === "en" ? "en-GB" : "tr-TR",
    { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export function ago(t, ts, now = Date.now()) {
  if (!ts) return "—";
  const s = Math.max(0, Math.round((now - new Date(ts).getTime()) / 1000));
  if (s < 90) return t("common.seconds_ago", { n: s });
  if (s < 5400) return t("common.minutes_ago", { n: Math.round(s / 60) });
  return t("common.hours_ago", { n: Math.round(s / 3600) });
}
