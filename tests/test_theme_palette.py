"""Unit tests for the centralized ThemePalette registry and QSS builder."""

from __future__ import annotations

import os
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtWidgets import QApplication

from ui.theme import (
    DARK_PALETTE,
    DARK_THEME_QSS,
    LIGHT_PALETTE,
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

    def test_follow_system_default_and_settings_live_switching(self) -> None:
        """Default theme is 'system', and switching Follow System / Light / Dark updates live."""
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from core.config import ConfigManager
        from core.storage import StorageManager
        from ui.main_window import MainWindow
        from ui.settings_dialog import ModernComboBox, ModernSettingsDialog

        prev_sheet = app.styleSheet()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = ConfigManager(config_file=root / "settings.json")
            self.assertEqual(cfg.settings.appearance.theme, "system")

            # 'system' resolves to LIGHT_PALETTE when desktop reports light
            with patch("ui.theme.detect_system_theme", return_value="light"):
                self.assertIs(resolve_palette("system"), LIGHT_PALETTE)
            with patch("ui.theme.detect_system_theme", return_value="dark"):
                self.assertIs(resolve_palette("system"), DARK_PALETTE)

            win = MainWindow(storage_manager=StorageManager(root / "notes"), config_manager=cfg)
            win.resize(1000, 680)
            win.show()
            app.processEvents()
            try:
                dlg = ModernSettingsDialog(cfg, parent=win)
                dlg.settings_updated.connect(win._on_settings_updated)

                # First combo in General page (or find theme combo by item text)
                theme_combo = next(
                    c
                    for c in dlg.findChildren(ModernComboBox)
                    if c.count() == 3 and c.itemText(0).startswith("Follow System")
                )
                self.assertEqual(
                    [theme_combo.itemText(i) for i in range(3)],
                    ["Follow System (Default)", "Light Mode", "Dark Mode"],
                )
                self.assertEqual(theme_combo.currentIndex(), 0)

                # Switch to Light Mode (index 1) -> live updates MainWindow & active palette
                theme_combo.setCurrentIndex(1)
                app.processEvents()
                self.assertEqual(cfg.settings.appearance.theme, "light")
                self.assertIs(get_active_palette(), LIGHT_PALETTE)
                self.assertIn(LIGHT_PALETTE.bg_editor, app.styleSheet())

                # Switch to Dark Mode (index 2) -> live updates back to DARK_PALETTE
                theme_combo.setCurrentIndex(2)
                app.processEvents()
                self.assertEqual(cfg.settings.appearance.theme, "dark")
                self.assertIs(get_active_palette(), DARK_PALETTE)
                self.assertIn(DARK_PALETTE.bg_editor, app.styleSheet())

                # Switch back to Follow System (index 0)
                with patch("ui.theme.detect_system_theme", return_value="light"):
                    theme_combo.setCurrentIndex(0)
                    app.processEvents()
                    self.assertEqual(cfg.settings.appearance.theme, "system")
                    self.assertIs(get_active_palette(), LIGHT_PALETTE)

                dlg.deleteLater()
            finally:
                win.close()
                win.deleteLater()
                set_active_theme("dark")
                app.setStyleSheet(prev_sheet)
                app.processEvents()

    def test_combo_popup_click_light_mode_does_not_crash(self) -> None:
        """Clicking Light Mode inside an open ModernComboBox popup must not segfault during repolish."""
        import tempfile
        from pathlib import Path

        from PyQt6.QtCore import QTimer, Qt
        from PyQt6.QtTest import QTest

        from core.config import ConfigManager
        from core.storage import StorageManager
        from ui.main_window import MainWindow
        from ui.settings_dialog import ModernComboBox

        prev_sheet = app.styleSheet()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes_dir = root / "notes"
            notes_dir.mkdir(parents=True, exist_ok=True)
            (notes_dir / "Welcome.md").write_text("# Welcome\n\n- [ ] Test item\n", encoding="utf-8")
            cfg = ConfigManager(config_file=root / "settings.json")
            win = MainWindow(storage_manager=StorageManager(notes_dir), config_manager=cfg)
            win.resize(1000, 680)
            win.show()
            app.processEvents()
            try:
                def _drive_popup_and_close() -> None:
                    dlg = win._settings_dialog
                    if dlg is None:
                        return
                    try:
                        theme_combo = next(
                            c
                            for c in dlg.findChildren(ModernComboBox)
                            if c.count() == 3 and c.itemText(0).startswith("Follow System")
                        )
                        theme_combo.showPopup()
                        app.processEvents()

                        view = theme_combo.view()
                        rect = view.visualRect(view.model().index(1, 0))
                        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
                        app.processEvents()
                    finally:
                        dlg.accept()

                QTimer.singleShot(25, _drive_popup_and_close)
                win._show_settings_dialog()
                app.processEvents()

                self.assertEqual(cfg.settings.appearance.theme, "light")
                self.assertIs(get_active_palette(), LIGHT_PALETTE)
            finally:
                win.close()
                win.deleteLater()
                set_active_theme("dark")
                app.setStyleSheet(prev_sheet)
                app.processEvents()

    def test_alt_d_toggles_theme_and_registered_in_shortcuts_guide(self) -> None:
        """Alt+D toggles between dark and light mode and appears in SHORTCUT_CATEGORIES."""
        import tempfile
        from pathlib import Path

        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QKeySequence
        from PyQt6.QtTest import QTest

        from core.config import ConfigManager
        from core.storage import StorageManager
        from ui.main_window import MainWindow
        from ui.shortcuts_dialog import SHORTCUT_GROUPS

        all_entries = [item for _cat, items in SHORTCUT_GROUPS for item in items]
        self.assertTrue(
            any(keys == ["Alt", "D"] and "Dark" in title and "Light" in title for title, _desc, keys in all_entries),
            "Alt+D theme toggle must be registered in SHORTCUT_GROUPS",
        )

        prev_sheet = app.styleSheet()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes_dir = root / "notes"
            notes_dir.mkdir(parents=True, exist_ok=True)
            cfg = ConfigManager(config_file=root / "settings.json")
            cfg.settings.appearance.theme = "dark"
            cfg.save()
            win = MainWindow(storage_manager=StorageManager(notes_dir), config_manager=cfg)
            win.resize(1000, 680)
            win.show()
            app.processEvents()
            try:
                self.assertTrue(
                    any(sc.key() == QKeySequence("Alt+D") for sc in win._registered_shortcuts)
                )
                self.assertIs(get_active_palette(), DARK_PALETTE)
                QTest.keyClick(win, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
                app.processEvents()
                self.assertEqual(cfg.settings.appearance.theme, "light")
                self.assertIs(get_active_palette(), LIGHT_PALETTE)

                QTest.keyClick(win, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
                app.processEvents()
                self.assertEqual(cfg.settings.appearance.theme, "dark")
                self.assertIs(get_active_palette(), DARK_PALETTE)

                # Theme toggle must not clear/rebuild the sidebar folder tree
                top_before = win.sidebar.tree_widget.topLevelItem(0)
                QTest.keyClick(win, Qt.Key.Key_D, Qt.KeyboardModifier.AltModifier)
                app.processEvents()
                self.assertIs(win.sidebar.tree_widget.topLevelItem(0), top_before)
            finally:
                win.close()
                win.deleteLater()
                set_active_theme("dark")
                app.setStyleSheet(prev_sheet)
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
