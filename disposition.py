"""판 밖 위임 처분(이슈 #1963) — 세션이 판 밖 발견을 묻지 않고 서버 정책 아래에서 처분하는 길.

처분은 셋이다(`KINDS`). 「이어서」는 발견처 판에서 이어서 고치고, 「등록만」은 띄우지 않을 새 이슈를 만들고,
「기록만」은 이슈 없이 발견처에 기록만 남긴다. 셋 다 하루 한 번 저녁 알림 「세션이 정한 것」에 실린다.

꼴은 이슈 정리자 `steward.act` 와 같다 — 검사(`check`) → 출처 `dispose` 심기 → 효과 → 요청의 출처로 되돌림
(`_request_src`·`_restore_src`). 거절은 아무것도 바꾸지 않고 발견처에 `[위임 거절]` 줄 하나만 남긴다(`refuse`,
그 줄의 출처는 요청 그대로다). HTTP 로는 `cli`·`web` 출처만 생겨(`console.Handler._req_src`) `dispose` 출처
줄은 위조되지 않는다 — 하루 상한(`count_today`)이 그 출처의 효과 줄만 세는 근거다.

**정책은 여기 서버 코드가 강제한다.** 지시문·스킬 문장은 설명일 뿐이다.

`issues`·`coord` 는 함수 안에서만 import 한다 — `issues`·`steward`·`batch` 가 이 모듈을 import 한다
(`pan_ledger` 와 같은 이유, 순환 금지)."""
import contextlib
import datetime
import fcntl
import json
import random
import re
import sqlite3
import sys

import config
import defaults
import driver
import notify
import recheck
import repo_state
import repos
import requirement
import secretary_ledger
import tracker

# 처분 셋 — 효과 줄·요약·표본 대조가 이 글자로 센다. 이슈 조정자의 「자가 승인」(판 3)은 효과 줄에만 쓴다.
KINDS = ("이어서", "등록만", "기록만")
# 「등록만」으로 만든 이슈의 표식 — `tracker.NO_LAUNCH_TAG` 와 함께 박는다. 알린 다음 날 아침에 풀린다(설계 6.3).
HOLD_TAG = tracker.DISPOSE_HOLD_TAG   # "위임대기" — 글자는 tracker 에 하나(`triage_chip` 이 본다, 순환 금지)
# 줄머리. 효과 줄(`HEAD`)은 발견처(판 3 은 조정 이슈)에만 쓰고 상한·요약이 그것만 센다. 새 이슈 쪽 줄은
# `ORIGIN_HEAD` 라 안 센다. 거절 줄은 출처가 요청의 것(`cli`)이라 상한에 안 든다.
HEAD = "[위임 처분]"
ORIGIN_HEAD = "[위임 등록]"
REJECT_HEAD = "[위임 거절]"
# 되돌림 줄 — 「위임대기」 판을 사람(web)이 손으로 띄우거나 띄울 날짜를 잡으면 남는다(`release_by_hand`).
# 저녁 알림이 「사람이 되돌린 위임 이슈」로 센다. 그 이슈 자신에 쓰므로 효과 줄(`HEAD`) 상한에 안 든다.
REVERT_HEAD = "[위임 되돌림]"
REVERT_LINE = f"{REVERT_HEAD} 보류 중에 사람이 손으로 띄웠다"
# 보고·풀림 줄(Task 4) — 저녁 알림을 **보낸** 실행만 보류 중인 위임 이슈에 보고 줄을 찍고, 보고 줄의 날짜가 오늘보다 앞선
# 이슈만 아침 작업(`run_release`)이 두 표식을 떼며 풀림 줄을 남긴다(설계 6.3, 이슈 #20794). 둘 다 그 이슈 자신에 쓴다.
REPORT_HEAD = "[위임 보고]"
RELEASE_HEAD = "[위임 풀림]"
RELEASE_LINE = f"{RELEASE_HEAD} 저녁에 보고하고 하루가 지나 보통 재고로 돌린다"
# 출처 종류(`tracker.SRC_KINDS`) — 검사를 통과한 뒤에만 심는다.
SRC_KIND = "dispose"
# 저녁 알림·아침 풀기·표본 대조 잡이 심는 출처 — 보고·풀림 줄은 이 출처일 때만 믿는다(같은 글자를 `issue-log` 로 남기면 `cli` 다).
# 되돌림 줄은 사람 손(`web`)일 때만 센다(`release_by_hand` 가 `by_hand()` 일 때만 쓴다).
BATCH_SRC = "batch"
# 거절 사유 키 — `check` 가 돌려주는 키(판 3 이 「계획 승인」을 더한다). 요약이 거절 줄을 이 글자로 가른다.
REFUSE_KEYS = ("꺼짐", "발견처", "신원", "상한", "위험", "크기", "머지 큐", "같은 일", "계획 승인", "팀", "정한 것")
# 세션 자체 결정(`decisions.record_self_decision`)의 제목 머리 — 닫기 게이트(`tracker.unregistered_register_answers`)가
# 이 머리를 `REGISTER_ASK_RE` 로 알아보고, 고른 보기가 「등록만」·「이 판에서 이어서」면 처리 줄을 요구한다(「기록만」은
# 요구하지 않는다). 보기 머리 셋은 고르지 않은 보기(보기 2·3)로도 그대로 쓴다.
SELF_TITLE = "[판 밖 등록]"
CHOICE_HEADS = {"이어서": "이 판에서 이어서 고친다", "등록만": "등록만", "기록만": "기록만 남긴다"}

# 위험 태그(소문자 비교) — 10-01 이후 실측 태그(설계 6.2 검사 5). 목록 변경은 코드 리뷰를 거친다.
RISK_TAGS = frozenset({"delivery", "납품", "security", "보안", "db", "deploy", "배포", "release",
                       "site-ledger"})
# 위험 낱말 — 발견의 제목·본문·근거에 하나라도 있으면 묻는다(「의심되면 묻기」). 11-01 이후 판 밖 등록 물음
# 169건에 대면 85건(50%)이 걸린다. 결정 1963.1-3 이 이 넓이를 골랐으니 줄이지 않고, 저녁 알림의 거절
# 사유별 수로 지켜본다. `DB` 는 앞뒤가 영문자가 아닐 때만(「DBus」·「IDB」는 아니다).
RISK_WORDS_RE = re.compile(
    r"삭제|운영|납품|공용|고객|(?<![A-Za-z])DB(?![A-Za-z])|스키마|마이그레이션|배포|릴리스|보안|인증|비밀|토큰"
    r"|password|secret|credential|production|drop table",
    re.IGNORECASE)


def is_held(row):
    """이 이슈가 「위임대기」가 풀리기를 기다리는 판(태그 `HOLD_TAG`)인가."""
    tags = (row["tags"] if not isinstance(row, dict) else row.get("tags")) or ""
    return HOLD_TAG in tracker.norm_tags(tags).split(",")


def by_hand():
    """지금 요청이 사람 손인가 — 출처가 `web` 이고 세션 호출(`bin/console post` 등)이 아니다(설계 6.3)."""
    return tracker.by_hand_now()


def session_hand():
    """지금 요청이 세션 손인가 — 출처가 `cli`(`issue-*`)이거나 세션 호출(`bin/console post`)이다. 배치 tick·결정 답
    재개는 세션 손이 아니다(그 방아쇠는 이미 사람 손에서 지나갔다). 「위임대기」 판을 띄우거나 풀려는 세션 손을
    거절하는 자리(`issues._held_session_refusal`·`handle_handoff_api`)가 이 잣대 하나를 쓴다."""
    import auth
    return tracker.src_kind_now() == "cli" or auth.session_caller()


def from_session():
    """지금 요청이 클로드 세션에서 왔나 — 세션 호출(`bin/console post`)이거나 출처에 세션 칸이 찼다(`issue-*`). `session_hand`
    와 달리 사람 터미널이 친 `issue-*` 는 세션이 아니다(세션 칸이 비었다). 사람만 세우는 보류를 세션이 거는지 여기로 가른다
    (이슈 #20018)."""
    import auth
    return auth.session_caller() or bool(tracker.src_planted()[2])


def approve_command(iid):
    """사람에게 띄우기 승인을 청하는 명령과 그 뒤에 되는 일 — 거절 글 둘이 같이 쓴다."""
    return (f'{config.CLI_BIN}/issue-ask <이 세션의 이슈 번호> --approve launch --issues {iid} --goal "<이 이슈가 하려는 것>" '
            f'--bg "<왜 위임대기가 풀리기를 안 기다리고 지금 띄우나>" — 사람이 관제소 화면에서 「승인한다」를 고르면 {config.CLI_BIN}/issue-launch {iid} 가 한 번 된다.')


def session_refusal(iid):
    """세션 손 거절 글 — 이슈 화면 409·CLI 평문 409 가 같은 글을 쓴다. 사람 승인을 받는 명령을 함께 알려 준다(이슈 #20693)."""
    return (f"#{iid} 은 위임 처분으로 등록돼 저녁에 알린 다음 날 아침 풀린다 — 세션은 사람 승인 없이 띄우지 않는다. "
            "아무것도 바꾸지 않았다(이슈 #1963). 그 전에 띄워야 하면 결정 카드로 승인을 청한다(번호는 쉼표로 여럿): "
            f'{approve_command(iid)} '
            f'이미 보통 카드로 물어 사람이 띄우라고 답했으면 {config.CLI_BIN}/issue-launch {iid} --decision <이슈>.<순번> '
            '(사람이 글로 답했으면 --reading "<읽은 뜻>" 도).')


SESSION_REFUSAL_HINT = "사람이 이슈 화면에서 띄우면 풀린다"


def release_by_hand(conn, iid, *, commit=True):
    """띄우는 길이 부른다 — `HOLD_TAG` 를 떼고, 뗐고 사람 손이면 `REVERT_LINE` 을 그 이슈에 남긴다. 뗐으면 True.

    떼기는 조건부 UPDATE(`tracker.claim_issue_tag`)라 날짜 잡기(`resvact`)와 뒤이은 발사(`issues._mark_doing`)가
    둘 다 불러도 줄은 하나다. 사람 손이 아닌 발사(배치 tick·결정 답 재개)는 표식만 떼고 되돌림으로 세지 않는다
    — 그 발사의 방아쇠(판정·답)는 이미 사람 손에서 지나갔다. 날짜를 잡은 것도 띄우기로 친다(`resvact`, `commit=False`).

    세션 손이면 사람의 띄우기 승인(이슈 #20693)이나 결정 답(이슈 #20724)으로 온 발사라 어느 결정으로 풀렸는지 한 줄을 남긴다. 승인은 누가 띄웠든, 표식이 이미
    풀렸어도 여기서 지운다 — 남으면 다시 막힌 이슈를 옛 승인으로 띄운다. 「위임발사」(풀릴 때 띄운다)도 표식이 풀렸든 아니든 뗀다 —
    풀렸지만 못 뜬 이슈를 사람이 띄웠는데 남으면 다음 날 아침에 또 띄운다."""
    import launchmode  # 함수 안 — launchmode 가 이 모듈을 부른다
    line = launchmode.spend_launch(conn, iid, commit=commit)
    tracker.claim_issue_tag(conn, iid, tracker.DISPOSE_LAUNCH_TAG, commit=commit)
    if not tracker.claim_issue_tag(conn, iid, HOLD_TAG, commit=commit):
        return False
    if by_hand():
        tracker.add_log(conn, iid, REVERT_LINE, commit=commit)
    elif line is not None and session_hand():
        tracker.add_log(conn, iid, line, commit=commit)
    return True


def _day(now=None):
    """`tracker._now()` 꼴 시각(또는 None) → 그날 `YYYY-MM-DD`."""
    return now.replace(" ", "T")[:10] if now else tracker.today_str()


def count_today(conn, origin=None, day=None):
    """그날 위임 처분 효과 줄 수 — 출처가 `dispose` 이고 `HEAD` 로 시작하는 줄만 센다(`steward.actions_today` 꼴).

    같은 줄머리를 `issue-log` 로 흉내 내도 출처가 `cli` 라 안 센다. `origin` 이 None 이면 관제소 전체다."""
    day = day or tracker.today_str()
    sql = ("SELECT COUNT(*) FROM issue_log WHERE src_kind=? AND substr(at,1,10)=? AND text LIKE ?")
    params = [SRC_KIND, day, HEAD + "%"]
    if origin is not None:
        sql += " AND issue_id=?"
        params.append(origin)
    return conn.execute(sql, params).fetchone()[0]


def _tags(row):
    return {t.strip().lower() for t in (row.get("tags") or "").split(",") if t.strip()}


def _check_origin(conn, origin, day):
    row = tracker.get(conn, origin) if origin is not None else None
    if row is None:
        return None, f"발견처 이슈 #{origin} 이 없다"
    if row.get("state") == "done":
        return row, f"발견처 #{origin} 은 닫혔다"
    if recheck.on(row):                     # 다시 챙길 날은 날짜가 지나도 잡혀 있다(이슈 #20147 규칙 가)
        return row, recheck.refusal(row, f"발견처 #{origin}")
    if (row.get("archived_until") or "") > day:
        return row, f"발견처 #{origin} 은 {row['archived_until']} 까지 보관 중이다"
    import coord
    parent = coord.parent_coord(conn, origin, row)
    if parent:
        return row, f"발견처 #{origin} 은 조정 이슈 #{parent} 의 하위 이슈다 — 발견은 이슈 조정자에게 넘긴다"
    return row, None


