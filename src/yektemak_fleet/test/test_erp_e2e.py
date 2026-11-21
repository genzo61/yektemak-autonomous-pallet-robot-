"""Faz 6 kabul testi: Mock ERP <-> filo, Gazebo'suz uctan uca.

FleetCore + sqlite + gercek HTTP API v2 + webhook gonderici + sahte saat + sahte ajanlar.
Senaryo: >= 20 siparis, 1 basarisiz birakma (kurtarma), 1 calisan siparis iptali,
1 webhook kesintisi (dead olaylar + bosluk doldurma), 1 filo yeniden baslatmasi.
Sonunda ERP stok defteri == filo palet konumlari.
"""

import os
import random
import sys

from fakes import Clock, FakeAgent, Harness

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.normpath(os.path.join(HERE, "..", "..", "..", "tools")))
from mock_erp import MockErp  # noqa: E402

KEYS = {"sap": ("k-erp-0123456789", "erp"), "ops": ("k-op-0123456789", "operator")}
TARGET = 24


def free_station(op):
    for s in op.get("/stations")["items"]:
        if s["type"] != "charge" and not s["pallet"] and not s["reserved_by"]:
            return s["name"]
    return None


def recover(op, agents):
    """Operator: kurtarma alarmi olan robottan paleti forkliftle indirir; (alarm, hedef
    istasyon, robotun yeni durumu) listesi doner."""
    out = []
    for a in op.get("/alarms")["items"]:
        st = free_station(op) if a["kind"] == "pallet_recovery" else None
        if st is None:
            continue
        agent = agents[a["robot"]]
        agent.loaded, agent.pallet = False, None
        out.append((a, st, agent.status()))
    return out


