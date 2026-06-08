@echo off
cd /d "%~dp0"
set "SUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
copy /y autostart-all.cmd "%SUP%\matchinghome-autostart.cmd" > _autostart_log.txt 2>&1
if exist "%SUP%\stt-autostart.cmd" del "%SUP%\stt-autostart.cmd" >> _autostart_log.txt 2>&1
echo ---- startup folder ---- >> _autostart_log.txt
dir /b "%SUP%" >> _autostart_log.txt 2>&1
