"""Main application window with 3-column collapsible splitter layout."""

from __future__ import annotations

from pathlib import Path
import time
from typing import List, Optional, Union

from PyQt6.QtCore import QEasingCurve, QEvent, QFileSystemWatcher, QSize, QTimer, QVariantAnimation, Qt
from PyQt6.QtGui import QCloseEvent, QColor, QDragEnterEvent, QDropEvent, QIcon, QKeyEvent, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtWidgets import QApplication, QMainWindow, QMessageBox, QSplitter, QStackedWidget, QWidget

from core.config import ConfigManager
from core.file_ops_undo import FileOpRecord, FileOperationUndoStack
from core.note import Note
from core.storage import StorageManager
from ui.backup_panel import BackupPanel
from ui.dialogs import ModernConfirmDialog, ModernInputDialog, ModernMessageDialog
from ui.editor import EditorPanel
from ui.explorer_sidebar import ExplorerSidebar
from ui.global_search_dialog import GlobalSearchDialog
from ui.note_list import NoteListPanel
from ui.outline_panel import OutlinePanel
from ui.quick_open_dialog import QuickOpenDialog
from ui.sidebar import FolderSidebar
from utils.doc_cache import STARTUP_DEFER_LOAD_BYTES, get_file_stat_signature
from utils.file_validator import MAX_FOLDER_NAME_LENGTH, validate_folder_name, validate_markdown_file
from utils.note_io import AsyncSaveQueue, note_matches_query
from utils.paths import (
    classify_dropped_local_paths,
    extract_local_paths_from_mime,
    folder_contains_pinned_items,
    is_invalid_folder_transfer,
    resolve_copy_target_path,
    should_accept_external_file_drag,
)
from utils.sorting import normalize_sort_order, sort_notes

ZOOM_STEPS: tuple[float, ...] = (0.75, 0.85, 0.9, 1.0, 1.1, 1.25, 1.4, 1.6, 1.8, 2.0)


class _CollapsibleStackedWidget(QStackedWidget):
    """QStackedWidget that collapses to 0px in QSplitter and delegates sizeHint to its active page."""

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)

    def sizeHint(self) -> QSize:
        cur = self.currentWidget()
        return cur.sizeHint() if cur is not None else QSize(0, 0)


class _DrawerSlideOverlay(QWidget):
    """Lightweight pixmap overlay for 60fps butter-smooth right-sidebar slide animations."""

    def __init__(self, pixmap: QPixmap, parent: QWidget) -> None:
        super().__init__(parent)
        self._pixmap = pixmap
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if not self._pixmap.isNull():
            painter.drawPixmap(0, 0, self._pixmap)
        else:
            from ui.theme import get_active_palette
            pal = get_active_palette()
            painter.fillRect(self.rect(), QColor(pal.bg_window))
            painter.setPen(QColor(pal.border_default))
            painter.drawLine(0, 0, 0, self.height())
        painter.end()


