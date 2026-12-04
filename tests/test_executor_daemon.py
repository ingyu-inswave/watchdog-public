"""팀 콘솔 P4(이슈 #1159) Task 8 — 실행기 데몬: 끌어오기, 장부, 발사 몫, 거절 규칙.

데몬은 콘솔에 묻기만 한다(하위 설계 2 의 3절). 이 파일은 가짜 콘솔 클라이언트로 데몬 고리를 재고, 처리기는
실 ssh·세션 발사를 타지 않게 `dispatch._launch_now`·`dispatch.subprocess.run` 을 가짜로 막는다. 장부·세션
토큰 디렉터리·마지막 맥박 파일은 모두 임시 자리다(라이브 `~/.watchdog` 을 건드리지 않는다)."""
import base64
import json
import os
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import claude_run  # noqa: E402
import config  # noqa: E402
import dispatch  # noqa: E402
import executor  # noqa: E402
import repos  # noqa: E402
import tracker  # noqa: E402

SID = "0f0e0d0c-1111-4222-8333-944455556666"
WRAPPER = Path(__file__).resolve().parents[1] / "bin" / "subexec-claude-run"


@pytest.fixture(autouse=True)
def _paths(tmp_path, monkeypatch):
    """장부·토큰·마지막 맥박을 임시 자리로, 기계 값은 개인 모드 기본(없음)에서 시작한다."""
    monkeypatch.setattr(executor, "JOURNAL", str(tmp_path / "ex" / "journal.jsonl"))
    monkeypatch.setattr(executor, "LAST_BEAT", str(tmp_path / "ex" / "last-beat"))
    monkeypatch.setattr(config, "SESSION_TOKEN_DIR", str(tmp_path / "ex" / "session-tokens"))
    monkeypatch.setattr(dispatch, "_MACHINE_VALS", None)
    monkeypatch.setattr(executor, "docker_ok", lambda timeout=5: False)   # 진짜 `docker info` 를 부르지 않는다(Task 13)


class FakeClient:
    """가짜 콘솔. 보고·맥박·hello·bye 를 모은다. `poll` 은 줄 일 목록을 차례로 내고, 다 내면 `stop` 신호를 기다린다."""

    def __init__(self, polls=(), beat_reply=None):
        self.reports, self.beats, self.hellos, self.byes = [], [], [], 0
        self.polls = list(polls)
        self.frees = []
        self.beat_reply = beat_reply or {"ok": True, "cancel": []}
        self.idle = threading.Event()

    def hello(self, body):
        self.hellos.append(body)
        return {"ok": True, "executor": "ex-a", "proto": 1}

    def report(self, wid, state, result, lease_sec=None):
        self.reports.append((wid, state, result, lease_sec))
        return {"ok": True, "state": state}

    def beat(self, body):
        self.beats.append(json.loads(json.dumps(body)))
        return self.beat_reply

    def poll(self, free, gate_free=0):
        self.frees.append(free)
        if self.polls:
            step = self.polls.pop(0)
            if isinstance(step, BaseException):
                raise step
            return step
        self.idle.wait(0.05)
        return []

    def bye(self):
        self.byes += 1
        return {"ok": True}


def _conf(tmp_path, **kw):
    c = {"console": "https://h.example/watchdog", "token": "wde_x", "ca": "", "max_sessions": 2,
         "allow_skip_perms": False, "wd_bin": "", "wd_dir": "", "ctx_cmd": "", "plugins": "",
         "repos": {}}
    c.update(kw)
    return c


def _git(*args, cwd=None):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    """등록 저장소 하나와 그 워크트리 하나, 등록 밖 저장소 하나."""
    r = tmp_path / "repo"
    _git("init", "-q", str(r))
    _git("commit", "-q", "--allow-empty", "-m", "x", cwd=r)
    wt = tmp_path / "wt"
    _git("worktree", "add", "-q", "-b", "wt", str(wt), cwd=r)
    other = tmp_path / "other"
    _git("init", "-q", str(other))
    return {"repo": r, "wt": wt, "other": other}


def _launch_item(wid, cwd, **payload):
    p = {"prompt": "hello", "seq": f"i5x{wid}", "cwd": str(cwd), "model": None, "once": False,
         "display": "", "effort": None, "skip_perms": False, "perm_mode": None}
    p.update(payload)
    return {"id": wid, "kind": "launch", "payload": p, "issue_id": 5, "lease_until": ""}


def _fake_launch(monkeypatch, out="backgrounded · abcd1234 · lbl", rc=0, seen=None):
    calls = []

    def fake(prompt, seq, cwd="~", **kw):
        calls.append(dict(kw, prompt=prompt, seq=seq, cwd=cwd))
        if seen is not None:
            seen()
        return ("lbl", rc, out)
    monkeypatch.setattr(dispatch, "_launch_now", fake)
    return calls


def _no_launch(monkeypatch):
    def boom(*a, **kw):
        raise AssertionError("처리기를 부르면 안 된다")
    monkeypatch.setattr(dispatch, "_launch_now", boom)


# ── 장부 ─────────────────────────────────────────────────────────────────

def test_journal_started_without_result_reports_uncertain(tmp_path, monkeypatch, repo):
    """「시작」만 적힌 일을 다시 받으면 실행하지 않고 `uncertain` 을 보고한다(두 번 띄우지 않는다)."""
    j = executor.Journal(executor.JOURNAL)
    j.start(5, "launch")
    _no_launch(monkeypatch)
    c = FakeClient()
    executor.run_one(_launch_item(5, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}), j, c)
    assert [(w, s) for w, s, _r, _l in c.reports] == [(5, "uncertain")]
    assert j.seen(5)["ev"] == "result" and j.seen(5)["state"] == "uncertain"
    assert j.unreported() == []


def test_journal_result_replayed(tmp_path, monkeypatch, repo):
    """결과가 적힌 일은 그 결과를 다시 보고하고 처리기를 부르지 않는다."""
    j = executor.Journal(executor.JOURNAL)
    j.start(6, "launch")
    j.result(6, "done", {"rc": 0, "out": "o", "id8": "abcd1234", "via": "lbl"})
    _no_launch(monkeypatch)
    c = FakeClient()
    executor.run_one(_launch_item(6, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}), j, c)
    assert c.reports == [(6, "done", {"rc": 0, "out": "o", "id8": "abcd1234", "via": "lbl"}, None)]


def test_journal_lines_carry_state_and_survive_reload(tmp_path):
    """줄마다 `state` 가 있다(맥박의 장부 줄이 건너뛰어지지 않게). 다시 열어도 같은 것을 안다."""
    j = executor.Journal(executor.JOURNAL)
    j.start(1, "launch")
    j.result(1, "done", {"id8": "abcd1234"})
    j.start(2, "stop")
    lines = [json.loads(x) for x in Path(executor.JOURNAL).read_text().splitlines()]
    assert all("state" in x and "work" in x and "ev" in x and "reported" in x for x in lines)
    assert oct(os.stat(executor.JOURNAL).st_mode & 0o777) == "0o600"
    j2 = executor.Journal(executor.JOURNAL)
    assert j2.seen(1)["state"] == "done" and j2.seen(2)["ev"] == "start"
    assert [x["work"] for x in j2.unreported()] == [1]
    j2.mark_reported(1)
    assert executor.Journal(executor.JOURNAL).unreported() == []
    assert executor.Journal(executor.JOURNAL).seen(1)["reported"] is True


