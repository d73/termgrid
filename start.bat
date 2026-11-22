@echo off
rem The helper checks whether setup is needed, then launches the app without a console.
"%SystemRoot%\System32\cscript.exe" //B //Nologo "%~dp0start-termgrid.vbs"
exit /b %errorlevel%
