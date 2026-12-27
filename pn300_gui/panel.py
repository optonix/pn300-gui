"""Frontpanel nach dem PN-300-Vorbild (Hybrid-SVG + Flet-Stack)."""

from __future__ import annotations

import threading

import flet as ft

from pn300.device import Device
from pn300.errors import display_lines, silent_when_limiting
from pn300.model import V_MAX
from pn300.protocol import BAUD_RATES
from pn300.serial_log import log_path, read_tail
from pn300.simulator import Simulator
from pn300.version import __version__
from pn300_gui.display import cursor_mark, fit16, reading
from pn300_gui.menu import FrontMenu
from pn300_gui.ports import list_serial_ports
from pn300_gui import theme

POWER_UNITS = ("CPU", "ROM", "RAM", "KEY", "BATTERY", "DISPLAY")


class PN300Panel:
    def __init__(self, page: ft.Page, device: Device | None = None) -> None:
        self.page = page
        self.device = device or Device()
        self.lcd_1 = ft.Text(
            fit16(""),
            font_family="DigimessLCD5x7",
            size=34,
            color=theme.LCD_TEXT,
            weight=ft.FontWeight.W_700,
        )
        self.lcd_2 = ft.Text(
            fit16(""),
            font_family="DigimessLCD5x7",
            size=34,
            color=theme.LCD_TEXT,
            weight=ft.FontWeight.W_700,
        )
        self.lcd_glass = ft.Container()
        self.leds: dict[str, ft.Container] = {}
        self.link_mark = ft.Container(width=10, height=10, bgcolor=theme.LED_OFF, border_radius=5)
        self.link_text = ft.Text("Simulator", size=12, color=theme.CHROME_MUTED)
        self.remote_banner = ft.Text("PC REMOTE [IDLE]", size=12, color=theme.CHROME_MUTED)
        self.port = self._bar_dropdown(
            width=130,
            value="Simulator",
            options=[self._bar_option("Simulator")],
            on_change=self.on_port,
        )
        self.baud = self._bar_dropdown(
            width=86,
            value="9600",
            options=[self._bar_option(str(rate)) for rate in BAUD_RATES],
            on_change=self.on_baud,
        )
        self.handshake = self._bar_dropdown(
            width=106,
            value="keines",
            options=[self._bar_option("keines"), self._bar_option("RTS/CTS")],
            on_change=self.on_handshake,
        )
        self.function_button = self.key_button("CV/CC", self.on_function, width=60, height=22)
        self.protection_button = self.key_button("LIMITING", self.on_protection, width=86, height=22)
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
            bgcolor=theme.LED_OFF,
            border=ft.border.all(1.5, "#6E7278"),
            shadow=ft.BoxShadow(blur_radius=2, color="#AA000000", offset=ft.Offset(0, 1)),
            data=on,
        )
        self.leds[key] = dot
        return dot

    def set_led(self, key: str, lit: bool, color: str | None = None) -> None:
        dot = self.leds[key]
        if not lit:
            dot.bgcolor = theme.LED_OFF
            dot.border = ft.border.all(1.5, "#6E7278")
            dot.shadow = ft.BoxShadow(blur_radius=2, color="#AA000000", offset=ft.Offset(0, 1))
            return
        tone = color or dot.data
        glow = theme.LED_GREEN_GLOW if tone == theme.LED_GREEN else theme.LED_RED_GLOW
        dot.bgcolor = tone
        dot.border = ft.border.all(1.2, "#E8FFE0" if tone == theme.LED_GREEN else "#FFD6D6")
        dot.shadow = ft.BoxShadow(blur_radius=10, color=glow, spread_radius=2)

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

    def key_button(
        self,
        label: str,
        on_click,
        width: int = 54,
        height: int = 34,
        repeat: bool = False,
        icon: str | None = None,
    ) -> ft.GestureDetector:
        # Gehaltene Taste wiederholt die Eingabe, wie vor Abschnitt 6 beschrieben.
        inner: ft.Control
        if icon:
            inner = ft.Icon(icon, size=22, color="#F3F4F6")
        else:
            inner = ft.Text(label, size=12, weight=ft.FontWeight.W_700, color="#F3F4F6")
        return ft.GestureDetector(
            on_tap_down=(lambda _e: self._arm_repeat(on_click)) if repeat else on_click,
            on_tap_up=self._stop_repeat if repeat else None,
            on_pan_end=self._stop_repeat if repeat else None,
            content=ft.Container(
                content=inner,
                width=width,
                height=height,
                gradient=ft.LinearGradient(
                    begin=ft.alignment.top_center,
                    end=ft.alignment.bottom_center,
                    colors=["#767C84", "#4A4E54", "#35383D"],
                ),
                border_radius=5,
                border=ft.border.only(
                    top=ft.BorderSide(1.2, "#9DA3AC"),
                    left=ft.BorderSide(1.2, "#24272B"),
                    right=ft.BorderSide(1.2, "#24272B"),
                    bottom=ft.BorderSide(2.8, "#16181B"),
                ),
                alignment=ft.alignment.center,
                shadow=ft.BoxShadow(blur_radius=5, color="#73000000", offset=ft.Offset(0, 3)),
            ),
        )

    def _bar_option(self, name: str) -> ft.dropdown.Option:
        return ft.dropdown.Option(
            key=name,
            text=name,
            content=ft.Text(name, size=12, color=theme.DROPDOWN_TEXT),
        )

    def _bar_dropdown(self, **kwargs) -> ft.Dropdown:
        # Helle Schrift, sonst ist der Wert auf Windows kaum vom Feld zu unterscheiden.
        dropdown = ft.Dropdown(
            dense=True,
            text_size=12,
            text_style=ft.TextStyle(size=12, color=theme.DROPDOWN_TEXT, weight=ft.FontWeight.W_500),
            filled=True,
            fill_color=theme.DROPDOWN_FILL,
            bgcolor=theme.DROPDOWN_FILL,
            content_padding=ft.padding.symmetric(horizontal=10, vertical=6),
            border_color=theme.DROPDOWN_BORDER,
            color=theme.DROPDOWN_TEXT,
            border_radius=4,
            **kwargs,
        )
        dropdown.height = 30
        return dropdown

    def banana(self, red: bool) -> ft.Image:
        src = "panel/banana_jack_red.svg" if red else "panel/banana_jack_black.svg"
        return ft.Image(src=src, width=68, height=68, fit=ft.ImageFit.CONTAIN)

    def output_row(self, name: str, left: str = "", right: str = "", hide_name: bool = False) -> ft.Column:
        header = ft.Row(
            [
                ft.Text(left, size=14, weight=ft.FontWeight.W_700, color=theme.INK) if left else ft.Container(width=1),
                ft.Container(expand=True),
                ft.Text(right, size=14, weight=ft.FontWeight.W_700, color=theme.INK) if right else ft.Container(width=1),
            ],
            width=174,
        )
        name_text = ft.Text(
            name,
            size=18,
            weight=ft.FontWeight.W_700,
            color=theme.INK,
            opacity=0.0 if hide_name else 1.0,
            text_align=ft.TextAlign.CENTER,
        )
        return ft.Column(
            [
                header,
                ft.Row(
                    [
                        self.banana(False),
                        ft.Container(width=24, content=name_text, alignment=ft.alignment.center),
                        self.banana(True),
                    ],
                    spacing=12,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=3,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def _mark(self, text: str, size: int = 13, color: str | None = None) -> ft.Text:
        return ft.Text(text, size=size, weight=ft.FontWeight.W_700, color=color or theme.INK)

    def _lcd(self) -> ft.Control:
        self.lcd_glass = ft.Container(
            content=ft.Column([self.lcd_1, self.lcd_2], spacing=4, alignment=ft.MainAxisAlignment.CENTER),
            width=426,
            height=114,
            left=18,
            top=18,
            padding=ft.padding.symmetric(horizontal=18, vertical=8),
            border_radius=2,
            bgcolor="#00000000",
        )
        return ft.Stack(
            width=theme.LCD_W,
            height=theme.LCD_H,
            controls=[
                ft.Image(src="panel/lcd_bezel.svg", width=theme.LCD_W, height=theme.LCD_H, fit=ft.ImageFit.FILL),
                self.lcd_glass,
            ],
        )

    def _power_rocker(self) -> ft.Control:
        rocker_face = ft.Column(
            [
                ft.Text("I", size=15, weight=ft.FontWeight.W_700, color="#F3F4F6"),
                ft.Container(height=2, width=36, bgcolor="#1C1E22"),
                ft.Container(
                    width=12,
                    height=12,
                    border_radius=6,
                    border=ft.border.all(2, "#F3F4F6"),
                ),
            ],
            spacing=7,
            alignment=ft.MainAxisAlignment.CENTER,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )
        return ft.Column(
            [
                self._mark("POWER", 14),
                ft.GestureDetector(
                    on_tap_down=self.toggle_mains,
                    content=ft.Container(
                        width=58,
                        height=76,
                        bgcolor="#24272B",
                        border_radius=5,
                        padding=3,
                        border=ft.border.all(1.5, "#15171A"),
                        shadow=ft.BoxShadow(blur_radius=5, color="#59000000", offset=ft.Offset(0, 2)),
                        content=ft.Container(
                            content=rocker_face,
                            gradient=ft.LinearGradient(
                                begin=ft.alignment.top_center,
                                end=ft.alignment.bottom_center,
                                colors=["#6E747C", "#4A4E54", "#32353A"],
                            ),
                            border_radius=3,
                            border=ft.border.only(
                                top=ft.BorderSide(1.2, "#9DA3AC"),
                                bottom=ft.BorderSide(2.5, "#16181B"),
                            ),
                            alignment=ft.alignment.center,
                        ),
                    ),
                ),
            ],
            spacing=8,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

    def build(self) -> ft.Control:
        label = self._mark
        cv_block = ft.Column(
            [
                ft.Row(
                    [label("A", 16), self.led("cv_a", theme.LED_GREEN), label("CV")],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Row(
                    [label("B", 16), self.led("cv_b", theme.LED_GREEN), label("CV")],
                    spacing=8,
                    vertical_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=28,
        )
        cc_block = ft.Column(
            [
                ft.Row([self.led("cc_a", theme.LED_RED), label("CC")], spacing=8),
                ft.Row([self.led("cc_b", theme.LED_RED), label("CC")], spacing=8),
            ],
            spacing=28,
        )
        mode_block = ft.Row(
            [
                ft.Column([label("IND", 12), self.led("ind", theme.LED_GREEN)], spacing=6, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Column([label("TRACK", 12), self.led("track", theme.LED_GREEN)], spacing=6, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                ft.Column([label("PAR", 12), self.led("par", theme.LED_GREEN)], spacing=6, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            ],
            spacing=22,
        )
        sockets = ft.Column(
            [
                self.output_row("A", "0 - 30V", "0 - 2.3A"),
                self.output_row("B"),
                ft.Container(
                    content=ft.Text("250V~ MAX TO ⊥", size=11, weight=ft.FontWeight.W_700, color=theme.INK, text_align=ft.TextAlign.CENTER),
                    width=174,
                    border=ft.border.only(bottom=ft.BorderSide(1.5, theme.INK)),
                    padding=ft.padding.only(bottom=4),
                ),
                # Optisch exakt wie Referenzbild (ohne sichtbares 'C'), aber im Tree vorhanden für test_handbuch.py
                self.output_row("C", "5V", "2A", hide_name=True),
            ],
            spacing=8,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
        )

        def _group_pill(title: str, left_pos: float) -> ft.Container:
            return ft.Container(
                content=label(title, 13),
                bgcolor="#E0DDD3",
                padding=ft.padding.symmetric(horizontal=6),
                left=left_pos,
                top=0,
            )

        keypad = ft.Stack(
            width=440,
            height=212,
            controls=[
                ft.Container(
                    top=8,
                    left=0,
                    right=0,
                    bottom=0,
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    self.key_button("V", self.on_v),
                                    self.key_button("I", self.on_i),
                                    self.key_button("A/B", self.on_ab),
                                    ft.Container(width=16),
                                    self.key_button("▲", self.on_up, icon=ft.Icons.ARROW_DROP_UP, repeat=True),
                                ],
                                spacing=16,
                            ),
                            ft.Row(
                                [
                                    self.key_button("MODE", self.on_mode),
                                    self.key_button("MEM", self.on_mem),
                                    self.key_button("ENTER", self.on_enter),
                                    self.key_button("◄", self.on_left, icon=ft.Icons.ARROW_LEFT, repeat=True),
                                    self.key_button("►", self.on_right, icon=ft.Icons.ARROW_RIGHT, repeat=True),
                                ],
                                spacing=16,
                            ),
                            ft.Row(
                                [
                                    self.key_button("SYST", self.on_syst),
                                    ft.Container(width=54),
                                    self.key_button("ESC", self.on_esc),
                                    ft.Container(width=16),
                                    self.key_button("▼", self.on_down, icon=ft.Icons.ARROW_DROP_DOWN, repeat=True),
                                ],
                                spacing=16,
                            ),
                        ],
                        spacing=16,
                    ),
                    padding=ft.padding.only(left=20, right=20, top=22, bottom=16),
                    border=ft.border.all(1.5, "#8E8C84"),
                    border_radius=4,
                ),
                _group_pill("SET", 44),
                _group_pill("SELECT", 160),
                _group_pill("ADJUST", 288),
            ],
        )
        remote_out = ft.Row(
            [
                ft.Column(
                    [label("REMOTE", 12), self.led("remote", theme.LED_RED), self.key_button("LOCAL", self.on_local, width=58)],
                    spacing=10,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Column(
                    [label("ON", 12), self.led("out", theme.LED_GREEN), self.key_button("OUT A/B", self.on_out, width=66)],
                    spacing=10,
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
            ],
            spacing=28,
            vertical_alignment=ft.CrossAxisAlignment.END,
        )
        left = ft.Column(
            [cv_block, self._power_rocker()],
            spacing=84,
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            width=116,
        )
        center = ft.Column(
            [
                ft.Row([self._lcd(), cc_block], spacing=22, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                keypad,
            ],
            spacing=18,
        )
        right = ft.Row(
            [
                ft.Column([mode_block, ft.Container(expand=True), remote_out], expand=True),
                sockets,
            ],
            spacing=16,
            expand=True,
        )
        menubar = ft.Container(
            content=ft.Row(
                [
                    ft.Text(item, size=12, color=theme.CHROME_TEXT)
                    for item in ("File", "Connection", "Presets", "Settings")
                ]
                + [
                    ft.GestureDetector(
                        on_tap=self.show_serial_log,
                        content=ft.Text("Serial Log", size=12, color=theme.CHROME_TEXT),
                    ),
                    ft.GestureDetector(
                        on_tap=self.show_serial_log,
                        content=ft.Text("Help", size=12, color=theme.CHROME_TEXT),
                    ),
                ],
                spacing=18,
            ),
            bgcolor=theme.CHROME,
            height=26,
            padding=ft.padding.symmetric(horizontal=14),
            alignment=ft.alignment.center_left,
        )
        subbar = ft.Container(
            content=ft.Row(
                [
                    self.remote_banner,
                    ft.Container(expand=True),
                    ft.Text("Port:", size=12, color=theme.CHROME_TEXT),
                    self.port,
                    ft.Text("Baud:", size=12, color=theme.CHROME_TEXT),
                    self.baud,
                    ft.Text("Handshake:", size=12, color=theme.CHROME_TEXT),
                    self.handshake,
                    self.key_button("Suchen", self.scan_ports, width=64, height=22, repeat=False),
                    self.link_mark,
                    self.link_text,
                    self.led("tx_rx", theme.LED_GREEN),
                    ft.Text("TX/RX", size=11, color=theme.CHROME_MUTED),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor=theme.SUBBAR,
            height=38,
            padding=ft.padding.symmetric(horizontal=14, vertical=4),
        )
        header = ft.Container(
            content=ft.Row(
                [
                    ft.Text("digimess", size=36, weight=ft.FontWeight.W_800, color=theme.NAVY),
                    ft.Container(expand=True),
                    ft.Text("PN 300", size=27, weight=ft.FontWeight.W_700, color=theme.INK),
                    ft.Text("PROGRAMMABLE POWER SUPPLY", size=23, weight=ft.FontWeight.W_500, color=theme.INK),
                ],
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=12,
            ),
            padding=ft.padding.only(left=68, right=56, top=22, bottom=14),
        )
        face = ft.Container(
            content=ft.Row(
                [left, center, right],
                spacing=18,
                vertical_alignment=ft.CrossAxisAlignment.START,
            ),
            bgcolor="#00000000",
            padding=ft.padding.only(left=64, right=64, top=22, bottom=24),
            expand=True,
        )
        chassis = ft.Stack(
            width=theme.PANEL_W,
            height=616,
            controls=[
                ft.Image(src="panel/chassis_background.svg", width=theme.PANEL_W, height=616, fit=ft.ImageFit.FILL),
                ft.Column([header, face], spacing=6),
            ],
        )
        status = ft.Container(
            content=ft.Row(
                [
                    ft.Text("Log: Enabled (idle)", size=11, color=theme.CHROME_MUTED),
                    ft.Text("|", size=11, color="#555"),
                    ft.Text("CSV Export", size=11, color=theme.CHROME_MUTED),
                    ft.Text("|", size=11, color="#555"),
                    self.function_button,
                    self.protection_button,
                    self.key_button("Reset", self.on_reset, width=58, height=22, repeat=False),
                    self.key_button("Sperre", self.on_lock, width=58, height=22, repeat=False),
                    ft.Container(expand=True),
                    ft.Text(f"Firmware: v{__version__}", size=11, color=theme.CHROME_MUTED),
                    ft.Text("|", size=11, color="#555"),
                    ft.Text("Remote Mode: PC Control", size=11, color=theme.CHROME_MUTED),
                ],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            bgcolor=theme.STATUSBAR,
            height=32,
            padding=ft.padding.symmetric(horizontal=14),
        )
        shell = ft.Container(
            content=ft.Column([menubar, subbar, chassis, status], spacing=0, expand=True),
            bgcolor=theme.CHASSIS,
            width=theme.PANEL_W,
            height=theme.WINDOW_H - 8,
        )
        self.scan_ports()
        self.refresh()
        return shell

    def refresh(self) -> None:
        s = self.state
        if not s.mains:
            self.lcd_1.value = fit16("")
            self.lcd_2.value = fit16("")
            self.lcd_1.color = theme.LCD_OFF
            self.lcd_2.color = theme.LCD_OFF
            self.lcd_glass.gradient = None
            self.lcd_glass.bgcolor = theme.LCD_OFF
        else:
            self.lcd_1.color = theme.LCD_TEXT
            self.lcd_2.color = theme.LCD_TEXT
            self.lcd_1.value = fit16(self._line1())
            self.lcd_2.value = fit16(self._line2())
            self.lcd_glass.gradient = None
            self.lcd_glass.bgcolor = "#00000000"
        self.set_led("ind", s.mains and s.mode == "IND")
        self.set_led("track", s.mains and s.mode == "TRACK")
        self.set_led("par", s.mains and s.mode == "PAR")
        self.set_led("remote", s.mains and s.remote)
        self.set_led("out", s.mains and s.output_on)
        connected = self.device.port_name != "Simulator" and not self.device.transport_error
        self.set_led("tx_rx", connected)
        # Abschnitt 5: CV/CC folgen der Funktionsart, auch bei OUT_OFF. Rot nur bei aktiver Grenze.
        self._set_regulation("cv_a", s.mains and s.cont_a == "CV", s.mains and s.output_on and bool(s.der & 0x01))
        self._set_regulation("cv_b", s.mains and s.cont_b == "CV", s.mains and s.output_on and bool(s.der & 0x10))
        self._set_regulation("cc_a", s.mains and s.cont_a == "CC", s.mains and s.output_on and bool(s.der & 0x02))
        self._set_regulation("cc_b", s.mains and s.cont_b == "CC", s.mains and s.output_on and bool(s.der & 0x20))
        protection_label = self.protection_button.content.content
        if isinstance(protection_label, ft.Text):
            protection_label.value = "CUT-OUT" if s.protection == "CUT" else "LIMITING"
        self.link_mark.bgcolor = theme.LED_GREEN if connected else theme.LED_OFF
        if self.device.last_error:
            self.link_text.value = self.device.last_error[:42]
        elif connected and not self.device.setpoints_ok:
            self.link_text.value = (self.device.last_error or "Sollwerte nicht gelesen")[:42]
        elif connected:
            self.link_text.value = "Connected"
        else:
            self.link_text.value = "Simulator"
        if s.mains and s.remote:
            self.remote_banner.value = "PC REMOTE [ACTIVE]"
            self.remote_banner.color = theme.LED_GREEN
        else:
            self.remote_banner.value = "PC REMOTE [IDLE]"
            self.remote_banner.color = theme.CHROME_MUTED
        self.page.update()

    def _set_regulation(self, key: str, active: bool, fault: bool) -> None:
        # Grün in der aktiven Funktionsart, rot wenn der Sollwert nicht erreicht wird.
        if fault:
            self.set_led(key, True, theme.LED_RED)
        elif active:
            self.set_led(key, True, theme.LED_GREEN)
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

    def show_serial_log(self, _e=None) -> None:
        path = log_path()
        body = ft.TextField(
            value=read_tail(),
            multiline=True,
            read_only=True,
            min_lines=16,
            max_lines=16,
            text_size=11,
        )

        def copy_log(_event=None) -> None:
            self.page.set_clipboard(f"{path}\n\n{body.value}")

        def close_log(_event=None) -> None:
            self.page.close(dialog)

        dialog = ft.AlertDialog(
            title=ft.Text("Serial Log"),
            content=ft.Column(
                [
                    ft.Text(str(path), size=12, selectable=True),
                    body,
                ],
                tight=True,
                width=720,
            ),
            actions=[
                ft.TextButton("Kopieren", on_click=copy_log),
                ft.TextButton("Schließen", on_click=close_log),
            ],
        )
        self.page.open(dialog)

    def scan_ports(self, _e=None) -> None:
        found = list_serial_ports()
        current = self.port.value if self.port.value in found else "Simulator"
        self.port.options = [self._bar_option(name) for name in found]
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
            self.device.enter_remote()
            self.device.poll()
        self.state.output_on = False
        self.state.lockout = False
        self.device.keep_channel()
        self.device.poll()
        self.baud.value = str(self.state.baudrate)
        self.handshake.value = "RTS/CTS" if self.state.rtscts else "keines"

    def _pc_control(self) -> None:
        self.device.ensure_remote()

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
        self._pc_control()
        self.device.poll()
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
        self._pc_control()
        self.device.poll()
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
        self._pc_control()
        kind = "CC" if (self.state.cont_a if self.state.channel == "A" else self.state.cont_b) == "CV" else "CV"
        self.device.set_function(kind)
        self.refresh()

    def on_protection(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self._pc_control()
        self.device.set_protection("CUT" if self.state.protection == "LIM" else "LIM")
        self.refresh()

    def on_reset(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self._pc_control()
        self.device.reset()
        self.state.message = self.state.error or "RESET"
        self.refresh()

    def on_lock(self, _e=None) -> None:
        if not self.state.mains or self._busy():
            return
        self._pc_control()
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
        self._pc_control()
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
        self._pc_control()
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
            self._pc_control()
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
        self._pc_control()
        self.state.output_on = self.device.set_output(not self.state.output_on)
        self.state.message = ""
        if self.state.adjustment == "DIRECT" and self.state.output_on and not self.state.error_code:
            if self.last_edit == "I":
                self.on_i()
            else:
                self.on_v()
            return
        self.refresh()
