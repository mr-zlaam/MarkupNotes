"""Markdown table parsing, auto-formatting, navigation, and custom vector rendering."""

from dataclasses import dataclass
import re
from typing import List, Optional, Tuple

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QPainter,
    QPen,
    QTextDocument,
)

from ui.theme import get_active_palette

TABLE_ROW_RE = re.compile(r"^\s*\|.*\|\s*$")
TABLE_SEP_CELL_RE = re.compile(r"^\s*:?-{2,}:?\s*$")
_CELL_INLINE_RE = re.compile(
    r"(`[^`\n]+`)"
    r"|(\*\*[^*\n]+\*\*|__[^_\n]+__)"
    r"|(?<!\*)\*(?!\*)([^*\n]+)(?<!\*)\*(?!\*)"
    r"|(~~[^~\n]+~~)"
    r"|(\[[^\]]+\]\([^)]+\))"
)


def _parse_cell_runs(raw_text: str) -> List[Tuple[str, str]]:
    """Split raw cell text into (kind, display_text) spans for rich table rendering."""
    text = raw_text.replace(r"\|", "|").replace(r"\$", "$").strip()
    if not text:
        return []
    runs: List[Tuple[str, str]] = []
    pos = 0
    for m in _CELL_INLINE_RE.finditer(text):
        if m.start() > pos:
            runs.append(("plain", clean_cell_text(text[pos : m.start()])))
        if m.group(1) is not None:
            runs.append(("code", m.group(1)[1:-1]))
        elif m.group(2) is not None:
            runs.append(("bold", clean_cell_text(m.group(2)[2:-2])))
        elif m.group(3) is not None:
            runs.append(("italic", clean_cell_text(m.group(3))))
        elif m.group(4) is not None:
            runs.append(("strike", clean_cell_text(m.group(4)[2:-2])))
        elif m.group(5) is not None:
            lm = re.match(r"^\[([^\]]+)\]\([^)]+\)$", m.group(5))
            runs.append(("link", clean_cell_text(lm.group(1) if lm else m.group(5))))
        pos = m.end()
    if pos < len(text):
        runs.append(("plain", clean_cell_text(text[pos:])))
    return [(k, v) for k, v in runs if v]


def _draw_cell_content(
    painter: QPainter,
    text_rect: QRectF,
    raw_text: str,
    alignment: Qt.AlignmentFlag,
    base_font: QFont,
    base_color: QColor,
) -> None:
    """Draw a table cell with inline code pills, bold, italic, strikethrough, and links."""
    if "`" not in raw_text and "*" not in raw_text and "_" not in raw_text and "~" not in raw_text and "[" not in raw_text:
        painter.setFont(base_font)
        painter.setPen(base_color)
        painter.drawText(text_rect, int(alignment), clean_cell_text(raw_text))
        return

    runs = _parse_cell_runs(raw_text)
    if not runs:
        return

    pal = get_active_palette()
    code_font = QFont("DejaVu Sans Mono", -1)
    if base_font.pixelSize() > 0:
        code_font.setPixelSize(max(9, int(round(base_font.pixelSize() * 0.88))))
    else:
        code_font.setPointSize(max(8, int(round(base_font.pointSize() * 0.88))))
    code_font.setFixedPitch(True)

    prepared: List[Tuple[str, str, QFont, QColor, float]] = []
    total_w = 0.0
    for kind, val in runs:
        f = QFont(base_font)
        col = QColor(base_color)
        pad = 0.0
        if kind == "code":
            f = code_font
            col = QColor(pal.md_code_fg)
            pad = 8.0
        elif kind == "bold":
            f.setWeight(QFont.Weight.Bold)
            col = QColor(pal.text_primary)
        elif kind == "italic":
            f.setItalic(True)
        elif kind == "strike":
            f.setStrikeOut(True)
            col = QColor(pal.text_muted)
        elif kind == "link":
            f.setUnderline(True)
            col = QColor(pal.md_link)
        fm = QFontMetricsF(f)
        w = fm.horizontalAdvance(val) + pad
        prepared.append((kind, val, f, col, w))
        total_w += w

    if alignment & Qt.AlignmentFlag.AlignHCenter:
        x = text_rect.left() + max(0.0, (text_rect.width() - total_w) / 2.0)
    elif alignment & Qt.AlignmentFlag.AlignRight:
        x = max(text_rect.left(), text_rect.right() - total_w)
    else:
        x = text_rect.left()

    painter.save()
    painter.setClipRect(text_rect)
    for kind, val, f, col, w in prepared:
        r_rect = QRectF(x, text_rect.top(), w, text_rect.height())
        if kind == "code":
            fm_c = QFontMetricsF(f)
            pill_h = min(text_rect.height() - 6.0, fm_c.height() + 4.0)
            pill_y = text_rect.center().y() - pill_h / 2.0
            pill_rect = QRectF(x, pill_y, w, pill_h)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(pal.md_code_bg)))
            painter.drawRoundedRect(pill_rect, 4.0, 4.0)
            painter.setFont(f)
            painter.setPen(col)
            painter.drawText(pill_rect, int(Qt.AlignmentFlag.AlignCenter), val)
        else:
            painter.setFont(f)
            painter.setPen(col)
            painter.drawText(r_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), val)
        x += w
    painter.restore()


