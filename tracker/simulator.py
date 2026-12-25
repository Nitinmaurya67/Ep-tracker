"""Pretend badges and gateways on the supplied floor plan, for the demo and for accuracy estimates.

This is a radio *model*, not a measurement. Where measurements are published it follows them (the links are in README.md):
loss with distance 2.4; the wearer's body about 12 dB; echoes that differ on each of the three radio channels, fitted to
Powar, Gao and Harle (2017), who found 2 dB of spread at a good spot and 6 dB at a bad one.
Where there are none it assumes trouble: badges that differ by 2.5 dB, furniture, and changes after the teaching.
"""
import math
import random

PX_PER_M = 75     # see seed.py
GATEWAYS = {      # id: (name, x, y)
    "a00000000001": ("Kitchen", 760, 235), "a00000000002": ("Bar", 460, 620),
    "a00000000003": ("Host desk", 500, 930), "a00000000004": ("Dining area", 980, 660),
    "a00000000005": ("Restroom passage", 1016, 330), "a00000000006": ("Outdoor seating", 1560, 660),
}
WALLS = [  # x1, y1, x2, y2, loss in dB
    (428, 375, 613, 375, 9), (613, 375, 829, 375, 3), (829, 375, 857, 375, 9), (935, 375, 960, 375, 9),
    (955, 100, 955, 375, 9), (1078, 100, 1078, 375, 7), (1078, 375, 1300, 375, 9), (1078, 256, 1300, 256, 6),
    (1300, 100, 1300, 410, 9), (1300, 500, 1300, 912, 4), (1300, 912, 1300, 970, 9),
]
DOORS = {"kitchen": (896, 375), "passage": (1016, 385), "terrace": (1300, 455), "bar": (535, 810), "host": (690, 860)}
PATHS = {  # points walked from the dining area into each area
    "Kitchen": [(896, 420), DOORS["kitchen"], (896, 320)], "Bar": [(700, 815), DOORS["bar"], (525, 740)],
    "Host desk": [DOORS["host"], (560, 870)], "Restrooms": [(1016, 420), DOORS["passage"], (1016, 330)],
    "Outdoor seating": [(1240, 455), DOORS["terrace"], (1360, 455)], "Dining area": [],
}
SPOTS = {  # rectangles people stand in
    "Kitchen": (500, 175, 930, 285), "Bar": (495, 490, 555, 760), "Host desk": (500, 850, 640, 900),
    "Dining area": (680, 430, 1270, 900), "Restrooms": (975, 290, 1060, 365), "Outdoor seating": (1340, 420, 1610, 920),
}
TX, EXPONENT = -59.0, 2.4       # signal at 1 m, and how fast it fades with distance
ABOVE_M = 1.6                   # gateways hang this much higher than badges
ECHO = 1.5                      # direct signal against echoes (Rician K)
BODY_DB, BADGE_DB = 12.0, 2.5   # loss through the wearer; how much one badge differs from the next
THINGS_DB, LATER_DB = 3.0, 2.0  # furniture; what is moved between the teaching and today
GUESTS_DB = 2.5                 # guests between a badge and a gateway, coming and going over minutes
LOST = 0.15                     # share of signals a gateway misses


def _cross(ax, ay, bx, by, cx, cy, dx, dy):
    def side(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)
    return side(ax, ay, bx, by, cx, cy) * side(ax, ay, bx, by, dx, dy) < 0 and \
        side(cx, cy, dx, dy, ax, ay) * side(cx, cy, dx, dy, bx, by) < 0


class Field:
    """Decibels gained or lost at each place, alike within about 2 m."""
    STEP = 2 * PX_PER_M

    def __init__(self, rng, spread):
        self.seed, self.spread, self.at = rng.random(), spread, {}

    def _corner(self, i, j):
        if (i, j) not in self.at:           # the same whoever comes by first
            self.at[i, j] = random.Random(f"{self.seed} {i} {j}").gauss(0, self.spread)
        return self.at[i, j]

    def __call__(self, x, y):
        (i, a), (j, b) = divmod(x / self.STEP, 1), divmod(y / self.STEP, 1)
        w = (1 - a) * (1 - b), a * (1 - b), (1 - a) * b, a * b
        v = (self._corner(i, j), self._corner(i + 1, j), self._corner(i, j + 1), self._corner(i + 1, j + 1))
        return sum(p * q for p, q in zip(w, v)) / math.sqrt(sum(p * p for p in w))


