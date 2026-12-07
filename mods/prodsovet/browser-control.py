"""Operate the Chrome page currently open in Herdr."""

import argparse
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit


run_request = runpy.run_path(str(Path(__file__).with_name("browser-dock.py")))["run_request"]
EDITABLE = {"textbox", "searchbox"}
CONTROLS = EDITABLE | {
    "button", "checkbox", "combobox", "link", "menuitem", "menuitemcheckbox",
    "menuitemradio", "option", "radio", "slider", "spinbutton", "switch",
    "tab", "treeitem",
}
TEXT = {"RootWebArea", "heading", "StaticText", "alert", "status", "img"}


def session_id(browser_id):
    if not browser_id:
        local = os.environ.get("LOCALAPPDATA")
        if not local:
            raise ValueError("Chrome control requires the Windows Herdr browser panel.")
        marker = Path(local) / "herdr-browser-profile" / "herdr-session.json"
        try:
            browser_id = json.loads(marker.read_text(encoding="utf-8")).get("browserId")
        except FileNotFoundError:
            raise ValueError("Open a page in Herdr’s Browser panel first.") from None
    if not isinstance(browser_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", browser_id):
        raise ValueError("Invalid Herdr browser session ID.")
    return browser_id


def connect(browser_id=None):
    browser_id = session_id(browser_id)
    def cdp(method, params=None):
        request = {"cmd": "cdp", "browserId": browser_id, "method": method, "params": params or {}}
        try:
            response = run_request(request)
        except (FileNotFoundError, EOFError):
            raise ValueError("Open a page in Herdr’s Browser panel first.") from None
        if not response.get("ok") or "result" not in response:
            raise ValueError(response.get("error") or "The Herdr browser panel is not ready.")
        return response["result"]

    return cdp


def field(node, key):
    return node.get(key, {}).get("value", "")


def inspect_page(cdp, limit):
    nodes = cdp("Accessibility.getFullAXTree").get("nodes", [])
    by_id = {node.get("nodeId"): node for node in nodes}
    rows = []
    hidden_text = set()
    seen_refs = set()
    for node in nodes:
        role = field(node, "role")
        parent = node.get("parentId")
        if parent in hidden_text or role in EDITABLE:
            hidden_text.add(node.get("nodeId"))
        if parent in hidden_text or node.get("ignored") or role not in CONTROLS | TEXT:
            continue
        if role == "StaticText" and field(by_id.get(parent, {}), "role") in CONTROLS | {"heading"}:
            continue
        name = " ".join(str(field(node, "name")).split())
        if not name and role in TEXT:
            continue
        ref = node.get("backendDOMNodeId")
        row = {"role": role, "text": name[:300]}
        if role in CONTROLS and isinstance(ref, int) and ref not in seen_refs:
            row["ref"] = f"n{ref}"
            seen_refs.add(ref)
        rows.append(row)
        if len(rows) >= limit:
            break
    return rows


def target(cdp, ref, roles):
    if not re.fullmatch(r"n[1-9][0-9]{0,9}", ref):
        raise ValueError("Expected a reference from inspect, such as n42.")
    target_id = {"backendNodeId": int(ref[1:])}
    nodes = cdp("Accessibility.getPartialAXTree", {**target_id, "fetchRelatives": False}).get("nodes", [])
    if not any(node.get("backendDOMNodeId") == target_id["backendNodeId"] and not node.get("ignored")
               and field(node, "role") in roles for node in nodes):
        raise ValueError("The referenced control is unavailable. Inspect the page again.")
    return target_id


def is_target_hit(cdp, hit, target_id):
    if hit == target_id or hit is None:
        return hit == target_id
    nodes = cdp("Accessibility.getPartialAXTree", {"backendNodeId": hit, "fetchRelatives": True}).get("nodes", [])
    by_id = {node.get("nodeId"): node for node in nodes}
    node = next((node for node in nodes if node.get("backendDOMNodeId") == hit), {})
    for _ in nodes:
        if node.get("backendDOMNodeId") == target_id:
            return True
        node = by_id.get(node.get("parentId"), {})
    return False


def click(cdp, ref):
    node = target(cdp, ref, CONTROLS)
    cdp("DOM.scrollIntoViewIfNeeded", node)
    quads = cdp("DOM.getContentQuads", node).get("quads", [])
    viewport = cdp("Page.getLayoutMetrics")["cssVisualViewport"]
    for quad in quads:
        x0, y0 = max(0, min(quad[::2])), max(0, min(quad[1::2]))
        x1 = min(viewport["clientWidth"], max(quad[::2]))
        y1 = min(viewport["clientHeight"], max(quad[1::2]))
        if x1 > x0 and y1 > y0:
            x, y = int((x0 + x1) / 2), int((y0 + y1) / 2)
            hit = cdp("DOM.getNodeForLocation", {"x": x, "y": y}).get("backendNodeId")
            if not is_target_hit(cdp, hit, node["backendNodeId"]):
                continue
            point = {"x": x, "y": y, "button": "left", "clickCount": 1}
            cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "buttons": 1, **point})
            cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "buttons": 0, **point})
            return
    raise ValueError("The referenced control has no unobstructed click target.")