def clean_cell_text(text: str) -> str:
    """Clean markdown links, escaped symbols, and inline markers for table cell rendering."""
    # 1. Clean markdown links [label](url) -> label
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # 2. Clean LaTeX parallel / norm before table pipe unescaping
    s = re.sub(r"\\+parallel\b|\\{2,}\|", "∥", s)
    s = s.replace(r"\|", "|").replace(r"\$", "$")
    # 3. Clean markdown delimiters **, __, ~~, `, *
    s = re.sub(r"(\*\*|__|~~|`|\*)", "", s)
    # 4. Clean LaTeX inline delimiters \\( ... \\), \( ... \), and $ ... $
    s = re.sub(r"\\+\((.+?)\\+\)", r"\1", s)
    s = re.sub(r"(?<!\$)\$(?!\$)([^$\n]+?)(?<!\$)\$", r"\1", s)
    # 5. Clean LaTeX commands in table cells
    s = re.sub(r"\\(?:operatorname|mathrm|mathbf|textbf|text)\{([^}]+)\}", r"\1", s)
    s = re.sub(r"\\det(?=[^a-zA-Z]|$)", "det", s)
    s = re.sub(r"\\log(?=[^a-zA-Z]|$)", "log", s)
    s = re.sub(r"\\ln(?=[^a-zA-Z]|$)", "ln", s)
    s = re.sub(r"\\lambda(?=[^a-zA-Z]|$)", "λ", s)
    s = re.sub(r"\\mu(?=[^a-zA-Z]|$)", "μ", s)
    s = re.sub(r"\\pi(?=[^a-zA-Z]|$)", "π", s)
    s = re.sub(r"\\cdot(?=[^a-zA-Z]|$)", "·", s)
    s = re.sub(r"\\(?:parallel|\\\|)", "∥", s)
    s = re.sub(r"\\_", "_", s)
    # 6. Pretty superscripts and subscripts
    sub_map = {
        "^T": "ᵀ",
        "^{-1}": "⁻¹",
        "^-1": "⁻¹",
        "^2": "²",
        "^3": "³",
        "^n": "ⁿ",
        "_i": "ᵢ",
        "_n": "ₙ",
        "_0": "₀",
        "_1": "₁",
        "_2": "₂",
    }
    for k, v in sub_map.items():
        s = s.replace(k, v)
    return s.strip()


@dataclass
class TableRegion:
    """Represents a contiguous Markdown table in the document."""

    start_block: int
    end_block: int
    headers: List[str]
    alignments: List[Qt.AlignmentFlag]
    rows: List[Tuple[int, List[str]]]  # (block_number, cells)


def is_table_row(line: str) -> bool:
    """Return True if the line looks like a pipe-delimited Markdown table row."""
    return TABLE_ROW_RE.match(line) is not None


