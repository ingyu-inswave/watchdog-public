"""할 일 한 화면(`/todos`, 이슈 #2145)의 재료 — HTML 을 만들지 않는 순수 데이터 모듈.

사람 몫 여덟 갈래의 이름·순서(`KINDS`·`NAMES`), 기다린 시간 글(`wait_text`·`minutes_since`), 리포트 할 일을 이슈별로
붙이는 정렬(`group_todos`), 「내 차례 이슈」 행과 접는 줄·걷은 직접 일의 수(`mine_issues`)를 낸다. 그림은 이 모듈을 부르는 쪽이
그린다. 다섯 갈래(답 기다림·머지 실패·멈춤·계정·안 본 리포트)의 후보는 `next_action.collect` 가 모은다 — 여기서는
다시 계산하지 않는다."""
import datetime

import next_action
import sessionlist as sl
import tracker

# 위에서부터 화면 순서다(설계 문서 답: 답 기다림 → 머지 실패 → 멈춤 → 계정 → 리포트 할 일 → 안 본 리포트 → 내 차례 이슈)
# 「내가 할 일」(own)은 직접 적은 것과 메모에서 고른 것이라 저절로 쌓인 리포트 할 일 앞에 선다(이슈 #20787)
KINDS = ("ask", "fail", "stall", "acct", "own", "todo", "rep", "mine")
# 옛 「지금」 전용 갈래(경고·승인 대기, #2349)는 할 일 화면에 없다 — `ORDER` 갈래 이름만 빌린다
NAMES = {**{k: next_action.NAMES[k] for k in next_action.ORDER}, "own": "내가 할 일", "todo": "리포트 할 일",
         "mine": "내 차례 이슈"}

# 내 차례 이슈의 사유 → 화면 문구(판단 26). 목록에 없는 사유는 `why` 그대로 보인다.
_SAY = {"위임 처분 요약 대기": "판정할 차례"}
# 정렬 순서 — 판정할 차례, 사람이 띄울 판, 내가 함, 그 밖, 보류 풀림 기다림
# 스스로 승인한 조각(`tracker.COORD_HOLD_WORD`, 이슈 #20306)은 할 것이 없는 안내 행이라 맨 끝이다
_REASON_ORDER = {"위임 처분 요약 대기": 0, "사람이 띄울 판": 1, "내가 함": 2, tracker.COORD_HOLD_WORD: 4}
# 걷은 「내가 함」 행의 끝 줄(이슈 #20152 판 1, 계획이 정한 것 8) — 맡길 거리 「그 밖」 끝 줄도 이 글을 쓴다(`delegate_view`).
# 링크는 「내가 할 일」 탭이다 — 걷은 행 대부분이 그 탭에 선다(산 세션·물음·막힘·예약이 붙은 몇은 작업 탭에 서고 탭 머리에서 한 번 넘긴다, `mine.on_tab`)
DIRECT_TAIL = "직접 맡은 일 {n}건 — 이슈에서"
DIRECT_HREF = "/issues?t=mine"


def is_direct_row(row):
    """이슈 목록이 맡는 담당 직접 일인가 — `owner == "me"` 이고 기술지원·조수가 아니다(#20152). 세션 여부는 보지 않는다.
    조수·임시 조수는 이슈 목록이 거르기 끝 층에만 세우니(`flow.tab_key` 의 `sec`) 할 일·맡길 거리에서 걷지 않는다 — 판정은
    `secretary_ledger.is_any`(`flow` 의 `sec` 과 같은 태그 둘)다. 담당만 보는 `mine.is_direct` 와는 다른 함수다."""
    import fieldstart                   # 함수 안 — fieldstart 가 issues 를 싣는다
    import secretary_ledger
    return ((row.get("owner") or "") == "me" and not fieldstart.is_field(row)
            and not secretary_ledger.is_any(row))


