"""Stage 0 smoke tests for the standalone Aks Masavi Shajra module."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_shajra_stage0_module_imports():
    from shajra.app import main
    from shajra.ui.main_window import MainWindow

    assert callable(main)
    assert MainWindow.__name__ == "MainWindow"


def test_shajra_stage0_main_window_instantiates():
    """Instantiate the Qt window without showing it (standalone module smoke)."""
    code = """
from PySide6.QtWidgets import QApplication
from shajra.ui.main_window import MainWindow
app = QApplication.instance() or QApplication([])
w = MainWindow()
assert w.windowTitle() == 'Aks Masavi Shajra'
print('ok')
"""
    env = os.environ.copy()
    # Prefer offscreen on Linux CI; on Windows keep default platform.
    if sys.platform != "win32":
        env.setdefault("QT_QPA_PLATFORM", "offscreen")
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + "\n" + result.stderr
    assert "ok" in result.stdout
