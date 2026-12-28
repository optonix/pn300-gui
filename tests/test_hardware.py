import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from pn300 import protocol
from pn300.device import Device
from pn300.serial_log import log_path, read_tail
from pn300.simulator import Simulator
from pn300.transport import SerialTransport, expects_reply


def setUpModule() -> None:
    folder = tempfile.mkdtemp(prefix="pn300-hw-")
    os.environ["PN300_EEPROM"] = os.path.join(folder, "eeprom.json")
    os.environ["PN300_SERIAL_LOG"] = os.path.join(folder, "serial.log")


class FakeSerial:
    def __init__(self, hardware: Simulator) -> None:
        self.hardware = hardware
        self.is_open = True
        self.timeout = 1.5
        self.in_waiting = 0
        self.written: list[bytes] = []
        self._inbox = bytearray()
        self.stale = b""

    def reset_input_buffer(self) -> None:
        self._inbox.clear()
        self.in_waiting = 0

    def reset_output_buffer(self) -> None:
        return None

    def write(self, payload: bytes) -> int:
        self.written.append(payload)
        text = payload.decode("ascii").rstrip("\n")
        answer = self.hardware.send(text)
        if expects_reply(text) and answer:
            self._inbox.extend(f"{answer}\r\n".encode("ascii"))
        self.in_waiting = len(self._inbox)
        return len(payload)

    def flush(self) -> None:
        return None

    def readline(self) -> bytes:
        if not self._inbox:
            return b""
        data = bytes(self._inbox)
        self._inbox.clear()
        self.in_waiting = 0
        return data

    def read(self, size: int) -> bytes:
        data = bytes(self._inbox[:size])
        del self._inbox[:size]
        self.in_waiting = len(self._inbox)
        return data

    def close(self) -> None:
        self.is_open = False


def hardware_supply(volts: float = 12.5, amps: float = 0.75) -> Simulator:
    hardware = Simulator()
    hardware.state.remote = False
    hardware.state.va = volts
    hardware.state.vb = 5.0
    hardware.state.ia = amps
    hardware.state.ib = 0.25
    hardware.state.channel = "A"
    return hardware


def open_fake(hardware: Simulator) -> tuple[Device, FakeSerial]:
    port = FakeSerial(hardware)

    def factory(**_kwargs):
        return port

    with patch("serial.Serial", side_effect=factory):
        device = Device()
        device.use_port("COM9")
    return device, port


class TransportFraming(unittest.TestCase):
    def test_simulator_accepts_standalone_ren(self) -> None:
        hardware = hardware_supply()
        self.assertFalse(hardware.state.remote)
        hardware.send(protocol.REN)
        self.assertTrue(hardware.state.remote)
        hardware.send(protocol.GTL)
        self.assertFalse(hardware.state.remote)

    def test_query_needs_reply_and_control_line_does_not(self) -> None:
        self.assertTrue(expects_reply("VSET?"))
        self.assertTrue(expects_reply("SEL_A;ISET?"))
        self.assertFalse(expects_reply(protocol.DCL + protocol.REN + "*CLS"))
        self.assertFalse(expects_reply("SEL_A;VSET 12.50"))

    def test_open_resets_buffers_and_logs_settings(self) -> None:
        hardware = hardware_supply()
        fake = FakeSerial(hardware)
        fake.stale = b"junk"
        serial_mod = MagicMock()
        serial_mod.EIGHTBITS = 8
        serial_mod.PARITY_NONE = "N"
        serial_mod.STOPBITS_ONE = 1
        serial_mod.Serial.return_value = fake
        with patch.dict("sys.modules", {"serial": serial_mod}):
            link = SerialTransport("COM9", 9600, False)
            link.close()
        serial_mod.Serial.assert_called_once()
        kwargs = serial_mod.Serial.call_args.kwargs
        self.assertEqual(kwargs["baudrate"], 9600)
        self.assertEqual(kwargs["bytesize"], 8)
        self.assertFalse(kwargs["rtscts"])
        text = Path(log_path()).read_text(encoding="utf-8")
        self.assertIn("OPEN COM9 baud=9600 8N1 handshake=keines", text)
        self.assertIn("CLOSE COM9", text)

    def test_timeout_is_logged_and_raised(self) -> None:
        hardware = hardware_supply()
        fake = FakeSerial(hardware)
        fake.readline = lambda: b""  # type: ignore[method-assign]
        serial_mod = MagicMock()
        serial_mod.EIGHTBITS = 8
        serial_mod.PARITY_NONE = "N"
        serial_mod.STOPBITS_ONE = 1
        serial_mod.Serial.return_value = fake
        with patch.dict("sys.modules", {"serial": serial_mod}):
            link = SerialTransport("COM9", 9600, False)
            with self.assertRaises(TimeoutError):
                link.send("VSET?")
            link.close()
        text = Path(log_path()).read_text(encoding="utf-8")
        self.assertIn("TIMEOUT COM9 query='VSET?'", text)
        self.assertIn("TX COM9", text)


