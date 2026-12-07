"""첫 화면 「지금」의 행 모델(이슈 #1214, spec 1213 §3.1·§7 판 1).

「지금」은 카드 넷 — 답 기다림·멈춤·돌고 있음·예약(이슈 #20018) — 과 결정·머지 한 줄, 문제 있을 때만 서는 경고 줄을 싣는다. **판정은
여기서 하지 않는다**: 행마다 어느 카드인지는 작업 흐름 행 계산(`flow._row_for_issue`)의 `now`·`stall` 칸이 정하고, 이
모듈은 그 칸으로 가르고(`partition`), 멈춘 시각을 재고, 돌고 있는 판의 「끝나면 →」 다음 판을 걷는다(`next_pans`).

- 멈춤의 상태 판정은 사슬 대표 상태가 아니라 표시 이슈 자신의 state 다(계획 D2) — 판 사슬은 대표 상태가 대기라
  대표로 재면 진행 판이 멈춤에서 샌다. 그 판정은 `flow` 가 이미 했다.
- 「N일째 멈춤」의 기준 시각은 회차 끝 → 사슬 구성원의 마지막 발사 기록 → 이슈 `updated` 순이다(D5) — 회차 행이 14일
  후보 창 밖이거나 한 번도 안 띄운 판도 「언제부터」가 비지 않게.
- 다음 판은 닫히지 않고 보관 중이 아닌 자식과 확정 선행 후행 가운데 가장 작은 id 를 한 걸음씩 걷는다(D6) — 머지 뒤
  깨울 대기자(`batch.merge_waiters`)와 같은 모집단이다. 순환은 끊고 `CHAIN_CAP` 판에서 멈춘다.
- 세션 목록을 아직 못 모았거나 잇달아 실패했으면(`sessionlist.list_state`) 세션 행이 0이라 진행 이슈 전부가 「산 세션
  없음」으로 보인다 — 그때는 카드를 비우고 알림만 낸다(거짓 멈춤 방지)."""
import datetime as dt
import time

import batch
import config
import flow
import merge_queue
import plugin_registry
import recent
import sessionlist as sl
import tracker
import ui

STALL_RED_DAYS = 7          # 이만큼 멈췄으면 빨간 굵은 글(계획 D5)
CHAIN_CAP = 20              # 「끝나면 →」 사슬을 이만큼 걷고 멈춘다(계획 D6)
WAIT_MERGE = batch.WAIT_MERGE_TAG
SLOT_WORD = "응답 없음"     # 슬롯 경고 낱말 — 현황 슬롯 알약 「멈춤(JVM 생존)」과 겹치지 않게(용어집)

_NEXT_SQL = ("SELECT id, title, tags, parent_id, state, launch_model, launch_effort, "
             "EXISTS(SELECT 1 FROM issue_session s WHERE s.issue_id=issue_task.id) AS has_sess FROM issue_task WHERE state<>'done' AND is_req=0 AND id<>? AND "
             "(parent_id=? OR id IN (SELECT issue_id FROM issue_dep WHERE dep_id=? AND proposed=0))")