def _check_caller(conn, origin, sid, agents):
    """호출 세션이 발견처에 발사·승계로 묶여 있고 지금 살아 있나(설계 6.2 검사 2). 아니면 사유."""
    import issues
    if not sid:
        return "호출 세션을 모른다(세션 id 머리 없음)"
    if origin not in requirement._bound_issues(conn, sid):
        return f"세션 {sid} 는 #{origin} 에 발사·승계로 묶이지 않았다(손 붙임은 증거가 아니다)"
    mine = {r["bg_id"] for r in conn.execute(
        "SELECT bg_id FROM issue_session WHERE issue_id=? AND (bg_id=? OR substr(claude_sid,1,8)=?)",
        (origin, sid, sid)) if r["bg_id"]}
    live = {bg for bg, _state in issues.live_sessions_of(conn, origin, agents)}
    if not mine & live:
        return f"세션 {sid} 가 지금 #{origin} 에서 돌고 있지 않다"
    return None


def _coord_caller(conn, sid, row):
    """호출 세션이 현재 이슈 조정자(칸의 `bg_id`)이고 발견처가 조정 이슈인가(판 3). 빈 sid 는 칸이 비어도 아니다."""
    import coord
    slot = tracker.coord_slot(conn)
    return bool(sid and slot and slot.get("bg_id") and sid == slot["bg_id"] and coord.is_coord(row))


def _check_cap(conn, origin, day):
    """하루 상한 — 관제소 전체와 발견처(판 3 은 조정 이슈) 하나. 넘었으면 사유, 아니면 None."""
    cap_all, cap_issue = defaults.get(conn, "dispose.daily_cap"), defaults.get(conn, "dispose.issue_cap")
    n_all = count_today(conn, day=day)
    if n_all >= cap_all:
        return f"오늘 관제소 위임 처분이 {n_all}건으로 상한 {cap_all}건에 닿았다"
    n_issue = count_today(conn, origin, day=day)
    if n_issue >= cap_issue:
        return f"오늘 #{origin} 의 위임 처분이 {n_issue}건으로 이슈당 상한 {cap_issue}건에 닿았다"
    return None


def _check_risk(row, origin, text, where="발견처", writing="발견 글"):
    """위험 표지(설계 6.2 검사 5) — 발견처 이슈의 태그와 글(제목·본문·근거)의 위험 낱말. 걸리면 사유. 자가 승인은
    `where="조정 이슈"`·`writing="조각 글"` 로 부른다(그 글은 발견이 아니라 만들 조각의 제목·본문·근거다)."""
    risky = sorted(_tags(row) & RISK_TAGS)
    if risky:
        return f"{where} #{origin} 의 태그 {', '.join(risky)} 는 위험 표지다"
    m = RISK_WORDS_RE.search(text)
    if m:
        return f"{writing}에 위험 낱말 「{m.group(0)}」이 있다"
    return None


def _risk_text(fields):
    """위험 낱말을 찾을 글 — 제목, 본문, 근거."""
    return "\n".join(fields.get(k) or "" for k in ("title", "body", "why"))


def check(conn, kind, origin, fields, sid, *, agents, now=None):
    """위임 처분 요청 하나의 정책 검사 — 통과면 None, 거절이면 `(키, 사유)`. 아무것도 쓰지 않는다.

    순서가 계약이다(앞에서 걸리면 뒤는 안 본다): 꺼짐 → 발견처 → 신원 → 상한 → 위험 → 크기 → 머지 큐 → 같은 일.
    `fields` 키는 `title`·`body`·`why`·`size`·`covered`·`settled`(없는 키는 빈 값). `settled`(묻지 않고 정한 결정의 주소)가 있으면
    상한과 위험 대신 그 결정이 정말 그렇게 정해졌나를 본다(`_settled_ask`, 이슈 #20794) — 등록만 하는 것은 되돌릴 수 있어 위험 낱말이 있어도
    된다. 띄우는 것이면 `_act` 가 위험을 따로 재 띄우기만 뺀다.

    이슈 조정자 갈래(판 3, 신원 앞): 호출 세션이 조정자 칸의 `bg_id` 이고 발견처가 조정 이슈면 신원을 통과한다 —
    조정 이슈의 판 밖 발견 「등록만」·「기록만」. 「이어서」는 조정자에게 신원으로 거절한다(조정자는 코드를 고치지
    않는다 — #841)."""
    fields = fields or {}
    title = (fields.get("title") or "").strip()
    sid = (sid or "").strip()
    day = _day(now)
    if not defaults.get(conn, "dispose.on"):
        return "꺼짐", "위임 처분이 꺼져 있다(/settings 「위임 처분」)"
    row, why = _check_origin(conn, origin, day)
    if why:
        return "발견처", why
    if _coord_caller(conn, sid, row):
        if kind == "이어서":
            return "신원", "이슈 조정자는 이 판에서 이어서 고치지 않는다(이슈 조정자는 코드를 고치지 않는다 — 이슈 #841)"
    else:
        why = _check_caller(conn, origin, sid, agents)
        if why:
            return "신원", why
    settled = fields.get("settled") or ""
    if settled:
        ask, why = _settled_ask(conn, origin, settled)
        if why:
            return "정한 것", why
    else:
        why = _check_cap(conn, origin, day)
        if why:
            return "상한", why
        why = _check_risk(row, origin, _risk_text(fields))
        if why:
            return "위험", why
    if kind == "이어서":
        size = (fields.get("size") or "").strip()
        if size != "S":
            return "크기", f"이 판에서 이어서 고치는 일은 S 크기여야 한다(받은 값 {size or '없음'})"
        states = [s for (s,) in conn.execute("SELECT state FROM merge_request WHERE issue_id=?", (origin,))]
        queued = [s for s in states if s in (*tracker.MERGE_OPEN_STATES, "merged")]
        if queued:
            return "머지 큐", f"발견처 #{origin} 은 이미 머지 큐에 올랐다({queued[0]}) — 등록한 브랜치에는 더 얹지 못한다"
    if kind == "등록만":
        hit = conn.execute("SELECT id FROM issue_task WHERE title=? AND state<>'done' ORDER BY id LIMIT 1",
                           (title,)).fetchone()
        if hit and driver.pins() and hit["id"] not in box_bound(conn, sid):
            # 상자는 남의 이슈를 알 수 없다 — 번호는 거절 줄(발견처 로그, 상자가 읽는다)에도 안 적는다
            return "같은 일", "같은 제목의 열린 이슈가 이미 있다 — 새로 만들지 않는다. 필요하면 결정 카드로 묻는다"
        if hit:
            n = hit["id"]
            tail = f" --for {settled}" if settled and tracker.REGISTER_ASK_RE.search(ask["title"] or "") else ""
            return "같은 일", (f"같은 제목의 열린 이슈 #{n} 이 있다 — `기록만 --covered {n}{tail}` 로 다시 불러라")
    return None


def _settled_ask(conn, origin, addr):
    """`--settled` 가 댄 결정 — `(결정 행, "")` 또는 `(None, 사유)`. 묻지 않고 정한 판 밖 등록·이슈 띄우기이고, 고른 보기가 이슈로 남기거나
    띄우는 것이고, 아직 그 결정으로 만든 이슈가 없고, 사람이 뒤집거나 다시 열지 않았어야 한다."""
    import settle
    iid, seq = map(int, addr.split("."))
    row = tracker.decision_by_addr(conn, iid, seq) if iid == origin else None
    if row is None:
        return None, f"발견처 #{origin} 에 결정 {addr} 이 없다"
    line = conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (row["id"],)).fetchone()
    if (line is None or line["mode"] != "settled" or line["kind"] not in ("outside", "launch")
            or row["state"] != "answered" or row["answered_by"] != "session-decided"):
        return None, f"결정 {addr} 은 묻지 않고 정한 판 밖 등록·이슈 띄우기가 아니다"
    if line["flip_did"]:
        return None, f"결정 {addr} 은 사람이 뒤집었다 — 뒤집은 답을 따른다"
    if line["made_issue"]:
        return None, f"결정 {addr} 로는 이미 #{line['made_issue']} 을 만들었다"
    if settle._want(tracker._answer_label(row)) not in ("register", "launch"):
        return None, f"결정 {addr} 에서 고른 것은 이슈로 남기거나 띄우는 보기가 아니다"
    return row, ""


def refuse(conn, kind, origin, fields, key, reason):
    """거절 — 발견처가 있으면 `[위임 거절]` 줄 하나만 쓰고(출처는 요청의 것), 응답 글을 돌려준다.

    줄 꼴: `[위임 거절] <처분> 「<요지>」 — <키>: <사유>`. 응답 글: `거절(<키>): <사유> — 결정으로 물어라`. 「같은 일」과 「정한 것」은
    `거절(<키>): <사유>` 로 끝난다 — 앞의 사유는 이미 「`기록만 --covered N` 로 다시 불러라」이고(발사문 `issues._DISPOSE_RULE` 도 그
    거절은 묻지 말고 다시 부르라고 한다), 뒤의 것은 이미 정했거나 사람이 답한 물음이라 또 물을 것이 없다."""
    title = ((fields or {}).get("title") or "").strip()
    if origin is not None and tracker.get(conn, origin) is not None:
        tracker.add_log(conn, origin, f"{REJECT_HEAD} {kind} 「{title}」 — {key}: {reason}")
    if key in ("같은 일", "정한 것"):
        return f"거절({key}): {reason}"
    return f"거절({key}): {reason} — 결정으로 물어라"


def _request_src():
    """이 스레드에 심긴 요청의 출처 `(kind, detail, session)` — 안 심겼으면 None(`steward._request_src` 와 같다).

    효과가 `dispose` 를 덮어쓰기 전에 챙겨 둔다. 심긴 값만 읽는다 — 안 심겼을 때 환경으로 유도한 값을 심긴
    출처처럼 되돌리면 안 된다."""
    return tracker._src_now() if tracker.src_kind_now() else None


def _restore_src(prev):
    """심은 `dispose` 를 걷는다 — 요청의 출처로 되돌리고, 없었으면 지운다. 새어 든 `dispose` 는 되살리지 않는다."""
    if prev is None or prev[0] == SRC_KIND:
        tracker.clear_src()
    else:
        tracker.set_src(*prev)


# ── API 구동기의 상자가 여는 새 이슈(이슈 #20643) ───────────────────────
# 상자는 등록만 한다. 만든 이슈에는 만드는 자리에서 「사람이 띄울 판」 표식과 구동기 표식을 함께 달고, `위임대기` 는 안 단다 — 그 표식은
# 아침에 `release` 가 「사람이 띄울 판」까지 떼는 길이라 사람이 안 눌러도 뜰 수 있게 된다. 하루 상한은 위임 처분의 것을 함께 쓴다.

BOX_SAME_TITLE = ("방금 같은 제목의 이슈가 만들어졌다 — 만들지 않았다. 다시 만들지 말고, 필요하면 이 이슈의 로그나 결정 카드로 남긴다")
# 콜론이 없어도 관제소의 동작을 바꾸는 태그 — 상자가 달면 그 이슈가 조정 이슈, 조수, 기술지원 창의 대상이 된다
BOX_RESERVED_TAGS = frozenset({tracker.COORD_TAG, tracker.OUTSIDE_TAG, *tracker.SPAWN_TAGS, secretary_ledger.TAG,
                               secretary_ledger.TEMP_TAG, HOLD_TAG, "위임감사", "묵은정리", "기술지원", "도구잇기",
                               tracker.PROMISE_TAG})      # 사람이 바란 일로 읽힌다(`tracker.asker_of`)


def box_hold_tags(tags):
    """상자가 만드는 이슈의 태그 — 「사람이 띄울 판」과 구동기 표식을 더한다. 만든 뒤에 달면 그 틈에 돈 tick 이 띄울 수 있다."""
    return tracker.norm_tags(f"{tags or ''},{tracker.NO_LAUNCH_TAG},{tracker.DRIVER_TAG_PREFIX}{driver.pins()}")


def box_bound(conn, sid):
    """상자의 세션이 묶인 이슈들 — 발사·승계 행이 앞이고, 없으면 붙은 이슈다."""
    return requirement.bound_issues(conn, sid) or [r["issue_id"] for r in tracker.issues_of_session(conn, sid)]


def box_origin(conn, sid):
    """새 이슈의 발견처와 하루 상한 → `(번호, 거절문)`."""
    bound = box_bound(conn, sid) if sid else []
    if not bound:
        return None, "이 세션이 어느 이슈의 것인지 몰라 새 이슈를 만들지 않았다 — 사람에게 부탁한다"
    why = _check_cap(conn, bound[0], _day())
    return (None, f"{why} — 새 이슈를 만들지 않는다. 결정 카드로 묻는다") if why else (bound[0], "")


