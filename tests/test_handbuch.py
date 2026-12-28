import os
import tempfile
import unittest

from pn300 import protocol
from pn300.device import Device
from pn300.errors import display_lines
from pn300.simulator import ESR_CME, ESR_DDE, ESR_EXE, ESR_OPC, ESR_PON, Simulator


def setUpModule() -> None:
    os.environ["PN300_EEPROM"] = os.path.join(tempfile.mkdtemp(prefix="pn300-eeprom-"), "eeprom.json")


def commands(device: Device) -> list[str]:
    link = device._link
    assert isinstance(link, Simulator)
    return link.sent


def panel_for(device: Device | None = None):
    import flet as ft

    from pn300_gui.panel import PN300Panel

    class Page:
        def update(self) -> None:
            return None

    device = device or Device()
    panel = PN300Panel(Page(), device)  # type: ignore[arg-type]
    panel.step_delay = 0
    panel.build()
    return panel


class SimulatorGaps(unittest.TestCase):
    def test_unknown_command_and_full_buffer(self) -> None:
        sim = Simulator()
        sim.state.remote = True
        self.assertEqual(sim.send("NOPE"), "")
        self.assertEqual(sim.send("ERR?"), "151")
        self.assertTrue(sim.esr & ESR_CME)
        line = "X" * 65
        self.assertEqual(protocol.join_commands(line), line)
        self.assertEqual(sim.send(line), "")
        self.assertEqual(sim.send("ERR?"), "181")

    def test_value_out_of_range_is_not_applied(self) -> None:
        sim = Simulator()
        sim.state.remote = True
        sim.send("VSET 40")
        sim.send("ISET 0")
        self.assertEqual(sim.state.va, 30)
        self.assertEqual(sim.state.ia, 2.3)
        self.assertEqual(sim.send("ERR?"), "134")
        self.assertTrue(sim.esr & ESR_EXE)

    def test_status_bits_and_reset(self) -> None:
        sim = Simulator()
        sim.state.remote = True
        self.assertTrue(sim.esr & ESR_PON)
        sim.send("*ESE 32")
        sim.send("NOPE")
        self.assertTrue(sim.stb & (1 << 5))
        sim.send("*SRE 32")
        self.assertTrue(sim.stb & (1 << 6))
        sim.send("*OPC")
        self.assertTrue(sim.esr & ESR_OPC)
        sim.send("*CLS")
        self.assertEqual(sim.esr, 0)
        self.assertEqual(sim.ese, 0)
        self.assertEqual(sim.sre, 0)
        self.assertEqual(sim.stb, 0)
        sim.ese = 9
        sim.sre = 9
        sim.send("*RST")
        self.assertEqual(sim.ese, 0)
        self.assertEqual(sim.sre, 0)
        self.assertEqual(sim.esr, ESR_PON)
        sim.failed_units.add("CPU")
        self.assertEqual(sim.send("*TST?"), "1")
        sim.failed_units.clear()
        self.assertEqual(sim.send("*TST?"), "0")

    def test_limit_sets_device_error_bit(self) -> None:
        device = Device()
        device.set_output(True)
        device.set_current("A", 0.001)
        link = device._link
        assert isinstance(link, Simulator)
        self.assertTrue(link.esr & ESR_DDE)

    def test_err_keeps_the_code_without_dcl(self) -> None:
        device = Device()
        device.set_local()
        device.set_voltage("A", 12.5)
        sent = commands(device)
        self.assertEqual(sent[-1], "ERR?")
        self.assertNotIn(protocol.DCL, sent)
        self.assertEqual(device.state.error_code, 132)

    def test_load_failed_survives_the_following_poll(self) -> None:
        device = Device()
        device.recall(4)
        self.assertEqual(device.state.error_code, 96)
        self.assertEqual(display_lines(96), ("Error", "Load failed"))


