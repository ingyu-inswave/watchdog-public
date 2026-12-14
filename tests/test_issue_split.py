"""판 짜기 — 분량 추정·분할(이슈 #115 spec §8).

sessions 컬럼·어긋남 판정(tracker) + 산출물 파싱(issues)의 순수 함수·DB 규칙,
새 분할 거절(이슈 #1779 D10)과 이미 도는 사슬의 닫기 연결 테스트.
"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest
import config
import tracker
from helpers import capture_notes, notices_to_phone


def _conn(tmp_path):
    return tracker.connect(str(tmp_path / "t.db"))


# ── sessions 컬럼 (Task 1) ─────────────────────────────────────────────

def test_sessions_column_update_and_clear(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "판 짜기 대상", size="M")
    assert tracker.get(c, iid)["sessions"] is None      # 기본 NULL=미산출
    assert tracker.update(c, iid, sessions=3) is True
    assert tracker.get(c, iid)["sessions"] == 3
    assert tracker.update(c, iid, sessions="2") is True  # 폼 문자열도 수용
    assert tracker.get(c, iid)["sessions"] == 2
    assert tracker.update(c, iid, sessions="") is True   # 빈 값=해제
    assert tracker.get(c, iid)["sessions"] is None


def test_sessions_rejects_non_positive_and_garbage(tmp_path):
    c = _conn(tmp_path)
    iid = tracker.create(c, "x", size="M")
    tracker.update(c, iid, sessions=2)
    for bad in (0, -1, "abc", "1.5"):
        assert tracker.update(c, iid, sessions=bad) is False
        assert tracker.get(c, iid)["sessions"] == 2      # 기존 값 무변경


# ── size×sessions 어긋남 판정 (spec §3) ────────────────────────────────

@pytest.mark.parametrize("size,sessions,expected", [
    # 매트릭스 9칸(S·M·L × 1·2·3)
    ("S", 1, False), ("S", 2, True), ("S", 3, True),
    ("M", 1, False), ("M", 2, False), ("M", 3, True),
    ("L", 1, False), ("L", 2, False), ("L", 3, False),
    # NULL 2칸 — 어느 한쪽 미산출이면 판정 안 한다
    (None, 3, False), ("S", None, False),
])
def test_size_sessions_mismatch(size, sessions, expected):
    assert tracker.size_sessions_mismatch(size, sessions) is expected


def test_size_sessions_mismatch_garbage_is_false():
    assert tracker.size_sessions_mismatch("S", "많이") is False


# ── 산출물 파싱 (Task 2, spec §4·§8) ───────────────────────────────────

import issues  # noqa: E402

HEAD_OK = "크기: M\n판수: 3\n근거: 외부 의존 push 지점 1곳\n"

BLOCKS_2 = """### 판 1/2
범위: 조사·설계. 구현은 밖
크기: S
완료 판정: spec 확정

