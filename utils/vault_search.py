"""Fast full-text vault search powered by ripgrep (rg) with a streaming pure-Python fallback."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from typing import Callable, List, Optional, Set, Tuple

from PyQt6.QtCore import QObject, QRunnable, pyqtSignal

from utils.paths import MARKDOWN_NOTE_EXTENSIONS

_IGNORED_DIR_NAMES = frozenset({".git", ".trash", ".markup-notes", "images"})


@dataclass(slots=True)
class SearchMatch:
    """A single line match from a global vault full-text search."""

    path: Path
    rel_path: str
    note_title: str
    line_number: int  # 1-based line number
    column: int       # 0-based character offset in line
    match_len: int    # character length of matched substring
    line_text: str


def find_ripgrep_binary() -> Optional[str]:
    """Return the path to the `rg` executable if available (bundled in Flatpak or host PATH)."""
    return shutil.which("rg")


def _relative_folder_label(root_dir: Path, file_path: Path) -> str:
    """Return a clean vault-relative folder/file label for display."""
    try:
        rel = file_path.resolve().relative_to(root_dir.resolve())
        return rel.as_posix()
    except (OSError, ValueError):
        return file_path.name


def _byte_offset_to_char_offset(text: str, byte_offset: int) -> int:
    """Convert a UTF-8 byte offset from ripgrep JSON output into a Python str character index."""
    if byte_offset <= 0:
        return 0
    raw = text.encode("utf-8", errors="ignore")
    return len(raw[:byte_offset].decode("utf-8", errors="ignore"))


def search_vault_with_rg(
    root_dir: Path,
    query: str,
    *,
    case_sensitive: bool = False,
    use_regex: bool = False,
    max_results: int = 200,
    max_per_file: int = 20,
    rg_bin: Optional[str] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[List[SearchMatch], Optional[str]]:
    """Run ripgrep (`rg --json`) across all Markdown notes in `root_dir`."""
    exe = rg_bin or find_ripgrep_binary()
    if not exe:
        return [], "ripgrep not available"
    if not query or not root_dir.is_dir():
        return [], None

    cmd = [
        exe,
        "--json",
        "--no-config",
        "--no-heading",
        "--max-count",
        str(max_per_file),
        "--glob",
        "*.md",
        "--glob",
        "*.markdown",
        "--glob",
        "*.mdown",
        "--glob",
        "*.mkd",
        "--glob",
        "!.git/**",
        "--glob",
        "!.trash/**",
        "--glob",
        "!.markup-notes/**",
        "--glob",
        "!**/images/**",
    ]
    if not case_sensitive:
        cmd.append("--ignore-case")
    if not use_regex:
        cmd.append("--fixed-strings")
    cmd.extend(["--", query, str(root_dir)])

    matches: List[SearchMatch] = []
    try:
        with subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as proc:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if cancel_check is not None and cancel_check():
                    proc.terminate()
                    break
                raw_line = raw_line.strip()
                if not raw_line:
                    continue
                try:
                    payload = json.loads(raw_line)
                except json.JSONDecodeError:
                    continue
                if payload.get("type") != "match":
                    continue
                data = payload.get("data", {})
                path_obj = data.get("path", {})
                path_str = path_obj.get("text")
                if not path_str:
                    continue
                file_path = Path(path_str)
                if not file_path.is_absolute():
                    file_path = (root_dir / file_path).resolve()

                line_num = int(data.get("line_number", 1))
                lines_obj = data.get("lines", {})
                line_text = (lines_obj.get("text") or "").rstrip("\r\n")
                submatches = data.get("submatches") or []
                if submatches:
                    first_sub = submatches[0]
                    byte_start = int(first_sub.get("start", 0))
                    byte_end = int(first_sub.get("end", byte_start))
                    col = _byte_offset_to_char_offset(line_text, byte_start)
                    end_col = _byte_offset_to_char_offset(line_text, byte_end)
                    match_len = max(1, end_col - col)
                else:
                    col = 0
                    match_len = len(query)

                matches.append(
                    SearchMatch(
                        path=file_path,
                        rel_path=_relative_folder_label(root_dir, file_path),
                        note_title=file_path.stem,
                        line_number=line_num,
                        column=col,
                        match_len=match_len,
                        line_text=line_text,
                    )
                )
                if len(matches) >= max_results:
                    proc.terminate()
                    break

            stderr_text = ""
            if proc.stderr is not None:
                stderr_text = proc.stderr.read().strip()
            proc.wait(timeout=2)
            if proc.returncode == 2 and stderr_text and use_regex:
                return [], f"Invalid regex: {stderr_text.splitlines()[0]}"
            return matches, None
    except (OSError, subprocess.SubprocessError) as exc:
        return [], str(exc)


def search_vault_python(
    root_dir: Path,
    query: str,
    *,
    case_sensitive: bool = False,
    use_regex: bool = False,
    max_results: int = 200,
    max_per_file: int = 20,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[List[SearchMatch], Optional[str]]:
    """Streaming pure-Python fallback search across Markdown notes when `rg` is unavailable."""
    if not query or not root_dir.is_dir():
        return [], None

    pattern: Optional[re.Pattern[str]] = None
    needle = query if case_sensitive else query.lower()
    if use_regex:
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pattern = re.compile(query, flags)
        except re.error as exc:
            return [], f"Invalid regex: {exc}"

    matches: List[SearchMatch] = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        if cancel_check is not None and cancel_check():
            break
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in _IGNORED_DIR_NAMES
        )
        for fname in sorted(filenames):
            if cancel_check is not None and cancel_check():
                break
            file_path = Path(dirpath) / fname
            if file_path.suffix.lower() not in MARKDOWN_NOTE_EXTENSIONS:
                continue
            file_hits = 0
            try:
                with file_path.open("r", encoding="utf-8", errors="replace") as fh:
                    for line_idx, raw_line in enumerate(fh, start=1):
                        if cancel_check is not None and cancel_check():
                            break
                        line_text = raw_line.rstrip("\r\n")
                        if pattern is not None:
                            m = pattern.search(line_text)
                            if m is None:
                                continue
                            col = m.start()
                            match_len = max(1, m.end() - m.start())
                        else:
                            hay = line_text if case_sensitive else line_text.lower()
                            col = hay.find(needle)
                            if col < 0:
                                continue
                            match_len = len(query)

                        matches.append(
                            SearchMatch(
                                path=file_path,
                                rel_path=_relative_folder_label(root_dir, file_path),
                                note_title=file_path.stem,
                                line_number=line_idx,
                                column=col,
                                match_len=match_len,
                                line_text=line_text,
                            )
                        )
                        file_hits += 1
                        if file_hits >= max_per_file or len(matches) >= max_results:
                            break
            except OSError:
                continue
            if len(matches) >= max_results:
                return matches, None

    return matches, None


def search_vault(
    root_dir: Path,
    query: str,
    *,
    case_sensitive: bool = False,
    use_regex: bool = False,
    max_results: int = 200,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[List[SearchMatch], Optional[str]]:
    """Search all Markdown notes in `root_dir`, preferring `rg` with transparent Python fallback."""
    rg_bin = find_ripgrep_binary()
    if rg_bin is not None:
        matches, err = search_vault_with_rg(
            root_dir,
            query,
            case_sensitive=case_sensitive,
            use_regex=use_regex,
            max_results=max_results,
            rg_bin=rg_bin,
            cancel_check=cancel_check,
        )
        if err is None or err.startswith("Invalid regex:"):
            return matches, err

    return search_vault_python(
        root_dir,
        query,
        case_sensitive=case_sensitive,
        use_regex=use_regex,
        max_results=max_results,
        cancel_check=cancel_check,
    )


class _VaultSearchSignals(QObject):
    """Signals emitted by VaultSearchWorker back to the GUI thread."""

    results_ready = pyqtSignal(int, list, str)  # generation_id, List[SearchMatch], error_msg


class VaultSearchWorker(QRunnable):
    """Background cancellable QRunnable that runs vault full-text search off the GUI thread."""

    def __init__(
        self,
        generation_id: int,
        root_dir: Path,
        query: str,
        *,
        case_sensitive: bool = False,
        use_regex: bool = False,
        max_results: int = 200,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> None:
        super().__init__()
        self.generation_id = generation_id
        self.root_dir = root_dir
        self.query = query
        self.case_sensitive = case_sensitive
        self.use_regex = use_regex
        self.max_results = max_results
        self.cancel_check = cancel_check
        self.signals = _VaultSearchSignals()

    def run(self) -> None:
        if self.cancel_check is not None and self.cancel_check():
            return
        matches, err = search_vault(
            self.root_dir,
            self.query,
            case_sensitive=self.case_sensitive,
            use_regex=self.use_regex,
            max_results=self.max_results,
            cancel_check=self.cancel_check,
        )
        if self.cancel_check is not None and self.cancel_check():
            return
        self.signals.results_ready.emit(self.generation_id, matches, err or "")


def _atomic_write_text(file_path: Path, content: str) -> None:
    """Atomically write UTF-8 text to `file_path` via a sibling temp file."""
    tmp_path = file_path.with_name(f".{file_path.name}.tmp")
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, file_path)


def replace_in_vault(
    files: List[Path],
    query: str,
    replacement: str,
    *,
    case_sensitive: bool = False,
    use_regex: bool = False,
) -> Tuple[int, int, List[Path], Optional[str]]:
    """Replace all occurrences of `query` across `files` atomically.

    Returns (total_replacements, files_modified_count, modified_paths, error_msg).
    """
    if not query or not files:
        return 0, 0, [], None

    flags = 0 if case_sensitive else re.IGNORECASE
    try:
        pattern = re.compile(query if use_regex else re.escape(query), flags)
    except re.error as exc:
        return 0, 0, [], f"Invalid regex: {exc}"

    total_replacements = 0
    modified_paths: List[Path] = []
    unique_files = list(dict.fromkeys(files))

    for file_path in unique_files:
        if not file_path.is_file():
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue

        try:
            if use_regex:
                new_content, count = pattern.subn(replacement, content)
            else:
                new_content, count = pattern.subn(lambda _m: replacement, content)
        except re.error as exc:
            return total_replacements, len(modified_paths), modified_paths, f"Invalid replacement: {exc}"

        if count > 0 and new_content != content:
            try:
                _atomic_write_text(file_path, new_content)
            except OSError as exc:
                return total_replacements, len(modified_paths), modified_paths, f"Could not write {file_path.name}: {exc}"
            total_replacements += count
            modified_paths.append(file_path)

    return total_replacements, len(modified_paths), modified_paths, None


def replace_single_match(
    file_path: Path,
    line_number: int,
    column: int,
    match_len: int,
    replacement: str,
    *,
    query: str = "",
    case_sensitive: bool = False,
    use_regex: bool = False,
) -> Tuple[bool, Optional[str]]:
    """Atomically replace a single occurrence on 1-based `line_number` at `(column, column + match_len)`."""
    if not file_path.is_file() or line_number < 1:
        return False, "File not found"
    try:
        content = file_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return False, str(exc)

    lines = content.splitlines(keepends=True)
    idx = line_number - 1
    if idx >= len(lines):
        return False, "Line out of range"

    raw_line = lines[idx]
    line_body = raw_line.rstrip("\r\n")
    line_ending = raw_line[len(line_body):]
    if column < 0 or column + match_len > len(line_body):
        return False, "Match position changed"

    matched_slice = line_body[column : column + match_len]
    if use_regex and query:
        flags = 0 if case_sensitive else re.IGNORECASE
        try:
            pat = re.compile(query, flags)
            replaced_slice = pat.sub(replacement, matched_slice, count=1)
        except re.error as exc:
            return False, f"Invalid regex: {exc}"
    else:
        replaced_slice = replacement

    lines[idx] = line_body[:column] + replaced_slice + line_body[column + match_len :] + line_ending
    try:
        _atomic_write_text(file_path, "".join(lines))
    except OSError as exc:
        return False, str(exc)
    return True, None


@dataclass(slots=True)
class FileCandidate:
    """A ranked Markdown file entry for the Ctrl+P Quick Open palette."""

    path: Path
    rel_path: str
    note_title: str
    folder_label: str
    score: int
    title_match_indices: List[int]
    is_open: bool = False


def fuzzy_match_score(query: str, target: str) -> Optional[Tuple[int, List[int]]]:
    """VS Code-style case-insensitive fuzzy subsequence scorer returning (score, matched_indices)."""
    q = query.strip().lower()
    if not q:
        return 0, []
    t_lower = target.lower()
    q_len = len(q)
    t_len = len(t_lower)
    if q_len > t_len:
        return None

    # Fast exact substring bonus check
    sub_idx = t_lower.find(q)
    if sub_idx >= 0:
        indices = list(range(sub_idx, sub_idx + q_len))
        score = 200 - sub_idx * 2 - (t_len - q_len)
        if sub_idx == 0:
            score += 80
        elif target[sub_idx - 1] in (" ", "-", "_", "/", "."):
            score += 45
        return score, indices

    # General fuzzy subsequence scan with boundary & consecutive bonuses
    indices: List[int] = []
    pos = 0
    score = 0
    prev_match = -2
    for ch in q:
        if ch.isspace():
            continue
        found = t_lower.find(ch, pos)
        if found < 0:
            return None
        indices.append(found)
        score += 10
        if found == prev_match + 1:
            score += 18  # Consecutive match bonus
        if found == 0 or target[found - 1] in (" ", "-", "_", "/", "."):
            score += 22  # Word/segment boundary bonus
        if target[found].isupper():
            score += 6   # CamelCase boundary bonus
        score -= max(0, found - pos)  # Gap penalty
        prev_match = found
        pos = found + 1

    if not indices:
        return 0, []
    score -= max(0, t_len - len(indices)) // 3
    return score, indices


def list_vault_markdown_files(root_dir: Path) -> List[Tuple[Path, str, str]]:
    """Return all visible Markdown files in `root_dir` as `(path, rel_path, note_title)` tuples."""
    if not root_dir.is_dir():
        return []

    results: List[Tuple[Path, str, str]] = []
    for dirpath, dirnames, filenames in os.walk(root_dir):
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in _IGNORED_DIR_NAMES
        )
        for fname in sorted(filenames):
            p = Path(dirpath) / fname
            if p.suffix.lower() not in MARKDOWN_NOTE_EXTENSIONS:
                continue
            rel = _relative_folder_label(root_dir, p)
            results.append((p, rel, p.stem))
    return results


def rank_vault_files(
    files: List[Tuple[Path, str, str]],
    query: str,
    *,
    open_tab_paths: Optional[Set[Path]] = None,
    recent_paths: Optional[List[Path]] = None,
    max_results: int = 80,
) -> List[FileCandidate]:
    """Fuzzy-filter and rank vault Markdown files for Ctrl+P Quick Open."""
    open_set: Set[Path] = set()
    if open_tab_paths:
        for op in open_tab_paths:
            try:
                open_set.add(op.resolve())
            except OSError:
                open_set.add(op)

    recent_rank: dict[Path, int] = {}
    if recent_paths:
        for idx, rp in enumerate(recent_paths):
            try:
                resolved_rp = rp.resolve()
            except OSError:
                resolved_rp = rp
            if resolved_rp not in recent_rank:
                recent_rank[resolved_rp] = idx

    q = query.strip()
    candidates: List[FileCandidate] = []
    candidate_recent_idx: dict[Path, Optional[int]] = {}

    for path, rel_path, title in files:
        parent_str = str(Path(rel_path).parent).replace("\\", "/")
        folder_label = "" if parent_str in ("", ".") else parent_str
        try:
            resolved_path = path.resolve()
        except OSError:
            resolved_path = path
        is_open = resolved_path in open_set
        r_idx = recent_rank.get(resolved_path)
        candidate_recent_idx[path] = r_idx

        if not q:
            base_score = (2000 - r_idx) if r_idx is not None else (1000 if is_open else 0)
            candidates.append(
                FileCandidate(
                    path=path,
                    rel_path=rel_path,
                    note_title=title,
                    folder_label=folder_label,
                    score=base_score,
                    title_match_indices=[],
                    is_open=is_open,
                )
            )
            continue

        title_hit = fuzzy_match_score(q, title)
        rel_hit = fuzzy_match_score(q, rel_path)
        if title_hit is None and rel_hit is None:
            continue

        if title_hit is not None:
            score = title_hit[0] + 60  # Prefer title matches over folder-only matches
            matched_indices = title_hit[1]
        else:
            assert rel_hit is not None
            score = rel_hit[0]
            matched_indices = []

        if is_open:
            score += 25
        if r_idx is not None:
            score += max(0, 20 - r_idx)

        candidates.append(
            FileCandidate(
                path=path,
                rel_path=rel_path,
                note_title=title,
                folder_label=folder_label,
                score=score,
                title_match_indices=matched_indices,
                is_open=is_open,
            )
        )

    if q:
        candidates.sort(key=lambda c: (-c.score, len(c.note_title), c.rel_path.lower()))
    else:
        candidates.sort(
            key=lambda c: (
                0 if candidate_recent_idx[c.path] is not None else 1,
                candidate_recent_idx[c.path] if candidate_recent_idx[c.path] is not None else 0,
                0 if c.is_open else 1,
                c.rel_path.lower(),
            )
        )

    return candidates[:max_results]
