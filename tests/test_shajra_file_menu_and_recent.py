"""Tests for Shajra File menu and recent documents history."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMenu, QMessageBox

from shajra.services.project_store import save_project
from shajra.ui import main_window as mw


@pytest.fixture
def window(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_settings_config_path", lambda: tmp_path / "shajra_settings.json")
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    monkeypatch.setattr(mw, "_recent_config_path", lambda: tmp_path / "shajra_recent.json")
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def _menu_titles(menu: QMenu) -> list[str]:
    return [act.text().replace("&", "") for act in menu.actions()]


def test_file_menu_contains_standard_actions_and_recent_submenu(window):
    menus = [act.menu() for act in window.menuBar().actions() if act.menu() is not None]
    assert menus[0].title() == "File"
    file_menu = menus[0]
    titles = _menu_titles(file_menu)
    assert titles[:4] == [
        "New project", "Open project", "Save project", "Save project as..."
    ]
    assert "Recent Files" in titles
    assert "Clear recent files" in titles
    assert "Exit Shajra" in titles
    assert window.recent_files_menu is not None
    assert window.action_new is not None and window.action_save_as is not None

    # All new actions are available in palette and shortcut registry.
    handlers = window._action_handlers()
    commands = window._command_list()
    for key in ("clear_recent_files", "exit_app"):
        assert key in [k for k, _l, _kw, _d in mw.ACTION_SPECS]
        assert callable(handlers[key])
        label = mw.ACTION_LABELS[key]
        assert any(title == label for title, _kw, _fn in commands)


def test_recent_files_persistence_dedupe_limit_and_missing_entries(window, monkeypatch, tmp_path):
    paths = [tmp_path / f"p{i}.json" for i in range(1, 14)]
    for p in paths:
        save_project(window._project, p)

    for p in paths:
        mw._remember_recent_file(p)
    stored = mw._load_recent_files()
    assert len(stored) == mw.MAX_RECENT_FILES
    assert stored[0] == str(paths[-1].resolve())
    assert stored[-1] == str(paths[3].resolve())

    # Re-opening an existing path moves it to the front without duplicating.
    mw._remember_recent_file(paths[1])
    stored = mw._load_recent_files()
    assert stored[0] == str(paths[1].resolve())
    assert stored.count(str(paths[1].resolve())) == 1

    # Missing files are skipped in the Recent Files submenu.
    missing = tmp_path / "deleted.json"
    mw._save_recent_files([str(missing), str(paths[0].resolve())])
    window._refresh_recent_files_menu()
    titles = _menu_titles(window.recent_files_menu)
    assert titles == [paths[0].name]
    assert window.recent_files_menu.actions()[0].toolTip() == str(paths[0].resolve())

    mw._clear_recent_files_history()
    assert mw._load_recent_files() == []
    window._clear_recent_files()
    assert mw._load_recent_files() == []


def test_open_and_save_remember_recent_and_recent_open_respects_unsaved(window, monkeypatch, tmp_path):
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    save_project(window._project, first)
    save_project(window._project, second)

    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(first), ""))
    window._open_project()
    assert window._current_path == first.resolve()
    assert mw._load_recent_files()[0] == str(first.resolve())

    # Opening a recent file replaces the document and remembers it.
    window._open_recent_project(str(second))
    assert window._current_path == second.resolve()
    assert mw._load_recent_files()[0] == str(second.resolve())

    # Cancel on unsaved changes prevents replacing the current document.
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: QMessageBox.StandardButton.Cancel)
    window._project.metadata.village = "Edited"
    window._open_recent_project(str(first))
    assert window._current_path == second.resolve()

    # Save As remembers the newly saved path.
    new_save = tmp_path / "saved_as.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(new_save), ""))
    assert window._save_project_as() is True
    assert mw._load_recent_files()[0] == str(new_save.resolve())