### 판 2/2 — 구현·검증
범위: 구현 전부
크기: M
완료 판정: pytest 초록
대기: push
"""


def test_parse_plan_head_normal():
    assert issues.parse_plan_head(HEAD_OK) == ("M", 3)


def test_parse_plan_head_missing_and_malformed():
    assert issues.parse_plan_head("") == (None, None)
    assert issues.parse_plan_head("근거: 그냥") == (None, None)
    # 판수 문자열·크기 오타 — 그 축만 None (fail-open)
    assert issues.parse_plan_head("크기: XL\n판수: 둘\n") == (None, None)
    assert issues.parse_plan_head("크기: s\n판수: 0\n") == ("S", None)


def test_parse_plan_head_ignores_block_size_lines():
    """블록 안 `크기:`(판별 크기)를 머리로 오인하면 안 된다 — 첫 블록에서 끊는다."""
    text = "판수: 2\n근거: x\n\n" + BLOCKS_2
    assert issues.parse_plan_head(text) == (None, 2)


def test_parse_split_plan_two_blocks():
    got = issues.parse_split_plan(HEAD_OK + "\n" + BLOCKS_2)
    assert [b["k"] for b in got] == [1, 2]
    assert got[0]["title"] == ""            # 판 1은 제목 없음(원본 제목 유지)
    assert got[0]["size"] == "S"
    assert got[0]["wait"] is None
    assert got[1]["title"] == "구현·검증"
    assert got[1]["wait"] == "push"
    assert "범위: 구현 전부" in got[1]["body"]


def test_parse_split_plan_renumbers_by_order():
    """k 불연속(사람이 블록을 지움) — 등장 순서로 1..N 재부여(리뷰 I3)."""
    text = ("### 판 2/3 — 갑\n범위: a\n\n"
            "### 판 5/9 — 을\n범위: b\n")
    got = issues.parse_split_plan(text)
    assert [(b["k"], b["title"]) for b in got] == [(1, "갑"), (2, "을")]


def test_parse_split_plan_blocks_beat_head_count():
    """머리 판수: 와 블록 수가 어긋나면 블록이 정본(리뷰 I3)."""
    text = "크기: L\n판수: 5\n근거: x\n\n" + BLOCKS_2
    assert len(issues.parse_split_plan(text)) == 2


def test_parse_split_plan_zero_or_one_block_empty():
    assert issues.parse_split_plan(HEAD_OK) == []           # 판수 1 산출물
    assert issues.parse_split_plan("### 판 1/1\n범위: 전부\n") == []
    assert issues.parse_split_plan("아무 형식도 아님") == []


def test_parse_split_plan_four_blocks_with_warning_line():
    """4판+ 산출물(승격 경고 줄 포함) — 경고 줄이 파싱을 깨지 않는다."""
    text = ("크기: L\n판수: 4\n근거: x\n"
            "> ⚠ 프로젝트 승격 검토: 판이 4개다\n\n"
            + "\n".join(f"### 판 {k}/4 — 판{k}\n범위: r{k}\n" for k in range(1, 5)))
    got = issues.parse_split_plan(text)
    assert [b["title"] for b in got] == ["판1", "판2", "판3", "판4"]


def test_apply_milestone_replaces_old_header_section():
    """옛 헤더 구획도 마커 기준으로 정상 교체된다(세대 차이 수용 — spec §4)."""
    old = ("서문\n\n" + issues.MILESTONE_BEGIN + "\n## 발사 전 이정표(자동 산출)\n\n"
           "옛 내용\n" + issues.MILESTONE_END + "\n꼬리")
    new = issues.apply_milestone(old, "크기: S\n판수: 1\n근거: x")
    assert "옛 내용" not in new
    assert "판수: 1" in new
    assert new.startswith("서문")
    assert new.rstrip().endswith("꼬리")
    assert issues.milestone_section(new).startswith("크기: S")


def test_milestone_section_missing_or_broken():
    assert issues.milestone_section("그냥 본문") == ""
    assert issues.milestone_section(issues.MILESTONE_BEGIN + "\n짝 없음") == ""


# ── 분할 거절 (이슈 #1779 D10 — 옛 분할 실행은 Task 4, spec §5) ──────────

SPLIT_TEXT = """크기: L
판수: 3
근거: push 대기 1곳, 머지 단위 3

### 판 1/3
범위: 조사
완료 판정: spec 확정

### 판 2/3 — 구현
범위: 구현 전부
크기: M
완료 판정: pytest 초록

