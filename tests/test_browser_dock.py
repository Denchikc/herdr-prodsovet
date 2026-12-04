import importlib.util
from pathlib import Path
import sys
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
