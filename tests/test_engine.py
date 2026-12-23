import json
import time
import unittest

from tracker import parser, seed
from tracker.db import DB
from tracker.engine import Engine, likelihoods, on_shift, zone_at

T0 = time.mktime((2026, 1, 5, 10, 0, 0, 0, 0, -1))       # a Monday, 10:00
BADGE = "c49a01223b4f"
SPOT = {"Kitchen": (760, 235), "Outdoor seating": (1560, 660), "Dining area": (980, 660), "Restrooms": (1016, 330)}


class Base(unittest.TestCase):
    def setUp(self):
        self.db, self.events = DB(":memory:"), []
        seed.seed(self.db)
        self.z = {z["name"]: z["id"] for z in self.db.all("SELECT * FROM zones")}
        for name, (x, y) in SPOT.items():
            self.db.run("INSERT INTO gateways VALUES(?,?,1,?,?)", self.gw(name), name, x / seed.W, y / seed.H)
        self.add("Asha", "Kitchen staff", BADGE)
        self.e = Engine(self.db, lambda k, d: self.events.append((k, d)))
        self.t = T0
        self.addCleanup(self.db.con.close)

    @staticmethod
    def gw(name):
        return name.split()[0].lower()

    def add(self, name, role, badge, start="09:00", end="18:00", notice="2026-01-01"):
        return self.db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,notice_date) VALUES(?,"
                           "(SELECT id FROM roles WHERE name=?),?,?,?,?)", name, role, badge, start, end, notice)

    def stand(self, where, seconds, badge=BADGE):
        for _ in range(seconds):
            self.t += 1
            for name in SPOT:
                self.e.heard(self.gw(name), [(badge, -50 if name == where else -85, None)] if where else [], self.t)
            self.e.tick(self.t)

    def vio(self):
        return self.db.all("SELECT * FROM violations ORDER BY id")


class Rules(Base):
    def test_alert_within_five_seconds_and_logged(self):
        self.stand("Kitchen", 20)
        self.assertEqual(self.vio(), [])
        self.stand("Outdoor seating", 30)
        self.stand("Kitchen", 10)
        v, = self.vio()
        self.assertEqual((v["staff_name"], v["zone_name"], v["reason"]), ("Asha", "Outdoor seating", "Not allowed here"))
        self.assertLessEqual(v["alerted"] - (T0 + 20), 5)
        self.assertAlmostEqual(v["ended"] - v["started"], 30, delta=4)
        self.assertEqual([k for k, _ in self.events].count("violation"), 1)

    def test_short_visits(self):
        self.stand("Dining area", 50)                     # one minute allowed
        self.assertEqual(self.vio(), [])
        self.stand("Dining area", 20)
        self.assertEqual(self.vio()[0]["reason"], "Stayed too long")

    def test_brief_step_back_is_one_violation(self):
        for where, n in (("Outdoor seating", 15), ("Kitchen", 10), ("Outdoor seating", 15)):
            self.stand(where, n)
        self.assertEqual(len(self.vio()), 1)

    def test_relaxing_the_rule_ends_the_violation(self):
        self.stand("Outdoor seating", 15)
        self.db.run("UPDATE rules SET mode='allow'")
        self.e.reload()
        self.stand("Outdoor seating", 2)
        self.assertIsNotNone(self.vio()[0]["ended"])

    def test_restart_closes_open_records(self):
        self.stand("Outdoor seating", 15)
        Engine(self.db)
        self.assertIsNotNone(self.vio()[0]["ended"])

    def test_deleting_the_area_someone_is_in(self):
        self.stand("Outdoor seating", 15)
        self.db.run("DELETE FROM zones WHERE id=?", self.z["Outdoor seating"])
        self.e.reload()
        self.stand("Kitchen", 10)
        self.assertEqual(self.e.people[1].zone, self.z["Kitchen"])

    def test_area_inside_another_wins(self):
        small = {"id": 99, "points": [[.4, .5], [.6, .5], [.6, .7], [.4, .7]]}
        self.assertEqual(zone_at(.5, .6, [*self.e.zones.values(), small])["id"], 99)


