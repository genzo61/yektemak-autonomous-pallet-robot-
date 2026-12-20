"""Kimlik deposu (movera_fleet.identity): kullanicilar, guvenlik kurallari, users.yaml ice aktarma, denetim.

PostgreSQL testi yalniz MOVERA_TEST_PG_URL verilirse calisir (ornek:
postgresql+psycopg://movera:movera@localhost:5432/movera_test)."""

import os
import subprocess
import sys

import pytest
import yaml
from sqlalchemy import text

from movera_fleet.auth import Sessions, hash_password
from movera_fleet.identity import IdentityError, UserStore, identity_url

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.normpath(os.path.join(HERE, "..", "scripts"))


def store(url="sqlite://"):
    return UserStore(url, iterations=1000)


def err(fn, *a, **kw):
    with pytest.raises(IdentityError) as e:
        fn(*a, **kw)
    return e.value.code


def test_create_check_and_inactive():
    s = store()
    u = s.create("Ali", "admin", "cok-gizli-parola", display_name="Ali Haydar", email="ali@ornek.com")
    assert u["username"] == "ali" and u["active"] and "password_hash" not in u
    assert s.check("ali", "cok-gizli-parola").role == "admin"
    assert s.check("ALI ", "cok-gizli-parola") is not None  # buyuk harf / bosluk
    assert s.check("ali", "yanlis-parola") is None and s.check("kimse", "x") is None
    assert s.get(u["id"])["last_login_at"] is not None
    s.create("ops", "operator", "operator-parola")
    s.update(s.by_name("ops")["id"], {"active": False})
    assert s.check("ops", "operator-parola") is None  # pasif giremez
    assert s.principal("ops") is None and s.principal("ali").role == "admin"
    assert len(s) == 2 and s.active_count() == 1


def test_validation():
    s = store()
    assert err(s.create, "a", "operator", "yeterince-uzun") == "INVALID_FIELD"  # kisa ad
    assert err(s.create, "ali veli", "operator", "yeterince-uzun") == "INVALID_FIELD"
    assert err(s.create, "ali", "root", "yeterince-uzun") == "INVALID_FIELD"
    assert err(s.create, "ali", "operator", "kisa") == "WEAK_PASSWORD"
    assert err(s.create, "ali", "operator", "yeterince-uzun", email="bozuk") == "INVALID_FIELD"
    s.create("ali", "operator", "yeterince-uzun")
    assert err(s.create, "ali", "viewer", "yeterince-uzun") == "USER_EXISTS"
    assert err(s.update, 1, {"password_hash": "x"}) == "INVALID_FIELD"
    assert err(s.update, 99, {"role": "viewer"}) == "NOT_FOUND"


def test_last_admin_protected():
    s = store()
    a = s.create("boss", "admin", "admin-parola-1")
    assert err(s.update, a["id"], {"role": "operator"}) == "LAST_ADMIN"
    assert err(s.update, a["id"], {"active": False}) == "LAST_ADMIN"
    assert s.get(a["id"])["role"] == "admin"  # geri alindi
    b = s.create("boss2", "admin", "admin-parola-2")
    s.update(a["id"], {"role": "operator"})  # ikinci admin var
    assert err(s.update, b["id"], {"active": False}) == "LAST_ADMIN"


def test_passwords():
    s = store()
    u = s.create("ali", "operator", "ilk-parola-123")
    assert err(s.change_own_password, "ali", "yanlis", "yeni-parola-123") == "INVALID_CREDENTIALS"
    assert err(s.change_own_password, "ali", "ilk-parola-123", "kisa") == "WEAK_PASSWORD"
    s.change_own_password("ali", "ilk-parola-123", "yeni-parola-123")
    assert s.check("ali", "yeni-parola-123") and not s.check("ali", "ilk-parola-123")
    assert s.set_password(u["id"], "sifirlanan-123", must_change=True)["must_change_password"]


def test_import_yaml_once(tmp_path):
    f = tmp_path / "users.yaml"
    f.write_text(
        yaml.safe_dump(
            {
                "users": [
                    {"name": "eski", "role": "operator", "password": hash_password("eski-parola-1", iterations=1000)}
                ]
            }
        )
    )
    s = store()
    assert s.import_yaml(str(f)) == 1 and s.check("eski", "eski-parola-1").role == "operator"
    assert s.import_yaml(str(f)) == 0  # tablo dolu: tekrar aktarilmaz
    assert s.import_yaml(str(tmp_path / "yok.yaml")) == 0


def test_license_text_and_audit():
    s = store()
    assert s.license_text() is None
    s.save_license("lisans-1", "ali")
    s.save_license("lisans-2", "ali")
    assert s.license_text() == "lisans-2"
    for i in range(5):
        s.audit(None, "user.create", f"u{i}", {"role": "viewer"}, "10.0.0.1")
    page = s.audit_list(limit=3)
    assert [x["target"] for x in page["items"]] == ["u4", "u3", "u2"] and page["next"]
    rest = s.audit_list(limit=3, before=page["next"])
    assert [x["target"] for x in rest["items"]] == ["u1", "u0"] and rest["next"] is None
    assert page["items"][0]["detail"] == {"role": "viewer"} and page["items"][0]["actor"] == "-"


def test_revoke_user_sessions():
    from movera_fleet.auth import Principal

    ses = Sessions()
    t1, _ = ses.create(Principal("ali", "admin"))
    t2, _ = ses.create(Principal("veli", "operator"))
    ses.revoke_user("ali")
    assert ses.resolve(t1) is None and ses.resolve(t2) is not None


def test_identity_url():
    assert identity_url("postgresql+psycopg://x/y", "a.db", env={}) == "postgresql+psycopg://x/y"
    assert identity_url("", "a.db", env={"DATABASE_URL": "postgresql+psycopg://e/f"}) == "postgresql+psycopg://e/f"
    assert identity_url("", "/tmp/a.db", env={}) == "sqlite:////tmp/a.db"
    assert identity_url("", "", env={}) == "sqlite://"


def test_add_user_tool_writes_db(tmp_path):
    db = tmp_path / "fleet.db"
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "MOVERA_FLEET_DATABASE_URL")}
    env["MOVERA_NEW_PASSWORD"] = "saha-parola-99"
    for args in (["ali", "operator"], ["veli", "admin"], ["ali", "admin"]):
        r = subprocess.run(
            [sys.executable, os.path.join(TOOLS, "add_user.py"), "--db", str(db), *args],
            env=env,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr
    s = UserStore(f"sqlite:///{db}")
    assert len(s) == 2 and s.check("ali", "saha-parola-99").role == "admin"


@pytest.mark.skipif(not os.environ.get("MOVERA_TEST_PG_URL"), reason="MOVERA_TEST_PG_URL yok")
def test_postgres_roundtrip():
    s = store(os.environ["MOVERA_TEST_PG_URL"])
    with s.engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE username LIKE 'pgtest%'"))
    u = s.create("pgtest1", "technician", "pg-parola-123")
    assert s.check("pgtest1", "pg-parola-123").role == "technician"
    s.update(u["id"], {"active": False})
    assert s.check("pgtest1", "pg-parola-123") is None
    with s.engine.begin() as c:
        c.execute(text("DELETE FROM users WHERE username LIKE 'pgtest%'"))
    s.close()
