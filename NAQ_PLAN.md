# NAQ plan — Naqsha Alif / Bay / Jeem

**Last updated:** 2026-12-12
**Current authorized stage:** v0.2.79 Naqsha saved PDF formats/arrangements
(Stage D) is implemented on top of v0.2.78. Stage 9E (Jeem
land-area improvements) is at
v0.2.66,
Stage 9D (remaining-area/live-totals) is at v0.2.65, Stage 9C (Jeem
screen/outputs) is at v0.2.64, Stage 9B (Bay screen/outputs) is at v0.2.63, and
Stage 9A (schema/services) is at v0.2.62. Permanent Urdu heading integration and
full manual GUI regression remain deferred.
**Rule:** Do not begin Bay/Jeem or any later stage until the developer
explicitly approves it and supplies the required field/rule definitions.

This file is a reminder of what has already been decided and what remains. The
current work request is the Naqsha PDF improvements written by the developer in
`improvements.txt`; that file must be preserved exactly as written.

## v0.2.79 — Naqsha saved PDF formats/arrangements (Stage D)

Added saved full-PDF format presets to Bay and Jeem, completing the
`improvements.txt` PDF list:

- Added a **PDF formats…** dialog to both settings rows. The developer can name
  and save the current PDF setup, apply a saved setup, or delete one. Existing
  print options remain unchanged.
- A preset captures the full PDF setup for that form: page size, orientation,
  and custom size; top heading text and visibility; the header detail show/hide
  flags and source/note/disclaimer text; heading, table-heading, body, and
  footer fonts and sizes; both column-hiding maps (`hidden_columns` and
  `pdf_hidden_columns`); and the status A/B/C/D arrangement (layout, order,
  positions, rows, current-land and previous-status flags). Jeem presets also
  capture `pdf_section_layout` and `pdf_direction`.
- General form settings such as heading language, on-screen area format, export
  area unit, editable heading labels, and the negative-sign option are
  deliberately not captured. Applying a preset leaves them unchanged.
- Presets are stored per form in the existing `app_settings` JSON under
  `naqsha.pdf.formats.bay` and `naqsha.pdf.formats.jeem`. Names are
  case-insensitive and unique (saving an existing name replaces it); the list
  is capped at 50 entries. Applying merges the preset into the current settings
  and runs the existing Bay/Jeem normalizer, so obsolete or invalid values fall
  back safely.
- No database schema change or migration was needed. No saved khewat, plan,
  snapshot, official rate, legal rule, or existing label was changed.
- Tests: `12 passed` for the new format-preset service tests; `52 passed` for
  the Bay/Jeem page tests (including the new dialog tests); `106 passed` for the
  related PDF, font, service, and output files.

## v0.2.78 — Naqsha all-output column hiding (Stage C)

Added a separate saved `hidden_columns` map to Bay and Jeem:

- Added a **Columns…** dialog to both settings rows. Unchecked columns are
  dropped from the on-screen read-only A/B/C/D summary tables, the Excel
  workbook, and the PDF. The older **PDF columns…** dialog and its
  `pdf_hidden_columns` setting are unchanged; PDF output hides the union of
  both selections.
- Editable entry rows are never filtered. The Bay working table and Jeem Wanda
  plan keep every input column, including possession, share, and area fields.
- Excel applies the selection to the main tables, the A/B/C/D status blocks,
  the previous owner/land sheets, and the Jeem all-Wanda summary. Screen
  summary tables use table-specific key lists, so a hidden key that does not
  exist in a given table is ignored.
- If every column of a screen summary table is hidden, that table shows an
  "All columns are hidden for this table." message instead of breaking.
- Added a shared `filter_column_indices()` and reused `filter_columns()` in
  `services/naqsha_pdf_service.py` for the PDF, Excel, and screen helpers.
  `normalize_hidden_columns()` now documents both saved maps.
- No database schema change or migration was needed. The setting stays in the
  existing `app_settings` JSON; no saved plan, snapshot, official rate, or
  existing label was changed.
- Tests: `130 passed` for the Bay/Jeem service, output, page, and PDF heading
  files; `32 passed` for the PDF column/header/heading/service and font
  helpers; full suite `872 passed, 4 pre-existing warnings` (the
  `tests/test_dc_rate_page.py` un-awaited-coroutine warnings only).

