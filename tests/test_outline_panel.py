"""Tests for pure outline tree helpers, OutlinePanel widget, and MainWindow right sidebar toggle."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from core.storage import StorageManager
from ui.main_window import MainWindow
from ui.outline_panel import OutlinePanel
from utils.outline import build_outline_tree, filter_outline_tree, find_active_heading_block
from utils.sticky_scroll import HeadingEntry


class TestOutlinePanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_build_and_filter_outline_tree_and_active_heading(self) -> None:
        headings = [
            HeadingEntry(0, 1, "Title", 0.0),
            HeadingEntry(3, 2, "Section A", 100.0),
            HeadingEntry(6, 4, "Deep Sub", 200.0),
            HeadingEntry(10, 2, "Calculus", 300.0),
        ]
        tree = build_outline_tree(headings)
        self.assertEqual(len(tree), 1)
        self.assertEqual(tree[0].text, "Title")
        self.assertEqual([c.text for c in tree[0].children], ["Section A", "Calculus"])
        self.assertEqual(tree[0].children[0].children[0].text, "Deep Sub")

        filtered = filter_outline_tree(tree, "calc")
        self.assertEqual(len(filtered), 1)
        self.assertEqual([c.text for c in filtered[0].children], ["Calculus"])

        self.assertEqual(find_active_heading_block(headings, 8), 6)
        self.assertEqual(find_active_heading_block(headings, 12), 10)

    def test_outline_panel_renders_filters_and_emits_heading_click(self) -> None:
        panel = OutlinePanel()
        headings = [
            HeadingEntry(0, 1, "Intro", 0.0),
            HeadingEntry(4, 2, "Tables", 100.0),
            HeadingEntry(8, 2, "Calculus", 200.0),
        ]
        panel.set_headings(headings)
        self.assertEqual(panel.tree.topLevelItemCount(), 1)
        self.assertEqual(panel.tree.topLevelItem(0).childCount(), 2)

        panel.set_active_block(9)
        self.assertEqual(panel._active_heading_block, 8)

        clicked: list[int] = []
        panel.heading_clicked.connect(clicked.append)
        calc_item = panel._item_by_block[8]
        panel._on_item_clicked(calc_item, 0)
        self.assertEqual(clicked, [8])

        panel.btn_search.click()
        self.assertFalse(panel.filter_input.isHidden())
        panel.filter_input.setText("Tables")
        self.assertEqual(panel.tree.topLevelItem(0).childCount(), 1)
        panel.deleteLater()

        from utils.icons import create_right_sidebar_icon
        ico = create_right_sidebar_icon("#8e8e93", size=15)
        self.assertFalse(ico.pixmap(15, 15).isNull())

    def test_main_window_outline_button_toggles_right_sidebar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = StorageManager(root_dir=Path(tmp))
            window = MainWindow(storage_manager=storage)
            window.resize(1200, 700)
            window.show()

            window.editor.editor.setPlainText("# Root\n\n## Alpha\n\n## Beta\n")
            window.editor.outline_btn.click()

            deadline = time.time() + 1.0
            while window._active_pane_anim is not None and time.time() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)

            self.assertGreaterEqual(window.splitter.sizes()[2], 240)
            self.assertIs(window.right_sidebar.currentWidget(), window.outline_panel)
            self.assertEqual(window.outline_panel.tree.topLevelItemCount(), 1)

            # Clicking an outline heading jumps cursor without crashing
            beta_item = window.outline_panel._item_by_block[4]
            window.outline_panel._on_item_clicked(beta_item, 0)
            self.assertEqual(window.editor.editor.textCursor().blockNumber(), 4)

            # Switching between notes/tabs updates outline headings live
            p1 = Path(tmp) / "First.md"
            p1.write_text("# First Top\n\n## First Sub\n", encoding="utf-8")
            p2 = Path(tmp) / "Second.md"
            p2.write_text("# Second Top\n\n## Second A\n\n## Second B\n", encoding="utf-8")
            window.editor.tab_bar.open_tab(p1, "First")
            window._on_tab_activated(p1)
            self.assertIn(0, window.outline_panel._item_by_block)
            self.assertEqual(window.outline_panel._item_by_block[0].text(0), "First Top")

            window.editor.tab_bar.open_tab(p2, "Second")
            window._on_tab_activated(p2)
            self.assertEqual(window.outline_panel._item_by_block[0].text(0), "Second Top")
            self.assertEqual(window.outline_panel.tree.topLevelItem(0).childCount(), 2)

            # Clicking again collapses right sidebar
            window.editor.outline_btn.click()
            deadline = time.time() + 1.0
            while window._active_pane_anim is not None and time.time() < deadline:
                QApplication.processEvents()
                time.sleep(0.01)
            self.assertEqual(window.splitter.sizes()[2], 0)

            window.close()


if __name__ == "__main__":
    unittest.main()