def test_journal_skips_torn_line(tmp_path, capsys):
    """끝이 잘린 줄(쓰다 죽음)은 건너뛰고 나머지를 읽는다."""
    j = executor.Journal(executor.JOURNAL)
    j.result(3, "done", {})
    with open(executor.JOURNAL, "a") as f:
        f.write('{"work": 4, "ev": "sta')
    j2 = executor.Journal(executor.JOURNAL)
    assert j2.seen(3)["state"] == "done" and j2.seen(4) is None
    assert "장부" in capsys.readouterr().err


def test_recover_turns_stale_starts_uncertain(tmp_path):
    """데몬이 뜰 때 앞 프로세스가 「시작」만 남긴 일은 결과 `uncertain` 으로 적어 첫 맥박에 싣는다."""
    j = executor.Journal(executor.JOURNAL)
    j.start(7, "command")
    j.recover()
    assert j.seen(7)["state"] == "uncertain" and j.seen(7)["ev"] == "result"
    assert [x["work"] for x in j.unreported()] == [7]
    assert j.started() == []


# ── 거절 규칙 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("case, reason", [
    ("kind", "kind-not-in-this-executor"),
    ("option", "bad-option:evil"),
    ("cwd", "cwd-not-registered"),
    ("skip", "unattended-off"),
    ("live", "live-session:0a1b2c3d"),
])
def test_refuse_rules(tmp_path, monkeypatch, repo, case, reason):
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])})
    item = _launch_item(9, repo["repo"])
    if case == "kind":
        # 일 종류는 이제 모두 이 실행기가 받는다(머지 계열 일곱의 마지막 `merge_local` 이 Task 11 에서 열렸다) —
        # 목록 밖은 모르는 이름뿐이다.
        item = {"id": 9, "kind": "retire", "payload": {}, "issue_id": None}
    elif case == "option":
        item["payload"]["evil"] = "x"
    elif case == "cwd":
        item["payload"]["cwd"] = str(repo["other"])
    elif case == "skip":
        item["payload"]["skip_perms"] = True
    elif case == "live":
        # 3.4 의 2겹(F15) — 콘솔이 실은 묶인 세션이 이 머신 등록부에 살아 있으면 발사하지 않는다(cwd 검사 앞)
        item["payload"]["bound_sids"] = [SID, "0a1b2c3d"]
        item["payload"]["cwd"] = str(repo["other"])
        import sessguard
        monkeypatch.setattr(sessguard, "registry_rows",
                            lambda **kw: [{"sid": "x" * 36, "bg": "ffffffff", "pid": 1, "status": "", "sock": ""},
                                          {"sid": "y" * 36, "bg": "0a1b2c3d", "pid": 2, "status": "", "sock": ""}])
    assert executor.check(item, conf) == reason
    _no_launch(monkeypatch)
    j = executor.Journal(executor.JOURNAL)
    c = FakeClient()
    executor.run_one(item, conf, j, c)
    assert c.reports == [(9, "refused", {"reason": reason}, None)]
    assert j.seen(9)["state"] == "refused" and j.seen(9)["reported"] is True


def test_check_accepts_known_options(tmp_path, repo):
    """옵션은 지금 페이로드 이름(F2)과 정본 이름 `name`·`resume`(빈 값)을 받는다. `perm_mode` 는 plan 만."""
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])}, allow_skip_perms=True)
    item = _launch_item(1, repo["repo"], model="opus", effort="high", skip_perms=True, token="wdt_t",
                        bound_sids=[], name="n", resume=None)
    assert executor.check(item, conf) is None
    item["payload"].update(skip_perms=False, perm_mode="plan")
    assert executor.check(item, conf) is None
    item["payload"]["perm_mode"] = "acceptEdits"
    assert executor.check(item, conf) == "bad-option:perm_mode"
    item["payload"].update(perm_mode=None, resume=SID)
    assert executor.check(item, conf) == "bad-option:resume"
    for kind in ("resume", "stop", "chat", "code_mail", "diff", "command", "repo_probe", "plugin_job"):
        assert executor.check({"id": 1, "kind": kind, "payload": {"any": 1}}, conf) is None
    assert executor.check({"id": 1, "kind": "nope", "payload": {}}, conf) == "kind-not-in-this-executor"


def test_live_session_rule_reads_registry_and_fails_closed(tmp_path, monkeypatch, repo):
    """묶인 세션이 없거나 등록부에 안 보이면 통과, 등록부를 못 읽으면 닫힌다(`live-session:?`)."""
    import sessguard
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])})
    rows = [{"sid": SID, "bg": SID[:8], "pid": 1, "status": "idle", "sock": ""}]
    monkeypatch.setattr(sessguard, "registry_rows", lambda **kw: rows)
    assert executor.check(_launch_item(1, repo["repo"], bound_sids=[]), conf) is None
    assert executor.check(_launch_item(1, repo["repo"], bound_sids=["deadbeef"]), conf) is None
    assert executor.check(_launch_item(1, repo["repo"], bound_sids=[SID]), conf) == f"live-session:{SID[:8]}"

    def broken(**kw):
        raise sessguard.RegistryError("못 읽음")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    assert executor.check(_launch_item(1, repo["repo"], bound_sids=[SID]), conf) == "live-session:?"
    assert executor.check(_launch_item(1, repo["repo"]), conf) is None        # 묶인 세션이 없으면 등록부를 안 본다


def test_cwd_worktree_accepted(tmp_path, repo):
    """등록 저장소의 워크트리(`git worktree add`)와 하위 폴더는 통과, `~` 로 적은 경로도 편다."""
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])})
    assert executor.check(_launch_item(1, repo["wt"]), conf) is None
    sub = repo["wt"] / "sub"
    sub.mkdir()
    assert executor.check(_launch_item(1, sub), conf) is None
    assert executor.check(_launch_item(1, tmp_path / "nowhere"), conf) == "cwd-not-registered"
    assert executor.check(_launch_item(1, repo["wt"]), _conf(tmp_path)) == "cwd-not-registered"


def test_session_and_oneshot_get_the_same_rules(tmp_path, repo):
    """`session`·`oneshot` 은 발사 처리기(`_h_launch`)를 같이 타므로 같은 규칙을 받는다."""
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])})
    for kind in ("session", "oneshot"):
        item = _launch_item(1, repo["repo"], skip_perms=True)
        item["kind"] = kind
        assert executor.check(item, conf) == "unattended-off"


# ── 자리표시 ─────────────────────────────────────────────────────────────

def test_escaped_placeholder_survives(tmp_path, monkeypatch, repo):
    """사람 글의 `{{wd_bin}}` 은 실행기를 거친 프롬프트에 `{wd_bin}` 글자로 남고 거절되지 않는다(한 번만 채운다).
    채우지 않은 자리표시가 남으면 `refused` 이고 이유는 지금 글(`채우지 않은 자리표시: …`, F20) 그대로다."""
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])}, wd_bin="/ex/bin", wd_dir="/ex", ctx_cmd="ctx")
    dispatch.use_machine_vals(executor.machine_vals(conf))
    calls = _fake_launch(monkeypatch)
    j, c = executor.Journal(executor.JOURNAL), FakeClient()
    executor.run_one(_launch_item(1, repo["repo"], prompt="run {wd_bin}/x then {{wd_bin}} and {wd_dir}"),
                     conf, j, c)
    assert calls[0]["prompt"] == "run /ex/bin/x then {wd_bin} and /ex"
    assert c.reports[-1][1] == "done"

    calls.clear()
    executor.run_one(_launch_item(2, repo["repo"], prompt="{wd_nope}/y"), conf, j, c)
    assert calls == []
    wid, state, result, _ = c.reports[-1]
    assert (wid, state) == (2, "refused") and result["reason"].startswith("채우지 않은 자리표시:")

    dispatch.use_machine_vals({"wd_bin": "/ex/bin"})
    executor.run_one(_launch_item(3, repo["repo"], prompt="{wd_dir}/y"), conf, j, c)
    assert calls == []
    assert c.reports[-1][1] == "refused" and "{wd_dir}" in c.reports[-1][2]["reason"]


