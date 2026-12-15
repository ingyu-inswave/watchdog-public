"""조각 사건 — 우편과 찌르기(이슈 #841 spec 8절)."""
import ast
import inspect
import io
import json
import re
import sqlite3
import textwrap
import threading
import urllib.error
import urllib.parse

import pytest

import config
import coord
import issues
import merge_worker
import notify
import sessguard
import tracker
from helpers import (_REAL_COORD_CALL_VIA_CONSOLE, _REAL_COORD_DELIVER_ASYNC,
                      _REAL_COORD_POKE)
from helpers import LiveConsole, age_coord_slot, write_session

SID_C = "cccccccc-1111-4222-8333-944455556666"


@pytest.fixture
def frag(conn):                     # conn — conftest 의 임시 DB 연결
    cid = tracker.create(conn, "큰 일", size="L", tags="조정")
    fid = tracker.create(conn, "하위 이슈", size="S", parent_id=cid)
    return cid, fid


# ── 기록 ────────────────────────────────────────────────────────────────────

def test_record_event_only_for_fragments(conn, frag):
    cid, fid = frag
    plain = tracker.create(conn, "일반", size="S")
    assert coord.record_event(conn, plain, "close", "x") is None
    eid = coord.record_event(conn, fid, "close", "완료 — 요약")
    assert eid and tracker.coord_events_pending(conn)[0]["coord_issue"] == cid
    assert tracker.logs(conn, cid)[0]["text"].startswith(f"[조정 사건] 하위 이슈 #{fid} 닫힘")


def test_close_of_a_fragment_records_and_pokes(conn, frag, _no_coord_poke):
    cid, fid = frag
    code, text = issues.handle_close_api(fid, "다 했다", no_report="테스트", end="완료")
    assert code == 200, text
    ev = tracker.coord_events_pending(conn)
    assert [(e["kind"], e["frag_issue"]) for e in ev] == [("close", fid)]
    assert ev[0]["text"].startswith("완료 — 다 했다") and "머지 요청 없음" in ev[0]["text"]
    assert _no_coord_poke == [1]


def test_closing_a_closed_fragment_again_makes_no_second_event(conn, frag, _no_coord_poke):
    """닫힌 조각을 다시 닫는 재시도(멱등 계약)가 사건을 또 만들면 조정자가 같은 일을 두 번 센다."""
    cid, fid = frag
    issues.handle_close_api(fid, "다 했다", no_report="테스트", end="완료")
    assert issues.handle_close_api(fid, "다시", end="완료")[0] == 200
    assert len(tracker.coord_events_pending(conn)) == 1 and _no_coord_poke == [1]


def test_close_text_names_the_report_and_the_last_merge_request(conn, frag):
    cid, fid = frag
    tracker.add_report(conn, fid, "1회차", 10)
    rid = tracker.add_report(conn, fid, "2회차", 10)
    tracker.merge_req_create(conn, fid, "worktree-a", "초록")
    last = tracker.merge_req_create(conn, fid, "worktree-b", "초록")
    tracker.merge_req_mark(conn, last, "merged", "abc1234")
    assert coord.close_text(conn, fid, "절단", "여기까지\n둘째 줄") == (
        f"절단 — 여기까지 · 리포트 {coord.OPS_SVC_BASE}/issues/{fid}/report/{rid}"
        " · 머지 요청 merged(worktree-b)")


def test_decision_log_on_a_fragment_records(conn, frag, _no_coord_poke):
    cid, fid = frag
    issues.handle_log(fid, {"text": ["[결정 필요] A 냐 B 냐 ① A ② B"]})
    assert [(e["kind"], e["text"]) for e in tracker.coord_events_pending(conn)] == [
        ("decision", "A 냐 B 냐 ① A ② B")]
    assert _no_coord_poke == [1]


def test_merge_result_records_merge_and_failure(conn, frag, monkeypatch, _no_coord_poke):
    cid, fid = frag
    rid = tracker.merge_req_create(conn, fid, "worktree-x", "초록")
    tracker.merge_req_mark(conn, rid, "merged", "abc1234")
    monkeypatch.setattr(merge_worker, "_process", lambda r, p=None: (True, "머지 완료", "ok"))
    merge_worker.process(rid)
    rid2 = tracker.merge_req_create(conn, fid, "worktree-y", "초록")
    monkeypatch.setattr(merge_worker, "_process", lambda r, p=None: (False, "충돌", "conflict"))
    merge_worker.process(rid2)
    monkeypatch.setattr(merge_worker, "_process", lambda r, p=None: (False, "보류", "held"))
    merge_worker.process(rid2)                                    # held 는 사건이 아니다
    kinds = [(e["kind"], e["text"]) for e in tracker.coord_events_pending(conn)]
    assert kinds[0][0] == "merge" and "abc1234" in kinds[0][1]
    assert kinds[1][0] == "merge_fail" and "충돌" in kinds[1][1] and len(kinds) == 2
    assert _no_coord_poke == [1, 1]


