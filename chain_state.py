"""이슈 사슬 상태 판정(이슈 #1947, spec `specs/2026-11-19-chain-state-design.md` 5.1).

열린 이슈 하나가 어느 갈래(`KINDS`)에 있고 자동 재발사가 끊겼는지(B1·B2·B3)를 읽기만 해서 말한다. DB 에 쓰지 않고
git 을 돌리지 않는다. `issues`·`batch`·`flow`·`now_model` 은 이 모듈 머리에서 싣지 않는다 — `pan_check` 가 이 모듈을
싣기 때문이다(순환 방지).

예약(`resv`)과 지난 예약(`past`)은 판 장부와 이슈 행의 날짜에서 계산한다(`reserve`, 이슈 #20018). 흐름, 지금, 머리 줄, 계보 카드, `watchdog chain`
이 같은 말을 쓰게 갈래의 낱말도 여기서 낸다 — `kind_of` 의 `word`·`short` 와 `row_text`.

`live` 는 산 세션이 있는 이슈 번호 집합이다. **None 은 「레지스트리를 못 읽었다」** — 그때 run·broken·past·close 는 판정하지 않고
(거짓 끊김 방지) why 끝에 「· 세션 확인 불가」를 붙인다. 빈 집합은 「읽었고 산 것이 없다」다."""
import contextlib
import dataclasses
import datetime as _dt
import glob as _glob
import os
import re

import condwake
import config
import movedrow
import pan_check
import pan_ledger
import repos
import reserve
import sessguard
import sessionlist
import tracker
import workledger
import workspan
from chain_words import KIND_RANK, ROLE_WORD, UNKNOWN_LINE, clock_text  # noqa: F401 — 화면·API 가 chain_state.<이름> 으로 읽는다

KINDS = ("ask", "run", "merge", "dep", "archived", "broken", "held", "wait", "past", "resv", "close", "idle")
# 갈래의 기본 낱말. 화면은 이슈마다 더 정한 `kind_of` 의 `word` 를 쓴다(「예약 12-13」·「띄울 차례」)
KIND_WORD = {"ask": "결정 기다림", "run": "도는 중", "merge": "머지 큐", "dep": "선행 기다림", "archived": "보관",
             "broken": "끊김", "held": "보류", "wait": "예약", "past": "지난 예약", "resv": "예약", "close": "닫을 차례",
             "idle": "대기"}
# 끊김 코드마다 (낱말, 짧은 까닭) — 누가 무엇을 할 차례인지로 부른다. 한 번도 안 돈 이슈에 「끊김」은 거짓이다. {md} 는 끊긴 날
BROKEN_WORD = {"B1": ("띄울 차례", "자동 발사가 막힘"), "B2": ("닫을지 정할 차례", "머지됨 {md}"),
               "B3": ("띄울 차례", "회차가 끊김"), "B4": ("띄울 차례", "{why}")}
LAUNCH_WORD = "띄울 차례"
MANUAL_WORD = "사람이 띄울 판"      # `hold:no-launch` — 세션 목록(`sessionlist._WAIT_WORD`)과 같은 말
NO_LAUNCH_WORDS = (MANUAL_WORD, tracker.COORD_HOLD_WORD)     # `hold:no-launch` 로 서는 두 말 — 뒤는 스스로 승인한 조각(이슈 #20306)

# 화면(계보 카드)과 CLI(`chain_cli`)가 함께 쓰는 문구(ROLE_WORD·UNKNOWN_LINE·KIND_RANK·clock_text)는 `chain_words` 에 있다(#1955).

MISS_MAX = 120
NEXT_SHOWN = 3                     # 열린 구성원마다 「다음」에 싣는 판 수 — `now_model.next_pans` 에 cap 으로 넘긴다
CUT_DAYS = 14                      # B3 — 마지막 회차가 이 창 안이어야 끊김으로 친다
SETTLE_MIN = 30                    # B3·B4 — 기록이 이 분 안에 움직였으면 아직 누가 손대는 중으로 본다(#20017 의 거짓 끊김)
UNKNOWN_NOTE = "세션 확인 불가"
# B1 의 실패 말 — 맨 「실패」 부분 문자열은 쓰지 않는다(#1955). `[머지 수리 보류] … (큐 N · 머지 실패(x))` 처럼 다른 줄 제목이나
# `넘긴 세션 … 정지 예약 실패` 처럼 발사와 무관한 실패가 거짓 끊김을 냈다. 아래는 쓰는 쪽이 발사를 못 했을 때 남기는 말뿐이다 —
# 발사 응답(`launch-blocked:`·`launch-failed:`), push 재개 끔(`batch` 「연속 N회 발사 실패」), 같은 이슈 깨우기(`batch` 「산 세션 …
# 전달 실패」·「세션 확인 실패, 띄우지 않음」). 쓰는 쪽 글자가 바뀌면 `tests/test_chain_state.py` 가 짚는다.
B1_FAIL_WORDS = ("launch-blocked", "launch-failed", "발사 실패", pan_check.DELIVERY_FAIL, "세션 확인 실패")
# 팀 모드 원격 실행기의 발사 실패(`dispatch._log_launch_failure` 의 `[발사 실패] 일 #N · 실행기 X — <사유>`, #1957) — 사유는
# 실행기 거절 풀이(`dispatch.refusal_text`)나 예외 원문이라 위 실패 말이 거의 없다. 이 머리로 시작하는 줄은 말과 상관없이 센다.
B1_TEAM_LAUNCH_HEAD = "[발사 실패] 일 #"
# 머지 워커의 대기 후속 요약(`merge_worker._resume_waiters` 의 `[머지 재개 실패] 대기 후속 N건 발사 — #Y launch-blocked: …`, #1957)은
# 머지된 이슈 X 로그에 남지만 실패한 것은 남(#Y)이다 — 세면 X 가 거짓 끊김이 된다. 그 실패는 Y 로그에 `batch.resume_on_merge` 가
# 따로 남기고(`[머지 재개 실패] #X … — launch-blocked: …`), X 자신의 깨우기 결과도 `batch.SELF_RESUME_TAG` 줄로 따로 남는다.
B1_OTHERS_SUMMARY = re.compile(r"\[머지 재개 실패\] 대기 후속 \d+건 발사 — ")
WAIT_TAGS = {"wait:merge": "머지", "wait:push": "push", "wait:slot": "자리", "wait:acct": "계정 여유", "wait:api": "API 자리",
             "wait:pc": "다른 PC"}
# 계정 여유가 지금 막는 것이라 먼저다(이슈 #20259) — 맡긴 회차는 `wait:merge` 와 함께 붙는다
WAIT_WORD = {"wait:acct": "예약 · 계정 여유가 돌아오면", "wait:api": "예약 · API 자리가 나면", "wait:pc": "다른 PC 대기",
             "wait:push": "예약 · 다음 push 뒤", "wait:merge": "예약 · 머지되면", "wait:slot": "예약 · 자리가 나면"}
