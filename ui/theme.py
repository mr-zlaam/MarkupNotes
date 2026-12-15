"""Centralized theme palette registry and QSS generator for Markup Notes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Tuple


@dataclass(frozen=True)
class ThemePalette:
    """Single source of truth for every color token used across the application."""

    name: str
    is_dark: bool

    # Core surfaces
    bg_window: str
    bg_sidebar: str
    bg_notes_list: str
    bg_editor: str
    bg_card: str
    bg_surface: str
    bg_input: str
    bg_input_focus: str
    bg_hover: str
    bg_selected: str
    bg_tab_bar: str
    bg_tab_hover: str
    bg_popup: str
    bg_button: str
    bg_button_hover: str
    bg_button_pressed: str
    bg_tooltip: str
    bg_scrollbar: str
    bg_scrollbar_hover: str

    # Borders & dividers
    border_subtle: str
    border_default: str
    border_strong: str
    border_tooltip: str

    # Text hierarchy
    text_primary: str
    text_editor: str
    text_secondary: str
    text_muted: str
    text_dim: str
    text_disabled: str
    text_on_accent: str

    # Brand & selection
    accent: str
    accent_hover: str
    accent_soft_bg: str
    accent_soft_border: str
    selection_bg: str
    selection_fg: str

    # Semantic status
    success: str
    success_bg: str
    warning: str
    warning_bg: str
    danger: str
    danger_bg: str
    danger_hover: str

    # Backdrop & overlay scrim
    scrim_rgb: Tuple[int, int, int]
    scrim_alpha: int

    # Editor Markdown syntax
    md_syntax_marker: str
    md_heading: str
    md_bold: str
    md_italic: str
    md_code_fg: str
    md_code_bg: str
    md_blockquote_fg: str
    md_blockquote_bar: str
    md_link: str
    md_hr: str
    md_checked_fg: str
    md_checkbox_border: str
    md_bullet: str

    # Embedded rich cards
    code_card_bg: str
    code_card_header_bg: str
    code_card_border: str
    code_card_gutter_bg: str
    code_card_gutter_fg: str
    code_card_text: str
    table_header_bg: str
    table_row_bg: str
    table_alt_row_bg: str
    table_border: str
    math_fg: str
    math_bg: str
    math_border: str
    mermaid_node_bg: str
    mermaid_node_border: str
    mermaid_text: str
    mermaid_edge: str
    date_card_bg: str
    date_card_border: str
    date_card_fg: str


DARK_PALETTE = ThemePalette(
    name="dark",
    is_dark=True,
    # Core surfaces
    bg_window="#242428",
    bg_sidebar="#242428",
    bg_notes_list="#242428",
    bg_editor="#161618",
    bg_card="#1c1c20",
    bg_surface="#2a2a30",
    bg_input="#2c2c32",
    bg_input_focus="#323238",
    bg_hover="#2e2e34",
    bg_selected="#34343c",
    bg_tab_bar="#242428",
    bg_tab_hover="#2e2e34",
    bg_popup="#242428",
    bg_button="#2c2c32",
    bg_button_hover="#383840",
    bg_button_pressed="#38383e",
    bg_tooltip="#202024",
    bg_scrollbar="#3e3e3e",
    bg_scrollbar_hover="#555555",
    # Borders & dividers
    border_subtle="#282828",
    border_default="#2b2b2b",
    border_strong="#3c3c44",
    border_tooltip="#36363c",
    # Text hierarchy
    text_primary="#f5f5f7",
    text_editor="#e6e6e6",
    text_secondary="#e0e0e0",
    text_muted="#b0b0b0",
    text_dim="#8e8e93",
    text_disabled="#6c6c74",
    text_on_accent="#ffffff",
    # Brand & selection
    accent="#0a84ff",
    accent_hover="#0071e3",
    accent_soft_bg="#1a3b5c",
    accent_soft_border="#243347",
    selection_bg="#264f87",
    selection_fg="#ffffff",
    # Semantic status
    success="#30d158",
    success_bg="#14321d",
    warning="#e5a93c",
    warning_bg="#3a2e14",
    danger="#ff453a",
    danger_bg="#381a1f",
    danger_hover="#d9382f",
    # Backdrop & overlay scrim
    scrim_rgb=(10, 10, 14),
    scrim_alpha=185,
    # Editor Markdown syntax
    md_syntax_marker="#6e6e78",
    md_heading="#f5f5f7",
    md_bold="#f5f5f7",
    md_italic="#d4d4dc",
    md_code_fg="#f28b82",
    md_code_bg="#2c2c32",
    md_blockquote_fg="#a0a0aa",
    md_blockquote_bar="#484852",
    md_link="#58a6ff",
    md_hr="#383840",
    md_checked_fg="#787880",
    md_checkbox_border="#6c6c74",
    md_bullet="#8e8e93",
    # Embedded rich cards
    code_card_bg="#16161a",
    code_card_header_bg="#1e1e24",
    code_card_border="#2e2e36",
    code_card_gutter_bg="#18181d",
    code_card_gutter_fg="#6e6e78",
    code_card_text="#e4e4ec",
    table_header_bg="#24242a",
    table_row_bg="#1a1a1f",
    table_alt_row_bg="#1e1e24",
    table_border="#32323a",
    math_fg="#f0f0f5",
    math_bg="#19191e",
    math_border="#2e2e36",
    mermaid_node_bg="#222228",
    mermaid_node_border="#484854",
    mermaid_text="#f0f0f5",
    mermaid_edge="#787886",
    date_card_bg="#222228",
    date_card_border="#383844",
    date_card_fg="#d4d4dc",
)

LIGHT_PALETTE = ThemePalette(
    name="light",
    is_dark=False,
    # Core surfaces
    bg_window="#ffffff",
    bg_sidebar="#f2f2f7",
    bg_notes_list="#f7f7fa",
    bg_editor="#ffffff",
    bg_card="#ffffff",
    bg_surface="#ececf1",
    bg_input="#ffffff",
    bg_input_focus="#ffffff",
    bg_hover="#e9e9ef",
    bg_selected="#e2e8f5",
    bg_tab_bar="#ebebf0",
    bg_tab_hover="#e2e2e9",
    bg_popup="#ffffff",
    bg_button="#e8e8ee",
    bg_button_hover="#dcdce4",
    bg_button_pressed="#d0d0da",
    bg_tooltip="#f8f8fb",
    bg_scrollbar="#c7c7d1",
    bg_scrollbar_hover="#9f9fad",
    # Borders & dividers
    border_subtle="#e8e8ee",
    border_default="#dcdce4",
    border_strong="#c8c8d2",
    border_tooltip="#d4d4de",
    # Text hierarchy
    text_primary="#1c1c1e",
    text_editor="#1c1c1e",
    text_secondary="#2c2c30",
    text_muted="#585862",
    text_dim="#6e6e78",
    text_disabled="#a0a0aa",
    text_on_accent="#ffffff",
    # Brand & selection
    accent="#0a84ff",
    accent_hover="#0070e0",
    accent_soft_bg="#dbeafe",
    accent_soft_border="#bfdbfe",
    selection_bg="#b3d7ff",
    selection_fg="#111827",
    # Semantic status
    success="#1f9d47",
    success_bg="#dcfce7",
    warning="#b7791f",
    warning_bg="#fef3c7",
    danger="#dc2626",
    danger_bg="#fee2e2",
    danger_hover="#b91c1c",
    # Backdrop & overlay scrim
    scrim_rgb=(240, 242, 246),
    scrim_alpha=175,
    # Editor Markdown syntax
    md_syntax_marker="#8e8e98",
    md_heading="#111827",
    md_bold="#111827",
    md_italic="#374151",
    md_code_fg="#b91c1c",
    md_code_bg="#f1f3f6",
    md_blockquote_fg="#4b5563",
    md_blockquote_bar="#cbd5e1",
    md_link="#0066cc",
    md_hr="#d4d4de",
    md_checked_fg="#9ca3af",
    md_checkbox_border="#9ca3af",
    md_bullet="#6e6e78",
    # Embedded rich cards
    code_card_bg="#f6f7f9",
    code_card_header_bg="#eceef2",
    code_card_border="#dcdfe6",
    code_card_gutter_bg="#f0f2f5",
    code_card_gutter_fg="#8c93a0",
    code_card_text="#1f2328",
    table_header_bg="#f0f2f6",
    table_row_bg="#ffffff",
    table_alt_row_bg="#f8f9fb",
    table_border="#dcdce4",
    math_fg="#1c1c1e",
    math_bg="#f6f7f9",
    math_border="#dcdfe6",
    mermaid_node_bg="#f4f6fa",
    mermaid_node_border="#94a3b8",
    mermaid_text="#1e293b",
    mermaid_edge="#64748b",
    date_card_bg="#f2f4f8",
    date_card_border="#d0d7e2",
    date_card_fg="#334155",
)

PALETTES: Dict[str, ThemePalette] = {
    "dark": DARK_PALETTE,
    "light": LIGHT_PALETTE,
}

_ACTIVE_PALETTE: ThemePalette = DARK_PALETTE


def detect_system_theme(app=None) -> str:
    """Detect whether the host desktop environment prefers 'dark' or 'light' mode."""
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QGuiApplication, QPalette

        gui_app = app or QGuiApplication.instance()
        if gui_app is not None and hasattr(gui_app, "styleHints"):
            hints = gui_app.styleHints()
            if hints is not None and hasattr(hints, "colorScheme"):
                scheme = hints.colorScheme()
                if scheme == Qt.ColorScheme.Dark:
                    return "dark"
                if scheme == Qt.ColorScheme.Light:
                    return "light"

        if gui_app is not None and hasattr(gui_app, "palette"):
            win_color = gui_app.palette().color(QPalette.ColorRole.Window)
            if win_color.isValid():
                return "dark" if win_color.lightness() < 128 else "light"
    except Exception:
        pass
    return "dark"


def resolve_palette(theme_name: str = "system", app=None) -> ThemePalette:
    """Resolve 'system', 'light', or 'dark' into a registered ThemePalette."""
    key = (theme_name or "system").strip().lower()
    if key in ("system", "auto", ""):
        key = detect_system_theme(app)
    return PALETTES.get(key, DARK_PALETTE)


def get_active_palette() -> ThemePalette:
    """Return the currently active application ThemePalette."""
    return _ACTIVE_PALETTE


def set_active_theme(theme_name: str = "system", app=None) -> ThemePalette:
    """Set and return the active application ThemePalette."""
    global _ACTIVE_PALETTE
    _ACTIVE_PALETTE = resolve_palette(theme_name, app=app)
    return _ACTIVE_PALETTE


def get_tooltip_qss(palette: Optional[ThemePalette] = None) -> str:
    """Return the QToolTip stylesheet generated from `palette`."""
    p = palette or get_active_palette()
    return f"""