### 판 3/3 — 검증·머지
범위: 라이브 검증
완료 판정: 왕복 1회
대기: push
"""


def _split_issue(c, title="큰 작업"):
    iid = tracker.create(c, title, body="원래 본문", size="M")
    new_body = issues.apply_milestone("원래 본문", SPLIT_TEXT)
    tracker.update(c, iid, body=new_body, sessions=3)
    return iid


def _form(**kw):
    return {k: [v] for k, v in kw.items()}


def _make_chain(conn, parent, n, wait=""):
    """이미 도는 사슬(이슈 #1779 D10 — 새 분할은 거절되지만 옛 사슬은 옛 기계로 끝까지 간다)을 분할이 하던 꼴로
    직접 짓는다. 원본은 `[1/n]` 접두·sessions 1, 판 k(2..n)는 판 k-1 의 자식 `[k/n] 판k` 이고 `_spawn_child` 로
    만들어 출처(`#<부모> 쪼갬`)·태그·프로젝트 승계가 분할과 같다. `wait`("push"·"merge")는 판 2..n 마다 그 대기
    태그를 단다(`bin/issue-split` 이 판 2부터 `대기:` 를 넣던 꼴). 판 id 목록(원본 포함)을 돌려준다."""
    row = tracker.get(conn, parent)
    ids, prev = [parent], row
    for k in range(2, n + 1):
        kid = issues._spawn_child(
            conn, prev, f"[{k}/{n}] 판{k}",
            body=issues.apply_milestone("", f"범위: 판 {k}\n\n출처: #{parent} 판 짜기 분할(판 {k}/{n})"),
            wait_push=wait == "push", wait_merge=wait == "merge")
        ids.append(kid)
        prev = tracker.get(conn, kid)
    tracker.update(conn, parent, title=f"[1/{n}] {row['title']}", sessions=1)
    return ids


def _snapshot(c):
    """이슈 행 전부(칸 전부)와 로그 수 — 거절이 아무것도 안 바꿨는지 잰다."""
    rows = [tuple(r) for r in c.execute("SELECT * FROM issue_task ORDER BY id")]
    logs = c.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0]
    return rows, logs


def _refusal(iid):
    return (f"새 분할은 만들지 않는다(#1779) — 판은 같은 이슈의 판 장부로 잇는다. "
            f"장부 등록: {config.CLI_BIN}/issue-milestone {iid} --file <장부.md> · "
            f"판 상태: {config.CLI_BIN}/issue-pan {iid} <판> <상태>")


@pytest.mark.parametrize("case", ["ledger", "partial-chain", "done", "no-section", "no-confirm"])
def test_split_is_refused_and_points_to_ledger(tmp_path, case):
    """새 분할은 어느 이슈에서든 거절한다(이슈 #1779 D10) — 판 장부가 있든, 옛 사슬 일부가 있든(옛 재개형 멱등 길),
    완료됐든, 구획이 없든, confirm 이 없든 같은 거절 화면(「분할을 실행할 수 없다」)과 판 장부 길 안내다.
    아무것도 만들거나 바꾸지 않는다(이슈 행·로그 그대로)."""
    import html as _html
    c = tracker.connect()
    if case == "no-section":
        iid = tracker.create(c, "구획 없음", body="본문뿐", size="M")
    else:
        iid = _split_issue(c)
    if case == "partial-chain":
        tracker.create(c, "[2/3] 구현", parent_id=iid, size="M")
    if case == "done":
        tracker.update(c, iid, state="done")
    form = {} if case == "no-confirm" else _form(confirm="1")
    before = _snapshot(c)
    code, body, loc = issues.handle_split(iid, form)
    assert (code, loc) == (200, "")
    text = _html.unescape(body)
    assert "분할을 실행할 수 없다" in text and _refusal(iid) in text
    assert _snapshot(c) == before


def test_split_missing_issue_is_404(tmp_path):
    code, _body, loc = issues.handle_split(99999, _form(confirm="1"))
    assert (code, loc) == (404, "")
    code, _body = issues.render_split_confirm("tok", 99999)
    assert code == 404


def test_split_confirm_page_shows_refusal(tmp_path):
    """확인 화면(GET)도 같은 거절 글을 보이고 실행 단추를 내지 않는다(이슈 #1779 D10)."""
    import html as _html
    c = tracker.connect()
    iid = _split_issue(c)
    before = _snapshot(c)
    code, html = issues.render_split_confirm("tok", iid)
    assert code == 200
    text = _html.unescape(html)
    assert "분할을 실행할 수 없다" in text and _refusal(iid) in text
    assert "분할 실행 —" not in text and f"/issues/{iid}/split" not in html
    assert _snapshot(c) == before


# ── close 연결 (Task 4, spec D1) ───────────────────────────────────────

def _attach_report(c, iid):
    """게이트 통과용 리포트 메타 행(test_issue_close 관례) — 파일은 안 만든다."""
    c.execute(
        "INSERT INTO issue_report(issue_id,title,bytes,created) VALUES(?,?,?,?)",
        (iid, "결과 리포트", 1, "2026-08-15T00:00:00"))
    c.commit()


def test_close_announces_next_pan(tmp_path, monkeypatch):
    c = tracker.connect()
    iid = _split_issue(c)
    _make_chain(c, iid, 3)
    chain = tracker.chain_of(c, iid)
    _attach_report(c, iid)
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 다음 판 안내(`next_round`)는 기록 갈래다(#20415 판 2)
    code, out = issues.handle_close_api(iid, "판 1 끝", end="완료")
    assert code == 200
    assert f'next: #{chain[1]["id"]}' in out
    assert len(sent) == 1 and "다음 판" in sent[0]["title"] + sent[0]["body"]
    # 발사분이 없어도 다음 판은 이어 뜬다(이슈 #1481)
    assert "launched" in out


def test_close_next_pan_auto_launch(tmp_path, monkeypatch):
    """auto_next 켠 판 1 완주 → close 가 판 2를 이어발사한다(리뷰 권고 장면 ①)."""
    c = tracker.connect()
    iid = _split_issue(c)
    _make_chain(c, iid, 3)
    chain = tracker.chain_of(c, iid)
    tracker.add_session(c, iid, "i1x1", bg_id="abcd1234", auto_next=1)
    _attach_report(c, iid)
    capture_notes(monkeypatch)
    monkeypatch.setattr(
        issues.dispatch, "run_claude",
        lambda *a, **kw: ("lbl", 0, "backgrounded · 0a1b2c34 · x"))
    code, out = issues.handle_close_api(iid, "판 1 끝", end="완료")
    assert code == 200 and "launched · 0a1b2c34" in out
    # 발사가 판 2에 기록됐다
    assert tracker.sessions_for(c, chain[1]["id"])


def test_close_does_not_relaunch_already_launched_next(tmp_path, monkeypatch):
    """다음 판에 이미 세션이 붙어 있으면(등록 시점 자동 발사된 후속) 재발사하지
    않는다 — 이중 발사가 같은 판을 두 세션이 잡는다."""
    c = tracker.connect()
    iid = _split_issue(c)
    _make_chain(c, iid, 3)
    chain = tracker.chain_of(c, iid)
    tracker.add_session(c, iid, "i1x1", bg_id="abcd1234", auto_next=1)
    tracker.add_session(c, chain[1]["id"], "i2x1", bg_id="deadbeef")
    _attach_report(c, iid)
    capture_notes(monkeypatch)
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: calls.append(a) or ("l", 0, "x"))
    _code, out = issues.handle_close_api(iid, "끝", end="완료")
    assert calls == [] and "launched" not in out
    assert f'next: #{chain[1]["id"]}' in out


# ── followup_block 분기 (Task 4, spec D1-2) ────────────────────────────

def test_followup_block_branches_on_next_pan():
    base = issues.followup_block(7, 70, False)
    assert "issue-followup 7" in base
    branched = issues.followup_block(7, 70, False, next_pan=9)
    assert "다음 판 #9" in branched
    assert "issue-followup 7" not in branched         # 병렬 가지 지시가 없다
    assert "issue-log 9" in branched


# ── 판 짜기 저장 경로 (Task 3, spec §4) ────────────────────────────────

def test_milestone_api_records_size_sessions(tmp_path, monkeypatch):
    c = tracker.connect()
    iid = tracker.create(c, "대상", body="본문", size="M")
    sent = capture_notes(monkeypatch)
    code, _out = issues.handle_milestone_api(iid, SPLIT_TEXT)
    assert code == 200
    row = tracker.get(c, iid)
    assert row["size"] == "L" and row["sessions"] == 3
    assert issues.has_milestone(row["body"])
    assert len(sent) == 1 and "계획이 섰다" in sent[0]["title"] + sent[0]["body"]     # 분할 권유는 거뒀다(이슈 #1779) — 꼴 손질 뒤 요지는 본문 몫(원장 행 제목은 호출부 그대로)
    assert "분할" not in sent[0]["title"] + sent[0]["body"]


def test_milestone_api_single_pan_notice(tmp_path, monkeypatch):
    c = tracker.connect()
    iid = tracker.create(c, "대상", body="본문", size="M")
    sent = capture_notes(monkeypatch)
    code, _out = issues.handle_milestone_api(
        iid, "크기: S\n판수: 1\n근거: 작다\n\n착수 계획: 바로")
    assert code == 200
    row = tracker.get(c, iid)
    assert row["size"] == "S" and row["sessions"] == 1
    assert len(sent) == 1 and "판 짜기" in sent[0]["title"] + sent[0]["body"]


def test_milestone_api_malformed_head_still_saves(tmp_path, monkeypatch):
    """머리 파싱 실패는 구획 저장을 막지 않는다(fail-open) — 파싱 못 한 필드는
    새로 못 박고 등록 시점 값 그대로 남는다. size 는 이슈 #703 크기 게이트로
    등록 때 이미 필수라 여기서 None 이 아니라 등록값(M)이 그대로다."""
    c = tracker.connect()
    iid = tracker.create(c, "대상", body="본문", size="M")
    capture_notes(monkeypatch)
    code, _out = issues.handle_milestone_api(iid, "형식 없는 이정표")
    assert code == 200
    row = tracker.get(c, iid)
    assert issues.has_milestone(row["body"])
    assert row["size"] == "M" and row["sessions"] is None


# ── 화면 표식 (Task 5) ─────────────────────────────────────────────────

def test_collapse_chains_shows_first_live_pan(tmp_path):
    """N판 동시 open 사슬 — 표시 행은 최소 id live(진행 중인 첫 판, 리뷰 I6)."""
    c = tracker.connect()
    iid = _split_issue(c)
    _make_chain(c, iid, 3)
    rows = tracker.list_issues(c)
    out = tracker.collapse_chains(c, rows)
    disp = [r for r in out if r.get("_open_n") == 3]
    assert len(disp) == 1
    assert disp[0]["id"] == iid                       # 첫 판(원본)이 선다


def test_collapse_chains_single_open_unchanged(tmp_path):
    """기존 사후 인계 사슬(동시 open 1) — 종전대로 말단 미완이 선다."""
    c = tracker.connect()
    a = tracker.create(c, "부모", size="M")
    b = tracker.create(c, "후속", parent_id=a, size="M")
    tracker.update(c, a, state="done")
    out = tracker.collapse_chains(c, tracker.list_issues(c))
    assert len(out) == 1 and out[0]["id"] == b


def test_detail_has_no_split_button_but_keeps_badge(tmp_path):
    """상세 화면은 분할 단추를 내지 않는다(이슈 #1779 — 판 장부는 한 이슈에서 잇는다). 어긋남 배지는 그대로."""
    c = tracker.connect()
    iid = _split_issue(c)
    tracker.update(c, iid, size="S")                  # S인데 3판 → 배지
    code, html = issues.render_issue_detail("tok", iid)
    assert code == 200
    assert f"/issues/{iid}/split" not in html and "분할 실행" not in html
    assert "S인데 3판" in html
    assert 'name="sessions"' in html                  # 편집 폼 입력


def test_detail_hides_split_button_when_done_or_no_section(tmp_path):
    c = tracker.connect()
    iid = _split_issue(c)
    tracker.update(c, iid, state="done")
    _code, html = issues.render_issue_detail("tok", iid)
    assert "분할 실행" not in html
    iid2 = tracker.create(c, "구획 없음", body="본문", size="M")
    tracker.update(c, iid2, sessions=2)
    _code, html = issues.render_issue_detail("tok", iid2)
    assert "분할 실행" not in html


def test_scan_diagnostics_exclude_pan_prefix():
    import plan
    rows = [
        {"id": 1, "title": "[2/3] 로그인 구현", "parent_id": None},
        {"id": 2, "title": "[2/3] 결제 정리", "parent_id": None},
        {"id": 3, "title": "[ESQ] 알파", "parent_id": None},
        {"id": 4, "title": "[ESQ] 베타", "parent_id": None},
    ]
    groups = plan.prefix_groups(rows)
    assert "2/3" not in groups and "ESQ" in groups
    # 접두를 벗겨 비교하므로 [2/3] 자체가 유사쌍 근거가 되지 않는다
    pairs = plan.similar_pairs(rows, threshold=0.3)
    assert all(not ({a["id"], b["id"]} == {1, 2}) for _j, a, b in pairs)


def test_close_does_not_launch_wait_push_pan(tmp_path, monkeypatch):
    """다음 판이 push 대기(wait:push)면 close 연결이 발사하지 않는다(리뷰 C1)
    — 여기서 쏘면 push 전에 뜨고, batch 가 push 시점에 태그 단위로 또 쏜다."""
    c = tracker.connect()
    text = ("크기: L\n판수: 2\n근거: x\n\n"
            "### 판 1/2\n범위: a\n\n"
            "### 판 2/2 — push 후속\n범위: b\n대기: push\n")
    iid = tracker.create(c, "큰 작업", body=issues.apply_milestone("", text), size="M")
    tracker.update(c, iid, sessions=2)
    _make_chain(c, iid, 2, wait="push")
    chain = tracker.chain_of(c, iid)
    tracker.add_session(c, iid, "i1x1", bg_id="abcd1234", auto_next=1)
    _attach_report(c, iid)
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 다음 판 안내(`next_round`)는 기록 갈래다(#20415 판 2)
    calls = []
    monkeypatch.setattr(issues.dispatch, "run_claude",
                        lambda *a, **kw: calls.append(a) or ("l", 0, "x"))
    code, out = issues.handle_close_api(iid, "판 1 끝", end="완료")
    assert code == 200 and calls == []                # 발사 없음
    assert f'next: #{chain[1]["id"]}' in out
    assert "next-wait: push 대기 판" in out
    assert len(sent) == 1 and "push 감지 시 자동 재개" in sent[0]["body"]


def test_close_note_says_session_already_attached(tmp_path, monkeypatch):
    """다음 판에 세션이 이미 붙어 있으면 알림이 '발사해라'를 말하지 않는다
    (리뷰 I1 — 사람 손 이중 발사 유도 방지)."""
    c = tracker.connect()
    iid = _split_issue(c)
    _make_chain(c, iid, 3)
    chain = tracker.chain_of(c, iid)
    tracker.add_session(c, chain[1]["id"], "i2x1", bg_id="deadbeef")
    _attach_report(c, iid)
    sent = capture_notes(monkeypatch)
    notices_to_phone()      # 다음 판 안내(`next_round`)는 기록 갈래다(#20415 판 2)
    issues.handle_close_api(iid, "끝", end="완료")
    assert len(sent) == 1
    assert "세션이 이미 붙어 있다" in sent[0]["body"]
    assert "발사해라" not in sent[0]["body"]


def test_parse_split_plan_accepts_en_dash():
    got = issues.parse_split_plan("### 판 1/2 – 갑\n범위: a\n\n"
                                  "### 판 2/2 – 을\n범위: b\n")
    assert [b["title"] for b in got] == ["갑", "을"]