NOW_WAITS = {"wait:acct", "wait:api", "wait:pc"}        # 회차를 지금 막고 있어 맡긴 것 — 날짜와 다른 사건보다 먼저 말한다
# 머지 대기의 사건 이름 — `issues` 의 것과 같은 글자(싣지 않으려고 사본을 두고 시험이 잰다). 셋 가운데 가장 최근 것이 지금 뜻이다
SELF_WAIT_EV, SELF_WOKEN_EV, CONFLICT_WAIT_EV = "self_merge_wait", "self_merge_woken", "conflict_merge_wait"
MERGE_WORD = {"waiting": "대기", "approved": "승인", "running": "게이트 중"}
B2_STATES = ("open", "doing", "hold")
B1_WHY = "자동 발사가 막힌 뒤 아무도 안 띄움"
B3_WHY = "마지막 회차가 끊김으로 끝남"
B4_MERGE, B4_SLOT = "기다리던 머지가 안 옴", "기다리던 자리가 안 옴"
B4_LANDED = "기다리던 머지는 들어갔다"        # 들어간 뒤 사람이 앞 이슈를 뺐다(이슈 #20795) — 깨울 것이 없기는 같다
# 담당이 빈 팀 이슈의 기다림(이슈 #20113) — 기다리던 사건이 와도 어느 PC 도 깨우지 않는다(「자동 일은 내 담당만」). 사건이 끝났으면
# 「머지가 안 옴」 대신 이 까닭의 B4 이고(#2445), 아직 올 수 있으면 예약인 채 이 까닭을 단다 — 머지 전에 띄우라고 하지 않는다
B4_UNASSIGNED = "담당이 비어 자동으로 안 뜬다"
B4_UNASSIGNED_MISS = "담당이 빈 팀 이슈는 어느 PC 도 자동으로 깨우지 않는다 — 담당을 넣고 띄워라"
# 「기다리던 머지가 안 옴」 뒤에 잇는 기다린 머지의 지금(이슈 #20094) — 머지 요청의 마지막 상태. B4 는 열린 요청이 없을 때만 서므로
# 열린 상태(대기·승인·게이트 중)는 여기 오지 않는다. 요청이 한 번도 없었으면 None 이다
B4_MERGE_STATE = {"merged": "머지됨", "failed": "머지 실패", "canceled": "머지 취소", None: "머지 요청 없음"}
B4_OWN = "이 이슈 {state}"
B4_OWN_FAILED = f"{B4_MERGE} · {B4_OWN.format(state=B4_MERGE_STATE['failed'])}"      # 흐름이 머지 실패와 같은 일로 친다(#20141)
B4_MANY = "{first} 외 {n}"             # 기다린 이슈가 여럿이면 첫 하나와 나머지 수
_UNSET = object()                  # build·open_chains 의 live 기본값 — 생략하면 레지스트리를 직접 읽는다. 명시 None 은 「모름」
HANDOFF_READ = "HANDOFF.md 부터 읽기 → "
HANDOFF_DIRS = (".worktrees", os.path.join(".claude", "worktrees"))
LAUNCH_AGAIN = "다음 회차 띄우기 (issue-launch {n})"
LAUNCH_FIRST = "첫 회차 띄우기 (issue-launch {n})"
RESTART_B1 = "막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch {n})"
RESTART_B2 = '결과 리포트 뒤 닫기 (issue-close {n} "<요약>" --end 완료) — 다음 판이 있으면 닫기가 이어 띄운다'
RESTART_CLOSE = '닫기 (issue-close {n} "<요약>" --end 완료)'


def live_ids(conn, ids):
    """산 세션이 있는 이슈 번호 집합 — 레지스트리를 한 번 읽는다. 못 읽으면 None."""
    try:
        rows = sessguard.registry_rows()
    except sessguard.RegistryError:
        return None
    return {i for i in ids if sessguard.live_bound(conn, i, rows)}


def _clip(text, n=MISS_MAX):
    t = (text or "").replace("\n", " ").strip()
    return t if len(t) <= n else t[:n] + "…"


def _tags(row):
    return [t for t in (row.get("tags") or "").split(",") if t]


def _sessions(conn, iid):
    return conn.execute("SELECT bg_id, claude_sid, created, pc, moved_at, moved_to FROM issue_session WHERE issue_id=? ORDER BY created, id",
                        (iid,)).fetchall()


def _stamp(d):
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def _b1(conn, row, resv):
    """발사 실패 뒤 재발사 없음 — 실패 줄 L 의 본문(`miss`)과 시각. 실패 뒤에 예약을 잡았으면 그 예약이 다음 발사라 끊김이
    아니고, 그 예약을 취소했으면 사람이 띄울 판이다."""
    iid, last = row["id"], None
    for lg in conn.execute("SELECT id, at, text FROM issue_log WHERE issue_id=? ORDER BY at, id", (iid,)):
        text = lg["text"] or ""
        head = next((h for h in pan_check.LAUNCH_MISS_HEADS if text.startswith(h)), None)
        if head is None or B1_OTHERS_SUMMARY.match(text):
            continue
        body = text[len(head):]               # 머리 이름(「[발사 실패]」)의 「실패」는 세지 않는다
        if (text.startswith(B1_TEAM_LAUNCH_HEAD) or any(w in body for w in B1_FAIL_WORDS)
                or ("launch-skipped" in body and pan_check.CHAIN_BACKSTOP in body)):
            last = (lg["at"], text, lg["id"])
    if last is None or pan_check.session_after(conn, iid, last[0]):
        return None
    if resv is not None and reserve.made_after(conn, iid, last[0], last[2]):
        return None
    if tracker.NO_LAUNCH_TAG in _tags(row) and (reserve.canceled_after(conn, iid, last[0], last[2])
                                                or repos.kept_card(conn, iid) is not None):       # 저장소를 안 고르기로 했다(이슈 #20596)
        return None
    return {"code": "B1", "why": B1_WHY, "miss": _clip(last[1]), "at": last[0]}


def _b2(conn, row):
    """머지는 착지했는데 이슈가 열린 채 — 가장 최근 머지 요청이 merged 이고 그 뒤 세션도 열린 요청도 없다."""
    iid = row["id"]
    if row.get("state") not in B2_STATES:
        return None
    reqs = tracker.merge_reqs_for(conn, iid)
    if not reqs or reqs[-1]["state"] != "merged" or any(r["state"] in tracker.MERGE_OPEN_STATES for r in reqs):
        return None
    pans = pan_ledger.parse_ledger(row.get("body") or "")
    if pans and pan_ledger.unfinished(pans):     # 다음 판 대기는 pan_check a·b 몫
        return None
    req = reqs[-1]
    if pan_check.session_after(conn, iid, req["updated"]):
        return None
    return {"code": "B2", "why": f"머지 {req['id']} 착지 뒤 닫히지 않음",
            "miss": f"머지 요청 {req['id']} 착지 {req['updated'][:16].replace('T', ' ')} · 뒤 세션 없음",
            "at": req["updated"]}


