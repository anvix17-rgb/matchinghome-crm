# -*- coding: utf-8 -*-
"""
매칭홈 CRM — 통화녹음 폴더 자동처리 배치 워커 (자가호스팅 / 비용 0원)

[하는 일]
  고정 폴더(기본 ./통화녹음)를 감시하다가 음성 파일이 들어오면 자동으로:
    1) 파일명에서 전화번호·이름·날짜·통화시각 추출
    2) faster-whisper로 텍스트 변환 (무료·로컬)
    3) 핵심 내용 구조화 요약 (ollama 또는 규칙기반)
    4) 전화번호로 Supabase customers 테이블 조회
        - 있으면  → note(메모)에 통화내용 누적 + 비어있는 항목만 채움 (PATCH)
        - 없으면  → 신규 고객으로 바로 생성, stage=1(신규문의) (POST)
    5) 처리한 파일을 ./통화녹음/처리완료 로 이동 (중복 처리 방지)
  음성·내용이 PC 밖으로 나가지 않습니다(개인정보 안전). 변환 비용 0원.

[필요한 환경변수]
  SUPABASE_SERVICE_KEY  : Supabase service_role 키 (쓰기 권한). 직접 입력하세요.
  (OWNER_ID 는 아래 기본값이 이미 본인 계정으로 설정되어 있습니다)

자세한 설치/실행법은 '통화녹음-자동입력-설치가이드.md' 참고.
"""

import os
import re
import time
import json
import shutil
import datetime
import urllib.request
import urllib.parse

# 변환/추출 로직은 STT 서버 파일에서 그대로 재사용 (같은 폴더에 있어야 함)
from budongsan_stt_server import transcribe, extract, diarize  # noqa: F401

# ──────────────────────────────────────────────────────────────
# 설정
# ──────────────────────────────────────────────────────────────
WATCH_DIR = os.environ.get("WATCH_DIR", "통화녹음")
DONE_DIR = os.environ.get("DONE_DIR", os.path.join(WATCH_DIR, "처리완료"))
FAIL_DIR = os.environ.get("FAIL_DIR", os.path.join(WATCH_DIR, "처리실패"))
POLL_SEC = int(os.environ.get("POLL_SEC", "20"))
MIN_TEXT_LEN = int(os.environ.get("MIN_TEXT_LEN", "20"))  # 이보다 짧으면 스팸으로 보고 스킵
# 이 날짜(YYYYMMDD) 이전 녹음은 처리하지 않고 폴더에 그대로 둠(옛 녹음 보호).
# 빈 값이면 전부 처리.
MIN_FILE_DATE = os.environ.get("MIN_FILE_DATE", "")

SUPABASE_URL = "https://rznvnrhhtxshbcghfege.supabase.co"
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
OWNER_ID = os.environ.get("OWNER_ID", "6c71dd15-5c82-4ae4-8cea-cc0ff6041913")

AUDIO_EXT = (".m4a", ".mp3", ".wav", ".amr", ".aac", ".ogg", ".flac", ".3gp")
TYPE_MAP = {"매매": "sale", "전세": "jeonse", "월세": "rent", "투자": "invest"}


def log(*a):
    print("[" + datetime.datetime.now().strftime("%H:%M:%S") + "]", *a, flush=True)


# ──────────────────────────────────────────────────────────────
# 파일명 파싱 (앱과 동일 규칙)
# ──────────────────────────────────────────────────────────────
def digits(s):
    return re.sub(r"[^0-9]", "", s or "")


def norm_phone(d):
    d = digits(d)
    if len(d) >= 10:
        return d[:3] + "-" + d[3:-4] + "-" + d[-4:]
    return ""


