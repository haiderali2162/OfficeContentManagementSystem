# Build instructions — portable EXE variants

This document describes every portable-EXE build in this repository: what each
build does, how the bundled build profile changes behaviour at runtime, and
which `.bat` file to run.

All commands are run from the project root on Windows:

```bat
cd /d D:\Projects\Python\LandOffice
```

> **Rule of thumb:** use a profile-aware build wrapper
> (`build_with_profile.bat` or one of the preset wrappers). The raw
> `build_portable_exe.bat` does **not** validate the profile schema and would
> silently fall back to unrestricted defaults if the JSON were invalid.

---

## 1. Quick pick

| I want… | Run | Tests |
|---|---|---|
| The unrestricted full application | `build_full.bat` | Yes |
| The unrestricted full application, quickly | `build_full_no_tests.bat` | No |
| Valuation & Taxes with an import cap and 10-minute cooldowns | `build_valuation_limited.bat` | Yes |
| The same valuation build, quickly | `build_valuation_limited_no_tests.bat` | No |
| A custom client profile | `build_with_profile.bat my_profile.json` | Yes |
| A custom profile, quickly | `build_with_profile_no_tests.bat my_profile.json` | No |
| The default `build_profile.json` | `build_with_profile.bat` | Yes |
| The default profile, quickly | `build_with_profile_no_tests.bat` | No |
| The current source in the Python environment (no EXE) | `run_app.bat` | — |

---

## 2. Prerequisites

These are required by every EXE build:

1. **Project Python environment** at `.env\Scripts\python.exe`, created from
   `requirements.txt`.
2. **PyInstaller** installed in that environment:
   ```bat
   .\.env\Scripts\python.exe -m pip install pyinstaller
   ```
3. **`app.py`, `app.spec`, `icon.ico`, and `icon1.png`** in the project root.
4. **The Flet desktop client archive** at
   `.env\Lib\site-packages\flet_desktop\app\flet-windows.zip`.
   If it is missing, see `BUILD-EXE.md` section 3.2 for the download command.
5. **A validated build profile.** The profile-aware wrappers check it before
   PyInstaller starts. The raw engine does not.

`build_portable_exe.bat` checks items 1–4 and stops with a readable error
before building.

---

## 3. What a build produces

