from contextlib import closing
import importlib.util
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch


MOD = Path(__file__).resolve().parents[1] / "mods/prodsovet"
sys.path.insert(0, str(MOD))
spec = importlib.util.spec_from_file_location("command_cards", MOD / "command-cards.py")
cards = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cards)

THREAD = "01981234-abcd-7123-8123-123456789abc"
OTHER = "01981234-abcd-7123-8123-123456789abd"
BLOCK = "```powershell\r\n  $name = 'тест'\r\nWrite-Output $name `\r\n  -NoEnumerate\r\n```"
EXPECTED = [{"language": "powershell", "code": "  $name = 'тест'\r\nWrite-Output $name `\r\n  -NoEnumerate\r\n"}]


def message(text, *, role="assistant", phase="final_answer"):
    return {"type": "response_item", "payload": {
        "type": "message", "role": role, "phase": phase,
        "content": [{"type": "output_text", "text": text}],
    }}


class CommandCards(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        (self.home / "sessions").mkdir()
        self.rollout = self.home / "sessions" / "rollout.jsonl"

    def write_rollout(self, entries):
        entries = [{"type": "session_meta", "payload": {"id": THREAD}}] + entries
        self.rollout.write_bytes("\n".join(json.dumps(entry, ensure_ascii=False) for entry in entries).encode("utf-8"))

    def test_latest_relevant_final_preserves_code_and_ignores_other_roles(self):
        self.write_rollout([
            message("```sh\nolder\n```"), message("intro\n\n" + BLOCK),
            message("```text\nordinary output\n```"),
            message("```bash\nuser example\n```", role="user"),
            message("```bash\ncommentary example\n```", phase="commentary"),
            {"type": "response_item", "payload": {"type": "function_call_output", "output": "x" * 170_000}},
        ])
        with self.rollout.open("ab") as file:
            file.write(b'\n{"type":')
        self.assertEqual(cards.rollout_cards(self.rollout, THREAD), EXPECTED)
        self.assertEqual(cards.rollout_cards(self.rollout, OTHER), [])

    def test_only_top_level_closed_runnable_fences(self):
        markdown = "````text\n```ps1\nexample\n```\n````\n~~~Python\nprint('a')\n~~~~\n```sh\nunfinished"
        self.assertEqual(cards.runnable_blocks(markdown), [{"language": "python", "code": "print('a')\n"}])

    def test_legacy_final_needs_completion_event(self):
        self.write_rollout([
            message(BLOCK, phase=None),
            {"type": "event_msg", "payload": {"type": "task_complete", "last_agent_message": BLOCK}},
            message("```sh\nunfinished\n```", phase=None),
        ])
        self.assertEqual(cards.rollout_cards(self.rollout, THREAD), EXPECTED)

    def test_process_fallback_checks_lifetime_and_requires_unique_cli_thread(self):
        with closing(sqlite3.connect(self.home / "logs_2.sqlite")) as logs, logs:
            logs.execute("CREATE TABLE logs (thread_id, ts, ts_nanos, process_uuid)")
            logs.executemany("INSERT INTO logs VALUES (?, ?, ?, ?)", [
                (THREAD, 123, 501, "pid:42:current"),
                (OTHER, 123, 499, "pid:42:reused"),
                (OTHER, 123, 501, "pid:421:different"),
            ])
        with closing(sqlite3.connect(":memory:", uri=True)) as state:
            state.execute("CREATE TABLE threads (id, source, archived)")
            state.executemany("INSERT INTO threads VALUES (?, 'cli', 0)", [(THREAD,), (OTHER,)])
            state.commit()
            self.assertEqual(cards.process_thread(state, self.home, {42: (123, 500)}), THREAD)
            self.assertIsNone(cards.process_thread(state, self.home, {42: (123, 498)}))

    def test_explicit_thread_title_does_not_choose_other_threads_in_same_folder(self):
        with closing(sqlite3.connect(self.home / "state_5.sqlite")) as state, state:
            state.execute("CREATE TABLE threads (id, rollout_path, cwd, archived)")
            state.executemany("INSERT INTO threads VALUES (?, ?, ?, 0)", [
                (THREAD, str(self.rollout), str(self.home)),
                (OTHER, str(self.home / "sessions/other.jsonl"), str(self.home)),
            ])
        self.write_rollout([message(BLOCK)])
        terminal = {"state": "live", "title": "⠏ " + THREAD + " | project", "status": {"app": "codex"},
                    "foreground": {"name": "codex", "pid": 42, "cwd": str(self.home)}}
        with patch.object(cards, "get_terminal", return_value=terminal):
            self.assertEqual(cards.terminal_cards("t4", self.home), EXPECTED)
        with patch.object(cards, "get_terminal", side_effect=[terminal, {**terminal, "state": "closed"}]):
            self.assertEqual(cards.terminal_cards("t4", self.home), [])
        with patch.object(cards, "get_terminal") as get_terminal:
            self.assertEqual(cards.terminal_cards("remote/t4", self.home), [])
            get_terminal.assert_not_called()


if __name__ == "__main__":
    unittest.main()
