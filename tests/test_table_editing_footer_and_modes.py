"""Tests for MS Word-style table cell editing, Backspace table delete, footer counts, and editor modes."""

from __future__ import annotations

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QKeyEvent, QMouseEvent, QTextCursor
from PyQt6.QtWidgets import QApplication

from ui.editor import EditorPanel
from utils.table import get_table_cell_at_pos, split_table_cells, update_table_cell_line


class TestTableEditingFooterAndModes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_update_table_cell_line_replaces_only_target_cell(self) -> None:
        line = "| Python | Multi-paradigm | Dynamic |"
        updated = update_table_cell_line(line, 1, "Functional", 3)
        self.assertEqual(split_table_cells(updated), ["Python", "Functional", "Dynamic"])

    def test_double_click_table_cell_opens_inline_editor_and_commits(self) -> None:
        widget = EditorPanel()
        widget.resize(700, 420)
        widget.show()
        ed = widget.editor
        ed.setPlainText("| Name | Role |\n| --- | --- |\n| Alice | Dev |\n\nAfter")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()
        QApplication.processEvents()

        self.assertEqual(len(ed.highlighter.table_regions), 1)
        tr = ed.highlighter.table_regions[0]
        tbl_rect = ed._get_table_rect(tr)
        self.assertIsNotNone(tbl_rect)
        assert tbl_rect is not None

        # Click inside row 1, col 1 ("Dev")
        hit = get_table_cell_at_pos(
            tbl_rect.left() + tbl_rect.width() * 0.75,
            tbl_rect.top() + tbl_rect.height() * 0.75,
            tbl_rect,
            tr,
            ed.font(),
        )
        self.assertIsNotNone(hit)
        assert hit is not None
        cell_center = hit[3].center()

        dbl = QMouseEvent(
            QEvent.Type.MouseButtonDblClick,
            QPointF(cell_center),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ed.mouseDoubleClickEvent(dbl)
        self.assertIsNotNone(ed._table_cell_editor)
        assert ed._table_cell_editor is not None
        self.assertTrue(ed._table_cell_editor.isVisible())
        self.assertEqual(ed._table_cell_editor.text(), "Dev")

        # Table must stay in inactive_table (drawn) mode, never broken into raw pipes
        self.assertEqual(ed.highlighter._block_modes[tr.start_block][0], "inactive_table")

        ed._table_cell_editor.setText("Lead")
        ed._close_table_cell_editor(commit=True)
        self.assertIn("| Alice | Lead |", ed.document().findBlockByNumber(2).text())

        widget.deleteLater()

    def test_backspace_after_table_deletes_whole_table_with_undo(self) -> None:
        widget = EditorPanel()
        ed = widget.editor
        ed.setPlainText("Intro\n| A | B |\n| --- | --- |\n| 1 | 2 |\n")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()

        self.assertEqual(len(ed.highlighter.table_regions), 1)
        tr = ed.highlighter.table_regions[0]
        after_blk = ed.document().findBlockByNumber(tr.end_block + 1)
        self.assertTrue(after_blk.isValid())

        cur = QTextCursor(after_blk)
        cur.setPosition(after_blk.position())
        ed.setTextCursor(cur)

        bs = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier)
        ed.keyPressEvent(bs)

        self.assertNotIn("| A | B |", ed.toPlainText())
        self.assertIn("Intro", ed.toPlainText())

        ed.undo()
        self.assertIn("| A | B |", ed.toPlainText())
        self.assertIn("| 1 | 2 |", ed.toPlainText())

        widget.deleteLater()

    def test_footer_displays_words_and_characters_and_switches_modes(self) -> None:
        widget = EditorPanel()
        ed = widget.editor
        ed.setPlainText("Hello world!")
        widget._update_word_count()
        self.assertEqual(widget.word_count_label.text(), "2 words  ·  12 characters")

        # Default live mode
        self.assertEqual(ed.view_mode, "live")
        self.assertFalse(ed.isReadOnly())
        self.assertFalse(widget.title_edit.isReadOnly())

        # Source mode
        widget.set_view_mode("source")
        self.assertEqual(ed.view_mode, "source")
        self.assertEqual(ed.highlighter.view_mode, "source")
        self.assertFalse(ed.isReadOnly())
        self.assertTrue(widget._mode_buttons["source"].isChecked())

        # Read mode
        widget.set_view_mode("read")
        self.assertEqual(ed.view_mode, "read")
        self.assertEqual(ed.highlighter.view_mode, "read")
        self.assertTrue(ed.isReadOnly())
        self.assertTrue(widget.title_edit.isReadOnly())
        self.assertTrue(widget._mode_buttons["read"].isChecked())

        # Back to live mode
        widget.set_view_mode("live")
        self.assertFalse(ed.isReadOnly())
        self.assertFalse(widget.title_edit.isReadOnly())

        widget.deleteLater()

    def test_hover_add_column_and_add_row_buttons(self) -> None:
        widget = EditorPanel()
        widget.resize(700, 420)
        widget.show()
        ed = widget.editor
        ed.setPlainText("| A | B |\n| --- | --- |\n| 1 | 2 |\n")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()
        QApplication.processEvents()

        tr = ed.highlighter.table_regions[0]
        tbl_rect = ed._get_table_rect(tr)
        self.assertIsNotNone(tbl_rect)
        assert tbl_rect is not None

        # Hovering the center of the table should NOT trigger edge '+' buttons or drag handle
        ed.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(tbl_rect.center()),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertEqual(ed._hovered_table_block, tr.start_block)
        ed.viewport().grab()
        self.assertNotIn((tr.start_block, "add_col"), ed._table_action_rects)
        self.assertNotIn((tr.start_block, "add_row"), ed._table_action_rects)
        self.assertIsNone(ed._hovered_table_col)

        # Hover near the right edge to reveal add_col '+' button
        ed.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(tbl_rect.right() - 4.0, tbl_rect.center().y()),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        pix = ed.viewport().grab()
        self.assertFalse(pix.isNull())
        self.assertIn((tr.start_block, "add_col"), ed._table_action_rects)
        self.assertNotIn((tr.start_block, "add_row"), ed._table_action_rects)

        # Click add_col '+' button
        col_btn_center = ed._table_action_rects[(tr.start_block, "add_col")].center()
        click_col = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(col_btn_center),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ed.mousePressEvent(click_col)
        self.assertEqual(len(ed.highlighter.table_regions[0].headers), 3)
        self.assertIsNotNone(ed._table_cell_editor)

        # Hover near the bottom edge to reveal add_row '+' button and click it
        ed._close_table_cell_editor(commit=True)
        tbl_rect = ed._get_table_rect(ed.highlighter.table_regions[0])
        assert tbl_rect is not None
        ed.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(tbl_rect.center().x(), tbl_rect.bottom() - 4.0),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        ed.viewport().grab()
        self.assertIn((tr.start_block, "add_row"), ed._table_action_rects)
        row_btn_center = ed._table_action_rects[(tr.start_block, "add_row")].center()
        click_row = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(row_btn_center),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ed.mousePressEvent(click_row)
        self.assertEqual(len(ed.highlighter.table_regions[0].rows), 2)

        widget.deleteLater()

    def test_undo_redo_with_emojis_and_broken_table_syntax(self) -> None:
        widget = EditorPanel()
        ed = widget.editor
        original = "Stress Test 🚀\n| Feature | Status |\n| --- | --- |\n| LaTeX | 🧪 Testing |\n"
        ed.setPlainText(original)
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()
        self.assertEqual(len(ed.highlighter.table_regions), 1)

        # Break table separator syntax in Source mode
        widget.set_view_mode("source")
        sep_blk = ed.document().findBlockByNumber(2)
        c = QTextCursor(sep_blk)
        c.select(QTextCursor.SelectionType.LineUnderCursor)
        c.insertText("broken separator")
        self.assertEqual(len(ed.highlighter.table_regions), 0)

        # Undo must restore exact table syntax and TableRegion without emoji offset corruption
        ed.undo()
        self.assertEqual(ed.toPlainText(), original)
        self.assertEqual(len(ed.highlighter.table_regions), 1)

        # Redo must cleanly re-apply the edit
        ed.redo()
        self.assertIn("broken separator", ed.toPlainText())
        self.assertEqual(len(ed.highlighter.table_regions), 0)

        # Undo back to valid table and switch to Live Preview
        ed.undo()
        widget.set_view_mode("live")
        self.assertEqual(ed.toPlainText(), original)
        self.assertEqual(len(ed.highlighter.table_regions), 1)

        widget.deleteLater()

    def test_source_mode_tables_use_monospace_and_auto_align(self) -> None:
        widget = EditorPanel()
        ed = widget.editor
        ed.setPlainText("| Name | Role |\n| --- | --- |\n| Alice | Dev |\n")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()

        widget.set_view_mode("source")
        b0 = ed.document().findBlockByNumber(0)
        fmts = b0.layout().formats()
        self.assertTrue(any(r.format.fontFixedPitch() for r in fmts))

        # Editing a cell auto-aligns all rows to matching column widths
        widget.set_view_mode("live")
        tr = ed.highlighter.table_regions[0]
        ed._active_table_cell = (tr.start_block, 1, 2, 1, 2, "Dev")
        ed._ensure_table_cell_editor().setText("Principal")
        ed._close_table_cell_editor(commit=True)

        lines = ed.toPlainText().splitlines()
        self.assertEqual(len(lines[0]), len(lines[1]))
        self.assertEqual(len(lines[1]), len(lines[2]))

        widget.deleteLater()

    def test_code_block_inline_editor_keeps_fences_and_supports_backspace_undo(self) -> None:
        widget = EditorPanel()
        widget.resize(700, 420)
        widget.show()
        ed = widget.editor
        ed.setPlainText("Intro\n```python\nx = 1\n```\nAfter")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()
        QApplication.processEvents()

        self.assertEqual(len(ed.highlighter.code_regions), 1)
        cr = ed.highlighter.code_regions[0]
        card_rect = ed._get_code_card_rect(cr)
        self.assertIsNotNone(card_rect)
        assert card_rect is not None

        # Clicking code card body in Live Preview opens inline code editor without breaking card
        click_body = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(card_rect.center().x(), card_rect.bottom() - 10.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ed.mousePressEvent(click_body)
        self.assertIsNotNone(ed._code_block_editor)
        assert ed._code_block_editor is not None
        self.assertTrue(ed._code_block_editor.isVisible())
        self.assertEqual(ed._code_block_editor.toPlainText(), "x = 1")
        self.assertEqual(ed.highlighter._block_modes[cr.start_block][0], "inactive_code")

        ed._code_block_editor.setPlainText("x = 42\ny = 99")
        ed._close_code_block_editor(commit=True)
        self.assertIn("```python\nx = 42\ny = 99\n```", ed.toPlainText())
        self.assertEqual(len(ed.highlighter.code_regions), 1)

        # Backspace at column 0 after code block deletes the whole code block; undo restores it
        cr_after = ed.highlighter.code_regions[0]
        after_blk = ed.document().findBlockByNumber(cr_after.end_block + 1)
        cur = QTextCursor(after_blk)
        cur.setPosition(after_blk.position())
        ed.setTextCursor(cur)

        bs = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Backspace, Qt.KeyboardModifier.NoModifier)
        ed.keyPressEvent(bs)
        self.assertNotIn("```python", ed.toPlainText())
        self.assertIn("After", ed.toPlainText())

        ed.undo()
        self.assertIn("```python\nx = 42\ny = 99\n```", ed.toPlainText())

        widget.deleteLater()

    def test_table_column_drag_reorder_and_delete_row_col(self) -> None:
        from utils.table import delete_table_column, delete_table_row, move_table_column

        lines = ["| A | B | C |", "| --- | --- | --- |", "| 1 | 2 | 3 |", "| 4 | 5 | 6 |"]
        moved = move_table_column(lines, 0, 2)
        self.assertEqual(split_table_cells(moved[0]), ["B", "C", "A"])
        self.assertEqual(split_table_cells(moved[2]), ["2", "3", "1"])

        del_col = delete_table_column(lines, 1)
        self.assertEqual(split_table_cells(del_col[0]), ["A", "C"])

        del_row = delete_table_row(lines, 0)
        self.assertEqual(len(del_row), 3)
        self.assertEqual(split_table_cells(del_row[2]), ["4", "5", "6"])

        # Interactive column handle drag in Live Preview
        widget = EditorPanel()
        widget.resize(700, 420)
        widget.show()
        ed = widget.editor
        ed.setPlainText("\n| Col1 | Col2 |\n| --- | --- |\n| r1a | r1b |\n")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()
        QApplication.processEvents()

        tr = ed.highlighter.table_regions[0]
        tbl_rect = ed._get_table_rect(tr)
        self.assertIsNotNone(tbl_rect)
        assert tbl_rect is not None

        # Hover col 0 to show column handle and verify IBeamCursor on table body
        ed.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(tbl_rect.left() + 30.0, tbl_rect.top() + 10.0),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertEqual(ed.viewport().cursor().shape(), Qt.CursorShape.IBeamCursor)
        ed.viewport().grab()
        self.assertIsNotNone(ed._table_col_handle_rect)
        assert ed._table_col_handle_rect is not None

        # Press handle, drag over col 1, release
        ed.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(ed._table_col_handle_rect.center()),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        ed.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(tbl_rect.right() - 30.0, tbl_rect.top() + 10.0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        ed.mouseReleaseEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                QPointF(tbl_rect.right() - 30.0, tbl_rect.top() + 10.0),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        self.assertEqual(ed.highlighter.table_regions[0].headers, ["Col2", "Col1"])

        # Context menu Duplicate Column duplicates Col2 right next to it
        menu = ed._build_table_context_menu(ed.highlighter.table_regions[0], 1, 0)
        dup_col_act = next(a for a in menu.actions() if a.text() == "Duplicate Column")
        dup_col_act.trigger()
        self.assertEqual(ed.highlighter.table_regions[0].headers, ["Col2", "Col2", "Col1"])

        # Context menu Delete Column removes Col2
        menu = ed._build_table_context_menu(ed.highlighter.table_regions[0], 1, 0)
        del_col_act = next(a for a in menu.actions() if a.text() == "Delete Column")
        del_col_act.trigger()
        self.assertEqual(ed.highlighter.table_regions[0].headers, ["Col2", "Col1"])

        widget.deleteLater()

    def test_display_math_hover_source_button_and_live_preview_margin(self) -> None:
        widget = EditorPanel()
        widget.resize(700, 420)
        widget.show()
        ed = widget.editor
        ed.setPlainText("Intro\n$$\nE = mc^2\n$$\nAfter")
        ed.highlighter.refresh_regions()
        ed.highlighter.rehighlight()
        QApplication.processEvents()

        self.assertEqual(len(ed.highlighter.math_regions), 1)
        mr = ed.highlighter.math_regions[0]
        ed.viewport().grab()
        math_rect = next(r for s, _e, r in ed._rendered_block_rects if s == mr.start_block)

        # Hover math block -> </> button appears
        ed.mouseMoveEvent(
            QMouseEvent(
                QEvent.Type.MouseMove,
                QPointF(math_rect.center()),
                Qt.MouseButton.NoButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        ed.viewport().grab()
        self.assertIn(mr.start_block, ed._math_edit_btn_rects)

        # Click </> -> cursor enters source line and bottomMargin reserves live preview space
        btn_center = ed._math_edit_btn_rects[mr.start_block].center()
        ed.mousePressEvent(
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                QPointF(btn_center),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
        )
        ed._update_block_margins()
        self.assertEqual(ed.textCursor().blockNumber(), mr.start_block + 1)
        self.assertGreater(ed.document().findBlockByNumber(mr.end_block).blockFormat().bottomMargin(), 10.0)

        widget.deleteLater()

    def test_table_cell_inline_code_and_rich_runs_render(self) -> None:
        from PyQt6.QtCore import QRectF
        from PyQt6.QtGui import QImage, QPainter
        from utils.table import _parse_cell_runs, render_table

        runs = _parse_cell_runs('`print("Hello")` and **bold** and *italic*')
        self.assertEqual(runs[0], ("code", 'print("Hello")'))
        self.assertIn(("bold", "bold"), runs)
        self.assertIn(("italic", "italic"), runs)

        widget = EditorPanel()
        ed = widget.editor
        ed.setPlainText('| Language | Example |\n| --- | --- |\n| Python | `print("Hello")` |\n')
        ed.highlighter.refresh_regions()
        tr = ed.highlighter.table_regions[0]

        img = QImage(500, 120, QImage.Format.Format_ARGB32)
        p = QPainter(img)
        render_table(p, QRectF(0, 0, 500, 80), tr, ed.font())
        p.end()
        widget.deleteLater()

    def test_readable_line_length_centers_editor_when_enabled(self) -> None:
        widget = EditorPanel()
        widget.resize(1200, 600)
        widget.show()
        QApplication.processEvents()
        ed = widget.editor
        ed._horizontal_padding = 36
        ed._readable_line_length = True
        centered_pad = ed._compute_effective_horizontal_padding()
        self.assertGreater(centered_pad, 36)

        ed._readable_line_length = False
        full_pad = ed._compute_effective_horizontal_padding()
        self.assertEqual(full_pad, 36)
        widget.deleteLater()

    def test_view_mode_persists_across_restarts(self) -> None:
        from pathlib import Path
        import tempfile
        from core.config import ConfigManager
        from core.storage import StorageManager
        from ui.main_window import MainWindow

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "notes"
            root.mkdir()
            (root / "Note.md").write_text("# Note\n", encoding="utf-8")
            cfg_file = Path(tmp) / "settings.json"

            mgr1 = ConfigManager(config_file=cfg_file)
            w1 = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=mgr1)
            try:
                w1.editor.set_view_mode("source")
                self.assertEqual(mgr1.settings.editor.view_mode, "source")
            finally:
                w1.close()

            mgr2 = ConfigManager(config_file=cfg_file)
            w2 = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=mgr2)
            try:
                self.assertEqual(w2.editor.editor.view_mode, "source")
                self.assertTrue(w2.editor._mode_buttons["source"].isChecked())
                w2.editor.set_view_mode("read")
            finally:
                w2.close()

            mgr3 = ConfigManager(config_file=cfg_file)
            self.assertEqual(mgr3.settings.editor.view_mode, "read")


if __name__ == "__main__":
    unittest.main()
