"""머지 큐가 저장소를 1급으로 다룬다 — tracker 쪽 그물(이슈 #170, T2).

축 셋: ① 모르는 저장소는 등록 자체가 막힌다(fail-closed) ② base 기본값이
저장소마다 갈린다 ③ 중복 판정이 (repo, branch) 라 이름이 겹쳐도 둘 다 산다.
넷째로 옛 DB 마이그레이션 — `repo` 칸이 없던 DB 의 행이 'edge' 로 읽히는지.
"""
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import config
import tracker


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_unknown_repo_is_rejected(conn):
    """등록 목록 밖 키는 None — 기본값으로 흘려보내면 남의 브랜치를 EdgeSquare
    develop 에서 찾는다(이 판이 고치는 사고 그대로)."""
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.merge_req_create(conn, iid, "feature", "초록",
                                    repo="no-such-repo") is None
    # 거절은 행을 남기지 않는다 — "일단 넣고 워커가 거르겠지" 가 아니다.
    assert conn.execute("SELECT COUNT(*) FROM merge_request").fetchone()[0] == 0


def test_base_default_comes_from_the_repo(conn):
    """base 무인자 = 그 저장소의 base. edge=develop, claude=main."""
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i170-x", "초록")
    row = tracker.merge_req(conn, rid)
    assert (row["repo"], row["base"]) == (config.MERGE_REPO_DEFAULT, "develop")

    rid2 = tracker.merge_req_create(conn, iid, "i170-y", "초록", repo="claude")
    assert tracker.merge_req(conn, rid2)["base"] == "main"


def test_explicit_base_wins_over_registry(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "i170-z", "초록", base="release")
    assert tracker.merge_req(conn, rid)["base"] == "release"


def test_branch_equal_to_repo_base_is_rejected(conn):
    """base 와 같은 브랜치 거절은 저장소별로 판정된다 — claude 의 base 는
    develop 이 아니라 main 이라, 옛 상수로 재면 `main` 이 큐를 탄다."""
    iid = tracker.create(conn, "이슈", size="M")
    assert tracker.merge_req_create(conn, iid, "main", "초록",
                                    repo="claude") is None
    assert tracker.merge_req_create(conn, iid, "develop", "초록") is None


def test_same_branch_name_in_two_repos_both_register(conn):
    """중복 판정이 (repo, branch) 라야 한다. 이름만으로 막으면 뒤엣것이 조용히
    삼켜지고, 그 세션은 큐에 들어간 줄 알고 손 머지로 넘어간다(백업 유실)."""
    iid = tracker.create(conn, "이슈", size="M")
    a = tracker.merge_req_create(conn, iid, "feature", "초록")
    b = tracker.merge_req_create(conn, iid, "feature", "초록", repo="claude")
    assert a and b and a != b
    assert {tracker.merge_req(conn, a)["repo"],
            tracker.merge_req(conn, b)["repo"]} == {"edge", "claude"}
    # 같은 저장소 안에서는 여전히 중복이다.
    assert tracker.merge_req_create(conn, iid, "feature", "초록") is None
    assert tracker.merge_req_create(conn, iid, "feature", "초록",
                                    repo="claude") is None


def _old_db(path):
    """`repo` 칸이 없던 시절의 merge_request — 옛 DDL 그대로."""
    c = sqlite3.connect(path)
    c.execute("""CREATE TABLE merge_request (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      issue_id INTEGER NOT NULL,
      branch TEXT NOT NULL,
      base TEXT NOT NULL DEFAULT 'develop',
      green TEXT NOT NULL DEFAULT '',
      state TEXT NOT NULL DEFAULT 'waiting',
      detail TEXT NOT NULL DEFAULT '',
      created TEXT NOT NULL, updated TEXT NOT NULL)""")
    c.execute("INSERT INTO merge_request(issue_id,branch,green,state,"
              "created,updated) VALUES(1,'i167-console-rail','초록',"
              "'merged','2026-08-25 12:01','2026-08-25 12:05')")
    c.commit()
    c.close()


def test_old_db_rows_read_as_edge_after_migrate(tmp_path):
    """옛 행의 repo 는 'edge' — 기본값이 곧 사실이다(스키마 주석)."""
    p = str(tmp_path / "old.db")
    _old_db(p)
    conn = tracker.connect(p)
    try:
        row = conn.execute("SELECT * FROM merge_request").fetchone()
        assert row["repo"] == "edge"
        assert row["branch"] == "i167-console-rail"
        old_cols = [r["name"] for r in
                    conn.execute("PRAGMA table_info(merge_request)")]
    finally:
        conn.close()

    fresh = tracker.connect(str(tmp_path / "fresh.db"))
    try:
        new_cols = [r["name"] for r in
                    fresh.execute("PRAGMA table_info(merge_request)")]
    finally:
        fresh.close()

    # 두 DB 의 컬럼 **위치가 다르다**(ALTER 는 뒤에 붙는다). 이름 집합은 같다.
    # 이 단언이 그 사실을 박아 둔다 — 위치로 읽는 코드가 하나 생기는 순간
    # 마이그레이션된 라이브 DB 와 새 DB 가 갈린다(issue_commit.gh_repo 흉터).
    assert set(old_cols) == set(new_cols)
    # 옛 DB 에서 repo 는 원래 마지막 칸(updated) 뒤에 붙는다 — 그 뒤 칸(#1155 의
    # executor·work_id 등)이 더 붙어도 이 사실은 같다.
    assert old_cols.index("repo") > old_cols.index("updated")
    assert new_cols.index("repo") != old_cols.index("repo")
