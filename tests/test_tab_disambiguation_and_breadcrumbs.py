"""Tests for VS Code-style tab disambiguation and editor breadcrumb bar."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from core.config import AppSettings
from ui.breadcrumb_bar import BreadcrumbBar
from ui.tab_bar import EditorTabBar
from utils.path_display import build_breadcrumb_segments, compute_tab_disambiguations


class TestPathDisplayHelpers(unittest.TestCase):
    def test_unique_titles_have_empty_hints(self) -> None:
        root = Path("/vault")
        entries = [
            (root / "alpha.md", "alpha"),
            (root / "sub" / "beta.md", "beta"),
        ]
        self.assertEqual(compute_tab_disambiguations(entries, root_dir=root), ["", ""])

    def test_duplicate_titles_use_root_dot_slash_and_folder_name(self) -> None:
        root = Path("/vault")
        entries = [
            (root / "website" / "Main.md", "Main"),
            (root / "Main.md", "Main"),
        ]
        self.assertEqual(
            compute_tab_disambiguations(entries, root_dir=root),
            ["website", "./"],
        )

    def test_nested_duplicate_folders_expand_until_unique(self) -> None:
        root = Path("/vault")
        entries = [
            (root / "work" / "docs" / "notes.md", "notes"),
            (root / "personal" / "docs" / "notes.md", "notes"),
        ]
        self.assertEqual(
            compute_tab_disambiguations(entries, root_dir=root),
            ["work/docs", "personal/docs"],
        )

    def test_build_breadcrumb_segments_inside_vault(self) -> None:
        root = Path("/tmp/my_vault")
        note = root / "work" / "2026" / "plan.md"
        segs = build_breadcrumb_segments(note, root_dir=root)
        self.assertEqual(
            [(lbl, p.name) for lbl, p in segs],
            [("my_vault", "my_vault"), ("work", "work"), ("2026", "2026"), ("plan.md", "plan.md")],
        )


class TestTabBarAndBreadcrumbsUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_tab_bar_updates_hints_on_open_and_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "website").mkdir()
            p1 = root / "Main.md"
            p2 = root / "website" / "Main.md"
            p1.write_text("# Root", encoding="utf-8")
            p2.write_text("# Web", encoding="utf-8")

            bar = EditorTabBar()
            bar.set_root_dir(root)
            bar.open_tab(p1, "Main")
            self.assertEqual(bar.tab_bar.tabText(0), "Main")
            self.assertEqual(bar.tab_disambiguation_hint(0), "")

            bar.open_tab(p2, "Main")
            self.assertEqual(bar.tab_bar.tabText(0), "Main")
            self.assertEqual(bar.tab_bar.tabText(1), "Main")
            self.assertEqual(bar.tab_disambiguation_hint(0), "./")
            self.assertEqual(bar.tab_disambiguation_hint(1), "website")

            bar.close_tab(p2)
            self.assertEqual(bar.tab_bar.tabText(0), "Main")
            self.assertEqual(bar.tab_disambiguation_hint(0), "")
            bar.deleteLater()

    def test_long_tab_title_shows_full_name_up_to_255_chars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            long_title = "From Tap to Electron The Complete Physics Journey Inside Your Computer"
            very_long = "A" * 280
            p1 = root / "long.md"
            p2 = root / "vlong.md"
            p1.write_text("# 1", encoding="utf-8")
            p2.write_text("# 2", encoding="utf-8")

            bar = EditorTabBar()
            bar.set_root_dir(root)
            bar.open_tab(p1, long_title)
            bar.open_tab(p2, very_long)

            self.assertEqual(bar.tab_bar.tabText(0), long_title)
            self.assertEqual(len(bar.tab_bar.tabText(1)), 255)
            self.assertTrue(bar.tab_bar.tabText(1).endswith("..."))
            self.assertGreater(bar.tab_bar.tabSizeHint(0).width(), 300)
            self.assertEqual(bar.tab_bar.height(), 36)
            bar.deleteLater()

    def test_long_folder_hint_is_not_truncated_under_short_title(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "FULLGAME").mkdir()
            (root / "ADVENTUREMODE").mkdir()
            p1 = root / "FULLGAME" / "Bugs.md"
            p2 = root / "ADVENTUREMODE" / "Bugs.md"
            p1.write_text("# 1", encoding="utf-8")
            p2.write_text("# 2", encoding="utf-8")

            bar = EditorTabBar()
            bar.set_root_dir(root)
            bar.open_tab(p1, "Bugs")
            bar.open_tab(p2, "Bugs")

            from PyQt6.QtCore import Qt
            from PyQt6.QtGui import QFont, QFontMetrics
            from PyQt6.QtWidgets import QStyle, QStyleOptionTab

            base_font = QFont(bar.tab_bar.font())
            base_font.setPixelSize(12)
            hint_font = QFont(bar.tab_bar.font())
            hint_font.setPixelSize(10)
            needed_w = (
                QFontMetrics(base_font).horizontalAdvance("Bugs")
                + 5
                + QFontMetrics(hint_font).horizontalAdvance("ADVENTUREMODE")
            )

            bar.resize(800, 34)
            bar.show()
            QApplication.processEvents()

            opt = QStyleOptionTab()
            bar.tab_bar.initStyleOption(opt, 1)
            text_rect = bar.tab_bar.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, opt, bar.tab_bar)
            self.assertGreaterEqual(text_rect.width(), needed_w)
            self.assertEqual(bar.tab_disambiguation_hint(1), "ADVENTUREMODE")
            bar.deleteLater()

    def test_newly_opened_fourth_duplicate_tab_gets_full_width_immediately(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folders = ["ADVENTUREMODE", "FULLGAME", "CLASSICMODE", "OCDMODE"]
            paths = []
            for f in folders:
                (root / f).mkdir()
                p = root / f / "Bugs.md"
                p.write_text("# Bugs", encoding="utf-8")
                paths.append(p)

            bar = EditorTabBar()
            bar.set_root_dir(root)
            bar.resize(900, 34)
            bar.show()
            for p in paths:
                bar.open_tab(p, "Bugs", activate=True)
            QApplication.processEvents()

            for i in range(4):
                self.assertGreaterEqual(
                    bar.tab_bar.tabRect(i).width(),
                    bar.tab_bar.tabSizeHint(i).width(),
                )
            bar.deleteLater()

    def test_breadcrumb_bar_visibility_and_folder_click(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sub = root / "projects"
            sub.mkdir()
            note = sub / "roadmap.md"
            note.write_text("# Roadmap", encoding="utf-8")

            bc = BreadcrumbBar()
            clicked: list[Path] = []
            bc.folder_clicked.connect(clicked.append)

            bc.set_path(note, root_dir=root)
            self.assertTrue(bc.isVisibleTo(bc) or not bc.isHidden())

            bc.set_enabled_by_setting(False)
            self.assertTrue(bc.isHidden())

            bc.set_enabled_by_setting(True)
            self.assertFalse(bc.isHidden())

            # Click the "projects" segment button
            buttons = bc.findChildren(type(bc.findChildren(object)[0])) if False else []
            from PyQt6.QtWidgets import QPushButton

            buttons = bc.findChildren(QPushButton)
            self.assertEqual([b.text() for b in buttons], [root.name, "projects"])
            buttons[1].click()
            self.assertEqual(clicked, [sub.resolve()])
            bc.deleteLater()

    def test_config_show_breadcrumbs_default_and_roundtrip(self) -> None:
        default_cfg = AppSettings()
        self.assertTrue(default_cfg.editor.show_breadcrumbs)

        disabled_cfg = AppSettings.from_dict({"editor": {"show_breadcrumbs": False}})
        self.assertFalse(disabled_cfg.editor.show_breadcrumbs)


if __name__ == "__main__":
    unittest.main()
