#!/usr/bin/env python3
"""Mock ERP: filo API v2'ye siparis gonderir, webhook alir, kendi stok defterini tutar ve
filonun palet konumlariyla karsilastirir (mutabakat). Sadece stdlib.

Kutuphane olarak (uctan uca test: src/yektemak_fleet/test/test_erp_e2e.py):

    erp = MockErp("http://127.0.0.1:8091/api/v2", api_key, webhook_secret)
    erp.sync_initial()                       # baslangic stogu + son olay seq
    erp.create_order("FAC-IN-01", "FAC-ST-03", "SO-1")
    status = erp.receive_webhook(headers, body)   # webhook alicisi
    erp.reconcile()                          # [] ise ERP stogu == filo palet konumlari

Komut satiri (canli filo ile, ornek docs/PHASE6_ERP.md):

    MOCK_ERP_KEY=<erp anahtari> MOCK_ERP_SECRET=<webhook secret> \
      python3 fleet/scripts/mock_erp.py --api http://127.0.0.1:8091/api/v2 --webhook-port 8099 --orders 20

Webhook ayari (fleet tarafi, ~/.config/yektemak/webhooks.yaml):
    webhooks: [{name: mock-erp, url: http://127.0.0.1:8099/hook, secret_env: MOCK_ERP_SECRET}]
"""

import argparse
import hashlib
import hmac
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOLERANCE = 300


def verify(secret, timestamp, signature, body, now=None):
    """X-Yektemak-Signature dogrulamasi (ERP tarafinda yazilacak kodun ornegi)."""
    try:
        ts = int(timestamp)
    except (TypeError, ValueError):
        return False
    if abs((time.time() if now is None else now) - ts) > TOLERANCE:
        return False
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest("sha256=" + mac, signature or "")


def loc_key(ref):
    """Filo konum nesnesi -> ERP'nin defter anahtari (ERP kodu, robot ya da bilinmiyor)."""
    if not ref or ref.get("kind") == "unknown":
        return "unknown"
    if ref.get("kind") == "robot":
        return f"robot:{ref['robot']}"
    return ref.get("erp_location") or f"station:{ref['station']}"


class ApiError(Exception):
    def __init__(self, status, body):
        super().__init__(f"HTTP {status}: {body}")
        self.status, self.body = status, body


