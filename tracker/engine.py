"""Follows every badge, works out which area it is in and applies the role rules.

Time is always passed in, so the same code runs live, in tests and in accuracy simulations.
"""
import json
import math
import statistics
import threading
from collections import defaultdict, deque
from datetime import datetime, timedelta

from . import learn
from .locate import SILENT, SignalMap, area, metres

LOST_S = 20.0         # no reading for this long: the badge is "not seen"
RECENT_S = 2.0        # a gateway's latest message describes the present for this long
SURE = 0.70           # how sure we must be before saying somebody moved
# Before an alert: how sure to be, how sure to stay, and for how many seconds. Tried out on simulated shifts (README.md):
# at an open edge signals alone cannot tell the sides apart quickly, so there "fairly sure for a while" works better than "very sure once".
WALLED = {"quick": (0.90, 0.80, 0), "normal": (0.95, 0.90, 2), "careful": (0.98, 0.95, 3)}
OPEN = {"quick": (0.80, 0.70, 6), "normal": (0.90, 0.80, 10), "careful": (0.95, 0.80, 12)}
USUAL = {"allow": 1, "limit": 0.5, "deny": 0.25}    # staff mostly are where they may be, so other areas need clearer signals
UPSTAIRS_S = 3.0      # the loudest gateway is on another plan for this long: the badge has moved there
REOPEN_S = 30.0       # leaving and coming straight back continues the same violation
LOW_BATTERY_MV, LOW_BATTERY_SHARE = 2500, 20         # a level of 100 or less is a percentage, see parser.py
OFF_S = 30.0          # no heartbeat for this long: tracking was off (power cut, closed program, sleeping PC)
SPOT_S = 10           # teaching: how long somebody stands on a spot
SPOT_M2 = 5.0         # teaching: one spot for about this much floor
WALKING_S = 6         # walk test: seconds after changing area that do not count
FORGOTTEN_S = 900.0   # walk test: nobody has tapped for this long, so it is over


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


class Badge:
    """What the gateways last told us about one badge.

    A round of messages ends when a gateway that already reported this badge does so again. A badge on the move is
    reported about once a second, one that stands still only every few seconds; rounds make the two comparable.
    """
    def __init__(self):
        self.by = {}                        # gateway id: (when, [rssi]) from its latest message with this badge
        self.newest = -math.inf
        self.walked = 1                     # seconds since the evidence before this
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
        self.plan = None            # the plan (floor) they are on
        self.upstairs = None        # since when another plan's gateway is the loudest
        self.belief = None          # chance per square of that plan, see SignalMap.follow
        self.chance = {}            # {area id: chance}
        self.at = None              # (x, y, radius) in metres
        self.lead = None            # most likely area right now
        self.lead_since = None
        self.certain_since = None   # how long we have been sure enough about this area to raise an alert
        self.visit = None
        self.saved = 0
        self.violation = None
        self.duty_since = None


