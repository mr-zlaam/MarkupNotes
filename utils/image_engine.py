"""Markdown image detection, path resolution, cached rendering, and clipboard image saving."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import shutil
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import unquote, urlparse
import urllib.error
import urllib.request

from PyQt6.QtCore import QObject, QRectF, QRunnable, Qt, QThreadPool, pyqtSignal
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


def is_remote_image_url(raw_src: str) -> bool:
    """Return True if raw_src is an http:// or https:// image URL."""
    lower = raw_src.strip().lower()
    return lower.startswith(("http://", "https://"))


def _scale_pixmap_for_cache(pm: QPixmap, max_dim: int = 1600) -> QPixmap:
    """Downscale oversized pixmaps so cached backing stores stay memory-bounded."""
    if pm.width() > max_dim or pm.height() > max_dim:
        return pm.scaled(
            max_dim,
            max_dim,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return pm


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

        pm = _scale_pixmap_for_cache(pm)

        self._entries[key] = pm
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
        return pm

    def clear(self) -> None:
        self._entries.clear()


_IMAGE_CACHE = _ImagePixmapCache()

_MAX_REMOTE_IMAGE_BYTES = 20 * 1024 * 1024


class RemoteImageLoadSignals(QObject):
    """Signals emitted when an asynchronous remote image fetch completes."""

    loaded = pyqtSignal(str, str, bool)  # url, cache_file_path, ok


class RemoteImageWorker(QRunnable):
    """Background QRunnable that downloads a remote image URL into the disk cache."""

    def __init__(self, url: str, cache_path: Path, signals: RemoteImageLoadSignals) -> None:
        super().__init__()
        self.url = url
        self.cache_path = cache_path
        self.signals = signals

    def run(self) -> None:
        ok = False
        tmp_path = self.cache_path.with_suffix(".tmp")
        try:
            req = urllib.request.Request(
                self.url,
                headers={"User-Agent": "Mozilla/5.0 (MarkupNotes/1.0)"},
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = resp.read(_MAX_REMOTE_IMAGE_BYTES + 1)
                if data and len(data) <= _MAX_REMOTE_IMAGE_BYTES:
                    self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                    with open(tmp_path, "wb") as f:
                        f.write(data)
                    os.replace(tmp_path, self.cache_path)
                    ok = True
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError, ValueError):
            ok = False
        finally:
            if not ok and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

        try:
            self.signals.loaded.emit(self.url, str(self.cache_path) if ok else "", ok)
        except RuntimeError:
            pass


class RemoteImageCacheManager(QObject):
    """Manages disk + LRU memory caching and async fetching for http(s) images."""

    image_ready = pyqtSignal(str)
    _instance: Optional["RemoteImageCacheManager"] = None

    @classmethod
    def instance(cls) -> "RemoteImageCacheManager":
        if cls._instance is None:
            cls._instance = RemoteImageCacheManager()
        return cls._instance

    def __init__(self, cache_dir: Optional[Path] = None) -> None:
        super().__init__()
        self.cache_dir = cache_dir or (Path.home() / ".cache" / "markup-notes" / "images")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._max_entries = 48
        self._entries: OrderedDict[str, QPixmap] = OrderedDict()
        self._pending: Set[str] = set()
        self._failed: Set[str] = set()
        self.signals = RemoteImageLoadSignals()
        self.signals.loaded.connect(self._on_loaded)

    def _cache_path_for_url(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        ext = Path(urlparse(url).path).suffix.lower()
        if ext not in SUPPORTED_IMAGE_EXTENSIONS:
            ext = ".img"
        return self.cache_dir / f"{digest}{ext}"

    def _store_pixmap(self, url: str, pm: QPixmap) -> QPixmap:
        pm = _scale_pixmap_for_cache(pm)
        self._entries[url] = pm
        self._entries.move_to_end(url)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)
        return pm

    def _on_loaded(self, url: str, cache_path_str: str, ok: bool) -> None:
        self._pending.discard(url)
        if ok and cache_path_str:
            pm = QPixmap(cache_path_str)
            if not pm.isNull():
                self._failed.discard(url)
                self._store_pixmap(url, pm)
                self.image_ready.emit(url)
                return
            try:
                Path(cache_path_str).unlink(missing_ok=True)
            except OSError:
                pass
        self._failed.add(url)
        self.image_ready.emit(url)

    def get_status(self, url: str) -> str:
        """Return 'ready', 'loading', or 'failed' for a remote image URL."""
        cleaned = url.strip()
        if cleaned in self._entries:
            return "ready"
        if cleaned in self._pending:
            return "loading"
        if cleaned in self._failed:
            return "failed"
        return "loading"

    def get_image(self, url: str) -> Optional[QPixmap]:
        """Return cached QPixmap for url if available, or trigger an async fetch."""
        cleaned = url.strip()
        if not is_remote_image_url(cleaned):
            return None

        cached = self._entries.get(cleaned)
        if cached is not None:
            self._entries.move_to_end(cleaned)
            return cached

        cache_path = self._cache_path_for_url(cleaned)
        if cache_path.is_file():
            pm = QPixmap(str(cache_path))
            if not pm.isNull():
                return self._store_pixmap(cleaned, pm)
            try:
                cache_path.unlink()
            except OSError:
                pass

        if cleaned not in self._pending and cleaned not in self._failed:
            self._pending.add(cleaned)
            worker = RemoteImageWorker(cleaned, cache_path, self.signals)
            QThreadPool.globalInstance().start(worker)
        return None

    def get_full_image(self, url: str) -> Optional[QImage]:
        """Load the full-resolution cached QImage for a remote URL if downloaded."""
        cleaned = url.strip()
        if not is_remote_image_url(cleaned):
            return None
        cache_path = self._cache_path_for_url(cleaned)
        if cache_path.is_file():
            img = QImage(str(cache_path))
            if not img.isNull():
                return img
        return None

    def clear(self) -> None:
        self._entries.clear()
        self._pending.clear()
        self._failed.clear()


def get_cached_image_pixmap(
    raw_src: str,
    note_dir: Optional[Path] = None,
    root_dir: Optional[Path] = None,
) -> Optional[QPixmap]:
    """Resolve and return a cached QPixmap for a local or remote Markdown image reference."""
    cleaned = raw_src.strip()
    if is_remote_image_url(cleaned):
        return RemoteImageCacheManager.instance().get_image(cleaned)
    resolved = resolve_image_path(cleaned, note_dir=note_dir, root_dir=root_dir)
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
        from ui.theme import get_active_palette
        pal = get_active_palette()
        painter.setPen(QPen(QColor(pal.border_default), 1.0))
        painter.setBrush(QColor(pal.code_card_bg))
        painter.drawRoundedRect(rect, radius, radius)
        painter.setPen(QColor(pal.text_muted))
        font = QFont(painter.font())
        font.setPointSize(max(9, int(round(10 * ui_scale))))
        painter.setFont(font)
        target_label = alt_text or raw_src
        if is_remote_image_url(raw_src):
            status = RemoteImageCacheManager.instance().get_status(raw_src)
            if status == "failed":
                label = f"Failed to load image: {target_label}"
            else:
                label = f"Loading image: {target_label}"
        else:
            label = f"Image not found: {target_label}"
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
    """Load the full-resolution QImage (local or cached remote) for previewing or copying."""
    cleaned = raw_src.strip()
    if is_remote_image_url(cleaned):
        return RemoteImageCacheManager.instance().get_full_image(cleaned)
    resolved = resolve_image_path(cleaned, note_dir=note_dir, root_dir=root_dir)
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
