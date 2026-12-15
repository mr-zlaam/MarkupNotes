# Contributing to Markup Notes

Thank you for your interest in contributing to Markup Notes. This document outlines guidelines for reporting issues, proposing features, setting up your development environment, and contributing code.

---

## Philosophy

Markup Notes is built on three core principles:
1. **Lightweight and Fast:** Native Python and PyQt6 execution with zero Chromium or Electron overhead.
2. **Local-First and Private:** Notes are plain Markdown files on your local filesystem with optional Git version control. No proprietary cloud locks.
3. **First-Class Linux Desktop Integration:** Clean, responsive behavior across Wayland and X11 compositors (GNOME, KDE Plasma, Niri, Hyprland, COSMIC).

All contributions should respect these principles.

---

## Reporting Bugs

Before submitting a bug report:
1. Check existing open and closed issues to avoid duplicate reports.
2. Verify you are running the latest release or `main` branch.

When opening an issue:
* Use the **Bug Report** template.
* Include your Linux distribution (e.g., Fedora, Arch Linux, Ubuntu).
* Include your display server session type (**Wayland** or **X11**).
* Include your desktop environment or compositor (e.g., Niri, GNOME, KDE Plasma, Hyprland).
* Attach visual evidence (a screen recording in `.mp4` or `.webm`, or screenshots) whenever possible, especially for UI or rendering bugs.
* Paste terminal logs or tracebacks in the designated code block if available.

---

## Suggesting Enhancements

Feature requests are welcome:
* Use the **Feature Request** template.
* Clearly describe the problem you want to solve and your proposed solution.
* Keep in mind the lightweight, distraction-free focus of Markup Notes. Heavy third-party dependencies or features requiring background cloud daemons are generally avoided.

---

## Development Setup

Markup Notes uses **`uv`** exclusively for dependency management and virtual environments. Do not use `pip` or manual `venv` workflows.

### Prerequisites
* Linux (Wayland or X11)
* Python 3.10 or newer
* `git`
* [`uv`](https://docs.astral.sh/uv/) package manager

### Clone and Run
```bash
git clone https://github.com/mr-zlaam/MarkupNotes.git
cd MarkupNotes

# Sync dependencies into .venv
uv sync

# Launch the application
uv run python main.py
```

To add or update dependencies in `pyproject.toml`:
```bash
uv add <package>
```

### Running Tests
The test suite uses Python's standard-library `unittest` (no `pytest`). Run tests headless with `QT_QPA_PLATFORM=offscreen` before opening a pull request:
```bash
# Run a specific test module
QT_QPA_PLATFORM=offscreen uv run python -m unittest tests/test_unified_explorer_sidebar.py -v

# Run multiple test modules
QT_QPA_PLATFORM=offscreen uv run python -m unittest tests/test_empty_state.py tests/test_table_editing_footer_and_modes.py -v
```

---

## Project Architecture

Keep each layer strictly separated by responsibility:

* `main.py` — Application entry point, CLI argument handling, theme initialization, and `MainWindow` launch.
* `core/` — Business logic, filesystem storage, and configuration:
  * `config.py` — Settings dataclasses (`LayoutConfig`, `EditorConfig`, `MarkdownConfig`, `AppearanceConfig`, `BackupConfig`, `SessionConfig`) and atomic JSON persistence.
  * `storage.py` — Fast `os.scandir()` vault traversal, note/folder CRUD, and atomic file operations.
  * `note.py` — Note model and metadata parsing.
  * `git_manager.py`, `github_client.py`, `vault_sync.py`, `file_ops_undo.py` — Git backup, GitHub integration, vault sync, and file operation undo stack.
* `ui/` — PyQt6 widgets and presentation:
  * `main_window.py` — 3-pane `QSplitter` window (`ExplorerSidebar`, `EditorPanel`, `RightSidebar`).
  * `explorer_sidebar.py` — Unified VS Code-style folder and note tree with multi-select, drag-and-drop, pins, and custom colors.
  * `editor.py`, `highlighter.py` — Live Preview / Source / Read Markdown editor, inline table & code editors, and syntax/region highlighter.
  * `tab_bar.py`, `breadcrumb_bar.py`, `empty_state.py` — Obsidian-style tabs, path breadcrumbs, and empty-tab welcome screen.
  * `outline_panel.py`, `backup_panel.py`, `settings_dialog.py`, `theme.py` — Right-side panels, settings overlay, and light/dark palettes.
* `utils/` — Stateless reusable helpers and rendering engines (`icons.py`, `math_engine.py`, `mermaid_engine.py`, `table.py`, `code_engine.py`, `image_engine.py`, `sorting.py`, `version.py`, etc.).
* `flatpak/`, `scripts/` — Flatpak AppStream metadata (`io.github.mr_zlaam.MarkupNotes.metainfo.xml`, which also drives the About page version via `utils/version.py`) and packaging scripts.
* `tests/` — Headless `unittest` suite.

---

## Code Guidelines

1. **Separation of Concerns:**
   * Keep UI (`ui/`), business logic (`core/`), and reusable helpers (`utils/`) strictly decoupled.
   * Never place utility functions directly inside UI or core logic modules; place reusable helpers in `utils/`.
2. **PyQt6 Responsiveness & Ownership:**
   * Never run blocking file scans, Git commands, or network I/O on the main GUI thread; use `QThread`, `QThreadPool`, or `QRunnable`.
   * Always pass `parent=self` (or the owning container) to child widgets and layouts.
   * Debounce disk writes (e.g., `QTimer`) and use Qt new-style `pyqtSignal` connections.
3. **Typing and Error Handling:**
   * Add Python type hints (`Optional`, `List`, `Dict`, `Path`, etc.) to all function signatures and public APIs.
   * Follow PEP 8 naming (`snake_case`, `PascalCase`, `SCREAMING_SNAKE_CASE`).
   * Never use bare `except:` clauses; catch specific exceptions and degrade gracefully without crashing the UI.
4. **Atomic File Writes:**
   * Always write to a temporary file and atomically replace (`os.replace`) when saving notes or settings.
5. **Strict No-Emoji Policy:**
   * Do not add emojis to code comments, commit messages, documentation, or pull request descriptions.

---

## Pull Request Process

1. Fork the repository and create a feature branch from `main`:
   ```bash
   git checkout -b feat/your-feature-name
   ```
2. Commit your changes with clear, plain-text commit messages.
3. Verify your changes with `uv run python -m unittest ...` and test manually under Wayland and/or X11.
4. Push your branch to your fork and open a pull request against `main`, explaining the motivation and how to test the change.