class Permission(Base):
    def allow(self, where, minutes):
        v = self.vio()[-1]
        self.db.run("UPDATE violations SET ack_at=1,ack_by='boss',outcome='permitted' WHERE id=?", v["id"])
        self.db.run("INSERT INTO passes(staff_id,zone_id,violation_id,given_by,until) VALUES(1,?,?,'boss',?)",
                    self.z[where], v["id"], self.t + minutes * 60)
        self.e.reload()

    def test_no_alert_while_allowed_and_one_when_the_time_is_over(self):
        self.stand("Outdoor seating", 10)
        self.allow("Outdoor seating", 30)
        over = self.t + 1800
        for where in ("Outdoor seating", "Kitchen", "Outdoor seating"):
            self.stand(where, 60)
        self.assertEqual(len(self.vio()), 1)
        self.assertLess(self.vio()[0]["ended"], T0 + 13)
        self.stand("Outdoor seating", 1625)
        self.assertEqual(len(self.vio()), 2)
        v = self.vio()[1]
        self.assertEqual((v["reason"], v["started"]), ("Allowed time is over", over))
        self.assertLess(v["alerted"] - over, 3)

    def test_short_visit_limit_starts_after_the_allowed_time(self):
        self.stand("Dining area", 70)
        self.allow("Dining area", 2)
        self.stand("Dining area", 170)
        self.assertEqual(len(self.vio()), 1)
        self.stand("Dining area", 15)
        self.assertEqual([v["reason"] for v in self.vio()], ["Stayed too long"] * 2)

    def test_taking_it_back_reopens_the_same_violation(self):
        self.stand("Outdoor seating", 10)
        self.allow("Outdoor seating", 30)
        self.stand("Outdoor seating", 5)
        self.db.run("UPDATE violations SET ack_at=NULL")
        self.db.run("UPDATE passes SET until=?", self.t)
        self.e.reload()
        self.stand("Outdoor seating", 5)
        self.assertEqual([v["ended"] for v in self.vio()], [None])

    def test_ending_it_early_starts_a_new_violation(self):
        self.stand("Outdoor seating", 10)
        self.allow("Outdoor seating", 30)
        self.stand("Outdoor seating", 5)
        self.db.run("UPDATE passes SET until=?", self.t)
        self.e.reload()
        self.stand("Outdoor seating", 5)
        self.assertEqual([v["ack_at"] for v in self.vio()], [1, None])

    def test_repeats_are_shown_as_one(self):
        self.add("Bilal", "Kitchen staff", "c49a01223b50")
        self.e.reload()
        for _ in range(3):
            self.stand("Outdoor seating", 10)
            self.stand("Kitchen", 40)
        self.stand("Outdoor seating", 10, badge="c49a01223b50")
        a = self.e.snapshot(self.t)["alerts"]
        self.assertEqual([(x["staff_name"], x["ids"]) for x in a], [("Bilal", [4]), ("Asha", [3, 2, 1])])
        self.assertEqual(a[1]["first"], self.vio()[0]["started"])

    def test_repeats_are_split_by_shift_not_at_midnight(self):
        self.db.run("UPDATE staff SET shift_start='22:00',shift_end='06:00'")
        self.e.reload()
        for hours in (13.9, 14.1, 37):                     # 23:54, 00:06 the same night, and the night after
            self.t = T0 + hours * 3600
            self.stand("Outdoor seating", 10)
            self.stand("Kitchen", 10)
        self.assertEqual([x["ids"] for x in self.e.snapshot(self.t)["alerts"]], [[3], [2, 1]])


