"""Filo API istemcisi: siparisleri REST API v2 uzerinden verir ve bitene kadar izler.

ROS'a bagli degildir (sadece standart kutuphane + PyYAML); ERP/WMS'in yapacagini yapar:

  ros2 run movera_fleet_bridge order_client --url http://127.0.0.1:8091 \\
      --key-file ~/.config/movera/demo_key --orders mixed_site_fleet.yaml --out fleet_result.yaml

  1. /api/v2/healthz ve /api/v2/robots: beklenen robotlar baglanip bosa dusene kadar bekler
  2. expect_rejected: her siparisin beklenen kodla (ornek LOAD_TYPE_UNSUPPORTED) reddedildigini dogrular
  3. orders: siparisleri gonderir (POST /api/v2/orders, Idempotency-Key = external_ref)
  4. GET /api/v2/orders/{id}: hepsi bitene (done | failed | cancelled) ya da zaman asimina kadar izler
  5. sonucu yaml'a yazar, son satir: FLEET_DEMO_DONE <basarili>/<toplam>
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

import yaml

FINAL = ("done", "failed", "cancelled")


class Api:

    def __init__(self, url, key, timeout=10.0):
        self.base = url.rstrip("/") + "/api/v2"
        self.key = key
        self.timeout = timeout

    def call(self, method, path, body=None, headers=None):
        """(durum kodu, JSON govde). Ag hatasinda (0, {"error": ...})."""
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.key}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except (urllib.error.URLError, OSError, ValueError) as e:
            return 0, {"error": {"code": "API_UNAVAILABLE", "message": str(e)}}


def order_body(o):
    return {k: o[k] for k in ("external_ref", "pick", "drop", "robot", "priority", "pallet") if k in o}


def error_code(body):
    return (body.get("error") or {}).get("code")


def robots_ready(items, names):
    """Beklenen robotlarin hepsi bagli ve gorev alabilir mi?"""
    by = {r["name"]: r for r in items}
    return all(n in by and by[n]["state"] in ("idle", "charging") for n in names)


def summarize(orders, rejections):
    """orders: [{ref, id, state, robot, ...}], rejections: [{ref, expected, got}] -> ozet sozlugu."""
    done = sum(1 for o in orders if o.get("state") == "done")
    rej_ok = sum(1 for r in rejections if r["expected"] == r["got"])
    return {"orders": len(orders), "done": done, "rejections": len(rejections), "rejections_ok": rej_ok,
            "ok": done == len(orders) and rej_ok == len(rejections),
            "robots": sorted({o["robot"] for o in orders if o.get("robot")})}


def run(api, plan, robots, out, timeout, poll=3.0, log=print):
    t0 = time.monotonic()
    deadline = t0 + timeout
    log("filo API'si ve robotlar bekleniyor")
    while time.monotonic() < deadline:
        code, body = api.call("GET", "/robots")
        if code == 200 and robots_ready(body.get("items", []), robots):
            break
        time.sleep(poll)
    else:
        log("robotlar zamaninda hazir olmadi")
    rejections = []
    for o in plan.get("expect_rejected") or []:
        code, body = api.call("POST", "/orders", order_body(o))
        got = error_code(body) if code >= 400 else "ACCEPTED"
        rejections.append({"ref": o["external_ref"], "expected": o["code"], "got": got, "status": code,
                           "message": (body.get("error") or {}).get("message", "")})
        log(f"{o['external_ref']}: beklenen ret {o['code']}, gelen {got} ({code})")
    orders = []
    for o in plan.get("orders") or []:
        code, body = api.call("POST", "/orders", order_body(o), {"Idempotency-Key": o["external_ref"]})
        entry = {"ref": o["external_ref"], "pick": o["pick"], "drop": o["drop"], "id": body.get("id"),
                 "state": body.get("state") if code in (200, 201) else "rejected",
                 "robot": None, "accepted_s": round(time.monotonic() - t0, 1), "finished_s": None,
                 "message": body.get("message") or (body.get("error") or {}).get("message", "")}
        orders.append(entry)
        log(f"{entry['ref']} ({o['pick']} -> {o['drop']}): {code} {entry['id'] or error_code(body)}")
    while time.monotonic() < deadline and any(o["id"] and o["state"] not in FINAL for o in orders):
        time.sleep(poll)
        for o in orders:
            if not o["id"] or o["state"] in FINAL:
                continue
            code, body = api.call("GET", f"/orders/{o['id']}")
            if code != 200:
                continue
            if body.get("robot") and o["robot"] != body["robot"]:
                log(f"{o['ref']} -> {body['robot']}")
            o["robot"] = body.get("robot") or o["robot"]
            if body.get("state") != o["state"]:
                o["state"] = body.get("state")
                if o["state"] in FINAL:
                    o["finished_s"] = round(time.monotonic() - t0, 1)
                    o["message"] = body.get("message", "")
                    o["failure_code"] = body.get("failure_code")
                    log(f"{o['ref']}: {o['state']} ({o['robot']}, {o['finished_s']} s) {o['message']}")
    s = summarize(orders, rejections)
    result = {**s, "wall_time_s": round(time.monotonic() - t0, 1), "order_list": orders,
              "rejection_list": rejections}
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w") as f:
            yaml.safe_dump(result, f, sort_keys=False, allow_unicode=True)
    log(f"FLEET_DEMO_DONE {s['done']}/{s['orders']} (ret dogrulamasi {s['rejections_ok']}/{s['rejections']})")
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--url", default="http://127.0.0.1:8091")
    ap.add_argument("--key-file", required=True, help="API anahtari (erp ya da ustu rol)")
    ap.add_argument("--orders", required=True, help="robots, expect_rejected, orders bolumlu yaml")
    ap.add_argument("--out", default="")
    ap.add_argument("--timeout", type=float, default=1800.0, help="duvar saati (s)")
    ap.add_argument("--delay", type=float, default=0.0, help="baslamadan once bekle (s)")
    # ros2 run / launch'in ekledigi --ros-args ve sonrasini yok say
    args, _ = ap.parse_known_args(argv)
    with open(os.path.expanduser(args.key_file)) as f:
        key = f.read().strip()
    with open(args.orders) as f:
        plan = yaml.safe_load(f)
    time.sleep(args.delay)
    res = run(Api(args.url, key), plan, list(plan.get("robots") or {}), args.out, args.timeout,
              log=lambda m: print(f"[order_client] {m}", flush=True))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
