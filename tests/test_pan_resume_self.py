"""이슈 #1779 판 2 D2-2 — 머지가 착지하면 같은 이슈의 다음 회차를 깨운다.

대상은 판 장부가 있는 이슈(가)와 `--wait-merge` 로 자기 머지를 기다린다고 남긴 이슈(나)다. 산 세션이 없거나 그 머지를
넘긴 세션(정지가 예약된 세션·수리 세션·자기 대기를 부른 세션)뿐이면 다음 회차를 띄우고, 그 밖의 산 세션이 있으면
띄우지 않고 그 세션에 착지 소식을 전한다(되살리기 줄 없이 — 최종 리뷰 I2). 발사는 늘 `issues._auto_launch` 를 지난다 — 여기서는 대역이다. 레지스트리
(`sessguard.registry_rows`)·산 세션 소켓(`batch._decision_live_session`)·전달(`dispatch.post_chat`)도 대역이다."""
import json

import pytest

import batch
import dispatch
import issues
import merge_worker
import peersock
import sessguard
import tracker

BG = "aaaa1111"
OTHER = "bbbb2222"
REPAIR = "cccc3333"
SHA = "abc1234def5678"
SHA10 = SHA[:10]
BRANCH = "i1-a"
LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 2

### 판 1/2 — 앞 판
크기: M
상태: 끝남 abc1234def

