// Uretilen istemcinin (orval) tek HTTP kapisi. Panel ayni kokenden calisir: oturum HttpOnly cerezde,
// JS token gormez. Degistirici isteklerde X-Requested-With zorunlu (CSRF). Hata govdesi:
// {"error": {code, message, field, details}} -> ApiError.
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

let baseUrl = "";
let onUnauthorized: (() => void) | null = null;

/** Panel ayni kokenden calisir (""); baska bir backend icin kok adres verilebilir. */
export const setBaseUrl = (url: string) => {
  baseUrl = url.replace(/\/+$/, "");
};
export const setUnauthorizedHandler = (fn: (() => void) | null) => {
  onUnauthorized = fn;
};

const toHeaderObject = (h?: HeadersInit): Record<string, string> => {
  if (!h) return {};
  if (h instanceof Headers) return Object.fromEntries(h.entries());
  if (Array.isArray(h)) return Object.fromEntries(h);
  return { ...(h as Record<string, string>) };
};

export async function apiFetch<T>(url: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = {
    Accept: "application/json",
    "X-Requested-With": "movera-panel",
    ...toHeaderObject(init.headers),
  };
  if (init.body == null) delete headers["Content-Type"];
  let res: Response;
  try {
    res = await fetch(`${baseUrl}${url}`, { ...init, headers, credentials: "same-origin" });
  } catch (e) {
    throw new ApiError(0, "NETWORK", e instanceof Error ? e.message : String(e));
  }
  const text = await res.text();
  let data: unknown;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    const err = (data as { error?: { code?: string; message?: string; field?: string; details?: Record<string, unknown> } })
      ?.error || {};
    if (res.status === 401 && !url.endsWith("/auth/login") && onUnauthorized) onUnauthorized();
    throw new ApiError(res.status, err.code || `HTTP_${res.status}`, err.message, err.field, err.details);
  }
  return data as T;
}

export default apiFetch;
