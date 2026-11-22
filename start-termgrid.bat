@echo off
rem Compatibility entry point; start.bat owns setup and launch.
call "%~dp0start.bat"
exit /b %errorlevel%
