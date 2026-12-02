# NAQ plan — Naqsha Alif / Bay / Jeem

**Last updated:** 2026-12-01
**Current authorized stage:** NAQ-1 only  
**Rule:** Do not begin NAQ-2 or any later stage until the developer explicitly approves it.

This file is a reminder of what has already been decided and what remains. The
current work request is the four preview issues written by the developer in
`improvements.txt`; that file must be preserved exactly as written.

**Out-of-plan note (v0.2.43):** a separate production issue in Valuation &
Taxes was fixed: 236C/236K now use a matched FBR schedule for rural or urban
deeds, fall back to DC when no FBR schedule exists, and expose an explicit
FBR/DC basis selector. This does not start NAQ-2 templates or any later stage.

## NAQ-1 — Import, mapping, and preview fixes

### Already implemented before the current fixes

- Paste or read Land Details (Dataset A) and Owner Details (Dataset B) from
  the Punjab Zameen portal or spreadsheet files.
- Multi-sheet workbooks list every worksheet and ask the user to confirm the
  land/khasran sheet and the owner sheet. Sheet suggestions are advisory only;
  nothing is loaded until the user confirms.
- Two mapping methods: field-by-field dropdowns and a full-table dialog that
  shows every source row. Completely blank columns are detected, shaded, and
  ignored unless the user explicitly assigns them.
- User-created custom fields are saved in `app_settings` and their values are
  saved with each land/owner row.
- Whole-column manual values and per-row corrections are available in the
  full-table dialog. A whole-column value is used only when there is no usable
  source column; a row edit always wins. These are current-import overlays,
  not reusable presets or templates.
- Preview groups rows by khewat, normalizes areas through the existing area
  engine, compares owner/land totals (checkage), and recalculates owner shares
  from their areas.

### Current fixes (v0.2.37)

- **Stale preview:** every **Build preview & checkage** click clears the old
  preview and hides the save section before rebuilding, so a corrected mapping
  is never judged against an old table.
- **Table separation:** the preview shows bold **Land Details (Dataset A)**
  and **Owner Details (Dataset B)** headings with a visible divider/gap.
- **Visible row errors:** both preview tables include a **Status** column. The
  owner table is rendered whenever owner rows exist, including rows with
  parsing errors.
- **Issue → fix guidance:** an advisory panel reports missing owner mapping,
  unmatched khewats, checkage mismatches, and row errors, each with a concrete
  next action. It uses the correction-applied mapping, so manual fills are not
  falsely reported as missing.
- **Dataset B mapping/row editors (v0.2.38):** the owner full-table dialog
  rebuilds its mapping view from the saved mapping on every open, a column the
  user maps is no longer treated as ignored, owner rows keep the same per-row
  editing controls as Khasran, and all-blank owner rows get an explicit
  map/fill error instead of a table with only `Status: OK`.
- **Editing toggle and numbered issues (v0.2.39):** both full-table dialogs get
  an **Enable editing mode** checkbox that persists through whole-column fills;
  the blank-row diagnostic now checks the mapped source columns before blaming
  the mapping; and every advisory issue has a unique, stable `NAQ-xxx` code
  shown in the issue panel and on the affected row's Status.
- **Signal-race load fix (v0.2.40):** the exact transient CPython
  `OSError: Signal N ignored due to race condition` is retried once by the file
  picker and up to three times by workbook reading (including wrapped reader
  errors). Persistent load failures show numbered, readable statuses instead of
  a raw traceback.
- **Signal guard and copyable errors (v0.2.41):** the same race is now retried
  at its true source in `signal.signal()` before Flet starts, so it cannot
  surface later inside workbook scanning. Numbered Naqsha issues and load
  statuses are selectable and have one-click copy buttons.
- **Worker-thread scan (v0.2.42):** because CPython signal handlers only run in
  the main thread, workbook bytes are scanned in a worker thread. A narrow
  `sys.unraisablehook` filter suppresses only the exact signal-race message.
- **Fast worksheet dialog (v0.2.44):** the dialog now appears after a
  header-only sheet summary instead of a full workbook read. Full rows are read
  only for the sheet the user confirms, still in a worker thread with the same
  signal-race retry. The suggestion remains advisory; the user still chooses.
- **Large-sheet read progress (v0.2.45):** a large confirmed sheet reports row
  counts while it is read, then shows a separate column-preparation message.
  Blank-column detection now makes one pass over the rows.
- **Last-used-row detection (v0.2.46):** a confirmed XLSX sheet is measured from
  its worksheet XML so format-only rows up to Excel's `1,048,576`-row maximum are
  skipped rather than read one by one. Progress totals use the real last data
  row, source row numbers stay unchanged, formulas still count as data, and the
  load status reports any skipped empty tail. Excel's row maximum is a format
  limit; more rows require a different file format such as CSV or ODS.
- **Clear loaded data (v0.2.47):** a single button clears all unsaved Naqsha
  files/data, mappings, corrections, and preview state. Saved khewat records and
  custom field definitions are not touched.
