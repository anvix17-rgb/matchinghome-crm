@echo off
cd /d "%~dp0"
python _restart_all.py > _restart_log.txt 2>&1
