"""Self-training: what is collected, what is learned from it, and that nothing worse is ever kept."""
import json
import math
import random
import time
import unittest

from tests import test_mqtt
from tracker import lab, learn
from tracker.anchors import AnchorEngine
from tracker.db import DB
from tracker.locate import AT_1M, LOSS, expected

NOON = time.mktime((2026, 1, 5, 12, 0, 0, 0, 0, -1))


class Base(unittest.TestCase):
    """Three people walk about in the seeded lab and report every two seconds, so that a round is quick."""
    BODY = 12

    def setUp(self):
        self.db, self.rng, self.t = DB(":memory:"), random.Random(3), NOON
        self.addCleanup(self.db.con.close)
        lab.seed(self.db)
        self.db.run("UPDATE gateways SET mac='1-'||substr(id,7)")
        self.db.put("report_every_s", 2)
        for i in range(3):
            self.db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,(SELECT id FROM roles WHERE name='Engineer'),?,'2026-01-01','00:00','23:59')", f"P{i}", f"b{i}")
        self.eng = AnchorEngine(self.db)
        self.eng.round_size = 360
        self.at = [[self.rng.uniform(1, 21), self.rng.uniform(1, 6)] for _ in range(3)]

    def work(self, looks, weaker=None):
        """weaker: {number of an anchor: decibels}"""
        places = lab.places()
        for n in range(looks):
            for i, at in enumerate(self.at):
                if self.rng.random() < .1:
                    self.aim = getattr(self, "aim", {}) | {i: (self.rng.uniform(1, 21), self.rng.uniform(1, 6))}
                tx, ty = getattr(self, "aim", {}).get(i, at)
                d = math.hypot(tx - at[0], ty - at[1]) or 1
                at[0], at[1], facing = at[0] + (tx - at[0]) * min(1, 1.6 / d), at[1] + (ty - at[1]) * min(1, 1.6 / d), self.rng.uniform(0, 6.28)
                heard = []
                for a, (ax, ay) in enumerate(places, 1):
                    far = math.hypot(ax - at[0], ay - at[1], 1.8)
                    r = expected(far, AT_1M, LOSS) - self.BODY * (1 - math.cos(math.atan2(ay - at[1], ax - at[0]) - facing)) / 2 - (weaker or {}).get(a, 0) + self.rng.gauss(0, 3)
                    if r > -95:
                        heard.append(((f"1-{a}",), round(r)))
                self.eng.report(f"b{i}", heard, None, self.t)
            for _ in range(2):
                self.t += 1
                self.eng.tick(self.t)

    @property
    def have(self):
        return self.eng.trainer.have(1)


