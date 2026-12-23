import http.server
import json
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
from tracker.server import App, serve

PW = "only-for-tests-123"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 50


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
             "alert_after": 3, "rules": {"1": {"mode": "deny"}, "2": {"mode": "limit", "minutes": 2}}}
        code, r = self.call("POST", "/api/zones", z)
        self.assertEqual(code, 200)
        self.assertEqual(self.app.engine.rules[2, r["id"]]["minutes"], 2)
        self.assertEqual(self.call("PUT", f"/api/zones/{r['id']}", z | {"name": "Safe"})[0], 200)
        self.assertEqual(self.app.engine.zones[r["id"]]["name"], "Safe")
        self.assertEqual(self.call("DELETE", f"/api/zones/{r['id']}")[0], 200)
        for bad in ({"points": [[0, 0], [1, 1]]}, {"points": [[0, 0], [1, 1], [2, 0]]}, {"name": " "}, {"rules": {"1": {"mode": "x"}}},
                    {"alert_after": "3"}, {"rules": {"1": {"mode": "limit"}}}):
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
        self.assertEqual(self.call("GET", "/plans/" + self.db.one("SELECT file FROM plans WHERE id=1")["file"])[1], PNG)
        self.assertEqual(self.call("GET", "/plans/..%2f..%2frun.py")[0], 404)

    def test_gateway_to_alert_to_report(self):
        self.sign_in()
        self.call("POST", "/api/staff", self.staff(name="=Asha"))
        self.assertEqual(self.call("PUT", "/api/gateways/a00000000006", {"plan_id": 1, "name": "Terrace", "x": .78, "y": .6})[0], 200)
        self.assertEqual(self.call("POST", "/ingest/wrong/a00000000006", [], head={})[0], 403)
        path = f"/ingest/{self.app.key}/A0:00:00:00:00:06"
        self.assertEqual(self.call("POST", f"/ingest/{self.app.key}/login", {}, head={})[0], 200)
        now, heard = time.time(), self.app.engine.heard
        self.app.engine.heard = lambda gateway, found, at: heard(gateway, found, now + i)      # twelve seconds, without waiting
        for i in range(12):
            self.assertEqual(self.call("POST", path, [{"mac": "c49a01223b4f", "rssi": -50}], head={})[0], 200)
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
        for kind in ("violations", "time", "attendance"):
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

    def test_stopped_teaching_is_discarded(self):
        self.sign_in()
        self.call("PUT", "/api/gateways/a00000000006", {"plan_id": 1, "name": "Terrace", "x": .78, "y": .6})
        now, start = time.time(), {"zone_id": 6, "badge": "c49a01223b4f"}
        code, answer = self.call("POST", "/api/teach", start)           # the gateway is on the plan but sends nothing
        self.assertEqual(code, 400)
        self.assertIn("Terrace", answer["error"])
        self.app.engine.heard("a00000000006", [], now)
        self.assertEqual(self.call("POST", "/api/teach", start)[0], 200)
        for i in range(8):
            self.app.engine.heard("a00000000006", [("c49a01223b4f", -50, None)], now + i)
            self.app.engine.tick(now + i)
        self.assertGreater(self.app.engine.teach["count"], 3)
        self.assertEqual(self.call("DELETE", "/api/teach")[0], 200)
        self.assertEqual(self.call("GET", "/api/config")[1]["samples"], {})

    def test_unreadable_message_is_shown(self):
        self.sign_in()
        self.call("POST", f"/ingest/{self.app.key}/a00000000006", raw=b"\x00binary", head={})
        self.assertEqual(self.call("GET", "/api/unread")[1][0]["gateway"], "a00000000006")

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


if __name__ == "__main__":
    unittest.main()
