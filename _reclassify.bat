@echo off
cd /d "%~dp0"
python _reclassify.py > _reclassify_log.txt 2>&1