### 판 2/2 — 뒤 판
크기: M
<!-- 이정표:끝 -->
"""
SCOPE_BODY = issues.apply_scope("", "판 머지 셋\n- 밖: 다른 일은 밖")
# 판을 닫은 착지의 발사 머리 — 되살리기 줄이 없다. 그 브랜치의 refs/handoff 는 닫힌 판의 인계문이다(이슈 #2006).
HEAD_PAN = f"앞 회차가 판 2 을 머지했다({SHA10})."
# 판을 안 닫은 착지(`pan == 0`)의 발사 머리 — 같은 일이 이어지니 되살리기 줄을 싣는다.
HEAD_NO_PAN = (f"앞 회차의 머지가 착지했다({SHA10}).\n"
               f"인계문은 refs/handoff/{BRANCH} 에 있다 — `handoff-relay restore {BRANCH} --base main` 로 새 워크트리를 "
               "만들고, 찍힌 경로로 EnterWorktree(path) 한 뒤 handoff 스킬 Resume 2~3단계(전체 대조)로 이어라. "
               "인계문 판이 없다고 나오면 판 장부와 아래 인계로 잇는다.")
# 산 세션에 전하는 글 — 되살리기 줄이 없다. 그 세션의 워크트리는 착지 때 남겨 두었다(Task 10, 최종 리뷰 I2).
LIVE_PAN = (f"앞 회차가 판 2 을 머지했다({SHA10}).\n"
            "워크트리는 남겨 두었다 — 지금 자리에서 이어라. 판을 끝냈으면 `{wd_bin}/issue-pan 1 <판> 끝남` 은 관제소가 "
            "적으니, 남은 판을 이어 하고 판 머지를 올린 뒤 `{wd_bin}/issue-followup 1 \"<다음 회차 제목>\" --wait-merge` "
            "로 넘겨라.")


# ── 대역 ─────────────────────────────────────────────────────────────

@pytest.fixture
def launches(monkeypatch):
    seen = []

    def _launch(conn, iid, last, **k):
        row = tracker.get(conn, iid)
        seen.append({"iid": iid, "last": dict(last or {}), "tags": row["tags"] or "", **k})
        return "launched · zzzz9999 (머지 재개)"
    monkeypatch.setattr(issues, "_auto_launch", _launch)
    return seen


@pytest.fixture
def registry(monkeypatch):
    """레지스트리 대역 — 리스트에 행을 넣으면 산 세션이다."""
    rows = []
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: list(rows))
    return rows


@pytest.fixture
def chats(monkeypatch):
    sent = []
    monkeypatch.setattr(dispatch, "post_chat", lambda sock, text, **k: sent.append((sock, text)) or "ok")
    return sent


def _live(registry, bg, sid=None, status="idle"):
    registry.append({"sid": sid or f"sid-{bg}", "bg": bg, "pid": 1, "status": status,
                     "status_at": 0, "sock": f"/tmp/{bg}.sock"})


def _issue(conn, body=LEDGER, state="open", bg=BG, origin="launch", tags=""):
    iid = tracker.create(conn, "트랙", size="L", body=body, tags=tags)
    if state != "open":
        tracker.update(conn, iid, state=state)
    if bg:
        tracker.add_session(conn, iid, "t", bg_id=bg, claude_sid=f"sid-{bg}", origin=origin)
    return iid


def _land(conn, iid, branch=BRANCH, pan=2):
    rid = tracker.merge_req_create(conn, iid, branch, "초록", pan=pan)
    assert rid
    assert tracker.merge_req_mark(conn, rid, "merged", f"{SHA10} 머지 완료")
    return rid


def _self_wait(conn, iid, bg=BG, rid=1):
    tracker.add_issue_tag(conn, iid, "wait:merge")
    tracker.add_event(conn, issues.SELF_WAIT_EV, issue_id=iid, bg_id=bg, detail=str(rid))


def _resume(conn, iid, pan=2, base="main"):
    return batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=pan, base=base)


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def _self_lines(conn, iid):
    return [t for t in _logs(conn, iid) if t.startswith("[머지 재개] 같은 이슈 — ")]


def _stops(conn, iid):
    out = []
    for r in conn.execute("SELECT payload FROM work WHERE kind='stop' AND state='queued' AND issue_id=?", (iid,)):
        out.append(json.loads(r["payload"])["bg_id"])
    return out


def _events(conn, iid):
    return [r[0] for r in conn.execute(
        "SELECT kind FROM session_event WHERE issue_id=? AND kind IN (?,?) ORDER BY id",
        (iid, issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV))]


# ── 띄운다 ──────────────────────────────────────────────────────────

def test_landing_launches_next_round_when_no_live_session(conn, launches, registry, chats):
    iid = _issue(conn)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, summary = r
    assert n == 0 and r.own == "launched", summary   # 발사 수는 대기 후속만, 같은 이슈는 `.own`
    assert len(launches) == 1
    call = launches[0]
    assert call["iid"] == iid and call["caller"] == "" and call["lease_kind"] == ""
    assert call["last"].get("bg_id") == BG                 # 발사분은 `_decision_resume_opts` 에서
    assert chats == []
    want = f"[머지 재개] 같은 이슈 — 판 2 끝남 {SHA10} · launched"
    assert any(t.startswith(want) for t in _logs(conn, iid)), _logs(conn, iid)
    assert summary == ""                                # 같은 이슈 줄은 요약에 다시 싣지 않는다
    cur = issues._current_handoff(iid)
    assert cur is not None and cur["body"] == HEAD_PAN
    # 판을 닫은 착지는 닫힌 판의 인계문을 되살리라고 하지 않는다(이슈 #2006)
    assert "handoff-relay restore" not in cur["body"] and "refs/handoff/" not in cur["body"]


def test_landing_without_pan_still_wakes_ledger_issue(conn, launches, registry, chats):
    iid = _issue(conn)
    _land(conn, iid, pan=0)
    r = _resume(conn, iid, pan=0)
    n, _ = r
    assert n == 0 and r.own == "launched" and len(launches) == 1
    assert any(t.startswith(f"[머지 재개] 같은 이슈 — 머지 {SHA10} 착지 · launched") for t in _logs(conn, iid))
    body = issues._current_handoff(iid)["body"]
    assert body == HEAD_NO_PAN                         # 판을 안 닫은 착지는 되살리기 줄을 그대로 싣는다


def test_self_resume_head_restore_line_only_when_no_pan_closed():
    """이슈 #2006 — 되살리기 줄은 판을 안 닫은 착지(`pan == 0`)에만. 판 k 를 닫은 착지는 첫 줄 하나다."""
    assert batch._self_resume_head(2, SHA10, BRANCH, "main") == HEAD_PAN
    assert batch._self_resume_head(1, SHA10, BRANCH, "") == f"앞 회차가 판 1 을 머지했다({SHA10})."
    assert batch._self_resume_head(0, SHA10, BRANCH, "main") == HEAD_NO_PAN
    assert batch._self_resume_head(0, SHA10, "", "main") == f"앞 회차의 머지가 착지했다({SHA10})."


def test_handed_off_session_is_excluded(conn, launches, registry, chats):
    """정지가 큐에 선 산 세션은 넘긴 세션이다 — 가드에서 빼고(`caller`) 정지를 다시 넣지 않는다."""
    iid = _issue(conn)
    dispatch.schedule_stop(conn, BG, issue_id=iid)
    _live(registry, BG)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and r.own == "launched"
    assert [(c["caller"], c["lease_kind"]) for c in launches] == [(BG, "continue")]
    assert _stops(conn, iid) == [BG]
    assert chats == []


def test_repair_session_counts_as_handed_off_and_gets_a_stop(conn, launches, registry, chats):
    iid = _issue(conn, bg=REPAIR, origin="repair")
    _live(registry, REPAIR)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and r.own == "launched"
    assert [(c["caller"], c["lease_kind"]) for c in launches] == [(REPAIR, "continue")]
    assert _stops(conn, iid) == [REPAIR]
    assert chats == []


