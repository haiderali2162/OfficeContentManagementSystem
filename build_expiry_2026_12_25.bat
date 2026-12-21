@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_expiry_2026_12_25.bat - Build that silently disables actions after 2026-12-25.
rem
rem Profile: build_profiles\expiry_2026_12_25.json
rem   * After 2026-12-25 (local date), page content actions are silently disabled.
rem   * Navigation still works; no locked/expiry message is shown.
rem   * Other features/pages remain normal unless profile is changed.
rem Tests  : runs the full pytest suite before PyInstaller.
rem
rem Usage: build_expiry_2026_12_25.bat [--no-pause] [--no-security]
rem   Use build_expiry_2026_12_25_no_tests.bat to skip the test suite.
rem ===========================================================================

if not exist "build_profiles\expiry_2026_12_25.json" (
    echo ERROR: build_profiles\expiry_2026_12_25.json is missing.
    goto fail
)
if not exist "build_with_profile.bat" (
    echo ERROR: build_with_profile.bat is missing next to this file.
    goto fail
)

echo ============================================================
echo  Land Office Manager - Expiry build (actions disabled after 2026-12-25)
echo ============================================================
call "%~dp0build_with_profile.bat" "build_profiles\expiry_2026_12_25.json" %*
set "BUILD_EXIT=%ERRORLEVEL%"
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
exit /b 1
