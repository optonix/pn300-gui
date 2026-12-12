"""Dieselbe Aufrufseite wie die serielle Leitung, ohne Gerät."""

from __future__ import annotations

from pn300.model import SupplyState
from pn300.protocol import DCL, GTL, LINE_LIMIT, LLO, REN, allowed_in_local

# Dieselbe Last, die _measure als Stromanzeige benutzt.
LOAD_A = 0.1
DER_ACV = 1 << 0
DER_ACC = 1 << 1
DER_BCV = 1 << 4
DER_BCC = 1 << 5
DER_MEM = 1 << 6
DER_OVH = 1 << 7
DER_LIMITS = DER_ACV | DER_ACC | DER_BCV | DER_BCC
ESR_OPC = 1 << 0
ESR_QYE = 1 << 2
ESR_DDE = 1 << 3
ESR_EXE = 1 << 4
ESR_CME = 1 << 5
ESR_PON = 1 << 7
_ESR_BIT = {
    21: ESR_DDE,
    22: ESR_DDE,
    91: ESR_DDE,
    96: ESR_DDE,
    111: ESR_QYE,
    114: ESR_QYE,
    117: ESR_QYE,
    120: ESR_QYE,
    132: ESR_EXE,
    134: ESR_EXE,
    151: ESR_CME,
    181: ESR_CME,
}


