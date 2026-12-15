"""VS Code-style breadcrumb path bar displayed at the top of the active note."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from ui.theme import get_active_palette
from utils.path_display import build_breadcrumb_segments


class BreadcrumbBar(QWidget):
    """Compact path hierarchy strip showing folders from vault root to the active note."""

    folder_clicked = pyqtSignal(Path)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent=parent)
        self.setObjectName("BreadcrumbBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(24)

        self._note_path: Optional[Path] = None
        self._root_dir: Optional[Path] = None
        self._enabled_by_setting: bool = True

        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(12, 0, 12, 0)
        self._layout.setSpacing(2)

        self.refresh_theme()
        self.setVisible(False)

    def set_enabled_by_setting(self, enabled: bool) -> None:
        """Show or hide the breadcrumb bar based on user settings."""
        self._enabled_by_setting = bool(enabled)
        self._update_visibility()

    def set_path(self, note_path: Optional[Path], root_dir: Optional[Path] = None) -> None:
        """Rebuild breadcrumb segments for `note_path` relative to `root_dir`."""
        self._note_path = note_path
        if root_dir is not None:
            self._root_dir = root_dir
        self._rebuild_segments()
        self._update_visibility()

    def refresh_theme(self) -> None:
        """Reapply active Light/Dark palette styles to the breadcrumb bar."""
        pal = get_active_palette()
        self.setStyleSheet(
            f"""
            QWidget#BreadcrumbBar {{
                background-color: {pal.bg_editor};
                border-bottom: none;
            }}
            QPushButton#BreadcrumbSegmentBtn {{
                background: transparent;
                border: none;
                border-radius: 4px;
                color: {pal.text_muted};
                font-size: 11px;
                padding: 2px 5px;
            }}
            QPushButton#BreadcrumbSegmentBtn:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            QLabel#BreadcrumbSep {{
                color: {pal.text_muted};
                font-size: 11px;
                padding: 0px 1px;
                background: transparent;
            }}
            QLabel#BreadcrumbFileLabel {{
                color: {pal.text_secondary};
                font-size: 11px;
                font-weight: 500;
                padding: 2px 5px;
                background: transparent;
            }}
            """
        )

    def _clear_layout(self) -> None:
        while self._layout.count():
            item = self._layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _rebuild_segments(self) -> None:
        self._clear_layout()
        segments = build_breadcrumb_segments(self._note_path, self._root_dir)
        if not segments:
            return

        last_idx = len(segments) - 1
        for idx, (label, target_path) in enumerate(segments):
            if idx > 0:
                sep = QLabel("\u203a", parent=self)
                sep.setObjectName("BreadcrumbSep")
                self._layout.addWidget(sep)

            if idx < last_idx:
                btn = QPushButton(label, parent=self)
                btn.setObjectName("BreadcrumbSegmentBtn")
                btn.setFlat(True)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip(str(target_path))
                btn.clicked.connect(lambda _checked=False, p=target_path: self.folder_clicked.emit(p))
                self._layout.addWidget(btn)
            else:
                file_lbl = QLabel(label, parent=self)
                file_lbl.setObjectName("BreadcrumbFileLabel")
                file_lbl.setToolTip(str(target_path))
                self._layout.addWidget(file_lbl)

        self._layout.addStretch()

    def _update_visibility(self) -> None:
        has_path = self._note_path is not None
        self.setVisible(self._enabled_by_setting and has_path)
