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
Role = Literal["admin", "operator", "technician", "erp", "viewer"]
FailureCode = Literal[
    "PICK_FAILED",
    "DROP_FAILED",
    "NAV_FAILED",
    "CANCELLED_BY_OPERATOR",
    "CANCELLED_BY_ERP",
    "ROBOT_LOST",
    "FLEET_RESTART",
    "UNKNOWN",
    "BATTERY_CRITICAL",
    "ENERGY_INSUFFICIENT",
    "CHARGE_TARGET_UNAUTHORIZED",
    "DOCK_FAILED",
    "CHARGE_NOT_CONFIRMED",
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
    "LOAD_MISMATCH",
    "LOAD_TYPE_UNSUPPORTED",
    "DUPLICATE_EXTERNAL_REF",
    "IDEMPOTENCY_KEY_REUSED",
    "ORDER_FINISHED",
    "MODE_CONFLICT",
    "ROBOT_STILL_LOADED",
    "ALARM_RESOLVED",
    "ESTOP_ACTIVE",
    "ROBOT_OFFLINE",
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
    "USER_EXISTS",
    "WEAK_PASSWORD",
    "LAST_ADMIN",
    "SELF_CHANGE",
    "LICENSE_LIMIT",
    "LICENSE_INVALID",
    "LICENSE_EXPIRED",
    "MODULE_DISABLED",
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
class RobotDims(BaseModel):
    """Robot modelinden gelen olculer (m); govde ve tasinan yuk ayri."""

    robot_length: float
    robot_width: float
    load_length: float
    load_width: float


class ChargeStatus(BaseModel):
    docked: bool = Field(description="Sarj noktasina temas toleransi icinde hizalandi (kestirilen poza gore)")
    contact: bool = Field(description="Sarj temasi var")
    charging: bool = Field(description="Sarj akimi var")
    source: Literal["simulated", "hardware"] = Field(description="contact / charging tahmin mi, olcum mu")
    fault: str | None = Field(examples=["DOCK_FAILED", "CONTACT_LOST", "ENERGY_INSUFFICIENT"])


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
    load_types: list[Literal["pallet", "stand"]] = Field(
        description="Tasiyabildigi yuk tipleri: pallet (palet robotu), stand (MOVERA Cart yuk sehpasi)"
    )
    restart_required: bool = Field(
        default=False, description="Acil durdurma kalkti; hareket icin POST /restart ile izin gerekli"
    )
    charge_lock: bool = Field(default=False, description="Kritik pil: robot sarj olana kadar tasima almaz")
    charge: ChargeStatus | None = Field(default=None, description="Eski ajanlarda yok (null)")
    profile: str | None = Field(default=None, examples=["small", "movera_cart"])
    dims: RobotDims | None = Field(default=None, description="Robot bazli olculer (karma filo)")


class RobotList(BaseModel):
    items: list[Robot]


class Station(BaseModel):
    name: str
    erp_location: str | None
    type: str = Field(examples=["charge", "inbound", "storage", "production", "outbound"])
    zone: str | None
    load: Literal["pallet", "stand"] = Field(
        description="Istasyondaki yuk tipi; siparisi yalniz bu tipi tasiyan robotlar alir"
    )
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


class RestartRequest(BaseModel):
    robot: str = Field(description="Robot adi ya da `all` (acil durdurmasi suren / bagli olmayan robotlar atlanir)")


class RestartState(BaseModel):
    authorized: list[str] = Field(description="Bu istekle izin gonderilen robotlar")
    restart_required: dict[str, bool] = Field(
        description="Kilit robot izni onaylayinca kalkar (genelde < 1 s); 5 s icinde onay gelmezse izin duser"
    )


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
    source: str = Field(examples=["movera-fleet"])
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
    permissions: list[str] = Field(description="Rolun izinleri (ornek: fleet.view, fleet.control)")
    expires: float = Field(description="Oturum bitisi (Unix saniye)")


class Me(BaseModel):
    user: str
    role: Role
    permissions: list[str] = Field(description="Rolun izinleri")
    via: Literal["session", "key"]
    display_name: str = ""
    must_change_password: bool = False


# ---------------------------------------------------------------------- kullanicilar, lisans, denetim
class User(BaseModel):
    id: int
    username: str
    display_name: str
    email: str
    role: Role
    active: bool
    must_change_password: bool
    created_at: float
    last_login_at: float | None


class UserList(BaseModel):
    items: list[User]
    max_users: int = Field(description="Lisansin izin verdigi aktif kullanici sayisi")
    active_users: int


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9][a-z0-9._-]{2,31}$")
    role: Role
    password: str = Field(min_length=10, max_length=256, json_schema_extra={"format": "password"})
    display_name: str = Field("", max_length=128)
    email: str = Field("", max_length=254)
    must_change_password: bool = Field(True, description="Ilk giriste parolasini degistirsin")


