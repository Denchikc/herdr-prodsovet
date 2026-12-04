"""Compare absolute project folders from local agent indexes."""
import ntpath
import os
import posixpath
import re


def cwd_key(path):
    if not path:
        return None
    windows_drive = re.match(r"^[A-Za-z]:[/\\]", path)
    windows_share = path.startswith("\\\\") or (os.name == "nt" and path.startswith("//"))
    if windows_drive or windows_share:
        path = path.replace("/", "\\")
        if path.lower().startswith("\\\\?\\unc\\"):
            path = "\\\\" + path[8:]
        elif path.startswith("\\\\?\\"):
            path = path[4:]
        return ntpath.normcase(ntpath.normpath(path))
    return posixpath.normpath(path) if path.startswith("/") else None
