"""이 창에 무엇이 있나 — **구글을 모른다**(이슈 #148, 단계 2).

미러(`cal_event`)와 이슈만 읽는다. 화면이 이 모듈만 부르므로 렌더는 늘 로컬
SQLite 속도다 — 구글 동기 왕복은 `/`·`/assist` 에서 6.8~10.3초였다(`cache.py`
실측). 어디서 왔는지는 `src` 한 필드로 표시하고, 소비자는 그리기만 한다.
"""
import re
import urllib.parse

import defaults
import tracker


def _not_zero(raw):
    # '명시 "0" 이어야 꺼짐'(calsync.overlay_on) — 값이 없는 사람과 끈 사람을 가르는 판정.
    return raw != "0"


# 달력 설정(이슈 #240 C — 옛 `defaults.SPECS` 의 줄을 그대로 옮겼다). 판정의 주인은 그대로다 —
# `cal.overlay_personal` 은 `calsync.overlay_on`. 읽는 자리(이 모듈·`calsync`)가 `defaults.resolve_spec` 으로 읽으려고
# 정의를 여기 둔다(`plugin.py` 가 이름만 건다). 옛 「달력 기본 뷰」(`cal.view`)는 판 3 에서 걷혔다 — 첫 보기 기억은
# 간트까지 넷 중 하나라 플러그인 설정(월·주·일)에 못 두고 코어 열쇠 `plan.view` 가 맡는다(옛 값은 읽기만 한다).
CAL_OVERLAY = defaults.Spec(
    "cal.overlay_personal", "cal", "개인 캘린더 겹쳐보기",
    "동기화가 개인 캘린더를 미러할지. 달력 화면의 소스 알약(그리는 것)과는 "
    "다른 스위치다",
    "bool", (), "1", _not_zero)
CAL_WORK_ID = defaults.Spec(
    "cal.work_id", "cal", "업무 캘린더 id",
    "동기화가 push 할 구글 캘린더 id(…@group.calendar.google.com). 비우면 "
    "push 가 서고 로컬 일정만 남는다",
    "text", (), "", re.compile(r"^[A-Za-z0-9._%+@-]*$"))
# 일정 임박 알림의 때 — 읽는 자리는 `cal_soon`(5분 일)이다.
CAL_LEAD = defaults.Spec(
    "cal.lead_min", "cal", "일정 알림",
    "시작 몇 분 전에 「곧 시작」을 알릴지. 5분마다 보므로 실제로는 이보다 5분까지 늦다",
    "int", tuple((n, f"{n}분") for n in (5, 10, 15, 30)), 15, range(5, 61))


def work_id(conn):
    """업무 캘린더 id — 비면 `""`. 값의 차례(팀 기본값·잠금)는 `defaults` 가 정한다."""
    return defaults.resolve_spec(conn, CAL_WORK_ID).raw


def issue_href(num, back="/plan"):
    """달력 블록의 이슈 링크 — 상세가 돌아올 `back`(지금 보기의 `/plan?view=…&off=…&src=…`)을 질의 값으로 인코딩해
    싣는다(판 3 최종 리뷰 Important 1c). 맨값이면 `back` 안의 `&off=` 가 상세 주소의 최상위 질의로 쪼개진다
    (`issues.detail_loc` 과 같은 이유)."""
    return f"/issues/{num}?back={urllib.parse.quote(back, safe='/')}"

# **`done` 은 캘린더가 아니라 완료 표시를 켜고 끄는 네 번째 토글이다**(spec
# §완료 고정 규칙, 독립 리뷰 I4) — `work`/`personal`/`issue` 는 "이 캘린더를
# 그리나"를 정하지만, `done` 은 "이미 그리기로 한 이슈 중 완료된 것도 그
# 날 칸에 남기나"를 정한다. `cal_source.events_in` 은 이 값을 안 본다(그
# 함수의 `src` 는 work/personal 만 나오므로 멤버십 확인에 영향이 없다) —
# 소비하는 자리는 `calendar_page.render_view` 하나(완료 마크 필터링)다.
# **기본은 켜짐**(§완료 고정 — "완료가 그 날에 남는 것이 이 판의 감각").
SOURCES = ("work", "personal", "issue", "done")


def _src_of(cal_id, work_id):
    """전용 캘린더면 `work`, 아니면 `personal`.

    **`owned` 로 가르지 않는다** — `owned` 는 '우리가 만들었나'(구글 쪽 표식)
    이고 `src` 는 '어느 캘린더인가'다. 전용 캘린더에도 사람이 폰에서 직접 만든
    일정이 설 수 있고, 그건 `work` 이면서 `owned=0` 이다."""
    return "work" if cal_id and cal_id == work_id else "personal"


def _key(ts):
    """비교용 정규화 — 종일(`YYYY-MM-DD`)을 그 날 자정으로 편다.

    **왜 필요한가**: 순수 문자열 비교는 창 시작 경계에서 샌다.
    `'2026-08-24T00:00:00+09:00' > '2026-08-24'` 가 **참**이라(뒤에 글자가 더
    붙었으므로), 자정에 *끝나는* 전날 일정이 오늘 창에 들어온다 — 하루 종일
    비어 있어야 할 칸 맨 위에 유령 블록이 선다(2026-08-24 계획 검증 실측)."""
    s = (ts or "").strip()
    return s[:16] if len(s) > 10 else s + "T00:00"


