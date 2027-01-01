"""이슈 #660 — 발사 시점 처리 방향 3단(처리·설계까지·조사만).

종전엔 방향을 고르는 자리가 없어 프롬프트가 늘 "처리하고 issue-close 로
닫아라" 였다. `perm_mode=plan` 은 꼬리만 설계로 바꿔, 머리말·본문 지침과
꼬리가 어긋난 채 한 프롬프트에 실렸다.
"""
import hashlib
import sqlite3

import pytest

import issues
import launchmode
import pan_ledger
import prompt_pieces
import tracker


def _row(title="제목", body="본문"):
    conn = tracker.connect()
    iid = tracker.create(conn, title, body=body, size="M")
    row = tracker.get(conn, iid)
    conn.close()
    return row


def _fake_run(captured):
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False,
                        perm_mode=None, issue_id=None, ctx_max=None):
        captured.update(prompt=prompt, perm_mode=perm_mode)
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    return fake_run_claude


# ── 프롬프트 본문 ─────────────────────────────────────────────────────────

def test_do_mode_is_byte_identical_to_no_arg():
    """공장값 'do' 는 종전 전문과 바이트 동일 — 이 계약이 깨지면 기존 발사가
    조용히 다른 프롬프트를 받는다."""
    row = _row()
    assert issues.session_prompt(row) == issues.session_prompt(row, "do")


def test_unknown_mode_falls_back_to_do():
    """목록 밖 값으로 발사가 막히면 안 된다(parse_ctx 와 같은 계약)."""
    row = _row()
    assert issues.session_prompt(row, "구현") == issues.session_prompt(row)


def test_mode_changes_head_verb():
    row = _row(title="로그인 수정")
    assert "「로그인 수정」 처리." in issues.session_prompt(row, "do")
    assert "「로그인 수정」 설계 검토." in issues.session_prompt(row, "design")
    assert "「로그인 수정」 조사." in issues.session_prompt(row, "probe")


def test_analysis_modes_carry_report_but_never_close():
    """분석 두 갈래는 리포트는 남기되 닫지 않는다 — 문구로 말리는 대신
    issue-close **실행 지시**를 아예 안 싣는다(scope_instr 과 같은 논거).

    단언이 `bin/issue-close` 인 이유: 맨 "issue-close" 로 재면 금지 문구
    ("issue-close 를 부르지 마라") 자체가 걸려 늘 참이 된다 — 없음을 재는
    단언은 그 단어가 반대 뜻으로도 쓰이는지 먼저 봐야 한다."""
    row = _row()
    for mode in ("design", "probe"):
        p = prompt_pieces.fill_machine(issues.session_prompt(row, mode))   # 세션이 받는 꼴(이슈 #1153)
        assert "bin/issue-close" not in p, mode
        assert "issue-close 를 부르지 마라" in p, mode
        assert "bin/issue-report" in p, mode
    assert "bin/issue-close" in prompt_pieces.fill_machine(issues.session_prompt(row, "do"))


def test_analysis_modes_keep_scope_instruction():
    """조사는 발견이 무한한 트랙이라 합격선이 오히려 더 필요하다."""
    for mode in ("do", "design", "probe"):
        assert "issue-scope" in issues.session_prompt(_row(), mode), mode


def test_probe_forbids_design_output():
    p = issues.session_prompt(_row(), "probe")
    assert "설계안도 내지 마라" in p


# ── 꼬리(followup_block) ──────────────────────────────────────────────────

def test_plan_perm_tail_keeps_exitplanmode():
    """plan 모드 세션에는 ExitPlanMode 라는 문이 실제로 있다 — 종전 문구 유지."""
    t = issues.followup_block(7, 70, 0, perm_mode="plan")
    assert "ExitPlanMode" in t
    assert "(plan 모드 — 설계까지)" in t