def is_table_separator(line: str) -> bool:
    """Return True if the line is a Markdown table alignment separator row (e.g. |---|---|)."""
    if not is_table_row(line):
        return False
    cells = split_table_cells(line)
    if not cells:
        return False
    return all(TABLE_SEP_CELL_RE.match(c) is not None for c in cells)


def split_table_cells(line: str) -> List[str]:
    r"""Extract stripped cell strings from a pipe-delimited table row, respecting escaped pipes \|."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith(r"\|"):
        stripped = stripped[:-1]

    cells: List[str] = []
    current: List[str] = []
    escaped = False

    for ch in stripped:
        if escaped:
            current.append(ch)
            escaped = False
        elif ch == "\\":
            escaped = True
            current.append(ch)
        elif ch == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    cells.append("".join(current).strip())
    return cells


def parse_alignments(sep_line: str, num_cols: int) -> List[Qt.AlignmentFlag]:
    """Parse column alignments (:---, :---:, ---:) from the separator row."""
    cells = split_table_cells(sep_line)
    alignments: List[Qt.AlignmentFlag] = []
    for i in range(num_cols):
        cell = cells[i].strip() if i < len(cells) else "---"
        if cell.startswith(":") and cell.endswith(":"):
            alignments.append(Qt.AlignmentFlag.AlignCenter)
        elif cell.endswith(":"):
            alignments.append(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        else:
            alignments.append(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return alignments


def find_table_regions(doc: QTextDocument) -> List[TableRegion]:
    """Scan a QTextDocument and return all valid Markdown tables (header + separator + rows)."""
    regions: List[TableRegion] = []
    b = doc.firstBlock()
    while b.isValid():
        text = b.text()
        if "|" in text and is_table_row(text):
            next_b = b.next()
            if next_b.isValid():
                next_text = next_b.text()
                if is_table_separator(next_text):
                    start_num = b.blockNumber()
                    headers = split_table_cells(text)
                    num_cols = max(len(headers), len(split_table_cells(next_text)))
                    while len(headers) < num_cols:
                        headers.append("")
                    alignments = parse_alignments(next_text, num_cols)

                    rows: List[Tuple[int, List[str]]] = []
                    end_block = next_b.blockNumber()
                    row_b = next_b.next()
                    while row_b.isValid():
                        row_text = row_b.text()
                        if "|" not in row_text or not is_table_row(row_text):
                            break
                        row_num = row_b.blockNumber()
                        if not is_table_separator(row_text):
                            cells = split_table_cells(row_text)
                            while len(cells) < num_cols:
                                cells.append("")
                            rows.append((row_num, cells[:num_cols]))
                        end_block = row_num
                        row_b = row_b.next()

                    regions.append(
                        TableRegion(
                            start_block=start_num,
                            end_block=end_block,
                            headers=headers[:num_cols],
                            alignments=alignments,
                            rows=rows,
                        )
                    )
                    b = row_b
                    continue
        b = b.next()

    return regions


def format_table_lines(lines: List[str]) -> List[str]:
    """Pad and align columns of a Markdown table for clean source editing."""
    if len(lines) < 2:
        return lines

    parsed_rows = [split_table_cells(line) for line in lines]
    num_cols = max(len(r) for r in parsed_rows)
    col_widths = [3] * num_cols

    for row_idx, row in enumerate(parsed_rows):
        if is_table_separator(lines[row_idx]):
            continue
        for col_idx in range(num_cols):
            val = row[col_idx] if col_idx < len(row) else ""
            col_widths[col_idx] = max(col_widths[col_idx], len(val))

    formatted: List[str] = []
    for row_idx, row in enumerate(parsed_rows):
        is_sep = is_table_separator(lines[row_idx])
        out_cells: List[str] = []
        for col_idx in range(num_cols):
            val = row[col_idx] if col_idx < len(row) else ""
            w = col_widths[col_idx]
            if is_sep:
                left_colon = val.startswith(":")
                right_colon = val.endswith(":")
                dashes = "-" * max(w - int(left_colon) - int(right_colon), 2)
                sep_str = f"{':' if left_colon else ''}{dashes}{':' if right_colon else ''}"
                out_cells.append(f" {sep_str} ")
            else:
                out_cells.append(f" {val.ljust(w)} ")
        formatted.append("|" + "|".join(out_cells) + "|")

    return formatted


def is_empty_table_row(line: str) -> bool:
    """Return True if a table row has only empty cells (e.g. '|   |   |')."""
    if not is_table_row(line) or is_table_separator(line):
        return False
    return all(c == "" for c in split_table_cells(line))


def create_empty_table_row(num_cols: int) -> str:
    """Create a blank Markdown table row with the given number of columns."""
    return "|" + "|".join("   " for _ in range(max(1, num_cols))) + "|"


def find_next_cell_pos(line: str, pos_in_block: int) -> Optional[int]:
    """Return the cursor offset inside the next table cell on the line, or None if at last cell."""
    pipes = [m.start() for m in re.finditer(r"\|", line)]
    if len(pipes) < 2:
        return None
    for idx in range(len(pipes) - 1):
        if pipes[idx] > pos_in_block:
            target = pipes[idx] + 2
            return min(target, pipes[idx + 1])
    return None


def find_prev_cell_pos(line: str, pos_in_block: int) -> Optional[int]:
    """Return the cursor offset inside the previous table cell on the line, or None if at first cell."""
    pipes = [m.start() for m in re.finditer(r"\|", line)]
    if len(pipes) < 2:
        return None
    # Find which cell we are currently in
    current_cell_start_pipe = 0
    for idx in range(len(pipes) - 1):
        if pipes[idx] <= pos_in_block <= pipes[idx + 1]:
            current_cell_start_pipe = idx
            break
    if current_cell_start_pipe <= 0:
        return None
    prev_pipe = pipes[current_cell_start_pipe - 1]
    return min(prev_pipe + 2, pipes[current_cell_start_pipe])


def get_table_column_widths(
    region: TableRegion,
    base_font: QFont,
    container_width: float,
) -> Tuple[float, List[float]]:
    """Compute (content_width, col_widths) based on text content without artificial truncation."""
    num_cols = max(1, len(region.headers))
    header_font = QFont(base_font)
    header_font.setWeight(QFont.Weight.Bold)
    body_font = QFont(base_font)
    fm_h = QFontMetricsF(header_font)
    fm_b = QFontMetricsF(body_font)

    natural_widths: List[float] = []
    for c_idx in range(num_cols):
        h_text = clean_cell_text(region.headers[c_idx])
        h_w = fm_h.horizontalAdvance(h_text) + 28.0
        col_w = max(80.0, h_w)
        for _, r_cells in region.rows:
            if c_idx < len(r_cells):
                raw_c = r_cells[c_idx]
                c_text = clean_cell_text(raw_c)
                extra_code_pad = 10.0 if "`" in raw_c else 0.0
                col_w = max(col_w, fm_b.horizontalAdvance(c_text) + 28.0 + extra_code_pad)
        natural_widths.append(col_w)

    total_natural = sum(natural_widths)
    if total_natural <= container_width:
        col_widths = [(w / total_natural) * container_width for w in natural_widths]
        return container_width, col_widths
    else:
        return total_natural, natural_widths


def get_table_scrollbar_geometry(
    table_rect: QRectF, content_width: float, scroll_x: float
) -> Optional[Tuple[QRectF, QRectF, float]]:
    """Return (track_rect, thumb_rect, max_scroll) if table content is wider than container."""
    if content_width <= table_rect.width() + 1.0:
        return None
    max_scroll = content_width - table_rect.width()
    clamped_scroll = max(0.0, min(scroll_x, max_scroll))
    track_h = 5.0
    track_y = table_rect.bottom() - track_h - 2.0
    track_rect = QRectF(table_rect.left() + 8.0, track_y, max(10.0, table_rect.width() - 16.0), track_h)
    track_w = track_rect.width()
    thumb_w = max(36.0, min(track_w, track_w * (table_rect.width() / content_width)))
    scroll_range = max(1.0, track_w - thumb_w)
    thumb_x = track_rect.left() + (clamped_scroll / max_scroll) * scroll_range
    thumb_rect = QRectF(thumb_x, track_y, thumb_w, track_h)
    return track_rect, thumb_rect, max_scroll


def render_table(
    painter: QPainter,
    table_rect: QRectF,
    region: TableRegion,
    base_font: QFont,
    scroll_x: float = 0.0,
) -> List[Tuple[int, int, QRectF]]:
    """Draw a styled vector table inside table_rect with horizontal scrolling support."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    num_cols = max(1, len(region.headers))
    total_rows = 1 + len(region.rows)
    row_height = table_rect.height() / max(1, total_rows)

    header_font = QFont(base_font)
    header_font.setWeight(QFont.Weight.Bold)
    body_font = QFont(base_font)

    content_w, col_widths = get_table_column_widths(region, base_font, table_rect.width())
    max_scroll = max(0.0, content_w - table_rect.width())
    clamped_scroll = max(0.0, min(scroll_x, max_scroll))

    pal = get_active_palette()
    # Outer table card background
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(QColor(pal.bg_card)))
    painter.drawRoundedRect(table_rect, 6.0, 6.0)

    # Header background across visible width
    header_rect = QRectF(table_rect.left(), table_rect.top(), table_rect.width(), row_height)
    painter.setBrush(QBrush(QColor(pal.bg_surface)))
    painter.drawRoundedRect(header_rect, 6.0, 6.0)
    if len(region.rows) > 0:
        painter.drawRect(
            QRectF(table_rect.left(), table_rect.top() + row_height - 6.0, table_rect.width(), 6.0)
        )

    # Alternating row backgrounds across visible width
    for r_idx in range(len(region.rows)):
        y = table_rect.top() + (r_idx + 1) * row_height
        r_rect = QRectF(table_rect.left(), y, table_rect.width(), row_height)
        if r_idx % 2 == 1:
            painter.setBrush(QBrush(QColor(pal.bg_input)))
            painter.setPen(Qt.PenStyle.NoPen)
            if r_idx == len(region.rows) - 1:
                painter.drawRoundedRect(r_rect, 6.0, 6.0)
                painter.drawRect(QRectF(table_rect.left(), y, table_rect.width(), 6.0))
            else:
                painter.drawRect(r_rect)

    # Set clipping region for cell contents and vertical dividers
    body_clip = table_rect.adjusted(1.0, 1.0, -1.0, -1.0)
    painter.setClipRect(body_clip)

    hit_cells: List[Tuple[int, int, QRectF]] = []

    # Draw Header Cells shifted by clamped_scroll
    x_cursor = table_rect.left() - clamped_scroll
    header_color = QColor(pal.text_primary)
    for c_idx in range(num_cols):
        w = col_widths[c_idx]
        c_rect = QRectF(x_cursor, table_rect.top(), w, row_height)
        hit_cells.append((region.start_block, c_idx, c_rect))
        text_rect = c_rect.adjusted(10.0, 0.0, -10.0, 0.0)
        _draw_cell_content(
            painter,
            text_rect,
            region.headers[c_idx],
            region.alignments[c_idx],
            header_font,
            header_color,
        )
        x_cursor += w

    # Draw Body Cells shifted by clamped_scroll
    body_color = QColor(pal.text_secondary)
    for r_idx, (block_num, r_cells) in enumerate(region.rows):
        y = table_rect.top() + (r_idx + 1) * row_height
        x_cursor = table_rect.left() - clamped_scroll
        for c_idx in range(num_cols):
            w = col_widths[c_idx]
            c_rect = QRectF(x_cursor, y, w, row_height)
            hit_cells.append((block_num, c_idx, c_rect))
            text_rect = c_rect.adjusted(10.0, 0.0, -10.0, 0.0)
            cell_val = r_cells[c_idx] if c_idx < len(r_cells) else ""
            _draw_cell_content(
                painter,
                text_rect,
                cell_val,
                region.alignments[c_idx],
                body_font,
                body_color,
            )
            x_cursor += w

    # Vertical column dividers (crisp 1px non-antialiased lines matching outer border)
    grid_pen = QPen(QColor(pal.border_strong), 1.0)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
    painter.setPen(grid_pen)
    x_cursor = table_rect.left() - clamped_scroll
    for c_idx in range(num_cols - 1):
        x_cursor += col_widths[c_idx]
        painter.drawLine(
            int(round(x_cursor)),
            int(round(table_rect.top())),
            int(round(x_cursor)),
            int(round(table_rect.bottom())),
        )

    # Disable clipping for horizontal lines and outer border
    painter.setClipping(False)

    # Horizontal row dividers across visible width
    for r_idx in range(1, total_rows):
        y = table_rect.top() + r_idx * row_height
        if r_idx == 1:
            painter.setPen(QPen(QColor(pal.border_strong), 1.4))
        else:
            painter.setPen(grid_pen)
        painter.drawLine(
            int(round(table_rect.left())),
            int(round(y)),
            int(round(table_rect.right())),
            int(round(y)),
        )
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    # Horizontal scrollbar if table overflows
    sb_info = get_table_scrollbar_geometry(table_rect, content_w, clamped_scroll)
    if sb_info is not None:
        track_rect, thumb_rect, _ = sb_info
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor(pal.bg_input)))
        painter.drawRoundedRect(track_rect, 2.5, 2.5)
        painter.setBrush(QBrush(QColor(pal.bg_scrollbar)))
        painter.drawRoundedRect(thumb_rect, 2.5, 2.5)

    # Outer border
    painter.setPen(QPen(QColor(pal.border_strong), 1.2))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(table_rect, 6.0, 6.0)

    painter.restore()
    return hit_cells


