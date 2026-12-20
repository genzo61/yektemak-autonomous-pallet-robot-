"""Kullanici yonetimi, parola, urun lisansi ve denetim kaydi uclari (gercek HTTP, UserStore + LicenseManager)."""

import http.client
import json
import os
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from movera_fleet.api.server import make_server
from movera_fleet.auth import ApiKeys, Sessions
from movera_fleet.fleet_core import FleetConfig, FleetCore
from movera_fleet.fleet_service import FleetService
from movera_fleet.fleet_store import FleetStore
from movera_fleet.identity import UserStore
from movera_fleet.license import GRACE_DAYS, LicenseError, LicenseManager, public_key_b64, sign, verify

HERE = os.path.dirname(os.path.abspath(__file__))
ST = yaml.safe_load(open(os.path.join(HERE, "data", "stations.yaml")))
XRW = {"X-Requested-With": "movera-panel"}
KEY = Ed25519PrivateKey.generate()
PUB = public_key_b64(KEY)
T0 = 1_800_000_000.0  # 2027-01-15


class Clock:
    def __init__(self, t=T0):
        self.t = t

    def __call__(self):
        return self.t


def lic(days=365, max_users=4, modules=("insights", "maintenance", "analytics", "erp")):
    exp = (datetime.fromtimestamp(T0, UTC) + timedelta(days=days)).date().isoformat()
    return sign(
        {
            "license_id": "MOV-T-1",
            "customer": "Test A.S.",
            "site": "Akis",
            "issued": "2027-01-01",
            "expires": exp,
            "max_users": max_users,
            "max_robots": 2,
            "modules": list(modules),
        },
        KEY,
    )


class Env:
    def __init__(self, db):
        self.clock = Clock()
        self.store = FleetStore(str(db))
        core = FleetCore(
            ST["stations"],
            {"robot1": "CH_1"},
            ST["initial_pallets"],
            {},
            FleetConfig(),
            self.clock,
            wall_clock=self.clock,
            store=self.store,
            resume_dispatch_on_restore=True,
        )
        self.users = UserStore("sqlite://", clock=self.clock, iterations=1000)
        self.users.create("boss", "admin", "boss-parola-1", must_change_password=False)
        self.users.create("ops", "operator", "ops-parola-12")
        self.license = LicenseManager(self.users, PUB, clock=self.clock)
        self.keys = ApiKeys()
        self.keys.add_key("erp-anahtar-1234", "sap", "erp")
        self.server = make_server(
            FleetService(core),
            self.keys,
            "127.0.0.1",
            0,
            users=self.users,
            sessions=Sessions(self.store, clock=self.clock),
            license=self.license,
        )
        self.server.start()

    def req(self, method, path, body=None, cookie=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        h = dict(XRW, **(headers or {}))
        if cookie:
            h["Cookie"] = f"movera_session={cookie}"
        data = json.dumps(body).encode() if body is not None else None
        if data is not None:
            h["Content-Type"] = "application/json"
        c.request(method, "/api/v2" + path, body=data, headers=h)
        r = c.getresponse()
        text = r.read()
        c.close()
        return r.status, (json.loads(text) if text else None), dict(r.getheaders())

    def login(self, name, pw):
        s, b, h = self.req("POST", "/auth/login", {"username": name, "password": pw})
        assert s == 200, b
        return h["Set-Cookie"].split(";")[0].split("=", 1)[1]

    def stop(self):
        self.server.stop()
        self.store.close()


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path / "fleet.db")
    yield e
    e.stop()


def code(r):
    return r[1]["error"]["code"]


def test_admin_creates_user_and_role_limits_apply(env):
    boss = env.login("boss", "boss-parola-1")
    s, b, h = env.req(
        "POST",
        "/users",
        {"username": "sap.user", "role": "erp", "password": "erp-parola-123", "display_name": "SAP Kullanici"},
        cookie=boss,
    )
    assert s == 201 and b["role"] == "erp" and b["must_change_password"] and h["Location"].endswith(str(b["id"]))
    assert (
        env.req("POST", "/users", {"username": "sap.user", "role": "erp", "password": "erp-parola-123"}, cookie=boss)[0]
        == 409
    )
    lst = env.req("GET", "/users", cookie=boss)[1]
    assert [u["username"] for u in lst["items"]] == ["boss", "ops", "sap.user"] and lst["active_users"] == 3
    # ERP kullanicisi: siparis gorur, operator alanina (e-stop) dokunamaz, kullanici yonetemez
    erp = env.login("sap.user", "erp-parola-123")
    me = env.req("GET", "/auth/me", cookie=erp)[1]
    assert me["role"] == "erp" and me["must_change_password"] and me["display_name"] == "SAP Kullanici"
    assert env.req("GET", "/orders", cookie=erp)[0] == 200
    assert env.req("POST", "/estop", {"on": True}, cookie=erp)[0] == 403
    assert env.req("GET", "/users", cookie=erp)[0] == 403
    ops = env.login("ops", "ops-parola-12")
    assert env.req("GET", "/users", cookie=ops)[0] == 403
    assert env.req("POST", "/users", {"username": "x12", "role": "admin", "password": "p" * 12}, cookie=ops)[0] == 403
    assert env.req("POST", "/users", {"username": "A B", "role": "erp", "password": "p" * 12}, cookie=boss)[0] == 422


