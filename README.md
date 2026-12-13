<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/advizeo_infra/brand/dark_logo.png">
    <source media="(prefers-color-scheme: light)" srcset="custom_components/advizeo_infra/brand/logo.png">
    <img alt="Advizeo Infra für Home Assistant" src="custom_components/advizeo_infra/brand/logo.png" width="420">
  </picture>
</p>

# Advizeo Infra für Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=guineapirates&repository=ha-advizeo-infra&category=integration)

Eine Home-Assistant-Custom-Integration für das **Advizeo Infra Portal** (`infra.advizeo.app` / `api.infra.advizeo.app`, z. B. SWM- / Stadtwerke-Submetering-Portale auf Advizeo-/ComgyOS-Basis).

Die Integration erkennt automatisch alle **aktiven Zähler** und **aktiven Gateways** in deinem Account, legt passende Entitäten für das **Home Assistant Energie-Dashboard** an und importiert auf Wunsch alle verfügbaren **historischen Messwerte** in die Home-Assistant-Langzeitstatistiken.

---

## Features

- **Keine Secrets oder harten IDs im Code**: Komplette Einrichtung über die Home-Assistant-UI (`config_flow`), inklusive automatischer Erkennung deiner Workspace-/Account-ID und automatischem Token-Refresh bei abgelaufenen Sitzungen.
- **Smart-Polling**: Plant den nächsten Abruf automatisch auf **15 Minuten nach der nächsten geplanten Gateway-Übertragung** (`next_transmission_time`), statt unnötig oft abzufragen (mit Fallback auf das konfigurierte Intervall).
- **Nur aktive Geräte**: Deaktivierte oder demontierte Zähler sowie deaktivierte Gateways werden automatisch herausgefiltert.
- **Energie-Dashboard-kompatibel**:
  - **Wärmezähler**: Energie automatisch umgerechnet von `Wh` auf `kWh` (`device_class: energy`, `state_class: total_increasing`) + Durchflussvolumen (`m³`) als Diagnosesensor.
  - **Warm- & Kaltwasserzähler**: Verbrauch in `m³` (`device_class: water`, `state_class: total_increasing`).
  - **Strom- & Gaszähler**: Werden automatisch unterstützt, sofern im Account vorhanden.
- **Gateway-Diagnosesensoren**:
  - Verbindungsstatus (`binary_sensor`), Akku (`%`), Mobilfunksignal (`dBm`), Versorgungsspannung (`V`), CPU-Temperatur (`°C`), Letzter Heartbeat, Nächste Ablesung und Nächste Übertragung.
- **Historische Langzeitstatistiken (`recorder`)**:
  - Automatischer Erstimport aller historischen Zählerstände nach der Einrichtung (optional deaktivierbar).
  - Manueller Re-Import jederzeit über die Aktion `advizeo_infra.import_history` möglich (inkl. lückenloser Summen-Ausrichtung ohne Sprünge bei `force: true`).

---

## Installation über HACS

### Methode 1: Ein-Klick-Link (My Home Assistant)

Klicke auf den Badge oben (**Open HACS Repository**), um das Repository direkt in deinem Home Assistant HACS hinzuzufügen, und klicke anschließend auf **Herunterladen**.

### Methode 2: Manuell in HACS einbinden

1. Öffne in Home Assistant **HACS** in der Seitenleiste.
2. Klicke oben rechts auf das **Drei-Punkte-Menü (⋮)** → **Benutzerdefinierte Repositories** (*Custom repositories*).
3. Trage folgende Daten ein:
   - **Repository**: `https://github.com/guineapirates/ha-advizeo-infra`
   - **Typ / Kategorie**: **Integration**
4. Klicke auf **Hinzufügen** (*Add*).
5. Suche in HACS nach **Advizeo Infra**, öffne den Eintrag und klicke auf **Herunterladen** (*Download*).
6. **Starte Home Assistant neu**, damit die neue Integration geladen wird.

### Methode 3: Manuelle Installation (ohne HACS)

1. Lade das Repository herunter und kopiere den Ordner `custom_components/advizeo_infra` in dein Home-Assistant-Konfigurationsverzeichnis unter `/config/custom_components/advizeo_infra`.
2. Starte Home Assistant neu.

---

## Einrichtung in Home Assistant

1. Gehe zu **Einstellungen → Geräte & Dienste → Integration hinzufügen**.
2. Suche nach **Advizeo Infra**.
3. Gib deine Zugangsdaten vom Advizeo-Infra-Portal ein:
   - **E-Mail**: z. B. `user@example.com`
   - **Passwort**: dein Portal-Passwort
   - **Account- / Workspace-ID (optional)**: leer lassen, um sie automatisch beim Login auszulesen
   - **Smart-Polling (15 Min. nach Gateway-Übertragung abrufen)**: standardmäßig aktiviert
   - **Fallback- / festes Abrufintervall (Stunden)**: Standard `6` (einstellbar von `1` bis `24`; greift als Fallback oder wenn Smart-Polling deaktiviert ist)
   - **Historische Werte bei Einrichtung importieren**: standardmäßig aktiviert

### Energie-Dashboard einrichten

Nach dem ersten Abruf und dem automatischen Historien-Import kannst du unter **Einstellungen → Dashboards → Energie** deine angelegten Zähler (`kWh` für Wärme/Strom, `m³` für Wasser/Gas) direkt als Verbrauchsquellen hinzufügen.

---

## Angelegte Entitäten

### Pro Wohneinheit / Gebäude (nur aktive Zähler)
| Entität | Einheit | Device Class | State Class | Hinweis |
| --- | --- | --- | --- | --- |
| **Wärmeenergie** | `kWh` | `energy` | `total_increasing` | Energie-Dashboard |
| **Wärmedurchflussvolumen** | `m³` | – | `total_increasing` | Diagnose |
| **Warmwasser** | `m³` | `water` | `total_increasing` | Energie-Dashboard |
| **Kaltwasser** | `m³` | `water` | `total_increasing` | Energie-Dashboard |

### Pro aktivem Gateway
- **Verbindung** (`binary_sensor`, `connectivity`, Diagnose) – inkl. `lost_frames`, `transmitted_frames`, `saved_frames` als Attribute
- **Akku** (`%`, Diagnose)
- **Mobilfunksignal** (`dBm`, Diagnose)
- **Versorgungsspannung** (`V`, Diagnose)
- **CPU-Temperatur** (`°C`, Diagnose)
- **Letzter Heartbeat** (`timestamp`, Diagnose)
- **Nächste Ablesung** (`timestamp`, Diagnose)
- **Nächste Übertragung** (`timestamp`, Diagnose)

---

## Aktion: `advizeo_infra.import_history`

Über **Entwicklerwerkzeuge → Aktionen** kannst du den Historien-Import jederzeit manuell anstoßen:

| Parameter | Typ | Standard | Beschreibung |
| --- | --- | --- | --- |
| `entry_id` | `string` *(optional)* | Alle Einträge | Optional: Import auf eine bestimmte Config-Entry-ID beschränken. |
| `force` | `boolean` *(optional)* | `false` | Bei `true` werden auch Zeiträume vor bereits vorhandenen Statistiken rückwirkend importiert und die Summenreihe nahtlos ausgerichtet. |

---

## Datenschutz & Sicherheit

- Zugangsdaten werden ausschließlich verschlüsselt in der Home-Assistant-Konfiguration (`config_entries`) gespeichert.
- Bei Passwortänderung fordert Home Assistant automatisch zur erneuten Anmeldung (**Re-Authentifizierung**) auf.

## Lizenz

[MIT License](LICENSE)