## v0.2.77 — Naqsha PDF fonts and sizes (Stage B)

Added saved PDF font selection for Bay and Jeem:

- Added `pdf_heading_font`, `pdf_heading_size`, `pdf_table_heading_font`,
  `pdf_table_heading_size`, `pdf_body_font`, `pdf_body_size`,
  `pdf_footer_font`, and `pdf_footer_size` to both forms' existing settings.
  Defaults preserve the current PDF look (15 pt heading, 6.1 pt table heading,
  8 pt body, 7 pt footer).
- Added `services/naqsha_font_service.py` for TTF/OTF discovery across Windows,
  macOS, and Linux font folders, saved file-name normalization, cached Urdu
  glyph checks, reportlab registration, and fallback warnings.
- Added a **PDF fonts…** dialog to both settings rows. It lists every
  discoverable system TTF/OTF font and validates the selected file. A font that
  cannot be loaded, is a CFF-outline OTF that reportlab cannot embed, or lacks
  the Urdu glyphs used by the shaper falls back to the existing built-in
  Unicode font and prints a warning in the PDF.
- Heading size also scales section captions; body size scales narrative text
  and table rows (table rows stay compact at 6.1 pt when body is the default
  8 pt). Footer font and size are applied to the page footer.
- No database schema change or migration was needed. The settings stay in the
  existing `app_settings` JSON; no saved plan, snapshot, official rate, or
  existing label was changed.
- Tests: `95 passed` for the font, Bay/Jeem output, page, and heading files.

## v0.2.76 — Naqsha Jeem grouped PDF layout (Stage A)

Started the new Naqsha PDF request with the Jeem arrangement:

- Added saved `pdf_section_layout` (`grouped` default, `classic` retained) and
  `pdf_direction` (`auto` default, `ltr`, `rtl`) settings to
  `services/naqsha_jeem_service.py`.
- `grouped` prints the previous owners, then previous land, then each Wanda's
  owners and assigned land together, followed by that Wanda's
  difference/checkage note. The previous block is printed once. `classic`
  keeps the earlier A/B/C/D section order.
- `auto` direction uses right-to-left when the heading language is Urdu or
  both. Right-to-left reverses each table's column order and right-aligns its
  cells.
- Added `jeem_grouped_layout_entries()` in
  `services/naqsha_jeem_output_service.py` so the print order is testable
  without parsing PDF bytes. Hidden PDF columns are applied in the same
  entries.
- Added a **PDF layout…** dialog to the Jeem settings row.
- No database schema change or migration was needed; the new fields stay in
  the existing `app_settings` JSON. No saved plan, snapshot, or official rate
  was changed.
- Tests: `71 passed` for the Jeem service, output, and page files.

## v0.2.75 — Offline registration lock

Implemented the security lock from `improvements.txt`:

- Added `services/registration_service.py`: validates the 1000-character key
  (`LO1SEC01` + 928 hex body + 64-char HMAC-SHA256 signature), signs a
  registration record with a second secret, and stores it in an OS-native
  per-user location — Windows registry `HKCU\Software\LandOffice\Registration`,
  macOS preferences, or an XDG JSON file on Linux. The app database and app
  folder are never used. The record is version-independent so registration
  survives future versions. Only a SHA-256 hash of the key is stored.
- Added `core/security_flags.py` for a build-time switch. Normal builds are
  locked; `build_portable_exe.bat --no-security` sets
  `LANDOFFICE_BUILD_NO_SECURITY=1`, and `app.spec` adds the
  `build_tools/rthook_no_security.py` runtime hook to disable the lock in that
  EXE without any source change. Source runs can use
  `LANDOFFICE_NO_SECURITY=1`.
- `ui/app_shell.py` shows only **Valuation & Taxes** and a reduced **Settings**
  page in lock mode, and blocks navigation to every other page.
- `ui/pages/valuation.py` keeps the Calculate tab usable but disables save,
  export, print, batch export, history export, khewat save, and saved-estimate
  export actions. The Tax / fee rules tab stays fully usable.
