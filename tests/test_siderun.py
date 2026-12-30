"""`bin/side-run` 의 핵심 쪽(`siderun`, 이슈 #20731) — 구동기 고르기, Claude 로 한 번 더, 종료 코드, 보고 파일, Claude 일꾼.

API 일꾼은 가짜 구동기에 `work` 를 붙여 대신하고, Claude 일꾼은 가짜 실행 파일을 진짜 프로세스로 띄운다."""
import http.server
import json
import os
import stat
import subprocess
import sys
import textwrap
import threading
import time

import pytest

import config
import defaults
import driver
import helpers
import issues
import settings_page
import siderun
import tracker
import wdhome

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SID = "11111111-2222-3333-4444-555555555555"
IDENTITY = ("CLAUDE_CODE_SESSION_ID", "CLAUDE_JOB_DIR", "CLAUDECODE", "CLAUDE_CODE_MESSAGING_TOKEN", "WATCHDOG_TOKEN",
            "WATCHDOG_BATCH_JOB", "ESQ_CTX_BUDGET")


def _set(**kw):
    conn = tracker.connect()
    try:
        for key, value in kw.items():
            defaults.put(conn, key.replace("__", "."), value)
    finally:
        conn.close()


@pytest.fixture
def api(monkeypatch, tmp_path):
    """가짜 구동기에 붙인 `work`. `api.gives` 가 답이고 `api.calls` 에 받은 것이 쌓인다."""
    d = helpers.fake_driver(monkeypatch, tmp_path)
    d.calls, d.gives = [], driver.Worked(0, "API 보고", ["api/aaaaaaaa/x"], "", SID)

    def work(role, prompt, **kw):
        d.calls.append((role, prompt, kw))
        if isinstance(d.gives, Exception):
            raise d.gives
        return d.gives
    monkeypatch.setattr(d, "work", work, raising=False)
    _set(driver__on="both")
    return d


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """가짜 `claude` — 받은 인자, 표준 입력, 환경을 적고 `body` 를 돈다. `claude.seen()` 이 마지막 부름, 없으면 None."""
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path / "wdhome"))
    seen, exe = tmp_path / "seen.json", tmp_path / "claude"

    class Fake:
        def body(self, code):
            exe.write_text(f"#!{sys.executable}\n" + textwrap.dedent(f"""\
                import json, os, subprocess, sys, time
                text = sys.stdin.read()
                with open({str(seen)!r}, "w") as f:
                    json.dump(dict(argv=sys.argv[1:], text=text, env=dict(os.environ), cwd=os.getcwd()), f)
                def say(result, **kw):
                    print(json.dumps(dict(type="result", is_error=False, result=result) | kw))
                """) + textwrap.dedent(code))
            exe.chmod(0o755)

        def seen(self):
            return json.loads(seen.read_text()) if seen.exists() else None
    fake = Fake()
    fake.body("say('Claude 보고')")
    monkeypatch.setattr(config, "CLAUDE_BIN", str(exe))
    monkeypatch.setattr(siderun, "POPEN", lambda *a, **kw: subprocess.Popen(*a, **kw))
    return fake


@pytest.fixture
def repo(tmp_path):
    d = tmp_path / "repo"
    d.mkdir()
    for cmd in (["init", "-q", "-b", "main"], ["config", "user.email", "t@t"], ["config", "user.name", "t"],
                ["commit", "-q", "--allow-empty", "-m", "처음"]):
        subprocess.run(["git", "-C", str(d), *cmd], check=True)
    return d


@pytest.fixture
def run(repo, tmp_path, capsys):
    """`run(*옵션)` → (종료 코드, JSON, stderr)."""
    ask = tmp_path / "ask.md"
    ask.write_text("할 일", encoding="utf-8")

    def go(*more, role="impl"):
        capsys.readouterr()
        rc = siderun.main([role, str(repo), str(ask), *more])
        out, err = capsys.readouterr()
        lines = out.splitlines()
        assert len(lines) == 1, out
        got = json.loads(lines[0])
        assert got["rc"] == rc and set(got) == {"rc", "driver", "model", "report", "branches", "note", "tried"}
        return rc, got, err
    return go


