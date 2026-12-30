"""The lab: a room of 22 x 7 m with anchors on the long walls, badges that listen, and one LoRaWAN gateway (see anchors.py).

seed() is the starting setup of the real lab. The rest is its demo: invented people whose badges listen to pretend anchors and
report through the same intake as real ones. The radio is the same *model* as in simulator.py, not a measurement.
"""
import base64
import json
import math
import random
import threading
import time
import urllib.request

from . import demo, simulator
from .anchors import AnchorEngine, on_walls
from .simulator import PX_PER_M

WIDTH, DEPTH = 22.0, 7.0        # metres
W, H = 2000, round(2000 * DEPTH / WIDTH)
ANCHORS, HEIGHT = 8, 3.0
AREAS = [("Entrance", 0, 4), ("Workbenches", 4, 12), ("Test area", 12, 18), ("Store", 18, 22)]     # examples: name, from, to (metres)
ROLES = [("Engineer", "#0b6e75", {}), ("Technician", "#8a5a00", {"Store": 3}),
         ("Visitor", "#5b4bb5", {"Test area": "deny", "Store": "deny"}), ("Lab manager", "#3d4f52", {})]
HUB = (1.0, 6.4)                # the one gateway


def places(n=ANCHORS, pairs=False):
    return on_walls(n, pairs, WIDTH, DEPTH)


def seed(db):
    """Fill an empty database with the plan, planned places for the anchors, example areas and roles. No people."""
    if db.one("SELECT 1 FROM plans"):
        return
    with db.tx() as c:
        c.execute("INSERT INTO plans(id,name,file,w,h,m_per_px,scale_checked) VALUES(1,'Lab','',?,?,?,1)", (W, H, WIDTH / W))
        zones = {}
        for name, x1, x2 in AREAS:
            a, b = x1 / WIDTH, x2 / WIDTH
            zones[name] = c.execute("INSERT INTO zones(plan_id,name,points,open) VALUES(1,?,?,1)",
                                    (name, json.dumps([[a, 0], [b, 0], [b, 1], [a, 1]]))).lastrowid
        for name, color, rules in ROLES:
            role = c.execute("INSERT INTO roles(name,color) VALUES(?,?)", (name, color)).lastrowid
            for zone, z in zones.items():
                rule = rules.get(zone, "allow")
                c.execute("INSERT INTO rules VALUES(?,?,?,?)", (role, z, *((rule, 3) if isinstance(rule, str) else ("limit", rule))))
        for i, (x, y) in enumerate(places(), 1):
            c.execute("INSERT INTO gateways(id,name,plan_id,x,y,height) VALUES(?,?,1,?,?,?)", (f"anchor{i}", f"Anchor {i}", x / WIDTH, y / DEPTH, HEIGHT))
        c.execute("INSERT INTO equipment(plan_id,kind,name,x,y) VALUES(1,'gateway','LoRaWAN gateway',?,?)", (HUB[0] / WIDTH, HUB[1] / DEPTH))
    for key, value in {"site_name": "Lab", "gateway_offline_s": 900}.items():
        db.put(key, value)


# ---------- the demo ----------
PEOPLE = [  # name, role, where they tend to go
    ("Hari", "Engineer", {"Workbenches": 6, "Test area": 4, "Store": 1}),
    ("Isha", "Engineer", {"Test area": 6, "Workbenches": 3}),
    ("Jatin", "Technician", {"Workbenches": 5, "Store": 2, "Entrance": 1}),
    ("Kavya", "Lab manager", {"Entrance": 3, "Workbenches": 3, "Test area": 2, "Store": 1}),
    ("Visitor 1", "Visitor", {"Entrance": 5, "Workbenches": 3, "Test area": 1}),
]
TROLLEY = ("Instrument trolley", {"Workbenches": 3, "Test area": 3})
MOST_NAMED = 5                  # anchors a badge names in one report: the most that MOKO's LW006 and LW008 can be set to
STILL_S = 30                    # so long without a movement, and a badge counts as lying still: the least that can be set
MISSED = 0.03                   # share of anchors a badge misses while it listens


