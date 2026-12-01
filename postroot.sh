#!/bin/bash
# Runs as root as the last install step: make sure ModemManager runs, then (re)start the daemon.
PDIR=$3
systemctl enable --now ModemManager >/dev/null 2>&1 && echo "<OK> ModemManager enabled" || echo "<WARNING> ModemManager could not be started"
if ! grep -q '^usb_max_current_enable=1' /boot/firmware/config.txt 2>/dev/null && grep -q 'Raspberry Pi 5' /proc/device-tree/model 2>/dev/null; then
  echo "<WARNING> Raspberry Pi 5: add usb_max_current_enable=1 to /boot/firmware/config.txt if the LTE modem resets under load"
fi
"$LBHOMEDIR/system/daemons/plugins/$2" >/dev/null 2>&1 &
echo "<OK> LoxGuard daemon started"
exit 0
