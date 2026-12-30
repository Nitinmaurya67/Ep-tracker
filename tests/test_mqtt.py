"""MQTT: gateways that connect to this program, and reading from a broker, both over real sockets."""
import json
import socket
import tempfile
import threading
import time
import unittest

from tracker import lab, mqtt, parser, seed
from tracker.api import Problem, ROUTES
from tracker.db import DB
from tracker.server import App

BADGE, KITCHEN = "c49a01223b4f", "a0b1c2d3e4f5"
ADMIN = {"username": "boss", "level": "admin"}
MESSAGE = {"device_info": {"mac": "A0:B1:C2:D3:E4:F5"}, "data": [{"mac": "C4:9A:01:22:3B:4F", "rssi": -61}]}


def wait_for(what, seconds=5):
    until = time.time() + seconds
    while time.time() < until:
        if out := what():
            return out
        time.sleep(.02)
    raise AssertionError("did not happen in time")


class Client:
    """A gateway, as far as MQTT goes."""
    all = []

    def __init__(self, port, name="gw", user=None, password=None, level=4, will=False):
        self.wire = mqtt.Wire(socket.create_connection(("127.0.0.1", port), timeout=5))
        self.all.append(self.wire)
        flags = 2 | 4 * will | 128 * bool(user) | 64 * bool(password)
        self.wire.send(mqtt.pack(0x10, mqtt.string("MQTT") + bytes([level, flags]) + b"\0\x3c" + mqtt.string(name) + (mqtt.string("gone") + mqtt.string("bye")) * will +
                                 mqtt.string(user or "") * bool(user) + mqtt.string(password or "") * bool(password)))
        self.answer = self.wire.read(5)

    def send(self, message, topic=mqtt.TOPIC, quality=0):
        body = message if isinstance(message, bytes) else json.dumps(message).encode()
        self.wire.send(mqtt.pack(0x30 | quality << 1, mqtt.string(topic) + b"\0\7" * bool(quality) + body))
        if quality:
            return self.wire.read(5)

    def ping(self):         # answered only after everything sent before was dealt with
        self.wire.send(mqtt.pack(0xC0))
        assert self.wire.read(5) == (0xD0, b"")


class Base(unittest.TestCase):
    def tearDown(self):
        while Client.all:
            Client.all.pop().close()

    def app(self, setup=seed, **k):
        db, tmp = DB(":memory:"), tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(db.con.close)
        setup.seed(db)
        app = App(db, tmp.name, **k)
        self.addCleanup(app.mqtt_off)
        return app

    def ask(self, app, method, path, d=None):
        m, f = next((m, f) for how, p, _, f in ROUTES if how == method and (m := p.match(path)))
        return f(app, ADMIN, {}, d or {}, *m.groups())

    def receive(self, *apps):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        for app in apps:
            self.ask(app, "PUT", "/api/mqtt", {"mode": "receive", "port": port})
        return port


