import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import tracker


def _conn(tmp_path):
    return tracker.connect(str(tmp_path / "t.db"))


def test_create_and_get(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "알파 CORS 확인", size="M")
    got = tracker.get(c, iid)
    assert got["title"] == "알파 CORS 확인"
    assert got["state"] == "open"
    assert got["prio"] == "normal"
    assert got["created"] == got["updated"]


def test_blank_title_rejected(tmp_path):
    """빈 제목이 조용한 빈 행을 만들면 목록이 쓰레기가 된다."""
    c = _conn(tmp_path)
    assert tracker.create(c, "", size="M") is None
    assert tracker.create(c, "   ", size="M") is None
    assert tracker.list_issues(c) == []


def test_bad_state_or_prio_rejected(tmp_path):
    c = _conn(tmp_path)
    assert tracker.create(c, "x", state="whatever", size="M") is None
    assert tracker.create(c, "x", prio="urgent", size="M") is None
    iid = tracker.create(c, "x", size="M")
    assert tracker.update(c, iid, state="nope") is False
    assert tracker.get(c, iid)["state"] == "open"


def test_source_unique_blocks_duplicate(tmp_path):
    """같은 회의록 항목을 두 번 담아도 하나만 들어간다 — DB 제약으로 막는다."""
    c = _conn(tmp_path)
    first = tracker.create(c, "항목", source="meeting:M1#0", size="M")
    dup = tracker.create(c, "항목", source="meeting:M1#0", size="M")
    assert first is not None
    assert dup is None
    assert len(tracker.list_issues(c)) == 1


def test_empty_source_allows_many(tmp_path):
    """출처 없는 손 등록은 몇 건이든 들어가야 한다(부분 인덱스 조건)."""
    c = _conn(tmp_path)
    assert tracker.create(c, "a", size="M") is not None
    assert tracker.create(c, "b", size="M") is not None
    assert len(tracker.list_issues(c)) == 2


