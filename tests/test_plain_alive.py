"""일반 대화 행(`issue.kind='chat'`, 이슈 #20544)을 이슈 화면에서 가려도 대화 자신의 길은 산다.

창이 둘이다. 이슈 화면은 `issue_task`(조각과 일반 대화를 뺀다)를, 세션에서 번호를 찾거나 기다리던 것을 깨우거나 알리고 세는 길은
`issue_live`(조각만 뺀다)를 읽는다. 가리기 쪽은 `tests/test_plain_leak.py`, `issue_live` 를 읽어도 되는 자리의 목록은
`tests/test_inbox_leak.py` 다."""
import importlib.machinery
import importlib.util
import json
import os
import re
import sqlite3

import pytest

import batch
import coord
import decisions
import dispatch
import issues
import notify
import repos
import sessguard
import sessionlist
import tracker
import ui
import usagecalc
from helpers import hidden_row_leaks, write_session

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
A, B = SID_A[:8], SID_B[:8]
SHA = "a1b2c3d4e5f60718"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def chat(conn):
    """세션 하나가 붙은 일반 대화 — 그 번호."""
    iid = tracker.create(conn, "배포 얘기", kind="chat")
    tracker.add_session(conn, iid, "t", SID_A, A, notify=1)
    return iid


@pytest.fixture
def idea(conn):
    """세션 행이 잘못 붙은 조각 — 두 창 모두에서 안 보여야 한다."""
    iid = tracker.create(conn, "조각", kind="idea")
    tracker.add_session(conn, iid, "t", SID_B, B, notify=1)
    return iid


def _ids(rows):
    return [r["id"] for r in rows]


# ── 세션 ↔ 번호 ─────────────────────────────────────────────────────────────

def test_session_finds_its_chat(conn, chat, idea):
    got = tracker.issues_of_session(conn, A)
    assert [(r["issue_id"], r["title"], r["state"]) for r in got] == [(chat, "배포 얘기", "open")]
    assert sessionlist.primary_issue(conn, A) == chat
    rnd, row = sessionlist.round_of_bg(conn, A)
    assert (rnd.iid, rnd.n, row["id"]) == (chat, 1, chat)
    assert tracker.issues_of_session(conn, B) == [] and sessionlist.primary_issue(conn, B) is None


def test_attached_issues_api_and_spawn_origin(conn, chat):
    """「지금 붙은 이슈」 응답과 판 밖 발사의 발견처."""
    body = json.loads(issues.handle_session_issues_api(A)[1])
    assert body["primary"] == chat and [i["id"] for i in body["issues"]] == [chat]
    assert issues._spawn_origin(conn, A) == chat


def test_relay_carries_the_chat(conn, chat):
    """세션 인계 — 새 세대가 대화를 잇고, 이름 재료(`relay-facts`)가 404 가 아니다."""
    assert issues._relay_bound(conn, A) == ([chat], 0)
    kid = tracker.create(conn, "대화의 후속", size="S", parent_id=chat)
    code, raw = issues.handle_api_relay_facts(chat)
    facts = json.loads(raw)
    assert (code, facts["title"], facts["pos"], facts["root"]) == (200, "배포 얘기", None, chat)
    facts = json.loads(issues.handle_api_relay_facts(kid)[1])
    assert (facts["pos"], facts["root"]) == (None, kid)          # 대화는 이슈 사슬의 시작점이 아니다
    assert issues.handle_api_relay_facts(tracker.create(conn, "조각", kind="idea"))[0] == 404


# ── 깨우기 가드와 끄기 ──────────────────────────────────────────────────────

@pytest.mark.parametrize("guard", [sessguard.check_wake, coord.check_wake])
def test_wake_guard_sees_the_other_live_session(conn, chat, monkeypatch, guard):
    """멈춘 A 를 이어 깨우려는데 같은 대화에 B 가 산다 — 「산 세션은 하나」. B 가 없으면 통과한다."""
    tracker.add_session(conn, chat, "t2", SID_B, B)
    monkeypatch.setattr(sessguard, "proc_start", {12: "100"}.get)
    assert guard(conn, A, resume=True) == ""
    write_session(sessguard.root(), SID_B, pid=12, status="busy")
    why = guard(conn, A, resume=True)
    assert why.startswith(f"#{chat}: ") and B in why
    assert guard(conn, A, resume=False) == ""


