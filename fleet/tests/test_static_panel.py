"""Panel ayni kokenden sunulur: statik dosyalar + guvenlik basliklari + /api/v2 (eski dashboard_server yerine)."""

import http.client
import json

import pytest

from movera_fleet.api.server import make_server
from movera_fleet.auth import ApiKeys, Sessions
from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_service import FleetService
from movera_fleet.fleet_store import FleetStore
from test_panel_auth import PW, ST, XRW, Clock, users


@pytest.fixture
def srv(tmp_path):
    root = tmp_path / "web"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><title>panel</title>")
    (root / "assets" / "app.js").write_text("console.log(1)")
    store = FleetStore(str(tmp_path / "fleet.db"))
    clock = Clock()
    core = FleetCore(
        ST["stations"],
        {"robot1": "CH_1"},
        ST["initial_pallets"],
        {},
        FleetConfig(),
        clock,
        wall_clock=clock,
        store=store,
        resume_dispatch_on_restore=True,
    )
    s = make_server(
        FleetService(core),
        ApiKeys(),
        "127.0.0.1",
        0,
        users=users(),
        sessions=Sessions(store, clock=clock),
        panel_dir=str(root),
    )
    s.start()
    yield s
    s.stop()
    store.close()


def call(srv, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=5)
    data = json.dumps(body).encode() if body is not None else None
    h = dict(headers or {})
    if data:
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    text = r.read()
    c.close()
    return r.status, text, r


def test_static_with_security_headers(srv):
    s, text, r = call(srv, "GET", "/")
    assert s == 200 and b"panel" in text
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    assert r.getheader("X-Frame-Options") == "DENY" and r.getheader("X-Content-Type-Options") == "nosniff"
    assert r.getheader("Cache-Control") is None  # statik dosya API degil
    s, text, _ = call(srv, "GET", "/assets/app.js")
    assert s == 200 and b"console" in text
    assert call(srv, "POST", "/index.html")[0] == 405
    assert call(srv, "GET", "/../../etc/passwd")[0] == 404
    assert call(srv, "GET", "/assets/yok.js")[0] == 404


def test_spa_fallback_but_not_for_api(srv):
    s, text, _ = call(srv, "GET", "/orders/T1")  # istemci yonlendirmesi
    assert s == 200 and b"panel" in text
    s, text, r = call(srv, "GET", "/api/v2/yok")
    assert s == 404 and json.loads(text)["error"]["code"] == "NOT_FOUND"
    assert r.getheader("Cache-Control") == "no-store"
    s, text, r = call(srv, "PUT", "/api/v2/orders")
    assert s == 405 and r.getheader("Allow") == "GET, POST"


def test_login_and_api_same_origin(srv):
    s, text, r = call(srv, "POST", "/api/v2/auth/login", {"username": "ops", "password": PW["ops"]}, XRW)
    assert s == 200
    cookie = r.getheader("Set-Cookie")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    tok = cookie.split(";")[0]
    s, text, _ = call(srv, "GET", "/api/v2/auth/me", headers={"Cookie": tok})
    assert s == 200 and json.loads(text)["user"] == "ops"
    s, text, r = call(srv, "POST", "/api/v2/estop", {"robot": "robot1", "on": True}, {"Cookie": tok})
    assert s == 403 and json.loads(text)["error"]["code"] == "CSRF"
    s, _, _ = call(srv, "POST", "/api/v2/estop", {"robot": "robot1", "on": True}, dict(XRW, Cookie=tok))
    assert s == 200
    s, _, r = call(srv, "GET", "/api/v2/robots")
    assert s == 401 and r.getheader("WWW-Authenticate")
    assert call(srv, "GET", "/healthz")[0] == 200


def test_missing_panel_dir_fails_fast(tmp_path):
    store = FleetStore(str(tmp_path / "x.db"))
    core = FleetCore(ST["stations"], {"robot1": "CH_1"}, {}, {}, FleetConfig(), store=store)
    with pytest.raises(RuntimeError):
        make_server(
            FleetService(core),
            ApiKeys(),
            "127.0.0.1",
            0,
            users=users(),
            sessions=Sessions(),
            panel_dir=str(tmp_path / "yok"),
        )
    store.close()
