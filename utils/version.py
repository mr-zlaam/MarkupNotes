"""Dynamic application version resolution from Flatpak AppStream metadata and project config."""

from __future__ import annotations

from importlib import metadata
from pathlib import Path
import re
import sys
from typing import Optional
import xml.etree.ElementTree as ET

FLATPAK_APP_ID = "io.github.mr_zlaam.MarkupNotes"
FALLBACK_VERSION = "0.7.1"
_PYPROJECT_VERSION_RE = re.compile(r'^\s*version\s*=\s*["\']([^"\']+)["\']', re.MULTILINE)


def _read_version_from_metainfo(xml_path: Path) -> Optional[str]:
    """Return the latest <release version='...'> string from an AppStream metainfo XML file."""
    if not xml_path.is_file():
        return None
    try:
        tree = ET.parse(xml_path)
        root = tree.getroot()
        for rel in root.findall(".//releases/release"):
            ver = (rel.attrib.get("version") or "").strip()
            if ver:
                return ver
    except (ET.ParseError, OSError):
        return None
    return None


def _read_version_from_pyproject(pyproject_path: Path) -> Optional[str]:
    """Return project.version from pyproject.toml if present (Python 3.10 compatible)."""
    if not pyproject_path.is_file():
        return None
    try:
        import tomllib  # Python 3.11+
    except ModuleNotFoundError:
        try:
            text = pyproject_path.read_text(encoding="utf-8")
        except OSError:
            return None
        match = _PYPROJECT_VERSION_RE.search(text)
        return match.group(1).strip() if match else None
    try:
        with pyproject_path.open("rb") as fh:
            data = tomllib.load(fh)
        ver = str(data.get("project", {}).get("version", "")).strip()
        return ver or None
    except (tomllib.TOMLDecodeError, OSError):
        return None


def get_app_version(base_dir: Optional[Path] = None) -> str:
    """Resolve the current application version dynamically (Flatpak metainfo -> pyproject -> package)."""
    if base_dir is not None:
        root_dir = base_dir
    elif getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        root_dir = Path(getattr(sys, "_MEIPASS"))
    else:
        root_dir = Path(__file__).resolve().parent.parent

    metainfo_candidates = [
        Path(f"/app/share/metainfo/{FLATPAK_APP_ID}.metainfo.xml"),
        root_dir / "flatpak" / f"{FLATPAK_APP_ID}.metainfo.xml",
    ]
    for candidate in metainfo_candidates:
        ver = _read_version_from_metainfo(candidate)
        if ver:
            return ver

    py_ver = _read_version_from_pyproject(root_dir / "pyproject.toml")
    if py_ver:
        return py_ver

    try:
        pkg_ver = metadata.version("markup-notes").strip()
        if pkg_ver:
            return pkg_ver
    except metadata.PackageNotFoundError:
        pass

    return FALLBACK_VERSION