class PanelGaps(unittest.TestCase):
    def test_mode_menu_sets_tracking(self) -> None:
        panel = panel_for()
        panel.on_mode(None)
        self.assertEqual(panel._line1(), "MODE")
        self.assertIn("OPERATION", panel._line2())
        panel.on_enter(None)
        self.assertIn("INDEPEND", panel._line2())
        panel.on_down(None)
        panel.on_enter(None)
        self.assertEqual(panel.state.mode, "TRACK")
        self.assertIsNone(panel.menu.screen)

    def test_syst_is_rs232_without_gpib(self) -> None:
        panel = panel_for()
        panel.on_syst(None)
        self.assertEqual(panel._line1(), "SYSTEM")
        self.assertIn("INTERFACE", panel._line2())
        panel.on_enter(None)
        shown = panel._line1() + panel._line2()
        self.assertIn("RS 232C", shown)
        self.assertNotIn("GPIB", shown)
        panel.on_enter(None)
        panel.on_down(None)
        panel.on_enter(None)
        self.assertEqual(panel.state.baudrate, 1200)
        panel.on_down(None)
        panel.on_enter(None)
        self.assertTrue(panel.state.rtscts)
        self.assertEqual(panel.handshake.value, "RTS/CTS")
        self.assertIsNone(panel.menu.screen)

    def test_memory_asks_before_saving(self) -> None:
        panel = panel_for()
        commands(panel.device).clear()
        panel.on_mem(None)
        self.assertEqual(panel._line1(), "MMEM")
        self.assertIn("STORE", panel._line2())
        panel.on_enter(None)
        panel.on_up(None)
        panel.on_enter(None)
        self.assertEqual(panel._line1(), "Are you sure ?")
        panel.on_esc(None)
        self.assertFalse(any(item.startswith("*SAV") for item in commands(panel.device)))
        panel.on_mem(None)
        panel.on_down(None)
        self.assertIn("LOAD", panel._line2())
        panel.on_up(None)
        panel.on_enter(None)
        panel.on_enter(None)
        panel.on_enter(None)
        self.assertIn("*SAV 1", commands(panel.device))
        self.assertIn(1, panel.state.memories)

    def test_set_and_lim_follow_the_function(self) -> None:
        panel = panel_for()
        panel.device.set_current("A", 0.05)
        panel.device.set_function("CC")
        panel.on_v(None)
        self.assertTrue(panel._line2().startswith("LIM"))
        panel.on_i(None)
        self.assertTrue(panel._line2().startswith("SET"))

    def test_cursor_keys_move_and_direct_mode_writes(self) -> None:
        panel = panel_for()
        panel.device.set_voltage("A", 12.5)
        panel.on_v(None)
        panel.on_right(None)
        self.assertEqual(panel.state.draft, "12.50")
        panel.on_left(None)
        panel.on_up(None)
        self.assertEqual(panel.state.draft, "12.60")
        self.assertEqual(panel.state.va, 12.5)
        panel.on_enter(None)
        self.assertEqual(panel.state.va, 12.6)
        panel.state.adjustment = "DIRECT"
        panel.device.set_output(True)
        panel.on_v(None)
        panel.on_left(None)
        panel.on_up(None)
        self.assertAlmostEqual(panel.state.va, 12.7)
        commands(panel.device).clear()
        panel.on_esc(None)
        self.assertIn("VOUT?", commands(panel.device))
        self.assertIsNone(panel.state.edit)
        self.assertTrue(panel.show_measured)

    def test_power_cycle_and_battery(self) -> None:
        panel = panel_for()
        panel.device.set_voltage("A", 12.5)
        panel.toggle_mains(None)
        self.assertFalse(panel.state.mains)
        self.assertFalse(panel.state.remote)
        self.assertIn("\x01", commands(panel.device))
        panel.toggle_mains(None)
        self.assertTrue(any(line[0] == "Testing: CPU" and "Passed" in line[1] for line in panel.power_log))
        self.assertEqual(panel.state.va, 12.5)
        self.assertFalse(panel.state.output_on)
        self.assertTrue(panel.state.remote)
        self.assertIsNone(panel.banner)

        failed = panel_for()
        link = failed.device._link
        assert isinstance(link, Simulator)
        link.failed_units.add("BATTERY")
        failed.toggle_mains(None)
        failed.toggle_mains(None)
        self.assertEqual(failed.state.va, 0)
        self.assertEqual(failed.state.ia, 0.001)
        self.assertTrue(any("BATTERY" in line[0] and "Error" in line[1] for line in failed.power_log))
        link.state.remote = True
        self.assertEqual(link.send("*TST?"), "1")

        held = panel_for()
        held_link = held.device._link
        assert isinstance(held_link, Simulator)
        held_link.failed_units.add("CPU")
        held.toggle_mains(None)
        held.toggle_mains(None)
        self.assertIsNotNone(held.banner)
        assert held.banner is not None
        self.assertEqual(held.banner[0], "Testing: CPU")
        self.assertIn("Error", held.banner[1])

    def test_leds_source_c_and_display_errors(self) -> None:
        panel = panel_for()
        labels = []

        def walk(control: object) -> None:
            import flet as ft

            if isinstance(control, ft.Text) and control.value == "C":
                labels.append(control.value)
            content = getattr(control, "content", None)
            for child in list(getattr(control, "controls", None) or []):
                walk(child)
            if content is not None and content is not control:
                walk(content)

        walk(panel.build())
        self.assertIn("C", labels)
        panel.state.output_on = False
        panel.state.cont_a = "CV"
        panel.state.cont_b = "CV"
        panel.state.der = 0
        panel.refresh()
        self.assertEqual(panel.leds["cv_a"].bgcolor, "#66E038")
        self.assertEqual(panel.leds["cv_b"].bgcolor, "#66E038")
        self.assertEqual(panel.leds["cc_a"].bgcolor, "#454A4E")
        panel.state.output_on = True
        panel.refresh()
        self.assertEqual(panel.leds["cv_a"].bgcolor, "#66E038")
        self.assertEqual(panel.leds["cc_a"].bgcolor, "#454A4E")
        panel.state.cont_a = "CC"
        panel.refresh()
        self.assertEqual(panel.leds["cc_a"].bgcolor, "#66E038")
        panel.state.der = 0x02
        panel.refresh()
        self.assertEqual(panel.leds["cc_a"].bgcolor, "#E53935")
        panel.state.remote = True
        panel.refresh()
        self.assertEqual(panel.leds["remote"].bgcolor, "#E53935")
        panel.state.protection = "CUT"
        panel.state.error_code = 21
        panel.refresh()
        self.assertEqual(panel._line1(), "Error")
        self.assertIn("Exceeded I limit", panel._line2())
        panel.state.protection = "LIM"
        panel.refresh()
        self.assertNotIn("Exceeded", panel._line2())
        panel.state.error_code = 91
        panel.state.protection = "CUT"
        panel.refresh()
        self.assertEqual(panel._line1(), "Warning")
        self.assertIn("Unit overheated", panel._line2())
        self.assertEqual(panel.protection_button.content.content.value, "CUT-OUT")

    def test_held_key_repeats(self) -> None:
        panel = panel_for()
        calls = []
        button = panel.key_button("▲", lambda _e: calls.append(1), repeat=True)
        button.on_tap_down(None)
        button.on_tap_up(None)
        self.assertEqual(calls, [1])

    def test_voltage_and_output_keys_do_not_repeat(self) -> None:
        import time

        panel = panel_for()
        calls = []
        for label in ("V", "OUT A/B", "ENTER", "LOCAL"):
            button = panel.key_button(label, lambda _e, name=label: calls.append(name))
            button.on_tap_down(None)
        time.sleep(0.55)
        self.assertEqual(calls, ["V", "OUT A/B", "ENTER", "LOCAL"])

    def test_tens_digit_under_10v_and_direct_out_and_idle_arrows(self) -> None:
        panel = panel_for()
        panel.device.set_voltage("A", 5.0)
        panel.on_v(None)
        self.assertEqual(panel.state.draft, "05.00")
        for _ in range(4):
            panel.on_left(None)
        panel.on_up(None)
        self.assertEqual(panel.state.draft, "15.00")
        panel.on_enter(None)
        self.assertEqual(panel.state.va, 15.0)
        panel.state.adjustment = "DIRECT"
        panel.on_out(None)
        self.assertTrue(panel.state.output_on)
        self.assertEqual(panel.state.edit, "V")
        panel.on_esc(None)
        self.assertIsNone(panel.state.edit)
        before_draft = panel.state.draft
        panel.on_up(None)
        self.assertEqual(panel.state.draft, before_draft)

    def test_edit_cursor_blinks(self) -> None:
        panel = panel_for()
        panel.blink_delay = 60
        panel.on_v(None)
        self.assertIn("|", panel._line2())
        self.assertIn("|", panel.lcd_2.value)
        self.assertTrue(any(timer.is_alive() for timer in panel._timers))
        panel.toggle_cursor()
        self.assertNotIn("|", panel._line2())
        self.assertNotIn("|", panel.lcd_2.value)
        panel.toggle_cursor()
        self.assertIn("|", panel.lcd_2.value)

    def test_up_and_down_refresh_the_lcd(self) -> None:
        panel = panel_for()
        panel.blink_delay = 60
        panel.device.set_voltage("A", 5)
        panel.on_v(None)
        for _ in range(4):
            panel.on_left(None)
        panel.lcd_2.value = "stale"
        panel.on_up(None)
        self.assertEqual(panel.state.draft, "15.00")
        self.assertIn("15.00", panel.lcd_2.value)
        panel.lcd_2.value = "stale"
        panel.on_down(None)
        self.assertEqual(panel.state.draft, "05.00")
        self.assertIn("05.00", panel.lcd_2.value)

    def test_mains_off_sends_output_and_gtl_when_local(self) -> None:
        panel = panel_for()
        panel.on_local(None)
        panel.state.output_on = True
        commands(panel.device).clear()
        panel.toggle_mains(None)
        sent = commands(panel.device)
        self.assertIn("OUT_OFF", sent)
        self.assertIn(protocol.GTL, sent)
        self.assertFalse(panel.state.mains)
        self.assertFalse(panel.state.remote)
        self.assertFalse(panel.state.output_on)

    def test_power_on_queries_and_keeps_channel(self) -> None:
        panel = panel_for()
        panel.on_ab(None)
        panel.toggle_mains(None)
        panel.toggle_mains(None)
        self.assertEqual(panel.state.channel, "B")
        self.assertIn("SEL?", commands(panel.device))

        fresh = panel_for()
        fresh.toggle_mains(None)
        link = fresh.device._link
        assert isinstance(link, Simulator)
        original = link.send

        def send(command: str) -> str:
            answer = original(command)
            if command == "SEL?":
                return "SEL_B"
            return answer

        link.send = send  # type: ignore[method-assign]
        commands(fresh.device).clear()
        fresh.toggle_mains(None)
        self.assertIn("SEL?", commands(fresh.device))
        self.assertEqual(fresh.state.channel, "B")
        self.assertTrue(fresh.state.remote)


if __name__ == "__main__":
    unittest.main()
