import base64
import json
import math
import re
import time
import unittest

from tracker import parser, seed
from tracker.db import DB
from tracker.engine import FORGOTTEN_S, SPOT_S, WALKING_S, Engine, on_shift
from tracker.locate import SILENT, expected, metres, zone_at

T0 = time.mktime((2026, 1, 5, 10, 0, 0, 0, 0, -1))       # a Monday, 10:00
BADGE = "c49a01223b4f"
SPOT = {"Kitchen": (760, 235), "Outdoor seating": (1560, 660), "Dining area": (980, 660), "Restrooms": (1016, 330)}


class Base(unittest.TestCase):
    def setUp(self):
        self.db, self.events = DB(":memory:"), []
        seed.seed(self.db)
        self.z = {z["name"]: z["id"] for z in self.db.all("SELECT * FROM zones")}
        for name, (x, y) in SPOT.items():
            self.db.run("INSERT INTO gateways(id,mac,name,plan_id,x,y) VALUES(?,?,?,1,?,?)", self.gw(name), self.gw(name), name, x / seed.W, y / seed.H)
        self.add("Asha", "Kitchen staff", BADGE)
        self.e = Engine(self.db, lambda k, d: self.events.append((k, d)))
        self.t = T0
        self.addCleanup(self.db.con.close)

    @staticmethod
    def gw(name):
        return name.split()[0].lower()

    @staticmethod
    def signal(where, name):
        """What the gateway `name` hears from a badge at the place `where`: the usual loss with distance, and two walls."""
        metres = math.dist(SPOT[where], SPOT[name]) * seed.M_PER_PX
        return round(expected(math.hypot(metres, 1.6), -65) - (0 if where == name else 8))

    def add(self, name, role, badge, start="09:00", end="18:00", notice="2026-01-01"):
        return self.db.run("INSERT INTO staff(name,role_id,badge,shift_start,shift_end,notice_date) VALUES(?,"
                           "(SELECT id FROM roles WHERE name=?),?,?,?,?)", name, role, badge, start, end, notice)

    def stand(self, where, seconds, badge=BADGE):
        for _ in range(seconds):
            self.t += 1
            for name in SPOT:
                self.e.heard(self.gw(name), [(badge, self.signal(where, name), None)] if where else [], self.t)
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

    def test_how_sure_to_be_is_chosen_per_area(self):
        def delay(open_, alert):
            self.db.run("UPDATE zones SET open=?,alert=? WHERE name='Outdoor seating'", open_, alert)
            self.e.reload()
            self.stand("Kitchen", 45)                     # longer than a violation is continued
            entered, before = self.t, len(self.vio())
            self.stand("Outdoor seating", 45)
            self.assertEqual(len(self.vio()), before + 1, (open_, alert))
            return self.vio()[-1]["alerted"] - entered
        quick, normal, careful = (delay(0, level) for level in ("quick", "normal", "careful"))
        self.assertLessEqual(quick, normal)
        self.assertLess(normal, careful)
        self.assertGreater(delay(1, "quick"), quick + 4)          # no wall in between: wait until it is clear
        self.assertGreater(delay(1, "normal"), normal + 4)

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
        self.allow("Outdoor seating", 6)
        over = self.t + 360
        for where in ("Outdoor seating", "Kitchen", "Outdoor seating"):
            self.stand(where, 60)
        self.assertEqual(len(self.vio()), 1)
        self.assertLess(self.vio()[0]["ended"], T0 + 13)
        self.stand("Outdoor seating", 185)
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
        self.assertEqual(self.e.vector(BADGE, self.t)[0], {"kitchen": -100, "dining": -100, "outdoor": -80, "restrooms": -100})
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
            self.e.heard(self.gw(name), [(BADGE, self.signal(at, name), None)] if at else [], self.t)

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
            self.send("Outdoor seating", "Restrooms", "Dining area")
            self.e.tick(self.t)
            self.assertEqual(self.where(), "Kitchen")
        self.assertEqual(self.vio(), [])

    def test_a_silent_gateway_is_left_out_of_the_comparison(self):
        for _ in range(20):                               # in the kitchen, whose own gateway has no power
            self.t += 1
            self.send("Dining area", "Outdoor seating", "Restrooms")
            self.e.tick(self.t)
        self.assertEqual(self.where(), "Kitchen")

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
            return self.e.vector(BADGE, self.t)[0]
        self.stand("Kitchen", 5)
        was = {self.gw(n): max(SILENT + 1, self.signal("Kitchen", n)) for n in SPOT}
        self.assertEqual(after(2, *SPOT), was | {"dining": -50})                             # still fresh
        everyone = {"dining": -50, "kitchen": SILENT, "outdoor": SILENT, "restrooms": SILENT}
        self.assertEqual(after(1, *SPOT), everyone)                                          # two whole rounds without it
        self.assertEqual(after(3, "Kitchen"), {"dining": -50, "kitchen": SILENT})
        self.assertEqual(after(20, "Kitchen"), {"dining": -50, "kitchen": SILENT})
        self.assertEqual(after(2, *SPOT), {"dining": -50, "kitchen": SILENT})                # the others have only just come back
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
            return self.e.vector(BADGE, self.t + .2)[0].get("restrooms")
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
        before = self.e.people[1].belief
        self.t += 1
        self.send(*SPOT, at=None)
        self.e.tick(self.t)
        self.assertEqual(self.e.people[1].belief, before)

    def test_the_strength_of_a_badge_is_remembered(self):
        self.stand("Kitchen", 40)
        known = self.e.strength[BADGE]
        self.stand(None, 30)                              # out of reach: where she is, is forgotten
        self.assertIsNone(self.e.people[1].belief)
        self.stand("Kitchen", 1)
        self.assertEqual(max(range(3), key=self.e.strength[BADGE].__getitem__), max(range(3), key=known.__getitem__))
        self.db.run("UPDATE staff SET badge=NULL")
        self.e.reload()
        self.assertEqual(self.e.strength, {})