class Gateways(Base):
    def test_off_at_first_and_filled_in(self):
        app = self.app()
        app.mqtt_on()
        self.assertIsNone(app.mqtt_state())
        m = self.ask(app, "GET", "/api/available")["mqtt"]
        self.assertEqual((m["mode"], m["port"], m["topic"]), ("off", 1884, "/v1/devices/me/telemetry"))

    def test_new_gateway_waits_until_it_is_connected(self):
        app = self.app()
        port = self.receive(app)
        gw = Client(port, "MK-1", "resort", "a password")
        self.assertEqual(gw.answer, (0x20, b"\0\0"))
        gw.send(MESSAGE)
        gw.ping()
        [w] = self.ask(app, "GET", "/api/available")["waiting"]
        self.assertEqual((w["name"], w["messages"], w["signals"], w["gateway"], w["online"], w["safe"]), ("MK-1", 1, 1, KITCHEN, True, True))
        self.assertEqual((app.arrived, app.engine.new_gateways), ({}, {}))          # nothing counts yet
        self.assertEqual(self.ask(app, "POST", "/api/available", {"who": w["who"]})["gateway"], KITCHEN)
        gw.send(MESSAGE)
        gw.ping()
        self.assertEqual(list(app.engine.new_gateways), [KITCHEN])
        self.assertEqual(self.ask(app, "GET", "/api/available")["waiting"], [])
        self.ask(app, "DELETE", f"/api/senders/{w['who']}")
        gw.send(MESSAGE)
        gw.ping()
        self.assertEqual(app.arrived[KITCHEN]["messages"], 1)                       # it is out again, at once
        with self.assertRaises(Problem):
            self.ask(app, "POST", "/api/available", {"who": "0" * 64})

    def test_a_name_that_anybody_can_read_is_no_secret(self):
        app = self.app()
        port = self.receive(app)
        for n, user in enumerate((KITCHEN, "70b3d57ed0001234", "kitchen-gateway-number-1")):      # no password
            Client(port, f"MK-{n}", user).ping()
        self.assertEqual([w["safe"] for w in self.ask(app, "GET", "/api/available")["waiting"]], [False] * 3)

    def test_too_much_from_somebody_unknown(self):
        port = self.receive(self.app())
        a = Client(port, "MK-1")
        a.wire.send(mqtt.pack(0x82, b"\0\1" + b"\0\0\0" * 5000))
        self.assertEqual(a.wire.read(5), (0x90, b"\0\1" + bytes(5000)))              # one answer for each topic
        a.wire.send(mqtt.pack(0x82, b"\0\1" + b"\0\0\0" * 6000))
        with self.assertRaises((ConnectionError, mqtt.Broken)):
            a.wire.read(5)

    def test_same_name_with_another_password_is_somebody_else(self):
        app = self.app()
        port = self.receive(app)
        Client(port, "MK-1", "resort", "a password").ping()
        [w] = self.ask(app, "GET", "/api/available")["waiting"]
        self.ask(app, "POST", "/api/available", {"who": w["who"]})
        false = Client(port, "MK-1", "resort", "another")
        false.send(MESSAGE)
        false.ping()
        self.assertEqual(app.arrived, {})
        self.assertEqual(len(self.ask(app, "GET", "/api/available")["waiting"]), 1)

    def test_key_as_user_name_needs_no_click_and_picks_the_environment(self):
        resort, other = self.app(), self.app(lab, at="/lab", title="Lab", anchors=True)
        port = self.receive(resort, other)
        a = Client(port, "gw", resort.key)
        a.send(MESSAGE, quality=1)
        b = Client(port, "server", other.key)
        b.send({"deviceInfo": {"devEui": "70b3d57ed0001234"}, "object": {"beacons": [{"major": 1, "minor": 5, "rssi": -70}]}, "rxInfo": [{"gatewayId": "a84041ffff1eb2c3", "rssi": -50}]},
               "application/7/device/70b3d57ed0001234/event/up", 2)
        b.wire.send(mqtt.pack(0x62, b"\0\7"))
        self.assertEqual(b.wire.read(5), (0x70, b"\0\7"))
        self.assertEqual((list(resort.arrived), list(other.arrived)), ([KITCHEN], ["70b3d57ed0001234"]))
        self.assertEqual(list(other.engine.hubs), ["a84041ffff1eb2c3"])
        other.engine.tick(time.time())
        self.assertEqual([x["id"] for x in other.engine.snapshot(time.time())["hubs"]], ["a84041ffff1eb2c3"])
        resort.mqtt_off()                                       # the lab goes on without the resort
        b.ping()

    def test_the_one_lorawan_gateway_gets_its_number(self):
        app = self.app(lab, at="/lab", title="Lab", anchors=True)
        hub = next(e for e in self.ask(app, "GET", "/api/config")["equipment"] if e["kind"] == "gateway")
        self.assertIsNone(hub["address"])
        with self.assertRaises(Problem):
            self.ask(app, "PUT", f"/api/equipment/{hub['id']}", hub | {"address": "no such number"})
        self.ask(app, "PUT", f"/api/equipment/{hub['id']}", hub | {"address": "A84041FFFF1EB2C3"})
        self.assertEqual(app.engine.hub()["address"], "a84041ffff1eb2c3")

    def test_what_gateways_also_send(self):
        app = self.app()
        gw = Client(self.receive(app), "A0:B1:C2:D3:E4:F5", app.key, will=True)
        self.assertEqual(gw.send([{"mac": BADGE, "rssi": -60}], quality=1), (0x40, b"\0\7"))
        self.assertEqual(list(app.arrived), [KITCHEN])          # from its name: the message does not say
        gw.wire.send(mqtt.pack(0x82, b"\0\1" + mqtt.string("a/b") + b"\0" + mqtt.string("c") + b"\1"))
        self.assertEqual(gw.wire.read(5), (0x90, b"\0\1\0\0"))
        gw.wire.send(mqtt.pack(0xA2, b"\0\2" + mqtt.string("a/b")))
        self.assertEqual(gw.wire.read(5), (0xB0, b"\0\2"))
        gw.wire.send(mqtt.pack(0xE0))
        with self.assertRaises(OSError):
            gw.wire.read(5)

    def test_nonsense_does_no_harm(self):
        app = self.app()
        port = self.receive(app)
        for raw in (b"GET / HTTP/1.1\r\n\r\n", b"\x10\xff\xff\xff\xff\x7f", mqtt.pack(0x10, b"\0\4MQ"), mqtt.pack(0x30, b"\0\1a{}"), b"\x10\xff\xff\xff\x7f"):
            with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
                s.sendall(raw)
                self.assertEqual(s.recv(10), b"", raw)
        self.assertEqual(Client(port, level=5).answer, (0x20, b"\0\1"))
        gw = Client(port, "x", app.key)
        for body in (b"", b"\xff\xfe", b"[[[[", b"null", b'{"a":' * 3000):
            gw.send(body)
        gw.ping()

    def test_port_in_use(self):
        app = self.app()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            s.listen()
            self.ask(app, "PUT", "/api/mqtt", {"mode": "receive", "port": s.getsockname()[1]})
        self.assertFalse(app.mqtt_state()["ok"])
        self.assertIn("another program", app.mqtt_state()["text"])


