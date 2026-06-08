# -*- coding: utf-8 -*-
"""통화 자동처리 런처 — supabase-key.txt 읽고 OneDrive 통화녹음 폴더 감시 워커 시작.
(cmd 한글 파싱 문제를 피하려고 설정 로직을 전부 파이썬으로 옮김)"""
import os
import sys

os.chdir(os.path.dirname(os.path.abspath(__file__)))

key = ""
try:
    with open("supabase-key.txt", "r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            s = line.strip()
            if s.upper().startswith("SUPABASE_SERVICE_KEY="):
                key = s.split("=", 1)[1].strip()
except FileNotFoundError:
    pass

if not key:
    print("[오류] supabase-key.txt 에 SUPABASE_SERVICE_KEY= 값이 없습니다.")
    print("       supabase.com → 프로젝트 → Settings → API → service_role 키를 붙여넣으세요.")
    input("아무 키나 누르면 닫힙니다...")
    sys.exit(1)

os.environ["SUPABASE_SERVICE_KEY"] = key
os.environ["WATCH_DIR"] = r"C:\Users\yeoul\OneDrive\() (주)★★★()★98.통화녹음"
# 이 날짜 이전 옛 녹음(은행·카드 등 수천 건)은 건너뜀 — 전부 처리하려면 ""로.
# 2026년도 녹음 전체 처리(사용자 요청 2026-06-04).
os.environ.setdefault("MIN_FILE_DATE", "20260101")

# PC별 분석모델 설정(%LOCALAPPDATA%) 읽기 — 없으면 gemma4 기본(2026-06-05 교체)
model = "gemma4:12b-it-qat"
try:
    cfg = os.path.join(os.environ.get("LOCALAPPDATA", ""), "matchinghome", "stt_model.txt")
    with open(cfg, "r", encoding="utf-8", errors="ignore") as f:
        m = f.read().strip()
    if m and m.upper() != "AUTO":
        model = m
    if m.strip().lower() == "eeve":  # 옛 설정이 남아 있으면 gemma4로 승격
        model = "gemma4:12b-it-qat"
except Exception:
    pass
os.environ["OLLAMA_MODEL"] = model

# 지난 실행에서 '처리실패'로 빠진 파일을 다시 대기열로 복귀(재시도)
import shutil  # noqa: E402
watch = os.environ["WATCH_DIR"]
fail_dir = os.path.join(watch, "처리실패")
moved = 0
if os.path.isdir(fail_dir):
    for fn in os.listdir(fail_dir):
        src = os.path.join(fail_dir, fn)
        dst = os.path.join(watch, fn)
        if os.path.isfile(src) and not os.path.exists(dst):
            try:
                shutil.move(src, dst)
                moved += 1
            except Exception:
                pass
if moved:
    print(f"[복구] 처리실패 {moved}개 파일을 재처리 대기열로 옮겼습니다.")

print("감시 폴더:", os.environ["WATCH_DIR"])
print("분석 모델:", model)
print("(폰 OneDrive 자동업로드 → 이 폴더 → 20초 내 자동 처리 → 매칭홈 고객명단)")
print()

import budongsan_batch_worker  # noqa: E402  (임포트 시 whisper 로딩)

budongsan_batch_worker.main()
