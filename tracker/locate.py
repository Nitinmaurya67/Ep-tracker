"""Where is a badge? A map of the signal at every spot of a plan, and a filter that follows a badge across that map.

The plan is cut into small squares. For each square and gateway the map holds the signal to expect there: first from the
distance ("signal at 1 m" and "loss with distance"), then corrected by the spots where somebody stood while teaching.
Following a badge means keeping, for every square, how likely it is that the badge is there. Each second people may have
walked a little, and every gateway's message makes some squares more likely and others less.

The wearer's own body is the largest disturbance: from behind, a badge on the chest is many decibels weaker. Which way somebody
faces is not known, so every direction is tried, and those count that explain all gateways together.
"""
import math
import random
import struct
from collections import defaultdict, namedtuple
from functools import lru_cache
from itertools import repeat
from operator import add, itemgetter, mul

AT_1M, LOSS = -59.0, 2.5            # used until a gateway is measured: signal at 1 m, and how fast it fades
LOSS_RANGE = 1.0, 6.0               # anything outside is a mistake in the measurement
WALL_DB = 5.0                       # lost on the way into or out of an area with walls, until spots tell more
GATEWAY_M, BADGE_M = 2.8, 1.2       # usual heights above the floor
SILENT = -100.0                     # this or less stands for "this gateway does not hear the badge"
WEAKER = -1000.0                    # WEAKER + v stands for "weaker than v": see below()
CUT_DB = -95.0                      # weaker signals are not received
CELL_M, MOST_CELLS = 1.0, 400       # size of a square; bigger squares on big plans, to keep up with many people
MOST_NEAR = 4 * MOST_CELLS          # squares to look at while making the map, whatever the shape of the areas
MOST_WORK = 2_000_000               # squares x gateways x areas x tries in one forecast: a few seconds on a slow PC
ECHO_DB, ERROR_DB = 4.5, 3.0        # spread of single signals in one spot; error of the map itself (furniture, guests, body)
CLIP_DB = 18.0                      # one odd reading can never count for more than this
TRUST = 0.45                        # consecutive seconds are not independent, so each counts for less
MISSED = 0.02                       # chance that a gateway close by hears nothing all the same
HEADINGS, BODY_DB = 8, 12.0         # directions to try; what the wearer's body takes away from behind, against in front
FINE, FILL = 0.05, 255              # see _tables: size of one step, and the byte that never counts
LOOK_DB, LEVEL_DB, LOCAL_DB = 5.0, 3.0, 3.0     # learned: error of one look; how far a gateway may be off everywhere, and in one place
STRENGTHS = -4, 0, 4                # badges differ: try "weaker", "normal" and "stronger" and keep what fits
BADGE_DB = 2.5                      # usual difference between two badges
WALK = 0.6                          # chance that somebody walks on to a neighbouring square during a second
JUMP = 0.005                        # chance that the badge is somewhere else entirely, whatever we believed
STRENGTH_DRIFT = 0.001              # how fast our idea of a badge's strength may change
SPOT_DB, HILL_DB, HILL_M = 2.0, 4.0, 2.5    # teaching: error of one spot; size and width of local differences
BORDER_M = 3.0                      # a spot across an area border tells as little as one this much further away
STAND_M, ELSEWHERE = 1.2, 0.1       # people stand within about this far of a taught spot; how usual the rest of the area is
STANDING_DB = 4.0                   # for the forecast: what stays wrong while somebody stands in one place
SIZE_COUNTS = 0.5                   # is somebody more likely in a big area? 0: every area alike, 1: by its size


def below(v):
    """Stands for "weaker than v" in the signals of one moment: a badge that names only its strongest anchors left this one out."""
    return WEAKER + v


def limit(v):
    """For a signal that was not heard: it was weaker than this."""
    return v - WEAKER if v < WEAKER / 2 else CUT_DB


def metres(rssi, at_1m=AT_1M, loss=LOSS):
    """Straight distance that fits a signal strength."""
    return 10 ** ((at_1m - rssi) / (10 * loss))


def expected(d, at_1m=AT_1M, loss=LOSS):
    return at_1m - 10 * loss * math.log10(max(d, 0.1))


