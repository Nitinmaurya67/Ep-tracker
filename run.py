"""Start the staff tracker.

    python run.py --demo     try it with invented staff (this computer only)
    python run.py            the real system
    python run.py --autostart on      start it with Windows from now on
    python run.py --backup D:\\Backup  copy the data, also while it is running
"""
import argparse
import os
import socket
import sys
import time
from pathlib import Path

from tracker import demo, host as pc, mqtt_in, seed
from tracker.db import DB
from tracker.server import App, serve

HERE = Path(__file__).resolve().parent


def main():
    a = argparse.ArgumentParser(description="Staff tracker")
    a.add_argument("--demo", action="store_true", help="invented staff and badges, this computer only")
    a.add_argument("--port", type=int, default=8080)
    a.add_argument("--host", default="0.0.0.0", help="address to listen on")
    a.add_argument("--data", default=str(HERE / "data"), help="folder for the database and floor plans")
    a.add_argument("--cert", help="HTTPS certificate file")
    a.add_argument("--key", help="HTTPS key file")
    a.add_argument("--mqtt", metavar="HOST", help="also read gateway messages from this MQTT broker")
    a.add_argument("--mqtt-port", type=int, default=1883)
    a.add_argument("--mqtt-topic", default="/gw/pub/+")
    a.add_argument("--mqtt-user", help="the password is read from the MQTT_PASSWORD environment variable")
    a.add_argument("--mqtt-tls", action="store_true")
    a.add_argument("--autostart", choices=("on", "off"), help="start with Windows, with the other options given here")
    a.add_argument("--backup", metavar="FOLDER", help="copy the database and floor plans there, then stop")
    a.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)       # set when Windows starts it
    o = a.parse_args()

    for path in ("data", "cert", "key"):
        if getattr(o, path):
            setattr(o, path, str(Path(getattr(o, path)).resolve()))
    data = Path(o.data) / "demo" if o.demo else Path(o.data)
    scheme = "https" if o.cert else "http"
    if o.backup:
        pc.backup(data, o.backup)
        return
    if o.autostart:
        if o.demo:
            raise SystemExit("Only the real system can start with Windows, not the demo.")
        given = [n for n in ("port", "host", "data", "cert", "key", "mqtt", "mqtt_port", "mqtt_topic", "mqtt_user")
                 if getattr(o, n) != a.get_default(n)]
        options = [x for n in given for x in ("--" + n.replace("_", "-"), str(getattr(o, n)))] + ["--mqtt-tls"] * o.mqtt_tls
        if o.mqtt_user:
            print("Save MQTT_PASSWORD as a Windows user variable first, or the automatic start cannot sign in to the broker.")
        raise SystemExit(0 if pc.autostart(o.autostart == "on", HERE / "run.py", options, f"{scheme}://localhost:{o.port}", o.cert) else 1)

    data.mkdir(parents=True, exist_ok=True)
    lock = pc.only_one(data)            # kept until the program ends
    if not lock:
        if o.auto:
            return                      # normal: Windows tries every minute in case it has stopped
        raise SystemExit(f"The tracker is already running. Open {scheme}://localhost:{o.port}")
    if o.auto:
        sys.stdout = sys.stderr = pc.Log(data / "server.log")
        print(time.strftime("%Y-%m-%d %H:%M:%S"), "Started by Windows")
    host = "127.0.0.1" if o.demo else o.host
    if o.demo:
        for f in data.glob("demo.db*"):         # the demo starts fresh every time
            f.unlink()
        print("Preparing the demo...", flush=True)
    db = DB(str(data / ("demo.db" if o.demo else "tracker.db")))
    world = demo.prepare(db) if o.demo else seed.seed(db)
    app = App(db, data, o.demo, o.auto)
    try:
        httpd = serve(app, host, o.port, o.cert, o.key)
    except OSError as e:
        raise SystemExit(f"Port {o.port} cannot be used ({e}). Another program may be using it. Try --port {o.port + 1}")
    app.start()
    if o.mqtt:
        mqtt_in.start(app, o.mqtt, o.mqtt_port, o.mqtt_topic, o.mqtt_user, os.environ.get("MQTT_PASSWORD"), o.mqtt_tls)
    if o.demo:
        demo.run(app, o.port, world)
    print(f"Open {scheme}://localhost:{o.port} on this computer", flush=True)
    if not o.demo and host == "0.0.0.0":
        try:
            print(f"On phones and other computers here: {scheme}://{socket.gethostbyname(socket.gethostname())}:{o.port}", flush=True)
        except OSError:
            pass
        if os.name == "nt" and not o.auto:
            print("It stops when this window closes. To start it with Windows instead: python run.py --autostart on", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        app.running = False


if __name__ == "__main__":
    main()
