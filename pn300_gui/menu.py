"""Lokale Menüs aus den Abschnitten 6 und 7.1.2. GPIB bleibt außen vor."""

from __future__ import annotations

from pn300.model import SupplyState
from pn300.protocol import BAUD_RATES

MODE_ITEMS = ("OPERATION", "CONTROL", "ADJUSTMENT", "PROTECTION")
OPER_ITEMS = (("INDEPEND", "IND"), ("A-B TRAC", "TRACK"), ("A-B PAR", "PAR"))
CONT_ITEMS = ("CV", "CC")
ADJ_ITEMS = ("DIRECT", "INDIRECT")
PROT_ITEMS = (("LIMITING", "LIM"), ("CUT-OUT", "CUT"))
HS_ITEMS = (("none", False), ("RTS/CTS", True))


class FrontMenu:
    def __init__(self) -> None:
        self.screen: str | None = None
        self.index = 0
        self.slot = 1
        self.action = "STORE"

    def close(self) -> None:
        self.screen = None

    def open_mode(self) -> None:
        self.screen = "mode"
        self.index = 0

    def open_syst(self) -> None:
        self.screen = "system"
        self.index = 0

    def open_mem(self) -> None:
        self.screen = "mmem"
        self.index = 0
        self.action = "STORE"
        self.slot = 1

    def lines(self, state: SupplyState) -> tuple[str, str] | None:
        screen = self.screen
        if screen == "mode":
            return "MODE", f"[{MODE_ITEMS[self.index]:<14}]"
        if screen == "oper":
            return "MODE", f"OPER:[{OPER_ITEMS[self.index][0]}]"
        if screen == "cont":
            return f"MODE_{state.channel}", f"CONT: [{CONT_ITEMS[self.index]}]"
        if screen == "adj":
            return "MODE", f"ADJ : [{ADJ_ITEMS[self.index]}]"
        if screen == "prot":
            return "MODE", f"PROT: [{PROT_ITEMS[self.index][0]}]"
        if screen == "system":
            return "SYSTEM", "[ INTERFACE    ]"
        if screen == "iface":
            return "INTERFACE", "SEL : [RS 232C]"
        if screen == "rate":
            return "RS 232C", f"RATE: [{BAUD_RATES[self.index]} Bd]"
        if screen == "handshake":
            return "RS 232C", f"PROT: [{HS_ITEMS[self.index][0]}]"
        if screen == "mmem":
            label = "STORE" if self.index == 0 else "LOAD"
            return "MMEM", f"[{label:<14}]"
        if screen == "slot":
            title = "STORE" if self.action == "STORE" else "LOAD"
            return title, f"SET#: [{self.slot:^7}]"
        if screen == "sure":
            return "Are you sure ?", ""
        return None

    def up(self, state: SupplyState) -> None:
        self._move(-1, state)

    def down(self, state: SupplyState) -> None:
        self._move(1, state)

    def enter(self, state: SupplyState) -> str | None:
        screen = self.screen
        if screen == "mode":
            target = ("oper", "cont", "adj", "prot")[self.index]
            self.screen = target
            self.index = self._current_index(target, state)
            return None
        if screen == "oper":
            code = OPER_ITEMS[self.index][1]
            self.close()
            return f"mode:{code}"
        if screen == "cont":
            code = CONT_ITEMS[self.index]
            self.close()
            return f"cont:{code}"
        if screen == "adj":
            code = ADJ_ITEMS[self.index]
            self.close()
            return f"adj:{code}"
        if screen == "prot":
            code = PROT_ITEMS[self.index][1]
            self.close()
            return f"prot:{code}"
        if screen == "system":
            self.screen = "iface"
            self.index = 0
            return None
        if screen == "iface":
            self.screen = "rate"
            self.index = BAUD_RATES.index(state.baudrate) if state.baudrate in BAUD_RATES else 0
            return None
        if screen == "rate":
            rate = BAUD_RATES[self.index]
            self.screen = "handshake"
            self.index = 1 if state.rtscts else 0
            return f"baud:{rate}"
        if screen == "handshake":
            enabled = HS_ITEMS[self.index][1]
            self.close()
            return f"hs:{1 if enabled else 0}"
        if screen == "mmem":
            self.action = "STORE" if self.index == 0 else "LOAD"
            self.screen = "slot"
            self.slot = 1
            return None
        if screen == "slot":
            self.screen = "sure"
            return None
        if screen == "sure":
            kind = "save" if self.action == "STORE" else "load"
            slot = self.slot
            self.close()
            return f"{kind}:{slot}"
        return None

    def _move(self, delta: int, state: SupplyState) -> None:
        del state
        screen = self.screen
        if screen == "slot":
            # Pfeil nach oben zählt den Speicherplatz hoch, wie die Stelle im Zahlenwert.
            if delta < 0:
                self.slot = 1 if self.slot == 5 else self.slot + 1
            else:
                self.slot = 5 if self.slot == 1 else self.slot - 1
            return
        count = {
            "mode": len(MODE_ITEMS),
            "oper": len(OPER_ITEMS),
            "cont": len(CONT_ITEMS),
            "adj": len(ADJ_ITEMS),
            "prot": len(PROT_ITEMS),
            "mmem": 2,
            "rate": len(BAUD_RATES),
            "handshake": len(HS_ITEMS),
        }.get(screen or "", 0)
        if count > 1:
            self.index = (self.index + delta) % count

    def _current_index(self, screen: str, state: SupplyState) -> int:
        if screen == "oper":
            return {"IND": 0, "TRACK": 1, "PAR": 2}[state.mode]
        if screen == "cont":
            kind = state.cont_a if state.channel == "A" else state.cont_b
            return 0 if kind == "CV" else 1
        if screen == "adj":
            return 0 if state.adjustment == "DIRECT" else 1
        if screen == "prot":
            return 0 if state.protection == "LIM" else 1
        return 0
