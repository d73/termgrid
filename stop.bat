@echo off
setlocal
set "TERMGRID_LAUNCH_ROOT=%~dp0"
call "%~dp0scripts\launch\generic-env.bat"
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Project environment not found.
  popd
  exit /b 1
)
".venv\Scripts\python.exe" -m termgrid.control stop %*
set "result=%errorlevel%"
popd
exit /b %result%