def test_closed_issue_does_not_end_the_chat_session(conn, chat):
    """대화 세션이 커밋으로 물었던 이슈가 닫혀도 열린 대화가 남았으니 「닫힌 이슈의 세션」이 아니다 — 정리자가 끄면 대화가 끊긴다."""
    other = tracker.create(conn, "대화에서 고친 이슈", size="S")
    tracker.attach_session(conn, other, A, {"sid": SID_A, "name": "t"}, origin="commit")
    tracker.attach_session(conn, other, "cccccccc", {"name": "t"}, origin="commit")
    tracker.update(conn, other, state="done")
    assert tracker.closed_bg_ids(conn, [A, "cccccccc"]) == {"cccccccc"}


# ── 알림과 사용량 ───────────────────────────────────────────────────────────

def test_stuck_session_notice_targets(conn, chat, idea):
    assert tracker.notify_sessions(conn, [A, B]) == [{"bg_id": A, "issue_id": chat, "title": "배포 얘기"}]


def test_usage_goes_to_the_chat(conn, chat, idea):
    rows = usagecalc._session_rows(conn)
    assert {bg: [r["issue_id"] for r in rs] for bg, rs in rows.items()} == {A: [chat]}
    assert usagecalc._primary_row(conn, A, rows[A])["issue_id"] == chat


def test_usage_backfill_asks_for_the_chat_round(conn, chat, idea, tmp_path):
    p = os.path.join(os.path.dirname(tracker.__file__), "bin", "usage-backfill")
    loader = importlib.machinery.SourceFileLoader("usage_backfill_chat", p)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    todo, nosid = mod.asked(conn, None, root=str(tmp_path))
    assert ([sid for sid, _at in todo], nosid) == ([SID_A], 0)


# ── 기다리던 대화 깨우기 ────────────────────────────────────────────────────

def _tag(conn, iid, tag):
    tracker.update(conn, iid, tags=tag)


def test_waiter_lists_hold_the_chat(conn, chat, idea):
    src = tracker.create(conn, "머지될 이슈", size="S")
    for iid in (chat, idea):
        assert tracker.add_dep(conn, iid, src) is None
    for tag, read in ((batch.WAIT_MERGE_TAG, lambda: _ids(batch.merge_waiters(conn, src)[0])),
                      (batch.WAIT_PUSH_TAG, lambda: _ids(batch.push_waiters(conn)[0])),
                      (tracker.WAIT_ACCT_TAG, lambda: [w[0]["id"] for w in batch.acct_waiters(conn)])):
        for iid in (chat, idea):
            _tag(conn, iid, tag)
        assert read() == [chat], tag


def test_sweeps_that_do_not_wait_still_skip_the_chat(conn, chat):
    """자리 대기(`wait:slot`)와 예약 깨우기는 이슈만 본다 — 대화에는 걸 길이 없고, 첫 글에 붙여 넣은 판 장부의 날짜로 뜨면 안 된다."""
    _tag(conn, chat, f"{tracker.WAIT_SLOT_TAG},{issues.SPAWN_TAGS[0]}")
    conn.execute("UPDATE issue SET size='S', resv_at='2020-01-01' WHERE id=?", (chat,))
    conn.execute("DELETE FROM issue_session WHERE issue_id=?", (chat,))
    conn.commit()
    assert batch.slot_waiters(conn) == [] and list(batch._wake_rows(conn, "resv_at<>''")) == []
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (chat,))
    assert _ids(batch.slot_waiters(conn)) == [chat]                  # 막는 것이 종류뿐인지
    assert [row["id"] for row, _p in batch._wake_rows(conn, "resv_at<>''")] == [chat]


@pytest.fixture
def quiet(monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: sent.append((kind, title)) or True)
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [])
    return sent


def test_landed_merge_wakes_the_waiting_chat(conn, chat, quiet, monkeypatch):
    launched = []
    monkeypatch.setattr(issues, "_auto_launch", lambda c, iid, last, **k: launched.append(iid) or "launched · zzzz9999")
    src = tracker.create(conn, "머지될 이슈", size="S")
    tracker.add_dep(conn, chat, src)
    _tag(conn, chat, batch.WAIT_MERGE_TAG)
    got = batch.resume_on_merge(src, SHA, branch="b", conn=conn)
    assert (got[0], launched) == (1, [chat])
    assert batch.WAIT_MERGE_TAG not in (tracker.get(conn, chat)["tags"] or "")


