"""세션·브랜치 이름 체계(이슈 #1994) — 관제소 쪽 이름 짓기(Task 1)와 DB 에 남는 실제 `claude --name`(Task 2).

회차 K 는 그 이슈의 세션 행 수 + 1 이다(출처 가리지 않음 — 콘솔 세션 목록의 「N회차」와 같은 셈). 판 장부의 current 판이
있으면 이름은 `#N 판k/n K회 <판 제목>` 이고, 없으면 옛 꼴 `#N [R-k/n ]K회 <이슈 제목>` 이다.
DB 는 루트 conftest 가 돌린 임시 파일이다(라이브 `~/.watchdog/tracker.db` 를 열지 않는다)."""
import json
import re
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import claude_run
import dispatch
import issues
import merge_queue
import tracker


@pytest.fixture(autouse=True)
def _tmp_db(tmp_path, monkeypatch):
    """라이브 ~/.watchdog/tracker.db 를 절대 건드리지 않는다(test_issues.py 와 같은 고정 장치)."""
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 3

### 판 1/3 — 사이트별 납품 한눈에 보기
크기: M
상태: 끝남 52811040e8

### 판 2/3 — 외부 지원 사이트
크기: M
상태: 진행

### 판 3/3 — 마감 점검
크기: M
<!-- 이정표:끝 -->
꼬리 글
"""


# ── Task 1: 이름 꼴 ────────────────────────────────────────────────────────────

def test_issue_display_pan_form_wins_over_title_and_chain():
    assert claude_run.issue_display(1989, "사이트별 납품 한눈에 보기", 11, pan=(3, 3, "외부 지원 사이트")) \
        == "#1989 판3/3 11회 외부 지원 사이트"
    # 판이 이긴다 — 사슬 위치(R-k/n)도 이슈 제목도 안 쓴다
    assert claude_run.issue_display(1989, "[2/5] 다른 제목", 2, (2, 5), chain_root=1980, pan=(1, 2, "판 제목")) \
        == "#1989 판1/2 2회 판 제목"
    # 판 제목이 비면 이슈 제목을 쓴다
    assert claude_run.issue_display(7, "이슈 제목", 1, pan=(1, 3, "")) == "#7 판1/3 1회 이슈 제목"
    # 상한은 그대로 — 판 제목을 단어 단위로 자른다
    out = claude_run.issue_display(1989, "x", 12, pan=(2, 3, "아주 긴 판 제목 " * 6))
    assert len(out) <= claude_run.DISPLAY_LIMIT and out.startswith("#1989 판2/3 12회 아주 긴")


def test_session_display_counts_every_session_row(conn):
    """commit 출처 5행 + repair 1행 — 옛 규칙(묶인 세션만)이면 2회, 새 규칙(행 수 + 1)은 7회."""
    iid = tracker.create(conn, "사이트별 납품 한눈에 보기", size="M")
    for i in range(5):
        tracker.attach_session(conn, iid, f"c000000{i}", {}, origin="commit")
    tracker.add_session(conn, iid, "subexec-1724-i1989-site", "", "r0000001", origin="repair")
    assert issues._session_display(conn, iid, "사이트별 납품 한눈에 보기") == f"#{iid} 7회 사이트별 납품 한눈에 보기"


def test_session_display_uses_current_pan_of_the_ledger(conn):
    root = tracker.create(conn, "설계", size="S")
    iid = tracker.create(conn, "사이트별 납품 한눈에 보기", size="L", body=LEDGER, parent_id=root)
    tracker.add_session(conn, iid, "s1", "", "a0000001")
    # 판 2/3 진행 — 판이 사슬 위치·이슈 제목을 이긴다
    assert issues._session_display(conn, iid, "사이트별 납품 한눈에 보기") == f"#{iid} 판2/3 2회 외부 지원 사이트"
    # 장부가 다 끝나 current 가 없으면 옛 꼴
    done = LEDGER.replace("상태: 진행", "상태: 끝남 aaaaaaa").replace(
        "### 판 3/3 — 마감 점검\n크기: M\n", "### 판 3/3 — 마감 점검\n크기: M\n상태: 끝남 bbbbbbb\n")
    tracker.update(conn, iid, body=done)
    assert issues._session_display(conn, iid, "사이트별 납품 한눈에 보기") == f"#{iid} {root}-2/2 2회 사이트별 납품 한눈에 보기"


def test_relay_facts_carries_next_name_and_pan(conn):
    plain = tracker.create(conn, "홀로", size="S")
    tracker.attach_session(conn, plain, "c0000001", {}, origin="commit")
    code, body = issues.handle_api_relay_facts(plain)
    assert code == 200
    assert json.loads(body) == {"title": "홀로", "pos": None, "root": plain,
                                "next_name": f"#{plain} 2회 홀로", "pan": None}
    paned = tracker.create(conn, "사이트별 납품 한눈에 보기", size="L", body=LEDGER)
    code, body = issues.handle_api_relay_facts(paned)
    got = json.loads(body)
    assert got["pan"] == [2, 3, "외부 지원 사이트"]
    assert got["next_name"] == f"#{paned} 판2/3 1회 외부 지원 사이트"
    assert got["next_name"] == issues._session_display(conn, paned, "사이트별 납품 한눈에 보기")


def _row_name(label, n):
    r = {"tmux": label, "bg_id": "", "created": "2026-11-23T10:00:00"}
    html = issues._session_row(1989, "tok", r, None, "제목", n=n)
    return re.search(r'<span class="ses-n" title="[^"]*">(.*?)</span>', html).group(1)


def test_session_row_skips_round_prefix_when_the_name_has_k_hoe():
    assert _row_name("#1989 3회 사이트별 납품", 3) == "#1989 3회 사이트별 납품"
    assert _row_name("#1989 판2/3 11회 외부 지원 사이트", 11) == "#1989 판2/3 11회 외부 지원 사이트"
    # 손 이름·옛 subexec 라벨은 지금처럼 「N회차 · 」가 붙는다
    assert _row_name("납품이력-대시보드", 1) == "1회차 · 납품이력-대시보드"
    assert _row_name("subexec-i1989x8-1989-1-f5b80fe791-re", 2) == "2회차 · subexec-i1989x8-1989-1-f5b80fe791-re"
    # 「회」가 낱말 가운데 있으면(「3회차」·「x3회y」) 이름에 회차가 든 것이 아니다
    assert _row_name("ui-ux-expert 시범3회차", 4) == "4회차 · ui-ux-expert 시범3회차"


def test_session_row_keeps_round_prefix_when_the_name_says_another_round():
    """리뷰 Important 1 — 접두는 이름이 이 이슈 `#iid` 로 시작하고 그 `K회` 가 행 번호와 같을 때만 뗀다."""
    # 옛 규칙이 남긴 겹친 이름 — K 가 행 번호와 달라 행 번호가 겹침을 풀어 준다
    assert _row_name("#1989 4회 사이트별 납품", 10) == "10회차 · #1989 4회 사이트별 납품"
    # 다른 이슈의 이름(그 세션이 [#1989] 커밋으로 붙었다) — 그 회차는 이 이슈의 회차가 아니다
    assert _row_name("#1 3회 이슈 A", 3) == "3회차 · #1 3회 이슈 A"
    assert _row_name("#19890 3회 다른 이슈", 3) == "3회차 · #19890 3회 다른 이슈"
    # 손 이름 속 「K회」 — 이 이슈 이름 꼴이 아니다
    assert _row_name("배포 2회 재시도", 2) == "2회차 · 배포 2회 재시도"


# ── Task 2: DB 에 실제 `claude --name` ────────────────────────────────────────

def test_build_argv_returns_the_real_claude_name():
    argv, name = claude_run.build_argv("로그인 고쳐", "i7x2", display="#7 2회 로그인 수정")
    assert name == "#7 2회 로그인 수정"
    # wrapper 인자(label)는 subexec- 그대로다
    assert argv[-9] == claude_run.session_name("i7x2", "로그인 고쳐")
    # display 가 없으면 wrapper 폴백 이름 그대로
    _, name = claude_run.build_argv("로그인 고쳐", "i7x2")
    assert name == claude_run.session_name("i7x2", "로그인 고쳐")


def test_run_claude_refused_returns_the_display(monkeypatch):
    def refuse(kind, payload, **kw):
        raise dispatch.work.Refused("자리표시 남음")
    monkeypatch.setattr(dispatch, "run_claude", __import__("helpers")._REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch.work, "run", refuse)
    assert dispatch.run_claude("p", "i7x1", display="#7 1회 제목")[:2] == ("#7 1회 제목", 2)
    assert dispatch.run_claude("p", "i7x1")[:2] == (claude_run.session_name("i7x1", "p"), 2)


def test_launch_now_returns_the_display(monkeypatch):
    class R:
        stdout, stderr, returncode = "backgrounded · abcd1234 · x\n", "", 0
    monkeypatch.setattr(dispatch.subprocess, "run", lambda argv, **kw: R())
    assert dispatch._launch_now("p", "i7x1", display="#7 1회 제목")[0] == "#7 1회 제목"


def _mr(rid, issue=7):
    return {"id": rid, "issue_id": issue, "repo": "edge", "branch": "i7-fix", "base": "develop", "state": "failed",
            "detail": "", "green": "초록", "created": "2026-11-06T12:00:00", "updated": "2026-11-06T12:48:38"}


def _rs(label, rid=1, bg="732bcc45"):
    return {"id": rid * 10, "issue_id": 7, "tmux": label, "bg_id": bg, "claude_sid": "", "origin": "repair",
            "created": "2026-11-06T13:00:00"}


def test_repair_state_reads_new_and_old_repair_labels():
    import datetime as dt
    now = dt.datetime(2026, 11, 6, 13, 30, 0)
    live = [{"bg": "732bcc45", "sid": "", "status": "busy", "status_at": 0, "pid": 1, "sock": ""}]
    rows = [_mr(1)]
    for label in ("merge-1-i7-fix", "subexec-1-i1524-admin-account"):
        assert merge_queue.repair_state(rows[0], rows, [_rs(label)], live, now=now)["key"] == "repairing", label
    # 다른 큐 번호(12)의 새·옛 라벨은 큐 1 의 수리가 아니다
    for label in ("merge-12-i7-fix", "subexec-12-i7-fix"):
        assert merge_queue.repair_state(rows[0], rows, [_rs(label)], live, now=now)["key"] == "failed", label
