@echo off
cd /d "%~dp0"
py -c "import serial; import serial.tools.list_ports" 2>nul
if errorlevel 1 (
  echo Brakuje pyserial. Instalacja: py -m pip install pyserial
  py -m pip install pyserial
)
py desktop\can_gui.py
if errorlevel 1 pause
