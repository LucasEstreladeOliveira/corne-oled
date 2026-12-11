#!/usr/bin/env python3
"""Feed the Corne's OLEDs with time/date, your open GitHub PRs and Claude Code sessions.

Runs on Linux, macOS and Windows. Talks to the keyboard over VIA's raw HID
interface (usage page 0xFF60) using two custom commands understood by the
firmware in ../firmware/keymaps/via/keymap.c:

  0x50 + "HH:MM" + "DD/MM"   -> left screen, bottom (10 chars)
  0x51 + 12 PR states        -> right screen, ring around the GitHub logo
  0x52 + 8 session states    -> right screen, ring around the Claude mascot

  0x53 + event               -> the pet on the right screen reacts
                                (1 a Claude session finished, 2 a new PR)

One ring segment per item; each byte is 0 none, 1 outline, 2 half, 3 filled:
  PRs:    1 draft, 2 open (waiting for review), 3 approved
  Claude: 1 idle,  2 working,                   3 finished

The screens are 5 characters wide, so everything here is formatted to 5 chars.
Change TIME_FMT / DATE_FMT / pr_state() to taste - no reflashing needed.

HID access:
  * Windows / macOS: needs the `hidapi` package  (pip install hidapi)
  * Linux: uses /dev/hidraw* directly, no dependencies
    (needs the udev rule in install/linux/50-corne.rules)

PR count: uses the GitHub CLI (`gh`), logged in with `gh auth login`.
Claude sessions: read from ~/.claude/sessions; see the Claude Code section below.
"""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time

VID, PID = 0x4653, 0x0001          # foostan Corne (QMK)
VIA_USAGE_PAGE = 0xFF60
REPORT_SIZE = 32
CMD_TIME, CMD_PRS, CMD_CLAUDE, CMD_EVENT = 0x50, 0x51, 0x52, 0x53
EVENT_CLAUDE_DONE, EVENT_NEW_PR = 1, 2    # the pet celebrates / looks surprised
TIME_FMT, DATE_FMT = "%H:%M", "%d/%m"
PR_POLL_SECONDS = 120

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
VERBOSE = False


def log(*args):
    if VERBOSE:
        print(time.strftime("[%H:%M:%S]"), *args, flush=True)


# --------------------------------------------------------------------------
# HID backends
# --------------------------------------------------------------------------
# Linux always uses /dev/hidraw directly: the hidapi wheels there are built on
# libusb, which can't see usage pages and detaches the kernel HID driver.
hid = None
if not IS_LINUX:
    try:
        import hid  # either `hidapi` (cython, bundles the native lib) or `hid` (ctypes)
    except ImportError:
        pass

HID_ERRORS = (OSError, ValueError) + ((hid.HIDException,) if hasattr(hid, "HIDException") else ())


class HidapiDevice:
    """Wraps both Python bindings that install a module called `hid`."""

    def __init__(self, path):
        if hasattr(hid, "device"):            # pip install hidapi  (trezor/cython-hidapi)
            self._dev = hid.device()
            self._dev.open_path(path)
            self._new_api = False
        else:                                  # pip install hid     (apmorton/pyhidapi)
            self._dev = hid.Device(path=path)
            self._new_api = True
        self.path = path

    def write(self, data):
        payload = bytes(data) if self._new_api else list(data)
        if self._dev.write(payload) < 0:
            raise OSError("HID write failed")

    def read(self, timeout_ms):
        if self._new_api:
            return self._dev.read(64, timeout=timeout_ms)
        return self._dev.read(64, timeout_ms)

    def close(self):
        self._dev.close()


class HidrawDevice:
    """Linux-only fallback: plain /dev/hidraw* file, no dependencies."""

    def __init__(self, path):
        self.path = path
        self._fd = os.open(path, os.O_RDWR)

    def write(self, data):
        os.write(self._fd, bytes(data))

    def read(self, timeout_ms):
        import select
        r, _, _ = select.select([self._fd], [], [], timeout_ms / 1000)
        return os.read(self._fd, 64) if r else b""

    def close(self):
        os.close(self._fd)


def find_hidapi_path():
    for info in hid.enumerate(VID, PID):
        if info.get("usage_page") == VIA_USAGE_PAGE:
            return info["path"]
    return None


