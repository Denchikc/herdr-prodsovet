import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "mods/prodsovet"))
import project_live_history as history


THREAD = "01981234-abcd-7123-8123-123456789abc"
OTHER = "01981234-abcd-7123-8123-123456789abd"


class LiveHistory(unittest.TestCase):
    def test_resume_needs_exact_foreground_command_and_uuid(self):
        self.assertEqual(history.resumed_codex(["node.exe", "codex.js", "resume", THREAD]), THREAD)
        self.assertIsNone(history.resumed_codex(["node.exe", "other.js", "resume", THREAD]))
        self.assertIsNone(history.resumed_codex(["codex", "resume", THREAD[:23]]))

    def test_enumerates_only_local_live_agents(self):
        result = CompletedProcess([], 0, json.dumps({"terminals": [
            {"address": "t4", "agent": "codex", "state": "live", "cwd": "/project"},
            {"address": "other/t5", "agent": "codex", "state": "live"},
            {"address": "t6", "agent": "antigravity", "state": "finished"},
            {"address": "t7", "agent": "pwsh", "state": "live"},
        ]}))
        with patch.object(history, "hc_command", return_value="hc"), patch.object(history.subprocess, "run", return_value=result):
            self.assertEqual(history.local_agents(), {"t4": ("codex", "/project")})

    def test_unresolved_provider_keeps_its_terminal_and_workspace(self):
        def terminal(address):
            app = "codex" if address == "t4" else "antigravity"
            return {"state": "live", "status": {"app": app}, "foreground": {"cwd": "/project", "pid": 100}}

        candidates = {"t4": ("codex", "/project"), "t6": ("agy", "/project")}
        card_helpers = {"get_terminal": terminal, "selected_thread": lambda *_: (99, THREAD, None)}
        with patch.object(history, "local_agents", return_value=candidates), patch.dict(history.CARDS, card_helpers):
            with patch.object(history, "agy_locks", return_value={100: {THREAD, OTHER}}):
                self.assertEqual(history.active_terminals(), {
                    "t4": ("codex", "/project", THREAD), "t6": ("agy", "/project", None),
                })
            with patch.object(history, "agy_locks", return_value={100: {OTHER}}):
                self.assertEqual(history.active_terminals()["t6"], ("agy", "/project", OTHER))


if __name__ == "__main__":
    unittest.main()
