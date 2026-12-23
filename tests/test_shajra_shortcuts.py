"""Coverage tests for Shajra command palette and keyboard shortcut registry."""

from __future__ import annotations

import os
from collections import Counter

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QTableWidget

from shajra.ui import main_window as mw


def _window():
    app = QApplication.instance() or QApplication([])
    return mw.MainWindow()


def test_every_action_has_handler_unique_key_and_no_duplicate_defaults():
    keys = [key for key, _label, _kw, _default in mw.ACTION_SPECS]
    assert len(keys) == len(set(keys))
    assert keys == list(mw.DEFAULT_SHORTCUTS)
    w = _window()
    handlers = w._action_handlers()
    assert all(callable(handlers.get(key)) for key in keys)
    assert set(handlers) == set(keys)
    defaults = [default.strip() for _k, _l, _kw, default in mw.ACTION_SPECS if default.strip()]
    assert not {k: v for k, v in Counter(defaults).items() if v > 1}


def test_every_action_appears_in_command_palette():
    w = _window()
    commands = w._command_list()
    titles = {title for title, _kw, _fn in commands}
    for key, label, _kw, _default in mw.ACTION_SPECS:
        assert label in titles, key
    assert all(callable(fn) for _t, _k, fn in commands)


def test_ruler_and_guide_actions_are_toggleable_and_searchable():
    w = _window()
    handlers = w._action_handlers()
    assert mw.DEFAULT_SHORTCUTS["toggle_rulers"] == "Ctrl+R"
    assert mw.DEFAULT_SHORTCUTS["toggle_guides"] == "Ctrl+G"
    for key, cb in (("toggle_rulers", w.show_rulers_cb), ("toggle_guides", w.show_guides_cb), ("toggle_snap_guides", w.snap_guides_cb)):
        before = cb.isChecked()
        handlers[key]()
        assert cb.isChecked() is (not before)
    commands = w._command_list()
    for term in ("ruler", "guide"):
        assert any(term in (title + " " + kw).lower() for title, kw, _fn in commands)


def test_shortcuts_dialog_lists_and_filters_all_actions(monkeypatch):
    w = _window()
    captured = {}
    orig_exec = QDialog.exec

    def fake_exec(self):
        captured["dlg"] = self
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, "exec", fake_exec)
    try:
        w._open_shortcuts_dialog()
    finally:
        monkeypatch.setattr(QDialog, "exec", orig_exec)

    dlg = captured["dlg"]
    table = dlg.findChild(QTableWidget)
    search = dlg.findChild(QLineEdit)
    assert table is not None and search is not None
    assert table.rowCount() == len(mw.ACTION_SPECS)
    assert [table.horizontalHeaderItem(c).text() for c in range(3)] == ["Action", "Key", "Shortcut"]
    rows = {table.item(r, 1).text(): r for r in range(table.rowCount())}
    assert "ruler" in table.item(rows["toggle_rulers"], 0).text().lower()
    assert table.item(rows["toggle_rulers"], 2).text() == "Ctrl+R"
    search.setText("ruler")
    assert not table.isRowHidden(rows["toggle_rulers"])
    assert table.isRowHidden(rows["export_png"])


def test_blank_saved_shortcut_disables_default(monkeypatch, tmp_path):
    monkeypatch.setattr(mw, "_shortcuts_config_path", lambda: tmp_path / "shortcuts.json")
    mw._save_shortcuts({"toggle_rulers": ""})
    assert mw._load_shortcuts()["toggle_rulers"] == ""