def find_hidraw_path():
    vid_pid = f"{VID:08X}:{PID:08X}"
    usage_page = bytes([0x06, VIA_USAGE_PAGE & 0xFF, VIA_USAGE_PAGE >> 8])
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(f"{node}/device/uevent") as f:
                if vid_pid not in f.read().upper():
                    continue
            with open(f"{node}/device/report_descriptor", "rb") as f:
                if usage_page not in f.read():
                    continue
        except OSError:
            continue
        return "/dev/" + os.path.basename(node)
    return None


def open_device():
    """Return an open device, or None if the keyboard isn't plugged in."""
    if IS_LINUX:
        path = find_hidraw_path()
        return HidrawDevice(path) if path else None
    if hid is not None:
        path = find_hidapi_path()
        return HidapiDevice(path) if path else None
    sys.exit("The 'hidapi' package is required on this OS:  python -m pip install hidapi")


def send(dev, cmd, text):
    data = text if isinstance(text, bytes) else text.encode("ascii", "replace")
    payload = bytes([cmd]) + data
    report = payload.ljust(REPORT_SIZE, b"\0")[:REPORT_SIZE]
    dev.write(b"\0" + report)   # leading 0 = report id (VIA has none)
    dev.read(500)               # drain the firmware's echo/ack
    log(f"sent 0x{cmd:02X} {text!r}")


# --------------------------------------------------------------------------
# GitHub
# --------------------------------------------------------------------------
def find_gh():
    gh = shutil.which("gh")
    if gh:
        return gh
    # Autostart environments (launchd, systemd, Task Scheduler) often have a
    # minimal PATH, so also look in the usual install locations.
    candidates = [
        "/opt/homebrew/bin/gh", "/usr/local/bin/gh", "/usr/bin/gh",
        os.path.expanduser("~/.local/bin/gh"),
        *sorted(glob.glob(os.path.expanduser(
            "~/.local/share/mise/installs/gh/*/gh_*/bin/gh")), reverse=True),
    ]
    if IS_WINDOWS:
        for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("LOCALAPPDATA", "")):
            candidates.append(os.path.join(base, "GitHub CLI", "gh.exe"))
        candidates.append(os.path.expanduser(r"~\scoop\shims\gh.exe"))
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return "gh"


GH = find_gh()


# Ring segment states, shared with the firmware: 0 none, 1 outline, 2 half, 3 filled
R_NONE, R_OUTLINE, R_HALF, R_FULL = 0, 1, 2, 3
PR_MAX = 12                        # segments around the GitHub logo
PR_QUERY = """query { viewer { pullRequests(states: OPEN, first: 50,
    orderBy: {field: CREATED_AT, direction: ASC}) {
  nodes { number isDraft reviewDecision } } } }"""


def pr_state(pr):
    if pr.get("isDraft"):
        return R_OUTLINE                   # draft
    if pr.get("reviewDecision") == "APPROVED":
        return R_FULL                      # approved
    return R_HALF                          # open, waiting for review / changes


def fetch_prs():
    """Your open PRs, oldest first, as [(number, ring state)]; None on error."""
    try:
        out = subprocess.run(
            [GH, "api", "graphql", "-f", "query=" + PR_QUERY],
            capture_output=True, text=True, timeout=30, check=True,
            # no console window flashing up when run with pythonw on Windows
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        nodes = json.loads(out)["data"]["viewer"]["pullRequests"]["nodes"]
        return [(pr["number"], pr_state(pr)) for pr in nodes]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
        log("gh failed:", e)
        return None


# --------------------------------------------------------------------------
# Claude Code sessions
# --------------------------------------------------------------------------
# Claude Code keeps one JSON file per running session in ~/.claude/sessions/
# (pid, sessionId, startedAt, status "busy"/"idle"). Each session gets a ring segment:
#   idle     -> outline
#   working  -> half filled   (status "busy")
#   finished -> filled        (went busy -> idle; back to an outline once you
#                              focus that session's terminal)
C_NONE, C_IDLE, C_BUSY, C_DONE = 0, 1, 2, 3   # = ring: none, outline, half, filled
CLAUDE_MAX = 8                     # segments around the Claude mascot
CLAUDE_STATE_NAMES = {C_IDLE: "idle", C_BUSY: "working", C_DONE: "finished"}


def _run(cmd, timeout=2):
    """Run a helper command, return stdout or None. Never raises."""
    try:
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    except (OSError, subprocess.SubprocessError):
        return None


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    _k32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
    _k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))