def _b3(conn, row, live, now):
    """마지막 회차가 작업 중에 사라졌다 — 산 세션이 없고 잡 상태가 끊김 꼴이며 14일 안. 잡 폴더가 없거나 state.json 이 깨졌거나
    잡 기록이 `SETTLE_MIN` 분 안에 움직였으면 끊김이 아니다. `bg` 는 그 잡, `last` 는 잡 기록이 마지막으로 움직인 때(기록에
    시각이 없으면 띄운 때)다 — 폰 알림(`batch.alert_cut_rounds`)이 읽는다. 다른 PC 로 옮겨 간 회차(이슈 #20676)는 끊긴 것이 아니라 새 회차를
    기다리는 것이고, 닿지 않는 PC 의 회차는 도는지 모른다."""
    iid = row["id"]
    if iid in live:
        return None
    sess = _sessions(conn, iid)
    if not sess:
        return None
    bg, at = sess[-1]["bg_id"], sess[-1]["created"]
    if not bg or at < _stamp(now - _dt.timedelta(days=CUT_DAYS)):
        return None
    if movedrow.left(sess[-1], movedrow.gone(sess)) or sessguard.lost_why(sess[-1]["pc"]):
        return None
    job = sessionlist.job_state(bg)
    if job is None or job == sessionlist.JOB_BROKEN:     # 폴더 없음·깨진 state.json 은 거짓 경보가 더 비싸다
        return None
    if sessionlist.ended_shape(job) != sessionlist.ENDED_CUT:
        return None
    moved = [d for d in (sessionlist.utc_to_kst(z) for z in (job.get("updatedAt"), sessionlist.timeline_last(bg)[0])) if d]
    if any(d >= now - _dt.timedelta(minutes=SETTLE_MIN) for d in moved):
        return None
    return {"code": "B3", "why": B3_WHY, "miss": f"잡 {bg[:8]} 작업 중에 사라짐", "at": at,
            "bg": bg, "last": _stamp(max(moved)) if moved else at}


def _awaited(conn, iid, ev):
    """마지막 머지 대기 사건이 `ev` 면 그것이 기다리는 머지 요청 번호(모르면 0), 아니면 None — `issues._last_merge_wait` 와 같은
    잣대다. 태그 `wait:merge` 하나를 자기 머지 대기와 `merge-request --wait`(이슈 #2360)가 같이 쓴다. 태그가 있을 때만 부른다."""
    r = conn.execute("SELECT kind, detail FROM session_event WHERE issue_id=? AND kind IN (?,?,?) ORDER BY id DESC LIMIT 1",
                     (iid, SELF_WAIT_EV, SELF_WOKEN_EV, CONFLICT_WAIT_EV)).fetchone()
    if r is None or r["kind"] != ev:
        return None
    return int(r["detail"]) if (r["detail"] or "").isdecimal() else 0


def _self_awaited(conn, iid):
    """자기 머지를 기다리면 그 머지 요청 번호(모르면 0), 아니면 None(`issues.self_merge_waiting`)."""
    return _awaited(conn, iid, SELF_WAIT_EV)


def _merge_targets(conn, row):
    """남의 머지를 기다리는 이슈의 대상(확정 선행과 부모, `batch.merge_waiters` 와 같다) — [(번호, 아직 머지할 수 있나, 마지막 움직임)].
    열린 이슈는 이미 착지했어도 다시 머지할 수 있다. 지워진 대상은 안 센다."""
    return [(i, alive, at) for i, alive, at, _last in _merge_targets_full(conn, row)]


def _merge_targets_full(conn, row):
    """`_merge_targets` 에 대상마다 마지막 머지 요청 상태(없으면 None)를 더한 것 — 「기다리던 머지가 안 옴」 꼬리(#20094)가 읽는다."""
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    return [(r["id"], r["state"] != "done" or bool(r["open_n"]), max(r["done_at"] or "", r["moved"] or ""), r["last_m"])
            for r in conn.execute(
                "SELECT t.id, t.state, t.done_at, MAX(m.updated) AS moved, "
                "(SELECT state FROM merge_request WHERE issue_id=t.id ORDER BY id DESC LIMIT 1) AS last_m, "
                f"COALESCE(SUM(m.state IN ({marks})), 0) AS open_n "
                "FROM issue_task t LEFT JOIN merge_request m ON m.issue_id=t.id "
                "WHERE t.id=? OR t.id IN (SELECT dep_id FROM issue_dep WHERE issue_id=? AND proposed=0) "
                "GROUP BY t.id ORDER BY t.id", (*tracker.MERGE_OPEN_STATES, row.get("parent_id"), row["id"]))]


def _wait_info(conn, row, tags):
    """사건 예약이 무엇을 기다리나 — {"tag", "ids"}. `ids` 는 아직 머지할 수 있는 대상 번호(자기 머지·push·자리는 [])."""
    tag = next(t for t in WAIT_WORD if t in tags)           # 계정 여유가 지금 막는 것이고, 그다음 push 가 가장 늦은 사건이라 먼저다
    ids = []
    if tag == "wait:merge" and _self_awaited(conn, row["id"]) is None:
        ids = [i for i, alive, _at in _merge_targets(conn, row) if alive]
        # `merge-request --wait` 로 건 요청이 열려 있으면 그 착지만 깨운다(`batch._awaits_other`)
        req = tracker.merge_req(conn, _awaited(conn, row["id"], CONFLICT_WAIT_EV) or 0)
        if req is not None and req["state"] in tracker.MERGE_OPEN_STATES and req["issue_id"] in ids:
            ids = [req["issue_id"]]
    return {"tag": tag, "ids": ids}


def _state_word(state):
    return B4_MERGE_STATE.get(state, state or B4_MERGE_STATE[None])


def _merge_gone(conn, row):
    """기다리던 머지가 더는 안 오나 — 오면 None, 안 오면 (기록 글, 마지막 움직임, 꼬리, 번호 목록). 열린 자기 머지는 `kind_of` 가 먼저
    본다. 꼬리는 「기다리던 머지가 안 옴」 뒤에 잇는 짧은 글(「#2442 머지됨」·「#2442 머지됨 외 2」·「이 이슈 머지 실패」, #20094)이고
    번호 목록은 그 꼬리가 가리키는 이슈다(화면이 링크로 바꾼다). 기다린 대상은 모두 안 온 것이다 — 하나라도 올 수 있으면 None 이다."""
    rid = _self_awaited(conn, row["id"])
    if rid is not None:
        req = tracker.merge_req(conn, rid) if rid else None
        if req is None:
            return f"기다리던 머지 요청 {rid or '?'} 이 없다", "", B4_OWN.format(state=B4_MERGE_STATE[None]), []
        marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
        if conn.execute(f"SELECT 1 FROM merge_request WHERE repo=? AND branch=? AND state IN ({marks}) LIMIT 1",
                        (req["repo"], req["branch"], *tracker.MERGE_OPEN_STATES)).fetchone():
            return None                      # 수리 세션이 같은 브랜치를 다시 올렸다(다른 이슈 이름일 수 있다)
        return f"기다리던 머지 요청 {rid} {req['state']}", req["updated"], B4_OWN.format(state=_state_word(req["state"])), []
    targets = _merge_targets_full(conn, row)
    if any(alive for _i, alive, _at, _m in targets):
        return None
    if not targets:
        return "머지를 기다릴 선행도 부모도 없다", "", "", []
    ids = [i for i, _a, _at, _m in targets]
    first = f"#{ids[0]} {_state_word(targets[0][3])}"
    tail = first if len(ids) == 1 else B4_MANY.format(first=first, n=len(ids) - 1)
    return (" ".join(f"#{i}" for i in ids) + " 닫힘 · 열린 머지 요청 없음", max(at for _i, _a, at, _m in targets), tail, ids)