def test_self_wait_session_is_handed_off_and_gets_a_stop(conn, launches, registry, chats):
    """`--wait-merge` 를 부르고 정지가 큐에 없는 세션(Task 8 선점을 진 길)도 넘긴 세션이다 — controller 룰링 3."""
    iid = _issue(conn, body=SCOPE_BODY)
    _self_wait(conn, iid)
    _live(registry, BG)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and r.own == "launched"
    assert [(c["caller"], c["lease_kind"]) for c in launches] == [(BG, "continue")]
    assert _stops(conn, iid) == [BG]
    assert chats == []


def test_handed_off_bgs_collects_three_kinds(conn):
    iid = _issue(conn, bg=REPAIR, origin="repair")
    tracker.add_session(conn, iid, "t", bg_id=OTHER)
    dispatch.schedule_stop(conn, "dddd4444", issue_id=iid)
    _self_wait(conn, iid, bg="eeee5555")
    other_issue = _issue(conn, bg="ffff6666", origin="repair")
    dispatch.schedule_stop(conn, "gggg7777", issue_id=other_issue)
    assert batch.handed_off_bgs(conn, iid) == {REPAIR, "dddd4444", "eeee5555"}


# ── 띄우지 않는다 ──────────────────────────────────────────────────

def test_other_live_session_gets_chat_not_launch(conn, launches, registry, chats, monkeypatch):
    iid = _issue(conn)
    _live(registry, BG)
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": "/tmp/s.sock", "status": "busy"})
    _land(conn, iid)
    r = _resume(conn, iid)
    n, summary = r
    assert n == 0 and launches == []
    assert iid == 1                                    # LIVE_PAN 의 이슈 번호
    assert chats == [("/tmp/s.sock", LIVE_PAN)]
    assert "handoff-relay restore" not in chats[0][1] and "EnterWorktree" not in chats[0][1]
    logs = _logs(conn, iid)
    assert f"[머지 재개] 같은 이슈 — 산 세션 {BG} 에 전했다" in logs
    assert any(t.startswith(f"[머지 재개] 같은 이슈 — 판 2 끝남 {SHA10} · delivered") for t in logs)
    assert _stops(conn, iid) == []


def test_live_text_without_pan_uses_landing_sentence(conn, launches, registry, chats, monkeypatch):
    iid = _issue(conn)
    _live(registry, BG)
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": "/tmp/s.sock", "status": "busy"})
    _land(conn, iid, pan=0)
    _resume(conn, iid, pan=0)
    assert len(chats) == 1
    text = chats[0][1]
    assert text == LIVE_NOPAN
    assert "handoff-relay restore" not in text


# 판 번호 없는 착지(합격선만 있는 이슈의 자기 대기)에 전하는 글 — 판·issue-pan 을 말하지 않는다(판 3 Task 16-2).
LIVE_NOPAN = (f"앞 회차의 머지가 착지했다({SHA10}).\n"
              "워크트리는 남겨 두었다 — 지금 자리에서 이어라. 남은 일을 하고 머지를 올린 뒤 "
              "`{wd_bin}/issue-followup 1 \"<다음 회차 제목>\" --wait-merge` 로 넘기거나, 합격선을 다 채웠으면 "
              "리포트 뒤 닫아라.")


def test_live_text_without_pan_does_not_talk_about_pans():
    text = batch._self_resume_live(1, 0, SHA10)
    assert text == LIVE_NOPAN
    assert "issue-pan" not in text and "판" not in text
    assert "{wd_bin}/issue-followup 1 " in text          # 자리표시자는 그대로(실행기가 채운다)


def test_live_text_with_pan_is_unchanged():
    assert batch._self_resume_live(1, 2, SHA10) == LIVE_PAN


def test_delivery_target_is_never_a_handed_off_session(conn, launches, registry, chats, monkeypatch):
    """산 세션 소켓 찾기가 넘긴 세션(정지가 큐에 선 BG)을 가리키면 그건 전할 곳이 아니다 — 일하는 다른 세션(OTHER)에
    가야 할 글이 곧 멈출 세션에 가면 아무도 이어 받지 않는다. 전달 실패(`blocked`)다."""
    iid = _issue(conn)
    tracker.add_session(conn, iid, "t", bg_id=OTHER, claude_sid=f"sid-{OTHER}")
    dispatch.schedule_stop(conn, BG, issue_id=iid)
    _live(registry, BG)
    _live(registry, OTHER)
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": f"/tmp/{BG}.sock", "status": "idle"})
    _land(conn, iid)
    r = _resume(conn, iid)
    assert r.own == "blocked"
    assert chats == [] and launches == []
    assert f"[머지 재개] 같은 이슈 — 산 세션 {OTHER} 전달 실패: 그 세션의 소켓을 못 찾았다" in _logs(conn, iid)


