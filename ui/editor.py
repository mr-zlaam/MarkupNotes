"""Editor canvas panel with Obsidian-style cursor-aware Live Preview and debounced auto-save."""

from __future__ import annotations

from datetime import date
import math
from pathlib import Path
import re
import time
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    QThreadPool,
    QTimer,
    QUrl,
    QVariantAnimation,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QBrush,
    QColor,
    QContextMenuEvent,
    QDesktopServices,
    QDragEnterEvent,
    QDragMoveEvent,
    QDropEvent,
    QFocusEvent,
    QFont,
    QFontMetricsF,
    QImage,
    QKeyEvent,
    QKeySequence,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QTextBlock,
    QTextBlockFormat,
    QTextCursor,
    QTextDocument,
    QTextOption,
    QTouchEvent,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QTextEdit,
    QToolTip,
    QVBoxLayout,
    QStackedWidget,
    QWidget,
)

from core.note import Note
from ui.breadcrumb_bar import BreadcrumbBar
from ui.context_menu import ModernContextMenu
from ui.date_picker import ModernDatePickerDialog
from ui.dialogs import ModernLinkDialog
from ui.empty_state import EmptyStateWidget
from ui.find_replace import FindReplaceBar
from ui.highlighter import HR_RE, HTML_KBD_RE, LIST_RE, QUOTE_RE, MarkdownHighlighter
from ui.image_lightbox import ImageLightboxOverlay
from ui.selection_toolbar import SelectionFormatToolbar
from ui.slash_menu import SlashCommand, SlashCommandPalette
from ui.sticky_scroll import ScrollToBottomButton, ScrollToTopButton, StickyScrollOverlay
from ui.tab_bar import EditorTabBar
from ui.theme import get_active_palette
from utils.sticky_scroll import ATX_HEADING_RE, HeadingEntry, compute_sticky_headings
from utils.date_card import render_date_card
from utils.exporter import export_note_to_html, export_note_to_pdf
from utils.image_engine import (
    SUPPORTED_IMAGE_EXTENSIONS,
    ImageRegion,
    RemoteImageCacheManager,
    cleanup_orphaned_images,
    copy_pasted_image_file,
    extract_local_image_refs,
    get_cached_image_pixmap,
    get_image_card_dimensions,
    load_full_image,
    render_image_card,
    save_pasted_image,
    set_markdown_image_width,
)
from utils.paths import (
    classify_dropped_local_paths,
    extract_local_paths_from_mime,
    should_accept_external_file_drag,
)
from utils.video_engine import (
    VideoRegion,
    YouTubeCacheManager,
    get_video_card_dimensions,
    render_video_card,
)
from utils.touch import TouchScrollTracker, is_touch_event
from utils.transient_scrollbar import TransientScrollBarController
from utils.doc_cache import (
    LARGE_NOTE_LOADER_BYTES,
    AsyncNoteLoadWorker,
    CachedNoteDocument,
    NoteDocumentCache,
    clean_note_markdown,
    get_file_stat_signature,
)
from utils.note_io import count_words_fast
from utils.undo_manager import PlainTextUndoManager
from utils.icons import (
    create_backup_icon,
    create_bullet_list_icon,
    create_copy_icon,
    create_edit_icon,
    create_export_icon,
    create_eye_icon,
    create_keyboard_icon,
    create_notes_toggle_icon,
    create_open_file_icon,
    create_right_sidebar_icon,
    create_search_icon,
    create_settings_icon,
    create_sidebar_toggle_icon,
    create_trash_icon,
)
from utils.code_engine import (
    CodeCardSyntaxHighlighter,
    CodeRegion,
    get_code_content_width,
    get_code_copy_button_rect,
    get_code_edit_button_rect,
    get_code_gutter_width,
    get_code_scrollbar_geometry,
    render_code_card,
)
from utils.markdown import (
    CHECKBOX_PATTERN,
    apply_highlight_color_to_markdown,
    apply_text_color_to_markdown,
    calculate_block_hanging_indent,
    expand_selection_to_color_tags,
    find_anchor_block_number,
    find_link_at_offset,
    find_link_details_at_offset,
    get_auto_continue_prefix,
    get_checkbox_info,
    is_checkbox_line,
    is_internal_toc_link,
    transform_line_block_prefix,
    trim_selection_past_structural_prefixes,
)
from utils.math_engine import (
    INLINE_MATH_RE,
    render_math_to_pixmap,
)
from utils.mermaid_engine import (
    render_mermaid_to_pixmap,
)
from utils.table import (
    TableRegion,
    append_table_column,
    create_empty_table_row,
    delete_table_column,
    delete_table_row,
    duplicate_table_column,
    find_next_cell_pos,
    find_prev_cell_pos,
    format_table_lines,
    get_table_cell_at_pos,
    get_table_cell_geometry,
    get_table_column_widths,
    get_table_scrollbar_geometry,
    insert_table_column,
    insert_table_row,
    is_empty_table_row,
    is_table_row,
    is_table_separator,
    move_table_column,
    render_table,
    split_table_cells,
    update_table_cell_line,
)


class NoteTitleEdit(QTextEdit):
    """Frameless auto-wrapping note title input with QLineEdit-compatible API."""

    down_pressed = pyqtSignal()
    enter_pressed = pyqtSignal()
    textEdited = pyqtSignal(str)
    editingFinished = pyqtSignal()
    height_changed = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("NoteTitleEdit")
        self.setAcceptRichText(False)
        self.setPlaceholderText("Untitled")
        self.setWordWrapMode(QTextOption.WrapMode.WordWrap)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(0.0)

        self._programmatic_change: bool = False
        self._last_emitted_h: int = 0

        title_font = QFont("Cantarell")
        title_font.setPixelSize(26)
        title_font.setWeight(QFont.Weight.Bold)
        self.setFont(title_font)
        self.document().setDefaultFont(title_font)
        pal = get_active_palette()
        self.setStyleSheet(f"""
            QTextEdit#NoteTitleEdit {{
                background-color: transparent;
                border: none;
                color: #ffffff;
                font-size: 26px;
                font-weight: 700;
                padding: 8px 4px 4px 4px;
                selection-background-color: {pal.accent};
            }}
            QTextEdit#NoteTitleEdit:focus {{
                border: none;
                background-color: transparent;
            }}
            QTextEdit#NoteTitleEdit:disabled {{
                color: #555555;
            }}
        """)
        self.textChanged.connect(self._on_internal_text_changed)

    def text(self) -> str:
        """Return single-line title string."""
        return self.toPlainText().replace("\r\n", " ").replace("\n", " ")

    def setText(self, text: str) -> None:
        """Programmatically set title text without emitting textEdited."""
        clean = str(text or "").replace("\r\n", " ").replace("\n", " ")
        self._programmatic_change = True
        try:
            self.setPlainText(clean)
        finally:
            self._programmatic_change = False
        self._sync_height()

    def setCursorPosition(self, pos: int) -> None:
        """Place caret at character offset `pos`."""
        cur = self.textCursor()
        clamped = max(0, min(int(pos), len(self.toPlainText())))
        cur.setPosition(clamped)
        self.setTextCursor(cur)

    def insertFromMimeData(self, source) -> None:
        """Strip newlines on paste so title wraps visually as one paragraph."""
        if source and source.hasText():
            clean = source.text().replace("\r\n", " ").replace("\n", " ")
            self.insertPlainText(clean)
            return
        super().insertFromMimeData(source)

    def sizeHint(self) -> QSize:
        """Compute wrapped height from document layout plus vertical padding."""
        avail_w = max(80.0, float(self.width() - 8)) if self.width() > 20 else 600.0
        self.document().setTextWidth(avail_w)
        doc_h = float(self.document().size().height())
        if doc_h <= 1.0:
            doc_h = float(self.fontMetrics().height())
        total_h = max(44, int(round(doc_h + 12.0)))
        return QSize(max(120, self.width()), total_h)

    def _sync_height(self) -> None:
        new_h = self.sizeHint().height()
        if new_h != self._last_emitted_h:
            self._last_emitted_h = new_h
            self.updateGeometry()
            self.height_changed.emit()

    def _on_internal_text_changed(self) -> None:
        self._sync_height()
        if not self._programmatic_change:
            self.textEdited.emit(self.text())

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_height()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.editingFinished.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        mods = event.modifiers()
        if bool(mods & Qt.KeyboardModifier.ControlModifier) and not bool(mods & Qt.KeyboardModifier.AltModifier):
            if event.key() in (
                Qt.Key.Key_Comma,
                Qt.Key.Key_Plus,
                Qt.Key.Key_Equal,
                Qt.Key.Key_Minus,
                Qt.Key.Key_Underscore,
                Qt.Key.Key_0,
            ):
                event.ignore()
                return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.editingFinished.emit()
            self.enter_pressed.emit()
            event.accept()
            return
        elif event.key() == Qt.Key.Key_Down:
            cur = self.textCursor()
            if not cur.movePosition(QTextCursor.MoveOperation.Down):
                self.down_pressed.emit()
                event.accept()
                return
        super().keyPressEvent(event)


