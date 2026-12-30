"""Everything the dashboard can ask for or change. Each route checks its input and says in plain words what is wrong."""
import json
import math
import re
import secrets
import statistics
import time

from . import host, mqtt, parser, reports
from .anchors import on_walls
from .engine import WALLED, on_shift
from .locate import LOSS_RANGE, SignalMap, fit, metres, zone_at
from .reports import OUTCOMES
from .templates import COLORS, SITE_TYPES, grid


MOST_TRIED = 60         # gateways in one forecast


class Problem(Exception):
    def __init__(self, text, code=400):
        super().__init__(text)
        self.code = code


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


def corners(d, least, what):
    pts = d.get("points")
    ok = isinstance(pts, list) and least <= len(pts) <= 60 and all(
        isinstance(p, list) and len(p) == 2 and all(isinstance(c, (int, float)) and 0 <= c <= 1 for c in p) for p in pts)
    if not ok:
        raise Problem(what)
    return json.dumps(pts)


def outline(d):
    return corners(d, 3, "Draw the area with at least three corners, inside the plan.")


def badge_id(app, v):
    return parser.device_id(v) if app.engine.anchors else parser.norm_mac(v)


def a_badge(app, d):
    """Whose badge is worn for teaching, measuring or testing. Only our own badges, and nobody's who has not been told
    in writing: otherwise this would be a way to follow a guest's phone, or somebody who does not know."""
    e = app.engine
    s = e.staff.get(e.badges.get(badge_id(app, d.get("badge", ""))))
    if not s:
        raise Problem("Choose the badge you are wearing. Add it on the Staff page first.")
    if s["kind"] == "person" and not s["notice_date"]:
        raise Problem(f"There is no written notice on record for {s['name']}. Enter its date on the Staff page first.")
    return s


# ---------- routes ----------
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
        spots = []
        for s in e.spots:
            zones, gateways, _ = e.on_plan(s["plan_id"])
            here = zone_at(s["x"], s["y"], zones)
            spots.append({k: s[k] for k in ("id", "plan_id", "x", "y", "ts")} | {
                "zone_id": here and here["id"], "missing": [g["id"] for g in gateways if g["mac"] and g["id"] not in s["knew"]]})
        out = {"plans": list(e.plans.values()), "zones": list(e.zones.values()), "gateways": list(e.gateways.values()),
               "equipment": list(e.equipment.values()), "cables": e.cables,
               "roles": list(e.roles.values()), "rules": list(e.rules.values()), "staff": sorted(e.staff.values(), key=lambda s: s["name"]),
               "spots": spots, "spots_needed": {z: e.spots_needed(z) for z in e.zones}, "settings": e.conf,
               "tests": [t | {"result": json.loads(t["result"])} for t in app.db.all("SELECT * FROM tests ORDER BY id DESC LIMIT 10")]}
    if user["level"] == "admin":
        out["users"] = app.db.all("SELECT id,username,level FROM users ORDER BY username")
        out["intake_path"] = f"{app.at}/ingest/{app.key}" + ("" if e.anchors else "/")
        out["address"] = None if app.demo else host.address()
    else:
        out["settings"] = {k: v for k, v in e.conf.items() if k != "phone_alert_url"}
    return out


# ---------- floor plans ----------
@route("PUT", r"/api/plans/(\d+)")
def edit_plan(app, user, q, d, pid):
    """New name, or a new scale: how many metres one pixel of the picture stands for."""
    p = must(app, "plans", pid)
    name, scale = text(d, "name") if "name" in d else p["name"], p["m_per_px"]
    if "m_per_px" in d:
        scale = number(d, "m_per_px", 1e-9, 1e9)
        if not 1 <= scale * max(p["w"], p["h"]) <= 5000:
            raise Problem(f"With that length the whole plan would be {scale * max(p['w'], p['h']):.3g} m {'wide' if p['w'] >= p['h'] else 'long'}. "
                          "Check the number you typed.")
    app.db.run("UPDATE plans SET name=?,m_per_px=?,scale_checked=? WHERE id=?", name, scale, int(d.get("checked", True) is not False if "m_per_px" in d else p["scale_checked"]), pid)
    return changed(app, user, f"Set the scale of {name}: {scale * p['w']:.1f} m wide" if "m_per_px" in d else f"Renamed floor plan to {name}")


