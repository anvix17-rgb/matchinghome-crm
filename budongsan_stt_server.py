# -*- coding: utf-8 -*-
"""
매칭홈 CRM — 통화녹음 자동입력용 로컬 변환 서버 (자가호스팅 / 비용 0원)

[하는 일]
  1) 매칭홈 고객등록창에서 보낸 통화녹음 파일을 받아
  2) faster-whisper(로컬, 무료)로 한국어 텍스트로 변환하고
  3) 핵심 내용을 분석해 거래유형·지역·예산·평형·자금·이동기한·요약으로 정리한 뒤
  4) JSON으로 돌려줍니다. (음성이 PC 밖으로 나가지 않음 = 개인정보 안전)

[내용 분석 방식]
  - ollama(로컬 LLM)가 깔려 있으면 자동으로 사용 (완전 무료·완전 로컬, 품질 우수)
  - 없으면 규칙 기반(정규식)으로 최대한 추출 (전문은 항상 메모에 들어감)

자세한 설치/실행법은 '통화녹음-자동입력-설치가이드.md' 참고.
"""

import os

# 윈도우에서 모델 다운로드 시 심볼릭 링크 권한 오류(WinError 1314) 방지.
#   - 링크 대신 복사로 저장하게 함 → 관리자 권한/개발자 모드 없이도 동작.
#   - 반드시 huggingface_hub/faster_whisper import '전에' 설정해야 적용됨.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import re
import sys
import json
import glob
import shutil
import datetime
import tempfile
import urllib.request


# ──────────────────────────────────────────────────────────────
# GPU(CUDA) DLL 자동 연결
#   - pip로 깐 nvidia-cublas-cu12 / nvidia-cudnn-cu12 의 bin 폴더를
#     DLL 검색경로에 넣어 cublas64_12.dll, cudnn_*.dll 을 자동으로 찾게 함.
#   - 이걸 faster_whisper(ctranslate2) import '전에' 해야 적용됩니다.
# ──────────────────────────────────────────────────────────────
def _inject_cuda_dll_dirs():
    if os.name != "nt":
        return
    added = []
    for base in {os.path.dirname(p) for p in sys.path if p}:
        for binp in glob.glob(os.path.join(base, "nvidia", "*", "bin")):
            try:
                os.add_dll_directory(binp)
                os.environ["PATH"] = binp + os.pathsep + os.environ.get("PATH", "")
                added.append(binp)
            except OSError:
                pass
    # site-packages 직접 탐색 (가상환경/사용자설치 대비)
    try:
        import site
        roots = list(site.getsitepackages()) + [site.getusersitepackages()]
    except Exception:
        roots = []
    for root in roots:
        for binp in glob.glob(os.path.join(root, "nvidia", "*", "bin")):
            if binp not in added:
                try:
                    os.add_dll_directory(binp)
                    os.environ["PATH"] = binp + os.pathsep + os.environ.get("PATH", "")
                    added.append(binp)
                except OSError:
                    pass
    if added:
        print(f"[매칭홈] CUDA 라이브러리 경로 연결: {len(added)}곳")


_inject_cuda_dll_dirs()

from flask import Flask, request, jsonify, make_response
from faster_whisper import WhisperModel

# 변환이 끝난 통화녹음 원본을 백업할 폴더 (없으면 자동 생성)
BACKUP_DIR = os.environ.get("BACKUP_DIR", r"C:\통화목록")

# ──────────────────────────────────────────────────────────────
# 설정 (필요하면 이 부분만 바꾸면 됩니다)
# ──────────────────────────────────────────────────────────────
# 기본을 GPU 자동 사용으로. RTX A1000 6GB 기준:
#   - 모델 large-v3-turbo (large-v3의 4배 빠름, 정확도 95%+ 유지)
#   - compute float16 (turbo는 양자화 손실이 커서 한국어는 float16 권장, VRAM 약 1.5~2GB)
#   - 정확도 최우선이면 WHISPER_MODEL=large-v3 으로 바꾸면 됨
WHISPER_MODEL = os.environ.get("WHISPER_MODEL", "large-v3-turbo")  # tiny/base/small/medium/large-v3/large-v3-turbo
WHISPER_DEVICE = os.environ.get("WHISPER_DEVICE", "auto")       # auto: GPU 있으면 GPU, 없으면 CPU
WHISPER_COMPUTE = os.environ.get("WHISPER_COMPUTE", "")         # 비우면 device에 맞춰 자동 선택
WHISPER_BATCH = int(os.environ.get("WHISPER_BATCH", "8"))       # GPU 배치추론 크기(0이면 비활성). 속도↑
PORT = int(os.environ.get("PORT", "8787"))

