#!/bin/bash
# Runs as root as the last install step: modem udev rule, ModemManager, hostname, then (re)start the daemon.
PDIR=$3
PBIN="$LBHOMEDIR/bin/plugins/$PDIR"

# DietPi: after renaming to "loxberry" the hostname is often missing in /etc/hosts. sudo then
# prints "unable to resolve host" and tries DNS on every call, which hangs when the internet is down.
HN=$(hostname)
if [ -n "$HN" ] && ! getent hosts "$HN" >/dev/null 2>&1; then
  if echo "127.0.1.1	$HN	# added by LoxGuard LTE" >> /etc/hosts; then
    echo "<OK> Hostname $HN added to /etc/hosts"
  else
    echo "<WARNING> Hostname $HN is missing in /etc/hosts (sudo: unable to resolve host)"
  fi
fi

chmod 755 "$PBIN/modem-setup.sh" 2>/dev/null
"$PBIN/modem-setup.sh" install
systemctl enable --now ModemManager >/dev/null 2>&1 && echo "<OK> ModemManager enabled" || echo "<WARNING> ModemManager could not be started"
if ! grep -q '^usb_max_current_enable=1' /boot/firmware/config.txt 2>/dev/null && grep -q 'Raspberry Pi 5' /proc/device-tree/model 2>/dev/null; then
  echo "<WARNING> Raspberry Pi 5: add usb_max_current_enable=1 to /boot/firmware/config.txt if the LTE modem resets under load"
fi
"$LBHOMEDIR/system/daemons/plugins/$2" >/dev/null 2>&1 &
echo "<OK> LoxGuard daemon started"
exit 0