# ------------------------------------------------- 고르기

@pytest.mark.parametrize("sets, more, want", [
    ({}, (), "claude"),
    ({"driver__default": "api"}, (), "api"),
    ({"driver__role__impl": "api"}, (), "api"),
    ({"driver__role__review": "api"}, (), "claude"),                              # 다른 역할의 설정이다
    ({"driver__default": "api", "driver__role__impl": "claude"}, (), "claude"),
    ({"driver__role__impl": "claude"}, ("--model", "fake-big"), "api"),
    ({"driver__role__impl": "api"}, ("--model", "opus"), "claude"),
    ({"driver__default": "api"}, ("--model", "haiku"), "claude"),                 # 세션은 안 받지만 일꾼은 받는 모델
    ({}, ("--model", "opus", "--driver", "api"), "api"),
    ({"driver__role__impl": "api"}, ("--driver", "claude"), "claude"),
    ({"driver__on": "claude", "driver__role__impl": "api"}, (), "claude"),        # 하나만 켰으면 켠 것이다
    ({"driver__on": "api", "driver__role__impl": "claude"}, (), "api"),
])
def test_choice(api, claude, run, sets, more, want):
    _set(**sets)
    rc, got, _err = run(*more)
    assert (rc, got["driver"], got["tried"]) == (0, want, [])
    assert bool(api.calls) == (want == "api") and bool(claude.seen()) == (want == "claude")


@pytest.mark.parametrize("on, more", [("claude", ("--driver", "api")), ("api", ("--driver", "claude")),
                                      ("claude", ("--model", "fake-big")), ("api", ("--model", "opus"))])
def test_a_driver_that_is_off_is_refused(api, claude, run, on, more):
    _set(driver__on=on)
    rc, got, err = run(*more)
    assert rc == 3 and got["note"] and got["note"] in err and got["report"] == ""
    assert not api.calls and claude.seen() is None


def test_missing_plugin_is_refused_not_moved(claude, run):
    _set(driver__on="both", driver__role__impl="api")
    rc, got, _err = run()
    assert rc == 3 and "API" in got["note"] and claude.seen() is None


# ------------------------------------------------- API 일꾼