def test_machine_vals_default_to_this_tree(tmp_path):
    """설정이 비면 실행기 코드 트리 자리 — 같은 머신 개인 설치의 `paths.cli_bin` 을 따라가지 않는다."""
    v = executor.machine_vals(_conf(tmp_path))
    assert v == {"wd_bin": os.path.join(config.WD_DIR, "bin"), "wd_dir": config.WD_DIR,
                 "wd_ctx": config.CTX_CMD}
    v = executor.machine_vals(_conf(tmp_path, wd_bin="/b", wd_dir="/d", ctx_cmd="c --json"))
    assert v == {"wd_bin": "/b", "wd_dir": "/d", "wd_ctx": "c --json"}


def test_personal_fill_unchanged_without_machine_vals():
    """개인 모드(기계 값 없음)의 `_fill` 은 지금처럼 `prompt_pieces.paths()` 로 채운다."""
    import prompt_pieces
    assert dispatch._fill("{wd_bin}") == prompt_pieces.paths()["wd_bin"]
    assert dispatch._fill("{wd_bin}", {"wd_bin": "/z"}) == "/z"


# ── 발사 몫: 표식·토큰 파일·env ─────────────────────────────────────────────

def test_token_file_written_before_pending_cleared(tmp_path, monkeypatch, repo):
    """처리기 안에서는 「표식 있음, 파일 없음」, 처리기 뒤에는 「표식 없음, 파일 0600(토큰 한 줄)」."""
    d = Path(config.SESSION_TOKEN_DIR)
    inside = {}

    def look():
        inside["pending"] = sorted(p.name for p in d.glob(".pending-*"))
        inside["file"] = (d / "abcd1234").exists()
    _fake_launch(monkeypatch, seen=look)
    c = FakeClient()
    executor.run_one(_launch_item(7, repo["repo"], token="wdt_tok"),
                     _conf(tmp_path, repos={"r": str(repo["repo"])}), executor.Journal(executor.JOURNAL), c)
    assert inside == {"pending": [".pending-7"], "file": False}
    assert list(d.glob(".pending-*")) == []
    f = d / "abcd1234"
    assert f.read_text() == "wdt_tok\n"
    assert oct(f.stat().st_mode & 0o777) == "0o600" and oct(d.stat().st_mode & 0o777) == "0o700"
    assert c.reports[-1][1] == "done"
    assert "token" not in json.dumps(c.reports)       # 결과·보고에 토큰이 실리지 않는다


@pytest.mark.parametrize("how", ["raise", "refuse", "fail"])
def test_pending_cleared_on_failure(tmp_path, monkeypatch, repo, how):
    """실패·거절·예외에도 표식은 지워진다(F11) — 남으면 같은 머신 개인 세션의 CLI 가 호출마다 5초씩 선다."""
    d = Path(config.SESSION_TOKEN_DIR)
    prompt = "{wd_nope}" if how == "refuse" else "p"
    if how == "raise":
        def boom(*a, **kw):
            raise RuntimeError("터짐")
        monkeypatch.setattr(dispatch, "_launch_now", boom)
    else:
        _fake_launch(monkeypatch, out="backgrounded · abcd1234 · lbl", rc=1)   # 실패한 발사는 id8 이 있어도 파일 없음
    c = FakeClient()
    executor.run_one(_launch_item(8, repo["repo"], token="wdt_tok", prompt=prompt),
                     _conf(tmp_path, repos={"r": str(repo["repo"])}), executor.Journal(executor.JOURNAL), c)
    assert list(d.glob(".pending-*")) == [] and list(d.glob("*")) == []
    assert c.reports[-1][1] == {"raise": "failed", "refuse": "refused", "fail": "failed"}[how]


def test_daemon_start_clears_stale_pending(tmp_path):
    d = Path(config.SESSION_TOKEN_DIR)
    d.mkdir(parents=True)
    (d / ".pending-99").write_text("")
    (d / "abcd1234").write_text("wdt_keep\n")
    executor.Daemon(_conf(tmp_path), client=FakeClient()).prepare()
    assert not (d / ".pending-99").exists() and (d / "abcd1234").exists()


def _capture_argv(monkeypatch, out):
    """발사 명령만 가로챈다 — `cwd` 대조의 `git` 은 진짜로 돈다(같은 `subprocess` 모듈이다)."""
    seen = []
    real = subprocess.run

    def fake(argv, **kw):
        if argv and argv[0] == "git":
            return real(argv, **kw)
        seen.append(list(argv))
        return subprocess.CompletedProcess(argv, 0, stdout=out, stderr="")
    monkeypatch.setattr(dispatch.subprocess, "run", fake)
    return seen


def test_env_path_on_launch_not_resume(tmp_path, monkeypatch, repo):
    """`launch` 래퍼 인자에는 `WATCHDOG_TOKEN`·`WATCHDOG_OPS` env 자리(열 번째)가 있고 `resume` 에는 없다(열린 결정 2).
    둘 다 토큰 파일은 쓴다."""
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])})
    j, c = executor.Journal(executor.JOURNAL), FakeClient()
    seen = _capture_argv(monkeypatch, "backgrounded · abcd1234 · lbl\n")
    executor.run_one(_launch_item(1, repo["repo"], token="wdt_launch"), conf, j, c)
    argv = seen[-1]
    n = len(claude_run.SSH)
    assert len(argv) == n + 11
    assert json.loads(base64.b64decode(argv[-1])) == {"WATCHDOG_TOKEN": "wdt_launch",
                                                     "WATCHDOG_OPS": "https://h.example/watchdog"}

    seen = _capture_argv(monkeypatch, "woke session 0f0e0d0c with its saved options (x)\n")
    item = {"id": 2, "kind": "resume", "issue_id": 5,
            "payload": {"session_id": SID, "prompt": "p", "cwd": str(repo["wt"]), "token": "wdt_resume"}}
    executor.run_one(item, conf, j, c)
    argv = seen[-1]
    assert len(argv) == n + 10 and argv[-1] == SID
    assert "wdt_resume" not in " ".join(argv)
    d = Path(config.SESSION_TOKEN_DIR)
    assert (d / "abcd1234").read_text() == "wdt_launch\n"
    assert (d / "0f0e0d0c").read_text() == "wdt_resume\n"
    assert [s for _w, s, _r, _l in c.reports] == ["started", "done", "started", "done"]


