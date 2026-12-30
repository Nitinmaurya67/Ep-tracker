"""MQTT 3.1.1, the small part of it that gateways need, without extra packages. Two ways, chosen in Settings:

"receive": gateways connect straight to this program, which is their broker (Receiver). One that nobody knows yet is listed on
           the Devices page, and nothing it sends counts before an administrator has connected it.
"read":    gateways send to a broker that exists already, and this program reads along (Reader).

On a topic like /v1/devices/me/telemetry every gateway sends to the same place. Which one it was has to come from the message or
from the connection, see App.from_mqtt().
"""
import hashlib
import hmac
import re
import secrets
import socket
import ssl
import threading
import time

PORT, TOPIC = 1884, "/v1/devices/me/telemetry"
USUAL = {"mode": "off", "host": "", "port": PORT, "topic": TOPIC, "user": "", "password": "", "tls": False}
MOST_BYTES, MOST_OPEN, MOST_WAITING = 512_000, 60, 30
MOST_OTHER = 16_000             # bytes in anything but a message: signing in, asking for topics
KEEP_S = 30                     # the reader says that it is still there this often
REFUSED = {1: "it wants another version of MQTT", 2: "it does not like the name of this program", 3: "it is not available",
           4: "wrong user name or password", 5: "this user name may not connect"}


class Broken(Exception):
    """What came is not MQTT, or more than anybody should send."""


def pack(kind, body=b""):
    n, size = len(body), bytearray()
    while True:
        n, low = divmod(n, 128)
        size.append(low | (128 if n else 0))
        if not n:
            return bytes([kind]) + bytes(size) + body


def string(v):
    b = v if isinstance(v, bytes) else v.encode()
    return len(b).to_bytes(2, "big") + b


class Cursor:
    def __init__(self, body):
        self.body, self.at = body, 0

    def take(self, n):
        if self.at + n > len(self.body):
            raise Broken("too short")
        self.at += n
        return self.body[self.at - n:self.at]

    def number(self):
        return int.from_bytes(self.take(2), "big")

    def bytes(self):
        return self.take(self.number())

    def text(self):
        return self.bytes().decode("utf-8", "replace")

    def rest(self):
        return self.body[self.at:]


def published(first, body):
    """(topic, payload, quality of service, number to confirm)"""
    c, quality = Cursor(body), first >> 1 & 3
    topic = c.text()
    number = c.take(2) if quality else b""
    return topic, c.rest(), quality, number


class Wire:
    """Whole MQTT packets over a socket."""
    def __init__(self, sock):
        self.sock, self.buffer = sock, bytearray()
        self.sending = threading.Lock()

    def _more(self, wait):
        self.sock.settimeout(wait)
        got = self.sock.recv(65536)
        if not got:
            raise ConnectionError("closed")
        self.buffer += got

    def read(self, wait, only=None):
        """(first byte, body). TimeoutError if nothing begins to arrive for so many seconds. only: the one first byte that may come."""
        if not self.buffer:
            self._more(wait)
        if only and self.buffer[0] != only:
            raise Broken("not MQTT")
        try:
            size = at = 0
            while True:
                at += 1
                while len(self.buffer) <= at:
                    self._more(20)
                size |= (self.buffer[at] & 127) << 7 * (at - 1)
                if self.buffer[at] < 128:
                    break
                if at == 4:
                    raise Broken("no length")
            if size > (MOST_BYTES if self.buffer[0] >> 4 == 3 else MOST_OTHER):
                raise Broken("too large")
            while len(self.buffer) < at + 1 + size:
                self._more(20)
        except TimeoutError:
            raise Broken("stopped in the middle") from None
        first, body = self.buffer[0], bytes(self.buffer[at + 1:at + 1 + size])
        del self.buffer[:at + 1 + size]
        return first, body

    def send(self, data):
        with self.sending:
            self.sock.settimeout(20)
            self.sock.sendall(data)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