class World:
    """One building. `open()` ends the quiet time in which the areas were taught: things have moved and guests are in."""

    def __init__(self, rng, gateways=GATEWAYS):
        self.rng = random.Random(rng.random())
        self.things = {g: Field(self.rng, THINGS_DB) for g in gateways}
        self.later, self.guests, self.asked = None, {}, {}

    def open(self):
        self.later = {g: Field(self.rng, LATER_DB) for g in self.things}
        return self

    def loss(self, gateway, x, y, t):
        out = self.things[gateway](x, y)
        if self.later:
            keep = math.exp(-max(0, t - self.asked.get(gateway, t)) / 120)
            self.asked[gateway] = t
            self.guests[gateway] = self.guests.get(gateway, GUESTS_DB) * keep + (1 - keep) * GUESTS_DB + \
                math.sqrt(1 - keep * keep) * self.rng.gauss(0, GUESTS_DB)
            out += self.later[gateway](x, y) + max(0, self.guests[gateway])
        return out


class Walker:
    def __init__(self, mac, zones, rng, stay=(20, 60), speed=1.1):
        """zones: {area name: weight} for where this person tends to go."""
        self.mac, self.zones, self.rng, self.stay, self.speed = mac, zones, rng, stay, speed
        self.area = rng.choices(list(zones), list(zones.values()))[0]
        self.x, self.y = self._spot(self.area)
        self.route, self.wait, self.facing = [], rng.uniform(*stay), rng.uniform(0, 6.28)
        self.busy = True                                    # working on the spot: the badge moves, the person does not go away
        self.differs, self.body, self.echo = rng.gauss(0, BADGE_DB), max(6, rng.gauss(BODY_DB, 2)), {}

    def _spot(self, area):
        x1, y1, x2, y2 = SPOTS[area]
        return self.rng.uniform(x1, x2), self.rng.uniform(y1, y2)

    def _way(self, area, spot):
        """From here to a spot in an area, through the doors."""
        return [spot] if area == self.area else list(reversed(PATHS[self.area])) + PATHS[area] + [spot]

    @property
    def moving(self):
        return bool(self.route) or self.busy

    def step(self, dt):
        left = self.speed * PX_PER_M * dt
        while self.route and left > 0:
            tx, ty = self.route[0]
            d = math.hypot(tx - self.x, ty - self.y)
            self.facing = math.atan2(ty - self.y, tx - self.x)
            if d <= left:
                self.x, self.y = self.route.pop(0)
                left -= d
            else:
                self.x += (tx - self.x) * left / d
                self.y += (ty - self.y) * left / d
                left = 0
        if self.route:
            return
        self.wait -= dt
        if self.rng.random() < dt / 6:                   # turn around now and then
            self.facing = self.rng.uniform(0, 6.28)
        if self.rng.random() < dt / 10:
            self.busy = not self.busy
        if self.wait <= 0:
            nxt = self.rng.choices(list(self.zones), list(self.zones.values()))[0]
            self.route, self.area = self._way(nxt, self._spot(nxt)), nxt
            self.wait = self.rng.uniform(*self.stay)

    def _echo(self, gateway, t):
        """Echoes add up or cancel out: several dB of change within a few centimetres, separately on each radio channel."""
        key = gateway, self.rng.randrange(3)                # the gateway happens to listen on one of the three
        old, x, y, when = self.echo.get(key, (0, self.x, self.y, -math.inf))
        same = math.exp(-math.hypot(self.x - x, self.y - y) / (0.05 * PX_PER_M) - (t - when) / (3 if self.moving else 20))
        new = complex(self.rng.gauss(0, math.sqrt(0.5)), self.rng.gauss(0, math.sqrt(0.5)))
        self.echo[key] = (old * same + new * math.sqrt(1 - same * same), self.x, self.y, t)
        return 20 * math.log10(max(1e-3, abs(math.sqrt(ECHO) + self.echo[key][0])) / math.sqrt(ECHO + 1))

    def signals(self, world, t):
        """One advert, as [(gateway id, rssi)] for the gateways that hear it."""
        out = []
        for gid, (_, gx, gy) in GATEWAYS.items():
            d = math.hypot((gx - self.x) / PX_PER_M, (gy - self.y) / PX_PER_M, ABOVE_M)
            loss = 10 * EXPONENT * math.log10(d) + world.loss(gid, self.x, self.y, t)
            loss += sum(w[4] for w in WALLS if _cross(self.x, self.y, gx, gy, *w[:4]))
            turn = math.atan2(gy - self.y, gx - self.x) - self.facing
            loss += self.body * (1 - math.cos(turn)) / 2        # badge on the chest, body in the way behind
            rssi = TX + self.differs - loss + self._echo(gid, t) + self.rng.gauss(0, 1.2)
            if self.rng.random() > LOST and rssi > -96:
                out.append((gid, round(rssi)))
        return out


