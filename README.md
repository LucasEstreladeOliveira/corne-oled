# Corne OLED: Puffle pet, clock, GitHub PRs and Claude Code sessions

Custom QMK/VIA firmware for the **Corne (crkbd rev1)** split keyboard, plus a small host program that feeds the OLEDs:

- **Left screen:** layer, Shift indicator, WPM, and the **time and date** from your computer
- **Right screen:** the GitHub logo in a ring with one segment per **open pull request**, the Claude Code mascot in a ring with one segment per open **Claude Code session**, and an animated **Puffle** pet that reacts to typing, to finished Claude sessions and to new PRs

![Puffle frames: grin, smile, content, worried, snooze, surprised](firmware/keymaps/via/puffle_frames.png)

```
corne-oled/
├── firmware/keymaps/via/     QMK keymap (keymap.c, puffle_pet.h, ...)
├── firmware/patches/         small patch to keyboards/crkbd/crkbd.c
├── host/corne_hostinfo.py    host program (Linux, macOS, Windows)
└── install/{linux,macos,windows}/
```

## How it works

The host program talks to the keyboard over VIA's raw HID interface (VID `4653`, PID `0001`, usage page `0xFF60`) using two custom commands handled in `via_command_kb()`:

| Command | Payload (32-byte report) | Shown on |
|---|---|---|
| `0x50` | `"HH:MM"` + `"DD/MM"` | left screen |
| `0x51` | 12 PR states | right screen, ring around the GitHub logo (sent to the right half over the split link) |
| `0x52` | 8 session states | right screen, ring around the Claude mascot |
| `0x53` | event: 1 = a Claude session finished, 2 = a new PR | the Puffle reacts (and the screens wake up) |

Each state byte is one ring segment: 0 = none, 1 = outline, 2 = half filled, 3 = filled. If a ring has nothing to show, it's drawn as a thin dotted circle.

The time is sent every minute. Your open PRs are fetched every 2 minutes through `gh api graphql`, oldest first: draft = outline, waiting for review = half filled, approved = filled. If `gh` fails, the GitHub ring is shown empty. You can change the formats in `TIME_FMT` and `DATE_FMT` and the PR rules in `pr_state()` without reflashing.

### The Puffle

A floating, fluffy, spiky head drawn from a 32×32 design sheet (`firmware/keymaps/via/puffle_pet.h`). Every frame keeps the design's outlined eyes; only the pupils, eyelids and mouth change.

| When | What it does |
|---|---|
| idle | loops grin → smile → content (eyes closed, "w" mouth) → worried, while floating up and down with its spikes swaying |
| any key | a small bop; keeps it awake |
| space | a big jump: crouch, stretch, leap, squash on landing |
| 10 s without typing | sleeps: content face ↔ squished snoozing face with "z Z" |
| a Claude session finishes | celebrates: two hops with sparkles |
| a new PR appears | surprised: pupils up, "o" mouth, a blinking "!", then a hop |

![reactions](firmware/keymaps/via/puffle_reactions.png)

The host program sends the two reactions. To try them without waiting:

```sh
python3 host/corne_hostinfo.py --react claude   # as if a Claude session finished
python3 host/corne_hostinfo.py --react pr       # as if a new PR appeared
```

A session counts as finished when it goes from working to done, even if you're watching it. A PR counts as new when its number wasn't open before. PRs already open when the program starts don't count.

The older spider pet (`spider_pet.h`) is still in the folder, but the keymap no longer uses it.

### Claude Code sessions

Each open interactive Claude Code session gets one segment of the ring around the Claude mascot, oldest first, up to 8:

| Segment | Meaning |
|---|---|
| outline | idle |
| half filled | working on a reply |
| filled | finished while you were somewhere else |

A filled segment goes back to an outline as soon as you focus the terminal tab that session runs in. If you're already watching a session when it finishes, it stays an outline.

The program reads the sessions and their busy/idle status from `~/.claude/sessions/`, which Claude Code keeps for each running session. It respects `CLAUDE_CONFIG_DIR`. No hooks or setup are needed. This is Claude Code's internal state, not a documented API, so a future Claude Code update could change it.

How focus is detected:

| OS | Focused window from | Per tab/pane with |
|---|---|---|
| Linux | Hyprland (`hyprctl`) or X11 (`xdotool`) | WezTerm |
| macOS | `lsappinfo` (front app) | WezTerm, Terminal.app, iTerm2 (the first use asks for permission to control the app) |
| Windows | the foreground window | none: focusing the terminal window clears all its sessions |

In other terminals, or inside tmux or zellij, focusing the terminal app clears all of its sessions. A session suspended with Ctrl+Z still gets a segment but never counts as focused.

`corne_hostinfo.py --list` shows the sessions it sees and which one is focused.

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

## Note on centering

On the 0.91" 128×32 OLEDs the Corne uses, the pixel area is only about 5.6 mm of the 11.5 mm glass, and it isn't centered in it. On these screens the glass shows more empty margin on the right, so everything is drawn 2 px right of center (`X_SHIFT` in `keymap.c`). That's as far as it goes while the rings stay whole and the widest text still fits. An OLED cover whose window frames only the lit area hides the rest of the difference.

## License

GPL-2.0-or-later, the same license as QMK.