def test_missed_merge_wake_is_retried_for_the_chat(conn, chat, quiet, monkeypatch):
    """산 세션에 못 전한 깨우기는 머지 워커 tick 이 다시 전한다."""
    live = {"bg": A, "sid": SID_A, "sock": "/tmp/a.sock", "status": "idle", "pid": 1, "status_at": 0}
    monkeypatch.setattr(sessguard, "registry_rows", lambda *a, **k: [live])
    monkeypatch.setattr(batch, "_decision_live_session", lambda c, i, only=None: live)
    texts = []
    monkeypatch.setattr(dispatch, "post_chat", lambda sock, text, **k: texts.append(text) or "ok")
    src = tracker.create(conn, "머지될 이슈", size="S")
    tracker.add_dep(conn, chat, src)
    _tag(conn, chat, batch.WAIT_MERGE_TAG)
    batch._note_missed_wake(conn, chat, "failed", src, SHA, "b", 0)
    assert batch.retry_missed_wakes(conn)["delivered"] == 1 and len(texts) == 1


def test_failed_merge_target_is_told_to_the_chat(conn, chat, quiet):
    src = tracker.create(conn, "머지될 이슈", size="S")
    rid = tracker.merge_req_create(conn, src, "b", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "failed", "")
    tracker.add_log(conn, src, f"[머지 수리 넘김] b (큐 {rid}) — 다시 띄우지 못했다")     # 수리가 넘어가야 알린다(이슈 #20837)
    tracker.add_dep(conn, chat, src)
    _tag(conn, chat, batch.WAIT_MERGE_TAG)
    assert batch.notice_failed_merge_waits(conn) == {"waiters": 1, "requests": 1}
    assert any(r["text"].startswith(batch.MERGE_WAIT_FAIL_TAG) for r in tracker.logs(conn, chat))


# ── 결정 패널 ───────────────────────────────────────────────────────────────

@pytest.fixture
def panel(monkeypatch):
    monkeypatch.setattr(decisions, "question_cards", lambda conn: [])
    monkeypatch.setattr(decisions, "waiting_perms", lambda conn: [])
    ui.clear_scope()
    yield
    ui.clear_scope()


def test_decision_panel_names_the_chat(conn, chat, panel):
    tracker.add_decision(conn, chat, title="지울까", body="b", options=["가", "나"])
    conn.commit()
    assert "배포 얘기" in decisions.render_page("tok", {})


def test_decision_record_view_keeps_the_chat_in_its_repo(conn, chat, panel):
    """기록 보기는 보는 저장소의 이슈 집합으로 거른다 — 그 저장소에서 연 대화의 결정도 남고, 다른 저장소에는 안 선다."""
    _tag(conn, chat, "repo:edge")
    did = tracker.add_decision(conn, chat, title="지울까", body="b", options=["가", "나"])
    conn.execute("UPDATE issue_decision SET state='expired' WHERE id=?", (did,))
    conn.commit()
    for key, want in (("edge", {chat}), ("claude", set())):
        ui.set_scope(key, None)
        html = decisions.render_page("tok", {"f": ["expired"]})
        assert set(map(int, re.findall(r'class="card dz" data-iid="(\d+)"', html))) == want, key
    assert chat not in repos.scope_ids(conn, "edge")              # 이슈 목록이 쓰는 집합에는 안 든다


# ── 창 ──────────────────────────────────────────────────────────────────────

def test_issue_lists_still_hide_the_chat(conn, chat):
    """세션이 붙고 깨우기 표식이 달린 대화도 이슈 목록 쪽 조회에는 0건이다."""
    _tag(conn, chat, batch.WAIT_MERGE_TAG)
    assert hidden_row_leaks(conn, "chat") == ([], [])
    assert chat not in _ids(tracker.list_issues(conn))


def test_live_view_hides_only_fragments(conn, chat, idea):
    plain = tracker.create(conn, "보통", size="S")
    assert [r[0] for r in conn.execute("SELECT id FROM issue_live ORDER BY id")] == sorted([chat, plain])


def test_missing_live_view_is_made_on_connect(tmp_path):
    """앞 빌드의 DB 에는 `issue_live` 가 없다 — 접속 한 번이 만들고, 만든 뒤의 접속은 아무것도 안 쓴다."""
    p = str(tmp_path / "old.db")
    c = tracker.connect(p)
    c.execute("DROP VIEW issue_live")
    c.close()
    c = tracker.connect(p)
    assert c.execute("SELECT COUNT(*) FROM issue_live").fetchone()[0] == 0
    ver = c.execute("PRAGMA schema_version").fetchone()[0]
    c.close()
    c = sqlite3.connect(p)
    tracker.connect(p).close()
    assert c.execute("PRAGMA schema_version").fetchone()[0] == ver
    c.close()
