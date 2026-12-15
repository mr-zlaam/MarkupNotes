"""Configuration manager with VS Code-style JSON persistence."""

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Callable, Dict, List, Optional

from core.vault_sync import (
    apply_vault_customizations,
    apply_vault_settings,
    are_local_settings_default,
    export_vault_backup,
    extract_portable_settings,
    read_vault_customizations,
    read_vault_settings,
)
from utils.paths import get_config_dir
from utils.sorting import DEFAULT_SORT_ORDER, VALID_SORT_ORDERS, normalize_sort_order


@dataclass
class WindowConfig:
    width: int = 1050
    height: int = 700
    maximized: bool = False


@dataclass
class LayoutConfig:
    folders_visible: bool = True
    notes_list_visible: bool = True
    folders_width: int = 190
    notes_list_width: int = 280
    sidebar_layout: str = "two_pane"  # "two_pane" or "unified_tree"
    unified_sidebar_width: int = 260


@dataclass
class GeneralConfig:
    confirm_delete: bool = True
    default_note_name: str = "Untitled Note"
    startup_action: str = "last_note"  # "last_note", "welcome", "empty"
    ui_scale: float = 1.0
    default_sort_order: str = DEFAULT_SORT_ORDER  # "name_asc", "name_desc", "newest", "oldest"
    pinned_notes: List[str] = field(default_factory=list)
    pinned_folders: List[str] = field(default_factory=list)


@dataclass
class EditorConfig:
    font_family: str = "System"
    font_size: int = 12
    line_height: float = 1.5
    word_wrap: bool = True
    tab_size: int = 2
    auto_save_delay_ms: int = 400
    horizontal_padding: int = 36
    show_breadcrumbs: bool = True
    sticky_scroll: bool = True
    readable_line_length: bool = True
    readable_line_width: int = 860
    view_mode: str = "live"  # "live", "source", or "read"


@dataclass
class MarkdownConfig:
    render_latex: bool = True
    render_mermaid: bool = True
    smart_list: bool = True
    code_line_numbers: bool = False


@dataclass
class AppearanceConfig:
    theme: str = "system"  # "system", "light", "dark"
    folder_colors: Dict[str, str] = field(default_factory=dict)
    note_colors: Dict[str, str] = field(default_factory=dict)


@dataclass
class BackupConfig:
    auto_backup: bool = False
    auto_backup_delay_ms: int = 2500
    backup_interval_min: int = 15
    github_repo_url: str = ""


@dataclass
class SessionConfig:
    last_folder: str = ""
    last_note: str = ""
    last_cursor_pos: int = 0
    last_scroll_y: int = 0
    collapsed_folders: List[str] = field(default_factory=list)
    open_tabs: List[str] = field(default_factory=list)


