"""Obsidian-style cursor-aware Markdown syntax highlighter for PyQt6."""

from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextDocument,
)

from utils.code_engine import (
    CodeRegion,
    find_code_regions,
)
from ui.theme import get_active_palette
from utils.date_format import DATE_BADGE_PATTERN as DATE_PATTERN, parse_date_string
from utils.image_engine import (
    ImageRegion,
    find_image_regions,
)
from utils.video_engine import (
    VideoRegion,
    find_video_regions,
)
from utils.math_engine import (
    FENCE_DISPLAY_MATH_RE,
    INLINE_MATH_RE,
    SINGLE_LINE_DISPLAY_MATH_RE,
    MathRegion,
    find_display_math_regions,
    render_math_to_pixmap,
)
from utils.mermaid_engine import (
    MERMAID_CLOSE_RE,
    MERMAID_OPEN_RE,
    MermaidRegion,
    find_mermaid_regions,
    render_mermaid_to_pixmap,
)
from utils.table import (
    TableRegion,
    find_table_regions,
    is_table_separator,
)

HEADING_RE = re.compile(r"^(#{1,6})(\s+)(.*)$")
CHECKBOX_RE = re.compile(r"^(\s*)([-*+]\s*\[([ xX]?)\]\s?)(.*)$")
QUOTE_RE = re.compile(r"^((?:>\s*)+)(.*)$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d+\.|\d+\))(\s+)(.*)$")
HR_RE = re.compile(r"^(?:(?:\s*\*){3,}|\s*(?:-\s*){3,}|\s*(?:_\s*){3,})\s*$")
FENCE_RE = re.compile(r"^\s*(?:>+\s*)*```.*$")

BOLD_ITALIC_RE = re.compile(r"(?<!\\)(\*\*\*|___)(.+?)(?<!\\)\1")
BOLD_RE = re.compile(r"(?<!\\)(?:(\*\*)(.+?)(?<!\\)\1(?!\*)|(__)(.+?)(?<!\\)\3(?!_))")
ITALIC_RE = re.compile(
    r"(?<!\\)(?:(?<!\*)\*(?!\*)(.+?)(?<!\\)(?<!\*)\*(?!\*(?!\*))|(?<![\w\\])_(?!_)(.+?)(?<!\\)(?<!_)_(?![\w_]))"
)
INLINE_CODE_RE = re.compile(r"(?<!\\)(`)([^`\n]+)(?<!\\)\1")
STRIKE_RE = re.compile(r"(?<!\\)(~{1,2})([^~\n]+?)(?<!\\)\1")
ESCAPE_RE = re.compile(r"\\([\\`*_{}\[\]()#+\-.!~|<>])")
FOOTNOTE_DEF_RE = re.compile(r"^(\s{0,3})(\[\^(?:[^\]\s]+)\]:)(\s*)(.*)$")
FOOTNOTE_REF_RE = re.compile(r"(?<!\\)(\[\^([^\]\s]+)\])(?!:)")
LINK_RE = re.compile(
    r"(\[)([^\]]+)(\]\([^\s)]+\))|(<)((?:https?|ftp)://[^\s>]+)(>)|((?:https?|ftp)://[^\s<>\)\]`]+)"
)
TAG_RE = re.compile(r"(?:^|(?<=\s))(#[\w\d_-]+)")
HTML_U_RE = re.compile(r"(<{0,1}u>)(.+?)(</{0,1}u>)", re.IGNORECASE)
HTML_MARK_RE = re.compile(
    r"(<{0,1}mark(?:\s+style=[\"']background(?:-color)?:\s*([#a-zA-Z0-9]+);?[\"'])?>)(.+?)(</{0,1}mark>)",
    re.IGNORECASE,
)
HTML_SPAN_COLOR_RE = re.compile(
    r"(<{0,1}span\s+style=[\"']color:\s*([#a-zA-Z0-9]+);?[\"']>)(.+?)(</{0,1}span>)",
    re.IGNORECASE,
)
HTML_KBD_RE = re.compile(r"(<kbd>)(.+?)(</kbd>)", re.IGNORECASE)


