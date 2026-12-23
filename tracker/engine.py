"""Works out which area each badge is in and applies the role rules.

Time is always passed in, so the same code runs live, in tests and in accuracy simulations.
"""
import json
import math
import statistics
import threading
from collections import defaultdict, deque
from datetime import datetime, timedelta

LOST_S = 20.0         # no reading for this long: the badge is "not seen"
FLOOR = -100.0        # value used when a gateway cannot hear the badge
RECENT_S = 2.0        # a gateway's latest message describes the present for this long
CLIP_DB = 18.0        # one odd reading can never count for more than this
SPREAD_DB = 3.5       # normal variation between two readings taken in the same spot
TRUST = 0.35          # consecutive seconds are not independent, so each counts for less
MOVE = 0.03           # chance per second that somebody changes area
SURE = 0.70           # how sure we must be before saying somebody moved
NEAREST_DB = 5.0      # nearest-gateway mode: decibels that count as one step of evidence
OPEN_AREA_S = 10      # an alert delay this long or longer marks an open area next to another one
STRICT = (0.95, 0.80) # open areas: certainty needed to start / to keep counting towards an alert
QUICK = (0.70, 0.50)  # rooms with walls
OTHER_PLAN = 10.0     # evidence against areas on a plan that is not the loudest
REOPEN_S = 30.0       # leaving and coming straight back continues the same violation
LOW_BATTERY_MV = 2500
OFF_S = 30.0          # no heartbeat for this long: tracking was off (power cut, closed program, sleeping PC)


def inside(x, y, poly):
    hit, j = False, len(poly) - 1
    for i in range(len(poly)):
        (xi, yi), (xj, yj) = poly[i], poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            hit = not hit
        j = i
    return hit


def area(poly):
    return abs(sum(poly[i - 1][0] * p[1] - p[0] * poly[i - 1][1] for i, p in enumerate(poly))) / 2


def zone_at(x, y, zones):
    """Smallest area containing the point, so an area drawn inside a bigger one wins."""
    hits = [z for z in zones if inside(x, y, z["points"])]
    return min(hits, key=lambda z: area(z["points"])) if hits else None


def on_shift(staff, now):
    """Return the workday (YYYY-MM-DD) if `now` is inside this person's shift, else None."""
    t = datetime.fromtimestamp(now)
    hm, start, end = t.strftime("%H:%M"), staff["shift_start"], staff["shift_end"]
    if start < end:
        day = t if start <= hm < end else None
    elif hm >= start:                       # overnight shift, before midnight
        day = t
    else:                                   # overnight shift, after midnight
        day = t - timedelta(days=1) if hm < end else None
    if day is None or str(day.isoweekday()) not in staff["days"]:
        return None
    return day.strftime("%Y-%m-%d")


# How well two signal strengths (whole -dBm) match. A table, because this is needed for every badge, taught sample and
# gateway, every second.
MATCH = [[math.exp(-min((a - b) ** 2, CLIP_DB ** 2) / (2 * SPREAD_DB ** 2)) for b in range(128)] for a in range(128)]


def likelihoods(row, prints):
    """{zone_id: log likelihood} of one second of signal, given the samples taught for each area.

    `row` has one signal strength per gateway, or None if it is not known: that says nothing for or against any area.
    `prints` has for every area one column per gateway, in the same order: its strength in each sample, as bytes (-dBm).
    """
    known, out = [(i, MATCH[round(-v)].__getitem__) for i, v in enumerate(row) if v is not None], {}
    for zid, columns in prints.items():
        if known and columns and columns[0]:
            matches = map(math.prod, zip(*[map(match, columns[i]) for i, match in known]))
            out[zid] = math.log(max(sum(matches), 1e-300) / len(columns[0]))
    return out


class Badge:
    """What the gateways last told us about one badge.

    A round of messages ends when a gateway that already reported this badge does so again. A badge on the move is
    reported about once a second, one that stands still only every few seconds; rounds make the two comparable.
    """
    def __init__(self):
        self.by = {}                        # gateway id: (when, [rssi]) from its latest message with this badge
        self.newest = -math.inf
        self.rounds = deque(maxlen=3)       # when the two rounds before the current one began, and the current one
        self.told = set()                   # gateways that reported it in the current round

    def add(self, gateway, rssi, now):
        if self.by.get(gateway, (None,))[0] != now:         # a new message replaces the one before
            if gateway in self.told or not self.rounds:
                self.rounds.append(now)
                self.told.clear()
            self.told.add(gateway)
            self.by[gateway] = now, []
        self.newest = now
        if len(self.by[gateway][1]) < 40:
            self.by[gateway][1].append(rssi)


