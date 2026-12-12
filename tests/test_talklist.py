"""대화 목록 행 짓기 — 이슈 하나 한 줄(이슈 #2348 판 1, 판단 65·66·67·80)."""
import pytest

import screensend
import sessionchat
import talklist
import tracker
import transcript

S_A, S_B, S_C, S_D = ("aaaaaaaa-1111-4222-8333-444444444444", "bbbbbbbb-1111-4222-8333-444444444444",
                      "cccccccc-1111-4222-8333-444444444444", "dddddddd-1111-4222-8333-444444444444")
HAVE = {S_A, S_B, S_C}                      # D 는 기록 파일이 지워졌다


def _sess(conn, iid, created, sid):
    conn.execute("INSERT INTO issue_session (issue_id, tmux, claude_sid, created, bg_id, origin)"
                 " VALUES (?,?,?,?,?,?)", (iid, f"i{iid}", sid, created, (sid or "x" * 8)[:8], "launch"))


@pytest.fixture
def db():
    c = tracker.connect()
    for iid, title in ((101, "메뉴 정리"), (102, "Alpha 점검"), (103, "문서 갱신"),
                       (104, "지워진 기록"), (105, "옛 tmux 회차")):
        c.execute("INSERT INTO issue(id, title, created, updated) VALUES (?,?,?,?)", (iid, title, "2026-11-01T00:00:00", "2026-11-01T00:00:00"))
    _sess(c, 101, "2026-12-01T09:00:00", S_A)
    _sess(c, 101, "2026-12-02T09:00:00", S_A)
    _sess(c, 101, "2026-12-03T09:00:00", S_A)
    _sess(c, 102, "2026-12-02T08:00:00", S_B)
    _sess(c, 103, "2026-12-01T08:00:00", S_C)
    _sess(c, 104, "2026-11-01T08:00:00", S_D)
    _sess(c, 105, "2026-11-20T08:00:00", "")
    c.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail) VALUES ('2026-12-03T12:00:00','close',101,'','')")
    c.execute("INSERT INTO session_event(at,kind,issue_id,bg_id,detail) VALUES ('2026-12-04T09:00:00','decision',101,'','')")
    for at, text in (("2026-12-03T10:00:00", "먼저 보낸 글"), ("2026-12-04T10:00:00", "답 왔나?")):
        c.execute("INSERT INTO issue_session_chat(issue_id,sid,mid,mode,text,created,updated)"
                  " VALUES (101,?,?,?,?,?,?)", (S_A, at, "say", text, at, at))
    c.commit()
    yield c
    c.close()


def test_one_row_per_issue_last_activity(db):
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert [r.iid for r in rs].count(101) == 1 and next(r for r in rs if r.iid == 101).n == 3


def test_last_is_latest_of_four_sources(db):        # 판단 65: 세션 시작·session_event close/report·issue_session_chat
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert next(r for r in rs if r.iid == 101).last == "2026-12-04 10:00:00"   # 채팅 글이 가장 늦게 심긴 픽스처
    # decision 이벤트(12-04 09:00)는 재료가 아니다 — 채팅을 빼면 close(12-03 12:00)가 마지막
    db.execute("DELETE FROM issue_session_chat")
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert next(r for r in rs if r.iid == 101).last == "2026-12-03 12:00:00"


def test_groups_order(db):
    rs, _ = talklist.rows(db, verdicts={102: "work", 103: "wait"}, have=HAVE)
    assert [r.group for r in rs][:2] == ["wait", "work"]
    assert [r.iid for r in rs][:2] == [103, 102]
    rs, _ = talklist.rows(db, verdicts={102: "work", 103: "work"}, have=HAVE)       # 묶음 안은 last 내림차순
    assert [r.iid for r in rs if r.group == "work"] == [102, 103]


def test_population_rule(db):                       # 판단 80: 판정 창 ∪ 기록이 남은 이슈, 판정 없는 행은 ended
    rs, dropped = talklist.rows(db, verdicts={105: "work"}, have=HAVE)
    assert sorted(r.iid for r in rs) == [101, 102, 103, 105] and dropped == 1      # 104 만 빠진다
    assert next(r for r in rs if r.iid == 101).group == "ended"
    assert next(r for r in rs if r.iid == 105).sid8 == ""


def test_dropped_counts_after_filter(db):
    rs, dropped = talklist.rows(db, verdicts={}, have=HAVE, q="지워진")
    assert rs == [] and dropped == 1
    assert talklist.rows(db, verdicts={}, have=HAVE, q="메뉴")[1] == 0


def test_gone(db):
    assert talklist.gone(db, 104, verdicts={}, have=HAVE) == "2026-11-01 08:00:00"
    assert talklist.gone(db, 101, verdicts={}, have=HAVE) is None
    assert talklist.gone(db, 104, verdicts={104: "ended"}, have=HAVE) is None      # 판정 창 안이면 빠진 게 아니다
    assert talklist.gone(db, 999, verdicts={}, have=HAVE) is None


def test_sid_names(tmp_path, monkeypatch):          # projects/<p>/<sid>.jsonl 이름 집합
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "abc.jsonl").write_text("")
    (tmp_path / "p" / "note.txt").write_text("")
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path))
    names = transcript.sid_names(ttl=0)
    assert "abc" in names and "note" not in names