- `ui/pages/dc_rates.py` allows exactly one schedule import in lock mode,
  passes `lock_limit=25_000` to the service, and keeps existing rows. The
  service silently drops rows above the cap and returns `truncated_count`.
- The reduced Settings page holds the hidden registration target: 20 clicks
  within 20 seconds opens the dialog to paste the key or enter the developer
  name/phone/email.
- Added `tools/generate_registration_key.py` (developer deliverable) and
  `REGISTRATION_KEY.txt` (gitignored). The app never reads or creates the key
  file.
- Added tests for the service, build switch, locked navigation, locked
  valuation controls, locked settings, and locked DC-rate cap. No database
  schema change was needed.

- Tests: `19 passed` for registration/security services; `2 passed` for the
  locked DC-rate service cap; `50 passed` for settings and app-shell; `66
  passed` for the valuation page; `28 passed` for the DC-rate page; `841
  passed, 4 pre-existing warnings` for the full suite.

## v0.2.74 — PDF header detail visibility and text overrides

Implemented item 4 of the new Naqsha wishlist (show/hide/update the PDF header
details around the top heading):

- Added PDF-only header options to the Bay and Jeem settings:
  `pdf_show_location`, `pdf_show_generated`, `pdf_show_summary`,
  `pdf_show_source`, `pdf_show_note`, `pdf_show_disclaimer`, plus editable
  `pdf_source_text`, `pdf_note_text`, and `pdf_disclaimer_text`.
- The totals/checkage summary line stays computed from the saved document; only
  its visibility can change.
- Added shared `normalize_pdf_header_settings()` and
  `build_pdf_header_lines()` in `services/naqsha_pdf_service.py`. The output
  builders supply their computed values (location, generation time, summary,
  note, source, disclaimer) and append only the enabled lines.
- Added a **PDF header…** dialog to both forms with checkboxes for each line and
  text fields for the source, note, and disclaimer. Empty override text falls
  back to the saved source note, plan note, or built-in disclaimer.
- On-screen and Excel output are unchanged; these options apply only to the
  PDF.
- No database schema change or migration was needed. No saved data was
  rewritten and no official rate, legal rule, or form definition was added.

- Tests: `8 passed` for the shared header helpers; `68 passed` for the
  output/page batch; `248 passed` for the full `test_naqsha*.py` set. See the
  stage report for the full-suite result.

## v0.2.73 — Editable top heading and reusable heading templates

Implemented item 3 of the new Naqsha wishlist (update or hide/show the top
heading and reuse saved headings across naqshas):

- Added `pdf_title` (custom top heading text, empty means the built-in title)
  and `pdf_show_title` (print the heading in the PDF) to the Bay and Jeem
  settings. Both stay in the existing `app_settings` JSON.
- Added a **Top heading…** dialog to both forms. It edits the heading text,
  toggles its PDF visibility, and can save the current heading as a named
  template or apply/delete a saved template.
- Templates are global (`naqsha.pdf.heading_templates`) so they can be reused
  on any Bay or Jeem naqsha. A template stores the heading text, its
  visibility, and the current editable heading labels; applying it merges only
  the label keys the destination form uses.
- Shared helpers live in `services/naqsha_pdf_service.py`:
  `normalize_pdf_title_settings()`, `normalize_heading_templates()`,
  `save_heading_template()`, `delete_heading_template()`, and
  `apply_heading_template()`.
- The custom title flows into the PDF and Excel title rows. The show/hide
  checkbox affects the PDF only; the on-screen table is unchanged.
- No database schema change or migration was needed. No saved data was
  rewritten and no official rate, legal rule, or form definition was added.

- Tests: `6 passed` for the shared title/template helpers; `70 passed` for the
  title, output, and page tests; `236 passed` for the full `test_naqsha*.py`
  set; `799 passed, 4 pre-existing warnings` for the full suite.

## v0.2.72 — PDF-only column visibility

Implemented item 2 of the new Naqsha wishlist (hide/show selected columns of a
section in the PDF):

- Added a saved `pdf_hidden_columns` map to the Bay and Jeem settings. It groups
  column keys by table (`main`, `previous_owner`, `previous_land` for Bay;
  `current_owner`, `current_land`, `previous_owner`, `previous_land`,
  `wanda_summary` for Jeem).
