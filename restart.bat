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
if defined config goto configured
call "%~dp0stop.bat" %force%
if errorlevel 1 exit /b 1
call "%~dp0start.bat"
exit /b %errorlevel%
:configured
call "%~dp0stop.bat" --config "%config%" %force%
if errorlevel 1 exit /b 1
call "%~dp0start.bat" --config "%config%"
exit /b %errorlevel%
