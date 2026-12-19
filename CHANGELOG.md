# Changelog

## 0.4.1
- Neu: SIM-Sendeprüfung (Einstellungen → SIM-Sendeprüfung, standardmäßig aus). LoxGuard merkt sich, wann zuletzt eine SMS erfolgreich verschickt wurde (jede SMS zählt, auch Alarme; übersteht Neustarts in `simcheck.json`). Ist das länger als 28 Tage her (einstellbar), geht einmal täglich ab 10 Uhr (einstellbar) eine Test-SMS an eine eigene, separat eingetragene Nummer
- Neuer eingebauter Alarm `simcheck`: schlägt die Test-SMS oder eine andere SMS fehl, meldet `loxguard/alarm_state/simcheck` = 2 das an den Miniserver; die nächste erfolgreiche SMS beendet ihn. Standardmäßig ohne SMS (Priorität Info), da der SMS-Versand ja gestört ist
- Neue MQTT-Topics `loxguard/sim/last_sms_ok` (Unix-Zeit), `loxguard/sim/days_since_sms` und `loxguard/sim/test_result` (ok/error)
- Statusseite: Zeile „SIM-Sendeprüfung“ mit letzter erfolgreicher SMS, letzter Test-SMS und Knopf „Test-SMS jetzt senden“

## 0.4.0
Erste stabile Version für LoxBerry 4. Fasst die Betas 0.4.0-beta.1 bis beta.11 zusammen und ergänzt:
- Dienst startet sich selbst neu: ein Fehler in einem Durchlauf wird geloggt (Historie „Interner Fehler“) und der Dienst läuft weiter; endet er trotzdem, startet `loxguard-run.sh` ihn nach 10 s bis 5 min wieder
- SIM-PIN wird nicht mehr im Klartext gespeichert: eigene Datei `sim_pin.enc` (nur für den LoxBerry-Benutzer lesbar, mit einem Schlüssel aus der Geräte-ID verschlüsselt), nie in der Weboberfläche angezeigt (nur „PIN ist gespeichert“, ändern oder löschen) und nicht mehr exportiert; eine vorhandene PIN aus `pluginconfig.json` (und `.bak`) wird beim ersten Start automatisch übernommen und dort entfernt; Import alter Exporte mit PIN übernimmt sie ebenso
- Olimex USB-LTE4G-EU (Quectel EG800K-EU) erfolgreich getestet, in README und Wiki als getestet geführt
- Konfigurationsabschnitte mit falschem Typ (z. B. von Hand bearbeitet) fallen auf die Standardwerte zurück statt den Dienst zu stoppen

Wichtigste Neuerungen seit 0.3.2:
- LoxBerry 4: Design System, SVG-Icon, MQTT-Gateway V2, Log in der LoxBerry-Logverwaltung
- Gruppen mit Rechten (welche Alarme, darf quittieren), Quittieren nur eigener Alarme
- Fibocom NL668-EU wird automatisch eingebunden, Modem wird eingeschaltet, SIM-PIN, SMS-Zentrale, SMS über LTE (`AT+CGSMS=3`)
- Statusseite mit Modem-Modell, Internet-Route und Anlaufzeit nach Neustart
- Konfiguration im- und exportieren

## 0.4.0-beta.11
- Nach Neustart (System, Plugin oder ModemManager): 3 Minuten Anlaufzeit für das Modem; Statusseite zeigt „Modem startet noch“ statt Verdacht „kein Modem gefunden“ (Zustände failed/locked werden weiter sofort gemeldet)

## 0.4.0-beta.10
- Fix SMS über LTE (Fibocom NL668, „error 350“): LoxGuard setzt im Modem `AT+CGSMS=3` (SMS auch über das Datennetz), bei jedem neuen Modem-Objekt und stündlich geprüft; abschaltbar unter Einstellungen → LTE-Modem
- ModemManager läuft dafür mit `--debug` (erlaubt AT-Befehle über mmcli), Log-Level bleibt WARN; Uninstall nimmt das zurück

## 0.4.0-beta.9
- Einstellungen → Im- und Export: gespeicherte Konfiguration (Alarme, Empfänger, Gruppen, Einstellungen inkl. LTE-Modem) als JSON-Datei exportieren und wieder importieren
- Import prüft die Datei, ersetzt alle Einstellungen und sichert die vorherige Konfiguration als `pluginconfig.json.bak`
- Hinweis: die Exportdatei enthält SIM-PIN und Telefonnummern im Klartext

## 0.4.0-beta.8
- SMS-Zentrale (SMSC) einstellbar unter Einstellungen → LTE-Modem, für SIM-Karten ohne oder mit falscher SMSC-Nummer
- SMS-Fehler „error 350“ (Netz lehnt SMS ab) mit Hinweis auf Guthaben/SMS-Option und SMSC in Log und Historie

## 0.4.0-beta.7
- Fibocom NL668-EU (Mcuzone M4GUSB, USB `05c6:90b6`): udev-Regel bindet den Treiber `option` (ttyUSB0–2) und gibt das Modem für ModemManager frei, auch nach Neustart; bei der Installation wird ein eingestecktes Modem sofort eingebunden
- Modem im Zustand „disabled“ wird automatisch eingeschaltet (abschaltbar unter Einstellungen → LTE-Modem)
- SIM-PIN einstellbar: falsche PIN wird nur einmal versucht, nie bei weniger als 2 Restversuchen; Hinweis auf der Statusseite bei fehlender/falscher PIN oder PUK
- DietPi: fehlt der Hostname in /etc/hosts („sudo: unable to resolve host“), trägt die Installation ihn ein; die Meldung erscheint nicht mehr in Modem-Fehlern

