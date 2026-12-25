"""팀 콘솔 P1(이슈 #1153) Task 6 — 두 번 채우는 자리표시.

콘솔이 짓는 발사문·대화 글은 기계 자리표시 `{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 를 남기고, 실행기(개인 모드는
`dispatch` 처리기)가 내보내기 직전 `prompt_pieces.fill_machine` 으로 채운다. 사람이 적은 글 속 `{wd_…}` 는
`prompt_pieces.protect` 가 겹중괄호로 감싸 채우기를 지나도 글자 그대로 남는다.

경로 값은 `config.CLI_BIN` 을 그대로 견준다 — 위치 글자를 적으면 리터럴 그물이 센다."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import batch  # noqa: E402
import config  # noqa: E402
import coord  # noqa: E402
import dispatch  # noqa: E402
import issues  # noqa: E402
import peersock  # noqa: E402
import prompt_pieces  # noqa: E402
import sessionchat  # noqa: E402
import tracker  # noqa: E402
from helpers import _REAL_RESUME_CLAUDE, _REAL_RUN_CLAUDE  # noqa: E402

VALS = {"wd_bin": "/B", "wd_dir": "/D", "wd_ctx": "ctx"}


@pytest.fixture
def real_public(monkeypatch):
    """루트 conftest 가 막은 공개 함수를 되돌리고, 실 subprocess 는 기록만 하고 막는다."""
    monkeypatch.setattr(dispatch, "run_claude", _REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    calls = []

    def _blocked(*a, **kw):
        calls.append(a)
        raise AssertionError("실 subprocess.run 이 불렸다")
    monkeypatch.setattr(dispatch.subprocess, "run", _blocked)
    return calls


def _rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM work ORDER BY id")]


def _fake_post(monkeypatch):
    got = []
    monkeypatch.setattr(peersock, "post", lambda sock, text: got.append(text))
    return got


# ── 조각 함수 ─────────────────────────────────────────────────────────────

def test_fill_keeps_machine_placeholders():
    assert prompt_pieces.fill("x {wd_bin}") == "x {wd_bin}"
    assert prompt_pieces.fill("{wd_dir}/a {wd_ctx}") == "{wd_dir}/a {wd_ctx}"


def test_fill_still_replaces_notify_marks():
    out = prompt_pieces.fill("a {notify_cmd|alert|끝} b")
    assert out == f'a {prompt_pieces.notify_cmd("끝", alert=True)} b'


def test_fill_machine_values_and_escape():
    assert prompt_pieces.MACHINE == ("wd_bin", "wd_dir", "wd_ctx", "wd_home", "wd_curl")
    got = prompt_pieces.fill_machine("a {wd_bin}/x {{wd_bin}} {wd_ctx}", VALS)
    assert got == "a /B/x {wd_bin} ctx"


def test_fill_machine_defaults_to_paths():
    assert prompt_pieces.fill_machine("{wd_bin}|{wd_dir}|{wd_ctx}|{wd_home}|{wd_curl}") == "|".join(
        prompt_pieces.paths()[k] for k in prompt_pieces.MACHINE)


def test_fill_machine_refuses_unknown():
    with pytest.raises(ValueError, match="채우지 않은 자리표시: .*wd_foo"):
        prompt_pieces.fill_machine("a {wd_foo} b", VALS)


@pytest.mark.parametrize("s", [
    "{wd_bin}", "{wd_dir}/x {wd_ctx}", "{wd_foo}", "{{wd_bin}}", "{wd_bin}}", "{{wd_bin}",
    "{{{wd_x}}}", "{{wd_a}{wd_b}}", "그냥 글 {x} {{y}}", "", "{wd_}",
])
def test_protect_round_trips(s):
    """사람 글은 `protect` → `fill_machine` 을 지나도 바이트 그대로다(겹중괄호를 적은 글 포함)."""
    assert prompt_pieces.fill_machine(prompt_pieces.protect(s), VALS) == s


def test_default_notify_uses_placeholder():
    assert prompt_pieces._default_notify("m").startswith("{wd_bin}/notify ")
    assert prompt_pieces.fill_machine(prompt_pieces._default_notify("m")).startswith(
        f"{config.CLI_BIN}/notify ")


# ── 사람 글을 끼우는 자리 ─────────────────────────────────────────────────

def test_user_text_placeholder_survives(conn):
    iid = tracker.create(conn, "제목 {wd_bin} 끝", body="본문 {wd_dir}/x 와 {wd_foo}", size="M")
    tracker.add_log(conn, iid, "결정 {wd_ctx} 로그")
    conn.commit()
    row = dict(tracker.get(conn, iid))
    built = issues.session_prompt(row) + issues.followup_block(iid, 70, False)
    assert "{wd_bin}/issue-close" in built                  # 콘솔 쪽은 남긴다
    out = prompt_pieces.fill_machine(built)
    assert "「제목 {wd_bin} 끝」" in out
    assert "본문 {wd_dir}/x 와 {wd_foo}" in out
    assert "결정 {wd_ctx} 로그" in out
    assert f"{config.CLI_BIN}/issue-close {iid}" in out
    assert f"{config.CLI_BIN}/issue-followup {iid}" in out


def test_followup_scope_is_protected():
    out = prompt_pieces.fill_machine(issues.followup_block(7, 70, False, scope="합격선 {wd_bin} 밖", scope_above=False))   # 전문이 꼬리에 실리는 갈래(이슈 #1674)
    assert "합격선 {wd_bin} 밖" in out
    assert f"{config.CLI_BIN}/issue-followup 7" in out


def test_chat_body_protects_user_text():
    body = sessionchat.chat_body(1, "m", "{wd_bin} 를 봐", [])
    assert "{wd_bin} 를 봐" in prompt_pieces.fill_machine(body)


def test_call_message_protects_text_and_title():
    out = prompt_pieces.fill_machine(coord.call_message(1, "{wd_dir} 제목", "w", "{wd_bin} 본문"))
    assert "{wd_dir} 제목" in out and "{wd_bin} 본문" in out
    # 사람 말이 없는 호출만 안내 줄(CLI 경로)을 싣는다 — 제목은 그대로, 경로는 채워진다.
    plain = coord.call_message(1, "{wd_dir} 제목", "w")
    assert "{wd_bin}/issue-decisions" in plain
    out = prompt_pieces.fill_machine(plain)
    assert "{wd_dir} 제목" in out
    assert f"{config.CLI_BIN}/issue-decisions 1`" in out


def test_coord_ledger_and_events_are_protected(conn):
    tracker.create(conn, "조정 {wd_ctx}", body="본문", size="L", tags=tracker.COORD_TAG)
    conn.commit()
    ev = {"created": "2026-10-16T09:00:00", "coord_issue": 1, "frag_issue": 2, "kind": "found",
          "text": "발견 {wd_bin}"}
    out = prompt_pieces.fill_machine(coord.build_prompt(conn, 1, pending=[ev]))
    assert "조정 {wd_ctx}" in out and "발견 {wd_bin}" in out
    assert "발견 {wd_bin}" in prompt_pieces.fill_machine(coord.event_message([ev]))


# ── 처리기가 채운다 ───────────────────────────────────────────────────────

def test_launch_handler_fills_before_launch(conn, real_public, monkeypatch):
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw) or ("n", 0, "ok"))
    assert dispatch.run_claude("x {wd_bin}/y {{wd_bin}}", 3) == ("n", 0, "ok")
    assert seen[0]["prompt"] == f"x {config.CLI_BIN}/y {{wd_bin}}"
    [r] = _rows(conn)
    assert json.loads(r["payload"])["prompt"] == "x {wd_bin}/y {{wd_bin}}"   # 콘솔이 보낸 글


def test_resume_handler_fills(conn, real_public, monkeypatch):
    seen = []
    monkeypatch.setattr(dispatch, "_resume_now", lambda sid, prompt, cwd: seen.append(prompt)
                        or (True, "woke", sid[:8], ""))
    assert dispatch.resume_claude("s" * 36, "{wd_bin}/x", "/srv/x") == (True, "woke")
    assert seen == [f"{config.CLI_BIN}/x"]


def test_chat_text_is_filled(conn, monkeypatch):
    got = _fake_post(monkeypatch)
    dispatch.post_chat("/s", coord.call_message(1, "t", "w"))
    iid = tracker.create(conn, "결정 이슈", body="b", size="S")
    conn.commit()
    dispatch.post_chat("/s", batch._decision_answer_text(conn, iid))
    assert len(got) == 2
    assert f"{config.CLI_BIN}/issue-decisions 1`" in got[0]
    assert f"{config.CLI_BIN}/issue-decisions {iid}" in got[1]
    for text in got:
        assert "{wd_" not in text


def test_chat_refused_on_leftover(conn, monkeypatch):
    got = _fake_post(monkeypatch)
    with pytest.raises(peersock.PeerError, match=r"^refused: 채우지 않은 자리표시"):
        dispatch.post_chat("/s", "{wd_foo}")
    assert got == []
    [r] = _rows(conn)
    assert (r["kind"], r["state"]) == ("chat", "refused")


def test_refused_launch_returns_failure(conn, real_public):
    name, rc, out = dispatch.run_claude("{wd_foo} 프롬프트", 3)
    assert rc == 2 and out.startswith("refused:"), out
    assert name
    assert real_public == []
    [r] = _rows(conn)
    assert (r["kind"], r["state"]) == ("launch", "refused")


def test_refused_resume_returns_failure(conn, real_public):
    ok, out = dispatch.resume_claude("s" * 36, "{wd_foo}", "/srv/x")
    assert ok is False and out.startswith("refused:"), out
    assert real_public == []
    [r] = _rows(conn)
    assert (r["kind"], r["state"]) == ("resume", "refused")


# ── 미리보기 ──────────────────────────────────────────────────────────────

def test_launch_textarea_shows_filled_prompt(conn):
    iid = tracker.create(conn, "미리보기 {wd_bin}", body="b", size="S")
    conn.commit()
    html = issues._launch_textarea(dict(tracker.get(conn, iid)))
    assert "미리보기 {wd_bin}" in html
    assert f"{config.CLI_BIN}/issue-close" in html
    assert "{wd_bin}/issue-close" not in html
