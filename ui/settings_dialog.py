"""Modern dark-themed dedicated settings modal dialog."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import Callable, List, Optional, Tuple

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QDesktopServices,
    QFont,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsBlurEffect,
    QGraphicsDropShadowEffect,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.config import ConfigManager
from ui.theme import get_active_palette, get_tooltip_qss
from utils.icons import (
    create_backup_icon,
    create_badge_pixmap,
    create_chevron_icon,
    create_close_icon,
    create_code_icon,
    create_info_icon,
    create_keyboard_icon,
    create_palette_icon,
    create_search_icon,
    create_settings_icon,
    create_sliders_icon,
    create_type_icon,
)
from utils.image_engine import capture_blurred_backdrop
from utils.paths import get_config_dir, get_default_notes_dir
from utils.sorting import SORT_NAME_ASC, SORT_NAME_DESC, SORT_NEWEST, SORT_OLDEST, normalize_sort_order
from utils.version import get_app_version
from ui.theme import TOOLTIP_QSS


class ToggleSwitch(QAbstractButton):
    """Modern iOS/GNOME-style animated pill toggle switch."""

    def __init__(self, checked: bool = False, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setFixedSize(40, 22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event: QEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pal = get_active_palette()
        is_on = self.isChecked()
        track_color = QColor(pal.accent) if is_on else QColor(pal.bg_button)
        border_color = QColor(pal.accent) if is_on else QColor(pal.border_strong)
        thumb_color = QColor(pal.text_on_accent) if is_on else QColor(pal.text_dim)

        # Track
        rect = QRectF(0.5, 0.5, float(self.width()) - 1.0, float(self.height()) - 1.0)
        radius = float(self.height() - 1) / 2.0
        painter.setPen(QPen(border_color, 1.0))
        painter.setBrush(QBrush(track_color))
        painter.drawRoundedRect(rect, radius, radius)

        # Thumb
        thumb_radius = 8.0
        thumb_x = (float(self.width()) - thumb_radius * 2.0 - 3.0) if is_on else 3.0
        thumb_y = (float(self.height()) - thumb_radius * 2.0) / 2.0
        thumb_rect = QRectF(thumb_x, thumb_y, thumb_radius * 2.0, thumb_radius * 2.0)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(thumb_color))
        painter.drawEllipse(thumb_rect)
        painter.end()


class ModernComboBox(QComboBox):
    """Modern dark-themed styled combo box with vector chevron and dark item popup."""

    def _apply_combo_styles(self) -> None:
        pal = get_active_palette()
        self._chevron_icon = create_chevron_icon("down", color=pal.text_dim, size=12, stroke_width=2.0)
        self.view().setStyleSheet(f"""
            QListView {{
                background-color: transparent;
                color: {pal.text_secondary};
                border: none;
                padding: 4px;
                outline: none;
            }}
            QListView::item {{
                height: 28px;
                padding: 4px 10px;
                border-radius: 5px;
                color: {pal.text_secondary};
            }}
            QListView::item:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            QListView::item:selected {{
                background-color: {pal.bg_selected};
                color: {pal.text_primary};
                font-weight: 600;
            }}
            QScrollBar:vertical {{
                background-color: transparent;
                width: 6px;
                margin: 2px 0;
            }}
            QScrollBar::handle:vertical {{
                background-color: {pal.bg_scrollbar};
                min-height: 20px;
                border-radius: 3px;
            }}
            QScrollBar::handle:vertical:hover {{
                background-color: {pal.bg_scrollbar_hover};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
        """)
        self.setStyleSheet(f"""
            QComboBox {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
                padding: 6px 32px 6px 12px;
                font-size: 13px;
                min-width: 150px;
            }}
            QComboBox:hover {{
                background-color: {pal.bg_hover};
                border-color: {pal.text_dim};
            }}
            QComboBox:focus, QComboBox:on {{
                border-color: {pal.accent};
                background-color: {pal.bg_input_focus};
            }}
            QComboBox::drop-down {{
                border: none;
                background: transparent;
                width: 0px;
            }}
        """)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        # Force Qt to use a standard QListView delegate to prevent unstyled native platform popups
        list_view = QListView(self)
        list_view.setObjectName("ModernComboListView")
        list_view.setCursor(Qt.CursorShape.PointingHandCursor)
        list_view.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
        self.setView(list_view)
        self._apply_combo_styles()

    def showPopup(self) -> None:
        """Ensure popup container frame matches the active theme with no platform borders."""
        pal = get_active_palette()
        popup_frame = self.view().window()
        if isinstance(popup_frame, QFrame):
            popup_frame.setWindowFlags(Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint)
            popup_frame.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            popup_frame.setFrameShape(QFrame.Shape.NoFrame)
            popup_frame.setLineWidth(0)
            popup_frame.setContentsMargins(0, 0, 0, 0)
            popup_frame.setStyleSheet(f"""
                QFrame {{
                    background-color: {pal.bg_popup};
                    border: 1px solid {pal.border_strong};
                    border-radius: 8px;
                }}
            """)
        super().showPopup()

    def paintEvent(self, event: QEvent) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        x = self.width() - 22
        y = (self.height() - 12) // 2
        self._chevron_icon.paint(painter, x, y, 12, 12)
        painter.end()


class SettingRow(QFrame):
    """A clean horizontal setting card containing title, description, and control widget."""

    def __init__(
        self,
        title: str,
        description: str,
        control_widget: QWidget,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.title_text = title
        self.description_text = description
        self.setObjectName("SettingRow")
        self._apply_row_styles()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(16)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        pal = get_active_palette()
        self.title_lbl = QLabel(title, parent=self)
        self.title_lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {pal.text_primary};")
        text_col.addWidget(self.title_lbl)

        self.desc_lbl: Optional[QLabel] = None
        if description:
            self.desc_lbl = QLabel(description, parent=self)
            self.desc_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_dim};")
            self.desc_lbl.setWordWrap(True)
            text_col.addWidget(self.desc_lbl)

        layout.addLayout(text_col, 1)
        layout.addWidget(control_widget, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

    def _apply_row_styles(self) -> None:
        pal = get_active_palette()
        self.setStyleSheet(f"""
            QFrame#SettingRow {{
                background-color: {pal.bg_surface};
                border: 1px solid {pal.border_subtle};
                border-radius: 8px;
            }}
            QFrame#SettingRow:hover {{
                border-color: {pal.border_strong};
            }}
        """)
        if hasattr(self, "title_lbl"):
            self.title_lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {pal.text_primary};")
        if getattr(self, "desc_lbl", None) is not None:
            self.desc_lbl.setStyleSheet(f"font-size: 11px; color: {pal.text_dim};")

    def matches_query(self, query: str) -> bool:
        """Check if row matches search text."""
        q = query.lower()
        return q in self.title_text.lower() or q in self.description_text.lower()


class ModernSettingsDialog(QDialog):
    """Modern dark-themed dedicated settings dialog overlay with category navigation."""

    settings_updated = pyqtSignal()

    def __init__(
        self,
        config_manager: ConfigManager,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.config_manager = config_manager
        self.parent_win = parent.window() if parent else None
        self._blurred_pm: Optional[QPixmap] = None
        self.setting_rows: List[SettingRow] = []
        self._secondary_action_buttons: List[QPushButton] = []
        self._spin_boxes: List[QSpinBox] = []
        self._scroll_areas: List[QScrollArea] = []
        self._category_icon_factories: List[Callable[[str, int], object]] = []
        self._deferred_update_timer = QTimer(self)
        self._deferred_update_timer.setSingleShot(True)
        self._deferred_update_timer.timeout.connect(self.settings_updated.emit)

        self.setWindowTitle("Settings")
        if self.parent_win:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setGeometry(self.parent_win.rect())
            self.parent_win.installEventFilter(self)
            self._capture_blurred_backdrop()
        else:
            self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setFixedSize(860, 620)

        self.setStyleSheet(f"""
            QDialog {{
                background-color: transparent;
            }}
            {TOOLTIP_QSS}
        """)

        if self.parent_win is None:
            self._esc_shortcut = QShortcut(QKeySequence("Esc"), self)
            self._esc_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            self._esc_shortcut.activated.connect(self.accept)
        else:
            self._esc_shortcut = None

        self._init_ui()

    def _update_card_geometry(self) -> None:
        """Adjust card size smoothly on parent resize."""
        if self.parent_win and hasattr(self, "card"):
            w = min(860, max(560, self.width() - 40))
            h = min(620, max(460, self.height() - 40))
            self.card.setFixedSize(w, h)

    def _init_ui(self) -> None:
        """Construct the settings dialog layout and components."""
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        # 1. Main Modal Card
        self.card = QFrame(parent=self)
        self.card.setObjectName("SettingsCard")
        self.card.setFixedSize(860, 620)
        self._update_card_geometry()
        self.card.setStyleSheet(f"""
            QFrame#SettingsCard {{
                background-color: {get_active_palette().bg_card};
                border: 1px solid {get_active_palette().border_strong};
                border-radius: 14px;
            }}
            {get_tooltip_qss()}
        """)
        outer_layout.addWidget(self.card)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(22, 18, 22, 18)
        card_layout.setSpacing(12)

        # 2. Header
        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(12)

        self.icon_lbl = QLabel(parent=self.card)
        header_layout.addWidget(self.icon_lbl)

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)

        self.title_lbl = QLabel("Settings", parent=self.card)
        title_col.addWidget(self.title_lbl)

        self.sub_lbl = QLabel("Preferences and workspace configuration", parent=self.card)
        title_col.addWidget(self.sub_lbl)
        header_layout.addLayout(title_col, 1)

        # Search Bar
        self.search_edit = QLineEdit(parent=self.card)
        self.search_edit.setPlaceholderText("Search settings...")
        self._search_icon_action = self.search_edit.addAction(
            create_search_icon(color=get_active_palette().text_muted, size=14),
            QLineEdit.ActionPosition.LeadingPosition,
        )
        self.search_edit.setFixedWidth(240)
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.search_edit.installEventFilter(self)
        header_layout.addWidget(self.search_edit)

        # Close button
        self.close_btn = QPushButton(parent=self.card)
        self.close_btn.setFixedSize(30, 30)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("Close (Esc or Space)")
        self.close_btn.clicked.connect(self.accept)
        header_layout.addWidget(self.close_btn)
        card_layout.addLayout(header_layout)

        # Divider line
        self.h_divider = QFrame(parent=self.card)
        self.h_divider.setFrameShape(QFrame.Shape.HLine)
        self.h_divider.setFrameShadow(QFrame.Shadow.Plain)
        card_layout.addWidget(self.h_divider)

        # 3. Two-Column Body: Navigation Sidebar + Pages Stack
        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(14)

        # Left Category Navigation Sidebar
        self.nav_sidebar = QWidget(parent=self.card)
        self.nav_sidebar.setFixedWidth(190)
        self.nav_sidebar.setStyleSheet("background-color: transparent;")
        nav_layout = QVBoxLayout(self.nav_sidebar)
        nav_layout.setContentsMargins(0, 0, 0, 0)
        nav_layout.setSpacing(4)

        self.category_buttons: List[QPushButton] = []
        self._category_icon_factories = [
            create_sliders_icon,
            create_type_icon,
            create_code_icon,
            create_backup_icon,
            create_info_icon,
        ]
        category_names = ["General", "Editor", "Markdown", "Git & Backup", "About"]

        for idx, (name, icon_fn) in enumerate(zip(category_names, self._category_icon_factories)):
            btn = QPushButton(name.replace("&", "&&"), parent=self.nav_sidebar)
            btn.setIcon(icon_fn(get_active_palette().text_muted, size=15))
            btn.setIconSize(QSize(16, 16))
            btn.setCheckable(True)
            btn.setChecked(idx == 0)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda checked, i=idx: self._on_category_clicked(i))
            nav_layout.addWidget(btn)
            self.category_buttons.append(btn)

        nav_layout.addStretch()
        body_layout.addWidget(self.nav_sidebar)

        # Vertical Divider
        self.v_divider = QFrame(parent=self.card)
        self.v_divider.setFrameShape(QFrame.Shape.VLine)
        body_layout.addWidget(self.v_divider)

        # Right Content Area (Stacked Widget with Scrollable Category Pages)
        self.stack = QStackedWidget(parent=self.card)
        self.stack.setStyleSheet("background-color: transparent;")

        self.stack.addWidget(self._build_general_page())
        self.stack.addWidget(self._build_editor_page())
        self.stack.addWidget(self._build_markdown_page())
        self.stack.addWidget(self._build_backup_page())
        self.stack.addWidget(self._build_about_page())

        body_layout.addWidget(self.stack, 1)
        card_layout.addLayout(body_layout, 1)

        # 4. Footer
        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 0, 0, 0)
        footer_layout.setSpacing(10)

        self.open_cfg_btn = QPushButton("Open settings.json", parent=self.card)
        self.open_cfg_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_cfg_btn.clicked.connect(self._open_config_file)
        footer_layout.addWidget(self.open_cfg_btn)

        footer_layout.addStretch()

        self.done_btn = QPushButton("Done", parent=self.card)
        self.done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.done_btn.clicked.connect(self.accept)
        footer_layout.addWidget(self.done_btn)

        card_layout.addLayout(footer_layout)
        self._apply_dialog_theme()

    def _create_scroll_page(self) -> Tuple[QScrollArea, QVBoxLayout]:
        """Create a standard scrollable container for a settings page."""
        scroll = QScrollArea(parent=self.card)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_areas.append(scroll)

        container = QWidget()
        container.setStyleSheet("background-color: transparent;")
        layout = QVBoxLayout(container)
        layout.setContentsMargins(4, 2, 8, 4)
        layout.setSpacing(10)

        scroll.setWidget(container)
        return scroll, layout

    # =========================================================================
    # Page Builders
    # =========================================================================

    def _build_general_page(self) -> QWidget:
        """Construct the General & Workspace settings page."""
        scroll, layout = self._create_scroll_page()
        cfg = self.config_manager.settings

        # 1. Confirm Deletion
        del_toggle = ToggleSwitch(checked=cfg.general.confirm_delete)
        del_toggle.toggled.connect(self._on_confirm_delete_toggled)
        r1 = SettingRow("Confirm on Delete", "Prompt a confirmation modal before deleting notes or folders", del_toggle)
        layout.addWidget(r1)
        self.setting_rows.append(r1)

        # 2. Interface Theme
        theme_combo = ModernComboBox()
        theme_combo.addItems(["Follow System (Default)", "Light Mode", "Dark Mode"])
        theme_map = {"system": 0, "light": 1, "dark": 2}
        theme_key = (cfg.appearance.theme or "system").strip().lower()
        theme_combo.setCurrentIndex(theme_map.get(theme_key, 0))
        theme_combo.currentIndexChanged.connect(self._on_theme_changed)
        r2 = SettingRow("Interface Theme", "Follow system appearance, or force Light / Dark mode", theme_combo)
        layout.addWidget(r2)
        self.setting_rows.append(r2)

        # 3. Interface Scale (Zoom)
        scale_combo = ModernComboBox()
        scale_options = [
            ("75%", 0.75),
            ("85%", 0.85),
            ("90%", 0.90),
            ("100% (Default)", 1.0),
            ("110%", 1.10),
            ("125%", 1.25),
            ("140%", 1.40),
            ("160%", 1.60),
            ("180%", 1.80),
            ("200%", 2.0),
        ]
        for label, _ in scale_options:
            scale_combo.addItem(label)
        cur_scale = getattr(cfg.general, "ui_scale", 1.0)
        closest_idx = min(range(len(scale_options)), key=lambda i: abs(scale_options[i][1] - cur_scale))
        scale_combo.setCurrentIndex(closest_idx)
        scale_combo.currentIndexChanged.connect(self._on_ui_scale_changed)
        r_scale = SettingRow(
            "Interface Scale",
            "Overall application UI and editor zoom level (Ctrl+ / Ctrl- / Ctrl+0)",
            scale_combo,
        )
        layout.addWidget(r_scale)
        self.setting_rows.append(r_scale)

        # 4. Default Sort Order
        sort_combo = ModernComboBox()
        for label, _ in self.SORT_ORDER_OPTIONS:
            sort_combo.addItem(label)
        cur_sort = normalize_sort_order(getattr(cfg.general, "default_sort_order", SORT_NAME_ASC))
        sort_idx = next(
            (i for i, (_, val) in enumerate(self.SORT_ORDER_OPTIONS) if val == cur_sort),
            0,
        )
        sort_combo.setCurrentIndex(sort_idx)
        sort_combo.currentIndexChanged.connect(self._on_sort_order_changed)
        r_sort = SettingRow(
            "Default Sort Order",
            "Order used for folders (including nested subfolders) and notes when opening the app",
            sort_combo,
        )
        layout.addWidget(r_sort)
        self.setting_rows.append(r_sort)

        # 4. Clear Folder and Note Color Overrides (moved from Appearance)
        clear_colors_btn = QPushButton("Reset Custom Colors")
        clear_colors_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        clear_colors_btn.clicked.connect(self._on_clear_custom_colors)
        self._secondary_action_buttons.append(clear_colors_btn)
        num_folders = len(cfg.appearance.folder_colors)
        num_notes = len(cfg.appearance.note_colors)
        desc = f"{num_folders} folder overrides, {num_notes} note color overrides active"
        r3 = SettingRow("Item Color Customizations", desc, clear_colors_btn)
        layout.addWidget(r3)
        self.setting_rows.append(r3)

        # 4. Open Notes Folder
        open_folder_btn = QPushButton("Reveal in File Manager")
        open_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        open_folder_btn.clicked.connect(self._reveal_notes_folder)
        self._secondary_action_buttons.append(open_folder_btn)
        r4 = SettingRow("Notes Storage Folder", str(get_default_notes_dir()), open_folder_btn)
        layout.addWidget(r4)
        self.setting_rows.append(r4)

        # 5. Restore Factory Defaults
        self.factory_reset_btn = QPushButton("Reset to Defaults")
        self.factory_reset_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.factory_reset_btn.clicked.connect(self._reset_to_defaults)
        r5 = SettingRow(
            "Restore Factory Defaults",
            "Reset all settings, editor typography, layout sizes, and appearance colors to initial factory state as if opening Markup Notes for the first time",
            self.factory_reset_btn,
        )
        layout.addWidget(r5)
        self.setting_rows.append(r5)

        layout.addStretch()
        return scroll

    def _build_editor_page(self) -> QWidget:
        """Construct the Editor typography and behavior settings page."""
        scroll, layout = self._create_scroll_page()
        cfg = self.config_manager.settings

        # 1. Font Size
        size_spin = QSpinBox()
        size_spin.setRange(10, 32)
        size_spin.setValue(cfg.editor.font_size)
        size_spin.setSuffix(" px")
        self._spin_boxes.append(size_spin)
        size_spin.valueChanged.connect(self._on_font_size_changed)
        r1 = SettingRow("Font Size", "Base font size for markdown editor content (default 12 px)", size_spin)
        layout.addWidget(r1)
        self.setting_rows.append(r1)

        # 2. Line Spacing Multiplier
        line_combo = ModernComboBox()
        line_combo.addItems(["1.2 (Compact)", "1.4 (Default)", "1.6 (Relaxed)", "1.8 (Spacious)"])
        val_map = {1.2: 0, 1.4: 1, 1.5: 1, 1.6: 2, 1.8: 3}
        line_combo.setCurrentIndex(val_map.get(cfg.editor.line_height, 1))
        line_combo.currentIndexChanged.connect(self._on_line_height_changed)
        r2 = SettingRow("Line Height", "Vertical line spacing between text paragraphs", line_combo)
        layout.addWidget(r2)
        self.setting_rows.append(r2)

        # 3. Horizontal Padding
        width_spin = QSpinBox()
        width_spin.setRange(860, 1400)
        width_spin.setSingleStep(20)
        width_spin.setValue(max(860, getattr(cfg.editor, "readable_line_width", 860)))
        width_spin.setSuffix(" px")
        self._spin_boxes.append(width_spin)
        width_spin.valueChanged.connect(self._on_readable_line_width_changed)
        r_width = SettingRow("Readable Line Width", "Maximum width of the centered editor text column (min 860 px)", width_spin)
        layout.addWidget(r_width)
        self.setting_rows.append(r_width)

        # 4. Word Wrap
        wrap_toggle = ToggleSwitch(checked=cfg.editor.word_wrap)
        wrap_toggle.toggled.connect(self._on_word_wrap_toggled)
        r3 = SettingRow("Word Wrap", "Soft-wrap long lines to fit the current editor viewport", wrap_toggle)
        layout.addWidget(r3)
        self.setting_rows.append(r3)

        # 5. Breadcrumbs
        breadcrumbs_toggle = ToggleSwitch(checked=getattr(cfg.editor, "show_breadcrumbs", True))
        breadcrumbs_toggle.toggled.connect(self._on_breadcrumbs_toggled)
        r_bc = SettingRow(
            "Show Breadcrumbs",
            "Display the folder and file path bar at the top of the active note",
            breadcrumbs_toggle,
        )
        layout.addWidget(r_bc)
        self.setting_rows.append(r_bc)

        # 6. Sticky Scroll
        sticky_toggle = ToggleSwitch(checked=getattr(cfg.editor, "sticky_scroll", True))
        sticky_toggle.toggled.connect(self._on_sticky_scroll_toggled)
        r_sticky = SettingRow(
            "Sticky Scroll",
            "Pin active section headings at the top of the editor while scrolling",
            sticky_toggle,
        )
        layout.addWidget(r_sticky)
        self.setting_rows.append(r_sticky)

        # 7. Readable Line Length
        readable_toggle = ToggleSwitch(checked=getattr(cfg.editor, "readable_line_length", True))
        readable_toggle.toggled.connect(self._on_readable_line_length_toggled)
        r_readable = SettingRow(
            "Readable Line Length",
            "Center editor text at a comfortable reading width with balanced side margins",
            readable_toggle,
        )
        layout.addWidget(r_readable)
        self.setting_rows.append(r_readable)

        # 5. Tab Width
        tab_combo = ModernComboBox()
        tab_combo.addItems(["2 Spaces", "4 Spaces"])
        tab_combo.setCurrentIndex(0 if cfg.editor.tab_size == 2 else 1)
        tab_combo.currentIndexChanged.connect(lambda idx: self._on_tab_size_changed(2 if idx == 0 else 4))
        r4 = SettingRow("Tab Indentation Width", "Number of spaces inserted per indentation level", tab_combo)
        layout.addWidget(r4)
        self.setting_rows.append(r4)

        layout.addStretch()
        return scroll

    def _build_markdown_page(self) -> QWidget:
        """Construct the Markdown features and rendering settings page."""
        scroll, layout = self._create_scroll_page()
        cfg = self.config_manager.settings

        # 1. LaTeX Math
        latex_toggle = ToggleSwitch(checked=cfg.markdown.render_latex)
        latex_toggle.toggled.connect(self._on_render_latex_toggled)
        r1 = SettingRow("LaTeX Math Rendering", "Render inline and block LaTeX math equations via KaTeX", latex_toggle)
        layout.addWidget(r1)
        self.setting_rows.append(r1)

        # 2. Mermaid Diagrams
        mermaid_toggle = ToggleSwitch(checked=cfg.markdown.render_mermaid)
        mermaid_toggle.toggled.connect(self._on_render_mermaid_toggled)
        r2 = SettingRow("Mermaid Diagrams", "Render live flowcharts and diagrams from mermaid code blocks", mermaid_toggle)
        layout.addWidget(r2)
        self.setting_rows.append(r2)

        # 3. Smart Lists
        list_toggle = ToggleSwitch(checked=cfg.markdown.smart_list)
        list_toggle.toggled.connect(self._on_smart_list_toggled)
        r3 = SettingRow("Smart List Continuation", "Automatically continue bullets, numbers, and checkboxes on Enter", list_toggle)
        layout.addWidget(r3)
        self.setting_rows.append(r3)

        # 4. Code Line Numbers
        code_nums = ToggleSwitch(checked=cfg.markdown.code_line_numbers)
        code_nums.toggled.connect(self._on_code_line_numbers_toggled)
        r4 = SettingRow("Code Block Line Numbers", "Show line numbering gutter inside fenced code blocks", code_nums)
        layout.addWidget(r4)
        self.setting_rows.append(r4)

        layout.addStretch()
        return scroll

    SORT_ORDER_OPTIONS = [
        ("Name (A-Z) (Default)", SORT_NAME_ASC),
        ("Name (Z-A)", SORT_NAME_DESC),
        ("Newest First", SORT_NEWEST),
        ("Oldest First", SORT_OLDEST),
    ]

    AUTO_BACKUP_DELAY_OPTIONS = [
        ("1 second", 1000),
        ("2.5 seconds (Default)", 2500),
        ("5 seconds", 5000),
        ("10 seconds", 10000),
        ("15 seconds", 15000),
        ("30 seconds", 30000),
        ("1 minute", 60000),
        ("5 minutes", 300000),
    ]

    def _build_backup_page(self) -> QWidget:
        """Construct the Git & Cloud Backup settings page."""
        scroll, layout = self._create_scroll_page()
        cfg = self.config_manager.settings

        # 1. Auto Backup Toggle
        auto_toggle = ToggleSwitch(checked=cfg.backup.auto_backup)
        auto_toggle.toggled.connect(self._on_auto_backup_toggled)
        r1 = SettingRow("Automatic Git Backup", "Commit local note changes automatically on every save", auto_toggle)
        layout.addWidget(r1)
        self.setting_rows.append(r1)

        # 2. Auto Backup Delay
        delay_combo = ModernComboBox()
        for label, _ in self.AUTO_BACKUP_DELAY_OPTIONS:
            delay_combo.addItem(label)
        cur_delay = getattr(cfg.backup, "auto_backup_delay_ms", 2500)
        closest_delay_idx = min(
            range(len(self.AUTO_BACKUP_DELAY_OPTIONS)),
            key=lambda i: abs(self.AUTO_BACKUP_DELAY_OPTIONS[i][1] - cur_delay),
        )
        delay_combo.setCurrentIndex(closest_delay_idx)
        delay_combo.currentIndexChanged.connect(self._on_auto_backup_delay_changed)
        r_delay = SettingRow(
            "Auto-Backup Delay",
            "Wait time after editing stops before committing and syncing changes",
            delay_combo,
        )
        layout.addWidget(r_delay)
        self.setting_rows.append(r_delay)

        # 3. Git Status Info
        notes_git_dir = get_default_notes_dir() / ".git"
        self._git_initialized = notes_git_dir.exists()
        git_status_text = "Initialized (Active)" if self._git_initialized else "Not initialized"
        self.git_status_lbl = QLabel(git_status_text)
        r2 = SettingRow("Local Git Repository", str(notes_git_dir), self.git_status_lbl)
        layout.addWidget(r2)
        self.setting_rows.append(r2)

        layout.addStretch()
        return scroll

    def _build_about_page(self) -> QWidget:
        """Construct the About & System Diagnostics settings page."""
        scroll, layout = self._create_scroll_page()

        # 1. Application Info
        self.version_lbl = QLabel(f"v{get_app_version()}")
        r1 = SettingRow("Markup Notes Version", "Native high-performance Markdown note-taking app", self.version_lbl)
        layout.addWidget(r1)
        self.setting_rows.append(r1)

        # 2. Shortcuts Dialog Launcher
        shortcuts_btn = QPushButton("View Shortcuts (Ctrl+/)")
        shortcuts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        shortcuts_btn.clicked.connect(self._launch_shortcuts_dialog)
        self._secondary_action_buttons.append(shortcuts_btn)
        r2 = SettingRow("Keyboard Shortcuts Cheatsheet", "Complete reference of all editor and navigation keybindings", shortcuts_btn)
        layout.addWidget(r2)
        self.setting_rows.append(r2)

        # 3. Support Development (Bitcoin BTC)
        self._btc_copy_btn = QPushButton("Copy BTC Address")
        self._btc_copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btc_copy_btn.clicked.connect(self._copy_btc_address)
        self._secondary_action_buttons.append(self._btc_copy_btn)
        r3 = SettingRow(
            "Support Development (BTC)",
            "bc1quj4lq7h66dn603vswk4yyu2mdf9kvwn85k49aq",
            self._btc_copy_btn,
        )
        layout.addWidget(r3)
        self.setting_rows.append(r3)

        layout.addStretch()
        return scroll

    def _copy_btc_address(self) -> None:
        """Copy the project Bitcoin address to the system clipboard."""
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("bc1quj4lq7h66dn603vswk4yyu2mdf9kvwn85k49aq")
        self._btc_copy_btn.setText("Copied")
        if not hasattr(self, "_btc_reset_timer"):
            self._btc_reset_timer = QTimer(self)
            self._btc_reset_timer.setSingleShot(True)
            self._btc_reset_timer.timeout.connect(lambda: self._btc_copy_btn.setText("Copy BTC Address"))
        self._btc_reset_timer.start(1500)

    # =========================================================================
    # Event Handlers & State Persistence
    # =========================================================================

    def _on_category_clicked(self, index: int) -> None:
        """Switch active page in the stacked widget."""
        pal = get_active_palette()
        for i, btn in enumerate(self.category_buttons):
            checked = i == index
            btn.setChecked(checked)
            if i < len(self._category_icon_factories):
                btn.setIcon(
                    self._category_icon_factories[i](
                        pal.text_primary if checked else pal.text_muted,
                        size=15,
                    )
                )
        self.stack.setCurrentIndex(index)

    def _on_search_changed(self, text: str) -> None:
        """Filter setting rows across all pages based on search text."""
        query = text.strip().lower()
        for row in self.setting_rows:
            if not query:
                row.setVisible(True)
            else:
                row.setVisible(row.matches_query(query))

    def _on_confirm_delete_toggled(self, checked: bool) -> None:
        self.config_manager.update_general(confirm_delete=checked)
        self.settings_updated.emit()

    def _on_font_size_changed(self, size: int) -> None:
        self.config_manager.update_editor(font_size=size)
        self.settings_updated.emit()

    def _on_line_height_changed(self, index: int) -> None:
        heights = [1.2, 1.4, 1.6, 1.8]
        val = heights[index] if index < len(heights) else 1.4
        self.config_manager.update_editor(line_height=val)
        self.settings_updated.emit()

    def _on_readable_line_width_changed(self, width: int) -> None:
        self.config_manager.update_editor(readable_line_width=width)
        self.settings_updated.emit()

    def _on_word_wrap_toggled(self, checked: bool) -> None:
        self.config_manager.update_editor(word_wrap=checked)
        self.settings_updated.emit()

    def _on_breadcrumbs_toggled(self, checked: bool) -> None:
        self.config_manager.update_editor(show_breadcrumbs=checked)
        self.settings_updated.emit()

    def _on_sticky_scroll_toggled(self, checked: bool) -> None:
        self.config_manager.update_editor(sticky_scroll=checked)
        self.settings_updated.emit()

    def _on_readable_line_length_toggled(self, checked: bool) -> None:
        self.config_manager.update_editor(readable_line_length=checked)
        self.settings_updated.emit()

    def _on_tab_size_changed(self, size: int) -> None:
        self.config_manager.update_editor(tab_size=size)
        self.settings_updated.emit()

    def _on_render_latex_toggled(self, checked: bool) -> None:
        self.config_manager.update_markdown(render_latex=checked)
        self.settings_updated.emit()

    def _on_render_mermaid_toggled(self, checked: bool) -> None:
        self.config_manager.update_markdown(render_mermaid=checked)
        self.settings_updated.emit()

    def _on_smart_list_toggled(self, checked: bool) -> None:
        self.config_manager.update_markdown(smart_list=checked)
        self.settings_updated.emit()

    def _on_code_line_numbers_toggled(self, checked: bool) -> None:
        self.config_manager.update_markdown(code_line_numbers=checked)
        self.settings_updated.emit()

    def _on_theme_changed(self, index: int) -> None:
        themes = ["system", "light", "dark"]
        theme = themes[index] if 0 <= index < len(themes) else "system"
        self.config_manager.settings.appearance.theme = theme
        self.config_manager.save()
        # Defer signal emission so QComboBox popup finishes hidePopup() before QSS repolish
        self._deferred_update_timer.start(0)

    def _apply_dialog_theme(self) -> None:
        """Apply active ThemePalette colors to all dialog chrome, navigation, and controls."""
        pal = get_active_palette()
        tip_qss = get_tooltip_qss(pal)
        self.setStyleSheet(f"QDialog {{ background-color: transparent; }} {tip_qss}")
        if hasattr(self, "card"):
            self.card.setStyleSheet(f"""
                QFrame#SettingsCard {{
                    background-color: {pal.bg_card};
                    border: 1px solid {pal.border_strong};
                    border-radius: 14px;
                }}
                {tip_qss}
            """)
        if hasattr(self, "icon_lbl"):
            gear_icon = create_settings_icon(color=pal.text_primary, size=20)
            badge_pm = create_badge_pixmap(
                gear_icon,
                bg_color=pal.bg_surface,
                border_color=pal.border_strong,
                badge_size=40,
                icon_size=20,
            )
            self.icon_lbl.setPixmap(badge_pm)
        if hasattr(self, "title_lbl"):
            self.title_lbl.setStyleSheet(f"font-size: 17px; font-weight: 700; color: {pal.text_primary};")
        if hasattr(self, "sub_lbl"):
            self.sub_lbl.setStyleSheet(f"font-size: 12px; color: {pal.text_muted};")
        if hasattr(self, "_search_icon_action"):
            self._search_icon_action.setIcon(create_search_icon(color=pal.text_muted, size=14))
        if hasattr(self, "search_edit"):
            self.search_edit.setStyleSheet(f"""
                QLineEdit {{
                    background-color: {pal.bg_input};
                    color: {pal.text_primary};
                    font-size: 12px;
                    border: 1px solid {pal.border_strong};
                    border-radius: 8px;
                    padding: 6px 10px 6px 6px;
                }}
                QLineEdit:focus {{
                    border: 1px solid {pal.accent};
                    background-color: {pal.bg_input_focus};
                }}
            """)
        if hasattr(self, "close_btn"):
            self.close_btn.setIcon(create_close_icon(color=pal.text_muted, size=14))
            self.close_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {pal.bg_surface};
                    border: 1px solid {pal.border_strong};
                    border-radius: 6px;
                }}
                QPushButton:hover {{
                    background-color: {pal.bg_hover};
                }}
                {tip_qss}
            """)
        if hasattr(self, "h_divider"):
            self.h_divider.setStyleSheet(f"background-color: {pal.border_default}; max-height: 1px;")
        if hasattr(self, "v_divider"):
            self.v_divider.setStyleSheet(f"background-color: {pal.border_default}; max-width: 1px;")
        nav_qss = f"""
            QPushButton {{
                text-align: left;
                padding: 8px 12px;
                font-size: 13px;
                font-weight: 500;
                color: {pal.text_muted};
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 8px;
            }}
            QPushButton:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            QPushButton:checked {{
                background-color: {pal.bg_selected};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                font-weight: 600;
            }}
        """
        for btn, icon_fn in zip(self.category_buttons, self._category_icon_factories):
            btn.setIcon(icon_fn(pal.text_primary if btn.isChecked() else pal.text_muted, size=15))
            btn.setStyleSheet(nav_qss)
        scroll_qss = f"""
            QScrollArea {{
                background-color: transparent;
                border: none;
            }}
            QScrollBar:horizontal {{
                height: 0px;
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
        """
        for scroll in self._scroll_areas:
            scroll.setStyleSheet(scroll_qss)
        secondary_btn_qss = f"""
            QPushButton {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
                padding: 5px 12px;
                font-size: 12px;
            }}
            QPushButton:hover {{
                background-color: {pal.bg_hover};
                border-color: {pal.text_dim};
            }}
        """
        for btn in self._secondary_action_buttons:
            btn.setStyleSheet(secondary_btn_qss)
        if hasattr(self, "factory_reset_btn"):
            danger_bg = "rgba(255, 69, 58, 0.14)" if pal.is_dark else "rgba(255, 59, 48, 0.10)"
            danger_hover = "rgba(255, 69, 58, 0.24)" if pal.is_dark else "rgba(255, 59, 48, 0.18)"
            self.factory_reset_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {danger_bg};
                    color: {pal.danger};
                    border: 1px solid {pal.danger};
                    border-radius: 6px;
                    padding: 6px 14px;
                    font-size: 12px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {danger_hover};
                }}
            """)
        spin_qss = f"""
            QSpinBox {{
                background-color: {pal.bg_input};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
                padding: 4px 8px;
                font-size: 13px;
                min-width: 90px;
            }}
            QSpinBox:hover {{
                background-color: {pal.bg_hover};
                border-color: {pal.text_dim};
            }}
            QSpinBox:focus {{
                border-color: {pal.accent};
                background-color: {pal.bg_input_focus};
            }}
        """
        for spin in self._spin_boxes:
            spin.setStyleSheet(spin_qss)
        if hasattr(self, "git_status_lbl"):
            if getattr(self, "_git_initialized", False):
                self.git_status_lbl.setStyleSheet(f"color: {pal.success}; font-weight: 600; font-size: 12px;")
            else:
                self.git_status_lbl.setStyleSheet(f"color: {pal.text_muted}; font-size: 12px;")
        if hasattr(self, "version_lbl"):
            self.version_lbl.setStyleSheet(f"color: {pal.text_primary}; font-weight: 600; font-size: 13px;")
        if hasattr(self, "open_cfg_btn"):
            self.open_cfg_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: transparent;
                    color: {pal.text_muted};
                    border: 1px solid {pal.border_strong};
                    border-radius: 6px;
                    padding: 6px 12px;
                    font-size: 12px;
                }}
                QPushButton:hover {{
                    background-color: {pal.bg_hover};
                    color: {pal.text_primary};
                    border-color: {pal.text_dim};
                }}
            """)
        if hasattr(self, "done_btn"):
            self.done_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {pal.bg_surface};
                    color: {pal.text_primary};
                    border: 1px solid {pal.border_strong};
                    border-radius: 6px;
                    padding: 6px 20px;
                    font-size: 12px;
                    font-weight: 600;
                }}
                QPushButton:hover {{
                    background-color: {pal.bg_hover};
                    border-color: {pal.text_dim};
                }}
            """)

    def refresh_theme(self) -> None:
        """Re-apply active ThemePalette colors to the Settings dialog and its controls live."""
        self._apply_dialog_theme()
        for row in self.setting_rows:
            row._apply_row_styles()
        for combo in self.findChildren(ModernComboBox):
            combo._apply_combo_styles()
        self._capture_blurred_backdrop()
        self.update()

    def _on_ui_scale_changed(self, index: int) -> None:
        """Persist UI zoom scale and propagate immediately."""
        scales = [0.75, 0.85, 0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8, 2.0]
        if 0 <= index < len(scales):
            self.config_manager.update_general(ui_scale=scales[index])
            self._deferred_update_timer.start(0)

    def _on_sort_order_changed(self, index: int) -> None:
        """Persist default file and folder sort order and notify listeners."""
        if 0 <= index < len(self.SORT_ORDER_OPTIONS):
            _, sort_order = self.SORT_ORDER_OPTIONS[index]
            self.config_manager.update_general(default_sort_order=sort_order)
            self.settings_updated.emit()

    def _on_clear_custom_colors(self) -> None:
        self.config_manager.clear_all_custom_colors()
        self.settings_updated.emit()

    def _on_auto_backup_toggled(self, checked: bool) -> None:
        self.config_manager.set_auto_backup(checked)
        self.settings_updated.emit()

    def _on_auto_backup_delay_changed(self, index: int) -> None:
        """Persist automatic backup debounce delay and notify listeners."""
        if 0 <= index < len(self.AUTO_BACKUP_DELAY_OPTIONS):
            _, delay_ms = self.AUTO_BACKUP_DELAY_OPTIONS[index]
            self.config_manager.set_auto_backup_delay_ms(delay_ms)
            self.settings_updated.emit()

    def _reveal_notes_folder(self) -> None:
        """Open the notes directory in system file manager."""
        folder = get_default_notes_dir()
        folder.mkdir(parents=True, exist_ok=True)
        url = QUrl.fromLocalFile(str(folder))
        if not QDesktopServices.openUrl(url):
            try:
                subprocess.Popen(["xdg-open", str(folder)])
            except OSError:
                pass

    def _open_config_file(self) -> None:
        """Open the raw settings.json in the user's default text editor."""
        cfg_file = self.config_manager.config_path
        if not cfg_file.exists():
            self.config_manager.save()
        url = QUrl.fromLocalFile(str(cfg_file))
        if not QDesktopServices.openUrl(url):
            try:
                subprocess.Popen(["xdg-open", str(cfg_file)])
            except OSError:
                pass

    def _rebuild_pages(self) -> None:
        """Rebuild all category pages to reflect refreshed configuration state."""
        current_idx = self.stack.currentIndex()
        self.setting_rows.clear()
        while self.stack.count() > 0:
            w = self.stack.widget(0)
            self.stack.removeWidget(w)
            w.deleteLater()

        self.stack.addWidget(self._build_general_page())
        self.stack.addWidget(self._build_editor_page())
        self.stack.addWidget(self._build_markdown_page())
        self.stack.addWidget(self._build_backup_page())
        self.stack.addWidget(self._build_about_page())
        self.stack.setCurrentIndex(current_idx)

    def _reset_to_defaults(self) -> None:
        """Reset all configuration values to defaults using modern confirmation modal."""
        from ui.dialogs import ModernConfirmDialog
        from utils.icons import create_alert_icon

        confirmed = ModernConfirmDialog.ask(
            parent=self,
            title="Restore Factory Defaults",
            message=(
                "Are you sure you want to restore all settings to their original factory defaults?\n\n"
                "This will reset all preferences, editor typography, layout sizes, and appearance "
                "colors to initial factory state as if opening Markup Notes for the first time.\n\n"
                "Your notes and folders will remain completely safe and untouched."
            ),
            confirm_text="Reset to Defaults",
            is_destructive=True,
            custom_icon=create_alert_icon("#ff453a", size=20),
            dialog_width=470,
        )
        if confirmed:
            self.config_manager.reset_to_defaults()
            if self.parent_win and hasattr(self.parent_win, "restore_default_layout"):
                self.parent_win.restore_default_layout()
            self._rebuild_pages()
            self.settings_updated.emit()

    def _launch_shortcuts_dialog(self) -> None:
        """Launch the shortcuts modal directly from the About page."""
        self.reject()
        if self.parent_win and hasattr(self.parent_win, "show_shortcuts_cheatsheet"):
            self.parent_win.show_shortcuts_cheatsheet()

    # =========================================================================
    # Frosted Glass Gaussian Blur Backdrop
    # =========================================================================

    def _capture_blurred_backdrop(self) -> None:
        """Capture the parent window contents and render a fast downscaled blurred backdrop."""
        if not self.parent_win:
            self._blurred_pm = None
            return
        self._blurred_pm = capture_blurred_backdrop(self.parent_win, radius=24.0, scrim_alpha=185)

    def prepare_for_reopen(self) -> None:
        """Refresh backdrop and event filter before re-showing a cached Settings dialog instance."""
        if self.parent_win:
            self.setGeometry(self.parent_win.rect())
            self._update_card_geometry()
            self.parent_win.installEventFilter(self)
            self._capture_blurred_backdrop()
        if hasattr(self, "search_edit") and self.search_edit.text():
            self.search_edit.clear()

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

    def paintEvent(self, event: QEvent) -> None:
        """Paint blurred backdrop and lightweight card drop shadow."""
        pal = get_active_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if self._blurred_pm is not None:
            painter.drawPixmap(self.rect(), self._blurred_pm)
        else:
            r, g, b = pal.scrim_rgb
            painter.fillRect(self.rect(), QColor(r, g, b, 190 if self.parent_win else 210))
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
        """Dismiss dialog when clicking on the dark backdrop outside the central card."""
        if hasattr(self, "card"):
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            if not self.card.geometry().contains(pos):
                self.accept()
                event.accept()
                return
        super().mousePressEvent(event)

    def eventFilter(self, watched: object, event: QEvent) -> bool:
        """Keep overlay geometry synchronized with parent window, block parent shortcuts, and handle keys."""
        if self.parent_win and watched == self.parent_win:
            if event.type() == QEvent.Type.Resize:
                self.setGeometry(self.parent_win.rect())
                self._update_card_geometry()
                self.update()
                return False
            # Allow Escape shortcut to dismiss cleanly; absorb all other parent window shortcuts
            if event.type() == QEvent.Type.Shortcut:
                if hasattr(event, "key") and event.key() == QKeySequence(Qt.Key.Key_Escape):
                    self.accept()
                return True
            if event.type() == QEvent.Type.ShortcutOverride:
                if hasattr(event, "key") and event.key() == Qt.Key.Key_Escape:
                    return False
                return True
            if event.type() == QEvent.Type.KeyPress:
                key_event: QKeyEvent = event  # type: ignore
                if key_event.key() == Qt.Key.Key_Escape:
                    self.accept()
                    return True
                return True
            if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
                return True
        elif hasattr(self, "search_edit") and watched == self.search_edit and event.type() == QEvent.Type.KeyPress:
            key_event: QKeyEvent = event  # type: ignore
            if key_event.key() == Qt.Key.Key_Space and not self.search_edit.text().strip():
                self.accept()
                return True
            elif key_event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.accept()
                return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Allow dismissal via Space or Escape keys."""
        if event.key() == Qt.Key.Key_Space:
            focus_w = self.focusWidget()
            if not isinstance(focus_w, (QLineEdit, QSpinBox, QComboBox)):
                self.accept()
                return
        elif event.key() == Qt.Key.Key_Escape:
            self.accept()
            return
        super().keyPressEvent(event)
