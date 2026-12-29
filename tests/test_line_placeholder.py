import sys
import unittest

from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QApplication

from ui.editor import MarkdownEditor


class TestLinePlaceholder(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def _make_editor(self) -> MarkdownEditor:
        ed = MarkdownEditor()
        ed.resize(600, 400)
        ed.show()
        self.app.processEvents()
        return ed

    def test_empty_document_shows_placeholder_without_focus(self) -> None:
        ed = self._make_editor()
        ed.setPlainText("")
        ed.clearFocus()
        self.app.processEvents()

        target = ed._placeholder_target_block(ed.textCursor(), "live")
        self.assertIsNotNone(target)
        self.assertEqual(target.blockNumber(), 0)

        self.assertIsNone(ed._placeholder_target_block(ed.textCursor(), "read"))
        ed.close()

    def test_focused_empty_line_in_non_empty_document(self) -> None:
        ed = self._make_editor()
        ed.setPlainText("First line\n\nThird line")
        ed.setFocus()
        self.app.processEvents()

        # Move to empty block 1
        cur = ed.textCursor()
        cur.setPosition(ed.document().findBlockByNumber(1).position())
        ed.setTextCursor(cur)
        self.app.processEvents()

        target = ed._placeholder_target_block(ed.textCursor(), "live")
        self.assertIsNotNone(target)
        self.assertEqual(target.blockNumber(), 1)

        # Non-empty block 0 -> None
        cur.setPosition(ed.document().findBlockByNumber(0).position())
        ed.setTextCursor(cur)
        self.assertIsNone(ed._placeholder_target_block(ed.textCursor(), "live"))

        # Selection on empty line -> None
        cur.setPosition(ed.document().findBlockByNumber(1).position())
        cur.setPosition(ed.document().findBlockByNumber(2).position(), QTextCursor.MoveMode.KeepAnchor)
        ed.setTextCursor(cur)
        self.assertIsNone(ed._placeholder_target_block(ed.textCursor(), "live"))

        # Unfocused -> None
        cur.clearSelection()
        cur.setPosition(ed.document().findBlockByNumber(1).position())
        ed.setTextCursor(cur)
        ed.clearFocus()
        self.app.processEvents()
        self.assertIsNone(ed._placeholder_target_block(ed.textCursor(), "live"))
        ed.close()

    def test_skips_empty_line_inside_code_block(self) -> None:
        ed = self._make_editor()
        ed.setPlainText("```python\n\n```")
        ed.setFocus()
        self.app.processEvents()

        cur = ed.textCursor()
        cur.setPosition(ed.document().findBlockByNumber(1).position())
        ed.setTextCursor(cur)
        self.app.processEvents()

        self.assertIsNone(ed._placeholder_target_block(ed.textCursor(), "live"))
        ed.close()


if __name__ == "__main__":
    unittest.main()
