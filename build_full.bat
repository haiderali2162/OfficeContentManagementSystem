@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_full.bat - portable EXE with NO page, feature, limit, or cooldown
rem restrictions (and no registration lock).
rem
rem Profile: build_profiles\full.json
rem Tests  : runs the full pytest suite before PyInstaller.
rem
rem Usage: build_full.bat [--no-pause] [--no-security]
rem   Extra flags are forwarded to build_with_profile.bat.
rem   Use build_full_no_tests.bat to skip the test suite.
rem ===========================================================================

if not exist "build_profiles\full.json" (
    echo ERROR: build_profiles\full.json is missing.
    goto fail
)
if not exist "build_with_profile.bat" (
    echo ERROR: build_with_profile.bat is missing next to this file.
    goto fail
)

echo ============================================================
echo  Land Office Manager - FULL unrestricted build (with tests)
echo ============================================================
call "%~dp0build_with_profile.bat" "build_profiles\full.json" %*
set "BUILD_EXIT=%ERRORLEVEL%"
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
exit /b 1