- Added shared `normalize_hidden_columns()` and `filter_columns()` helpers in
  `services/naqsha_pdf_service.py`. Filtering keeps row/total alignment and
  returns an empty table when every column is hidden so the caller can skip it.
- Added a **PDF columns…** dialog to both Bay and Jeem. Unchecked columns are
  stored in `pdf_hidden_columns` and removed only while building the PDF; the
  on-screen table and Excel workbooks keep every column.
- Bay section A columns (for example `Relation` and `Father / husband`) and its
  previous owner/land blocks can be hidden. Jeem Wanda owner/land tables, the
  B/C/D status blocks, and the all-Wanda totals table each have their own
  column selection.
- No database schema change or migration was needed. The selection stays in the
  existing `app_settings` JSON. No saved data was rewritten and no official rate
  or legal rule was added.

- Tests: `3 passed` for the shared column helpers; `62 passed` for the
  Bay/Jeem output and service files; `36 passed` for the Bay/Jeem page files;
  `225 passed` for the full `test_naqsha*.py` set; `788 passed, 4 pre-existing
  warnings` for the full suite.

## v0.2.71 — Row/column status-section board

Implemented item 1 of the new Naqsha wishlist (better arrangement, row-wise and
column-wise, with drag-and-drop):

- Added a `board` value to the shared status-layout model in
  `services/naqsha_service.py`. A saved `status_rows` grouping (for example
  `[['A','B'], ['C','D']]`) drives both the on-screen sections and the PDF/Excel
  section order. The older row, column, 2×2 grid, and free-placement layouts are
  unchanged.
- Added `normalize_status_rows()`, `status_rows_for()`, and
  `visible_status_rows()`. Rows are de-duplicated, missing A/B/C/D codes are
  appended to the last row, and `status_order` is flattened from the row order
  while in board mode. Non-board layouts drop `status_rows` so switching layouts
  recomputes the order.
- The **Arrange status sections…** dialog now has a draggable board: each
  section is a drag chip, rows are drop lanes, dragging a chip onto another swaps
  them, and dragging onto a lane moves it there. Presets: **Single row**,
  **2 columns**, **Vertical**, and **Add row**. The advanced order and X/Y
  controls are retained for the non-board layouts.
- The read-only status area renders board rows in the saved grouping; other
  layouts keep their existing rendering.
- No database schema change or migration was needed. Settings stay in the
  existing `app_settings` JSON. No saved data was rewritten and no official rate
  or legal rule was added.

- Tests: `40 passed` for `test_naqsha_status_layout.py` plus the Bay/Jeem
  service files; `34 passed` for the Bay/Jeem page files; `218 passed` for the
  full `test_naqsha*.py` set; `781 passed, 4 pre-existing warnings` for the full
  suite (`tests/test_dc_rate_page.py` un-awaited-coroutine warnings only).

## v0.2.70 — Configurable PDF page orientation and size

Implemented the fourth and final of the new Naqsha upgrades:

- Added a shared `services/naqsha_pdf_service.py` that owns the accepted
  orientation names, the standard page-size list, normalization, and
  point-size resolution. Both Bay and Jeem use it.
- Added a **PDF page setup…** button to the Bay and Jeem settings rows. The
  dialog chooses portrait/landscape, a standard size (A0–A6, B0–B6, C0–C6,
  Letter, Legal, Tabloid, Ledger, Government Letter/Legal, Junior Legal, Half
  Letter, 11×17), or a custom width and height in millimetres.
- Custom dimensions are validated between 50 and 2000 mm. Invalid values keep
  the previous saved dimensions and show a clear inline message rather than
  saving partial data.
- Defaults preserve the old output exactly: landscape A4 (custom fallback
  `210 × 297` mm). Orientation decides which side is the width, including for
  custom sizes.
- The chosen setup is saved per form in the existing `app_settings` JSON. It
  applies to PDF output only; the on-screen tables and Excel workbooks keep
  their current layout.
- No database schema change or migration was needed. No saved data was
  rewritten and no official rate or legal rule was added.

- Tests: `93 passed` for the targeted PDF/page/service output files;
  `212 passed` for the full `test_naqsha*.py` set; `775 passed, 4 pre-existing
  warnings` for the full suite. The MediaBox is parsed from generated Bay/Jeem
  PDFs to prove the configured size is used.

