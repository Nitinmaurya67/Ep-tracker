"""Estimate accuracy, alert speed and false alarms on the simulated floor plan (about five minutes):

    python -m tests.evaluate [seed ...]

These are estimates from a radio model. Only the walk test on site (Floor plan page, Accuracy) tells the real accuracy.
One run can differ from the next by several points. To compare two settings, use at least 20 seeds for each.
"""
import math
import os
import random
import statistics
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor

from tracker import seed, simulator
from tracker.db import DB
from tracker.demo import place_gateways, second, teach_all
from tracker.engine import Engine
from tracker.locate import zone_at

BASE = time.mktime((2026, 1, 5, 10, 0, 0, 0, 0, -1))
WARM_UP, SETTLED = 30, 6        # seconds
# Where staff who follow the rules go. Kitchen staff cross the dining area to reach the restrooms.
STAFF = [("Kitchen staff", {"Kitchen": 9, "Restrooms": 1}), ("Waiter", {"Dining area": 6, "Outdoor seating": 3, "Host desk": 1}),
         ("Bartender", {"Bar": 8, "Dining area": 2}), ("Host", {"Host desk": 6, "Dining area": 3}),
         ("Waiter", {"Dining area": 6, "Outdoor seating": 3, "Host desk": 1})]


def near(x, y, zone, metres):
    """Is this place within so many metres of the area?"""
    r = metres * simulator.PX_PER_M
    return any(zone_at((x + r * f * math.cos(a)) / seed.W, (y + r * f * math.sin(a)) / seed.H, [zone])
               for a in (k * math.pi / 8 for k in range(16)) for f in (0, 0.5, 1))


def walk(job):
    """One building with five people. Everything that is counted, for the summary."""
    obey, taught, still, seconds, seed_no = job
    rng = random.Random(seed_no)
    db, world = DB(":memory:"), simulator.World(rng)
    seed.seed(db)
    place_gateways(db)
    if taught:
        teach_all(db, world, rng)
    world.open()
    walkers = []
    for i, (role, usual) in enumerate(STAFF):
        mac = f"b{i:011x}"
        db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,"
               "(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", f"P{i}", role, mac)
        walkers.append(simulator.Walker(mac, dict(usual) if obey else {z: 1 for z in simulator.SPOTS}, rng,
                                        stay=(60, 240) if obey else (30, 60)))
    eng, uploads = Engine(db), simulator.Uploads(rng, world, still)
    names, zones = {z["id"]: z["name"] for z in eng.zones.values()}, list(eng.zones.values())
    out = {"n": Counter(), "ok": Counter(), "settled": Counter(), "settled ok": Counter(), "near": 0, "off": [], "changes": 0,
           "noticed": [], "late": defaultdict(list), "missed": 0, "hours": seconds * len(walkers) / 3600, "mixed": Counter()}
    inside, shown, truth = {}, {}, defaultdict(list)
    for t in range(seconds):
        second(eng, uploads, BASE + t, walkers)
        for i, w in enumerate(walkers):
            z = zone_at(w.x / seed.W, w.y / seed.H, zones)
            true, p = z and z["id"], eng.people[i + 1]
            truth[i + 1].append(true)
            now = inside.get(i)
            if now is None or now["zone"] != true:
                if now and now["forbidden"] and not now["told"] and t - now["since"] >= 25:
                    out["missed"] += 1
                rule = eng.rules.get((i + 1 if i < 4 else 2, true))
                inside[i] = now = {"zone": true, "since": t, "told": False, "noticed": False, "forbidden": bool(rule and rule["mode"] == "deny")}
            if now["forbidden"] and not now["told"] and p.violation and p.zone == true:
                now["told"] = True
                out["late"]["open" if z["open"] else "walled"].append(t - now["since"])
            if true is None or t < WARM_UP:
                continue
            area, right = names[true], p.zone == true
            out["n"][area] += 1
            out["ok"][area] += right
            if t - now["since"] >= SETTLED:
                out["settled"][area] += 1
                out["settled ok"][area] += right
                out["changes"] += not right and shown.get(i) != p.zone
                if not right:
                    out["mixed"][f"{area} shown as {names.get(p.zone, 'not seen')}"] += 1
            shown[i] = p.zone
            if right and not now["noticed"]:
                now["noticed"] = True
                out["noticed"].append(t - now["since"])
            out["near"] += right or p.zone in eng.zones and near(w.x, w.y, eng.zones[p.zone], 1)
            if p.at:
                out["off"].append(math.hypot(p.at[0] - w.x / simulator.PX_PER_M, p.at[1] - w.y / simulator.PX_PER_M))
    out["alerts"] = {v["what"]: v["n"] for v in db.all("SELECT role_name||' in '||zone_name AS what,COUNT(*) n FROM violations GROUP BY 1")}
    out["forecast"] = {names[z]: v["right"] for z, v in eng.map(1).forecast().items()} if taught else {}
    out["late"] = dict(out["late"])
    eng.save_visits()
    out["stays"] = stays(db, truth)
    return out