class MarkdownEditor(QTextEdit):
    """Pure plain-text Markdown editor with cursor-aware Obsidian Live Preview."""

    up_at_top_requested = pyqtSignal()
    find_requested = pyqtSignal(bool)  # is_replace_mode
    find_close_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    zoom_in_requested = pyqtSignal()
    zoom_out_requested = pyqtSignal()
    zoom_reset_requested = pyqtSignal()
    zoom_changed = pyqtSignal(int)
    word_wrap_toggled = pyqtSignal(bool)
    view_mode_changed = pyqtSignal(str)
    focus_received = pyqtSignal()
    pin_active_note_requested = pyqtSignal()
    image_pasted = pyqtSignal()
    external_files_dropped = pyqtSignal(list)  # Emits List[Path]
    folder_breadcrumb_clicked = pyqtSignal(Path)
    note_loaded = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("MarkdownEditor")
        self._body_placeholder: str = "Type text or / for commands"
        self.setAcceptRichText(False)
        self._tab_size: int = 2
        self._horizontal_padding: int = 36
        self._readable_line_length: bool = True
        self._max_readable_width: int = 760
        self._last_applied_style_sig: Optional[Tuple[int, int, str]] = None
        self._font_size_pt: int = 12
        self._font_family: str = "Cantarell"

        # Guarantee strict Left-to-Right layout and clean word wrapping
        self.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        opt = self.document().defaultTextOption()
        opt.setTextDirection(Qt.LayoutDirection.LeftToRight)
        opt.setAlignment(Qt.AlignmentFlag.AlignLeft)
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDefaultTextOption(opt)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # Set base editor font in Python so QSyntaxHighlighter can freely scale headings
        base_font = QFont("Cantarell", 16)
        base_font.setPointSize(16)
        self.setFont(base_font)
        self.document().setDefaultFont(base_font)

        # Apply comfortable 120% proportional line height across documents
        cur = self.textCursor()
        bf = cur.blockFormat()
        bf.setLineHeight(120.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
        cur.setBlockFormat(bf)
        self.setTextCursor(cur)

        # Decouple plain-text Undo/Redo from Qt layout mutations (_update_block_margins)
        self.document().setUndoRedoEnabled(False)
        self.undo_manager = PlainTextUndoManager()
        self._applying_undo_redo: bool = False
        self._resetting_text: bool = False
        self._update_bottom_overscroll_margin()
        self._cleaning_empty_tag: bool = False
        self._pending_text_mutation: bool = False
        self._pending_changes: List[Tuple[int, int, str]] = []
        self._dirty_margin_blocks: Optional[Set[int]] = None
        self._needs_bulk_line_height: bool = False
        self._last_block_count: int = 1

        # Attach cursor-aware Obsidian syntax highlighter
        self.highlighter = MarkdownHighlighter(self.document())
        self.cursorPositionChanged.connect(self._on_cursor_position_changed)
        self.document().contentsChange.connect(self._on_document_contents_change)
        self.document().contentsChanged.connect(self._on_contents_changed)
        self._rendered_block_rects: list[tuple[int, int, QRectF]] = []

        # Horizontal scrolling & interaction states for tables and code blocks
        self._table_scroll_x: dict[int, float] = {}
        self._code_scroll_x: dict[int, float] = {}
        self._scrollbar_drag: Optional[tuple[str, int, float, float, float, float, float]] = None
        self._hovered_copy_btn: Optional[int] = None
        self._hovered_edit_btn: Optional[int] = None
        self._copied_code_block: Optional[int] = None
        self._copied_timer = QTimer(self)
        self._copied_timer.setSingleShot(True)
        self._copied_timer.setInterval(2000)
        self._copied_timer.timeout.connect(self._reset_copied_state)

        # Live markdown rendering toggles
        self.render_latex: bool = True
        self.render_mermaid: bool = True
        self.smart_list: bool = True
        self.code_line_numbers: bool = False
        self._note_dir: Optional[Path] = None
        self._vault_root: Optional[Path] = None

        # Enable mouse and touch tracking
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)
        self.viewport().setAttribute(Qt.WidgetAttribute.WA_AcceptTouchEvents, True)

        # Touchscreen gesture tracking & kinetic momentum
        self._touch_tracker = TouchScrollTracker()
        self._last_tap_time: float = 0.0
        self._last_tap_pos: QPointF = QPointF()

        self._kinetic_timer = QTimer(self)
        self._kinetic_timer.setInterval(16)  # ~60 FPS
        self._kinetic_timer.timeout.connect(self._on_kinetic_tick)
        self._kinetic_vx: float = 0.0
        self._kinetic_vy: float = 0.0
        self._kinetic_target: Optional[tuple[str, int, float]] = None

        # Debounced blockquote, list, and checkbox margin updates & atomic batch edit guard
        self._updating_margins: bool = False
        self._fixed_height_blocks: Set[int] = set()
        self._last_viewport_width: int = 0
        self._margin_timer = QTimer(self)
        self._margin_timer.setSingleShot(True)
        self._margin_timer.setInterval(50)
        self._margin_timer.timeout.connect(self._update_block_margins)

        # Debounced region rescan timer used for large documents (>400 blocks)
        self._region_timer = QTimer(self)
        self._region_timer.setSingleShot(True)
        self._region_timer.setInterval(150)
        self._region_timer.timeout.connect(self._flush_deferred_regions)

        # Slash command palette (Notion-style block creation)
        self.slash_palette = SlashCommandPalette(self)
        self.slash_palette.command_selected.connect(self._on_slash_command_selected)
        self._slash_start_pos: Optional[int] = None

        # Dynamic date card interaction state
        self._date_card_rects: dict[int, tuple[QRectF, date]] = {}
        self._hovered_date_block: Optional[int] = None

        # YouTube video card interaction state
        self._video_card_rects: dict[int, tuple[QRectF, VideoRegion]] = {}
        self._hovered_video_block: Optional[int] = None
        self._hovered_video_play: Optional[int] = None
        YouTubeCacheManager.instance().thumbnail_ready.connect(self._on_youtube_thumbnail_ready)

        # Markdown image preview interaction state & lightbox overlay
        self._image_card_rects: dict[int, tuple[QRectF, ImageRegion]] = {}
        self._hovered_image_block: Optional[int] = None
        self._image_edit_btn_rects: Dict[int, QRectF] = {}
        self._image_resize_drag: Optional[tuple[int, float, float, float]] = None  # (block, start_x, start_w, live_w)
        self._image_lightbox: Optional[ImageLightboxOverlay] = None
        RemoteImageCacheManager.instance().image_ready.connect(self._on_remote_image_ready)

        # Editor display mode ("live", "source", "read") and inline table cell editor
        self.view_mode: str = "live"
        self._table_cell_editor: Optional[QLineEdit] = None
        self._active_table_cell: Optional[tuple[int, int, int, int, int, str]] = None  # (tr_start, row_idx, blk_num, col_idx, total_cols, orig_text)
        self._committing_table_cell: bool = False
        self._hovered_table_block: Optional[int] = None
        self._hovered_table_action: Optional[tuple[int, str]] = None
        self._hovered_table_edges: dict[int, set[str]] = {}
        self._table_action_rects: dict[tuple[int, str], QRectF] = {}
        self._hovered_table_col: Optional[tuple[int, int]] = None  # (tr_start, col_idx)
        self._table_col_handle_rect: Optional[QRectF] = None
        self._table_col_drag: Optional[tuple[int, int, int, float]] = None  # (tr_start, src_col, target_col, start_x)
        self._hovered_math_block: Optional[int] = None
        self._math_edit_btn_rects: dict[int, QRectF] = {}
        self._code_block_editor: Optional[QPlainTextEdit] = None
        self._active_code_block: Optional[tuple[int, int, str]] = None  # (cr_start, cr_end, orig_code)
        self._committing_code_block: bool = False

        # Floating text format bubble toolbar (Notion-style inline formatting)
        self.format_toolbar = SelectionFormatToolbar(self)
        self.format_toolbar.format_requested.connect(self._apply_text_format)
        self.format_toolbar.text_color_requested.connect(self._apply_text_color)
        self.format_toolbar.highlight_color_requested.connect(self._apply_highlight_color)
        self.selectionChanged.connect(self._on_selection_changed)

        # In-note search & replace state
        self._search_matches: list[tuple[int, int]] = []
        self._current_search_idx: int = -1
        self._search_query: str = ""
        self._search_case: bool = False
        self._search_word: bool = False

        # UI Scaling factor (1.0 = default 100%)
        self.ui_scale: float = 1.0

        # Transient auto-hiding scrollbars (vertical & horizontal)
        self._transient_scrollbar = TransientScrollBarController(self.verticalScrollBar(), parent=self)
        self._transient_h_scrollbar = TransientScrollBarController(self.horizontalScrollBar(), parent=self)
        self.horizontalScrollBar().valueChanged.connect(self._on_horizontal_scroll_changed)

        # Scrolling title widget, VS Code-style sticky heading overlay, and scroll-to-top button
        self._title_widget: Optional[QWidget] = None
        self._cached_headings: List[HeadingEntry] = []
        self._headings_dirty: bool = True
        self._scroll_anim: Optional[QVariantAnimation] = None
        self.sticky_scroll = StickyScrollOverlay(parent=self.viewport())
        self.sticky_scroll.heading_clicked.connect(self._jump_to_sticky_heading)
        self.scroll_to_top_btn = ScrollToTopButton(parent=self)
        self.scroll_to_top_btn.clicked.connect(self.scroll_to_top)
        self.scroll_to_bottom_btn = ScrollToBottomButton(parent=self)
        self.scroll_to_bottom_btn.clicked.connect(self.scroll_to_bottom)
        self.verticalScrollBar().valueChanged.connect(self._on_vertical_scroll_changed)

    def _on_youtube_thumbnail_ready(self, video_id: str) -> None:
        """Trigger viewport repaint when background YouTube thumbnail/metadata finishes loading."""
        self.viewport().update()

    def _on_remote_image_ready(self, url: str) -> None:
        """Trigger viewport repaint when an online image finishes downloading."""
        self.viewport().update()

    def set_ui_scale(self, scale: float) -> None:
        """Set UI scale factor and refresh highlighter and viewport when scale changes."""
        new_scale = float(scale)
        if abs(new_scale - getattr(self, "ui_scale", 1.0)) < 1e-6:
            return
        self.ui_scale = new_scale
        if hasattr(self, "highlighter"):
            self.highlighter.ui_scale = new_scale
        self._schedule_margin_update(full=True)
        self.reset_horizontal_scroll()
        self.viewport().update()

    def _compute_effective_horizontal_padding(self) -> int:
        """Return left/right CSS padding, centering content at max readable width when enabled."""
        base_pad = getattr(self, "_horizontal_padding", 36)
        if not getattr(self, "_readable_line_length", True):
            return base_pad
        scale = getattr(self, "ui_scale", 1.0) or 1.0
        max_w = int(round(getattr(self, "_max_readable_width", 760) * scale))
        w = self.width()
        if w <= 0:
            return base_pad
        return max(base_pad, (w - max_w) // 2)

    def _refresh_editor_style(self, force: bool = False) -> None:
        """Ensure stylesheet preserves dynamic font size/family and centers viewport via margins."""
        pt_size = getattr(self, "_font_size_pt", 12)
        h_pad = self._compute_effective_horizontal_padding()
        fam = getattr(self, "_font_family", "")
        sig = (pt_size, h_pad, fam)
        if not force and sig == getattr(self, "_last_applied_style_sig", None):
            return
        self._last_applied_style_sig = sig
        fam_rule = f'font-family: "{fam}";' if fam and fam != "System" else ""
        self.setStyleSheet(f"""
            QTextEdit#MarkdownEditor {{
                font-size: {pt_size}pt;
                {fam_rule}
                padding: 0px;
            }}
        """)
        self.setViewportMargins(h_pad, 22, h_pad, 0)
        self._sync_document_text_width()

    def _sync_document_text_width(self) -> None:
        """Keep document wrap width strictly synchronized with viewport width in WidgetWidth mode."""
        if self.lineWrapMode() == QTextEdit.LineWrapMode.WidgetWidth:
            vp_w = self.viewport().width()
            if vp_w > 0:
                doc = self.document()
                if abs(doc.textWidth() - float(vp_w)) > 0.5:
                    doc.setTextWidth(float(vp_w))

    def set_font_size(self, size_pt: int) -> None:
        """Set the editor base font size in points and update stylesheet."""
        self._font_size_pt = max(8, min(40, size_pt))
        font = self.font()
        font.setPointSize(self._font_size_pt)
        if hasattr(self, "_font_family") and self._font_family and self._font_family != "System":
            font.setFamily(self._font_family)
        self.setFont(font)
        self.document().setDefaultFont(font)
        metrics = self.fontMetrics()
        self.setTabStopDistance(float(metrics.horizontalAdvance(' ') * getattr(self, "_tab_size", 2)))
        self._refresh_editor_style()
        self._schedule_margin_update(full=True)
        self.reset_horizontal_scroll()
        self.viewport().update()

    def zoom_in(self, step: int = 1) -> None:
        """Increase editor font point size within comfortable bounds (min 8, max 40)."""
        cur_size = getattr(self, "_font_size_pt", 12)
        new_size = min(40, cur_size + step)
        if new_size != cur_size:
            self.set_font_size(new_size)
            self.zoom_changed.emit(new_size)

    def zoom_out(self, step: int = 1) -> None:
        """Decrease editor font point size within comfortable bounds (min 8, max 40)."""
        cur_size = getattr(self, "_font_size_pt", 12)
        new_size = max(8, cur_size - step)
        if new_size != cur_size:
            self.set_font_size(new_size)
            self.zoom_changed.emit(new_size)

    def zoom_reset(self, default_size: int = 12) -> None:
        """Reset editor font size to standard default (12px)."""
        self.set_font_size(default_size)
        self.zoom_changed.emit(default_size)

    def toggle_word_wrap(self) -> bool:
        """Toggle soft line wrapping between WidgetWidth and NoWrap."""
        is_wrapped = (self.lineWrapMode() == QTextEdit.LineWrapMode.WidgetWidth)
        new_wrapped = not is_wrapped
        self.setLineWrapMode(
            QTextEdit.LineWrapMode.WidgetWidth if new_wrapped else QTextEdit.LineWrapMode.NoWrap
        )
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if new_wrapped
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        if new_wrapped:
            self._sync_document_text_width()
            self.reset_horizontal_scroll()
            if hasattr(self, "_transient_h_scrollbar"):
                self._transient_h_scrollbar.hide_immediately()
        self.word_wrap_toggled.emit(new_wrapped)
        return new_wrapped

    def focusOutEvent(self, event) -> None:
        if self.slash_palette.isVisible() and not self.slash_palette.hasFocus():
            self._dismiss_slash_palette(clear_session=True)
        if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible() and not self.format_toolbar.hasFocus():
            self.format_toolbar.hide()
        super().focusOutEvent(event)

    def _on_selection_changed(self) -> None:
        """Show or hide the floating format toolbar based on current text selection."""
        if self.isReadOnly() or getattr(self, "view_mode", "live") == "read":
            if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
                self.format_toolbar.hide()
            return

        cursor = self.textCursor()
        if not cursor.hasSelection() or not cursor.selectedText().strip():
            if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
                self.format_toolbar.hide()
            return

        if self.slash_palette.isVisible():
            return

        self._show_format_toolbar()

    def _show_format_toolbar(self) -> None:
        """Compute the bounding rectangle of selected text and anchor the toolbar above it."""
        if self.isReadOnly() or getattr(self, "view_mode", "live") == "read":
            return
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return

        start_c = QTextCursor(cursor)
        start_c.setPosition(cursor.selectionStart())
        end_c = QTextCursor(cursor)
        end_c.setPosition(cursor.selectionEnd())

        r_start = self.cursorRect(start_c)
        r_end = self.cursorRect(end_c)

        sel_left = min(r_start.left(), r_end.left())
        sel_right = max(r_start.right(), r_end.right())
        sel_top = min(r_start.top(), r_end.top())
        sel_bottom = max(r_start.bottom(), r_end.bottom())

        sel_rect = QRect(sel_left, sel_top, max(24, sel_right - sel_left), max(16, sel_bottom - sel_top))
        global_top_left = self.viewport().mapToGlobal(sel_rect.topLeft())
        global_rect = QRect(global_top_left.x(), global_top_left.y(), sel_rect.width(), sel_rect.height())

        self.format_toolbar.show_above_rect(global_rect)

    def _apply_text_format(self, format_type: str) -> None:
        """Apply or toggle inline/block markdown formatting on selection or cursor position."""
        if self.isReadOnly() or getattr(self, "view_mode", "live") == "read":
            return
        cursor = self.textCursor()

        # 0. Heading formatting (h1..h6 or paragraph to clear)
        if format_type in ("h1", "h2", "h3", "h4", "h5", "h6", "paragraph"):
            level = 0 if format_type == "paragraph" else int(format_type[1])
            self._apply_block_heading(level)
            if self.textCursor().hasSelection():
                self._show_format_toolbar()
            return

        # 1. Block-level list and checkbox formatting
        if format_type in ("bullet", "number", "todo", "checkbox"):
            has_orig_sel = cursor.hasSelection()
            start = cursor.selectionStart() if has_orig_sel else cursor.position()
            end = cursor.selectionEnd() if has_orig_sel else cursor.position()

            cursor.beginEditBlock()
            b_start = self.document().findBlock(start)
            b_end = self.document().findBlock(end)
            if b_end.position() == end and b_end.blockNumber() > b_start.blockNumber():
                b_end = b_end.previous()

            blocks = []
            curr = b_start
            while curr.isValid() and curr.blockNumber() <= b_end.blockNumber():
                blocks.append(curr)
                if curr == b_end:
                    break
                curr = curr.next()

            non_empty_blocks = [b for b in blocks if b.text().strip()]
            if format_type in ("todo", "checkbox"):
                all_formatted = bool(non_empty_blocks) and all(
                    re.match(r"^\s*[-*+]\s*\[[ xX]?\]\s*", b.text()) for b in non_empty_blocks
                )
            elif format_type == "bullet":
                all_formatted = bool(non_empty_blocks) and all(
                    re.match(r"^\s*[-*+]\s+(?!\[[ xX]?\])", b.text()) for b in non_empty_blocks
                )
            else:
                all_formatted = bool(non_empty_blocks) and all(
                    re.match(r"^\s*\d+\.\s+", b.text()) for b in non_empty_blocks
                )

            for b in reversed(blocks):
                b_text = b.text()
                if not b_text.strip():
                    continue
                indent = b_text[: len(b_text) - len(b_text.lstrip())]
                content = b_text[len(indent) :]
                content_clean = re.sub(
                    r"^(\s*[-*+]\s*\[[ xX]?\]\s*|\s*[-*+]\s*|\s*\d+\.\s*)", "", content
                )

                if all_formatted:
                    new_line = indent + content_clean
                else:
                    if format_type in ("todo", "checkbox"):
                        new_line = indent + "- [ ] " + content_clean
                    elif format_type == "bullet":
                        new_line = indent + "- " + content_clean
                    else:
                        fwd_idx = non_empty_blocks.index(b) + 1
                        new_line = indent + f"{fwd_idx}. " + content_clean

                c = QTextCursor(b)
                c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                c.insertText(new_line)

            if has_orig_sel:
                sel_cursor = QTextCursor(self.document())
                sel_cursor.setPosition(b_start.position())
                sel_cursor.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(sel_cursor)
            else:
                new_c = QTextCursor(b_start)
                new_c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                self.setTextCursor(new_c)

            cursor.endEditBlock()
            self.viewport().update()
            if has_orig_sel:
                self._show_format_toolbar()
            elif hasattr(self, "format_toolbar"):
                self.format_toolbar.hide()
            return

        # 2. Link formatting
        if format_type == "link":
            if not cursor.hasSelection():
                cursor.select(QTextCursor.SelectionType.WordUnderCursor)
                sel_t = cursor.selectedText().strip()
                if sel_t and re.search(r"\w", sel_t):
                    self.setTextCursor(cursor)
                else:
                    cursor = self.textCursor()

            has_sel = self.textCursor().hasSelection()
            text = self.textCursor().selectedText() if has_sel else ""
            start = self.textCursor().selectionStart() if has_sel else self.textCursor().position()
            end = self.textCursor().selectionEnd() if has_sel else self.textCursor().position()

            struct_match = re.match(
                r"^(\s*(?:>+\s*)*(?:[-*+]\s*\[[ xX]?\]\s*|[-*+]\s+|\d+\.\s+|#{1,6}\s+))(.*)$",
                text,
            )
            lead_prefix = struct_match.group(1) if struct_match else ""
            core_text = struct_match.group(2) if struct_match else text

            existing_match = re.match(r"^\[(.*?)\]\((.*?)\)$", core_text.strip())
            if existing_match:
                init_text = existing_match.group(1)
                init_url = existing_match.group(2)
            else:
                init_text = core_text
                init_url = ""
                cb = QApplication.clipboard().text().strip()
                if cb.startswith(("http://", "https://", "mailto:")) and "\n" not in cb:
                    init_url = cb

            if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
                self.format_toolbar.hide()

            link_text, link_url, accepted = ModernLinkDialog.get_link_data(
                self, initial_text=init_text, initial_url=init_url
            )
            if not accepted:
                return

            if not link_text and not link_url:
                return

            if not link_text:
                link_text = link_url

            if link_url:
                if not link_url.startswith(("http://", "https://", "mailto:", "file:", "#", "/", "./", "../")):
                    link_url = "https://" + link_url
                formatted = f"{lead_prefix}[{link_text}]({link_url})"
            else:
                formatted = f"{lead_prefix}{link_text}"

            cur = self.textCursor()
            cur.beginEditBlock()
            cur.insertText(formatted)
            new_cursor = self.textCursor()
            new_cursor.setPosition(start)
            new_cursor.setPosition(start + len(formatted), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(new_cursor)
            cur.endEditBlock()
            self.viewport().update()
            if self.textCursor().hasSelection():
                self._show_format_toolbar()
            return

        # 3. Inline formatting (bold, italic, strike, underline, code)
        if format_type == "bold":
            prefix, suffix = "**", "**"
        elif format_type == "italic":
            prefix, suffix = "*", "*"
        elif format_type == "strike":
            prefix, suffix = "~~", "~~"
        elif format_type == "underline":
            prefix, suffix = "<u>", "</u>"
        elif format_type == "code":
            prefix, suffix = "`", "`"
        else:
            return

        p_len = len(prefix)
        s_len = len(suffix)

        if not cursor.hasSelection():
            pos = cursor.position()
            doc_text = self.document().toPlainText()

            # 1. Check if cursor is already inside empty delimiter pair (e.g. **|**) -> delete it
            if pos >= p_len and pos + s_len <= len(doc_text):
                if doc_text[pos - p_len : pos] == prefix and doc_text[pos : pos + s_len] == suffix:
                    cursor.beginEditBlock()
                    del_c = QTextCursor(self.document())
                    del_c.setPosition(pos - p_len)
                    del_c.setPosition(pos + s_len, QTextCursor.MoveMode.KeepAnchor)
                    del_c.removeSelectedText()
                    cursor.endEditBlock()
                    self.viewport().update()
                    return

            # 2. Check if cursor is adjacent to any non-whitespace character (next to a word, bracket, or punctuation)
            ch_prev = doc_text[pos - 1] if pos > 0 else ""
            ch_next = doc_text[pos] if pos < len(doc_text) else ""
            if (ch_prev and not ch_prev.isspace()) or (ch_next and not ch_next.isspace()):
                # Caret is next to or touching a word without explicit selection -> do nothing
                return

            # 3. The place is empty (blank line, whitespace, or empty task line) -> insert delimiter pair and place caret inside
            c = self.textCursor()
            c.beginEditBlock()
            c.insertText(prefix + suffix)
            c.movePosition(QTextCursor.MoveOperation.Left, QTextCursor.MoveMode.MoveAnchor, s_len)
            self.setTextCursor(c)
            c.endEditBlock()
            self.viewport().update()
            return

        cursor = self.textCursor()
        start = cursor.selectionStart()
        end = cursor.selectionEnd()
        doc_text = self.document().toPlainText()
        trimmed = trim_selection_past_structural_prefixes(doc_text, start, end)
        if trimmed is None:
            return
        new_start, new_end = trimmed
        while new_end > new_start and doc_text[new_end - 1] in (" ", "\t", "\n", "\r"):
            new_end -= 1
        if new_end <= new_start:
            return
        if (new_start, new_end) != (start, end):
            start, end = new_start, new_end
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)

        text = cursor.selectedText()
        if not text:
            return

        cursor.beginEditBlock()

        # Intelligently protect structural prefixes (- [ ] , - [x] , - , 1. , > , # )
        struct_match = re.match(
            r"^(\s*(?:>+[ \t]*)+(?:[-*+]\s*\[[ xX]?\][ \t]*|[-*+][ \t]+|\d+[\.\)][ \t]+|#{1,6}[ \t]+)?|\s*(?:[-*+]\s*\[[ xX]?\][ \t]*|[-*+][ \t]+|\d+[\.\)][ \t]+|#{1,6}[ \t]+))(.*)$",
            text,
        )
        lead_prefix = struct_match.group(1) if struct_match else ""
        core_text = struct_match.group(2) if struct_match else text

        # 1. Check if core_text itself is already wrapped in prefix/suffix
        if core_text.startswith(prefix) and core_text.endswith(suffix) and len(core_text) >= p_len + s_len:
            unwrapped = core_text[p_len:-s_len]
            formatted = f"{lead_prefix}{unwrapped}"
            cursor.insertText(formatted)
            new_cursor = self.textCursor()
            new_cursor.setPosition(start)
            new_cursor.setPosition(start + len(formatted), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(new_cursor)
        else:
            # 2. Check if surrounding characters in document are already prefix/suffix
            doc_text = self.document().toPlainText()
            has_surrounding = False
            core_start = start + len(lead_prefix)
            core_end = end
            if core_start >= p_len and core_end + s_len <= len(doc_text):
                if doc_text[core_start - p_len : core_start] == prefix and doc_text[core_end : core_end + s_len] == suffix:
                    has_surrounding = True

            if has_surrounding:
                del_cursor = QTextCursor(self.document())
                del_cursor.setPosition(core_end)
                del_cursor.setPosition(core_end + s_len, QTextCursor.MoveMode.KeepAnchor)
                del_cursor.removeSelectedText()
                del_cursor.setPosition(core_start - p_len)
                del_cursor.setPosition(core_start, QTextCursor.MoveMode.KeepAnchor)
                del_cursor.removeSelectedText()

                new_cursor = self.textCursor()
                new_cursor.setPosition(core_start - p_len)
                new_cursor.setPosition(core_end - p_len, QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(new_cursor)
            else:
                formatted = f"{lead_prefix}{prefix}{core_text}{suffix}"
                cursor.insertText(formatted)
                new_cursor = self.textCursor()
                new_cursor.setPosition(start)
                new_cursor.setPosition(start + len(formatted), QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(new_cursor)

        cursor.endEditBlock()
        self.viewport().update()
        if self.textCursor().hasSelection():
            self._show_format_toolbar()

    def _apply_inline_color_markup(self, color: str, tag_name: str, formatter) -> None:
        """Apply, change, or remove inline color/highlight markup while preserving scroll position."""
        if self.isReadOnly() or getattr(self, "view_mode", "live") == "read":
            return
        cursor = self.textCursor()
        if not cursor.hasSelection():
            return

        saved_scroll = self.verticalScrollBar().value()
        orig_start = cursor.selectionStart()
        orig_end = cursor.selectionEnd()

        doc_text = self.document().toPlainText()
        trimmed = trim_selection_past_structural_prefixes(doc_text, orig_start, orig_end)
        if trimmed is None:
            return
        start, end = trimmed
        while end > start and doc_text[end - 1] in (" ", "\t", "\n", "\r"):
            end -= 1
        if end <= start:
            return

        new_start, new_end = expand_selection_to_color_tags(doc_text, start, end, tag_name)
        if (new_start, new_end) != (orig_start, orig_end):
            cursor.setPosition(new_start)
            cursor.setPosition(new_end, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cursor)
            start = new_start

        text = self.textCursor().selectedText()
        if not text:
            return

        formatted = formatter(text, color)

        cursor.beginEditBlock()
        cursor.insertText(formatted)
        cursor.endEditBlock()

        new_cursor = self.textCursor()
        new_cursor.setPosition(start)
        new_cursor.setPosition(start + len(formatted), QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(new_cursor)

        self.verticalScrollBar().setValue(saved_scroll)
        QTimer.singleShot(0, lambda s=saved_scroll: self.verticalScrollBar().setValue(s))
        self.viewport().update()
        if self.textCursor().hasSelection():
            self._show_format_toolbar()

    def _apply_text_color(self, color: str) -> None:
        """Apply, change, or remove inline text color across single or multi-line selections."""
        self._apply_inline_color_markup(color, "span", apply_text_color_to_markdown)

    def _apply_highlight_color(self, color: str) -> None:
        """Apply, change, or remove inline background highlight across single or multi-line selections."""
        self._apply_inline_color_markup(color, "mark", apply_highlight_color_to_markdown)

    def _apply_block_heading(self, level: int) -> None:
        """Apply or toggle markdown heading level (1 to 6, or 0 to clear) on current block or selection."""
        if self.isReadOnly() or getattr(self, "view_mode", "live") == "read":
            return
        clear_heading = level <= 0
        level = max(1, min(6, level)) if not clear_heading else 0
        target_prefix = "" if clear_heading else ("#" * level + " ")

        cursor = self.textCursor()
        has_sel = cursor.hasSelection()
        start = cursor.selectionStart() if has_sel else cursor.position()
        end = cursor.selectionEnd() if has_sel else cursor.position()

        b_start = self.document().findBlock(start)
        b_end = self.document().findBlock(end)
        if b_end.position() == end and b_end.blockNumber() > b_start.blockNumber():
            b_end = b_end.previous()

        blocks = []
        curr = b_start
        while curr.isValid() and curr.blockNumber() <= b_end.blockNumber():
            blocks.append(curr)
            if curr == b_end:
                break
            curr = curr.next()

        non_empty = [b for b in blocks if b.text().strip()]
        all_match_target = (not clear_heading) and bool(non_empty) and all(
            re.match(r"^\s*" + re.escape(target_prefix), b.text()) for b in non_empty
        )

        cursor.beginEditBlock()
        for b in reversed(blocks):
            b_text = b.text()
            if not b_text.strip():
                continue
            indent = b_text[: len(b_text) - len(b_text.lstrip())]
            content = b_text[len(indent) :]
            cleaned = re.sub(r"^(#{1,6}\s+|[-*+]\s*(\[[ xX]?\])?\s*|\d+\.\s*)", "", content)

            if clear_heading or all_match_target:
                new_line = indent + cleaned
            else:
                new_line = indent + target_prefix + cleaned

            c = QTextCursor(b)
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(new_line)

        if has_sel:
            sel_cursor = QTextCursor(self.document())
            sel_cursor.setPosition(b_start.position())
            sel_cursor.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(sel_cursor)
        else:
            new_c = QTextCursor(b_start)
            new_c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self.setTextCursor(new_c)

        cursor.endEditBlock()
        self.viewport().update()

    def _apply_blockquote(self) -> None:
        """Toggle blockquote (>) on current block or selection."""
        cursor = self.textCursor()
        has_sel = cursor.hasSelection()
        start = cursor.selectionStart() if has_sel else cursor.position()
        end = cursor.selectionEnd() if has_sel else cursor.position()

        b_start = self.document().findBlock(start)
        b_end = self.document().findBlock(end)
        if b_end.position() == end and b_end.blockNumber() > b_start.blockNumber():
            b_end = b_end.previous()

        blocks = []
        curr = b_start
        while curr.isValid() and curr.blockNumber() <= b_end.blockNumber():
            blocks.append(curr)
            if curr == b_end:
                break
            curr = curr.next()

        non_empty = [b for b in blocks if b.text().strip()]
        all_quoted = bool(non_empty) and all(
            re.match(r"^\s*>\s*", b.text()) for b in non_empty
        )

        cursor.beginEditBlock()
        for b in reversed(blocks):
            b_text = b.text()
            if not b_text.strip():
                continue
            indent = b_text[: len(b_text) - len(b_text.lstrip())]
            content = b_text[len(indent) :]

            if all_quoted:
                cleaned = re.sub(r"^>\s?", "", content)
                new_line = indent + cleaned
            else:
                new_line = indent + "> " + content

            c = QTextCursor(b)
            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            c.insertText(new_line)

        if has_sel:
            sel_cursor = QTextCursor(self.document())
            sel_cursor.setPosition(b_start.position())
            sel_cursor.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(sel_cursor)
        else:
            new_c = QTextCursor(b_start)
            new_c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self.setTextCursor(new_c)

        cursor.endEditBlock()
        self.viewport().update()

    def _apply_code_block(self) -> None:
        """Insert or wrap selection in a fenced code block."""
        cursor = self.textCursor()
        cursor.beginEditBlock()
        if cursor.hasSelection():
            sel_text = cursor.selectedText().replace("\u2029", "\n")
            if sel_text.startswith("```") and sel_text.rstrip().endswith("```"):
                lines = sel_text.splitlines()
                if len(lines) >= 2:
                    unwrapped = "\n".join(lines[1:-1])
                    cursor.insertText(unwrapped)
                    cursor.endEditBlock()
                    self.viewport().update()
                    return
            formatted = f"```\n{sel_text}\n```"
            start = cursor.selectionStart()
            cursor.insertText(formatted)
            sel_c = self.textCursor()
            sel_c.setPosition(start)
            sel_c.setPosition(start + len(formatted), QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(sel_c)
        else:
            block = cursor.block()
            pos_in_b = cursor.positionInBlock()
            prefix_nl = "\n" if pos_in_b > 0 and block.text()[:pos_in_b].strip() else ""
            cursor.insertText(f"{prefix_nl}```\n\n```")
            cursor.movePosition(QTextCursor.MoveOperation.PreviousBlock)
            self.setTextCursor(cursor)
        cursor.endEditBlock()
        self.viewport().update()

    def _show_shortcuts_dialog(self) -> None:
        """Open the modern keyboard shortcuts reference cheatsheet modal."""
        from ui.shortcuts_dialog import ModernShortcutsDialog
        ModernShortcutsDialog.show_shortcuts(self.window())


    def find_matches(
        self, query: str, match_case: bool = False, whole_word: bool = False
    ) -> Tuple[int, int]:
        """Scan document for occurrences, highlight with ExtraSelection, and return (current_1_based, total)."""
        self._search_query = query
        self._search_case = match_case
        self._search_word = whole_word

        if not query:
            self.clear_search()
            return (0, 0)

        text = self.document().toPlainText()
        pattern = re.escape(query)
        if whole_word:
            pattern = r"\b" + pattern + r"\b"

        re_flags = 0 if match_case else re.IGNORECASE
        try:
            compiled = re.compile(pattern, re_flags)
        except re.error:
            self.clear_search()
            return (0, 0)

        matches = [(m.start(), m.end()) for m in compiled.finditer(text)]
        if not matches:
            self._search_matches = []
            self._current_search_idx = -1
            self.setExtraSelections([])
            self.viewport().update()
            return (0, 0)

        self._search_matches = matches

        # Select match nearest to current cursor position
        cursor_pos = self.textCursor().selectionStart()
        nearest_idx = 0
        for i, (start, end) in enumerate(matches):
            if start <= cursor_pos <= end or start >= cursor_pos:
                nearest_idx = i
                break

        self._current_search_idx = nearest_idx
        self._apply_search_highlights(scroll_to_active=True)
        return (self._current_search_idx + 1, len(matches))

    def find_next(self) -> Tuple[int, int]:
        """Jump to the next search occurrence and scroll it into view."""
        if not self._search_matches:
            return (0, 0)
        self._current_search_idx = (self._current_search_idx + 1) % len(self._search_matches)
        self._apply_search_highlights(scroll_to_active=True)
        return (self._current_search_idx + 1, len(self._search_matches))

    def find_prev(self) -> Tuple[int, int]:
        """Jump to the previous search occurrence and scroll it into view."""
        if not self._search_matches:
            return (0, 0)
        self._current_search_idx = (self._current_search_idx - 1) % len(self._search_matches)
        self._apply_search_highlights(scroll_to_active=True)
        return (self._current_search_idx + 1, len(self._search_matches))

    def replace_current(self, replacement: str) -> Tuple[int, int]:
        """Replace the active match and advance to the next match."""
        if not self._search_matches or self._current_search_idx < 0:
            return (0, 0)

        start, end = self._search_matches[self._current_search_idx]
        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        cursor.setPosition(start)
        cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
        cursor.insertText(replacement)
        cursor.endEditBlock()

        # Place cursor right after the newly inserted replacement
        new_c = self.textCursor()
        new_c.setPosition(start + len(replacement))
        self.setTextCursor(new_c)

        return self.find_matches(self._search_query, self._search_case, self._search_word)

    def replace_all(
        self, query: str, replacement: str, match_case: bool = False, whole_word: bool = False
    ) -> int:
        """Atomically replace all matches in the document in a single undo block."""
        if not query:
            return 0

        text = self.document().toPlainText()
        pattern = re.escape(query)
        if whole_word:
            pattern = r"\b" + pattern + r"\b"

        re_flags = 0 if match_case else re.IGNORECASE
        try:
            compiled = re.compile(pattern, re_flags)
        except re.error:
            return 0

        matches = [(m.start(), m.end()) for m in compiled.finditer(text)]
        if not matches:
            return 0

        cursor = QTextCursor(self.document())
        cursor.beginEditBlock()
        for start, end in reversed(matches):
            cursor.setPosition(start)
            cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            cursor.insertText(replacement)
        cursor.endEditBlock()

        self.clear_search()
        self.viewport().update()
        return len(matches)

    def clear_search(self) -> None:
        """Clear all search highlights, matches, and state."""
        self._search_matches = []
        self._current_search_idx = -1
        self._search_query = ""
        self.setExtraSelections([])
        self.viewport().update()

    def _apply_search_highlights(self, scroll_to_active: bool = True) -> None:
        """Apply visual highlights for all search matches via QTextEdit.ExtraSelection."""
        if not self._search_matches:
            self.setExtraSelections([])
            return

        selections = []
        doc = self.document()

        for i, (start, end) in enumerate(self._search_matches):
            sel = QTextEdit.ExtraSelection()
            c = QTextCursor(doc)
            c.setPosition(start)
            c.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
            sel.cursor = c

            if i == self._current_search_idx:
                pal = get_active_palette()
                sel.format.setBackground(QColor(pal.accent))
                sel.format.setForeground(QColor(pal.text_on_accent))
                if scroll_to_active:
                    self.setTextCursor(c)
                    self.ensureCursorVisible()
            else:
                sel.format.setBackground(QColor(235, 175, 40, 95))
                sel.format.setForeground(QColor("#ffffff"))

            selections.append(sel)

        self.setExtraSelections(selections)
        self.viewport().update()

    def _dismiss_slash_palette(self, *, clear_session: bool = True) -> None:
        """Hide the floating slash palette and optionally clear the active slash session."""
        if self.slash_palette.isVisible():
            self.slash_palette.hide()
        if clear_session:
            self._slash_start_pos = None

    def _show_slash_palette(self, query: str = "") -> None:
        """Position and display the floating slash palette directly beneath the cursor."""
        cursor_rect = self.cursorRect()
        global_pos = self.viewport().mapToGlobal(cursor_rect.bottomLeft())
        palette_w = self.slash_palette.width()
        palette_h = self.slash_palette.height()

        x = global_pos.x()
        y = global_pos.y() + 4

        # Keep on screen if near edges
        screen = self.screen()
        if screen:
            screen_geom = screen.availableGeometry()
            if y + palette_h > screen_geom.bottom():
                top_pos = self.viewport().mapToGlobal(cursor_rect.topLeft())
                y = top_pos.y() - palette_h - 4
            if x + palette_w > screen_geom.right():
                x = screen_geom.right() - palette_w - 8

        self.slash_palette.move(x, y)
        self.slash_palette.populate(query)
        self.slash_palette.show()
        self.slash_palette.raise_()

    def _sync_slash_palette_query(self) -> None:
        """Re-filter the active slash session and re-open the palette once matches appear."""
        if self._slash_start_pos is None:
            return
        cur_pos = self.textCursor().position()
        if cur_pos < self._slash_start_pos:
            self._dismiss_slash_palette(clear_session=True)
            return
        doc_text = self.document().toPlainText()
        slash_idx = self._slash_start_pos - 1
        if slash_idx < 0 or slash_idx >= len(doc_text) or doc_text[slash_idx] != "/":
            self._dismiss_slash_palette(clear_session=True)
            return
        query = doc_text[self._slash_start_pos:cur_pos]
        if "\n" in query or " " in query:
            self._dismiss_slash_palette(clear_session=True)
            return
        self.slash_palette.populate(query)
        if self.slash_palette.count() == 0:
            self._dismiss_slash_palette(clear_session=False)
        elif not self.slash_palette.isVisible():
            self._show_slash_palette(query=query)

    def _on_slash_command_selected(self, cmd: SlashCommand) -> None:
        """Replace the typed slash query with the selected Markdown block syntax."""
        self.slash_palette.hide()
        cursor = self.textCursor()
        block = cursor.block()
        b_text = block.text()

        # Determine the slash position
        slash_pos = self._slash_start_pos - 1 if self._slash_start_pos is not None else None
        if slash_pos is None or slash_pos < block.position() or slash_pos > cursor.position():
            b_offset = cursor.positionInBlock()
            last_slash = b_text.rfind("/", 0, b_offset)
            if last_slash != -1:
                slash_pos = block.position() + last_slash
            else:
                slash_pos = cursor.position()

        cursor.beginEditBlock()

        if cmd.id == "code":
            replace_cursor = QTextCursor(self.document())
            replace_cursor.setPosition(slash_pos)
            replace_cursor.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
            b_offset = slash_pos - block.position()
            prefix_nl = "\n" if b_offset > 0 and b_text[:b_offset].strip() else ""
            replace_cursor.insertText(f"{prefix_nl}```\n\n```")
            target_pos = slash_pos + len(prefix_nl) + 4
            c = QTextCursor(self.document())
            c.setPosition(target_pos)
            self.setTextCursor(c)
        elif cmd.id == "inline_code":
            replace_cursor = QTextCursor(self.document())
            replace_cursor.setPosition(slash_pos)
            replace_cursor.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
            replace_cursor.insertText("``")
            c = QTextCursor(self.document())
            c.setPosition(slash_pos + 1)
            self.setTextCursor(c)
        elif cmd.id == "divider":
            replace_cursor = QTextCursor(self.document())
            replace_cursor.setPosition(slash_pos)
            replace_cursor.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
            replace_cursor.insertText(cmd.prefix)
            self.setTextCursor(replace_cursor)
        elif cmd.id == "date":
            # Remove the typed slash query text
            replace_cursor = QTextCursor(self.document())
            replace_cursor.setPosition(slash_pos)
            replace_cursor.setPosition(cursor.position(), QTextCursor.MoveMode.KeepAnchor)
            replace_cursor.removeSelectedText()
            cursor.endEditBlock()
            self._slash_start_pos = None

            dlg = ModernDatePickerDialog(parent=self)
            if dlg.exec():
                chosen_date = dlg.selected_date
                date_str = chosen_date.isoformat()

                cur_block = self.textCursor().block()
                cur_text = cur_block.text().strip()

                ins_cursor = QTextCursor(self.document())
                if not cur_text:
                    # Current line is empty: replace with date badge and move to clean newline
                    ins_cursor.setPosition(cur_block.position())
                    ins_cursor.beginEditBlock()
                    ins_cursor.insertText(f"@date({date_str})\n")
                    ins_cursor.endEditBlock()
                    self.setTextCursor(ins_cursor)
                else:
                    # Current line has content: always insert date badge on clean newline below
                    ins_cursor.setPosition(cur_block.position() + cur_block.length() - 1)
                    ins_cursor.beginEditBlock()
                    ins_cursor.insertText(f"\n@date({date_str})\n")
                    ins_cursor.endEditBlock()
                    self.setTextCursor(ins_cursor)

            self.setFocus()
            self.ensureCursorVisible()
            self.viewport().update()
            return
        else:
            # Line-level formatting command (checkbox, bullet, number, h1, h2, h3, quote)
            # Transform current line to the requested block format regardless of previous format
            b_slash_offset = slash_pos - block.position()
            b_end_offset = cursor.positionInBlock()
            text_before = b_text[:b_slash_offset].rstrip()
            text_after = b_text[b_end_offset:]
            line_content = text_before + text_after

            new_line = transform_line_block_prefix(line_content, cmd.prefix)

            # Replace the entire block with the transformed line
            line_cursor = QTextCursor(block)
            line_cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            line_cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            line_cursor.insertText(new_line)

            # Place cursor at the appropriate position in the transformed line
            if text_after:
                new_cursor_offset = max(0, min(len(new_line), len(new_line) - len(line_content) + b_slash_offset))
                target_pos = block.position() + new_cursor_offset
            else:
                target_pos = block.position() + len(new_line)

            end_cursor = QTextCursor(self.document())
            end_cursor.setPosition(target_pos)
            self.setTextCursor(end_cursor)

        cursor.endEditBlock()
        self._slash_start_pos = None
        self.setFocus()
        self.ensureCursorVisible()
        self.viewport().update()

    def _reset_copied_state(self) -> None:
        """Reset the copy button feedback to default."""
        self._copied_code_block = None
        self.viewport().update()

    def _get_table_rect(self, tr: TableRegion) -> Optional[QRectF]:
        """Compute the geometry QRectF of an inactive rendered table card."""
        b_top = self.document().findBlockByNumber(tr.start_block)
        b_bot = self.document().findBlockByNumber(tr.end_block)
        if not (b_top.isValid() and b_bot.isValid()):
            return None
        r_top = self.cursorRect(QTextCursor(b_top))
        r_bot = self.cursorRect(QTextCursor(b_bot))
        avail_w = max(100.0, float(self.viewport().width() - r_top.left() - 28))
        return QRectF(float(r_top.left()), float(r_top.top()), avail_w, float(r_bot.bottom() - r_top.top()))

    def _get_code_card_rect(self, cr: CodeRegion) -> Optional[QRectF]:
        """Compute the tightly bounded geometry QRectF of an inactive rendered code card."""
        b_top = self.document().findBlockByNumber(cr.start_block)
        b_bot = self.document().findBlockByNumber(cr.end_block)
        if not (b_top.isValid() and b_bot.isValid()):
            return None
        r_top = self.cursorRect(QTextCursor(b_top))
        r_bot = self.cursorRect(QTextCursor(b_bot))

        scale = getattr(self, "ui_scale", 1.0)
        avail_w = max(100.0, float(self.viewport().width() - r_top.left() - round(16.0 * scale)))
        header_h = round(28.0 * scale)
        line_h = round(22.0 * scale)
        top_pad = round(8.0 * scale)
        bot_pad = round(16.0 * scale)
        card_h = float(header_h + top_pad + len(cr.lines) * line_h + bot_pad)
        return QRectF(float(r_top.left()), float(r_top.top()), avail_w, card_h)

    def _collect_card_region_blocks(self) -> Set[int]:
        """Return block indices belonging to height-reserving card regions (code, video, image)."""
        blocks: Set[int] = set()
        for cr in self.highlighter.code_regions:
            blocks.update(range(cr.start_block, cr.end_block + 1))
        for vr in self.highlighter.video_regions:
            blocks.update(range(vr.start_block, vr.end_block + 1))
        for ir in self.highlighter.image_regions:
            blocks.update(range(ir.start_block, ir.end_block + 1))
        return blocks

    def _shift_fixed_height_blocks(self, edit_block: int, signed_delta: int) -> Set[int]:
        """Return old and shifted block indices for previously fixed-height blocks after line insertions/deletions."""
        if signed_delta == 0 or not self._fixed_height_blocks:
            return set(self._fixed_height_blocks)
        affected: Set[int] = set(self._fixed_height_blocks)
        shifted: Set[int] = set()
        threshold = max(0, edit_block - max(0, signed_delta))
        for b_num in self._fixed_height_blocks:
            if b_num >= threshold:
                new_bn = b_num + signed_delta
                if new_bn >= 0:
                    shifted.add(new_bn)
                    affected.add(new_bn)
            else:
                shifted.add(b_num)
        self._fixed_height_blocks = shifted
        return affected

    def _schedule_margin_update(
        self,
        *,
        blocks: Optional[Set[int]] = None,
        full: bool = False,
    ) -> None:
        """Queue a debounced block-margin update for either specific dirty blocks or the full document."""
        if full or blocks is None:
            self._dirty_margin_blocks = None
        elif self._dirty_margin_blocks is not None:
            self._dirty_margin_blocks.update(blocks)
        self._margin_timer.start()

    def _flush_deferred_regions(self) -> None:
        """Run debounced full-document region scan for large notes and rehighlight changed blocks."""
        changed = self.highlighter.refresh_regions()
        card_blocks = self._fixed_height_blocks | self._collect_card_region_blocks()
        if changed:
            doc = self.document()
            for b_num in changed:
                b = doc.findBlockByNumber(b_num)
                if b.isValid():
                    self.highlighter.rehighlightBlock(b)
        if changed or card_blocks:
            self._schedule_margin_update(blocks=changed | card_blocks)
        self.viewport().update()

    def _update_block_margins(self) -> None:
        """Ensure blockquotes, list items, checkboxes, and inactive code blocks have calibrated line heights."""
        if self._updating_margins:
            return
        self._updating_margins = True
        dirty_blocks = self._dirty_margin_blocks
        self._dirty_margin_blocks = set()
        try:
            doc = self.document()
            cur = QTextCursor(doc)
            cur.beginEditBlock()
            font = self.font()
            fm = QFontMetricsF(font)
            scale = getattr(self, "ui_scale", 1.0)
            view_mode = getattr(self, "view_mode", "live")
            is_source_mode = view_mode == "source"
            active_bn = -1 if view_mode == "read" else self.highlighter.active_block_number

            inactive_code_blocks: dict[int, tuple[float, bool]] = {}
            header_h = round(28.0 * scale)
            line_h = round(22.0 * scale)
            top_pad = round(8.0 * scale)
            bot_pad = round(16.0 * scale)
            if not is_source_mode:
                for cr in self.highlighter.code_regions:
                    if not (cr.start_block <= active_bn <= cr.end_block):
                        inactive_code_blocks[cr.start_block] = (float(header_h + top_pad), True)
                        for b_num in range(cr.start_block + 1, cr.end_block):
                            inactive_code_blocks[b_num] = (float(line_h), True)
                        inactive_code_blocks[cr.end_block] = (float(bot_pad + round(9.0 * scale)), True)

            inactive_video_blocks: dict[int, tuple[float, bool]] = {}
            if not is_source_mode and self.highlighter.video_regions:
                avail_w = max(200.0, float(self.viewport().width() - round(24.0 * scale)))
                _, card_h = get_video_card_dimensions(avail_w, ui_scale=scale)
                card_h_with_margin = card_h + round(12.0 * scale)
                for vr in self.highlighter.video_regions:
                    if not (vr.start_block <= active_bn <= vr.end_block):
                        count = max(1, vr.end_block - vr.start_block + 1)
                        if count == 1:
                            inactive_video_blocks[vr.start_block] = (float(card_h_with_margin), True)
                        else:
                            per_block_h = float(card_h_with_margin / count)
                            for b_num in range(vr.start_block, vr.end_block + 1):
                                inactive_video_blocks[b_num] = (per_block_h, True)

            inactive_image_blocks: dict[int, tuple[float, bool]] = {}
            if not is_source_mode and self.highlighter.image_regions:
                expanded_imgs = getattr(self.highlighter, "expanded_image_blocks", set())
                avail_w = max(200.0, float(self.viewport().width() - round(24.0 * scale)))
                for ir in self.highlighter.image_regions:
                    if view_mode == "read" or ir.start_block not in expanded_imgs:
                        pix = get_cached_image_pixmap(
                            ir.raw_src,
                            note_dir=self._note_dir,
                            root_dir=self._vault_root,
                        )
                        custom_w: Optional[float] = ir.custom_width
                        custom_h: Optional[float] = ir.custom_height
                        if self._image_resize_drag is not None and self._image_resize_drag[0] == ir.start_block:
                            custom_w = self._image_resize_drag[3]
                            custom_h = None
                        _, img_h = get_image_card_dimensions(
                            pix,
                            avail_w,
                            ui_scale=scale,
                            custom_width=custom_w,
                            custom_height=custom_h,
                        )
                        inactive_image_blocks[ir.start_block] = (
                            float(img_h + round(12.0 * scale)),
                            True,
                        )

            active_math_preview_bottom: Dict[int, float] = {}
            if self.render_latex and getattr(self, "view_mode", "live") == "live":
                act_bn = self.highlighter.active_block_number
                for mr in self.highlighter.math_regions:
                    if mr.start_block <= act_bn <= mr.end_block:
                        pix = render_math_to_pixmap(mr.latex, font_size=19.0, display_mode=True)
                        log_h = pix.height() / pix.devicePixelRatio()
                        active_math_preview_bottom[mr.end_block] = float(log_h + round(20.0 * scale))

            def _apply_to_block(b: QTextBlock) -> None:
                b_num = b.blockNumber()
                text = b.text()
                target_margin = 0.0
                target_indent = 0.0
                if b.userState() != 1:
                    target_margin, target_indent = calculate_block_hanging_indent(
                        text, font, ui_scale=scale, fm=fm
                    )
                elif text.lstrip().startswith(">"):
                    # Keep blockquote margin on fenced code lines nested inside blockquotes
                    quote_prefix = text[: len(text) - len(text.lstrip())]
                    rest = text[len(quote_prefix):]
                    for ch in rest:
                        if ch in (">", " "):
                            quote_prefix += ch
                        else:
                            break
                    target_margin, target_indent = calculate_block_hanging_indent(
                        quote_prefix, font, ui_scale=scale, fm=fm
                    )

                if b_num in inactive_code_blocks:
                    target_lh, target_nb = inactive_code_blocks[b_num]
                    target_lh_type = QTextBlockFormat.LineHeightTypes.FixedHeight.value
                elif b_num in inactive_video_blocks:
                    target_lh, target_nb = inactive_video_blocks[b_num]
                    target_lh_type = QTextBlockFormat.LineHeightTypes.FixedHeight.value
                elif b_num in inactive_image_blocks:
                    target_lh, target_nb = inactive_image_blocks[b_num]
                    target_lh_type = QTextBlockFormat.LineHeightTypes.FixedHeight.value
                else:
                    target_lh = 120.0
                    target_lh_type = QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
                    target_nb = False

                bf = b.blockFormat()
                changed = False
                if abs(bf.leftMargin() - target_margin) > 0.5:
                    bf.setLeftMargin(target_margin)
                    changed = True
                if abs(bf.textIndent() - target_indent) > 0.5:
                    bf.setTextIndent(target_indent)
                    changed = True
                if abs(bf.lineHeight() - target_lh) > 0.5 or bf.lineHeightType() != target_lh_type:
                    bf.setLineHeight(target_lh, target_lh_type)
                    changed = True
                if bf.nonBreakableLines() != target_nb:
                    bf.setNonBreakableLines(target_nb)
                    changed = True
                target_bot_margin = active_math_preview_bottom.get(b_num, 0.0)
                if abs(bf.bottomMargin() - target_bot_margin) > 0.5:
                    bf.setBottomMargin(target_bot_margin)
                    changed = True
                if changed:
                    c = QTextCursor(b)
                    c.setBlockFormat(bf)

            desired_fixed_blocks: Set[int] = (
                set(inactive_code_blocks)
                | set(inactive_video_blocks)
                | set(inactive_image_blocks)
                | set(active_math_preview_bottom)
            )
            try:
                if dirty_blocks is None:
                    if self._needs_bulk_line_height and doc.blockCount() > 100:
                        bulk_c = QTextCursor(doc)
                        bulk_c.select(QTextCursor.SelectionType.Document)
                        base_bf = QTextBlockFormat()
                        base_bf.setLineHeight(
                            120.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value
                        )
                        bulk_c.setBlockFormat(base_bf)
                        self._needs_bulk_line_height = False
                    b = doc.firstBlock()
                    while b.isValid():
                        _apply_to_block(b)
                        b = b.next()
                else:
                    reconcile_blocks = dirty_blocks | desired_fixed_blocks | self._fixed_height_blocks
                    for b_num in sorted(reconcile_blocks):
                        b = doc.findBlockByNumber(b_num)
                        if b.isValid():
                            _apply_to_block(b)
                self._fixed_height_blocks = desired_fixed_blocks
                self._last_viewport_width = self.viewport().width()
            finally:
                cur.endEditBlock()
        finally:
            self._updating_margins = False

    def _update_blockquote_margins(self) -> None:
        """Backward-compatible alias for full-document _update_block_margins."""
        self._dirty_margin_blocks = None
        self._update_block_margins()

    def _configure_document(self, doc: QTextDocument) -> None:
        """Apply consistent LTR text option, font, and disabled Qt undo stack without forcing re-layout."""
        opt = doc.defaultTextOption()
        if (
            opt.textDirection() != Qt.LayoutDirection.LeftToRight
            or opt.alignment() != Qt.AlignmentFlag.AlignLeft
            or opt.wrapMode() != QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere
        ):
            opt.setTextDirection(Qt.LayoutDirection.LeftToRight)
            opt.setAlignment(Qt.AlignmentFlag.AlignLeft)
            opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            doc.setDefaultTextOption(opt)
        target_font = self.font()
        if doc.defaultFont() != target_font:
            doc.setDefaultFont(target_font)
        if doc.isUndoRedoEnabled():
            doc.setUndoRedoEnabled(False)
        if doc.characterCount() <= 1:
            vp_h = self.viewport().height()
            target_margin = float(max(0, int(vp_h * 0.7)))
            top_margin = self._desired_title_top_margin()
            root_frame = doc.rootFrame()
            frame_fmt = root_frame.frameFormat()
            if (
                abs(frame_fmt.bottomMargin() - target_margin) >= 1.0
                or abs(frame_fmt.topMargin() - top_margin) >= 1.0
            ):
                frame_fmt.setBottomMargin(target_margin)
                frame_fmt.setTopMargin(top_margin)
                root_frame.setFrameFormat(frame_fmt)

    def _connect_document_signals(self, doc: QTextDocument) -> None:
        doc.contentsChange.connect(self._on_document_contents_change)
        doc.contentsChanged.connect(self._on_contents_changed)

    def _disconnect_document_signals(self, doc: QTextDocument) -> None:
        try:
            doc.contentsChange.disconnect(self._on_document_contents_change)
        except (TypeError, RuntimeError):
            pass
        try:
            doc.contentsChanged.disconnect(self._on_contents_changed)
        except (TypeError, RuntimeError):
            pass

    def create_fresh_document(
        self,
    ) -> Tuple[QTextDocument, MarkdownHighlighter, PlainTextUndoManager]:
        """Create a standalone QTextDocument paired with its own highlighter and undo manager."""
        doc = QTextDocument(self)
        self._configure_document(doc)
        hl = MarkdownHighlighter(doc)
        hl.ui_scale = getattr(self, "ui_scale", 1.0)
        undo_mgr = PlainTextUndoManager()
        return doc, hl, undo_mgr

    def attach_document_state(
        self,
        doc: QTextDocument,
        highlighter: MarkdownHighlighter,
        undo_manager: PlainTextUndoManager,
        *,
        scroll_y: int = 0,
        cursor_anchor: int = 0,
        cursor_pos: int = 0,
    ) -> None:
        """Swap in an existing QTextDocument, highlighter, undo manager, cursor, and scroll state."""
        self._margin_timer.stop()
        self._region_timer.stop()
        self._pending_text_mutation = False
        self._pending_changes.clear()
        self._resetting_text = True
        try:
            old_doc = self.document()
            if old_doc is not None and old_doc is not doc:
                self._disconnect_document_signals(old_doc)
            self._configure_document(doc)
            super().setDocument(doc)
            self.highlighter = highlighter
            self.highlighter.ui_scale = getattr(self, "ui_scale", 1.0)
            self.undo_manager = undo_manager
            if old_doc is not doc:
                self._connect_document_signals(doc)

            self._last_block_count = doc.blockCount()
            self._dirty_margin_blocks = set()

            doc_len = max(0, doc.characterCount() - 1)
            clamped_anchor = max(0, min(doc_len, cursor_anchor))
            clamped_pos = max(0, min(doc_len, cursor_pos))
            cur = QTextCursor(doc)
            cur.setPosition(clamped_anchor)
            if clamped_pos != clamped_anchor:
                cur.setPosition(clamped_pos, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(cur)

            self.highlighter.active_block_number = cur.block().blockNumber()
            self.highlighter.cursor_pos_in_block = cur.positionInBlock()
            view_mode_changed = getattr(self.highlighter, "view_mode", "live") != self.view_mode
            self.highlighter.view_mode = self.view_mode
            self._fixed_height_blocks = self._collect_card_region_blocks()
            self._last_viewport_width = self.viewport().width()
            self._headings_dirty = True
            self._update_bottom_overscroll_margin()
            self._sync_document_text_width()
            changed = self.highlighter.update_active_modes()
            if view_mode_changed:
                self.highlighter.rehighlight()
                self._dirty_margin_blocks = None
                self._needs_bulk_line_height = True
                self._update_block_margins()
                self._needs_bulk_line_height = False
            elif changed:
                for b_num in changed:
                    b = doc.findBlockByNumber(b_num)
                    if b.isValid():
                        self.highlighter.rehighlightBlock(b)
                self._dirty_margin_blocks = changed | self._collect_card_region_blocks()
                self._update_block_margins()
            self.verticalScrollBar().setValue(max(0, scroll_y))
            self.reset_horizontal_scroll()
            self._sync_viewport_overlays()
            QTimer.singleShot(0, self.reset_horizontal_scroll)
            self.viewport().update()
        finally:
            self._resetting_text = False

    def reset_horizontal_scroll(self) -> None:
        """Ensure the editor viewport starts from the complete left edge horizontally."""
        hsb = self.horizontalScrollBar()
        if hsb is not None and hsb.value() != 0:
            hsb.setValue(0)

    def _on_horizontal_scroll_changed(self, value: int) -> None:
        """Keep horizontal scroll pinned to 0 while soft word wrap is active."""
        if value != 0 and self.lineWrapMode() == QTextEdit.LineWrapMode.WidgetWidth:
            hsb = self.horizontalScrollBar()
            if hsb is not None:
                hsb.setValue(0)

    def setPlainText(self, text: str) -> None:
        """Set editor plain text, reset undo history, refresh regions, and apply block margins in one pass."""
        self._margin_timer.stop()
        self._region_timer.stop()
        self._pending_text_mutation = False
        self._pending_changes.clear()
        self._resetting_text = True
        try:
            super().setPlainText(text)
            self._headings_dirty = True
            self._update_bottom_overscroll_margin()
            cur = self.textCursor()
            self._last_block_count = self.document().blockCount()
            self.highlighter.active_block_number = cur.block().blockNumber()
            self.highlighter.cursor_pos_in_block = cur.positionInBlock()
            changed = self.highlighter.refresh_regions()
            if changed:
                doc = self.document()
                for b_num in changed:
                    b = doc.findBlockByNumber(b_num)
                    if b.isValid():
                        self.highlighter.rehighlightBlock(b)
            self._sync_document_text_width()
            self._dirty_margin_blocks = None
            self._needs_bulk_line_height = True
            self._update_block_margins()
            self._needs_bulk_line_height = False
            self.undo_manager.reset(self.toPlainText(), cur.anchor(), cur.position())
            self.reset_horizontal_scroll()
            self._sync_viewport_overlays()
        finally:
            self._resetting_text = False

    def canUndo(self) -> bool:
        """Return True if at least one plain-text undo step is available."""
        return self.undo_manager.can_undo

    def canRedo(self) -> bool:
        """Return True if at least one plain-text redo step is available."""
        return self.undo_manager.can_redo

    def undo(self) -> None:
        """Restore the previous plain-text state and exact cursor/selection without layout pollution."""
        self._close_table_cell_editor(commit=True)
        self._close_code_block_editor(commit=True)
        pre_text = self.undo_manager.current_text
        step = self.undo_manager.undo()
        if step is not None:
            self._apply_history_step(step, pre_text=pre_text)

    def redo(self) -> None:
        """Re-apply the next undone plain-text state and exact cursor/selection."""
        self._close_table_cell_editor(commit=True)
        self._close_code_block_editor(commit=True)
        pre_text = self.undo_manager.current_text
        step = self.undo_manager.redo()
        if step is not None:
            self._apply_history_step(step, pre_text=pre_text)

    def _apply_history_step(self, step: Tuple[int, int, str, int, int], pre_text: str = "") -> None:
        """Apply a reversible plain-text delta to QTextDocument and refresh margins and highlights."""
        replace_start, replace_end, replacement, target_anchor, target_pos = step
        self._margin_timer.stop()
        self._applying_undo_redo = True
        try:
            doc = self.document()
            old_block_count = self._last_block_count

            # PlainTextUndoManager tracks Python str offsets; convert to Qt UTF-16 offsets when non-ASCII exists
            if pre_text and not pre_text.isascii():
                u16_start = len(pre_text[:replace_start].encode("utf-16-le")) // 2
                u16_end = len(pre_text[:replace_end].encode("utf-16-le")) // 2
            else:
                u16_start = replace_start
                u16_end = replace_end

            edit_c = QTextCursor(doc)
            edit_c.setPosition(u16_start)
            replaced_text = ""
            if u16_end > u16_start:
                edit_c.setPosition(u16_end, QTextCursor.MoveMode.KeepAnchor)
                replaced_text = edit_c.selectedText().replace("\u2029", "\n")
            edit_c.insertText(replacement)

            doc_len = max(0, doc.characterCount() - 1)
            clamped_anchor = max(0, min(doc_len, target_anchor))
            clamped_pos = max(0, min(doc_len, target_pos))

            target_c = QTextCursor(doc)
            target_c.setPosition(clamped_anchor)
            if clamped_pos != clamped_anchor:
                target_c.setPosition(clamped_pos, QTextCursor.MoveMode.KeepAnchor)
            self.setTextCursor(target_c)

            new_block_count = doc.blockCount()
            signed_delta = new_block_count - old_block_count
            block_delta = abs(signed_delta)
            self._last_block_count = new_block_count

            b_cur = target_c.block()
            self.highlighter.active_block_number = b_cur.blockNumber()
            self.highlighter.cursor_pos_in_block = target_c.positionInBlock()

            if new_block_count > 400:
                needs_region_scan = (
                    (block_delta > 0 and self._has_any_regions())
                    or self._text_may_affect_regions(replacement)
                    or self._text_may_affect_regions(replaced_text)
                    or self._text_may_affect_regions(b_cur.text())
                )
                if needs_region_scan:
                    self._region_timer.setInterval(600 if new_block_count > 2000 else 150)
                    self._region_timer.start()
                else:
                    self._region_timer.stop()
                changed = self.highlighter.update_active_modes()
            else:
                self._region_timer.stop()
                changed = self.highlighter.refresh_regions()

            u16_rep_len = len(replacement) if replacement.isascii() else (len(replacement.encode("utf-16-le")) // 2)
            b_start = doc.findBlock(min(u16_start, doc_len))
            b_end = doc.findBlock(min(u16_start + u16_rep_len, doc_len))
            shifted_fixed = self._shift_fixed_height_blocks(
                b_start.blockNumber() if b_start.isValid() else b_cur.blockNumber(),
                signed_delta,
            )
            if (
                block_delta <= 5
                and b_start.isValid()
                and b_end.isValid()
                and (b_end.blockNumber() - b_start.blockNumber()) <= 25
            ):
                self._dirty_margin_blocks = (
                    set(range(max(0, b_start.blockNumber() - 1), b_end.blockNumber() + 2))
                    | changed
                    | shifted_fixed
                    | self._collect_card_region_blocks()
                )
            else:
                self._dirty_margin_blocks = None

            self._update_block_margins()
            self._margin_timer.stop()

            rehighlight_set = set(changed)
            if b_start.isValid() and b_end.isValid():
                rehighlight_set.update(range(b_start.blockNumber(), b_end.blockNumber() + 1))
            for b_num in rehighlight_set:
                b = doc.findBlockByNumber(b_num)
                if b.isValid():
                    self.highlighter.rehighlightBlock(b)
            if b_cur.isValid() and b_cur.blockNumber() not in rehighlight_set:
                self.highlighter.rehighlightBlock(b_cur)
            self.ensureCursorVisible()
            self.viewport().update()
        finally:
            self._applying_undo_redo = False

    def _image_at_pos(self, pos: QPointF) -> Optional[tuple[QRectF, ImageRegion]]:
        """Return (rect, ImageRegion) if viewport position hits a rendered Markdown image card."""
        for _, (img_rect, ir) in list(self._image_card_rects.items()):
            if img_rect.contains(pos):
                return img_rect, ir
        return None

    def _copy_image_region_to_clipboard(self, ir: ImageRegion) -> bool:
        """Load the full-resolution image for an ImageRegion and copy raw QImage to clipboard."""
        qimg = load_full_image(
            ir.raw_src,
            note_dir=self._note_dir,
            root_dir=self._vault_root,
        )
        clipboard = QApplication.clipboard()
        if qimg is None or clipboard is None:
            return False
        clipboard.setImage(qimg)
        return True

    def _toggle_image_source(self, start_block: int) -> None:
        """Toggle an image block between rendered preview and raw markdown source in Live mode."""
        if getattr(self, "view_mode", "live") != "live":
            return
        expanded = self.highlighter.expanded_image_blocks
        if start_block in expanded:
            expanded.discard(start_block)
        else:
            expanded.add(start_block)
            blk = self.document().findBlockByNumber(start_block)
            if blk.isValid():
                cur = self.textCursor()
                cur.setPosition(blk.position())
                cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                self.setTextCursor(cur)
        changed = self.highlighter.update_active_modes()
        for b_num in changed | {start_block}:
            blk = self.document().findBlockByNumber(b_num)
            if blk.isValid():
                self.highlighter.rehighlightBlock(blk)
        self._schedule_margin_update(blocks=changed | {start_block})
        self.viewport().update()

    def _open_image_lightbox(self, ir: ImageRegion) -> bool:
        """Open a full-window blurred lightbox overlay for the clicked ImageRegion."""
        qimg = load_full_image(
            ir.raw_src,
            note_dir=self._note_dir,
            root_dir=self._vault_root,
        )
        if qimg is None:
            return False
        if self._image_lightbox is not None:
            self._image_lightbox.dismiss()
            self._image_lightbox = None

        host = self.window() if self.window() is not None else self
        overlay = ImageLightboxOverlay(qimg, parent=host, title=ir.alt_text or ir.raw_src)
        overlay.closed.connect(self._on_image_lightbox_closed)
        self._image_lightbox = overlay
        overlay.show()
        overlay.raise_()
        overlay.setFocus()
        return True

    def _on_image_lightbox_closed(self) -> None:
        """Clear lightbox reference once dismissed."""
        self._image_lightbox = None

    def _focus_image_markdown_line(self, ir: ImageRegion) -> None:
        """Toggle the image's raw Markdown block open and focus it so ![alt](path) syntax can be edited."""
        target_block = self.document().findBlockByNumber(ir.start_block)
        if target_block.isValid():
            self.highlighter.expanded_image_blocks.add(ir.start_block)
            cur = QTextCursor(target_block)
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self.setTextCursor(cur)
            changed = self.highlighter.update_active_modes()
            for b_num in changed | {ir.start_block}:
                blk = self.document().findBlockByNumber(b_num)
                if blk.isValid():
                    self.highlighter.rehighlightBlock(blk)
            self._schedule_margin_update(blocks=changed | {ir.start_block})
            self.ensureCursorVisible()
            self.setFocus()
            self.viewport().update()

    def _image_resize_handle_rect(self, img_rect: QRectF, scale: float = 1.0) -> QRectF:
        """Return the right-edge hit zone for drag-resizing a rendered Markdown image card."""
        hit_w = max(14.0, round(16.0 * scale))
        return QRectF(
            img_rect.right() - hit_w,
            img_rect.top(),
            hit_w + 4.0,
            img_rect.height(),
        )

    def _set_image_region_width(self, block_num: int, width: Optional[int]) -> bool:
        """Persist a custom width (or reset to auto when None) into the image's Markdown line."""
        block = self.document().findBlockByNumber(block_num)
        if not block.isValid():
            return False
        updated_line = set_markdown_image_width(block.text(), width)
        if updated_line is None or updated_line == block.text():
            return False

        orig_cur = self.textCursor()
        orig_pos = orig_cur.position()
        orig_block_end = block.position() + len(block.text())
        delta_len = len(updated_line) - len(block.text())
        saved_scroll = self.verticalScrollBar().value()

        edit_cur = QTextCursor(block)
        edit_cur.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        edit_cur.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
        edit_cur.beginEditBlock()
        try:
            edit_cur.insertText(updated_line)
        finally:
            edit_cur.endEditBlock()

        # Keep user's caret position and viewport scroll untouched so resizing never jumps the page
        new_pos = orig_pos + delta_len if orig_pos > orig_block_end else orig_pos
        doc_len = max(0, self.document().characterCount() - 1)
        restored = QTextCursor(self.document())
        restored.setPosition(max(0, min(doc_len, new_pos)))
        self.setTextCursor(restored)
        self.verticalScrollBar().setValue(saved_scroll)
        QTimer.singleShot(0, lambda s=saved_scroll: self.verticalScrollBar().setValue(s))
        self._schedule_margin_update(blocks={block_num})
        return True

    def _build_image_context_menu(self, ir: ImageRegion) -> ModernContextMenu:
        """Build a styled right-click context menu for rendered Markdown image cards."""
        menu = ModernContextMenu(parent=self)
        copy_act = menu.addAction(create_copy_icon("#e5e5ea", size=14), "Copy Image")
        copy_act.triggered.connect(lambda _checked=False, region=ir: self._copy_image_region_to_clipboard(region))

        preview_act = menu.addAction(create_eye_icon("#e5e5ea", size=14), "Preview Full Size")
        preview_act.triggered.connect(lambda _checked=False, region=ir: self._open_image_lightbox(region))

        resize_menu = ModernContextMenu(parent=menu)
        resize_menu.setTitle("Resize Image")
        for label, px in (
            ("Small (250 px)", 250),
            ("Medium (450 px)", 450),
            ("Large (650 px)", 650),
        ):
            act = resize_menu.addAction(label)
            act.triggered.connect(
                lambda _checked=False, bn=ir.start_block, w=px: self._set_image_region_width(bn, w)
            )
        resize_menu.addSeparator()
        reset_act = resize_menu.addAction("Reset to Auto")
        reset_act.setEnabled(ir.custom_width is not None or ir.custom_height is not None)
        reset_act.triggered.connect(
            lambda _checked=False, bn=ir.start_block: self._set_image_region_width(bn, None)
        )
        menu.addMenu(resize_menu)

        menu.addSeparator()

        edit_act = menu.addAction(create_edit_icon("#e5e5ea", size=14), "Edit Markdown")
        edit_act.triggered.connect(lambda _checked=False, region=ir: self._focus_image_markdown_line(region))
        return menu

    def contextMenuEvent(self, event: QContextMenuEvent) -> None:
        """Show image context menu on right-clicked image cards, or standard menu with custom Undo/Redo."""
        hit_img = self._image_at_pos(QPointF(event.pos()))
        if hit_img is not None:
            _, ir = hit_img
            menu = self._build_image_context_menu(ir)
            menu.exec(event.globalPos())
            return

        if getattr(self, "view_mode", "live") == "live":
            pos_f = QPointF(event.pos())
            for tr in self.highlighter.table_regions:
                tbl_rect = self._get_table_rect(tr)
                if tbl_rect is not None and (
                    tbl_rect.contains(pos_f)
                    or (self._table_col_handle_rect is not None and self._table_col_handle_rect.contains(pos_f))
                ):
                    cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                    hit = get_table_cell_at_pos(pos_f.x(), pos_f.y(), tbl_rect, tr, self.font(), scroll_x=cur_s)
                    if hit is not None:
                        row_idx, _, col_idx, _ = hit
                    elif self._hovered_table_col is not None and self._hovered_table_col[0] == tr.start_block:
                        row_idx, col_idx = 0, self._hovered_table_col[1]
                    else:
                        continue
                    menu = self._build_table_context_menu(tr, row_idx, col_idx)
                    menu.exec(event.globalPos())
                    return

        menu = self.createStandardContextMenu(event.pos())
        undo_seq = QKeySequence(QKeySequence.StandardKey.Undo)
        redo_seq = QKeySequence(QKeySequence.StandardKey.Redo)
        for act in list(menu.actions()):
            raw_text = act.text().replace("&", "")
            shortcuts = act.shortcuts()
            if raw_text.startswith("Undo") or undo_seq in shortcuts:
                undo_act = QAction("Undo", menu)
                undo_act.setShortcut(undo_seq)
                undo_act.setEnabled(self.undo_manager.can_undo)
                undo_act.triggered.connect(self.undo)
                menu.insertAction(act, undo_act)
                menu.removeAction(act)
            elif raw_text.startswith("Redo") or redo_seq in shortcuts:
                redo_act = QAction("Redo", menu)
                redo_act.setShortcut(redo_seq)
                redo_act.setEnabled(self.undo_manager.can_redo)
                redo_act.triggered.connect(self.redo)
                menu.insertAction(act, redo_act)
                menu.removeAction(act)
        menu.exec(event.globalPos())

    def _insert_standalone_image_markdown(self, snippets: list[str]) -> None:
        """Insert pasted Markdown image(s) on the next line so they preview immediately without moving writing flow.

        - On a non-empty line (e.g., while typing a checkbox or list item): inserts the image line(s)
          directly below the current line and restores the cursor to its exact original position so
          typing continues uninterrupted and the image immediately renders as a preview.
        - On an empty line: inserts the image line(s) followed by a blank line and places the cursor
          on the blank line below so the image immediately renders as a preview.
        """
        cursor = self.textCursor()
        orig_pos = cursor.position()
        block_text = cursor.block().text()
        joined = "\n".join(snippets)

        if block_text.strip():
            # Insert on the line right below the current block and keep the user's cursor untouched
            insert_cur = QTextCursor(cursor.block())
            insert_cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            insert_cur.beginEditBlock()
            try:
                insert_cur.insertText(f"\n{joined}")
            finally:
                insert_cur.endEditBlock()

            restored = QTextCursor(self.document())
            restored.setPosition(orig_pos)
            self.setTextCursor(restored)
        else:
            # Empty line: insert image(s) and move cursor to a fresh line below for immediate preview
            cursor.beginEditBlock()
            try:
                cursor.insertText(f"{joined}\n")
            finally:
                cursor.endEditBlock()
            self.setTextCursor(cursor)

    def insertFromMimeData(self, source: QMimeData) -> None:
        """Handle pasting clipboard images, copied image files, or clean plain-text Markdown."""
        base_dir = self._note_dir or self._vault_root

        # 1. Local image file URLs copied from file manager
        if base_dir is not None and source.hasUrls():
            image_paths: list[Path] = []
            for url in source.urls():
                if url.isLocalFile():
                    local_path = Path(url.toLocalFile())
                    if local_path.is_file() and local_path.suffix.lower() in SUPPORTED_IMAGE_EXTENSIONS:
                        image_paths.append(local_path)
            if image_paths:
                snippets: list[str] = []
                for img_path in image_paths:
                    rel = copy_pasted_image_file(img_path, base_dir)
                    if rel:
                        snippets.append(f"![{img_path.stem}]({rel})")
                if snippets:
                    self._insert_standalone_image_markdown(snippets)
                    self.image_pasted.emit()
                    return

        # 2. Raw clipboard image (screenshot or browser Copy Image)
        if base_dir is not None and source.hasImage():
            raw_img = source.imageData()
            qimg: Optional[QImage] = None
            if isinstance(raw_img, QImage):
                qimg = raw_img
            elif isinstance(raw_img, QPixmap):
                qimg = raw_img.toImage()
            if qimg is not None and not qimg.isNull():
                rel = save_pasted_image(qimg, base_dir)
                if rel:
                    self._insert_standalone_image_markdown([f"![Image]({rel})"])
                    self.image_pasted.emit()
                    return

        if source.hasText():
            text = source.text()
            cursor = self.textCursor()
            cursor.beginEditBlock()
            try:
                cursor.insertText(text)
            finally:
                cursor.endEditBlock()
        else:
            super().insertFromMimeData(source)

    def canInsertFromMimeData(self, source: QMimeData) -> bool:
        """Allow Qt drag/drop and paste for external OS file URLs and clipboard images."""
        if source.hasImage() or source.hasUrls() or source.hasFormat("text/uri-list"):
            return True
        return super().canInsertFromMimeData(source)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Accept external OS drops of Markdown or image files onto the editor canvas."""
        if should_accept_external_file_drag(event.mimeData(), allow_images=True):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        """Keep accepting external Markdown or image file drops while dragging over the editor."""
        if should_accept_external_file_drag(event.mimeData(), allow_images=True):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        """Handle dropping Markdown files (import/open) or image files (insert at drop cursor)."""
        local_paths = extract_local_paths_from_mime(event.mimeData())
        if local_paths:
            md_files, img_files = classify_dropped_local_paths(local_paths)
            if img_files:
                base_dir = self._note_dir or self._vault_root
                if base_dir is not None:
                    drop_cursor = self.cursorForPosition(event.position().toPoint())
                    self.setTextCursor(drop_cursor)
                    snippets: list[str] = []
                    for img_path in img_files:
                        rel = copy_pasted_image_file(img_path, base_dir)
                        if rel:
                            snippets.append(f"![{img_path.stem}]({rel})")
                    if snippets:
                        cursor = self.textCursor()
                        cursor.beginEditBlock()
                        try:
                            cursor.insertText("\n".join(snippets))
                        finally:
                            cursor.endEditBlock()
                        self.image_pasted.emit()
                if md_files:
                    self.external_files_dropped.emit(md_files)
                event.acceptProposedAction()
                return
            if md_files:
                event.acceptProposedAction()
                self.external_files_dropped.emit(md_files)
                return
            event.ignore()
            return
        super().dropEvent(event)

    @staticmethod
    def _text_may_affect_regions(text: str) -> bool:
        """Return True if a substring or line contains characters that can trigger region cards."""
        if not text:
            return False
        if "|" in text or "$" in text or "`" in text or "<" in text or "![" in text:
            return True
        lower = text.lower()
        return "youtu" in lower or "date" in lower

    def _has_any_regions(self) -> bool:
        """Return True if the highlighter currently tracks any multi-line or card regions."""
        hl = self.highlighter
        return bool(
            hl.table_regions
            or hl.math_regions
            or hl.mermaid_regions
            or hl.code_regions
            or hl.video_regions
            or hl.image_regions
            or hl.date_blocks
        )

    def _on_document_contents_change(
        self, position: int, chars_removed: int, chars_added: int
    ) -> None:
        """Track genuine text mutations, inserted deltas, and dirty block indices in O(1)."""
        if self._updating_margins or self._resetting_text or self._applying_undo_redo:
            return
        if chars_removed > 0 or chars_added > 0:
            self._pending_text_mutation = True
            doc = self.document()
            doc_len = max(0, doc.characterCount() - 1)
            inserted = ""
            if chars_added > 0:
                end_pos = min(position + chars_added, doc_len)
                if end_pos > position:
                    c = QTextCursor(doc)
                    c.setPosition(position)
                    c.setPosition(end_pos, QTextCursor.MoveMode.KeepAnchor)
                    inserted = c.selectedText().replace("\u2029", "\n")
            self._pending_changes.append((position, chars_removed, inserted))

            b_start = doc.findBlock(position)
            b_end = doc.findBlock(min(position + chars_added, doc_len))
            if b_start.isValid() and b_end.isValid():
                s_num = b_start.blockNumber()
                e_num = b_end.blockNumber()
                if e_num - s_num <= 25:
                    dirty = set(range(max(0, s_num - 1), e_num + 2))
                    if self._dirty_margin_blocks is not None:
                        self._dirty_margin_blocks.update(dirty)
                else:
                    self._dirty_margin_blocks = None
            else:
                self._dirty_margin_blocks = None

    def _on_contents_changed(self) -> None:
        """Recompute regions, record O(1) text diffs for undo/redo, and schedule dirty-block margins."""
        had_text_mutation = self._pending_text_mutation
        pending_changes = self._pending_changes
        self._pending_text_mutation = False
        self._pending_changes = []

        if self._updating_margins or self._resetting_text or self._applying_undo_redo:
            return
        if not had_text_mutation:
            return

        self._headings_dirty = True
        doc = self.document()
        cursor = self.textCursor()
        cur_block = cursor.block()
        cur_bn = cur_block.blockNumber()
        new_block_count = doc.blockCount()
        signed_delta = new_block_count - self._last_block_count
        block_delta = abs(signed_delta)
        self._last_block_count = new_block_count
        removed_sample = ""
        inserted_sample = ""
        shifted_fixed = self._shift_fixed_height_blocks(cur_bn, signed_delta)

        if not self._applying_undo_redo:
            if block_delta > 5:
                self._schedule_margin_update(full=True)
            else:
                dirty = {cur_bn}
                if block_delta > 0:
                    dirty.add(max(0, cur_bn - 1))
                    dirty.add(cur_bn + 1)
                    dirty.update(shifted_fixed)
                self._schedule_margin_update(blocks=dirty)

            if had_text_mutation:
                doc_len = max(0, doc.characterCount() - 1)
                used_fast_delta = False
                if len(pending_changes) == 1:
                    pos, rem_len, ins = pending_changes[0]
                    cur_text = self.undo_manager.current_text
                    # Exact 1:1 offset match holds whenever the document has no UTF-16 surrogate pairs
                    if (
                        0 <= pos <= len(cur_text)
                        and pos + rem_len <= len(cur_text)
                        and (len(cur_text) - rem_len + len(ins) == doc_len)
                    ):
                        rem = cur_text[pos : pos + rem_len]
                        removed_sample = rem
                        inserted_sample = ins
                        self.undo_manager.record_delta(
                            pos,
                            rem,
                            ins,
                            cursor.anchor(),
                            cursor.position(),
                            force_merge=self._cleaning_empty_tag,
                        )
                        used_fast_delta = True

                if not used_fast_delta:
                    for _, _, ins in pending_changes:
                        inserted_sample += ins
                    self.undo_manager.record_change(
                        self.toPlainText(),
                        cursor.anchor(),
                        cursor.position(),
                        force_merge=self._cleaning_empty_tag,
                    )

        self.highlighter.active_block_number = cur_bn
        self.highlighter.cursor_pos_in_block = cursor.positionInBlock()

        if new_block_count > 400 and not self._applying_undo_redo:
            needs_region_scan = (
                (block_delta > 0 and self._has_any_regions())
                or self._text_may_affect_regions(inserted_sample)
                or self._text_may_affect_regions(removed_sample)
                or self._text_may_affect_regions(cur_block.text())
            )
            if needs_region_scan:
                self._region_timer.setInterval(600 if new_block_count > 2000 else 150)
                self._region_timer.start()
        else:
            self._region_timer.stop()
            changed = self.highlighter.refresh_regions()
            for b_num in changed:
                b = doc.findBlockByNumber(b_num)
                if b.isValid():
                    self.highlighter.rehighlightBlock(b)
            card_blocks = self._collect_card_region_blocks()
            if changed or (signed_delta != 0 and (card_blocks or shifted_fixed)):
                self._schedule_margin_update(blocks=changed | card_blocks | shifted_fixed)
        self.viewport().update()

    def _on_cursor_position_changed(self) -> None:
        """Rehighlight lines and regions when the cursor moves between lines or across syntax boundaries."""
        cursor = self.textCursor()
        new_block = cursor.block()
        new_block_num = new_block.blockNumber()
        new_pos_in_block = cursor.positionInBlock()

        # Prevent caret from ever resting strictly inside invisible HTML color/mark tags
        if not cursor.hasSelection() and not self._applying_undo_redo and not self._resetting_text:
            b_text = new_block.text()
            if "<" in b_text or "mark" in b_text or "span" in b_text:
                # Remove empty tag pairs automatically
                empty_m = re.search(r"<{0,1}(?:mark|span|u)[^>]*>\s*</{0,1}(?:mark|span|u)>", b_text, re.IGNORECASE)
                if empty_m:
                    es, ee = empty_m.span()
                    clean_c = QTextCursor(self.document())
                    clean_c.setPosition(new_block.position() + es)
                    clean_c.setPosition(new_block.position() + ee, QTextCursor.MoveMode.KeepAnchor)
                    self._cleaning_empty_tag = True
                    try:
                        clean_c.removeSelectedText()
                    finally:
                        self._cleaning_empty_tag = False
                    b_text = new_block.text()
                    new_pos_in_block = self.textCursor().positionInBlock()

                for tm in re.finditer(r"<{0,1}(?:mark|span|u|/mark|/span|/u)[^>]*>", b_text, re.IGNORECASE):
                    ts, te = tm.span()
                    if ts < new_pos_in_block < te:
                        target_p = te if (new_pos_in_block - ts >= te - new_pos_in_block) else ts
                        snap_c = QTextCursor(cursor)
                        snap_c.setPosition(new_block.position() + target_p)
                        self.setTextCursor(snap_c)
                        return

        if not self._applying_undo_redo and not self._resetting_text and not self._pending_text_mutation:
            cur_now = self.textCursor()
            self.undo_manager.update_cursor(cur_now.anchor(), cur_now.position())

        old_block_num = self.highlighter.active_block_number
        old_pos_in_block = getattr(self.highlighter, "cursor_pos_in_block", -1)

        block_changed = new_block_num != old_block_num
        self.highlighter.active_block_number = new_block_num
        self.highlighter.cursor_pos_in_block = new_pos_in_block

        if block_changed:
            dirty_region_blocks: Set[int] = set()
            for cr in self.highlighter.code_regions:
                was_in = cr.start_block <= old_block_num <= cr.end_block
                is_in = cr.start_block <= new_block_num <= cr.end_block
                if was_in != is_in:
                    dirty_region_blocks.update(range(cr.start_block, cr.end_block + 1))
            for vr in self.highlighter.video_regions:
                was_in = vr.start_block <= old_block_num <= vr.end_block
                is_in = vr.start_block <= new_block_num <= vr.end_block
                if was_in != is_in:
                    dirty_region_blocks.update(range(vr.start_block, vr.end_block + 1))
            for ir in self.highlighter.image_regions:
                was_in = ir.start_block <= old_block_num <= ir.end_block
                is_in = ir.start_block <= new_block_num <= ir.end_block
                if was_in != is_in:
                    dirty_region_blocks.update(range(ir.start_block, ir.end_block + 1))
            if dirty_region_blocks:
                self._schedule_margin_update(blocks=dirty_region_blocks)

            changed = self.highlighter.update_active_modes()
            changed.add(old_block_num)
            changed.add(new_block_num)
            for b_num in changed:
                b = self.document().findBlockByNumber(b_num)
                if b.isValid():
                    self.highlighter.rehighlightBlock(b)
        else:
            if new_pos_in_block != old_pos_in_block:
                self.highlighter.rehighlightBlock(new_block)

        self.viewport().update()

    def _placeholder_target_block(self, cur: QTextCursor, view_mode: str) -> Optional[QTextBlock]:
        """Return the block where the body placeholder should be painted, or None."""
        if not self._body_placeholder or view_mode == "read":
            return None
        if self.document().characterCount() <= 1:
            return self.document().firstBlock()
        if not self.hasFocus() or cur.hasSelection() or self.isReadOnly():
            return None
        block = cur.block()
        if not block.isValid() or block.text() or block.userState() == 1:
            return None
        if block.blockNumber() in self.highlighter._block_modes:
            return None
        return block

    def paintEvent(self, event: QPaintEvent) -> None:
        """Paint editor text, vector checkboxes, styled tables, math equations, and mermaid diagrams."""
        super().paintEvent(event)

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        view_mode = getattr(self, "view_mode", "live")
        active_bn = -1 if view_mode == "read" else self.highlighter.active_block_number
        vp_height = self.viewport().height()
        vp_width = self.viewport().width()
        pal = get_active_palette()

        cur = self.textCursor()
        ph_block = self._placeholder_target_block(cur, view_mode)
        if ph_block is not None:
            ph_cur = QTextCursor(ph_block)
            c_rect = self.cursorRect(ph_cur)
            if c_rect.bottom() >= 0 and c_rect.top() <= vp_height:
                painter.save()
                painter.setFont(self.font())
                painter.setPen(QColor(pal.text_muted))
                ph_rect = QRect(
                    c_rect.left(),
                    c_rect.top(),
                    max(100, vp_width - c_rect.left() - 16),
                    max(c_rect.height(), self.fontMetrics().height()),
                )
                painter.drawText(
                    ph_rect,
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    self._body_placeholder,
                )
                painter.restore()
        has_sel = cur.hasSelection()
        sel_start = cur.selectionStart() if has_sel else -1
        sel_end = cur.selectionEnd() if has_sel else -1
        sel_start_b = self.document().findBlock(sel_start).blockNumber() if has_sel else -1
        sel_end_b = self.document().findBlock(sel_end).blockNumber() if has_sel else -1
        sel_bg_color = QColor(get_active_palette().selection_bg)

        self._rendered_block_rects.clear()
        self._table_action_rects.clear()
        self._table_col_handle_rect = None
        self._math_edit_btn_rects.clear()
        if view_mode == "source":
            self._image_card_rects.clear()
            self._video_card_rects.clear()
            self._date_card_rects.clear()
            painter.end()
            return

        # 1. Render Tables (always rendered in live and read modes for MS Word-style cell editing)
        for tr in self.highlighter.table_regions:
            b_top = self.document().findBlockByNumber(tr.start_block)
            b_bot = self.document().findBlockByNumber(tr.end_block)
            if not (b_top.isValid() and b_bot.isValid()):
                continue

            r_top = self.cursorRect(QTextCursor(b_top))
            r_bot = self.cursorRect(QTextCursor(b_bot))
            if r_top.top() > vp_height or r_bot.bottom() < 0:
                continue

            avail_w = max(100.0, float(vp_width - r_top.left() - 28))
            table_rect = QRectF(float(r_top.left()), float(r_top.top()), avail_w, float(r_bot.bottom() - r_top.top()))
            self._rendered_block_rects.append((tr.start_block, tr.end_block, table_rect))
            scroll_x = self._table_scroll_x.get(tr.start_block, 0.0)
            render_table(painter, table_rect, tr, self.font(), scroll_x=scroll_x)

            if has_sel and (tr.start_block <= sel_end_b and tr.end_block >= sel_start_b):
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(pal.accent), 1.2))
                sel_fill = QColor(pal.selection_bg)
                sel_fill.setAlpha(120)
                painter.setBrush(QBrush(sel_fill))
                painter.drawRoundedRect(table_rect, 6.0, 6.0)
                painter.restore()

            if view_mode == "live" and (
                self._hovered_table_block == tr.start_block
                or (self._table_col_drag is not None and self._table_col_drag[0] == tr.start_block)
            ):
                # Column drag handle pill ('::::') and outline on hovered/dragged column
                active_col: Optional[int] = None
                if self._table_col_drag is not None and self._table_col_drag[0] == tr.start_block:
                    active_col = self._table_col_drag[1]
                elif self._hovered_table_col is not None and self._hovered_table_col[0] == tr.start_block:
                    active_col = self._hovered_table_col[1]

                if active_col is not None and 0 <= active_col < len(tr.headers):
                    _, col_widths = get_table_column_widths(tr, self.font(), table_rect.width())
                    col_x = table_rect.left() - scroll_x + sum(col_widths[:active_col])
                    col_w = col_widths[active_col]
                    col_rect = QRectF(col_x, table_rect.top(), col_w, table_rect.height()).intersected(table_rect)
                    if col_rect.width() > 8.0:
                        painter.save()
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                        painter.setPen(QPen(QColor(pal.accent), 1.6))
                        painter.setBrush(Qt.BrushStyle.NoBrush)
                        painter.drawRoundedRect(col_rect, 4.0, 4.0)

                        handle_w = min(44.0, max(22.0, col_rect.width() - 8.0))
                        handle_h = 13.0
                        handle_rect = QRectF(
                            col_rect.center().x() - handle_w / 2.0,
                            table_rect.top() - handle_h + 1.0,
                            handle_w,
                            handle_h,
                        )
                        self._table_col_handle_rect = handle_rect
                        painter.setPen(Qt.PenStyle.NoPen)
                        painter.setBrush(QBrush(QColor(pal.accent)))
                        painter.drawRoundedRect(handle_rect, 4.0, 4.0)
                        # Six-dot horizontal grip icon
                        painter.setBrush(QBrush(QColor("#ffffff")))
                        cx, cy = handle_rect.center().x(), handle_rect.center().y()
                        for dx in (-4.0, 0.0, 4.0):
                            for dy in (-2.0, 2.0):
                                painter.drawEllipse(QPointF(cx + dx, cy + dy), 1.1, 1.1)

                        # Live drop-target vertical line during column drag
                        if self._table_col_drag is not None and self._table_col_drag[0] == tr.start_block:
                            _, src_c, dst_c, _ = self._table_col_drag
                            if dst_c != src_c:
                                edge_idx = dst_c + 1 if dst_c > src_c else dst_c
                                drop_x = table_rect.left() - scroll_x + sum(col_widths[:edge_idx])
                                painter.setPen(QPen(QColor(pal.accent), 3.0))
                                painter.drawLine(
                                    QPointF(drop_x, table_rect.top()),
                                    QPointF(drop_x, table_rect.bottom()),
                                )
                        painter.restore()

                col_btn, row_btn = self._get_table_add_button_rects(table_rect)
                visible_edges = self._hovered_table_edges.get(tr.start_block, set())
                for act_name, edge_key, b_rect in (
                    ("add_col", "right", col_btn),
                    ("add_row", "bottom", row_btn),
                ):
                    is_act_hover = self._hovered_table_action == (tr.start_block, act_name)
                    if edge_key not in visible_edges and not is_act_hover:
                        continue
                    self._table_action_rects[(tr.start_block, act_name)] = b_rect
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(QPen(QColor(pal.accent if is_act_hover else pal.border_strong), 1.1))
                    painter.setBrush(QBrush(QColor(pal.accent if is_act_hover else pal.bg_surface)))
                    painter.drawRoundedRect(b_rect, 5.0, 5.0)
                    painter.setPen(QPen(QColor("#ffffff" if is_act_hover else pal.text_secondary), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                    cx, cy = b_rect.center().x(), b_rect.center().y()
                    arm = 4.0
                    painter.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
                    painter.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))
                    painter.restore()

        # 2. Render Display Math ($$ ... $$) — live preview below active source, or rendered card when inactive
        if self.render_latex:
            for mr in self.highlighter.math_regions:
                b_top = self.document().findBlockByNumber(mr.start_block)
                b_bot = self.document().findBlockByNumber(mr.end_block)
                if not (b_top.isValid() and b_bot.isValid()):
                    continue

                r_top = self.cursorRect(QTextCursor(b_top))
                r_bot = self.cursorRect(QTextCursor(b_bot))
                if r_top.top() > vp_height or r_bot.bottom() < -200:
                    continue

                pix = render_math_to_pixmap(mr.latex, font_size=19.0, display_mode=True)
                log_w = pix.width() / pix.devicePixelRatio()
                log_h = pix.height() / pix.devicePixelRatio()
                card_w = float(max(120.0, vp_width - r_top.left() - 28))

                if mr.start_block <= active_bn <= mr.end_block:
                    # Active editing: keep source editable above and render live equation preview below
                    if view_mode == "live":
                        preview_top = float(r_bot.bottom()) + 8.0
                        px = float(r_top.left()) + max(0.0, (card_w - log_w) / 2.0)
                        painter.drawPixmap(QPointF(px, preview_top), pix)
                    continue

                if r_bot.bottom() < 0:
                    continue

                math_rect = QRectF(float(r_top.left()), float(r_top.top()), card_w, float(r_bot.bottom() - r_top.top()))
                self._rendered_block_rects.append((mr.start_block, mr.end_block, math_rect))

                px = math_rect.left() + max(0.0, (math_rect.width() - log_w) / 2.0)
                py = math_rect.top() + max(0.0, (math_rect.height() - log_h) / 2.0)
                painter.drawPixmap(QPointF(px, py), pix)

                if view_mode == "live" and self._hovered_math_block == mr.start_block:
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(QPen(QColor(pal.border_strong), 1.0))
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    painter.drawRoundedRect(math_rect, 6.0, 6.0)
                    btn_r = QRectF(math_rect.right() - 28.0, math_rect.top() + 4.0, 24.0, 20.0)
                    self._math_edit_btn_rects[mr.start_block] = btn_r
                    painter.setPen(Qt.PenStyle.NoPen)
                    painter.setBrush(QBrush(QColor(pal.bg_hover)))
                    painter.drawRoundedRect(btn_r, 4.0, 4.0)
                    b_font = QFont("DejaVu Sans Mono", -1)
                    b_font.setPixelSize(10)
                    b_font.setWeight(QFont.Weight.Bold)
                    painter.setFont(b_font)
                    painter.setPen(QColor(pal.text_secondary))
                    painter.drawText(btn_r, int(Qt.AlignmentFlag.AlignCenter), "</>")
                    painter.restore()

                if has_sel and (mr.start_block <= sel_end_b and mr.end_block >= sel_start_b):
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(QPen(QColor(pal.accent), 1.2))
                    sel_fill = QColor(pal.selection_bg)
                    sel_fill.setAlpha(120)
                    painter.setBrush(QBrush(sel_fill))
                    painter.drawRoundedRect(math_rect, 6.0, 6.0)
                    painter.restore()

        # 3. Render Inactive Mermaid Diagrams (```mermaid ... ```)
        if self.render_mermaid:
            for mmd in self.highlighter.mermaid_regions:
                if mmd.start_block <= active_bn <= mmd.end_block:
                    continue
                b_top = self.document().findBlockByNumber(mmd.start_block)
                b_bot = self.document().findBlockByNumber(mmd.end_block)
                if not (b_top.isValid() and b_bot.isValid()):
                    continue

                r_top = self.cursorRect(QTextCursor(b_top))
                r_bot = self.cursorRect(QTextCursor(b_bot))
                if r_top.top() > vp_height or r_bot.bottom() < 0:
                    continue

                mmd_rect = QRectF(float(r_top.left()), float(r_top.top()), float(vp_width - r_top.left() - 28), float(r_bot.bottom() - r_top.top()))
                self._rendered_block_rects.append((mmd.start_block, mmd.end_block, mmd_rect))

                pix = render_mermaid_to_pixmap(mmd.source)
                log_w = pix.width() / pix.devicePixelRatio()
                log_h = pix.height() / pix.devicePixelRatio()
                px = mmd_rect.left() + max(0.0, (mmd_rect.width() - log_w) / 2.0)
                py = mmd_rect.top() + max(0.0, (mmd_rect.height() - log_h) / 2.0)
                painter.drawPixmap(QPointF(px, py), pix)

                if has_sel and (mmd.start_block <= sel_end_b and mmd.end_block >= sel_start_b):
                    painter.save()
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                    painter.setPen(QPen(QColor(pal.accent), 1.2))
                    sel_fill = QColor(pal.selection_bg)
                    sel_fill.setAlpha(120)
                    painter.setBrush(QBrush(sel_fill))
                    painter.drawRoundedRect(mmd_rect, 6.0, 6.0)
                    painter.restore()

        # 4. Render Code Cards (always rendered in live and read modes)
        for cr in self.highlighter.code_regions:
            card_rect = self._get_code_card_rect(cr)
            if card_rect is None:
                continue

            if card_rect.top() > vp_height or card_rect.bottom() < 0:
                continue

            self._rendered_block_rects.append((cr.start_block, cr.end_block, card_rect))
            scroll_x = self._code_scroll_x.get(cr.start_block, 0.0)
            is_copied = self._copied_code_block == cr.start_block
            is_copy_hovered = self._hovered_copy_btn == cr.start_block
            is_edit_hovered = self._hovered_edit_btn == cr.start_block
            render_code_card(
                painter,
                card_rect,
                cr,
                scroll_x=scroll_x,
                is_copied=is_copied,
                is_copy_hovered=is_copy_hovered,
                is_edit_hovered=is_edit_hovered,
                show_line_numbers=self.code_line_numbers,
                ui_scale=getattr(self, "ui_scale", 1.0),
            )

            if has_sel and (cr.start_block <= sel_end_b and cr.end_block >= sel_start_b):
                scale = getattr(self, "ui_scale", 1.0)
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(pal.accent), 1.2))
                sel_fill = QColor(pal.selection_bg)
                sel_fill.setAlpha(120)
                painter.setBrush(QBrush(sel_fill))
                corner_r = round(8.0 * scale, 1)
                painter.drawRoundedRect(card_rect, corner_r, corner_r)
                painter.restore()

        # 4.5. Render Date Cards (@date(...)) — keep card intact even when caret is on this line
        self._date_card_rects.clear()
        scale = getattr(self, "ui_scale", 1.0)
        card_h = round(52.0 * scale)
        for b_num, target_date in self.highlighter.date_blocks.items():
            b = self.document().findBlockByNumber(b_num)
            if not b.isValid():
                continue
            c = QTextCursor(b)
            r = self.cursorRect(c)
            if r.top() > vp_height or r.bottom() < 0:
                continue

            card_top = float(r.top()) + max(0.0, (float(r.height()) - card_h) / 2.0)
            avail_w = max(160.0, float(vp_width - r.left() - 28.0))
            card_rect = QRectF(float(r.left()), card_top, avail_w, card_h)
            self._date_card_rects[b_num] = (card_rect, target_date)
            self._rendered_block_rects.append((b_num, b_num, card_rect))
            is_hovered = self._hovered_date_block == b_num
            render_date_card(
                painter,
                card_rect,
                target_date,
                ui_scale=scale,
                is_hovered=is_hovered,
                has_focus=(b_num == active_bn),
            )

            if has_sel and (sel_start_b <= b_num <= sel_end_b):
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(pal.accent), 1.2))
                sel_fill = QColor(pal.selection_bg)
                sel_fill.setAlpha(120)
                painter.setBrush(QBrush(sel_fill))
                corner_r = round(10.0 * scale, 1)
                painter.drawRoundedRect(card_rect, corner_r, corner_r)
                painter.restore()

        # 4.6. Render Inactive YouTube Video Cards
        self._video_card_rects.clear()
        cache_mgr = YouTubeCacheManager.instance()
        doc_layout = self.document().documentLayout()
        scroll_y = float(self.verticalScrollBar().value())
        for vr in self.highlighter.video_regions:
            if vr.start_block <= active_bn <= vr.end_block:
                continue
            b_top = self.document().findBlockByNumber(vr.start_block)
            b_bot = self.document().findBlockByNumber(vr.end_block)
            if not (b_top.isValid() and b_bot.isValid()):
                continue

            top_doc_rect = doc_layout.blockBoundingRect(b_top)
            block_vp_top = float(top_doc_rect.top()) - scroll_y
            r_top = self.cursorRect(QTextCursor(b_top))

            avail_w = max(200.0, float(vp_width - r_top.left() - round(16.0 * scale)))
            card_w, card_h = get_video_card_dimensions(avail_w, ui_scale=scale)
            card_top = block_vp_top + round(6.0 * scale)
            card_rect = QRectF(float(r_top.left()), card_top, card_w, card_h)

            if card_rect.top() > vp_height or card_rect.bottom() < 0:
                continue
            self._video_card_rects[vr.start_block] = (card_rect, vr)
            self._rendered_block_rects.append((vr.start_block, vr.end_block, card_rect))

            pix = cache_mgr.get_thumbnail(vr.video_id)
            title, author = cache_mgr.get_metadata(vr.video_id)
            is_hovered = self._hovered_video_block == vr.start_block
            is_play_hovered = self._hovered_video_play == vr.start_block
            render_video_card(
                painter,
                card_rect,
                vr.video_id,
                pix,
                title=title,
                author=author,
                is_hovered=is_hovered,
                is_play_hovered=is_play_hovered,
                ui_scale=scale,
            )

            if has_sel and (vr.start_block <= sel_end_b and vr.end_block >= sel_start_b):
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(pal.accent), 1.2))
                sel_fill = QColor(pal.selection_bg)
                sel_fill.setAlpha(120)
                painter.setBrush(QBrush(sel_fill))
                corner_r = round(10.0 * scale, 1)
                painter.drawRoundedRect(card_rect, corner_r, corner_r)
                painter.restore()

        # 4.8 Render Inactive Markdown Image Previews (![alt](path))
        self._image_card_rects.clear()
        self._image_edit_btn_rects.clear()
        expanded_imgs = getattr(self.highlighter, "expanded_image_blocks", set())
        mismatched_card_blocks: Set[int] = set()
        for ir in self.highlighter.image_regions:
            if view_mode == "live" and ir.start_block in expanded_imgs:
                b_img_src = self.document().findBlockByNumber(ir.start_block)
                if b_img_src.isValid():
                    src_rect = doc_layout.blockBoundingRect(b_img_src)
                    src_top = float(src_rect.top()) - scroll_y
                    if -40.0 <= src_top <= vp_height:
                        btn_w = round(54.0 * scale)
                        btn_h = round(20.0 * scale)
                        btn_x = max(4.0, vp_width - btn_w - round(8.0 * scale))
                        btn_y = max(2.0, src_top + round(2.0 * scale))
                        btn_r = QRectF(btn_x, btn_y, float(btn_w), float(btn_h))
                        self._image_edit_btn_rects[ir.start_block] = btn_r
                        painter.save()
                        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                        painter.setPen(QPen(QColor(pal.border_strong), 1.0))
                        painter.setBrush(QBrush(QColor(pal.bg_card)))
                        painter.drawRoundedRect(btn_r, 4.0, 4.0)
                        b_font = QFont(self.font())
                        b_font.setPixelSize(max(9, int(round(10 * scale))))
                        b_font.setWeight(QFont.Weight.DemiBold)
                        painter.setFont(b_font)
                        painter.setPen(QColor(pal.text_secondary))
                        painter.drawText(btn_r, int(Qt.AlignmentFlag.AlignCenter), "Preview")
                        painter.restore()
                continue
            b_img = self.document().findBlockByNumber(ir.start_block)
            if not b_img.isValid():
                continue

            top_doc_rect = doc_layout.blockBoundingRect(b_img)
            block_vp_top = float(top_doc_rect.top()) - scroll_y
            r_top = self.cursorRect(QTextCursor(b_img))

            avail_w = max(200.0, float(vp_width - r_top.left() - round(16.0 * scale)))
            pix = get_cached_image_pixmap(
                ir.raw_src,
                note_dir=self._note_dir,
                root_dir=self._vault_root,
            )
            is_resizing = (
                self._image_resize_drag is not None
                and self._image_resize_drag[0] == ir.start_block
            )
            custom_w: Optional[float] = self._image_resize_drag[3] if is_resizing else ir.custom_width
            custom_h: Optional[float] = None if is_resizing else ir.custom_height
            img_w, img_h = get_image_card_dimensions(
                pix,
                avail_w,
                ui_scale=scale,
                custom_width=custom_w,
                custom_height=custom_h,
            )
            expected_h = float(img_h + round(12.0 * scale))
            img_bf = b_img.blockFormat()
            if (
                not is_resizing
                and (
                    img_bf.lineHeightType() != QTextBlockFormat.LineHeightTypes.FixedHeight.value
                    or abs(img_bf.lineHeight() - expected_h) > 1.0
                )
            ):
                mismatched_card_blocks.add(ir.start_block)
            img_top = block_vp_top + round(6.0 * scale)
            img_rect = QRectF(float(r_top.left()), img_top, img_w, img_h)

            if img_rect.top() > vp_height or img_rect.bottom() < 0:
                continue
            self._image_card_rects[ir.start_block] = (img_rect, ir)
            self._rendered_block_rects.append((ir.start_block, ir.end_block, img_rect))
            render_image_card(
                painter,
                img_rect,
                pix,
                ir.alt_text,
                ir.raw_src,
                ui_scale=scale,
                show_resize_handle=(is_resizing or self._hovered_image_block == ir.start_block),
                active_width_badge=(int(round(self._image_resize_drag[3])) if is_resizing else None),
            )

            if view_mode == "live" and self._hovered_image_block == ir.start_block:
                btn_w = round(26.0 * scale)
                btn_h = round(22.0 * scale)
                btn_x = img_rect.right() - btn_w - round(6.0 * scale)
                btn_y = img_rect.top() + round(6.0 * scale)
                btn_r = QRectF(btn_x, btn_y, float(btn_w), float(btn_h))
                self._image_edit_btn_rects[ir.start_block] = btn_r
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(pal.border_strong), 1.0))
                painter.setBrush(QBrush(QColor(pal.bg_card)))
                painter.drawRoundedRect(btn_r, 4.0, 4.0)
                b_font = QFont("DejaVu Sans Mono", -1)
                b_font.setPixelSize(max(9, int(round(10 * scale))))
                b_font.setWeight(QFont.Weight.Bold)
                painter.setFont(b_font)
                painter.setPen(QColor(pal.text_secondary))
                painter.drawText(btn_r, int(Qt.AlignmentFlag.AlignCenter), "</>")
                painter.restore()

            if has_sel and (ir.start_block <= sel_end_b and ir.end_block >= sel_start_b):
                painter.save()
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor(pal.accent), 1.2))
                sel_fill = QColor(pal.selection_bg)
                sel_fill.setAlpha(120)
                painter.setBrush(QBrush(sel_fill))
                corner_r = round(8.0 * scale, 1)
                painter.drawRoundedRect(img_rect, corner_r, corner_r)
                painter.restore()

        if (
            mismatched_card_blocks
            and not self._updating_margins
            and not self._margin_timer.isActive()
        ):
            self._schedule_margin_update(blocks=mismatched_card_blocks)

        # 5. Render Checkboxes, Inactive Bullets & Inactive Inline Math ($...$)
        # Start strictly from the first visible block in the viewport for O(viewport) performance
        first_cursor = self.cursorForPosition(QPoint(0, 0))
        block = first_cursor.block()
        while block.isValid():
            b_num = block.blockNumber()
            c = QTextCursor(block)
            b_rect = self.cursorRect(c)
            if b_rect.top() > vp_height:
                break

            text = block.text()

            # Horizontal rule (draw clean vector divider line on inactive blocks)
            if HR_RE.match(text):
                if b_rect.bottom() >= 0 and b_num != active_bn:
                    line_y = float(b_rect.top()) + float(b_rect.height()) / 2.0
                    painter.setPen(QPen(QColor("#48484a"), 1.2))
                    painter.drawLine(QPointF(float(b_rect.left()), line_y), QPointF(float(vp_width - 24.0), line_y))

            # Blockquote vertical accent bars (continuous across quote lines, including nested code/math)
            if ">" in text:
                qm_bar = QUOTE_RE.match(text)
                if qm_bar:
                    prefix_bar = qm_bar.group(1)
                    level_bar = prefix_bar.count(">")
                    if level_bar > 0:
                        top_y = float(b_rect.top())
                        bot_y = float(b_rect.bottom())

                        if bot_y >= 0 and top_y <= vp_height:
                            painter.save()
                            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                            target_m = level_bar * 18.0 + 8.0
                            base_x = float(b_rect.left()) - target_m + 4.0
                            prev_b = block.previous()
                            prev_qm = QUOTE_RE.match(prev_b.text()) if prev_b.isValid() else None
                            next_b = block.next()
                            next_qm = QUOTE_RE.match(next_b.text()) if next_b.isValid() else None
                            prev_bot = float(self.cursorRect(QTextCursor(prev_b)).bottom()) if prev_b.isValid() else top_y
                            next_top = float(self.cursorRect(QTextCursor(next_b)).top()) if next_b.isValid() else bot_y
                            bar_color = QColor(pal.border_strong if pal.name == "light" else "#545462")

                            for lvl in range(level_bar):
                                bx = base_x + lvl * 18.0
                                connects_prev = bool(prev_qm and prev_qm.group(1).count(">") > lvl)
                                connects_next = bool(next_qm and next_qm.group(1).count(">") > lvl)

                                pen = QPen(bar_color, 2.6)
                                if not (connects_prev and connects_next):
                                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                                painter.setPen(pen)
                                y1 = min(top_y, prev_bot) - 1.0 if connects_prev else top_y + 2.0
                                y2 = max(bot_y, next_top) + 1.0 if connects_next else bot_y - 2.0
                                painter.drawLine(QPointF(bx, y1), QPointF(bx, y2))
                            painter.restore()

            # HTML <kbd> Keycaps (inactive lines, outside code blocks)
            if "<kbd>" in text.lower() and b_num != active_bn and block.userState() != 1:
                for km in HTML_KBD_RE.finditer(text):
                    c_s = QTextCursor(block)
                    c_s.setPosition(block.position() + km.start(2))
                    c_e = QTextCursor(block)
                    c_e.setPosition(block.position() + km.end(2))
                    r_s = self.cursorRect(c_s)
                    r_e = self.cursorRect(c_e)
                    if r_s.bottom() >= 0 and r_s.top() <= vp_height:
                        kw = float(r_e.left() - r_s.left())
                        if kw > 0:
                            k_rect = QRectF(float(r_s.left()) - 4.0, float(r_s.top()) + 1.5, kw + 8.0, float(r_s.height()) - 3.0)
                            painter.save()
                            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                            pal = get_active_palette()
                            # 3D Bottom shadow edge
                            painter.setPen(QPen(QColor(pal.border_strong), 1.2))
                            painter.setBrush(QBrush(QColor(pal.bg_input)))
                            painter.drawRoundedRect(k_rect, 4.0, 4.0)
                            # Top keycap face
                            top_rect = QRectF(k_rect.left(), k_rect.top(), k_rect.width(), k_rect.height() - 1.8)
                            painter.setPen(QPen(QColor(pal.border_strong), 1.0))
                            painter.setBrush(QBrush(QColor(pal.bg_surface)))
                            painter.drawRoundedRect(top_rect, 3.5, 3.5)
                            # Key text
                            kf = QFont("Cantarell", -1)
                            kf.setPixelSize(12)
                            kf.setWeight(QFont.Weight.Bold)
                            painter.setFont(kf)
                            painter.setPen(QColor(pal.text_primary))
                            painter.drawText(top_rect, int(Qt.AlignmentFlag.AlignCenter), km.group(2))
                            painter.restore()

            # Checkbox (never paint inside a code block or in source mode)
            if view_mode != "source" and block.userState() != 1:
                match = CHECKBOX_PATTERN.match(text)
                if match:
                    indent, full_prefix, status, _ = match.groups()
                    c_cb = QTextCursor(block)
                    c_cb.setPosition(block.position() + len(indent))
                    rect = self.cursorRect(c_cb)
                    if rect.bottom() >= 0:
                        p_start = block.position() + len(indent)
                        p_end = p_start + len(full_prefix)
                        is_sel = has_sel and (p_start < sel_end and p_end > sel_start)
                        if is_sel:
                            c_end = QTextCursor(block)
                            c_end.setPosition(p_end)
                            r_end = self.cursorRect(c_end)
                            prefix_rect = QRectF(float(rect.left()), float(rect.top()), max(0.0, float(r_end.left() - rect.left())), float(rect.height()))
                            painter.fillRect(prefix_rect, sel_bg_color)
                        self._draw_checkbox(painter, rect, status.lower() == "x")
                else:
                    qm = QUOTE_RE.match(text)
                    if qm:
                        prefix_q = qm.group(1)
                        inner_cb = CHECKBOX_PATTERN.match(text[len(prefix_q):])
                        if inner_cb:
                            indent, inner_prefix, status, _ = inner_cb.groups()
                            p_start = block.position() + len(prefix_q) + len(indent)
                            p_end = p_start + len(inner_prefix)
                            is_sel = has_sel and (p_start < sel_end and p_end > sel_start)
                            c_cb = QTextCursor(block)
                            c_cb.setPosition(p_start)
                            rect = self.cursorRect(c_cb)
                            if rect.bottom() >= 0:
                                if is_sel:
                                    c_end = QTextCursor(block)
                                    c_end.setPosition(p_end)
                                    r_end = self.cursorRect(c_end)
                                    prefix_rect = QRectF(float(rect.left()), float(rect.top()), max(0.0, float(r_end.left() - rect.left())), float(rect.height()))
                                    painter.fillRect(prefix_rect, sel_bg_color)
                                self._draw_checkbox(painter, rect, status.lower() == "x")

            # Bullet list item vector rendering (renders when block is inactive OR caret is in content)
            if (
                view_mode != "source"
                and block.userState() != 1
                and b_num not in self.highlighter._block_modes
            ):
                if not CHECKBOX_PATTERN.match(text):
                    lm = LIST_RE.match(text)
                    if lm:
                        indent, marker, space, _ = lm.groups()
                        if marker in ("-", "*", "+"):
                            prefix_len = len(indent) + len(marker) + len(space)
                            should_draw_bullet = (
                                b_num != active_bn
                                or getattr(self.highlighter, "cursor_pos_in_block", -1) >= prefix_len
                            )
                            if should_draw_bullet:
                                c_bl = QTextCursor(block)
                                c_bl.setPosition(block.position() + len(indent))
                                rect = self.cursorRect(c_bl)
                                if rect.bottom() >= 0:
                                    p_start = block.position() + len(indent)
                                    p_end = p_start + len(marker) + len(space)
                                    is_sel = has_sel and (p_start < sel_end and p_end > sel_start)
                                    if is_sel:
                                        c_end = QTextCursor(block)
                                        c_end.setPosition(p_end)
                                        r_end = self.cursorRect(c_end)
                                        prefix_rect = QRectF(float(rect.left()), float(rect.top()), max(0.0, float(r_end.left() - rect.left())), float(rect.height()))
                                        painter.fillRect(prefix_rect, sel_bg_color)
                                    self._draw_bullet(painter, rect, len(indent))
                    else:
                        qm = QUOTE_RE.match(text)
                        if qm:
                            prefix = qm.group(1)
                            inner_text = text[len(prefix):]
                            if not CHECKBOX_PATTERN.match(inner_text):
                                ilm = LIST_RE.match(inner_text)
                                if ilm:
                                    l_indent, l_marker, l_sp, _ = ilm.groups()
                                    if l_marker in ("-", "*", "+"):
                                        prefix_len = len(prefix) + len(l_indent) + len(l_marker) + len(l_sp)
                                        should_draw_bullet = (
                                            b_num != active_bn
                                            or getattr(self.highlighter, "cursor_pos_in_block", -1) >= prefix_len
                                        )
                                        if should_draw_bullet:
                                            c_bl = QTextCursor(block)
                                            c_bl.setPosition(block.position() + len(prefix) + len(l_indent))
                                            rect = self.cursorRect(c_bl)
                                            if rect.bottom() >= 0:
                                                p_start = block.position() + len(prefix) + len(l_indent)
                                                p_end = p_start + len(l_marker) + len(l_sp)
                                                is_sel = has_sel and (p_start < sel_end and p_end > sel_start)
                                                if is_sel:
                                                    c_end = QTextCursor(block)
                                                    c_end.setPosition(p_end)
                                                    r_end = self.cursorRect(c_end)
                                                    prefix_rect = QRectF(float(rect.left()), float(rect.top()), max(0.0, float(r_end.left() - rect.left())), float(rect.height()))
                                                    painter.fillRect(prefix_rect, sel_bg_color)
                                                self._draw_bullet(painter, rect, len(l_indent))

            # Inline Math on inactive regular blocks (never inside tables or code blocks)
            if (
                self.render_latex
                and b_num != active_bn
                and block.userState() != 1
                and b_num not in self.highlighter._block_modes
                and ("$" in text or "\\(" in text)
            ):
                for m in INLINE_MATH_RE.finditer(text):
                    expr = m.group(1) if m.group(1) is not None else m.group(2)
                    c_m = QTextCursor(block)
                    c_m.setPosition(block.position() + m.start())
                    rect = self.cursorRect(c_m)
                    if rect.bottom() >= 0:
                        pix = render_math_to_pixmap(expr, font_size=15.0, display_mode=False)
                        log_h = pix.height() / pix.devicePixelRatio()
                        py = float(rect.top()) + (rect.height() - log_h) / 2.0
                        painter.drawPixmap(QPointF(float(rect.left()), py), pix)

            block = block.next()

        painter.end()

    def _draw_bullet(self, painter: QPainter, cursor_rect: QRect, indent_len: int) -> None:
        """Draw an Apple Notes-style vector bullet glyph (dot, ring, or square) scaled with ui_scale."""
        scale = getattr(self, "ui_scale", 1.0)
        level = max(0, indent_len // 2)
        cx = float(cursor_rect.left()) + 10.0 * scale
        cy = float(cursor_rect.top()) + float(cursor_rect.height()) / 2.0
        accent_c = QColor(get_active_palette().accent)

        if level == 0:
            # Level 0: Solid circular bullet
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(accent_c))
            dot_r = max(1.5, round(3.0 * scale, 1))
            painter.drawEllipse(QPointF(cx, cy), dot_r, dot_r)
        elif level == 1:
            # Level 1: Open ring bullet
            pen = QPen(accent_c, max(1.0, round(1.6 * scale, 1)))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            ring_r = max(1.5, round(2.7 * scale, 1))
            painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)
        else:
            # Level 2+: Solid square bullet
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(accent_c))
            sq = max(2.5, round(4.8 * scale, 1))
            painter.drawRect(QRectF(cx - sq / 2.0, cy - sq / 2.0, sq, sq))

    def _draw_checkbox(self, painter: QPainter, cursor_rect: QRect, is_checked: bool) -> None:
        """Draw a rounded checkbox and vector tick mark scaled with ui_scale."""
        scale = getattr(self, "ui_scale", 1.0)
        box_size = round(14.0 * scale)
        box_x = float(cursor_rect.left()) + round(3.0 * scale)
        box_y = float(cursor_rect.top()) + (cursor_rect.height() - box_size) / 2.0
        box_rect = QRectF(box_x, box_y, box_size, box_size)
        radius = round(3.5 * scale, 1)

        if is_checked:
            accent_c = QColor(get_active_palette().accent)
            painter.setPen(QPen(accent_c, max(1.0, round(1.5 * scale, 1))))
            painter.setBrush(QBrush(accent_c))
            painter.drawRoundedRect(box_rect, radius, radius)

            tick_color = QColor("#1c1c1e") if accent_c.lightness() >= 140 else QColor("#ffffff")
            check_pen = QPen(tick_color, max(1.0, round(1.9 * scale, 1)))
            check_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            check_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(check_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            path.moveTo(box_x + 3.2 * scale, box_y + 7.2 * scale)
            path.lineTo(box_x + 5.9 * scale, box_y + 9.9 * scale)
            path.lineTo(box_x + 10.8 * scale, box_y + 4.3 * scale)
            painter.drawPath(path)
        else:
            pal = get_active_palette()
            cb_border = "#787880" if pal.is_dark else pal.text_dim
            cb_fill = "#262629" if pal.is_dark else pal.bg_input
            painter.setPen(QPen(QColor(cb_border), max(1.0, round(1.5 * scale, 1))))
            painter.setBrush(QBrush(QColor(cb_fill)))
            painter.drawRoundedRect(box_rect, radius, radius)

    def _checkbox_block_at_pos(self, pos: QPointF) -> Optional[QTextBlock]:
        """Return the QTextBlock if the viewport position is over a painted checkbox."""
        cursor = self.cursorForPosition(pos.toPoint())
        block = cursor.block()
        if not block.isValid():
            return None

        text = block.text()
        prefix_len = 0
        qm = QUOTE_RE.match(text)
        if qm:
            prefix_len = len(qm.group(1))
            text = text[prefix_len:]

        match = CHECKBOX_PATTERN.match(text)
        if not match:
            return None

        indent, _, _, _ = match.groups()
        c = QTextCursor(block)
        c.setPosition(block.position() + prefix_len + len(indent))
        rect = self.cursorRect(c)
        scale = getattr(self, "ui_scale", 1.0)
        box_size = round(14.0 * scale)
        box_x = float(rect.left()) + round(3.0 * scale)
        box_y = float(rect.top()) + (rect.height() - box_size) / 2.0
        min_x = max(0.0, box_x - 8.0 * scale)
        max_x = box_x + box_size + 8.0 * scale
        min_y = box_y - 6.0 * scale
        max_y = box_y + box_size + 6.0 * scale

        if min_x <= pos.x() <= max_x and min_y <= pos.y() <= max_y:
            return block
        return None

    def _region_at_pos(self, pos: QPointF) -> Optional[tuple[int, int, QRectF]]:
        """Return the rendered preview card (start_block, end_block, rect) if clicked/hovered."""
        for s_blk, e_blk, r in self._rendered_block_rects:
            if r.contains(pos):
                return s_blk, e_blk, r
        return None

    def _link_at_pos(self, pos: QPointF | QPoint) -> Optional[tuple[int, int, str]]:
        """Return (start, end, url) if viewport position is over a Markdown link or raw URL."""
        details = self._link_details_at_pos(pos)
        if details is None:
            return None
        start, end, _, url, _ = details
        return start, end, url

    def _link_details_at_pos(
        self, pos: QPointF | QPoint
    ) -> Optional[tuple[int, int, str, str, int]]:
        """Return (start, end, label, url, block_number) if viewport position is strictly over rendered link text."""
        pt = pos.toPoint() if hasattr(pos, "toPoint") else pos
        cursor = self.cursorForPosition(pt)
        block = cursor.block()
        if not block.isValid():
            return None

        doc_layout = self.document().documentLayout()
        layout = block.layout()
        if doc_layout is None or layout is None or layout.lineCount() == 0:
            return None

        doc_x = float(pt.x() + self.horizontalScrollBar().value())
        doc_y = float(pt.y() + self.verticalScrollBar().value())
        block_rect = doc_layout.blockBoundingRect(block)
        if not (block_rect.top() <= doc_y <= block_rect.bottom()):
            return None

        local_y = doc_y - block_rect.top()
        hit_line = None
        for i in range(layout.lineCount()):
            line = layout.lineAt(i)
            if line.y() <= local_y <= line.y() + line.height():
                hit_line = line
                break
        if hit_line is None:
            return None

        offset = cursor.positionInBlock()
        details = find_link_details_at_offset(block.text(), offset)
        if details is None:
            return None
        start, end, label, url = details

        line_start = hit_line.textStart()
        line_end = line_start + hit_line.textLength()
        seg_start = max(start, line_start)
        seg_end = min(end, line_end)
        if seg_start >= seg_end:
            return None

        x1 = block_rect.left() + float(hit_line.cursorToX(seg_start)[0])
        x2 = block_rect.left() + float(hit_line.cursorToX(seg_end)[0])
        left_x, right_x = (x1, x2) if x1 <= x2 else (x2, x1)
        if not (left_x <= doc_x <= right_x):
            return None

        return start, end, label, url, block.blockNumber()

    def _scroll_to_anchor(
        self,
        anchor: str,
        *,
        label: str = "",
        source_block: int = -1,
    ) -> bool:
        """Scroll the editor viewport smoothly to the heading or anchor matching a TOC link."""
        block_num = find_anchor_block_number(
            self.document(),
            anchor,
            label=label,
            exclude_block=source_block,
        )
        if block_num is None:
            return False
        target_block = self.document().findBlockByNumber(block_num)
        if not target_block.isValid():
            return False

        cur = QTextCursor(target_block)
        cur.movePosition(QTextCursor.MoveOperation.StartOfBlock)
        self.setTextCursor(cur)

        doc_layout = self.document().documentLayout()
        block_rect = doc_layout.blockBoundingRect(target_block)
        vbar = self.verticalScrollBar()
        if vbar is not None and block_rect.isValid():
            target_y = max(0, int(round(block_rect.top() - 20.0)))
            vbar.setValue(min(vbar.maximum(), target_y))
        else:
            self.ensureCursorVisible()
        self.viewport().update()
        return True

    def _open_url(
        self,
        url: str,
        *,
        label: str = "",
        source_block: int = -1,
    ) -> None:
        """Open an internal TOC link by scrolling to its heading, or open an external URL in browser."""
        clean_url = url.strip()
        if is_internal_toc_link(clean_url):
            self._scroll_to_anchor(clean_url, label=label, source_block=source_block)
            return
        if not (
            clean_url.startswith("http://")
            or clean_url.startswith("https://")
            or clean_url.startswith("mailto:")
            or clean_url.startswith("file://")
        ):
            clean_url = "https://" + clean_url
        QDesktopServices.openUrl(QUrl(clean_url))

    def _find_hscroll_target(self, pos: QPointF) -> Optional[tuple[str, int, float]]:
        """Find if pos is within an inactive table or code card that has horizontal overflow."""
        active_bn = self.highlighter.active_block_number
        for tr in self.highlighter.table_regions:
            if not (tr.start_block <= active_bn <= tr.end_block):
                tbl_rect = self._get_table_rect(tr)
                if tbl_rect is not None and tbl_rect.contains(pos):
                    content_w, _ = get_table_column_widths(tr, self.font(), tbl_rect.width())
                    max_s = max(0.0, content_w - tbl_rect.width())
                    if max_s > 0:
                        return ("table", tr.start_block, max_s)
        for cr in self.highlighter.code_regions:
            if not (cr.start_block <= active_bn <= cr.end_block):
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    scale = getattr(self, "ui_scale", 1.0)
                    content_w = get_code_content_width(cr, ui_scale=scale)
                    gutter_w = get_code_gutter_width(cr, ui_scale=scale) if self.code_line_numbers else 0.0
                    max_s = max(0.0, content_w - (card_rect.width() - gutter_w))
                    if max_s > 0:
                        return ("code", cr.start_block, max_s)
        return None

    def _on_touch_down(self, pos: QPointF) -> None:
        """Handle touchscreen press / contact begin."""
        self._kinetic_timer.stop()
        self._kinetic_vx = 0.0
        self._kinetic_vy = 0.0
        target = self._find_hscroll_target(pos)
        self._touch_tracker.start(pos, time.time(), target)

    def _on_touch_move(self, pos: QPointF) -> None:
        """Handle touchscreen drag / move."""
        dx, dy, is_scrolling = self._touch_tracker.update(pos, time.time())
        if is_scrolling:
            # Prevent text selection on touchscreen drag
            c = self.textCursor()
            if c.hasSelection():
                c.clearSelection()
                self.setTextCursor(c)

            # 1. Vertical scroll
            if dy != 0:
                vsb = self.verticalScrollBar()
                vsb.setValue(int(vsb.value() - dy))

            # 2. Horizontal scroll
            target = self._touch_tracker.target_region
            if target is not None:
                kind, blk_id, max_s = target
                if kind == "table":
                    cur_s = self._table_scroll_x.get(blk_id, 0.0)
                    new_s = max(0.0, min(max_s, cur_s - dx))
                    if new_s != cur_s:
                        self._table_scroll_x[blk_id] = new_s
                        self.viewport().update()
                elif kind == "code":
                    cur_s = self._code_scroll_x.get(blk_id, 0.0)
                    new_s = max(0.0, min(max_s, cur_s - dx))
                    if new_s != cur_s:
                        self._code_scroll_x[blk_id] = new_s
                        self.viewport().update()
            else:
                hsb = self.horizontalScrollBar()
                if hsb.maximum() > 0 and dx != 0:
                    hsb.setValue(int(hsb.value() - dx))

    def _on_touch_up(self, pos: QPointF) -> None:
        """Handle touchscreen release / contact end."""
        target = self._touch_tracker.target_region
        was_scrolling, vx, vy = self._touch_tracker.end(time.time())
        if was_scrolling:
            if abs(vy) > 0.8 or abs(vx) > 0.8:
                self._kinetic_vx = vx
                self._kinetic_vy = vy
                self._kinetic_target = target
                self._kinetic_timer.start(16)
        else:
            self._handle_touch_tap(pos)

    def _on_kinetic_tick(self) -> None:
        """Smooth momentum deceleration tick."""
        if abs(self._kinetic_vy) > 0.4:
            vsb = self.verticalScrollBar()
            vsb.setValue(int(vsb.value() - self._kinetic_vy))
            self._kinetic_vy *= 0.92
        else:
            self._kinetic_vy = 0.0

        if abs(self._kinetic_vx) > 0.4 and self._kinetic_target is not None:
            kind, blk_id, max_s = self._kinetic_target
            if kind == "table":
                cur_s = self._table_scroll_x.get(blk_id, 0.0)
                new_s = max(0.0, min(max_s, cur_s - self._kinetic_vx))
                self._table_scroll_x[blk_id] = new_s
                self.viewport().update()
            elif kind == "code":
                cur_s = self._code_scroll_x.get(blk_id, 0.0)
                new_s = max(0.0, min(max_s, cur_s - self._kinetic_vx))
                self._code_scroll_x[blk_id] = new_s
                self.viewport().update()
            self._kinetic_vx *= 0.92
        else:
            self._kinetic_vx = 0.0

        if abs(self._kinetic_vy) <= 0.4 and abs(self._kinetic_vx) <= 0.4:
            self._kinetic_timer.stop()

    def _handle_touch_tap(self, pos: QPointF) -> None:
        """Process a clean tap or double-tap on touchscreen without drag."""
        now = time.time()
        is_double_tap = (
            (now - self._last_tap_time <= 0.35)
            and (math.hypot(pos.x() - self._last_tap_pos.x(), pos.y() - self._last_tap_pos.y()) < 24.0)
        )
        self._last_tap_time = now
        self._last_tap_pos = pos

        if is_double_tap:
            reg = self._region_at_pos(pos)
            if reg is not None:
                s_blk, _, _ = reg
                target_block = self.document().findBlockByNumber(s_blk + 1)
                if not target_block.isValid():
                    target_block = self.document().findBlockByNumber(s_blk)
                if target_block.isValid():
                    c = QTextCursor(target_block)
                    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    self.setTextCursor(c)
                    self.ensureCursorVisible()
                    self.viewport().update()
                    return
            else:
                c = self.cursorForPosition(pos.toPoint())
                c.select(QTextCursor.SelectionType.WordUnderCursor)
                self.setTextCursor(c)
                return

        # Single Tap Actions:
        active_bn = self.highlighter.active_block_number
        scale = getattr(self, "ui_scale", 1.0)

        # 1. Check Copy button
        for cr in self.highlighter.code_regions:
            if not (cr.start_block <= active_bn <= cr.end_block):
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    btn_rect = get_code_copy_button_rect(card_rect, ui_scale=scale)
                    if btn_rect.contains(pos):
                        code_text = "\n".join(cr.lines)
                        QApplication.clipboard().setText(code_text)
                        self._copied_code_block = cr.start_block
                        self._copied_timer.start(2000)
                        self.viewport().update()
                        return

        # 2. Check Edit button
        for cr in self.highlighter.code_regions:
            if not (cr.start_block <= active_bn <= cr.end_block):
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    edit_btn = get_code_edit_button_rect(card_rect, ui_scale=scale)
                    if edit_btn.contains(pos):
                        target_block = self.document().findBlockByNumber(cr.start_block + 1)
                        if not target_block.isValid():
                            target_block = self.document().findBlockByNumber(cr.start_block)
                        if target_block.isValid():
                            c = QTextCursor(target_block)
                            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                            self.setTextCursor(c)
                            self.ensureCursorVisible()
                            self.viewport().update()
                            return

        # 3. Checkbox tap
        block = self._checkbox_block_at_pos(pos)
        if block is not None:
            self._toggle_checkbox_at_block(block)
            return

        # 4. Inactive preview card tap -> do nothing (keeps card intact)
        if self._region_at_pos(pos) is not None:
            return

        # 5. Normal text tap -> position cursor cleanly with no selection
        c = self.cursorForPosition(pos.toPoint())
        c.clearSelection()
        self.setTextCursor(c)
        self.ensureCursorVisible()

    def viewportEvent(self, event: QEvent) -> bool:
        """Handle touchscreen gestures natively without triggering text selection."""
        t = event.type()
        if t in (QEvent.Type.TouchBegin, QEvent.Type.TouchUpdate, QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
            if isinstance(event, QTouchEvent) and event.points():
                pt = event.points()[0]
                pos = pt.position()
                if t == QEvent.Type.TouchBegin:
                    self._on_touch_down(pos)
                elif t == QEvent.Type.TouchUpdate:
                    self._on_touch_move(pos)
                elif t in (QEvent.Type.TouchEnd, QEvent.Type.TouchCancel):
                    self._on_touch_up(pos)
                event.accept()
                return True
        return super().viewportEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Show pointer cursor on interactive elements and handle scrollbar dragging."""
        if is_touch_event(event):
            if self._touch_tracker.is_active:
                self._on_touch_move(event.position())
            return
        elif self._touch_tracker.is_active:
            self._touch_tracker.reset()

        super().mouseMoveEvent(event)
        pos = event.position()
        active_bn = self.highlighter.active_block_number

        # Handle active image drag-to-resize
        if self._image_resize_drag is not None:
            bn, start_x, start_w, _ = self._image_resize_drag
            scale = getattr(self, "ui_scale", 1.0) or 1.0
            avail_w = max(200.0, float(self.viewport().width() - round(24.0 * scale)))
            max_logical_w = max(80.0, avail_w / scale)
            live_w = max(80.0, min(max_logical_w, start_w + (pos.x() - start_x) / scale))
            self._image_resize_drag = (bn, start_x, start_w, live_w)
            self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
            self._schedule_margin_update(blocks={bn})
            self.viewport().update()
            return

        # Handle active scrollbar dragging
        if self._scrollbar_drag is not None:
            kind, block_id, start_x, start_s, max_s, track_w, thumb_w = self._scrollbar_drag
            scroll_range = max(1.0, track_w - thumb_w)
            dx = pos.x() - start_x
            new_s = max(0.0, min(max_s, start_s + (dx / scroll_range) * max_s))
            if kind == "table":
                self._table_scroll_x[block_id] = new_s
            else:
                self._code_scroll_x[block_id] = new_s
            self.viewport().update()
            return

        # Check if hovering over Code Copy button
        scale = getattr(self, "ui_scale", 1.0)
        old_hovered_copy = self._hovered_copy_btn
        self._hovered_copy_btn = None
        for cr in self.highlighter.code_regions:
            if not (cr.start_block <= active_bn <= cr.end_block):
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    btn_rect = get_code_copy_button_rect(card_rect, ui_scale=scale)
                    if btn_rect.contains(pos):
                        self._hovered_copy_btn = cr.start_block
                        self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                        tip = "Copied!" if self._copied_code_block == cr.start_block else "Copy code to clipboard"
                        QToolTip.showText(event.globalPosition().toPoint(), tip, self.viewport())
                        if old_hovered_copy != self._hovered_copy_btn:
                            self.viewport().update()
                        return

        if old_hovered_copy is not None:
            self.viewport().update()

        # Code Edit button removed; clear hover state
        self._hovered_edit_btn = None

        if self._table_col_drag is not None:
            tr_start, src_col, _old_dst, start_x = self._table_col_drag
            tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
            if tr is not None:
                tbl_rect = self._get_table_rect(tr)
                if tbl_rect is not None:
                    cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                    _, col_widths = get_table_column_widths(tr, self.font(), tbl_rect.width())
                    rel_x = pos.x() - (tbl_rect.left() - cur_s)
                    acc = 0.0
                    dst_col = len(col_widths) - 1
                    for idx, w in enumerate(col_widths):
                        acc += w
                        if rel_x <= acc:
                            dst_col = idx
                            break
                    self._table_col_drag = (tr_start, src_col, dst_col, start_x)
                    self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                    self.viewport().update()
            return

        # Check if hovering over table add-column / add-row '+' buttons, column drag handle, or table body
        old_hovered_tbl = self._hovered_table_block
        old_hovered_act = self._hovered_table_action
        old_hovered_col = self._hovered_table_col
        old_hovered_edges = dict(self._hovered_table_edges)
        new_hovered_tbl: Optional[int] = None
        new_hovered_act: Optional[tuple[int, str]] = None
        new_hovered_col: Optional[tuple[int, int]] = None
        new_hovered_edges: dict[int, set[str]] = {}
        hovering_col_handle = False
        if getattr(self, "view_mode", "live") == "live":
            if (
                self._table_col_handle_rect is not None
                and self._table_col_handle_rect.contains(pos)
                and old_hovered_col is not None
            ):
                new_hovered_tbl = old_hovered_col[0]
                new_hovered_col = old_hovered_col
                hovering_col_handle = True
            else:
                for (tr_s, act_name), act_rect in list(self._table_action_rects.items()):
                    if act_rect.contains(pos):
                        new_hovered_tbl = tr_s
                        new_hovered_act = (tr_s, act_name)
                        new_hovered_edges[tr_s] = {"right" if act_name == "add_col" else "bottom"}
                        break
                if new_hovered_tbl is None:
                    for tr in self.highlighter.table_regions:
                        tbl_rect = self._get_table_rect(tr)
                        if tbl_rect is not None and tbl_rect.adjusted(0.0, -16.0, 26.0, 24.0).contains(pos):
                            new_hovered_tbl = tr.start_block
                            edges: set[str] = set()
                            if (
                                tbl_rect.right() - 28.0 <= pos.x() <= tbl_rect.right() + 28.0
                                and tbl_rect.top() <= pos.y() <= tbl_rect.bottom()
                            ):
                                edges.add("right")
                            if (
                                tbl_rect.bottom() - 24.0 <= pos.y() <= tbl_rect.bottom() + 28.0
                                and tbl_rect.left() <= pos.x() <= tbl_rect.right()
                            ):
                                edges.add("bottom")
                            if edges:
                                new_hovered_edges[tr.start_block] = edges

                            # Only show column drag handle & blue outline when hovering the top edge
                            if tbl_rect.top() - 16.0 <= pos.y() <= tbl_rect.top() + 18.0:
                                cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                                hit = get_table_cell_at_pos(pos.x(), pos.y(), tbl_rect, tr, self.font(), scroll_x=cur_s)
                                if hit is not None:
                                    new_hovered_col = (tr.start_block, hit[2])
                                elif old_hovered_col is not None and old_hovered_col[0] == tr.start_block:
                                    new_hovered_col = old_hovered_col
                            break

        self._hovered_table_block = new_hovered_tbl
        self._hovered_table_action = new_hovered_act
        self._hovered_table_col = new_hovered_col
        self._hovered_table_edges = new_hovered_edges
        if (
            old_hovered_tbl != new_hovered_tbl
            or old_hovered_act != new_hovered_act
            or old_hovered_col != new_hovered_col
            or old_hovered_edges != new_hovered_edges
        ):
            self.viewport().update()

        if hovering_col_handle:
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            QToolTip.showText(event.globalPosition().toPoint(), "Drag to reorder column (Right-click for options)", self.viewport())
            return

        if new_hovered_act is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            tip = "Add column" if new_hovered_act[1] == "add_col" else "Add row"
            QToolTip.showText(event.globalPosition().toPoint(), tip, self.viewport())
            return

        # Check if hovering over table scrollbar
        for tr in self.highlighter.table_regions:
            if not (tr.start_block <= active_bn <= tr.end_block):
                tbl_rect = self._get_table_rect(tr)
                if tbl_rect is not None and tbl_rect.contains(pos):
                    content_w, _ = get_table_column_widths(tr, self.font(), tbl_rect.width())
                    cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                    sb = get_table_scrollbar_geometry(tbl_rect, content_w, cur_s)
                    if sb is not None and sb[0].contains(pos):
                        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
                        QToolTip.hideText()
                        return

        # Check if hovering over code scrollbar
        for cr in self.highlighter.code_regions:
            if not (cr.start_block <= active_bn <= cr.end_block):
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    content_w = get_code_content_width(cr, ui_scale=scale)
                    cur_s = self._code_scroll_x.get(cr.start_block, 0.0)
                    gutter_w = get_code_gutter_width(cr, ui_scale=scale) if self.code_line_numbers else 0.0
                    sb = get_code_scrollbar_geometry(card_rect, content_w, cur_s, gutter_width=gutter_w, ui_scale=scale)
                    if sb is not None and sb[0].contains(pos):
                        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
                        QToolTip.hideText()
                        return

        # Checkboxes
        if self._checkbox_block_at_pos(pos) is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            QToolTip.hideText()
            return

        # Inactive date card hover
        hovered_date: Optional[int] = None
        for b_num, (card_r, _) in self._date_card_rects.items():
            if card_r.contains(pos):
                hovered_date = b_num
                break
        if hovered_date != self._hovered_date_block:
            self._hovered_date_block = hovered_date
            self.viewport().update()

        if hovered_date is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            QToolTip.showText(
                event.globalPosition().toPoint(),
                "Click to edit date",
                self.viewport(),
            )
            return

        # Inactive YouTube video card hover
        hovered_video: Optional[int] = None
        hovered_video_play: Optional[int] = None
        for b_num, (v_rect, vr) in self._video_card_rects.items():
            if v_rect.contains(pos):
                hovered_video = b_num
                info_h = round(46.0 * scale)
                thumb_h = max(20.0, v_rect.height() - info_h)
                btn_w = round(64.0 * scale)
                btn_h = round(44.0 * scale)
                btn_x = v_rect.left() + (v_rect.width() - btn_w) / 2.0
                btn_y = v_rect.top() + (thumb_h - btn_h) / 2.0
                play_rect = QRectF(btn_x, btn_y, btn_w, btn_h)
                if play_rect.contains(pos):
                    hovered_video_play = b_num
                break

        if hovered_video != self._hovered_video_block or hovered_video_play != self._hovered_video_play:
            self._hovered_video_block = hovered_video
            self._hovered_video_play = hovered_video_play
            self.viewport().update()

        if hovered_video is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            _, vr = self._video_card_rects[hovered_video]
            title, author = YouTubeCacheManager.instance().get_metadata(vr.video_id)
            label = f"{title} - {author}" if author else title
            QToolTip.showText(
                event.globalPosition().toPoint(),
                f"Click to watch: {label}\nDouble-click to edit source",
                self.viewport(),
            )
            return

        # Image source toggle button hover (rendered preview '</>' or expanded 'Preview')
        for _img_bn, btn_r in list(self._image_edit_btn_rects.items()):
            if btn_r.contains(pos):
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                expanded = _img_bn in getattr(self.highlighter, "expanded_image_blocks", set())
                QToolTip.showText(
                    event.globalPosition().toPoint(),
                    "Show image preview" if expanded else "Toggle image source",
                    self.viewport(),
                )
                return

        # Inactive Markdown image card hover (show right-edge resize handle + cursor)
        hit_img = self._image_at_pos(pos)
        hovered_img_bn = hit_img[1].start_block if hit_img is not None else None
        if hovered_img_bn != self._hovered_image_block:
            self._hovered_image_block = hovered_img_bn
            self.viewport().update()
        if hit_img is not None:
            img_rect, _ = hit_img
            if self._image_resize_handle_rect(img_rect, scale).contains(pos):
                self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
                QToolTip.showText(
                    event.globalPosition().toPoint(),
                    "Drag to resize image",
                    self.viewport(),
                )
            else:
                self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
                QToolTip.hideText()
            return

        # Check if hovering over Display Math </> source button or math card
        old_hovered_math = getattr(self, "_hovered_math_block", None)
        new_hovered_math: Optional[int] = None
        hovering_math_btn = False
        if getattr(self, "view_mode", "live") == "live" and self.render_latex:
            for mr_s, btn_r in list(self._math_edit_btn_rects.items()):
                if btn_r.contains(pos):
                    new_hovered_math = mr_s
                    hovering_math_btn = True
                    break
            if new_hovered_math is None:
                for mr in self.highlighter.math_regions:
                    if mr.start_block <= active_bn <= mr.end_block:
                        continue
                    for s_b, _e_b, r_b in self._rendered_block_rects:
                        if s_b == mr.start_block and r_b.contains(pos):
                            new_hovered_math = mr.start_block
                            break
                    if new_hovered_math is not None:
                        break
        if old_hovered_math != new_hovered_math:
            self._hovered_math_block = new_hovered_math
            self.viewport().update()
        if hovering_math_btn:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            QToolTip.showText(event.globalPosition().toPoint(), "Edit LaTeX source", self.viewport())
            return

        # Inactive preview card hover (tables & code cards use IBeamCursor for in-place editing)
        hit_reg = self._region_at_pos(pos)
        if hit_reg is not None:
            s_blk = hit_reg[0]
            is_editable_card = any(tr.start_block == s_blk for tr in self.highlighter.table_regions) or any(
                cr.start_block == s_blk for cr in self.highlighter.code_regions
            )
            self.viewport().setCursor(
                Qt.CursorShape.IBeamCursor if is_editable_card else Qt.CursorShape.PointingHandCursor
            )
            QToolTip.hideText()
            return

        link_details = self._link_details_at_pos(pos)
        if link_details is not None:
            _, _, label, url, hovered_bn = link_details
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            if is_internal_toc_link(url):
                target_label = label or url
                tip = (
                    f"Ctrl+Click to jump to {target_label}"
                    if hovered_bn == self.highlighter.active_block_number
                    else f"Click to jump to {target_label}"
                )
            else:
                tip = f"Ctrl+Click to open {url}"
            QToolTip.showText(
                event.globalPosition().toPoint(),
                tip,
                self.viewport(),
            )
            return

        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        QToolTip.hideText()

    def focusInEvent(self, event: QFocusEvent) -> None:
        """Notify listeners when the editor text canvas receives focus."""
        super().focusInEvent(event)
        self.focus_received.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Handle clicking directly on checkboxes, buttons, scrollbars, or Ctrl+Click on links."""
        if self.slash_palette.isVisible():
            self._dismiss_slash_palette(clear_session=True)
        if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
            self.format_toolbar.hide()

        if is_touch_event(event):
            self._on_touch_down(event.position())
            return
        elif self._touch_tracker.is_active:
            self._touch_tracker.reset()

        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            active_bn = self.highlighter.active_block_number

            # 0. Ctrl+Click on any link -> jump to TOC section or open in browser
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                link_details = self._link_details_at_pos(pos)
                if link_details is not None:
                    _, _, label, url, clicked_bn = link_details
                    self._open_url(url, label=label, source_block=clicked_bn)
                    return

            # 0.5 Plain single-click on an inactive TOC link (#... or relative .html) -> scroll to section
            if not (event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.AltModifier)):
                link_details = self._link_details_at_pos(pos)
                if link_details is not None:
                    _, _, label, url, clicked_bn = link_details
                    if is_internal_toc_link(url) and clicked_bn != active_bn:
                        if self._scroll_to_anchor(url, label=label, source_block=clicked_bn):
                            return

            # 1. Click on Code Card Copy button
            scale = getattr(self, "ui_scale", 1.0)
            for cr in self.highlighter.code_regions:
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    btn_rect = get_code_copy_button_rect(card_rect, ui_scale=scale)
                    if btn_rect.contains(pos):
                        code_text = "\n".join(cr.lines)
                        QApplication.clipboard().setText(code_text)
                        self._copied_code_block = cr.start_block
                        self._copied_timer.start(2000)
                        self.viewport().update()
                        return

            # 2. Click on Code Card Edit button or body (in Live Preview)
            if getattr(self, "view_mode", "live") == "live":
                for cr in self.highlighter.code_regions:
                    card_rect = self._get_code_card_rect(cr)
                    if card_rect is not None and card_rect.contains(pos):
                        header_h = round(28.0 * scale)
                        if pos.y() >= (card_rect.top() + header_h):
                            self._open_code_block_editor(cr, card_rect, click_pos=pos)
                            return

            # 3. Click on Code Card Scrollbar
            for cr in self.highlighter.code_regions:
                if not (cr.start_block <= active_bn <= cr.end_block):
                    card_rect = self._get_code_card_rect(cr)
                    if card_rect is not None:
                        content_w = get_code_content_width(cr, ui_scale=scale)
                        cur_s = self._code_scroll_x.get(cr.start_block, 0.0)
                        gutter_w = get_code_gutter_width(cr, ui_scale=scale) if self.code_line_numbers else 0.0
                        sb = get_code_scrollbar_geometry(card_rect, content_w, cur_s, gutter_width=gutter_w, ui_scale=scale)
                        if sb is not None:
                            track_r, thumb_r, max_s = sb
                            if track_r.contains(pos):
                                if not thumb_r.contains(pos):
                                    ratio = (pos.x() - track_r.left()) / max(1.0, track_r.width())
                                    cur_s = max(0.0, min(max_s, ratio * max_s))
                                    self._code_scroll_x[cr.start_block] = cur_s
                                self._scrollbar_drag = ("code", cr.start_block, pos.x(), cur_s, max_s, track_r.width(), thumb_r.width())
                                self.viewport().update()
                                return
                            elif thumb_r.contains(pos):
                                self._scrollbar_drag = ("code", cr.start_block, pos.x(), cur_s, max_s, track_r.width(), thumb_r.width())
                                return

            # 3.85 Click on Table Column Drag Handle
            if (
                getattr(self, "view_mode", "live") == "live"
                and self._table_col_handle_rect is not None
                and self._table_col_handle_rect.contains(pos)
                and self._hovered_table_col is not None
            ):
                self._close_table_cell_editor(commit=True)
                tr_s, col_i = self._hovered_table_col
                self._table_col_drag = (tr_s, col_i, col_i, pos.x())
                self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
                self.viewport().update()
                return

            # 3.9 Click on Table Add Column / Add Row '+' buttons
            if getattr(self, "view_mode", "live") == "live":
                for (tr_s, act_name), act_rect in list(self._table_action_rects.items()):
                    if act_rect.contains(pos):
                        if act_name == "add_col":
                            self._append_table_column(tr_s)
                        else:
                            self._append_table_row(tr_s)
                        return

            # 3.95 Click on Display Math </> source button -> enter LaTeX source edit with live preview
            if getattr(self, "view_mode", "live") == "live":
                for mr_s, btn_r in list(self._math_edit_btn_rects.items()):
                    if btn_r.contains(pos):
                        mr = next((m for m in self.highlighter.math_regions if m.start_block == mr_s), None)
                        if mr is not None:
                            target_bn = mr.start_block + 1 if mr.end_block > mr.start_block else mr.start_block
                            tb = self.document().findBlockByNumber(target_bn)
                            if tb.isValid():
                                c = QTextCursor(tb)
                                c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                                self.setTextCursor(c)
                                self.ensureCursorVisible()
                                self.viewport().update()
                                return

            # 4. Click on Table Scrollbar or Table Cell (in Live Preview)
            for tr in self.highlighter.table_regions:
                tbl_rect = self._get_table_rect(tr)
                if tbl_rect is not None and tbl_rect.contains(pos):
                    content_w, _ = get_table_column_widths(tr, self.font(), tbl_rect.width())
                    cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                    sb = get_table_scrollbar_geometry(tbl_rect, content_w, cur_s)
                    if sb is not None:
                        track_r, thumb_r, max_s = sb
                        if track_r.contains(pos):
                            if not thumb_r.contains(pos):
                                ratio = (pos.x() - track_r.left()) / max(1.0, track_r.width())
                                cur_s = max(0.0, min(max_s, ratio * max_s))
                                self._table_scroll_x[tr.start_block] = cur_s
                            self._scrollbar_drag = ("table", tr.start_block, pos.x(), cur_s, max_s, track_r.width(), thumb_r.width())
                            self.viewport().update()
                            return
                        elif thumb_r.contains(pos):
                            self._scrollbar_drag = ("table", tr.start_block, pos.x(), cur_s, max_s, track_r.width(), thumb_r.width())
                            return

                    if getattr(self, "view_mode", "live") == "live":
                        hit = get_table_cell_at_pos(
                            pos.x(), pos.y(), tbl_rect, tr, self.font(), scroll_x=cur_s
                        )
                        if hit is not None:
                            row_idx, block_num, col_idx, cell_rect = hit
                            self._open_table_cell_editor(tr, row_idx, block_num, col_idx, cell_rect, tbl_rect)
                            return
                    return

            # 5. Checkbox click -> toggle
            block = self._checkbox_block_at_pos(pos)
            if block is not None:
                self._toggle_checkbox_at_block(block)
                return

            # 5.5 Click on Date Card -> open ModernDatePickerDialog
            for b_num, (card_rect, target_date) in list(self._date_card_rects.items()):
                if card_rect.contains(pos):
                    dlg = ModernDatePickerDialog(parent=self, initial_date=target_date)
                    if dlg.exec():
                        new_date = dlg.selected_date
                        b = self.document().findBlockByNumber(b_num)
                        if b.isValid():
                            c = QTextCursor(b)
                            c.beginEditBlock()
                            c.select(QTextCursor.SelectionType.LineUnderCursor)
                            c.insertText(f"@date({new_date.isoformat()})")
                            c.endEditBlock()
                            self.viewport().update()
                    return

            # 5.6 Click on YouTube Video Card -> open URL in browser
            for b_num, (v_rect, vr) in list(self._video_card_rects.items()):
                if v_rect.contains(pos):
                    self._open_url(vr.url)
                    return

            # 5.7 Click on Image source toggle button ('</>' / 'Preview') or Image Card
            for img_bn, btn_r in list(self._image_edit_btn_rects.items()):
                if btn_r.contains(pos):
                    self._toggle_image_source(img_bn)
                    return

            hit_img = self._image_at_pos(pos)
            if hit_img is not None:
                img_rect, ir = hit_img
                scale = getattr(self, "ui_scale", 1.0) or 1.0
                if self._image_resize_handle_rect(img_rect, scale).contains(pos):
                    start_w = float(ir.custom_width) if ir.custom_width else (img_rect.width() / scale)
                    self._image_resize_drag = (ir.start_block, pos.x(), start_w, start_w)
                    self.viewport().setCursor(Qt.CursorShape.SizeHorCursor)
                    self.viewport().update()
                    return
                self._open_image_lightbox(ir)
                return

            # Single click on rendered card does NOT blow up the card; double-click is required
            if self._region_at_pos(pos) is not None:
                return

        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        """Double-click on a table cell edits inline; other cards open Markdown editing."""
        if event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            view_mode = getattr(self, "view_mode", "live")
            if view_mode == "read":
                super().mouseDoubleClickEvent(event)
                return

            # Tables in Live Preview: edit directly inside the cell without breaking into raw pipes
            if view_mode == "live":
                for tr in self.highlighter.table_regions:
                    tbl_rect = self._get_table_rect(tr)
                    if tbl_rect is not None and tbl_rect.contains(pos):
                        cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                        hit = get_table_cell_at_pos(
                            pos.x(), pos.y(), tbl_rect, tr, self.font(), scroll_x=cur_s
                        )
                        if hit is not None:
                            row_idx, block_num, col_idx, cell_rect = hit
                            self._open_table_cell_editor(
                                tr, row_idx, block_num, col_idx, cell_rect, tbl_rect, select_all=True
                            )
                        return

            # Code blocks in Live Preview: edit directly inside the card without breaking ``` fences
            if view_mode == "live":
                for cr in self.highlighter.code_regions:
                    card_rect = self._get_code_card_rect(cr)
                    if card_rect is not None and card_rect.contains(pos):
                        self._open_code_block_editor(cr, card_rect, click_pos=pos)
                        return

            reg = self._region_at_pos(pos)
            if reg is not None:
                s_blk, _, _ = reg
                if any(tr.start_block == s_blk for tr in self.highlighter.table_regions) or any(
                    cr.start_block == s_blk for cr in self.highlighter.code_regions
                ):
                    return
                target_block = self.document().findBlockByNumber(s_blk + 1)
                if not target_block.isValid():
                    target_block = self.document().findBlockByNumber(s_blk)
                if target_block.isValid():
                    c = QTextCursor(target_block)
                    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    self.setTextCursor(c)
                    self.ensureCursorVisible()
                    self.viewport().update()
                    return

        super().mouseDoubleClickEvent(event)
        cur = self.textCursor()
        if cur.hasSelection():
            sel_start = cur.selectionStart()
            sel_end = cur.selectionEnd()
            doc_text = self.document().toPlainText()
            trimmed_end = sel_end
            while trimmed_end > sel_start and doc_text[trimmed_end - 1] in (" ", "\t", "\n", "\r", "\u2029"):
                trimmed_end -= 1
            if trimmed_end > sel_start and trimmed_end != sel_end:
                cur.setPosition(sel_start)
                cur.setPosition(trimmed_end, QTextCursor.MoveMode.KeepAnchor)
                self.setTextCursor(cur)

    def set_view_mode(self, mode: str) -> None:
        """Switch editor between 'live', 'source', and 'read' modes."""
        if mode not in ("live", "source", "read"):
            return
        if self.view_mode == mode:
            return
        self._close_table_cell_editor(commit=True)
        self._close_code_block_editor(commit=True)
        self.view_mode = mode
        if hasattr(self, "highlighter"):
            self.highlighter.view_mode = mode
            self.highlighter.update_active_modes()
            self.highlighter.rehighlight()
        self.setReadOnly(mode == "read")
        if mode == "read":
            if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
                self.format_toolbar.hide()
            if hasattr(self, "slash_palette") and self.slash_palette.isVisible():
                self.slash_palette.hide()
        if self._title_widget is not None:
            self._title_widget.setReadOnly(mode == "read")
        self._dirty_margin_blocks = None
        self._update_block_margins()
        self.reset_horizontal_scroll()
        self.viewport().update()

    def _ensure_table_cell_editor(self) -> QLineEdit:
        """Lazily construct the frameless inline table cell editor."""
        if self._table_cell_editor is None:
            edit = QLineEdit(parent=self.viewport())
            edit.setObjectName("InlineTableCellEditor")
            edit.installEventFilter(self)
            edit.setVisible(False)
            self._table_cell_editor = edit
        return self._table_cell_editor

    def _open_table_cell_editor(
        self,
        tr: TableRegion,
        row_idx: int,
        block_num: int,
        col_idx: int,
        cell_rect: QRectF,
        table_rect: QRectF,
        select_all: bool = False,
    ) -> None:
        """Open the frameless inline editor directly over the clicked table cell."""
        self._close_table_cell_editor(commit=True)
        total_cols = max(1, len(tr.headers))
        if row_idx == 0:
            raw_val = tr.headers[col_idx] if col_idx < len(tr.headers) else ""
        else:
            r_list_idx = row_idx - 1
            r_cells = tr.rows[r_list_idx][1] if 0 <= r_list_idx < len(tr.rows) else []
            raw_val = r_cells[col_idx] if col_idx < len(r_cells) else ""

        pal = get_active_palette()
        edit = self._ensure_table_cell_editor()
        cell_font = QFont(self.font())
        if row_idx == 0:
            cell_font.setWeight(QFont.Weight.Bold)
        edit.setFont(cell_font)
        edit.setStyleSheet(f"""
            QLineEdit#InlineTableCellEditor {{
                background-color: {pal.bg_card};
                color: {pal.text_primary};
                border: 2px solid {pal.accent};
                border-radius: 4px;
                padding: 0px 8px;
                selection-background-color: {pal.selection_bg};
            }}
        """)

        clipped = cell_rect.intersected(table_rect.adjusted(1.0, 1.0, -1.0, -1.0))
        if clipped.width() < 24.0:
            clipped = cell_rect
        edit.setGeometry(clipped.toRect())
        edit.setText(raw_val)
        if select_all:
            edit.selectAll()
        else:
            edit.setCursorPosition(len(raw_val))

        self._active_table_cell = (tr.start_block, row_idx, block_num, col_idx, total_cols, raw_val)
        edit.show()
        edit.raise_()
        edit.setFocus(Qt.FocusReason.MouseFocusReason)

    def _close_table_cell_editor(self, commit: bool = True, refocus_editor: bool = False) -> None:
        """Commit (if modified) and hide the inline table cell editor."""
        if self._committing_table_cell:
            return
        edit = self._table_cell_editor
        state = self._active_table_cell
        if edit is None or state is None:
            return

        self._committing_table_cell = True
        try:
            tr_start, row_idx, blk_num, col_idx, total_cols, orig_val = state
            new_val = edit.text()
            self._active_table_cell = None
            edit.hide()

            if commit and new_val != orig_val:
                block = self.document().findBlockByNumber(blk_num)
                if block.isValid() and is_table_row(block.text()):
                    updated_line = update_table_cell_line(block.text(), col_idx, new_val, total_cols)
                    tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
                    if tr is not None:
                        doc = self.document()
                        b_start = doc.findBlockByNumber(tr.start_block)
                        b_end = doc.findBlockByNumber(tr.end_block)
                        if b_start.isValid() and b_end.isValid():
                            lines = [
                                updated_line if bn == blk_num else doc.findBlockByNumber(bn).text()
                                for bn in range(tr.start_block, tr.end_block + 1)
                            ]
                            aligned = format_table_lines(lines)
                            c = QTextCursor(b_start)
                            c.beginEditBlock()
                            c.setPosition(b_start.position())
                            c.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
                            c.insertText("\n".join(aligned))
                            c.endEditBlock()
                    else:
                        c = QTextCursor(block)
                        c.beginEditBlock()
                        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        c.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                        c.insertText(updated_line)
                        c.endEditBlock()
                    self.highlighter.refresh_regions()
                    self.highlighter.rehighlight()
                    self._schedule_margin_update(full=True)

            if refocus_editor:
                self.setFocus()
            self.viewport().update()
        finally:
            self._committing_table_cell = False

    def _navigate_table_cell(self, row_delta: int, col_delta: int) -> None:
        """Commit current cell and move focus to an adjacent table cell (adding a row on Tab at end)."""
        state = self._active_table_cell
        if state is None:
            return
        tr_start, row_idx, blk_num, col_idx, total_cols, _ = state
        self._close_table_cell_editor(commit=True)

        tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
        if tr is None:
            return

        num_cols = max(1, len(tr.headers))
        max_row = len(tr.rows)
        next_row = row_idx + row_delta
        next_col = col_idx + col_delta

        if col_delta > 0 and next_col >= num_cols:
            next_col = 0
            next_row += 1
        elif col_delta < 0 and next_col < 0:
            next_col = num_cols - 1
            next_row -= 1

        if next_row < 0:
            next_row = 0
        elif next_row > max_row:
            if col_delta > 0:
                # Tab on very last cell appends a new empty row cleanly in one undoable edit
                last_blk = self.document().findBlockByNumber(tr.end_block)
                if last_blk.isValid():
                    c = QTextCursor(last_blk)
                    c.beginEditBlock()
                    c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    c.insertText("\n" + create_empty_table_row(num_cols))
                    c.endEditBlock()
                    self.highlighter.refresh_regions()
                    self.highlighter.rehighlight()
                    self._schedule_margin_update(full=True)
                    tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
                    if tr is None:
                        return
                    next_row = len(tr.rows)
                    next_col = 0
            else:
                self.setFocus()
                return

        target_blk = tr.start_block if next_row == 0 else tr.rows[next_row - 1][0]
        tbl_rect = self._get_table_rect(tr)
        if tbl_rect is None:
            return
        cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
        for r_i, b_n, c_i, c_rect in get_table_cell_geometry(tbl_rect, tr, self.font(), scroll_x=cur_s):
            if r_i == next_row and c_i == next_col:
                self._open_table_cell_editor(tr, r_i, target_blk, c_i, c_rect, tbl_rect, select_all=True)
                return

    @staticmethod
    def _get_table_add_button_rects(table_rect: QRectF) -> tuple[QRectF, QRectF]:
        """Return (add_column_rect, add_row_rect) positioned along the right and bottom table edges."""
        col_btn = QRectF(table_rect.right() + 4.0, table_rect.center().y() - 10.0, 20.0, 20.0)
        row_btn = QRectF(table_rect.center().x() - 16.0, table_rect.bottom() + 3.0, 32.0, 18.0)
        return col_btn, row_btn

    def _apply_table_lines_edit(self, tr_start: int, transform: Any) -> Optional[TableRegion]:
        """Apply a pure line-list transformation to the table at `tr_start` in one undoable step."""
        self._close_table_cell_editor(commit=True)
        tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
        if tr is None:
            return None
        doc = self.document()
        b_start = doc.findBlockByNumber(tr.start_block)
        b_end = doc.findBlockByNumber(tr.end_block)
        if not (b_start.isValid() and b_end.isValid()):
            return None
        lines = [doc.findBlockByNumber(bn).text() for bn in range(tr.start_block, tr.end_block + 1)]
        new_lines = transform(lines)
        if new_lines == lines:
            return tr
        c = QTextCursor(b_start)
        c.beginEditBlock()
        c.setPosition(b_start.position())
        c.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
        c.insertText("\n".join(new_lines))
        c.endEditBlock()
        self.highlighter.refresh_regions()
        self.highlighter.rehighlight()
        self._schedule_margin_update(full=True)
        self.reset_horizontal_scroll()
        self.viewport().update()
        return next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)

    def _build_table_context_menu(self, tr: TableRegion, row_idx: int, col_idx: int) -> ModernContextMenu:
        """Build right-click context menu for inserting/deleting/moving table rows and columns."""
        menu = ModernContextMenu(parent=self)
        body_row_idx = max(0, row_idx - 1)
        num_cols = max(1, len(tr.headers))
        tr_start = tr.start_block

        act_row_above = menu.addAction("Insert Row Above")
        act_row_above.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: insert_table_row(ls, body_row_idx if row_idx >= 1 else 0))
        )
        act_row_below = menu.addAction("Insert Row Below")
        act_row_below.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: insert_table_row(ls, (body_row_idx + 1) if row_idx >= 1 else 0))
        )
        act_del_row = menu.addAction(create_trash_icon("#ff453a", size=14), "Delete Row")
        act_del_row.setProperty("is_destructive", True)
        act_del_row.setEnabled(row_idx >= 1 and len(tr.rows) > 0)
        act_del_row.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: delete_table_row(ls, body_row_idx))
        )

        menu.addSeparator()

        act_col_left = menu.addAction("Insert Column Left")
        act_col_left.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: insert_table_column(ls, col_idx))
        )
        act_col_right = menu.addAction("Insert Column Right")
        act_col_right.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: insert_table_column(ls, col_idx + 1))
        )
        act_dup_col = menu.addAction("Duplicate Column")
        act_dup_col.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: duplicate_table_column(ls, col_idx))
        )
        act_del_col = menu.addAction(create_trash_icon("#ff453a", size=14), "Delete Column")
        act_del_col.setProperty("is_destructive", True)
        act_del_col.setEnabled(num_cols > 1)
        act_del_col.triggered.connect(
            lambda: self._apply_table_lines_edit(tr_start, lambda ls: delete_table_column(ls, col_idx))
        )

        if num_cols > 1:
            menu.addSeparator()
            act_move_left = menu.addAction("Move Column Left")
            act_move_left.setEnabled(col_idx > 0)
            act_move_left.triggered.connect(
                lambda: self._apply_table_lines_edit(tr_start, lambda ls: move_table_column(ls, col_idx, col_idx - 1))
            )
            act_move_right = menu.addAction("Move Column Right")
            act_move_right.setEnabled(col_idx < num_cols - 1)
            act_move_right.triggered.connect(
                lambda: self._apply_table_lines_edit(tr_start, lambda ls: move_table_column(ls, col_idx, col_idx + 1))
            )

        return menu

    def _append_table_column(self, tr_start: int) -> None:
        """Append a new column to the table starting at `tr_start` and edit its header cell."""
        self._close_table_cell_editor(commit=True)
        tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
        if tr is None:
            return
        doc = self.document()
        b_start = doc.findBlockByNumber(tr.start_block)
        b_end = doc.findBlockByNumber(tr.end_block)
        if not (b_start.isValid() and b_end.isValid()):
            return
        lines = [
            doc.findBlockByNumber(bn).text()
            for bn in range(tr.start_block, tr.end_block + 1)
        ]
        new_lines = append_table_column(lines)
        c = QTextCursor(b_start)
        c.beginEditBlock()
        c.setPosition(b_start.position())
        c.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
        c.insertText("\n".join(new_lines))
        c.endEditBlock()
        self.highlighter.refresh_regions()
        self.highlighter.rehighlight()
        self._schedule_margin_update(full=True)
        self.reset_horizontal_scroll()
        self.viewport().update()

        updated_tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
        if updated_tr is not None:
            tbl_rect = self._get_table_rect(updated_tr)
            if tbl_rect is not None:
                cur_s = self._table_scroll_x.get(updated_tr.start_block, 0.0)
                new_col = max(0, len(updated_tr.headers) - 1)
                for r_i, b_n, c_i, c_rect in get_table_cell_geometry(tbl_rect, updated_tr, self.font(), scroll_x=cur_s):
                    if r_i == 0 and c_i == new_col:
                        self._open_table_cell_editor(updated_tr, 0, updated_tr.start_block, new_col, c_rect, tbl_rect, select_all=True)
                        break

    def _append_table_row(self, tr_start: int) -> None:
        """Append a new empty row to the table starting at `tr_start` and edit its first cell."""
        self._close_table_cell_editor(commit=True)
        tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
        if tr is None:
            return
        num_cols = max(1, len(tr.headers))
        doc = self.document()
        b_start = doc.findBlockByNumber(tr.start_block)
        b_end = doc.findBlockByNumber(tr.end_block)
        if not (b_start.isValid() and b_end.isValid()):
            return
        lines = [doc.findBlockByNumber(bn).text() for bn in range(tr.start_block, tr.end_block + 1)]
        lines.append(create_empty_table_row(num_cols))
        aligned = format_table_lines(lines)
        c = QTextCursor(b_start)
        c.beginEditBlock()
        c.setPosition(b_start.position())
        c.setPosition(b_end.position() + len(b_end.text()), QTextCursor.MoveMode.KeepAnchor)
        c.insertText("\n".join(aligned))
        c.endEditBlock()
        self.highlighter.refresh_regions()
        self.highlighter.rehighlight()
        self._schedule_margin_update(full=True)
        self.reset_horizontal_scroll()
        self.viewport().update()

        updated_tr = next((t for t in self.highlighter.table_regions if t.start_block == tr_start), None)
        if updated_tr is not None and updated_tr.rows:
            tbl_rect = self._get_table_rect(updated_tr)
            if tbl_rect is not None:
                cur_s = self._table_scroll_x.get(updated_tr.start_block, 0.0)
                new_row_idx = len(updated_tr.rows)
                target_blk = updated_tr.rows[-1][0]
                for r_i, b_n, c_i, c_rect in get_table_cell_geometry(tbl_rect, updated_tr, self.font(), scroll_x=cur_s):
                    if r_i == new_row_idx and c_i == 0:
                        self._open_table_cell_editor(updated_tr, new_row_idx, target_blk, 0, c_rect, tbl_rect, select_all=True)
                        break

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        """Handle keyboard navigation and focus-out commits for the inline table cell editor."""
        cell_edit = getattr(self, "_table_cell_editor", None)
        if cell_edit is not None and obj is cell_edit:
            etype = event.type()
            if etype == QEvent.Type.KeyPress:
                key_ev = event  # type: ignore[assignment]
                key = key_ev.key()
                mods = key_ev.modifiers()
                if key == Qt.Key.Key_Tab:
                    self._navigate_table_cell(0, 1)
                    return True
                if key == Qt.Key.Key_Backtab or (key == Qt.Key.Key_Tab and bool(mods & Qt.KeyboardModifier.ShiftModifier)):
                    self._navigate_table_cell(0, -1)
                    return True
                if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._navigate_table_cell(1, 0)
                    return True
                if key == Qt.Key.Key_Up:
                    self._navigate_table_cell(-1, 0)
                    return True
                if key == Qt.Key.Key_Down:
                    self._navigate_table_cell(1, 0)
                    return True
                if key == Qt.Key.Key_Escape:
                    self._close_table_cell_editor(commit=False, refocus_editor=True)
                    return True
            elif etype == QEvent.Type.FocusOut:
                self._close_table_cell_editor(commit=True)

        code_edit = getattr(self, "_code_block_editor", None)
        if code_edit is not None and obj is code_edit:
            etype = event.type()
            if etype == QEvent.Type.KeyPress:
                key_ev = event  # type: ignore[assignment]
                key = key_ev.key()
                if key == Qt.Key.Key_Tab:
                    code_edit.insertPlainText(" " * getattr(self, "_tab_size", 4))
                    return True
                if key == Qt.Key.Key_Escape:
                    self._close_code_block_editor(commit=True, refocus_editor=True)
                    return True
            elif etype == QEvent.Type.FocusOut:
                self._close_code_block_editor(commit=True)
        return super().eventFilter(obj, event)

    def _ensure_code_block_editor(self) -> QPlainTextEdit:
        """Lazily construct the seamless inline code block editor overlay."""
        if self._code_block_editor is None:
            edit = QPlainTextEdit(parent=self.viewport())
            edit.setObjectName("InlineCodeBlockEditor")
            edit.setFrameShape(QPlainTextEdit.Shape.NoFrame)
            edit.setViewportMargins(0, 0, 0, 0)
            edit.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
            edit.document().setDocumentMargin(0.0)
            edit.installEventFilter(self)
            edit.setVisible(False)
            self._code_block_highlighter = CodeCardSyntaxHighlighter(edit.document())
            self._code_block_editor = edit
        return self._code_block_editor

    def _open_code_block_editor(
        self,
        cr: CodeRegion,
        card_rect: QRectF,
        click_pos: Optional[QPointF] = None,
    ) -> None:
        """Open a borderless, monospace, syntax-highlighted inline editor inside the code card."""
        self._close_table_cell_editor(commit=True)
        self._close_code_block_editor(commit=True)

        pal = get_active_palette()
        scale = getattr(self, "ui_scale", 1.0) or 1.0
        header_h = round(28.0 * scale)
        top_pad = round(8.0 * scale)
        code_px = max(9, int(round(13 * scale)))

        code_font = QFont("DejaVu Sans Mono", -1)
        code_font.setFixedPitch(True)
        code_font.setPixelSize(code_px)

        gutter_w = 0.0
        if self.code_line_numbers:
            gutter_w = get_code_gutter_width(cr, QFontMetricsF(code_font), ui_scale=scale)
            left_pad = gutter_w + round(12.0 * scale)
        else:
            left_pad = round(16.0 * scale)

        body_rect = QRectF(
            card_rect.left() + left_pad,
            card_rect.top() + header_h + top_pad,
            max(60.0, card_rect.width() - left_pad - round(10.0 * scale)),
            max(28.0, card_rect.height() - header_h - top_pad - round(8.0 * scale)),
        )

        raw_code = "\n".join(cr.lines)
        edit = self._ensure_code_block_editor()
        edit.setFont(code_font)
        edit.document().setDefaultFont(code_font)
        edit.setStyleSheet(f"""
            QPlainTextEdit#InlineCodeBlockEditor {{
                background-color: {pal.code_card_bg};
                color: {pal.text_primary};
                font-family: "DejaVu Sans Mono", monospace;
                font-size: {code_px}px;
                border: none;
                padding: 0px;
                margin: 0px;
                selection-background-color: {pal.selection_bg};
            }}
        """)
        if hasattr(self, "_code_block_highlighter"):
            self._code_block_highlighter.language = cr.language
        edit.setPlainText(raw_code)

        # Match exact 22px * scale line height of render_code_card()
        line_h = float(round(22.0 * scale))
        bf = QTextBlockFormat()
        bf.setLineHeight(line_h, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        c_all = edit.textCursor()
        c_all.select(QTextCursor.SelectionType.Document)
        c_all.mergeBlockFormat(bf)

        edit.setGeometry(body_rect.toRect())
        if click_pos is not None:
            local_pt = edit.viewport().mapFrom(self.viewport(), click_pos.toPoint())
            edit.setTextCursor(edit.cursorForPosition(local_pt))
        else:
            cur = edit.textCursor()
            cur.movePosition(QTextCursor.MoveOperation.End)
            edit.setTextCursor(cur)

        self._active_code_block = (cr.start_block, cr.end_block, raw_code)
        edit.show()
        edit.raise_()
        edit.setFocus(Qt.FocusReason.MouseFocusReason)

    def _close_code_block_editor(self, commit: bool = True, refocus_editor: bool = False) -> None:
        """Commit (if modified) and hide the inline code block editor, keeping fences intact."""
        if getattr(self, "_committing_code_block", False):
            return
        edit = getattr(self, "_code_block_editor", None)
        state = getattr(self, "_active_code_block", None)
        if edit is None or state is None:
            return

        self._committing_code_block = True
        try:
            cr_start, cr_end, orig_code = state
            new_code = edit.toPlainText()
            self._active_code_block = None
            edit.hide()

            if commit and new_code != orig_code:
                doc = self.document()
                b_open = doc.findBlockByNumber(cr_start)
                b_close = doc.findBlockByNumber(cr_end)
                if b_open.isValid() and b_close.isValid():
                    open_end = b_open.position() + len(b_open.text())
                    close_start = b_close.position()
                    c = QTextCursor(b_open)
                    c.beginEditBlock()
                    c.setPosition(open_end)
                    c.setPosition(close_start, QTextCursor.MoveMode.KeepAnchor)
                    c.insertText(f"\n{new_code}\n" if new_code else "\n")
                    c.endEditBlock()
                    self.highlighter.refresh_regions()
                    self.highlighter.rehighlight()
                    self._schedule_margin_update(full=True)

            if refocus_editor:
                self.setFocus()
            self.viewport().update()
        finally:
            self._committing_code_block = False

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Finish any active image resize, scrollbar dragging, or touch scrolling."""
        if is_touch_event(event):
            self._on_touch_up(event.position())
            return
        elif self._touch_tracker.is_active:
            self._touch_tracker.reset()

        if self._image_resize_drag is not None:
            bn, _, _, live_w = self._image_resize_drag
            self._image_resize_drag = None
            self._set_image_region_width(bn, int(round(live_w)))
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            self.viewport().update()
            return

        if self._table_col_drag is not None:
            tr_start, src_col, dst_col, _ = self._table_col_drag
            self._table_col_drag = None
            if dst_col != src_col:
                self._apply_table_lines_edit(tr_start, lambda ls: move_table_column(ls, src_col, dst_col))
                self._hovered_table_col = (tr_start, dst_col)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
            self.viewport().update()
            return

        self._scrollbar_drag = None
        super().mouseReleaseEvent(event)

    def set_title_widget(self, widget: QWidget) -> None:
        """Attach the note title widget to scroll with the top of the document."""
        self._title_widget = widget
        if widget.parent() is not self.viewport():
            widget.setParent(self.viewport())
        if hasattr(widget, "height_changed"):
            widget.height_changed.connect(self._on_title_height_changed)
        self._update_bottom_overscroll_margin()
        self._sync_viewport_overlays()

    def _on_title_height_changed(self) -> None:
        self._update_bottom_overscroll_margin()
        self._sync_viewport_overlays()

    def _desired_title_top_margin(self) -> float:
        title_widget = getattr(self, "_title_widget", None)
        if title_widget is None:
            return 0.0
        return float(max(0, title_widget.sizeHint().height() + 4))

    def _rebuild_heading_index(self) -> None:
        doc = self.document()
        layout = doc.documentLayout()
        code_ranges = [(cr.start_block, cr.end_block) for cr in self.highlighter.code_regions]
        headings: List[HeadingEntry] = []
        block = doc.firstBlock()
        while block.isValid():
            bn = block.blockNumber()
            in_code = any(s <= bn <= e for s, e in code_ranges)
            if not in_code:
                m = ATX_HEADING_RE.match(block.text())
                if m:
                    level = len(m.group(1))
                    title_text = m.group(2).strip()
                    if title_text:
                        y_top = float(layout.blockBoundingRect(block).top())
                        headings.append(HeadingEntry(bn, level, title_text, y_top))
            block = block.next()
        self._cached_headings = headings
        self._headings_dirty = False

    def _on_vertical_scroll_changed(self, _value: int) -> None:
        self._close_table_cell_editor(commit=True)
        self._close_code_block_editor(commit=True)
        self._sync_viewport_overlays()

    def _sync_viewport_overlays(self) -> None:
        """Position the scrolling title, sticky heading bar, and floating scroll-to-top button."""
        vp = self.viewport()
        vp_w = vp.width()
        vp_h = vp.height()
        scroll_y = self.verticalScrollBar().value()

        if self._title_widget is not None:
            title_h = max(36, self._title_widget.sizeHint().height())
            self._title_widget.setGeometry(0, -scroll_y, vp_w, title_h)
            self._title_widget.setVisible(scroll_y < title_h + 4)

        if self._headings_dirty:
            self._rebuild_heading_index()
        active_headings = compute_sticky_headings(
            self._cached_headings,
            float(scroll_y),
            float(StickyScrollOverlay.ROW_HEIGHT),
            max_levels=4,
        )
        self.sticky_scroll.set_headings(active_headings)
        if self.sticky_scroll.isVisible():
            self.sticky_scroll.setGeometry(0, 0, vp_w, self.sticky_scroll.height())
            self.sticky_scroll.raise_()

        max_scroll = self.verticalScrollBar().maximum()
        show_top_btn = max_scroll > 0 and scroll_y > 120
        show_bottom_btn = max_scroll > 0 and scroll_y < max_scroll - 120

        vbar = self.verticalScrollBar()
        sb_pad = vbar.width() if vbar.isVisible() else 0
        right_edge = self.width() - sb_pad
        btn_gap = 8
        margin = 18

        self.scroll_to_bottom_btn.setVisible(show_bottom_btn)
        if show_bottom_btn:
            bx_b = max(12, right_edge - self.scroll_to_bottom_btn.width() - margin)
            by_b = max(12, self.height() - self.scroll_to_bottom_btn.height() - margin)
            self.scroll_to_bottom_btn.move(bx_b, by_b)
            self.scroll_to_bottom_btn.raise_()

        self.scroll_to_top_btn.setVisible(show_top_btn)
        if show_top_btn:
            bx_t = max(12, right_edge - self.scroll_to_top_btn.width() - margin)
            by_t = max(12, self.height() - self.scroll_to_top_btn.height() - margin)
            if show_bottom_btn:
                by_t = max(12, by_t - self.scroll_to_bottom_btn.height() - btn_gap)
            self.scroll_to_top_btn.move(bx_t, by_t)
            self.scroll_to_top_btn.raise_()

    def _jump_to_sticky_heading(self, block_number: int, y_top: Optional[float] = None) -> None:
        """Scroll clicked sticky/outline heading near top and place cursor at line end."""
        block = self.document().findBlockByNumber(block_number)
        if block.isValid():
            if y_top is None:
                y_top = float(self.document().documentLayout().blockBoundingRect(block).top())
            cur = self.textCursor()
            cur.setPosition(block.position())
            cur.movePosition(QTextCursor.MoveOperation.EndOfBlock)
            self.setTextCursor(cur)
        elif y_top is None:
            y_top = 0.0
        vp_h = self.viewport().height()
        target_scroll = max(0, int(y_top - (vp_h * 0.1)))
        self.verticalScrollBar().setValue(target_scroll)
        self.setFocus()

    def scroll_to_top(self) -> None:
        """Smoothly animate the editor scrollbar back to the top of the note."""
        vbar = self.verticalScrollBar()
        start_val = vbar.value()
        if start_val <= 0:
            return
        if self._scroll_anim is not None:
            self._scroll_anim.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(180)
        anim.setStartValue(start_val)
        anim.setEndValue(0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda val: vbar.setValue(int(val)))
        anim.start()
        self._scroll_anim = anim

    def scroll_to_bottom(self) -> None:
        """Smoothly animate the editor scrollbar to the bottom of the note."""
        vbar = self.verticalScrollBar()
        start_val = vbar.value()
        target_val = vbar.maximum()
        if start_val >= target_val:
            return
        if self._scroll_anim is not None:
            self._scroll_anim.stop()
        anim = QVariantAnimation(self)
        anim.setDuration(180)
        anim.setStartValue(start_val)
        anim.setEndValue(target_val)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.valueChanged.connect(lambda val: vbar.setValue(int(val)))
        anim.start()
        self._scroll_anim = anim

    def _update_bottom_overscroll_margin(self) -> None:
        """Keep 70%-viewport bottom padding and title top margin in sync."""
        vp_h = self.viewport().height()
        target_margin = float(max(0, int(vp_h * 0.7)))
        top_margin = self._desired_title_top_margin()
        root_frame = self.document().rootFrame()
        frame_fmt = root_frame.frameFormat()
        if (
            abs(frame_fmt.bottomMargin() - target_margin) < 1.0
            and abs(frame_fmt.topMargin() - top_margin) < 1.0
        ):
            return
        prev_reset = self._resetting_text
        prev_blocked = self.blockSignals(True)
        self._resetting_text = True
        try:
            frame_fmt.setBottomMargin(target_margin)
            frame_fmt.setTopMargin(top_margin)
            root_frame.setFrameFormat(frame_fmt)
        finally:
            self._resetting_text = prev_reset
            self.blockSignals(prev_blocked)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Update centered padding, bottom overscroll margin, and card heights when editor width changes."""
        self._refresh_editor_style()
        super().resizeEvent(event)
        self._sync_document_text_width()
        if self.lineWrapMode() == QTextEdit.LineWrapMode.WidgetWidth:
            self.reset_horizontal_scroll()
        self._headings_dirty = True
        self._update_bottom_overscroll_margin()
        self._sync_viewport_overlays()
        vp_w = self.viewport().width()
        if vp_w != self._last_viewport_width:
            self._last_viewport_width = vp_w
            if self.highlighter.image_regions or self.highlighter.video_regions:
                self._schedule_margin_update(blocks=self._collect_card_region_blocks())

    def leaveEvent(self, event: QEvent) -> None:
        """Clear button and card hover states when the cursor leaves the editor."""
        if self._hovered_date_block is not None:
            self._hovered_date_block = None
            self.viewport().update()
        if self._hovered_video_block is not None or self._hovered_video_play is not None:
            self._hovered_video_block = None
            self._hovered_video_play = None
            self.viewport().update()
        if self._hovered_image_block is not None:
            self._hovered_image_block = None
            self.viewport().update()
        if self._hovered_copy_btn is not None or self._hovered_edit_btn is not None:
            self._hovered_copy_btn = None
            self._hovered_edit_btn = None
            self.viewport().update()
        if self._hovered_math_block is not None:
            self._hovered_math_block = None
            self.viewport().update()
        if (
            self._hovered_table_block is not None
            or self._hovered_table_action is not None
            or self._hovered_table_col is not None
            or self._hovered_table_edges
        ):
            self._hovered_table_block = None
            self._hovered_table_action = None
            self._hovered_table_col = None
            self._hovered_table_edges = {}
            self._table_col_handle_rect = None
            self.viewport().update()
        super().leaveEvent(event)

    def event(self, event: QEvent) -> bool:
        """Forward wheel events in the side viewport margins so scrolling works everywhere."""
        if event.type() == QEvent.Type.Wheel and isinstance(event, QWheelEvent):
            if not self.viewport().geometry().contains(event.position().toPoint()):
                self.wheelEvent(event)
                return True
        return super().event(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Handle horizontal scrolling on tables and code blocks with trackpad or Shift+Wheel, and Ctrl+Wheel zooming."""
        if self.slash_palette.isVisible():
            self._dismiss_slash_palette(clear_session=True)
        if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
            self.format_toolbar.hide()

        # Ctrl+MouseWheel: Zoom In / Zoom Out
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta_y = event.angleDelta().y()
            if delta_y > 0:
                self.zoom_in_requested.emit()
            elif delta_y < 0:
                self.zoom_out_requested.emit()
            event.accept()
            return

        pos = event.position()
        delta_x = event.angleDelta().x()
        if delta_x == 0 and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            delta_x = event.angleDelta().y()

        active_bn = self.highlighter.active_block_number

        if delta_x != 0:
            # 1. Check if hovering over an inactive table
            for tr in self.highlighter.table_regions:
                if tr.start_block <= active_bn <= tr.end_block:
                    continue
                tbl_rect = self._get_table_rect(tr)
                if tbl_rect is not None and tbl_rect.contains(pos):
                    content_w, _ = get_table_column_widths(tr, self.font(), tbl_rect.width())
                    max_s = max(0.0, content_w - tbl_rect.width())
                    if max_s > 0:
                        cur_s = self._table_scroll_x.get(tr.start_block, 0.0)
                        new_s = max(0.0, min(max_s, cur_s - delta_x * 0.8))
                        if new_s != cur_s:
                            self._table_scroll_x[tr.start_block] = new_s
                            self.viewport().update()
                        event.accept()
                        return

            # 2. Check if hovering over an inactive code card
            scale = getattr(self, "ui_scale", 1.0)
            for cr in self.highlighter.code_regions:
                if cr.start_block <= active_bn <= cr.end_block:
                    continue
                card_rect = self._get_code_card_rect(cr)
                if card_rect is not None and card_rect.contains(pos):
                    content_w = get_code_content_width(cr, ui_scale=scale)
                    gutter_w = get_code_gutter_width(cr, ui_scale=scale) if self.code_line_numbers else 0.0
                    max_s = max(0.0, content_w - (card_rect.width() - gutter_w))
                    if max_s > 0:
                        cur_s = self._code_scroll_x.get(cr.start_block, 0.0)
                        new_s = max(0.0, min(max_s, cur_s - delta_x * 0.8))
                        if new_s != cur_s:
                            self._code_scroll_x[cr.start_block] = new_s
                            self.viewport().update()
                        event.accept()
                        return

        super().wheelEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle Escape exit, Ctrl+Enter toggling, smart list continuation, and Tab indentation."""
        # Dismiss format toolbar on keypress
        if hasattr(self, "format_toolbar") and self.format_toolbar.isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self.format_toolbar.hide()
                event.accept()
                return
            self.format_toolbar.hide()

        # 0. Intercept Slash Command Palette navigation, execution, and typo-correction re-open
        if self.slash_palette.isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self._dismiss_slash_palette(clear_session=True)
                event.accept()
                return

            if event.key() == Qt.Key.Key_Down:
                self.slash_palette.select_next()
                event.accept()
                return

            if event.key() == Qt.Key.Key_Up:
                self.slash_palette.select_previous()
                event.accept()
                return

            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Tab):
                self.slash_palette.execute_current()
                event.accept()
                return

            if event.key() == Qt.Key.Key_Backspace:
                super().keyPressEvent(event)
                self._sync_slash_palette_query()
                return

            if event.key() in (
                Qt.Key.Key_Left,
                Qt.Key.Key_Right,
                Qt.Key.Key_Home,
                Qt.Key.Key_End,
                Qt.Key.Key_PageUp,
                Qt.Key.Key_PageDown,
            ):
                self._dismiss_slash_palette(clear_session=True)
                super().keyPressEvent(event)
                return

            if event.text() and event.text().isprintable():
                if event.text() == " ":
                    self._dismiss_slash_palette(clear_session=True)
                    super().keyPressEvent(event)
                    return
                super().keyPressEvent(event)
                self._sync_slash_palette_query()
                return
        elif self._slash_start_pos is not None:
            if event.key() == Qt.Key.Key_Backspace:
                super().keyPressEvent(event)
                self._sync_slash_palette_query()
                return
            if event.key() in (
                Qt.Key.Key_Escape,
                Qt.Key.Key_Return,
                Qt.Key.Key_Enter,
                Qt.Key.Key_Tab,
                Qt.Key.Key_Left,
                Qt.Key.Key_Right,
                Qt.Key.Key_Home,
                Qt.Key.Key_End,
                Qt.Key.Key_PageUp,
                Qt.Key.Key_PageDown,
            ) or event.text() == " ":
                self._dismiss_slash_palette(clear_session=True)
            elif (
                event.text()
                and event.text().isprintable()
                and not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier))
            ):
                super().keyPressEvent(event)
                self._sync_slash_palette_query()
                return

        cursor = self.textCursor()
        block = cursor.block()
        line_text = block.text()
        pos_in_block = cursor.positionInBlock()

        # F1 opens shortcuts reference cheatsheet
        if event.key() == Qt.Key.Key_F1:
            self._show_shortcuts_dialog()
            event.accept()
            return

        mods = event.modifiers()
        has_ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        has_shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        has_alt = bool(mods & Qt.KeyboardModifier.AltModifier)

        # Alt-based productivity shortcuts
        if has_alt and not has_ctrl:
            # Alt+W: Toggle Word Wrap
            if event.key() == Qt.Key.Key_W or event.text().lower() == "w":
                self.toggle_word_wrap()
                event.accept()
                return
            # Alt+P: Pin / Unpin active note
            if event.key() == Qt.Key.Key_P or event.text().lower() == "p":
                self.pin_active_note_requested.emit()
                event.accept()
                return

        # Standard Undo / Redo shortcuts (handled via PlainTextUndoManager)
        if event.matches(QKeySequence.StandardKey.Undo) or (
            has_ctrl and not has_alt and not has_shift and event.key() == Qt.Key.Key_Z
        ):
            if self.slash_palette.isVisible():
                self.slash_palette.hide()
            self.undo()
            event.accept()
            return

        if event.matches(QKeySequence.StandardKey.Redo) or (
            has_ctrl
            and not has_alt
            and (
                (not has_shift and event.key() == Qt.Key.Key_Y)
                or (has_shift and event.key() == Qt.Key.Key_Z)
            )
        ):
            if self.slash_palette.isVisible():
                self.slash_palette.hide()
            self.redo()
            event.accept()
            return

        # Ctrl-based productivity and markdown formatting shortcuts
        if has_ctrl and not has_alt:
            # Ctrl++ or Ctrl+= zooms in
            if event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) or event.text() in ("+", "="):
                self.zoom_in_requested.emit()
                event.accept()
                return

            # Ctrl+- or Ctrl+_ zooms out
            if event.key() in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore) or event.text() in ("-", "_"):
                self.zoom_out_requested.emit()
                event.accept()
                return

            # Ctrl+0 resets zoom
            if event.key() == Qt.Key.Key_0 or event.text() == "0":
                self.zoom_reset_requested.emit()
                event.accept()
                return

            # Ctrl+, opens settings modal
            if event.key() in (Qt.Key.Key_Comma, Qt.Key.Key_Less) or event.text() in (",", "<"):
                self.settings_requested.emit()
                event.accept()
                return

            # Ctrl+/ or Ctrl+? opens shortcuts modal
            if event.key() in (Qt.Key.Key_Slash, Qt.Key.Key_Question) or event.text() in ("/", "?"):
                self._show_shortcuts_dialog()
                event.accept()
                return

            if not has_shift:
                if event.key() == Qt.Key.Key_F:
                    self.find_requested.emit(False)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_H:
                    self.find_requested.emit(True)
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_K:
                    self._apply_text_format("link")
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_B:
                    self._apply_text_format("bold")
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_I:
                    self._apply_text_format("italic")
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_U:
                    self._apply_text_format("underline")
                    event.accept()
                    return
                elif event.key() in (Qt.Key.Key_1, Qt.Key.Key_Exclam):
                    self._apply_block_heading(1)
                    event.accept()
                    return
                elif event.key() in (Qt.Key.Key_2, Qt.Key.Key_At):
                    self._apply_block_heading(2)
                    event.accept()
                    return
                elif event.key() in (Qt.Key.Key_3, Qt.Key.Key_NumberSign):
                    self._apply_block_heading(3)
                    event.accept()
                    return
            else:
                # Ctrl + Shift + ...
                if event.key() == Qt.Key.Key_X:
                    self._apply_text_format("strike")
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_C:
                    self._apply_text_format("code")
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_K:
                    self._apply_code_block()
                    event.accept()
                    return
                elif event.key() in (Qt.Key.Key_U, Qt.Key.Key_7, Qt.Key.Key_Ampersand):
                    self._apply_text_format("bullet")
                    event.accept()
                    return
                elif event.key() in (Qt.Key.Key_O, Qt.Key.Key_8, Qt.Key.Key_Asterisk):
                    self._apply_text_format("number")
                    event.accept()
                    return
                elif event.key() in (Qt.Key.Key_T, Qt.Key.Key_L):
                    self._apply_text_format("todo")
                    event.accept()
                    return
                elif event.key() == Qt.Key.Key_Q:
                    self._apply_blockquote()
                    event.accept()
                    return

        # Up arrow at the very top of document: jump up to NoteTitleEdit
        if event.key() == Qt.Key.Key_Up:
            if block.blockNumber() == 0 and pos_in_block == 0 and not (event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)):
                self.up_at_top_requested.emit()
                event.accept()
                return

        # Open Slash Command Palette on typing '/' at start of line or after space
        if event.text() == "/" and not (
            event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        ):
            is_valid_trigger = (
                pos_in_block == 0
                or line_text[:pos_in_block].isspace()
                or (pos_in_block > 0 and line_text[pos_in_block - 1] == " ")
            )
            if is_valid_trigger:
                super().keyPressEvent(event)
                self._slash_start_pos = self.textCursor().position()
                self._show_slash_palette()
                return

        # Escape key: dismiss active find bar, popups, or exit active card editing mode
        if event.key() == Qt.Key.Key_Escape:
            if self.format_toolbar.isVisible():
                self.format_toolbar.hide()
                return
            if self.slash_palette.isVisible():
                self.slash_palette.hide()
                return
            if self._search_matches:
                self.find_close_requested.emit()
                return
            b_num = block.blockNumber()
            for r_list in (
                self.highlighter.code_regions,
                self.highlighter.table_regions,
                self.highlighter.math_regions,
                self.highlighter.mermaid_regions,
            ):
                for r in r_list:
                    if r.start_block <= b_num <= r.end_block:
                        next_b = self.document().findBlockByNumber(r.end_block + 1)
                        if not next_b.isValid():
                            next_b = self.document().findBlockByNumber(r.start_block - 1)
                        if next_b.isValid():
                            c = QTextCursor(next_b)
                            c.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                            self.setTextCursor(c)
                            self.ensureCursorVisible()
                            self.viewport().update()
                            return

        # Check if inside a table row
        if is_table_row(line_text):
            # Tab inside table: advance to next cell (or create new row if at end)
            if event.key() == Qt.Key.Key_Tab and not (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                next_pos = find_next_cell_pos(line_text, pos_in_block)
                if next_pos is not None:
                    c = QTextCursor(block)
                    c.setPosition(block.position() + next_pos)
                    self.setTextCursor(c)
                else:
                    next_b = block.next()
                    if next_b.isValid() and is_table_row(next_b.text()):
                        if is_table_separator(next_b.text()):
                            next_b = next_b.next()
                        if next_b.isValid() and is_table_row(next_b.text()):
                            fp = find_next_cell_pos(next_b.text(), 0)
                            c = QTextCursor(next_b)
                            c.setPosition(next_b.position() + (fp or 2))
                            self.setTextCursor(c)
                    else:
                        num_cols = len(split_table_cells(line_text))
                        cursor.beginEditBlock()
                        cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                        cursor.insertText("\n" + create_empty_table_row(num_cols))
                        cursor.endEditBlock()
                        new_b = self.textCursor().block()
                        fp = find_next_cell_pos(new_b.text(), 0)
                        c = QTextCursor(new_b)
                        c.setPosition(new_b.position() + (fp or 2))
                        self.setTextCursor(c)
                return

            # Shift+Tab inside table: go to previous cell
            if event.key() == Qt.Key.Key_Tab and (event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                prev_pos = find_prev_cell_pos(line_text, pos_in_block)
                if prev_pos is not None:
                    c = QTextCursor(block)
                    c.setPosition(block.position() + prev_pos)
                    self.setTextCursor(c)
                else:
                    prev_b = block.previous()
                    if prev_b.isValid() and is_table_separator(prev_b.text()):
                        prev_b = prev_b.previous()
                    if prev_b.isValid() and is_table_row(prev_b.text()):
                        pipes = [m.start() for m in re.finditer(r"\|", prev_b.text())]
                        if len(pipes) >= 2:
                            c = QTextCursor(prev_b)
                            c.setPosition(prev_b.position() + pipes[-2] + 2)
                            self.setTextCursor(c)
                return

            # Enter inside table: smart row continuation or exit
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
                event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
            ):
                if is_empty_table_row(line_text):
                    # Exit table: remove current empty row
                    cursor.beginEditBlock()
                    cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
                    cursor.removeSelectedText()
                    cursor.endEditBlock()
                    self.viewport().update()
                    return
                else:
                    num_cols = len(split_table_cells(line_text))
                    prev_b = block.previous()
                    is_first_header = not (prev_b.isValid() and is_table_row(prev_b.text()))
                    cursor.beginEditBlock()
                    cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                    if is_first_header:
                        sep = "|" + "|".join("---" for _ in range(num_cols)) + "|"
                        cursor.insertText("\n" + sep + "\n" + create_empty_table_row(num_cols))
                    else:
                        cursor.insertText("\n" + create_empty_table_row(num_cols))
                    cursor.endEditBlock()
                    new_b = self.textCursor().block()
                    fp = find_next_cell_pos(new_b.text(), 0)
                    c = QTextCursor(new_b)
                    c.setPosition(new_b.position() + (fp or 2))
                    self.setTextCursor(c)
                    self.ensureCursorVisible()
                    self.viewport().update()
                    return

        # 0. Auto-expand "- []" into "- [ ]" when the user types closing bracket "]"
        if event.text() == "]" and re.match(r"^\s*[-*+]\s*\[$", line_text[:pos_in_block]):
            cursor.beginEditBlock()
            cursor.insertText(" ]")
            cursor.endEditBlock()
            self.viewport().update()
            return

        # Atomically skip cursor across hidden HTML color/mark tags
        if not cursor.hasSelection() and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            if not (event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)):
                if "<" in line_text or "mark" in line_text or "span" in line_text:
                    if event.key() == Qt.Key.Key_Right:
                        for tm in re.finditer(r"<{0,1}(?:mark|span|u|/mark|/span|/u)[^>]*>", line_text, re.IGNORECASE):
                            ts, te = tm.span()
                            if pos_in_block == ts:
                                new_c = QTextCursor(cursor)
                                new_c.setPosition(block.position() + te)
                                self.setTextCursor(new_c)
                                event.accept()
                                return
                    elif event.key() == Qt.Key.Key_Left:
                        for tm in re.finditer(r"<{0,1}(?:mark|span|u|/mark|/span|/u)[^>]*>", line_text, re.IGNORECASE):
                            ts, te = tm.span()
                            if pos_in_block == te:
                                new_c = QTextCursor(cursor)
                                new_c.setPosition(block.position() + ts)
                                self.setTextCursor(new_c)
                                event.accept()
                                return

        # Protect hidden HTML tags against accidental character deletion on Backspace or Delete
        if not cursor.hasSelection():
            if "<" in line_text or "mark" in line_text or "span" in line_text:
                if event.key() == Qt.Key.Key_Backspace:
                    tags = list(re.finditer(r"<{0,1}(?:mark|span|u|/mark|/span|/u)[^>]*>", line_text, re.IGNORECASE))
                    for tm in tags:
                        ts, te = tm.span()
                        is_closing = tm.group().startswith(("</", "/"))
                        if not is_closing and pos_in_block == te:
                            # Caret is at start of colored text -> delete character before opening tag
                            if ts > 0:
                                cursor.beginEditBlock()
                                del_c = QTextCursor(self.document())
                                del_c.setPosition(block.position() + ts - 1)
                                del_c.setPosition(block.position() + ts, QTextCursor.MoveMode.KeepAnchor)
                                del_c.removeSelectedText()
                                cursor.endEditBlock()
                                self.viewport().update()
                                event.accept()
                                return
                        elif is_closing and pos_in_block == te:
                            # Caret is after closing tag -> delete the last character of colored content
                            if ts > 0:
                                cursor.beginEditBlock()
                                del_c = QTextCursor(self.document())
                                del_c.setPosition(block.position() + ts - 1)
                                del_c.setPosition(block.position() + ts, QTextCursor.MoveMode.KeepAnchor)
                                del_c.removeSelectedText()
                                cursor.endEditBlock()
                                self.viewport().update()
                                event.accept()
                                return
                elif event.key() == Qt.Key.Key_Delete:
                    tags = list(re.finditer(r"<{0,1}(?:mark|span|u|/mark|/span|/u)[^>]*>", line_text, re.IGNORECASE))
                    for tm in tags:
                        ts, te = tm.span()
                        is_closing = tm.group().startswith(("</", "/"))
                        if not is_closing and pos_in_block == ts:
                            # Caret is before opening tag -> delete the first character of colored content
                            if te < len(line_text):
                                cursor.beginEditBlock()
                                del_c = QTextCursor(self.document())
                                del_c.setPosition(block.position() + te)
                                del_c.setPosition(block.position() + te + 1, QTextCursor.MoveMode.KeepAnchor)
                                del_c.removeSelectedText()
                                cursor.endEditBlock()
                                self.viewport().update()
                                event.accept()
                                return
                        elif is_closing and pos_in_block == ts:
                            # Caret is at end of colored content -> delete character after closing tag
                            if te < len(line_text):
                                cursor.beginEditBlock()
                                del_c = QTextCursor(self.document())
                                del_c.setPosition(block.position() + te)
                                del_c.setPosition(block.position() + te + 1, QTextCursor.MoveMode.KeepAnchor)
                                del_c.removeSelectedText()
                                cursor.endEditBlock()
                                self.viewport().update()
                                event.accept()
                                return

        # 1. Backspace right after a table deletes the whole table in one undoable step
        if (
            event.key() == Qt.Key.Key_Backspace
            and not cursor.hasSelection()
            and getattr(self, "view_mode", "live") != "read"
        ):
            cur_bn = block.blockNumber()
            for tr in self.highlighter.table_regions:
                at_line_after = cur_bn == tr.end_block + 1 and pos_in_block == 0
                at_end_of_table = cur_bn == tr.end_block and pos_in_block == len(line_text)
                if at_line_after or at_end_of_table:
                    b_start = self.document().findBlockByNumber(tr.start_block)
                    b_end = self.document().findBlockByNumber(tr.end_block)
                    if b_start.isValid() and b_end.isValid():
                        del_start = b_start.position()
                        del_end = block.position() if at_line_after else (b_end.position() + len(b_end.text()))
                        cursor.beginEditBlock()
                        cursor.setPosition(del_start)
                        cursor.setPosition(del_end, QTextCursor.MoveMode.KeepAnchor)
                        cursor.removeSelectedText()
                        cursor.endEditBlock()
                        self.setTextCursor(cursor)
                        self.ensureCursorVisible()
                        self.viewport().update()
                        return

            for cr in self.highlighter.code_regions:
                at_line_after = cur_bn == cr.end_block + 1 and pos_in_block == 0
                at_end_of_code = cur_bn == cr.end_block and pos_in_block == len(line_text)
                if at_line_after or at_end_of_code:
                    b_start = self.document().findBlockByNumber(cr.start_block)
                    b_end = self.document().findBlockByNumber(cr.end_block)
                    if b_start.isValid() and b_end.isValid():
                        del_start = b_start.position()
                        del_end = block.position() if at_line_after else (b_end.position() + len(b_end.text()))
                        cursor.beginEditBlock()
                        cursor.setPosition(del_start)
                        cursor.setPosition(del_end, QTextCursor.MoveMode.KeepAnchor)
                        cursor.removeSelectedText()
                        cursor.endEditBlock()
                        self.setTextCursor(cursor)
                        self.ensureCursorVisible()
                        self.viewport().update()
                        return

        # 1b. Backspace right after a checkbox or list marker removes prefix cleanly or unindents
        if event.key() == Qt.Key.Key_Backspace and not cursor.hasSelection():
            # Checkbox backspace
            cb_info = get_checkbox_info(line_text)
            if cb_info is not None:
                _, _, prefix_end, _ = cb_info
                if pos_in_block == prefix_end:
                    indent_len = len(line_text) - len(line_text.lstrip())
                    cursor.beginEditBlock()
                    if indent_len >= 2:
                        c = QTextCursor(block)
                        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        c.deleteChar()
                        c.deleteChar()
                    else:
                        cursor.setPosition(block.position() + indent_len)
                        cursor.setPosition(
                            block.position() + prefix_end,
                            QTextCursor.MoveMode.KeepAnchor,
                        )
                        cursor.removeSelectedText()
                    cursor.endEditBlock()
                    self.viewport().update()
                    return

            # Bullet / Ordered list backspace
            list_m = LIST_RE.match(line_text)
            if list_m:
                indent, marker, space, _ = list_m.groups()
                marker_end = len(indent) + len(marker) + len(space)
                if pos_in_block == marker_end:
                    cursor.beginEditBlock()
                    if len(indent) >= 2:
                        c = QTextCursor(block)
                        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        c.deleteChar()
                        c.deleteChar()
                    else:
                        c = QTextCursor(block)
                        c.setPosition(block.position() + len(indent))
                        c.setPosition(block.position() + marker_end, QTextCursor.MoveMode.KeepAnchor)
                        c.removeSelectedText()
                    cursor.endEditBlock()
                    self.viewport().update()
                    return

        # 2. Ctrl+Enter / Ctrl+Shift+Enter: VS Code-style insert line below / above and jump to it
        if (
            (event.modifiers() & Qt.KeyboardModifier.ControlModifier)
            and not (event.modifiers() & Qt.KeyboardModifier.AltModifier)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            cursor.beginEditBlock()
            if is_shift:
                # Insert a fresh line directly above the current line and move caret to it
                block_start = block.position()
                cursor.setPosition(block_start)
                cursor.insertText("\n")
                cursor.setPosition(block_start)
            else:
                # Insert a fresh line directly below the current line and move caret to it
                cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock)
                cursor.insertText("\n")
            cursor.endEditBlock()
            self.setTextCursor(cursor)
            self.ensureCursorVisible()
            self.viewport().update()
            event.accept()
            return

        # 3. Enter key: Auto-continue checklists and bulleted/numbered lists
        if self.smart_list and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier)
        ):
            continuation = get_auto_continue_prefix(line_text)
            if continuation is not None:
                if continuation == "":
                    # Empty list/checkbox item -> unindent by 2 spaces or terminate list
                    indent_len = len(line_text) - len(line_text.lstrip())
                    cursor.beginEditBlock()
                    if indent_len >= 2:
                        c = QTextCursor(block)
                        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        c.deleteChar()
                        c.deleteChar()
                    else:
                        cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        cursor.movePosition(
                            QTextCursor.MoveOperation.EndOfBlock,
                            QTextCursor.MoveMode.KeepAnchor,
                        )
                        cursor.removeSelectedText()
                    cursor.endEditBlock()
                    self.viewport().update()
                    return
                else:
                    cursor.beginEditBlock()
                    # Normalize "- []" on the current line to "- [ ]" if needed
                    cb_info = get_checkbox_info(line_text)
                    if cb_info is not None:
                        b_start, b_end, _, is_chk = cb_info
                        if (b_end - b_start) == 2:
                            fix_cursor = QTextCursor(block)
                            fix_cursor.setPosition(block.position() + b_start)
                            fix_cursor.setPosition(
                                block.position() + b_end,
                                QTextCursor.MoveMode.KeepAnchor,
                            )
                            fix_cursor.insertText("[x]" if is_chk else "[ ]")
                    # If splitting text and remainder starts with space, remove that space
                    tail = line_text[pos_in_block:]
                    if tail.startswith(" "):
                        del_c = QTextCursor(cursor)
                        del_c.deleteChar()
                    cursor.insertText("\n" + continuation)
                    cursor.endEditBlock()
                    self.ensureCursorVisible()
                    self.viewport().update()
                    return

        # 4. Standard Enter key / Shift+Enter: reliably insert newline without letting Qt swallow it on empty formatted lines
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        ):
            cursor.beginEditBlock()
            cursor.insertText("\n")
            cursor.endEditBlock()
            self.ensureCursorVisible()
            self.viewport().update()
            return

        # 5. Tab & Shift+Tab: Smart indentation for lists, checkboxes, selections, and text
        if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab) and not (
            event.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)
        ):
            is_shift = (
                event.key() == Qt.Key.Key_Backtab
                or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            )
            if cursor.hasSelection():
                # Indent / unindent all blocks spanning the selection
                start_pos = cursor.selectionStart()
                end_pos = cursor.selectionEnd()
                b_curr = self.document().findBlock(start_pos)
                b_last = self.document().findBlock(end_pos)
                if b_last.position() == end_pos and b_last.blockNumber() > b_curr.blockNumber():
                    b_last = b_last.previous()

                cursor.beginEditBlock()
                while b_curr.isValid():
                    b_text = b_curr.text()
                    c = QTextCursor(b_curr)
                    c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                    if is_shift:
                        if b_text.startswith("\t"):
                            rem = 1
                        elif b_text.startswith("  "):
                            rem = 2
                        elif b_text.startswith(" "):
                            rem = 1
                        else:
                            rem = 0
                        for _ in range(rem):
                            c.deleteChar()
                    else:
                        c.insertText("  ")
                    if b_curr.blockNumber() == b_last.blockNumber():
                        break
                    b_curr = b_curr.next()
                cursor.endEditBlock()
                self.viewport().update()
                return
            else:
                cb_match = CHECKBOX_PATTERN.match(line_text)
                list_match = None if cb_match is not None else LIST_RE.match(line_text)
                item_match = cb_match if cb_match is not None else list_match
                if item_match is not None:
                    prefix_end = item_match.start(4)
                    is_empty_item = not line_text[prefix_end:].strip()
                    cursor.beginEditBlock()
                    if is_shift:
                        c = QTextCursor(block)
                        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        if line_text.startswith("\t"):
                            rem = 1
                        elif line_text.startswith("  "):
                            rem = 2
                        elif line_text.startswith(" "):
                            rem = 1
                        else:
                            rem = 0
                        for _ in range(rem):
                            c.deleteChar()
                    elif pos_in_block <= prefix_end or is_empty_item:
                        # Indent the entire list/checkbox line only when at the start/marker or empty item
                        c = QTextCursor(block)
                        c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                        c.insertText("  ")
                    else:
                        # Mid-line Tab inserts spaces at the cursor without shifting the line
                        cursor.insertText("  ")
                    cursor.endEditBlock()
                    self.viewport().update()
                    return
                else:
                    cursor.beginEditBlock()
                    if is_shift:
                        rem = 2 if line_text.startswith("  ") else (1 if line_text.startswith(" ") else 0)
                        if rem > 0:
                            c = QTextCursor(block)
                            c.movePosition(QTextCursor.MoveOperation.StartOfBlock)
                            for _ in range(rem):
                                c.deleteChar()
                    else:
                        cursor.insertText("  ")
                    cursor.endEditBlock()
                    self.viewport().update()
                    return

        super().keyPressEvent(event)

    def _toggle_checkbox_at_block(self, block: QTextBlock) -> None:
        """Atomically toggle '[ ]' / '[]' <-> '[x]' in the given text block."""
        text = block.text()
        prefix_len = 0
        qm = QUOTE_RE.match(text)
        if qm:
            prefix_len = len(qm.group(1))
            text = text[prefix_len:]

        info = get_checkbox_info(text)
        if info is None:
            return

        bracket_start, bracket_end, prefix_end, is_checked = info
        replacement = "[ ] " if is_checked else "[x] "

        edit_cursor = QTextCursor(self.document())
        edit_cursor.beginEditBlock()
        edit_cursor.setPosition(block.position() + prefix_len + bracket_start)
        edit_cursor.setPosition(
            block.position() + prefix_len + max(bracket_end, prefix_end),
            QTextCursor.MoveMode.KeepAnchor,
        )
        edit_cursor.insertText(replacement)
        edit_cursor.endEditBlock()
        self.viewport().update()


class _LoadingSpinnerOverlay(QWidget):
    """Floating pill overlay with a smooth animated arc spinner and concise 'Loading...' text."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self._angle: int = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance_frame)

        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFixedHeight(38)
        self.setMinimumWidth(116)

    def _advance_frame(self) -> None:
        self._angle = (self._angle + 8) % 360
        self.update()

    def setVisible(self, visible: bool) -> None:
        super().setVisible(visible)
        if visible:
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # Rounded dark pill container
        pill_rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        painter.setPen(QPen(QColor("#3a3a40"), 1.0))
        painter.setBrush(QColor(32, 32, 36, 235))
        painter.drawRoundedRect(pill_rect, 10.0, 10.0)

        # Smooth circular spinner on the left
        spinner_size = 16.0
        spinner_x = 14.0
        spinner_y = (self.height() - spinner_size) / 2.0
        spinner_rect = QRectF(spinner_x, spinner_y, spinner_size, spinner_size)

        track_pen = QPen(QColor(255, 255, 255, 40), 2.0)
        painter.setPen(track_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(spinner_rect)

        arc_pen = QPen(QColor("#e5e5ea"), 2.0)
        arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc_pen)
        # Qt angles are in 1/16th of a degree (negative for clockwise)
        painter.drawArc(spinner_rect, -self._angle * 16, -110 * 16)

        # Crisp "Loading..." label
        painter.setPen(QColor("#e5e5ea"))
        font = painter.font()
        font.setPointSize(9)
        font.setWeight(QFont.Weight.Medium)
        painter.setFont(font)
        text_rect = QRectF(spinner_x + spinner_size + 10.0, 0.0, self.width() - (spinner_x + spinner_size + 22.0), float(self.height()))
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), "Loading...")
        painter.end()


class EditorPanel(QWidget):
    """Right pane editor containing metadata header, note title, and the editor canvas."""

    content_saved = pyqtSignal(str)  # Emits new content when debounced auto-save fires
    title_changed = pyqtSignal(str)  # Emits new title when debounced title editing fires
    create_note_with_content = pyqtSignal(str)  # Emitted when user types body on empty canvas
    create_note_with_title = pyqtSignal(str, str)  # Emitted when user types title on empty canvas (title, content)
    delete_requested = pyqtSignal()
    expand_notes_requested = pyqtSignal()
    open_file_requested = pyqtSignal()
    quick_open_requested = pyqtSignal()
    global_search_requested = pyqtSignal()
    outline_requested = pyqtSignal()
    backup_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    zoom_in_requested = pyqtSignal()
    zoom_out_requested = pyqtSignal()
    zoom_reset_requested = pyqtSignal()
    zoom_changed = pyqtSignal(int)
    word_wrap_toggled = pyqtSignal(bool)
    view_mode_changed = pyqtSignal(str)
    focus_received = pyqtSignal()
    pin_active_note_requested = pyqtSignal()
    image_pasted = pyqtSignal()
    external_files_dropped = pyqtSignal(list)  # Emits List[Path]
    folder_breadcrumb_clicked = pyqtSignal(Path)
    note_loaded = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self._current_note: Optional[Note] = None

        # Debounce timer for smooth non-blocking auto-save of body content
        self._base_save_delay_ms: int = 400
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(self._base_save_delay_ms)
        self._save_timer.timeout.connect(self._trigger_auto_save)

        # Debounce timer for note title editing / renaming
        self._title_timer = QTimer(self)
        self._title_timer.setSingleShot(True)
        self._title_timer.setInterval(350)
        self._title_timer.timeout.connect(self._flush_title_change)

        # Debounce timer for word counting on large documents
        self._word_count_timer = QTimer(self)
        self._word_count_timer.setSingleShot(True)
        self._word_count_timer.setInterval(250)
        self._word_count_timer.timeout.connect(self._update_word_count)

        # LRU document cache & cancellable background reader for >= 500 KB notes
        self._doc_cache = NoteDocumentCache()
        self._active_cached_path: Optional[Path] = None
        self._load_generation_id: int = 0
        self._pending_load_note: Optional[Note] = None
        self._deferred_large_note: Optional[Note] = None
        self._session_image_refs: Set[str] = set()
        self._pending_restore_state: Optional[Tuple[Path, int, int]] = None
        self._is_loading_note: bool = False
        self._load_pool = QThreadPool()
        self._load_pool.setMaxThreadCount(2)

        self._init_ui()

    def _init_ui(self) -> None:
        outer_layout = QVBoxLayout(self)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        # Horizontally scrollable Obsidian / VS Code-style tab strip (with action icons on the right)
        self.tab_bar = EditorTabBar(parent=self)
        self.tab_bar.outline_requested.connect(self.outline_requested.emit)
        self.outline_btn = self.tab_bar.outline_btn
        outer_layout.addWidget(self.tab_bar)

        self.meta_label = QLabel("", parent=self)
        self.meta_label.setVisible(False)

        # Button to expand notes list when collapsed (placed on left of tab strip)
        self.expand_notes_btn = QPushButton(parent=self.tab_bar)
        self.expand_notes_btn.setObjectName("IconButton")
        self.expand_notes_btn.setIcon(create_notes_toggle_icon("#8e8e93", size=15))
        self.expand_notes_btn.setToolTip("Show Notes List")
        self.expand_notes_btn.setFixedSize(26, 26)
        self.expand_notes_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.expand_notes_btn.setVisible(False)
        self.expand_notes_btn.clicked.connect(self.expand_notes_requested.emit)
        self.tab_bar.add_left_widget(self.expand_notes_btn)

        # Global Full-Text Vault Search Button (Ctrl+Shift+F)
        self.global_search_btn = QPushButton(parent=self.tab_bar)
        self.global_search_btn.setObjectName("IconButton")
        self.global_search_btn.setIcon(create_search_icon("#8e8e93", size=15))
        self.global_search_btn.setToolTip("Search Across All Notes (Ctrl+Shift+F)")
        self.global_search_btn.setFixedSize(26, 26)
        self.global_search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.global_search_btn.clicked.connect(self.global_search_requested.emit)
        self.tab_bar.add_right_widget(self.global_search_btn)

        # Cloud Backup & Sync Button
        self.backup_btn = QPushButton(parent=self.tab_bar)
        self.backup_btn.setObjectName("IconButton")
        self.backup_btn.setIcon(create_backup_icon("#8e8e93", size=15))
        self.backup_btn.setToolTip("Cloud Backup & Version History (Ctrl+Shift+B)")
        self.backup_btn.setFixedSize(26, 26)
        self.backup_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.backup_btn.clicked.connect(self.backup_requested.emit)
        self.tab_bar.add_right_widget(self.backup_btn)

        # Open Markdown File Button
        self.open_file_btn = QPushButton(parent=self.tab_bar)
        self.open_file_btn.setObjectName("IconButton")
        self.open_file_btn.setIcon(create_open_file_icon("#8e8e93", size=15))
        self.open_file_btn.setToolTip("Open Markdown File (Ctrl+O)")
        self.open_file_btn.setFixedSize(26, 26)
        self.open_file_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.open_file_btn.clicked.connect(self.open_file_requested.emit)
        self.tab_bar.add_right_widget(self.open_file_btn)

        # Export Note Button (PDF / HTML / Markdown)
        self.export_btn = QPushButton(parent=self.tab_bar)
        self.export_btn.setObjectName("IconButton")
        self.export_btn.setIcon(create_export_icon("#8e8e93", size=15))
        self.export_btn.setToolTip("Export Note (Ctrl+Shift+E)")
        self.export_btn.setFixedSize(26, 26)
        self.export_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._show_export_menu)
        self.tab_bar.add_right_widget(self.export_btn)

        # Keyboard Shortcuts Cheatsheet Button (Ctrl+/)
        self.shortcuts_btn = QPushButton(parent=self.tab_bar)
        self.shortcuts_btn.setObjectName("IconButton")
        self.shortcuts_btn.setIcon(create_keyboard_icon("#8e8e93", size=15))
        self.shortcuts_btn.setToolTip("Keyboard Shortcuts (Ctrl+/)")
        self.shortcuts_btn.setFixedSize(26, 26)
        self.shortcuts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shortcuts_btn.clicked.connect(self._show_shortcuts_dialog)
        self.tab_bar.add_right_widget(self.shortcuts_btn)

        # Dedicated Settings Page Button (Ctrl+,)
        self.settings_btn = QPushButton(parent=self.tab_bar)
        self.settings_btn.setObjectName("IconButton")
        self.settings_btn.setIcon(create_settings_icon("#8e8e93", size=15))
        self.settings_btn.setToolTip("Settings (Ctrl+,)")
        self.settings_btn.setFixedSize(26, 26)
        self.settings_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_btn.clicked.connect(self.settings_requested.emit)
        self.tab_bar.add_right_widget(self.settings_btn)

        # VS Code-style breadcrumb path bar at the top of the active file
        self.breadcrumb_bar = BreadcrumbBar(parent=self)
        self.breadcrumb_bar.folder_clicked.connect(self.folder_breadcrumb_clicked.emit)
        outer_layout.addWidget(self.breadcrumb_bar)

        self._content_stack = QStackedWidget(parent=self)
        self._body_container = QWidget(parent=self._content_stack)
        layout = QVBoxLayout(self._body_container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._content_stack.addWidget(self._body_container)

        self.empty_state = EmptyStateWidget(parent=self._content_stack)
        self.empty_state.new_note_requested.connect(self.tab_bar.new_tab_requested.emit)
        self.empty_state.quick_open_requested.connect(self.quick_open_requested.emit)
        self.empty_state.global_search_requested.connect(self.global_search_requested.emit)
        self.empty_state.open_file_requested.connect(self.open_file_requested.emit)
        self.empty_state.shortcuts_requested.connect(self._show_shortcuts_dialog)
        self._content_stack.addWidget(self.empty_state)
        self._content_stack.setCurrentWidget(self._body_container)
        outer_layout.addWidget(self._content_stack, stretch=1)

        # Editor canvas
        self.editor = MarkdownEditor(parent=self)
        self.editor.textChanged.connect(self._on_text_changed)
        self.editor.up_at_top_requested.connect(self._on_up_at_top)
        self.editor.settings_requested.connect(self.settings_requested.emit)
        self.editor.zoom_in_requested.connect(self.zoom_in_requested.emit)
        self.editor.zoom_out_requested.connect(self.zoom_out_requested.emit)
        self.editor.zoom_reset_requested.connect(self.zoom_reset_requested.emit)
        self.editor.word_wrap_toggled.connect(self.word_wrap_toggled.emit)
        self.editor.focus_received.connect(self.focus_received.emit)
        self.editor.pin_active_note_requested.connect(self.pin_active_note_requested.emit)
        self.editor.image_pasted.connect(self._on_editor_image_pasted_internal)
        self.editor.external_files_dropped.connect(self.external_files_dropped.emit)

        # Frameless note title input docked at the top of the editor viewport so it scrolls away naturally
        self.title_edit = NoteTitleEdit(parent=self.editor.viewport())
        self.title_edit.enter_pressed.connect(self._on_title_enter_or_down)
        self.title_edit.down_pressed.connect(self._on_title_enter_or_down)
        self.title_edit.textEdited.connect(self._on_title_edited)
        self.title_edit.editingFinished.connect(self._flush_title_change)
        self.editor.set_title_widget(self.title_edit)

        # In-note Find & Replace Bar
        self.find_replace_bar = FindReplaceBar(parent=self)
        self.find_replace_bar.find_changed.connect(self._on_find_changed)
        self.find_replace_bar.find_next_requested.connect(self._on_find_next)
        self.find_replace_bar.find_prev_requested.connect(self._on_find_prev)
        self.find_replace_bar.replace_current_requested.connect(self._on_replace_current)
        self.find_replace_bar.replace_all_requested.connect(self._on_replace_all)
        self.find_replace_bar.closed.connect(self.close_find)
        self.find_replace_bar.replace_toggled.connect(self._on_find_replace_toggled)

        self.editor.find_requested.connect(self.open_find)
        self.editor.find_close_requested.connect(self.close_find)

        self.find_replace_bar.setVisible(False)

        # Subtle floating loading spinner for large notes (>= 500 KB) on first open
        self._loading_overlay = _LoadingSpinnerOverlay(parent=self)
        self._loading_overlay.setVisible(False)

        # Startup safeguard overlay for very large notes (>= 2 MB) to prevent slow launch loops
        self._deferred_overlay = QWidget(parent=self)
        self._deferred_overlay.setObjectName("DeferredLargeNoteCard")
        pal = get_active_palette()
        self._deferred_overlay.setStyleSheet(
            """
            QWidget#DeferredLargeNoteCard {
                background-color: rgba(32, 32, 36, 240);
                border: 1px solid #3a3a40;
                border-radius: 12px;
            }
            QLabel#DeferredTitle {
                color: #f5f5f7;
                font-size: 13px;
                font-weight: 600;
                background: transparent;
                border: none;
            }
            QLabel#DeferredSub {
                color: #8e8e93;
                font-size: 11px;
                background: transparent;
                border: none;
            }
            QPushButton#DeferredLoadBtn {
                background-color: __ACCENT__;
                color: __TEXT_ON_ACCENT__;
                border: none;
                border-radius: 6px;
                padding: 6px 16px;
                font-size: 12px;
                font-weight: 600;
            }
            QPushButton#DeferredLoadBtn:hover {
                background-color: __ACCENT_HOVER__;
            }
        """.replace("__ACCENT_HOVER__", pal.accent_hover)
            .replace("__ACCENT__", pal.accent)
            .replace("__TEXT_ON_ACCENT__", pal.text_on_accent)
        )
        def_layout = QVBoxLayout(self._deferred_overlay)
        def_layout.setContentsMargins(22, 18, 22, 18)
        def_layout.setSpacing(8)
        self._deferred_title_label = QLabel("Large note skipped on startup", parent=self._deferred_overlay)
        self._deferred_title_label.setObjectName("DeferredTitle")
        self._deferred_title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        def_layout.addWidget(self._deferred_title_label)

        self._deferred_sub_label = QLabel(
            "Skipped auto-loading to keep startup fast.",
            parent=self._deferred_overlay,
        )
        self._deferred_sub_label.setObjectName("DeferredSub")
        self._deferred_sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        def_layout.addWidget(self._deferred_sub_label)

        self._deferred_load_btn = QPushButton("Load File", parent=self._deferred_overlay)
        self._deferred_load_btn.setObjectName("DeferredLoadBtn")
        self._deferred_load_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._deferred_load_btn.clicked.connect(self._on_load_deferred_note_clicked)
        def_layout.addWidget(self._deferred_load_btn, alignment=Qt.AlignmentFlag.AlignCenter)

        self._deferred_overlay.adjustSize()
        self._deferred_overlay.setVisible(False)

        layout.addWidget(self.editor)

        # Right-bottom Obsidian-style footer: word/char count + Live / Source / Read mode switcher
        self.editor_footer = QWidget(parent=self)
        self.editor_footer.setObjectName("EditorFooter")
        self.editor_footer.setFixedHeight(26)
        footer_layout = QHBoxLayout(self.editor_footer)
        footer_layout.setContentsMargins(14, 2, 14, 2)
        footer_layout.setSpacing(10)
        footer_layout.addStretch()

        self.word_count_label = QLabel("0 words · 0 characters", parent=self.editor_footer)
        self.word_count_label.setObjectName("FooterStatsLabel")
        footer_layout.addWidget(self.word_count_label)

        self._mode_pill = QWidget(parent=self.editor_footer)
        self._mode_pill.setObjectName("EditorModePill")
        pill_layout = QHBoxLayout(self._mode_pill)
        pill_layout.setContentsMargins(2, 2, 2, 2)
        pill_layout.setSpacing(2)

        self._mode_buttons: dict[str, QPushButton] = {}
        for mode_id, mode_label, tip in (
            ("live", "Live", "Live Preview mode (rich rendering while editing)"),
            ("source", "Source", "Source mode (raw Markdown syntax)"),
            ("read", "Read", "Reading mode (read-only rendered view)"),
        ):
            btn = QPushButton(mode_label, parent=self._mode_pill)
            btn.setObjectName("EditorModeBtn")
            btn.setCheckable(True)
            btn.setChecked(mode_id == "live")
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk, m=mode_id: self.set_view_mode(m))
            pill_layout.addWidget(btn)
            self._mode_buttons[mode_id] = btn

        footer_layout.addWidget(self._mode_pill)
        outer_layout.addWidget(self.editor_footer)
        self._apply_footer_styles()

    def _set_empty_state_visible(self, visible: bool) -> None:
        """Toggle between the empty-tab welcome screen and the active note editor."""
        if hasattr(self, "_content_stack"):
            self._content_stack.setCurrentWidget(
                self.empty_state if visible else self._body_container
            )
        if hasattr(self, "breadcrumb_bar") and visible:
            self.breadcrumb_bar.setVisible(False)
        if hasattr(self, "editor_footer"):
            self.editor_footer.setVisible(not visible)

    def resizeEvent(self, event: QResizeEvent) -> None:
        """Reposition floating overlays when the editor panel is resized."""
        super().resizeEvent(event)
        if hasattr(self, "find_replace_bar") and self.find_replace_bar.isVisible():
            self._update_find_bar_geometry()
        if hasattr(self, "_loading_overlay") and self._loading_overlay.isVisible():
            self._position_loading_overlay()
        if hasattr(self, "_deferred_overlay") and self._deferred_overlay.isVisible():
            self._position_deferred_overlay()

    def _position_deferred_overlay(self) -> None:
        """Center the startup large-note prompt card inside the editor panel."""
        self._deferred_overlay.adjustSize()
        ow = self._deferred_overlay.width()
        oh = self._deferred_overlay.height()
        x = max(16, (self.width() - ow) // 2)
        y = max(60, (self.height() - oh) // 2)
        self._deferred_overlay.move(x, y)
        self._deferred_overlay.raise_()

    def show_deferred_large_note(self, note: Note) -> None:
        """Show an instant startup safeguard card instead of auto-loading a huge note."""
        self._load_generation_id += 1
        self._set_empty_state_visible(False)
        self._current_note = note
        self._deferred_large_note = note
        self._pending_load_note = None
        self._is_loading_note = False
        self._loading_overlay.hide()
        self._save_timer.stop()
        self._word_count_timer.stop()
        if self._title_timer.isActive():
            self._title_timer.stop()

        self.export_btn.setEnabled(False)
        self.title_edit.blockSignals(True)
        self.title_edit.setText(note.title)
        self.title_edit.setEnabled(False)
        self.title_edit.blockSignals(False)

        self.editor.blockSignals(True)
        doc, hl, undo_mgr = self.editor.create_fresh_document()
        self.editor.attach_document_state(doc, hl, undo_mgr)
        self.editor.setPlainText("")
        self.editor.setReadOnly(True)
        self.editor._note_dir = note.path.parent
        self.editor.blockSignals(False)

        self.meta_label.setText("Large note skipped on startup")
        self.word_count_label.setText("")
        self._deferred_title_label.setText(f"'{note.title}' was not auto-loaded")
        self._position_deferred_overlay()
        self._deferred_overlay.show()

    def _on_load_deferred_note_clicked(self) -> None:
        """Load the deferred large note on demand when the user clicks Load File."""
        note = self._deferred_large_note
        self._deferred_large_note = None
        self._deferred_overlay.hide()
        if note is not None and note.path.exists():
            self.load_note(note)

    def _position_loading_overlay(self) -> None:
        """Center the large-note loading pill inside the editor panel."""
        self._loading_overlay.adjustSize()
        ow = self._loading_overlay.width()
        oh = self._loading_overlay.height()
        x = max(16, (self.width() - ow) // 2)
        y = max(60, (self.height() - oh) // 2)
        self._loading_overlay.move(x, y)
        self._loading_overlay.raise_()

    def _update_find_bar_geometry(self) -> None:
        """Position Find & Replace bar as a responsive floating overlay below the top-right header."""
        if not hasattr(self, "find_replace_bar"):
            return

        margin_right = 16
        available_w = max(240, self.width() - (margin_right * 2))

        # Responsive width: comfortably up to 400px on wide screens, adapting smoothly on narrow screens
        preferred_w = int(available_w * 0.45)
        bar_w = min(400, max(min(340, available_w), preferred_w))
        if bar_w > available_w:
            bar_w = available_w

        # Vertical position: anchored directly below the tab strip
        top_y = 42
        if hasattr(self, "tab_bar") and self.tab_bar.isVisible():
            tb_bottom = self.tab_bar.geometry().bottom()
            if tb_bottom > 0:
                top_y = tb_bottom + 6

        # Height based on sizeHint (accounts for whether Replace row is open)
        h = self.find_replace_bar.sizeHint().height()
        if h <= 0:
            h = 76 if getattr(self.find_replace_bar, "_replace_visible", False) else 42

        x = max(margin_right, self.width() - bar_w - margin_right)
        self.find_replace_bar.setGeometry(x, top_y, bar_w, h)

    def _on_find_replace_toggled(self, visible: bool) -> None:
        """Recompute floating overlay geometry when Replace row is expanded or collapsed."""
        self._update_find_bar_geometry()

    def open_find(self, replace_mode: bool = False) -> None:
        """Display Find & Replace bar and prefill with current selection if any."""
        cursor = self.editor.textCursor()
        had_text_change = False
        if cursor.hasSelection():
            sel_text = cursor.selectedText()
            if sel_text and "\u2029" not in sel_text and "\n" not in sel_text:
                if self.find_replace_bar.find_input.text() != sel_text:
                    had_text_change = True
                    self.find_replace_bar.find_input.setText(sel_text)

        self.find_replace_bar.set_replace_visible(replace_mode)
        self._update_find_bar_geometry()
        self.find_replace_bar.show()
        self.find_replace_bar.raise_()
        if replace_mode and self.find_replace_bar.find_input.text().strip():
            self.find_replace_bar.focus_replace()
        else:
            self.find_replace_bar.focus_find()

        if not had_text_change:
            self.find_replace_bar.retrigger_search()

    def close_find(self) -> None:
        """Hide Find & Replace bar, clear document highlights, and return focus to editor."""
        self.find_replace_bar.hide()
        self.editor.clear_search()
        self.editor.setFocus()

    def _on_find_changed(self, query: str, match_case: bool, whole_word: bool) -> None:
        curr, total = self.editor.find_matches(query, match_case, whole_word)
        self.find_replace_bar.set_match_status(curr, total)

    def _on_find_next(self) -> None:
        curr, total = self.editor.find_next()
        self.find_replace_bar.set_match_status(curr, total)

    def _on_find_prev(self) -> None:
        curr, total = self.editor.find_prev()
        self.find_replace_bar.set_match_status(curr, total)

    def _on_replace_current(self, replacement: str) -> None:
        curr, total = self.editor.replace_current(replacement)
        self.find_replace_bar.set_match_status(curr, total)

    def _on_replace_all(
        self, query: str, replacement: str, match_case: bool, whole_word: bool
    ) -> None:
        self.editor.replace_all(query, replacement, match_case, whole_word)
        self.find_replace_bar.set_match_status(0, 0)

    def _on_title_enter_or_down(self) -> None:
        """Move cursor from title edit into the start of the markdown editor body."""
        self._flush_title_change()
        self.editor.setFocus()
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)

    def _on_up_at_top(self) -> None:
        """Jump focus back into title edit when pressing Up arrow at position (0, 0)."""
        self.editor.verticalScrollBar().setValue(0)
        self.title_edit.setFocus()
        self.title_edit.setCursorPosition(len(self.title_edit.text()))

    def _on_title_edited(self, text: str) -> None:
        self._title_timer.start()

    def _flush_title_change(self) -> None:
        if self._title_timer.isActive():
            self._title_timer.stop()
        new_title = self.title_edit.text().strip()
        if not new_title:
            return
        if self._current_note is not None:
            if new_title != self._current_note.title:
                self.title_changed.emit(new_title)
        else:
            if self._save_timer.isActive():
                self._save_timer.stop()
            self.create_note_with_title.emit(new_title, self.editor.toPlainText())

    def _show_export_menu(self) -> None:
        """Display export format menu and launch native desktop file chooser."""
        if self._current_note is None and not self.editor.toPlainText().strip():
            return

        menu = QMenu(self)
        pdf_action = menu.addAction("Export as PDF (.pdf)")
        html_dark_action = menu.addAction("Export as HTML (Dark)")
        html_light_action = menu.addAction("Export as HTML (Light)")
        md_action = menu.addAction("Export as Markdown (.md)")

        action = menu.exec(self.export_btn.mapToGlobal(QPoint(0, self.export_btn.height() + 2)))
        if not action:
            return

        title = self.get_title()
        safe_title = "".join(c for c in title if c.isalnum() or c in (" ", "-", "_")).strip() or "Untitled"
        content = self.get_content()

        doc_dir = Path.home() / "Documents"
        if not doc_dir.exists():
            doc_dir = Path.home()

        if action == pdf_action:
            default_path = str(doc_dir / f"{safe_title}.pdf")
            file_path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Note as PDF",
                default_path,
                "PDF Documents (*.pdf);;All Files (*)",
            )
            if file_path:
                target = Path(file_path)
                if not target.suffix:
                    target = target.with_suffix(".pdf")
                from utils.exporter import export_note_to_pdf
                if export_note_to_pdf(title, content, target):
                    QToolTip.showText(
                        self.export_btn.mapToGlobal(QPoint(0, 0)),
                        f"Exported {target.name} successfully!",
                        self.export_btn,
                    )
        elif action in (html_dark_action, html_light_action):
            is_dark = (action == html_dark_action)
            default_path = str(doc_dir / f"{safe_title}.html")
            file_path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Note as HTML",
                default_path,
                "HTML Documents (*.html);;All Files (*)",
            )
            if file_path:
                target = Path(file_path)
                if not target.suffix:
                    target = target.with_suffix(".html")
                from utils.exporter import export_note_to_html
                if export_note_to_html(title, content, target, dark_theme=is_dark):
                    QToolTip.showText(
                        self.export_btn.mapToGlobal(QPoint(0, 0)),
                        f"Exported {target.name} successfully!",
                        self.export_btn,
                    )
        elif action == md_action:
            default_path = str(doc_dir / f"{safe_title}.md")
            file_path, _ = QFileDialog.getSaveFileName(
                self,
                "Export Note as Markdown",
                default_path,
                "Markdown Documents (*.md);;All Files (*)",
            )
            if file_path:
                target = Path(file_path)
                if not target.suffix:
                    target = target.with_suffix(".md")
                try:
                    target.write_text(content, encoding="utf-8")
                    QToolTip.showText(
                        self.export_btn.mapToGlobal(QPoint(0, 0)),
                        f"Exported {target.name} successfully!",
                        self.export_btn,
                    )
                except Exception:
                    pass

    def export_current_note(self) -> None:
        """Trigger export menu from shortcut (Ctrl+E)."""
        self._show_export_menu()

    def _show_shortcuts_dialog(self) -> None:
        """Open the modern keyboard shortcuts reference cheatsheet modal."""
        from ui.shortcuts_dialog import ModernShortcutsDialog
        ModernShortcutsDialog.show_shortcuts(self.window())

    def _current_style_signature(self) -> Tuple[float, int, str]:
        """Return (ui_scale, font_size_pt, font_family) for cache style validation."""
        return (
            float(getattr(self.editor, "ui_scale", 1.0)),
            int(getattr(self.editor, "_font_size_pt", 12)),
            str(getattr(self.editor, "_font_family", "")),
        )

    def _save_active_viewport_state(self) -> None:
        """Persist current scroll and cursor state into the active cached note entry."""
        if self._active_cached_path is None or self._is_loading_note:
            return
        entry = self._doc_cache.peek(self._active_cached_path)
        if entry is None or entry.document is not self.editor.document():
            return
        cur = self.editor.textCursor()
        entry.scroll_y = self.editor.verticalScrollBar().value()
        entry.cursor_anchor = cur.anchor()
        entry.cursor_pos = cur.position()
        ui_scale, font_size_pt, font_family = self._current_style_signature()
        entry.ui_scale = ui_scale
        entry.font_size_pt = font_size_pt
        entry.font_family = font_family

    def sync_active_cache_stat(self, path: Optional[Path] = None) -> None:
        """Synchronize the cached entry's disk mtime/size after an internal save."""
        target = path if path is not None else self._active_cached_path
        if target is None:
            return
        sig = get_file_stat_signature(target)
        if sig is not None:
            text_bytes = (
                len(self.editor.undo_manager.current_text)
                if target == self._active_cached_path
                else None
            )
            self._doc_cache.update_stat(target, sig[0], sig[1], text_bytes=text_bytes)

    def register_created_note_in_cache(self, note: Note) -> None:
        """Bind the currently active document to a newly created note path in the LRU cache."""
        sig = get_file_stat_signature(note.path)
        if sig is None:
            return
        ui_scale, font_size_pt, font_family = self._current_style_signature()
        cur = self.editor.textCursor()
        entry = CachedNoteDocument(
            path=note.path,
            document=self.editor.document(),
            highlighter=self.editor.highlighter,
            undo_manager=self.editor.undo_manager,
            scroll_y=self.editor.verticalScrollBar().value(),
            cursor_anchor=cur.anchor(),
            cursor_pos=cur.position(),
            mtime_ns=sig[0],
            size_bytes=sig[1],
            text_bytes=len(self.editor.undo_manager.current_text),
            ui_scale=ui_scale,
            font_size_pt=font_size_pt,
            font_family=font_family,
        )
        self._active_cached_path = note.path
        self._doc_cache.put(entry, active_path=self._active_cached_path)

    def rename_cached_note(self, old_path: Path, new_path: Path) -> None:
        """Move a cached note entry and update any open tab when its backing file is renamed."""
        self._doc_cache.rename(old_path, new_path)
        if self._active_cached_path == old_path:
            self._active_cached_path = new_path
        if hasattr(self, "tab_bar"):
            self.tab_bar.update_tab_path(old_path, new_path, new_path.stem)
        if hasattr(self, "breadcrumb_bar") and self._current_note is not None and self._current_note.path == new_path:
            self.breadcrumb_bar.set_path(new_path, self.editor._vault_root)

    def rename_cached_folder(self, old_folder: Path, new_folder: Path) -> None:
        """Re-key all cached note entries and open tabs inside old_folder when the folder is moved."""
        self._doc_cache.rename_folder(old_folder, new_folder)
        if self._active_cached_path is not None and old_folder in self._active_cached_path.parents:
            try:
                rel = self._active_cached_path.relative_to(old_folder)
                self._active_cached_path = new_folder / rel
            except ValueError:
                pass
        if hasattr(self, "tab_bar"):
            self.tab_bar.update_folder_prefix(old_folder, new_folder)
        if hasattr(self, "breadcrumb_bar") and self._current_note is not None:
            self.breadcrumb_bar.set_path(self._current_note.path, self.editor._vault_root)

    def invalidate_note_cache(self, path: Path) -> None:
        """Evict a specific note from the document cache."""
        self._doc_cache.evict(path, active_path=self._active_cached_path)
        if self._active_cached_path == path:
            self._active_cached_path = None

    def invalidate_folder_cache(self, folder_path: Path) -> None:
        """Evict all cached notes located inside a renamed or deleted folder."""
        self._doc_cache.evict_folder(folder_path, active_path=self._active_cached_path)
        if self._active_cached_path is not None and (
            self._active_cached_path == folder_path
            or folder_path in self._active_cached_path.parents
        ):
            self._active_cached_path = None

    def clear_inactive_note_cache(self) -> None:
        """Evict all inactive cached documents (e.g. after zoom, font, or sync changes)."""
        self._doc_cache.clear(keep_path=self._active_cached_path)

    def set_pending_restore_state(self, path: Path, cursor_pos: int, scroll_y: int) -> None:
        """Schedule cursor and scroll restoration for the next load of `path`."""
        self._pending_restore_state = (path, max(0, cursor_pos), max(0, scroll_y))

    def restore_viewport_state(self, cursor_pos: int, scroll_y: int) -> None:
        """Restore caret position and vertical scroll offset on the active document cleanly."""
        doc = self.editor.document()
        doc_len = max(0, doc.characterCount() - 1)
        clamped_pos = max(0, min(doc_len, cursor_pos))

        cur = QTextCursor(doc)
        cur.setPosition(clamped_pos)
        self.editor.setTextCursor(cur)
        self.editor.undo_manager.update_cursor(clamped_pos, clamped_pos)
        self.editor.highlighter.active_block_number = cur.block().blockNumber()
        self.editor.highlighter.cursor_pos_in_block = cur.positionInBlock()
        self.editor.verticalScrollBar().setValue(max(0, scroll_y))
        self.editor.reset_horizontal_scroll()
        QTimer.singleShot(0, self.editor.reset_horizontal_scroll)
        self.editor.viewport().update()

    def jump_to_line_and_select(self, line_number: int, column: int = 0, length: int = 0) -> bool:
        """Scroll the editor to 1-based `line_number` and highlight `length` chars from `column`."""
        doc = self.editor.document()
        block_idx = max(0, min(doc.blockCount() - 1, line_number - 1))
        block = doc.findBlockByNumber(block_idx)
        if not block.isValid():
            return False

        col = max(0, min(len(block.text()), column))
        start_pos = block.position() + col
        end_pos = min(block.position() + len(block.text()), start_pos + max(0, length))

        cur = QTextCursor(doc)
        cur.setPosition(start_pos)
        if end_pos > start_pos:
            cur.setPosition(end_pos, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cur)
        self.editor.highlighter.active_block_number = block.blockNumber()
        self.editor.highlighter.cursor_pos_in_block = cur.positionInBlock()
        self.editor.ensureCursorVisible()
        self.editor.setFocus()
        self.editor.viewport().update()
        return True

    def _finalize_loaded_content(
        self,
        note: Note,
        cleaned_content: str,
        *,
        mtime_ns: Optional[int],
        size_bytes: Optional[int],
    ) -> None:
        """Populate a fresh QTextDocument with `cleaned_content`, cache it, and refresh UI."""
        self.editor._table_scroll_x.clear()
        self.editor._code_scroll_x.clear()
        self.editor._copied_code_block = None
        self.editor._scrollbar_drag = None
        self.editor._transient_scrollbar.hide_immediately()
        self._word_count_timer.stop()

        self.editor.blockSignals(True)
        doc, hl, undo_mgr = self.editor.create_fresh_document()
        self.editor.attach_document_state(doc, hl, undo_mgr)
        self.editor.setPlainText(cleaned_content)
        self.editor.setReadOnly(False)
        self.editor.viewport().update()
        self.editor.blockSignals(False)

        self._is_loading_note = False
        self._pending_load_note = None
        self._loading_overlay.hide()

        restored_cursor_pos = 0
        restored_scroll_y = 0
        restored = False
        if self._pending_restore_state is not None:
            restore_path, r_pos, r_scroll = self._pending_restore_state
            self._pending_restore_state = None
            if restore_path == note.path:
                self.restore_viewport_state(r_pos, r_scroll)
                cur = self.editor.textCursor()
                restored_cursor_pos = cur.position()
                restored_scroll_y = self.editor.verticalScrollBar().value()
                restored = True
        if not restored:
            first_block = doc.firstBlock()
            if first_block.isValid():
                end_first_pos = first_block.position() + len(first_block.text())
                cur = QTextCursor(doc)
                cur.setPosition(end_first_pos)
                self.editor.setTextCursor(cur)
                self.editor.highlighter.active_block_number = first_block.blockNumber()
                self.editor.highlighter.cursor_pos_in_block = cur.positionInBlock()
                self.editor.highlighter.rehighlightBlock(first_block)
                restored_cursor_pos = cur.position()

        if mtime_ns is not None and size_bytes is not None:
            ui_scale, font_size_pt, font_family = self._current_style_signature()
            entry = CachedNoteDocument(
                path=note.path,
                document=doc,
                highlighter=hl,
                undo_manager=undo_mgr,
                scroll_y=restored_scroll_y,
                cursor_anchor=restored_cursor_pos,
                cursor_pos=restored_cursor_pos,
                mtime_ns=mtime_ns,
                size_bytes=size_bytes,
                text_bytes=len(cleaned_content),
                ui_scale=ui_scale,
                font_size_pt=font_size_pt,
                font_family=font_family,
            )
            self._active_cached_path = note.path
            self._doc_cache.put(entry, active_path=self._active_cached_path)
        else:
            self._active_cached_path = None

        self._session_image_refs = extract_local_image_refs(cleaned_content)
        self.update_meta(note)
        self._update_word_count()

        if hasattr(self, "find_replace_bar") and self.find_replace_bar.isVisible() and self.find_replace_bar.find_input.text():
            self.find_replace_bar.retrigger_search()
        else:
            self.editor.clear_search()

    def _on_async_note_loaded(
        self,
        gen_id: int,
        path: Path,
        cleaned_content: str,
        mtime_ns: int,
        size_bytes: int,
    ) -> None:
        """Apply asynchronously read large note content if the request is still active."""
        if gen_id != self._load_generation_id:
            return
        note = self._pending_load_note
        if note is None or note.path != path:
            return
        note.content = cleaned_content
        self._finalize_loaded_content(
            note,
            cleaned_content,
            mtime_ns=mtime_ns,
            size_bytes=size_bytes,
        )
        self.note_loaded.emit()

    def _on_async_note_failed(self, gen_id: int, path: Path) -> None:
        """Gracefully recover if an async large-note read failed."""
        if gen_id != self._load_generation_id:
            return
        self._is_loading_note = False
        self._pending_load_note = None
        self._loading_overlay.hide()
        self.editor._close_table_cell_editor(commit=False)
        self.editor._close_code_block_editor(commit=False)
        self.editor.setReadOnly(self.editor.view_mode == "read")
        self.meta_label.setText("Could not load note")

    def _on_editor_image_pasted_internal(self) -> None:
        """Track newly pasted image refs in this editing session and forward signal."""
        self._session_image_refs |= extract_local_image_refs(self.editor.toPlainText())
        self.image_pasted.emit()

    def cleanup_removed_images(self) -> List[Path]:
        """Trash orphaned image files removed from the active note since it was opened."""
        if (
            self._current_note is None
            or self._is_loading_note
            or self._deferred_large_note is not None
            or not self._session_image_refs
        ):
            return []
        current_refs = extract_local_image_refs(self.editor.toPlainText())
        removed_refs = self._session_image_refs - current_refs
        if not removed_refs:
            return []
        cleaned = cleanup_orphaned_images(
            self._current_note.path,
            removed_refs,
            trash_root=self.editor._vault_root,
        )
        self._session_image_refs = current_refs
        return cleaned

    def load_note(self, note: Optional[Note]) -> None:
        """Load note markdown using the LRU QTextDocument cache or async loader for >= 500 KB files."""
        if self._current_note is not None and (note is None or note.path != self._current_note.path):
            self.cleanup_removed_images()
        self._load_generation_id += 1
        gen_id = self._load_generation_id
        self._save_active_viewport_state()

        self._current_note = note
        self._deferred_large_note = None
        self._deferred_overlay.hide()
        self.editor._note_dir = note.path.parent if note is not None else self.editor._vault_root
        self._pending_load_note = None
        self._is_loading_note = False
        self._loading_overlay.hide()
        self.editor._close_table_cell_editor(commit=False)
        self.editor._close_code_block_editor(commit=False)
        self.editor.setReadOnly(self.editor.view_mode == "read")
        self._save_timer.stop()
        self._word_count_timer.stop()
        self.editor.slash_palette.hide()
        if hasattr(self.editor, "format_toolbar"):
            self.editor.format_toolbar.hide()
        if self._title_timer.isActive():
            self._title_timer.stop()

        if note is None:
            self._pending_restore_state = None
            self._active_cached_path = None
            self._session_image_refs = set()
            self.export_btn.setEnabled(False)
            self.title_edit.blockSignals(True)
            self.title_edit.setText("")
            self.title_edit.setEnabled(True)
            self.title_edit.blockSignals(False)

            self.editor.blockSignals(True)
            doc, hl, undo_mgr = self.editor.create_fresh_document()
            self.editor.attach_document_state(doc, hl, undo_mgr)
            self.editor.setPlainText("")
            self.meta_label.setText("No note selected")
            self.word_count_label.setText("0 words · 0 characters")
            self.editor._transient_scrollbar.hide_immediately()
            self.editor.blockSignals(False)
            if hasattr(self, "breadcrumb_bar"):
                self.breadcrumb_bar.set_path(None, self.editor._vault_root)
            self._set_empty_state_visible(True)
            self.note_loaded.emit()
            return

        self._set_empty_state_visible(False)
        if hasattr(self, "breadcrumb_bar"):
            self.breadcrumb_bar.set_path(note.path, self.editor._vault_root)

        self.export_btn.setEnabled(True)
        self.title_edit.setEnabled(True)
        self.title_edit.blockSignals(True)
        self.title_edit.setText(note.title)
        self.title_edit.blockSignals(False)

        stat_sig = get_file_stat_signature(note.path)
        mtime_ns = stat_sig[0] if stat_sig is not None else None
        size_bytes = stat_sig[1] if stat_sig is not None else None

        # 1. Fast path: LRU QTextDocument cache hit (~20 ms even on 1M-word files)
        if stat_sig is not None:
            ui_scale, font_size_pt, font_family = self._current_style_signature()
            cached = self._doc_cache.get(
                note.path,
                mtime_ns=mtime_ns,
                size_bytes=size_bytes,
                ui_scale=ui_scale,
                font_size_pt=font_size_pt,
                font_family=font_family,
                active_path=self._active_cached_path,
            )
            if cached is not None:
                self.editor._table_scroll_x.clear()
                self.editor._code_scroll_x.clear()
                self.editor._copied_code_block = None
                self.editor._scrollbar_drag = None
                self.editor._transient_scrollbar.hide_immediately()

                self.editor.blockSignals(True)
                self.editor.attach_document_state(
                    cached.document,
                    cached.highlighter,
                    cached.undo_manager,
                    scroll_y=cached.scroll_y,
                    cursor_anchor=cached.cursor_anchor,
                    cursor_pos=cached.cursor_pos,
                )
                self.editor.blockSignals(False)

                self._active_cached_path = note.path
                self._session_image_refs = extract_local_image_refs(self.editor.toPlainText())
                self.update_meta(note)
                self._update_word_count()
                if hasattr(self, "find_replace_bar") and self.find_replace_bar.isVisible() and self.find_replace_bar.find_input.text():
                    self.find_replace_bar.retrigger_search()
                else:
                    self.editor.clear_search()
                self.note_loaded.emit()
                return

        # 2. Large-file uncached path (>= 500 KB): show non-intrusive loader and read in background
        if (
            stat_sig is not None
            and size_bytes is not None
            and size_bytes >= LARGE_NOTE_LOADER_BYTES
            and not note.has_loaded_content
        ):
            self._is_loading_note = True
            self._pending_load_note = note
            self._active_cached_path = None
            self.editor.blockSignals(True)
            doc, hl, undo_mgr = self.editor.create_fresh_document()
            self.editor.attach_document_state(doc, hl, undo_mgr)
            self.editor.setReadOnly(True)
            self.editor.blockSignals(False)

            self.meta_label.setText("Loading...")
            self.word_count_label.setText("Loading...")
            self._position_loading_overlay()
            self._loading_overlay.show()
            self._loading_overlay.repaint()

            worker = AsyncNoteLoadWorker(gen_id, note.path)
            worker.signals.loaded.connect(self._on_async_note_loaded)
            worker.signals.failed.connect(self._on_async_note_failed)
            self._load_pool.start(worker)
            return

        # 3. Normal-sized note (< 500 KB) or synthetic/pre-loaded Note: synchronous load
        cleaned_content = clean_note_markdown(note.content)
        self._finalize_loaded_content(
            note,
            cleaned_content,
            mtime_ns=mtime_ns,
            size_bytes=size_bytes,
        )
        self.note_loaded.emit()

    def set_vault_root(self, root_dir: Path) -> None:
        """Set vault root directory for resolving relative Markdown image paths and paste targets."""
        self.editor._vault_root = root_dir
        if self.editor._note_dir is None:
            self.editor._note_dir = root_dir
        if hasattr(self, "tab_bar"):
            self.tab_bar.set_root_dir(root_dir)
        if hasattr(self, "breadcrumb_bar"):
            cur_path = self._current_note.path if self._current_note is not None else None
            self.breadcrumb_bar.set_path(cur_path, root_dir)

    def update_meta(self, note: Note) -> None:
        """Update only the metadata header without reloading the editor document."""
        self._set_empty_state_visible(False)
        self._current_note = note
        self.editor._note_dir = note.path.parent
        if hasattr(self, "breadcrumb_bar"):
            self.breadcrumb_bar.set_path(note.path, self.editor._vault_root)
        self.export_btn.setEnabled(True)
        self.title_edit.setEnabled(True)
        folder_name = note.path.parent.name
        self.meta_label.setText(f"{folder_name}  •  Edited {note.formatted_time}")
        if not self.title_edit.hasFocus() and self.title_edit.text() != note.title:
            self.title_edit.blockSignals(True)
            self.title_edit.setText(note.title)
            self.title_edit.blockSignals(False)

    def set_backup_changes_count(self, count: int) -> None:
        """Update the top-right cloud backup icon with a pending changes indicator."""
        has_changes = count > 0
        color = "#e5a93c" if has_changes else "#8e8e93"
        self.backup_btn.setIcon(create_backup_icon(color, size=15, has_dot=has_changes))
        tip = (
            f"Cloud Backup & Version History ({count} unsynced changes)"
            if has_changes
            else "Cloud Backup & Version History (Ctrl+Shift+B)"
        )
        self.backup_btn.setToolTip(tip)

    def get_title(self) -> str:
        """Return the current title edit text."""
        return self.title_edit.text().strip() or "Untitled"

    def get_content(self) -> str:
        """Return the pure plain-text Markdown content."""
        return self.editor.toPlainText()

    def _on_text_changed(self) -> None:
        block_count = self.editor.document().blockCount()
        if block_count > 2000:
            self._word_count_timer.setInterval(900)
            self._word_count_timer.start()
            self._save_timer.setInterval(max(self._base_save_delay_ms, 1500))
        elif block_count > 400:
            self._word_count_timer.setInterval(300)
            self._word_count_timer.start()
            self._save_timer.setInterval(self._base_save_delay_ms)
        else:
            self._word_count_timer.stop()
            self._update_word_count()
            self._save_timer.setInterval(self._base_save_delay_ms)
        self._save_timer.start()
        if hasattr(self, "find_replace_bar") and self.find_replace_bar.isVisible() and self.find_replace_bar.find_input.text():
            self.find_replace_bar.retrigger_search()

    def _update_word_count(self) -> None:
        text = self.editor.toPlainText()
        words = count_words_fast(text)
        chars = len(text)
        word_unit = "word" if words == 1 else "words"
        char_unit = "character" if chars == 1 else "characters"
        self.word_count_label.setText(f"{words} {word_unit}  ·  {chars} {char_unit}")

    def set_view_mode(self, mode: str, *, emit_signal: bool = True) -> None:
        """Switch the editor between 'live', 'source', and 'read' modes and update footer pills."""
        if mode not in ("live", "source", "read"):
            return
        changed = self.editor.view_mode != mode
        self.editor.set_view_mode(mode)
        for m_id, btn in self._mode_buttons.items():
            btn.setChecked(m_id == mode)
        self._apply_footer_styles()
        if emit_signal and changed:
            self.view_mode_changed.emit(mode)

    def _apply_footer_styles(self) -> None:
        """Apply theme-aware colors to the bottom-right editor footer and mode switcher."""
        if not hasattr(self, "editor_footer"):
            return
        pal = get_active_palette()
        scale = getattr(self, "_ui_scale", 1.0) or 1.0
        pt = max(9, int(round(11 * scale)))
        self.editor_footer.setStyleSheet(
            f"QWidget#EditorFooter {{ background-color: {pal.bg_editor}; border-top: 1px solid {pal.border_subtle}; }}"
        )
        self.word_count_label.setStyleSheet(
            f"color: {pal.text_dim}; font-size: {pt}px; background: transparent;"
        )
        self._mode_pill.setStyleSheet(f"""
            QWidget#EditorModePill {{
                background-color: {pal.bg_surface};
                border: 1px solid {pal.border_default};
                border-radius: 6px;
            }}
            QPushButton#EditorModeBtn {{
                background-color: transparent;
                color: {pal.text_muted};
                border: none;
                border-radius: 4px;
                padding: 2px 8px;
                font-size: {max(9, int(round(10 * scale)))}px;
                font-weight: 500;
            }}
            QPushButton#EditorModeBtn:hover {{
                color: {pal.text_primary};
                background-color: {pal.bg_hover};
            }}
            QPushButton#EditorModeBtn:checked {{
                background-color: {pal.bg_selected};
                color: {pal.text_primary};
                border: 1px solid {pal.border_default};
                font-weight: 600;
            }}
        """)

    def flush_pending_save(self) -> None:
        """Immediately flush any pending debounced save before application exit or switch."""
        if self._is_loading_note:
            return
        if self._title_timer.isActive():
            self._flush_title_change()
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._trigger_auto_save()

    def _trigger_auto_save(self) -> None:
        """Emit save signal with latest Markdown text."""
        if self._is_loading_note:
            return
        content = self.editor.toPlainText()
        if self._current_note is None:
            pending_title = self.title_edit.text().strip()
            if pending_title:
                if self._title_timer.isActive():
                    self._title_timer.stop()
                self.create_note_with_title.emit(pending_title, content)
            elif content.strip():
                self.create_note_with_content.emit(content)
        else:
            self.content_saved.emit(content)

    def zoom_in(self) -> None:
        """Request UI zoom in."""
        self.zoom_in_requested.emit()

    def zoom_out(self) -> None:
        """Request UI zoom out."""
        self.zoom_out_requested.emit()

    def zoom_reset(self) -> None:
        """Request UI zoom reset."""
        self.zoom_reset_requested.emit()

    def toggle_word_wrap(self) -> bool:
        """Toggle soft word wrap on the underlying markdown editor."""
        return self.editor.toggle_word_wrap()

    def set_ui_scale(self, scale: float) -> None:
        """Propagate UI scale to markdown editor."""
        self.editor.set_ui_scale(scale)

    def apply_config(
        self,
        config: Any,
        ui_scale: float = 1.0,
        *,
        _skip_rehighlight: bool = False,
    ) -> None:
        """Apply live configuration settings to the editor canvas, skipping redundant relayout/rehighlight."""
        if hasattr(config, "general") and hasattr(config.general, "ui_scale"):
            ui_scale = getattr(config.general, "ui_scale", 1.0)
        self.editor.set_ui_scale(ui_scale)

        pal = get_active_palette()
        needs_rehighlight = False
        needs_cache_clear = False
        scaled_font_size: Optional[int] = None

        if hasattr(config, "editor"):
            self._base_save_delay_ms = config.editor.auto_save_delay_ms
            self._save_timer.setInterval(self._base_save_delay_ms)

            scaled_font_size = max(8, int(round(config.editor.font_size * ui_scale)))
            eff_family = (
                config.editor.font_family
                if config.editor.font_family and config.editor.font_family != "System"
                else ""
            )
            h_pad = getattr(config.editor, "horizontal_padding", 36)
            scaled_h_pad = max(8, int(round(h_pad * ui_scale)))
            readable_line = bool(getattr(config.editor, "readable_line_length", True))
            readable_width = max(860, int(getattr(config.editor, "readable_line_width", 860)))
            typo_sig = (scaled_font_size, eff_family, scaled_h_pad, readable_line, readable_width, ui_scale, pal.name)
            typo_changed = typo_sig != getattr(self, "_last_typo_sig", None)

            if typo_changed:
                self._last_typo_sig = typo_sig
                self.editor._font_size_pt = scaled_font_size
                if eff_family:
                    self.editor._font_family = eff_family
                font = self.editor.font()
                font.setPointSize(scaled_font_size)
                if eff_family:
                    font.setFamily(eff_family)
                self.editor.setFont(font)
                self.editor.document().setDefaultFont(font)

                # Scale note title font size proportionally with ui_scale (default 26px)
                scaled_title_pt = max(16, int(round(26 * ui_scale)))
                title_font = self.title_edit.font()
                title_font.setPixelSize(scaled_title_pt)
                title_font.setWeight(QFont.Weight.Bold)
                self.title_edit.setFont(title_font)
                self.title_edit.document().setDefaultFont(title_font)
                self.title_edit.setStyleSheet(f"""
                    QTextEdit#NoteTitleEdit {{
                        background-color: transparent;
                        border: none;
                        color: {pal.text_primary};
                        font-size: {scaled_title_pt}px;
                        font-weight: 700;
                        padding: 8px 4px 4px 4px;
                        selection-background-color: {pal.accent};
                    }}
                    QTextEdit#NoteTitleEdit:focus {{
                        border: none;
                        background-color: transparent;
                    }}
                    QTextEdit#NoteTitleEdit:disabled {{
                        color: {pal.text_disabled};
                    }}
                """)
                self.title_edit._sync_height()
                self.editor._horizontal_padding = scaled_h_pad
                self.editor._readable_line_length = readable_line
                self.editor._max_readable_width = readable_width
                self.editor._refresh_editor_style(force=True)
                self.editor.sticky_scroll.set_horizontal_padding(max(4, int(round(4 * ui_scale))))
                self.editor._update_bottom_overscroll_margin()
                needs_rehighlight = True
                needs_cache_clear = True

            mode = QTextEdit.LineWrapMode.WidgetWidth if config.editor.word_wrap else QTextEdit.LineWrapMode.NoWrap
            if self.editor.lineWrapMode() != mode:
                self.editor.setLineWrapMode(mode)
                self.editor.reset_horizontal_scroll()
                if config.editor.word_wrap and hasattr(self.editor, "_transient_h_scrollbar"):
                    self.editor._transient_h_scrollbar.hide_immediately()
            h_pol = (
                Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                if config.editor.word_wrap
                else Qt.ScrollBarPolicy.ScrollBarAsNeeded
            )
            if self.editor.horizontalScrollBarPolicy() != h_pol:
                self.editor.setHorizontalScrollBarPolicy(h_pol)

            if typo_changed or self.editor._tab_size != config.editor.tab_size:
                metrics = self.editor.fontMetrics()
                self.editor._tab_size = config.editor.tab_size
                self.editor.setTabStopDistance(float(metrics.horizontalAdvance(' ') * config.editor.tab_size))

            show_sticky = getattr(config.editor, "sticky_scroll", True)
            if self.editor.sticky_scroll._enabled_by_setting != show_sticky or typo_changed:
                self.editor.sticky_scroll.set_enabled_by_setting(show_sticky)
                self.editor._sync_viewport_overlays()
            if hasattr(self, "breadcrumb_bar"):
                self.breadcrumb_bar.set_enabled_by_setting(getattr(config.editor, "show_breadcrumbs", True))
            cfg_view_mode = getattr(config.editor, "view_mode", "live")
            if cfg_view_mode in ("live", "source", "read") and self.editor.view_mode != cfg_view_mode:
                self.set_view_mode(cfg_view_mode, emit_signal=False)

        # Scale status/metadata labels & chrome only when scale or theme changed
        chrome_sig = (ui_scale, pal.name)
        if chrome_sig != getattr(self, "_last_chrome_sig", None):
            self._last_chrome_sig = chrome_sig
            scaled_meta_pt = max(8, int(round(11 * ui_scale)))
            self.meta_label.setStyleSheet(f"color: {pal.text_dim}; font-size: {scaled_meta_pt}px; background: transparent;")
            if hasattr(self, "_header_container"):
                self._header_container.setStyleSheet(
                    f"QWidget#EditorTopBar {{ background-color: {pal.bg_tab_bar}; border-bottom: 1px solid {pal.border_subtle}; }}"
                )
            self._apply_footer_styles()
            if hasattr(self, "tab_bar"):
                self.tab_bar._apply_styles()
            if hasattr(self, "breadcrumb_bar"):
                self.breadcrumb_bar.refresh_theme()
            self.editor.highlighter.ui_scale = ui_scale
            needs_rehighlight = True

        if hasattr(config, "markdown"):
            render_latex = getattr(config.markdown, "render_latex", True)
            render_mermaid = getattr(config.markdown, "render_mermaid", True)
            smart_list = getattr(config.markdown, "smart_list", True)
            code_line_numbers = getattr(config.markdown, "code_line_numbers", False)
            self.editor.smart_list = smart_list
            md_sig = (render_latex, render_mermaid, code_line_numbers)
            if md_sig != getattr(self, "_last_md_sig", None):
                self._last_md_sig = md_sig
                self.editor.render_latex = render_latex
                self.editor.render_mermaid = render_mermaid
                self.editor.code_line_numbers = code_line_numbers
                needs_rehighlight = True
                needs_cache_clear = True

        if needs_cache_clear:
            self.clear_inactive_note_cache()
            self._save_active_viewport_state()
        if needs_rehighlight and not _skip_rehighlight:
            self.editor.highlighter.rehighlight()
            self.editor.viewport().update()
        if scaled_font_size is not None:
            self.zoom_changed.emit(scaled_font_size)

    def refresh_theme(self, config: Any, ui_scale: float = 1.0) -> None:
        """Re-apply theme colors to the editor, tab bar, highlighter, and popups."""
        self.apply_config(config, ui_scale=ui_scale, _skip_rehighlight=True)
        self.editor.highlighter.refresh_theme()
        self.editor.highlighter.rehighlight()
        if hasattr(self.editor, "format_toolbar") and hasattr(self.editor.format_toolbar, "refresh_theme"):
            self.editor.format_toolbar.refresh_theme()
        if hasattr(self.editor, "slash_palette") and hasattr(self.editor.slash_palette, "refresh_theme"):
            self.editor.slash_palette.refresh_theme()
        if hasattr(self, "find_replace_bar") and hasattr(self.find_replace_bar, "refresh_theme"):
            self.find_replace_bar.refresh_theme()
        if hasattr(self, "empty_state"):
            self.empty_state.refresh_theme()
        self.editor.sticky_scroll.refresh_theme()
        self.editor.scroll_to_top_btn.update()
        self.editor.scroll_to_bottom_btn.update()
        self.editor.viewport().update()
