import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from tracker import host

ROOT = Path(__file__).resolve().parent.parent
NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


class Host(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="tracker & test ")     # a space and an &, as in real folder names
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_only_one_copy_per_data_folder(self):
        first = host.only_one(self.dir)
        self.assertIsNotNone(first)
        self.assertIsNone(host.only_one(self.dir))
        first.close()
        again = host.only_one(self.dir)
        self.assertIsNotNone(again)
        again.close()

    def test_log_stays_small(self):
        log = host.Log(self.dir / "server.log", most=1000)
        for i in range(200):
            print(f"line {i} \u0928", file=log)
        log.f.close()
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["server.log", "server.old.log"])
        self.assertLess(sum(p.stat().st_size for p in self.dir.iterdir()), 2100)
        self.assertIn("line 199", (self.dir / "server.log").read_text(encoding="utf-8"))

    def test_nothing_to_back_up(self):
        with self.assertRaises(SystemExit):
            host.backup(self.dir, self.dir / "copy")
        self.assertEqual(list(self.dir.iterdir()), [])

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_exact_command_that_windows_starts(self):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        url, options = f"http://127.0.0.1:{port}", ["--port", str(port), "--host", "127.0.0.1", "--data", str(self.dir / "data")]
        task = ET.fromstring(host.task_xml(ROOT / "run.py", options, "S-1-5-18").split("?>", 1)[1])
        command, args, folder = (task.find(f".//t:{n}", NS).text for n in ("Command", "Arguments", "WorkingDirectory"))
        line = f'"{command}" {args}'
        p = subprocess.Popen(line, cwd=folder)
        try:
            for _ in range(60):
                if host.started_by_windows(url) is not None:
                    break
                time.sleep(.25)
            self.assertIs(host.started_by_windows(url), True)
            self.assertEqual(subprocess.run(line, cwd=folder, timeout=20).returncode, 0)     # the next minute: nothing to do
            by_hand = subprocess.run([sys.executable, str(ROOT / "run.py"), *options], capture_output=True, text=True, timeout=20)
            self.assertIn("already running", by_hand.stderr)
            self.assertEqual(by_hand.returncode, 1)
            subprocess.run([sys.executable, str(ROOT / "run.py"), *options, "--backup", str(self.dir / "copy")],
                           check=True, capture_output=True, timeout=20)
        finally:
            p.kill()
            p.wait()
        for copy, areas, plan in (("*/tracker.db", 6, "Restaurant"), ("*/lab/tracker.db", 4, "Lab")):      # both environments
            copy, = (self.dir / "copy").glob(copy)
            db = sqlite3.connect(copy)
            self.assertEqual(db.execute("SELECT COUNT(*),(SELECT name FROM plans) FROM zones").fetchone(), (areas, plan))
            db.close()
        self.assertIn("Started by Windows", (self.dir / "data" / "server.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