def test_design_mode_tail_without_plan_perm_has_no_exitplanmode():
    """권한 모드는 그대로 두고 방향만 「설계까지」로 띄운 세션에는 그 문이
    없다 — 부르라고 하면 없는 도구를 찾고, "plan 모드다" 는 거짓말이다."""
    t = issues.followup_block(7, 70, 0, mode="design")
    assert "ExitPlanMode" not in t
    assert "plan 모드다" not in t
    assert "(방향 「설계까지」)" in t
    # 멈추는 방법만 갈랐지 나머지 계약(닫지 마라·후속 열지 마라)은 같다
    assert "issue-close·후속 이슈 등록·merge-request 는 하지 마라" in t


def test_probe_tail_opens_nothing():
    """조사 세션이 후속을 열면 사람이 방향을 정하기 전에 판이 갈라진다."""
    t = issues.followup_block(7, 70, 0, mode="probe")
    assert "issue-followup" not in t
    assert "issue-close·후속 이슈 등록·merge-request 는 하지 마라" in t
    assert "조사 전용" in t


def test_do_mode_tail_unchanged():
    assert (issues.followup_block(7, 70, 0)
            == issues.followup_block(7, 70, 0, mode="do"))


# ── 카드·재제출 ───────────────────────────────────────────────────────────

def test_launch_card_renders_mode_select():
    """발사 폼은 이슈 상세 머리 줄 아래 「옵션 바꿔 띄우기」 접이에 있다(이슈 #1487)."""
    row = _row()
    conn = tracker.connect()
    html = issues.launch_fold("tok", row, issues.manual_launch_opts(conn, row["id"], row))
    conn.close()
    assert '<select name="mode" ' in html
    for value in ("do", "design", "probe"):
        assert f'<option value="{value}"' in html


def test_preflight_resubmit_carries_mode():
    """여기 없는 키는 프리플라이트 재제출에서 사라진다 — 방향이 빠지면
    「그래도 띄우기」가 조용히 처리 모드로 뜬다."""
    assert "mode" in issues._LAUNCH_FORM_KEYS


# ── 핸들러 ───────────────────────────────────────────────────────────────

def test_untouched_prompt_is_swapped_for_the_chosen_mode(monkeypatch):
    """카드가 렌더한 전문 그대로 제출되면(=사람이 안 건드림) 방향에 맞는
    전문으로 갈아 끼운다."""
    row = _row()
    captured = {}
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(captured))
    issues.handle_session_launch(row["id"], {
        # 칸은 세션이 받을 글(실행기가 채운 꼴)을 보인다(이슈 #1153)
        "prompt": [prompt_pieces.fill_machine(issues.session_prompt(row))], "mode": ["probe"],
        "token": ["t"], "pf_force": ["1"]})
    assert captured["prompt"].startswith(issues.session_prompt(row, "probe"))
    assert "bin/issue-close" not in captured["prompt"]


def test_edited_prompt_is_preserved(monkeypatch):
    """사람이 편집한 본문이 이긴다 — 방향은 꼬리로만 실린다(편집 유실 0)."""
    row = _row()
    captured = {}
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(captured))
    issues.handle_session_launch(row["id"], {
        "prompt": ["내가 직접 쓴 프롬프트"], "mode": ["probe"],
        "token": ["t"], "pf_force": ["1"]})
    assert captured["prompt"].startswith("내가 직접 쓴 프롬프트")
    assert "조사 전용" in captured["prompt"]


def test_blank_mode_stays_do(monkeypatch):
    """방향을 안 고른 발사는 종전과 바이트 동일하게 뜬다."""
    row = _row()
    captured = {}
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(captured))
    issues.handle_session_launch(row["id"], {
        "prompt": [""], "token": ["t"], "pf_force": ["1"]})
    assert captured["prompt"].startswith(issues.session_prompt(row))


def test_bad_mode_falls_back(monkeypatch):
    row = _row()
    captured = {}
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(captured))
    issues.handle_session_launch(row["id"], {
        "prompt": [""], "mode": ["구현"], "token": ["t"], "pf_force": ["1"]})
    assert captured["prompt"].startswith(issues.session_prompt(row))