USE_OLLAMA = os.environ.get("USE_OLLAMA", "1") == "1"
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
# 6GB에서 whisper(GPU)와 공존하려면 3B 권장. 7b는 whisper와 동시 적재 시 6GB 초과.
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")


def _resolve_ollama_model():
    """설정된 모델이 ollama에 없으면(404 원인) 실제 있는 모델로 자동 전환.
    우선순위: 설정값 그대로 → eeve → qwen2.5:7b → qwen2.5:3b → 첫 번째 모델."""
    global OLLAMA_MODEL
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=5) as r:
            names = [m.get("name", "") for m in json.loads(r.read().decode("utf-8")).get("models", [])]
    except Exception:
        return
    if not names:
        return
    if OLLAMA_MODEL in names or (OLLAMA_MODEL + ":latest") in names:
        return
    for cand in ("batiai/gemma4-12b:iq3",
                 "gemma4:12b-it-qat",
                 "hf.co/google/gemma-4-12B-it-qat-q4_0-gguf:latest",
                 "hf.co/google/gemma-4-12B-it-qat-q4_0-gguf",
                 "gemma4:e4b-it-qat", "gemma4:latest",
                 "eeve:latest", "eeve", "qwen2.5:7b", "qwen2.5:3b"):
        if cand in names:
            print(f"[매칭홈] 설정 모델({OLLAMA_MODEL})이 ollama에 없어 '{cand}'로 자동 전환")
            OLLAMA_MODEL = cand
            return
    # 부분일치 폴백: 이름에 gemma가 들어간 모델 우선(HF 등 변형 이름 대응)
    gem = [n for n in names if "gemma" in n.lower()]
    if gem:
        print(f"[매칭홈] 설정 모델({OLLAMA_MODEL})이 없어 gemma 계열 '{gem[0]}' 사용")
        OLLAMA_MODEL = gem[0]
        return
    print(f"[매칭홈] 설정 모델({OLLAMA_MODEL})이 없어 첫 모델 '{names[0]}' 사용")
    OLLAMA_MODEL = names[0]


_resolve_ollama_model()

# 매칭홈 select 항목과 '정확히' 일치해야 자동 선택됩니다.
TYPES = ["매매", "전세", "월세", "투자"]
FUNDS = ["전량 현금", "주담대 필요", "디딤돌/버팀목 진행", "기존집 처분 후", "기타"]
TIMINGS = ["3개월 내 이사", "6개월 내 여유", "매물 좋으면 즉시", "미정"]
# 입장(거래에서의 위치): 매수/매도/임대인(놓는 쪽)/임차인(구하는 쪽)
SIDES = ["buy", "sell", "landlord", "tenant"]


def _load_model():
    """GPU 우선 로드, 실패 시 CPU로 자동 폴백."""
    want = WHISPER_DEVICE
    # turbo는 디코더가 4층뿐이라 양자화 손실이 상대적으로 큼 → 한국어는 float16 권장.
    # (VRAM 약 1.5~2GB로 가벼워 6GB에 여유 있게 올라감)
    gpu_default = "float16" if "turbo" in WHISPER_MODEL else "int8_float16"
    order = []
    if want in ("auto", "cuda"):
        order.append(("cuda", WHISPER_COMPUTE or gpu_default))
    if want in ("auto", "cpu") or want == "cuda":
        order.append(("cpu", WHISPER_COMPUTE or "int8"))
    last = None
    for dev, comp in order:
        try:
            print(f"[매칭홈] Whisper 로딩 시도… ({WHISPER_MODEL}, {dev}/{comp})")
            m = WhisperModel(WHISPER_MODEL, device=dev, compute_type=comp)
            print(f"[매칭홈] 로딩 성공: {dev.upper()} 가속" + (" (배치추론 ON)" if dev == "cuda" and WHISPER_BATCH > 0 else ""))
            return m, dev
        except Exception as e:
            last = e
            print(f"[매칭홈] {dev} 로딩 실패 → 다음 방식 시도: {e}")
    raise last