class MockErp:

    def __init__(self, api, api_key, secret, clock=time.time, timeout=5.0, log=None):
        self.api = api.rstrip("/")
        self.api_key, self.secret = api_key, secret
        self.clock, self.timeout = clock, timeout
        self.log = log or (lambda *_: None)
        self.down = False                  # webhook kesintisi benzetimi (503)
        self.lock = threading.RLock()
        self.stock = {}                    # palet -> defter anahtari (ERP lokasyon kodu vb.)
        self.pallet_seq = {}               # palet -> son uygulanan olay seq (sira korumasi)
        self.orders = {}                   # external_ref -> {"id", "state", "failure_code"}
        self.seen = set()                  # olay id'leri (en az bir kez teslim -> tekillestir)
        self.applied_upto = 0              # kesintisiz uygulanan son seq
        self.stats = {"webhooks": 0, "duplicates": 0, "rejected_sig": 0, "pulled": 0,
                      "gap_fills": 0, "refused_503": 0, "order_rejections": 0}

    # ------------------------------------------------------------------ HTTP istemci
    def call(self, method, path, body=None, headers=None, retries=3):
        h = {"Authorization": f"Bearer {self.api_key}", **(headers or {})}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        for attempt in range(retries):
            req = urllib.request.Request(self.api + path, data=data, headers=h, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    text = r.read()
                    return r.status, (json.loads(text) if text else None), dict(r.headers)
            except urllib.error.HTTPError as e:
                text = e.read()
                return e.code, (json.loads(text) if text else None), dict(e.headers)
            except (urllib.error.URLError, ConnectionError, OSError):
                if attempt == retries - 1:
                    raise
                time.sleep(0.2 * (attempt + 1))   # ayni Idempotency-Key ile tekrar

    def get(self, path):
        s, b, _ = self.call("GET", path)
        if s != 200:
            raise ApiError(s, b)
        return b

    # ------------------------------------------------------------------ stok
    def sync_initial(self):
        """Ilk kurulum: filodaki stogu ERP defterine al, olay akisini buradan izle."""
        with self.lock:
            self.applied_upto = self.get("/events?after_seq=0&limit=1")["last_seq"]
            for p in self.get("/pallets")["items"]:
                self.stock[p["id"]] = loc_key(p["location"])
                self.pallet_seq[p["id"]] = self.applied_upto

    def apply(self, e):
        """Bir olayi deftere uygula (tekrar ve sira disi gelisler guvenli)."""
        with self.lock:
            if e["id"] in self.seen:
                self.stats["duplicates"] += 1
                return False
            self.seen.add(e["id"])
            d = e["data"]
            if e["type"] == "pallet.moved":
                pid = d["pallet"]["id"]
                if e["seq"] > self.pallet_seq.get(pid, 0):
                    self.stock[pid] = loc_key(d["to"])
                    self.pallet_seq[pid] = e["seq"]
            elif e["type"].startswith("order.") and d.get("external_ref"):
                o = self.orders.setdefault(d["external_ref"], {"id": d["order_id"]})
                if e["seq"] >= o.get("seq", 0):
                    o.update(state=d["state"], failure_code=d.get("failure_code"), seq=e["seq"])
            if e["seq"] == self.applied_upto + 1:
                self.applied_upto = e["seq"]
            return True

    def catch_up(self):
        """Webhook boslugu (dead olay, kesinti): GET /events ile tamamla."""
        n = 0
        while True:
            items = self.get(f"/events?after_seq={self.applied_upto}&limit=500")["items"]
            if not items:
                return n
            for e in items:
                if self.apply(e):
                    n += 1
                    self.stats["pulled"] += 1
                with self.lock:
                    self.applied_upto = max(self.applied_upto, e["seq"])

    # ------------------------------------------------------------------ webhook alicisi
    def receive_webhook(self, headers, body):
        """HTTP durum kodu doner. 503: kesinti benzetimi, 401: imza gecersiz."""
        if self.down:
            self.stats["refused_503"] += 1
            return 503
        get = {k.lower(): v for k, v in headers.items()}.get
        if not verify(self.secret, get("x-yektemak-timestamp"), get("x-yektemak-signature"), body,
                      now=self.clock()):
            self.stats["rejected_sig"] += 1
            return 401
        e = json.loads(body)
        self.stats["webhooks"] += 1
        if e["seq"] > self.applied_upto + 1 and e["id"] not in self.seen:
            # Arada kayip olay var: once cek (dead atlandiysa ya da sira disi)
            try:
                self.stats["gap_fills"] += 1
                self.catch_up()
            except Exception as ex:   # noqa: BLE001 (API erisilemezse sira korumasi yeter)
                self.log(f"bosluk doldurulamadi: {ex}")
        self.apply(e)
        return 200

    # ------------------------------------------------------------------ siparisler
    def create_order(self, pick, drop, ref, idem_key=None, priority=5, deadline=None, pallet=None):
        body = {"external_ref": ref, "pick_location": pick, "drop_location": drop, "priority": priority}
        if deadline:
            body["deadline"] = deadline
        if pallet:
            body["pallet"] = pallet
        s, b, h = self.call("POST", "/orders", body,
                            {"Idempotency-Key": idem_key or f"erp-{uuid.uuid4().hex[:16]}"})
        if s in (200, 201):
            with self.lock:
                o = self.orders.setdefault(ref, {"id": b["id"]})
                o.setdefault("state", b["state"])
        else:
            self.stats["order_rejections"] += 1
        return s, b, h

    def cancel(self, order_id):
        return self.call("DELETE", f"/orders/{order_id}")[:2]

    def open_orders(self):
        return {r: o for r, o in self.orders.items() if o.get("state") in
                ("queued", "assigned", "running", "cancelling")}

    def plan(self, rng, codes):
        """Defterden bir hareket sec: dolu ERP lokasyonundan bos olana (acik siparisleri dusun)."""
        with self.lock:
            here = {k: p for p, k in self.stock.items()}
            busy = set()
            for o in self.open_orders().values():
                busy.update(o.get("busy", ()))
            full = [c for c in codes if c in here and c not in busy]
            free = [c for c in codes if c not in here and c not in busy]
        if not full or not free:
            return None
        return rng.choice(full), rng.choice(free)

    # ------------------------------------------------------------------ mutabakat
    def reconcile(self):
        """ERP defteri ile filo palet konumlari arasindaki farklar ([] = birebir esit)."""
        fleet = {p["id"]: loc_key(p["location"]) for p in self.get("/pallets")["items"]}
        with self.lock:
            ids = set(fleet) | set(self.stock)
            return sorted((pid, self.stock.get(pid), fleet.get(pid)) for pid in ids
                          if self.stock.get(pid) != fleet.get(pid))


# ---------------------------------------------------------------------- komut satiri
def serve_webhooks(erp, port):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):   # noqa: N802
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            code = erp.receive_webhook(dict(self.headers), body)
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    ap = argparse.ArgumentParser(description="Mock ERP (filo API v2 istemcisi + webhook alicisi)")
    ap.add_argument("--api", default="http://127.0.0.1:8091/api/v2")
    ap.add_argument("--key", default=os.environ.get("MOCK_ERP_KEY"), help="erp rollu API anahtari")
    ap.add_argument("--secret", default=os.environ.get("MOCK_ERP_SECRET"), help="webhook HMAC anahtari")
    ap.add_argument("--webhook-port", type=int, default=8099)
    ap.add_argument("--orders", type=int, default=20)
    ap.add_argument("--max-open", type=int, default=3)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--timeout", type=float, default=900.0, help="en uzun calisma suresi (s)")
    a = ap.parse_args()
    if not a.key or not a.secret:
        sys.exit("--key/--secret (ya da MOCK_ERP_KEY/MOCK_ERP_SECRET) gerekli")
    erp = MockErp(a.api, a.key, a.secret, log=print)
    serve_webhooks(erp, a.webhook_port)
    erp.sync_initial()
    codes = [s["erp_location"] for s in erp.get("/stations")["items"] if s["erp_location"]]
    rng = random.Random(a.seed)
    created, t0 = 0, time.time()
    print(f"Mock ERP: {len(erp.stock)} palet, {len(codes)} lokasyon; webhook :{a.webhook_port}/hook")
    while time.time() - t0 < a.timeout and (created < a.orders or erp.open_orders()):
        erp.catch_up()       # webhook ayarli degilse de defter cekmeyle guncel kalir
        if created < a.orders and len(erp.open_orders()) < a.max_open:
            mv = erp.plan(rng, codes)
            if mv:
                ref = f"MOCK-{int(t0)}-{created + 1:04d}"
                s, b, _ = erp.create_order(*mv, ref)
                if s == 201:
                    created += 1
                    erp.orders[ref]["busy"] = mv
                    print(f"  {ref}: {mv[0]} -> {mv[1]} = {b['id']}")
                else:
                    print(f"  {ref}: red {s} {b['error']['code']}")
        time.sleep(1.0)
    erp.catch_up()
    diff = erp.reconcile()
    done = sum(o.get("state") == "done" for o in erp.orders.values())
    print(f"Siparis: {created} olusturuldu, {done} tamamlandi; istatistik: {erp.stats}")
    print("MUTABAKAT: " + ("ERP stogu == filo palet konumlari" if not diff else f"FARK {diff}"))
    sys.exit(0 if not diff else 1)


if __name__ == "__main__":
    main()
