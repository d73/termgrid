@echo off
setlocal
call "%~dp0ai-env.bat"
"%SystemRoot%\System32\cscript.exe" //B //Nologo "%~dp0start-termgrid.vbs"
exit /b %errorlevel%
