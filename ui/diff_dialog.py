"""Modern modal dialog displaying visual diffs and change comparisons for modified notes."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from utils.icons import create_badge_pixmap, create_diff_icon
from ui.theme import get_active_palette, get_tooltip_qss


class ModernDiffDialog(QDialog):
    """Sleek dark-themed diff viewer for comparing edited notes with their last backup."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        file_name: str = "",
        diff_text: str = "",
        can_revert: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Changes in {file_name}")
        self.resize(680, 500)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self.revert_requested = False
        pal = get_active_palette()
        danger_bg = "#3a1e22" if pal.is_dark else "#fdecec"
        danger_hover = "#4a262c" if pal.is_dark else "#fbd5d5"
        danger_border = "#5a2e34" if pal.is_dark else "#f5b8b8"

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {pal.bg_card};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                border-radius: 12px;
            }}
            QLabel {{
                background: transparent;
                border: none;
            }}
            QLabel#TitleLabel {{
                font-size: 15px;
                font-weight: 600;
                color: {pal.text_primary};
            }}
            QLabel#SubtitleLabel {{
                font-size: 12px;
                color: {pal.text_muted};
            }}
            QTextEdit#DiffView {{
                background-color: {pal.bg_input};
                border: 1px solid {pal.border_strong};
                border-radius: 8px;
                padding: 10px;
                font-family: "JetBrains Mono", "Fira Code", monospace;
                font-size: 12px;
                line-height: 1.45;
                color: {pal.text_primary};
                selection-background-color: {pal.accent};
                selection-color: {pal.text_on_accent};
            }}
            QPushButton#PrimaryBtn {{
                background-color: {pal.accent};
                color: {pal.text_on_accent};
                font-weight: 600;
                border: none;
                border-radius: 7px;
                padding: 8px 18px;
                font-size: 13px;
            }}
            QPushButton#PrimaryBtn:hover {{
                background-color: {pal.accent_hover};
            }}
            QPushButton#SecondaryBtn {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                border-radius: 7px;
                padding: 8px 16px;
                font-size: 13px;
            }}
            QPushButton#SecondaryBtn:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            QPushButton#DangerBtn {{
                background-color: {danger_bg};
                color: {pal.danger};
                border: 1px solid {danger_border};
                border-radius: 7px;
                padding: 8px 16px;
                font-size: 13px;
            }}
            QPushButton#DangerBtn:hover {{
                background-color: {danger_hover};
            }}
        """ + get_tooltip_qss(pal))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        # Header
        hdr_layout = QHBoxLayout()
        hdr_layout.setSpacing(12)
        hdr_layout.setAlignment(Qt.AlignmentFlag.AlignTop)

        badge_lbl = QLabel(parent=self)
        badge_lbl.setFixedSize(36, 36)
        diff_icon = create_diff_icon(pal.accent, size=18)
        badge_lbl.setPixmap(
            create_badge_pixmap(
                diff_icon,
                bg_color=pal.bg_surface,
                border_color=pal.border_strong,
                badge_size=36,
                icon_size=18,
            )
        )
        hdr_layout.addWidget(badge_lbl)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)

        title_lbl = QLabel(f"Comparing: {file_name}", parent=self)
        title_lbl.setObjectName("TitleLabel")
        title_vbox.addWidget(title_lbl)

        sub_lbl = QLabel("Showing lines modified compared to the latest backup snapshot.", parent=self)
        sub_lbl.setObjectName("SubtitleLabel")
        title_vbox.addWidget(sub_lbl)

        hdr_layout.addLayout(title_vbox, stretch=1)
        layout.addLayout(hdr_layout)

        # Diff View TextEdit
        self.diff_view = QTextEdit(parent=self)
        self.diff_view.setObjectName("DiffView")
        self.diff_view.setReadOnly(True)
        self._format_diff_content(diff_text)
        layout.addWidget(self.diff_view)

        # Footer Actions
        footer = QHBoxLayout()
        footer.setSpacing(10)

        if can_revert:
            self.btn_revert = QPushButton("Revert Note to Last Backup", parent=self)
            self.btn_revert.setObjectName("DangerBtn")
            self.btn_revert.setToolTip("Discard all uncommitted edits made to this note.")
            self.btn_revert.setCursor(Qt.CursorShape.PointingHandCursor)
            self.btn_revert.clicked.connect(self._on_revert_clicked)
            footer.addWidget(self.btn_revert)

        footer.addStretch()

        self.btn_close = QPushButton("Close", parent=self)
        self.btn_close.setObjectName("PrimaryBtn")
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(self.accept)
        footer.addWidget(self.btn_close)

        layout.addLayout(footer)

    def _format_diff_content(self, raw_diff: str) -> None:
        """Render unified diff with colored line blocks."""
        if not raw_diff.strip():
            self.diff_view.setPlainText("No text changes detected.")
            return

        html_lines = []
        pal = get_active_palette()
        add_bg, add_fg = ("#14321d", "#56d364") if pal.is_dark else ("#e6f6ea", "#1a7f37")
        del_bg, del_fg = ("#381a1f", "#f85149") if pal.is_dark else ("#ffebe9", "#cf222e")
        hunk_bg, hunk_fg = ("#1d2b3a", "#58a6ff") if pal.is_dark else ("#ddf4ff", "#0969da")
        for line in raw_diff.splitlines():
            escaped = (
                line.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            if line.startswith("+") and not line.startswith("+++"):
                html_lines.append(
                    f'<div style="background-color: {add_bg}; color: {add_fg}; padding: 2px 6px; font-family: monospace;">{escaped}</div>'
                )
            elif line.startswith("-") and not line.startswith("---"):
                html_lines.append(
                    f'<div style="background-color: {del_bg}; color: {del_fg}; padding: 2px 6px; font-family: monospace;">{escaped}</div>'
                )
            elif line.startswith("@@"):
                html_lines.append(
                    f'<div style="background-color: {hunk_bg}; color: {hunk_fg}; padding: 2px 6px; font-weight: bold; font-family: monospace;">{escaped}</div>'
                )
            else:
                html_lines.append(
                    f'<div style="color: {pal.text_muted}; padding: 2px 6px; font-family: monospace;">{escaped}</div>'
                )

        self.diff_view.setHtml("".join(html_lines))

    def _on_revert_clicked(self) -> None:
        from ui.dialogs import ModernMessageDialog

        if ModernMessageDialog.confirm(
            self,
            "Revert Note",
            "Are you sure you want to discard your edits and revert this note to the last backup?",
            confirm_text="Revert Note",
        ):
            self.revert_requested = True
            self.accept()
