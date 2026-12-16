# Build profile — pages, features, limits, and cooldowns

`build_profile.json` (project root) controls what a portable EXE build is
allowed to do. You edit the file, then build with
`build_with_profile.bat`. Nothing here changes saved data or the database
schema; it only changes the feature surface of the build that is created.

> Source runs (`python app.py`) read `build_profile.json` from the project
> root so you can test a profile before building. A frozen EXE reads only the
> copy bundled at build time, so a JSON file placed next to a distributed
> EXE can **not** unlock it.

---

## 1. Build with a profile

```bat
rem Default profile: build_profile.json in the project root
build_with_profile.bat

rem Build flags are forwarded to build_portable_exe.bat
build_with_profile.bat --skip-tests --no-pause

rem A different profile file
build_with_profile.bat my_client_profile.json --skip-tests

rem Fast, restriction-free development build (also ignores the profile lock)
build_with_profile.bat --no-security

rem Same as build_with_profile.bat, but ALWAYS skips the test suite
rem (profile is still validated first)
build_with_profile_no_tests.bat
build_with_profile_no_tests.bat my_client_profile.json --no-pause
```

`build_with_profile_no_tests.bat` is a thin wrapper for quick per-client
rebuilds when you have already run the test suite separately. It never runs
tests; the profile is still validated before PyInstaller starts.

### Ready-made build presets

Every preset has a with-tests BAT and a no-tests BAT. All four validate the
profile before PyInstaller starts.

| Preset | With tests | Tests skipped | What it builds |
|---|---|---|---|
| Full, no restrictions | `build_full.bat` | `build_full_no_tests.bat` | Every page normal, every feature on, no record limits, no cooldowns, and **no registration lock** (`build_profiles/full.json`). |
| Valuation limited | `build_valuation_limited.bat` | `build_valuation_limited_no_tests.bat` | Dashboard, Area Calculator, Valuation & Taxes, and Settings; DC/FBR imports capped at 5000 rows; one Area Calculator calculation and one "Calculate estimate" per 10 minutes (`build_profiles/valuation_limited.json`). |

The full preset sets `security_lock: false`, so the result needs no key and
no developer details. The valuation-limited preset also disables the
registration lock: an unregistered locked copy can only reach Valuation &
Taxes and Settings, which would make the allowed Area Calculator unreachable.
Registration unlock and build-profile restrictions remain separate — see
section 6.

The script validates the profile first with
`build_tools\build_profile_tool.py`. Any typo, unknown name, wrong type, or
bad value aborts the build before PyInstaller runs, so a misconfigured EXE
is never produced.

Validate without building:

```powershell
.\.env\Scripts\python.exe build_tools\build_profile_tool.py build_profile.json
```

---

## 2. File shape

```json
{
  "profile_format": 1,
  "profile_name": "client-a",
  "application": { "show_locked_pages_in_navigation": true },
  "pages": {
    "clients": "locked",
    "naqsha": "hidden",
    "valuation": {
      "mode": "normal",
      "features": { "imports": false },
      "limits": { "import_rows": 5000 }
    }
  },
  "features": { "imports": true, "printing": false, "...": true },
  "limits":   { "clients": 50, "import_rows": 500, "...": 0 },
  "cooldowns": {
    "area_calculation_seconds": 600,
    "valuation_estimate_seconds": 600
  }
}
```

- `profile_format` — must be `1`.
- `profile_name` — shown in lock notices and the build summary.
- Missing keys fall back to the permissive default (page `normal`, feature on,
  limit/cooldown `0` = off/unlimited).
- A page may be a mode string (`"normal"`, `"locked"`, `"hidden"`) or an
  object with `mode`, optional `features`, and optional `limits` overrides.
- Unknown page/feature/limit/cooldown names, unknown page-object options, and
  unknown top-level keys are **rejected** on purpose, so a typo cannot
  silently leave a feature enabled.

---

## 3. Pages — `normal` / `locked` / `hidden`

Each key under `pages` is one navigation page:

| Key | Page |
|---|---|
| `dashboard` | Dashboard |
| `clients` | FBR Clients |
| `area_calculator` | Area Calculator |
| `valuation` | Valuation & Taxes |
| `naqsha` | Naqsha |
| `inheritance` | Inheritance |
| `drawings` | Drawings |
| `extensions` | Extensions |
| `settings` | Settings |

| Mode | In sidebar | Can open |
|---|---|---|
| `normal` | yes | yes |
| `locked` | yes, with a lock icon (when `show_locked_pages_in_navigation` is true) | no — shows a "page is locked" notice |
| `hidden` | no | no |

`application.show_locked_pages_in_navigation`:

- `true` (default) — locked pages stay visible with a lock icon so users can
  see the page exists but cannot open it.
- `false` — locked pages are removed from the sidebar like hidden pages.

The application always keeps at least one page. If every page is hidden or
locked-and-removed, the first available page is shown instead of an empty
sidebar.

### Per-page object form

Use the object form when one page needs a stricter rule than the rest of the
build:

