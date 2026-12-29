"""Floating slash ('/') command palette for instant markdown block insertion."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from PyQt6.QtCore import QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import (
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ui.theme import get_active_palette
from utils.lucide_icons import render_lucide_pixmap


@dataclass
class SlashCommand:
    """Represents a selectable markdown command in the slash menu."""

    id: str
    title: str
    description: str
    icon: str
    prefix: str
    keywords: tuple[str, ...] = field(default_factory=tuple)
    lucide_icon: str = ""
    hint: str = ""


COMMANDS: List[SlashCommand] = [
    SlashCommand(
        id="checkbox",
        title="Checkbox",
        description="Track tasks with a clickable checkbox",
        icon="[ ]",
        prefix="- [ ] ",
        keywords=("checkbox", "check", "todo", "task", "box"),
        lucide_icon="check-square",
        hint="- [ ]",
    ),
    SlashCommand(
        id="bullet",
        title="Bulleted list",
        description="Create a simple bulleted list",
        icon="-",
        prefix="- ",
        keywords=("bullet", "bulleted", "list", "ul", "point"),
        lucide_icon="list",
        hint="-",
    ),
    SlashCommand(
        id="number",
        title="Numbered list",
        description="Create a list with numbering",
        icon="1.",
        prefix="1. ",
        keywords=("number", "numbered", "ordered", "ol", "count"),
        lucide_icon="list-ordered",
        hint="1.",
    ),
    SlashCommand(
        id="h1",
        title="Heading 1",
        description="Big section heading",
        icon="H1",
        prefix="# ",
        keywords=("h1", "heading1", "heading", "title", "large"),
        lucide_icon="heading-1",
        hint="#",
    ),
    SlashCommand(
        id="h2",
        title="Heading 2",
        description="Medium section heading",
        icon="H2",
        prefix="## ",
        keywords=("h2", "heading2", "subheading", "subtitle", "medium"),
        lucide_icon="heading-2",
        hint="##",
    ),
    SlashCommand(
        id="h3",
        title="Heading 3",
        description="Small section heading",
        icon="H3",
        prefix="### ",
        keywords=("h3", "heading3", "small"),
        lucide_icon="heading-3",
        hint="###",
    ),
    SlashCommand(
        id="quote",
        title="Quote",
        description="Capture a quote or callout",
        icon=">",
        prefix="> ",
        keywords=("quote", "blockquote", "callout", "cite"),
        lucide_icon="quote",
        hint=">",
    ),
    SlashCommand(
        id="code",
        title="Code block",
        description="Fenced code snippet with syntax highlighting",
        icon="```",
        prefix="```\n\n```",
        keywords=("code", "codeblock", "snippet", "syntax", "pre", "block"),
        lucide_icon="square-code",
        hint="```",
    ),
    SlashCommand(
        id="inline_code",
        title="Inline code",
        description="Inline monospace code span",
        icon="`",
        prefix="`",
        keywords=("inline", "code", "inlinecode", "monospace", "backtick"),
        lucide_icon="code",
        hint="` `",
    ),
    SlashCommand(
        id="divider",
        title="Divider",
        description="Visually divide blocks with a horizontal line",
        icon="---",
        prefix="---\n",
        keywords=("divider", "line", "rule", "hr", "separator"),
        lucide_icon="minus",
        hint="---",
    ),
    SlashCommand(
        id="date",
        title="Date",
        description="Insert dynamic date badge",
        icon="@date",
        prefix="/date",
        keywords=("date", "today", "yesterday", "tomorrow", "calendar", "time", "day"),
        lucide_icon="calendar",
        hint="@date",
    ),
    SlashCommand(
        id="video",
        title="YouTube Video",
        description="Embed a YouTube video preview card",
        icon="YT",
        prefix="https://www.youtube.com/watch?v=",
        keywords=("youtube", "video", "embed", "play", "media", "stream"),
        lucide_icon="video",
        hint="url",
    ),
]


class SlashItemDelegate(QStyledItemDelegate):
    """Custom delegate rendering slash menu items with uniform Lucide icons and syntax hints."""

    ROW_HEIGHT = 46

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:
        return QSize(option.rect.width(), self.ROW_HEIGHT)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        cmd: Optional[SlashCommand] = index.data(Qt.ItemDataRole.UserRole)
        if cmd is None:
            painter.restore()
            return

        pal = get_active_palette()
        is_selected = bool(option.state & QStyle.StateFlag.State_Selected)
        rect = option.rect.adjusted(4, 2, -4, -2)

        if is_selected:
            painter.setBrush(QColor(pal.bg_hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 7, 7)

        # Uniform 28x28 icon tile on the left
        badge_rect = QRect(rect.left() + 8, rect.top() + (rect.height() - 28) // 2, 28, 28)
        tile_bg = QColor(pal.accent_soft_bg if is_selected else pal.bg_surface)
        painter.setBrush(tile_bg)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(badge_rect, 6, 6)

        icon_color = pal.accent if is_selected else pal.text_muted
        if cmd.lucide_icon:
            pix = render_lucide_pixmap(cmd.lucide_icon, color=icon_color, size=15, stroke_width=1.8)
            ix = badge_rect.left() + (badge_rect.width() - 15) // 2
            iy = badge_rect.top() + (badge_rect.height() - 15) // 2
            painter.drawPixmap(ix, iy, pix)
        else:
            icon_font = QFont(option.font)
            icon_font.setPointSize(9)
            icon_font.setBold(True)
            painter.setFont(icon_font)
            painter.setPen(QColor(icon_color))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, cmd.icon)

        # Right-aligned monospace syntax hint
        hint_width = 0
        if cmd.hint:
            hint_font = QFont("monospace")
            hint_font.setPointSize(8)
            painter.setFont(hint_font)
            hint_fm = painter.fontMetrics()
            hint_width = hint_fm.horizontalAdvance(cmd.hint) + 16
            hint_rect = QRect(
                rect.right() - hint_width,
                rect.top() + 6,
                hint_width - 8,
                18,
            )
            painter.setPen(QColor(pal.accent if is_selected else pal.text_dim))
            painter.drawText(hint_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, cmd.hint)

        text_left = rect.left() + 44
        text_width = max(40, rect.width() - 52 - hint_width)

        # Title
        title_font = QFont(option.font)
        title_font.setPointSize(10)
        title_font.setWeight(QFont.Weight.DemiBold if is_selected else QFont.Weight.Medium)
        painter.setFont(title_font)
        painter.setPen(QColor(pal.text_primary if is_selected else pal.text_secondary))
        title_rect = QRect(text_left, rect.top() + 5, text_width, 18)
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, cmd.title)

        # Description
        desc_font = QFont(option.font)
        desc_font.setPointSize(8)
        painter.setFont(desc_font)
        painter.setPen(QColor(pal.text_muted if is_selected else pal.text_dim))
        desc_rect = QRect(text_left, rect.top() + 23, rect.width() - 52, 16)
        elided_desc = painter.fontMetrics().elidedText(cmd.description, Qt.TextElideMode.ElideRight, desc_rect.width())
        painter.drawText(desc_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, elided_desc)

        painter.restore()


class SlashCommandPalette(QFrame):
    """Floating popup menu triggered by typing '/' at cursor position."""

    command_selected = pyqtSignal(object)  # Emits selected SlashCommand

    PALETTE_WIDTH = 324
    MAX_VISIBLE_ROWS = 6

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setObjectName("SlashCommandPalette")
        self.setFixedWidth(self.PALETTE_WIDTH)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        self.filter_label = QLabel("Basic blocks", parent=self)
        self.filter_label.setObjectName("FilterHeader")
        layout.addWidget(self.filter_label)

        self.list_widget = QListWidget(parent=self)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list_widget.setItemDelegate(SlashItemDelegate(self.list_widget))
        self.list_widget.setCursor(Qt.CursorShape.PointingHandCursor)
        self.list_widget.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self.list_widget)

        self._filter_text = ""
        self.refresh_theme()
        self.populate()

    def _update_header_style(self) -> None:
        pal = get_active_palette()
        header_color = pal.accent if self._filter_text else pal.text_muted
        self.filter_label.setStyleSheet(
            f"color: {header_color}; font-size: 11px; font-weight: 600; "
            f"padding: 6px 10px 5px 10px; border-bottom: 1px solid {pal.border_subtle};"
        )

    def refresh_theme(self) -> None:
        """Apply active ThemePalette colors to the slash command palette."""
        pal = get_active_palette()
        self.setStyleSheet(f"""
            QFrame#SlashCommandPalette {{
                background-color: {pal.bg_popup};
                border: 1px solid {pal.border_strong};
                border-radius: 10px;
            }}
            QListWidget {{
                background: transparent;
                border: none;
                outline: none;
                padding: 2px 0px;
            }}
            QScrollBar:vertical {{
                border: none;
                background: transparent;
                width: 6px;
                margin: 4px 2px 4px 0px;
            }}
            QScrollBar::handle:vertical {{
                background: {pal.bg_scrollbar};
                min-height: 20px;
                border-radius: 3px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {pal.bg_scrollbar_hover};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
            QScrollBar:horizontal {{
                height: 0px;
            }}
        """)
        if hasattr(self, "filter_label"):
            self._update_header_style()
        if hasattr(self, "list_widget"):
            self.list_widget.viewport().update()

    @property
    def filter_text(self) -> str:
        """Return current active filter query."""
        return self._filter_text

    def count(self) -> int:
        """Return the number of visible matching commands."""
        return self.list_widget.count()

    def _sync_height(self) -> None:
        rows = max(1, min(self.list_widget.count(), self.MAX_VISIBLE_ROWS))
        header_h = max(28, self.filter_label.sizeHint().height())
        list_h = rows * SlashItemDelegate.ROW_HEIGHT + 6
        self.setFixedSize(self.PALETTE_WIDTH, header_h + list_h + 10)

    def populate(self, query: str = "") -> None:
        """Filter and populate command items."""
        self._filter_text = query.lower().strip()
        if self._filter_text:
            self.filter_label.setText(f"Filter: {self._filter_text}")
        else:
            self.filter_label.setText("Basic blocks")
        self._update_header_style()

        self.list_widget.clear()

        for cmd in COMMANDS:
            if not self._filter_text:
                matches = True
            else:
                matches = (
                    self._filter_text in cmd.title.lower()
                    or self._filter_text in cmd.id
                    or self._filter_text in cmd.description.lower()
                    or any(self._filter_text in kw for kw in cmd.keywords)
                )
            if matches:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, cmd)
                item.setSizeHint(QSize(self.PALETTE_WIDTH - 16, SlashItemDelegate.ROW_HEIGHT))
                self.list_widget.addItem(item)

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)
        self._sync_height()

    def select_next(self) -> None:
        row = self.list_widget.currentRow()
        if row < self.list_widget.count() - 1:
            self.list_widget.setCurrentRow(row + 1)
        elif self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def select_previous(self) -> None:
        row = self.list_widget.currentRow()
        if row > 0:
            self.list_widget.setCurrentRow(row - 1)
        elif self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(self.list_widget.count() - 1)

    def execute_current(self) -> None:
        current_item = self.list_widget.currentItem()
        if current_item is not None:
            cmd = current_item.data(Qt.ItemDataRole.UserRole)
            self.hide()
            self.command_selected.emit(cmd)
        else:
            self.hide()

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        cmd = item.data(Qt.ItemDataRole.UserRole)
        self.hide()
        self.command_selected.emit(cmd)
