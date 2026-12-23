"""Web server: gateway intake, sign-in, API and live updates. Standard library only."""
import hashlib
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import ssl
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import parser, reports
from .engine import Engine
from .reports import OUTCOMES

WEB = Path(__file__).resolve().parent.parent / "web"
SESSION_S = 12 * 3600
IMAGE_TYPES = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpg", b"RIFF": "webp"}


class Problem(Exception):
    def __init__(self, text, code=400):
        super().__init__(text)
        self.code = code


def oops():
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "Something went wrong:", flush=True)
    traceback.print_exc()


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def check_pw(pw, stored):
    return hmac.compare_digest(hash_pw(pw, stored.split(":")[0]), stored)


# ---------- input checks ----------
def text(d, key, most=60, need=True):
    v = d.get(key)
    v = v.strip() if isinstance(v, str) else ""
    if need and not v:
        raise Problem(f"Enter a {key.replace('_', ' ')}.")
    if len(v) > most:
        raise Problem(f"The {key.replace('_', ' ')} is too long (at most {most} characters).")
    return v


def number(d, key, low, high):
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
        raise Problem(f"The {key.replace('_', ' ')} must be between {low} and {high}.")
    return v


def outline(d):
    pts = d.get("points")
    ok = isinstance(pts, list) and 3 <= len(pts) <= 60 and all(
        isinstance(p, list) and len(p) == 2 and all(isinstance(c, (int, float)) and 0 <= c <= 1 for c in p) for p in pts)
    if not ok:
        raise Problem("Draw the area with at least three corners, inside the plan.")
    return json.dumps(pts)


