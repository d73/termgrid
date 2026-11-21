@echo off
rem Console-compatible entry point. Use start-termgrid.vbs for no console window.
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\pythonw.exe" (
  echo Project environment not found. Run: uv sync --group dev
  popd
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m termgrid.launcher
popd
exit /b 0
