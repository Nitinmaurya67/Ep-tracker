"""Running on the server PC: one copy at a time, a log file, backups, and starting with Windows."""
import csv
import json
import os
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

TASK = "Staff tracker"


def address():
    """This PC's address in the local network. A PC with Hyper-V, WSL or Docker has more than one: the one that leads out counts."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))         # sends nothing, only picks the way
            return s.getsockname()[0]
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "SERVER-ADDRESS"


def only_one(folder):
    """Return a lock that lasts as long as this program, or None if another copy already uses this data folder.

    Two copies on one database would record everything twice.
    """
    f = open(Path(folder) / "running.lock", "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


class Log:
    """Where a program without a window prints. Keeps the newest one to two megabytes."""
    def __init__(self, path, most=1_000_000):
        self.path, self.most, self.lock = Path(path), most, threading.Lock()
        self.f = open(self.path, "a", encoding="utf-8", errors="replace")

    def write(self, text):
        with self.lock:
            if self.f.tell() > self.most:
                self.f.close()
                try:
                    os.replace(self.path, self.path.with_suffix(".old.log"))
                except OSError:
                    pass                        # somebody has it open: start this one over instead
                self.f = open(self.path, "w", encoding="utf-8", errors="replace")
            self.f.write(text)
            self.f.flush()
        return len(text)

    def flush(self):
        pass


def backup(data, folder):
    """Copy the database and floor plans, also those of the lab. Safe while the tracker is running, unlike copying by hand."""
    if not (Path(data) / "tracker.db").is_file():
        raise SystemExit(f"There is nothing to back up yet in {data}.")
    to = Path(folder) / time.strftime("staff-tracker-%Y-%m-%d-%H%M%S")
    _copy(Path(data), to)
    if (Path(data) / "lab" / "tracker.db").is_file():
        _copy(Path(data) / "lab", to / "lab")
    print(f"Backed up to {to}")
    return to


def _copy(data, to):
    to.mkdir(parents=True)
    a, b = sqlite3.connect(data / "tracker.db"), sqlite3.connect(to / "tracker.db")
    try:
        a.backup(b)
    finally:
        a.close()
        b.close()
    if (data / "plans").is_dir():
        shutil.copytree(data / "plans", to / "plans")


# ---------- start with Windows ----------
def task_xml(script, options, user):
    """The Task Scheduler entry.

    It runs before anyone signs in, as the given user and with normal rights. The one-minute trigger does nothing
    while the tracker is running and brings it back if it ever stops.
    """
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Starts the staff tracker with Windows, and again if it stops.</Description></RegistrationInfo>
  <Triggers>
    <BootTrigger><Enabled>true</Enabled></BootTrigger>
    <TimeTrigger>
      <Repetition><Interval>PT1M</Interval></Repetition>
      <StartBoundary>2026-01-01T00:00:00</StartBoundary>
    </TimeTrigger>
  </Triggers>
  <Principals><Principal id="owner">
    <UserId>{escape(user)}</UserId><LogonType>S4U</LogonType><RunLevel>LeastPrivilege</RunLevel>
  </Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
  </Settings>
  <Actions Context="owner"><Exec>
    <Command>{escape(sys.executable)}</Command>
    <Arguments>{escape(subprocess.list2cmdline([str(script), "--auto", *options]))}</Arguments>
    <WorkingDirectory>{escape(str(Path(script).parent))}</WorkingDirectory>
  </Exec></Actions>
</Task>
"""


def _system(name):
    return str(Path(os.environ["SystemRoot"]) / "System32" / name)      # never whatever else is called that on the PATH


def user_id():
    out = subprocess.run([_system("whoami.exe"), "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=True)
    return next(csv.reader([out.stdout.strip()]))[1]


def run_elevated(line, verb="RunAs"):
    """Run a command line as administrator; Windows asks the person at the screen. Returns (worked, output)."""
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.txt"
        script = ("$p = Start-Process -FilePath $env:TRACKER_EXE -ArgumentList $env:TRACKER_ARGS "
                  "-Verb $env:TRACKER_VERB -WindowStyle Hidden -Wait -PassThru -ErrorAction Stop; exit $p.ExitCode")
        done = subprocess.run([_system(r"WindowsPowerShell\v1.0\powershell.exe"), "-NoProfile", "-Command", script],
                              env={**os.environ, "TRACKER_EXE": _system("cmd.exe"), "TRACKER_VERB": verb,
                                   "TRACKER_ARGS": f'/s /c "({line}) > "{out}" 2>&1"'}, capture_output=True)
        said = out.read_bytes().decode("mbcs", "replace").strip() if out.is_file() else ""
        return done.returncode == 0, said


def autostart(on, script, options, url, cert=None):
    """Turn starting with Windows on or off. Returns True when it worked."""
    if os.name != "nt":
        raise SystemExit("This command is for Windows. On Linux, start run.py from a systemd service instead.")
    tool = f'"{_system("schtasks.exe")}"'
    if not on:
        ok, said = run_elevated(f'{tool} /End /TN "{TASK}" & {tool} /Delete /TN "{TASK}" /F')
        print("Auto-start is off and the tracker is stopped. Start it by hand with: python run.py" if ok else
              f"Auto-start was not changed. {said or 'Windows needs an administrator to say yes.'}")
        return ok
    with tempfile.TemporaryDirectory() as tmp:
        xml = Path(tmp) / "task.xml"
        xml.write_text(task_xml(script, options, user_id()), encoding="utf-16")
        print("Windows will ask for permission. Choose Yes.", flush=True)
        ok, said = run_elevated(f'{tool} /End /TN "{TASK}" & {tool} /Create /TN "{TASK}" /XML "{xml}" /F && {tool} /Run /TN "{TASK}"')
    if not ok:
        print(f"Auto-start was not set up. {said or 'Windows needs an administrator to say yes.'}")
        return False
    print("Set up. Checking that it really starts...", flush=True)
    started = None
    for _ in range(40):
        time.sleep(1)
        started = started_by_windows(url, cert)
        if started is not None:
            break
    if started:
        print(f"Done. The tracker now starts with Windows, even before anyone signs in, and is running: {url}\n"
              "To turn this off: python run.py --autostart off")
    elif started is False:
        print("Auto-start is on, but the tracker is also running in another window. Close that window. "
              "Windows takes over within a minute.")
    else:
        print(f"Auto-start is set up, but the tracker did not start. Look in data\\server.log, and at '{TASK}' in Task Scheduler.")
    return started is not None


def started_by_windows(url, cert=None):
    """True or False from the running tracker, or None if nothing answers there."""
    trust = None
    if cert:            # accept exactly our own certificate, which is rarely issued for the name "localhost"
        trust = ssl.create_default_context(cafile=cert)
        trust.check_hostname = False
        trust.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    try:
        with urllib.request.urlopen(url + "/api/me", timeout=2, context=trust) as r:
            return bool(json.load(r).get("auto"))
    except (OSError, ValueError):
        return None