def next_pans(conn, iid, cap=CHAIN_CAP):
    """`iid` 다음에 이어지는 판들(가까운 판부터) — `[{"id", "title", "auto"}]`. `auto` 는 그 판에 `wait:merge` 가
    있나(머지되면 자동 이어 실행). `auto` 가 아니고 앞 판이 닫히거나 push 되면 기계가 띄우는 판이면 `"follow"` 가
    더 붙는다 — `"push"`(`wait:push`) 또는 `"close"`(앞 판의 열린 자식, 세션 없음 — 닫기가 다음 판을 이어 띄운다, 이슈 #1481).
    세션이 띄우지 말라고 넘긴 판(`hold:no-launch`)과 자식 아닌 후행에는 안 붙는다(사람이 띄운다). 판에 발사 옵션을 정해 뒀으면 `"launch": "opus·high"` 가 더 붙는다(이슈 #1400 —
    없으면 키 자체가 없다). 한 걸음마다 가장 작은 id 하나만 따라가고, 이미 본 판이 오면 멈춘다.

    이 판의 판 밖 후속(자식이면서 `tracker.OUTSIDE_TAG` — `issue-followup --outside`, 이슈 #1799)은 제 트랙을 시작해
    닫기가 띄우지 않는다(`issues._next_open_pan` 과 같은 판정). 그래서 `wait:merge` 가 없으면 걷지 않는다 — 남겨 두면
    id 가 작은 판 밖 후속이 한 걸음을 차지해 닫기가 실제로 띄울 보통 자식을 가린다. `wait:merge` 가 있으면 머지 재개
    (`batch.merge_waiters`)가 정말 띄우므로 `auto` 로 보이되, 그 아래는 이 판의 사슬이 아니라 거기서 멈춘다. 자식이 아닌
    후행(`issue_dep`)은 표식과 무관하게 종전대로다."""
    clause, day = tracker.archive_visible()
    sql = _NEXT_SQL + clause + " ORDER BY id"
    out, seen, cur = [], {int(iid)}, int(iid)
    while len(out) < cap:
        r = next((x for x in conn.execute(sql, (cur, cur, cur, day))
                  if not _outside_idle(x, cur) and not _awaits_elsewhere(conn, x, cur)), None)
        if r is None or r["id"] in seen:
            break
        seen.add(r["id"])
        tags = [t for t in (r["tags"] or "").split(",") if t]
        outside = r["parent_id"] == cur and tracker.is_outside(r)
        pan = {"id": r["id"], "title": r["title"] or "", "auto": WAIT_MERGE in tags}
        if not pan["auto"] and tracker.NO_LAUNCH_TAG not in tags:
            if "wait:push" in tags:
                pan["follow"] = "push"
            elif r["parent_id"] == cur and r["state"] == "open" and not r["has_sess"]:
                # 닫기가 실제로 띄우는 조건만(`issues.handle_close_api` — open·세션 없음). hold 거나 세션이
                # 이미 붙은 자식에 「닫히면 자동 이어 실행」을 달면 거짓말이다(머지 전 리뷰 Minor).
                pan["follow"] = "close"
        label = tracker.launch_preset_label(r)
        if label:
            pan["launch"] = label
        out.append(pan)
        if outside:
            break                                   # 판 밖 트랙은 이 판의 사슬이 아니다(이슈 #1799)
        cur = r["id"]
    return out


def _outside_idle(row, cur):
    """`cur` 의 판 밖 후속이면서 머지 재개도 안 기다리는 행인가 — 어느 기계도 `cur` 다음에 띄우지 않으니 「끝나면 →」에서
    뺀다(이슈 #1799, `next_pans`)."""
    return (row["parent_id"] == cur and tracker.is_outside(row)
            and WAIT_MERGE not in (row["tags"] or "").split(","))


def _awaits_elsewhere(conn, row, cur):
    """`merge-request --wait` 로 `cur` 아닌 이슈의 머지 요청을 기다리는 행인가 — `cur` 가 머지돼도 깨지 않으니(이슈 #2360,
    `batch.merge_waiters`) 「끝나면 →」에서 뺀다. 지난 `--wait` 의 선행이 남아 앞서 기다렸던 이슈 밑에도 걸린다."""
    if WAIT_MERGE not in (row["tags"] or "").split(","):
        return False
    import issues     # 지연 import — issues 가 화면 모듈을 끌고 온다
    req = issues.awaited_open_request(conn, row["id"])
    return req is not None and req["issue_id"] != cur


def last_sessions(conn, ids):
    """이슈 id → 마지막 발사 기록 시각(`MAX(issue_session.created)`). 기록 없는 이슈는 빠진다."""
    ids = sorted({int(x) for x in ids})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r[0]: r[1] for r in conn.execute(
        f"SELECT issue_id, MAX(created) FROM issue_session WHERE issue_id IN ({marks}) GROUP BY issue_id", ids)
        if r[1]}


