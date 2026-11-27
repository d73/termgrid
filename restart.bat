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
if defined config goto configured
call "%~dp0stop.bat" %force%
if errorlevel 1 exit /b 1
call "%~dp0start.bat"
exit /b %errorlevel%
:usage
echo Usage: restart.bat [--config CONFIG_PATH] [--force] 1>&2
for /f %%I in ('""%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0scripts\setup\interactive-console.ps1""') do if "%%I"=="1" pause
exit /b 2
:configured
call "%~dp0stop.bat" --config "%config%" %force%
if errorlevel 1 exit /b 1
call "%~dp0start.bat" --config "%config%"
exit /b %errorlevel%
