"""Unified VS Code-style Explorer sidebar displaying folders and notes in one hierarchy."""

from __future__ import annotations

import json
from html import escape as html_escape
from pathlib import Path
from typing import Dict, List, Optional, Set

from PyQt6.QtCore import QEvent, QMimeData, QModelIndex, QObject, QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDrag,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
)
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.note import Note
from ui.context_menu import ModernContextMenu
from ui.dialogs import ModernColorDialog, ModernInputDialog
from ui.theme import get_active_palette
from utils.icons import (
    PRESET_COLORS,
    create_collapse_all_icon,
    create_color_circle_icon,
    create_copy_icon,
    create_cut_icon,
    create_edit_icon,
    create_file_plus_icon,
    create_folder_icon,
    create_folder_plus_icon,
    create_markdown_icon,
    create_open_folder_icon,
    create_paste_icon,
    create_pin_icon,
    create_plus_icon,
    create_sidebar_toggle_icon,
    create_sync_icon,
    create_trash_icon,
)
from utils.file_validator import MAX_FOLDER_NAME_LENGTH, validate_folder_name
from utils.paths import (
    classify_dropped_local_paths,
    extract_local_paths_from_mime,
    should_accept_external_file_drag,
)
from utils.sorting import DEFAULT_SORT_ORDER, normalize_sort_order, sort_folders, sort_notes

MIME_WORKSPACE_ITEM = "application/x-markup-notes-item"

ROLE_KIND = Qt.ItemDataRole.UserRole
ROLE_PATH = Qt.ItemDataRole.UserRole + 1
ROLE_NOTE = Qt.ItemDataRole.UserRole + 2


class _ExplorerTreeWidget(QTreeWidget):
    """QTreeWidget supporting unified drag-and-drop for folders, notes, and external files."""

    def __init__(self, explorer: "ExplorerSidebar") -> None:
        super().__init__(parent=explorer)
        self._explorer = explorer
        self._drop_target_item: Optional[QTreeWidgetItem] = None
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def _last_visible_item(self) -> Optional[QTreeWidgetItem]:
        """Return the bottom-most visible QTreeWidgetItem in the tree."""
        count = self.topLevelItemCount()
        for idx in range(count - 1, -1, -1):
            item = self.topLevelItem(idx)
            if item is None or item.isHidden():
                continue
            cur = item
            while cur.isExpanded() and cur.childCount() > 0:
                last_visible_child = None
                for c_idx in range(cur.childCount() - 1, -1, -1):
                    child = cur.child(c_idx)
                    if child is not None and not child.isHidden():
                        last_visible_child = child
                        break
                if last_visible_child is None:
                    break
                cur = last_visible_child
            return cur
        return None

    def updateGeometries(self) -> None:
        """Allow scrolling the last explorer item up to the vertical middle of the sidebar."""
        super().updateGeometries()
        vp_h = self.viewport().height()
        if vp_h <= 0:
            return
        overscroll = vp_h // 2
        vsb = self.verticalScrollBar()
        if vsb is None:
            return
        if vsb.maximum() > 0:
            vsb.setMaximum(vsb.maximum() + overscroll)
            return
        last_item = self._last_visible_item()
        if last_item is None:
            return
        last_rect = self.visualItemRect(last_item)
        if not last_rect.isValid():
            return
        content_bottom = last_rect.bottom() + 1 + vsb.value()
        target_max = max(0, content_bottom - (vp_h - overscroll))
        if target_max > 0:
            vsb.setPageStep(vp_h)
            vsb.setRange(0, target_max)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        item = self.itemAt(event.position().toPoint())
        if item is None:
            self._explorer.clear_selection()
            event.accept()
            return
        if (
            event.button() == Qt.MouseButton.RightButton
            and len(self.selectedItems()) > 1
            and item.isSelected()
        ):
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F2:
            self._explorer._trigger_rename_selected()
            event.accept()
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.selectedItems():
            self._explorer._trigger_delete_selected()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape:
            self._explorer.clear_selection()
            event.accept()
            return
        super().keyPressEvent(event)

    def startDrag(self, supportedActions: Qt.DropAction) -> None:
        item = self.currentItem()
        if item is None:
            return
        kind = item.data(0, ROLE_KIND)
        path: Optional[Path] = item.data(0, ROLE_PATH)
        if kind not in ("folder", "note") or path is None:
            return

        mime = QMimeData()
        payload = json.dumps({"kind": kind, "path": str(path)}).encode("utf-8")
        mime.setData(MIME_WORKSPACE_ITEM, payload)

        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(
            Qt.DropAction.MoveAction | Qt.DropAction.CopyAction,
            Qt.DropAction.MoveAction,
        )

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasFormat(MIME_WORKSPACE_ITEM):
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                event.setDropAction(Qt.DropAction.CopyAction)
            else:
                event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        if should_accept_external_file_drag(event.mimeData(), allow_images=False):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        accepted = False
        if event.mimeData().hasFormat(MIME_WORKSPACE_ITEM):
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                event.setDropAction(Qt.DropAction.CopyAction)
            else:
                event.setDropAction(Qt.DropAction.MoveAction)
            accepted = True
        elif should_accept_external_file_drag(event.mimeData(), allow_images=False):
            event.setDropAction(Qt.DropAction.CopyAction)
            accepted = True

        if not accepted:
            event.ignore()
            return

        hovered = self.itemAt(event.position().toPoint())
        target_folder_item = self._resolve_drop_folder_item(hovered)
        if target_folder_item is not self._drop_target_item:
            self._drop_target_item = target_folder_item
            self.viewport().update()
        event.accept()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        if self._drop_target_item is not None:
            self._drop_target_item = None
            self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._drop_target_item = None
        self.viewport().update()

        hovered = self.itemAt(event.position().toPoint())
        target_folder = self._resolve_drop_folder_path(hovered)

        if event.mimeData().hasFormat(MIME_WORKSPACE_ITEM):
            try:
                raw = bytes(event.mimeData().data(MIME_WORKSPACE_ITEM)).decode("utf-8")
                payload = json.loads(raw)
                kind = str(payload.get("kind", ""))
                src_path = Path(str(payload.get("path", "")))
            except (ValueError, TypeError, OSError):
                event.ignore()
                return

            if kind not in ("note", "folder") or not str(src_path):
                event.ignore()
                return

            is_copy = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier) or (
                event.dropAction() == Qt.DropAction.CopyAction
            )
            event.acceptProposedAction()
            self._explorer.item_drop_requested.emit(kind, src_path, target_folder, is_copy)
            return

        local_paths = extract_local_paths_from_mime(event.mimeData())
        if local_paths:
            md_files, _ = classify_dropped_local_paths(local_paths)
            if md_files:
                event.acceptProposedAction()
                self._explorer.external_files_dropped.emit(md_files, target_folder)
                return

        event.ignore()

    @staticmethod
    def _resolve_drop_folder_item(item: Optional[QTreeWidgetItem]) -> Optional[QTreeWidgetItem]:
        if item is None:
            return None
        if item.data(0, ROLE_KIND) == "folder":
            return item
        return item.parent()

    def _resolve_drop_folder_path(self, item: Optional[QTreeWidgetItem]) -> Optional[Path]:
        if item is None:
            return None
        kind = item.data(0, ROLE_KIND)
        path: Optional[Path] = item.data(0, ROLE_PATH)
        if kind == "folder":
            return path
        if kind == "note" and path is not None:
            parent_item = item.parent()
            if parent_item is not None and parent_item.data(0, ROLE_KIND) == "folder":
                return parent_item.data(0, ROLE_PATH)
            return None
        return None


