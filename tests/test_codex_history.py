import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest


HELPER = Path(__file__).resolve().parents[1] / "mods/prodsovet/codex-history.py"


class CodexHistory(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / "codex home # тест"
        self.home.mkdir()

    def database(self, version, extra=""):
        path = self.home / f"state_{version}.sqlite"
        connection = sqlite3.connect(path)
        self.addCleanup(connection.close)
        connection.execute(f"""
            CREATE TABLE threads (
                id TEXT PRIMARY KEY, title TEXT, cwd TEXT, updated_at INTEGER,
                source TEXT, archived INTEGER {extra}
            )
        """)
        return connection

    def list_history(self, cwd):
        result = subprocess.run(
            [sys.executable, str(HELPER), cwd],
            env={**os.environ, "CODEX_HOME": str(self.home)},
            capture_output=True, text=True, check=True,
        )
        return json.loads(result.stdout)

    def test_recent_local_threads_match_exact_normalized_cwd(self):
        old = self.database(9)
        old.execute("INSERT INTO threads VALUES ('older-db', 'Older database', 'D:/Проект', 100, 'cli', 0)")
        old.commit()
        (self.home / "state_99-backup.sqlite").write_text("Ignore backup", encoding="utf-8")
        current = self.database(10)
        extended = r"\\?\D:\Проект"
        current.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?)", [
            ("newest", "Новый разговор", extended, 20, "cli", 0),
            ("earlier", "Earlier", "d:/Проект/", 10, "vscode", 0),
            ("archived", "Archived", extended, 30, "cli", 1),
            ("subagent", "Agent", extended, 30, '{"subagent":{"thread_spawn":{}}}', 0),
            ("child-folder", "Child", "D:/Проект/child", 30, "cli", 0),
            ("neighbor-folder", "Neighbor", "D:/Проект2", 30, "cli", 0),
            ("unrelated", "Unrelated", "/Проект", 30, "cli", 0),
        ])
        current.commit()
        before = {path.name: path.read_bytes() for path in self.home.iterdir()}
        self.assertEqual(self.list_history("d:/проект/one/.."), [
            {"id": "newest", "title": "Новый разговор", "cwd": extended},
            {"id": "earlier", "title": "Earlier", "cwd": "d:/Проект/"},
        ])
        self.assertEqual({path.name: path.read_bytes() for path in self.home.iterdir()}, before)

    def test_project_membership_and_recent_commits_from_wal(self):
        current = self.database(5, ", project_id TEXT, name TEXT, recency_at_ms INTEGER, attached_thread_parent_id TEXT")
        current.execute("PRAGMA journal_mode=WAL").fetchone()
        current.execute("CREATE TABLE project_roots (project_id TEXT, path TEXT)")
        current.executemany("INSERT INTO project_roots VALUES (?, ?)", [
            ("local", r"\\?\UNC\Server\Share\Project"),
            ("local", r"\\server\share\project"),
            ("other", r"\\server\share\project2"),
        ])
        root = r"\\server\share\project"
        current.executemany("INSERT INTO threads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            ("linked", "Generated", "/worktree", 1, "vscode", 0, "local", "Renamed", 30_000, None),
            ("direct", "Generated", root, 20, "cli", 0, None, " ", 0, None),
            ("attached", "Attached", root, 100, "cli", 0, "local", "Attached", 100_000, "linked"),
            ("other", "Other", "/worktree", 100, "vscode", 0, "other", "Other", 100_000, None),
        ])
        current.commit()
        self.assertEqual(self.list_history(root), [
            {"id": "linked", "title": "Renamed", "cwd": "/worktree"},
            {"id": "direct", "title": "Generated", "cwd": root},
        ])

    def test_no_local_database(self):
        self.assertEqual(self.list_history("/work/project"), [])
        self.assertEqual(list(self.home.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
