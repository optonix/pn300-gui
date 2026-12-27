import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from pn300 import protocol
from pn300.device import Device
from pn300.errors import parse_error
from pn300.simulator import DER_ACC, DER_ACV, DER_OVH, ESR_QYE, Simulator


def setUpModule() -> None:
    os.environ["PN300_EEPROM"] = os.path.join(tempfile.mkdtemp(prefix="pn300-eeprom-"), "eeprom.json")


def commands(device: Device) -> list[str]:
    link = device._link
    assert isinstance(link, Simulator)
    return link.sent


class CommandText(unittest.TestCase):
    def test_new_commands_match_manual(self) -> None:
        self.assertEqual(protocol.voltage_min(), "VSET_MIN")
        self.assertEqual(protocol.voltage_max(), "VSET_MAX")
        self.assertEqual(protocol.current_min(), "ISET_MIN")
        self.assertEqual(protocol.current_max(), "ISET_MAX")
        self.assertEqual(protocol.select_query(), "SEL?")
        self.assertEqual(protocol.test_query(), "*TST?")
        self.assertEqual(protocol.wait_command(), "*WAI")
        self.assertEqual(protocol.operation_complete(), "*OPC")
        self.assertEqual(protocol.operation_complete_query(), "*OPC?")
        self.assertEqual(protocol.event_status_query(), "*ESR?")
        self.assertEqual(protocol.event_enable(7), "*ESE 7")
        self.assertEqual(protocol.event_enable_query(), "*ESE?")
        self.assertEqual(protocol.status_byte_query(), "*STB?")
        self.assertEqual(protocol.service_enable(3), "*SRE 3")
        self.assertEqual(protocol.service_enable_query(), "*SRE?")
        self.assertEqual(protocol.device_error_query(), "DER?")
        self.assertEqual(protocol.reset_command(), "*RST")
        self.assertEqual(protocol.parse_der("DER 18"), 18)
        self.assertTrue(protocol.allowed_in_local("*IDN?"))
        self.assertTrue(protocol.allowed_in_local("*ESE 4"))
        self.assertFalse(protocol.allowed_in_local("VSET 1.00"))

    def test_existing_setpoint_text_unchanged(self) -> None:
        self.assertEqual(protocol.voltage_set(12.5), "VSET 12.50")
        self.assertEqual(protocol.current_set(1), "ISET 1.000")
        self.assertEqual(parse_error("21")[1], "Stromgrenze überschritten")


