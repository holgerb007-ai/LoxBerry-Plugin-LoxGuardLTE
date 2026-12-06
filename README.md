# LoxGuard LTE

**Deutsch** · [English](#english)

LoxBerry-4-Plugin für Notfall-Alarmierung per SMS über ein eigenes LTE-Modem. Funktioniert auch, wenn Internet oder Router ausgefallen sind. Der Datenaustausch mit dem Loxone Miniserver läuft über MQTT.

> **Status: in Entwicklung (v0.4.0-beta.4).** Noch nicht für den Produktivbetrieb geeignet.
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

Getestet wird mit Raspberry Pi 5 + Mcuzone M4GUSB (Modul NL668-EU, USB). Jedes Modem, das von ModemManager unterstützt wird, sollte funktionieren.

**Stromversorgung (Empfehlung):** Damit die Alarmierung auch bei Stromausfall funktioniert, LoxBerry und Modem über die **Loxone Power Supply & Backup** mit Backup-Batterien (3x 12 V) versorgen. Ein DC/DC-Wandler (24 V auf 5 V, für den Raspberry Pi 5 mindestens 5 A) speist den Pi aus der 24-V-Schiene, die über den Akku gepuffert ist.

## Installation

Repository als ZIP herunterladen und in LoxBerry unter *Plugin-Verwaltung → Plugin installieren* hochladen. Nach der Veröffentlichung erfolgt die Installation über den LoxBerry-4-App-Store.

## Lizenz

Apache License 2.0, siehe [LICENSE](LICENSE).

---

## English

LoxBerry 4 plugin for emergency alerts by SMS through a dedicated LTE modem. It keeps working when the internet connection or the router is down. Data is exchanged with the Loxone Miniserver via MQTT.

> **Status: in development (v0.4.0-beta.4).** Not yet ready for production use.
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

Tested with Raspberry Pi 5 + Mcuzone M4GUSB (NL668-EU module, USB). Any modem supported by ModemManager should work.

**Power supply (recommended):** to keep alerting during a power cut, power LoxBerry and the modem from the **Loxone Power Supply & Backup** with backup batteries (3x 12 V). A DC/DC converter (24 V to 5 V, at least 5 A for a Raspberry Pi 5) feeds the Pi from the battery-backed 24 V rail.

### Installation

Download the repository as ZIP and upload it in LoxBerry under *Plugin Management → Install plugin*. Once published, it will be available in the LoxBerry 4 App Store.

### License

Apache License 2.0, see [LICENSE](LICENSE).
