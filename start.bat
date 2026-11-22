@echo off
rem Start the server and its minimized window. Use start-termgrid.vbs for no console.
call "%~dp0start-termgrid.bat"
exit /b %errorlevel%
