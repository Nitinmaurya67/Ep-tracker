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
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL,      -- '' if there is no picture
  w INTEGER NOT NULL, h INTEGER NOT NULL,
  m_per_px REAL NOT NULL DEFAULT 0,        -- metres per pixel of the picture; 0: nobody knows yet
  scale_checked INTEGER NOT NULL DEFAULT 0);   -- 1: somebody measured it
-- Points are fractions (0..1) of the plan image, so replacing the image keeps every area.
-- Area and staff numbers are never used twice (AUTOINCREMENT), because old records still point to them.
CREATE TABLE IF NOT EXISTS zones(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  name TEXT NOT NULL, points TEXT NOT NULL,
  private INTEGER NOT NULL DEFAULT 0,      -- never record who is here
  open INTEGER NOT NULL DEFAULT 0,         -- 1: no wall between it and the areas around it
  alert TEXT NOT NULL DEFAULT 'normal');   -- how sure to be before an alert: quick, normal or careful
-- A gateway is a place on the plan (in the lab: an anchor; its one gateway is a piece of equipment). Its hardware (MAC) can come later or be replaced without losing what was taught.
CREATE TABLE IF NOT EXISTS gateways(
  id TEXT PRIMARY KEY, name TEXT NOT NULL,
  plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE, x REAL NOT NULL, y REAL NOT NULL,
  mac TEXT, height REAL NOT NULL DEFAULT 2.8,
  at_1m REAL, loss REAL,                   -- its own signal formula, if somebody measured it
  moved REAL NOT NULL DEFAULT 0);          -- signals taught before this moment no longer count for it
-- What the gateways are plugged into, and the lines in between.
CREATE TABLE IF NOT EXISTS equipment(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('switch','power','pc','gateway')), name TEXT NOT NULL, x REAL NOT NULL, y REAL NOT NULL,
  address TEXT);                           -- the lab: number (EUI) of the one LoRaWAN gateway
CREATE TABLE IF NOT EXISTS cables(
  id INTEGER PRIMARY KEY AUTOINCREMENT, plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('poe','power')), name TEXT NOT NULL DEFAULT '',
  points TEXT NOT NULL,                    -- corners from one end to the other
  from_ref TEXT, to_ref TEXT);             -- 'gateway:<id>' or 'equipment:<id>'; NULL: that end is loose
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
  notice_date TEXT,                        -- tracking stays off until written notice is recorded
  kind TEXT NOT NULL DEFAULT 'person');    -- 'item': a trolley or toolbox, which needs neither shift nor notice
-- Teaching: somebody stood here for ten seconds. vec: {gateway id: average signal, or -100 if it heard nothing}
CREATE TABLE IF NOT EXISTS spots(
  id INTEGER PRIMARY KEY, plan_id INTEGER NOT NULL REFERENCES plans(id) ON DELETE CASCADE,
  x REAL NOT NULL, y REAL NOT NULL, ts REAL NOT NULL, vec TEXT NOT NULL);
-- What learn.py found out from everyday signals: averages per gateway and part of the plan, and how the last rounds went.
CREATE TABLE IF NOT EXISTS learned(plan_id INTEGER PRIMARY KEY REFERENCES plans(id) ON DELETE CASCADE, data TEXT NOT NULL);
-- Tape measure: signal of one badge at a known distance from one gateway.
CREATE TABLE IF NOT EXISTS distances(
  id INTEGER PRIMARY KEY, gateway_id TEXT NOT NULL REFERENCES gateways(id) ON DELETE CASCADE,
  metres REAL NOT NULL, rssi REAL NOT NULL, turned INTEGER NOT NULL DEFAULT 0, ts REAL NOT NULL);
-- Walk tests: what somebody said against what the system showed. result: {zone name: [seconds, right, {shown instead: seconds}]}
CREATE TABLE IF NOT EXISTS tests(
  id INTEGER PRIMARY KEY, ts REAL NOT NULL, who TEXT NOT NULL, result TEXT NOT NULL);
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
-- Gateways that may send over MQTT, see mqtt.py. who: a digest of user name and password, or of the name if it has none.
CREATE TABLE IF NOT EXISTS senders(who TEXT PRIMARY KEY, name TEXT NOT NULL, ts REAL NOT NULL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL NOT NULL, who TEXT NOT NULL, what TEXT NOT NULL);
"""

DEFAULTS = {
    "site_name": "Resort restaurant",
    "keep_location_days": 30,
    "keep_violation_days": 180,
    "gateway_offline_s": 60,
    "badge_missing_s": 300,
    "badge_height": 1.2,
    "learn": True,              # get better by itself, see learn.py
    "report_every_s": 10,       # the lab: seconds between two reports of a badge that moves
    "report_still_s": 60,       # the lab: the same for a badge that lies still
    "anchor_power": 0,          # the lab: how strong the anchors send, in dBm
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
        self._upgrade()
        self.con.executescript(SCHEMA)
        self.con.commit()

    def _upgrade(self):
        """Bring a database from an earlier version up to date. The new tables come from SCHEMA.

        Areas used to be taught by walking, without noting where. Those samples (table fingerprints) stay but are not used.
        """
        def columns(table):
            return {r["name"] for r in self.con.execute(f"PRAGMA table_info({table})")}
        for table, add in {"plans": {"m_per_px": "REAL NOT NULL DEFAULT 0", "scale_checked": "INTEGER NOT NULL DEFAULT 0"},
                           "gateways": {"mac": "TEXT", "height": "REAL NOT NULL DEFAULT 2.8", "at_1m": "REAL", "loss": "REAL",
                                        "moved": "REAL NOT NULL DEFAULT 0"},
                           "zones": {"open": "INTEGER NOT NULL DEFAULT 0", "alert": "TEXT NOT NULL DEFAULT 'normal'"},
                           "staff": {"kind": "TEXT NOT NULL DEFAULT 'person'"}, "equipment": {"address": "TEXT"}}.items():
            have = columns(table)
            for name, kind in add.items():
                if have and name not in have:
                    self.con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
                    if name == "mac":               # the MAC address used to be the gateway's number
                        self.con.execute("UPDATE gateways SET mac=id")
                    if name == "open":              # a long alert delay used to stand for an open area
                        self.con.execute("UPDATE zones SET open=alert_after>=10")
        if columns("plans"):
            self.con.execute("UPDATE plans SET m_per_px=1.0/75 WHERE file='default-plan.webp' AND m_per_px=0")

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