class Engine:
    """The resort: badges send, gateways on the walls listen. AnchorEngine (anchors.py) is the other way round."""
    anchors = False
    lost_s, recent_s, spot_s, walking_s = LOST_S, RECENT_S, SPOT_S, WALKING_S
    enough = 3, 5                           # signals needed from one gateway: for a taught spot, for a measured distance
    round_size, round_every_s, one_look = 1500, 600, 40     # learn.py: looks at badges for one round, seconds between rounds; see SignalMap

    def __init__(self, db, notify=None):
        self.db, self.notify = db, notify or (lambda kind, data: None)
        self.lock = threading.RLock()
        self.maps, self.map_of = {}, {}     # plan id -> SignalMap, and what it was made from; see map()
        self.heard_of = {}                  # badge id -> Badge
        self.strength = {}                  # badge id -> how likely it is weaker, normal or stronger than usual
        self.gw_up = {}                     # gateway -> since when it has been sending without a long pause
        self.ticked = 0
        self.people = defaultdict(Person)
        self.gw_seen, self.new_gateways = {}, {}
        self.traffic = defaultdict(lambda: deque(maxlen=60))    # gateway -> (when, signals, badges we know) of recent messages
        self.unread = deque(maxlen=5)       # messages the parser could not understand
        self.pairing_until, self.pairing = 0, {}
        self.recording = None               # a taught spot or a measured distance that is being recorded, see record()
        self.recorded = None                # how the last one went
        self.test = None                    # walk test, see start_test()
        self.started = None
        self.trainer = learn.Trainer(self)
        self.quiet_switches = {}            # switches whose gateways have all gone silent, see _health()
        self.alive, self.alive_saved = db.get("last_alive"), 0
        # A restart ends whatever was open, at the last time it was actually observed.
        db.run("UPDATE violations SET ended=last_seen WHERE ended IS NULL")
        self.reload()

    # ---------- configuration ----------
    def reload(self):
        with self.lock:
            self.plans = {p["id"]: p for p in self.db.all("SELECT * FROM plans ORDER BY id")}
            for p in self.plans.values():       # until somebody sets the scale: 25 m wide, a guess that keeps everything working
                p["m_per_px"] = p["m_per_px"] or 25 / p["w"]
            self.zones = {z["id"]: z for z in self.db.all("SELECT * FROM zones")}
            for z in self.zones.values():
                z["points"] = json.loads(z["points"])
            self.gateways = {g["id"]: g for g in self.db.all("SELECT * FROM gateways ORDER BY id")}
            self.gateway_of = {g["mac"]: g["id"] for g in self.gateways.values() if g["mac"]}
            self.roles = {r["id"]: r for r in self.db.all("SELECT * FROM roles")}
            self.rules = {(r["role_id"], r["zone_id"]): r for r in self.db.all("SELECT * FROM rules")}
            self.staff = {s["id"]: s for s in self.db.all("SELECT * FROM staff")}
            self.badges = {s["badge"]: s["id"] for s in self.staff.values() if s["badge"]}
            self.passes = {(p["staff_id"], p["zone_id"]): p["until"] for p in self.db.all("SELECT * FROM passes ORDER BY id")}
            self.conf = self.db.settings()
            self.equipment = {e["id"]: e for e in self.db.all("SELECT * FROM equipment ORDER BY id")}
            self.cables = self.db.all("SELECT * FROM cables ORDER BY id")
            for c in self.cables:
                c["points"] = json.loads(c["points"])
            self.spots = self.db.all("SELECT * FROM spots ORDER BY id")
            for s in self.spots:                # signals of a gateway that has been moved since say nothing any more
                kept = {g: v for g, v in json.loads(s["vec"]).items() if g in self.gateways and self.gateways[g]["moved"] <= s["ts"]}
                s["vec"], s["knew"] = {g: v for g, v in kept.items() if v is not None}, set(kept)
            self.learned = learn.load(self.db, self.gateways) if self.conf["learn"] else {}
            self._forget_old_maps()
            for sid in list(self.people):
                p = self.people[sid]
                if sid not in self.staff:
                    self._leave(p, p.last)
                    del self.people[sid]
                elif p.zone is not None and p.zone not in self.zones:
                    self._leave(p, p.last)
                    p.clear()
            self.heard_of = {b: v for b, v in self.heard_of.items() if b in self.badges or self._busy_with(b)}
            self.strength = {b: v for b, v in self.strength.items() if b in self.badges}

    def on_plan(self, pid):
        """(areas, gateways, taught spots) of one plan."""
        return [[r for r in rows if r["plan_id"] == pid] for rows in (self.zones.values(), self.gateways.values(), self.spots)]

    def _forget_old_maps(self):
        """Drop the signal map of every plan where something it depends on has changed. map() makes a new one."""
        for pid in self.map_of.keys() - self.plans.keys():
            self.maps.pop(pid, None)
            del self.map_of[pid]
        for pid in self.plans:
            made_from = self._made_from(pid)
            if self.map_of.get(pid) != made_from:
                self.map_of[pid] = made_from
                self.maps.pop(pid, None)
                self.trainer.forget(pid)
                for p in (*self.people.values(), *([self.test["person"]] if self.test else [])):
                    if p.plan == pid:
                        p.plan = p.belief = p.at = None

    def _made_from(self, pid):
        """Everything the signal map of this plan depends on."""
        plan, (zones, gateways, spots), learned = self.plans[pid], self.on_plan(pid), self.learned.get(pid, {})
        return json.dumps([plan["w"] * plan["m_per_px"], plan["h"] * plan["m_per_px"], self.conf["badge_height"], self.radio(),
                           [(z["id"], z["points"], bool(z["open"])) for z in zones],
                           [(g["id"], g["x"], g["y"], g["height"], g["at_1m"], g["loss"]) for g in gateways],
                           [(s["x"], s["y"], s["vec"]) for s in spots], learned.get("signals")])

    def make_map(self, pid, signals):
        return SignalMap(self.plans[pid], *self.on_plan(pid), self.conf["badge_height"], **self.radio(), learned=signals, one_look=self.one_look)

    def keep_learned(self, pid, result, plan):
        """The end of a round of learn.py. plan: the new map, or None if the old one stays. Nobody is lost: the squares are the same."""
        self.learned[pid] = result
        self.db.run("INSERT OR REPLACE INTO learned(plan_id,data) VALUES(?,?)", pid, json.dumps(result))
        if plan:
            self.maps[pid], self.map_of[pid] = plan, self._made_from(pid)

    def map(self, pid):
        """The signal map of a plan. Working it out takes up to a second on a slow PC, so it happens only when it is needed."""
        with self.lock:
            if pid not in self.maps:
                self.maps[pid] = self.make_map(pid, self.learned.get(pid, {}).get("signals"))
            return self.maps[pid]

    def radio(self):
        """What else the signal map should know."""
        return {}

    def forecast(self, pid):
        """How well every area of this plan should be recognised, see SignalMap.forecast."""
        plan = self.map(pid)
        plan.expected = plan.expected or plan.forecast()
        return plan.expected

    # ---------- incoming data ----------
    def heard(self, mac, readings, now):
        with self.lock:
            gateway = self.gateway_of.get(mac)
            if gateway:
                if now - self.gw_seen.get(gateway, -math.inf) > 5 * RECENT_S:
                    self.gw_up[gateway] = now
                self.gw_seen[gateway] = now
                self.traffic[gateway].append((now, len(readings), sum(m in self.badges for m, _, _ in readings)))
            else:
                self.new_gateways[mac] = now
            for mac, rssi, batt in readings:
                if now < self.pairing_until:
                    best = self.pairing.get(mac)
                    if best is None or rssi > best[0]:
                        self.pairing[mac] = (rssi, now)
                sid, busy = self.badges.get(mac), self._busy_with(mac)
                if sid is None and not busy:
                    continue        # not one of our badges (a guest's phone, for example): forget it at once
                if sid is not None:
                    self.people[sid].last_heard = now
                    if batt:
                        self.people[sid].battery = batt
                if gateway:
                    if mac not in self.heard_of or now - self.heard_of[mac].newest > self.lost_s:
                        self.heard_of[mac] = Badge()
                    self.heard_of[mac].add(gateway, rssi, now)
                    if self.recording and self.recording["badge"] == mac and now >= self.recording["from"]:
                        self.recording["got"][gateway].append(rssi)

    def _busy_with(self, mac):
        """Is this badge used for teaching, measuring or a walk test right now?"""
        return any(job and job["badge"] == mac for job in (self.recording, self.test))

    def vector(self, badge, now):
        """({gateway id: signal strength}, {gateway id: number of signals}) at this moment; empty if no gateway hears the badge.

        Every gateway sends about once a second, on its own clock, and single signals get lost. So a gateway that did
        not hear the badge counts (as SILENT) only after it stayed silent for two whole rounds. Until then, or when it is
        not sending at all, it is left out: we do not know.
        """
        b, out, count = self.heard_of.get(badge), {}, {}
        if not b or now - b.newest > RECENT_S:
            return out, count
        for g in self.gateways:
            at, q = b.by.get(g, (-math.inf, ()))
            if now - at <= RECENT_S:
                out[g], count[g] = max(SILENT + 1, statistics.fmean(q)), len(q)
            elif now - self.gw_seen.get(g, -math.inf) <= RECENT_S and len(b.rounds) == 3 and max(at, self.gw_up[g]) < b.rounds[0]:
                out[g] = SILENT
        return out, count

    def _follow(self, p, badge, now, role_id=None):
        """Move a person's belief on by one second. False if there is nothing to go by."""
        s = self.staff.get(self.badges.get(badge))
        b = self.heard_of.get(badge)
        vec, count = self.vector(badge, now) if b and b.newest > self.ticked else ({}, {})
        heard = {g: v for g, v in vec.items() if v > SILENT}
        if not heard:
            return False
        loudest = self.gateways[max(heard, key=heard.get)]["plan_id"]
        p.upstairs = None if loudest == p.plan else p.upstairs or now
        if p.belief is None or p.upstairs and now - p.upstairs >= UPSTAIRS_S:
            p.plan, p.belief, p.upstairs = loudest, None, None
        plan = self.map(p.plan)
        if not plan.members:
            return False                        # nobody has drawn an area here yet
        usual = {z: USUAL[self.rules[role_id, z]["mode"]] for z in plan.members if (role_id, z) in self.rules}
        steps = plan.steps(usual)
        belief = plan.follow(p.belief or plan.begin(steps, self.strength.get(badge)), steps, vec, count, b.walked,
                             0 if s and s["kind"] == "item" else plan.body)
        if belief is None:
            return False
        p.belief, p.chance, self.strength[badge] = belief, plan.places(belief), [sum(b) for b in belief]
        if s and s["kind"] == "person" and role_id is not None and self.conf["learn"]:
            if sum(c for z, c in p.chance.items() if self.zones[z]["private"]) > .2:
                self.trainer.pause(s["id"], p.plan)
            else:
                self.trainer.note(s["id"], p.plan, usual, vec, count, b.walked, now)
        return True

    # ---------- once a second ----------
    def tick(self, now):
        with self.lock:
            self._heartbeat(now)
            self.started = self.started or now
            self._record_tick(now)
            for sid, s in self.staff.items():
                self._person(sid, s, now)
            self._test_tick(now)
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
            missed = sum(any(on_shift(s, t) for t in times) for s in self.staff.values() if s["badge"] and s["notice_date"] and s["kind"] == "person")
            self.db.run("INSERT INTO health(kind,ref,label,started,ended) VALUES('tracking off',?,'Whole system',?,?)",
                        str(missed), last, now)
            if missed:
                self.notify("off", {"seconds": now - last, "people": missed})
        if not 0 <= now - self.alive_saved < 10:
            self.alive_saved = now
            self.db.put("last_alive", now)

    def _person(self, sid, s, now):
        p = self.people[sid]
        if s["kind"] == "item":             # a trolley has no shift and needs no notice
            day = datetime.fromtimestamp(now).strftime("%Y-%m-%d") if s["badge"] else None
        else:
            day = on_shift(s, now) if s["badge"] and s["notice_date"] else None
        if day is None:                     # off duty or no written notice: do not track
            self._leave(p, min(now, p.last or now))
            p.clear()
            if not self._busy_with(s["badge"]):
                self.heard_of.pop(s["badge"], None)
            return
        p.duty_since = p.duty_since or now
        if not self._follow(p, s["badge"], now, s["role_id"]):
            if p.last is not None and now - p.last > self.lost_s:
                self._leave(p, p.last)
                p.zone = p.since = p.lead = p.belief = p.at = None
                p.chance = {}
            return
        p.last = now
        lead = max(p.chance, key=p.chance.get)
        if lead != p.lead:
            p.lead, p.lead_since = lead, now
        if lead != p.zone and p.chance[lead] >= SURE:
            self._leave(p, p.lead_since)
            p.zone, p.since, p.visit, p.certain_since = lead, p.lead_since, None, None
        if p.zone is not None and p.zone in self.zones:
            p.at = self.map(p.plan).spot(p.belief, p.zone)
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
        start, keep, wait = self.caution(z)
        sure = p.chance.get(z["id"], 0)
        if sure < keep:
            p.certain_since = None
        elif sure >= start and p.certain_since is None:
            p.certain_since = now
        certain = p.certain_since is not None and now - p.certain_since >= wait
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

    def caution(self, z):
        """(how sure to be before an alert, how sure to stay, for how many seconds) in this area."""
        return (OPEN if z["open"] else WALLED)[z["alert"]]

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
    def _gateway_problems(self, now, bad, unsure):
        for gid, g in self.gateways.items():
            if not g["mac"]:
                continue                        # planned, not bought yet
            if gid not in self.gw_seen:
                unsure.add(("gateway offline", gid))
            since = self.gw_seen.get(gid, self.started)
            if now - since > self.conf["gateway_offline_s"]:
                bad["gateway offline", gid] = g["name"], since

    def _badge_problems(self, now, bad, unsure):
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
            if p.battery and p.battery < (LOW_BATTERY_SHARE if p.battery <= 100 else LOW_BATTERY_MV):
                bad["low battery", str(sid)] = s["name"], now

    def _health(self, now):
        bad = {}                                # (kind, which): name, since when
        unsure = set()                          # not heard since tracking started, which does not fix an open problem
        self._gateway_problems(now, bad, unsure)
        self._badge_problems(now, bad, unsure)
        open_ = {(h["kind"], h["ref"]): h["id"] for h in
                 self.db.all("SELECT id,kind,ref FROM health WHERE ended IS NULL")}
        quiet = self._silent_together(now)
        for key, (label, since) in bad.items():
            if key not in open_:
                self.db.run("INSERT INTO health(kind,ref,label,started) VALUES(?,?,?,?)", *key, label, since)
                switch = next((e for e, gateways in quiet.items() if key[0] == "gateway offline" and key[1] in gateways), None)
                if switch is None:
                    self.notify("health", {"kind": key[0], "label": label})
                elif switch not in self.quiet_switches:     # tell it once, not once for every gateway
                    self.quiet_switches[switch] = quiet[switch]
                    self.notify("health", {"kind": "gateways offline", "label": f"All {len(quiet[switch])} on {self.equipment[switch]['name']}"})
        self.quiet_switches = {e: g for e, g in quiet.items() if e in self.quiet_switches}
        for key, hid in open_.items():
            if key not in bad and key not in unsure:
                self.db.run("UPDATE health SET ended=? WHERE id=?", now, hid)

    def _silent_together(self, now):
        """{switch id: its gateways} for every switch with two or more gateways that all went quiet: then it is not the
        gateways that failed but the switch, or its power."""
        out = {}
        for e in self.equipment.values():
            ends = [{c["from_ref"], c["to_ref"]} for c in self.cables if c["kind"] == "poe"]
            on_it = {r[8:] for refs in ends if f"equipment:{e['id']}" in refs for r in refs if r and r.startswith("gateway:")}
            on_it = {g for g in on_it if g in self.gateways and self.gateways[g]["mac"]}
            if len(on_it) > 1 and all(now - self.gw_seen.get(g, self.started) > self.conf["gateway_offline_s"] / 2 for g in on_it):
                out[e["id"]] = on_it
        return out

    # ---------- teaching and measuring ----------
    def spots_needed(self, zone_id):
        """How many spots make this area well known: one for about 5 square metres, between 2 and 16."""
        plan, z = self.plans[self.zones[zone_id]["plan_id"]], self.zones[zone_id]
        return max(2, min(16, round(area(z["points"]) * plan["w"] * plan["h"] * plan["m_per_px"] ** 2 / SPOT_M2)))

    def not_ready(self, gateways, badge, now):
        """Why a recording would make no sense now, or None. It does while the gateways send."""
        if self.recording:
            return "Another recording is running. Wait a few seconds."
        gateways = [g for g in gateways if g["mac"]]
        if not gateways:
            return "Place at least one gateway on this plan and enter its address first."
        off = [g["name"] for g in gateways if now - self.gw_seen.get(g["id"], 0) > 10]
        return off and (f"No data from {', '.join(off)}. Every gateway must send data while you record. "
                        "Check its power, network cable and filter.") or None

    def record(self, badge, now, job, seconds=None):
        """Collect everything the gateways hear from one badge for some seconds.

        job: {"kind": "spot", "plan_id", "x", "y"} or {"kind": "distance", "gateway_id", "metres", "turned"}
        """
        with self.lock:
            seconds = seconds or self.spot_s
            self.recorded = None
            self.recording = job | {"badge": badge, "from": now, "until": now + seconds, "seconds": seconds, "got": defaultdict(list)}

    def _record_tick(self, now):
        r = self.recording
        if not r or now < r["until"]:
            return
        self.recording, got = None, {g: v for g, v in r["got"].items() if len(v) >= self.enough[0]}
        if r["kind"] == "distance":
            heard = sorted(got.get(r["gateway_id"], []))
            if len(heard) >= self.enough[1]:
                edge = len(heard) // 10             # leave out the oddest tenth at either end
                value = statistics.fmean(heard[edge:len(heard) - edge])
                self.db.run("INSERT INTO distances(gateway_id,metres,rssi,turned,ts) VALUES(?,?,?,?,?)",
                            r["gateway_id"], r["metres"], value, r["turned"], now)
            self.recorded = {"ok": len(heard) >= self.enough[1], "kind": "distance", "signals": len(heard)}
            return
        here = [g for g, x in self.gateways.items() if x["plan_id"] == r["plan_id"]]
        if any(g in got for g in here):
            vec = {g: statistics.fmean(got[g] + self._too_weak(r, g)) for g in here if g in got} | self._unheard(r, [g for g in here if g not in got], now)
            self.db.run("INSERT INTO spots(plan_id,x,y,ts,vec) VALUES(?,?,?,?,?)", r["plan_id"], r["x"], r["y"], now, json.dumps(vec))
        self.recorded = {"ok": any(g in got for g in here), "kind": "spot", "signals": sum(map(len, got.values())),
                         "gateways": sum(g in got for g in here)}
        self.reload()

    def _too_weak(self, recording, gateway):
        """What to count for the signals that were left out because they were too weak. Only the lab has those."""
        return []

    def _unheard(self, recording, others, now):
        """What to note for the gateways that did not hear the badge on a taught spot. One that sent all the time and heard
        nothing tells something too. One that did not send tells nothing, so it is left out."""
        return {g: SILENT for g in others if self.gw_up.get(g, now) <= recording["from"] and now - self.gw_seen.get(g, 0) <= RECENT_S}

    # ---------- walk test ----------
    def start_test(self, badge, now):
        """Somebody walks around and says where they are. Comparing that with what we see gives the real accuracy."""
        with self.lock:
            self.test = {"badge": badge, "from": now, "zone": None, "since": now, "tapped": now, "person": Person(), "rows": {}}

    def test_says(self, zone_id, now):
        with self.lock:
            if self.test:
                self.test["tapped"] = now
                if self.test["zone"] != zone_id:
                    self.test["zone"], self.test["since"] = zone_id, now

    def end_test(self, now, who, keep=True):
        """Stop the walk test and return its result, on record or thrown away."""
        with self.lock:
            rows, self.test = self.test_result(), None
            if keep and rows:
                self.db.run("INSERT INTO tests(ts,who,result) VALUES(?,?,?)", now, who, json.dumps(rows))
                self.db.log(who, "Finished a walk test")
            return rows

    def _test_tick(self, now):
        t = self.test
        if not t:
            return
        s = self.staff.get(self.badges.get(t["badge"]))
        if not s or now - t["tapped"] > FORGOTTEN_S or s["kind"] == "person" and not on_shift(s, now):
            self.end_test(now, "The program")       # a test nobody ends may not go on following its badge
            return
        p = t["person"]
        if self._follow(p, t["badge"], now):
            p.last = now
            lead = max(p.chance, key=p.chance.get)
            if p.chance[lead] >= SURE:
                p.zone = lead
        elif p.last is not None and now - p.last > self.lost_s:
            p.zone = p.belief = None
        if t["zone"] in self.zones and not self.zones[t["zone"]]["private"] and now - t["since"] >= self.walking_s:
            row = t["rows"].setdefault(t["zone"], [0, 0, defaultdict(int)])
            row[0] += 1
            if p.zone == t["zone"]:
                row[1] += 1
            else:
                row[2][p.zone] += 1

    def _test_shown(self):
        z = self.zones.get(self.test["person"].zone)
        return z["id"] if z and not z["private"] else None

    def test_result(self):
        """{area name: [seconds, right, {shown instead: seconds}]}. Private areas stay unnamed."""
        with self.lock:
            name = {z: v["name"] for z, v in self.zones.items() if not v["private"]}
            return {name[z]: [n, ok, {name.get(o, "Not seen"): k for o, k in wrong.items()}]
                    for z, (n, ok, wrong) in (self.test["rows"] if self.test else {}).items() if z in name}

    # ---------- the signals behind it ----------
    def nearby(self, now):
        """Badges heard since somebody pressed "Find badge nearby", the loudest first."""
        with self.lock:
            return [{"badge": m, "rssi": r, "ago": round(now - at)} for m, (r, at) in sorted(self.pairing.items(), key=lambda x: -x[1][0])[:6]]

    def signals(self, sid, now):
        """What each gateway hears from one person or item now, loudest first. Nothing while they are in a private area."""
        with self.lock:
            s, p = self.staff[sid], self.people[sid]
            b = self.heard_of.get(s["badge"])
            if not b or p.zone is None or p.belief is None or self.zones[p.zone]["private"]:
                return []
            out = [{"id": g, "rssi": round(statistics.fmean(q)), "ago": round(max(0, now - at), 1), "formula": self.map(p.plan).formula(self.gateways[g])}
                   for g, (at, q) in b.by.items() if g in self.gateways and now - at <= 2 * self.recent_s and self.gateways[g]["plan_id"] == p.plan]
            return sorted(out, key=lambda r: -r["rssi"])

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
                    status = "no badge" if not s["badge"] else "not seen" if s["kind"] == "item" else \
                        "off duty" if s["notice_date"] else "no notice"
                elif p.zone is None:
                    status = "not seen"
                else:
                    status = "private" if self.zones[p.zone]["private"] else "here"
                x = y = r = None
                if status == "here" and p.at:
                    plan = self.map(p.plan)
                    x, y, r = round(p.at[0] / plan.width, 4), round(p.at[1] / plan.height, 4), round(p.at[2], 1)
                people.append({"id": sid, "name": s["name"], "role_id": s["role_id"], "kind": s["kind"], "status": status,
                               "x": x, "y": y, "radius": r, "sure": round(p.chance.get(p.zone, 0), 2) if status == "here" else None,
                               "zone_id": p.zone if status == "here" else None,
                               "since": p.since if status == "here" else None,
                               "violation": p.violation, "battery": p.battery, "last_heard": p.last_heard})
            return {
                "now": now, "people": people,
                "gateways": [{"id": g, "online": now - self.gw_seen.get(g, 0) <= self.conf["gateway_offline_s"],
                              "last": self.gw_seen.get(g), "rate": self._rate(g, now)} for g in self.gateways],
                "new_gateways": [g for g, t in self.new_gateways.items()
                                 if now - t < 120 and g not in self.gateway_of],
                "recording": self.recording and {k: v for k, v in self.recording.items() if k not in ("badge", "got", "from", "until")}
                | {"left": max(0, round(self.recording["until"] - now)), "signals": sum(map(len, self.recording["got"].values()))},
                "recorded": self.recorded, "training": self.trainer.state(),
                "quiet_switches": sorted(self.quiet_switches),
                "test": self.test and {"zone": self.test["zone"], "shown": self._test_shown(), "rows": self.test_result(),
                                       "walking": max(0, round(self.test["since"] + self.walking_s - now)), "seconds": round(now - self.test["from"])},
                "alerts": self._alerts(),
                "passes": self.db.all("SELECT p.id,p.until,s.name,z.name AS zone_name FROM passes p JOIN staff s ON s.id=p.staff_id "
                                      "JOIN zones z ON z.id=p.zone_id WHERE p.until>? ORDER BY p.until", now),
                "health": self.db.all("SELECT * FROM health WHERE ended IS NULL ORDER BY started DESC"),
                "running_since": self.started,
                "was_off": self.db.one("SELECT id,started,ended,ref AS people FROM health WHERE kind='tracking off' "
                                       "AND ended>? ORDER BY id DESC LIMIT 1", now - 7 * 86400),
            }

    def _rate(self, gateway, now):
        """Signals per second from one gateway over the last ten seconds."""
        return round(sum(n for at, n, _ in self.traffic[gateway] if now - at <= 10) / 10, 1)
