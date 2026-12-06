#!/bin/bash
# Runs as loxberry before an update: save config and data, the update replaces the plugin folders.
PDIR=$3
mkdir -p /tmp/loxguard_upgrade
cp -a "$LBPCONFIG/$PDIR/." /tmp/loxguard_upgrade/config/ 2>/dev/null
cp -a "$LBPDATA/$PDIR/." /tmp/loxguard_upgrade/data/ 2>/dev/null
echo "<OK> LoxGuard-Konfiguration gesichert"
exit 0
