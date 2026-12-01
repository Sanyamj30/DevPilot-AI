@echo off
title DevPilot AI — Desktop Launcher
echo ================================================================
echo   Starting DevPilot AI Native Desktop Application...
echo ================================================================
cd /d "%~dp0"
set ELECTRON_RUN_AS_NODE=
"%~dp0node_modules\electron\dist\electron.exe" .
if errorlevel 1 pause