class UserUpdate(BaseModel):
    role: Role | None = None
    display_name: str | None = Field(None, max_length=128)
    email: str | None = Field(None, max_length=254)
    active: bool | None = None


class PasswordReset(BaseModel):
    password: str = Field(min_length=10, max_length=256, json_schema_extra={"format": "password"})
    must_change_password: bool = True


class PasswordChange(BaseModel):
    old_password: str = Field(json_schema_extra={"format": "password"})
    new_password: str = Field(min_length=10, max_length=256, json_schema_extra={"format": "password"})


LicenseModule = Literal["insights", "maintenance", "analytics", "erp"]


class License(BaseModel):
    status: Literal["valid", "grace", "expired", "demo", "invalid"]
    message: str
    license_id: str | None
    customer: str | None
    site: str | None
    issued: str | None
    expires: str | None
    days_left: int | None
    max_users: int
    max_robots: int
    modules: list[LicenseModule]
    read_only: bool = Field(description="Suresi ve toleransi bitti: degistiren istekler 402 (e-stop haric)")


class LicenseUpload(BaseModel):
    text: str = Field(min_length=10, max_length=8192, description="gen_license.py ciktisi")


class AuditEntry(BaseModel):
    id: int
    at: float
    actor: str
    role: str
    action: str
    target: str
    detail: dict[str, Any]
    ip: str


class AuditList(BaseModel):
    items: list[AuditEntry]
    next: int | None = Field(description="Sonraki sayfa icin `before`")


# ---------------------------------------------------------------------- ongoruler (ML)
Severity = Literal["critical", "warning", "info"]


class InsightsKpis(BaseModel):
    orders_next_24h: float | None
    peak_hour: str | None
    forecast_method: str | None
    eta_mae_s: float | None
    eta_improvement: float | None = Field(description="Capraz dogrulamada taban cizgisine gore MAE iyilesmesi (0..1)")
    eta_samples: int | None
    anomalies: int
    warnings: int
    battery_attention: int
    maintenance_due: int
    open_work_orders: int
    recommended_robots: int | None
    current_robots: int
    availability: float


class Recommendation(BaseModel):
    severity: Severity
    kind: Literal["anomaly", "battery", "capacity", "demand"]
    robot: str | None
    title: str
    text: str


class InsightsSummary(BaseModel):
    generated_at: str
    trained_at: str
    train_ms: float
    demo: bool
    kpis: InsightsKpis
    recommendations: list[Recommendation]


class FeatureWeight(BaseModel):
    feature: str
    weight: float


class EtaModelMetrics(BaseModel):
    status: Literal["ok", "insufficient_data"]
    samples: int
    min_samples: int | None = None
    mae_s: float | None = None
    baseline_mae_s: float | None = None
    improvement: float | None = None
    r2: float | None = None
    mean_exec_s: float | None = None
    mean_wait_s: float | None = None
    importance: list[FeatureWeight] | None = None


class EtaPrediction(BaseModel):
    order: str
    state: OrderState
    robot: str | None
    pick: str | None
    drop: str | None
    priority: int | None
    wait_s: float
    remaining_s: float
    eta: str
    eta_low: str
    eta_high: str


class EtaPredictions(BaseModel):
    model: EtaModelMetrics
    trained_at: str
    demo: bool
    predictions: list[EtaPrediction]


class HourCount(BaseModel):
    hour: str
    orders: int


class ForecastPoint(BaseModel):
    hour: str
    orders: float
    low: float
    high: float


class Peak(BaseModel):
    hour: str
    orders: float


class DemandForecast(BaseModel):
    history: list[HourCount]
    horizon_h: int
    method: Literal["holt_winters", "profile_regression", "seasonal_naive", "mean"]
    status: Literal["ok", "insufficient_data"]
    forecast: list[ForecastPoint]
    total_next_24h: float | None = None
    peak: Peak | None = None
    backtest: dict[str, float] | None = Field(None, description="Aday model -> son gun geri test MAE")
    demo: bool
    trained_at: str


class AnomalyFinding(BaseModel):
    feature: Literal["exec_ratio", "failure_rate", "drain_rate"]
    label: str
    value: float
    baseline: float
    z: float
    reference: Literal["own", "fleet"]
    text: str


class AnomalyDay(BaseModel):
    day: str
    exec_ratio: float | None
    failure_rate: float | None
    drain_rate: float | None
    tasks: float | None


