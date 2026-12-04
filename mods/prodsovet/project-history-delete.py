#!/usr/bin/env python3
"""Permanently delete a selected local conversation."""
import argparse
from contextlib import closing, ExitStack
import errno
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
from uuid import UUID, uuid4

from history_paths import cwd_key


HERE = Path(__file__).resolve().parent
AGY_STORES = ("antigravity-cli", "antigravity")


def delete_codex(home, cwd, session_id):
    history = runpy.run_path(str(HERE / "codex-history.py"))["history"]
    selected = next((row for row in history(home, cwd) if row["id"] == session_id), None)
    if selected is None:
        raise ValueError("Conversation does not belong to this project's Codex history.")
    reject_active("codex", session_id, cwd, selected["cwd"])
    command = shutil.which("codex.exe" if os.name == "nt" else "codex")
    if command is None and os.name == "nt":
        command = shutil.which("codex.cmd")
    if command is None:
        raise ValueError("Codex CLI was not found.")
    result = subprocess.run(
        [command, "delete", "--force", session_id],
        env={**os.environ, "CODEX_HOME": str(home.absolute())},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
    )
    if result.returncode:
        raise ValueError("Codex could not delete the conversation. Close it and check that Codex supports delete.")
    if any(row["id"] == session_id for row in history(home, cwd)):
        raise ValueError("Codex still lists this conversation after deletion.")


def store_file(root, path):
    if path.resolve() != path.absolute() or root.resolve() != root.absolute():
        raise ValueError("Antigravity history contains a redirected storage path.")
    return path


def agy_rows(connection, index, session_id):
    return connection.execute(f"""
        SELECT workspace_uris, parent_conversation_id, nesting_depth, status, not_fully_idle
        FROM {index}.conversation_summaries WHERE LOWER(conversation_id) = ?
    """, (session_id,)).fetchall()


def lock_presence(locks, root, session_id):
    path = store_file(root, root / "presence" / (session_id + ".lock"))
    path.parent.mkdir(exist_ok=True)
    lock = locks.enter_context(path.open("a+b"))
    lock.seek(0)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
            raise ValueError("Close the active Antigravity conversation before deleting it.") from error
        raise


def delete_agy(home, cwd, session_id):
    has_workspace = runpy.run_path(str(HERE / "agy-history.py"))["has_workspace"]
    key = cwd_key(cwd)
    roots = [home / folder for folder in AGY_STORES]
    staged = []
    committed = False
    with ExitStack() as locks:
        try:
            with closing(sqlite3.connect(":memory:", uri=True, timeout=2)) as connection, connection:
                indexes = []
                for root in roots:
                    database = store_file(root, root / "conversation_summaries.db")
                    if database.is_file():
                        index = f"store{len(indexes)}"
                        connection.execute(f"ATTACH DATABASE ? AS {index}", (database.absolute().as_uri() + "?mode=rw",))
                        indexes.append(index)

                connection.execute("BEGIN IMMEDIATE")
                rows = [row for index in indexes for row in agy_rows(connection, index, session_id)]
                if not rows or any(parent or depth or not has_workspace(workspaces, key)
                                   for workspaces, parent, depth, _, _ in rows):
                    raise ValueError("Conversation does not belong to this project's Antigravity history.")
                if any(busy or status not in ("", "CASCADE_RUN_STATUS_IDLE") for _, _, _, status, busy in rows):
                    raise ValueError("Close the active Antigravity conversation before deleting it.")

                for root in roots:
                    if root.is_dir():
                        lock_presence(locks, root, session_id)
                for root in roots:
                    paths = [
                        *(root / folder / (session_id + suffix)
                          for folder in ("conversations", "conversations_precompact")
                          for suffix in (".db", ".db-wal", ".db-shm", ".db-journal", ".pb")),
                        root / "annotations" / (session_id + ".pbtxt"),
                        root / "chapter_titles" / (session_id + ".pb"),
                    ]
                    for path in paths:
                        store_file(root, path)
                        if path.is_file():
                            pending = path.with_name(f".{path.name}.{uuid4().hex}.deleting")
                            path.rename(pending)
                            staged.append((path, pending))

                for index in indexes:
                    tables = {row[0] for row in connection.execute(f"SELECT name FROM {index}.sqlite_master WHERE type = 'table'")}
                    for table in ("conversation_summaries", "conversations_fts", "conversation_parents"):
                        if table in tables:
                            connection.execute(f"DELETE FROM {index}.{table} WHERE LOWER(conversation_id) = ?", (session_id,))
                connection.commit()
                committed = True
        finally:
            cleanup_error = None
            for path, pending in reversed(staged):
                try:
                    if committed:
                        pending.unlink(missing_ok=True)
                    elif not path.exists():
                        pending.rename(path)
                    else:
                        raise FileExistsError(path)
                except OSError as error:
                    cleanup_error = error
            if cleanup_error is not None:
                raise ValueError("Could not finish processing staged Antigravity transcripts.") from cleanup_error

def reject_active(provider, session_id, *cwds):
    from project_live_history import active_terminals

    if session_id in (os.environ.get("CODEX_THREAD_ID"), os.environ.get("ANTIGRAVITY_CONVERSATION_ID")):
        raise ValueError("Close the active conversation before deleting it.")
    project_keys = {None, *(cwd_key(cwd) for cwd in cwds)}
    active = active_terminals()
    if any(agent == provider and (live_id == session_id or live_id is None and cwd_key(path) in project_keys)
           for agent, path, live_id in active.values()):
        raise ValueError("Close the active conversation before deleting it.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("codex", "agy"))
    parser.add_argument("cwd")
    parser.add_argument("id")
    args = parser.parse_args()
    try:
        session_id = str(UUID(args.id))
        if args.id.lower() != session_id or cwd_key(args.cwd) is None:
            raise ValueError("Expected a conversation UUID and an absolute project path.")
        if args.provider == "codex":
            delete_codex(Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex"), args.cwd, session_id)
        else:
            reject_active("agy", session_id, args.cwd)
            delete_agy(Path.home() / ".gemini", args.cwd, session_id)
    except ValueError as error:
        parser.exit(1, f"{error}\n")
    except (OSError, sqlite3.Error, subprocess.SubprocessError):
        parser.exit(1, "Could not delete the conversation from local storage. Close it and refresh history.\n")


if __name__ == "__main__":
    main()
