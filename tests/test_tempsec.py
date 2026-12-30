"""임시 조수(이슈 #20111 판 3) — 서버 알맹이(`tempsec`)와 이슈 경로에 닿는 자리(꼬리·백스톱·다음 판·후속·닫기 게이트와 결과 줄).

발사는 루트 conftest 의 `dispatch.run_claude` 대역 자리를 이 파일의 `launched` 가 받는다 — 진짜 세션은 띄우지 않는다."""
import os
import re
import time

import pytest

import dispatch
import helpers
import issues
import notify
import prompt_pieces
import repos
import said
import secretary
import secretary_ledger
import sessguard
import sessionchat
import sessionchat_data as sd
import tempsec
import tracker
import transcript
import transcript_data as td

BG = "0a1b2c3d"
CALLER = sd.SID[:8]
TEMP_GUIDE = "## 이 세션은 관제소의 임시 조수다"
TEMP_TAIL = "## 끝내는 법 (임시 조수)"


@pytest.fixture
def launched(monkeypatch):
    """발사 대역 — 받은 발사문을 쌓는다."""
    got = []

    def run_claude(prompt, seq, **kw):
        got.append(prompt)
        return f"subexec-{seq}", 0, f"backgrounded · {BG} · x"
    monkeypatch.setattr(dispatch, "run_claude", run_claude)
    return got


@pytest.fixture
def reg(tmp_path, monkeypatch):
    """세션을 살리는 함수 — `reg((bg, status), …)` 면 그 bg 들만 산다. 판정은 진짜 등록부 읽기다."""
    root = tmp_path / "reg"
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(root))
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")

    def put(*live):
        for f in root.glob("*.json") if root.exists() else ():
            f.unlink()
        for n, (bg, status) in enumerate(live):
            helpers.write_session(str(root), f"{bg}-1111-4222-8333-444444444444", pid=4242 + n, status=status)
    put()
    return put


@pytest.fixture
def sent(monkeypatch):
    """알림 대역 — (종류, 제목, 칸) 을 쌓는다."""
    got = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.append((kind, title, kw)) or True)
    return got


@pytest.fixture(autouse=True)
def _fresh_missing():
    tempsec._MISSING.clear()
    yield
    tempsec._MISSING.clear()


def _sec(conn, tags=None):
    """조수 이슈 → 번호. 기본 열쇠는 「저장소 없음」(이 시험들의 `secretary.default_key`)이다."""
    return tracker.create(conn, secretary.title_for(conn, repos.NO_REPO), body="조수 본문", tags=repos.with_tag(secretary_ledger.TAG, repos.NO_REPO) if tags is None else tags, owner="me",
                          size="S")


def _temp(conn, sec, text="타워 디스크 봐 줘", files=()):
    with tempsec.lock():
        return tempsec.create_child(conn, sec, text, list(files))


def _texts(conn, iid):
    return [e["text"] for e in tracker.logs(conn, iid)]


def _count(conn):
    return conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0]


# ── 이름·요지·만들기 ────────────────────────────────────────────────────


def test_names():
    assert (secretary.NAME, tempsec.NAME) == ("조수", "임시 조수")
    assert tempsec.RESULT_HEAD == secretary.RESULT_HEAD == "[임시 조수 결과]"
    assert tempsec.MODE == issues.TEMP_SECRETARY_MODE == "secretary-temp"


def test_gist_cuts_first_line_and_names_files():
    assert tempsec.gist("타워 디스크\n둘째 줄", []) == "타워 디스크"
    assert tempsec.gist("", [("a.png", "image/png")]) == "사진 1장"
    assert tempsec.gist("", [("a.png", "image/png"), ("b.log", "text/plain")]) == "파일 2개"
    assert tempsec.gist("가" * 50, []) == "가" * 40 + "…"
    assert tempsec.gist("\n  \n  둘째 줄이 첫 글  \n", []) == "둘째 줄이 첫 글"
    assert tempsec.gist("가" * 40, []) == "가" * 40


@pytest.mark.parametrize("parent_tags,want", [(f"{secretary_ledger.TAG},repo:aa", {"임시조수", "repo:aa"}),
                                              (secretary_ledger.TAG, {"임시조수"})])
