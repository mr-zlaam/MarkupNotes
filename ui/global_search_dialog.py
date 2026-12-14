"""Floating Spotlight / Obsidian-style global full-text search modal (Ctrl+Shift+F)."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional

from PyQt6.QtCore import QEvent, QModelIndex, QObject, QRectF, QSize, Qt, QThreadPool, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QKeyEvent, QMouseEvent, QPainter
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ui.dialogs import ModernConfirmDialog
from ui.theme import get_active_palette
from utils.icons import create_close_icon, create_search_icon
from utils.vault_search import (
    SearchMatch,
    VaultSearchWorker,
    replace_in_vault,
    replace_single_match,
)


class _SearchResultDelegate(QStyledItemDelegate):
    """Renders each vault search match with note title, folder path, line pill, and highlighted snippet."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(option.rect.width(), 56)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        match = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(match, SearchMatch):
            super().paint(painter, option, index)
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = option.rect.adjusted(6, 2, -6, -2)
        is_selected = bool(option.state & option.state.State_Selected)
        is_hover = bool(option.state & option.state.State_MouseOver)

        pal = get_active_palette()
        if is_selected:
            painter.setBrush(QColor(pal.accent_soft_border))
            painter.setPen(QColor(pal.accent))
            painter.drawRoundedRect(rect, 7, 7)
        elif is_hover:
            painter.setBrush(QColor(pal.bg_hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 7, 7)

        # Row 1: Note title + relative folder path + line number pill
        title_font = QFont(option.font)
        title_font.setPointSize(10)
        title_font.setBold(True)
        title_fm = QFontMetricsF(title_font)

        meta_font = QFont(option.font)
        meta_font.setPointSize(9)
        meta_fm = QFontMetricsF(meta_font)

        line_badge = f"L{match.line_number}"
        badge_w = meta_fm.horizontalAdvance(line_badge) + 14.0
        badge_h = 18.0
        badge_rect = QRectF(
            float(rect.right()) - badge_w - 8.0,
            float(rect.top()) + 6.0,
            badge_w,
            badge_h,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        if is_selected:
            badge_bg = QColor("#1b4573") if pal.is_dark else QColor("#dbeafe")
            badge_fg = QColor("#dbeafe") if pal.is_dark else QColor("#1d4ed8")
        else:
            badge_bg = QColor(pal.bg_hover)
            badge_fg = QColor(pal.text_muted)
        painter.setBrush(badge_bg)
        painter.drawRoundedRect(badge_rect, 4.0, 4.0)
        painter.setFont(meta_font)
        painter.setPen(badge_fg)
        painter.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), line_badge)

        left_x = float(rect.left()) + 10.0
        max_header_w = max(60.0, badge_rect.left() - left_x - 8.0)

        painter.setFont(title_font)
        painter.setPen(QColor(pal.text_primary))
        title_str = title_fm.elidedText(match.note_title, Qt.TextElideMode.ElideRight, int(max_header_w))
        title_y = float(rect.top()) + 20.0
        painter.drawText(int(left_x), int(title_y), title_str)

        parent_rel = str(Path(match.rel_path).parent).replace("\\", "/")
        if parent_rel and parent_rel != ".":
            title_w = title_fm.horizontalAdvance(title_str)
            rem_w = max_header_w - title_w - 8.0
            if rem_w > 30.0:
                painter.setFont(meta_font)
                painter.setPen(QColor(pal.text_muted))
                folder_str = meta_fm.elidedText(parent_rel, Qt.TextElideMode.ElideMiddle, int(rem_w))
                painter.drawText(int(left_x + title_w + 8.0), int(title_y), folder_str)

        # Row 2: Snippet with highlighted match substring
        snippet_font = QFont(option.font)
        snippet_font.setPointSize(9)
        snip_fm = QFontMetricsF(snippet_font)
        painter.setFont(snippet_font)

        raw_line = match.line_text
        col = max(0, min(len(raw_line), match.column))
        mlen = max(1, min(len(raw_line) - col, match.match_len))

        # Center snippet window around the match for long lines
        window_start = max(0, col - 36)
        prefix_ellipsis = "..." if window_start > 0 else ""
        snippet = prefix_ellipsis + raw_line[window_start : window_start + 140]
        hl_start = len(prefix_ellipsis) + (col - window_start)
        hl_end = min(len(snippet), hl_start + mlen)

        before = snippet[:hl_start]
        hit = snippet[hl_start:hl_end]
        after = snippet[hl_end:]

        snip_y = float(rect.top()) + 40.0
        max_snip_x = float(rect.right()) - 10.0
        cur_x = left_x

        if before:
            painter.setPen(QColor(pal.text_secondary))
            painter.drawText(int(cur_x), int(snip_y), before)
            cur_x += snip_fm.horizontalAdvance(before)

        if hit and cur_x < max_snip_x:
            hit_w = snip_fm.horizontalAdvance(hit)
            hl_rect = QRectF(cur_x - 1.5, snip_y - snip_fm.ascent() - 1.0, hit_w + 3.0, snip_fm.height() + 2.0)
            painter.setPen(Qt.PenStyle.NoPen)
            hl_bg = QColor(229, 169, 60, 70) if pal.is_dark else QColor(250, 204, 21, 120)
            hl_fg = QColor("#ffd670") if pal.is_dark else QColor("#92400e")
            painter.setBrush(hl_bg)
            painter.drawRoundedRect(hl_rect, 3.0, 3.0)
            painter.setPen(hl_fg)
            painter.drawText(int(cur_x), int(snip_y), hit)
            cur_x += hit_w

        if after and cur_x < max_snip_x:
            rem_w = max_snip_x - cur_x
            painter.setPen(QColor(pal.text_secondary))
            elided_after = snip_fm.elidedText(after, Qt.TextElideMode.ElideRight, int(rem_w))
            painter.drawText(int(cur_x), int(snip_y), elided_after)

        painter.restore()


