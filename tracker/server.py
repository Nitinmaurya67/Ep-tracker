"""Web server: gateway intake, sign-in, files and live updates. What the dashboard can ask for is in api.py.

One server can show several environments that share nothing but the program: the resort at / and the lab at /lab/.
Each is an App with its own database, engine, accounts and intake key.
"""
import hashlib
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import ssl
import threading
import time
import traceback
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from . import mqtt, parser, reports
from .anchors import AnchorEngine
from .api import ROUTES, Problem, changed, must, text
from .engine import Engine

WEB = Path(__file__).resolve().parent.parent / "web"
SESSION_S = 12 * 3600
IMAGE_TYPES = {b"\x89PNG": "png", b"\xff\xd8\xff": "jpg", b"RIFF": "webp"}


def oops():
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "Something went wrong:", flush=True)
    traceback.print_exc()


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1).hex()


def check_pw(pw, stored):
    return hmac.compare_digest(hash_pw(pw, stored.split(":")[0]), stored)


class App:
    def __init__(self, db, data_dir, demo=False, auto=False, at="", title="Resort", anchors=False):
        """`at`: where its pages are, "" or for example "/lab". `anchors`: fixed anchors send and the badges listen."""
        self.db, self.dir, self.demo, self.auto = db, Path(data_dir), demo, auto      # auto: started by Windows
        self.at, self.title, self.cookie = at, title, "session" + at.replace("/", "_")
        (self.dir / "plans").mkdir(parents=True, exist_ok=True)
        if not db.get("intake_key"):
            db.put("intake_key", secrets.token_urlsafe(18))
        self.key = db.get("intake_key")
        self.outbox = queue.Queue(maxsize=200)
        self.engine = (AnchorEngine if anchors else Engine)(db, self.on_event)
        self.live, self.cond, self.running = None, threading.Condition(), True
        self.fails, self.phone_error = {}, None
        self.link, self.link_error, self.senders, self.host = None, None, {}, "127.0.0.1"      # see mqtt_on(). host: the address to listen on
        self.trying = threading.Lock()          # held while a forecast is worked out
        self.arrived, self.watching = {}, 0     # gateway address -> its messages so far; until when their text is kept

    # ---------- background work ----------
    def start(self):
        for f in (self._ticker, self._phone, self._learner):
            threading.Thread(target=f, daemon=True).start()
        self.mqtt_on()

    def _learner(self):
        while self.running:
            time.sleep(5)
            try:
                self.engine.trainer.run()
            except Exception:
                oops()

    def stop(self):
        self.running = False
        self.mqtt_off()

    # ---------- MQTT (mqtt.py) ----------
    def mqtt_conf(self):
        return mqtt.USUAL | (self.db.get("mqtt") or {})

    def mqtt_off(self):
        link, self.link, self.link_error = self.link, None, None
        if link:
            link.leave(self)

    def mqtt_on(self):
        """Connect as Settings say. Again after every change there."""
        self.mqtt_off()
        conf, self.senders = self.mqtt_conf(), {s["who"]: s for s in self.db.all("SELECT * FROM senders")}
        if conf["mode"] == "read":
            self.link = mqtt.Reader(self, conf)
        elif conf["mode"] == "receive":
            try:
                self.link = mqtt.Receiver.join(self, self.host, conf["port"])
            except OSError:
                self.link_error = f"Port {conf['port']} is used by another program, so no gateway can connect by MQTT. If that is an MQTT broker, choose \"Read from a broker\" in Settings."

    def mqtt_state(self):
        """{ok, text} for the dashboard, or None while MQTT is off."""
        if self.link_error:
            return {"ok": False, "text": self.link_error}
        if isinstance(self.link, mqtt.Reader):
            return {"ok": self.link.ok, "text": self.link.state}
        return self.link and {"ok": True, "text": f"Ready for gateways on port {self.link.port}"}

    def from_mqtt(self, topic, body, name=""):
        try:
            if self.engine.anchors:                 # ChirpStack: application/<number>/device/<DevEUI>/event/<what happened>
                parts = topic.strip("/").split("/")
                event = parts[-1] if parts[-1] in ("join", "ack", "txack", "status", "log", "location", "integration") else "up"
                return self.intake(next((p for p in parts if re.fullmatch(r"[0-9a-fA-F]{16}", p)), name), body, event)
            gateway = self.peek(topic, body, name)[1]
            if gateway:
                self.intake(gateway, body)
            elif body.strip() not in (b"", b"[]", b"{}"):
                self._note("unknown", body, 0, True, time.time())
        except Problem as e:
            print("MQTT message skipped:", e)
        except Exception:
            oops()

    def peek(self, topic, body, name=""):
        """(number of badges in this message, address of the gateway it came from or None): from the message itself, else from
        the end of the topic, else from the name the gateway connects with."""
        try:
            message = json.loads(body)
        except (ValueError, RecursionError):
            message = None
        if self.engine.anchors:
            return len(parser.reports(message)), None
        inside = re.search(r"(?<![0-9a-f])[0-9a-f]{12}(?![0-9a-f])", re.sub(r"[:\-]", "", name.lower()))
        return len(parser.parse(message)), parser.sender(message) or parser.norm_mac(topic.rstrip("/").rsplit("/", 1)[-1]) \
            or (inside[0] if inside else re.sub(r"[^a-z0-9_-]", "", name.lower())[:32] or None)

    def _ticker(self):
        purge_at, due = 0, time.time()
        while self.running:
            now = time.time()
            try:
                self.engine.tick(now)
                if now >= purge_at:
                    self.db.purge(now)
                    purge_at = now + 3600
                snap = self.engine.snapshot(now)
                snap["phone_error"], snap["mqtt"], snap["auto"] = self.phone_error, self.mqtt_state(), self.auto
                with self.cond:
                    self.live = json.dumps(snap)
                    self.cond.notify_all()
            except Exception:       # keep tracking; the dashboard warns when updates stop
                oops()
            due = max(due + 1, time.time())
            time.sleep(max(0, due - time.time()))

    def on_event(self, kind, data):
        conf = self.engine.conf
        if not conf["phone_alert_url"]:
            return
        if kind == "violation":
            who = f"{data['name']} ({data['role']})" if conf["phone_alert_names"] else f"Someone from {data['role']}"
            msg = {"title": f"{data['zone']}: {data['reason'].lower()}", "message": who, "priority": 4}
        elif kind == "off":
            m = round(data["seconds"] / 60)
            how_long = f"{m // 60} h {m % 60} min" if m >= 60 else f"{max(m, 1)} min"
            msg = {"title": "Tracking was off", "priority": 4,
                   "message": f"For {how_long}. Staff on duty in that time: {data['people']}. It is running again."}
            late = threading.Timer(45, self._queue, [msg])       # after a power cut the network needs a moment too
            late.daemon = True
            return late.start()
        else:
            what = data["label"] if data["kind"].startswith(("gateway", "anchor")) or conf["phone_alert_names"] else "A staff badge"
            msg = {"title": data["kind"].capitalize(), "message": what, "priority": 3}
        self._queue(msg)

    def _queue(self, msg):
        try:
            self.outbox.put_nowait(msg)
        except queue.Full:
            pass

    def _phone(self):
        """Send alerts to an ntfy topic, e.g. http://192.168.1.10:8090/restaurant"""
        while self.running:
            msg = self.outbox.get()
            url = self.engine.conf["phone_alert_url"]
            if not url:
                continue
            base, topic = url.rstrip("/").rsplit("/", 1)
            req = urllib.request.Request(base + "/", json.dumps({"topic": topic, **msg}).encode(),
                                         {"Content-Type": "application/json"})
            for wait in (1, 4, 0):
                try:
                    urllib.request.urlopen(req, timeout=5).close()
                    self.phone_error = None
                    break
                except Exception as e:
                    self.phone_error = f"Phone alerts are not being delivered: {e}"
                    time.sleep(wait)

    def intake(self, sender, body, event="up"):
        """A message from a gateway or, in the lab, from the network server. `sender`: the end of the address it came to."""
        try:
            message = json.loads(body)
        except (ValueError, RecursionError):
            message = None
        now, empty = time.time(), body.strip() in (b"", b"[]", b"{}")
        if self.engine.anchors:
            if event != "up":           # ChirpStack also tells when a badge joins, and more: nothing to locate in there
                return
            reports = parser.reports(message, sender)
            self.engine.came_through(parser.radio(message), now)
            for r in reports:
                self._note(r.badge, body, len(r.heard), not r.heard, now)
                self.engine.report(r.badge, r.heard, r.battery, now)
            if not reports and not empty:
                self._note("unknown", body, 0, True, now)
            return
        gw = parser.norm_mac(sender) or re.sub(r"[^a-z0-9_-]", "", sender.lower())[:32]
        if not gw:
            raise Problem("Add the gateway's MAC address to the end of the address.")
        found = parser.parse(message)
        self._note(gw, body, len(found), not found and not empty, now)
        self.engine.heard(gw, found, now)

    def _note(self, sender, body, signals, odd, now):
        known = self.engine.badges.keys() | self.engine.gateway_of.keys() | {sender}
        if odd:
            self.engine.unread.append({"gateway": sender, "at": now, "text": parser.masked(body, known)})
        if sender in self.arrived or len(self.arrived) < 200:
            m = self.arrived.setdefault(sender, {"messages": 0, "signals": 0, "odd": 0, "text": ""})
            m["messages"] += 1
            m["signals"] += signals
            m["odd"] += odd
            m["last"], m["text"] = now, parser.masked(body, known) if now < self.watching else ""

    def monitor(self, now):
        """For the technician: what has arrived from every gateway. The text of messages is kept only while somebody looks."""
        self.watching = now + 10
        return {"gateways": [{"mac": g} | m for g, m in sorted(self.arrived.items())], "unread": list(self.engine.unread)}

    # ---------- accounts ----------
    def user_for(self, token):
        if self.demo:
            return {"id": 0, "username": "demo", "level": "admin"}
        return self.db.one("SELECT u.id,u.username,u.level FROM sessions s JOIN users u ON u.id=s.user_id "
                           "WHERE s.token=? AND s.expires>?", _digest(token), time.time()) if token else None

    def login(self, d, ip):
        now = time.time()
        recent = [t for t in self.fails.get(ip, []) if now - t < 300]
        if len(recent) >= 8:
            raise Problem("Too many wrong passwords. Wait five minutes and try again.", 429)
        u = self.db.one("SELECT * FROM users WHERE username=?", str(d.get("username", "")).strip().lower())
        if not check_pw(str(d.get("password", "")), u["pw"] if u else "00" * 16 + ":x") or not u:
            self.fails[ip] = recent + [now]
            raise Problem("That username and password do not match.", 401)
        self.fails.pop(ip, None)
        token = secrets.token_urlsafe(32)
        self.db.run("INSERT INTO sessions VALUES(?,?,?)", _digest(token), u["id"], now + SESSION_S)
        return token

    def add_user(self, d, level):
        name, pw = text(d, "username", 40).lower(), str(d.get("password", ""))
        if len(pw) < 10:
            raise Problem("Use a password of at least 10 characters.")
        if self.db.one("SELECT 1 FROM users WHERE username=?", name):
            raise Problem("That username is already taken.")
        self.db.run("INSERT INTO users(username,pw,level) VALUES(?,?,?)", name, hash_pw(pw), level)
        return name