def pid_alive(pid, proc_start=None):
    if IS_LINUX:
        try:
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
        except OSError:
            return False
        # procStart is the kernel start time: guards against a reused pid
        return not proc_start or not str(proc_start).isdigit() or fields[19] == str(proc_start)
    if IS_WINDOWS:
        # (os.kill(pid, 0) would terminate the process on Windows)
        h = _k32.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = wintypes.DWORD()
        ok = _k32.GetExitCodeProcess(h, ctypes.byref(code))
        _k32.CloseHandle(h)
        return bool(ok) and code.value == 259     # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


class ProcTable:
    """pid -> parent / terminal / is-in-the-foreground, per OS."""

    def __init__(self):
        self._ps = {}
        if IS_MACOS:
            for line in (_run(["ps", "-A", "-o", "pid=,ppid=,stat=,tty="]) or "").splitlines():
                parts = line.split()
                if len(parts) >= 4 and parts[0].isdigit() and parts[1].isdigit():
                    tty = None if parts[3] in ("??", "-") else "/dev/" + parts[3]
                    self._ps[int(parts[0])] = (int(parts[1]), tty, "+" in parts[2])
        elif IS_WINDOWS:
            snap = _k32.CreateToolhelp32Snapshot(0x2, 0)       # TH32CS_SNAPPROCESS
            if snap and snap != ctypes.c_void_p(-1).value:
                e = _PROCESSENTRY32W()
                e.dwSize = ctypes.sizeof(e)
                ok = _k32.Process32FirstW(snap, ctypes.byref(e))
                while ok:
                    self._ps[e.th32ProcessID] = (e.th32ParentProcessID, None, True)
                    ok = _k32.Process32NextW(snap, ctypes.byref(e))
                _k32.CloseHandle(snap)

    def info(self, pid):
        """(ppid, tty, foreground) or None."""
        if not IS_LINUX:
            return self._ps.get(pid)
        try:
            with open(f"/proc/{pid}/stat") as f:
                fields = f.read().rsplit(")", 1)[1].split()
        except OSError:
            return None
        ppid, pgrp, tpgid = int(fields[1]), int(fields[2]), int(fields[5])
        try:
            tty = os.readlink(f"/proc/{pid}/fd/0")
            tty = tty if tty.startswith("/dev/") else None
        except OSError:
            tty = None
        return ppid, tty, pgrp == tpgid

    def ancestors(self, pid):
        seen = set()
        while pid and pid not in seen:
            seen.add(pid)
            info = self.info(pid)
            if not info:
                break
            pid = info[0]
            yield pid


def focused_app():
    """(pid, bundle id or None) of the app owning the focused window, or None."""
    if IS_LINUX:
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") and shutil.which("hyprctl"):
            try:
                return json.loads(_run(["hyprctl", "activewindow", "-j"]) or "{}").get("pid"), None
            except ValueError:
                return None
        if os.environ.get("DISPLAY") and shutil.which("xdotool"):
            out = (_run(["xdotool", "getactivewindow", "getwindowpid"]) or "").strip()
            return (int(out), None) if out.isdigit() else None
        return None
    if IS_MACOS:
        asn = (_run(["lsappinfo", "front"]) or "").strip()
        out = _run(["lsappinfo", "info", asn]) if asn else None
        m = re.search(r"\bpid\s*=\s*(\d+)", out or "")
        if not m:
            return None
        b = re.search(r'bundleID\s*=\s*"([^"]+)"', out)
        return int(m.group(1)), (b.group(1) if b else None)
    if IS_WINDOWS:
        hwnd = _u32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wintypes.DWORD()
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value, None
    return None


def find_wezterm():
    return shutil.which("wezterm") or next(
        (p for p in ("/opt/homebrew/bin/wezterm", "/usr/local/bin/wezterm",
                     "/Applications/WezTerm.app/Contents/MacOS/wezterm") if os.path.isfile(p)),
        None)


