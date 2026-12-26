"""Filo REST API v2 (FastAPI).

Sozlesme: docs/api/openapi.yaml (bu koddan uretilir: `uv run python -m movera_fleet.api.export`).
Davranis eski stdlib sunucusuyla birebir aynidir: ayni yollar, roller, hata govdesi
`{"error": {...}}`, CSRF, CORS, 64 KiB siniri, `Cache-Control: no-store`.

WebSocket uclari (asyncapi.yaml):
  /api/v2/ws      canli filo verisi (panel, mobil) - oturum cerezi, Bearer ya da ?access_token=
  /api/v2/bridge  ROS koprusu - ?token=<bridge_token>
"""

import asyncio
import hmac
import json
import re
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from typing import Annotated, Any, Literal

from fastapi import FastAPI, Path, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Receive, Scope, Send

from movera_fleet.api import schemas as S
from movera_fleet.auth import ApiKeys, Principal, Sessions, Users
from movera_fleet.fleet_service import FleetService, error
from movera_fleet.identity import IdentityError, UserStore
from movera_fleet.license import LicenseError, LicenseManager

PREFIX = "/api/v2"
API_VERSION = "2.0.0"
COOKIE = "movera_session"
MAX_BODY = 64 * 1024
ALLOWED_HEADERS = "Authorization, Content-Type, Idempotency-Key, X-Requested-With"
SERVER = "movera-fleet/2"
REALM = 'Bearer realm="movera-fleet"'
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; connect-src 'self' ws: wss:; font-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

Handler = Callable[[Principal | None, Any], tuple[int, Any, dict[str, str]]]


@dataclass
class ApiContext:
    service: FleetService
    keys: ApiKeys
    users: Users | UserStore | None = None
    sessions: Sessions | None = None
    cors_origins: set[str] = field(default_factory=set)
    cookie_secure: bool = False
    log: Callable[..., None] = lambda text, level="info": None
    runtime: Any = None  # FleetRuntime (canli veri + kopru); testlerde None olabilir
    intel: Any = None  # Intelligence; None ise runtime.intel ya da servisten olusturulur
    bridge_token: str = ""
    license: LicenseManager | None = None  # None: lisans denetimi yok (testler)


# ---------------------------------------------------------------------- yardimcilar
def _json_response(status: int, payload: Any = None, headers: dict[str, str] | None = None) -> Response:
    body = b"" if payload is None else json.dumps(payload, ensure_ascii=False).encode()
    resp = Response(content=body, status_code=status)
    if payload is not None:
        resp.headers["Content-Type"] = "application/json; charset=utf-8"
    for k, v in (headers or {}).items():
        resp.headers.append(k, v)
    return resp


def _err(status: int, code: str, message: str, headers: dict[str, str] | None = None) -> Response:
    s, p, h = error(status, code, message)
    h.update(headers or {})
    return _json_response(s, p, h)


def _session_token(cookie_header: str | None) -> str | None:
    if not cookie_header:
        return None
    try:
        c = SimpleCookie(cookie_header)
    except Exception:  # noqa: BLE001
        return None
    return c[COOKIE].value if COOKIE in c else None


def _client_ip(request: Request) -> str:
    ip = request.client.host if request.client else ""
    fwd = request.headers.get("X-Forwarded-For")
    if fwd and ip in ("127.0.0.1", "::1"):  # sadece yerel vekile guven
        ip = fwd.split(",")[0].strip()
    return ip


def _authenticate(ctx: ApiContext, headers: Any) -> tuple[Principal | None, str | None]:
    """(principal, yol): Bearer API anahtari (ERP) ya da oturum cerezi (panel)."""
    if headers.get("Authorization"):
        return ctx.keys.authenticate(headers.get("Authorization")), "key"
    if ctx.sessions is not None:
        p = ctx.sessions.resolve(_session_token(headers.get("Cookie")))
        if p is not None:
            return p, "session"
    return None, None


def _cookie(ctx: ApiContext, token: str, max_age: int) -> str:
    parts = [f"{COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Strict", f"Max-Age={max_age}"]
    if ctx.cookie_secure:
        parts.append("Secure")
    return "; ".join(parts)


async def _read_body(request: Request) -> tuple[Any, Response | None]:
    method = request.method
    if method not in ("POST", "DELETE", "PATCH", "PUT"):
        return None, None
    try:
        size = int(request.headers.get("Content-Length") or 0)
    except ValueError:
        return None, _err(400, "INVALID_FIELD", "Content-Length gecersiz")
    if size > MAX_BODY:
        return None, _err(413, "PAYLOAD_TOO_LARGE", f"govde en fazla {MAX_BODY} bayt", {"Connection": "close"})
    raw = await request.body() if size else b""
    if raw.strip():
        try:
            return json.loads(raw), None
        except (ValueError, UnicodeDecodeError):
            return None, _err(422, "INVALID_JSON", "govde gecerli JSON degil")
    return ({} if method in ("POST", "PATCH", "PUT") else None), None


# ---------------------------------------------------------------------- ASGI katmani
_SPECIAL = {
    b"www-authenticate": b"WWW-Authenticate",
    b"x-frame-options": b"X-Frame-Options",
    b"x-content-type-options": b"X-Content-Type-Options",
}


def _canon(name: bytes) -> bytes:
    """Baslik adlarini eski sunucudaki gibi Baslik-Bicimi'nde gonder (istemciler buyuk/kucuk
    harfe duyarli olmamali, ama eski davranis korunur)."""
    low = name.lower()
    return _SPECIAL.get(low) or b"-".join(p[:1].upper() + p[1:] for p in low.split(b"-"))


class ApiMiddleware:
    """Yol normallestirme (sondaki / ve kok /healthz), OPTIONS on-ucusu, CORS, Server ve
    guvenlik basliklari, API yanitlarinda Cache-Control: no-store."""

    def __init__(self, app: ASGIApp, ctx: ApiContext):
        self.app, self.ctx = app, ctx

    def _cors(self, origin: str | None) -> list[tuple[bytes, bytes]]:
        if origin and origin in self.ctx.cors_origins:
            return [
                (b"access-control-allow-origin", origin.encode()),
                (b"vary", b"Origin"),
                (b"access-control-expose-headers", b"Location, Idempotent-Replayed"),
            ]
        return []

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        path = scope["path"].rstrip("/") or "/"
        if path == "/healthz":
            path = PREFIX + "/healthz"
        scope = dict(scope, path=path, raw_path=path.encode())
        if scope["type"] == "websocket":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        origin = headers.get("origin")
        is_api = path.startswith(PREFIX + "/") or path == PREFIX
        extra = [(k.lower().encode(), v.encode()) for k, v in SECURITY_HEADERS.items()]
        extra.append((b"server", SERVER.encode()))
        if scope["method"] == "OPTIONS" and is_api:
            hdrs = self._cors(origin)
            if origin and origin in self.ctx.cors_origins:
                hdrs += [
                    (b"access-control-allow-methods", b"GET, POST, PATCH, PUT, DELETE, OPTIONS"),
                    (b"access-control-allow-headers", ALLOWED_HEADERS.encode()),
                    (b"access-control-max-age", b"600"),
                ]
            await send(
                {
                    "type": "http.response.start",
                    "status": 204,
                    "headers": [(_canon(k), v) for k, v in hdrs + extra + [(b"content-length", b"0")]],
                }
            )
            await send({"type": "http.response.body", "body": b""})
            return
        add = extra + (self._cors(origin) + [(b"cache-control", b"no-store")] if is_api else [])

        async def wrapped(message: Any) -> None:
            if message["type"] == "http.response.start":
                hdrs = list(message.get("headers", []))
                names = {k.lower() for k, _ in hdrs}
                hdrs += [(k, v) for k, v in add if k not in names or k == b"vary"]
                message = dict(message, headers=[(_canon(k), v) for k, v in hdrs])
            await send(message)

        await self.app(scope, receive, wrapped)