def test_update_sets_done_at_and_clears_it(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    assert tracker.update(c, iid, state="done") is True
    assert tracker.get(c, iid)["done_at"]
    assert tracker.update(c, iid, state="open") is True
    assert tracker.get(c, iid)["done_at"] is None


def test_update_ignores_unknown_fields(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    assert tracker.update(c, iid, id=999, created="hack") is False
    assert tracker.get(c, iid)["id"] == iid


def test_update_title_does_not_touch_done_at(tmp_path):
    """제목만 고쳤는데 완료 시각이 바뀌면 '언제 끝났나'가 거짓말이 된다."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    tracker.update(c, iid, state="done")
    was = tracker.get(c, iid)["done_at"]
    tracker.update(c, iid, title="고침")
    assert tracker.get(c, iid)["done_at"] == was


def test_filters(tmp_path):
    c = _conn(tmp_path)
    tracker.create(c, "회의 후속", tags="회의,알파", state="doing", size="M")
    tracker.create(c, "문서 정리", tags="문서", size="M")
    assert len(tracker.list_issues(c, state="doing")) == 1
    assert len(tracker.list_issues(c, tag="알파")) == 1
    assert len(tracker.list_issues(c, tag="농")) == 0     # 부분일치로 새면 안 된다
    assert len(tracker.list_issues(c, q="정리")) == 1


def test_norm_tags(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", tags=" a , b ,, c ", size="M")
    assert tracker.get(c, iid)["tags"] == "a,b,c"


def test_norm_tags_dedup_keeps_first_position(tmp_path):
    """중복 태그는 하나로 접히고 먼저 나온 자리를 지킨다(2026-09-10 라이브 실측).

    `in` 검사로는 이 회귀를 못 잡는다 — `"wait:push" in "a,wait:push,wait:push"`
    는 참이다. 저장된 문자열 전체를 대조해야 그물이 된다."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", tags="관제소,wait:push,관제소,wait:push", size="M")
    assert tracker.get(c, iid)["tags"] == "관제소,wait:push"
    assert tracker.norm_tags("b,a,b") == "b,a"


def test_by_source_prefix(tmp_path):
    c = _conn(tmp_path)
    a = tracker.create(c, "1", source="meeting:M1#0", size="M")
    tracker.create(c, "2", source="meeting:M2#0", size="M")
    assert tracker.by_source_prefix(c, "meeting:M1#") == {"meeting:M1#0": a}


def test_delete(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    assert tracker.delete(c, iid) is True
    assert tracker.get(c, iid) is None
    assert tracker.delete(c, iid) is False


def test_blank_title_on_update_keeps_old_title(tmp_path):
    """update 는 전부-또는-전무라, 빈 제목에 False 를 돌려주면 사용자가 같이 고친
    본문·상태까지 통째로 잃는다. 제목 키만 버리고 나머지는 저장해야 한다."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "원래 제목", size="M")
    assert tracker.update(c, iid, title="", body="새 본문",
                          state="doing") is True
    got = tracker.get(c, iid)
    assert got["title"] == "원래 제목"     # 제목은 지켜지고
    assert got["body"] == "새 본문"        # 나머지는 저장된다
    assert got["state"] == "doing"


def test_whitespace_title_on_update_also_keeps_old(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "원래 제목", size="M")
    tracker.update(c, iid, title="   ")
    assert tracker.get(c, iid)["title"] == "원래 제목"


def test_update_strips_title_whitespace(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    tracker.update(c, iid, title="  고친 제목  ")
    assert tracker.get(c, iid)["title"] == "고친 제목"


def test_wal_mode_is_on(tmp_path):
    """WAL 은 이 판의 중심 설계 결정 — PRAGMA 를 지우면 여기서 잡는다."""
    c = _conn(tmp_path)
    assert c.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_prio_allowlist_blocks_unknown(tmp_path):
    c = _conn(tmp_path)
    assert tracker.create(c, "x", prio="urgent", size="M") is None
    iid = tracker.create(c, "x", size="M")
    assert tracker.update(c, iid, prio="urgent") is False
    assert tracker.get(c, iid)["prio"] == "normal"


def test_busy_timeout_is_set(tmp_path):
    """다른 writer 가 쥐고 있을 때 기다리는 시간 — 0 이면 짧은 쓰기 한 번에도
    저장이 실패한다(WAL 은 writer-writer 경합을 안 없앤다)."""
    c = _conn(tmp_path)
    assert c.execute("PRAGMA busy_timeout").fetchone()[0] == \
        tracker.BUSY_TIMEOUT_SEC * 1000


def _hold_write_lock(path):
    """아직 WAL 이 아닌 DB 에 쓰기 잠금을 쥔 접속 — 새 DB 를 먼저 연 쪽이 표를 짓는 순간과 같은 상태다."""
    import sqlite3 as s
    h = s.connect(path, isolation_level=None, check_same_thread=False)
    h.execute("CREATE TABLE other(x)")
    h.execute("BEGIN IMMEDIATE")
    return h


def test_first_open_waits_for_the_other_opener(tmp_path):
    """새 DB 를 둘이 함께 열면 늦은 쪽은 기다린다(이슈 #20493) — WAL 로 바꾸는 PRAGMA 는 상대가 쓰기 잠금을 쥐고 있으면
    busy_timeout 을 무시하고 곧바로 `database is locked` 를 던진다."""
    import threading
    p = str(tmp_path / "fresh.db")
    h = _hold_write_lock(p)
    t = threading.Timer(0.3, lambda: h.execute("COMMIT"))
    t.start()
    try:
        c = tracker.connect(p)
        assert c.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        c.close()
    finally:
        t.join()
        h.close()


@pytest.mark.parametrize("text,calls", [("database schema has changed", 2), ("no such column: zz", 1)])
def test_first_open_repeats_only_what_the_other_opener_causes(tmp_path, monkeypatch, text, calls):
    """상대가 표를 짓는 사이에 걸린 문장은 처음부터 다시 하고, 다른 오류는 되풀이 없이 던진다(이슈 #20493)."""
    import sqlite3 as s
    real, seen = tracker._migrate, []

    def once(conn):
        seen.append(1)
        if len(seen) == 1:
            raise s.OperationalError(text)
        return real(conn)
    monkeypatch.setattr(tracker, "_migrate", once)
    if calls == 1:
        with pytest.raises(s.OperationalError, match=text):
            _conn(tmp_path)
    else:
        c = _conn(tmp_path)
        assert tracker.create(c, "x", size="M")
        c.close()
    assert len(seen) == calls


def test_first_open_gives_up_after_the_busy_timeout(tmp_path, monkeypatch):
    """끝내 안 풀리는 잠금은 삼키지 않고 시한 뒤에 던진다."""
    import sqlite3 as s
    monkeypatch.setattr(tracker, "BUSY_TIMEOUT_SEC", 0.2)
    p = str(tmp_path / "stuck.db")
    h = _hold_write_lock(p)
    try:
        with pytest.raises(s.OperationalError, match="locked"):
            tracker.connect(p)
    finally:
        h.close()


OLD_SCHEMA = """
CREATE TABLE issue (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL DEFAULT 'open', prio TEXT NOT NULL DEFAULT 'normal',
  tags TEXT NOT NULL DEFAULT '', due TEXT, today_on TEXT,
  source TEXT NOT NULL DEFAULT '', source_url TEXT NOT NULL DEFAULT '',
  created TEXT NOT NULL, updated TEXT NOT NULL, done_at TEXT);
-- bg_id 없는 옛 issue_session. 이 표가 없으면 `issue_session` 쪽 마이그레이션은
-- **아예 안 타 보고** 지나간다 — 라이브 DB 는 정확히 이 모양이라(2026-08-14
-- 실측 5행), 그물이 비어 있으면 첫 배포에서 발화하는 코드가 무검증이 된다.
CREATE TABLE issue_session (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER NOT NULL, tmux TEXT NOT NULL,
  claude_sid TEXT NOT NULL DEFAULT '', created TEXT NOT NULL);
"""


def test_migrate_old_db_gains_new_columns(tmp_path):
    """2026-08-11판 DB를 열면 새 컬럼이 생기고 기존 행은 kind='normal'."""
    import sqlite3 as s
    p = str(tmp_path / "old.db")
    raw = s.connect(p)
    raw.executescript(OLD_SCHEMA)
    raw.execute("INSERT INTO issue(title,created,updated) VALUES('기존','x','x')")
    raw.commit(); raw.close()
    c = tracker.connect(p)
    row = tracker.list_issues(c)[0]
    assert row["kind"] == "normal" and row["requester"] == ""
    assert row["promised"] is None and row["size"] is None
    assert row["rank"] is None
    c.close()
    c2 = tracker.connect(p)          # 재실행 멱등
    assert tracker.list_issues(c2)[0]["kind"] == "normal"


def test_migrate_old_db_gains_session_bg_id(tmp_path):
    """옛 issue_session(=bg_id 없음)이 열리면 컬럼이 생기고 기존 행은 ''.

    빈 문자열이어야 화면이 그 행을 '조작 불가한 옛 tmux 세션'으로 다룬다 —
    NULL 이면 `_own_session` 의 형식 검사가 아니라 그 앞의 dict 조회에서
    엉뚱하게 갈린다."""
    import sqlite3 as s
    p = str(tmp_path / "old-sess.db")
    raw = s.connect(p)
    raw.executescript(OLD_SCHEMA)
    raw.execute("INSERT INTO issue(title,created,updated) VALUES('기존','x','x')")
    raw.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created)"
                " VALUES(1,'subexec-i1x1-a','u','2020-01-01T00:00:00')")
    raw.commit(); raw.close()
    c = tracker.connect(p)
    rows = tracker.sessions_for(c, 1)
    assert len(rows) == 1 and rows[0]["bg_id"] == ""
    # 새 행은 bg_id 를 받는다(컬럼이 실제로 쓰이는지까지)
    tracker.add_session(c, 1, "라벨", "sid", "0a1b2c3d")
    assert tracker.sessions_for(c, 1)[0]["bg_id"] == "0a1b2c3d"
    c.close()
    c2 = tracker.connect(p)          # 재실행 멱등
    assert tracker.sessions_for(c2, 1)[0]["bg_id"] == "0a1b2c3d"
    c2.close()


class _PeekAtPrevStateConn:
    """`SELECT state` 를 읽는 **그 순간**에 다른 접속의 쓰기를 시도해 본다 —
    잠금 선점이 살아 있으면 그 쓰기는 즉시 `database is locked` 로 튕긴다."""

    def __init__(self, real, other):
        self._real, self._other, self.other_write_blocked = real, other, None

    def execute(self, sql, *a):
        if sql.startswith("SELECT state FROM issue") and \
                self.other_write_blocked is None:
            import sqlite3 as s
            try:
                self._other.execute("UPDATE issue SET state='open' WHERE id=1")
                self._other.commit()
                self.other_write_blocked = False
            except s.OperationalError as e:
                self.other_write_blocked = "locked" in str(e)
        return self._real.execute(sql, *a)

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_update_state_takes_write_lock_before_reading_prev_state(tmp_path):
    """상태 전이는 prev_state 를 읽기 전에 쓰기 잠금을 잡는다(이슈 #62 2항).

    안 잡으면 SELECT↔UPDATE 사이에 남이 상태를 되돌려, 최종 상태는 open 인데
    피드엔 reopen 없는 close 1행이 남는다(감사 기록이 상태와 모순)."""
    import sqlite3 as s
    p = str(tmp_path / "lock.db")
    c1 = tracker.connect(p)
    iid = tracker.create(c1, "동시 저장 대상", size="M")
    assert iid == 1
    c2 = s.connect(p, timeout=0)          # 기다리지 않는 다른 주체
    proxy = _PeekAtPrevStateConn(c1, c2)
    assert tracker.update(proxy, iid, state="done") is True
    assert proxy.other_write_blocked is True      # 남의 쓰기가 튕겼다
    assert tracker.get(c1, iid)["state"] == "done"
    evs = tracker.events(c1, kinds=("close",))
    assert len(evs) == 1                          # 상태와 기록이 일치
    c2.close()
    c1.close()


class _AlterRaceConn:
    """PRAGMA 를 읽은 뒤 **다른 접속이 같은 컬럼을 먼저 더한** 상황을 재현한다 —
    문구를 흉내 내는 대신 같은 ALTER 를 두 번 실행해 sqlite3 의 진짜
    `duplicate column name` 오류를 만든다."""

    def __init__(self, real, col):
        self._real, self._col = real, col

    def execute(self, sql, *a):
        if sql.startswith("ALTER TABLE") and self._col in sql:
            self._real.execute(sql)          # 남이 먼저 더한다
        return self._real.execute(sql, *a)

    def __getattr__(self, name):
        return getattr(self._real, name)


class _AlterLockedConn:
    """ALTER 가 `database is locked` 로 죽는 접속 — 이건 삼켜선 안 된다."""

    def __init__(self, real, col):
        self._real, self._col = real, col

    def execute(self, sql, *a):
        if sql.startswith("ALTER TABLE") and self._col in sql:
            import sqlite3 as s
            raise s.OperationalError("database is locked")
        return self._real.execute(sql, *a)

    def __getattr__(self, name):
        return getattr(self._real, name)


def _with_probe_col(monkeypatch, col):
    cols = dict(tracker._MIGRATE_COLS)
    cols["issue"] = cols["issue"] + ((col, "TEXT"),)
    monkeypatch.setattr(tracker, "_MIGRATE_COLS", cols)


def test_migrate_tolerates_column_added_by_another_connection(tmp_path,
                                                              monkeypatch):
    """컬럼을 더한 코드를 배포한 직후, 두 접속이 같은 순간에 들어오면 뒤늦은
    쪽의 ALTER 가 duplicate 로 죽어 **접속 자체가** 실패한다(이슈 #62 3항).
    남이 이미 더해 둔 것은 우리가 원한 결과라 그대로 넘어간다."""
    c = tracker.connect(str(tmp_path / "race.db"))
    _with_probe_col(monkeypatch, "zz_probe")
    tracker._migrate(_AlterRaceConn(c, "zz_probe"))       # 예외 없이 통과
    # 컬럼 존재를 단언하지 않는다 — 래퍼가 위임 전에 자기가 더하므로 가드와
    # 무관하게 참이다(장식). 하중은 "예외 없이 통과" 한 줄에 전부 있다.
    c.close()


def test_migrate_still_raises_on_locked_db(tmp_path, monkeypatch):
    """duplicate 만 삼킨다 — `database is locked` 를 함께 삼키면 스키마가 반만
    올라간 DB 를 정상으로 취급한다(재시도해야 하는 사실)."""
    import sqlite3 as s
    c = tracker.connect(str(tmp_path / "locked.db"))
    _with_probe_col(monkeypatch, "zz_probe2")
    with pytest.raises(s.OperationalError, match="locked"):
        tracker._migrate(_AlterLockedConn(c, "zz_probe2"))
    c.close()


def test_kind_size_allowlist(tmp_path):
    c = _conn(tmp_path)
    assert tracker.create(c, "x", kind="banana", size="M") is None
    assert tracker.create(c, "x", size="XL") is None
    iid = tracker.create(c, "x", kind="unblock", size="S",
                         requester="김책임", channel="메일", promised="2026-08-20")
    got = tracker.get(c, iid)
    assert (got["kind"], got["size"], got["requester"]) == ("unblock", "S", "김책임")
    assert tracker.update(c, iid, kind="nope") is False
    # 크기 게이트의 짝(이슈 #703, 독립 리뷰) — 판정 큐 행(kind<>'idea')은
    # size='' 로 못 비운다. size 홀로 보내면 없는 필드 취급(빈 제목과 같은
    # 부분 갱신 계약)이라 sets 가 비어 False 다. kind='idea' 행의 예외는
    # test_update_size_clear_is_idea_only_exemption 이 잠근다.
    assert tracker.update(c, iid, size="") is False
    assert tracker.get(c, iid)["size"] == "S"


def test_update_size_clear_is_idea_only_exemption(tmp_path):
    """size='' 로 비우기는 kind='idea' 행에만 열려 있다 — 인박스 조각은
    issue_task 뷰(판정 큐) 밖이라 "size 빈 이슈=게이트 이전 소급분" 불변식과
    안 부딪힌다(이슈 #703, 독립 리뷰). idea 아닌 행은 위
    test_kind_size_allowlist 가 잠근다."""
    c = _conn(tmp_path)
    idea_iid = tracker.create(c, "조각", kind="idea", size="S")
    assert tracker.update(c, idea_iid, size="") is True
    assert tracker.get(c, idea_iid)["size"] is None


def test_list_filter_by_kind(tmp_path):
    c = _conn(tmp_path)
    tracker.create(c, "a", kind="urgent", size="M")
    tracker.create(c, "b", size="M")
    assert [r["title"] for r in tracker.list_issues(c, kind="urgent")] == ["a"]


def test_is_stale_28d_boundary(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "old", size="M")
    row = tracker.get(c, iid)
    row["updated"] = "2026-01-01T00:00:00"
    assert tracker.is_stale(row, day="2026-01-30") is True    # 29일 경과
    assert tracker.is_stale(row, day="2026-01-29") is False   # 정확히 28일
    row["state"] = "done"
    assert tracker.is_stale(row, day="2026-03-01") is False


def test_log_and_session_tables(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    assert tracker.add_log(c, iid, "") is None
    tracker.add_log(c, iid, "팀장 확인: B 먼저")
    got = tracker.logs(c, iid)
    assert got[0]["text"] == "팀장 확인: B 먼저" and got[0]["at"]
    tracker.add_session(c, iid, "subexec-i1x1-fix", "uuid-1")
    s = tracker.sessions_for(c, iid)
    assert (s[0]["tmux"], s[0]["claude_sid"]) == ("subexec-i1x1-fix", "uuid-1")


def test_is_stale_malformed_updated_returns_false(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    row = tracker.get(c, iid)
    row["updated"] = "garbage"
    assert tracker.is_stale(row, day="2026-01-01") is False


def test_reorder_sets_rank_and_beats_auto_sort(tmp_path):
    """드래그 순서(rank)가 우선순위·마감 자동 정렬을 이긴다 — 2026-08-14 사용자
    결정("내가 옮긴 순서가 곧 처리 순서")."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", prio="high", due="2000-01-01", size="M")
    b = tracker.create(c, "b", size="M")
    d = tracker.create(c, "d", size="M")
    assert tracker.reorder(c, [d, b, a]) is True
    assert [r["id"] for r in tracker.list_issues(c)] == [d, b, a]


def test_new_issue_ranks_on_top(tmp_path):
    """새 등록은 rank 블록 맨 위(MIN-1)에 선다(이슈 #189 4항) — 종전 '순번
    없는 이슈는 rank 블록 아래' 계약을 대체한다. 후속(parent_id)은 예외 —
    접힌 목록의 자리는 사슬 root 가 정한다."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", size="M")
    b = tracker.create(c, "b", size="M")
    assert tracker.reorder(c, [a, b]) is True
    n = tracker.create(c, "new", size="M")
    assert [r["id"] for r in tracker.list_issues(c)] == [n, a, b]
    child = tracker.create(c, "후속", parent_id=a, size="M")
    assert tracker.get(c, child)["rank"] is None
    done = tracker.create(c, "이미 끝난 것", state="done", size="M")
    assert tracker.get(c, done)["rank"] is None


def test_reorder_rejects_garbage_wholesale(tmp_path):
    """비십진·중복·빈 목록은 통째로 거부 — 부분 적용은 화면 순서와 DB 순서가
    어긋난 채 성공처럼 보이게 만든다."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", size="M")
    before = {r["id"]: r["rank"] for r in tracker.list_issues(c)}
    assert tracker.reorder(c, []) is False
    assert tracker.reorder(c, [a, "x"]) is False
    assert tracker.reorder(c, [a, a]) is False
    assert {r["id"]: r["rank"] for r in tracker.list_issues(c)} == before


def test_reorder_missing_id_is_row_noop(tmp_path):
    """드래그 중 다른 세션이 지운 이슈 — 그 id 만 0행 no-op, 나머지는 적용."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", size="M")
    b = tracker.create(c, "b", size="M")
    assert tracker.reorder(c, [b, 999, a]) is True
    got = {r["id"]: r["rank"] for r in tracker.list_issues(c)}
    assert got == {b: 1, a: 3}


def test_reorder_does_not_touch_updated(tmp_path):
    """rank 는 updated 를 안 건드린다 — updated 는 4주+ 정체 판정(is_stale)의
    근거라 순서만 옮겼는데 정체 표식이 리셋되면 안 된다."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", size="M")
    before = tracker.get(c, a)["updated"]
    assert tracker.reorder(c, [a]) is True
    assert tracker.get(c, a)["updated"] == before


def test_done_sorts_last_even_with_rank(tmp_path):
    """완료가 정렬 첫 키 — rank 를 가진 done 행도 목록 끝. update() 는 완료
    전이에서 rank 를 지우지만, 구버전 writer 혼재 창(콘솔 재기동 전)이나 직접
    쓰기는 rank 를 남길 수 있어 정렬 키 순서 자체를 따로 고정한다."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", size="M")
    b = tracker.create(c, "b", size="M")
    tracker.reorder(c, [a, b])
    tracker.update(c, a, state="done")
    conn_rank = c.execute("SELECT rank FROM issue WHERE id=?", (a,)).fetchone()[0]
    assert conn_rank is None           # 완료 전이가 rank 를 지웠다(리뷰 I1)
    c.execute("UPDATE issue SET rank=1 WHERE id=?", (a,))  # 구버전 writer 흉내
    c.commit()
    assert [r["id"] for r in tracker.list_issues(c)] == [b, a]


def test_reopened_issue_lands_unranked_no_resurrection(tmp_path):
    """리뷰 I1 재현 시나리오: 완료→남은 이슈 재랭크→재열림. 낡은 rank 가
    살아 있으면 동점 rank 로 랭크 블록 한가운데 부활해 사용자가 만든 적 없는
    손순서가 화면에 뜬다 — 재열림 이슈는 미랭크 블록으로 착지해야 한다."""
    c = _conn(tmp_path)
    a = tracker.create(c, "a", size="M")
    b = tracker.create(c, "b", size="M")
    d = tracker.create(c, "c", size="M")
    tracker.reorder(c, [a, b, d])
    tracker.update(c, a, state="done")
    tracker.reorder(c, [d, b])
    tracker.update(c, a, state="open")
    assert tracker.get(c, a)["rank"] is None
    assert [r["id"] for r in tracker.list_issues(c)] == [d, b, a]


# ── 조건부 쓰기 `update(expect=…)`·`commit=False`(이슈 #914 최종 리뷰 I-1·I-2) ──────────
# 승인 대기열 발사의 선점(open→doing)과 관리인 승인·닫기의 「담당 빈칸·열림일 때만」이 이 두 인자를 쓴다.

def _row(c, iid):
    return dict(c.execute("SELECT * FROM issue WHERE id=?", (iid,)).fetchone())


def _event_count(c):
    return c.execute("SELECT COUNT(*) FROM session_event").fetchone()[0]


def _old_row(c, title="x"):
    """`updated` 를 옛 시각으로, 보관 날짜를 이미 지난 날로 박은 이슈 — 되돌림이 `updated` 를 지키는지, 성공한 쓰기만
    지난 보관 날짜를 지우는지 같은 초 안에서도 가린다."""
    iid = tracker.create(c, title, size="M")
    c.execute("UPDATE issue SET updated='2000-01-01T00:00:00', archived_until='2000-01-02'"
              " WHERE id=?", (iid,))
    c.commit()
    return iid


@pytest.mark.parametrize("fields", [
    {"state": "doing"},
    {"state": "done", "end_kind": "절단"},
    {"owner": "claude", "prio": "high"},
], ids=["doing", "done", "owner-prio"])
def test_update_with_a_stale_expect_changes_nothing(tmp_path, fields):
    """조건이 어긋나면(그새 남이 바꿨다) False 이고 행은 `updated` 까지 그대로다 — 상태 전이가 읽기 전에 잡는 잠금
    (`updated` 쓰기)도 되돌린다. 이벤트도 안 남고 지난 보관 날짜도 안 지운다. 트랜잭션도 안 남긴다."""
    c = _conn(tmp_path)
    iid = _old_row(c)
    tracker.set_src("web", "t")                 # 담당 쓰기가 게이트에 접히지 않게(사람의 클릭)
    try:
        before, events = _row(c, iid), _event_count(c)
        assert tracker.update(c, iid, expect={"owner": "me", "state": "open"}, **fields) is False
    finally:
        tracker.clear_src()
    assert _row(c, iid) == before
    assert _event_count(c) == events
    assert not c.in_transaction


def test_update_with_a_matching_expect_is_a_plain_update(tmp_path):
    """조건이 맞으면 보통 `update` 와 같다 — 진행 전이는 첫 착수 시각을, 완료 전이는 완료 시각과 close 이벤트를 남기고,
    지난 보관 날짜를 지운다."""
    c = _conn(tmp_path)
    iid = _old_row(c)
    assert tracker.update(c, iid, state="doing", expect={"state": "open", "owner": ""}) is True
    row = _row(c, iid)
    assert row["state"] == "doing" and row["started_at"] and row["archived_until"] is None
    assert row["updated"] != "2000-01-01T00:00:00"
    assert tracker.update(c, iid, state="done", end_kind="절단", expect={"state": "doing"}) is True
    row = _row(c, iid)
    assert (row["state"], row["end_kind"]) == ("done", "절단") and row["done_at"]
    assert len(tracker.events(c, kinds=("close",))) == 1
    assert not c.in_transaction


@pytest.mark.parametrize("expect", [{"prio": "normal"}, {"owner": "", "id": 1}, [("state", "open")]],
                         ids=["other-column", "extra-key", "not-a-dict"])
def test_update_rejects_an_expect_outside_owner_and_state(tmp_path, expect):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    before = _row(c, iid)
    with pytest.raises(ValueError):
        tracker.update(c, iid, state="doing", expect=expect)
    assert _row(c, iid) == before and not c.in_transaction


def test_update_with_expect_refuses_a_transaction_the_caller_opened(tmp_path):
    """조건이 어긋나 되돌릴 때 지워지는 것이 이 호출의 문장뿐이어야 한다 — 호출자가 트랜잭션을 연 채로 부르면 ValueError
    이고, 호출자의 쓰기는 지우지도 커밋하지도 않고 호출자 몫으로 둔다."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    c.execute("UPDATE issue SET title='호출자의 쓰기' WHERE id=?", (iid,))
    with pytest.raises(ValueError):
        tracker.update(c, iid, state="doing", expect={"state": "open"})
    assert c.in_transaction and _row(c, iid)["title"] == "호출자의 쓰기"
    assert _row(c, iid)["state"] == "open"
    c.rollback()
    assert _row(c, iid)["title"] == "x"


def test_update_commit_false_leaves_the_transaction_to_the_caller(tmp_path):
    """`commit=False` 는 커밋하지 않는다 — 다른 연결에는 아직 안 보이고, 호출자가 되돌리면 행·이벤트가 그대로다."""
    import sqlite3 as s
    c = _conn(tmp_path)
    iid = _old_row(c)
    before, events = _row(c, iid), _event_count(c)
    assert tracker.update(c, iid, state="done", end_kind="절단", commit=False) is True
    assert c.in_transaction and _row(c, iid)["state"] == "done"
    other = s.connect(str(tmp_path / "t.db"))
    try:
        assert other.execute("SELECT state FROM issue WHERE id=?", (iid,)).fetchone()[0] == "open"
    finally:
        other.close()
    c.rollback()
    assert _row(c, iid) == before and _event_count(c) == events


def test_update_commit_false_with_a_matching_expect_joins_the_callers_batch(tmp_path):
    """`expect` 와 `commit=False` 를 같이 쓰면 조건부 쓰기가 묶음의 첫 문장이 된다 — 뒤 쓰기와 함께 커밋되거나 함께
    되돌아간다(관리인 승인·닫기의 꼴)."""
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    assert tracker.update(c, iid, state="doing", expect={"state": "open"}, commit=False) is True
    tracker.add_log(c, iid, "묶음의 끝")          # 그 커밋이 묶음을 커밋한다
    assert not c.in_transaction and _row(c, iid)["state"] == "doing"
    iid2 = tracker.create(c, "y", size="M")
    before = _row(c, iid2)
    assert tracker.update(c, iid2, state="doing", expect={"state": "open"}, commit=False) is True
    c.rollback()
    assert _row(c, iid2) == before


def test_remove_dep_and_set_decision_state_can_join_the_callers_transaction(tmp_path):
    """둘 다 `commit=False` 면 커밋하지 않는다 — 호출자가 되돌리면 선행도 결정도 그대로다."""
    c = _conn(tmp_path)
    a, b = tracker.create(c, "a", size="M"), tracker.create(c, "b", size="M")
    assert tracker.add_dep(c, a, b) is None
    did = tracker.add_decision(c, a, title="질문", body="본문")
    tracker.remove_dep(c, a, b, commit=False)
    assert tracker.set_decision_state(c, did, "dropped", expect_state="open", commit=False) is True
    assert c.in_transaction
    c.rollback()
    assert [d["id"] for d in tracker.deps_of(c, a)] == [b]
    assert tracker.get_decision(c, did)["state"] == "open"


# ── 이슈 번호 상한과 다음 번호 올리기(이슈 #1165 A7) ────────────────────────

def _site_ceiling(tmp_path, monkeypatch, n):
    import sitecfg
    p = tmp_path / "site.toml"
    p.write_text(f"[issue]\nid_ceiling = {n}\n", encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()


def test_bump_next_id_then_create_gets_20001(tmp_path):
    c = _conn(tmp_path)
    assert tracker.create(c, "앞", size="M") == 1
    tracker.bump_next_issue_id(c, 20001)
    assert tracker.create(c, "뒤", size="M") == 20001
    assert tracker.create(c, "그 뒤", size="M") == 20002


def test_bump_on_empty_db(tmp_path):
    """이슈가 한 건도 없는(sqlite_sequence 에 issue 행이 없는) DB 에서도 올린다."""
    c = _conn(tmp_path)
    tracker.bump_next_issue_id(c, 20001)
    assert tracker.create(c, "첫", size="M") == 20001


def test_bump_never_lowers(tmp_path):
    c = _conn(tmp_path)
    tracker.bump_next_issue_id(c, 500)
    assert tracker.create(c, "a", size="M") == 500
    tracker.bump_next_issue_id(c, 100)
    tracker.bump_next_issue_id(c, 500)      # 같은 값도 내리지 않는다(이미 500 을 썼다)
    assert tracker.create(c, "b", size="M") == 501


def test_bump_rejects_non_positive(tmp_path):
    c = _conn(tmp_path)
    for bad in (0, -1, "20001", 1.5, True):
        with pytest.raises(ValueError):
            tracker.bump_next_issue_id(c, bad)


def test_ceiling_refuses_create(tmp_path, monkeypatch):
    _site_ceiling(tmp_path, monkeypatch, 3)
    c = _conn(tmp_path)
    assert [tracker.create(c, f"t{i}", size="M") for i in range(3)] == [1, 2, 3]
    with pytest.raises(tracker.IssueIdCeiling, match="이슈 번호가 상한 3 에 닿았다"):
        tracker.create(c, "넘침", size="M")
    assert c.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 3


def test_ceiling_counts_bumped_sequence(tmp_path, monkeypatch):
    """옮긴 번호(최댓값) 뒤로 sequence 를 올린 뒤에도 상한을 넘는 새 번호는 막는다."""
    _site_ceiling(tmp_path, monkeypatch, 20000)
    c = _conn(tmp_path)
    tracker.bump_next_issue_id(c, 20000)
    assert tracker.create(c, "마지막", size="M") == 20000
    with pytest.raises(tracker.IssueIdCeiling):
        tracker.create(c, "넘침", size="M")


def test_no_ceiling_unchanged(tmp_path, monkeypatch):
    """상한이 없거나(키 없음) 0 이면 지금처럼 만든다 — 개인 모드."""
    import config
    c = _conn(tmp_path)
    assert config.issue_id_ceiling() == 0
    tracker.bump_next_issue_id(c, 30000)
    assert tracker.create(c, "큰 번호", size="M") == 30000
    _site_ceiling(tmp_path, monkeypatch, 0)
    assert tracker.create(c, "또", size="M") == 30001


def test_ceiling_bad_value_is_site_error(tmp_path, monkeypatch):
    import config
    import sitecfg
    for bad in ('"20000"', "-1", "1.5", "true"):
        _site_ceiling(tmp_path, monkeypatch, bad)
        with pytest.raises(sitecfg.SiteError):
            config.issue_id_ceiling()


def test_issue_titles_batch(tmp_path):
    """제목 묶음 읽기(이슈 #2413) — 없는 id 는 빠지고 빈 목록은 질의 없이 빈 사전."""
    c = _conn(tmp_path)
    a = tracker.create(c, "가", size="M")
    b = tracker.create(c, "나", size="M")
    assert tracker.issue_titles(c, [a, b, 99999]) == {a: "가", b: "나"}
    assert tracker.issue_titles(c, []) == {}


# ── 구동기 칸(이슈 #20632) ──────────────────────────────────────────────

def test_session_row_copies_driver_from_launch_ledger(tmp_path):
    c = tracker.connect(str(tmp_path / "drv.db"))
    iid = tracker.create(c, "구동기", size="M")
    assert tracker.bg_launch_add(c, "aaaaaaaa", via="x", driver="api")
    assert tracker.bg_launch_add(c, "bbbbbbbb", via="x")
    assert tracker.driver_of_bg(c, "aaaaaaaa") == "api" and tracker.driver_of_bg(c, "bbbbbbbb") == ""
    assert tracker.driver_of_bg(c, "cccccccc") == "" and tracker.driver_of_bg(c, "") == ""
    for bg in ("aaaaaaaa", "bbbbbbbb", "cccccccc", ""):
        tracker.add_session(c, iid, "라벨", bg_id=bg)
    other = tracker.create(c, "손 붙이기", size="M")
    for bg in ("aaaaaaaa", "dddddddd"):
        tracker.attach_session(c, other, bg, {})
    assert {r["bg_id"]: r["driver"] for r in tracker.sessions_for(c, iid)} == {
        "aaaaaaaa": "api", "bbbbbbbb": "", "cccccccc": "", "": ""}
    assert {r["bg_id"]: r["driver"] for r in tracker.sessions_for(c, other)} == {"aaaaaaaa": "api", "dddddddd": ""}
    c.close()


def test_old_db_gets_driver_columns(tmp_path):
    """구동기 칸이 없는 옛 표(`issue_session`·`bg_launch`)를 열면 두 칸이 생기고 옛 행은 ''."""
    import sqlite3 as s
    p = str(tmp_path / "old-driver.db")
    raw = s.connect(p)
    raw.executescript(OLD_SCHEMA)
    raw.executescript("CREATE TABLE bg_launch (bg_id TEXT PRIMARY KEY, at TEXT NOT NULL, via TEXT NOT NULL DEFAULT '');")
    raw.execute("INSERT INTO issue(title,created,updated) VALUES('기존','x','x')")
    raw.execute("INSERT INTO issue_session(issue_id,tmux,claude_sid,created) VALUES(1,'t','u','2020-01-01T00:00:00')")
    raw.execute("INSERT INTO bg_launch(bg_id,at) VALUES('0a1b2c3d','2020-01-01T00:00:00')")
    raw.commit(); raw.close()
    c = tracker.connect(p)
    assert tracker.sessions_for(c, 1)[0]["driver"] == ""
    assert c.execute("SELECT driver FROM bg_launch").fetchone()[0] == ""
    assert tracker.driver_of_bg(c, "0a1b2c3d") == ""
    c.close()
