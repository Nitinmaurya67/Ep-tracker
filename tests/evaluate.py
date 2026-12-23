"""Estimate accuracy, alert speed and false alarms on the simulated floor plan (under a minute):

    python -m tests.evaluate [seed ...]

One run can differ from the next by several points. To compare two settings, use at least 20 seeds for each.
"""
import os
import random
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor

from tracker import seed, simulator
from tracker.db import DB
from tracker.demo import place_gateways, second, teach_all
from tracker.engine import Engine, zone_at

EXTRA = {"a00000000007": ("Dining, window side", 1230, 800), "a00000000008": ("Dining, bar side", 730, 470)}
BASE = time.mktime((2026, 1, 5, 10, 0, 0, 0, 0, -1))
# Where staff who follow the rules go. Kitchen staff cross the dining area to reach the restrooms.
OBEDIENT = {"Kitchen staff": {"Kitchen": 9, "Restrooms": 1}, "Waiter": {"Dining area": 6, "Outdoor seating": 3, "Host desk": 1},
            "Bartender": {"Bar": 8, "Dining area": 2}}


def setup(taught, extra, rng):
    simulator.GATEWAYS.update(list(EXTRA.items())[:extra])
    db = DB(":memory:")
    seed.seed(db)
    place_gateways(db)
    if taught:
        teach_all(db, rng)
    return db


def add_staff(db, i, role):
    mac = f"b{i:011x}"
    db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,"
           "(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", f"P{i}", role, mac)
    return mac


def accuracy(a):
    taught, extra, still, seed_no = a
    rng = random.Random(seed_no)
    db = setup(taught, extra, rng)
    walkers = [simulator.Walker(add_staff(db, i, "Manager"), {z[0]: 1 for z in seed.ZONES}, rng) for i in range(5)]
    eng, uploads = Engine(db), simulator.Uploads(rng, still)
    n = ok = settled = settled_ok = 0
    entered, seen, delays = {}, {}, []
    for t in range(420):
        second(eng, uploads, BASE + t, walkers)
        for i, w in enumerate(walkers):
            z = zone_at(w.x / seed.W, w.y / seed.H, list(eng.zones.values()))
            true = z["id"] if z else None
            if true != entered.get(i, (0,))[0]:
                entered[i] = (true, t)
        for i in range(len(walkers)):
            (true, since), got = entered[i], eng.people[i + 1].zone
            if true is None or t < 30:
                continue
            n, ok = n + 1, ok + (got == true)
            if t - since >= 6:
                settled, settled_ok = settled + 1, settled_ok + (got == true)
            if got == true and seen.get(i) != since:
                seen[i] = since
                delays.append(t - since)
    delays.sort()
    return ok / n, settled_ok / settled, statistics.median(delays), delays[int(len(delays) * .9)]


def alerts(a):
    """Rule-following staff (every alert is false), then staff who wander into places they may not go."""
    good, still, seed_no = a
    rng = random.Random(seed_no)
    db = setup(True, 0, rng)
    everywhere = {z[0]: 1 for z in seed.ZONES if z[0] != "Restrooms"}
    walkers = [simulator.Walker(add_staff(db, i, r), dict(OBEDIENT[r]) if good else everywhere, rng,
                                stay=(60, 240) if good else (30, 60)) for i, r in enumerate(OBEDIENT)]
    eng, uploads, secs = Engine(db), simulator.Uploads(rng, still), 2700 if good else 1200
    zones, entered, late, missed = list(eng.zones.values()), {}, {}, 0
    for t in range(secs):
        second(eng, uploads, BASE + t, walkers)
        for i, w in enumerate(walkers):
            z = zone_at(w.x / seed.W, w.y / seed.H, zones)
            key = z["id"] if z else None
            old = entered.get(i)
            if old is None or old[0] != key:
                if old and not old[2] and old[3] and t - old[1] >= 25:
                    missed += 1
                rule = eng.rules.get((i + 1, key))
                entered[i] = old = [key, t, False, bool(rule and rule["mode"] == "deny")]
            p = eng.people[i + 1]
            if old[3] and not old[2] and p.violation and p.zone == key:
                old[2] = True
                late.setdefault("walled" if z["alert_after"] < 10 else "open", []).append(t - old[1])
    found = db.all("SELECT role_name||' in '||zone_name AS what,COUNT(*) n FROM violations GROUP BY 1")
    return {v["what"]: v["n"] for v in found}, secs * len(walkers) / 3600, late, missed


if __name__ == "__main__":
    seeds = [int(x) for x in sys.argv[1:]] or range(51, 59)
    half = seeds[:max(1, len(seeds) // 2)]
    cases = {(False, 0, 2): "Not taught", (True, 0, 2): "Taught", (True, 0, 5): "Taught, still badges signal every 5 s"}
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        good = [ex.submit(alerts, (True, 2, s)) for s in seeds]
        bad = [ex.submit(alerts, (False, 2, s)) for s in half]
        acc = {(c, s): ex.submit(accuracy, (*c, s)) for c in cases for s in seeds}
        for c, name in cases.items():
            r = [acc[c, s].result() for s in seeds]
            m = [statistics.mean(x[k] for x in r) for k in range(4)]
            print(f"{name}: right {m[0]:.1%} of all seconds, {m[1]:.1%} once 6 s inside; "
                  f"noticed in {m[2]:.1f} s typically, {m[3]:.1f} s for 90%")
        g = [f.result() for f in good]
        print(f"False alarms: {sum(sum(x[0].values()) for x in g)} in {sum(x[1] for x in g):.1f} staff-hours", [x[0] for x in g])
        b = [f.result() for f in bad]
        for kind in ("walled", "open"):
            d = sorted(v for x in b for v in x[2].get(kind, []))
            print(f"Real violations, {kind} areas: {len(d)} alerts, {statistics.median(d):.0f} s typically, "
                  f"{d[int(len(d) * .9)]} s for 90%")
        print("Real violations over 25 s that raised no alert:", sum(x[3] for x in b))
