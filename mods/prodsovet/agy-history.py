#!/usr/bin/env python3
"""List a local project's Antigravity conversation metadata."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import unquote, urlsplit
from uuid import UUID

from history_paths import cwd_key


def workspace_key(uri):
    if not isinstance(uri, str):
        return None
    try:
        parts = urlsplit(uri)
    except ValueError:
        return None
    if parts.scheme != "file" or parts.query or parts.fragment:
        return None
    path = unquote(parts.path)
    if parts.netloc and parts.netloc.lower() != "localhost":
        path = "\\\\" + parts.netloc + path
    elif re.match(r"^/[A-Za-z]:/", path):
        path = path[1:]
    return cwd_key(path)


def has_workspace(workspaces, key):
    try:
        uris = json.loads(workspaces)
    except (TypeError, ValueError):
        return False
    return isinstance(uris, list) and any(workspace_key(uri) == key for uri in uris)


def summaries(database, key):
    uri = database.absolute().as_uri() + "?mode=ro"
    wal = database.with_name(database.name + "-wal")
    # A closed WAL database can be read without creating sidecars.
    if not wal.exists():
        rows = read_summaries(uri + "&immutable=1", key)
        if not wal.exists():
            return rows
    return read_summaries(uri, key)


def read_summaries(uri, key):
    with closing(sqlite3.connect(uri, uri=True, timeout=1)) as connection:
        connection.create_function("has_workspace", 2, has_workspace, deterministic=True)
        return connection.execute("""
            SELECT conversation_id, title, last_modified_time
            FROM conversation_summaries
            WHERE COALESCE(parent_conversation_id, '') = '' AND COALESCE(nesting_depth, 0) = 0
                AND has_workspace(workspace_uris, ?)
        """, (key,)).fetchall()


def history(home, cwd):
    key = cwd_key(cwd)
    if key is None:
        return []
    conversations = {}
    cli_ids = set()
    for folder in ("antigravity-cli", "antigravity"):
        database = home / folder / "conversation_summaries.db"
        if not database.is_file():
            continue
        for raw_id, title, updated in summaries(database, key):
            try:
                session_id = str(UUID(raw_id))
            except (AttributeError, TypeError, ValueError):
                continue
            if folder == "antigravity-cli":
                cli_ids.add(session_id)
            if session_id not in conversations or updated > conversations[session_id][0]:
                conversations[session_id] = (updated, title)
    ordered = sorted(conversations, key=lambda session_id: (conversations[session_id][0], session_id), reverse=True)
    rows = []
    for session_id in ordered:
        row = {"id": session_id, "title": conversations[session_id][1], "cwd": cwd}
        if session_id not in cli_ids:
            row["resumable"] = False
        rows.append(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cwd")
    args = parser.parse_args()
    try:
        print(json.dumps(history(Path.home() / ".gemini", args.cwd)))
    except (OSError, sqlite3.Error):
        parser.exit(1, "Could not read local Antigravity history.\n")
