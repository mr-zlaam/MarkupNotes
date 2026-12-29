"""Modern dark-themed keyboard shortcuts cheatsheet modal dialog."""

from __future__ import annotations

from typing import List, Optional, Tuple

from PyQt6.QtCore import QEvent, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QKeyEvent, QKeySequence, QMouseEvent, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsBlurEffect,
    QGraphicsDropShadowEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from utils.icons import create_badge_pixmap, create_close_icon, create_keyboard_icon, create_search_icon
from utils.image_engine import capture_blurred_backdrop
from ui.theme import get_active_palette, get_tooltip_qss


SHORTCUT_GROUPS: List[Tuple[str, List[Tuple[str, str, List[str]]]]] = [
    (
        "Markdown & Text Formatting",
        [
            ("Bold", "Toggle bold text formatting around selection", ["Ctrl", "B"]),
            ("Italic", "Toggle italic text formatting around selection", ["Ctrl", "I"]),
            ("Underline", "Toggle underline HTML tags around selection", ["Ctrl", "U"]),
            ("Strikethrough", "Toggle strikethrough syntax around selection", ["Ctrl", "Shift", "X"]),
            ("Inline Code", "Wrap selection in code backticks", ["Ctrl", "Shift", "C"]),
            ("Code Block", "Insert multiline fenced code block", ["Ctrl", "Shift", "K"]),
            ("Insert Link", "Insert or edit markdown link with URL", ["Ctrl", "K"]),
            ("Bulleted List", "Toggle bullet list on current block", ["Ctrl", "Shift", "U"]),
            ("Numbered List", "Toggle ordered numbered list on current block", ["Ctrl", "Shift", "O"]),
            ("Task Checkbox", "Toggle interactive to-do checkbox list", ["Ctrl", "Shift", "T"]),
            ("Heading 1", "Format current line as Heading 1 (#)", ["Ctrl", "1"]),
            ("Heading 2", "Format current line as Heading 2 (##)", ["Ctrl", "2"]),
            ("Heading 3", "Format current line as Heading 3 (###)", ["Ctrl", "3"]),
            ("Blockquote", "Toggle quote block formatting (>)", ["Ctrl", "Shift", "Q"]),
            ("Insert Line Below", "Insert a new line below the current line and jump to it", ["Ctrl", "Enter"]),
            ("Insert Line Above", "Insert a new line above the current line and jump to it", ["Ctrl", "Shift", "Enter"]),
            ("Toggle Word Wrap", "Toggle soft line wrapping on or off", ["Alt", "W"]),
            ("Indent List Item", "Indent bullet or task by 2 spaces", ["Tab"]),
            ("Outdent List Item", "Outdent bullet or task item", ["Shift", "Tab"]),
            ("Slash Command Palette", "Open Notion-style block insert palette", ["/"]),
        ],
    ),
    (
        "Notes & Folders",
        [
            ("New Note", "Create a new note in the active folder", ["Ctrl", "N"]),
            ("New Folder", "Create a new folder or subfolder", ["Ctrl", "Shift", "N"]),
            ("Rename Folder", "Rename the focused folder in the sidebar", ["F2"]),
            ("Rename Note", "Rename the focused note card", ["F2"]),
            ("Delete Folder", "Prompt confirmation to delete focused folder", ["Delete"]),
            ("Delete Note", "Prompt confirmation to delete focused note card", ["Delete"]),
            ("Toggle Folder", "Single-click row to open or close subfolders", ["Click"]),
            ("Collapse / Expand All Folders", "Toggle collapsing or expanding all folders (when Folders pane is focused)", ["Ctrl", "Left Arrow"]),
            ("Reload Workspace", "Sync folders, notes, and customizations from disk", ["Ctrl", "R"]),
            ("Pin / Unpin Note or Folder", "Pin or unpin the active note or focused folder", ["Alt", "P"]),
            ("Multi-Selection Mode", "Right-click item and choose Select", ["Right-Click"]),
            ("Exit Selection Mode", "Cancel multi-note or multi-folder selection", ["Esc"]),
        ],
    ),
    (
        "Navigation & Search",
        [
            ("Next Tab", "Cycle forward through open note tabs", ["Ctrl", "Tab"]),
            ("Previous Tab", "Cycle backward through open note tabs", ["Ctrl", "Shift", "Tab"]),
            ("Close Tab", "Close the active note tab", ["Ctrl", "W"]),
            ("Close Other Tabs", "Close all open tabs except the active tab", ["Ctrl", "K", "Ctrl", "O"]),
            ("Close All Tabs", "Close all open note tabs in one chord", ["Ctrl", "K", "Ctrl", "W"]),
            ("Quick Open Note", "Fuzzy-search and open any note by name", ["Ctrl", "P"]),
            ("Search Across All Notes", "Open global full-text search modal (ripgrep)", ["Ctrl", "Shift", "F"]),
            ("Search & Replace Across Notes", "Open global search and replace modal", ["Ctrl", "Shift", "H"]),
            ("In-Note Find", "Open document search bar overlay", ["Ctrl", "F"]),
            ("In-Note Replace", "Open document find and replace bar", ["Ctrl", "H"]),
            ("Next Search Match", "Jump to the next search occurrence", ["Enter"]),
            ("Previous Match", "Jump to the previous search occurrence", ["Shift", "Enter"]),
            ("Jump to Note Title", "From top line of note, jump up to title", ["Up Arrow"]),
            ("Dismiss Overlay / Palette", "Close find bar, slash menu, or dialog", ["Esc"]),
        ],
    ),
    (
        "Panels, Sync & Export",
        [
            ("Toggle Folders Sidebar", "Expand or collapse the folder tree sidebar", ["Ctrl", "\\"]),
            ("Focus Explorer Sidebar", "Move keyboard focus to the file explorer", ["Ctrl", "E"]),
            ("Collapse / Expand All Folders", "Toggle all folders when Explorer is visible", ["Ctrl", "Left"]),
            ("Toggle Notes List Pane", "Expand or collapse the note cards list", ["Ctrl", "Shift", "\\"]),
            ("Cloud Backup & History", "Open Git sync & version history panel", ["Ctrl", "Shift", "B"]),
            ("Open Markdown File", "Open external .md document into notes", ["Ctrl", "O"]),
            ("Export Note", "Export note to PDF, HTML, or Markdown", ["Ctrl", "Shift", "E"]),
            ("Keyboard Shortcuts", "Display this keyboard shortcuts cheatsheet", ["Ctrl", "/"]),
            ("Preferences & Settings", "Open application settings dialog", ["Ctrl", ","]),
            ("Toggle Dark / Light Mode", "Switch between Dark Mode and Light Mode", ["Alt", "D"]),
            ("Zoom In", "Increase overall application UI and editor zoom", ["Ctrl", "+"]),
            ("Zoom Out", "Decrease overall application UI and editor zoom", ["Ctrl", "-"]),
            ("Reset Zoom", "Restore 100% default application UI zoom", ["Ctrl", "0"]),
        ],
    ),
]


