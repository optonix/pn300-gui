"""Serielle Leitung. Senden endet mit LF, Antworten kommen mit CR+LF."""

from __future__ import annotations

from pn300.serial_log import write as log_write


def expects_reply(command: str) -> bool:
    body = command.strip("\t\x19\x01\x14")
    return any(part.strip().endswith("?") for part in body.split(";"))


class SerialTransport:
    def __init__(self, port: str, baudrate: int = 9600, rtscts: bool = False) -> None:
        import serial

        self.port = port
        self.baudrate = baudrate
        self.rtscts = rtscts
        self._serial = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=1.5,
            write_timeout=1.5,
            rtscts=rtscts,
        )
        self._serial.reset_input_buffer()
        self._serial.reset_output_buffer()
        handshake = "RTS/CTS" if rtscts else "keines"
        log_write(
            "OPEN",
            f"{port} baud={baudrate} 8N1 handshake={handshake} timeout={self._serial.timeout}",
        )

    def send(self, command: str) -> str:
        self._drop_stale()
        payload = f"{command}\n".encode("ascii")
        log_write("TX", self.port, payload)
        self._serial.write(payload)
        self._serial.flush()
        if not expects_reply(command):
            leftover = self._read_available()
            if leftover:
                log_write("RX-UNSOLICITED", self.port, leftover)
            return ""
        raw = self._serial.readline()
        if not raw:
            log_write("TIMEOUT", f"{self.port} query={command!r}")
            raise TimeoutError(f"Keine Antwort auf {command}")
        log_write("RX", self.port, raw)
        extra = self._read_available()
        if extra:
            log_write("RX-EXTRA", self.port, extra)
        return raw.decode("ascii", errors="replace").strip()

    def close(self) -> None:
        if getattr(self, "_serial", None) is not None and self._serial.is_open:
            log_write("CLOSE", self.port)
            self._serial.close()

    def _drop_stale(self) -> None:
        waiting = self._serial.in_waiting
        if not waiting:
            return
        stale = self._serial.read(waiting)
        log_write("RX-STALE", self.port, stale)

    def _read_available(self) -> bytes:
        waiting = self._serial.in_waiting
        if not waiting:
            return b""
        return self._serial.read(waiting)
