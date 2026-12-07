import importlib.util
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest


spec = importlib.util.spec_from_file_location(
    "browser_dock", Path(__file__).resolve().parents[1] / "mods" / "prodsovet" / "browser-dock.py"
)
dock = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dock)


class BrowserDockTests(unittest.TestCase):
    def test_physical_bounds_clip_to_client_and_include_frame(self):
        self.assertEqual(dock.outer_bounds((600, 50, 400, 900), (1200, 900), (-1300, 10), 1.25, (8, 0, 8, 8)),
                         (-558, 72, 466, 846))
        self.assertIsNone(dock.outer_bounds((700, 10, 10, 30), (1000, 500), (0, 0), 1.5, (0, 0, 0, 0)))

    def test_reject_protocols_and_invalid_bounds(self):
        self.assertEqual(dock.normalize_url("http://localhost:3000/path"), "http://localhost:3000/path")
        for url in ("file:///C:/Windows", "javascript:alert(1)", "https://user@example.com", "http://\nexample.com"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                dock.normalize_url(url)
        with self.assertRaises(ValueError):
            dock.validate_bounds({"x": 0, "y": 0, "width": float("nan"), "height": 10})
        with self.assertRaises(ValueError):
            dock.pipe_address(r"other\pipe")

    def test_automation_is_allowlisted_and_omits_ax_values(self):
        self.assertEqual(dock.automation_params("Page.navigate", {"url": "https://example.com/"}),
                         {"url": "https://example.com/"})
        for method, params in (
            ("Runtime.evaluate", {"expression": "document.cookie"}),
            ("Page.navigate", {"url": "file:///C:/Windows"}),
            ("Page.navigate", {"url": "https://example.com/", "frameId": "other"}),
            ("Input.dispatchKeyEvent", {"commands": ["copy"]}),
        ):
            with self.subTest(method=method), self.assertRaises(ValueError):
                dock.automation_params(method, params)
        self.assertEqual(dock.project_ax({"nodes": [{
            "nodeId": "1", "role": {"value": "textbox"}, "name": {"value": "Search"}, "value": {"value": "secret"},
        }]}), {"nodes": [{"nodeId": "1", "role": {"value": "textbox"}, "name": {"value": "Search"}}]})
        self.assertEqual(dock.automation_params("Input.dispatchKeyEvent", {"commands": ["selectAll"]}),
                         {"commands": ["selectAll"]})

    def test_automation_activity_renews_lease_but_status_does_not(self):
        panel = dock.Dock.__new__(dock.Dock)
        panel.hwnd = 1
        panel.error = None
        panel.lease = 0
        panel.visible = True
        panel.visibility_lease = dock.monotonic() - dock.VISIBLE_LEASE_SECONDS - 1
        panel.owns = lambda hwnd: hwnd == 1
        panel.cdp = SimpleNamespace(session="page", automation_error=None, automate=lambda *_: {})

        self.assertTrue(panel.request({"cmd": "status"})["automationReady"])
        self.assertEqual(panel.lease, 0)
        self.assertTrue(panel.request({"cmd": "cdp", "method": "Page.getLayoutMetrics"})["ok"])
        self.assertGreater(panel.lease, 0)
        self.assertFalse(panel.panel_visible())

    def test_only_same_host_can_replace_an_idle_session(self):
        panel = dock.Dock.__new__(dock.Dock)
        panel.host = 10
        panel.hwnd = 20
        panel.error = None
        panel.cdp = None
        panel.lease = dock.monotonic()

        self.assertFalse(panel.request({"cmd": "retire", "hostHwnd": 10})["ok"])
        panel.lease -= dock.STALE_SESSION_SECONDS + 1
        self.assertEqual(panel.request({"cmd": "status"})["state"], "ready")
        self.assertFalse(panel.request({"cmd": "retire", "hostHwnd": 11})["ok"])
        self.assertEqual(panel.request({"cmd": "retire", "hostHwnd": 10})["state"], "closed")

    @unittest.skipUnless(sys.platform == "win32", "Windows-only IPC and process lifetime")
    def test_closed_session_and_kill_on_close(self):
        from subprocess import DEVNULL, Popen
        from uuid import uuid4

        self.assertEqual(dock.run_request({"cmd": "sync", "browserId": uuid4().hex})["state"], "closed")
        job = dock.launch_job()
        child = Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=DEVNULL, stderr=DEVNULL)
        try:
            self.assertTrue(dock.assign_job(job, int(child._handle)))
            self.assertIsNone(child.poll())
        finally:
            dock.close_handle(job)
            try:
                child.wait(timeout=2)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()


if __name__ == "__main__":
    unittest.main()
