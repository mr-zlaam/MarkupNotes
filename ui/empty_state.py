"""Empty-tab welcome view combining a monochrome vector watermark with Obsidian-style action pills."""

from __future__ import annotations

from typing import Callable, List, Optional, Tuple

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.theme import get_active_palette
from utils.icons import (
    create_brand_watermark_pixmap,
    create_edit_icon,
    create_keyboard_icon,
    create_open_file_icon,
    create_search_icon,
)


class _EmptyActionButton(QPushButton):
    """Pill-shaped action button displaying an icon, label, and shortcut keycap."""

    def __init__(
        self,
        icon: QIcon,
        label: str,
        shortcut_text: str,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent=parent)
        self.setObjectName("EmptyActionPill")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(36)
        self.setMinimumWidth(250)
        self.setMaximumWidth(280)

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 0, 12, 0)
        row.setSpacing(10)

        self._icon_lbl = QLabel(parent=self)
        self._icon_lbl.setPixmap(icon.pixmap(15, 15))
        self._icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self._icon_lbl)

        self._text_lbl = QLabel(label, parent=self)
        self._text_lbl.setObjectName("EmptyActionText")
        self._text_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self._text_lbl)

        row.addStretch()

        self._key_lbl = QLabel(shortcut_text, parent=self)
        self._key_lbl.setObjectName("EmptyActionKey")
        self._key_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self._key_lbl)

    def set_icon(self, icon: QIcon) -> None:
        self._icon_lbl.setPixmap(icon.pixmap(15, 15))


class EmptyStateWidget(QWidget):
    """Centered welcome screen shown in EditorPanel when no note tab is open."""

    new_note_requested = pyqtSignal()
    quick_open_requested = pyqtSignal()
    global_search_requested = pyqtSignal()
    open_file_requested = pyqtSignal()
    shortcuts_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("EmptyStateCanvas")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._action_rows: List[Tuple[_EmptyActionButton, Callable[[str], QIcon]]] = []
        self._init_ui()
        self.refresh_theme()

    def _init_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 36)
        outer.setSpacing(0)
        outer.addStretch(2)

        center_col = QWidget(parent=self)
        center_col.setObjectName("EmptyStateCenter")
        col_layout = QVBoxLayout(center_col)
        col_layout.setContentsMargins(0, 0, 0, 0)
        col_layout.setSpacing(18)
        col_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.logo_label = QLabel(parent=center_col)
        self.logo_label.setObjectName("EmptyStateLogo")
        self.logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col_layout.addWidget(self.logo_label, alignment=Qt.AlignmentFlag.AlignHCenter)

        pills_box = QWidget(parent=center_col)
        pills_box.setObjectName("EmptyStatePills")
        pills_layout = QVBoxLayout(pills_box)
        pills_layout.setContentsMargins(0, 0, 0, 0)
        pills_layout.setSpacing(8)
        pills_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        specs = [
            (
                "New note",
                "Ctrl + N",
                lambda col: create_edit_icon(col, size=15),
                self.new_note_requested.emit,
            ),
            (
                "Go to file",
                "Ctrl + P",
                lambda col: create_search_icon(col, size=15),
                self.quick_open_requested.emit,
            ),
            (
                "Search in notes",
                "Ctrl + Shift + F",
                lambda col: create_search_icon(col, size=15),
                self.global_search_requested.emit,
            ),
            (
                "Open file",
                "Ctrl + O",
                lambda col: create_open_file_icon(col, size=15),
                self.open_file_requested.emit,
            ),
            (
                "Keyboard shortcuts",
                "Ctrl + /",
                lambda col: create_keyboard_icon(col, size=15),
                self.shortcuts_requested.emit,
            ),
        ]

        for label, shortcut, icon_fn, slot in specs:
            btn = _EmptyActionButton(icon_fn("#8e8e93"), label, shortcut, parent=pills_box)
            btn.clicked.connect(slot)
            pills_layout.addWidget(btn, alignment=Qt.AlignmentFlag.AlignHCenter)
            self._action_rows.append((btn, icon_fn))

        col_layout.addWidget(pills_box, alignment=Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(center_col, alignment=Qt.AlignmentFlag.AlignHCenter)
        outer.addStretch(3)

    def refresh_theme(self) -> None:
        """Update watermark art and pill styling for the active light or dark palette."""
        pal = get_active_palette()
        is_light = pal.name == "light"
        watermark_color = "#d4d4dc" if is_light else "#32323a"
        icon_color = "#6e6e78" if is_light else "#8e8e93"
        pill_bg = "rgba(0, 0, 0, 0.03)" if is_light else "rgba(255, 255, 255, 0.03)"
        pill_hover = "rgba(0, 0, 0, 0.07)" if is_light else "rgba(255, 255, 255, 0.07)"
        pill_border = "rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.10)"
        key_bg = "rgba(0, 0, 0, 0.05)" if is_light else "rgba(255, 255, 255, 0.06)"

        self.logo_label.setPixmap(create_brand_watermark_pixmap(color=watermark_color, size=104))
        for btn, icon_fn in self._action_rows:
            btn.set_icon(icon_fn(icon_color))

        self.setStyleSheet(f"""
            QWidget#EmptyStateCanvas {{
                background-color: {pal.bg_editor};
            }}
            QWidget#EmptyStateCenter,
            QWidget#EmptyStatePills,
            QLabel#EmptyStateLogo {{
                background-color: transparent;
                border: none;
            }}
            QPushButton#EmptyActionPill {{
                background-color: {pill_bg};
                border: 1px solid {pill_border};
                border-radius: 18px;
            }}
            QPushButton#EmptyActionPill:hover {{
                background-color: {pill_hover};
                border-color: {pal.border_strong};
            }}
            QPushButton#EmptyActionPill QLabel {{
                background-color: transparent;
                border: none;
            }}
            QLabel#EmptyActionText {{
                color: {pal.text_secondary};
                font-size: 13px;
                font-weight: 500;
                background-color: transparent;
            }}
            QLabel#EmptyActionKey {{
                color: {pal.text_muted};
                background-color: {key_bg};
                border: 1px solid {pill_border};
                border-radius: 5px;
                padding: 2px 6px;
                font-size: 11px;
                font-weight: 500;
            }}
        """)