class _ExplorerTreeDelegate(QStyledItemDelegate):
    """Item delegate rendering pin badges, cut dimming, and drop-target highlights."""

    def __init__(self, explorer: "ExplorerSidebar") -> None:
        super().__init__(explorer)
        self._explorer = explorer

    def paint(
        self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex
    ) -> None:
        kind = index.data(ROLE_KIND)
        path: Optional[Path] = index.data(ROLE_PATH)
        is_cut = path is not None and self._explorer._cut_path == path
        is_drop_target = (
            self._explorer.tree_widget._drop_target_item is not None
            and self._explorer.tree_widget.indexFromItem(
                self._explorer.tree_widget._drop_target_item
            )
            == index
        )

        if is_cut:
            painter.save()
            painter.setOpacity(0.5)
        super().paint(painter, option, index)
        if is_cut:
            painter.restore()

        if is_drop_target:
            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            accent_c = QColor(get_active_palette().accent)
            painter.setPen(QPen(accent_c, 1.5))
            soft_fill = QColor(accent_c)
            soft_fill.setAlpha(36)
            painter.setBrush(soft_fill)
            painter.drawRoundedRect(option.rect.adjusted(2, 1, -2, -1), 5, 5)
            painter.restore()

        if path is not None:
            pinned = (
                self._explorer.is_folder_pinned(path)
                if kind == "folder"
                else self._explorer.is_note_pinned(path)
            )
            if pinned:
                icon_sz = max(11, int(round(12 * self._explorer.ui_scale)))
                x = option.rect.right() - icon_sz - 8
                y = option.rect.top() + (option.rect.height() - icon_sz) // 2
                pin_icon = create_pin_icon(pinned=True, color="#ff9f0a", size=icon_sz)
                pin_icon.paint(painter, QRect(x, y, icon_sz, icon_sz))