class Teacher(Walker):
    """Somebody who stands on one marked spot after the other and turns around once on each."""
    def __init__(self, mac, rng, seconds):
        super().__init__(mac, {"Kitchen": 1}, rng)
        self.seconds = seconds

    def stand(self, x, y):
        self.x, self.y = (v + self.rng.gauss(0, 0.3 * PX_PER_M) for v in (x, y))     # nobody taps the plan exactly

    def step(self, dt):
        self.facing += 2 * math.pi * dt / self.seconds
        self.x += self.rng.gauss(0, 0.05 * PX_PER_M)
        self.y += self.rng.gauss(0, 0.05 * PX_PER_M)


class Thing(Walker):
    """A trolley: nobody's body in the way, and still unless somebody pushes it."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.body = 0

    @property
    def moving(self):
        return bool(self.route)


def marks(area, apart=1.9):
    """Spots to teach: about 2 m apart, where people stand in this area."""
    x1, y1, x2, y2 = SPOTS[area]
    nx, ny = (max(1, round((b - a) / PX_PER_M / apart + 0.3)) for a, b in ((x1, x2), (y1, y2)))
    if nx * ny == 1:                    # at least two in every area
        nx, ny = (2, 1) if x2 - x1 > y2 - y1 else (1, 2)
    return [(x1 + (i + .5) * (x2 - x1) / nx, y1 + (j + .5) * (y2 - y1) / ny) for i in range(nx) for j in range(ny)]


class Uploads:
    """What the gateways send. As with real ones, each sends about once a second on its own clock, now and then late,
    and a badge signals twice a second while it is moved but only every `still` seconds when it is not."""

    def __init__(self, rng, world, still=2.0):
        self.rng, self.world, self.still = rng, world, still
        self.box = {g: [] for g in GATEWAYS}        # heard but not sent yet: (when, badge, rssi)
        self.due, self.next, self.on_the_way = {}, {}, []

    def second(self, t, walkers):
        """Every message that arrives in the second that ends at `t`: [(when, gateway id, [(badge, rssi)])]."""
        rng = self.rng
        for w in walkers:
            at = self.next.get(w.mac, t - rng.random())
            if w.moving:
                at = min(at, t - rng.random())      # moving wakes the badge up
            while at <= t:
                for g, r in w.signals(self.world, at):
                    self.box[g].append((at, w.mac, r))
                at += 0.5 if w.moving else self.still
            self.next[w.mac] = at
        for g, box in self.box.items():
            due = self.due.get(g, t - rng.random())
            while due <= t:
                late = rng.uniform(0.5, 2) if rng.random() < 0.01 else rng.uniform(0.01, 0.15)
                self.on_the_way.append((due + late, g, [(m, r) for at, m, r in box if at <= due]))
                box[:] = [x for x in box if x[0] > due]
                due += rng.uniform(0.98, 1.06)
            self.due[g] = due
        self.on_the_way.sort(key=lambda u: u[0])
        n = sum(u[0] <= t for u in self.on_the_way)
        out, self.on_the_way = self.on_the_way[:n], self.on_the_way[n:]
        return out