def test_sid_names_memo(tmp_path, monkeypatch):
    (tmp_path / "p").mkdir()
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path))
    assert transcript.sid_names(ttl=3600) == frozenset()
    (tmp_path / "p" / "zzz.jsonl").write_text("")
    assert "zzz" not in transcript.sid_names(ttl=3600)      # 기억 안: 다시 읽지 않는다
    assert "zzz" in transcript.sid_names(ttl=0)             # 만료: 다시 읽는다


def test_issue_in_two_groups_takes_first():
    assert talklist.verdicts_of([{"iid": 5, "group": "work"}, {"iid": 5, "group": "wait"},
                                 {"iid": None, "group": "work"}]) == {5: "wait"}


def test_work_kinds_collects_every_working_session_of_the_issue():
    assert talklist.work_kinds([{"iid": 5, "group": "work", "kind": "quiet"}, {"iid": 5, "group": "work", "kind": "sub"},
                                {"iid": 6, "group": "ended", "kind": "done"},
                                {"iid": None, "group": "work", "kind": "quiet"}]) == {5: ["quiet", "sub"]}


def _row_html(kinds, stale=False, group="work"):
    return talklist._row_html(talklist.TalkRow(7, "t", "doing", group, 1, "2026-12-01 09:00:00", "", ""), kinds, stale)


@pytest.mark.parametrize("kinds,stale,mark,word,cls", [
    (["working"], False, "mk ok", "일하는 중", "tl-g-work"),
    (["sub", "quiet"], False, "mk ok", "일하는 중", "tl-g-work"),              # 하나라도 나아가면 그 대화는 일하는 중이다
    (["quiet"], False, "mk ink open", "조용함", "tl-g-work tl-quiet"),
    (["working"], True, "mk open", "일하는 중", "tl-g-work tl-old"),
    (["quiet"], True, "mk open", "조용함", "tl-g-work tl-old"),
])
def test_working_row_mark_and_word(kinds, stale, mark, word, cls):
    """일하는 중 행의 점과 낱말(이슈 #20026) — 모양은 옛 「지금」과 같던 셋이고, 조용하면 낱말도 「조용함」이다."""
    h = _row_html(kinds, stale)
    assert f'<span class="tl-ic"><i class="{mark}" aria-hidden="true"></i></span>' in h
    assert f'<span class="tl-k">{word}</span>' in h and f'class="tl-row {cls}"' in h


def test_other_groups_keep_their_icon():
    for g, icon in (("wait", "contact_support"), ("unknown", "remove"), ("ended", "check_circle")):
        h = _row_html([], True, g)
        assert icon in h and 'class="mk' not in h and f'class="tl-row tl-g-{g}"' in h


def test_href_without_sid():
    assert talklist.href(talklist.TalkRow(7, "t", "open", "ended", 1, "", "", "")) == "/issues/7/talk"
    assert talklist.href(talklist.TalkRow(7, "t", "open", "ended", 1, "", "abcd1234", "")) == "/issues/7/talk#s-abcd1234"


def test_filter_inputs(db):                         # 번호 앞부분 일치·제목 부분 일치(대소문자 무시)·와일드카드는 글자
    ids = lambda q: [r.iid for r in talklist.rows(db, verdicts={}, have=HAVE, q=q)[0]]
    assert ids("#10") == ids("10") == ids(" 10 ") and ids("10")
    # 이슈 목록 칸과 같은 낱말 모두 규칙(이슈 #20007 판 3, `tracker.filter_match`) — 「# 10」은 낱말 둘이라 「#」도 제목에 들어야 한다
    assert ids(" # 10 ") == []
    assert ids("#101") == [101]
    assert ids("%") == [] and ids("_") == [] and ids("메뉴") == [101]       # 101 제목에 「메뉴」
    assert ids("ALPHA") == [102]
    assert ids("메뉴 정리") == [101] and ids("정리 메뉴") == [101] and ids("메뉴 갱신") == []   # 낱말 모두(차례 무관)


def test_mine_is_last_sent_text(db):                # issue_session_chat 의 마지막 글
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert next(r for r in rs if r.iid == 101).mine == "답 왔나?"
    assert next(r for r in rs if r.iid == 102).mine == ""


@pytest.mark.parametrize("head", [screensend.HEAD, sessionchat.MARK_HEAD])
def test_mine_drops_the_head_of_a_sent_screen(db, head):
    db.execute("UPDATE issue_session_chat SET text=? WHERE issue_id=101", (f"{head} 목록이 밀린다\n\n화면: /issues",))
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert next(r for r in rs if r.iid == 101).mine == "목록이 밀린다\n\n화면: /issues"


def test_sid8_is_latest_session(db):
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert next(r for r in rs if r.iid == 101).sid8 == "aaaaaaaa"


def test_bg_is_latest_session_bg_id(db):
    """`bg` 는 가장 나중 세션의 bg_id 다(터미널 링크 id) — `claude_sid` 앞 여덟 자와 따로 간다."""
    db.execute("UPDATE issue_session SET bg_id='' WHERE issue_id=101 AND created='2026-12-03T09:00:00'")
    db.execute("UPDATE issue_session SET bg_id='deadbeef' WHERE issue_id=102")
    rs, _ = talklist.rows(db, verdicts={}, have=HAVE)
    assert next(r for r in rs if r.iid == 101).bg == ""             # 가장 나중 세션의 bg_id 가 비면 앞 세션 것을 빌리지 않는다
    assert next(r for r in rs if r.iid == 102).bg == "deadbeef"


def test_orphans():
    assert talklist.orphans([{"iid": None, "group": "work"}, {"iid": 3, "group": "ended"}]) == 1