def test_session_kind_gets_env_oneshot_does_not(tmp_path, monkeypatch, repo):
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])}, allow_skip_perms=True)
    j, c = executor.Journal(executor.JOURNAL), FakeClient()
    calls = _fake_launch(monkeypatch)
    item = _launch_item(1, repo["repo"], token="wdt_s", skip_perms=True)
    item["kind"] = "session"
    executor.run_one(item, conf, j, c)
    assert calls[-1]["extra_env"] == {"WATCHDOG_TOKEN": "wdt_s", "WATCHDOG_OPS": "https://h.example/watchdog"}
    item = _launch_item(2, repo["repo"], once=True)
    item["kind"] = "oneshot"
    executor.run_one(item, conf, j, c)
    assert "extra_env" not in calls[-1] and "token" not in calls[-1]


def test_name_option_becomes_display(tmp_path, monkeypatch, repo):
    calls = _fake_launch(monkeypatch)
    executor.run_one(_launch_item(1, repo["repo"], name="i5 세션", bound_sids=["x"], resume=None),
                     _conf(tmp_path, repos={"r": str(repo["repo"])}), executor.Journal(executor.JOURNAL),
                     FakeClient())
    assert calls[0]["display"] == "i5 세션"
    assert not {"name", "resume", "bound_sids", "token"} & set(calls[0])


def test_stop_removes_token_file(tmp_path, monkeypatch):
    d = Path(config.SESSION_TOKEN_DIR)
    d.mkdir(parents=True)
    (d / "abcd1234").write_text("wdt\n")
    (d / "bbbbbbbb").write_text("wdt\n")
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: (bg == "abcd1234", "stopped"))
    c = FakeClient()
    j = executor.Journal(executor.JOURNAL)
    executor.run_one({"id": 1, "kind": "stop", "payload": {"bg_id": "abcd1234"}}, _conf(tmp_path), j, c)
    executor.run_one({"id": 2, "kind": "stop", "payload": {"bg_id": "bbbbbbbb"}}, _conf(tmp_path), j, c)
    assert not (d / "abcd1234").exists()
    assert (d / "bbbbbbbb").exists()              # 못 멈췄으면 세션이 아직 쓴다


def test_handlers_called_directly_no_console_records(tmp_path, monkeypatch, repo):
    """데몬은 처리기를 직접 부른다 — 이 머신에 `work` 행도, 발사 원장(기록 몫)도 남기지 않는다(T7 carry)."""
    def no_record(*a, **kw):
        raise AssertionError("기록 몫이 실행기 머신에서 돌았다")
    monkeypatch.setattr(dispatch, "_record_bg_id", no_record)
    _fake_launch(monkeypatch)
    executor.run_one(_launch_item(1, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}),
                     executor.Journal(executor.JOURNAL), FakeClient())
    conn = tracker.connect()
    try:
        assert conn.execute("SELECT COUNT(*) FROM work").fetchone()[0] == 0
    finally:
        conn.close()


def test_command_reports_started_with_long_lease(tmp_path):
    """저장소 `command` 는 `started` 보고에 `lease_sec = timeout + 120` 을 싣고, 경로는 실행기 `[repos]` 다."""
    (tmp_path / "r").mkdir()
    payload = {"repo": "r", "task": "t", "trigger": "batch", "command": ["sh", "-c", "pwd"],
               "timeout": 30, "commit": ""}
    c = FakeClient()
    executor.run_one({"id": 4, "kind": "command", "payload": payload},
                     _conf(tmp_path, repos={"r": str(tmp_path / "r")}), executor.Journal(executor.JOURNAL), c)
    assert c.reports[0][:2] == (4, "started") and c.reports[0][3] == 150
    assert c.reports[1][1] == "done" and str(tmp_path / "r") in c.reports[1][2]["tail"]
    c = FakeClient()
    executor.run_one({"id": 5, "kind": "command", "payload": payload}, _conf(tmp_path),
                     executor.Journal(executor.JOURNAL), c)
    assert c.reports[-1][1] == "refused" and "[repos]" in c.reports[-1][2]["reason"]


def test_repo_probe_uses_executor_repos_path(tmp_path, monkeypatch):
    """탐침 경로는 콘솔이 넣은 값이 아니라 실행기 `[repos]` 값이다. 없으면 재지 않는다."""
    seen = []

    def fake_measure(path, base, manifest_path, **kw):
        seen.append(path)
        return {"sha": "s", "text": "t", "error": "", "trusted": True}
    monkeypatch.setattr(repos, "measure", fake_measure)
    p = {"repo_key": "k", "local_path": "/console/side", "base": "develop", "manifest_path": "m.toml"}
    c = FakeClient()
    j = executor.Journal(executor.JOURNAL)
    executor.run_one({"id": 1, "kind": "repo_probe", "payload": p}, _conf(tmp_path, repos={"k": "/ex/side"}), j, c)
    assert seen == ["/ex/side"] and c.reports[-1][1] == "done"
    executor.run_one({"id": 2, "kind": "repo_probe", "payload": p}, _conf(tmp_path), j, c)
    assert seen == ["/ex/side"]
    assert c.reports[-1][2]["error"] == repos.NO_PATH


def test_timeout_reports_uncertain(tmp_path, monkeypatch, repo):
    """발사 명령이 시간 초과면 세션이 떴는지 모른다 — `uncertain`."""
    def slow(*a, **kw):
        raise subprocess.TimeoutExpired("ssh", 20)
    monkeypatch.setattr(dispatch, "_launch_now", slow)
    c = FakeClient()
    executor.run_one(_launch_item(1, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}),
                     executor.Journal(executor.JOURNAL), c)
    assert c.reports[-1][1] == "uncertain"


def test_started_reply_cancelled_skips_work(tmp_path, monkeypatch, repo):
    """`started` 보고의 답이 `cancelled` 면(그 사이 콘솔이 풀었다) 실행하지 않고 장부에서 뺀다."""
    _no_launch(monkeypatch)
    c = FakeClient()
    c.report = lambda wid, state, result, lease_sec=None: (c.reports.append((wid, state, result, lease_sec))
                                                            or {"ok": True, "state": "cancelled"})
    j = executor.Journal(executor.JOURNAL)
    executor.run_one(_launch_item(1, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}), j, c)
    assert [s for _w, s, _r, _l in c.reports] == ["started"] and j.seen(1) is None


def test_report_failures(tmp_path, monkeypatch, repo):
    """네트워크 오류·413 은 미보고로 남겨 맥박이 싣고, 콘솔이 확정 거절한 보고(404 따위)는 보고된 것으로 둔다."""
    _fake_launch(monkeypatch)
    conf = _conf(tmp_path, repos={"r": str(repo["repo"])})
    j = executor.Journal(executor.JOURNAL)
    for wid, err, left in ((1, executor.NetError("끊김"), True), (2, executor.HttpError(413, "큼"), True),
                           (3, executor.HttpError(404, "없는 일"), False)):
        c = FakeClient()

        def rep(w, state, result, lease_sec=None, err=err):
            if state != "started":
                raise err
            return {"ok": True, "state": "started"}
        c.report = rep
        executor.run_one(_launch_item(wid, repo["repo"]), conf, j, c)
        assert (wid in [x["work"] for x in j.unreported()]) is left


# ── 데몬 고리 ─────────────────────────────────────────────────────────────

def test_backoff_sequence():
    b = executor.Backoff()
    assert [b.next() for _ in range(7)] == [2, 4, 8, 16, 32, 60, 60]
    b.reset()
    assert b.next() == 2


