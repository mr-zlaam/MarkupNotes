"""Markdown image detection, path resolution, cached rendering, and clipboard image saving."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
import re
import shutil
from typing import List, Optional, Set, Tuple
from urllib.parse import unquote

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QTextDocument
from PyQt6.QtWidgets import QGraphicsBlurEffect, QGraphicsPixmapItem, QGraphicsScene

SUPPORTED_IMAGE_EXTENSIONS = frozenset({
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".svg",
})

# Matches standalone Markdown image lines: ![alt](path) or ![alt](<path with spaces> "title")
IMAGE_LINE_RE = re.compile(
    r'^(\s*)!\[([^\]]*)\]\(\s*(?:<([^>\n]+)>|([^\s)\n]+))(\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)\s*$'
)

# Matches Obsidian-style dimension suffix in alt text: "alt|320" or "alt|320x200" or "|320"
IMAGE_ALT_DIM_RE = re.compile(r'^(.*?)\|(\d{2,4})(?:x(\d{2,4}))?\s*$')

# Matches any Markdown image link (standalone or inline) for reference scanning
IMAGE_REF_RE = re.compile(
    r'!\[[^\]]*\]\(\s*(?:<([^>\n]+)>|([^\s)\n]+))(?:\s+(?:"[^"]*"|\'[^\']*\'))?\s*\)'
)

_NOTE_SCAN_EXTENSIONS = frozenset({".md", ".markdown", ".mdown", ".mkd"})


def parse_image_alt_dimensions(raw_alt: str) -> Tuple[str, Optional[int], Optional[int]]:
    """Parse Obsidian-style 'alt|width' or 'alt|widthxheight' into (clean_alt, width, height)."""
    m = IMAGE_ALT_DIM_RE.match(raw_alt.strip())
    if not m:
        return raw_alt.strip(), None, None
    clean_alt = m.group(1).strip()
    width = int(m.group(2))
    height = int(m.group(3)) if m.group(3) else None
    return clean_alt, width, height


def set_markdown_image_width(line: str, width: Optional[int]) -> Optional[str]:
    """Rewrite a standalone Markdown image line with a custom '|width' suffix (or reset when width is None)."""
    m = IMAGE_LINE_RE.match(line)
    if not m:
        return None
    indent = m.group(1) or ""
    raw_alt = m.group(2) or ""
    angle_src = m.group(3)
    plain_src = m.group(4)
    title_part = m.group(5) or ""

    clean_alt, _, _ = parse_image_alt_dimensions(raw_alt)
    if width is not None:
        clamped = max(80, min(2000, int(round(width))))
        new_alt = f"{clean_alt}|{clamped}" if clean_alt else f"|{clamped}"
    else:
        new_alt = clean_alt

    src_token = f"<{angle_src}>" if angle_src is not None else (plain_src or "")
    return f"{indent}![{new_alt}]({src_token}{title_part})"


@dataclass(slots=True)
class ImageRegion:
    """Represents a single-line standalone Markdown image embed in a QTextDocument."""

    start_block: int
    end_block: int
    alt_text: str
    raw_src: str
    custom_width: Optional[int] = None
    custom_height: Optional[int] = None


def find_image_regions(
    doc: QTextDocument,
    excluded_blocks: Optional[Set[int]] = None,
) -> List[ImageRegion]:
    """Scan QTextDocument for standalone Markdown image lines outside excluded blocks."""
    regions: List[ImageRegion] = []
    block = doc.firstBlock()
    while block.isValid():
        bn = block.blockNumber()
        if excluded_blocks is None or bn not in excluded_blocks:
            text = block.text()
            if "![" in text:
                m = IMAGE_LINE_RE.match(text)
                if m:
                    alt_text, custom_w, custom_h = parse_image_alt_dimensions(m.group(2) or "")
                    raw_src = (m.group(3) or m.group(4) or "").strip()
                    if raw_src:
                        regions.append(
                            ImageRegion(
                                start_block=bn,
                                end_block=bn,
                                alt_text=alt_text,
                                raw_src=raw_src,
                                custom_width=custom_w,
                                custom_height=custom_h,
                            )
                        )
        block = block.next()
    return regions


def resolve_image_path(
    raw_src: str,
    note_dir: Optional[Path] = None,
    root_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Resolve a Markdown image path relative to note_dir, root_dir, or absolute path."""
    cleaned = raw_src.strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    if lower.startswith(("http://", "https://", "data:")):
        return None

    decoded = unquote(cleaned)
    candidate = Path(decoded)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None

    if note_dir is not None:
        rel_note = note_dir / candidate
        if rel_note.is_file():
            return rel_note

    if root_dir is not None:
        rel_root = root_dir / candidate
        if rel_root.is_file():
            return rel_root

    return None


