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
- **Snap (point snapping)**: Top toolbar `Snap` checkable button (`Ctrl+Shift+X`, also Command Palette / Keyboard Shortcuts) enables/disables snapping at any time and stays synced with `Symbols / Village Marks` -> `Snap` (`Enable snap`, `Step`, `Karam/Foot/Meter`; default 1 Karam). When ON, point placement, line drawing, corridor drawing, text placement, vertex insert, and symbol/vertex/text dragging snap to the step or to an active guide; a small green cross marks the exact snapped point on canvas and the status bar shows `Snap: x, y karams`. When OFF, placement is completely free (including guides).
- **Pan (Photoshop-style)**: hold **Space + left-drag** with any tool (Line, Corridor, Point, Text, etc.) for a temporary Hand pan without adding points; release Space to resume drawing. Top toolbar `Hand` (`H`) is an explicit pan tool, and **middle-mouse drag** also pans anywhere. OpenHand/ClosedHand cursors show pan mode.
- **Line drawing**: enable line drawing, left-click to add points, then Finish line (or right-click/double-click) to save segmented line.
- **Boundary/cut**: mark boundary sides and apply straight cut distance from a side.
- **Rulers & guides**: Right dock `Properties / Palettes` -> `Scale / Display` (`Show rulers / crosshair`, `Show guide lines`, `Snap to guides`, `Ruler unit`, guide add/remove/clear). Right-click the top/left ruler to add a guide; drag a guide on canvas to reposition.
- **Border units (ruler-style karam graduations)**: Right dock `Properties / Palettes` -> `Scale / Display` -> `Border units view` (`Off`, `Selected killa`, `Selected square`, `Complete map`; default OFF) and `Border unit step` (1-100 karam, default 5). Ticks/labels follow square and killa borders. Shortcut: `Ctrl+Shift+M` toggles Off ↔ last chosen scope; canvas right-click -> `Border units` submenu selects a scope directly. Also in Command Palette / Keyboard Shortcuts.
- **Squares per row**: Right dock `Properties / Palettes` -> `Scale / Display` -> `Squares per row (layout)` (spinbox, 1-200). `Add N squares (row)` / quick add uses this row width and serpentine wrapping.
- **Text / labels (text layers)**: Top toolbar `Text` (Ctrl+7) and Right dock `Properties / Palettes` -> `Text / Labels` with tabs. Text controls include: font/size/color/style/caps/tracking/scale/opacity, alignment/line spacing/rotation, per-side padding + paragraph space before/after + first-line indent, background/outline/shadow with separate opacities and corner radius, text frame W/H (auto-fit), copy/paste text style, fit frame to text, apply alignment to all text, layer show/hide/lock/order/position, and small `i` info buttons on controls with usage examples.
  - `Text`: multi-line text, layer name, X/Y karam position + `Set position`, frame width/height (karam, 0=auto) + `Auto size frame`, `Place text (click map)`, `Add text at left`, `Apply style to selected text`, `Duplicate text`, `Delete selected text`, and the Layers list.
  - `Character`: editable font family, size, color + `Pick`, bold/italic/underline/strikethrough, caps (Normal/UPPERCASE/Small caps), vertical position (Normal/Superscript/Subscript), tracking, horizontal scale, opacity.
  - `Paragraph`: alignment (Left/Center/Right/Justify), line spacing (leading), rotation, text box padding.
  - `Effects / Layer`: visible/lock checkboxes, background color + opacity, outline color + width, shadow color + dx/dy/blur, `Bring text layer forward`, `Send text layer backward`.
  - Canvas: drag selected text to move; drag the corner handle to resize the text frame; drag the top rotate handle to rotate. Right-click -> `Text` submenu and `Settings -> Keyboard Shortcuts...` include text-layer actions (including `Ctrl+Shift+T` to duplicate). Locked layers cannot be moved or edited; hidden layers are not drawn or selected.
