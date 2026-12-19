#!/bin/bash
# Runs as user loxberry after files were copied.
PDIR=$3
chmod 755 "$LBPBIN/$PDIR/loxguard.py" "$LBPBIN/$PDIR/modem-setup.sh" "$LBPBIN/$PDIR/loxguard-run.sh"
echo "<OK> LoxGuard LTE installed"
exit 0
