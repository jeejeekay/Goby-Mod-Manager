@echo off
rem Starts the mod manager and opens its page. Close this window to stop it.
cd /d "%~dp0"
py -3 -m manager %*
if errorlevel 1 pause
