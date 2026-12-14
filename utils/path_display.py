"""Path display helpers for editor tab disambiguation and breadcrumb navigation."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple


def _resolve_safe(path: Path) -> Path:
    """Resolve a Path safely without raising on broken symlinks or OS errors."""
    try:
        return path.resolve()
    except OSError:
        return path


def _relative_parent_parts(path: Path, root_dir: Optional[Path]) -> Tuple[bool, Tuple[str, ...]]:
    """Return (is_at_root, parent_parts) relative to root_dir when inside the vault."""
    resolved_path = _resolve_safe(path)
    parent = resolved_path.parent

    if root_dir is not None:
        resolved_root = _resolve_safe(root_dir)
        if parent == resolved_root:
            return True, ()
        try:
            rel = parent.relative_to(resolved_root)
            return False, tuple(part for part in rel.parts if part and part != ".")
        except ValueError:
            pass

    parts = tuple(part for part in parent.parts if part and part not in ("/", "\\"))
    return False, parts


def compute_tab_disambiguations(
    entries: Sequence[Tuple[Path, str]],
    root_dir: Optional[Path] = None,
) -> List[str]:
    """Return shortest unique parent-folder hints for tabs sharing the same title.

    Unique tab titles receive ``""``. Duplicate titles receive the shortest
    distinct trailing parent path (or ``"./"`` when located directly in
    ``root_dir``), matching VS Code's tab disambiguation behavior.
    """
    hints: List[str] = [""] * len(entries)
    groups: Dict[str, List[int]] = {}
    for idx, (_path, title) in enumerate(entries):
        key = title.casefold()
        groups.setdefault(key, []).append(idx)

    for indices in groups.values():
        if len(indices) <= 1:
            continue

        resolved_paths = {_resolve_safe(entries[i][0]) for i in indices}
        if len(resolved_paths) <= 1:
            continue

        meta: Dict[int, Tuple[bool, Tuple[str, ...]]] = {
            i: _relative_parent_parts(entries[i][0], root_dir) for i in indices
        }
        max_depth = max((len(parts) for _at_root, parts in meta.values()), default=0)

        for depth in range(1, max(1, max_depth) + 1):
            candidates: Dict[int, str] = {}
            counts: Dict[str, int] = {}
            for i in indices:
                at_root, parts = meta[i]
                if at_root or not parts:
                    cand = "./"
                else:
                    cand = "/".join(parts[-depth:])
                candidates[i] = cand
                counts[cand] = counts.get(cand, 0) + 1

            all_distinct = all(counts[candidates[i]] == 1 for i in indices)
            if all_distinct or depth >= max_depth:
                for i in indices:
                    hints[i] = candidates[i]
                break

    return hints


def build_breadcrumb_segments(
    note_path: Optional[Path],
    root_dir: Optional[Path] = None,
) -> List[Tuple[str, Path]]:
    """Return ordered ``(label, path)`` segments from vault root to ``note_path``."""
    if note_path is None:
        return []

    resolved_note = _resolve_safe(note_path)
    segments: List[Tuple[str, Path]] = []

    if root_dir is not None:
        resolved_root = _resolve_safe(root_dir)
        try:
            rel = resolved_note.relative_to(resolved_root)
            root_label = resolved_root.name or str(resolved_root)
            segments.append((root_label, resolved_root))
            cur = resolved_root
            for part in rel.parts[:-1]:
                cur = cur / part
                segments.append((part, cur))
            segments.append((note_path.name, note_path))
            return segments
        except ValueError:
            pass

    parent = note_path.parent
    if parent and str(parent) not in ("", "."):
        segments.append((parent.name or str(parent), parent))
    segments.append((note_path.name, note_path))
    return segments
