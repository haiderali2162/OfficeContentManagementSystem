@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_full_no_tests.bat - FULL unrestricted portable EXE, tests skipped.
rem
rem Profile: build_profiles\full.json
rem Tests  : always skipped. Run the suite separately before distributing.
rem
rem Usage: build_full_no_tests.bat [--no-pause] [--no-security]
rem   Extra flags are forwarded to build_with_profile_no_tests.bat.
rem ===========================================================================

if not exist "build_profiles\full.json" (
    echo ERROR: build_profiles\full.json is missing.
    goto fail
)
if not exist "build_with_profile_no_tests.bat" (
    echo ERROR: build_with_profile_no_tests.bat is missing next to this file.
    goto fail
)

echo ============================================================
echo  Land Office Manager - FULL unrestricted build (tests skipped)
echo ============================================================
call "%~dp0build_with_profile_no_tests.bat" "build_profiles\full.json" %*
set "BUILD_EXIT=%ERRORLEVEL%"
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
exit /b 1