def _landed(conn, row):
    """`merge-request --wait` 로 기다린 요청이나 그 이슈가 뒤에 다시 올린 요청이 들어갔나 — 선행이 이미 빠진 이슈에 묻는다."""
    rid = _awaited(conn, row["id"], CONFLICT_WAIT_EV)
    return bool(rid) and conn.execute("SELECT 1 FROM merge_request WHERE state='merged' AND id>=? AND issue_id="
                                      "(SELECT issue_id FROM merge_request WHERE id=?) LIMIT 1", (rid, rid)).fetchone() is not None


def _slot_gone(conn, row, tags):
    """판 밖 발사 자리 대기의 조건이 깨졌나(`batch.slot_waiters` 와 같은 잣대) — 깨지면 자리가 나도 안 뜬다."""
    if (row.get("state") == "open" and row.get("size") == "S" and not row.get("owner") and not row.get("is_req")
            and set(tracker.SPAWN_TAGS) & set(tags) and not _sessions(conn, row["id"])):
        return None
    return "바로 띄우기 자리 대기 조건이 깨졌다(열림·크기 S·담당 없음·세션 없음)", "", "", []


def _waits_gone(conn, row):
    """기다리던 사건이 모두 사라졌거나 이미 끝났으면 (까닭, 기록 글 목록, 마지막 움직임, 기다린 이슈 번호), 하나라도 올 수 있으면 None.
    까닭은 첫 기다림의 낱말에 그 꼬리를 잇는다(「기다리던 머지가 안 옴 · #2442 머지됨」, #20094 — 자리 기다림은 기다린 이슈가 없어
    낱말뿐이다). push 는 판정에 git 이 들어 안 본다 — 세 번 실패하면 태그가 떨어져 B1 로 드러난다."""
    tags = _tags(row)
    waits = [t for t in tags if t in WAIT_TAGS]
    if not waits or "wait:push" in waits:
        return None
    if NOW_WAITS & set(waits):              # 여유도 PC 도 언젠가 돌아온다 — 끊김이 아니다(이슈 #20259·#20676)
        return None
    why, notes, moved, ids = "", [], row.get("updated") or "", []
    for t in waits:
        got = _merge_gone(conn, row) if t == "wait:merge" else _slot_gone(conn, row, tags)
        if got is None:
            return None
        if not why:
            head = B4_SLOT if t != "wait:merge" else B4_LANDED if not (got[2] or got[3]) and _landed(conn, row) else B4_MERGE
            why = head + (f" · {got[2]}" if got[2] else "")
            ids = got[3]
        notes.append(got[0])
        moved = max(moved, got[1])
    return why, notes, moved, ids


def _b4(conn, row, now):
    """기다리던 사건이 오지 않아 깨울 것이 없다(이슈 #20018). 방금 움직인 것은 깨우기·수리가 아직 손대는 중일 수 있어 `SETTLE_MIN`
    분을 둔다(등록과 선행 반영도 HTTP 두 번이라 갓 만든 이슈는 잠깐 대상이 없다). 날짜 예약이 있으면 부르지 않는다."""
    gone = _waits_gone(conn, row)
    if gone is None:
        return None
    why, notes, moved, ids = gone
    if moved >= _stamp(now - _dt.timedelta(minutes=SETTLE_MIN)):
        return None
    if tracker.unassigned_team(conn, row["id"]):
        return {"code": "B4", "why": B4_UNASSIGNED, "miss": B4_UNASSIGNED_MISS, "at": moved, "ids": [], "unassigned": True}
    return {"code": "B4", "why": why, "miss": _clip(" · ".join(notes)), "at": moved, "ids": ids}


def ref_ids(kind):
    """`kind_of` 결과의 글이 가리키는 이슈 번호 — 화면이 `ui.link_refs` 의 `known_ids` 로 넘겨 그 번호만 링크한다(#20094). 기다리던
    머지가 안 온 끊김(B4)의 기다린 이슈뿐이고, 없으면 빈 목록(아무것도 링크하지 않는다)."""
    return list(((kind or {}).get("broken") or {}).get("ids") or [])


def manual_mine(conn, row):
    """「사람이 띄울 판」(`hold:no-launch`)이 내 차례인가(이슈 #20579, 결정 20579.1) — 사람이 안 띄우면 아무도 안 띄우는 이슈라 그렇다.
    일부러 미룬 넷은 아니다: 세션이 「등록만」 해 두고 아직 판정 안 한 것(`위임대기`, 담당 빔 — 할 일의 「판정할 차례」가 맡는다), 이슈 조정자가 띄울 조각, 사람이
    예약을 취소한 것, 저장소 카드에 저장소를 고르지 않고 답한 것(이슈 #20596). 이슈 목록·메뉴 수(`kind_of` 의 `mine`)와 할 일(`todos_model.mine_issues`)이 이 하나를 읽는다. 결정·산 세션·머지·
    선행이 먼저인 것은 부르는 쪽(`kind_of` 의 차례)이 가른다."""
    tags = _tags(row)
    if tracker.DISPOSE_HOLD_TAG in tags and (not row.get("owner") or tracker.coord_held(row)):
        return False
    return (tracker.NO_LAUNCH_TAG in tags
            and not reserve.canceled_since_run(conn, row["id"])
            and repos.kept_card(conn, row["id"]) is None)


def is_mine(turn):
    """갈래가 사람이 움직일 「사람이 띄울 판」인가 — `kind_of` 결과의 `mine`. 갈래가 없으면(None·{}) 거짓이다."""
    return bool((turn or {}).get("mine"))


def _human_hold(conn, row):
    """사람이 세운 보류인가 — 판 2 앞의 기계가 세운 기다림 보류(`pan_ledger.wait_hold_is_ours`)는 아니다."""
    return row.get("state") == "hold" and not pan_ledger.wait_hold_is_ours(conn, row["id"])


