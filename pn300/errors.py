"""Fehlercodes aus Abschnitt 7.3.3 der Gebrauchsanweisung."""

from __future__ import annotations

ERRORS = {
    0: "",
    21: "Stromgrenze überschritten",
    22: "Spannungsgrenze überschritten",
    91: "Gerät überhitzt",
    96: "Speicher nicht lesbar",
    111: "Abfrage ohne Programmierung",
    114: "Programmiert, aber nicht gelesen",
    117: "Schnittstelle blockiert",
    120: "Falsche Abfrage",
    132: "Im Local nicht ausführbar",
    134: "Wert außerhalb des Bereichs",
    151: "Unbekannter Befehl",
    181: "Eingabepuffer voll",
}


def parse_error(answer: str) -> tuple[int, str]:
    text = answer.strip()
    if not text or text.upper() in {"OK", "0", "Ø"}:
        return 0, ""
    digits = "".join(ch for ch in text if ch.isdigit())
    code = int(digits) if digits else 0
    return code, ERRORS.get(code, text)


def silent_when_limiting(code: int, protection: str) -> bool:
    """LIMITING zeigt 21 und 22 über die LEDs, nicht als Text."""
    return protection == "LIM" and code in (21, 22)


# Abschnitte 6.5 und 6.7: diese Texte stehen auf dem Display, nicht in der Statuszeile.
DISPLAY_LINES = {
    21: ("Error", "Exceeded I limit"),
    22: ("Error", "Exceeded V limit"),
    91: ("Warning", "Unit overheated"),
    96: ("Error", "Load failed"),
}


def display_lines(code: int) -> tuple[str, str] | None:
    return DISPLAY_LINES.get(code)