- **Corridor (Road / Stream / Sam)**: Right dock `Properties / Palettes` -> `Corridor / Road / Stream / Sam`. Choose `Storage` (`Corridor list` or `Village symbol (polyline)` - changing it converts the selected corridor), `Input method` (`Click polyline on map` or `Per-killa entry`, switchable anytime), `Type`, `Name`, `Unique number`, `Width (karam)` (constant by default), `Next point width` (optional per-point expand/shrink override), `Color`, `Label every (karam)` (editable anytime; repeats `Name + Number` every N karams along the corridor), and `Area unit` (K-M-F / Square Karams / Kanal-Marla-Sarsai / Acres) for corridor area display. Corridor labels on map show width and total area (e.g. `W:10k A:...`).
  - **Click-polyline drawing**: click `Draw corridor on map` (`Ctrl+8`) then left-click map points; numbered dots, dashed segments, and a rubber-band line to the cursor are shown while drawing. Each click adds a draft point (shown in `Draft points history`). Right-click/double-click/`Enter` or `Finish corridor` to save; `Cancel corridor`/`Esc` discards draft. Middle-mouse drag, `Space` + left-drag, or the `Hand` tool (`H`) pans while drawing; `Backspace`/`Delete` or `Ctrl+Z` removes the last draft point (`Ctrl+Y`/`Ctrl+Shift+Z` restores it).
  - **Per-killa entry**: select a killa on canvas, choose `Per-killa mode`:
    - `Edge crossing`: set `Killa side crossed` (North/South/East/West), `Measure first edge from` (reference side), and `First edge distance (karam)`. `Second edge (auto)` = first edge + `Width (karam)` (example: first edge 10, width 10 => second edge 20 from same reference side). Adds one centerline point for that killa edge; repeat for the next killa.
    - `Corner offset`: describe a road/stream from a killa corner using two offsets. Set `Corner anchor` (NW/NE/SE/SW), the offset along the first (horizontal) side from the corner, the offset along the second (vertical) side from the corner, and optional `Segment length (karam)` (blank = exact distance between the two edge anchors). Example: `NW` corner, `5` karams along North toward East, `5` karams along West toward South, width `10` => two edge-anchored centerline points across that corner. A live preview shows the computed description and anchors.
    - Click `Add corridor point(s) for selected killa`; repeat for next killas and the corridor line connects points across killas.
  - **Draft points history**: table shows `X/Y/Width/Source` for current draft points. You can select a row and `Update selected point` or `Delete selected point` anytime before finishing. `Load selected corridor to draft` loads an existing corridor's points for editing (then delete old corridor and finish the new one).
  - **Segmented polyline / line drawing** (`Symbols / Village Marks` -> `Line drawing`): left-click adds numbered dots and dashed segments with a rubber-band preview; right-click/double-click/`Enter` or `Finish line` saves a polyline symbol; `Backspace`/`Delete`/`Ctrl+Z` removes the last draft point, `Ctrl+Y`/`Ctrl+Shift+Z` restores it, middle-mouse drag / `Space` + left-drag / `Hand` tool (`H`) pans, `Esc` cancels.
  - Corridors are non-destructive translucent overlays. `Show remaining karams` previews per-killa remaining N/S/W/E karams and areas (also on canvas) without modifying killas; `Apply corridor cut to killas` is an explicit, undoable split that keeps each affected killa selectable (it does not create separate corridor-strip killa divisions). Choose `Killa cut method` before preview/apply:
    - `Centerline split (2 sides, recommended)` (default): cuts each crossed killa along the road centerline entry-to-exit chord; a normal crossing gives exactly 2 clean sub-sections and corner-only touches are ignored (e.g. the V-shaped sample road in `shajra/with_distorted_killa.json` gives 2 parts for killa 12 instead of 6).
    - `Merged strip cleanup`: clips by corridor strip, drops tiny slivers and merges adjacent pieces.
    - `Detailed strip cut (previous method)`: keeps every strip-segment cut piece (can create many sub-sections at sharp bends).
  - `Corridors` list selects a corridor, `Delete selected corridor` removes it. Also in top toolbar `Corridor`, canvas right-click -> `Tool` / `Corridor`, Command Palette, and `Settings -> Keyboard Shortcuts...`.
- **Unsaved changes**: the window title shows `*` when the current document has unsaved edits. Closing the window, starting `New`, or `Open` prompts with **Save / Discard / Cancel** so work is not lost silently.
- **File menu & recent documents**: `File` menu provides `New project`, `Open project`, `Save project`, `Save project as...`, `Recent Files` (up to 10 most recently opened/saved projects, missing files skipped), `Clear recent files`, and `Exit Shajra`. Recent paths are stored in `~/.land_office/shajra_recent.json`; existing toolbar buttons remain available as quick shortcuts.

- **Killa names & Find**: Right dock `Properties / Palettes` -> `Split / Killa` (`Killa name`, `Set selected killa name`), `Scale / Display` (`Show killa names`), and Top toolbar `Find:` (Ctrl+F).
- **Workspace**: Tools/Properties/Info docks are movable/detachable; save/load/reset workspace layout.
- **Hover color settings**: `Settings -> Settings...` or canvas right-click -> `Settings...` — `Enable hover color` checkbox, `Hover color` field + `Pick`, `Save`/`Cancel`. Persisted in `~/.land_office/shajra_settings.json` (defaults: enabled, `#E8F0FE`); turning it off removes all hover styling.
- **Command palette**: press **Right Shift twice** within 1500 ms with no other key in between (a single Shift, left Shift, or Shift + another key does not trigger it), or `Ctrl+Shift+P` (Top toolbar `Command Palette`) — every Shajra feature/command is listed and searchable here.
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