@route("POST", "/api/plans/blank")
def blank_plan(app, user, q, d):
    """A plan without a picture, by its size in metres."""
    name, width, length = text(d, "name"), number(d, "width", 1, 2000), number(d, "length", 1, 2000)
    if not 0.05 <= width / length <= 20:
        raise Problem("That plan is too narrow. Check the width and the length.")
    scale = max(width, length) / 2000
    pid = app.db.run("INSERT INTO plans(name,file,w,h,m_per_px,scale_checked) VALUES(?,'',?,?,?,1)",
                     name, round(width / scale), round(length / scale), scale)
    return changed(app, user, f"Added floor plan {name}") | {"id": pid}


@route("GET", "/api/templates")
def templates(app, user, q, d):
    return [{"type": k, "name": name, "areas": [a.strip("*") for a in areas], "groups": list(groups)}
            for k, (name, areas, groups) in SITE_TYPES.items()]


@route("POST", r"/api/plans/(\d+)/template")
def use_template(app, user, q, d, pid):
    """Fill a plan with ready-made areas, and add the groups and rules that go with them."""
    plan = must(app, "plans", pid)
    if d.get("type") not in SITE_TYPES:
        raise Problem("Choose the kind of site.")
    name, areas, groups = SITE_TYPES[d["type"]]
    with app.db.tx() as c:
        if d.get("replace"):
            c.execute("DELETE FROM zones WHERE plan_id=?", (pid,))
        elif c.execute("SELECT 1 FROM zones WHERE plan_id=?", (pid,)).fetchone():
            raise Problem("This plan has areas already. Choose to replace them, or add a new floor plan first.")
        ids = [c.execute("INSERT INTO zones(plan_id,name,points,open) VALUES(?,?,?,?)",
                         (pid, a.strip("*"), json.dumps(points), not a.endswith("*"))).lastrowid
               for a, points in zip(areas, grid(len(areas)))]
        have = {r["name"].lower(): r["id"] for r in c.execute("SELECT id,name FROM roles")}
        for i, (group, may) in enumerate(groups.items()):
            rid = have.get(group.lower()) or c.execute("INSERT INTO roles(name,color) VALUES(?,?)", (group, COLORS[i % len(COLORS)])).lastrowid
            for n, zid in enumerate(ids, 1):
                c.execute("INSERT INTO rules VALUES(?,?,?,3)", (rid, zid, "allow" if str(n) in may else "deny"))
    return changed(app, user, f"Filled {plan['name']} with the areas of: {name}")


@route("DELETE", r"/api/plans/(\d+)")
def del_plan(app, user, q, d, pid):
    p = must(app, "plans", pid)
    if len(app.db.all("SELECT id FROM plans")) == 1:
        raise Problem("Keep at least one floor plan. Replace its image instead.")
    app.db.run("DELETE FROM plans WHERE id=?", pid)
    return changed(app, user, f"Deleted floor plan {p['name']}")


# ---------- areas ----------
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


def alert_level(d):
    if str(level := d.get("alert", "normal")) not in WALLED:
        raise Problem("Choose quick, normal or careful alerts.")
    return level


@route("POST", "/api/zones")
def add_zone(app, user, q, d):
    must(app, "plans", d.get("plan_id"))
    name, pts = text(d, "name"), outline(d)
    with app.db.tx() as c:
        zid = c.execute("INSERT INTO zones(plan_id,name,points,private,open,alert) VALUES(?,?,?,?,?,?)",
                        (d["plan_id"], name, pts, bool(d.get("private")), bool(d.get("open")), alert_level(d))).lastrowid
        save_rules(c, zid, None, d.get("rules", {}), "role")
    return changed(app, user, f"Added area {name}") | {"id": zid}


@route("PUT", r"/api/zones/(\d+)")
def edit_zone(app, user, q, d, zid):
    must(app, "zones", zid)
    name, pts = text(d, "name"), outline(d)
    with app.db.tx() as c:
        c.execute("UPDATE zones SET name=?,points=?,private=?,open=?,alert=? WHERE id=?",
                  (name, pts, bool(d.get("private")), bool(d.get("open")), alert_level(d), zid))
        save_rules(c, int(zid), None, d.get("rules", {}), "role")
    return changed(app, user, f"Changed area {name}")


@route("PUT", r"/api/zones/(\d+)/alert")
def edit_alert(app, user, q, d, zid):
    z = must(app, "zones", zid)
    app.db.run("UPDATE zones SET alert=? WHERE id=?", alert_level(d), zid)
    return changed(app, user, f"Changed alerts in {z['name']} to {alert_level(d)}")


@route("DELETE", r"/api/zones/(\d+)")
def del_zone(app, user, q, d, zid):
    z = must(app, "zones", zid)
    app.db.run("DELETE FROM zones WHERE id=?", zid)
    return changed(app, user, f"Deleted area {z['name']}")


