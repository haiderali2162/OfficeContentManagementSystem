@echo off
setlocal
cd /d "%~dp0"

rem ===========================================================================
rem build_with_profile.bat - build a portable EXE from build_profile.json.
rem
rem The profile controls:
rem   pages    : normal | locked | hidden
rem   features : security_lock, database_switch, backup, imports, exports,
rem              printing (true | false)
rem   limits   : clients, area_calculations, valuation_estimates,
rem              naqsha_records, import_rows (0 = unlimited)
rem
rem Usage:
rem   build_with_profile.bat [profile.json] [--skip-tests] [--no-pause]
rem                           [--no-security]
rem
rem Default profile: build_profile.json in the project root.
rem The file is validated first; the build stops on any typo or bad value.
rem ===========================================================================

set "PYTHON=.env\Scripts\python.exe"
set "PROFILE=build_profile.json"
set "FORWARD="
set "NO_PAUSE="

if not exist "%PYTHON%" (
    echo ERROR: Project Python environment not found at %PYTHON%
    echo Create/install .env from requirements.txt, then run this script again.
    goto fail
)
if not exist "build_tools\build_profile_tool.py" (
    echo ERROR: build_tools\build_profile_tool.py is missing.
    goto fail
)

rem The first argument may be a profile path; everything else is a build flag.
set "FIRST=%~1"
if not "%FIRST%"=="" if "%FIRST:~0,2%"=="--" goto collect
if not "%FIRST%"=="" (
    set "PROFILE=%FIRST%"
    shift
)

:collect
if "%~1"=="" goto validate
set "ARG=%~1"
if /I "%ARG%"=="--skip-tests" set "FORWARD=%FORWARD% --skip-tests"
if /I "%ARG%"=="--no-pause" (
    set "FORWARD=%FORWARD% --no-pause"
    set "NO_PAUSE=1"
)
if /I "%ARG%"=="--no-security" set "FORWARD=%FORWARD% --no-security"
if /I not "%ARG%"=="--skip-tests" if /I not "%ARG%"=="--no-pause" if /I not "%ARG%"=="--no-security" (
    echo WARNING: ignoring unknown option %ARG%
)
shift
goto collect

:validate
for %%I in ("%PROFILE%") do set "PROFILE=%%~fI"
if not exist "%PROFILE%" (
    echo ERROR: Build profile not found: %PROFILE%
    echo Copy build_profile.json back into the project root or pass a path.
    goto fail
)

echo ============================================================
echo  Land Office Manager - build with profile
echo ============================================================
echo Profile file: %PROFILE%
echo.
"%PYTHON%" "build_tools\build_profile_tool.py" "%PROFILE%"
if errorlevel 1 goto fail

set "LANDOFFICE_BUILD_PROFILE=%PROFILE%"
echo.
echo Starting the portable EXE build...
call "%~dp0build_portable_exe.bat"%FORWARD%
set "BUILD_EXIT=%ERRORLEVEL%"
if not "%BUILD_EXIT%"=="0" (
    echo.
    echo Build failed with exit code %BUILD_EXIT%.
)
exit /b %BUILD_EXIT%

:fail
echo.
echo Build aborted. Nothing was distributed.
if not defined NO_PAUSE pause
exit /b 1