def _digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Handler(BaseHTTPRequestHandler):
    protocol_version, server_version, sys_version, timeout = "HTTP/1.1", "StaffTracker", "", 60
    apps, app = {}, None        # where the pages of each environment are: "" or "/lab"

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", kind="application/json", extra=()):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'")
        self.send_header("Cache-Control", "no-store" if kind == "application/json" else "no-cache")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def body(self, most):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 <= n <= most:
            self.close_connection = True
            raise Problem("That file or message is too large.", 413)
        return self.rfile.read(n)

    def handle_any(self):
        try:
            self.dispatch()
        except Problem as e:
            self.reply(e.code, {"error": str(e)})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except ValueError as e:
            self.reply(400, {"error": str(e) if re.match(r"(/\w+)?/api/(report|history)", self.path) else "That request could not be read."})
        except Exception:
            oops()
            self.close_connection = True
            self.reply(500, {"error": "Something went wrong on the server. Its window, or data/server.log, shows the details."})

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = handle_any

    def dispatch(self):
        url = urlsplit(self.path)
        path, q = unquote(url.path), {k: v[0] for k, v in parse_qs(url.query).items()}
        at = next((a for a in self.apps if a and (path == a or path.startswith(a + "/"))), "")
        self.app = app = self.apps[at]
        if at and path == at:
            return self.reply(302, extra=[("Location", at + "/")])
        path = path[len(at):]
        if app.demo and (self.headers.get("Host") or "").rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
            raise Problem("The demo only answers on this computer.", 403)
        if path.startswith("/ingest/"):
            return self.ingest(path, q)
        if self.command in ("GET", "HEAD") and not path.startswith("/api/") and not path.startswith("/plans/"):
            return self.static(path)
        if self.command not in ("GET", "HEAD") and self.headers.get("X-Tracker") != "1":
            self.close_connection = True
            raise Problem("Blocked: this request did not come from the dashboard.", 403)
        cookie = re.search(rf"(?:^|;\s*){app.cookie}=([\w-]+)", self.headers.get("Cookie") or "")
        user = app.user_for(cookie and cookie.group(1))
        ip = self.client_address[0]
        fresh = not app.demo and not app.db.one("SELECT 1 FROM users")
        if path == "/api/me" and self.command == "GET":
            return self.reply(200, {"user": user, "demo": app.demo, "setup": fresh and ip in ("127.0.0.1", "::1"),
                                    "waiting": fresh, "auto": app.auto, "site_name": app.engine.conf["site_name"],
                                    "anchors": app.engine.anchors, "title": app.title,
                                    "places": [{"at": a, "title": x.title} for a, x in self.apps.items()]})
        if path in ("/api/setup", "/api/login") and self.command == "POST":
            d = self.json(self.body(10_000))
            if path == "/api/setup":
                if not fresh or ip not in ("127.0.0.1", "::1"):
                    raise Problem("The first account can only be created on the server computer itself.", 403)
                app.db.log(app.add_user(d, "admin"), "Created the first account")
            token = app.login(d, ip)
            secure = "; Secure" if isinstance(self.connection, ssl.SSLSocket) else ""
            return self.reply(200, {"ok": True}, extra=[("Set-Cookie",
                              f"{app.cookie}={token}; HttpOnly; SameSite=Strict; Path={app.at}/; Max-Age={SESSION_S}{secure}")])
        if not user:
            self.close_connection = True
            raise Problem("Sign in first.", 401)
        if path == "/api/logout" and self.command == "POST":
            self.body(10_000)
            if cookie:
                app.db.run("DELETE FROM sessions WHERE token=?", _digest(cookie.group(1)))
            return self.reply(200, {"ok": True})
        if path == "/api/live" and self.command == "GET":
            return self.live(cookie and cookie.group(1))
        if path.startswith("/plans/") and self.command == "GET":
            return self.plan_image(path[7:])
        if path == "/api/plans" and self.command == "POST":
            return self.reply(200, self.save_plan(user, q))
        m = re.fullmatch(r"/api/report/(\w+)\.csv", path)
        if m and self.command == "GET":
            app.engine.save_visits()
            make = reports.movements if m[1] == "movements" else reports.build
            out = reports.to_csv(make(app.db, q.get("from", ""), q.get("to", "")), m[1])
            app.db.log(user["username"], f"Downloaded {m[1]} report {q['from']} to {q['to']}")
            name = f'{m[1]}-{q["from"]}-to-{q["to"]}.csv'
            return self.reply(200, out.encode(), "text/csv; charset=utf-8", [("Content-Disposition", f'attachment; filename="{name}"')])
        for method, pattern, level, f in ROUTES:
            m = method == self.command and pattern.match(path)
            if m:
                d = self.json(self.body(200_000)) if method in ("POST", "PUT") else self.body(10_000) and {}
                if level == "admin" and user["level"] != "admin":
                    raise Problem("Only an administrator can do that.", 403)
                return self.reply(200, f(app, user, q, d, *m.groups()))
        self.close_connection = True
        raise Problem("Not found.", 404)

    @staticmethod
    def json(raw):
        d = json.loads(raw or b"{}")
        if not isinstance(d, dict):
            raise ValueError
        return d

    def ingest(self, path, q):
        parts = path.split("/")[2:]
        body = self.body(2_000_000)
        if not parts or not hmac.compare_digest(parts[0].encode(), self.app.key.encode()):
            raise Problem("Wrong intake key.", 403)
        if len(parts) > 1 and parts[1] == "login":      # MOKO gateways call .../login first when a username is set
            return self.reply(200, {"ok": True})
        self.app.intake(parts[1] if len(parts) > 1 else "", body, q.get("event", "up"))
        self.reply(200, {"ok": True})

    def static(self, path):
        f = (WEB / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
        if WEB not in f.parents or not f.is_file() or f.name == "default-plan.webp":
            raise Problem("Not found.", 404)
        kind = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if f.suffix == ".js":
            kind = "text/javascript"        # Windows sometimes maps .js to text/plain
        self.reply(200, f.read_bytes(), kind + ("; charset=utf-8" if kind.startswith("text/") else ""))

    def plan_image(self, name):
        f = WEB / name if name == "default-plan.webp" else self.app.dir / "plans" / name
        if not re.fullmatch(r"[\w-]+\.(png|jpg|webp)", name) or not f.is_file():
            raise Problem("Not found.", 404)
        self.reply(200, f.read_bytes(), {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[f.suffix[1:]])

    def save_plan(self, user, q):
        """New plan, or a new image for an existing one (?id=). Areas keep their relative position, and the plan its width."""
        app, raw = self.app, self.body(15_000_000)
        ext = next((e for sig, e in IMAGE_TYPES.items() if raw.startswith(sig)), None)
        if not ext or (ext == "webp" and raw[8:12] != b"WEBP"):
            raise Problem("Use a PNG, JPG or WebP picture of the floor plan.")
        w, h = int(q.get("w", 0)), int(q.get("h", 0))
        if not (50 <= w <= 20000 and 50 <= h <= 20000):
            raise Problem("That picture is too small or too large.")
        name, file = text(q, "name"), f"{secrets.token_hex(8)}.{ext}"
        old = must(app, "plans", q["id"]) if q.get("id") else None
        (app.dir / "plans" / file).write_bytes(raw)
        if old:
            app.db.run("UPDATE plans SET name=?,file=?,w=?,h=?,m_per_px=? WHERE id=?", name, file, w, h, old["m_per_px"] * old["w"] / w, old["id"])
            pid = old["id"]
        else:
            pid = app.db.run("INSERT INTO plans(name,file,w,h) VALUES(?,?,?,?)", name, file, w, h)
        return changed(app, user, f"{'Replaced' if old else 'Added'} floor plan {name}") | {"id": pid}

    def live(self, token):
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        sent, checked = None, time.time()
        while self.app.running:
            with self.app.cond:
                self.app.cond.wait_for(lambda: self.app.live is not sent, timeout=5)
                now = self.app.live
            if time.time() - checked > 30:              # stop when the person signs out or is removed
                checked = time.time()
                if not self.app.user_for(token):
                    return
            if now is not sent and now:
                self.wfile.write(b"data: " + now.encode() + b"\n\n")
                self.wfile.flush()
                sent = now


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"       # on Windows this would let two programs share one port
    allow_reuse_port = False

    def handle_error(self, request, client_address):
        pass                                            # phones drop off Wi-Fi all the time


def serve(apps, host, port, cert=None, key=None):
    """`apps`: one App, or a list with the one at "/" first."""
    apps = apps if isinstance(apps, list) else [apps]
    httpd = Server((host, port), type("H", (Handler,), {"apps": {a.at: a for a in apps}, "app": apps[0]}))
    if cert:
        ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ctx.load_cert_chain(cert, key)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True, do_handshake_on_connect=False)
    return httpd