def test_a_crashed_merge_still_tells_the_coordinator_and_raises(conn, frag, monkeypatch,
                                                               _no_coord_poke):
    """`_process` 가 예외로 죽어도 조정자는 머지 실패를 듣는다. 예외는 그대로 올린다 — 행을 failed 로
    내리는 것은 부른 쪽(`drain`)의 계약이다."""
    cid, fid = frag
    rid = tracker.merge_req_create(conn, fid, "worktree-z", "초록")

    def crash(r, p=None):
        raise FileNotFoundError("bin/esq-test")
    monkeypatch.setattr(merge_worker, "_process", crash)
    with pytest.raises(FileNotFoundError):
        merge_worker.process(rid)
    assert [(e["kind"], e["text"]) for e in tracker.coord_events_pending(conn)] == [
        ("merge_fail", "worktree-z — FileNotFoundError: bin/esq-test")]
    assert _no_coord_poke == [1]


@pytest.mark.parametrize("site", ["close", "decision", "finding"])
def test_a_failed_event_record_leaves_a_trace_without_blocking(conn, frag, monkeypatch, capsys,
                                                               _no_coord_poke, site):
    """리뷰 Important 1 — 사건 기록이 실패해도 닫기·결정 로그·발견 줄 저장은 그대로 되고, journal(stderr)에
    흔적이 남는다(머지 워커 `_coord_after` 와 같은 꼴). 조용히 삼키면 조각 사건이 흔적 없이 사라져
    조정자가 그 조각을 영영 모른다."""
    cid, fid = frag

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "coord_event_add", locked)
    if site == "close":
        code, text = issues.handle_close_api(fid, "다 했다", no_report="테스트", end="완료")
        assert code == 200, text
        assert tracker.get(conn, fid)["state"] == "done"
    elif site == "decision":
        code, _body, loc = issues.handle_log(fid, {"text": ["[결정 필요] A 냐 B 냐"]})
        assert code == 200 and loc.startswith(f"/issues/{fid}")
        assert tracker.logs(conn, fid)[0]["text"] == "[결정 필요] A 냐 B 냐"
        assert [d["title"] for d in tracker.unanswered_decisions(conn, fid)] == ["A 냐 B 냐"]
    else:                                   # 발견 줄은 조정 이슈 로그에 남고, 사건은 그 조각 번호로 센다
        line = f"[조각 #{fid} 발견] 캐시 무효화 누락"
        code, _body, loc = issues.handle_log(cid, {"text": [line]})
        assert code == 200 and loc.startswith(f"/issues/{cid}")
        assert tracker.logs(conn, cid)[0]["text"] == line
    assert (f"[issues] 조정 사건 기록 실패(#{fid}): OperationalError: database is locked"
            in capsys.readouterr().err)
    assert tracker.coord_events_pending(conn) == [] and _no_coord_poke == []


def test_a_plain_issue_makes_no_event_and_no_poke(conn, monkeypatch, _no_coord_poke):
    plain = tracker.create(conn, "일반", size="S")
    assert issues.handle_close_api(plain, "다 했다", no_report="테스트", end="완료")[0] == 200
    rid = tracker.merge_req_create(conn, plain, "worktree-p", "초록")
    monkeypatch.setattr(merge_worker, "_process", lambda r, p=None: (True, "머지 완료", "ok"))
    assert merge_worker.process(rid) == (True, "머지 완료", "ok")
    issues.handle_log(plain, {"text": ["[결정 필요] A 냐 B 냐"]})
    assert tracker.coord_events_pending(conn) == [] and _no_coord_poke == []


def test_event_lines_stay_out_of_the_prompt_log_window(conn, frag):
    cid, fid = frag
    tracker.add_log(conn, cid, "[결정] 사람이 정한 것")
    for _ in range(12):
        coord.record_event(conn, fid, "close", "x")
    assert "[결정] 사람이 정한 것" in issues._logs_block(cid)
    assert "[조정 사건]" not in issues._logs_block(cid)


def test_launch_row_of_is_the_sessions_latest_launch_row(conn, frag):
    """조정자 세대가 model·effort 를 물려받는 자리 — 붙인 행(`attach`)은 발사 옵션이 없어 안 본다."""
    cid, fid = frag
    assert tracker.launch_row_of(conn, "cccccccc") == {}
    tracker.add_session(conn, cid, "coord1", SID_C, "cccccccc", model="sonnet", effort="low")
    tracker.add_session(conn, fid, "coord1b", SID_C, "cccccccc", model="opus", effort="max")
    other = tracker.create(conn, "다른 큰 일", size="L", tags="조정")
    tracker.attach_session(conn, other, "cccccccc", {"sid": SID_C})
    row = tracker.launch_row_of(conn, "cccccccc")
    assert (row["issue_id"], row["model"], row["effort"]) == (fid, "opus", "max")


