"""닫기 문지기 — 남은 판이 있으면 세션 길로 닫지 않는다(이슈 #1779 판 1, Task 4).

판 장부가 있는 열린 이슈를 `issue-close` 로 닫으면 판마다 끝남(착지 sha 근거)·안 함(사람이 「안 한다」로
답한 「판 안 함」 결정 근거)인지 잰다. 상태 줄 글자만으로는 통과하지 못한다. 거절문은 #1609 꼴(409 평문,
`bin_` 를 붙인 전체 경로 명령)이고 탈출구 플래그는 없다."""
import sqlite3

import pytest

import issues
import pan_ledger as pl
import tracker
from test_issue1609 import REG, _report
from test_issue1609 import _answer as _answer_reg
from test_issue1609 import _ask as _ask_reg
from test_issue_close import _load_cli
from test_pan_apply import SKIP3, _answer, _landed
from test_pan_apply import _ask as _ask_skip
from test_pan_ledger import LEDGER


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _ledgered_with_report(conn, body=LEDGER):
    """판 1 끝남(착지 sha 있음)·판 2 진행·판 3 없음 — 결과 리포트가 붙은 장부 이슈."""
    iid = tracker.create(conn, "트랙", size="L", body=body)
    _report(conn, iid)
    if pl.parse_ledger(body):
        _landed(conn, iid, sha="52811040e8", branch="i1-a")
    return iid


def _land_and_mark(conn, iid, k, sha):
    _landed(conn, iid, sha=sha, branch=f"i1-p{k}")
    code, text = pl.apply(conn, iid, k, f"끝남 {sha}")
    assert code == 200, text


def _skip_by_user(conn, iid, k):
    d, addr = _ask_skip(conn, iid, SKIP3.replace("판 3", f"판 {k}"))
    _answer(conn, d, 1, by="user")
    code, text = pl.apply(conn, iid, k, f"안 함 {addr}")
    assert code == 200, text
    return addr


def _state(conn, iid):
    return tracker.get(conn, iid)["state"]


# ── 거절과 통과 ───────────────────────────────────────────────────────

def test_close_refused_with_unfinished_pans(conn):
    iid = _ledgered_with_report(conn)            # 판 1 끝남(착지 sha 있음)·판 2 진행·판 3 없음
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409, text
    assert "판 2/3" in text and "판 3/3" in text and "issue-pan" in text and "[판 안 함]" in text
    assert "판 1/3" not in text                  # 근거가 맞는 끝남은 남은 판이 아니다
    assert text.splitlines()[0] == f"판 장부에 닫히지 않은 판이 2개 있다 — #{iid} 를 닫지 않았다."
    bin_ = issues.cli_bin_for(None)
    assert f"{bin_}/issue-pan {iid} <판> 끝남 <sha>" in text
    assert f"{bin_}/issue-pan {iid} <판> 안 함 {iid}.<순번>" in text
    assert f"{bin_}/issue-log {iid} '[결정 필요] [판 안 함] 판 <번호>" in text
    assert "(이 이슈의 착지 머지: 52811040e8)" in text
    assert text.rstrip().endswith("그리고 같은 명령으로 다시 닫아라.")
    assert _state(conn, iid) != "done"


def test_close_passes_when_all_done_or_skipped(conn):
    iid = _ledgered_with_report(conn)
    _land_and_mark(conn, iid, 2, "cccccccccc")
    _skip_by_user(conn, iid, 3)                   # [판 안 함] 결정 + user 답 + issue-pan 안 함
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200
    assert _state(conn, iid) == "done"


def _make_ask(conn, iid):
    """`iid` 에 사본 행(`team_ask`)을 달아 요청 이슈로 만든다 — 합류한 콘솔의 표 꼴."""
    import teamschema
    teamschema.ensure_tables(conn)
    conn.execute("INSERT INTO team_ask(issue_id, from_login, to_login, state) VALUES (?, 'alice', 'bob', 'waiting')", (iid,))
    conn.commit()


def test_ask_issue_body_ledger_does_not_block_close(conn):
    """요청 이슈(사본 행이 있는 이슈)의 본문 속 이정표 구획은 팀원 글이라 판 장부로 세지 않는다(F-1·F-9·R2-1 과 같은 판정) —
    닫기가 그 까닭으로 409 를 내지 않는다. 같은 본문의 보통 이슈는 그대로 409."""
    plain = _ledgered_with_report(conn)
    asked = _ledgered_with_report(conn)
    _make_ask(conn, asked)
    assert pl.close_gate(conn, plain, "/b") != ""
    assert pl.close_gate(conn, asked, "/b") == ""
    code, text = issues.handle_close_api(asked, "끝", end="완료")
    assert code != 409 or "판 장부" not in text, text
    assert issues.handle_close_api(plain, "끝", end="완료")[0] == 409


