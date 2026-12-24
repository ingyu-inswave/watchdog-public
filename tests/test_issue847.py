"""이슈 #847 — 수동 발사 폼에서 손대지 않은 프롬프트 칸이 「편집한 글」로 읽혀
고른 방향(설계까지·조사만)의 전문 대신 「처리」 전문이 가던 결함.

두 길이 같은 비교식(제출값 == 다시 그린 전문)을 깼다.
- 브라우저는 textarea 개행을 CRLF 로 보낸다(전문은 LF).
- 전문에 이슈 로그 최근 10줄이 실려, 화면을 연 뒤 로그가 한 줄만 늘어도 다시
  그린 전문이 달라진다.
"""
import issues
import prompt_pieces
import tracker


def _row():
    conn = tracker.connect()
    iid = tracker.create(conn, "로그인 수정", body="첫 줄\n둘째 줄", size="M")
    tracker.add_log(conn, iid, "처리 방향 메모")
    row = tracker.get(conn, iid)
    conn.close()
    return row


def _fake_run(captured):
    def fake_run_claude(prompt, seq, cwd="~", model=None, once=False,
                        display="", effort=None, skip_perms=False,
                        perm_mode=None, issue_id=None, ctx_max=None):
        captured.update(prompt=prompt)
        return (f"subexec-{seq}-x", 0, f"backgrounded · 0a1b2c3{len(seq)} · x")
    return fake_run_claude


def _card_fields(row):
    """폼이 그린 대로 — textarea 초기값과 기준 지문 hidden 칸. 폼은 머리 줄 아래 접이에 있다(이슈 #1487)."""
    conn = tracker.connect()
    html = issues.launch_fold("tok", row, issues.manual_launch_opts(conn, row["id"], row))
    conn.close()
    marker = 'name="prompt_base" value="'
    assert marker in html
    digest = html.split(marker, 1)[1].split('"', 1)[0]
    # 칸은 세션이 받을 글(실행기가 채운 꼴)을 보인다(이슈 #1153)
    return prompt_pieces.fill_machine(issues.session_prompt(row)), digest


def _launch(monkeypatch, iid, form):
    captured = {}
    monkeypatch.setattr(issues.dispatch, "run_claude", _fake_run(captured))
    issues.handle_session_launch(iid, dict(form, token=["t"], pf_force=["1"]))
    return captured["prompt"]


def test_crlf_untouched_prompt_takes_chosen_direction(monkeypatch):
    """브라우저 CRLF 제출 — 손대지 않은 칸에 「설계까지」를 고르면 설계 전문이 간다."""
    row = _row()
    text, digest = _card_fields(row)
    sent = _launch(monkeypatch, row["id"], {
        "prompt": [text.replace("\n", "\r\n")], "prompt_base": [digest],
        "mode": ["design"]})
    assert sent.startswith(issues.session_prompt(row, "design"))
    assert "bin/issue-close" not in sent


def test_crlf_untouched_without_digest_still_matches(monkeypatch):
    """지문 칸이 없는 옛 탭(배포 전에 열린 화면)도 CRLF 만으로는 어긋나지 않는다."""
    row = _row()
    sent = _launch(monkeypatch, row["id"], {
        "prompt": [prompt_pieces.fill_machine(issues.session_prompt(row)).replace("\n", "\r\n")],
        "mode": ["probe"]})
    assert sent.startswith(issues.session_prompt(row, "probe"))
    assert "bin/issue-close" not in sent


def test_log_grown_after_render_still_untouched(monkeypatch):
    """화면을 연 뒤 로그가 늘어도 손대지 않은 칸은 손대지 않은 것이다 — 방향
    전문은 발사 시점 로그로 다시 그린다."""
    row = _row()
    text, digest = _card_fields(row)
    conn = tracker.connect()
    tracker.add_log(conn, row["id"], "화면을 연 뒤 붙은 줄")
    conn.close()
    fresh = tracker.get(tracker.connect(), row["id"])
    sent = _launch(monkeypatch, row["id"], {
        "prompt": [text.replace("\n", "\r\n")], "prompt_base": [digest],
        "mode": ["design"]})
    assert sent.startswith(issues.session_prompt(fresh, "design"))
    assert "화면을 연 뒤 붙은 줄" in sent
    assert "bin/issue-close" not in sent


def test_edited_prompt_still_wins(monkeypatch):
    """한 글자라도 고친 칸은 편집본이 이긴다 — 지문이 와도 마찬가지다."""
    row = _row()
    text, digest = _card_fields(row)
    edited = text.replace("첫 줄", "첫 줄 고침").replace("\n", "\r\n")
    sent = _launch(monkeypatch, row["id"], {
        "prompt": [edited], "prompt_base": [digest], "mode": ["design"]})
    assert sent.startswith(text.replace("첫 줄", "첫 줄 고침"))
    assert "\r" not in sent


def test_forged_digest_does_not_swap_edited_text(monkeypatch):
    """지문은 제출된 글에서 다시 계산해 견준다 — 맞지 않는 지문은 무시된다."""
    row = _row()
    sent = _launch(monkeypatch, row["id"], {
        "prompt": ["내가 쓴 글"], "prompt_base": ["0" * 64], "mode": ["design"]})
    assert sent.startswith("내가 쓴 글")


def test_preflight_resubmit_carries_digest():
    """여기 없으면 프리플라이트 「그래도 띄우기」가 지문을 떨어뜨려 로그 드리프트가 되살아난다."""
    assert "prompt_base" in issues._LAUNCH_FORM_KEYS


def test_non_ascii_digest_is_just_ignored(monkeypatch):
    """지문 칸에 엉뚱한 글자가 와도 발사가 깨지지 않는다(편집본으로 간다)."""
    row = _row()
    sent = _launch(monkeypatch, row["id"], {
        "prompt": ["내가 쓴 글"], "prompt_base": ["가나다"], "mode": ["design"]})
    assert sent.startswith("내가 쓴 글")
