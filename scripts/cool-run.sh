#!/bin/bash
# Run a heavy command gently: one such job at a time, limited to about QUOTA/100 processor cores (120 by default),
# paused while the processor is above 95 C and resumed below 92 C. Usage: [QUOTA=200] cool-run.sh command args...
exec 9>"${XDG_RUNTIME_DIR:-/tmp}/cool-run.lock"; flock 9
u=cool-$$; temp() { for h in /sys/class/hwmon/hwmon*; do [ "$(cat $h/name)" = k10temp ] && echo $(( $(cat $h/temp1_input) / 1000 )) && return; done; echo 0; }
systemd-run --user --scope -q --unit=$u -p CPUQuota=${QUOTA:-120}% nice "$@" 9>&- & p=$!
trap 'systemctl --user thaw $u.scope 2>/dev/null; systemctl --user stop $u.scope 2>/dev/null; exit 130' INT TERM
f=0; while kill -0 $p 2>/dev/null; do
  t=$(temp); if [ $f = 0 ] && [ $t -gt 95 ]; then systemctl --user freeze $u.scope 2>/dev/null && f=1; elif [ $f = 1 ] && [ $t -lt 92 ]; then systemctl --user thaw $u.scope && f=0; fi
  sleep 1; done
wait $p
