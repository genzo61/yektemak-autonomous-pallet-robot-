// API v2 istemcisi. Panel ayni kokenden calisir (dashboard_server /api/ vekili): oturum
// HttpOnly cerezde, JS token gormez. Degistirici isteklerde X-Requested-With zorunlu (CSRF).
export class ApiError extends Error {
  constructor(status, code, message, field, details) {
    super(message || code);
    this.status = status;
    this.code = code;
    this.field = field;
    this.details = details || {};
  }
}

let onUnauthorized = null;
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn; };

export async function request(method, path, body) {
  const headers = { Accept: "application/json", "X-Requested-With": "yektemak-panel" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let res;
  try {
    res = await fetch(`/api/v2${path}`, {
      method, headers, credentials: "same-origin",
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (e) {
    throw new ApiError(0, "NETWORK", e.message);
  }
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (_) { data = null; }
  if (!res.ok) {
    const err = data?.error || {};
    if (res.status === 401 && path !== "/auth/login" && onUnauthorized) onUnauthorized();
    throw new ApiError(res.status, err.code || `HTTP_${res.status}`, err.message, err.field, err.details);
  }
  return data;
}

export const api = {
  get: (p) => request("GET", p),
  post: (p, b = {}) => request("POST", p, b),
  del: (p) => request("DELETE", p),
};
