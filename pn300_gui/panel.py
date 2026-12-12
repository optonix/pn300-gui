"""Frontpanel nach dem PN-300-Vorbild."""

from __future__ import annotations

import threading

import flet as ft

from pn300.device import Device
from pn300.errors import display_lines, silent_when_limiting
from pn300.model import V_MAX
from pn300.protocol import BAUD_RATES
from pn300.simulator import Simulator
from pn300_gui.display import cursor_mark, fit16, reading
from pn300_gui.menu import FrontMenu
from pn300_gui.ports import list_serial_ports

POWER_UNITS = ("CPU", "ROM", "RAM", "KEY", "BATTERY", "DISPLAY")

FACE = "#eceae4"
INK = "#1c2430"
BLUE = "#1e3a8a"
KEY = "#d7d7d7"
KEY_INK = "#2a2a2a"
SIGN_W = 22
JACK_W = 78
NAME_W = 28
SOCKET_GAP = 6
SOCKET_W = SIGN_W + JACK_W + NAME_W + JACK_W + SIGN_W + 4 * SOCKET_GAP


class PN300Panel:
    def __init__(self, page: ft.Page, device: Device | None = None) -> None:
        self.page = page
        self.device = device or Device()
        self.lcd_1 = ft.Text(fit16(""), font_family="Consolas", size=26, color="#1a1a1a", weight=ft.FontWeight.W_700)
        self.lcd_2 = ft.Text(fit16(""), font_family="Consolas", size=26, color="#1a1a1a", weight=ft.FontWeight.W_700)
        self.leds: dict[str, ft.Container] = {}
        self.link_mark = ft.Container(width=14, height=14, bgcolor="#9aa09a", border_radius=2)
        self.link_text = ft.Text("Nicht verbunden", size=13, color="#333")
        self.port = ft.Dropdown(
            width=130,
            value="Simulator",
            options=[ft.dropdown.Option("Simulator")],
            text_size=13,
            content_padding=6,
            on_change=self.on_port,
        )
        self.baud = ft.Dropdown(
            width=90,
            value="9600",
            options=[ft.dropdown.Option(str(rate)) for rate in BAUD_RATES],
            text_size=13,
            content_padding=6,
            on_change=self.on_baud,
        )
        self.handshake = ft.Dropdown(
            width=110,
            value="keines",
            options=[ft.dropdown.Option("keines"), ft.dropdown.Option("RTS/CTS")],
            text_size=13,
            content_padding=6,
            on_change=self.on_handshake,
        )
        self.function_button = self.key_button("CV/CC", self.on_function, width=64)
        self.protection_button = self.key_button("LIMITING", self.on_protection, width=96)
        self.menu = FrontMenu()
        self.banner: tuple[str, str] | None = None
        self.power_log: list[tuple[str, str]] = []
        self.show_measured = False
        self.last_edit = "V"
        self.cursor = 0
        self.step_delay = 0.35
        self.blink_delay = 0.5
        self._cursor_shown = True
        self._repeat_token = 0
        self._power_token = 0
        self._cursor_token = 0
        self._timers: list[threading.Timer] = []
        self._retained: dict | None = None

    @property
    def state(self):
        return self.device.state

    def led(self, key: str, on: str) -> ft.Container:
        dot = ft.Container(
            width=14,
            height=14,
            border_radius=7,
            bgcolor="#8d8d8d",
            border=ft.border.all(1, "#6a6a6a"),
            data=on,
        )
        self.leds[key] = dot
        return dot

    def set_led(self, key: str, lit: bool, color: str | None = None) -> None:
        dot = self.leds[key]
        if not lit:
            dot.bgcolor = "#8d8d8d"
            return
        dot.bgcolor = color or dot.data

    def _later(self, action, delay: float) -> None:
        if delay <= 0:
            action()
            return
        timer = threading.Timer(delay, action)
        timer.daemon = True
        self._timers.append(timer)
        timer.start()

    def _arm_repeat(self, action) -> None:
        self._repeat_token += 1
        token = self._repeat_token

        def tick() -> None:
            if token != self._repeat_token:
                return
            action(None)
            self._later(tick, 0.12)

        action(None)
        self._later(tick, 0.45)

    def _stop_repeat(self, _e=None) -> None:
        self._repeat_token += 1

    def key_button(self, label: str, on_click, width: int = 58, height: int = 32, repeat: bool = True) -> ft.GestureDetector:
        # Gehaltene Taste wiederholt die Eingabe, wie vor Abschnitt 6 beschrieben.
        return ft.GestureDetector(
            on_tap_down=(lambda _e: self._arm_repeat(on_click)) if repeat else on_click,
            on_tap_up=self._stop_repeat if repeat else None,
            on_pan_end=self._stop_repeat if repeat else None,
            content=ft.Container(
                content=ft.Text(label, size=12, weight=ft.FontWeight.W_600, color=KEY_INK),
                width=width,
                height=height,
                bgcolor=KEY,
                border_radius=3,
                border=ft.border.all(1, "#9a9a9a"),
                alignment=ft.alignment.center,
            ),
        )

    def group(self, title: str, body: ft.Control, width: int) -> ft.Container:
        return ft.Container(
            content=ft.Column(
                [
                    ft.Text(title, size=12, color="#4a4a4a", weight=ft.FontWeight.W_600),
                    body,
                ],
                spacing=8,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            width=width,
            padding=ft.padding.only(left=8, right=8, top=6, bottom=10),
            border=ft.border.all(1, "#b7b7b7"),
            border_radius=4,
            bgcolor="#f4f3ef",
        )

    def banana(self, red: bool) -> ft.Container:
        return ft.Container(
            width=36,
            height=36,
            border_radius=18,
            bgcolor="#d32f2f" if red else "#2b2b2b",
            border=ft.border.all(4, "#9a1c1c" if red else "#111"),
            alignment=ft.alignment.center,
            content=ft.Container(width=10, height=10, border_radius=5, bgcolor="#111"),
        )

    def _fixed(self, control: ft.Control, width: int) -> ft.Column:
        return ft.Column(
            [control],
            width=width,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def output_row(self, name: str, left: str = "", right: str = "") -> ft.Row:
        def jack(caption: str, red: bool) -> ft.Column:
            controls: list[ft.Control] = []
            if caption:
                controls.append(ft.Text(caption, size=12, color="#333333"))
            controls.append(self.banana(red))
            return ft.Column(
                controls,
                width=JACK_W,
                spacing=2,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            )

        return ft.Row(
            [
                self._fixed(ft.Text("–", size=14, color="#444444"), SIGN_W),
                jack(left, False),
                self._fixed(ft.Text(name, size=14, weight=ft.FontWeight.W_700, color=INK), NAME_W),
                jack(right, True),
                self._fixed(ft.Text("+", size=14, color="#444444"), SIGN_W),
            ],
            spacing=SOCKET_GAP,
            vertical_alignment=ft.CrossAxisAlignment.END,
        )

    def build(self) -> ft.Control:
        cv_block = ft.Column(
            [
                ft.Row(
                    [ft.Text("A", size=16, weight=ft.FontWeight.W_700), self.led("cv_a", "#43c45a"), ft.Text("CV", size=13)],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(height=1, bgcolor="#c8c8c8", width=78),
                ft.Row(
                    [ft.Text("B", size=16, weight=ft.FontWeight.W_700), self.led("cv_b", "#43c45a"), ft.Text("CV", size=13)],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=8,
        )
        lcd = ft.Container(
            content=ft.Column([self.lcd_1, self.lcd_2], spacing=2),
            width=340,
            height=92,
            bgcolor="#b6e24a",
            border_radius=2,
            padding=ft.padding.symmetric(horizontal=12, vertical=8),
            border=ft.border.all(1, "#7a9a30"),
        )
        cc_block = ft.Column(
            [
                ft.Row([ft.Text("CC", size=12), self.led("cc_a", "#e23b3b")], spacing=6),
                ft.Container(height=1, bgcolor="#c8c8c8", width=52),
                ft.Row([ft.Text("CC", size=12), self.led("cc_b", "#e23b3b")], spacing=6),
            ],
            spacing=8,
        )
        mode_block = ft.Column(
            [
                ft.Row(
                    [
                        ft.Text("IND", size=12, width=42, text_align=ft.TextAlign.CENTER),
                        ft.Text("TRACK", size=12, width=52, text_align=ft.TextAlign.CENTER),
                        ft.Text("PAR", size=12, width=42, text_align=ft.TextAlign.CENTER),
                    ],
                    spacing=6,
                ),
                ft.Row(
                    [
                        ft.Container(self.led("ind", "#43c45a"), width=42, alignment=ft.alignment.center),
                        ft.Container(self.led("track", "#43c45a"), width=52, alignment=ft.alignment.center),
                        ft.Container(self.led("par", "#43c45a"), width=42, alignment=ft.alignment.center),
                    ],
                    spacing=6,
                ),
            ],
            spacing=6,
        )
        sockets = ft.Column(
            [
                self.output_row("A", "0 – 30V", "0 – 2.3A"),
                self.output_row("B"),
                ft.Column(
                    [ft.Text("250Vmax   MAX TO ⊥", size=10, color="#555555")],
                    width=SOCKET_W,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                self.output_row("C", "5V", "2A"),
            ],
            spacing=6,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        power = ft.Column(
            [
                ft.Text("I  O", size=11, color="#666"),
                self.key_button("", self.toggle_mains, width=36, height=28, repeat=False),
            ],
            spacing=2,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        set_keys = self.group(
            "SET",
            ft.Column(
                [
                    ft.Row([self.key_button("V", self.on_v), self.key_button("I", self.on_i)], spacing=6),
                    ft.Row([self.key_button("MODE", self.on_mode), self.key_button("MEM", self.on_mem)], spacing=6),
                    ft.Row([self.key_button("SYST", self.on_syst)], spacing=6),
                ],
                spacing=6,
            ),
            150,
        )
        select_keys = self.group(
            "SELECT",
            ft.Column(
                [
                    self.key_button("A/B", self.on_ab, width=64),
                    self.key_button("ENTER", self.on_enter, width=64),
                    self.key_button("ESC", self.on_esc, width=64),
                ],
                spacing=6,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            96,
        )
        adjust_keys = self.group(
            "ADJUST",
            ft.Column(
                [
                    self.key_button("▲", self.on_up, width=40),
                    ft.Row(
                        [
                            self.key_button("◄", self.on_left, width=40),
                            self.key_button("►", self.on_right, width=40),
                        ],
                        spacing=6,
                    ),
                    self.key_button("▼", self.on_down, width=40),
                ],
                spacing=6,
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            120,
        )
        remote_block = ft.Column(
            [
                ft.Text("REMOTE", size=11, color="#555"),
                self.led("remote", "#e23b3b"),
                self.key_button("LOCAL", self.on_local, width=72),
            ],
            spacing=6,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        out_block = ft.Column(
            [
                ft.Text("ON", size=11, color="#555"),
                self.led("out", "#43c45a"),
                self.key_button("OUT A/B", self.on_out, width=78),
            ],
            spacing=6,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        header = ft.Container(
            content=ft.Row(
                [
                    ft.Text("Digimess", size=22, weight=ft.FontWeight.W_700, color=BLUE),
                    ft.Container(expand=True),
                    ft.Text("PN 300", size=20, weight=ft.FontWeight.W_700, color=BLUE),
                    ft.Text("PROGRAMMABLE POWER SUPPLY", size=16, color=BLUE),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=10,
            ),
            padding=ft.padding.only(left=16, right=16, top=10, bottom=6),
        )
        face = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [cv_block, lcd, cc_block, mode_block, ft.Container(expand=True), sockets],
                        spacing=16,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Container(height=8),
                    ft.Row(
                        [power, set_keys, select_keys, adjust_keys, ft.Container(expand=True), remote_block, out_block],
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.END,
                    ),
                ],
                spacing=8,
            ),
            bgcolor=FACE,
            padding=ft.padding.only(left=16, right=16, top=8, bottom=14),
            border=ft.border.all(1, "#cfcfcf"),
            border_radius=6,
            margin=ft.margin.symmetric(horizontal=10),
        )
        status = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Text("Port:", size=13, color="#222"),
                            self.port,
                            ft.Text("Baud:", size=13, color="#222"),
                            self.baud,
                            ft.Text("Handshake:", size=13, color="#222"),
                            self.handshake,
                            self.key_button("Suchen", self.scan_ports, width=72),
                            self.link_mark,
                            self.link_text,
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                    ft.Row(
                        [
                            self.function_button,
                            self.protection_button,
                            self.key_button("Reset", self.on_reset, width=72),
                            self.key_button("Sperre", self.on_lock, width=72),
                        ],
                        spacing=8,
                        vertical_alignment=ft.CrossAxisAlignment.CENTER,
                    ),
                ],
                spacing=6,
            ),
            bgcolor="#ffffff",
            padding=ft.padding.symmetric(horizontal=10, vertical=6),
            border=ft.border.only(top=ft.BorderSide(1, "#d0d0d0")),
        )
        shell = ft.Container(
            content=ft.Column([header, face, status], spacing=0),
            bgcolor="#f3f1ec",
            border_radius=8,
            border=ft.border.all(1, "#d5d2cb"),
            width=1080,
        )
        self.scan_ports()
        self.refresh()
        return shell

    def refresh(self) -> None:
        s = self.state
        if not s.mains:
            self.lcd_1.value = fit16("")
            self.lcd_2.value = fit16("")
            self.lcd_1.color = "#7ea33a"
            self.lcd_2.color = "#7ea33a"
        else:
            self.lcd_1.color = "#1a1a1a"
            self.lcd_2.color = "#1a1a1a"
            self.lcd_1.value = fit16(self._line1())
            self.lcd_2.value = fit16(self._line2())
        self.set_led("ind", s.mains and s.mode == "IND")
        self.set_led("track", s.mains and s.mode == "TRACK")
        self.set_led("par", s.mains and s.mode == "PAR")
        self.set_led("remote", s.mains and s.remote)
        self.set_led("out", s.mains and s.output_on)
        self._set_regulation("cv_a", s.mains and s.output_on and s.cont_a == "CV", s.mains and bool(s.der & 0x01))
        self._set_regulation("cv_b", s.mains and s.output_on and s.cont_b == "CV", s.mains and bool(s.der & 0x10))
        self._set_regulation("cc_a", s.mains and s.output_on and s.cont_a == "CC", s.mains and bool(s.der & 0x02))
        self._set_regulation("cc_b", s.mains and s.output_on and s.cont_b == "CC", s.mains and bool(s.der & 0x20))
        protection_label = self.protection_button.content.content
        if isinstance(protection_label, ft.Text):
            protection_label.value = "CUT-OUT" if s.protection == "CUT" else "LIMITING"
        connected = self.device.port_name != "Simulator" and not self.device.transport_error
        self.link_mark.bgcolor = "#3cba54" if connected else "#9aa09a"
        if self.device.last_error:
            self.link_text.value = self.device.last_error[:42]
        elif connected:
            self.link_text.value = "Connected"
        else:
            self.link_text.value = "Simulator"
        self.page.update()

    def _set_regulation(self, key: str, active: bool, fault: bool) -> None:
        # Grün in der aktiven Funktionsart, rot wenn der Sollwert nicht erreicht wird.
        if fault:
            self.set_led(key, True, "#e23b3b")
        elif active:
            self.set_led(key, True, "#43c45a")
        else:
            self.set_led(key, False)

    def _line1(self) -> str:
        return self._lines()[0]

    def _line2(self) -> str:
        return self._lines()[1]

    def _lines(self) -> tuple[str, str]:
        s = self.state
        if self.banner:
            return self.banner
        menu = self.menu.lines(s)
        if menu:
            return menu
        if s.edit == "V":
            return f"VOLTAGE_{s.channel}", self._edit_line()
        if s.edit == "I":
            return f"CURRENT_{s.channel}", self._edit_line()
        if s.message:
            return s.message, ""
        shown = self._error_lines()
        if shown:
            return shown
        measured = self.show_measured or s.output_on
        if measured:
            return reading(s.measured_va, s.measured_ia), reading(s.measured_vb, s.measured_ib)
        return reading(s.va, s.ia), reading(s.vb, s.ib)

    def _edit_line(self) -> str:
        s = self.state
        cont = s.cont_a if s.channel == "A" else s.cont_b
        if s.edit == "V":
            label = "SET" if cont == "CV" else "LIM"
        else:
            label = "SET" if cont == "CC" else "LIM"
        shown = cursor_mark(s.draft, self.cursor) if self._cursor_shown else s.draft
        return f"{label} :[{shown}]"

    def _error_lines(self) -> tuple[str, str] | None:
        s = self.state
        if silent_when_limiting(s.error_code, s.protection):
            return None
        return display_lines(s.error_code)

    def _busy(self) -> bool:
        return self.banner is not None

    def scan_ports(self, _e=None) -> None:
        found = list_serial_ports()
        current = self.port.value if self.port.value in found else "Simulator"
        self.port.options = [ft.dropdown.Option(name) for name in found]
        self.port.value = current
        if _e is not None:
            self.refresh()

    def on_port(self, e) -> None:
        self.device.use_port(e.control.value)
        self.port.value = self.device.port_name
        self.state.message = ""
        self.refresh()

    def toggle_mains(self, _e=None) -> None:
        if self.state.mains:
            self._power_off()
        else:
            self._power_on()
        self.refresh()

    def _snapshot(self) -> dict:
        state = self.state
        link = self.device._link
        return {
            "va": state.va,
            "ia": state.ia,
            "vb": state.vb,
            "ib": state.ib,
            "mode": state.mode,
            "cont_a": state.cont_a,
            "cont_b": state.cont_b,
            "protection": state.protection,
            "adjustment": state.adjustment,
            "baudrate": state.baudrate,
            "rtscts": state.rtscts,
            "channel": state.channel,
            "asked_a": link.asked_cc_a if isinstance(link, Simulator) else state.cont_a == "CC",
            "asked_b": link.asked_cc_b if isinstance(link, Simulator) else state.cont_b == "CC",
        }

    def _power_off(self) -> None:
        self._power_token += 1
        self._cursor_token += 1
        self._stop_repeat()
        self._retained = self._snapshot()
        self.banner = None
        self.menu.close()
        self.state.edit = None
        self.state.message = ""
        self.show_measured = False
        self.device.set_output(False)
        self.device.set_local()
        self.state.mains = False
        self.state.output_on = False
        self.state.remote = False
        self.state.lockout = False
        self.state.error = ""
        self.state.error_code = 0
        self.device.last_error = ""

    def _failed_units(self) -> set[str]:
        link = self.device._link
        if isinstance(link, Simulator):
            return set(link.failed_units)
        return set()

    def _power_on(self) -> None:
        self._power_token += 1
        token = self._power_token
        self.state.mains = True
        self.power_log = []
        self._power_step(0, token)

    def _power_step(self, index: int, token: int) -> None:
        if token != self._power_token or not self.state.mains:
            return
        failed = self._failed_units()
        if index >= len(POWER_UNITS):
            self.banner = None
            self._finish_power_on("BATTERY" in failed)
            self.refresh()
            return
        unit = POWER_UNITS[index]
        bad = unit in failed
        lines = (f"Testing: {unit}", "........Error" if bad else ".......Passed")
        self.power_log.append(lines)
        self.banner = lines
        self.refresh()
        if bad and unit != "BATTERY":
            return
        self._later(lambda: self._power_step(index + 1, token), self.step_delay)

    def _finish_power_on(self, battery_failed: bool) -> None:
        link = self.device._link
        if isinstance(link, Simulator):
            link.power_up(self._retained, battery_failed)
        else:
            self.device.poll()
        self.state.output_on = False
        self.state.remote = False
        self.state.lockout = False
        self.device.keep_channel()
        self.baud.value = str(self.state.baudrate)
        self.handshake.value = "RTS/CTS" if self.state.rtscts else "keines"

    def _home(self) -> None:
        self.menu.close()
        self.state.edit = None
        self.state.message = ""
        self.show_measured = False

    def on_v(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.menu.close()
        self.state.message = ""
        self.show_measured = False
        self.state.edit = "V"
        self.last_edit = "V"
        self.state.draft = f"{self.state.selected_v():05.2f}"
        self.cursor = self._last_digit()
        self._start_cursor_blink()
        self.refresh()

    def on_i(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.menu.close()
        self.state.message = ""
        self.show_measured = False
        self.state.edit = "I"
        self.last_edit = "I"
        self.state.draft = f"{self.state.selected_i():05.3f}"
        self.cursor = self._last_digit()
        self._start_cursor_blink()
        self.refresh()

    def on_mode(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.state.edit = None
        self.state.message = ""
        self.show_measured = False
        self.menu.open_mode()
        self.refresh()

    def on_mem(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.state.edit = None
        self.state.message = ""
        self.show_measured = False
        self.menu.open_mem()
        self.refresh()

    def on_syst(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.scan_ports()
        self.state.edit = None
        self.state.message = ""
        self.show_measured = False
        self.menu.open_syst()
        self.refresh()

    def on_baud(self, e) -> None:
        self.device.use_port(self.device.port_name, baudrate=int(e.control.value), rtscts=self.state.rtscts)
        self.refresh()

    def on_handshake(self, e) -> None:
        self.device.use_port(self.device.port_name, rtscts=e.control.value == "RTS/CTS")
        self.refresh()

    def on_function(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        kind = "CC" if (self.state.cont_a if self.state.channel == "A" else self.state.cont_b) == "CV" else "CV"
        self.device.set_function(kind)
        self.refresh()

    def on_protection(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.device.set_protection("CUT" if self.state.protection == "LIM" else "LIM")
        self.refresh()

    def on_reset(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.device.reset()
        self.state.message = self.state.error or "RESET"
        self.refresh()

    def on_lock(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.device.lock_local()
        self.refresh()

    def on_ab(self, _e=None) -> None:
        s = self.state
        if not s.mains or s.mode == "PAR" or self._busy():
            return
        s.channel = "B" if s.channel == "A" else "A"
        s.message = ""
        if s.edit == "V":
            s.draft = f"{s.selected_v():05.2f}"
            self.cursor = self._last_digit()
        elif s.edit == "I":
            s.draft = f"{s.selected_i():05.3f}"
            self.cursor = self._last_digit()
        self.refresh()

    def on_enter(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        if self.menu.screen:
            action = self.menu.enter(self.state)
            self._apply_menu(action)
            self.refresh()
            return
        if self.state.edit is None:
            return
        self._commit_draft()
        if self.state.edit is not None:
            self.state.edit = None
            self.state.message = ""
        self.refresh()

    def _apply_menu(self, action: str | None) -> None:
        if not action:
            return
        kind, _, value = action.partition(":")
        if kind == "mode":
            self.device.set_mode(value)
        elif kind == "cont":
            self.device.set_function(value)
        elif kind == "adj":
            self.state.adjustment = value
        elif kind == "prot":
            self.device.set_protection(value)
        elif kind == "baud":
            self.baud.value = value
            self.on_baud(type("E", (), {"control": self.baud})())
        elif kind == "hs":
            self.handshake.value = "RTS/CTS" if value == "1" else "keines"
            self.on_handshake(type("E", (), {"control": self.handshake})())
        elif kind == "save":
            self.state.mem_slot = int(value)
            self.device.save(int(value))
        elif kind == "load":
            self.state.mem_slot = int(value)
            self.device.recall(int(value))
            if self.state.error_code == 96:
                self.state.message = ""

    def _commit_draft(self) -> None:
        s = self.state
        try:
            value = float(s.draft)
        except ValueError:
            s.message = "EINGABE FEHLER"
            s.edit = None
            return
        if s.edit == "V":
            value = min(max(value, 0.0), V_MAX)
            self.device.set_voltage(s.channel, value)
            s.draft = f"{s.selected_v():05.2f}"
        elif s.edit == "I":
            value = min(max(value, s.i_floor()), s.i_limit())
            self.device.set_current(s.channel, value)
            s.draft = f"{s.selected_i():05.3f}"

    def on_esc(self, _e=None) -> None:
        if not self.state.mains:
            return
        if self.menu.screen:
            self.menu.close()
            self.refresh()
            return
        if self.state.adjustment == "DIRECT":
            self.device.poll()
            self.state.edit = None
            self.state.message = ""
            self.show_measured = True
            self.refresh()
            return
        self.state.edit = None
        self.state.message = ""
        self.show_measured = False
        self.refresh()

    def _digits(self) -> list[int]:
        return [index for index, char in enumerate(self.state.draft) if char.isdigit()]

    def _last_digit(self) -> int:
        places = self._digits()
        return places[-1] if places else 0

    def _start_cursor_blink(self) -> None:
        # Abschnitt 6.4.1: der Strich blinkt an der Eingabestelle.
        self._cursor_token += 1
        token = self._cursor_token
        self._cursor_shown = True
        if self.blink_delay <= 0:
            return

        def tick() -> None:
            if token != self._cursor_token or self.state.edit is None or not self.state.mains:
                return
            self.toggle_cursor()
            self._later(tick, self.blink_delay)

        self._later(tick, self.blink_delay)

    def toggle_cursor(self) -> None:
        if self.state.edit is None or not self.state.mains:
            return
        self._cursor_shown = not self._cursor_shown
        self.refresh()

    def _move_cursor(self, delta: int) -> None:
        places = self._digits()
        if not places:
            return
        if self.cursor not in places:
            self.cursor = min(places, key=lambda place: abs(place - self.cursor))
        index = places.index(self.cursor) + delta
        index = max(0, min(len(places) - 1, index))
        self.cursor = places[index]

    def _bump_digit(self, delta: int) -> None:
        s = self.state
        places = self._digits()
        if not places:
            return
        if self.cursor not in places:
            self.cursor = places[-1]
        dot = s.draft.find(".")
        if dot >= 0 and self.cursor > dot:
            weight = 10 ** (dot - self.cursor)
        elif dot >= 0:
            weight = 10 ** (dot - self.cursor - 1)
        else:
            weight = 10 ** (len(s.draft) - self.cursor - 1)
        try:
            value = float(s.draft)
        except ValueError:
            value = 0.0
        if s.edit == "V":
            value = min(max(value + delta * weight, 0.0), V_MAX)
            s.draft = f"{value:05.2f}"
        else:
            value = min(max(value + delta * weight, s.i_floor()), s.i_limit())
            s.draft = f"{value:05.3f}"
        prefer = self.cursor
        if prefer not in self._digits() and self._digits():
            self.cursor = min(self._digits(), key=lambda place: abs(place - prefer))
        if s.adjustment == "DIRECT":
            self._commit_draft()

    def on_up(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        if self.menu.screen:
            self.menu.up(self.state)
            self.refresh()
            return
        if self.state.edit is None:
            return
        self._bump_digit(1)
        self.refresh()

    def on_down(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        if self.menu.screen:
            self.menu.down(self.state)
            self.refresh()
            return
        if self.state.edit is None:
            return
        self._bump_digit(-1)
        self.refresh()

    def on_left(self, _e=None) -> None:
        if not self.state.mains or self._busy() or self.state.edit is None:
            return
        self._move_cursor(-1)
        self.refresh()

    def on_right(self, _e=None) -> None:
        if not self.state.mains or self._busy() or self.state.edit is None:
            return
        self._move_cursor(1)
        self.refresh()

    def on_local(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.device.set_local()
        self.refresh()

    def on_out(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self.state.output_on = self.device.set_output(not self.state.output_on)
        self.state.message = ""
        if self.state.adjustment == "DIRECT" and self.state.output_on and not self.state.error_code:
            if self.last_edit == "I":
                self.on_i()
            else:
                self.on_v()
            return
        self.refresh()
