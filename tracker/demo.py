"""Demo: invented staff and pretend badges, sent through the same gateway intake as real ones."""
import json
import random
import threading
import time
import urllib.request

from . import seed, simulator
from .engine import Engine

STAFF = [  # name, role, where they tend to go
    ("Asha", "Kitchen staff", {"Kitchen": 8, "Restrooms": 1, "Dining area": 1}),
    ("Bilal", "Kitchen staff", {"Kitchen": 3, "Outdoor seating": 2}),
    ("Chitra", "Waiter", {"Dining area": 5, "Outdoor seating": 3, "Kitchen": 1}),
    ("Dev", "Waiter", {"Dining area": 4, "Outdoor seating": 3, "Bar": 1}),
    ("Esha", "Bartender", {"Bar": 7, "Dining area": 1}),
    ("Farid", "Host", {"Host desk": 6, "Dining area": 2}),
    ("Gita", "Manager", {z[0]: 1 for z in seed.ZONES}),
]


def second(eng, uploads, t, walkers):
    """One simulated second: everyone moves, the gateways send, the engine decides."""
    for w in walkers:
        w.step(1)
    for at, g, heard in uploads.second(t, walkers):
        eng.heard(g, [(mac, r, None) for mac, r in heard], at)
    eng.tick(t)


def place_gateways(db):
    for g, (name, x, y) in simulator.GATEWAYS.items():
        db.run("INSERT INTO gateways VALUES(?,?,1,?,?)", g, name, x / seed.W, y / seed.H)


def teach_all(db, rng, start=0):
    mac = "0000000000ff"
    for z in db.all("SELECT id,name FROM zones"):
        w = simulator.Walker(mac, {z["name"]: 1}, rng, stay=(1, 4), speed=0.8)
        eng, uploads, t = Engine(db), simulator.Uploads(rng), start
        eng.start_teach(z["id"], mac, start)
        while eng.teach:
            t += 1
            second(eng, uploads, t, [w])
    db.run("DELETE FROM settings WHERE key='last_alive'")       # these ticks were pretend time


def prepare(db):
    seed.seed(db)
    place_gateways(db)
    teach_all(db, random.Random(5), time.time() - 3600)
    db.run("DELETE FROM health")
    for i, (name, role, _) in enumerate(STAFF):
        db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,"
               "(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", name, role, f"d{i:011x}")
    invent_past(db, random.Random(5))


def invent_past(db, rng, hours=3):
    """Something to look at in the reports and the movement history right after the demo starts."""
    now, zones, found = time.time(), {z["name"]: z for z in db.all("SELECT * FROM zones")}, []
    rules = {(r["role_id"], r["zone_id"]): r for r in db.all("SELECT * FROM rules")}
    with db.tx() as c:
        for s, (_, role, places) in zip(db.all("SELECT * FROM staff ORDER BY id"), STAFF):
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
                if mode == "deny" and end - t > z["alert_after"] + 3:
                    found.append((s["id"], s["name"], role, z["id"], z["name"], "Not allowed here", t, t + z["alert_after"] + 2, end, end))
                t = end
        for i, v in enumerate(sorted(found, key=lambda v: v[6])):
            told = [("demo", v[7] + 90, *(("genuine", None), ("permitted", "Carried chairs outside"), ("false alarm", None))[i % 3])]
            c.execute("INSERT INTO violations(staff_id,staff_name,role_name,zone_id,zone_name,reason,started,alerted,last_seen,ended,"
                      "ack_by,ack_at,outcome,note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (*v, *(told[0] if i < len(found) - 3 else (None,) * 4)))


def run(app, port):
    rng = random.Random()
    walkers = [simulator.Walker(f"d{i:011x}", dict(s[2]), rng, stay=(25, 90)) for i, s in enumerate(STAFF)]

    uploads = simulator.Uploads(rng)

    def loop():
        t = time.time()
        while app.running:
            t = max(t + 1, time.time() - 5)         # after the PC slept, carry on from now
            for w in walkers:
                w.step(1)
            for at, g, heard in uploads.second(t, walkers):
                time.sleep(max(0, at - time.time()))
                items = [{"type": "Raw Data", "mac": mac, "rssi": r} for mac, r in heard]
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{port}/ingest/{app.key}/{g}", json.dumps(items).encode()), timeout=3).close()
                except OSError:
                    pass
            time.sleep(max(0, t - time.time()))
    threading.Thread(target=loop, daemon=True).start()
