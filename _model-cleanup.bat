@echo off
echo Removing old models (an error just means it is already gone)...
ollama rm hf.co/google/gemma-4-12B-it-qat-q4_0-gguf:latest
ollama rm gemma4:latest
ollama rm gemma4:12b-it-qat
ollama rm gemma4:e4b-it-qat
ollama rm eeve:latest
ollama rm qwen2.5:7b
ollama rm qwen2.5:3b
rem pin current analysis model for server/worker
if not exist "%LOCALAPPDATA%\matchinghome" mkdir "%LOCALAPPDATA%\matchinghome"
echo batiai/gemma4-12b:iq3>"%LOCALAPPDATA%\matchinghome\stt_model.txt"
echo.
echo Remaining models:
ollama list
echo.
echo Analysis model pinned to: batiai/gemma4-12b:iq3
pause
