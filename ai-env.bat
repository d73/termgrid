@echo off
rem Do not inherit another TermGrid profile's port or data when starting AI from its shell.
if /i "%TERMGRID_PROFILE%"=="generic" (
  set "TERMGRID_PORT="
  set "TERMGRID_DATA_DIR="
)
set "TERMGRID_PROFILE=ai"
if defined TERMGRID_AI_PORT set "TERMGRID_PORT=%TERMGRID_AI_PORT%"
if defined TERMGRID_AI_DATA_DIR set "TERMGRID_DATA_DIR=%TERMGRID_AI_DATA_DIR%"