def box_tags_why(conn, sid, raw):
    """상자가 적은 태그의 거절문 — 콜론이 붙은 것은 이 세션의 저장소(`repo:<키>`)만 받는다."""
    own = {repos.repo_key_for(conn, i) for i in box_bound(conn, sid)} - {""}
    for t in (p.strip() for p in (raw or "").split(",")):
        if t.startswith(repos.REPO_TAG_PREFIX) and t[len(repos.REPO_TAG_PREFIX):].strip() in own:
            continue
        if ":" in t:
            return f"태그 {t!r} 는 상자에서 못 단다 — 그 태그를 빼고 본문에 적는다"
        if t in BOX_RESERVED_TAGS:
            return f"태그 {t!r} 는 관제소의 동작을 바꿔 상자에서 못 단다 — 그 태그를 빼고 본문에 적는다"
    return ""


def box_team_why(conn, sid, tags):
    """새 이슈가 팀 서버로 올라가는데 이 세션의 이슈가 팀 것이 아니면 거절문 — 상자 안의 글을 팀으로 내보내지 않는다."""
    import teamsync  # 함수 안 — 합류하지 않은 콘솔은 판정만 묻는다
    if any(tracker.teamsync_for_issue(conn, i) is not None for i in box_bound(conn, sid)):
        return ""
    if teamsync.judge(conn, tags, [], None):
        return "그 저장소의 새 이슈는 팀 서버로 올라가 상자에서 만들지 않는다 — 이 이슈의 로그나 결정 카드로 남긴다"
    return ""


def box_record(conn, origin, new, title, sid):
    """상자의 `issue-new` 를 위임 처분 「등록만」으로 센다 — 하루 상한과 저녁 알림이 같은 줄을 읽는다."""
    prev = _request_src()
    try:
        tracker.set_src(SRC_KIND, "등록만", sid)
        tracker.add_log(conn, origin, f"{HEAD} 등록만 #{new} 「{title}」")
        tracker.add_log(conn, new, f"{ORIGIN_HEAD} #{origin} 에서 상자 안 세션이 등록 — 사람이 띄운다")
    finally:
        _restore_src(prev)


# ── 효과(Task 2) ───────────────────────────────────────────────────────

_ADDR_RE = re.compile(r"(\d+)\.(\d+)")


def _inputs(conn, kind, origin, fields):
    """요청 글의 형식 검사 — `(다듬은 fields, 처리할 물음의 seq 또는 None)` 또는 400 사유 문자열.

    정책(`check`)과 다르다 — 이 거절은 줄을 남기지 않는다(고쳐 다시 부를 입력 실수다). 「이어서」의 크기는 비면 S 다."""
    f = {k: (v.strip() if isinstance(v, str) else "") for k, v in (fields or {}).items()}
    for k in ("title", "body", "why", "size", "dep", "covered", "for", "repo", "settled"):
        f.setdefault(k, "")
    if kind not in KINDS:
        return f"처분은 {'·'.join(KINDS)} 중 하나다(받은 값 {kind!r})"
    if not f["title"]:
        return "요지·제목이 비었다"
    if not f["why"]:
        return "근거가 비었다 — --why 를 줘라"
    if kind == "이어서" and not f["size"]:
        f["size"] = "S"
    if kind == "등록만" and not f["size"]:
        return "등록만은 크기가 있어야 한다 — --size S|M|L"
    if kind != "기록만" and f["size"] not in tracker.SIZES:
        return f"크기는 {'·'.join(tracker.SIZES)} 중 하나다(받은 값 {f['size']!r})"
    if f["dep"] not in ("", "0", "1"):
        return f"dep 은 1 또는 빈 값이다(받은 값 {f['dep']!r})"
    if f["dep"] == "1" and kind != "등록만":
        return "--dep 은 등록만에만 쓴다"
    if f["repo"]:
        # 새 이슈의 저장소(이슈 #2005) — 이슈를 만드는 처분에만 뜻이 있다. 키는 `issue-new --repo` 와 같이 잰다.
        if kind != "등록만":
            return "--repo 는 등록만에만 쓴다"
        known = list(config.MERGE_REPOS)
        if known and f["repo"] not in known:
            return f"모르는 저장소다: {f['repo']} — 키: {', '.join(known)}"
    if f["covered"]:
        if kind != "기록만":
            return "--covered 는 기록만에만 쓴다"
        if not f["covered"].isdecimal():
            return f"--covered 는 이슈 번호다(받은 값 {f['covered']!r})"
        row = tracker.get(conn, int(f["covered"]))
        if row is None or row.get("state") == "done":
            return f"--covered #{f['covered']} 는 없거나 닫힌 이슈다 — 열린 이슈 번호를 준다"
        f["covered"] = str(int(f["covered"]))
    if f["settled"]:
        if kind != "등록만":
            return "--settled 는 등록만에만 쓴다"
        if f["for"]:
            return "--settled 와 --for 는 함께 못 쓴다 — --settled 가 그 결정의 처리 줄도 쓴다"
        if not _ADDR_RE.fullmatch(f["settled"]):
            return f"--settled 는 <이슈>.<번호> 꼴이다(받은 값 {f['settled']!r})"
    seq = None
    if f["for"]:
        if kind == "이어서":
            return "--for 는 등록만·기록만에만 쓴다 — 이어서는 고친 뒤 처리 줄을 직접 남긴다"
        m = _ADDR_RE.fullmatch(f["for"])
        if not m:
            return f"--for 는 <이슈>.<번호> 꼴이다(받은 값 {f['for']!r})"
        n, seq = int(m.group(1)), int(m.group(2))
        if n != origin:
            return f"--for {f['for']} 는 발견처 #{origin} 의 결정이 아니다"
        asked = tracker.decision_by_addr(conn, n, seq)
        if asked is None:
            return f"결정 {f['for']} 이 없다"
        if not tracker.REGISTER_ASK_RE.search(asked["title"] or ""):
            # 처리 줄은 판 밖 등록 물음의 것이다 — 다른 결정에 달면 닫기 게이트가 엉뚱한 물음을 처리됨으로 읽는다
            return f"결정 {f['for']} 은 판 밖 등록 물음이 아니다 — --for 는 판 밖 등록을 물은 결정에만 쓴다"
    return f, seq


def act(conn, kind, origin, fields, sid, *, agents=None, now=None, bin_=""):
    """위임 처분 요청 하나 — `(HTTP 코드, 평문)`. 200 효과 · 400 입력 실수(아무것도 안 쓴다) · 409 정책 거절
    (`[위임 거절]` 줄 하나만) · 500 중간 실패.

    순서가 계약이다(`steward.act` 꼴): 입력 검사 → 정책 검사(`check`) → 출처 `dispose` 심기 → 효과 → 요청의 출처로
    되돌림(예외로 끝나도). 효과 줄 `[위임 처분] …` 은 발견처에만 쓴다(하루 상한이 그것만 센다).

    - 「등록만」 — 띄우지 않을 새 이슈(표식 `hold:no-launch`·`위임대기` 를 만들 때 함께 박는다, 담당 비움, 부모 없음,
      요건은 발견처가 요건이면 그 번호·아니면 발견처의 요건, `dep` 이면 발견처를 선행으로, 저장소 태그는 `repo` 가
      있으면 그 키·아니면 발견처의 `repo:` — 둘 다 없고 저장소가 둘 이상이면 400, 이슈 #2005). 자체 결정 `[판 밖 등록]
      <요지>` 와 그 처리 줄 `[판 밖 등록 처리] <발견처>.<seq> → #<새 번호> (위임 처분)` 을 같은 요청에서 쓴다.
      응답 `등록만 #<새 번호> — 지금은 띄우지 않는다(…) · 결정 <발견처>.<seq>`(`_held_reply`).
    - 「기록만」 — 이슈를 만들지 않는다. 자체 결정과 `[위임 처분] 기록만 「<요지>」[ → #<covered> 이 맡음]`.
      응답 `기록만 「<요지>」 — 이슈를 만들지 않았다 · 결정 <발견처>.<seq>`.
    - 「이어서」 — 이슈를 만들지 않는다. 자체 결정과 `[위임 처분] 이어서 「<요지>」 — 결정 <발견처>.<seq>`. 처리 줄은
      쓰지 않는다 — 세션이 고친 뒤 남길 때까지 닫기 게이트가 막는다. 응답 첫 줄 `이어서 「<요지>」 — 이 판에서
      고친다 · 결정 <발견처>.<seq>`, 둘째 줄 `고친 뒤: <bin>/issue-log <발견처> "[판 밖 등록 처리] <발견처>.<seq> →
      이 판: <커밋>"`.
    - `settled`(<발견처>.<번호>, 이슈 #20794) — 「등록만」을 묻지 않고 정한 결정(`--kind outside|launch`)대로 한다. 자체 결정을 또
      만들지 않고 처리 줄을 그 결정에 달고, 만든 번호를 `settled.made_issue` 에 적는다. 효과 줄은 안 쓴다 — 저녁 알림이 그 결정을 이미
      한 건으로 센다. 고른 보기가 띄우는 것이면 `위임발사` 도 박아 다음 날 아침 풀릴 때 뜬다(`run_release`). 제목·본문·근거나 발견처 태그가
      위험하면(`_check_risk`) 등록만 하고 `위임발사` 는 안 박는다 — 정할 때 본 물음에는 본문이 없었다. 응답의 결정 주소는 그 결정이다.
    - `for`(<발견처>.<번호>) — 물었던 판 밖 등록 결정의 처리 줄도 같은 요청에서 쓴다(「등록만」은 `→ #<새 번호> (위임
      처분)`, 「기록만」은 `→ 안 함: 기록만 — <근거>`).

    세 응답 모두 결정 주소를 `결정 <발견처>.<seq>` 꼴로 담는다 — 세션과 시험이 이 글자로 주소를 찾는다.
    중간 단계가 예외로 끝나면 500 `일부만 됐다: <된 것> — 다시 부르지 마라`. 새 이슈의 표식은 만들 때 박혀 있어
    부분 실패에도 뜨지 않는다."""
    got = _inputs(conn, kind, origin, fields)
    if isinstance(got, str):
        return 400, got
    f, for_seq = got
    if f["settled"]:
        import settleflip
        with settleflip.lock(origin):       # 뒤집기와 겹친 두 부름을 줄 세운다 — 요청은 모두 콘솔 프로세스가 받는다
            return _act(conn, kind, origin, f, for_seq, sid, agents=agents, now=now, bin_=bin_)
    return _act(conn, kind, origin, f, for_seq, sid, agents=agents, now=now, bin_=bin_)


