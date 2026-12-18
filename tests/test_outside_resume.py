"""관제소 밖에서 연 터미널 세션을 이어 띄우는 길(#20544 판 2 과제 1)."""
import json
import re

import transcript

SID = "5b3b7d3e-1574-4558-b56f-e851c81f5ece"


def _slug(cwd):
    return re.sub(r"[^A-Za-z0-9]", "-", cwd)


def _write(tmp_path, monkeypatch, cwds, slug, extra=""):
    d = tmp_path / "projects" / slug
    d.mkdir(parents=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    rows = [{"type": "mode", "sessionId": SID}] + [
        {"type": "user", "cwd": c, "message": {"role": "user", "content": "hi"}} for c in cwds]
    (d / f"{SID}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n" + extra)


def test_home_cwd_picks_the_cwd_that_names_the_project_folder(tmp_path, monkeypatch):
    """세션 중간 `cd` 한 폴더가 먼저 와도 프로젝트 폴더 이름과 맞는 값이 시작 폴더다."""
    _write(tmp_path, monkeypatch, ["/srv/u/sub", "/srv/u/git/repo", "/srv/u/other"], _slug("/srv/u/git/repo"))
    assert transcript.home_cwd(SID) == "/srv/u/git/repo"


def test_home_cwd_falls_back_to_the_first_cwd(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, ["/srv/u/a", "/srv/u/b"], "-no-match")
    assert transcript.home_cwd(SID) == "/srv/u/a"


def test_home_cwd_is_empty_without_a_record_or_a_cwd(tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, [], "-x")
    assert transcript.home_cwd(SID) == ""
    assert transcript.home_cwd("22222222-2222-4333-8444-555555555555") == ""


def test_home_cwd_reads_only_the_head_and_skips_a_cut_line(tmp_path, monkeypatch):
    """64KB 뒤의 cwd 는 보지 않고, 잘린 끝 줄은 건너뛴다."""
    pad = [{"type": "assistant", "message": {"content": "x" * 1000}} for _ in range(80)]
    d = tmp_path / "projects" / _slug("/late")
    d.mkdir(parents=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    text = "\n".join(json.dumps(r) for r in pad) + "\n" + json.dumps({"type": "user", "cwd": "/late"}) + "\n"
    (d / f"{SID}.jsonl").write_text(text)
    assert transcript.home_cwd(SID) == ""


# ---- build_argv: resume 과 extra_env 를 함께 ----------------------------------

import base64  # noqa: E402
import os  # noqa: E402
import stat  # noqa: E402
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402

import claude_run  # noqa: E402
import dispatch  # noqa: E402
import sessionchat  # noqa: E402
from helpers import _REAL_RESUME_CLAUDE  # noqa: E402

WRAPPER = Path(__file__).resolve().parent.parent / "bin" / "subexec-claude-run"
CWD = "/srv/u/proj"
ID8 = SID[:8]


def test_build_argv_resume_carries_env_in_the_tenth_slot_and_keeps_the_ninth():
    argv, _ = claude_run.build_argv("hi", 1, cwd=CWD, resume=SID, extra_env={"A": "b"})
    assert argv[-2] == SID
    assert base64.b64decode(argv[-1]).decode() == '{"A":"b"}'
    argv, _ = claude_run.build_argv("hi", 1, cwd=CWD, resume=SID, extra_env={})
    assert base64.b64decode(argv[-1]).decode() == "{}" and argv[-2] == SID


def test_build_argv_resume_without_env_keeps_the_old_shape():
    argv, _ = claude_run.build_argv("hi", 1, cwd=CWD, resume=SID)
    assert argv[-1] == SID


# ---- 래퍼: resume + b64env -------------------------------------------------------

def _b64(s):
    return base64.b64encode(s.encode()).decode()


def _wrap(home, resume, envjson=None):
    stub = home / "claude-stub"
    stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$HOME/stub-args\"\n")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, HOME=str(home), SUBEXEC_CLAUDE=str(stub))
    argv = [str(WRAPPER), "t-out", _b64("안녕"), str(home), "opus", "bg", "-", "max", "skip", resume]
    if envjson is not None:
        argv.append(_b64(envjson))
    p = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)
    assert p.returncode == 0, p.stderr
    return (home / "stub-args").read_text().splitlines()


