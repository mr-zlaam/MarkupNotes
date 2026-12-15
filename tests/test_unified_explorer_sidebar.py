"""Tests for unified VS Code-style ExplorerSidebar and dual sidebar layout switching."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEvent, QPointF, Qt
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication

from core.config import ConfigManager
from core.note import Note
from core.storage import StorageManager
from ui.explorer_sidebar import ExplorerSidebar, ROLE_KIND, ROLE_PATH
from ui.main_window import MainWindow
from utils.icons import create_file_plus_icon, create_folder_plus_icon


class TestUnifiedExplorerSidebar(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_config_persists_unified_sidebar_width(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "settings.json"
            mgr = ConfigManager(config_file=cfg_path)
            self.assertEqual(mgr.settings.layout.unified_sidebar_width, 260)

            mgr.update_layout(unified_sidebar_width=310)
            reloaded = ConfigManager(config_file=cfg_path)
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

    def test_main_window_uses_unified_explorer_3pane_splitter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = StorageManager(root_dir=Path(tmp))
            cfg = ConfigManager(config_file=Path(tmp) / ".cfg.json")
            win = MainWindow(storage_manager=storage, config_manager=cfg)
            try:
                self.assertEqual(win.splitter.count(), 3)
                self.assertIs(win.splitter.widget(0), win.explorer_sidebar)
                self.assertIs(win.splitter.widget(1), win.editor)
                self.assertIs(win.splitter.widget(2), win.right_sidebar)
            finally:
                win.close()

    def test_empty_space_deselects_and_multi_select_batch_delete(self) -> None:
        self.assertFalse(create_file_plus_icon().pixmap(15, 15).isNull())
        self.assertFalse(create_folder_plus_icon().pixmap(15, 15).isNull())

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            f1 = root / "FolderA"
            f1.mkdir()
            n1 = f1 / "One.md"
            n2 = root / "Two.md"
            n3 = root / "Three.md"
            for p in (n1, n2, n3):
                p.write_text(f"# {p.stem}\n", encoding="utf-8")

            cfg = ConfigManager(config_file=root / ".cfg.json")
            cfg.settings.general.confirm_delete = False
            win = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=cfg)
            win.resize(1100, 700)
            win.show()
            QApplication.processEvents()
            try:
                exp = win.explorer_sidebar
                # Select FolderA -> target folder for creation is FolderA
                f1_item = exp._find_item("folder", f1)
                self.assertIsNotNone(f1_item)
                exp.tree_widget.setCurrentItem(f1_item)
                exp._active_folder_target = f1
                self.assertEqual(exp._resolve_target_folder_for_creation(), f1)

                # Click empty space below items -> clears selection & resets target to root (None)
                empty_pt = QPointF(20.0, float(exp.tree_widget.viewport().height() - 10))
                exp.tree_widget.mousePressEvent(
                    QMouseEvent(
                        QEvent.Type.MouseButtonPress,
                        empty_pt,
                        Qt.MouseButton.LeftButton,
                        Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier,
                    )
                )
                self.assertEqual(exp.tree_widget.selectedItems(), [])
                self.assertIsNone(exp._resolve_target_folder_for_creation())

                # Creating a new folder immediately selects and focuses it in ExplorerSidebar
                win._on_create_folder("NewSub")
                QApplication.processEvents()
                new_dir = root / "NewSub"
                self.assertTrue(new_dir.is_dir())
                cur_it = exp.tree_widget.currentItem()
                self.assertIsNotNone(cur_it)
                self.assertEqual(cur_it.data(0, ROLE_PATH), new_dir)
                self.assertTrue(cur_it.isSelected())
                self.assertEqual(exp._resolve_target_folder_for_creation(), new_dir)

                # Multi-select Two.md and Three.md and batch delete them
                it2 = exp._find_item("note", n2)
                it3 = exp._find_item("note", n3)
                assert it2 is not None and it3 is not None
                it2.setSelected(True)
                it3.setSelected(True)
                exp._trigger_delete_selected()
                QApplication.processEvents()
                self.assertFalse(n2.exists())
                self.assertFalse(n3.exists())
                self.assertTrue(n1.exists())
            finally:
                win.close()

    def test_tree_not_rebuilt_on_theme_change_typing_or_git_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "notes"
            folder = root / "Work"
            folder.mkdir(parents=True)
            note_p = folder / "Doc.md"
            note_p.write_text("# Doc\n\nBody", encoding="utf-8")

            cfg = ConfigManager(config_file=Path(tmp) / "settings.json")
            win = MainWindow(storage_manager=StorageManager(root_dir=root), config_manager=cfg)
            try:
                exp = win.explorer_sidebar
                top_before = exp.tree_widget.topLevelItem(0)
                self.assertIsNotNone(top_before)

                # 1. Live theme toggle preserves exact QTreeWidgetItem instances
                win._on_toggle_theme_mode()
                self.assertIs(exp.tree_widget.topLevelItem(0), top_before)

                # 2. Saving / external directory change without structural change preserves tree
                win._on_external_change(str(folder))
                self.assertIs(exp.tree_widget.topLevelItem(0), top_before)

                # 3. Git sync completion without structural change preserves tree
                win._on_sync_completed(True, "Synced")
                self.assertIs(exp.tree_widget.topLevelItem(0), top_before)
            finally:
                win.close()


if __name__ == "__main__":
    unittest.main()