def parse_name(fn):
    base = os.path.splitext(fn)[0]
    out = {"phone": "", "date": "", "name": "", "ts": "", "dt": ""}
    pm = re.search(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}", base)
    if pm:
        out["phone"] = norm_phone(pm.group(0))
    dm = re.search(r"(20\d{2})[-.\s_]?(\d{2})[-.\s_]?(\d{2})", base)
    if dm and 1 <= int(dm.group(2)) <= 12 and 1 <= int(dm.group(3)) <= 31:
        out["date"] = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
    # 통화 시각(중복키·표시용): YYYYMMDDhhmmss
    full = re.search(r"(20\d{2})[-.\s_]?(\d{2})[-.\s_]?(\d{2})[-.\s_T]*(\d{2})[-.\s_:]?(\d{2})[-.\s_:]?(\d{2})?", base)
    if full:
        out["ts"] = full.group(1) + full.group(2) + full.group(3) + full.group(4) + full.group(5) + (full.group(6) or "00")
        out["dt"] = f"{full.group(1)}-{full.group(2)}-{full.group(3)} {full.group(4)}:{full.group(5)}"
    if not out["date"]:
        tmp = base
        if out["phone"]:
            tmp = re.sub(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}", " ", tmp)
        ym = re.search(r"(?:^|[^0-9])(\d{2})(\d{2})(\d{2})(?:[^0-9]|$)", tmp)
        if ym and 1 <= int(ym.group(2)) <= 12 and 1 <= int(ym.group(3)) <= 31:
            out["date"] = f"20{ym.group(1)}-{ym.group(2)}-{ym.group(3)}"
    t = re.sub(r"통화\s*녹음|녹음파일|녹음|recording|voice", " ", base, flags=re.I)
    if out["phone"]:
        t = re.sub(r"01[016789][-\s]?\d{3,4}[-\s]?\d{4}", " ", t)
    t = re.sub(r"20\d{2}[-.\s_]?\d{2}[-.\s_]?\d{2}", " ", t)
    t = re.sub(r"\d{4,}", " ", t)
    t = re.sub(r"[_\-.]", " ", t)
    nm = re.search(r"[가-힣]{2,5}", t)
    if nm:
        out["name"] = nm.group(0)
    return out


# ──────────────────────────────────────────────────────────────
# Supabase REST (customers 테이블 직접)
# ──────────────────────────────────────────────────────────────
def sb_headers(extra=None):
    h = {
        "apikey": SUPABASE_KEY,
        "Content-Type": "application/json",
    }
    # 구형 JWT(service_role, eyJ...) 키만 Authorization 헤더 사용.
    # 새 형식(sb_secret_...) 키를 Bearer로 보내면 401 → apikey 단독 전송.
    if SUPABASE_KEY.startswith("eyJ"):
        h["Authorization"] = "Bearer " + SUPABASE_KEY
    if extra:
        h.update(extra)
    return h


def sb_get(path):
    url = f"{SUPABASE_URL}/rest/v1/{path}"
    req = urllib.request.Request(url, headers=sb_headers())
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def find_customer_by_phone(phone):
    """하이픈 포함 정확 일치 우선, 실패 시 숫자만 비교로 폴백."""
    cols = "id,ext_id,phone,note,area,fund,timeline,size_m2,deal_type,side,budget_min,budget_max,rent,history,rec_sigs,rec_count,action_memo,name,move_date,category"
    q = f"customers?select={cols}&phone=eq.{urllib.parse.quote(phone)}&limit=1"
    rows = sb_get(q)
    if rows:
        return rows[0]
    pdig = digits(phone)
    allrows = sb_get("customers?select=id,phone&limit=5000")
    match_id = None
    for r in allrows:
        if digits(r.get("phone", "")) == pdig:
            match_id = r["id"]
            break
    if match_id is None:
        return None
    return sb_get(f"customers?select={cols}&id=eq.{match_id}&limit=1")[0]


def next_ext_id():
    rows = sb_get("customers?select=ext_id")
    mx = 0
    for r in rows:
        try:
            mx = max(mx, int(r.get("ext_id") or 0))
        except (ValueError, TypeError):
            pass
    return str(mx + 1)


def sb_patch(row_id, payload):
    url = f"{SUPABASE_URL}/rest/v1/customers?id=eq.{row_id}"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers=sb_headers({"Prefer": "return=minimal"}),
                                 method="PATCH")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


def sb_insert(payload):
    url = f"{SUPABASE_URL}/rest/v1/customers"
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body,
                                 headers=sb_headers({"Prefer": "return=minimal"}),
                                 method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status


# ──────────────────────────────────────────────────────────────
# 반영 로직
# ──────────────────────────────────────────────────────────────
def now_stamp():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")


def to_int(v):
    try:
        return int(v)
    except (ValueError, TypeError):
        return None


