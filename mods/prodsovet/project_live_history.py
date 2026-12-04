#!/usr/bin/env python3
"""Identify live local Codex and Antigravity conversations from process metadata."""
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
import sys

from history_paths import cwd_key


HERE = Path(__file__).resolve().parent
CARDS = runpy.run_path(str(HERE / "command-cards.py"))
from resolve import hc_command

ADDRESS = re.compile(r"t[0-9][a-z0-9]*")
PROVIDER = {"codex": "codex", "agy": "agy", "antigravity": "agy"}


def resumed_codex(argv):
    if not isinstance(argv, list) or not all(isinstance(arg, str) for arg in argv) or not argv:
        return None
    executable = Path(argv[0]).name.lower()
    if executable in {"node", "node.exe"} and len(argv) > 1 and Path(argv[1]).name.lower() == "codex.js":
        argv = argv[1:]
    elif executable not in {"codex", "codex.exe"}:
        return None
    if len(argv) >= 3 and argv[1] == "resume" and re.fullmatch(CARDS["UUID"], argv[2]):
        return argv[2].lower()
    return None


def windows_locks(pids, presence):
    """Use Restart Manager's read-only file-owner query."""
    import ctypes as c
    from ctypes import wintypes as w

    class Process(c.Structure):
        _fields_ = [("pid", w.DWORD), ("start", w.FILETIME)]

    class ProcessInfo(c.Structure):
        _fields_ = [("process", Process), ("name", w.WCHAR * 256), ("service", w.WCHAR * 64),
                    ("type", w.UINT), ("status", w.ULONG), ("session", w.DWORD), ("restartable", w.BOOL)]

    manager = c.WinDLL("Rstrtmgr")
    locks = {}
    for path in presence.glob("*.lock"):
        if not re.fullmatch(CARDS["UUID"], path.stem):
            continue
        session = w.DWORD()
        if manager.RmStartSession(c.byref(session), 0, c.create_unicode_buffer(33)):
            raise OSError("Could not open a Restart Manager session")
        try:
            resources = (c.c_wchar_p * 1)(str(path))
            if manager.RmRegisterResources(session, 1, resources, 0, None, 0, None):
                raise OSError("Could not register the Antigravity lock")
            needed, count, reasons = w.UINT(), w.UINT(), w.DWORD()
            status = manager.RmGetList(session, c.byref(needed), c.byref(count), None, c.byref(reasons))
            if status == 0:
                continue
            if status != 234:  # ERROR_MORE_DATA
                raise OSError("Could not query the Antigravity lock owner")
            count.value = needed.value
            owners = (ProcessInfo * count.value)()
            if manager.RmGetList(session, c.byref(needed), c.byref(count), owners, c.byref(reasons)):
                raise OSError("The Antigravity lock owner changed during lookup")
            for owner in owners[:count.value]:
                pid = owner.process.pid
                if pid in pids:
                    locks.setdefault(pid, set()).add(path.stem.lower())
        finally:
            manager.RmEndSession(session)
    return locks


def agy_locks(pids, presence):
    if not pids:
        return {}
    if CARDS["WINDOWS"]:
        return windows_locks(pids, presence)
    titles = runpy.run_path(str(HERE / "antigravity-titles.py"))
    locks = titles["locks_for_pids"]([str(pid) for pid in pids], presence)
    return {int(pid): ids for pid, ids in locks.items()}


def local_agents():
    result = subprocess.run([hc_command(), "ls", "--json"], check=True, capture_output=True,
                            encoding="utf-8", timeout=8)
    rows = json.loads(result.stdout)["terminals"]
    if not isinstance(rows, list):
        raise ValueError("Invalid terminal listing")
    return {
        row["address"]: (PROVIDER[row["agent"]], row.get("cwd"))
        for row in rows
        if row["state"] == "live" and ADDRESS.fullmatch(row["address"]) and row.get("agent") in PROVIDER
    }


def active_terminals():
    """Return {address: (provider, cwd, id)}. A missing id means fail closed."""
    agents = local_agents()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
    live = {}
    pids = {}
    for address, (provider, cwd) in agents.items():
        terminal = CARDS["get_terminal"](address)
        fg = terminal.get("foreground") or {}
        folder = fg.get("cwd") if cwd_key(fg.get("cwd")) else cwd
        sid = None
        if terminal.get("state") == "live" and PROVIDER.get((terminal.get("status") or {}).get("app")) == provider:
            if provider == "codex":
                try:
                    selected = CARDS["selected_thread"](home, terminal, resumed_codex(fg.get("argv")))
                    if selected:
                        sid = selected[1]
                except (OSError, ValueError, sqlite3.Error):
                    pass
            elif isinstance(fg.get("pid"), int) and fg["pid"] > 0:
                pids[address] = fg["pid"]
        live[address] = (provider, folder, sid)

    try:
        locks = agy_locks(set(pids.values()), Path.home() / ".gemini/antigravity-cli/presence")
    except (OSError, subprocess.SubprocessError):
        locks = {}
    for address, pid in pids.items():
        ids = locks.get(pid, set())
        if len(ids) == 1:
            provider, cwd, _ = live[address]
            live[address] = (provider, cwd, next(iter(ids)))
    if local_agents() != agents:
        raise ValueError("Active terminal list changed during lookup")
    return live


if __name__ == "__main__":
    try:
        print(json.dumps({address: sid for address, (_, _, sid) in active_terminals().items()}))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        sys.exit("Could not identify live local conversations.")
