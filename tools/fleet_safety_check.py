#!/usr/bin/env python3
"""Filo guvenlik denetimi: calisan bir filo simulasyonunda API -> kopru -> ajan / mux -> gercek hiz.

  ros2 launch movera_site_akis site.launch.py mode:=fleet surum:=v3 orders:=false gui:=false out_dir:=/tmp/fs
  python3 tools/fleet_safety_check.py --scenario estop --key-file /tmp/fs/api_key --pick YUK1_A --drop YUK1_B

  estop    Tasima surerken acil durdurma, izinsiz kaldirma, izin. Beklenen: durma; kaldirinca hareket
           yok; izinle ayni siparis tamamlanir.
  battery  (launch: battery_start:=35, --pick YUK2_B --drop YUK2_A) Yukluyken pil kritige duser. Beklenen:
           yuk teslim edilir, robot kendi istasyonuna doner ve sarj baslar; tasima kilidi surer.
  energy   (launch: battery_start:=47, --before YUK1_A:YUK1_B --pick YUK3_A --drop SEVK_1) Once bir teslimat
           pili dusurur, kalan pil ikinci tasimaya yetmez (kritik esigin ustunde olsa da). Beklenen: yuk
           alinmaz, siparis ENERGY_INSUFFICIENT, robot sarja kendisi doner.
  charger  (launch: charge_feedback:=hardware battery_start:=60) Sarj cihazi olcumu yokken sarj gorevi. Beklenen: gorev
           CHARGE_NOT_CONFIRMED ile basarisiz, operator alarmi; olcum gelince robot 'charging' olur.
"""

import argparse
import json
import math
import sys
import threading
import time
import urllib.error
import urllib.request

import rclpy
import yaml
from nav_msgs.msg import Odometry
from rclpy.executors import SingleThreadedExecutor
from std_msgs.msg import String


FINAL = ("done", "failed", "cancelled")


