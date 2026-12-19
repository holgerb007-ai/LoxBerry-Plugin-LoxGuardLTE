#!/bin/bash
# LoxGuard LTE - keeps the daemon running: started by daemon/daemon as user loxberry.
# If loxguard.py ends (crash or unexpected exit), it is started again after a short pause.
# Stopped together with loxguard.py by: pkill -f "bin/plugins/<plugin>/loxguard"
DIR="$(dirname "$(readlink -f "$0")")"
LOGFILE="${LOXGUARD_LOGFILE:-/dev/null}"
pause=10
while [ -f "$DIR/loxguard.py" ]; do
  started=$(date +%s)
  python3 "$DIR/loxguard.py"
  rc=$?
  [ -f "$DIR/loxguard.py" ] || break   # plugin was uninstalled
  # ran for more than 10 minutes: start again quickly, otherwise wait longer (max. 5 min)
  if [ $(( $(date +%s) - started )) -gt 600 ]; then pause=10; else pause=$(( pause * 2 > 300 ? 300 : pause * 2 )); fi
  echo "$(date '+%Y-%m-%d %H:%M:%S') <ERROR> LoxGuard daemon ended (exit code $rc), restart in $pause s" >> "$LOGFILE"
  sleep "$pause"
done