def test_chat_failure_logs_delivery_failure(conn, launches, registry, monkeypatch):
    iid = _issue(conn)
    _live(registry, BG)
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": "/tmp/s.sock", "status": "idle"})

    def _boom(sock, text, **k):
        raise peersock.PeerError("연결 거절")
    monkeypatch.setattr(dispatch, "post_chat", _boom)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and launches == []
    logs = _logs(conn, iid)
    assert f"[머지 재개] 같은 이슈 — 산 세션 {BG} 전달 실패: 연결 거절" in logs
    assert any(t.startswith(f"[머지 재개] 같은 이슈 — 판 2 끝남 {SHA10} · blocked") for t in logs)


def test_chat_without_socket_is_a_delivery_failure(conn, launches, registry, chats, monkeypatch):
    """산 세션의 소켓을 못 찾으면(또는 다른 세션을 가리키면) 전한 것이 아니다 — `blocked`."""
    iid = _issue(conn)
    _live(registry, BG)
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i, only=None: None)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and launches == [] and chats == []
    logs = _logs(conn, iid)
    assert any(t.startswith(f"[머지 재개] 같은 이슈 — 산 세션 {BG} 전달 실패: ") for t in logs), logs
    assert any(t.endswith("· blocked") for t in _self_lines(conn, iid))


def test_registry_error_does_not_launch(conn, launches, chats, monkeypatch):
    def _broken(*a, **k):
        raise sessguard.RegistryError("폴더를 못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", _broken)
    iid = _issue(conn)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and launches == [] and chats == []
    logs = _logs(conn, iid)
    assert logs.count("[머지 재개] 같은 이슈 — 세션 확인 실패, 띄우지 않음: 폴더를 못 읽음") == 1
    assert any(t.startswith(f"[머지 재개] 같은 이슈 — 판 2 끝남 {SHA10} · unknown") for t in logs)


@pytest.mark.parametrize("state", ["done", "hold"])
def test_done_or_hold_issue_not_woken(conn, launches, registry, chats, state):
    iid = _issue(conn, state=state)
    _self_wait(conn, iid)
    _land(conn, iid)
    assert _resume(conn, iid) == (0, "")
    assert launches == [] and chats == []
    assert _self_lines(conn, iid) == []
    if state == "hold":                     # 닫힌 이슈엔 태그가 안 붙는다(`add_issue_tag`) — 보류는 태그를 그대로 둔다
        assert "wait:merge" in (tracker.get(conn, iid)["tags"] or "")


@pytest.mark.parametrize("body,tags", [("", ""), (SCOPE_BODY, ""), (SCOPE_BODY, "wait:merge")])
def test_plain_issue_is_not_woken(conn, launches, registry, chats, body, tags):
    """장부도 자기 대기도 없으면 지금처럼 N 은 안 깨운다 — 사건 없는 `wait:merge`(`merge-request --wait`)도."""
    iid = _issue(conn, body=body, tags=tags)
    _land(conn, iid)
    assert _resume(conn, iid) == (0, "")
    assert launches == [] and chats == []
    assert _self_lines(conn, iid) == []


def test_self_wait_tag_claimed_after_launch(conn, launches, registry, chats):
    """자기 대기 이슈는 태그를 선점하고 `self_merge_woken` 을 남긴다 — controller 룰링 2 로 선점이 발사 **앞**이다
    (발사 대역이 본 태그에 `wait:merge` 가 이미 없다)."""
    iid = _issue(conn, body=SCOPE_BODY)
    _self_wait(conn, iid)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and r.own == "launched"
    assert "wait:merge" not in launches[0]["tags"].split(",")
    assert "wait:merge" not in (tracker.get(conn, iid)["tags"] or "").split(",")
    assert _events(conn, iid) == [issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV]
    assert issues.self_merge_waiting(conn, iid) is False


def test_self_wait_ignores_landing_of_another_request(conn, launches, registry, chats):
    """자기 대기는 기다리기로 한 요청(사건 `self_merge_wait` 의 detail)의 착지에만 깬다 — 같은 이슈의 다른 요청이
    착지하면 선점하지 않고 태그를 둔다(최종 리뷰 I1, 같은 뿌리)."""
    iid = _issue(conn, body=SCOPE_BODY)
    awaited = tracker.merge_req_create(conn, iid, "i1-b", "초록")
    _self_wait(conn, iid, rid=awaited)
    other = _land(conn, iid)
    assert other != awaited
    assert batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=2, base="main", rid=other) == (0, "")
    assert launches == [] and chats == []
    assert "wait:merge" in (tracker.get(conn, iid)["tags"] or "").split(",")
    assert _events(conn, iid) == [issues.SELF_WAIT_EV]
    assert issues.self_merge_waiting(conn, iid) is True


