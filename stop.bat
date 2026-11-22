@echo off
setlocal
call "%~dp0generic-env.bat"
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
