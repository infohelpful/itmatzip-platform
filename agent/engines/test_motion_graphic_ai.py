import json
import os
import tempfile
import time
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

from engines import motion_graphic as mg
from engines import motion_graphic_ai as mai


def row(**kw):
    return {"id": "claude", "installed": True, "configured": True, "logged_in": True, **kw}


class ConnectionStateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp.name}), mock.patch.object(mai, "_probes", {}),
                  mock.patch.object(mai, "_probing", set()), mock.patch.object(mai, "_status_cache", (0.0, None)),
                  mock.patch.object(mai, "_status_checked", False), mock.patch.object(mai, "_status_refreshing", False)):
            p.start()
            self.addCleanup(p.stop)

    def state(self, checked=True, **kw):
        return mai._connection_state(row(**kw), checked)[0]

    def test_each_problem_has_its_own_state(self):
        self.assertEqual(self.state(), "ready")
        self.assertEqual(self.state(installed=False), "not_installed")
        self.assertEqual(self.state(configured=False), "not_configured")
        self.assertEqual(self.state(logged_in=False), "login_required")
        self.assertEqual(self.state(checked=False, configured=None), "checking")
        self.assertEqual(self.state(configured=None), "unknown")

    def test_unknown_login_needs_a_probe_and_failures_expire(self):
        self.assertEqual(self.state(id="antigravity", logged_in=None), "unverified")
        mai._probes["antigravity"] = {"at": time.time(), "state": "ready"}
        self.assertEqual(self.state(id="antigravity", logged_in=None), "ready")
        mai._probes["claude"] = {"at": time.time(), "state": "quota"}
        self.assertEqual(self.state(), "quota")
        mai._probes["claude"]["at"] -= mai._PROBE_FAIL_SEC + 1
        self.assertEqual(self.state(), "ready")

    def test_failure_text(self):
        self.assertEqual(mai.classify_failure("You've hit your usage limit"), "quota")
        self.assertEqual(mai.classify_failure("RESOURCE_EXHAUSTED"), "quota")
        self.assertEqual(mai.classify_failure("Not logged in. Please run /login"), "login_required")
        self.assertEqual(mai.classify_failure("Error: authentication failed"), "login_required")
        self.assertEqual(mai.classify_failure("author not found"), "error")

    def test_failed_check_keeps_last_state_and_restart_reuses_it(self):
        good = [row(id=c) for c in mai.CLIENTS]
        with mock.patch.object(mai, "_fetch_status", return_value=good):
            mai._refresh_status()
        with mock.patch.object(mai, "_fetch_status", return_value=None):
            mai._refresh_status()
        self.assertEqual({c["state"] for c in mai.clients_status()}, {"ready"})
        mai._status_cache, mai._status_checked = (0.0, None), False   # 에이전트를 다시 켠 상황
        with mock.patch.object(mai.threading, "Thread"):
            self.assertEqual({c["state"] for c in mai.clients_status()}, {"ready"})
        saved = mai._saved_file()
        data = json.loads(saved.read_text(encoding="utf-8"))
        data["at"] -= mai._SAVED_MAX_AGE_SEC + 1
        saved.write_text(json.dumps(data), encoding="utf-8")
        self.assertIsNone(mai._load_saved())

    def test_design_is_blocked_only_when_surely_unusable(self):
        for state, blocked in (("not_configured", True), ("login_required", True), ("quota", True),
                               ("checking", False), ("ready", False)):
            with mock.patch.object(mai, "clients_status", return_value=[{"id": "claude", "name": "Claude Code", "state": state}]):
                if blocked:
                    self.assertRaises(RuntimeError, mai.require_connected, "claude")
                else:
                    mai.require_connected("claude")

    def test_install_stops_early_without_disk_space(self):
        usage = namedtuple("usage", "total used free")(10, 9, 500 * 1024 ** 2)
        with mock.patch.object(mg, "runtime_root", return_value=Path(self.tmp.name) / "rt"), \
                mock.patch.object(mg.shutil, "disk_usage", return_value=usage), \
                mock.patch.object(mg, "ensure_ffmpeg") as ffmpeg:
            with self.assertRaisesRegex(RuntimeError, "디스크 공간"):
                mg.prepare(lambda *a: None)
            ffmpeg.assert_not_called()


if __name__ == "__main__":
    unittest.main()
