import sys
from pathlib import Path

# Project root directory.
# In a PyInstaller standalone build (onefile/onedir) module files live in a
# temporary extraction folder (sys._MEIPASS) that is wiped on exit, so the
# database must live NEXT TO THE EXECUTABLE instead. In normal runs the
# project root stays the repo folder (developer request: the portable app
# creates and keeps its own SQLite file where the portable file lives).
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
else:
    BASE_DIR = Path(__file__).resolve().parent.parent

# Local application data directory.
DATA_DIR = BASE_DIR / "data"

# SQLite database file.
DATABASE_PATH = DATA_DIR / "land_office.sqlite3"

# Create the data directory if it does not exist.
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Application information.
# Version history: v0.2.30 (app-wide setup warnings) -> v0.2.31
# (configurable FBR Clients copy fields + setup warning details) -> v0.2.32
# (per-client ATL surcharge PSIDs, optional challans, and archive/expiry) ->
# v0.2.33 (optional CNIC dashes on manual entry and per-card copy) -> v0.2.34
# (Naqsha spreadsheet sheet picker and dropdown/full-table column mapping) ->
# v0.2.35 (user-created Naqsha mapping fields saved with land/owner rows) ->
# v0.2.36 (manual whole-column values and per-row corrections for missing or
# wrong Naqsha details) -> v0.2.37 (Naqsha preview refresh, separated/bold
# land and owner tables, visible row status, and actionable issue/fix guidance)
# -> v0.2.38 (owner mapping/row-editor persistence and blank-owner diagnostics)
# -> v0.2.39 (editing-mode checkboxes for both datasets, safer blank-row
# diagnostics, and numbered preview issues) -> v0.2.40 (narrow retry for the
# transient CPython signal-race OSError during file picking/workbook reading,
# plus numbered, readable load-error statuses) -> v0.2.41 (guard signal.signal
# at startup so the race is retried at its source, and one-click copy for
# numbered Naqsha issues/load errors) -> v0.2.42 (worker-thread workbook scan
# and exact unraisable filter for the CPython signal-race message) -> v0.2.43
# (236C/236K schedule-choice control, rural FBR support, and DC fallback when
# no FBR schedule resolves) -> v0.2.44 (Naqsha worksheet dialog shows after a
# header-only scan; full rows are read only for the confirmed sheet) -> v0.2.45
# (large confirmed-sheet reads report row progress and use a faster empty-column
# scan) -> v0.2.46 (Naqsha XLSX reads stop at the last real data row instead of
# walking Excel's format-only maximum row, with the skipped tail reported) ->
# v0.2.47 (one-click clear for all unsaved Naqsha files/data) -> v0.2.48
# (configurable Naqsha total/share units and share sources, saved share
# snapshots, and exact checkage warnings) -> v0.2.49 (opt-in Naqsha rounding
# for display/checkage, parsed areas before storage, or display only, with
# global/fixed/per-column precision and saved rounding context) -> v0.2.50
# (blank-row Khewat entry and user-marked required/optional fields) -> v0.2.51
# (None-safe DC/FBR schedule search, rate list, summary, and cadastral filters)
# -> v0.2.52 (Naqsha rounding rechecks immediately; per-column Raqba rounding
# also drives totals/checkage so tiny checkage artifacts clear) -> v0.2.53
# (global Naqsha preview defaults for totals/share units, share sources, unit
# labels, clear behavior, and rounding) -> v0.2.54 (selectable Naqsha detailed
# tables and print-friendly sheet layouts for preview and saved khewats, with
# exact source values/custom fields and generated PDF/Windows print output)
# -> v0.2.55 (frozen one-per-khewat Naqsha Alif snapshots built only from saved
# data, with on-screen viewing plus PDF/print and explicit refresh) -> v0.2.56
# (Alif keeps saved corrected-share units, global LTR/RTL layout direction, and
# reusable merged header rows for land/owner tables in preview, Alif, and PDF)
# -> v0.2.57 (FBR Clients card expiry/lifetime display, configurable date
# formats, CNIC with or without dashes, settings-driven email auto-generation,
# and a password generator that always includes a capital letter and @) ->
# v0.2.58 (Naqsha Excel exports for the live preview and saved-khewat search
# results, plus read-only saved-khewat history and reuse-into-preview) ->
# v0.2.59 (Valuation Calculate tab: numbered form sections, "Same as deed area"
# for deed parties, and fractional party areas such as 1/2 or 1/4 of the deed)
# -> v0.2.60 (responsive Calculate-tab layout: fields and party rows fill the
# available width instead of leaving right-side gaps or wrapping buttons and
# checkboxes under unrelated inputs).
# -> v0.2.61 (same responsive layout treatment applied app-wide: Dashboard,
# Area Calculator, FBR Clients, DC Rates, Naqsha, and Settings).
# -> v0.2.62 (Naqsha Bay/Jeem Stage 9A: additive possession, custom-column,
# Wanda-plan, and frozen-snapshot schema plus service-layer calculations and
# validation; no Bay/Jeem UI or output yet).
# -> v0.2.63 (Naqsha Bay Stage 9B: saved-khewat Bay screen with manual
# possession entry, signed-difference toggle, heading language, custom-column
# manager, frozen snapshot, and Bay PDF/Excel/print output).
# -> v0.2.64 (Naqsha Jeem Stage 9C: saved-khewat Jeem screen for manual Wanda
# plans, owner/land-part split checks, owner-limit and multi-Wanda settings,
# frozen snapshot, and Jeem PDF/Excel/print output).
# -> v0.2.80 (build-profile portable EXE: per-page normal/locked/hidden modes,
# feature switches for imports/exports/printing/backups/database switching/
# registration lock, and record limits, all read from build_profile.json).
# -> v0.2.81 (build-profile expansion: per-page feature/limit overrides,
# Area Calculator and Calculate estimate cooldowns, page-aware Settings, full
# and valuation-limited preset profiles with with-tests/no-tests BATs, and a
# writable test temp folder in the portable build script).
# -> v0.2.82 (limited builds hide the remaining cooldown time: a blocked action
# says it is limited and to try again later, without a countdown).
# -> v0.2.83 (FBR Clients card: mark the full payment as received without
# opening Edit; CNIC copy is digits-only by default and dashed when the
# adjacent checkbox is ticked).
# -> v0.2.84 (Valuation & Taxes: copy a DC/FBR schedule ID from the rates tab
# and fetch that exact schedule on the Calculate tab by ID).
APP_NAME = "Land Office Manager"
APP_VERSION = "0.2.84"
