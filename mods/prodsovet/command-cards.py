#!/usr/bin/env python3
"""Read runnable code blocks from the selected local Codex terminal's latest applicable reply."""
import argparse
from contextlib import closing
from io import StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time

from history_paths import cwd_key

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "session_fork"))
from resolve import CODEX_PROGRAMS, UUID, WINDOWS, codex_id, get_terminal, windows_parents


RUNNABLE_LANGUAGES = set("""
    bash sh shell shellscript zsh fish ksh dash ash nu nushell powershell pwsh ps1 ps cmd bat batch dos
    python python3 py javascript js node nodejs typescript ts ruby rb perl php lua r julia go rust rs
    c cpp c++ csharp cs java kotlin scala swift elixir exs groovy awk sed sql make makefile
""".split())
FENCE = re.compile(r" {0,3}(?P<fence>`{3,}|~{3,})(?P<info>[^\r\n]*)")


def runnable_blocks(message):
    """Track every fence so output examples cannot supply nested commands."""
    cards = []
    marker = ""
    language = ""
    code = []
    for line in StringIO(message, newline=""):
        fence = FENCE.fullmatch(line.rstrip("\r\n"))
        if marker:
            if fence and fence["fence"].startswith(marker) and not fence["info"].strip():
                if language in RUNNABLE_LANGUAGES and (content := "".join(code)).strip():
                    cards.append({"language": language, "code": content})
                marker = ""
                code.clear()
            elif language in RUNNABLE_LANGUAGES:
                code.append(line)
        elif fence and not (fence["fence"].startswith("`") and "`" in fence["info"]):
            marker = fence["fence"]
            language = (fence["info"].lower().split() or [""])[0]
    return cards


def reversed_lines(file):
    """Read recent JSONL records without loading the whole rollout into memory."""
    position = file.seek(0, os.SEEK_END)
    chunks = []
    while position:
        size = min(position, 65536)
        position -= size
        file.seek(position)
        lines = file.read(size).split(b"\n")
        if len(lines) == 1:
            chunks.append(lines[0])
            continue
        chunks.append(lines.pop())
        yield b"".join(reversed(chunks))
        yield from reversed(lines[1:])
        chunks = [lines[0]]
    yield b"".join(reversed(chunks))


def rollout_cards(path, thread):
    with path.open("rb") as file:
        meta = json.loads(file.readline())
        if not isinstance(meta, dict) or meta.get("type") != "session_meta":
            return []
        header = meta.get("payload")
        if not isinstance(header, dict) or header.get("id") != thread:
            return []
        completed_message = None
        for line in reversed_lines(file):
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # The last record may still be getting written.
            if not isinstance(entry, dict) or not isinstance(item := entry.get("payload"), dict):
                continue
            if entry.get("type") == "event_msg":
                if item.get("type") == "task_complete":
                    completed_message = item.get("last_agent_message")
                elif item.get("type") == "task_started":
                    completed_message = None
                continue
            if entry.get("type") != "response_item" or item.get("type") != "message" or item.get("role") != "assistant":
                continue
            message = "".join(
                part["text"] for part in item.get("content") or []
                if isinstance(part, dict) and part.get("type") == "output_text" and isinstance(part.get("text"), str)
            )
            phase = item.get("phase")
            # Older rollouts have no phase. The completion event confirms the final text.
            if (phase == "final_answer" or (phase is None and message == completed_message)) and (cards := runnable_blocks(message)):
                return cards
    return []


def database(home, prefix):
    versions = [
        (int(match[1]), path) for path in home.glob(f"{prefix}_*.sqlite")
        if (match := re.fullmatch(fr"{prefix}_(\d+)\.sqlite", path.name)) and path.is_file()
    ]
    return max(versions)[1].as_uri() + "?mode=ro" if versions else None