def test_create_child_tags_title_parent(conn, parent_tags, want):
    sec = _sec(conn, parent_tags)
    cid = _temp(conn, sec, "타워 디스크\n둘째 줄")
    row = tracker.get(conn, cid)
    assert row["title"] == "[임시 조수] 타워 디스크"
    assert set(row["tags"].split(",")) == want
    assert (row["parent_id"], row["owner"], row["size"], row["body"]) == (sec, "me", "S", "타워 디스크\n둘째 줄")
    assert (row["launch_model"], row["launch_effort"]) == ("opus", "high")
    assert row["src_kind"] == "web"


def test_temp_is_not_secretary(conn):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    child = tracker.get(conn, cid)
    assert secretary_ledger.is_temp(child) and secretary_ledger.is_any(child)
    assert not secretary_ledger.is_secretary(child)
    assert secretary.find_open(conn)["id"] == sec
    near = tracker.get(conn, tracker.create(conn, "x", size="S", tags="임시조수실"))
    assert not secretary_ledger.is_temp(near) and not secretary_ledger.is_any(near)
    assert not secretary_ledger.is_temp(None) and not secretary_ledger.is_any(None)
    assert sessionchat.forwards(child) and sessionchat.forwards(tracker.get(conn, sec))


def test_temp_launch_mode_is_not_generation(conn, launched, reg):
    """띄운 임시 조수는 조수 세대가 아니다 — 살려 둠이 안 켜지고, 산 채로 있어도 조수 시작을 막지 않는다(둘째 조수로 안 뜬다)."""
    sec = _sec(conn)
    cid = _temp(conn, sec)
    res = tempsec.launch(conn, cid)
    assert (res.kind, res.bg) == ("ok", BG)
    prompt = launched.pop()
    assert TEMP_GUIDE in prompt and prompt.count(TEMP_TAIL) == 1
    assert "## 세대를 이어 가는 법 (조수)" not in prompt and "조수 1세대" not in prompt
    prompt_pieces.fill_machine(prompt)                          # 실행기가 거절할 자리표시가 남지 않았다
    assert [r["keep"] for r in conn.execute("SELECT keep FROM issue_session WHERE issue_id=?", (cid,))] == [0]
    reg((BG, "idle"))
    assert not issues._secretary_generation(conn, cid, BG)
    assert secretary._guard(conn, None, repos.NO_REPO).ok        # 다른 이슈에 산 조수가 있다고 보지 않는다
    assert secretary._hidden(conn, sessguard.registry_rows(), repos.NO_REPO) == ""


def test_open_rows_counts_only_open_temps(conn):
    sec = _sec(conn)
    a, b, c = (_temp(conn, sec, t) for t in ("하나", "둘", "셋"))
    tracker.update(conn, b, state="done")
    tracker.create(conn, "비슷한 태그", size="S", tags="임시조수실")
    assert [r["id"] for r in tempsec.open_rows(conn)] == [a, c]


# ── 사슬 — 백스톱·다음 판·후속 ─────────────────────────────────────────


def test_backstop_ignores_temp_children(conn, launched):
    sec = _sec(conn)
    for k in range(issues.MAX_AUTO_CHAIN):
        _temp(conn, sec, f"부탁 {k}")
    assert issues._backstop_chain_len(conn, sec) == (1, 0)
    line = issues._auto_launch(conn, sec, {}, auto_next=False)
    assert line.startswith(f"launched · {BG}"), line


def test_next_open_pan_skips_temp_siblings(conn, launched, sent):
    sec = _sec(conn)
    a, b = _temp(conn, sec, "하나"), _temp(conn, sec, "둘")
    assert issues._next_open_pan(conn, a) is None and issues._next_open_pan(conn, sec) is None
    code, text = issues.handle_close_api(a, "다 했다", no_report="임시 조수", end="완료")
    assert code == 200 and "next:" not in text, text
    assert launched == [] and tracker.sessions_for(conn, b) == []


def test_followup_does_not_inherit_temp_tag(conn):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.update(conn, cid, tags="임시조수,관제소")
    issues.handle_followup(cid, {"title": ["화면 후속"], "size": ["S"]})
    new = conn.execute("SELECT id FROM issue WHERE title='화면 후속'").fetchone()["id"]
    tags = tracker.get(conn, new)["tags"].split(",")
    assert "임시조수" not in tags and "관제소" in tags
    assert issues._strip_wait("임시조수,관제소") == "관제소"