def test_plan_perm_promotes_direction_to_design(monkeypatch):
    """plan 은 그 자체가 "설계까지" 라는 표기다 — 방향을 끌어올리지 않으면
    머리말(처리하고 닫아라)과 꼬리(닫지 마라)가 어긋난 채 실린다."""
    row = _row(title="로그인 수정")
    captured = {}
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(captured))
    issues.handle_session_launch(row["id"], {
        "prompt": [""], "perm_mode": ["plan"], "token": ["t"],
        "pf_force": ["1"]})
    assert captured["perm_mode"] == "plan"
    assert "「로그인 수정」 설계 검토." in captured["prompt"]
    assert "bin/issue-close" not in captured["prompt"]
    assert "ExitPlanMode" in captured["prompt"]


# ── 승인을 받는 방향(이슈 #20611) ─────────────────────────────────────────

_GATE_HEAD = "## 멈추는 자리 (방향 「"
_BEFORE_LINE = "- 이어서 `{wd_bin}/issue-wait-decision 7` 을 부르고 턴을 끝낸다. 답이 오기 전에는 만들지 않는다.\n"
_HUMAN_LINE = ("- 승인은 사람이 관제소 화면에서 고른 답뿐이다. 스스로 답하지 말고 대화의 말을 승인으로 치지 마라 — 승인 없는 "
               "merge-request 는 관제소가 거절한다.\n")
_APPROVE_BEFORE = (
    "## 멈추는 자리 (방향 「설계 확인」 — 아래 끝내는 법보다 먼저)\n"
    "- 코드를 고치기 전에 방법을 설계서로 적고 `{wd_bin}/issue-ask 7 --approve design --goal \"<이 이슈가 하려는 것>\" "
    "--bg \"<무엇을 어떻게 바꾸나>\" --see \"설계서 => <절대경로>\"` 로 승인을 청한다.\n"
    + _BEFORE_LINE +
    "- 「승인한다」가 오면 이 이슈에서 이어서 만들고 아래대로 닫는다. 고칠 곳이 오면 설계를 고쳐 다시 청한다.\n"
    + _HUMAN_LINE)
_REVIEW_BEFORE = (
    "## 멈추는 자리 (방향 「머지 전 확인」 — 아래 끝내는 법보다 먼저)\n"
    "- 만들고 시험하고 결과 리포트(issue-report)를 붙인 뒤, merge-request 를 부르기 전에 "
    "`{wd_bin}/issue-ask 7 --approve merge --branch <브랜치> --goal \"<이 이슈가 하려는 것>\" --bg \"<무엇이 바뀌나>\" "
    "--see \"결과 리포트 => <주소>\"` 로 승인을 청한다.\n"
    + _BEFORE_LINE.replace("만들지 않는다", "등록하지 않는다") +
    "- 「승인한다」가 오면 merge-request 로 등록하고 아래대로 닫는다. 고칠 곳이 오면 고쳐 다시 청한다.\n"
    + _HUMAN_LINE +
    "- 합칠 브랜치가 없으면 승인 없이 닫는다.\n")

_PIN_LEDGER = """머리 글
<!-- 이정표:시작 -->
## 판 장부
크기: L
판수: 2

### 판 1/2 — 첫 판
크기: M

### 판 2/2 — 둘째 판
크기: M
<!-- 이정표:끝 -->
"""


def _fixed_row():
    """DB 에 없는 고정 행 — 발사문의 바이트를 재려면 시각·번호가 흔들리지 않아야 한다."""
    return {"id": 7, "title": "로그인 수정", "body": "본문", "kind": "normal", "tags": "ux", "due": "2026-12-31",
            "promised": None, "maint": 0, "support_url": "", "parent_id": None}