def test_wrapper_resume_with_env_adds_only_settings(tmp_path):
    args = _wrap(tmp_path, SID, '{"WATCHDOG_HOME":"/w"}')
    assert args[:3] == ["--bg", "--resume", SID] and args[3] == "--settings" and args[-1] == "안녕"
    assert len(args) == 6
    settings = json.loads(args[4])
    assert settings["crossSessionInbound"] == "accept"
    assert settings["permissions"] == {"deny": ["AskUserQuestion"]}
    assert settings["env"] == {"WATCHDOG_HOME": "/w"}


def test_wrapper_resume_with_empty_env_has_settings_but_no_env_field(tmp_path):
    args = _wrap(tmp_path, SID, "{}")
    settings = json.loads(args[args.index("--settings") + 1])
    assert "env" not in settings and settings["crossSessionInbound"] == "accept"


def test_wrapper_resume_without_env_is_unchanged(tmp_path):
    """양 상태 — 열 번째 자리가 없으면 `--bg --resume <uuid> <글>` 뿐이다(저장된 옵션이 있는 세션)."""
    assert _wrap(tmp_path, SID) == ["--bg", "--resume", SID, "안녕"]


def test_wrapper_bg_with_empty_env_has_no_env_field(tmp_path):
    args = _wrap(tmp_path, "-", "{}")
    settings = json.loads(args[args.index("--settings") + 1])
    assert "env" not in settings


# ---- dispatch._resume_now ----------------------------------------------------------

def _transcript(tmp_path, monkeypatch, have=True):
    d = tmp_path / "projects" / _slug(CWD)
    d.mkdir(parents=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    if have:
        (d / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "cwd": CWD}) + "\n")


def _run_resume(monkeypatch, stdout, rc=0):
    seen = {}

    def fake_run(argv, **kw):
        seen["argv"] = argv

        class R:
            returncode = rc
            stderr = ""
        R.stdout = stdout
        return R()
    monkeypatch.setattr(dispatch.subprocess, "run", fake_run)
    monkeypatch.setattr(dispatch, "resume_claude", _REAL_RESUME_CLAUDE)
    rec = []
    monkeypatch.setattr(dispatch, "_record_bg_id", lambda bg, via: rec.append((bg, via)))
    ok, out = dispatch.resume_claude(SID, "hi", CWD)
    return ok, out, seen["argv"], rec


def test_resume_now_accepts_backgrounded_with_the_same_id8(tmp_path, monkeypatch):
    """끝난 터미널 세션 — 「woke session」 없이 같은 번호의 `backgrounded` 만 난다(F6). 원장에 그 번호가 남는다."""
    ok, _out, _argv, rec = _run_resume(monkeypatch, f"backgrounded · {ID8} · 터미널 세션 · claude agents")
    assert ok and rec == [(ID8, "resume")]


def test_resume_now_rejects_backgrounded_with_another_id8_as_a_stray(tmp_path, monkeypatch):
    ok, msg, _argv, rec = _run_resume(monkeypatch, "backgrounded · deadbeef · 사본")
    assert not ok and "deadbeef" in msg
    assert rec == [("deadbeef", "resume-stray")]


def test_resume_now_woke_line_still_wins(tmp_path, monkeypatch):
    ok, _out, _argv, rec = _run_resume(monkeypatch, f"woke session {ID8} with its saved options (…)")
    assert ok and rec == [(ID8, "resume")]


def test_resume_now_first_resume_of_a_transcript_only_session_carries_settings(tmp_path, monkeypatch):
    """기록은 있고 잡 폴더는 없다 → 열 번째 자리(`{}`, 기본 벌)가 붙는다."""
    _transcript(tmp_path, monkeypatch)
    _ok, _out, argv, _rec = _run_resume(monkeypatch, f"backgrounded · {ID8} · x")
    assert argv[-2] == SID and base64.b64decode(argv[-1]).decode() == "{}"


def test_resume_now_named_instance_env_is_carried(tmp_path, monkeypatch):
    _transcript(tmp_path, monkeypatch)
    monkeypatch.setattr(dispatch, "instance_env", lambda: {"WATCHDOG_HOME": "/w"})
    _ok, _out, argv, _rec = _run_resume(monkeypatch, f"backgrounded · {ID8} · x")
    assert json.loads(base64.b64decode(argv[-1])) == {"WATCHDOG_HOME": "/w"}