def get_table_cell_geometry(
    table_rect: QRectF,
    region: TableRegion,
    base_font: QFont,
    scroll_x: float = 0.0,
) -> List[Tuple[int, int, int, QRectF]]:
    """Return list of (row_idx, block_num, col_idx, cell_rect) for all cells in region."""
    num_cols = max(1, len(region.headers))
    total_rows = 1 + len(region.rows)
    row_height = table_rect.height() / max(1, total_rows)
    content_w, col_widths = get_table_column_widths(region, base_font, table_rect.width())
    max_scroll = max(0.0, content_w - table_rect.width())
    clamped_scroll = max(0.0, min(scroll_x, max_scroll))

    cells: List[Tuple[int, int, int, QRectF]] = []
    x_cursor = table_rect.left() - clamped_scroll
    for c_idx in range(num_cols):
        w = col_widths[c_idx]
        cells.append((0, region.start_block, c_idx, QRectF(x_cursor, table_rect.top(), w, row_height)))
        x_cursor += w

    for r_idx, (block_num, _) in enumerate(region.rows):
        y = table_rect.top() + (r_idx + 1) * row_height
        x_cursor = table_rect.left() - clamped_scroll
        for c_idx in range(num_cols):
            w = col_widths[c_idx]
            cells.append((r_idx + 1, block_num, c_idx, QRectF(x_cursor, y, w, row_height)))
            x_cursor += w

    return cells