class Listener(simulator.Walker):
    """Somebody in the lab with a listening badge. Counts in the simulator's pixels, 75 to a metre."""
    def _spot(self, area):
        x1, x2 = next(a[1:] for a in AREAS if a[0] == area)
        return self.rng.uniform(x1 + .6, x2 - .6) * PX_PER_M, self.rng.uniform(.8, DEPTH - .8) * PX_PER_M

    def _way(self, area, spot):
        return [spot]

    quiet = 0                   # seconds since the badge last moved

    def step(self, dt):
        super().step(dt)
        self.quiet = 0 if self.moving else self.quiet + dt

    def next(self, t, due, every, still):
        """When the next report is due, if one was due at `due`. A badge that lies still reports less often, and soon after it moves."""
        if t >= due:
            return t + (still if self.quiet > STILL_S else every)
        return min(due, t + every) if self.quiet == 0 else due

    def listen(self, world, anchors, t, body=True, first=False):
        """One report: [(anchor id, rssi)], the strongest first. `first`: those it happened to hear first instead of the strongest."""
        out = []
        for g, (ax, ay) in anchors.items():
            dx, dy = ax * PX_PER_M - self.x, ay * PX_PER_M - self.y
            loss = 10 * simulator.EXPONENT * math.log10(math.hypot(dx, dy, (HEIGHT - 1.2) * PX_PER_M) / PX_PER_M) + world.loss(g, self.x, self.y, t)
            loss += self.body * (1 - math.cos(math.atan2(dy, dx) - self.facing)) / 2 if body else 0
            rssi = simulator.TX + self.differs - loss + self._echo(g, t) + self.rng.gauss(0, 1.2)
            if self.rng.random() > MISSED and rssi > -96:
                out.append((g, round(rssi)))
        if first:
            out = self.rng.sample(out, min(len(out), MOST_NAMED))
        return sorted(out, key=lambda x: -x[1])[:MOST_NAMED]


class Teacher(Listener):
    """Stands on one marked spot after the other and turns around once on each."""
    def step(self, dt):
        self.facing += 2 * math.pi * dt / 24
        self.x += self.rng.gauss(0, 0.05 * PX_PER_M)
        self.y += self.rng.gauss(0, 0.05 * PX_PER_M)


def anchors_of(db):
    return {g["id"]: (g["x"] * WIDTH, g["y"] * DEPTH) for g in db.all("SELECT * FROM gateways")}


def teach(db, world, rng, start=0, apart=2.4):
    """Stand on marked spots everywhere, as described in the dashboard."""
    badge, t, anchors = "teacher", start, anchors_of(db)
    addresses = {g["id"]: g["mac"] for g in db.all("SELECT id,mac FROM gateways")}
    w, eng = Teacher(badge, {"Entrance": 1}, rng), AnchorEngine(db)
    for _, x1, x2 in AREAS:
        nx, ny = max(1, round((x2 - x1) / apart)), max(1, round(DEPTH / apart))
        for x, y in [(x1 + (i + .5) * (x2 - x1) / nx, (j + .5) * DEPTH / ny) for i in range(nx) for j in range(ny)]:
            w.x, w.y = ((v + rng.gauss(0, .3)) * PX_PER_M for v in (x, y))      # nobody taps the plan exactly
            eng.record(badge, t, {"kind": "spot", "plan_id": 1, "x": x / WIDTH, "y": y / DEPTH})
            while eng.recording:
                t += 1
                w.step(1)
                if int(t) % 8 == 0:
                    eng.report(badge, [((addresses[g],), r) for g, r in w.listen(world, anchors, t)], None, t)
                eng.tick(t)
    db.run("DELETE FROM settings WHERE key='last_alive'")       # these ticks were pretend time