class _ImagePixmapCache:
    """Bounded LRU cache for decoded local QPixmaps keyed by (path, mtime_ns, size)."""

    def __init__(self, max_entries: int = 48) -> None:
        self._max_entries = max_entries
        self._entries: OrderedDict[Tuple[Path, int, int], QPixmap] = OrderedDict()

    def get(self, path: Optional[Path]) -> Optional[QPixmap]:
        if path is None:
            return None
        try:
            st = path.stat()
            key = (path, st.st_mtime_ns, st.st_size)
        except OSError:
            return None

        cached = self._entries.get(key)
        if cached is not None:
            self._entries.move_to_end(key)
            return cached

        pm = QPixmap(str(path))
        if pm.isNull():
            return None

        # Cap decoded backing pixmap to 1600px on longest edge to keep RAM low
        max_dim = 1600
        if pm.width() > max_dim or pm.height() > max_dim:
            pm = pm.scaled(
                max_dim,
                max_dim,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )

        self._entries[key] = pm
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
        return pm

    def clear(self) -> None:
        self._entries.clear()


_IMAGE_CACHE = _ImagePixmapCache()


def get_cached_image_pixmap(
    raw_src: str,
    note_dir: Optional[Path] = None,
    root_dir: Optional[Path] = None,
) -> Optional[QPixmap]:
    """Resolve and return a cached QPixmap for a Markdown image reference, or None."""
    resolved = resolve_image_path(raw_src, note_dir=note_dir, root_dir=root_dir)
    return _IMAGE_CACHE.get(resolved)


def get_image_card_dimensions(
    pixmap: Optional[QPixmap],
    avail_w: float,
    ui_scale: float = 1.0,
    custom_width: Optional[float] = None,
    custom_height: Optional[float] = None,
) -> Tuple[float, float]:
    """Compute logical (width, height) for rendering an image preview card."""
    max_w = max(180.0, min(avail_w, round(680.0 * ui_scale)))
    max_h = round(460.0 * ui_scale)

    if pixmap is None or pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
        return min(max_w, round(360.0 * ui_scale)), round(48.0 * ui_scale)

    pw = float(pixmap.width())
    ph = float(pixmap.height())

    if custom_width is not None and custom_width > 0:
        min_w = round(80.0 * ui_scale)
        target_w = max(float(min_w), min(avail_w, float(custom_width) * ui_scale))
        if custom_height is not None and custom_height > 0:
            target_h = max(round(36.0 * ui_scale), float(custom_height) * ui_scale)
        else:
            target_h = max(round(36.0 * ui_scale), target_w * (ph / pw))
        return float(round(target_w)), float(round(target_h))

    scale = 1.0
    if pw > max_w:
        scale = min(scale, max_w / pw)
    if ph * scale > max_h:
        scale = min(scale, max_h / ph)

    w = max(round(48.0 * ui_scale), round(pw * scale))
    h = max(round(36.0 * ui_scale), round(ph * scale))
    return float(w), float(h)