def test_followup_from_temp_refused(conn, launched):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    before = (_count(conn), _texts(conn, cid))
    code, text = issues.handle_handoff_api(cid, "잔여", "본문", size="S")
    assert code == 409 and f"issue-close {cid}" in text and "issue-new" in text, text
    assert (_count(conn), _texts(conn, cid)) == before and launched == []


# ── 닫기 ────────────────────────────────────────────────────────────────


def test_close_writes_result_line_and_notifies(conn, sent):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_session(conn, cid, "t", "", BG, notify=1)
    code, text = issues.handle_close_api(cid, "디스크 92% — #77 로 띄웠다\n둘째 줄", no_report="임시 조수", end="완료")
    assert code == 200, text
    row = tracker.get(conn, cid)
    assert (row["state"], row["end_kind"]) == ("done", "완료")
    assert _texts(conn, sec)[0] == f"[임시 조수 결과] #{cid} 디스크 92% — #77 로 띄웠다"
    (kind, title, kw), = sent
    assert (kind, title, kw["body"], kw["issue_id"]) == ("report_done", "임시 조수가 끝냈다", "디스크 92% — #77 로 띄웠다", cid)
    assert kw["url"].endswith(f"/secretary/{cid}")
    # 다시 닫아도(재시도) 줄과 알림이 또 생기지 않는다
    assert issues.handle_close_api(cid, "다 했다", no_report="임시 조수", end="완료")[0] == 200
    assert sum(t.startswith("[임시 조수 결과]") for t in _texts(conn, sec)) == 1 and len(sent) == 1


def test_close_sends_only_the_temp_notice_when_the_chain_is_done(conn, sent):
    """조수 이슈가 닫혀 있으면 사슬 완주 알림이 겹친다 — 임시 조수는 결과 알림 하나만 낸다."""
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_session(conn, cid, "t", "", BG, notify=1)
    tracker.update(conn, sec, state="done")
    assert issues.handle_close_api(cid, "", no_report="임시 조수", end="완료")[0] == 200
    assert [(k, t) for k, t, _kw in sent] == [("report_done", "임시 조수가 끝냈다")]
    assert _texts(conn, sec)[0] == f"[임시 조수 결과] #{cid} 결론 없이 닫았다"


def test_ordinary_child_close_is_unchanged(conn, sent):
    """조수 이슈 밑이어도 임시 조수가 아닌 자식은 결과 줄을 안 남긴다."""
    sec = _sec(conn)
    kid = tracker.create(conn, "보통 자식", size="S", parent_id=sec)
    assert issues.handle_close_api(kid, "끝", no_report="작은 일", end="완료")[0] == 200
    assert not any(t.startswith("[임시 조수 결과]") for t in _texts(conn, sec))
    assert not any(t == "임시 조수가 끝냈다" for _k, t, _kw in sent)


def _said(conn, iid, state="sent", mid="c0000000a", text="이것도 봐 줘"):
    return tracker.add_session_chat(conn, iid, sd.SID, mid, "socket", text, [], state=state)


def test_close_refused_with_unread(conn, sent, tmp_path, monkeypatch):
    """끝난 뒤 보내기로 들고 있는 글(`after`)이나, 닿았지만 큐에 남은 글이 있으면 닫지 않는다 — 읽으면 닫힌다."""
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_session(conn, cid, "t", sd.SID, CALLER)

    def close():
        return issues.handle_close_api(cid, "다 했다", no_report="임시 조수", end="완료")
    held = _said(conn, cid, state="after")
    assert close() == (409, issues.TEMP_UNREAD_REFUSAL)
    conn.execute("UPDATE issue_session_chat SET state='sent' WHERE id=?", (held,))
    conn.commit()
    body = sessionchat.forward_body(cid, "c0000000a", "이것도 봐 줘", [])
    ts = transcript._utc_iso(time.time() - 60)
    enq = td.queue_op("enqueue", body, ts=ts)
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작", ts=ts), enq])
    assert close() == (409, issues.TEMP_UNREAD_REFUSAL)
    assert tracker.get(conn, cid)["state"] == "open" and not any("[임시 조수 결과]" in t for t in _texts(conn, sec))
    assert sent == []
    sd.rows_file(tmp_path, monkeypatch, [td.user("시작", ts=ts), enq,
                                         td.queue_op("remove", body, ts=ts, reason="absorbed_mid_turn")])
    for a in said.bare(conn, cid):                      # 읽은 말은 처리도 남겨야 닫힌다(이슈 #20836)
        said.mark(conn, cid, a.mid, "요청아님")
    assert close()[0] == 200 and tracker.get(conn, cid)["state"] == "done"


