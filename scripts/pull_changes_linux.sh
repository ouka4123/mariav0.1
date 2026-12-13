#!/usr/bin/env bash

# Double-click updater to pull all Git changes on Linux/macOS.
# Automatically stashes uncommitted local edits before pulling and restores them after.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Re-open in a terminal emulator when launched from a file manager.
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

cd "$SCRIPT_DIR" || exit 1

if ! command -v git >/dev/null 2>&1; then
    echo "[ERROR] Git is not installed or not in PATH."
    read -r -p "Press Enter to close..."
    exit 1
fi

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
echo "Pulling latest changes on branch: $BRANCH"
echo

STASHED=0
if [ -n "$(git status --porcelain)" ]; then
    echo "Saving uncommitted local changes to stash..."
    git stash push -u -m "auto-stash-before-pull" || {
        echo "[ERROR] Failed to stash local changes."
        read -r -p "Press Enter to close..."
        exit 1
    }
    STASHED=1
fi

echo "Fetching all remotes..."
git fetch --all --prune
FETCH_STATUS=$?

PULL_STATUS=0
if [ "$FETCH_STATUS" -eq 0 ]; then
    echo "Pulling updates for '$BRANCH'..."
    git pull
    PULL_STATUS=$?
else
    PULL_STATUS=$FETCH_STATUS
fi

if [ "$STASHED" -eq 1 ]; then
    echo "Restoring local changes from stash..."
    if ! git stash pop; then
        echo
        echo "[WARNING] Merge conflict while restoring your local changes."
        echo "Your edits are still safely saved in 'git stash list'."
        read -r -p "Press Enter to close..."
        exit 1
    fi
fi

echo
if [ "$PULL_STATUS" -eq 0 ]; then
    echo "Done! Repository is up to date."
else
    echo "[ERROR] Git pull finished with exit code $PULL_STATUS."
fi

read -r -p "Press Enter to close..."
exit "$PULL_STATUS"
