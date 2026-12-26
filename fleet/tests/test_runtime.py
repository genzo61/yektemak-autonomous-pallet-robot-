"""FleetRuntime + ROS koprusu protokolu + canli WebSocket (ROS'suz, gercek uvicorn sunucusu)."""

import json
import os
import time

import httpx
import pytest
import yaml
from websockets.sync.client import connect

from movera_fleet.api.app import ApiContext, create_app
from movera_fleet.api.server import ThreadedServer
from movera_fleet.auth import hash_key
from movera_fleet.runtime import BridgeClock, FleetRuntime
from movera_fleet.settings import FleetSettings

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")
KEY = "test-operator-key-123456"
TOKEN = "bridge-secret"


def recv_until(ws, pred, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            msg = json.loads(ws.recv(timeout=max(0.05, deadline - time.time())))
        except TimeoutError:
            break
        if pred(msg):
            return msg
    raise AssertionError("beklenen mesaj gelmedi")


@pytest.fixture
def fleet(tmp_path):
    keys = tmp_path / "keys.yaml"
    keys.write_text(yaml.safe_dump({"keys": [{"name": "ops", "role": "operator", "sha256": hash_key(KEY)}]}))
    settings = FleetSettings.load(
        None,
        stations_file=os.path.join(DATA, "stations.yaml"),
        erp_locations_file=os.path.join(DATA, "erp_locations.yaml"),
        db_path=str(tmp_path / "fleet.db"),
        robots=["robot1"],
        homes=["CH_1"],
        clock="bridge",
        bridge_token=TOKEN,
        tick_period=0.1,
        api_keys_file=str(keys),
        users_file=str(tmp_path / "yok.yaml"),
        events_file=str(tmp_path / "yok.yaml"),
        resume_dispatch_on_restore=True,
    )
    rt = FleetRuntime(settings)
    ctx = ApiContext(service=rt.svc, keys=rt.keys, users=rt.users, sessions=rt.sessions, runtime=rt, bridge_token=TOKEN)
    srv = ThreadedServer(create_app(ctx), "127.0.0.1", 0)
    srv.start()
    rt.start()
    base = f"127.0.0.1:{srv.server_address[1]}"
    yield rt, base
    rt.stop()
    srv.stop()


def test_bridge_clock_is_monotonic():
    c = BridgeClock()
    c.update(100.0)
    c.update(105.0)
    assert c() == 105.0
    c.update(2.0)  # simulasyon yeniden basladi
    assert c() == 105.0
    c.update(3.5)
    assert c() == 106.5


def test_bridge_rejects_bad_token(fleet):
    _, base = fleet
    with pytest.raises(Exception), connect(f"ws://{base}/api/v2/bridge?token=yanlis") as ws:
        ws.recv(timeout=2)


def test_live_ws_requires_auth(fleet):
    _, base = fleet
    with pytest.raises(Exception), connect(f"ws://{base}/api/v2/ws") as ws:
        ws.recv(timeout=2)


def test_bridge_roundtrip_order_to_agent(fleet):
    rt, base = fleet
    with connect(f"ws://{base}/api/v2/bridge?token={TOKEN}") as br:
        # baglanti: latched durum (estop/hold/locks)
        recv_until(br, lambda m: m["type"] == "estop" and m["robot"] == "robot1" and m["on"] is False)
        br.send(json.dumps({"type": "clock", "t": 10.0, "gz_ready": False}))
        br.send(
            json.dumps(
                {
                    "type": "robot_status",
                    "t": 10.1,
                    "data": {"robot": "robot1", "state": "idle", "x": 0.5, "y": 1.5, "battery": 100.0},
                }
            )
        )
        state = recv_until(br, lambda m: m["type"] == "state" and m["data"]["robots"][0]["state"] == "idle")
        assert state["data"]["scenario"] and "control" in state["data"]

        with connect(f"ws://{base}/api/v2/ws?access_token={KEY}") as live:
            assert json.loads(live.recv(timeout=2))["type"] in ("hello", "fleet.state")
            r = httpx.post(
                f"http://{base}/api/v2/operator/orders",
                headers={"Authorization": f"Bearer {KEY}"},
                json={"pick": "IN_1", "drop": "ST_3"},
            )
            assert r.status_code == 201, r.text
            t = 10.2
            for _ in range(30):  # saat ilerlemezse tick olmaz
                t += 0.2
                br.send(json.dumps({"type": "clock", "t": t}))
                time.sleep(0.03)
            task = recv_until(br, lambda m: m["type"] == "agent_task")
            assert task["robot"] == "robot1" and task["data"]["kind"] == "transport"
            ev = recv_until(live, lambda m: m["type"] == "fleet.event")
            assert ev["data"]["type"].startswith("order.")
            # canli kanal aktarimi (plan)
            br.send(json.dumps({"type": "robot.plan", "robot": "robot1", "data": {"pts": [[0, 0], [1, 1]]}}))
            plan = recv_until(live, lambda m: m["type"] == "robot.plan")
            assert plan["robot"] == "robot1" and plan["data"]["pts"][1] == [1, 1]

        # bolge kilidi: aninda locks cevabi
        br.send(json.dumps({"type": "zone_request", "data": {"robot": "robot1", "zone": "inbound", "op": "acquire"}}))
        locks = recv_until(br, lambda m: m["type"] == "locks" and m["data"].get("inbound") == "robot1")
        assert locks

        # e-stop API'den hemen kopruye
        r = httpx.post(
            f"http://{base}/api/v2/estop",
            headers={"Authorization": f"Bearer {KEY}"},
            json={"robot": "robot1", "on": True},
        )
        assert r.status_code == 200
        recv_until(br, lambda m: m["type"] == "estop" and m["on"] is True)

        # kaldirma tek basina 'restart' gondermez; izin ayri istekle kopruye gider
        def post(path, body):
            return httpx.post(f"http://{base}/api/v2/{path}", headers={"Authorization": f"Bearer {KEY}"}, json=body)

        assert post("restart", {"robot": "robot1"}).status_code == 409
        assert post("estop", {"robot": "robot1", "on": False}).status_code == 200
        # filo saati ilerlesin, robot bagli gorunsun
        status = {"robot": "robot1", "state": "idle", "x": 0.5, "y": 1.5, "battery": 100.0}

        def beat(k):
            for n in range(5):
                now = t + k + 0.2 * n
                br.send(json.dumps({"type": "clock", "t": now}))
                br.send(json.dumps({"type": "robot_status", "t": now, "data": status}))
                time.sleep(0.12)

        beat(1.0)
        after = []
        recv_until(
            br, lambda m: after.append(m["type"]) or (m["type"] == "state" and m["data"]["restart_required"]["robot1"])
        )
        assert "restart" not in after
        assert post("restart", {"robot": "robot1"}).status_code == 200
        assert recv_until(br, lambda m: m["type"] == "restart")["robot"] == "robot1"
        beat(3.0)
        state = recv_until(br, lambda m: m["type"] == "state" and not m["data"]["restart_required"]["robot1"])
        # REST ve canli kanal ayni robot olculerini verir
        rest = httpx.get(f"http://{base}/api/v2/robots", headers={"Authorization": f"Bearer {KEY}"}).json()["items"][0]
        live_robot = state["data"]["robots"][0]
        assert rest["dims"] == live_robot["dims"] == state["data"]["profiles"][rest["profile"]]

        # simulasyon komutu kopruye gider
        r = httpx.post(
            f"http://{base}/api/v2/sim/base_station", headers={"Authorization": f"Bearer {KEY}"}, json={"down": True}
        )
        assert r.status_code == 200
        recv_until(br, lambda m: m["type"] == "sim" and m["cmd"] == {"cmd": "base_station", "down": True})
        assert rt.meta["base_down"] is True

        # /fleet/command ROS'tan
        br.send(json.dumps({"type": "command", "data": {"cmd": "dispatch", "on": False}}))
        deadline = time.time() + 3
        while rt.core.dispatch_enabled and time.time() < deadline:
            time.sleep(0.02)
        assert rt.core.dispatch_enabled is False
    deadline = time.time() + 3
    while rt.bridge_connected and time.time() < deadline:
        time.sleep(0.02)
    assert not rt.bridge_connected


def test_wall_clock_ticks_without_bridge(tmp_path):
    settings = FleetSettings(
        stations_file=os.path.join(DATA, "stations.yaml"),
        db_path="",
        robots=["robot1"],
        homes=["CH_1"],
        clock="wall",
        tick_period=0.05,
        users_file=str(tmp_path / "u"),
        api_keys_file=str(tmp_path / "k"),
        events_file=str(tmp_path / "e"),
    )
    rt = FleetRuntime(settings)
    rt.start()
    try:
        deadline = time.time() + 3
        while "fleet.state" not in rt.live.retained and time.time() < deadline:
            time.sleep(0.02)
        assert rt.live.retained["fleet.state"]["data"]["robots"][0]["name"] == "robot1"
    finally:
        rt.stop()


def test_settings_accept_ros_yaml(tmp_path):
    p = tmp_path / "fleet.yaml"
    p.write_text(
        yaml.safe_dump(
            {
                "fleet_manager": {
                    "ros__parameters": {
                        "use_sim_time": True,
                        "robots": ["a", "b"],
                        "homes": ["CH_1", "CH_2"],
                        "battery_low": 25.0,
                    }
                }
            }
        )
    )
    s = FleetSettings.load(str(p), stations_file="x.yaml", api_port=9000)
    assert s.robots == ["a", "b"] and s.battery_low == 25.0 and s.api_port == 9000
