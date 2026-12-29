#!/bin/sh
# Runs inside the rclone container: read-only TorBox mount.
[ -n "$TORBOX_API_KEY" ] || { echo "TORBOX_API_KEY is empty in .env"; sleep 60; exit 1; }
M=/srv/media/torbox
fusermount3 -uz "$M" 2>/dev/null || true
RCLONE_WEBDAV_PASS=$(printf %s "$TORBOX_API_KEY" | rclone obscure -) || exit 1
export RCLONE_WEBDAV_PASS; unset TORBOX_API_KEY
exec rclone mount :webdav: "$M" --read-only --allow-other --uid "${PUID:-1000}" --gid "${PGID:-1000}" --umask 022 \
  --dir-cache-time 5m --cache-dir /cache --vfs-cache-mode full --vfs-cache-max-size 40G \
  --vfs-cache-max-age 72h --vfs-read-chunk-size 16M --log-level INFO
