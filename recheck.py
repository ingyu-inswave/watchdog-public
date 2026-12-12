"""다시 챙길 날(이슈 #20147) — 순수 판정과 글.

새 상태를 만들지 않는다. 날짜는 보관 칸 `archived_until` 을 그대로 쓰고, `wait_since`(기다린 첫날, `YYYY-MM-DD`)와
`wait_note`(기다리는 것)가 더해진다. `wait_since` 가 차 있으면 「다시 챙길 날」, 비어 있으면 그냥 보관이다.

**표준 라이브러리만 싣는다.** 자동 발사 문(`launchgate`)이 이 모듈을 읽는데, 그 문은 가볍게 묶여 있다
(`tests/test_launchgate.py::test_imports_stay_light`). `next_view`·`diagnose`·`tracker` 도 싣지 않는다.
쓰기는 `tracker.recheck_*` 가 하고, 정본 규칙은 `specs/2026-12-09-recheck-20147-mockups/decisions.md` 4절이다.
"""
import datetime as _dt
import re

NOTE_MAX = 60
OPEN_PAST = 3          # 지난 것을 펴 두는 줄 수
QUICK = (("내일", 1), ("한 주 뒤", 7), ("두 주 뒤", 14), ("4주 뒤", 28))

_WEEKDAYS = "월화수목금토일"   # next_view.WEEKDAYS 와 같은 글(싣지 않으려고 둔다)
# 줄바꿈·제어 문자 — resvact._BREAK 와 같은 꼴(싣지 않으려고 둔다)
_BREAK = re.compile(r"\s*[\x00-\x1f\x7f\x85  ]+\s*")


def day(at):
    """`"2026-12-16"` → `"12-16(수)"`. `diagnose._day` 와 같은 글."""
    return f"{at[5:]}({_WEEKDAYS[_dt.date.fromisoformat(at).weekday()]})"


ANSWER_NOTE_FMT = "답해도 세션은 안 뜬다. 다시 챙길 날 {day}이 걸려 있다. 이으려면 날짜를 지우고 띄운다"
DECISION_SKIP = "[결정 재개 안 함] 다시 챙길 날이 걸려 있다 — 사람이 띄운다"
HAND = "사람이 띄운다"      # 문을 안 거치는 자리(조각 발사·위임 처분)의 거절 꼬리

# 닫는 전이(규칙 너)가 `UPDATE issue SET` 에 붙이는 조각 — 세 칸을 비우되 그냥 보관(`wait_since` 가 빈 행)의 날짜는 남긴다.
# 로컬 닫기(`tracker.update`)와 팀 서버에서 받은 닫기(`teamapply.apply_issue_row`)가 같은 글을 쓴다.
CLOSE_CLEAR_SQL = ("archived_until=CASE WHEN wait_since<>'' THEN NULL ELSE archived_until END,"
                   " wait_since='', wait_note=''")


def _get(row, key):
    """dict 도 `sqlite3.Row` 도 읽는다 — 없는 칸은 빈 글(발사 자리마다 행의 꼴이 다르다)."""
    if not row:
        return ""
    try:
        return row[key] or ""
    except (KeyError, IndexError):
        return ""


def on(row):
    """다시 챙길 날이 걸려 있나 — `wait_since` 가 차 있다."""
    return bool(_get(row, "wait_since"))


def held(row, today):
    """자동 발사가 잡혀 있나(규칙 가) — 보관이 앞날이거나, 다시 챙길 날이 걸려 있으면 날짜가 지나도 잡혀 있다."""
    at = _get(row, "archived_until")
    return bool(at and at > today) or on(row)


def held_why(row, today):
    """잡혀 있는 까닭 한 줄. 안 잡혀 있으면 빈 글."""
    at = _get(row, "archived_until")
    if on(row):
        return f"다시 챙길 날 {day(at)}이 걸려 있다" if at else "다시 챙길 날이 걸려 있다"
    if at and at > today:
        return f"{at[5:]} 까지 보관 중이다"
    return ""


