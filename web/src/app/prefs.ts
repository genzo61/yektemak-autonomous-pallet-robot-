// Tarayici tercihleri (tema, dil, gorunum). Sadece kolaylik icin; hata olursa varsayilan kullanilir.
// Oturum bilgisi BURADA TUTULMAZ (HttpOnly cerezde).
export function getPref<T>(key: string, fallback: T): T {
  try {
    const v = window.localStorage.getItem(`movera.${key}`);
    return v == null ? fallback : (JSON.parse(v) as T);
  } catch {
    return fallback;
  }
}

export function setPref(key: string, value: unknown) {
  try {
    window.localStorage.setItem(`movera.${key}`, JSON.stringify(value));
  } catch {
    /* gizli pencere / engelli depolama */
  }
}
