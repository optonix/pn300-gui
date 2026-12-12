"""Fassade für die Oberfläche. Simulator oder COM-Port, gleiche Aufrufe."""

from __future__ import annotations

from pn300 import protocol
from pn300.errors import display_lines, parse_error, silent_when_limiting
from pn300.model import V_MAX, SupplyState
from pn300.simulator import Simulator
from pn300.transport import SerialTransport

MODES = {"OPER_IND": "IND", "OPER_TRAC": "TRACK", "OPER_PAR": "PAR"}


class Device:
    def __init__(self) -> None:
        self.state = SupplyState()
        self.port_name = "Simulator"
        self._link: Simulator | SerialTransport = Simulator(self.state)
        self.last_error = ""
        self.transport_error = ""
        self.esr = 0
        self.ese = 0
        self.stb = 0
        self.sre = 0
        self.test_result: float | None = None
        self.opc: float | None = None
        self.enter_remote()

    def use_port(self, name: str, baudrate: int | None = None, rtscts: bool | None = None) -> None:
        self.close()
        self.port_name = name or "Simulator"
        self.last_error = ""
        self.transport_error = ""
        if baudrate:
            self.state.baudrate = baudrate
        if rtscts is not None:
            self.state.rtscts = rtscts
        if self.port_name == "Simulator":
            self._link = Simulator(self.state)
            self.enter_remote()
            return
        try:
            self._link = SerialTransport(self.port_name, self.state.baudrate, self.state.rtscts)
            self._ask(protocol.DCL + protocol.REN + "*CLS")
            self.state.remote = True
            self.state.output_on = False
            self.poll()
        except Exception as exc:
            self.transport_error = str(exc)
            self.last_error = str(exc)
            self.port_name = "Simulator"
            self._link = Simulator(self.state)

    def close(self) -> None:
        self._link.close()

    def _send(self, command: str) -> str:
        try:
            answer = self._link.send(command)
            self.transport_error = ""
            self.last_error = ""
            return answer
        except Exception as exc:
            self.transport_error = str(exc)
            self.last_error = str(exc)
            return ""

    def _ask(self, command: str) -> str:
        answer = self._send(command)
        self.check_error()
        return answer

    def _query(self, command: str) -> str:
        """Abfrage nach einem Stellbefehl. Eine leere Antwort löscht dessen Fehler nicht."""
        kept_error = self.state.error
        kept_last = self.last_error
        kept_code = self.state.error_code
        answer = self._ask(command)
        if kept_error and not self.state.error:
            self.state.error = kept_error
            self.last_error = kept_last or kept_error
            self.state.error_code = kept_code
        return answer

    def _read_error(self) -> tuple[int, str]:
        # Abschnitt 7.3.3: vor ERR? kommt DCL, sonst kann die Abfrage selbst einen Fehler erzeugen.
        self._send(protocol.DCL)
        return parse_error(self._send(protocol.error_query()))

    def check_error(self) -> str:
        texts: list[str] = []
        saw_limit = False
        shown_code = 0
        for _ in range(2):
            code, text = self._read_error()
            if code == 0 and not text:
                break
            if silent_when_limiting(code, self.state.protection):
                saw_limit = True
                continue
            if text:
                texts.append(text)
                if display_lines(code) or not shown_code:
                    shown_code = code
        if saw_limit:
            self._read_der()
        shown = " ".join(texts)
        self.state.error = shown
        self.state.error_code = shown_code if shown else 0
        if shown:
            self.last_error = shown
        return shown

    def _read_der(self) -> None:
        value = protocol.parse_der(self._send(protocol.device_error_query()))
        if value is not None:
            self.state.der = value
        code, text = self._read_error()
        if text and not silent_when_limiting(code, self.state.protection):
            self.state.error = text
            self.state.error_code = code
            self.last_error = text

    def _remember(self, current: float | None, previous: float) -> float:
        return previous if current is None else current

    def poll(self) -> None:
        state = self.state
        selected = state.channel
        self._ask(protocol.select_channel("A"))
        self._ask(protocol.select_query())
        state.measured_va = self._remember(protocol.parse_number(self._ask(protocol.voltage_measured())), state.measured_va)
        state.measured_ia = self._remember(protocol.parse_number(self._ask(protocol.current_measured())), state.measured_ia)
        state.va = self._remember(protocol.parse_number(self._ask(protocol.voltage_query())), state.va)
        state.ia = self._remember(protocol.parse_number(self._ask(protocol.current_query())), state.ia)
        cont = protocol.parse_token(self._ask(protocol.cont_query()), ("CONT_CV", "CONT_CC"))
        if cont:
            state.cont_a = "CV" if cont == "CONT_CV" else "CC"
        self._ask(protocol.select_channel("B"))
        self._ask(protocol.select_query())
        state.measured_vb = self._remember(protocol.parse_number(self._ask(protocol.voltage_measured())), state.measured_vb)
        state.measured_ib = self._remember(protocol.parse_number(self._ask(protocol.current_measured())), state.measured_ib)
        state.vb = self._remember(protocol.parse_number(self._ask(protocol.voltage_query())), state.vb)
        state.ib = self._remember(protocol.parse_number(self._ask(protocol.current_query())), state.ib)
        cont = protocol.parse_token(self._ask(protocol.cont_query()), ("CONT_CV", "CONT_CC"))
        if cont:
            state.cont_b = "CV" if cont == "CONT_CV" else "CC"
        mode = protocol.parse_token(self._ask(protocol.operating_query()), ("OPER_IND", "OPER_TRAC", "OPER_PAR"))
        if mode:
            state.mode = MODES[mode]
        output = protocol.parse_output(self._ask(protocol.output_query()))
        if output is not None:
            state.output_on = output
        protection = protocol.parse_token(self._ask(protocol.protection_query()), ("PROT_LIM", "PROT_CUT"))
        if protection:
            state.protection = "LIM" if protection == "PROT_LIM" else "CUT"
        der = protocol.parse_der(self._ask(protocol.device_error_query()))
        if der is not None:
            state.der = der
        self._ask(protocol.select_channel(selected))
        state.channel = selected

    def _read_measurements(self, channel: str) -> None:
        state = self.state
        self._query(protocol.select_channel(channel))
        volts = protocol.parse_number(self._query(protocol.voltage_measured()))
        amps = protocol.parse_number(self._query(protocol.current_measured()))
        cont = protocol.parse_token(self._query(protocol.cont_query()), ("CONT_CV", "CONT_CC"))
        if channel == "A":
            if volts is not None:
                state.measured_va = volts
            if amps is not None:
                state.measured_ia = amps
            if cont:
                state.cont_a = "CV" if cont == "CONT_CV" else "CC"
        else:
            if volts is not None:
                state.measured_vb = volts
            if amps is not None:
                state.measured_ib = amps
            if cont:
                state.cont_b = "CV" if cont == "CONT_CV" else "CC"

    def _voltage_command(self, value: float) -> str:
        if value <= 0:
            return protocol.voltage_min()
        if value >= V_MAX:
            return protocol.voltage_max()
        return protocol.voltage_set(value)

    def _current_command(self, value: float) -> str:
        if value <= self.state.i_floor() + 1e-9:
            return protocol.current_min()
        if value >= self.state.i_limit() - 1e-9:
            return protocol.current_max()
        return protocol.current_set(value)

    def _assign_voltage(self, channel: str, value: float) -> None:
        if channel == "A" or self.state.mode in ("TRACK", "PAR"):
            self.state.va = value
        if channel == "B" or self.state.mode in ("TRACK", "PAR"):
            self.state.vb = value

    def _assign_current(self, channel: str, value: float) -> None:
        if channel == "A" or self.state.mode == "PAR":
            self.state.ia = value
        if channel == "B" or self.state.mode == "PAR":
            self.state.ib = value

    def _sync_output_after_limit(self) -> None:
        if self.state.protection == "CUT" or self.state.error_code in (21, 22):
            parsed = protocol.parse_output(self._query(protocol.output_query()))
            if parsed is not None:
                self.state.output_on = parsed

    def set_voltage(self, channel: str, value: float) -> None:
        self._ask(protocol.join_commands(protocol.select_channel(channel), self._voltage_command(value)))
        read = protocol.parse_number(self._query(protocol.voltage_query()))
        if read is not None:
            self._assign_voltage(channel, read)
        self._sync_output_after_limit()

    def set_current(self, channel: str, value: float) -> None:
        self._ask(protocol.join_commands(protocol.select_channel(channel), self._current_command(value)))
        read = protocol.parse_number(self._query(protocol.current_query()))
        if read is not None:
            self._assign_current(channel, read)
        self._sync_output_after_limit()

    def set_mode(self, mode: str) -> None:
        self._ask(protocol.operating_mode(mode))
        read = protocol.parse_token(self._query(protocol.operating_query()), ("OPER_IND", "OPER_TRAC", "OPER_PAR"))
        if not read:
            return
        self.state.mode = MODES[read]
        if self.state.mode == "TRACK":
            self.state.vb = self.state.va
        elif self.state.mode == "PAR":
            self.state.vb = self.state.va
            self.state.ib = self.state.ia
        selected = self.state.channel
        self._query(protocol.select_channel("A"))
        ia = protocol.parse_number(self._query(protocol.current_query()))
        if ia is not None:
            self.state.ia = ia
        self._query(protocol.select_channel("B"))
        ib = protocol.parse_number(self._query(protocol.current_query()))
        if ib is not None:
            self.state.ib = ib
        self._query(protocol.select_channel(selected))
        self.state.channel = selected

    def set_function(self, kind: str) -> None:
        channel = self.state.channel
        self._ask(protocol.join_commands(protocol.select_channel(channel), protocol.function_mode(kind)))
        cont = protocol.parse_token(self._query(protocol.cont_query()), ("CONT_CV", "CONT_CC"))
        if not cont:
            return
        value = "CV" if cont == "CONT_CV" else "CC"
        if channel == "A" or self.state.mode == "PAR":
            self.state.cont_a = value
        if channel == "B" or self.state.mode == "PAR":
            self.state.cont_b = value
        self._sync_output_after_limit()

    def set_protection(self, kind: str) -> None:
        self._ask(protocol.protection(kind))
        read = protocol.parse_token(self._query(protocol.protection_query()), ("PROT_LIM", "PROT_CUT"))
        if read:
            self.state.protection = "LIM" if read == "PROT_LIM" else "CUT"
        self._sync_output_after_limit()

    def set_output(self, enabled: bool) -> bool:
        selected = self.state.channel
        self._ask(protocol.output_on() if enabled else protocol.output_off())
        parsed = protocol.parse_output(self._query(protocol.output_query()))
        self.state.output_on = enabled if parsed is None else parsed
        self._read_measurements("A")
        self._read_measurements("B")
        self._query(protocol.select_channel(selected))
        self.state.channel = selected
        return self.state.output_on

    def save(self, slot: int) -> None:
        self._ask(protocol.save_preset(slot))

    def recall(self, slot: int) -> None:
        self._ask(protocol.recall_preset(slot))
        failed = self.state.error_code
        text = self.state.error
        last = self.last_error
        self.poll()
        if failed:
            self.state.error_code = failed
            self.state.error = text
            self.last_error = last

    def reset(self) -> None:
        self._ask(protocol.reset_command())
        self.poll()

    def identify(self) -> str:
        self.state.identity = self._ask(protocol.identify_query())
        self.read_interface_status()
        return self.state.identity

    def read_interface_status(self) -> None:
        self.test_result = protocol.parse_number(self._ask(protocol.test_query()))
        self._ask(protocol.wait_command())
        self._ask(protocol.operation_complete())
        self.opc = protocol.parse_number(self._ask(protocol.operation_complete_query()))
        esr = protocol.parse_number(self._ask(protocol.event_status_query()))
        if esr is not None:
            self.esr = int(esr)
        ese = protocol.parse_number(self._ask(protocol.event_enable_query()))
        if ese is not None:
            self.ese = int(ese)
            self._ask(protocol.event_enable(self.ese))
        stb = protocol.parse_number(self._ask(protocol.status_byte_query()))
        if stb is not None:
            self.stb = int(stb)
        sre = protocol.parse_number(self._ask(protocol.service_enable_query()))
        if sre is not None:
            self.sre = int(sre)
            self._ask(protocol.service_enable(self.sre))

    def lock_local(self) -> None:
        self._ask(protocol.LLO)
        self.state.lockout = True
        self.state.remote = True

    def enter_remote(self) -> None:
        self._ask(protocol.REN)
        self.state.remote = True
        self.state.output_on = False

    def set_local(self) -> None:
        self._ask(protocol.GTL)
        self.state.remote = False
        self.state.lockout = False

    def keep_channel(self) -> None:
        """Einschalten: SEL? lesen und diese Kanalwahl behalten."""
        entered = False
        if not self.state.remote:
            self.enter_remote()
            entered = True
        token = protocol.parse_token(self._ask(protocol.select_query()), ("SEL_A", "SEL_B"))
        if token == "SEL_A":
            self.state.channel = "A"
        elif token == "SEL_B":
            self.state.channel = "B"
        if entered:
            self.set_local()