QToolTip {{
    background-color: {p.bg_tooltip};
    color: {p.text_secondary};
    border: 1px solid {p.border_tooltip};
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 11px;
    font-weight: 500;
}}
"""


def build_theme_qss(palette: Optional[ThemePalette] = None) -> str:
    """Build the full application QSS stylesheet from `palette` color tokens."""
    p = palette or get_active_palette()
    return f"""
/* Global Window & Fonts */
QMainWindow, QWidget {{
    background-color: {p.bg_window};
    color: {p.text_secondary};
    font-family: -apple-system, BlinkMacSystemFont, "Cantarell", "Inter", "Segoe UI", "Ubuntu", sans-serif;
    font-size: 13px;
}}

/* Splitter Styling */
QSplitter::handle {{
    background-color: {p.border_default};
}}

QSplitter::handle:horizontal {{
    width: 1px;
}}

/* Sidebar List (flat fallback) */
QListWidget#SidebarList {{
    background-color: {p.bg_sidebar};
    border: none;
    padding: 8px 4px;
    outline: none;
}}

QListWidget#SidebarList::item {{
    padding: 6px 8px;
    border-radius: 4px;
    margin: 1px 2px;
    color: {p.text_muted};
    font-weight: 500;
}}

QListWidget#SidebarList::item:selected {{
    background-color: {p.bg_selected};
    color: {p.text_primary};
}}

