import { useCallback, useEffect, useState } from "react";
import { getPref, setPref } from "./prefs";

export type Theme = "dark" | "light";

// Koyu tema varsayilan (kontrol odasi); acik tema tercih edilebilir.
export function useTheme(): [Theme, (t: Theme) => void] {
  const [theme, setThemeState] = useState<Theme>(getPref<Theme>("theme", "dark"));
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const setTheme = useCallback((v: Theme) => {
    setThemeState(v);
    setPref("theme", v);
  }, []);
  return [theme, setTheme];
}
