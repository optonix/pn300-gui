import flet as ft


def build_lcd_2x16(line1: str = "A 30.00V  2.300A", line2: str = "B 12.00V  0.500A") -> ft.Container:
    # Exakt auf 16 Zeichen normieren
    text_l1 = line1.ljust(16)[:16]
    text_l2 = line2.ljust(16)[:16]

    return ft.Container(
        width=462,
        height=152,
        bgcolor="#2D3134",
        border_radius=6,
        padding=18,
        shadow=ft.BoxShadow(blur_radius=5, color="#59000000", offset=ft.Offset(0, 2)),
        content=ft.Container(
            width=426,
            height=116,
            border_radius=2,
            padding=ft.padding.symmetric(horizontal=16, vertical=12),
            gradient=ft.RadialGradient(
                center=ft.alignment.center,
                radius=0.85,
                colors=["#8FB11E", "#7A9A18"],
            ),
            content=ft.Column(
                alignment=ft.MainAxisAlignment.CENTER,
                spacing=6,
                controls=[
                    ft.Text(
                        value=text_l1,
                        font_family="Share Tech Mono",
                        size=31,
                        weight=ft.FontWeight.BOLD,
                        color="#1B2606",
                        no_wrap=True,
                    ),
                    ft.Text(
                        value=text_l2,
                        font_family="Share Tech Mono",
                        size=31,
                        weight=ft.FontWeight.BOLD,
                        color="#1B2606",
                        no_wrap=True,
                    ),
                ],
            ),
        ),
    )
