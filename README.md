# LoxGuard LTE

LoxBerry-4-Plugin für Notfall-Benachrichtigungen über Mobilfunk (LTE), wenn das Internet ausfällt.

*English summary: LoxBerry 4 plugin that watches the internet connection and sends emergency SMS through an LTE modem when it fails. Data exchange with the Loxone Miniserver via MQTT.*

> **Status: in Entwicklung (v0.1.0).** Noch nicht für den Produktivbetrieb geeignet.
> LoxGuard ersetzt keine zertifizierte Alarmanlage.

## Funktionen (geplant)

- Überwachung der Internetverbindung mit mehreren Prüfzielen und Schwellwert gegen Fehlalarme
- SMS bei Ausfall und bei Rückkehr der Verbindung (inkl. Ausfalldauer)
- MQTT-Anbindung an den Miniserver über das LoxBerry-MQTT-Gateway
  - Status: `loxguard/status/internet`, `loxguard/status/outage_seconds`, `loxguard/modem/signal`, `loxguard/modem/operator`, `loxguard/heartbeat`
  - Befehle (geplant): `loxguard/cmd/sms`, `loxguard/cmd/call`
- Rate-Limit für SMS, Unterspannungs-Warnung (Raspberry Pi)

## Hardware

Getestet wird mit Raspberry Pi 5 + Mcuzone M4GUSB (Modul NL668-EU, USB). Jedes Modem, das von ModemManager unterstützt wird, sollte funktionieren.

## Installation (Entwicklung)

Repository als ZIP herunterladen und in LoxBerry unter *Plugin-Verwaltung → Plugin installieren* hochladen. Nach der Veröffentlichung erfolgt die Installation über den LoxBerry-4-App-Store.

## Lizenz

Apache License 2.0, siehe [LICENSE](LICENSE).