def test_poll_loop_backs_off_and_resets(tmp_path):
    """끌어오기 네트워크 오류마다 2→4→…→60초 기다리고, 성공하면 처음으로 돌아간다."""
    errs = [executor.NetError("x")] * 7
    c = FakeClient(polls=[*errs, [], executor.NetError("y"), executor.Revoked("401")])
    d = executor.Daemon(_conf(tmp_path), client=c)
    waits = []
    d.wait = lambda sec: waits.append(sec) or False
    d.poll_loop()
    assert waits == [2, 4, 8, 16, 32, 60, 60, 2]
    assert d.exit_code == 3


def test_revoked_stops_with_3(tmp_path, capsys):
    """401(토큰 폐기)이면 「토큰 폐기됨」을 남기고 종료 코드 3 — 유닛이 다시 띄우지 않는다."""
    c = FakeClient()

    def revoked(body):
        raise executor.Revoked("401")
    c.hello = revoked
    assert executor.Daemon(_conf(tmp_path), client=c).serve() == 3
    assert "토큰 폐기됨" in capsys.readouterr().err
    assert c.byes == 0

    c = FakeClient(polls=[executor.Revoked("401")])
    d = executor.Daemon(_conf(tmp_path), client=c)
    d.beat_sec = 0.05
    assert d.serve() == 3


def test_serve_leaves_no_beat_after_return(tmp_path, monkeypatch):
    """이슈 #1238 — `serve` 가 돌아온 뒤 맥박 스레드가 남아 fixture 가 되돌린 `LAST_BEAT`(진짜 홈 경로)로 쓰지 않는다.
    맥박이 콘솔 답을 기다리는 사이 끌어오기가 401 로 멈추고, 그때 fixture teardown 처럼 `LAST_BEAT` 를 다른 자리로
    바꾼다. 맥박은 시작 때 잡은 자리에만 적고, `serve` 는 그 스레드가 끝난 뒤에 돌아와야 한다."""
    started, late = threading.Event(), tmp_path / "real-home" / "last-beat"
    c = FakeClient()
    d = executor.Daemon(_conf(tmp_path), client=c)
    first = executor.LAST_BEAT

    def poll(free, gate_free=0):
        started.wait(5)
        raise executor.Revoked("401")

    def beat(body):
        started.set()
        d._stop.wait(5)
        monkeypatch.setattr(executor, "LAST_BEAT", str(late))
        time.sleep(0.3)
        return {"ok": True, "cancel": []}
    c.poll, c.beat = poll, beat
    assert d.serve() == 3
    left = [t for t in threading.enumerate() if t.name.startswith("executor-") and t.is_alive()]
    for t in left:
        t.join(5)
    assert not late.exists() and not late.with_name("last-beat.tmp").exists()
    assert not left
    assert Path(first).read_text().strip()


def test_hello_retries_network_errors(tmp_path):
    c = FakeClient()
    n = {"k": 0}
    real = c.hello

    def flaky(body):
        n["k"] += 1
        if n["k"] < 3:
            raise executor.NetError("x")
        return real(body)
    c.hello = flaky
    d = executor.Daemon(_conf(tmp_path, repos={"a": "/a"}, max_sessions=3), client=c)
    waits = []
    d.wait = lambda sec: waits.append(sec) or False
    assert d.hello() is True
    assert waits == [2, 4]
    body = c.hellos[0]
    assert body["proto"] == 1 and body["repos"] == ["a"] and body["max_sessions"] == 3
    assert body["wd_bin"] == os.path.join(config.WD_DIR, "bin") and body["allow_skip_perms"] is False


def _serve_until(d, cond, timeout=5.0):
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("rc", d.serve()), daemon=True)
    t.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not cond():
        time.sleep(0.01)
    d.stop()
    t.join(timeout)
    return out.get("rc")


def test_unreported_sent_on_first_beat(tmp_path):
    """앞 프로세스가 남긴 미보고 결과와 「시작」만 있는 일(→ uncertain)이 hello 바로 뒤 첫 맥박에 실린다.
    200 이면 보고된 것으로 적고, 마지막 맥박 시각을 남긴다."""
    j = executor.Journal(executor.JOURNAL)
    j.start(11, "launch")
    j.result(11, "done", {"id8": "abcd1234"})
    j.start(12, "launch")
    c = FakeClient()
    d = executor.Daemon(_conf(tmp_path), client=c)
    rc = _serve_until(d, lambda: c.beats)
    assert rc == 0 and c.byes == 1
    first = c.beats[0]
    assert first["proto"] == 1 and first["accounts"] == [] and first["sessions"] == []
    assert first["journal"] == [{"work": 11, "state": "done", "result": {"id8": "abcd1234"}},
                                {"work": 12, "state": "uncertain",
                                 "result": {"reason": executor.STALE_REASON}}]
    assert executor.Journal(executor.JOURNAL).unreported() == []
    assert Path(executor.LAST_BEAT).read_text().strip()


def test_beat_cancel_drops_journal_work(tmp_path):
    """맥박 답의 `cancel` 은 콘솔에서 이미 취소된 장부 일 — 장부에서 지운다."""
    j = executor.Journal(executor.JOURNAL)
    j.result(21, "done", {})
    j.result(22, "done", {})
    c = FakeClient(beat_reply={"ok": True, "cancel": [21]})
    d = executor.Daemon(_conf(tmp_path), client=c, journal=j)
    d.beat_once()
    assert j.seen(21) is None and j.seen(22)["reported"] is True
    assert executor.Journal(executor.JOURNAL).seen(21) is None


def test_beat_journal_respects_size_cap(tmp_path, monkeypatch):
    """장부 줄은 맥박 상한 안에서만 싣고 나머지는 다음 맥박으로, 혼자 넘치는 줄은 결과를 줄여 보낸다."""
    monkeypatch.setattr(executor, "BEAT_JOURNAL_BYTES", 1000)
    j = executor.Journal(executor.JOURNAL)
    j.result(1, "done", {"diff": "a" * 600})
    j.result(2, "done", {"diff": "b" * 600})
    j.result(3, "done", {"diff": "\"" * 2000})
    d = executor.Daemon(_conf(tmp_path), client=FakeClient(), journal=j)
    body = d.beat_body()
    assert [x["work"] for x in body["journal"]] == [1]
    j.mark_reported(1)
    assert [x["work"] for x in d.beat_body()["journal"]] == [2]
    j.mark_reported(2)
    only = d.beat_body()["journal"]
    assert only[0]["work"] == 3 and only[0]["state"] == "failed" and "error" in only[0]["result"]


def test_free_counts_started_launches_inflight_and_live(tmp_path):
    j = executor.Journal(executor.JOURNAL)
    j.start(1, "launch")
    j.start(2, "stop")
    d = executor.Daemon(_conf(tmp_path, max_sessions=4), client=FakeClient(), journal=j)
    assert d.free() == 3
    d.inflight[5] = "session"
    d.inflight[1] = "launch"                          # 장부와 겹치는 같은 일은 한 번만
    assert d.free() == 2
    d.live = 5
    assert d.free() == 0


def test_poll_dispatches_items_to_workers(tmp_path, monkeypatch, repo):
    calls = _fake_launch(monkeypatch)
    c = FakeClient(polls=[[_launch_item(1, repo["repo"])]])
    d = executor.Daemon(_conf(tmp_path, repos={"r": str(repo["repo"])}), client=c)
    rc = _serve_until(d, lambda: any(s == "done" for _w, s, _r, _l in c.reports))
    assert rc == 0 and len(calls) == 1
    assert c.frees[0] == 2