def _days(a, b):
    """b − a 의 날 수."""
    return (_dt.date.fromisoformat(b) - _dt.date.fromisoformat(a)).days


def due(row, today):
    """챙길 차례인가 — 다시 챙길 날이 걸려 있고 그날이 오늘이거나 지났고 닫히지 않았으면 판정 dict, 아니면 None.

    `late` = 오늘 − 다시 챙길 날, `days` = 오늘 − 기다린 첫날(빼기)."""
    row = row or {}
    if not on(row) or row.get("state") == "done":
        return None
    at = row.get("archived_until") or ""
    if not at or at > today:
        return None
    since = row["wait_since"]
    return {"at": at, "since": since, "note": row.get("wait_note") or "",
            "late": _days(at, today), "days": _days(since, today)}


def late_word(rc):
    """`"오늘"` 또는 `"8일 지남"`."""
    return "오늘" if not rc["late"] else f"{rc['late']}일 지남"


def clean_note(text):
    """기다리는 것 — 한 줄로 펴고 앞뒤 빈칸을 떼고 60자에서 자른다."""
    return _BREAK.sub(" ", text or "").strip()[:NOTE_MAX].strip()


def refusal(row, who):
    """문을 안 거치는 자리의 거절 글 — 「조각 #12 은 다시 챙길 날 12-16(수)이 걸려 있다 — 사람이 띄운다」. `who` 는 「조각 #12」 꼴."""
    at = _get(row, "archived_until")
    return f"{who} 은 다시 챙길 날 {day(at)}이 걸려 있다 — {HAND}" if at else f"{who} 은 다시 챙길 날이 걸려 있다 — {HAND}"


def answer_note(issue_row, live):
    """결정에 답하는 자리의 안내 줄(규칙 다) — 산 세션이 있거나 날짜가 안 걸렸으면 빈 글."""
    if live or not on(issue_row):
        return ""
    at = _get(issue_row, "archived_until")
    return ANSWER_NOTE_FMT.format(day=day(at)) if at else ""


# ── 차례별 목록의 「챙길 차례」(작업 4, 판단 7~10·19·21, 4.1 규칙 마) ─────────────────────────────

WORKING = "세션 일하는 중"


def _waited(rc):
    """`"제품 담당 확인 · 50일째"` 또는 글이 없으면 `"기다린 지 14일"`."""
    return f"{rc['note']} · {rc['days']}일째" if rc["note"] else f"기다린 지 {rc['days']}일"


def row_text(rc, *, working=False):
    """까닭이 챙길 차례뿐인 행의 글 — `챙길 차례 8일 지남 · 제품 담당 확인 · 50일째`, 글이 없으면 `챙길 차례 오늘 · 기다린 지 14일`.
    세션이 일하는 중이면 끝에 ` · 세션 일하는 중`."""
    out = f"챙길 차례 {late_word(rc)} · {_waited(rc)}"
    return f"{out} · {WORKING}" if working else out


def tail_suffix(rc):
    """다른 「내 차례」 까닭 뒤에 붙는 글(판단 19) — `챙길 차례 오늘 · 배포 일정 회신`(글이 없으면 `… · 기다린 지 14일`)."""
    return f"챙길 차례 {late_word(rc)} · " + (rc["note"] or f"기다린 지 {rc['days']}일")


def order_key(rc, iid):
    """챙길 차례끼리의 차례(판단 9) — 챙길 날이 이른 것, 같은 날은 기다린 첫날이 이른 것, 그다음 번호."""
    return (rc["at"], rc["since"], iid)


