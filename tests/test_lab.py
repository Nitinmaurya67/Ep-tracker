"""The lab: badges that listen to anchors, and that it is really separate from the resort."""
import base64
import json
import math
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from tracker import lab, parser, seed
from tracker.anchors import SILENT_REPORTS, AnchorEngine, on_walls
from tracker.db import DB
from tracker.locate import AT_1M, BODY_DB, LOSS, SILENT, below, expected
from tracker.server import App, serve

PW, NOON = "only-for-tests-123", time.mktime((2026, 1, 5, 12, 0, 0, 0, 0, -1))
HARI, VERA = "70b3d57ed0001234", "70b3d57ed0005678"


class Messages(unittest.TestCase):
    def test_from_a_network_server(self):
        up = {"deviceInfo": {"deviceName": "Badge 7", "devEui": "70B3D57ED0001234"}, "fPort": 2, "object": {"beacons": [
            {"major": 1, "minor": 5, "rssi": -70}, {"uuid": "e2c5", "major": "1", "minor": "2", "rssi": "-81 dBm"}, {"mac": "C4:9A:01:22:3B:4F", "rssi": -90}]},
            "rxInfo": [{"gatewayId": "a84041ffff1ea1b2", "rssi": -50}]}
        [r] = parser.reports(up)
        self.assertEqual((r.badge, dict(r.heard)), (HARI, {("1-5",): -70, ("1-2",): -81, ("c49a01223b4f",): -90}))
        [r] = parser.reports({"end_device_ids": {"device_id": "badge-7", "dev_eui": "70B3D57ED0001234"}, "uplink_message": {
            "decoded_payload": {"list": [{"major": 1, "minor": 3, "rssi": -66}]}, "rx_metadata": [{"rssi": -40, "gateway_ids": {"eui": "A84041FFFF1EA1B2"}}]}})
        self.assertEqual((r.badge, r.heard), (HARI, [(("1-3",), -66)]))

    def test_sign_of_life_names_no_anchor(self):
        [r] = parser.reports({"deviceInfo": {"devEui": HARI}, "object": {"battery": 3600}, "rxInfo": [{"gatewayId": "00800000a0001234", "rssi": -50}]})
        self.assertEqual((r.badge, r.heard, r.battery), (HARI, [], 3600))

    def test_plain_json_from_a_phone(self):
        [r] = parser.reports({"anchors": [{"major": 1, "minor": 1, "rssi": -60}]}, "phone-1")
        self.assertEqual((r.badge, r.heard), ("phone-1", [(("1-1",), -60)]))
        self.assertEqual(parser.reports({"anchors": [{"major": 1, "minor": 1, "rssi": -60}]}), [])      # nobody knows whose it is

    def test_undecoded_tracker_message(self):
        beacons = bytes.fromhex("c49a01223b4f") + bytes([256 - 71]) + bytes.fromhex("c49a01223b50") + bytes([256 - 83])
        send = lambda age, body, n=None: parser.reports({"deviceInfo": {"devEui": HARI}, "data": base64.b64encode(bytes([0, 0, 0]) + age.to_bytes(2, "big") + bytes([2, len(body) if n is None else n]) + body).decode()})[0].heard
        heard = send(3, beacons)
        self.assertEqual([r for _, r in heard], [-71, -83])
        self.assertIn("c49a01223b4f", heard[0][0])
        self.assertIn("4f3b22019ac4", heard[0][0])      # some write the address the other way round
        self.assertEqual(send(600, beacons), [])        # from ten minutes ago: says nothing about now
        self.assertEqual(send(3, beacons, 99), [])
        self.assertEqual(send(3, beacons[:-1]), [])

    def test_what_the_decoders_of_moko_give(self):
        """The field names of MOKO's own decoders for its badges. None of them names the major and minor number of an anchor."""
        read = lambda **data: parser.reports({"deviceInfo": {"devEui": HARI, "deviceName": "Badge 7"}, "object": data, "rxInfo": [{"gatewayId": "00800000a0001234", "rssi": -50}]})[0]
        two = [(("c49a01223b4f",), -71), (("c49a01223b50",), -83)]
        lw008 = read(port=2, operation_mode="Motion mode", battery_level="Normal", battery_value="3.6", age="3s", position_type_code=2,
                     mac_data=[{"mac": "c49a01223b4f", "rssi": "-71dBm"}, {"mac": "c49a01223b50", "rssi": "-83dBm"}])
        self.assertEqual((lw008.badge, lw008.heard, lw008.battery), (HARI, two, 3600))
        lw006 = read(port=8, batt_level="85%", charging_status="no charging", age="4s", device_mode="Motion Mode In Trip",
                     mac_data=[{"rssi": "-71dBm", "mac": "c49a01223b4f", "voltage": "3012mV"}, {"rssi": "-83dBm", "mac": "c49a01223b50", "voltage": "0mV"}])
        self.assertEqual((lw006.heard, lw006.battery), (two, 85))               # not the voltage of the anchor
        too_few = read(battery_level="Low battery", battery_value="3.1", obj={"reasons_for_positioning_failure_code": 4, "location_failure_data": [{"mac_address": "c49a01223b4f", "rssi": "-71dBm"}]})
        self.assertEqual((too_few.heard, too_few.battery), (two[:1], 1))        # fewer than it should wait for, but still worth something
        self.assertEqual(read(age="600s", mac_data=[{"mac": "c49a01223b4f", "rssi": "-71dBm"}]).heard, [])
        self.assertEqual(len(read(age="9" * 5000, mac_data=[{"mac": "c49a01223b4f", "rssi": "-71dBm"}]).heard), 1)      # nonsense, but no reason to stop

    def test_undecoded_messages_of_other_badges(self):
        a, b = "c49a01223b4f", "c49a01223b50"
        for port, message, battery in ((8, f"5a00030150 12 b9{a}0bb8 ad{b}0bb8", 90), (9, f"5a00500004 12 b9{a}0bb8 ad{b}0bb8", 90), (8, f"5a00030150 0e b9{a} ad{b}", 90),   # LW006
                                       (8, f"da600003 {a}b9 {b}ad", 90), (13, f"5a6005 {a}b9 {b}ad", 90),                                                                      # LW004-PB
                                       (2, f"0319e0 0003 02 0e {a}b9 {b}ad", 3600), (4, f"0719e0 04 0e {a}b9 {b}ad", 1)):                                                       # LW008-MT
            raw = base64.b64encode(bytes.fromhex(message)).decode()
            for m in ({"deviceInfo": {"devEui": HARI}, "fPort": port, "data": raw}, {"end_device_ids": {"dev_eui": HARI}, "uplink_message": {"f_port": port, "frm_payload": raw}}):
                [r] = parser.reports(m)
                self.assertEqual(([(names[0], rssi) for names, rssi in r.heard], r.battery), ([(a, -71), (b, -83)], battery), (port, message))
        for port, message in ((8, "5c000943240912278934443a9fcb0f"), (2, "0122000031030912278808443a9d6228"), (3, f"5a00500004{a}{b}"), (8, "0319e001"), (9, "")):     # by satellite, a sign of life, an event
            self.assertEqual(parser.reports({"deviceInfo": {"devEui": HARI}, "fPort": port, "data": base64.b64encode(bytes.fromhex(message)).decode()})[0].heard, [], message)

    def test_nonsense(self):
        for m in (None, 5, "x", [], [None], {}, {"object": 7}, {"devEui": HARI, "data": 5}, {"devEui": HARI, "data": "%%%"}, {"devEui": HARI, "object": {"major": 1, "minor": 2, "rssi": 40}}):
            self.assertEqual([r.heard for r in parser.reports(m)], [[]] if isinstance(m, dict) and "devEui" in m else [], m)

    def test_names_of_badges_and_anchors(self):
        self.assertEqual([parser.device_id(v) for v in ("70-B3-D5-7E-D0-00-12-34", "C4:9A:01:22:3B:4F", "Phone-1", "", "a b", "x" * 41)], [HARI, "c49a01223b4f", "phone-1", None, None, None])
        self.assertEqual([parser.anchor_id(v) for v in ("1-5", " 1 / 05 ", "C4:9A:01:22:3B:4F", "5", "1-5-7", "")], ["1-5", "1-5", "c49a01223b4f", None, None, None])