def test_status_text_alone_does_not_pass(conn):
    """본문을 손으로 `상태: 끝남 deadbeefde` 로 고쳐도 착지 sha 가 없으면 409."""
    iid = _ledgered_with_report(conn)
    # 안 함은 이 이슈의 주소를 쓰되 그 결정이 없다 — 근거 없는 글자만 있는 셈이다.
    tracker.update(conn, iid, body=LEDGER.replace("상태: 진행", "상태: 끝남 deadbeefde").replace(
        "### 판 3/3 – 매일 점검\n크기: M\n", f"### 판 3/3 – 매일 점검\n크기: M\n상태: 안 함 {iid}.1\n"))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409, text
    assert f"판 2/3 「같은 이슈 이어 가기」 — 끝남 deadbeefde — 이 이슈(#{iid})의 착지한 머지 가운데 deadbeefde 가 없고" in text
    assert f"판 3/3 「매일 점검」 — 안 함 {iid}.1 — 결정 {iid}.1 이 없다" in text
    assert _state(conn, iid) != "done"


def test_next_step_hint_survives_for_unbacked_done_and_skip(conn):
    """근거가 안 선 끝남·안 함 줄은 길어도 끝의 다음 할 일이 잘리지 않는다."""
    iid = _ledgered_with_report(conn)
    d, addr = _ask_skip(conn, iid)                 # 판 3 「판 안 함」 결정 — 아직 답 없음
    long_sha = "deadbeef" * 5
    tracker.update(conn, iid, body=LEDGER.replace("상태: 진행", f"상태: 끝남 {long_sha}").replace(
        "### 판 3/3 – 매일 점검\n크기: M\n", f"### 판 3/3 – 매일 점검\n크기: M\n상태: 안 함 {addr}\n"))
    why = pl.close_gate(conn, iid, "/opt/wd/bin")
    line2 = next(ln for ln in why.splitlines() if ln.startswith("  - 판 2/3"))
    line3 = next(ln for ln in why.splitlines() if ln.startswith("  - 판 3/3"))
    assert line2.endswith("끝남은 그 판의 머지가 착지한 뒤에 적는다"), line2
    assert line3.endswith("사람이 「안 한다」로 답한 뒤에 적는다"), line3


def test_one_landed_sha_on_two_pans_is_refused(conn):
    """착지 sha 하나를 두 판의 끝남에 손으로 적으면 닫히지 않는다 — 머지 하나가 두 판을 끝내지 않는다."""
    iid = _ledgered_with_report(conn)              # 판 1 끝남 52811040e8 은 착지해 있다
    _skip_by_user(conn, iid, 3)
    tracker.update(conn, iid, body=tracker.get(conn, iid)["body"].replace("상태: 진행", "상태: 끝남 52811040e8"))
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409, text
    assert "판 2/3 「같은 이슈 이어 가기」 — 끝남 52811040e8 — 52811040e8 는 판 1 의 끝남에 이미 있다" in text
    assert "판 3/3" not in text
    assert _state(conn, iid) != "done"


def test_db_error_in_gate_is_500_and_issue_stays_open(conn, monkeypatch):
    iid = _ledgered_with_report(conn)

    def _boom(*_a, **_k):
        raise sqlite3.Error("디스크가 잠겼다")

    monkeypatch.setattr(pl, "landed_shas", _boom)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 500 and "디스크가 잠겼다" in text, text
    assert _state(conn, iid) != "done"


def test_unreadable_status_blocks_close(conn):
    body = LEDGER.replace("상태: 진행", "상태: 거의 끝남")
    iid = _ledgered_with_report(conn, body)
    _skip_by_user(conn, iid, 3)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409, text
    assert "판 2/3" in text and "못 읽는 상태 줄: 거의 끝남" in text
    assert "판 3/3" not in text