# ---------- gateways, what they are plugged into, and the cables ----------
def _fixed(app):
    """What hangs on the walls: a row of the table gateways."""
    return "anchor" if app.engine.anchors else "gateway"


def gateway_fields(app, d, gid=None):
    must(app, "plans", d.get("plan_id"))
    mac = None                          # a planned place: the hardware can come later
    if d.get("mac"):
        if app.engine.anchors:
            mac = parser.anchor_id(d["mac"])
            if not mac:
                raise Problem("Enter the 12 letters and digits of the anchor's address, or its major and minor number, like 1-5.")
        else:
            mac = parser.norm_mac(d["mac"]) or str(d["mac"]).strip().lower()
            if not re.fullmatch(r"[a-z0-9_-]{1,32}", mac):
                raise Problem("A gateway address has 12 letters and digits, like A1:B2:C3:D4:E5:F6.")
        other = app.db.one("SELECT name FROM gateways WHERE mac=? AND id IS NOT ?", mac, gid)
        if other:
            raise Problem(f"That address already belongs to {'' if app.engine.anchors else 'the gateway '}{other['name']}.")
    return text(d, "name"), d["plan_id"], number(d, "x", 0, 1), number(d, "y", 0, 1), number(d, "height", 0.2, 20), mac


@route("POST", "/api/gateways")
def add_gateway(app, user, q, d):
    f, gid = gateway_fields(app, d), secrets.token_hex(4)
    app.db.run("INSERT INTO gateways(name,plan_id,x,y,height,mac,id) VALUES(?,?,?,?,?,?,?)", *f, gid)
    return changed(app, user, f"Added {_fixed(app)} {f[0]}") | {"id": gid}


@route("PUT", r"/api/gateways/([\w-]{1,32})")
def save_gateway(app, user, q, d, gid):
    """`corrected`: it always hung there and only the drawing was wrong, so what was taught stays valid."""
    old, f = must(app, "gateways", gid), gateway_fields(app, d, gid)
    moved = old["moved"] if d.get("corrected") or f[1:5] == (old["plan_id"], old["x"], old["y"], old["height"]) else time.time()
    app.db.run("UPDATE gateways SET name=?,plan_id=?,x=?,y=?,height=?,mac=?,moved=? WHERE id=?", *f, moved, gid)
    return changed(app, user, f"Saved {_fixed(app)} {f[0]}")


@route("DELETE", r"/api/gateways/([\w-]{1,32})")
def del_gateway(app, user, q, d, gid):
    g = must(app, "gateways", gid)
    with app.db.tx() as c:
        loosen(c, f"gateway:{gid}", g["x"], g["y"])
        c.execute("DELETE FROM gateways WHERE id=?", (gid,))
        c.execute("UPDATE health SET ended=? WHERE kind IN ('gateway offline','anchor not heard') AND ref=? AND ended IS NULL", (time.time(), gid))
    return changed(app, user, f"Removed {_fixed(app)} {g['name']}")


@route("PUT", r"/api/plans/(\d+)/anchors")
def spread(app, user, q, d, pid):
    """Hang the anchors of this plan at equal steps on its two long walls. Those already there are moved, by their number;
    missing ones are added as planned places."""
    if not app.engine.anchors:
        raise Problem("Only anchors can be spread like this.", 404)
    p, n, height = must(app, "plans", pid), number(d, "number_of_anchors", 2, 40), number(d, "height", 0.2, 20)
    width, depth = p["w"] * p["m_per_px"], p["h"] * p["m_per_px"]
    spots = [(x / width, y / depth) for x, y in on_walls(int(n), bool(d.get("pairs")), width, depth)]
    have = sorted((g for g in app.engine.gateways.values() if g["plan_id"] == p["id"]),
                  key=lambda g: (int(re.sub(r"\D", "", g["name"]) or 10 ** 6), g["name"]))
    if used := [g["name"] for g in have[len(spots):] if g["mac"]]:
        raise Problem(f"That leaves no place for {', '.join(used)}. Remove what you no longer use first.")
    names = {g["name"] for g in app.engine.gateways.values()}
    fresh = (name for i in range(1, 1000) if (name := f"Anchor {i}") not in names)
    with app.db.tx() as c:
        for g in have[len(spots):]:
            c.execute("DELETE FROM gateways WHERE id=?", (g["id"],))
        for i, (x, y) in enumerate(spots):
            if i >= len(have):
                c.execute("INSERT INTO gateways(id,name,plan_id,x,y,height) VALUES(?,?,?,?,?,?)", (secrets.token_hex(4), next(fresh), p["id"], x, y, height))
            elif math.hypot((have[i]["x"] - x) * width, (have[i]["y"] - y) * depth) > .02 or have[i]["height"] != height:
                c.execute("UPDATE gateways SET x=?,y=?,height=?,moved=? WHERE id=?", (x, y, height, time.time(), have[i]["id"]))
    return changed(app, user, f"Spread {len(spots)} anchors evenly on {p['name']}")