class App:
    def __init__(self, db, data_dir, demo=False, auto=False):
        self.db, self.dir, self.demo, self.auto = db, Path(data_dir), demo, auto      # auto: started by Windows
        (self.dir / "plans").mkdir(parents=True, exist_ok=True)
        if not db.get("intake_key"):
            db.put("intake_key", secrets.token_urlsafe(18))
        self.key = db.get("intake_key")
        self.outbox = queue.Queue(maxsize=200)
        self.engine = Engine(db, self.on_event)
        self.live, self.cond, self.running = None, threading.Condition(), True
        self.fails, self.phone_error, self.mqtt_status = {}, None, None

    # ---------- background work ----------
    def start(self):
        for f in (self._ticker, self._phone):
            threading.Thread(target=f, daemon=True).start()

    def _ticker(self):
        purge_at, due = 0, time.time()
        while self.running:
            now = time.time()
            try:
                self.engine.tick(now)
                if now >= purge_at:
                    self.db.purge(now)
                    purge_at = now + 3600
                snap = self.engine.snapshot(now)
                snap["phone_error"], snap["mqtt"], snap["auto"] = self.phone_error, self.mqtt_status, self.auto
                with self.cond:
                    self.live = json.dumps(snap)
                    self.cond.notify_all()
            except Exception:       # keep tracking; the dashboard warns when updates stop
                oops()
            due = max(due + 1, time.time())
            time.sleep(max(0, due - time.time()))

    def on_event(self, kind, data):
        conf = self.engine.conf
        if not conf["phone_alert_url"]:
            return
        if kind == "violation":
            who = f"{data['name']} ({data['role']})" if conf["phone_alert_names"] else f"Someone from {data['role']}"
            msg = {"title": f"{data['zone']}: {data['reason'].lower()}", "message": who, "priority": 4}
        elif kind == "off":
            m = round(data["seconds"] / 60)
            how_long = f"{m // 60} h {m % 60} min" if m >= 60 else f"{max(m, 1)} min"
            msg = {"title": "Tracking was off", "priority": 4,
                   "message": f"For {how_long}. Staff on duty in that time: {data['people']}. It is running again."}
            late = threading.Timer(45, self._queue, [msg])       # after a power cut the network needs a moment too
            late.daemon = True
            return late.start()
        else:
            what = data["label"] if data["kind"] == "gateway offline" or conf["phone_alert_names"] else "A staff badge"
            msg = {"title": data["kind"].capitalize(), "message": what, "priority": 3}
        self._queue(msg)

    def _queue(self, msg):
        try:
            self.outbox.put_nowait(msg)
        except queue.Full:
            pass

    def _phone(self):
        """Send alerts to an ntfy topic, e.g. http://192.168.1.10:8090/restaurant"""
        while self.running:
            msg = self.outbox.get()
            url = self.engine.conf["phone_alert_url"]
            if not url:
                continue
            base, topic = url.rstrip("/").rsplit("/", 1)
            req = urllib.request.Request(base + "/", json.dumps({"topic": topic, **msg}).encode(),
                                         {"Content-Type": "application/json"})
            for wait in (1, 4, 0):
                try:
                    urllib.request.urlopen(req, timeout=5).close()
                    self.phone_error = None
                    break
                except Exception as e:
                    self.phone_error = f"Phone alerts are not being delivered: {e}"
                    time.sleep(wait)

    def intake(self, gateway, body):
        gw = parser.norm_mac(gateway) or re.sub(r"[^a-z0-9_-]", "", gateway.lower())[:32]
        if not gw:
            raise Problem("Add the gateway's MAC address to the end of the address.")
        try:
            found = parser.parse(json.loads(body))
        except (ValueError, RecursionError):
            found = []
        if not found and body.strip() not in (b"", b"[]", b"{}"):
            self.engine.unread.append({"gateway": gw, "at": time.time(), "text": body[:600].decode("utf-8", "replace")})
        self.engine.heard(gw, found, time.time())

    # ---------- accounts ----------
    def user_for(self, token):
        if self.demo:
            return {"id": 0, "username": "demo", "level": "admin"}
        return self.db.one("SELECT u.id,u.username,u.level FROM sessions s JOIN users u ON u.id=s.user_id "
                           "WHERE s.token=? AND s.expires>?", _digest(token), time.time()) if token else None

    def login(self, d, ip):
        now = time.time()
        recent = [t for t in self.fails.get(ip, []) if now - t < 300]
        if len(recent) >= 8:
            raise Problem("Too many wrong passwords. Wait five minutes and try again.", 429)
        u = self.db.one("SELECT * FROM users WHERE username=?", str(d.get("username", "")).strip().lower())
        if not check_pw(str(d.get("password", "")), u["pw"] if u else "00" * 16 + ":x") or not u:
            self.fails[ip] = recent + [now]
            raise Problem("That username and password do not match.", 401)
        self.fails.pop(ip, None)
        token = secrets.token_urlsafe(32)
        self.db.run("INSERT INTO sessions VALUES(?,?,?)", _digest(token), u["id"], now + SESSION_S)
        return token

    def add_user(self, d, level):
        name, pw = text(d, "username", 40).lower(), str(d.get("password", ""))
        if len(pw) < 10:
            raise Problem("Use a password of at least 10 characters.")
        if self.db.one("SELECT 1 FROM users WHERE username=?", name):
            raise Problem("That username is already taken.")
        self.db.run("INSERT INTO users(username,pw,level) VALUES(?,?,?)", name, hash_pw(pw), level)
        return name


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


# ---------- API ----------
ROUTES = []


def route(method, pattern, level="manager"):
    def add(f):
        ROUTES.append((method, re.compile(pattern + r"\Z"), level, f))
        return f
    return add


def changed(app, user, what):
    app.db.log(user["username"], what)
    app.engine.reload()
    return {"ok": True}


def viewed(app, user, what):
    """Note who looked at personal data: once in ten minutes for the same thing."""
    if not app.db.one("SELECT 1 FROM audit WHERE who=? AND what=? AND ts>?", user["username"], what, time.time() - 600):
        app.db.log(user["username"], what)


def must(app, table, id_):
    row = app.db.one(f"SELECT * FROM {table} WHERE id=?", id_)     # table names are fixed in this file
    if not row:
        raise Problem("That item no longer exists. Reload the page.", 404)
    return row


