import math
import random
import time
import unittest

from tracker.locate import (AT_1M, BADGE_DB, CELL_M, CUT_DB, LOSS, MOST_CELLS, MOST_NEAR, SILENT, STRENGTHS, SignalMap, area, below, expected, fit, inside, limit,
                            metres, zone_at)


def box(id_, x1, y1, x2, y2, open_=False):
    return {"id": id_, "points": [[x1, y1], [x2, y1], [x2, y2], [x1, y2]], "open": open_}


def gateway(id_, x, y, **more):
    return {"id": id_, "x": x, "y": y, "height": 2.8, "at_1m": None, "loss": None} | more


class Formula(unittest.TestCase):
    def test_metres_and_signal_are_each_others_reverse(self):
        for d in (0.5, 1, 3.7, 20):
            self.assertAlmostEqual(metres(expected(d)), d)
        self.assertAlmostEqual(metres(AT_1M), 1)

    def test_fit_finds_the_formula(self):
        a, n = fit([(d, expected(d, -62, 2.1)) for d in (1, 2, 4, 8)])
        self.assertAlmostEqual(a, -62)
        self.assertAlmostEqual(n, 2.1)

    def test_fit_needs_different_distances(self):
        self.assertIsNone(fit([(2, -60)]))
        self.assertIsNone(fit([(2, -60), (2, -64)]))

    def test_a_firm_fit_stays_near_the_usual_loss(self):
        odd = [(3, -80), (4, -70)]                      # louder when further away: nonsense by itself
        self.assertLess(fit(odd)[1], 0)
        self.assertLess(abs(fit(odd, firm=30)[1] - LOSS), .5)


class Shapes(unittest.TestCase):
    def test_inside_and_size(self):
        z = [(0, 0), (4, 0), (4, 2), (2, 2), (2, 4), (0, 4)]                      # an L
        self.assertEqual((inside(1, 3, z), inside(3, 3, z), area(z)), (True, False, 12))
        self.assertIsNone(zone_at(9, 9, [box(1, 0, 0, 1, 1)]))