def test_self_wait_wakes_on_reregistered_request_of_same_branch(conn, launches, registry, chats):
    """기다리던 요청 X 가 실패해 수리 세션이 같은 브랜치를 다시 올리면 새 요청 Y 가 생긴다(`merge_req_create` 는 늘
    새 행). Y 의 착지가 이 대기의 착지다 — 안 깨우면 정지가 예약된 채 다음 회차 없이 멈춘다(재리뷰 New Important)."""
    iid = _issue(conn, body=SCOPE_BODY)
    awaited = tracker.merge_req_create(conn, iid, BRANCH, "초록", pan=2)
    _self_wait(conn, iid, rid=awaited)
    assert tracker.merge_req_mark(conn, awaited, "failed", "게이트 실패")
    again = _land(conn, iid)                       # 같은 브랜치 재등록 → 착지
    assert again != awaited
    r = batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=2, base="main", rid=again)
    assert r.own == "launched" and len(launches) == 1
    assert _events(conn, iid) == [issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV]
    assert "wait:merge" not in (tracker.get(conn, iid)["tags"] or "").split(",")


def test_self_wait_wakes_when_awaited_request_failed_even_on_other_branch(conn, launches, registry, chats):
    """기다리던 요청이 실패·취소로 끝났으면 다른 브랜치의 착지라도 깨운다 — 그 요청은 더는 착지하지 않는다."""
    iid = _issue(conn, body=SCOPE_BODY)
    awaited = tracker.merge_req_create(conn, iid, "i1-b", "초록")
    _self_wait(conn, iid, rid=awaited)
    assert tracker.merge_req_mark(conn, awaited, "canceled", "")
    other = _land(conn, iid)
    r = batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=2, base="main", rid=other)
    assert r.own == "launched" and len(launches) == 1
    assert _events(conn, iid) == [issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV]


def test_self_wait_wakes_on_the_awaited_request(conn, launches, registry, chats):
    iid = _issue(conn, body=SCOPE_BODY)
    rid = tracker.merge_req_create(conn, iid, BRANCH, "초록", pan=2)
    _self_wait(conn, iid, rid=rid)
    assert tracker.merge_req_mark(conn, rid, "merged", f"{SHA10} 머지 완료")
    r = batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=2, base="main", rid=rid)
    assert r.own == "launched" and len(launches) == 1
    assert _events(conn, iid) == [issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV]
    assert "wait:merge" not in (tracker.get(conn, iid)["tags"] or "").split(",")


def test_ledger_issue_still_wakes_on_another_request_but_keeps_self_wait(conn, launches, registry, chats):
    """장부 이슈의 착지 깨우기(가)는 요청 번호와 상관없다 — 다만 기다리던 요청이 아니면 자기 대기는 선점하지 않는다."""
    iid = _issue(conn)
    awaited = tracker.merge_req_create(conn, iid, "i1-b", "초록")
    _self_wait(conn, iid, rid=awaited)
    other = _land(conn, iid)
    r = batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=2, base="main", rid=other)
    assert r.own == "launched" and len(launches) == 1
    assert _events(conn, iid) == [issues.SELF_WAIT_EV]
    assert "wait:merge" in (tracker.get(conn, iid)["tags"] or "").split(",")


def test_self_wait_claim_lost_does_not_launch(conn, launches, registry, chats, monkeypatch):
    """선점을 지면(Task 8 의 다시 재기가 먼저 떼고 띄웠다) 자기 대기만으로는 띄우지 않는다."""
    iid = _issue(conn, body=SCOPE_BODY)
    _self_wait(conn, iid)
    _land(conn, iid)
    monkeypatch.setattr(tracker, "claim_issue_tag", lambda c, i, t: False)
    assert _resume(conn, iid) == (0, "")
    assert launches == [] and chats == []
    assert _events(conn, iid) == [issues.SELF_WAIT_EV]


def test_self_wait_claim_lost_still_wakes_ledger_issue(conn, launches, registry, chats, monkeypatch):
    """장부가 있으면 선점과 상관없이 (가)로 깬다 — 겹발사는 `sessguard` 가 막는다."""
    iid = _issue(conn)
    _self_wait(conn, iid)
    _land(conn, iid)
    monkeypatch.setattr(tracker, "claim_issue_tag", lambda c, i, t: False)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and r.own == "launched" and len(launches) == 1
    assert _events(conn, iid) == [issues.SELF_WAIT_EV]


