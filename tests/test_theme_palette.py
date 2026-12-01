"""Unit tests for the centralized ThemePalette registry and QSS builder."""

from __future__ import annotations

import os
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtWidgets import QApplication

from ui.theme import (
    DARK_PALETTE,
    DARK_THEME_QSS,
    PALETTES,
    TOOLTIP_QSS,
    ThemePalette,
    apply_theme,
    build_theme_qss,
    get_active_palette,
    get_tooltip_qss,
    resolve_palette,
    set_active_theme,
)

app = QApplication.instance() or QApplication([])


class TestThemePaletteCentralization(unittest.TestCase):
    """Verify every theme color token is controlled from ui/theme.py."""

    def tearDown(self) -> None:
        set_active_theme("dark")

    def test_dark_palette_is_registered_and_builds_valid_qss(self) -> None:
        """DARK_PALETTE populates PALETTES, DARK_THEME_QSS, and TOOLTIP_QSS cleanly."""
        self.assertIn("dark", PALETTES)
        self.assertIs(resolve_palette("dark"), DARK_PALETTE)
        self.assertIs(resolve_palette("unknown-theme"), DARK_PALETTE)

        qss = build_theme_qss(DARK_PALETTE)
        self.assertEqual(qss, DARK_THEME_QSS)
        self.assertIn(DARK_PALETTE.bg_window, qss)
        self.assertIn(DARK_PALETTE.bg_sidebar, qss)
        self.assertIn(DARK_PALETTE.accent, qss)

        tip_qss = get_tooltip_qss(DARK_PALETTE)
        self.assertEqual(tip_qss, TOOLTIP_QSS)
        self.assertIn(DARK_PALETTE.bg_tooltip, tip_qss)

    def test_custom_palette_controls_all_generated_qss_and_active_palette(self) -> None:
        """Switching/registering a ThemePalette updates QSS, tooltips, and get_active_palette()."""
        from dataclasses import replace

        custom_light = replace(
            DARK_PALETTE,
            name="test_light",
            is_dark=False,
            bg_window="#f8f9fa",
            bg_sidebar="#f1f3f5",
            bg_editor="#ffffff",
            text_primary="#111827",
            text_secondary="#1f2937",
            accent="#2563eb",
        )
        PALETTES["test_light"] = custom_light
        prev_sheet = app.styleSheet()
        try:
            applied = apply_theme(app, ui_scale=1.0, theme="test_light")
            self.assertIs(applied, custom_light)
            self.assertIs(get_active_palette(), custom_light)
            self.assertIsInstance(get_active_palette(), ThemePalette)

            sheet = app.styleSheet()
            self.assertIn("#f8f9fa", sheet)
            self.assertIn("#f1f3f5", sheet)
            self.assertIn("#ffffff", sheet)
            self.assertIn("#2563eb", sheet)
        finally:
            PALETTES.pop("test_light", None)
            set_active_theme("dark")
            app.setStyleSheet(prev_sheet)


if __name__ == "__main__":
    unittest.main()