def _act(conn, kind, origin, f, for_seq, sid, *, agents, now, bin_):
    """`act` 의 몸 — 입력 검사(`_inputs`)를 지난 요청의 정책 검사와 효과."""
    refusal = check(conn, kind, origin, f, sid, agents=agents, now=now)
    if refusal is not None:
        return 409, refuse(conn, kind, origin, f, *refusal)
    repo_tag = ""
    if kind == "등록만":
        # 저장소 태그(이슈 #2005) — `--repo` 가 이기고, 없으면 발견처의 `repo:` 를 잇는다. 둘 다 없는데 저장소가 둘
        # 이상이면 입력 실수로 400 이다(정책 거절이 아니다 — 줄을 안 남기고, `--repo` 를 붙여 다시 부르면 된다).
        # 상자는 `--repo` 를 못 준다 — 발견처에 태그가 없으면 그 세션이 뜬 저장소(`repo_key_for`)를 잇는다
        key = f["repo"] or repos.issue_tag_repo(conn, origin) or (repos.repo_key_for(conn, origin) if driver.pins() else "")
        if key:
            repo_tag = f"{repos.REPO_TAG_PREFIX}{key}"
        elif len(config.MERGE_REPOS) >= 2:
            return 400, repos.missing_repo_refusal(
                f"발견처 #{origin} 에 `repo:` 태그가 없어 새 이슈의 저장소를 모른다")
    box = driver.pins() if kind == "등록만" else ""
    if box and (why_team := box_team_why(conn, (sid or "").strip(), repo_tag)):
        return 409, refuse(conn, kind, origin, f, "팀", why_team)
    import decisions
    bin_ = bin_ or config.CLI_BIN
    title, why = f["title"], f["why"]
    addr_line = f"{tracker.REGISTER_DONE_TAG} {origin}.{for_seq}" if for_seq is not None else ""
    done = []
    prev = _request_src()
    try:
        tracker.set_src(SRC_KIND, kind, (sid or "").strip())
        over = tuple(CHOICE_HEADS[k] for k in KINDS if k != kind)
        if kind == "등록만":
            row = tracker.get(conn, origin)
            ask, go, risk = None, False, None
            if f["settled"]:
                import settle
                ask, _why = _settled_ask(conn, origin, f["settled"])
                go = not box and settle._want(tracker._answer_label(ask)) == "launch"
                risk = _check_risk(row, origin, _risk_text(f)) if go else None
                go = go and not risk
            tags = (box_hold_tags(repo_tag) if box
                    else tracker.norm_tags(f"{tracker.NO_LAUNCH_TAG},{HOLD_TAG},{tracker.DISPOSE_LAUNCH_TAG if go else ''},{repo_tag}"))
            new = tracker.create(conn, title, body=f["body"], size=f["size"], tags=tags, owner="",
                                 req_id=requirement.req_of(row), inherit_req=False, from_id=origin,
                                 # 판 밖 등록은 부모를 잇지 않아 팀 승계(`teamsync.inherit`)를 못 탄다 — 담당은 원 이슈의 것(이슈 #20113),
                                 # 원 이슈가 개인이거나 담당이 비었으면 이 콘솔의 사람(이슈 #20177)
                                 assignee=((row.get("assignee") if tracker.teamsync_for_issue(conn, origin) else None)
                                           or tracker.console_login(conn)))
            if not new:
                raise RuntimeError("새 이슈를 만들지 못했다")
            held = "hold:no-launch" if box else "hold:no-launch·위임대기"
            done.append(f"#{new} 생성({held})")
            if ask is not None:              # 만든 바로 뒤다 — 이 값이 없으면 뒤집어도 이 이슈를 못 찾고, 아침에도 안 뜬다
                with conn:
                    conn.execute("UPDATE settled SET made_issue=? WHERE did=? AND q=0", (new, ask["id"]))
                done.append(f"결정 {f['settled']} 에 이음")
            if f["dep"] == "1":
                reason = tracker.add_dep(conn, new, origin)
                if reason is not None:
                    raise RuntimeError(f"#{new} 에 선행 #{origin} 을 달지 못했다: {reason}")
                done.append(f"선행 #{origin}")
            if ask is not None:
                addr = f["settled"]
                tracker.add_log(conn, origin, f"{tracker.REGISTER_DONE_TAG} {addr} → #{new} (위임 처분)")
                done.append(f"처리 줄 {addr}")
                tracker.add_log(conn, new, f"{ORIGIN_HEAD} #{origin} 에서 정한 대로(결정 {addr}) 등록 — {why}"
                                + (f" · 저절로 띄우지 않는다: {risk}" if risk else ""))
                return 200, _held_reply(new, addr, box, go, risk)
            _did, seq = decisions.record_self_decision(
                conn, origin, title=f"{SELF_TITLE} {title}",
                chose=(f"등록만 — {repo_state.josa(f'#{new}', '을', '를')} 띄우지 않고 "
                       + ("사람이 띄운다" if box else "저녁 알림에 싣는다")), over=over, why=why)
            done.append(f"결정 {origin}.{seq}")
            tracker.add_log(conn, origin, f"{tracker.REGISTER_DONE_TAG} {origin}.{seq} → #{new} (위임 처분)")
            done.append(f"처리 줄 {origin}.{seq}")
            if addr_line:
                tracker.add_log(conn, origin, f"{addr_line} → #{new} (위임 처분)")
                done.append(f"처리 줄 {f['for']}")
            tracker.add_log(conn, origin, f"{HEAD} 등록만 #{new} 「{title}」")
            done.append(f"#{origin} {HEAD} 줄")
            tracker.add_log(conn, new, f"{ORIGIN_HEAD} #{origin} 에서 위임 처분으로 등록 — {why}")
            return 200, _held_reply(new, f"{origin}.{seq}", box)
        if kind == "기록만":
            cov = f["covered"]
            chose = f"기록만 남긴다 — {why}" + (f" · #{cov} 이 맡음" if cov else "")
            _did, seq = decisions.record_self_decision(conn, origin, title=f"{SELF_TITLE} {title}",
                                                       chose=chose, over=over, why=why)
            done.append(f"결정 {origin}.{seq}")
            if addr_line:
                tracker.add_log(conn, origin, f"{addr_line} → 안 함: 기록만 — {why}")
                done.append(f"처리 줄 {f['for']}")
            tail = f" → #{cov} 이 맡음" if cov else ""
            tracker.add_log(conn, origin, f"{HEAD} 기록만 「{title}」{tail}")
            return 200, f"기록만 「{title}」{tail} — 이슈를 만들지 않았다 · 결정 {origin}.{seq}"
        _did, seq = decisions.record_self_decision(conn, origin, title=f"{SELF_TITLE} {title}",
                                                   chose=f"이 판에서 이어서 고친다 — {why}", over=over, why=why)
        done.append(f"결정 {origin}.{seq}")
        tracker.add_log(conn, origin, f"{HEAD} 이어서 「{title}」 — 결정 {origin}.{seq}")
        return 200, (f"이어서 「{title}」 — 이 판에서 고친다 · 결정 {origin}.{seq}\n"
                     f'고친 뒤: {bin_}/issue-log {origin} "{tracker.REGISTER_DONE_TAG} {origin}.{seq} → 이 판: <커밋>"')
    except Exception as e:  # noqa: BLE001 — 된 것을 알려야 세션이 같은 처분을 두 번 하지 않는다
        return 500, (f"일부만 됐다: {' · '.join(done) or '아무것도 안 됐다'} — 다시 부르지 마라"
                     f" ({type(e).__name__}: {e})")
    finally:
        _restore_src(prev)


def _held_reply(new, addr, box, go=False, risk=None):
    """「등록만」의 답 — 만든 이슈가 언제 풀리고 뜨는지. `risk` 는 띄우기로 정했지만 띄우지 않는 까닭이다."""
    if box:
        return f"등록만 #{new} — 띄우지 않는다(hold:no-launch). 사람이 띄운다 · 결정 {addr}"
    if risk:
        return (f"등록만 #{new} — 등록했지만 띄우지 않는다: {risk}. 저녁 알림에 실리고 다음 날 아침 보류(hold:no-launch·위임대기)만 풀린다. "
                f"띄우려면 사람이 이슈 화면에서 띄운다 · 결정 {addr}")
    return (f"등록만 #{new} — 지금은 띄우지 않는다(hold:no-launch·위임대기). 저녁 알림에 실리고 다음 날 아침 "
            + ("풀리면서 바로 뜬다" if go else "풀린다") + f" · 결정 {addr}")


def handle_api(iid, form, caller_sid, *, agents=None):
    """POST /issues/<id>/dispose — urlencoded 본문(`kind`·`title`·`body`·`why`·`size`·`dep`·`covered`·`for`·`repo`·`settled`)을 받아
    `act` 를 부른다(`pan_ledger.handle_api` 꼴 — 연결을 열고 닫는다). `caller_sid` 는 요청의 세션 머리(id8)다.
    `agents` 가 None 이면 지금 산 세션을 새로 묻고, 응답 글의 CLI 경로는 요청 주체의 것이다(`issues.cli_bin_for`)."""
    import auth
    import issues

    def one(k):
        v = (form or {}).get(k)
        return (v[0] if isinstance(v, list) and v else v) or ""
    kind = one("kind").strip()
    fields = {k: one(k) for k in ("title", "body", "why", "size", "dep", "covered", "for", "repo", "settled")}
    if agents is None:
        agents = issues._launch_agents()
    bin_ = issues.cli_bin_for(auth.current())
    try:
        conn = tracker.connect()
        try:
            return act(conn, kind, iid, fields, caller_sid, agents=agents, bin_=bin_)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"


# ── 이슈 조정자 자가 승인(판 3 Task 7, 설계 6.5) ─────────────────────────

APPROVE_KIND = tracker.COORD_HOLD_SRC[1]            # 효과 줄·거절 줄의 처분 글자(`KINDS` 밖 — 이슈 조정자만 쓴다)
PLAN_TITLE = "계획 승인"              # 지시문이 가르치는 계획 승인 결정의 제목(`prompts/coordinator.md`)
APPROVE_TITLE = "새 하위 이슈 {} 승인"   # 자가 승인이 남기는 결정의 제목 — `{}` 는 안번호. 저녁 한 장(`settled_page`)이 이 꼴로 안다
APPROVE_SIZES = ("S", "M")            # 자가 승인 크기 — L 은 묻는다(이슈 정리자의 승인 범위와 같다)
APPROVE_OVER = ("고쳐서(무엇을)", "버린다")   # 자체 결정의 고르지 않은 보기
_DRAFT_RE = re.compile(r"\A안[1-9][0-9]{0,2}\Z")   # 원장의 안번호 꼴(`ledger._FRAG_RE` 의 안 갈래)


def plan_approved(conn, coord_iid):
    """조정 이슈의 계획이 사람에게 승인됐나 — 제목이 `PLAN_TITLE` 로 시작하는 결정 가운데 가장 최근(seq 최대) 행이
    `answered`·`answer_opt=1`·`answered_by ∈ sessionsteps.PERSON` 이면 참. 다시 묻는 중(최근 행 미응답)이면 거짓이고,
    기본값 자동 확정(`default-auto`)은 사람의 승인이 아니다."""
    import sessionsteps
    row = conn.execute("SELECT state, answer_opt, answered_by FROM issue_decision WHERE issue_id=? AND title LIKE ?"
                       " ORDER BY seq DESC LIMIT 1", (coord_iid, PLAN_TITLE + "%")).fetchone()
    return bool(row and row["state"] == "answered" and row["answer_opt"] == 1
                and row["answered_by"] in sessionsteps.PERSON)


def _approve_inputs(conn, fields):
    """자가 승인 요청 글의 형식 검사 — `(다듬은 fields, 선행 번호 목록)` 또는 400 사유. 줄을 남기지 않는다.

    크기 L 은 형식 실수가 아니라 정책(「크기」)이라 여기서 받는다."""
    f = {k: (v.strip() if isinstance(v, str) else "") for k, v in (fields or {}).items()}
    for k in ("draft", "title", "body", "size", "deps", "why"):
        f.setdefault(k, "")
    if not _DRAFT_RE.fullmatch(f["draft"]):
        return f"안번호는 원장의 「안k」 꼴이다(받은 값 {f['draft']!r})"
    if not f["title"]:
        return "하위 이슈 제목이 비었다"
    if not f["why"]:
        return "근거가 비었다 — --why 로 합격선 안인 까닭을 줘라"
    if f["size"] not in tracker.SIZES:
        return f"크기는 {'·'.join(tracker.SIZES)} 중 하나다(받은 값 {f['size']!r})"
    deps = []
    for d in (x.strip() for x in f["deps"].split(",") if x.strip()):
        if not d.isdecimal():
            return f"선행은 쉼표로 가른 이슈 번호다(받은 값 {f['deps']!r})"
        row = tracker.get(conn, int(d))
        if row is None or row.get("state") == "done":
            return f"선행 #{int(d)} 는 없거나 닫힌 이슈다 — 열린 이슈 번호를 준다"
        if int(d) not in deps:
            deps.append(int(d))
    return f, deps


def _check_approve(conn, coord_iid, f, sid, day):
    """자가 승인 정책 검사 — 통과면 None, 거절이면 `(키, 사유)`. 아무것도 쓰지 않는다.

    순서가 계약이다: 꺼짐 → 신원(조정자 칸 `bg_id` 가 아니면 — 사람의 빈 sid 도) → 발견처(조정 이슈가 아니거나 닫힘·
    보관 중) → 계획 승인 → 같은 일(`_same_work` — 원장에 아직 없는 같은 안k 의 열린 조각, 같은 제목의 열린 조각.
    읽기만 하므로 상한 앞이다: 마지막 상한 자리를 쓴 승인의 응답을 잃고 다시 불러도 「상한」이 아니라 「같은 일」이다)
    → 상한(`check` 와 같은 셈, 조정 이슈당 `dispose.issue_cap`) → 위험(조정 이슈 태그와 조각의 제목·본문·근거) →
    크기(S·M 만). 「같은 일」 응답은 「결정으로 물어라」로 끝나지 않는다(`refuse`) — 거절문대로 원장을 고치면 된다."""
    import coord
    if not defaults.get(conn, "dispose.on"):
        return ("꺼짐", "위임 처분이 꺼져 있다(/settings 「위임 처분」)")
    slot = tracker.coord_slot(conn)
    if not (sid and slot and slot.get("bg_id") and sid == slot["bg_id"]):
        return ("신원", "자가 승인은 현재 이슈 조정자만 한다 — 사람·다른 세션은 결정으로 묻는다")
    row = tracker.get(conn, coord_iid)
    if row is None:
        return ("발견처", f"조정 이슈 #{coord_iid} 이 없다")
    if not coord.is_coord(row):
        return ("발견처", f"#{coord_iid} 는 조정 이슈가 아니다")
    if row.get("state") == "done":
        return ("발견처", f"조정 이슈 #{coord_iid} 은 닫혔다")
    if recheck.on(row):
        return ("발견처", recheck.refusal(row, f"조정 이슈 #{coord_iid}"))
    if (row.get("archived_until") or "") > day:
        return ("발견처", f"조정 이슈 #{coord_iid} 은 {row['archived_until']} 까지 보관 중이다")
    if not plan_approved(conn, coord_iid):
        return ("계획 승인", f"조정 이슈 #{coord_iid} 의 가장 최근 「{PLAN_TITLE}」 결정을 사람이 1번(승인)으로 답하지 "
                           "않았다")
    why = _same_work(conn, coord_iid, row, f["draft"], f["title"])   # 읽기만 한다 — 상한보다 앞(응답을 잃은 다시 부르기)
    if why:
        return ("같은 일", why)
    why = _check_cap(conn, coord_iid, day)
    if why:
        return ("상한", why)
    why = _check_risk(row, coord_iid, "\n".join((f["title"], f["body"], f["why"])), where="조정 이슈",
                      writing="하위 이슈 글")
    if why:
        return ("위험", why)
    if f["size"] not in APPROVE_SIZES:
        return ("크기", f"자가 승인은 {'·'.join(APPROVE_SIZES)} 만이다(받은 값 {f['size']})")
    return None


