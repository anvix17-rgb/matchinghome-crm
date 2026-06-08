@echo off
cd /d "%~dp0"
(taskkill /F /IM python.exe & taskkill /F /IM py.exe) > _kill_log.txt 2>&1
