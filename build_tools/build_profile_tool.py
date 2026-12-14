"""Validate a portable-build profile before PyInstaller runs (v0.2.80).

Usage::

    .\\.env\\Scripts\\python.exe build_tools\\build_profile_tool.py build_profile.json

Exit code 0 means the profile is valid; 1 prints every problem so the BAT
wrapper stops before building a misconfigured EXE.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Running this file directly puts build_tools/ on sys.path, not the project
# root, so make ``core`` importable from the checkout.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.build_profile import (  # noqa: E402
    BuildProfileError,
    describe,
    read_profile_file,
)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    path = Path(args[0]) if args else PROJECT_ROOT / "build_profile.json"
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    try:
        profile = read_profile_file(path)
    except BuildProfileError as exc:
        print("Build profile is INVALID:", file=sys.stderr)
        for line in str(exc).splitlines():
            print(f"  - {line}", file=sys.stderr)
        print(f"File: {path}", file=sys.stderr)
        return 1
    print(f"Build profile is valid: {path}")
    for line in describe(profile):
        print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