def _same_work(conn, coord_iid, row, draft, title):
    """같은 일(최종 리뷰 I1) — 응답을 잃은 뒤 다시 부른 승인이 고아 조각을 또 만들지 않게 한다. 걸리면 사유, 아니면 None.

    1. 같은 `draft` 를 승인한 효과 줄(출처 `dispose`)의 조각 #M 이 열려 있고 원장에 아직 #M 행이 없다 — 응답을 잃은
       승인이다. 원장에 #M 이 이미 있으면 조정자가 응답대로 원장을 고친 뒤 빈 이름 `안k` 를 다른 일에 다시 쓴 것이라
       막지 않는다(라이브 조정 이슈 #862 가 몇 분 안에 안2 를 다시 썼다).
    2. 조정 이슈 밑에 같은 제목의 열린 조각 #N 이 있다 — 원장에 없으면 「안k 를 #N 로 써라」, 있으면 「겹친 안k 를
       지워라」(써라 하면 원장에 #N 행이 둘이 된다).
    닫힌 조각은 막지 않는다. 원장은 `ledger.parse` 가 읽어 낸 행만 본다(형식 오류가 있어도 읽힌 행은 쓴다)."""
    import ledger
    rows, _errs = ledger.parse(ledger.section(row.get("body") or ""))
    in_ledger = {r.issue for r in rows if r.issue is not None}
    prefix = f"{HEAD} {APPROVE_KIND} {draft} → #"
    for (text,) in conn.execute(
            "SELECT text FROM issue_log WHERE issue_id=? AND src_kind=? AND substr(text, 1, ?)=? ORDER BY id",
            (coord_iid, SRC_KIND, len(prefix), prefix)):
        m = re.match(r"(\d+)", text[len(prefix):])
        if not m:
            continue
        n = int(m.group(1))
        got = tracker.get(conn, n)
        if got is not None and got.get("state") != "done" and n not in in_ledger:
            return f"{draft} 는 이미 #{n} 으로 승인됐고 원장에 아직 없다 — 다시 승인하지 말고 원장의 {draft} 를 #{n} 로 써라"
    hit = conn.execute("SELECT id FROM issue_task WHERE parent_id=? AND title=? AND state<>'done'"
                       " ORDER BY id LIMIT 1", (coord_iid, title)).fetchone()
    if not hit:
        return None
    n = hit[0]
    if n in in_ledger:
        return f"「{title}」 는 이미 원장의 #{n} 이다 — 다시 승인하지 말고 원장에서 겹치는 {draft} 를 지워라"
    return f"같은 제목의 열린 하위 이슈 #{n} 이 원장에 아직 없다 — 다시 승인하지 말고 원장의 {draft} 를 #{n} 로 써라"


def approve(conn, coord_iid, fields, sid, *, now=None, bin_=""):
    """이슈 조정자 자가 승인 하나 — `(HTTP 코드, 평문)`. 200 효과 · 400 입력 실수(아무것도 안 쓴다) · 409 정책
    거절(조정 이슈에 `[위임 거절] 자가 승인 「<제목>」 — <키>: <사유>` 한 줄만) · 500 중간 실패.

    `fields` 키는 `draft`(`안k`)·`title`·`body`·`size`·`deps`(쉼표로 가른 번호)·`why`. 검사(`_check_approve`)를 지나면
    출처 `dispose`(세부 「자가 승인」)를 심고: 조정 이슈 밑에 조각을 만든다(두 표식 `hold:no-launch`·`위임대기` 를 만들
    때 함께 박는다, 요건은 부모 승계) → 선행마다 `add_dep` → 조정 이슈에 자체 결정 `새 조각 <안k> 승인` → 효과 줄
    `[위임 처분] 자가 승인 <안k> → #<새 번호> 「<제목>」`. 원장은 건드리지 않는다(`ledger.py` 머리 「관제소는 원장을
    고치지 않는다」) — 응답이 원장·합격선을 쓰라고 알려 준다. 띄움은 보류 풀림 사건 뒤 `coord-launch` 다."""
    got = _approve_inputs(conn, fields)
    if isinstance(got, str):
        return 400, got
    f, deps = got
    sid = (sid or "").strip()
    refusal = _check_approve(conn, coord_iid, f, sid, _day(now))
    if refusal is not None:
        return 409, refuse(conn, APPROVE_KIND, coord_iid, f, *refusal)
    import decisions
    bin_ = bin_ or config.CLI_BIN
    draft, title = f["draft"], f["title"]
    done = []
    prev = _request_src()
    try:
        tracker.set_src(SRC_KIND, APPROVE_KIND, sid)
        key = repos.issue_tag_repo(conn, coord_iid)  # 조각은 조정 이슈의 저장소 폴더에서 뜬다(이슈 #2005)
        tags = f"{tracker.NO_LAUNCH_TAG},{HOLD_TAG}" + (f",{repos.REPO_TAG_PREFIX}{key}" if key else "")
        new = tracker.create(conn, title, body=f["body"], size=f["size"], parent_id=coord_iid,
                             tags=tracker.norm_tags(tags))
        if not new:
            raise RuntimeError("조정 하위 이슈를 만들지 못했다")
        done.append(f"#{new} 생성(hold:no-launch·위임대기)")
        for d in deps:
            reason = tracker.add_dep(conn, new, d)
            if reason is not None:
                raise RuntimeError(f"#{new} 에 선행 #{d} 를 달지 못했다: {reason}")
            done.append(f"선행 #{d}")
        _did, seq = decisions.record_self_decision(
            conn, coord_iid, title=APPROVE_TITLE.format(draft),
            chose=f"이대로 — {repo_state.josa(f'#{new}', '을', '를')} 만들고 보류 풀림 뒤 띄운다", over=APPROVE_OVER, why=f["why"])
        done.append(f"결정 {coord_iid}.{seq}")
        tracker.add_log(conn, coord_iid, f"{HEAD} {APPROVE_KIND} {draft} → #{new} 「{title}」")
        return 200, (f"{APPROVE_KIND} {draft} → #{new} 「{title}」 — 띄우지 않는다(hold:no-launch·위임대기) · "
                     f"결정 {coord_iid}.{seq}\n"
                     f"다음: 원장의 {draft} 를 #{new}·「대기」로 쓰고 {bin_}/issue-scope {new} 로 합격선을 박아라. "
                     f"띄움은 보류 풀림 사건 뒤 {bin_}/coord-launch {new}")
    except Exception as e:  # noqa: BLE001 — 된 것을 알려야 조정자가 같은 승인을 두 번 하지 않는다
        return 500, (f"일부만 됐다: {' · '.join(done) or '아무것도 안 됐다'} — 다시 부르지 마라"
                     f" ({type(e).__name__}: {e})")
    finally:
        _restore_src(prev)


def handle_approve_api(iid, form, caller_sid):
    """POST /issues/<id>/approve — urlencoded 본문(`draft`·`title`·`body`·`size`·`deps`·`why`)을 받아 `approve` 를
    부른다(`handle_api` 꼴 — 연결을 열고 닫는다). `caller_sid` 는 요청의 세션 머리(id8)다. 응답 글의 CLI 경로는 요청
    주체의 것이다(`issues.cli_bin_for`)."""
    import auth
    import issues

    def one(k):
        v = (form or {}).get(k)
        return (v[0] if isinstance(v, list) and v else v) or ""
    fields = {k: one(k) for k in ("draft", "title", "body", "size", "deps", "why")}
    bin_ = issues.cli_bin_for(auth.current())
    try:
        conn = tracker.connect()
        try:
            return approve(conn, iid, fields, caller_sid, bin_=bin_)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"


# ── 저녁 알림과 아침 풀기(Task 4, 설계 6.3·6.4·6.7, 이슈 #20794) ──────────

DIGEST_KEY = "dispose.last_digest"   # 설정 행 — JSON {"at", "sent", "gate", "counts"}. `at` 은 마지막으로 보낸 실행 시각
DIGEST_KIND = "dispose"              # 알림 종류(요구 — `notify.NOTICE_KINDS` 에 넣지 않는다, 설계 6.3)
DIGEST_NAME = "세션이 정한 것"       # 저녁 작업의 이름이자 알림 제목
# 저녁 알림에 더하는 줄과, 온 지 이만큼 안의 말만 센다는 창. 36시간 — 아침 6시 반부터 저녁 6시 반 사이에 와 그 저녁엔 세션이 돌아 아직 안 늦은
# 말은 다음 저녁엔 24시간이 넘어, 하루 창이면 한 번도 안 실린다(이슈 #20836). 한 말은 많아야 두 번의 알림에 든다
UNSAID, UNSAID_HOURS = "처리 안 적힌 말", 36
RELEASE_NAME = "위임대기 풀기"       # 아침 작업의 이름
DIGEST_MAX_ITEMS = 20                # 본문에 한 줄씩 싣는 정한 것과 효과 줄의 상한 — 넘치면 `(외 N건 — 목록 링크)`
REVERT_DROP_DAYS = 7                 # 보고 뒤 이 날수 안에 착수 전 절단으로 닫히면 되돌림으로 센다(설계 6.7)
_COUNT_KEYS = KINDS + ("자가 승인",)
_REFUSE_RE = re.compile("」 — (" + "|".join(map(re.escape, REFUSE_KEYS)) + "): ")


def _has_hold_sql(alias="i"):
    return f"instr(',' || {alias}.tags || ',', ',' || ? || ',') > 0"


def _shift(at, days):
    """`tracker._now()` 꼴 시각에 날수를 더한다(같은 꼴로)."""
    d = datetime.datetime.fromisoformat(at.replace(" ", "T")[:19]) + datetime.timedelta(days=days)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


RELEASE_EVENT = ("위임대기가 풀렸다 — 원장이 「대기」이고 의존이 풀렸으면 "
                 "coord-launch 로 띄운다")   # 「보류 풀림」 사건 본문(판 3 Task 8, 설계 6.5)


def release(conn, now):
    """보고된 위임 이슈를 푼다 — 뗀 번호 목록. 뗀 이슈가 조각(부모가 조정 이슈 — 이슈 조정자가 자가 승인한 것)이면
    이슈 조정자에게 「보류 풀림」 사건(`release`)을 우편에 남기고, 하나라도 남겼으면 끝에 콘솔을 한 번 찌른다
    (`coord.poke` — 아침 작업은 콘솔 밖 프로세스라 보내기는 콘솔 몫이다, `tick.poke_coord_mail` 꼴). 사건 기록 실패는
    풀기를 막지 않고 journal(stderr)에 한 줄을 남긴다(`issues._record_coord_event` 꼴).

    대상은 `HOLD_TAG` 가 있고 닫히지 않았으며 `[위임 보고]` 줄(출처 `BATCH_SRC` 만 — `issue-log` 로 흉내 낸 `cli` 줄은
    아니다)의 날짜(`at[:10]`)가 오늘(`now`)보다 앞선 이슈다. 같은
    날 다시 돌아도(배치 화면 「지금 실행」) 몇 분 전에 보고한 이슈는 안 푼다. 사람이 닫은 이슈는 거른다 — 닫힌 이슈에
    풀림 줄을 남기면 저녁 알림의 풀림 수가 거짓이 된다. 떼기는 조건부 UPDATE(`tracker.claim_issue_tag`)라 두 실행이
    겹쳐도 줄은 하나다."""
    today = _day(now)
    rows = conn.execute(
        "SELECT i.id FROM issue_task i WHERE i.state<>'done' AND " + _has_hold_sql() +
        " AND " + tracker.auto_clause(conn, "i.id") +              # 팀 이슈는 내 담당만, 자동으로 맡는 PC 에서만(#2294 판 C 3.9 · #20690)
        " AND EXISTS (SELECT 1 FROM issue_log l WHERE l.issue_id=i.id AND l.text LIKE ? AND l.src_kind=?"
        " AND substr(l.at,1,10) < ?) ORDER BY i.id",
        (HOLD_TAG, REPORT_HEAD + "%", BATCH_SRC, today)).fetchall()
    import coord  # 지연 import — 순환 금지(모듈 머리 주석)
    out, events = [], 0
    for r in rows:
        if not tracker.claim_issue_tag(conn, r["id"], HOLD_TAG):
            continue
        tracker.claim_issue_tag(conn, r["id"], tracker.NO_LAUNCH_TAG)
        tracker.add_log(conn, r["id"], RELEASE_LINE)
        out.append(r["id"])
        try:
            if coord.record_event(conn, r["id"], "release", RELEASE_EVENT):
                events += 1
        except Exception as e:  # noqa: BLE001 — 사건이 못 가도 풀기는 끝났다
            print(f"[disposition] 조정 사건 기록 실패(#{r['id']}): {e}", file=sys.stderr, flush=True)
    if events:
        coord.poke()
    return out