def broken_reason(conn, row, *, live, today=None):
    """B1~B4 중 먼저 맞는 것 — {"code","why","miss","at"}, 없으면 None. `live` 가 None 이거나 사람이 보류했으면 판정하지 않는다(멈춘
    것은 끊긴 것이 아니다). 예약이 있으면 B1 만 본다(다음 발사가 정해진 이슈는 머지 뒤나 끊긴 회차 뒤에 안 떠도 끊김이 아니다)."""
    if live is None or row.get("state") == "done" or _human_hold(conn, row):
        return None
    now, resv = _dt.datetime.now(), reserve.of(conn, row, today)
    b1 = _b1(conn, row, resv)
    if b1 or resv is not None:
        return b1
    return _b4(conn, row, now) or _b2(conn, row) or _b3(conn, row, live, now)


def _days_since(stamp, now):
    try:
        return max((now - _dt.datetime.fromisoformat(stamp)).days, 0)
    except (TypeError, ValueError):
        return 0


def kind_of(conn, row, *, live, today=None):
    """갈래 판정 — `specs/2026-12-07-reserve-diagnose-design.md` 3절 표의 순서, 먼저 맞는 줄이 이긴다. 자동 발사 문
    (`launchgate`)과 같은 말을 해야 한다 — 화면이 「다음 push 뒤」라는데 문이 날짜까지 막으면 사람은 안 올 것을 기다린다.

    {"kind","word","short","why","miss","broken","resv"}. `word` 는 화면 낱말(「예약 12-13」·「띄울 차례」), `short` 는 목록 행에서 그 뒤에
    잇는 짧은 까닭(없으면 "", `row_text` 가 잇는다), `why` 는 계보 카드와 CLI 의 까닭 글이다. `broken` 은 kind 가 broken·archived·
    close 일 때만 찬다(뒤 둘은 끊김 흔적). `resv` 는 이 이슈의 예약(`reserve.Resv`)이거나 None 이고 **갈래와 상관없이** 실린다 —
    예약으로 부를지는 `kind` 로 정한다. `waits_on` 은 앞날 예약의 조건 글에 적힌 깨울 대상 가운데 아직
    안 온 것(「#20485 판 3 착지 기다림」, 없으면 "", 이슈 #20537)이고 `left` 는 그 재료(`condwake.left`, `{"failed", "wait"}`)다. `waits_on` 이 있으면 예약의 `short` 도 조건 글 대신 이것이다(전문은 `why`). dep 이면 미완 선행 번호 목록 `deps` 가(`build` 가 선행을 다시 묻지 않게, #1955), wait 이면
    기다리는 것 `wait`(`_wait_info`)가, 사람이 띄울 판이면 내 차례인가 `mine`(`manual_mine`)이, idle 이면 돈 회차 수 `ran`(세션을 못 읽었으면 0 — 끝났다고 하지 않는다)이 더 든다."""
    iid = row["id"]
    today = today or tracker.today_str()
    note = f" · {UNKNOWN_NOTE}" if live is None else ""
    is_live = live is not None and iid in live
    judge = live is not None and row.get("state") != "done"
    resv = reserve.of(conn, row, today)
    left = condwake.left(conn, resv.cond) if resv is not None and not resv.past else (None, [])
    on = condwake.left_text(*left)
    resv_short = on or (condwake.strip(reserve.tail(resv)) if resv is not None else "")      # 기계가 읽는 표지는 행 글에 안 싣는다

    def out(kind, why, miss="", broken=None, word="", short=""):
        return {"kind": kind, "word": word or KIND_WORD[kind], "short": short, "why": why + note, "miss": miss,
                "broken": broken, "resv": resv, "waits_on": on,
                # 이 dict 는 JSON 으로도 나간다 — `Target` 대신 (갈래, 번호, 판)
                "left": {"failed": left[0] and dataclasses.astuple(left[0]), "wait": [dataclasses.astuple(t) for t in left[1]]}}

    def out_broken(b):
        word, short = BROKEN_WORD[b["code"]]
        return out("broken", b["why"], b["miss"], b, word, short.format(md=b["at"][5:10], why=b["why"]))

    # 1 ask
    decs = tracker.unanswered_decisions(conn, iid)
    if decs:
        why = f"결정 {iid}.{decs[0]['seq']} 답 기다림" + (f" 외 {len(decs) - 1}건" if len(decs) > 1 else "")
        return out("ask", why + (" · 세션 살아 있음" if is_live else ""))
    # 2 run
    if is_live:
        bgs = [s["bg_id"] for s in _sessions(conn, iid) if s["bg_id"]]
        return out("run", f"세션 {bgs[-1][:8]} 도는 중" if bgs else "세션 도는 중")
    # 3 merge
    opened = [r for r in tracker.merge_reqs_for(conn, iid) if r["state"] in tracker.MERGE_OPEN_STATES]
    if opened:
        return out("merge", f"머지 큐 {opened[-1]['id']} {MERGE_WORD.get(opened[-1]['state'], opened[-1]['state'])}")
    # 4 dep
    deps = tracker.open_blockers_map(conn, [iid]).get(iid) or []
    if deps:
        said = "선행 " + ", ".join(f"#{d}" for d in deps) + " 기다림"
        if any(t in WAIT_TAGS for t in _tags(row)) and tracker.unassigned_team(conn, iid):
            # 선행은 머지된 뒤에도 열려 있을 수 있다(판이 남은 이슈) — 선행만 탓하면 빈 담당이 또 숨는다(이슈 #20113)
            return dict(out("dep", f"{said} · {B4_UNASSIGNED}", short=B4_UNASSIGNED), deps=deps, unassigned=True)
        return dict(out("dep", said), deps=deps)
    # 5 archived
    until = row.get("archived_until") or ""
    if until > today:
        br = broken_reason(conn, row, live=live, today=today)
        return out("archived", f"{until[5:]} 까지 보관", br["miss"] if br else "", br)
    tags = _tags(row)
    waits = [t for t in tags if t in WAIT_TAGS]
    # 6 held (사람 보류) — 날짜나 사건을 기다리던 이슈면 그 예약은 보류를 풀 때까지 멈춘다
    if _human_hold(conn, row):
        paused = reserve.of_row(row, today)
        what = paused.at[5:] if paused else "·".join(WAIT_TAGS[t] for t in waits)
        short = f"{what} 예약 멈춤" if what else ""
        return out("held", "보류" + (f" · {short}" if short else ""), short=short)
    # 7 broken B1
    b1 = _b1(conn, row, resv) if judge else None
    if b1:
        return out_broken(b1)
    # 8 held (태그)
    if tracker.NO_LAUNCH_TAG in tags and tracker.coord_held(row):     # 스스로 승인한 조각 — 사람이 띄울 판이 아니다(이슈 #20306)
        return out("held", "위임대기가 풀리면 이슈 조정자가 띄운다", word=tracker.COORD_HOLD_WORD)
    if tracker.NO_LAUNCH_TAG in tags:
        # 누가 단 표식이든 맞는 말 — 가르는 것은 `diagnose.mark_by` 다. `mine` 이면 이슈 목록이 「내 차례」에 세운다(이슈 #20579)
        return dict(out("held", "띄울 때까지 안 뜬다", word=MANUAL_WORD), mine=manual_mine(conn, row))
    # 9 wait — 앞날 예약이 있으면 문이 push·남의 머지·자리를 날짜까지 막는다. 자기 머지를 기다린다고 건 것만 예약을 이기므로, 그
    # 머지가 아직 올 수 있을 때만 wait 이고 아니면 날짜(11)다. 지난 예약은 사건을 안 막는다. 기다리던 것이 더는 안 오면 broken
    # B4 인데, 날짜가 있으면 다음에 뜨는 때가 그 날짜라 아래 10·11 이 받는다
    # 계정 여유 대기는 날짜보다 앞이다 — 계정 여유 예약을 건 장부 이슈와, 그날이 와 미뤄진 날짜 예약(이슈 #20485 3-2)
    if waits and resv is not None and not resv.past:
        own = "wait:merge" in waits and _self_awaited(conn, iid) is not None and _merge_gone(conn, row) is None
        waits = [t for t in waits if t in NOW_WAITS] or (["wait:merge"] if own else [])    # 앞의 것이 지금 막는 것이다
    if waits and not (resv is not None and _waits_gone(conn, row)):
        b4 = _b4(conn, row, _dt.datetime.now()) if judge else None
        if b4:
            return out_broken(b4)
        info = _wait_info(conn, row, waits)
        word = (f"예약 · {', '.join(f'#{i}' for i in info['ids'])} 머지되면" if info["ids"] else WAIT_WORD[info["tag"]])
        days = _days_since(row.get("updated"), _dt.datetime.now())
        said = "·".join(WAIT_TAGS[t] for t in waits)
        if tracker.unassigned_team(conn, iid):
            return dict(out("wait", f"{said} 기다림 · {B4_UNASSIGNED}", word=word, short=B4_UNASSIGNED), wait=info, unassigned=True)
        return dict(out("wait", f"{said} 기다림 · 태그 뒤 갱신 {days}일", word=word), wait=info)
    # 10 past · 11 resv — 산 세션이 있는지 모르면 지난 예약이라고도 예약이라고도 하지 않는다
    if resv is not None and (judge or not resv.past):
        src = f"판 {resv.pan}/{resv.n}" if resv.pan else reserve.ROW_DATE
        return out("past" if resv.past else "resv", " · ".join(x for x in (src, _clip(reserve.tail(resv))) if x),
                   word=reserve.word(resv, today), short=resv_short)
    if judge:
        # 12 close
        body = row.get("body") or ""
        pans = pan_ledger.parse_ledger(body) if pan_ledger.BEGIN in body else None
        b = _b2(conn, row) or _b3(conn, row, live, _dt.datetime.now())
        if pans and not pan_ledger.unfinished(pans):
            said = f"{len(pans)}판 모두 끝남"
            return out("close", said, broken=b, short=said)
        # 13 broken B2·B3
        if b:
            return out_broken(b)
    # 옛 기다림 보류인데 장부에 기다림이 없다 — 사람이 세운 것은 아니지만 문이 안 띄운다
    if row.get("state") == "hold" and resv is None:
        return out("held", "보류")
    # 14 idle — 세션이 살았는지 모르면 띄울 차례라고 하지 않는다
    ran = len(_sessions(conn, iid))
    word, short = round_end(ran) if ran and judge else ("", "")
    return dict(out("idle", "세션 끝남 · 다음 회차 없음" if ran else "아직 안 띄움", word=word, short=short),
                ran=ran if judge else 0)