QListWidget#SidebarList::item:hover:!selected {{
    background-color: {p.bg_hover};
    color: {p.text_secondary};
}}

/* Sidebar Tree (hierarchical folder structure) */
QTreeWidget#SidebarTree {{
    background-color: {p.bg_sidebar};
    border: none;
    padding: 6px 4px;
    outline: none;
    show-decoration-selected: 1;
}}

QTreeWidget#SidebarTree::item {{
    padding: 6px 4px;
    border-radius: 0px;
    margin: 0px;
    color: {p.text_muted};
    font-weight: 500;
}}

QTreeWidget#SidebarTree::item:selected,
QTreeWidget#SidebarTree::branch:selected {{
    background-color: {p.bg_selected};
    color: {p.text_primary};
}}

QTreeWidget#SidebarTree::item:hover:!selected,
QTreeWidget#SidebarTree::branch:hover:!selected {{
    background-color: {p.bg_hover};
    color: {p.text_secondary};
}}

QTreeWidget#SidebarTree::branch {{
    background: transparent;
}}

QTreeWidget#SidebarTree::branch:has-children:closed {{
    image: url("CHEVRON_RIGHT_URL");
}}

QTreeWidget#SidebarTree::branch:has-children:open {{
    image: url("CHEVRON_DOWN_URL");
}}