def test_api_worker_gets_the_job(api, claude, run, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    rc, got, _err = run("--model", "fake-big", "--sec", "90")
    (role, prompt, kw), = api.calls
    assert (role, prompt) == ("impl", "할 일")
    assert (kw["model"], kw["sec"], kw["caller"], kw["base"]) == ("fake-big", 90, SID, None) and kw["cwd"].endswith("/repo")
    assert (rc, got["model"], got["branches"]) == (0, "fake-big", ["api/aaaaaaaa/x"])
    with open(got["report"], encoding="utf-8") as f:
        assert f.read() == "API 보고"


def test_review_returns_no_branches(api, claude, run):
    _rc, got, _err = run("--driver", "api", role="review")
    assert api.calls[0][0] == "review" and got["branches"] == []


@pytest.mark.parametrize("more, own, want, said", [
    ((), ("fake-big", ""), "fake-big", ""),
    (("--model", "fake-small"), ("fake-big", ""), "fake-small", ""),
    ((), ("", "하위 일꾼 모델 「x/y」 을 지금 못 쓴다"), "fake-small", "x/y"),
])
def test_a_worker_without_a_model_asks_the_driver(api, claude, run, monkeypatch, more, own, want, said):
    monkeypatch.setattr(api, "worker_model", lambda: own, raising=False)
    _rc, got, _err = run("--driver", "api", *more)
    assert api.calls[0][2]["model"] == got["model"] == want and said in got["note"] and ("기본 모델" in got["note"]) == bool(said)


@pytest.mark.parametrize("rc1", [1, 3])
def test_bad_end_is_done_again_by_claude(api, claude, run, rc1):
    _set(driver__role__impl="api")
    api.gives = driver.Worked(rc1, "", ["api/aaaaaaaa/x"], "서버가 답하지 않는다", "")
    rc, got, err = run("--model", "fake-big")
    assert (rc, got["driver"], got["model"]) == (0, "claude", "sonnet")
    assert got["tried"] == [{"driver": "api", "why": "서버가 답하지 않는다"}] and "서버가 답하지 않는다" in err
    assert "api/aaaaaaaa/x" in got["note"]                   # 앞 일꾼이 남긴 커밋을 잃지 않는다


@pytest.mark.parametrize("gives, sets, more", [
    (driver.Worked(0, "됐다"), {}, ()),
    (driver.Worked(4, "", (), "시한이 지났다"), {}, ()),
    (driver.Worked(1, "", (), "졌다"), {}, ("--driver", "api")),
    (driver.Worked(3, "", (), "자리가 없다"), {"driver__on": "api"}, ()),
])
def test_not_done_again(api, claude, run, gives, sets, more):
    _set(**{"driver__default": "api", **sets})
    api.gives = gives
    rc, got, _err = run(*more)
    assert (rc, got["driver"], got["tried"]) == (gives.rc, "api", []) and claude.seen() is None and len(api.calls) == 1


@pytest.mark.parametrize("gives, rc, word", [
    (RuntimeError("부서짐"), 1, "부서짐"),                     # 던지면 진 것이다
    (driver.Worked(0, " "), 1, "빈"),                         # 답이 비면 마친 것이 아니다
    (driver.Worked(7, "x"), 1, "7"),
    (None, 1, "답"),
])
def test_a_driver_that_breaks_the_contract(api, claude, run, gives, rc, word):
    api.gives = gives
    got_rc, got, _err = run("--driver", "api")
    assert got_rc == rc and word in got["note"]


def test_a_driver_without_workers(claude, run, monkeypatch, tmp_path):
    helpers.fake_driver(monkeypatch, tmp_path)
    _set(driver__on="both", driver__role__impl="api")
    rc, got, _err = run("--driver", "api")
    assert rc == 3 and "일꾼" in got["note"]
    rc, got, _err = run()
    assert rc == 0 and got["driver"] == "claude" and "일꾼" in got["tried"][0]["why"]


def test_resting_server_goes_to_claude(api, claude, run, monkeypatch):
    m = api.models()
    monkeypatch.setattr(api, "models", lambda: m._replace(refused={"fake-small": "서버가 쉰다"}))
    _set(driver__default="api")
    rc, got, _err = run()
    assert rc == 0 and got["driver"] == "claude" and "서버가 쉰다" in got["tried"][0]["why"] and not api.calls


def test_uncommitted_changes_are_told(api, claude, run, repo):
    rc, got, err = run("--driver", "api")
    assert "커밋" not in got["note"] + err
    (repo / "new.txt").write_text("x")
    rc, got, err = run("--driver", "api")
    assert rc == 0 and "커밋 안 된" in got["note"] and "커밋 안 된" in err
    _rc, got, _err = run("--driver", "claude")               # 같은 폴더에서 도니 다 보인다
    assert "커밋 안 된" not in got["note"]


# ------------------------------------------------- Claude 일꾼

def test_claude_worker_command(claude, run, monkeypatch, repo):
    for k in IDENTITY:
        monkeypatch.setenv(k, "부른-세션")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/acct")
    rc, got, _err = run()
    s = claude.seen()
    a = s["argv"]
    assert rc == 0 and a[0] == "-p" and a[a.index("--model") + 1] == got["model"] == "sonnet"
    assert s["text"].endswith("할 일") and not any("할 일" in x for x in a)
    assert s["cwd"] == str(repo) and s["env"]["CLAUDE_CONFIG_DIR"] == "/acct" and s["env"]["WATCHDOG_HOME"] == wdhome.root()
    assert not [k for k in IDENTITY if k in s["env"]]
    assert "--disallowedTools" not in a and "--dangerously-skip-permissions" not in a and "--permission-mode" not in a


def test_claude_model_and_effort_follow_the_subagent_settings(claude, run):
    _set(subagent__model_default="opus", subagent__effort_default="high", subagent__model_review="inherit")
    assert run()[1]["model"] == "opus"
    a = claude.seen()["argv"]
    assert a[a.index("--effort") + 1] == "high"
    assert run(role="review")[1]["model"] == "sonnet"        # 「채우지 않음」
    assert "--effort" not in claude.seen()["argv"]
    assert run("--model", "haiku")[1]["model"] == "haiku"


def test_claude_reviewer_cannot_write(claude, run):
    run(role="review")
    s = claude.seen()
    a = s["argv"]
    assert {"Write", "Edit", "NotebookEdit"} <= set(a[a.index("--disallowedTools") + 1].split(","))
    assert "고치지 않는다" in s["text"]


def test_claude_permissions_follow_the_calling_session(claude, run, conn, monkeypatch):
    _set(launch__skip_perms="1")
    run()
    assert "--dangerously-skip-permissions" in claude.seen()["argv"]
    iid = tracker.create(conn, "이슈", size="M")
    tracker.add_session(conn, iid, "lbl", SID, SID[:8], skip_perms=0)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)        # 묻는 세션이 안 묻는 일꾼을 띄우지 못한다
    run()
    assert "--dangerously-skip-permissions" not in claude.seen()["argv"]
    tracker.add_session(conn, iid, "lbl2", SID[::-1], SID[::-1][:8], skip_perms=0, perm_mode="plan")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID[::-1])
    run()
    a = claude.seen()["argv"]
    assert a[a.index("--permission-mode") + 1] == "plan"