def loosen(c, ref, x, y):
    """When a device goes, its cables stay, with a loose end where it was."""
    for cable in c.execute("SELECT * FROM cables WHERE ? IN (from_ref,to_ref)", (ref,)).fetchall():
        points, ends = json.loads(cable["points"]), [cable["from_ref"], cable["to_ref"]]
        for i in (0, 1):
            if ends[i] == ref:
                points[-i], ends[i] = [x, y], None
        c.execute("UPDATE cables SET points=?,from_ref=?,to_ref=? WHERE id=?", (json.dumps(points), *ends, cable["id"]))


def equipment_fields(app, d, eid=None):
    must(app, "plans", d.get("plan_id"))
    if d.get("kind") not in ("switch", "power", "pc") and not (app.engine.anchors and d.get("kind") == "gateway"):
        raise Problem("Choose a PoE switch, a power point or the tracker PC.")
    if d["kind"] == "gateway" and app.db.one("SELECT 1 FROM equipment WHERE kind='gateway' AND id IS NOT ?", eid):
        raise Problem("One gateway is enough here, and it is on the plan already. Move that one instead.")
    address = None                      # of the one LoRaWAN gateway
    if d["kind"] == "gateway" and d.get("address"):
        address = parser.device_id(d["address"])
        if not address:
            raise Problem("The number of a LoRaWAN gateway (EUI) has 16 letters and digits, like A84041FFFF1EB2C3.")
    return text(d, "name"), d["plan_id"], d["kind"], number(d, "x", 0, 1), number(d, "y", 0, 1), address


@route("POST", "/api/equipment")
def add_equipment(app, user, q, d):
    f = equipment_fields(app, d)
    eid = app.db.run("INSERT INTO equipment(name,plan_id,kind,x,y,address) VALUES(?,?,?,?,?,?)", *f)
    return changed(app, user, f"Added {f[0]}") | {"id": eid}


@route("PUT", r"/api/equipment/(\d+)")
def save_equipment(app, user, q, d, eid):
    must(app, "equipment", eid)
    f = equipment_fields(app, d, int(eid))
    app.db.run("UPDATE equipment SET name=?,plan_id=?,kind=?,x=?,y=?,address=? WHERE id=?", *f, eid)
    return changed(app, user, f"Saved {f[0]}")


@route("DELETE", r"/api/equipment/(\d+)")
def del_equipment(app, user, q, d, eid):
    e = must(app, "equipment", eid)
    with app.db.tx() as c:
        loosen(c, f"equipment:{eid}", e["x"], e["y"])
        c.execute("DELETE FROM equipment WHERE id=?", (eid,))
    return changed(app, user, f"Removed {e['name']}")


def cable_fields(app, d):
    must(app, "plans", d.get("plan_id"))
    if d.get("kind") not in ("poe", "power"):
        raise Problem("Choose a PoE cable or a power cable.")
    ends = []
    for key in ("from_ref", "to_ref"):
        table, _, id_ = str(d.get(key) or "").partition(":")
        if table == "gateway" and app.engine.anchors:
            raise Problem("Anchors run on their own battery. They need no cable.")
        if table and (table not in ("gateway", "equipment") or
                      must(app, "gateways" if table == "gateway" else "equipment", id_)["plan_id"] != d["plan_id"]):
            raise Problem("A cable can only be plugged into something on the same floor plan.")
        ends.append(d.get(key) or None)
    if ends[0] and ends[0] == ends[1]:
        raise Problem("Both ends of this cable are in the same device.")
    return text(d, "name", need=False), d["plan_id"], d["kind"], corners(d, 2, "Draw the cable from one end to the other."), *ends


@route("POST", "/api/cables")
def add_cable(app, user, q, d):
    f = cable_fields(app, d)
    cid = app.db.run("INSERT INTO cables(name,plan_id,kind,points,from_ref,to_ref) VALUES(?,?,?,?,?,?)", *f)
    return changed(app, user, f"Drew a {'PoE' if f[2] == 'poe' else 'power'} cable") | {"id": cid}


@route("PUT", r"/api/cables/(\d+)")
def save_cable(app, user, q, d, cid):
    must(app, "cables", cid)
    app.db.run("UPDATE cables SET name=?,plan_id=?,kind=?,points=?,from_ref=?,to_ref=? WHERE id=?", *cable_fields(app, d), cid)
    return changed(app, user, "Changed a cable")