def fill(cdp, ref, text):
    cdp("DOM.focus", target(cdp, ref, EDITABLE))
    cdp("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "a", "code": "KeyA",
                                   "windowsVirtualKeyCode": 65, "modifiers": 2, "commands": ["selectAll"]})
    cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": "a", "code": "KeyA",
                                   "windowsVirtualKeyCode": 65, "modifiers": 2})
    if text:
        cdp("Input.insertText", {"text": text})
    else:
        key = {"key": "Backspace", "code": "Backspace", "windowsVirtualKeyCode": 8}
        cdp("Input.dispatchKeyEvent", {"type": "rawKeyDown", **key})
        cdp("Input.dispatchKeyEvent", {"type": "keyUp", **key})


def open_panel(browser_id):
    reply = subprocess.run(["herdr-app", "do", "prodsovet.browser-open"], capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=6)
    if reply.returncode:
        raise ValueError(reply.stderr.strip() or reply.stdout.strip() or "Herdr could not show the Browser panel.")
    deadline = monotonic() + 65
    while True:
        try:
            active = session_id(browser_id)
            status = run_request({"cmd": "status", "browserId": active})
            if status.get("ok") and status.get("automationReady"):
                return connect(active)
            raise ValueError(status.get("automationError") or status.get("error") or "Chrome is still starting.")
        except (OSError, ValueError) as last_error:
            if monotonic() >= deadline:
                raise ValueError(f"Chrome did not open in the Herdr panel. {last_error}") from None
            sleep(0.2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-id", help="Use a specific Herdr session")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("open").add_argument("url")
    commands.add_parser("navigate").add_argument("url")
    commands.add_parser("inspect").add_argument("--limit", type=int, choices=range(1, 201), metavar="1–200", default=80)
    commands.add_parser("click").add_argument("ref")
    fill_command = commands.add_parser("fill")
    fill_command.add_argument("ref")
    fill_command.add_argument("text", nargs="?", help="Omit to read from standard input")
    commands.add_parser("scroll").add_argument("pixels", type=int, help="Positive scrolls down, negative up")
    args = parser.parse_args()
    try:
        if args.command in {"open", "navigate"}:
            url = urlsplit(args.url)
            if url.scheme not in {"http", "https"} or not url.hostname or url.username is not None:
                raise ValueError("Provide an HTTP or HTTPS address.")
        cdp = open_panel(args.browser_id) if args.command == "open" else connect(args.browser_id)
        if args.command in {"open", "navigate"}:
            result = cdp("Page.navigate", {"url": args.url})
            if result.get("errorText"):
                raise ValueError(result["errorText"])
        elif args.command == "inspect":
            for row in inspect_page(cdp, args.limit):
                print(json.dumps(row, ensure_ascii=False))
            return 0
        elif args.command == "click":
            click(cdp, args.ref)
        elif args.command == "fill":
            text = sys.stdin.read(4097) if args.text is None else args.text
            if len(text) > 4096:
                raise ValueError("The input is limited to 4096 characters.")
            fill(cdp, args.ref, text)
        else:
            viewport = cdp("Page.getLayoutMetrics")["cssVisualViewport"]
            cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": viewport["clientWidth"] / 2,
                                            "y": viewport["clientHeight"] / 2, "deltaX": 0, "deltaY": args.pixels})
        print("OK")
        return 0
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"Herdr browser: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
