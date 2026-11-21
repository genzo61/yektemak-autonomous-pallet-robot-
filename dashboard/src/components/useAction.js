import { useCallback, useState } from "react";
import { useT } from "../app/i18n.jsx";
import { useToast } from "./Toasts.jsx";

// API aksiyonu: calisirken busy, hata kodunu cevirip bildirim olarak gosterir.
export function useAction() {
  const t = useT();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const errorText = useCallback((e) => {
    const key = `err.${e.code}`;
    const tr = t(key);
    return tr !== key ? tr : (e.message || e.code);
  }, [t]);
  const run = useCallback(async (fn, okText) => {
    setBusy(true);
    try {
      const r = await fn();
      if (okText) toast(typeof okText === "function" ? okText(r) : okText);
      return r;
    } catch (e) {
      toast(t("common.error", { msg: errorText(e) }), "err");
      throw e;
    } finally {
      setBusy(false);
    }
  }, [t, toast, errorText]);
  return { run, busy, errorText };
}