@dataclass
class AppSettings:
    general: GeneralConfig = field(default_factory=GeneralConfig)
    window: WindowConfig = field(default_factory=WindowConfig)
    layout: LayoutConfig = field(default_factory=LayoutConfig)
    editor: EditorConfig = field(default_factory=EditorConfig)
    markdown: MarkdownConfig = field(default_factory=MarkdownConfig)
    appearance: AppearanceConfig = field(default_factory=AppearanceConfig)
    backup: BackupConfig = field(default_factory=BackupConfig)
    session: SessionConfig = field(default_factory=SessionConfig)

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AppSettings":
        """Instantiate AppSettings with safe fallback defaults for any missing keys."""
        gen_data = data.get("general", {})
        raw_pinned_notes = gen_data.get("pinned_notes", [])
        raw_pinned_folders = gen_data.get("pinned_folders", [])
        general = GeneralConfig(
            confirm_delete=bool(gen_data.get("confirm_delete", True)),
            default_note_name=str(gen_data.get("default_note_name", "Untitled Note")),
            startup_action=str(gen_data.get("startup_action", "last_note")),
            ui_scale=float(gen_data.get("ui_scale", 1.0)),
            default_sort_order=normalize_sort_order(gen_data.get("default_sort_order")),
            pinned_notes=(
                [str(p) for p in raw_pinned_notes if isinstance(p, str) and p]
                if isinstance(raw_pinned_notes, list)
                else []
            ),
            pinned_folders=(
                [str(p) for p in raw_pinned_folders if isinstance(p, str) and p]
                if isinstance(raw_pinned_folders, list)
                else []
            ),
        )

        win_data = data.get("window", {})
        win = WindowConfig(
            width=int(win_data.get("width", 1050)),
            height=int(win_data.get("height", 700)),
            maximized=bool(win_data.get("maximized", False)),
        )

        lay_data = data.get("layout", {})
        raw_layout = str(lay_data.get("sidebar_layout", "two_pane"))
        if raw_layout not in ("two_pane", "unified_tree"):
            raw_layout = "two_pane"
        lay = LayoutConfig(
            folders_visible=bool(lay_data.get("folders_visible", True)),
            notes_list_visible=bool(lay_data.get("notes_list_visible", True)),
            folders_width=int(lay_data.get("folders_width", 190)),
            notes_list_width=int(lay_data.get("notes_list_width", 280)),
            sidebar_layout=raw_layout,
            unified_sidebar_width=int(lay_data.get("unified_sidebar_width", 260)),
        )

        ed_data = data.get("editor", {})
        raw_view_mode = str(ed_data.get("view_mode", "live")).strip().lower()
        if raw_view_mode not in ("live", "source", "read"):
            raw_view_mode = "live"
        ed = EditorConfig(
            font_family=str(ed_data.get("font_family", "System")),
            font_size=int(ed_data.get("font_size", 12)),
            line_height=float(ed_data.get("line_height", 1.5)),
            word_wrap=bool(ed_data.get("word_wrap", True)),
            tab_size=int(ed_data.get("tab_size", 2)),
            auto_save_delay_ms=int(ed_data.get("auto_save_delay_ms", 400)),
            horizontal_padding=int(ed_data.get("horizontal_padding", 36)),
            show_breadcrumbs=bool(ed_data.get("show_breadcrumbs", True)),
            sticky_scroll=bool(ed_data.get("sticky_scroll", True)),
            readable_line_length=bool(ed_data.get("readable_line_length", True)),
            readable_line_width=max(860, min(1400, int(ed_data.get("readable_line_width", 860)))),
            view_mode=raw_view_mode,
        )

        md_data = data.get("markdown", {})
        markdown = MarkdownConfig(
            render_latex=bool(md_data.get("render_latex", True)),
            render_mermaid=bool(md_data.get("render_mermaid", True)),
            smart_list=bool(md_data.get("smart_list", True)),
            code_line_numbers=bool(md_data.get("code_line_numbers", False)),
        )

        app_data = data.get("appearance", {})
        appearance = AppearanceConfig(
            theme=str(app_data.get("theme", "system")),
            folder_colors=dict(app_data.get("folder_colors", {})),
            note_colors=dict(app_data.get("note_colors", {})),
        )

        bak_data = data.get("backup", {})
        backup = BackupConfig(
            auto_backup=bool(bak_data.get("auto_backup", False)),
            auto_backup_delay_ms=max(
                1000,
                min(600000, int(bak_data.get("auto_backup_delay_ms", 2500))),
            ),
            backup_interval_min=int(bak_data.get("backup_interval_min", 15)),
            github_repo_url=str(bak_data.get("github_repo_url", "")),
        )

        sess_data = data.get("session", {})
        raw_collapsed = sess_data.get("collapsed_folders", [])
        collapsed_folders = (
            [str(p) for p in raw_collapsed if isinstance(p, str) and p]
            if isinstance(raw_collapsed, list)
            else []
        )
        raw_open_tabs = sess_data.get("open_tabs", [])
        open_tabs = (
            [str(p) for p in raw_open_tabs if isinstance(p, str) and p]
            if isinstance(raw_open_tabs, list)
            else []
        )
        session = SessionConfig(
            last_folder=str(sess_data.get("last_folder", "")),
            last_note=str(sess_data.get("last_note", "")),
            last_cursor_pos=max(0, int(sess_data.get("last_cursor_pos", 0))),
            last_scroll_y=max(0, int(sess_data.get("last_scroll_y", 0))),
            collapsed_folders=collapsed_folders,
            open_tabs=open_tabs,
        )

        return cls(
            general=general,
            window=win,
            layout=lay,
            editor=ed,
            markdown=markdown,
            appearance=appearance,
            backup=backup,
            session=session,
        )


