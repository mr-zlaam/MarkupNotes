"""Unit tests for Obsidian/VS Code-style editor tabs, tab shortcuts, and Ctrl+Enter line insertion."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

from core.config import ConfigManager
from core.note import Note
from core.storage import StorageManager
from ui.editor import MarkdownEditor
from ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])


class TestEditorTabsAndLineShortcuts(unittest.TestCase):
    """Verify horizontally scrollable tabs, Ctrl+Tab, Ctrl+W, Ctrl+K Ctrl+W, and Ctrl(+Shift)+Enter."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        self.vault.mkdir()
        self.cfg_path = self.root / "settings.json"

    def tearDown(self) -> None:
        app.processEvents()
        self.tmp.cleanup()

    def _make_window(self) -> MainWindow:
        storage = StorageManager(self.vault)
        cfg = ConfigManager(config_file=self.cfg_path)
        win = MainWindow(storage_manager=storage, config_manager=cfg)
        win.resize(1100, 700)
        win.show()
        app.processEvents()
        return win

    def test_tabs_open_cycle_ctrl_tab_close_ctrl_w_and_close_all_ctrl_k_ctrl_w(self) -> None:
        """Verify Option A tabs, horizontal scroll settings, Ctrl+Tab, Ctrl+W, and Ctrl+K Ctrl+W chord."""
        n1 = self.vault / "Alpha.md"
        n2 = self.vault / "Beta.md"
        n3 = self.vault / "Gamma.md"
        n1.write_text("# Alpha\nFirst", encoding="utf-8")
        n2.write_text("# Beta\nSecond", encoding="utf-8")
        n3.write_text("# Gamma\nThird", encoding="utf-8")

        win = self._make_window()
        try:
            # Tab bar is horizontally scrollable and movable
            self.assertTrue(win.editor.tab_bar.tab_bar.usesScrollButtons())
            self.assertTrue(win.editor.tab_bar.tab_bar.isMovable())
            self.assertFalse(win.editor.tab_bar.tab_bar.expanding())

            # Open all 3 notes -> 3 distinct tabs (no duplicates)
            for p in (n1, n2, n3):
                win._on_note_selected(Note.from_file(p))
            win._on_note_selected(Note.from_file(n2))  # Re-selecting Beta focuses existing tab
            app.processEvents()

            self.assertEqual(win.editor.tab_bar.count(), 3)
            self.assertEqual(win.editor.tab_bar.current_path(), n2)

            # Ctrl+Tab from inside MarkdownEditor cycles forward: Beta -> Gamma
            win.editor.editor.setFocus()
            ev_next = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier)
            QApplication.sendEvent(win.editor.editor, ev_next)
            app.processEvents()
            self.assertEqual(win.editor.tab_bar.current_path(), n3)
            self.assertEqual(win._current_note.path, n3)

            # Ctrl+Shift+Tab (Key_Tab + Shift) cycles backward: Gamma -> Beta
            ev_prev = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Tab,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            QApplication.sendEvent(win.editor.editor, ev_prev)
            app.processEvents()
            self.assertEqual(win.editor.tab_bar.current_path(), n2)

            # Linux/Wayland Ctrl+Shift+Tab (Key_Backtab + Ctrl+Shift) cycles backward: Beta -> Alpha
            ev_backtab_override = QKeyEvent(
                QEvent.Type.ShortcutOverride,
                Qt.Key.Key_Backtab,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            QApplication.sendEvent(win.editor.editor, ev_backtab_override)
            ev_backtab = QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Backtab,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
            )
            QApplication.sendEvent(win.editor.editor, ev_backtab)
            app.processEvents()
            self.assertEqual(win.editor.tab_bar.current_path(), n1)

            # Cycle forward back to Beta for Ctrl+W test
            QApplication.sendEvent(
                win.editor.editor,
                QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.ControlModifier),
            )
            app.processEvents()
            self.assertEqual(win.editor.tab_bar.current_path(), n2)

            # Ctrl+W closes active tab (Beta) -> switches to remaining tab
            win._on_close_active_tab()
            app.processEvents()
            self.assertEqual(win.editor.tab_bar.count(), 2)
            self.assertNotIn(n2, win.editor.tab_bar.all_paths())

            # Ctrl+K followed by Ctrl+W closes ALL tabs in one chord
            ev_k = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
            ev_w = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_W, Qt.KeyboardModifier.ControlModifier)
            QApplication.sendEvent(win.editor.editor, ev_k)
            QApplication.sendEvent(win.editor.editor, ev_w)
            app.processEvents()

            self.assertEqual(win.editor.tab_bar.count(), 0)
            self.assertIsNone(win._current_note)
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_open_tabs_persist_and_restore_across_launches(self) -> None:
        """Open tabs are saved in SessionConfig and restored on the next launch."""
        n1 = self.vault / "One.md"
        n2 = self.vault / "Two.md"
        n1.write_text("# One\n", encoding="utf-8")
        n2.write_text("# Two\n", encoding="utf-8")

        win1 = self._make_window()
        win1._on_note_selected(Note.from_file(n1))
        win1._on_note_selected(Note.from_file(n2))
        app.processEvents()
        win1.close()
        win1.deleteLater()
        app.processEvents()

        win2 = self._make_window()
        try:
            restored_names = [p.name for p in win2.editor.tab_bar.all_paths()]
            self.assertEqual(restored_names, ["One.md", "Two.md"])
            self.assertEqual(win2.editor.tab_bar.current_path().name, "Two.md")
        finally:
            win2.close()
            win2.deleteLater()
            app.processEvents()

    def test_ctrl_enter_inserts_line_below_and_ctrl_shift_enter_inserts_line_above(self) -> None:
        """Ctrl+Enter inserts line below from mid-line; Ctrl+Shift+Enter inserts line above."""
        editor = MarkdownEditor()
        editor.resize(600, 300)
        editor.setPlainText("- [ ] Finish task\nSecond line")
        editor.show()
        app.processEvents()

        # Place caret in the middle of '- [ ] Finish task' (between 'Finish' and 'task')
        c = editor.textCursor()
        c.setPosition(12)
        editor.setTextCursor(c)

        # Ctrl+Enter -> does NOT toggle checkbox; inserts blank line below and jumps to block 1
        editor.keyPressEvent(
            QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier, "\n")
        )
        self.assertEqual(editor.toPlainText().splitlines(), ["- [ ] Finish task", "", "Second line"])
        self.assertEqual(editor.textCursor().blockNumber(), 1)
        self.assertEqual(editor.textCursor().positionInBlock(), 0)

        # Move to middle of 'Second line' (block 2) and press Ctrl+Shift+Enter -> inserts line above at block 2
        b2 = editor.document().findBlockByNumber(2)
        c2 = editor.textCursor()
        c2.setPosition(b2.position() + 4)
        editor.setTextCursor(c2)

        editor.keyPressEvent(
            QKeyEvent(
                QEvent.Type.KeyPress,
                Qt.Key.Key_Return,
                Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier,
                "\n",
            )
        )
        self.assertEqual(editor.toPlainText().splitlines(), ["- [ ] Finish task", "", "", "Second line"])
        self.assertEqual(editor.textCursor().blockNumber(), 2)
        self.assertEqual(editor.textCursor().positionInBlock(), 0)

        editor.deleteLater()

    def test_clicking_note_card_after_cross_folder_tab_switch_syncs_tab(self) -> None:
        """Switching to a tab from another folder clears stale list highlight and clicking card re-activates its tab."""
        folder_a = self.vault / "FolderA"
        folder_b = self.vault / "FolderB"
        folder_a.mkdir()
        folder_b.mkdir()
        note_a = folder_a / "NoteA.md"
        note_b = folder_b / "NoteB.md"
        note_a.write_text("# A", encoding="utf-8")
        note_b.write_text("# B", encoding="utf-8")

        win = self._make_window()
        try:
            win._on_folder_selected(folder_b)
            win.note_list.select_note_by_path(str(note_b), emit_signal=True)
            win.editor.tab_bar.open_tab(note_a, "NoteA", activate=False, emit_signal=False)
            QApplication.processEvents()

            # Switch tab to NoteA (in FolderA) while FolderB is still shown in note_list
            win.editor.tab_bar.open_tab(note_a, "NoteA", activate=True, emit_signal=True)
            QApplication.processEvents()
            self.assertEqual(win.editor.tab_bar.current_path(), note_a)
            self.assertIsNone(win.note_list.list_widget.currentItem())

            # Click NoteB in note_list -> switches active tab back to NoteB
            item_b = win.note_list.list_widget.item(0)
            self.assertIsNotNone(item_b)
            win.note_list._on_item_clicked(item_b)
            QApplication.processEvents()
            self.assertEqual(win.editor.tab_bar.current_path(), note_b)
        finally:
            win.close()
            win.deleteLater()

    def test_ctrl_k_ctrl_o_closes_other_tabs_and_placeholder_stays_below_title(self) -> None:
        """Ctrl+K, Ctrl+O keeps only active tab; body placeholder never overlaps title_edit."""
        from PyQt6.QtTest import QTest
        from ui.shortcuts_dialog import SHORTCUT_GROUPS

        all_entries = [item for _cat, items in SHORTCUT_GROUPS for item in items]
        self.assertTrue(
            any(keys == ["Ctrl", "K", "Ctrl", "O"] for _t, _d, keys in all_entries),
            "Ctrl+K, Ctrl+O must be registered in SHORTCUT_GROUPS",
        )

        n1 = self.vault / "One.md"
        n2 = self.vault / "Two.md"
        n3 = self.vault / "Three.md"
        n1.write_text("# 1", encoding="utf-8")
        n2.write_text("# 2", encoding="utf-8")
        n3.write_text("# 3", encoding="utf-8")

        win = self._make_window()
        try:
            # Body placeholder must not use Qt's built-in top-of-viewport placeholder
            self.assertEqual(win.editor.editor.placeholderText(), "")
            self.assertEqual(win.editor.editor._body_placeholder, "Type text or / for commands")
            first_rect = win.editor.editor.cursorRect(win.editor.editor.textCursor())
            self.assertGreater(first_rect.top(), win.editor.title_edit.geometry().bottom())
            win.editor.title_edit.setCursorPosition(0)
            title_cr = win.editor.title_edit.cursorRect()
            self.assertLessEqual(abs(title_cr.left() - first_rect.left()), 4)

            win.editor.tab_bar.open_tab(n1, "One", activate=False, emit_signal=False)
            win.editor.tab_bar.open_tab(n2, "Two", activate=True, emit_signal=True)
            win.editor.tab_bar.open_tab(n3, "Three", activate=False, emit_signal=False)
            QApplication.processEvents()
            self.assertEqual(win.editor.tab_bar.count(), 3)

            QTest.keyClick(win, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
            QTest.keyClick(win, Qt.Key.Key_O, Qt.KeyboardModifier.ControlModifier)
            QApplication.processEvents()

            self.assertEqual(win.editor.tab_bar.count(), 1)
            self.assertEqual(win.editor.tab_bar.current_path(), n2)
        finally:
            win.close()
            win.deleteLater()


if __name__ == "__main__":
    unittest.main()
