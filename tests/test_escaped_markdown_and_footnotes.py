"""Tests for backslash-escaped Markdown delimiters and footnote formatting."""

from __future__ import annotations

import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtGui import QTextCharFormat
from PyQt6.QtWidgets import QApplication

from ui.editor import MarkdownEditor
from ui.theme import get_active_palette


class TestEscapedMarkdownAndFootnotes(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication(sys.argv)

    def test_escaped_markdown_stays_literal(self) -> None:
        editor = MarkdownEditor()
        editor.setPlainText(
            "\\*This should display with literal asterisks\\*\n"
            "\\**Not bold\\**\n"
            "\\`This should not become inline code\\`\n"
            "\\~~Not strike\\~~"
        )
        editor.highlighter.active_block_number = -1
        editor.highlighter.rehighlight()

        doc = editor.document()
        # Line 0: escaped italic must not be italic
        b0 = doc.findBlockByNumber(0)
        self.assertFalse(any(r.format.fontItalic() for r in b0.layout().formats()))

        # Line 1: escaped bold must not be DemiBold/Bold
        b1 = doc.findBlockByNumber(1)
        self.assertFalse(any(r.format.fontWeight() > 500 for r in b1.layout().formats()))

        # Line 2: escaped inline code must not use fixed pitch or inline code background
        b2 = doc.findBlockByNumber(2)
        self.assertFalse(any(r.format.fontFixedPitch() for r in b2.layout().formats()))

        # Line 3: escaped strike must not have strikeout
        b3 = doc.findBlockByNumber(3)
        self.assertFalse(any(r.format.fontStrikeOut() for r in b3.layout().formats()))

        editor.deleteLater()

    def test_footnotes_styled_for_references_and_definitions(self) -> None:
        editor = MarkdownEditor()
        editor.setPlainText(
            "Here is a sentence with a footnote.[^1]\n"
            "[^1]: This is the first footnote."
        )
        editor.highlighter.active_block_number = -1
        editor.highlighter.rehighlight()

        pal = get_active_palette()
        doc = editor.document()

        # Reference [^1] on inactive line -> superscript + md_link color, '^' hidden
        b0 = doc.findBlockByNumber(0)
        ref_idx = b0.text().index("[^1]")
        ref_fmts = [r.format for r in b0.layout().formats() if r.start <= ref_idx < r.start + r.length]
        self.assertTrue(ref_fmts)
        self.assertEqual(ref_fmts[0].verticalAlignment(), QTextCharFormat.VerticalAlignment.AlignSuperScript)
        self.assertEqual(ref_fmts[0].foreground().color().name().lower(), pal.md_link.lower())
        caret_fmts = [r.format for r in b0.layout().formats() if r.start <= ref_idx + 1 < r.start + r.length]
        self.assertTrue(caret_fmts)
        self.assertEqual(caret_fmts[0].foreground().color().alpha(), 0)

        # Definition [^1]: -> md_link color on marker, '^' hidden, text_secondary on body
        b1 = doc.findBlockByNumber(1)
        def_fmts = [r.format for r in b1.layout().formats() if r.start == 0]
        self.assertTrue(def_fmts)
        self.assertEqual(def_fmts[0].foreground().color().name().lower(), pal.md_link.lower())
        def_caret = [r.format for r in b1.layout().formats() if r.start <= 1 < r.start + r.length]
        self.assertTrue(def_caret)
        self.assertEqual(def_caret[0].foreground().color().alpha(), 0)

        body_idx = b1.text().index("This is")
        body_fmts = [r.format for r in b1.layout().formats() if r.start <= body_idx < r.start + r.length]
        self.assertTrue(body_fmts)
        self.assertEqual(body_fmts[0].foreground().color().name().lower(), pal.text_secondary.lower())

        editor.deleteLater()

    def test_nested_heading_inside_blockquote(self) -> None:
        editor = MarkdownEditor()
        editor.resize(600, 300)
        editor.show()
        editor.setPlainText("> ### A Nested Heading\n> Here is **bold text** inside a blockquote.")
        editor.highlighter.active_block_number = -1
        editor.highlighter.rehighlight()
        # Force a real paintEvent pass to verify blockquote bar painting does not raise
        pix = editor.viewport().grab()
        self.assertFalse(pix.isNull())

        b0 = editor.document().findBlockByNumber(0)
        text = b0.text()
        content_idx = text.index("A Nested Heading")
        fmts = [r.format for r in b0.layout().formats() if r.start <= content_idx < r.start + r.length]
        self.assertTrue(fmts)
        expected_pt = editor.highlighter.HEADING_SIZES[3]
        self.assertEqual(fmts[0].fontWeight(), 700)
        self.assertEqual(fmts[0].fontPointSize(), expected_pt)

        # '### ' markers are collapsed on inactive lines
        hash_idx = text.index("###")
        hash_fmts = [r.format for r in b0.layout().formats() if r.start <= hash_idx < r.start + r.length]
        self.assertTrue(hash_fmts)
        self.assertEqual(hash_fmts[0].foreground().color().alpha(), 0)

        editor.deleteLater()

    def test_display_math_inside_blockquote_detected(self) -> None:
        from utils.math_engine import find_display_math_regions

        editor = MarkdownEditor()
        editor.setPlainText("> And a mathematical expression:\n> $$a^2 + b^2 = c^2$$")
        regions = find_display_math_regions(editor.document())
        self.assertEqual(len(regions), 1)
        self.assertEqual(regions[0].start_block, 1)
        self.assertEqual(regions[0].latex, "a^2 + b^2 = c^2")
        editor.deleteLater()

    def test_escaped_backslashes_hidden_on_inactive_lines_and_preserved_in_code(self) -> None:
        editor = MarkdownEditor()
        editor.setPlainText(
            "\\*literal asterisks\\*\n"
            "\\# Not a heading\n"
            "`code \\* literal`"
        )
        editor.highlighter.active_block_number = -1
        editor.highlighter.rehighlight()
        doc = editor.document()

        # Line 0: leading backslash at index 0 is hidden (alpha == 0), '*' at index 1 stays visible
        b0 = doc.findBlockByNumber(0)
        bs0 = [r.format for r in b0.layout().formats() if r.start <= 0 < r.start + r.length]
        self.assertTrue(bs0)
        self.assertEqual(bs0[0].foreground().color().alpha(), 0)
        star1 = [r.format for r in b0.layout().formats() if r.start <= 1 < r.start + r.length]
        self.assertFalse(any(f.foreground().color().alpha() == 0 for f in star1))

        # Line 1: \# Not a heading -> backslash hidden, not a heading
        b1 = doc.findBlockByNumber(1)
        bs1 = [r.format for r in b1.layout().formats() if r.start <= 0 < r.start + r.length]
        self.assertTrue(bs1)
        self.assertEqual(bs1[0].foreground().color().alpha(), 0)
        self.assertFalse(any(r.format.fontWeight() > 500 for r in b1.layout().formats()))

        # Line 2: backslash inside inline code must NOT be hidden
        b2 = doc.findBlockByNumber(2)
        bs_idx = b2.text().index("\\")
        bs2 = [r.format for r in b2.layout().formats() if r.start <= bs_idx < r.start + r.length]
        self.assertTrue(bs2)
        self.assertGreater(bs2[0].foreground().color().alpha(), 0)
        self.assertTrue(bs2[0].fontFixedPitch())

        editor.deleteLater()

    def test_nested_bold_italic_and_links_preserve_all_styles(self) -> None:
        editor = MarkdownEditor()
        editor.setPlainText(
            "**bold with *nested italic***\n"
            "***both bold and italic***\n"
            "[*italic link*](https://openai.com) and **[bold link](https://openai.com)**"
        )
        editor.highlighter.active_block_number = -1
        editor.highlighter.rehighlight()
        doc = editor.document()
        pal = get_active_palette()

        # Line 0: **bold with *nested italic***
        b0 = doc.findBlockByNumber(0)
        bold_idx = b0.text().index("bold with")
        bold_fmts = [r.format for r in b0.layout().formats() if r.start <= bold_idx < r.start + r.length]
        self.assertTrue(bold_fmts)
        self.assertGreater(bold_fmts[0].fontWeight(), 500)
        self.assertFalse(bold_fmts[0].fontItalic())

        nested_idx = b0.text().index("nested italic")
        nested_fmts = [r.format for r in b0.layout().formats() if r.start <= nested_idx < r.start + r.length]
        self.assertTrue(nested_fmts)
        self.assertGreater(nested_fmts[0].fontWeight(), 500)
        self.assertTrue(nested_fmts[0].fontItalic())

        # Closing '***' at end of line 0 are all hidden
        end_pos = len(b0.text()) - 1
        end_fmts = [r.format for r in b0.layout().formats() if r.start <= end_pos < r.start + r.length]
        self.assertTrue(end_fmts)
        self.assertEqual(end_fmts[0].foreground().color().alpha(), 0)

        # Line 1: ***both bold and italic***
        b1 = doc.findBlockByNumber(1)
        both_idx = b1.text().index("both bold")
        both_fmts = [r.format for r in b1.layout().formats() if r.start <= both_idx < r.start + r.length]
        self.assertTrue(both_fmts)
        self.assertGreater(both_fmts[0].fontWeight(), 500)
        self.assertTrue(both_fmts[0].fontItalic())

        # Line 2: [*italic link*] and **[bold link]**
        b2 = doc.findBlockByNumber(2)
        il_idx = b2.text().index("italic link")
        il_fmts = [r.format for r in b2.layout().formats() if r.start <= il_idx < r.start + r.length]
        self.assertTrue(il_fmts)
        self.assertTrue(il_fmts[0].fontItalic())
        self.assertTrue(il_fmts[0].fontUnderline())
        self.assertEqual(il_fmts[0].foreground().color().name().lower(), pal.md_link.lower())

        bl_idx = b2.text().index("bold link")
        bl_fmts = [r.format for r in b2.layout().formats() if r.start <= bl_idx < r.start + r.length]
        self.assertTrue(bl_fmts)
        self.assertGreater(bl_fmts[0].fontWeight(), 500)
        self.assertTrue(bl_fmts[0].fontUnderline())
        self.assertEqual(bl_fmts[0].foreground().color().name().lower(), pal.md_link.lower())

        editor.deleteLater()


if __name__ == "__main__":
    unittest.main()