class ConfigManager:
    """Manages application settings persisted in ~/.config/markup-notes/settings.json."""

    def __init__(self, config_file: Optional[Path] = None) -> None:
        if config_file is not None:
            self.config_path = config_file
        else:
            self.config_path = get_config_dir() / "settings.json"

        self._vault_dir: Optional[Path] = None
        self._suppress_vault_export: bool = False
        self.settings: AppSettings = self.load()

    def set_vault_dir(self, vault_dir: Optional[Path]) -> None:
        """Set workspace root directory used to mirror portable customizations and settings."""
        self._vault_dir = vault_dir

    def load(self) -> AppSettings:
        """Load settings from JSON file, returning defaults if file does not exist or fails."""
        if not self.config_path.exists():
            default_settings = AppSettings()
            self._save_to_disk(default_settings)
            return default_settings

        try:
            with open(self.config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return AppSettings.from_dict(data)
        except (json.JSONDecodeError, OSError, TypeError):
            # Degrade gracefully on corrupt JSON or read errors
            pass

        return AppSettings()

    def save(self) -> bool:
        """Persist current settings to disk atomically."""
        return self._save_to_disk(self.settings)

    def _save_to_disk(self, settings: AppSettings) -> bool:
        """Atomic file write to prevent configuration corruption."""
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            data = asdict(settings)
            json_text = json.dumps(data, indent=2)

            # Atomic write via temporary file
            with tempfile.NamedTemporaryFile(
                "w",
                dir=str(self.config_path.parent),
                encoding="utf-8",
                delete=False,
            ) as tf:
                tf.write(json_text)
                tf.flush()
                os.fsync(tf.fileno())
                temp_name = tf.name

            os.replace(temp_name, self.config_path)
            if self._vault_dir is not None and not self._suppress_vault_export:
                export_vault_backup(self.settings, self._vault_dir)
            return True
        except OSError:
            return False

    def update_layout(
        self,
        folders_visible: Optional[bool] = None,
        notes_list_visible: Optional[bool] = None,
        folders_width: Optional[int] = None,
        notes_list_width: Optional[int] = None,
        sidebar_layout: Optional[str] = None,
        unified_sidebar_width: Optional[int] = None,
    ) -> None:
        """Update and save layout settings."""
        if folders_visible is not None:
            self.settings.layout.folders_visible = folders_visible
        if notes_list_visible is not None:
            self.settings.layout.notes_list_visible = notes_list_visible
        if folders_width is not None and folders_width > 50:
            self.settings.layout.folders_width = folders_width
        if notes_list_width is not None and notes_list_width > 50:
            self.settings.layout.notes_list_width = notes_list_width
        if sidebar_layout in ("two_pane", "unified_tree"):
            self.settings.layout.sidebar_layout = sidebar_layout
        if unified_sidebar_width is not None and unified_sidebar_width > 50:
            self.settings.layout.unified_sidebar_width = unified_sidebar_width
        self.save()

    def update_window(self, width: int, height: int, maximized: bool = False) -> None:
        """Update and save window geometry settings."""
        if width > 300 and height > 200:
            self.settings.window.width = width
            self.settings.window.height = height
        self.settings.window.maximized = maximized
        self.save()

    def set_folder_color(self, folder_name: str, color: Optional[str]) -> None:
        """Set or remove custom color for a folder."""
        if color:
            self.settings.appearance.folder_colors[folder_name] = color
        else:
            self.settings.appearance.folder_colors.pop(folder_name, None)
        self.save()

    def get_folder_color(self, folder_name: str) -> Optional[str]:
        """Get custom color for a folder, or None if default."""
        return self.settings.appearance.folder_colors.get(folder_name)

    def set_note_color(self, note_path_str: str, color: Optional[str]) -> None:
        """Set or remove custom color for a note."""
        if color:
            self.settings.appearance.note_colors[note_path_str] = color
        else:
            self.settings.appearance.note_colors.pop(note_path_str, None)
        self.save()

    def get_note_color(self, note_path_str: str) -> Optional[str]:
        """Get custom color for a note, or None if default."""
        return self.settings.appearance.note_colors.get(note_path_str)

    def set_auto_backup(self, enabled: bool) -> None:
        """Update and save automatic backup setting."""
        self.settings.backup.auto_backup = enabled
        self.save()

    def get_auto_backup(self) -> bool:
        """Get automatic backup setting."""
        return self.settings.backup.auto_backup

    def set_auto_backup_delay_ms(self, delay_ms: int) -> None:
        """Update and save automatic backup debounce delay in milliseconds."""
        clamped = max(1000, min(600000, int(delay_ms)))
        self.settings.backup.auto_backup_delay_ms = clamped
        self.save()

    def get_auto_backup_delay_ms(self) -> int:
        """Get clamped automatic backup debounce delay in milliseconds."""
        return max(1000, min(600000, int(self.settings.backup.auto_backup_delay_ms)))

    def update_editor(
        self,
        font_family: Optional[str] = None,
        font_size: Optional[int] = None,
        line_height: Optional[float] = None,
        word_wrap: Optional[bool] = None,
        tab_size: Optional[int] = None,
        auto_save_delay_ms: Optional[int] = None,
        horizontal_padding: Optional[int] = None,
        show_breadcrumbs: Optional[bool] = None,
        sticky_scroll: Optional[bool] = None,
        readable_line_length: Optional[bool] = None,
        readable_line_width: Optional[int] = None,
        view_mode: Optional[str] = None,
    ) -> None:
        """Update and save editor configuration."""
        if font_family is not None:
            self.settings.editor.font_family = font_family
        if font_size is not None and 10 <= font_size <= 40:
            self.settings.editor.font_size = font_size
        if line_height is not None and 1.0 <= line_height <= 3.0:
            self.settings.editor.line_height = line_height
        if word_wrap is not None:
            self.settings.editor.word_wrap = word_wrap
        if tab_size is not None and tab_size in (2, 4, 8):
            self.settings.editor.tab_size = tab_size
        if auto_save_delay_ms is not None and 100 <= auto_save_delay_ms <= 5000:
            self.settings.editor.auto_save_delay_ms = auto_save_delay_ms
        if horizontal_padding is not None and 8 <= horizontal_padding <= 300:
            self.settings.editor.horizontal_padding = horizontal_padding
        if show_breadcrumbs is not None:
            self.settings.editor.show_breadcrumbs = bool(show_breadcrumbs)
        if sticky_scroll is not None:
            self.settings.editor.sticky_scroll = bool(sticky_scroll)
        if readable_line_length is not None:
            self.settings.editor.readable_line_length = bool(readable_line_length)
        if readable_line_width is not None and 860 <= readable_line_width <= 1400:
            self.settings.editor.readable_line_width = int(readable_line_width)
        if view_mode in ("live", "source", "read"):
            self.settings.editor.view_mode = view_mode
        self.save()

    def update_general(
        self,
        confirm_delete: Optional[bool] = None,
        default_note_name: Optional[str] = None,
        startup_action: Optional[str] = None,
        ui_scale: Optional[float] = None,
        default_sort_order: Optional[str] = None,
    ) -> None:
        """Update and save general configuration."""
        if confirm_delete is not None:
            self.settings.general.confirm_delete = confirm_delete
        if default_note_name is not None and default_note_name.strip():
            self.settings.general.default_note_name = default_note_name.strip()
        if startup_action is not None and startup_action in ("last_note", "welcome", "empty"):
            self.settings.general.startup_action = startup_action
        if ui_scale is not None:
            self.settings.general.ui_scale = round(float(ui_scale), 2)
        if default_sort_order is not None and default_sort_order in VALID_SORT_ORDERS:
            self.settings.general.default_sort_order = default_sort_order
        self.save()

    def update_markdown(
        self,
        render_latex: Optional[bool] = None,
        render_mermaid: Optional[bool] = None,
        smart_list: Optional[bool] = None,
        code_line_numbers: Optional[bool] = None,
    ) -> None:
        """Update and save markdown rendering configuration."""
        if render_latex is not None:
            self.settings.markdown.render_latex = render_latex
        if render_mermaid is not None:
            self.settings.markdown.render_mermaid = render_mermaid
        if smart_list is not None:
            self.settings.markdown.smart_list = smart_list
        if code_line_numbers is not None:
            self.settings.markdown.code_line_numbers = code_line_numbers
        self.save()

    def clear_all_custom_colors(self) -> None:
        """Reset all folder and note custom color customizations."""
        self.settings.appearance.folder_colors.clear()
        self.settings.appearance.note_colors.clear()
        self.save()

    def toggle_pin_note(self, rel_path: str) -> bool:
        """Toggle pin state for a note (latest pin moves to index 0). Returns new pinned state."""
        pins = self.settings.general.pinned_notes
        if rel_path in pins:
            pins.remove(rel_path)
            self.save()
            return False
        pins.insert(0, rel_path)
        self.save()
        return True

    def toggle_pin_folder(self, rel_path: str) -> bool:
        """Toggle pin state for a folder (latest pin moves to index 0). Returns new pinned state."""
        pins = self.settings.general.pinned_folders
        if rel_path in pins:
            pins.remove(rel_path)
            self.save()
            return False
        pins.insert(0, rel_path)
        self.save()
        return True

    def transfer_note_pin(self, old_rel_path: str, new_rel_path: str) -> None:
        """Preserve a pinned note's position when its file is renamed."""
        pins = self.settings.general.pinned_notes
        if old_rel_path in pins:
            idx = pins.index(old_rel_path)
            pins[idx] = new_rel_path
            self.save()

    def remove_note_pin(self, rel_path: str) -> None:
        """Remove a note from pinned_notes if present."""
        pins = self.settings.general.pinned_notes
        if rel_path in pins:
            pins.remove(rel_path)
            self.save()

    def transfer_folder_pin(self, old_rel_path: str, new_rel_path: str) -> None:
        """Update pinned folder and descendant pinned paths when a folder is renamed."""
        changed = False
        old_prefix = f"{old_rel_path}/"
        new_prefix = f"{new_rel_path}/"
        for pin_list in (self.settings.general.pinned_folders, self.settings.general.pinned_notes):
            for i, key in enumerate(pin_list):
                if key == old_rel_path:
                    pin_list[i] = new_rel_path
                    changed = True
                elif key.startswith(old_prefix):
                    pin_list[i] = new_prefix + key[len(old_prefix):]
                    changed = True
        if changed:
            self.save()

    def remove_folder_pin(self, rel_path: str) -> None:
        """Remove a deleted folder and any pinned descendants from pin lists."""
        prefix = f"{rel_path}/"
        before_f = len(self.settings.general.pinned_folders)
        before_n = len(self.settings.general.pinned_notes)
        self.settings.general.pinned_folders = [
            k for k in self.settings.general.pinned_folders if k != rel_path and not k.startswith(prefix)
        ]
        self.settings.general.pinned_notes = [
            k for k in self.settings.general.pinned_notes if k != rel_path and not k.startswith(prefix)
        ]
        if len(self.settings.general.pinned_folders) != before_f or len(self.settings.general.pinned_notes) != before_n:
            self.save()

    def update_session(
        self,
        *,
        last_folder: Optional[str] = None,
        last_note: Optional[str] = None,
        last_cursor_pos: Optional[int] = None,
        last_scroll_y: Optional[int] = None,
        collapsed_folders: Optional[List[str]] = None,
        open_tabs: Optional[List[str]] = None,
        save: bool = True,
    ) -> None:
        """Update and optionally persist last active folder, note, cursor, scroll, tabs, and tree state."""
        if last_folder is not None:
            self.settings.session.last_folder = last_folder
        if last_note is not None:
            self.settings.session.last_note = last_note
        if last_cursor_pos is not None:
            self.settings.session.last_cursor_pos = max(0, int(last_cursor_pos))
        if last_scroll_y is not None:
            self.settings.session.last_scroll_y = max(0, int(last_scroll_y))
        if collapsed_folders is not None:
            self.settings.session.collapsed_folders = list(collapsed_folders)
        if open_tabs is not None:
            self.settings.session.open_tabs = list(open_tabs)
        if save:
            self.save()

    def export_to_vault(self) -> None:
        """Mirror current customizations and portable settings to the active vault."""
        if self._vault_dir is not None:
            export_vault_backup(self.settings, self._vault_dir)

    def sync_vault_on_open(self) -> bool:
        """Import vault customizations/settings on fresh setups, or export local state to vault."""
        if self._vault_dir is None:
            return False

        changed = False
        has_local_custom = bool(
            self.settings.appearance.folder_colors
            or self.settings.appearance.note_colors
            or self.settings.general.pinned_notes
            or self.settings.general.pinned_folders
        )
        vault_custom = read_vault_customizations(self._vault_dir)
        if vault_custom is not None and not has_local_custom:
            apply_vault_customizations(self.settings, vault_custom, self._vault_dir)
            changed = True

        vault_settings = read_vault_settings(self._vault_dir)
        if vault_settings is not None and are_local_settings_default(self.settings):
            if vault_settings != extract_portable_settings(self.settings):
                self.settings = apply_vault_settings(self.settings, vault_settings)
                changed = True

        if changed:
            self._suppress_vault_export = True
            try:
                self.save()
            finally:
                self._suppress_vault_export = False

        self.export_to_vault()
        return changed

    def resolve_vault_sync(
        self,
        *,
        customizations_changed: bool,
        settings_changed: bool,
        ask_conflict_fn: Optional[Callable[[], bool]] = None,
    ) -> tuple[bool, bool]:
        """Reconcile pulled vault customizations and settings with local configuration.

        Returns (customizations_updated, settings_updated).
        """
        if self._vault_dir is None:
            return (False, False)

        cust_updated = False
        sett_updated = False

        if customizations_changed:
            vault_custom = read_vault_customizations(self._vault_dir)
            if vault_custom is not None:
                apply_vault_customizations(self.settings, vault_custom, self._vault_dir)
                cust_updated = True

        if settings_changed:
            vault_settings = read_vault_settings(self._vault_dir)
            if vault_settings is not None:
                local_portable = extract_portable_settings(self.settings)
                if vault_settings != local_portable:
                    if are_local_settings_default(self.settings):
                        self.settings = apply_vault_settings(self.settings, vault_settings)
                        sett_updated = True
                    elif ask_conflict_fn is not None:
                        if ask_conflict_fn():
                            self.settings = apply_vault_settings(self.settings, vault_settings)
                            sett_updated = True
                        else:
                            self.export_to_vault()

        if cust_updated or sett_updated:
            self._suppress_vault_export = True
            try:
                self.save()
            finally:
                self._suppress_vault_export = False

        return (cust_updated, sett_updated)

    def reset_to_defaults(self) -> None:
        """Reset all settings to default configuration."""
        self.settings = AppSettings()
        self.save()
