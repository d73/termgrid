@echo off
setlocal DisableDelayedExpansion
set "action=%~1"
shift /1
for %%I in ("%~dp0..\..") do set "app=%%~fI"
set "TERMGRID_INTERACTIVE=0"
if "%action%"=="stop" call :check_console
set "config=%app%\default.jsonc"
set "force="
if /i "%~1"=="--config" if "%~2"=="" goto usage
if /i "%~1"=="--config" (
  set "config=%~f2"
  shift /1
  shift /1
)
if not "%~1"=="" if /i not "%~1"=="--force" goto usage
if /i "%~1"=="--force" (
  set "force=--force"
  shift /1
)
if not "%~1"=="" goto usage
if "%action%"=="portable-stop" goto portable_stop
if "%action%"=="restart" if exist "%app%\termgrid-service.exe" goto portable_restart
pushd "%app%" || exit /b 1
set "python=data\.venv\Scripts\python.exe"
rem Keep controls available for a running source instance during the upgrade.
if not exist "%python%" goto legacy_python
if exist "data\.termgrid-setup-pending" goto legacy_python
if exist ".termgrid-setup-pending" goto legacy_python
goto source_control
:legacy_python
if not exist ".venv\Scripts\python.exe" (
  echo Project environment is unavailable: "%app%\data\.venv". Run start.bat to finish setup. 1>&2
  popd
  if "%TERMGRID_INTERACTIVE%"=="1" pause
  exit /b 1
)
set "python=.venv\Scripts\python.exe"
:source_control
set "PYTHONDONTWRITEBYTECODE=1"
"%python%" -m backend.control %action% --config "%config%" %force%
set "result=%errorlevel%"
popd
if not "%result%"=="0" (
  if "%TERMGRID_INTERACTIVE%"=="1" pause
  exit /b %result%
)
if "%action%"=="stop" exit /b 0
goto launch
:portable_stop
"%app%\termgrid-service.exe" --control stop --config "%config%" %force%
exit /b %errorlevel%
:portable_restart
"%app%\termgrid-service.exe" --control restart --config "%config%" %force%
if not "%errorlevel%"=="0" exit /b %errorlevel%
:launch
call "%app%\start.bat" --config "%config%"
exit /b %errorlevel%
:usage
if "%action%"=="portable-stop" exit /b 2
echo Usage: %action%.bat [--config CONFIG_PATH] [--force] 1>&2
if "%action%"=="restart" call :check_console
if "%TERMGRID_INTERACTIVE%"=="1" pause
exit /b 2
:check_console
for /f %%I in ('""%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0interactive-console.ps1""') do set "TERMGRID_INTERACTIVE=%%I"
exit /b 0