model, ACTIVE_DEVICE = _load_model()

# GPU면 배치추론 파이프라인으로 감싸 속도 향상 (지원 안 되면 무시)
batched = None
if ACTIVE_DEVICE == "cuda" and WHISPER_BATCH > 0:
    try:
        from faster_whisper import BatchedInferencePipeline
        batched = BatchedInferencePipeline(model=model)
    except Exception as e:
        print("[매칭홈] 배치추론 미지원, 일반 모드 사용:", e)

print("[매칭홈] 준비 완료. 매칭홈에서 녹음을 올리면 처리합니다.")

app = Flask(__name__)


# ──────────────────────────────────────────────────────────────
# CORS (매칭홈 사이트 → 이 로컬 서버 호출 허용)
# ──────────────────────────────────────────────────────────────
@app.after_request
def add_cors(resp):
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "POST, GET, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
    resp.headers["Access-Control-Allow-Private-Network"] = "true"
    return resp


@app.route("/transcribe", methods=["OPTIONS"])
def preflight():
    return make_response("", 204)


@app.route("/health", methods=["GET"])
def health():
    return jsonify(ok=True, model=WHISPER_MODEL, device=ACTIVE_DEVICE,
                   batched=bool(batched), ollama=USE_OLLAMA, ollama_model=OLLAMA_MODEL)


# ──────────────────────────────────────────────────────────────
# 1) 음성 → 텍스트
# ──────────────────────────────────────────────────────────────
def transcribe(path):
    # GPU면 배치추론으로 더 빠르게. 실패하면 일반 모드로 자동 폴백.
    if batched is not None:
        try:
            segments, info = batched.transcribe(
                path, language="ko", batch_size=WHISPER_BATCH, vad_filter=True
            )
            return " ".join(s.text.strip() for s in segments).strip()
        except Exception as e:
            print("[매칭홈] 배치추론 실패 → 일반 모드로 처리:", e)
    segments, info = model.transcribe(
        path, language="ko", beam_size=5, vad_filter=True
    )
    return " ".join(s.text.strip() for s in segments).strip()


# ──────────────────────────────────────────────────────────────
# 2) 텍스트 → 구조화 (ollama 우선, 실패 시 규칙기반)
# ──────────────────────────────────────────────────────────────
def to_eok_manwon(text):
    """'5억 5천' / '5억5000' / '3억' 등을 만원 단위 숫자로."""
    text = text.replace(",", "")
    m = re.search(r"(\d+)\s*억(?:\s*(\d+)\s*천)?(?:\s*(\d+)\s*만)?", text)
    if m:
        eok = int(m.group(1)) * 10000
        chun = int(m.group(2)) * 1000 if m.group(2) else 0
        man = int(m.group(3)) if m.group(3) else 0
        return eok + chun + man
    m = re.search(r"(\d{3,6})\s*만", text)
    if m:
        return int(m.group(1))
    return None


