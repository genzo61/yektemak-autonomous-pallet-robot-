"""Filo REST API v2 (stdlib http.server). ROS bagimsiz; fleet_manager surecinde calisir.

Sozlesme: docs/api/openapi_v2.yaml. Her istek Bearer API anahtari ister (/healthz haric);
roller erp < operator < admin. Varsayilan bind 127.0.0.1; disari TLS'li reverse proxy ile.
"""

import json
import re
from http.cookies import SimpleCookie
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from yektemak_fleet.fleet_service import error

PREFIX = "/api/v2"
COOKIE = "yk_session"
MAX_BODY = 64 * 1024
ALLOWED_HEADERS = "Authorization, Content-Type, Idempotency-Key, X-Requested-With"


def _routes(svc):
    """(metot, desen, gereken rol | None, isleyici(principal, match, query, body, headers))."""
    q1 = lambda q, k, d=None: (q.get(k) or [d])[0]  # noqa: E731
    return [
        ("POST", r"/orders", "erp",
         lambda p, m, q, b, h: svc.create_order(p, b, h.get("Idempotency-Key"))),
        ("GET", r"/orders", "erp",
         lambda p, m, q, b, h: svc.list_orders(q1(q, "external_ref"), q1(q, "state"),
                                               q1(q, "limit", 100), q1(q, "after"))),
        ("GET", r"/orders/(?P<id>[^/]+)", "erp", lambda p, m, q, b, h: svc.get_order(m["id"])),
        ("DELETE", r"/orders/(?P<id>[^/]+)", "erp", lambda p, m, q, b, h: svc.cancel_order(p, m["id"])),
        ("GET", r"/robots", "erp", lambda p, m, q, b, h: svc.robots()),
        ("GET", r"/stations", "erp", lambda p, m, q, b, h: svc.stations()),
        ("GET", r"/pallets", "erp", lambda p, m, q, b, h: svc.pallets(q1(q, "location"))),
        ("GET", r"/pallets/(?P<id>[^/]+)", "erp", lambda p, m, q, b, h: svc.pallet(m["id"])),
        ("POST", r"/pallets/(?P<id>[^/]+)/relocate", "operator",
         lambda p, m, q, b, h: svc.relocate(p, m["id"], b)),
        ("GET", r"/events", "erp",
         lambda p, m, q, b, h: svc.events(q1(q, "after_seq", 0), q1(q, "limit", 200), q1(q, "type"))),
        ("GET", r"/alarms", "operator", lambda p, m, q, b, h: svc.alarms(q1(q, "state", "open"))),
        ("POST", r"/alarms/(?P<id>[^/]+)/resolve", "operator",
         lambda p, m, q, b, h: svc.resolve_alarm(p, m["id"], b)),
        ("POST", r"/estop", "operator", lambda p, m, q, b, h: svc.estop(p, b)),
        ("POST", r"/admin/dispatch", "operator", lambda p, m, q, b, h: svc.set_dispatch(p, b)),
        ("POST", r"/admin/mode", "admin", lambda p, m, q, b, h: svc.set_mode(p, b)),
        # Otomatik uretim anahtari operasyoneldir: operator+ (panel)
        ("POST", r"/admin/auto", "operator", lambda p, m, q, b, h: svc.set_auto(p, b)),
        ("POST", r"/operator/orders", "operator", lambda p, m, q, b, h: svc.create_operator_order(p, b)),
        ("GET", r"/orders/(?P<id>[^/]+)/timeline", "erp", lambda p, m, q, b, h: svc.order_timeline(m["id"])),
        ("GET", r"/analytics", "erp", lambda p, m, q, b, h: svc.analytics(q1(q, "hours", 24))),
        ("POST", r"/robots/(?P<name>[^/]+)/goto", "operator", lambda p, m, q, b, h: svc.goto(p, m["name"], b)),
        ("POST", r"/sim/(?P<kind>base_station|environment)", "operator",
         lambda p, m, q, b, h: svc.sim(p, m["kind"], b)),
        ("GET", r"/admin/outbox", "admin",
         lambda p, m, q, b, h: svc.outbox(q1(q, "status"), q1(q, "limit", 100))),
        ("POST", r"/admin/outbox/(?P<id>\d+)/retry", "admin",
         lambda p, m, q, b, h: svc.outbox_retry(m["id"])),
        ("GET", r"/healthz", None, lambda p, m, q, b, h: svc.healthz()),
    ]


class ApiServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, addr, service, keys, cors_origins=(), log=None, users=None, sessions=None,
                 cookie_secure=False):
        self.service, self.keys = service, keys
        self.users, self.sessions, self.cookie_secure = users, sessions, cookie_secure
        self.cors_origins = set(cors_origins or ())
        self.log = log or (lambda text, level="info": None)
        self.routes = [(meth, re.compile(f"^{pat}$"), role, fn) for meth, pat, role, fn in _routes(service)]
        super().__init__(addr, Handler)

    def start(self, poll_interval=0.1):
        t = threading.Thread(target=self.serve_forever, args=(poll_interval,), name="api-v2",
                             daemon=True)
        t.start()
        return t

    def stop(self):
        self.shutdown()
        self.server_close()


class Handler(BaseHTTPRequestHandler):
    server: ApiServer
    protocol_version = "HTTP/1.1"
    server_version = "yektemak-fleet/2"
    sys_version = ""

    # ------------------------------------------------------------------ cevap
    def _cors(self):
        origin = self.headers.get("Origin")
        if origin and origin in self.server.cors_origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Expose-Headers", "Location, Idempotent-Replayed")

    def _send(self, status, payload=None, headers=None):
        body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        if payload is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _err(self, status, code, message, headers=None):
        s, p, h = error(status, code, message)
        h.update(headers or {})
        self._send(s, p, h)

    # ------------------------------------------------------------------ yonlendirme
    def do_OPTIONS(self):   # noqa: N802
        origin = self.headers.get("Origin")
        self.send_response(204)
        self._cors()
        if origin and origin in self.server.cors_origins:
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", ALLOWED_HEADERS)
            self.send_header("Access-Control-Max-Age", "600")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):   # noqa: N802
        self._dispatch("GET")

    def do_POST(self):   # noqa: N802
        self._dispatch("POST")

    def do_DELETE(self):   # noqa: N802
        self._dispatch("DELETE")

    # ------------------------------------------------------------------ kimlik
    def _client_ip(self):
        ip = self.client_address[0]
        fwd = self.headers.get("X-Forwarded-For")
        if fwd and ip in ("127.0.0.1", "::1"):     # sadece yerel proxy'ye (dashboard_server) guven
            ip = fwd.split(",")[0].strip()
        return ip

    def _session_token(self):
        raw = self.headers.get("Cookie")
        if not raw:
            return None
        try:
            c = SimpleCookie(raw)
        except Exception:   # noqa: BLE001
            return None
        return c[COOKIE].value if COOKIE in c else None

    def _authenticate(self):
        """(principal, yol): Bearer API anahtari (ERP) ya da oturum cerezi (panel)."""
        if self.headers.get("Authorization"):
            return self.server.keys.authenticate(self.headers.get("Authorization")), "key"
        if self.server.sessions is not None:
            p = self.server.sessions.resolve(self._session_token())
            if p is not None:
                return p, "session"
        return None, None

    def _cookie(self, token, max_age):
        parts = [f"{COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Strict", f"Max-Age={max_age}"]
        if self.server.cookie_secure:
            parts.append("Secure")
        return "; ".join(parts)

    def _read_body(self, method):
        """(govde, hata) - hata varsa cevap zaten gonderilmistir."""
        if method not in ("POST", "DELETE"):
            return None, False
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._err(400, "INVALID_FIELD", "Content-Length gecersiz")
            return None, True
        if size > MAX_BODY:
            self.close_connection = True
            self._err(413, "PAYLOAD_TOO_LARGE", f"govde en fazla {MAX_BODY} bayt")
            return None, True
        raw = self.rfile.read(size) if size else b""
        if raw.strip():
            try:
                return json.loads(raw), False
            except (ValueError, UnicodeDecodeError):
                self._err(422, "INVALID_JSON", "govde gecerli JSON degil")
                return None, True
        return ({} if method == "POST" else None), False

    def _auth_routes(self, method, sub):
        """Panel girisi: /auth/login, /auth/logout, /auth/me. Islendiyse True."""
        if sub not in ("/auth/login", "/auth/logout", "/auth/me"):
            return False
        srv = self.server
        if srv.sessions is None or srv.users is None:
            self._err(404, "NOT_FOUND", "panel girisi kapali")
            return True
        if sub == "/auth/me" and method == "GET":
            p, via = self._authenticate()
            if p is None:
                self._err(401, "UNAUTHORIZED", "oturum yok")
            else:
                self._send(200, {"user": p.name, "role": p.role, "via": via})
            return True
        if method != "POST":
            self._err(405, "METHOD_NOT_ALLOWED", "metot desteklenmiyor", {"Allow": "POST"})
            return True
        if not self.headers.get("X-Requested-With"):
            self._err(403, "CSRF", "X-Requested-With basligi gerekli")
            return True
        body, failed = self._read_body("POST")
        if failed:
            return True
        if sub == "/auth/logout":
            srv.sessions.revoke(self._session_token())
            self._send(200, {"ok": True}, {"Set-Cookie": self._cookie("", 0)})
            return True
        ip = self._client_ip()
        if srv.sessions.locked(ip):
            self._err(429, "TOO_MANY_ATTEMPTS", "cok fazla basarisiz giris, 1 dk sonra deneyin",
                      {"Retry-After": "60"})
            return True
        body = body if isinstance(body, dict) else {}
        p = srv.users.check(str(body.get("username") or ""), str(body.get("password") or ""))
        if p is None:
            srv.sessions.failed(ip)
            srv.log(f"Panel girisi BASARISIZ: {body.get('username')!r} ({ip})", "warn")
            self._err(401, "INVALID_CREDENTIALS", "kullanici adi ya da parola hatali")
            return True
        srv.sessions.succeeded(ip)
        token, rec = srv.sessions.create(p)
        srv.log(f"Panel girisi: {p.name} ({p.role}) {ip}")
        self._send(200, {"user": p.name, "role": p.role, "expires": rec["expires"]},
                   {"Set-Cookie": self._cookie(token, int(srv.sessions.ttl))})
        return True

    def _dispatch(self, method):
        url = urlparse(self.path)
        path = url.path.rstrip("/") or "/"
        if path == "/healthz":
            path = PREFIX + "/healthz"
        if not path.startswith(PREFIX + "/"):
            return self._err(404, "NOT_FOUND", "bulunamadi")
        sub = path[len(PREFIX):]
        if self._auth_routes(method, sub):
            return
        matched = [(m, role, fn, rx.match(sub)) for m, rx, role, fn in self.server.routes]
        hits = [x for x in matched if x[3]]
        if not hits:
            return self._err(404, "NOT_FOUND", "bulunamadi")
        route = next((x for x in hits if x[0] == method), None)
        if route is None:
            return self._err(405, "METHOD_NOT_ALLOWED", "metot desteklenmiyor",
                             {"Allow": ", ".join(sorted({x[0] for x in hits}))})
        _, role, fn, match = route
        principal = None
        if role is not None:
            principal, via = self._authenticate()
            if principal is None:
                return self._err(401, "UNAUTHORIZED", "Gecerli API anahtari ya da oturum gerekli",
                                 {"WWW-Authenticate": 'Bearer realm="yektemak-fleet"'})
            if not principal.has(role):
                return self._err(403, "FORBIDDEN", f"Bu islem icin {role} rolu gerekli")
            if via == "session" and method != "GET" and not self.headers.get("X-Requested-With"):
                # Cerezle gelen degistirici istek: CSRF korumasi (SameSite=Strict'e ek)
                return self._err(403, "CSRF", "X-Requested-With basligi gerekli")
        body, failed = self._read_body(method)
        if failed:
            return
        try:
            status, payload, headers = fn(principal, match.groupdict(), parse_qs(url.query), body,
                                          self.headers)
        except (ValueError, TypeError) as e:
            return self._err(422, "INVALID_FIELD", f"gecersiz parametre: {e}")
        except Exception as e:   # noqa: BLE001
            self.server.log(f"API v2 hatasi {method} {path}: {e}\n{traceback.format_exc()}", "error")
            return self._err(500, "INTERNAL", "sunucu hatasi")
        if principal is not None and method != "GET":
            self.server.log(f"API v2 {principal.name}({principal.role}) {method} {path} -> {status}")
        self._send(status, payload, headers)

    def log_message(self, fmt, *args):   # erisim logu ROS loguna (sessiz)
        pass


def make_server(service, keys, host="127.0.0.1", port=8091, cors_origins=(), log=None, users=None,
                sessions=None, cookie_secure=False):
    if len(keys) == 0 and not (users is not None and len(users) and sessions is not None):
        raise RuntimeError("API v2 icin anahtar ya da panel kullanicisi yok: tools/gen_api_key.py / "
                           "tools/add_user.py ile uretip ~/.config/yektemak/ altina ekleyin")
    return ApiServer((host, int(port)), service, keys, cors_origins, log, users, sessions, cookie_secure)
