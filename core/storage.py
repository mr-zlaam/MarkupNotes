"""Storage manager handling file-system operations, atomic saves, and directories."""

import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import List, Optional, Tuple

from core.file_ops_undo import FileOpRecord
from core.note import Note
from utils.paths import (
    get_default_notes_dir,
    is_invalid_folder_transfer,
    prune_nested_paths,
    resolve_copy_target_path,
)
from utils.sorting import DEFAULT_SORT_ORDER, sort_folders, sort_notes


class StorageManager:
    """Manages markdown notes stored directly in the local file system."""

    def __init__(self, root_dir: Optional[Path] = None) -> None:
        self.root_dir = root_dir if root_dir is not None else get_default_notes_dir()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _scan_dir_tree(
        self,
        collect_folders: bool = True,
        collect_notes: bool = True,
    ) -> Tuple[List[Path], List[Note]]:
        """Fast single-pass os.scandir() traversal skipping dot-dirs and image folders."""
        folders: List[Path] = []
        notes: List[Note] = []
        stack: List[Path] = [self.root_dir]
        while stack:
            cur_dir = stack.pop()
            try:
                with os.scandir(cur_dir) as entries:
                    for entry in entries:
                        name = entry.name
                        if name.startswith("."):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if name.lower() == "images":
                                continue
                            sub = Path(entry.path)
                            if collect_folders:
                                folders.append(sub)
                            stack.append(sub)
                        elif collect_notes and name.endswith(".md") and entry.is_file(follow_symlinks=False):
                            note = Note.from_file(Path(entry.path))
                            if note is not None:
                                notes.append(note)
            except (PermissionError, FileNotFoundError, OSError):
                continue
        return folders, notes

    def scan_workspace(
        self, sort_order: str = DEFAULT_SORT_ORDER
    ) -> Tuple[List[Path], List[Note]]:
        """Return (sorted_folders, sorted_notes) in one filesystem walk."""
        folders, notes = self._scan_dir_tree(collect_folders=True, collect_notes=True)
        return (
            sort_folders(folders, sort_order=sort_order),
            sort_notes(notes, sort_order=sort_order),
        )

    def get_folders(self, sort_order: str = DEFAULT_SORT_ORDER) -> List[Path]:
        """Return all subdirectories under root_dir recursively sorted per sort_order."""
        folders, _ = self._scan_dir_tree(collect_folders=True, collect_notes=False)
        return sort_folders(folders, sort_order=sort_order)

    def create_folder(
        self, folder_name: str, parent_folder: Optional[Path] = None
    ) -> Optional[Path]:
        """Create a new folder under root_dir or under a specified parent folder."""
        from utils.file_validator import validate_folder_name

        is_valid, _, _ = validate_folder_name(folder_name)
        if not is_valid:
            return None

        safe_name = self.sanitize_filename(folder_name)
        if not safe_name:
            return None
        base_dir = (
            parent_folder
            if (parent_folder is not None and parent_folder.exists())
            else self.root_dir
        )
        folder_path = base_dir / safe_name
        if folder_path.exists():
            return None
        try:
            folder_path.mkdir(parents=True, exist_ok=False)
            return folder_path
        except (PermissionError, OSError, FileExistsError):
            return None

    def list_notes(
        self,
        folder: Optional[Path] = None,
        sort_order: str = DEFAULT_SORT_ORDER,
    ) -> List[Note]:
        """List all markdown notes in the specified folder (or all notes recursively if None).

        Returns notes sorted according to `sort_order`.
        """
        if folder is None:
            _, notes = self._scan_dir_tree(collect_folders=False, collect_notes=True)
            return sort_notes(notes, sort_order=sort_order)

        if not folder.exists() or not folder.is_dir():
            return []

        notes: List[Note] = []
        try:
            for file_path in folder.glob("*.md"):
                if file_path.name.startswith("."):
                    continue
                note = Note.from_file(file_path)
                if note is not None:
                    notes.append(note)
        except (PermissionError, OSError):
            return []

        return sort_notes(notes, sort_order=sort_order)

    def create_note(self, folder: Optional[Path] = None, initial_title: str = "Untitled") -> Optional[Note]:
        """Create a new empty markdown note file and return its Note instance."""
        target_dir = folder if folder is not None else self.root_dir
        target_dir.mkdir(parents=True, exist_ok=True)

        base_name = self.sanitize_filename(initial_title) or "Untitled"
        file_path = target_dir / f"{base_name}.md"

        counter = 1
        while file_path.exists():
            file_path = target_dir / f"{base_name} {counter}.md"
            counter += 1

        initial_content = ""
        if self.save_note_content(file_path, initial_content):
            return Note.from_file(file_path)
        return None

    def save_note_content(self, path: Path, content: str) -> bool:
        """Atomically save content to a markdown file to prevent corruption."""
        directory = path.parent
        directory.mkdir(parents=True, exist_ok=True)

        try:
            # Write to temporary file in the same directory for atomic replace
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=directory,
                delete=False,
                prefix=".tmp_save_",
            ) as tmp_file:
                tmp_file.write(content)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
                temp_path = Path(tmp_file.name)

            # Atomic replace
            temp_path.replace(path)
            return True
        except (PermissionError, OSError):
            return False

    def rename_note_file(self, current_path: Path, new_title: str) -> Path:
        """Rename note file to match new title if safe and possible.

        Returns the new Path (or old Path if rename wasn't needed or failed).
        """
        safe_title = self.sanitize_filename(new_title)
        if not safe_title:
            return current_path

        target_path = current_path.parent / f"{safe_title}.md"
        if target_path == current_path:
            return current_path

        # If another file already has this name, append suffix
        counter = 1
        candidate_path = target_path
        while candidate_path.exists() and candidate_path != current_path:
            candidate_path = current_path.parent / f"{safe_title} {counter}.md"
            counter += 1

        try:
            current_path.rename(candidate_path)
            return candidate_path
        except (PermissionError, OSError):
            return current_path

    def delete_note(self, path: Path) -> bool:
        """Delete a note file by moving it to the .trash folder."""
        trash_dir = self.root_dir / ".trash"
        try:
            trash_dir.mkdir(parents=True, exist_ok=True)
            trash_target = trash_dir / path.name
            counter = 1
            while trash_target.exists():
                trash_target = trash_dir / f"{path.stem}_{counter}{path.suffix}"
                counter += 1
            path.rename(trash_target)
            return True
        except (PermissionError, OSError):
            return False

    def rename_folder(self, folder_path: Path, new_name: str) -> Optional[Path]:
        """Rename a folder."""
        from utils.file_validator import validate_folder_name

        is_valid, _, _ = validate_folder_name(new_name)
        if not is_valid:
            return None

        safe_name = self.sanitize_filename(new_name)
        if not safe_name:
            return None
        target_path = folder_path.parent / safe_name
        if target_path == folder_path:
            return folder_path
        if target_path.exists():
            return None
        try:
            folder_path.rename(target_path)
            return target_path
        except (PermissionError, OSError):
            return None

    def delete_folder(self, folder_path: Path) -> bool:
        """Delete a folder and all its contents by moving it to the .trash folder."""
        if not folder_path.exists() or not folder_path.is_dir() or folder_path == self.root_dir:
            return False
        trash_dir = self.root_dir / ".trash"
        try:
            trash_dir.mkdir(parents=True, exist_ok=True)
            trash_target = trash_dir / folder_path.name
            counter = 1
            while trash_target.exists():
                trash_target = trash_dir / f"{folder_path.name}_{counter}"
                counter += 1
            folder_path.rename(trash_target)
            return True
        except (PermissionError, OSError):
            return False

    def delete_notes_batch(self, paths: List[Path]) -> int:
        """Delete multiple notes in batch, moving each to .trash. Returns count of deleted notes."""
        deleted_count = 0
        for path in paths:
            if self.delete_note(path):
                deleted_count += 1
        return deleted_count

    def delete_folders_batch(self, paths: List[Path]) -> int:
        """Delete multiple folders in batch, moving top-most trees intact to .trash."""
        deleted_count = 0
        for path in prune_nested_paths(paths):
            if self.delete_folder(path):
                deleted_count += 1
        return deleted_count

    def _move_to_trash_path(self, path: Path) -> Optional[Path]:
        """Move an existing file or folder to .trash and return the exact backup path."""
        trash_dir = self.root_dir / ".trash"
        try:
            trash_dir.mkdir(parents=True, exist_ok=True)
            trash_target = trash_dir / path.name
            counter = 1
            while trash_target.exists():
                if path.is_dir():
                    trash_target = trash_dir / f"{path.name}_{counter}"
                else:
                    trash_target = trash_dir / f"{path.stem}_{counter}{path.suffix}"
                counter += 1
            path.rename(trash_target)
            return trash_target
        except (PermissionError, OSError):
            return None

    def move_note(
        self,
        src_path: Path,
        target_dir: Path,
        *,
        replace: bool = False,
    ) -> Tuple[Optional[Path], Optional[Path]]:
        """Move a note into target_dir. Returns (new_path, replaced_trash_backup)."""
        if not src_path.exists() or not src_path.is_file():
            return None, None
        target_dir.mkdir(parents=True, exist_ok=True)
        dst_path = target_dir / src_path.name
        if dst_path == src_path:
            return src_path, None

        replaced_backup: Optional[Path] = None
        if dst_path.exists():
            if not replace:
                return None, None
            replaced_backup = self._move_to_trash_path(dst_path)
            if replaced_backup is None:
                return None, None

        try:
            src_path.rename(dst_path)
            return dst_path, replaced_backup
        except (PermissionError, OSError):
            if replaced_backup is not None and replaced_backup.exists():
                try:
                    replaced_backup.rename(dst_path)
                except (PermissionError, OSError):
                    pass
            return None, None

    def copy_note(self, src_path: Path, target_dir: Path) -> Optional[Path]:
        """Copy a note into target_dir with collision-safe 'copy', 'copy1', ... naming."""
        if not src_path.exists() or not src_path.is_file():
            return None
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            dst_path = resolve_copy_target_path(target_dir, src_path.name, is_dir=False)
            shutil.copy2(src_path, dst_path)
            return dst_path
        except (PermissionError, OSError):
            return None

    def move_folder(
        self,
        src_folder: Path,
        target_dir: Path,
        *,
        replace: bool = False,
    ) -> Tuple[Optional[Path], Optional[Path]]:
        """Move a folder into target_dir. Returns (new_path, replaced_trash_backup)."""
        if (
            not src_folder.exists()
            or not src_folder.is_dir()
            or src_folder == self.root_dir
            or is_invalid_folder_transfer(src_folder, target_dir)
        ):
            return None, None
        target_dir.mkdir(parents=True, exist_ok=True)
        dst_path = target_dir / src_folder.name
        if dst_path == src_folder:
            return src_folder, None

        replaced_backup: Optional[Path] = None
        if dst_path.exists():
            if not replace:
                return None, None
            replaced_backup = self._move_to_trash_path(dst_path)
            if replaced_backup is None:
                return None, None

        try:
            src_folder.rename(dst_path)
            return dst_path, replaced_backup
        except (PermissionError, OSError):
            if replaced_backup is not None and replaced_backup.exists():
                try:
                    replaced_backup.rename(dst_path)
                except (PermissionError, OSError):
                    pass
            return None, None

    def copy_folder(self, src_folder: Path, target_dir: Path) -> Optional[Path]:
        """Copy a folder recursively into target_dir with 'copy', 'copy1', ... naming."""
        if (
            not src_folder.exists()
            or not src_folder.is_dir()
            or src_folder == self.root_dir
            or is_invalid_folder_transfer(src_folder, target_dir)
        ):
            return None
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            dst_path = resolve_copy_target_path(target_dir, src_folder.name, is_dir=True)
            shutil.copytree(src_folder, dst_path)
            return dst_path
        except (PermissionError, OSError):
            return None

    def undo_file_operation(self, record: FileOpRecord) -> bool:
        """Reverse a previously recorded move or copy operation cleanly."""
        try:
            if record.kind == "copy":
                if not record.dst_path.exists():
                    return False
                if record.item_type == "folder":
                    return self.delete_folder(record.dst_path)
                return self.delete_note(record.dst_path)

            if record.kind == "move":
                if not record.dst_path.exists():
                    return False
                record.src_path.parent.mkdir(parents=True, exist_ok=True)
                if record.src_path.exists():
                    return False
                record.dst_path.rename(record.src_path)
                if (
                    record.replaced_backup_path is not None
                    and record.replaced_backup_path.exists()
                    and not record.dst_path.exists()
                ):
                    record.replaced_backup_path.rename(record.dst_path)
                return True
        except (PermissionError, OSError):
            return False
        return False

    @staticmethod
    def sanitize_filename(name: str) -> str:
        """Remove invalid filesystem characters and leading dots from a string."""
        # Replace slashes, colons, null bytes, backslashes
        cleaned = re.sub(r'[/\\:*?"<>|\x00]', "", name).strip()
        # Remove leading dots to prevent creating hidden files or directories
        cleaned = cleaned.lstrip(".")
        # Cap length to 100 characters for safety
        return cleaned[:100].strip()
