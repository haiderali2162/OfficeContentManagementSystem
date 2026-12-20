"""Standalone entry point for the Aks Masavi Shajra native editor.

Runs independently from the Land Office Flet app:
    python -m shajra
    python -m shajra.app
"""

from __future__ import annotations

import sys
from pathlib import Path


def _ensure_project_root_on_path() -> None:
    """Allow direct script execution (python shajra/app.py) from repo root."""
    root = Path(__file__).resolve().parent.parent
    root_str = str(root)
    if root_str not in sys.path:
        sys.path.insert(0, root_str)


def main(argv: list[str] | None = None) -> int:
    """Launch the native Shajra window."""
    _ensure_project_root_on_path()
    from PySide6.QtWidgets import QApplication

    from shajra.ui.main_window import MainWindow

    app = QApplication.instance() or QApplication(sys.argv if argv is None else [sys.argv[0], *argv])
    app.setApplicationName("Aks Masavi Shajra")
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
