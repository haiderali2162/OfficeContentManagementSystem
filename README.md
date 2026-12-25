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
- **Rulers & guides**: Right dock `Properties / Palettes` -> `Scale / Display` (`Show rulers / crosshair`, `Show guide lines`, `Snap to guides`, `Ruler unit`, guide add/remove/clear). Right-click the top/left ruler to add a guide; drag a guide on canvas to reposition.
- **Border units (ruler-style karam graduations)**: Right dock `Properties / Palettes` -> `Scale / Display` -> `Border units view` (`Off`, `Selected killa`, `Selected square`, `Complete map`; default OFF) and `Border unit step` (1-100 karam, default 5). Ticks/labels follow square and killa borders. Shortcut: `Ctrl+Shift+M` toggles Off ↔ last chosen scope; canvas right-click -> `Border units` submenu selects a scope directly. Also in Command Palette / Keyboard Shortcuts.
- **Squares per row**: Right dock `Properties / Palettes` -> `Scale / Display` -> `Squares per row (layout)` (spinbox, 1-200). `Add N squares (row)` / quick add uses this row width and serpentine wrapping.
- **Text / labels (text layers)**: Top toolbar `Text` (Ctrl+7) and Right dock `Properties / Palettes` -> `Text / Labels` with tabs:
  - `Text`: multi-line text, layer name, X/Y karam position + `Set position`, frame width/height (karam, 0=auto) + `Auto size frame`, `Place text (click map)`, `Add text at left`, `Apply style to selected text`, `Duplicate text`, `Delete selected text`, and the Layers list.
  - `Character`: editable font family, size, color + `Pick`, bold/italic/underline/strikethrough, caps (Normal/UPPERCASE/Small caps), vertical position (Normal/Superscript/Subscript), tracking, horizontal scale, opacity.
  - `Paragraph`: alignment (Left/Center/Right/Justify), line spacing (leading), rotation, text box padding.
  - `Effects / Layer`: visible/lock checkboxes, background color + opacity, outline color + width, shadow color + dx/dy/blur, `Bring text layer forward`, `Send text layer backward`.
  - Canvas: drag selected text to move; drag the corner handle to resize the text frame; drag the top rotate handle to rotate. Right-click -> `Text` submenu and `Settings -> Keyboard Shortcuts...` include text-layer actions (including `Ctrl+Shift+T` to duplicate). Locked layers cannot be moved or edited; hidden layers are not drawn or selected.
- **Corridor (Road / Stream / Sam)**: Right dock `Properties / Palettes` -> `Corridor / Road / Stream / Sam`. Choose `Storage` (`Corridor list` or `Village symbol (polyline)` — changing it converts the selected corridor), `Input method` (`Click polyline on map` or `Per-killa entry`, switchable anytime), `Type`, `Name`, `Unique number`, `Width (karam)` (constant by default), `Next point width` (optional per-point expand/shrink override), `Color`, `Label every (karam)` (editable anytime; repeats `Name + Number` every N karams along the corridor). Click `Draw corridor on map` (`Ctrl+8` tool) and left-click points, then right-click/double-click or `Finish corridor`; or select a killa and use `Killa entry side`, `From side (karam)`, `To side (karam)` + `Add corridor step from selected killa`. Corridors are drawn as non-destructive translucent overlays. `Show remaining karams` previews per-killa remaining N/S/W/E karams and areas (also on canvas) without modifying killas; `Apply corridor cut to killas` is an explicit, undoable split that creates remaining parts and corridor strip killas. `Corridors` list selects a corridor, `Delete selected corridor` removes it. Also in top toolbar `Corridor`, canvas right-click -> `Tool` / `Corridor`, Command Palette, and `Settings -> Keyboard Shortcuts...`.
- **Killa names & Find**: Right dock `Properties / Palettes` -> `Split / Killa` (`Killa name`, `Set selected killa name`), `Scale / Display` (`Show killa names`), and Top toolbar `Find:` (Ctrl+F).
- **Workspace**: Tools/Properties/Info docks are movable/detachable; save/load/reset workspace layout.
- **Hover color settings**: `Settings -> Settings...` or canvas right-click -> `Settings...` — `Enable hover color` checkbox, `Hover color` field + `Pick`, `Save`/`Cancel`. Persisted in `~/.land_office/shajra_settings.json` (defaults: enabled, `#E8F0FE`); turning it off removes all hover styling.
- **Command palette**: press `Shift` twice within ~1500 ms with no other key in between (Ctrl+Shift or a single Shift does not trigger it), or `Ctrl+Shift+P` (Top toolbar `Command Palette`) — every Shajra feature/command is listed and searchable here.
- **Shortcuts**: `Settings -> Keyboard Shortcuts...` (also canvas right-click -> `Keyboard Shortcuts...`) — every command is listed with a searchable `Action` name, `Key`, and an editable `Shortcut` (blank disables it). The `Action`, `Key`, and `Shortcut` columns are resizable by dragging column borders (initial widths 380/200/300) with full shortcut text and tooltips. Defaults include Ctrl+R (rulers/crosshair on/off), Ctrl+G (guide lines on/off), Ctrl+Z/Ctrl+Y (undo/redo), Ctrl+F (find), Ctrl+P (point placement).
- **Export**: `Export` menu supports SVG/PNG/JPG/PDF and `Export selected killa (PNG)...`.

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
