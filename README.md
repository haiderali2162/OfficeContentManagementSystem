# Land Office Management System

Desktop application for land registry, property, and office workflows (Punjab, Pakistan context). Built with Python, Flet, SQLAlchemy, and SQLite.

## Main Modules

- **Dashboard** — overview.
- **FBR Clients** — client records, search/filter, grid/list views.
- **Area Calculator** — land area calculations and unit conversions.
- **Valuation & Taxes** — DC rates, valuation estimates, taxes/fees (only use verified official rates/rules).
- **Naqsha (Alif / Bay / Jeem)** — land-related table preparation with export/import workflows.
- **Aks Masavi Shajra** — standalone PySide6 drawing module for village map (squares/killas/symbols/lines/export).
- **Settings** — preferences, backups/database options (depending on build profile).
- **Help / User Manual** — in-app searchable guide.

## Requirements

- Python 3.x (project uses a local virtual environment in `.env/` on this workspace)
- Dependencies from `requirements.txt`

Install:

```bash
pip install -r requirements.txt
```

## Run

Main app (Flet):

```bash
python app.py
```

Shajra standalone module (PySide6):

```bash
python -m shajra
```

## Aks Masavi Shajra (Quick Guide)

- **Squares**: add 1/N squares, choose start position, add by row/col, re-layout.
- **Selection**: click killa; Ctrl+click for multi-select.
- **Edit**: move/rename/resize/delete killa, split killa.
- **Symbols**: add symbol to selected killa(s), or use point placement for exact snapped karam coordinates.
- **Line drawing**: enable line drawing, left-click to add points, then Finish line (or right-click/double-click) to save segmented line.
- **Boundary/cut**: mark boundary sides and apply straight cut distance from a side.
- **Workspace**: Tools/Properties/Info docks are movable/detachable; save/load/reset workspace layout.
- **Shortcuts**: configurable in Settings -> Keyboard Shortcuts (defaults include Ctrl+Z/Ctrl+Y/Ctrl+P).
- **Export**: SVG/PNG/JPG/PDF.

## Data Safety

- Do not delete or overwrite the live database.
- Take backups before risky operations.
- Use temporary/test databases for automated tests.
- Treat client/credential data as sensitive.

## Tests

Run tests with pytest:

```bash
python -m pytest -q
```

For targeted runs, use the relevant test files only (recommended during development).

## Notes

- Tax/DC rates and legal fees must be verified against authoritative sources before being treated as official.
- Build/profile options may hide/lock features depending on the configured build profile.
