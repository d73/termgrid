@echo off
setlocal DisableDelayedExpansion
"%~dp0scripts\setup\control.bat" restart %*
