"""Own one Chrome app window for Herdr's Windows browser panel."""

import ctypes as c
from ctypes import wintypes as w
from hashlib import sha256
import json
import math
from multiprocessing.connection import Client, Listener
import os
from pathlib import Path
from queue import Empty, Queue
import re
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit


PROFILE_NAME = "herdr-browser-profile"
BROWSER = "Google Chrome"
STALE_SESSION_SECONDS = 35
VISIBLE_LEASE_SECONDS = 15
NO_WINDOW = 0x08000000
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_NOOWNERZORDER = 0x0200
SWP_ASYNCWINDOWPOS = 0x4000
WM_CLOSE = 0x0010
COMMANDS = ("open", "navigate", "sync", "focus", "close", "status", "cdp", "retire")
MAX_CDP_OUTPUT = 8 << 20
CDP_PARAMS = {
    "Page.navigate": {"url"},
    "Page.getLayoutMetrics": set(),
    "Accessibility.getFullAXTree": {"depth"},
    "Accessibility.getPartialAXTree": {"backendNodeId", "fetchRelatives"},
    "DOM.scrollIntoViewIfNeeded": {"backendNodeId"},
    "DOM.getContentQuads": {"backendNodeId"},
    "DOM.getNodeForLocation": {"x", "y"},
    "DOM.focus": {"backendNodeId"},
    "Input.dispatchMouseEvent": {"type", "x", "y", "button", "buttons", "clickCount", "deltaX", "deltaY"},
    "Input.dispatchKeyEvent": {"type", "key", "code", "modifiers", "windowsVirtualKeyCode", "text", "unmodifiedText", "commands"},
    "Input.insertText": {"text"},
}


def bind(dll, name, result, *arguments):
    function = getattr(dll, name)
    function.restype = result
    function.argtypes = arguments
    return function