# ── 발견 줄 — 조정 이슈 로그의 `[조각 #N 발견]`(이슈 #841) ────────────────────

def _findings(conn):
    return [(e["kind"], e["frag_issue"], e["coord_issue"], e["text"])
            for e in tracker.coord_events_pending(conn)]


def _log_texts(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def test_a_finding_line_on_the_coord_issue_becomes_an_event(conn, frag, _no_coord_poke):
    """조각 세션은 후속 이슈를 못 만들어 판 밖 발견을 조정 이슈 로그 한 줄로 남긴다 — 그 줄이 닫힘·머지와
    같은 우편을 탄다. 원래 줄은 로그에 그대로 남는다."""
    cid, fid = frag
    line = f"[조각 #{fid} 발견] 캐시 무효화 누락"
    code, _body, loc = issues.handle_log(cid, {"text": [line]})
    assert code == 200 and loc.startswith(f"/issues/{cid}")
    assert _findings(conn) == [("finding", fid, cid, "캐시 무효화 누락")]
    assert _no_coord_poke == [1]
    assert line in _log_texts(conn, cid)
    assert any(t.startswith(f"[조정 사건] 하위 이슈 #{fid} 발견 — 캐시 무효화 누락")
               for t in _log_texts(conn, cid))


@pytest.mark.parametrize("target", ["plain", "other-coords-fragment", "missing", "the-coord-itself",
                                    "a-fragments-child"])
def test_a_finding_for_a_number_that_is_not_this_coords_fragment_is_only_a_log(
        conn, frag, _no_coord_poke, target):
    """번호가 이 조정 이슈의 조각이 아니면 사건이 아니다 — 일반 이슈, 다른 조정 이슈의 조각, 없는 번호,
    조정 이슈 자신, 조각의 자식(조각이 아니다). 남의 조각 사건이 이 조정자에게 새면 안 된다."""
    cid, fid = frag
    other = tracker.create(conn, "다른 큰 일", size="L", tags="조정")
    n = {"plain": lambda: tracker.create(conn, "일반", size="S"),
         "other-coords-fragment": lambda: tracker.create(conn, "남의 하위 이슈", size="S", parent_id=other),
         "missing": lambda: 987654,
         "the-coord-itself": lambda: cid,
         "a-fragments-child": lambda: tracker.create(conn, "하위 이슈의 후속", size="S", parent_id=fid)}[target]()
    line = f"[조각 #{n} 발견] 남의 일"
    assert issues.handle_log(cid, {"text": [line]})[0] == 200
    assert tracker.coord_events_pending(conn) == [] and _no_coord_poke == []
    assert line in _log_texts(conn, cid)


@pytest.mark.parametrize("where", ["plain", "the-fragment-itself"])
def test_a_finding_head_on_an_ordinary_issue_is_only_a_log(conn, frag, monkeypatch, _no_coord_poke,
                                                           where):
    """발견 머리는 조정 이슈 로그에서만 뜻이 있다 — 일반 이슈나 조각 자신에 같은 머리를 남겨도 로그뿐이다
    (번호가 이 조각을 가리켜도 그렇다). 조정 이슈 판정이 먼저라 조각을 뒤지지도 않는다."""
    cid, fid = frag
    holder = tracker.create(conn, "일반", size="S") if where == "plain" else fid
    probed, real = [], coord.parent_coord
    monkeypatch.setattr(coord, "parent_coord", lambda *a, **kw: probed.append(a) or real(*a, **kw))
    line = f"[조각 #{fid} 발견] 조정 이슈 밖에 남겼다"
    assert issues.handle_log(holder, {"text": [line]})[0] == 200
    assert tracker.coord_events_pending(conn) == [] and _no_coord_poke == []
    assert line in _log_texts(conn, holder)
    assert probed == []


def test_two_finding_lines_in_one_call_are_two_events(conn, frag, _no_coord_poke):
    """한 번에 여러 줄을 보내면 머리가 있는 줄마다 사건 하나다(찌르기도 사건마다). 머리 없는 줄은 사건이
    아니다 — 로그에는 글 전체가 한 건으로 남는다."""
    cid, fid = frag
    fid2 = tracker.create(conn, "하위 이슈 둘", size="S", parent_id=cid)
    text = f"[조각 #{fid} 발견] 하나\n머리 없는 줄\n[조각 #{fid2} 발견] 둘"
    assert issues.handle_log(cid, {"text": [text]})[0] == 200
    assert _findings(conn) == [("finding", fid, cid, "하나"), ("finding", fid2, cid, "둘")]
    assert _no_coord_poke == [1, 1]
    assert text in _log_texts(conn, cid)


@pytest.mark.parametrize("raw, gist", [
    ("[조각 #{f} 발견]", "(요지 없음)"),
    ("[조각 #{f} 발견]   ", "(요지 없음)"),
    ("[조각 #{f} 발견]붙여 쓴 요지", "붙여 쓴 요지"),
    ("[조각 #{f} 발견]\t탭 뒤 요지", "탭 뒤 요지"),
    ("[조각 #{f} 발견]  앞뒤 공백  ", "앞뒤 공백"),
], ids=["no-gist", "blank-gist", "tight", "tab", "padded"])
def test_the_finding_line_form_reads_the_gist(conn, frag, _no_coord_poke, raw, gist):
    cid, fid = frag
    assert issues.handle_log(cid, {"text": [raw.format(f=fid)]})[0] == 200
    assert _findings(conn) == [("finding", fid, cid, gist)]


@pytest.mark.parametrize("raw", [
    "[조각 #{f} 발견됨] 머리가 다르다",
    "[조각 #{f}발견] 띄어쓰기가 없다",
    "하위 이슈 #{f} 발견: 괄호가 없다",
    "[조각 #0{f} 발견] 앞자리 0",
    "[조각 #{f} 발견 ] 닫는 괄호 앞 공백",
    "앞 줄\n  [조각 #{f} 발견] 들여쓴 줄",
    "[조각 #{f}] 발견이 없다",
], ids=["other-word", "no-space", "no-bracket", "leading-zero", "space-before-bracket", "indented",
        "no-word"])
def test_lines_that_are_not_the_finding_form_stay_logs(conn, frag, _no_coord_poke, raw):
    cid, fid = frag
    assert issues.handle_log(cid, {"text": [raw.format(f=fid)]})[0] == 200
    assert tracker.coord_events_pending(conn) == [] and _no_coord_poke == []


def test_a_failed_finding_check_does_not_block_the_log(conn, frag, monkeypatch, capsys,
                                                      _no_coord_poke):
    """번호가 이 조정 이슈의 조각인지 가리다 나는 오류도 로그 저장을 막지 않는다(결정 사건과 같은 규칙) —
    흔적은 journal 에 남는다."""
    cid, fid = frag

    def locked(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(coord, "parent_coord", locked)
    line = f"[조각 #{fid} 발견] 캐시 무효화 누락"
    code, _body, loc = issues.handle_log(cid, {"text": [line]})
    assert code == 200 and loc.startswith(f"/issues/{cid}")
    assert tracker.logs(conn, cid)[0]["text"] == line
    assert (f"[issues] 조정 사건 기록 실패(#{cid}): OperationalError: database is locked"
            in capsys.readouterr().err)
    assert tracker.coord_events_pending(conn) == [] and _no_coord_poke == []


def test_the_fragment_tail_writes_the_line_form_the_finding_regex_reads():
    """조각 발사문 꼬리가 적으라는 줄 꼴과 `coord.FINDING_RE` 가 갈리면 발견 줄이 조용히 사건이 안 된다 —
    꼬리의 명령에서 인용 안의 줄을 꺼내 정규식에 먹인다."""
    tail = issues.followup_block(902, 70, False, fragment_of=900)
    m = re.search(r'issue-log 900 "([^"]+)"', tail)
    assert m, "하위 이슈 꼬리에 조정 이슈로 남기는 issue-log 명령이 없다"
    got = coord.FINDING_RE.match(m.group(1).replace("<요지>", "캐시 무효화 누락"))
    assert got and (got.group(1), got.group(2)) == ("902", "캐시 무효화 누락")


# ── 배달(콘솔 안) ─────────────────────────────────────────────────────────────

@pytest.fixture
def slot(conn, frag, monkeypatch, tmp_path):
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    cid, fid = frag
    tracker.coord_slot_set(conn, SID_C, "cccccccc", 1)
    age_coord_slot(conn)                        # 방금 띄운 유예 밖(PF-T9b)
    tracker.add_session(conn, cid, "coord1", SID_C, "cccccccc", model="opus", effort="high")
    return alive, tmp_path


def _fakes(sent, tmp_path, ok=True):
    def post(sock, text):
        if not ok:
            import peersock
            raise peersock.PeerError("거부")
        sent.append(text)
    return dict(post=post,
                resume=lambda sid, prompt, cwd: sent.append(prompt) or (ok, "x"),
                agents_all=lambda: [{"id": "cccccccc", "sid": SID_C, "cwd": str(tmp_path)}],
                run=lambda *a, **k: pytest.fail("살아 있거나 멈춘 조정자면 새로 띄우지 않는다"))


def _live(alive):
    write_session(sessguard.root(), SID_C, pid=21, sock="/run/c.sock")
    alive[21] = "100"


def test_deliver_bundles_events_into_one_post(conn, frag, slot):
    alive, tmp = slot
    cid, fid = frag
    _live(alive)
    coord.record_event(conn, fid, "close", "완료 — a")
    coord.record_event(conn, fid, "merge", "abc1234")
    sent = []
    assert coord.deliver_all(conn=conn, **_fakes(sent, tmp)) == "posted"
    assert len(sent) == 1 and sent[0].startswith("[관제소 조정 사건 · 사용자 말 아님")
    assert "사용자가 보냄" not in sent[0] and sent[0].count("\n- [") == 2
    assert tracker.coord_events_pending(conn) == []


def test_a_finding_reaches_the_coordinator_as_a_finding(conn, frag, slot):
    """발견 줄은 닫힘·머지와 같은 길(우편 → 배달)로 조정자에게 가고, 사건 글에 「발견」으로 실린다."""
    alive, tmp = slot
    cid, fid = frag
    _live(alive)
    issues.handle_log(cid, {"text": [f"[조각 #{fid} 발견] 캐시 무효화 누락"]})
    sent = []
    assert coord.deliver_all(conn=conn, **_fakes(sent, tmp)) == "posted"
    assert len(sent) == 1 and sent[0].startswith("[관제소 조정 사건 · 사용자 말 아님")
    assert f"하위 이슈 #{fid} 발견: 캐시 무효화 누락" in sent[0]
    assert tracker.coord_events_pending(conn) == []


def test_two_deliveries_send_an_event_once(conn, frag, slot):
    """Review Focus 4 — 머지 워커와 감시 tick 이 거의 같은 때 찔러 배달이 겹쳐도 한 번만 간다. 첫 배달이
    소켓에 쓰는 동안 끼어든 둘째 배달(콘솔 잠금 밖 — 겹친 콘솔 프로세스)은 선점된 사건을 못 잡아 보낼
    것이 없고, 끝난 뒤의 배달도 보낼 것이 없다."""
    alive, tmp = slot
    cid, fid = frag
    _live(alive)
    coord.record_event(conn, fid, "close", "완료 — a")
    sent, inner = [], []

    def post(sock, text):
        other = tracker.connect()
        try:
            inner.append(coord._deliver_locked(other, **dict(_fakes(sent, tmp), registry=None,
                                                             alert=None)))
        finally:
            other.close()
        sent.append(text)
    assert coord.deliver_all(conn=conn, **dict(_fakes(sent, tmp), post=post)) == "posted"
    assert inner == ["none"] and len(sent) == 1
    assert coord.deliver_all(conn=conn, **_fakes(sent, tmp)) == "none" and len(sent) == 1


def test_stopped_coordinator_is_woken_with_the_events(conn, frag, slot):
    alive, tmp = slot
    cid, fid = frag
    coord.record_event(conn, fid, "close", "완료 — a")
    sent = []
    assert coord.deliver_all(conn=conn, **_fakes(sent, tmp)) == "woke"
    assert "하위 이슈 #" in sent[0] and tracker.coord_events_pending(conn) == []


@pytest.mark.parametrize("listed", [True, False], ids=["stopped", "gone"])
def test_a_delivery_right_after_a_launch_waits(conn, frag, slot, listed):
    """PF-T9c — 칸의 조정자를 띄운 지 유예(`sessionchat.RESUME_GRACE_S`) 안인데 레지스트리에 아직
    없으면 깨우지도 새로 띄우지도 않는다(`coord.call` 과 같은 칸 경로). 뜨는 중인 조정자를 이어 깨우면
    `--resume` 사본이 뜨고(#746), 새로 띄우면 조정자가 둘이 된다. 실패로 세지 않고 우편에 돌려 둔다
    — 다음 사건이나 5분 점검이 보낸다."""
    alive, tmp = slot
    cid, fid = frag
    tracker.coord_slot_set(conn, "", "cccccccc", 1)          # 방금 띄웠다 — sid 도 아직 모른다
    coord.record_event(conn, fid, "close", "완료 — a")
    fakes = dict(_fakes([], tmp), resume=lambda *a: pytest.fail("뜨는 중인 조정자를 깨웠다"))
    if not listed:
        fakes["agents_all"] = lambda: []
    assert coord.deliver_all(conn=conn, **fakes) == "waking"
    ev, = tracker.coord_events_pending(conn)
    assert ev["tries"] == 0 and ev["claimed_at"] is None
    # agents --all 에 보인 sid 는 채운다(같은 칸 경로)
    assert tracker.coord_slot(conn)["sid"] == (SID_C if listed else "")


def test_a_wake_held_by_another_request_returns_the_mail(conn, frag, slot):
    """다른 요청(세션 대화·/code·조정 호출)이 그 조정자를 깨우는 중이면 두 번 깨우지 않는다 — 실패로 세지
    않고 우편에 돌려 둔다."""
    import sessionchat
    alive, tmp = slot
    cid, fid = frag
    coord.record_event(conn, fid, "close", "완료 — a")
    assert sessionchat._claim_wake(SID_C)
    fakes = dict(_fakes([], tmp), resume=lambda *a: pytest.fail("두 번 깨웠다"))
    assert coord.deliver_all(conn=conn, **fakes) == "waking"
    assert tracker.coord_events_pending(conn)[0]["tries"] == 0


def test_a_vanished_coordinator_is_replaced_with_the_events_in_its_prompt(conn, frag, slot):
    """칸의 조정자를 이어 깨울 수 없으면 새 세대를 띄우고 사건을 그 발사문에 싣는다(spec 8절). 새 세대는
    칸 세션의 지난 발사 model·effort 를 물려받는다(`tracker.launch_row_of`)."""
    alive, tmp = slot
    cid, fid = frag
    coord.record_event(conn, fid, "close", "완료 — a")
    runs = []
    fakes = dict(_fakes([], tmp), agents_all=lambda: [],
                 run=lambda prompt, seq, **kw: runs.append((prompt, seq, kw)) or
                 ("coord2", 0, "backgrounded · dddddddd · x"))
    assert coord.deliver_all(conn=conn, **fakes) == "launched"
    (prompt, seq, kw), = runs
    assert seq == "coord2" and (kw["model"], kw["effort"]) == ("opus", "high")
    assert f"하위 이슈 #{fid} 닫힘: 완료 — a" in prompt and "하위 이슈 사건" in prompt
    assert tracker.coord_events_pending(conn) == []
    assert (tracker.coord_slot(conn)["bg_id"], tracker.coord_slot(conn)["gen"]) == ("dddddddd", 2)


def test_a_failed_replacement_counts_as_a_failed_delivery(conn, frag, slot):
    alive, tmp = slot
    cid, fid = frag
    coord.record_event(conn, fid, "close", "x")
    fakes = dict(_fakes([], tmp), agents_all=lambda: [],
                 run=lambda prompt, seq, **kw: ("x", 1, "boom"))
    assert coord.deliver_all(conn=conn, **fakes) == "failed"
    assert tracker.coord_events_pending(conn)[0]["tries"] == 1
    assert tracker.coord_slot(conn)["bg_id"] == "cccccccc"


def test_failures_count_and_alert_once_on_the_fifth(conn, frag, slot):
    alive, tmp = slot
    cid, fid = frag
    _live(alive)
    coord.record_event(conn, fid, "close", "완료 — a")
    alerts = []
    for _ in range(6):
        out = coord.deliver_all(conn=conn, alert=lambda rows, why: alerts.append(why),
                                **_fakes([], tmp, ok=False))
        assert out == "failed"
    assert len(alerts) == 1 and tracker.coord_events_pending(conn)[0]["tries"] == 6
    assert alerts == ["소켓 — 거부"]


def test_the_fifth_failure_reaches_a_human_through_notify(conn, frag, slot, monkeypatch):
    """리뷰 Minor 2 — 위 테스트는 `alert=` 를 주입해 진짜 알림(`_alert_undelivered`)을 안 지난다. 여기서는
    `notify.emit` 만 덮어 진짜 알림이 종류 `coord`·조정 이슈 번호·5번 실패 본문으로 나가는지 잰다."""
    alive, tmp = slot
    cid, fid = frag
    _live(alive)
    coord.record_event(conn, fid, "close", "완료 — a")
    sent = []
    monkeypatch.setattr(notify, "emit",
                        lambda kind, title, **kw: sent.append((kind, title, kw)) or True)
    for _ in range(coord.DELIVER_ALERT_TRIES):
        assert coord.deliver_all(conn=conn, **_fakes([], tmp, ok=False)) == "failed"
    (kind, title, kw), = sent
    assert (kind, kw["issue_id"], kw["prio"]) == ("coord", cid, 4)
    assert title == "🧭 이슈 조정자에게 사건을 못 보냈다(1건)"
    assert kw["body"] == "5번 실패 — 소켓 — 거부"
    assert kw["url"] == f"{coord.OPS_SVC_BASE}/issues/{cid}"


def test_an_unreachable_agents_list_counts_as_a_failed_delivery(conn, frag, slot):
    """칸 세션의 상태를 못 물어봤으면 「없다」로 접어 새 세대를 띄우지 않는다."""
    alive, tmp = slot
    cid, fid = frag
    coord.record_event(conn, fid, "close", "x")

    def down():
        raise RuntimeError("agents --all 조회 실패(rc=255)")
    assert coord.deliver_all(conn=conn, **dict(_fakes([], tmp), agents_all=down)) == "failed"
    assert tracker.coord_events_pending(conn)[0]["tries"] == 1


def test_no_coordinator_keeps_the_mail(conn, frag):
    cid, fid = frag
    coord.record_event(conn, fid, "close", "x")
    assert coord.deliver_all(conn=conn) == "no-coordinator"
    assert len(tracker.coord_events_pending(conn)) == 1


def test_a_delivery_that_cannot_open_the_db_releases_the_lock(monkeypatch):
    """배달 잠금(`_LOCK`)은 DB 연결을 못 열어도 풀린다 — 안 풀리면 그 뒤의 조정자 호출(`call` 은 기다림
    상한 없이 잡는다)이 모두 영영 선다."""
    def broken(path=None):
        raise sqlite3.OperationalError("unable to open database file")
    monkeypatch.setattr(tracker, "connect", broken)
    with pytest.raises(sqlite3.OperationalError):
        coord.deliver_all()
    free = coord._LOCK.acquire(blocking=False)
    coord._LOCK.release()          # 어느 쪽이든 풀고 끝낸다 — 남으면 뒤 테스트의 call 이 선다
    assert free


def test_deliver_async_hands_the_delivery_to_a_daemon_thread(monkeypatch):
    done, seen = threading.Event(), []

    def fake(**kw):
        t = threading.current_thread()
        seen.append((t.name, t.daemon, kw))
        done.set()
        return "none"
    monkeypatch.setattr(coord, "deliver_all", fake)
    _REAL_COORD_DELIVER_ASYNC()
    assert done.wait(5) and seen == [("coord-deliver", True, {})]


# ── 콘솔 라우트 ──────────────────────────────────────────────────────────────

def test_deliver_route_is_registered(monkeypatch, _no_coord_deliver_thread):
    """표의 행(PF-F6 — 이름은 ASCII)과 갈래 둘 다 잰다 — 접두만 재면 `deliver` 갈래가 없어도 초록이다."""
    import console
    r = console.POST_ROUTES.resolve("POST", "/api/coord/deliver")
    assert r is not None and r.auth == "header" and r.resp == "json"
    assert r.label == "/api/coord/<action>"
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    with LiveConsole() as lc:
        status, _h, body = lc.request("POST", "/api/coord/deliver", {"X-Watchdog-Token": "t0ken"})
        assert (status, json.loads(body)) == (202, {"ok": True, "msg": "queued"})
        status, _h, body = lc.request("POST", "/api/coord/nope", {"X-Watchdog-Token": "t0ken"})
        assert (status, json.loads(body)) == (404, {"ok": False, "msg": "모르는 동작이다: nope"})
    assert _no_coord_deliver_thread == [1]


def test_call_route_is_wired(monkeypatch):
    import console
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    with LiveConsole() as lc:
        status, _h, body = lc.request("POST", "/api/coord/call?iid=x",
                                      {"X-Watchdog-Token": "t0ken"})
    assert status == 400 and json.loads(body)["msg"].startswith("launch-failed: ")


# ── 찌르기·콘솔 경유 호출(콘솔 밖) — 전송은 주입한다 ─────────────────────────

class _Resp:
    def __init__(self, status=200, body=b""):
        self.status, self._body = status, body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def token_file(monkeypatch, tmp_path):
    p = tmp_path / "token"
    p.write_text("t0ken\n", encoding="utf-8")
    monkeypatch.setattr(config, "TOKEN_PATH", str(p))
    return p


def _http_error(status, body):
    return urllib.error.HTTPError("http://x", status, "x", {}, io.BytesIO(body))


def test_poke_outside_the_console_asks_the_deliver_route(token_file):
    sent = []

    def urlopen(req, timeout):
        sent.append((req.full_url, req.get_method(), req.get_header("X-watchdog-token"),
                     req.data, timeout))
        return _Resp(202)
    assert _REAL_COORD_POKE(urlopen=urlopen) is True
    assert sent == [(f"{coord.OPS_SVC_BASE}/api/coord/deliver", "POST", "t0ken", b"",
                     coord.POKE_TIMEOUT_S)]


@pytest.mark.parametrize("boom", [lambda: _http_error(403, b'{"error": "x"}'),
                                  lambda: urllib.error.URLError("refused"), TimeoutError],
                         ids=["403", "refused", "timeout"])
def test_poke_failures_are_false_not_exceptions(token_file, boom):
    def urlopen(req, timeout):
        raise boom()
    assert _REAL_COORD_POKE(urlopen=urlopen) is False


def test_poke_without_a_token_does_not_ask(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TOKEN_PATH", str(tmp_path / "없음"))
    assert _REAL_COORD_POKE(urlopen=lambda req, timeout: pytest.fail("토큰 없이 물었다")) is False


def test_poke_inside_the_console_starts_the_delivery_without_http(monkeypatch,
                                                                  _no_coord_deliver_thread):
    """콘솔 안(닫기·결정 로그·머지 버튼)의 찌르기는 자기에게 HTTP 를 하지 않고 배달 스레드를 띄운다."""
    monkeypatch.setattr(coord, "IN_CONSOLE", True)
    assert _REAL_COORD_POKE(urlopen=lambda req, timeout: pytest.fail("콘솔이 자기에게 물었다"))
    assert _no_coord_deliver_thread == [1]


def test_call_via_console_asks_the_call_route_and_hands_back_its_line(token_file):
    seen = []
    took = "launched · cccccccc (1세대 이슈 조정 세션 — 글)"

    def urlopen(req, timeout):
        seen.append((req, timeout))
        return _Resp(200, json.dumps({"ok": True, "msg": took}, ensure_ascii=False).encode())
    assert _REAL_COORD_CALL_VIA_CONSOLE(None, 7, who="push 재개", model="sonnet", effort="low",
                                        urlopen=urlopen) == (True, took)
    (req, timeout), = seen
    u = urllib.parse.urlsplit(req.full_url)
    assert f"{u.scheme}://{u.netloc}" == coord.OPS_SVC_BASE and u.path == "/api/coord/call"
    assert urllib.parse.parse_qs(u.query) == {"iid": ["7"], "who": ["push 재개"],
                                              "model": ["sonnet"], "effort": ["low"]}
    assert (req.get_method(), req.data, req.get_header("X-watchdog-token")) == ("POST", b"", "t0ken")
    assert timeout == coord.CALL_VIA_CONSOLE_TIMEOUT_S == 90


FAIL = "launch-failed: 콘솔에 못 물어봄 — "


@pytest.mark.parametrize("answer, want", [
    ((200, {"ok": False, "msg": "launch-blocked: 이슈 조정 세션 상태를 못 물어봤다 — rc=255"}),
     "launch-blocked: 이슈 조정 세션 상태를 못 물어봤다 — rc=255"),
    ((500, {"ok": False, "msg": "launch-failed: 이슈 조정자 호출 실패 — OperationalError: x"}),
     "launch-failed: 이슈 조정자 호출 실패 — OperationalError: x"),
    ((403, {"error": "토큰 불일치"}), FAIL + "HTTP 403 토큰 불일치"),
    ((404, {"ok": False, "msg": "모르는 동작이다: call"}), FAIL + "HTTP 404 모르는 동작이다: call"),
    ((200, "<html>옛 관제소</html>"), FAIL + "HTTP 200 <html>옛 관제소</html>"),
    (urllib.error.URLError("refused"), FAIL + "<urlopen error refused>"),
    (TimeoutError(), FAIL + "TimeoutError"),
], ids=["refused-line", "failed-line", "403", "old-console", "not-json", "unreachable", "timeout"])
def test_call_via_console_failures_are_lines(token_file, answer, want):
    """콘솔이 실은 줄(`launched…`·`launch-…`)만 그대로 쓴다. 토큰 거절·이 동작을 모르는 옛 콘솔·JSON 이
    아닌 답·닿지 못함·시간 초과는 `콘솔에 못 물어봄` 실패 줄이다(재개 호출자가 표식을 남긴다)."""
    def urlopen(req, timeout):
        if isinstance(answer, Exception):
            raise answer
        status, obj = answer
        body = (obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)).encode()
        if status >= 400:
            raise _http_error(status, body)
        return _Resp(status, body)
    assert _REAL_COORD_CALL_VIA_CONSOLE(None, 7, who="w", model="", effort="",
                                        urlopen=urlopen) == (False, want)


def test_call_via_console_without_a_token_does_not_ask(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "TOKEN_PATH", str(tmp_path / "없음"))
    ok, line = _REAL_COORD_CALL_VIA_CONSOLE(
        None, 7, who="w", model="", effort="",
        urlopen=lambda req, timeout: pytest.fail("토큰 없이 물었다"))
    assert not ok and line.startswith(FAIL + "토큰이 없다")


# ── tick.py 5분 점검 ─────────────────────────────────────────────────────────

def test_tick_pokes_only_while_mail_is_waiting(conn, frag, _no_coord_poke):
    """못 보낸 사건이 있을 때만 찌른다 — 빈 찌르기 하나하나가 콘솔 접근 기록(ops.log)에 줄로 쌓인다."""
    import tick
    cid, fid = frag
    assert tick.poke_coord_mail(conn) is False and _no_coord_poke == []
    coord.record_event(conn, fid, "close", "x")
    assert tick.poke_coord_mail(conn) is True and _no_coord_poke == [1]


def test_tick_main_is_wired_to_poke_coord_mail():
    """`tick.main()` 은 세션 목록 ssh·실 DB 까지 건드려 스텁 없이는 못 부르므로 배선만 본다 — 소스를
    AST 로 읽어 `poke_coord_mail` 호출이 예외를 받아 찍는 try 안에 있는지 잰다(들여쓰기·줄바꿈에
    안 매인다). 우편이 있을 때만 찌르는 판단은 바로 위 테스트가 잰다."""
    import tick
    tree = ast.parse(textwrap.dedent(inspect.getsource(tick.main)))

    def calls(node, name):
        return any(isinstance(n, ast.Call)
                   and name in (getattr(n.func, "id", None), getattr(n.func, "attr", None))
                   for n in ast.walk(node))
    guarded = [t for t in ast.walk(tree) if isinstance(t, ast.Try)
               and any(calls(s, "poke_coord_mail") for s in t.body)
               and any("조정 사건 찌르기 실패" in ast.unparse(h) for h in t.handlers)]
    assert len(guarded) == 1
