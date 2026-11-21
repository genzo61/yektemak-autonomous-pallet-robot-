"""Olay zarfi, HMAC imza, outbox teslimi: sira, ustel bekleme, dead atlama (Faz 6 adim 4)."""

import json
import os
import random
import sys

import pytest
import yaml

from yektemak_fleet import events as ev
from yektemak_fleet.fleet_core import FleetConfig, FleetCore
from yektemak_fleet.fleet_store import FleetStore

HERE = os.path.dirname(os.path.abspath(__file__))
ST = yaml.safe_load(open(os.path.join(HERE, "..", "config", "stations.yaml")))
SECRET = "test-secret"
ERP = {"IN_1": "WH-IN-01", "ST_3": "WH-ST-03"}


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeHttp:
    """Alici: codes listesinden sirayla durum doner (bitince 200)."""

    def __init__(self, codes=()):
        self.codes = list(codes)
        self.got = []

    def __call__(self, url, headers, body, timeout):
        code = self.codes.pop(0) if self.codes else 200
        if code == "neterr":
            raise ev.DeliveryError("baglanti reddedildi")
        if 200 <= code < 300:
            self.got.append((headers, json.loads(body), body))
        return code

    @property
    def seqs(self):
        return [b["seq"] for _, b, _ in self.got]


def make_env(tmp_path, codes=(), max_attempts=20, events=("*",)):
    clock = Clock()
    db = str(tmp_path / "fleet.db")
    store = FleetStore(db, subscribers=["erp"])
    core = FleetCore(ST["stations"], {"robot1": "CH_1"}, ST["initial_pallets"], {}, FleetConfig(),
                     clock, wall_clock=clock, store=store)
    http = FakeHttp(codes)
    sub = ev.Subscriber("erp", "http://erp/hook", SECRET, events=list(events), max_attempts=max_attempts)
    dead = []
    sender = ev.WebhookSender(db, [sub], site="PLANT01", erp_of=ERP.get, clock=clock, transport=http,
                              jitter=0.0, on_dead=lambda s, e, err: dead.append((s, e["seq"], err)))
    return core, sender, http, clock, dead


def orders(core, n):
    pairs = [("IN_1", "ST_3"), ("IN_2", "ST_4"), ("IN_3", "PL_1")]
    for i in range(n):
        assert core.create_order(*pairs[i], external_ref=f"SO-{i}")[1] is None


# ---------------------------------------------------------------------- zarf / imza
def test_envelope_schema_and_location_enrichment():
    row = {"id": "evt_1", "seq": 7, "type": "pallet.moved", "occurred_at": 1_800_000_000.5,
           "payload": json.dumps({"type": "pallet.moved", "sim_t": 12.5, "data": {
               "pallet": {"id": "p1"}, "from": "station:IN_1", "to": "robot:robot2", "reason": "order"}})}
    e = ev.build_envelope(row, "PLANT01", ERP.get)
    assert set(e) == {"id", "seq", "type", "spec", "occurred_at", "sim_t", "site", "source", "data"}
    assert e["occurred_at"] == "2027-01-15T08:00:00.500Z" and e["spec"] == "1.0"
    assert e["data"]["from"] == {"kind": "station", "station": "IN_1", "robot": None,
                                 "erp_location": "WH-IN-01"}
    assert e["data"]["to"] == {"kind": "robot", "station": None, "robot": "robot2", "erp_location": None}
    assert ev.location_ref("unknown")["kind"] == "unknown"
    assert ev.parse_iso(e["occurred_at"]) == pytest.approx(1_800_000_000.5)
    assert ev.parse_iso("2027-01-15T11:00:00+03:00") == pytest.approx(1_800_000_000.0)


def test_signature_roundtrip_tamper_and_stale():
    body = b'{"a":1}'
    sig = ev.sign(SECRET, 1000, body)
    assert sig.startswith("sha256=") and len(sig) == 7 + 64
    assert ev.verify(SECRET, "1000", sig, body, now=1100)
    assert not ev.verify(SECRET, "1000", sig, b'{"a":2}', now=1100)       # govde degisti
    assert not ev.verify("baska", "1000", sig, body, now=1100)            # yanlis anahtar
    assert not ev.verify(SECRET, "1000", sig, body, now=1000 + 301)       # eski zaman damgasi
    assert not ev.verify(SECRET, "abc", sig, body, now=1000)


def test_backoff_is_exponential_and_capped():
    s = ev.WebhookSender(":memory:", [], jitter=0.0)
    assert [s.backoff(n) for n in range(1, 11)] == [2, 4, 8, 16, 32, 64, 128, 256, 300, 300]
    j = ev.WebhookSender(":memory:", [], jitter=0.2, rng=random.Random(1))
    assert all(0.8 * 8 <= j.backoff(3) <= 1.2 * 8 for _ in range(50))


# ---------------------------------------------------------------------- teslim
def test_outbox_rows_written_with_events_and_delivered_signed(tmp_path):
    core, sender, http, clock, _ = make_env(tmp_path)
    orders(core, 1)
    n = core.store.conn.execute("SELECT COUNT(*) FROM outbox WHERE subscriber='erp'").fetchone()[0]
    assert n == 1                                            # olayla ayni transaction'da
    assert sender.run_once() == 1
    headers, body, raw = http.got[0]
    assert headers["X-Yektemak-Event"] == "order.accepted"
    assert headers["X-Yektemak-Delivery"] == body["id"]
    assert ev.verify(SECRET, headers["X-Yektemak-Timestamp"], headers["X-Yektemak-Signature"], raw,
                     now=clock.t)
    assert body["data"]["external_ref"] == "SO-0" and body["data"]["from"]["erp_location"] == "WH-IN-01"
    assert body["site"] == "PLANT01"
    assert sender.run_once() == 0                            # tekrar gonderilmez


