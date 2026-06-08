# -*- coding: utf-8 -*-
"""기존 고객 일괄 재분류 — note(통화 요약·핵심발언)를 eeve로 분석해 category 채움.
이미 분류된 고객은 건드리지 않음. 결과는 콘솔(로그파일)로."""
import json
import os
import urllib.request

os.chdir(os.path.dirname(os.path.abspath(__file__)))

key = ""
for line in open("supabase-key.txt", encoding="utf-8-sig", errors="ignore"):
    s = line.strip()
    if s.upper().startswith("SUPABASE_SERVICE_KEY="):
        key = s.split("=", 1)[1].strip()
if not key:
    print("키 없음")
    raise SystemExit(1)

SB = "https://rznvnrhhtxshbcghfege.supabase.co"
H = {"apikey": key, "Content-Type": "application/json"}
OLLAMA = "http://127.0.0.1:11434"
MODEL = "eeve"
CATS = ("스팸/오접속", "실수요 고객(계약 진행중)", "실수요 고객(매물문의)",
        "임대인/공동중개", "타업종 영업/비매물")


def sb(path, data=None, method="GET"):
    h = dict(H)
    if data is not None:
        h["Prefer"] = "return=minimal"
    req = urllib.request.Request(SB + "/rest/v1/" + path,
                                 data=(json.dumps(data).encode("utf-8") if data is not None else None),
                                 headers=h, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        b = r.read().decode("utf-8")
        return json.loads(b) if b else None


try:
    with urllib.request.urlopen(OLLAMA + "/api/tags", timeout=5) as r:
        names = [m.get("name", "") for m in json.loads(r.read().decode("utf-8")).get("models", [])]
    if not ("eeve" in names or "eeve:latest" in names):
        MODEL = names[0] if names else "eeve"
except Exception as e:
    print("ollama 연결 실패:", e)
    raise SystemExit(1)


def digest(note):
    keep, total = [], 0
    for ln in (note or "").splitlines():
        t = ln.strip()
        if t.startswith("[20") or t.startswith("요약:") or t.startswith("핵심발언") or t.startswith("- "):
            keep.append(t)
            total += len(t)
            if total > 2500:
                break
    return "\n".join(keep)[:2500]


def classify(name, note):
    info = digest(note)
    if not info:
        return ""
    prompt = (
        "다음은 부동산 중개사무소 CRM의 한 고객 카드에 쌓인 통화 기록 요약이다. "
        "이 상대를 아래 다섯 가지 중 하나로 분류해 JSON으로만 답하라. 설명 금지.\n"
        '- "스팸/오접속": 광고·스팸·잘못 건 전화·무의미한 통화\n'
        '- "실수요 고객(계약 진행중)": 특정 매물의 계약·가계약·잔금·입주를 진행 중\n'
        '- "실수요 고객(매물문의)": 매물을 찾거나 조건을 문의하는 실수요자\n'
        '- "임대인/공동중개": 집주인·임대인이거나 다른 부동산 사무소(공동중개·매물 확인)\n'
        '- "타업종 영업/비매물": 보험·카드·은행·통신 등 매물과 무관한 업무·영업 전화\n'
        '판단 불가면 "". 형식: {"cat": "분류명"}\n\n'
        "고객명: " + (name or "") + "\n통화 기록:\n" + info + "\n\nJSON:"
    )
    body = json.dumps({"model": MODEL, "prompt": prompt, "stream": False,
                       "format": "json", "options": {"temperature": 0.1}}).encode("utf-8")
    req = urllib.request.Request(OLLAMA + "/api/generate", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=240) as r:
        resp = json.loads(r.read().decode("utf-8"))
    try:
        d = json.loads(resp.get("response", "{}"))
    except Exception:
        return ""
    c = str(d.get("cat", "")).strip()
    if c in CATS:
        return c
    if "스팸" in c or "오접" in c:
        return "스팸/오접속"
    if "진행" in c:
        return "실수요 고객(계약 진행중)"
    if "실수요" in c or "문의" in c:
        return "실수요 고객(매물문의)"
    if "임대인" in c or "공동" in c:
        return "임대인/공동중개"
    if "타업종" in c or "영업" in c or "비매물" in c:
        return "타업종 영업/비매물"
    return ""


rows = sb("customers?select=id,ext_id,name,note,category&order=created_at")
print("대상:", len(rows), "명 / 모델:", MODEL)
done = skip = hold = 0
for r in rows:
    if (r.get("category") or "").strip():
        skip += 1
        continue
    try:
        cat = classify(r.get("name"), r.get("note"))
    except Exception as e:
        print("실패:", (r.get("name") or "")[:30], "->", e)
        hold += 1
        continue
    if not cat:
        print("판단불가:", (r.get("name") or "")[:30])
        hold += 1
        continue
    sb("customers?id=eq." + str(r["id"]), {"category": cat}, "PATCH")
    done += 1
    print("OK", (r.get("name") or "")[:30], "->", cat)
print("완료: 분류", done, "/ 기존유지", skip, "/ 보류", hold)
