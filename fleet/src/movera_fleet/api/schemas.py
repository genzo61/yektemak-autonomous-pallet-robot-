"""API v2 Pydantic modelleri.

Bu modeller OpenAPI semasini (docs/api/openapi.yaml) uretir. Yanit govdeleri FleetService'in
dondurdugu sozluklerdir ve aynen (byte duzeyinde) gonderilir; modeller sozlesmeyi belgeler.
Istek govdeleri de dogrulama kurallari ve hata mesajlari degismesin diye FleetService'te
dogrulanir; buradaki istek modelleri yalnizca sema icindir.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

OrderState = Literal["queued", "assigned", "running", "cancelling", "done", "failed", "cancelled"]
FleetMode = Literal["manual", "auto", "erp"]
Role = Literal["erp", "operator", "admin"]
FailureCode = Literal[
    "PICK_FAILED",
    "DROP_FAILED",
    "NAV_FAILED",
    "CANCELLED_BY_OPERATOR",
    "CANCELLED_BY_ERP",
    "ROBOT_LOST",
    "FLEET_RESTART",
    "UNKNOWN",
]
ErrorCode = Literal[
    "UNKNOWN_STATION",
    "UNKNOWN_LOCATION",
    "SAME_STATION",
    "NOT_PALLET_STATION",
    "UNKNOWN_ROBOT",
    "INVALID_FIELD",
    "INVALID_JSON",
    "PICK_EMPTY",
    "DROP_OCCUPIED",
    "STATION_RESERVED",
    "PALLET_MISMATCH",
    "OVERWEIGHT",
    "DUPLICATE_EXTERNAL_REF",
    "IDEMPOTENCY_KEY_REUSED",
    "ORDER_FINISHED",
    "MODE_CONFLICT",
    "ROBOT_STILL_LOADED",
    "ALARM_RESOLVED",
    "SIM_UNAVAILABLE",
    "UNAUTHORIZED",
    "INVALID_CREDENTIALS",
    "FORBIDDEN",
    "CSRF",
    "NOT_FOUND",
    "METHOD_NOT_ALLOWED",
    "PAYLOAD_TOO_LARGE",
    "TOO_MANY_ATTEMPTS",
    "INTERNAL",
    "API_UNAVAILABLE",
]
EventType = Literal[
    "order.accepted",
    "order.assigned",
    "order.picked",
    "order.delivered",
    "order.failed",
    "order.cancelled",
    "pallet.moved",
    "alarm.raised",
    "alarm.resolved",
]


class _M(BaseModel):
    model_config = ConfigDict(extra="allow")


# ---------------------------------------------------------------------- hata
class ErrorBody(BaseModel):
    code: ErrorCode
    message: str
    field: str | None
    details: dict[str, Any]


class Error(BaseModel):
    """Butun hatalar bu bicimdedir; `error.code` makine, `error.message` operator icindir."""

    error: ErrorBody


# ---------------------------------------------------------------------- ortak
class Ok(BaseModel):
    ok: bool


class Health(BaseModel):
    ok: bool
    db: bool
    version: str = Field(examples=["2.0.0"])


class LocationRef(BaseModel):
    kind: Literal["station", "robot", "unknown"]
    station: str | None
    robot: str | None
    erp_location: str | None


class PalletInfo(BaseModel):
    id: str | None = Field(default=None, max_length=64)
    sku: str | None = Field(default=None, max_length=64)
    lot: str | None = Field(default=None, max_length=64)
    weight_kg: float | None = Field(default=None, ge=0, le=100000)


class Pallet(PalletInfo):
    location: LocationRef
    since: str | None = Field(description="ISO 8601 UTC")


class FleetControl(BaseModel):
    mode: FleetMode
    auto: bool
    dispatch_enabled: bool
    dispatch_paused_reason: str | None = Field(examples=["restore"])


# ---------------------------------------------------------------------- siparis
class OrderCreate(BaseModel):
    """`pick` veya `pick_location`, `drop` veya `drop_location` zorunlu; ikisi verilip celisirse 422."""

    external_ref: str = Field(min_length=1, max_length=64)
    pick: str | None = Field(default=None, description="Istasyon adi")
    pick_location: str | None = Field(default=None, description="ERP lokasyon kodu")
    drop: str | None = None
    drop_location: str | None = None
    priority: int = Field(default=5, ge=0, le=9, description="9 en acil")
    deadline: str | None = Field(default=None, description="ISO 8601, duvar saati (UTC)")
    pallet: PalletInfo | None = None
    robot: str | None = Field(default=None, description="Belirli robot istegi (bos = otomatik)")
    metadata: dict[str, Any] | None = Field(default=None, description="En fazla 2 KB, aynen geri doner")


class OperatorOrderCreate(OrderCreate):
    """OrderCreate ile ayni; `external_ref` istege bagli (kaynak: operator)."""

    external_ref: str | None = Field(default=None, max_length=64)  # type: ignore[assignment]


class Order(BaseModel):
    id: str = Field(examples=["T57"])
    external_ref: str | None
    source: Literal["erp", "operator", "auto", "system"]
    state: OrderState
    picked: bool
    priority: int
    deadline: str | None
    robot: str | None
    pick: LocationRef
    drop: LocationRef
    pallet: Pallet | None
    failure_code: FailureCode | None
    message: str
    metadata: dict[str, Any]
    created: str | None
    started: str | None
    finished: str | None


class OrderList(BaseModel):
    items: list[Order]
    next: str | None = Field(description="Sonraki sayfa icin `after` degeri")


# ---------------------------------------------------------------------- filo / envanter
class Robot(BaseModel):
    name: str
    home: str = Field(description="Sarj istasyonu")
    state: Literal["offline", "idle", "busy", "charging", "estop", "error", "reserve"]
    step: str
    task_id: str | None
    battery: float
    x: float
    y: float
    yaw: float
    loaded: bool
    pallet: str | None
    last_seen: float = Field(description="Son durum mesaji (filo saati, s)")
    estop: bool
    tasks_done: int
    gnss: dict[str, Any] | None
    autopilot: dict[str, Any] | None
    payload_kg: float | None


class RobotList(BaseModel):
    items: list[Robot]


class Station(BaseModel):
    name: str
    erp_location: str | None
    type: str = Field(examples=["charge", "inbound", "storage", "production", "outbound"])
    zone: str | None
    x: float
    y: float
    yaw: float
    pallet: str | None
    reserved_by: str | None


class StationList(BaseModel):
    items: list[Station]


class PalletList(BaseModel):
    items: list[Pallet]


class Relocate(BaseModel):
    station: str | None = None
    location: str | None = Field(default=None, description="ERP lokasyon kodu (station yerine)")
    note: str | None = Field(default=None, max_length=200)


class Alarm(BaseModel):
    id: int
    kind: str = Field(examples=["pallet_recovery", "pallet_unknown", "webhook_dead"])
    message: str
    level: Literal["warn", "error"]
    robot: str | None
    pallet_id: str | None
    task_id: str | None
    resolution: str | None
    by: str | None
    subject: str | None
    created: str | None
    resolved: str | None


class AlarmList(BaseModel):
    items: list[Alarm]


class AlarmResolve(BaseModel):
    resolution: str | None = Field(default=None, max_length=200)


class EstopRequest(BaseModel):
    robot: str = "all"
    on: bool


class EstopState(BaseModel):
    estop: dict[str, bool]


class OnOff(BaseModel):
    on: bool


class ModeRequest(BaseModel):
    mode: FleetMode


class GotoRequest(BaseModel):
    target: str | None = Field(default=None, description="Bos ise robotun sarj istasyonu")


class GotoResult(BaseModel):
    id: str
    robot: str
    target: str
    state: OrderState


class SimCommand(BaseModel):
    down: bool | None = Field(default=None, description="base_station icin zorunlu")
    weather: Literal["clear", "rain", "fog"] | None = None
    obstacle: Literal["spawn", "remove"] | None = None
    x: float | None = None
    y: float | None = None
    actors: bool | None = None


class SimResult(BaseModel):
    ok: bool
    command: dict[str, Any]


# ---------------------------------------------------------------------- olaylar
class AlarmRecord(_M):
    """Olaylardaki ham alarm kaydi (created/resolved filo saati, *_at duvar saati)."""

    id: int
    kind: str
    message: str


class OrderEventData(_M):
    order_id: str
    external_ref: str | None = None
    source: str | None = None
    state: OrderState | None = None
    robot: str | None = None
    pallet: PalletInfo | None = None
    from_: LocationRef | None = Field(default=None, alias="from")
    to: LocationRef | None = None
    failure_code: FailureCode | None = None
    message: str | None = None


class PalletMovedData(_M):
    pallet: PalletInfo
    from_: LocationRef | None = Field(default=None, alias="from")
    to: LocationRef | None = None
    reason: Literal["order", "manual", "auto_ship", "restore"] | str
    order_id: str | None = None
    external_ref: str | None = None


class AlarmEventData(_M):
    alarm: AlarmRecord


class Event(BaseModel):
    id: str = Field(examples=["evt_8f2c1d"])
    seq: int = Field(description="Site icinde monoton artan")
    type: EventType
    spec: str = Field(examples=["1.0"])
    occurred_at: str
    sim_t: float | None = Field(default=None, description="Simulasyon zamani (varsa)")
    site: str = Field(examples=["PORT01"])
    source: str = Field(examples=["yektemak-fleet"])
    data: OrderEventData | PalletMovedData | AlarmEventData


class EventList(BaseModel):
    items: list[Event]
    last_seq: int


class Timeline(BaseModel):
    items: list[Event]


class ThroughputBucket(BaseModel):
    hour: str
    done: int


class Durations(BaseModel):
    mean: float | None
    p50: float | None
    p90: float | None


class RobotUsage(BaseModel):
    name: str
    done: int
    utilization: float = Field(ge=0, le=1)


class Analytics(BaseModel):
    hours: int
    since: str
    until: str
    throughput: list[ThroughputBucket]
    done: int
    failed: int
    cancelled: int
    duration_s: Durations
    failure_codes: dict[str, int]
    robots: list[RobotUsage]


class OutboxSubscriber(BaseModel):
    name: str
    pending: int
    dead: int
    last_sent_seq: int
    last_error: str | None


class OutboxItem(_M):
    id: int
    event_seq: int
    event_type: str
    subscriber: str
    status: Literal["pending", "sent", "dead", "skipped"]
    attempts: int
    next_attempt_at: str | None
    last_error: str | None
    sent_at: str | None


class Outbox(BaseModel):
    subscribers: list[OutboxSubscriber]
    items: list[OutboxItem]


class OutboxRetry(BaseModel):
    id: int
    status: Literal["pending"]


# ---------------------------------------------------------------------- panel girisi
class LoginRequest(BaseModel):
    username: str
    password: str = Field(json_schema_extra={"format": "password"})


class LoginResult(BaseModel):
    user: str
    role: Role
    expires: float = Field(description="Oturum bitisi (Unix saniye)")


class Me(BaseModel):
    user: str
    role: Role
    via: Literal["session", "key"]


REQUEST_MODELS: list[type[BaseModel]] = [
    OrderCreate,
    OperatorOrderCreate,
    Relocate,
    AlarmResolve,
    EstopRequest,
    OnOff,
    ModeRequest,
    GotoRequest,
    SimCommand,
    LoginRequest,
]