class Person:
    """Live, in-memory state for one staff member."""
    def __init__(self):
        self.clear()
        self.last_heard = None
        self.battery = None

    def clear(self):
        self.zone = None            # confirmed area id
        self.since = None
        self.last = None            # last time the badge was located
        self.belief = {}            # {area id: probability}
        self.lead = None            # most likely area right now
        self.lead_since = None
        self.certain_since = None   # how long we have been sure enough about this area to raise an alert
        self.visit = None
        self.saved = 0
        self.violation = None
        self.duty_since = None


class Engine:
    def __init__(self, db, notify=None):
        self.db, self.notify = db, notify or (lambda kind, data: None)
        self.lock = threading.RLock()
        self.heard_of = {}                  # badge id -> Badge
        self.gw_up = {}                     # gateway -> since when it has been sending without a long pause
        self.ticked = 0
        self.people = defaultdict(Person)
        self.gw_seen, self.new_gateways = {}, {}
        self.unread = deque(maxlen=5)       # messages the parser could not understand
        self.pairing_until, self.pairing = 0, {}
        self.teach = None                   # {zone_id, badge, until, last}
        self.started = None
        self.alive, self.alive_saved = db.get("last_alive"), 0
        # A restart ends whatever was open, at the last time it was actually observed.
        db.run("UPDATE violations SET ended=last_seen WHERE ended IS NULL")
        self.reload()

    # ---------- configuration ----------
    def reload(self):
        with self.lock:
            self.zones = {z["id"]: z for z in self.db.all("SELECT * FROM zones")}
            for z in self.zones.values():
                z["points"] = json.loads(z["points"])
            if self.teach and self.teach["zone_id"] not in self.zones:
                self.teach = None               # that area was just deleted
            self.gateways = {g["id"]: g for g in self.db.all("SELECT * FROM gateways")}
            self.roles = {r["id"]: r for r in self.db.all("SELECT * FROM roles")}
            self.rules = {(r["role_id"], r["zone_id"]): r for r in self.db.all("SELECT * FROM rules")}
            self.staff = {s["id"]: s for s in self.db.all("SELECT * FROM staff")}
            self.badges = {s["badge"]: s["id"] for s in self.staff.values() if s["badge"]}
            self.passes = {(p["staff_id"], p["zone_id"]): p["until"] for p in self.db.all("SELECT * FROM passes ORDER BY id")}
            self.conf = self.db.settings()
            self.order = defaultdict(list)          # plan id -> its gateway ids, in a fixed order
            for g in sorted(self.gateways):
                self.order[self.gateways[g]["plan_id"]].append(g)
            moved = self.db.get("gateways_changed") or 0
            walks, newest = defaultdict(list), defaultdict(float)
            for f in self.db.all("SELECT zone_id,ts,vec FROM fingerprints ORDER BY id"):
                walks[f["zone_id"]].append(json.loads(f["vec"]))
                newest[f["zone_id"]] = max(newest[f["zone_id"]], f["ts"])
            self.stale = {zid for zid in newest if newest[zid] < max(self.zones[zid]["shape_changed"], moved)}
            self.on_plan = defaultdict(list)
            for zid, z in self.zones.items():
                self.on_plan[z["plan_id"]].append(zid)
            # Compare only gateways that were working while every area of the plan was taught. Any other would count
            # against the areas that do not know it; those need to be taught again before it can be used.
            self.prints, self.compare = {}, {}
            for plan, ids in self.order.items():
                has = {z: [g for g in ids if sum(g in vec for vec in walks[z]) > len(walks[z]) / 2]
                       for z in self.on_plan[plan] if z in walks}
                self.stale |= {z for z, gs in has.items() if gs != ids}
                self.compare[plan] = both = [g for g in ids if all(g in gs for gs in has.values())]
                for z in has:
                    full = [vec for vec in walks[z] if all(g in vec for g in both)]
                    self.prints[z] = [bytes([round(-vec[g]) for vec in full]) for g in both] if full else []
            self.gw_zone = {}
            for g in self.gateways.values():
                z = zone_at(g["x"], g["y"], [z for z in self.zones.values() if z["plan_id"] == g["plan_id"]])
                self.gw_zone[g["id"]] = z["id"] if z else None
            # Taught samples take over once every area with a gateway has them. An area drawn later is simply
            # not detected until it is taught; it must not make the rest of the plan less accurate.
            main = {p: {self.gw_zone[g] for g in ids} - {None} for p, ids in self.order.items()}
            self.taught = {p for p, zs in main.items() if zs and all(self.prints.get(z) for z in zs)}
            for sid in list(self.people):
                p = self.people[sid]
                if sid not in self.staff:
                    del self.people[sid]
                elif p.zone is not None and p.zone not in self.zones:
                    self._leave(p, p.last)
                    p.clear()
            self.heard_of = {b: v for b, v in self.heard_of.items() if b in self.badges}

    # ---------- incoming data ----------
    def heard(self, gateway, readings, now):
        with self.lock:
            if gateway in self.gateways:
                if now - self.gw_seen.get(gateway, -math.inf) > 5 * RECENT_S:
                    self.gw_up[gateway] = now
                self.gw_seen[gateway] = now
            else:
                self.new_gateways[gateway] = now
            for mac, rssi, batt in readings:
                if now < self.pairing_until:
                    best = self.pairing.get(mac)
                    if best is None or rssi > best[0]:
                        self.pairing[mac] = (rssi, now)
                sid = self.badges.get(mac)
                teaching = self.teach and self.teach["badge"] == mac
                if sid is None and not teaching:
                    continue        # not a staff badge (a guest's phone, for example): forget it at once
                if sid is not None:
                    self.people[sid].last_heard = now
                    if batt:
                        self.people[sid].battery = batt
                if gateway in self.gateways:
                    if mac not in self.heard_of or now - self.heard_of[mac].newest > LOST_S:
                        self.heard_of[mac] = Badge()
                    self.heard_of[mac].add(gateway, rssi, now)

    def vector(self, badge, now, patient=True):
        """{gateway id: signal strength} at this moment, or {} if no gateway hears the badge.

        Every gateway sends about once a second, on its own clock, and single signals get lost. So a gateway that did
        not hear the badge counts (as FLOOR) only after it stayed silent for two whole rounds. Until then, or when it is
        not sending at all, it is left out: we do not know.
        """
        b, out = self.heard_of.get(badge), {}
        if not b or now - b.newest > RECENT_S:
            return out
        for g in self.gateways:
            at, q = b.by.get(g, (-math.inf, ()))
            if now - at <= RECENT_S:
                out[g] = max(FLOOR, statistics.fmean(q))
            elif now - self.gw_seen.get(g, -math.inf) <= RECENT_S:
                if not patient or len(b.rounds) == 3 and max(at, self.gw_up[g]) < b.rounds[0]:
                    out[g] = FLOOR
        return out

    def evidence(self, vec):
        """{area id: log likelihood} for this second's signals, looking at the plan heard loudest."""
        if not vec:
            return {}
        plan = self.gateways[max(vec, key=vec.get)]["plan_id"]
        if plan in self.taught:
            ev = likelihoods([vec.get(g) for g in self.compare[plan]],
                             {z: self.prints[z] for z in self.on_plan[plan] if z in self.prints})
        else:
            best, unknown = {}, set()
            for gw in self.order[plan]:
                zid = self.gw_zone.get(gw)
                if zid is not None and gw in vec:
                    best[zid] = max(best.get(zid, FLOOR), vec[gw])
                elif zid is not None:
                    unknown.add(zid)
            for zid in unknown if best else ():     # nothing heard from there lately, so it cannot be ruled out
                best[zid] = max(best.values())
            ev = {z: r / NEAREST_DB for z, r in best.items()}
        if ev:
            far = max(ev.values()) - OTHER_PLAN
            ev.update({z: far for z in self.zones if z not in ev and self.zones[z]["plan_id"] != plan})
        return ev

    def believe(self, belief, vec):
        """Update {area id: probability}: people mostly stay put, and each second adds a little evidence."""
        ev = self.evidence(vec)
        if not ev:
            return {}
        n, top = len(ev), max(ev.values())
        total = sum(belief.get(z, 0) for z in ev)
        out = {}
        for z, v in ev.items():
            prior = belief.get(z, 0) / total if total else 1 / n
            prior = prior * (1 - MOVE) + (1 - prior) * MOVE / max(n - 1, 1)
            out[z] = prior * math.exp((v - top) * TRUST)
        total = sum(out.values())
        return {z: v / total for z, v in out.items()}

    # ---------- once a second ----------
    def tick(self, now):
        with self.lock:
            self._heartbeat(now)
            self.started = self.started or now
            self._teach_tick(now)
            for sid, s in self.staff.items():
                self._person(sid, s, now)
            self.ticked = now
            self._health(now)
            if now > self.pairing_until:
                self.pairing.clear()

    def _heartbeat(self, now):
        """Put any time without tracking on record, so that missing data is never mistaken for a missing person."""
        last, self.alive = self.alive, now
        if last is not None and abs(now - last) > OFF_S:
            for p in self.people.values():      # the PC slept: nobody may appear to have stayed put all that time
                self._leave(p, p.last or last)
                p.clear()
            self.gw_seen.clear()                # give gateways a moment to report before calling them offline
            self.heard_of.clear()
            self.started = now
        if last is not None and now - last > OFF_S:     # and not just a clock that was set back
            seen = self.db.one("SELECT MAX(t) AS t FROM (SELECT MAX(ended) AS t FROM visits UNION SELECT MAX(last_seen) FROM violations)")["t"]
            if seen and last < seen < now:      # after a restart: written down later than the last heartbeat
                last = seen
            times = [*range(int(max(last, now - 7 * 86400)), int(now), 600), now]
            missed = sum(any(on_shift(s, t) for t in times) for s in self.staff.values() if s["badge"] and s["notice_date"])
            self.db.run("INSERT INTO health(kind,ref,label,started,ended) VALUES('tracking off',?,'Whole system',?,?)",
                        str(missed), last, now)
            if missed:
                self.notify("off", {"seconds": now - last, "people": missed})
        if not 0 <= now - self.alive_saved < 10:
            self.alive_saved = now
            self.db.put("last_alive", now)

    def _person(self, sid, s, now):
        p = self.people[sid]
        day = on_shift(s, now) if s["badge"] and s["notice_date"] else None
        if day is None:                     # off duty or no written notice: do not track
            self._leave(p, min(now, p.last or now))
            p.clear()
            self.heard_of.pop(s["badge"], None)
            return
        p.duty_since = p.duty_since or now
        b = self.heard_of.get(s["badge"])
        vec = self.vector(s["badge"], now) if b and b.newest > self.ticked else {}
        belief = self.believe(p.belief, vec) if vec else {}
        if not belief:
            if p.last is not None and now - p.last > LOST_S:
                self._leave(p, p.last)
                p.zone = p.since = p.lead = None
                p.belief = {}
            return
        p.last, p.belief = now, belief
        lead = max(belief, key=belief.get)
        if lead != p.lead:
            p.lead, p.lead_since = lead, now
        if lead != p.zone and belief[lead] >= SURE:
            self._leave(p, p.lead_since)
            p.zone, p.since, p.visit, p.certain_since = lead, p.lead_since, None, None
        if p.zone is not None and p.zone in self.zones:
            self._stay(p, sid, s, day, now)

    def _stay(self, p, sid, s, day, now):
        z = self.zones[p.zone]
        if z["private"]:
            return                          # never written down, never a violation
        if p.visit is None:
            p.visit = self.db.run(
                "INSERT INTO visits(staff_id,zone_id,zone_name,workday,started,ended) VALUES(?,?,?,?,?,?)",
                sid, z["id"], z["name"], day, p.since, now)
            p.saved = now
        elif now - p.saved >= 10:
            self.db.run("UPDATE visits SET ended=? WHERE id=?", now, p.visit)
            p.saved = now
        rule, until = self.rules.get((s["role_id"], z["id"])), self.passes.get((sid, z["id"]), 0)
        mode = rule["mode"] if rule and now >= until else "allow"
        begun = max(p.since, until)         # time a manager allowed does not count
        start, keep = STRICT if z["alert_after"] >= OPEN_AREA_S else QUICK
        sure = p.belief.get(z["id"], 0)
        if sure < keep:
            p.certain_since = None
        elif sure >= start and p.certain_since is None:
            p.certain_since = now
        certain = p.certain_since is not None and now - p.certain_since >= z["alert_after"]
        broken = (mode == "deny" and (certain or p.violation is not None)) or \
                 (mode == "limit" and now - begun >= rule["minutes"] * 60)
        if not broken:
            if p.violation:                 # allowed, or the rule was relaxed, while they were inside
                self.db.run("UPDATE violations SET ended=? WHERE id=?", now, p.violation)
                p.violation = None
        elif p.violation:
            self.db.run("UPDATE violations SET last_seen=? WHERE id=?", now, p.violation)
        else:
            reason = "Stayed too long" if mode == "limit" else "Allowed time is over" if until > p.since else "Not allowed here"
            self._open_violation(p, sid, s, z, reason, begun, until, now)

    def _open_violation(self, p, sid, s, z, reason, begun, until, now):
        # One that was answered with "allow for 30 minutes" stays closed: what happens afterwards is a new violation.
        old = self.db.one("SELECT id FROM violations WHERE staff_id=? AND zone_id=? AND ended>=? AND (ack_at IS NULL OR ended>=?) "
                          "ORDER BY id DESC LIMIT 1", sid, z["id"], now - REOPEN_S, until)
        if old:
            self.db.run("UPDATE violations SET ended=NULL,last_seen=? WHERE id=?", now, old["id"])
            p.violation = old["id"]
            return
        role = self.roles[s["role_id"]]["name"]
        p.violation = self.db.run(
            "INSERT INTO violations(staff_id,staff_name,role_name,zone_id,zone_name,reason,started,alerted,last_seen)"
            " VALUES(?,?,?,?,?,?,?,?,?)", sid, s["name"], role, z["id"], z["name"], reason, begun, now, now)
        self.notify("violation", {"id": p.violation, "name": s["name"], "role": role,
                                  "zone": z["name"], "reason": reason})

    def _leave(self, p, at):
        if p.visit:
            self.db.run("UPDATE visits SET ended=MAX(started,?) WHERE id=?", at, p.visit)
            p.visit = None
        if p.violation:
            self.db.run("UPDATE violations SET ended=MAX(alerted,?),last_seen=MAX(alerted,?) WHERE id=?",
                        at, at, p.violation)
            p.violation = None

    def save_visits(self):
        """Write down how long everyone has been where they are now (otherwise saved every 10 seconds)."""
        with self.lock:
            for p in self.people.values():
                if p.visit:
                    self.db.run("UPDATE visits SET ended=MAX(ended,?) WHERE id=?", p.last, p.visit)

    # ---------- device health ----------
    def _health(self, now):
        bad = {}                                # (kind, which): name, since when
        unsure = set()                          # not heard since tracking started, which does not fix an open problem
        for gid, g in self.gateways.items():
            if gid not in self.gw_seen:
                unsure.add(("gateway offline", gid))
            since = self.gw_seen.get(gid, self.started)
            if now - since > self.conf["gateway_offline_s"]:
                bad["gateway offline", gid] = g["name"], since
        for sid, s in self.staff.items():
            p = self.people[sid]
            if p.duty_since is None:
                continue
            if (p.last_heard or 0) < self.started:
                unsure.add(("badge not seen", str(sid)))
            if not p.battery:
                unsure.add(("low battery", str(sid)))
            since = max(p.last_heard or 0, p.duty_since)
            if now - since > self.conf["badge_missing_s"]:
                bad["badge not seen", str(sid)] = s["name"], since
            if p.battery and p.battery < LOW_BATTERY_MV:
                bad["low battery", str(sid)] = s["name"], now
        open_ = {(h["kind"], h["ref"]): h["id"] for h in
                 self.db.all("SELECT id,kind,ref FROM health WHERE ended IS NULL")}
        for key, (label, since) in bad.items():
            if key not in open_:
                self.db.run("INSERT INTO health(kind,ref,label,started) VALUES(?,?,?,?)", *key, label, since)
                self.notify("health", {"kind": key[0], "label": label})
        for key, hid in open_.items():
            if key not in bad and key not in unsure:
                self.db.run("UPDATE health SET ended=? WHERE id=?", now, hid)

    # ---------- teaching ----------
    def teach_seconds(self, zone_id):
        """Bigger areas need a longer walk: between 1.5 and 4 minutes."""
        z = self.zones[zone_id]
        largest = max(area(o["points"]) for o in self.zones.values() if o["plan_id"] == z["plan_id"])
        return round(90 + 150 * area(z["points"]) / largest)

    def start_teach(self, zone_id, badge, now, seconds=None):
        with self.lock:
            seconds = seconds or self.teach_seconds(zone_id)
            self.db.run("DELETE FROM fingerprints WHERE zone_id=?", zone_id)
            self.teach = {"zone_id": zone_id, "badge": badge, "from": now, "until": now + seconds,
                          "seconds": seconds, "count": 0}
            self.reload()

    def _teach_tick(self, now):
        t = self.teach
        if not t:
            return
        vec = self.vector(t["badge"], now, patient=False)       # it is on the move and signals all the time
        working = {g for g in self.order[self.zones[t["zone_id"]]["plan_id"]] if now - self.gw_seen.get(g, 0) < 10}
        if vec and working <= vec.keys() and now - t["from"] >= 2:      # a sample with a gap would teach the gap
            self.db.run("INSERT INTO fingerprints(zone_id,ts,vec) VALUES(?,?,?)", t["zone_id"], now, json.dumps(vec))
            t["count"] += 1
        if now >= t["until"]:
            self.teach = None
            self.reload()

    def self_check(self):
        """Share of taught samples recognised correctly, per area, judged five seconds at a time.

        A stretch is never compared with samples taken just before or after it, which would flatter the result.
        """
        with self.lock:
            prints = {z: columns for z, columns in self.prints.items() if columns}
        out = {}
        for zid, columns in prints.items():
            good, tries, seen_as, samples = 0, 0, defaultdict(int), list(zip(*columns))
            for i in range(0, len(samples), 5):
                rest = dict(prints)
                rest[zid] = [c[:max(0, i - 5)] + c[i + 10:] for c in columns]
                total = defaultdict(float)
                for sample in samples[i:i + 5]:
                    for z, v in likelihoods([-v for v in sample], rest).items():
                        total[z] += v
                got = max(total, key=total.get) if total else None
                tries += 1
                good += got == zid
                if got != zid:
                    seen_as[got] += 1
            worst = max(seen_as, key=seen_as.get) if seen_as else None
            out[zid] = {"samples": len(samples), "correct": good / tries,
                        "confused_with": self.zones[worst]["name"] if worst in self.zones else None}
        return out

    # ---------- what the dashboard shows ----------
    def _alerts(self):
        """Violations nobody has answered, newest first. Repeats by one person in one area in one shift become one."""
        out = {}
        for v in self.db.all("SELECT * FROM violations WHERE ack_at IS NULL ORDER BY started DESC,id DESC LIMIT 500"):
            s = self.staff.get(v["staff_id"])
            day = s and on_shift(s, v["started"]) or datetime.fromtimestamp(v["started"]).strftime("%Y-%m-%d")
            key = v["staff_id"], v["zone_id"], v["reason"], day
            g = out.setdefault(key, v | {"ids": []})
            g["ids"].append(v["id"])
            g["first"] = v["started"]
        return list(out.values())

    def snapshot(self, now):
        with self.lock:
            people = []
            for sid, s in self.staff.items():
                p = self.people[sid]
                if p.duty_since is None:
                    status = "no badge" if not s["badge"] else "no notice" if not s["notice_date"] else "off duty"
                elif p.zone is None:
                    status = "not seen"
                else:
                    status = "private" if self.zones[p.zone]["private"] else "here"
                people.append({"id": sid, "name": s["name"], "role_id": s["role_id"], "status": status,
                               "zone_id": p.zone if status == "here" else None,
                               "since": p.since if status == "here" else None,
                               "violation": p.violation, "battery": p.battery, "last_heard": p.last_heard})
            return {
                "now": now, "people": people,
                "gateways": [{"id": g, "online": now - self.gw_seen.get(g, 0) <= self.conf["gateway_offline_s"],
                              "last": self.gw_seen.get(g)} for g in self.gateways],
                "new_gateways": [g for g, t in self.new_gateways.items()
                                 if now - t < 120 and g not in self.gateways],
                "teach": self.teach and {"zone_id": self.teach["zone_id"], "count": self.teach["count"],
                                         "left": max(0, round(self.teach["until"] - now))},
                "taught": sorted(self.taught),
                "alerts": self._alerts(),
                "passes": self.db.all("SELECT p.id,p.until,s.name,z.name AS zone_name FROM passes p JOIN staff s ON s.id=p.staff_id "
                                      "JOIN zones z ON z.id=p.zone_id WHERE p.until>? ORDER BY p.until", now),
                "health": self.db.all("SELECT * FROM health WHERE ended IS NULL ORDER BY started DESC"),
                "running_since": self.started,
                "was_off": self.db.one("SELECT id,started,ended,ref AS people FROM health WHERE kind='tracking off' "
                                       "AND ended>? ORDER BY id DESC LIMIT 1", now - 7 * 86400),
            }