def test_waiting_pan_blocks_close(conn):
    """기다림 판(앞날짜)은 남은 판이다 — 닫히지 않고 그 판을 이름으로 든다."""
    body = LEDGER.replace("상태: 진행", "상태: 기다림 2099-12-09 — 한 달 오탐 집계")
    iid = _ledgered_with_report(conn, body)
    _skip_by_user(conn, iid, 3)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409, text
    assert text.splitlines()[0] == f"판 장부에 닫히지 않은 판이 1개 있다 — #{iid} 를 닫지 않았다."
    line = next(ln for ln in text.splitlines() if ln.startswith("  - 판 2/3"))
    assert "「같은 이슈 이어 가기」" in line and "2099-12-09" in line, line
    assert "판 3/3" not in text
    assert _state(conn, iid) != "done"


def test_cut_end_is_gated_too(conn):
    iid = _ledgered_with_report(conn)
    for end in ("절단", "인계"):
        code, text = issues.handle_close_api(iid, "그만", end=end)
        assert code == 409 and "판 장부에 닫히지 않은 판이" in text, (end, text)
    assert _state(conn, iid) != "done"


# ── 게이트를 안 타는 이슈 ─────────────────────────────────────────────

def test_issue_without_ledger_closes_as_before(conn):
    iid = _ledgered_with_report(conn, body="장부 없는 본문\n")
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def test_fenced_example_ledger_is_not_gated(conn):
    iid = _ledgered_with_report(conn, body="보기:\n```\n" + LEDGER + "```\n")
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def test_old_expanded_block_with_children_and_no_status_passes(conn):
    """#1016 사슬로 펼친 옛 구획 — 상태 줄이 없고 자식이 판을 맡는다."""
    old = "\n".join(ln for ln in LEDGER.split("\n") if not ln.startswith("상태:"))
    iid = _ledgered_with_report(conn, old)
    # 쪼개기(`_spawn_child`)가 찍는 출처 그대로 — 그 자식만 판을 맡은 것으로 본다.
    assert tracker.create(conn, "판 2 조각", size="M", parent_id=iid, src=("child", f"#{iid} 쪼갬"))
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200


def _old_block(conn):
    old = "\n".join(ln for ln in LEDGER.split("\n") if not ln.startswith("상태:"))
    return _ledgered_with_report(conn, old)


def test_followup_child_does_not_excuse_untouched_ledger(conn, monkeypatch):
    """장부만 있는 이슈의 `issue-followup` 후속(실제 handoff 길)은 판을 맡은 자식이 아니다 — 409.
    장부 이슈의 후속은 판 2 부터 같은 이슈에 잇는다(D2-3) — 자식을 만드는 길은 `--outside` 다."""
    iid = _old_block(conn)
    monkeypatch.setattr(issues, "_auto_launch", lambda *a, **k: "launched · zzzz")
    code, text = issues.handle_handoff_api(iid, "잔여", "본문", launch="0", outside="판 밖 별건")
    assert code == 200 and text.startswith("followup #"), text
    kid = int(text.split()[1].lstrip("#"))
    assert tracker.get(conn, kid)["parent_id"] == iid
    code, text = issues.handle_close_api(iid, "끝", end="인계")
    assert code == 409 and "3개" in text.splitlines()[0], text
    assert _state(conn, iid) != "done"


def test_parent_flag_child_does_not_excuse_untouched_ledger(conn):
    """`issue-new --parent` 로 단 자식(cli 출처)도 판을 맡은 자식이 아니다 — 409."""
    iid = _old_block(conn)
    assert tracker.create(conn, "별건", size="M", parent_id=iid, src=("cli", "issue-new"))
    assert tracker.create(conn, "남의 쪼갬", size="M", parent_id=iid, src=("child", f"#{iid + 99} 쪼갬"))
    code, text = issues.handle_close_api(iid, "끝", end="인계")
    assert code == 409 and "3개" in text.splitlines()[0], text
    assert _state(conn, iid) != "done"


def test_old_expanded_block_without_children_is_gated(conn):
    old = "\n".join(ln for ln in LEDGER.split("\n") if not ln.startswith("상태:"))
    iid = _ledgered_with_report(conn, old)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and "3개" in text.splitlines()[0], text


def test_children_do_not_excuse_a_ledger_with_status_lines(conn):
    iid = _ledgered_with_report(conn)
    assert tracker.create(conn, "자식", size="M", parent_id=iid)
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 409


def test_reclose_of_done_issue_is_idempotent(conn):
    iid = _ledgered_with_report(conn)
    _land_and_mark(conn, iid, 2, "cccccccccc")
    _skip_by_user(conn, iid, 3)
    assert issues.handle_close_api(iid, "끝", end="완료")[0] == 200
    # 닫힌 뒤 누가 본문을 손으로 되돌려도 재닫기(재시도)는 게이트를 안 탄다.
    tracker.update(conn, iid, body=LEDGER)
    assert issues.handle_close_api(iid, "끝")[0] == 200


