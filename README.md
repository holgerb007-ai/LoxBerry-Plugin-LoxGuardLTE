# LoxGuard LTE

**Deutsch** · [English](#english)

LoxBerry-4-Plugin für Notfall-Alarmierung per SMS über ein eigenes LTE-Modem. Funktioniert auch, wenn Internet oder Router ausgefallen sind. Der Datenaustausch mit dem Loxone Miniserver läuft über MQTT.

> **Status: in Entwicklung (v0.4.0-beta.6).** Noch nicht für den Produktivbetrieb geeignet.
> LoxGuard ersetzt keine zertifizierte Alarmanlage oder Notrufeinrichtung.

## Funktionen

- Alarmsystem mit den Zuständen Normal, Verdacht, Alarm und Entwarnung; alle Zeiten in Sekunden einstellbar
- Eingebaute Alarme: Internet, Miniserver nicht erreichbar, MQTT-Gateway, LoxBerry-Systemcheck, Unterspannung, LTE-Modem
- Eigene Alarme aus der Loxone Config per MQTT (`loxguard/alarm/<ID>` 1/0) mit Priorität Kritisch, Normal oder Info
- SMS jederzeit auch ohne Störung (`loxguard/sms`, `loxguard/sms/<Name|Gruppe>`, Weboberfläche)
- Bis zu 100 Empfänger, nach Priorität durchnummeriert; ein wichtigerer Alarm unterbricht einen laufenden Versand
- Gruppen mit Rechten: welche Alarme eine Gruppe bekommt und ob sie quittieren darf
- Erinnerungen und Quittierung per SMS-Antwort (OK, QUITT oder ACK; nur Gruppen mit Quittierrecht, nur eigene Alarme), per MQTT oder in der Weboberfläche; STATUS per SMS; unbekannte Nummern werden ignoriert
- Weboberfläche und SMS auf Deutsch und Englisch (SMS-Sprache einstellbar)

## Hardware

Getestet wird mit Raspberry Pi 5 + Mcuzone M4GUSB (Modul NL668-EU, USB). Jedes Modem, das von ModemManager unterstützt wird, sollte funktionieren. Das NL668 meldet sich als `05c6:90b6` und bekommt vom Kernel keinen Treiber; das Plugin installiert dafür eine udev-Regel (`/etc/udev/rules.d/77-loxguard-modem.rules`) und schaltet das Modem nach dem Start selbst ein.

**Günstige Alternative (noch ungetestet):** Olimex USB-LTE4G-EU (Quectel EG800K-EU, LTE Cat 1 bis, USB-C, Nano-SIM, ca. 12 €). Das Modul meldet sich als `2c7c:6002`; der Linux-Treiber `option` kennt diese ID bereits (ttyUSB0–2, AT auf ttyUSB1), und ModemManager erkennt Quectel-Modems über sein Quectel-Plugin. Es sollte daher ohne Änderungen laufen. Zusätzlich bringt das Modul eine Netzwerkschnittstelle mit (`usb0` bzw. `enx…`, cdc_ether). Läuft die Standardroute darüber, zeigt LoxGuard eine Warnung, weil die Internet-Prüfung dann LTE statt des Hausanschlusses misst. Das Modul zieht kurzzeitig bis 2 A: kurzes, gutes USB-Kabel verwenden.

**Stromversorgung (Empfehlung):** Damit die Alarmierung auch bei Stromausfall funktioniert, LoxBerry und Modem über die **Loxone Power Supply & Backup** mit Backup-Batterien (3x 12 V) versorgen. Ein DC/DC-Wandler (24 V auf 5 V, für den Raspberry Pi 5 mindestens 5 A) speist den Pi aus der 24-V-Schiene, die über den Akku gepuffert ist.

## Installation

Repository als ZIP herunterladen und in LoxBerry unter *Plugin-Verwaltung → Plugin installieren* hochladen. Nach der Veröffentlichung erfolgt die Installation über den LoxBerry-4-App-Store.

## Lizenz

Apache License 2.0, siehe [LICENSE](LICENSE).

---

## English

LoxBerry 4 plugin for emergency alerts by SMS through a dedicated LTE modem. It keeps working when the internet connection or the router is down. Data is exchanged with the Loxone Miniserver via MQTT.

> **Status: in development (v0.4.0-beta.6).** Not yet ready for production use.
> LoxGuard does not replace a certified alarm system or emergency call device.

### Features

- Alarm system with the states normal, suspect, alarm and all-clear; all times configurable in seconds
- Built-in alarms: internet, Miniserver unreachable, MQTT gateway, LoxBerry health check, under-voltage, LTE modem
- Own alarms from Loxone Config via MQTT (`loxguard/alarm/<ID>` 1/0) with priority critical, normal or info
- Send SMS at any time, not only on faults (`loxguard/sms`, `loxguard/sms/<name|group>`, web interface)
- Up to 100 recipients, numbered by priority; a more important alarm interrupts a running send-out
- Groups with rights: which alarms a group receives and whether it may acknowledge
- Reminders and acknowledgement by SMS reply (OK, QUITT or ACK; only groups with the acknowledge right, only for alarms the sender receives), via MQTT or in the web interface; STATUS by SMS; unknown numbers are ignored
- Web interface and SMS in German and English (SMS language configurable)

### Hardware

Tested with Raspberry Pi 5 + Mcuzone M4GUSB (NL668-EU module, USB). Any modem supported by ModemManager should work. The NL668 shows up as `05c6:90b6` and gets no kernel driver; the plugin installs a udev rule for it (`/etc/udev/rules.d/77-loxguard-modem.rules`) and switches the modem on after start.

**Low-cost alternative (not yet tested):** Olimex USB-LTE4G-EU (Quectel EG800K-EU, LTE Cat 1 bis, USB-C, nano SIM, about EUR 12). It shows up as `2c7c:6002`, which the Linux `option` driver already knows (ttyUSB0–2, AT on ttyUSB1), and ModemManager handles Quectel modems with its Quectel plugin, so it should work without changes. The module also exposes a network interface (`usb0`/`enx…`, cdc_ether); if the default route runs over it, LoxGuard shows a warning because the internet check would then measure LTE instead of the home connection. Bursts up to 2 A: use a short, good USB cable.

**Power supply (recommended):** to keep alerting during a power cut, power LoxBerry and the modem from the **Loxone Power Supply & Backup** with backup batteries (3x 12 V). A DC/DC converter (24 V to 5 V, at least 5 A for a Raspberry Pi 5) feeds the Pi from the battery-backed 24 V rail.

### Installation

Download the repository as ZIP and upload it in LoxBerry under *Plugin Management → Install plugin*. Once published, it will be available in the LoxBerry 4 App Store.

### License

Apache License 2.0, see [LICENSE](LICENSE).
