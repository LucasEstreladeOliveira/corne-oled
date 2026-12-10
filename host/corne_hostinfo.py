#!/usr/bin/env python3
"""Feed the Corne's OLEDs with time/date and your open GitHub PRs.

Runs on Linux, macOS and Windows. Talks to the keyboard over VIA's raw HID
interface (usage page 0xFF60) using two custom commands understood by the
firmware in ../firmware/keymaps/via/keymap.c:

  0x50 + "HH:MM" + "DD/MM"   -> left screen, bottom (10 chars)
  0x51 + 5 unused + count    -> right screen, under the GitHub logo (10 chars)

The screens are 5 characters wide, so everything here is formatted to 5 chars.
Change TIME_FMT / DATE_FMT / pr_lines() to taste - no reflashing needed.

HID access:
  * Windows / macOS: needs the `hidapi` package  (pip install hidapi)
  * Linux: uses /dev/hidraw* directly, no dependencies
    (needs the udev rule in install/linux/50-corne.rules)

PR count: uses the GitHub CLI (`gh`), logged in with `gh auth login`.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time

VID, PID = 0x4653, 0x0001          # foostan Corne (QMK)
VIA_USAGE_PAGE = 0xFF60
REPORT_SIZE = 32
CMD_TIME, CMD_PRS = 0x50, 0x51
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
    payload = bytes([cmd]) + text.encode("ascii", "replace")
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


def fetch_prs():
    """Return a list of PR numbers (open, authored by you) or None on error."""
    try:
        out = subprocess.run(
            [GH, "search", "prs", "--author=@me", "--state=open",
             "--json", "number", "--limit", "50"],
            capture_output=True, text=True, timeout=30, check=True,
            # no console window flashing up when run with pythonw on Windows
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        return [pr["number"] for pr in json.loads(out)]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError) as e:
        log("gh failed:", e)
        return None


# --------------------------------------------------------------------------
# Screen content
# --------------------------------------------------------------------------
def fit5(text):
    return text[:5].ljust(5)


def time_lines(lt):
    return fit5(time.strftime(TIME_FMT, lt)) + fit5(time.strftime(DATE_FMT, lt))


def pr_lines(prs):
    # first 5 chars unused (the firmware draws the GitHub logo there), then the count
    return fit5("") + fit5("?" if prs is None else str(len(prs)))


# --------------------------------------------------------------------------
def run(once=False):
    dev = None
    last_minute = None
    last_pr_poll = 0.0
    prs_text = pr_lines(None)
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

            now = time.time()
            if now - last_pr_poll >= PR_POLL_SECONDS:
                prs_text = pr_lines(fetch_prs())
                last_pr_poll = now
                send(dev, CMD_PRS, prs_text)

            lt = time.localtime()
            if lt.tm_min != last_minute:
                send(dev, CMD_TIME, time_lines(lt))
                send(dev, CMD_PRS, prs_text)  # also refreshes the right half after TRRS replug
                last_minute = lt.tm_min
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


def main():
    global VERBOSE
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--once", action="store_true", help="send time + PRs once and exit")
    p.add_argument("--list", action="store_true", help="show the matching HID devices and exit")
    p.add_argument("-v", "--verbose", action="store_true", help="log what is sent")
    args = p.parse_args()
    VERBOSE = args.verbose or args.once
    if args.list:
        list_devices()
    else:
        try:
            run(once=args.once)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