def test_sigterm_sends_bye(tmp_path):
    """SIGTERM 이면 bye 를 보내고 0 으로 끝난다."""
    import signal
    c = FakeClient()
    d = executor.Daemon(_conf(tmp_path), client=c)
    t = threading.Timer(0.3, lambda: os.kill(os.getpid(), signal.SIGTERM))
    t.start()
    before = signal.getsignal(signal.SIGTERM)
    assert d.serve() == 0
    assert c.byes == 1 and signal.getsignal(signal.SIGTERM) is before


def test_status_lines(tmp_path):
    j = executor.Journal(executor.JOURNAL)
    j.result(1, "done", {})
    assert executor.status_lines() == ["미보고 1", "마지막 맥박 없음"]
    os.makedirs(os.path.dirname(executor.LAST_BEAT), exist_ok=True)
    Path(executor.LAST_BEAT).write_text("2026-10-20T10:00:00\n")
    assert executor.status_lines()[1] == "마지막 맥박 2026-10-20T10:00:00"


# ── 발사 argv 와 래퍼(개인 모드 불변) ──────────────────────────────────────

def test_build_argv_unchanged_without_env():
    """`extra_env` 를 안 주면(None) argv 는 지금과 같다 — 열 번째 자리가 붙지 않는다."""
    argv, label = claude_run.build_argv("hi", 1, cwd="/r", model="opus", effort="high")
    assert argv == claude_run.SSH + [claude_run.WRAPPER, label, base64.b64encode(b"hi").decode(), "/r",
                                     "opus", "bg", "-", "high", "-", "-"]
    assert claude_run.build_argv("hi", 1, cwd="/r", model="opus", effort="high", extra_env=None) == (argv, label)
    with pytest.raises(ValueError):
        claude_run.build_argv("hi", 1, cwd="/r", resume=SID, extra_env={"A": "b"})
    argv2, _ = claude_run.build_argv("hi", 1, cwd="/r", extra_env={"A": "b"})
    assert argv2[-2] == "-" and json.loads(base64.b64decode(argv2[-1])) == {"A": "b"}


def _run_wrapper(home, *args):
    stub = home / "claude-stub"
    stub.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$HOME/stub-ran\"\n")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    (home / ".watchdog").mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), SUBEXEC_CLAUDE=str(stub))
    p = subprocess.run([str(WRAPPER), *args], env=env, capture_output=True, text=True, timeout=10)
    ran = home / "stub-ran"
    return p, (ran.read_text().splitlines() if ran.exists() else None)


def _b64(s):
    return base64.b64encode(s.encode()).decode()


def test_wrapper_argv_unchanged_without_b64env(tmp_path):
    """열 번째 인자가 없으면 래퍼는 지금과 같은 `claude` 명령줄을 낸다."""
    p, args = _run_wrapper(tmp_path, "t-lbl", _b64("안녕"), str(tmp_path), "opus", "bg", "-", "high", "-", "-")
    assert p.returncode == 0, p.stderr
    assert args == ["--bg", "--model", "opus", "--effort", "high", "--name", "t-lbl",
                    "--settings", '{"crossSessionInbound":"accept"}', "안녕"]
    home2 = tmp_path / "h2"
    home2.mkdir()
    p, args2 = _run_wrapper(home2, "t-lbl", _b64("안녕"), str(tmp_path), "opus", "bg", "-", "high", "-", "-", "-")
    assert p.returncode == 0 and args2 == args


def test_wrapper_merges_b64env_into_settings(tmp_path):
    env = {"WATCHDOG_TOKEN": "wdt_x", "WATCHDOG_OPS": "https://h/watchdog"}
    p, args = _run_wrapper(tmp_path, "t", _b64("p"), str(tmp_path), "-", "bg", "-", "-", "-", "-",
                           _b64(json.dumps(env)))
    assert p.returncode == 0, p.stderr
    i = args.index("--settings")
    assert json.loads(args[i + 1]) == {"crossSessionInbound": "accept", "env": env}


def test_wrapper_resume_ignores_b64env(tmp_path):
    p, args = _run_wrapper(tmp_path, "t", _b64("p"), str(tmp_path), "-", "bg", "-", "-", "-", SID,
                           _b64('{"WATCHDOG_TOKEN":"wdt_x"}'))
    assert p.returncode == 0, p.stderr
    assert args == ["--bg", "--resume", SID, "p"]


@pytest.mark.parametrize("bad", ["a b", "$(id)", _b64("[1]"), _b64("not json")])
def test_wrapper_rejects_bad_b64env(tmp_path, bad):
    p, args = _run_wrapper(tmp_path, "t", _b64("p"), str(tmp_path), "-", "bg", "-", "-", "-", "-", bad)
    assert p.returncode == 2 and args is None


# ── 진짜 HTTP(가짜 콘솔 서버) ──────────────────────────────────────────────

@pytest.fixture
def console(tmp_path):
    """루프백 가짜 콘솔 — 경로마다 정한 (코드, 본문)을 내고 받은 요청을 모은다."""
    import http.server
    seen, replies = [], {}

    class H(http.server.BaseHTTPRequestHandler):
        def _go(self):
            n = int(self.headers.get("Content-Length") or 0)
            seen.append((self.command, self.path, self.headers.get("X-Watchdog-Token"),
                         self.rfile.read(n).decode() if n else ""))
            code, body = replies.get(self.path.split("?")[0], (404, b"{}"))
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        do_GET = do_POST = _go

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield {"base": f"http://127.0.0.1:{srv.server_address[1]}/watchdog", "seen": seen, "replies": replies}
    srv.shutdown()
    srv.server_close()


def test_client_http_contract(tmp_path, console):
    """끝점은 콘솔 주소의 경로 뒤에 잇고, 토큰은 헤더 하나. 401 은 폐기, 5xx·연결 실패는 다시, 4xx·JSON 아님은 확정."""
    r = console["replies"]
    r["/watchdog/api/executor/hello"] = (200, b'{"ok": true, "executor": "ex-a"}')
    r["/watchdog/api/executor/work"] = (200, b'{"work": [{"id": 3, "kind": "stop", "payload": {}}]}')
    r["/watchdog/api/executor/work/3"] = (200, b'{"ok": true, "state": "started"}')
    c = executor.Client(_conf(tmp_path, console=console["base"], token="wde_tok"))
    assert c.hello({"proto": 1})["executor"] == "ex-a"
    assert c.poll(2) == [{"id": 3, "kind": "stop", "payload": {}}]
    c.report(3, "started", {}, lease_sec=150)
    m, path, tok, body = console["seen"][-1]
    assert (m, path, tok) == ("POST", "/watchdog/api/executor/work/3", "wde_tok")
    assert json.loads(body) == {"state": "started", "result": {}, "lease_sec": 150}
    assert console["seen"][1][:2] == ("GET", "/watchdog/api/executor/work?free=2")
    for code, body, exc in ((401, b'{"error":"x"}', executor.Revoked), (503, b"{}", executor.NetError),
                            (404, b"{}", executor.HttpError), (200, b"<html>", executor.HttpError)):
        r["/watchdog/api/executor/beat"] = (code, body)
        with pytest.raises(exc):
            c.beat({"proto": 1})
    dead = executor.Client(_conf(tmp_path, console="http://127.0.0.1:9/watchdog"))
    with pytest.raises(executor.NetError):
        dead.bye()


