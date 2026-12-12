"""Build-time security switch tests (v0.2.75)."""

from __future__ import annotations

import sys

from core import security_flags


def test_source_run_is_locked_by_default(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.delenv("LANDOFFICE_NO_SECURITY", raising=False)
    assert security_flags.security_enabled() is True


def test_source_run_can_be_unlocked_with_environment_variable(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    monkeypatch.setenv("LANDOFFICE_NO_SECURITY", "1")
    assert security_flags.security_enabled() is False


def test_frozen_build_ignores_the_environment_variable(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("LANDOFFICE_NO_SECURITY", "1")
    assert security_flags.security_enabled() is True


def test_frozen_build_uses_the_runtime_hook_flag(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_landoffice_no_security", True, raising=False)
    assert security_flags.security_enabled() is False