# ---------------------------------------------------------------------- uygulama
# OpenAPI operationId'leri (uretilen istemcilerdeki fonksiyon adlari); listede yoksa camelCase(fonksiyon adi)
OPERATION_IDS = {
    "robots": "listRobots",
    "stations": "listStations",
    "pallets": "listPallets",
    "pallet": "getPallet",
    "relocate": "relocatePallet",
    "events": "listEvents",
    "alarms": "listAlarms",
    "estop": "setEstop",
    "restart": "authorizeRestart",
    "operator_order": "createOperatorOrder",
    "analytics": "getAnalytics",
    "goto": "gotoRobot",
    "sim": "simCommand",
    "outbox": "listOutbox",
    "outbox_retry": "retryOutbox",
    "healthz": "health",
    "me": "getMe",
    "fleet_event": "fleetEvent",
    "insights_summary": "getInsightsSummary",
    "insights_eta": "getEtaPredictions",
    "insights_forecast": "getDemandForecast",
    "insights_anomalies": "listAnomalies",
    "insights_battery": "getBatteryHealth",
    "insights_heatmap": "getHeatmap",
    "insights_sizing": "getFleetSizing",
    "insights_retrain": "retrainModels",
    "maintenance": "getMaintenance",
}


def _operation_id(route: Any) -> str:
    name = route.name
    if name in OPERATION_IDS:
        return OPERATION_IDS[name]
    head, *rest = name.split("_")
    return head + "".join(w.title() for w in rest)