def _bin_executor(home, *args):
    fake = Path(home) / "fakebin"                      # hello 가 부르는 `docker info` 는 가짜(Task 13)
    fake.mkdir(parents=True, exist_ok=True)
    (fake / "docker").write_text("#!/bin/sh\nexit 1\n")
    (fake / "docker").chmod(0o755)
    return subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "bin" / "executor"), *args],
                          env=dict(os.environ, HOME=str(home), PATH=f"{fake}:{os.environ.get('PATH', '')}"),
                          capture_output=True, text=True, timeout=30)


def test_bin_executor_hello_and_status(tmp_path, console):
    home = tmp_path / "home"
    (home / ".watchdog").mkdir(parents=True)
    assert _bin_executor(home, "hello").returncode == 2                # 설정 없음
    (home / ".watchdog" / "executor.toml").write_text(
        f'console = "{console["base"]}"\ntoken = "wde_tok"\n[repos]\nr = "/x"\n')
    console["replies"]["/watchdog/api/executor/hello"] = (200, b'{"ok": true, "executor": "ex-a", "proto": 1}')
    p = _bin_executor(home, "hello")
    assert p.returncode == 0 and json.loads(p.stdout)["executor"] == "ex-a"
    sent = json.loads(console["seen"][-1][3])
    assert sent["proto"] == 1 and sent["repos"] == ["r"]
    console["replies"]["/watchdog/api/executor/hello"] = (401, b'{"error": "x"}')
    p = _bin_executor(home, "hello")
    assert p.returncode == 3 and "토큰 폐기됨" in p.stderr
    p = _bin_executor(home, "status")
    assert p.returncode == 0 and p.stdout.splitlines() == ["미보고 0", "마지막 맥박 없음"]


# ── 고침 회차 1(Task 8 리뷰 I1·m1~m4) ─────────────────────────────────────────

def test_poll_loop_survives_unexpected_exception(tmp_path):
    """I1: 끌어오기 고리는 예상 밖 예외(OSError·TypeError 따위)에 스레드가 죽지 않는다 — 남기고, 같은 백오프로 다시."""
    c = FakeClient(polls=[OSError("disk full"), [], ValueError("이상한 답"), executor.Revoked("401")])
    d = executor.Daemon(_conf(tmp_path), client=c)
    waits = []
    d.wait = lambda sec: waits.append(sec) or False
    d.poll_loop()                                     # 예외가 올라오지 않는다
    assert waits == [2, 2]                            # 성공 한 번이 백오프를 되돌린다
    assert d.exit_code == 3 and len(c.frees) == 4


def test_poll_loop_survives_free_raising(tmp_path):
    c = FakeClient(polls=[executor.Revoked("401")])
    d = executor.Daemon(_conf(tmp_path), client=c)
    n = {"k": 0}
    real = d.free

    def flaky():
        n["k"] += 1
        if n["k"] == 1:
            raise OSError("장부를 못 읽었다")
        return real()
    d.free = flaky
    waits = []
    d.wait = lambda sec: waits.append(sec) or False
    d.poll_loop()
    assert waits == [2] and d.exit_code == 3


def test_beat_loop_survives_journal_rewrite_error(tmp_path, monkeypatch):
    """I1: 맥박 뒤 `mark_reported` 가 OSError(디스크 가득)를 내도 맥박 스레드는 살아 다음 맥박을 보낸다."""
    j = executor.Journal(executor.JOURNAL)
    j.result(1, "done", {})
    real = j.mark_reported
    n = {"k": 0}

    def flaky(wid):
        n["k"] += 1
        if n["k"] == 1:
            raise OSError("disk full")
        return real(wid)
    monkeypatch.setattr(j, "mark_reported", flaky)
    c = FakeClient()
    d = executor.Daemon(_conf(tmp_path), client=c, journal=j)
    waits = []

    def wait(sec):
        waits.append(sec)
        return len(waits) >= 3
    d.wait = wait
    d.beat_loop()
    assert len(c.beats) == 3
    assert waits == [2, 15, 15]                       # 예외 뒤는 백오프, 닿으면 15초
    assert j.unreported() == []


def test_serve_keeps_both_loops_after_beat_exception(tmp_path, monkeypatch):
    """I1(리뷰 프로브 재현): 맥박 쪽 예외 하나 뒤에도 맥박이 계속 가고, 끌어오기도 계속 돈다."""
    monkeypatch.setattr(executor, "BACKOFF_START", 0.01)
    j = executor.Journal(executor.JOURNAL)
    j.result(1, "done", {})
    real = j.mark_reported
    n = {"k": 0}

    def flaky(wid):
        n["k"] += 1
        if n["k"] == 1:
            raise OSError("disk full")
        return real(wid)
    monkeypatch.setattr(j, "mark_reported", flaky)
    c = FakeClient()
    d = executor.Daemon(_conf(tmp_path), client=c, journal=j)
    d.beat_sec = 0.02
    rc = _serve_until(d, lambda: len(c.beats) >= 3 and len(c.frees) >= 3)
    assert rc == 0 and len(c.beats) >= 3 and len(c.frees) >= 3
    assert j.unreported() == []


def test_beat_failures_back_off(tmp_path):
    """m4: 맥박 실패는 끌어오기와 같은 2→4→…→60초, 닿으면 다시 15초."""
    c = FakeClient()
    seq = [executor.NetError("x")] * 7 + [None, executor.HttpError(500, "y"), None]
    real = c.beat

    def beat(body):
        step = seq.pop(0)
        if step is not None:
            raise step
        return real(body)
    c.beat = beat
    d = executor.Daemon(_conf(tmp_path), client=c)
    waits = []

    def wait(sec):
        waits.append(sec)
        return not seq
    d.wait = wait
    d.beat_loop()
    assert waits == [2, 4, 8, 16, 32, 60, 60, 15, 2, 15]


def test_same_work_twice_concurrently_runs_once(tmp_path, monkeypatch, repo):
    """m1: 같은 일이 한 끌어오기에 둘 오면(콘솔 버그) 처리기는 한 번만 — 진행 중인 일 번호는 건너뛴다.
    두 작업 스레드가 `check` 안에서 서로를 기다리게 해 「장부 확인과 시작 줄 사이」의 겹침을 확실히 만든다."""
    calls = _fake_launch(monkeypatch)
    gate = threading.Barrier(2, timeout=0.5)
    real_check = executor.check

    def slow_check(item, conf):
        try:
            gate.wait()
        except threading.BrokenBarrierError:
            pass
        return real_check(item, conf)
    monkeypatch.setattr(executor, "check", slow_check)
    item = _launch_item(1, repo["repo"])
    c = FakeClient(polls=[[item, dict(item)]])
    d = executor.Daemon(_conf(tmp_path, repos={"r": str(repo["repo"])}), client=c)
    rc = _serve_until(d, lambda: any(s == "done" for _w, s, _r, _l in c.reports) and not d.inflight)
    assert rc == 0 and len(calls) == 1
    assert [s for _w, s, _r, _l in c.reports].count("started") == 1


def test_dispatch_skips_inflight_id(tmp_path):
    d = executor.Daemon(_conf(tmp_path), client=FakeClient())
    d.inflight[4] = "launch"
    started = []
    d._worker = lambda item: started.append(item["id"])
    d._dispatch({"id": 4, "kind": "launch", "payload": {}})
    assert started == [] and d.inflight == {4: "launch"}


