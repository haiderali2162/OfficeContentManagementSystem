"""Main window for the Aks Masavi Shajra editor (Stage 0 skeleton)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMainWindow, QVBoxLayout, QWidget


class MainWindow(QMainWindow):
    """Native top-level window. Drawing tools will be added in later stages."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Aks Masavi Shajra")
        self.resize(1100, 760)

        central = QWidget(self)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(24, 24, 24, 24)

        title = QLabel("Aks Masavi Shajra")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 22px; font-weight: 600;")

        subtitle = QLabel(
            "Stage 0 skeleton: native PySide6 module is ready.\n"
            "Drawing/map tools will be added in next stages."
        )
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #555; font-size: 13px;")

        layout.addStretch(1)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addStretch(1)

        self.setCentralWidget(central)
        self.statusBar().showMessage("Ready (standalone module)")
