@echo off
chcp 949 >nul
cd /d "%~dp0"
title 매칭홈 환경 점검

echo ============================================
echo   매칭홈 - 환경 점검 (확인만 함, 아무것도 안 바꿈)
echo ============================================
echo.

set "OK=1"

python --version >nul 2>&1
if errorlevel 1 (
  echo [빠짐] Python 미설치 - python.org 에서 설치, Add Python to PATH 체크
  set "OK=0"
) else (
  echo [준비] Python 설치됨
)

ffmpeg -version >nul 2>&1
if errorlevel 1 (
  echo [빠짐] ffmpeg 미설치 - m4a 통화녹음 변환에 필요
  echo        설치명령:  winget install Gyan.FFmpeg
  set "OK=0"
) else (
  echo [준비] ffmpeg 설치됨
)

python -c "import faster_whisper" >nul 2>&1
if errorlevel 1 (
  echo [자동] faster-whisper 없음 - 시작 bat이 자동 설치함
) else (
  echo [준비] faster-whisper 설치됨
)

python -c "import flask" >nul 2>&1
if errorlevel 1 (
  echo [자동] flask 없음 - 시작 bat이 자동 설치함
) else (
  echo [준비] flask 설치됨
)

if not exist "supabase-key.txt" (
  echo [빠짐] supabase-key.txt 없음
  set "OK=0"
) else (
  echo [준비] supabase-key.txt 있음
)

if exist "budongsan_batch_worker.py" (echo [준비] 워커 파일 있음) else (echo [빠짐] 워커 파일 없음 & set "OK=0")
if exist "budongsan_stt_server.py" (echo [준비] 변환서버 파일 있음) else (echo [빠짐] 변환서버 파일 없음 & set "OK=0")

echo.
echo --------------------------------------------
if "%OK%"=="1" (
  echo  결과: 모두 준비됨. 통화녹음-자동처리-시작.bat 을 더블클릭하세요.
) else (
  echo  결과: 위의 빠짐 항목을 먼저 해결한 뒤 다시 점검하세요.
)
echo --------------------------------------------
echo.
pause