if sys.platform == "win32":
    import winreg

    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    dwm = c.WinDLL("dwmapi", use_last_error=True)
    ntdll = c.WinDLL("ntdll")
    callback = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    enum_windows = bind(user, "EnumWindows", w.BOOL, callback, w.LPARAM)
    window_pid = bind(user, "GetWindowThreadProcessId", w.DWORD, w.HWND, c.POINTER(w.DWORD))
    class_name = bind(user, "GetClassNameW", c.c_int, w.HWND, w.LPWSTR, c.c_int)
    title_length = bind(user, "GetWindowTextLengthW", c.c_int, w.HWND)
    is_visible = bind(user, "IsWindowVisible", w.BOOL, w.HWND)
    is_iconic = bind(user, "IsIconic", w.BOOL, w.HWND)
    foreground = bind(user, "GetForegroundWindow", w.HWND)
    get_ancestor = bind(user, "GetAncestor", w.HWND, w.HWND, w.UINT)
    set_foreground = bind(user, "SetForegroundWindow", w.BOOL, w.HWND)
    show_window = bind(user, "ShowWindowAsync", w.BOOL, w.HWND, c.c_int)
    post_message = bind(user, "PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    long_api = "LongPtrW" if c.sizeof(c.c_void_p) == 8 else "LongW"
    get_style = bind(user, f"GetWindow{long_api}", w.LPARAM, w.HWND, c.c_int)
    set_style = bind(user, f"SetWindow{long_api}", w.LPARAM, w.HWND, c.c_int, w.LPARAM)
    set_position = bind(user, "SetWindowPos", w.BOOL, w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT)
    set_dpi_context = bind(user, "SetProcessDpiAwarenessContext", w.BOOL, w.HANDLE)
    get_dpi = bind(user, "GetDpiForWindow", w.UINT, w.HWND)
    get_client = bind(user, "GetClientRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
    to_screen = bind(user, "ClientToScreen", w.BOOL, w.HWND, c.POINTER(w.POINT))
    get_rect = bind(user, "GetWindowRect", w.BOOL, w.HWND, c.POINTER(w.RECT))
    get_frame = bind(dwm, "DwmGetWindowAttribute", c.c_long, w.HWND, w.DWORD, w.LPVOID, w.DWORD)
    open_process = bind(kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
    close_handle = bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    process_image = bind(kernel, "QueryFullProcessImageNameW", w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD))
    process_info = bind(ntdll, "NtQueryInformationProcess", c.c_long, w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.LPVOID)
    create_mutex = bind(kernel, "CreateMutexW", w.HANDLE, w.LPVOID, w.BOOL, w.LPCWSTR)
    wait_handle = bind(kernel, "WaitForSingleObject", w.DWORD, w.HANDLE, w.DWORD)
    release_mutex = bind(kernel, "ReleaseMutex", w.BOOL, w.HANDLE)
    create_job = bind(kernel, "CreateJobObjectW", w.HANDLE, w.LPVOID, w.LPCWSTR)
    set_job_info = bind(kernel, "SetInformationJobObject", w.BOOL, w.HANDLE, c.c_int, w.LPVOID, w.DWORD)
    assign_job = bind(kernel, "AssignProcessToJobObject", w.BOOL, w.HANDLE, w.HANDLE)


class JobLimits(c.Structure):
    _fields_ = [
        ("processTime", c.c_longlong), ("jobTime", c.c_longlong), ("flags", w.DWORD),
        ("minWorkingSet", c.c_size_t), ("maxWorkingSet", c.c_size_t),
        ("activeProcessLimit", w.DWORD), ("affinity", c.c_size_t),
        ("priorityClass", w.DWORD), ("schedulingClass", w.DWORD),
    ]


class ExtendedJobLimits(c.Structure):
    _fields_ = [("basic", JobLimits), ("io", c.c_ulonglong * 6), ("memory", c.c_size_t * 4)]


def launch_job():
    job = create_job(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    limits = ExtendedJobLimits()
    limits.basic.flags = 0x2000  # Terminate this job's processes when its last handle closes.
    if not set_job_info(job, 9, c.byref(limits), c.sizeof(limits)):
        error = c.get_last_error()
        close_handle(job)
        raise c.WinError(error)
    return job


def normalize_url(value):
    if (not isinstance(value, str) or not value or len(value) > 8192
            or any(ch.isspace() or ord(ch) < 32 or ch in "\\\x7f" for ch in value)):
        raise ValueError("Enter a valid HTTP or HTTPS address.")
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None:
        raise ValueError("Enter a valid HTTP or HTTPS address.")
    _ = parsed.port
    return value


def validate_bounds(value):
    keys = ("x", "y", "width", "height")
    if not isinstance(value, dict) or any(type(value.get(key)) not in (int, float) for key in keys):
        raise ValueError("Invalid browser panel bounds.")
    bounds = tuple(value[key] for key in keys)
    if not all(math.isfinite(n) and abs(n) <= 100000 for n in bounds) or min(bounds[2:]) < 0:
        raise ValueError("Invalid browser panel bounds.")
    return bounds


def find_chrome():
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (0, winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe", 0, winreg.KEY_READ | view) as key:
                    path = Path(os.path.expandvars(winreg.QueryValueEx(key, None)[0].strip('"')))
                    if path.name.lower() == "chrome.exe" and path.is_absolute() and path.is_file():
                        return path
            except OSError:
                pass
    for name in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if os.environ.get(name):
            path = Path(os.environ[name]) / "Google" / "Chrome" / "Application" / "chrome.exe"
            if path.is_file():
                return path
    raise FileNotFoundError("Google Chrome is not installed.")


def pid_of(hwnd):
    pid = w.DWORD()
    window_pid(hwnd, c.byref(pid))
    return pid.value


def windows_matching(predicate):
    matches = []

    @callback
    def visit(hwnd, _):
        if predicate(hwnd):
            matches.append(hwnd)
        return True

    enum_windows(visit, 0)
    return matches


def process_identity(pid):
    handle = open_process(0x1000, False, pid)
    if not handle:
        return "", 0
    try:
        path = c.create_unicode_buffer(32768)
        size = w.DWORD(len(path))
        image = Path(path.value).name.lower() if process_image(handle, 0, path, c.byref(size)) else ""
        info = (c.c_size_t * 6)()
        parent = info[5] if process_info(handle, 0, info, c.sizeof(info), None) == 0 else 0
        return image, parent
    finally:
        close_handle(handle)


def find_host(request):
    if type(request.get("hostHwnd")) is int:
        hwnd = request["hostHwnd"]
        if process_identity(pid_of(hwnd))[0] == "herdr-app.exe" and get_ancestor(hwnd, 2) == hwnd:
            return hwnd
        raise ValueError("Invalid Herdr window handle.")
    active = foreground()
    pid = os.getpid()
    for _ in range(12):
        image, parent = process_identity(pid)
        if image == "herdr-app.exe":
            if pid_of(active) == pid and is_visible(active):
                return active
            matches = windows_matching(lambda hwnd: pid_of(hwnd) == pid and is_visible(hwnd) and title_length(hwnd))
            if len(matches) == 1:
                return matches[0]
            break
        if not parent or parent == pid:
            break
        pid = parent
    if active and process_identity(pid_of(active))[0] == "herdr-app.exe":
        return active
    raise OSError("Could not identify the Herdr window. Activate Herdr and retry.")


def outer_bounds(bounds, client, origin, scale, frame):
    x, y, width, height = bounds
    left = max(0, round(x * scale))
    top = max(0, round(y * scale))
    right = min(client[0], round((x + width) * scale))
    bottom = min(client[1], round((y + height) * scale))
    if right <= left or bottom <= top:
        return None
    return (
        origin[0] + left - frame[0],
        origin[1] + top - frame[1],
        right - left + frame[0] + frame[2],
        bottom - top + frame[1] + frame[3],
    )


def position(hwnd, host, bounds):
    client, raw, frame = w.RECT(), w.RECT(), w.RECT()
    origin = w.POINT()
    if not get_client(host, c.byref(client)) or not to_screen(host, c.byref(origin)):
        return False
    margins = (0, 0, 0, 0)
    if get_rect(hwnd, c.byref(raw)) and get_frame(hwnd, 9, c.byref(frame), c.sizeof(frame)) == 0:
        margins = (frame.left - raw.left, frame.top - raw.top, raw.right - frame.right, raw.bottom - frame.bottom)
    rect = outer_bounds(bounds, (client.right, client.bottom), (origin.x, origin.y), (get_dpi(host) or 96) / 96, margins)
    if rect is None:
        return False
    if rect != (raw.left, raw.top, raw.right - raw.left, raw.bottom - raw.top) or not is_visible(hwnd):
        flags = SWP_NOACTIVATE | SWP_NOOWNERZORDER | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS
        return bool(set_position(hwnd, -2, *rect, flags))  # HWND_NOTOPMOST
    return True


def result(state, error=None):
    reply = {"ok": error is None, "state": state, "browser": BROWSER}
    if error:
        reply["error"] = str(error)
    return reply


def automation_params(method, params):
    if not isinstance(method, str) or method not in CDP_PARAMS or not isinstance(params, dict):
        raise ValueError("Unsupported Chrome automation request.")
    if params.keys() - CDP_PARAMS[method]:
        raise ValueError("Unsupported Chrome automation parameters.")
    if method == "Page.navigate":
        normalize_url(params.get("url"))
    if "commands" in params and params["commands"] != ["selectAll"]:
        raise ValueError("Unsupported Chrome editing command.")
    return params


def project_ax(payload):
    return {"nodes": [
        {key: node[key] for key in ("role", "name", "ignored", "backendDOMNodeId", "parentId", "nodeId", "childIds")
         if key in node}
        for node in payload["nodes"]
    ]}


class ChromePipe:
    def __init__(self, args):
        import msvcrt

        browser_read, self.write = os.pipe()
        self.read, browser_write = os.pipe()
        try:
            handles = [msvcrt.get_osfhandle(fd) for fd in (browser_read, browser_write)]
            for handle in handles:
                os.set_handle_inheritable(handle, True)
            startup = subprocess.STARTUPINFO(lpAttributeList={"handle_list": handles})
            flags = ["--remote-debugging-pipe", f"--remote-debugging-io-pipes={handles[0]},{handles[1]}"]
            self.process = subprocess.Popen(
                [*args, *flags], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                startupinfo=startup, creationflags=NO_WINDOW, close_fds=True,
            )
        except BaseException:
            self.close()
            raise
        finally:
            os.close(browser_read)
            os.close(browser_write)
        self.replies = Queue()
        self.outgoing = Queue()
        self.sequence = 0
        self.session = None
        self.automation_error = None
        Thread(target=self.read_replies, daemon=True).start()
        Thread(target=self.write_requests, daemon=True).start()

    def close(self):
        if hasattr(self, "outgoing"):
            self.outgoing.put(None)
        for fd in (self.write, self.read):
            os.close(fd)

    def read_replies(self):
        buffer = bytearray()
        try:
            while chunk := os.read(self.read, 65536):
                buffer.extend(chunk)
                while (end := buffer.find(0)) >= 0:
                    if end > MAX_CDP_OUTPUT:
                        raise ValueError("Chrome automation response is too large.")
                    reply = json.loads(buffer[:end])
                    del buffer[:end + 1]
                    if "id" in reply:
                        self.replies.put(reply)
                if len(buffer) > MAX_CDP_OUTPUT:
                    raise ValueError("Chrome automation response is too large.")
        except (OSError, ValueError) as exc:
            self.replies.put(exc)
        finally:
            self.replies.put(OSError("Chrome automation pipe has closed."))

    def write_requests(self):
        try:
            while message := self.outgoing.get():
                pending = memoryview(message)
                while pending:
                    pending = pending[os.write(self.write, pending):]
        except OSError as exc:
            self.replies.put(exc)

    def call(self, method, params=None, session=None, timeout=3.5):
        self.sequence += 1
        message = {"id": self.sequence, "method": method, "params": params or {}}
        if session:
            message["sessionId"] = session
        self.outgoing.put(json.dumps(message).encode() + b"\0")
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            try:
                reply = self.replies.get(timeout=max(0, deadline - monotonic()))
            except Empty:
                break
            if isinstance(reply, Exception):
                self.replies.put(reply)
                raise reply
            if reply.get("id") == self.sequence:
                if "error" in reply:
                    raise OSError(reply["error"].get("message", "Chrome automation request failed."))
                return reply.get("result", {})
        raise TimeoutError("Chrome automation did not respond.")

    def bind_page(self, url="about:blank"):
        deadline = monotonic() + 10
        while self.process.poll() is None and monotonic() < deadline:
            try:
                pages = [target for target in self.call("Target.getTargets", timeout=1)["targetInfos"]
                         if target["type"] == "page"]
                if len(pages) > 1:
                    raise OSError("Chrome automation could not identify a single docked page.")
                if pages:
                    target = self.call("Target.attachToTarget", {"targetId": pages[0]["targetId"], "flatten": True})
                    session = target["sessionId"]
                    if url != "about:blank":
                        self.call("Page.navigate", {"url": url}, session)
                    self.session = session
                    return
            except TimeoutError:
                pass
            except (OSError, ValueError) as exc:
                self.automation_error = str(exc)
                return
            sleep(0.15)
        self.automation_error = "Chrome automation did not start."

    def automate(self, method, params):
        if not self.session:
            raise OSError(self.automation_error or "Chrome automation is still connecting.")
        payload = self.call(method, automation_params(method, params), self.session)
        return project_ax(payload) if method.startswith("Accessibility.") else payload


class Dock:
    def __init__(self, host):
        self.host = host
        self.host_pid = pid_of(host)
        if process_identity(self.host_pid)[0] != "herdr-app.exe":
            raise OSError("The Herdr window is no longer available.")
        self.chrome = find_chrome()
        self.profile = Path(os.environ["LOCALAPPDATA"]) / PROFILE_NAME
        self.process = None
        self.hwnd = None
        self.bounds = None
        self.visible = False
        self.error = None
        self.changed = monotonic()
        self.lease = self.changed
        self.visibility_lease = self.changed
        self.cdp = None
        self.start_url = None
        self.job = launch_job()

    def launch(self, url):
        args = [str(self.chrome), f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
                "--disable-background-mode", "--window-position=-32000,-32000", "--app=about:blank"]
        self.cdp = ChromePipe(args)
        process = self.cdp.process
        if not assign_job(self.job, int(process._handle)) and process.poll() is None:
            error = c.get_last_error()
            process.terminate()
            process.wait(timeout=2)
            self.cdp.close()
            self.cdp = None
            raise c.WinError(error)
        self.error = None
        self.changed = monotonic()
        self.process = process
        self.start_url = url

    def owns(self, hwnd):
        return bool(hwnd and self.process and self.process.poll() is None and pid_of(hwnd) == self.process.pid)

    def poll(self):
        if self.hwnd and not self.owns(self.hwnd):
            self.hwnd = None
            return False
        if not self.hwnd and self.process:
            def browser_window(hwnd):
                if not self.owns(hwnd) or not title_length(hwnd):
                    return False
                name = c.create_unicode_buffer(64)
                return class_name(hwnd, name, len(name)) and name.value == "Chrome_WidgetWin_1"

            matches = windows_matching(browser_window)
            if matches:
                self.hwnd = matches[0]
                show_window(self.hwnd, 0)
                c.set_last_error(0)
                if not set_style(self.hwnd, -8, self.host) and c.get_last_error():
                    raise c.WinError(c.get_last_error())
                style = get_style(self.hwnd, -20)
                set_style(self.hwnd, -20, (style | 0x80) & ~0x40000)  # Tool window, no taskbar button.
                if len(matches) == 1:
                    Thread(target=self.cdp.bind_page, args=(self.start_url,), daemon=True).start()
                else:
                    self.cdp.automation_error = "Chrome automation could not identify a single docked window."
            elif (exit_code := self.process.poll()) is not None:
                self.error = f"Chrome exited before opening its app window (exit code {exit_code})."
                self.stop_browser()
            elif monotonic() - self.changed > 45:
                self.error = "Chrome did not create its app window within 45 seconds."
                self.stop_browser()
        active = foreground()
        in_group = active == self.host or active == self.hwnd or get_ancestor(active, 3) == self.host
        if self.hwnd:
            if self.panel_visible() and in_group and is_visible(self.host) and not is_iconic(self.host) and self.bounds:
                if position(self.hwnd, self.host, self.bounds):
                    return True
            if is_visible(self.hwnd):
                show_window(self.hwnd, 0)
        return True

    def panel_visible(self):
        return self.visible and monotonic() - self.visibility_lease <= VISIBLE_LEASE_SECONDS

    def stop_browser(self):
        posted = self.owns(self.hwnd)
        if posted:
            show_window(self.hwnd, 0)
            post_message(self.hwnd, WM_CLOSE, 0, 0)
        if self.process and self.process.poll() is None:
            try:
                self.process.wait(timeout=2 if posted else 0)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=2)
        self.process = None
        self.hwnd = None
        if self.cdp:
            self.cdp.close()
            self.cdp = None

    def request(self, request):
        cmd = request["cmd"]
        if cmd == "status":
            return self.status()
        if cmd == "retire":
            if request.get("hostHwnd") != self.host or monotonic() - self.lease <= STALE_SESSION_SECONDS:
                return result("error", "Chrome is already docked in an active Herdr panel.")
            return result("closed")
        if cmd == "cdp":
            if not self.owns(self.hwnd):
                raise OSError("Open Chrome in Herdr before requesting automation.")
            method = request.get("method")
            params = automation_params(method, request.get("params", {}))
            try:
                payload = self.cdp.automate(method, params)
            finally:
                self.lease = monotonic()
            return {**result("ready"), "result": payload}
        self.lease = monotonic()
        if "bounds" in request:
            self.bounds = validate_bounds(request["bounds"])
        if type(request.get("visible")) is bool:
            self.visible = request["visible"]
            self.visibility_lease = self.lease
        if cmd in ("open", "navigate"):
            url = request.get("url")
            if cmd != "open" or url != "about:blank":
                url = normalize_url(url)
            if self.owns(self.hwnd):
                payload = self.cdp.automate("Page.navigate", {"url": url})
                if payload.get("errorText"):
                    raise OSError(payload["errorText"])
            elif self.process:
                raise ValueError("Chrome is still opening. Please try again shortly.")
            else:
                self.launch(url)
        elif cmd == "focus" and self.hwnd and self.panel_visible() and self.bounds and foreground() == self.host:
            if position(self.hwnd, self.host, self.bounds):
                set_foreground(self.hwnd)
        elif cmd == "close":
            return result("closed")
        return self.status()

    def status(self):
        if self.error:
            return {**result("error", self.error), "startupFailed": True}
        reply = result("ready" if self.hwnd else "starting" if self.process else "closed")
        reply["automationReady"] = bool(self.cdp and self.cdp.session)
        if self.cdp and self.cdp.automation_error:
            reply["automationError"] = self.cdp.automation_error
        return reply


def pipe_address(browser_id):
    if not isinstance(browser_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,96}", browser_id):
        raise ValueError("Invalid browser session ID.")
    digest = sha256(browser_id.encode()).hexdigest()
    return rf"\\.\pipe\herdr-chrome-dock-{digest}"


def receive(listener, pending, browser_id):
    while True:
        try:
            connection = listener.accept()
        except OSError:
            return
        try:
            if connection.poll(0.75):
                request = json.loads(connection.recv_bytes(32768))
                if (isinstance(request, dict) and request.get("browserId") == browser_id
                        and request.get("cmd") in COMMANDS):
                    pending.put((connection, request))
                    continue
        except (OSError, ValueError, EOFError):
            pass
        connection.close()


def daemon(browser_id, host):
    pending = Queue()
    dock = None
    marker = None
    error = None
    mutex = create_mutex(None, False, r"Local\HerdrChromeDockProfile-v1")
    acquired = bool(mutex and wait_handle(mutex, 3000) in (0, 0x80))
    try:
        try:
            if not acquired:
                raise OSError("Chrome is already docked in another Herdr panel.")
            dock = Dock(host)
        except (OSError, ValueError) as exc:
            error = exc
        with Listener(pipe_address(browser_id), family="AF_PIPE") as listener:
            if dock:
                dock.profile.mkdir(parents=True, exist_ok=True)
                marker = dock.profile / "herdr-session.json"
                temp = marker.with_suffix(".tmp")
                temp.write_text(json.dumps({"browserId": browser_id}), encoding="utf-8")
                temp.replace(marker)
            Thread(target=receive, args=(listener, pending, browser_id), daemon=True).start()
            while True:
                if dock and pid_of(host) != dock.host_pid:
                    break
                try:
                    connection, request = pending.get(timeout=0.08 if dock else 4)
                except Empty:
                    if not dock:
                        break
                else:
                    with connection:
                        try:
                            response = dock.request(request) if dock else result("error", error)
                        except (OSError, ValueError) as exc:
                            response = result("error", exc)
                        try:
                            connection.send_bytes(json.dumps(response).encode())
                        except OSError:
                            pass
                    if (request["cmd"] in ("close", "retire") and response["state"] == "closed") or not dock:
                        break
                if dock and not dock.poll():
                    break
    finally:
        try:
            try:
                if marker:
                    marker.unlink(missing_ok=True)
            finally:
                if dock:
                    try:
                        dock.stop_browser()
                    finally:
                        close_handle(dock.job)
        finally:
            if mutex:
                if acquired:
                    release_mutex(mutex)
                close_handle(mutex)


def exchange(conn, request):
    with conn:
        conn.send_bytes(json.dumps(request).encode())
        if not conn.poll(5):
            raise TimeoutError("Chrome docking helper did not respond.")
        return json.loads(conn.recv_bytes(MAX_CDP_OUTPUT))


def retire_stale_session(browser_id, host):
    try:
        marker = Path(os.environ["LOCALAPPDATA"]) / PROFILE_NAME / "herdr-session.json"
        previous = json.loads(marker.read_text(encoding="utf-8")).get("browserId")
        if previous == browser_id:
            return
        conn = Client(pipe_address(previous), family="AF_PIPE")
    except (AttributeError, OSError, ValueError):
        return
    try:
        reply = exchange(conn, {"cmd": "retire", "browserId": previous, "hostHwnd": host})
    except (BrokenPipeError, EOFError):
        return
    if not reply["ok"]:
        raise OSError(reply["error"])


def run_request(request):
    cmd = request.get("cmd")
    if cmd not in COMMANDS:
        raise ValueError("Unknown browser panel command.")
    browser_id = request.get("browserId")
    address = pipe_address(browser_id)
    try:
        conn = Client(address, family="AF_PIPE")
    except FileNotFoundError:
        if cmd != "open":
            return result("closed")
        if request.get("url") != "about:blank":
            normalize_url(request.get("url"))
        find_chrome()
        host = find_host(request)
        retire_stale_session(browser_id, host)
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve", browser_id, str(host)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP, close_fds=True)
        deadline = monotonic() + 4
        while True:
            try:
                conn = Client(address, family="AF_PIPE")
                break
            except FileNotFoundError:
                if monotonic() >= deadline:
                    raise TimeoutError("Chrome docking helper did not start.")
                sleep(0.035)
    return exchange(conn, request)


def main():
    try:
        if sys.platform != "win32":
            raise OSError("Chrome docking is available on Windows.")
        set_dpi_context(-4)  # Per-monitor DPI aware v2, physical Win32 coordinates.
        if len(sys.argv) == 4 and sys.argv[1] == "--serve":
            daemon(sys.argv[2], int(sys.argv[3]))
            return
        request = json.loads(sys.argv[1])
        if not isinstance(request, dict):
            raise ValueError("Invalid browser panel request.")
        reply = run_request(request)
    except (OSError, ValueError, EOFError, IndexError) as exc:
        reply = result("error", exc)
    print(json.dumps(reply))


if __name__ == "__main__":
    main()
