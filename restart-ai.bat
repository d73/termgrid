@echo off
call "%~dp0stop-ai.bat" %*
if errorlevel 1 exit /b %errorlevel%
call "%~dp0start.bat" --config "%~dp0ai-config.json"
exit /b %errorlevel%