@route("DELETE", r"/api/cables/(\d+)")
def del_cable(app, user, q, d, cid):
    must(app, "cables", cid)
    app.db.run("DELETE FROM cables WHERE id=?", cid)
    return changed(app, user, "Removed a cable")


# ---------- roles, staff and items ----------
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
        badge = badge_id(app, d["badge"])
        if not badge:
            raise Problem("Enter the DevEUI of the badge: 16 letters and digits, like 70B3D57ED0001234." if app.engine.anchors else
                          "A badge address has 12 letters and digits, like C4:9A:01:22:3B:4F.")
        other = app.db.one("SELECT name FROM staff WHERE badge=? AND id IS NOT ?", badge, sid)
        if other:
            raise Problem(f"That badge already belongs to {other['name']}.")
    if d.get("kind") == "item":         # a trolley or a toolbox: always tracked
        return name, d["role_id"], badge, "00:00", "23:59", "1234567", None, "item"
    start, end = str(d.get("shift_start")), str(d.get("shift_end"))
    if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in (start, end)) or start == end:
        raise Problem("Enter different start and end times for the shift.")
    days = "".join(sorted(set(str(d.get("days", "")))))
    if not re.fullmatch(r"[1-7]+", days):
        raise Problem("Choose at least one working day.")
    notice = d.get("notice_date") or None
    if notice and not re.fullmatch(r"\d{4}-\d\d-\d\d", str(notice)):
        raise Problem("Enter the date the written notice was given.")
    return name, d["role_id"], badge, start, end, days, notice, "person"


@route("POST", "/api/staff")
def add_staff(app, user, q, d):
    f = staff_fields(app, d)
    app.db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,days,notice_date,kind) VALUES(?,?,?,?,?,?,?,?)", *f)
    return changed(app, user, f"Added {'item' if f[-1] == 'item' else 'staff member'} {f[0]}")


@route("PUT", r"/api/staff/(\d+)")
def edit_staff(app, user, q, d, sid):
    must(app, "staff", sid)
    f = staff_fields(app, d, int(sid))
    app.db.run("UPDATE staff SET name=?,role_id=?,badge=?,shift_start=?,shift_end=?,days=?,notice_date=?,kind=? WHERE id=?", *f, sid)
    return changed(app, user, f"Changed {'item' if f[-1] == 'item' else 'staff member'} {f[0]}")


@route("DELETE", r"/api/staff/(\d+)")
def del_staff(app, user, q, d, sid):
    s = must(app, "staff", sid)
    app.db.run("DELETE FROM staff WHERE id=?", sid)        # location history goes with them
    return changed(app, user, f"Removed {'item' if s['kind'] == 'item' else 'staff member'} {s['name']} and the location history")


@route("POST", "/api/pair")
def pair(app, user, q, d):
    app.engine.pairing.clear()
    app.engine.pairing_until = time.time() + 30
    return {"ok": True}


@route("GET", "/api/pair")
def pair_list(app, user, q, d):
    e, now = app.engine, time.time()
    with e.lock:
        return {"found": [b | {"owner": e.badges.get(b["badge"]) and e.staff[e.badges[b["badge"]]]["name"]} for b in e.nearby(now)],
                "left": max(0, round(e.pairing_until - now))}


# ---------- teaching, measuring and testing ----------
def ready(app, gateways, badge):
    now = time.time()
    if why := app.engine.not_ready(list(gateways), badge, now):
        raise Problem(why)
    return now


@route("POST", "/api/spots")
def teach(app, user, q, d):
    """Listen for ten seconds to a badge that stands on this spot."""
    p, x, y, s = must(app, "plans", d.get("plan_id")), number(d, "x", 0, 1), number(d, "y", 0, 1), a_badge(app, d)
    zones, gateways, _ = app.engine.on_plan(p["id"])
    if not zone_at(x, y, zones):
        raise Problem("That spot is outside every area. Tap inside the area you are standing in.")
    app.engine.record(s["badge"], ready(app, gateways, s["badge"]), {"kind": "spot", "plan_id": p["id"], "x": x, "y": y})
    return {"ok": True}


@route("DELETE", "/api/spots")
def stop_recording(app, user, q, d):
    app.engine.recording = None
    return {"ok": True}


@route("DELETE", r"/api/spots/(\d+)")
def del_spot(app, user, q, d, sid):
    must(app, "spots", sid)
    app.db.run("DELETE FROM spots WHERE id=?", sid)
    return changed(app, user, "Removed a taught spot")


