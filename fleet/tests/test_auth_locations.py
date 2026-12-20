"""API anahtari/rol ve ERP lokasyon eslemesi (Faz 6 adim 5)."""

import os

import pytest
import yaml

from movera_fleet.auth import PERMISSIONS, ApiKeys, Principal, hash_key, load_api_keys
from movera_fleet.locations import LocationMap

HERE = os.path.dirname(os.path.abspath(__file__))
CFG = os.path.join(HERE, "data")


def test_role_permissions():
    admin, op = Principal("a", "admin"), Principal("o", "operator")
    erp, tech, view = Principal("e", "erp"), Principal("t", "technician"), Principal("v", "viewer")
    assert all(admin.can(p) for p in PERMISSIONS)
    assert op.can("fleet.control") and not op.can("users.manage") and not op.can("maintenance.manage")
    # ERP calisani operator alanina (e-stop, robot) mudahale edemez, siparis ve envanter yonetir
    assert erp.can("orders.manage", "inventory.manage") and not erp.can("fleet.control")
    assert tech.can("maintenance.manage") and not tech.can("orders.manage") and not tech.can("fleet.control")
    assert view.can("fleet.view") and view.permissions == ["alarms.view", "fleet.view"]
    assert erp.can("fleet.control", "orders.manage")          # biri yeterli
    assert not Principal("x", "bilinmeyen").can("fleet.view")


def test_authenticate_bearer_only_hash_stored():
    keys = ApiKeys()
    keys.add_key("gizli-anahtar", "sap", "erp")
    assert "gizli-anahtar" not in repr(keys.entries)          # duz anahtar tutulmaz
    assert keys.authenticate("Bearer gizli-anahtar") == Principal("sap", "erp")
    assert keys.authenticate("bearer  gizli-anahtar ") == Principal("sap", "erp")
    for bad in (None, "", "Bearer", "Bearer yanlis", "Basic gizli-anahtar", "gizli-anahtar"):
        assert keys.authenticate(bad) is None
    with pytest.raises(ValueError):
        keys.add_key("x", "y", "root")
    with pytest.raises(ValueError):
        keys.add_hash("abc", "y", "erp")


def test_load_api_keys_file_and_env(tmp_path):
    f = tmp_path / "keys.yaml"
    f.write_text(yaml.safe_dump({"keys": [{"name": "sap", "role": "erp", "sha256": hash_key("k1")}]}))
    env = {"MOVERA_API_KEYS_FILE": str(f), "MOVERA_API_KEYS": f"ops:operator:{hash_key('k2')}"}
    keys = load_api_keys(env=env)
    assert len(keys) == 2
    assert keys.authenticate("Bearer k1").role == "erp" and keys.authenticate("Bearer k2").role == "operator"
    with pytest.raises(ValueError):
        load_api_keys(env={"MOVERA_API_KEYS_FILE": str(tmp_path / "yok"), "MOVERA_API_KEYS": "bozuk"})
    assert len(load_api_keys(env={"MOVERA_API_KEYS_FILE": str(tmp_path / "yok")})) == 0


def test_location_map_both_directions_and_validation():
    m = LocationMap("S1", {"IN_1": "A-01", "ST_1": "B-01"}, stations=["IN_1", "ST_1", "CH_1"])
    assert m.erp_of("IN_1") == "A-01" and m.station_of("B-01") == "ST_1"
    assert m.erp_of("CH_1") is None and m.station_of("Z") is None
    with pytest.raises(ValueError, match="tekrar"):
        LocationMap("S", {"IN_1": "A", "ST_1": "A"})
    with pytest.raises(ValueError, match="bilinmeyen"):
        LocationMap("S", {"XX": "A"}, stations=["IN_1"])
    assert LocationMap.load("").erp_of("IN_1") is None


@pytest.mark.parametrize("mapping,stations", [
    ("erp_locations.yaml", "stations.yaml"),
    ("port_erp_locations.yaml", "port_stations.yaml"),
    ("port_erp_locations.yaml", "port_large_stations.yaml"),
])
def test_shipped_mapping_files_match_scenarios(mapping, stations):
    st = yaml.safe_load(open(os.path.join(CFG, stations)))["stations"]
    m = LocationMap.load(os.path.join(CFG, mapping), st)
    pallet_stations = {n for n, s in st.items() if s["type"] != "charge"}
    assert set(m.to_erp) == pallet_stations and m.site
