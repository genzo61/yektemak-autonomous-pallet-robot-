"""dashboard_server: statik panel + guvenlik basliklari + /api/ vekili (dashboard-v2 adim 3)."""

import http.client
import json
import threading

import pytest

from test_panel_auth import PW, XRW, Panel
from yektemak_fleet.dashboard_server import make_server


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "web"
    root.mkdir()
    (root / "index.html").write_text("<!doctype html><title>panel</title>")
    api = Panel(tmp_path / "fleet.db")
    srv = make_server(str(root), "127.0.0.1", 0, f"http://127.0.0.1:{api.server.server_address[1]}")
    threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
    yield srv, api
    srv.shutdown()
    srv.server_close()
    api.stop()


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


def test_static_with_security_headers(env):
    srv, _ = env
    s, text, r = call(srv, "GET", "/")
    assert s == 200 and b"panel" in text
    assert "frame-ancestors 'none'" in r.getheader("Content-Security-Policy")
    assert r.getheader("X-Frame-Options") == "DENY" and r.getheader("X-Content-Type-Options") == "nosniff"
    assert call(srv, "POST", "/index.html")[0] == 405
    assert call(srv, "GET", "/../../etc/passwd")[0] == 404


def test_login_and_api_through_proxy(env):
    srv, _ = env
    s, text, r = call(srv, "POST", "/api/v2/auth/login", {"username": "ops", "password": PW["ops"]}, XRW)
    assert s == 200
    cookie = r.getheader("Set-Cookie")
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
    tok = cookie.split(";")[0]
    s, text, _ = call(srv, "GET", "/api/v2/auth/me", headers={"Cookie": tok})
    assert s == 200 and json.loads(text)["user"] == "ops"
    s, text, r = call(srv, "POST", "/api/v2/estop", {"robot": "robot1", "on": True}, {"Cookie": tok})
    assert s == 403 and json.loads(text)["error"]["code"] == "CSRF"      # baslik vekilden gecmeli
    s, _, _ = call(srv, "POST", "/api/v2/estop", {"robot": "robot1", "on": True}, dict(XRW, Cookie=tok))
    assert s == 200
    s, _, r = call(srv, "GET", "/api/v2/robots")
    assert s == 401 and r.getheader("WWW-Authenticate")
    assert call(srv, "GET", "/healthz")[0] == 200


def test_api_down_gives_502(tmp_path):
    root = tmp_path / "web"
    root.mkdir()
    srv = make_server(str(root), "127.0.0.1", 0, "http://127.0.0.1:9")    # kimse dinlemiyor
    threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
    try:
        s, text, _ = call(srv, "GET", "/api/v2/robots")
        assert s == 502 and json.loads(text)["error"]["code"] == "API_UNAVAILABLE"
    finally:
        srv.shutdown()
        srv.server_close()
