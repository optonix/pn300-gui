"""Fernsteuerbefehle des PN 300, Abschnitt 7.4 der Gebrauchsanweisung.

RS-232: Befehle mit Semikolon trennen, Zeile mit LF abschließen.
Antworten kommen mit CR+LF. Fernbetrieb ist das Steuerzeichen HT.
"""

from __future__ import annotations

REN = "\t"
LLO = "\x19"
GTL = "\x01"
DCL = "\x14"
LINE_LIMIT = 64
BAUD_RATES = (1200, 2400, 4800, 9600)


def join_commands(*commands: str) -> str:
    line = ";".join(command for command in commands if command)
    if len(line) > LINE_LIMIT:
        raise ValueError(f"Befehlszeile länger als {LINE_LIMIT} Zeichen")
    return line


def select_channel(channel: str) -> str:
    return "SEL_A" if channel == "A" else "SEL_B"


def operating_mode(mode: str) -> str:
    return {"IND": "OPER_IND", "TRACK": "OPER_TRAC", "PAR": "OPER_PAR"}[mode]


def function_mode(kind: str) -> str:
    return "CONT_CV" if kind == "CV" else "CONT_CC"


def protection(kind: str) -> str:
    return "PROT_LIM" if kind == "LIM" else "PROT_CUT"


def voltage_set(value: float) -> str:
    return f"VSET {value:.2f}"


def current_set(value: float) -> str:
    return f"ISET {value:.3f}"


def output_on() -> str:
    return "OUT_ON"


def output_off() -> str:
    return "OUT_OFF"


def output_query() -> str:
    return "OUT?"


def parse_output(answer: str) -> bool | None:
    text = answer.strip().upper()
    if "OUT_ON" in text:
        return True
    if "OUT_OFF" in text:
        return False
    return None


def parse_number(answer: str) -> float | None:
    digits = []
    for char in answer.replace(",", "."):
        if char.isdigit() or char in ".-":
            digits.append(char)
        elif digits:
            break
    if not digits:
        return None
    try:
        return float("".join(digits))
    except ValueError:
        return None


def parse_token(answer: str, known: tuple[str, ...]) -> str | None:
    text = answer.strip().upper()
    for token in known:
        if token in text:
            return token
    return None


def save_preset(slot: int) -> str:
    if not 0 <= slot <= 5:
        raise ValueError("Speicherplatz 0 bis 5")
    return f"*SAV {slot}"


def recall_preset(slot: int) -> str:
    if not 0 <= slot <= 5:
        raise ValueError("Speicherplatz 0 bis 5")
    return f"*RCL {slot}"


def voltage_min() -> str:
    return "VSET_MIN"


def voltage_max() -> str:
    return "VSET_MAX"


def current_min() -> str:
    return "ISET_MIN"


def current_max() -> str:
    return "ISET_MAX"


def select_query() -> str:
    return "SEL?"


def cont_query() -> str:
    return "CONT?"


def protection_query() -> str:
    return "PROT?"


def voltage_query() -> str:
    return "VSET?"


def voltage_measured() -> str:
    return "VOUT?"


def current_query() -> str:
    return "ISET?"


def current_measured() -> str:
    return "IOUT?"


def operating_query() -> str:
    return "OPER?"


def device_error_query() -> str:
    return "DER?"


def error_query() -> str:
    return "ERR?"


def reset_command() -> str:
    return "*RST"


def clear_status() -> str:
    return "*CLS"


def identify_query() -> str:
    return "*IDN?"


def test_query() -> str:
    return "*TST?"


def wait_command() -> str:
    return "*WAI"


def operation_complete() -> str:
    return "*OPC"


def operation_complete_query() -> str:
    return "*OPC?"


def event_status_query() -> str:
    return "*ESR?"


def _mask(mask: int) -> int:
    return max(0, min(255, int(mask)))


def event_enable(mask: int) -> str:
    return f"*ESE {_mask(mask)}"


def event_enable_query() -> str:
    return "*ESE?"


def status_byte_query() -> str:
    return "*STB?"


def service_enable(mask: int) -> str:
    return f"*SRE {_mask(mask)}"


def service_enable_query() -> str:
    return "*SRE?"


# Abschnitt 7.2: diese Befehle bleiben bei lokaler Bedienung zulässig.
LOCAL_COMMANDS = frozenset({
    "*IDN?",
    "*CLS",
    "*ESR?",
    "*ESE",
    "*ESE?",
    "*STB?",
    "*SRE",
    "*SRE?",
    "ERR?",
    "DER?",
})


def allowed_in_local(command: str) -> bool:
    name = command.strip().split(" ", 1)[0]
    return name in LOCAL_COMMANDS


def parse_der(answer: str) -> int | None:
    number = parse_number(answer)
    if number is None:
        return None
    return int(number)