class TrackingOff(Base):
    def off(self):
        return self.db.all("SELECT * FROM health WHERE kind='tracking off'")

    def restart(self, after):
        self.t += after
        self.e = Engine(self.db, lambda k, d: self.events.append((k, d)))
        self.stand("Kitchen", 5)

    def test_time_without_the_program_is_recorded(self):
        self.stand("Kitchen", 20)
        self.restart(7200)
        h, = self.off()
        self.assertAlmostEqual(h["started"], T0 + 20, delta=10)
        self.assertEqual((h["ended"], h["ref"]), (T0 + 7221, "1"))
        self.assertEqual([d["people"] for k, d in self.events if k == "off"], [1])

    def test_it_starts_after_the_last_thing_recorded(self):
        self.stand(None, 4)
        self.stand("Kitchen", 22)
        last = self.db.one("SELECT ended FROM visits")["ended"]
        self.assertLess(self.db.get("last_alive"), last)  # stays and the heartbeat are saved at different moments
        self.restart(600)
        self.assertEqual(self.off()[0]["started"], last)

    def test_quick_restart_is_not(self):
        self.stand("Kitchen", 20)
        self.restart(15)
        self.assertEqual(self.off(), [])

    def test_clock_set_back(self):
        self.stand("Kitchen", 20)
        self.t -= 3600
        for _ in range(10):                               # what the kitchen heard "an hour from now" must not count
            self.t += 1
            for name in SPOT:
                self.e.heard(self.gw(name), [(BADGE, -80, None)] if name == "Outdoor seating" else [], self.t)
            self.e.tick(self.t)
        self.assertEqual(self.e.vector(BADGE, self.t), {"kitchen": -100, "dining": -100, "outdoor": -80, "restrooms": -100})
        self.assertEqual([p["zone_id"] for p in self.e.snapshot(self.t)["people"]], [self.z["Outdoor seating"]])
        self.assertEqual((self.off(), len(self.vio())), ([], 1))

    def test_nobody_is_bothered_about_the_night(self):
        self.t = T0 + 10 * 3600
        self.stand("Kitchen", 5)
        self.restart(3600)
        self.assertEqual([h["ref"] for h in self.off()], ["0"])
        self.assertEqual(self.events, [])

    def test_sleeping_pc_does_not_stretch_a_visit(self):
        self.stand("Outdoor seating", 20)
        self.t += 3600
        self.e.tick(self.t)                               # awake, but no gateway has reported yet
        self.stand("Outdoor seating", 15)
        a, b = self.db.all("SELECT * FROM visits ORDER BY id")
        self.assertLessEqual(a["ended"], T0 + 20)
        self.assertGreater(b["started"], T0 + 3600)
        self.assertEqual((len(self.off()), len(self.vio())), (1, 2))
        self.assertEqual(self.db.all("SELECT * FROM health WHERE kind='gateway offline'"), [])       # no false alarm on waking up


class Privacy(Base):
    def test_private_area_is_never_recorded(self):
        self.stand("Kitchen", 10)
        self.stand("Restrooms", 120)
        self.assertEqual({v["zone_name"] for v in self.db.all("SELECT * FROM visits")}, {"Kitchen"})
        me = self.e.snapshot(self.t)["people"][0]
        self.assertEqual((me["status"], me["zone_id"], me["since"]), ("private", None, None))

    def test_off_duty_is_not_tracked(self):
        self.t = T0 + 8 * 3600 + 60                       # 18:01
        self.stand("Outdoor seating", 30)
        self.assertEqual(self.vio() + self.db.all("SELECT * FROM visits"), [])
        self.assertEqual(self.e.heard_of, {})             # not even kept in memory

    def test_no_written_notice_means_no_tracking(self):
        self.db.run("UPDATE staff SET notice_date=NULL")
        self.e.reload()
        self.stand("Outdoor seating", 30)
        self.assertEqual(self.vio() + self.db.all("SELECT * FROM visits"), [])
        self.assertEqual(self.e.snapshot(self.t)["people"][0]["status"], "no notice")

    def test_guest_phones_are_not_kept(self):
        self.e.heard("kitchen", [("aabbccddeeff", -40, None)], self.t)
        self.assertNotIn("aabbccddeeff", self.e.heard_of)
        self.assertEqual(self.e.pairing, {})

    def test_overnight_shift(self):
        s = {"shift_start": "22:00", "shift_end": "06:00", "days": "1"}
        self.assertEqual(on_shift(s, T0 + 12.5 * 3600), "2026-01-05")
        self.assertEqual(on_shift(s, T0 + 18 * 3600), "2026-01-05")      # Tuesday 04:00 belongs to Monday
        self.assertIsNone(on_shift(s, T0))
        self.assertIsNone(on_shift(s, T0 - 6 * 3600))                    # Monday 04:00 belongs to Sunday

    def test_old_records_are_deleted(self):
        self.stand("Outdoor seating", 15)
        self.stand("Kitchen", 10)
        self.db.purge(self.t + 31 * 86400)
        self.assertEqual((self.db.all("SELECT * FROM visits"), len(self.vio())), ([], 1))
        self.db.purge(self.t + 181 * 86400)
        self.assertEqual(self.vio(), [])


