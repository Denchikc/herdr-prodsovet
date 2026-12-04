from contextlib import closing, ExitStack
import json
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


MODULES = Path(__file__).resolve().parents[1] / "mods/prodsovet"
with patch.object(sys, "path", [str(MODULES), *sys.path]):
    DELETE = runpy.run_path(str(MODULES / "project-history-delete.py"))

SELECTED = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"


class ProjectHistoryDelete(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.cwd = self.home / "Проект #1"
        self.cwd.mkdir()

    def store(self, name, selected_in=None, busy=False):
        root = self.home / name
        transcripts = root / "conversations"
        transcripts.mkdir(parents=True)
        database = root / "conversation_summaries.db"
        with closing(sqlite3.connect(database)) as db, db:
            db.executescript("""
                CREATE TABLE conversation_summaries (
                    conversation_id TEXT PRIMARY KEY, workspace_uris TEXT, parent_conversation_id TEXT,
                    nesting_depth INTEGER, status TEXT, not_fully_idle INTEGER
                );
                CREATE VIRTUAL TABLE conversations_fts USING fts5(conversation_id UNINDEXED, body);
                CREATE TABLE conversation_parents (conversation_id TEXT PRIMARY KEY, parent_id TEXT);
            """)
            for session, path in ((SELECTED, selected_in or self.cwd), (OTHER, self.home)):
                db.execute("INSERT INTO conversation_summaries VALUES (?, ?, '', 0, '', ?)",
                           (session, json.dumps([path.as_uri()]), int(busy and session == SELECTED)))
                db.execute("INSERT INTO conversations_fts VALUES (?, 'synthetic message')", (session,))
                db.execute("INSERT INTO conversation_parents VALUES (?, '')", (session,))
                (transcripts / f"{session}.db").write_bytes(session.encode())
        return database, transcripts

    def assert_store(self, database, transcripts, expected):
        with closing(sqlite3.connect(database)) as db:
            for table in ("conversation_summaries", "conversations_fts", "conversation_parents"):
                self.assertEqual({row[0] for row in db.execute(f"SELECT conversation_id FROM {table}")}, expected)
        self.assertEqual({p.name for p in transcripts.iterdir()}, {f"{session}.db" for session in expected})
        for session in expected:
            self.assertEqual((transcripts / f"{session}.db").read_bytes(), session.encode())

    def test_removes_selected_transcript_and_indexes_from_both_stores(self):
        stores = [self.store(name) for name in DELETE["AGY_STORES"]]
        DELETE["delete_agy"](self.home, str(self.cwd), SELECTED)
        for database, transcripts in stores:
            self.assert_store(database, transcripts, {OTHER})

    def test_rejects_unrelated_duplicate_or_active_conversation(self):
        for name, options in (("wrong workspace", {"selected_in": self.home}), ("active", {"busy": True})):
            with self.subTest(name=name), tempfile.TemporaryDirectory(dir=self.home) as temp:
                original_home = self.home
                self.home = Path(temp)
                try:
                    cli = self.store("antigravity-cli")
                    desktop = self.store("antigravity", **options)
                    with self.assertRaises(ValueError):
                        DELETE["delete_agy"](self.home, str(self.cwd), SELECTED)
                    for database, transcripts in (cli, desktop):
                        self.assert_store(database, transcripts, {SELECTED, OTHER})
                finally:
                    self.home = original_home

    def test_rolls_back_both_stores_and_restores_transcript_after_delete_failure(self):
        stores = [self.store(name) for name in DELETE["AGY_STORES"]]
        with closing(sqlite3.connect(stores[-1][0])) as db, db:
            db.execute("""
                CREATE TRIGGER prevent_delete BEFORE DELETE ON conversation_summaries
                BEGIN SELECT RAISE(ABORT, 'synthetic failure'); END
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            DELETE["delete_agy"](self.home, str(self.cwd), SELECTED)
        for database, transcripts in stores:
            self.assert_store(database, transcripts, {SELECTED, OTHER})

    def test_preserves_conversation_when_another_process_holds_presence_lock(self):
        database, transcripts = self.store("antigravity")
        with ExitStack() as locks:
            DELETE["lock_presence"](locks, database.parent, SELECTED)
            with self.assertRaisesRegex(ValueError, "active Antigravity"):
                DELETE["delete_agy"](self.home, str(self.cwd), SELECTED)
        self.assert_store(database, transcripts, {SELECTED, OTHER})

    def test_rejects_unresolved_codex_session_in_linked_thread_folder(self):
        worktree = self.home / "linked worktree"
        active = SimpleNamespace(active_terminals=lambda: {"t1": ("codex", str(worktree), None)})
        with patch.dict(sys.modules, {"project_live_history": active}):
            with self.assertRaisesRegex(ValueError, "active conversation"):
                DELETE["reject_active"]("codex", SELECTED, str(self.cwd), str(worktree))
            DELETE["reject_active"]("codex", SELECTED, str(self.cwd))


if __name__ == "__main__":
    unittest.main()