def test_close_measures_again_right_before_done(conn, sent, monkeypatch):
    """게이트를 지나는 사이에 사람이 덧붙였으면 `done` 을 쓰기 직전에 다시 걸린다."""
    sec = _sec(conn)
    cid = _temp(conn, sec)
    counts = iter([0, 1])
    monkeypatch.setattr(issues, "_temp_unread", lambda c, i: next(counts))
    assert issues.handle_close_api(cid, "다 했다", no_report="임시 조수", end="완료") == (409, issues.TEMP_UNREAD_REFUSAL)
    assert tracker.get(conn, cid)["state"] == "open" and sent == []


# ── 접기 ────────────────────────────────────────────────────────────────


def test_fold_stops_session_and_closes(conn, reg):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_session(conn, cid, "t", "", BG)
    stopped = []

    def stop(bg):
        stopped.append(bg)
        return True, "정지 확인"
    reg((BG, "busy"))
    code, text = tempsec.fold(conn, cid, stop=stop)
    assert code == 409 and "일하는 중" in text and stopped == [] and tracker.get(conn, cid)["state"] == "open"
    reg((BG, "idle"))
    assert tempsec.fold(conn, cid, stop=stop)[0] == 200
    row = tracker.get(conn, cid)
    assert stopped == [BG] and (row["state"], row["end_kind"]) == ("done", "절단")
    assert _texts(conn, sec)[0] == f"[임시 조수 접음] #{cid} 사람이 부탁을 접었다"
    assert tempsec.fold(conn, cid, stop=stop)[0] == 409                 # 이미 닫혔다
    assert tempsec.fold(conn, sec, stop=stop)[0] == 404                 # 임시 조수가 아니다


def test_fold_without_live_session_just_closes(conn, reg):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_session(conn, cid, "t", "", BG)
    assert tempsec.fold(conn, cid, stop=lambda bg: pytest.fail("끌 세션이 없다"))[0] == 200
    assert tracker.get(conn, cid)["state"] == "done"


def test_fold_drops_open_decisions(conn, reg):
    """결정 카드를 올리고 답을 기다리던 임시 조수를 접으면 그 결정은 `dropped` 로 걷힌다 — 닫힌 이슈의 결정이 결정함·메뉴 숫자에 남지 않는다."""
    import menucount
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_decision(conn, cid, title="어느 쪽?", body="고르기", options=["가", "나"])
    assert [r["issue_id"] for r in tracker.decisions(conn, state="open")] == [cid]
    assert tempsec.fold(conn, cid, stop=lambda bg: pytest.fail("끌 세션이 없다"))[0] == 200
    assert tracker.unanswered_decisions(conn, cid) == [] and tracker.decisions(conn, state="open") == []
    assert [r["state"] for r in tracker.decisions(conn, cid)] == ["dropped"]
    assert all(r["iid"] != cid for r in menucount.decision_count(conn)[1])
    assert any(t.startswith("[결정 폐기] 사람이 부탁을 접었다 — 미응답 1건") for t in _texts(conn, cid))


def test_fold_refuses_when_registry_unreadable(conn, monkeypatch):
    sec = _sec(conn)
    cid = _temp(conn, sec)
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "reg"))      # 폴더 아님 = 못 읽음
    code, _text = tempsec.fold(conn, cid, stop=lambda bg: pytest.fail("모르면 안 끈다"))
    assert code == 503 and tracker.get(conn, cid)["state"] == "open" and _texts(conn, sec) == []


# ── 쓸기 ────────────────────────────────────────────────────────────────


def _row(bg, name="", status="idle"):
    return {"bg": bg, "sid": f"{bg}-1111-4222-8333-444444444444", "status": status, "name": name, "sock": "", "cwd": ""}


