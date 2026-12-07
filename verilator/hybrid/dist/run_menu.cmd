@echo off
setlocal
cd /d "%~dp0"
python -X utf8 "%~dp0..\menu_gui.py" %*
if errorlevel 1 pause
endlocal