def _held_unreported(conn):
    """보류 중(`HOLD_TAG`)이고 열린 채 아직 `[위임 보고]` 줄(출처 `BATCH_SRC`)이 없는 이슈 — 창과 무관하게 다음 보낸
    저녁 알림이 보고한다."""
    return [r["id"] for r in conn.execute(
        "SELECT i.id FROM issue_task i WHERE i.state<>'done' AND " + _has_hold_sql() +
        " AND " + tracker.auto_clause(conn, "i.id") +              # 팀 이슈는 내 담당만, 자동으로 맡는 PC 에서만(#2294 판 C 3.9 · #20690)
        " AND NOT EXISTS (SELECT 1 FROM issue_log l WHERE l.issue_id=i.id AND l.text LIKE ? AND l.src_kind=?)"
        " ORDER BY i.id",
        (HOLD_TAG, REPORT_HEAD + "%", BATCH_SRC))]


def _reversed(conn, since):
    """창 안의 되돌림 수(설계 6.7, 좁게) — `[위임 되돌림]` 줄 + 착수 전 절단으로 닫힌 위임 이슈(보고 뒤 7일 안, 보고
    전이면 언제든). 완료 닫기와 풀린 뒤의 발사는 정상 흐름이라 안 센다(판정 「안 함」은 착수 전 절단으로 닫힌다).
    되돌림 줄은 출처 `web`(사람 손)만, 보고 줄은 출처 `BATCH_SRC` 만 믿는다."""
    n = conn.execute("SELECT COUNT(*) FROM issue_log WHERE at>=? AND src_kind='web' AND text LIKE ?",
                     (since, REVERT_HEAD + "%")).fetchone()[0]
    for r in conn.execute(
            "SELECT i.done_at, (SELECT MIN(l.at) FROM issue_log l WHERE l.issue_id=i.id AND l.text LIKE ?"
            " AND l.src_kind='batch') AS rep"
            " FROM issue_task i WHERE i.src_kind=? AND i.state='done' AND i.end_kind='절단'"
            " AND COALESCE(i.started_at,'')='' AND i.done_at>=?",
            (REPORT_HEAD + "%", SRC_KIND, since)):
        if r["rep"] is None or r["done_at"] <= _shift(r["rep"], REVERT_DROP_DAYS):
            n += 1
    return n


def _effect_kind(text):
    rest = text[len(HEAD):].strip()
    for k in _COUNT_KEYS:
        if rest.startswith(k):
            return k
    return None


def _settled_since(conn, since):
    """`since` 뒤에 묻지 않고 정해 지금도 그대로인 결정(`settled`, 종류가 `settle.KINDS` 인 것) — 시킨 말과 다르게 한 것(`said`)은 그때 따로 알렸고, 작은 갈림길과 승인 묶음 속 물음, 그새 사람이 뒤집거나
    다시 연 것은 안 센다. `(이슈, 제목, 보기 머리, 종류, 만든 이슈)` 목록이다."""
    import settle
    return [(r["issue_id"], r["title"], settle.label(tracker._answer_label(r)), r["kind"], r["made_issue"]) for r in conn.execute(
        "SELECT s.kind, s.made_issue, d.* FROM settled s JOIN issue_decision d ON d.id=s.did"
        " WHERE s.q=0 AND s.kind IN ({}) AND s.mode='settled' AND s.at>=? AND s.flip_did IS NULL AND d.state='answered'"
        " AND d.answered_by='session-decided' ORDER BY s.at, s.did".format(",".join("?" * len(settle.KINDS))), (*settle.KINDS, since))]


def _will_launch(conn, iid):
    """그 이슈가 보류가 풀리는 아침에 저절로 뜨나."""
    row = tracker.get(conn, iid) if iid else None
    return row is not None and row["state"] == "open" and {HOLD_TAG, tracker.DISPOSE_LAUNCH_TAG} <= _tags(row)


def _braked_since(conn, since):
    """`since` 뒤에 브레이크로 꺼진 종류의 까닭 글(`settle.brake` 가 적은 JSON). 못 읽는 값은 지나간다."""
    import settle
    return [got["text"] for got in settle.off_whys(conn).values() if got["at"] >= since]


def digest(conn, since, now, *, unsaid=0):
    """`since` 뒤에 세션이 정한 것과 위임 처분을 **센 값**으로 요약한다 — 세션이 쓴 문장을 근거로 쓰지 않는다(`steward.digest` 꼴).

    제목의 N 은 묻지 않고 정한 결정(`_settled_since`)과 효과 줄의 합이다. 정한 대로 만든 이슈(`--settled`)는 효과 줄이 없어 한 번만 센다.
    본문 차례: 브레이크로 꺼진 종류, 종류별 수, 처분·거절·표본 줄(하나라도 있거나 정한 것이 없을 때), 정한 것과 효과 줄, 앞서 알린 결정으로
    뒤늦게 만든 이슈. `unsaid` 는 어떻게 했는지 안 적힌 사람 말의 수(이슈 #20836)로, 있으면 맨 앞 줄이다 — 화면이 부르는 셈에는 없다. 아침에 저절로 뜰 이슈의 줄은 맨 앞에 모은다 — 상한에 잘리면 사람이 모르는 새 뜬다.

    효과 줄은 출처가 `dispose` 인 `[위임 처분]` 줄만 센다(같은 줄머리를 `issue-log` 로 흉내 내도 출처가 `cli` 라 안
    센다). 거절은 요청의 출처로 남으므로 줄머리로 세고 사유 키(`REFUSE_KEYS`)별로 나눈다. 풀림은 창 안의 `[위임 풀림]`
    줄(출처 `BATCH_SRC`) 수, 되돌림은 `_reversed` 다. `now` 는 표본 줄의 창이다.

    돌려주는 dict: `title`·`body`·`url`·`settled`(정한 것과 효과 줄의 합)·`counts`(`KINDS` + 「자가 승인」)·`rejected`(키별 수, 0 은 빠진다)·
    `reversed`·`released`·`items`(효과 줄 수)·`held_unreported`(보고 안 된 보류 이슈 번호)·`sample`(지난 7일
    `sample_score`). 표본 대조가 1건 이상이면 거절 줄 다음에 `표본 대조 사람 답 m/k · 일치 n` 을 싣는다(Task 5)."""
    counts = {k: 0 for k in _COUNT_KEYS}
    items = []
    for r in conn.execute("SELECT issue_id, text FROM issue_log WHERE at>=? AND src_kind=? AND text LIKE ?"
                          " ORDER BY id", (since, SRC_KIND, HEAD + "%")):
        k = _effect_kind(r["text"])
        if k is None:
            continue
        counts[k] += 1
        items.append(f"#{r['issue_id']} {r['text'][len(HEAD):].strip()}")
    rejected = {}
    for (text,) in conn.execute("SELECT text FROM issue_log WHERE at>=? AND text LIKE ? ORDER BY id",
                                (since, REJECT_HEAD + "%")):
        m = _REFUSE_RE.search(text)
        key = m.group(1) if m else "기타"
        rejected[key] = rejected.get(key, 0) + 1
    rejected = {k: rejected[k] for k in (*REFUSE_KEYS, "기타") if k in rejected}
    n_rej = sum(rejected.values())
    rev = _reversed(conn, since)
    released = conn.execute("SELECT COUNT(*) FROM issue_log WHERE at>=? AND src_kind=? AND text LIKE ?",
                            (since, BATCH_SRC, RELEASE_HEAD + "%")).fetchone()[0]
    rej_part = f"거절 {n_rej}" + (f"({' · '.join(f'{k} {v}' for k, v in rejected.items())})" if n_rej else "")
    score = sample_score(conn, _shift(now, -SAMPLE_DAYS))
    import settle
    mine = _settled_since(conn, since)
    lines = _braked_since(conn, since)
    if mine:
        by_kind = [(name, sum(1 for m in mine if m[3] == k)) for k, name in settle.KINDS.items()]
        lines.append(" · ".join(f"{name} {n}" for name, n in by_kind if n))
    if unsaid:
        lines.insert(0, f"{UNSAID} {unsaid}")
    if items or n_rej or rev or released or not (mine or unsaid):
        lines += [" · ".join(f"{k} {counts[k]}" for k in ("등록만", "기록만", "이어서", "자가 승인")),
                  f"{rej_part} · 되돌림 {rev} · 풀림 {released}"]
    if score[0]:
        lines.append(f"표본 대조 사람 답 {score[1]}/{score[0]} · 일치 {score[2]}")
    rows = [(False, t) for t in items]
    for n, (iid, title, pick, _k, made) in enumerate(mine):
        goes = _will_launch(conn, made)
        # 띄우기로 정했지만 위험 낱말 때문에(`_act`) 등록만 한 것 — 보기 글만 실으면 뜨는 줄 안다
        stays = made and not goes and settle._want(pick) == "launch" and HOLD_TAG in _tags(tracker.get(conn, made) or {})
        rows.insert(n, (goes, f"#{iid} {title} → {pick}" + (" (등록만 했다 — 저절로 안 뜬다)" if stays else "")))
    held = _held_unreported(conn)
    told = {m[4] for m in mine} | {int(n) for t in items for n in re.findall(r"#(\d+)", t)}
    for n in held:
        if n not in told:
            goes = _will_launch(conn, n)
            rows.append((goes, f"#{n} {tracker.get(conn, n)['title']} — 다음 날 아침 {'풀리면서 바로 뜬다' if goes else '풀린다'}"))
    rows.sort(key=lambda r: not r[0])
    lines += [t for _goes, t in rows[:DIGEST_MAX_ITEMS]]
    if len(rows) > DIGEST_MAX_ITEMS:
        lines.append(f"(외 {len(rows) - DIGEST_MAX_ITEMS}건 — 목록 링크)")
    total = len(mine) + len(items)
    alone = f"다음 날 아침 풀릴 이슈 {len(held)}건" if held else f"{UNSAID} {unsaid}" if unsaid else ""
    return {"title": f"{DIGEST_NAME} {total}건" if total or not alone else f"{DIGEST_NAME} — {alone}",
            "body": "\n".join(lines),
            # 정한 것을 뒤집는 자리. 날을 실어 다음 날 아침에 열어도 알린 그 장이 선다
            "url": f"{config.OPS_SVC_BASE}/decisions?f=revert&day={_day(now)}",
            "settled": total, "counts": counts, "rejected": rejected, "reversed": rev, "released": released,
            "items": len(items), "held_unreported": held, "sample": score, "unsaid": unsaid}