def normalize(d):
    """LLM/규칙 결과를 매칭홈 select 값과 정확히 맞춤."""
    out = {"rel": True, "name": "", "type": "", "side": "", "region": "", "budMin": "", "budMax": "",
           "size": "", "monthly": "", "fund": "", "timing": "", "movein": "", "summary": "", "action": "", "warn": "",
           "moments": [], "cat": ""}
    if not isinstance(d, dict):
        return out
    rel = d.get("rel", True)
    if isinstance(rel, str):
        rel = rel.strip().lower() not in ("false", "0", "no", "아니오", "무관")
    out["rel"] = bool(rel)
    out["name"] = re.sub(r"[^가-힣a-zA-Z ]", "", str(d.get("name", ""))).strip()[:20]
    _mv = re.search(r"(20\d{2})[-./년\s]*(\d{1,2})[-./월\s]*(\d{1,2})", str(d.get("movein", "")))
    out["movein"] = "%s-%02d-%02d" % (_mv.group(1), int(_mv.group(2)), int(_mv.group(3))) if _mv else ""
    t = str(d.get("type", "")).strip()
    out["type"] = t if t in TYPES else ("월세" if "월세" in t else "전세" if "전세" in t else "매매" if "매매" in t else "투자" if "투자" in t else "")
    s = str(d.get("side", "")).strip().lower()
    if s in SIDES:
        out["side"] = s
    else:  # 한글/자연어로 와도 매핑
        out["side"] = ("sell" if ("매도" in s or "파" in s) else "buy" if ("매수" in s or "사" in s or "살" in s)
                       else "landlord" if ("임대인" in s or "놓" in s or "세놓" in s)
                       else "tenant" if ("임차" in s or "구하" in s or "들어" in s) else "")
    out["region"] = str(d.get("region", "")).strip()[:40]
    for k in ("budMin", "budMax", "size", "monthly"):
        v = d.get(k, "")
        if isinstance(v, (int, float)):
            out[k] = str(int(v))
        elif isinstance(v, str) and v.strip():
            num = re.sub(r"[^0-9]", "", v)
            out[k] = num
    f = str(d.get("fund", "")).strip()
    out["fund"] = f if f in FUNDS else ("전량 현금" if "현금" in f else "주담대 필요" if ("주담대" in f or "대출" in f) else "디딤돌/버팀목 진행" if ("디딤돌" in f or "버팀목" in f) else "기존집 처분 후" if "처분" in f else "")
    tm = str(d.get("timing", "")).strip()
    out["timing"] = tm if tm in TIMINGS else ("매물 좋으면 즉시" if "즉시" in tm else "3개월 내 이사" if "3개월" in tm else "6개월 내 여유" if "6개월" in tm else "미정" if "미정" in tm else "")
    out["summary"] = str(d.get("summary", "")).strip()
    out["action"] = str(d.get("action", "")).strip()[:120]
    out["warn"] = str(d.get("warn", "")).strip()[:120]
    _mo = d.get("moments")
    if isinstance(_mo, list):
        out["moments"] = [str(x).strip()[:150] for x in _mo if str(x).strip()][:5]
    elif isinstance(_mo, str) and _mo.strip():
        out["moments"] = [_mo.strip()[:150]]
    CATS = ("스팸/오접속", "실수요 고객(계약 진행중)", "실수요 고객(매물문의)", "임대인/공동중개", "타업종 영업/비매물")
    c = str(d.get("cat", "")).strip()
    if c in CATS:
        out["cat"] = c
    else:  # 자연어 변형 매핑
        out["cat"] = ("스팸/오접속" if ("스팸" in c or "오접" in c)
                      else "실수요 고객(계약 진행중)" if ("계약" in c and "실수요" in c) or "진행중" in c
                      else "실수요 고객(매물문의)" if ("실수요" in c or "매물문의" in c or "문의" in c)
                      else "임대인/공동중개" if ("임대인" in c or "공동" in c or "중개" in c)
                      else "타업종 영업/비매물" if ("타업종" in c or "영업" in c or "비매물" in c)
                      else "")
    if not out["rel"]:
        # 부동산 무관 일반 통화: 부동산 항목만 비움(오염 방지). 이름·요약은 유지.
        s = out["summary"] or "부동산과 무관한 일반 통화"
        if not s.startswith("[일반통화]"):
            s = "[일반통화] " + s
        for k in ("type", "side", "region", "budMin", "budMax",
                  "size", "monthly", "fund", "timing", "movein", "action", "warn"):
            out[k] = ""
        out["moments"] = []
        out["summary"] = s
    return out


# ──────────────────────────────────────────────────────────────
# 긴 녹음 자동 분할 분석 (컨텍스트 초과분을 구간별 처리 후 합침)
# ──────────────────────────────────────────────────────────────
LONG_TEXT_CHARS = int(os.environ.get("LONG_TEXT_CHARS", "6000"))  # 이 길이 넘으면 분할 모드
CHUNK_CHARS = int(os.environ.get("CHUNK_CHARS", "4500"))          # 구간 크기(자) — 작을수록 구간당 분석이 빠르고 안정적


def _split_chunks(text, limit=None):
    """긴 전문을 단어 경계 기준으로 구간 분할."""
    limit = limit or CHUNK_CHARS
    t = (text or "").strip()
    chunks = []
    while len(t) > limit:
        cut = t.rfind(" ", int(limit * 0.6), limit)
        if cut <= 0:
            cut = limit
        chunks.append(t[:cut].strip())
        t = t[cut:].strip()
    if t:
        chunks.append(t)
    return chunks


