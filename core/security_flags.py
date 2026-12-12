"""Build-time switch for the application registration lock (v0.2.75).

Normal builds always enable the registration lock. A developer can build a
restriction-free copy without editing source code:

* EXE build: ``build_portable_exe.bat --no-security``. The spec then adds
  ``build_tools/rthook_no_security.py``, which sets ``sys._landoffice_no_security``
  inside the frozen application only.
* Source run: set the environment variable ``LANDOFFICE_NO_SECURITY=1``.

A frozen build never reads the environment variable, so shipping a normal EXE
cannot be unlocked by setting it.
"""

from __future__ import annotations

import os
import sys

_TRUE_VALUES = {"1", "true", "yes", "on"}


def security_enabled() -> bool:
    """Return ``False`` only when this build intentionally has no lock."""
    # Set by the PyInstaller runtime hook bundled into --no-security builds.
    if getattr(sys, "_landoffice_no_security", False):
        return False
    # A source checkout may be launched without the lock for development.
    # Frozen builds ignore the environment so the flag cannot unlock a
    # distributed EXE.
    if not getattr(sys, "frozen", False):
        return (
            (os.environ.get("LANDOFFICE_NO_SECURITY") or "").strip().lower()
            not in _TRUE_VALUES
        )
    return True
