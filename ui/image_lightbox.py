"""Full-window blurred lightbox overlay for inspecting and copying Markdown images."""

from __future__ import annotations

from typing import Optional

from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from utils.icons import create_close_icon, create_copy_icon
from utils.image_engine import blur_pixmap


class ImageLightboxOverlay(QWidget):
    """Modal-like overlay covering the main window to preview an image over a blurred backdrop."""

    closed = pyqtSignal()

    def __init__(
        self,
        image: QImage,
        parent: QWidget,
        title: str = "",
    ) -> None:
        super().__init__(parent=parent)
        self._image: QImage = image
        self._pixmap: QPixmap = QPixmap.fromImage(image)
        self._title: str = title
        self._blurred_bg: Optional[QPixmap] = None
        self._image_rect: QRectF = QRectF()

        self.setObjectName("ImageLightboxOverlay")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)
        self.setMouseTracking(True)

        # Capture & blur the parent window before showing the overlay
        if parent is not None and parent.width() > 0 and parent.height() > 0:
            self.setGeometry(parent.rect())
            snapshot = parent.grab()
            if not snapshot.isNull():
                self._blurred_bg = blur_pixmap(snapshot, radius=18.0)
            parent.installEventFilter(self)

        # Floating top-right action bar (Copy Image + Close)
        self._toolbar = QWidget(parent=self)
        self._toolbar.setObjectName("LightboxToolbar")
        self._toolbar.setStyleSheet(
            """
            QWidget#LightboxToolbar {
                background-color: rgba(24, 24, 28, 225);
                border: 1px solid rgba(255, 255, 255, 32);
                border-radius: 10px;
            }
            QPushButton#LightboxCopyBtn {
                background-color: transparent;
                color: #f0f0f5;
                border: none;
                border-radius: 7px;
                padding: 6px 12px;
                font-size: 12px;
                font-weight: 500;
            }
            QPushButton#LightboxCopyBtn:hover {
                background-color: rgba(255, 255, 255, 20);
            }
            QPushButton#LightboxCloseBtn {
                background-color: transparent;
                border: none;
                border-radius: 7px;
                padding: 6px;
            }
            QPushButton#LightboxCloseBtn:hover {
                background-color: rgba(255, 69, 58, 55);
            }
            """
        )
        tb_layout = QHBoxLayout(self._toolbar)
        tb_layout.setContentsMargins(6, 5, 6, 5)
        tb_layout.setSpacing(4)

        self.copy_btn = QPushButton("Copy Image", parent=self._toolbar)
        self.copy_btn.setObjectName("LightboxCopyBtn")
        self.copy_btn.setIcon(create_copy_icon("#e5e5ea", size=14))
        self.copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_btn.clicked.connect(self.copy_image_to_clipboard)
        tb_layout.addWidget(self.copy_btn)

        self.close_btn = QPushButton(parent=self._toolbar)
        self.close_btn.setObjectName("LightboxCloseBtn")
        self.close_btn.setIcon(create_close_icon("#e5e5ea", size=14))
        self.close_btn.setToolTip("Close (Esc)")
        self.close_btn.setFixedSize(28, 28)
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.clicked.connect(self.dismiss)
        tb_layout.addWidget(self.close_btn)

        self._reset_copy_timer = QTimer(self)
        self._reset_copy_timer.setSingleShot(True)
        self._reset_copy_timer.setInterval(1400)
        self._reset_copy_timer.timeout.connect(self._reset_copy_button_label)

        self._layout_controls()

    def _layout_controls(self) -> None:
        """Position the floating toolbar in the top-right corner."""
        self._toolbar.adjustSize()
        margin = 18
        x = max(margin, self.width() - self._toolbar.width() - margin)
        self._toolbar.move(x, margin)
        self._toolbar.raise_()

    def _reset_copy_button_label(self) -> None:
        """Restore the Copy Image button label after brief feedback."""
        self.copy_btn.setText("Copy Image")
        self._layout_controls()

    def copy_image_to_clipboard(self) -> bool:
        """Copy the raw full-resolution QImage to the system clipboard."""
        clipboard = QApplication.clipboard()
        if clipboard is None or self._image.isNull():
            return False
        clipboard.setImage(self._image)
        self.copy_btn.setText("Copied")
        self._layout_controls()
        self._reset_copy_timer.start()
        return True

    def dismiss(self) -> None:
        """Close the lightbox overlay and detach parent event filter."""
        parent = self.parentWidget()
        if parent is not None:
            parent.removeEventFilter(self)
        self._reset_copy_timer.stop()
        self.hide()
        self.closed.emit()
        self.deleteLater()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        """Keep the overlay sized to its parent window when resized."""
        if watched is self.parentWidget() and event.type() == QEvent.Type.Resize:
            parent = self.parentWidget()
            if parent is not None:
                self.setGeometry(parent.rect())
                self._layout_controls()
                self.update()
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """Dismiss on Escape or copy image on Ctrl+C."""
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
            return
        if (
            event.key() == Qt.Key.Key_C
            and bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
        ):
            self.copy_image_to_clipboard()
            event.accept()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        """Dismiss when clicking on the blurred backdrop outside the image."""
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._image_rect.contains(event.position()):
                self.dismiss()
                event.accept()
                return
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        """Paint the blurred backdrop, dark scrim, and centered full-resolution image."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        full_rect = QRectF(self.rect())

        # 1. Blurred window backdrop + dark translucent scrim
        if self._blurred_bg is not None and not self._blurred_bg.isNull():
            painter.drawPixmap(full_rect, self._blurred_bg, QRectF(self._blurred_bg.rect()))
            painter.fillRect(full_rect, QColor(10, 10, 14, 175))
        else:
            painter.fillRect(full_rect, QColor(10, 10, 14, 215))

        # 2. Centered scaled full-resolution image (up to 88% width x 84% height)
        if not self._pixmap.isNull() and self._pixmap.width() > 0 and self._pixmap.height() > 0:
            max_w = max(120.0, full_rect.width() * 0.88)
            max_h = max(120.0, full_rect.height() * 0.82)
            pw = float(self._pixmap.width())
            ph = float(self._pixmap.height())
            scale = min(1.0, max_w / pw, max_h / ph)
            # Upscale very small images gently only up to 1.0x so they stay crisp
            draw_w = pw * scale
            draw_h = ph * scale
            left = (full_rect.width() - draw_w) / 2.0
            top = (full_rect.height() - draw_h) / 2.0 + 12.0
            self._image_rect = QRectF(left, top, draw_w, draw_h)

            radius = 10.0
            # Subtle shadow frame behind image
            shadow_rect = self._image_rect.adjusted(-2.0, -2.0, 2.0, 4.0)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 110))
            painter.drawRoundedRect(shadow_rect, radius + 2.0, radius + 2.0)

            clip_path = QPainterPath()
            clip_path.addRoundedRect(self._image_rect, radius, radius)
            painter.save()
            painter.setClipPath(clip_path)
            painter.drawPixmap(
                self._image_rect,
                self._pixmap,
                QRectF(0.0, 0.0, pw, ph),
            )
            painter.restore()

            painter.setPen(QPen(QColor(255, 255, 255, 42), 1.0))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(self._image_rect, radius, radius)
        else:
            self._image_rect = QRectF()

        painter.end()