- **Totals and share sources (v0.2.48):** both preview tables now have one
  totals-unit control (marla, sq ft, kanal, sarsahi). Corrected shares use one
  unit for numerator and denominator; each side can come from owner Raqba, owner
  total, selected land rows, or a manual value as appropriate. A plain manual
  number uses the selected unit, while explicit area forms remain accepted. The
  selected unit, sources, values, and land rows are snapshotted with each saved
  owner row through an additive `share_calculation_json` column. `NAQ-009` now
  shows exact unrounded totals and the exact difference; `NAQ-013` reports share
  calculation problems rather than silently falling back. **Clear all loaded
  files/data** resets these controls too. Saved khewat records and custom field
  definitions remain untouched.
- **Opt-in rounding (v0.2.49):** the preview now exposes rounding scope
  (display + checkage with exact saved areas, parsed areas before totals and
  storage, or display only with exact checkage), precision mode (one global
  method/decimals, one method at fixed 2 decimals, or per-column settings),
  method (half-up, floor, ceiling), and decimal places. Only Raqba, corrected
  shares, and totals/checkage are rounded; identifiers are never changed.
  Defaults are exact, so no existing result moves until a method is chosen.
  The preference lives in `app_settings` (`naqsha.rounding`) and each saved
  khewat stores its context in an additive `rounding_json` column; legacy
  records stay empty and exact. `NAQ-009` explains when display-only rounding
  intentionally leaves an exact checkage warning.
- **Khewat field workflow (v0.2.50):** a preview-level Khewat field fills only
  blank Khewat cells in both datasets at any stage, then rebuilds grouping and
  checkage without overwriting existing numbers or source text. A **Field
  requirements** dialog marks any built-in/custom field required or optional
  per dataset; flags live in `app_settings` (`naqsha.required_fields`). Blank
  required fields produce advisory `NAQ-014` warnings but do not block saving;
  Khewat No. remains mandatory at save time because it is the grouping key.
- **Rounding/checkage follow-up (v0.2.52):** rounding controls rebuild the
  preview immediately, so checkage and `NAQ-009` reflect the latest choice
  without a separate click. Switching to per-column precision starts from the
  visible global method/decimals instead of reverting to exact. If both Raqba
  columns use the same rounding, totals/checkage inherit it when their own
  method is exact; an explicit non-exact totals method still wins. The preview
  note and `NAQ-009` fix text name the effective totals rounding, and the
  exact source areas remain preserved.
- **Persistent preview defaults (v0.2.53):** the global Settings page now has a
  **Naqsha — preview defaults** category for new previews: totals unit,
  corrected-share unit, share numerator/denominator sources, unit labels beside
  preview totals, and whether clearing loaded data restores the saved defaults.
  The same category exposes the shared rounding scope, precision, method,
  decimals, and per-column choices. Units/sources/flags live in the additive
  `app_settings` key `naqsha.preview_defaults`; rounding continues to use
  `naqsha.rounding`. Totals remain exact in marla internally; the selected unit
  only controls display. Saved khewat records keep their own rounding snapshot,
  and clearing Naqsha data never changes saved records or custom fields.
- This stage does **not** add templates, Alif/Bay/Jeem document rendering,
  exports, history, legal rates, or tax logic.

### Authoritative decisions for NAQ-1

- Sheet suggestions are hints only; the user always confirms the sheet.
- Both dropdown and full-table mapping are supported.
- Blank columns are ignored/marked, not silently mapped.
- Custom fields are saved with records.
- Manual completion covers all Naqsha fields. Whole-column fill applies only
  when no usable source column exists; per-row edits happen in the full-table
  dialog; changes affect the current import only.

## Deferred stages — not started

### NAQ-2 — Naqsha templates

Design and implement selectable Naqsha/Alif-style layouts for viewing or
printing the imported/previewed data. Must preserve the exact source values,
row order, khewat grouping, area units, and any user-added fields. No data
rewrite and no invented official formatting rules.

### NAQ-3 — Alif document model

Model the Alif record structure and rendering separately from import storage.
Confirm with the developer what an Alif document must contain before coding.
Keep this additive to the existing Naqsha models and avoid changing saved
rows.

### NAQ-4 — Exports and reports

Add appropriate exports/reports for imported/previewed and saved Naqsha data
(Excel/PDF/print as supported elsewhere in the app). Include khewat, source
sheet/cell context, units, checkage, warnings, and generation date. Test that
generated files open and contain the expected data.

### NAQ-5 — Saved history, Bay, and Jeem

Add history/reuse workflows and Bay/Jeem support only after the developer
confirms the required fields and rules. Preserve saved Alif/import records and
never repurpose them as Bay/Jeem records.

## Guardrails for every NAQ stage

- Keep business logic in `services/` and `core/`, not in Flet event handlers.
- Use `Decimal` for exact area arithmetic and reuse `core/area_engine.py`.
- Use temporary SQLite databases in tests; never modify the live database to
  make a test pass.
- Verify Flet 1.0.4 APIs before using controls/dialogs/events.
- Report exact test commands and outcomes; stop at the authorized stage.
