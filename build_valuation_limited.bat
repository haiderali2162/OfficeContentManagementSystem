@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_valuation_limited.bat - Valuation & Taxes build with measurable limits.
rem
rem Profile: build_profiles\valuation_limited.json
rem   * DC/FBR imports: at most 5000 rows per import.
rem   * Area Calculator: one calculation every 10 minutes (600 seconds).
rem   * Calculate estimate: one calculation every 10 minutes (600 seconds).
rem   * Only Dashboard, Area Calculator, Valuation & Taxes, and Settings show.
rem   * Registration lock is off so the Area Calculator is reachable.
rem Tests  : runs the full pytest suite before PyInstaller.
rem
rem Usage: build_valuation_limited.bat [--no-pause] [--no-security]
rem   Use build_valuation_limited_no_tests.bat to skip the test suite.
rem ===========================================================================

if not exist "build_profiles\valuation_limited.json" (
    echo ERROR: build_profiles\valuation_limited.json is missing.
    goto fail
)
if not exist "build_with_profile.bat" (
    echo ERROR: build_with_profile.bat is missing next to this file.
    goto fail
)

echo ============================================================
echo  Land Office Manager - Valuation limited build (with tests)
echo ============================================================
call "%~dp0build_with_profile.bat" "build_profiles\valuation_limited.json" %*
set "BUILD_EXIT=%ERRORLEVEL%"
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
exit /b 1
