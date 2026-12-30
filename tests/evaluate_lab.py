"""Estimate accuracy, alert speed and false alarms in the lab, 22 x 7 m, on the radio model (about two minutes):

    python -m tests.evaluate_lab [anchors=8] [pairs=0] [every=10] [still=60] [first=0] [seeds=12]

pairs=1 hangs the anchors face to face instead of on one wall and the other in turn. still: seconds between two reports of a badge
that lies still. first=1: the badge names the five anchors it happened to hear first ("Time Priority" in MOKO's app), not the strongest.

These are estimates from a radio model. Only the walk test on site (Floor plan page, Accuracy) tells the real accuracy.
"""
import json
import math
import os
import random
import statistics
import sys
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor

from tracker import lab, simulator
from tracker.anchors import AnchorEngine
from tracker.db import DB
from tracker.locate import zone_at

BASE = time.mktime((2026, 1, 5, 10, 0, 0, 0, 0, -1))


def walk(job):
    n, pairs, every, still, first, obey, taught, seconds, seed_no = job
    rng, db = random.Random(seed_no), DB(":memory:")
    lab.seed(db)
    db.run("DELETE FROM gateways")
    for i, (x, y) in enumerate(lab.places(n, pairs), 1):
        db.run("INSERT INTO gateways(id,name,plan_id,x,y,height,mac) VALUES(?,?,1,?,?,3,?)", f"anchor{i}", f"Anchor {i}", x / lab.WIDTH, y / lab.DEPTH, f"1-{i}")
    db.put("report_every_s", every)
    db.put("report_still_s", still)
    anchors, world = lab.anchors_of(db), simulator.World(rng, lab.anchors_of(db))
    if taught:
        lab.teach(db, world, rng)
    world.open()
    walkers = []
    for i, (name, role, where) in enumerate(lab.PEOPLE):
        allowed = {a: w for a, w in where.items() if not (role == "Visitor" and a == "Test area") and not (role == "Technician" and a == "Store")}
        places = allowed if obey else {a[0]: 1 for a in lab.AREAS}
        db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,"
               "(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", name, role, f"b{i}")
        walkers.append(lab.Listener(f"b{i}", places, rng, stay=(60, 240) if obey else (30, 90), speed=1.0))
    eng, out = AnchorEngine(db), {"n": 0, "ok": 0, "near": 0, "off": [], "late": [], "missed": 0, "hours": seconds * 5 / 3600, "area": Counter(), "area ok": Counter()}
    zones, due, inside = list(eng.zones.values()), [BASE + rng.uniform(0, every) for _ in walkers], {}
    for s in range(seconds):
        t = BASE + s
        for i, w in enumerate(walkers):
            w.step(1)
            if t >= due[i]:
                eng.report(w.mac, [((f"1-{g[6:]}",), r) for g, r in w.listen(world, anchors, t, first=first)], None, t - .5)
            due[i] = w.next(t, due[i], every, still)
        eng.tick(t)
        for i, w in enumerate(walkers):
            p, x, y = eng.people[i + 1], w.x / simulator.PX_PER_M, w.y / simulator.PX_PER_M
            z = zone_at(x / lab.WIDTH, y / lab.DEPTH, zones)
            if not z:
                continue
            now = inside.get(i)
            if now is None or now["zone"] != z["id"]:
                if now and now["bad"] and not now["told"] and s - now["since"] >= 3 * every:
                    out["missed"] += 1
                rule = eng.rules.get((eng.staff[i + 1]["role_id"], z["id"]))
                inside[i] = now = {"zone": z["id"], "since": s, "told": False, "bad": rule["mode"] == "deny"}
            if now["bad"] and not now["told"] and p.violation and p.zone == z["id"]:
                now["told"] = True
                out["late"].append(s - now["since"])
            if s < 60:
                continue
            out["n"] += 1
            out["ok"] += p.zone == z["id"]
            out["area"][z["name"]] += 1
            out["area ok"][z["name"]] += p.zone == z["id"]
            a = next((a for a in lab.AREAS if p.zone and a[0] == eng.zones[p.zone]["name"]), None)
            out["near"] += bool(a) and a[1] - 1 <= x <= a[2] + 1
            if p.at:
                out["off"].append(math.hypot(p.at[0] - x, p.at[1] - y))
    out["alerts"] = db.one("SELECT COUNT(*) n FROM violations")["n"]
    return out


def ninety(v):
    return sorted(v)[int(len(v) * .9)] if v else math.nan


if __name__ == "__main__":
    given = dict(a.split("=") for a in sys.argv[1:])
    n, pairs, every, seeds = int(given.get("anchors", 8)), given.get("pairs") == "1", float(given.get("every", 10)), int(given.get("seeds", 12))
    still, first = max(every, float(given.get("still", 60))), given.get("first") == "1"
    cases = {"People who go where they may": (True, True, 900), "People who go everywhere": (False, True, 600), "Nothing taught": (True, False, 600)}
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        jobs = {name: [ex.submit(walk, (n, pairs, every, still, first, *case, s)) for s in range(51, 51 + seeds)] for name, case in cases.items()}
        for name, waiting in jobs.items():
            runs = [f.result() for f in waiting]
            total, off = sum(r["n"] for r in runs), [v for r in runs for v in r["off"]]
            each = [100 * r["ok"] / r["n"] for r in runs]
            areas, right = (sum((r[k] for r in runs), Counter()) for k in ("area", "area ok"))
            print(f"\n{name} ({n} anchors{' face to face' if pairs else ''}, a report every {every:g} s, {still:g} s when still{', the first five' if first else ''})\n  right area {statistics.mean(each):.1f}% ±{2 * statistics.stdev(each) / len(each) ** .5:.1f}, "
                  f"right or within 1 m {100 * sum(r['near'] for r in runs) / total:.1f}%, typically {statistics.median(off):.1f} m off, 90% within {ninety(off):.1f} m")
            print("  " + ", ".join(f"{a} {right[a] / areas[a]:.0%}" for a in areas))
            hours = sum(r["hours"] for r in runs)
            late = [v for r in runs for v in r["late"]]
            if cases[name][0]:
                print(f"  false alarms: {sum(r['alerts'] for r in runs)} in {hours:.1f} person-hours")
            else:
                print(f"  real violations: {len(late)} alerts, {statistics.median(late or [math.nan]):.0f} s typically, {ninety(late)} s for 90%; of 3 reports or longer without an alert: {sum(r['missed'] for r in runs)}")
