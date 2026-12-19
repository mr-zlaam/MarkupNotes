"""VS Code-style Sticky Scroll heading overlay and floating Scroll-to-Top button."""

from __future__ import annotations

from typing import List, Optional, Sequence

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPaintEvent, QPen
from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ui.theme import get_active_palette
from utils.sticky_scroll import HeadingEntry


class StickyScrollOverlay(QWidget):
    """Top-docked viewport overlay showing active ancestor Markdown headings while scrolling."""

    heading_clicked = pyqtSignal(int, float)  # (block_number, y_top)
    ROW_HEIGHT = 26

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("StickyScrollOverlay")
        self._entries: List[HeadingEntry] = []
        self._h_padding: int = 4
        self._enabled_by_setting: bool = True

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        self.refresh_theme()
        self.setVisible(False)

    def set_enabled_by_setting(self, enabled: bool) -> None:
        """Enable or disable the sticky scroll overlay from user settings."""
        self._enabled_by_setting = bool(enabled)
        if not self._enabled_by_setting:
            self.setVisible(False)
        else:
            self.setVisible(bool(self._entries))

    def set_horizontal_padding(self, padding_px: int) -> None:
        """Align sticky heading text with QTextDocument's internal margin inside viewport."""
        # MarkdownEditor's viewport is already inset by QTextEdit's CSS horizontal padding;
        # only QTextDocument.documentMargin() (4px) remains inside viewport coordinates.
        new_pad = 4
        if new_pad != self._h_padding:
            self._h_padding = new_pad
            self.refresh_theme()

    def set_headings(self, entries: Sequence[HeadingEntry]) -> None:
        """Update the stacked sticky heading buttons when the active hierarchy changes."""
        new_list = list(entries)
        if new_list == self._entries:
            self.setVisible(self._enabled_by_setting and bool(self._entries))
            return

        self._entries = new_list
        self._rebuild_rows()
        if self._enabled_by_setting and self._entries:
            self.setFixedHeight(len(self._entries) * self.ROW_HEIGHT + 1)
            self.setVisible(True)
            self.raise_()
        else:
            self.setVisible(False)

    def refresh_theme(self) -> None:
        """Reapply active Light/Dark palette styling to sticky heading rows."""
        pal = get_active_palette()
        self.setStyleSheet(
            f"""
            QWidget#StickyScrollOverlay {{
                background-color: {pal.bg_editor};
                border-bottom: 1px solid {pal.border_subtle};
            }}
            QPushButton#StickyHeadingBtn {{
                background-color: {pal.bg_editor};
                border: none;
                text-align: left;
                padding-left: {self._h_padding}px;
                padding-right: {self._h_padding}px;
                color: {pal.text_secondary};
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton#StickyHeadingBtn[headingLevel="1"] {{
                color: {pal.text_primary};
                font-size: 13px;
                font-weight: 700;
            }}
            QPushButton#StickyHeadingBtn[headingLevel="2"] {{
                color: {pal.text_primary};
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton#StickyHeadingBtn:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            """
        )

    def _clear_rows(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _rebuild_rows(self) -> None:
        self._clear_rows()
        for entry in self._entries:
            indent = "  " * max(0, entry.level - 1)
            btn = QPushButton(f"{indent}{entry.text}", parent=self)
            btn.setObjectName("StickyHeadingBtn")
            btn.setProperty("headingLevel", str(min(6, max(1, entry.level))))
            btn.setFlat(True)
            btn.setFixedHeight(self.ROW_HEIGHT)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Jump to: {entry.text}")
            btn.clicked.connect(
                lambda _checked=False, b=entry.block_number, y=entry.y_top: self.heading_clicked.emit(b, y)
            )
            self._layout.addWidget(btn)
        self.style().unpolish(self)
        self.style().polish(self)


class ScrollToTopButton(QPushButton):
    """Floating web-style scroll button anchored to the bottom-right corner of the editor."""

    def __init__(self, parent: Optional[QWidget] = None, direction: str = "up") -> None:
        super().__init__(parent=parent)
        self._direction = "down" if direction == "down" else "up"
        self.setObjectName("ScrollToBottomBtn" if self._direction == "down" else "ScrollToTopBtn")
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Scroll to Bottom" if self._direction == "down" else "Scroll to Top")
        self.setFlat(True)
        self._hovered = False
        self.setVisible(False)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event: QPaintEvent) -> None:
        pal = get_active_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(1.0, 1.0, self.width() - 2.0, self.height() - 2.0)
        bg = QColor(pal.bg_hover if self._hovered else pal.bg_card)
        border = QColor(pal.accent if self._hovered else pal.border_subtle)
        painter.setBrush(bg)
        painter.setPen(QPen(border, 1.0))
        painter.drawEllipse(rect)

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        pen = QPen(QColor(pal.text_primary if self._hovered else pal.text_secondary), 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)

        # Directional arrow stem + chevron head
        chevron = QPainterPath()
        if self._direction == "down":
            painter.drawLine(QPointF(cx, cy - 5.5), QPointF(cx, cy + 5.0))
            chevron.moveTo(cx - 4.5, cy + 1.0)
            chevron.lineTo(cx, cy + 5.5)
            chevron.lineTo(cx + 4.5, cy + 1.0)
        else:
            painter.drawLine(QPointF(cx, cy + 5.5), QPointF(cx, cy - 5.0))
            chevron.moveTo(cx - 4.5, cy - 1.0)
            chevron.lineTo(cx, cy - 5.5)
            chevron.lineTo(cx + 4.5, cy - 1.0)
        painter.drawPath(chevron)


class ScrollToBottomButton(ScrollToTopButton):
    """Floating scroll-to-bottom button matching ScrollToTopButton styling."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent, direction="down")