class MainWindow(QMainWindow):
    """Main window hosting the Apple Notes 3-pane interface."""

    def __init__(
        self,
        storage_manager: Optional[StorageManager] = None,
        config_manager: Optional[ConfigManager] = None,
        initial_path: Optional[Path] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent=parent)
        self._initial_path = initial_path
        self.setWindowTitle("Markup Notes")
        self.setAcceptDrops(True)

        app_icon = QIcon()
        icons_dir = Path(__file__).resolve().parent.parent / "assets" / "icons"
        if icons_dir.exists():
            for size in (16, 24, 32, 48, 64, 128, 256, 512):
                size_path = icons_dir / f"markup-notes-{size}x{size}.png"
                if size_path.exists():
                    app_icon.addFile(str(size_path))
        if app_icon.isNull():
            fallback_icon = Path(__file__).resolve().parent.parent / "assets" / "markup-note.png"
            if fallback_icon.exists():
                app_icon = QIcon(str(fallback_icon))
        if not app_icon.isNull():
            self.setWindowIcon(app_icon)

        # Load persisted settings from ~/.config/markup-notes/settings.json
        self.config_manager = config_manager if config_manager is not None else ConfigManager()
        self.config = self.config_manager.settings
        self._applied_sort_order: str = normalize_sort_order(self.config.general.default_sort_order)

        self.resize(self.config.window.width, self.config.window.height)
        if self.config.window.maximized:
            self.showMaximized()

        self.storage = storage_manager if storage_manager is not None else StorageManager()
        self._current_folder: Optional[Path] = None
        self._current_note: Optional[Note] = None
        self._all_current_notes: List[Note] = []
        self._is_saving_internally: bool = False
        self._save_queue = AsyncSaveQueue()
        self._session_timer = QTimer(self)
        self._session_timer.setSingleShot(True)
        self._session_timer.setInterval(800)
        self._session_timer.timeout.connect(self._flush_session_state)
        self._active_pane_anim: Optional[QVariantAnimation] = None
        self._registered_shortcuts: List[QShortcut] = []
        self._file_undo_stack = FileOperationUndoStack()
        self._clipboard_item: Optional[tuple[str, str, Path]] = None
        self._active_modal_overlay: Optional[QWidget] = None
        self._settings_dialog: Optional[QWidget] = None
        self._is_initializing: bool = False

        # File system watcher for external edits
        self.watcher = QFileSystemWatcher(parent=self)
        self.watcher.directoryChanged.connect(self._on_external_change)

        self._applied_theme_setting: str = self.config.appearance.theme
        self._applied_resolved_theme: str = ""
        self._init_ui()
        self._setup_shortcuts()
        self._apply_active_theme(force_refresh=False)
        self._load_initial_data()

        # Follow OS color scheme changes live when theme is set to 'system'
        app_inst = QApplication.instance()
        if app_inst is not None and hasattr(app_inst, "styleHints"):
            hints = app_inst.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_color_scheme_changed)

    def _init_ui(self) -> None:
        from utils.cursors import install_global_button_cursor_filter

        app = QApplication.instance()
        if app is not None and isinstance(app, QApplication):
            install_global_button_cursor_filter(app)

        self.splitter = QSplitter(Qt.Orientation.Horizontal, parent=self)
        self.splitter.setChildrenCollapsible(True)

        # 1. Left: Stacked Sidebar (Two-Pane FolderSidebar vs Unified ExplorerSidebar)
        self.left_sidebar_stack = _CollapsibleStackedWidget(parent=self.splitter)
        self.left_sidebar_stack.setMinimumWidth(0)

        self.sidebar = FolderSidebar(parent=self.left_sidebar_stack)
        self.sidebar.folder_selected.connect(self._on_folder_selected)
        self.sidebar.create_folder_requested.connect(self._on_create_folder)
        self.sidebar.collapse_requested.connect(self._toggle_sidebar)
        self.sidebar.reload_workspace_requested.connect(self.reload_workspace)
        self.sidebar.rename_folder_requested.connect(self._on_rename_folder)
        self.sidebar.delete_folder_requested.connect(self._on_delete_folder)
        self.sidebar.delete_folders_batch_requested.connect(self._on_delete_folders_batch)
        self.sidebar.select_all_notes_requested.connect(self._on_select_all_notes_requested)
        self.sidebar.folder_color_changed.connect(self._on_folder_color_changed)
        self.sidebar.folder_expansion_changed.connect(self._schedule_session_save)
        self.sidebar.pin_folder_requested.connect(self._on_toggle_pin_folder)
        self.sidebar.item_drop_requested.connect(self._on_sidebar_item_dropped)
        self.sidebar.cut_folder_requested.connect(self._on_cut_folder)
        self.sidebar.copy_folder_requested.connect(self._on_copy_folder)
        self.sidebar.paste_into_folder_requested.connect(self._on_paste_into_folder)
        self.sidebar.undo_file_op_requested.connect(self._on_undo_file_operation)
        self.sidebar.cancel_clipboard_requested.connect(self._clear_clipboard)
        self.sidebar.external_files_dropped.connect(self._on_external_files_dropped)
        self.left_sidebar_stack.addWidget(self.sidebar)

        self.explorer_sidebar = ExplorerSidebar(parent=self.left_sidebar_stack)
        self.explorer_sidebar.note_selected.connect(self._on_note_selected)
        self.explorer_sidebar.create_note_in_folder_requested.connect(self._on_create_note_in_folder)
        self.explorer_sidebar.rename_note_requested.connect(self._on_rename_note)
        self.explorer_sidebar.delete_note_requested.connect(self._on_delete_single_note)
        self.explorer_sidebar.note_color_changed.connect(self._on_note_color_changed)
        self.explorer_sidebar.pin_note_requested.connect(self._on_toggle_pin_note)
        self.explorer_sidebar.cut_note_requested.connect(self._on_cut_note)
        self.explorer_sidebar.copy_note_requested.connect(self._on_copy_note)
        self.explorer_sidebar.create_folder_requested.connect(self._on_create_folder)
        self.explorer_sidebar.rename_folder_requested.connect(self._on_rename_folder)
        self.explorer_sidebar.delete_folder_requested.connect(self._on_delete_folder)
        self.explorer_sidebar.delete_items_batch_requested.connect(self._on_explorer_delete_batch)
        self.explorer_sidebar.folder_color_changed.connect(self._on_folder_color_changed)
        self.explorer_sidebar.folder_expansion_changed.connect(self._schedule_session_save)
        self.explorer_sidebar.pin_folder_requested.connect(self._on_toggle_pin_folder)
        self.explorer_sidebar.cut_folder_requested.connect(self._on_cut_folder)
        self.explorer_sidebar.copy_folder_requested.connect(self._on_copy_folder)
        self.explorer_sidebar.paste_into_folder_requested.connect(self._on_paste_into_folder)
        self.explorer_sidebar.item_drop_requested.connect(self._on_sidebar_item_dropped)
        self.explorer_sidebar.external_files_dropped.connect(self._on_external_files_dropped)
        self.explorer_sidebar.collapse_requested.connect(self._toggle_sidebar)
        self.explorer_sidebar.reload_workspace_requested.connect(self.reload_workspace)
        self.left_sidebar_stack.addWidget(self.explorer_sidebar)

        # 2. Middle: Note Cards List
        self.note_list = NoteListPanel(parent=self.splitter)
        self.note_list.note_selected.connect(self._on_note_selected)
        self.note_list.note_clicked.connect(self._on_note_selected)
        self.note_list.create_note_requested.connect(self._on_create_note)
        self.note_list.search_query_changed.connect(self._on_search_filter)
        self.note_list.toggle_folders_requested.connect(self._toggle_sidebar)
        self.note_list.collapse_notes_requested.connect(self._toggle_notes_list)
        self.note_list.rename_note_requested.connect(self._on_rename_note)
        self.note_list.delete_note_requested.connect(self._on_delete_single_note)
        self.note_list.delete_notes_batch_requested.connect(self._on_delete_notes_batch)
        self.note_list.note_color_changed.connect(self._on_note_color_changed)
        self.note_list.pin_note_requested.connect(self._on_toggle_pin_note)
        self.note_list.cut_note_requested.connect(self._on_cut_note)
        self.note_list.copy_note_requested.connect(self._on_copy_note)
        self.note_list.paste_requested.connect(self._on_paste_into_current_folder)
        self.note_list.undo_file_op_requested.connect(self._on_undo_file_operation)
        self.note_list.cancel_clipboard_requested.connect(self._clear_clipboard)
        self.note_list.external_files_dropped.connect(self._on_external_files_dropped)

        # 3. Middle-Right: Editor Canvas
        self.editor = EditorPanel(parent=self.splitter)
        self.editor.set_vault_root(self.storage.root_dir)
        self.editor.content_saved.connect(self._on_content_saved)
        self.editor.title_changed.connect(self._on_note_title_changed)
        self.editor.create_note_with_content.connect(self._on_create_note_with_content)
        self.editor.create_note_with_title.connect(self._on_create_note_with_title)
        self.editor.delete_requested.connect(self._on_delete_note)
        self.editor.expand_notes_requested.connect(self._toggle_notes_list)
        self.editor.open_file_requested.connect(self._on_open_file_dialog)
        self.editor.quick_open_requested.connect(self._on_quick_open)
        self.editor.global_search_requested.connect(self._on_global_search)
        self.editor.outline_requested.connect(self.toggle_outline_panel)
        self.editor.backup_requested.connect(self.toggle_backup_panel)
        self.editor.settings_requested.connect(self._show_settings_dialog)
        self.editor.zoom_in_requested.connect(self._on_zoom_in)
        self.editor.zoom_out_requested.connect(self._on_zoom_out)
        self.editor.zoom_reset_requested.connect(self._on_zoom_reset)
        self.editor.word_wrap_toggled.connect(self._on_editor_word_wrap_toggled)
        self.editor.view_mode_changed.connect(self._on_editor_view_mode_changed)
        self.editor.focus_received.connect(self._on_editor_focus_received)
        self.editor.pin_active_note_requested.connect(self._on_toggle_pin_active_note)
        self.editor.image_pasted.connect(self._on_editor_image_pasted)
        self.editor.external_files_dropped.connect(self._on_external_files_dropped)
        self.editor.tab_bar.tab_activated.connect(self._on_tab_activated)
        self.editor.tab_bar.tab_close_requested.connect(self._on_tab_close_requested)
        self.editor.tab_bar.close_all_requested.connect(self._on_close_all_tabs)
        self.editor.tab_bar.new_tab_requested.connect(self._on_create_note)
        self.editor.tab_bar.tabs_changed.connect(self._schedule_session_save)
        self.editor.folder_breadcrumb_clicked.connect(self._on_breadcrumb_folder_clicked)

        # Multi-key shortcut chord state (e.g. Ctrl+K, Ctrl+W to close all tabs)
        self._pending_chord: Optional[str] = None
        self._active_search_overlay: Optional[QWidget] = None
        self._chord_timer = QTimer(self)
        self._chord_timer.setSingleShot(True)
        self._chord_timer.setInterval(1200)
        self._chord_timer.timeout.connect(self._clear_pending_chord)
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.installEventFilter(self)

        # 4. Far Right: Stacked Right Sidebar (Backup Panel & Document Outline Panel)
        self.right_sidebar = QStackedWidget(parent=self.splitter)
        self.right_sidebar.setObjectName("RightSidebarStack")
        self.right_sidebar.setMinimumWidth(0)
        self.right_sidebar.setMaximumWidth(400)

        self.backup_panel = BackupPanel(
            storage_manager=self.storage,
            config_manager=self.config_manager,
            parent=self.right_sidebar,
        )
        self.backup_panel.close_requested.connect(self.toggle_backup_panel)
        self.backup_panel.changes_updated.connect(self.editor.set_backup_changes_count)
        self.backup_panel.note_reverted.connect(self._on_note_reverted)
        self.backup_panel.sync_completed.connect(self._on_sync_completed)
        self.right_sidebar.addWidget(self.backup_panel)

        self.outline_panel = OutlinePanel(parent=self.right_sidebar)
        self.outline_panel.close_requested.connect(self.toggle_outline_panel)
        self.outline_panel.heading_clicked.connect(self.editor.editor._jump_to_sticky_heading)
        self.right_sidebar.addWidget(self.outline_panel)

        # Keep Document Outline synced with editor headings and active section
        self._outline_sync_timer = QTimer(self)
        self._outline_sync_timer.setSingleShot(True)
        self._outline_sync_timer.setInterval(120)
        self._outline_sync_timer.timeout.connect(self._refresh_outline_panel)
        self.editor.editor.textChanged.connect(self._schedule_outline_sync)
        self.editor.editor.cursorPositionChanged.connect(self._sync_outline_active_heading)
        self.editor.editor.verticalScrollBar().valueChanged.connect(self._sync_outline_active_heading)
        self.editor.note_loaded.connect(self._on_editor_note_loaded)

        # Restore layout from configuration
        total_w = self.config.window.width
        if self._is_unified_sidebar():
            self.left_sidebar_stack.setCurrentWidget(self.explorer_sidebar)
            self.note_list.hide()
            unified_w = (
                self.config.layout.unified_sidebar_width
                if self.config.layout.folders_visible
                else 0
            )
            editor_w = max(300, total_w - unified_w)
            self.splitter.setSizes([unified_w, 0, editor_w, 0])
        else:
            self.left_sidebar_stack.setCurrentWidget(self.sidebar)
            self.note_list.show()
            folders_w = self.config.layout.folders_width if self.config.layout.folders_visible else 0
            notes_w = self.config.layout.notes_list_width if self.config.layout.notes_list_visible else 0
            editor_w = max(300, total_w - folders_w - notes_w)
            self.splitter.setSizes([folders_w, notes_w, editor_w, 0])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setStretchFactor(2, 1)
        self.splitter.setStretchFactor(3, 0)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)
        self._apply_ui_scale(self.config.general.ui_scale)
        self._update_panel_buttons()

        self.setCentralWidget(self.splitter)

    def _setup_shortcuts(self) -> None:
        """Register productivity shortcuts."""
        # New Note (Ctrl+N)
        new_note_sc = QShortcut(QKeySequence("Ctrl+N"), self)
        new_note_sc.activated.connect(self._on_create_note)

        # Open Markdown File (Ctrl+O)
        open_file_sc = QShortcut(QKeySequence("Ctrl+O"), self)
        open_file_sc.activated.connect(self._on_open_file_dialog)

        # Toggle Cloud Backup Panel (Ctrl+Shift+B)
        outline_sc = QShortcut(QKeySequence("Ctrl+Shift+O"), self)
        outline_sc.activated.connect(self.toggle_outline_panel)

        backup_sc = QShortcut(QKeySequence("Ctrl+Shift+B"), self)
        backup_sc.activated.connect(self.toggle_backup_panel)

        # Quick Cloud Sync (Ctrl+Shift+S)
        sync_sc = QShortcut(QKeySequence("Ctrl+Shift+S"), self)
        sync_sc.activated.connect(self._on_quick_sync)

        # Open Notes Folder (Ctrl+Shift+O)
        open_folder_sc = QShortcut(QKeySequence("Ctrl+Shift+O"), self)
        open_folder_sc.activated.connect(self._on_open_folder_dialog)

        # New Folder (Ctrl+Shift+N)
        new_folder_sc = QShortcut(QKeySequence("Ctrl+Shift+N"), self)
        new_folder_sc.activated.connect(self.sidebar._on_add_folder_clicked)

        # Toggle Folders Sidebar (Ctrl+\)
        toggle_sidebar_sc = QShortcut(QKeySequence("Ctrl+\\"), self)
        toggle_sidebar_sc.activated.connect(self._toggle_sidebar)

        # Reload Workspace from Disk (Ctrl+R and F5)
        for reload_seq in ("Ctrl+R", "F5"):
            reload_sc = QShortcut(QKeySequence(reload_seq), self)
            reload_sc.setContext(Qt.ShortcutContext.WindowShortcut)
            reload_sc.activated.connect(self.reload_workspace)
            self._registered_shortcuts.append(reload_sc)

        # Toggle Notes List (Ctrl+Shift+\)
        toggle_notes_sc = QShortcut(QKeySequence("Ctrl+Shift+\\"), self)
        toggle_notes_sc.activated.connect(self._toggle_notes_list)

        # Focus Search (Ctrl+F) / In-note Find
        search_sc = QShortcut(QKeySequence("Ctrl+F"), self)
        search_sc.activated.connect(self._on_ctrl_f)

        # Global Full-Text Search Across All Notes (Ctrl+Shift+F)
        global_search_sc = QShortcut(QKeySequence("Ctrl+Shift+F"), self)
        global_search_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        global_search_sc.activated.connect(lambda: self._on_global_search(replace_mode=False))
        self._registered_shortcuts.append(global_search_sc)

        # Global Full-Text Search & Replace Across All Notes (Ctrl+Shift+H)
        global_replace_sc = QShortcut(QKeySequence("Ctrl+Shift+H"), self)
        global_replace_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        global_replace_sc.activated.connect(lambda: self._on_global_search(replace_mode=True))
        self._registered_shortcuts.append(global_replace_sc)

        # Quick Open Note by Name (Ctrl+P, VS Code-style)
        quick_open_sc = QShortcut(QKeySequence("Ctrl+P"), self)
        quick_open_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        quick_open_sc.activated.connect(self._on_quick_open)
        self._registered_shortcuts.append(quick_open_sc)

        # In-note Replace (Ctrl+H)
        replace_sc = QShortcut(QKeySequence("Ctrl+H"), self)
        replace_sc.activated.connect(self._on_ctrl_h)

        # Export Note (Ctrl+E)
        export_sc = QShortcut(QKeySequence("Ctrl+E"), self)
        export_sc.activated.connect(self.editor.export_current_note)

        # Delete Note (Ctrl+D)
        delete_sc = QShortcut(QKeySequence("Ctrl+D"), self)
        delete_sc.activated.connect(self._on_delete_note)

        # Cancel Selection / Escape (Esc)
        esc_sc = QShortcut(QKeySequence("Esc"), self)
        esc_sc.activated.connect(self._on_escape_pressed)

        # Quit Application (Ctrl+Q)
        quit_sc = QShortcut(QKeySequence("Ctrl+Q"), self)
        quit_sc.activated.connect(self.close)

        # Close Active Tab (Ctrl+W)
        close_tab_sc = QShortcut(QKeySequence("Ctrl+W"), self)
        close_tab_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        close_tab_sc.activated.connect(self._on_close_active_tab)
        self._registered_shortcuts.append(close_tab_sc)

        # Keyboard Shortcuts Cheatsheet (Ctrl+/ and F1)
        shortcuts_help_sc = QShortcut(QKeySequence("Ctrl+/"), self)
        shortcuts_help_sc.activated.connect(self._show_shortcuts_cheatsheet)

        f1_sc = QShortcut(QKeySequence("F1"), self)
        f1_sc.activated.connect(self._show_shortcuts_cheatsheet)

        # Dedicated Settings Dialog (Ctrl+,)
        for seq in ("Ctrl+,", "Ctrl+<"):
            settings_sc = QShortcut(QKeySequence(seq), self)
            settings_sc.setContext(Qt.ShortcutContext.WindowShortcut)
            settings_sc.activated.connect(self._show_settings_dialog)
            self._registered_shortcuts.append(settings_sc)

        # Zoom In (Ctrl++, Ctrl+=, Ctrl+Shift+=)
        for seq in ("Ctrl++", "Ctrl+=", "Ctrl+Shift+=", "Ctrl+Shift++"):
            zoom_in_sc = QShortcut(QKeySequence(seq), self)
            zoom_in_sc.setContext(Qt.ShortcutContext.WindowShortcut)
            zoom_in_sc.activated.connect(self._on_zoom_in)
            self._registered_shortcuts.append(zoom_in_sc)

        # Zoom Out (Ctrl+-, Ctrl+_, Ctrl+Shift+-)
        for seq in ("Ctrl+-", "Ctrl+_", "Ctrl+Shift+-"):
            zoom_out_sc = QShortcut(QKeySequence(seq), self)
            zoom_out_sc.setContext(Qt.ShortcutContext.WindowShortcut)
            zoom_out_sc.activated.connect(self._on_zoom_out)
            self._registered_shortcuts.append(zoom_out_sc)

        # Reset Zoom (Ctrl+0, Ctrl+))
        for seq in ("Ctrl+0", "Ctrl+)"):
            zoom_reset_sc = QShortcut(QKeySequence(seq), self)
            zoom_reset_sc.setContext(Qt.ShortcutContext.WindowShortcut)
            zoom_reset_sc.activated.connect(self._on_zoom_reset)
            self._registered_shortcuts.append(zoom_reset_sc)

        # Toggle Word Wrap (Alt+W)
        alt_w_sc = QShortcut(QKeySequence("Alt+W"), self)
        alt_w_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        alt_w_sc.activated.connect(self.editor.toggle_word_wrap)
        self._registered_shortcuts.append(alt_w_sc)

        # Pin / Unpin Note or Folder (Alt+P)
        alt_p_sc = QShortcut(QKeySequence("Alt+P"), self)
        alt_p_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        alt_p_sc.activated.connect(self._on_alt_p_pressed)
        self._registered_shortcuts.append(alt_p_sc)

        # Toggle Dark / Light Mode (Alt+D)
        alt_d_sc = QShortcut(QKeySequence("Alt+D"), self)
        alt_d_sc.setContext(Qt.ShortcutContext.WindowShortcut)
        alt_d_sc.activated.connect(self._on_toggle_theme_mode)
        self._registered_shortcuts.append(alt_d_sc)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Handle window-level keyboard navigation and shortcuts."""
        if self._active_modal_overlay is not None and self._active_modal_overlay.isVisible():
            if event.key() == Qt.Key.Key_Escape:
                self._active_modal_overlay.close()
                event.accept()
                return
            event.ignore()
            return

        mods = event.modifiers()
        has_ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        has_alt = bool(mods & Qt.KeyboardModifier.AltModifier)

        if has_ctrl and not has_alt:
            # Ctrl+, opens Settings modal
            if event.key() in (Qt.Key.Key_Comma, Qt.Key.Key_Less) or event.text() in (",", "<"):
                self._show_settings_dialog()
                event.accept()
                return

            # Zoom In (Ctrl++ or Ctrl+= or Ctrl+Shift+=)
            if event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal) or event.text() in ("+", "="):
                self._on_zoom_in()
                event.accept()
                return

            # Zoom Out (Ctrl+- or Ctrl+_)
            if event.key() in (Qt.Key.Key_Minus, Qt.Key.Key_Underscore) or event.text() in ("-", "_"):
                self._on_zoom_out()
                event.accept()
                return

            # Reset Zoom (Ctrl+0)
            if event.key() == Qt.Key.Key_0 or event.text() == "0":
                self._on_zoom_reset()
                event.accept()
                return

        # Alt+W: Toggle Word Wrap
        if has_alt and not has_ctrl:
            if event.key() == Qt.Key.Key_W or event.text().lower() == "w":
                self.editor.toggle_word_wrap()
                event.accept()
                return

        super().keyPressEvent(event)

    def _clear_pending_chord(self) -> None:
        """Reset any pending multi-key shortcut chord (such as Ctrl+K)."""
        self._pending_chord = None
        self._chord_timer.stop()

    _KEY_EVENT_TYPES = (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride)

    def eventFilter(self, watched, event) -> bool:
        """Handle app-wide Ctrl+Tab / Ctrl+Shift+Tab cycling and Ctrl+K, Ctrl+W close-all-tabs chord."""
        ev_type = event.type()
        if ev_type not in self._KEY_EVENT_TYPES:
            return False
        if (
            QApplication.activeModalWidget() is None
            and not (self._active_search_overlay is not None and self._active_search_overlay.isVisible())
            and isinstance(watched, QWidget)
            and (watched is self or self.isAncestorOf(watched))
        ):
            mods = event.modifiers()
            has_ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
            has_shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
            has_alt = bool(mods & Qt.KeyboardModifier.AltModifier)
            key = event.key()

            # Claim Ctrl+Tab / Ctrl+Shift+Tab / Ctrl+Backtab on ShortcutOverride so Qt focus navigation never steals it
            if has_ctrl and not has_alt and key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                if ev_type == QEvent.Type.ShortcutOverride:
                    event.accept()
                    return True
                if has_shift or key == Qt.Key.Key_Backtab:
                    self._on_prev_tab()
                else:
                    self._on_next_tab()
                event.accept()
                return True

            if ev_type != QEvent.Type.KeyPress:
                return super().eventFilter(watched, event)

            # 1. Active Ctrl+K chord -> Ctrl+W (or W) closes all tabs
            if self._pending_chord == "Ctrl+K":
                if key in (Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta):
                    return super().eventFilter(watched, event)
                self._clear_pending_chord()
                if key == Qt.Key.Key_W and not has_alt and not has_shift:
                    self._on_close_all_tabs()
                    return True
                if key == Qt.Key.Key_O and not has_alt and not has_shift:
                    self._on_close_other_tabs()
                    return True

            # 2. Start Ctrl+K chord (preserve Ctrl+K Insert Link when editor has a text selection)
            if has_ctrl and not has_shift and not has_alt and key == Qt.Key.Key_K:
                has_editor_selection = (
                    watched is self.editor.editor
                    and self.editor.editor.textCursor().hasSelection()
                )
                if not has_editor_selection:
                    self._pending_chord = "Ctrl+K"
                    self._chord_timer.start()
                    return True

        return super().eventFilter(watched, event)

    def _on_tab_activated(self, path: Path) -> None:
        """Switch the editor to the note belonging to the activated tab."""
        if self._current_note is not None and self._current_note.path == path:
            return
        if not path.is_file():
            self.editor.tab_bar.close_tab(path)
            return
        note = next((n for n in self._all_current_notes if n.path == path), None) or Note.from_file(path)
        if note is None:
            self.editor.tab_bar.close_tab(path)
            return

        prev_note = self._current_note
        self.flush_pending_save()
        if prev_note is not None and prev_note.path != note.path:
            prev_note.content = None
        self._current_note = note
        self.editor.load_note(note)
        self.note_list.select_note_by_path(str(note.path), emit_signal=False)
        if self._is_unified_sidebar():
            self.explorer_sidebar.select_note_by_path(str(note.path), emit_signal=False)
        self._reveal_active_note_parents(note)
        self._schedule_session_save()

    def _on_tab_close_requested(self, path: Path) -> None:
        """Close the specified tab and activate the nearest remaining tab (or empty canvas)."""
        closing_active = self._current_note is not None and self._current_note.path == path
        if closing_active:
            self.flush_pending_save()
            self.editor.cleanup_removed_images()
        next_path = self.editor.tab_bar.close_tab(path)
        if closing_active:
            if next_path is not None and next_path.is_file():
                self._current_note = None
                self._on_tab_activated(next_path)
            else:
                self._current_note = None
                self.editor.load_note(None)
                self.note_list.clear_selection()
                if self._is_unified_sidebar():
                    self.explorer_sidebar.select_note_by_path(None, emit_signal=False)
                self._schedule_session_save()
        else:
            self._schedule_session_save()

    def _on_close_active_tab(self) -> None:
        """Close whichever tab is currently active (Ctrl+W), or all tabs if completing Ctrl+K chord."""
        if self._pending_chord == "Ctrl+K":
            self._clear_pending_chord()
            self._on_close_all_tabs()
            return
        cur_path = self.editor.tab_bar.current_path()
        if cur_path is not None:
            self._on_tab_close_requested(cur_path)

    def _on_close_other_tabs(self) -> None:
        """Close all open tabs except the currently active tab (Ctrl+K, Ctrl+O)."""
        if self.editor.tab_bar.count() <= 1:
            return
        self.editor.tab_bar.close_other_tabs()
        self._schedule_session_save()

    def _on_close_all_tabs(self) -> None:
        """Close every open tab in one action (Ctrl+K, Ctrl+W)."""
        if self.editor.tab_bar.count() == 0:
            return
        self.flush_pending_save()
        self.editor.cleanup_removed_images()
        self.editor.tab_bar.close_all_tabs()
        self._current_note = None
        self.editor.load_note(None)
        self.note_list.clear_selection()
        self._schedule_session_save()

    def _on_next_tab(self) -> None:
        """Cycle forward to the next open tab (Ctrl+Tab)."""
        self.editor.tab_bar.cycle_tab(1)

    def _on_prev_tab(self) -> None:
        """Cycle backward to the previous open tab (Ctrl+Shift+Tab)."""
        self.editor.tab_bar.cycle_tab(-1)

    def _dismiss_active_search_overlay(self) -> None:
        """Close any currently open in-window search or quick-open overlay."""
        if self._active_search_overlay is not None:
            overlay = self._active_search_overlay
            self._active_search_overlay = None
            if hasattr(overlay, "dismiss"):
                overlay.dismiss()
            else:
                overlay.hide()
                overlay.deleteLater()

    def _on_search_overlay_closed(self, overlay: QWidget) -> None:
        if self._active_search_overlay is overlay:
            self._active_search_overlay = None

    def _on_quick_open(self) -> None:
        """Open VS Code-style Ctrl+P Quick Open in-window fuzzy file search overlay."""
        self._dismiss_active_search_overlay()
        open_tabs = set(self.editor.tab_bar.all_paths())
        dlg = QuickOpenDialog(
            self.storage.root_dir,
            open_tab_paths=open_tabs,
            parent=self,
        )
        dlg.file_selected.connect(self._on_quick_open_file_selected)
        dlg.closed.connect(lambda o=dlg: self._on_search_overlay_closed(o))
        self._active_search_overlay = dlg
        dlg.open_overlay()

    def _on_quick_open_file_selected(self, path: Path) -> None:
        """Open or focus the note chosen in Ctrl+P Quick Open."""
        if not path.is_file():
            return
        note = next((n for n in self._all_current_notes if n.path == path), None) or Note.from_file(path)
        if note is not None:
            self._on_note_selected(note)
            self.editor.editor.setFocus()

    def _on_global_search(self, replace_mode: bool = False) -> None:
        """Open the in-window global full-text vault search/replace overlay (Ctrl+Shift+F / Ctrl+Shift+H)."""
        self.flush_pending_save()
        initial_query = ""
        if self.editor.editor.hasFocus():
            sel = self.editor.editor.textCursor().selectedText().replace("\u2029", " ").strip()
            if sel and len(sel) <= 80:
                initial_query = sel
        self._dismiss_active_search_overlay()
        dlg = GlobalSearchDialog(self.storage.root_dir, parent=self)
        dlg.match_selected.connect(self._on_global_search_match_selected)
        dlg.vault_modified.connect(self._on_global_replace_completed)
        dlg.closed.connect(lambda o=dlg: self._on_search_overlay_closed(o))
        self._active_search_overlay = dlg
        dlg.open_with_query(initial_query, replace_mode=replace_mode)

    def _on_global_replace_completed(self, modified_paths: List[Path]) -> None:
        """Invalidate caches and reload active note after global search & replace writes to disk."""
        if not modified_paths:
            return
        self._is_saving_internally = True
        try:
            active_path = self._current_note.path if self._current_note is not None else None
            active_was_modified = False
            for p in modified_paths:
                self.editor.invalidate_note_cache(p)
                if active_path is not None and p == active_path:
                    active_was_modified = True

            if active_was_modified and active_path is not None and active_path.is_file():
                reloaded = Note.from_file(active_path, load_content=True)
                if reloaded is not None:
                    self._current_note = reloaded
                    self.editor.load_note(reloaded)

            self._refresh_notes(
                preserve_path=str(active_path) if active_path is not None else None,
                emit_selection=False,
            )
            self.backup_panel.refresh_status()
            self.backup_panel.schedule_auto_backup()
        finally:
            QTimer.singleShot(500, self._clear_saving_flag)

    def _on_global_search_match_selected(
        self,
        path: Path,
        line_number: int,
        column: int,
        match_len: int,
    ) -> None:
        """Open the matched note in a tab and jump directly to the matched line."""
        if not path.is_file():
            return
        note = next((n for n in self._all_current_notes if n.path == path), None) or Note.from_file(path)
        if note is None:
            return
        if self._current_note is None or self._current_note.path != note.path:
            self._on_note_selected(note)
        self.editor.jump_to_line_and_select(line_number, column, match_len)

    def _apply_ui_scale(self, scale: float) -> None:
        """Apply full interface zoom scale across all panels, editors, and dialogs."""
        scale = max(0.5, min(3.0, float(scale)))
        if hasattr(self, "sidebar") and hasattr(self.sidebar, "set_ui_scale"):
            self.sidebar.set_ui_scale(scale)
        if hasattr(self, "explorer_sidebar") and hasattr(self.explorer_sidebar, "set_ui_scale"):
            self.explorer_sidebar.set_ui_scale(scale)
        if hasattr(self, "note_list") and hasattr(self.note_list, "set_ui_scale"):
            self.note_list.set_ui_scale(scale)
        if hasattr(self, "editor"):
            self.editor.apply_config(self.config, ui_scale=scale)

    def _get_next_zoom_step(self, direction: int) -> float:
        """Find the next discrete UI zoom step from ZOOM_STEPS."""
        cur_scale = getattr(self.config.general, "ui_scale", 1.0)
        closest_idx = min(range(len(ZOOM_STEPS)), key=lambda i: abs(ZOOM_STEPS[i] - cur_scale))
        if direction > 0:
            target_idx = min(len(ZOOM_STEPS) - 1, closest_idx + 1)
        elif direction < 0:
            target_idx = max(0, closest_idx - 1)
        else:
            return 1.0
        return ZOOM_STEPS[target_idx]

    def _on_zoom_in(self) -> None:
        """Increase overall application UI and editor zoom level."""
        new_scale = self._get_next_zoom_step(direction=1)
        self.config_manager.update_general(ui_scale=new_scale)
        self._on_settings_updated()

    def _on_zoom_out(self) -> None:
        """Decrease overall application UI and editor zoom level."""
        new_scale = self._get_next_zoom_step(direction=-1)
        self.config_manager.update_general(ui_scale=new_scale)
        self._on_settings_updated()

    def _on_zoom_reset(self) -> None:
        """Reset overall application UI and editor zoom level to standard 100%."""
        self.config_manager.update_general(ui_scale=1.0)
        self._on_settings_updated()

    def _on_editor_zoom_changed(self, new_size: int) -> None:
        """Handle editor font size notification."""
        pass

    def _on_editor_word_wrap_toggled(self, is_wrapped: bool) -> None:
        """Persist updated word wrap preference to configuration manager."""
        self.config_manager.update_editor(word_wrap=is_wrapped)

    def _on_editor_view_mode_changed(self, mode: str) -> None:
        """Persist Live / Source / Read view mode across restarts."""
        self.config_manager.update_editor(view_mode=mode)

    def _show_shortcuts_cheatsheet(self) -> None:
        """Open the modern keyboard shortcuts reference cheatsheet dialog."""
        from ui.shortcuts_dialog import ModernShortcutsDialog
        dlg = ModernShortcutsDialog(parent=self)
        self._active_modal_overlay = dlg
        try:
            dlg.exec()
        finally:
            self._active_modal_overlay = None
            dlg.deleteLater()

    def _show_settings_dialog(self) -> None:
        """Open the dedicated modern settings dialog overlay (cached for instant reopen)."""
        if self._settings_dialog is None:
            from ui.settings_dialog import ModernSettingsDialog

            dlg = ModernSettingsDialog(self.config_manager, parent=self)
            dlg.settings_updated.connect(self._on_settings_updated)
            self._settings_dialog = dlg
        else:
            dlg = self._settings_dialog
            if hasattr(dlg, "prepare_for_reopen"):
                dlg.prepare_for_reopen()

        self._active_modal_overlay = dlg
        try:
            dlg.exec()
        finally:
            self._active_modal_overlay = None
            self.editor.editor.setFocus()

    def _get_sort_order(self) -> str:
        """Return the normalized active sort order from configuration."""
        return normalize_sort_order(self.config.general.default_sort_order)

    def _apply_active_theme(self, *, force_refresh: bool = True) -> None:
        """Apply the configured theme ('system', 'light', or 'dark') across app and widgets."""
        from ui.theme import apply_theme

        app_inst = QApplication.instance()
        theme_setting = getattr(self.config.appearance, "theme", "system")
        pal = apply_theme(app_inst, ui_scale=self.config.general.ui_scale, theme=theme_setting)
        changed = (
            theme_setting != self._applied_theme_setting
            or pal.name != self._applied_resolved_theme
        )
        self._applied_theme_setting = theme_setting
        self._applied_resolved_theme = pal.name
        self._applied_theme_scale = self.config.general.ui_scale

        if force_refresh and changed:
            self.editor.refresh_theme(self.config, ui_scale=self.config.general.ui_scale)
            self.sidebar.viewport().update() if hasattr(self.sidebar, "viewport") else self.sidebar.update()
            if hasattr(self, "explorer_sidebar"):
                if self._is_unified_sidebar():
                    self._sync_explorer_sidebar()
                self.explorer_sidebar.tree_widget.viewport().update()
            self.note_list.list_widget.viewport().update()
            if hasattr(self, "backup_panel") and hasattr(self.backup_panel, "_apply_styles"):
                self.backup_panel._apply_styles()
            if hasattr(self, "outline_panel") and hasattr(self.outline_panel, "refresh_theme"):
                self.outline_panel.refresh_theme()
            if self._settings_dialog is not None and hasattr(self._settings_dialog, "refresh_theme"):
                self._settings_dialog.refresh_theme()
            for overlay in (self._active_search_overlay, self._active_modal_overlay):
                if overlay is not None and overlay is not self._settings_dialog and overlay.isVisible():
                    if hasattr(overlay, "refresh_theme"):
                        overlay.refresh_theme()
                    elif hasattr(overlay, "_apply_styles"):
                        overlay._apply_styles()
                    overlay.update()

    def _on_system_color_scheme_changed(self, _scheme=None) -> None:
        """Re-apply theme immediately when OS color scheme flips while in 'system' mode."""
        if getattr(self.config.appearance, "theme", "system") == "system":
            self._apply_active_theme(force_refresh=True)

    def _on_toggle_theme_mode(self) -> None:
        """Toggle between Dark Mode and Light Mode (Alt+D)."""
        from ui.theme import get_active_palette

        current_name = get_active_palette().name
        next_theme = "light" if current_name == "dark" else "dark"
        self.config_manager.settings.appearance.theme = next_theme
        self.config_manager.save()
        self._on_settings_updated()

    def _on_settings_updated(self) -> None:
        """Propagate settings changes live across UI components."""
        self.config = self.config_manager.settings
        theme_setting = getattr(self.config.appearance, "theme", "system")
        ui_scale = self.config.general.ui_scale
        if (
            theme_setting != self._applied_theme_setting
            or ui_scale != getattr(self, "_applied_theme_scale", None)
        ):
            self._apply_active_theme(force_refresh=True)
        self._apply_ui_scale(ui_scale)
        self.sidebar.set_folder_colors(self.config.appearance.folder_colors)
        self.note_list.set_note_colors(self.config.appearance.note_colors)
        if hasattr(self, "explorer_sidebar"):
            desired_layout = getattr(self.config.layout, "sidebar_layout", "two_pane")
            cur_widget = self.left_sidebar_stack.currentWidget()
            cur_mode = "unified_tree" if cur_widget is self.explorer_sidebar else "two_pane"
            if desired_layout != cur_mode:
                self.apply_sidebar_layout(desired_layout)
            elif desired_layout == "unified_tree":
                self._sync_explorer_sidebar()
        if hasattr(self, "backup_panel"):
            self.backup_panel.sync_auto_backup_settings()
        new_sort_order = self._get_sort_order()
        if new_sort_order != self._applied_sort_order:
            self._applied_sort_order = new_sort_order
            self.sidebar.set_sort_order(new_sort_order, current_selection=self._current_folder)
            self._all_current_notes = sort_notes(self._all_current_notes, sort_order=new_sort_order)
            current_note_path = str(self._current_note.path) if self._current_note else None
            self._apply_note_list_view(preserve_path=current_note_path, emit_selection=False)

    def restore_default_layout(self) -> None:
        """Restore all panels, splitters, and geometries to initial factory state."""
        self.config = self.config_manager.settings
        folders_w = self.config.layout.folders_width
        notes_w = self.config.layout.notes_list_width
        total_w = self.width()
        editor_w = max(300, total_w - folders_w - notes_w)
        self.splitter.setSizes([folders_w, notes_w, editor_w, 0])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 0)
        self.splitter.setStretchFactor(2, 1)
        self.splitter.setStretchFactor(3, 0)
        self.sidebar.show()
        self.note_list.show()
        self._update_panel_buttons()
        self._on_settings_updated()

    def _on_ctrl_f(self) -> None:
        """Open in-note Find bar if a note is loaded, else focus sidebar search."""
        if self._active_modal_overlay is not None and self._active_modal_overlay.isVisible():
            return
        if self.editor._current_note is not None:
            self.editor.open_find(replace_mode=False)
        else:
            self.note_list.search_bar.setFocus()

    def _on_ctrl_h(self) -> None:
        """Open in-note Find & Replace bar with Replace row expanded."""
        if self._active_modal_overlay is not None and self._active_modal_overlay.isVisible():
            return
        if self.editor._current_note is not None:
            self.editor.open_find(replace_mode=True)

    def _on_escape_pressed(self) -> None:
        """Cancel selection mode if active in sidebar or note list, or close find bar / modal overlays."""
        if self._active_search_overlay is not None and self._active_search_overlay.isVisible():
            self._dismiss_active_search_overlay()
            self.editor.editor.setFocus()
            return
        if (
            hasattr(self.editor, "editor")
            and getattr(self.editor.editor, "_image_lightbox", None) is not None
            and self.editor.editor._image_lightbox.isVisible()
        ):
            self.editor.editor._image_lightbox.dismiss()
            self.editor.editor.setFocus()
            return
        if self._active_modal_overlay is not None and self._active_modal_overlay.isVisible():
            self._active_modal_overlay.close()
            return
        if hasattr(self.editor, "slash_palette") and self.editor.slash_palette.isVisible():
            self.editor.slash_palette.hide()
            return
        if hasattr(self.editor, "find_replace_bar") and self.editor.find_replace_bar.isVisible():
            self.editor.close_find()
            return
        if self.sidebar.is_selection_mode:
            self.sidebar.exit_selection_mode()
        elif self.note_list.is_selection_mode:
            self.note_list.exit_selection_mode()

    def _on_folder_color_changed(self, folder_name: str, color: Optional[str]) -> None:
        """Persist folder color change to configuration."""
        self.config_manager.set_folder_color(folder_name, color)
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()

    def _on_note_color_changed(self, note: Note, color: Optional[str]) -> None:
        """Persist note color change to configuration."""
        self.config_manager.set_note_color(str(note.path), color)
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()

    def _transfer_note_color(self, old_path_str: str, new_path_str: str) -> None:
        """Transfer custom color when a note file is renamed."""
        color = self.config_manager.get_note_color(old_path_str)
        if color:
            self.config_manager.set_note_color(old_path_str, None)
            self.config_manager.set_note_color(new_path_str, color)
            self.note_list.set_note_colors(self.config.appearance.note_colors)

    def _transfer_folder_color(self, old_name: str, new_name: str) -> None:
        """Transfer custom color when a folder is renamed."""
        color = self.config_manager.get_folder_color(old_name)
        if color:
            self.config_manager.set_folder_color(old_name, None)
            self.config_manager.set_folder_color(new_name, color)
            self.sidebar.set_folder_colors(self.config.appearance.folder_colors)

    def _serialize_workspace_path(self, path: Optional[Path]) -> str:
        """Convert a workspace file/folder path to a portable relative string under storage.root_dir."""
        if path is None:
            return ""
        try:
            rel = path.resolve().relative_to(self.storage.root_dir.resolve())
            rel_str = rel.as_posix()
            return "" if rel_str == "." else rel_str
        except ValueError:
            return str(path)

    def _resolve_workspace_path(self, raw: str, *, expect_dir: bool) -> Optional[Path]:
        """Resolve a saved session path back to an existing workspace file or folder."""
        if not raw:
            return None
        candidate = Path(raw)
        if not candidate.is_absolute():
            candidate = self.storage.root_dir / candidate
        try:
            resolved = candidate.resolve()
            root_resolved = self.storage.root_dir.resolve()
            if resolved != root_resolved and root_resolved not in resolved.parents:
                return None
            rel_parts = resolved.relative_to(root_resolved).parts
            if any(part.startswith(".") for part in rel_parts):
                return None
            if not resolved.exists():
                return None
            if expect_dir and not resolved.is_dir():
                return None
            if not expect_dir and not resolved.is_file():
                return None
            return resolved
        except (OSError, ValueError):
            return None

    def _capture_session_state(self, *, persist: bool = False) -> None:
        """Capture current folder, note, cursor, and scroll state into ConfigManager."""
        if self._session_timer.isActive() and persist:
            self._session_timer.stop()

        folder_str = self._serialize_workspace_path(self._current_folder)
        if self._current_note is not None:
            note_str = self._serialize_workspace_path(self._current_note.path)
            if self.editor._is_loading_note:
                cursor_pos = self.config.session.last_cursor_pos
                scroll_y = self.config.session.last_scroll_y
            else:
                cursor_pos = self.editor.editor.textCursor().position()
                scroll_y = self.editor.editor.verticalScrollBar().value()
        else:
            note_str = ""
            cursor_pos = 0
            scroll_y = 0

        open_tabs_serialized = [
            rel
            for p in self.editor.tab_bar.all_paths()
            if (rel := self._serialize_workspace_path(p))
        ]
        collapsed = (
            self.explorer_sidebar.get_collapsed_folders()
            if self._is_unified_sidebar() and hasattr(self, "explorer_sidebar")
            else self.sidebar.get_collapsed_folders()
        )
        self.config_manager.update_session(
            last_folder=folder_str,
            last_note=note_str,
            last_cursor_pos=cursor_pos,
            last_scroll_y=scroll_y,
            collapsed_folders=collapsed,
            open_tabs=open_tabs_serialized,
            save=persist,
        )

    def _flush_session_state(self) -> None:
        """Persist debounced session state updates to settings.json."""
        self._capture_session_state(persist=True)

    def _schedule_session_save(self) -> None:
        """Update in-memory session state and debounce disk persistence."""
        self._capture_session_state(persist=False)
        self._session_timer.start()

    def _load_initial_data(self) -> None:
        """Load folders and restore the user's last active folder, note, cursor, and scroll offset."""
        self._is_initializing = True
        try:
            self.config_manager.set_vault_dir(self.storage.root_dir)
            if self.config_manager.sync_vault_on_open():
                self.config = self.config_manager.settings
                self._apply_ui_scale(self.config.general.ui_scale)
            sort_order = self._get_sort_order()
            self._applied_sort_order = sort_order
            self.sidebar.set_root_dir(self.storage.root_dir)
            self.sidebar.set_collapsed_folders(self.config.session.collapsed_folders)
            self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
            self.sidebar.set_folder_colors(self.config.appearance.folder_colors)
            self.note_list.set_note_colors(self.config.appearance.note_colors)
            folders = self.storage.get_folders(sort_order=sort_order)

            # If an initial file or directory was requested (CLI or file manager), it takes priority
            if self._initial_path is not None:
                self.sidebar.set_folders(folders, sort_order=sort_order)
                self._update_watcher_paths()
                self._refresh_notes()
                self.open_file_or_folder(self._initial_path)
                return

            restored_folder: Optional[Path] = None
            restored_note: Optional[Path] = None
            restored_cursor = 0
            restored_scroll = 0
            if self.config.general.startup_action == "last_note":
                sess = self.config.session
                cand_folder = self._resolve_workspace_path(sess.last_folder, expect_dir=True)
                if cand_folder is not None and cand_folder != self.storage.root_dir.resolve():
                    restored_folder = cand_folder

                cand_note = self._resolve_workspace_path(sess.last_note, expect_dir=False)
                if cand_note is not None:
                    if restored_folder is None or cand_note.parent == restored_folder:
                        restored_note = cand_note
                        restored_cursor = max(0, sess.last_cursor_pos)
                        restored_scroll = max(0, sess.last_scroll_y)

            self._current_folder = restored_folder
            self.sidebar.set_folders(folders, current_selection=restored_folder, sort_order=sort_order)
            self._update_watcher_paths()

            defer_large_startup_note = False
            if restored_note is not None:
                self.editor.set_pending_restore_state(restored_note, restored_cursor, restored_scroll)
                stat_sig = get_file_stat_signature(restored_note)
                if stat_sig is not None and stat_sig[1] >= STARTUP_DEFER_LOAD_BYTES:
                    defer_large_startup_note = True

            saved_open_tabs = (
                list(self.config.session.open_tabs)
                if self.config.general.startup_action == "last_note"
                else []
            )

            # Restore previously open tabs before _refresh_notes so tab order is preserved
            for raw_tab in saved_open_tabs:
                tab_path = self._resolve_workspace_path(raw_tab, expect_dir=False)
                if tab_path is not None:
                    is_active_tab = restored_note is not None and tab_path == restored_note
                    self.editor.tab_bar.open_tab(
                        tab_path,
                        tab_path.stem,
                        activate=is_active_tab,
                        emit_signal=False,
                    )

            should_emit_initial = (restored_note is not None) and (not defer_large_startup_note)
            self._refresh_notes(
                preserve_path=str(restored_note) if restored_note is not None else None,
                emit_selection=should_emit_initial,
            )
            if restored_note is None:
                if self.editor.tab_bar.count() > 0:
                    first_tab = self.editor.tab_bar.all_paths()[0]
                    self._on_tab_activated(first_tab)
                else:
                    self.note_list.clear_selection()
                    self.editor.load_note(None)

            if defer_large_startup_note and restored_note is not None:
                deferred_note = next(
                    (n for n in self._all_current_notes if n.path == restored_note),
                    None,
                ) or Note.from_file(restored_note)
                if deferred_note is not None:
                    self._current_note = deferred_note
                    self.editor.tab_bar.open_tab(
                        deferred_note.path,
                        deferred_note.title,
                        activate=True,
                        emit_signal=False,
                    )
                    self.editor.show_deferred_large_note(deferred_note)
            # Auto-create an initial note only on a brand-new empty workspace
            elif not self._all_current_notes and restored_folder is None and not folders:
                self._on_create_note()
            elif self._current_note is not None:
                self.editor.editor.setFocus()
        finally:
            self._is_initializing = False

    def open_file_or_folder(self, target: Union[str, Path]) -> bool:
        """Open a Markdown file in the editor or a folder as the active workspace.

        Validates that files are genuine Markdown/text documents and rejects binary/unsupported formats.
        """
        path = Path(target).resolve()
        is_valid, err_title, err_msg = validate_markdown_file(path)
        if not is_valid:
            QMessageBox.warning(self, err_title or "Error", err_msg or f"Cannot open '{path.name}'.")
            return False

        # Case 1: Target is a directory -> open directory as notes root
        if path.is_dir():
            self.storage.root_dir = path
            self.config_manager.set_vault_dir(path)
            self.config_manager.sync_vault_on_open()
            self.config = self.config_manager.settings
            sort_order = self._get_sort_order()
            self.sidebar.set_root_dir(path)
            self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
            self.sidebar.set_folder_colors(self.config.appearance.folder_colors)
            self.note_list.set_note_colors(self.config.appearance.note_colors)
            folders = self.storage.get_folders(sort_order=sort_order)
            self.sidebar.set_folders(folders, sort_order=sort_order)
            self._current_folder = None
            self._update_watcher_paths()
            self._refresh_notes()
            self.setWindowTitle(f"{path.name} — Markup Notes")
            return True

        # Case 2: Target is a Markdown / text file
        # Check if it is inside the current storage root
        try:
            rel = path.relative_to(self.storage.root_dir)
            parent_folder = path.parent if path.parent != self.storage.root_dir else None
            self._current_folder = parent_folder
            self._refresh_notes(preserve_path=str(path), emit_selection=True)
            self.setWindowTitle(f"{path.stem} — Markup Notes")
            return True
        except ValueError:
            # External file outside the notes workspace -> clone and persist it into the workspace
            external_note = Note.from_file(path)
            if external_note is None:
                QMessageBox.warning(self, "Read Error", f"Unable to read content from '{path.name}'.")
                return False

            # Create a new note in the active workspace and copy external content
            imported_note = self.storage.create_note(
                folder=self._current_folder,
                initial_title=path.stem or "Untitled",
            )
            if imported_note is not None:
                self.storage.save_note_content(imported_note.path, external_note.content)
                reloaded = Note.from_file(imported_note.path)
                if reloaded is not None:
                    imported_note = reloaded
                else:
                    imported_note.content = external_note.content
                self._refresh_notes(preserve_path=str(imported_note.path), emit_selection=True)
                self.editor.load_note(imported_note)
                self.setWindowTitle(f"{imported_note.title} — Markup Notes")
            else:
                self._current_note = external_note
                self.editor.load_note(external_note)
                self.setWindowTitle(f"{path.name} — Markup Notes")
            return True

    def _on_open_file_dialog(self) -> None:
        """Open native XDG Desktop Portal file dialog to select and load a Markdown file."""
        if self._pending_chord == "Ctrl+K":
            self._clear_pending_chord()
            self._on_close_other_tabs()
            return
        from PyQt6.QtWidgets import QFileDialog

        start_dir = (
            str(self.storage.root_dir)
            if self.storage.root_dir.exists()
            else str(Path.home())
        )
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Markdown File",
            start_dir,
            "Markdown Files (*.md *.markdown *.mdown *.mkd *.txt);;All Files (*)",
        )
        if file_path:
            self.open_file_or_folder(Path(file_path))

    def _on_open_folder_dialog(self) -> None:
        """Open native XDG Desktop Portal dialog to select a folder as workspace."""
        from PyQt6.QtWidgets import QFileDialog

        start_dir = (
            str(self.storage.root_dir)
            if self.storage.root_dir.exists()
            else str(Path.home())
        )
        folder_path = QFileDialog.getExistingDirectory(
            self,
            "Open Notes Folder",
            start_dir,
        )
        if folder_path:
            self.open_file_or_folder(Path(folder_path))

    def _update_watcher_paths(self) -> None:
        """Update watched directories for external modifications."""
        dirs_to_watch = [str(self.storage.root_dir)]
        for f in self.storage.get_folders():
            dirs_to_watch.append(str(f))
        current_watched = self.watcher.directories()
        if current_watched:
            self.watcher.removePaths(current_watched)
        if dirs_to_watch:
            self.watcher.addPaths(dirs_to_watch)

    def _on_external_change(self, path: str) -> None:
        """Handle external changes to notes directory without interrupting active typing."""
        if self._is_saving_internally:
            return
        self.editor.clear_inactive_note_cache()
        if self._current_folder is not None and not self._current_folder.exists():
            self._current_folder = None
        sort_order = self._get_sort_order()
        self.sidebar.set_folders(
            self.storage.get_folders(sort_order=sort_order),
            current_selection=self._current_folder,
            sort_order=sort_order,
        )
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()
        self._update_watcher_paths()
        current_path = str(self._current_note.path) if self._current_note else None
        self._refresh_notes(preserve_path=current_path, emit_selection=False)

    def reload_workspace(self) -> None:
        """Reload folders, notes, active document, and customizations from disk to sync with other instances."""
        # Cancel pending debounced save timers so stale local state never overwrites newer disk edits
        self.editor._save_timer.stop()
        self.editor._title_timer.stop()
        self._save_queue.wait_for_done()

        # Reload config and vault customizations (pins, colors) written by another instance
        self.config_manager.load()
        self.config_manager.resolve_vault_sync(
            customizations_changed=True,
            settings_changed=False,
        )
        self.sidebar.set_folder_colors(self.config.appearance.folder_colors)
        self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
        self.note_list.set_note_colors(self.config.appearance.note_colors)

        # Refresh folder hierarchy and watcher paths
        if self._current_folder is not None and not self._current_folder.exists():
            self._current_folder = None
        sort_order = self._get_sort_order()
        self.sidebar.set_folders(
            self.storage.get_folders(sort_order=sort_order),
            current_selection=self._current_folder,
            sort_order=sort_order,
        )
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()
        self._update_watcher_paths()

        # Clear inactive document cache and reload active note preserving cursor & scroll
        self.editor.clear_inactive_note_cache()
        active_path = self._current_note.path if self._current_note is not None else None
        if active_path is not None:
            saved_cursor = self.editor.editor.textCursor().position()
            saved_scroll = self.editor.editor.verticalScrollBar().value()
            self.editor.invalidate_note_cache(active_path)
            if active_path.exists():
                reloaded = Note.from_file(active_path)
                if reloaded is not None:
                    self._current_note = reloaded
                    self.editor.set_pending_restore_state(active_path, saved_cursor, saved_scroll)
                    self.editor.load_note(reloaded)
            else:
                self._current_note = None
                self.editor.load_note(None)

        preserve = str(self._current_note.path) if self._current_note else None
        self._refresh_notes(preserve_path=preserve, emit_selection=False)
        self.backup_panel.refresh_status()

    def _clear_saving_flag(self) -> None:
        """Reset internal saving guard flag."""
        self._is_saving_internally = False

    def _apply_note_list_view(self, preserve_path: Optional[str] = None, emit_selection: bool = True) -> None:
        """Filter `_all_current_notes` against search bar and update the note list widget."""
        self.note_list.set_path_context(
            self.storage.root_dir,
            show_relative_path=(self._current_folder is None),
        )
        query = self.note_list.search_bar.text().strip().lower()

        if query:
            filtered = [
                n for n in self._all_current_notes
                if note_matches_query(
                    n.title,
                    n.path,
                    n.content if n.has_loaded_content else None,
                    query,
                )
            ]
        else:
            filtered = self._all_current_notes

        self.note_list.set_notes(
            filtered,
            preserve_selection_path=preserve_path,
            emit_selection=emit_selection,
        )

        # If list is empty, clear editor
        if not filtered and emit_selection:
            self._current_note = None
            self.editor.load_note(None)

    def _refresh_notes(self, preserve_path: Optional[str] = None, emit_selection: bool = True) -> None:
        """Reload notes for the current folder using active pin order and sort order."""
        raw_notes = self.storage.list_notes(
            self._current_folder,
            sort_order=self._get_sort_order(),
        )
        self._all_current_notes = sort_notes(
            raw_notes,
            sort_order=self._get_sort_order(),
            pinned_keys=self.config.general.pinned_notes,
            root_dir=self.storage.root_dir,
        )
        self._apply_note_list_view(preserve_path=preserve_path, emit_selection=emit_selection)
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()

    def _upsert_current_note_in_list(self, old_path: Path, updated_note: Note) -> None:
        """Update or insert a note inside `_all_current_notes` without rescanning disk."""
        updated_list = [n for n in self._all_current_notes if n.path not in (old_path, updated_note.path)]
        updated_list.append(updated_note)
        self._all_current_notes = sort_notes(
            updated_list,
            sort_order=self._get_sort_order(),
            pinned_keys=self.config.general.pinned_notes,
            root_dir=self.storage.root_dir,
        )

    def _on_toggle_pin_note(self, note: Note) -> None:
        """Toggle pin state for `note` and move latest pin to the top of the list."""
        rel_key = self._serialize_workspace_path(note.path)
        if not rel_key:
            return
        self.config_manager.toggle_pin_note(rel_key)
        self._all_current_notes = sort_notes(
            self._all_current_notes,
            sort_order=self._get_sort_order(),
            pinned_keys=self.config.general.pinned_notes,
            root_dir=self.storage.root_dir,
        )
        self._apply_note_list_view(preserve_path=str(note.path), emit_selection=False)
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()

    def _on_toggle_pin_active_note(self) -> None:
        """Toggle pin state for the currently open or selected note."""
        target = self._current_note or self.note_list.get_selected_note()
        if target is not None:
            self._on_toggle_pin_note(target)

    def _on_toggle_pin_folder(self, folder: Path) -> None:
        """Toggle pin state for `folder` and keep latest pin on top within its level."""
        rel_key = self._serialize_workspace_path(folder)
        if not rel_key:
            return
        self.config_manager.toggle_pin_folder(rel_key)
        self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
        sort_order = self._get_sort_order()
        self.sidebar.set_folders(
            self.storage.get_folders(sort_order=sort_order),
            current_selection=self._current_folder,
            sort_order=sort_order,
        )
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()

    def _on_alt_p_pressed(self) -> None:
        """Pin/unpin focused folder if sidebar tree has focus, else pin/unpin active note."""
        if self.sidebar.tree_widget.hasFocus():
            current_item = self.sidebar.tree_widget.currentItem()
            if current_item is not None:
                folder = current_item.data(0, Qt.ItemDataRole.UserRole)
                if folder is not None:
                    self._on_toggle_pin_folder(folder)
                    return
        self._on_toggle_pin_active_note()

    def _on_breadcrumb_folder_clicked(self, folder_path: Path) -> None:
        """Navigate sidebar/notes list to the clicked breadcrumb folder."""
        try:
            is_root = folder_path.resolve() == self.storage.root_dir.resolve()
        except OSError:
            is_root = folder_path == self.storage.root_dir
        if is_root:
            self.sidebar.select_all_notes()
        else:
            self._on_folder_selected(folder_path)

    def _on_folder_selected(self, folder: Optional[Path]) -> None:
        self.flush_pending_save()
        if self._current_note is not None:
            self._current_note.content = None
        self._current_folder = folder
        self._refresh_notes()
        self._schedule_session_save()

    def _on_create_folder(
        self, folder_name: str, parent_folder: Optional[Path] = None
    ) -> None:
        is_valid, err_title, err_msg = validate_folder_name(folder_name)
        if not is_valid:
            ModernMessageDialog.show_error(
                self,
                err_title or "Invalid Folder Name",
                err_msg or "Please enter a valid folder name.",
            )
            return

        safe_name = self.storage.sanitize_filename(folder_name)
        if not safe_name:
            ModernMessageDialog.show_error(
                self,
                "Invalid Folder Name",
                "Please enter a valid folder name containing letters or numbers.",
            )
            return

        base_dir = (
            parent_folder
            if (parent_folder is not None and parent_folder.exists())
            else self.storage.root_dir
        )
        target_path = base_dir / safe_name
        if target_path.exists():
            loc = f"inside '{parent_folder.name}'" if parent_folder else "in Folders"
            ModernMessageDialog.show_error(
                self,
                "Folder Already Exists",
                f"A folder named '{folder_name}' already exists {loc}.\nPlease choose a different name.",
            )
            return

        new_folder = self.storage.create_folder(folder_name, parent_folder=parent_folder)
        if new_folder is not None:
            if parent_folder is not None:
                self.sidebar.expand_folder(parent_folder)
            sort_order = self._get_sort_order()
            folders = self.storage.get_folders(sort_order=sort_order)
            self.sidebar.set_folders(folders, current_selection=new_folder, sort_order=sort_order)
            self._current_folder = new_folder
            self._update_watcher_paths()
            self._refresh_notes()
            if self._is_unified_sidebar() and hasattr(self, "explorer_sidebar"):
                self.explorer_sidebar.select_folder(new_folder)
        else:
            ModernMessageDialog.show_error(
                self,
                "Folder Creation Failed",
                f"Could not create folder '{folder_name}'. Please check disk permissions.",
            )

    def _reveal_active_note_parents(self, note: Optional[Note]) -> None:
        """Expand only the ancestor folders containing `note` in the sidebar tree."""
        if self._is_initializing or note is None:
            return
        self.sidebar.reveal_folder(note.path.parent)
        if self._is_unified_sidebar() and hasattr(self, "explorer_sidebar"):
            self.explorer_sidebar.select_note_by_path(str(note.path), emit_signal=False)

    def _on_editor_focus_received(self) -> None:
        """Reveal the currently active note's parent folders when editor text receives focus."""
        self._reveal_active_note_parents(self._current_note)

    def _on_note_selected(self, note: Note) -> None:
        if self._current_note is not None and self._current_note.path == note.path:
            self.editor.tab_bar.open_tab(note.path, note.title, activate=True, emit_signal=False)
            self._reveal_active_note_parents(note)
            return
        prev_note = self._current_note
        self.flush_pending_save()
        if prev_note is not None and prev_note.path != note.path:
            prev_note.content = None
        self._current_note = note
        self.editor.tab_bar.open_tab(note.path, note.title, activate=True, emit_signal=False)
        self.editor.load_note(note)
        self._reveal_active_note_parents(note)
        self._schedule_session_save()

    def _on_create_note_in_folder(self, folder: Optional[Path]) -> None:
        """Create a new note inside the specified folder (from unified explorer)."""
        self._current_folder = folder
        self._on_create_note()

    def _on_create_note(self) -> None:
        self._is_saving_internally = True
        new_note = self.storage.create_note(folder=self._current_folder)
        if new_note is not None:
            self._current_note = None
            self._refresh_notes(preserve_path=str(new_note.path), emit_selection=True)
            self.editor.title_edit.setFocus()
            self.editor.title_edit.selectAll()
            self.backup_panel.refresh_status()
            self.backup_panel.schedule_auto_backup()
        QTimer.singleShot(500, self._clear_saving_flag)

    def _create_note_from_canvas(self, initial_title: str, initial_content: str) -> None:
        """Create and persist a new note from empty-canvas edits without disturbing cursor focus."""
        self._is_saving_internally = True
        new_note = self.storage.create_note(folder=self._current_folder, initial_title=initial_title)
        if new_note is not None:
            if initial_content:
                self.storage.save_note_content(new_note.path, initial_content)
            self._current_note = Note.from_file(new_note.path)
            if self._current_note is not None:
                self.editor.tab_bar.open_tab(
                    self._current_note.path,
                    self._current_note.title,
                    activate=True,
                    emit_signal=False,
                )
                self.editor.update_meta(self._current_note)
                self.editor.register_created_note_in_cache(self._current_note)
                self._refresh_notes(preserve_path=str(new_note.path), emit_selection=False)
                self.backup_panel.refresh_status()
                self.backup_panel.schedule_auto_backup()
        QTimer.singleShot(500, self._clear_saving_flag)

    def _on_create_note_with_content(self, initial_content: str) -> None:
        """Create a new note with typed content when user writes on empty canvas."""
        self._create_note_from_canvas("Untitled", initial_content)

    def _on_create_note_with_title(self, initial_title: str, initial_content: str) -> None:
        """Create a new note with a custom title when user types a title on empty canvas."""
        self._create_note_from_canvas(initial_title, initial_content)

    def _on_content_saved(self, new_content: str) -> None:
        if self._current_note is None:
            return

        self._is_saving_internally = True
        current_path = self._current_note.path
        success = self._save_queue.save(
            current_path,
            new_content,
            self.storage.save_note_content,
        )
        if not success:
            self._is_saving_internally = False
            return

        # Update current note instance and card preview in memory without rescanning folder
        self._current_note = Note.from_memory(current_path, new_content, time.time())
        self.editor.update_meta(self._current_note)
        self.editor.sync_active_cache_stat(current_path)
        self.note_list.update_note_card(str(current_path), self._current_note)
        if self._is_unified_sidebar() and hasattr(self, "explorer_sidebar"):
            self.explorer_sidebar.update_note_card(str(current_path), self._current_note)
        self._upsert_current_note_in_list(current_path, self._current_note)
        self.backup_panel.refresh_status()
        self.backup_panel.schedule_auto_backup()

        QTimer.singleShot(500, self._clear_saving_flag)

    def _on_note_title_changed(self, new_title: str) -> None:
        """Rename note file when user edits the title in the editor panel."""
        if self._current_note is None:
            return

        sanitized_title = self.storage.sanitize_filename(new_title)
        if not sanitized_title:
            return

        current_path = self._current_note.path
        if sanitized_title == current_path.stem:
            return

        self._save_queue.wait_for_done()
        self._is_saving_internally = True
        renamed_path = self.storage.rename_note_file(current_path, sanitized_title)
        if renamed_path != current_path:
            self._transfer_note_color(str(current_path), str(renamed_path))
            self.config_manager.transfer_note_pin(
                self._serialize_workspace_path(current_path),
                self._serialize_workspace_path(renamed_path),
            )
            self.editor.rename_cached_note(current_path, renamed_path)
            current_content = self.editor.get_content()
            self._current_note = Note.from_memory(renamed_path, current_content, time.time())
            self.editor.update_meta(self._current_note)
            self.note_list.update_note_card(str(current_path), self._current_note)
            if self._is_unified_sidebar() and hasattr(self, "explorer_sidebar"):
                self._sync_explorer_sidebar()
            self._upsert_current_note_in_list(current_path, self._current_note)
            self.backup_panel.refresh_status()
            self.backup_panel.schedule_auto_backup()

        QTimer.singleShot(500, self._clear_saving_flag)

    def _on_delete_note(self) -> None:
        if self._current_note is None:
            return

        confirmed = True
        if self.config_manager.settings.general.confirm_delete:
            confirmed = ModernConfirmDialog.ask(
                self,
                title="Delete Note",
                message=f"Are you sure you want to delete '{self._current_note.title}'?",
                confirm_text="Delete",
                is_destructive=True,
            )
        if confirmed:
            deleted_path = self._current_note.path
            self.config_manager.set_note_color(str(deleted_path), None)
            self.editor.invalidate_note_cache(deleted_path)
            self.editor.tab_bar.close_tab(deleted_path)
            self.storage.delete_note(deleted_path)
            self._current_note = None
            self._refresh_notes()
            self.backup_panel.refresh_status()
            self.backup_panel.schedule_auto_backup()

    def _on_rename_folder(self, folder_path: Path) -> None:
        """Rename an existing folder."""
        new_name, ok = ModernInputDialog.get_text(
            self,
            title="Rename Folder",
            prompt="Enter new folder name:",
            default=folder_path.name,
            confirm_text="Rename",
            icon_type="rename",
            validator=validate_folder_name,
            max_length=MAX_FOLDER_NAME_LENGTH,
        )
        if ok and new_name and new_name != folder_path.name:
            is_valid, err_title, err_msg = validate_folder_name(new_name)
            if not is_valid:
                ModernMessageDialog.show_error(
                    self,
                    err_title or "Invalid Folder Name",
                    err_msg or "Please enter a valid folder name.",
                )
                return

            safe_name = self.storage.sanitize_filename(new_name)
            if not safe_name:
                ModernMessageDialog.show_error(
                    self,
                    "Invalid Folder Name",
                    "Please enter a valid folder name containing letters or numbers.",
                )
                return
            target_path = folder_path.parent / safe_name
            if target_path.exists() and target_path != folder_path:
                ModernMessageDialog.show_error(
                    self,
                    "Folder Already Exists",
                    f"A folder named '{new_name}' already exists in this location.\nPlease choose a different name.",
                )
                return

            renamed_folder = self.storage.rename_folder(folder_path, new_name)
            if renamed_folder is not None:
                self.editor.invalidate_folder_cache(folder_path)
                self._transfer_folder_color(folder_path.name, new_name)
                self.config_manager.transfer_folder_pin(
                    self._serialize_workspace_path(folder_path),
                    self._serialize_workspace_path(renamed_folder),
                )
                self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
                if self._current_folder == folder_path:
                    self._current_folder = renamed_folder
                self._update_watcher_paths()
                sort_order = self._get_sort_order()
                self.sidebar.set_folders(
                    self.storage.get_folders(sort_order=sort_order),
                    current_selection=self._current_folder,
                    sort_order=sort_order,
                )
                self._refresh_notes()
            else:
                ModernMessageDialog.show_error(
                    self,
                    "Rename Failed",
                    f"Could not rename folder '{folder_path.name}'. Please check disk permissions.",
                )

    def _on_delete_folder(self, folder_path: Path) -> None:
        """Delete an existing folder and all notes inside it."""
        notes = self.storage.list_notes(folder_path)
        count = len(notes)
        msg = (
            f"Are you sure you want to delete folder '{folder_path.name}' and all {count} notes inside it? They will be moved to Trash."
            if count > 0
            else f"Are you sure you want to delete folder '{folder_path.name}'?"
        )
        confirmed = True
        if self.config_manager.settings.general.confirm_delete:
            confirmed = ModernConfirmDialog.ask(
                self,
                title="Delete Folder",
                message=msg,
                confirm_text="Delete",
                is_destructive=True,
            )
        if confirmed:
            self.config_manager.set_folder_color(folder_path.name, None)
            self.config_manager.remove_folder_pin(self._serialize_workspace_path(folder_path))
            self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
            self.editor.invalidate_folder_cache(folder_path)
            self.storage.delete_folder(folder_path)
            if self._current_folder == folder_path:
                self._current_folder = None
            self._update_watcher_paths()
            sort_order = self._get_sort_order()
            self.sidebar.set_folders(
                self.storage.get_folders(sort_order=sort_order),
                current_selection=self._current_folder,
                sort_order=sort_order,
            )
            self._refresh_notes()

    def _on_delete_folders_batch(self, folders: List[Path]) -> None:
        """Delete multiple selected folders in batch."""
        count = len(folders)
        if count == 0:
            return
        msg = f"Are you sure you want to delete {count} selected folders and all notes inside them? They will be moved to Trash."
        confirmed = True
        if self.config_manager.settings.general.confirm_delete:
            confirmed = ModernConfirmDialog.ask(
                self,
                title=f"Delete {count} Folders",
                message=msg,
                confirm_text="Delete",
                is_destructive=True,
            )
        if confirmed:
            for f in folders:
                self.config_manager.set_folder_color(f.name, None)
                self.config_manager.remove_folder_pin(self._serialize_workspace_path(f))
                self.editor.invalidate_folder_cache(f)
            self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
            self.storage.delete_folders_batch(folders)
            if self._current_folder in folders:
                self._current_folder = None
            self._update_watcher_paths()
            self.sidebar.exit_selection_mode()
            sort_order = self._get_sort_order()
            self.sidebar.set_folders(
                self.storage.get_folders(sort_order=sort_order),
                current_selection=self._current_folder,
                sort_order=sort_order,
            )
            self._refresh_notes()

    def _on_rename_note(self, note: Note) -> None:
        """Rename a note from right-click context menu."""
        new_title, ok = ModernInputDialog.get_text(
            self,
            title="Rename Note",
            prompt="Enter new note title:",
            default=note.title,
            confirm_text="Rename",
            icon_type="rename",
        )
        if ok and new_title and new_title != note.title:
            self._is_saving_internally = True
            renamed_path = self.storage.rename_note_file(note.path, new_title)
            if renamed_path != note.path:
                self._transfer_note_color(str(note.path), str(renamed_path))
                self.config_manager.transfer_note_pin(
                    self._serialize_workspace_path(note.path),
                    self._serialize_workspace_path(renamed_path),
                )
                self.editor.rename_cached_note(note.path, renamed_path)

            updated_note = Note.from_file(renamed_path)
            if updated_note is not None:
                if self._current_note and self._current_note.path == note.path:
                    self._current_note = updated_note
                    self.editor.load_note(updated_note)
                self.note_list.update_note_card(str(note.path), updated_note)
                self._refresh_notes(preserve_path=str(renamed_path), emit_selection=False)
                self.backup_panel.refresh_status()
                self.backup_panel.schedule_auto_backup()

            QTimer.singleShot(500, self._clear_saving_flag)

    def _on_delete_single_note(self, note: Note) -> None:
        """Delete a single note from right-click context menu."""
        confirmed = True
        if self.config_manager.settings.general.confirm_delete:
            confirmed = ModernConfirmDialog.ask(
                self,
                title="Delete Note",
                message=f"Are you sure you want to delete '{note.title}'?",
                confirm_text="Delete",
                is_destructive=True,
            )
        if confirmed:
            self.config_manager.set_note_color(str(note.path), None)
            self.config_manager.remove_note_pin(self._serialize_workspace_path(note.path))
            self.editor.invalidate_note_cache(note.path)
            self.storage.delete_note(note.path)
            if self._current_note and self._current_note.path == note.path:
                self._current_note = None
                self.editor.load_note(None)
            self._refresh_notes()
            self.backup_panel.refresh_status()
            self.backup_panel.schedule_auto_backup()

    def _on_delete_notes_batch(self, notes: List[Note]) -> None:
        """Delete multiple notes in one batch from selection mode."""
        count = len(notes)
        if count == 0:
            return
        confirmed = True
        if self.config_manager.settings.general.confirm_delete:
            confirmed = ModernConfirmDialog.ask(
                self,
                title=f"Delete {count} Notes",
                message=f"Are you sure you want to delete {count} selected notes? They will be moved to Trash.",
                confirm_text="Delete",
                is_destructive=True,
            )
        if confirmed:
            paths = [n.path for n in notes]
            for n in notes:
                self.config_manager.set_note_color(str(n.path), None)
                self.editor.invalidate_note_cache(n.path)
            self.storage.delete_notes_batch(paths)
            if self._current_note and self._current_note.path in paths:
                self._current_note = None
                self.editor.load_note(None)
            self.note_list.exit_selection_mode()
            self._refresh_notes()
            self.backup_panel.refresh_status()
            self.backup_panel.schedule_auto_backup()

    def _on_explorer_delete_batch(self, folders: List[Path], notes: List[Note]) -> None:
        """Delete multiple selected folders and/or notes from the unified Explorer."""
        folder_set = set(folders)
        # Skip subfolders whose ancestor folder is already in folder_set
        top_folders = [
            f for f in folders
            if not any(anc in folder_set for anc in f.parents)
        ]
        # Skip notes that live inside a folder already being deleted
        top_notes = [
            n for n in notes
            if not any(anc in folder_set for anc in n.path.parents)
        ]
        total_count = len(top_folders) + len(top_notes)
        if total_count == 0:
            return

        confirmed = True
        if self.config_manager.settings.general.confirm_delete:
            confirmed = ModernConfirmDialog.ask(
                self,
                title=f"Delete {total_count} Items",
                message=(
                    f"Are you sure you want to delete {total_count} selected item"
                    f"{'s' if total_count != 1 else ''}? They will be moved to Trash."
                ),
                confirm_text="Delete",
                is_destructive=True,
            )
        if not confirmed:
            return

        for f in top_folders:
            self.config_manager.set_folder_color(f.name, None)
            self.config_manager.remove_folder_pin(self._serialize_workspace_path(f))
            self.editor.invalidate_folder_cache(f)
            for tab_p in list(self.editor.tab_bar.all_paths()):
                if f in tab_p.parents:
                    self._on_tab_close_requested(tab_p)
        if top_folders:
            self.storage.delete_folders_batch(top_folders)
            if self._current_folder is not None and (
                self._current_folder in folder_set
                or any(anc in folder_set for anc in self._current_folder.parents)
            ):
                self._current_folder = None

        note_paths = [n.path for n in top_notes]
        for n in top_notes:
            self.config_manager.set_note_color(str(n.path), None)
            self.config_manager.remove_note_pin(self._serialize_workspace_path(n.path))
            self.editor.invalidate_note_cache(n.path)
            if any(p == n.path for p in self.editor.tab_bar.all_paths()):
                self._on_tab_close_requested(n.path)
        if note_paths:
            self.storage.delete_notes_batch(note_paths)

        sort_order = self._get_sort_order()
        self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
        self.sidebar.set_folders(
            self.storage.get_folders(sort_order=sort_order),
            current_selection=self._current_folder,
            sort_order=sort_order,
        )
        self._update_watcher_paths()
        self._refresh_notes()
        self.backup_panel.refresh_status()
        self.backup_panel.schedule_auto_backup()

    def _on_select_all_notes_requested(self) -> None:
        """Enter selection mode on notes list from sidebar All Notes right-click."""
        self.note_list.enter_selection_mode()

    def _on_search_filter(self, query: str) -> None:
        if not query:
            self.note_list.set_notes(self._all_current_notes)
            return

        query_lower = query.lower()
        filtered = [
            n for n in self._all_current_notes
            if note_matches_query(
                n.title,
                n.path,
                n.content if n.has_loaded_content else None,
                query_lower,
            )
        ]
        self.note_list.set_notes(filtered)

    def _is_unified_sidebar(self) -> bool:
        """Return True when the left sidebar is configured in unified VS Code-style tree mode."""
        return getattr(self.config.layout, "sidebar_layout", "two_pane") == "unified_tree"

    def _sync_explorer_sidebar(self) -> None:
        """Populate and synchronize the unified ExplorerSidebar with current vault data."""
        if not hasattr(self, "explorer_sidebar") or not self._is_unified_sidebar():
            return
        sort_order = self._get_sort_order()
        self.explorer_sidebar.set_root_dir(self.storage.root_dir)
        self.explorer_sidebar.set_collapsed_folders(self.config.session.collapsed_folders)
        self.explorer_sidebar.set_pinned_folders(self.config.general.pinned_folders)
        self.explorer_sidebar.set_pinned_notes(self.config.general.pinned_notes)
        self.explorer_sidebar.set_folder_colors(self.config.appearance.folder_colors)
        self.explorer_sidebar.set_note_colors(self.config.appearance.note_colors)
        folders = self.storage.get_folders(sort_order=sort_order)
        all_notes = self.storage.list_notes(folder=None, sort_order=sort_order)
        self.explorer_sidebar.set_data(folders, all_notes, sort_order=sort_order)
        if self._current_note is not None:
            self.explorer_sidebar.select_note_by_path(str(self._current_note.path), emit_signal=False)

    def apply_sidebar_layout(self, layout_mode: Optional[str] = None) -> None:
        """Switch live between 'two_pane' (Folders + Notes) and 'unified_tree' (VS Code Explorer)."""
        mode = layout_mode or getattr(self.config.layout, "sidebar_layout", "two_pane")
        sizes = list(self.splitter.sizes())
        total_w = sum(sizes) if sum(sizes) > 0 else self.width()
        right_w = sizes[3] if len(sizes) > 3 else 0

        if mode == "unified_tree":
            self.left_sidebar_stack.setCurrentWidget(self.explorer_sidebar)
            self.note_list.hide()
            self._sync_explorer_sidebar()
            left_w = (
                self.config.layout.unified_sidebar_width
                if self.config.layout.folders_visible
                else 0
            )
            editor_w = max(200, total_w - left_w - right_w)
            self.splitter.setSizes([left_w, 0, editor_w, right_w])
        else:
            self.left_sidebar_stack.setCurrentWidget(self.sidebar)
            self.note_list.show()
            folders_w = self.config.layout.folders_width if self.config.layout.folders_visible else 0
            notes_w = self.config.layout.notes_list_width if self.config.layout.notes_list_visible else 0
            editor_w = max(200, total_w - folders_w - notes_w - right_w)
            self.splitter.setSizes([folders_w, notes_w, editor_w, right_w])

        self._update_panel_buttons()

    def _on_splitter_moved(self, pos: int, index: int) -> None:
        """Track manual splitter adjustments and sync to configuration."""
        sizes = self.splitter.sizes()
        if self._is_unified_sidebar():
            if sizes[0] > 50:
                self.config.layout.unified_sidebar_width = sizes[0]
                self.config.layout.folders_visible = True
            elif sizes[0] == 0:
                self.config.layout.folders_visible = False
        else:
            if sizes[0] > 50:
                self.config.layout.folders_width = sizes[0]
                self.config.layout.folders_visible = True
            elif sizes[0] == 0:
                self.config.layout.folders_visible = False

            if sizes[1] > 50:
                self.config.layout.notes_list_width = sizes[1]
                self.config.layout.notes_list_visible = True
            elif sizes[1] == 0:
                self.config.layout.notes_list_visible = False

        self._update_panel_buttons()
        self.config_manager.save()

    def _update_panel_buttons(self) -> None:
        """Synchronize toggle button visibilities and tooltips with current state."""
        folders_open = self.config.layout.folders_visible
        notes_open = self.config.layout.notes_list_visible

        if self._is_unified_sidebar():
            if hasattr(self, "explorer_sidebar"):
                self.explorer_sidebar.collapse_btn.setVisible(folders_open)
                self.explorer_sidebar.collapse_btn.setToolTip("Collapse Explorer (Ctrl+\\)")
            self.editor.expand_notes_btn.setVisible(not folders_open)
            self.editor.expand_notes_btn.setToolTip("Show Explorer (Ctrl+\\)")
            return

        # 1. Folders domain: Sidebar owns its collapse button when open
        self.sidebar.collapse_btn.setVisible(folders_open)
        self.sidebar.collapse_btn.setToolTip("Collapse Folders (Ctrl+\\)")

        # 2. Folders restore button in Note List header: only visible when Folders is collapsed
        self.note_list.toggle_folders_btn.setVisible(not folders_open)
        self.note_list.toggle_folders_btn.setToolTip("Show Folders (Ctrl+\\)")

        # 3. Notes domain: Note List owns its collapse button when open
        self.note_list.collapse_notes_btn.setVisible(notes_open)
        self.note_list.collapse_notes_btn.setToolTip("Collapse Notes (Ctrl+Shift+\\)")

        # 4. Notes restore button in Editor header: only visible when Notes is collapsed
        self.editor.expand_notes_btn.setVisible(not notes_open)
        self.editor.expand_notes_btn.setToolTip("Show Notes (Ctrl+Shift+\\)")

    def _animate_splitter_pane(self, pane_index: int, target_w: int) -> None:
        """Smoothly slide a splitter pane to target_w using QVariantAnimation."""
        if self._active_pane_anim is not None:
            self._active_pane_anim.stop()
            self._active_pane_anim = None

        sizes = list(self.splitter.sizes())
        start_w = sizes[pane_index]
        if start_w == target_w:
            self._update_panel_buttons()
            return

        total_w = sum(sizes)
        if pane_index == 3:
            folders_w, notes_w = sizes[0], sizes[1]
            self.right_sidebar.setMinimumWidth(0)

            anim = QVariantAnimation(self)
            anim.setDuration(220)
            anim.setStartValue(start_w)
            anim.setEndValue(target_w)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)

            def _on_right_step(val: object) -> None:
                curr_w = int(val)
                editor_w = max(100, total_w - folders_w - notes_w - curr_w)
                self.splitter.setSizes([folders_w, notes_w, editor_w, curr_w])

            def _on_right_finish() -> None:
                self._active_pane_anim = None
                editor_w = max(100, total_w - folders_w - notes_w - target_w)
                self.splitter.setSizes([folders_w, notes_w, editor_w, target_w])
                if target_w > 0:
                    if self.right_sidebar.currentWidget() is self.backup_panel:
                        self.backup_panel.refresh_status()
                    else:
                        self._refresh_outline_panel()
                self._update_panel_buttons()

            anim.valueChanged.connect(_on_right_step)
            anim.finished.connect(_on_right_finish)
            self._active_pane_anim = anim
            anim.start()
            return

        other_pane_index = 1 if pane_index == 0 else 0
        other_w = sizes[other_pane_index]

        # Dynamic handoff: if expanding, immediately hide the adjacent restore button
        if pane_index == 0 and target_w > 0:
            self.note_list.toggle_folders_btn.setVisible(False)
        elif pane_index == 1 and target_w > 0:
            self.editor.expand_notes_btn.setVisible(False)

        anim = QVariantAnimation(self)
        anim.setDuration(220)
        anim.setStartValue(start_w)
        anim.setEndValue(target_w)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_step(val: object) -> None:
            curr_w = int(val)
            backup_w = self.splitter.sizes()[3] if len(self.splitter.sizes()) > 3 else 0
            if pane_index == 0:
                editor_w = max(100, total_w - curr_w - other_w - backup_w)
                self.splitter.setSizes([curr_w, other_w, editor_w, backup_w])
            else:
                editor_w = max(100, total_w - other_w - curr_w - backup_w)
                self.splitter.setSizes([other_w, curr_w, editor_w, backup_w])

        def _on_finish() -> None:
            self._active_pane_anim = None
            backup_w = self.splitter.sizes()[3] if len(self.splitter.sizes()) > 3 else 0
            if pane_index == 0:
                editor_w = max(100, total_w - target_w - other_w - backup_w)
                self.splitter.setSizes([target_w, other_w, editor_w, backup_w])
            else:
                editor_w = max(100, total_w - other_w - target_w - backup_w)
                self.splitter.setSizes([other_w, target_w, editor_w, backup_w])

            self._update_panel_buttons()
            self.config_manager.save()

        anim.valueChanged.connect(_on_step)
        anim.finished.connect(_on_finish)
        self._active_pane_anim = anim
        anim.start()

    def _toggle_sidebar(self) -> None:
        """Toggle left folders/explorer sidebar between collapsed (0px) and expanded with smooth slide."""
        unified = self._is_unified_sidebar()
        if self.config.layout.folders_visible:
            curr_w = self.splitter.sizes()[0]
            if curr_w > 80:
                if unified:
                    self.config.layout.unified_sidebar_width = curr_w
                else:
                    self.config.layout.folders_width = curr_w
            self.config.layout.folders_visible = False
            self._animate_splitter_pane(pane_index=0, target_w=0)
        else:
            restore_w = (
                self.config.layout.unified_sidebar_width
                if unified
                else self.config.layout.folders_width
            )
            if restore_w < 120:
                restore_w = 260 if unified else 190
            self.config.layout.folders_visible = True
            self._animate_splitter_pane(pane_index=0, target_w=restore_w)

    def _toggle_notes_list(self) -> None:
        """Toggle middle notes list (or unified explorer in unified_tree mode) with smooth slide."""
        if self._is_unified_sidebar():
            self._toggle_sidebar()
            return
        if self.config.layout.notes_list_visible:
            # Currently visible -> Collapse (distraction-free editor mode)
            curr_w = self.splitter.sizes()[1]
            if curr_w > 100:
                self.config.layout.notes_list_width = curr_w
            self.config.layout.notes_list_visible = False
            self._animate_splitter_pane(pane_index=1, target_w=0)
        else:
            # Currently collapsed -> Restore
            restore_w = self.config.layout.notes_list_width
            if restore_w < 150:
                restore_w = 280
            self.config.layout.notes_list_visible = True
            self._animate_splitter_pane(pane_index=1, target_w=restore_w)

    def toggle_backup_panel(self) -> None:
        """Toggle right-side Backup & Version History panel with smooth slide animation."""
        sizes = list(self.splitter.sizes())
        if len(sizes) < 4:
            return

        backup_w = sizes[3]
        if backup_w > 20:
            if self.right_sidebar.currentWidget() is not self.backup_panel:
                self.right_sidebar.setCurrentWidget(self.backup_panel)
                self.backup_panel.refresh_status()
            else:
                self._animate_splitter_pane(pane_index=3, target_w=0)
        else:
            self.right_sidebar.setCurrentWidget(self.backup_panel)
            self._animate_splitter_pane(pane_index=3, target_w=320)

    def toggle_outline_panel(self) -> None:
        """Toggle right-side Document Outline panel with smooth slide animation."""
        sizes = list(self.splitter.sizes())
        if len(sizes) < 4:
            return

        right_w = sizes[3]
        if right_w > 20:
            if self.right_sidebar.currentWidget() is not self.outline_panel:
                self.right_sidebar.setCurrentWidget(self.outline_panel)
                self._refresh_outline_panel()
            else:
                self._animate_splitter_pane(pane_index=3, target_w=0)
        else:
            self.right_sidebar.setCurrentWidget(self.outline_panel)
            self._animate_splitter_pane(pane_index=3, target_w=280)

    def _on_editor_note_loaded(self) -> None:
        if hasattr(self, "right_sidebar") and self.splitter.sizes()[3] > 20 and self.right_sidebar.currentWidget() is self.outline_panel:
            self.editor.editor._headings_dirty = True
            self._refresh_outline_panel()

    def _schedule_outline_sync(self) -> None:
        if hasattr(self, "right_sidebar") and self.splitter.sizes()[3] > 20 and self.right_sidebar.currentWidget() is self.outline_panel:
            self._outline_sync_timer.start()

    def _refresh_outline_panel(self) -> None:
        if not hasattr(self, "outline_panel"):
            return
        ed = self.editor.editor
        if getattr(ed, "_headings_dirty", True):
            ed._rebuild_heading_index()
        self.outline_panel.set_headings(ed._cached_headings)
        self._sync_outline_active_heading()

    def _sync_outline_active_heading(self, *_args: object) -> None:
        if not hasattr(self, "outline_panel") or self.right_sidebar.currentWidget() is not self.outline_panel:
            return
        if self.splitter.sizes()[3] <= 20:
            return
        ed = self.editor.editor
        cur_bn = ed.textCursor().blockNumber()
        self.outline_panel.set_active_block(cur_bn)

    def _on_quick_sync(self) -> None:
        """Execute quick cloud sync (Ctrl+Shift+S)."""
        self.backup_panel.trigger_sync()

    def _ask_settings_conflict_resolution(self) -> bool:
        """Prompt user to choose between backed-up remote settings and modified local settings."""
        return ModernConfirmDialog.ask(
            self,
            title="Settings Conflict Detected",
            message=(
                "Your local settings differ from the backed-up settings pulled from GitHub.\n\n"
                "Which settings would you like to keep?"
            ),
            confirm_text="Use Backup Settings",
            cancel_text="Keep Local Settings",
            is_destructive=False,
        )

    def _on_sync_completed(self, success: bool, message: str) -> None:
        """Refresh sidebar folders, note list, and synced customizations/settings after Git sync."""
        if success:
            cust_changed, sett_changed = self.backup_panel.last_sync_vault_changes()
            cust_updated, sett_updated = self.config_manager.resolve_vault_sync(
                customizations_changed=cust_changed,
                settings_changed=sett_changed,
                ask_conflict_fn=self._ask_settings_conflict_resolution,
            )
            if cust_updated:
                self.sidebar.set_folder_colors(self.config.appearance.folder_colors)
                self.sidebar.set_pinned_folders(self.config.general.pinned_folders)
                self.note_list.set_note_colors(self.config.appearance.note_colors)
            if sett_updated:
                self._on_settings_updated()

            self.editor.clear_inactive_note_cache()
            sort_order = self._get_sort_order()
            self.sidebar.set_folders(
                self.storage.get_folders(sort_order=sort_order),
                current_selection=self._current_folder,
                sort_order=sort_order,
            )
            self._update_watcher_paths()
            current_path = str(self._current_note.path) if self._current_note else None
            self._refresh_notes(preserve_path=current_path, emit_selection=False)

    def _on_note_reverted(self, rel_path: str) -> None:
        """Handle note reverted event from backup panel."""
        reverted_file = self.storage.root_dir / rel_path
        self.editor.invalidate_note_cache(reverted_file)
        if self._current_note and self._current_note.path == reverted_file:
            reloaded = Note.from_file(reverted_file)
            if reloaded:
                self.editor.load_note(reloaded)
        self._refresh_notes(preserve_path=str(reverted_file) if reverted_file.exists() else None)

    def _is_note_pinned_path(self, note_path: Path) -> bool:
        """Return True if note_path is currently pinned."""
        key = self._serialize_workspace_path(note_path)
        return key in self.config.general.pinned_notes

    def _is_folder_blocked_by_pins(self, folder_path: Path) -> bool:
        """Return True if folder_path is pinned or contains any pinned notes or subfolders."""
        return folder_contains_pinned_items(
            folder_path,
            self.config.general.pinned_notes,
            self.config.general.pinned_folders,
            self.storage.root_dir,
        )

    def _warn_pinned_move_blocked(self, item_type: str) -> None:
        """Inform the user that pinned items must be unpinned before moving."""
        if item_type == "folder":
            msg = (
                "This folder is pinned or contains pinned items. "
                "Please unpin them first before moving."
            )
        else:
            msg = "This note is pinned. Please unpin it first before moving."
        ModernMessageDialog.show_info(self, "Unpin Required", msg)

    def _sync_clipboard_ui(self) -> None:
        """Sync clipboard Paste availability and cut visual dimming to sidebar and note list."""
        has_clip = self._clipboard_item is not None
        cut_folder: Optional[Path] = None
        cut_note: Optional[Path] = None
        if self._clipboard_item is not None:
            mode, kind, path = self._clipboard_item
            if mode == "cut":
                if kind == "folder":
                    cut_folder = path
                else:
                    cut_note = path
        self.sidebar.set_clipboard_state(has_clip, cut_folder)
        self.note_list.set_clipboard_state(has_clip, cut_note)
        if hasattr(self, "explorer_sidebar"):
            self.explorer_sidebar.set_clipboard_state(has_clip, cut_folder or cut_note)

    def _clear_clipboard(self) -> None:
        """Clear any pending cut/copy clipboard item."""
        self._clipboard_item = None
        self._sync_clipboard_ui()

    def _on_cut_note(self, note: Note) -> None:
        """Place a note onto the workspace clipboard in cut mode (blocking pinned notes)."""
        if self._is_note_pinned_path(note.path):
            self._warn_pinned_move_blocked("note")
            return
        self._clipboard_item = ("cut", "note", note.path)
        self._sync_clipboard_ui()

    def _on_copy_note(self, note: Note) -> None:
        """Place a note onto the workspace clipboard in copy mode."""
        self._clipboard_item = ("copy", "note", note.path)
        self._sync_clipboard_ui()

    def _on_cut_folder(self, folder_path: Path) -> None:
        """Place a folder onto the workspace clipboard in cut mode (blocking pinned folders)."""
        if self._is_folder_blocked_by_pins(folder_path):
            self._warn_pinned_move_blocked("folder")
            return
        self._clipboard_item = ("cut", "folder", folder_path)
        self._sync_clipboard_ui()

    def _on_copy_folder(self, folder_path: Path) -> None:
        """Place a folder onto the workspace clipboard in copy mode."""
        self._clipboard_item = ("copy", "folder", folder_path)
        self._sync_clipboard_ui()

    def _on_paste_into_current_folder(self) -> None:
        """Paste the clipboard item into the currently active folder (or vault root)."""
        self._on_paste_into_folder(self._current_folder)

    def _on_paste_into_folder(self, target_folder: Optional[Path]) -> None:
        """Paste the clipboard item into target_folder (None means vault root)."""
        if self._clipboard_item is None:
            return
        mode, kind, src_path = self._clipboard_item
        if not src_path.exists():
            self._clear_clipboard()
            return
        succeeded = self._execute_item_transfer(
            kind=kind,
            src_path=src_path,
            target_folder=target_folder,
            is_copy=(mode == "copy"),
        )
        if succeeded and mode == "cut":
            self._clear_clipboard()

    def _on_sidebar_item_dropped(
        self,
        kind: str,
        src_path: Path,
        target_folder: Optional[Path],
        is_copy: bool,
    ) -> None:
        """Handle drag-and-drop of a note or folder onto a sidebar folder or root."""
        self._execute_item_transfer(
            kind=kind,
            src_path=src_path,
            target_folder=target_folder,
            is_copy=is_copy,
        )

    def _execute_item_transfer(
        self,
        kind: str,
        src_path: Path,
        target_folder: Optional[Path],
        is_copy: bool,
    ) -> bool:
        """Move or copy a note or folder into target_folder with pin checks, replace modal, and undo."""
        target_dir = target_folder if target_folder is not None else self.storage.root_dir
        if not src_path.exists():
            return False

        if not is_copy:
            if kind == "note" and self._is_note_pinned_path(src_path):
                self._warn_pinned_move_blocked("note")
                return False
            if kind == "folder" and self._is_folder_blocked_by_pins(src_path):
                self._warn_pinned_move_blocked("folder")
                return False

        if kind == "folder" and is_invalid_folder_transfer(src_path, target_dir):
            return False

        candidate = target_dir / src_path.name
        if not is_copy and candidate == src_path:
            return False

        self.flush_pending_save()

        if is_copy:
            if kind == "note":
                dst = self.storage.copy_note(src_path, target_dir)
            else:
                dst = self.storage.copy_folder(src_path, target_dir)
            if dst is None:
                return False
            self._file_undo_stack.push(
                FileOpRecord(kind="copy", item_type=kind, src_path=src_path, dst_path=dst)
            )
            self._refresh_after_workspace_transfer(
                select_note_path=dst if kind == "note" else None
            )
            return True

        # Move flow: prompt VS Code-style replace modal if destination already exists
        replace = False
        if candidate.exists():
            noun = "folder" if kind == "folder" else "file"
            dest_name = target_dir.name if target_dir != self.storage.root_dir else "root"
            confirmed = ModernConfirmDialog.ask(
                self,
                title=f"Replace {noun.title()}",
                message=(
                    f"A {noun} named '{src_path.name}' already exists in '{dest_name}'. "
                    f"Would you like to replace it?"
                ),
                confirm_text="Yes",
                cancel_text="Cancel",
                is_destructive=True,
            )
            if not confirmed:
                return False
            replace = True

        if kind == "note":
            dst, replaced_backup = self.storage.move_note(src_path, target_dir, replace=replace)
        else:
            dst, replaced_backup = self.storage.move_folder(src_path, target_dir, replace=replace)

        if dst is None:
            return False

        self._file_undo_stack.push(
            FileOpRecord(
                kind="move",
                item_type=kind,
                src_path=src_path,
                dst_path=dst,
                replaced_backup_path=replaced_backup,
            )
        )

        # Re-key LRU caches in O(1) and remap active note/folder pointers without blocking disk reads
        if kind == "note":
            self.editor.rename_cached_note(src_path, dst)
            if self._current_note is not None and self._current_note.path == src_path:
                reloaded = Note.from_file(dst)
                if reloaded is not None:
                    self._current_note = reloaded
                    self.editor.update_meta(reloaded)
        else:
            self.editor.rename_cached_folder(src_path, dst)
            if self._current_folder is not None:
                if self._current_folder == src_path:
                    self._current_folder = dst
                elif src_path in self._current_folder.parents:
                    rel = self._current_folder.relative_to(src_path)
                    self._current_folder = dst / rel
            if self._current_note is not None and src_path in self._current_note.path.parents:
                rel_note = self._current_note.path.relative_to(src_path)
                remapped = dst / rel_note
                reloaded = Note.from_file(remapped)
                if reloaded is not None:
                    self._current_note = reloaded
                    self.editor.update_meta(reloaded)

        self._refresh_after_workspace_transfer(
            select_note_path=self._current_note.path if self._current_note else None
        )
        return True

    def _on_undo_file_operation(self) -> None:
        """Undo the most recent workspace file/folder move or copy operation."""
        record = self._file_undo_stack.pop_undo()
        if record is None:
            return

        self.flush_pending_save()
        if not self.storage.undo_file_operation(record):
            return

        if record.item_type == "note":
            if record.kind == "move":
                self.editor.rename_cached_note(record.dst_path, record.src_path)
                if record.replaced_backup_path is not None:
                    self.editor.invalidate_note_cache(record.dst_path)
                if self._current_note is not None and self._current_note.path == record.dst_path:
                    reloaded = Note.from_file(record.src_path)
                    if reloaded is not None:
                        self._current_note = reloaded
                        self.editor.update_meta(reloaded)
            else:
                self.editor.invalidate_note_cache(record.dst_path)
                if self._current_note is not None and self._current_note.path == record.dst_path:
                    self._current_note = None
                    self.editor.load_note(None)
        else:
            if record.kind == "move":
                self.editor.rename_cached_folder(record.dst_path, record.src_path)
                if record.replaced_backup_path is not None:
                    self.editor.invalidate_folder_cache(record.dst_path)
            else:
                self.editor.invalidate_folder_cache(record.dst_path)
            if self._current_folder is not None:
                if self._current_folder == record.dst_path:
                    self._current_folder = record.src_path if record.kind == "move" else None
                elif record.dst_path in self._current_folder.parents:
                    if record.kind == "move":
                        rel = self._current_folder.relative_to(record.dst_path)
                        self._current_folder = record.src_path / rel
                    else:
                        self._current_folder = None
            if self._current_note is not None and record.dst_path in self._current_note.path.parents:
                if record.kind == "move":
                    rel_note = self._current_note.path.relative_to(record.dst_path)
                    remapped = record.src_path / rel_note
                    reloaded = Note.from_file(remapped)
                    if reloaded is not None:
                        self._current_note = reloaded
                        self.editor.update_meta(reloaded)
                else:
                    self._current_note = None
                    self.editor.load_note(None)

        self._refresh_after_workspace_transfer(
            select_note_path=self._current_note.path if self._current_note else None
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """Accept global OS drag-and-drop of Markdown files anywhere on the main window."""
        if should_accept_external_file_drag(event.mimeData(), allow_images=False):
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        """Keep accepting external OS Markdown drops while dragging across the main window."""
        if should_accept_external_file_drag(event.mimeData(), allow_images=False):
            event.acceptProposedAction()
            return
        super().dragMoveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        """Import and open Markdown files dropped onto the main window."""
        local_paths = extract_local_paths_from_mime(event.mimeData())
        if local_paths:
            md_files, _ = classify_dropped_local_paths(local_paths)
            if md_files:
                event.acceptProposedAction()
                self._on_external_files_dropped(md_files)
                return
        super().dropEvent(event)

    def _on_external_files_dropped(
        self,
        file_paths: List[Path],
        target_folder: Optional[Path] = None,
    ) -> None:
        """Import external Markdown files into target_folder (or active folder) and open the last one."""
        if not file_paths:
            return

        self.flush_pending_save()
        dest_dir = (
            target_folder
            if target_folder is not None
            else (self._current_folder if self._current_folder is not None else self.storage.root_dir)
        )
        root_resolved = self.storage.root_dir.resolve()
        opened_path: Optional[Path] = None

        for src_path in file_paths:
            is_valid, _, _ = validate_markdown_file(src_path)
            if not is_valid:
                continue

            # If file is already inside the vault, just open it without duplicating
            try:
                src_resolved = src_path.resolve()
                is_in_vault = src_resolved == root_resolved or root_resolved in src_resolved.parents
            except OSError:
                is_in_vault = False

            if is_in_vault:
                opened_path = src_path
                continue

            # Import external file as a .md note into dest_dir with collision-safe naming
            dest_dir.mkdir(parents=True, exist_ok=True)
            target_name = f"{src_path.stem}.md" if src_path.suffix.lower() != ".md" else src_path.name
            dst_path = resolve_copy_target_path(dest_dir, target_name, is_dir=False)
            try:
                content = src_path.read_text(encoding="utf-8", errors="replace")
                self.storage.save_note_content(dst_path, content)
                opened_path = dst_path
            except (PermissionError, OSError):
                continue

        if opened_path is None:
            return

        if target_folder is not None:
            self._current_folder = target_folder
        self._refresh_after_workspace_transfer(select_note_path=opened_path)
        note_obj = Note.from_file(opened_path)
        if note_obj is not None:
            self._current_note = note_obj
            self.editor.load_note(note_obj)
            self._reveal_active_note_parents(note_obj)

    def _on_editor_image_pasted(self) -> None:
        """Refresh Git status and schedule auto-backup after pasting an image into the vault."""
        self.backup_panel.refresh_status()
        self.backup_panel.schedule_auto_backup()

    def _refresh_after_workspace_transfer(
        self, select_note_path: Optional[Path] = None
    ) -> None:
        """Reload folders, watcher paths, note cards, and backup status after a file op."""
        sort_order = self._get_sort_order()
        self.sidebar.set_folders(
            self.storage.get_folders(sort_order=sort_order),
            current_selection=self._current_folder,
            sort_order=sort_order,
        )
        if self._is_unified_sidebar():
            self._sync_explorer_sidebar()
        self._update_watcher_paths()
        preserve = str(select_note_path) if select_note_path and select_note_path.exists() else None
        self._refresh_notes(preserve_path=preserve, emit_selection=False)
        self.backup_panel.refresh_status()
        self.backup_panel.schedule_auto_backup()

    def flush_pending_save(self) -> None:
        """Flush any unsaved debounced editor changes and wait for background disk writes."""
        self.editor.flush_pending_save()
        self._save_queue.wait_for_done()
        self.editor.sync_active_cache_stat()

    def closeEvent(self, event: QCloseEvent) -> None:
        """Ensure any pending note edits, session state, and window geometry are persisted before exit."""
        app_inst = QApplication.instance()
        if app_inst is not None:
            app_inst.removeEventFilter(self)
        self._clear_pending_chord()
        self.flush_pending_save()
        self.editor.cleanup_removed_images()
        self._capture_session_state(persist=False)
        if not self.isMaximized():
            self.config.window.width = self.width()
            self.config.window.height = self.height()
            self.config.window.maximized = False
        else:
            self.config.window.maximized = True
        self.config_manager.save()
        super().closeEvent(event)