def create_app(ctx: ApiContext, panel_dir: str | None = None) -> FastAPI:
    app = FastAPI(
        title="Movera Filo API v2",
        version=API_VERSION,
        description=_DESCRIPTION,
        redirect_slashes=False,
        generate_unique_id_function=_operation_id,
        docs_url=None,
        redoc_url=None,
        openapi_url=PREFIX + "/openapi.json",
        servers=[
            {"url": "/", "description": "Ayni koken (panel)"},
            {"url": "http://127.0.0.1:8091", "description": "Varsayilan yerel API"},
        ],
    )
    app.state.ctx = ctx
    route_table: list[tuple[str, re.Pattern[str]]] = []

    def register(method: str, path: str) -> None:
        route_table.append((method, re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", PREFIX + path) + "$")))

    def audit_store() -> UserStore | None:
        return ctx.users if isinstance(ctx.users, UserStore) else None

    def write_audit(p: Principal | None, action: str, target: str, detail: dict[str, Any], ip: str) -> None:
        st = audit_store()
        if st is not None:
            try:
                st.audit(p, action, target, detail, ip)
            except Exception as e:  # noqa: BLE001 - denetim yazilamadi diye istek bozulmasin
                ctx.log(f"denetim kaydi yazilamadi: {e}", "warn")

    async def call(
        request: Request,
        perm: str | tuple[str, ...] | None,
        fn: Handler,
        *,
        module: str | None = None,
        essential: bool = False,
        audit: str | None = None,
    ) -> Response:
        """perm: gereken izin (ya da izinlerden biri); None ise kimlik istenmez.
        module: lisansta acik olmasi gereken modul. essential: lisans bitse de calisir (e-stop).
        audit: basarili istek denetim kaydina bu eylem adiyla yazilir."""
        principal: Principal | None = None
        via: str | None = None
        method = request.method
        if perm is not None:
            perms = (perm,) if isinstance(perm, str) else perm
            principal, via = _authenticate(ctx, request.headers)
            if principal is None:
                return _err(
                    401, "UNAUTHORIZED", "Gecerli API anahtari ya da oturum gerekli", {"WWW-Authenticate": REALM}
                )
            if not principal.can(*perms):
                return _err(403, "FORBIDDEN", f"Bu islem icin {' / '.join(perms)} yetkisi gerekli")
            if via == "session" and method != "GET" and not request.headers.get("X-Requested-With"):
                return _err(403, "CSRF", "X-Requested-With basligi gerekli")
            if ctx.license is not None:
                lic = await run_in_threadpool(ctx.license.info)
                if module and module not in lic["modules"]:
                    return _err(403, "MODULE_DISABLED", f"{module} modulu lisansta acik degil")
                if via == "key" and "erp" not in lic["modules"]:
                    return _err(403, "MODULE_DISABLED", "ERP entegrasyonu lisansta acik degil")
                if method != "GET" and lic["read_only"] and not essential:
                    return _err(402, "LICENSE_EXPIRED", lic["message"] or "lisans suresi doldu")
        body, failed = await _read_body(request)
        if failed is not None:
            return failed
        try:
            status, payload, headers = await run_in_threadpool(fn, principal, body)
        except (ValueError, TypeError) as e:
            return _err(422, "INVALID_FIELD", f"gecersiz parametre: {e}")
        except Exception as e:  # noqa: BLE001
            ctx.log(f"API v2 hatasi {method} {request.url.path}: {e}\n{traceback.format_exc()}", "error")
            return _err(500, "INTERNAL", "sunucu hatasi")
        if principal is not None and method != "GET":
            ctx.log(f"API v2 {principal.name}({principal.role}) {method} {request.url.path} -> {status}")
            if audit and status < 400:
                detail = {k: v for k, v in (body if isinstance(body, dict) else {}).items() if "password" not in k}
                detail["status"] = status
                await run_in_threadpool(
                    write_audit, principal, audit, request.url.path.removeprefix(PREFIX), detail, _client_ip(request)
                )
        return _json_response(status, payload, headers)

    svc = ctx.service
    E = {
        401: {"model": S.Error, "description": "Kimlik yok ya da gecersiz"},
        403: {"model": S.Error, "description": "Yetki yetersiz ya da CSRF"},
    }
    E404 = {404: {"model": S.Error, "description": "Bulunamadi"}}
    E409 = {409: {"model": S.Error, "description": "Durum cakismasi"}}
    E422 = {422: {"model": S.Error, "description": "Gecersiz alan"}}
    E413 = {413: {"model": S.Error, "description": "Govde 64 KiB'tan buyuk"}}

    def body_of(model: type, required: bool = True) -> dict[str, Any]:
        return {
            "requestBody": {
                "required": required,
                "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{model.__name__}"}}},
            }
        }

    def route(
        method: str,
        path: str,
        *,
        tags: list[Any],
        summary: str,
        model: Any = None,
        status: int = 200,
        errors: dict | None = None,
        body: type | None = None,
        body_required: bool = True,
        security: bool = True,
        description: str | None = None,
        extra: dict | None = None,
    ):
        register(method, path)
        responses: dict[int | str, Any] = {
            status: {"model": model, "description": "Basarili"} if model else {"description": "Basarili"}
        }
        responses.update(errors or {})
        openapi_extra: dict[str, Any] = dict(extra or {})
        if body is not None:
            openapi_extra.update(body_of(body, body_required))
        if not security:
            openapi_extra["security"] = []
        return app.api_route(
            PREFIX + path,
            methods=[method],
            tags=tags,
            summary=summary,
            description=description,
            responses=responses,
            response_model=None,
            status_code=status,
            openapi_extra=openapi_extra or None,
        )

    Id = Annotated[str, Path(examples=["T57"])]

    # ---- siparisler
    @route(
        "POST",
        "/orders",
        tags=["orders"],
        summary="Tasima siparisi olustur (senkron dogrulama)",
        model=S.Order,
        status=201,
        body=S.OrderCreate,
        errors={
            200: {
                "model": S.Order,
                "description": "Anahtarsiz tekrar (ayni external_ref + ayni govde), Idempotent-Replayed: true",
            },
            **E,
            **E409,
            **E413,
            **E422,
        },
        description=_ORDERS_POST,
        extra={
            "parameters": [
                {
                    "name": "Idempotency-Key",
                    "in": "header",
                    "required": False,
                    "schema": {"type": "string", "minLength": 8, "maxLength": 128},
                }
            ]
        },
    )
    async def create_order(request: Request) -> Response:
        key = request.headers.get("Idempotency-Key")
        return await call(request, "orders.manage", lambda p, b: svc.create_order(p, b, key))

    @route(
        "GET",
        "/orders",
        tags=["orders"],
        summary="Siparisleri listele (yeniden eskiye, `after` ile sayfalama)",
        model=S.OrderList,
        errors=E,
    )
    async def list_orders(
        request: Request,
        external_ref: str | None = None,
        state: S.OrderState | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        after: str | None = None,
    ) -> Response:
        return await call(request, "fleet.view", lambda p, b: svc.list_orders(external_ref, state, limit, after))

    @route("GET", "/orders/{id}", tags=["orders"], summary="Siparis durumu", model=S.Order, errors={**E, **E404})
    async def get_order(request: Request, id: Id) -> Response:  # noqa: A002
        return await call(request, "fleet.view", lambda p, b: svc.get_order(id))

    @route(
        "DELETE",
        "/orders/{id}",
        tags=["orders"],
        summary="Siparisi iptal et",
        model=S.Order,
        errors={202: {"model": S.Order, "description": "Iptal robota iletildi (cancelling)"}, **E, **E404, **E409},
        description=_ORDERS_DELETE,
    )
    async def cancel_order(request: Request, id: Id) -> Response:  # noqa: A002
        return await call(request, "orders.manage", lambda p, b: svc.cancel_order(p, id), audit="order.cancel")

    @route(
        "GET",
        "/orders/{id}/timeline",
        tags=["orders"],
        summary="Siparisin olaylari zaman sirasiyla",
        model=S.Timeline,
        errors={**E, **E404},
    )
    async def order_timeline(request: Request, id: Id) -> Response:  # noqa: A002
        return await call(request, "fleet.view", lambda p, b: svc.order_timeline(id))

    # ---- filo / envanter
    @route("GET", "/robots", tags=["fleet"], summary="Robot durumlari", model=S.RobotList, errors=E)
    async def robots(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: svc.robots())

    @route(
        "GET",
        "/stations",
        tags=["inventory"],
        summary="Istasyonlar ve ERP lokasyon kodlari",
        model=S.StationList,
        errors=E,
    )
    async def stations(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: svc.stations())

    @route("GET", "/pallets", tags=["inventory"], summary="Paletler ve konumlari", model=S.PalletList, errors=E)
    async def pallets(
        request: Request,
        location: Annotated[
            str | None, Query(description="`station:<ad>`, `robot:<ad>`, `unknown` ya da ERP lokasyon kodu")
        ] = None,
    ) -> Response:
        return await call(request, "fleet.view", lambda p, b: svc.pallets(location))

    @route("GET", "/pallets/{id}", tags=["inventory"], summary="Palet", model=S.Pallet, errors={**E, **E404})
    async def pallet(request: Request, id: str) -> Response:  # noqa: A002
        return await call(request, "fleet.view", lambda p, b: svc.pallet(id))

    @route(
        "POST",
        "/pallets/{id}/relocate",
        tags=["operator"],
        summary="Paleti elle yeniden konumlandir (kurtarma)",
        model=S.Pallet,
        body=S.Relocate,
        errors={**E, **E404, **E409, **E422},
        description=_RELOCATE,
    )
    async def relocate(request: Request, id: str) -> Response:  # noqa: A002
        return await call(
            request, ("fleet.control", "inventory.manage"), lambda p, b: svc.relocate(p, id, b), audit="pallet.relocate"
        )

    @route(
        "GET",
        "/events",
        tags=["events"],
        summary="Olaylari cek (webhook'a ek, mutabakat ve bosluk doldurma)",
        model=S.EventList,
        errors=E,
    )
    async def events(
        request: Request,
        after_seq: int = 0,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
        type: Annotated[str | None, Query(examples=["order.delivered"])] = None,
    ) -> Response:  # noqa: A002
        return await call(request, "fleet.view", lambda p, b: svc.events(after_seq, limit, type))

    @route("GET", "/alarms", tags=["operator"], summary="Alarmlar", model=S.AlarmList, errors=E)
    async def alarms(request: Request, state: Literal["open", "resolved", "all"] = "open") -> Response:
        return await call(request, "alarms.view", lambda p, b: svc.alarms(state))

    @route(
        "POST",
        "/alarms/{id}/resolve",
        tags=["operator"],
        summary="Alarmi coz/onayla",
        model=S.Alarm,
        body=S.AlarmResolve,
        body_required=False,
        errors={**E, **E404, **E409},
    )
    async def resolve_alarm(request: Request, id: str) -> Response:  # noqa: A002
        return await call(request, "alarms.resolve", lambda p, b: svc.resolve_alarm(p, id, b), audit="alarm.resolve")

    @route(
        "POST",
        "/estop",
        tags=["operator"],
        summary="Acil durdurma (robot bazli ya da tum filo)",
        model=S.EstopState,
        body=S.EstopRequest,
        errors={**E, **E422},
        description="Izin `fleet.control`. Durum kalicidir; yeniden baslatma e-stop'u kaldirmaz. "
        "`on: false` hareketi BASLATMAZ: robot `restart_required` olur ve `POST /restart` bekler.",
    )
    async def estop(request: Request) -> Response:
        return await call(request, "fleet.control", lambda p, b: svc.estop(p, b), essential=True, audit="estop")

    @route(
        "POST",
        "/restart",
        tags=["operator"],
        summary="Acil durdurma kaldirildiktan sonra yeniden baslatma izni",
        model=S.RestartState,
        body=S.RestartRequest,
        errors={**E, **E422, **E409},
        description="Izin `fleet.control`. Acil durdurma suruyorsa 409 ESTOP_ACTIVE, robot bagli degilse 409 "
        "ROBOT_OFFLINE. Izin saklanmaz; robot yarim kalan gorevine bu izinden sonra devam eder.",
    )
    async def restart(request: Request) -> Response:
        return await call(request, "fleet.control", lambda p, b: svc.restart(p, b), essential=True, audit="restart")

    @route(
        "POST",
        "/admin/dispatch",
        tags=["operator"],
        summary="Gorev atamayi baslat/duraklat",
        model=S.FleetControl,
        body=S.OnOff,
        errors={**E, **E422},
    )
    async def set_dispatch(request: Request) -> Response:
        return await call(request, "fleet.control", lambda p, b: svc.set_dispatch(p, b), audit="fleet.dispatch")

    @route(
        "POST",
        "/admin/mode",
        tags=["admin"],
        summary="Calisma modu (manual | auto | erp), izin fleet.mode",
        model=S.FleetControl,
        body=S.ModeRequest,
        errors={**E, **E422},
    )
    async def set_mode(request: Request) -> Response:
        return await call(request, "fleet.mode", lambda p, b: svc.set_mode(p, b), audit="fleet.mode")

    @route(
        "POST",
        "/admin/auto",
        tags=["operator"],
        summary="Otomatik uretim bayragi (sadece manual modda)",
        model=S.FleetControl,
        body=S.OnOff,
        errors={**E, **E409, **E422},
    )
    async def set_auto(request: Request) -> Response:
        return await call(request, "fleet.control", lambda p, b: svc.set_auto(p, b), audit="fleet.auto")

    @route(
        "POST",
        "/operator/orders",
        tags=["operator"],
        summary="Panelden elle siparis (kaynak operator)",
        model=S.Order,
        status=201,
        body=S.OperatorOrderCreate,
        errors={**E, **E409, **E422},
    )
    async def operator_order(request: Request) -> Response:
        return await call(request, "orders.manage", lambda p, b: svc.create_operator_order(p, b), audit="order.create")

    @route(
        "GET",
        "/analytics",
        tags=["orders"],
        summary="Son N saatin verim, kullanim, sure ve hata kodu ozeti",
        model=S.Analytics,
        errors={**E, **E422},
    )
    async def analytics(request: Request, hours: Annotated[int, Query(ge=1, le=336)] = 24) -> Response:
        return await call(request, "fleet.view", lambda p, b: svc.analytics(hours), module="analytics")

    @route(
        "POST",
        "/robots/{name}/goto",
        tags=["operator"],
        summary="Robotu istasyona gonder (target bossa kendi sarj istasyonuna)",
        model=S.GotoResult,
        status=201,
        body=S.GotoRequest,
        body_required=False,
        errors={**E, **E404, **E422},
    )
    async def goto(request: Request, name: str) -> Response:
        return await call(request, "fleet.control", lambda p, b: svc.goto(p, name, b), audit="robot.goto")

    @route(
        "POST",
        "/sim/{kind}",
        tags=["operator"],
        summary="Simulasyon kontrolleri (RTK baz istasyonu, hava, test engeli, aktorler)",
        model=S.SimResult,
        body=S.SimCommand,
        body_required=False,
        errors={**E, **E404, **E409, **E422},
        description="Simulasyon yoksa 409 SIM_UNAVAILABLE.",
    )
    async def sim(
        request: Request, kind: Annotated[str, Path(json_schema_extra={"enum": ["base_station", "environment"]})]
    ) -> Response:
        if kind not in ("base_station", "environment"):
            return _err(404, "NOT_FOUND", "bulunamadi")
        return await call(request, "fleet.control", lambda p, b: svc.sim(p, kind, b))

    @route("GET", "/admin/outbox", tags=["admin"], summary="Webhook outbox durumu", model=S.Outbox, errors=E)
    async def outbox(
        request: Request,
        status: Literal["pending", "sent", "dead", "skipped"] | None = None,
        limit: Annotated[int, Query(le=1000)] = 100,
    ) -> Response:
        return await call(request, "integration.manage", lambda p, b: svc.outbox(status, limit))

    @route(
        "POST",
        "/admin/outbox/{id}/retry",
        tags=["admin"],
        summary="Dead/skipped olayi yeniden kuyruga al",
        model=S.OutboxRetry,
        errors={**E, **E404},
    )
    async def outbox_retry(
        request: Request,
        id: Annotated[
            str,
            Path(  # noqa: A002
                json_schema_extra={"type": "integer"}, pattern=r"^\d+$"
            ),
        ],
    ) -> Response:
        if not id.isdigit():
            return _err(404, "NOT_FOUND", "bulunamadi")
        return await call(request, "integration.manage", lambda p, b: svc.outbox_retry(id), audit="outbox.retry")

    # ---- ongoruler (ML) ve bakim
    intel_box: list[Any] = [ctx.intel or getattr(ctx.runtime, "intel", None)]

    def intel() -> Any:
        """Intelligence ilk istekte olusturulur (OpenAPI disa aktarimi gercek servis olmadan da calissin)."""
        if intel_box[0] is None:
            from movera_fleet.intelligence import Intelligence

            intel_box[0] = Intelligence(svc)
        return intel_box[0]

    @route(
        "GET",
        "/insights/summary",
        tags=["insights"],
        summary="Ongoru ozeti: KPI'lar ve oneriler",
        model=S.InsightsSummary,
        errors=E,
        description=_INSIGHTS,
    )
    async def insights_summary(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().summary(), module="insights")

    @route(
        "GET",
        "/insights/eta",
        tags=["insights"],
        summary="Acik siparisler icin ML teslim zamani tahmini",
        model=S.EtaPredictions,
        errors=E,
    )
    async def insights_eta(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().eta(), module="insights")

    @route(
        "GET",
        "/insights/forecast",
        tags=["insights"],
        summary="Saatlik siparis talebi tahmini",
        model=S.DemandForecast,
        errors=E,
    )
    async def insights_forecast(request: Request, hours: Annotated[int, Query(ge=1, le=24)] = 24) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().forecast(hours), module="insights")

    @route(
        "GET",
        "/insights/anomalies",
        tags=["insights"],
        summary="Robot davranis anomalileri (dayanikli z skoru)",
        model=S.AnomalyReport,
        errors=E,
    )
    async def insights_anomalies(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().anomalies(), module="insights")

    @route(
        "GET",
        "/insights/battery",
        tags=["insights"],
        summary="Batarya saglik durumu (SoH) ve omur tahmini",
        model=S.BatteryReport,
        errors=E,
    )
    async def insights_battery(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().battery(), module="insights")

    @route(
        "GET",
        "/insights/heatmap",
        tags=["insights"],
        summary="Trafik isi haritasi ve sikisiklik noktalari",
        model=S.Heatmap,
        errors=E,
    )
    async def insights_heatmap(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().heatmap(), module="insights")

    @route(
        "GET",
        "/insights/sizing",
        tags=["insights"],
        summary="Filo boyutlandirma (M/M/c, Erlang C) - ne olur analizi",
        model=S.FleetSizing,
        errors={**E, **E422},
    )
    async def insights_sizing(
        request: Request,
        rate: Annotated[float | None, Query(ge=0, le=10000, description="Siparis/saat; bos: tahmini tepe saat")] = None,
        target_wait_s: Annotated[float, Query(gt=0, le=86400)] = 120.0,
        max_robots: Annotated[int, Query(ge=1, le=50)] = 12,
    ) -> Response:
        return await call(
            request, "fleet.view", lambda p, b: intel().sizing(rate, target_wait_s, max_robots), module="insights"
        )

    @route(
        "POST",
        "/insights/retrain",
        tags=["insights"],
        summary="Modelleri hemen yeniden egit",
        model=S.RetrainResult,
        errors=E,
    )
    async def insights_retrain(request: Request) -> Response:
        return await call(
            request, "insights.manage", lambda p, b: intel().retrain(), module="insights", audit="insights.retrain"
        )

    @route(
        "GET",
        "/maintenance",
        tags=["maintenance"],
        summary="Bakim planlari, sayaclar ve is emirleri",
        model=S.MaintenanceView,
        errors=E,
    )
    async def maintenance(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: intel().maintenance_view(), module="maintenance")

    @route(
        "POST",
        "/maintenance/work-orders",
        tags=["maintenance"],
        summary="Is emri ac",
        model=S.WorkOrder,
        status=201,
        body=S.WorkOrderCreate,
        errors={**E, **E404, **E422},
    )
    async def create_work_order(request: Request) -> Response:
        return await call(
            request,
            "maintenance.manage",
            lambda p, b: intel().create_work_order(p, b),
            module="maintenance",
            audit="maintenance.work_order",
        )

    @route(
        "POST",
        "/maintenance/work-orders/{id}/complete",
        tags=["maintenance"],
        summary="Is emrini tamamla (ilgili plan sayaci sifirlanir)",
        model=S.WorkOrder,
        body=S.WorkOrderComplete,
        body_required=False,
        errors={**E, **E404, **E422},
    )
    async def complete_work_order(request: Request, id: str) -> Response:  # noqa: A002
        return await call(
            request,
            "maintenance.manage",
            lambda p, b: intel().complete_work_order(p, id, b),
            module="maintenance",
            audit="maintenance.complete",
        )

    @route(
        "GET",
        "/healthz",
        tags=["health"],
        summary="Saglik (anahtarsiz, ic detay yok)",
        model=S.Health,
        errors={503: {"model": S.Health, "description": "Veritabani erisilemiyor"}},
        security=False,
    )
    async def healthz(request: Request) -> Response:
        return await call(request, None, lambda p, b: svc.healthz())

    # ---- panel girisi
    def panel_off() -> Response | None:
        if ctx.sessions is None or ctx.users is None:
            return _err(404, "NOT_FOUND", "panel girisi kapali")
        return None

    xrw = {
        "parameters": [
            {
                "name": "X-Requested-With",
                "in": "header",
                "required": True,
                "schema": {"type": "string"},
                "description": "CSRF korumasi",
            }
        ]
    }

    @route(
        "POST",
        "/auth/login",
        tags=["panel"],
        summary="Operator paneli girisi (kullanici/parola)",
        model=S.LoginResult,
        body=S.LoginRequest,
        security=False,
        extra=xrw,
        errors={
            401: {"model": S.Error, "description": "INVALID_CREDENTIALS"},
            403: {"model": S.Error},
            404: {"model": S.Error, "description": "Panel girisi kapali"},
            429: {"model": S.Error, "description": "TOO_MANY_ATTEMPTS (Retry-After: 60)"},
        },
        description=_LOGIN,
    )
    async def login(request: Request) -> Response:
        if (off := panel_off()) is not None:
            return off
        assert ctx.sessions is not None and ctx.users is not None
        if not request.headers.get("X-Requested-With"):
            return _err(403, "CSRF", "X-Requested-With basligi gerekli")
        body, failed = await _read_body(request)
        if failed is not None:
            return failed
        ip = _client_ip(request)
        if ctx.sessions.locked(ip):
            return _err(
                429, "TOO_MANY_ATTEMPTS", "cok fazla basarisiz giris, 1 dk sonra deneyin", {"Retry-After": "60"}
            )
        body = body if isinstance(body, dict) else {}
        p = await run_in_threadpool(ctx.users.check, str(body.get("username") or ""), str(body.get("password") or ""))
        if p is None:
            ctx.sessions.failed(ip)
            ctx.log(f"Panel girisi BASARISIZ: {body.get('username')!r} ({ip})", "warn")
            await run_in_threadpool(
                write_audit, None, "auth.login_failed", str(body.get("username") or "")[:64], {}, ip
            )
            return _err(401, "INVALID_CREDENTIALS", "kullanici adi ya da parola hatali")
        ctx.sessions.succeeded(ip)
        token, rec = ctx.sessions.create(p)
        ctx.log(f"Panel girisi: {p.name} ({p.role}) {ip}")
        await run_in_threadpool(write_audit, p, "auth.login", p.name, {}, ip)
        return _json_response(
            200,
            {"user": p.name, "role": p.role, "permissions": p.permissions, "expires": rec["expires"]},
            {"Set-Cookie": _cookie(ctx, token, int(ctx.sessions.ttl))},
        )

    @route(
        "POST",
        "/auth/logout",
        tags=["panel"],
        summary="Oturumu kapat (cerez silinir)",
        model=S.Ok,
        security=False,
        extra=xrw,
        errors={403: {"model": S.Error}, 404: {"model": S.Error}},
    )
    async def logout(request: Request) -> Response:
        if (off := panel_off()) is not None:
            return off
        assert ctx.sessions is not None
        if not request.headers.get("X-Requested-With"):
            return _err(403, "CSRF", "X-Requested-With basligi gerekli")
        _, failed = await _read_body(request)
        if failed is not None:
            return failed
        ctx.sessions.revoke(_session_token(request.headers.get("Cookie")))
        return _json_response(200, {"ok": True}, {"Set-Cookie": _cookie(ctx, "", 0)})

    @route(
        "GET",
        "/auth/me",
        tags=["panel"],
        summary="Gecerli kullanici (oturum ya da API anahtari)",
        model=S.Me,
        errors={401: {"model": S.Error}, 404: {"model": S.Error}},
    )
    async def me(request: Request) -> Response:
        if (off := panel_off()) is not None:
            return off
        p, via = _authenticate(ctx, request.headers)
        if p is None:
            return _err(401, "UNAUTHORIZED", "oturum yok")
        out: dict[str, Any] = {"user": p.name, "role": p.role, "permissions": p.permissions, "via": via}
        st = audit_store()
        if st is not None and via == "session":
            u = await run_in_threadpool(st.by_name, p.name)
            if u is not None:
                out.update(display_name=u["display_name"], must_change_password=u["must_change_password"])
        return _json_response(200, out)

    # ---- kullanicilar, lisans, denetim
    def user_store() -> UserStore:
        st = audit_store()
        if st is None:
            raise IdentityError(404, "NOT_FOUND", "kullanici yonetimi kapali (veritabani yok)")
        return st

    def license_info() -> dict[str, Any]:
        return (ctx.license or LicenseManager(None)).info()

    def guarded(fn: Callable[[], tuple[int, Any, dict[str, str]]]) -> tuple[int, Any, dict[str, str]]:
        try:
            return fn()
        except IdentityError as e:
            return error(e.status, e.code, e.message, e.field)
        except LicenseError as e:
            return error(422, "LICENSE_INVALID", str(e), "text")

    def seat_free(st: UserStore) -> None:
        lic = license_info()
        if st.active_count() >= lic["max_users"]:
            raise IdentityError(
                409, "LICENSE_LIMIT", f"lisans en fazla {lic['max_users']} aktif kullaniciya izin veriyor"
            )

    def changed(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
        return {k: [before[k], after[k]] for k in ("role", "display_name", "email", "active") if before[k] != after[k]}

    E_ID = {**E, **E404, **E409, **E422}

    @route(
        "GET",
        "/users",
        tags=["admin"],
        summary="Panel kullanicilari (izin users.manage)",
        model=S.UserList,
        errors={**E, **E404},
    )
    async def list_users(request: Request) -> Response:
        def h(p: Any, b: Any) -> tuple[int, Any, dict[str, str]]:
            st = user_store()
            return (
                200,
                {"items": st.list(), "max_users": license_info()["max_users"], "active_users": st.active_count()},
                {},
            )

        return await call(request, "users.manage", lambda p, b: guarded(lambda: h(p, b)))

    @route(
        "POST",
        "/users",
        tags=["admin"],
        summary="Kullanici ekle",
        model=S.User,
        status=201,
        body=S.UserCreate,
        errors=E_ID,
        description="Lisanstaki `max_users` dolduysa 409 `LICENSE_LIMIT`.",
    )
    async def create_user(request: Request) -> Response:
        ip = _client_ip(request)

        def h(p: Any, b: Any) -> tuple[int, Any, dict[str, str]]:
            m = S.UserCreate.model_validate(b)
            st = user_store()
            seat_free(st)
            u = st.create(m.username, m.role, m.password, m.display_name, m.email, m.must_change_password)
            st.audit(p, "user.create", u["username"], {"role": u["role"]}, ip)
            return 201, u, {"Location": f"{PREFIX}/users/{u['id']}"}

        return await call(request, "users.manage", lambda p, b: guarded(lambda: h(p, b)))

    @route(
        "PATCH",
        "/users/{id}",
        tags=["admin"],
        summary="Kullaniciyi guncelle (rol, ad, e-posta, aktiflik)",
        model=S.User,
        body=S.UserUpdate,
        errors=E_ID,
        description="Kendi rolunu dusuremez / kendini pasiflestiremez (409 `SELF_CHANGE`); son aktif admin "
        "korunur (409 `LAST_ADMIN`). Rol ya da aktiflik degisirse kullanicinin oturumlari kapanir.",
    )
    async def update_user(request: Request, id: int) -> Response:  # noqa: A002
        ip = _client_ip(request)

        def h(p: Any, b: Any) -> tuple[int, Any, dict[str, str]]:
            changes = S.UserUpdate.model_validate(b).model_dump(exclude_none=True)
            st = user_store()
            cur = st.get(id)
            if cur["username"] == p.name and (
                changes.get("role", cur["role"]) != cur["role"] or changes.get("active") is False
            ):
                raise IdentityError(409, "SELF_CHANGE", "kendi rolunuzu dusuremez ya da kendinizi pasiflestiremezsiniz")
            if changes.get("active") is True and not cur["active"]:
                seat_free(st)
            before, after = st.update(id, changes)
            if (before["role"], before["active"]) != (after["role"], after["active"]) and ctx.sessions:
                ctx.sessions.revoke_user(after["username"])
            st.audit(p, "user.update", after["username"], changed(before, after), ip)
            return 200, after, {}

        return await call(request, "users.manage", lambda p, b: guarded(lambda: h(p, b)))

    @route(
        "POST",
        "/users/{id}/reset-password",
        tags=["admin"],
        summary="Kullanicinin parolasini sifirla",
        model=S.User,
        body=S.PasswordReset,
        errors=E_ID,
    )
    async def reset_password(request: Request, id: int) -> Response:  # noqa: A002
        ip = _client_ip(request)

        def h(p: Any, b: Any) -> tuple[int, Any, dict[str, str]]:
            m = S.PasswordReset.model_validate(b)
            st = user_store()
            u = st.set_password(id, m.password, m.must_change_password)
            if ctx.sessions:
                ctx.sessions.revoke_user(u["username"])
            st.audit(p, "user.password_reset", u["username"], {}, ip)
            return 200, u, {}

        return await call(request, "users.manage", lambda p, b: guarded(lambda: h(p, b)))

    @route(
        "POST",
        "/auth/password",
        tags=["panel"],
        summary="Kendi parolani degistir (yalniz panel oturumu)",
        model=S.Ok,
        body=S.PasswordChange,
        errors={**E, **E404, **E422},
        description="Basarida butun oturumlarin kapanir, bu istege yeni oturum cerezi doner.",
    )
    async def change_password(request: Request) -> Response:
        ip = _client_ip(request)
        _, via = _authenticate(ctx, request.headers)

        def h(p: Any, b: Any) -> tuple[int, Any, dict[str, str]]:
            if via != "session" or ctx.sessions is None:
                raise IdentityError(403, "FORBIDDEN", "parola yalniz panel oturumuyla degistirilir")
            m = S.PasswordChange.model_validate(b)
            st = user_store()
            st.change_own_password(p.name, m.old_password, m.new_password)
            ctx.sessions.revoke_user(p.name)
            token, _ = ctx.sessions.create(p)
            st.audit(p, "auth.password_change", p.name, {}, ip)
            return 200, {"ok": True}, {"Set-Cookie": _cookie(ctx, token, int(ctx.sessions.ttl))}

        return await call(request, "fleet.view", lambda p, b: guarded(lambda: h(p, b)), essential=True)

    @route("GET", "/license", tags=["admin"], summary="Urun lisansi durumu", model=S.License, errors=E)
    async def get_license(request: Request) -> Response:
        return await call(request, "fleet.view", lambda p, b: (200, license_info(), {}))

    @route(
        "PUT",
        "/license",
        tags=["admin"],
        summary="Lisans yukle (izin license.manage)",
        model=S.License,
        body=S.LicenseUpload,
        errors={**E, **E422},
        description="Imza gecersizse 422 `LICENSE_INVALID`. Lisans suresi bitmis olsa da calisir.",
    )
    async def upload_license(request: Request) -> Response:
        ip = _client_ip(request)

        def h(p: Any, b: Any) -> tuple[int, Any, dict[str, str]]:
            m = S.LicenseUpload.model_validate(b)
            if ctx.license is None:
                raise IdentityError(404, "NOT_FOUND", "lisans yonetimi kapali")
            info = ctx.license.install(m.text, p.name)
            user_store().audit(
                p,
                "license.install",
                info["license_id"] or "",
                {"customer": info["customer"], "expires": info["expires"]},
                ip,
            )
            return 200, info, {}

        return await call(request, "license.manage", lambda p, b: guarded(lambda: h(p, b)), essential=True)

    @route(
        "GET",
        "/audit",
        tags=["admin"],
        summary="Denetim kaydi (yeniden eskiye)",
        model=S.AuditList,
        errors={**E, **E404},
    )
    async def list_audit(
        request: Request,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        before: Annotated[int | None, Query(ge=1)] = None,
        action: Annotated[str | None, Query(max_length=64, examples=["user.create"])] = None,
    ) -> Response:
        return await call(
            request,
            "audit.view",
            lambda p, b: guarded(lambda: (200, user_store().audit_list(limit, before, action), {})),
        )

    # ---- WebSocket
    @app.websocket(PREFIX + "/ws")
    async def live_ws(ws: WebSocket) -> None:
        headers = dict(ws.headers)
        token = ws.query_params.get("access_token")
        if token and "authorization" not in headers:
            headers["authorization"] = f"Bearer {token}"
        principal, _ = _authenticate(ctx, _Headers(headers))
        rt = ctx.runtime
        if principal is None or not principal.can("fleet.view") or rt is None:
            await ws.close(code=4401 if principal is None else 4403)
            return
        await ws.accept()
        sub = rt.live.subscribe()
        try:
            await ws.send_json({"type": "hello", "data": {"user": principal.name, "role": principal.role}})
            while True:
                msg = await sub.get()
                await ws.send_text(json.dumps(msg, ensure_ascii=False))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            sub.close()

    @app.websocket(PREFIX + "/bridge")
    async def bridge_ws(ws: WebSocket) -> None:
        rt = ctx.runtime
        token = ws.query_params.get("token") or ""
        if rt is None or not ctx.bridge_token or not hmac.compare_digest(token, ctx.bridge_token):
            await ws.close(code=4401)
            return
        await ws.accept()
        sub = rt.to_bridge.subscribe(maxsize=10000, replay=False)
        for m in await run_in_threadpool(rt.on_bridge_connect):
            await ws.send_text(json.dumps(m, ensure_ascii=False))

        async def pump() -> None:
            while True:
                m = await sub.get()
                await ws.send_text(json.dumps(m, ensure_ascii=False))

        task = asyncio.create_task(pump())
        try:
            while True:
                text = await ws.receive_text()
                try:
                    msg = json.loads(text)
                except ValueError:
                    continue
                if isinstance(msg, dict):
                    await run_in_threadpool(rt.handle_bridge, msg)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            task.cancel()
            sub.close()
            await run_in_threadpool(rt.on_bridge_disconnect)

    # ---- hatalar
    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException) -> Response:
        path = request.url.path
        if exc.status_code == 405:
            allowed = sorted({m for m, rx in route_table if rx.match(path)})
            return _err(405, "METHOD_NOT_ALLOWED", "metot desteklenmiyor", {"Allow": ", ".join(allowed)})
        if exc.status_code == 404:
            return _err(404, "NOT_FOUND", "bulunamadi")
        return _err(exc.status_code, "INTERNAL" if exc.status_code >= 500 else "INVALID_FIELD", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> Response:
        errs = exc.errors()
        field = ".".join(str(x) for x in errs[0]["loc"][1:]) if errs else None
        s, p, h = error(422, "INVALID_FIELD", f"gecersiz parametre: {field}: {errs[0]['msg'] if errs else ''}", field)
        return _json_response(s, p, h)

    if panel_dir:
        from movera_fleet.static_panel import mount_panel

        mount_panel(app, panel_dir)

    _install_openapi(app)
    app.add_middleware(ApiMiddleware, ctx=ctx)
    return app


class _Headers(dict):
    def get(self, key: str, default: Any = None) -> Any:
        return super().get(key.lower(), default)


# ---------------------------------------------------------------------- OpenAPI
def _install_openapi(app: FastAPI) -> None:
    from fastapi.openapi.utils import get_openapi

    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
            servers=app.servers,
            webhooks=app.webhooks.routes,
            tags=[
                {"name": t}
                for t in (
                    "orders",
                    "inventory",
                    "fleet",
                    "events",
                    "operator",
                    "insights",
                    "maintenance",
                    "admin",
                    "health",
                    "panel",
                )
            ],
        )
        comps = schema.setdefault("components", {})
        defs = comps.setdefault("schemas", {})
        for model in S.REQUEST_MODELS:
            js = model.model_json_schema(ref_template="#/components/schemas/{model}")
            for name, sub in js.pop("$defs", {}).items():
                defs.setdefault(name, sub)
            defs[model.__name__] = js
        comps["securitySchemes"] = {
            "bearerAuth": {
                "type": "http",
                "scheme": "bearer",
                "description": "API anahtari; sunucuda yalniz SHA-256 ozeti saklanir. Rol anahtara baglidir.",
            },
            "cookieAuth": {
                "type": "apiKey",
                "in": "cookie",
                "name": COOKIE,
                "description": "Panel oturumu (POST /auth/login). 12 saat, 30 dk hareketsizlikte biter.",
            },
        }
        schema["security"] = [{"bearerAuth": []}, {"cookieAuth": []}]
        # FastAPI'nin varsayilan dogrulama hatasi semasi yerine bizim hata govdemiz (davranis ayni)
        for item in schema.get("paths", {}).values():
            for op in item.values():
                r422 = op.get("responses", {}).get("422")
                if r422 and "HTTPValidationError" in json.dumps(r422):
                    op["responses"]["422"] = {
                        "description": "Gecersiz alan (INVALID_FIELD)",
                        "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Error"}}},
                    }
        defs.pop("HTTPValidationError", None)
        defs.pop("ValidationError", None)
        app.openapi_schema = schema
        return schema

    @app.webhooks.post(
        "fleetEvent",
        summary="Filo olayi (aboneye POST)",
        description=_WEBHOOK,
        openapi_extra={
            "parameters": [
                {
                    "name": n,
                    "in": "header",
                    "required": True,
                    "schema": {"type": "integer" if n.endswith("Timestamp") else "string"},
                }
                for n in ("X-Movera-Event", "X-Movera-Delivery", "X-Movera-Timestamp", "X-Movera-Signature")
            ],
            "requestBody": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Event"}}}},
        },
        responses={200: {"description": "2xx: alindi"}},
        operation_id="fleetEvent",
    )
    def fleet_event() -> None:  # pragma: no cover - yalniz sema
        """Webhook."""

    app.openapi = openapi  # type: ignore[method-assign]