class Teaching(Base):
    def record(self, at, vec, seconds=SPOT_S):
        """Stand on a spot (pixels) while the gateways hear these signals. None: that gateway is not sending."""
        self.e.record(BADGE, self.t, {"kind": "spot", "plan_id": 1, "x": at[0] / seed.W, "y": at[1] / seed.H})
        for _ in range(seconds):
            self.t += 1
            for name, r in vec.items():
                if r is not None:
                    self.e.heard(self.gw(name), [(BADGE, r, None)] if r > SILENT else [], self.t)
            self.e.tick(self.t)

    def vecs(self):
        return [json.loads(s["vec"]) for s in self.db.all("SELECT vec FROM spots ORDER BY id")]

    def test_a_spot_keeps_the_average_and_who_heard_nothing(self):
        self.stand("Kitchen", 3)
        self.e.gw_up["outdoor"] = self.t + 1              # came back while recording: we cannot say that it heard nothing
        self.e.record(BADGE, self.t, {"kind": "spot", "plan_id": 1, "x": .4, "y": .2})
        self.assertEqual(self.e.snapshot(self.t)["recording"]["left"], SPOT_S)
        for i in range(SPOT_S):
            self.t += 1
            self.e.heard("kitchen", [(BADGE, -60 - i % 2 * 10, None)], self.t)
            for g in ("dining", "outdoor"):
                self.e.heard(g, [(BADGE, -94, None)] if i == 0 else [], self.t)      # heard once: by chance
            self.e.tick(self.t)
        self.assertEqual(self.vecs(), [{"kitchen": -65, "dining": SILENT}])          # the restrooms sent nothing at all
        done = self.e.snapshot(self.t)
        self.assertIsNone(done["recording"])
        self.assertEqual((done["recorded"]["ok"], done["recorded"]["gateways"]), (True, 1))

    def test_nothing_heard_is_not_saved(self):
        self.record((760, 235), {n: SILENT for n in SPOT})
        self.assertEqual((self.vecs(), self.e.recorded["ok"]), ([], False))

    def test_taught_spots_change_what_is_expected(self):
        x = SPOT["Outdoor seating"]
        odd = {"Kitchen": -70, "Dining area": -66, "Outdoor seating": -80, "Restrooms": -88}     # nothing like the usual formula
        self.assertNotEqual(self.shown(odd), "Outdoor seating")
        for dx, dy in ((0, 0), (-150, -150), (0, 200), (-150, 200)):
            self.record((x[0] + dx, x[1] + dy), odd)
        self.assertEqual(self.shown(odd), "Outdoor seating")

    def shown(self, vec, seconds=15):
        self.stand(None, 25)
        for _ in range(seconds):
            self.t += 1
            for name, r in vec.items():
                self.e.heard(self.gw(name), [(BADGE, r, None)], self.t)
            self.e.tick(self.t)
        zone = self.e.snapshot(self.t)["people"][0]["zone_id"]
        return next((n for n, i in self.z.items() if i == zone), None)

    def test_a_moved_gateway_forgets_only_its_own_part(self):
        self.record(SPOT["Kitchen"], {n: -70 for n in SPOT})
        self.db.run("UPDATE gateways SET x=.3,moved=? WHERE id='dining'", self.t + 1)
        self.e.reload()
        self.assertEqual(set(self.e.spots[0]["vec"]), {"kitchen", "outdoor", "restrooms"})
        self.db.run("DELETE FROM gateways WHERE id='outdoor'")
        self.db.run("INSERT INTO gateways(id,mac,name,plan_id,x,y) VALUES('new','new','New',1,.5,.5)")
        self.e.reload()                                   # a new gateway knows nothing about the old spots
        self.assertEqual(set(self.e.spots[0]["vec"]), {"kitchen", "restrooms"})
        self.assertEqual(set(self.e.map(1).expect), {"kitchen", "dining", "restrooms", "new"})
        self.stand("Kitchen", 10)                         # and everything still works
        self.assertEqual(self.e.people[1].zone, self.z["Kitchen"])

    def test_replacing_the_hardware_keeps_what_was_taught(self):
        self.record(SPOT["Kitchen"], {n: -70 for n in SPOT})
        before = self.e.map(1)
        self.db.run("UPDATE gateways SET mac='aabbccddeeff' WHERE id='kitchen'")
        self.e.reload()
        self.assertIs(self.e.map(1), before)
        self.e.heard("kitchen", [(BADGE, -70, None)], self.t + 1)
        self.assertIn("kitchen", self.e.new_gateways)     # the old one is a stranger now
        self.e.heard("aabbccddeeff", [(BADGE, -70, None)], self.t + 1)
        self.assertEqual(self.e.gw_seen["kitchen"], self.t + 1)

    def test_how_many_spots(self):
        need = {n: self.e.spots_needed(i) for n, i in self.z.items()}
        self.assertEqual((need["Host desk"], need["Kitchen"], need["Dining area"]), (2, 5, 14))

    def test_a_measured_distance(self):
        self.stand("Kitchen", 3)
        self.e.record(BADGE, self.t, {"kind": "distance", "gateway_id": "kitchen", "metres": 4, "turned": 1})
        for r in (-70, -72, -71, -69, -70, -70, -71, -69, -30, -99):        # one reading far too high, one far too low
            self.t += 1
            self.e.heard("kitchen", [(BADGE, r, None)], self.t)
            self.e.tick(self.t)
        d, = self.db.all("SELECT * FROM distances")
        self.assertEqual((d["gateway_id"], d["metres"], d["turned"], d["rssi"]), ("kitchen", 4, 1, -70.25))
        self.e.record(BADGE, self.t, {"kind": "distance", "gateway_id": "dining", "metres": 4, "turned": 0})
        self.stand(None, SPOT_S)
        self.assertEqual((self.e.recorded["ok"], len(self.db.all("SELECT * FROM distances"))), (False, 1))