@pytest.mark.parametrize("code, word", [
    ("say('한도를 다 썼다', is_error=True)", "한도를 다 썼다"),
    ("say('')", "빈"),
    ("print('엉뚱한 글')", "못 읽"),
    ("sys.stderr.write('모르는 옵션'); sys.exit(1)", "모르는 옵션"),
])
def test_claude_worker_that_ends_badly(claude, run, code, word):
    claude.body(code)
    rc, got, _err = run()
    assert rc == 1 and word in got["note"] and got["tried"] == []


def test_claude_that_cannot_start_is_refused(claude, run, monkeypatch):
    monkeypatch.setattr(config, "CLAUDE_BIN", "/없는/claude")
    rc, got, _err = run()
    assert rc == 3 and got["note"] and got["report"] == ""


def _gone(pid):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            with open(f"/proc/{pid}/stat") as f:
                if f.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except FileNotFoundError:
            return True
        time.sleep(0.05)
    return False


CHILD = "p = subprocess.Popen(['sleep', '300']); open('../child', 'w').write(str(p.pid)); "


def test_time_limit_ends_the_whole_group(claude, run, repo):
    claude.body(CHILD + "time.sleep(300)")
    rc, got, _err = run("--sec", "2")
    assert rc == 4 and "2초" in got["note"]
    assert _gone(int((repo.parent / "child").read_text()))


def test_what_the_worker_left_running_is_ended(claude, run, repo):
    """남긴 자식이 출력을 쥐고 있어도 기다리지 않는다."""
    claude.body(CHILD + "say('됐다')")
    rc, _got, _err = run("--sec", "60")
    assert rc == 0 and _gone(int((repo.parent / "child").read_text()))


def test_claude_branch_with_new_commits(claude, run, repo):
    assert run()[1]["branches"] == []
    claude.body("subprocess.run(['git', 'commit', '-q', '--allow-empty', '-m', '새로']); say('됐다')")
    assert run()[1]["branches"] == ["main"]
    assert run(role="review")[1]["branches"] == []


def test_real_claude_is_never_started_in_tests(claude, run, monkeypatch):
    """대역을 안 넣으면 던진다. 막이가 새도 진짜 것이 안 뜨게 실행 파일은 가짜로 둔다."""
    monkeypatch.setattr(siderun, "POPEN", None)
    with pytest.raises(RuntimeError, match="진짜 claude"):
        run()
    assert claude.seen() is None