## v0.2.69 — Arrangeable A/B/C/D status sections

Implemented the third of the four new Naqsha upgrades:

- Bay and Jeem now split the previous/current summaries into four read-only
  sections: **A** current owners, **B** current land, **C** previous owners, and
  **D** previous land. The editable working table/Wanda plan stays in its own
  panel, so arranging the summaries never rewrites saved Alif/Bay/Jeem data.
- Added a **Status layout** selector with row, column, 2×2 grid, and free
  placement. Free placement uses a `ft.Stack` grid; sections can be dragged
  onto another section to swap their saved X/Y grid cells.
- Added **Arrange status sections…** with up/down ordering, X/Y position fields,
  and the previous-status/current-land visibility toggles. The order and
  positions are saved per form in `app_settings` alongside the existing
  headings.
- Default order is `C, D, A, B` to keep the previous-before-current reading
  order. Bay has no separate current-land entry, so section B reuses the saved
  land rows and starts hidden; Jeem section B is the current Wanda land plan and
  starts visible.
- PDF renders the visible sections in the saved order. Bay section A is the
  existing main table; Jeem section A is the main Wanda plan. Excel adds an
  ordered **Status sections** sheet while keeping the existing **Previous
  status** sheet.
- No schema change was needed. Existing rows, snapshots, and user data were not
  rewritten, and no official rate or legal rule was added.

## v0.2.68 — Readable corrected shares and K-M-F ownership display

Implemented the first two of the four new Naqsha upgrades:

- Corrected shares now display a compact, readable ratio in the chosen unit
  (for example `25.433824/43` marla, `6918/11696 sq ft`, `1-5-118/2-3-0` in
  K-M-F) instead of the huge exact reduced fraction. The exact reduced numerator
  and denominator are still stored in `share_numerator`/`share_denominator`.
- Legacy rows that already stored an unreadable exact fraction are re-rendered
  compactly from the saved `share_calculation` snapshot. Stored share text and
  historical snapshots are not rewritten.
- Already-short saved shares (for example `1/2`) are kept unchanged for their
  saved unit and for K-M-F.
- K-M-F ownership boxes always show K-M-F (for example `1-5-118`) instead of
  `25.4338m`. The exact marla value is carried separately in the editor and is
  only re-parsed when the user edits the text, so totals and saved data keep
  full precision.
- The same hidden exact value is carried through Bay possession entry, Jeem
  ownership and land-part entry, auto-generated Wandas, area-unit correction,
  and save handlers.
- Land-part boxes keep their stored text (K-M-F by default, or the unit chosen
  with **Correct area units**); only ownership/possession boxes follow the
  selected K-M-F display rule.
- No schema change was needed and no data was rewritten.

## v0.2.67 — Status blocks, editable headings, and Wanda units

Implemented the eight requested Naqsha improvements:

- Bay and Jeem now show a read-only **Previous status** block built from the saved
  Alif owner and land rows beside the editable **Current status** work. The blocks
  sit side by side and follow the page direction (previous on the right in RTL).
- The previous/current status headings are editable and saved in `app_settings`
  with the other Bay/Jeem headings. **Edit status headings…** writes them.
- The previous status block can be hidden with **Show previous status**; the
  setting is saved and is also honoured by PDF and Excel output.
- Jeem has top-level **Wanda ownership unit** and **Wanda share unit** selectors.
  Ownership entry and auto-generation use the ownership unit, while each owner's
  stored share is re-rendered in the share unit. Both settings are saved.
- The Wanda form now shows each selected owner's share beside the ownership area.
- Live total checks compare the displayed values, so a K-M-F display rounding
  difference no longer reports a false mismatch under the checks.
- **Correct area units** rewrites all visible Bay possession boxes or Jeem owner
  and land-part boxes in the selected unit without changing the underlying area.
- PDF and Excel default to the standard Kanal-Marla-Feet notation, with a saved
  **Export area unit** setting for an explicit override; the Bay on-screen
  **Area format** setting is separate from the export unit.
- No schema change was needed. Existing rows, snapshots, and user data were not
  rewritten, and no official rate or legal rule was added.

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