@route("GET", "/api/config")
def config(app, user, q, d):
    e = app.engine
    with e.lock:
        out = {"plans": app.db.all("SELECT * FROM plans ORDER BY id"), "zones": list(e.zones.values()),
               "gateways": list(e.gateways.values()), "roles": list(e.roles.values()), "rules": list(e.rules.values()),
               "staff": sorted(e.staff.values(), key=lambda s: s["name"]), "stale": sorted(e.stale),
               "samples": {z: len(c[0]) for z, c in e.prints.items() if c}, "teach_seconds": {z: e.teach_seconds(z) for z in e.zones},
               "settings": e.conf, "taught": sorted(e.taught)}
    if user["level"] == "admin":
        out["users"] = app.db.all("SELECT id,username,level FROM users ORDER BY username")
        out["intake_path"] = f"/ingest/{app.key}/"
    else:
        out["settings"] = {k: v for k, v in e.conf.items() if k != "phone_alert_url"}
    return out


@route("GET", "/api/check")
def check(app, user, q, d):
    return app.engine.self_check()


def save_rules(c, zone_id, role_id, rules, by):
    """rules: {other id: {mode, minutes}}; `by` says whether the other id is a role or an area."""
    if not isinstance(rules, dict):
        raise Problem("Choose who may enter.")
    for other, r in rules.items():
        if not isinstance(r, dict) or r.get("mode") not in ("allow", "limit", "deny"):
            raise Problem("Choose allowed, short visits or not allowed for every role.")
        minutes = number(r, "minutes", 0.25, 480) if r["mode"] == "limit" else 3
        pair = (int(other), zone_id) if by == "role" else (role_id, int(other))
        c.execute("INSERT INTO rules VALUES(?,?,?,?) ON CONFLICT(role_id,zone_id) DO UPDATE SET "
                  "mode=excluded.mode,minutes=excluded.minutes", (*pair, r["mode"], minutes))


@route("POST", "/api/zones")
def add_zone(app, user, q, d):
    must(app, "plans", d.get("plan_id"))
    name, pts = text(d, "name"), outline(d)
    with app.db.tx() as c:
        zid = c.execute("INSERT INTO zones(plan_id,name,points,private,alert_after,shape_changed) VALUES(?,?,?,?,?,?)",
                        (d["plan_id"], name, pts, bool(d.get("private")), number(d, "alert_after", 0, 120), time.time())).lastrowid
        save_rules(c, zid, None, d.get("rules", {}), "role")
    return changed(app, user, f"Added area {name}") | {"id": zid}


@route("PUT", r"/api/zones/(\d+)")
def edit_zone(app, user, q, d, zid):
    old, name, pts = must(app, "zones", zid), text(d, "name"), outline(d)
    moved = time.time() if json.loads(pts) != json.loads(old["points"]) else old["shape_changed"]
    with app.db.tx() as c:
        c.execute("UPDATE zones SET name=?,points=?,private=?,alert_after=?,shape_changed=? WHERE id=?",
                  (name, pts, bool(d.get("private")), number(d, "alert_after", 0, 120), moved, zid))
        save_rules(c, int(zid), None, d.get("rules", {}), "role")
    return changed(app, user, f"Changed area {name}")


@route("DELETE", r"/api/zones/(\d+)")
def del_zone(app, user, q, d, zid):
    z = must(app, "zones", zid)
    app.db.run("DELETE FROM zones WHERE id=?", zid)
    return changed(app, user, f"Deleted area {z['name']}")


