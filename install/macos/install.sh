#!/usr/bin/env bash
# Install corne-hostinfo as a LaunchAgent (macOS): starts at login, restarts if it dies.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
root="$here/../.."
app="$HOME/Library/Application Support/corne-hostinfo"
label="com.github.corne-hostinfo"
plist="$HOME/Library/LaunchAgents/$label.plist"

command -v python3 >/dev/null || { echo "python3 not found (install it with: brew install python)"; exit 1; }
command -v gh >/dev/null || echo "warning: GitHub CLI not found - install with 'brew install gh' and run 'gh auth login'"

mkdir -p "$app" "$HOME/Library/LaunchAgents" "$HOME/Library/Logs"
python3 -m venv "$app/venv"
"$app/venv/bin/python" -m pip install --quiet --disable-pip-version-check --upgrade -r "$root/host/requirements.txt"
install -m755 "$root/host/corne_hostinfo.py" "$app/corne_hostinfo.py"

cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key><string>$label</string>
    <key>ProgramArguments</key>
    <array>
        <string>$app/venv/bin/python</string>
        <string>-I</string>
        <string>$app/corne_hostinfo.py</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
    </dict>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
    <key>StandardErrorPath</key><string>$HOME/Library/Logs/corne-hostinfo.log</string>
</dict>
</plist>
PLIST

launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$plist"
echo "Done. Logs: $HOME/Library/Logs/corne-hostinfo.log"
echo "Uninstall: launchctl bootout gui/\$(id -u)/$label && rm \"$plist\" && rm -r \"$app\""