# ------------------------------------------------- 보고 파일

def test_report_file(claude, run, tmp_path):
    old, new = (tmp_path / "wdhome" / "side-run" / n for n in ("old.md", "new.md"))
    old.parent.mkdir(parents=True)
    for p, days in ((old, 15), (new, 13)):
        p.write_text("x")
        os.utime(p, (time.time() - days * 86400,) * 2)
    _rc, got, _err = run()
    assert os.path.dirname(got["report"]) == str(old.parent)
    assert stat.S_IMODE(os.stat(got["report"]).st_mode) == 0o600
    assert open(got["report"], encoding="utf-8").read() == "Claude 보고"
    assert not old.exists() and new.exists()


def test_report_at_a_named_place(claude, run, tmp_path):
    at = tmp_path / "r.md"
    at.write_text("옛 보고")
    at.chmod(0o644)
    _rc, got, _err = run("--report", str(at))
    assert got["report"] == str(at) and at.read_text() == "Claude 보고" and stat.S_IMODE(at.stat().st_mode) == 0o600


# ------------------------------------------------- 부르는 꼴

@pytest.mark.parametrize("argv", [
    [], ["impl"], ["write", "{repo}", "{ask}"], ["impl", "{repo}/none", "{ask}"], ["impl", "{repo}", "{repo}/none"],
    ["impl", "{repo}", "{empty}"], ["impl", "{repo}", "{ask}", "--sec", "0"], ["impl", "{repo}", "{ask}", "--sec", "7201"],
    ["impl", "{repo}", "{ask}", "--driver", "gpt"], ["impl", "{repo}", "{ask}", "--model", "없는모델"],
    ["impl", "{repo}", "{ask}", "--report", "{repo}/none/r.md"],
])
def test_usage(claude, repo, tmp_path, capsys, argv):
    (tmp_path / "ask").write_text("할 일")
    (tmp_path / "empty").write_text(" \n")
    argv = [a.format(repo=repo, ask=tmp_path / "ask", empty=tmp_path / "empty") for a in argv]
    assert siderun.main(argv) == 2
    out, err = capsys.readouterr()
    assert out == "" and err and claude.seen() is None


def test_prompt_from_stdin(claude, repo, monkeypatch, capsys):
    import io
    monkeypatch.setattr(sys, "stdin", io.StringIO("표준 입력의 일"))
    assert siderun.main(["impl", str(repo), "-"]) == 0
    assert claude.seen()["text"].endswith("표준 입력의 일")


def _cli(*argv, **env):
    return subprocess.run([sys.executable, os.path.join(ROOT, "bin", "side-run"), *argv], capture_output=True, text=True,
                          timeout=60, env={**os.environ, **env})


# ------------------------------------------------- API 세션의 상자 안

class Relay:
    """상자의 중계 대신 답하는 서버. `gives` 는 `GET` 마다 차례로 줄 (코드, 답)이고 마지막 것은 되풀이한다."""

    def __init__(self):
        self.asked, self.post = [], (200, {"id": "0011aabb"})
        self.gives = [(200, {"id": "0011aabb", "state": "running"}), (200, END)]
        relay = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _any(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                relay.asked.append((self.command, self.path, self.headers.get("Content-Type"), body.decode()))
                code, got = relay.post if self.command == "POST" else relay.gives.pop(0) if len(relay.gives) > 1 else relay.gives[0]
                if code == 0:
                    return
                got = got.encode() if isinstance(got, str) else json.dumps(got).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(got)))
                self.end_headers()
                self.wfile.write(got)
            do_GET = do_POST = _any
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()


END = {"id": "0011aabb", "state": "done", "rc": 0, "driver": "api", "model": "lab/small", "branches": ["api/22222222/feat"], "note": "알릴 것",
       "tried": [], "text": "상자의 보고", "bundle": "/run/wd/side/0011aabb.bundle"}


