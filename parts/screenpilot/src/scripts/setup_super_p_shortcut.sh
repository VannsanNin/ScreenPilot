#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNNER="$APP_DIR/scripts/run_screenpilot.sh"
CUSTOM_PATH="/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/screenpilot/"

if ! command -v gsettings >/dev/null 2>&1; then
    echo "Error: gsettings is not installed."
    exit 1
fi

if [[ ! -x "$RUNNER" ]]; then
    echo "Error: missing executable runner at $RUNNER"
    exit 1
fi

# Free Super+P from GNOME's built-in display switch popup.
gsettings set org.gnome.mutter.keybindings switch-monitor "['XF86Display']"

CURRENT_BINDINGS="$(gsettings get org.gnome.settings-daemon.plugins.media-keys custom-keybindings)"
if [[ "$CURRENT_BINDINGS" == "@as []" || "$CURRENT_BINDINGS" == "[]" ]]; then
    NEW_BINDINGS="['$CUSTOM_PATH']"
elif [[ "$CURRENT_BINDINGS" == *"$CUSTOM_PATH"* ]]; then
    NEW_BINDINGS="$CURRENT_BINDINGS"
else
    NEW_BINDINGS="${CURRENT_BINDINGS%]}"
    if [[ "$NEW_BINDINGS" == "[" ]]; then
        NEW_BINDINGS="['$CUSTOM_PATH']"
    else
        NEW_BINDINGS="$NEW_BINDINGS, '$CUSTOM_PATH']"
    fi
fi

gsettings set org.gnome.settings-daemon.plugins.media-keys custom-keybindings "$NEW_BINDINGS"

SCHEMA="org.gnome.settings-daemon.plugins.media-keys.custom-keybinding:$CUSTOM_PATH"
gsettings set "$SCHEMA" name "ScreenPilot"
gsettings set "$SCHEMA" command "$RUNNER"
gsettings set "$SCHEMA" binding "<Super>p"

echo "Super+P is now bound to ScreenPilot."
echo "Shortcut command: $(gsettings get "$SCHEMA" command)"