def fit(points, firm=0.0):
    """(signal at 1 m, loss with distance) that fit [(metres, rssi)] best, or None if they cannot tell.

    `firm` pulls the loss towards its usual value; few or odd points then do less harm.
    """
    x = [-10 * math.log10(max(d, 0.1)) for d, _ in points]
    y = [r for _, r in points]
    if len(points) < 2:
        return None
    mx, my = sum(x) / len(x), sum(y) / len(y)
    spread = sum((a - mx) ** 2 for a in x) + firm
    if spread < 1e-6:
        return None
    loss = (sum((a - mx) * (b - my) for a, b in zip(x, y)) + firm * LOSS) / spread
    return my - loss * mx, loss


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


@lru_cache
def _tables(missed):
    """How badly a signal goes together with what a square should give, in steps of FINE (natural logarithm). In whole -dBm:
    [number of signals - 1][measured], and {strength: ...} for hearing nothing at all. Each is a table for bytes.translate(),
    which looks up all squares at once: byte `expected` in, byte `badness` out."""
    def table(badness):
        return bytes(min(254, round(badness(b) / FINE)) for b in range(128)) + bytes(128)

    def match(readings):
        var = ECHO_DB ** 2 / readings + ERROR_DB ** 2
        return [table(lambda b: min((a - b) ** 2, CLIP_DB ** 2) / (2 * var)) for a in range(128)]
    return [match(n) for n in (1, 2, 3)], \
        {s: table(lambda b: -math.log(max(missed, 0.5 * math.erfc((s - b - CUT_DB) / 5.5 / math.sqrt(2))))) for s in range(-128, 5)}


CHANCE = [math.exp(-FINE * i) for i in range(1 << 16)]


Steps = namedtuple("Steps", "start stay enter leave")     # how people of one role move over the squares


def _solve(matrix, columns):
    """Solve a symmetric, positive definite system for several right-hand sides (Cholesky)."""
    n, low = len(matrix), []
    for i in range(n):
        row = []
        for j in range(i + 1):
            v = matrix[i][j] - sum(map(mul, row, low[j])) if j < i else matrix[i][i] - sum(a * a for a in row)
            row.append(v / low[j][j] if j < i else math.sqrt(max(v, 1e-9)))
        low.append(row)
    high = [[low[j][i] for j in range(i, n)] for i in range(n)]
    out = []
    for b in columns:
        y = []
        for i in range(n):
            y.append((b[i] - sum(map(mul, low[i], y))) / low[i][i])
        x = [0.0] * n
        for i in reversed(range(n)):
            x[i] = (y[i] - sum(map(mul, high[i][1:], x[i + 1:]))) / high[i][0]
        out.append(x)
    return out