def test_backstop_stops_self_wake(conn, launches, registry, chats):
    iid = _issue(conn, bg="")
    _land(conn, iid)
    for _ in range(issues.MAX_AUTO_CHAIN):
        tracker.add_session(conn, iid, "t", origin="launch")
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and launches == []
    logs = _logs(conn, iid)
    assert any(t.startswith(f"{issues.BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 {issues.MAX_AUTO_CHAIN}회") for t in logs)
    assert any(t.startswith(f"[머지 재개] 같은 이슈 — 판 2 끝남 {SHA10} · backstop") for t in logs)


def test_no_launch_hold_tag_blocks_self_wake(conn, registry, chats, monkeypatch):
    """`--no-launch --wait-merge` 가 단 `hold:no-launch` 는 착지 깨우기도 막는다. 사유는 같은 이슈 줄에 남고,
    막힌 것은 실패가 아니다(이슈 #20018)."""
    fired = []
    monkeypatch.setattr(dispatch, "run_claude", lambda *a, **k: fired.append(a) or "x")
    iid = _issue(conn, body=SCOPE_BODY, tags=tracker.NO_LAUNCH_TAG)
    _self_wait(conn, iid)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and fired == []
    lines = _self_lines(conn, iid)
    assert len(lines) == 1 and " · held — 띄우지 말라고 넘긴 판이다" in lines[0], lines


def test_archived_issue_not_launched(conn, launches, registry, chats):
    """보관 중인 이슈는 띄우지 않는다 — 새 발사 길도 보관 관문을 탄다(전역 제약)."""
    iid = _issue(conn)
    assert tracker.archive(conn, iid, "2999-01-01")
    _land(conn, iid)
    r = _resume(conn, iid)
    n, _ = r
    assert n == 0 and launches == []
    lines = _self_lines(conn, iid)
    assert len(lines) == 1 and " · held — 01-01 까지 보관 중이다" in lines[0], lines


def test_self_wait_blocked_by_the_gate_is_put_back(conn, launches, registry, chats):
    """문에 막힌 자기 대기는 되돌린다 — 태그만 떨어지면 보관이 풀린 뒤 이 이슈를 깨울 것도 드러낼 것도 없다."""
    iid = _issue(conn, body=SCOPE_BODY)
    assert tracker.archive(conn, iid, "2999-01-01")
    _self_wait(conn, iid)
    _land(conn, iid, pan=0)
    _resume(conn, iid, pan=0)
    assert launches == []
    assert "wait:merge" in tracker.get(conn, iid)["tags"].split(",")
    assert issues.self_merge_waiting(conn, iid) and batch._awaited_rid(conn, iid) == 1


def test_existing_handoff_body_kept_under_head(conn, launches, registry, chats):
    iid = _issue(conn)
    issues._log_continue_body(conn, iid, "앞 회차 인계 — 판 2 의 셋째 칸이 남았다")
    _land(conn, iid)
    _resume(conn, iid)
    body = issues._current_handoff(iid)["body"]
    assert body == HEAD_PAN + "\n\n앞 회차 인계 — 판 2 의 셋째 칸이 남았다"


def test_self_launch_is_reported_apart_from_waiting_children(conn, launches, registry, chats):
    """발사 수는 대기 자식만 센다 — 같은 이슈 발사는 `.own` 으로 따로 온다(fix round 1 controller 룰링)."""
    iid = _issue(conn)
    child = tracker.create(conn, "자식", size="M", tags="wait:merge", parent_id=iid)
    _land(conn, iid)
    r = _resume(conn, iid)
    n, summary = r
    assert n == 1 and r.own == "launched", summary
    assert sorted(c["iid"] for c in launches) == sorted([iid, child])


# ── 머지 워커가 판·기준을 넘긴다 ───────────────────────────────────

def test_merge_worker_passes_pan_and_base(conn, monkeypatch):
    seen = []
    monkeypatch.setattr(batch, "resume_on_merge",
                        lambda issue_id, sha, **k: seen.append((issue_id, sha, k)) or (0, ""))
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER)
    rid = _land(conn, iid)
    row = conn.execute("SELECT * FROM merge_request WHERE id=?", (rid,)).fetchone()
    merge_worker._resume_waiters(conn, row, SHA)
    assert len(seen) == 1
    issue_id, sha, k = seen[0]
    assert (issue_id, sha) == (iid, SHA)
    assert k["branch"] == BRANCH and k["pan"] == 2 and k["base"] == row["base"] and k["conn"] is conn
    assert k["rid"] == rid                       # 착지한 요청 번호 — 자기 대기는 그 요청만 깨운다


# ── 머지 워커 요약 줄 머리는 같은 이슈 결과로 고른다(fix round 1) ──────────

def _worker_lines(conn, iid):
    return [t for t in _logs(conn, iid) if t.startswith(("[머지 재개] 대기 후속", "[머지 재개 실패] 대기 후속"))]


