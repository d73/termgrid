@echo off
rem Each profile owns distinct data and a distinct listener. Explicit profile-specific overrides are optional.
set "TERMGRID_PROFILE=generic"
if defined TERMGRID_GENERIC_DATA_DIR (set "TERMGRID_DATA_DIR=%TERMGRID_GENERIC_DATA_DIR%") else (set "TERMGRID_DATA_DIR=%~dp0data\generic")
if defined TERMGRID_GENERIC_PORT (set "TERMGRID_PORT=%TERMGRID_GENERIC_PORT%") else (set "TERMGRID_PORT=8792")
