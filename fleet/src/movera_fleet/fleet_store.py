"""Filo kalici verisi (stdlib sqlite3). ROS bagimsiz.

FleetCore'a opsiyonel enjekte edilir. Core her dis cagrinin sonunda degisenleri tek
transaction'da `commit(batch)` ile yazar; acilista `load()` ile geri yukler.

Sema surumu `PRAGMA user_version` ile tutulur; MIGRATIONS sirali SQL listesidir, yeni surum
sona eklenir (eski adimlar degistirilmez).

Satir duzeni: sorgulanan alanlar (durum, external_ref, konum...) indeksli sutun, kaydin
tamami `data` JSON sutununda. Boylece dataclass'a alan eklemek migration gerektirmez.
"""

import json
import os
import sqlite3
import threading
import uuid

MIGRATIONS = [
    # v1
    """
    CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE tasks (
        id TEXT PRIMARY KEY, num INTEGER NOT NULL, kind TEXT NOT NULL, state TEXT NOT NULL,
        external_ref TEXT UNIQUE, robot TEXT, created REAL, finished REAL,
        data TEXT NOT NULL, updated REAL);
    CREATE INDEX tasks_state ON tasks(state);
    CREATE INDEX tasks_num ON tasks(num);
    CREATE TABLE pallets (id TEXT PRIMARY KEY, location TEXT NOT NULL, data TEXT NOT NULL,
                          updated REAL);
    CREATE INDEX pallets_location ON pallets(location);
    CREATE TABLE alarms (id INTEGER PRIMARY KEY, kind TEXT NOT NULL, resolved REAL,
                         data TEXT NOT NULL);
    CREATE TABLE idempotency (key TEXT NOT NULL, principal TEXT NOT NULL,
                              request_hash TEXT NOT NULL, status INTEGER NOT NULL,
                              response TEXT NOT NULL, created REAL NOT NULL,
                              PRIMARY KEY (principal, key));
    CREATE TABLE log (seq INTEGER PRIMARY KEY AUTOINCREMENT, t REAL, level TEXT, robot TEXT,
                      text TEXT);
    CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL,
                         type TEXT NOT NULL, occurred_at REAL NOT NULL, payload TEXT NOT NULL);
    CREATE INDEX events_type ON events(type);
    CREATE TABLE outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, event_seq INTEGER NOT NULL,
                         subscriber TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                         attempts INTEGER NOT NULL DEFAULT 0, next_attempt_at REAL NOT NULL DEFAULT 0,
                         last_error TEXT, sent_at REAL);
    CREATE INDEX outbox_sub ON outbox(subscriber, status, event_seq);
    """,
    # v2: operator paneli oturumlari (token'in SHA-256 ozeti)
    """
    CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, user TEXT NOT NULL, role TEXT NOT NULL,
                           created REAL NOT NULL, last_seen REAL NOT NULL, expires REAL NOT NULL);
    CREATE INDEX sessions_expires ON sessions(expires);
    """,
]
SCHEMA_VERSION = len(MIGRATIONS)

LOG_KEEP = 20000
FINISHED_TASKS_LOADED = 200