def test_failure_blocks_order_until_success(tmp_path):
    core, sender, http, clock, _ = make_env(tmp_path, codes=[503, "neterr"])
    orders(core, 3)
    assert sender.run_once() == 0                            # 1. olay 503 -> 2 s bekle
    clock.t += 1
    assert sender.run_once() == 0 and http.got == []         # sonrakiler de bekler (sira)
    clock.t += 1
    assert sender.run_once() == 0                            # ag hatasi -> 4 s
    row = core.store.conn.execute("SELECT attempts, last_error FROM outbox ORDER BY id LIMIT 1").fetchone()
    assert row[0] == 2 and "baglanti" in row[1]
    clock.t += 4
    assert sender.run_once() == 3 and http.seqs == [1, 2, 3]


def test_dead_event_is_skipped_and_alarmed(tmp_path):
    core, sender, http, clock, dead = make_env(tmp_path, codes=[500, 500, 500], max_attempts=3)
    orders(core, 2)
    for _ in range(3):
        sender.run_once()
        clock.t += 400
    assert dead == [("erp", 1, "HTTP 500")]
    assert http.seqs == [2]                                  # dead sonraki olayi bloklamadi
    st = sender.status()
    assert st["subscribers"][0]["dead"] == 1 and st["subscribers"][0]["last_sent_seq"] == 2
    # admin yeniden kuyruga alir
    dead_id = st["items"][-1]["id"]
    assert sender.retry(dead_id) and sender.run_once() == 1 and http.seqs == [2, 1]
    assert not sender.retry(dead_id)                         # artik dead degil


def test_permanent_4xx_goes_dead_immediately(tmp_path):
    core, sender, http, clock, dead = make_env(tmp_path, codes=[400, 429])
    orders(core, 2)
    sender.run_once()
    assert [d[1] for d in dead] == [1]                       # 400 kalici
    assert http.seqs == []                                   # 429 tekrar denenecek
    clock.t += 2
    sender.run_once()
    assert http.seqs == [2]


def test_event_filter_skips(tmp_path):
    core, sender, http, clock, _ = make_env(tmp_path, events=("pallet.*",))
    core.on_robot_status({"robot": "robot1", "state": "idle", "x": 0.5, "y": 1.5, "battery": 100})
    orders(core, 1)
    core.dispatch()
    core.on_task_result({"id": "T1", "ok": True, "pallet": "pallet_1"})
    sender.run_once()
    assert {b["type"] for _, b, _ in http.got} == {"pallet.moved"} and len(http.got) == 2


def test_webhook_dead_alarm_once_no_loop(tmp_path):
    """Webhook kesikken her dead olay icin alarm acilsa alarm olayi da dead olur -> dongu."""
    core, sender, http, clock, _ = make_env(tmp_path, codes=[500] * 50, max_attempts=1)
    sender.on_dead = lambda s, e, err: core.raise_alarm_once(
        "webhook_dead", s, f"webhook {s}: olay teslim edilemedi ({err})")
    orders(core, 3)
    for _ in range(5):
        sender.run_once()
        clock.t += 1
    assert [a.kind for a in core.open_alarms()] == ["webhook_dead"]


def test_load_events_config(tmp_path, monkeypatch):
    p = tmp_path / "webhooks.yaml"
    p.write_text("webhooks:\n  - name: erp\n    url: http://x/h\n    secret_env: WH_SECRET\n"
                 "    events: ['order.*']\nmqtt: {enabled: true, host: localhost}\n")
    monkeypatch.setenv("WH_SECRET", "s3")
    cfg = ev.load_events_config(str(p))
    assert [(s.name, s.kind, s.secret) for s in cfg.subscribers] == [("erp", "webhook", "s3"),
                                                                     ("mqtt", "mqtt", "")]
    assert cfg.subscribers[0].wants("order.failed") and not cfg.subscribers[0].wants("pallet.moved")
    monkeypatch.delenv("WH_SECRET")
    with pytest.raises(ValueError):
        ev.load_events_config(str(p))                        # gizli anahtarsiz webhook yok
    assert ev.load_events_config(str(tmp_path / "yok.yaml")).subscribers == []


def test_mqtt_without_paho_gives_clear_error(monkeypatch):
    monkeypatch.setitem(sys.modules, "paho", None)
    monkeypatch.setitem(sys.modules, "paho.mqtt", None)
    monkeypatch.setitem(sys.modules, "paho.mqtt.client", None)
    with pytest.raises(RuntimeError, match="paho-mqtt"):
        ev.make_mqtt_transport({"host": "localhost"})


def test_mqtt_subscriber_uses_publish_callable(tmp_path):
    core, sender, http, clock, _ = make_env(tmp_path)
    got = []
    sender.subs = {"mqtt": ev.Subscriber("mqtt", kind="mqtt")}
    sender.mqtt_publish = lambda env, body, timeout: got.append(env["type"]) or 200
    core.store.subscribers = ["mqtt"]
    orders(core, 1)
    sender.run_once()
    assert got == ["order.accepted"]


def test_sender_thread_start_stop(tmp_path):
    core, sender, http, clock, _ = make_env(tmp_path)
    orders(core, 1)
    sender.start(interval=0.01)
    for _ in range(200):
        if http.got:
            break
        import time
        time.sleep(0.01)
    sender.stop()
    assert http.seqs == [1]
