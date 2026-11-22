@echo off
setlocal
set "config="
set "force="
if /i "%~1"=="--config" if "%~2"=="" exit /b 2
if /i "%~1"=="--config" (
  set "config=%~f2"
  shift
  shift
)
if not "%~1"=="" if /i not "%~1"=="--force" exit /b 2
if /i "%~1"=="--force" (
  set "force=--force"
  shift
)
if not "%~1"=="" exit /b 2
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Project environment not found.
  popd
  exit /b 1
)
if defined config (
  ".venv\Scripts\python.exe" -m termgrid.control_entry "%config%" stop %force%
) else (
  set "TERMGRID_LAUNCH_ROOT=%~dp0"
  call "%~dp0scripts\launch\generic-env.bat"
  ".venv\Scripts\python.exe" -m termgrid.control stop %force%
)
set "result=%errorlevel%"
popd
exit /b %result%
