"""팀 행 요약(이슈 #2294 판 C 작업 12, `teamsync.digest`) — 끝에서 끝이 콘솔 A·B 와 서버의 팀 사본이 같은지 한 값으로 견준다.

일곱 표와 `issue_project`·`issue_dep` 의 팀 번호대 행을 함께 쓰는 칸만으로 잰다. 각자 칸(`rank` 등)과 개인 번호대 행은
값을 바꾸지 않고, 함께 쓰는 칸 하나가 다르면 값이 다르다. 두 DB 는 트리거 없는 날 DB 다(요약은 번호대만 받는다)."""
import pytest

import teamsync
import tracker

RANGES = {"issue": (101, 20_000), "issue_report": (101, 2_000_000), "issue_decision": (101, 1_000_000),
          "issue_file": (101, 1_000_000), "human_todo": (101, 1_000_000), "issue_log": (101, 10_000_000),
          "issue_commit": (101, 10_000_000)}
NOW = "2026-12-05T10:00:00"


def _fill(conn, *, personal="개인 일"):
    """팀 번호대 행 한 벌(이슈 둘·로그·결정·리포트·첨부·할 일·커밋·팀 프로젝트 연결·선행)과 개인 이슈 하나."""
    x = conn.execute
    for iid, title in ((101, "팀 일"), (102, "팀 선행")):
        x("INSERT INTO issue(id, title, body, state, prio, kind, size, tags, created, updated, assignee,"
          " created_login) VALUES(?, ?, '본문', 'open', 'normal', 'normal', 'S', 'repo:edge', ?, ?, 'alice', 'alice')",
          (iid, title, NOW, NOW))
    x("INSERT INTO issue(id, title, size, created, updated) VALUES(20001, ?, 'S', ?, ?)", (personal, NOW, NOW))
    x("INSERT INTO issue_log(id, issue_id, at, text, src_kind) VALUES(101, 101, ?, '로그 한 줄', 'cli')", (NOW,))
    x("INSERT INTO issue_log(id, issue_id, at, text) VALUES(10000001, 20001, ?, ?)", (NOW, personal))
    x("INSERT INTO issue_decision(id, issue_id, seq, log_id, title, body, options, state, created)"
      " VALUES(101, 101, 1, 101, '고를 것', 'b', '[\"가\", \"나\"]', 'open', ?)", (NOW,))
    x("INSERT INTO issue_report(id, issue_id, title, bytes, created, sha256) VALUES(101, 101, '리포트', 10, ?, 'aa')",
      (NOW,))
    x("INSERT INTO issue_file(id, issue_id, name, bytes, created, sha256) VALUES(101, 101, 'a.txt', 3, ?, 'bb')",
      (NOW,))
    x("INSERT INTO human_todo(id, issue_id, report_id, label, text, created) VALUES(101, 101, 101, '확인', '본다', ?)",
      (NOW,))
    x("INSERT INTO issue_commit(id, issue_id, sha, subject, at, recorded) VALUES(101, 101, 'abc1234', '고침', ?, ?)",
      (NOW, NOW))
    pid = tracker.project_create(conn, "team", "팀 프로젝트")
    x("UPDATE project SET team=1 WHERE id=?", (pid,))
    x("INSERT INTO issue_project(issue_id, project_id) VALUES(101, ?)", (pid,))
    x("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES(101, 102, ?, 0)", (NOW,))
    conn.commit()


@pytest.fixture
def two(tmp_path):
    a, b = tracker.connect(str(tmp_path / "a.db")), tracker.connect(str(tmp_path / "b.db"))
    _fill(a)
    _fill(b, personal="다른 PC 의 개인 일")
    yield a, b
    a.close()
    b.close()


def test_same_rows_same_digest(two):
    a, b = two
    da = teamsync.digest(a, RANGES)
    assert len(da) == 64 and da == teamsync.digest(b, RANGES)       # 개인 번호대 행이 달라도 같다


def test_per_console_columns_do_not_count(two):
    a, b = two
    a.execute("UPDATE issue SET rank=7, pinned=1, today_on='2026-12-05' WHERE id=101")
    a.execute("UPDATE issue_decision SET notified_at=? WHERE id=101", (NOW,))
    a.execute("INSERT INTO issue_dep(issue_id, dep_id, created, proposed) VALUES(101, 20001, ?, 0)", (NOW,))
    pid = tracker.project_create(a, "mine", "개인 프로젝트")
    a.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(101, ?)", (pid,))
    a.commit()
    assert teamsync.digest(a, RANGES) == teamsync.digest(b, RANGES)


@pytest.mark.parametrize("sql", [
    "UPDATE issue SET title='고친 제목' WHERE id=101",
    "UPDATE issue SET assignee='bob' WHERE id=101",
    "UPDATE issue SET closed_login='bob' WHERE id=102",
    "UPDATE issue_log SET text='다른 줄' WHERE id=101",
    "UPDATE issue_log SET src_kind='web' WHERE id=101",
    "UPDATE issue_decision SET state='answered', answer='가', answer_opt=1 WHERE id=101",
    "UPDATE issue_report SET sha256='zz' WHERE id=101",
    "UPDATE issue_file SET note='설명' WHERE id=101",
    "UPDATE human_todo SET done_at='2026-12-05T11:00:00' WHERE id=101",
    "UPDATE issue_commit SET subject='다른 고침' WHERE id=101",
    "DELETE FROM issue_project WHERE issue_id=101",
    "DELETE FROM issue_dep WHERE issue_id=101",
])
def test_shared_column_changes_digest(two, sql):
    a, b = two
    a.execute(sql)
    a.commit()
    assert teamsync.digest(a, RANGES) != teamsync.digest(b, RANGES)