def wait_text(minutes):
    """기다린 분 → 「N분째」(1시간 안) · 「N시간째」(하루 안) · 「N일째」. 모르면 빈 글. 시·일은 내림이다."""
    if minutes is None:
        return ""
    m = max(0, int(minutes))
    if m < 60:
        return f"{m}분째"
    if m < 24 * 60:
        return f"{m // 60}시간째"
    return f"{m // (24 * 60)}일째"


def minutes_since(iso, now):
    """ISO 시각에서 `now` 까지의 분(내림). 시각을 못 읽거나 `now` 와 시간대 종류가 다르면 None, 미래는 0."""
    at = sl.kst(iso)
    if at is None or now is None:
        return None
    try:
        return max(0, int((now - at).total_seconds() // 60))
    except TypeError:
        return None


def group_todos(rows, *, newest=False):
    """리포트 할 일을 같은 이슈끼리 붙인다(판단 7). 이슈 순서는 그 이슈의 가장 오래된 `created`(같으면 이슈 번호),
    한 이슈 안은 `created`·`id` 순. 이슈 없는 행(`issue_id` None)도 한 묶음으로 선다. `newest` 면 이슈 순서만 가장 늦은 `created` 의
    새것 먼저다(접은 할 일 — 찾는 것은 대개 방금 접힌 것이다)."""
    def key(r):
        return (r.get("created") or "", r.get("id") or 0)

    groups = {}
    for r in rows:
        groups.setdefault(r.get("issue_id"), []).append(r)
    ordered = []
    for iid, rs in groups.items():
        rs.sort(key=key)
        ordered.append((key(rs[-1 if newest else 0])[0], iid is None, iid or 0, rs))
    ordered.sort(key=lambda g: g[:3], reverse=newest)
    return [r for g in ordered for r in g[3]]


# ── 접기(이슈 #20787) — 리포트가 저절로 쌓은 줄 가운데 이슈가 닫혔거나 오래된 것. 지우지 않는다. 화면·메뉴 숫자·낮 묶음이 이 판정 하나로 센다

FOLD_CLOSED, FOLD_OLD = "closed", "old"


def fold_rule(conn):
    """접는 기준 `(날수 또는 None, 닫힌 뒤 날수 또는 None)` — 설정 `todos.fold_days`(0 이면 날수로 안 접는다)·`todos.fold_closed`(`off` 면 닫혀도
    안 접는다)."""
    import defaults
    days, closed = int(defaults.get(conn, "todos.fold_days")), defaults.get(conn, "todos.fold_closed")
    return (days or None), (None if closed == "off" else int(closed))


def _past(iso, days, now):
    """`iso` 에서 `days` 일이 지났나 — 시각을 못 읽으면 아니다(모르는 것을 접어 숨기지 않는다)."""
    mins = minutes_since(iso, now)
    return mins is not None and mins >= days * 24 * 60


def closed_fold(state, done_at, rule, now):
    """이슈가 닫혀서 접을 때인가 — `state` None 은 지워진 이슈다(닫힌 것과 같이 본다). 「바로」(0일)는 닫은 때를 못 읽어도 접는다."""
    days = rule[1]
    if days is None or state not in (None, "done"):
        return False
    return days == 0 or state is None or _past(done_at, days, now)


def fold_why(row, rule, now):
    """리포트 할 일 한 행을 접는 까닭 — `closed`(이슈가 닫혔다) · `old`(오래됐다) · 앞에 설 것이면 None. 둘 다면 닫힘이다."""
    if closed_fold(row.get("issue_state"), row.get("issue_done_at"), rule, now):
        return FOLD_CLOSED
    if rule[0] is not None and _past(row.get("created"), rule[0], now):
        return FOLD_OLD
    return None


def split_todos(rows, rule, now):
    """`(앞에 설 행, 접을 행)` — 순서는 그대로. 접을 행에는 까닭 `fold` 를 단다."""
    front, folded = [], []
    for r in rows:
        why = fold_why(r, rule, now)
        if why is None:
            front.append(r)
        else:
            folded.append({**r, "fold": why})
    return front, folded


def front_todos(conn, now=None):
    """앞에 선 리포트 할 일의 재료 행(`tracker.open_todo_facts`) — 메뉴 숫자와 낮 묶음이 센다. 화면 묶음 머리의 수와 같다."""
    now = now or datetime.datetime.now()
    return split_todos(tracker.open_todo_facts(conn), fold_rule(conn), now)[0]


def mine_issues(conn, *, today=None):
    """내 차례 이슈 행과 접는 줄의 수.

    행은 보관되지 않은 안 끝난 이슈 가운데 위임 처분 요약 대기(판정할 차례)이거나, 칩이 「mine」이고 사유가 「보류」가
    아닌 것이다. **열린 결정이 있는 이슈는 뺀다** — 그 이슈는 답 기다림 갈래 몫이고, 사유 글(결정 제목)이 아니라
    열린 결정 행으로 가른다. 보류는 `hold_n` 으로 접는다 — 그 줄이 여는 만든 순 「보류」와 같은 셈이다(이슈 #20619).
    `deferred` 는 밀어 둔 열린 결정이다(밀어 둔 시각 순). 맡길 거리에 선 이슈는 여기서 재지 않는다 — 작업 흐름을 모아야 알아서
    첫 화면이 늦는다. 그것은 흐름을 이미 모으는 위 조각이 낸다(`todos._gather`).

    사유 「내가 함」이고 기술지원·조수가 아닌 행(`is_direct_row`)은 「내가 할 일」 묶음(`own_issues`)에 서므로 여기서 걷는다(이슈 #20787). 사람이 띄울 판은 이슈 목록의 「내 차례」와 같은 판정(`chain_state.manual_mine`, 선행이 남았으면
    아니다)으로 거르고(이슈 #20579), 남은 것과 판정할 차례·기술지원 「내가 함」은 그대로 선다."""
    import flow_view                    # 함수 안 — 무거운 모듈과 순환을 피한다
    import issues as issues_view        # 같은 까닭
    import chain_state                  # 같은 까닭
    import fieldstart                   # 같은 까닭(fieldstart 가 issues 를 싣는다)
    arch, arch_day = tracker.archive_visible(today)
    issues = [dict(r) for r in conn.execute(
        "SELECT * FROM issue_task WHERE state<>'done'" + arch, (arch_day,))]
    has_decision = {r[0] for r in conn.execute(
        "SELECT DISTINCT issue_id FROM issue_decision WHERE state='open'")}
    blockers = tracker.open_blockers_map(conn, [r["id"] for r in issues])
    rows = []
    for r in issues:
        if r["id"] in has_decision:
            continue
        chip, why = tracker.triage_chip(r, [], blockers.get(r["id"], []))
        if why == chain_state.MANUAL_WORD and (blockers.get(r["id"]) or not chain_state.manual_mine(conn, r)):
            continue                        # 선행을 기다리거나 내가 예약을 취소했다 — 이슈 목록도 대기에 둔다(이슈 #20579)
        if chip == "mine" and why == "내가 함" and is_direct_row(r):
            continue
        if why in ("위임 처분 요약 대기", tracker.COORD_HOLD_WORD) or (chip == "mine" and why != "보류"):
            rows.append({"iid": r["id"], "title": r["title"], "why": why,
                         "say": _SAY.get(why, why), "updated": r["updated"], "state": r["state"],
                         "field": fieldstart.is_field(r)})
    rows.sort(key=lambda x: x["updated"] or "", reverse=True)
    rows.sort(key=lambda x: _REASON_ORDER.get(x["why"], 3))
    return {"rows": rows,
            "hold_n": tracker.made_count(conn, state="hold", today=today, resv=issues_view.reserved_turns(conn, state="hold"),
                                         ids=flow_view._scope_ids(conn)),
            "deferred": deferred_decisions(conn)}


# 메모에서 「이슈로 담기」로 만든 이슈의 태그(`plugins/meetings`) — 팀 이슈로 올리면 출처 칸이 바뀌고 태그만 남아 태그로 본다.
# 회의록(태그 「회의」)은 고를 때 「내 할 일로」가 따로 있어 「이슈로」 고른 것은 이슈 목록에만 선다(결정 20788.1)
PICKED_TAGS = ("메모",)
OWN_DIRECT, OWN_PICKED = "내가 함", "메모에서 고른 일"


def own_issues(conn, *, today=None):
    """「내가 할 일」 묶음의 행(이슈 #20787) — 담당이 「직접」인 이슈(`is_direct_row`)와, 메모에서 골라 담았는데 아직 아무도 안 맡은
    이슈(`PICKED_TAGS`, 담당이 비고 열림). 최근에 바뀐 것이 먼저다. 보관됐거나, 열린 결정이 있거나, 예약·선행을 기다리는 것은 빠진다 —
    `mine_issues` 와 같은 판정(`tracker.triage_chip`)이다. 팀 담당(`assignee`)이 동료인 것도 빠진다 — 여기서 「완료」를 누르면 동료의 이슈가 닫힌다
    (`mine.is_direct`, 이슈 목록의 같은 이름 탭과 같은 판정). 메뉴 숫자가 5초마다 부르므로 후보만 읽는다."""
    import mine                         # 함수 안 — 순환을 피한다
    login = tracker.setting_get(conn, "team.login", "")
    arch, arch_day = tracker.archive_visible(today)
    tagged = " OR ".join("','||tags||',' LIKE ?" for _ in PICKED_TAGS)
    issues = [dict(r) for r in conn.execute(
        f"SELECT * FROM issue_task WHERE state<>'done' AND (owner='me' OR (owner='' AND state='open' AND ({tagged})))" + arch
        + " AND id NOT IN (SELECT issue_id FROM issue_decision WHERE state='open') ORDER BY updated DESC, id DESC",
        (*(f"%,{t},%" for t in PICKED_TAGS), arch_day))]
    blockers = tracker.open_blockers_map(conn, [r["id"] for r in issues])
    rows = []
    for r in issues:
        if not mine.is_direct("me", r["assignee"], login):
            continue
        chip, why = tracker.triage_chip(r, [], blockers.get(r["id"], []))
        if chip == "mine" and why == OWN_DIRECT and is_direct_row(r):
            say = OWN_DIRECT
        elif chip == "untriaged" and not why and not blockers.get(r["id"]):
            say = OWN_PICKED
        else:
            continue
        rows.append({"iid": r["id"], "title": r["title"], "why": say, "say": say if say == OWN_PICKED else "",
                     "updated": r["updated"], "state": r["state"], "field": False})
    return rows


def deferred_decisions(conn):
    """밀어 둔 열린 결정(밀어 둔 시각 순) — 답 기다림 수에 넣지 않고 접는 줄과 답 기다림 묶음 끝 줄에 선다(판단 14).
    그 이슈가 이미 답 기다림 행이면 빠진다(`deferred_outside`) — 골격은 행을 모르니 이 목록 그대로다."""
    return [dict(r) for r in conn.execute(
        "SELECT id, issue_id AS iid, seq, title, deferred_at FROM issue_decision"
        " WHERE state='open' AND deferred_at IS NOT NULL ORDER BY deferred_at, id")]


def deferred_outside(deferred, ask_iids):
    """밀어 둔 결정 가운데 이슈가 답 기다림 행에 서지 않은 것(순서 그대로). 옛 「지금」 카드와 같던 판정(`flow`)은 밀어 둔
    결정도 열린 결정으로 세어 그 이슈를 답 기다림 행으로 세운다(판단 4) — 그 결정을 끝 줄·접어 둠에 「수에 넣지
    않는다」로 또 말하면 거짓이라 뺀다."""
    ask_iids = set(ask_iids)
    return [d for d in deferred if d.get("iid") not in ask_iids]