def round_end(ran):
    """회차가 보통으로 끝난 진행 이슈를 부르는 말(결정 20018.5) — (낱말, 짧은 까닭). 상세 머리 줄과 진단(`diagnose`)이 같이 읽고, 목록은 낱말을 층
    이름(`flow.VERDICTS`)으로 쓴다."""
    return LAUNCH_WORD, f"{ran}회차 끝남"


def round_ended(kind):
    """회차가 보통으로 끝나 사람이 띄울 차례인 갈래인가(결정 20018.5) — 저장된 상태(진행) 대신 `round_end` 의 말로 부른다."""
    return (kind or {}).get("kind") == "idle" and kind.get("word") == LAUNCH_WORD


def row_text(kind):
    """`kind_of` 결과 → 목록 행 글 한 줄(「예약 12-13 · 뜨면 먼저: …」·「띄울 차례 · 자동 발사가 막힘」)."""
    return kind["word"] + (f" · {kind['short']}" if kind["short"] else "")


# ------------------------------------------------------------ 사슬 결과

def restart_text(kind, iid, *, had_session, handoff):
    """다시 시작할 지점 한 줄(spec 5.1 「재개 지점」). `kind` 는 `kind_of` 결과(dep 은 `deps` 번호 목록이 더 든다).
    사람이 할 일이 없는 갈래(wait·resv·merge·run·held)는 빈 글이고, 그때는 HANDOFF 안내도 붙이지 않는다."""
    k = kind.get("kind")
    code = (kind.get("broken") or {}).get("code")
    launch = (LAUNCH_AGAIN if had_session else LAUNCH_FIRST).format(n=iid)
    if kind.get("unassigned"):               # 선행·사건을 기다리는 빈 담당 — 풀리는 자리는 담당이다(이슈 #20113)
        text = f"담당 넣기 (issue set {iid} --assignee <아이디>)"
    elif k == "broken":
        text = {"B1": RESTART_B1, "B2": RESTART_B2}[code].format(n=iid) if code in ("B1", "B2") else launch
    elif k in ("idle", "past"):
        text = launch
    elif k == "close":
        text = RESTART_CLOSE.format(n=iid)
    elif k == "ask":
        text = "결정에 답하기"
    elif k == "dep":
        deps = kind.get("deps") or []
        text = f"선행 #{deps[0]} 끝내기" if deps else "선행 끝내기"
    elif k == "archived":
        text = "보관 해제 뒤 다시 고르기"
    else:
        text = ""
    return HANDOFF_READ + text if handoff and text else text


def find_handoff(iid):
    """이슈 `iid` 의 HANDOFF.md 절대경로, 없으면 ''. 등록된 저장소마다 워크트리 자리 아래 `i<N>*` 폴더를 파일 glob 으로만
    찾는다(git 을 돌리지 않는다 — `links.branch_of_issue` 는 쓰지 않는다). 폴더 이름 규칙은 `workledger.issue_of_folder`.
    이 PC 에 없고 다른 PC 의 워크트리에 있으면 `<PC>:<절대경로>` 다(이슈 #20676). 모르는 것은 '' 이고 그때의 까닭은 `far_handoff` 가 준다."""
    return _handoff_here(iid) or far_handoff(iid)[0]


