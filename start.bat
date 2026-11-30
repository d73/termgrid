@echo off
setlocal
set "TERMGRID_INTERACTIVE=0"
for /f %%I in ('""%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\setup\interactive-console.ps1""') do set "TERMGRID_INTERACTIVE=%%I"
set "TERMGRID_LAUNCH_CONFIG="
if "%~1"=="" (
  set "TERMGRID_LAUNCH_CONFIG=%~dp0generic.jsonc"
  if not exist "%~dp0generic.jsonc" if exist "%~dp0generic.json" set "TERMGRID_LAUNCH_CONFIG=%~dp0generic.json"
) else (
  if /i not "%~1"=="--config" goto usage
  if "%~2"=="" goto usage
  if not "%~3"=="" goto usage
  set "TERMGRID_LAUNCH_CONFIG=%~f2"
  if not exist "%~f2" (
    if /i "%~f2"=="%~dp0ai.json" if exist "%~dp0ai.jsonc" goto launch
    if /i "%~f2"=="%~dp0generic.json" if exist "%~dp0generic.jsonc" goto launch
    "%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\setup\missing-config.ps1"
    exit /b 1
  )
)
:launch
"%SystemRoot%\System32\cscript.exe" //B //Nologo "%~dp0scripts\setup\start-termgrid.vbs"
exit /b %errorlevel%
:usage
echo Usage: start.bat [--config CONFIG_PATH] 1>&2
if "%TERMGRID_INTERACTIVE%"=="1" pause
exit /b 2
