@echo off
rem revert analysis model to eeve (then restart server-start.bat and worker-start.bat)
if not exist "%LOCALAPPDATA%\matchinghome" mkdir "%LOCALAPPDATA%\matchinghome"
echo eeve:latest>"%LOCALAPPDATA%\matchinghome\stt_model.txt"
echo model set to eeve:latest
pause