_DESCRIPTION = """ERP/WMS entegrasyonu ve operator paneli icin senkron, kimlik dogrulamali filo API'si.

* Butun uclar (`/healthz`, `/auth/login`, `/auth/logout` haric) kimlik ister: `Authorization: Bearer <api-key>`
  (ERP) **ya da** panel oturum cerezi `movera_session`. Her rolun sabit bir izin kumesi vardir (`GET /auth/me`
  `permissions`); yetkisiz istek 403 `FORBIDDEN`. Roller: `admin`, `operator`, `technician`, `erp`, `viewer`.
* Cerezle gelen degistirici isteklerde (GET disi) `X-Requested-With` basligi zorunludur (yoksa 403 `CSRF`).
  `Authorization` basligi varsa cerez dikkate alinmaz.
* Hata govdesi her zaman `Error` semasindadir; `error.code` makine, `error.message` operator icin Turkcedir.
* Yol sonundaki `/` yok sayilir. Bilinmeyen yol 404 `NOT_FOUND`; bilinen yol + desteklenmeyen metot
  405 `METHOD_NOT_ALLOWED` + `Allow` basligi. Govde en fazla 64 KiB (413); gecersiz JSON 422 `INVALID_JSON`;
  bos POST govdesi `{}` sayilir; beklenmeyen hata 500 `INTERNAL`.
* Her API yaniti `Cache-Control: no-store` tasir. CORS yalniz yapilandirilmis origin'lere acilir.
* `/healthz` ayrica onek olmadan da sunulur. Zamanlar ISO 8601 UTC.
* Canli veri (WebSocket `/api/v2/ws`) ve ERP olaylari: asyncapi.yaml. Webhook: `webhooks.fleetEvent`.
"""
_ORDERS_POST = """Izin `orders.manage`. Dogrulama, istasyon rezervasyonu ve kayit tek kritik bolgede yapilir.

* Ayni `Idempotency-Key` + ayni govde -> saklanan cevap aynen doner (`Idempotent-Replayed: true`).
* Ayni `Idempotency-Key` + farkli govde -> 409 `IDEMPOTENCY_KEY_REUSED`.
* Anahtar yokken ayni `external_ref` + ayni govde -> 200 + mevcut siparis; farkli govde -> 409 `DUPLICATE_EXTERNAL_REF`.
* Pick istasyonunda palet yoksa 409 `PICK_EMPTY`; filo `mode=auto` iken 409 `MODE_CONFLICT`.
* Basarili yanit `Location: /api/v2/orders/{id}` basligi tasir."""
_ORDERS_DELETE = """Izin `orders.manage`. Siradaki siparis hemen `cancelled` olur (200). Calisan siparise
robota guvenli iptal gider, durum `cancelling` (202); sonuc `order.cancelled` olayi ile bildirilir. Bitmis siparis
409 `ORDER_FINISHED`."""
_RELOCATE = """Izin `fleet.control` ya da `inventory.manage`. `station` ya da `location` (ERP kodu) zorunlu.
Ilgili `pallet_recovery` alarmi cozulur, `pallet.moved` (reason=manual) yayinlanir. Robot hala yuklu bildiriyorsa
409 `ROBOT_STILL_LOADED`; istasyon doluysa 409 `DROP_OCCUPIED`."""
_LOGIN = """Basarili giriste HttpOnly, SameSite=Strict `movera_session` cerezi doner (12 saat, 30 dk hareketsizlik).
`X-Requested-With` basligi zorunludur. IP basina 5 basarisiz denemeden sonra 1 dk 429 `TOO_MANY_ATTEMPTS`."""
_WEBHOOK = """En az bir kez teslim edilir; alici `X-Movera-Delivery` (= olay id) ile tekillestirir. Abone basina `seq`
sirasi korunur; `max_attempts` sonra `dead` olan olay atlanir ve `webhook_dead` alarmi acilir. Alici `seq` boslugunu
`GET /events?after_seq=` ile doldurur. Imza: `X-Movera-Signature: sha256=<hex(HMAC_SHA256(secret,
"<timestamp>.<ham govde>"))>`, zaman damgasi +/-300 s. 2xx basari; 408/429/5xx ve ag hatalari ustel bekleme ile
tekrar denenir; diger 4xx kalici hatadir."""

_INSIGHTS = """Gorev gecmisi ve telemetriden egitilen modeller (yalniz numpy; ~60 sn onbellek):

* **ETA**: ridge regresyon (mesafe, bolge, oncelik, gunun saati), 5 katli capraz dogrulamali MAE / R2.
* **Talep tahmini**: Holt-Winters, hafta ici/sonu profil regresyonu ve mevsimsel naif arasindan son gun geri
  testiyle otomatik secim; %80 tahmin araligi.
* **Anomali**: robot basina gunluk ozelliklerin (gorev suresi / ETA, hata orani, batarya tuketimi) medyan/MAD
  z skoru; referans robotun kendi gecmisi ve ayni gun filo.
* **Batarya sagligi**: gorevde tuketim hizindan SoH egilimi ve %80 esigine kalan gun.
* **Filo boyutlandirma**: M/M/c (Erlang C) ile robot sayisina gore kullanim ve bekleme.

Oneriler danismandir; filo cekirdeginin davranisini degistirmez. `demo: true`: sentetik gecmis kullaniliyor."""