class Walls(unittest.TestCase):
    def test_equal_steps(self):
        turn, pairs = on_walls(8, False, 22, 7), on_walls(8, True, 22, 7)
        self.assertEqual([round(x, 3) for x, _ in turn], [1.375, 4.125, 6.875, 9.625, 12.375, 15.125, 17.875, 20.625])
        self.assertEqual([y < 1 for _, y in turn], [True, False] * 4)
        self.assertEqual([round(x, 2) for x, _ in pairs], [2.75, 2.75, 8.25, 8.25, 13.75, 13.75, 19.25, 19.25])
        self.assertEqual(on_walls(3, False, 7, 22), [(y, x) for x, y in on_walls(3, False, 22, 7)])     # the long walls are left and right


class Finding(unittest.TestCase):
    """Two people in the seeded lab. What their badges hear follows the formula exactly, so the outcome is certain.
    They face another way at every report, and their body takes away up to 12 dB from behind."""
    def setUp(self):
        self.db = DB(":memory:")
        self.addCleanup(self.db.con.close)
        lab.seed(self.db)
        self.db.run("UPDATE gateways SET mac='1-'||substr(id,7)")
        for name, role, badge in (("Hari", "Engineer", HARI), ("Vera", "Visitor", VERA)):
            self.db.run("INSERT INTO staff(name,role_id,badge,notice_date,shift_start,shift_end) VALUES(?,(SELECT id FROM roles WHERE name=?),?,'2026-01-01','00:00','23:59')", name, role, badge)
        self.told, self.t, self.facing = [], NOON, 0
        self.eng = AnchorEngine(self.db, lambda kind, v: self.told.append((kind, v)))
        self.zone = {z["name"]: z["id"] for z in self.eng.zones.values()}

    def hears(self, x, y, without=(), most=99):
        out = []
        for i, (ax, ay) in enumerate(lab.places(), 1):
            d = ((ax - x) ** 2 + (ay - y) ** 2 + 1.8 ** 2) ** .5
            if i not in without:
                behind = (1 - math.cos(math.atan2(ay - y, ax - x) - self.facing)) / 2
                out.append(((f"1-{i}",), round(expected(d, AT_1M, LOSS) - BODY_DB * behind)))
        return sorted(out, key=lambda a: -a[1])[:most]

    def stand(self, badge, x, y, reports=1, **k):
        for _ in range(reports):
            self.facing += 2
            self.eng.report(badge, self.hears(x, y, **k), None, self.t)
            self.pass_by(10)

    def pass_by(self, seconds):
        for _ in range(seconds):
            self.t += 1
            self.eng.tick(self.t)

    def person(self, i=1):
        return next(p for p in self.eng.snapshot(self.t)["people"] if p["id"] == i)

    def problems(self):
        return {(r["kind"], r["ref"]) for r in self.db.all("SELECT kind,ref FROM health WHERE ended IS NULL")}

    def test_every_area_is_found(self):
        for name, a, b in lab.AREAS:
            self.stand(HARI, (a + b) / 2, 3.5, 4)
            p = self.person()
            self.assertEqual(p["zone_id"], self.zone[name])
            self.assertLess(abs(p["x"] * lab.WIDTH - (a + b) / 2), 1.5, name)
        self.assertEqual((p["gap"], len(p["heard"]), p["heard"][0][0]), (10, 8, "anchor8"))

    def test_alert_needs_several_reports(self):
        self.stand(VERA, 8, 3.5, 4)
        self.stand(VERA, 15, 3.5, 2)
        self.assertEqual(self.told, [])
        self.stand(VERA, 15, 3.5, 3)
        [v] = self.db.all("SELECT * FROM violations")
        self.assertEqual((v["zone_name"], v["staff_name"]), ("Test area", "Vera"))

    def test_quick_normal_careful(self):
        def reports(alert):
            self.setUp()
            self.db.run("UPDATE zones SET alert=? WHERE name='Test area'", alert)
            self.eng.reload()
            self.stand(VERA, 8, 3.5, 6)
            for n in range(1, 12):
                self.stand(VERA, 15, 3.5)
                if self.told:
                    return n
        quick, normal, careful = map(reports, ("quick", "normal", "careful"))
        self.assertLess(quick, normal)
        self.assertLess(normal, careful)

    def test_silence(self):
        self.stand(HARI, 8, 3.5, 3)
        self.pass_by(20)
        self.assertEqual(self.person()["status"], "here")       # one missing report means nothing
        self.pass_by(100)
        self.assertEqual(self.person()["status"], "here")       # a badge that lies still reports only once a minute
        self.pass_by(40)
        p = self.person()
        self.assertEqual((p["status"], "heard" in p), ("not seen", False))
        self.assertTrue(self.eng.snapshot(self.t)["hub"]["online"])
        self.pass_by(600)
        self.assertEqual(self.problems(), {("gateway offline", "hub")})     # one message, not one for each badge
        self.stand(HARI, 8, 3.5, 3)
        self.assertNotIn(("gateway offline", "hub"), self.problems())

    def test_anchor_that_nobody_hears_any_more(self):
        self.db.put("gateway_offline_s", 60)            # only badges within about 3.5 m of an anchor say something about it
        self.eng.reload()
        self.stand(HARI, 7, 2, 5)
        self.stand(HARI, 7, 2, SILENT_REPORTS - 2, without={3})
        self.assertEqual(self.problems(), set())
        self.stand(HARI, 7, 2, 5, without={3})
        self.assertEqual(self.problems(), {("anchor not heard", "anchor3")})
        self.assertEqual(self.person()["zone_id"], self.zone["Workbenches"])        # still found without it
        self.assertEqual([g["id"] for g in self.eng.snapshot(self.t)["gateways"] if not g["online"]], ["anchor3"])
        self.stand(HARI, 7, 2, 2)
        self.assertEqual(self.problems(), set())

    def test_badge_that_names_only_the_loudest(self):
        self.stand(HARI, 8, 3.5, SILENT_REPORTS + 10, most=4)
        self.assertEqual(self.problems(), set())                # the others were cut off, not silent
        self.assertEqual(self.person()["zone_id"], self.zone["Workbenches"])

    def test_left_out_means_weaker_than_the_ones_named(self):
        self.stand(VERA, 8, 3.5)                                # hears them all, so they work
        self.stand(HARI, 8, 3.5, 3, most=4)
        vec, _ = self.eng.vector(HARI, self.t)
        named = {g: v for g, v in vec.items() if v > SILENT}
        self.assertEqual((len(named), len(vec)), (4, 8))
        self.assertEqual({v for g, v in vec.items() if g not in named}, {below(min(named.values()))})

    def test_anchor_that_fails_beside_a_badge_that_names_five(self):
        self.db.put("gateway_offline_s", 60)
        self.eng.reload()
        self.stand(VERA, 6.9, .8)
        self.stand(HARI, 6.9, .8, 5, most=5)
        self.stand(HARI, 6.9, .8, 2 * SILENT_REPORTS, without={3}, most=5)
        self.assertEqual({p for p in self.problems() if p[0] == "anchor not heard"}, {("anchor not heard", "anchor3")})

    def test_teaching_with_a_badge_that_names_five(self):
        self.stand(VERA, 2, 3.5)
        self.stand(HARI, 2, 3.5, 3, most=5)
        self.eng.record(HARI, self.t, {"kind": "spot", "plan_id": 1, "x": 2 / 22, "y": .5}, 60)
        self.stand(HARI, 2, 3.5, 6, most=5)
        [spot] = self.eng.spots
        self.assertEqual(len(spot["vec"]), 8)
        self.assertLess(spot["vec"]["anchor8"], SILENT)         # at the other end of the room, never named
        self.assertGreater(spot["vec"]["anchor1"], SILENT)

    def test_nothing_is_shown_from_a_private_area(self):
        self.db.run("UPDATE zones SET private=1 WHERE name='Store'")
        self.eng.reload()
        self.stand(HARI, 20, 3.5, 4)
        p = self.person()
        self.assertEqual((p["status"], p.get("x"), "heard" in p), ("private", None, False))

    def test_unknown_badges_and_anchors(self):
        self.eng.report("a84041000000abcd", [(("7-7",), -60)], None, self.t)
        self.pass_by(1)
        s = self.eng.snapshot(self.t)
        self.assertEqual((s["new_gateways"], {p["status"] for p in s["people"]}), ([], {"not seen"}))       # every anchor has its number already
        self.assertEqual(self.eng.nearby(self.t)[0]["badge"], "a84041000000abcd")
        self.db.run("UPDATE gateways SET mac=NULL WHERE id='anchor8'")
        self.eng.reload()
        self.eng.report(HARI, [(("1-8",), -60), (("1-7",), -70)], None, self.t)
        self.pass_by(1)
        self.assertEqual(self.eng.snapshot(self.t)["new_gateways"], ["1-8"])

    def test_teaching_takes_more_than_one_report(self):
        self.stand(HARI, 8, 3.5, 3)
        self.assertIsNone(self.eng.not_ready(self.eng.gateways.values(), HARI, self.t))
        self.assertIn("Nothing has come from this badge", self.eng.not_ready(self.eng.gateways.values(), VERA, self.t))
        self.eng.record(HARI, self.t, {"kind": "spot", "plan_id": 1, "x": 8 / 22, "y": .5})
        self.assertGreaterEqual(self.eng.spot_s, 20)
        self.stand(HARI, 8, 3.5, 3)
        self.assertTrue(self.eng.recorded["ok"])
        [spot] = self.eng.spots
        self.assertEqual(len(spot["vec"]), 8)