class Env:

    def __init__(self, a):
        self.a, self.key = a, open(a.key_file).read().strip()
        self.node = rclpy.create_node("fleet_safety_check")
        self.speed, self.checks = math.nan, []
        self.node.create_subscription(Odometry, "ground_truth/odom", self._truth, 20)
        self.fb = self.node.create_publisher(String, "charger/feedback", 10)

    def _truth(self, m):
        self.speed = math.hypot(m.twist.twist.linear.x, m.twist.twist.linear.y)

    def api(self, method, path, body=None):
        req = urllib.request.Request(f"{self.a.url}/api/v2{path}", method=method,
                                     data=None if body is None else json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")
        except OSError:
            return 0, {}

    def robot(self):
        items = self.api("GET", "/robots")[1].get("items", [])
        return next((r for r in items if r["name"] == self.a.robot), {})

    def alarms(self):
        return [x["kind"] for x in self.api("GET", "/alarms")[1].get("items", []) if not x.get("resolved")]

    def until(self, name, pred, timeout):
        """pred dogru olana kadar bekle; sonucu kaydet."""
        end = time.monotonic() + timeout
        ok = False
        while not ok and time.monotonic() < end:
            ok = bool(pred())
            time.sleep(0.2)
        return self.check(name, ok, f"{timeout - max(0.0, end - time.monotonic()):.1f} s")

    def check(self, name, ok, detail=""):
        self.checks.append({"name": name, "ok": bool(ok), "detail": str(detail)})
        print(f"{'GECTI' if ok else 'KALDI'}  {name} ({detail})", flush=True)
        return ok

    def still(self, name, seconds):
        end, top = time.monotonic() + seconds, 0.0
        while time.monotonic() < end:
            top = max(top, self.speed) if math.isfinite(self.speed) else math.nan
            time.sleep(0.02)
        self.check(name, top < 0.03, f"en buyuk {top:.3f} m/s")

    def order(self):
        code, b = self.api("POST", "/orders", {"external_ref": f"FSC-{time.time_ns()}", "pick": self.a.pick,
                                               "drop": self.a.drop})
        self.check("siparis kabul", code == 201, code)
        return b.get("id")

    def lock_or_end(self, oid):
        """Pil kilidi gorulene kadar bekle; siparis kilitsiz biterse senaryo gecersizdir."""
        self.until("pil kilidi", lambda: self.robot().get("charge_lock") or self.order_state(oid) in FINAL,
                   self.a.timeout)
        # siparis sonucu, robot durumundan biraz once gelebilir: kilidin gorunmesine sure tani
        return self.until("kritik pile yukluyken dusuldu",
                          lambda: (r := self.robot()).get("charge_lock") and r.get("loaded"), 3)

    def order_state(self, oid):
        return self.api("GET", f"/orders/{oid}")[1].get("state")


def estop(e):
    oid = e.order()
    e.until("robot yola cikti", lambda: e.speed > 0.2, 60)
    e.api("POST", "/estop", {"robot": e.a.robot, "on": True})
    e.until("acil durdurmada durdu", lambda: e.speed < 0.02, 3)
    e.still("acil durdurma boyunca hareket yok", 4)
    code, b = e.api("POST", "/restart", {"robot": e.a.robot})
    e.check("acil durdurma surerken izin reddi", code == 409 and b["error"]["code"] == "ESTOP_ACTIVE", code)
    e.api("POST", "/estop", {"robot": e.a.robot, "on": False})
    e.still("kaldirinca kendiliginden hareket yok", 8)
    e.check("durum: restart_required", e.robot().get("restart_required") is True)
    e.check("izin kabul", e.api("POST", "/restart", {"robot": e.a.robot})[1].get("authorized") == [e.a.robot])
    e.until("robot izni onayladi, kilit kalkti", lambda: e.robot().get("restart_required") is False, 5)
    e.until("izinden sonra devam", lambda: e.speed > 0.1, 40)
    e.until("siparis tamamlandi", lambda: e.order_state(oid) == "done", e.a.timeout)


def energy(e):
    if e.a.before:
        pick, drop = e.a.pick, e.a.drop
        e.a.pick, e.a.drop = e.a.before.split(":")
        first = e.order()
        e.a.pick, e.a.drop = pick, drop
        if not e.until("ilk teslimat", lambda: e.order_state(first) == "done", e.a.timeout):
            return
    oid = e.order()
    e.until("siparis basarisiz bitti", lambda: e.order_state(oid) == "failed", 60)
    o = e.api("GET", f"/orders/{oid}")[1]
    e.check("hata kodu", o.get("failure_code") == "ENERGY_INSUFFICIENT", o.get("failure_code"))
    e.check("yuk alinmadi", e.robot().get("loaded") is False)
    e.until("robot kendisi istasyona dondu, sarj oluyor", lambda: e.robot().get("state") == "charging", e.a.timeout)
    e.check("acik sarj alarmi yok", "charge_failed" not in e.alarms(), e.alarms())


def battery(e):
    oid = e.order()
    if not e.lock_or_end(oid):
        return
    e.until("yuk teslim edildi", lambda: e.order_state(oid) == "done", e.a.timeout)
    low = e.robot()
    e.until("istasyonda sarj basladi", lambda: e.robot().get("state") == "charging", e.a.timeout)
    r = e.robot()
    e.check("sarj dogrulandi", (r.get("charge") or {}).get("charging") and r["charge"]["docked"], r.get("charge"))
    e.check("pil kritik ustune cikmadan yeni tasima yok", low.get("charge_lock") and r.get("charge_lock"), r["battery"])
    e.check("acik sarj alarmi yok", not {"charge_failed", "charger_blocked"} & set(e.alarms()), e.alarms())


def charger(e):
    home = e.robot()["home"]
    code, b = e.api("POST", f"/robots/{e.a.robot}/goto", {"target": home})
    e.check("sarj gorevi kabul", code in (200, 201, 202), f"{code} {b if code >= 400 else ''}")
    e.until("alarm: charge_failed", lambda: "charge_failed" in e.alarms(), 120)
    r = e.robot()
    e.check("sarj oluyor denmiyor", r["state"] != "charging" and not r["charge"]["charging"], r["charge"])
    # robot durumu periyodik gelir, sonuc mesajindan bir periyot geride olabilir
    e.until("hata kodu CHARGE_NOT_CONFIRMED", lambda: e.robot()["charge"]["fault"] == "CHARGE_NOT_CONFIRMED", 5)
    stop = threading.Event()
    amps = [0.0]

    def feed():
        while not stop.is_set():
            e.fb.publish(String(data=json.dumps({"contact": True, "charging": True, "current_a": amps[0]})))
            stop.wait(0.5)
    t = threading.Thread(target=feed, daemon=True)
    t.start()
    end = time.monotonic() + 5
    seen = set()
    while time.monotonic() < end:
        seen.add(e.robot().get("state"))
        time.sleep(0.3)
    e.check("charging=true ama 0 A: sarj sayilmadi", "charging" not in seen, seen)
    amps[0] = 20.0
    e.until("olcum gelince sarj oluyor", lambda: e.robot().get("state") == "charging", 15)
    e.until("alarm kendiliginden kapandi", lambda: "charge_failed" not in e.alarms(), 10)
    stop.set()
    t.join()
    e.until("olcum kesilince sarj durdu + alarm", lambda: e.robot().get("state") != "charging"
            and "charge_failed" in e.alarms(), 15)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", choices=["estop", "battery", "energy", "charger"], required=True)
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--key-file", required=True)
    ap.add_argument("--robot", default="cart1")
    ap.add_argument("--before", default="", help="energy: once yapilacak teslimat, PICK:DROP")
    ap.add_argument("--pick", default="YUK1_A")
    ap.add_argument("--drop", default="YUK1_B")
    ap.add_argument("--timeout", type=float, default=420.0)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    rclpy.init()
    e = Env(a)
    ex = SingleThreadedExecutor()
    ex.add_node(e.node)
    t = threading.Thread(target=ex.spin, daemon=True)
    t.start()
    if e.until("robot hazir", lambda: e.robot().get("state") in ("idle", "charging"), 150):
        {"estop": estop, "battery": battery, "energy": energy, "charger": charger}[a.scenario](e)
    ok = all(c["ok"] for c in e.checks)
    print(f"FLEET_SAFETY_DONE {sum(c['ok'] for c in e.checks)}/{len(e.checks)}", flush=True)
    if a.out:
        with open(a.out, "w") as f:
            yaml.safe_dump({"scenario": a.scenario, "ok": ok, "checks": e.checks}, f, sort_keys=False, allow_unicode=True)
    ex.shutdown()
    t.join(2.0)
    rclpy.try_shutdown()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
