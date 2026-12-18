@echo off
setlocal DisableDelayedExpansion
set "TERMGRID_INTERACTIVE=0"
for /f %%I in ('""%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\setup\interactive-console.ps1""') do set "TERMGRID_INTERACTIVE=%%I"
set "TERMGRID_LAUNCH_CONFIG="
set "TERMGRID_TEAM_BUILDER="
set "TERMGRID_CONFIG_CALLER_DIR=%CD%"
if /i "%~1"=="--team-builder" (
  if not "%~2"=="" goto usage
  set "TERMGRID_TEAM_BUILDER=1"
) else if not "%~1"=="" (
  if /i not "%~1"=="--config" goto usage
  if "%~2"=="" goto usage
  if not "%~3"=="" goto usage
  set "TERMGRID_LAUNCH_CONFIG=%~2"
)
"%SystemRoot%\System32\cscript.exe" //B //Nologo "%~dp0scripts\setup\start-termgrid.vbs"
exit /b %errorlevel%
:usage
echo Usage: start.bat [--config CONFIG_PATH ^| --team-builder] 1>&2
if "%TERMGRID_INTERACTIVE%"=="1" pause
exit /b 2
