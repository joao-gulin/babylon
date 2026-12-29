#!/bin/bash
# Weekly copy of all settings; pauses the apps briefly so databases are consistent.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
trap 'docker compose start jellyfin tunarr seerr sonarr radarr prowlarr decypharr' EXIT
docker compose stop jellyfin tunarr seerr sonarr radarr prowlarr decypharr
umask 077
tar --zstd -cf "backups/tv-$(date +%F).tar.zst" compose.yaml $(ls -d compose.override.yaml catalog.local.json channels 2>/dev/null) .env scripts config decypharr-patch
ls -1t backups/tv-*.tar.zst | tail -n +9 | xargs -r rm --