class TwoEnvironments(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dbs = DB(":memory:"), DB(":memory:")
        seed.seed(self.dbs[0])
        lab.seed(self.dbs[1])
        self.resort, self.lab = App(self.dbs[0], self.tmp.name), App(self.dbs[1], self.tmp.name, at="/lab", title="Lab", anchors=True)
        self.httpd = serve([self.resort, self.lab], "127.0.0.1", 0)
        self.base = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, args=(.02,), daemon=True).start()
        self.cookie = ""

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        for db in self.dbs:
            db.con.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None):
        try:
            with urllib.request.urlopen(urllib.request.Request(self.base + path, None if body is None else json.dumps(body).encode(), {"X-Tracker": "1", "Cookie": self.cookie}, method=method), timeout=5) as r:
                self.head, raw = r.headers, r.read()
                return r.status, json.loads(raw) if r.headers["Content-Type"] == "application/json" else raw.decode(errors="replace")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.loads(e.read())

    def sign_in(self, at="/lab"):
        self.assertEqual(self.call("POST", f"{at}/api/setup", {"username": "boss", "password": PW})[0], 200)
        self.cookie = self.head["Set-Cookie"].split(";")[0]

    def ok(self, method, path, body=None):
        code, out = self.call(method, "/lab" + path, body)
        self.assertEqual(code, 200, out)
        return out

    def no(self, method, path, body, why):
        code, out = self.call(method, "/lab" + path, body)
        self.assertEqual(code, 400, out)
        self.assertIn(why, out["error"])

    def test_nothing_is_shared(self):
        self.sign_in()
        self.assertIn("Path=/lab/", self.head["Set-Cookie"])
        self.assertTrue(self.call("GET", "/api/me")[1]["setup"])                # the resort has no account yet
        self.assertEqual(self.call("GET", "/api/config")[0], 401)               # and this one does not open it
        me, plan = self.ok("GET", "/api/me"), self.ok("GET", "/api/config")["plans"][0]
        self.assertEqual((me["title"], me["anchors"], me["places"]), ("Lab", True, [{"at": "", "title": "Resort"}, {"at": "/lab", "title": "Lab"}]))
        self.assertEqual((plan["name"], round(plan["w"] * plan["m_per_px"], 1), round(plan["h"] * plan["m_per_px"], 1)), ("Lab", 22, 7))
        self.assertNotEqual(self.resort.key, self.lab.key)
        before = self.dbs[0].all("SELECT * FROM zones"), self.dbs[0].all("SELECT * FROM gateways")
        self.ok("DELETE", "/api/zones/1")
        self.ok("DELETE", "/api/gateways/anchor1")
        self.assertEqual((self.dbs[0].all("SELECT * FROM zones"), self.dbs[0].all("SELECT * FROM gateways")), before)

    def test_pages(self):
        self.assertIn("app.js", self.call("GET", "/lab")[1])                    # sent on to /lab/
        for page in ("", "guide.js", "stage.js", "style.css"):
            self.assertEqual(self.call("GET", "/lab/" + page)[0], 200, page)
        self.assertEqual(self.call("GET", "/laboratory")[0], 404)

    def test_each_has_its_own_address_for_messages(self):
        up = {"deviceInfo": {"devEui": HARI}, "object": {"beacons": [{"major": 1, "minor": 5, "rssi": -70}]}}
        self.assertEqual(self.call("POST", f"/lab/ingest/{self.resort.key}?event=up", up)[0], 403)
        self.assertEqual(self.call("POST", f"/lab/ingest/{self.lab.key}?event=join", up)[0], 200)
        self.assertIsNone(self.lab.engine.hub_seen)                             # only a badge that joins: no report
        self.assertEqual(self.call("POST", f"/lab/ingest/{self.lab.key}?event=up", up)[0], 200)
        self.assertIsNotNone(self.lab.engine.hub_seen)
        self.sign_in()
        self.assertEqual([b["badge"] for b in self.ok("GET", "/api/pair")["found"]], [HARI])
        self.assertEqual(self.ok("GET", "/api/config")["intake_path"], f"/lab/ingest/{self.lab.key}")
        self.assertEqual(self.resort.arrived, {})

    def test_one_gateway_and_no_cables_to_anchors(self):
        self.sign_in()
        more = {"plan_id": 1, "kind": "gateway", "name": "Second", "x": .5, "y": .5}
        self.no("POST", "/api/equipment", more, "One gateway is enough")
        mine = self.ok("GET", "/api/config")["equipment"][0]
        self.ok("PUT", f"/api/equipment/{mine['id']}", mine | {"x": .3})
        self.no("POST", "/api/cables", {"plan_id": 1, "kind": "poe", "points": [[0, 0], [1, 1]], "from_ref": f"equipment:{mine['id']}", "to_ref": "gateway:anchor1"}, "own battery")

    def test_numbers_of_anchors_and_badges(self):
        self.sign_in()
        a = next(g for g in self.ok("GET", "/api/config")["gateways"] if g["id"] == "anchor1")
        self.ok("PUT", "/api/gateways/anchor1", a | {"mac": "1 / 1"})
        self.assertEqual(self.lab.engine.gateways["anchor1"]["mac"], "1-1")
        self.no("PUT", "/api/gateways/anchor2", a | {"name": "Anchor 2", "mac": "1-1"}, "already belongs to Anchor 1")
        self.no("PUT", "/api/gateways/anchor2", a | {"mac": "five"}, "major and minor")
        p = {"name": "Hari", "role_id": 1, "badge": "70:B3:D5:7E:D0:00:12:34", "shift_start": "00:00", "shift_end": "23:59", "days": "1234567", "notice_date": "2026-01-01"}
        self.ok("POST", "/api/staff", p)
        self.assertIn(HARI, self.lab.engine.badges)
        self.no("POST", "/api/staff", p | {"badge": "no badge"}, "DevEUI")

    def test_settings(self):
        self.sign_in()
        s = self.ok("GET", "/api/config")["settings"]
        self.assertEqual((s["report_every_s"], s["report_still_s"], s["anchor_power"]), (10, 60, 0))
        self.ok("PUT", "/api/settings", s | {"report_every_s": 30, "anchor_power": -8})
        self.assertEqual((self.lab.engine.every, self.lab.engine.radio()["at_1m"]), (30, AT_1M - 8))
        self.no("PUT", "/api/settings", s | {"report_every_s": 0}, "report every")

    def test_spread_the_anchors(self):
        self.sign_in()
        rows = lambda: sorted(self.lab.engine.gateways.values(), key=lambda g: int(g["name"].split()[1]))
        self.ok("PUT", "/api/plans/1/anchors", {"number_of_anchors": 8, "pairs": False, "height": 3})
        self.assertEqual([g["moved"] for g in rows()], [0] * 8)                 # they hang there already
        self.ok("PUT", "/api/plans/1/anchors", {"number_of_anchors": 10, "pairs": True, "height": 3})
        self.assertEqual([round(g["x"] * 22, 1) for g in rows()], [2.2, 2.2, 6.6, 6.6, 11, 11, 15.4, 15.4, 19.8, 19.8])
        self.assertEqual([g["name"] for g in rows()], [f"Anchor {i}" for i in range(1, 11)])
        self.dbs[1].run("UPDATE gateways SET mac='1-10' WHERE name='Anchor 10'")
        self.lab.engine.reload()
        self.no("PUT", "/api/plans/1/anchors", {"number_of_anchors": 6, "pairs": False, "height": 3}, "no place for Anchor 10")
        self.assertEqual(len(rows()), 10)
        self.dbs[1].run("UPDATE gateways SET mac=NULL")
        self.lab.engine.reload()
        self.ok("PUT", "/api/plans/1/anchors", {"number_of_anchors": 6, "pairs": False, "height": 2.8})
        self.assertEqual([(g["name"], g["height"]) for g in rows()], [(f"Anchor {i}", 2.8) for i in range(1, 7)])
        self.no("PUT", "/api/plans/1/anchors", {"number_of_anchors": 500, "pairs": False, "height": 3}, "number of anchors")

    def test_the_resort_stays_as_it_was(self):
        self.sign_in("")
        self.assertEqual(self.call("PUT", "/api/plans/1/anchors", {"number_of_anchors": 8, "height": 3})[0], 404)
        self.assertEqual(self.call("POST", "/api/equipment", {"plan_id": 1, "kind": "gateway", "name": "X", "x": .5, "y": .5})[0], 400)
        self.assertEqual(self.call("GET", "/api/config")[1]["intake_path"], f"/ingest/{self.resort.key}/")


if __name__ == "__main__":
    unittest.main()