class Map(unittest.TestCase):
    PLAN = {"w": 1000, "h": 500, "m_per_px": .02}       # 20 m x 10 m: a room on the left, a room on the right
    ZONES = [box(1, 0, 0, .5, 1), box(2, .5, 0, 1, 1)]
    GATEWAYS = [gateway("left", .25, .5), gateway("right", .75, .5)]

    def make(self, spots=(), zones=None, gateways=None, plan=None):
        return SignalMap(plan or self.PLAN, zones or self.ZONES, gateways or self.GATEWAYS, list(spots))

    def follow(self, m, vec, seconds=10, weight=None, count=2):
        steps = m.steps(weight)
        b = m.begin(steps)
        for _ in range(seconds):
            b = m.follow(b, steps, vec, dict.fromkeys(vec, count))
        return b

    def heard(self, m, x, y, louder=0):
        """What the gateways hear from x, y (metres) if everything is as usual."""
        zone = 1 if x < 10 else 2
        return {g["id"]: expected(m.distance(g, x, y), *m.formula(g)) - m.walls(g, zone) + louder for g in m.gateways}

    def test_squares_belong_to_the_right_area(self):
        m = self.make()
        self.assertEqual((m.n, m.size, len(m.members[1])), (200, CELL_M, 100))
        self.assertTrue(all((x < 10) == (z == 1) for x, z in zip(m.x, m.zone)))

    def test_a_tiny_area_gets_a_square_too(self):
        m = self.make(zones=[*self.ZONES, box(3, .3, .3, .31, .32)])
        self.assertEqual(len(m.members[3]), 1)
        self.assertGreater(m.places(m.begin(m.steps()))[3], 0)

    def test_big_plans_get_bigger_squares(self):
        m = self.make(plan=self.PLAN | {"m_per_px": .2})                          # 200 m x 100 m
        self.assertLess(m.n, 1.3 * MOST_CELLS)
        self.assertGreater(m.size, 5)

    def test_position(self):
        m = self.make()
        for x, y in ((5, 5), (15, 5), (3, 5)):
            b = self.follow(m, self.heard(m, x, y))
            zone = 1 if x < 10 else 2
            self.assertGreater(m.places(b)[zone], .9)
            self.assertAlmostEqual(sum(m.places(b).values()), 1)
            self.assertLess(abs(m.spot(b, zone)[0] - x), 1.5)

    def test_no_evidence_and_silence_are_different(self):
        m = self.make()
        steps = m.steps()
        self.assertIsNone(m.follow(m.begin(steps), steps, {}, {}))
        self.assertIsNone(m.follow(m.begin(steps), steps, {"unknown": -60}, {}))
        alone = m.places(self.follow(m, {"left": -90}, 5))
        silent = m.places(self.follow(m, {"left": -90, "right": SILENT}, 5))
        self.assertGreater(silent[1], alone[1] + .05)                             # the right one hears nothing: so she is left

    def test_weaker_than_the_ones_that_were_named(self):
        m = self.make()
        where = lambda right: m.places(self.follow(m, {"left": -80, "right": right}, 5))[1]
        self.assertLess(where(below(-60)), where(below(-85)))                     # the lower the limit, the further from the right one
        self.assertEqual(where(-103.4), where(SILENT))                            # a signal hardly received at all is no limit
        self.assertEqual([limit(v) for v in (below(-70), SILENT, -103.4)], [-70, CUT_DB, CUT_DB])

    def test_a_loud_badge_is_recognised_as_loud(self):
        m = self.make()
        for louder in (-5, 5):
            b = self.follow(m, self.heard(m, 5, 5, louder), 40)
            likely = STRENGTHS[max(range(len(STRENGTHS)), key=lambda i: sum(b[i]))]
            self.assertEqual(likely > 0, louder > 0)
            self.assertGreater(m.places(b)[1], .9)

    def test_known_strength_is_the_starting_point(self):
        m = self.make()
        self.assertGreater(sum(m.begin(m.steps(), [0, 0, 1])[2]), .9)
        self.assertAlmostEqual(sum(map(sum, m.begin(m.steps(), [0, 0, 1]))), 1)

    def test_a_place_where_somebody_seldom_goes_needs_more_evidence(self):
        m = self.make()
        between = {"left": -85, "right": -85}
        self.assertGreater(m.places(self.follow(m, between, weight={2: .25}))[1], m.places(self.follow(m, between))[1] + .1)

    def test_a_spot_teaches_its_surroundings(self):
        m = self.make()
        there = {"x": .9, "y": .5, "vec": {"left": -70, "right": -70}}
        taught = self.make([there])
        near, far = (min(range(m.n), key=lambda k: math.hypot(m.x[k] - x, m.y[k] - 5)) for x in (18, 1))
        self.assertGreater(m.expect["left"][near], 90)
        self.assertLess(taught.expect["left"][near] - 70, (m.expect["left"][near] - 70) / 2)        # one odd spot: believed, not fully
        self.assertLess(abs(taught.expect["left"][far] - m.expect["left"][far]), 8)

    def test_a_spot_counts_only_for_gateways_that_were_there(self):
        m = self.make([{"x": .9, "y": .5, "vec": {"right": -80}}, {"x": .2, "y": .5, "vec": {}}])
        self.assertEqual(set(m.expect), {"left", "right"})
        self.assertEqual(m.formula(m.gateways[0]), (AT_1M - 6, LOSS))              # nothing known about the left one

    def test_a_measured_gateway_uses_its_own_formula(self):
        m = self.make(gateways=[gateway("left", .25, .5, at_1m=-50, loss=2), self.GATEWAYS[1]])
        self.assertEqual(m.formula(m.gateways[0]), (-50, 2))

    def test_very_many_gateways(self):
        rng = random.Random(1)
        m = self.make(gateways=[gateway(f"g{i}", rng.random(), rng.random()) for i in range(80)])
        b = self.follow(m, {f"g{i}": -20 for i in range(80)}, 3)                    # impossible signals: no crash, still a share for everyone
        self.assertAlmostEqual(sum(m.places(b).values()), 1)

    def test_forecast(self):
        good = self.make().forecast(40)
        self.assertGreater(min(v["right"] for v in good.values()), .8)
        near = [gateway("a", .1, .5), gateway("b", .15, .5)]                        # both at one end
        worse = self.make(zones=[box(1, 0, 0, .8, 1, True), box(2, .8, 0, 1, 1, True)], gateways=near).forecast(40)
        self.assertLess(worse[2]["right"], .8)
        self.assertEqual((worse[2]["mixed"], worse[1]["mixed"]), (1, 2))
        self.assertEqual(self.make().forecast(40), good)                            # the same answer every time

    def test_odd_outlines_do_not_keep_the_pc_busy(self):
        big, line = {"w": 1000, "h": 1000, "m_per_px": .4}, {"id": 1, "open": True, "points": [[0, 0], [1, .999], [1, 1]]}
        m = self.make(plan=big, zones=[line])                                       # 80 square metres, near 80,000 squares
        self.assertGreater(m.n, 0)
        self.assertLessEqual(m.nx * m.ny, MOST_NEAR + 9)
        many = [box(i, i % 20 / 20, i // 20 / 20, (i % 20 + .9) / 20, (i // 20 + .9) / 20) for i in range(400)]
        crowd = [gateway(f"g{i}", (i % 8) / 8, (i // 8) / 8) for i in range(60)]
        start = time.perf_counter()
        self.assertEqual(len(self.make(plan=big, zones=many[:60], gateways=crowd).forecast()), 60)
        self.assertLess(time.perf_counter() - start, 30)

    def test_usual_differences_between_badges(self):
        self.assertTrue(min(STRENGTHS) < -BADGE_DB and max(STRENGTHS) > BADGE_DB)


if __name__ == "__main__":
    unittest.main()
