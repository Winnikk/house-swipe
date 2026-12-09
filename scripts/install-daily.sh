#!/bin/zsh
set -euo pipefail

LABEL="pl.house-swipe.daily"
HOUR="${1:-7}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
UV="$(command -v uv)"
TOOL_DIRS="$(dirname "$UV")"
for tool in codex claude node; do
  found="$(command -v "$tool" 2>/dev/null || true)"
  if [ -n "$found" ]; then TOOL_DIRS="$TOOL_DIRS:$(dirname "$found")"; fi
done
if ! command -v codex >/dev/null; then echo "warning: codex not found on PATH; the LLM extraction step will fail"; fi
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
LOG="$REPO/data/private/logs/daily.log"

mkdir -p "$(dirname "$PLIST")" "$(dirname "$LOG")"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$REPO</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-i</string><string>-s</string><string>$UV</string><string>run</string><string>house-swipe</string><string>daily</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>17</integer></dict>
  <key>StandardOutPath</key><string>$LOG</string>
  <key>StandardErrorPath</key><string>$LOG</string>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>$TOOL_DIRS:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
</dict>
</plist>
PLIST

LEGACY="pl.house-tinder.daily"
launchctl bootout "gui/$(id -u)/$LEGACY" 2>/dev/null || true
rm -f "$HOME/Library/LaunchAgents/$LEGACY.plist"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "installed: runs daily at $HOUR:17, log: $LOG"
echo "run now:   launchctl kickstart gui/$(id -u)/$LABEL"
echo "remove:    zsh scripts/uninstall-daily.sh"