def prepare(db):
    """Fill an empty database for the demo. Returns the room, so that the badges later are in the one that was taught."""
    seed(db)
    db.run("UPDATE gateways SET mac='02000000000'||substr(id,7)")        # invented addresses
    rng = random.Random(7)
    world = simulator.World(rng, anchors_of(db))
    teach(db, world, rng, time.time() - 3600, apart=2.2)        # close enough that every area counts as fully taught
    db.run("DELETE FROM health")
    socket, pc = (db.run("INSERT INTO equipment(plan_id,kind,name,x,y) VALUES(1,?,?,?,?)", kind, name, x / WIDTH, y / DEPTH)
                  for kind, name, x, y in (("power", "Power point", 3.2, 6.8), ("pc", "Tracker PC", 5.6, 6.4)))
    db.run("INSERT INTO cables(plan_id,kind,points,from_ref,to_ref) VALUES(1,'power',?,?,?)",
           json.dumps([[x / WIDTH, y / DEPTH] for x, y in ((3.2, 6.8), (1.0, 6.8), HUB)]), f"equipment:{socket}", "equipment:1")
    db.run("INSERT INTO cables(plan_id,kind,points,from_ref,to_ref) VALUES(1,'power',?,?,?)",
           json.dumps([[x / WIDTH, y / DEPTH] for x, y in ((3.2, 6.8), (5.6, 6.8), (5.6, 6.4))]), f"equipment:{socket}", f"equipment:{pc}")
    for i, (name, role, _) in enumerate(PEOPLE, 1):
        db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,"
               "(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", name, role, f"fe{i:014x}")
    group = db.run("INSERT INTO roles(name,color) VALUES('Equipment','#5d6b1f')")
    for z in db.all("SELECT id,name FROM zones"):
        db.run("INSERT INTO rules VALUES(?,?,?,3)", group, z["id"], "deny" if z["name"] == "Entrance" else "allow")
    db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,kind) VALUES(?,?,?,'00:00','23:59','item')", TROLLEY[0], group, f"fe{len(PEOPLE) + 1:014x}")
    demo.invent_past(db, random.Random(7), staff=PEOPLE)
    return world.open()


SPARE_HUB, SPARE_BADGE = "a840410000000001", "fe000000000000ff"        # the gateway of the demo, and a badge that nobody wears yet


def message(name, badge, heard, addresses, n):
    """The message of a MOKO LW006, as a network server (ChirpStack) without a decoder passes it on: see parser._layout."""
    near = b"".join(bytes([256 + rssi]) + bytes.fromhex(addresses[g]) + bytes(2) for g, rssi in heard)
    data = bytes([95 - int(badge[-2:], 16) % 40, 0, 2, 1, 0, len(near)]) + near         # begins with the battery level
    return {"deviceInfo": {"applicationName": "Lab demo", "deviceName": name, "devEui": badge}, "fCnt": n, "fPort": 8,
            "data": base64.b64encode(data).decode(), "rxInfo": [{"gatewayId": SPARE_HUB, "rssi": -52}]}


def run(app, port, world):
    rng, anchors = random.Random(), anchors_of(app.db)
    addresses = {g["id"]: g["mac"] for g in app.db.all("SELECT id,mac FROM gateways")}
    crowd = [*PEOPLE, (TROLLEY[0], None, TROLLEY[1])]
    walkers = [Listener(f"fe{i:014x}", dict(where), rng, stay=(35, 120) if role else (120, 500), speed=1.0) for i, (_, role, where) in enumerate(crowd, 1)]
    crowd.append(("Badge on the table", None, {}))
    walkers.append(Listener(SPARE_BADGE, {"Entrance": 1}, rng, stay=(1e9, 1e9)))

    def loop():
        t = time.time()
        due = [t + app.engine.every * i / len(walkers) for i in range(len(walkers))]
        count = 0
        while app.running:
            t = max(t + 1, time.time() - 5)             # after the PC slept, carry on from now
            for i, w in enumerate(walkers):
                w.step(1)
                now, due[i] = t >= due[i], w.next(t, due[i], app.engine.every, app.engine.still)
                if not now:
                    continue
                due[i] += rng.uniform(-.4, .4)
                count += 1
                body = message(crowd[i][0], w.mac, w.listen(world, anchors, t, body=crowd[i][1] is not None), addresses, count)
                try:
                    urllib.request.urlopen(urllib.request.Request(
                        f"http://127.0.0.1:{port}{app.at}/ingest/{app.key}?event=up", json.dumps(body).encode()), timeout=3).close()
                except OSError:
                    pass
            time.sleep(max(0, t - time.time()))
    threading.Thread(target=loop, daemon=True).start()
