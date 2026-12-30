"""Getting better by itself, from everyday signals.

Nobody tells the system where people really were. But a good signal map predicts the next signals well and a bad one does not,
and that can be checked at any time. So, in rounds, while people go about their work:

1. Collect: what the gateways heard lately, in memory only, without names, and never while somebody is in a private area.
2. Learn from the first two thirds: how strong each gateway usually is in each part of the plan, given where people most likely
   were (expectation maximisation).
3. Check on the last third, which was not used for learning. The new map is kept only if it predicts these signals clearly better.

Taught spots stay the anchor: what is learned adds to them, and least where somebody has taught.
How much a wearer's body takes away (locate.BODY_DB) is not learned: in simulations that predicted signals better, but places worse.
Kept are averages per gateway and part of the plan, from which nobody's way can be read.
"""
import json
import math
import statistics
import time
from collections import defaultdict
from operator import add, mul

from .locate import CUT_DB, SILENT, STRENGTHS, limit

FADE = 0.8              # how much of what was learned before still counts after a round
SHORTEST = 24           # signals in a row from one badge that are worth learning from
FIRST = 6               # the first ones of a row only show where the badge is; they are no test
CHUNK = 15              # so many in a row count as one independent test
CLEARLY = 2.0           # standard errors by which a new map has to be better