class SignalMap:
    """One plan: its squares, the area each belongs to, and the signal every gateway should get from there."""

    def __init__(self, plan, zones, gateways, spots, badge_m=BADGE_M, trust=TRUST, missed=MISSED, jump=JUMP, at_1m=AT_1M, body=BODY_DB,
                 learned=None, one_look=60):
        """plan: w, h (pixels), m_per_px. zones, gateways and spots have positions as fractions of the picture; gateways may
        have their own at_1m and loss. spots: {x, y, vec: {gateway id: average signal}}. learned: see learn.Seen.merged(); so many
        of its looks are worth one, because people stay where they are."""
        self.match, self.unheard = _tables(missed)
        self.at_1m, self.jump, self.body, self.trust = at_1m, jump, body, trust
        self.width, self.height = plan["w"] * plan["m_per_px"], plan["h"] * plan["m_per_px"]
        self.gateways, self.above = gateways, {g["id"]: g["height"] - badge_m for g in gateways}
        self.walled = {z["id"] for z in zones if not z["open"]}
        self.inside_of = {g["id"]: (zone_at(g["x"], g["y"], zones) or {"id": None})["id"] for g in gateways}
        self.spots = [{"x": s["x"] * self.width, "y": s["y"] * self.height, "vec": s["vec"],
                       "zone": (zone_at(s["x"], s["y"], zones) or {"id": None})["id"]} for s in spots]
        covered = sum(area([(x * self.width, y * self.height) for x, y in z["points"]]) for z in zones)
        size = max(CELL_M, math.sqrt(covered / MOST_CELLS))
        # Only squares near an area are looked at, so a large plan with a few small areas is no more work than a small plan.
        # Thin, slanting or crossed outlines can still be near far more squares than they cover: then the squares grow.
        while (near := self._near(zones, size)) is None:
            size *= 1.25
        self.size = size
        cells = []                      # (column, row, zone id) of the squares that belong to an area
        for i, j in near:
            hits = [z["id"] for z in (zone_at((i + a) * size / self.width, (j + b) * size / self.height, zones)
                                      for a in (.1, .5, .9) for b in (.1, .5, .9)) if z]
            if hits:                    # the area that fills most of it; the middle decides a tie
                middle = zone_at((i + .5) * size / self.width, (j + .5) * size / self.height, zones)
                cells.append((i, j, max(set(hits), key=lambda z: (hits.count(z), bool(middle) and middle["id"] == z, -z))))
        for z in zones:                 # an area too small to fill most of any square still gets one
            if not any(c[2] == z["id"] for c in cells):
                cx, cy = (sum(p[k] for p in z["points"]) / len(z["points"]) for k in (0, 1))
                i, j = min(self.nx - 1, int(cx * self.width / size)), min(self.ny - 1, int(cy * self.height / size))
                cells = [c for c in cells if c[:2] != (i, j)] + [(i, j, z["id"])]
        cells.sort(key=lambda c: (c[1], c[0]))
        self.cells, self.n = cells, len(cells)
        self.x, self.y = [(c[0] + .5) * size for c in cells], [(c[1] + .5) * size for c in cells]
        self.zone = [c[2] for c in cells]
        self.members = {z["id"]: [k for k, c in enumerate(cells) if c[2] == z["id"]] for z in zones}
        self.members = {z: m for z, m in self.members.items() if m}
        self._prepare_walking()
        self.learned, self.one_look = learned or {}, one_look
        self.expect = self._expect()                # gateway id: [whole -dBm to expect in every square]
        self.expected = None                        # see Engine.forecast
        self._turned = {}

    def _near(self, zones, size):
        """The (column, row) of every square of this size that an area may touch, or None if those are too many."""
        self.nx, self.ny = max(1, math.ceil(self.width / size)), max(1, math.ceil(self.height / size))
        boxes, count = [], 0
        for z in zones:
            columns, rows = (range(max(0, int(min(v) / size)), min(n, int(max(v) / size) + 1)) for v, n in (
                ([p[0] * self.width for p in z["points"]], self.nx), ([p[1] * self.height for p in z["points"]], self.ny)))
            boxes.append((columns, rows))
            count += len(columns) * len(rows)
        if count > MOST_NEAR + 9 * len(zones):
            return None
        return sorted({(i, j) for columns, rows in boxes for j in rows for i in columns}, key=lambda c: (c[1], c[0]))

    # ---------- people walk ----------
    def _prepare_walking(self):
        """How usual it is to stand in each square: near the taught spots, and nearly as much in a small area as in a large
        one, because staff gather where they work."""
        self.usual = [ELSEWHERE + max((math.exp(-((x - s["x"]) ** 2 + (y - s["y"]) ** 2) / (2 * STAND_M ** 2))
                                       for s in self.spots if s["zone"] == z), default=1) for x, y, z in zip(self.x, self.y, self.zone)]
        for ks in self.members.values():
            total = sum(self.usual[k] for k in ks) / len(ks) ** SIZE_COUNTS
            for k in ks:
                self.usual[k] /= total
        at = {c[:2]: k for k, c in enumerate(self.cells)}
        self._next_to = [itemgetter(*[at.get((i + di, j + dj), self.n) for i, j, _ in self.cells], self.n)
                         for di in (-1, 0, 1) for dj in (-1, 0, 1)]
        self._steps = {}

    def steps(self, weight=None):
        """How people move who visit some areas more than others. weight: {area id: how usual it is for them}"""
        key = tuple((weight or {}).get(z, 1) for z in self.members)
        if key not in self._steps:
            factor = dict(zip(self.members, key))
            usual = [u * factor[z] for u, z in zip(self.usual, self.zone)]
            total = sum(usual)
            root = [math.sqrt(u / total) for u in usual]
            flow = self._neighbours(root)
            self._steps[key] = Steps([r * r for r in root], [max(0.0, 1 - WALK * f / r) * (1 - self.jump) for f, r in zip(flow, root)],
                                     [WALK * r * (1 - self.jump) for r in root], [1 / r for r in root])
        return self._steps[key]

    def _neighbours(self, values):
        """Average over each square and the eight around it."""
        padded = [v / 9 for v in values] + [0.0]
        return list(map(sum, zip(*[pick(padded) for pick in self._next_to])))[:-1]

    # ---------- what to expect ----------
    def distance(self, g, x, y):
        """Straight distance in metres between a gateway and a badge at x, y (metres)."""
        return math.hypot(g["x"] * self.width - x, g["y"] * self.height - y, self.above[g["id"]])

    def walls(self, g, zone):
        """Decibels lost in the walls between a gateway and somebody in this area, as far as the plan tells."""
        there = self.inside_of[g["id"]]
        return 0 if there == zone else WALL_DB * ((there in self.walled) + (zone in self.walled))

    def formula(self, g):
        """(signal at 1 m, loss) of this gateway: measured, or from the taught spots, or the usual values."""
        if g["at_1m"] is not None:
            return g["at_1m"], g["loss"]
        near = [(self.distance(g, s["x"], s["y"]), s["vec"][g["id"]] + self.walls(g, s["zone"])) for s in self.spots
                if s["vec"].get(g["id"], SILENT) > SILENT]
        a, n = (fit(near, firm=30.0) if near else None) or (self.at_1m - 6, LOSS)    # 6 dB: half of the wearer's body, on average
        return a, min(LOSS_RANGE[1], max(LOSS_RANGE[0], n))

    def _expect(self):
        """From the distance, corrected by what was heard at the taught spots, most of all at the nearest ones."""
        def alike(x, y, zone, s):
            border = 0 if zone == s["zone"] else BORDER_M
            return HILL_DB ** 2 * math.exp(-math.hypot(x - s["x"], y - s["y"], border) / HILL_M)
        rows, taught_by = {}, defaultdict(list)
        for g in self.gateways:                     # a gateway that is newer than some of the spots uses the others only
            taught_by[tuple(k for k, s in enumerate(self.spots) if g["id"] in s["vec"])].append(g)
        for ks, gateways in taught_by.items():
            spots, rest, plain = [self.spots[k] for k in ks], [], {}
            for g in gateways:
                a, n = self.formula(g)

                def usual(x, y, zone):
                    return expected(self.distance(g, x, y), a, n) - self.walls(g, zone)
                plain[g["id"]] = [usual(x, y, z) for x, y, z in zip(self.x, self.y, self.zone)]
                there = [(s["vec"][g["id"]], usual(s["x"], s["y"], s["zone"])) for s in spots]
                rest.append([min(0.0, limit(v) - 3 - u) if v <= SILENT else v - u for v, u in there])
            if not spots:
                rows |= plain
                continue
            hills = _solve([[alike(s["x"], s["y"], s["zone"], o) + (SPOT_DB ** 2 if s is o else 0) for o in spots] for s in spots], rest)
            near = [[alike(x, y, z, s) for s in spots] for x, y, z in zip(self.x, self.y, self.zone)]
            for (gid, row), hill in zip(plain.items(), hills):
                rows[gid] = [v + sum(map(mul, hill, w)) for v, w in zip(row, near)]
        self._add_learned(rows)
        return {gid: bytes(min(120, max(0, round(-v))) for v in row) for gid, row in rows.items()}

    def _add_learned(self, rows):
        """Correct what to expect by what everyday signals have shown, less where a spot was taught."""
        def alike(a, b):
            return LEVEL_DB ** 2 + LOCAL_DB ** 2 * math.exp(-math.hypot(a[0] - b[0], a[1] - b[1], 0 if a[2] == b[2] else BORDER_M) / HILL_M)
        squares, near = list(zip(self.x, self.y, self.zone)), {}
        for gid, blocks in self.learned.items():
            if gid not in rows:
                continue
            row, at, off, error = rows[gid], [], [], []
            points = [(x * self.width, y * self.height, z, mean, LOOK_DB ** 2 * self.one_look / looks) for x, y, z, looks, mean in blocks if z in self.members]
            points += [(s["x"], s["y"], s["zone"], s["vec"][gid], SPOT_DB ** 2) for s in self.spots if s["vec"].get(gid, SILENT) > SILENT]
            for x, y, z, mean, var in points:
                p = round(x, 1), round(y, 1), z
                if p not in near:
                    near[p] = min(self.members.get(z) or range(self.n), key=lambda k: (self.x[k] - x) ** 2 + (self.y[k] - y) ** 2), [alike(p, q) for q in squares]
                at.append(p)
                off.append(mean - row[near[p][0]])
                error.append(var)
            if at:
                [hill] = _solve([[alike(p, q) + (error[i] if i == j else 0) for j, q in enumerate(at)] for i, p in enumerate(at)], [off])
                rows[gid] = list(map(add, row, map(sum, zip(*(map(a.__mul__, near[p][1]) for a, p in zip(hill, at))))))

    def turned(self, gid, body):
        """[per direction somebody may face: what to expect in every square], with a byte FILL after each. body: decibels."""
        if (gid, body) not in self._turned:
            g, row = next(g for g in self.gateways if g["id"] == gid), self.expect[gid]
            to = [math.atan2(g["y"] * self.height - y, g["x"] * self.width - x) for x, y in zip(self.x, self.y)]
            rows = []
            for h in range(HEADINGS if body else 1):
                rows.append(bytearray([FILL]) * (2 * self.n))
                rows[-1][::2] = bytes(min(127, max(0, round(v - body / 2 * math.cos(a - 2 * math.pi * h / HEADINGS)))) for v, a in zip(row, to))
            self._turned[gid, body] = [bytes(r) for r in rows]
        return self._turned[gid, body]

    # ---------- following a badge ----------
    def begin(self, steps, strength=None):
        """Nothing is known yet, except perhaps how strong this badge was before (one chance per strength)."""
        share = [math.exp(-s * s / (2 * BADGE_DB ** 2)) for s in STRENGTHS]
        share = [q / sum(share) for q in share]
        if strength:
            share = [0.9 * old + 0.1 * q for old, q in zip(strength, share)]
        return [[v * q for v in steps.start] for q in share]

    def _walk(self, belief, steps):
        """Where everybody may be one second later."""
        out, drift = [], [STRENGTH_DRIFT * sum(b) for b in belief]
        for i, b in enumerate(belief):
            share = sum(b) or 1e-9
            anywhere = self.jump * share                             # lost track, or came in through a door we do not know
            moved = map(add, map(mul, b, steps.stay), map(mul, self._neighbours(list(map(mul, b, steps.leave))), steps.enter))
            grown = 1 - STRENGTH_DRIFT + (sum(drift) - drift[i]) / max(1, len(drift) - 1) / share
            out.append([v * grown + anywhere * w for v, w in zip(moved, steps.start)])
        return out

    def follow(self, belief, steps, vec, count, seconds=1, body=None):
        """So many seconds later. belief: [per strength: [chance per square]]; vec: {gateway id: signal, SILENT, or missing if
        nothing is known, or below(another signal)}; count: {gateway id: number of signals behind it}; body: 0 for a badge that nobody wears.
        Returns the new belief, or None without evidence."""
        return self.weigh(belief, steps, vec, count, seconds, body)[0]

    def weigh(self, belief, steps, vec, count, seconds=1, body=None):
        """The same, and how likely these signals were, going by all that was known before (natural logarithm)."""
        body = self.body if body is None else body
        known = [(self.turned(g, body), v, count.get(g, 1)) for g, v in vec.items() if g in self.expect][:250]
        if not known:
            return None, 0.0
        for _ in range(seconds):
            belief = self._walk(belief, steps)
        out, headings, lanes = [], range(HEADINGS if body else 1), struct.Struct(f"<{self.n}H").unpack
        for strength, moved in zip(STRENGTHS, belief):
            heard = [(rows, self.match[min(c, 3) - 1][min(127, max(0, round(strength - v)))] if v > SILENT else
                      self.unheard[max(-128, min(4, round(strength + CUT_DB - limit(v))))]) for rows, v, c in known]
            # All squares at once: a square is two bytes of one very long number, so adding the numbers adds up every square.
            bad = [sum(int.from_bytes(rows[h].translate(table), "little") for rows, table in heard) for h in headings]
            chances = [map(CHANCE.__getitem__, lanes(b.to_bytes(2 * self.n, "little"))) for b in bad]
            out.append(list(map(mul, moved, map(pow, map(sum, zip(*chances)), repeat(self.trust)))))
        total = sum(map(sum, out))
        if total <= 0:
            return self.begin(steps), -700.0
        return [[v / total for v in b] for b in out], math.log(total / sum(map(sum, belief))) - self.trust * math.log(len(headings))

    def places(self, belief):
        """{area id: chance}"""
        together = list(map(sum, zip(*belief)))
        return {z: sum(map(together.__getitem__, m)) for z, m in self.members.items()}

    def spot(self, belief, zone=None):
        """(x, y, radius) in metres: the best single position, inside `zone` if given, and how far off it may well be
        (two times out of three the badge is within the radius)."""
        together = list(map(sum, zip(*belief)))
        ks = self.members.get(zone) or range(self.n)
        total = sum(together[k] for k in ks) or 1
        x, y = sum(together[k] * self.x[k] for k in ks) / total, sum(together[k] * self.y[k] for k in ks) / total
        away, sofar = sorted((math.hypot(self.x[k] - x, self.y[k] - y), together[k]) for k in range(self.n)), 0
        for d, p in away:
            sofar += p
            if sofar >= 0.67:
                break
        return x, y, max(d, self.size)

    # ---------- how good will it be? ----------
    def forecast(self, tries=60, seed=1):
        """{area id: {"right": share of tries in which somebody standing there is placed in the right area,
        "mixed": the area that is shown most often instead, "mixed_share": how often}}, for this layout."""
        if not self.members:
            return {}
        rng, start, out = random.Random(seed), self.steps().start, {}
        tries = max(10, min(tries, MOST_WORK // (self.n * len(self.members) * max(1, len(self.expect)))))
        fits = [[math.exp(-(a - b) ** 2 / (2 * STANDING_DB ** 2)) for b in range(128)] for a in range(128)]
        unheard = {s: [max(0.02, 0.5 * math.erfc((s - b - CUT_DB) / STANDING_DB / math.sqrt(2))) for b in range(128)] for s in STRENGTHS}
        share = [math.exp(-s * s / (2 * BADGE_DB ** 2)) for s in STRENGTHS]
        for z, ks in self.members.items():
            shown = dict.fromkeys(self.members, 0)
            for k in rng.choices(ks, [self.usual[k] for k in ks], k=tries):
                badge, total = rng.gauss(0, BADGE_DB), [0.0] * self.n
                heard = [(row, -row[k] + badge + rng.gauss(0, STANDING_DB)) for row in self.expect.values()]
                for strength, q in zip(STRENGTHS, share):
                    chances = [map(fits[min(127, max(0, round(strength - v)))].__getitem__, row) if v > CUT_DB else
                               map(unheard[strength].__getitem__, row) for row, v in heard]
                    total = [t + q * p for t, p in zip(total, map(math.prod, zip(start, *chances)))]
                shown[max(self.members, key=lambda o: sum(map(total.__getitem__, self.members[o])))] += 1
            wrong = max((o for o in shown if o != z), key=shown.get, default=None)
            out[z] = {"right": shown[z] / tries, "mixed": wrong if wrong and shown[wrong] else None,
                      "mixed_share": shown[wrong] / tries if wrong else 0}
        return out