def test_dispatch_thread_start_failure_records_failed(tmp_path, monkeypatch):
    """작업 스레드를 못 띄우면(`can't start new thread`) 실행하지 않은 일이다 — 발사 자리를 돌려주고 `failed` 결과를
    장부에 적어 맥박이 싣는다."""
    d = executor.Daemon(_conf(tmp_path, max_sessions=2), client=FakeClient())

    class NoThread:
        def __init__(self, *a, **kw):
            pass

        def start(self):
            raise RuntimeError("can't start new thread")
    monkeypatch.setattr(executor.threading, "Thread", NoThread)
    d._dispatch({"id": 9, "kind": "launch", "payload": {}})
    assert d.inflight == {} and d.free() == 2
    seen = d.journal.seen(9)
    assert seen["state"] == "failed" and "can't start new thread" in seen["result"]["error"]
    assert [x["work"] for x in d.journal.unreported()] == [9]


def test_token_write_failure_keeps_launch_done(tmp_path, monkeypatch, repo):
    """m2: 세션은 떴는데 토큰 파일 쓰기만 실패하면 발사 결과(`done`, id8)는 그대로 — 남기기만 한다."""
    _fake_launch(monkeypatch)

    def boom(id8, token):
        raise OSError("disk full")
    monkeypatch.setattr(executor, "_write_token", boom)
    c = FakeClient()
    j = executor.Journal(executor.JOURNAL)
    executor.run_one(_launch_item(7, repo["repo"], token="wdt_tok"),
                     _conf(tmp_path, repos={"r": str(repo["repo"])}), j, c)
    assert c.reports[-1][1] == "done" and c.reports[-1][2]["id8"] == "abcd1234"
    assert j.started() == [] and list(Path(config.SESSION_TOKEN_DIR).glob(".pending-*")) == []


def test_exception_inside_execute_writes_uncertain(tmp_path, monkeypatch, repo):
    """m2: 시작 줄 뒤 처리기 밖 예외 — 처리기가 돌았는지 모르니 `uncertain`(오류 글)을 적고 보고한다.
    시작만 남으면 발사 자리가 재기동 때까지 샌다."""
    def boom(item, conf, journal=None):
        raise PermissionError("표식을 못 지웠다")
    monkeypatch.setattr(executor, "_execute", boom)
    c = FakeClient()
    j = executor.Journal(executor.JOURNAL)
    d = executor.Daemon(_conf(tmp_path, repos={"r": str(repo["repo"])}), client=c, journal=j)
    executor.run_one(_launch_item(3, repo["repo"]), d.conf, j, c)
    assert [s for _w, s, _r, _l in c.reports] == ["started", "uncertain"]
    assert "PermissionError" in c.reports[-1][2]["error"]
    assert j.started() == [] and j.unreported() == [] and d.free() == 2


def test_exception_before_execute_writes_failed(tmp_path, monkeypatch, repo):
    """m2: 시작 줄 뒤, 처리기에 닿기 전의 예상 밖 예외(`started` 보고가 낸 ValueError) — 돌지 않았으니 `failed`."""
    _no_launch(monkeypatch)
    c = FakeClient()

    def rep(wid, state, result, lease_sec=None):
        c.reports.append((wid, state, result, lease_sec))
        if state == "started":
            raise ValueError("답이 JSON 이 아니다")
        return {"ok": True}
    c.report = rep
    j = executor.Journal(executor.JOURNAL)
    executor.run_one(_launch_item(4, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}), j, c)
    assert [s for _w, s, _r, _l in c.reports] == ["started", "failed"]
    assert "ValueError" in c.reports[-1][2]["error"] and j.started() == []


def test_revoked_after_start_still_leaves_result_line(tmp_path, monkeypatch, repo):
    """m2: `started` 보고가 401 이면 결과 줄(`failed`, 돌지 않음)만 남기고 401 을 그대로 올린다(데몬이 멈춘다) —
    폐기된 토큰으로 결과를 보내려 하지 않는다."""
    _no_launch(monkeypatch)
    c = FakeClient()

    def rep(wid, state, result, lease_sec=None):
        c.reports.append((wid, state, result, lease_sec))
        if state == "started":
            raise executor.Revoked("401")
        return {"ok": True}
    c.report = rep
    j = executor.Journal(executor.JOURNAL)
    with pytest.raises(executor.Revoked):
        executor.run_one(_launch_item(6, repo["repo"]), _conf(tmp_path, repos={"r": str(repo["repo"])}), j, c)
    assert j.started() == [] and j.seen(6)["state"] == "failed"
    assert [s for _w, s, _r, _l in c.reports] == ["started"]
    assert [x["work"] for x in j.unreported()] == [6]          # 새 토큰으로 뜬 데몬의 첫 맥박이 싣는다


def test_second_daemon_on_same_journal_exits(tmp_path, capsys):
    """m3: 같은 장부를 쓰는 데몬이 이미 돌면 둘째는 시작 정리도 hello 도 하지 않고 0 이 아닌 코드(3 아님)로 끝난다."""
    import fcntl
    d0 = Path(config.SESSION_TOKEN_DIR)
    d0.mkdir(parents=True)
    (d0 / ".pending-77").write_text("")              # 첫째의 살아 있는 표식
    j = executor.Journal(executor.JOURNAL)
    j.start(77, "launch")                            # 첫째가 지금 돌리는 일
    lock = executor.lock_path(executor.JOURNAL)
    assert os.path.dirname(lock) == os.path.dirname(executor.JOURNAL)
    fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        c = FakeClient()
        d = executor.Daemon(_conf(tmp_path), client=c)
        d.hello = lambda: d.stop(9) or False              # 잠금을 지나쳤다면 여기서 바로 끝나 단언이 잡는다
        rc = d.serve()
    finally:
        os.close(fd)
    assert rc == executor.EXIT_LOCKED and rc not in (0, 3)
    assert "이미 돈다" in capsys.readouterr().err
    assert c.hellos == [] and c.byes == 0
    assert (d0 / ".pending-77").exists()
    assert executor.Journal(executor.JOURNAL).seen(77)["ev"] == "start"


def test_second_daemon_refused_while_first_serves(tmp_path):
    """m3: 같은 프로세스에서 데몬 둘 — 첫째가 도는 동안 둘째는 `EXIT_LOCKED`, 첫째는 그대로 돈다."""
    c1 = FakeClient()
    d1 = executor.Daemon(_conf(tmp_path), client=c1)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("rc", d1.serve()), daemon=True)
    t.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not c1.beats:
        time.sleep(0.01)
    c2 = FakeClient()
    d2 = executor.Daemon(_conf(tmp_path), client=c2)
    d2.hello = lambda: d2.stop(9) or False
    assert d2.serve() == executor.EXIT_LOCKED and c2.hellos == []
    d1.stop()
    t.join(5)
    assert out.get("rc") == 0 and c1.byes == 1


def test_daemon_lock_released_after_serve(tmp_path):
    """잠금은 serve 가 끝나면 풀린다 — 같은 프로세스에서 다시 띄워도(유닛 재기동) 선다."""
    c = FakeClient()
    d = executor.Daemon(_conf(tmp_path), client=c)
    assert _serve_until(d, lambda: c.beats) == 0
    c2 = FakeClient()
    d2 = executor.Daemon(_conf(tmp_path), client=c2)
    assert _serve_until(d2, lambda: c2.beats) == 0 and c2.hellos