def events_in(conn, start_iso, end_iso, sources=SOURCES):
    """창 `[start, end)` 에 걸치는 일정. **삭제 표시된 행은 안 낸다.**

    **SQL 은 상위집합이고 경계는 파이썬이 자른다.** SQL 쪽 `start_at < ?` 는
    그 자체로 정확하다(창 마지막 날 이후로 시작하는 값은 전부 크다) — 그래서
    인덱스 `cal_event_win` 을 그대로 탄다. 새는 쪽은 `end_at > ?` 하나뿐이고
    **초과 포함**이라 안전하므로, 정확한 판정만 `_key` 로 한 번 더 한다.
    비교를 통째로 파이썬으로 옮기면 창 밖 수천 행을 매 렌더마다 읽는다."""
    work = work_id(conn)
    rows = conn.execute(
        "SELECT * FROM cal_event WHERE deleted=0 AND start_at < ? "
        "AND end_at > ? ORDER BY start_at, id",
        (end_iso, start_iso)).fetchall()
    floor = _key(start_iso)
    out = []
    for r in rows:
        if _key(r["end_at"]) <= floor:
            continue                        # 창 시작 자정에 끝나는 전날 일정
        src = _src_of(r["cal_id"], work)
        if src not in sources:
            continue
        out.append({
            "src": src, "id": r["id"], "title": r["title"],
            "start_at": r["start_at"], "end_at": r["end_at"],
            "allday": int(r["allday"]), "location": r["location"],
            "body": r["body"], "category": r["category"],
            "issue_id": r["issue_id"], "owned": int(r["owned"]),
            "url": f'/calendar/event/{r["id"]}',
        })
    return out


def _anchor(r):
    """이 이슈가 달력에서 서는 날. **`today_on` 이 이긴다** — '언제 할 것인가'가
    달력의 정본이고, 그래서 같은 항목이 두 칸에 서지 않는다(spec §끌어다 놓기)."""
    return (r.get("today_on") or "").strip() or (r.get("due") or "").strip()


def _days_between(a, b):
    """b - a (일). ISO 날짜 문자열만 받는다. 파싱 실패는 0 — 배지가 안 뜰 뿐
    항목은 선다(값 하나가 화면을 접지 않는다)."""
    import datetime
    try:
        return (datetime.date.fromisoformat(b)
                - datetime.date.fromisoformat(a)).days
    except (ValueError, TypeError):
        return 0


def issue_marks(rows, today_iso, start_iso, end_iso, back="/plan"):
    """이슈 → 칸별 항목. spec §날짜 셋(사용자 승인 2026-08-24)이 정본이다.

    **`due` 를 절대 안 고친다.** 따라오는 것은 *표시*이지 데이터가 아니다 —
    실제로 밀어 버리면 "원래 언제까지였나"가 매번 지워져 지연 이력이 통째로
    증발하고, 3주 늦은 일과 오늘 잡힌 일이 화면에서 구분되지 않는다. 이 함수는
    입력 행을 **읽기만** 한다(테스트가 그 사실을 잰다).

    `rows` 는 창에 걸친 이슈만이 아니다 — 기한이 지난 미완료는 창 밖에 있어도
    오늘 칸에 서야 하므로 호출자가 함께 넘긴다.

    **완료를 배제하지 않는다** — 현행 `calendar_page.py:119` 의
    `if r["state"] == "done": continue` 를 뒤집는 자리다. 끄는 것은 소스 토글의
    몫이고 기본은 켜짐이다(완료가 그 날에 남는 것이 이 판의 감각 자체다).

    `back` 은 이슈 링크가 돌아올 지금 보기다(`issue_href`)."""
    out = []
    for r in rows:
        num = r["id"]
        state = r.get("state") or "open"
        due = (r.get("due") or "").strip()
        today_on = (r.get("today_on") or "").strip()
        base = {"num": num, "title": r.get("title") or "",
                "due": due, "today_on": today_on, "state": state,
                "overdue": 0,
                "url": f"/issues/{num}/date",
                "href": issue_href(num, back),
                "field": "due"}
        if state == "done":
            done_at = (r.get("done_at") or "").strip()
            # `done_at` 이 없으면 설 자리가 없다. 오늘로 끌고 오면 '완료가
            # 롤오버된다' 는 정반대 규칙이 된다.
            if not done_at:
                continue
            # `done_at` 은 타임스탐프(`tracker._now()` 형식 "YYYY-MM-DDTHH:MM:SS")로
            # 저장되지만, 달력 격자는 날짜(`YYYY-MM-DD`)로 키를 잡는다.
            # 생 값을 쓰면 어느 셀도 매칭할 수 없으므로 날짜 부분만 뽑는다.
            done_date = done_at[:10]
            if not (start_iso <= done_date < end_iso):
                continue
            out.append(dict(base, date=done_date, kind="done"))
            continue
        anchor = today_on or due
        if not anchor:
            continue                       # 따라올 날짜가 없다 — 트레이 몫
        if anchor < today_iso:
            # 롤오버 — **오늘 칸에만** 선다. 경과일은 기한 기준이다(처리
            # 예정일 기준으로 세면 미루기가 지연을 지운다).
            out.append(dict(base, date=today_iso, kind="roll",
                            overdue=_days_between(due or anchor, today_iso)))
            continue
        if not (start_iso <= anchor < end_iso):
            continue
        out.append(dict(base, date=anchor, kind="due"))
    prio_idx = tracker._PRIO_IDX
    by_num = {r["id"]: r for r in rows}

    def key(m):
        r = by_num[m["num"]]
        # 사용자 결정: *"내가 바로 작업할 목록의 우선순위를 위로 올려둘테니
        # 그대로 따라오면 돼"* — 그래서 접지 않고 전부 보이며, 순서가 곧 판단이다.
        return (0 if r.get("pinned") else 1,
                prio_idx.get(r.get("prio") or "normal", 1),
                r.get("rank") if r.get("rank") is not None else 1 << 30,
                m["due"] or "9999-12-31", m["num"])
    return sorted(out, key=key)