def test_resume_now_no_tenth_slot_when_the_job_folder_exists(tmp_path, monkeypatch):
    _transcript(tmp_path, monkeypatch)
    (tmp_path / "jobs" / ID8).mkdir(parents=True)
    _ok, _out, argv, _rec = _run_resume(monkeypatch, f"woke session {ID8} with its saved options (…)")
    assert argv[-1] == SID


def test_resume_now_no_tenth_slot_when_the_job_folder_is_only_in_the_archive(tmp_path, monkeypatch):
    """보관 자리에 있던 세션은 되돌린 뒤 `jobs/` 에 있으니 저장된 옵션이 있는 쪽이다 — 되돌리기 뒤에 잰다."""
    _transcript(tmp_path, monkeypatch)
    (tmp_path / "jobs-archive" / ID8).mkdir(parents=True)
    _ok, _out, argv, _rec = _run_resume(monkeypatch, f"woke session {ID8} with its saved options (…)")
    assert argv[-1] == SID
    assert (tmp_path / "jobs" / ID8).is_dir()


def test_resume_now_no_tenth_slot_without_a_transcript(tmp_path, monkeypatch):
    _transcript(tmp_path, monkeypatch, have=False)
    _ok, _out, argv, _rec = _run_resume(monkeypatch, f"woke session {ID8} with its saved options (…)")
    assert argv[-1] == SID


# ---- sessionchat._resolve: 행 있음 / 기록만 / 둘 다 없음 ---------------------------

def _resolve(rows, lookup=lambda s: None):
    return sessionchat._resolve(SID, lookup, os.path.exists, lambda: (rows, ""))


def test_resolve_prefers_the_agents_row(tmp_path, monkeypatch):
    _transcript(tmp_path, monkeypatch)
    assert _resolve([{"sid": SID, "cwd": str(tmp_path)}]) == ("resume", str(tmp_path))


def test_resolve_falls_back_to_the_transcript_home_cwd(tmp_path, monkeypatch):
    """끝난 터미널 세션 — `agents --all` 에 없고 기록만 있다. 폴더가 실제로 있어야 한다(두 길이 같은 검사를 탄다)."""
    real = tmp_path / "proj"
    real.mkdir()
    d = tmp_path / "projects" / _slug(str(real))
    d.mkdir(parents=True)
    monkeypatch.setenv("WATCHDOG_CLAUDE_PROJECTS", str(tmp_path / "projects"))
    (d / f"{SID}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(real)}) + "\n")
    assert _resolve([]) == ("resume", str(real))


def test_resolve_transcript_cwd_goes_through_the_same_checks(tmp_path, monkeypatch):
    _transcript(tmp_path, monkeypatch)                     # cwd=/srv/u/proj — 이 PC 에 없다
    mode, (code, obj) = _resolve([])
    assert mode is None and code == 409 and "작업 폴더가 없다" in obj["error"]


def test_resolve_refuses_a_terminal_that_has_no_socket_yet(tmp_path, monkeypatch):
    """막 뜬 터미널은 소켓을 아직 안 적었다 — 끝난 것으로 보고 이어 띄우면 그 폴더에서 사본이 돈다."""
    monkeypatch.setattr(sessionchat.transcript, "home_cwd", lambda sid: str(tmp_path))
    live = [{"sid": SID, "bg": SID[:8], "kind": "interactive"}]
    monkeypatch.setattr(sessionchat.sessguard, "registry_rows", lambda: live)
    mode, (code, obj) = _resolve([])
    assert mode is None and code == 409 and "터미널에 켜져 있는데" in obj["error"]
    live.clear()
    assert _resolve([]) == ("resume", str(tmp_path))

    def broken():
        raise sessionchat.sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessionchat.sessguard, "registry_rows", broken)
    assert _resolve([])[0] is None


def test_resolve_neither_row_nor_transcript_is_the_old_409(tmp_path, monkeypatch):
    _transcript(tmp_path, monkeypatch, have=False)
    mode, (code, obj) = _resolve([])
    assert mode is None and code == 409 and "못 찾았다" in obj["error"]
