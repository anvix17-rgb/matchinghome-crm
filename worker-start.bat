@echo off
cd /d "%~dp0"
title MatchingHome Call Worker
python run_worker.py
pause
