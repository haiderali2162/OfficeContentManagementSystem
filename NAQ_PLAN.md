# NAQ plan — Naqsha Alif / Bay / Jeem

**Last updated:** 2026-12-04
**Current authorized stage:** NAQ-4 (Excel exports) and the NAQ-5 history/reuse
work implemented (v0.2.58); Bay/Jeem deferred pending developer-confirmed
fields/rules.
**Rule:** Do not begin Bay/Jeem or any later stage until the developer
explicitly approves it and supplies the required field/rule definitions.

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

## NAQ-2 — Naqsha templates (v0.2.54)

### Implemented

- Added a **Naqsha layout** selector with two layouts: **Detailed tables**
  (the existing separated land/owner tables with status columns) and **Naqsha
  sheet (print-friendly)**.
- The selector drives both the live preview and the saved-khewat viewer. A saved
  khewat keeps its own rounding snapshot; the layout only changes presentation.
- The Naqsha sheet shows the location hierarchy, khewat grouping, land and owner
  rows in source order, source `area_text` values, user-added custom fields, and
  totals/checkage. It does not rewrite rows, reorder them, drop custom values, or
  invent official column rules.
- Added **Save preview PDF…**, **Print preview PDF**, and equivalent saved-record
  actions. PDFs are generated with the installed `reportlab` dependency and
  direct printing reuses the existing Windows print helper.
- The sheet is explicitly labelled an application layout, not an official
  government Alif form.
- Added service tests for exact values/order/custom fields, saved-record
  snapshots, PDF bytes and filenames, layout normalization, and print errors;
  page tests cover the preview selector, saved-dialog selector, and print path.

### Authoritative decisions for NAQ-2

- Layouts are display-only and preserve the imported data exactly.
- Both preview data and saved khewat records use the same selector.
- PDF and Windows printing are included; no new dependency was added.
- No official Alif field definitions, legal rules, or invented formatting were
  introduced. NAQ-3 remains responsible for a confirmed Alif document model.

## NAQ-3 — Alif document snapshots (v0.2.55)

### Implemented

- Added an additive `naqsha_alif_documents` table. Each row is a frozen Alif
  snapshot for one saved `naqsha_records` khewat and is linked by a unique
  `record_id` foreign key with `ON DELETE CASCADE`.
- Added `services/naqsha_alif_service.py`. It builds the Alif snapshot from
  **existing saved Naqsha data only**: location hierarchy, Khewat/Khatoni,
  source note, source-order land and owner rows, exact `area_text` values,
  custom values, totals, checkage, and the saved rounding context. It does not
  add official government fields, rates, legal rules, or formatting.
- The snapshot is built with the NAQ-2 sheet layout and labelled as an
  application-generated Alif record. It is not presented as an official
  government form.
- Creating or refreshing the snapshot never rewrites imported/saved land or
  owner rows. An existing snapshot stays frozen when the khewat is edited or
  re-saved; **Create / refresh from khewat** explicitly replaces it from the
  current saved data.
- Added saved-record **Alif** actions in the Naqsha page: view the snapshot,
  create or refresh it, save the Alif PDF, and print it. PDFs reuse the NAQ-2
  `reportlab` renderer and the existing Windows print helper. The Alif filename
  uses the `alif_` prefix.
- Added focused service and page tests for exact values/order/custom fields,
  freeze/refresh behaviour, JSON serialisability, missing records, cascade
  deletion, PDF bytes/filenames, print calls, the create/view/refresh dialog,
  the no-snapshot guards, and the saved PDF path.

### Authoritative decisions for NAQ-3

- One saved khewat equals one Alif document; Bay and Jeem remain NAQ-5.
- Only existing Naqsha data is used; no official Alif field list, rate, or
  legal rule is invented.
- Alif snapshots live in a separate additive table and can be viewed on screen,
  saved as PDF, and printed.
- Editing or re-saving a khewat does not silently update its frozen Alif
  snapshot.

### Follow-up fixes (v0.2.56)

- Alif corrected-share cells use the saved per-row share unit and
  numerator/denominator sources. Current Naqsha Settings are used only as a
  fallback for legacy rows that have no saved share snapshot.
- A global **Layout direction** (`ltr`/`rtl`) preference applies to the Naqsha
  preview, Alif dialog, saved-record view, and PDFs, not the whole application.
- Optional land/owner merged header-row templates are configured globally in
  Naqsha Settings, snapshotted into each Alif document, and support `|`
  separators, `~N` colspan, `^N` rowspan, `~*` (all remaining columns), and
  placeholders for the location/khewat totals.
- Custom header rows replace the automatic header row; uncovered columns keep
  their normal labels in the last header row. Invalid or conflicting grids are
  rejected and the previous saved template is kept.
- On-screen spans are approximated with stacked column labels (Flet
  `DataTable` cannot merge cells); PDFs use true reportlab `SPAN` merges and
  honour the direction setting.

## NAQ-4 — Excel exports and reports (v0.2.58)

### Implemented

- **Save preview Excel…** exports the current preview to a formatted `.xlsx`
  workbook with `Summary`, `Land Details`, `Owner Details`, `Warnings`, and
  `Notes` sheets. It includes location/khewat context, source sheet names when
  loaded, exact normalized marla plus source Raqba text, the selected display
  unit, per-khewat totals/checkage, built-in and custom fields, warnings, and
  the generation date.
- **Export saved Excel…** exports the current saved-khewat search result using
  the same workbook shape, with a `naqsha_saved_` filename prefix.
- Saved exports recompute totals via `summarize_naqsha_record` so historical
  records are not presented with stale totals.
- The existing PDF and Windows print actions remain available and unchanged.
- Export files are application exports only, not official government
  Alif/Bay/Jeem forms; the Notes sheet states this explicitly.

### Authoritative decisions for NAQ-4

- Excel export covers the live preview and the saved-record search result.
  A combined multi-khewat official PDF/form was not requested and is not added.
- No official rates, legal rules, or government field definitions are invented.

## NAQ-5 — Saved history, reuse, Bay, and Jeem (v0.2.58)

### Implemented

- New additive `naqsha_record_history` table stores a read-only snapshot for
  every explicit save (`created`/`updated`) and for delete (`deleted`) before
  the record is removed. Snapshots copy the location/khewat fields so they stay
  readable after deletion; `record_id` is `ON DELETE SET NULL`.
- Per-record **History** shows that khewat's audit trail; the section-level
  **All history** action shows every entry, including deleted khewats. History
  is strictly read-only — no automatic restore is performed.
- Per-record **Reuse** loads a saved khewat into the preview/save workflow,
  including location, source note, rounding snapshot, and rows. The saved
  record is unchanged until the user explicitly saves again.

### Deferred — Bay and Jeem

Bay and Jeem are **not implemented**. They require developer-confirmed required
fields, layouts, and rules. Do not invent official field definitions, rates, or
government form content, and do not repurpose Alif snapshots as Bay/Jeem.

## Guardrails for every NAQ stage

- Keep business logic in `services/` and `core/`, not in Flet event handlers.
- Use `Decimal` for exact area arithmetic and reuse `core/area_engine.py`.
- Use temporary SQLite databases in tests; never modify the live database to
  make a test pass.
- Verify Flet 1.0.4 APIs before using controls/dialogs/events.
- Report exact test commands and outcomes; stop at the authorized stage.
