"""Unit tests for Ctrl+V image pasting, live Markdown image previews, and hidden images folder."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtCore import QMimeData, QUrl
from PyQt6.QtGui import QColor, QImage, QPixmap, QTextCursor
from PyQt6.QtWidgets import QApplication

from core.storage import StorageManager
from ui.editor import MarkdownEditor
from utils.image_engine import resolve_image_path

app = QApplication.instance() or QApplication([])


class TestImagePasteAndPreview(unittest.TestCase):
    """Verify clipboard image paste, Obsidian-style live image preview, and hidden images/ folder."""

    def test_paste_clipboard_qimage_saves_to_note_images_folder(self) -> None:
        """Pasting a raw QImage via Ctrl+V saves PNG in <note_dir>/images/ and inserts Markdown."""
        with tempfile.TemporaryDirectory() as tmp:
            note_dir = Path(tmp) / "Novel"
            note_dir.mkdir()

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = Path(tmp)

            pasted_signals: list[bool] = []
            editor.image_pasted.connect(lambda: pasted_signals.append(True))

            img = QImage(120, 80, QImage.Format.Format_ARGB32)
            img.fill(QColor("#0a84ff"))
            mime = QMimeData()
            mime.setImageData(img)

            editor.insertFromMimeData(mime)
            text = editor.toPlainText().strip()
            self.assertTrue(text.startswith("![Image](images/pasted-"))
            self.assertTrue(text.endswith(".png)"))
            self.assertEqual(len(pasted_signals), 1)
            # Cursor moves to the blank line below so the pasted image previews immediately
            self.assertEqual(editor.textCursor().blockNumber(), 1)
            self.assertEqual(editor.highlighter._block_modes.get(0)[0], "inactive_image")

            rel_path = text[len("![Image](") : -1]
            saved_file = note_dir / rel_path
            self.assertTrue(saved_file.is_file())
            self.assertGreater(saved_file.stat().st_size, 0)

            editor.deleteLater()

    def test_paste_local_image_file_url_copies_into_images_folder(self) -> None:
        """Pasting a copied local image file URL copies it into <note_dir>/images/."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            note_dir = root / "Chapter"
            note_dir.mkdir()
            src_img = root / "cover.png"
            img = QImage(64, 64, QImage.Format.Format_ARGB32)
            img.fill(QColor("#30d158"))
            self.assertTrue(img.save(str(src_img), "PNG"))

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = root

            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(src_img))])
            editor.insertFromMimeData(mime)

            self.assertEqual(editor.toPlainText().strip(), "![cover](images/cover.png)")
            self.assertEqual(editor.textCursor().blockNumber(), 1)
            self.assertTrue((note_dir / "images" / "cover.png").is_file())

            editor.deleteLater()

    def test_storage_hides_images_folder_from_sidebar_list(self) -> None:
        """StorageManager.get_folders excludes 'images' directories while keeping them on disk for Git."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            storage = StorageManager(root)
            (root / "Work").mkdir()
            (root / "Work" / "images").mkdir()
            (root / "images").mkdir()
            (root / "Work" / "Sub").mkdir()

            folders = storage.get_folders()
            folder_names = {f.name for f in folders}
            self.assertIn("Work", folder_names)
            self.assertIn("Sub", folder_names)
            self.assertNotIn("images", folder_names)

    def test_live_image_preview_renders_inactive_and_reveals_markdown_on_active_line(self) -> None:
        """Verify ![Cover](images/...) renders as image preview when inactive and reveals raw text when focused."""
        with tempfile.TemporaryDirectory() as tmp:
            note_dir = Path(tmp) / "Book"
            img_dir = note_dir / "images"
            img_dir.mkdir(parents=True)
            cover_path = img_dir / "epub-62e172d81dc7a7e3.jpg"
            img = QImage(320, 200, QImage.Format.Format_ARGB32)
            img.fill(QColor("#bf5af2"))
            self.assertTrue(img.save(str(cover_path), "JPG"))

            resolved = resolve_image_path("images/epub-62e172d81dc7a7e3.jpg", note_dir=note_dir)
            self.assertEqual(resolved, cover_path)

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = Path(tmp)
            editor.resize(700, 500)
            editor.setPlainText("# Chapter 1\n![Cover](images/epub-62e172d81dc7a7e3.jpg)\nSome text below.")
            editor.show()
            app.processEvents()

            # Cursor starts on line 0 -> line 1 is inactive image preview
            self.assertEqual(len(editor.highlighter.image_regions), 1)
            self.assertEqual(editor.highlighter._block_modes.get(1)[0], "inactive_image")

            # Render paintEvent -> image card rect is registered
            pm = QPixmap(editor.size())
            editor.render(pm)
            app.processEvents()
            img_rects = [r for s, e, r in editor._rendered_block_rects if s == 1]
            self.assertEqual(len(img_rects), 1)
            self.assertGreaterEqual(img_rects[0].height(), 100.0)

            # Move cursor onto line 1 -> stays rendered (inactive_image) until toggled via source icon
            c = editor.textCursor()
            c.setPosition(editor.document().findBlockByNumber(1).position() + 2)
            editor.setTextCursor(c)
            app.processEvents()
            self.assertEqual(editor.highlighter._block_modes.get(1)[0], "inactive_image")

            # Explicit toggle switches to active_image (raw Markdown editable) and back
            editor._toggle_image_source(1)
            app.processEvents()
            self.assertEqual(editor.highlighter._block_modes.get(1)[0], "active_image")
            editor._toggle_image_source(1)
            app.processEvents()
            self.assertEqual(editor.highlighter._block_modes.get(1)[0], "inactive_image")

            editor.deleteLater()

    def test_inserting_and_deleting_lines_above_images_preserves_exact_block_heights(self) -> None:
        """Inserting/deleting lines or undoing above multiple images must never leave overlapping heights."""
        from PyQt6.QtGui import QTextBlockFormat

        with tempfile.TemporaryDirectory() as tmp:
            note_dir = Path(tmp) / "Game"
            img_dir = note_dir / "images"
            img_dir.mkdir(parents=True)

            # Portrait screenshot 1 (240x400) and portrait screenshot 2 (200x300)
            img1 = QImage(240, 400, QImage.Format.Format_ARGB32)
            img1.fill(QColor("#30d158"))
            self.assertTrue(img1.save(str(img_dir / "shot1.png"), "PNG"))

            img2 = QImage(200, 300, QImage.Format.Format_ARGB32)
            img2.fill(QColor("#bf5af2"))
            self.assertTrue(img2.save(str(img_dir / "shot2.png"), "PNG"))

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = Path(tmp)
            editor.resize(700, 900)
            editor.setPlainText(
                "# Improvements\n"
                "![Shot 1](images/shot1.png)\n"
                "Screen will look like this\n"
                "![Shot 2](images/shot2.png)\n"
                "Start rolling to last score"
            )
            editor.show()
            app.processEvents()

            fixed_type = QTextBlockFormat.LineHeightTypes.FixedHeight.value
            prop_type = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value

            # Insert 2 newlines at the top (line 0), shifting both images down by 2 blocks
            c = editor.textCursor()
            c.setPosition(len("# Improvements"))
            editor.setTextCursor(c)
            c.insertText("\nIntro line 1\nIntro line 2")
            app.processEvents()
            editor._update_block_margins()
            app.processEvents()

            # Now: block 3 = shot1 (400+12), block 4 = text, block 5 = shot2 (300+12), block 6 = text
            doc = editor.document()
            self.assertEqual(doc.findBlockByNumber(1).blockFormat().lineHeightType(), prop_type)
            self.assertEqual(doc.findBlockByNumber(2).blockFormat().lineHeightType(), prop_type)
            self.assertEqual(doc.findBlockByNumber(3).blockFormat().lineHeightType(), fixed_type)
            self.assertAlmostEqual(doc.findBlockByNumber(3).blockFormat().lineHeight(), 412.0, delta=2.0)
            self.assertEqual(doc.findBlockByNumber(4).blockFormat().lineHeightType(), prop_type)
            self.assertEqual(doc.findBlockByNumber(5).blockFormat().lineHeightType(), fixed_type)
            self.assertAlmostEqual(doc.findBlockByNumber(5).blockFormat().lineHeight(), 312.0, delta=2.0)
            self.assertEqual(doc.findBlockByNumber(6).blockFormat().lineHeightType(), prop_type)

            # Undo restores original block positions and exact heights
            editor.undo()
            app.processEvents()
            self.assertEqual(doc.findBlockByNumber(1).blockFormat().lineHeightType(), fixed_type)
            self.assertAlmostEqual(doc.findBlockByNumber(1).blockFormat().lineHeight(), 412.0, delta=2.0)
            self.assertEqual(doc.findBlockByNumber(2).blockFormat().lineHeightType(), prop_type)
            self.assertEqual(doc.findBlockByNumber(3).blockFormat().lineHeightType(), fixed_type)
            self.assertAlmostEqual(doc.findBlockByNumber(3).blockFormat().lineHeight(), 312.0, delta=2.0)

            editor.deleteLater()

    def test_paste_image_on_non_empty_line_isolates_onto_standalone_line(self) -> None:
        """Pasting an image while writing a checkbox/list pastes preview on next line without moving cursor."""
        with tempfile.TemporaryDirectory() as tmp:
            note_dir = Path(tmp) / "Notes"
            note_dir.mkdir()

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = Path(tmp)
            editor.setPlainText("- [ ] Fix game over screen")

            c = editor.textCursor()
            orig_pos = len("- [ ] Fix game over screen")
            c.setPosition(orig_pos)
            editor.setTextCursor(c)

            img = QImage(100, 100, QImage.Format.Format_ARGB32)
            img.fill(QColor("#0a84ff"))
            mime = QMimeData()
            mime.setImageData(img)
            editor.insertFromMimeData(mime)
            app.processEvents()

            lines = editor.toPlainText().splitlines()
            self.assertEqual(len(lines), 2)
            self.assertEqual(lines[0], "- [ ] Fix game over screen")
            self.assertTrue(lines[1].startswith("![Image](images/pasted-"))

            # Cursor stays on line 0 at the exact original offset so writing mode is unaffected
            self.assertEqual(editor.textCursor().blockNumber(), 0)
            self.assertEqual(editor.textCursor().position(), orig_pos)
            # And the pasted image on line 1 is already inactive -> immediately renders as preview
            self.assertEqual(editor.highlighter._block_modes.get(1)[0], "inactive_image")

            # Typing continues seamlessly on the checkbox line
            editor.textCursor().insertText(" today")
            self.assertEqual(editor.toPlainText().splitlines()[0], "- [ ] Fix game over screen today")

            editor.deleteLater()

    def test_click_image_opens_blurred_lightbox_and_right_click_copies_raw_image(self) -> None:
        """Left-clicking an image opens blurred lightbox preview; Copy Image puts raw QImage on clipboard."""
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QKeyEvent, QMouseEvent

        with tempfile.TemporaryDirectory() as tmp:
            note_dir = Path(tmp) / "Gallery"
            img_dir = note_dir / "images"
            img_dir.mkdir(parents=True)
            img_path = img_dir / "diagram.png"

            src = QImage(320, 180, QImage.Format.Format_ARGB32)
            src.fill(QColor("#0a84ff"))
            self.assertTrue(src.save(str(img_path), "PNG"))

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = Path(tmp)
            editor.resize(700, 500)
            editor.setPlainText("# Title\n![Diagram](images/diagram.png)\nFooter")
            editor.show()
            app.processEvents()

            # Paint so _image_card_rects is populated
            pm = QPixmap(editor.size())
            editor.render(pm)
            app.processEvents()
            self.assertIn(1, editor._image_card_rects)
            img_rect, ir = editor._image_card_rects[1]

            # 1. Left-click inside image card -> opens ImageLightboxOverlay
            click_pt = QPointF(img_rect.center().x(), img_rect.center().y())
            press = QMouseEvent(
                QEvent.Type.MouseButtonPress,
                click_pt,
                click_pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            editor.mousePressEvent(press)
            app.processEvents()
            self.assertIsNotNone(editor._image_lightbox)
            self.assertTrue(editor._image_lightbox.isVisible())

            # Clicking Copy Image inside lightbox puts raw QImage on clipboard
            QApplication.clipboard().clear()
            editor._image_lightbox.copy_btn.click()
            app.processEvents()
            clip_img = QApplication.clipboard().image()
            self.assertFalse(clip_img.isNull())
            self.assertEqual((clip_img.width(), clip_img.height()), (320, 180))

            # Pressing Escape dismisses the lightbox
            esc = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
            editor._image_lightbox.keyPressEvent(esc)
            app.processEvents()
            self.assertIsNone(editor._image_lightbox)

            # 2. Right-click context menu has Copy Image, Preview Full Size, Resize Image, and Edit Markdown
            menu = editor._build_image_context_menu(ir)
            action_labels = [a.text() for a in menu.actions() if not a.isSeparator()]
            self.assertEqual(action_labels, ["Copy Image", "Preview Full Size", "Resize Image", "Edit Markdown"])

            # Trigger Copy Image action from context menu
            QApplication.clipboard().clear()
            menu.actions()[0].trigger()
            app.processEvents()
            clip_img2 = QApplication.clipboard().image()
            self.assertFalse(clip_img2.isNull())
            self.assertEqual((clip_img2.width(), clip_img2.height()), (320, 180))

            # Trigger Edit Markdown action -> focuses block 1 and reveals raw Markdown
            menu.actions()[-1].trigger()
            app.processEvents()
            self.assertEqual(editor.textCursor().blockNumber(), 1)
            self.assertEqual(editor.highlighter._block_modes.get(1)[0], "active_image")

            menu.deleteLater()
            editor.deleteLater()

    def test_orphan_image_cleanup_on_note_switch_preserves_shared_and_undoable_images(self) -> None:
        """Removing image refs trashes unreferenced files on note switch while keeping shared files safe."""
        from core.note import Note
        from ui.editor import EditorPanel

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "Work"
            img_dir = folder / "images"
            img_dir.mkdir(parents=True)

            # Create two images: orphan.png (only in NoteA) and shared.png (in both NoteA and NoteB)
            orphan_img = img_dir / "orphan.png"
            shared_img = img_dir / "shared.png"
            img = QImage(40, 40, QImage.Format.Format_ARGB32)
            img.fill(QColor("#ff9f0a"))
            self.assertTrue(img.save(str(orphan_img), "PNG"))
            self.assertTrue(img.save(str(shared_img), "PNG"))

            note_a_path = folder / "NoteA.md"
            note_b_path = folder / "NoteB.md"
            note_a_path.write_text(
                "# Note A\n![Orphan](images/orphan.png)\n![Shared](images/shared.png)\n",
                encoding="utf-8",
            )
            note_b_path.write_text(
                "# Note B\n![Shared](images/shared.png)\n",
                encoding="utf-8",
            )

            widget = EditorPanel()
            widget.editor._vault_root = root
            note_a = Note.from_file(note_a_path, load_content=True)
            note_b = Note.from_file(note_b_path, load_content=True)
            widget.load_note(note_a)
            app.processEvents()

            # Remove both image lines from Note A while editing
            widget.editor.setPlainText("# Note A\nAll images removed\n")
            note_a_path.write_text("# Note A\nAll images removed\n", encoding="utf-8")
            # While still on Note A, files remain on disk so Ctrl+Z still works
            self.assertTrue(orphan_img.is_file())
            self.assertTrue(shared_img.is_file())

            # Switching to Note B triggers cleanup: orphan.png moves to .trash/images, shared.png stays!
            widget.load_note(note_b)
            app.processEvents()

            self.assertFalse(orphan_img.exists())
            self.assertTrue((root / ".trash" / "images" / "orphan.png").is_file())
            self.assertTrue(shared_img.is_file())

            widget.deleteLater()

    def test_image_drag_resize_presets_and_html_export(self) -> None:
        """Verify dragging the right-edge handle, context menu presets, Reset to Auto, and HTML export."""
        from PyQt6.QtCore import QEvent, QPointF, Qt
        from PyQt6.QtGui import QMouseEvent
        from utils.exporter import _convert_markdown_to_styled_html
        from utils.image_engine import parse_image_alt_dimensions, set_markdown_image_width

        # 1. Pure parser & rewriter helpers
        self.assertEqual(parse_image_alt_dimensions("Shot|320"), ("Shot", 320, None))
        self.assertEqual(parse_image_alt_dimensions("Shot|320x200"), ("Shot", 320, 200))
        self.assertEqual(
            set_markdown_image_width("![Shot](images/s.png)", 260),
            "![Shot|260](images/s.png)",
        )
        self.assertEqual(
            set_markdown_image_width("![Shot|260](images/s.png)", None),
            "![Shot](images/s.png)",
        )

        # 2. Dragging right-edge resize handle updates Markdown width without opening lightbox
        with tempfile.TemporaryDirectory() as tmp:
            note_dir = Path(tmp) / "Resize"
            img_dir = note_dir / "images"
            img_dir.mkdir(parents=True)
            img_path = img_dir / "box.png"
            src = QImage(400, 200, QImage.Format.Format_ARGB32)
            src.fill(QColor("#30d158"))
            self.assertTrue(src.save(str(img_path), "PNG"))

            editor = MarkdownEditor()
            editor._note_dir = note_dir
            editor._vault_root = Path(tmp)
            editor.resize(800, 500)
            editor.setPlainText("# Header\n![Box](images/box.png)\nAfter")
            editor.show()
            app.processEvents()

            pm = QPixmap(editor.size())
            editor.render(pm)
            app.processEvents()
            img_rect, ir = editor._image_card_rects[1]
            self.assertAlmostEqual(img_rect.width(), 400.0, delta=2.0)

            # Grab right-edge resize handle and drag left by 150px -> width ~250px
            handle_pt = QPointF(img_rect.right() - 4.0, img_rect.center().y())
            press = QMouseEvent(
                QEvent.Type.MouseButtonPress,
                handle_pt,
                handle_pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            editor.mousePressEvent(press)
            self.assertIsNone(editor._image_lightbox)
            self.assertIsNotNone(editor._image_resize_drag)

            drag_pt = QPointF(handle_pt.x() - 150.0, handle_pt.y())
            move = QMouseEvent(
                QEvent.Type.MouseMove,
                drag_pt,
                drag_pt,
                Qt.MouseButton.NoButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            )
            editor.mouseMoveEvent(move)

            release = QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                drag_pt,
                drag_pt,
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            )
            editor.mouseReleaseEvent(release)
            app.processEvents()

            # Persisted in Markdown as ![Box|250](images/box.png) and stays in preview mode
            self.assertEqual(editor.toPlainText().splitlines()[1], "![Box|250](images/box.png)")
            self.assertEqual(editor.textCursor().blockNumber(), 0)

            # Reset to Auto strips |250
            editor._set_image_region_width(1, None)
            app.processEvents()
            self.assertEqual(editor.toPlainText().splitlines()[1], "![Box](images/box.png)")

            # 3. HTML/PDF export honors |250 width attribute
            html = _convert_markdown_to_styled_html("Export", "![Box|250](images/box.png)")
            self.assertIn('width="250"', html)

            editor.deleteLater()


if __name__ == "__main__":
    unittest.main()
