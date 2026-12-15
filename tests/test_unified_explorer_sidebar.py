"""Tests for unified VS Code-style ExplorerSidebar and dual sidebar layout switching."""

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
from ui.explorer_sidebar import ExplorerSidebar, ROLE_KIND, ROLE_PATH
from ui.main_window import MainWindow


class TestUnifiedExplorerSidebar(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_config_persists_sidebar_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "settings.json"
            mgr = ConfigManager(config_file=cfg_path)
            self.assertEqual(mgr.settings.layout.sidebar_layout, "two_pane")

            mgr.update_layout(sidebar_layout="unified_tree", unified_sidebar_width=310)
            reloaded = ConfigManager(config_file=cfg_path)
            self.assertEqual(reloaded.settings.layout.sidebar_layout, "unified_tree")
            self.assertEqual(reloaded.settings.layout.unified_sidebar_width, 310)

    def test_explorer_tree_population_filter_and_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "Projects"
            sub = proj / "Alpha"
            sub.mkdir(parents=True)

            root_note_p = root / "Inbox.md"
            sub_note_p = sub / "Spec.md"
            root_note_p.write_text("# Inbox\n", encoding="utf-8")
            sub_note_p.write_text("# Spec\n", encoding="utf-8")

            notes = [Note.from_file(root_note_p), Note.from_file(sub_note_p)]
            notes = [n for n in notes if n is not None]

            explorer = ExplorerSidebar()
            explorer.set_root_dir(root)
            explorer.set_collapsed_folders(["Projects", "Projects/Alpha"])
            explorer.set_data([proj, sub], notes)

            self.assertEqual(explorer.tree_widget.topLevelItemCount(), 2)
            top_folder = explorer.tree_widget.topLevelItem(0)
            top_note = explorer.tree_widget.topLevelItem(1)
            self.assertEqual(top_folder.data(0, ROLE_KIND), "folder")
            self.assertEqual(top_note.data(0, ROLE_KIND), "note")
            self.assertFalse(top_folder.isExpanded())

            # Selecting nested note reveals and expands its ancestor folders
            explorer.select_note_by_path(str(sub_note_p), emit_signal=False)
            self.assertTrue(top_folder.isExpanded())
            self.assertTrue(top_folder.child(0).isExpanded())
            cur = explorer.tree_widget.currentItem()
            self.assertIsNotNone(cur)
            self.assertEqual(cur.data(0, ROLE_PATH), sub_note_p)

            # Inline filter hides non-matching items
            explorer.filter_input.setText("Spec")
            self.assertEqual(explorer.tree_widget.topLevelItemCount(), 1)
            self.assertEqual(explorer.tree_widget.topLevelItem(0).text(0), "Projects")

    def test_main_window_switches_between_two_pane_and_unified_tree(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = StorageManager(root_dir=Path(tmp))
            win = MainWindow(storage_manager=storage)
            try:
                self.assertIs(win.left_sidebar_stack.currentWidget(), win.sidebar)
                self.assertFalse(win.note_list.isHidden())

                win.config_manager.update_layout(sidebar_layout="unified_tree")
                win.apply_sidebar_layout("unified_tree")
                self.assertIs(win.left_sidebar_stack.currentWidget(), win.explorer_sidebar)
                self.assertTrue(win.note_list.isHidden())

                win.config_manager.update_layout(sidebar_layout="two_pane")
                win.apply_sidebar_layout("two_pane")
                self.assertIs(win.left_sidebar_stack.currentWidget(), win.sidebar)
                self.assertFalse(win.note_list.isHidden())
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
