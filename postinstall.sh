#!/bin/bash
# Runs as user loxberry after files were copied.
PDIR=$3
chmod 755 "$LBPBIN/$PDIR/loxguard.py"
echo "<OK> LoxGuard LTE installed"
exit 0