def _arrange(conn, monkeypatch, registry, outcome):
    """같은 이슈 깨우기가 `outcome` 으로 끝나게 차린 장부 이슈 — (이슈, 머지 요청 행)."""
    iid = _issue(conn, bg="" if outcome == "backstop" else BG)
    rid = _land(conn, iid)
    if outcome == "backstop":
        for _ in range(issues.MAX_AUTO_CHAIN):
            tracker.add_session(conn, iid, "t", origin="launch")
    elif outcome in ("delivered", "blocked"):
        _live(registry, BG)
        monkeypatch.setattr(batch, "_decision_live_session",
                            lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": "/tmp/s.sock", "status": "busy"})
        if outcome == "blocked":
            def _boom(sock, text, **k):
                raise peersock.PeerError("연결 거절")
            monkeypatch.setattr(dispatch, "post_chat", _boom)
    elif outcome == "unknown":
        def _broken(*a, **k):
            raise sessguard.RegistryError("폴더를 못 읽음")
        monkeypatch.setattr(sessguard, "registry_rows", _broken)
    return iid, conn.execute("SELECT * FROM merge_request WHERE id=?", (rid,)).fetchone()


@pytest.mark.parametrize("outcome,head", [
    ("launched", "[머지 재개]"), ("delivered", "[머지 재개]"),
    ("backstop", "[머지 재개 실패]"), ("blocked", "[머지 재개 실패]"), ("unknown", "[머지 재개 실패]")])
def test_worker_summary_head_follows_same_issue_outcome(conn, launches, registry, chats, monkeypatch, outcome, head):
    iid, row = _arrange(conn, monkeypatch, registry, outcome)
    merge_worker._resume_waiters(conn, row, SHA)
    assert _worker_lines(conn, iid) == [f"{head} 대기 후속 없음 · 같은 이슈 {outcome}"]
    assert len(_self_lines(conn, iid)) == (2 if outcome in ("delivered", "blocked", "unknown") else 1)


def test_worker_does_not_copy_the_same_issue_line(conn, launches, registry, chats):
    """같은 이슈 줄(`[머지 재개] 같은 이슈 — …`)은 `_resume_self` 가 한 번 남긴다 — 워커 줄은 outcome 꼬리뿐이다."""
    iid, row = _arrange(conn, None, registry, "launched")
    merge_worker._resume_waiters(conn, row, SHA)
    mine = [t for t in _logs(conn, iid) if "같은 이슈 — 판 2 끝남" in t]
    assert len(mine) == 1 and mine[0].startswith("[머지 재개] 같은 이슈 — 판 2 끝남")
    assert all("같은 이슈 —" not in t for t in _worker_lines(conn, iid))


@pytest.mark.parametrize("outcome,head", [("launched", "[머지 재개]"), ("blocked", "[머지 재개 실패]")])
def test_worker_counts_only_waiting_followers(conn, launches, registry, chats, monkeypatch, outcome, head):
    """「대기 후속 N건」은 대기 자식만 센다. 자식이 떠도 같은 이슈가 막혔으면 실패 머리다."""
    iid, row = _arrange(conn, monkeypatch, registry, outcome)
    child = tracker.create(conn, "자식", size="M", tags="wait:merge", parent_id=iid)
    merge_worker._resume_waiters(conn, row, SHA)
    lines = _worker_lines(conn, iid)
    assert len(lines) == 1, lines
    assert lines[0].startswith(f"{head} 대기 후속 1건 발사 — #{child} launched")
    assert lines[0].endswith(f" · 같은 이슈 {outcome}")


# ── 같은 착지를 다시 밀어도 한 번만 깨운다(판 3 Task 16-3) ──────────────────
# 도달 길: 워커가 요청을 merged 로 적고 `_resume_waiters` 를 지난 뒤 일(`merge_local`)을 끝내기 전에 죽으면, 다음
# drain 의 `settle_uncertain` → `_settle_by_row`(행이 이미 merged)가 `_resume_waiters` 를 같은 sha 로 다시 부른다.
# 대기 후속은 태그를 떼서 안 겹치지만 판 장부 이슈(가)는 태그가 없어 또 떴다.

def test_replayed_landing_wakes_same_issue_once(conn, launches, registry, chats):
    iid = _issue(conn)
    _land(conn, iid)
    first = _resume(conn, iid)
    again = _resume(conn, iid)
    assert first.own == "launched" and again.own == "skipped", (first, again)
    assert len(launches) == 1
    lines = _self_lines(conn, iid)
    assert sum(" · launched" in t for t in lines) == 1, lines
    assert lines[0] == f"[머지 재개] 같은 이슈 — 판 2 끝남 {SHA10} 은 이미 깨웠다 · 다시 띄우지 않음", lines   # 새 줄이 앞


def test_replayed_landing_skip_is_not_a_worker_failure(conn, launches, registry, chats, monkeypatch):
    """다시 민 착지의 `skipped` 는 실패가 아니다 — 워커는 실패 머리를 남기지 않고, 알림도 다시 내지 않는다."""
    import notify
    iid, row = _arrange(conn, monkeypatch, registry, "launched")
    merge_worker._resume_waiters(conn, row, SHA10)
    emitted = []
    monkeypatch.setattr(notify, "emit", lambda kind, *a, **k: emitted.append(kind))
    merge_worker._resume_waiters(conn, row, SHA10)         # `_settle_by_row` 가 같은 sha(행 detail 첫 토큰)로 다시 부른다
    assert len(launches) == 1
    assert _worker_lines(conn, iid) == ["[머지 재개] 대기 후속 없음 · 같은 이슈 launched"]
    assert not any(t.startswith("[머지 재개 실패]") for t in _logs(conn, iid))
    assert emitted == []


def test_replayed_self_wait_does_not_claim_the_next_wait(conn, launches, registry, chats):
    """다시 민 착지는 다음 회차가 같은 브랜치로 새로 건 자기 대기를 집지 않는다 — 머리에서 거른다."""
    iid = _issue(conn, body=SCOPE_BODY, bg="")
    rid = _land(conn, iid)
    _self_wait(conn, iid, rid=rid)
    first = batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=0, base="main", rid=rid)
    assert first.own == "launched"
    nxt = tracker.merge_req_create(conn, iid, BRANCH, "초록")      # 다음 회차가 같은 브랜치로 다시 올리고 기다린다
    _self_wait(conn, iid, rid=nxt)
    again = batch.resume_on_merge(iid, SHA, branch=BRANCH, conn=conn, pan=0, base="main", rid=rid)
    assert again.own == "skipped" and len(launches) == 1
    assert "wait:merge" in (tracker.get(conn, iid)["tags"] or "")


