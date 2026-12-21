"""Tests for phonectl. No Android hardware required: a fake adb is on PATH."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

from phonectl.act import packages as package_actions
from phonectl.analyze import device as device_inventory
from phonectl.analyze.packages import list_packages
from phonectl.core.adb import AdbClient, AdbCommandError
from phonectl.ui.server import PhonectlServer

BIN = Path(__file__).resolve().parent / "bin"


class FakeAdbMixin(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"PATH": f"{BIN}{os.pathsep}{os.environ['PATH']}"})
        env.start()
        self.addCleanup(env.stop)
        self.adb = AdbClient()


class AdbClientTest(FakeAdbMixin):
    def test_devices(self):
        devices = self.adb.devices()
        self.assertEqual(len(devices), 1)
        self.assertEqual(devices[0].serial, "FAKE123456")
        self.assertEqual(devices[0].model, "Fake_Phone")

    def test_unsupported_command_raises(self):
        with self.assertRaises(AdbCommandError):
            self.adb.run("nonsense")

    def test_ensure_device_hint_when_absent(self):
        with mock.patch.dict(os.environ, {"FAKE_ADB_STATE": "none"}):
            with self.assertRaises(AdbCommandError) as ctx:
                self.adb.ensure_device()
        self.assertIn("no Android device", str(ctx.exception))

    def test_screencap_returns_png(self):
        self.assertTrue(self.adb.screencap().startswith(b"\x89PNG\r\n\x1a\n"))


class AnalyzeTest(FakeAdbMixin):
    def test_overview(self):
        data = device_inventory.overview(self.adb)
        self.assertEqual(data["device"]["model"], "Fake_Phone")
        self.assertEqual(data["device"]["android"], "15")
        self.assertEqual(data["battery"]["level"], 87)
        self.assertEqual(data["battery"]["temperature_c"], 29.5)
        self.assertEqual(data["capabilities"]["shell_uid"], 2000)
        self.assertFalse(data["capabilities"]["root_shell"])
        self.assertEqual(data["storage"][0]["mount"], "/data")
        self.assertEqual(data["memory"]["total_mb"], 7584)

    def test_packages(self):
        packages = {p["name"]: p for p in list_packages(self.adb)}
        self.assertEqual(len(packages), 3)
        self.assertTrue(packages["com.fake.system"]["system"])
        self.assertTrue(packages["com.fake.disabled"]["disabled"])
        self.assertFalse(packages["com.fake.user"]["system"])

    def test_processes_sorted_by_rss(self):
        rows = device_inventory.processes(self.adb)
        self.assertEqual(rows[0]["name"], "com.fake.user")
        self.assertEqual(rows[0]["pid"], 1234)

    def test_props(self):
        data = device_inventory.props(self.adb)
        self.assertEqual(data["ro.product.model"], "Fake_Phone")


class ActionTest(FakeAdbMixin):
    def test_plan(self):
        planned = package_actions.plan("disable", "com.fake.user")
        self.assertEqual(planned["command"], "pm disable-user --user 0 com.fake.user")
        self.assertEqual(planned["reversible"], "pm enable com.fake.user")

    def test_rejects_shell_injection(self):
        with self.assertRaises(ValueError):
            package_actions.plan("disable", "com.fake; reboot")

    def test_requires_arm(self):
        with self.assertRaises(PermissionError):
            package_actions.execute(self.adb, "disable", "com.fake.user")

    def test_execute_writes_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit = Path(tmp) / "audit.jsonl"
            with mock.patch.object(package_actions, "AUDIT_LOG", audit):
                result = package_actions.execute(self.adb, "disable", "com.fake.user", armed=True)
            self.assertTrue(result["ok"])
            entry = json.loads(audit.read_text().splitlines()[0])
            self.assertEqual(entry["command"], "pm disable-user --user 0 com.fake.user")


class WebConsoleTest(FakeAdbMixin):
    def setUp(self):
        super().setUp()
        self.server = PhonectlServer(("127.0.0.1", 0), self.adb)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def fetch(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as response:
            return response.read()

    def post(self, path, payload):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return json.loads(urllib.request.urlopen(request, timeout=10).read())

    def test_index_page(self):
        self.assertIn(b"phonectl", self.fetch("/"))

    def test_state_endpoint(self):
        data = json.loads(self.fetch("/api/state"))
        self.assertEqual(data["device"]["model"], "Fake_Phone")

    def test_packages_endpoint(self):
        data = json.loads(self.fetch("/api/packages"))
        self.assertEqual(data["count"], 3)

    def test_logs_sse(self):
        body = self.fetch("/api/logs")
        self.assertIn(b"data:", body)
        self.assertIn(b"FakeTag", body)

    def test_shell_disarmed(self):
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            self.post("/api/shell", {"command": "getprop"})
        self.assertEqual(ctx.exception.code, 403)

    def test_shell_armed(self):
        result = self.post("/api/shell", {"command": "getprop", "armed": True})
        self.assertIn("ro.product.model", result["output"])
