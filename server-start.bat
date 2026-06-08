@echo off
cd /d "%~dp0"
title MatchingHome STT AutoStart
rem start ollama if it is not running, give it a moment
tasklist /FI "IMAGENAME eq ollama.exe" | find /I "ollama.exe" >nul || start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
echo [AutoStart] waiting a few seconds for ollama...
timeout /t 8 >nul
rem migrate per-PC model config: eeve -> gemma4 (2026-06-05)
if not exist "%LOCALAPPDATA%\matchinghome" mkdir "%LOCALAPPDATA%\matchinghome"
set "CUR="
if exist "%LOCALAPPDATA%\matchinghome\stt_model.txt" set /p CUR=<"%LOCALAPPDATA%\matchinghome\stt_model.txt"
if /I "%CUR%"=="eeve" echo gemma4:12b-it-qat>"%LOCALAPPDATA%\matchinghome\stt_model.txt"
if not defined CUR echo gemma4:12b-it-qat>"%LOCALAPPDATA%\matchinghome\stt_model.txt"
rem ensure a gemma model exists locally (first time downloads ~7GB, please wait)
ollama list 2>nul | find /I "gemma" >nul || ollama pull gemma4:12b-it-qat
set "MODEL="
set /p MODEL=<"%LOCALAPPDATA%\matchinghome\stt_model.txt"
if not defined MODEL set "MODEL=gemma4:12b-it-qat"
if /I "%MODEL%"=="AUTO" set "MODEL=gemma4:12b-it-qat"
if /I "%MODEL%"=="NONE" goto rules
set "USE_OLLAMA=1"
set "OLLAMA_MODEL=%MODEL%"
goto run
:rules
set "USE_OLLAMA=0"
:run
echo [AutoStart] analysis model = %MODEL%
echo [AutoStart] STT server on http://127.0.0.1:8787  (keep this window, minimize is fine)
python budongsan_stt_server.py
echo server stopped.
pause