/* Note Cards List */
QListWidget#NoteCardsList {{
    background-color: {p.bg_notes_list};
    border: none;
    border-right: 1px solid {p.border_default};
    outline: none;
    padding: 4px;
}}

QListWidget#NoteCardsList::item {{
    background-color: transparent;
    border-bottom: 1px solid {p.border_subtle};
    padding: 10px 14px;
    border-radius: 6px;
    margin: 2px 4px;
}}

QListWidget#NoteCardsList::item:selected {{
    background-color: {p.bg_selected};
}}

QListWidget#NoteCardsList::item:hover:!selected {{
    background-color: {p.bg_hover};
}}

/* Search Input */
QLineEdit#SearchBar {{
    background-color: {p.bg_input};
    color: {p.text_primary};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 6px 10px 6px 4px;
    margin: 0px;
    font-size: 12px;
}}

QLineEdit#SearchBar:focus {{
    border: 1px solid {p.accent};
    background-color: {p.bg_input_focus};
}}

/* Editor Styling */
QTextEdit#MarkdownEditor, QPlainTextEdit#MarkdownEditor {{
    background-color: {p.bg_editor};
    color: {p.text_editor};
    font-size: 16pt;
    border: none;
    selection-background-color: {p.selection_bg};
    selection-color: {p.selection_fg};
}}

/* Toolbar Buttons */
QPushButton#ActionBtn {{
    background-color: transparent;
    color: {p.text_dim};
    border: none;
    border-radius: 4px;
    padding: 5px 8px;
    font-weight: 500;
}}

QPushButton#ActionBtn:hover {{
    background-color: {p.bg_input_focus};
    color: {p.text_on_accent};
}}

QPushButton#ActionBtn:pressed {{
    background-color: {p.bg_button_pressed};
}}

/* Icon Buttons */
QPushButton#IconButton {{
    background-color: transparent;
    border: none;
    border-radius: 4px;
    padding: 3px;
}}

QPushButton#IconButton:hover {{
    background-color: {p.bg_selected};
}}

QPushButton#IconButton:pressed {{
    background-color: {p.bg_button_pressed};
}}

/* Scrollbars */
QScrollBar:vertical {{
    border: none;
    background: transparent;
    width: 8px;
    margin: 0;
}}

QScrollBar::handle:vertical {{
    background: {p.bg_scrollbar};
    min-height: 24px;
    border-radius: 4px;
}}

QScrollBar::handle:vertical:hover {{
    background: {p.bg_scrollbar_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
    background: transparent;
}}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}

QScrollBar:horizontal {{
    border: none;
    background: transparent;
    height: 5px;
    margin: 0;
}}

QScrollBar::handle:horizontal {{
    background: rgba(128, 128, 140, 0.22);
    min-width: 24px;
    border-radius: 2px;
}}

QScrollBar::handle:horizontal:hover {{
    background: rgba(128, 128, 140, 0.42);
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
    background: transparent;
}}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: transparent;
}}

QScrollBar::corner, QAbstractScrollArea::corner {{
    background: transparent;
}}

/* Context Menus */
QMenu {{
    background-color: {p.bg_popup};
    color: {p.text_primary};
    border: 1px solid {p.border_strong};
    border-radius: 8px;
    padding: 5px;
}}

QMenu::item {{
    background-color: transparent;
    padding: 7px 22px 7px 10px;
    border-radius: 5px;
    margin: 1px;
    font-size: 13px;
    font-weight: 500;
}}

QMenu::item:selected {{
    background-color: {p.accent};
    color: {p.text_on_accent};
}}

QMenu::item:disabled {{
    color: {p.text_disabled};
}}

QMenu::separator {{
    height: 1px;
    background-color: {p.border_strong};
    margin: 4px 6px;
}}

/* Tooltips */
QToolTip {{
    background-color: {p.bg_tooltip};
    color: {p.text_secondary};
    border: 1px solid {p.border_tooltip};
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 11px;
    font-weight: 500;
}}

