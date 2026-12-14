# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Land Office Manager SINGLE-FILE portable build.

Build with:  .\\.env\\Scripts\\python.exe -m PyInstaller app.spec --noconfirm

Everything (Python runtime, DLLs, packages, the Flet desktop client archive)
is packed into ONE executable: dist/LandOfficeManager_v<version>_<timestamp>.exe.
Copy that single file anywhere and run it — no other files are needed.

The database is created and kept NEXT TO THE EXE (core/config.py resolves
the data directory from the executable location when frozen, so the
portable app carries its own SQLite file). The Settings page can switch to
a different database at any time; SQLite paths there must be absolute,
which keeps the switch working no matter where the exe was launched from.

Note: a one-file build extracts itself to a temp folder at every start, so
the first window appears a few seconds slower than an onedir build.
"""

from datetime import datetime
from pathlib import Path
import os
import re
import shutil

block_cipher = None

# v0.2.80: bundle the developer's build profile (page locks, feature switches,
# limits). build_with_profile.bat validates the file and points
# LANDOFFICE_BUILD_PROFILE at it. The fixed bundled name is what
# core.build_profile looks for inside the frozen EXE.
_PROFILE_SOURCE = Path(
    os.environ.get("LANDOFFICE_BUILD_PROFILE") or "build_profile.json"
)
if not _PROFILE_SOURCE.exists():
    raise SystemExit(
        f"Build profile not found: {_PROFILE_SOURCE}. "
        "Run build_with_profile.bat or restore build_profile.json."
    )
_PROFILE_BUNDLE = Path("build_tools/build_profile.bundled.json")
_PROFILE_BUNDLE.parent.mkdir(parents=True, exist_ok=True)
shutil.copyfile(_PROFILE_SOURCE, _PROFILE_BUNDLE)
print(f"Build profile: {_PROFILE_SOURCE} -> {_PROFILE_BUNDLE}")

# v0.2.75: build a restriction-free EXE from the same source without editing
# any code. ``build_portable_exe.bat --no-security`` sets this environment
# variable before PyInstaller runs; the runtime hook below then tells
# core.security_flags that this build intentionally has no registration lock.
_NO_SECURITY = (
    os.environ.get("LANDOFFICE_BUILD_NO_SECURITY") or ""
).strip().lower() in {"1", "true", "yes", "on"}
if _NO_SECURITY:
    print("Security: DISABLED for this build (--no-security).")
else:
    print("Security: registration lock ENABLED for this build.")

# Portable builds carry their version and build time in the file name so an
# older EXE can never be mistaken for a newer distribution copy.
_config_text = Path("core/config.py").read_text(encoding="utf-8")
_version_match = re.search(r'APP_VERSION\s*=\s*"([^"]+)"', _config_text)
APP_VERSION = _version_match.group(1) if _version_match else "unknown"
BUILD_STAMP = datetime.now().strftime("%Y%m%d_%H%M%S")
EXE_NAME = f"LandOfficeManager_v{APP_VERSION}_{BUILD_STAMP}"
print(f"Portable build output: {EXE_NAME}.exe")

first_party_modules = [
    "core.__init__",
    "core.area_engine",
    # v0.2.80: runtime reader for the bundled build profile.
    "core.build_profile",
    "core.config",
    "core.database",
    "core.database_config",
    "core.database_copy",
    "core.models",
    "core.search",
    "core.security",
    # v0.2.75: build-time registration-lock switch.
    "core.security_flags",
    "ui.__init__",
    "ui.app_shell",
    "ui.file_location",
    "ui.flet_compat",
    "ui.navigation",
    "ui.pages.__init__",
    "ui.pages.area_calculator",
    "ui.pages.clients",
    "ui.pages.dashboard",
    "ui.pages.dc_rates",
    "ui.pages.naqsha",
    "ui.pages.placeholder",
    "ui.pages.settings",
    "ui.pages.valuation",
    "services.__init__",
    "services.area_export_service",
    "services.area_history_service",
    "services.atl_psid_archive_service",
    "services.atl_psid_service",
    "services.backup_service",
    # v0.2.81: per-build wait time between calculator/estimate actions.
    "services.build_cooldown_service",
    # v0.2.31: built-in client field formatting for one-click copy buttons.
    "services.client_copy_service",
    "services.client_import_service",
    "services.client_service",
    "services.dashboard_service",
    "services.dc_rate_duplicate_service",
    "services.dc_rate_service",
    "services.estimate_service",
    "services.logging_service",
    "services.naqsha_alif_service",
    "services.naqsha_layout_service",
    "services.naqsha_service",
    "services.registry_fee_service",
    # v0.2.75: offline registration lock and OS-native unlock storage.
    "services.registration_service",
    "services.schedule_lookup_service",
    "services.settings_service",
    # v0.2.30: app-wide setup warning collector used by the shell/Settings.
    "services.setup_warning_service",
    "services.tax_service",
    "services.valuation_report_service",
    "services.valuation_service",
]

third_party_modules = [
    # Flet desktop runtime + assets (the client window).
    "flet",
    "flet_desktop",
    "flet_desktop.version",
    "flet_desktop.win_taskbar",
    "flet_platform_assets",
    # Spreadsheet / report extras.
    "reportlab",
    "reportlab.lib",
    "reportlab.lib.pagesizes",
    "reportlab.pdfbase",
    "reportlab.pdfbase.ttfonts",
    "reportlab.platypus",
    "odf",
    "odf.element",
    "odf.grammar",
    "odf.attrconverters",
    "odf.namespaces",
    "odf.opendocument",
    "odf.style",
    "odf.table",
    "odf.text",
    "odf.teletype",
    "arabic_reshaper",
    "arabic_reshaper.config",
    "bidi",
    "bidi.algorithm",
    # Database driver (optional in source, required by the default build).
    "sqlite3",
]

hiddenimports = first_party_modules + third_party_modules

a = Analysis(
    ["app.py"],
    pathex=["."],
    binaries=[],
    datas=[
        # The Flet desktop client archive: bundled so the portable app does
        # not need a one-time download on first start.
        (
            ".env/Lib/site-packages/flet_desktop/app/flet-windows.zip",
            "flet_desktop/app",
        ),
        # App icon in PNG form (the .ico is applied to the exe itself).
        ("icon1.png", "."),
        # v0.2.80: the validated build profile (pages/features/limits).
        (str(_PROFILE_BUNDLE), "."),
    ],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=(
        ["build_tools/rthook_no_security.py"] if _NO_SECURITY else []
    ),
    excludes=[
        # Large frameworks the app never imports.
        "tkinter",
        "matplotlib",
        "numpy",
        "pandas",
        # NOTE: PIL/Pillow must NOT be excluded — flet_platform_assets and
        # reportlab import it at module top level, and excluding it broke
        # the frozen startup ("excluded module named PIL" killed the app).
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# SINGLE-FILE build: all binaries, packages, and data are packed into the
# EXE itself (no _internal folder, no COLLECT step). At runtime the bundle
# extracts to a temp folder (sys._MEIPASS) while the database is created
# next to the real exe (core/config.py uses sys.executable when frozen).
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name=EXE_NAME,
    icon="icon.ico",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