Bay and Jeem were deferred in NAQ-5. Stage 9A (below) adds the schema,
settings, and service-layer calculations only; their UI and outputs remain
deferred. Do not invent official field definitions, rates, or government form
content, and do not repurpose Alif snapshots as Bay/Jeem.

## NAQ-6 - Bay/Jeem Stage 9A: schema, settings, services (v0.2.62)

### Authoritative decisions confirmed by the developer

- Bay and Jeem are Patwari-created working forms, not official government
  forms. The application does not label them official or unofficial.
- Bay possession is entered manually per saved owner. The difference is
  `possession - ownership`; Kami and Beshi are always positive magnitudes in
  their own columns. A setting controls whether a signed negative difference
  is also shown.
- Bay allows user-defined global columns. Each column declares a source
  (owner field, owner custom field, possession, ownership, difference, Kami,
  Beshi, manual entry, or arithmetic formula) and whether/how it participates
  in checkage.
- Jeem is a manual partition plan referencing saved owners and land rows. It
  needs at least two Wandas. An owner may appear in multiple Wandas only when
  the setting allows it.
- By default an owner cannot be assigned more ownership across Wandas than the
  original Alif ownership. Turning the setting off permits it but keeps a red
  warning.
- Split Killa parts (for example `1/1` and `1/2`) must sum exactly to the
  original parcel. All Wandas together must equal the khewat total. Mismatches
  are highlighted/warned.
- Headings are Urdu-primary with editable English/Urdu mappings stored in
  `app_settings`. Permanent heading editing in the Settings page is part of the
  later UI stage.
- Bay/Jeem snapshots are frozen per khewat and refreshed only explicitly,
  mirroring Alif.

### Implemented in Stage 9A

- Additive models: `NaqshaBayPossession`, `NaqshaBayCustomColumn`,
  `NaqshaBaySnapshot`, `NaqshaJeemPlan`, `NaqshaJeemWanda`,
  `NaqshaJeemWandaOwner`, `NaqshaJeemWandaLandPart`, `NaqshaJeemSnapshot`, plus
  `NaqshaRecord` relationships. Existing tables/columns are untouched.
- `services/naqsha_formula_service.py` validates/evaluates small arithmetic
  formulas using `ast` with `{field}` placeholders; calls, attribute access,
  strings, comparisons, and `eval` are rejected.
- `services/naqsha_bay_service.py` covers settings and heading mapping, custom
  column CRUD, manual possession, Kami/Beshi calculation, checkage totals, a
  JSON-safe document builder, and frozen snapshot CRUD.
- `services/naqsha_jeem_service.py` covers settings and heading mapping, plan
  normalization/save/get/delete, structural validation, Wanda/owner/split and
  grand-total validation, a JSON-safe document builder, and frozen snapshot
  CRUD. Freezing is refused while blocking errors remain.
- Tests: `tests/test_naqsha_bay_service.py` and
  `tests/test_naqsha_jeem_service.py` use temporary SQLite databases.

## NAQ-7 - Bay Stage 9B: screen and outputs (v0.2.63)

### Implemented in Stage 9B

- Saved-khewat list now has a per-record **Bay** button. The dialog reuses the
  saved Alif owner/land rows, adds a manual possession field per owner, and
  recalculates Kami/Beshi/Barabar, totals, and checkage without touching saved
  rows.
- Bay settings exposed on the screen: signed-difference column, heading
  language (Urdu, English, Urdu/English), and area display format
  (Kanal-Marla-Feet default, or exact decimal Marla). Settings persist through
  the existing `app_settings` Bay settings key. The area format applies to
  ownership, possession, Kami, Beshi, difference, and totals in the screen,
  PDF, and Excel output.
- Per-owner **= Ownership** checkbox in the possession column copies the exact
  saved ownership area into possession. Clean values use Kanal-Marla-Feet
  (`4-0-0`); fractional values use an exact marla form (`25.4338m`) so the
  copied value round-trips without rounding through square feet.
- Global Bay custom-column manager: add/edit/delete columns, choose source
  (owner field, owner custom field, possession, ownership, difference, Kami,
  Beshi, formula, manual), enter manual values per owner, and mark a column for
  checkage on the ownership or possession side.
