@echo off
rem Each profile owns distinct data and a distinct listener. Explicit profile-specific overrides are optional.
if not defined TERMGRID_LAUNCH_ROOT set "TERMGRID_LAUNCH_ROOT=%~dp0"
set "TERMGRID_PROFILE=generic"
if defined TERMGRID_GENERIC_DATA_DIR (set "TERMGRID_DATA_DIR=%TERMGRID_GENERIC_DATA_DIR%") else (set "TERMGRID_DATA_DIR=%TERMGRID_LAUNCH_ROOT%data\generic")
if defined TERMGRID_GENERIC_PORT (set "TERMGRID_PORT=%TERMGRID_GENERIC_PORT%") else (set "TERMGRID_PORT=8792")
