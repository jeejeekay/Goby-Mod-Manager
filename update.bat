@echo off
rem Gets the newest version of the manager. Close the manager first, then start it again after.
cd /d "%~dp0"
git pull --ff-only
pause
