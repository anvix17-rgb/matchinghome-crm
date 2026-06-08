@echo off
if not exist "%LOCALAPPDATA%\matchinghome" mkdir "%LOCALAPPDATA%\matchinghome"
echo gemma4:12b-it-qat>"%LOCALAPPDATA%\matchinghome\stt_model.txt"
type "%LOCALAPPDATA%\matchinghome\stt_model.txt" > _setmodel_log.txt