def layout(rows, *, filtering):
    """챙길 차례뿐인 행 → (펴는 지난 것, 접는 지난 것, 오늘 것)(판단 10). 지난 것은 위에서 `OPEN_PAST` 개를 펴고 나머지를 접는다 —
    접을 것이 하나뿐이면(지난 것이 `OPEN_PAST + 1` 개 이하) 다 편다. 오늘 것은 접지 않는다. 거르는 중이면 접지 않는다."""
    rows = sorted(rows, key=lambda r: order_key(r["rc"], r["iid"]))
    past = [r for r in rows if r["rc"]["late"] > 0]
    today = [r for r in rows if r["rc"]["late"] <= 0]
    if filtering or len(past) <= OPEN_PAST + 1:
        return past, [], today
    return past[:OPEN_PAST], past[OPEN_PAST:], today


def fold_label(folded):
    """접힌 줄의 이름 — `챙길 차례 2건 더 · 가장 오래된 것 2일 지남`(가장 오래된 것은 접힌 것의 첫 행)."""
    return f"챙길 차례 {len(folded)}건 더 · 가장 오래된 것 {late_word(folded[0]['rc'])}"


# ── 입구의 글(작업 6, 4.2 「판과 시트의 사실 셋」·「보관함의 행」·「대화 점 셋 메뉴」·「정보 면 줄」) ──────────────────────────────

def _left_word(at, today):
    """다시 챙길 날 뒤 글 — 지났으면 `8일 지남`, 당일 `오늘`, 아직이면 `7일 남음`."""
    d = _days(at, today)
    return f"{d}일 지남" if d > 0 else "오늘" if d == 0 else f"{-d}일 남음"


def facts(row, today):
    """판·시트의 사실 셋 — `[("기다리는 것", 글), ("기다린 지", "50일 · 10-20(화)부터"), ("다시 챙길 날", "12-01(화) · 8일 지남")]`.
    글이 없으면 첫 줄이 없다. 다시 챙길 날이 안 걸렸으면 빈 목록."""
    at, since, note = _get(row, "archived_until"), _get(row, "wait_since"), _get(row, "wait_note")
    if not since or not at:
        return []
    out = [("기다리는 것", note)] if note else []
    return out + [("기다린 지", f"{_days(since, today)}일 · {day(since)}부터"), ("다시 챙길 날", f"{day(at)} · {_left_word(at, today)}")]


def park_tail(row, today):
    """보관함 행의 날짜 글(상태 낱말 없이) — 다시 챙길 날 `12-14(월) 내 차례로 · 2주 동안 연락 없으면 끝 · 14일째`(글이 없으면 가운데
    없음), 그냥 보관 `12-15(화) 대기로`. 날짜가 없으면 빈 글."""
    at = _get(row, "archived_until")
    if not at:
        return ""
    if not on(row):
        return f"{day(at)} 대기로"
    note = _get(row, "wait_note")
    return f"{day(at)} 내 차례로" + (f" · {note}" if note else "") + f" · {_days(row['wait_since'], today)}일째"


def park_text(row, today):
    """상태별 보관함 행 — 다시 챙길 날은 `park_tail` 그대로, 그냥 보관은 뒤에 ` · 보관`."""
    tail = park_tail(row, today)
    return tail if not tail or on(row) else f"{tail} · 보관"


def menu_word(row, today):
    """대화 ⋮ 메뉴 줄 — 없음 `다시 챙길 날`, 미룸 `12-16(수)에 다시 챙긴다`, 돌아옴 `챙길 차례 8일 지남`, 닫힘 `""`."""
    if _get(row, "state") == "done":
        return ""
    rc = due(row, today)
    if rc:
        return f"챙길 차례 {late_word(rc)}"
    return f"{day(row['archived_until'])}에 다시 챙긴다" if on(row) and _get(row, "archived_until") else "다시 챙길 날"


# 첫날이 오늘인 이슈의 「기다린 지」 자리 — 창의 첫날 줄과 같은 말(4.2 「첫날」). recheck_view.SINCE_TODAY 가 이 값을 쓴다
SINCE_TODAY = "기다린 날은 오늘부터 센다"