class Health(Base):
    def open(self):
        return {(h["kind"], h["label"]) for h in self.e.snapshot(self.t)["health"]}

    def test_silent_gateway_and_missing_badge(self):
        self.stand("Kitchen", 5)
        for _ in range(400):
            self.t += 1
            self.e.heard("kitchen", [], self.t)
            self.e.tick(self.t)
        self.assertIn(("badge not seen", "Asha"), self.open())
        self.assertIn(("gateway offline", "Dining area"), self.open())
        self.assertNotIn(("gateway offline", "Kitchen"), self.open())
        self.stand("Kitchen", 3)
        self.assertEqual(self.open(), set())

    def test_low_battery(self):
        self.e.heard("kitchen", [(BADGE, -50, 2300)], self.t + 1)
        self.e.tick(self.t + 1)
        self.assertIn(("low battery", "Asha"), self.open())

    def test_a_restart_does_not_fix_a_problem(self):
        self.db.put("badge_missing_s", 60)
        self.e.reload()
        self.stand("Kitchen", 5)
        self.e.heard("bar", [(BADGE, -50, 2400)], self.t)               # a low battery
        for _ in range(70):                                             # then her badge and the kitchen gateway go silent
            self.t += 1
            for name in SPOT:
                if name != "Kitchen":
                    self.e.heard(self.gw(name), [], self.t)
            self.e.tick(self.t)
        def problems():
            return {h["kind"]: (h["started"], h["ended"]) for h in self.db.all("SELECT * FROM health WHERE kind<>'tracking off'")}
        before = problems()
        self.assertEqual((set(before), {e for _, e in before.values()}),
                         ({"gateway offline", "badge not seen", "low battery"}, {None}))
        self.events.clear()
        self.t += 600
        self.e = Engine(self.db, lambda k, d: self.events.append((k, d)))
        self.e.tick(self.t)
        self.assertEqual(problems(), before)                            # nothing was heard yet, so nothing is fixed
        self.stand("Kitchen", 3)
        self.assertEqual({k for k, (_, e) in problems().items() if e}, {"gateway offline", "badge not seen"})
        self.e.heard("kitchen", [(BADGE, -50, 3000)], self.t)
        self.stand("Kitchen", 1)
        self.assertNotIn(None, [e for _, e in problems().values()])
        self.assertEqual([k for k, _ in self.events if k == "health"], [])      # and nobody was told twice

    def test_problems_are_dated_from_when_the_device_was_last_heard(self):
        self.stand("Kitchen", 10)
        self.stand(None, 400)
        since = {h["kind"]: h["started"] for h in self.db.all("SELECT kind,started FROM health")}
        self.assertEqual(since["badge not seen"], T0 + 10)
        for name in SPOT:                                 # the gateways go quiet as well
            self.e.gw_seen[self.gw(name)] = self.t - 90
        self.e.tick(self.t + 1)
        self.assertEqual({h["started"] for h in self.db.all("SELECT * FROM health WHERE kind='gateway offline'")}, {self.t - 90})