def build_note(fields, transcript, parsed, nth=0):
    when = parsed.get("dt") or parsed.get("date") or datetime.date.today().isoformat()
    head = f"[{when} 통화" + (f" #{nth}" if nth else "") + "]"
    rec = ("녹음파일: " + parsed["fn"]) if parsed.get("fn") else ""
    summ = ("요약: " + fields["summary"]) if fields.get("summary") else ""
    moments = fields.get("moments") or []
    mom = ("핵심발언:\n" + "\n".join("- " + str(m).strip() for m in moments if str(m).strip())) if moments else ""
    body = ("전문: " + transcript) if transcript else ""
    return "\n".join(x for x in [head, rec, summ, mom, body] if x).strip()


def def_side(type_code):
    return "buy" if type_code in ("sale", "invest") else "tenant"


# 메모 통화 블록 헤더: [YYYY-MM-DD HH:MM 통화 #n]
_NOTE_HDR = re.compile(r"\[(20\d{2}-\d{2}-\d{2}(?: \d{2}:\d{2})?) 통화(?: #\d+)?\]")


def merge_note_sorted(old_note, new_block):
    """통화 블록을 통화시각 기준 시간순으로 정렬하고 #번호를 1부터 다시 부여."""
    src = (old_note or "").strip()
    blocks = []
    idxs = [m.start() for m in _NOTE_HDR.finditer(src)]
    if src and not idxs:
        blocks.append((None, src))  # 헤더 없는 기존 메모는 머리말로 보존
    elif src:
        if idxs[0] > 0:
            blocks.append((None, src[:idxs[0]].strip()))
        bounds = idxs + [len(src)]
        for a, b in zip(bounds, bounds[1:]):
            seg = src[a:b].strip()
            m = _NOTE_HDR.match(seg)
            blocks.append((m.group(1) if m else None, seg))
    nb = (new_block or "").strip()
    if nb:
        m = _NOTE_HDR.match(nb)
        blocks.append((m.group(1) if m else None, nb))
    head = [seg for ts, seg in blocks if ts is None and seg]
    timed = sorted([(ts, seg) for ts, seg in blocks if ts is not None], key=lambda x: x[0])
    out = list(head)
    for i, (ts, seg) in enumerate(timed, 1):
        out.append(_NOTE_HDR.sub(lambda mm: f"[{mm.group(1)} 통화 #{i}]", seg, count=1))
    return "\n\n".join(out).strip()


def action_line(fields, parsed):
    """실행 액션(요약) 한 줄: [통화일시] 액션: … · 주의: …"""
    bits = []
    if fields.get("action"):
        bits.append("액션: " + str(fields["action"]).strip())
    if fields.get("warn"):
        bits.append("주의: " + str(fields["warn"]).strip())
    if not bits:
        return ""
    when = parsed.get("dt") or parsed.get("date") or ""
    return ((f"[{when}] ") if when else "") + " · ".join(bits)


def rec_key(parsed):
    # 전화번호 + 통화시각(파일명 바뀌어도 동일). 시각 없으면 전화+날짜
    phone = digits(parsed.get("phone") or "")
    when = parsed.get("ts") or parsed.get("date") or ""
    return f"{phone}@{when}"