@route("DELETE", r"/api/zones/(\d+)/spots")
def forget_zone(app, user, q, d, zid):
    z = must(app, "zones", zid)
    zones, _, spots = app.engine.on_plan(z["plan_id"])
    with app.db.tx() as c:
        for s in spots:
            if (zone_at(s["x"], s["y"], zones) or {"id": None})["id"] == z["id"]:
                c.execute("DELETE FROM spots WHERE id=?", (s["id"],))
    return changed(app, user, f"Forgot what was taught in {z['name']}")


@route("POST", "/api/distances")
def measure(app, user, q, d):
    """The signal of a badge at a known distance from a gateway, listened to now or typed in."""
    g = must(app, "gateways", d.get("gateway_id"))
    far, turned = number(d, "metres", 0, 60), bool(d.get("turned"))
    if "rssi" in d:
        app.db.run("INSERT INTO distances(gateway_id,metres,rssi,turned,ts) VALUES(?,?,?,?,?)", g["id"], far, number(d, "rssi", -120, -10), turned, time.time())
        return {"ok": True}
    job = {"kind": "distance", "gateway_id": g["id"], "metres": far, "turned": turned}
    badge = a_badge(app, d)["badge"]
    seconds = max(number(d, "seconds", 5, 90), app.engine.spot_s if app.engine.anchors else 0)
    app.engine.record(badge, ready(app, [g], badge), job, seconds)
    return {"ok": True}


@route("DELETE", r"/api/distances/(\d+)")
def del_distance(app, user, q, d, did):
    must(app, "distances", did)
    app.db.run("DELETE FROM distances WHERE id=?", did)
    return {"ok": True}


def along_floor(rssi, formula, above):
    """Metres along the floor from right below the gateway that fit a signal strength."""
    return math.sqrt(max(0, metres(rssi, *formula) ** 2 - above ** 2))


@route("GET", r"/api/gateways/([\w-]{1,32})/calibration")
def calibration(app, user, q, d, gid):
    """What was measured with the tape, the formula that fits it, and the one in use."""
    g, e = must(app, "gateways", gid), app.engine
    above = g["height"] - e.conf["badge_height"]
    rows = app.db.all("SELECT * FROM distances WHERE gateway_id=? ORDER BY metres,id", gid)
    found, problem, short = None, None, 3 - len({r["metres"] for r in rows})
    if short > 0:
        problem = f"Measure at {short} more {'distance' if short == 1 else 'distances'} to work out the formula."
    else:
        found = fit([(math.hypot(r["metres"], above), r["rssi"]) for r in rows])
        if not found or not LOSS_RANGE[0] <= found[1] <= LOSS_RANGE[1]:
            found, problem = None, "The signals do not get weaker with distance the way they should. Check the distances, and measure again where a value looks odd."
    here = e.map(g["plan_id"])
    used = here.formula(e.gateways[gid])
    taught = any(gid in s["vec"] for s in here.spots)

    def off(formula):
        return statistics.median(abs(along_floor(r["rssi"], formula, above) - r["metres"]) for r in rows) if rows and formula else None
    return {"rows": rows, "above": above, "problem": problem, "fit": found and {"at_1m": found[0], "loss": found[1], "off": off(found)},
            "used": {"at_1m": used[0], "loss": used[1], "off": off(used), "from": "measured" if g["at_1m"] is not None else "taught" if taught else "usual"}}


@route("PUT", r"/api/gateways/([\w-]{1,32})/formula")
def set_formula(app, user, q, d, gid):
    """Use this formula for the gateway (or `all`). Without `at_1m`: back to the one worked out from the taught spots."""
    g, values = must(app, "gateways", gid), (None, None)
    if d.get("at_1m") is not None:
        values = number(d, "at_1m", -100, -20), number(d, "loss", *LOSS_RANGE)
    app.db.run("UPDATE gateways SET at_1m=?,loss=? WHERE id=? OR ?", *values, gid, bool(d.get("all")))
    return changed(app, user, f"Changed the distance formula of {'all gateways' if d.get('all') else g['name']}")


@route("POST", "/api/forecast")
def forecast(app, user, q, d):
    """How often somebody in each area should be recognised there, as the plan is now or with some gateways elsewhere."""
    e, pid = app.engine, must(app, "plans", d.get("plan_id"))["id"]
    tried = {str(g.get("id")): (number(g, "x", 0, 1), number(g, "y", 0, 1), number(g, "height", 0.2, 20))
             for g in d.get("gateways") or [] if isinstance(g, dict)}
    if len(tried) > MOST_TRIED:
        raise Problem(f"At most {MOST_TRIED} gateways can be tried at once.")
    if not app.trying.acquire(timeout=30):          # one at a time: it keeps the PC busy that has to follow everyone
        raise Problem("The PC is still working on another forecast. Try again in a moment.", 429)
    try:
        return e.forecast(pid) if not tried else _try(e, pid, tried)
    finally:
        app.trying.release()


