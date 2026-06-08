@echo off
cd /d "%~dp0"
> _fix.txt echo ===KILL_ALL_OLLAMA===
taskkill /F /IM ollama.exe >> _fix.txt 2>&1
taskkill /F /IM "ollama app.exe" >> _fix.txt 2>&1
timeout /t 3 >nul
start "" "%LOCALAPPDATA%\Programs\Ollama\ollama app.exe"
timeout /t 12 >nul
echo ===TAGS_AFTER_RESTART===>> _fix.txt
curl -s http://127.0.0.1:11434/api/tags >> _fix.txt 2>&1
echo.>> _fix.txt
curl -s http://127.0.0.1:11434/api/tags | findstr /C:"eeve" >nul 2>&1
if not errorlevel 1 goto OK
echo ===EEVE_MISSING_RECREATING===>> _fix.txt
cd /d C:\eeve
ollama create eeve -f Modelfile.txt >> "%~dp0_fix.txt" 2>&1
cd /d "%~dp0"
echo.>> _fix.txt
echo ===TAGS_AFTER_CREATE===>> _fix.txt
curl -s http://127.0.0.1:11434/api/tags >> _fix.txt 2>&1
echo.>> _fix.txt
:OK
echo ===DONE===>> _fix.txt
