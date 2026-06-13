# **INNOnet Home Assistant Integration**

Dies ist eine **Custom Component** für [Home Assistant](https://www.home-assistant.io/), um Daten aus dem österreichischen Forschungsprojekt **INNOnet** zu integrieren.

Die Integration ruft das aktuelle **Tarifsignal** (Projekttarif, Hochtarif, Sonnenfenster) sowie (falls verfügbar) den dynamischen **INNOnet-Tarifpreis** ab und importiert **validierte Verbrauchsdaten** als Langzeitstatistiken in das Home Assistant Energie-Dashboard.

**Hinweis:** Die Abfrageintervalle sind gemäß den API-Vorgaben auf 15 Minuten eingestellt, um die Datenbank nicht zu überlasten.

## **Funktionen**

* **Automatische Einrichtung:** Du benötigst nur deinen API-Key. Die Integration findet deine Zählpunktnummer (ZPN) automatisch.  
* **Sensoren:**  
  * sensor.innonet\_service\_total\_price: Der Gesamtpreis (Netto + Fee + MwSt.) in EUR/kWh.  
  * sensor.innonet\_service\_next\_sun\_window\_start: Wann beginnt das nächste Sonnenfenster (Zeitstempel).  
  * sensor.innonet\_service\_next\_sun\_window\_end: Wann endet das aktuelle/nächste Sonnenfenster (Zeitstempel).  
  * sensor.innonet\_service\_tariff: Zeigt den aktuellen INNOnet-Tarifpreis an (entspricht dem früheren `sensor.innonet_tariff_price`).  
  * Weitere Preis-Komponenten (Netto, Fee, MwSt.) werden automatisch als Sensoren angelegt.  
* **Binary Sensor:**  
  * binary\_sensor.innonet\_service\_sun\_window\_active: Zeigt an, ob das Sonnenfenster aktuell aktiv ist (`on`/`off`).  
* **Button:**  
  * button.innonet\_service\_update\_now: Löst eine manuelle Datenaktualisierung aus.  
* **Energie-Dashboard Integration:**  
  * Validierte Verbrauchsdaten (Lieferung Wirkenergie) werden automatisch als Langzeitstatistik importiert.  
  * Automatische Erkennung aller verfügbaren Zählpunkte über die API.  
  * Täglicher Import des letzten abgeschlossenen Tages (01:10 Uhr).  
  * Automatischer Lückenfüller: Fehlende Tage werden bei Bedarf nachträglich importiert.  
  * Initialer Import der verfügbaren Historie beim ersten Setup.  
  * Manueller Import historischer Daten über den Service `import_historical_energy` (bis zu 5 Jahre).

## **Installation**

### **Via HACS (Empfohlen)**

1. Stelle sicher, dass [HACS](https://hacs.xyz/) installiert ist.  
2. Füge dieses Repository als "Custom Repository" in HACS hinzu:  
   * Gehe zu HACS \-\> Integrationen \-\> 3 Punkte oben rechts \-\> Benutzerdefinierte Repositories.  
   * Füge die URL dieses Repositories ein und wähle die Kategorie **Integration**.  
3. Klicke auf "Herunterladen".  
4. Starte Home Assistant neu.

### **Manuell**

1. Lade den Ordner custom\_components/innonet aus diesem Repository herunter.  
2. Kopiere den Ordner in dein Home Assistant Konfigurationsverzeichnis unter config/custom\_components/.  
3. Starte Home Assistant neu.

## **Konfiguration**

1. Gehe in Home Assistant zu **Einstellungen** \-\> **Geräte & Dienste**.  
2. Klicke unten rechts auf **Integration hinzufügen**.  
3. Suche nach **INNOnet**.  
4. Gib deinen **API-Key** ein.  
   * *Den API-Key findest du in der INNOnet App unter Einstellungen \-\> Konto \-\> Externe Datenfreigabe \-\> Loxone.*

## **Energie-Dashboard**

Die Integration importiert validierte Verbrauchsdaten automatisch als Langzeitstatistik in Home Assistant. Dadurch stehen die Daten im **Energie-Dashboard** zur Verfügung.

### **Automatischer Import**

Nach dem ersten Einrichten der Integration wird automatisch die verfügbare Historie importiert. Anschließend wird einmal täglich (um 01:10 Uhr) der letzte abgeschlossenen Tag importiert. Falls Lücken in den Statistikdaten erkannt werden (z.B. durch Ausfall von Home Assistant), werden diese automatisch nachträglich gefüllt.

Die importierten Statistiken erscheinen im Energie-Dashboard unter dem Namen **INNOnet Lieferung Wirkenergie** (ggf. mit Zählpunktnummer).

### **Im Energie-Dashboard hinzufügen**

1. Gehe zu **Einstellungen** → **Dashboards** → **Energie**.
2. Klicke auf **Stromverbrauch hinzufügen**.
3. Wähle unter **Verbrauchte Energie** die Statistik **INNOnet Lieferung Wirkenergie** aus.
4. Die Daten werden nun im Energie-Dashboard angezeigt.

### **Manueller Import historischer Daten**

Falls du ältere Daten nachträglich importieren möchtest, kannst du den Service `innonet.import_historical_energy` verwenden:

1. Gehe zu **Entwicklerwerkzeuge** → **Aktionen**.
2. Suche nach **INNOnet: Historische Energiedaten importieren**.
3. Gib die Anzahl der Tage unter **Tage zurück** ein (1–1.825 Tage, Standard: 90).
4. Klicke auf **Aktion ausführen**.

Alternativ als YAML-Aufruf:

```yaml
service: innonet.import_historical_energy
data:
  days_back: 365
```

**Hinweis:** Der Import großer Zeiträume kann einige Minuten dauern. Vorhandene Statistikdaten werden bei diesem Service ersetzt.

## **Automatisierungs-Beispiele**

### Gerät bei Sonnenfenster einschalten

Hier ist ein Beispiel, wie du Geräte nur einschaltest, wenn das Sonnenfenster aktiv ist:

```yaml
alias: "Waschmaschine bei Sonnenfenster starten"
trigger:
  - platform: state
    entity_id: binary_sensor.innonet_service_sun_window_active
    to: "on"
action:
  - service: switch.turn_on
    target:
      entity_id: switch.waschmaschine
```

### Benachrichtigung wenn das Sonnenfenster beginnt

```yaml
alias: "Benachrichtigung bei Sonnenfenster"
trigger:
  - platform: state
    entity_id: binary_sensor.innonet_service_sun_window_active
    to: "on"
action:
  - service: notify.mobile_app_smartphone
    data:
      message: "Das Sonnenfenster ist jetzt aktiv!"
```

### Gerät vor Ende des Sonnenfensters ausschalten

```yaml
alias: "Gerät vor Ende des Sonnenfensters ausschalten"
trigger:
  - platform: time
    at: sensor.innonet_service_next_sun_window_end
action:
  - service: switch.turn_off
    target:
      entity_id: switch.waschmaschine
```
