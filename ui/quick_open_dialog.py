"""VS Code-style Ctrl+P Quick Open fuzzy file search palette."""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional, Set, Tuple

from PyQt6.QtCore import QEvent, QModelIndex, QObject, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QKeyEvent, QMouseEvent, QPainter
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from ui.theme import get_active_palette
from utils.icons import create_markdown_icon, create_search_icon
from utils.vault_search import FileCandidate, list_vault_markdown_files, rank_vault_files


class _QuickOpenDelegate(QStyledItemDelegate):
    """Paints each Quick Open note row with icon, fuzzy-highlighted title, folder path, and Open pill."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(option.rect.width(), 38)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        cand = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(cand, FileCandidate):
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
            painter.drawRoundedRect(rect, 6, 6)
        elif is_hover:
            painter.setBrush(QColor(pal.bg_hover))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawRoundedRect(rect, 6, 6)

        # Markdown icon
        icon_pix = create_markdown_icon(pal.accent if is_selected else pal.text_muted, size=14).pixmap(14, 14)
        painter.drawPixmap(rect.left() + 10, rect.top() + (rect.height() - 14) // 2, icon_pix)

        right_bound = float(rect.right()) - 10.0

        # Optional 'Open' pill for files already open in a tab
        meta_font = QFont(option.font)
        meta_font.setPointSize(9)
        meta_fm = QFontMetricsF(meta_font)
        if cand.is_open:
            badge = "Open"
            bw = meta_fm.horizontalAdvance(badge) + 12.0
            bh = 18.0
            b_rect = QRectF(right_bound - bw, float(rect.top()) + (rect.height() - bh) / 2.0, bw, bh)
            painter.setPen(Qt.PenStyle.NoPen)
            if is_selected:
                pill_bg = QColor("#1a3b5c") if pal.is_dark else QColor("#dbeafe")
                pill_fg = QColor("#93c5fd") if pal.is_dark else QColor("#1d4ed8")
            else:
                pill_bg = QColor(pal.bg_hover)
                pill_fg = QColor(pal.text_muted)
            painter.setBrush(pill_bg)
            painter.drawRoundedRect(b_rect, 4.0, 4.0)
            painter.setFont(meta_font)
            painter.setPen(pill_fg)
            painter.drawText(b_rect, int(Qt.AlignmentFlag.AlignCenter), badge)
            right_bound = b_rect.left() - 8.0

        # Title with per-character fuzzy match highlight
        base_font = QFont(option.font)
        base_font.setPointSize(10)
        bold_font = QFont(base_font)
        bold_font.setBold(True)
        base_fm = QFontMetricsF(base_font)
        bold_fm = QFontMetricsF(bold_font)

        cur_x = float(rect.left()) + 32.0
        baseline_y = float(rect.top()) + (rect.height() + base_fm.ascent() - base_fm.descent()) / 2.0
        matched_set = set(cand.title_match_indices)

        for idx, ch in enumerate(cand.note_title):
            if cur_x >= right_bound - 12.0:
                break
            if idx in matched_set:
                painter.setFont(bold_font)
                painter.setPen(QColor(pal.accent))
                painter.drawText(int(cur_x), int(baseline_y), ch)
                cur_x += bold_fm.horizontalAdvance(ch)
            else:
                painter.setFont(base_font)
                painter.setPen(QColor(pal.text_primary if is_selected else pal.text_editor))
                painter.drawText(int(cur_x), int(baseline_y), ch)
                cur_x += base_fm.horizontalAdvance(ch)

        # Relative folder path to the right of title
        if cand.folder_label and cur_x + 18.0 < right_bound:
            rem_w = right_bound - (cur_x + 10.0)
            painter.setFont(meta_font)
            painter.setPen(QColor(pal.text_muted))
            elided_folder = meta_fm.elidedText(cand.folder_label, Qt.TextElideMode.ElideMiddle, int(rem_w))
            painter.drawText(int(cur_x + 10.0), int(baseline_y), elided_folder)

        painter.restore()


class QuickOpenDialog(QWidget):
    """VS Code-style Ctrl+P Quick Open in-window overlay for fuzzy-searching notes by filename."""

    file_selected = pyqtSignal(Path)
    closed = pyqtSignal()

    def __init__(
        self,
        root_dir: Path,
        *,
        open_tab_paths: Optional[Set[Path]] = None,
        recent_paths: Optional[List[Path]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent=parent)
        self._root_dir: Path = root_dir
        self._open_tab_paths: Set[Path] = set(open_tab_paths or ())
        self._recent_paths: List[Path] = list(recent_paths or ())
        self._all_files: List[Tuple[Path, str, str]] = list_vault_markdown_files(root_dir)

        self.setObjectName("QuickOpenOverlay")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

        self._init_ui()
        self._apply_styles()
        self._refresh_results("")

        if parent is not None:
            parent.installEventFilter(self)
            self._sync_geometry()

    def _init_ui(self) -> None:
        self._card = QFrame(parent=self)
        self._card.setObjectName("QuickOpenCard")

        layout = QVBoxLayout(self._card)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(8)

        input_row = QHBoxLayout()
        input_row.setContentsMargins(0, 0, 0, 0)
        input_row.setSpacing(6)

        icon_lbl = QLabel(parent=self)
        icon_lbl.setPixmap(create_search_icon("#8e8e93", size=15).pixmap(15, 15))
        input_row.addWidget(icon_lbl)

        self.search_input = QLineEdit(parent=self)
        self.search_input.setObjectName("QuickOpenInput")
        self.search_input.setPlaceholderText("Go to note by name (Ctrl+P)...")
        self.search_input.textChanged.connect(self._refresh_results)
        self.search_input.installEventFilter(self)
        input_row.addWidget(self.search_input, stretch=1)

        layout.addLayout(input_row)

        self.results_list = QListWidget(parent=self)
        self.results_list.setObjectName("QuickOpenResults")
        self.results_list.setItemDelegate(_QuickOpenDelegate(self.results_list))
        self.results_list.setMouseTracking(True)
        self.results_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.results_list.itemActivated.connect(self._activate_item)
        self.results_list.itemClicked.connect(self._activate_item)
        layout.addWidget(self.results_list, stretch=1)

        self.status_label = QLabel("", parent=self)
        self.status_label.setObjectName("QuickOpenStatus")
        layout.addWidget(self.status_label)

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
            QFrame#QuickOpenCard {{
                background-color: {pal.bg_card};
                border: 1px solid {pal.border_strong};
                border-radius: 12px;
            }}
            QLineEdit#QuickOpenInput {{
                background-color: {pal.bg_tab_bar};
                border: 1px solid {pal.border_strong};
                border-radius: 7px;
                padding: 7px 10px;
                color: {pal.text_primary};
                font-size: 13px;
                selection-background-color: {pal.accent};
            }}
            QLineEdit#QuickOpenInput:focus {{
                border: 1px solid {pal.accent};
            }}
            QListWidget#QuickOpenResults {{
                background-color: {pal.bg_tab_bar};
                border: 1px solid {pal.border_subtle};
                border-radius: 8px;
                outline: none;
                padding: 4px 0px;
            }}
            QLabel#QuickOpenStatus {{
                color: {pal.text_dim};
                font-size: 11px;
                padding-left: 2px;
            }}
            """
        )

    def _refresh_results(self, query: str) -> None:
        ranked = rank_vault_files(
            self._all_files,
            query,
            open_tab_paths=self._open_tab_paths,
            recent_paths=self._recent_paths,
            max_results=80,
        )
        self.results_list.clear()
        for cand in ranked:
            item = QListWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, cand)
            self.results_list.addItem(item)
        if ranked:
            self.results_list.setCurrentRow(0)
            self.status_label.setText(
                f"{len(ranked)} note{'s' if len(ranked) != 1 else ''}  •  Enter to open  •  Esc to close"
            )
        else:
            self.status_label.setText("No matching notes")

    def _sync_geometry(self) -> None:
        """Size overlay to parent window and position Quick Open card near top-center."""
        parent = self.parentWidget()
        if parent is not None and parent.width() > 0 and parent.height() > 0:
            self.setGeometry(parent.rect())
        w = max(380, min(580, self.width() - 48)) if self.width() > 0 else 560
        h = max(280, min(400, self.height() - 80)) if self.height() > 0 else 390
        x = max(12, (self.width() - w) // 2)
        y = max(24, min(56, self.height() // 10))
        self._card.setGeometry(x, y, w, h)

    def open_overlay(self) -> None:
        """Show the in-window Quick Open overlay and focus the search input."""
        self._sync_geometry()
        self.show()
        self.raise_()
        self.search_input.setFocus()

    def dismiss(self) -> None:
        """Close and clean up the in-window Quick Open overlay."""
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def accept(self) -> None:
        self.dismiss()

    def reject(self) -> None:
        self.dismiss()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(10, 10, 14, 140))
        painter.end()

    def mousePressEvent(self, event: QMouseEvent) -> None:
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

    def _activate_item(self, item: Optional[QListWidgetItem]) -> None:
        if item is None:
            return
        cand = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(cand, FileCandidate):
            return
        self.file_selected.emit(cand.path)
        self.dismiss()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Keep overlay sized to parent and handle Up/Down/Enter/Esc from Quick Open input."""
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            self._sync_geometry()
            return False
        if watched is self.search_input and event.type() == QEvent.Type.KeyPress:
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
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                if count > 0:
                    self._activate_item(self.results_list.currentItem())
                return True
            if key == Qt.Key.Key_Escape:
                self.dismiss()
                return True
        return super().eventFilter(watched, event)