- Frozen snapshot workflow mirrors Alif: **Create / refresh snapshot** freezes
  the current saved possession and settings; **Save Bay PDF…**, **Save Bay
  Excel…**, and **Print Bay** require that snapshot and do not silently follow
  later edits.
- `services/naqsha_bay_output_service.py` builds the shared Bay table, PDF,
  Excel workbook (Bay/Warnings/Notes sheets), location-based filenames, and
  Windows print path. `services/naqsha_layout_service.py` now exposes the shared
  Unicode font, Urdu shaping, and filename-token helpers used by both Naqsha and
  Bay output.
- Tests: `tests/test_naqsha_bay_output_service.py` and
  `tests/test_naqsha_bay_page.py`.

### Still deferred

- Stage 9C: Jeem UI and outputs. (Implemented in NAQ-8 below.)
- Stage 9D: Urdu heading integration into the Settings page and full regression
  including manual GUI verification.

## NAQ-8 - Jeem Stage 9C: screen and outputs (v0.2.64)

### Implemented in Stage 9C

- Saved-khewat list now has a per-record **Jeem** button. The dialog starts with
  the required two Wandas and lets the Patwari add or remove Wandas, add owners
  to a Wanda, and add split land parts to a Wanda. Owners and land parts are
  chosen from the saved Alif rows; selecting a row fills its saved area, which
  may be overridden.
- Split Killa parts (for example `1/1` and `1/2`) are entered manually against a
  saved land row. Validation requires the split parts to add back to the original
  parcel and all Wandas to equal the khewat total.
- Jeem settings exposed on the screen: **Allow one owner in multiple wandas** and
  **Limit owners to original Alif ownership** (both default on), plus the heading
  language (Urdu, English, Urdu/English). Turning the ownership limit off permits
  over-ownership but keeps the red warning in the validation list.
- Saving the plan runs the Wanda ownership-vs-land, split-parcel, per-owner
  limit, duplicate-Wanda, and khewat-total checks and lists every issue. A draft
  may save with numerical warnings, but the frozen snapshot is refused while
  blocking errors remain (the page shows the service error).
- Frozen snapshot workflow mirrors Alif and Bay: **Create / refresh snapshot**
  freezes the saved plan; **Save Jeem PDF…**, **Save Jeem Excel…**, and **Print
  Jeem** require that snapshot and do not silently follow later edits.
- `services/naqsha_jeem_output_service.py` builds per-Wanda owner and land-part
  tables, a per-Wanda summary, PDF, Excel workbook (Jeem/Issues/Notes sheets;
  Issues only when issues exist), location-based filenames, and the Windows print
  path. Individual areas print exactly as typed; Wanda and grand totals print as
  decimal marla.
- Tests: `tests/test_naqsha_jeem_output_service.py` (`5 passed`) and
  `tests/test_naqsha_jeem_page.py` (`5 passed`). Combined Jeem set: `19 passed`.
  Naqsha regression: `166 passed`. Full suite: `718 passed, 4 pre-existing
  warnings`.

### Still deferred

- Stage 9D: Urdu heading integration into the Settings page (permanent editable
  English↔Urdu mapping) and full regression including manual GUI verification.

## NAQ-9 - Jeem Stage 9D: remaining-area and live-totals improvements (v0.2.65)

### Implemented in Stage 9D

- Owner remaining area is now ordered by Wanda: the amount available for a
  Wanda is the original Alif ownership minus what the owner already received in
  earlier Wandas, clamped at zero. Fully used owners appear red with a `fully
  used` note and are disabled in later Wanda dropdowns; the owner and land lists
  support search.
- The same owner cannot be selected twice in one Wanda from the screen; the
  duplicate option is greyed/disabled and the service still rejects duplicates.
- Each owner row shows the remaining area for that Wanda and an immediate
  warning when the typed area exceeds it. A persisted **Allow exceeding
  remaining here** checkbox (default off) records a deliberate per-row override.
  Over-limit rows remain blocking errors when the global limit is on and the
  row is unchecked; a checked row becomes a red warning and is included in the
  frozen snapshot.
- Added an **Area display unit** selector (K-M-F default, Marla, Square feet,
  Kanal, Sarsahi) for on-screen remaining areas and live totals. Saved output
  keeps decimal-marla totals.
