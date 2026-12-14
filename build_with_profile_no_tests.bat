@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_with_profile_no_tests.bat
rem
rem Same as build_with_profile.bat, but it NEVER runs the test suite: the
rem build always skips tests and goes straight to PyInstaller. Use this for
rem quick per-client rebuilds when the suite was already run separately.
rem
rem The profile is still validated first, so a typo in build_profile.json
rem still stops the build before anything is packaged.
rem
rem Usage:
rem   build_with_profile_no_tests.bat [profile.json] [--no-pause] [--no-security]
rem
rem Default profile: build_profile.json in the project root.
rem --skip-tests is accepted and harmless (it is always on here).
rem ===========================================================================

set "PROFILE="
set "PASSTHRU="
set "NO_PAUSE="

if not exist "build_with_profile.bat" (
    echo ERROR: build_with_profile.bat is missing next to this file.
    goto fail
)

rem The first argument may be a profile path; the rest are build flags.
:parse
if "%~1"=="" goto run
set "ARG=%~1"
if /I "%ARG%"=="--skip-tests" (
    rem Always on in this script; nothing to forward.
) else if /I "%ARG%"=="--no-pause" (
    set "PASSTHRU=%PASSTHRU% --no-pause"
    set "NO_PAUSE=1"
) else if /I "%ARG%"=="--no-security" (
    set "PASSTHRU=%PASSTHRU% --no-security"
) else if "%ARG:~0,2%"=="--" (
    echo WARNING: ignoring unknown option %ARG%
) else if not defined PROFILE (
    set "PROFILE=%ARG%"
) else (
    echo WARNING: ignoring extra argument %ARG%
)
shift
goto parse

:run
echo ============================================================
echo  Land Office Manager - build with profile (tests skipped)
echo ============================================================
rem Do not pass an empty "" here: build_with_profile.bat treats an empty
rem first argument as "no more arguments" and would drop --skip-tests.
if defined PROFILE (
    call "%~dp0build_with_profile.bat" "%PROFILE%" --skip-tests%PASSTHRU%
) else (
    call "%~dp0build_with_profile.bat" --skip-tests%PASSTHRU%
)
set "BUILD_EXIT=%ERRORLEVEL%"
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
if not defined NO_PAUSE pause
exit /b 1