class KeyBadge(QLabel):
    """Sleek keyboard key cap badge component."""

    def __init__(self, key_name: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(key_name, parent)
        pal = get_active_palette()
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(f"""
            QLabel {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                font-family: monospace, "DejaVu Sans Mono", monospace;
                font-size: 11px;
                font-weight: 600;
                border: 1px solid {pal.border_strong};
                border-bottom: 2px solid {pal.border_default};
                border-radius: 4px;
                padding: 2px 7px;
            }}
        """)


class ShortcutRow(QWidget):
    """A single shortcut item displaying title, description, and key cap badges."""

    def __init__(
        self, title: str, description: str, keys: List[str], parent: Optional[QWidget] = None
    ) -> None:
        super().__init__(parent)
        self.title_text = title
        self.description_text = description
        self.keys_text = " ".join(keys)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 7, 12, 7)
        layout.setSpacing(12)

        info_layout = QVBoxLayout()
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(2)

        pal = get_active_palette()
        self.lbl_title = QLabel(title, parent=self)
        self.lbl_title.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {pal.text_primary};")
        info_layout.addWidget(self.lbl_title)

        self.lbl_desc = QLabel(description, parent=self)
        self.lbl_desc.setStyleSheet(f"font-size: 11px; color: {pal.text_muted};")
        info_layout.addWidget(self.lbl_desc)

        layout.addLayout(info_layout, 1)

        keys_layout = QHBoxLayout()
        keys_layout.setContentsMargins(0, 0, 0, 0)
        keys_layout.setSpacing(4)
        for idx, k in enumerate(keys):
            if idx > 0:
                plus_lbl = QLabel("+", parent=self)
                plus_lbl.setStyleSheet(f"color: {pal.text_dim}; font-size: 11px; font-weight: 600;")
                keys_layout.addWidget(plus_lbl)
            keys_layout.addWidget(KeyBadge(k, parent=self))

        layout.addLayout(keys_layout, 0)

        self.setStyleSheet(f"""
            ShortcutRow {{
                background-color: transparent;
                border-radius: 6px;
            }}
            ShortcutRow:hover {{
                background-color: {pal.bg_hover};
            }}
        """)

    def matches(self, query: str) -> bool:
        """Check if this shortcut matches the search query string."""
        if not query:
            return True
        q = query.lower()
        return (
            q in self.title_text.lower()
            or q in self.description_text.lower()
            or q in self.keys_text.lower()
        )