class OwnClocks(Base):
    """Real gateways do not send at the same moment, so what one second brings is often incomplete."""

    def send(self, *names, at="Kitchen"):
        for name in names:
            self.e.heard(self.gw(name), [(BADGE, -50 if name == at else -85, None)] if at else [], self.t)

    def second(self):
        self.t += 1
        self.e.tick(self.t)

    def where(self):
        p = self.e.snapshot(self.t)["people"][0]
        return next((n for n, i in self.z.items() if i == p["zone_id"]), p["status"])

    def test_a_late_gateway_does_not_move_anyone(self):
        self.stand("Kitchen", 20)
        for _ in range(20):                               # the kitchen's messages stop coming; the others still hear her
            self.t += 1
            self.send("Outdoor seating", "Restrooms")
            self.e.heard("dining", [(BADGE, -70, None)], self.t)
            self.e.tick(self.t)
            self.assertEqual(self.where(), "Kitchen")
        self.assertEqual(self.vio(), [])

    def test_a_silent_gateway_is_left_out_of_the_comparison(self):
        taught = {"Kitchen": (-50, -70, -85, -85), "Dining area": (-90, -65, -85, -85),
                  "Outdoor seating": (-95, -70, -50, -95), "Restrooms": (-80, -75, -95, -50)}
        for name, row in taught.items():
            for _ in range(5):
                self.db.run("INSERT INTO fingerprints(zone_id,ts,vec) VALUES(?,?,?)", self.z[name], self.t,
                            json.dumps(dict(zip(("kitchen", "dining", "outdoor", "restrooms"), row))))
        self.e.reload()
        for _ in range(20):                               # in the kitchen, whose own gateway has no power
            self.t += 1
            for g, r in (("dining", -70), ("outdoor", -85), ("restrooms", -85)):
                self.e.heard(g, [(BADGE, r, None)], self.t)
            self.e.tick(self.t)
        self.assertEqual(self.where(), "Kitchen")

    def test_an_unknown_signal_says_nothing(self):
        taught = {1: [bytes([50, 52]), bytes([80, 84])], 2: [bytes([80, 82]), bytes([60, 58])], 3: [], 4: [b"", b""]}
        self.assertEqual(likelihoods([None, -75], taught), likelihoods([-75], {z: c[1:] for z, c in taught.items()}))
        self.assertEqual(max(likelihoods([-55, None], taught).items(), key=lambda x: x[1])[0], 1)
        self.assertEqual(likelihoods([None, None], taught), {})
        many = {1: [bytes([50])] * 80, 2: [bytes([99])] * 80}               # far from everything on 80 gateways: no crash
        self.assertEqual(set(likelihoods([-75] * 80, many)), {1, 2})

    def test_a_still_badge_heard_in_pieces(self):
        for _ in range(6):                                # one advert every five seconds, reaching us over two
            self.t += 1
            self.send("Outdoor seating", "Dining area")
            for name in ("Kitchen", "Restrooms"):
                self.e.heard(self.gw(name), [], self.t)
            self.e.tick(self.t)
            self.t += 1
            self.send("Kitchen", "Restrooms")
            for name in ("Outdoor seating", "Dining area"):
                self.e.heard(self.gw(name), [], self.t)
            self.e.tick(self.t)
            self.assertEqual(self.where(), "Kitchen")
            for _ in range(3):
                self.t += 1
                for name in SPOT:
                    self.e.heard(self.gw(name), [], self.t)
                self.e.tick(self.t)
        self.assertEqual({v["zone_name"] for v in self.db.all("SELECT zone_name FROM visits")}, {"Kitchen"})

    def test_hearing_nothing_is_not_the_same_as_sending_nothing(self):
        def after(seconds, *sending, every=1):
            for i in range(seconds):
                self.t += 1
                self.send(*sending, at=None)
                if i % every == 0:
                    self.e.heard("dining", [(BADGE, -50, None)], self.t)
            return self.e.vector(BADGE, self.t)
        self.stand("Kitchen", 5)
        self.assertEqual(after(2, *SPOT), {"dining": -50, "kitchen": -50, "outdoor": -85, "restrooms": -85})     # still fresh
        everyone = {"dining": -50, "kitchen": -100, "outdoor": -100, "restrooms": -100}
        self.assertEqual(after(1, *SPOT), everyone)                                          # two whole rounds without it
        self.assertEqual(after(3, "Kitchen"), {"dining": -50, "kitchen": -100})
        self.assertEqual(after(20, "Kitchen"), {"dining": -50, "kitchen": -100})
        self.assertEqual(after(2, *SPOT), {"dining": -50, "kitchen": -100})                  # the others have only just come back
        self.assertEqual(after(2, *SPOT), everyone)
        self.stand("Kitchen", 5)
        self.assertEqual(after(6, *SPOT, every=5), {"dining": -50})                          # standing still: rounds take longer
        self.assertEqual(after(6, *SPOT, every=5), everyone)

    def test_a_round_is_one_message_from_every_gateway_that_hears_the_badge(self):
        def rounds(n):
            for _ in range(n):
                self.t += 1
                self.send("Restrooms", at=None)
                for i, g in enumerate(("kitchen", "dining", "outdoor")):        # one after the other
                    self.e.heard(g, [(BADGE, -60, None)], self.t + i / 10)
            return self.e.vector(BADGE, self.t + .2).get("restrooms")
        for _ in range(12):
            self.t += 1
            self.send(*SPOT, at=None)
        self.assertEqual((rounds(2), rounds(1)), (None, -100))
        for _ in range(25):                               # the badge was out of reach: what was known then is worth nothing now
            self.t += 1
            self.send(*SPOT, at=None)
        self.assertEqual((rounds(2), rounds(1)), (None, -100))

    def test_a_message_is_judged_only_once(self):
        self.stand("Kitchen", 20)
        self.stand("Outdoor seating", 1)
        before = dict(self.e.people[1].belief)
        self.t += 1
        self.send(*SPOT, at=None)
        self.e.tick(self.t)
        self.assertEqual(self.e.people[1].belief, before)

    def test_teaching_uses_the_whole_walk(self):
        self.stand("Kitchen", 3)
        self.e.start_teach(self.z["Kitchen"], BADGE, self.t, 40)
        for i in range(40):                               # a signal every two seconds; the restrooms hear every third one
            self.t += 1
            for name in SPOT:
                heard = i % 2 == 0 and (name != "Restrooms" or i % 6 == 0)
                self.e.heard(self.gw(name), [(BADGE, -60, None)] if heard else [], self.t)
            self.e.tick(self.t)
        self.assertGreater(self.db.one("SELECT COUNT(*) AS n FROM fingerprints")["n"], 35)

    def test_teaching_waits_for_every_gateway(self):
        self.stand("Kitchen", 3)
        self.e.start_teach(self.z["Kitchen"], BADGE, self.t, 40)
        for i in range(40):
            self.t += 1
            self.send(*(n for n in SPOT if n != "Dining area" or i % 8 < 2))
            self.e.tick(self.t)
        got = [json.loads(f["vec"]) for f in self.db.all("SELECT vec FROM fingerprints")]
        self.assertGreater(len(got), 15)
        self.assertEqual({len(v) for v in got}, {len(SPOT)})


