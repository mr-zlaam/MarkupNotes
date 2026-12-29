import sys
import unittest

from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from ui.editor import MarkdownEditor


class TestSlashPaletteReopen(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def _make_editor(self) -> MarkdownEditor:
        ed = MarkdownEditor()
        ed.resize(800, 600)
        ed.show()
        ed.setFocus()
        self.app.processEvents()
        return ed

    def test_reopens_after_correcting_wrong_command(self) -> None:
        ed = self._make_editor()
        QTest.keyClicks(ed, "/")
        self.app.processEvents()
        self.assertTrue(ed.slash_palette.isVisible())

        # Type an unmatched command -> hides palette, keeps session
        QTest.keyClicks(ed, "xyz")
        self.app.processEvents()
        self.assertFalse(ed.slash_palette.isVisible())
        self.assertIsNotNone(ed._slash_start_pos)

        # Backspace all 3 wrong chars -> palette re-opens
        for _ in range(3):
            QTest.keyClick(ed, Qt.Key.Key_Backspace)
        self.app.processEvents()
        self.assertTrue(ed.slash_palette.isVisible())
        self.assertGreater(ed.slash_palette.count(), 0)

        # Type a valid prefix -> stays open with filtered matches
        QTest.keyClicks(ed, "he")
        self.app.processEvents()
        self.assertTrue(ed.slash_palette.isVisible())
        self.assertGreater(ed.slash_palette.count(), 0)

        # Deleting the '/' itself closes and clears session
        for _ in range(3):
            QTest.keyClick(ed, Qt.Key.Key_Backspace)
        self.app.processEvents()
        self.assertFalse(ed.slash_palette.isVisible())
        self.assertIsNone(ed._slash_start_pos)
        ed.close()

    def test_escape_clears_slash_session(self) -> None:
        ed = self._make_editor()
        QTest.keyClicks(ed, "/h")
        self.app.processEvents()
        self.assertTrue(ed.slash_palette.isVisible())

        QTest.keyClick(ed, Qt.Key.Key_Escape)
        self.app.processEvents()
        self.assertFalse(ed.slash_palette.isVisible())
        self.assertIsNone(ed._slash_start_pos)

        # Backspacing after Escape should not reopen
        QTest.keyClick(ed, Qt.Key.Key_Backspace)
        self.app.processEvents()
        self.assertFalse(ed.slash_palette.isVisible())
        ed.close()


if __name__ == "__main__":
    unittest.main()
