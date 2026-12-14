"""Navigation/sidebar behaviour of the bundled build profile (v0.2.80)."""

from __future__ import annotations

import flet as ft
import pytest

from core import build_profile
from services import registration_service
from ui import app_shell
from ui.app_shell import AppShell
from ui.navigation import NavigationItem


class FakePage:
    def __init__(self):
        self.controls = []
        self.updates = 0

    def add(self, control):
        self.controls.append(control)

    def update(self):
        self.updates += 1


def _walk(control):
    yield control
    for child in getattr(control, "controls", []) or []:
        yield from _walk(child)
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from _walk(content)


def _find(root, data):
    return next(
        control for control in _walk(root)
        if getattr(control, "data", None) == data
    )


def _item(key: str, title: str) -> NavigationItem:
    return NavigationItem(
        key=key,
        title=title,
        description=f"{title} description",
        icon=None,
        page_builder=lambda _page, text=title: ft.Text(f"{text} page"),
    )


@pytest.fixture(autouse=True)
def reset_profile():
    build_profile.reset_profile_cache()
    yield
    build_profile.reset_profile_cache()


@pytest.fixture
def shell(monkeypatch):
    monkeypatch.setattr(
        registration_service, "is_registered", lambda: True
    )
    monkeypatch.setattr(app_shell, "visible_setup_warnings", lambda: [])
    monkeypatch.setattr(
        app_shell,
        "build_navigation",
        lambda: [
            _item("dashboard", "Dashboard"),
            _item("clients", "FBR Clients"),
            _item("naqsha", "Naqsha"),
            _item("settings", "Settings"),
        ],
    )
    return AppShell(FakePage())


def test_hidden_pages_are_not_in_the_sidebar(shell):
    build_profile.use_profile({"pages": {"clients": "hidden"}})
    shell.items = shell._build_items()
    assert [item.key for item in shell.items] == [
        "dashboard", "naqsha", "settings",
    ]


def test_locked_page_stays_in_sidebar_but_renders_a_lock_notice(shell):
    build_profile.use_profile({
        "profile_name": "client-copy",
        "application": {"show_locked_pages_in_navigation": True},
        "pages": {"naqsha": "locked"},
    })
    shell.items = shell._build_items()
    assert "naqsha" in [item.key for item in shell.items]

    shell.current_key = "naqsha"
    shell.render()
    layout = shell.page.controls[0]
    notice = _find(layout, "page_locked_notice")
    assert notice is not None
    texts = [
        control.value for control in _walk(notice)
        if isinstance(control, ft.Text)
    ]
    assert any("Naqsha is locked" in text for text in texts)
    assert any("client-copy" in text for text in texts)


def test_locked_pages_can_be_hidden_entirely(shell):
    build_profile.use_profile({
        "application": {"show_locked_pages_in_navigation": False},
        "pages": {"naqsha": "locked"},
    })
    shell.items = shell._build_items()
    assert "naqsha" not in [item.key for item in shell.items]


def test_shell_never_starts_with_an_empty_sidebar(shell):
    build_profile.use_profile({
        "pages": {
            "dashboard": "hidden",
            "clients": "hidden",
            "naqsha": "hidden",
            "settings": "hidden",
        }
    })
    shell.items = shell._build_items()
    assert shell.items
    assert len(shell.items) == 1


def test_initial_page_is_the_first_visible_page(shell):
    build_profile.use_profile({
        "pages": {"dashboard": "hidden"},
    })
    fresh = AppShell(shell.page)
    assert fresh.current_key == "clients"