```json
"valuation": {
  "mode": "normal",
  "features": { "imports": false },
  "limits": { "import_rows": 5000 }
}
```

- `features` may contain only `imports`, `exports`, and `printing`. These are
  the switches whose service checks know which page triggered them.
- A page feature can only turn an already-enabled global feature **off**. It
  never re-enables a feature disabled globally.
- A page `limits` value only makes the global limit stricter. See section 5.
- Omitting `features`/`limits` is the same as the short string form.

Settings categories that only configure a page are hidden when that page is
not `normal`. The Settings page shows a yellow notice listing what the build
profile hid. Global feature switches likewise hide their Settings category
(Database, Automatic backups, Files when both imports and exports are off).

---

## 4. Features — `true` / `false`

| Key | Disables |
|---|---|
| `security_lock` | The registration lock. `false` behaves like `--no-security`: no key or developer details are needed. |
| `database_switch` | The **Database** category on the Settings page (backend/SQLite path switching). |
| `backup` | The **Automatic backups** category and the backup scheduler. |
| `imports` | Import actions: FBR client import, DC-rate/khewat import, and similar import entry points. |
| `exports` | File exports and generated PDFs: CSV/XLSX/ODS, client/schedule exports, and every generated PDF (valuation, Naqsha, Alif, Bay, Jeem). |
| `printing` | Direct printing to the Windows default printer (valuations and Naqsha-family PDFs). |

`exports` also blocks PDF builders, so disabling exports prevents PDF-based
printing as well. `printing` separately gates sending an already-built PDF to
the printer. Both must be enabled for PDF → print.

`imports`, `exports`, and `printing` can be restricted on a single page with
the page object form (section 3). For example, `valuation.features.imports:
false` blocks only imports started from Valuation & Taxes.

---

## 5. Limits — whole numbers, `0` = unlimited

| Key | Limits |
|---|---|
| `clients` | Number of saved client records. |
| `area_calculations` | Saved Area Calculator history entries. |
| `valuation_estimates` | Saved valuation estimates. |
| `naqsha_records` | Saved Naqsha khewat records. Re-saving an existing khewat is still allowed (it adds no record). |
| `import_rows` | Rows in a single import. |

At the limit, the service raises a clear message ("This build allows at most
N …") and the save/import is refused. Existing records are never deleted by
a limit.

A page object may add a stricter limit for actions started from that page:

```json
"valuation": {
  "mode": "normal",
  "limits": { "import_rows": 5000 }
}
```

The effective limit is the lower of the global and page values. A page value
of `0`, a page value higher than the global value, or a page value when the
global limit is `0` all fall back to the global limit.

`import_rows` is checked before any row is written by the FBR client importer,
the DC-rate schedule importer, and the Khewat assignment importer.

---

## 6. Cooldowns — seconds between actions, `0` = off

`cooldowns` sets a minimum wait between two runs of a time-consuming action.
The wait is stored per database in the existing `app_settings` table, so it
survives an application restart. No schema change is needed.

| Key | Limits |
|---|---|
| `area_calculation_seconds` | Area Calculator **Calculate** and **Import area list** actions. One action per configured wait. |
| `valuation_estimate_seconds` | Valuation & Taxes **Calculate estimate** action. One calculation per configured wait. |

```json
"cooldowns": {
  "area_calculation_seconds": 600,
  "valuation_estimate_seconds": 600
}
```

- The check runs before any parsing. A blocked action shows: "… is limited in
  this build. Please try again later." The remaining time is deliberately not
  shown.
- The clock starts only after a **successful** calculation. Fixing a
  validation error does not consume the wait.
- Saving an estimate does not start a second cooldown; the Calculation is the
  limited action.
- Existing records remain readable and exportable during the wait.

---

## 7. Precedence and interactions

- `security_lock` and `--no-security` both remove the lock. Either one is
  enough; a normal build keeps it.
- The registration lock (v0.2.75) still restricts an **unregistered** copy to
  Valuation & Taxes and reduced Settings. The build profile is applied on top
  of that: a page that the profile locks stays locked even after registration.
- Feature switches are independent. For example, `imports: false` does not
  affect exports, and `backup: false` does not affect manual database copies
  performed elsewhere.
- A page-level feature/limit never loosens a global setting. Global off/limit
  always wins.
- Cooldowns are additive to feature switches and limits: a page can be open
  and still have a wait between calculations.
- `--no-security` and `security_lock: false` only remove the registration
  lock. They do not remove page, feature, limit, or cooldown restrictions.

---

## 8. Safety notes

- No database schema change or migration is involved. Cooldown timestamps use
  the existing additive `app_settings` table.
- Saved records, snapshots, official rates, and legal rules are never altered.
- The profile is a **build-time** choice. Editing a JSON file next to a
  distributed EXE has no effect; rebuild to change the restriction.
- Keep a copy of the profile used for each client build. The build summary
  printed by `build_with_profile.bat` lists the profile name, every page mode,
  page overrides, feature, limit, and cooldown.