class Places(Base):
    def test_position_is_close_and_inside_the_area(self):
        for where in ("Kitchen", "Outdoor seating", "Dining area"):
            self.stand(where, 25)
            p = self.e.snapshot(self.t)["people"][0]
            self.assertEqual(zone_at(p["x"], p["y"], list(self.e.zones.values()))["name"], where)
            off = math.dist((p["x"] * seed.W, p["y"] * seed.H), SPOT[where]) * seed.M_PER_PX
            self.assertLess(off, 1.5)
            self.assertGreaterEqual(p["radius"], 1)
            self.assertGreater(p["sure"], .8)

    def test_no_position_and_no_signals_from_a_private_area(self):
        self.stand("Kitchen", 20)
        self.assertEqual(self.e.signals(1, self.t)[0]["id"], "kitchen")
        self.stand("Restrooms", 25)
        p = self.e.snapshot(self.t)["people"][0]
        self.assertEqual((p["status"], p["x"], p["y"], p["radius"], p["sure"]), ("private", None, None, None, None))
        self.assertEqual(self.e.signals(1, self.t), [])

    def test_signals_in_metres(self):
        self.stand("Kitchen", 20)
        self.assertEqual([r["id"] for r in self.e.signals(1, self.t)], ["kitchen", "restrooms", "dining", "outdoor"])
        nearest = self.e.signals(1, self.t)[0]
        self.assertAlmostEqual(metres(nearest["rssi"], *nearest["formula"]), 1.6, delta=.2)

    def test_two_floors(self):
        self.db.run("INSERT INTO plans(id,name,file,w,h,m_per_px) VALUES(2,'Upstairs','',1000,1000,.01)")
        up = self.db.run("INSERT INTO zones(plan_id,name,points) VALUES(2,'Rooms','[[0,0],[1,0],[1,1],[0,1]]')")
        self.db.run("INSERT INTO gateways(id,mac,name,plan_id,x,y) VALUES('up','up','Up',2,.5,.5)")
        self.e.reload()
        self.stand("Kitchen", 10)
        for i in range(12):                               # up the stairs: heard best there, and still faintly below
            self.t += 1
            self.e.heard("up", [(BADGE, -70, None)], self.t)
            self.e.heard("kitchen", [(BADGE, -88, None)], self.t)
            self.e.tick(self.t)
            if i < 2:
                self.assertEqual(self.e.people[1].plan, 1)      # one loud signal is not enough
        self.assertEqual((self.e.people[1].plan, self.e.people[1].zone), (2, up))
        self.stand("Kitchen", 10)
        self.assertEqual(self.e.people[1].zone, self.z["Kitchen"])

    def test_a_plan_without_areas_or_gateways(self):
        self.db.run("DELETE FROM zones")
        self.e.reload()
        self.stand("Kitchen", 5)
        self.assertEqual(self.e.snapshot(self.t)["people"][0]["status"], "not seen")
        self.db.run("DELETE FROM gateways")
        self.e.reload()
        self.stand("Kitchen", 5)
        self.assertEqual(self.e.map(1).forecast(), {})

    def test_items_need_neither_shift_nor_notice(self):
        self.db.run("UPDATE staff SET kind='item',notice_date=NULL,shift_start='01:00',shift_end='02:00'")
        self.e.reload()
        self.stand("Outdoor seating", 20)
        p = self.e.snapshot(self.t)["people"][0]
        self.assertEqual((p["kind"], p["status"], p["zone_id"], len(self.vio())), ("item", "here", self.z["Outdoor seating"], 1))


