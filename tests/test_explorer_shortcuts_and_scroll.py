import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QAbstractItemView, QApplication, QTreeWidgetItem

from core.config import ConfigManager
from ui.explorer_sidebar import ExplorerSidebar
from ui.main_window import MainWindow


class TestExplorerShortcutsAndScroll(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv)

    def test_explorer_bottom_overscroll_reaches_mid_screen(self) -> None:
        sidebar = ExplorerSidebar()
        sidebar.resize(260, 300)
        sidebar.show()
        for i in range(25):
            QTreeWidgetItem(sidebar.tree_widget, [f"Folder {i}"])
        self.app.processEvents()

        tree = sidebar.tree_widget
        self.assertEqual(tree.verticalScrollMode(), QAbstractItemView.ScrollMode.ScrollPerPixel)
        tree.updateGeometries()
        self.app.processEvents()

        vsb = tree.verticalScrollBar()
        self.assertGreater(vsb.maximum(), 0)
        vsb.setValue(vsb.maximum())
        self.app.processEvents()

        last_item = tree.topLevelItem(tree.topLevelItemCount() - 1)
        last_rect = tree.visualItemRect(last_item)
        vp_h = tree.viewport().height()
        # Last item should be scrolled up to roughly the vertical middle of the viewport
        self.assertLessEqual(last_rect.bottom(), vp_h // 2 + 25)
        sidebar.close()

    def test_main_window_explorer_shortcuts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "FolderA").mkdir()
            (root / "FolderA" / "note1.md").write_text("# Note 1\n", encoding="utf-8")
            (root / "FolderB").mkdir()
            (root / "FolderB" / "note2.md").write_text("# Note 2\n", encoding="utf-8")

            cfg_mgr = ConfigManager()
            cfg = cfg_mgr.load()
            cfg.vault_path = str(root)
            cfg.layout.folders_visible = True
            cfg.layout.unified_sidebar_width = 240

            with patch.object(ConfigManager, "load", return_value=cfg), patch.object(
                ConfigManager, "save"
            ):
                win = MainWindow()
                win.resize(1100, 700)
                win.show()
                self.app.processEvents()

                # Verify registered shortcut sequences
                seqs = {sc.key().toString() for sc in win._registered_shortcuts}
                self.assertIn("Ctrl+E", seqs)
                self.assertIn("Ctrl+Shift+E", seqs)
                self.assertIn("Ctrl+Left", seqs)

                # Ctrl+Left collapses all when Explorer is visible regardless of focus
                win.editor.editor.setFocus()
                self.app.processEvents()
                with patch.object(win.explorer_sidebar, "toggle_collapse_all_folders") as mock_toggle:
                    win._on_toggle_collapse_all_folders()
                    mock_toggle.assert_called_once()

                # Ctrl+Left does nothing when Explorer is hidden
                win.config.layout.folders_visible = False
                win.splitter.setSizes([0, 1100, 0])
                self.app.processEvents()
                with patch.object(win.explorer_sidebar, "toggle_collapse_all_folders") as mock_toggle:
                    win._on_toggle_collapse_all_folders()
                    mock_toggle.assert_not_called()

                # Ctrl+E reveals Explorer and focuses tree_widget
                win._on_focus_explorer()
                self.app.processEvents()
                self.assertTrue(win.config.layout.folders_visible)
                self.assertTrue(win.explorer_sidebar.tree_widget.hasFocus())

                win.close()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
