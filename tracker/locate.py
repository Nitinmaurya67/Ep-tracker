"""Where is a badge? A map of the signal at every spot of a plan, and a filter that follows a badge across that map.

The plan is cut into small squares. For each square and gateway the map holds the signal to expect there: first from the
distance ("signal at 1 m" and "loss with distance"), then corrected by the spots where somebody stood while teaching.
Following a badge means keeping, for every square, how likely it is that the badge is there. Each second people may have
walked a little, and every gateway's message makes some squares more likely and others less.
"""
import math
import random
from collections import defaultdict, namedtuple
from operator import add, itemgetter, mul

AT_1M, LOSS = -59.0, 2.5            # used until a gateway is measured: signal at 1 m, and how fast it fades
LOSS_RANGE = 1.0, 6.0               # anything outside is a mistake in the measurement
WALL_DB = 5.0                       # lost on the way into or out of an area with walls, until spots tell more
GATEWAY_M, BADGE_M = 2.8, 1.2       # usual heights above the floor
SILENT = -100.0                     # stands for "this gateway does not hear the badge"
CUT_DB = -95.0                      # weaker signals are not received
CELL_M, MOST_CELLS = 1.0, 400       # size of a square; bigger squares on big plans, to keep up with many people
ECHO_DB, ERROR_DB = 4.5, 3.0        # spread of single signals in one spot; error of the map itself (furniture, guests, body)
CLIP_DB = 18.0                      # one odd reading can never count for more than this
TRUST = 0.45                        # consecutive seconds are not independent, so each counts for less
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


def _table(readings):
    """[measured][expected] in whole -dBm: how well they go together, for a message with this many signals."""
    var = ECHO_DB ** 2 / readings + ERROR_DB ** 2
    return [[math.exp(-TRUST * min((a - b) ** 2, CLIP_DB ** 2) / (2 * var)) for b in range(128)] for a in range(128)]


MATCH = [_table(n) for n in (1, 2, 3)]
# [strength][expected -dBm]: chance that a gateway hears nothing at all
UNHEARD = {s: [max(0.02, 0.5 * math.erfc((s - b - CUT_DB) / 5.5 / math.sqrt(2))) ** TRUST for b in range(128)] for s in STRENGTHS}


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

    def __init__(self, plan, zones, gateways, spots, badge_m=BADGE_M):
        """plan: w, h (pixels), m_per_px. zones, gateways and spots have positions as fractions of the picture; gateways may
        have their own at_1m and loss. spots: {x, y, vec: {gateway id: average signal}}."""
        self.width, self.height = plan["w"] * plan["m_per_px"], plan["h"] * plan["m_per_px"]
        self.gateways, self.above = gateways, {g["id"]: g["height"] - badge_m for g in gateways}
        self.walled = {z["id"] for z in zones if not z["open"]}
        self.inside_of = {g["id"]: (zone_at(g["x"], g["y"], zones) or {"id": None})["id"] for g in gateways}
        self.spots = [{"x": s["x"] * self.width, "y": s["y"] * self.height, "vec": s["vec"],
                       "zone": (zone_at(s["x"], s["y"], zones) or {"id": None})["id"]} for s in spots]
        covered = sum(area([(x * self.width, y * self.height) for x, y in z["points"]]) for z in zones)
        self.size = size = max(CELL_M, math.sqrt(covered / MOST_CELLS))
        self.nx, self.ny = max(1, math.ceil(self.width / size)), max(1, math.ceil(self.height / size))
        cells = []                      # (column, row, zone id) of the squares that belong to an area
        for j in range(self.ny):
            for i in range(self.nx):
                hits = [z["id"] for z in (zone_at((i + a) * size / self.width, (j + b) * size / self.height, zones)
                                          for a in (.1, .5, .9) for b in (.1, .5, .9)) if z]
                if hits:                # the area that fills most of it; the middle decides a tie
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
        self.expect = self._expect()                # gateway id: [whole -dBm to expect in every square]
        self.expected = None                        # see Engine.forecast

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
            self._steps[key] = Steps([r * r for r in root], [max(0.0, 1 - WALK * f / r) * (1 - JUMP) for f, r in zip(flow, root)],
                                     [WALK * r * (1 - JUMP) for r in root], [1 / r for r in root])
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
        a, n = (fit(near, firm=30.0) if near else None) or (AT_1M - 6, LOSS)    # 6 dB: half of the wearer's body, on average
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
                rest.append([min(0.0, CUT_DB - 3 - u) if v <= SILENT else v - u for v, u in there])
            if not spots:
                rows |= plain
                continue
            hills = _solve([[alike(s["x"], s["y"], s["zone"], o) + (SPOT_DB ** 2 if s is o else 0) for o in spots] for s in spots], rest)
            near = [[alike(x, y, z, s) for s in spots] for x, y, z in zip(self.x, self.y, self.zone)]
            for (gid, row), hill in zip(plain.items(), hills):
                rows[gid] = [v + sum(map(mul, hill, w)) for v, w in zip(row, near)]
        return {gid: bytes(min(120, max(0, round(-v))) for v in row) for gid, row in rows.items()}

    # ---------- following a badge ----------
    def begin(self, steps, strength=None):
        """Nothing is known yet, except perhaps how strong this badge was before (one chance per strength)."""
        share = [math.exp(-s * s / (2 * BADGE_DB ** 2)) for s in STRENGTHS]
        share = [q / sum(share) for q in share]
        if strength:
            share = [0.9 * old + 0.1 * q for old, q in zip(strength, share)]
        return [[v * q for v in steps.start] for q in share]

    def follow(self, belief, steps, vec, count):
        """One second later. belief: [per strength: [chance per square]]; vec: {gateway id: signal, SILENT, or missing if
        nothing is known}; count: {gateway id: number of signals behind it}. Returns the new belief, or None without evidence."""
        known = [(self.expect[g], v, count.get(g, 1)) for g, v in vec.items() if g in self.expect]
        if not known:
            return None
        out, drift = [], [STRENGTH_DRIFT * sum(b) for b in belief]
        for i, (strength, b) in enumerate(zip(STRENGTHS, belief)):
            share = sum(b) or 1e-9
            anywhere = JUMP * share                             # lost track, or came in through a door we do not know
            moved = map(add, map(mul, b, steps.stay), map(mul, self._neighbours(list(map(mul, b, steps.leave))), steps.enter))
            grown = 1 - STRENGTH_DRIFT + (sum(drift) - drift[i]) / max(1, len(drift) - 1) / share
            moved = [v * grown + anywhere * w for v, w in zip(moved, steps.start)]
            fits = [map(MATCH[min(c, 3) - 1][min(127, max(0, round(strength - v)))].__getitem__, row) if v > SILENT else
                    map(UNHEARD[strength].__getitem__, row) for row, v, c in known]
            out.append(list(map(math.prod, zip(moved, *fits))))
        total = sum(map(sum, out))
        if total <= 0:
            return self.begin(steps)
        return [[v / total for v in b] for b in out]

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