def get_table_cell_at_pos(
    pos_x: float,
    pos_y: float,
    table_rect: QRectF,
    region: TableRegion,
    base_font: QFont,
    scroll_x: float = 0.0,
) -> Optional[Tuple[int, int, int, QRectF]]:
    """Return (row_idx, block_num, col_idx, cell_rect) at viewport coordinates (pos_x, pos_y)."""
    if not table_rect.contains(pos_x, pos_y):
        return None
    for row_idx, block_num, col_idx, c_rect in get_table_cell_geometry(
        table_rect, region, base_font, scroll_x=scroll_x
    ):
        if c_rect.contains(pos_x, pos_y):
            return row_idx, block_num, col_idx, c_rect
    return None


def update_table_cell_line(line: str, col_idx: int, new_value: str, total_cols: int) -> str:
    """Return updated Markdown table row with cell `col_idx` replaced by `new_value`."""
    cells = split_table_cells(line)
    target_cols = max(total_cols, len(cells), col_idx + 1)
    while len(cells) < target_cols:
        cells.append("")
    sanitized = new_value.replace("|", "\\|").replace("\n", " ").strip()
    cells[col_idx] = sanitized
    return "| " + " | ".join(cells) + " |"


def append_table_column(lines: List[str]) -> List[str]:
    """Append an empty column (and '---' separator cell) to every row of a Markdown table."""
    if not lines:
        return lines
    base_cols = max(len(split_table_cells(line)) for line in lines)
    updated: List[str] = []
    for line in lines:
        cells = split_table_cells(line)
        while len(cells) < base_cols:
            cells.append("")
        cells.append("---" if is_table_separator(line) else "")
        updated.append("| " + " | ".join(cells) + " |")
    return format_table_lines(updated)