# ---------- gateways connect to this program ----------
class Receiver:
    """One open port, shared by the environments that want it. Whose message it is depends on who is signed in."""
    open_ports, guard = {}, threading.Lock()

    @classmethod
    def join(cls, app, host, port):
        """The receiver at this port, with `app` listening. Raises OSError if another program has the port."""
        with cls.guard:
            if port not in cls.open_ports:
                cls.open_ports[port] = cls(host, port)
            me = cls.open_ports[port]
            me.apps.append(app)
            return me

    def leave(self, app):
        with self.guard:
            self.apps = [a for a in self.apps if a is not app]
            if not self.apps:
                self.running = False
                self.open_ports.pop(self.port, None)
                self.door.close()
                for w in list(self.wires):
                    w.close()

    def __init__(self, host, port):
        self.port, self.apps, self.running = port, [], True
        self.wires, self.waiting, self.lock = set(), {}, threading.Lock()
        self.door = socket.create_server((host, port), backlog=20, reuse_port=False)
        self.port_open = self.door.getsockname()[1]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while self.running:
            try:
                sock, address = self.door.accept()
            except OSError:
                if not self.running:
                    return
                time.sleep(.5)
                continue
            if len(self.wires) >= MOST_OPEN:
                sock.close()
                continue
            threading.Thread(target=self._serve, args=(Wire(sock), address[0]), daemon=True).start()

    def _serve(self, wire, ip):
        self.wires.add(wire)
        me = None
        try:
            c = Cursor(wire.read(10, only=0x10)[1])
            if c.bytes() not in (b"MQTT", b"MQIsdp"):
                return
            if c.take(1)[0] not in (3, 4):                      # MQTT 5 clients then try the older version
                return wire.send(pack(0x20, b"\0\1"))
            flags, keep, name = c.take(1)[0], c.number(), c.text()
            if flags & 4:                                       # a last will: nobody here to tell
                c.bytes(), c.bytes()
            user = c.bytes() if flags & 128 else b""
            password = c.bytes() if flags & 64 else b""
            # Who it is: whoever has this user name and password. Without them only the name is left, which anybody can copy.
            who = hashlib.sha256(b"user\0" + user + b"\0" + password if user else b"name\0" + name.encode()).hexdigest()
            me = {"who": who, "name": re.sub(r"[^\w.:@/ -]", "", name)[:60] or ip, "ip": ip, "user": user, "safe": bool(user and password)}
            wire.send(pack(0x20, b"\0\0"))
            self._seen(me)
            while self.running:
                first, body = wire.read(keep * 1.5 + 5 if keep else 900)
                kind = first >> 4
                if kind == 3:
                    topic, payload, quality, number = published(first, body)
                    self._take(me, topic, payload)
                    if quality:
                        wire.send(pack(0x40 if quality == 1 else 0x50, number))
                elif kind == 6:
                    wire.send(pack(0x70, body[:2]))
                elif kind == 8:                                 # it may ask for messages, there just never are any
                    c, topics = Cursor(body[2:]), 0
                    while c.at < len(c.body):
                        c.bytes(), c.take(1)
                        topics += 1
                    wire.send(pack(0x90, body[:2] + bytes(topics)))
                elif kind == 10:
                    wire.send(pack(0xB0, body[:2]))
                elif kind == 12:
                    wire.send(pack(0xD0))
                elif kind == 14:
                    return
        except (Broken, OSError, ValueError):
            pass
        finally:
            self.wires.discard(wire)
            wire.close()
            if me and me["who"] in self.waiting:
                self.waiting[me["who"]]["online"] = False

    def _whose(self, me):
        for app in list(self.apps):
            if me["user"] and hmac.compare_digest(me["user"], app.key.encode()) or me["who"] in app.senders:
                return app
        return None

    def _seen(self, me, topic=None, signals=0, gateway=None):
        """Remember one that nobody has connected yet."""
        if self._whose(me):
            return
        with self.lock:
            if me["who"] not in self.waiting and len(self.waiting) >= MOST_WAITING:
                del self.waiting[min(self.waiting, key=lambda w: self.waiting[w]["last"])]
            w = self.waiting.setdefault(me["who"], {"messages": 0, "signals": 0, "topic": None, "gateway": None})
            w |= {"name": me["name"], "ip": me["ip"], "safe": me["safe"], "last": time.time(), "online": True}
            if topic is not None:
                w["messages"] += 1
                w["topic"], w["signals"], w["gateway"] = topic[:120], signals, gateway or w["gateway"]

    def _take(self, me, topic, payload):
        app = self._whose(me)
        if app:
            self.waiting.pop(me["who"], None)
            app.from_mqtt(topic, payload, me["name"])
        elif self.apps:
            signals, gateway = self.apps[0].peek(topic, payload, me["name"])
            self._seen(me, topic, signals, gateway)

    def available(self, now):
        """Those waiting to be connected, the latest first."""
        with self.lock:
            self.waiting = {k: w for k, w in self.waiting.items() if now - w["last"] < 900 or w["online"]}
            return [{"who": k, "ago": round(max(0, now - w["last"]))} | {x: w[x] for x in ("name", "ip", "safe", "messages", "signals", "topic", "gateway", "online")}
                    for k, w in sorted(self.waiting.items(), key=lambda x: -x[1]["last"])]


