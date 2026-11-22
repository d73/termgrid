@echo off
call "%~dp0start.bat" --config "%~dp0ai-config.json"
exit /b %errorlevel%