def upsert_customer(parsed, fields, transcript):
    phone = parsed["phone"]
    type_code = TYPE_MAP.get(fields.get("type", ""), "")
    side = fields.get("side") or def_side(type_code or "sale")
    key = rec_key(parsed)

    existing = find_customer_by_phone(phone) if phone else None

    if existing:
        # 전화번호+통화시각이 같으면 중복 → 건너뜀 (파일명 변경 무관)
        prev_sigs = existing.get("rec_sigs")
        prev_sigs = prev_sigs if isinstance(prev_sigs, list) else []
        if key in prev_sigs:
            log(f"  중복 통화 건너뜀(전화+시각 동일): {phone} {parsed.get('dt') or ''}")
            return "중복", existing.get("ext_id"), phone
        rec_count = (to_int(existing.get("rec_count")) or 0) + 1
        note_block = build_note(fields, transcript, parsed, rec_count)
        old_note = existing.get("note") or ""
        hist = existing.get("history") or []
        hist = hist if isinstance(hist, list) else []
        hist.insert(0, {"ts": now_stamp(), "desc": f"통화녹음 자동입력(업데이트 · 통화 {rec_count}번째)"})
        payload = {
            "note": merge_note_sorted(old_note, note_block),  # 통화 시간순 정렬·번호 재부여
            "history": hist,
            "rec_sigs": prev_sigs + [key],
            "rec_count": rec_count,
        }
        _al = action_line(fields, parsed)
        if _al:
            old_am = (existing.get("action_memo") or "").strip()
            payload["action_memo"] = (old_am + "\n" + _al).strip() if old_am else _al
        # 자동 분류: 비어 있으면 채우고, 실수요(매물문의)→(계약 진행중) 승격만 허용
        _cat = fields.get("cat") or ""
        if _cat:
            old_cat = (existing.get("category") or "").strip()
            if (not old_cat) or (old_cat == "실수요 고객(매물문의)" and _cat == "실수요 고객(계약 진행중)"):
                payload["category"] = _cat
        if fields.get("side"):
            payload["side"] = fields["side"]
        if not existing.get("area") and fields.get("region"):
            payload["area"] = fields["region"]
        if not existing.get("fund") and fields.get("fund"):
            payload["fund"] = fields["fund"]
        if not existing.get("timeline") and fields.get("timing"):
            payload["timeline"] = fields["timing"]
        if not existing.get("size_m2") and to_int(fields.get("size")) is not None:
            payload["size_m2"] = to_int(fields.get("size"))
        if not existing.get("budget_min") and to_int(fields.get("budMin")) is not None:
            payload["budget_min"] = to_int(fields.get("budMin"))
        if not existing.get("budget_max") and to_int(fields.get("budMax")) is not None:
            payload["budget_max"] = to_int(fields.get("budMax"))
        if not existing.get("rent") and to_int(fields.get("monthly")) is not None:
            payload["rent"] = to_int(fields.get("monthly"))
        if existing.get("name") in (None, "", "(미확인)"):
            _ts2 = str(parsed.get("ts") or "")
            _tag2 = (_ts2[:8] + "_" + _ts2[8:12]) if len(_ts2) >= 12 else (parsed.get("date") or datetime.date.today().isoformat()).replace("-", "")
            _nm2 = "_".join(x for x in [parsed.get("name") or fields.get("name") or "", phone or "", _tag2] if x)
            if _nm2:
                payload["name"] = _nm2
        if not existing.get("move_date") and fields.get("movein"):
            payload["move_date"] = fields["movein"]
        sb_patch(existing["id"], payload)
        return f"기존(통화 {rec_count}번째)", existing.get("ext_id"), phone

    # 일반 통화도 고객 목록에 추가(요청사항). 부동산 항목은 비어 있고 메모에 [일반통화] 요약+전문이 쌓임.
    # 신규: 바로 생성 (stage=1 신규문의)
    note_block = build_note(fields, transcript, parsed, 1)
    # 첫 등록 이름 형식: 이름_연락처_통화일시 (이름 없으면 연락처_통화일시)
    _ts = str(parsed.get("ts") or "")
    _tag = (_ts[:8] + "_" + _ts[8:12]) if len(_ts) >= 12 else (parsed.get("date") or datetime.date.today().isoformat()).replace("-", "")
    reg_name = "_".join(x for x in [parsed.get("name") or fields.get("name") or "", phone or "", _tag] if x) or "(미확인)"
    payload = {
        "owner_id": OWNER_ID,
        "ext_id": next_ext_id(),
        "name": reg_name,
        "phone": phone or None,
        "deal_type": type_code or "sale",
        "side": side,
        "stage": 1,
        "area": fields.get("region") or None,
        "budget_min": to_int(fields.get("budMin")),
        "budget_max": to_int(fields.get("budMax")),
        "size_m2": to_int(fields.get("size")),
        "rent": to_int(fields.get("monthly")),
        "fund": fields.get("fund") or None,
        "timeline": fields.get("timing") or None,
        "inq_date": parsed.get("date") or datetime.date.today().isoformat(),
        "move_date": fields.get("movein") or None,
        "note": note_block,
        "action_memo": action_line(fields, parsed) or None,
        "category": fields.get("cat") or None,
        "rec_sigs": [key],
        "rec_count": 1,
        "closed": False,
        "history": [{"ts": now_stamp(), "desc": "통화녹음 자동입력(신규 · 통화 1번째)"}],
    }
    sb_insert(payload)
    return "신규", payload["ext_id"], phone


