// Tarayici tercihleri (tema, dil, gorunum). Sadece kolaylik icin; hata olursa varsayilan kullanilir.
// Oturum bilgisi BURADA TUTULMAZ (HttpOnly cerezde).
export function getPref(key, fallback) {
  try {
    const v = window.localStorage.getItem(`yk.${key}`);
    return v == null ? fallback : JSON.parse(v);
  } catch (_) {
    return fallback;
  }
}

export function setPref(key, value) {
  try {
    window.localStorage.setItem(`yk.${key}`, JSON.stringify(value));
  } catch (_) { /* gizli pencere / engelli depolama */ }
}