- A **single-file portable EXE** in `dist_new\`:
  ```
  dist_new\LandOfficeManager_v<APP_VERSION>_<YYYYMMDD_HHMMSS>.exe
  ```
  The version comes from `APP_VERSION` in `core/config.py`; the timestamp is
  the build time. The build script prints the exact path.
- A PyInstaller work folder in `build_new\`. This is not distributed.
- A regenerated working copy of the bundled profile at
  `build_tools\build_profile.bundled.json`. Do not edit it by hand; the next
  build overwrites it.

Distribute **only the EXE**. On first run it creates its own `data\` folder
next to itself. A frozen EXE reads only the profile bundled inside it; editing
a JSON file next to a distributed EXE cannot change its restrictions.

The build also scans `build_new\app\warn-app.txt` and warns if a first-party
`ui.*`, `services.*`, or `core.*` module is missing/excluded. Add any such
module to `app.spec` before distributing.

---

## 4. Build profiles

A profile is a JSON file read by `core/build_profile.py`. Missing keys fall
back to the permissive default: every page `normal`, every feature on, every
limit and cooldown `0` (off/unlimited).

### 4.1 Schema

```json
{
  "profile_format": 1,
  "profile_name": "client-a",
  "application": {
    "show_locked_pages_in_navigation": true
  },
  "pages": {
    "dashboard": "normal",
    "clients": "locked",
    "area_calculator": "normal",
    "valuation": {
      "mode": "normal",
      "features": { "imports": true, "exports": true, "printing": true },
      "limits": { "import_rows": 5000 }
    },
    "naqsha": "hidden",
    "inheritance": "hidden",
    "drawings": "hidden",
    "extensions": "hidden",
    "settings": "normal"
  },
  "features": {
    "security_lock": true,
    "database_switch": true,
    "backup": true,
    "imports": true,
    "exports": true,
    "printing": true
  },
  "limits": {
    "clients": 0,
    "area_calculations": 100,
    "valuation_estimates": 50,
    "naqsha_records": 0,
    "import_rows": 50000
  },
  "cooldowns": {
    "area_calculation_seconds": 0,
    "valuation_estimate_seconds": 0
  }
}
```

- `profile_format` must be `1`.
- `profile_name` appears in lock notices and the validator/build summary.
- Page keys: `dashboard`, `clients`, `area_calculator`, `valuation`, `naqsha`,
  `inheritance`, `drawings`, `extensions`, `settings`.
- Page modes: `normal`, `locked`, `hidden`.
- A page may be a mode string **or** an object with `mode`, optional
  `features`, and optional `limits`.
- Page `features` may contain only `imports`, `exports`, and `printing`. They
  can only turn a globally enabled feature **off**, never on.
- Page `limits` only make the global limit **stricter**. A page value of `0`,
  a value larger than the global limit, or a page value when the global limit
  is `0` all fall back to the global limit.
- Unknown top-level keys, page names, feature names, limit names, cooldown
  names, and page-object options are rejected on purpose, so a typo cannot
  silently leave a feature enabled.
- All limits/cooldowns must be whole numbers ≥ 0. `0` means unlimited/off.

### 4.2 The live profile — `build_profile.json`

This is the default for `build_with_profile.bat` and for a raw
`build_portable_exe.bat` build. As shipped it contains:

| Page | Mode |
|---|---|
| Dashboard | `normal` |
| FBR Clients | `locked` |
| Area Calculator | `normal` |
| Valuation & Taxes | `normal` |
| Naqsha Alif / Bay / Jeem | `hidden` |
| Inheritance | `hidden` |
| Aks / Masavi / Shajra | `hidden` |
| Extensions | `hidden` |
| Settings | `normal` |

Features: all enabled, including the registration lock.
Limits: area calculations `100`, valuation estimates `50`, import rows
`50000`; clients and Naqsha records unlimited.
Cooldowns: off.

Because the registration lock is enabled, an **unregistered** copy of this
build can reach only Valuation & Taxes and Settings. Registration is separate
from build-profile restrictions: unlocking does not unlock a page the profile
marks `locked` or `hidden`.

### 4.3 Full preset — `build_profiles/full.json`

- Every page `normal`.
- Every feature on except `security_lock`, which is **off**.
- Every limit `0` (unlimited).
- Both cooldowns `0` (off).
- `show_locked_pages_in_navigation`: true (irrelevant when nothing is locked).

Result: the complete application with no key prompt, no page locks, no record
limits, and no action delays.

### 4.4 Valuation-limited preset — `build_profiles/valuation_limited.json`

Visible pages: **Dashboard**, **Area Calculator**, **Valuation & Taxes**, and
**Settings**. FBR Clients, Naqsha, Inheritance, Drawings, and Extensions are
`hidden`.

| Setting | Value | Effect |
|---|---|---|
| `pages.valuation.limits.import_rows` | `5000` | DC/FBR imports started on Valuation & Taxes are refused above 5000 rows per import. |
| `cooldowns.area_calculation_seconds` | `600` | One Area Calculator calculation per 10 minutes, shared by **Calculate** and **Import area list**. |
| `cooldowns.valuation_estimate_seconds` | `600` | One **Calculate estimate** per 10 minutes. |
| `features.security_lock` | `false` | No registration key is required, so the Area Calculator is reachable. |
| All other limits | `0` | Unlimited. |
| Imports, exports, printing, backups, database switching | on | Available. |

The global `import_rows` limit is `0` in this preset; the 5000-row cap is
scoped to the Valuation page only.

---

## 5. Runtime behaviour

### 5.1 Page modes

- **`normal`** — the page appears and opens normally.
- **`locked`** — the page appears in the sidebar with a lock icon (when
  `show_locked_pages_in_navigation` is true). Clicking it shows a "page is
  locked" notice; it never opens. Registration unlock does **not** open it;
  rebuild with a different profile. If `show_locked_pages_in_navigation` is
  false, locked pages are not shown at all.
- **`hidden`** — the page is absent from the sidebar.

If a profile hides or locks every page, the shell falls back to the first
available page rather than showing an empty sidebar.

Settings automatically hides categories that only configure an unavailable
page or disabled feature (Database, Files, Automatic backups, FBR Clients,
Rate cards/Valuation, Naqsha). A yellow notice lists what the profile hid.
Logs and Warnings remain available.

### 5.2 Feature switches

| Feature | When off |
|---|---|
| `security_lock` | No registration key or developer unlock is required. Independent of page/limit restrictions. |
| `database_switch` | The Database Settings category and its switching controls are hidden. |
| `backup` | Automatic backups are disabled and the backup/restore Settings category is hidden. Manual database copies made outside the app are unaffected. |
| `imports` | Client, DC-rate schedule, and Khewat-assignment imports are refused. |
| `exports` | File exports and generated PDFs are refused (including PDF-based printing). |
| `printing` | Sending an already-built PDF to the printer is refused. `exports` and `printing` must both be on for PDF → print. |

**Known limitation:** Naqsha Excel/paste **preview loading** is not gated by
`import_rows`, and `imports: false` does not block Naqsha preview loading.
Naqsha saving and outputs are gated.

### 5.3 Record limits

| Limit | Applies to |
|---|---|
| `clients` | Creating FBR client records. |
| `area_calculations` | Saving Area Calculator history rows. |
| `valuation_estimates` | Saving valuation estimates. |
| `naqsha_records` | Saving Naqsha khewat records. Re-saving an existing khewat is allowed because it adds no record. |
| `import_rows` | Rows in one import: FBR clients, DC-rate schedules, and Khewat assignments. Checked before any row is written. |

Limits refuse the new save/import with a readable message. They never delete
or alter existing records.

### 5.4 Cooldowns

| Key | Limits |
|---|---|
| `area_calculation_seconds` | Area Calculator **Calculate** and **Import area list**. Both share one wait. |
| `valuation_estimate_seconds` | Valuation **Calculate estimate**. |

- `0` = off. `600` = 10 minutes.
- The check runs before any parsing. A blocked action shows, for example:
  "Area Calculator calculation is limited in this build. Please try again
  later." The remaining time is deliberately not shown.
- The clock starts only after a **successful** calculation. Invalid input does
  not consume the wait.
- Saving an estimate does not start a second cooldown; calculating is the
  limited action.
- State is stored per database in the existing `app_settings` table, so it
  survives an application restart. Switching to another database starts with
  that database's own state. No schema migration is involved.

---

## 6. BAT reference

### 6.1 `run_app.bat` — source run (not a build)

```bat
run_app.bat
```

- Runs `.env\Scripts\python.exe app.py` from the project root.
- Reads the root `build_profile.json`, so page/feature/limit/cooldown
  behaviour can be tested before building.
- No arguments.
- For source runs only, `set LANDOFFICE_NO_SECURITY=1` removes the
  registration lock. A frozen EXE ignores that environment variable.
- No EXE is produced.

### 6.2 `build_portable_exe.bat` — raw build engine

```bat
build_portable_exe.bat [--skip-tests] [--no-pause] [--no-security]
```

- Checks the environment, `app.py`, `app.spec`, icons, `flet-windows.zip`, and
  PyInstaller.
- Prints the current `APP_VERSION` from `core/config.py`.
- Bundles the root `build_profile.json` (unless the caller set
  `LANDOFFICE_BUILD_PROFILE`).
- Runs the full pytest suite unless `--skip-tests` is supplied.
- Runs PyInstaller into `dist_new\` / `build_new\`, then scans the PyInstaller
  warnings for missing first-party modules.
- `--no-security` builds the same source without the registration lock. It
  does **not** remove page, feature, limit, or cooldown restrictions.
- Pauses at the end unless `--no-pause`.
- **Does not validate the profile schema.** An invalid profile can make the
  app fall back to unrestricted defaults at runtime. Use the profile wrappers
  for real builds.

Prefer `build_with_profile.bat` unless you specifically need this raw engine.

### 6.3 `build_portable_exe_no_tests.bat` — raw build engine, tests skipped

```bat
build_portable_exe_no_tests.bat
```

- Wraps `build_portable_exe.bat --skip-tests --no-pause`.
- Always skips tests and always suppresses the final pause.
- Accepts no useful arguments (they are not forwarded).
- Still bundles the root `build_profile.json` and still does not validate it.

### 6.4 `build_with_profile.bat` — custom profile, with tests

```bat
rem Default profile: build_profile.json
build_with_profile.bat

