#!/bin/bash
# Runs as loxberry after an update: restore config and data saved by preupgrade.sh.
PDIR=$3
if [ -d /tmp/loxguard_upgrade/config ]; then
  cp -a /tmp/loxguard_upgrade/config/. "$LBPCONFIG/$PDIR/"
  echo "<OK> LoxGuard-Konfiguration wiederhergestellt"
fi
if [ -d /tmp/loxguard_upgrade/data ]; then
  cp -a /tmp/loxguard_upgrade/data/. "$LBPDATA/$PDIR/"
fi
rm -rf /tmp/loxguard_upgrade
exit 0
