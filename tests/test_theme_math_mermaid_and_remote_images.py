"""Tests for theme-aware Math/Mermaid pixmap caching and remote image URL support."""

from pathlib import Path
import tempfile
import unittest

from PyQt6.QtGui import QColor, QImage
from PyQt6.QtWidgets import QApplication

from ui.theme import set_active_theme
from utils.image_engine import (
    RemoteImageCacheManager,
    get_cached_image_pixmap,
    is_remote_image_url,
    load_full_image,
)
from utils.math_engine import render_math_to_pixmap
from utils.mermaid_engine import render_mermaid_to_pixmap

_APP = QApplication.instance() or QApplication([])


class ThemeMathMermaidAndRemoteImageTests(unittest.TestCase):
    """Verify Light/Dark cache separation for math/mermaid and online image loading."""

    def tearDown(self) -> None:
        set_active_theme("dark")

    def test_math_pixmap_updates_across_theme_switch(self) -> None:
        set_active_theme("light")
        pix_light = render_math_to_pixmap(r"E = mc^2", font_size=17.0, display_mode=True)
        set_active_theme("dark")
        pix_dark = render_math_to_pixmap(r"E = mc^2", font_size=17.0, display_mode=True)

        self.assertFalse(pix_light.isNull())
        self.assertFalse(pix_dark.isNull())
        self.assertNotEqual(pix_light.cacheKey(), pix_dark.cacheKey())
        self.assertNotEqual(pix_light.toImage(), pix_dark.toImage())

    def test_mermaid_pixmap_updates_across_theme_switch(self) -> None:
        src = "graph LR\n    A[Start] --> B[End]"
        set_active_theme("light")
        pix_light = render_mermaid_to_pixmap(src)
        set_active_theme("dark")
        pix_dark = render_mermaid_to_pixmap(src)

        self.assertFalse(pix_light.isNull())
        self.assertFalse(pix_dark.isNull())
        self.assertNotEqual(pix_light.cacheKey(), pix_dark.cacheKey())
        # Corner background pixel differs between light and dark cards
        self.assertNotEqual(
            pix_light.toImage().pixelColor(10, 10),
            pix_dark.toImage().pixelColor(10, 10),
        )

    def test_is_remote_image_url(self) -> None:
        self.assertTrue(is_remote_image_url("https://example.com/photo.png"))
        self.assertTrue(is_remote_image_url("http://example.com/photo.jpg"))
        self.assertFalse(is_remote_image_url("images/photo.png"))
        self.assertFalse(is_remote_image_url("/tmp/photo.png"))

    def test_remote_image_cache_manager_loads_cached_and_full_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = RemoteImageCacheManager(cache_dir=Path(tmp))
            url = "https://example.com/sample.png"
            cache_path = mgr._cache_path_for_url(url)

            img = QImage(32, 24, QImage.Format.Format_ARGB32)
            img.fill(QColor("#0a84ff"))
            self.assertTrue(img.save(str(cache_path), "PNG"))

            pm = mgr.get_image(url)
            self.assertIsNotNone(pm)
            assert pm is not None
            self.assertEqual(pm.width(), 32)
            self.assertEqual(pm.height(), 24)
            self.assertEqual(mgr.get_status(url), "ready")

            full_img = mgr.get_full_image(url)
            self.assertIsNotNone(full_img)
            assert full_img is not None
            self.assertEqual(full_img.width(), 32)

    def test_remote_image_failure_marks_failed_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mgr = RemoteImageCacheManager(cache_dir=Path(tmp))
            url = "https://example.com/missing.png"
            mgr._pending.add(url)
            mgr._on_loaded(url, "", False)
            self.assertEqual(mgr.get_status(url), "failed")

    def test_get_cached_image_pixmap_and_load_full_image_dispatch_remote(self) -> None:
        mgr = RemoteImageCacheManager.instance()
        url = "https://example.com/dispatch-test.png"
        cache_path = mgr._cache_path_for_url(url)
        img = QImage(20, 20, QImage.Format.Format_ARGB32)
        img.fill(QColor("#30d158"))
        self.assertTrue(img.save(str(cache_path), "PNG"))
        try:
            pm = get_cached_image_pixmap(url)
            self.assertIsNotNone(pm)
            full_img = load_full_image(url)
            self.assertIsNotNone(full_img)
        finally:
            cache_path.unlink(missing_ok=True)
            mgr.clear()


if __name__ == "__main__":
    unittest.main()