def move_table_column(lines: List[str], src_col: int, dst_col: int) -> List[str]:
    """Move column `src_col` to `dst_col` across all table rows and format."""
    if not lines or src_col == dst_col:
        return lines
    base_cols = max(len(split_table_cells(line)) for line in lines)
    if not (0 <= src_col < base_cols and 0 <= dst_col < base_cols):
        return lines
    updated: List[str] = []
    for line in lines:
        cells = split_table_cells(line)
        while len(cells) < base_cols:
            cells.append("---" if is_table_separator(line) else "")
        item = cells.pop(src_col)
        cells.insert(dst_col, item)
        updated.append("| " + " | ".join(cells) + " |")
    return format_table_lines(updated)


def insert_table_column(lines: List[str], col_idx: int) -> List[str]:
    """Insert an empty column at `col_idx` (clamped) across all table rows."""
    if not lines:
        return lines
    base_cols = max(len(split_table_cells(line)) for line in lines)
    target = max(0, min(base_cols, col_idx))
    updated: List[str] = []
    for line in lines:
        cells = split_table_cells(line)
        while len(cells) < base_cols:
            cells.append("---" if is_table_separator(line) else "")
        cells.insert(target, "---" if is_table_separator(line) else "")
        updated.append("| " + " | ".join(cells) + " |")
    return format_table_lines(updated)