def windows_codex_processes(root_pid):
    """Find actual Codex processes below the pane launcher, using process metadata only."""
    import ctypes
    from ctypes import wintypes

    parents = windows_parents()
    if root_pid not in parents:
        return {}
    children = {}
    for pid, parent in parents.items():
        children.setdefault(parent, []).append(pid)
    pending = [(root_pid, 0)]
    seen = set()
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    started = {}
    while pending:
        pid, parent_creation = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        if not (handle := kernel.OpenProcess(0x1000, False, pid)):  # PROCESS_QUERY_LIMITED_INFORMATION
            continue
        try:
            times = [wintypes.FILETIME() for _ in range(4)]
            if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in times)):
                continue
            creation = (times[0].dwHighDateTime << 32) + times[0].dwLowDateTime
            if creation < parent_creation:
                continue  # A reused launcher PID can have older orphaned processes.
            pending.extend((child, creation) for child in children.get(pid, []))
            name = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(name))
            if kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)) and Path(name.value).name.lower() == "codex.exe":
                started[pid] = divmod((creation - 116444736000000000) * 100, 1_000_000_000)
        finally:
            kernel.CloseHandle(handle)
    return started


def process_thread(state, home, processes, fallback=None):
    if not processes or not (logs := database(home, "logs")):
        return None
    state.execute("ATTACH DATABASE ? AS codex_logs", (logs,))
    deadline = time.monotonic() + 2
    threads = set()
    state.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
    try:
        for pid, (seconds, nanos) in processes.items():
            rows = state.execute("""
                SELECT DISTINCT threads.id FROM codex_logs.logs
                JOIN threads ON threads.id = logs.thread_id
                WHERE threads.source = 'cli' AND threads.archived = 0
                    AND (logs.ts, logs.ts_nanos) >= (?, ?)
                    AND logs.process_uuid >= ? AND logs.process_uuid < ?
                LIMIT 2
            """, (seconds, nanos, f"pid:{pid}:", f"pid:{pid};"))
            threads.update(thread for thread, in rows)
            if len(threads) > 1:
                return None
    finally:
        state.set_progress_handler(None, 0)
        state.execute("DETACH DATABASE codex_logs")
    return next(iter(threads), fallback)


def selected_thread(home, terminal, resume_thread=None):
    fg = terminal.get("foreground") or {}
    status = terminal.get("status") or {}
    folder = cwd_key(fg.get("cwd"))
    if (terminal.get("state") != "live" or status.get("app") != "codex" or not folder
            or not isinstance(fg.get("pid"), int) or fg["pid"] <= 0
            or Path(fg.get("name") or "").name.lower() not in CODEX_PROGRAMS):
        return None
    state = database(home, "state")
    if not state:
        return None
    # The TUI may prepend a status glyph to the configured title items.
    title = re.sub(r"^[^\w]+", "", terminal.get("title") or "")
    try:
        thread = codex_id(title)
    except ValueError:
        thread = None
    with closing(sqlite3.connect(state, uri=True, timeout=1)) as conn:
        if not thread and WINDOWS:
            # shortcut: the PID-to-thread log fallback currently supports Windows, extend it for other systems when needed.
            thread = process_thread(conn, home, windows_codex_processes(fg["pid"]), resume_thread)
        if not thread or not re.fullmatch(UUID, thread):
            return None
        row = conn.execute("SELECT rollout_path, cwd FROM threads WHERE id = ? AND archived = 0", (thread.lower(),)).fetchone()
    if not row or cwd_key(row[1]) != folder:
        return None
    return fg["pid"], thread.lower(), row[0]


def selected_rollout(home, terminal):
    selected = selected_thread(home, terminal)
    if not selected or not selected[2]:
        return None
    pid, thread, rollout = selected
    path = Path(rollout).resolve(strict=True)
    if path.suffix == ".jsonl" and path.is_relative_to(home / "sessions"):
        return pid, thread, path
    return None


def terminal_cards(address, home):
    if not re.fullmatch(r"t[0-9][a-z0-9]*", address):
        return []
    before = selected_rollout(home, get_terminal(address))
    if not before:
        return []
    _, thread, path = before
    cards = rollout_cards(path, thread)
    if cards and selected_rollout(home, get_terminal(address)) == before:
        return cards
    return []


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    args = parser.parse_args()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        print(json.dumps(terminal_cards(args.address, home), ensure_ascii=False))
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
        parser.exit(1, "Could not read local Codex command cards.\n")
