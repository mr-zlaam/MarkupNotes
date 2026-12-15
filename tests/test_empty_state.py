"""Tests for the EmptyStateWidget and EditorPanel empty-tab switching."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from core.config import ConfigManager
from core.note import Note
from core.storage import StorageManager
from ui.main_window import MainWindow
from ui.theme import apply_theme
from utils.icons import create_brand_watermark_pixmap


class TestEmptyState(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_brand_watermark_pixmap_renders_transparent_art(self) -> None:
        pm = create_brand_watermark_pixmap(color="#32323a", size=96)
        self.assertFalse(pm.isNull())
        self.assertEqual(pm.devicePixelRatio(), 2.0)

    def test_editor_panel_switches_between_empty_state_and_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note_path = root / "Welcome.md"
            note_path.write_text("# Welcome\n\nHello", encoding="utf-8")
            note = Note.from_file(note_path)
            self.assertIsNotNone(note)

            win = MainWindow(storage_manager=StorageManager(root_dir=root))
            try:
                # Initially no note open -> empty state visible, footer/breadcrumb hidden
                win.editor.load_note(None)
                self.assertIs(win.editor._content_stack.currentWidget(), win.editor.empty_state)
                self.assertTrue(win.editor.editor_footer.isHidden())
                self.assertTrue(win.editor.breadcrumb_bar.isHidden())

                # Loading a note switches to editor body and shows footer
                win.editor.load_note(note)
                self.assertIs(win.editor._content_stack.currentWidget(), win.editor._body_container)
                self.assertFalse(win.editor.editor_footer.isHidden())

                # Closing back to None restores empty state
                win.editor.load_note(None)
                self.assertIs(win.editor._content_stack.currentWidget(), win.editor.empty_state)
                self.assertTrue(win.editor.editor_footer.isHidden())

                # Theme switch refreshes empty state without crashing
                apply_theme(self._app, theme="light")
                win.editor.empty_state.refresh_theme()
                apply_theme(self._app, theme="dark")
                win.editor.empty_state.refresh_theme()
            finally:
                win.close()

    def test_reopen_after_closing_all_tabs_does_not_open_first_note(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "notes"
            root.mkdir()
            (root / "Alpha.md").write_text("# Alpha\n", encoding="utf-8")
            (root / "Beta.md").write_text("# Beta\n", encoding="utf-8")

            cfg_file = Path(tmp) / "settings.json"
            mgr1 = ConfigManager(config_file=cfg_file)
            win1 = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=mgr1)
            try:
                win1._on_close_all_tabs()
                win1._flush_session_state()
                self.assertEqual(win1.editor.tab_bar.count(), 0)
            finally:
                win1.close()

            mgr2 = ConfigManager(config_file=cfg_file)
            win2 = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=mgr2)
            try:
                self.assertEqual(win2.editor.tab_bar.count(), 0)
                self.assertIsNone(win2._current_note)
                self.assertIs(win2.editor._content_stack.currentWidget(), win2.editor.empty_state)
            finally:
                win2.close()

    def test_reopen_with_restored_tabs_loads_active_tab_out_of_empty_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "notes"
            sub = root / "Reminders"
            sub.mkdir(parents=True)
            note_a = sub / "Reminder Notes.md"
            note_b = root / "What What.md"
            note_a.write_text("# Reminder Notes\n\nBuy milk", encoding="utf-8")
            note_b.write_text("# What What\n\nHello", encoding="utf-8")

            cfg_file = Path(tmp) / "settings.json"
            mgr1 = ConfigManager(config_file=cfg_file)
            mgr1.update_session(
                last_folder="OtherFolder",
                last_note="Reminders/Reminder Notes.md",
                open_tabs=["Reminders/Reminder Notes.md", "What What.md"],
            )

            mgr2 = ConfigManager(config_file=cfg_file)
            win = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=mgr2)
            try:
                self.assertEqual(win.editor.tab_bar.count(), 2)
                self.assertIsNotNone(win._current_note)
                self.assertEqual(win._current_note.path, note_a.resolve())
                self.assertIs(win.editor._content_stack.currentWidget(), win.editor._body_container)
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