class ModernShortcutsDialog(QDialog):
    """Categorized keyboard shortcuts reference modal dialog with backdrop blur."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.parent_win = parent.window() if parent else None
        self._blurred_pm: Optional[QPixmap] = None

        if self.parent_win:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setGeometry(self.parent_win.rect())
            self.parent_win.installEventFilter(self)
            self._capture_blurred_backdrop()
        else:
            self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setFixedSize(840, 680)

        self.setStyleSheet(f"""
            QDialog {{
                background-color: transparent;
            }}
            {get_tooltip_qss()}
        """)

        if self.parent_win is None:
            self._esc_shortcut = QShortcut(QKeySequence("Esc"), self)
            self._esc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self._esc_shortcut.activated.connect(self.reject)
        else:
            self._esc_shortcut = None

        self._shortcut_rows: List[Tuple[ShortcutRow, QWidget]] = []
        self._group_widgets: List[Tuple[QWidget, List[ShortcutRow]]] = []

        self._init_ui()

    def _capture_blurred_backdrop(self) -> None:
        """Capture the parent window contents and render a fast downscaled blurred backdrop."""
        if not self.parent_win:
            return
        self._blurred_pm = capture_blurred_backdrop(self.parent_win, radius=24.0, scrim_alpha=185)

    def showEvent(self, event: QEvent) -> None:
        """Synchronize geometry with parent window, capture backdrop once if missing, and focus search."""
        if self.parent_win:
            self.setGeometry(self.parent_win.rect())
            self._update_card_geometry()
            if self._blurred_pm is None:
                self._capture_blurred_backdrop()
        super().showEvent(event)
        self.raise_()
        self.activateWindow()
        if hasattr(self, "search_edit"):
            self.search_edit.setFocus()

    def accept(self) -> None:
        if self.parent_win:
            try:
                self.parent_win.removeEventFilter(self)
            except Exception:
                pass
        super().accept()

    def reject(self) -> None:
        if self.parent_win:
            try:
                self.parent_win.removeEventFilter(self)
            except Exception:
                pass
        super().reject()

    def closeEvent(self, event) -> None:
        if self.parent_win:
            try:
                self.parent_win.removeEventFilter(self)
            except Exception:
                pass
        super().closeEvent(event)

    def eventFilter(self, obj, event: QEvent) -> bool:
        """Keep the overlay geometry synchronized with the parent window, block parent shortcuts, and intercept keys."""
        if self.parent_win and obj == self.parent_win:
            if event.type() == QEvent.Type.Resize:
                self.setGeometry(self.parent_win.rect())
                self._update_card_geometry()
                self.update()
                return False
            # Allow Escape shortcut to dismiss cleanly; absorb all other parent window shortcuts
            if event.type() == QEvent.Type.Shortcut:
                if hasattr(event, "key") and event.key() == QKeySequence(Qt.Key.Key_Escape):
                    self.reject()
                return True
            if event.type() == QEvent.Type.ShortcutOverride:
                if hasattr(event, "key") and event.key() == Qt.Key.Key_Escape:
                    return False
                return True
            if event.type() == QEvent.Type.KeyPress:
                key_event: QKeyEvent = event  # type: ignore
                if key_event.key() == Qt.Key.Key_Escape:
                    self.reject()
                    return True
                return True
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
                return True
        elif hasattr(self, "search_edit") and obj == self.search_edit and event.type() == QEvent.Type.KeyPress:
            key_event: QKeyEvent = event  # type: ignore
            if key_event.key() == Qt.Key.Key_Space and not self.search_edit.text().strip():
                self.reject()
                return True
            elif key_event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.reject()
                return True
        return super().eventFilter(obj, event)

    def _update_card_geometry(self) -> None:
        """Adjust card size smoothly on compact screens."""
        if self.parent_win and hasattr(self, "card"):
            w = min(800, max(560, self.width() - 40))
            h = min(640, max(460, self.height() - 40))
            self.card.setFixedSize(w, h)

    def paintEvent(self, event) -> None:
        """Paint blurred backdrop and lightweight card drop shadow."""
        pal = get_active_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if self._blurred_pm is not None:
            painter.drawPixmap(self.rect(), self._blurred_pm)
        elif self.parent_win:
            r, g, b = pal.scrim_rgb
            painter.fillRect(self.rect(), QColor(r, g, b, 190))
        if hasattr(self, "card"):
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            card_geo = QRectF(self.card.geometry())
            if pal.is_dark:
                painter.setBrush(QColor(0, 0, 0, 75))
                painter.drawRoundedRect(card_geo.adjusted(-2.0, 2.0, 2.0, 7.0), 15.0, 15.0)
            else:
                painter.setBrush(QColor(0, 0, 0, 12))
                painter.drawRoundedRect(card_geo.adjusted(-3.0, 1.0, 3.0, 6.0), 16.0, 16.0)
                painter.setBrush(QColor(0, 0, 0, 20))
                painter.drawRoundedRect(card_geo.adjusted(-1.0, 1.0, 1.0, 3.0), 15.0, 15.0)
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Dismiss modal when clicking outside the card on the backdrop."""
        if hasattr(self, "card"):
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            if not self.card.geometry().contains(pos):
                self.reject()
                event.accept()
                return
        super().mousePressEvent(event)

    def _init_ui(self) -> None:
        pal = get_active_palette()
        tip_qss = get_tooltip_qss(pal)
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.card = QFrame(parent=self)
        self.card.setObjectName("ShortcutsCard")
        self.card.setFixedSize(800, 640)
        self.card.setStyleSheet(f"""
            QFrame#ShortcutsCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border_strong};
                border-radius: 14px;
            }}
            {tip_qss}
        """)
        outer_layout.addWidget(self.card)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(24, 20, 24, 20)
        card_layout.setSpacing(14)

        # 1. Header with Badge Icon and Close Button
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(12)

        kb_icon = create_keyboard_icon(color=pal.text_primary, size=20)
        badge_pm = create_badge_pixmap(
            kb_icon,
            bg_color=pal.bg_surface,
            border_color=pal.border_strong,
            badge_size=40,
            icon_size=20,
        )
        icon_label = QLabel(parent=self.card)
        icon_label.setPixmap(badge_pm)
        header_layout.addWidget(icon_label)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        title_lbl = QLabel("Keyboard Shortcuts", parent=self.card)
        title_lbl.setStyleSheet(f"font-size: 17px; font-weight: 700; color: {pal.text_primary};")
        title_col.addWidget(title_lbl)

        sub_lbl = QLabel("Master Markup Notes with quick keyboard actions", parent=self.card)
        sub_lbl.setStyleSheet(f"font-size: 12px; color: {pal.text_muted};")
        title_col.addWidget(sub_lbl)

        header_layout.addLayout(title_col, 1)

        close_btn = QPushButton(parent=self.card)
        close_btn.setObjectName("IconButton")
        close_btn.setIcon(create_close_icon(color=pal.text_muted, size=14))
        close_btn.setFixedSize(30, 30)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setToolTip("Close (Esc or Space)")
        close_btn.clicked.connect(self.reject)
        close_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.bg_surface};
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
            }}
            QPushButton:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            {tip_qss}
        """)
        header_layout.addWidget(close_btn)

        card_layout.addLayout(header_layout)

        # 2. Search & Filter Bar
        self.search_edit = QLineEdit(parent=self.card)
        self.search_edit.setPlaceholderText("Search shortcuts (e.g. bold, link, delete, folder)...")
        self.search_edit.addAction(create_search_icon(color=pal.text_muted, size=14), QLineEdit.ActionPosition.LeadingPosition)
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.search_edit.installEventFilter(self)
        self.search_edit.setStyleSheet(f"""
            QLineEdit {{
                background-color: {pal.bg_input};
                color: {pal.text_primary};
                font-size: 13px;
                border: 1px solid {pal.border_strong};
                border-radius: 8px;
                padding: 8px 12px 8px 8px;
            }}
            QLineEdit:focus {{
                border: 1px solid {pal.accent};
                background-color: {pal.bg_input_focus};
            }}
        """)
        card_layout.addWidget(self.search_edit)

        # 3. Scrollable Categories Area
        scroll = QScrollArea(parent=self.card)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"""
            QScrollArea {{
                background-color: transparent;
                border: none;
            }}
            QScrollBar:vertical {{
                background-color: transparent;
                width: 6px;
                margin: 0px;
            }}
            QScrollBar::handle:vertical {{
                background-color: {pal.bg_scrollbar};
                min-height: 24px;
                border-radius: 3px;
            }}
            QScrollBar::handle:vertical:hover {{
                background-color: {pal.bg_scrollbar_hover};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
        """)

        container = QWidget()
        container.setStyleSheet("background-color: transparent;")
        self.container_layout = QVBoxLayout(container)
        self.container_layout.setContentsMargins(0, 4, 4, 4)
        self.container_layout.setSpacing(16)

        for group_title, items in SHORTCUT_GROUPS:
            group_widget = QWidget(parent=container)
            group_layout = QVBoxLayout(group_widget)
            group_layout.setContentsMargins(0, 0, 0, 0)
            group_layout.setSpacing(4)

            group_header = QLabel(group_title.upper(), parent=group_widget)
            group_header.setStyleSheet(f"""
                QLabel {{
                    color: {pal.text_muted};
                    font-size: 11px;
                    font-weight: 700;
                    letter-spacing: 0.8px;
                    padding-bottom: 2px;
                }}
            """)
            group_layout.addWidget(group_header)

            group_rows: List[ShortcutRow] = []
            for title, desc, keys in items:
                row = ShortcutRow(title, desc, keys, parent=group_widget)
                group_layout.addWidget(row)
                group_rows.append(row)
                self._shortcut_rows.append((row, group_widget))

            self.container_layout.addWidget(group_widget)
            self._group_widgets.append((group_widget, group_rows))

        self.container_layout.addStretch()
        scroll.setWidget(container)
        card_layout.addWidget(scroll, 1)

        # 4. Footer hint
        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 0, 0, 0)
        tip_lbl = QLabel("Tip: Press Space, Esc, or Enter to dismiss.", parent=self.card)
        tip_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_muted}; background-color: transparent;")
        footer_layout.addWidget(tip_lbl)
        footer_layout.addStretch()

        ok_btn = QPushButton("Done", parent=self.card)
        ok_btn.setFixedSize(74, 30)
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ok_btn.clicked.connect(self.accept)
        ok_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                font-size: 12px;
                font-weight: 600;
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
            }}
            QPushButton:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
        """)
        footer_layout.addWidget(ok_btn)

        card_layout.addLayout(footer_layout)

    def _on_search_changed(self, query: str) -> None:
        """Filter shortcuts and group headers dynamically based on query."""
        clean_query = query.strip()
        for group_widget, rows in self._group_widgets:
            any_visible = False
            for row in rows:
                is_match = row.matches(clean_query)
                row.setVisible(is_match)
                if is_match:
                    any_visible = True
            group_widget.setVisible(any_visible)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Close on Space, Escape, or Enter."""
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.reject()
            event.accept()
            return
        super().keyPressEvent(event)

    @staticmethod
    def show_shortcuts(parent: Optional[QWidget] = None) -> None:
        """Convenience method to instantiate and execute the shortcuts modal."""
        dialog = ModernShortcutsDialog(parent=parent)
        dialog.exec()
        dialog.deleteLater()
