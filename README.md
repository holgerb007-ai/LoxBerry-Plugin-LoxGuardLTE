# LoxGuard LTE

**Deutsch** · [English](#english)

LoxBerry-4-Plugin für Notfall-Alarmierung per SMS über ein eigenes LTE-Modem. Funktioniert auch, wenn Internet oder Router ausgefallen sind. Der Datenaustausch mit dem Loxone Miniserver läuft über MQTT.

> **Version 0.4.0** für LoxBerry 4.
> LoxGuard ist eine zusätzliche Alarmierung und ersetzt keine zertifizierte Alarmanlage oder Notrufeinrichtung. SMS können verzögert ankommen oder verloren gehen. Nutzung ohne Gewähr und auf eigenes Risiko, siehe [Haftungsausschluss](#haftungsausschluss).

## Funktionen

- Alarmsystem mit den Zuständen Normal, Verdacht, Alarm und Entwarnung; alle Zeiten in Sekunden einstellbar
- Eingebaute Alarme: Internet, Miniserver nicht erreichbar, MQTT-Gateway, LoxBerry-Systemcheck, Unterspannung, LTE-Modem
- Eigene Alarme aus der Loxone Config per MQTT (`loxguard/alarm/<ID>` 1/0) mit Priorität Kritisch, Normal oder Info
- SMS jederzeit auch ohne Störung (`loxguard/sms`, `loxguard/sms/<Name|Gruppe>`, Weboberfläche)
- Bis zu 100 Empfänger, nach Priorität durchnummeriert; ein wichtigerer Alarm unterbricht einen laufenden Versand
- Gruppen mit Rechten: welche Alarme eine Gruppe bekommt und ob sie quittieren darf
- Erinnerungen und Quittierung per SMS-Antwort (OK, QUITT oder ACK; nur Gruppen mit Quittierrecht, nur eigene Alarme), per MQTT oder in der Weboberfläche; STATUS per SMS; unbekannte Nummern werden ignoriert
- Modem-Einrichtung: SIM-PIN, SMS-Zentrale (SMSC), SMS über LTE (`AT+CGSMS=3`), Modem wird automatisch eingeschaltet
- Statusseite mit Modem, Signal, Netz und Internet-Route; Warnung, wenn die Internet-Route über das Modem läuft
- SIM-Sendeprüfung (optional): nach 28 Tagen ohne SMS eine Test-SMS an eine eigene Nummer; schlägt das Senden fehl, meldet `loxguard/alarm_state/simcheck` = 2 das per MQTT an den Miniserver
- Konfiguration als Datei exportieren und wieder importieren
- Der Dienst startet sich nach einem Fehler selbst neu; `loxguard/status/daemon` meldet `online`/`offline` (im Miniserver überwachbar)
- Weboberfläche und SMS auf Deutsch und Englisch (SMS-Sprache einstellbar)

## Hardware

Getestet mit Raspberry Pi 5 und zwei Modems: Mcuzone M4GUSB (Modul Fibocom NL668-EU, USB) und Olimex USB-LTE4G-EU (Quectel EG800K-EU). Jedes Modem, das von ModemManager unterstützt wird, sollte funktionieren. Das NL668 meldet sich als `05c6:90b6` und bekommt vom Kernel keinen Treiber; das Plugin installiert dafür eine udev-Regel (`/etc/udev/rules.d/77-loxguard-modem.rules`) und schaltet das Modem nach dem Start selbst ein.

**Günstige Alternative (getestet):** Olimex USB-LTE4G-EU (Quectel EG800K-EU, LTE Cat 1 bis, USB-C, Nano-SIM, ca. 12 €). Das Modul meldet sich als `2c7c:6002`; der Linux-Treiber `option` kennt diese ID bereits (ttyUSB0–2, AT auf ttyUSB1), und ModemManager erkennt Quectel-Modems über sein Quectel-Plugin. Es läuft ohne zusätzliche Treiber oder udev-Regel. Zusätzlich bringt das Modul eine Netzwerkschnittstelle mit (`usb0` bzw. `enx…`, cdc_ether). Läuft die Standardroute darüber, zeigt LoxGuard eine Warnung, weil die Internet-Prüfung dann LTE statt des Hausanschlusses misst. Das Modul zieht kurzzeitig bis 2 A: kurzes, gutes USB-Kabel verwenden.

**Stromversorgung (Empfehlung):** Damit die Alarmierung auch bei Stromausfall funktioniert, LoxBerry und Modem über die **Loxone Power Supply & Backup** mit Backup-Batterien (3x 12 V) versorgen. Ein DC/DC-Wandler (24 V auf 5 V, für den Raspberry Pi 5 mindestens 5 A) speist den Pi aus der 24-V-Schiene, die über den Akku gepuffert ist.

## Installation

Am einfachsten über den **LoxBerry App Store** in der Plugin-Verwaltung (LoxGuard LTE suchen und installieren). Das Plugin ist im [LoxWiki](https://wiki.loxberry.de/plugins/loxguardlte/start) eingetragen und erscheint dadurch im App Store.

Alternativ die ZIP-Datei des aktuellen Releases von der [Release-Seite](https://github.com/holgerb007-ai/LoxBerry-Plugin-LoxGuardLTE/releases) herunterladen und unter *Plugin-Verwaltung → Plugin installieren* hochladen.

Updates kommen in beiden Fällen automatisch über die Plugin-Verwaltung.

Die Installation richtet zusätzlich ein:
- udev-Regel `/etc/udev/rules.d/77-loxguard-modem.rules` für das Fibocom NL668
- ModemManager läuft mit `--debug` (`/etc/systemd/system/ModemManager.service.d/loxguard.conf`), damit LoxGuard `AT+CGSMS=3` setzen kann; das Log-Level bleibt WARN
- sudo-Recht für `mmcli` für den Benutzer loxberry
- fehlt der Hostname in `/etc/hosts` (DietPi), wird er eingetragen

Bei der Deinstallation werden udev-Regel und ModemManager-Einstellung wieder entfernt; der `/etc/hosts`-Eintrag bleibt, weil sudo ihn braucht.

## Sicherheit

- Die SIM-PIN steht nicht in der Konfiguration, sondern verschlüsselt in `sim_pin.enc` (nur für den Benutzer loxberry lesbar). Sie wird in der Weboberfläche nie angezeigt und nicht exportiert. Der Schlüssel stammt aus der Geräte-ID (`/etc/machine-id`): die Datei allein, etwa in einer Kopie des Konfigurationsordners, verrät die PIN nicht. Wer vollen Zugriff auf den LoxBerry hat, kann sie aber lesen, weil der Dienst sie zum Entsperren braucht. Nach einem Umzug auf ein anderes Gerät die PIN neu eingeben.
- Die Exportdatei enthält Telefonnummern und SMS-Zentrale im Klartext: sicher aufbewahren.
- Über das sudo-Recht für `mmcli` und ModemManager mit `--debug` können Programme des Benutzers loxberry dem Modem Befehle schicken, auch AT-Befehle.
- SMS werden nur von eingetragenen Nummern angenommen; SMS-Befehle über MQTT kann jeder senden, der am MQTT-Broker angemeldet ist.

## Haftungsausschluss

LoxGuard LTE ist ein privates Open-Source-Projekt und wird kostenlos und ohne jede Gewähr unter der Apache License 2.0 bereitgestellt (siehe Abschnitte 7 und 8 der Lizenz). Es gibt keine Garantie, dass Alarme erkannt oder SMS zugestellt werden: Ausfälle von Mobilfunknetz, Modem, SIM-Karte, Stromversorgung, LoxBerry oder Software sind möglich. LoxGuard ersetzt keine zertifizierte Alarmanlage, Brandmeldeanlage oder Notrufeinrichtung. Installation und Nutzung erfolgen auf eigenes Risiko; der Autor haftet nicht für Schäden, die aus der Nutzung oder einem Ausfall entstehen, soweit das gesetzlich zulässig ist. Der Quellcode ist offen und kann vor dem Einsatz geprüft werden.

## Lizenz

Apache License 2.0, siehe [LICENSE](LICENSE).

---

## English

LoxBerry 4 plugin for emergency alerts by SMS through a dedicated LTE modem. It keeps working when the internet connection or the router is down. Data is exchanged with the Loxone Miniserver via MQTT.

> **Version 0.4.0** for LoxBerry 4.
> LoxGuard is an additional alerting path and does not replace a certified alarm system or emergency call device. SMS may arrive late or get lost. Provided without warranty, use at your own risk, see [Disclaimer](#disclaimer).

### Features

- Alarm system with the states normal, suspect, alarm and all-clear; all times configurable in seconds
- Built-in alarms: internet, Miniserver unreachable, MQTT gateway, LoxBerry health check, under-voltage, LTE modem
- Own alarms from Loxone Config via MQTT (`loxguard/alarm/<ID>` 1/0) with priority critical, normal or info
- Send SMS at any time, not only on faults (`loxguard/sms`, `loxguard/sms/<name|group>`, web interface)
- Up to 100 recipients, numbered by priority; a more important alarm interrupts a running send-out
- Groups with rights: which alarms a group receives and whether it may acknowledge
- Reminders and acknowledgement by SMS reply (OK, QUITT or ACK; only groups with the acknowledge right, only for alarms the sender receives), via MQTT or in the web interface; STATUS by SMS; unknown numbers are ignored
- Modem setup: SIM PIN, SMS centre (SMSC), SMS over LTE (`AT+CGSMS=3`), the modem is switched on automatically
- Status page with modem, signal, network and internet route; warning if the internet route runs over the modem
- SIM send check (optional): after 28 days without SMS, a test SMS to a separate number; if sending fails, `loxguard/alarm_state/simcheck` = 2 reports it to the Miniserver via MQTT
- Export the configuration to a file and import it again
- The service restarts itself after an error; `loxguard/status/daemon` reports `online`/`offline` (can be watched by the Miniserver)
- Web interface and SMS in German and English (SMS language configurable)

### Hardware

Tested with Raspberry Pi 5 and two modems: Mcuzone M4GUSB (Fibocom NL668-EU module, USB) and Olimex USB-LTE4G-EU (Quectel EG800K-EU). Any modem supported by ModemManager should work. The NL668 shows up as `05c6:90b6` and gets no kernel driver; the plugin installs a udev rule for it (`/etc/udev/rules.d/77-loxguard-modem.rules`) and switches the modem on after start.

**Low-cost alternative (tested):** Olimex USB-LTE4G-EU (Quectel EG800K-EU, LTE Cat 1 bis, USB-C, nano SIM, about EUR 12). It shows up as `2c7c:6002`, which the Linux `option` driver already knows (ttyUSB0–2, AT on ttyUSB1), and ModemManager handles Quectel modems with its Quectel plugin. It works without extra drivers or udev rule. The module also exposes a network interface (`usb0`/`enx…`, cdc_ether); if the default route runs over it, LoxGuard shows a warning because the internet check would then measure LTE instead of the home connection. Bursts up to 2 A: use a short, good USB cable.

**Power supply (recommended):** to keep alerting during a power cut, power LoxBerry and the modem from the **Loxone Power Supply & Backup** with backup batteries (3x 12 V). A DC/DC converter (24 V to 5 V, at least 5 A for a Raspberry Pi 5) feeds the Pi from the battery-backed 24 V rail.

### Installation

The easiest way is the **LoxBerry App Store** in the plugin management (search for LoxGuard LTE and install it). The plugin is listed in the [LoxWiki](https://wiki.loxberry.de/plugins/loxguardlte/start), which makes it appear in the App Store.

Alternatively, download the ZIP of the latest release from the [releases page](https://github.com/holgerb007-ai/LoxBerry-Plugin-LoxGuardLTE/releases) and upload it under *Plugin Management → Install plugin*.

Either way, updates arrive automatically through the plugin management.

The installation also sets up:
- udev rule `/etc/udev/rules.d/77-loxguard-modem.rules` for the Fibocom NL668
- ModemManager runs with `--debug` (`/etc/systemd/system/ModemManager.service.d/loxguard.conf`) so LoxGuard can set `AT+CGSMS=3`; the log level stays at WARN
- sudo right for `mmcli` for the user loxberry
- if the host name is missing in `/etc/hosts` (DietPi), it is added

Uninstalling removes the udev rule and the ModemManager setting again; the `/etc/hosts` entry stays because sudo needs it.

### Security

- The SIM PIN is not kept in the configuration but encrypted in `sim_pin.enc` (readable only by the user loxberry). It is never shown in the web interface and not exported. The key comes from the device ID (`/etc/machine-id`): the file alone, e.g. in a copy of the config folder, does not reveal the PIN. Anyone with full access to the LoxBerry can still read it, because the service needs it to unlock the SIM. After moving to another device, enter the PIN again.
- The export file contains phone numbers and the SMS centre in plain text: keep it safe.
- Through the sudo right for `mmcli` and ModemManager with `--debug`, programs of the user loxberry can send commands to the modem, including AT commands.
- SMS are only accepted from configured numbers; SMS commands via MQTT can be sent by anyone logged in to the MQTT broker.

### Disclaimer

LoxGuard LTE is a private open-source project, provided free of charge and without any warranty under the Apache License 2.0 (see sections 7 and 8 of the license). There is no guarantee that alarms are detected or SMS are delivered: the mobile network, modem, SIM card, power supply, LoxBerry or software can fail. LoxGuard does not replace a certified alarm system, fire alarm system or emergency call device. Installation and use are at your own risk; the author is not liable for any damage resulting from its use or failure, to the extent permitted by law. The source code is open and can be reviewed before use.

### License

Apache License 2.0, see [LICENSE](LICENSE).
