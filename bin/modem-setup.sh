#!/bin/bash
# LoxGuard LTE - runs as root (postroot.sh): install the udev rule for USB modems
# without kernel driver binding and apply it right away for a modem that is plugged in.
# Usage: modem-setup.sh install | remove
RULE=/etc/udev/rules.d/77-loxguard-modem.rules
SRC="$(dirname "$(readlink -f "$0")")/77-loxguard-modem.rules"
IDS="05c6:90b6"   # Fibocom NL668-EU

MMCONF=/etc/systemd/system/ModemManager.service.d/loxguard.conf

if [ "$1" = "remove" ]; then
  rm -f "$RULE"
  if [ -f "$MMCONF" ]; then
    rm -f "$MMCONF"; systemctl daemon-reload; systemctl try-restart ModemManager
  fi
  udevadm control --reload-rules 2>/dev/null
  echo "<OK> udev rule removed"
  exit 0
fi

if ! install -m 644 "$SRC" "$RULE"; then
  echo "<WARNING> udev rule could not be installed to $RULE"
  exit 0
fi
udevadm control --reload-rules 2>/dev/null
echo "<OK> udev rule installed ($RULE)"

# ModemManager with --debug: allows "mmcli --command" (AT commands), which LoxGuard needs
# to set AT+CGSMS=3 (SMS over LTE) on modems like the Fibocom NL668. Log level stays at WARN.
MMBIN=$(command -v ModemManager || echo /usr/sbin/ModemManager)
WANT="[Service]
ExecStart=
ExecStart=$MMBIN --debug --log-level=WARN"
if [ "$(cat "$MMCONF" 2>/dev/null)" != "$WANT" ]; then
  mkdir -p "$(dirname "$MMCONF")"
  printf '%s\n' "$WANT" > "$MMCONF"
  systemctl daemon-reload
  systemctl try-restart ModemManager && echo "<OK> ModemManager restarted with --debug (AT commands for SMS setup)"
fi

# modem already plugged in: bind the driver now instead of waiting for a reboot
bound=0
for d in /sys/bus/usb/devices/*; do
  [ -f "$d/idVendor" ] || continue
  id="$(cat "$d/idVendor"):$(cat "$d/idProduct")"
  case " $IDS " in *" $id "*) ;; *) continue ;; esac
  modprobe option 2>/dev/null
  if ! grep -qs "^${id/:/ }" /sys/bus/usb-serial/drivers/option1/new_id; then
    echo "${id/:/ }" > /sys/bus/usb-serial/drivers/option1/new_id 2>/dev/null
  fi
  udevadm trigger --action=add "$d" 2>/dev/null
  echo "<OK> modem $id found, option driver bound"
  bound=1
done

if [ $bound = 1 ]; then
  udevadm settle --timeout=10 2>/dev/null
  # ModemManager only re-probes with the new udev tag after a restart
  if ! mmcli -L 2>/dev/null | grep -q '/Modem/'; then
    systemctl restart ModemManager 2>/dev/null && echo "<OK> ModemManager restarted, the modem appears in about 30 s"
  fi
fi
exit 0