class Teaching(Base):
    def test_teach_all_areas_then_use_them(self):
        for z in self.z.values():
            self.e.start_teach(z, BADGE, self.t, 20)
            where = next((n for n in SPOT if self.z[n] == z), None)
            for _ in range(20):
                self.t += 1
                for n in SPOT:
                    self.e.heard(self.gw(n), [(BADGE, -50 if n == where else -60 - 4 * z, None)], self.t)
                self.e.tick(self.t)
        self.assertEqual(self.e.taught, {1})
        self.db.run("INSERT INTO zones(plan_id,name,points) VALUES(1,'New room','[[0.5,0.7],[0.6,0.7],[0.6,0.8]]')")
        self.e.reload()
        self.assertEqual(self.e.taught, {1})              # a new untaught area leaves the others alone
        self.db.put("gateways_changed", self.t + 1)
        self.e.reload()
        self.assertEqual(self.e.stale, set(self.z.values()))

    def test_a_gateway_that_was_off_while_one_area_was_taught(self):
        taught = {"Kitchen": (-50, -70, -85, -85), "Dining area": (-70, -50, -85, -85),
                  "Outdoor seating": (-95, -70, -50, -95), "Restrooms": (-80, -75, -95, -50)}
        for name, row in taught.items():
            for i in range(9):
                vec = dict(zip(("kitchen", "dining", "outdoor", "restrooms"), row))
                if name == "Dining area" and i < 8 or i == 0:       # hardly known there; one gap elsewhere is normal
                    del vec["kitchen"]
                self.db.run("INSERT INTO fingerprints(zone_id,ts,vec) VALUES(?,?,?)", self.z[name], self.t, json.dumps(vec))
        self.e.reload()
        self.assertEqual((self.e.taught, self.e.compare[1]), ({1}, ["dining", "outdoor", "restrooms"]))
        self.assertEqual(self.e.stale, {self.z["Dining area"]})         # shown as "Teach again"
        for where in ("Kitchen", "Dining area", "Outdoor seating", "Dining area"):
            for _ in range(15):
                self.t += 1
                for g, r in zip(("kitchen", "dining", "outdoor", "restrooms"), taught[where]):
                    self.e.heard(g, [(BADGE, r, None)], self.t)
                self.e.tick(self.t)
            self.assertEqual(self.e.snapshot(self.t)["people"][0]["zone_id"], self.z[where])
        self.db.run("DELETE FROM fingerprints WHERE zone_id=?", self.z["Dining area"])
        self.e.reload()
        self.assertEqual((self.e.compare[1], self.e.stale), (["dining", "kitchen", "outdoor", "restrooms"], set()))

    def test_all_gateways_replaced(self):
        for z in self.z.values():
            self.db.run("INSERT INTO fingerprints(zone_id,ts,vec) VALUES(?,?,?)", z, self.t, '{"gone": -50}')
        self.e.reload()
        self.assertEqual((self.e.taught, self.e.stale), (set(), set(self.z.values())))
        self.stand("Kitchen", 5)                                        # back to the loudest gateway
        self.assertEqual(self.e.snapshot(self.t)["people"][0]["zone_id"], self.z["Kitchen"])

    def test_deleting_the_area_that_is_being_taught(self):
        self.stand("Kitchen", 3)
        self.e.start_teach(self.z["Outdoor seating"], BADGE, self.t, 20)
        self.stand("Outdoor seating", 5)
        self.db.run("DELETE FROM zones WHERE id=?", self.z["Outdoor seating"])
        self.e.reload()
        self.stand("Kitchen", 20)
        self.assertEqual(self.e.snapshot(self.t)["people"][0]["zone_id"], self.z["Kitchen"])


