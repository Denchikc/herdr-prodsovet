import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


HELPER = Path(__file__).resolve().parents[1] / "mods/prodsovet/agy-history.py"
RECENT = "00000000-0000-4000-8000-000000000001"
OLDER = "00000000-0000-4000-8000-000000000002"
DESKTOP = "00000000-0000-4000-8000-000000000003"
SUBAGENT = "00000000-0000-4000-8000-000000000004"
UNRELATED = "00000000-0000-4000-8000-000000000005"


class AgyHistory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "home # тест"
        self.home.mkdir()

    def database(self, folder):
        directory = self.home / ".gemini" / folder
        directory.mkdir(parents=True)
        path = directory / "conversation_summaries.db"
        db = sqlite3.connect(path)
        db.execute("PRAGMA journal_mode=WAL").fetchone()
        db.execute("""
            CREATE TABLE conversation_summaries (
                conversation_id TEXT PRIMARY KEY, title TEXT, workspace_uris TEXT,
                last_modified_time TEXT, parent_conversation_id TEXT, nesting_depth INTEGER,
                preview TEXT DEFAULT 'private transcript content'
            )
        """)
        return db

    def write(self, db, session_id, title, uris, time, parent="", depth=0):
        db.execute("""
            INSERT INTO conversation_summaries
                (conversation_id, title, workspace_uris, last_modified_time, parent_conversation_id, nesting_depth)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (session_id, title, json.dumps(uris), f"2026-01-01 00:00:{time:02d}+00:00", parent, depth))

    def list_history(self, cwd):
        result = subprocess.run([sys.executable, "-B", str(HELPER), cwd],
            env={**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home)},
            capture_output=True, text=True, check=True)
        return json.loads(result.stdout)

    def test_exact_workspace_and_latest_summary_across_both_stores(self):
        cwd = r"\\?\D:\Проект #1"
        url = "file:///d%3A/%D0%9F%D1%80%D0%BE%D0%B5%D0%BA%D1%82%20%231"
        cli = self.database("antigravity-cli")
        self.write(cli, RECENT, "Older duplicate", [url], 1)
        self.write(cli, OLDER, "CLI", [url], 2)
        self.write(cli, UNRELATED, "Other folder", [url + "/child", "ssh://host/d:/Проект%20%231"], 5)
        self.write(cli, "bad-id", "Malformed ID", [url], 6)
        cli.commit()
        cli.close()
        desktop = self.database("antigravity")
        self.write(desktop, RECENT, "Обновлённая тема", ["file:///elsewhere", url], 4)
        self.write(desktop, DESKTOP, "Desktop", [url], 3)
        self.write(desktop, SUBAGENT, "Child session", [url], 5, parent=RECENT, depth=1)
        desktop.commit()
        desktop.close()

        before = {path: path.read_bytes() for path in self.home.rglob("*.db*")}
        self.assertEqual(self.list_history(cwd), [
            {"id": RECENT, "title": "Обновлённая тема", "cwd": cwd},
            {"id": DESKTOP, "title": "Desktop", "cwd": cwd, "resumable": False},
            {"id": OLDER, "title": "CLI", "cwd": cwd},
        ])
        self.assertEqual({path: path.read_bytes() for path in self.home.rglob("*.db*")}, before)

    def test_open_wal_and_unc_workspace(self):
        cwd = r"\\?\UNC\Server\Share\Project"
        db = self.database("antigravity-cli")
        self.addCleanup(db.close)
        self.write(db, RECENT, "Active", ["file://server/share/Project"], 1)
        db.commit()
        self.assertEqual(self.list_history(cwd), [{"id": RECENT, "title": "Active", "cwd": cwd}])

    def test_missing_metadata(self):
        self.assertEqual(self.list_history("/somewhere"), [])
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