@pytest.fixture
def box(repo, monkeypatch, claude):
    """상자 안의 환경. 핵심의 DB 와 Claude 에는 손대면 안 된다."""
    r = Relay()
    for k, v in (("WATCHDOG_DRIVER", "api"), ("WATCHDOG_CLONE", str(repo)), ("WATCHDOG_OPS", r.base), ("WATCHDOG_TOKEN", "box")):
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(siderun, "POLL_SEC", 0.02)
    monkeypatch.setattr(siderun, "MUTE_SEC", 0.3)
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("상자에는 관제소의 DB 가 없다"))
    yield r
    r.srv.shutdown()
    r.srv.server_close()
    assert claude.seen() is None


def test_in_a_box_the_relay_runs_it(box, run, repo):
    rc, got, err = run("--model", "lab/small", "--sec", "90", role="impl")
    (how, path, ctype, body), *looks = box.asked
    assert (how, path, ctype) == ("POST", "/side-run", "application/json")
    assert json.loads(body) == {"role": "impl", "prompt": "할 일", "sec": 90, "model": "lab/small"}
    assert [x[:2] for x in looks] == [("GET", "/side-run/0011aabb")] * 2
    assert (rc, got["driver"], got["model"], got["branches"], got["tried"]) == (0, "api", "lab/small", ["api/22222222/feat"], [])
    with open(got["report"], encoding="utf-8") as f:
        assert f.read() == "상자의 보고"
    line = "git fetch /run/wd/side/0011aabb.bundle 'refs/heads/api/*:refs/remotes/side/*'"
    assert line in err and line in got["note"] and "side/22222222/feat" in err and got["note"].startswith("알릴 것")


def test_in_a_box_uncommitted_work_is_said_and_no_bundle_says_no_line(box, run, repo):
    (repo / "loose").write_text("x")
    box.gives = [(200, {**END, "branches": [], "bundle": "", "note": ""})]
    rc, got, err = run()
    assert rc == 0 and "커밋 안 된" in got["note"] and "커밋 안 된" in err and "git fetch" not in err
    assert "model" not in json.loads(box.asked[0][3])


@pytest.mark.parametrize("post, rc, why", [((409, "일꾼이 아직 돈다"), 3, "아직 돈다"), ((403, "일꾼은 관제소를 부를 수 없다"), 3, "부를 수 없다"),
                                           ((503, "끝나는 중이다"), 3, "끝나는 중"), ((400, "모르는 모델이다"), 2, "모르는 모델"), ((0, ""), 3, "닿지 못했다")])
def test_in_a_box_a_refusal_is_told(box, run, repo, tmp_path, capsys, post, rc, why):
    box.post = post
    assert siderun.main(["impl", str(repo), str(tmp_path / "ask.md")]) == rc
    out, err = capsys.readouterr()
    assert why in err and (out == "" if rc == 2 else json.loads(out)["report"] == "") and len(box.asked) == 1


def test_in_a_box_a_short_silence_is_waited_out(box, run):
    box.gives = [(0, ""), (503, "겹쳤다"), (200, {"id": "0011aabb", "state": "running"}), (0, ""), (200, END)]
    assert run()[0] == 0
    box.gives = [(0, "")]
    rc, got, _err = run()
    assert rc == 1 and "못 들었다" in got["note"]
    box.gives = [(404, "모르는 일이다")]
    rc, got, _err = run()
    assert rc == 1 and "모르는 일이다" in got["note"] and got["branches"] == []


def test_in_a_box_only_the_clone_and_only_the_api(box, run, repo, tmp_path, capsys, monkeypatch):
    rc, got, _err = run("--driver", "claude")
    assert rc == 3 and "API 일꾼" in got["note"] and got["driver"] == "claude"
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(tmp_path / "other")], check=True)
    for at in (str(tmp_path / "other"), str(tmp_path)):
        assert siderun.main(["impl", at, str(tmp_path / "ask.md")]) == 2
        assert str(repo) in capsys.readouterr().err
    (repo / "sub").mkdir()
    assert siderun.main(["impl", str(repo / "sub"), str(tmp_path / "ask.md"), "--driver", "api"]) == 0
    capsys.readouterr()
    monkeypatch.setenv("WATCHDOG_CLONE", "")
    n = len(box.asked)
    rc, got, _err = run()
    assert rc == 3 and "저장소" in got["note"] and len(box.asked) == n


