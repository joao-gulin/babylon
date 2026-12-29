#!/bin/bash
# Lets devices on the home network reach Seerr. Run with sudo.
set -e
LAN=${LAN:-$(ip -4 route show scope link | awk '$1 ~ /\// && $3 !~ /^(docker|br-|veth|virbr|tun|tailscale)/ {print $1; exit}')}; [ -n "$LAN" ] || { echo "Set LAN, for example LAN=192.168.1.0/24"; exit 1; }
ufw allow from $LAN to any port 5055 proto tcp comment tv
ufw route allow proto tcp from $LAN to any port 5055 comment tv