class WalkTest(Base):
    def test_only_what_the_tester_says_counts(self):
        self.e.start_test(BADGE, self.t)
        self.stand("Kitchen", 10)
        self.assertEqual(self.e.test_result(), {})        # nothing said yet
        self.e.test_says(self.z["Kitchen"], self.t)
        self.stand("Kitchen", WALKING_S + 9)
        self.assertEqual(self.e.test_result(), {"Kitchen": [10, 10, {}]})
        self.e.test_says(self.z["Bar"], self.t)           # she says bar, but is still in the kitchen
        self.stand("Kitchen", WALKING_S + 4)
        self.assertEqual(self.e.test_result()["Bar"], [5, 0, {"Kitchen": 5}])
        self.assertEqual(self.e.snapshot(self.t)["test"]["shown"], self.z["Kitchen"])

    def test_private_areas_are_left_out(self):
        self.e.start_test(BADGE, self.t)
        self.e.test_says(self.z["Restrooms"], self.t)
        self.stand("Restrooms", WALKING_S + 10)
        self.assertEqual((self.e.test_result(), self.e.snapshot(self.t)["test"]["shown"]), ({}, None))
        self.e.test_says(self.z["Kitchen"], self.t)       # he says kitchen, but is still in there
        self.stand("Restrooms", WALKING_S + 4)
        self.assertEqual(self.e.test_result(), {"Kitchen": [5, 0, {"Not seen": 5}]})

    def test_it_ends_by_itself(self):
        self.e.start_test(BADGE, self.t)
        self.e.test_says(self.z["Kitchen"], self.t)
        self.stand("Kitchen", 20)
        self.t += FORGOTTEN_S - 25
        self.stand("Kitchen", 3)
        self.assertIsNotNone(self.e.test)
        self.stand("Kitchen", 5)
        self.assertIsNone(self.e.test)
        self.assertEqual(self.db.one("SELECT who FROM tests")["who"], "The program")    # what was counted is not lost
        self.t = T0 + 8 * 3600 - 5                        # the shift is over in five seconds
        self.e.start_test(BADGE, self.t)
        self.stand("Kitchen", 10)
        self.assertIsNone(self.e.test)


