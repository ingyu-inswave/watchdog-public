"""판 문(이슈 #2294 판 D 3.2·3.3) — 콘솔 판 머리 `X-Watchdog-Version` 을 서버 판과 견줘 426 을 가른다.

순수 함수만 둔다. 서버 판 짝 `s`(호환, 발행)와 폭 `lag` 는 부르는 쪽(`server/api.py`)이 넘긴다. 거절은 호환 번호만
본다 — 콘솔 호환 < 서버 호환 − 폭이거나, 머리가 없거나 `<정수>.<정수>` 꼴이 아니면 426. 이 검사는 보안 장치가
아니다(접근은 연결 토큰이 지킨다)."""
import re

HEADER = "X-Watchdog-Version"
VERSION_RE = re.compile(r"^(\d+)\.(\d+)$")


def parse(text):
    """`<호환>.<발행>` → `(호환, 발행)` 정수 짝. 앞뒤 공백은 뗀다. 꼴이 아니면 None."""
    m = VERSION_RE.match((text or "").strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


def text_of(pair):
    """`(호환, 발행)` → `"호환.발행"`."""
    return f"{pair[0]}.{pair[1]}"


def minimum(s, lag):
    """받는 가장 낮은 콘솔 호환 번호 = 서버 호환 − 폭(음수일 수 있다)."""
    return int(s[0]) - int(lag)


def refusal(raw, s, lag):
    """426 `upgrade_required` 본문(판 D 2.4 의 평평한 칸)."""
    m = minimum(s, lag)
    return {"error": "upgrade_required",
            "message": f"콘솔 판이 서버가 받는 폭 밖이다 — 호환 {m} 이상으로 올려라",
            "server_version": text_of(s), "min_version": m, "console_version": (raw or "").strip()}


def check(headers, s, lag):
    """받으면 None, 거절이면 `(426, 본문)`. `headers` 는 `.get` 이 있는 것(`http.client.HTTPMessage` 는 대소문자를
    가리지 않는다)."""
    raw = (headers.get(HEADER) or "").strip()
    c = parse(raw)
    if c is not None and c[0] >= minimum(s, lag):
        return None
    return 426, refusal(raw, s, lag)