def test_different_landing_still_wakes_again(conn, launches, registry, chats):
    iid = _issue(conn)
    _land(conn, iid)
    _resume(conn, iid)
    r = batch.resume_on_merge(iid, "fedcba9876543", branch=BRANCH, conn=conn, pan=2, base="main")
    assert r.own == "launched" and len(launches) == 2


def test_unknown_sha_is_not_deduped(conn, launches, registry, chats):
    """sha 를 못 읽은 착지(`?`)끼리는 같은 착지인지 모른다 — 거르지 않는다."""
    iid = _issue(conn)
    _land(conn, iid)
    for _ in range(2):
        batch.resume_on_merge(iid, "?", branch=BRANCH, conn=conn, pan=2, base="main")
    assert len(launches) == 2


# 다시 민 착지는 앞 회가 실제로 깨웠을 때(launched·delivered)만 건너뛴다 — 앞 회가 못 깨웠으면(unknown·blocked·
# backstop) 다시 시도한다(controller 룰링, 판 3 Task 16-3 수리). 겹발사는 sessguard 가 막는다.

def test_replay_after_unknown_retries(conn, launches, registry, chats, monkeypatch):
    real = sessguard.registry_rows

    def _broken(*a, **k):
        raise sessguard.RegistryError("폴더를 못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", _broken)
    iid = _issue(conn)
    _land(conn, iid)
    assert _resume(conn, iid).own == "unknown"
    monkeypatch.setattr(sessguard, "registry_rows", real)
    again = _resume(conn, iid)
    assert again.own == "launched" and len(launches) == 1


def test_replay_after_blocked_retries(conn, launches, registry, chats, monkeypatch):
    iid = _issue(conn)
    _live(registry, BG)
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": "/tmp/s.sock", "status": "busy"})

    def _boom(sock, text, **k):
        raise peersock.PeerError("연결 거절")
    monkeypatch.setattr(dispatch, "post_chat", _boom)
    _land(conn, iid)
    assert _resume(conn, iid).own == "blocked"
    assert any(batch.SELF_RESUME_TAG in t and "전달 실패" in t for t in _logs(conn, iid))   # 점검 k 가 세는 글자 그대로
    registry.clear()                                       # 그 세션이 끝났다 — 다시 밀면 띄운다
    again = _resume(conn, iid)
    assert again.own == "launched" and len(launches) == 1


def test_replay_after_delivered_is_skipped(conn, launches, registry, chats, monkeypatch):
    iid = _issue(conn)
    _live(registry, BG)
    monkeypatch.setattr(batch, "_decision_live_session",
                        lambda c, i, only=None: {"bg": BG, "sid": f"sid-{BG}", "sock": "/tmp/s.sock", "status": "busy"})
    _land(conn, iid)
    assert _resume(conn, iid).own == "delivered"
    assert _resume(conn, iid).own == "skipped"
    assert len(chats) == 1 and launches == []
