#!/bin/bash
# Short health check: prints only what matters, one line per topic.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
bad=$(docker ps -a --filter name=tv- --format '{{.Names}} {{.Status}}' | grep -vE ' Up ' ; docker ps --filter name=tv- --filter health=unhealthy --format '{{.Names}} unhealthy')
echo "containers: $(docker ps -q --filter name=tv- | wc -l)/$(docker compose config --services 2>/dev/null | wc -l) up${bad:+ | PROBLEM: $bad}"
w=''; for u in jellyfin:8096/health tunarr:8000/api/version seerr:5055/api/v1/status sonarr:8989/ping radarr:7878/ping prowlarr:9696/ping decypharr:8282/; do
  c=$(curl -s -m 8 -o /dev/null -w '%{http_code}' "localhost:${u#*:}"); [[ $c =~ ^[23] ]] || w+=" ${u%%:*}=$c"; done; echo "web pages: ${w:-all ok}"
echo "media: debrid $(timeout 10 ls /srv/media/decypharr/__all__ 2>/dev/null | wc -l) items | broken links $(timeout 20 find /srv/media/shows /srv/media/movies -xtype l 2>/dev/null | wc -l)"
echo "watching: $(curl -s -m 8 localhost:8000/api/sessions | jq '[.[][].numConnections]|add // 0' 2>/dev/null) on Tunarr"
echo "power: $([ "$(cat /sys/class/power_supply/ACAD/online)" = 1 ] && echo charger || echo battery) $(cat /sys/class/power_supply/BAT0/capacity)% | cpu $(($(cat "$(dirname "$(grep -l k10temp /sys/class/hwmon/*/name)")/temp1_input")/1000))C | gpu $(nvidia-smi --query-gpu=utilization.gpu,temperature.gpu --format=csv,noheader 2>&1 | head -1)"
[ -x scripts/status.local.sh ] && scripts/status.local.sh   # your own extra lines
echo "disk: $(df -h --output=avail / | tail -1 | xargs) free | last backup: $(ls -t backups/tv-*.tar.zst | head -1)"