# ──────────────────────────────────────────────────────────────
# 파일 처리
# ──────────────────────────────────────────────────────────────
def process_file(path):
    name = os.path.basename(path)
    parsed = parse_name(name)
    parsed["fn"] = name  # 녹음파일 검색어(메모 기록용)
    log(f"처리 시작: {name} (이름 {parsed.get('name') or '-'} / 연락처 {parsed.get('phone') or '-'} / 문의일 {parsed.get('date') or '-'})")
    text = transcribe(path)
    if len(text.strip()) < MIN_TEXT_LEN:
        log(f"  내용이 너무 짧음({len(text.strip())}자) → 스킵(스팸 추정)")
        return "skip"
    fields = extract(text)
    text = diarize(text)  # 화자 분리(중개사/고객) 정리본
    kind, ext_id, phone = upsert_customer(parsed, fields, text)
    log(f"  {kind} 고객 반영 완료: ext_id={ext_id} {phone}")
    return "ok"


def move_to(path, dest_dir):
    os.makedirs(dest_dir, exist_ok=True)
    base = os.path.basename(path)
    dest = os.path.join(dest_dir, base)
    if os.path.exists(dest):
        stem, ext = os.path.splitext(base)
        dest = os.path.join(dest_dir, stem + "_" + datetime.datetime.now().strftime("%H%M%S") + ext)
    shutil.move(path, dest)


# ──────────────────────────────────────────────────────────────
# 메인 감시 루프
# ──────────────────────────────────────────────────────────────
def main():
    if not SUPABASE_KEY:
        log("[오류] SUPABASE_SERVICE_KEY 환경변수가 비어 있습니다. supabase-key.txt 를 확인하세요.")
        return
    os.makedirs(WATCH_DIR, exist_ok=True)
    log(f"통화녹음 폴더 감시 시작: {os.path.abspath(WATCH_DIR)}")
    log(f"{POLL_SEC}초마다 새 파일을 확인합니다. 종료하려면 Ctrl+C.")
    last_old_count = -1
    while True:
        try:
            files = [f for f in os.listdir(WATCH_DIR)
                     if f.lower().endswith(AUDIO_EXT) and os.path.isfile(os.path.join(WATCH_DIR, f))]
            # 옛 녹음 보호: MIN_FILE_DATE 이전 파일은 건너뜀(그대로 둠)
            if MIN_FILE_DATE:
                fresh = []
                old_count = 0
                for f in files:
                    # 파일명 속 유효 날짜(YYYYMMDD) 전부 수집 — 연도 2015~2030, 월·일 검증.
                    # 녹음 타임스탬프는 보통 마지막에 오므로 마지막 토큰 사용(전화번호 오인 방지).
                    cands = []
                    for mm in re.finditer(r"20[0-9]{6}", f):
                        s = mm.group(0)
                        if ("2015" <= s[:4] <= "2030"
                                and "01" <= s[4:6] <= "12"
                                and "01" <= s[6:8] <= "31"):
                            cands.append(s)
                    d = cands[-1] if cands else (parse_name(f).get("date") or "").replace("-", "")
                    if d and d < MIN_FILE_DATE:
                        old_count += 1
                    else:
                        fresh.append(f)
                if old_count and old_count != last_old_count:
                    log(f"옛 녹음 {old_count}개는 건너뜁니다(기준 {MIN_FILE_DATE} 이전 · 파일은 그대로 둠).")
                    last_old_count = old_count
                files = fresh
            for f in sorted(files):
                path = os.path.join(WATCH_DIR, f)
                try:
                    result = process_file(path)
                    move_to(path, DONE_DIR if result in ("ok", "skip") else FAIL_DIR)
                except Exception as e:
                    log(f"  처리 실패: {f} -> {e}")
                    try:
                        move_to(path, FAIL_DIR)
                    except Exception:
                        pass
            time.sleep(POLL_SEC)
        except KeyboardInterrupt:
            log("종료합니다.")
            break
        except Exception as e:
            log(f"[감시 오류] {e}")
            time.sleep(POLL_SEC)


if __name__ == "__main__":
    main()