def far_handoff(iid, rounds=None, pc=None, wait=0.0):
    """다른 PC(`pc` 를 주면 그 PC)의 이 이슈 워크트리에 있는 인계문 → (`<PC>:<절대경로>`, 글, 까닭). 없으면 셋 다 '' 다. 경로 없이
    까닭만 있으면 있는지 모르는 것이고, 경로와 함께 있으면 지금 못 읽어 앞서 읽은 것이다. 읽은 적이 없을 때만 `wait` 초까지 기다린다. `rounds` 는 이 이슈의
    세션 행(`_sessions`)이다(안 주면 읽는다) — 세션이 돈 PC 의 워크트리 목록을 모르면 「없다」가 아니다. 이슈를 옮겨 떠난 PC 의 것은 옛 인계문이라 안 읽는다."""
    far = workledger.far_trees()
    if not far.trees and not far.lost and not pc:
        return "", "", ""
    import livediff
    import wtread
    if rounds is None and not pc:
        with contextlib.closing(tracker.connect()) as conn:
            rounds = _sessions(conn, iid)
    ran, old_homes = movedrow.homes(rounds or ())
    ran -= {""}
    whys = [workledger.far_lost(pc)] if pc else [why for name, why in far.lost.items() if ran and (name in ran or not name)]
    whys = [w for w in whys if w]
    for wt in workledger.far_folders(iid, pc):
        if not pc and wt.pc in old_homes:
            continue
        try:
            got, old, _away = workledger.ledger_of(wt, wait)
        except livediff.Unknown as e:
            whys.append(f"{wt.slug}: {e}")
            continue
        if got["handoff"] is not None:
            return f"{wt.key}/{wtread.HANDOFF}", got["handoff"], old
        if wtread.HANDOFF in got["bad"]:
            whys.append(f"{wt.slug}: {wtread.HANDOFF} 를 못 읽었다")
    return "", "", " · ".join(whys)


def _handoff_here(iid):
    found = []
    for key in sorted(config.MERGE_REPOS):
        repo = (config.MERGE_REPOS[key].get("path") or "")
        if not repo:
            continue
        for sub in HANDOFF_DIRS:
            for d in _glob.glob(os.path.join(_glob.escape(repo), sub, f"i{int(iid)}*")):
                path = os.path.join(d, "HANDOFF.md")
                if workledger.issue_of_folder(d) == int(iid) and os.path.isfile(path):
                    found.append(path)
    return sorted(found)[0] if found else ""


def _box_tips(boxed):
    """`boxed`(`tracker.box_bgs`)가 상자에서 저장해 둔 인계문(이슈 #20643)의 끝 판 → [(저장소 경로, id8, 브랜치, sha, KST 시각)] 새것부터.
    비었으면 git 을 부르지 않는다. 못 읽은 저장소는 건너뛴다."""
    got = []
    for key in sorted(config.MERGE_REPOS) if boxed else ():
        repo = (config.MERGE_REPOS[key].get("path") or "")
        if repo:
            try:
                got += [(repo, *t) for t in workledger.box_tips(repo, boxed)]
            except workledger.GitError:
                continue
    return sorted(got, key=lambda v: v[4], reverse=True)


def box_handoffs(boxed, most):
    """그 가운데 새것 `most` 개 → ([(id8, 브랜치, KST 시각, 글, 전체 바이트)], 안 읽고 남긴 수). 글은 앞부분이다(`workledger.box_head`).
    읽을 수 없는 판은 세지 않고 다음 것을 읽는다."""
    got, tips = [], _box_tips(boxed)
    for i, (repo, bg, branch, sha, at) in enumerate(tips):
        if len(got) >= most:
            return got, len(tips) - i
        head = workledger.box_head(repo, sha)
        if head:
            got.append((bg, branch, at, *head))
    return got, 0


def box_saved(boxed):
    """`boxed` 가운데 읽을 수 있는 인계문을 저장한 세션들 — 이음매가 「HANDOFF 보기」를 걸지 정한다."""
    got = set()
    for repo, bg, _branch, sha, _at in _box_tips(boxed):
        if bg not in got and workledger.box_head(repo, sha):
            got.add(bg)
    return got


def _role(row, open_ids, children, is_root):
    """꼬리(열린데 열린 자식이 없다) → tail, 그 밖의 열린 구성원 → mid, 닫힌 시작점 → root, 나머지 ''."""
    if row["id"] in open_ids:
        return "mid" if any(c in open_ids for c in children.get(row["id"], ())) else "tail"
    return "root" if is_root else ""


def members(conn, iid):
    """사슬 구성원 행(`chain_of` 순서, 조각·일반 대화 제외, `_depth` 는 시작점이 0). 시작점은 `iid` 에서 부모를 따라 올라가다 조각·끊긴
    참조 앞에서 멈춘 행이고(`tracker.chain_index` 와 같은 잣대), 구성원은 그 시작점의 후손뿐이다 — `chain_of` 는 조각까지 올라가
    조각의 자식을 전부 걸어 조각 아래 형제를 한 사슬로 묶기 때문이다. `iid` 가 조각·일반 대화면 그 아래를 모두 싣는다.
    이슈 상세 계보 카드의 행과 `build` 의 구성원이 이 함수 하나를 쓴다 — 카드가 `chain_of` 를 따로 걸어 조각 아래 형제 사슬에서
    CLI 와 다른 행을 냈다(#1955)."""
    me = tracker.get(conn, iid)
    if me is None:
        return []
    if me.get("kind") in tracker.HIDDEN_KINDS:
        rows = [r for r in tracker.chain_of(conn, iid) if r.get("kind") not in tracker.HIDDEN_KINDS]
    else:
        seen, root = {iid}, me
        while root.get("parent_id") is not None and root["parent_id"] not in seen:
            par = tracker.get(conn, root["parent_id"])
            if par is None or par.get("kind") in tracker.HIDDEN_KINDS:
                break
            seen.add(par["id"])
            root = par
        rows, ids = [], {root["id"]}
        for r in tracker.chain_of(conn, root["id"]):
            if r["id"] == root["id"] or r.get("parent_id") in ids:
                ids.add(r["id"])
                rows.append(r)
    base = rows[0].get("_depth", 0) if rows else 0
    for r in rows:
        r["_depth"] = r.get("_depth", 0) - base
    return rows


def _open_row(conn, r, role, live, today):
    """열린 이슈 행 하나 → `build` 의 `open` 원소(`next` 는 부른 쪽이 한꺼번에 채운다). 부모 칸 사슬의 열린 구성원과
    일 층의 사슬 밖 막는 것·남겨 둔 것(`work["open"]`)이 같은 꼴·같은 판정을 쓴다."""
    k = kind_of(conn, r, live=live, today=today)
    handoff, rounds, unknown = _handoff_here(r["id"]), _sessions(conn, r["id"]), ""
    if not handoff:
        handoff, _text, why = far_handoff(r["id"], rounds)
        unknown = "" if handoff else why
    return {"id": r["id"], "title": r["title"], "state": r["state"], "role": role, "kind": k["kind"],
            "word": k["word"], "why": k["why"], "miss": k["miss"], "refs": ref_ids(k),
            "restart": restart_text(k, r["id"], had_session=bool(rounds), handoff=handoff),
            "handoff": handoff, "at": (k["broken"] or {}).get("at") or "",
            **({"handoff_unknown": unknown} if unknown else {})}


