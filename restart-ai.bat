@echo off
call "%~dp0stop-ai.bat" %*
if errorlevel 1 exit /b %errorlevel%
call "%~dp0start-ai.bat"
exit /b %errorlevel%
