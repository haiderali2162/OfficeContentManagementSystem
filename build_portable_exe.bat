@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_portable_exe.bat - one-click portable EXE build (developer tooling).
rem Previous builds were manual commands from BUILD-EXE-QUICK.md. This script
rem keeps the same app.spec / dist_new / build_new recipe and adds safeguards.
rem Usage: build_portable_exe.bat [--skip-tests] [--no-pause] [--no-security]
rem   --no-security builds the SAME source without the registration lock:
rem   no key and no developer details are required in that EXE. Normal builds
rem   always keep the lock; no source code changes are needed to switch.
rem ===========================================================================

set "PYTHON=.env\Scripts\python.exe"
set "SKIP_TESTS="
set "NO_PAUSE="
set "NO_SECURITY="
for %%A in (%*) do (
    if /I "%%~A"=="--skip-tests" set "SKIP_TESTS=1"
    if /I "%%~A"=="--no-pause" set "NO_PAUSE=1"
    if /I "%%~A"=="--no-security" set "NO_SECURITY=1"
)

echo ============================================================
echo  Land Office Manager - portable EXE build
echo ============================================================

if not exist "%PYTHON%" (
    echo ERROR: Project Python environment not found at %PYTHON%
    echo Create/install .env from requirements.txt, then run this script again.
    goto fail
)
if not exist "app.py" (
    echo ERROR: app.py was not found in %CD%
    goto fail
)
if not exist "app.spec" (
    echo ERROR: app.spec was not found in %CD%
    goto fail
)
if not exist "icon.ico" (
    echo ERROR: icon.ico was not found; app.spec needs it for the EXE icon.
    goto fail
)
if not exist "icon1.png" (
    echo ERROR: icon1.png was not found; app.spec bundles it as app data.
    goto fail
)
if not exist ".env\Lib\site-packages\flet_desktop\app\flet-windows.zip" (
    echo ERROR: The bundled Flet client archive is missing.
    echo Download flet-windows.zip for Flet 1.0.4 into:
    echo   .env\Lib\site-packages\flet_desktop\app\flet-windows.zip
    echo See BUILD-EXE.md section 3.2 for the exact command.
    goto fail
)

"%PYTHON%" -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo ERROR: PyInstaller is not installed in the project environment.
    echo Install it with: "%PYTHON%" -m pip install pyinstaller
    goto fail
)

set "APP_VERSION="
for /f "tokens=3 delims= " %%A in ('findstr /R /C:"^APP_VERSION" core\config.py') do set "APP_VERSION=%%A"
set "APP_VERSION=%APP_VERSION:"=%"
if not defined APP_VERSION set "APP_VERSION=unknown"
echo Current APP_VERSION: %APP_VERSION%
echo If you changed the app, bump APP_VERSION in core\config.py first.

if defined NO_SECURITY (
    set "LANDOFFICE_BUILD_NO_SECURITY=1"
    echo Security lock: DISABLED for this build ^(--no-security^).
    echo This EXE will not ask for a key or developer details.
) else (
    set "LANDOFFICE_BUILD_NO_SECURITY="
    echo Security lock: ENABLED for this build.
)

if not defined SKIP_TESTS (
    echo.
    echo [1/3] Running the full pytest suite before building...
    rem v0.2.81: use a writable temp folder inside the project. The previous
    rem plain "pytest -q" let pytest pick the system temp directory, which can
    rem be unwritable/locked on Windows and made with-tests builds fail even
    rem though the suite itself was green with an explicit --basetemp.
    set "TEST_TEMP=%CD%\.pytest_temp_build"
    if exist "%TEST_TEMP%" rmdir /s /q "%TEST_TEMP%"
    "%PYTHON%" -m pytest -q --basetemp="%TEST_TEMP%"
    set "TEST_EXIT=%ERRORLEVEL%"
    if exist "%TEST_TEMP%" rmdir /s /q "%TEST_TEMP%"
    if not "%TEST_EXIT%"=="0" (
        echo ERROR: Tests failed. The EXE was not built.
        goto fail
    )
) else (
    echo.
    echo [1/3] Tests skipped because --skip-tests was supplied.
)

echo.
echo [2/3] Building the single-file portable EXE into dist_new\ ...
"%PYTHON%" -m PyInstaller app.spec --noconfirm --distpath dist_new --workpath build_new
if errorlevel 1 (
    echo ERROR: PyInstaller failed. Check the output above and build_new\app\warn-app.txt.
    goto fail
)

echo.
echo [3/3] Scanning PyInstaller diagnostics for first-party modules...
if exist "build_new\app\warn-app.txt" (
    findstr /I /C:"missing module named 'ui." /C:"missing module named 'services." /C:"missing module named 'core." /C:"excluded module named 'ui." /C:"excluded module named 'services." /C:"excluded module named 'core." "build_new\app\warn-app.txt" >nul
    if not errorlevel 1 (
        echo WARNING: a first-party ui / services / core module was reported.
        echo Fix these before distributing the EXE:
        findstr /I /C:"missing module named 'ui." /C:"missing module named 'services." /C:"missing module named 'core." /C:"excluded module named 'ui." /C:"excluded module named 'services." /C:"excluded module named 'core." "build_new\app\warn-app.txt"
    ) else (
        echo No missing/excluded first-party modules were reported.
        echo Optional third-party PyInstaller warnings were ignored.
    )
) else (
    echo No warn-app.txt was produced; skipping diagnostic scan.
)

echo.
echo Build finished. Versioned EXE path(s):
if exist "dist_new\LandOfficeManager_v%APP_VERSION%_*.exe" (
    for %%F in ("dist_new\LandOfficeManager_v%APP_VERSION%_*.exe") do echo   %%~fF
) else (
    echo   No version-named EXE found. Check dist_new\ manually.
)
echo Distribute only the EXE file; it creates its own data\ folder on first run.

if not defined NO_PAUSE pause
exit /b 0

:fail
echo.
echo Build aborted. Nothing was distributed.
if not defined NO_PAUSE pause
exit /b 1
