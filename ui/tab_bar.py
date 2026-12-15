"""Obsidian / VS Code-style horizontally scrollable editor tab bar."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QMouseEvent, QPaintEvent, QWheelEvent
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionTab,
    QStylePainter,
    QTabBar,
    QWidget,
)

from ui.context_menu import ModernContextMenu
from ui.theme import get_active_palette
from utils.icons import create_close_icon, create_plus_icon, create_right_sidebar_icon
from utils.path_display import compute_tab_disambiguations


MAX_TAB_TITLE_CHARS = 255
TAB_BAR_HEIGHT = 34


def _cap_tab_title(title: str) -> str:
    """Return full tab title up to MAX_TAB_TITLE_CHARS characters."""
    if len(title) <= MAX_TAB_TITLE_CHARS:
        return title
    return title[: MAX_TAB_TITLE_CHARS - 3] + "..."


class _ScrollableTabBar(QTabBar):
    """QTabBar with middle-click close, drag-to-reorder, wheel scroll, and context menu."""

    tab_middle_clicked = pyqtSignal(int)
    tab_context_menu_requested = pyqtSignal(int, QPoint)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("EditorTabBar")
        self.setDocumentMode(True)
        self.setDrawBase(False)
        self.setExpanding(False)
        self.setMovable(True)
        self.setUsesScrollButtons(True)
        self.setElideMode(Qt.TextElideMode.ElideNone)
        self.setMouseTracking(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._on_context_menu)
        self._tab_parts: Dict[int, Tuple[str, str]] = {}

    def set_tab_parts(self, parts_by_index: Dict[int, Tuple[str, str]]) -> None:
        """Store (base_title, disambiguation_hint) per tab index and force QTabBar to re-measure tab widths."""
        self._tab_parts = parts_by_index
        # Trigger QTabBarPrivate::refresh() so newly added tabs re-query tabSizeHint()
        self.setIconSize(self.iconSize())
        self.updateGeometry()
        self.update()

    def tabSizeHint(self, index: int) -> QSize:
        """Size each tab to fit its full title and subscript folder hint (up to 255 chars)."""
        base_size = super().tabSizeHint(index)
        parts = self._tab_parts.get(index)
        if parts is not None:
            base_title, hint = parts
        else:
            base_title, hint = self.tabText(index), ""

        base_font = QFont(self.font())
        base_font.setPixelSize(12)
        base_font.setWeight(QFont.Weight.Medium)
        base_fm = QFontMetrics(base_font)
        text_w = base_fm.horizontalAdvance(base_title)
        if hint:
            hint_font = QFont(self.font())
            hint_font.setPixelSize(10)
            hint_w = QFontMetrics(hint_font).horizontalAdvance(hint)
            text_w += 5 + hint_w

        # Account for left/right QSS padding (12+8), close button (18), gap, and safety margin
        needed_w = max(100, text_w + 58, base_size.width())
        return QSize(needed_w, TAB_BAR_HEIGHT - 1)

    def paintEvent(self, event: QPaintEvent) -> None:
        """Render tabs with subscript disambiguation hint and bottom-only active accent line."""
        pal = get_active_palette()
        has_hints = any(hint for _title, hint in self._tab_parts.values())
        if not has_hints:
            super().paintEvent(event)
        else:
            painter = QStylePainter(self)
            for index in range(self.count()):
                opt = QStyleOptionTab()
                self.initStyleOption(opt, index)
                parts = self._tab_parts.get(index)
                if not parts or not parts[1]:
                    painter.drawControl(QStyle.ControlElement.CE_TabBarTab, opt)
                    continue

                base_title, hint = parts
                text_rect = self.style().subElementRect(QStyle.SubElement.SE_TabBarTabText, opt, self)
                is_selected = bool(opt.state & QStyle.StateFlag.State_Selected)
                opt.text = ""
                painter.drawControl(QStyle.ControlElement.CE_TabBarTab, opt)

                painter.save()
                base_font = QFont(self.font())
                hint_font = QFont(self.font())
                hint_font.setPixelSize(10)

                base_fm = QFontMetrics(base_font)
                hint_fm = QFontMetrics(hint_font)
                avail_w = max(20, text_rect.width())
                gap = 5

                hint_w = hint_fm.horizontalAdvance(hint)
                max_base_w = max(20, avail_w - hint_w - gap)
                elided_base = base_fm.elidedText(base_title, Qt.TextElideMode.ElideRight, max_base_w)
                base_w = base_fm.horizontalAdvance(elided_base)

                painter.setFont(base_font)
                painter.setPen(QColor(pal.text_primary if is_selected else pal.text_secondary))
                base_rect = QRect(text_rect.left(), text_rect.top(), min(base_w + 2, avail_w), text_rect.height())
                painter.drawText(
                    base_rect,
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    elided_base,
                )

                rem_x = text_rect.left() + base_w + gap
                rem_w = text_rect.right() - rem_x + 1
                if rem_w > 4:
                    elided_hint = hint_fm.elidedText(hint, Qt.TextElideMode.ElideMiddle, rem_w)
                    painter.setFont(hint_font)
                    painter.setPen(QColor(pal.text_muted))
                    base_center_y = text_rect.top() + (text_rect.height() - base_fm.height()) // 2
                    sub_y = base_center_y + base_fm.ascent() - hint_fm.ascent() + 3
                    hint_rect = QRect(rem_x, sub_y, rem_w, hint_fm.height())
                    painter.drawText(
                        hint_rect,
                        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        elided_hint,
                    )
                painter.restore()

        cur_idx = self.currentIndex()
        if cur_idx >= 0:
            tab_rect = self.tabRect(cur_idx)
            if tab_rect.isValid():
                accent_painter = QStylePainter(self)
                accent_painter.fillRect(
                    QRect(tab_rect.left(), tab_rect.bottom() - 1, tab_rect.width(), 2),
                    QColor(pal.accent),
                )

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        """Show pointing-hand cursor when hovering over a tab."""
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        if self.tabAt(pos) >= 0:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        """Close tab on middle mouse button click."""
        if event.button() == Qt.MouseButton.MiddleButton:
            idx = self.tabAt(event.position().toPoint())
            if idx >= 0:
                self.tab_middle_clicked.emit(idx)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        """Allow smooth horizontal scrolling through tabs with mouse wheel."""
        super().wheelEvent(event)

    def _on_context_menu(self, pos: QPoint) -> None:
        idx = self.tabAt(pos)
        if idx >= 0:
            self.tab_context_menu_requested.emit(idx, self.mapToGlobal(pos))


class EditorTabBar(QWidget):
    """Horizontally scrollable tab strip for open notes with close, reorder, and '+' button."""

    tab_activated = pyqtSignal(Path)
    tab_close_requested = pyqtSignal(Path)
    close_all_requested = pyqtSignal()
    new_tab_requested = pyqtSignal()
    outline_requested = pyqtSignal()
    tabs_changed = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("EditorTabBarContainer")
        self.setFixedHeight(TAB_BAR_HEIGHT)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 4, 0)
        layout.setSpacing(2)

        self._root_dir: Optional[Path] = None
        self._base_titles: Dict[Path, str] = {}

        self.tab_bar = _ScrollableTabBar(parent=self)
        self.tab_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.tab_bar.setFixedHeight(TAB_BAR_HEIGHT)
        self.tab_bar.currentChanged.connect(self._on_current_changed)
        self.tab_bar.tabMoved.connect(self._on_tab_moved)
        self.tab_bar.tab_middle_clicked.connect(self._close_index)
        self.tab_bar.tab_context_menu_requested.connect(self._show_tab_context_menu)
        layout.addWidget(self.tab_bar, stretch=1)

        self.new_tab_btn = QPushButton(parent=self)
        self.new_tab_btn.setObjectName("IconButton")
        self.new_tab_btn.setIcon(create_plus_icon("#8e8e93", size=14))
        self.new_tab_btn.setToolTip("New Note Tab (Ctrl+N)")
        self.new_tab_btn.setFixedSize(26, 26)
        self.new_tab_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_tab_btn.clicked.connect(self.new_tab_requested.emit)
        layout.addWidget(self.new_tab_btn)

        self.outline_btn = QPushButton(parent=self)
        self.outline_btn.setObjectName("IconButton")
        self.outline_btn.setIcon(create_right_sidebar_icon("#8e8e93", size=14))
        self.outline_btn.setToolTip("Document Outline (Ctrl+Shift+O)")
        self.outline_btn.setFixedSize(26, 26)
        self.outline_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.outline_btn.clicked.connect(self.outline_requested.emit)
        layout.addWidget(self.outline_btn)

        self._apply_styles()

    def _apply_styles(self) -> None:
        pal = get_active_palette()
        self.setStyleSheet(
            f"""
            QWidget#EditorTabBarContainer {{
                background-color: {pal.bg_tab_bar};
                border-bottom: 1px solid {pal.border_default};
            }}
            QTabBar#EditorTabBar {{
                background: transparent;
                border: none;
            }}
            QTabBar#EditorTabBar::tab {{
                background-color: {pal.bg_tab_bar};
                color: {pal.text_dim};
                border: none;
                border-right: 1px solid {pal.border_subtle};
                padding: 0px 8px 0px 12px;
                min-width: 100px;
                height: 32px;
                margin-top: 2px;
                font-size: 12px;
            }}
            QTabBar#EditorTabBar::tab:hover {{
                background-color: {pal.bg_tab_hover};
                color: {pal.text_secondary};
            }}
            QTabBar#EditorTabBar::tab:selected {{
                background-color: {pal.bg_editor};
                color: {pal.text_primary};
                border-top: 1px solid {pal.border_default};
                border-left: 1px solid {pal.border_default};
                border-right: 1px solid {pal.border_default};
                border-bottom: 1px solid {pal.bg_editor};
                border-top-left-radius: 7px;
                border-top-right-radius: 7px;
                margin-top: 1px;
                height: 33px;
                font-weight: 500;
            }}
            QTabBar#EditorTabBar QToolButton {{
                background-color: {pal.bg_card};
                border: none;
                color: {pal.text_muted};
            }}
            QTabBar#EditorTabBar QToolButton:hover {{
                background-color: {pal.bg_button_hover};
                color: {pal.text_on_accent};
            }}
            """
        )

    def _make_close_button(self, path: Path) -> QPushButton:
        btn = QPushButton(parent=self.tab_bar)
        btn.setObjectName("TabCloseBtn")
        btn.setIcon(create_close_icon("#7a7a82", size=11))
        btn.setFixedSize(18, 18)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setToolTip("Close Tab (Ctrl+W)")
        btn.setStyleSheet(
            """
            QPushButton#TabCloseBtn {
                background: transparent;
                border: none;
                border-radius: 4px;
                padding: 0px;
            }
            QPushButton#TabCloseBtn:hover {
                background-color: rgba(255, 255, 255, 22);
            }
            """
        )
        btn.clicked.connect(lambda _checked=False, b=btn: self._on_close_button_clicked(b))
        return btn

    def _on_close_button_clicked(self, btn: QPushButton) -> None:
        for i in range(self.tab_bar.count()):
            if self.tab_bar.tabButton(i, QTabBar.ButtonPosition.RightSide) is btn:
                self._close_index(i)
                return

    def count(self) -> int:
        """Return total number of open tabs."""
        return self.tab_bar.count()

    def current_index(self) -> int:
        """Return currently active tab index, or -1 if empty."""
        return self.tab_bar.currentIndex()

    def tab_path(self, index: int) -> Optional[Path]:
        """Return the Path associated with tab `index`, or None."""
        if 0 <= index < self.tab_bar.count():
            data = self.tab_bar.tabData(index)
            if isinstance(data, Path):
                return data
        return None

    def current_path(self) -> Optional[Path]:
        """Return the Path of the active tab, or None."""
        return self.tab_path(self.tab_bar.currentIndex())

    def all_paths(self) -> List[Path]:
        """Return ordered list of all open tab Paths."""
        paths: List[Path] = []
        for i in range(self.tab_bar.count()):
            p = self.tab_path(i)
            if p is not None:
                paths.append(p)
        return paths

    def index_of(self, path: Path) -> int:
        """Return tab index matching `path`, or -1 if not open."""
        try:
            target = path.resolve()
        except OSError:
            target = path
        for i in range(self.tab_bar.count()):
            p = self.tab_path(i)
            if p is None:
                continue
            try:
                if p.resolve() == target:
                    return i
            except OSError:
                if p == path:
                    return i
        return -1

    @staticmethod
    def _norm_path(path: Path) -> Path:
        try:
            return path.resolve()
        except OSError:
            return path

    def set_root_dir(self, root_dir: Optional[Path]) -> None:
        """Set the vault root directory used to format relative tab disambiguation hints."""
        self._root_dir = root_dir
        self._refresh_tab_labels()

    def tab_disambiguation_hint(self, index: int) -> str:
        """Return the stacked parent-folder hint for tab `index`, or '' if unique."""
        parts = self.tab_bar._tab_parts.get(index)
        return parts[1] if parts is not None else ""

    def _refresh_tab_labels(self) -> None:
        """Recompute tab labels so duplicate titles show their shortest unique parent folder below."""
        entries: List[Tuple[Path, str]] = []
        for i in range(self.tab_bar.count()):
            p = self.tab_path(i)
            if p is None:
                entries.append((Path(), _cap_tab_title(self.tab_bar.tabText(i))))
            else:
                raw_base = self._base_titles.get(self._norm_path(p)) or p.stem or p.name
                entries.append((p, _cap_tab_title(raw_base)))

        hints = compute_tab_disambiguations(entries, root_dir=self._root_dir)
        parts_by_index: Dict[int, Tuple[str, str]] = {}
        for i, ((_p, base), hint) in enumerate(zip(entries, hints)):
            capped_hint = _cap_tab_title(hint) if hint else ""
            if self.tab_bar.tabText(i) != base:
                self.tab_bar.setTabText(i, base)
            parts_by_index[i] = (base, capped_hint)
        self.tab_bar.set_tab_parts(parts_by_index)

    def open_tab(self, path: Path, title: str, *, activate: bool = True, emit_signal: bool = False) -> int:
        """Open a tab for `path` (or focus existing tab if already open)."""
        norm = self._norm_path(path)
        self._base_titles[norm] = title
        existing = self.index_of(path)
        if existing >= 0:
            self.tab_bar.setTabToolTip(existing, str(path))
            self._refresh_tab_labels()
            if activate:
                prev_block = self.tab_bar.blockSignals(not emit_signal)
                self.tab_bar.setCurrentIndex(existing)
                self.tab_bar.blockSignals(prev_block)
            return existing

        prev_block = self.tab_bar.blockSignals(True)
        idx = self.tab_bar.addTab(title)
        self.tab_bar.setTabData(idx, path)
        self.tab_bar.setTabToolTip(idx, str(path))
        self.tab_bar.setTabButton(idx, QTabBar.ButtonPosition.RightSide, self._make_close_button(path))
        if activate:
            self.tab_bar.setCurrentIndex(idx)
        self.tab_bar.blockSignals(prev_block)
        self._refresh_tab_labels()

        if activate and emit_signal:
            self.tab_activated.emit(path)
        self.tabs_changed.emit()
        return idx

    def close_tab(self, path: Path) -> Optional[Path]:
        """Remove tab for `path` and return the newly active tab Path (or None if empty)."""
        idx = self.index_of(path)
        if idx < 0:
            return self.current_path()
        self._base_titles.pop(self._norm_path(path), None)
        was_current = idx == self.tab_bar.currentIndex()
        prev_block = self.tab_bar.blockSignals(True)
        self.tab_bar.removeTab(idx)
        new_count = self.tab_bar.count()
        if was_current and new_count > 0:
            next_idx = min(idx, new_count - 1)
            self.tab_bar.setCurrentIndex(next_idx)
        self.tab_bar.blockSignals(prev_block)
        self._refresh_tab_labels()
        self.tabs_changed.emit()
        return self.current_path()

    def close_all_tabs(self) -> None:
        """Close every open tab without emitting intermediate tab_activated signals."""
        if self.tab_bar.count() == 0:
            return
        self._base_titles.clear()
        prev_block = self.tab_bar.blockSignals(True)
        while self.tab_bar.count() > 0:
            self.tab_bar.removeTab(0)
        self.tab_bar.blockSignals(prev_block)
        self._refresh_tab_labels()
        self.tabs_changed.emit()

    def cycle_tab(self, step: int = 1) -> Optional[Path]:
        """Cycle active tab forward (`step=1`) or backward (`step=-1`) with wrap-around."""
        total = self.tab_bar.count()
        if total <= 1:
            return self.current_path()
        cur = self.tab_bar.currentIndex()
        next_idx = (cur + step) % total
        self.tab_bar.setCurrentIndex(next_idx)
        return self.tab_path(next_idx)

    def update_tab_path(self, old_path: Path, new_path: Path, new_title: Optional[str] = None) -> None:
        """Update an open tab's path and title after a rename or move."""
        idx = self.index_of(old_path)
        if idx < 0:
            return
        old_base = self._base_titles.pop(self._norm_path(old_path), None)
        self._base_titles[self._norm_path(new_path)] = (
            new_title if new_title is not None else (old_base or new_path.stem or new_path.name)
        )
        self.tab_bar.setTabData(idx, new_path)
        self.tab_bar.setTabToolTip(idx, str(new_path))
        self._refresh_tab_labels()
        self.tabs_changed.emit()

    def update_folder_prefix(self, old_folder: Path, new_folder: Path) -> None:
        """Remap open tab paths inside a renamed or moved folder."""
        try:
            old_res = old_folder.resolve()
        except OSError:
            old_res = old_folder
        changed = False
        for i in range(self.tab_bar.count()):
            p = self.tab_path(i)
            if p is None:
                continue
            try:
                rel = p.resolve().relative_to(old_res)
            except (OSError, ValueError):
                continue
            remapped = new_folder / rel
            old_base = self._base_titles.pop(self._norm_path(p), None)
            if old_base is not None:
                self._base_titles[self._norm_path(remapped)] = old_base
            self.tab_bar.setTabData(i, remapped)
            self.tab_bar.setTabToolTip(i, str(remapped))
            changed = True
        if changed:
            self._refresh_tab_labels()
            self.tabs_changed.emit()

    def remove_missing_or_folder_tabs(self, deleted_folder: Optional[Path] = None) -> bool:
        """Remove tabs under `deleted_folder` (or missing on disk). Returns True if active tab changed."""
        old_active = self.current_path()
        try:
            del_res = deleted_folder.resolve() if deleted_folder is not None else None
        except OSError:
            del_res = deleted_folder

        prev_block = self.tab_bar.blockSignals(True)
        removed_any = False
        for i in range(self.tab_bar.count() - 1, -1, -1):
            p = self.tab_path(i)
            if p is None:
                continue
            should_remove = False
            if del_res is not None:
                try:
                    p.resolve().relative_to(del_res)
                    should_remove = True
                except (OSError, ValueError):
                    should_remove = False
            elif not p.exists():
                should_remove = True
            if should_remove:
                self._base_titles.pop(self._norm_path(p), None)
                self.tab_bar.removeTab(i)
                removed_any = True
        self.tab_bar.blockSignals(prev_block)
        if removed_any:
            self._refresh_tab_labels()
            self.tabs_changed.emit()
        return self.current_path() != old_active

    def _close_index(self, index: int) -> None:
        p = self.tab_path(index)
        if p is not None:
            self.tab_close_requested.emit(p)

    def _on_current_changed(self, index: int) -> None:
        p = self.tab_path(index)
        if p is not None:
            self.tab_activated.emit(p)

    def _on_tab_moved(self, _from_idx: int, _to_idx: int) -> None:
        self._refresh_tab_labels()
        self.tabs_changed.emit()

    def _show_tab_context_menu(self, index: int, global_pos: QPoint) -> None:
        target_path = self.tab_path(index)
        if target_path is None:
            return
        menu = ModernContextMenu(parent=self)
        close_act = menu.addAction("Close")
        close_act.triggered.connect(lambda _c=False, p=target_path: self.tab_close_requested.emit(p))

        close_others_act = menu.addAction("Close Others")
        close_others_act.setEnabled(self.tab_bar.count() > 1)
        close_others_act.triggered.connect(lambda _c=False, p=target_path: self._close_others(p))

        close_right_act = menu.addAction("Close to the Right")
        close_right_act.setEnabled(index < self.tab_bar.count() - 1)
        close_right_act.triggered.connect(lambda _c=False, idx=index: self._close_to_right(idx))

        menu.addSeparator()

        close_all_act = menu.addAction("Close All (Ctrl+K, Ctrl+W)")
        close_all_act.triggered.connect(self.close_all_requested.emit)
        menu.exec(global_pos)

    def close_other_tabs(self, keep_path: Optional[Path] = None) -> None:
        """Close every open tab except `keep_path` (defaults to the active tab)."""
        target = keep_path or self.current_path()
        if target is not None:
            self._close_others(target)

    def _close_others(self, keep_path: Path) -> None:
        for p in list(self.all_paths()):
            if p != keep_path:
                self.close_tab(p)
        self.tab_activated.emit(keep_path)

    def _close_to_right(self, index: int) -> None:
        paths = self.all_paths()
        for p in paths[index + 1 :]:
            self.close_tab(p)
        cur = self.current_path()
        if cur is not None:
            self.tab_activated.emit(cur)
