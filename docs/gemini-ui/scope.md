# Projekt-Scope: Digimess PN 300 PC-Frontpanel (Flet / Python)

Diese Dateien sind die visuelle Vorlage. Die laufende Oberfläche bleibt Flet in `pn300_gui/panel.py`.

## Phase 1: Reines UI- & Interaktionsmodell (Aktueller Stand)
Ziel ist eine exakte, reaktive Nachbildung der PN-300-Hardwareoberfläche in Flet ohne serielle Hardware-Abhängigkeit:
- **Frontpanel-Core:** Pixelgenaues Layout (`1280×720`) mit Tastenmatrix (`SET`, `SELECT`, `ADJUST`, `LOCAL`, `OUT A/B`, `POWER`), Status-LEDs (`cv_a`, `cv_b`, `cc_a`, `cc_b`, `mode_*`, `remote`, `out_on`) und 4-mm-Buchsen.
- **Lokaler UI-State-Simulator:** Klicks auf `V`, `I`, `A/B`, Pfeiltasten und `OUT A/B` aktualisieren `lcd-line-1` und `lcd-line-2` sowie die Status-LEDs rein im Client-Speicher.
- **Window-Chrome (Menüleiste, Statusleiste, Presets unten):** Bleiben in Phase 1 als **visuelle Mockups** erhalten, damit Proportionen, Fensterhöhe (`720 px`) und Remote-Indikatoren (`PC REMOTE [ACTIVE]`, `COM3`, `TX/RX`) dem Zielbild entsprechen.

## Phase 2: Hardware-Integration & PC-Werkzeuge (Nachgelagert)
Erst nach Abnahme des Flet-Frontpanels werden die Chrome-Leisten funktional verdrahtet:
1. **Connection-Menü & Subbar:** `pyserial`-Port-Scanner, Baudraten-Wahl (9600 Bd, 8N1) und echtes Blinken von `tx_rx` bei Sende-/Empfangsframes.
2. **Data Log & CSV Export:** Ringpuffer für U/I-Messwerte mit Zeitstempel und Datei-Dialog (`ft.FilePicker`).
3. **Presets (`P1`–`P3`):** Persistentes Laden/Speichern von Spannungs-/Stromprofilen in einer lokalen JSON-Konfiguration.
