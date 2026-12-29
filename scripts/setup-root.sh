#!/bin/bash
# One-time system setup. Run with: sudo bash scripts/setup-root.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this with sudo"; exit 1; }
U=${SUDO_USER:-$(id -nu "${PKEXEC_UID:?Run this with sudo from your own account}")}
LAN=${LAN:-$(ip -4 route show scope link | awk '$1 ~ /\// && $3 !~ /^(docker|br-|veth|virbr|tun|tailscale)/ {print $1; exit}')}; [ -n "$LAN" ] || { echo "Set LAN, for example LAN=192.168.1.0/24"; exit 1; }
install -d -o $U -g $U /srv/media /srv/media/{shows,movies,decypharr,commercials,commercials/2000s,commercials/2010s}
systemctl enable --now docker.service
usermod -aG docker $U     # note: docker access is equivalent to admin access
for p in 8096 8000; do
  ufw allow from $LAN to any port $p proto tcp comment tv
  ufw route allow proto tcp from $LAN to any port $p comment tv
done
ufw reload
# With an NVIDIA card whose driver runs: what Docker needs to use it. A problem here does not stop the rest.
if [ -e /proc/driver/nvidia/version ]; then bash "$(dirname "$(realpath "$0")")/setup-nvidia-root.sh" || echo "Continuing without the NVIDIA card. Try again later under Setup."; fi
echo "Setup finished."
