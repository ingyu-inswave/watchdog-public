"""statusline 이 베껴 든 계약을 **도는 레인**에서 지킨다(이슈 #690, 독립 리뷰 I-2).

`statusline-command.sh` 는 셸이라 `config`·`tracker` 를 import 할 수 없다. 그래서 둘을
베껴 들고 있다: ① 저장소 키 표(`MERGE_REPOS` 의 경로 → `/code/<키>`) ② 주 이슈 질의
(`tracker.issues_of_session` 의 SQL, 그리고 그것이 전제하는 `issue_session` 컬럼과
`issue_task` 뷰).

같은 파일이 `/o/` 링크에 대해서는 "허용목록을 복사하지 마라 — 두 목록을 두면 조용히
갈린다" 고 못박고 허브에 되물어 복사를 피한다. `/code` 는 **키를 URL 에 실어야 해서**
복사가 구조적으로 불가피하다(매 렌더 curl 은 그 파일이 이미 비용을 이유로 거부했다).
그러면 남는 위험은 하나다 — 갈렸을 때 아무도 모른다. 피해는 틀린 대상이 아니라 사라진
링크·404 라 크지 않지만, 알아채는 데 드는 비용이 훨씬 크다.

**이 그물이 여기 사는 이유**: statusline 전용 하네스(`tests/statusline/run-tests.sh`)는
어느 게이트 레인에도 없다(그 파일 머리말이 "이유부터 정하는 결정" 으로 명시 이연).
미러가 갈리는 사고는 statusline 이 아니라 **이쪽**(컬럼 개명·키 변경)에서 시작하므로,
그물도 이쪽 레인에 둔다.
"""
import json
import pathlib
import re
import subprocess
import sys

import pytest

import config
import tracker


def _script_text():
    """statusline 스크립트는 관제소 트리 밖(claude-home 루트)에 산다 — 작업 체크아웃 밖 사본(공개 레포)에서는 잴 것이
    없어 건너뛰고, 작업 체크아웃에서 없으면 빨강이다(4단계 판 A · 이슈 #2294 판 A, `helpers.skip_without_claude_home`)."""
    from helpers import skip_without_claude_home
    return skip_without_claude_home("statusline-command.sh").read_text(encoding="utf-8")


# 앵커는 `case` 구문 자체에 둔다 — 주석 문구에 걸면 문구를 다듬는 것만으로 그물이 깨진다.
_CASE_RE = re.compile(r'case "\$croot" in\n(.*?)\n\s*esac', re.S)
_ENTRY_RE = re.compile(r'"\$HOME(/[^"]*)"\)\s*ckey="([A-Za-z0-9_-]+)"')
_SQL_RE = re.compile(r'"(SELECT s\.issue_id.*?LIMIT 1;)"', re.S)


# ① 저장소 키 표 그물(`test_repo_key_table_mirrors_merge_repos`)은 실제 두 머지 행과 견줬다. 4단계 판 A 가 개인
# 쪽 `home/tests/test_home_merge_row.py` 로 옮겼고, 머지 행이 등록 표에서만 오게 된 P2(#1155 Task 11)가 그
# 파일과 함께 걷었다 — 실제 행은 라이브 DB 에만 있어 테스트가 잴 자리가 없다.


def test_primary_issue_sql_mirrors_tracker_contract():
    """주 이슈 질의가 `tracker.issues_of_session` 의 계약을 그대로 들고 있어야 한다."""
    m = _SQL_RE.search(_script_text())
    assert m, "주 이슈 질의를 못 찾았다"
    sql = " ".join(m.group(1).replace("\\\n", " ").split())

    assert "ORDER BY s.attached_at, s.id" in sql, (
        "붙은 순서 정렬이 사라졌다 — 한 세션이 이슈 둘을 물면(실측 25/497) "
        "링크가 3초마다 두 번호 사이를 오간다")
    assert "JOIN issue_task" in sql, "조각(kind='idea')이 이슈 링크로 샌다"
    # **컬럼이 살아 있다고 계약이 같은 것은 아니다.** `claude_sid` 로 바꿔 써도 SQL 은
    # 그냥 돌지만, 셸이 넘기는 값은 세션 id **앞 8자**라 매칭이 0 건이 되어 링크가
    # 조용히 사라진다(변이 실측 — 아래 스키마 시험은 이걸 못 잡는다).
    assert "s.bg_id=" in sql, (
        "주 이슈를 bg_id 가 아닌 컬럼으로 찾는다 — 셸이 넘기는 값은 세션 id 앞 8자다")

    # tracker 쪽 정본도 같은 계약을 들고 있는지 함께 본다 — 한쪽만 보면 "둘이 같다" 를
    # 증명하지 못하고 statusline 의 문자열만 굳힌다.
    src = pathlib.Path(tracker.__file__).read_text(encoding="utf-8")
    assert "ORDER BY s.attached_at, s.id" in src, (
        "tracker 쪽 주 이슈 정렬이 바뀌었다 — statusline 의 사본도 함께 고쳐라")


_MERGE_SQL_RE = re.compile(r'"(SELECT \'n\', state.*?ORDER BY id;)"', re.S)


def test_merge_queue_sql_runs_against_real_schema():
    """머지 큐 칸(이슈 #1862)의 질의 — 상태 낱말·컬럼이 진짜 스키마와 맞아야 한다.

    statusline 은 `2>/dev/null` 이라 컬럼 개명이 「칸 없음」으로만 보인다. 상태 낱말이 바뀌면 질의는 돌지만
    수가 0 이 되므로, 세 상태 낱말이 `merge_progress.WORD` 에 그대로 있는지도 본다."""
    import merge_progress
    m = _MERGE_SQL_RE.search(_script_text())
    assert m, "머지 큐 질의를 못 찾았다"
    sql = " ".join(m.group(1).replace("\\\n", " ").split())
    for word in ("waiting", "approved", "running"):
        assert word in merge_progress.WORD, f"머지 상태 낱말 {word} 가 사라졌다 — statusline 질의도 고쳐라"
    conn = tracker.connect()
    try:
        rid = tracker.merge_req_create(conn, 1862, "i1862-b", "초록", repo="claude")
        conn.execute("UPDATE merge_request SET state='running' WHERE id=?", (rid,))
        rows = []                  # 두 문장이라 한 execute 로는 못 돈다 — 나눠 태운다
        for stmt in [s for s in sql.split(";") if s.strip()]:
            rows += conn.execute(stmt).fetchall()
    finally:
        conn.close()
    assert ("n", "running", 1) in [tuple(r) for r in rows]
    assert ("r", rid, 1862, "claude") in [tuple(r) for r in rows]


def test_primary_issue_sql_runs_against_real_schema():
    """`'$bg'` 자리를 파라미터로 바꿔 **진짜 스키마**에 태운다.

    컬럼이 개명되거나 `issue_task` 뷰가 사라지면 여기서 OperationalError 로 터진다 —
    statusline 쪽은 `2>/dev/null` 이라 같은 사고가 "링크 없음" 으로만 보인다.
    """
    sql = " ".join(_SQL_RE.search(_script_text()).group(1)
                   .replace("\\\n", " ").split())
    conn = tracker.connect()
    try:
        conn.execute(sql.replace("'$bg'", "?"), ("nosuch",)).fetchall()
    finally:
        conn.close()
