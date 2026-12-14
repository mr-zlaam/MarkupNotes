"""Unit tests for global full-text vault search (ripgrep + Python fallback) and GlobalSearchDialog."""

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
from core.storage import StorageManager
from ui.global_search_dialog import GlobalSearchDialog
from ui.main_window import MainWindow
from utils.vault_search import (
    find_ripgrep_binary,
    search_vault,
    search_vault_python,
    search_vault_with_rg,
)

app = QApplication.instance() or QApplication([])


class TestGlobalVaultSearch(unittest.TestCase):
    """Verify ripgrep & Python fallback search engines, GlobalSearchDialog, and jump-to-line."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.vault = self.root / "vault"
        (self.vault / "Work").mkdir(parents=True)
        (self.vault / ".trash").mkdir(parents=True)
        (self.vault / ".markup-notes").mkdir(parents=True)
        (self.vault / "Work" / "images").mkdir(parents=True)

        (self.vault / "Alpha.md").write_text(
            "# Alpha\nFirst line\nFind the QuantumFlux token here.\nLast line\n",
            encoding="utf-8",
        )
        (self.vault / "Work" / "Spec.md").write_text(
            "# Spec\nAnother quantumflux mention in lowercase.\n",
            encoding="utf-8",
        )
        # Ignored locations must NEVER appear in results
        (self.vault / ".trash" / "Deleted.md").write_text("QuantumFlux in trash\n", encoding="utf-8")
        (self.vault / ".markup-notes" / "settings.json").write_text('{"q": "QuantumFlux"}\n', encoding="utf-8")
        (self.vault / "Work" / "images" / "note.txt").write_text("QuantumFlux in images\n", encoding="utf-8")

    def tearDown(self) -> None:
        app.processEvents()
        self.tmp.cleanup()

    def test_python_and_ripgrep_search_engines_match_identically_and_skip_hidden_dirs(self) -> None:
        """Both Python fallback and ripgrep return matching Markdown lines and ignore .trash/.markup-notes."""
        py_matches, py_err = search_vault_python(self.vault, "quantumflux")
        self.assertIsNone(py_err)
        self.assertEqual(len(py_matches), 2)
        self.assertEqual({m.note_title for m in py_matches}, {"Alpha", "Spec"})

        # Case-sensitive search matches only Alpha.md
        py_case, _ = search_vault_python(self.vault, "QuantumFlux", case_sensitive=True)
        self.assertEqual([m.note_title for m in py_case], ["Alpha"])
        self.assertEqual(py_case[0].line_number, 3)

        # Regex search
        py_regex, _ = search_vault_python(self.vault, r"Quantum\w+", use_regex=True, case_sensitive=True)
        self.assertEqual(len(py_regex), 1)
        self.assertEqual(py_regex[0].line_number, 3)

        # Invalid regex returns clean error message without crashing
        _, bad_err = search_vault_python(self.vault, "[unclosed", use_regex=True)
        self.assertIsNotNone(bad_err)
        self.assertIn("Invalid regex", bad_err)

        # If ripgrep is installed on this machine, verify rg path produces identical results
        if find_ripgrep_binary():
            rg_matches, rg_err = search_vault_with_rg(self.vault, "quantumflux")
            self.assertIsNone(rg_err)
            self.assertEqual({m.note_title for m in rg_matches}, {"Alpha", "Spec"})
            rg_case, _ = search_vault_with_rg(self.vault, "QuantumFlux", case_sensitive=True)
            self.assertEqual([m.note_title for m in rg_case], ["Alpha"])
            self.assertEqual(rg_case[0].line_number, 3)

        # Unified search_vault entrypoint works cleanly
        all_matches, err = search_vault(self.vault, "QuantumFlux")
        self.assertIsNone(err)
        self.assertEqual(len(all_matches), 2)

    def test_global_search_dialog_and_main_window_jump_to_matched_line(self) -> None:
        """Selecting a match in GlobalSearchDialog opens the note in a tab and selects the exact line."""
        cfg = ConfigManager(config_file=self.root / "settings.json")
        win = MainWindow(storage_manager=StorageManager(self.vault), config_manager=cfg)
        win.resize(1100, 700)
        win.show()
        app.processEvents()

        try:
            self.assertTrue(hasattr(win.editor, "global_search_btn"))

            dlg = GlobalSearchDialog(self.vault, parent=win)
            self.assertFalse(dlg.isWindow())  # In-window overlay, never a separate OS window
            selected_payloads: list[tuple[Path, int, int, int]] = []
            dlg.match_selected.connect(
                lambda p, ln, col, mlen: selected_payloads.append((p, ln, col, mlen))
            )

            # Simulate async results arriving for 'QuantumFlux' (case-sensitive)
            matches, _ = search_vault(self.vault, "QuantumFlux", case_sensitive=True)
            dlg._generation_id = 1
            dlg._on_results_ready(1, matches, "")
            self.assertEqual(dlg.results_list.count(), 1)

            # Press Enter in search_input -> emits match_selected
            enter_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            dlg.eventFilter(dlg.search_input, enter_ev)
            self.assertEqual(len(selected_payloads), 1)
            path, line_num, col, mlen = selected_payloads[0]

            # MainWindow opens the matched note in a tab and jumps directly to line 3
            win._on_global_search_match_selected(path, line_num, col, mlen)
            app.processEvents()
            self.assertEqual(win._current_note.path, path)
            self.assertEqual(win.editor.tab_bar.current_path(), path)
            self.assertEqual(win.editor.editor.textCursor().blockNumber(), 2)  # 0-based for line 3
            self.assertEqual(win.editor.editor.textCursor().selectedText(), "QuantumFlux")

            dlg.deleteLater()
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_global_search_replace_single_and_replace_all_reloads_open_note(self) -> None:
        """Verify Replace, Replace All, regex capture groups, and MainWindow reload of modified note."""
        from utils.vault_search import replace_in_vault, replace_single_match

        # 1. Single match replace on Alpha.md line 3
        alpha = self.vault / "Alpha.md"
        spec = self.vault / "Work" / "Spec.md"
        matches, _ = search_vault_python(self.vault, "QuantumFlux", case_sensitive=True)
        self.assertEqual(len(matches), 1)
        ok, err = replace_single_match(
            matches[0].path,
            matches[0].line_number,
            matches[0].column,
            matches[0].match_len,
            "HyperDrive",
        )
        self.assertTrue(ok, err)
        self.assertIn("HyperDrive", alpha.read_text(encoding="utf-8"))
        self.assertIn("quantumflux", spec.read_text(encoding="utf-8"))

        # 2. Replace All across multiple notes via GlobalSearchDialog + MainWindow reload
        alpha.write_text("# Alpha\nToken QuantumFlux here.\n", encoding="utf-8")
        cfg = ConfigManager(config_file=self.root / "settings.json")
        win = MainWindow(storage_manager=StorageManager(self.vault), config_manager=cfg)
        win.resize(1100, 700)
        win.show()
        app.processEvents()

        try:
            from core.note import Note
            win._on_note_selected(Note.from_file(alpha))
            app.processEvents()

            dlg = GlobalSearchDialog(self.vault, parent=win)
            dlg.vault_modified.connect(win._on_global_replace_completed)
            dlg.toggle_replace_btn.setChecked(True)
            self.assertFalse(dlg.replace_row_widget.isHidden())

            dlg.search_input.setText("quantumflux")
            dlg.replace_input.setText("WarpCore")
            all_matches, _ = search_vault_python(self.vault, "quantumflux")
            dlg._generation_id = 1
            dlg._on_results_ready(1, all_matches, "")
            self.assertEqual(dlg.results_list.count(), 2)

            dlg._on_replace_all(skip_confirm=True)
            app.processEvents()

            self.assertIn("WarpCore", alpha.read_text(encoding="utf-8"))
            self.assertIn("WarpCore", spec.read_text(encoding="utf-8"))
            # Open editor automatically reloaded Alpha.md from disk
            self.assertIn("WarpCore", win.editor.get_content())

            # 3. Regex replacement with capture group
            cnt, files_cnt, _, r_err = replace_in_vault(
                [alpha],
                r"(Warp)(Core)",
                r"\2-\1",
                use_regex=True,
                case_sensitive=True,
            )
            self.assertIsNone(r_err)
            self.assertEqual((cnt, files_cnt), (1, 1))
            self.assertIn("Core-Warp", alpha.read_text(encoding="utf-8"))

            dlg.deleteLater()
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_ctrl_p_quick_open_fuzzy_ranking_and_opening_note_in_tab(self) -> None:
        """Verify Ctrl+P QuickOpenDialog fuzzy matching, open-tab boosting, and opening selected note."""
        from ui.quick_open_dialog import QuickOpenDialog
        from utils.vault_search import fuzzy_match_score, list_vault_markdown_files, rank_vault_files

        # 1. Fuzzy matcher ranks exact/prefix matches highest and supports subsequence queries
        self.assertIsNotNone(fuzzy_match_score("ws", "Work/Spec.md"))
        self.assertIsNone(fuzzy_match_score("zzz", "Alpha.md"))

        files = list_vault_markdown_files(self.vault)
        titles = {t for _, _, t in files}
        self.assertEqual(titles, {"Alpha", "Spec"})  # .trash and .markup-notes excluded

        spec_path = self.vault / "Work" / "Spec.md"
        ranked = rank_vault_files(files, "", open_tab_paths={spec_path})
        self.assertEqual(ranked[0].note_title, "Spec")
        self.assertTrue(ranked[0].is_open)

        # 2. QuickOpenDialog keyboard Enter opens matched note in MainWindow tab
        cfg = ConfigManager(config_file=self.root / "settings.json")
        win = MainWindow(storage_manager=StorageManager(self.vault), config_manager=cfg)
        win.resize(1100, 700)
        win.show()
        app.processEvents()
        try:
            dlg = QuickOpenDialog(self.vault, open_tab_paths=set(), parent=win)
            self.assertFalse(dlg.isWindow())  # In-window overlay, never a separate OS window
            dlg.file_selected.connect(win._on_quick_open_file_selected)
            dlg.search_input.setText("spc")
            app.processEvents()
            self.assertEqual(dlg.results_list.count(), 1)

            enter_ev = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier)
            dlg.eventFilter(dlg.search_input, enter_ev)
            app.processEvents()

            self.assertEqual(win._current_note.path, spec_path)
            self.assertEqual(win.editor.tab_bar.current_path(), spec_path)
            dlg.deleteLater()

            # Escape via MainWindow shortcut dismisses both GlobalSearchDialog and QuickOpenDialog overlays
            win._on_global_search(replace_mode=False)
            app.processEvents()
            self.assertIsNotNone(win._active_search_overlay)
            self.assertTrue(win._active_search_overlay.isVisible())
            win._on_escape_pressed()
            app.processEvents()
            self.assertIsNone(win._active_search_overlay)

            win._on_quick_open()
            app.processEvents()
            self.assertIsNotNone(win._active_search_overlay)
            self.assertTrue(win._active_search_overlay.isVisible())
            win._on_escape_pressed()
            app.processEvents()
            self.assertIsNone(win._active_search_overlay)
        finally:
            win.close()
            win.deleteLater()
            app.processEvents()

    def test_alt_d_live_themes_open_quick_open_and_global_search_overlays(self) -> None:
        """Pressing Alt+D while QuickOpenDialog or GlobalSearchDialog is open refreshes its theme live."""
        from ui.theme import DARK_PALETTE, LIGHT_PALETTE, set_active_theme

        cfg = ConfigManager(config_file=self.root / "settings_theme.json")
        cfg.settings.appearance.theme = "dark"
        cfg.save()
        win = MainWindow(storage_manager=StorageManager(self.vault), config_manager=cfg)
        win.resize(1100, 700)
        win.show()
        app.processEvents()
        try:
            win._on_quick_open()
            app.processEvents()
            qo = win._active_search_overlay
            self.assertIsNotNone(qo)
            self.assertIn(DARK_PALETTE.bg_card, qo.styleSheet())

            win._on_toggle_theme_mode()
            app.processEvents()
            self.assertIn(LIGHT_PALETTE.bg_card, qo.styleSheet())
            win._on_escape_pressed()
            app.processEvents()

            win._on_global_search()
            app.processEvents()
            gs = win._active_search_overlay
            self.assertIsNotNone(gs)
            self.assertIn(LIGHT_PALETTE.bg_card, gs.styleSheet())

            win._on_toggle_theme_mode()
            app.processEvents()
            self.assertIn(DARK_PALETTE.bg_card, gs.styleSheet())
        finally:
            set_active_theme("dark")
            win.close()
            win.deleteLater()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
