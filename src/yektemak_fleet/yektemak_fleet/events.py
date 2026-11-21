"""ERP olay zarfi ve teslimi (transactional outbox -> webhook / MQTT). ROS bagimsiz.

Akis: core alan olayi uretir -> store ayni transaction'da `events` + abone basina `outbox`
satiri yazar -> WebhookSender kendi sqlite baglantisiyla outbox'i okur ve teslim eder.

Teslim kurallari
* Abone basina seq sirasi korunur: bas olay teslim edilemezse sonrakiler bekler.
* Tekrar: ustel bekleme (base * 2^(n-1), en fazla max_delay) +/- jitter.
* max_attempts dolunca olay 'dead' olur, on_dead cagrilir (alarm) ve siradaki olaya gecilir;
  alici seq boslugunu GET /api/v2/events?after_seq= ile doldurur.
* 2xx basari. 408/429/5xx ve ag hatalari tekrar denenir; diger 4xx kalici hatadir (dead).
* En az bir kez teslim: alici X-Yektemak-Delivery (= olay id) ile tekillestirir.

Imza: X-Yektemak-Signature: sha256=hex(HMAC_SHA256(secret, f"{timestamp}.{govde}"))
"""

import fnmatch
import hashlib
import hmac
import json
import os
import random
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, List, Optional

import yaml

SPEC_VERSION = "1.0"
SOURCE = "yektemak-fleet"
USER_AGENT = "yektemak-fleet-webhook/1.0"
SIGNATURE_TOLERANCE = 300


