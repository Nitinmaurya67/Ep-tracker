"""The lab: anchors on the walls, and badges that listen.

It is the resort turned around. An anchor (MOKO L04) only calls out its name. A badge listens for a moment every few seconds
and reports, in one message, every anchor it heard and how strong. That message goes through the one LoRaWAN gateway to the
network server and from there to this program. Everything else is shared with the resort: a signal is as strong in one
direction as in the other, so the same map tells where a badge is. A row of the table `gateways` is an anchor here.
"""
import math
import statistics
from collections import defaultdict, deque

from .engine import SILENT, Engine
from .locate import AT_1M, below, expected

TRUST = 1.3             # reports are seconds apart, so each tells more that is new than one of many in a single second
MISSED = 0.15           # a badge listens only for a moment, so an anchor close by can be missing from a report
JUMP = 0.02             # per second: between two reports somebody can have walked right through a small room
MOST_STEPS = 30         # seconds of walking between two reports to work out
SILENT_REPORTS = 20     # an anchor that should be loud was missing from this many reports in a row
LOUD_DB = -80.0         # "should be loud"
LEFT_OUT_DB = 3.0       # an anchor that was left out of a report is on average so much weaker than the weakest one named
LOUDER_DB = 15.0        # ... and so much louder than the weakest one named, if the badge names only the strongest ones
# Before an alert: how sure to be, how sure to stay, and through how many reports in a row. Tried out on simulated visits:
# "fairly sure for a while" found more of the real ones than "very sure once", with as few false alarms.
CAUTION = {"quick": (0.75, 0.50, 2), "normal": (0.75, 0.50, 3), "careful": (0.75, 0.50, 5)}


