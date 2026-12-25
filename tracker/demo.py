"""Demo: invented staff and pretend badges, sent through the same gateway intake as real ones."""
import json
import random
import threading
import time
import urllib.request

from . import seed, simulator
from .engine import SPOT_S, Engine

STAFF = [  # name, role, where they tend to go
    ("Asha", "Kitchen staff", {"Kitchen": 8, "Restrooms": 1, "Dining area": 1}),
    ("Bilal", "Kitchen staff", {"Kitchen": 3, "Outdoor seating": 2}),
    ("Chitra", "Waiter", {"Dining area": 5, "Outdoor seating": 3, "Kitchen": 1}),
    ("Dev", "Waiter", {"Dining area": 4, "Outdoor seating": 3, "Bar": 1}),
    ("Esha", "Bartender", {"Bar": 7, "Dining area": 1}),
    ("Farid", "Host", {"Host desk": 6, "Dining area": 2}),
    ("Gita", "Manager", {z[0]: 1 for z in seed.ZONES}),
]


ITEMS = [("Service trolley", {"Kitchen": 3, "Dining area": 5, "Outdoor seating": 1}), ("Toolbox", {"Kitchen": 2, "Bar": 1})]
SWITCH, SOCKET = (446, 804), (668, 952)
CABLES = {  # from the PoE switch along the walls to each gateway, in lanes beside each other (image pixels)
    "Kitchen": [(434, 790), (434, 388), (760, 388)], "Restroom passage": [(442, 790), (442, 396), (1016, 396)],
    "Dining area": [(450, 790), (450, 404), (980, 404)], "Bar": [(458, 790), (458, 620)], "Host desk": [(450, 818), (450, 930)],
    "Outdoor seating": [(434, 818), (434, 966), (1306, 966), (1306, 948), (1622, 948), (1622, 660)],
}


def second(eng, uploads, t, walkers):
    """One simulated second: everyone moves, the gateways send, the engine decides."""
    for w in walkers:
        w.step(1)
    for at, g, heard in uploads.second(t, walkers):
        eng.heard(g, [(mac, r, None) for mac, r in heard], at)
    eng.tick(t)


def place_gateways(db):
    for g, (name, x, y) in simulator.GATEWAYS.items():
        db.run("INSERT INTO gateways(id,mac,name,plan_id,x,y) VALUES(?,?,?,1,?,?)", g, g, name, x / seed.W, y / seed.H)


def lay_cables(db):
    def at(points):
        return json.dumps([[round(x / seed.W, 4), round(y / seed.H, 4)] for x, y in points])
    switch, socket = (db.run("INSERT INTO equipment(plan_id,kind,name,x,y) VALUES(1,?,?,?,?)", kind, name, x / seed.W, y / seed.H)
                      for kind, name, (x, y) in (("switch", "PoE switch", SWITCH), ("power", "Power point", SOCKET)))
    for g, (name, x, y) in simulator.GATEWAYS.items():
        db.run("INSERT INTO cables(plan_id,kind,points,from_ref,to_ref) VALUES(1,'poe',?,?,?)",
               at([SWITCH, *CABLES[name], (x, y)]), f"equipment:{switch}", f"gateway:{g}")
    db.run("INSERT INTO cables(plan_id,kind,points,from_ref,to_ref) VALUES(1,'power',?,?,?)",
           at([SOCKET, (442, 952), (442, 818), SWITCH]), f"equipment:{socket}", f"equipment:{switch}")


def teach_all(db, world, rng, start=0):
    """Stand on marked spots in every area, ten seconds each, as described in the dashboard."""
    mac, t = "0000000000ff", start
    w, eng, uploads = simulator.Teacher(mac, rng, SPOT_S), Engine(db), simulator.Uploads(rng, world)
    for x, y in [m for area in simulator.SPOTS for m in simulator.marks(area)]:
        w.stand(x, y)
        for _ in range(3):                                      # walk there
            t += 1
            second(eng, uploads, t, [w])
        eng.record(mac, t, {"kind": "spot", "plan_id": 1, "x": x / seed.W, "y": y / seed.H})
        while eng.recording:
            t += 1
            second(eng, uploads, t, [w])
    db.run("DELETE FROM settings WHERE key='last_alive'")       # these ticks were pretend time


