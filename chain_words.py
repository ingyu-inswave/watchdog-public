"""사슬 상태의 공용 낱말(이슈 #1947·#1955) — 화면(계보 카드)·CLI(`chain_cli`)·판정(`chain_state`)이 함께 쓴다.

판정 모듈(`chain_state`)은 tracker·sessguard·sessionlist·pan_check 를 머리에서 싣는다. `bin/chain` 은 서버 JSON 을 글로 바꿀
뿐인데 그 낱말 몇 개 때문에 판정 쪽을 통째로 싣던 것을 여기로 갈랐다(#1955 — 기동이 그만큼 무거웠다). 이 모듈은 표준 라이브러리
밖을 싣지 않는다. 둘이 다른 말을 하면 실패다(spec 3) — 낱말은 여기 하나만 고친다."""

ROLE_WORD = {"tail": "꼬리", "mid": "중간"}
UNKNOWN_LINE = "※ 세션을 확인하지 못했다 — 도는 중·끊김·지난 예약·닫을 차례는 판정하지 않았다"
# 열린 사슬 목록의 정렬 — 멈춤(끊김·지난 예약·닫을 차례), 결정 기다림, 띄울 차례·대기, 나머지
KIND_RANK = {"broken": 0, "past": 0, "close": 0, "ask": 1, "idle": 2}


def clock_text(stamp):
    """`2026-11-11T11:01:00` → `11-11 11:01`. 모르는 꼴이면 ''."""
    stamp = stamp or ""
    return stamp[5:16].replace("T", " ") if len(stamp) >= 16 else ""