def _j(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


class StoreError(RuntimeError):
    pass


class FleetStore:

    def __init__(self, path, subscribers=()):
        """path: dosya yolu ya da ':memory:'. subscribers: her olay icin outbox satiri
        acilacak abone adlari (webhook/mqtt), bkz. events.py."""
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        # Ayni baglanti hem ROS hem HTTP is parcaciklarindan (servis kilidi altinda) kullanilir
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.subscribers = list(subscribers)
        self._commits = 0
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA synchronous=NORMAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
            self.conn.execute("PRAGMA busy_timeout=5000")
            self.migrate()

    # ------------------------------------------------------------------ sema
    @property
    def version(self):
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self):
        v = self.version
        if v > SCHEMA_VERSION:
            raise StoreError(f"veritabani semasi ({v}) bu surumden yeni ({SCHEMA_VERSION}); "
                             "yazilimi guncelleyin")
        for i in range(v, SCHEMA_VERSION):
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                # executescript kendi COMMIT'ini yapar; transaction icinde tek tek calistir
                for stmt in (s.strip() for s in MIGRATIONS[i].split(";")):
                    if stmt:
                        self.conn.execute(stmt)
                self.conn.execute(f"PRAGMA user_version={i + 1}")
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise

    def integrity_ok(self):
        try:
            return self.conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        except sqlite3.DatabaseError:
            return False

    # ------------------------------------------------------------------ okuma
    def get_meta(self, key, default=None):
        row = self.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def is_empty(self):
        return self.get_meta("initialized") is None

    def load(self):
        """Core'un geri yuklemesi icin: meta, acik gorevler + son bitenler, paletler, alarmlar."""
        with self.lock:
            meta = {r["key"]: json.loads(r["value"]) for r in self.conn.execute("SELECT * FROM meta")}
            open_rows = self.conn.execute(
                "SELECT data FROM tasks WHERE state IN ('queued','assigned','running','cancelling') "
                "ORDER BY num").fetchall()
            done_rows = self.conn.execute(
                "SELECT data FROM (SELECT data, num FROM tasks WHERE state IN "
                "('done','failed','cancelled') ORDER BY num DESC LIMIT ?) ORDER BY num",
                (FINISHED_TASKS_LOADED,)).fetchall()
            tasks = [json.loads(r[0]) for r in done_rows + open_rows]
            tasks.sort(key=lambda t: int(t["id"][1:]) if t["id"][1:].isdigit() else 0)
            pallets = [json.loads(r[0]) for r in self.conn.execute("SELECT data FROM pallets")]
            alarms = [json.loads(r[0]) for r in self.conn.execute(
                "SELECT data FROM alarms ORDER BY id DESC LIMIT 500")][::-1]
            log = [dict(r) for r in self.conn.execute(
                "SELECT t, level, robot, text FROM log ORDER BY seq DESC LIMIT 80")][::-1]
        return {"meta": meta, "tasks": tasks, "pallets": pallets, "alarms": alarms, "log": log}

    def get_task(self, task_id):
        row = self.conn.execute("SELECT data FROM tasks WHERE id=?", (task_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def task_by_ref(self, external_ref):
        row = self.conn.execute("SELECT data FROM tasks WHERE external_ref=?", (external_ref,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_tasks(self, state=None, external_ref=None, limit=100, before_num=None, kind="transport"):
        q, args = "SELECT data FROM tasks WHERE kind=?", [kind]
        if state:
            q += " AND state=?"
            args.append(state)
        if external_ref:
            q += " AND external_ref=?"
            args.append(external_ref)
        if before_num:
            q += " AND num<?"
            args.append(before_num)
        q += " ORDER BY num DESC LIMIT ?"
        args.append(limit)
        return [json.loads(r[0]) for r in self.conn.execute(q, args)]

    def events_after(self, after_seq=0, limit=200, type_=None):
        q, args = "SELECT * FROM events WHERE seq>?", [after_seq]
        if type_:
            q += " AND type=?"
            args.append(type_)
        q += " ORDER BY seq LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self.conn.execute(q, args)]

    def events_for_order(self, order_id):
        with self.lock:
            return [dict(r) for r in self.conn.execute(
                "SELECT * FROM events WHERE json_extract(payload, '$.data.order_id') = ? ORDER BY seq",
                (order_id,))]

    def tasks_updated_since(self, since):
        with self.lock:
            return [json.loads(r[0]) for r in self.conn.execute(
                "SELECT data FROM tasks WHERE updated >= ?", (since,))]

    def last_event_seq(self):
        return self.conn.execute("SELECT COALESCE(MAX(seq), 0) FROM events").fetchone()[0]

    # ------------------------------------------------------------------ yazma
    def commit(self, batch):
        """Tek transaction. batch: tasks/pallets/alarms (dict listeleri), meta (dict),
        log (dict listesi), events (core alan olaylari), idempotency (dict listesi)."""
        now = batch.get("now", 0.0)
        with self.lock:
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                for t in batch.get("tasks", ()):
                    num = int(t["id"][1:]) if t["id"][1:].isdigit() else 0
                    self.conn.execute(
                        "INSERT INTO tasks(id,num,kind,state,external_ref,robot,created,finished,data,updated) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state, "
                        "external_ref=excluded.external_ref, robot=excluded.robot, "
                        "finished=excluded.finished, data=excluded.data, updated=excluded.updated",
                        (t["id"], num, t["kind"], t["state"], t.get("external_ref"), t.get("robot"),
                         t.get("created"), t.get("finished"), _j(t), now))
                for p in batch.get("pallets", ()):
                    self.conn.execute(
                        "INSERT INTO pallets(id,location,data,updated) VALUES(?,?,?,?) "
                        "ON CONFLICT(id) DO UPDATE SET location=excluded.location, data=excluded.data, "
                        "updated=excluded.updated", (p["id"], p["location"], _j(p), now))
                for a in batch.get("alarms", ()):
                    self.conn.execute(
                        "INSERT INTO alarms(id,kind,resolved,data) VALUES(?,?,?,?) "
                        "ON CONFLICT(id) DO UPDATE SET resolved=excluded.resolved, data=excluded.data",
                        (a["id"], a["kind"], a.get("resolved"), _j(a)))
                for k, v in batch.get("meta", {}).items():
                    self.conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) "
                                      "DO UPDATE SET value=excluded.value", (k, _j(v)))
                for e in batch.get("log", ()):
                    self.conn.execute("INSERT INTO log(t,level,robot,text) VALUES(?,?,?,?)",
                                      (e.get("t"), e.get("level"), e.get("robot"), e.get("text")))
                for ev in batch.get("events", ()):
                    cur = self.conn.execute(
                        "INSERT INTO events(id,type,occurred_at,payload) VALUES(?,?,?,?)",
                        (ev.get("id") or f"evt_{uuid.uuid4().hex}", ev["type"], ev["occurred_at"], _j(ev)))
                    for sub in self.subscribers:
                        self.conn.execute("INSERT INTO outbox(event_seq,subscriber,next_attempt_at) "
                                          "VALUES(?,?,0)", (cur.lastrowid, sub))
                for i in batch.get("idempotency", ()):
                    self.conn.execute(
                        "INSERT OR REPLACE INTO idempotency(key,principal,request_hash,status,response,created) "
                        "VALUES(?,?,?,?,?,?)", (i["key"], i["principal"], i["request_hash"], i["status"],
                                                _j(i["response"]), i["created"]))
                self.conn.execute("COMMIT")
            except Exception:
                self.conn.execute("ROLLBACK")
                raise
            self._commits += 1
            if self._commits % 500 == 0:
                self.prune()

    def prune(self, idempotency_ttl=7 * 86400, now=None):
        with self.lock:
            self.conn.execute("DELETE FROM log WHERE seq <= (SELECT MAX(seq) FROM log) - ?", (LOG_KEEP,))
            if now is not None:
                self.conn.execute("DELETE FROM idempotency WHERE created < ?", (now - idempotency_ttl,))

    # ------------------------------------------------------------------ oturumlar
    def session_put(self, rec):
        with self.lock:
            self.conn.execute("DELETE FROM sessions WHERE expires < ?", (rec["created"],))
            self.conn.execute("INSERT OR REPLACE INTO sessions(token_hash,user,role,created,last_seen,expires) "
                              "VALUES(:token_hash,:user,:role,:created,:last_seen,:expires)", rec)

    def session_get(self, token_hash):
        with self.lock:
            row = self.conn.execute("SELECT * FROM sessions WHERE token_hash=?", (token_hash,)).fetchone()
        return dict(row) if row else None

    def session_touch(self, token_hash, now):
        with self.lock:
            self.conn.execute("UPDATE sessions SET last_seen=? WHERE token_hash=?", (now, token_hash))

    def session_delete(self, token_hash):
        with self.lock:
            self.conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def session_delete_user(self, user):
        with self.lock:
            self.conn.execute("DELETE FROM sessions WHERE user=?", (user,))

    # ------------------------------------------------------------------ idempotency
    def get_idempotency(self, principal, key):
        row = self.conn.execute("SELECT * FROM idempotency WHERE principal=? AND key=?",
                                (principal, key)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["response"] = json.loads(d["response"])
        return d

    def close(self):
        with self.lock:
            self.conn.close()