def delete_table_column(lines: List[str], col_idx: int) -> List[str]:
    """Delete column `col_idx` across all table rows (no-op if only 1 column)."""
    if not lines:
        return lines
    base_cols = max(len(split_table_cells(line)) for line in lines)
    if base_cols <= 1 or not (0 <= col_idx < base_cols):
        return lines
    updated: List[str] = []
    for line in lines:
        cells = split_table_cells(line)
        while len(cells) < base_cols:
            cells.append("")
        cells.pop(col_idx)
        updated.append("| " + " | ".join(cells) + " |")
    return format_table_lines(updated)


def insert_table_row(lines: List[str], body_insert_idx: int) -> List[str]:
    """Insert an empty body row at 0-based `body_insert_idx` (after header+separator)."""
    if len(lines) < 2:
        return lines
    base_cols = max(len(split_table_cells(line)) for line in lines)
    blank = create_empty_table_row(base_cols)
    raw_idx = max(2, min(len(lines), 2 + body_insert_idx))
    updated = list(lines)
    updated.insert(raw_idx, blank)
    return format_table_lines(updated)


def delete_table_row(lines: List[str], body_row_idx: int) -> List[str]:
    """Delete 0-based body row `body_row_idx` (preserves header and separator)."""
    if len(lines) <= 2:
        return lines
    raw_idx = 2 + body_row_idx
    if not (2 <= raw_idx < len(lines)):
        return lines
    updated = list(lines)
    updated.pop(raw_idx)
    return format_table_lines(updated)


def duplicate_table_column(lines: List[str], col_idx: int) -> List[str]:
    """Duplicate column `col_idx` immediately to its right across all table rows."""
    if not lines:
        return lines
    base_cols = max(len(split_table_cells(line)) for line in lines)
    if not (0 <= col_idx < base_cols):
        return lines
    updated: List[str] = []
    for line in lines:
        cells = split_table_cells(line)
        while len(cells) < base_cols:
            cells.append("---" if is_table_separator(line) else "")
        cells.insert(col_idx + 1, cells[col_idx])
        updated.append("| " + " | ".join(cells) + " |")
    return format_table_lines(updated)

