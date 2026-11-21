import { useCallback, useEffect, useState } from "react";
import { getPref, setPref } from "./prefs.js";

// Koyu tema varsayilan (kontrol odasi); acik tema tercih edilebilir.
export function useTheme() {
  const [theme, setThemeState] = useState(getPref("theme", "dark"));
  useEffect(() => { document.documentElement.dataset.theme = theme; }, [theme]);
  const setTheme = useCallback((v) => { setThemeState(v); setPref("theme", v); }, []);
  return [theme, setTheme];
}
