#!/usr/bin/env bash
set -uo pipefail

SCRIPT_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
cd "$(dirname "$SCRIPT_PATH")/.."

# If launched from a file manager without a terminal, open a popup terminal to show logs
if [[ ! -t 1 && -z "${IN_POPUP_TERM:-}" ]]; then
  export IN_POPUP_TERM=1
  for term in x-terminal-emulator gnome-terminal konsole xfce4-terminal mate-terminal xterm; do
    if command -v "$term" >/dev/null 2>&1; then
      case "$term" in
        gnome-terminal|xfce4-terminal|mate-terminal)
          exec "$term" -- bash "$SCRIPT_PATH"
          ;;
        konsole)
          exec "$term" -e bash "$SCRIPT_PATH"
          ;;
        *)
          exec "$term" -e "bash \"$SCRIPT_PATH\""
          ;;
      esac
    fi
  done
fi

finish() {
  echo
  read -r -p "Press Enter to close..."
}
trap finish EXIT

branch="$(git branch --show-current 2>/dev/null || true)"
if [[ -z "$branch" ]]; then
  echo "Could not determine the current Git branch."
  exit 1
fi

echo "Current branch: $branch"
echo "Staging changes..."
if ! git add -A; then
  echo "Failed to stage changes."
  exit 1
fi

if git diff --cached --quiet; then
  echo "There are no changes to commit."
else
  echo "Committing changes..."
  if ! git commit -m "Update project"; then
    echo "Commit failed."
    exit 1
  fi
fi

echo "Pushing to origin/$branch..."
if ! git push -u origin "$branch"; then
  echo
  echo "Push failed. Review the message above."
  exit 1
fi

echo
echo "Push completed for branch: $branch"