class Switches(Base):
    def setUp(self):
        super().setUp()
        e = self.db.run("INSERT INTO equipment(plan_id,kind,name,x,y) VALUES(1,'switch','PoE switch',.3,.4)")
        for name in ("Kitchen", "Dining area", "Restrooms"):
            self.db.run("INSERT INTO cables(plan_id,kind,points,from_ref,to_ref) VALUES(1,'poe','[]',?,?)",
                        *((f"equipment:{e}", f"gateway:{self.gw(name)}")[::1 if name == "Kitchen" else -1]))
        self.e.reload()
        self.stand("Kitchen", 5)
        self.events.clear()

    def quiet(self, *names, seconds=70):
        for _ in range(seconds):
            self.t += 1
            for name in SPOT:
                if name not in names:
                    self.e.heard(self.gw(name), [], self.t)
            self.e.tick(self.t)
        return [d for k, d in self.events if k == "health"]

    def test_one_message_when_the_switch_has_no_power(self):
        told = self.quiet("Kitchen", "Dining area", "Restrooms")
        self.assertEqual(told, [{"kind": "gateways offline", "label": "All 3 on PoE switch"}])
        self.assertEqual((self.e.snapshot(self.t)["quiet_switches"], len(self.e.snapshot(self.t)["health"])), ([1], 3))
        self.stand("Kitchen", 3)
        self.assertEqual(self.e.snapshot(self.t)["quiet_switches"], [])
        self.events.clear()
        self.assertEqual(len(self.quiet("Kitchen", "Dining area", "Restrooms")), 1)      # and again the next time

    def test_a_single_gateway_is_named(self):
        self.assertEqual(self.quiet("Kitchen"), [{"kind": "gateway offline", "label": "Kitchen"}])
        self.assertEqual(self.e.snapshot(self.t)["quiet_switches"], [])