def _lost(conn, sec):
    return [t for t in _texts(conn, sec) if t.startswith(tempsec.LOST_HEAD)]


def test_sweep_lost_line_once(conn):
    sec = _sec(conn)
    cid, fresh = _temp(conn, sec, "하나"), _temp(conn, sec, "아직 안 뜬 것")
    tracker.add_session(conn, cid, "t", "", BG)
    nobody = []
    tempsec.sweep(conn, lambda: nobody, time.time())
    assert _lost(conn, sec) == []                                         # 한 번 못 본 것은 아직 모른다
    tempsec.sweep(conn, lambda: [_row(BG)], time.time())                  # 사이에 보이면 처음부터 센다
    tempsec.sweep(conn, lambda: nobody, time.time())
    assert _lost(conn, sec) == []
    tempsec.sweep(conn, lambda: nobody, time.time())
    want = [f"[임시 조수 끊김] #{cid} 결과 없이 끝났다 — 세션 {BG}"]
    assert _lost(conn, sec) == want
    for _ in range(3):
        tempsec.sweep(conn, lambda: nobody, time.time())
    assert _lost(conn, sec) == want                                       # 같은 세션에 대해 되풀이 안 한다
    tracker.add_session(conn, cid, "t2", "", "beef0002")                  # 글을 보내 이어 띄운 새 세션이 또 끊기면 또 남긴다
    tempsec.sweep(conn, lambda: nobody, time.time())
    tempsec.sweep(conn, lambda: nobody, time.time())
    assert len(_lost(conn, sec)) == 2 and fresh not in [k[0] for k in tempsec._MISSING]


def test_sweep_skips_temp_waiting_on_a_decision(conn):
    """결정을 올리고 `issue-wait-decision` 으로 멈춘 임시 조수는 세션이 정리돼도 끊긴 것이 아니다 — 답이 오면 다시 뜬다.
    표식이 떨어진 뒤(새 세션이 떴다)에 또 사라지면 그때부터 센다."""
    sec = _sec(conn)
    cid = _temp(conn, sec)
    tracker.add_session(conn, cid, "t", "", BG)
    tracker.add_issue_tag(conn, cid, tracker.WAIT_DECISION_TAG)
    for _ in range(3):
        tempsec.sweep(conn, lambda: [], time.time())
    assert _lost(conn, sec) == [] and tempsec._MISSING == {}
    tracker.claim_issue_tag(conn, cid, tracker.WAIT_DECISION_TAG)
    for _ in range(2):
        tempsec.sweep(conn, lambda: [], time.time())
    assert _lost(conn, sec) == [f"[임시 조수 끊김] #{cid} 결과 없이 끝났다 — 세션 {BG}"]


def _closed(conn, sec, ago, text="닫힌 것"):
    cid = _temp(conn, sec, text)
    tracker.update(conn, cid, state="done")
    conn.execute("UPDATE issue SET done_at=? WHERE id=?",
                 (time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - ago)), cid))
    conn.commit()
    return cid


def test_sweep_stops_late_session_on_closed_temp(conn):
    sec = _sec(conn)
    late, just, old = _closed(conn, sec, 3600), _closed(conn, sec, 30), _closed(conn, sec, 2 * 86400)
    tracker.add_session(conn, late, "t", "", BG)
    rows = [_row(BG), _row("eeeeeeee", name=f"#{late} 1회 [임시 조수] 닫힌 것"),
            _row("dddddddd", name=f"#{late}9 다른 이슈"), _row("cccccccc", name=f"#{just} 1회 x"),
            _row("bbbbbbbb", name=f"#{old} 1회 x")]
    stopped = []

    def stop(bg):
        stopped.append(bg)
        return True, "정지 확인"
    tempsec.sweep(conn, lambda: rows, time.time(), stop=stop)
    assert sorted(stopped) == sorted([BG, "eeeeeeee"])
    lines = sorted(t for t in _texts(conn, sec) if t.startswith(tempsec.LATE_HEAD))
    assert lines == sorted(f"[임시 조수 늦은 세션] #{late} 닫힌 뒤에도 살아 있던 세션 {bg} 을 껐다" for bg in (BG, "eeeeeeee"))
    tempsec.sweep(conn, lambda: rows, time.time(), stop=lambda bg: (stopped.append(bg), (False, f"까닭 {len(stopped)}"))[1])
    assert len(stopped) == 4 and len([t for t in _texts(conn, sec) if t.startswith(tempsec.LATE_HEAD)]) == 2   # 줄은 한 번


