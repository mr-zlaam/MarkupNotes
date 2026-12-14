"""Tests for scrolling note title, VS Code-style Sticky Scroll, and Scroll-to-Top button."""

from __future__ import annotations

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QPushButton

from core.config import AppSettings
from ui.editor import EditorPanel
from utils.sticky_scroll import HeadingEntry, compute_sticky_headings


class TestStickyScrollHelper(unittest.TestCase):
    def test_hierarchy_stack_and_max_levels(self) -> None:
        headings = [
            HeadingEntry(1, 1, "Chapter 1", 100.0),
            HeadingEntry(10, 2, "Section 1.1", 300.0),
            HeadingEntry(20, 3, "Detail A", 500.0),
            HeadingEntry(30, 4, "Deep 4", 700.0),
            HeadingEntry(40, 5, "Deep 5", 900.0),
            HeadingEntry(50, 2, "Section 1.2", 1200.0),
        ]

        # At scroll_y=0 -> no sticky headings
        self.assertEqual(compute_sticky_headings(headings, 0.0, 26.0), [])

        # Inside Detail A -> [Chapter 1, Section 1.1, Detail A]
        active = compute_sticky_headings(headings, 600.0, 26.0, max_levels=4)
        self.assertEqual([h.text for h in active], ["Chapter 1", "Section 1.1", "Detail A"])

        # Deep 5 -> capped at 4 innermost levels
        deep = compute_sticky_headings(headings, 1000.0, 26.0, max_levels=4)
        self.assertEqual([h.text for h in deep], ["Section 1.1", "Detail A", "Deep 4", "Deep 5"])

        # Inside Section 1.2 -> pops Section 1.1/Detail/Deep and keeps [Chapter 1, Section 1.2]
        sec2 = compute_sticky_headings(headings, 1300.0, 26.0, max_levels=4)
        self.assertEqual([h.text for h in sec2], ["Chapter 1", "Section 1.2"])


class TestStickyScrollAndScrollToTopUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def _build_long_doc(self) -> str:
        lines = [
            "# Introduction",
            "```python",
            "# Not a markdown heading",
            "x = 1",
            "```",
        ]
        lines.extend(f"Intro paragraph line {i}" for i in range(40))
        lines.append("## Architecture")
        lines.extend(f"Architecture paragraph line {i}" for i in range(40))
        lines.append("### Details")
        lines.extend(f"Details paragraph line {i}" for i in range(60))
        return "\n".join(lines)

    def test_title_scrolls_away_sticky_headings_jump_and_scroll_to_top(self) -> None:
        panel = EditorPanel()
        panel.resize(800, 500)
        panel.show()
        panel.title_edit.setText("My Long Document")
        panel.editor.setPlainText(self._build_long_doc())
        QApplication.processEvents()

        # At top: title visible, sticky scroll hidden, scroll-to-top hidden
        self.assertEqual(panel.editor.verticalScrollBar().value(), 0)
        self.assertTrue(panel.title_edit.isVisible())
        self.assertFalse(panel.editor.sticky_scroll.isVisible())
        self.assertFalse(panel.editor.scroll_to_top_btn.isVisible())

        # Scroll deep into ### Details
        vbar = panel.editor.verticalScrollBar()
        vbar.setValue(int(vbar.maximum() * 0.75))
        QApplication.processEvents()

        # Title scrolled away, sticky scroll shows [Introduction, Architecture, Details], button visible
        self.assertFalse(panel.title_edit.isVisible())
        self.assertTrue(panel.editor.sticky_scroll.isVisible())
        self.assertTrue(panel.editor.scroll_to_top_btn.isVisible())

        btns = panel.editor.sticky_scroll.findChildren(QPushButton)
        labels = [b.text().strip() for b in btns]
        self.assertEqual(labels, ["Introduction", "Architecture", "Details"])
        self.assertNotIn("Not a markdown heading", labels)

        # Clicking "Architecture" jumps to Architecture heading centered in viewport, cursor at end of line
        btns[1].click()
        QApplication.processEvents()
        cur = panel.editor.textCursor()
        self.assertEqual(cur.block().text(), "## Architecture")
        self.assertEqual(cur.positionInBlock(), len("## Architecture"))
        heading_y = panel.editor.cursorRect(cur).top()
        vp_h = panel.editor.viewport().height()
        self.assertGreater(heading_y, panel.editor.sticky_scroll.height())
        self.assertLessEqual(heading_y, vp_h * 0.5)

        # Disable sticky scroll via setting
        cfg = AppSettings()
        cfg.editor.sticky_scroll = False
        panel.apply_config(cfg)
        QApplication.processEvents()
        self.assertFalse(panel.editor.sticky_scroll.isVisible())

        # Click floating Scroll-to-Top button -> animates back to 0
        vbar.setValue(600)
        QApplication.processEvents()
        self.assertTrue(panel.editor.scroll_to_top_btn.isVisible())
        panel.editor.scroll_to_top_btn.click()
        QTest.qWait(260)
        self.assertEqual(vbar.value(), 0)
        self.assertTrue(panel.title_edit.isVisible())

        panel.deleteLater()

    def test_config_sticky_scroll_default_and_roundtrip(self) -> None:
        self.assertTrue(AppSettings().editor.sticky_scroll)
        disabled = AppSettings.from_dict({"editor": {"sticky_scroll": False}})
        self.assertFalse(disabled.editor.sticky_scroll)

    def test_settings_dialog_toggles_breadcrumbs_and_sticky_scroll(self) -> None:
        import tempfile
        from pathlib import Path
        from core.config import ConfigManager
        from ui.settings_dialog import ModernSettingsDialog

        with tempfile.TemporaryDirectory() as tmp:
            cfg = ConfigManager(config_file=Path(tmp) / "settings.json")
            dlg = ModernSettingsDialog(cfg)
            dlg._on_breadcrumbs_toggled(False)
            dlg._on_sticky_scroll_toggled(False)
            self.assertFalse(cfg.settings.editor.show_breadcrumbs)
            self.assertFalse(cfg.settings.editor.sticky_scroll)
            dlg._on_breadcrumbs_toggled(True)
            dlg._on_sticky_scroll_toggled(True)
            self.assertTrue(cfg.settings.editor.show_breadcrumbs)
            self.assertTrue(cfg.settings.editor.sticky_scroll)
            dlg.deleteLater()


if __name__ == "__main__":
    unittest.main()