def face_lines(row, today):
    """정보 면 줄 둘 — 돌아옴 `("챙길 차례 8일 지남 — 제품 담당 확인", "기다린 지 50일 · 10-20(화)부터 · 다시 챙길 날 12-01(화)")`,
    미룸 `("12-16(수)에 다시 챙긴다 — …", "… · 그때까지 보관함에")`. 글이 없으면 ` — …` 이 없다. 첫날이 오늘이면
    둘째 줄 앞이 `기다린 날은 오늘부터 센다`다. 걸리지 않았거나 닫혔으면 None."""
    if _get(row, "state") == "done" or not on(row) or not _get(row, "archived_until"):
        return None
    at, since, note = row["archived_until"], row["wait_since"], _get(row, "wait_note")
    rc = due(row, today)
    word = f"챙길 차례 {late_word(rc)}" if rc else f"{day(at)}에 다시 챙긴다"
    waited = SINCE_TODAY if not since or since >= today else f"기다린 지 {_days(since, today)}일 · {day(since)}부터"
    second = f"{waited} · 다시 챙길 날 {day(at)}" + ("" if rc else " · 그때까지 보관함에")
    return (word + (f" — {note}" if note else ""), second)


# ── 08:30 폰 알림(작업 7, 4.1 규칙 타·파, 4.2 「폰 알림 한 건」·「폰 알림 여럿」) ──────────────────────────────

SENT_KEY = "remind.recheck_last"   # 설정 칸 — 마지막으로 폰 알림을 보낸(또는 보낼 것이 없던) 날 `YYYY-MM-DD`
NOTICE_NAMES = 3                   # 여럿일 때 본문에 싣는 이름 수
NOTICE_TITLE_MAX = 24              # 여럿일 때 본문의 이슈 제목 글자 수(맨 위 카드 `wpcard.ISSUE_TITLE_MAX` 와 같은 값)


def _cut(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


def notice(rows, today):
    """챙길 차례 이슈들 → 폰 알림 한 장 `{"title", "body", "path", "issue_id", "refs"}`, 담을 것이 없으면 None.

    한 건: 제목 `#90102 챙길 차례 · 고객사 나 — 새 버전 전달`, 본문 `2주 동안 연락 없으면 끝 · 14일째`(글이 없으면 `기다린 지 14일`),
    누르면 그 이슈의 정보 면. 여럿: 제목 `오늘 챙길 이슈 2건`(지난 날 것이 섞이면 `챙길 이슈 3건`), 본문은 목록 차례로 이름 셋까지
    (`#N 제목`, 제목은 24자에서 자름), 넷부터 끝에 ` / 그 밖 n건`, 누르면 이슈 목록의 「내 차례」.
    `refs` 는 거두기(`retract.resolved`)의 근거 — 담은 이슈마다 그때의 다시 챙길 날."""
    got = []
    for r in rows:
        rc = due(r, today)
        if rc:
            got.append((order_key(rc, int(r["id"])), int(r["id"]), r.get("title") or "", rc))
    if not got:
        return None
    got.sort(key=lambda g: g[0])
    refs = {"recheck": {str(iid): rc["at"] for _k, iid, _t, rc in got}}
    if len(got) == 1:
        _k, iid, title, rc = got[0]
        return {"title": f"#{iid} 챙길 차례 · {title}", "body": _waited(rc), "path": f"/issues/{iid}#info",
                "issue_id": iid, "refs": refs}
    head = "오늘 챙길 이슈" if all(rc["late"] == 0 for *_x, rc in got) else "챙길 이슈"
    names = [f"#{iid} {_cut(title, NOTICE_TITLE_MAX)}" for _k, iid, title, _rc in got[:NOTICE_NAMES]]
    if len(got) > NOTICE_NAMES:
        names.append(f"그 밖 {len(got) - NOTICE_NAMES}건")
    return {"title": f"{head} {len(got)}건", "body": " / ".join(names), "path": "/issues#wf-g-me",
            "issue_id": None, "refs": refs}
