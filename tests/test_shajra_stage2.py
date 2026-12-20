"""Stage 2 smoke tests for Aks Masavi Shajra canvas shell."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_shajra_stage2_canvas_renders_project():
    code = r"""
from decimal import Decimal
from PySide6.QtWidgets import QApplication
from shajra.models.project import GridSettings, ScaleSettings, ShajraProject
from shajra.services.geometry_service import generate_square
from shajra.ui.main_window import MainWindow

app = QApplication.instance() or QApplication([])
w = MainWindow()
project = ShajraProject(scale=ScaleSettings(karams_per_inch=Decimal('40')))
project.squares = [
    generate_square(1, 0, 0, project.grid),
    generate_square(2, 0, 1, project.grid),
]
w._project = project
w._refresh_canvas()
assert len(w.canvas._scene.items()) > 0
print('ok')
"""
    env = os.environ.copy()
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
