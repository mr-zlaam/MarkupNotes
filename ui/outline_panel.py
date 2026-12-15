"""Obsidian-style Document Outline (Table of Contents) right sidebar widget."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QModelIndex, QPointF, QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ui.theme import get_active_palette
from utils.icons import create_close_icon, create_collapse_all_icon, create_search_icon
from utils.outline import OutlineNode, build_outline_tree, filter_outline_tree, find_active_heading_block
from utils.sticky_scroll import HeadingEntry

_ROLE_BLOCK_NUM = Qt.ItemDataRole.UserRole + 1
_ROLE_DEPTH = Qt.ItemDataRole.UserRole + 2
_ROLE_HAS_CHILDREN = Qt.ItemDataRole.UserRole + 3
_ROLE_IS_EXPANDED = Qt.ItemDataRole.UserRole + 4
_ROLE_IS_ACTIVE = Qt.ItemDataRole.UserRole + 5


class _OutlineItemDelegate(QStyledItemDelegate):
    """Paints Obsidian-style outline rows with indent guides, chevrons, and active pill."""

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(max(120, option.rect.width()), 26)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)

        pal = get_active_palette()
        rect = QRectF(option.rect)
        depth = int(index.data(_ROLE_DEPTH) or 0)
        has_children = bool(index.data(_ROLE_HAS_CHILDREN))
        is_expanded = bool(index.data(_ROLE_IS_EXPANDED))
        is_active = bool(index.data(_ROLE_IS_ACTIVE))
        is_hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        text = str(index.data(Qt.ItemDataRole.DisplayRole) or "")

        # Active heading rounded pill or hover tint
        pill_rect = rect.adjusted(4.0, 1.0, -4.0, -1.0)
        if is_active:
            bg = QColor(pal.bg_selected)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(bg))
            painter.drawRoundedRect(pill_rect, 5.0, 5.0)
            accent_bar = QRectF(pill_rect.left() + 1.0, pill_rect.top() + 4.0, 2.0, max(4.0, pill_rect.height() - 8.0))
            painter.setBrush(QBrush(QColor(pal.accent)))
            painter.drawRoundedRect(accent_bar, 1.0, 1.0)
        elif is_hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor(pal.bg_hover)))
            painter.drawRoundedRect(pill_rect, 6.0, 6.0)

        # Vertical indent guide lines for nested headings
        indent_step = 16.0
        left_pad = 12.0
        if depth > 0:
            guide_pen = QPen(QColor(pal.border_default), 1.0)
            painter.setPen(guide_pen)
            for lvl in range(depth):
                gx = rect.left() + left_pad + lvl * indent_step + 5.0
                painter.drawLine(QPointF(gx, rect.top()), QPointF(gx, rect.bottom()))

        # Expand / collapse chevron
        chevron_x = rect.left() + left_pad + depth * indent_step
        if has_children:
            chev_pen = QPen(QColor(pal.text_muted), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
            painter.setPen(chev_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            cx = chevron_x + 5.0
            cy = rect.center().y()
            path = QPainterPath()
            if is_expanded:
                path.moveTo(cx - 3.5, cy - 1.5)
                path.lineTo(cx, cy + 2.0)
                path.lineTo(cx + 3.5, cy - 1.5)
            else:
                path.moveTo(cx - 1.5, cy - 3.5)
                path.lineTo(cx + 2.0, cy)
                path.lineTo(cx - 1.5, cy + 3.5)
            painter.drawPath(path)

        # Heading label
        text_x = chevron_x + 16.0
        text_rect = QRectF(text_x, rect.top(), max(20.0, rect.right() - text_x - 8.0), rect.height())
        font = QFont(option.font)
        font.setPointSize(max(9, font.pointSize()))
        if is_active:
            font.setWeight(QFont.Weight.DemiBold)
            painter.setPen(QColor(pal.text_primary))
        else:
            font.setWeight(QFont.Weight.Normal)
            painter.setPen(QColor(pal.text_secondary))
        painter.setFont(font)

        elided = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter), elided)
        painter.restore()


class OutlinePanel(QWidget):
    """Right-side Document Outline panel with hierarchical headings, filter, and live tracking."""

    heading_clicked = pyqtSignal(int)  # block_number
    close_requested = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("OutlinePanel")
        self._is_sliding: bool = False
        self.setMinimumWidth(0)
        self.setMaximumWidth(400)

        self._headings: List[HeadingEntry] = []
        self._headings_sig: Tuple[Tuple[int, int, str], ...] = ()
        self._item_by_block: Dict[int, QTreeWidgetItem] = {}
        self._active_heading_block: Optional[int] = None
        self._all_collapsed: bool = False

        self._init_ui()
        self._apply_styles()

    def minimumSizeHint(self) -> QSize:
        """Allow zero-width collapse in QSplitter without snapping."""
        return QSize(0, 0)

    def _init_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 10)
        layout.setSpacing(6)

        # 1. Header bar
        header = QHBoxLayout()
        header.setContentsMargins(4, 0, 2, 0)
        header.setSpacing(4)

        self.title_label = QLabel("OUTLINE", parent=self)
        self.title_label.setObjectName("PanelHeaderTitle")
        header.addWidget(self.title_label)
        header.addStretch()

        self.btn_search = QPushButton(parent=self)
        self.btn_search.setObjectName("IconButton")
        self.btn_search.setIcon(create_search_icon("#8e8e93", size=14))
        self.btn_search.setToolTip("Filter headings")
        self.btn_search.setFixedSize(24, 24)
        self.btn_search.setCheckable(True)
        self.btn_search.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_search.toggled.connect(self._on_search_toggled)
        header.addWidget(self.btn_search)

        self.btn_collapse = QPushButton(parent=self)
        self.btn_collapse.setObjectName("IconButton")
        self.btn_collapse.setIcon(create_collapse_all_icon("#8e8e93", size=14))
        self.btn_collapse.setToolTip("Collapse all / Expand all")
        self.btn_collapse.setFixedSize(24, 24)
        self.btn_collapse.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_collapse.clicked.connect(self._toggle_collapse_all)
        header.addWidget(self.btn_collapse)

        self.btn_close = QPushButton(parent=self)
        self.btn_close.setObjectName("IconButton")
        self.btn_close.setIcon(create_close_icon("#8e8e93", size=13))
        self.btn_close.setToolTip("Close outline")
        self.btn_close.setFixedSize(24, 24)
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.close_requested.emit)
        header.addWidget(self.btn_close)

        layout.addLayout(header)

        # 2. Collapsible filter input
        self.filter_input = QLineEdit(parent=self)
        self.filter_input.setObjectName("OutlineFilterInput")
        self.filter_input.setPlaceholderText("Filter headings...")
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.setVisible(False)
        self.filter_input.textChanged.connect(self._rebuild_tree)
        layout.addWidget(self.filter_input)

        # 3. Hierarchical outline tree
        self.tree = QTreeWidget(parent=self)
        self.tree.setObjectName("OutlineTree")
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(0)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setMouseTracking(True)
        self.tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tree.setCursor(Qt.CursorShape.PointingHandCursor)
        self.tree.setItemDelegate(_OutlineItemDelegate(self.tree))
        self.tree.itemClicked.connect(self._on_item_clicked)
        layout.addWidget(self.tree, stretch=1)

        # 4. Empty placeholder
        self.empty_label = QLabel("No headings in this note", parent=self)
        self.empty_label.setObjectName("OutlineEmptyLabel")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setVisible(False)
        layout.addWidget(self.empty_label)

    def _apply_styles(self) -> None:
        pal = get_active_palette()
        self.setStyleSheet(f"""
            QWidget#OutlinePanel {{
                background-color: {pal.bg_window};
                border-left: 1px solid {pal.border_default};
            }}
            QLabel#PanelHeaderTitle {{
                font-size: 11px;
                font-weight: 600;
                color: {pal.text_dim};
                letter-spacing: 0.5px;
                background: transparent;
            }}
            QLabel#OutlineEmptyLabel {{
                font-size: 12px;
                color: {pal.text_dim};
                padding: 16px 8px;
                background: transparent;
            }}
            QLineEdit#OutlineFilterInput {{
                background-color: {pal.bg_input};
                color: {pal.text_primary};
                border: 1px solid {pal.border_default};
                border-radius: 6px;
                padding: 4px 8px;
                font-size: 12px;
            }}
            QLineEdit#OutlineFilterInput:focus {{
                border-color: {pal.accent};
            }}
            QTreeWidget#OutlineTree {{
                background-color: transparent;
                border: none;
                outline: none;
            }}
            QTreeWidget#OutlineTree::item:selected,
            QTreeWidget#OutlineTree::item:hover,
            QTreeWidget#OutlineTree::item:selected:active,
            QTreeWidget#OutlineTree::item:selected:!active {{
                background: transparent;
            }}
            QPushButton#IconButton {{
                background: transparent;
                border: none;
                border-radius: 5px;
            }}
            QPushButton#IconButton:hover {{
                background-color: {pal.bg_hover};
            }}
            QPushButton#IconButton:checked {{
                background-color: {pal.bg_selected};
            }}
        """)
        self.btn_search.setIcon(create_search_icon(pal.text_muted, size=14))
        self.btn_collapse.setIcon(create_collapse_all_icon(pal.text_muted, size=14))
        self.btn_close.setIcon(create_close_icon(pal.text_muted, size=13))
        self.tree.viewport().update()

    def refresh_theme(self) -> None:
        self._apply_styles()

    def _on_search_toggled(self, checked: bool) -> None:
        self.filter_input.setVisible(checked)
        if checked:
            self.filter_input.setFocus()
        else:
            self.filter_input.clear()

    def _toggle_collapse_all(self) -> None:
        self._all_collapsed = not self._all_collapsed
        if self._all_collapsed:
            self.tree.collapseAll()
        else:
            self.tree.expandAll()
        self._sync_expand_flags()

    def set_headings(self, headings: List[HeadingEntry]) -> None:
        """Update the outline tree when document headings change."""
        sig = tuple((h.block_number, h.level, h.text) for h in headings)
        if sig == self._headings_sig:
            return
        self._headings_sig = sig
        self._headings = list(headings)
        self._rebuild_tree()

    def set_active_block(self, block_number: int) -> None:
        """Highlight the heading section corresponding to `block_number`."""
        target_bn = find_active_heading_block(self._headings, block_number)
        if target_bn == self._active_heading_block:
            return
        old_bn = self._active_heading_block
        self._active_heading_block = target_bn
        if old_bn is not None and old_bn in self._item_by_block:
            self._item_by_block[old_bn].setData(0, _ROLE_IS_ACTIVE, False)
        if target_bn is not None and target_bn in self._item_by_block:
            item = self._item_by_block[target_bn]
            item.setData(0, _ROLE_IS_ACTIVE, True)
            self.tree.scrollToItem(item, QTreeWidget.ScrollHint.EnsureVisible)
        self.tree.viewport().update()

    def _rebuild_tree(self) -> None:
        self.tree.setUpdatesEnabled(False)
        try:
            self.tree.clear()
            self._item_by_block.clear()
            nodes = build_outline_tree(self._headings)
            nodes = filter_outline_tree(nodes, self.filter_input.text())

            has_nodes = bool(nodes)
            self.tree.setVisible(has_nodes)
            self.empty_label.setVisible(not has_nodes)

            def _add(node_list: List[OutlineNode], parent_item: Optional[QTreeWidgetItem], depth: int) -> None:
                for node in node_list:
                    item = QTreeWidgetItem([node.text])
                    item.setData(0, _ROLE_BLOCK_NUM, node.block_number)
                    item.setData(0, _ROLE_DEPTH, depth)
                    item.setData(0, _ROLE_HAS_CHILDREN, bool(node.children))
                    item.setData(0, _ROLE_IS_EXPANDED, not self._all_collapsed)
                    item.setData(0, _ROLE_IS_ACTIVE, node.block_number == self._active_heading_block)
                    if parent_item is None:
                        self.tree.addTopLevelItem(item)
                    else:
                        parent_item.addChild(item)
                    self._item_by_block[node.block_number] = item
                    if node.children:
                        _add(node.children, item, depth + 1)

            _add(nodes, None, 0)
            if self._all_collapsed and not self.filter_input.text().strip():
                self.tree.collapseAll()
            else:
                self.tree.expandAll()
            self._sync_expand_flags()
        finally:
            self.tree.setUpdatesEnabled(True)

    def _sync_expand_flags(self) -> None:
        for item in self._item_by_block.values():
            item.setData(0, _ROLE_IS_EXPANDED, item.isExpanded())
        self.tree.viewport().update()

    def _on_item_clicked(self, item: QTreeWidgetItem, _col: int) -> None:
        bn = item.data(0, _ROLE_BLOCK_NUM)
        has_children = bool(item.data(0, _ROLE_HAS_CHILDREN))
        if has_children:
            depth = int(item.data(0, _ROLE_DEPTH) or 0)
            click_x = self.tree.viewport().mapFromGlobal(self.cursor().pos()).x()
            chev_left = 12.0 + depth * 16.0 - 4.0
            chev_right = chev_left + 18.0
            if chev_left <= click_x <= chev_right:
                item.setExpanded(not item.isExpanded())
                self._sync_expand_flags()
                return
        if isinstance(bn, int):
            self.heading_clicked.emit(bn)