class DeviceBehavior(unittest.TestCase):
    def test_simulator_port_enters_remote_and_drops_output(self) -> None:
        device = Device()
        device.state.output_on = True
        device.use_port("Simulator")
        self.assertTrue(device.state.remote)
        self.assertFalse(device.state.output_on)
        self.assertIn("\t", commands(device))

    def test_local_rejects_without_applying(self) -> None:
        device = Device()
        device.set_local()
        before = device.state.va
        device.set_voltage("A", 12.5)
        self.assertEqual(device.state.va, before)
        self.assertIn("Local", device.state.error)
        self.assertIn("SEL_A;VSET 12.50", commands(device))

    def test_setpoints_keep_vset_iset_except_at_rails(self) -> None:
        device = Device()
        device.set_voltage("A", 12.5)
        device.set_current("A", 1)
        sent = commands(device)
        self.assertIn("SEL_A;VSET 12.50", sent)
        self.assertIn("SEL_A;ISET 1.000", sent)
        self.assertEqual(device.state.va, 12.5)
        self.assertEqual(device.state.ia, 1)
        device.set_voltage("A", 0)
        device.set_voltage("B", 30)
        device.set_current("A", 0.001)
        device.set_current("B", 2.3)
        sent = commands(device)
        self.assertIn("SEL_A;VSET_MIN", sent)
        self.assertIn("SEL_B;VSET_MAX", sent)
        self.assertIn("SEL_A;ISET_MIN", sent)
        self.assertIn("SEL_B;ISET_MAX", sent)

    def test_output_reads_measurements_and_regulation(self) -> None:
        device = Device()
        device.set_output(True)
        sent = commands(device)
        self.assertIn("OUT_ON", sent)
        self.assertIn("OUT?", sent)
        self.assertIn("VOUT?", sent)
        self.assertIn("IOUT?", sent)
        self.assertIn("CONT?", sent)
        self.assertTrue(device.state.output_on)
        self.assertEqual(device.state.channel, "A")

    def test_reset_sends_only_rst_and_reads_zero(self) -> None:
        device = Device()
        device.set_voltage("A", 12.5)
        device.reset()
        sent = commands(device)
        self.assertIn("*RST", sent)
        self.assertNotIn("*RST;*CLS", sent)
        self.assertEqual(device.state.va, 0)
        self.assertEqual(device.state.ia, 2.3)
        self.assertEqual(device.state.mode, "IND")
        self.assertFalse(device.state.output_on)

    def test_every_command_is_followed_by_err(self) -> None:
        device = Device()
        device._link.sent.clear()
        device.set_local()
        device.enter_remote()
        device.lock_local()
        device.identify()
        sent = commands(device)
        self.assertEqual(protocol.GTL, "\x01")
        self.assertIn("\x01", sent)
        self.assertIn("\t", sent)
        self.assertIn("\x19", sent)
        self.assertIn("*IDN?", sent)
        for command in ("*TST?", "*WAI", "*OPC", "*OPC?", "*ESR?", "*ESE?", "*ESE 0", "*STB?", "*SRE?", "*SRE 0"):
            self.assertIn(command, sent, command)
        for index, command in enumerate(sent):
            if command == "ERR?":
                continue
            self.assertEqual(sent[index + 1], "ERR?", command)
            self.assertNotEqual(command, protocol.DCL)
        self.assertNotIn(protocol.DCL, sent)
        device._link.sent.clear()
        device.poll()
        polled = commands(device)
        self.assertNotIn(protocol.DCL, polled)
        for command in ("SEL?", "VOUT?", "IOUT?", "CONT?", "DER?"):
            self.assertIn(command, polled, command)

    def test_limiting_uses_leds_not_text(self) -> None:
        device = Device()
        device.set_output(True)
        device.set_current("A", 0.001)
        self.assertEqual(device.state.error, "")
        self.assertEqual(device.last_error, "")
        self.assertEqual(device.state.cont_a, "CC")
        self.assertTrue(device.state.der & DER_ACC)
        self.assertTrue(device.state.output_on)

    def test_cut_out_reports_text_and_opens_output(self) -> None:
        device = Device()
        device.set_protection("CUT")
        device.set_output(True)
        device.set_current("A", 0.001)
        self.assertFalse(device.state.output_on)
        self.assertIn("Stromgrenze", device.state.error)

    def test_two_error_codes_are_kept(self) -> None:
        device = Device()
        simulator = device._link
        assert isinstance(simulator, Simulator)
        simulator.send("*RCL 4")
        simulator.state.remote = False
        simulator.send("VSET 1.00")
        self.assertEqual(simulator.send("ERR?"), "96")
        self.assertEqual(simulator.send("ERR?"), "132")
        self.assertEqual(simulator.send("ERR?"), "0")
        self.assertEqual(device.state.va, 30)

    def test_voltage_limit_when_cc_is_requested(self) -> None:
        device = Device()
        device.set_output(True)
        device.set_function("CC")
        self.assertEqual(device.state.cont_a, "CV")
        self.assertEqual(device.state.error, "")
        self.assertTrue(device.state.der & DER_ACV)
        device.set_protection("CUT")
        device.set_function("CC")
        self.assertFalse(device.state.output_on)
        self.assertIn("Spannungsgrenze", device.state.error)

    def test_cut_out_on_output_enable_keeps_error(self) -> None:
        device = Device()
        device.set_protection("CUT")
        device.set_current("A", 0.001)
        device.set_output(True)
        self.assertFalse(device.state.output_on)
        self.assertEqual(device.state.error_code, 21)
        self.assertIn("Stromgrenze", device.state.error)

    def test_parallel_mode_clamps_current_limits(self) -> None:
        device = Device()
        device.set_current("A", 0.05)
        device.set_mode("PAR")
        self.assertAlmostEqual(device.state.ia, 0.3)
        self.assertAlmostEqual(device.state.ib, 0.3)
        device.set_current("A", 4.0)
        device.set_mode("IND")
        self.assertAlmostEqual(device.state.ia, 2.3)
        self.assertAlmostEqual(device.state.ib, 2.3)

    def test_save_and_recall_restore_function_and_protection(self) -> None:
        device = Device()
        device.set_voltage("A", 12.5)
        device.set_current("A", 0.5)
        device.set_function("CC")
        device.set_protection("CUT")
        device.state.adjustment = "DIRECT"
        device.save(2)
        device.reset()
        device.state.adjustment = "INDIRECT"
        device.recall(2)
        self.assertAlmostEqual(device.state.va, 12.5)
        self.assertAlmostEqual(device.state.ia, 0.5)
        self.assertEqual(device.state.cont_a, "CC")
        self.assertEqual(device.state.protection, "CUT")
        self.assertEqual(device.state.adjustment, "DIRECT")

    def test_memories_survive_process_restart(self) -> None:
        device = Device()
        device.state.adjustment = "DIRECT"
        device.set_voltage("A", 8.25)
        device.set_function("CC")
        device.set_protection("CUT")
        device.save(1)
        link = device._link
        assert isinstance(link, Simulator)
        device.state.memories.clear()
        link.power_up(None, False)
        self.assertEqual(link.state.memories[1][-1], "DIRECT")
        script = "\n".join(
            [
                "from pn300.device import Device",
                "device = Device()",
                "device.recall(1)",
                "print(device.state.adjustment)",
                "print(f'{device.state.va:.2f}')",
                "print(device.state.cont_a)",
                "print(device.state.protection)",
            ]
        )
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=Path(__file__).resolve().parents[1],
            env=os.environ.copy(),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout.splitlines(), ["DIRECT", "8.25", "CC", "CUT"])

    def test_query_errors_come_from_the_message(self) -> None:
        sim = Simulator()
        sim.state.remote = True
        sim.send("VSET?;ISET?")
        self.assertEqual(sim.send("ERR?"), "114")
        self.assertEqual(sim.send("ERR?"), "120")
        self.assertTrue(sim.esr & ESR_QYE)
        sim = Simulator()
        sim.state.remote = True
        sim.send("*IDN?;VSET?")
        self.assertEqual(sim.send("ERR?"), "114")
        self.assertEqual(sim.send("ERR?"), "120")
        sim = Simulator()
        sim.state.remote = True
        sim.send("VSET? 3")
        self.assertEqual(sim.send("ERR?"), "120")
        self.assertEqual(sim.state.va, 30)
        sim = Simulator()
        sim.state.remote = True
        sim.send("VSET 1.00?")
        self.assertEqual(sim.send("ERR?"), "111")
        self.assertEqual(sim.state.va, 30)
        sim = Simulator()
        sim.state.remote = True
        sim.send("?")
        self.assertEqual(sim.send("ERR?"), "111")
        cmd = "VSET?;VSET 1.00"
        cmd = cmd + (" " * (protocol.LINE_LIMIT - len(cmd)))
        self.assertEqual(len(cmd), protocol.LINE_LIMIT)
        sim = Simulator()
        sim.state.remote = True
        sim.send(cmd)
        self.assertEqual(sim.send("ERR?"), "117")
        self.assertEqual(sim.send("ERR?"), "0")
        sim = Simulator()
        sim.state.remote = True
        self.assertTrue(sim.send("SEL_A;VSET?").startswith("V "))
        self.assertEqual(sim.send("ERR?"), "0")

    def test_overtemperature_follows_dissipation(self) -> None:
        sim = Simulator()
        sim.state.remote = True
        self.assertFalse(sim.overheated)
        sim.send("OUT_ON")
        self.assertEqual(sim.state.der & 0x80, 0)
        sim.send("VSET_MIN")
        self.assertEqual(sim.state.der & 0x80, 0)
        sim.send("SEL_B")
        sim.send("VSET_MIN")
        self.assertEqual(sim.state.der & DER_OVH, DER_OVH)
        self.assertEqual(sim.state.der & 0x80, 0x80)
        self.assertEqual(sim.send("ERR?"), "91")
        self.assertFalse(sim.overheated)
        sim.send("OUT_OFF")
        self.assertEqual(sim.state.der & 0x80, 0)

    def test_esr_stb_format_and_overheat(self) -> None:
        sim = Simulator()
        sim.state.remote = True
        self.assertTrue(sim.send("*ESR?").startswith("ESR "))
        self.assertTrue(sim.send("*STB?").startswith("STB "))
        sim.overheated = True
        sim.send("OUT_ON")
        self.assertTrue(sim.state.der & 0x80)
        self.assertEqual(sim.send("ERR?"), "91")


