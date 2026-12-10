#!/usr/bin/env bash
# Install corne-hostinfo as a systemd user service (Linux).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$here/../.."

install -Dm755 "$root/host/corne_hostinfo.py" "$HOME/.local/bin/corne-hostinfo"
install -Dm644 "$here/corne-hostinfo.service" "$HOME/.config/systemd/user/corne-hostinfo.service"

# udev rule so your user can open the keyboard's raw HID (and flash it)
if ! cmp -s "$here/50-corne.rules" /etc/udev/rules.d/50-corne.rules; then
    echo "Installing udev rule (needs sudo)..."
    sudo install -Dm644 "$here/50-corne.rules" /etc/udev/rules.d/50-corne.rules
    sudo udevadm control --reload-rules
    sudo udevadm trigger
fi

systemctl --user daemon-reload
systemctl --user enable corne-hostinfo
systemctl --user restart corne-hostinfo
echo "Done. Logs: journalctl --user -u corne-hostinfo -f"