def stays(db, truth):
    """How many of the written down stays were real, by length. These lengths are used in web/history.js."""
    count, visits = Counter(), db.all("SELECT * FROM visits ORDER BY staff_id,started")
    for before, v, after in zip([None, *visits], visits, [*visits[1:], None]):
        lasted, where = v["ended"] - v["started"], truth[v["staff_id"]][int(v["started"] - BASE):int(v["ended"] - BASE) + 1]
        back = before and after and before["staff_id"] == after["staff_id"] and before["zone_id"] == after["zone_id"]
        kind = "long" if lasted >= 60 else "side trip" if back and lasted < 20 else "brief"
        count[kind] += 1
        count[kind + " real"] += where.count(v["zone_id"]) * 2 >= len(where)
    return count


def ninety(values):
    return sorted(values)[int(len(values) * 0.9)] if values else math.nan


def add(runs, key):
    return sum((r[key] for r in runs), Counter())


def summary(name, runs):
    def share(ok, n):
        each = [100 * sum(r[ok].values()) / max(1, sum(r[n].values())) for r in runs]
        return f"{statistics.mean(each):.1f}%" + (f" ±{2 * statistics.stdev(each) / len(each) ** .5:.1f}" if len(each) > 1 else "")
    n, off, noticed = sum(add(runs, "n").values()), [v for r in runs for v in r["off"]], [v for r in runs for v in r["noticed"]]
    print(f"\n{name}\n  right area: {share('ok', 'n')} of all seconds, {share('settled ok', 'settled')} once {SETTLED} s inside, "
          f"right or within 1 m of it: {100 * sum(r['near'] for r in runs) / n:.1f}%\n"
          f"  position: typically {statistics.median(off):.1f} m off, 90% within {ninety(off):.1f} m; "
          f"a change is noticed after {statistics.median(noticed):.0f} s typically, {ninety(noticed)} s for 90%; "
          f"{sum(r['changes'] for r in runs) / sum(r['hours'] for r in runs):.0f} wrong changes per person and hour")
    ok, of = add(runs, "settled ok"), add(runs, "settled")
    guess = {a: statistics.mean(r["forecast"][a] for r in runs) for a in of if runs[0]["forecast"]}
    print("  per area: " + ", ".join(f"{a} {ok[a] / of[a]:.0%}" + (f" (forecast {guess[a]:.0%})" if guess else "") for a in of))
    kept = add(runs, "stays")
    print("  stays written down that were real: " + ", ".join(f"{kept[k + ' real']} of {kept[k]} {text}" for k, text in (
        ("long", "of a minute or more"), ("brief", "shorter ones"), ("side trip", "under 20 s that came straight back"))))
    print("  mostly mixed up: " + ", ".join(f"{k} {v / sum(of.values()):.1%}" for k, v in add(runs, "mixed").most_common(4)))


CASES = {  # follow the rules, taught, seconds between signals of a still badge, length in seconds
    "Staff who go where they may": (True, True, 2, 900), "Staff who go everywhere": (False, True, 2, 600),
    "Staff who go where they may, nothing taught": (True, False, 2, 600), "Still badges signal only every 5 s": (True, True, 5, 600)}

if __name__ == "__main__":
    picked = [a for a in sys.argv[1:] if not a.isdigit()]       # (for development: only the cases starting with these words)
    seeds = [int(a) for a in sys.argv[1:] if a.isdigit()] or range(51, 63)
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) - 1)) as ex:
        jobs = {name: [ex.submit(walk, (*case, s)) for s in seeds] for name, case in CASES.items()
                if not picked or name in picked}
        for name, waiting in jobs.items():
            runs = [f.result() for f in waiting]
            summary(name, runs)
            hours = sum(r["hours"] for r in runs)
            if CASES[name][0]:
                false = add([{"a": Counter(r["alerts"])} for r in runs], "a")
                print(f"  false alarms: {sum(false.values())} in {hours:.1f} staff-hours {dict(false)}")
                continue
            for kind in ("walled", "open"):
                d = [v for r in runs for v in r["late"].get(kind, [])]
                if d:
                    print(f"  real violations, {kind} areas: {len(d)} alerts, {statistics.median(d):.0f} s typically, {ninety(d)} s for 90%")
            print("  real violations of 25 s or more without an alert:", sum(r["missed"] for r in runs))
