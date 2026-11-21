@echo off
call "%~dp0stop.bat" %*
if errorlevel 1 exit /b %errorlevel%
call "%~dp0start.bat"
exit /b %errorlevel%