class HardwareSession(unittest.TestCase):
    def test_connect_reads_setpoints_from_local_instrument(self) -> None:
        hardware = hardware_supply(12.5, 0.75)
        device, port = open_fake(hardware)
        self.assertEqual(device.port_name, "COM9")
        self.assertTrue(device.state.remote)
        self.assertTrue(hardware.state.remote)
        self.assertAlmostEqual(device.state.va, 12.5)
        self.assertAlmostEqual(device.state.ia, 0.75)
        self.assertAlmostEqual(device.state.vb, 5.0)
        self.assertAlmostEqual(device.state.ib, 0.25)
        self.assertTrue(device.setpoints_ok)
        written = [item.decode("ascii", errors="replace") for item in port.written]
        poll_started = next(index for index, item in enumerate(written) if item.startswith("SEL_A"))
        self.assertFalse(any(item.startswith(protocol.DCL) for item in written[poll_started:]))
        self.assertTrue(any(item.endswith(b"VSET?\n") for item in port.written))
        log = read_tail()
        self.assertIn("TX COM9", log)
        self.assertIn("RX COM9", log)
        self.assertIn("V 12.50", log)

    def test_failed_query_does_not_look_like_default_reading(self) -> None:
        hardware = hardware_supply(12.5, 0.75)
        device, _port = open_fake(hardware)
        hardware.send = lambda command: ""  # type: ignore[method-assign]
        device.state.va = 12.5
        device.poll()
        self.assertFalse(device.setpoints_ok)
        self.assertIn("Keine Antwort", device.last_error)
        self.assertAlmostEqual(device.state.va, 12.5)

    def test_power_cycle_reenters_remote_and_reads_setpoints(self) -> None:
        from pn300_gui.panel import PN300Panel

        class Page:
            def update(self) -> None:
                return None

            def open(self, _dialog) -> None:
                return None

            def close(self, _dialog) -> None:
                return None

            def set_clipboard(self, _text: str) -> None:
                return None

        hardware = hardware_supply(8.25, 1.1)
        device, _port = open_fake(hardware)
        panel = PN300Panel(Page(), device)  # type: ignore[arg-type]
        panel.step_delay = 0
        panel.build()
        panel.toggle_mains(None)
        self.assertFalse(panel.state.mains)
        self.assertFalse(hardware.state.remote)
        hardware.state.va = 8.25
        panel.toggle_mains(None)
        self.assertTrue(panel.state.mains)
        self.assertTrue(panel.state.remote)
        self.assertTrue(hardware.state.remote)
        self.assertAlmostEqual(panel.state.va, 8.25)
        self.assertAlmostEqual(panel.state.ia, 1.1)

    def test_adjust_after_local_sends_new_setpoint(self) -> None:
        from pn300_gui.panel import PN300Panel

        class Page:
            def update(self) -> None:
                return None

        hardware = hardware_supply(12.5, 0.75)
        device, _port = open_fake(hardware)
        panel = PN300Panel(Page(), device)  # type: ignore[arg-type]
        panel.blink_delay = 60
        panel.build()
        panel.on_local(None)
        self.assertFalse(hardware.state.remote)
        panel.on_v(None)
        self.assertIn("12.50", panel.state.draft)
        for _ in range(4):
            panel.on_left(None)
        panel.on_up(None)
        self.assertIn("22.50", panel.lcd_2.value)
        panel.on_enter(None)
        self.assertTrue(hardware.state.remote)
        self.assertAlmostEqual(hardware.state.va, 22.5)
        self.assertAlmostEqual(panel.state.va, 22.5)

    def test_poll_reads_distinct_channel_setpoints_without_dcl(self) -> None:
        hardware = hardware_supply(7.0, 2.150)
        hardware.state.vb = 12.0
        hardware.state.ib = 2.300
        device, port = open_fake(hardware)
        port.written.clear()
        hardware.sent.clear()
        device.poll()
        self.assertAlmostEqual(device.state.va, 7.0)
        self.assertAlmostEqual(device.state.ia, 2.150)
        self.assertAlmostEqual(device.state.vb, 12.0)
        self.assertAlmostEqual(device.state.ib, 2.300)
        self.assertNotIn(protocol.DCL, hardware.sent)
        self.assertIn("SEL_B", hardware.sent)
        written = [item.decode("ascii", errors="replace") for item in port.written]
        self.assertFalse(any(protocol.DCL in item for item in written))

    def test_dcl_resets_selected_channel_to_a(self) -> None:
        hardware = hardware_supply()
        hardware.state.remote = True
        hardware.send("SEL_B")
        self.assertEqual(hardware.send("SEL?"), "SEL_B")
        hardware.send(protocol.DCL)
        self.assertEqual(hardware.send("SEL?"), "SEL_A")
        hardware.send("SEL_B")
        hardware.send(protocol.DCL)
        self.assertEqual(hardware.send("VSET?"), "V 12.50")

    def test_overlapping_calls_keep_query_and_reply_together(self) -> None:
        import threading
        import time

        hardware = hardware_supply(7.0, 2.150)
        device, port = open_fake(hardware)

        class SlowSerial(FakeSerial):
            def __init__(self, inner: FakeSerial) -> None:
                self.__dict__.update(inner.__dict__)
                self.delay = 0.04
                self.busy = False
                self.overlap = False
                self.guard = threading.Lock()

            def write(self, payload: bytes) -> int:
                text = payload.decode("ascii").rstrip("\n")
                with self.guard:
                    if self.busy:
                        self.overlap = True
                    self.busy = True
                written = FakeSerial.write(self, payload)
                if not expects_reply(text):
                    with self.guard:
                        self.busy = False
                return written

            def readline(self) -> bytes:
                time.sleep(self.delay)
                data = FakeSerial.readline(self)
                with self.guard:
                    self.busy = False
                return data

            def read(self, size: int) -> bytes:
                data = FakeSerial.read(self, size)
                return data

        slow = SlowSerial(port)
        device._link._serial = slow
        errors: list[BaseException] = []

        def run(action) -> None:
            try:
                action()
            except BaseException as exc:
                errors.append(exc)

        first = threading.Thread(target=run, args=(device.poll,))
        second = threading.Thread(target=run, args=(lambda: device.set_voltage("A", 9.0),))
        first.start()
        time.sleep(0.02)
        second.start()
        first.join()
        second.join()
        self.assertEqual(errors, [])
        self.assertFalse(slow.overlap)
        self.assertAlmostEqual(device.state.va, 9.0)
        self.assertAlmostEqual(hardware.state.va, 9.0)
        device.set_voltage("A", 11.0)
        self.assertAlmostEqual(hardware.state.va, 11.0)
        self.assertAlmostEqual(device.state.va, 11.0)

    def test_direct_up_writes_instrument(self) -> None:
        from pn300_gui.panel import PN300Panel

        class Page:
            def update(self) -> None:
                return None

        hardware = hardware_supply(12.5, 0.75)
        device, _port = open_fake(hardware)
        panel = PN300Panel(Page(), device)  # type: ignore[arg-type]
        panel.blink_delay = 60
        panel.build()
        panel.state.adjustment = "DIRECT"
        panel.on_v(None)
        panel.on_left(None)
        panel.on_up(None)
        self.assertAlmostEqual(hardware.state.va, 12.6)
        self.assertAlmostEqual(panel.state.va, 12.6)


if __name__ == "__main__":
    unittest.main()