@route("PUT", r"/api/gateways/([a-z0-9_-]{1,32})")
def save_gateway(app, user, q, d, gid):
    gid = parser.norm_mac(gid) or gid
    must(app, "plans", d.get("plan_id"))
    name, x, y = text(d, "name"), number(d, "x", 0, 1), number(d, "y", 0, 1)
    old = app.db.one("SELECT * FROM gateways WHERE id=?", gid)
    app.db.run("INSERT INTO gateways VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,"
               "plan_id=excluded.plan_id,x=excluded.x,y=excluded.y", gid, name, d["plan_id"], x, y)
    if not old or (old["x"], old["y"], old["plan_id"]) != (x, y, d["plan_id"]):
        app.db.put("gateways_changed", time.time())       # taught signals no longer match
    return changed(app, user, f"Saved gateway {name}")


@route("DELETE", r"/api/gateways/([a-z0-9_-]{1,32})")
def del_gateway(app, user, q, d, gid):
    app.db.run("DELETE FROM gateways WHERE id=?", gid)
    app.db.put("gateways_changed", time.time())
    return changed(app, user, f"Removed gateway {gid}")


def role_fields(d):
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", str(d.get("color"))):
        raise Problem("Choose a colour.")
    return text(d, "name"), d["color"]


@route("POST", "/api/roles")
def add_role(app, user, q, d):
    name, color = role_fields(d)
    if app.db.one("SELECT 1 FROM roles WHERE name=?", name):
        raise Problem("There is already a role with that name.")
    with app.db.tx() as c:
        rid = c.execute("INSERT INTO roles(name,color) VALUES(?,?)", (name, color)).lastrowid
        save_rules(c, None, rid, d.get("rules", {}), "zone")
    return changed(app, user, f"Added role {name}") | {"id": rid}


@route("PUT", r"/api/roles/(\d+)")
def edit_role(app, user, q, d, rid):
    must(app, "roles", rid)
    name, color = role_fields(d)
    if app.db.one("SELECT 1 FROM roles WHERE name=? AND id<>?", name, rid):
        raise Problem("There is already a role with that name.")
    with app.db.tx() as c:
        c.execute("UPDATE roles SET name=?,color=? WHERE id=?", (name, color, rid))
        save_rules(c, None, int(rid), d.get("rules", {}), "zone")
    return changed(app, user, f"Changed role {name}")


@route("DELETE", r"/api/roles/(\d+)")
def del_role(app, user, q, d, rid):
    r = must(app, "roles", rid)
    if app.db.one("SELECT 1 FROM staff WHERE role_id=?", rid):
        raise Problem("Some staff still have this role. Give them another role first.")
    app.db.run("DELETE FROM roles WHERE id=?", rid)
    return changed(app, user, f"Deleted role {r['name']}")


def staff_fields(app, d, sid=None):
    name = text(d, "name")
    must(app, "roles", d.get("role_id"))
    badge = None
    if d.get("badge"):
        badge = parser.norm_mac(d["badge"])
        if not badge:
            raise Problem("A badge address has 12 letters and digits, like C4:9A:01:22:3B:4F.")
        other = app.db.one("SELECT name FROM staff WHERE badge=? AND id IS NOT ?", badge, sid)
        if other:
            raise Problem(f"That badge already belongs to {other['name']}.")
    start, end = str(d.get("shift_start")), str(d.get("shift_end"))
    if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in (start, end)) or start == end:
        raise Problem("Enter different start and end times for the shift.")
    days = "".join(sorted(set(str(d.get("days", "")))))
    if not re.fullmatch(r"[1-7]+", days):
        raise Problem("Choose at least one working day.")
    notice = d.get("notice_date") or None
    if notice and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(notice)):
        raise Problem("Enter the date the written notice was given.")
    return name, d["role_id"], badge, start, end, days, notice


@route("POST", "/api/staff")
def add_staff(app, user, q, d):
    f = staff_fields(app, d)
    app.db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,days,notice_date) VALUES(?,?,?,?,?,?,?)", *f)
    return changed(app, user, f"Added staff member {f[0]}")


@route("PUT", r"/api/staff/(\d+)")
def edit_staff(app, user, q, d, sid):
    must(app, "staff", sid)
    f = staff_fields(app, d, int(sid))
    app.db.run("UPDATE staff SET name=?,role_id=?,badge=?,shift_start=?,shift_end=?,days=?,notice_date=? WHERE id=?", *f, sid)
    return changed(app, user, f"Changed staff member {f[0]}")