class RobotAnomaly(BaseModel):
    robot: str
    score: float
    level: Literal["anomaly", "warning", "normal"]
    day: str
    findings: list[AnomalyFinding]
    trend: list[AnomalyDay]


class AnomalyReport(BaseModel):
    day: str | None
    threshold: float
    robots: list[RobotAnomaly]
    demo: bool


class SohPoint(BaseModel):
    day: str
    soh: float


class BatteryItem(BaseModel):
    robot: str
    cycles: int
    soh: float | None
    trend_per_day: float | None
    days_to_eol: float | None
    status: Literal["good", "watch", "replace", "insufficient_data"]
    history: list[SohPoint]
    fit_r2: float | None = None


class BatteryReport(BaseModel):
    eol_soh: float
    robots: list[BatteryItem]
    demo: bool


class HeatStation(BaseModel):
    name: str
    x: float
    y: float
    zone: str | None


class Hotspot(BaseModel):
    x: float
    y: float
    occupancy: int
    congestion: int
    near: str | None


class Heatmap(BaseModel):
    cell: float
    x0: float
    y0: float
    width: int
    height: int
    occupancy: list[int] = Field(description="Satir oncelikli (y sonra x) hucre gecis sayilari")
    congestion: list[int] = Field(description="Iki robotun 2.5 m'den yakin gectigi orneklerin sayisi")
    max_occupancy: int
    max_congestion: int
    samples: int
    stations: list[HeatStation]
    hotspots: list[Hotspot]
    demo: bool


class SizingRow(BaseModel):
    robots: int
    utilization: float
    p_wait: float
    mean_wait_s: float | None
    p_wait_over_target: float
    meets_target: bool


class FleetSizing(BaseModel):
    rate_per_h: float
    service_s: float
    availability: float
    target_wait_s: float
    max_utilization: float
    current_robots: int
    recommended_robots: int | None
    rate_source: Literal["forecast_peak", "input"]
    table: list[SizingRow]
    demo: bool


class RetrainForecast(BaseModel):
    method: str | None
    backtest: dict[str, float] | None


class RetrainResult(BaseModel):
    trained_at: str
    train_ms: float
    samples: int
    eta: EtaModelMetrics
    forecast: RetrainForecast


# ---------------------------------------------------------------------- bakim
WorkOrderKind = Literal["inspection", "battery", "drive", "repair", "other"]
WorkOrderPriority = Literal["low", "normal", "high"]


class MaintenancePlan(BaseModel):
    id: str
    kind: WorkOrderKind
    title: str
    metric: Literal["hours", "km", "cycles"]
    interval: float


class PlanStatus(BaseModel):
    plan: str
    kind: WorkOrderKind
    title: str
    metric: Literal["hours", "km", "cycles"]
    interval: float
    used: float
    remaining: float
    ratio: float
    status: Literal["ok", "due_soon", "overdue"]


class RobotCountersView(BaseModel):
    hours: float
    km: float
    cycles: int


class RobotMaintenance(BaseModel):
    robot: str
    counters: RobotCountersView
    plans: list[PlanStatus]
    open_orders: int


class WorkOrder(BaseModel):
    id: str = Field(examples=["WO-1"])
    robot: str
    kind: WorkOrderKind
    title: str
    priority: WorkOrderPriority
    status: Literal["open", "done"]
    source: Literal["manual", "schedule", "predictive"]
    note: str
    plan: str | None
    created_at: float
    created_by: str | None
    completed_at: float | None
    completed_by: str | None
    resolution: str | None
    meta: dict[str, Any]


class MaintenanceView(BaseModel):
    plans: list[MaintenancePlan]
    robots: list[RobotMaintenance]
    work_orders: list[WorkOrder]
    demo: bool


class WorkOrderCreate(BaseModel):
    robot: str = Field(examples=["robot1"])
    kind: WorkOrderKind = "other"
    title: str = Field(min_length=1, max_length=120)
    priority: WorkOrderPriority = "normal"
    note: str = Field("", max_length=1000)


class WorkOrderComplete(BaseModel):
    resolution: str | None = Field(None, max_length=1000)


REQUEST_MODELS: list[type[BaseModel]] = [
    OrderCreate,
    OperatorOrderCreate,
    Relocate,
    AlarmResolve,
    EstopRequest,
    RestartRequest,
    OnOff,
    ModeRequest,
    GotoRequest,
    SimCommand,
    LoginRequest,
    WorkOrderCreate,
    WorkOrderComplete,
    UserCreate,
    UserUpdate,
    PasswordReset,
    PasswordChange,
    LicenseUpload,
]
