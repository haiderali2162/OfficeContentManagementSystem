@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_expiry_2026_12_25_no_tests.bat - Expiry build, tests skipped.
rem
rem Profile: build_profiles\expiry_2026_12_25.json
rem   * After 2026-12-25 (local date), content actions are silently disabled.
rem   * Navigation still works; no locked/expiry message is shown.
rem Tests  : always skipped. Run the suite separately before distributing.
rem
rem Usage: build_expiry_2026_12_25_no_tests.bat [--no-pause] [--no-security]
rem ===========================================================================

if not exist "build_profiles\expiry_2026_12_25.json" (
    echo ERROR: build_profiles\expiry_2026_12_25.json is missing.
    goto fail
)
if not exist "build_with_profile_no_tests.bat" (
    echo ERROR: build_with_profile_no_tests.bat is missing next to this file.
    goto fail
)

echo ============================================================
echo  Land Office Manager - Expiry build (tests skipped)
echo ============================================================
call "%~dp0build_with_profile_no_tests.bat" "build_profiles\expiry_2026_12_25.json" %*
set "BUILD_EXIT=%ERRORLEVEL%"
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
exit /b 1
