#!/usr/bin/env python3
"""List a local project's Codex thread metadata."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

from history_paths import cwd_key


def history(home, cwd):
    key = cwd_key(cwd)
    if key is None:
        return []
    versions = [
        (int(match[1]), path)
        for path in home.glob("state_*.sqlite")
        if (match := re.fullmatch(r"state_(\d+)\.sqlite", path.name)) and path.is_file()
    ]
    if not versions:
        return []
    database = max(versions)[1].absolute()
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1)) as connection:
        connection.create_function("cwd_key", 1, cwd_key, deterministic=True)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(threads)")}
        scope = "cwd_key(cwd) = :cwd"
        if "project_id" in columns:
            roots = {row[1] for row in connection.execute("PRAGMA table_info(project_roots)")}
            if {"project_id", "path"} <= roots:
                scope += " OR EXISTS (SELECT 1 FROM project_roots WHERE project_id = threads.project_id AND cwd_key(path) = :cwd)"
        parent = "AND attached_thread_parent_id IS NULL" if "attached_thread_parent_id" in columns else ""
        title = "COALESCE(NULLIF(TRIM(name), ''), title)" if "name" in columns else "title"
        recency = [
            f"NULLIF({column}, 0){scale}"
            for column, scale in (("recency_at_ms", ""), ("recency_at", " * 1000"), ("updated_at_ms", ""))
            if column in columns
        ]
        order = ", ".join([*recency, "updated_at * 1000", "0"])
        rows = connection.execute(f"""
            SELECT id, {title}, cwd FROM threads
            WHERE archived = 0 AND source NOT LIKE 'subagent%' AND source NOT LIKE '%"subagent"%'
                {parent} AND ({scope})
            ORDER BY COALESCE({order}) DESC, id DESC
        """, {"cwd": key})
        return [{"id": id_, "title": title, "cwd": path} for id_, title, path in rows]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cwd")
    args = parser.parse_args()
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    try:
        print(json.dumps(history(home, args.cwd)))
    except (OSError, sqlite3.Error):
        parser.exit(1, "Could not read local Codex history.\n")