def _try(e, pid, tried):
    with e.lock:
        zones, gateways, spots = e.on_plan(pid)
        gateways = [g | dict(zip(("x", "y", "height"), tried.pop(g["id"], (g["x"], g["y"], g["height"])))) for g in gateways]
        elsewhere = {g["id"] for g, o in zip(gateways, e.on_plan(pid)[1]) if (g["x"], g["y"]) != (o["x"], o["y"])}
        spots = [s | {"vec": {g: v for g, v in s["vec"].items() if g not in elsewhere}} for s in spots]
        gateways += [{"id": k, "x": x, "y": y, "height": height, "at_1m": None, "loss": None} for k, (x, y, height) in tried.items()]
        plan, badge = e.plans[pid], e.conf["badge_height"]
    return SignalMap(plan, zones, gateways, spots, badge, **e.radio()).forecast()


@route("POST", "/api/test")
def start_test(app, user, q, d):
    s = a_badge(app, d)
    if s["kind"] == "person" and not on_shift(s, time.time()):
        raise Problem(f"{s['name']} is off duty, so that badge is not followed. Wear the badge of somebody on duty, or one that belongs to an item.")
    app.engine.start_test(s["badge"], ready(app, app.engine.gateways.values(), s["badge"]))
    app.db.log(user["username"], f"Started a walk test with the badge of {s['name']}")
    return {"ok": True}


@route("PUT", "/api/learning")
def learning(app, user, q, d):
    """Turn getting better by itself on or off. What was learned stays, but does not count while it is off."""
    on = bool(d.get("on"))
    app.db.put("learn", on)
    return changed(app, user, "Turned self-training on" if on else "Turned self-training off")


@route("DELETE", r"/api/learning/(\d+)")
def unlearn(app, user, q, d, pid):
    p = must(app, "plans", pid)
    app.db.run("DELETE FROM learned WHERE plan_id=?", pid)
    app.engine.trainer.forget(int(pid))
    return changed(app, user, f"Threw away what self-training had learned on {p['name']}")


@route("PUT", "/api/test")
def test_says(app, user, q, d):
    if d.get("zone_id") is not None and must(app, "zones", d["zone_id"])["private"]:
        raise Problem("Nobody is followed in that area, so it is not part of the test. Tap Pause while you are in there.")
    app.engine.test_says(d.get("zone_id"), time.time())
    return {"ok": True}


@route("DELETE", "/api/test")
def end_test(app, user, q, d):
    """Stop the walk test. With ?keep=1 its result goes on record."""
    return {"ok": True, "result": app.engine.end_test(time.time(), user["username"], bool(q.get("keep")))}


@route("GET", r"/api/signals/(\d+)")
def signals(app, user, q, d, sid):
    """What every gateway hears from one badge now, with the distance along the floor that fits."""
    must(app, "staff", sid)
    e = app.engine
    with e.lock:
        return [r | {"metres": round(along_floor(r["rssi"], r.pop("formula"), e.gateways[r["id"]]["height"] - e.conf["badge_height"]), 1)}
                for r in e.signals(int(sid), time.time())]


# ---------- alerts ----------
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
    # Many false alarms in one area: the manager is offered a more careful setting for it.
    often = outcome == "false alarm" and app.db.one(
        "SELECT z.id,z.name,z.alert,COUNT(*) AS n FROM violations v JOIN zones z ON z.id=v.zone_id WHERE v.outcome='false alarm' "
        "AND v.started>? AND v.zone_id=? AND z.alert!='careful' GROUP BY z.id", now - 7 * 86400, rows[0]["zone_id"])
    return {"ok": True, "until": now + minutes * 60 if minutes else None, "often": often if often and often["n"] >= 3 else None}


def _when(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t))


@route("DELETE", r"/api/passes/(\d+)")
def end_pass(app, user, q, d, pid):
    p, now = must(app, "passes", pid), time.time()
    app.db.run("UPDATE passes SET until=? WHERE id=? AND until>?", now, pid, now)
    s, z = app.engine.staff.get(p["staff_id"]), app.engine.zones.get(p["zone_id"])
    return changed(app, user, f"Ended the permission for {s and s['name']} in {z and z['name']}")


# ---------- reports ----------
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


