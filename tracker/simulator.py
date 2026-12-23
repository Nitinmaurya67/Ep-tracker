"""Pretend badges and gateways on the supplied floor plan, for the demo and for accuracy estimates.

This is a radio *model* (distance loss, wall loss, the wearer's body, random fading), not a measurement.
"""
import math
import random

PX_PER_M = 75     # the plan's own 1.2 m arrows are about 90 px long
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


def _cross(ax, ay, bx, by, cx, cy, dx, dy):
    def side(px, py, qx, qy, rx, ry):
        return (qx - px) * (ry - py) - (qy - py) * (rx - px)
    return side(ax, ay, bx, by, cx, cy) * side(ax, ay, bx, by, dx, dy) < 0 and \
        side(cx, cy, dx, dy, ax, ay) * side(cx, cy, dx, dy, bx, by) < 0


class Walker:
    def __init__(self, mac, zones, rng, stay=(20, 60), speed=1.1):
        """zones: {area name: weight} for where this person tends to go."""
        self.mac, self.zones, self.rng, self.stay, self.speed = mac, zones, rng, stay, speed
        self.area = rng.choices(list(zones), list(zones.values()))[0]
        self.x, self.y = self._spot(self.area)
        self.route, self.wait, self.facing = [], rng.uniform(*stay), rng.uniform(0, 6.28)

    def _spot(self, area):
        x1, y1, x2, y2 = SPOTS[area]
        return self.rng.uniform(x1, x2), self.rng.uniform(y1, y2)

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
        if self.wait <= 0:
            nxt = self.rng.choices(list(self.zones), list(self.zones.values()))[0]
            spot = self._spot(nxt)
            if nxt != self.area:
                self.route = list(reversed(PATHS[self.area])) + PATHS[nxt] + [spot]
                self.area = nxt
            else:
                self.route = [spot]
            self.wait = self.rng.uniform(*self.stay)

    def signals(self, tx=-59.0, exponent=2.4):
        """One advert, as [(gateway id, rssi)] for the gateways that hear it."""
        out = []
        for gid, (_, gx, gy) in GATEWAYS.items():
            d = max(0.5, math.hypot(gx - self.x, gy - self.y) / PX_PER_M)
            loss = 10 * exponent * math.log10(d)
            loss += sum(w[4] for w in WALLS if _cross(self.x, self.y, gx, gy, *w[:4]))
            turn = math.atan2(gy - self.y, gx - self.x) - self.facing
            loss += 14 * (1 - math.cos(turn)) / 2        # badge on the chest, body in the way behind
            rssi = tx - loss + self.rng.gauss(0, 4)
            if self.rng.random() > 0.15 and rssi > -96:
                out.append((gid, round(rssi)))
        return out


class Uploads:
    """What the gateways send. As with real ones, each sends about once a second on its own clock, now and then late,
    and a badge signals twice a second on the move but only every `still` seconds when it does not move."""

    def __init__(self, rng, still=2.0):
        self.rng, self.still = rng, still
        self.box = {g: [] for g in GATEWAYS}        # heard but not sent yet: (when, badge, rssi)
        self.due, self.next, self.on_the_way = {}, {}, []

    def second(self, t, walkers):
        """Every message that arrives in the second that ends at `t`: [(when, gateway id, [(badge, rssi)])]."""
        rng = self.rng
        for w in walkers:
            at = self.next.get(w.mac, t - rng.random())
            if w.route:
                at = min(at, t - rng.random())      # moving wakes the badge up
            while at <= t:
                for g, r in w.signals():
                    self.box[g].append((at, w.mac, r))
                at += 0.5 if w.route else self.still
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