class Trainer:
    def __init__(self, engine):
        self.e, self.rows, self.busy, self.after = engine, {}, None, {}

    # ---------- 1. collect ----------
    def note(self, sid, pid, weight, vec, count, walked, now):
        """One more look at a badge. Called by the engine, which holds its lock. A silence ends the row if the badge counts as lost
        after it. A shorter one does not: in the lab a badge that lies still reports only once a minute."""
        rows = self.rows.setdefault(pid, {})
        if self.have(pid) >= self.e.round_size:
            return
        mine = rows.setdefault(sid, [])
        if not mine or now - mine[-1]["last"] > self.e.lost_s + walked:
            mine.append({"weight": weight, "strength": self.e.strength.get(self.e.staff[sid]["badge"]), "looks": []})
        mine[-1]["looks"].append((vec, count, walked))
        mine[-1]["last"] = now

    def pause(self, sid, pid):
        """This one is in a private area now: the row ends."""
        mine = self.rows.get(pid, {}).get(sid)
        if mine:
            mine[-1]["last"] = -math.inf

    def have(self, pid):
        return sum(len(r["looks"]) for mine in self.rows.get(pid, {}).values() for r in mine)

    def forget(self, pid):
        """Throw away what was collected for the next round."""
        self.rows.pop(pid, None)

    def state(self):
        """For the dashboard: {plan id: how far the next round is}."""
        if not self.e.conf["learn"]:
            return None
        out = {}
        for pid in self.e.plans:
            known = self.e.learned.get(pid, {})
            out[pid] = {"have": min(self.have(pid), self.e.round_size), "need": self.e.round_size, "busy": self.busy == pid, "looks": known.get("looks", 0),
                        "rounds": [[r["ts"], r["gain"], r["kept"]] for r in known.get("rounds", [])[-12:]]}
        return out

    # ---------- 2. learn and 3. check ----------
    def run(self, now=None, rest=.003):
        """Every round that is due. Runs beside the live view and gives way to it."""
        now = now or time.time()
        with self.e.lock:
            due = [pid for pid in self.rows if self.e.conf["learn"] and self.have(pid) >= self.e.round_size and now >= self.after.get(pid, 0)]
        for pid in due:
            self.after[pid], self.busy = now + self.e.round_every_s, pid
            try:
                self.round(pid, now, rest)
            finally:
                self.busy = None

    def round(self, pid, now, rest=0.0):
        """Returns what is written down about this round, or None if there was nothing to learn from."""
        e = self.e
        with e.lock:
            rows = [r for mine in self.rows.pop(pid, {}).values() for r in mine if len(r["looks"]) >= SHORTEST]
            if not rows:
                return None
            old, before, made_from = e.map(pid), e.learned.get(pid) or {}, e.map_of[pid]
        cut = [len(r["looks"]) * 2 // 3 for r in rows]
        study, exam = [r | {"looks": r["looks"][:n]} for r, n in zip(rows, cut)], [r | {"looks": r["looks"][n:]} for r, n in zip(rows, cut)]
        seen = Seen(old)
        for r in study:
            for _ in replay(old, r, rest, seen.add):
                pass
        signals = seen.merged(before.get("so far", {}))
        new = e.make_map(pid, signals)
        gain, error = better(*([list(replay(m, r, rest)) for r in exam] for m in (new, old)))
        kept = gain > CLEARLY * error
        note = {"ts": round(now), "looks": sum(cut), "gain": round(gain, 4), "error": round(error, 4), "kept": kept}
        with e.lock:
            if e.map_of.get(pid) != made_from or not e.conf["learn"]:
                return None                         # the plan was changed in the meantime
            # "so far": everything seen, also if it is not good enough yet. "signals": what the map in use was made from.
            result = before | {"rounds": (before.get("rounds", []) + [note])[-30:], "looks": before.get("looks", 0) + sum(cut),
                               "so far": signals, "since": {g: before["since"][g] if g in before.get("so far", {}) else now for g in signals}}
            if kept:
                result["signals"] = signals
            e.keep_learned(pid, result, new if kept else None)
        return note


def replay(plan, row, rest=0.0, look=None):
    """Go through a row of signals again. Yields how well each one was predicted, except the first few."""
    steps = plan.steps(row["weight"])
    belief = plan.begin(steps, row["strength"])
    for i, (vec, count, walked) in enumerate(row["looks"]):
        belief_, fit = plan.weigh(belief, steps, vec, count, walked)
        belief = belief_ or belief
        if i >= FIRST:
            if look and belief_:
                look(belief, vec)
            yield fit
        if rest:
            time.sleep(rest)


def better(new, old):
    """(how much better the new map predicts one look, standard error), in natural logarithms."""
    gains = [a - b for x, y in zip(new, old) for a, b in zip(x, y)]
    chunks = [statistics.fmean(gains[i:i + CHUNK]) for i in range(0, len(gains) - CHUNK + 1, CHUNK)]
    if len(chunks) < 4:
        return 0.0, math.inf
    return statistics.fmean(chunks), statistics.stdev(chunks) / math.sqrt(len(chunks))


class Seen:
    """What each gateway heard from where, going by where the badge most likely was."""
    def __init__(self, plan):
        self.plan = plan
        self.weight = defaultdict(lambda: [0.0] * plan.n)
        self.total = defaultdict(lambda: [0.0] * plan.n)
        self.faint = {g: [min(-v, CUT_DB - 3) for v in row] for g, row in plan.expect.items()}

    def add(self, belief, vec):
        where = list(map(sum, zip(*belief)))                                        # chance per square
        by_badge = list(map(sum, zip(*(map(float(s).__mul__, b) for s, b in zip(STRENGTHS, belief)))))     # how strong the badge is, times that
        for g, v in vec.items():
            if g not in self.faint:
                continue
            if v > SILENT:
                self.weight[g] = list(map(add, self.weight[g], where))
                self.total[g] = [t + v * w - b for t, w, b in zip(self.total[g], where, by_badge)]
            else:                                                                   # not heard: weaker than can be heard, nobody knows how much
                half = [w / 2 for w in where]
                faint = self.faint[g] if limit(v) == CUT_DB else [min(-e, limit(v)) for e in self.plan.expect[g]]      # or weaker than those that were named
                self.weight[g] = list(map(add, self.weight[g], half))
                self.total[g] = list(map(add, self.total[g], map(mul, half, faint)))

    def merged(self, before):
        """{gateway id: [[x, y (fractions of the plan), area id, looks, average signal]]}, one for every block of 2 x 2 squares."""
        plan, out = self.plan, {}
        for g in self.weight.keys() | before.keys():
            if g not in plan.expect:
                continue
            blocks = defaultdict(lambda: [0.0] * 4)
            rows = [(plan.x[k] / plan.width, plan.y[k] / plan.height, plan.zone[k], w, t) for k, (w, t) in enumerate(zip(self.weight[g], self.total[g])) if w > 0]
            rows += [(x, y, z, n * FADE, n * FADE * mean) for x, y, z, n, mean in before.get(g, [])]
            for x, y, z, w, t in rows:
                key = int(x * plan.width / plan.size) // 2, int(y * plan.height / plan.size) // 2, z
                blocks[key] = list(map(add, blocks[key], (w, w * x, w * y, t)))
            out[g] = [[round(x / w, 4), round(y / w, 4), key[2], round(w, 2), round(t / w, 2)] for key, (w, x, y, t) in blocks.items() if w >= .5]
        return out


def load(db, gateways):
    """{plan id: what was learned}. What was learned about a gateway that has been moved since says nothing any more."""
    out = {}
    for r in db.all("SELECT * FROM learned"):
        d = json.loads(r["data"])
        since = d.get("since", {})
        for part in ("signals", "so far"):
            d[part] = {g: v for g, v in d.get(part, {}).items() if g in gateways and gateways[g]["moved"] <= since.get(g, 0)}
        out[r["plan_id"]] = d
    return out
