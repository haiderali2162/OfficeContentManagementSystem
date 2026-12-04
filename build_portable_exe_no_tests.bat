@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_portable_exe_no_tests.bat
rem Build the latest portable EXE while skipping the pytest suite.
rem Wraps build_portable_exe.bat so the venv/icons/flet checks and the
rem first-party module warning scan stay in one place.
rem Usage: build_portable_exe_no_tests.bat
rem ===========================================================================

echo ============================================================
echo  Land Office Manager - portable EXE build (tests skipped)
echo ============================================================
call "%~dp0build_portable_exe.bat" --skip-tests --no-pause
set "BUILD_EXIT=%ERRORLEVEL%"
if not "%BUILD_EXIT%"=="0" (
    echo.
    echo Build failed with exit code %BUILD_EXIT%.
)
exit /b %BUILD_EXIT%
