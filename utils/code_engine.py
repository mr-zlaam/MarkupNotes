"""Syntax highlighting and native vector card renderer for code blocks."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import List, Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPen,
    QSyntaxHighlighter,
    QTextCharFormat,
    QTextDocument,
)

from ui.theme import get_active_palette

FENCE_CODE_RE = re.compile(r"^\s*(?:>+\s*)*```([a-zA-Z0-9_-]*)")

PYTHON_KEYWORDS = {
    "def", "class", "return", "if", "else", "elif", "for", "while", "in", "is",
    "not", "and", "or", "import", "from", "as", "try", "except", "finally",
    "raise", "with", "lambda", "pass", "break", "continue", "yield", "assert",
    "None", "True", "False", "async", "await", "self",
}
PYTHON_BUILTINS = {
    "print", "range", "len", "int", "str", "float", "list", "dict", "set",
    "tuple", "open", "type", "ValueError", "TypeError", "Exception", "sum",
    "max", "min", "abs", "enumerate", "zip", "map", "filter", "all", "any",
}

JS_KEYWORDS = {
    "function", "const", "let", "var", "return", "if", "else", "for", "while",
    "import", "export", "from", "default", "class", "new", "this", "async",
    "await", "true", "false", "null", "undefined", "try", "catch", "throw",
    "typeof", "instanceof", "switch", "case", "break",
}
JS_BUILTINS = {
    "console", "log", "error", "warn", "document", "window", "Math", "JSON",
    "Promise", "Array", "Object", "String", "Number", "Boolean", "Set", "Map",
}

BASH_KEYWORDS = {
    "echo", "sudo", "cd", "ls", "grep", "mkdir", "rm", "cat", "curl", "chmod",
    "export", "source", "if", "then", "else", "elif", "fi", "for", "do",
    "done", "case", "esac", "return", "exit",
}

TOKEN_RE = re.compile(
    r"""
    (?P<COMMENT>(?:\#|//).*$)
    |(?P<STRING>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')
    |(?P<NUMBER>\b\d+(?:\.\d+)?\b)
    |(?P<IDENT>[a-zA-Z_]\w*)
    |(?P<OP>===|!==|==|!=|<=|>=|\+=|-=|\*=|/=|%=|\*\*|//|=>|[+\-*/%=<>!&|^~])
    |(?P<SPACE>\s+)
    |(?P<OTHER>.)
    """,
    re.VERBOSE,
)


@dataclass
class CodeRegion:
    """Represents a fenced code block in the document."""

    start_block: int
    end_block: int
    language: str
    lines: List[str]


def find_code_regions(doc: QTextDocument) -> List[CodeRegion]:
    """Scan a QTextDocument for ```lang ... ``` fenced code blocks (skipping mermaid)."""
    regions: List[CodeRegion] = []
    block = doc.firstBlock()
    while block.isValid():
        text = block.text()
        if "```" in text:
            m = FENCE_CODE_RE.match(text)
            if m:
                lang = m.group(1).lower().strip()
                if lang != "mermaid":
                    start_num = block.blockNumber()
                    lines: List[str] = []
                    cur = block.next()
                    closed = False
                    while cur.isValid():
                        jt = cur.text()
                        if "```" in jt and FENCE_CODE_RE.match(jt):
                            closed = True
                            break
                        # Strip blockquote prefix if embedded
                        clean_line = re.sub(r"^(?:>\s*)+", "", jt)
                        lines.append(clean_line)
                        cur = cur.next()
                    if closed:
                        regions.append(
                            CodeRegion(
                                start_block=start_num,
                                end_block=cur.blockNumber(),
                                language=lang,
                                lines=lines,
                            )
                        )
                        block = cur.next()
                        continue
        block = block.next()
    return regions


def tokenize_code_line(line: str, lang: str) -> List[Tuple[str, QColor]]:
    """Tokenize a single code line into (text, color) tuples."""
    tokens: List[Tuple[str, QColor]] = []
    is_js = lang in ("javascript", "js", "typescript", "ts")
    is_bash = lang in ("bash", "sh", "shell", "zsh")

    if is_js:
        keywords = JS_KEYWORDS
        builtins = JS_BUILTINS
    elif is_bash:
        keywords = BASH_KEYWORDS
        builtins = set()
    else:
        # Default Python + generic
        keywords = PYTHON_KEYWORDS | JS_KEYWORDS
        builtins = PYTHON_BUILTINS | JS_BUILTINS

    pal = get_active_palette()
    is_dark = pal.is_dark
    c_kw = "#ff7b72" if is_dark else "#cf222e"
    c_bi = "#79c0ff" if is_dark else "#0550ae"
    c_tx = "#e6edf3" if is_dark else "#24292f"
    c_st = "#a5d6ff" if is_dark else "#0a3069"
    c_nm = "#d2a8ff" if is_dark else "#8250df"
    c_cm = "#8b949e" if is_dark else "#6e7781"
    c_op = "#f0883e" if is_dark else "#953800"

    for m in TOKEN_RE.finditer(line):
        kind = m.lastgroup
        val = m.group(0)
        if kind == "IDENT":
            if val in keywords:
                col = QColor(c_kw)
            elif val in builtins:
                col = QColor(c_bi)
            else:
                col = QColor(c_tx)
        elif kind == "STRING":
            col = QColor(c_st)
        elif kind == "NUMBER":
            col = QColor(c_nm)
        elif kind == "COMMENT":
            col = QColor(c_cm)
        elif kind == "OP":
            col = QColor(c_op)
        else:
            col = QColor(c_tx)
        tokens.append((val, col))
    return tokens


def get_code_content_width(region: CodeRegion, ui_scale: float = 1.0) -> float:
    """Calculate the max natural width of all lines in the code block."""
    code_font = QFont("DejaVu Sans Mono", -1)
    code_font.setPixelSize(max(9, int(round(13 * ui_scale))))
    fm = QFontMetricsF(code_font)
    max_w = 0.0
    for line in region.lines:
        w = fm.horizontalAdvance(line)
        if w > max_w:
            max_w = w
    return max_w + (36.0 * ui_scale)  # 16px left + 20px right margin


def get_code_gutter_width(region: CodeRegion, fm: Optional[QFontMetricsF] = None, ui_scale: float = 1.0) -> float:
    """Return gutter width if line numbers are shown, based on total lines in the code block."""
    if fm is None:
        code_font = QFont("DejaVu Sans Mono", -1)
        code_font.setPixelSize(max(9, int(round(13 * ui_scale))))
        fm = QFontMetricsF(code_font)
    num_lines = max(1, len(region.lines))
    digit_count = max(2, len(str(num_lines)))
    return fm.horizontalAdvance("9" * digit_count) + (20.0 * ui_scale)


def get_code_scrollbar_geometry(
    card_rect: QRectF,
    content_width: float,
    scroll_x: float,
    gutter_width: float = 0.0,
    ui_scale: float = 1.0,
) -> Optional[Tuple[QRectF, QRectF, float]]:
    """Return (track_rect, thumb_rect, max_scroll) if code is wider than the card."""
    available_w = max(20.0 * ui_scale, card_rect.width() - gutter_width)
    if content_width <= available_w + 1.0:
        return None
    max_scroll = content_width - available_w
    clamped_scroll = max(0.0, min(scroll_x, max_scroll))
    track_h = max(3.0, round(5.0 * ui_scale))
    track_y = card_rect.bottom() - track_h - round(2.0 * ui_scale)
    track_x = card_rect.left() + gutter_width + round(8.0 * ui_scale)
    track_w = max(10.0 * ui_scale, available_w - round(16.0 * ui_scale))
    track_rect = QRectF(track_x, track_y, track_w, track_h)
    thumb_w = max(36.0 * ui_scale, min(track_w, track_w * (available_w / content_width)))
    scroll_range = max(1.0, track_w - thumb_w)
    thumb_x = track_rect.left() + (clamped_scroll / max_scroll) * scroll_range
    thumb_rect = QRectF(thumb_x, track_y, thumb_w, track_h)
    return track_rect, thumb_rect, max_scroll


def get_code_copy_button_rect(card_rect: QRectF, ui_scale: float = 1.0) -> QRectF:
    """Return the QRectF of the Copy button in the code card header."""
    header_h = round(28.0 * ui_scale)
    btn_w = round(58.0 * ui_scale)
    btn_h = round(20.0 * ui_scale)
    btn_x = card_rect.right() - btn_w - round(10.0 * ui_scale)
    btn_y = card_rect.top() + (header_h - btn_h) / 2.0
    return QRectF(btn_x, btn_y, btn_w, btn_h)


def get_code_edit_button_rect(card_rect: QRectF, ui_scale: float = 1.0) -> QRectF:
    """Return the QRectF of the Edit button in the code card header."""
    header_h = round(28.0 * ui_scale)
    copy_btn_w = round(58.0 * ui_scale)
    btn_w = round(48.0 * ui_scale)
    btn_h = round(20.0 * ui_scale)
    btn_x = card_rect.right() - copy_btn_w - round(10.0 * ui_scale) - btn_w - round(6.0 * ui_scale)
    btn_y = card_rect.top() + (header_h - btn_h) / 2.0
    return QRectF(btn_x, btn_y, btn_w, btn_h)


def render_code_card(
    painter: QPainter,
    card_rect: QRectF,
    region: CodeRegion,
    scroll_x: float = 0.0,
    is_copied: bool = False,
    is_copy_hovered: bool = False,
    is_edit_hovered: bool = False,
    show_line_numbers: bool = False,
    ui_scale: float = 1.0,
) -> None:
    """Render a rounded code card container with macOS dots, edit/copy buttons, and horizontal scrolling."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

    pal = get_active_palette()
    is_dark = pal.is_dark

    # 1. Card container background & border
    corner_r = round(8.0 * ui_scale, 1)
    painter.setPen(QPen(QColor(pal.border_strong), max(1.0, 1.2 * ui_scale)))
    painter.setBrush(QBrush(QColor(pal.code_card_bg)))
    painter.drawRoundedRect(card_rect, corner_r, corner_r)

    # 2. Header bar (28px * ui_scale)
    header_h = round(28.0 * ui_scale)
    header_rect = QRectF(card_rect.left(), card_rect.top(), card_rect.width(), header_h)
    painter.setBrush(QBrush(QColor(pal.bg_surface if not is_dark else "#202026")))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawRoundedRect(header_rect, corner_r, corner_r)
    square_h = round(10.0 * ui_scale)
    painter.drawRect(QRectF(card_rect.left(), card_rect.top() + header_h - square_h, card_rect.width(), square_h))

    # Divider line under header
    painter.setPen(QPen(QColor(pal.border_default), 1.0))
    painter.drawLine(
        QPointF(card_rect.left(), card_rect.top() + header_h),
        QPointF(card_rect.right(), card_rect.top() + header_h),
    )

    # 3. macOS window dots
    dot_r = max(2.5, round(4.2 * ui_scale, 1))
    dots = [
        (QColor("#ff5f56"), 14.0 * ui_scale),
        (QColor("#ffbd2e"), 26.0 * ui_scale),
        (QColor("#27c93f"), 38.0 * ui_scale),
    ]
    painter.setPen(Qt.PenStyle.NoPen)
    for col, dx in dots:
        painter.setBrush(col)
        painter.drawEllipse(QPointF(card_rect.left() + dx, card_rect.top() + header_h / 2.0), dot_r, dot_r)

    btn_font = QFont("Cantarell", -1)
    btn_font.setPixelSize(max(8, int(round(11 * ui_scale))))
    btn_font.setWeight(QFont.Weight.DemiBold)
    painter.setFont(btn_font)

    btn_r = max(2.0, round(4.0 * ui_scale, 1))

    btn_border = pal.border_strong
    btn_bg = pal.bg_card if not is_dark else "#22222a"
    btn_bg_hover = pal.bg_hover if not is_dark else "#2c2c36"
    btn_fg = pal.text_primary if is_copy_hovered else pal.text_secondary

    # 4. Copy Button on header right
    copy_btn_rect = get_code_copy_button_rect(card_rect, ui_scale=ui_scale)
    if is_copied:
        painter.setPen(QPen(QColor(pal.success), 1.0))
        painter.setBrush(QBrush(QColor("#1b3826" if is_dark else "#e6f6ea")))
    else:
        painter.setPen(QPen(QColor(pal.text_dim if is_copy_hovered else btn_border), 1.0))
        painter.setBrush(QBrush(QColor(btn_bg_hover if is_copy_hovered else btn_bg)))
    painter.drawRoundedRect(copy_btn_rect, btn_r, btn_r)

    if is_copied:
        painter.setPen(QColor(pal.success))
    else:
        painter.setPen(QColor(btn_fg))
    painter.drawText(
        copy_btn_rect,
        int(Qt.AlignmentFlag.AlignCenter),
        "Copied!" if is_copied else "Copy",
    )

    # 5. Edit Button on header (left of copy button)
    edit_btn_rect = get_code_edit_button_rect(card_rect, ui_scale=ui_scale)
    painter.setPen(QPen(QColor(pal.text_dim if is_edit_hovered else btn_border), 1.0))
    painter.setBrush(QBrush(QColor(btn_bg_hover if is_edit_hovered else btn_bg)))
    painter.drawRoundedRect(edit_btn_rect, btn_r, btn_r)

    painter.setPen(QColor(pal.text_primary if is_edit_hovered else pal.text_secondary))
    painter.drawText(
        edit_btn_rect,
        int(Qt.AlignmentFlag.AlignCenter),
        "Edit",
    )

    # 6. Language badge (left of edit button)
    badge_name = region.language.upper() if region.language else "CODE"
    badge_font = QFont("Cantarell", -1)
    badge_font.setPixelSize(max(8, int(round(11 * ui_scale))))
    badge_font.setWeight(QFont.Weight.Bold)
    painter.setFont(badge_font)
    painter.setPen(QColor(pal.text_muted))
    badge_w = 82.0 * ui_scale
    badge_rect = QRectF(edit_btn_rect.left() - badge_w - round(8.0 * ui_scale), card_rect.top(), badge_w, header_h)
    painter.drawText(
        badge_rect,
        int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
        badge_name,
    )

    # 6. Code body lines with horizontal scrolling
    code_font = QFont("DejaVu Sans Mono", -1)
    code_font.setPixelSize(max(9, int(round(13 * ui_scale))))
    painter.setFont(code_font)
    fm = QFontMetricsF(code_font)
    line_h = round(22.0 * ui_scale)
    top_pad = round(8.0 * ui_scale)

    gutter_w = get_code_gutter_width(region, fm, ui_scale=ui_scale) if show_line_numbers else 0.0
    gutter_x = card_rect.left() + gutter_w

    content_w = get_code_content_width(region, ui_scale=ui_scale)
    available_w = max(20.0 * ui_scale, card_rect.width() - gutter_w)
    max_scroll = max(0.0, content_w - available_w)
    clamped_scroll = max(0.0, min(scroll_x, max_scroll))

    if show_line_numbers:
        painter.setPen(QPen(QColor(pal.border_default), 1.0))
        painter.drawLine(
            QPointF(gutter_x, card_rect.top() + header_h),
            QPointF(gutter_x, card_rect.bottom() - 1.0),
        )
        gutter_clip = QRectF(
            card_rect.left() + 1.0,
            card_rect.top() + header_h + 1.0,
            gutter_w - 1.0,
            card_rect.height() - header_h - 2.0,
        )

    # Clip to code content body so code never spills outside card or into gutter
    code_clip_left = gutter_x + 1.0
    code_clip_w = max(0.0, card_rect.right() - code_clip_left - 1.0)
    body_clip = QRectF(
        code_clip_left,
        card_rect.top() + header_h + 1.0,
        code_clip_w,
        card_rect.height() - header_h - 2.0,
    )

    curr_y = card_rect.top() + header_h + top_pad + fm.ascent()
    for idx, line in enumerate(region.lines, 1):
        if show_line_numbers:
            painter.save()
            painter.setClipRect(gutter_clip)
            painter.setFont(code_font)
            painter.setPen(QColor(pal.text_dim))
            num_str = str(idx)
            num_w = fm.horizontalAdvance(num_str)
            num_x = gutter_x - round(10.0 * ui_scale) - num_w
            painter.drawText(QPointF(num_x, curr_y), num_str)
            painter.restore()

        painter.save()
        painter.setClipRect(body_clip)
        painter.setFont(code_font)
        start_x = (gutter_x + round(12.0 * ui_scale)) if show_line_numbers else (card_rect.left() + round(16.0 * ui_scale))
        curr_x = start_x - clamped_scroll
        tokens = tokenize_code_line(line, region.language)
        for val, col in tokens:
            painter.setPen(col)
            painter.drawText(QPointF(curr_x, curr_y), val)
            curr_x += fm.horizontalAdvance(val)
        painter.restore()
        curr_y += line_h

    # 7. Horizontal scrollbar if code overflows card width
    painter.setClipping(False)
    sb_info = get_code_scrollbar_geometry(card_rect, content_w, clamped_scroll, gutter_width=gutter_w, ui_scale=ui_scale)
    if sb_info is not None:
        track_rect, thumb_rect, _ = sb_info
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(pal.bg_input)))
        painter.drawRoundedRect(track_rect, 2.5 * ui_scale, 2.5 * ui_scale)
        painter.setBrush(QBrush(QColor(pal.bg_scrollbar)))
        painter.drawRoundedRect(thumb_rect, 2.5 * ui_scale, 2.5 * ui_scale)

    painter.restore()


class CodeCardSyntaxHighlighter(QSyntaxHighlighter):
    """Lightweight syntax highlighter for the inline code card editor using tokenize_code_line."""

    def __init__(self, parent: QTextDocument, language: str = "") -> None:
        super().__init__(parent)
        self.language = language

    def highlightBlock(self, text: str) -> None:
        pos = 0
        for val, col in tokenize_code_line(text, self.language):
            length = len(val)
            if length > 0:
                fmt = QTextCharFormat()
                fmt.setForeground(col)
                self.setFormat(pos, length, fmt)
                pos += length