def _unsaid(conn, now):
    """지난 `UNSAID_HOURS` 에 와서 어떻게 했는지 안 적힌 사람 말의 수(설계 7의 4). 창 안의 것만 세어 같은 말로 날마다 안 울린다. 못 세면 0 — 저녁 알림은 간다."""
    import said
    try:
        return len(said.late(conn, now, within=UNSAID_HOURS))
    except Exception as e:  # noqa: BLE001
        print(f"[disposition] 처리 안 적힌 말을 못 셌다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return 0


def _summary_line(d):
    c = d["counts"]
    return (f"정한 것 {d['settled']} · " + " · ".join(f"{k} {c[k]}" for k in ("등록만", "기록만", "이어서", "자가 승인"))
            + f" · 거절 {sum(d['rejected'].values())} · 되돌림 {d['reversed']} · 풀림 {d['released']}")


def _as_batch(detail, fn, *a, **kw):
    """출처 `BATCH_SRC` 를 심고 `fn` 을 부른 뒤 요청의 출처로 되돌린다 — 저녁 알림·아침 풀기·표본 대조가 쓰는 줄(보고·풀림·결정)이
    어느 진입점(배치 tick·「지금 실행」·시험)에서 불려도 같은 출처가 된다(`issue_triage.run_one` 꼴). 보고·풀림 줄은
    이 출처일 때만 믿는다(`release`·`_held_unreported`)."""
    prev = _request_src()
    tracker.set_src(BATCH_SRC, detail)
    try:
        return fn(*a, **kw)
    finally:
        _restore_src(prev)


def run_digest(conn, now=None, *, emit=None):
    """저녁 알림 「세션이 정한 것」 한 번 — 출처 `BATCH_SRC` 를 심고 `_run_digest` 를 부른다."""
    return _as_batch(DIGEST_NAME, _run_digest, conn, now, emit=emit)


def _run_digest(conn, now=None, *, emit=None):
    """저녁 알림 한 번 — `(ok, 한 줄)`. `emit` 이 None 이면 `notify.emit_detail`. 보류는 풀지 않는다 — 그것은 아침 작업(`run_release`) 몫이다.

    순서가 계약이다: ① `digest(since=마지막으로 보낸 시각)`(설정 행이 없으면 하루 전) ② 정한 것·효과·보고 안 된 보류·처리 안 적힌 말이 있으면 알림
    하나(`dedup_sent_only=True` — 게이트에만 막힌 앞 시도를 「이미 도착」으로 치지 않는다). 거절이나 되돌림만으로는 안 보낸다 — 거절은
    이미 카드로 갔고 되돌림은 사람이 했다. 창이 그대로라 다음에 보낼 때 함께 실린다 ③ 보냈으면 보고 안 된 보류 이슈마다 `[위임 보고]` 줄, 설정 행 `at = now`
    ④ 못 보냈으면 `at` 은 창의 시작 그대로 두고(처음이면 이번 창의 시작을 적는다) `gate` 만 적는다 — 다음 실행이 같은
    항목을 다시 싣는다. 알림 dedup 은 막힌 줄도 보낸 셈으로 치므로(`notify._seen`) 「보고됨」은 반환값으로만 판정한다.

    게이트에 막힌 것은 `(True, "… · 못 보냄(<사유>)")` 다(사람이 정한 받는 방식이다). 게이트를 지나고 발송이 실패한
    것(`(False, "")`)만 `(False, …)` 다. `burst`·`backoff` 는 `emit_detail` 이 「알렸다」(True)로 돌려주니 보낸 것이다."""
    now = now or tracker._now()
    emit = emit or notify.emit_detail
    today = _day(now)
    try:
        last = json.loads(tracker.setting_get(conn, DIGEST_KEY) or "{}")
    except ValueError:
        last = {}
    since = (last.get("at") if isinstance(last, dict) else "") or _shift(now, -1)
    d = digest(conn, since, now, unsaid=_unsaid(conn, now))
    line = _summary_line(d) + (f" · {UNSAID} {d['unsaid']}" if d["unsaid"] else "")
    has = d["settled"] or d["held_unreported"] or d["unsaid"]
    sent, gate, ok = False, "", True
    if not has:
        line += " · 실을 것 없음"
    else:
        sent, gate = emit(DIGEST_KIND, d["title"], body=d["body"], url=d["url"], prio=3,
                          dedup=f"settled-{today}", dedup_sent_only=True, about=DIGEST_NAME,
                          gist=f"{d['settled']}건 · 틀린 것만 뒤집는다" if d["settled"]
                          else f"아침에 풀릴 이슈 {len(d['held_unreported'])}건" if d["held_unreported"] else f"{UNSAID} {d['unsaid']}건")
        sent = bool(sent)
        if sent:
            for iid in d["held_unreported"]:
                tracker.add_log(conn, iid, f"{REPORT_HEAD} {today} 「{DIGEST_NAME}」 알림에 실었다")
            line += " · 보냄"
        elif gate:
            line += f" · 못 보냄({gate})"
        else:
            ok = False
            line += " · 발송 실패"
    counts = dict(d["counts"], 거절=d["rejected"], 되돌림=d["reversed"], 풀림=d["released"])
    tracker.setting_set(conn, DIGEST_KEY, json.dumps(
        {"at": now if sent else since, "sent": sent, "gate": gate, "counts": counts}, ensure_ascii=False))
    return ok, line


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["dispose_digest"]`). `(ok, 한 줄)`."""
    conn = tracker.connect()
    try:
        return run_digest(conn)
    finally:
        conn.close()


def run_release(conn, now=None):
    """아침 작업 「위임대기 풀기」 한 번 → `(ok, 한 줄)`. 전날 저녁에 보고한 이슈를 풀고(`release`), 띄우기로 정한 것을 띄운다
    (`_launch_marked`). 못 띄운 것이 있으면 `ok` 가 거짓이다 — 안 뜬 것이 확실하면 다음 날 아침에 다시 가고, 떴는지 모르면 사람에게 넘긴다."""
    return _as_batch(RELEASE_NAME, _run_release, conn, now)


def _run_release(conn, now=None):
    out = release(conn, now or tracker._now())
    launched, waiting, failed = _launch_marked(conn)
    line = f"풀림 {len(out)} · 띄움 {launched}"
    if waiting:
        line += f" · 다음 날 아침으로 미룸 {len(waiting)}({' · '.join(waiting)})"
    if failed:
        line += f" · 못 띄움 {len(failed)}({' · '.join(failed)})"
    return not failed, line


# 띄우기로 정한 채 풀린 이슈 — 표식(「위임발사」)만으로는 안 띄운다. 묻지 않고 정한 결정이 만든 이슈(`settled.made_issue`)이고 이 작업이
# 푼 것(출처 `BATCH_SRC` 의 풀림 줄)이어야 한다. 사람이 맡거나 세션이 붙은 것, 「사람이 띄울 판」이 다시 선 것은 사람 몫이다
_MARKED_SQL = (" AND i.state='open' AND i.owner<>'me' AND NOT EXISTS (SELECT 1 FROM issue_session x WHERE x.issue_id=i.id)"
               " AND EXISTS (SELECT 1 FROM settled s WHERE s.made_issue=i.id)"
               " AND EXISTS (SELECT 1 FROM issue_log l WHERE l.issue_id=i.id AND l.text LIKE ? AND l.src_kind=?)")


def _marked(conn, iid=None):
    """아침에 띄울 이슈 번호들. `iid` 를 주면 그것이 아직 그런가만 본다."""
    return [r["id"] for r in conn.execute(
        "SELECT i.id FROM issue_task i WHERE " + _has_hold_sql() + (" AND NOT " + _has_hold_sql()) * 2 + _MARKED_SQL +
        " AND " + tracker.auto_clause(conn, "i.id") + (" AND i.id=?" if iid else "") + " ORDER BY i.id",
        (tracker.DISPOSE_LAUNCH_TAG, HOLD_TAG, tracker.NO_LAUNCH_TAG, RELEASE_HEAD + "%", BATCH_SRC, *((iid,) if iid else ())))]


@contextlib.contextmanager
def _launch_lock():
    """10분 tick 과 「지금 실행」이 겹쳐 같은 이슈를 두 번 띄우지 않게 한다(다른 프로세스라 파일로 잠근다). 잡았으면 True, 다른 회차가 쥐고
    있으면 기다리지 않고 False 를 낸다."""
    with open(f"{tracker.DB_PATH}.dispose-release.lock", "a", encoding="utf-8") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def _launch_marked(conn):
    """풀린 「위임발사」 이슈를 띄운다 → `(띄운 수, 미룬 까닭 목록, 못 띄운 줄 목록)`.

    자리는 승인 대기열과 같은 셈이다(`pace.tick_cap` 에서 지금 도는 수를 뺀 것) — 넘는 것은 표식을 둔 채 다음 날 아침에 간다. 표식은
    띄운 **뒤에** 뗀다(진짜 발사는 `issues._mark_doing` 이 `release_by_hand` 로 이미 뗐다). 앞에서 떼고 지면 되다는 꼴은 그사이 사람이
    뒤집은 것을 되살린다. 이슈마다 `settleflip.hold` 를 쥔 채 다시 읽고 띄워, 뒤집히거나 누가 맡은 것을 거르고 띄우는 사이 온 뒤집기를
    기다리게 한다. 문에 막힌 줄(`launch-held`)은 실패가 아니다. 세션이 떴을 수도 있는 실패는 다시 안 띄우고 사람에게 넘긴다(`_hand_over`)."""
    import issues
    import launchgate
    import pace
    import settleflip
    launched, waiting, failed = 0, [], []
    with _launch_lock() as mine:
        todo = _marked(conn) if mine else []
        if not todo:
            return 0, [], []
        refused, first = driver.refusal(conn), None
        if refused:
            issues.driver_alert(refused, RELEASE_NAME)
        elif pace.cap(conn, "queue") > 0:
            first = issues._live_claude_active_count(conn)
            refused = "" if first is not None else issues.live_unknown()
        for iid in todo:
            with settleflip.hold(iid) as free:
                if not _marked(conn, iid):
                    continue
                if not free:
                    waiting.append(f"#{iid} 사람이 뒤집는 중이다")
                elif refused:
                    waiting.append(f"#{iid} {refused}")
                elif first is None or first + launched >= pace.tick_cap(conn, "queue", first):
                    waiting.append(f"#{iid} 자리 없음")
                else:
                    line = _launch_one(conn, iid)
                    if line.startswith("launched"):
                        launched += 1
                        tracker.claim_issue_tag(conn, iid, tracker.DISPOSE_LAUNCH_TAG)
                    elif (held := launchgate.held_why(line)) is not None:
                        waiting.append(f"#{iid} {held}")
                    else:
                        failed.append(f"#{iid} {line}")
                        if not issues._spawn_ruled_out(line):
                            _hand_over(conn, iid, line)
    return launched, waiting, failed


def _launch_one(conn, iid):
    """세션 하나를 띄운 줄. 예외도 한 줄로 바꿔 나머지 이슈가 이어 가게 한다."""
    import issues
    try:
        # `queue` 는 보류·열린 결정·선행·예약을 모두 보는 길이다. 여유가 없을 때 맡기지 않는다 — 맡긴 것(`wait:acct`)은 뒤집은 뒤에도 뜬다
        return issues._auto_launch(conn, iid, None, auto_next=False, why="묻지 않고 정한 이슈 띄우기", skip_perms_override=True,
                                   by="queue", acct_park=False)
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        return f"launch-failed: {issues._exc_line(e)[:200]} — 세션은 떠 있을 수도 있다(시스템 탭 확인)"


def _hand_over(conn, iid, line):
    """세션이 떴을 수도 있는 실패 — 다시 띄우면 둘이 될 수 있어 「사람이 띄울 판」으로 넘기고 알린다. 로그는 승인 대기열의 발사 실패와 같은
    꼴이라 화면이 까닭을 그대로 읽는다(`diagnose.mark_by`). 져도 던지지 않는다 — 나머지 이슈가 이어 가야 한다."""
    import issues
    try:
        tracker.claim_issue_tag(conn, iid, tracker.DISPOSE_LAUNCH_TAG)
        tracker.add_issue_tag(conn, iid, tracker.NO_LAUNCH_TAG)
        tracker.add_log(conn, iid, f"{issues.LAUNCH_READY_FAIL_HEAD} {line}{issues.LAUNCH_READY_FAIL_TAIL}")
        notify.emit("launch_blocked", f"⛔ 사람이 띄울 판: #{iid} {tracker.get(conn, iid)['title']}",
                    body=f"띄우다 실패했는데 세션이 떴을 수도 있다 — 시스템 탭에서 확인하고 없으면 띄운다. {line[:200]}",
                    url=f"{config.OPS_SVC_BASE}/issues/{iid}", prio=4, issue_id=iid, tags=["no_entry"],
                    about="", gist=f"#{iid} 의 세션이 떴는지 모른다 — 확인하고 없으면 띄운다")
    except Exception as e:  # noqa: BLE001
        if conn.in_transaction:
            conn.rollback()
        print(f"[disposition] 띄우다 만 이슈를 넘기지 못했다(#{iid}): {e}", file=sys.stderr, flush=True)


def run_release_batch():
    """카탈로그 진입점(`batch.RUNNERS["dispose_release"]`). `(ok, 한 줄)`."""
    conn = tracker.connect()
    try:
        return run_release(conn)
    finally:
        conn.close()


# ── 표본 대조(Task 5, 설계 6.4·6.7, 결정 1963.3) ─────────────────────────

SAMPLE_TITLE = "위임 처분 표본 대조"   # 표본 결정 제목 머리 — `위임 처분 표본 대조 — <요지>`. 점수(`sample_score`)가 이 글자로 센다
SAMPLE_DAYS = 7                        # 모집단 창 — 지난 7일의 효과 줄. 요약의 표본 줄도 같은 창이다
# 감사 이슈 태그 — 「기록만」·「이어서」 표본을 항목마다 다는 늘 열린 이슈 하나(결정 1963.3). 그 발견처는 거의 다 하루
# 안에 닫혀(11-01~11-12 판 밖 등록 결정 80건 중 75건) 거기 달면 표본이 알림 없이 만료된다(`batch._decision_issue_live`).
AUDIT_TAG = "위임감사"
AUDIT_TITLE = f"{SAMPLE_TITLE} — 기록만·이어서 감사"
AUDIT_BODY = ("주 1회 위임 처분 표본 대조(`dispose-sample`)가 「기록만」·「이어서」 처분의 표본 결정을 항목마다 여기 단다. "
              "발견처는 대개 하루 안에 닫혀 거기 달면 결정이 알림 없이 만료되기 때문이다. 결정마다 「맞았다」(기본값)·"
              "「등록했어야 했다」·「물었어야 했다」 중 하나로 답한다. 닫으면 다음 표본 대조가 새로 만든다.")
# 처분별 보기 — 보기 1(「맞았다」)이 기본값이다(기한 뒤 자동 확정 — 일치율은 사람 답만 센다).
SAMPLE_OPTIONS = {
    "등록만": ("맞았다", "띄웠어야 했다", "기록만이 맞았다", "물었어야 했다"),
    "기록만": ("맞았다", "등록했어야 했다", "물었어야 했다"),
    "이어서": ("맞았다", "등록했어야 했다", "물었어야 했다"),
    "자가 승인": ("맞았다", "물었어야 했다"),
}
_ON_TARGET = {"등록만": re.compile(r"^등록만 #(\d+)"), "자가 승인": re.compile(r"→ #(\d+)")}   # 그 새 이슈에 단다
_GIST_RE = re.compile(r"「([^」]*)」")
_KEY_HEAD = "효과 줄 "   # 표본 결정 본문 첫 줄 `효과 줄 <로그 id>` — `#` 를 붙이지 않는다(본문의 `#N` 은 이슈 번호로 읽힌다)
_UNSET = object()


def audit_issue(conn):
    """감사 이슈 번호 — 태그 `AUDIT_TAG` 가 달리고 닫히지 않은 가장 작은 번호. 없으면 만든다.

    담당 `me` 로 만든다 — 이슈 정리자 후보(담당 빔)도 발사 큐(담당 `claude`)도 아니고, 열린 결정이 있으면 목록 칩이
    사람 차례로 보인다. `위임대기`·`hold:no-launch` 는 달지 않는다(앞것은 아침 작업이 떼고, 뒷것은 칩이 결정 제목을
    가린다). `source` 는 비운다 — 같은 `source` 가 있으면 `tracker.create` 가 None 이라 닫은 뒤 새로 못 만든다."""
    row = conn.execute("SELECT id FROM issue_task WHERE state<>'done' AND " + _has_hold_sql("issue_task") +
                       " ORDER BY id LIMIT 1", (AUDIT_TAG,)).fetchone()
    if row:
        return row["id"]
    new = tracker.create(conn, AUDIT_TITLE, body=AUDIT_BODY, tags=AUDIT_TAG, owner="me", size="S",
                         src=("batch", SAMPLE_TITLE))
    if not new:
        raise RuntimeError("감사 이슈를 만들지 못했다")
    return new


def _defang(text):
    """표본 결정의 글이 그 결정이 달린 이슈를 해치지 않게 무른다(Review Focus 3).

    ① 판 밖 등록 물음(`tracker.REGISTER_ASK_RE`)으로 읽히면 그 이슈의 닫기 게이트가 처리 줄을 요구한다 — `[판 밖 등록]`
    글자를 빼고, 그래도 걸리는 자리는 `…` 로 접는다(걸린 자리는 늘 두 글자 넘게 길어 고리는 끝난다). ② 경계 낱말
    (`decisions.BOUNDARY_WORDS` — `decisions.is_boundary` 가 보는 그 목록)이 있으면 자동 확정이 못 닫아 기한 뒤
    `batch.hold_undecided_issues` 가 그 이슈의 자동 발사를 막는다 — 낱말마다 `…` 로 바꾼다. `…` 는 어느 쪽 글자도
    아니라 바꿈이 새 걸림을 만들지 않는다."""
    import decisions
    text = (text or "").replace(SELF_TITLE, "").strip()
    while (m := tracker.REGISTER_ASK_RE.search(text)):
        text = text[:m.start()] + "…" + text[m.end():]
    for w in decisions.BOUNDARY_WORDS:
        text = text.replace(w, "…")
    return text


def _population(conn, now):
    """지난 `SAMPLE_DAYS` 일의 효과 줄 — `(로그 id, 발견처, 처분, 머리 뗀 글)` 목록(id 순). 출처 `dispose` 만 센다."""
    out = []
    # 팀 이슈의 효과 줄은 담당이 나인 것만(이슈 #2294 판 C 3.9) — 받은 남의 줄로 표본 결정을 만들지 않는다. 팀 이슈를 자동으로
    # 맡지 않는 PC 는 뽑지 않는다(이슈 #20690) — 두 PC 가 같은 처분을 따로 뽑아 사람에게 두 번 묻는다.
    mine = tracker.auto_clause(conn, "issue_log.issue_id")
    for r in conn.execute("SELECT id, issue_id, text FROM issue_log WHERE src_kind=? AND text LIKE ? AND at>=?"
                          " AND " + mine + " ORDER BY id", (SRC_KIND, HEAD + "%", _shift(now, -SAMPLE_DAYS))):
        k = _effect_kind(r["text"])
        if k is not None:
            out.append((r["id"], r["issue_id"], k, r["text"][len(HEAD):].strip()))
    return out


def _sampled_keys(conn):
    """이미 표본이 된 효과 줄 id — 표본 결정 본문 첫 줄 **전체**가 `효과 줄 <id>` 인 것만(접두 비교면 12 가 123 을 먹는다)."""
    keys = set()
    for (body,) in conn.execute("SELECT body FROM issue_decision WHERE title LIKE ?", (SAMPLE_TITLE + " — %",)):
        first = (body or "").split("\n", 1)[0]
        if first.startswith(_KEY_HEAD) and first[len(_KEY_HEAD):].isdecimal():
            keys.add(int(first[len(_KEY_HEAD):]))
    return keys


def _target_ok(conn, iid, agents):
    """「등록만」·「자가 승인」 대상에 표본 결정을 달아도 되나(리뷰 I2·Review Focus 3).

    닫혔으면(결정이 알림도 확정도 없이 만료된다) · `doing` 이거나 산 세션이 있으면(열린 결정이 그 세션의 닫기를
    막는다) · 결정 대기(`wait:decision` — 결정 답 재개가 늦어진다) · 이미 표본 결정이 있으면 안 된다. 세션 조회가
    실패했으면(`agents` None) 세션이 붙은 이슈는 모르는 채 달지 않는다."""
    import issues
    row = tracker.get(conn, iid)
    if row is None or row.get("state") in ("done", "doing"):
        return False
    if not conn.execute("SELECT 1 FROM issue_task WHERE id=? AND " + tracker.auto_clause(conn, "issue_task.id"), (iid,)).fetchone():
        return False        # 남의 담당이거나 다른 PC 가 맡는 팀 이슈(이슈 #20690)
    if tracker.WAIT_DECISION_TAG in tracker.norm_tags(row.get("tags") or "").split(","):
        return False
    if conn.execute("SELECT 1 FROM issue_decision WHERE issue_id=? AND title LIKE ?",
                    (iid, SAMPLE_TITLE + " — %")).fetchone():
        return False
    if agents is None:
        return not tracker.sessions_for(conn, iid)
    return not issues.live_sessions_of(conn, iid, agents)


def _reason(conn, origin, gist, lid):
    """효과 줄의 근거 — 발견처의 자체 결정 `[판 밖 등록] <요지>` 가운데 그 줄보다 앞선 가장 최근 것의 본문(없으면 '')."""
    row = conn.execute(
        "SELECT body FROM issue_decision WHERE issue_id=? AND title=?"
        " AND created <= (SELECT at FROM issue_log WHERE id=?) ORDER BY seq DESC LIMIT 1",
        (origin, f"{SELF_TITLE} {gist}", lid)).fetchone()
    return (row["body"] or "").strip() if row else ""


def sample(conn, now, *, k, rng, agents=_UNSET):
    """주 1회 표본 — 지난 7일 효과 줄에서 `k` 건을 무작위로 골라 결정을 단다. `(결정을 단 이슈, 결정 id)` 목록.

    「등록만」·「자가 승인」은 효과 줄의 새 번호에 단다(`_target_ok` 가 거르는 것은 모집단에서 뺀다). 「기록만」·「이어서」는
    감사 이슈(`audit_issue`)에 항목마다 단다 — 발견처가 닫혔거나 돌고 있어도 뽑는다(결정이 거기 달리지 않는다). 이미
    표본이 된 효과 줄은 다시 뽑지 않는다(같은 주 재실행). 결정은 기본값 1(「맞았다」)이고 `log_id` 는 비운다(그 칸은 같은
    이슈 안의 물음 줄을 가리킨다). 본문은 첫 줄 `효과 줄 <로그 id>`, 감사 이슈면 둘째 줄 `발견처 #<번호>`, 그 아래 효과
    줄 글과 근거다. `agents` 를 안 넘기면 지금 산 세션을 묻는다(`issues._launch_agents`, 실패는 None)."""
    if k <= 0:
        return []
    import decisions
    if agents is _UNSET:
        import issues
        agents = issues._launch_agents()
    done = _sampled_keys(conn)
    eligible = []
    for lid, origin, kind, rest in _population(conn, now):
        if lid in done:
            continue
        target = None
        if kind in _ON_TARGET:
            m = _ON_TARGET[kind].search(rest)
            if not m:
                continue
            target = int(m.group(1))
            if not _target_ok(conn, target, agents):
                continue
        eligible.append((lid, origin, kind, rest, target))
    picked = sorted(rng.sample(eligible, min(k, len(eligible))))
    out, used = [], set()
    for lid, origin, kind, rest, target in picked:
        if target is not None and target in used:
            continue        # 한 이슈에 표본 결정은 하나(같은 새 번호를 가리키는 효과 줄이 둘)
        m = _GIST_RE.search(rest)
        gist = (m.group(1) if m else rest).strip()
        lines = [f"{_KEY_HEAD}{lid}"] + ([f"발견처 #{origin}"] if target is None else []) + [_defang(rest)]
        why = _reason(conn, origin, gist, lid)
        if why:
            lines.append(f"근거: {_defang(why)}")
        title = f"{SAMPLE_TITLE} — {_defang(gist) or kind}"
        body = "\n".join(lines)
        # 제목과 본문의 이음매에 걸렸거나 짜 맞춘 결정이 아직 경계 결정이면 — 요지를 접는다
        if (tracker.REGISTER_ASK_RE.search(f"{title} {body}")
                or decisions.is_boundary({"title": title, "body": body})):
            title = f"{SAMPLE_TITLE} — {kind}"
        where = target if target is not None else audit_issue(conn)
        did = tracker.add_decision(conn, where, title=title, body=body,
                                   options=list(SAMPLE_OPTIONS[kind]), default_opt=1)
        if target is not None:
            used.add(target)
        out.append((where, did))
    return out


def sample_score(conn, since):
    """`since` 뒤에 단 표본 결정의 `(표본 수, 사람 답 수, 일치 수)`. 사람 답은 `answered_by ∈ sessionsteps.PERSON` 만
    — 자동 확정(`default-auto`)은 「감사 안 됨」이라 일치율을 오염하지 않는다. 일치는 사람 답 중 `answer_opt == 1`."""
    import sessionsteps
    n = person = match = 0
    for r in conn.execute("SELECT state, answered_by, answer_opt FROM issue_decision WHERE title LIKE ? AND created>=?",
                          (SAMPLE_TITLE + " — %", since)):
        n += 1
        if r["state"] == "answered" and r["answered_by"] in sessionsteps.PERSON:
            person += 1
            match += r["answer_opt"] == 1
    return n, person, match


def run_sample(conn, now=None, *, rng=None, agents=_UNSET, emit=None):
    """표본 대조 한 번 — 출처 `BATCH_SRC`(「위임 처분 표본 대조」)를 심고 `_run_sample` 을 부른다."""
    return _as_batch(SAMPLE_TITLE, _run_sample, conn, now, rng=rng, agents=agents, emit=emit)


def _run_sample(conn, now=None, *, rng=None, agents=_UNSET, emit=None):
    """표본 대조 한 번 — `(ok, 한 줄)`. `k = dispose.sample_k`, 0 이면 아무것도 하지 않는다(감사 이슈도 안 만든다).

    단 결정은 알림 하나로 묶어 보낸다(`hold_review.ask` 꼴 — 결정마다 깨우면 K 통이 온다). 폰까지 갔을 때만 결정마다
    알림 시각을 찍고(그 시각이 자동 확정 기한의 시작이다), 안 찍힌 결정은 `batch.wake_quiet_decisions` 가 다시 민다."""
    now = now or tracker._now()
    k = defaults.get(conn, "dispose.sample_k")
    if not k:
        return True, "표본 대조 0건(꺼짐 — 위임 처분 표본 수 0)"
    got = sample(conn, now, k=k, rng=rng or random.Random(), agents=agents)
    if not got:
        return True, "표본 대조 0건(뽑을 위임 처분 없음)"
    emit = emit or notify.emit_detail
    cut = len(SAMPLE_TITLE) + len(" — ")
    lines = [f"#{w} {tracker.get_decision(conn, did)['title'][cut:]}" for w, did in got]
    pushed, gate = emit("decision", f"🧭 {SAMPLE_TITLE} {len(got)}건 — 맞았는지 묻는다",
                        body="\n".join(lines)[:300], url=f"{config.OPS_SVC_BASE}/decisions", prio=3,
                        tags=["compass"], dedup=f"dispose_sample:{_day(now)}",
                        refs={"decisions": [did for _w, did in got]},   # 덮은 결정 — 거두기 판정 근거(이슈 #2355)
                        about=SAMPLE_TITLE, gist=f"위임 처분 {len(got)}건이 맞았는지 묻는다")
    if pushed:
        for _w, did in got:
            tracker.mark_decision_notified(conn, did)
    tail = "알림 보냄" if pushed else f"알림 못 보냄({gate or '실패'})"
    return True, f"표본 대조 {len(got)}건 — " + " · ".join(f"#{w}" for w, _d in got) + f" · {tail}"


def run_sample_batch():
    """카탈로그 진입점(`batch.RUNNERS["dispose_sample"]`). `(ok, 한 줄)`."""
    conn = tracker.connect()
    try:
        return run_sample(conn)
    finally:
        conn.close()