class Reading(Base):
    """The other side is a broker made for these tests."""
    def broker(self, answer=0):
        door, seen = socket.create_server(("127.0.0.1", 0)), {"wires": []}
        self.addCleanup(door.close)

        def run():
            while True:
                try:
                    wire = mqtt.Wire(door.accept()[0])
                    self.addCleanup(wire.close)
                    seen["connect"] = wire.read(5)[1]
                    wire.send(mqtt.pack(0x20, bytes([0, answer])))
                    if answer:
                        continue
                    seen["topics"] = wire.read(5)[1]
                    wire.send(mqtt.pack(0x90, b"\0\1\0\0"))
                    seen["wires"].append(wire)
                except (OSError, mqtt.Broken):
                    return
        threading.Thread(target=run, daemon=True).start()
        return door.getsockname()[1], seen

    def read(self, app, port, **k):
        return self.ask(app, "PUT", "/api/mqtt", {"mode": "read", "host": "127.0.0.1", "port": port, "topic": mqtt.TOPIC, "user": "me", "password": "secret"} | k)

    def test_reads_both_spellings_of_the_topic(self):
        app, (port, seen) = self.app(), self.broker()
        self.read(app, port)
        [wire] = wait_for(lambda: seen["wires"])
        self.assertTrue(seen["connect"].endswith(mqtt.string("me") + mqtt.string("secret")))
        for t in ("/v1/devices/me/telemetry", "v1/devices/me/telemetry"):
            self.assertIn(mqtt.string(t) + b"\0", seen["topics"])
        wire.send(mqtt.pack(0x32, mqtt.string("v1/devices/me/telemetry") + b"\0\1" + json.dumps(MESSAGE).encode()))
        self.assertEqual(wire.read(5), (0x40, b"\0\1"))
        wait_for(lambda: KITCHEN in app.arrived)
        self.assertTrue(app.mqtt_state()["ok"])
        wire.send(mqtt.pack(0x30, mqtt.string("v1/devices/me/telemetry") + b'[{"mac":"C49A01223B4F","rssi":-60}]'))
        wait_for(lambda: "unknown" in app.arrived)              # nothing tells which gateway: shown, not guessed

    def test_password_stays_here(self):
        app, (port, _) = self.app(), self.broker()
        self.read(app, port)
        got = self.ask(app, "GET", "/api/available")["mqtt"]
        self.assertEqual((got["password"], got["has_password"]), ("", True))
        self.assertNotIn("secret", json.dumps(self.ask(app, "GET", "/api/config")))
        self.read(app, port, password="")
        self.assertEqual(app.mqtt_conf()["password"], "secret")
        self.read(app, port, password="", host="localhost")     # another broker does not get it
        self.assertEqual(app.mqtt_conf()["password"], "")

    def test_refused_and_not_there(self):
        app, (port, _) = self.app(), self.broker(answer=4)
        self.read(app, port)
        wait_for(lambda: "wrong user name or password" in app.mqtt_state()["text"])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            free = s.getsockname()[1]
        self.read(app, free)
        wait_for(lambda: "does not answer" in app.mqtt_state()["text"], 8)
        self.assertFalse(app.mqtt_state()["ok"])

    def test_settings_are_checked(self):
        app = self.app()
        for wrong in ({"mode": "on"}, {"host": ""}, {"host": "http://a/b"}, {"topic": "a/#/b"}, {"topic": "a/b+"}, {"port": 0}, {"port": 70000}):
            with self.assertRaises(Problem, msg=wrong):
                self.read(app, wrong.pop("port", 1884), **wrong)