def iso(ts):
    if ts is None:
        return None
    return datetime.fromtimestamp(float(ts), timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z")


def parse_iso(text):
    """ISO 8601 -> epoch s (Z ya da +hh:mm). Saat dilimi yoksa UTC kabul edilir."""
    d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


# ---------------------------------------------------------------------- konum ve zarf
def location_ref(loc, erp_of=None):
    """'station:IN_1' | 'robot:robot1' | 'unknown' -> {kind, station, robot, erp_location}."""
    erp_of = erp_of or (lambda _s: None)
    if not loc or loc == "unknown":
        return {"kind": "unknown", "station": None, "robot": None, "erp_location": None}
    kind, _, name = loc.partition(":")
    if kind == "station":
        return {"kind": "station", "station": name, "robot": None, "erp_location": erp_of(name)}
    if kind == "robot":
        return {"kind": "robot", "station": None, "robot": name, "erp_location": None}
    return {"kind": "unknown", "station": None, "robot": None, "erp_location": None}


def build_envelope(row, site="", erp_of=None):
    """events tablosu satiri -> ERP'ye giden zarf (adaptor/ERP'den bagimsiz genel sema)."""
    payload = row["payload"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    data = dict(payload.get("data", {}))
    for k in ("from", "to"):
        if k in data and (data[k] is None or isinstance(data[k], str)):
            data[k] = location_ref(data[k], erp_of)
    return {
        "id": row["id"], "seq": row["seq"], "type": row["type"], "spec": SPEC_VERSION,
        "occurred_at": iso(row["occurred_at"]), "sim_t": payload.get("sim_t"),
        "site": site, "source": SOURCE, "data": data,
    }


def encode(envelope):
    return json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


# ---------------------------------------------------------------------- imza
def sign(secret, timestamp, body):
    mac = hmac.new(secret.encode(), f"{int(timestamp)}.".encode() + body, hashlib.sha256)
    return "sha256=" + mac.hexdigest()


def verify(secret, timestamp, signature, body, now=None, tolerance=SIGNATURE_TOLERANCE):
    """Alici tarafi dogrulama (mock ERP ve dokumandaki ornek bunu kullanir)."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    now = time.time() if now is None else now
    if abs(now - ts) > tolerance:
        return False
    return hmac.compare_digest(sign(secret, ts, body), signature or "")


# ---------------------------------------------------------------------- abone ayarlari
@dataclass
class Subscriber:
    name: str
    url: str = ""
    secret: str = ""
    kind: str = "webhook"            # webhook | mqtt
    events: List[str] = field(default_factory=lambda: ["*"])
    timeout: float = 5.0
    max_attempts: int = 20

    def wants(self, event_type):
        return any(fnmatch.fnmatchcase(event_type, p) for p in self.events)


@dataclass
class EventsConfig:
    subscribers: List[Subscriber] = field(default_factory=list)
    mqtt: dict = field(default_factory=dict)


def load_events_config(path):
    """Webhook/MQTT ayarlari (git disi dosya; ornek: docs/PHASE6_ERP.md).

    webhooks:
      - name: erp
        url: https://erp.example/hooks/fleet
        secret_env: YEKTEMAK_WEBHOOK_SECRET_ERP   # ya da secret: ...
        events: ["order.*", "pallet.moved"]
    mqtt: {enabled: false, host: localhost, port: 1883, topic_prefix: yektemak}
    """
    if not path or not os.path.exists(path):
        return EventsConfig()
    with open(path) as f:
        d = yaml.safe_load(f) or {}
    subs, names = [], set()
    for w in d.get("webhooks") or []:
        secret = w.get("secret") or os.environ.get(w.get("secret_env", ""), "")
        if not w.get("name") or not w.get("url"):
            raise ValueError("webhook icin name ve url zorunlu")
        if not secret:
            raise ValueError(f"webhook {w['name']}: secret ya da secret_env gerekli")
        if w["name"] in names:
            raise ValueError(f"webhook adi tekrar ediyor: {w['name']}")
        names.add(w["name"])
        subs.append(Subscriber(w["name"], w["url"], secret, "webhook", list(w.get("events") or ["*"]),
                               float(w.get("timeout", 5.0)), int(w.get("max_attempts", 20))))
    mqtt = d.get("mqtt") or {}
    if mqtt.get("enabled"):
        subs.append(Subscriber("mqtt", kind="mqtt", events=list(mqtt.get("events") or ["*"]),
                               max_attempts=int(mqtt.get("max_attempts", 20))))
    return EventsConfig(subs, mqtt)


# ---------------------------------------------------------------------- tasima
class DeliveryError(Exception):
    def __init__(self, message, permanent=False):
        super().__init__(message)
        self.permanent = permanent


def http_transport(url, headers, body, timeout):
    """POST; HTTP durum kodunu doner, ag hatasinda DeliveryError."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError) as e:
        raise DeliveryError(f"baglanti hatasi: {e}")


def make_mqtt_transport(cfg):
    """paho-mqtt opsiyonel. Yoksa acik hata mesaji."""
    try:
        import paho.mqtt.client as mqtt  # noqa: PLC0415
    except ImportError as e:
        raise RuntimeError("MQTT acik ama paho-mqtt kurulu degil: pip install paho-mqtt") from e
    client = mqtt.Client(client_id=cfg.get("client_id", "yektemak-fleet"))
    if cfg.get("username"):
        client.username_pw_set(cfg["username"], cfg.get("password") or os.environ.get(
            cfg.get("password_env", ""), ""))
    client.connect(cfg.get("host", "localhost"), int(cfg.get("port", 1883)))
    client.loop_start()
    prefix = cfg.get("topic_prefix", "yektemak")

    def publish(envelope, body, timeout):
        info = client.publish(f"{prefix}/{envelope['site'] or 'site'}/events/{envelope['type']}",
                              body, qos=1)
        info.wait_for_publish(timeout)
        if not info.is_published():
            raise DeliveryError("mqtt yayini onaylanmadi")
        return 200
    return publish


# ---------------------------------------------------------------------- gonderici
class WebhookSender:

    def __init__(self, db_path, subscribers, site="", erp_of=None, clock=time.time,
                 transport: Callable = http_transport, mqtt_publish: Optional[Callable] = None,
                 base_delay=2.0, max_delay=300.0, jitter=0.2, rng=None,
                 on_dead: Optional[Callable] = None, batch=50, log=None):
        self.db_path = db_path
        self.subs = {s.name: s for s in subscribers}
        self.site, self.erp_of = site, erp_of
        self.clock, self.transport, self.mqtt_publish = clock, transport, mqtt_publish
        self.base_delay, self.max_delay, self.jitter = base_delay, max_delay, jitter
        self.rng = rng or random.Random()
        self.on_dead = on_dead
        self.batch = batch
        self.log = log or (lambda text, level="info": None)
        self._conn = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    @property
    def conn(self):
        if self._conn is None:
            # Gonderici kendi baglantisini kullanir (WAL: core yazarken okuyabilir)
            self._conn = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None,
                                         timeout=5.0)
            self._conn.row_factory = sqlite3.Row
        return self._conn

    def backoff(self, attempts):
        d = min(self.base_delay * (2 ** max(attempts - 1, 0)), self.max_delay)
        return d * (1.0 + self.rng.uniform(-self.jitter, self.jitter))

    def _head(self, sub):
        return self.conn.execute(
            "SELECT o.*, e.id AS event_id, e.type, e.occurred_at, e.payload FROM outbox o "
            "JOIN events e ON e.seq = o.event_seq WHERE o.subscriber=? AND o.status='pending' "
            "ORDER BY o.event_seq LIMIT 1", (sub,)).fetchone()

    def _set(self, row_id, **cols):
        sets = ", ".join(f"{k}=?" for k in cols)
        self.conn.execute(f"UPDATE outbox SET {sets} WHERE id=?", (*cols.values(), row_id))

    def _deliver(self, sub, envelope, body, now):
        if sub.kind == "mqtt":
            if not self.mqtt_publish:
                raise DeliveryError("mqtt tasiyici yok", permanent=False)
            return self.mqtt_publish(envelope, body, sub.timeout)
        headers = {"Content-Type": "application/json; charset=utf-8", "User-Agent": USER_AGENT,
                   "X-Yektemak-Event": envelope["type"], "X-Yektemak-Delivery": envelope["id"],
                   "X-Yektemak-Timestamp": str(int(now)),
                   "X-Yektemak-Signature": sign(sub.secret, now, body)}
        return self.transport(sub.url, headers, body, sub.timeout)

    def run_once(self, now=None):
        """Her abone icin sirayla teslim dener. Gonderilen olay sayisini doner."""
        sent = 0
        for sub in self.subs.values():
            for _ in range(self.batch):
                now_t = self.clock() if now is None else now
                row = self._head(sub.name)
                if row is None or row["next_attempt_at"] > now_t:
                    break                       # bos ya da bas olay beklemede: sira korunur
                envelope = build_envelope({"id": row["event_id"], "seq": row["event_seq"],
                                           "type": row["type"], "occurred_at": row["occurred_at"],
                                           "payload": row["payload"]}, self.site, self.erp_of)
                if not sub.wants(envelope["type"]):
                    self._set(row["id"], status="skipped", sent_at=now_t)
                    continue
                body = encode(envelope)
                attempts = row["attempts"] + 1
                error, permanent = None, False
                try:
                    code = self._deliver(sub, envelope, body, now_t)
                    if 200 <= code < 300:
                        self._set(row["id"], status="sent", attempts=attempts, sent_at=now_t,
                                  last_error=None)
                        sent += 1
                        continue
                    error = f"HTTP {code}"
                    permanent = 400 <= code < 500 and code not in (408, 429)
                except DeliveryError as e:
                    error, permanent = str(e), e.permanent
                except Exception as e:   # noqa: BLE001 (tasiyici hatasi kuyrugu durdurmasin)
                    error = f"{type(e).__name__}: {e}"
                if permanent or attempts >= sub.max_attempts:
                    self._set(row["id"], status="dead", attempts=attempts, last_error=error)
                    self.log(f"Webhook {sub.name}: {envelope['type']} #{envelope['seq']} teslim "
                             f"edilemedi ({error}), atlandi", "error")
                    if self.on_dead:
                        try:
                            self.on_dead(sub.name, envelope, error)
                        except Exception as e:   # noqa: BLE001
                            self.log(f"on_dead hatasi: {e}", "error")
                    continue                     # dead kuyrugu bloklamaz
                self._set(row["id"], attempts=attempts, last_error=error,
                          next_attempt_at=now_t + self.backoff(attempts))
                break                            # bas olay beklemede: bu abone icin dur
        return sent

    # ------------------------------------------------------------------ yonetim
    def retry(self, outbox_id):
        cur = self.conn.execute("UPDATE outbox SET status='pending', attempts=0, next_attempt_at=0 "
                                "WHERE id=? AND status IN ('dead','skipped')", (outbox_id,))
        self.wake()
        return cur.rowcount == 1

    def status(self, status=None, limit=100):
        subs = []
        for name in self.subs:
            row = self.conn.execute(
                "SELECT SUM(status='pending') p, SUM(status='dead') d, "
                "MAX(CASE WHEN status='sent' THEN event_seq END) s FROM outbox WHERE subscriber=?",
                (name,)).fetchone()
            err = self.conn.execute("SELECT last_error FROM outbox WHERE subscriber=? AND last_error "
                                    "IS NOT NULL ORDER BY id DESC LIMIT 1", (name,)).fetchone()
            subs.append({"name": name, "pending": row["p"] or 0, "dead": row["d"] or 0,
                         "last_sent_seq": row["s"] or 0, "last_error": err[0] if err else None})
        q, args = ("SELECT o.*, e.type AS event_type FROM outbox o JOIN events e ON e.seq=o.event_seq",
                   [])
        if status:
            q += " WHERE o.status=?"
            args.append(status)
        q += " ORDER BY o.id DESC LIMIT ?"
        args.append(limit)
        items = []
        for r in self.conn.execute(q, args):
            d = dict(r)
            d["next_attempt_at"] = iso(d["next_attempt_at"]) if d["next_attempt_at"] else None
            d["sent_at"] = iso(d["sent_at"])
            items.append(d)
        return {"subscribers": subs, "items": items}

    # ------------------------------------------------------------------ is parcacigi
    def wake(self):
        self._wake.set()

    def start(self, interval=0.5):
        def loop():
            while not self._stop.is_set():
                try:
                    self.run_once()
                except Exception as e:   # noqa: BLE001
                    self.log(f"Webhook gonderici hatasi: {e}", "error")
                self._wake.wait(interval)
                self._wake.clear()
        self._thread = threading.Thread(target=loop, name="webhook-sender", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=5.0)
        if self._conn is not None:
            self._conn.close()
            self._conn = None
