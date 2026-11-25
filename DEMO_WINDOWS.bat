@echo off
cd /d "%~dp0"
py desktop\can_gui.py --demo
if errorlevel 1 pause