class WhoSentIt(unittest.TestCase):
    def test_sender(self):
        b = {"mac": "C4:9A:01:22:3B:4F", "rssi": -60}
        for m in (MESSAGE, {"gw_mac": "a0b1c2d3e4f5", "data": [b]}, {"mac": "A0B1C2D3E4F5", "beacons": [b]}, [{"ts": 1, "values": {"gatewayMac": KITCHEN, "x": [b]}}],
                  {"msg_id": 3, "device_info": {"device_id": "a0b1c2d3e4f5"}, "data": [b]}):
            self.assertEqual(parser.sender(m), KITCHEN, m)
        for m in (None, [], [b], {"data": [b]}, b, {"data": [b | {"info": {"mac": KITCHEN}}]}, {"gateway": "kitchen", "data": [b]}, {"a": {"b": {"c": {"d": {"e": MESSAGE}}}}}):
            self.assertIsNone(parser.sender(m), m)

    def test_lorawan_gateways(self):
        self.assertEqual(parser.radio({"rxInfo": [{"gatewayId": "A84041FFFF1EB2C3", "rssi": -50}, {"gatewayId": "a84041ffff1eb2c4"}, 7]}), [("a84041ffff1eb2c3", -50), ("a84041ffff1eb2c4", None)])
        self.assertEqual(parser.radio({"uplink_message": {"rx_metadata": [{"gateway_ids": {"gateway_id": "my-gw", "eui": "A84041FFFF1EB2C3"}, "rssi": -40}]}}), [("a84041ffff1eb2c3", -40)])
        for m in (None, 5, {}, {"rxInfo": 5}, {"rxInfo": [None]}, {"uplink_message": 4}, {"rxInfo": [{"gatewayId": {}}]}):
            self.assertEqual(parser.radio(m), [], m)


if __name__ == "__main__":
    unittest.main()
