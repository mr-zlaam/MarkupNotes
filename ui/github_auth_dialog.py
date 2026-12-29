"""Modern modal dialog for connecting GitHub accounts and configuring private note vaults."""

from __future__ import annotations

from typing import Optional, Tuple

from PyQt6.QtCore import QPointF, QRectF, QSize, QThread, QTimer, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QIcon,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.github_client import GitHubClient, GitHubUser
from utils.icons import create_eye_icon, create_github_icon
from ui.theme import get_active_palette, get_tooltip_qss


class ModernCheckBox(QCheckBox):
    """Clean dark-themed checkbox with custom vector checkmark."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent=parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(24)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        indicator_size = 16
        y_pos = (self.height() - indicator_size) // 2
        box_rect = QRectF(0.0, float(y_pos), float(indicator_size), float(indicator_size))

        pal = get_active_palette()
        is_checked = self.isChecked()
        is_hover = self.underMouse()

        if is_checked:
            bg_color = QColor(pal.accent_hover) if is_hover else QColor(pal.accent)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(bg_color)
            painter.drawRoundedRect(box_rect, 4.0, 4.0)

            # Draw crisp checkmark
            pen = QPen(QColor(pal.text_on_accent), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            path = QPainterPath()
            path.moveTo(box_rect.left() + 3.8, box_rect.top() + 7.8)
            path.lineTo(box_rect.left() + 6.6, box_rect.top() + 11.2)
            path.lineTo(box_rect.left() + 12.2, box_rect.top() + 4.8)
            painter.drawPath(path)
        else:
            border_color = QColor(pal.text_dim) if is_hover else QColor(pal.border_strong)
            painter.setPen(QPen(border_color, 1.2))
            painter.setBrush(QColor(pal.bg_input))
            painter.drawRoundedRect(box_rect.adjusted(0.6, 0.6, -0.6, -0.6), 4.0, 4.0)

        # Draw label text
        if self.text():
            painter.setPen(QColor(pal.text_secondary))
            f = self.font()
            f.setPointSize(10)
            painter.setFont(f)
            text_rect = self.rect().adjusted(indicator_size + 8, 0, 0, 0)
            painter.drawText(
                text_rect,
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                self.text(),
            )

        painter.end()


class _GitHubConnectWorker(QThread):
    """Background worker verifying token and creating private backup repository without blocking UI."""

    progress = pyqtSignal(str)
    completed = pyqtSignal(bool, object, str, str)  # ok, user, error_msg, repo_url

    def __init__(
        self,
        github_client: GitHubClient,
        token: str,
        create_repo: bool,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._client = github_client
        self._token = token
        self._create_repo = create_repo

    def run(self) -> None:
        ok, user, msg = self._client.verify_token(self._token)
        if not ok or user is None:
            self.completed.emit(False, None, msg, "")
            return

        repo_url = ""
        if self._create_repo:
            self.progress.emit(f"Signed in as @{user.login}. Setting up private repository...")
            ok_r, repo, _ = self._client.create_private_repo(
                token=self._token,
                repo_name="markup-notes",
                description="My Markup Notes vault backup",
            )
            if ok_r and repo is not None:
                repo_url = repo.clone_url

        self.completed.emit(True, user, "", repo_url)


def _render_button_spinner_icon(angle_deg: int, size: int = 14) -> QIcon:
    """Render an anti-aliased rotating loader arc icon for primary action buttons."""
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)

    rect = QRectF(2.0, 2.0, float(size - 4), float(size - 4))
    track_pen = QPen(QColor(255, 255, 255, 70), 2.0)
    track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(track_pen)
    painter.drawEllipse(rect)

    arc_pen = QPen(QColor("#ffffff"), 2.0)
    arc_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(arc_pen)
    painter.drawArc(rect, -angle_deg * 16, -240 * 16)

    painter.end()
    return QIcon(pix)


class ModernGitHubAuthDialog(QDialog):
    """Sleek dark-themed modal dialog for authenticating with GitHub."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Connect GitHub Backup")
        self.setFixedWidth(480)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)

        self.github_client = GitHubClient()
        self.authenticated_token: Optional[str] = None
        self.authenticated_user: Optional[GitHubUser] = None
        self.created_repo_url: Optional[str] = None
        self._connect_worker: Optional[_GitHubConnectWorker] = None
        self._cancelled: bool = False
        self._spinner_angle: int = 0
        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(60)
        self._spinner_timer.timeout.connect(self._advance_spinner)

        pal = get_active_palette()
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
                font-size: 17px;
                font-weight: 600;
                color: {pal.text_primary};
            }}
            QLabel#SubtitleLabel {{
                font-size: 13px;
                color: {pal.text_muted};
                line-height: 1.4;
            }}
            QLabel#FieldLabel {{
                font-size: 12px;
                font-weight: 600;
                color: {pal.text_secondary};
            }}
            QLabel#StatusLabel {{
                font-size: 12px;
                color: {pal.text_muted};
            }}
            QLineEdit#ModernInput {{
                background-color: {pal.bg_input};
                border: 1px solid {pal.border_strong};
                border-radius: 7px;
                padding: 9px 12px;
                color: {pal.text_primary};
                font-size: 13px;
                selection-background-color: {pal.accent};
                selection-color: {pal.text_on_accent};
            }}
            QLineEdit#ModernInput:focus {{
                border: 1px solid {pal.accent};
                background-color: {pal.bg_input_focus};
            }}
            QPushButton#PrimaryBtn {{
                background-color: {pal.accent};
                color: {pal.text_on_accent};
                font-weight: 600;
                border: none;
                border-radius: 7px;
                padding: 8px 20px;
                font-size: 13px;
                min-height: 20px;
            }}
            QPushButton#PrimaryBtn:hover {{
                background-color: {pal.accent_hover};
            }}
            QPushButton#PrimaryBtn:disabled {{
                background-color: {pal.bg_surface};
                color: {pal.text_dim};
            }}
            QPushButton#SecondaryBtn {{
                background-color: {pal.bg_surface};
                color: {pal.text_primary};
                border: 1px solid {pal.border_strong};
                border-radius: 7px;
                padding: 8px 16px;
                font-size: 13px;
                min-height: 20px;
            }}
            QPushButton#SecondaryBtn:hover {{
                background-color: {pal.bg_hover};
                color: {pal.text_primary};
            }}
            QPushButton#IconButton {{
                background-color: {pal.bg_surface};
                border: 1px solid {pal.border_strong};
                border-radius: 7px;
                padding: 0;
            }}
            QPushButton#IconButton:hover {{
                background-color: {pal.bg_hover};
                border-color: {pal.text_dim};
            }}
            QCheckBox {{
                font-size: 12px;
                color: {pal.text_secondary};
                spacing: 8px;
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1px solid {pal.border_strong};
                background-color: {pal.bg_input};
            }}
            QCheckBox::indicator:checked {{
                background-color: {pal.accent};
                border-color: {pal.accent};
            }}
        """ + get_tooltip_qss(pal))

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(14)
        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetFixedSize)

        # Header with GitHub Logo
        hdr_layout = QHBoxLayout()
        hdr_layout.setSpacing(12)

        logo_lbl = QLabel(parent=self)
        logo_lbl.setPixmap(create_github_icon(pal.text_primary, size=30).pixmap(30, 30))
        logo_lbl.setFixedSize(32, 32)
        hdr_layout.addWidget(logo_lbl)

        title_vbox = QVBoxLayout()
        title_vbox.setSpacing(2)
        title_lbl = QLabel("Connect to GitHub", parent=self)
        title_lbl.setObjectName("TitleLabel")
        title_vbox.addWidget(title_lbl)

        subtitle_lbl = QLabel("Sync notes to a secure private cloud vault.", parent=self)
        subtitle_lbl.setObjectName("SubtitleLabel")
        title_vbox.addWidget(subtitle_lbl)

        hdr_layout.addLayout(title_vbox)
        layout.addLayout(hdr_layout)

        # Helper step 1: Open GitHub token generator button
        step1_box = QVBoxLayout()
        step1_box.setSpacing(4)
        step1_lbl = QLabel("1. Generate Token on GitHub", parent=self)
        step1_lbl.setObjectName("FieldLabel")
        step1_box.addWidget(step1_lbl)

        step1_hint = QLabel(
            "Scope 'repo' is pre-selected. Simply scroll down and click 'Generate token'.",
            parent=self,
        )
        step1_hint.setStyleSheet("font-size: 11px; color: #8e8e93;")
        step1_box.addWidget(step1_hint)

        btn_open_github = QPushButton("Open GitHub Token Generator", parent=self)
        btn_open_github.setObjectName("SecondaryBtn")
        btn_open_github.setFixedHeight(36)
        btn_open_github.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_open_github.clicked.connect(self._open_token_page)
        step1_box.addWidget(btn_open_github)
        layout.addLayout(step1_box)

        # Helper step 2: Paste token input
        step2_box = QVBoxLayout()
        step2_box.setSpacing(6)
        step2_lbl = QLabel("2. Paste Personal Access Token", parent=self)
        step2_lbl.setObjectName("FieldLabel")
        step2_box.addWidget(step2_lbl)

        token_row = QHBoxLayout()
        token_row.setSpacing(8)
        self.token_input = QLineEdit(parent=self)
        self.token_input.setObjectName("ModernInput")
        self.token_input.setFixedHeight(38)
        self.token_input.setPlaceholderText("ghp_xxxxxxxxxxxxxxxxxxxx")
        self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.token_input.returnPressed.connect(self._do_verify_and_connect)
        self.token_input.textChanged.connect(self._on_token_changed)
        token_row.addWidget(self.token_input)

        self.btn_show_token = QPushButton(parent=self)
        self.btn_show_token.setObjectName("IconButton")
        self.btn_show_token.setFixedSize(38, 38)
        self.btn_show_token.setIcon(create_eye_icon(open_eye=True, color="#9c9ca4", size=16))
        self.btn_show_token.setIconSize(QSize(18, 18))
        self.btn_show_token.setToolTip("Show token")
        self.btn_show_token.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_show_token.clicked.connect(self._toggle_echo_mode)
        token_row.addWidget(self.btn_show_token)
        step2_box.addLayout(token_row)
        layout.addLayout(step2_box)

        # Auto-create private repo checkbox
        self.chk_create_repo = ModernCheckBox("Create private repository 'markup-notes' automatically", parent=self)
        self.chk_create_repo.setChecked(True)
        layout.addWidget(self.chk_create_repo)

        # Status feedback with reserved minimum height so dialog layout never jumps or compresses
        self.status_lbl = QLabel("", parent=self)
        self.status_lbl.setObjectName("StatusLabel")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setMinimumHeight(32)
        layout.addWidget(self.status_lbl)

        # Action Buttons
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        self.btn_cancel = QPushButton("Cancel", parent=self)
        self.btn_cancel.setObjectName("SecondaryBtn")
        self.btn_cancel.setFixedHeight(36)
        self.btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(self.btn_cancel)

        self.btn_connect = QPushButton("Connect", parent=self)
        self.btn_connect.setObjectName("PrimaryBtn")
        self.btn_connect.setFixedHeight(36)
        self.btn_connect.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_connect.clicked.connect(self._do_verify_and_connect)
        btn_layout.addWidget(self.btn_connect)

        layout.addLayout(btn_layout)

        # Auto-fill if system already has token
        saved_token = self.github_client.get_token()
        if saved_token:
            self.token_input.setText(saved_token)

    def _open_token_page(self) -> None:
        """Open browser to the official GitHub Personal Access Token creation page."""
        QDesktopServices.openUrl(QUrl(self.github_client.TOKEN_GENERATE_URL))
        self.status_lbl.setStyleSheet(f"color: {get_active_palette().accent};")
        self.status_lbl.setText("Opened GitHub in browser. Scroll to the bottom and click 'Generate token'.")
        self.adjustSize()

    def _toggle_echo_mode(self) -> None:
        if self.token_input.echoMode() == QLineEdit.EchoMode.Password:
            self.token_input.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_show_token.setIcon(create_eye_icon(open_eye=False, color=get_active_palette().accent, size=16))
            self.btn_show_token.setToolTip("Hide token")
        else:
            self.token_input.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_show_token.setIcon(create_eye_icon(open_eye=True, color="#9c9ca4", size=16))
            self.btn_show_token.setToolTip("Show token")

    def _on_token_changed(self) -> None:
        self.status_lbl.setText("")

    def _advance_spinner(self) -> None:
        """Rotate the Connect button spinner icon smoothly while connecting."""
        self._spinner_angle = (self._spinner_angle + 24) % 360
        self.btn_connect.setIcon(_render_button_spinner_icon(self._spinner_angle))

    def _set_connecting_state(self, connecting: bool) -> None:
        """Toggle Connect button animated loader and input lock state."""
        if connecting:
            self._spinner_angle = 0
            self.btn_connect.setEnabled(False)
            self.btn_connect.setIconSize(QSize(14, 14))
            self.btn_connect.setIcon(_render_button_spinner_icon(0))
            self.btn_connect.setText(" Connecting...")
            self.token_input.setEnabled(False)
            self.chk_create_repo.setEnabled(False)
            self._spinner_timer.start()
        else:
            self._spinner_timer.stop()
            self.btn_connect.setIcon(QIcon())
            self.btn_connect.setText("Connect")
            self.btn_connect.setEnabled(True)
            self.token_input.setEnabled(True)
            self.chk_create_repo.setEnabled(True)

    def _do_verify_and_connect(self) -> None:
        """Verify token with GitHub in background thread with animated button loader."""
        if self._connect_worker is not None and self._connect_worker.isRunning():
            return

        token = self.token_input.text().strip()
        if not token:
            self.status_lbl.setStyleSheet("color: #ff453a;")
            self.status_lbl.setText("Please enter your GitHub token.")
            self.adjustSize()
            return

        self._cancelled = False
        self._set_connecting_state(True)
        self.status_lbl.setStyleSheet("color: #9c9ca4;")
        self.status_lbl.setText("Connecting to GitHub API...")
        self.adjustSize()

        worker = _GitHubConnectWorker(
            github_client=self.github_client,
            token=token,
            create_repo=self.chk_create_repo.isChecked(),
            parent=self,
        )
        worker.progress.connect(self._on_connect_progress)
        worker.completed.connect(lambda ok, user, msg, url: self._on_connect_finished(token, ok, user, msg, url))
        worker.finished.connect(worker.deleteLater)
        self._connect_worker = worker
        worker.start()

    def _on_connect_progress(self, status_text: str) -> None:
        """Update status text emitted during repository setup."""
        if not self._cancelled:
            self.status_lbl.setText(status_text)

    def _on_connect_finished(
        self,
        token: str,
        ok: bool,
        user: Optional[GitHubUser],
        msg: str,
        repo_url: str,
    ) -> None:
        """Handle completion of background GitHub verification and repo setup."""
        if self._connect_worker is not None:
            self._connect_worker.wait()
            self._connect_worker = None
        self._set_connecting_state(False)
        if self._cancelled:
            return

        if not ok or user is None:
            self.status_lbl.setStyleSheet("color: #ff453a;")
            if "expired" in msg.lower() or "invalid" in msg.lower() or "401" in msg.lower():
                self.status_lbl.setText("GitHub token is invalid or expired. Please generate a new token above.")
            else:
                self.status_lbl.setText(f"Error: {msg}")
            self.adjustSize()
            return

        self.authenticated_token = token
        self.authenticated_user = user
        if repo_url:
            self.created_repo_url = repo_url

        self.github_client.save_token(token=token, login=user.login, repo_url=repo_url)
        self.status_lbl.setStyleSheet("color: #30d158;")
        self.status_lbl.setText(f"Successfully connected as @{user.login}!")
        self.accept()

    def reject(self) -> None:
        """Stop spinner and wait cleanly for worker when user closes dialog."""
        self._cancelled = True
        self._spinner_timer.stop()
        if self._connect_worker is not None and self._connect_worker.isRunning():
            self._connect_worker.wait(2000)
        self._connect_worker = None
        super().reject()

    @classmethod
    def execute(cls, parent: Optional[QWidget] = None) -> Tuple[bool, Optional[str], Optional[str]]:
        """Launch GitHub connection dialog. Returns (accepted, token, repo_url)."""
        dlg = cls(parent=parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return (True, dlg.authenticated_token, dlg.created_repo_url)
        return (False, None, None)