class GlobalSearchDialog(QWidget):
    """In-window floating overlay for searching and replacing text across every note in the workspace."""

    match_selected = pyqtSignal(Path, int, int, int)  # path, line_number, column, match_len
    vault_modified = pyqtSignal(list)  # Emits List[Path] modified by global replace
    closed = pyqtSignal()

    def __init__(self, root_dir: Path, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self._root_dir: Path = root_dir
        self._generation_id: int = 0
        self._current_matches: List[SearchMatch] = []
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)

        self.setObjectName("GlobalSearchOverlay")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        self._debounce_timer = QTimer(self)
        self._debounce_timer.setSingleShot(True)
        self._debounce_timer.setInterval(120)
        self._debounce_timer.timeout.connect(self._execute_search)

        self._init_ui()
        self._apply_styles()

        if parent is not None:
            parent.installEventFilter(self)
            self._sync_geometry()

    def _init_ui(self) -> None:
        self._card = QFrame(parent=self)
        self._card.setObjectName("GlobalSearchCard")

        root_layout = QVBoxLayout(self._card)
        root_layout.setContentsMargins(14, 14, 14, 12)
        root_layout.setSpacing(10)

        # Top search row
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        self.toggle_replace_btn = QPushButton(">", parent=self)
        self.toggle_replace_btn.setObjectName("SearchToggleBtn")
        self.toggle_replace_btn.setCheckable(True)
        self.toggle_replace_btn.setToolTip("Toggle Replace (Ctrl+Shift+H)")
        self.toggle_replace_btn.setFixedSize(24, 28)
        self.toggle_replace_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle_replace_btn.toggled.connect(self._on_replace_toggled)
        top_row.addWidget(self.toggle_replace_btn)

        icon_lbl = QLabel(parent=self)
        icon_lbl.setPixmap(create_search_icon("#8e8e93", size=16).pixmap(16, 16))
        top_row.addWidget(icon_lbl)

        self.search_input = QLineEdit(parent=self)
        self.search_input.setObjectName("GlobalSearchInput")
        self.search_input.setPlaceholderText("Search text across all notes...")
        self.search_input.textChanged.connect(self._on_query_changed)
        self.search_input.installEventFilter(self)
        top_row.addWidget(self.search_input, stretch=1)

        self.case_btn = QPushButton("Aa", parent=self)
        self.case_btn.setObjectName("SearchToggleBtn")
        self.case_btn.setCheckable(True)
        self.case_btn.setToolTip("Match Case")
        self.case_btn.setFixedSize(30, 28)
        self.case_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.case_btn.toggled.connect(self._on_query_changed)
        top_row.addWidget(self.case_btn)

        self.regex_btn = QPushButton(".*", parent=self)
        self.regex_btn.setObjectName("SearchToggleBtn")
        self.regex_btn.setCheckable(True)
        self.regex_btn.setToolTip("Use Regular Expression")
        self.regex_btn.setFixedSize(30, 28)
        self.regex_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.regex_btn.toggled.connect(self._on_query_changed)
        top_row.addWidget(self.regex_btn)

        close_btn = QPushButton(parent=self)
        close_btn.setObjectName("IconButton")
        close_btn.setIcon(create_close_icon("#8e8e93", size=14))
        close_btn.setToolTip("Close (Esc)")
        close_btn.setFixedSize(28, 28)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.reject)
        top_row.addWidget(close_btn)

        root_layout.addLayout(top_row)

        # Collapsible VS Code-style Replace row
        self.replace_row_widget = QWidget(parent=self)
        replace_row = QHBoxLayout(self.replace_row_widget)
        replace_row.setContentsMargins(30, 0, 0, 0)
        replace_row.setSpacing(6)

        self.replace_input = QLineEdit(parent=self.replace_row_widget)
        self.replace_input.setObjectName("GlobalSearchInput")
        self.replace_input.setPlaceholderText("Replace with...")
        self.replace_input.installEventFilter(self)
        replace_row.addWidget(self.replace_input, stretch=1)

        self.replace_one_btn = QPushButton("Replace", parent=self.replace_row_widget)
        self.replace_one_btn.setObjectName("SearchActionBtn")
        self.replace_one_btn.setToolTip("Replace selected match")
        self.replace_one_btn.setFixedHeight(28)
        self.replace_one_btn.setEnabled(False)
        self.replace_one_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.replace_one_btn.clicked.connect(self._on_replace_selected)
        replace_row.addWidget(self.replace_one_btn)

        self.replace_all_btn = QPushButton("Replace All", parent=self.replace_row_widget)
        self.replace_all_btn.setObjectName("SearchPrimaryBtn")
        self.replace_all_btn.setToolTip("Replace all matches across all notes")
        self.replace_all_btn.setFixedHeight(28)
        self.replace_all_btn.setEnabled(False)
        self.replace_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.replace_all_btn.clicked.connect(self._on_replace_all)
        replace_row.addWidget(self.replace_all_btn)

        self.replace_row_widget.setVisible(False)
        root_layout.addWidget(self.replace_row_widget)

        # Status / match count row
        self.status_label = QLabel("Type to search across all Markdown notes", parent=self)
        self.status_label.setObjectName("GlobalSearchStatus")
        root_layout.addWidget(self.status_label)

        # Results list
        self.results_list = QListWidget(parent=self)
        self.results_list.setObjectName("GlobalSearchResults")
        self.results_list.setItemDelegate(_SearchResultDelegate(self.results_list))
        self.results_list.setMouseTracking(True)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.itemActivated.connect(self._activate_item)
        self.results_list.itemClicked.connect(self._activate_item)
        root_layout.addWidget(self.results_list, stretch=1)

    def refresh_theme(self) -> None:
        """Reapply active Light/Dark theme styles while overlay is open."""
        self._apply_styles()
        if hasattr(self, "results_list"):
            self.results_list.viewport().update()
        self.update()

    def _apply_styles(self) -> None:
        pal = get_active_palette()
        self.setStyleSheet(
            f"""
            QFrame#GlobalSearchCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border_strong};
                border-radius: 12px;
            }}
            QLineEdit#GlobalSearchInput {{
                background-color: {pal.bg_tab_bar};
                border: 1px solid {pal.border_strong};
                border-radius: 7px;
                padding: 7px 10px;
                color: {pal.text_primary};
                font-size: 13px;
                selection-background-color: {pal.accent};
            }}
            QLineEdit#GlobalSearchInput:focus {{
                border: 1px solid {pal.accent};
            }}
            QPushButton#SearchToggleBtn {{
                background-color: {pal.bg_surface};
                color: {pal.text_dim};
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
                font-size: 11px;
                font-weight: 600;
            }}
            QPushButton#SearchToggleBtn:checked {{
                background-color: {pal.accent_soft_bg};
                color: {pal.md_link};
                border: 1px solid {pal.accent};
            }}
            QPushButton#SearchActionBtn {{
                background-color: {pal.bg_button};
                color: {pal.text_secondary};
                border: 1px solid {pal.border_strong};
                border-radius: 6px;
                padding: 0px 10px;
                font-size: 12px;
                font-weight: 500;
            }}
            QPushButton#SearchActionBtn:hover:enabled {{
                background-color: {pal.bg_button_hover};
            }}
            QPushButton#SearchActionBtn:disabled {{
                color: {pal.text_disabled};
            }}
            QPushButton#SearchPrimaryBtn {{
                background-color: {pal.accent};
                color: {pal.text_on_accent};
                border: none;
                border-radius: 6px;
                padding: 0px 12px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton#SearchPrimaryBtn:hover:enabled {{
                background-color: {pal.accent_hover};
            }}
            QPushButton#SearchPrimaryBtn:disabled {{
                background-color: {pal.accent_soft_border};
                color: {pal.text_disabled};
            }}
            QLabel#GlobalSearchStatus {{
                color: {pal.text_dim};
                font-size: 11px;
                padding-left: 2px;
            }}
            QListWidget#GlobalSearchResults {{
                background-color: {pal.bg_tab_bar};
                border: 1px solid {pal.border_subtle};
                border-radius: 8px;
                outline: none;
                padding: 4px 0px;
            }}
            """
        )

    def set_root_dir(self, root_dir: Path) -> None:
        """Update the vault root directory searched by this dialog."""
        self._root_dir = root_dir

    def _on_replace_toggled(self, expanded: bool) -> None:
        """Show or hide the Replace row and update chevron indicator."""
        self.toggle_replace_btn.setText("v" if expanded else ">")
        self.replace_row_widget.setVisible(expanded)

    def _sync_geometry(self) -> None:
        """Size overlay to parent window and center the floating search card."""
        parent = self.parentWidget()
        if parent is not None and parent.width() > 0 and parent.height() > 0:
            self.setGeometry(parent.rect())
        w = max(420, min(700, self.width() - 48)) if self.width() > 0 else 680
        h = max(320, min(500, self.height() - 64)) if self.height() > 0 else 480
        x = max(12, (self.width() - w) // 2)
        y = max(24, min(64, (self.height() - h) // 3))
        self._card.setGeometry(x, y, w, h)

    def dismiss(self) -> None:
        """Close and clean up the in-window search overlay."""
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self._generation_id += 1
        self._debounce_timer.stop()
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def accept(self) -> None:
        """Compatibility alias to dismiss the overlay after selecting a match."""
        self.dismiss()

    def reject(self) -> None:
        """Compatibility alias to dismiss the overlay on cancel / Escape."""
        self.dismiss()

    def open_with_query(self, initial_query: str = "", *, replace_mode: bool = False) -> None:
        """Show the in-window overlay, focus the search input, and optionally prefill query/replace mode."""
        self._sync_geometry()
        self.toggle_replace_btn.setChecked(replace_mode)
        if initial_query:
            self.search_input.setText(initial_query)
            self.search_input.selectAll()
            self._execute_search()
        else:
            self.search_input.selectAll()
        self.show()
        self.raise_()
        self.search_input.setFocus()

    def paintEvent(self, event) -> None:
        """Paint a subtle dimmed backdrop behind the floating search card."""
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(10, 10, 14, 150))
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Dismiss when clicking on the dimmed backdrop outside the card."""
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._card.geometry().contains(event.position().toPoint()):
                self.dismiss()
                event.accept()
                return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
            return
        super().keyPressEvent(event)

    def _on_query_changed(self, *_args) -> None:
        query = self.search_input.text().strip()
        if not query:
            self._generation_id += 1
            self._debounce_timer.stop()
            self._current_matches = []
            self.results_list.clear()
            self.replace_one_btn.setEnabled(False)
            self.replace_all_btn.setEnabled(False)
            self.status_label.setText("Type to search across all Markdown notes")
            return
        self.status_label.setText("Searching...")
        self._debounce_timer.start()

    def _execute_search(self) -> None:
        query = self.search_input.text().strip()
        if not query:
            return
        self._generation_id += 1
        gen_id = self._generation_id
        worker = VaultSearchWorker(
            generation_id=gen_id,
            root_dir=self._root_dir,
            query=query,
            case_sensitive=self.case_btn.isChecked(),
            use_regex=self.regex_btn.isChecked(),
            max_results=200,
            cancel_check=lambda g=gen_id: g != self._generation_id,
        )
        worker.signals.results_ready.connect(self._on_results_ready)
        self._pool.start(worker)

    def _on_results_ready(self, gen_id: int, matches: List[SearchMatch], error_msg: str) -> None:
        if gen_id != self._generation_id:
            return
        self.results_list.clear()
        self._current_matches = list(matches)
        if error_msg:
            self.replace_one_btn.setEnabled(False)
            self.replace_all_btn.setEnabled(False)
            self.status_label.setText(error_msg)
            return
        if not matches:
            self.replace_one_btn.setEnabled(False)
            self.replace_all_btn.setEnabled(False)
            self.status_label.setText("No matches found")
            return

        unique_files = len({m.path for m in matches})
        suffix = "+" if len(matches) >= 200 else ""
        self.status_label.setText(
            f"{len(matches)}{suffix} match{'es' if len(matches) != 1 else ''} across {unique_files} note{'s' if unique_files != 1 else ''}"
        )
        for match in matches:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, match)
            self.results_list.addItem(item)
        self.results_list.setCurrentRow(0)
        self.replace_one_btn.setEnabled(True)
        self.replace_all_btn.setEnabled(True)

    def _on_replace_selected(self) -> None:
        """Replace only the currently selected match in the results list."""
        item = self.results_list.currentItem()
        if item is None:
            return
        match = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(match, SearchMatch):
            return
        query = self.search_input.text().strip()
        replacement = self.replace_input.text()
        ok, err = replace_single_match(
            match.path,
            match.line_number,
            match.column,
            match.match_len,
            replacement,
            query=query,
            case_sensitive=self.case_btn.isChecked(),
            use_regex=self.regex_btn.isChecked(),
        )
        if not ok:
            self.status_label.setText(err or "Replace failed")
            return
        self.vault_modified.emit([match.path])
        self._execute_search()

    def _on_replace_all(self, *, skip_confirm: bool = False) -> None:
        """Replace all occurrences of the query across all matched notes."""
        query = self.search_input.text().strip()
        if not query or not self._current_matches:
            return
        target_files = list(dict.fromkeys(m.path for m in self._current_matches))
        replacement = self.replace_input.text()

        if not skip_confirm and len(target_files) > 1:
            confirmed = ModernConfirmDialog.ask(
                self,
                title="Replace Across Notes",
                message=f"Replace all occurrences of '{query}' across {len(target_files)} notes?",
                confirm_text="Replace All",
                is_destructive=False,
            )
            if not confirmed:
                return

        count, files_changed, modified_paths, err = replace_in_vault(
            target_files,
            query,
            replacement,
            case_sensitive=self.case_btn.isChecked(),
            use_regex=self.regex_btn.isChecked(),
        )
        if err:
            self.status_label.setText(err)
            return
        if modified_paths:
            self.vault_modified.emit(modified_paths)
        self._current_matches = []
        self.results_list.clear()
        self.replace_one_btn.setEnabled(False)
        self.replace_all_btn.setEnabled(False)
        self.status_label.setText(
            f"Replaced {count} occurrence{'s' if count != 1 else ''} across {files_changed} note{'s' if files_changed != 1 else ''}"
        )

    def _activate_item(self, item: Optional[QListWidgetItem]) -> None:
        if item is None:
            return
        match = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(match, SearchMatch):
            return
        self.match_selected.emit(match.path, match.line_number, match.column, match.match_len)
        self.accept()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Keep overlay sized to parent and allow Up/Down/Enter/Esc navigation from inputs."""
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._sync_geometry()
            return False
        if event.type() == QEvent.Type.KeyPress and watched in (
            getattr(self, "search_input", None),
            getattr(self, "replace_input", None),
        ):
            key = event.key()
            count = self.results_list.count()
            if key == Qt.Key.Key_Down and count > 0:
                cur = self.results_list.currentRow()
                self.results_list.setCurrentRow(min(count - 1, cur + 1))
                return True
            if key == Qt.Key.Key_Up and count > 0:
                cur = self.results_list.currentRow()
                self.results_list.setCurrentRow(max(0, cur - 1))
                return True
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and watched is self.search_input:
                if count > 0:
                    self._activate_item(self.results_list.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.dismiss()
                return True
        return super().eventFilter(watched, event)
