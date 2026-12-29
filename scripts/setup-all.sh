#!/bin/bash
# First-time setup of every service, in the order they need each other. Run setup-root.sh and fill in .env first.
# Usage: setup-all.sh   Meant for a new installation; the steps it calls keep existing settings.
set -euo pipefail
cd "$(dirname "$(realpath "$0")")/.."
[ -w /srv/media ] || { echo "Run setup-root.sh first"; exit 1; }
n=0; all=$(grep -c "^step " scripts/setup-all.sh)
step() { n=$((n + 1)); echo; echo "== $n/$all $*"; }   # the app shows this as progress
# The second number is how many minutes to wait
wait_for() { for _ in $(seq $((${2:-3} * 30))); do curl -fsS -m 3 -o /dev/null "http://localhost:$1" 2>/dev/null && return; sleep 2; done; echo "No answer from localhost:$1"; exit 1; }
# Docker would create missing folders as root
mkdir -p config/{jellyfin,tunarr,seerr,sonarr,radarr,prowlarr,decypharr} cache/{jellyfin,decypharr}; chmod 700 config
touch config/.installing   # the app knows from this that the setup did not reach its end
step "Checks"; python3 scripts/prepare.py
# Seerr always runs as user 1000
[ "$(id -u)" = 1000 ] || docker run --rm -v "$PWD/config/seerr:/d" --user 0 --entrypoint chown "$(docker compose config --images seerr)" -R 1000:1000 /d
step "First services"; docker compose up -d jellyfin tunarr seerr sonarr
# A transferred Jellyfin may upgrade its library first, which takes a while
wait_for 8096/health $([ -f config/imported.json ] && echo 45 || echo 5); wait_for 8000/api/version; wait_for 5055/api/v1/status; wait_for 8989/ping
step Jellyfin; python3 scripts/setup-jellyfin.py
step Tunarr; python3 scripts/setup-tunarr.py
step Seerr; python3 scripts/setup-seerr.py
step Sonarr; python3 scripts/setup-sonarr.py
step "Decypharr and Radarr settings"; python3 scripts/setup-decypharr.py config; python3 scripts/setup-radarr.py config
step "All services"; docker compose up -d
wait_for 7878/ping; wait_for 9696/ping; wait_for 8282/
# Optional, so a problem here does not stop the rest
step "NVIDIA card"; python3 scripts/setup-nvidia.py on || echo "Continuing without it. Try again later under Setup."
step Links; python3 scripts/setup-decypharr.py link; python3 scripts/setup-radarr.py link
python3 scripts/setup-jellyfin-scan.py; python3 scripts/setup-prowlarr.py
# They stay off until turned on under Automation
step Timers; scripts/install-timers.sh || echo "Continuing without them. Try again later under Setup."
rm config/.installing
echo; echo "Finished. Next: add an indexer. The passwords are under Setup in the app."
