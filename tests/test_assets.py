import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pn300_gui.assets import REQUIRED_ASSETS, asset_path, assets_dir


class AssetPaths(unittest.TestCase):
    def test_dev_assets_exist(self) -> None:
        root = assets_dir()
        self.assertTrue(root.is_dir(), root)
        for relative in REQUIRED_ASSETS:
            self.assertTrue(asset_path(relative).is_file(), relative)

    def test_frozen_meipass_asset_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="pn300-mei-") as folder:
            frozen_root = Path(folder)
            target = frozen_root / "assets" / "fonts"
            target.mkdir(parents=True)
            (target / "DigimessLCD5x7.ttf").write_bytes(b"font")
            with patch.object(sys, "_MEIPASS", str(frozen_root), create=True):
                self.assertEqual(assets_dir(), frozen_root / "assets")
                self.assertEqual(
                    asset_path("fonts/DigimessLCD5x7.ttf"),
                    frozen_root / "assets" / "fonts" / "DigimessLCD5x7.ttf",
                )
                self.assertTrue(asset_path("fonts/DigimessLCD5x7.ttf").is_file())


class PackedAssetCheck(unittest.TestCase):
    def test_checker_finds_loose_dist_files(self) -> None:
        from scripts.check_packaged_assets import missing_assets

        with tempfile.TemporaryDirectory(prefix="pn300-dist-") as folder:
            dist = Path(folder)
            for relative in REQUIRED_ASSETS:
                path = dist / "assets" / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"x")
            self.assertEqual(missing_assets(dist), [])
            (dist / "assets" / "fonts" / "DigimessLCD5x7.ttf").unlink()
            self.assertEqual(missing_assets(dist), ["fonts/DigimessLCD5x7.ttf"])


class TopBarLayout(unittest.TestCase):
    def test_dropdowns_fit_in_the_subbar(self) -> None:
        import flet as ft

        from pn300.device import Device
        from pn300_gui.panel import PN300Panel

        class Page:
            def update(self) -> None:
                return None

        panel = PN300Panel(Page(), Device())  # type: ignore[arg-type]
        shell = panel.build()
        self.assertEqual(panel.port.height, 30)
        self.assertEqual(panel.baud.height, 30)
        self.assertEqual(panel.handshake.height, 30)
        self.assertEqual(panel.port.color, "#F4F6F8")
        self.assertEqual(panel.baud.color, "#F4F6F8")
        self.assertEqual(panel.handshake.color, "#F4F6F8")
        self.assertEqual(panel.port.text_style.color, "#F4F6F8")
        subbars = [
            control
            for control in _flat(shell)
            if isinstance(control, ft.Container) and control.height == 38
        ]
        self.assertTrue(subbars)
        self.assertLessEqual(panel.port.height, 38)
        self.assertLessEqual(panel.baud.height, 38)
        self.assertLessEqual(panel.handshake.height, 38)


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
