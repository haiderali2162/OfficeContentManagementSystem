"""Shared pytest fixtures.

v0.2.80: a normal source run reads the project-root ``build_profile.json`` so a
developer can test a build profile before building. Tests must not depend on
whatever profile currently sits in that file, or the suite would change meaning
whenever the developer edits it (and could even hide pages that a test expects).

This autouse fixture points the profile loader at a path that does not exist,
so ``core.build_profile.get_profile`` falls back to the permissive default
profile (all pages ``normal``, all features on, all limits ``0``). A test that
needs a restriction installs its own profile with
``core.build_profile.use_profile(...)``. The real ``build_profile.json`` is
never modified.
"""

from pathlib import Path

import pytest

from core import build_profile


@pytest.fixture(autouse=True)
def isolated_build_profile(monkeypatch, tmp_path):
    """Run each test against the default profile, not the live project file."""
    monkeypatch.setattr(
        build_profile,
        "_profile_location",
        lambda: Path(tmp_path) / "absent_build_profile.json",
    )
    build_profile.reset_profile_cache()
    yield
    build_profile.reset_profile_cache()
