@echo off
setlocal
set "TERMGRID_INTERACTIVE=0"
for /f %%I in ('"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\setup\interactive-console.ps1"') do set "TERMGRID_INTERACTIVE=%%I"
set "config="
set "force="
if /i "%~1"=="--config" if "%~2"=="" goto usage
if /i "%~1"=="--config" (
  set "config=%~f2"
  shift
  shift
)
if not "%~1"=="" if /i not "%~1"=="--force" goto usage
if /i "%~1"=="--force" (
  set "force=--force"
  shift
)
if not "%~1"=="" goto usage
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Project environment not found: %~dp0.venv\Scripts\python.exe 1>&2
  popd
  if "%TERMGRID_INTERACTIVE%"=="1" pause
  exit /b 1
)
if defined config (
  ".venv\Scripts\python.exe" -m backend.control_entry "%config%" stop %force%
) else (
  set "TERMGRID_LAUNCH_ROOT=%~dp0"
  call "%~dp0scripts\launch\generic-env.bat"
  ".venv\Scripts\python.exe" -m backend.control stop %force%
)
set "result=%errorlevel%"
popd
if not "%result%"=="0" if "%TERMGRID_INTERACTIVE%"=="1" pause
exit /b %result%
:usage
echo Usage: stop.bat [--config CONFIG_PATH] [--force] 1>&2
if "%TERMGRID_INTERACTIVE%"=="1" pause
exit /b 2
