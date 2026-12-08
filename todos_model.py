"""할 일 한 화면(`/todos`, 이슈 #2145)의 재료 — HTML 을 만들지 않는 순수 데이터 모듈.

사람 몫 일곱 갈래의 이름·순서(`KINDS`·`NAMES`), 기다린 시간 글(`wait_text`·`minutes_since`), 리포트 할 일을 이슈별로
붙이는 정렬(`group_todos`), 「내 차례 이슈」 행과 접는 줄의 수(`mine_issues`)를 낸다. 그림은 이 모듈을 부르는 쪽이
그린다. 다섯 갈래(답 기다림·머지 실패·멈춤·계정·안 본 리포트)의 후보는 `next_action.collect` 가 모은다 — 여기서는
다시 계산하지 않는다."""
import next_action
import sessionlist as sl
import tracker

# 위에서부터 화면 순서다(설계 문서 답: 답 기다림 → 머지 실패 → 멈춤 → 계정 → 리포트 할 일 → 안 본 리포트 → 내 차례 이슈)
KINDS = ("ask", "fail", "stall", "acct", "todo", "rep", "mine")
# 「지금」 전용 갈래(경고·승인 대기, #2349)는 할 일 화면에 없다 — `ORDER` 갈래 이름만 빌린다
NAMES = {**{k: next_action.NAMES[k] for k in next_action.ORDER}, "todo": "리포트 할 일", "mine": "내 차례 이슈"}

# 내 차례 이슈의 사유 → 화면 문구(판단 26). 목록에 없는 사유는 `why` 그대로 보인다.
_SAY = {"위임 처분 요약 대기": "판정할 차례"}
# 정렬 순서 — 판정할 차례, 사람이 띄울 판, 내가 함, 그 밖
_REASON_ORDER = {"위임 처분 요약 대기": 0, "사람이 띄울 판": 1, "내가 함": 2}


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


def group_todos(rows):
    """리포트 할 일을 같은 이슈끼리 붙인다(판단 7). 이슈 순서는 그 이슈의 가장 오래된 `created`(같으면 이슈 번호),
    한 이슈 안은 `created`·`id` 순. 이슈 없는 행(`issue_id` None)도 한 묶음으로 선다."""
    def key(r):
        return (r.get("created") or "", r.get("id") or 0)

    groups = {}
    for r in rows:
        groups.setdefault(r.get("issue_id"), []).append(r)
    ordered = []
    for iid, rs in groups.items():
        rs.sort(key=key)
        ordered.append((key(rs[0])[0], iid is None, iid or 0, rs))
    ordered.sort(key=lambda g: g[:3])
    return [r for g in ordered for r in g[3]]


def mine_issues(conn, *, today=None):
    """내 차례 이슈 행과 접는 줄의 수.

    행은 보관되지 않은 안 끝난 이슈 가운데 위임 처분 요약 대기(판정할 차례)이거나, 칩이 「mine」이고 사유가 「보류」가
    아닌 것이다. **열린 결정이 있는 이슈는 뺀다** — 그 이슈는 답 기다림 갈래 몫이고, 사유 글(결정 제목)이 아니라
    열린 결정 행으로 가른다. 보류는 `hold_n` 으로 접고, 담당이 비어 있는 열린 이슈는 `none_n` 으로 접는다 — 둘 다
    그 줄이 여는 목록(`issues.list_rows` — 예약을 뺀다, 이슈 #20018)과 같은 조회로 센다. `deferred` 는 밀어 둔 열린 결정이다(밀어 둔 시각 순)."""
    import issues as issues_view        # 함수 안 — issues 가 무겁고 순환을 피한다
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
        if why == "위임 처분 요약 대기" or (chip == "mine" and why != "보류"):
            rows.append({"iid": r["id"], "title": r["title"], "why": why,
                         "say": _SAY.get(why, why), "updated": r["updated"], "state": r["state"],
                         "field": fieldstart.is_field(r)})
    rows.sort(key=lambda x: x["updated"] or "", reverse=True)
    rows.sort(key=lambda x: _REASON_ORDER.get(x["why"], 3))
    return {"rows": rows,
            "hold_n": len(issues_view.list_rows(conn, state="hold")[0]),
            "none_n": len(issues_view.list_rows(conn, owner="none", state="open")[0]),
            "deferred": deferred_decisions(conn)}


def deferred_decisions(conn):
    """밀어 둔 열린 결정(밀어 둔 시각 순) — 답 기다림 수에 넣지 않고 접는 줄과 답 기다림 묶음 끝 줄에 선다(판단 14).
    그 이슈가 이미 답 기다림 행이면 빠진다(`deferred_outside`) — 골격은 행을 모르니 이 목록 그대로다."""
    return [dict(r) for r in conn.execute(
        "SELECT id, issue_id AS iid, seq, title, deferred_at FROM issue_decision"
        " WHERE state='open' AND deferred_at IS NOT NULL ORDER BY deferred_at, id")]


def deferred_outside(deferred, ask_iids):
    """밀어 둔 결정 가운데 이슈가 답 기다림 행에 서지 않은 것(순서 그대로). 「지금」 카드와 같은 판정(`flow`)은 밀어 둔
    결정도 열린 결정으로 세어 그 이슈를 답 기다림 행으로 세운다(판단 4) — 그 결정을 끝 줄·접어 둠에 「수에 넣지
    않는다」로 또 말하면 거짓이라 뺀다."""
    ask_iids = set(ask_iids)
    return [d for d in deferred if d.get("iid") not in ask_iids]