def wezterm_focused_tty(gui_pid):
    """Terminal of the focused WezTerm pane (WezTerm runs all windows in one process)."""
    dirs = [os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), "wezterm"),
            os.path.expanduser("~/.local/share/wezterm")]
    sock = next((os.path.join(d, f"gui-sock-{gui_pid}") for d in dirs
                 if os.path.exists(os.path.join(d, f"gui-sock-{gui_pid}"))), None)
    wez = find_wezterm() if sock else None
    if not wez:
        return None
    env = dict(os.environ, WEZTERM_UNIX_SOCKET=sock)
    # --no-auto-start: never spawn a mux server if the socket is stale
    def cli(*args):
        try:
            out = subprocess.run([wez, "cli", "--no-auto-start", *args, "--format", "json"],
                                 capture_output=True, text=True, timeout=2, env=env,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            return json.loads(out)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
    clients = cli("list-clients") or []
    pane = next((c.get("focused_pane_id") for c in clients if c.get("pid") == gui_pid), None)
    if pane is None and clients:
        pane = clients[0].get("focused_pane_id")
    for p in cli("list") or []:
        if p.get("pane_id") == pane:
            return p.get("tty_name") or None
    return None


MAC_TTY_SCRIPTS = {
    "com.apple.Terminal": 'tell application "Terminal" to get tty of selected tab of front window',
    "com.googlecode.iterm2": 'tell application "iTerm2" to get tty of current session of current window',
}


def focused_tty(app_pid, bundle):
    """Terminal device of the focused tab/pane, when the terminal app can tell us."""
    tty = wezterm_focused_tty(app_pid)
    if tty:
        return tty
    if IS_MACOS and bundle in MAC_TTY_SCRIPTS:
        # first use asks once for permission to control Terminal / iTerm2
        out = (_run(["osascript", "-e", MAC_TTY_SCRIPTS[bundle]]) or "").strip()
        return out if out.startswith("/dev/") else None
    return None


class FocusCheck:
    """Is a given Claude process the one in the focused terminal tab?"""

    def __init__(self):
        self.procs = ProcTable()
        app = focused_app()
        self.app_pid = app[0] if app else None
        self.tty = focused_tty(*app) if app and app[0] else None

    def __call__(self, pid):
        if not self.app_pid:
            return False
        info = self.procs.info(pid)
        if not info or not info[2]:          # suspended / in the background of its shell
            return False
        if self.tty:                         # the terminal told us which tab is focused
            return info[1] == self.tty
        return self.app_pid in self.procs.ancestors(pid)   # whole terminal app is focused


def claude_sessions_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "sessions")


