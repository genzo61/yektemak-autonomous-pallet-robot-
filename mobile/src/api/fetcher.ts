// Uretilen istemcinin (orval) tek HTTP kapisi. Mobil uygulama backend'e ayarlardaki kok adresle baglanir.
// Kimlik: kullanici adi/parola ile oturum (cerez, RN'in yerel cerez deposunda) ya da Ayarlar'da girilen
// API anahtari (`Authorization: Bearer`). Hata govdesi {"error": {code, message, field, details}} -> ApiError.
export class ApiError extends Error {
  status: number;
  code: string;
  field?: string | null;
  details: Record<string, unknown>;

  constructor(status: number, code: string, message?: string, field?: string | null, details?: Record<string, unknown>) {
    super(message || code);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.field = field;
    this.details = details || {};
  }
}

type Config = { baseUrl: string; apiKey: string | null };
const config: Config = { baseUrl: "", apiKey: null };
let onUnauthorized: (() => void) | null = null;

export const normalizeBaseUrl = (url: string) => url.trim().replace(/\/+$/, "");
export const configureApi = (next: Partial<Config>) => {
  if (next.baseUrl !== undefined) config.baseUrl = normalizeBaseUrl(next.baseUrl);
  if (next.apiKey !== undefined) config.apiKey = next.apiKey || null;
};
export const getApiConfig = (): Readonly<Config> => ({ ...config });
export const setUnauthorizedHandler = (fn: (() => void) | null) => {
  onUnauthorized = fn;
};

/** Kaydetmeden once bir adresi dener: kimliksiz GET /api/v2/healthz (cerez gonderilmez). */
export async function probeBackend(url: string): Promise<{ ok: boolean; version?: string }> {
  let res: Response;
  try {
    res = await fetch(`${normalizeBaseUrl(url)}/api/v2/healthz`, { headers: { Accept: "application/json" }, credentials: "omit" });
  } catch (e) {
    throw new ApiError(0, "NETWORK", e instanceof Error ? e.message : String(e));
  }
  if (!res.ok) throw new ApiError(res.status, `HTTP_${res.status}`);
  return JSON.parse(await res.text()) as { ok: boolean; version?: string };
}

/** Canli WebSocket adresi (/api/v2/ws). API anahtari varsa ?access_token= ile. */
export function liveUrl(): string {
  const ws = config.baseUrl.replace(/^http/, "ws") + "/api/v2/ws";
  return config.apiKey ? `${ws}?access_token=${encodeURIComponent(config.apiKey)}` : ws;
}

const toHeaderObject = (h?: HeadersInit): Record<string, string> => {
  if (!h) return {};
  if (h instanceof Headers) {
    const out: Record<string, string> = {};
    h.forEach((v, k) => {
      out[k] = v;
    });
    return out;
  }
  if (Array.isArray(h)) return Object.fromEntries(h);
  return { ...(h as Record<string, string>) };
};

export async function apiFetch<T>(url: string, init: RequestInit = {}): Promise<T> {
  if (!config.baseUrl) throw new ApiError(0, "NO_BACKEND", "Backend adresi ayarlanmadi");
  const headers: Record<string, string> = {
    Accept: "application/json",
    "X-Requested-With": "movera-mobile",
    ...toHeaderObject(init.headers),
  };
  if (init.body == null) delete headers["Content-Type"];
  // login/logout oturum (cerez) uclaridir; anahtar gonderilmez. /auth/me anahtarla da calisir.
  const sessionEndpoint = /\/api\/v2\/auth\/(login|logout)$/.test(url);
  if (config.apiKey && !sessionEndpoint) headers.Authorization = `Bearer ${config.apiKey}`;
  let res: Response;
  try {
    // Anahtar modunda cerez gonderilmez (tarayicida CORS kimlik bilgisi de gerekmez)
    const credentials: RequestCredentials = config.apiKey ? "omit" : "include";
    res = await fetch(`${config.baseUrl}${url}`, { ...init, headers, credentials });
  } catch (e) {
    throw new ApiError(0, "NETWORK", e instanceof Error ? e.message : String(e));
  }
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const err =
      (data as { error?: { code?: string; message?: string; field?: string; details?: Record<string, unknown> } })
        ?.error || {};
    if (res.status === 401 && !url.endsWith("/auth/login") && onUnauthorized) onUnauthorized();
    throw new ApiError(res.status, err.code || `HTTP_${res.status}`, err.message, err.field, err.details);
  }
  return data as T;
}

export default apiFetch;