def test_in_a_box_the_command_itself(box, repo, tmp_path):
    box.gives = [(200, {**END, "text": "\ud800 보고"})]
    (tmp_path / "ask").write_text("할 일")
    r = _cli("review", str(repo), str(tmp_path / "ask"), WATCHDOG_HOME=str(tmp_path / "h"))
    got = json.loads(r.stdout)
    assert r.returncode == 0 and got["branches"] == [] and got["report"].startswith(str(tmp_path / "h" / "side-run")), r.stderr
    with open(got["report"], encoding="utf-8") as f:
        assert f.read() == "? 보고"


def test_a_worker_cannot_start_another(claude, run, monkeypatch):
    run()
    assert claude.seen()["env"][siderun.MARK] == "1"
    monkeypatch.setenv(siderun.MARK, "1")
    rc, got, _err = run()
    assert rc == 3 and "일꾼" in got["note"]


def test_help():
    r = _cli("--help")
    assert r.returncode == 0 and "side-run <impl|review>" in r.stdout


def test_killed_command_takes_its_worker_along(claude, repo, tmp_path):
    """부른 쪽이 `side-run` 을 끊으면 일꾼도 끝난다 — 시험 막이를 비키려고 제 프로세스에서 `cli` 를 부른다."""
    claude.body(CHILD + "time.sleep(300)")
    (tmp_path / "ask").write_text("할 일")
    code = ("import subprocess, sys, config, siderun; config.CLAUDE_BIN = sys.argv.pop(1);"
            "siderun.POPEN = lambda *a, **k: subprocess.Popen(*a, **k); siderun.cli(sys.argv[1:])")
    p = subprocess.Popen([sys.executable, "-c", code, str(tmp_path / "claude"), "impl", str(repo), str(tmp_path / "ask")],
                         env={**os.environ, "PYTHONPATH": ROOT, "WATCHDOG_TRACKER_DB": tracker.DB_PATH})
    child, end = tmp_path / "child", time.monotonic() + 60
    while not (child.exists() and child.read_text()) and time.monotonic() < end:
        time.sleep(0.05)
    p.terminate()
    assert p.wait(30) == 128 + 15 and _gone(int(child.read_text()))


# ------------------------------------------------- 설정과 세션에게 하는 말

def test_settings_show_only_with_two_drivers(api):
    page = settings_page.render_page("T")
    assert 'name="driver_role_impl"' in page and 'name="driver_role_review"' in page


def test_console_without_the_plugin_never_names_the_roles():
    page = settings_page.render_page("T")
    assert "driver_role" not in page and "driver.role" not in page


def _issue(conn):
    return tracker.create(conn, "이슈", size="M")


def test_guide_only_for_claude_sessions_where_api_is_on(api, conn):
    iid = _issue(conn)
    assert "{wd_bin}/side-run" in issues._side_run_line(conn, iid, "do", "opus", "")
    assert issues._side_run_line(conn, iid, "do", "fake-big", "") == ""         # API 세션은 상자 안이다
    assert issues._side_run_line(conn, iid, "probe", "opus", "") == ""
    assert issues._side_run_line(conn, iid, "do", "opus", "lg") == ""           # 다른 PC 에는 관제소의 설정이 없다
    for on in ("claude", "api"):
        _set(driver__on=on)
        assert issues._side_run_line(conn, iid, "do", "opus", "") == ""


def test_guide_needs_the_plugin(conn):
    iid = _issue(conn)
    assert issues._side_run_line(conn, iid, "do", "opus", "") == ""
    _set(driver__on="both")
    assert issues._side_run_line(conn, iid, "do", "opus", "") == ""