rem A specific profile file
build_with_profile.bat build_profiles\valuation_limited.json

rem Forward build flags
build_with_profile.bat my_client.json --skip-tests --no-pause
```

- The optional first argument is a profile path. If it starts with `--`, the
  default `build_profile.json` is used.
- Supported flags: `--skip-tests`, `--no-pause`, `--no-security`. Unknown
  options print a warning and are ignored.
- Validates the profile with `build_tools\build_profile_tool.py`. Any JSON,
  key, type, or value error aborts **before** PyInstaller runs, and the
  validator prints every problem it found.
- Sets `LANDOFFICE_BUILD_PROFILE` so `app.spec` bundles that exact file.
- Delegates the actual build to `build_portable_exe.bat`.
- Exit code `0` on success, `1` on abort/failure.
- Pauses on failure, and the delegated build pauses at the end on success,
  unless `--no-pause` was passed.

This is the correct wrapper for a custom client profile.

### 6.5 `build_with_profile_no_tests.bat` — custom profile, tests skipped

```bat
build_with_profile_no_tests.bat [my_profile.json] [--no-pause] [--no-security]
```

- Same validation and build path as `build_with_profile.bat`, but always adds
  `--skip-tests`.
- Use it for quick per-client rebuilds after the suite has already been run
  separately.
- Still validates the profile before packaging.
- `--skip-tests` is accepted and harmless because skipping is always on here.

### 6.6 `build_full.bat` — unrestricted full build, with tests

```bat
build_full.bat [--no-pause] [--no-security] [--skip-tests]
```

- Uses `build_profiles\full.json`.
- Runs the full pytest suite before PyInstaller (unless `--skip-tests` is
  forwarded).
- Produces an EXE with every page open, every feature available, no record
  limits, no cooldowns, and **no registration lock**.
- `--no-security` is redundant because the preset already disables the lock,
  but is accepted.
- Extra flags are forwarded to `build_with_profile.bat`.

### 6.7 `build_full_no_tests.bat` — unrestricted full build, tests skipped

```bat
build_full_no_tests.bat [--no-pause] [--no-security]
```

- Uses `build_profiles\full.json`.
- Always skips tests; validates the profile first.
- Same unrestricted result as `build_full.bat`.
- `--skip-tests` is accepted and harmless.

### 6.8 `build_valuation_limited.bat` — valuation preset, with tests

```bat
build_valuation_limited.bat [--no-pause] [--no-security] [--skip-tests]
```

- Uses `build_profiles\valuation_limited.json`.
- Runs the full pytest suite before PyInstaller (unless `--skip-tests` is
  forwarded).
- Builds the preset described in section 4.4: Dashboard, Area Calculator,
  Valuation & Taxes, and Settings only; 5000-row DC/FBR import cap; 600-second
  Area Calculator and estimate cooldowns; no registration lock.
- Extra flags are forwarded to `build_with_profile.bat`.

### 6.9 `build_valuation_limited_no_tests.bat` — valuation preset, tests skipped

```bat
build_valuation_limited_no_tests.bat [--no-pause] [--no-security]
```

- Uses `build_profiles\valuation_limited.json`.
- Always skips tests; validates the profile first.
- Same limited result as `build_valuation_limited.bat`.
- `--skip-tests` is accepted and harmless.

---

## 7. Common recipes

### Validate a profile without building

```bat
.\.env\Scripts\python.exe build_tools\build_profile_tool.py build_profile.json
.\.env\Scripts\python.exe build_tools\build_profile_tool.py build_profiles\full.json
.\.env\Scripts\python.exe build_tools\build_profile_tool.py build_profiles\valuation_limited.json
```

Exit code `0` means valid. The summary lists every page mode, page override,
feature, limit, and cooldown.

### Build a custom client profile

1. Copy `build_profile.json` to a client-specific file, for example
   `profiles\client_a.json`.
2. Edit only the options that client needs.
3. Validate it:
   ```bat
   .\.env\Scripts\python.exe build_tools\build_profile_tool.py profiles\client_a.json
   ```
4. Build:
   ```bat
   build_with_profile.bat profiles\client_a.json
   ```
5. Keep that profile file with the build record. The EXE cannot be changed by
   editing JSON after the build.

### Unattended build

Add `--no-pause`:

```bat
build_full_no_tests.bat --no-pause
build_valuation_limited_no_tests.bat --no-pause
build_with_profile_no_tests.bat profiles\client_a.json --no-pause
```

### Bump the version before building

Edit `APP_VERSION` in `core/config.py` first. The EXE filename uses it, so a
new build never overwrites or masquerades as an older distribution.

---

## 8. Safety and data notes

- Build profiles change only the **feature surface** of the build. They do not
  migrate, reset, or delete the database.
- No schema change or migration is required. Cooldown timestamps use additive
  `app_settings` rows.
- Existing clients, calculations, estimates, Naqsha records, rates, rules,
  and snapshots are preserved.
- The live `build_profile.json` is never modified by the application or by
  tests.
- Tests run in isolated temporary databases; they do not touch the live
  database or the live profile.
- Registration unlock only removes the registration gate. It does not defeat a
  page the build profile locks or hides.
- `--no-security` only removes the registration lock. It does not defeat page,
  feature, limit, or cooldown restrictions.
- Do not distribute `build_profile.json`, `build_tools\`, `build_new\`, or the
  `.env\` folder. Distribute only the EXE.

---

## 9. Tests during a build

With-tests wrappers run:

```bat
.\.env\Scripts\python.exe -m pytest -q --basetemp=.pytest_temp_build
```

`build_portable_exe.bat` uses a **project-local writable** temporary folder and
deletes it afterwards. This avoids the Windows system-temp permission/lock
problem that used to make a with-tests build fail even though the same suite
passed when run manually with an explicit `--basetemp`.

If tests fail, the EXE is not built. To investigate, run the suite yourself:

```bat
.\.env\Scripts\python.exe -m pytest -q --basetemp=.pytest_temp_full
```

Delete `.pytest_temp_full` afterwards.

---

## 10. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Project Python environment not found` | Create `.env` from `requirements.txt`. |
| `Build profile not found` | Pass the correct path, or restore `build_profile.json`. |
| `Build profile is INVALID` | Read the listed errors; fix the JSON, key name, type, or value. Nothing was built. |
| `Tests failed. The EXE was not built.` | Run the suite manually with the command in section 9 and fix the failures. |
| `PyInstaller is not installed` | `.\.env\Scripts\python.exe -m pip install pyinstaller`. |
| Missing `flet-windows.zip` | Re-provision it per `BUILD-EXE.md` section 3.2. |
| Missing `icon.ico` / `icon1.png` / `app.spec` | Restore the file; the build stops before packaging. |
| Warning about a missing `ui.*` / `services.*` / `core.*` module | Add that module to `app.spec` hidden imports and rebuild. |
| EXE still has old restrictions after editing JSON | The profile is bundled at build time. Rebuild with the wrapper. |
| No key prompt but pages are missing | The profile hides them. That is intentional; `security_lock` is not the page switch. |
| Page still locked after registration unlock | The profile marks it `locked`. Rebuild with a profile that uses `normal`. |
| Second calculation says “… is limited in this build” | The profile has a cooldown. Try again later, or rebuild with `0`. |
| Import refused at 5000 rows | The Valuation page has a page-scoped `import_rows` limit. |
| Antivirus flags or deletes the EXE | Common PyInstaller one-file false positive; restore/exclude the file. |
| `WARNING: ignoring unknown option …` | The wrapper does not recognise that flag; check the flag list above. |