def _ollama_text(prompt, timeout=240):
    body = json.dumps({
        "model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
        "options": {"temperature": 0.1}
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return str(resp.get("response", "")).strip()


def _condense_long(text):
    """긴 전문 → 구간별 부분요약 모음(분석용 압축본). 실패 구간은 발췌로 대체."""
    chunks = _split_chunks(text)
    parts = []
    for i, ch in enumerate(chunks, 1):
        print(f"[매칭홈] 긴 통화 부분요약 {i}/{len(chunks)}…")
        try:
            s = _ollama_text(
                f"다음은 긴 전화 통화 녹취록의 {i}/{len(chunks)} 구간이다. "
                "이 구간 내용을 3~5문장으로 요약하라. 인물·금액·지역·평형·날짜·약속·요청사항은 빠뜨리지 마라. "
                "금액·날짜·조건이 담긴 결정적 발언이 있으면 1~2개를 원문 그대로 따옴표로 포함하라. "
                f"요약문만 출력하라.\n\n{ch}\n\n요약:")
        except Exception as e:
            print(f"[매칭홈] 부분요약 {i} 실패(발췌로 대체):", e)
            s = ch[:300]
        parts.append(f"[구간 {i}/{len(chunks)}] {s}")
    return ("통화가 길어 구간별로 요약했다. 아래 구간 요약 전체를 종합해 분석하라.\n"
            + "\n".join(parts))


def extract_with_ollama(text):
    prompt = (
        "너는 부동산 중개사의 통화 녹취록을 분석하는 비서다. "
        "아래 통화 내용을 분석해 JSON으로만 답하라. 설명 금지.\n"
        "[1단계] 이 통화가 부동산 매물·임대차 문의/상담 통화인지 먼저 판단하라.\n"
        "- 부동산과 무관한 일반 통화(사적 대화, 영업/스팸, 택배, 안부, 업무 잡담 등)면: rel=false, "
        'summary에 "[일반통화] " 뒤에 통화 내용 요약(1~3문장: 상대·용건·약속이나 결론)을 적어라. '
        'name은 통화에서 이름이 언급되면 채워라. 부동산 항목(type, side, region, budMin, budMax, size, monthly, fund, timing, movein, action)은 전부 ""로 비워라. 절대 추측으로 채우지 마라.\n'
        "[2단계] 부동산 관련 통화면 rel=true로 하고, 통화에서 실제로 언급된 정보만 채워라. 언급 없는 항목은 \"\".\n"
        "모든 금액은 반드시 '만원' 단위의 숫자만 적어라. (예: 5억5천 → 55000, 3억 → 30000, 보증금 1000/월 60 → budMin 1000, monthly 60)\n"
        "키와 허용값:\n"
        '- rel: true|false (부동산 문의 통화 여부)\n'
        '- name: 고객 이름(통화에서 언급된 경우만, 예: "김민수"), 없으면 ""\n'
        '- type: "매매"|"전세"|"월세"|"투자"|"" (임대차면 전세인지 월세인지 반드시 구분)\n'
        '- side: "buy"(살 사람·매수)|"sell"(팔 사람·매도)|"landlord"(세 놓는 임대인)|"tenant"(세 구하는 임차인)|"" '
        '(매매면 buy/sell, 전세·월세면 landlord/tenant 중 하나로 판단)\n'
        "- region: 희망 지역 동 이름 (예: 역삼동), 없으면 \"\"\n"
        "- budMin: 예산 하한(만원 숫자만), budMax: 예산 상한(만원 숫자만). 월세면 budMin=보증금(만원)\n"
        "- size: 희망 평형(제곱미터 숫자만, 평으로 말하면 *3.3), monthly: 월세 금액(만원 숫자만)\n"
        '- fund: "전량 현금"|"주담대 필요"|"디딤돌/버팀목 진행"|"기존집 처분 후"|"기타"|""\n'
        '- timing: "3개월 내 이사"|"6개월 내 여유"|"매물 좋으면 즉시"|"미정"|""\n'
        '- movein: 입주 희망일 "YYYY-MM-DD" (통화에 구체적 날짜·시기가 나온 경우만), 없으면 ""\n'
        "- summary: 핵심 2~3문장 요약(누가·무엇을·조건·다음 약속). 일반 통화도 같은 수준으로 요약하되 앞에 \"[일반통화] \"를 붙여라\n"
        "- action: 중개사가 다음에 할 일 한 줄 (예: '역삼 84㎡ 3건 추려 문자 발송'), 없으면 \"\"\n"
        '- warn: 주의해야 할 점 한 줄(컴플레인·민감사항·기한 임박·약속 불이행 위험 등), 없으면 ""\n'
        '- moments: 결정적 발언 3~5개 배열. 각 항목은 "화자: 발언 원문" 형식(예: "고객: 최대 3억까지는 생각하고 있어요"). '
        "금액·날짜·조건·약속이 담긴 발언을 우선 선택하고 원문 그대로 적어라. 없으면 []\n"
        '- cat: 통화 상대 분류. 다음 중 정확히 하나: "스팸/오접속"(광고·스팸·잘못 건 전화·무응답), '
        '"실수요 고객(계약 진행중)"(이미 특정 매물 계약·가계약·잔금·입주 단계를 진행 중), '
        '"실수요 고객(매물문의)"(매물을 찾거나 조건을 문의하는 실수요자), '
        '"임대인/공동중개"(집주인·임대인이거나 다른 부동산 사무소의 공동중개·매물 확인 전화), '
        '"타업종 영업/비매물"(보험·카드·은행·통신 등 부동산 매물과 무관한 업무·영업 전화), 판단 불가면 ""\n\n'
        f"통화 내용:\n{text[:6500]}\n\nJSON:"
    )
    body = json.dumps({
        "model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
        "format": "json", "options": {"temperature": 0.1}
    }).encode("utf-8")
    req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return json.loads(resp.get("response", "{}"))


def extract_with_rules(text):
    # 부동산 관련 키워드가 전혀 없으면 일반 통화로 처리(항목 오염 방지)
    _re_kw = ("매매", "전세", "월세", "아파트", "부동산", "매물", "임대", "임차", "보증금",
              "평형", "평수", "입주", "분양", "중개", "계약금", "잔금", "등기", "급매")
    if not any(k in text for k in _re_kw):
        return {"rel": False, "summary": (text[:80] + "…") if len(text) > 80 else text}
    out = {"rel": True, "summary": (text[:200] + "…") if len(text) > 200 else text}
    if "월세" in text:
        out["type"] = "월세"
    elif "전세" in text:
        out["type"] = "전세"
    elif "매매" in text or "분양" in text:
        out["type"] = "매매"
    # 입장(side): 매도/매수, 임대(놓다)/임차(구하다)
    if "매도" in text or "팔려" in text or "팝니다" in text or "내놓" in text:
        out["side"] = "sell"
    elif "매수" in text or "사려" in text or "살려고" in text or "구입" in text:
        out["side"] = "buy"
    if out.get("type") in ("전세", "월세"):
        if "세 놓" in text or "세놓" in text or "임대 놓" in text or "임대인" in text or "내놓" in text:
            out["side"] = "landlord"
        elif "구하" in text or "알아보" in text or "들어갈" in text or "임차" in text or "전세 구" in text or "월세 구" in text:
            out["side"] = "tenant"
    region = re.search(r"([가-힣]{2,4}동)", text)
    if region:
        out["region"] = region.group(1)
    buds = re.findall(r"\d+\s*억(?:\s*\d+\s*천)?|\d{3,6}\s*만", text)
    vals = [to_eok_manwon(b) for b in buds]
    vals = [v for v in vals if v]
    if vals:
        out["budMin"] = min(vals)
        out["budMax"] = max(vals)
    size = re.search(r"(\d{2,3})\s*(?:평형|평|㎡|제곱)", text)
    if size:
        n = int(size.group(1))
        out["size"] = round(n * 3.3) if ("평" in size.group(0) and "제곱" not in size.group(0)) else n
    if "즉시" in text or "바로" in text:
        out["timing"] = "매물 좋으면 즉시"
    elif "3개월" in text or "세 달" in text:
        out["timing"] = "3개월 내 이사"
    elif "6개월" in text:
        out["timing"] = "6개월 내 여유"
    if "현금" in text:
        out["fund"] = "전량 현금"
    elif "대출" in text or "주담대" in text:
        out["fund"] = "주담대 필요"
    elif "디딤돌" in text or "버팀목" in text:
        out["fund"] = "디딤돌/버팀목 진행"
    return out


def extract(text):
    base = text
    if USE_OLLAMA and len(text) > LONG_TEXT_CHARS:
        # 긴 녹음: 구간별 부분요약을 합친 압축본으로 분석(내용 유실 방지)
        try:
            base = _condense_long(text)
        except Exception as e:
            print("[매칭홈] 분할 요약 실패(앞부분만 분석):", e)
            base = text
    if USE_OLLAMA:
        try:
            return normalize(extract_with_ollama(base))
        except Exception as e:
            if getattr(e, "code", None) == 404:  # 모델 없음 → 실제 있는 모델로 전환 후 1회 재시도
                _resolve_ollama_model()
                try:
                    return normalize(extract_with_ollama(base))
                except Exception as e2:
                    print("[매칭홈] ollama 분석 실패, 규칙기반으로 대체:", e2)
            else:
                print("[매칭홈] ollama 분석 실패, 규칙기반으로 대체:", e)
    return normalize(extract_with_rules(text))


# 화자 분리(맥락 추정): 휴대폰 통화녹음은 모노라 정확한 분리는 어렵지만,
# LLM이 대화 맥락으로 '중개사:/고객:'를 추정해 줄바꿈 정리한다. ollama 없으면 원문 유지.
DIARIZE = os.environ.get("DIARIZE", "1") == "1"


def diarize(text, _retried=False):
    if not (USE_OLLAMA and DIARIZE) or not text.strip():
        return text
    # 긴 녹음: 구간별로 화자분리 후 이어붙임(전문 유실 없이 전체 보존)
    if len(text) > LONG_TEXT_CHARS:
        chunks = _split_chunks(text)
        outs = []
        for i, ch in enumerate(chunks, 1):
            print(f"[매칭홈] 화자분리 {i}/{len(chunks)} 구간…")
            outs.append(diarize(ch))
        return "\n".join(outs)
    try:
        prompt = (
            "다음은 전화 통화를 받아쓴 글이다. "
            "문맥을 보고 화자를 구분해 한 줄씩 정리하라. "
            "부동산 상담 통화면 '중개사:'와 '고객:'으로, 부동산과 무관한 일반 통화면 '화자1:'과 '화자2:'로 구분하라. "
            "내용은 바꾸거나 빼지 말고 말한 순서대로, 누가 말했는지만 앞에 붙여라. "
            "확실치 않으면 추정해서 붙여라. 결과 텍스트만 출력하라.\n\n"
            f"통화 받아쓰기:\n{text}\n\n정리:"
        )
        body = json.dumps({
            "model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
            "options": {"temperature": 0.1}
        }).encode("utf-8")
        req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=300) as r:  # 구간 전문 재출력에 수 분 걸릴 수 있음
            resp = json.loads(r.read().decode("utf-8"))
        out = str(resp.get("response", "")).strip()
        return out or text
    except Exception as e:
        if (not _retried) and getattr(e, "code", None) == 404:  # 모델 없음 → 전환 후 1회만 재시도
            _resolve_ollama_model()
            return diarize(text, _retried=True)
        print("[매칭홈] 화자분리 실패(원문 유지):", e)
        return text


# ──────────────────────────────────────────────────────────────
# 메인 엔드포인트
# ──────────────────────────────────────────────────────────────
@app.route("/transcribe", methods=["POST"])
def handle():
    try:
        f = request.files.get("audio")
        if not f:
            return jsonify(ok=False, message="audio 파일이 없습니다.")
        suffix = os.path.splitext(f.filename or "")[1] or ".m4a"
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            f.save(tmp.name)
            tmp_path = tmp.name
        try:
            print(f"[매칭홈] 변환 시작: {f.filename}")
            text = transcribe(tmp_path)
            print(f"[매칭홈] 변환 완료 ({len(text)}자). 내용 분석 중…")
            fields = extract(text)
            text = diarize(text)  # 화자 분리(중개사/고객) 정리본으로 교체 (ollama 있을 때)
            # (변경 2026-06-05) C:\통화목록 완성본 백업은 불필요해 중단함 — 원본은 업로드 위치/OneDrive에 보존.
            return jsonify(ok=True, transcript=text, fields=fields)
        finally:
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    except Exception as e:
        return jsonify(ok=False, message=str(e))


if __name__ == "__main__":
    print(f"[매칭홈] http://localhost:{PORT} 에서 대기 중")
    app.run(ho