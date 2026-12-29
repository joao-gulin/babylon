#!/bin/bash
# One-time system setup. Run with: sudo bash scripts/setup-root.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "Run this with sudo"; exit 1; }
U=${SUDO_USER:-$(id -nu "${PKEXEC_UID:?Run this with sudo from your own account}")}
LAN=${LAN:-$(ip -4 route show scope link | awk '$1 ~ /\// && $3 !~ /^(docker|br-|veth|virbr|tun|tailscale)/ {print $1; exit}')}; [ -n "$LAN" ] || { echo "Set LAN, for example LAN=192.168.1.0/24"; exit 1; }
# A new Arch has no package lists yet. Lists that are there stay as they are: new ones without an update of the system can break it.
arch_lists() { compgen -G "/var/lib/pacman/sync/*.db" >/dev/null || pacman -Sy; }
install_docker() {
  echo "Installing Docker..."
  if [ -e /run/ostree-booted ]; then echo "This system installs packages in its own way: add Docker with Compose yourself, then try again"; exit 1
  elif command -v pacman >/dev/null; then arch_lists; pacman -S --needed --noconfirm docker docker-compose docker-buildx || { echo "If a file was not found, update the system first, then try again"; exit 1; }
  elif command -v apt-get >/dev/null; then
    export DEBIAN_FRONTEND=noninteractive; . /etc/os-release
    # Systems made from Ubuntu or Debian use the packages of the one they come from
    if [ -n "${UBUNTU_CODENAME:-}" ]; then BASE=ubuntu; NAME=$UBUNTU_CODENAME; else BASE=debian; NAME=${DEBIAN_CODENAME:-$VERSION_CODENAME}; fi
    apt-get update -q; apt-get install -yq ca-certificates curl acl; install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/$BASE/gpg -o /etc/apt/keyrings/docker.asc; chmod a+r /etc/apt/keyrings/docker.asc
    printf 'Types: deb\nURIs: https://download.docker.com/linux/%s\nSuites: %s\nComponents: stable\nArchitectures: %s\nSigned-By: /etc/apt/keyrings/docker.asc\n' $BASE "$NAME" "$(dpkg --print-architecture)" > /etc/apt/sources.list.d/docker.sources
    apt-get update -q; apt-get install -yq docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  elif command -v dnf >/dev/null; then
    . /etc/os-release; case $ID in fedora) D=fedora ;; rhel) D=rhel ;; *) D=centos ;; esac
    command -v curl >/dev/null || dnf install -y curl
    curl -fsSL https://download.docker.com/linux/$D/docker-ce.repo -o /etc/yum.repos.d/docker-ce.repo
    dnf install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  elif command -v zypper >/dev/null; then zypper --non-interactive install docker docker-compose docker-buildx
  else echo "Install Docker with Compose first, then try again"; exit 1; fi
}
# What the scripts call. Something missing here does not stop the rest: the app shows it under Setup.
install_tools() {
  local need=(); command -v python3 >/dev/null || need+=(python3); command -v curl >/dev/null || need+=(curl); command -v jq >/dev/null || need+=(jq); command -v ffmpeg >/dev/null || need+=(ffmpeg); command -v fc-match >/dev/null || need+=(fontconfig)
  [ ${#need[@]} -gt 0 ] || return 0
  echo "Installing ${need[*]}..."
  if [ -e /run/ostree-booted ]; then return 1
  elif command -v pacman >/dev/null; then arch_lists; pacman -S --needed --noconfirm "${need[@]/python3/python}"
  elif command -v apt-get >/dev/null; then export DEBIAN_FRONTEND=noninteractive; apt-get update -q; apt-get install -yq "${need[@]}"
  elif command -v dnf >/dev/null; then . /etc/os-release; [ "$ID" = fedora ] && need=("${need[@]/ffmpeg/ffmpeg-free}")
    # One by one: RHEL and its relatives have no ffmpeg of their own, and that must not hold up the others
    local p bad=0; for p in "${need[@]}"; do dnf install -y "$p" || bad=1; done; return $bad
  elif command -v zypper >/dev/null; then zypper --non-interactive install "${need[@]}"
  else return 1; fi
}
install_tools || echo "Not everything could be installed. Install python3, curl, jq, ffmpeg and fontconfig yourself."
# Docker that is already here is left as it is
command -v docker >/dev/null && docker compose version >/dev/null 2>&1 || install_docker
install -d -o $U -g $U /srv/media /srv/media/{shows,movies,decypharr,commercials,commercials/2000s,commercials/2010s}
systemctl enable --now docker.service
usermod -aG docker $U     # note: docker access is equivalent to admin access
if command -v ufw >/dev/null; then
  for p in 8096 8000; do
    ufw allow from $LAN to any port $p proto tcp comment tv
    ufw route allow proto tcp from $LAN to any port $p comment tv
  done
  ufw reload
fi
# With an NVIDIA card whose driver runs: what Docker needs to use it. A problem here does not stop the rest.
if [ -e /proc/driver/nvidia/version ]; then bash "$(dirname "$(realpath "$0")")/setup-nvidia-root.sh" || echo "Continuing without the NVIDIA card. Try again later under Setup."; fi
# The group counts from the next sign-in. This lets the account in until then.
if command -v setfacl >/dev/null && setfacl -m "u:$U:rw" /run/docker.sock; then echo "Setup finished."; else echo "Setup finished. Now log out and in again."; fi