class Parser(unittest.TestCase):
    def test_layouts(self):
        want = [("c49a01223b4f", -61.0, None)]
        for m in ([{"mac": "C4:9A:01:22:3B:4F", "rssi": -61}],
                  {"msg_id": 1, "device_info": {"mac": "112233445566"}, "data": [{"BLEMac": "C49A01223B4F", "Rssi": "-61"}]},
                  {"beacons": [{"ble_mac": "c4-9a-01-22-3b-4f", "ble_rssi": -61, "x": None}]}):
            self.assertEqual(parser.parse(m), want)

    def test_what_real_moko_gateways_send(self):
        """The field names seen by two open projects that read real MOKO gateways, see parser.py. Addresses are invented."""
        raw = "020106181601EA803C0000022CFFECFFF4041800DE015B0C100000010A094D4B2053656E736F72"
        pro = [{"Format": "Gateway", "GatewayMAC": "AABBCCDDEE01"},
               {"Format": "RawData", "BLEMAC": "C49A01223B4F", "BLEName": "MK Sensor", "RSSI": -61, "RawData": raw},
               {"Format": "MK Tag-Tag info", "BLEMAC": "C49A01223B50", "RSSI": -70, "BattVoltage": 3004}]
        self.assertEqual(sorted(parser.parse(pro)), [("c49a01223b4f", -61.0, 0x0C10), ("c49a01223b50", -70.0, 3004)])
        self.assertEqual(parser.sender(pro), "aabbccddee01")
        others = {"msg_id": 3070, "device_info": {"mac": "aabbccddee01"}, "data": [{"mac": "c49a01223b4f", "timestamp": 1767585600000, "rssi": -61, "adv_data": "020106", "rsp_data": raw}]}
        older = {"msg_id": 3004, "device_info": {"mac": "aabbccddee01"}, "data": [{"type": 0, "value": {"mac": "C49A01223B4F", "timestamp": "2026-01-05T10:00:00", "rssi": -61, "raw data": raw}}]}
        for m in (others, older):
            self.assertEqual((parser.parse(m), parser.sender(m)), ([("c49a01223b4f", -61.0, 0x0C10)], "aabbccddee01"))

    def test_battery_in_other_words(self):
        read = lambda v: parser.parse({"mac": "c49a01223b4f", "rssi": -60, "battery": v})[0][2]
        self.assertEqual([read(v) for v in ("3.6", "3004 mV", "2.9V", "85%", "Low battery", "Normal", 85, "", None)], [3600, 3004, 2900, 85, 1, None, None, None, None])

    def test_battery(self):
        raw = "0201060303AAFE1116AAFE20000B5419800000012C00000E10"
        self.assertEqual(parser.parse({"mac": "c49a01223b4f", "rssi": -60, "rawData": raw})[0][2], 0x0B54)
        self.assertEqual(parser.parse({"mac": "c49a01223b4f", "rssi": -60, "battVoltage": 2950})[0][2], 2950)

    def test_battery_in_mokos_own_message(self):
        raw = "020106181601EA803C0000022CFFECFFF4041800DE015B0C100000010A094D4B2053656E736F72"        # the example in MOKO's app manual
        read = lambda v: parser.parse({"mac": "c49a01223b4f", "rssi": -60, "rawData": v})[0][2]
        self.assertEqual(read(raw), 0x0C10)
        self.assertEqual(read("0201060303AAFE1116AAFE20000C870D800000065900003F6F"), 0x0C87)          # the same manual, TLM
        self.assertEqual(read(raw.replace("0C10", "0064")), 100)                                       # set to percent
        self.assertIsNone(read(raw.replace("0C10", "0000")))
        self.assertIsNone(read(raw[:44]))                                                              # cut off before the battery

    def test_what_a_technician_may_read(self):
        ours, guest = "c4:9a:01:22:3b:4f", "aa:bb:cc:dd:ee:ff"
        show = lambda raw: parser.masked(raw.encode() if isinstance(raw, str) else raw, {parser.norm_mac(ours)})
        for text in (guest, guest.replace(":", ""), guest.replace(":", "-").upper(), "aabb.ccdd.eeff", "aa bb cc dd ee ff", "0201061aff4c000215" + "ab" * 16):
            for raw in (json.dumps({"mac": text}), f"mac {text} x", json.dumps({"mac": text}).replace("a", "\\u0061").replace("A", "\\u0041")):
                shown = show(raw)
                self.assertNotIn("ccdd", re.sub(r"[^0-9a-f]", "", shown.lower()), raw)
        self.assertIn(ours, show(json.dumps({"mac": ours, "rssi": -61, "time": "2026-01-05 10:00:00"})))
        self.assertIn("2026-01-05 10:00:00", show(json.dumps({"mac": ours, "time": "2026-01-05 10:00:00"})))
        self.assertNotIn("aa:bb:cc", show("x" * 3990 + guest))            # cut off in the middle of an address
        self.assertEqual(show(b"\xff\x00\x01"), "\ufffd\x01")
        packed = base64.b64encode(bytes.fromhex("5a00030150" + "12" + "b9aabbccddeeff0bb8" * 2)).decode()          # an undecoded badge that heard a phone
        for m in ({"fPort": 8, "data": packed}, {"uplink_message": {"frm_payload": packed}}, {"decoded_payload": {"bytes": list(base64.b64decode(packed))}}):
            self.assertIn("(24 bytes)", show(json.dumps(m)))
            self.assertNotIn(packed[8:16], show(json.dumps(m)))
        self.assertNotIn(packed[8:16], show("data=" + packed))
        self.assertIn("KitchenGateway01", show(json.dumps({"name": "KitchenGateway01", "data": [{"mac": ours, "rssi": -60}]})))
        began = time.perf_counter()
        show(json.dumps(" " * 3990 + "x" * 200))
        self.assertLess(time.perf_counter() - began, .05)

    def test_rubbish(self):
        for m in (None, 5, "x", {"mac": "zz", "rssi": -5}, {"mac": "c49a01223b4f", "rssi": 5}, {"mac": ["a"], "rssi": {}}):
            self.assertEqual(parser.parse(m), [])


if __name__ == "__main__":
    unittest.main()