- Each Wanda shows a live ownership/land/difference/status line, and the checks
  area shows a live all-Wanda vs khewat total before saving.
- Added the additive `allow_exceed_ownership` column to
  `naqsha_jeem_wanda_owners` and the `migrate_naqsha_jeem_owner_columns`
  startup migration; existing plans default to off.
- Tests: service remaining/override/format tests, page search/disable/override/
  live-total/unit tests, and a legacy-schema migration test.
- Verification: targeted Jeem/migration set `75 passed`; full `test_naqsha*.py`
  set `163 passed`; full suite `726 passed, 4 pre-existing warnings`
  (`tests/test_dc_rate_page.py` un-awaited-coroutine warnings only).

### Still deferred

- Manual GUI verification of dropdown search, red/disabled options, override
  persistence, unit switching, and live totals in the running Flet app.

## NAQ-10 - Jeem Stage 9E: land-area entry improvements (v0.2.66)

### Implemented in Stage 9E

- Land remaining now follows the Wanda order, mirroring owners: each land row's
  available area is the original Alif area minus what earlier Wandas already
  assigned, clamped at zero. The land dropdown is searchable and shows
  `remaining …`, `fully used in this Wanda` (red), or `already in this Wanda`
  (grey/disabled) so a fully used or repeated land row cannot be chosen again in
  the same Wanda.
- The service flags `land_exceeds_remaining_in_wanda` when a Wanda reuses more
  area than the land row has left for that Wanda, and
  `land_part_duplicate_in_wanda` when the same part label appears twice in one
  Wanda. Part labels stay globally unique, and saving still rejects the same
  part twice in one Wanda with a clear message.
- Changing an owner or land selection now always refreshes the area box with the
  newly selected row's saved area instead of keeping stale text.
- Each owner and land row has a transient **Add / subtract area** checkbox. It
  opens a base area plus an Add/Subtract amount, calculates through the shared
  area engine, and writes the result back into the existing area box. Nothing
  extra is persisted; no schema change or migration was needed.
- Area boxes now advertise the accepted shorthand: `4-0-0`, `1k10m`, `10f`,
  `1k10f`, `1-10`, and a bare number meaning Kanal. The parser already supported
  these; this makes the supported formats visible.
- Added **Auto-generate next Wanda**. It builds an unsaved Wanda from every
  owner's remaining ownership and every land row's remaining area, skips rows
  with nothing left, and generates the next split part number (`1`, then `1/1`,
  `1/2`, … with nested `1/1/1`, `1/1/2`, …). Generated values stay editable, and
  the action reports when nothing remains to add.
- Added a pure `remaining_land_by_wanda()`, `area_entry_text()`,
  `next_part_label()`, `calculate_area_change()`, and `build_auto_wanda()` to
  `services/naqsha_jeem_service.py`. No official rate or legal rule was added.
- Tests: service tests for land remaining/clamping, split-label sequences,
  calculator add/subtract and shorthand round-trips, auto-Wanda generation and
  skip/exhausted behaviour, and per-Wanda duplicate/full-use checks; page tests
  for remaining/disabled land options, selection refresh, inline calculator,
  duplicate highlighting, and auto-generate prefill/empty behaviour.
- Verification: targeted Jeem service/page set `37 passed`; full `test_naqsha*.py`
  set `179 passed`; full suite `742 passed, 4 pre-existing warnings`
  (`tests/test_dc_rate_page.py` un-awaited-coroutine warnings only).
  `improvements.txt` was not modified.

### Still deferred

- Manual GUI verification of land remaining labels, disabled options, the inline
  calculator, selection refresh, and auto-generated Wanda numbering in the
  running Flet app.
- Persisting the calculator mode/operands is intentionally not implemented; the
  calculator is a result-only input helper.

## Guardrails for every NAQ stage

- Keep business logic in `services/` and `core/`, not in Flet event handlers.
- Use `Decimal` for exact area arithmetic and reuse `core/area_engine.py`.
- Use temporary SQLite databases in tests; never modify the live database to
  make a test pass.
- Verify Flet 1.0.4 APIs before using controls/dialogs/events.
- Report exact test commands and outcomes; stop at the authorized stage.