---

## 11. Build matrix

| BAT | Profile | Tests | Registration lock | Pages / limits / cooldowns |
|---|---|---|---|---|
| `build_full.bat` | `build_profiles/full.json` | Run | Off | No restrictions |
| `build_full_no_tests.bat` | `build_profiles/full.json` | Skipped | Off | No restrictions |
| `build_valuation_limited.bat` | `build_profiles/valuation_limited.json` | Run | Off | 4 pages; 5000-row valuation imports; 600 s area/estimate cooldowns |
| `build_valuation_limited_no_tests.bat` | `build_profiles/valuation_limited.json` | Skipped | Off | Same as above |
| `build_with_profile.bat` | `build_profile.json` or your path | Run | Per profile | Per profile |
| `build_with_profile_no_tests.bat` | `build_profile.json` or your path | Skipped | Per profile | Per profile |
| `build_portable_exe.bat` | Root `build_profile.json` | Run unless `--skip-tests` | Per profile, or off with `--no-security` | Per profile |
| `build_portable_exe_no_tests.bat` | Root `build_profile.json` | Skipped | Per profile | Per profile |
| `run_app.bat` | Root `build_profile.json` | — | Per profile; `LANDOFFICE_NO_SECURITY=1` for source runs | Per profile |

For the profile schema, behaviour, and precedence rules, see
`BUILD-PROFILE.md`. For the underlying PyInstaller environment setup, see
`BUILD-EXE.md` and `BUILD-EXE-QUICK.md`.