class Parser(unittest.TestCase):
    def test_layouts(self):
        want = [("c49a01223b4f", -61.0, None)]
        for m in ([{"mac": "C4:9A:01:22:3B:4F", "rssi": -61}],
                  {"msg_id": 1, "device_info": {"mac": "112233445566"}, "data": [{"BLEMac": "C49A01223B4F", "Rssi": "-61"}]},
                  {"beacons": [{"ble_mac": "c4-9a-01-22-3b-4f", "ble_rssi": -61, "x": None}]}):
            self.assertEqual(parser.parse(m), want)

    def test_battery(self):
        raw = "0201060303AAFE1116AAFE20000B5419800000012C00000E10"
        self.assertEqual(parser.parse({"mac": "c49a01223b4f", "rssi": -60, "rawData": raw})[0][2], 0x0B54)
        self.assertEqual(parser.parse({"mac": "c49a01223b4f", "rssi": -60, "battVoltage": 2950})[0][2], 2950)

    def test_rubbish(self):
        for m in (None, 5, "x", {"mac": "zz", "rssi": -5}, {"mac": "c49a01223b4f", "rssi": 5}, {"mac": ["a"], "rssi": {}}):
            self.assertEqual(parser.parse(m), [])


if __name__ == "__main__":
    unittest.main()