class PanelControls(unittest.TestCase):
    def test_bottom_row_has_the_missing_controls(self) -> None:
        import flet as ft

        from pn300_gui.panel import PN300Panel

        class Page:
            def update(self) -> None:
                return None

        panel = PN300Panel(Page(), Device())  # type: ignore[arg-type]
        shell = panel.build()
        labels = []

        def walk(control: object) -> None:
            if isinstance(control, ft.Text) and control.value:
                labels.append(str(control.value))
            content = getattr(control, "content", None)
            for child in list(getattr(control, "controls", None) or []):
                walk(child)
            if content is not None and content is not control:
                walk(content)

        walk(shell)
        for name in ("Suchen", "CV/CC", "LIMITING", "Reset", "Sperre", "Handshake:"):
            self.assertIn(name, labels, name)
        self.assertIn(panel.handshake, _flat(shell))
        panel.on_local(None)
        self.assertFalse(panel.state.remote)
        self.assertIn("\x01", commands(panel.device))


def _flat(control: object) -> list[object]:
    found = [control]
    content = getattr(control, "content", None)
    if content is not None and content is not control:
        found.extend(_flat(content))
    for child in list(getattr(control, "controls", None) or []):
        found.extend(_flat(child))
    return found


if __name__ == "__main__":
    unittest.main()
