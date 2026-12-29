#!/bin/bash
# Installs NVIDIA's container toolkit, so that Docker can lend the card to Tunarr. scripts/setup-nvidia.py calls it when it is needed.
# Usage: sudo bash scripts/setup-nvidia-root.sh   It never installs or changes the NVIDIA driver.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
[ "$(id -u)" = 0 ] || { echo "Run this with sudo"; exit 1; }
REPO=https://nvidia.github.io/libnvidia-container
if ! command -v nvidia-ctk >/dev/null; then
  echo "Installing nvidia-container-toolkit..."
  if [ -e /run/ostree-booted ]; then echo "This system installs packages in its own way: add nvidia-container-toolkit yourself, then try again"; exit 1
  elif command -v pacman >/dev/null; then
    pacman -S --needed --noconfirm nvidia-container-toolkit || { echo "If a file was not found, update the system first, then try again"; exit 1; }
  elif command -v apt-get >/dev/null; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -q; apt-get install -yq --no-install-recommends ca-certificates curl gnupg
    # Another file for the same place, with another key, would stop apt from working
    if ! grep -rqs "$REPO" /etc/apt/sources.list /etc/apt/sources.list.d; then
      T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; KEY=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
      curl -fsSL "$REPO/gpgkey" -o "$T/key"; curl -fsSL "$REPO/stable/deb/nvidia-container-toolkit.list" -o "$T/list"
      gpg --dearmor < "$T/key" > "$T/key.gpg"; install -m 644 "$T/key.gpg" $KEY
      sed "s#deb https://#deb [signed-by=$KEY] https://#g" "$T/list" > "$T/list2"; install -m 644 "$T/list2" /etc/apt/sources.list.d/nvidia-container-toolkit.list
    fi
    apt-get update -q; apt-get install -yq nvidia-container-toolkit
  elif command -v dnf >/dev/null; then
    F=/etc/yum.repos.d/nvidia-container-toolkit.repo
    [ -e $F ] || { curl -fsSL "$REPO/stable/rpm/nvidia-container-toolkit.repo" -o $F.part; mv $F.part $F; }
    dnf install -y nvidia-container-toolkit
  elif command -v zypper >/dev/null; then
    zypper lr -u | grep -q "$REPO" || zypper ar "$REPO/stable/rpm/nvidia-container-toolkit.repo"
    zypper --non-interactive --gpg-auto-import-keys install nvidia-container-toolkit
  else echo "Install nvidia-container-toolkit with your package manager, then try again"; exit 1; fi
fi
[ -e /proc/driver/nvidia/version ] || { echo "The toolkit is installed, but the NVIDIA driver is not running. Install the driver or restart the computer, then try again"; exit 1; }
# The list of what a container needs from the driver. The toolkit's own service renews it at every start and driver update.
if [ -d /run/systemd/system ] && systemctl cat nvidia-cdi-refresh.service >/dev/null 2>&1; then
  systemctl enable --now nvidia-cdi-refresh.path; systemctl enable nvidia-cdi-refresh.service; systemctl restart nvidia-cdi-refresh.service
else mkdir -p /etc/cdi; nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml; fi
# Docker before 28.3 has this switched off
if [ "$(docker info --format '{{json .CDISpecDirs}}')" = "[]" ]; then
  echo "Switching on device lending in Docker, which restarts it..."
  command -v python3 >/dev/null; mkdir -p /etc/docker
  python3 -I - <<'P'
import json, os, shutil
f = '/etc/docker/daemon.json'; old = open(f).read() if os.path.exists(f) else ''
new = json.loads(old) if old.strip() else {}; new.setdefault('features', {})['cdi'] = True
if old: shutil.copy2(f, f + '.before-babylon')
with open(f + '.part', 'w') as o: json.dump(new, o, indent=2); o.write('\n')
os.replace(f + '.part', f)
P
  systemctl restart docker
  [ "$(docker info --format '{{json .CDISpecDirs}}')" != "[]" ] || { echo "This Docker is too old to lend the card: update it to version 28.3 or later"; exit 1; }
fi
echo "The system part is finished."
