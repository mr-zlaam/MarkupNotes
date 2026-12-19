"""Floating text formatting bubble toolbar for selected text (Notion aesthetic)."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from utils.icons import (
    create_bullet_list_icon,
    create_checkbox_icon,
    create_chevron_icon,
    create_link_icon,
    create_number_list_icon,
)
from ui.color_popup import ColorPickerPopup
from ui.context_menu import ModernContextMenu
from ui.theme import get_active_palette


class SelectionFormatToolbar(QFrame):
    """Floating pill toolbar anchored directly above highlighted/selected text."""

    format_requested = pyqtSignal(str)  # Emits format key: "bold", "italic", "strike", "underline", "link", "code", "h1".."h6", "paragraph"
    text_color_requested = pyqtSignal(str)  # Emits hex code or ""
    highlight_color_requested = pyqtSignal(str)  # Emits hex code or ""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint
        )
        self.setObjectName("SelectionFormatToolbar")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(2)

        # 0. Heading Dropdown Button (H1-H6 & Normal Text)
        self.heading_btn = QPushButton("H", parent=self)
        self.heading_btn.setObjectName("FormatBtn")
        self.heading_btn.setToolTip("Heading (H1-H6)")
        heading_font = QFont(self.font())
        heading_font.setPointSize(11)
        heading_font.setBold(True)
        self.heading_btn.setFont(heading_font)
        self.heading_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.heading_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.heading_btn.clicked.connect(self._show_heading_menu)
        layout.addWidget(self.heading_btn)

        # Divider 0
        divider0 = QFrame(parent=self)
        divider0.setObjectName("VDivider")
        divider0.setFrameShape(QFrame.Shape.VLine)
        layout.addWidget(divider0)

        # 1. Bold Button
        self.bold_btn = QPushButton("B", parent=self)
        self.bold_btn.setObjectName("FormatBtn")
        self.bold_btn.setToolTip("Bold (**text**)")
        bold_font = QFont(self.font())
        bold_font.setPointSize(11)
        bold_font.setBold(True)
        self.bold_btn.setFont(bold_font)
        self.bold_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bold_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bold_btn.clicked.connect(lambda: self.format_requested.emit("bold"))
        layout.addWidget(self.bold_btn)

        # 2. Italic Button
        self.italic_btn = QPushButton("I", parent=self)
        self.italic_btn.setObjectName("FormatBtn")
        self.italic_btn.setToolTip("Italic (*text*)")
        italic_font = QFont(self.font())
        italic_font.setPointSize(11)
        italic_font.setItalic(True)
        self.italic_btn.setFont(italic_font)
        self.italic_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.italic_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.italic_btn.clicked.connect(lambda: self.format_requested.emit("italic"))
        layout.addWidget(self.italic_btn)

        # 3. Strikethrough Button
        self.strike_btn = QPushButton("S", parent=self)
        self.strike_btn.setObjectName("FormatBtn")
        self.strike_btn.setToolTip("Strikethrough (~~text~~)")
        strike_font = QFont(self.font())
        strike_font.setPointSize(11)
        strike_font.setStrikeOut(True)
        self.strike_btn.setFont(strike_font)
        self.strike_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.strike_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.strike_btn.clicked.connect(lambda: self.format_requested.emit("strike"))
        layout.addWidget(self.strike_btn)

        # 4. Underline Button
        self.underline_btn = QPushButton("U", parent=self)
        self.underline_btn.setObjectName("FormatBtn")
        self.underline_btn.setToolTip("Underline (<u>text</u>)")
        underline_font = QFont(self.font())
        underline_font.setPointSize(11)
        underline_font.setUnderline(True)
        self.underline_btn.setFont(underline_font)
        self.underline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.underline_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.underline_btn.clicked.connect(lambda: self.format_requested.emit("underline"))
        layout.addWidget(self.underline_btn)

        # Divider 1
        divider1 = QFrame(parent=self)
        divider1.setObjectName("VDivider")
        divider1.setFrameShape(QFrame.Shape.VLine)
        layout.addWidget(divider1)

        # 5. Bulleted List Button
        self.bullet_btn = QPushButton(parent=self)
        self.bullet_btn.setObjectName("FormatBtn")
        self.bullet_btn.setToolTip("Bulleted List (- item)")
        self.bullet_btn.setIcon(create_bullet_list_icon(color="#d0d0d4", size=14))
        self.bullet_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bullet_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.bullet_btn.clicked.connect(lambda: self.format_requested.emit("bullet"))
        layout.addWidget(self.bullet_btn)

        # 6. Numbered List Button
        self.number_btn = QPushButton(parent=self)
        self.number_btn.setObjectName("FormatBtn")
        self.number_btn.setToolTip("Numbered List (1. item)")
        self.number_btn.setIcon(create_number_list_icon(color="#d0d0d4", size=14))
        self.number_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.number_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.number_btn.clicked.connect(lambda: self.format_requested.emit("number"))
        layout.addWidget(self.number_btn)

        # 7. Checkbox Task Button
        self.todo_btn = QPushButton(parent=self)
        self.todo_btn.setObjectName("FormatBtn")
        self.todo_btn.setToolTip("To-Do Checkbox (- [ ])")
        self.todo_btn.setIcon(create_checkbox_icon(color="#0a84ff", box_color="#d0d0d4", size=14))
        self.todo_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.todo_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.todo_btn.clicked.connect(lambda: self.format_requested.emit("todo"))
        layout.addWidget(self.todo_btn)

        # Divider 2
        divider2 = QFrame(parent=self)
        divider2.setObjectName("VDivider")
        divider2.setFrameShape(QFrame.Shape.VLine)
        layout.addWidget(divider2)

        # 7. Link Button
        self.link_btn = QPushButton(parent=self)
        self.link_btn.setObjectName("FormatBtn")
        self.link_btn.setToolTip("Insert Link (Ctrl+K)")
        self.link_btn.setIcon(create_link_icon(color="#d0d0d4", size=14))
        self.link_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.link_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.link_btn.clicked.connect(lambda: self.format_requested.emit("link"))
        layout.addWidget(self.link_btn)

        # 8. Inline Code Button
        self.code_btn = QPushButton("</>", parent=self)
        self.code_btn.setObjectName("FormatBtn")
        self.code_btn.setToolTip("Inline Code (`code`)")
        code_font = QFont("Monospace", 9)
        self.code_btn.setFont(code_font)
        self.code_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.code_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.code_btn.clicked.connect(lambda: self.format_requested.emit("code"))
        layout.addWidget(self.code_btn)

        # Divider 3
        divider3 = QFrame(parent=self)
        divider3.setObjectName("VDivider")
        divider3.setFrameShape(QFrame.Shape.VLine)
        layout.addWidget(divider3)

        # 9. Chevron / Color Picker Button
        self.chevron_btn = QPushButton(parent=self)
        self.chevron_btn.setObjectName("FormatBtn")
        self.chevron_btn.setToolTip("Text & Highlight Color")
        self.chevron_btn.setIcon(create_chevron_icon("down", color="#d0d0d4", size=12))
        self.chevron_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chevron_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chevron_btn.clicked.connect(self._toggle_color_popup)
        layout.addWidget(self.chevron_btn)

        # Independent Text & Highlight Color Modal Popup
        self.color_popup = ColorPickerPopup(parent=None)
        self.color_popup.text_color_selected.connect(self.text_color_requested.emit)
        self.color_popup.highlight_color_selected.connect(self.highlight_color_requested.emit)
        self.refresh_theme()

    def refresh_theme(self) -> None:
        """Apply active ThemePalette colors to the selection toolbar, its icons, and color popup."""
        pal = get_active_palette()
        self.setStyleSheet(f"""
            QFrame#SelectionFormatToolbar {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border_strong};
                border-radius: 8px;
            }}
            QPushButton#FormatBtn {{
                background-color: transparent;
                color: {pal.text_primary};
                border: none;
                border-radius: 4px;
                font-size: 13px;
                padding: 0px;
                min-width: 26px;
                min-height: 26px;
            }}
            QPushButton#FormatBtn:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            QPushButton#FormatBtn:pressed {{
                background-color: {pal.bg_selected};
            }}
            QFrame#VDivider {{
                background-color: {pal.border_default};
                width: 1px;
                max-width: 1px;
                margin: 4px 2px;
            }}
        """)
        self.bullet_btn.setIcon(create_bullet_list_icon(color=pal.text_secondary, size=14))
        self.number_btn.setIcon(create_number_list_icon(color=pal.text_secondary, size=14))
        self.todo_btn.setIcon(create_checkbox_icon(color=pal.accent, box_color=pal.text_secondary, size=14))
        self.link_btn.setIcon(create_link_icon(color=pal.text_secondary, size=14))
        self.chevron_btn.setIcon(create_chevron_icon("down", color=pal.text_secondary, size=12))
        self.color_popup.refresh_theme()

        self.adjustSize()

    def _show_heading_menu(self) -> None:
        """Open a compact heading level menu (H1-H6 and Normal Text) below the H button."""
        if hasattr(self, "color_popup") and self.color_popup.isVisible():
            self.color_popup.hide()
        menu = ModernContextMenu(parent=self)
        actions = []
        for level in range(1, 7):
            act = menu.addAction(f"H{level}  Heading {level}")
            actions.append((act, f"h{level}"))
        menu.addSeparator()
        normal_act = menu.addAction("Normal Text")
        actions.append((normal_act, "paragraph"))

        pos = self.heading_btn.mapToGlobal(QPoint(0, self.heading_btn.height() + 4))
        chosen = menu.exec(pos)
        if chosen is not None:
            for act, fmt_key in actions:
                if chosen == act:
                    self.format_requested.emit(fmt_key)
                    break

    def _toggle_color_popup(self) -> None:
        """Toggle the visibility of the color picker popup anchored below the chevron."""
        if self.color_popup.isVisible():
            self.color_popup.hide()
        else:
            self.color_popup.show_below_widget(self.chevron_btn)

    def hide(self) -> None:
        """Hide toolbar and close any active color modal."""
        if hasattr(self, "color_popup"):
            self.color_popup.hide()
        super().hide()

    def show_above_rect(self, global_rect: QRect) -> None:
        """Position and display the toolbar centered directly above the selection bounds."""
        if hasattr(self, "color_popup") and self.color_popup.isVisible():
            self.color_popup.hide()
        self.adjustSize()
        bar_w = self.width()
        bar_h = self.height()

        # Center horizontally over selection
        x = global_rect.center().x() - (bar_w // 2)
        # Position 6px above top of selection
        y = global_rect.top() - bar_h - 6

        # Screen boundary checks
        screen = self.screen()
        if screen:
            geom = screen.availableGeometry()
            # If toolbar would be clipped at top, place 6px below selection instead
            if y < geom.top():
                y = global_rect.bottom() + 6
            if x < geom.left() + 8:
                x = geom.left() + 8
            elif x + bar_w > geom.right() - 8:
                x = geom.right() - bar_w - 8

        self.move(x, y)
        self.show()
        self.raise_()
