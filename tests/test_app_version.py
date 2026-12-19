"""Tests for dynamic application version resolution and About page display."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from core.config import ConfigManager
from ui.settings_dialog import ModernSettingsDialog
from utils.version import FLATPAK_APP_ID, get_app_version


class TestAppVersion(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_reads_latest_release_from_flatpak_metainfo_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fp_dir = root / "flatpak"
            fp_dir.mkdir()
            (fp_dir / f"{FLATPAK_APP_ID}.metainfo.xml").write_text(
                '<component><releases>'
                '<release version="1.2.3" date="2026-12-16"/>'
                '<release version="1.0.0" date="2026-01-01"/>'
                '</releases></component>',
                encoding="utf-8",
            )
            (root / "pyproject.toml").write_text('[project]\nversion = "0.9.0"\n', encoding="utf-8")
            self.assertEqual(get_app_version(base_dir=root), "1.2.3")

    def test_falls_back_to_pyproject_when_metainfo_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('[project]\nversion = "0.8.5"\n', encoding="utf-8")
            self.assertEqual(get_app_version(base_dir=root), "0.8.5")

    def test_reads_pyproject_without_tomllib_python310(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text('[project]\nversion = "0.9.1"\n', encoding="utf-8")
            with patch.dict(sys.modules, {"tomllib": None}):
                self.assertEqual(get_app_version(base_dir=root), "0.9.1")

    def test_settings_about_page_displays_dynamic_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = ConfigManager(config_file=Path(tmp) / "settings.json")
            dlg = ModernSettingsDialog(mgr)
            try:
                self.assertEqual(dlg.version_lbl.text(), f"v{get_app_version()}")
                self.assertNotEqual(dlg.version_lbl.text(), "v0.2.0")
            finally:
                dlg.close()


if __name__ == "__main__":
    unittest.main()