def _minutes(at, now):
    d = sl.kst(at)
    if d is None or now is None:
        return None
    try:
        return max(0, int((now - d).total_seconds() // 60))
    except TypeError:                   # 시간대 붙은 값과 안 붙은 값 — 못 잰다
        return None


def _stall_at(row, last_sess, updated):
    if row.get("turn"):                 # 사슬 갈래가 정한 멈춤(이슈 #20018) — 언제부터 내 차례였나를 그 갈래가 안다
        return row["turn"]["at"], "turn"
    if row.get("last_at"):
        return row["last_at"], "round"
    sess = [last_sess[m] for m in row.get("member_ids") or () if m in last_sess]
    if sess:
        return max(sess), "session"
    return updated.get(row.get("iid")) or "", "issue"


def partition(rows, *, now, last_sess, updated):
    """흐름 행 → `{"ask", "stall", "run", "free", "resv"}`. 이슈 없는 행은 `free` 에 따로 모은다(돌고 있음 카드 끝 한 줄).
    물음에 걸린 이슈 없는 세션은 답 기다림이다. 멈춤 행엔 `stall_at`·`stall_min`·`stall_src` 를 달고 최근에 멈춘 것
    먼저(모르는 시각은 맨 뒤, 이슈 #20018 판단 16 — 셋만 보이는 자리라 오래된 것이 새 멈춤을 가리지 않게), 나머지는 흐름
    순서 그대로(예약은 이른 날짜 순)."""
    out = {"ask": [], "stall": [], "run": [], "free": [], "resv": []}
    for r in rows:
        k = r.get("now") or ""
        if r.get("free"):
            if k == "ask":
                out["ask"].append(r)
            elif k == "run":
                out["free"].append(r)
            continue
        if k == "stall":
            at, src = _stall_at(r, last_sess, updated)
            r["stall_at"], r["stall_src"], r["stall_min"] = at, src, _minutes(at, now)
        if k in out:
            out[k].append(r)
    out["stall"].sort(key=lambda r: (r["stall_min"] is None, r["stall_min"] or 0))
    return out


def _updated(conn, ids):
    ids = sorted({int(x) for x in ids})
    if not ids:
        return {}
    marks = ",".join("?" * len(ids))
    return {r[0]: r[1] for r in conn.execute(f"SELECT id, updated FROM issue_task WHERE id IN ({marks})", ids)}


def build(conn, *, now=None, viewer=None):
    """왼쪽 카드 조각의 재료 — `partition` 결과 + `sess`("ok"|"pending"|"failed") + `note`(세션 목록 알림 HTML) +
    `old`(세션 목록이 낡은 값인가 — 「N분 전 값」 칩과 같은 조건) + `at`(기준 시각). 돌고 있음 행마다 `next`(다음 판 목록).
    세션 상태를 모르면 카드는 모두 빈 목록이다."""
    got = flow.collect(conn, now=now, viewer=viewer, include_doing=True, branches=False)
    notes, stale = got.pop("notes"), got.pop("stale")
    sess = sl.list_state(stale)
    # 모으는 중(첫 수집)은 화면이 조용한 한 줄로 말한다(spec §5) — 세션 목록의 「모으는 중」 알림(빨간 카드)은 싣지 않는다.
    # 실패·낡음 알림은 진짜 문제라 그대로 싣는다.
    note = ("" if sess == "pending" else (stale or "")) + "".join(ui.alert(*x) for x in notes or ())
    at = now or dt.datetime.now()
    if sess != "ok":
        return {"ask": [], "stall": [], "run": [], "free": [], "resv": [], "sess": sess, "note": note, "at": at}
    rows = flow.rows(**got)
    stall_ids = [m for r in rows if r.get("now") == "stall" for m in r.get("member_ids") or ()]
    stall_iids = [r["iid"] for r in rows if r.get("now") == "stall" and r.get("iid") is not None]
    m = partition(rows, now=got["now"], last_sess=last_sessions(conn, stall_ids), updated=_updated(conn, stall_iids))
    for r in m["run"]:
        r["next"] = next_pans(conn, r["iid"]) if r.get("iid") is not None else []
    m.update(sess=sess, note=note, old=bool(stale), at=at)
    return m


# ── 오른쪽 단: 결정·머지 한 줄과 경고(계획 D8·D9) ─────────────────────────────

def _snapshot_problems(snap, now_ts):
    """감시 스냅숏 경고 — 낡았으면(없거나 시각을 못 읽음 포함) 그 한 줄만 내고 점검·슬롯은 보지 않는다(낡은 값으로
    「실패」를 말하면 거짓이다). 싱싱하면 실패한 점검을 한 줄로, 도달한 머신의 응답 없는 슬롯을 하나씩."""
    if not isinstance(snap, dict):
        return [("감시 스냅숏 없음", "/infra")]
    try:
        age = now_ts - float(snap["ts"])
    except (KeyError, TypeError, ValueError):
        age = None
    if age is None or age < 0 or age > config.SNAPSHOT_STALE_SEC:
        word = f"감시 스냅숏 낡음 — {int(age // 60)}분 전 수집" if age is not None and age >= 0 else "감시 스냅숏 낡음"
        return [(word, "/infra")]
    out = []
    bad = [(c.get("name") or "?") if isinstance(c, dict) else "?"
           for c in snap.get("checks") or () if not isinstance(c, dict) or not c.get("ok")]
    if bad:
        out.append(("점검 실패 — " + " · ".join(str(b) for b in bad), "/infra"))
    for h in snap.get("hosts") or ():
        if not isinstance(h, dict) or not h.get("reachable"):
            continue                    # 도달 불가 머신은 점검이 이미 말한다
        for sl_ in h.get("slots") or ():
            if isinstance(sl_, dict) and not sl_.get("alive"):
                out.append((f"슬롯 {SLOT_WORD} — {h.get('label') or '?'} 슬롯 {sl_.get('slot')}", "/infra"))
    return out


def problems(conn, snap, *, now_ts=None):
    """경고 줄 재료 [(글, 갈 곳)] — 머지 정지 → 스냅숏 낡음 → 점검 실패 → 응답 없는 슬롯. `side` 의 `problems` 와 같은 값이고,
    push peek 없이 이것만 읽는다(「지금」 손댈 것 경고 갈래, 이슈 #2349 Task 6). 스냅숏 줄은 현황 제공자(`infra`)가 있을 때만."""
    out = [(f"머지 큐 정지 — {name}", "/merge") for name in recent.merge_signal(conn)[1]]
    if plugin_registry.PROVIDERS.get("infra") is not None:
        out += _snapshot_problems(snap, time.time() if now_ts is None else now_ts)
    return out


def side(conn, snap, *, now_ts=None):
    """오른쪽 단 재료 — `decisions`(밀어 두지 않은 열린 결정 합)·`merges`(대기+승인+도는 요청)·`push`(등록 저장소 대기 커밋 합, 하나라도
    모르면 None)·`push_err`(첫 오류)·`problems`([(글, 갈 곳)], 머지 정지 → 스냅숏 낡음 → 점검 실패 → 응답 없는 슬롯).
    「머지·내보내기」 저장소 행(#2415)은 `repos`·`repo_titles`(`repo_rows`)를 읽는다. 옛 머지·push 한 행 제목 재료(승인 대기
    수·머지 실패 이슈 수·마지막 머지 시각, #2349 판단 75)는 그 행이 저장소 행으로 바뀌어 걷었다(#2415 리뷰 반영).
    스냅숏 줄은 현황 제공자(`infra`)가 있을 때만 — 제공자 없는 설치엔 스냅숏이 없는 것이 정상이다."""
    decisions = tracker.pending_decision_total(conn)   # 밀어 둔 결정은 뺀다(이슈 #1936)
    merges = sum(len(tracker.merge_reqs(conn, st)) for st in ("waiting", "approved", "running"))
    push, push_err = 0, ""
    # 지금 쪽은 `push` 를 그리지 않지만 이 엿보기가 백그라운드 `git fetch` 를 건다 — `codestage_facts` 가 읽는 로컬
    # `origin/<base>` 를 새로 두는 것이 이 부름이라 걷지 않는다(#2415 판단 15).
    for k in merge_queue.push_repos():
        n, err = merge_queue.push_pending_peek(k)
        if err and not push_err:
            push_err = err
        push = None if (push is None or n is None) else push + n
    problems_ = problems(conn, snap, now_ts=now_ts)
    repos, repo_titles = repo_rows(conn)
    return {"decisions": decisions, "merges": merges, "push": push, "push_err": push_err, "problems": problems_,
            "mrows": merge_rows(conn), "repos": repos, "repo_titles": repo_titles}


def repo_rows(conn, now=None):
    """「머지·내보내기」 저장소 행 재료(이슈 #2415 Task 6, R15) — (`codestage_facts.repo_rows` 의 `RepoStage` 목록, 끝 단계 전
    머지가 걸린 이슈의 `{id: 제목}`). 못 읽으면 (그 예외, {}) — 그리는 쪽이 「머지·내보내기를 못 읽었다」 줄로 접는다. git 은
    `codestage_facts` 가 `deploymark` 기억으로만 친다(fetch 없음)."""
    import codestage_facts  # 지연 import — 쪽을 그릴 때만 싣는다
    try:
        repos = codestage_facts.repo_rows(conn, now or dt.datetime.now())
    except Exception as e:  # noqa: BLE001 — 저장소 행이 지금 쪽을 죽이면 안 된다
        return e, {}
    ids = {int(x["iid"]) for rs in repos for x in rs.get("notyet") or ()}
    try:
        titles = {i: m["title"] for i, m in tracker.issue_meta_map(conn, ids).items()} if ids else {}
    except Exception:       # noqa: BLE001 — 제목은 덧정보다(없으면 번호만)
        titles = {}
    return repos, titles


def merge_rows(conn, now=None):
    """결정·머지 카드의 요청 줄 재료(이슈 #1328 결정 15·22, 오른쪽 단 `mrows`) — 도는 것, 기다리는 것, 실패, 머지됨(30분
    안) 순으로 셋까지와 「외 N건」(`merge_band.now_rows`). 못 읽으면 그 예외를 값으로 돌려준다 — 그리는 쪽이 「머지 진행을
    못 읽었다」 줄로 접는다."""
    import merge_band       # 지연 import — merge_band 가 그리는 모듈(ui)과 merge_progress 를 끌고 온다
    try:
        return merge_band.now_rows(conn, now)
    except Exception as e:  # noqa: BLE001 — 줄 하나가 오른쪽 단을 죽이면 안 된다
        return e