class MarkdownHighlighter(QSyntaxHighlighter):
    """Applies live rich styling and hides markdown syntax on inactive lines and blocks."""

    # Point sizes scaled so H1 (~24px at 96 DPI) stays below the 26px note title
    HEADING_SIZES = {1: 18, 2: 16, 3: 14, 4: 13, 5: 12, 6: 11}
    HEADING_COLORS = {
        1: "#ffffff",
        2: "#f5f5f7",
        3: "#e5e5ea",
        4: "#d1d1d6",
        5: "#c7c7cc",
        6: "#aeaeb2",
    }
    LIGHT_HEADING_COLORS = {
        1: "#1d1d1f",
        2: "#242426",
        3: "#2c2c2e",
        4: "#3a3a3c",
        5: "#48484a",
        6: "#636366",
    }

    def __init__(self, parent: QTextDocument) -> None:
        super().__init__(parent)
        self.active_block_number: int = 0
        self.cursor_pos_in_block: int = -1
        self.table_regions: List[TableRegion] = []
        self.math_regions: List[MathRegion] = []
        self.mermaid_regions: List[MermaidRegion] = []
        self.code_regions: List[CodeRegion] = []
        self.video_regions: List[VideoRegion] = []
        self.image_regions: List[ImageRegion] = []
        self.expanded_image_blocks: Set[int] = set()
        self.date_blocks: Dict[int, date] = {}
        self._block_modes: Dict[int, Tuple[str, int]] = {}
        self._ui_scale: float = 1.0
        self.view_mode: str = "live"  # "live", "source", or "read"
        self._init_formats()

    @property
    def ui_scale(self) -> float:
        return self._ui_scale

    @ui_scale.setter
    def ui_scale(self, value: float) -> None:
        self.set_ui_scale(value)

    def set_ui_scale(self, scale: float) -> None:
        """Update scale factor and refresh letter spacing and formats accordingly."""
        self._ui_scale = float(scale)
        if hasattr(self, "bullet_hide_format"):
            self.bullet_hide_format.setFontLetterSpacing(round(10.0 * self._ui_scale, 1))
        if hasattr(self, "ordered_list_space_format"):
            self.ordered_list_space_format.setFontLetterSpacing(round(14.0 * self._ui_scale, 1))
        if hasattr(self, "checkbox_x_format"):
            self._update_checkbox_x_format()
        if hasattr(self, "hidden_format"):
            self.hidden_format.setFontLetterSpacing(round(-0.5 * self._ui_scale, 2))

    def refresh_theme(self) -> None:
        """Refresh syntax formatting colors from the currently active ThemePalette."""
        pal = get_active_palette()
        self.date_keyword_format.setForeground(QColor(pal.accent))
        self.marker_format.setForeground(QColor(pal.md_syntax_marker))
        self.inline_code_format.setForeground(QColor(pal.md_code_fg))
        self.inline_code_format.setBackground(QColor(pal.md_code_bg))
        self.code_block_format.setForeground(QColor(pal.md_code_fg))
        self.code_block_format.setBackground(QColor(pal.code_card_bg))
        self.table_pipe_format.setForeground(QColor(pal.accent))
        self.source_table_format.setForeground(QColor(pal.text_editor))
        self.source_table_pipe_format.setForeground(QColor(pal.md_syntax_marker))
        self.quote_format.setForeground(QColor(pal.md_blockquote_fg))
        self.quote_bar_format.setForeground(QColor(pal.accent))
        self.hr_format.setForeground(QColor(pal.md_hr))
        self.link_format.setForeground(QColor(pal.md_link))
        self.list_marker_format.setForeground(QColor(pal.md_bullet))
        self.ordered_list_format.setForeground(QColor(pal.text_muted))
        self.strike_format.setForeground(QColor(pal.md_checked_fg))
        self.checked_task_format.setForeground(QColor(pal.md_checked_fg))
        self.tag_format.setForeground(QColor("#bf5af2" if pal.is_dark else "#8944ab"))
        self.math_source_format.setForeground(QColor("#64d2ff" if pal.is_dark else "#0077b6"))
        self.kbd_format.setBackground(QColor(pal.bg_surface))
        self.kbd_format.setForeground(QColor(pal.text_primary))

    def _init_formats(self) -> None:
        # Format used to collapse and hide markdown syntax markers on inactive lines
        self.hidden_format = QTextCharFormat()
        self.hidden_format.setFontPointSize(1)
        self.hidden_format.setForeground(QColor(0, 0, 0, 0))
        self.hidden_format.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        self.hidden_format.setFontLetterSpacing(-0.5)

        # Transparent format preserving normal line height (used for inactive tables)
        self.transparent_line_format = QTextCharFormat()
        self.transparent_line_format.setForeground(QColor(0, 0, 0, 0))

        pal = get_active_palette()
        # Dynamic date keyword format for active line editing
        self.date_keyword_format = QTextCharFormat()
        self.date_keyword_format.setForeground(QColor(pal.accent))
        self.date_keyword_format.setFontWeight(QFont.Weight.DemiBold)

        # Muted syntax marker format when cursor is on the active line
        self.marker_format = QTextCharFormat()
        self.marker_format.setForeground(QColor("#636366"))

        # Inline code
        self.inline_code_format = QTextCharFormat()
        self.inline_code_format.setFontFamilies(["monospace"])
        self.inline_code_format.setFontFixedPitch(True)
        self.inline_code_format.setForeground(QColor("#f09a52"))
        self.inline_code_format.setBackground(QColor("#2c2c2e"))

        # Multi-line code block
        self.code_block_format = QTextCharFormat()
        self.code_block_format.setFontFamilies(["monospace"])
        self.code_block_format.setFontFixedPitch(True)
        self.code_block_format.setForeground(QColor("#f09a52"))
        self.code_block_format.setBackground(QColor("#242426"))

        # Active math editing format
        self.math_source_format = QTextCharFormat()
        self.math_source_format.setFontFamilies(["monospace"])
        self.math_source_format.setFontFixedPitch(True)
        self.math_source_format.setForeground(QColor("#64d2ff"))

        # Active table pipe format
        self.table_pipe_format = QTextCharFormat()
        self.table_pipe_format.setForeground(QColor(pal.accent))
        self.table_pipe_format.setFontWeight(QFont.Weight.Bold)

        # Source-mode monospace table formats (aligned columns like Obsidian)
        self.source_table_format = QTextCharFormat()
        self.source_table_format.setFontFamilies(["monospace"])
        self.source_table_format.setFontFixedPitch(True)
        self.source_table_pipe_format = QTextCharFormat(self.source_table_format)
        self.source_table_pipe_format.setForeground(QColor("#636366"))

        # Blockquote
        self.quote_format = QTextCharFormat()
        self.quote_format.setFontItalic(True)
        self.quote_format.setForeground(QColor("#98989d"))

        self.quote_bar_format = QTextCharFormat()
        self.quote_bar_format.setForeground(QColor(pal.accent))
        self.quote_bar_format.setFontWeight(QFont.Weight.Bold)

        # Horizontal rule
        self.hr_format = QTextCharFormat()
        self.hr_format.setForeground(QColor("#48484a"))
        self.hr_format.setFontWeight(QFont.Weight.Bold)

        # Link
        self.link_format = QTextCharFormat()
        self.link_format.setForeground(QColor(pal.md_link))
        self.link_format.setFontUnderline(True)

        # Tag
        self.tag_format = QTextCharFormat()
        self.tag_format.setForeground(QColor("#bf5af2"))
        self.tag_format.setFontWeight(QFont.Weight.DemiBold)

        # List bullet / number (neutral editorial tones matching vector bullets)
        pal = get_active_palette()
        self.list_marker_format = QTextCharFormat()
        self.list_marker_format.setForeground(QColor(pal.md_bullet))
        self.list_marker_format.setFontWeight(QFont.Weight.Medium)

        # Bullet hide format (transparent on inactive lines with natural gap matching checkboxes)
        self.bullet_hide_format = QTextCharFormat()
        self.bullet_hide_format.setForeground(QColor(0, 0, 0, 0))
        self.bullet_hide_format.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        self.bullet_hide_format.setFontLetterSpacing(10.0)

        # Ordered list space format (natural gap matching checkboxes)
        self.ordered_list_space_format = QTextCharFormat()
        self.ordered_list_space_format.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        self.ordered_list_space_format.setFontLetterSpacing(14.0)

        # Ordered list number format (neutral muted tone, medium weight)
        self.ordered_list_format = QTextCharFormat()
        self.ordered_list_format.setForeground(QColor(pal.text_muted))
        self.ordered_list_format.setFontWeight(QFont.Weight.Medium)

        # Checkboxes (transparent prefix preserving full line height and natural spacing to text)
        self.checkbox_prefix_format = QTextCharFormat()
        self.checkbox_prefix_format.setForeground(QColor(0, 0, 0, 0))

        # Checkbox 'x' compensation format (aligns '- [x] ' advance with '- [ ] ' to prevent layout shift)
        self.checkbox_x_format = QTextCharFormat()
        self.checkbox_x_format.setForeground(QColor(0, 0, 0, 0))
        self.checkbox_x_format.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
        self._update_checkbox_x_format()

        # Strikethrough (~~strike~~)
        self.strike_format = QTextCharFormat()
        self.strike_format.setFontStrikeOut(True)
        self.strike_format.setForeground(QColor("#686868"))

        # Checked task format (dimmed text, no strikethrough line)
        self.checked_task_format = QTextCharFormat()
        self.checked_task_format.setFontStrikeOut(False)
        self.checked_task_format.setForeground(QColor(get_active_palette().md_checked_fg))

        # HTML <u>
        self.u_format = QTextCharFormat()
        self.u_format.setFontUnderline(True)

        # HTML <mark>
        self.mark_format = QTextCharFormat()
        self.mark_format.setBackground(QColor("#ffd60a"))
        self.mark_format.setForeground(QColor("#111111"))
        self.mark_format.setFontWeight(QFont.Weight.Bold)

        # HTML <kbd>
        self.kbd_format = QTextCharFormat()
        self.kbd_format.setFontFamilies(["monospace", "Cantarell"])
        self.kbd_format.setFontFixedPitch(True)
        self.kbd_format.setBackground(QColor("#2c2c34"))
        self.kbd_format.setForeground(QColor("#f5f5f7"))
        self.kbd_format.setFontWeight(QFont.Weight.DemiBold)

        self.refresh_theme()

    def _update_checkbox_x_format(self) -> None:
        """Align the horizontal advance of '- [x] ' with '- [ ] ' to prevent layout shift."""
        doc = self.document()
        font = doc.defaultFont() if doc is not None else QFont("Cantarell", 16)
        fm = QFontMetricsF(font)
        diff = max(0.0, fm.horizontalAdvance("x") - fm.horizontalAdvance(" "))
        self.checkbox_x_format.setFontLetterSpacing(-diff)

    def refresh_regions(self) -> Set[int]:
        """Re-scan document for tables, math, mermaid, code, date, and video regions using fast pre-checks."""
        doc = self.document()
        if doc is None:
            return set()

        full_text = doc.toPlainText()
        full_lower = full_text.lower()

        self.table_regions = find_table_regions(doc) if "|" in full_text else []
        self.math_regions = find_display_math_regions(doc) if "$$" in full_text else []
        if "```" in full_text:
            self.mermaid_regions = find_mermaid_regions(doc) if "mermaid" in full_lower else []
            self.code_regions = find_code_regions(doc)
        else:
            self.mermaid_regions = []
            self.code_regions = []

        excluded_blocks: Optional[Set[int]] = None
        if "youtu" in full_lower or "<iframe" in full_lower or "![" in full_text:
            excluded_blocks = set()
            for tr in self.table_regions:
                excluded_blocks.update(range(tr.start_block, tr.end_block + 1))
            for mr in self.math_regions:
                excluded_blocks.update(range(mr.start_block, mr.end_block + 1))
            for mmd in self.mermaid_regions:
                excluded_blocks.update(range(mmd.start_block, mmd.end_block + 1))
            for cr in self.code_regions:
                excluded_blocks.update(range(cr.start_block, cr.end_block + 1))

        if "youtu" in full_lower or "<iframe" in full_lower:
            self.video_regions = find_video_regions(doc, excluded_blocks=excluded_blocks)
        else:
            self.video_regions = []

        if "![" in full_text:
            self.image_regions = find_image_regions(doc, excluded_blocks=excluded_blocks)
        else:
            self.image_regions = []

        self.date_blocks.clear()
        if "@date" in full_lower or "[date:" in full_lower:
            b_node = doc.firstBlock()
            while b_node.isValid():
                text_line = b_node.text()
                if "date" in text_line.lower():
                    dm = DATE_PATTERN.match(text_line)
                    if dm:
                        raw_val = dm.group(1) or dm.group(2) or dm.group(3)
                        parsed = parse_date_string(raw_val)
                        if parsed is not None:
                            self.date_blocks[b_node.blockNumber()] = parsed
                b_node = b_node.next()

        return self.update_active_modes()

    def update_active_modes(self) -> Set[int]:
        """Recompute active/inactive region block modes from cached regions without rescanning document."""
        doc = self.document()
        if doc is None:
            return set()

        old_modes = dict(self._block_modes)
        new_modes: Dict[int, Tuple[str, int]] = {}

        mode = getattr(self, "view_mode", "live")
        force_active = mode == "source"
        force_inactive = mode == "read"

        # 1. Tables (in live and read modes, tables always stay rendered; source mode shows raw pipes)
        for tr in self.table_regions:
            active_in_table = force_active
            if active_in_table:
                for b in range(tr.start_block, tr.end_block + 1):
                    new_modes[b] = ("active_table", 12)
            else:
                total_rows = 1 + len(tr.rows)
                target_table_h = total_rows * 32.0 + 8.0
                count = max(1, tr.end_block - tr.start_block + 1)
                pt_size = max(12, int(round((target_table_h / count) * 0.58)))
                for b in range(tr.start_block, tr.end_block + 1):
                    new_modes[b] = ("inactive_table", pt_size)

        # 2. Display Math ($$ ... $$)
        for mr in self.math_regions:
            active_in_math = force_active or (
                not force_inactive and (mr.start_block <= self.active_block_number <= mr.end_block)
            )
            if active_in_math:
                for b in range(mr.start_block, mr.end_block + 1):
                    new_modes[b] = ("active_math", 12)
            else:
                pix = render_math_to_pixmap(mr.latex, font_size=19.0, display_mode=True)
                target_h = (pix.height() / pix.devicePixelRatio()) + 20.0
                non_empty = [
                    b
                    for b in range(mr.start_block, mr.end_block + 1)
                    if len(doc.findBlockByNumber(b).text()) > 0
                ]
                count = max(1, len(non_empty))
                pt_size = max(12, int(round((target_h / count) * 0.56)))
                for b in range(mr.start_block, mr.end_block + 1):
                    new_modes[b] = ("inactive_math", pt_size)

        # 3. Mermaid Diagrams (```mermaid ... ```)
        for mmd in self.mermaid_regions:
            active_in_mmd = force_active or (
                not force_inactive and (mmd.start_block <= self.active_block_number <= mmd.end_block)
            )
            if active_in_mmd:
                for b in range(mmd.start_block, mmd.end_block + 1):
                    new_modes[b] = ("active_mermaid", 12)
            else:
                pix = render_mermaid_to_pixmap(mmd.source)
                target_h = (pix.height() / pix.devicePixelRatio()) + 16.0
                non_empty = [
                    b
                    for b in range(mmd.start_block, mmd.end_block + 1)
                    if len(doc.findBlockByNumber(b).text()) > 0
                ]
                count = max(1, len(non_empty))
                pt_size = max(12, int(round((target_h / count) * 0.56)))
                for b in range(mmd.start_block, mmd.end_block + 1):
                    new_modes[b] = ("inactive_mermaid", pt_size)

        # 4. Code Blocks (```lang ... ```)
        scale = getattr(self, "_ui_scale", 1.0)
        fence_pt = max(10, int(round(16 * scale)))
        body_pt = max(8, int(round(14 * scale)))
        for cr in self.code_regions:
            active_in_code = force_active
            if active_in_code:
                for b in range(cr.start_block, cr.end_block + 1):
                    new_modes[b] = ("active_code", body_pt)
            else:
                # Opening & closing fences absorb header (28px * scale) and top/bottom padding (24px * scale)
                new_modes[cr.start_block] = ("inactive_code", fence_pt)
                for b in range(cr.start_block + 1, cr.end_block):
                    new_modes[b] = ("inactive_code", body_pt)
                new_modes[cr.end_block] = ("inactive_code", fence_pt)

        # 5. Date Cards (@date(...)) — keep card formatted even when caret is on this line (unless in source mode)
        if not force_active:
            date_pt = max(18, int(round(30 * scale)))
            for bn in self.date_blocks:
                new_modes[bn] = ("inactive_date", date_pt)

        # 6. YouTube Video Cards (Standalone URLs & <iframe>)
        video_pt = max(10, int(round(14 * scale)))
        for vr in self.video_regions:
            active_in_video = force_active or (
                not force_inactive and (vr.start_block <= self.active_block_number <= vr.end_block)
            )
            if active_in_video:
                for b in range(vr.start_block, vr.end_block + 1):
                    new_modes[b] = ("active_video", 12)
            else:
                for b in range(vr.start_block, vr.end_block + 1):
                    new_modes[b] = ("inactive_video", video_pt)

        # 7. Markdown Image Previews (![alt](path)) — stay rendered unless explicitly toggled to source
        image_pt = max(10, int(round(14 * scale)))
        valid_img_starts = {ir.start_block for ir in self.image_regions}
        self.expanded_image_blocks.intersection_update(valid_img_starts)
        for ir in self.image_regions:
            active_in_image = force_active or (
                not force_inactive and ir.start_block in self.expanded_image_blocks
            )
            if active_in_image:
                for b in range(ir.start_block, ir.end_block + 1):
                    new_modes[b] = ("active_image", 12)
            else:
                for b in range(ir.start_block, ir.end_block + 1):
                    new_modes[b] = ("inactive_image", image_pt)

        self._block_modes = new_modes
        changed_blocks: Set[int] = set()
        all_keys = set(old_modes.keys()) | set(new_modes.keys())
        for k in all_keys:
            if old_modes.get(k) != new_modes.get(k):
                changed_blocks.add(k)
        return changed_blocks

    def _merge_inline_style(
        self,
        text: str,
        py_start: int,
        py_len: int,
        *,
        weight: Optional[int] = None,
        italic: Optional[bool] = None,
        underline: Optional[bool] = None,
        strikeout: Optional[bool] = None,
        fg: Optional[QColor] = None,
        font_size: Optional[int] = None,
    ) -> None:
        """Merge inline character attributes onto existing runs without overwriting outer/inner styles."""
        if py_len <= 0:
            return
        if text.isascii():
            u16_start = py_start
            u16_count = py_len
        else:
            u16_start = len(text[:py_start].encode("utf-16-le")) // 2 if py_start > 0 else 0
            u16_count = len(text[py_start : py_start + py_len].encode("utf-16-le")) // 2
        if u16_count <= 0:
            return

        u16_end = u16_start + u16_count
        pos = u16_start
        while pos < u16_end:
            existing = self.format(pos)
            run_end = pos + 1
            while run_end < u16_end and self.format(run_end) == existing:
                run_end += 1

            is_hidden = (
                existing.fontPointSize() == 1
                and existing.foreground().color().alpha() == 0
            )
            is_marker = existing == self.marker_format
            if not is_hidden and not is_marker:
                fmt = QTextCharFormat(existing)
                if weight is not None:
                    fmt.setFontWeight(max(existing.fontWeight(), weight))
                if italic is not None:
                    fmt.setFontItalic(italic)
                if underline is not None:
                    fmt.setFontUnderline(underline)
                if strikeout is not None:
                    fmt.setFontStrikeOut(strikeout)
                if fg is not None and fg.isValid():
                    fmt.setForeground(fg)
                if font_size and existing.fontPointSize() <= 0:
                    fmt.setFontPointSize(font_size)
                self.setFormat(pos, run_end - pos, fmt)

            pos = run_end

    @staticmethod
    def _in_spans(start: int, end: int, spans: List[tuple[int, int]]) -> bool:
        return any(s <= start and end <= e for s, e in spans)

    def _merge_color_range(
        self,
        text: str,
        py_start: int,
        py_len: int,
        fg: Optional[QColor] = None,
        bg: Optional[QColor] = None,
        font_size: Optional[int] = None,
        is_checked: bool = False,
        dim_color: Optional[QColor] = None,
    ) -> None:
        """Merge foreground or background color onto existing runs without breaking inline markdown."""
        if py_len <= 0:
            return
        if text.isascii():
            u16_start = py_start
            u16_count = py_len
        else:
            u16_start = len(text[:py_start].encode("utf-16-le")) // 2 if py_start > 0 else 0
            u16_count = len(text[py_start : py_start + py_len].encode("utf-16-le")) // 2
        if u16_count <= 0:
            return

        u16_end = u16_start + u16_count
        pos = u16_start
        while pos < u16_end:
            existing = self.format(pos)
            run_end = pos + 1
            while run_end < u16_end and self.format(run_end) == existing:
                run_end += 1

            # Never overwrite hidden syntax tags or visible markdown delimiters
            is_hidden = (
                existing.fontPointSize() == 1
                and existing.foreground().color().alpha() == 0
            )
            is_marker = existing == self.marker_format
            if not is_hidden and not is_marker:
                fmt = QTextCharFormat(existing)
                if bg is not None and bg.isValid():
                    if is_checked:
                        dull_bg = QColor(bg.red(), bg.green(), bg.blue(), 55)
                        fmt.setBackground(dull_bg)
                        if dim_color is not None:
                            fmt.setForeground(dim_color)
                    else:
                        fmt.setBackground(bg)
                        pal = get_active_palette()
                        existing_fg = existing.foreground().color()
                        is_default_fg = (
                            not existing.foreground().isOpaque()
                            or existing_fg.name().lower() in (
                                "#ffffff",
                                "#dcdcdc",
                                pal.text_primary.lower(),
                                pal.text_editor.lower(),
                            )
                        )
                        if is_default_fg:
                            if bg.lightness() < 128:
                                fmt.setForeground(QColor("#ffffff"))
                            else:
                                fmt.setForeground(QColor("#111111"))
                if fg is not None and fg.isValid():
                    if is_checked and dim_color is not None:
                        fmt.setForeground(dim_color)
                    else:
                        fmt.setForeground(fg)
                if font_size:
                    fmt.setFontPointSize(font_size)
                self.setFormat(pos, run_end - pos, fmt)

            pos = run_end

    def _format(self, text: str, py_start: int, py_len: int, fmt: QTextCharFormat) -> None:
        """Call self.setFormat converting Python char indices to Qt UTF-16 offsets."""
        if text.isascii():
            self.setFormat(py_start, py_len, fmt)
            return
        u16_start = len(text[:py_start].encode("utf-16-le")) // 2 if py_start > 0 else 0
        u16_count = len(text[py_start : py_start + py_len].encode("utf-16-le")) // 2
        self.setFormat(u16_start, u16_count, fmt)

    def highlightBlock(self, text: str) -> None:
        """Apply cursor-aware Obsidian-style highlighting to the current block."""
        block_num = self.currentBlock().blockNumber()
        view_mode = getattr(self, "view_mode", "live")
        is_source = view_mode == "source"
        if is_source:
            is_active = True
            cursor_pos = 0
        elif view_mode == "read":
            is_active = False
            cursor_pos = -1
        else:
            is_active = block_num == self.active_block_number
            cursor_pos = self.cursor_pos_in_block if is_active else -1

        # 0. Check multi-line region overrides (Tables, Display Math, Mermaid)
        if block_num in self._block_modes:
            mode, pt_size = self._block_modes[block_num]
            if mode == "inactive_table":
                self.setCurrentBlockState(0)
                tall_fmt = QTextCharFormat()
                tall_fmt.setFontPointSize(pt_size)
                tall_fmt.setForeground(QColor(0, 0, 0, 0))
                if text:
                    self._format(text, 0, 1, tall_fmt)
                    if len(text) > 1:
                        self._format(text, 1, len(text) - 1, self.hidden_format)
                return

            if mode == "active_table":
                self.setCurrentBlockState(0)
                if is_table_separator(text):
                    self.setFormat(0, len(text), self.source_table_pipe_format)
                else:
                    self.setFormat(0, len(text), self.source_table_format)
                    self._apply_inline_rules(text, is_active=True, base_point_size=None, base_bold=False, base_color=None)
                    for m in re.finditer(r"\|", text):
                        self.setFormat(m.start(), 1, self.source_table_pipe_format)
                return

            if mode in ("inactive_math", "inactive_mermaid", "inactive_code", "inactive_date", "inactive_video", "inactive_image"):
                self.setCurrentBlockState(0)
                tall_fmt = QTextCharFormat()
                tall_fmt.setFontPointSize(pt_size)
                tall_fmt.setForeground(QColor(0, 0, 0, 0))
                if text:
                    self._format(text, 0, 1, tall_fmt)
                    if len(text) > 1:
                        self._format(text, 1, len(text) - 1, self.hidden_format)
                else:
                    self.setFormat(0, 1, tall_fmt)
                return

            if mode in ("active_video", "active_image"):
                self.setCurrentBlockState(0)
                self.setFormat(0, len(text), self.code_block_format)
                return

            if mode == "active_code":
                is_closing_code = any(cr.end_block == block_num for cr in self.code_regions) or (
                    any(cr.start_block < block_num <= cr.end_block for cr in self.code_regions)
                    and FENCE_RE.match(text) is not None
                )
                self.setCurrentBlockState(0 if is_closing_code else 1)
                if FENCE_RE.match(text):
                    self.setFormat(0, len(text), self.marker_format)
                else:
                    self.setFormat(0, len(text), self.code_block_format)
                return

            if mode == "active_math":
                self.setCurrentBlockState(0)
                self.setFormat(0, len(text), self.math_source_format)
                if FENCE_DISPLAY_MATH_RE.match(text):
                    self.setFormat(0, len(text), self.marker_format)
                elif SINGLE_LINE_DISPLAY_MATH_RE.match(text):
                    open_m = re.search(r"^\s*(\$\$|\\+\[)", text)
                    close_m = re.search(r"(\$\$|\\+\])\s*$", text)
                    if open_m:
                        self.setFormat(open_m.start(1), len(open_m.group(1)), self.marker_format)
                    if close_m:
                        self.setFormat(close_m.start(1), len(close_m.group(1)), self.marker_format)
                return

            if mode == "active_mermaid":
                self.setCurrentBlockState(0)
                if MERMAID_OPEN_RE.match(text) or MERMAID_CLOSE_RE.match(text):
                    self.setFormat(0, len(text), self.marker_format)
                else:
                    self.setFormat(0, len(text), self.code_block_format)
                return

        # 1. Multi-line fenced code blocks (```)
        if self._handle_code_blocks(text, is_active):
            return

        # 2. Horizontal rules (---, ***, ___)
        if HR_RE.match(text):
            if is_active:
                self.setFormat(0, len(text), self.hr_format)
            else:
                hr_inactive_fmt = QTextCharFormat()
                hr_inactive_fmt.setForeground(QColor(0, 0, 0, 0))
                self.setFormat(0, len(text), hr_inactive_fmt)
            return

        # 2.5 Dynamic Date Badge (@date(...))
        if DATE_PATTERN.match(text):
            self._format(text, 0, len(text), self.date_keyword_format)
            return

        base_point_size: Optional[int] = None
        base_bold: bool = False
        base_color: Optional[QColor] = None

        # 3. Headings (# H1 .. ###### H6)
        h_match = HEADING_RE.match(text)
        if h_match:
            hashes, spaces, _ = h_match.groups()
            base_point_size, base_bold, base_color = self._apply_heading_line(
                text, 0, hashes, spaces, is_active, cursor_pos
            )

        # 4. Checkboxes (- [ ] / - [] / - [x])
        is_checked = False
        cb_match = CHECKBOX_RE.match(text) if not h_match else None
        if cb_match:
            indent, prefix, status, _ = cb_match.groups()
            prefix_start = len(indent)
            prefix_len = len(prefix)
            is_checked = status.lower() == "x"
            if is_source:
                self._format(text, prefix_start, prefix_len, self.list_marker_format)
            else:
                self._format(text, prefix_start, prefix_len, self.checkbox_prefix_format)

            if is_checked:
                if not is_source:
                    # Eliminate horizontal layout shift between '[ ]' and '[x]'
                    bracket_open = text.find("[", prefix_start)
                    if bracket_open != -1:
                        self._format(text, bracket_open + 1, 1, self.checkbox_x_format)
                text_start = prefix_start + prefix_len
                self._format(text, text_start, len(text) - text_start, self.checked_task_format)

        # 5. Blockquotes (> quote)
        q_match = QUOTE_RE.match(text) if not (h_match or cb_match) else None
        if q_match:
            prefix = q_match.group(1)
            prefix_len = len(prefix)
            is_marker_active = is_active and (cursor_pos <= prefix_len)
            self._format(text, 0, len(text), self.quote_format)
            if is_marker_active:
                self._format(text, 0, len(prefix), self.quote_bar_format)
            else:
                self._format(text, 0, len(prefix), self.hidden_format)

            # Check if content inside blockquote is a heading, checkbox, or list
            inner_text = text[len(prefix):]
            inner_h = HEADING_RE.match(inner_text)
            inner_cb = CHECKBOX_RE.match(inner_text) if not inner_h else None
            if inner_h:
                hashes, h_space, _ = inner_h.groups()
                base_point_size, base_bold, base_color = self._apply_heading_line(
                    text, len(prefix), hashes, h_space, is_active, cursor_pos
                )
            elif inner_cb:
                l_indent, l_prefix, l_status, _ = inner_cb.groups()
                p_start = len(prefix) + len(l_indent)
                if is_source:
                    self._format(text, p_start, len(l_prefix), self.list_marker_format)
                else:
                    self._format(text, p_start, len(l_prefix), self.checkbox_prefix_format)
                if l_status.lower() == "x":
                    is_checked = True
                    if not is_source:
                        bracket_open = text.find("[", p_start)
                        if bracket_open != -1:
                            self._format(text, bracket_open + 1, 1, self.checkbox_x_format)
                    t_start = p_start + len(l_prefix)
                    self._format(text, t_start, len(text) - t_start, self.checked_task_format)
            else:
                inner_list = LIST_RE.match(inner_text)
                if inner_list:
                    l_indent, l_marker, l_sp, _ = inner_list.groups()
                    m_start = len(prefix) + len(l_indent)
                    inner_prefix_len = len(prefix) + len(l_indent) + len(l_marker) + len(l_sp)
                    inner_marker_active = is_active and (cursor_pos < inner_prefix_len)
                    if l_marker in ("-", "*", "+"):
                        if inner_marker_active:
                            self._format(text, m_start, len(l_marker), self.list_marker_format)
                            self._format(text, m_start + len(l_marker), len(l_sp), self.marker_format)
                        else:
                            self._format(text, m_start, len(l_marker) + len(l_sp), self.bullet_hide_format)
                    else:
                        self._format(text, m_start, len(l_marker), self.ordered_list_format)
                        if inner_marker_active:
                            self._format(text, m_start + len(l_marker), len(l_sp), self.marker_format)
                        else:
                            self._format(text, m_start + len(l_marker), len(l_sp), self.ordered_list_space_format)

        # 6. Standard Bullet / Numbered Lists (- item, 1. item)
        list_match = LIST_RE.match(text) if not (h_match or cb_match or q_match) else None
        if list_match:
            indent, marker, space, _ = list_match.groups()
            m_start = len(indent)
            prefix_len = len(indent) + len(marker) + len(space)
            is_marker_active = is_active and (cursor_pos < prefix_len)
            if marker in ("-", "*", "+"):
                if is_marker_active:
                    self._format(text, m_start, len(marker), self.list_marker_format)
                    self._format(text, m_start + len(marker), len(space), self.marker_format)
                else:
                    self._format(text, m_start, len(marker) + len(space), self.bullet_hide_format)
            else:
                self._format(text, m_start, len(marker), self.ordered_list_format)
                if is_marker_active:
                    self._format(text, m_start + len(marker), len(space), self.marker_format)
                else:
                    self._format(text, m_start + len(marker), len(space), self.ordered_list_space_format)

        # 7. Inline formatting (**bold**, *italic*, `code`, ~~strike~~, [link](url), $math$, HTML, #tag)
        self._apply_inline_rules(
            text, is_active, base_point_size, base_bold, base_color, is_checked=is_checked
        )

    def _build_heading_format(self, level: int) -> tuple[QTextCharFormat, int, QColor]:
        """Build QTextCharFormat, scaled point size, and color for heading `level` (1..6)."""
        raw_pt = self.HEADING_SIZES.get(level, 16)
        point_size = max(10, int(round(raw_pt * getattr(self, "ui_scale", 1.0))))
        pal = get_active_palette()
        heading_map = self.HEADING_COLORS if pal.is_dark else self.LIGHT_HEADING_COLORS
        color = QColor(heading_map.get(level, pal.text_primary))

        h_fmt = QTextCharFormat()
        h_fmt.setFontPointSize(point_size)
        h_fmt.setFontWeight(QFont.Weight.Bold)
        h_fmt.setForeground(color)
        return h_fmt, point_size, color

    def _apply_heading_line(
        self,
        text: str,
        start_offset: int,
        hashes: str,
        spaces: str,
        is_active: bool,
        cursor_pos: int,
    ) -> tuple[int, bool, QColor]:
        """Apply heading formatting starting at `start_offset` and return (pt_size, True, color)."""
        level = len(hashes)
        prefix_len = len(hashes) + len(spaces)
        h_fmt, point_size, color = self._build_heading_format(level)
        self._format(text, start_offset, len(text) - start_offset, h_fmt)

        is_marker_active = is_active and (cursor_pos <= start_offset + prefix_len)
        if is_marker_active:
            active_marker = QTextCharFormat(h_fmt)
            active_marker.setForeground(QColor(get_active_palette().md_syntax_marker))
            self._format(text, start_offset, prefix_len, active_marker)
        else:
            self._format(text, start_offset, prefix_len, self.hidden_format)
        return point_size, True, color

    def _apply_inline_rules(
        self,
        text: str,
        is_active: bool,
        base_point_size: Optional[int],
        base_bold: bool,
        base_color: Optional[QColor],
        is_checked: bool = False,
    ) -> None:
        """Apply inline markdown styles and hide syntax markers when line is inactive."""
        is_source = getattr(self, "view_mode", "live") == "source"
        dim_color = self.checked_task_format.foreground().color()
        pal = get_active_palette()
        code_spans: List[tuple[int, int]] = []
        math_spans: List[tuple[int, int]] = []

        # 1. Inline code: `code` (collected first so inner delimiters/escapes are untouched)
        if "`" in text:
            for m in INLINE_CODE_RE.finditer(text):
                start, end = m.span()
                code_spans.append((start, end))
                fmt = QTextCharFormat(self.inline_code_format)
                if base_point_size:
                    fmt.setFontPointSize(base_point_size)
                if is_checked:
                    fmt.setForeground(dim_color)
                self._format(text, start + 1, (end - start) - 2, fmt)
                self._format_markers(text, start, end, 1, is_active, base_point_size)

        # 2. Inline Math: $...$ or \(...\)
        if "$" in text or "\\" in text:
            for m in INLINE_MATH_RE.finditer(text):
                start, end = m.span()
                if self._in_spans(start, end, code_spans):
                    continue
                math_spans.append((start, end))
                if m.group(1) is not None:
                    expr = m.group(1)
                    open_len = 1
                    close_len = 1
                else:
                    expr = m.group(2)
                    open_len = m.start(2) - start
                    close_len = end - m.end(2)

                if is_active:
                    fmt = QTextCharFormat(self.math_source_format)
                    if base_point_size:
                        fmt.setFontPointSize(base_point_size)
                    if is_checked:
                        fmt.setForeground(dim_color)
                    self._format(text, start + open_len, (end - close_len) - (start + open_len), fmt)
                    self._format(text, start, open_len, self.marker_format)
                    self._format(text, end - close_len, close_len, self.marker_format)
                else:
                    pix = render_math_to_pixmap(expr, font_size=15.0, display_mode=False)
                    target_w = pix.width() / pix.devicePixelRatio()
                    span_len = max(1, end - start)
                    self._format(text, start, span_len, self.hidden_format)
                    spacer_fmt = QTextCharFormat()
                    spacer_fmt.setForeground(QColor(0, 0, 0, 0))
                    spacer_fmt.setFontLetterSpacingType(QFont.SpacingType.AbsoluteSpacing)
                    spacer_fmt.setFontLetterSpacing(max(0.0, target_w - 6.0))
                    self._format(text, start, 1, spacer_fmt)

        protected_spans = code_spans + math_spans

        # 3. Escaped Markdown punctuation (\*, \#, \`, \~, \_, \\, etc.)
        if "\\" in text:
            for m in ESCAPE_RE.finditer(text):
                bs_start = m.start()
                if self._in_spans(bs_start, m.end(), protected_spans):
                    continue
                if is_source or (is_active and bs_start <= self.cursor_pos_in_block <= m.end()):
                    bs_fmt = QTextCharFormat(self.marker_format)
                    if base_point_size:
                        bs_fmt.setFontPointSize(base_point_size)
                    self._format(text, bs_start, 1, bs_fmt)
                else:
                    self._format(text, bs_start, 1, self.hidden_format)

        # 4. Bold+Italic (***text*** / ___text___), Bold (**text** / __text__), Italic (*text* / _text_)
        bold_italic_spans: List[tuple[int, int]] = []
        if "*" in text or "_" in text:
            bold_weight = QFont.Weight.Bold if base_bold else QFont.Weight.DemiBold
            bold_fg = dim_color if is_checked else (base_color if base_color else QColor(pal.text_primary))

            for m in BOLD_ITALIC_RE.finditer(text):
                start, end = m.span()
                if self._in_spans(start, end, protected_spans):
                    continue
                bold_italic_spans.append((start, end))
                self._merge_inline_style(
                    text,
                    start + 3,
                    (end - start) - 6,
                    weight=bold_weight,
                    italic=True,
                    fg=bold_fg,
                    font_size=base_point_size,
                )
                self._format_markers(text, start, end, 3, is_active, base_point_size)

            for m in BOLD_RE.finditer(text):
                marker = m.group(1) or m.group(3) or "**"
                marker_len = len(marker)
                start, end = m.span()
                if self._in_spans(start, end, protected_spans):
                    continue
                if any(bs <= start and end <= be and (start == bs or end == be) for bs, be in bold_italic_spans):
                    continue
                self._merge_inline_style(
                    text,
                    start + marker_len,
                    (end - start) - 2 * marker_len,
                    weight=bold_weight,
                    fg=bold_fg,
                    font_size=base_point_size,
                )
                self._format_markers(text, start, end, marker_len, is_active, base_point_size)

            for m in ITALIC_RE.finditer(text):
                start, end = m.span()
                if self._in_spans(start, end, protected_spans):
                    continue
                if any(bs <= start and end <= be and (start == bs or end == be) for bs, be in bold_italic_spans):
                    continue
                self._merge_inline_style(
                    text,
                    start + 1,
                    (end - start) - 2,
                    italic=True,
                    fg=dim_color if is_checked else None,
                    font_size=base_point_size,
                )
                self._format_markers(text, start, end, 1, is_active, base_point_size)

        # 5. Strikethrough: ~~text~~ or ~text~
        if "~" in text:
            for m in STRIKE_RE.finditer(text):
                tildes = len(m.group(1))
                start, end = m.span()
                if self._in_spans(start, end, protected_spans):
                    continue
                self._merge_inline_style(
                    text,
                    start + tildes,
                    (end - start) - 2 * tildes,
                    strikeout=True,
                    fg=dim_color if is_checked else self.strike_format.foreground().color(),
                    font_size=base_point_size,
                )
                self._format_markers(text, start, end, tildes, is_active, base_point_size)

        # HTML tags: <u>, <mark>, <kbd>
        if "<" in text:
            for m in HTML_U_RE.finditer(text):
                g1_s, g1_e = m.span(1)
                g2_s, g2_e = m.span(2)
                g3_s, g3_e = m.span(3)
                self._merge_inline_style(
                    text,
                    g2_s,
                    g2_e - g2_s,
                    underline=True,
                    fg=dim_color if is_checked else None,
                    font_size=base_point_size,
                )
                syn_fmt = self.marker_format if is_source else self.hidden_format
                self._format(text, g1_s, g1_e - g1_s, syn_fmt)
                self._format(text, g3_s, g3_e - g3_s, syn_fmt)

            for m in HTML_MARK_RE.finditer(text):
                g1_s, g1_e = m.span(1)
                custom_bg = m.group(2)
                g3_s, g3_e = m.span(3)
                g4_s, g4_e = m.span(4)
                bg_color = QColor(custom_bg) if custom_bg else self.mark_format.background().color()
                self._merge_color_range(
                    text,
                    g3_s,
                    g3_e - g3_s,
                    bg=bg_color if bg_color.isValid() else None,
                    font_size=base_point_size,
                    is_checked=is_checked,
                    dim_color=dim_color,
                )
                syn_fmt = self.marker_format if is_source else self.hidden_format
                self._format(text, g1_s, g1_e - g1_s, syn_fmt)
                self._format(text, g4_s, g4_e - g4_s, syn_fmt)

            for m in HTML_SPAN_COLOR_RE.finditer(text):
                g1_s, g1_e = m.span(1)
                color_hex = m.group(2)
                g3_s, g3_e = m.span(3)
                g4_s, g4_e = m.span(4)
                c = QColor(color_hex)
                self._merge_color_range(
                    text,
                    g3_s,
                    g3_e - g3_s,
                    fg=c if c.isValid() else None,
                    font_size=base_point_size,
                    is_checked=is_checked,
                    dim_color=dim_color,
                )
                syn_fmt = self.marker_format if is_source else self.hidden_format
                self._format(text, g1_s, g1_e - g1_s, syn_fmt)
                self._format(text, g4_s, g4_e - g4_s, syn_fmt)

            for m in HTML_KBD_RE.finditer(text):
                g1_s, g1_e = m.span(1)
                g2_s, g2_e = m.span(2)
                g3_s, g3_e = m.span(3)
                fmt = QTextCharFormat(self.kbd_format)
                if base_point_size:
                    fmt.setFontPointSize(base_point_size)
                if not is_active:
                    fmt.setForeground(QColor(0, 0, 0, 0))
                    fmt.setBackground(QColor(0, 0, 0, 0))
                elif is_checked:
                    fmt.setForeground(dim_color)
                self._format(text, g2_s, g2_e - g2_s, fmt)
                syn_fmt = self.marker_format if is_active else self.hidden_format
                self._format(text, g1_s, g1_e - g1_s, syn_fmt)
                self._format(text, g3_s, g3_e - g3_s, syn_fmt)

        # Footnotes: [^1]: definition and inline [^1] references
        if "[^" in text:
            pal = get_active_palette()
            def_m = FOOTNOTE_DEF_RE.match(text)
            if def_m:
                marker_s, marker_e = def_m.span(2)
                caret_pos = marker_s + 1
                body_s, body_e = def_m.span(4)
                def_marker_fmt = QTextCharFormat()
                if base_point_size:
                    def_marker_fmt.setFontPointSize(base_point_size)
                def_marker_fmt.setForeground(dim_color if is_checked else QColor(pal.md_link))
                def_marker_fmt.setFontWeight(QFont.Weight.DemiBold)
                self._format(text, marker_s, marker_e - marker_s, def_marker_fmt)
                if not is_active:
                    self._format(text, caret_pos, 1, self.hidden_format)
                if body_e > body_s and not is_checked:
                    body_fmt = QTextCharFormat()
                    if base_point_size:
                        body_fmt.setFontPointSize(base_point_size)
                    body_fmt.setForeground(QColor(pal.text_secondary))
                    self._format(text, body_s, body_e - body_s, body_fmt)
            else:
                fn_code_spans = [cm.span() for cm in INLINE_CODE_RE.finditer(text)] if "`" in text else []
                for m in FOOTNOTE_REF_RE.finditer(text):
                    f_start, f_end = m.span(1)
                    if any(cs <= f_start and f_end <= ce for cs, ce in fn_code_spans):
                        continue
                    fn_fmt = QTextCharFormat()
                    fn_fmt.setForeground(dim_color if is_checked else QColor(pal.md_link))
                    fn_fmt.setFontWeight(QFont.Weight.DemiBold)
                    if not is_active:
                        fn_fmt.setVerticalAlignment(QTextCharFormat.VerticalAlignment.AlignSuperScript)
                    elif base_point_size:
                        fn_fmt.setFontPointSize(base_point_size)
                    self._format(text, f_start, f_end - f_start, fn_fmt)
                    if not is_active:
                        self._format(text, f_start + 1, 1, self.hidden_format)

        # Links: [text](url), <url>, and raw https:// urls
        if "[" in text or "http://" in text or "https://" in text or "ftp://" in text:
            code_spans: Optional[List[tuple[int, int]]] = None
            math_spans: Optional[List[tuple[int, int]]] = None

            for m in LINK_RE.finditer(text):
                m_start, m_end = m.span()

                # Skip if link is inside inline code or inline math
                if "`" in text:
                    if code_spans is None:
                        code_spans = [cm.span() for cm in INLINE_CODE_RE.finditer(text)]
                    if any(cs <= m_start and m_end <= ce for cs, ce in code_spans):
                        continue
                if "$" in text or "\\" in text:
                    if math_spans is None:
                        math_spans = [mm.span() for mm in INLINE_MATH_RE.finditer(text)]
                    if any(ms <= m_start and m_end <= me for ms, me in math_spans):
                        continue

                if m.group(1):
                    # Markdown link: [text](url) — merge link color + underline over inner bold/italic/code
                    g1_start, g1_end = m.span(1)
                    g2_start, g2_end = m.span(2)
                    g3_start, g3_end = m.span(3)
                    link_fg = dim_color if is_checked else self.link_format.foreground().color()
                    self._merge_inline_style(
                        text,
                        g2_start,
                        g2_end - g2_start,
                        underline=True,
                        fg=link_fg,
                        weight=(QFont.Weight.Bold if base_bold else None),
                        font_size=base_point_size,
                    )
                    show_link_syntax = (
                        getattr(self, "view_mode", "live") == "source"
                        or (is_active and m_start <= self.cursor_pos_in_block <= m_end)
                    )
                    syntax_fmt = self.marker_format if show_link_syntax else self.hidden_format
                    self._format(text, g1_start, g1_end - g1_start, syntax_fmt)
                    self._format(text, g3_start, g3_end - g3_start, syntax_fmt)

                elif m.group(4):
                    # Autolink: <https://url>
                    g4_start, g4_end = m.span(4)
                    g5_start, g5_end = m.span(5)
                    g6_start, g6_end = m.span(6)
                    fmt = QTextCharFormat(self.link_format)
                    if base_point_size:
                        fmt.setFontPointSize(base_point_size)
                    if is_checked:
                        fmt.setForeground(dim_color)
                    if base_bold:
                        fmt.setFontWeight(QFont.Weight.Bold)
                    self._format(text, g5_start, g5_end - g5_start, fmt)

                    show_link_syntax = (
                        getattr(self, "view_mode", "live") == "source"
                        or (is_active and m_start <= self.cursor_pos_in_block <= m_end)
                    )
                    syntax_fmt = self.marker_format if show_link_syntax else self.hidden_format
                    self._format(text, g4_start, g4_end - g4_start, syntax_fmt)
                    self._format(text, g6_start, g6_end - g6_start, syntax_fmt)

                elif m.group(7):
                    # Raw URL: https://example.com
                    raw = m.group(7)
                    clean_raw = raw.rstrip(".,;:!?*~'\"")
                    if not clean_raw:
                        continue
                    raw_start = m.start(7)
                    raw_len = len(clean_raw)
                    fmt = QTextCharFormat(self.link_format)
                    if base_point_size:
                        fmt.setFontPointSize(base_point_size)
                    if is_checked:
                        fmt.setForeground(dim_color)
                    if base_bold:
                        fmt.setFontWeight(QFont.Weight.Bold)
                    elif "*" in text or "_" in text:
                        for bm in BOLD_RE.finditer(text):
                            if bm.start() <= raw_start and raw_start + raw_len <= bm.end():
                                fmt.setFontWeight(QFont.Weight.DemiBold)
                                break
                    if "*" in text or "_" in text:
                        for im in ITALIC_RE.finditer(text):
                            if im.start() <= raw_start and raw_start + raw_len <= im.end():
                                fmt.setFontItalic(True)
                                break
                    self._format(text, raw_start, raw_len, fmt)

        # Tags: #tag (not headings and not inside HTML tags)
        if "#" in text and not base_point_size:
            html_tag_spans = []
            for tm in re.finditer(r"<{0,1}(?:mark|span|u|b|i|strong|em|code)[^>]*>", text, re.IGNORECASE):
                html_tag_spans.append(tm.span())
            if "<" in text and ">" in text:
                for tm in re.finditer(r"<[^>]+>", text):
                    html_tag_spans.append(tm.span())

            for m in TAG_RE.finditer(text):
                start, end = m.span(1)
                if any(ts <= start and end <= te for ts, te in html_tag_spans):
                    continue
                if is_checked:
                    fmt = QTextCharFormat(self.tag_format)
                    fmt.setForeground(dim_color)
                    self._format(text, start, end - start, fmt)
                else:
                    self._format(text, start, end - start, self.tag_format)

    def _format_markers(
        self,
        text: str,
        start: int,
        end: int,
        marker_len: int,
        is_active: bool,
        base_point_size: Optional[int],
    ) -> None:
        """Style opening and closing inline markdown delimiters."""
        should_reveal = (
            getattr(self, "view_mode", "live") == "source"
            or (is_active and (start <= self.cursor_pos_in_block <= end))
        )
        if should_reveal:
            m_fmt = QTextCharFormat(self.marker_format)
            if base_point_size:
                m_fmt.setFontPointSize(base_point_size)
            self._format(text, start, marker_len, m_fmt)
            self._format(text, end - marker_len, marker_len, m_fmt)
        else:
            self._format(text, start, marker_len, self.hidden_format)
            self._format(text, end - marker_len, marker_len, self.hidden_format)

    def _handle_code_blocks(self, text: str, is_active: bool) -> bool:
        """Handle multi-line fenced code blocks (```)."""
        prev_state = self.previousBlockState()
        is_fence = FENCE_RE.match(text) is not None

        if prev_state == 1:
            if is_fence:
                self.setCurrentBlockState(0)
                self.setFormat(
                    0,
                    len(text),
                    self.marker_format if is_active else self.hidden_format,
                )
            else:
                self.setCurrentBlockState(1)
                self.setFormat(0, len(text), self.code_block_format)
            return True

        if is_fence:
            self.setCurrentBlockState(1)
            self.setFormat(
                0,
                len(text),
                self.marker_format if is_active else self.hidden_format,
            )
            return True

        self.setCurrentBlockState(0)
        return False