# ---------- administration ----------
@route("GET", "/api/messages", "admin")
def messages(app, user, q, d):
    """What arrives from every gateway. The text of messages is kept only while somebody looks at this page."""
    return app.monitor(time.time())


@route("GET", "/api/available", "admin")
def available(app, user, q, d):
    """How gateways reach this program, and those that try to but are not connected yet."""
    conf, link = app.mqtt_conf(), app.link
    return {"mqtt": conf | {"password": "", "has_password": bool(conf["password"])}, "state": app.mqtt_state(),
            "waiting": link.available(time.time()) if isinstance(link, mqtt.Receiver) else [],
            "senders": app.db.all("SELECT who,name,ts FROM senders ORDER BY name")}


@route("POST", "/api/available", "admin")
def accept(app, user, q, d):
    """From now on, what this gateway sends over MQTT counts. Returns its address, to put it on the plan with."""
    who = str(d.get("who"))
    w = isinstance(app.link, mqtt.Receiver) and app.link.waiting.get(who)
    if not w:
        raise Problem("That gateway is not waiting any more. Check that it is on, and wait until it is listed again.")
    app.db.run("INSERT OR REPLACE INTO senders(who,name,ts) VALUES(?,?,?)", who, w["name"], time.time())
    app.senders = app.senders | {who: w}
    app.link.waiting.pop(who, None)
    return changed(app, user, f"Connected {w['name']} by MQTT") | {"gateway": w["gateway"]}


@route("DELETE", r"/api/senders/([0-9a-f]{64})", "admin")
def forget(app, user, q, d, who):
    s = app.db.one("SELECT * FROM senders WHERE who=?", who)
    if not s:
        raise Problem("That one is not connected any more.", 404)
    app.db.run("DELETE FROM senders WHERE who=?", who)
    app.senders = {w: v for w, v in app.senders.items() if w != who}
    return changed(app, user, f"Disconnected {s['name']} from MQTT")


@route("PUT", "/api/mqtt", "admin")
def save_mqtt(app, user, q, d):
    if d.get("mode") not in ("off", "receive", "read"):
        raise Problem("Choose how messages come in by MQTT.")
    old, new = app.mqtt_conf(), {"mode": d["mode"], "port": int(number(d, "port", 1, 65535)), "tls": bool(d.get("tls"))}
    new |= {"host": text(d, "host", 200, need=d["mode"] == "read"), "topic": text(d, "topic", 200, need=d["mode"] == "read") or mqtt.TOPIC,
            "user": text(d, "user", 200, need=False)}
    if new["host"] and not re.fullmatch(r"[\w.:-]+", new["host"]):
        raise Problem("Enter the broker as a name or an IP address only, like 192.168.1.10.")
    levels = new["topic"].split("/")
    if any("#" in v and (v != "#" or i < len(levels) - 1) or "+" in v and v != "+" for i, v in enumerate(levels)):
        raise Problem("In a topic, + stands for one whole part and # for everything at the end, like /gw/pub/+.")
    # A saved password never goes back to the dashboard, and never to another broker than the one it was entered for.
    same = (old["host"], old["port"], old["user"]) == (new["host"], new["port"], new["user"])
    new["password"] = str(d.get("password") or "")[:200] or (old["password"] if same and not d.get("no_password") else "")
    app.db.put("mqtt", new)
    app.mqtt_on()
    return changed(app, user, {"off": "Turned MQTT off", "receive": f"Let gateways connect by MQTT on port {new['port']}",
                               "read": f"Read from the MQTT broker {new['host']}:{new['port']}"}[new["mode"]])


@route("PUT", "/api/settings", "admin")
def settings(app, user, q, d):
    url = text(d, "phone_alert_url", 300, need=False)
    if url and not re.fullmatch(r"https?://[^/\s]+(/[^/\s]+)*/[A-Za-z0-9_-]{1,64}", url):
        raise Problem("The phone alert address should look like http://192.168.1.10:8090/restaurant.")
    new = {"site_name": text(d, "site_name"), "phone_alert_url": url, "phone_alert_names": bool(d.get("phone_alert_names")),
           "keep_location_days": number(d, "keep_location_days", 1, 365), "keep_violation_days": number(d, "keep_violation_days", 1, 1095),
           "gateway_offline_s": number(d, "gateway_offline_s", 15, 3600), "badge_missing_s": number(d, "badge_missing_s", 60, 7200),
           "badge_height": number(d, "badge_height", 0.2, 2.5)}
    if app.engine.anchors:
        new |= {"report_every_s": number(d, "report_every_s", 1, 600), "report_still_s": number(d, "report_still_s", 1, 3600), "anchor_power": number(d, "anchor_power", -40, 10)}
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
