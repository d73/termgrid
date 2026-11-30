@echo off
setlocal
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
if not defined config set "config=%~dp0default.jsonc"
if exist "%~dp0termgrid-service.exe" goto portable
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Project environment not found: %~dp0.venv\Scripts\python.exe 1>&2
  popd
  exit /b 1
)
".venv\Scripts\python.exe" -m backend.control restart --config "%config%" %force%
set "result=%errorlevel%"
popd
goto launch
:portable
"%~dp0termgrid-service.exe" --control restart --config "%config%" %force%
set "result=%errorlevel%"
:launch
if not "%result%"=="0" exit /b %result%
call "%~dp0start.bat" --config "%config%"
exit /b %errorlevel%
:usage
echo Usage: restart.bat [--config CONFIG_PATH] [--force] 1>&2
for /f %%I in ('""%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\setup\interactive-console.ps1""') do if "%%I"=="1" pause
exit /b 2
