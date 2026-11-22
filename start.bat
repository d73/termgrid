@echo off
setlocal
call "%~dp0generic-env.bat"
"%SystemRoot%\System32\cscript.exe" //B //Nologo "%~dp0start-termgrid.vbs"
exit /b %errorlevel%