# ---------- this program reads from a broker ----------
def both(topic):
    """The topic with and without a slash in front. MQTT takes these for two different ones, and they are easily mixed up."""
    return [topic, topic[1:] if topic.startswith("/") else "/" + topic]


class Reader:
    def __init__(self, app, conf):
        self.app, self.conf, self.where = app, conf, f"{conf['host']}:{conf['port']}"
        self.stopped, self.wire = threading.Event(), None
        self.ok, self.state = False, f"Connecting to the MQTT broker at {self.where}"
        threading.Thread(target=self._run, daemon=True).start()

    def leave(self, app=None):
        self.stopped.set()
        if self.wire:
            self.wire.close()

    def _run(self):
        wait = 1
        while not self.stopped.is_set():
            begun = time.time()
            try:
                self._session()
            except PermissionError as e:
                self.state = f"The MQTT broker at {self.where} refused: {e}."
            except (Broken, OSError, ValueError):
                self.state = f"The MQTT broker at {self.where} does not answer. Trying again."
            self.ok = False
            wait = 1 if time.time() - begun > 60 else min(60, wait * 2)
            self.stopped.wait(wait)

    def _session(self):
        c = self.conf
        sock = socket.create_connection((c["host"], c["port"]), timeout=10)
        try:
            if c["tls"]:
                sock = ssl.create_default_context().wrap_socket(sock, server_hostname=c["host"])
            wire = self.wire = Wire(sock)
            who = string(c["user"]) * bool(c["user"]) + string(c["password"]) * bool(c["user"] and c["password"])
            wire.send(pack(0x10, string("MQTT") + bytes([4, 2 | 128 * bool(c["user"]) | 64 * bool(c["user"] and c["password"])]) +
                           (2 * KEEP_S).to_bytes(2, "big") + string("staff-tracker-" + secrets.token_hex(4)) + who))
            first, body = wire.read(15)
            if first >> 4 != 2 or len(body) < 2:
                raise Broken("no answer to the sign-in")
            if body[1]:
                raise PermissionError(REFUSED.get(body[1], "it gave no reason"))
            wire.send(pack(0x82, b"\0\1" + b"".join(string(t) + b"\0" for t in both(c["topic"]))))
            asked = None
            while not self.stopped.is_set():
                try:
                    first, body = wire.read(KEEP_S)
                except TimeoutError:
                    if asked:
                        raise Broken("silent") from None
                    asked = True
                    wire.send(pack(0xC0))
                    continue
                asked, kind = None, first >> 4
                if kind == 9:
                    if all(q == 128 for q in body[2:]):
                        raise PermissionError(f"this user name may not read the topic {c['topic']}")
                    self.ok, self.state = True, f"Connected to the MQTT broker at {self.where}"
                elif kind == 3:
                    topic, payload, quality, number = published(first, body)
                    if quality:
                        wire.send(pack(0x40, number))
                    self.app.from_mqtt(topic, payload)
        finally:
            sock.close()
