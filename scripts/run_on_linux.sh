#!/usr/bin/env bash

# Double-click launcher for the Django development server on Linux/macOS.
# The project directory is resolved from this script's location so the
# launcher also works when opened from a file manager.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON="$SCRIPT_DIR/.venv/bin/python"

# A file manager may execute this script without attaching a terminal.
# Re-open it inside the first available terminal emulator so the Django
# server output remains visible after a double-click.
if [ -z "${MAIRA_TERMINAL:-}" ] && [ ! -t 1 ]; then
    export MAIRA_TERMINAL=1

    if command -v x-terminal-emulator >/dev/null 2>&1; then
        exec x-terminal-emulator -e "$0"
    elif command -v gnome-terminal >/dev/null 2>&1; then
        exec gnome-terminal -- bash -c 'exec "$1"' bash "$0"
    elif command -v konsole >/dev/null 2>&1; then
        exec konsole -e "$0"
    elif command -v xfce4-terminal >/dev/null 2>&1; then
        exec xfce4-terminal --command="$0"
    elif command -v mate-terminal >/dev/null 2>&1; then
        exec mate-terminal --command="$0"
    fi
fi

if [ ! -x "$PYTHON" ]; then
    echo "[ERROR] Python virtual environment not found:"
    echo "        $PYTHON"
    echo
    echo "Create it with: python3 -m venv .venv"
    echo "Then install dependencies with: .venv/bin/python -m pip install -r requirements.txt"
    read -r -p "Press Enter to close..."
    exit 1
fi

cd "$SCRIPT_DIR"
echo "Starting Maira Bijouterie at http://127.0.0.1:8000"
echo "Press Ctrl+C to stop the server."
echo

"$PYTHON" manage.py runserver
STATUS=$?

echo
echo "Django stopped with exit code $STATUS."
read -r -p "Press Enter to close..."
exit "$STATUS"