class Learning(Base):
    def test_weak_anchor_is_found_out(self):
        before = bytes(self.eng.map(1).expect["anchor4"])
        self.work(121, {4: 10})
        self.assertEqual(self.have, 360)                                        # a full round, and no more than that
        people = {i: p.belief for i, p in self.eng.people.items()}
        self.eng.trainer.run(self.t, 0)
        [r] = self.eng.learned[1]["rounds"]
        self.assertTrue(r["kept"], r)
        after = self.eng.map(1).expect
        near = [k for k in range(self.eng.map(1).n) if self.eng.map(1).x[k] < 13]
        self.assertGreater(sum(after["anchor4"][k] - before[k] for k in near) / len(near), 3)       # whole -dBm: expected weaker now
        self.assertEqual({i: p.belief for i, p in self.eng.people.items()}, people)                 # nobody was lost on the way
        self.assertEqual(self.have, 0)
        self.assertNotIn("P0", self.db.one("SELECT data FROM learned")["data"])
        again = AnchorEngine(self.db)                                           # after a restart
        self.assertEqual(again.map(1).expect["anchor4"], after["anchor4"])
        self.db.run("UPDATE gateways SET x=.5,moved=? WHERE id='anchor4'", self.t + 5)
        self.eng.reload()                                                       # it hangs somewhere else now
        self.assertEqual(sorted(self.eng.learned[1]["signals"]), [f"anchor{i}" for i in (1, 2, 3, 5, 6, 7, 8)])
        self.t += 700
        self.work(121)
        self.eng.trainer.run(self.t, 0)                                         # learned anew for that place
        since = self.eng.learned[1]["since"]
        self.assertEqual((len(since), since["anchor4"] > since["anchor1"]), (8, True))
        self.db.put("learn", False)
        self.eng.reload()
        self.assertEqual((self.eng.map(1).learned, self.eng.trainer.state()), ({}, None))

    def test_not_too_often_and_not_on_an_old_plan(self):
        self.work(121)
        self.eng.trainer.run(self.t, 0)
        self.eng.trainer.rows = {1: {1: [{"looks": [0] * 999}]}}
        self.eng.trainer.run(self.t + 60, 0)                                    # the next one has to wait
        self.assertEqual(self.have, 999)
        self.db.run("UPDATE gateways SET height=2 WHERE id='anchor1'")
        self.eng.reload()
        self.assertEqual(self.have, 0)                                          # collected with another plan

    def test_plan_changed_during_a_round(self):
        self.work(60, {4: 10})
        real = self.eng.make_map

        def change(*a):
            self.db.run("UPDATE gateways SET height=2 WHERE id='anchor1'")
            self.eng.reload()
            return real(*a)
        self.eng.make_map = change
        self.assertIsNone(self.eng.trainer.round(1, self.t))
        self.assertEqual(self.db.all("SELECT * FROM learned"), [])

    def test_a_badge_that_lies_still_goes_on_where_it_was(self):
        rows = lambda: len(self.eng.trainer.rows[1][1])
        self.work(5)
        self.t += 60                                        # still, so only one report a minute
        self.work(5)
        self.assertEqual(rows(), 1)
        self.t += 200                                       # lost
        self.work(5)
        self.assertEqual(rows(), 2)

    def test_only_people_on_duty_outside_private_areas(self):
        self.db.run("UPDATE zones SET private=1")
        self.db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,kind) VALUES('Trolley',1,'b2x','00:00','23:59','item')")
        self.eng.reload()
        self.work(10)
        self.assertEqual(self.have, 0)
        self.db.run("UPDATE zones SET private=0")
        self.db.run("UPDATE staff SET notice_date=NULL WHERE id>1")
        self.eng.reload()
        self.work(10)
        self.assertEqual(self.have, 10)
        self.db.put("learn", False)
        self.eng.reload()
        self.work(5)
        self.assertEqual(self.have, 10)


class Switch(test_mqtt.Base):
    def test_switch_and_start_over(self):
        app = self.app()
        self.assertEqual(app.engine.trainer.state()[1], {"have": 0, "need": 1500, "busy": False, "looks": 0, "rounds": []})
        app.db.run("INSERT INTO gateways(id,mac,name,plan_id,x,y) VALUES('g1','g1','Hall',1,.5,.5)")
        zone, signals = app.db.one("SELECT id FROM zones")["id"], lambda: app.engine.map(1).learned
        found = {"g1": [[.5, .5, zone, 50, -60]]}
        app.db.run("INSERT INTO learned VALUES(1,?)", json.dumps({"looks": 900, "signals": found, "rounds": [{"ts": 5, "gain": .1, "error": .01, "kept": True}]}))
        app.engine.reload()
        self.assertEqual((signals(), app.engine.snapshot(NOON)["training"][1]["rounds"]), (found, [[5, .1, True]]))
        self.ask(app, "PUT", "/api/learning", {"on": False})
        self.assertEqual((signals(), app.engine.snapshot(NOON)["training"]), ({}, None))
        self.ask(app, "PUT", "/api/learning", {"on": True})
        self.assertEqual(signals(), found)
        self.ask(app, "DELETE", "/api/learning/1")
        self.assertEqual((signals(), app.db.all("SELECT * FROM learned")), ({}, []))


class Better(unittest.TestCase):
    def test_better(self):
        rng = random.Random(1)
        old = [[rng.gauss(-1, .3) for _ in range(150)] for _ in range(3)]
        gain, error = learn.better([[v + .2 for v in r] for r in old], old)
        self.assertAlmostEqual(gain, .2)
        self.assertLess(error, 1e-6)
        gain, error = learn.better([[rng.gauss(-1, .3) for _ in r] for r in old], old)
        self.assertLess(gain, 3 * error)
        self.assertEqual(learn.better([[1.0] * 20], [[0.0] * 20])[1], math.inf)      # too little to say anything


if __name__ == "__main__":
    unittest.main()
