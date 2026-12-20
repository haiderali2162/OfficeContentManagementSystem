import subprocess
import sys
from pathlib import Path

import flet as ft


def build_shajra_page(page: ft.Page) -> ft.Control:
    status = ft.Text("", color="#64748B")

    def open_shajra(_e=None):
        try:
            root = Path(__file__).resolve().parents[2]
            cmd = [sys.executable, "-m", "shajra"]
            creationflags = 0
            # On Windows, detach so closing Land Office doesn't kill it.
            if sys.platform == "win32":
                creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
                    subprocess, "DETACHED_PROCESS", 0
                )
            subprocess.Popen(
                cmd,
                cwd=str(root),
                creationflags=creationflags,
            )
            status.value = "Aks Masavi Shajra launched."
            status.color = "#059669"
        except Exception as ex:
            status.value = f"Could not launch Shajra: {ex}"
            status.color = "#B91C1C"
        try:
            status.update()
        except Exception:
            pass

    return ft.Column(
        controls=[
            ft.Text("Aks / Masavi / Shajra", size=25, weight=ft.FontWeight.BOLD),
            ft.Text(
                "Standalone village map module (PySide6). Opens in a separate window.",
                size=15,
                color="#64748B",
            ),
            ft.Container(
                content=ft.Column(
                    controls=[
                        ft.Text("Aks Masavi Shajra", size=18, weight=ft.FontWeight.BOLD),
                        ft.Text(
                            "Use this module to draw village squares/killas, add symbols/marks, "
                            "and export maps (SVG/PNG/JPG).",
                            color="#64748B",
                        ),
                        ft.Button(
                            "Open Aks Masavi Shajra",
                            icon=ft.Icons.DRAW,
                            on_click=open_shajra,
                        ),
                        status,
                    ],
                    spacing=12,
                ),
                padding=24,
                bgcolor="#FFFFFF",
                border_radius=12,
            ),
        ],
        spacing=16,
        expand=True,
    )