@route("DELETE", r"/api/staff/(\d+)")
def del_staff(app, user, q, d, sid):
    s = must(app, "staff", sid)
    app.db.run("DELETE FROM staff WHERE id=?", sid)        # location history goes with them
    return changed(app, user, f"Removed staff member {s['name']} and their location history")


@route("POST", "/api/pair")
def pair(app, user, q, d):
    app.engine.pairing.clear()
    app.engine.pairing_until = time.time() + 30
    return {"ok": True}


@route("GET", "/api/pair")
def pair_list(app, user, q, d):
    with app.engine.lock:
        near = sorted(((r, m) for m, (r, _) in app.engine.pairing.items()), reverse=True)[:6]
        return {"found": [{"badge": m, "rssi": r, "owner": app.engine.badges.get(m) and
                           app.engine.staff[app.engine.badges[m]]["name"]} for r, m in near],
                "left": max(0, round(app.engine.pairing_until - time.time()))}


@route("POST", "/api/teach")
def teach(app, user, q, d):
    z, badge = must(app, "zones", d.get("zone_id")), parser.norm_mac(d.get("badge", ""))
    if not badge:
        raise Problem("Choose the badge you will carry.")
    e, now = app.engine, time.time()
    if not e.order.get(z["plan_id"]):
        raise Problem("Place at least one gateway on this plan first.")
    off = [e.gateways[g]["name"] for g in e.order[z["plan_id"]] if now - e.gw_seen.get(g, 0) > 10]
    if off:
        raise Problem(f"No data from {', '.join(off)}. Every gateway on this plan must send data while you teach. "
                      "Check its power, network cable and filter.")
    e.start_teach(z["id"], badge, now)
    app.db.log(user["username"], f"Taught area {z['name']}")
    return {"ok": True}


@route("DELETE", "/api/teach")
def stop_teach(app, user, q, d):
    with app.engine.lock:
        t, app.engine.teach = app.engine.teach, None
        if t:                       # a half-finished walk must not count as taught
            app.db.run("DELETE FROM fingerprints WHERE zone_id=?", t["zone_id"])
        app.engine.reload()
    return {"ok": True}


@route("POST", "/api/answer")
def answer(app, user, q, d):
    """Record, change or (outcome "") take back the answer to one or more alerts.

    `allow_minutes` also lets those people stay in those areas without an alert for that long.
    """
    ids, outcome, now = d.get("ids"), d.get("outcome"), time.time()
    if not isinstance(ids, list) or not 1 <= len(ids) <= 500 or not all(type(i) is int for i in ids):
        raise Problem("Choose which alert to answer.")
    if outcome != "" and outcome not in OUTCOMES:
        raise Problem("Choose what happened.")
    minutes = number(d, "allow_minutes", 1, 480) if outcome == "permitted" and "allow_minutes" in d else 0
    note = text(d, "note", 500, need=False) if "note" in d else None
    rows = [must(app, "violations", i) for i in ids]
    pairs = {(v["staff_id"], v["zone_id"]): v for v in rows}
    if minutes and not all(s in app.engine.staff and z in app.engine.zones for s, z in pairs):
        raise Problem("That person or area has been removed.")
    marks = ",".join("?" * len(ids))
    with app.db.tx() as c:
        c.execute(f"UPDATE violations SET ack_by=?,ack_at=?,outcome=? WHERE id IN ({marks})",
                  (*((user["username"], now, outcome) if outcome else (None, None, None)), *ids))
        if note is not None:
            c.execute(f"UPDATE violations SET note=? WHERE id IN ({marks})", (note, *ids))
        if outcome != "permitted":          # permission given with an answer ends when that answer changes
            c.execute(f"UPDATE passes SET until=? WHERE until>? AND violation_id IN ({marks})", (now, now, *ids))
        for (sid, zid), v in pairs.items() if minutes else ():
            c.execute("UPDATE passes SET until=? WHERE until>? AND staff_id=? AND zone_id=?", (now, now, sid, zid))
            c.execute("INSERT INTO passes(staff_id,zone_id,violation_id,given_by,until) VALUES(?,?,?,?,?)",
                      (sid, zid, v["id"], user["username"], now + minutes * 60))
    app.engine.reload()
    for v in rows:
        if v["ack_at"] and v["outcome"] != outcome:
            app.db.log(user["username"], f"Changed the answer for {v['staff_name']} in {v['zone_name']}, {_when(v['started'])}: "
                       f"{OUTCOMES[v['outcome']]} (by {v['ack_by']}) to {OUTCOMES.get(outcome, 'Not checked')}")
    for v in pairs.values() if minutes else ():
        app.db.log(user["username"], f"Allowed {v['staff_name']} in {v['zone_name']} until {_when(now + minutes * 60)}")
    return {"ok": True, "until": now + minutes * 60 if minutes else None}


