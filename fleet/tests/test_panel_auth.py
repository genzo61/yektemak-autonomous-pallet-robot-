"""Operator paneli girisi: kullanici/parola, HttpOnly oturum cerezi, CSRF, sure, kaba kuvvet
(dashboard-v2 adim 1)."""

import http.client
import json
import os
import sqlite3
import subprocess
import sys

import pytest
import yaml

from movera_fleet.api.server import make_server
from movera_fleet.auth import ApiKeys, Sessions, Users, hash_key, hash_password, load_users, verify_password
from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_service import FleetService
from movera_fleet.fleet_store import SCHEMA_VERSION, FleetStore

HERE = os.path.dirname(os.path.abspath(__file__))
ST = yaml.safe_load(open(os.path.join(HERE, "data", "stations.yaml")))
TOOLS = os.path.normpath(os.path.join(HERE, "..", "scripts"))
PW = {"ops": "op-parola-123", "boss": "admin-parola-123", "sap": "erp-parola-123"}
XRW = {"X-Requested-With": "movera"}


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


def users():
    u = Users()
    for name, role in (("ops", "operator"), ("boss", "admin"), ("sap", "erp")):
        u.add(name, role, hash_password(PW[name], iterations=1000))
    return u


class Panel:
    def __init__(self, db, clock=None, keys=None):
        self.clock = clock or Clock()
        self.store = FleetStore(str(db))
        self.core = FleetCore(ST["stations"], {"robot1": "CH_1"}, ST["initial_pallets"], {}, FleetConfig(),
                              self.clock, wall_clock=self.clock, store=self.store,
                              resume_dispatch_on_restore=True)
        self.sessions = Sessions(self.store, clock=self.clock)
        self.server = make_server(FleetService(self.core), keys or ApiKeys(), "127.0.0.1", 0,
                                  users=users(), sessions=self.sessions)
        self.server.start()

    def req(self, method, path, body=None, headers=None, cookie=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        h = dict(headers or {})
        if cookie:
            h["Cookie"] = f"movera_session={cookie}"
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(method, path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, (json.loads(text) if text else None), r

    def login(self, user, pw=None, headers=XRW):
        s, b, r = self.req("POST", "/api/v2/auth/login", {"username": user, "password": pw or PW[user]},
                           headers=headers)
        cookie = r.getheader("Set-Cookie")
        token = cookie.split(";")[0].split("=", 1)[1] if cookie else None
        return s, b, cookie, token

    def stop(self):
        self.server.stop()
        self.store.close()


@pytest.fixture
def panel(tmp_path):
    p = Panel(tmp_path / "fleet.db")
    yield p
    p.stop()


def test_password_hashing():
    enc = hash_password("gizli-parola-1", iterations=1000)
    assert enc.startswith("pbkdf2_sha256$1000$") and "gizli" not in enc
    assert verify_password("gizli-parola-1", enc) and not verify_password("yanlis", enc)
    assert not verify_password("x", "md5$abc") and not verify_password("x", "bozuk")
    assert hash_password("a", iterations=1000) != hash_password("a", iterations=1000)   # salt


def test_login_sets_httponly_cookie_and_stores_only_hash(panel):
    s, b, cookie, token = panel.login("ops")
    assert s == 200 and b["user"] == "ops" and b["role"] == "operator"
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Path=/" in cookie
    assert "token" not in b                                   # token govdede yok, sadece cerezde
    rows = [tuple(r) for r in panel.store.conn.execute("SELECT token_hash, user FROM sessions")]
    assert rows == [(hash_key(token), "ops")]
    s, me, _ = panel.req("GET", "/api/v2/auth/me", cookie=token)
    assert s == 200 and me["user"] == "ops" and me["role"] == "operator" and me["via"] == "session"
    assert "fleet.control" in me["permissions"] and "users.manage" not in me["permissions"]
    assert b["permissions"] == me["permissions"]


def test_wrong_credentials_and_csrf_on_login(panel):
    assert panel.login("ops", "yanlis-parola")[0] == 401
    assert panel.login("kimse", "bir-sey-123")[0] == 401
    assert panel.login("ops", headers={})[0] == 403            # X-Requested-With yok
    assert panel.req("GET", "/api/v2/auth/me")[0] == 401
    assert panel.req("GET", "/api/v2/auth/login")[0] == 405


def test_cookie_requests_role_and_csrf(panel):
    _, _, _, op = panel.login("ops")
    _, _, _, erp = panel.login("sap")
    assert panel.req("GET", "/api/v2/robots", cookie=op)[0] == 200
    body = {"robot": "robot1", "on": True}
    s, b, _ = panel.req("POST", "/api/v2/estop", body, cookie=op)
    assert s == 403 and b["error"]["code"] == "CSRF"           # cerez + basliksiz degistirici istek
    assert panel.req("POST", "/api/v2/estop", body, headers=XRW, cookie=op)[0] == 200
    assert panel.req("POST", "/api/v2/estop", body, headers=XRW, cookie=erp)[0] == 403   # rol
    assert panel.req("POST", "/api/v2/admin/mode", {"mode": "erp"}, headers=XRW, cookie=op)[0] == 403
    assert panel.req("GET", "/api/v2/robots", cookie="uydurma")[0] == 401


def test_idle_and_absolute_expiry(panel):
    _, _, _, tok = panel.login("ops")
    panel.clock.t += 29 * 60
    assert panel.req("GET", "/api/v2/auth/me", cookie=tok)[0] == 200    # hareket var: sure uzar
    panel.clock.t += 29 * 60
    assert panel.req("GET", "/api/v2/auth/me", cookie=tok)[0] == 200
    panel.clock.t += 31 * 60                                             # 30 dk hareketsiz
    assert panel.req("GET", "/api/v2/auth/me", cookie=tok)[0] == 401
    _, _, _, tok2 = panel.login("ops")
    for _ in range(26):                                                  # surekli aktif ama 12 saat
        panel.clock.t += 28 * 60
        panel.req("GET", "/api/v2/auth/me", cookie=tok2)
    assert panel.req("GET", "/api/v2/auth/me", cookie=tok2)[0] == 401


def test_logout_revokes(panel):
    _, _, _, tok = panel.login("ops")
    s, _, r = panel.req("POST", "/api/v2/auth/logout", headers=XRW, cookie=tok)
    assert s == 200 and "Max-Age=0" in r.getheader("Set-Cookie")
    assert panel.req("GET", "/api/v2/auth/me", cookie=tok)[0] == 401
    assert panel.store.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0


def test_brute_force_lockout_per_ip(panel):
    for _ in range(5):
        assert panel.login("ops", "yanlis-parola")[0] == 401
    s, b, _, _ = panel.login("ops")                               # dogru parola da bekler
    assert s == 429 and b["error"]["code"] == "TOO_MANY_ATTEMPTS"
    other = dict(XRW, **{"X-Forwarded-For": "10.0.0.9"})           # proxy arkasindaki baska istemci
    assert panel.login("ops", headers=other)[0] == 200
    panel.clock.t += 61
    assert panel.login("ops")[0] == 200


def test_session_survives_restart_and_api_keys_still_work(tmp_path):
    keys = ApiKeys()
    keys.add_key("erp-anahtar-123", "sap-api", "erp")
    a = Panel(tmp_path / "fleet.db", keys=keys)
    _, _, _, tok = a.login("ops")
    clock = a.clock
    a.stop()
    b = Panel(tmp_path / "fleet.db", clock, keys=keys)
    try:
        assert b.req("GET", "/api/v2/auth/me", cookie=tok)[1]["user"] == "ops"
        s, me, _ = b.req("GET", "/api/v2/auth/me", headers={"Authorization": "Bearer erp-anahtar-123"})
        assert s == 200 and me["via"] == "key"
        # Bearer ile degistirici istekte CSRF basligi gerekmez (tarayici degil)
        assert b.req("POST", "/api/v2/orders", {"external_ref": "SO-1", "pick": "IN_1", "drop": "ST_3"},
                     headers={"Authorization": "Bearer erp-anahtar-123"})[0] == 201
    finally:
        b.stop()


def test_server_needs_keys_or_users(tmp_path):
    store = FleetStore(str(tmp_path / "x.db"))
    core = FleetCore(ST["stations"], {"robot1": "CH_1"}, {}, {}, FleetConfig(), store=store)
    with pytest.raises(RuntimeError):
        make_server(FleetService(core), ApiKeys(), "127.0.0.1", 0, users=Users(), sessions=Sessions())
    srv = make_server(FleetService(core), ApiKeys(), "127.0.0.1", 0, users=users(), sessions=Sessions())
    srv.server_close()
    store.close()


def test_migration_v1_to_v2(tmp_path):
    db = str(tmp_path / "old.db")
    from movera_fleet.fleet_store import MIGRATIONS
    con = sqlite3.connect(db)
    con.executescript(MIGRATIONS[0])
    con.execute("PRAGMA user_version=1")
    con.close()
    s = FleetStore(db)
    assert s.version == SCHEMA_VERSION == 2
    assert s.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == 0
    s.close()


def test_add_user_tool_and_loader(tmp_path):
    path = tmp_path / "users.yaml"
    env = dict(os.environ, MOVERA_USERS_FILE=str(path), MOVERA_NEW_PASSWORD="saha-parola-99")
    for args in (["ali", "operator"], ["veli", "admin"], ["ali", "admin"]):   # ali guncellenir
        r = subprocess.run([sys.executable, os.path.join(TOOLS, "add_user.py"), "--yaml", *args], env=env,
                           capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    assert "saha-parola" not in path.read_text()
    u = load_users(str(path))
    assert len(u) == 2 and u.check("ali", "saha-parola-99").role == "admin"
    assert u.check("ali", "yanlis") is None
    r = subprocess.run([sys.executable, os.path.join(TOOLS, "add_user.py"), "--yaml", "x", "operator"],
                       env=dict(env, MOVERA_NEW_PASSWORD="kisa"), capture_output=True, text=True)
    assert r.returncode != 0