def _work_error(e):
    """예외 → `work` 실패 표지 {"error": "<이름: 내용>"} — 줄바꿈을 접은 한 줄, 내용이 빈 예외는 이름만."""
    line = f"{e.__class__.__name__}: {e}" if str(e) else e.__class__.__name__
    return {"error": " ".join(line.split())}


def _work(conn, iid):
    """`workspan.work_of` — 터지면 실패 표지(설계서 5절 · 시안 판단 31 「아래 사슬 줄은 그대로다」)."""
    try:
        return workspan.work_of(conn, iid)
    except Exception as e:  # noqa: BLE001 — 일 층 하나가 사슬 상태 전부를 죽이면 안 된다
        return _work_error(e)


def _work_open(conn, w, extra, live, today):
    """일 `w` 에 사슬 밖 열린 번호 `extra` 의 `open` 원소(`next` 까지)를 더한 `work` 값. 행 하나라도 터지면 일 층 전체를
    실패 표지로 둔다 — 기존 키는 부른 쪽이 이미 다 만들었으니 그대로다. `w` 가 None 이거나 이미 실패면 그대로 돌려준다."""
    if not w or "error" in w:
        return w
    try:
        rows = []
        for i in extra:
            r = tracker.get(conn, i)
            if r is not None:
                rows.append(_open_row(conn, r, "", live, today))
        if rows:
            import now_model                  # 지연 import — build 와 같은 까닭(순환 방지)
            for o in rows:
                o["next"] = now_model.next_pans(conn, o["id"], cap=NEXT_SHOWN)
        return dict(w, open=rows)
    except Exception as e:  # noqa: BLE001 — 일 층 행 하나가 사슬 상태 전부를 죽이면 안 된다
        return _work_error(e)


def build(conn, iid, *, live=_UNSET, now=None, work=False):
    """`iid` 가 속한 사슬의 상태(spec 5.1). 없는 이슈면 None. `live` 를 생략하면 레지스트리를 한 번 읽고, 명시한 None 은
    「레지스트리를 못 읽었다」(`live_unknown`)다. `now` 는 날짜로 시작하는 문자열(보관 판정의 오늘).

    `work=True` 면 키 `work` 를 더한다(이슈 #20134 판 B, 설계서 `specs/2026-12-10-work-span-design.md` 5절) —
    `workspan.work_of` 의 dict 에 `open`(열린 막는 것·열린 남겨 둔 것 가운데 부모 칸 사슬 밖의 것, 그 차례대로 기존 `open`
    원소와 같은 꼴, `role` 은 '')을 더한 것이고, 일 계산이 터지면 {"error": …} 다. 기존 키와 뜻은 `work` 와 상관없이 같다.
    레지스트리는 부모 칸 구성원과 일의 막는 것·남겨 둔 것 번호를 합쳐 한 번 읽는다. 상세·`/api/issues/<id>/chain` 만 켠다 —
    `open_chains_live` 는 뿌리마다 불러 쓰지 않을 값을 버리게 된다."""
    rows = members(conn, iid)
    if not rows:
        return None
    ids = {r["id"] for r in rows}
    w = _work(conn, iid) if work else None
    extra = [] if not w or "error" in w else [i for i in w["blocking"] + w["left"] if i not in ids]
    if live is _UNSET:
        live = live_ids(conn, [r["id"] for r in rows] + extra)
    today = now[:10] if now else None
    open_ids = {r["id"] for r in rows if r["state"] != "done"}
    children = {}
    for r in rows:
        if r.get("parent_id") in ids:
            children.setdefault(r["parent_id"], []).append(r["id"])
    mem, open_rows = [], []
    for n, r in enumerate(rows):
        role = _role(r, open_ids, children, n == 0)
        mem.append({"id": r["id"], "title": r["title"], "state": r["state"], "depth": r.get("_depth", 0),
                        "role": role, "cur": r["id"] == iid, "outside": tracker.is_outside(r),
                        "end": r.get("end_kind") or ""})
        if r["id"] in open_ids:
            open_rows.append(_open_row(conn, r, role, live, today))
    if open_rows:
        import now_model                      # 지연 import — now_model 은 batch·flow 를 싣는다(순환 방지)
        for o in open_rows:
            o["next"] = now_model.next_pans(conn, o["id"], cap=NEXT_SHOWN)
    open_rows.sort(key=lambda o: (o["role"] != "tail", o["id"]))
    root = rows[0]
    out = {"root": {"id": root["id"], "title": root["title"], "state": root["state"]}, "members": mem,
           "open": open_rows, "done": not open_rows, "live_unknown": live is None}
    if work:
        out["work"] = _work_open(conn, w, extra, live, today)
    return out


def open_chains(conn, *, live=_UNSET):
    """열린 구성원이 있는 사슬(단독 이슈 포함, 보관분 포함)마다 {root, tails, broken_mid}. 레지스트리는 한 번만 읽는다.
    `broken_mid` 는 끊김과 같은 순위(broken·past·close)인 중간 구성원이다.
    정렬 — 꼬리와 끊긴 중간 전부 가운데 가장 앞서는 갈래가 broken·past·close, ask, idle, 나머지 순이고, 같은 갈래는 꼬리 id 내림차순(가장 큰 꼬리 기준)."""
    return open_chains_live(conn, live=live)[1]


def open_chains_live(conn, *, live=_UNSET):
    """`open_chains` 와 같은 계산 — 판정에 쓴 산 세션 집합도 함께 (live, chains) 로 돌려준다(None 은 「레지스트리를 못 읽었다」).
    이슈 화면 「사슬」 보기(`chain_view`, 이슈 #1956)가 목록 위 `UNKNOWN_LINE` 을 이 live 로 정한다 — 집합을 따로 다시 세지 않는다."""
    index = tracker.chain_index(conn)
    open_ids = sorted(i for i, (_root, state, _d) in index.items() if state != "done")
    if live is _UNSET:
        live = live_ids(conn, open_ids)
    out = []
    for root in sorted({index[i][0] for i in open_ids}):
        b = build(conn, root, live=live)
        if b is None or not b["open"]:
            continue
        out.append({"root": b["root"], "tails": [o for o in b["open"] if o["role"] == "tail"],
                    "broken_mid": [o for o in b["open"] if o["role"] == "mid" and KIND_RANK.get(o["kind"]) == 0]})
    out.sort(key=lambda c: (min([KIND_RANK.get(o["kind"], 3) for o in c["tails"] + c["broken_mid"]] or [3]),
                            -max([o["id"] for o in c["tails"]] or [0])))
    return live, out