def test_update_revokes_sessions_and_protects_self(env):
    boss = env.login("boss", "boss-parola-1")
    ops_id = env.users.by_name("ops")["id"]
    boss_id = env.users.by_name("boss")["id"]
    ops = env.login("ops", "ops-parola-12")
    r = env.req("PATCH", f"/users/{ops_id}", {"role": "viewer"}, cookie=boss)
    assert r[0] == 200 and r[1]["role"] == "viewer"
    assert env.req("GET", "/auth/me", cookie=ops)[0] == 401  # rol degisti: oturum kapandi
    assert code(env.req("PATCH", f"/users/{boss_id}", {"role": "operator"}, cookie=boss)) == "SELF_CHANGE"
    assert code(env.req("PATCH", f"/users/{boss_id}", {"active": False}, cookie=boss)) == "SELF_CHANGE"
    assert env.req("PATCH", f"/users/{boss_id}", {"display_name": "Patron"}, cookie=boss)[1]["display_name"] == "Patron"
    assert env.req("PATCH", "/users/999", {"active": False}, cookie=boss)[0] == 404
    assert env.req("PATCH", f"/users/{ops_id}", {"role": "root"}, cookie=boss)[0] == 422
    r = env.req("POST", f"/users/{ops_id}/reset-password", {"password": "yeni-parola-99"}, cookie=boss)
    assert r[0] == 200 and r[1]["must_change_password"]
    env.login("ops", "yeni-parola-99")


def test_change_own_password(env):
    ops = env.login("ops", "ops-parola-12")
    assert (
        code(
            env.req("POST", "/auth/password", {"old_password": "yanlis", "new_password": "yeni-parola-12"}, cookie=ops)
        )
        == "INVALID_CREDENTIALS"
    )
    s, b, h = env.req(
        "POST", "/auth/password", {"old_password": "ops-parola-12", "new_password": "yeni-parola-12"}, cookie=ops
    )
    assert s == 200 and "movera_session=" in h["Set-Cookie"]
    new = h["Set-Cookie"].split(";")[0].split("=", 1)[1]
    assert env.req("GET", "/auth/me", cookie=ops)[0] == 401 and env.req("GET", "/auth/me", cookie=new)[0] == 200
    s, b, _ = env.req(
        "POST",
        "/auth/password",
        {"old_password": "x", "new_password": "yeni-parola-13"},
        headers={"Authorization": "Bearer erp-anahtar-1234"},
    )
    assert s == 403  # API anahtariyla olmaz


def test_license_demo_install_and_user_limit(env):
    boss = env.login("boss", "boss-parola-1")
    info = env.req("GET", "/license", cookie=boss)[1]
    assert info["status"] == "demo" and info["max_users"] == 3 and not info["read_only"]
    env.req("POST", "/users", {"username": "izl1", "role": "viewer", "password": "viewer-parola"}, cookie=boss)
    r = env.req("POST", "/users", {"username": "izl2", "role": "viewer", "password": "viewer-parola"}, cookie=boss)
    assert r[0] == 409 and code(r) == "LICENSE_LIMIT"  # demo: 3 kullanici
    assert code(env.req("PUT", "/license", {"text": "bozuk.lisans-metni"}, cookie=boss)) == "LICENSE_INVALID"
    other = sign(
        {
            "license_id": "X",
            "customer": "Sahte",
            "expires": "2099-01-01",
            "max_users": 99,
            "max_robots": 9,
            "modules": [],
        },
        Ed25519PrivateKey.generate(),
    )
    assert code(env.req("PUT", "/license", {"text": other}, cookie=boss)) == "LICENSE_INVALID"  # baska anahtar
    s, b, _ = env.req("PUT", "/license", {"text": lic(max_users=4)}, cookie=boss)
    assert s == 200 and b["status"] == "valid" and b["customer"] == "Test A.S." and b["max_users"] == 4
    assert (
        env.req("POST", "/users", {"username": "izl2", "role": "viewer", "password": "viewer-parola"}, cookie=boss)[0]
        == 201
    )
    ops = env.login("ops", "ops-parola-12")
    assert env.req("PUT", "/license", {"text": lic()}, cookie=ops)[0] == 403
    # pasif kullaniciyi yeniden acmak da koltuk ister
    t1 = env.users.by_name("izl1")["id"]
    env.req("PATCH", f"/users/{t1}", {"active": False}, cookie=boss)
    env.req("POST", "/users", {"username": "izl3", "role": "viewer", "password": "viewer-parola"}, cookie=boss)
    assert code(env.req("PATCH", f"/users/{t1}", {"active": True}, cookie=boss)) == "LICENSE_LIMIT"