def test_registered_gate_still_runs_first(conn):
    iid = _ledgered_with_report(conn)
    d = _ask_reg(conn, iid, REG)
    _answer_reg(conn, d, 1)
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409
    # 첫 줄 글은 #1609·#1795 가 소유한다 — 그 문지기의 거절문이라는 것만 잰다(물음 주소와 처리 줄 머리).
    first = text.splitlines()[0]
    assert "판 밖 등록 물음" in first and first.endswith(f"#{iid} 를 닫지 않았다."), text
    assert f"{iid}.{d['seq']}" in text and tracker.REGISTER_DONE_TAG in text, text
    assert "판 장부에 닫히지 않은 판이" not in text
    # 처리 줄을 남기면 판 장부 문지기가 그다음에 걸린다 — 둘 다 걸릴 때 등록 문지기가 앞이라는 순서의 증거다.
    tracker.add_log(conn, iid, f"{tracker.REGISTER_DONE_TAG} {iid}.{d['seq']} → 기록만 남긴다")
    code, text = issues.handle_close_api(iid, "끝", end="완료")
    assert code == 409 and text.startswith("판 장부에 닫히지 않은 판이"), text


# ── 거절문 꼴 ─────────────────────────────────────────────────────────

def test_close_gate_lists_evidence_problem_and_landed_shas(conn):
    iid = _ledgered_with_report(conn)
    for i in range(7):
        _landed(conn, iid, sha=f"{i}" * 10, branch=f"i1-x{i}")
    why = pl.close_gate(conn, iid, "/opt/wd/bin")
    shas = ", ".join(f"{i}" * 10 for i in (6, 5, 4, 3, 2))
    assert f"(이 이슈의 착지 머지: {shas})" in why
    assert pl.close_gate(conn, tracker.create(conn, "빈", size="S"), "/opt/wd/bin") == ""


def test_close_gate_says_none_when_nothing_landed(conn):
    iid = tracker.create(conn, "트랙", size="L", body=LEDGER.replace("상태: 끝남 52811040e8\n", ""))
    why = pl.close_gate(conn, iid, "/opt/wd/bin")
    assert "(이 이슈의 착지 머지: 없음)" in why and "판 1/3" in why


def test_worst_case_refusal_survives_the_cli_cap(conn):
    """판이 많고 제목이 길어도 거절문이 `bin/issue-close` 상한 안이라 아래 명령이 잘리지 않는다."""
    blocks = "\n\n".join(f"### 판 {k}/40 — {'긴 제목' * 40}\n상태: 거의 {'가' * 300}" for k in range(1, 41))
    body = f"<!-- 이정표:시작 -->\n{blocks}\n<!-- 이정표:끝 -->\n"
    iid = tracker.create(conn, "큰 트랙", size="L", body=body)
    for i in range(5):
        _landed(conn, iid, sha=f"{i}" * 40, branch=f"i1-y{i}")
    why = pl.close_gate(conn, iid, "/opt/a/rather/long/install/path/to/the/watchdog/bin")
    assert len(why) < _load_cli().MAX_ERR_CHARS, len(why)
    assert "판 40/40" not in why and "외 " in why       # 목록은 잘리고 건수로 접는다
    assert why.rstrip().endswith("그리고 같은 명령으로 다시 닫아라.")


def test_worst_case_unbacked_claims_survive_the_cli_cap(conn):
    """근거가 안 선 끝남(40자 sha)이 가득해도 — 값과 사유를 따로 싣는 줄이 가장 길다 — 상한 안이다."""
    blocks = "\n\n".join(f"### 판 {k}/40 — {'긴 제목' * 40}\n상태: 끝남 {k:040x}" for k in range(1, 41))
    iid = tracker.create(conn, "큰 트랙", size="L", body=f"<!-- 이정표:시작 -->\n{blocks}\n<!-- 이정표:끝 -->\n")
    for i in range(5):
        _landed(conn, iid, sha=f"{i}" * 40, branch=f"i1-z{i}")
    why = pl.close_gate(conn, iid, "/opt/a/rather/long/install/path/to/the/watchdog/bin")
    assert len(why) < _load_cli().MAX_ERR_CHARS, len(why)
    assert why.rstrip().endswith("그리고 같은 명령으로 다시 닫아라.")
