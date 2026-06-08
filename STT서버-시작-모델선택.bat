@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 매칭홈 STT 서버 (PC별 분석모델 선택)

set "CFGDIR=%LOCALAPPDATA%\matchinghome"
set "CFG=%CFGDIR%\stt_model.txt"
if not exist "%CFGDIR%" mkdir "%CFGDIR%"

set "MODEL="
if exist "%CFG%" set /p MODEL=<"%CFG%"
if not defined MODEL goto menu

echo 이 PC에 저장된 분석 모델: %MODEL%
set "CH="
set /p CH=그대로 시작=Enter, 바꾸기=C 입력 후 Enter:
if /I "%CH%"=="C" goto menu
goto apply

:menu
echo.
echo ============================================
echo   분석 모델 선택  (이 PC에만 저장됩니다)
echo ============================================
echo    1. eeve        한국어 특화 10.8B - VRAM 10GB 이상 권장 (추천)
echo    2. qwen2.5:7b  다국어 7.6B - VRAM 8GB 이상
echo    3. qwen2.5:3b  가벼움 3.1B - VRAM 4GB 이상
echo    4. 자동        GPU 메모리로 결정 (8GB 이상=7b, 미만=3b)
echo    5. 규칙기반    ollama 사용 안 함
echo.
set "SEL="
set /p SEL=번호 입력 [1-5]:
if "%SEL%"=="1" set "MODEL=eeve"
if "%SEL%"=="2" set "MODEL=qwen2.5:7b"
if "%SEL%"=="3" set "MODEL=qwen2.5:3b"
if "%SEL%"=="4" set "MODEL=AUTO"
if "%SEL%"=="5" set "MODEL=NONE"
if not defined MODEL goto menu
>"%CFG%" echo %MODEL%
echo 저장됨 (이 PC): %MODEL%

:apply
if /I not "%MODEL%"=="AUTO" goto setenv
set "VRAM="
for /f "delims=" %%V in ('nvidia-smi "--query-gpu=memory.total" "--format=csv,noheader,nounits" 2^>nul') do set "VRAM=%%V"
set "VNUM=0"
set /a VNUM=VRAM + 0 >nul 2>&1
set "MODEL=qwen2.5:3b"
if %VNUM% GEQ 8000 set "MODEL=qwen2.5:7b"
echo 자동 선택: VRAM %VNUM%MB - %MODEL%

:setenv
if /I "%MODEL%"=="NONE" goto rules
set "USE_OLLAMA=1"
set "OLLAMA_MODEL=%MODEL%"
echo 분석 모델: %OLLAMA_MODEL%
ollama list 2>nul | findstr /I /C:"%MODEL%" >nul
if not errorlevel 1 goto inst
echo [주의] %MODEL% 모델이 이 PC ollama에 없습니다.
echo        eeve는 C:\eeve에서 등록: cd /d C:\eeve 후 ollama create eeve -f Modelfile.txt
echo        qwen은 내려받기: ollama pull %MODEL%
goto inst
:rules
set "USE_OLLAMA=0"
echo 분석: 규칙기반만 사용

:inst
echo.
echo [1/2] 필수 라이브러리 확인/설치 (처음 한 번만 오래 걸립니다)
python -m pip install --quiet --disable-pip-version-check faster-whisper flask nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"
echo [2/2] STT 서버 시작. 이 창은 켜둔 채 매칭홈을 쓰세요. (끄려면 Ctrl+C)
echo.
python budongsan_stt_server.py
echo 서버가 종료되었습니다.
pause
