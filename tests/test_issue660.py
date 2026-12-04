"""이슈 #660 — 발사 시점 처리 방향 3단(처리·설계까지·조사만).

종전엔 방향을 고르는 자리가 없어 프롬프트가 늘 "처리하고 issue-close 로
닫아라" 였다. `perm_mode=plan` 은 꼬리만 설계로 바꿔, 머리말·본문 지침과
꼬리가 어긋난 채 한 프롬프트에 실렸다.
"""
import issues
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
                        perm_mode=None, issue_id=None):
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
    assert '<select name="mode">' in html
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
