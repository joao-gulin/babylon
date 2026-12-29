#!/bin/bash
# Install the systemd user timers from systemd/, with this folder's path. Turn them on in the app or with systemctl --user.
set -euo pipefail
root=$(cd "$(dirname "$(realpath "$0")")/.." && pwd); to="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"; mkdir -p "$to"
for f in "$root"/systemd/tv-*; do
  t="$to/$(basename "$f")"; sed "s|@ROOT@|$root|g" "$f" > "$t.part"
  if cmp -s "$t.part" "$t"; then rm "$t.part"; echo "unchanged $(basename "$t")"; else mv "$t.part" "$t"; echo "installed $(basename "$t")"; fi
done
systemctl --user daemon-reload
