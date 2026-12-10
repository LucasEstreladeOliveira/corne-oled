# Corne OLED: spider pet, clock and GitHub PRs

Custom QMK/VIA firmware for the **Corne (crkbd rev1)** split keyboard, plus a small host program that feeds the OLEDs:

- **Left screen:** layer, Shift indicator, WPM, and the **time and date** from your computer
- **Right screen:** an animated **spider pet** that reacts to typing (it jumps on space), and the number of your **open GitHub pull requests**

![spider](firmware/keymaps/via/spider_demo.gif)

```
corne-oled/
├── firmware/keymaps/via/     QMK keymap (keymap.c, spider_pet.h, ...)
├── firmware/patches/         small patch to keyboards/crkbd/crkbd.c
├── host/corne_hostinfo.py    host program (Linux, macOS, Windows)
└── install/{linux,macos,windows}/
```

## How it works

The host program talks to the keyboard over VIA's raw HID interface (VID `4653`, PID `0001`, usage page `0xFF60`) using two custom commands handled in `via_command_kb()`:

| Command | Payload (32-byte report) | Shown on |
|---|---|---|
| `0x50` | `"HH:MM"` + `"DD/MM"` | left screen |
| `0x51` | 5 unused chars + PR count | right screen, under the GitHub logo (sent to the right half over the split link) |

The time is sent every minute. PRs are fetched every 2 minutes with `gh search prs --author=@me --state=open`. If `gh` fails, the screen shows `?`. You can change the formats in `TIME_FMT`, `DATE_FMT` and `pr_lines()` without reflashing.

## 1. Firmware

```sh
cd qmk_firmware
cp -r /path/to/corne-oled/firmware/keymaps/via/* keyboards/crkbd/keymaps/via/
git apply /path/to/corne-oled/firmware/patches/crkbd-oled-init-user.patch
qmk flash -kb crkbd/rev1 -km via
```

The patch makes `oled_init_kb()` call `oled_init_user()`, so the keymap can set the screen rotation.

Flash **each half separately** with the TRRS cable unplugged: run the command, then double-tap reset. The Pro Micro bootloader sometimes closes before avrdude connects; if so, just retry. If you only changed the layout, you only need to flash the half with the USB cable.

> VIA keeps the keymap in EEPROM. It only reloads `keymap.c` when the firmware build date changes, so after a same-day reflash, reset the keymap from VIA.

## 2. Host program

Prerequisites on every OS:

- **Python 3.9+**
- **GitHub CLI**, logged in: `gh auth login`

To try it first, run it without installing:

```sh
python3 host/corne_hostinfo.py --list   # is the keyboard found?
python3 host/corne_hostinfo.py --once   # send time + PRs once, verbose
python3 host/corne_hostinfo.py -v       # run in the foreground with logging
```

On Windows and macOS, run `python -m pip install hidapi` first. Linux needs no extra packages: it uses `/dev/hidraw` directly.

### Linux (systemd)

```sh
./install/linux/install.sh
```

This installs `~/.local/bin/corne-hostinfo`, a systemd **user** service, and a udev rule (`50-corne.rules`, needs sudo) so your user can open the keyboard without root. VIA in the browser and flashing also use this rule.
Logs: `journalctl --user -u corne-hostinfo -f`

### macOS (launchd)

```sh
brew install python gh && gh auth login
./install/macos/install.sh
```

This creates a venv with `hidapi` under `~/Library/Application Support/corne-hostinfo` and a LaunchAgent that starts at login and restarts if the program stops.
Logs: `~/Library/Logs/corne-hostinfo.log`

### Windows

```powershell
winget install Python.Python.3.13 GitHub.cli
gh auth login
powershell -ExecutionPolicy Bypass -File install\windows\install.ps1
```

This creates a venv with `hidapi` under `%LOCALAPPDATA%\corne-hostinfo` and a Startup-folder shortcut that runs it hidden with `pythonw` at logon. It also starts the program right away.

### Notes

- The program waits for the keyboard and reconnects on its own after unplugging, sleep, or a reflash. It also resends the right screen after you reconnect the TRRS cable.
- VIA (or the VIA web app) can run at the same time. On macOS, if VIA can't connect while the program is running, stop the agent for a moment: `launchctl bootout gui/$(id -u)/com.github.corne-hostinfo`.

## License

GPL-2.0-or-later, the same license as QMK.
