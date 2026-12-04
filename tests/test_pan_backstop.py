"""이슈 #1779 판 2 D5 — 회차 백스톱은 이 이슈의 마지막 머지 착지 뒤 회차만 센다.

머지는 진전이다. 판을 여럿 머지하며 한 이슈로 가는 트랙은 회차가 12 를 넘기 쉬운데, 이슈 평생의
회차를 세면 진전하는 트랙도 백스톱에 걸린다. 진전 없이 도는 폭주는 여전히 12 에서 선다. 걸리면
응답만이 아니라 이슈 로그에도 한 줄을 남긴다(판 3 매일 점검이 그 줄을 센다)."""
import issues
import tracker

_SCOPE_TEXT = "A 를 한다\n- 밖: B 는 밖"
_BEFORE = "2026-11-01T10:00:00"     # 착지 앞 회차
_LANDED = "2026-11-02T10:00:00"     # 머지 착지
_AFTER = "2026-11-03T10:00:00"      # 착지 뒤 회차


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    seen = []
    monkeypatch.setattr(
        issues, "_auto_launch",
        lambda conn, iid, last, **k: seen.append(last) or "launched · zzzz")
    conn = tracker.connect()
    iid = tracker.create(conn, "판", body=issues.apply_scope("", _SCOPE_TEXT), size="M")
    return conn, iid, seen


def _rounds(conn, iid, n, at):
    for _ in range(n):
        sid = tracker.add_session(conn, iid, "t", auto_next=1)
        conn.execute("UPDATE issue_session SET created=? WHERE id=?", (at, sid))
    conn.commit()


def _land(conn, iid, at, branch="worktree-pan"):
    rid = tracker.merge_req_create(conn, iid, branch, "초록")
    assert rid
    assert tracker.merge_req_mark(conn, rid, "merged", "abc1234 머지 완료")
    conn.execute("UPDATE merge_request SET updated=? WHERE id=?", (at, rid))
    conn.commit()


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def test_rounds_counted_after_last_landing(tmp_path, monkeypatch):
    """착지 앞 12회차는 안 센다 — 착지 뒤 1회차뿐이라 이어달리기가 뜬다."""
    conn, iid, seen = _setup(tmp_path, monkeypatch)
    _rounds(conn, iid, issues.MAX_AUTO_CHAIN, _BEFORE)
    _land(conn, iid, _LANDED)
    _rounds(conn, iid, 1, _AFTER)
    assert issues.last_landing_at(conn, iid) == _LANDED
    assert issues.rounds_since_landing(conn, iid) == 1
    conn.close()
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert "launch-skipped" not in text
    assert len(seen) == 1
    assert "launched · zzzz" in text


def test_backstop_trips_and_logs_after_landing(tmp_path, monkeypatch):
    """착지 뒤 12회차면 진전 없는 폭주다 — 발사를 접고 이슈 로그에 한 줄을 남긴다."""
    conn, iid, seen = _setup(tmp_path, monkeypatch)
    _rounds(conn, iid, 3, _BEFORE)
    _land(conn, iid, _LANDED)
    _rounds(conn, iid, issues.MAX_AUTO_CHAIN, _AFTER)
    assert issues.rounds_since_landing(conn, iid) == issues.MAX_AUTO_CHAIN
    conn.close()
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert seen == []
    assert (f"launch-skipped: 회차가 {issues.MAX_AUTO_CHAIN}회 — 폭주 백스톱"
            "(발사는 관제소에서)") in text
    assert "이 이슈는 닫지 마라" in text
    conn = tracker.connect()
    logs = _logs(conn, iid)
    conn.close()
    want = (f"{issues.BACKSTOP_TAG} 마지막 머지 착지 뒤 회차 {issues.MAX_AUTO_CHAIN}회"
            " — 발사 안 함(발사는 관제소에서)")
    assert want in logs
    assert issues.BACKSTOP_TAG == "[이어가기 백스톱]"
    assert any(t.startswith("[이어가기 백스톱] 마지막 머지 착지 뒤 회차 12회") for t in logs)


def test_no_landing_counts_every_row(tmp_path, monkeypatch):
    """머지가 한 번도 없으면 지금처럼 전부 센다 — 착지 아닌 요청(실패·대기)도 착지가 아니다."""
    conn, iid, seen = _setup(tmp_path, monkeypatch)
    _rounds(conn, iid, issues.MAX_AUTO_CHAIN, _BEFORE)
    rid = tracker.merge_req_create(conn, iid, "worktree-failed", "초록")
    assert tracker.merge_req_mark(conn, rid, "failed", "게이트 빨강")
    other = tracker.create(conn, "남의 이슈", size="M")
    _land(conn, other, _LANDED, branch="worktree-other")
    assert issues.last_landing_at(conn, iid) == ""
    assert issues.rounds_since_landing(conn, iid) == issues.MAX_AUTO_CHAIN
    conn.close()
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert seen == []
    assert f"launch-skipped: 회차가 {issues.MAX_AUTO_CHAIN}회" in text
    conn = tracker.connect()
    assert any(t.startswith(issues.BACKSTOP_TAG) for t in _logs(conn, iid))
    conn.close()


def test_same_second_round_is_counted(tmp_path, monkeypatch):
    """착지와 같은 초에 시작한 회차는 착지 뒤 회차다 — 착지 깨우기가 그 틱에 띄운 회차가 1회차다(controller 룰링)."""
    conn, iid, seen = _setup(tmp_path, monkeypatch)
    _rounds(conn, iid, 3, _BEFORE)
    _land(conn, iid, _LANDED)
    _rounds(conn, iid, 1, _LANDED)
    assert issues.rounds_since_landing(conn, iid) == 1
    conn.close()


def test_eleven_rounds_after_landing_still_launches(tmp_path, monkeypatch):
    """같은 초 회차를 넣어 착지 뒤 11회차면 아직 백스톱 아래다 — 열둘째 회차가 뜬다."""
    conn, iid, seen = _setup(tmp_path, monkeypatch)
    _land(conn, iid, _LANDED)
    _rounds(conn, iid, 1, _LANDED)
    _rounds(conn, iid, issues.MAX_AUTO_CHAIN - 2, _AFTER)
    assert issues.rounds_since_landing(conn, iid) == issues.MAX_AUTO_CHAIN - 1
    conn.close()
    code, text = issues.handle_handoff_api(iid, "잔여", "")
    assert code == 200
    assert "launch-skipped" not in text
    assert len(seen) == 1


def test_later_of_two_landings_is_the_baseline(tmp_path, monkeypatch):
    conn, iid, seen = _setup(tmp_path, monkeypatch)
    _land(conn, iid, _BEFORE, branch="worktree-pan-a")
    _rounds(conn, iid, 5, _LANDED)
    _land(conn, iid, _AFTER, branch="worktree-pan-b")
    _rounds(conn, iid, 2, "2026-11-04T10:00:00")
    assert issues.last_landing_at(conn, iid) == _AFTER
    assert issues.rounds_since_landing(conn, iid) == 2
    conn.close()