def test_mock_erp_end_to_end(tmp_path):
    clock = Clock()
    box = {}
    agents = {"robot1": FakeAgent("robot1", 0.5, 1.5), "robot2": FakeAgent("robot2", 0.5, -1.5),
              "robot3": FakeAgent("robot3", 2.0, 0.0)}

    def webhook(url, headers, body, timeout):           # filo -> ERP (surec ici, imzali)
        return box["erp"].receive_webhook(headers, body)

    h = Harness(tmp_path / "fleet.db", KEYS, clock, agents, webhook,
                robots={"robot1": "CH_1", "robot2": "CH_2", "robot3": "CH_1"}, max_attempts=6)
    erp = MockErp(h.api, KEYS["sap"][0], "wh-secret", clock=clock)
    op = MockErp(h.api, KEYS["ops"][0], "", clock=clock)   # operator istemcisi
    box["erp"] = erp
    erp.sync_initial()
    initial = dict(erp.stock)
    codes = [s["erp_location"] for s in erp.get("/stations")["items"] if s["erp_location"]]
    rng = random.Random(7)
    created = []                                         # (ref, id, key, move, priority)
    f = {"failed": None, "cancelled": None, "outage": None, "restarted": False, "replay": None,
         "recoveries": 0}

    for step in range(6000):
        n = len(created)
        # --- ERP siparis verir (kendi defterine gore)
        if n < TARGET and len(erp.open_orders()) < 3 and step % 3 == 0:
            mv = erp.plan(rng, codes)
            if mv:
                ref, pr = f"SO-{n + 1:04d}", rng.randint(3, 8)
                s, b, _ = erp.create_order(*mv, ref, idem_key=f"idem-{ref}", priority=pr)
                if s == 201:
                    created.append((ref, b["id"], f"idem-{ref}", mv, pr))
                    erp.orders[ref]["busy"] = mv
                else:
                    assert s == 409, b                  # bayat defter: kodlu red, gorev yok
        # --- 1 basarisiz birakma (6. siparis)
        if n >= 6 and f["failed"] is None:
            f["failed"] = created[5][1]
            for a in agents.values():
                a.fail_drop.add(f["failed"])
        # --- 1 calisan siparis iptali (10. siparis)
        if n >= 10 and f["cancelled"] is None:
            oid = created[9][1]
            if erp.get(f"/orders/{oid}")["state"] == "running":
                s, b = erp.cancel(oid)
                assert s == 202 and b["state"] == "cancelling"
                f["cancelled"] = oid
        # --- 1 webhook kesintisi (12. siparisten sonra 150 s): dead olaylar olusur
        if n >= 12 and f["outage"] is None:
            erp.down, f["outage"] = True, clock.t
        if erp.down and clock.t - f["outage"] > 150:
            erp.down = False
        # --- 1 yeniden baslatma (16. siparisten sonra, robot gorevdeyken)
        if n >= 16 and not f["restarted"] and any(a.task for a in agents.values()):
            h.restart()
            erp.api = op.api = h.api
            f["restarted"] = True
            ref, oid, key, mv, pr = created[-1]
            s, b, hd = erp.create_order(*mv, ref, idem_key=key, priority=pr)   # ayni istek tekrar
            f["replay"] = (s, b["id"] == oid, hd.get("Idempotent-Replayed"))
            assert op.call("POST", "/admin/dispatch", {"on": True})[0] == 200
        # --- kurtarma: palet robotta kaldiysa operator indirir + kaydeder
        if step % 10 == 0:
            for a, st, status in recover(op, agents):
                with h.svc.lock:
                    h.core.on_robot_status(status)
                s, b, _ = op.call("POST", f"/pallets/{a['pallet_id']}/relocate", {"station": st})
                assert s == 200, b
                f["recoveries"] += 1
        h.tick()
        if (len(created) >= TARGET and not erp.open_orders() and f["restarted"] and not erp.down
                and f["recoveries"] >= 1 and h.sender.status()["subscribers"][0]["pending"] == 0):
            break
    else:
        raise AssertionError(f"senaryo bitmedi: {f}, acik: {erp.open_orders()}")

    erp.catch_up()

    # ---------------------------------------------------------------- kabul
    assert len(created) >= 20
    assert erp.reconcile() == [], "ERP stok defteri ile filo palet konumlari farkli"
    assert set(erp.stock) == set(initial)                       # palet kaybolmadi/cogalmadi
    fleet = {o["external_ref"]: o for o in erp.get("/orders?limit=500")["items"]}
    for ref, oid, *_ in created:
        assert fleet[ref]["id"] == oid
        assert erp.orders[ref]["state"] == fleet[ref]["state"], ref    # ERP siparis durumu dogru
    failed = erp.get(f"/orders/{f['failed']}")
    assert failed["state"] == "failed" and failed["failure_code"] == "DROP_FAILED"
    cancelled = erp.get(f"/orders/{f['cancelled']}")
    assert cancelled["state"] == "cancelled" and cancelled["failure_code"] == "CANCELLED_BY_ERP"
    assert sum(o["state"] == "done" for o in fleet.values()) >= 18
    # Yeniden baslatma: ayni Idempotency-Key tek gorev, ID sayaci surekli
    assert f["replay"] == (201, True, "true")
    ids = [int(oid[1:]) for _, oid, *_ in created]
    assert ids == sorted(ids) and len(set(ids)) == len(ids)
    rows = h.core.store.conn.execute(
        "SELECT external_ref, COUNT(*) FROM tasks WHERE external_ref IS NOT NULL "
        "GROUP BY external_ref HAVING COUNT(*) > 1").fetchall()
    assert rows == []
    # Webhook kesintisi: 503'ler, dead olaylar, alarm ve bosluk doldurma
    outbox = h.sender.status()["subscribers"][0]
    assert erp.stats["refused_503"] > 0 and outbox["dead"] >= 1
    assert erp.stats["gap_fills"] >= 1 and erp.stats["rejected_sig"] == 0
    kinds = {a["kind"] for a in op.get("/alarms?state=all")["items"]}
    assert {"webhook_dead", "pallet_recovery"} <= kinds
    assert f["recoveries"] >= 1
    states = {}
    for o in fleet.values():
        states[o["state"]] = states.get(o["state"], 0) + 1
    print(f"\nE2E: {len(created)} siparis {states}, adim {step}, sim {clock.t - 1_800_000_000:.0f} s, "
          f"boot {h.boots}, kurtarma {f['recoveries']}, outbox {outbox}, erp {erp.stats}")
    h.stop()
