import http.server
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request
from datetime import date

from tracker import seed
from tracker.db import DB
from tracker.locate import expected
from tracker.templates import SITE_TYPES, grid
from tracker.server import App, serve

PW = "only-for-tests-123"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50
BADGE, TERRACE = "c49a01223b4f", {"plan_id": 1, "name": "Terrace", "x": .78, "y": .6, "height": 2.8, "mac": "A0:00:00:00:00:06"}


class Api(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB(":memory:")
        seed.seed(self.db)
        self.app = App(self.db, self.tmp.name)
        self.httpd = serve(self.app, "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, args=(.02,), daemon=True).start()      # quick to stop
        self.cookie = None
        self.zones = {z["name"]: z for z in self.db.all("SELECT * FROM zones")}

    def tearDown(self):
        self.app.running = False
        self.httpd.shutdown()
        self.httpd.server_close()
        self.db.con.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, head=None, raw=None):
        h = {"X-Tracker": "1", "Cookie": self.cookie or ""} if head is None else head
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, data, h, method=method), timeout=5) as r:
                self.set_cookie = r.headers.get("Set-Cookie")
                b = r.read()
                return r.status, json.loads(b) if r.headers["Content-Type"] == "application/json" else b
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def sign_in(self, name="boss", first=True):
        code, _ = self.call("POST", "/api/setup" if first else "/api/login", {"username": name, "password": PW})
        self.assertEqual(code, 200)
        self.cookie = self.set_cookie.split(";")[0]

    def staff(self, **k):
        return {"name": "Asha", "role_id": 1, "badge": "C4:9A:01:22:3B:4F", "shift_start": "00:00", "shift_end": "23:59",
                "days": "1234567", "notice_date": "2026-01-01"} | k

    def test_everything_needs_sign_in(self):
        for m, p in (("GET", "/api/config"), ("GET", "/api/live"), ("GET", "/api/report?from=2026-01-01&to=2026-01-01"),
                     ("GET", "/plans/default-plan.webp"), ("POST", "/api/staff"),
                     ("GET", "/api/history?day=2026-01-01"), ("POST", "/api/answer"), ("GET", "/api/report/time.csv?from=2026-01-01&to=2026-01-01")):
            self.assertEqual(self.call(m, p, {} if m == "POST" else None)[0], 401, p)
        self.assertEqual(self.call("GET", "/default-plan.webp")[0], 404)

    def test_setup_only_once_and_cookie_flags(self):
        self.sign_in()
        self.assertIn("HttpOnly", self.set_cookie)
        self.assertIn("SameSite=Strict", self.set_cookie)
        self.assertEqual(self.call("POST", "/api/setup", {"username": "x", "password": PW})[0], 403)

    def test_wrong_passwords_are_limited(self):
        self.sign_in()
        codes = [self.call("POST", "/api/login", {"username": "boss", "password": "no"})[0] for _ in range(9)]
        self.assertEqual(codes, [401] * 8 + [429])

    def test_other_sites_cannot_change_anything(self):
        self.sign_in()
        self.assertEqual(self.call("DELETE", "/api/zones/1", head={"Cookie": self.cookie})[0], 403)

    def test_manager_limits(self):
        self.sign_in()
        self.assertEqual(self.call("POST", "/api/users", {"username": "mia", "password": PW, "level": "manager"})[0], 200)
        self.cookie = None
        self.sign_in("mia", first=False)
        self.assertEqual(self.call("POST", "/api/staff", self.staff())[0], 200)
        self.assertEqual(self.call("PUT", "/api/settings", {})[0], 403)
        cfg = self.call("GET", "/api/config")[1]
        self.assertNotIn("intake_path", cfg)
        self.assertNotIn("users", cfg)
        self.call("POST", "/api/logout", {})
        self.assertEqual(self.call("GET", "/api/config")[0], 401)

    def test_draw_edit_and_delete_area(self):
        self.sign_in()
        z = {"plan_id": 1, "name": "Cash room", "points": [[.1, .1], [.2, .1], [.2, .2]], "private": False,
             "open": True, "alert": "quick", "rules": {"1": {"mode": "deny"}, "2": {"mode": "limit", "minutes": 2}}}
        code, r = self.call("POST", "/api/zones", z)
        self.assertEqual(code, 200)
        self.assertEqual(self.app.engine.rules[2, r["id"]]["minutes"], 2)
        self.assertEqual(self.call("PUT", f"/api/zones/{r['id']}", z | {"name": "Safe"})[0], 200)
        zone = lambda: {k: self.app.engine.zones[r["id"]][k] for k in ("name", "open", "alert")}
        self.assertEqual(zone(), {"name": "Safe", "open": 1, "alert": "quick"})
        self.assertEqual(self.call("PUT", f"/api/zones/{r['id']}/alert", {"alert": "careful"})[0], 200)
        self.assertEqual(zone(), {"name": "Safe", "open": 1, "alert": "careful"})
        self.assertEqual(self.call("DELETE", f"/api/zones/{r['id']}")[0], 200)
        for bad in ({"points": [[0, 0], [1, 1]]}, {"points": [[0, 0], [1, 1], [2, 0]]}, {"name": " "}, {"rules": {"1": {"mode": "x"}}},
                    {"alert": "never"}, {"alert": ["quick"]}, {"rules": {"1": {"mode": "limit"}}}):
            self.assertEqual(self.call("POST", "/api/zones", z | bad)[0], 400, bad)
        self.assertNotIn("Cash room", [v["name"] for v in self.app.engine.zones.values()])

    def test_staff_checks(self):
        self.sign_in()
        self.assertEqual(self.call("POST", "/api/staff", self.staff())[0], 200)
        for bad in ({"badge": "123"}, {"name": ""}, {"shift_start": "25:00"}, {"days": ""}, {"role_id": 99}, {}):
            self.assertIn(self.call("POST", "/api/staff", self.staff(**bad))[0], (400, 404), bad)
        self.assertEqual(self.call("PUT", "/api/staff/1", self.staff(name="Asha K"))[0], 200)
        self.assertEqual(self.call("DELETE", "/api/roles/1")[0], 400)

    def test_plan_image(self):
        self.sign_in()
        self.assertEqual(self.call("POST", "/api/plans?name=Block%20B&w=800&h=600", raw=b"<svg onload=x>")[0], 400)
        code, r = self.call("POST", "/api/plans?name=Block%20B&w=800&h=600", raw=PNG)
        self.assertEqual((code, r["id"]), (200, 2))
        before = self.zones["Kitchen"]["points"]
        self.assertEqual(self.call("POST", "/api/plans?name=New&w=900&h=600&id=1", raw=PNG)[0], 200)
        self.assertEqual(self.db.one("SELECT points FROM zones WHERE name='Kitchen'")["points"], before)
        p = self.db.one("SELECT * FROM plans WHERE id=1")
        self.assertAlmostEqual(p["m_per_px"] * p["w"], seed.M_PER_PX * seed.W)           # another picture, but the same building
        self.assertEqual(self.call("GET", "/plans/" + p["file"])[1], PNG)
        self.assertEqual(self.call("GET", "/plans/..%2f..%2frun.py")[0], 404)

    def test_gateway_to_alert_to_report(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff(name="=Asha"))
        self.assertEqual(self.call("POST", "/api/gateways", TERRACE)[0], 200)
        self.assertEqual(self.call("POST", "/ingest/wrong/a00000000006", [], head={})[0], 403)
        path = f"/ingest/{self.app.key}/A0:00:00:00:00:06"
        self.assertEqual(self.call("POST", f"/ingest/{self.app.key}/login", {}, head={})[0], 200)
        now, heard = time.time(), self.app.engine.heard
        self.app.engine.heard = lambda gateway, found, at: heard(gateway, found, now + i)      # twelve seconds, without waiting
        for i in range(12):
            self.assertEqual(self.call("POST", path, [{"mac": BADGE, "rssi": -70}], head={})[0], 200)
            self.app.engine.tick(now + i)
        v, = self.app.engine.snapshot(now + 12)["alerts"]
        for bad in ({"ids": v["ids"], "outcome": "maybe"}, {"ids": [], "outcome": "genuine"}, {"outcome": "genuine"},
                    {"ids": ["1"], "outcome": "genuine"}, {"ids": v["ids"], "outcome": "permitted", "allow_minutes": 0}):
            self.assertEqual(self.call("POST", "/api/answer", bad)[0], 400, bad)
        self.assertEqual(self.call("POST", "/api/answer", {"ids": v["ids"], "outcome": "false alarm", "note": "test"})[0], 200)
        today = date.today().isoformat()
        rep = self.call("GET", f"/api/report?from={today}&to={today}")[1]
        self.assertEqual((rep["summary"]["violations"], rep["summary"]["false_alarms"], rep["violations"][0]["ack_by"]), (1, 1, "boss"))
        self.assertEqual(len(rep["attendance"]), 1)
        for kind in ("violations", "time", "attendance", "movements"):
            code, csv = self.call("GET", f"/api/report/{kind}.csv?from={today}&to={today}")
            self.assertEqual(code, 200)
            self.assertIn(b"'=Asha", csv)
        self.assertEqual(self.call("GET", "/api/report?from=2026-02-01&to=2026-01-01")[0], 400)

    def violation(self, staff_id=1, zone="Outdoor seating", ago=60):
        t = time.time() - ago
        return self.db.run("INSERT INTO violations(staff_id,staff_name,role_name,zone_id,zone_name,reason,started,alerted,last_seen,ended)"
                           " VALUES(?,'Asha','Kitchen staff',?,?,'Not allowed here',?,?,?,?)",
                           staff_id, self.zones[zone]["id"], zone, t, t + 3, t + 20, t + 20)

    def answers(self):
        return [(v["outcome"], v["note"]) for v in self.db.all("SELECT * FROM violations ORDER BY id")]

    def test_answers_can_be_changed_and_taken_back(self):
        self.sign_in()
        ids = [self.violation(), self.violation()]
        self.call("POST", "/api/answer", {"ids": ids, "outcome": "genuine"})
        self.assertEqual(self.answers(), [("genuine", None)] * 2)
        self.call("POST", "/api/answer", {"ids": ids[:1], "outcome": "permitted", "note": "Carried chairs"})
        self.call("POST", "/api/answer", {"ids": ids[:1], "outcome": "permitted"})        # no note given: keep it
        self.assertEqual(self.answers(), [("permitted", "Carried chairs"), ("genuine", None)])
        self.call("POST", "/api/answer", {"ids": ids, "outcome": ""})
        self.assertEqual([len(a["ids"]) for a in self.app.engine.snapshot(time.time())["alerts"]], [2])
        log = [x["what"] for x in self.call("GET", "/api/audit")[1] if x["what"].startswith("Changed the answer for Asha")]
        self.assertEqual(len(log), 3)
        self.assertIn("Violation (by boss) to Was allowed", log[-1])
        self.assertIn("to Not checked", log[0])

    def test_many_false_alarms_offer_a_more_careful_setting(self):
        self.sign_in()
        say = lambda outcome: self.call("POST", "/api/answer", {"ids": [self.violation()], "outcome": outcome})[1]["often"]
        self.assertEqual([say("false alarm"), say("false alarm"), say("genuine")], [None] * 3)
        often = say("false alarm")
        self.assertEqual((often["name"], often["n"], often["alert"]), ("Outdoor seating", 3, "normal"))
        self.call("PUT", f"/api/zones/{often['id']}/alert", {"alert": "careful"})
        self.assertIsNone(say("false alarm"))                   # nothing more careful to offer

    def test_allow_for_30_minutes(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        first, second = self.violation(), self.violation()
        say = lambda **k: self.call("POST", "/api/answer", k)
        now = lambda: self.app.engine.snapshot(time.time())["passes"]
        code, r = say(ids=[first], outcome="permitted", allow_minutes=30)
        self.assertEqual(code, 200)
        self.assertAlmostEqual(r["until"], time.time() + 1800, delta=5)
        self.assertEqual([(p["name"], p["zone_name"]) for p in now()], [("Asha", "Outdoor seating")])
        say(ids=[second], outcome="genuine")                    # another alert's answer changes nothing
        self.assertEqual(len(now()), 1)
        say(ids=[first], outcome="")                            # taking back this answer does
        self.assertEqual(now(), [])
        say(ids=[first], outcome="permitted", allow_minutes=30)
        say(ids=[second], outcome="permitted", allow_minutes=60)
        self.assertEqual(len(now()), 1)                         # the newest one replaces the older one
        self.assertEqual(self.call("DELETE", f"/api/passes/{now()[0]['id']}")[0], 200)
        self.assertEqual(now(), [])
        self.call("DELETE", "/api/staff/1")
        self.assertEqual(say(ids=[first], outcome="permitted", allow_minutes=30)[0], 400)

    def test_movement_history(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        noon = time.mktime((2026, 1, 5, 12, 0, 0, 0, 0, -1))
        for zone, start, end in (("Kitchen", noon, noon + 600), ("Bar", noon + 600, noon + 700),
                                 ("Kitchen", noon + 11 * 3600, noon + 13 * 3600)):
            self.db.run("INSERT INTO visits(staff_id,zone_id,zone_name,workday,started,ended) VALUES(1,?,?,'2026-01-05',?,?)",
                        self.zones[zone]["id"], zone, start, end)
        day = lambda d: [v[2] for v in self.call("GET", f"/api/history?day={d}")[1]["visits"]]
        self.assertEqual(day("2026-01-05"), ["Kitchen", "Bar", "Kitchen"])
        self.assertEqual(day("2026-01-06"), ["Kitchen"])        # the stay that ran past midnight
        self.db.run("UPDATE zones SET private=1 WHERE name='Bar'")
        self.assertEqual(day("2026-01-05"), ["Kitchen", "Kitchen"])
        rep = self.call("GET", "/api/report?from=2026-01-05&to=2026-01-05")[1]
        self.assertEqual({t["zone_name"] for t in rep["time"]}, {"Kitchen"})
        self.assertEqual(self.call("GET", "/api/history?day=x")[1]["error"], "Choose a date.")
        self.assertIn("Viewed movement history of 2026-01-05", [x["what"] for x in self.call("GET", "/api/audit")[1]])

    def test_phone_alert_after_tracking_was_off(self):
        self.app.engine.conf["phone_alert_url"] = "http://127.0.0.1:9/resort"
        sent, self.app._queue = [], lambda m: sent.append(m)
        with unittest.mock.patch("threading.Timer") as timer:
            self.app.on_event("off", {"seconds": 20100, "people": 4})
        wait, send, args = timer.call_args[0]
        send(*args)
        self.assertGreaterEqual(wait, 30)                       # the network is not up right after a power cut
        self.assertEqual(sent[0]["message"], "For 5 h 35 min. Staff on duty in that time: 4. It is running again.")

    # ---------- floor plans, gateways and cables ----------
    def test_scale(self):
        self.sign_in()
        plan = lambda: self.call("GET", "/api/config")[1]["plans"][0]
        self.assertEqual(plan()["scale_checked"], 0)
        self.assertEqual(self.call("PUT", "/api/plans/1", {"m_per_px": .02})[0], 200)
        self.assertEqual((plan()["m_per_px"], plan()["scale_checked"], self.app.engine.map(1).width), (.02, 1, 40))
        code, r = self.call("PUT", "/api/plans/1", {"m_per_px": 9})
        self.assertEqual(code, 400)
        self.assertIn("1.8e+04 m wide", r["error"])
        self.db.run("UPDATE plans SET w=100,h=20000 WHERE id=1")            # what counts is the longer side
        self.assertIn("m long", self.call("PUT", "/api/plans/1", {"m_per_px": 5})[1]["error"])
        self.assertEqual(self.call("PUT", "/api/plans/1", {"name": "Block A"})[0], 200)
        self.assertEqual((plan()["name"], plan()["m_per_px"]), ("Block A", .02))

    def test_plan_without_a_picture_and_ready_made_areas(self):
        self.sign_in()
        pid = self.call("POST", "/api/plans/blank", {"name": "Store", "width": 30, "length": 12})[1]["id"]
        p = self.db.one("SELECT * FROM plans WHERE id=?", pid)
        self.assertEqual((p["file"], p["w"], p["h"], p["m_per_px"], p["scale_checked"]), ("", 2000, 800, .015, 1))
        self.assertEqual(self.call("POST", "/api/plans/blank", {"name": "Lane", "width": 300, "length": 2})[0], 400)
        kinds = self.call("GET", "/api/templates")[1]
        self.assertEqual(len(kinds), 12)
        use = lambda **k: self.call("POST", f"/api/plans/{pid}/template", k)
        self.assertEqual(use(type="castle")[0], 400)
        self.assertEqual(use(type="shop")[0], 200)
        self.assertEqual(use(type="office")[0], 400)                 # not over existing areas unless asked to
        self.assertEqual(use(type="office", replace=True)[0], 200)
        e = self.app.engine
        zones = {z["name"]: z for z in e.zones.values() if z["plan_id"] == pid}
        self.assertEqual(sorted(zones), sorted(a.strip("*") for a in SITE_TYPES["office"][1]))
        roles = {r["name"]: r["id"] for r in e.roles.values()}
        self.assertEqual((e.rules[roles["Visitor"], zones["Server room"]["id"]]["mode"], e.rules[roles["Employee"], zones["Pantry"]["id"]]["mode"],
                          zones["Server room"]["open"], zones["Pantry"]["open"]), ("deny", "allow", 0, 1))
        self.assertEqual(sum(n == "Manager" for n in (r["name"] for r in e.roles.values())), 1)      # used again, not twice
        self.assertEqual(len([z for z in e.zones.values() if z["plan_id"] == 1]), 6)                 # the other plan is untouched

    def test_ready_made_areas_make_sense(self):
        for name, areas, groups in SITE_TYPES.values():
            for numbers in groups.values():
                self.assertTrue(numbers and all(1 <= int(n) <= len(areas) for n in numbers), name)
        self.assertEqual(grid(1), [[[.03, .03], [.97, .03], [.97, .97], [.03, .97]]])
        self.assertEqual(grid(5)[4][1][0], .97)                      # two areas share the last row

    def test_gateways_can_be_planned_moved_and_replaced(self):
        self.sign_in()
        self.assertEqual(self.call("POST", "/api/gateways", TERRACE | {"height": 90})[0], 400)
        gid = self.call("POST", "/api/gateways", TERRACE | {"mac": ""})[1]["id"]
        e = self.app.engine
        e.tick(time.time())
        e.tick(time.time() + 25)
        self.assertEqual(e.snapshot(time.time())["health"], [])      # planned, so not missing
        path, moved = f"/api/gateways/{gid}", lambda: e.gateways[gid]["moved"]
        self.assertEqual(self.call("PUT", path, TERRACE)[0], 200)
        self.assertEqual(moved(), 0)                                 # new hardware in the same place
        self.call("POST", "/api/gateways", TERRACE | {"name": "Bar", "mac": "bar"})
        code, r = self.call("PUT", path, TERRACE | {"mac": "bar"})
        self.assertEqual((code, "gateway Bar" in r["error"]), (400, True))
        self.call("PUT", path, TERRACE | {"x": .7, "corrected": True})
        self.assertEqual((moved(), e.gateways[gid]["x"]), (0, .7))
        self.call("PUT", path, TERRACE | {"height": 3.5})
        self.assertAlmostEqual(moved(), time.time(), delta=5)

    def test_cables_and_what_they_are_plugged_into(self):
        self.sign_in()
        gid = self.call("POST", "/api/gateways", TERRACE)[1]["id"]
        self.assertEqual(self.call("POST", "/api/equipment", {"plan_id": 1, "kind": "lamp", "name": "x", "x": .1, "y": .1})[0], 400)
        eid = self.call("POST", "/api/equipment", {"plan_id": 1, "kind": "switch", "name": "PoE switch", "x": .1, "y": .1})[1]["id"]
        cable = {"plan_id": 1, "kind": "poe", "points": [[.1, .1], [.5, .1], [.78, .6]], "from_ref": f"equipment:{eid}", "to_ref": f"gateway:{gid}"}
        cid = self.call("POST", "/api/cables", cable)[1]["id"]
        self.call("POST", "/api/plans/blank", {"name": "Upstairs", "width": 10, "length": 10})
        for bad in ({"kind": "rope"}, {"points": [[.1, .1]]}, {"to_ref": f"equipment:{eid}"}, {"to_ref": "gateway:nobody"}, {"to_ref": "plan:1"}, {"plan_id": 2}):
            self.assertIn(self.call("POST", "/api/cables", cable | bad)[0], (400, 404), bad)
        self.assertEqual(self.call("PUT", f"/api/cables/{cid}", cable | {"kind": "power", "name": "Lane 4"})[0], 200)
        self.call("PUT", f"/api/gateways/{gid}", TERRACE | {"x": .5, "y": .9})
        self.call("DELETE", f"/api/gateways/{gid}")
        c, = self.call("GET", "/api/config")[1]["cables"]
        self.assertEqual((c["kind"], c["name"], c["from_ref"], c["to_ref"], c["points"][-1]), ("power", "Lane 4", f"equipment:{eid}", None, [.5, .9]))
        self.assertEqual(self.call("DELETE", f"/api/equipment/{eid}")[0], 200)
        self.assertEqual(self.call("DELETE", f"/api/cables/{cid}")[0], 200)
        self.assertEqual(self.call("DELETE", f"/api/cables/{cid}")[0], 404)

    def test_items(self):
        self.sign_in()
        self.call("POST", "/api/staff", {"name": "Trolley", "kind": "item", "role_id": 1, "badge": BADGE})
        self.db.run("INSERT INTO visits(staff_id,zone_id,zone_name,workday,started,ended) VALUES(1,1,'Kitchen','2026-01-05',1767589200,1767592800)")
        rep = self.call("GET", "/api/report?from=2026-01-05&to=2026-01-05")[1]
        self.assertEqual((len(rep["time"]), rep["attendance"]), (1, []))
        self.assertEqual(self.app.engine.staff[1]["kind"], "item")

    # ---------- teaching, measuring and testing ----------
    def listen(self, seconds, *found, start=None):
        """The terrace gateway hears these badges for some seconds, without waiting that long."""
        e, start = self.app.engine, start or time.time()
        for i in range(1, seconds + 1):
            e.heard("a00000000006", [(m, r, None) for m, r in found], start + i)
            e.tick(start + i)

    def test_only_badges_of_people_who_know_are_listened_to(self):
        self.sign_in()
        gid = self.call("POST", "/api/gateways", TERRACE)[1]["id"]
        self.app.engine.heard("a00000000006", [], time.time())
        jobs = (("/api/spots", {"plan_id": 1, "x": .75, "y": .7}), ("/api/distances", {"gateway_id": gid, "metres": 2, "seconds": 5}), ("/api/test", {}))
        tell = lambda: [self.call("POST", path, body | {"badge": BADGE})[1].get("error", "") for path, body in jobs]
        self.assertTrue(all("Staff page first" in e for e in tell()), tell())            # a guest's phone, for example
        self.call("POST", "/api/staff", self.staff(notice_date=None))
        self.assertTrue(all("no written notice" in e for e in tell()), tell())
        self.assertIsNone(self.app.engine.recording or self.app.engine.test)
        self.call("PUT", "/api/staff/1", self.staff(days=str(date.today().isoweekday() % 7 + 1), shift_end="00:01"))
        self.assertIn("is off duty", self.call("POST", "/api/test", {"badge": BADGE})[1]["error"])

    def test_teach_a_spot(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        self.call("POST", "/api/gateways", TERRACE)
        spot = {"plan_id": 1, "x": .75, "y": .7, "badge": BADGE}
        code, r = self.call("POST", "/api/spots", spot)              # the gateway is on the plan but sends nothing
        self.assertEqual((code, "Terrace" in r["error"]), (400, True))
        self.app.engine.heard("a00000000006", [], time.time())
        self.assertIn("outside every area", self.call("POST", "/api/spots", spot | {"y": .02})[1]["error"])
        self.assertEqual(self.call("POST", "/api/spots", spot)[0], 200)
        self.assertIn("Another recording", self.call("POST", "/api/spots", spot)[1]["error"])
        self.call("DELETE", "/api/spots")
        self.listen(12, (BADGE, -70))
        self.assertEqual(self.call("GET", "/api/config")[1]["spots"], [])        # stopped, so nothing is kept
        self.app.engine.heard("a00000000006", [], time.time())
        self.assertEqual(self.call("POST", "/api/spots", spot)[0], 200)
        self.listen(12, (BADGE, -70))
        s, = self.call("GET", "/api/config")[1]["spots"]
        self.assertEqual((s["zone_id"], s["missing"]), (self.zones["Outdoor seating"]["id"], []))
        self.assertNotIn("vec", s)
        self.assertEqual(self.call("DELETE", f"/api/zones/{s['zone_id']}/spots")[0], 200)
        self.assertEqual(self.call("DELETE", f"/api/spots/{s['id']}")[0], 404)

    def test_calibration(self):
        self.sign_in()
        gid = self.call("POST", "/api/gateways", TERRACE)[1]["id"]
        path, floor = f"/api/gateways/{gid}/calibration", lambda m: round(expected((m * m + 1.6 ** 2) ** .5, -57, 2.2), 2)
        add = lambda m, r, **k: self.call("POST", "/api/distances", {"gateway_id": gid, "metres": m, "rssi": r} | k)
        for m in (1, 4):
            self.assertEqual(add(m, floor(m))[0], 200)
        self.assertEqual(self.call("GET", path)[1]["problem"], "Measure at 1 more distance to work out the formula.")
        add(8, floor(8), turned=True)
        c = self.call("GET", path)[1]
        self.assertAlmostEqual(c["fit"]["at_1m"], -57, delta=.05)
        self.assertAlmostEqual(c["fit"]["loss"], 2.2, delta=.05)
        self.assertLess(c["fit"]["off"], .1)
        self.assertEqual((c["used"]["from"], [r["turned"] for r in c["rows"]]), ("usual", [0, 0, 1]))
        self.call("PUT", f"/api/gateways/{gid}/formula", {"at_1m": -57, "loss": 2.2, "all": True})
        self.assertEqual(self.call("GET", path)[1]["used"]["from"], "measured")
        self.assertEqual(self.app.engine.gateways[gid]["loss"], 2.2)
        self.call("PUT", f"/api/gateways/{gid}/formula", {"at_1m": None})
        self.assertIsNone(self.app.engine.gateways[gid]["at_1m"])
        for row in c["rows"]:
            self.call("DELETE", f"/api/distances/{row['id']}")
        for m, r in ((1, -80), (4, -70), (8, -60)):                  # louder when further away
            add(m, r)
        self.assertIsNone(self.call("GET", path)[1]["fit"])
        self.assertIn("weaker with distance", self.call("GET", path)[1]["problem"])

    def test_measuring_a_distance_with_a_badge(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        gid = self.call("POST", "/api/gateways", TERRACE)[1]["id"]
        self.app.engine.heard("a00000000006", [], time.time())
        self.assertEqual(self.call("POST", "/api/distances", {"gateway_id": gid, "metres": 2, "badge": BADGE, "seconds": 5})[0], 200)
        self.listen(7, (BADGE, -66))
        self.assertEqual([(r["metres"], r["rssi"]) for r in self.call("GET", f"/api/gateways/{gid}/calibration")[1]["rows"]], [(2, -66)])

    def test_forecast_and_where_a_gateway_would_be_better(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        gid = self.call("POST", "/api/gateways", TERRACE)[1]["id"]
        code, now = self.call("POST", "/api/forecast", {"plan_id": 1})
        self.assertEqual((code, len(now)), (200, 6))
        dining, desk = (str(self.zones[n]["id"]) for n in ("Dining area", "Host desk"))
        self.assertIn(now[desk]["mixed"], [z["id"] for z in self.zones.values()])
        new = [{"id": f"new{i}", "x": x, "y": y, "height": 2.8} for i, (x, y) in enumerate(((.25, .83), (.23, .55), (.5, .6)))]
        better = self.call("POST", "/api/forecast", {"plan_id": 1, "gateways": new + [{"id": gid, "x": .78, "y": .6, "height": 2.8}]})[1]
        self.assertGreater(better[desk]["right"] + better[dining]["right"], now[desk]["right"] + now[dining]["right"] + .2)
        self.assertEqual(self.call("POST", "/api/forecast", {"plan_id": 1})[1], now)                 # trying changes nothing
        many = [{"id": f"n{i}", "x": .5, "y": .5, "height": 2.8} for i in range(61)]
        self.assertEqual(self.call("POST", "/api/forecast", {"plan_id": 1, "gateways": many})[0], 400)
        self.assertFalse(self.app.trying.locked())

    def test_walk_test(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        self.call("POST", "/api/gateways", TERRACE)
        self.app.engine.heard("a00000000006", [], time.time())
        self.assertEqual(self.call("POST", "/api/test", {"badge": "x"})[0], 400)
        self.assertEqual(self.call("POST", "/api/test", {"badge": BADGE})[0], 200)
        self.assertIn("Started a walk test with the badge of Asha", [x["what"] for x in self.call("GET", "/api/audit")[1]])
        self.assertEqual(self.call("PUT", "/api/test", {"zone_id": 99})[0], 404)
        self.assertIn("Pause", self.call("PUT", "/api/test", {"zone_id": self.zones["Restrooms"]["id"]})[1]["error"])
        self.assertEqual(self.call("PUT", "/api/test", {"zone_id": None})[0], 200)
        self.assertEqual(self.call("PUT", "/api/test", {"zone_id": self.zones["Outdoor seating"]["id"]})[0], 200)
        self.listen(20, (BADGE, -70))
        self.assertEqual(self.app.engine.snapshot(time.time())["test"]["rows"]["Outdoor seating"][:2], [15, 15])
        self.assertEqual(self.call("DELETE", "/api/test?keep=1")[0], 200)
        t, = self.call("GET", "/api/config")[1]["tests"]
        self.assertEqual((t["who"], t["result"]), ("boss", {"Outdoor seating": [15, 15, {}]}))
        self.assertIsNone(self.app.engine.test)

    def test_signals_of_one_person(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        self.call("POST", "/api/gateways", TERRACE)
        self.listen(12, (BADGE, -80), start=time.time() - 12)
        code, (one,) = self.call("GET", "/api/signals/1")
        self.assertEqual((code, one["rssi"]), (200, -80))
        self.assertAlmostEqual(one["metres"], 3.6, delta=.2)
        self.assertEqual(self.call("GET", "/api/signals/99")[0], 404)

    def test_messages_are_shown_without_the_addresses_of_guests(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff())
        path, body = f"/ingest/{self.app.key}/a00000000006", [{"mac": "C4:9A:01:22:3B:4F", "rssi": -70}, {"mac": "aabbccddeeff", "rssi": -80}]
        self.call("POST", path, body, head={})
        self.call("POST", path, raw=b"\x00binary aa:bb:cc:dd:ee:ff", head={})
        first = self.call("GET", "/api/messages")[1]
        g, = first["gateways"]
        self.assertEqual((g["messages"], g["signals"], g["odd"], g["text"]), (2, 2, 1, ""))        # text only once somebody looks
        self.assertIn("binary (other device)", first["unread"][0]["text"])
        self.call("POST", path, body, head={})
        shown = self.call("GET", "/api/messages")[1]["gateways"][0]["text"]
        self.assertIn("C4:9A:01:22:3B:4F", shown)
        self.assertNotIn("aabbccddeeff", shown)

    def test_phone_alert_leaves_the_name_out(self):
        got, done = [], threading.Event()

        class Ntfy(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.end_headers()
                done.set()

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), Ntfy)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.app.engine.conf["phone_alert_url"] = f"http://127.0.0.1:{srv.server_port}/resort"
        threading.Thread(target=self.app._phone, daemon=True).start()
        self.app.on_event("violation", {"id": 1, "name": "Asha", "role": "Waiter", "zone": "Bar", "reason": "Not allowed here"})
        self.assertTrue(done.wait(5))
        srv.shutdown()
        srv.server_close()
        self.assertEqual(got[0]["topic"], "resort")
        self.assertNotIn("Asha", json.dumps(got))


class OldData(unittest.TestCase):
    def test_a_database_from_the_first_version_still_opens(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = os.path.join(tmp, "tracker.db")
            con = sqlite3.connect(file)
            con.executescript("""
                CREATE TABLE plans(id INTEGER PRIMARY KEY, name TEXT NOT NULL, file TEXT NOT NULL, w INTEGER NOT NULL, h INTEGER NOT NULL);
                CREATE TABLE gateways(id TEXT PRIMARY KEY, name TEXT NOT NULL, plan_id INTEGER NOT NULL, x REAL NOT NULL, y REAL NOT NULL);
                CREATE TABLE staff(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, role_id INTEGER, badge TEXT UNIQUE,
                  shift_start TEXT, shift_end TEXT, days TEXT, notice_date TEXT);
                INSERT INTO plans VALUES(1,'Restaurant','default-plan.webp',2000,1116),(2,'Upstairs','b.png',500,500);
                INSERT INTO gateways VALUES('a00000000006','Terrace',1,.78,.6);
                INSERT INTO staff VALUES(1,'Asha',1,'c49a01223b4f','09:00','18:00','123456','2026-01-01');""")
            con.close()
            db = DB(file)
            self.assertEqual(db.one("SELECT mac,height,moved FROM gateways"), {"mac": "a00000000006", "height": 2.8, "moved": 0})
            self.assertEqual(db.one("SELECT kind FROM staff")["kind"], "person")
            self.assertEqual([round(p["m_per_px"], 4) for p in db.all("SELECT m_per_px FROM plans")], [.0133, 0])
            db.con.close()
            DB(file).con.close()            # and once more


if __name__ == "__main__":
    unittest.main()
