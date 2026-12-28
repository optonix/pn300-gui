# pn300-gui

Programm zum Bedienen eines Digimess / Grundig PN 300 vom Windows-Rechner aus. Die Oberfläche sieht aus wie das Frontpanel des Geräts. Spannung, Strom, Betriebsart und die Ausgänge gehen über die serielle Schnittstelle an das Netzteil. Ohne angeschlossenes Gerät läuft dasselbe Fenster gegen einen Simulator.

Die Tasten kennen die serielle Leitung nicht. Sie rufen nur `pn300/device.py` auf. Dahinter sitzt entweder der Simulator oder ein COM-Port.

## Starten

Python 3.10 oder neuer, im Projektordner:

```bash
pip install -r requirements.txt
python main.py
```

Flet 1.0 hat `ft.app` entfernt. Das Projekt bleibt deshalb bei `flet==0.28.3`.

Die Tests prüfen Displayformat, Befehlstexte und die Fehlercodes:

```bash
python -m unittest tests/test_protocol.py tests/test_gaps.py tests/test_handbuch.py tests/test_hardware.py tests/test_assets.py
```

Dieselben Tests laufen bei jedem Pull Request und auf `main` über `.github/workflows/tests.yml`.

## Bedienung

Das Fenster folgt der Frontblende des Geräts (helles Gehäuse, dunkle Tasten, grünes 2×16-Display). Port, Baud und Handshake stehen in der dunklen Leiste über dem Panel, CV/CC, Schutz, Reset und Sperre darunter.

Ohne Gerät bleibt die Schnittstelle auf Simulator. Die Werte ändern sich nur lokal, die Befehle werden aber so gebaut wie in der Gebrauchsanweisung, Abschnitt 7.4.

Am Gerät einen COM-Port wählen. Baudrate 1200, 2400, 4800 oder 9600, 8 Datenbit, keine Parität, ein Stoppbit. Handshake keines oder RTS/CTS, passend zu dem, was am PN 300 unter SYST steht. Suchen liest die Ports neu ein. Die Leitung muss laut Anleitung schon vor dem Einschalten des Geräts stecken.

Beim Öffnen eines Ports geht Device Clear raus, danach das Steuerzeichen für Fernbedienung (HT) und `*CLS`. Danach liest das Programm `*IDN?` und die Sollwerte mit `VSET?` und `ISET?`. LOCAL schickt Go To Local (SOH). Sperre schickt Local Lockout (EM), dann reagiert die LOCAL-Taste am Gerät nicht mehr. Nach dem Netzschalter in der Oberfläche geht wieder REN raus, damit Abfragen und Stellen nicht mit Fehler 132 enden.

ENTER übernimmt Spannung oder Strom für den gewählten Kanal, als eine Zeile `SEL_A;VSET 12.50` beziehungsweise `ISET`. Die Zeile endet mit LF. Antworten kommen mit CR und LF. Ist die Zeile länger als 64 Zeichen, verwirft der Simulator sie und meldet Code 181.

OUT A/B schickt `OUT_ON` oder `OUT_OFF` und fragt `OUT?` ab. Bei eingeschaltetem Ausgang zeigt das Display die Messwerte aus `VOUT?` und `IOUT?`, sonst die Sollwerte. Die CV- und CC-LEDs leuchten grün in der aktiven Funktionsart, auch bei `OUT_OFF`, und rot, wenn der Sollwert bei eingeschaltetem Ausgang nicht erreicht wird. REMOTE leuchtet rot.

MODE öffnet die Untermenüs OPERATION, CONTROL, ADJUSTMENT und PROTECTION. Pfeil hoch und runter blättern, ENTER übernimmt, ESC verwirft. CV/CC und Schutz liegen zusätzlich in der unteren Zeile. ADJUSTMENT schaltet DIRECT und INDIRECT. DIRECT schreibt den Wert sofort an den Ausgang, ESC liest dort die Messwerte. INDIRECT übernimmt erst mit ENTER. Beim Spannungseditor steht SET in der Funktionsart CV und LIM in CC, beim Strom umgekehrt. Links und rechts bewegen den Cursor, hoch und runter ändern die Stelle. Gehaltene Tasten wiederholen die Eingabe.

Reset schickt `*RST`. SYST stellt die RS-232-Schnittstelle ein: Rate und Protokoll, ohne GPIB. MEM zeigt STORE oder LOAD, die Plätze 1 bis 5 und die Frage `Are you sure?`. Fernsteuern kann weiterhin die Plätze 0 bis 5 mit `*SAV` und `*RCL`.

Nach jedem Befehl kommt `ERR?`. DCL geht nur beim Öffnen des Ports, weil Device Clear am PN 300 die Kanalwahl auf A zurücksetzt. Der deutsche Text steht unten. Auf dem Display erscheinen `Exceeded I limit`, `Exceeded V limit`, `Unit overheated` und `Load failed`. Bei LIMITING bleiben 21 und 22 Text aus und gehen über die LEDs. Die CV- und CC-LEDs folgen der Funktionsart auch bei ausgeschaltetem Ausgang.

Der Netzschalter führt den Einschalttest und schaltet die Fernbedienung aus. Ein bestandener Test holt die letzten Werte zurück, die Ausgänge bleiben aus. Bei Battery Error stehen 0,00 V und 0,001 A. `*TST?` liefert 0 oder 1.

Quelle C ist fest 5 V / 2 A und hat keine Fernsteuerbefehle. Unbekannte Befehle melden 151, Werte außerhalb des Bereichs 134. `*CLS` und `*RST` löschen ESE, SRE und STB. `*RST` setzt das Power-On-Bit.

## Aufbau

```
main.py              Fenster starten
pn300_gui/panel.py   Frontpanel und untere Zeile
pn300_gui/menu.py    Menüs MODE, SYST und MEM
pn300_gui/display.py die zwei Zeilen, je 16 Zeichen
pn300_gui/ports.py   COM-Ports
pn300/model.py       Kanäle, Betriebsart, Speicher
pn300/protocol.py    Befehlstexte aus der Anleitung
pn300/errors.py      Codes aus Abschnitt 7.3.3
pn300/transport.py   serielle Leitung
pn300/serial_log.py  Zeitstempel, TX/RX und Timeouts
pn300/simulator.py   dieselben Aufrufe ohne Gerät
pn300/device.py      Fassade für die Oberfläche
pn300/version.py     Programmversion
```

## Windows-Programm

Auf dem Rechner, an dem das PN 300 hängt:

```bash
pip install -r requirements.txt pyinstaller
flet pack main.py -n PN300 --product-name "Digimess PN 300" --add-data "assets;assets"
```

Die Datei liegt danach unter `dist/`. `--add-data` legt die SVGs und die LCD-Schrift mit ins Paket. Unter Linux und macOS steht `assets:assets`.

Ein Tag `v0.1.6` startet den Workflow unter `.github/workflows/windows-release.yml`. Der baut auf einem Windows-Runner dasselbe Paket, prüft die Assets und hängt `PN300-windows.zip` an das Release. Nach dem Merge auf `main` reicht `git tag v0.1.6 && git push origin v0.1.6`.

Das serielle Protokoll liegt unter `~/.pn300-gui/serial.log` beziehungsweise `%USERPROFILE%\.pn300-gui\serial.log`. In der Oberfläche öffnen Serial Log oder Help die letzten Zeilen zum Kopieren. `PN300_SERIAL_LOG` setzt einen anderen Pfad.