def _sha(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _pinned_outputs():
    ledger = pan_ledger.prompt_block(_PIN_LEDGER, 7)
    out = {f"body.{m}": _sha(issues.session_prompt(_fixed_row(), m)) for m in ("do", "design", "probe")}
    for name, kw in (("scope", {"scope": "- 안: x"}), ("next_pan", {"next_pan": 8}), ("fragment", {"fragment_of": 900}),
                     ("ledger", {"ledger": ledger}), ("design", {"mode": "design"}), ("probe", {"mode": "probe"})):
        out[f"tail.{name}"] = _sha(issues.followup_block(7, 70, False, **kw))
    return out


# 방향을 더하기 전 커밋(1fd0c01c6) 트리에서 같은 함수로 잰 값 — 처리·설계까지·조사만의 발사문은 글자 그대로다. 그 뒤 main 이
# 발사문 글을 바꾸면 그 트리에서 다시 잰다.
# #20836 이 꼬리 「사람 글 번호」 절에 `issue-said` 줄을 더해 `tail.scope`·`tail.next_pan`·`tail.ledger` 를 다시 쟀다 — 그 줄을 빼면 앞 값과 같다.
# #20883 이 같은 절에 답을 끝 글 첫 문단에 적으라는 줄을 더해 그 셋을 또 다시 쟀다 — 그 줄을 빼면 앞 값과 같다.
_PINNED = {
    "body.do": "966d5a5bfa10597c", "body.design": "69d9eb0af4879187", "body.probe": "f6ceb050792e59a7",
    "tail.scope": "2c965013e900cec6", "tail.next_pan": "7698b4aa7c783788", "tail.fragment": "c1fff20da6aa3af7",
    "tail.ledger": "5cf43b26e3ea8bfe", "tail.design": "573d948d4cbaf6dd", "tail.probe": "4652a32f17348570",
}


def test_do_design_probe_prompts_are_byte_identical_to_before():
    assert _pinned_outputs() == _PINNED


@pytest.mark.parametrize("mode", launchmode.GATED)
def test_gated_body_is_the_do_body(monkeypatch, mode):
    """본문은 `do` 와 같다 — 화면 조각·받는 사람 점검·PC 절까지."""
    monkeypatch.setattr(issues, "_pc_kinds_for", lambda row: {"x": {}})
    monkeypatch.setattr(issues.pcs, "prompt_section", lambda *a: "PC 절\n")
    monkeypatch.setattr(issues, "_req_check_instr", lambda row: "점검 지시\n")
    body = issues.session_prompt(_fixed_row(), mode)
    assert body == issues.session_prompt(_fixed_row(), "do")
    for part in (issues.UX_AGENT_INSTR, "점검 지시\n", "PC 절\n"):
        assert part in body, part


@pytest.mark.parametrize("mode, gate", [("approve", _APPROVE_BEFORE), ("review", _REVIEW_BEFORE)], ids=["approve", "review"])
def test_gated_tail_is_the_do_tail_with_the_stop_section_first(mode, gate):
    """멈춤 절 밖은 `do` 꼬리 그대로다 — 산 세션이 승인을 받고 이 발사문만으로 만들고 닫는다."""
    ledger = pan_ledger.prompt_block(_PIN_LEDGER, 7)
    for kw in ({}, {"scope": "- 안: x"}, {"next_pan": 8}, {"fragment_of": 900}, {"ledger": ledger}, {"spawned": True}):
        do = issues.followup_block(7, 70, False, **kw)
        tail = issues.followup_block(7, 70, False, mode=mode, **kw)
        assert tail == "\n\n" + gate + "\n" + do[2:], kw
        assert tail.count(_GATE_HEAD) == 1, kw


@pytest.mark.parametrize("kw", [{}, {"mode": "design"}, {"mode": "probe"}, {"mode": "secretary"},
                                {"mode": issues.TEMP_SECRETARY_MODE}, {"mode": issues.CHAT_MODE},
                                {"mode": "approve", "perm_mode": "plan"}, {"mode": "review", "perm_mode": "plan"}])
def test_no_stop_section_outside_gated_directions(kw):
    assert _GATE_HEAD not in issues.followup_block(7, 70, False, **kw)


def test_stop_section_is_empty_outside_gated(conn):
    for mode in ("do", "design", "probe", "", "secretary"):
        assert launchmode.stop_section(conn, 7, mode) == "", mode


def _decide(conn, iid, seq):
    did = conn.execute("INSERT INTO issue_decision(issue_id, seq, title, created) VALUES(?,?,'승인','t')",
                       (iid, seq)).lastrowid
    conn.commit()
    return did


def _approve(conn, iid, kind, did, *, branch="", repo="edge", at="2026-12-22T10:00:00"):
    conn.execute("INSERT INTO launch_ok(issue_id, kind, repo, branch, did, tip, at) VALUES(?,?,?,?,?,'',?)",
                 (iid, kind, repo, branch, did, at))
    conn.commit()


def _merge_row(conn, iid, branch, state, updated, repo="edge"):
    conn.execute("INSERT INTO merge_request(issue_id, repo, branch, state, created, updated) VALUES(?,?,?,?,?,?)",
                 (iid, repo, branch, state, updated, updated))
    conn.commit()


def _tail(iid, mode):
    return issues.followup_block(iid, 70, False, mode=mode)


def test_approved_design_stops_asking_and_cites_the_decision(conn):
    iid = tracker.create(conn, "승인", size="M")
    assert launchmode.design_ok(conn, iid) is None
    _approve(conn, iid, "merge", _decide(conn, iid, 1), branch="b")      # 머지 승인은 설계 승인이 아니다
    assert "--approve design" in _tail(iid, "approve")
    _approve(conn, iid, "design", _decide(conn, iid, 2))
    tail = _tail(iid, "approve")
    assert "--approve" not in tail
    assert tail.startswith("\n\n## 멈추는 자리 (방향 「설계 확인」 — 아래 끝내는 법보다 먼저)\n"
                           f"- 설계는 결정 {iid}.2 로 승인됐다. 다시 묻지 말고 이어서 만들어라.\n\n## ")


def test_approved_merge_lists_open_branches(conn):
    iid = tracker.create(conn, "머지", size="M")
    _approve(conn, iid, "design", _decide(conn, iid, 1))                 # 설계 승인은 머지 승인이 아니다
    assert "--approve merge" in _tail(iid, "review")
    _approve(conn, iid, "merge", _decide(conn, iid, 2), branch="i7-a")
    _approve(conn, iid, "merge", _decide(conn, iid, 3), branch="i7-b")
    _approve(conn, iid, "merge", _decide(conn, iid, 4), branch="i7-a")    # 다시 받은 승인 — 브랜치마다 한 줄
    tail = _tail(iid, "review")
    assert "--approve" not in tail
    lines = [f"- 브랜치 {b} 의 머지는 결정 {iid}.{k} 로 승인됐다. 다시 묻지 말고 merge-request 로 등록하고 아래대로 닫는다.\n"
             for b, k in (("i7-a", 4), ("i7-b", 3))]
    assert tail.startswith("\n\n## 멈추는 자리 (방향 「머지 전 확인」 — 아래 끝내는 법보다 먼저)\n" + "".join(lines)
                           + "- 다른 브랜치는 새로 승인을 청한다.\n\n## ")


def test_merge_approval_stays_open_until_that_branch_lands(conn):
    """실패·착지 전 행, 다른 브랜치·저장소·이슈의 착지, 승인 전의 착지는 승인을 닫지 않는다."""
    iid = tracker.create(conn, "착지", size="M")
    other = tracker.create(conn, "남", size="M")
    _merge_row(conn, iid, "br", "merged", "2026-12-22T09:00:00")          # 같은 이름의 지난 착지
    _approve(conn, iid, "merge", _decide(conn, iid, 1), branch="br")
    _merge_row(conn, iid, "br", "failed", "2026-12-22T11:00:00")          # 수리 세션이 같은 브랜치를 다시 올린다
    _merge_row(conn, iid, "other", "merged", "2026-12-22T11:00:00")
    _merge_row(conn, iid, "br", "merged", "2026-12-22T11:00:00", repo="watchdog")
    _merge_row(conn, other, "br", "merged", "2026-12-22T11:00:00")
    assert [r["branch"] for r in launchmode.open_merge_ok(conn, iid)] == ["br"]
    _merge_row(conn, iid, "br", "merged", "2026-12-22T12:00:00")
    assert launchmode.open_merge_ok(conn, iid) == []
    assert "--approve merge" in _tail(iid, "review")


@pytest.mark.parametrize("mode, cmd", [("approve", "--approve design"), ("review", "--approve merge")])
def test_unreadable_db_asks_for_approval(monkeypatch, mode, cmd):
    def boom(*a, **kw):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues.tracker, "connect", boom)
    assert cmd in _tail(7, mode)