def test_sweep_does_nothing_when_registry_unreadable(conn):
    sec = _sec(conn)
    cid, late = _temp(conn, sec), _closed(conn, sec, 3600)
    tracker.add_session(conn, cid, "t", "", BG)
    tracker.add_session(conn, late, "t", "", "eeeeeeee")

    def broken():
        raise sessguard.RegistryError("못 읽었다")
    for _ in range(3):
        tempsec.sweep(conn, broken, time.time(), stop=lambda bg: pytest.fail("모르면 안 끈다"))
    assert _texts(conn, sec) == [] and tempsec._MISSING == {}


# ── 발사문과 꼬리 ───────────────────────────────────────────────────────


def test_prompt_and_tail_for_temp(conn, launched):
    sec = _sec(conn)
    cid = _temp(conn, sec, "타워 디스크 봐 줘 `{wd_bin}` 글자는 그대로")
    tracker.add_file(conn, cid, "df.png", 10)
    row = tracker.get(conn, cid)
    for mode in ("do", "design", "probe"):
        text = issues.session_prompt(row, mode)
        assert text.startswith(f"관제소 이슈 #{cid} 「[임시 조수] 타워 디스크 봐 줘")
        assert f"임시 조수(조수 이슈 #{sec} 의 부탁 하나)" in text
        for s in (TEMP_GUIDE, "### 하는 일", "### 확인을 받고 하는 일", "### 하지 않는 일(넘긴다)", "### 결정 카드",
                  f"{{wd_bin}}/issue-close {cid} ", "--no-report", "df.png"):
            assert s in text, s
        filled = prompt_pieces.fill_machine(text)
        assert "issue-report" not in text and "{{" not in filled and "`{wd_bin}` 글자는 그대로" in filled
    assert issues._tail_mode(row, "probe") == tempsec.MODE
    tail = issues.followup_block(cid, 90, False, mode=tempsec.MODE)
    assert tail.startswith(f"\n\n{TEMP_TAIL}\n")
    for s in (f'{{wd_bin}}/issue-close {cid} "<결론 한 줄', '--end 완료 --no-report "임시 조수"', "안 읽은 사람 말",
              f"{{wd_bin}}/issue-ask {cid} ", f"{{wd_bin}}/issue-wait-decision {cid}"):
        assert s in tail, s
    for s in ("issue-report", "merge-request", "## 이 판을 끝내는 법", "## 예산", "HANDOFF.md", "## 판 밖 발견",
              "## 머지"):
        assert s not in tail, s
    assert issues.followup_block(cid, 90, False, mode=tempsec.MODE, perm_mode="plan", next_pan=9) == tail
    res = issues._launch_core(conn, cid, row, {**tempsec.LAUNCH_OPTS, "mode": "do"}, issues.session_prompt(row))
    assert res.kind == "ok" and launched[-1].count(TEMP_TAIL) == 1      # 사람이 방향을 골라 띄워도 임시 조수 꼬리다


def test_temp_guide_commands_exist_and_only_known_placeholders():
    with open(tempsec.TEMPLATE, encoding="utf-8") as f:
        guide = f.read()
    assert set(re.findall(r"\{+\w+\}+", guide)) == {"{{issue}}", "{{secretary}}", "{{secretary_rules}}", "{wd_bin}"}
    root = os.path.dirname(os.path.dirname(tempsec.TEMPLATE))
    cmds = set(re.findall(r"\{wd_bin\}/([\w-]+)", guide + tempsec._rules()))
    assert cmds >= {"issue-close", "issue-ask", "issue-wait-decision", "notify", "issue-new"}
    assert [c for c in sorted(cmds) if not os.access(os.path.join(root, "bin", c), os.X_OK)] == []
    assert "secretary-ledger {{issue}}" not in tempsec._rules()           # 옮겨 싣는 절에 조수 원장 쓰기가 없다
