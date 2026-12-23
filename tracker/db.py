"""SQLite storage. One shared connection guarded by a lock."""
import json
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, pw TEXT NOT NULL,
  level TEXT NOT NULL CHECK(level IN ('admin','manager')));
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS plans(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL, w INTEGER NOT NULL, h INTEGER NOT NULL);
-- Points are fractions (0..1) of the plan image, so replacing the image keeps every area.
-- Area and staff numbers are never used twice (AUTOINCREMENT), because old records still point to them.
CREATE TABLE IF NOT EXISTS zones(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  name TEXT NOT NULL, points TEXT NOT NULL,
  private INTEGER NOT NULL DEFAULT 0,      -- never record who is here
  alert_after REAL NOT NULL DEFAULT 2,     -- seconds of certainty needed before alerting
  shape_changed REAL NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS gateways(
  id TEXT PRIMARY KEY, name TEXT NOT NULL,
  plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE, x REAL NOT NULL, y REAL NOT NULL);
CREATE TABLE IF NOT EXISTS roles(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, color TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rules(
  role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  zone_id INTEGER NOT NULL REFERENCES zones(id) ON DELETE CASCADE,
  mode TEXT NOT NULL CHECK(mode IN ('allow','limit','deny')), minutes REAL NOT NULL DEFAULT 3,
  PRIMARY KEY(role_id, zone_id));
CREATE TABLE IF NOT EXISTS staff(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, role_id INTEGER NOT NULL REFERENCES roles(id),
  badge TEXT UNIQUE,
  shift_start TEXT NOT NULL DEFAULT '09:00', shift_end TEXT NOT NULL DEFAULT '18:00',
  days TEXT NOT NULL DEFAULT '1234567',    -- 1 = Monday
  notice_date TEXT);                       -- tracking stays off until written notice is recorded
CREATE TABLE IF NOT EXISTS fingerprints(
  id INTEGER PRIMARY KEY, zone_id INTEGER NOT NULL REFERENCES zones(id) ON DELETE CASCADE,
  ts REAL NOT NULL, vec TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS visits(
  id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
  zone_id INTEGER, zone_name TEXT NOT NULL, workday TEXT NOT NULL, started REAL NOT NULL, ended REAL NOT NULL);
CREATE INDEX IF NOT EXISTS visits_time ON visits(started, ended);
CREATE TABLE IF NOT EXISTS violations(
  id INTEGER PRIMARY KEY, staff_id INTEGER, staff_name TEXT NOT NULL, role_name TEXT NOT NULL,
  zone_id INTEGER, zone_name TEXT NOT NULL, reason TEXT NOT NULL,
  started REAL NOT NULL, alerted REAL NOT NULL, last_seen REAL NOT NULL, ended REAL,
  ack_by TEXT, ack_at REAL, outcome TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS violations_time ON violations(started);
CREATE INDEX IF NOT EXISTS violations_open ON violations(started) WHERE ack_at IS NULL;
-- "Allow for 30 minutes": no alert for this person in this area until the time is over.
CREATE TABLE IF NOT EXISTS passes(
  id INTEGER PRIMARY KEY, staff_id INTEGER NOT NULL REFERENCES staff(id) ON DELETE CASCADE,
  zone_id INTEGER NOT NULL REFERENCES zones(id) ON DELETE CASCADE,
  violation_id INTEGER NOT NULL,           -- the alert it answered
  given_by TEXT NOT NULL, until REAL NOT NULL);
CREATE TABLE IF NOT EXISTS health(
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL,
  ref TEXT NOT NULL,                       -- gateway, staff number or, for "tracking off", how many people were on duty
  label TEXT NOT NULL, started REAL NOT NULL, ended REAL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL);
"""

DEFAULTS = {
    "site_name": "Resort restaurant",
    "keep_location_days": 30,
    "keep_violation_days": 180,
    "gateway_offline_s": 60,
    "badge_missing_s": 300,
    "phone_alert_url": "",
    "phone_alert_names": False,
}


class DB:
    def __init__(self, path):
        self.lock = threading.RLock()
        self.con = sqlite3.connect(path, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA foreign_keys=ON")
        self.con.execute("PRAGMA secure_delete=ON")
        if path != ":memory:":
            self.con.execute("PRAGMA journal_mode=WAL")
        self.con.executescript(SCHEMA)
        self.con.commit()

    def all(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.con.execute(sql, args)]

    def one(self, sql, *args):
        with self.lock:
            r = self.con.execute(sql, args).fetchone()
            return dict(r) if r else None

    def run(self, sql, *args):
        with self.lock, self.con:
            return self.con.execute(sql, args).lastrowid

    def tx(self):
        """`with db.tx():` groups several writes; rolls all of them back on error."""
        return _Tx(self)

    def settings(self):
        out = dict(DEFAULTS)
        for r in self.all("SELECT key,value FROM settings"):
            if r["key"] in out:
                out[r["key"]] = json.loads(r["value"])
        return out

    def get(self, key):
        r = self.one("SELECT value FROM settings WHERE key=?", key)
        return json.loads(r["value"]) if r else None

    def put(self, key, value):
        self.run("INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 key, json.dumps(value))

    def log(self, who, what):
        self.run("INSERT INTO audit(ts,who,what) VALUES(?,?,?)", time.time(), who, what)

    def purge(self, now):
        """Delete records older than the retention limits."""
        s = self.settings()
        loc, vio = now - s["keep_location_days"] * 86400, now - s["keep_violation_days"] * 86400
        with self.tx() as c:
            c.execute("DELETE FROM visits WHERE ended<?", (loc,))
            c.execute("DELETE FROM violations WHERE last_seen<? AND ended IS NOT NULL", (vio,))
            c.execute("DELETE FROM passes WHERE until<?", (vio,))
            c.execute("DELETE FROM health WHERE ended<?", (vio,))
            c.execute("DELETE FROM audit WHERE ts<?", (now - 365 * 86400,))
            c.execute("DELETE FROM sessions WHERE expires<?", (now,))


class _Tx:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.lock.acquire()
        return self.db.con

    def __exit__(self, exc, *_):
        try:
            self.db.con.rollback() if exc else self.db.con.commit()
        finally:
            self.db.lock.release()