## 0.4.0-beta.6
- Statusseite: Zeile „Internet-Route“ immer sichtbar (z. B. eth0 / LAN grün, rote Warnung bei Route über das Modem)

## 0.4.0-beta.5
- Modem-Hersteller und -Modell auf der Statusseite
- Warnung (Statusseite, Log, MQTT `loxguard/status/route_via_modem`), wenn die Standardroute über die Netzwerkschnittstelle des Modems läuft (z. B. Quectel EG800K mit cdc_ether)
- README: Olimex USB-LTE4G-EU (Quectel EG800K-EU) als günstige Alternative

## 0.4.0-beta.4
- Texte: Hinweis auf Quittierrecht der Gruppe bei den SMS-Befehlen (Loxone-Seite, README, Wiki-Entwurf)

## 0.4.0-beta.3
- Gruppen mit Rechten statt Einzelrechten: pro Gruppe „bekommt“ (alles / Kritisch + Normal / nur Kritisch) und „darf quittieren“; Empfänger bekommen die Rechte ihrer Gruppen (Gruppen per Haken wählen)
- Standard: „Familie“ bekommt alles und darf quittieren, „Nachbarn“ nur kritische Alarme ohne Quittieren
- Der Hinweis „Antwort OK = quittieren“ geht nur an Empfänger, die quittieren dürfen
- Empfänger ohne Gruppe bekommen alles und dürfen quittieren

## 0.4.0-beta.2
- Quittier-Rechte: pro Empfänger „darf quittieren“; neu (Standard an): man kann nur Alarme quittieren, die man selbst nach Gruppe und Priorität bekommt
- Antwort-SMS, wenn jemand nicht quittieren darf; SMS von unbekannten Nummern werden weiterhin ignoriert

## 0.4.0-beta.1
- LoxBerry 4: Versionsschema für Vorabversionen (x.y.z-beta.N), Betas nur über prerelease.cfg
- Plugin-Icon als SVG (icons/icon.svg), PNG-Icons daraus neu erzeugt
- Weboberfläche nach LoxBerry Design System: lb-content, ausklappbare Alarme (lb-collapsible), lb-textarea, Tabellen mit thead, Löschen als lb-btn-danger mit lb-modal statt Browser-Dialog
- MQTT-Gateway V2: Keepalive- und Healthcheck-Topics über den Hostnamen (<host>/mqttgateway/keepaliveepoch, <host>/healthcheck/summary); Hinweis auf Opt-in-Subscriptions
- Log wird in der LoxBerry-Logverwaltung registriert (Reiter Logs) und folgt dem Log-Level aus der Plugin-Verwaltung

## 0.3.2
- Automatische Updates eingeschaltet (Releases auf GitHub)

## 0.3.1 (unreleased)
- Löschen-Knopf mit Sicherheitsabfrage für eigene Alarme und Empfänger (vorher: ID bzw. Nummer leeren)

## 0.3.0 (unreleased)
- Englisch: Weboberfläche komplett übersetzt (folgt der LoxBerry-Sprache)
- SMS-Sprache einstellbar (wie LoxBerry, Deutsch, English); Standardtexte, Antworten und Hinweise in der gewählten Sprache
- Leeres Textfeld = Standardtext; gespeicherte Standardtexte aus 0.2.0 folgen automatisch der Sprache
- Quittieren per SMS jetzt immer mit OK, QUITT oder ACK
- README auf Deutsch und Englisch, Empfehlung Stromversorgung (Loxone Power Supply & Backup)

## 0.2.0 (unreleased)
- Alarmsystem: Zustände Normal / Verdacht / Alarm / Entwarnung mit Bestätigungs-, Stabil-, Sperr- und Erinnerungszeit (alles in Sekunden einstellbar)
- Eingebaute Alarme: Internet, Miniserver nicht erreichbar, MQTT-Gateway, LoxBerry-Systemcheck, Unterspannung, LTE-Modem
- Eigene Alarme vom Miniserver per MQTT (`loxguard/alarm/<ID>` 1/0), Prioritäten Kritisch / Normal / Info
- SMS auf Abruf vom Miniserver (`loxguard/sms`, `loxguard/sms/<Name|Gruppe>`) und aus der Weboberfläche
- Bis zu 100 Empfänger mit Reihenfolge (Nr.), Gruppen und Mindest-Priorität
- Warteschlange nach Priorität: ein wichtigerer Alarm unterbricht einen laufenden Versand
- Quittieren per SMS-Antwort (OK / OK <ID>), per MQTT oder in der Weboberfläche; STATUS per SMS
- Internet + Miniserver gleichzeitig weg: eine zusammengefasste SMS (Hausnetz)
- Alarmhistorie, neue Weboberfläche (Status, Alarme, Empfänger, Einstellungen, Historie, Loxone-Anleitung)

## 0.1.1 (unreleased)
- Fix: Installationsfehler "DATA files" (data-Ordner enthielt nur eine versteckte Datei)

## 0.1.0
- Grundgerüst: plugin.cfg, Daemon (Watchdog, SMS via ModemManager, MQTT-Status), Status-Seite, Install-Skripte
