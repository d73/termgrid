@echo off
setlocal
set "TERMGRID_LAUNCH_CONFIG="
if "%~1"=="" (
  set "TERMGRID_LAUNCH_ROOT=%~dp0"
  call "%~dp0scripts\launch\generic-env.bat"
) else (
  if /i not "%~1"=="--config" exit /b 2
  if "%~2"=="" exit /b 2
  if not "%~3"=="" exit /b 2
  set "TERMGRID_LAUNCH_CONFIG=%~f2"
)
"%SystemRoot%\System32\cscript.exe" //B //Nologo "%~dp0scripts\setup\start-termgrid.vbs"
exit /b %errorlevel%