def render_image_card(
    painter: QPainter,
    rect: QRectF,
    pixmap: Optional[QPixmap],
    alt_text: str,
    raw_src: str,
    ui_scale: float = 1.0,
    show_resize_handle: bool = False,
    active_width_badge: Optional[int] = None,
) -> None:
    """Paint a crisp rounded image preview, optional right-edge resize handle, or missing placeholder."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    radius = round(8.0 * ui_scale, 1)
    clip_path = QPainterPath()
    clip_path.addRoundedRect(rect, radius, radius)

    if pixmap is not None and not pixmap.isNull():
        painter.setClipPath(clip_path)
        painter.drawPixmap(rect, pixmap, QRectF(0.0, 0.0, float(pixmap.width()), float(pixmap.height())))
        painter.setClipping(False)
        painter.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, radius, radius)

        if show_resize_handle and rect.height() >= 32.0:
            handle_w = round(5.0 * ui_scale, 1)
            handle_h = min(rect.height() * 0.45, round(42.0 * ui_scale, 1))
            handle_h = max(round(18.0 * ui_scale, 1), handle_h)
            hx = rect.right() - handle_w - round(5.0 * ui_scale, 1)
            hy = rect.top() + (rect.height() - handle_h) / 2.0
            h_rect = QRectF(hx, hy, handle_w, handle_h)
            painter.setPen(QPen(QColor(255, 255, 255, 190), 1.0))
            painter.setBrush(QColor(20, 20, 24, 200))
            painter.drawRoundedRect(h_rect, handle_w / 2.0, handle_w / 2.0)

        if active_width_badge is not None:
            badge_text = f"{active_width_badge} px"
            badge_font = QFont(painter.font())
            badge_font.setPointSize(max(8, int(round(9 * ui_scale))))
            badge_font.setBold(True)
            painter.setFont(badge_font)
            fm = painter.fontMetrics()
            bw = fm.horizontalAdvance(badge_text) + round(14.0 * ui_scale)
            bh = fm.height() + round(6.0 * ui_scale)
            bx = max(rect.left() + 6.0, rect.right() - bw - round(8.0 * ui_scale))
            by = max(rect.top() + 6.0, rect.bottom() - bh - round(8.0 * ui_scale))
            b_rect = QRectF(bx, by, float(bw), float(bh))
            painter.setPen(QPen(QColor(255, 255, 255, 45), 1.0))
            painter.setBrush(QColor(18, 18, 22, 220))
            painter.drawRoundedRect(b_rect, round(5.0 * ui_scale, 1), round(5.0 * ui_scale, 1))
            painter.setPen(QColor("#f5f5f7"))
            painter.drawText(b_rect, int(Qt.AlignmentFlag.AlignCenter), badge_text)
    else:
        painter.setPen(QPen(QColor("#3a3a40"), 1.0))
        painter.setBrush(QColor(36, 36, 40, 220))
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(QColor("#8e8e93"))
        font = QFont(painter.font())
        font.setPointSize(max(9, int(round(10 * ui_scale))))
        painter.setFont(font)
        label = f"Image not found: {alt_text or raw_src}"
        painter.drawText(
            rect.adjusted(12.0, 0.0, -12.0, 0.0),
            int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
            label,
        )

    painter.restore()


def save_pasted_image(image: QImage, note_dir: Path) -> Optional[str]:
    """Save a clipboard QImage into `<note_dir>/images/` and return its relative Markdown path."""
    if image.isNull():
        return None
    images_dir = note_dir / "images"
    try:
        images_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        candidate = images_dir / f"pasted-{stamp}.png"
        counter = 1
        while candidate.exists():
            candidate = images_dir / f"pasted-{stamp}-{counter}.png"
            counter += 1
        if not image.save(str(candidate), "PNG"):
            return None
        return f"images/{candidate.name}"
    except (PermissionError, OSError):
        return None


def copy_pasted_image_file(src_file: Path, note_dir: Path) -> Optional[str]:
    """Copy a local image file into `<note_dir>/images/` and return its relative Markdown path."""
    if not src_file.is_file() or src_file.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        return None
    images_dir = note_dir / "images"
    try:
        images_dir.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^a-zA-Z0-9._-]+", "-", src_file.stem).strip("-") or "image"
        ext = src_file.suffix.lower()
        candidate = images_dir / f"{safe_stem}{ext}"
        counter = 1
        while candidate.exists():
            candidate = images_dir / f"{safe_stem}-{counter}{ext}"
            counter += 1
        shutil.copy2(src_file, candidate)
        return f"images/{candidate.name}"
    except (PermissionError, OSError):
        return None


def load_full_image(
    raw_src: str,
    note_dir: Optional[Path] = None,
    root_dir: Optional[Path] = None,
) -> Optional[QImage]:
    """Load the full-resolution local QImage for previewing or copying to the clipboard."""
    resolved = resolve_image_path(raw_src, note_dir=note_dir, root_dir=root_dir)
    if resolved is None:
        return None
    img = QImage(str(resolved))
    if img.isNull():
        return None
    return img


def blur_pixmap(pixmap: QPixmap, radius: float = 18.0, downscale: int = 4) -> QPixmap:
    """Return a smoothly blurred copy of a QPixmap using fast downscaled QGraphicsBlurEffect."""
    if pixmap.isNull() or pixmap.width() <= 0 or pixmap.height() <= 0:
        return pixmap

    factor = max(1, int(downscale))
    if factor > 1 and pixmap.width() >= factor * 8 and pixmap.height() >= factor * 8:
        work_pm = pixmap.scaled(
            max(1, pixmap.width() // factor),
            max(1, pixmap.height() // factor),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        eff_radius = max(1.0, radius / float(factor))
    else:
        work_pm = pixmap
        eff_radius = radius

    scene = QGraphicsScene()
    item = QGraphicsPixmapItem(work_pm)
    effect = QGraphicsBlurEffect()
    effect.setBlurRadius(eff_radius)
    effect.setBlurHints(QGraphicsBlurEffect.BlurHint.PerformanceHint)
    item.setGraphicsEffect(effect)
    scene.addItem(item)

    result = QPixmap(work_pm.size())
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    try:
        scene.render(
            painter,
            QRectF(0.0, 0.0, float(work_pm.width()), float(work_pm.height())),
            QRectF(0.0, 0.0, float(work_pm.width()), float(work_pm.height())),
        )
    finally:
        painter.end()
    return result


def capture_blurred_backdrop(
    widget,
    *,
    radius: float = 24.0,
    scrim_alpha: Optional[int] = None,
) -> Optional[QPixmap]:
    """Capture a widget snapshot and return a fast downscaled blurred frosted-glass backdrop."""
    if widget is None or widget.width() <= 0 or widget.height() <= 0:
        return None
    pm = widget.grab()
    if pm.isNull():
        return None
    blurred = blur_pixmap(pm, radius=radius, downscale=4)
    from ui.theme import get_active_palette

    pal = get_active_palette()
    alpha = pal.scrim_alpha if scrim_alpha is None else scrim_alpha
    if alpha > 0:
        r, g, b = pal.scrim_rgb
        painter = QPainter(blurred)
        try:
            painter.fillRect(blurred.rect(), QColor(r, g, b, alpha))
        finally:
            painter.end()
    return blurred


def extract_local_image_refs(markdown_text: str) -> Set[str]:
    """Extract normalized relative local image paths referenced in Markdown text."""
    refs: Set[str] = set()
    if "![" not in markdown_text:
        return refs
    for match in IMAGE_REF_RE.finditer(markdown_text):
        raw_src = (match.group(1) or match.group(2) or "").strip()
        if not raw_src:
            continue
        lower = raw_src.lower()
        if lower.startswith(("http://", "https://", "data:")):
            continue
        decoded = unquote(raw_src).replace("\\", "/")
        if decoded.startswith("./"):
            decoded = decoded[2:]
        if decoded:
            refs.add(decoded)
    return refs


def cleanup_orphaned_images(
    note_path: Path,
    removed_refs: Set[str],
    trash_root: Optional[Path] = None,
) -> List[Path]:
    """Move unreferenced image files removed from `note_path` out of `<note_dir>/images/` into `.trash`.

    Only files strictly inside `<note_dir>/images/` that are no longer referenced by any
    Markdown note in `<note_dir>` are removed. Returns the list of original paths cleaned up.
    """
    if not removed_refs:
        return []

    note_dir = note_path.parent
    images_dir = note_dir / "images"
    if not images_dir.is_dir():
        return []

    try:
        resolved_images_dir = images_dir.resolve()
    except OSError:
        return []

    # Resolve candidate files strictly inside <note_dir>/images/
    candidates: List[Path] = []
    seen_resolved: Set[Path] = set()
    for ref in removed_refs:
        raw_candidate = Path(ref)
        if raw_candidate.is_absolute():
            continue
        full_candidate = note_dir / raw_candidate
        try:
            resolved = full_candidate.resolve()
        except OSError:
            continue
        if resolved in seen_resolved:
            continue
        if resolved_images_dir not in resolved.parents:
            continue
        if resolved.is_file():
            seen_resolved.add(resolved)
            candidates.append(resolved)

    if not candidates:
        return []

    # Collect all local image targets still referenced by ANY Markdown note in note_dir
    referenced_resolved: Set[Path] = set()
    try:
        sibling_entries = list(note_dir.iterdir())
    except OSError:
        return []

    for entry in sibling_entries:
        if not entry.is_file() or entry.suffix.lower() not in _NOTE_SCAN_EXTENSIONS:
            continue
        try:
            content = entry.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for ref in extract_local_image_refs(content):
            p = Path(ref)
            if p.is_absolute():
                continue
            try:
                referenced_resolved.add((note_dir / p).resolve())
            except OSError:
                continue

    cleaned: List[Path] = []
    trash_images_dir = (trash_root / ".trash" / "images") if trash_root is not None else None

    for candidate in candidates:
        if candidate in referenced_resolved:
            continue
        try:
            if trash_images_dir is not None:
                trash_images_dir.mkdir(parents=True, exist_ok=True)
                dest = trash_images_dir / candidate.name
                counter = 1
                while dest.exists():
                    dest = trash_images_dir / f"{candidate.stem}_{counter}{candidate.suffix}"
                    counter += 1
                shutil.move(str(candidate), str(dest))
            else:
                candidate.unlink()
            cleaned.append(candidate)
        except OSError:
            continue

    # Remove empty images/ directory if all images inside it were cleaned up
    if cleaned:
        try:
            if images_dir.is_dir() and not any(images_dir.iterdir()):
                images_dir.rmdir()
        except OSError:
            pass

    return cleaned