class Simulator:
    def __init__(self, state: SupplyState | None = None) -> None:
        self.state = state or SupplyState()
        self.sent: list[str] = []
        self.errors: list[int] = []
        self.esr = 0
        self.ese = 0
        self.stb = 0
        self.sre = 0
        self.asked_cc_a = False
        self.asked_cc_b = False
        self.failed_units: set[str] = set()
        self.overheated = False
        self.mav = False
        self.esr = ESR_PON
        self._update_stb()

    def send(self, command: str) -> str:
        self.sent.append(command)
        self.mav = False
        if len(command) > LINE_LIMIT:
            self._push_error(181)
            return ""
        self._update_stb()
        answers = []
        for part in command.split(";"):
            answers.append(self._one(part))
        answer = next((item for item in reversed(answers) if item), "")
        if answer:
            self.mav = True
            self._update_stb()
        return answer

    def _push_error(self, code: int) -> None:
        bit = _ESR_BIT.get(code)
        if bit:
            self.esr |= bit
            self._update_stb()
        if not code or code in self.errors or len(self.errors) >= 2:
            return
        self.errors.append(code)

    def _update_stb(self) -> None:
        esb = 1 if (self.esr & self.ese) else 0
        mav = 1 if self.mav else 0
        base = (esb << 5) | (mav << 4)
        enabled = self.sre & ~0x40
        mss = 1 if (base & enabled) else 0
        self.stb = base | (mss << 6)

    def _clear_status(self) -> None:
        self._clear_errors()
        self.esr = 0
        self.ese = 0
        self.sre = 0
        self.stb = 0
        self.mav = False

    def _mask_value(self, arg: str) -> int | None:
        try:
            value = int(float(arg)) if arg else 0
        except ValueError:
            self._push_error(134)
            return None
        if not 0 <= value <= 255:
            self._push_error(134)
            return None
        return value

    def _clear_errors(self) -> None:
        self.errors.clear()

    def _one(self, command: str) -> str:
        text = command.strip()
        if text.startswith(DCL) or text.startswith(REN) or text.startswith(LLO) or text.startswith(GTL):
            if REN in text:
                self.state.remote = True
                self.state.output_on = False
                self.state.measured_ia = 0.0
                self.state.measured_ib = 0.0
            if LLO in text:
                self.state.lockout = True
                self.state.remote = True
            if GTL in text:
                self.state.remote = False
                self.state.lockout = False
            text = text.strip("\t\x19\x01\x14")
            if not text:
                return ""
        if text and not self.state.remote and not allowed_in_local(text):
            self._push_error(132)
            return ""
        name, _, arg = text.partition(" ")
        state = self.state
        if name == "OPER_IND":
            state.mode = "IND"
            self._clamp_currents()
            self._measure()
        elif name == "OPER_TRAC":
            state.mode = "TRACK"
            state.vb = state.va
            self._clamp_currents()
            self._measure()
        elif name == "OPER_PAR":
            state.mode = "PAR"
            state.vb = state.va
            self._clamp_currents()
            state.ib = state.ia
            state.cont_b = state.cont_a
            self.asked_cc_b = self.asked_cc_a
            self._measure()
        elif name == "OPER?":
            return {"IND": "OPER_IND", "TRACK": "OPER_TRAC", "PAR": "OPER_PAR"}[state.mode]
        elif name == "SEL_A":
            state.channel = "A"
        elif name == "SEL_B":
            state.channel = "B"
        elif name == "SEL?":
            return "SEL_A" if state.channel == "A" else "SEL_B"
        elif name == "CONT_CV":
            self._set_asked(False)
            self._set_cont("CV")
            self._measure()
        elif name == "CONT_CC":
            self._set_asked(True)
            self._set_cont("CC")
            self._measure()
        elif name == "CONT?":
            kind = state.cont_a if state.channel == "A" else state.cont_b
            return "CONT_CV" if kind == "CV" else "CONT_CC"
        elif name == "VSET":
            self._set_v(self._number(arg))
        elif name == "VSET_MIN":
            self._set_v(0.0)
        elif name == "VSET_MAX":
            self._set_v(30.0)
        elif name == "VSET?":
            value = state.va if state.channel == "A" else state.vb
            return f"V {value:.2f}"
        elif name == "VOUT?":
            value = state.measured_va if state.channel == "A" else state.measured_vb
            return f"V {value:.2f}"
        elif name == "ISET":
            self._set_i(self._number(arg))
        elif name == "ISET_MIN":
            self._set_i(state.i_floor())
        elif name == "ISET_MAX":
            self._set_i(state.i_limit())
        elif name == "ISET?":
            value = state.ia if state.channel == "A" else state.ib
            return f"A {value:.3f}"
        elif name == "IOUT?":
            value = state.measured_ia if state.channel == "A" else state.measured_ib
            return f"A {value:.3f}"
        elif name == "OUT_ON":
            state.output_on = True
            self._measure()
            return "OUT_ON" if state.output_on else "OUT_OFF"
        elif name == "OUT_OFF":
            state.output_on = False
            state.measured_ia = 0.0
            state.measured_ib = 0.0
            self.der_clear_limits()
            return "OUT_OFF"
        elif name == "OUT?":
            return "OUT_ON" if state.output_on else "OUT_OFF"
        elif name == "PROT_LIM":
            state.protection = "LIM"
            self._measure()
        elif name == "PROT_CUT":
            state.protection = "CUT"
            self._measure()
        elif name == "PROT?":
            return "PROT_LIM" if state.protection == "LIM" else "PROT_CUT"
        elif name == "*SAV":
            slot = self._slot(arg)
            if slot is None:
                return ""
            state.memories[slot] = (
                state.va,
                state.ia,
                state.vb,
                state.ib,
                state.mode,
                state.cont_a,
                state.cont_b,
                state.protection,
            )
        elif name == "*RCL":
            slot = self._slot(arg)
            if slot is None:
                return ""
            if slot not in state.memories:
                self._push_error(96)
                state.der |= DER_MEM
                return ""
            (
                state.va,
                state.ia,
                state.vb,
                state.ib,
                state.mode,
                state.cont_a,
                state.cont_b,
                state.protection,
            ) = state.memories[slot]
            self.asked_cc_a = state.cont_a == "CC"
            self.asked_cc_b = state.cont_b == "CC"
            state.der &= ~DER_MEM
            self._measure()
        elif name == "*RST":
            state.output_on = False
            state.mode = "IND"
            state.cont_a = state.cont_b = "CV"
            state.va = state.vb = 0.0
            state.ia = state.ib = 2.3
            state.protection = "LIM"
            state.channel = "A"
            self.asked_cc_a = False
            self.asked_cc_b = False
            self.der_clear_limits()
            self._clear_status()
            self.esr = ESR_PON
            self._update_stb()
            self._measure()
        elif name == "*IDN?":
            return "GRUNDIG,PN300,0,SIM"
        elif name == "*CLS":
            self._clear_status()
        elif name == "ERR?":
            code = self.errors.pop(0) if self.errors else 0
            return str(code)
        elif name == "DER?":
            return f"DER {state.der}"
        elif name == "*TST?":
            return "1" if self.failed_units else "0"
        elif name == "*WAI":
            return ""
        elif name == "*OPC":
            self.esr |= ESR_OPC
            self._update_stb()
        elif name == "*OPC?":
            return "1"
        elif name == "*ESR?":
            value = self.esr
            self.esr = 0
            self._update_stb()
            return f"ESR {value}"
        elif name == "*ESE":
            mask = self._mask_value(arg)
            if mask is None:
                return ""
            self.ese = mask
            self._update_stb()
        elif name == "*ESE?":
            return str(self.ese)
        elif name == "*SRE":
            mask = self._mask_value(arg)
            if mask is None:
                return ""
            self.sre = mask & ~0x40
            self._update_stb()
        elif name == "*SRE?":
            return str(self.sre)
        elif name == "*STB?":
            self._update_stb()
            return f"STB {self.stb}"
        elif name:
            self._push_error(151)
        return ""

    def der_clear_limits(self) -> None:
        self.state.der &= ~DER_LIMITS

    def _clamp_currents(self) -> None:
        floor = self.state.i_floor()
        limit = self.state.i_limit()
        self.state.ia = min(max(self.state.ia, floor), limit)
        self.state.ib = min(max(self.state.ib, floor), limit)

    def _set_asked(self, value: bool) -> None:
        if self.state.channel == "A" or self.state.mode == "PAR":
            self.asked_cc_a = value
        if self.state.channel == "B" or self.state.mode == "PAR":
            self.asked_cc_b = value

    def _set_cont(self, kind: str) -> None:
        if self.state.channel == "A" or self.state.mode == "PAR":
            self.state.cont_a = kind
        if self.state.channel == "B" or self.state.mode == "PAR":
            self.state.cont_b = kind

    def _force_cont(self, channel: str, kind: str) -> None:
        if channel == "A" or self.state.mode == "PAR":
            self.state.cont_a = kind
        if channel == "B" or self.state.mode == "PAR":
            self.state.cont_b = kind

    def _number(self, arg: str) -> float | None:
        try:
            return float(arg)
        except ValueError:
            self._push_error(134)
            return None

    def _slot(self, arg: str) -> int | None:
        try:
            slot = int(arg)
        except ValueError:
            self._push_error(134)
            return None
        if not 0 <= slot <= 5:
            self._push_error(134)
            return None
        return slot

    def _set_v(self, value: float | None) -> None:
        if value is None:
            return
        if value < -1e-9 or value > 30 + 1e-9:
            self._push_error(134)
            return
        if self.state.channel == "A" or self.state.mode in ("TRACK", "PAR"):
            self.state.va = value
        if self.state.channel == "B" or self.state.mode in ("TRACK", "PAR"):
            self.state.vb = value
        self._measure()

    def _set_i(self, value: float | None) -> None:
        if value is None:
            return
        state = self.state
        if value < state.i_floor() - 1e-9 or value > state.i_limit() + 1e-9:
            self._push_error(134)
            return
        if state.channel == "A" or state.mode == "PAR":
            state.ia = value
        if state.channel == "B" or state.mode == "PAR":
            state.ib = value
        self._measure()

    def power_up(self, retained: dict | None, battery_failed: bool) -> None:
        state = self.state
        state.output_on = False
        state.remote = False
        state.lockout = False
        if battery_failed:
            state.va = state.vb = 0.0
            state.ia = state.ib = 0.001
        elif retained:
            state.va = retained["va"]
            state.ia = retained["ia"]
            state.vb = retained["vb"]
            state.ib = retained["ib"]
            state.mode = retained["mode"]
            state.cont_a = retained["cont_a"]
            state.cont_b = retained["cont_b"]
            state.protection = retained["protection"]
            state.adjustment = retained["adjustment"]
            state.baudrate = retained["baudrate"]
            state.rtscts = retained["rtscts"]
            state.channel = retained["channel"]
            self.asked_cc_a = retained["asked_a"]
            self.asked_cc_b = retained["asked_b"]
        state.measured_ia = 0.0
        state.measured_ib = 0.0
        self.der_clear_limits()
        self.esr = ESR_PON
        self.ese = 0
        self.sre = 0
        self.stb = 0
        self._measure()

    def _measure(self) -> None:
        if self.overheated:
            if not self.state.der & DER_OVH:
                self._push_error(91)
            self.state.der |= DER_OVH
        else:
            self.state.der &= ~DER_OVH
        self._apply_limits()
        state = self.state
        on = state.output_on
        state.measured_va = state.va if on else 0.0
        state.measured_vb = state.vb if on else 0.0
        state.measured_ia = min(state.ia, LOAD_A) if on else 0.0
        state.measured_ib = min(state.ib, LOAD_A) if on else 0.0

    def _apply_limits(self) -> None:
        if not self.state.output_on:
            self.der_clear_limits()
            return
        self._limit_channel("A")
        if self.state.output_on:
            self._limit_channel("B")
        else:
            self.der_clear_limits()

    def _limit_channel(self, channel: str) -> None:
        state = self.state
        if channel == "A":
            cont = state.cont_a
            current = state.ia
            asked = self.asked_cc_a
            i_mask, v_mask = DER_ACC, DER_ACV
        else:
            cont = state.cont_b
            current = state.ib
            asked = self.asked_cc_b
            i_mask, v_mask = DER_BCC, DER_BCV
        if cont == "CV" and current < LOAD_A:
            if not state.der & i_mask:
                self._push_error(21)
            state.der = (state.der | i_mask) & ~v_mask
            if state.protection == "LIM":
                self._force_cont(channel, "CC")
            else:
                state.output_on = False
            return
        if asked and cont == "CC" and current > LOAD_A:
            if not state.der & v_mask:
                self._push_error(22)
            state.der = (state.der | v_mask) & ~i_mask
            if state.protection == "LIM":
                self._force_cont(channel, "CV")
                if channel == "A":
                    self.asked_cc_a = False
                else:
                    self.asked_cc_b = False
            else:
                state.output_on = False
            return
        if current >= LOAD_A:
            state.der &= ~i_mask
        if not asked:
            state.der &= ~v_mask
        if cont == "CC" and not asked and current >= LOAD_A:
            self._force_cont(channel, "CV")

    def close(self) -> None:
        return None