/* File Dialog */
QFileDialog {{
    background-color: {p.bg_tooltip};
    color: {p.text_secondary};
}}
QFileDialog QListView, QFileDialog QTreeView {{
    background-color: {p.bg_sidebar};
    color: {p.text_secondary};
    border: 1px solid {p.border_tooltip};
    border-radius: 6px;
    selection-background-color: {p.accent};
    selection-color: {p.text_on_accent};
}}
QFileDialog QHeaderView::section {{
    background-color: {p.bg_popup};
    color: {p.text_dim};
    padding: 4px;
    border: none;
    border-bottom: 1px solid {p.border_tooltip};
}}
QFileDialog QLineEdit {{
    background-color: {p.bg_tab_bar};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 6px 10px;
    color: {p.text_primary};
}}
QFileDialog QPushButton {{
    background-color: {p.bg_button};
    color: {p.text_secondary};
    border: 1px solid {p.border_strong};
    border-radius: 6px;
    padding: 6px 14px;
}}
QFileDialog QPushButton:hover {{
    background-color: {p.bg_button_hover};
    color: {p.text_primary};
}}
"""


DARK_THEME_QSS = build_theme_qss(DARK_PALETTE)
TOOLTIP_QSS = get_tooltip_qss(DARK_PALETTE)


_LAST_APPLIED_THEME_KEY = None


def apply_theme(app, ui_scale: float = 1.0, theme: str = "system") -> ThemePalette:
    """Apply the application-wide palette styling and ensure assets with optional UI scaling."""
    global _LAST_APPLIED_THEME_KEY
    from PyQt6.QtGui import QColor, QPalette
    from PyQt6.QtWidgets import QStyleFactory, QToolTip
    from utils.cursors import install_global_button_cursor_filter
    from utils.icons import ensure_chevron_assets

    palette = set_active_theme(theme, app=app)
    if app is None:
        return palette

    theme_key = (id(app), palette.name, round(float(ui_scale), 3), bool(app.styleSheet()))
    if theme_key == _LAST_APPLIED_THEME_KEY:
        return palette
    _LAST_APPLIED_THEME_KEY = theme_key

    # Ensure clean cross-platform Fusion base style so Linux desktop plugins
    # (e.g. qt6ct, GTK) cannot force yellow system palettes (#ffffdc) on tooltips.
    if hasattr(app, "style") and app.style() is not None:
        if app.style().objectName().lower() != "fusion":
            fusion_style = QStyleFactory.create("Fusion")
            if fusion_style is not None:
                app.setStyle(fusion_style)

    # Set tooltip palette on both QToolTip and QApplication
    tip_pal = QToolTip.palette()
    tip_pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette.bg_tooltip))
    tip_pal.setColor(QPalette.ColorRole.ToolTipText, QColor(palette.text_secondary))
    tip_pal.setColor(QPalette.ColorRole.Window, QColor(palette.bg_tooltip))
    tip_pal.setColor(QPalette.ColorRole.WindowText, QColor(palette.text_secondary))
    tip_pal.setColor(QPalette.ColorRole.Base, QColor(palette.bg_tooltip))
    tip_pal.setColor(QPalette.ColorRole.Text, QColor(palette.text_secondary))
    QToolTip.setPalette(tip_pal)

    app_pal = app.palette()
    app_pal.setColor(QPalette.ColorRole.ToolTipBase, QColor(palette.bg_tooltip))
    app_pal.setColor(QPalette.ColorRole.ToolTipText, QColor(palette.text_secondary))
    app_pal.setColor(QPalette.ColorRole.Window, QColor(palette.bg_window))
    app_pal.setColor(QPalette.ColorRole.WindowText, QColor(palette.text_secondary))
    app.setPalette(app_pal)

    tip_font = QToolTip.font()
    tip_font.setPointSize(max(8, int(round(10 * ui_scale))))
    QToolTip.setFont(tip_font)

    install_global_button_cursor_filter(app)

    base_font_px = max(9, int(round(13 * ui_scale)))
    search_font_px = max(9, int(round(12 * ui_scale)))
    status_font_px = max(8, int(round(11 * ui_scale)))

    themed_qss = build_theme_qss(palette)
    themed_qss = themed_qss.replace("font-size: 13px;", f"font-size: {base_font_px}px;")
    themed_qss = themed_qss.replace("font-size: 12px;", f"font-size: {search_font_px}px;")
    themed_qss = themed_qss.replace("font-size: 11px;", f"font-size: {status_font_px}px;")

    try:
        right_path, down_path = ensure_chevron_assets()
        r_url = right_path.resolve().as_posix()
        d_url = down_path.resolve().as_posix()
        themed_qss = themed_qss.replace("CHEVRON_RIGHT_URL", r_url).replace("CHEVRON_DOWN_URL", d_url)
    except Exception:
        # Fallback to relative assets path if dynamic resolution fails
        themed_qss = themed_qss.replace("CHEVRON_RIGHT_URL", "assets/chevron_right.png").replace(
            "CHEVRON_DOWN_URL", "assets/chevron_down.png"
        )
    if app.styleSheet() != themed_qss:
        app.setStyleSheet(themed_qss)
    return palette