def test_modules_and_expiry(env):
    boss = env.login("boss", "boss-parola-1")
    env.req("PUT", "/license", {"text": lic(modules=("analytics",))}, cookie=boss)
    r = env.req("GET", "/insights/summary", cookie=boss)
    assert r[0] == 403 and code(r) == "MODULE_DISABLED"
    assert code(env.req("GET", "/maintenance", cookie=boss)) == "MODULE_DISABLED"
    assert env.req("GET", "/analytics", cookie=boss)[0] == 200
    r = env.req("GET", "/orders", headers={"Authorization": "Bearer erp-anahtar-1234"})
    assert r[0] == 403 and code(r) == "MODULE_DISABLED"  # ERP modulu kapali

    env.req("PUT", "/license", {"text": lic(days=10)}, cookie=boss)
    env.clock.t += 20 * 86400  # suresi doldu, tolerans icinde
    boss = env.login("boss", "boss-parola-1")  # oturum da doldu
    info = env.req("GET", "/license", cookie=boss)[1]
    assert info["status"] == "grace" and not info["read_only"]
    env.clock.t += GRACE_DAYS * 86400
    boss = env.login("boss", "boss-parola-1")
    info = env.req("GET", "/license", cookie=boss)[1]
    assert info["status"] == "expired" and info["read_only"]
    assert env.req("GET", "/robots", cookie=boss)[0] == 200  # izleme calisir
    r = env.req("POST", "/admin/dispatch", {"on": False}, cookie=boss)
    assert r[0] == 402 and code(r) == "LICENSE_EXPIRED"
    assert env.req("POST", "/estop", {"on": True}, cookie=boss)[0] == 200  # e-stop asla engellenmez
    assert env.req("POST", "/estop", {"on": False}, cookie=boss)[0] == 200
    s, b, _ = env.req("PUT", "/license", {"text": lic(days=400)}, cookie=boss)
    assert s == 200 and b["status"] == "valid"


def test_audit_log(env):
    boss = env.login("boss", "boss-parola-1")
    env.req("POST", "/auth/login", {"username": "boss", "password": "yanlis-parola"})
    env.req("POST", "/users", {"username": "tech", "role": "technician", "password": "tech-parola-1"}, cookie=boss)
    env.req("POST", "/estop", {"on": True}, cookie=boss)
    items = env.req("GET", "/audit", cookie=boss)[1]["items"]
    actions = [i["action"] for i in items]
    assert actions[:4] == ["estop", "user.create", "auth.login_failed", "auth.login"]
    assert items[0]["actor"] == "boss" and items[0]["detail"] == {"on": True, "status": 200}
    assert items[1]["target"] == "tech" and "password" not in json.dumps(items)
    assert [i["action"] for i in env.req("GET", "/audit?action=estop", cookie=boss)[1]["items"]] == ["estop"]
    assert env.req("GET", "/audit", cookie=env.login("ops", "ops-parola-12"))[0] == 403


def test_verify_rejects_tampering():
    text = lic()
    assert verify(text, PUB)["customer"] == "Test A.S."
    body, sig = text.split(".")
    import base64

    raw = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    raw["max_users"] = 999
    forged = base64.urlsafe_b64encode(json.dumps(raw).encode()).decode().rstrip("=") + "." + sig
    with pytest.raises(LicenseError):
        verify(forged, PUB)
    with pytest.raises(LicenseError):
        sign(
            {
                "license_id": "x",
                "customer": "c",
                "expires": "2027-13-01",
                "max_users": 1,
                "max_robots": 1,
                "modules": [],
            },
            KEY,
        )
    with pytest.raises(LicenseError):
        sign(
            {
                "license_id": "x",
                "customer": "c",
                "expires": "2027-01-01",
                "max_users": 1,
                "max_robots": 1,
                "modules": ["uzay"],
            },
            KEY,
        )
