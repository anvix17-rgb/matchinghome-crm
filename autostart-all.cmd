@echo off
rem MatchingHome login autostart: STT server + call worker.
rem Waits for OneDrive, finds dev_budongsan without typing Korean path.
set "BASE="
call :find
if not defined BASE (timeout /t 10 /nobreak >nul & call :find)
if not defined BASE (timeout /t 20 /nobreak >nul & call :find)
if not defined BASE (timeout /t 30 /nobreak >nul & call :find)
if not defined BASE (timeout /t 60 /nobreak >nul & call :find)
if not defined BASE exit /b
cd /d "%BASE%"
start "" /min cmd /c server-start.bat
timeout /t 20 /nobreak >nul
start "" /min cmd /c worker-start.bat
exit /b
:find
for /d %%D in ("%OneDrive%\*") do if exist "%%D\dev_budongsan\run_worker.py" set "BASE=%%D\dev_budongsan"
exit /b