def prepare(db):
    """Fill an empty database. Returns the building, so that the walkers later are in the one that was taught."""
    seed.seed(db)
    place_gateways(db)
    lay_cables(db)
    rng = random.Random(5)
    world = simulator.World(rng)
    teach_all(db, world, rng, time.time() - 3600)
    db.run("DELETE FROM health")
    for i, (name, role, _) in enumerate(STAFF):
        db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,"
               "(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", name, role, f"d{i:011x}")
    group = db.run("INSERT INTO roles(name,color) VALUES('Equipment','#5d6b1f')")
    for z in db.all("SELECT id,name FROM zones"):
        db.run("INSERT INTO rules VALUES(?,?,?,3)", group, z["id"], "deny" if z["name"] in ("Outdoor seating", "Host desk") else "allow")
    for i, (name, _) in enumerate(ITEMS):
        db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,kind) VALUES(?,?,?,'00:00','23:59','item')", name, group, f"e{i:011x}")
    invent_past(db, random.Random(5))
    return world.open()


def invent_past(db, rng, hours=3, staff=STAFF):
    """Something to look at in the reports and the movement history right after the demo starts."""
    now, zones, found = time.time(), {z["name"]: z for z in db.all("SELECT * FROM zones")}, []
    rules = {(r["role_id"], r["zone_id"]): r for r in db.all("SELECT * FROM rules")}
    with db.tx() as c:
        for s, (_, role, places) in zip(db.all("SELECT * FROM staff WHERE kind='person' ORDER BY id"), staff):
            t, last = now - hours * 3600 + rng.uniform(0, 120), None
            while t < now - 60:
                options = {p: w for p, w in places.items() if p != last}
                last = rng.choices(list(options), list(options.values()))[0]
                z = zones[last]
                mode = rules[s["role_id"], z["id"]]["mode"]
                end = min(now - 60, t + rng.uniform(*((60, 300) if z["private"] else {"allow": (240, 1500), "limit": (15, 55), "deny": (25, 150)}[mode])))
                if not z["private"]:
                    c.execute("INSERT INTO visits(staff_id,zone_id,zone_name,workday,started,ended) VALUES(?,?,?,?,?,?)",
                              (s["id"], z["id"], z["name"], time.strftime("%Y-%m-%d", time.localtime(t)), t, end))
                wait = 25 if z["open"] else 6
                if mode == "deny" and end - t > wait:
                    found.append((s["id"], s["name"], role, z["id"], z["name"], "Not allowed here", t, t + wait, end, end))
                t = end
        for i, v in enumerate(sorted(found, key=lambda v: v[6])):
            told = [("demo", v[7] + 90, *(("genuine", None), ("permitted", "Asked first"), ("false alarm", None))[i % 3])]
            c.execute("INSERT INTO violations(staff_id,staff_name,role_name,zone_id,zone_name,reason,started,alerted,last_seen,ended,"
                      "ack_by,ack_at,outcome,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (*v, *(told[0] if i < len(found) - 3 else (None,) * 4)))


SPARE_GATEWAY, SPARE_BADGE = "b2c3d4e5f601", "c0a1b2c3d4e5"      # to try "Connect" with: on no plan, worn by nobody


def run(app, port, world):
    rng = random.Random()
    first = next(iter(simulator.GATEWAYS))
    device = {"type": "Raw Data", "mac": SPARE_BADGE}

    def send(gateway, items):
        try:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/ingest/{app.key}/{gateway}", json.dumps(items).encode()), timeout=3).close()
        except OSError:
            pass
    walkers = [simulator.Walker(f"d{i:011x}", dict(s[2]), rng, stay=(25, 90)) for i, s in enumerate(STAFF)] + \
        [simulator.Thing(f"e{i:011x}", dict(places), rng, stay=(90, 400), speed=0.7) for i, (_, places) in enumerate(ITEMS)]
    uploads = simulator.Uploads(rng, world)

    def loop():
        t = time.time()
        while app.running:
            t = max(t + 1, time.time() - 5)         # after the PC slept, carry on from now
            for w in walkers:
                w.step(1)
            for at, g, heard in uploads.second(t, walkers):
                time.sleep(max(0, at - time.time()))
                send(g, [{"type": "Raw Data", "mac": mac, "rssi": r} for mac, r in heard] + [device | {"rssi": rng.randint(-46, -40)}] * (g == first))
            if int(t) % 5 == 0:
                send(SPARE_GATEWAY, [])
            time.sleep(max(0, t - time.time()))
    threading.Thread(target=loop, daemon=True).start()
