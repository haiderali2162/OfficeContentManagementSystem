"""Developer tool: create the 1000-character registration key file (v0.2.75).

Usage (from the project root):

    .\\.env\\Scripts\\python.exe tools\\generate_registration_key.py
    .\\.env\\Scripts\\python.exe tools\\generate_registration_key.py --force
    .\\.env\\Scripts\\python.exe tools\\generate_registration_key.py --path D:\\keys\\lo.txt

The app itself never reads or creates this file; it is a developer deliverable
that can be stored separately and pasted into the hidden Settings registration
dialog. Existing valid files are kept unless ``--force`` is supplied.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from services import registration_service  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--path",
        default=None,
        help=(
            "Where to write the key file. Defaults to "
            f"{registration_service.KEY_FILE_NAME} in the project root."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Replace an existing key file even when it already holds a valid key.",
    )
    parser.add_argument(
        "--print-only",
        action="store_true",
        help="Print a fresh key without writing any file.",
    )
    args = parser.parse_args()

    if args.print_only:
        key = registration_service.generate_registration_key()
        print(key)
        return 0

    target = registration_service.ensure_key_file(args.path, force=args.force)
    key = registration_service.read_key_file(target)
    if not key:
        print(f"ERROR: {target} does not contain a valid key.", file=sys.stderr)
        return 1
    print(f"Wrote {registration_service.KEY_LENGTH}-character key to: {target}")
    print("Keep this file private; anyone with the key can register a copy.")
    print()
    print(key)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