class ExplorerSidebar(QWidget):
    """Unified VS Code-style left sidebar showing folders and markdown notes in one tree."""

    # Note signals
    note_selected = pyqtSignal(object)  # Note
    create_note_in_folder_requested = pyqtSignal(object)  # Optional[Path]
    rename_note_requested = pyqtSignal(object)  # Note
    delete_note_requested = pyqtSignal(object)  # Note
    note_color_changed = pyqtSignal(object, object)  # (Note, hex_or_None)
    pin_note_requested = pyqtSignal(object)  # Note
    cut_note_requested = pyqtSignal(object)  # Note
    copy_note_requested = pyqtSignal(object)  # Note

    # Folder signals
    folder_context_selected = pyqtSignal(object)  # Optional[Path]
    create_folder_requested = pyqtSignal(str, object)  # (name, parent_or_None)
    rename_folder_requested = pyqtSignal(object)  # Path
    delete_folder_requested = pyqtSignal(object)  # Path
    folder_color_changed = pyqtSignal(str, object)  # (folder_name, hex_or_None)
    folder_expansion_changed = pyqtSignal()
    pin_folder_requested = pyqtSignal(object)  # Path
    cut_folder_requested = pyqtSignal(object)  # Path
    copy_folder_requested = pyqtSignal(object)  # Path

    # Shared / workspace signals
    delete_items_batch_requested = pyqtSignal(list, list)  # (List[Path] folders, List[Note] notes)
    collapse_requested = pyqtSignal()
    reload_workspace_requested = pyqtSignal()
    item_drop_requested = pyqtSignal(str, object, object, bool)  # (kind, src, target_folder, is_copy)
    paste_into_folder_requested = pyqtSignal(object)  # Optional[Path]
    undo_file_op_requested = pyqtSignal()
    cancel_clipboard_requested = pyqtSignal()
    external_files_dropped = pyqtSignal(list, object)  # (List[Path], Optional[Path])

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.ui_scale: float = 1.0
        self._root_dir: Optional[Path] = None
        self._folders: List[Path] = []
        self._notes: List[Note] = []
        self._collapsed_keys: Set[str] = set()
        self._pinned_folder_keys: List[str] = []
        self._pinned_note_keys: List[str] = []
        self._sort_order: str = DEFAULT_SORT_ORDER
        self._folder_colors: Dict[str, str] = {}
        self._note_colors: Dict[str, str] = {}
        self._has_clipboard: bool = False
        self._cut_path: Optional[Path] = None
        self._active_note_path: Optional[str] = None
        self._active_folder_target: Optional[Path] = None
        self._suppress_expansion_signal: bool = False
        self._last_tree_signature: Optional[tuple] = None
        self._init_ui()

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 8, 4, 8)
        layout.setSpacing(6)

        header = QWidget(parent=self)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(10, 4, 6, 4)
        header_layout.setSpacing(2)

        title_label = QLabel("Explorer", parent=header)
        title_label.setStyleSheet(
            "font-weight: 600; color: #888888; font-size: 11px; text-transform: uppercase; letter-spacing: 0.5px;"
        )
        header_layout.addWidget(title_label)
        header_layout.addStretch()

        self.add_note_btn = QPushButton(parent=header)
        self.add_note_btn.setObjectName("IconButton")
        self.add_note_btn.setIcon(create_file_plus_icon("#8e8e93", size=15))
        self.add_note_btn.setToolTip("New Note (Ctrl+N)")
        self.add_note_btn.setFixedSize(26, 26)
        self.add_note_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_note_btn.clicked.connect(self._on_add_note_clicked)
        header_layout.addWidget(self.add_note_btn)

        self.add_folder_btn = QPushButton(parent=header)
        self.add_folder_btn.setObjectName("IconButton")
        self.add_folder_btn.setIcon(create_folder_plus_icon("#8e8e93", size=15))
        self.add_folder_btn.setToolTip("New Folder (Ctrl+Shift+N)")
        self.add_folder_btn.setFixedSize(26, 26)
        self.add_folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_folder_btn.clicked.connect(lambda: self._on_add_folder_clicked(force_root=False))
        header_layout.addWidget(self.add_folder_btn)

        self.collapse_all_btn = QPushButton(parent=header)
        self.collapse_all_btn.setObjectName("IconButton")
        self.collapse_all_btn.setIcon(create_collapse_all_icon(collapsed=False, color="#8e8e93", size=15))
        self.collapse_all_btn.setToolTip("Collapse All Folders (Ctrl+Left)")
        self.collapse_all_btn.setFixedSize(26, 26)
        self.collapse_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_all_btn.clicked.connect(self.toggle_collapse_all_folders)
        header_layout.addWidget(self.collapse_all_btn)

        self.reload_btn = QPushButton(parent=header)
        self.reload_btn.setObjectName("IconButton")
        self.reload_btn.setIcon(create_sync_icon(color="#8e8e93", size=14, stroke_width=1.6))
        self.reload_btn.setToolTip("Reload Workspace from Disk (Ctrl+R / F5)")
        self.reload_btn.setFixedSize(26, 26)
        self.reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reload_btn.clicked.connect(self.reload_workspace_requested.emit)
        header_layout.addWidget(self.reload_btn)

        self.collapse_btn = QPushButton(parent=header)
        self.collapse_btn.setObjectName("IconButton")
        self.collapse_btn.setIcon(create_sidebar_toggle_icon("#8e8e93", size=15))
        self.collapse_btn.setToolTip("Collapse Explorer (Ctrl+\\)")
        self.collapse_btn.setFixedSize(26, 26)
        self.collapse_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_btn.clicked.connect(self.collapse_requested.emit)
        header_layout.addWidget(self.collapse_btn)

        layout.addWidget(header)

        # Compact inline filter bar
        filter_row = QWidget(parent=self)
        filter_layout = QHBoxLayout(filter_row)
        filter_layout.setContentsMargins(6, 0, 6, 2)
        filter_layout.setSpacing(0)

        self.filter_input = QLineEdit(parent=filter_row)
        self.filter_input.setObjectName("SearchBar")
        self.filter_input.setPlaceholderText("Filter files...")
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.setFixedHeight(26)
        self.filter_input.textChanged.connect(self._on_filter_changed)
        filter_layout.addWidget(self.filter_input)
        layout.addWidget(filter_row)

        self.tree_widget = _ExplorerTreeWidget(self)
        self.tree_widget.setObjectName("SidebarTree")
        self.tree_widget.setHeaderHidden(True)
        self.tree_widget.setIndentation(16)
        self.tree_widget.setIconSize(QSize(16, 16))
        self.tree_widget.setAnimated(True)
        self.tree_widget.setRootIsDecorated(True)
        self.tree_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree_widget.setItemDelegate(_ExplorerTreeDelegate(self))
        self.tree_widget.itemClicked.connect(self._on_item_clicked)
        self.tree_widget.itemExpanded.connect(self._on_item_expanded)
        self.tree_widget.itemCollapsed.connect(self._on_item_collapsed)
        self.tree_widget.customContextMenuRequested.connect(self._show_context_menu)
        self.tree_widget.viewport().installEventFilter(self)

        layout.addWidget(self.tree_widget, stretch=1)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched == self.tree_widget.viewport():
            if event.type() == QEvent.Type.MouseMove:
                item = self.tree_widget.itemAt(event.pos())
                target_cursor = (
                    Qt.CursorShape.PointingHandCursor
                    if item is not None
                    else Qt.CursorShape.ArrowCursor
                )
                if self.tree_widget.viewport().cursor().shape() != target_cursor:
                    self.tree_widget.viewport().setCursor(target_cursor)
            elif event.type() == QEvent.Type.Leave:
                self.tree_widget.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        return super().eventFilter(watched, event)

    # ── State & Configuration Setters ──────────────────────────────────────

    def set_root_dir(self, root_dir: Optional[Path]) -> None:
        self._root_dir = root_dir

    def set_ui_scale(self, scale: float) -> None:
        self.ui_scale = scale
        icon_dim = max(14, int(round(16 * scale)))
        self.tree_widget.setIconSize(QSize(icon_dim, icon_dim))
        self.tree_widget.setIndentation(max(12, int(round(16 * scale))))
        self.tree_widget.doItemsLayout()
        self.tree_widget.viewport().update()

    def set_clipboard_state(self, has_clipboard: bool, cut_path: Optional[Path] = None) -> None:
        self._has_clipboard = bool(has_clipboard)
        self._cut_path = cut_path
        self.tree_widget.viewport().update()

    def set_folder_colors(self, colors: Dict[str, str]) -> None:
        new_colors = dict(colors)
        if new_colors != self._folder_colors:
            self._folder_colors = new_colors
            self._rebuild_tree()

    def set_note_colors(self, colors: Dict[str, str]) -> None:
        new_colors = dict(colors)
        if new_colors != self._note_colors:
            self._note_colors = new_colors
            self._rebuild_tree()

    def set_pinned_folders(self, pinned_keys: List[str]) -> None:
        normalized = list(pinned_keys)
        if normalized != self._pinned_folder_keys:
            self._pinned_folder_keys = normalized
            self._rebuild_tree()

    def set_pinned_notes(self, pinned_keys: List[str]) -> None:
        normalized = list(pinned_keys)
        if normalized != self._pinned_note_keys:
            self._pinned_note_keys = normalized
            self._rebuild_tree()

    def set_collapsed_folders(self, collapsed_keys: List[str]) -> None:
        self._collapsed_keys = set(collapsed_keys)

    def get_collapsed_folders(self) -> List[str]:
        return sorted(self._collapsed_keys)

    def set_sort_order(self, sort_order: str) -> None:
        normalized = normalize_sort_order(sort_order)
        if normalized != self._sort_order:
            self._sort_order = normalized
            self._rebuild_tree()

    def _compute_tree_signature(
        self,
        *,
        root_dir: Optional[Path],
        pinned_folders: List[str],
        pinned_notes: List[str],
        folder_colors: Dict[str, str],
        note_colors: Dict[str, str],
        folders: List[Path],
        notes: List[Note],
        sort_order: str,
    ) -> tuple:
        return (
            str(root_dir) if root_dir is not None else "",
            normalize_sort_order(sort_order),
            tuple(pinned_folders),
            tuple(pinned_notes),
            tuple(sorted(folder_colors.items())),
            tuple(sorted(note_colors.items())),
            tuple(str(f) for f in folders),
            tuple((str(n.path), n.title or n.path.stem) for n in notes),
        )

    def refresh_theme_icons(self) -> None:
        """Update folder and note icons in-place for the active theme without rebuilding the tree."""
        pal = get_active_palette()
        folder_default_color = "#7c828d" if pal.name == "light" else "#8e8e93"
        note_default_color = "#5b6270" if pal.name == "light" else "#9a9aa6"
        stack: List[QTreeWidgetItem] = [
            self.tree_widget.topLevelItem(i)
            for i in range(self.tree_widget.topLevelItemCount())
        ]
        while stack:
            item = stack.pop()
            kind = item.data(0, ROLE_KIND)
            path: Optional[Path] = item.data(0, ROLE_PATH)
            if kind == "folder" and path is not None:
                color = self._folder_colors.get(path.name, folder_default_color)
                item.setIcon(
                    0,
                    create_open_folder_icon(color=color, size=16)
                    if item.isExpanded()
                    else create_folder_icon(color=color, size=16),
                )
            elif kind == "note" and path is not None:
                ncolor = self._note_colors.get(str(path), note_default_color)
                item.setIcon(0, create_markdown_icon(color=ncolor, size=15))
            for i in range(item.childCount()):
                stack.append(item.child(i))
        self.tree_widget.viewport().update()

    def set_data(
        self,
        folders: List[Path],
        notes: List[Note],
        sort_order: Optional[str] = None,
    ) -> None:
        """Populate the explorer tree with all folders and notes."""
        eff_sort = normalize_sort_order(sort_order) if sort_order is not None else self._sort_order
        sig = self._compute_tree_signature(
            root_dir=self._root_dir,
            pinned_folders=self._pinned_folder_keys,
            pinned_notes=self._pinned_note_keys,
            folder_colors=self._folder_colors,
            note_colors=self._note_colors,
            folders=folders,
            notes=notes,
            sort_order=eff_sort,
        )
        self._folders = list(folders)
        self._notes = list(notes)
        self._sort_order = eff_sort
        if sig == self._last_tree_signature:
            return
        self._last_tree_signature = sig
        self._rebuild_tree()

    def set_workspace_state(
        self,
        *,
        root_dir: Optional[Path],
        collapsed_folders: List[str],
        pinned_folders: List[str],
        pinned_notes: List[str],
        folder_colors: Dict[str, str],
        note_colors: Dict[str, str],
        folders: List[Path],
        notes: List[Note],
        sort_order: str,
    ) -> None:
        """Apply all workspace metadata and tree items, skipping rebuild when structure is unchanged."""
        norm_sort = normalize_sort_order(sort_order)
        sig = self._compute_tree_signature(
            root_dir=root_dir,
            pinned_folders=pinned_folders,
            pinned_notes=pinned_notes,
            folder_colors=folder_colors,
            note_colors=note_colors,
            folders=folders,
            notes=notes,
            sort_order=norm_sort,
        )
        if sig == self._last_tree_signature:
            self._notes = list(notes)
            return
        self._last_tree_signature = sig
        self._root_dir = root_dir
        self._collapsed_keys = set(collapsed_folders)
        self._pinned_folder_keys = list(pinned_folders)
        self._pinned_note_keys = list(pinned_notes)
        self._folder_colors = dict(folder_colors)
        self._note_colors = dict(note_colors)
        self._folders = list(folders)
        self._notes = list(notes)
        self._sort_order = norm_sort
        self._rebuild_tree()

    def select_note_by_path(self, path_str: Optional[str], emit_signal: bool = False) -> None:
        """Highlight the given note path in the tree and expand its ancestor folders."""
        self._active_note_path = path_str
        if not path_str:
            self.tree_widget.clearSelection()
            return

        target_item = self._find_item("note", Path(path_str))
        if target_item is None:
            return

        # Expand ancestors so the active note is visible
        parent = target_item.parent()
        while parent is not None:
            if not parent.isExpanded():
                parent.setExpanded(True)
            parent = parent.parent()

        self.tree_widget.blockSignals(True)
        self.tree_widget.setCurrentItem(target_item)
        target_item.setSelected(True)
        self.tree_widget.blockSignals(False)
        self.tree_widget.scrollToItem(target_item, QAbstractItemView.ScrollHint.EnsureVisible)
        if emit_signal:
            note = target_item.data(0, ROLE_NOTE)
            if isinstance(note, Note):
                self.note_selected.emit(note)

    def update_note_card(self, path_str: str, note: Optional[Note]) -> None:
        """Update a note item's title and stored Note object in-place."""
        if note is None:
            return
        for idx, existing in enumerate(self._notes):
            if str(existing.path) == path_str:
                self._notes[idx] = note
                break
        item = self._find_item("note", Path(path_str))
        if item is not None:
            item.setText(0, note.title or note.path.stem)
            item.setData(0, ROLE_NOTE, note)
            item.setToolTip(0, note.title or note.path.stem)

    def reveal_folder(self, folder: Path) -> None:
        """Expand ancestor folders so the given folder is visible."""
        item = self._find_item("folder", folder)
        if item is None:
            return
        cur = item
        while cur is not None:
            cur.setExpanded(True)
            cur = cur.parent()

    def select_folder(self, folder: Path) -> None:
        """Select and focus `folder` in the explorer tree (expanding ancestors if nested)."""
        item = self._find_item("folder", folder)
        if item is None:
            return
        parent = item.parent()
        while parent is not None:
            if not parent.isExpanded():
                parent.setExpanded(True)
            parent = parent.parent()
        self._active_folder_target = folder
        self.tree_widget.blockSignals(True)
        self.tree_widget.clearSelection()
        self.tree_widget.setCurrentItem(item)
        item.setSelected(True)
        self.tree_widget.blockSignals(False)
        self.tree_widget.scrollToItem(item, QAbstractItemView.ScrollHint.EnsureVisible)
        self.tree_widget.setFocus()

    def expand_folder(self, folder: Path) -> None:
        key = self._folder_key(folder)
        self._collapsed_keys.discard(key)
        item = self._find_item("folder", folder)
        if item is not None:
            item.setExpanded(True)

    def is_folder_pinned(self, folder: Path) -> bool:
        return self._folder_key(folder) in self._pinned_folder_keys

    def is_note_pinned(self, note_path: Path) -> bool:
        return self._note_key(note_path) in self._pinned_note_keys

    def toggle_collapse_all_folders(self) -> None:
        """Collapse all expanded folders, or expand all if all are collapsed."""
        folder_items = self._collect_all_folder_items()
        if not folder_items:
            return
        any_expanded = any(it.isExpanded() for it in folder_items)
        self._suppress_expansion_signal = True
        try:
            for it in folder_items:
                folder: Optional[Path] = it.data(0, ROLE_PATH)
                if folder is None:
                    continue
                key = self._folder_key(folder)
                if any_expanded:
                    it.setExpanded(False)
                    self._collapsed_keys.add(key)
                else:
                    it.setExpanded(True)
                    self._collapsed_keys.discard(key)
        finally:
            self._suppress_expansion_signal = False
        self._update_collapse_all_button_icon()
        self.folder_expansion_changed.emit()

    # ── Internal Tree Building ─────────────────────────────────────────────

    def _folder_key(self, folder: Path) -> str:
        if self._root_dir is not None:
            try:
                return folder.relative_to(self._root_dir).as_posix()
            except ValueError:
                pass
        return str(folder)

    def _note_key(self, note_path: Path) -> str:
        if self._root_dir is not None:
            try:
                return note_path.relative_to(self._root_dir).as_posix()
            except ValueError:
                pass
        return str(note_path)

    def _on_filter_changed(self, _text: str) -> None:
        self._rebuild_tree()

    def _rebuild_tree(self) -> None:
        query = self.filter_input.text().strip().lower() if hasattr(self, "filter_input") else ""
        pal = get_active_palette()
        folder_default_color = "#7c828d" if pal.name == "light" else "#8e8e93"
        note_default_color = "#5b6270" if pal.name == "light" else "#9a9aa6"
        saved_scroll = self.tree_widget.verticalScrollBar().value()

        self._suppress_expansion_signal = True
        self.tree_widget.blockSignals(True)
        self.tree_widget.clear()

        try:
            folder_children: Dict[Optional[Path], List[Path]] = {}
            folder_set = set(self._folders)
            for f in self._folders:
                parent = f.parent if f.parent in folder_set else None
                folder_children.setdefault(parent, []).append(f)

            notes_by_folder: Dict[Optional[Path], List[Note]] = {}
            for n in self._notes:
                parent = n.path.parent if n.path.parent in folder_set else None
                if query:
                    title_match = query in (n.title or "").lower()
                    name_match = query in n.path.stem.lower()
                    if not (title_match or name_match):
                        continue
                notes_by_folder.setdefault(parent, []).append(n)

            def has_matching_descendants(folder: Path) -> bool:
                if not query:
                    return True
                if query in folder.name.lower():
                    return True
                if notes_by_folder.get(folder):
                    return True
                return any(has_matching_descendants(sub) for sub in folder_children.get(folder, []))

            def populate_level(parent_folder: Optional[Path], parent_item: Optional[QTreeWidgetItem]) -> None:
                subfolders = sort_folders(
                    folder_children.get(parent_folder, []),
                    sort_order=self._sort_order,
                    pinned_keys=self._pinned_folder_keys,
                    root_dir=self._root_dir,
                )
                for folder in subfolders:
                    if not has_matching_descendants(folder):
                        continue
                    key = self._folder_key(folder)
                    is_expanded = True if query else (key not in self._collapsed_keys)
                    color = self._folder_colors.get(folder.name, folder_default_color)
                    icon = (
                        create_open_folder_icon(color=color, size=16)
                        if is_expanded
                        else create_folder_icon(color=color, size=16)
                    )
                    item = QTreeWidgetItem([folder.name])
                    item.setIcon(0, icon)
                    item.setData(0, ROLE_KIND, "folder")
                    item.setData(0, ROLE_PATH, folder)
                    item.setToolTip(0, folder.name)
                    if parent_item is None:
                        self.tree_widget.addTopLevelItem(item)
                    else:
                        parent_item.addChild(item)
                    populate_level(folder, item)
                    item.setExpanded(is_expanded)

                level_notes = sort_notes(
                    notes_by_folder.get(parent_folder, []),
                    sort_order=self._sort_order,
                    pinned_keys=self._pinned_note_keys,
                    root_dir=self._root_dir,
                )
                for note in level_notes:
                    ncolor = self._note_colors.get(str(note.path), note_default_color)
                    display_title = note.title or note.path.stem
                    nitem = QTreeWidgetItem([display_title])
                    nitem.setIcon(0, create_markdown_icon(color=ncolor, size=15))
                    nitem.setData(0, ROLE_KIND, "note")
                    nitem.setData(0, ROLE_PATH, note.path)
                    nitem.setData(0, ROLE_NOTE, note)
                    nitem.setToolTip(0, display_title)
                    if parent_item is None:
                        self.tree_widget.addTopLevelItem(nitem)
                    else:
                        parent_item.addChild(nitem)
                    if self._active_note_path and str(note.path) == self._active_note_path:
                        self.tree_widget.setCurrentItem(nitem)
                        nitem.setSelected(True)

            populate_level(None, None)
        finally:
            self.tree_widget.blockSignals(False)
            self._suppress_expansion_signal = False
            self.tree_widget.verticalScrollBar().setValue(saved_scroll)
            self._update_collapse_all_button_icon()

    def _find_item(self, kind: str, target_path: Path) -> Optional[QTreeWidgetItem]:
        stack: List[QTreeWidgetItem] = [
            self.tree_widget.topLevelItem(i)
            for i in range(self.tree_widget.topLevelItemCount())
        ]
        while stack:
            item = stack.pop()
            if item.data(0, ROLE_KIND) == kind and item.data(0, ROLE_PATH) == target_path:
                return item
            for i in range(item.childCount()):
                stack.append(item.child(i))
        return None

    def _collect_all_folder_items(self) -> List[QTreeWidgetItem]:
        result: List[QTreeWidgetItem] = []
        stack: List[QTreeWidgetItem] = [
            self.tree_widget.topLevelItem(i)
            for i in range(self.tree_widget.topLevelItemCount())
        ]
        while stack:
            item = stack.pop()
            if item.data(0, ROLE_KIND) == "folder":
                result.append(item)
                for i in range(item.childCount()):
                    stack.append(item.child(i))
        return result

    def _update_collapse_all_button_icon(self) -> None:
        folder_items = self._collect_all_folder_items()
        all_collapsed = bool(folder_items) and all(not it.isExpanded() for it in folder_items)
        self.collapse_all_btn.setIcon(
            create_collapse_all_icon(collapsed=all_collapsed, color="#8e8e93", size=15)
        )
        self.collapse_all_btn.setToolTip(
            "Expand All Folders (Ctrl+Left)"
            if all_collapsed
            else "Collapse All Folders (Ctrl+Left)"
        )

    # ── Event Handlers ─────────────────────────────────────────────────────

    def clear_selection(self) -> None:
        """Unfocus and clear all selected folders/notes so root becomes the creation target."""
        self._active_folder_target = None
        self.tree_widget.clearSelection()
        self.tree_widget.setCurrentItem(None)

    def _on_item_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        mods = QApplication.keyboardModifiers()
        if mods & (Qt.KeyboardModifier.ShiftModifier | Qt.KeyboardModifier.ControlModifier):
            return
        kind = item.data(0, ROLE_KIND)
        path: Optional[Path] = item.data(0, ROLE_PATH)
        if kind == "folder" and path is not None:
            self._active_folder_target = path
            item.setExpanded(not item.isExpanded())
            self.folder_context_selected.emit(path)
        elif kind == "note":
            note: Optional[Note] = item.data(0, ROLE_NOTE)
            if isinstance(note, Note):
                self._active_note_path = str(note.path)
                self._active_folder_target = (
                    note.path.parent
                    if self._root_dir is not None and note.path.parent != self._root_dir
                    else None
                )
                self.note_selected.emit(note)

    def _on_item_expanded(self, item: QTreeWidgetItem) -> None:
        if item.data(0, ROLE_KIND) != "folder":
            return
        folder: Optional[Path] = item.data(0, ROLE_PATH)
        if folder is None:
            return
        pal = get_active_palette()
        default_col = "#7c828d" if pal.name == "light" else "#8e8e93"
        color = self._folder_colors.get(folder.name, default_col)
        item.setIcon(0, create_open_folder_icon(color=color, size=16))
        if not self._suppress_expansion_signal:
            self._collapsed_keys.discard(self._folder_key(folder))
            self._update_collapse_all_button_icon()
            self.folder_expansion_changed.emit()

    def _on_item_collapsed(self, item: QTreeWidgetItem) -> None:
        if item.data(0, ROLE_KIND) != "folder":
            return
        folder: Optional[Path] = item.data(0, ROLE_PATH)
        if folder is None:
            return
        pal = get_active_palette()
        default_col = "#7c828d" if pal.name == "light" else "#8e8e93"
        color = self._folder_colors.get(folder.name, default_col)
        item.setIcon(0, create_folder_icon(color=color, size=16))
        if not self._suppress_expansion_signal:
            self._collapsed_keys.add(self._folder_key(folder))
            self._update_collapse_all_button_icon()
            self.folder_expansion_changed.emit()

    def _resolve_target_folder_for_creation(self) -> Optional[Path]:
        item = self.tree_widget.currentItem()
        if item is not None:
            kind = item.data(0, ROLE_KIND)
            path: Optional[Path] = item.data(0, ROLE_PATH)
            if kind == "folder" and path is not None:
                return path
            if kind == "note" and path is not None:
                if self._root_dir is not None and path.parent != self._root_dir:
                    return path.parent
                return None
        return self._active_folder_target

    def _on_add_note_clicked(self) -> None:
        target = self._resolve_target_folder_for_creation()
        self.create_note_in_folder_requested.emit(target)

    def _format_subfolder_prompt(self, parent_folder: Path) -> str:
        """Build a rich-text prompt highlighting the target parent folder name."""
        pal = get_active_palette()
        safe_name = html_escape(parent_folder.name)
        return (
            f'Create subfolder inside '
            f'<span style="color: {pal.accent}; font-weight: 600;">"{safe_name}"</span>:'
        )

    def _on_add_folder_clicked(self, force_root: bool = False) -> None:
        parent_folder = None if force_root else self._resolve_target_folder_for_creation()
        prompt = (
            self._format_subfolder_prompt(parent_folder)
            if parent_folder is not None
            else "Enter folder name:"
        )
        title = "New Subfolder" if parent_folder is not None else "New Folder"
        name, ok = ModernInputDialog.get_text(
            self,
            title,
            prompt,
            icon_type="folder",
            validator=validate_folder_name,
            max_length=MAX_FOLDER_NAME_LENGTH,
        )
        if ok and name.strip():
            self.create_folder_requested.emit(name.strip(), parent_folder)

    # ── Context Menus ──────────────────────────────────────────────────────

    def _trigger_rename_selected(self) -> None:
        """Open the rename modal for the currently focused/selected folder or note."""
        selected = self.tree_widget.selectedItems()
        target = selected[0] if len(selected) == 1 else self.tree_widget.currentItem()
        if target is None or len(selected) > 1:
            return
        kind = target.data(0, ROLE_KIND)
        if kind == "folder":
            folder = target.data(0, ROLE_PATH)
            if folder is not None:
                self.rename_folder_requested.emit(folder)
        elif kind == "note":
            note = target.data(0, ROLE_NOTE)
            if isinstance(note, Note):
                self.rename_note_requested.emit(note)

    def _trigger_delete_selected(self) -> None:
        """Delete the currently selected items (single or multi-selection)."""
        selected = self.tree_widget.selectedItems()
        if not selected:
            return
        if len(selected) == 1:
            it = selected[0]
            if it.data(0, ROLE_KIND) == "folder":
                folder = it.data(0, ROLE_PATH)
                if folder is not None:
                    self.delete_folder_requested.emit(folder)
            elif it.data(0, ROLE_KIND) == "note":
                note = it.data(0, ROLE_NOTE)
                if isinstance(note, Note):
                    self.delete_note_requested.emit(note)
            return

        folders: List[Path] = []
        notes: List[Note] = []
        for it in selected:
            if it.data(0, ROLE_KIND) == "folder":
                f = it.data(0, ROLE_PATH)
                if f is not None:
                    folders.append(f)
            elif it.data(0, ROLE_KIND) == "note":
                n = it.data(0, ROLE_NOTE)
                if isinstance(n, Note):
                    notes.append(n)
        if folders or notes:
            self.delete_items_batch_requested.emit(folders, notes)

    def _show_context_menu(self, pos: QPoint) -> None:
        item = self.tree_widget.itemAt(pos)
        menu = ModernContextMenu(parent=self)

        if item is None:
            new_note_act = menu.addAction(create_file_plus_icon("#8e8e93", size=14), "New Note...")
            new_folder_act = menu.addAction(create_folder_plus_icon("#8e8e93", size=14), "New Folder...")
            paste_act = None
            if self._has_clipboard:
                menu.addSeparator()
                paste_act = menu.addAction(create_paste_icon("#8e8e93", size=14), "Paste")
            action = menu.exec(self.tree_widget.viewport().mapToGlobal(pos))
            if action == new_note_act:
                self.create_note_in_folder_requested.emit(None)
            elif action == new_folder_act:
                self._on_add_folder_clicked(force_root=True)
            elif paste_act is not None and action == paste_act:
                self.paste_into_folder_requested.emit(None)
            return

        selected_items = self.tree_widget.selectedItems()
        if len(selected_items) > 1 and item.isSelected():
            del_batch_act = menu.addAction(
                create_trash_icon("#ff453a", size=14),
                f"Delete {len(selected_items)} Selected Items",
            )
            del_batch_act.setProperty("is_destructive", True)
            action = menu.exec(self.tree_widget.viewport().mapToGlobal(pos))
            if action == del_batch_act:
                self._trigger_delete_selected()
            return

        kind = item.data(0, ROLE_KIND)
        if kind == "folder":
            folder: Path = item.data(0, ROLE_PATH)
            self._exec_folder_context_menu(menu, folder, pos)
        elif kind == "note":
            note: Note = item.data(0, ROLE_NOTE)
            self._exec_note_context_menu(menu, note, pos)

    def _exec_folder_context_menu(self, menu: ModernContextMenu, folder: Path, pos: QPoint) -> None:
        is_pinned = self.is_folder_pinned(folder)
        new_note_act = menu.addAction(create_plus_icon("#8e8e93", size=14), "New Note...")
        new_sub_act = menu.addAction(create_folder_icon("#8e8e93", size=14), "New Subfolder...")
        menu.addSeparator()
        pin_act = menu.addAction(
            create_pin_icon(pinned=not is_pinned, color="#ff9f0a" if not is_pinned else "#8e8e93", size=14),
            "Unpin Folder" if is_pinned else "Pin Folder",
        )
        rename_act = menu.addAction(create_edit_icon("#8e8e93", size=14), "Rename Folder...")
        menu.addSeparator()
        cut_act = menu.addAction(create_cut_icon("#8e8e93", size=14), "Cut")
        copy_act = menu.addAction(create_copy_icon("#8e8e93", size=14), "Copy")
        paste_act = (
            menu.addAction(create_paste_icon("#8e8e93", size=14), "Paste")
            if self._has_clipboard
            else None
        )
        menu.addSeparator()
        color_menu = menu.addMenu("Color")
        color_menu.menuAction().setIcon(create_color_circle_icon("#bf5af2", size=14))
        self._populate_color_menu(color_menu, is_folder=True, target=folder.name)
        menu.addSeparator()
        delete_act = menu.addAction(create_trash_icon("#ff453a", size=14), "Delete Folder")
        delete_act.setProperty("is_destructive", True)

        action = menu.exec(self.tree_widget.viewport().mapToGlobal(pos))
        if action == new_note_act:
            self.create_note_in_folder_requested.emit(folder)
        elif action == new_sub_act:
            sub_name, ok = ModernInputDialog.get_text(
                self,
                "New Subfolder",
                self._format_subfolder_prompt(folder),
                icon_type="folder",
                validator=validate_folder_name,
                max_length=MAX_FOLDER_NAME_LENGTH,
            )
            if ok and sub_name.strip():
                self.create_folder_requested.emit(sub_name.strip(), folder)
        elif action == pin_act:
            self.pin_folder_requested.emit(folder)
        elif action == rename_act:
            self.rename_folder_requested.emit(folder)
        elif action == cut_act:
            self.cut_folder_requested.emit(folder)
        elif action == copy_act:
            self.copy_folder_requested.emit(folder)
        elif paste_act is not None and action == paste_act:
            self.paste_into_folder_requested.emit(folder)
        elif action == delete_act:
            self.delete_folder_requested.emit(folder)

    def _exec_note_context_menu(self, menu: ModernContextMenu, note: Note, pos: QPoint) -> None:
        is_pinned = self.is_note_pinned(note.path)
        pin_act = menu.addAction(
            create_pin_icon(pinned=not is_pinned, color="#ff9f0a" if not is_pinned else "#8e8e93", size=14),
            "Unpin Note" if is_pinned else "Pin Note",
        )
        rename_act = menu.addAction(create_edit_icon("#8e8e93", size=14), "Rename Note...")
        menu.addSeparator()
        cut_act = menu.addAction(create_cut_icon("#8e8e93", size=14), "Cut")
        copy_act = menu.addAction(create_copy_icon("#8e8e93", size=14), "Copy")
        menu.addSeparator()
        color_menu = menu.addMenu("Color")
        color_menu.menuAction().setIcon(create_color_circle_icon("#bf5af2", size=14))
        self._populate_color_menu(color_menu, is_folder=False, target=note)
        menu.addSeparator()
        delete_act = menu.addAction(create_trash_icon("#ff453a", size=14), "Delete Note")
        delete_act.setProperty("is_destructive", True)

        action = menu.exec(self.tree_widget.viewport().mapToGlobal(pos))
        if action == pin_act:
            self.pin_note_requested.emit(note)
        elif action == rename_act:
            self.rename_note_requested.emit(note)
        elif action == cut_act:
            self.cut_note_requested.emit(note)
        elif action == copy_act:
            self.copy_note_requested.emit(note)
        elif action == delete_act:
            self.delete_note_requested.emit(note)

    def _populate_color_menu(self, color_menu: QMenu, is_folder: bool, target: object) -> None:
        for name, hex_code in PRESET_COLORS:
            act = color_menu.addAction(create_color_circle_icon(hex_code, size=12), name)
            act.triggered.connect(
                lambda checked=False, f=is_folder, t=target, c=hex_code: self._apply_color(f, t, c)
            )
        color_menu.addSeparator()
        custom_act = color_menu.addAction("Custom...")
        custom_act.triggered.connect(
            lambda checked=False, f=is_folder, t=target: self._pick_custom_color(f, t)
        )
        reset_act = color_menu.addAction("Reset to Default")
        reset_act.triggered.connect(
            lambda checked=False, f=is_folder, t=target: self._apply_color(f, t, None)
        )

    def _apply_color(self, is_folder: bool, target: object, color: Optional[str]) -> None:
        if is_folder:
            self.folder_color_changed.emit(str(target), color)
        else:
            self.note_color_changed.emit(target, color)

    def _pick_custom_color(self, is_folder: bool, target: object) -> None:
        if is_folder:
            current = self._folder_colors.get(str(target))
        else:
            current = self._note_colors.get(str(target.path)) if isinstance(target, Note) else None
        initial = QColor(current) if current else QColor(get_active_palette().accent)
        chosen = ModernColorDialog.get_color(initial=initial, parent=self)
        if chosen.isValid():
            self._apply_color(is_folder, target, chosen.name())