def on_walls(n, pairs, width, depth):
    """Anchors on the two long walls at equal steps along the room: [(metres from the left, metres from the top)]
    One wall and the other in turn, or in `pairs` face to face. A room deeper than wide has its long walls left and right."""
    if depth > width:
        return [(y, x) for x, y in on_walls(n, pairs, depth, width)]
    steps, off = math.ceil(n / 2) if pairs else n, min(.05, depth / 20)
    return [(((i // 2 if pairs else i) + .5) * width / steps, off if i % 2 == 0 else depth - off) for i in range(n)]


class Heard:
    """The latest report of one badge. Has what the engine wants to know of a Badge.
    cut: None, or the weakest signal named, if the badge may have heard more anchors than it can name (LW006, LW008: five)."""
    def __init__(self, now, by, cut, before):
        self.newest, self.cut = now, cut
        self.by = {g: (now, [rssi]) for g, rssi in by.items()}
        self.walked = max(1, min(MOST_STEPS, round(now - before))) if before else 1


class Caller:
    """When a badge reported lately, and how many anchors it named."""
    def __init__(self):
        self.times, self.sizes, self.loudest = deque(maxlen=12), deque(maxlen=50), None


class AnchorEngine(Engine):
    anchors = True
    enough = 1, 2
    round_size, round_every_s, one_look = 450, 600, 10          # a badge reports only every few seconds

    def __init__(self, db, notify=None):
        self.hub_seen = None                # when anything last came through the gateway
        self.hubs = {}                      # number of a LoRaWAN gateway -> (when a report last came through it, how well it heard that badge)
        self.callers = {}                   # badge id -> Caller, also for badges that are not on the staff page yet
        self.strangers = {}                 # address of an unknown anchor -> (when, signal), only while one is missing on the plan
        self.missed = defaultdict(int)      # anchor -> reports in a row without it, though it should be loud there
        self.hits = defaultdict(lambda: deque(maxlen=60))       # anchor -> was it in the latest reports?
        self.silent = set()
        super().__init__(db, notify)

    def reload(self):
        with self.lock:
            super().reload()
            self.every = every = self.conf["report_every_s"]
            self.still = max(every, self.conf["report_still_s"])        # a badge that lies still reports less often
            self.lost_s, self.recent_s, self.walking_s = max(3.5 * every, 2.5 * self.still) + 5, every + 3, every + 6
            self.quiet_s = max(60, self.lost_s + 2 * every)             # then it is not one badge but the gateway
            self.spot_s = round(max(10, min(90, 2.4 * every)))

    def radio(self):
        return {"trust": TRUST, "missed": MISSED, "jump": JUMP, "at_1m": AT_1M + self.conf["anchor_power"]}

    def caution(self, z):
        start, keep, reports = CAUTION[z["alert"]]
        return start, keep, (reports - 1.5) * self.every

    # ---------- incoming data ----------
    def report(self, badge, heard, battery, now):
        """What one badge heard. heard: [((address, another name of the same anchor...), rssi)]"""
        with self.lock:
            now = max(now, self.ticked + 0.001)     # even if it had to wait: it is looked at in the second that comes
            self.hub_seen, by = now, {}
            wanted = any(not g["mac"] for g in self.gateways.values())
            for names, rssi in heard:
                g = next((self.gateway_of[a] for a in names if a in self.gateway_of), None)
                if g:
                    by[g] = max(rssi, by.get(g, rssi))
                elif wanted:
                    self.strangers[names[0]] = now, rssi
            c = self._caller(badge, now)
            c.times.append(now)
            c.sizes.append(len(heard))
            c.loudest = max((r for _, r in heard), default=None)
            for g in by:
                self.gw_seen[g] = now
            sid = self.badges.get(badge)
            if sid is not None:
                self.people[sid].last_heard = now
                self.people[sid].battery = battery or self.people[sid].battery
            if not by or sid is None and not self._busy_with(badge):
                return
            # A badge names only so many anchors in one message, the strongest. If this one is as long as they get, the rest may be cut off.
            old, cut = self.heard_of.get(badge), min(r for _, r in heard) if len(heard) >= max(c.sizes) and len(by) < len(self.gateway_of) else None
            self.heard_of[badge] = Heard(now, by, cut, old and old.newest)
            self._roll_call(sid, by, cut)
            r = self.recording
            if r and r["badge"] == badge:
                for g, rssi in by.items():
                    r["got"][g].append(rssi)
                for g in self.gateways.keys() - by.keys() if cut is not None else ():
                    r.setdefault("left out", {}).setdefault(g, []).append(cut)

    def came_through(self, gateways, now):
        """Which LoRaWAN gateways passed a report on. [(number, signal)]"""
        with self.lock:
            for g, rssi in gateways:
                self.hubs[g] = now, rssi
            if len(self.hubs) > 20:
                self.hubs = dict(sorted(self.hubs.items(), key=lambda x: -x[1][0])[:20])

    def _caller(self, badge, now):
        if badge not in self.callers:
            if len(self.callers) >= 200:            # never without end, whatever is sent
                del self.callers[min(self.callers, key=lambda b: self.callers[b].times[-1])]
            self.callers[badge] = Caller()
        return self.callers[badge]

    def _roll_call(self, sid, by, cut):
        """Which anchors were missing from this report although the badge is close enough to hear them well?"""
        p = self.people[sid] if sid is not None else None
        for g in self.gateways.values():
            if g["id"] in by:
                self.missed[g["id"]] = 0
                self.hits[g["id"]].append(1)
            elif g["mac"] and p and p.at and p.plan == g["plan_id"]:
                m = self.map(p.plan)
                if expected(m.distance(g, *p.at[:2]), *m.formula(g)) > (LOUD_DB if cut is None else max(LOUD_DB, cut + LOUDER_DB)):
                    self.missed[g["id"]] += 1
                    self.hits[g["id"]].append(0)

    def vector(self, badge, now):
        b = self.heard_of.get(badge)
        if not b:
            return {}, {}
        out = {g: max(SILENT + 1, q[0]) for g, (_, q) in b.by.items()}
        for g in self.gateway_of.values():
            if g not in out and g not in self.silent and now - self.gw_seen.get(g, 0) < 1800:
                out[g] = SILENT if b.cut is None else below(b.cut)      # it works, but this badge does not hear it, or not well enough to name it
        return out, dict.fromkeys(out, 1)

    # ---------- device health ----------
    def _tick_gateway(self, now):
        """(is the gateway working, since when nothing came). It is quiet only when badges on duty should be reporting."""
        since = [p.duty_since for p in self.people.values() if p.duty_since is not None]
        last = max(self.hub_seen or 0, self.started or now, min(since, default=now))
        return now - last <= self.quiet_s, last

    def hub(self):
        return next((e for e in self.equipment.values() if e["kind"] == "gateway"), None)

    def _gateway_problems(self, now, bad, unsure):
        self.silent = set()
        for gid, g in self.gateways.items():
            since = max(self.gw_seen.get(gid, 0), min(self.started, now))
            if not g["mac"]:
                continue
            if self.missed[gid] >= SILENT_REPORTS and now - since > self.conf["gateway_offline_s"]:
                bad["anchor not heard", gid] = g["name"], since
                self.silent.add(gid)
            elif self.missed[gid] or gid not in self.gw_seen:
                unsure.add(("anchor not heard", gid))
        works, since = self._tick_gateway(now)
        if not works:
            bad["gateway offline", "hub"] = (self.hub() or {"name": "The gateway"})["name"], since
        elif not self.hub_seen or now - self.hub_seen > self.quiet_s:
            unsure.add(("gateway offline", "hub"))      # nobody is on duty, so nothing has to come

    def _badge_problems(self, now, bad, unsure):
        super()._badge_problems(now, bad, unsure)
        if ("gateway offline", "hub") in bad:           # then no badge can be heard: one message, not one for each
            for key in [k for k in bad if k[0] == "badge not seen"]:
                del bad[key]
                unsure.add(key)

    # ---------- teaching and pairing ----------
    def not_ready(self, gateways, badge, now):
        if self.recording:
            return "Another recording is running. Wait a few seconds."
        if not any(g["mac"] for g in gateways):
            return "Place at least one anchor on this plan and enter its address first."
        c = self.callers.get(badge)
        if not c or now - c.times[-1] > self.lost_s:
            return (f"Nothing has come from this badge for {round(self.lost_s)} s. Check that it is on, that it reports every "
                    f"{self.every:g} s (Settings), and that the gateway is online.")
        return None

    def _too_weak(self, recording, anchor):
        """A badge names only its strongest anchors. Without the reports that left this one out, it would seem stronger than it is."""
        return [weakest - LEFT_OUT_DB for weakest in recording.get("left out", {}).get(anchor, ())]

    def _unheard(self, recording, others, now):
        """An anchor that was never named, though the badge named as many as it can, is only known to be weaker than those."""
        out = recording.get("left out", {})
        return {g: below(round(statistics.fmean(out[g]))) if g in out else SILENT for g in others if now - self.gw_seen.get(g, 0) < 1800}

    def nearby(self, now):
        with self.lock:
            new = [(b, c) for b, c in self.callers.items() if now - c.times[-1] < 600]
            return [{"badge": b, "rssi": c.loudest, "ago": round(max(0, now - c.times[-1]))}
                    for b, c in sorted(new, key=lambda x: (x[0] in self.badges, -x[1].times[-1]))[:8]]

    # ---------- what the dashboard shows ----------
    def gap(self, badge):
        """Seconds between two reports of this badge, as they really come."""
        t = list(self.callers[badge].times) if badge in self.callers else []
        return round(statistics.median(b - a for a, b in zip(t, t[1:])), 1) if len(t) > 2 else None

    def snapshot(self, now):
        with self.lock:
            out = super().snapshot(now)
            for p in out["people"]:
                badge = self.staff[p["id"]]["badge"]
                b = self.heard_of.get(badge)
                p["gap"] = self.gap(badge)
                if p["status"] == "here" and b:         # never from a private area
                    p["at"], p["heard"] = b.newest, sorted(([g, round(q[0])] for g, (_, q) in b.by.items()), key=lambda x: -x[1])
            for g in out["gateways"]:
                hits = self.hits[g["id"]]
                g["online"] = g["id"] in self.gw_seen and g["id"] not in self.silent
                g["share"] = round(sum(hits) / len(hits), 2) if hits else None
            works, _ = self._tick_gateway(now)
            out["hub"] = {"online": works and self.hub_seen is not None, "last": self.hub_seen}
            out["every"], out["still"], out["spot_s"] = self.every, self.still, self.spot_s
            out["hubs"] = [{"id": g, "last": at, "rssi": r} for g, (at, r) in sorted(self.hubs.items()) if now - at < 900]
            self.strangers = {a: v for a, v in self.strangers.items() if now - v[0] < 120}
            out["new_gateways"] = [a for a, _ in sorted(self.strangers.items(), key=lambda x: -x[1][1]) if a not in self.gateway_of][:8]
            return out