def read_claude_sessions():
    sessions = []
    for path in glob.glob(os.path.join(claude_sessions_dir(), "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                s = json.load(f)
            pid = int(s["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if s.get("kind", "interactive") != "interactive" or not s.get("sessionId"):
            continue
        if pid_alive(pid, s.get("procStart")):
            sessions.append(s)
    sessions.sort(key=lambda s: s.get("startedAt") or 0)
    return sessions


class ClaudeTracker:
    def __init__(self):
        self.prev = {}                       # sessionId -> state
        self.finished = 0                    # sessions that went working -> done in the last poll

    def poll(self):
        """Return [(session, state)] for the open sessions, oldest first."""
        out, focus = [], None
        self.finished = 0
        for s in read_claude_sessions():
            sid, prev = s["sessionId"], self.prev.get(s["sessionId"])
            if s.get("status", "idle") not in ("idle", "", None):
                state = C_BUSY
            elif prev in (C_BUSY, C_DONE):
                state = C_DONE
                self.finished += prev == C_BUSY      # (counts even if you're watching it)
            else:
                state = C_IDLE
            if state == C_DONE:
                if focus is None:
                    focus = FocusCheck()     # only look at windows when something finished
                if focus(int(s["pid"])):
                    state = C_IDLE
            out.append((s, state))
        self.prev = {s["sessionId"]: st for s, st in out}
        return out


def claude_payload(states):
    return ring_payload(states, CLAUDE_MAX)


# --------------------------------------------------------------------------
# Screen content
# --------------------------------------------------------------------------
def fit5(text):
    return text[:5].ljust(5)


def time_lines(lt):
    return fit5(time.strftime(TIME_FMT, lt)) + fit5(time.strftime(DATE_FMT, lt))


def ring_payload(states, size):
    """One byte per ring segment, padded with 0 (unknown -> empty ring)."""
    return bytes((list(states or []) + [R_NONE] * size)[:size])


# --------------------------------------------------------------------------
def run(once=False):
    dev = None
    last_minute = None
    last_pr_poll = 0.0
    prs_payload = ring_payload(None, PR_MAX)
    seen_prs = None                       # PR numbers already known (None until the first fetch)
    claude = ClaudeTracker()
    claude_sent = None
    while True:
        try:
            if dev is None:
                dev = open_device()
                if dev is None:
                    if once:
                        sys.exit("Corne not found (VID 4653 / PID 0001, usage page 0xFF60).")
                    time.sleep(3)
                    continue
                log("connected:", dev.path)
                last_minute = None        # resend everything after (re)connect
                last_pr_poll = 0.0
                claude_sent = None

            now = time.time()
            if now - last_pr_poll >= PR_POLL_SECONDS:
                prs = fetch_prs()
                last_pr_poll = now
                prs_payload = ring_payload(None if prs is None else [st for _, st in prs], PR_MAX)
                send(dev, CMD_PRS, prs_payload)
                if prs is not None:
                    numbers = {n for n, _ in prs}
                    if seen_prs is not None and numbers - seen_prs:
                        send(dev, CMD_EVENT, bytes([EVENT_NEW_PR]))
                    seen_prs = numbers

            lt = time.localtime()
            if lt.tm_min != last_minute:
                send(dev, CMD_TIME, time_lines(lt))
                send(dev, CMD_PRS, prs_payload)  # also refreshes the right half after TRRS replug
                claude_sent = None
                last_minute = lt.tm_min

            try:
                sessions = claude.poll()
            except Exception as e:            # never let this take the clock down
                log("claude sessions:", e)
                sessions = None
            if sessions is not None:
                payload = claude_payload([st for _, st in sessions])
                if payload != claude_sent:
                    send(dev, CMD_CLAUDE, payload)
                    claude_sent = payload
                if claude.finished:
                    send(dev, CMD_EVENT, bytes([EVENT_CLAUDE_DONE]))
            if once:
                dev.close()
                return
            time.sleep(1)
        except HID_ERRORS as e:
            log("device error:", e)
            if dev is not None:
                try:
                    dev.close()
                except Exception:
                    pass
            dev = None
            if once:
                sys.exit(f"Device error: {e}")
            time.sleep(3)


def list_devices():
    print(f"HID backend: {'Linux hidraw' if IS_LINUX else 'hidapi' if hid else 'MISSING - pip install hidapi'}")
    print(f"gh: {GH}")
    if hid is not None:
        for info in hid.enumerate(VID, PID):
            mark = "  <- VIA raw HID" if info.get("usage_page") == VIA_USAGE_PAGE else ""
            print(f"  {info['path']!r} usage_page=0x{info.get('usage_page', 0):04X}{mark}")
    else:
        print(f"  VIA raw HID: {find_hidraw_path()}")
    print(f"Claude sessions ({claude_sessions_dir()}):")
    focus = FocusCheck()
    print(f"  focused app pid={focus.app_pid} tty={focus.tty}")
    for s, _ in ClaudeTracker().poll():
        pid = int(s["pid"])
        print(f"  pid={pid:<7} status={s.get('status')!s:<6} focused={focus(pid)!s:<5} "
              f"cwd={s.get('cwd')}")


def main():
    global VERBOSE
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--once", action="store_true", help="send time + PRs once and exit")
    p.add_argument("--list", action="store_true", help="show the HID devices, focus and Claude sessions, then exit")
    p.add_argument("--react", choices=["claude", "pr"],
                   help="make the pet react once (as if a Claude session finished / a new PR), then exit")
    p.add_argument("-v", "--verbose", action="store_true", help="log what is sent")
    args = p.parse_args()
    VERBOSE = args.verbose or args.once or bool(args.react)
    if args.list:
        list_devices()
    elif args.react:
        dev = open_device()
        if dev is None:
            sys.exit("Corne not found (VID 4653 / PID 0001, usage page 0xFF60).")
        send(dev, CMD_EVENT, bytes([EVENT_CLAUDE_DONE if args.react == "claude" else EVENT_NEW_PR]))
        dev.close()
    else:
        try:
            run(once=args.once)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