def _when(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


@route("DELETE", r"/api/passes/(\d+)")
def end_pass(app, user, q, d, pid):
    p, now = must(app, "passes", pid), time.time()
    app.db.run("UPDATE passes SET until=? WHERE id=? AND until>?", now, pid, now)
    s, z = app.engine.staff.get(p["staff_id"]), app.engine.zones.get(p["zone_id"])
    return changed(app, user, f"Ended the permission for {s and s['name']} in {z and z['name']}")


@route("GET", "/api/report")
def report(app, user, q, d):
    out = reports.build(app.db, q.get("from", ""), q.get("to", ""))
    viewed(app, user, f"Viewed report {q['from']} to {q['to']}")
    return out


@route("GET", "/api/history")
def history(app, user, q, d):
    app.engine.save_visits()
    out = reports.day(app.db, q.get("day", ""))
    viewed(app, user, f"Viewed movement history of {q['day']}")
    return out


@route("GET", "/api/audit")
def audit(app, user, q, d):
    return app.db.all("SELECT ts,who,what FROM audit ORDER BY id DESC LIMIT 200")


@route("GET", "/api/unread", "admin")
def unread(app, user, q, d):
    return list(app.engine.unread)


@route("PUT", "/api/settings", "admin")
def settings(app, user, q, d):
    url = text(d, "phone_alert_url", 300, need=False)
    if url and not re.fullmatch(r"https?://[^/\s]+(/[^/\s]+)*/[A-Za-z0-9_-]{1,64}", url):
        raise Problem("The phone alert address should look like http://192.168.1.10:8090/restaurant.")
    new = {"site_name": text(d, "site_name"), "phone_alert_url": url, "phone_alert_names": bool(d.get("phone_alert_names")),
           "keep_location_days": number(d, "keep_location_days", 1, 365), "keep_violation_days": number(d, "keep_violation_days", 1, 1095),
           "gateway_offline_s": number(d, "gateway_offline_s", 15, 3600), "badge_missing_s": number(d, "badge_missing_s", 60, 7200)}
    for k, v in new.items():
        app.db.put(k, v)
    return changed(app, user, "Changed settings")


@route("POST", "/api/users", "admin")
def add_user(app, user, q, d):
    level = d.get("level")
    if level not in ("admin", "manager"):
        raise Problem("Choose what this person can do.")
    return changed(app, user, f"Added account {app.add_user(d, level)}")


@route("DELETE", r"/api/users/(\d+)", "admin")
def del_user(app, user, q, d, uid):
    u = must(app, "users", uid)
    if u["id"] == user["id"]:
        raise Problem("You cannot delete the account you are signed in with.")
    with app.db.tx() as c:
        c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        c.execute("DELETE FROM users WHERE id=?", (uid,))
    return changed(app, user, f"Deleted account {u['username']}")


@route("DELETE", r"/api/plans/(\d+)")
def del_plan(app, user, q, d, pid):
    p = must(app, "plans", pid)
    if len(app.db.all("SELECT id FROM plans")) == 1:
        raise Problem("Keep at least one floor plan. Replace its image instead.")
    app.db.run("DELETE FROM plans WHERE id=?", pid)
    return changed(app, user, f"Deleted floor plan {p['name']}")


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version, timeout = "HTTP/1.1", "StaffTracker", "", 60
    app = None

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", kind="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store" if kind == "application/json" else "no-cache")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self, most):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 <= n <= most:
            self.close_connection = True
            raise Problem("That file or message is too large.", 413)
        return self.rfile.read(n)

    def handle_any(self):
        try:
            self.dispatch()
        except Problem as e:
            self.reply(e.code, {"error": str(e)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except ValueError as e:
            self.reply(400, {"error": str(e) if self.path.startswith(("/api/report", "/api/history")) else "That request could not be read."})
        except Exception:
            oops()
            self.close_connection = True
            self.reply(500, {"error": "Something went wrong on the server. Its window, or data/server.log, shows the details."})

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = handle_any

    def dispatch(self):
        app, url = self.app, urlsplit(self.path)
        path, q = unquote(url.path), {k: v[0] for k, v in parse_qs(url.query).items()}
        if app.demo and (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
            raise Problem("The demo only answers on this computer.", 403)
        if path.startswith("/ingest/"):
            return self.ingest(path)
        if self.command in ("GET", "HEAD") and not path.startswith("/api/") and not path.startswith("/plans/"):
            return self.static(path)
        if self.command not in ("GET", "HEAD") and self.headers.get("X-Tracker") != "1":
            self.close_connection = True
            raise Problem("Blocked: this request did not come from the dashboard.", 403)
        cookie = re.search(r"(?:^|;\s*)session=([\w-]+)", self.headers.get("Cookie") or "")
        user = app.user_for(cookie and cookie.group(1))
        ip = self.client_address[0]
        fresh = not app.demo and not app.db.one("SELECT 1 FROM users")
        if path == "/api/me" and self.command == "GET":
            return self.reply(200, {"user": user, "demo": app.demo, "setup": fresh and ip in ("127.0.0.1", "::1"),
                                    "waiting": fresh, "auto": app.auto, "site_name": app.engine.conf["site_name"]})
        if path in ("/api/setup", "/api/login") and self.command == "POST":
            d = self.json(self.body(10_000))
            if path == "/api/setup":
                if not fresh or ip not in ("127.0.0.1", "::1"):
                    raise Problem("The first account can only be created on the server computer itself.", 403)
                app.db.log(app.add_user(d, "admin"), "Created the first account")
            token = app.login(d, ip)
            secure = "; Secure" if isinstance(self.connection, ssl.SSLSocket) else ""
            return self.reply(200, {"ok": True}, extra=[("Set-Cookie",
                              f"session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SESSION_S}{secure}")])
        if not user:
            self.close_connection = True
            raise Problem("Sign in first.", 401)
        if path == "/api/logout" and self.command == "POST":
            self.body(10_000)
            if cookie:
                app.db.run("DELETE FROM sessions WHERE token=?", _digest(cookie.group(1)))
            return self.reply(200, {"ok": True})
        if path == "/api/live" and self.command == "GET":
            return self.live(cookie and cookie.group(1))
        if path.startswith("/plans/") and self.command == "GET":
            return self.plan_image(path[7:])
        if path == "/api/plans" and self.command == "POST":
            return self.reply(200, self.save_plan(user, q))
        m = re.fullmatch(r"/api/report/(\w+)\.csv", path)
        if m and self.command == "GET":
            app.db.log(user["username"], f"Downloaded {m[1]} report {q.get('from')} to {q.get('to')}")
            out = reports.to_csv(reports.build(app.db, q.get("from", ""), q.get("to", "")), m[1])
            name = f'{m[1]}-{q["from"]}-to-{q["to"]}.csv'
            return self.reply(200, out.encode(), "text/csv; charset=utf-8", [("Content-Disposition", f'attachment; filename="{name}"')])
        for method, pattern, level, f in ROUTES:
            m = method == self.command and pattern.match(path)
            if m:
                d = self.json(self.body(200_000)) if method in ("POST", "PUT") else self.body(10_000) and {}
                if level == "admin" and user["level"] != "admin":
                    raise Problem("Only an administrator can do that.", 403)
                return self.reply(200, f(app, user, q, d, *m.groups()))
        self.close_connection = True
        raise Problem("Not found.", 404)

    @staticmethod
    def json(raw):
        d = json.loads(raw or b"{}")
        if not isinstance(d, dict):
            raise ValueError
        return d

    def ingest(self, path):
        parts = path.split("/")[2:]
        body = self.body(2_000_000)
        if not parts or not hmac.compare_digest(parts[0].encode(), self.app.key.encode()):
            raise Problem("Wrong intake key.", 403)
        if len(parts) > 1 and parts[1] == "login":      # MOKO gateways call .../login first when a username is set
            return self.reply(200, {"ok": True})
        self.app.intake(parts[1] if len(parts) > 1 else "", body)
        self.reply(200, {"ok": True})

    def static(self, path):
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB not in f.parents or not f.is_file() or f.name == "default-plan.webp":
            raise Problem("Not found.", 404)
        kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".js":
            kind = "text/javascript"        # Windows sometimes maps .js to text/plain
        self.reply(200, f.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

    def plan_image(self, name):
        f = WEB / name if name == "default-plan.webp" else self.app.dir / "plans" / name
        if not re.fullmatch(r"[\w-]+\.(png|jpg|webp)", name) or not f.is_file():
            raise Problem("Not found.", 404)
        self.reply(200, f.read_bytes(), {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[f.suffix[1:]])

    def save_plan(self, user, q):
        """New plan, or a new image for an existing one (?id=). Areas keep their relative position."""
        app, raw = self.app, self.body(15_000_000)
        ext = next((e for sig, e in IMAGE_TYPES.items() if raw.startswith(sig)), None)
        if not ext or (ext == "webp" and raw[8:12] != b"WEBP"):
            raise Problem("Use a PNG, JPG or WebP picture of the floor plan.")
        w, h = int(q.get("w", 0)), int(q.get("h", 0))
        if not (50 <= w <= 20000 and 50 <= h <= 20000):
            raise Problem("That picture is too small or too large.")
        name, file = text(q, "name"), f"{secrets.token_hex(8)}.{ext}"
        old = must(app, "plans", q["id"]) if q.get("id") else None
        (app.dir / "plans" / file).write_bytes(raw)
        if old:
            app.db.run("UPDATE plans SET name=?,file=?,w=?,h=? WHERE id=?", name, file, w, h, old["id"])
            pid = old["id"]
        else:
            pid = app.db.run("INSERT INTO plans(name,file,w,h) VALUES(?,?,?,?)", name, file, w, h)
        return changed(app, user, f"{'Replaced' if old else 'Added'} floor plan {name}") | {"id": pid}

    def live(self, token):
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        sent, checked = None, time.time()
        while self.app.running:
            with self.app.cond:
                self.app.cond.wait_for(lambda: self.app.live is not sent, timeout=5)
                now = self.app.live
            if time.time() - checked > 30:              # stop when the person signs out or is removed
                checked = time.time()
                if not self.app.user_for(token):
                    return
            if now is not sent and now:
                self.wfile.write(b"data: " + now.encode() + b"\n\n")
                self.wfile.flush()
                sent = now


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"       # on Windows this would let two programs share one port
    allow_reuse_port = False

    def handle_error(self, request, client_address):
        pass                                            # phones drop off Wi-Fi all the time


def serve(app, host, port, cert=None, key=None):
    httpd = Server((host, port), type("H", (Handler,), {"app": app}))
    if cert:
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(cert, key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True, do_handshake_on_connect=False)
    return httpd
