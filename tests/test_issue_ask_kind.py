"""#20794 Task 2 — `issue-ask --kind`: 정하는 길로 보내고, 옛 콘솔과 끊긴 연결에서는 「정했다」를 말하지 않는다."""
import http.server
import importlib.machinery
import importlib.util
import os
import threading
import urllib.parse

import pytest

import console
import issues
import tracker
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok-20794"


def _load():
    loader = importlib.machinery.SourceFileLoader("issue_ask_kind", os.path.join(WD, "bin", "issue-ask"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


CLI = _load()
CARD = ["--title", "줄 간격", "--goal", "목록을 읽기 쉽게 한다", "--bg", "목록이 빽빽해 한 화면에서 훑기 어렵다",
        "--opt", "좁게 => 한 화면에 더 선다", "--opt", "넓게 => 읽기 편하다", "--pick", "2", "--why", "눈이 덜 아프다"]
REGISTER = ["--register", "--size", "S", "--spots", "1", "--impact", "드물게 순서를 잘못 읽는다", "--basis", "추정"]


class Fake:
    """`replies` 는 경로 끝 → 상태 코드, `None` 이면 답 없이 끊는다. 받은 POST 를 `posts` 에 (경로, 폼)으로 남긴다."""

    def __init__(self, **replies):
        self.replies, self.posts = replies, []
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                form = urllib.parse.parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
                fake.posts.append((self.path, {k: v[0] for k, v in form.items()}))
                tail = self.path.rsplit("/", 1)[1]
                code = fake.replies.get(tail, 200)
                if code is None:
                    self.close_connection = True
                    return
                body = ("물었다 7.1: 꺼져 있다 — 답을 기다려라" if tail == "settle" and code == 200 else "").encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)

    def __enter__(self):
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        return self

    def __exit__(self, *exc):
        self.srv.shutdown()
        self.srv.server_close()

    def paths(self):
        return [p for p, _f in self.posts]


@pytest.fixture
def env(monkeypatch):
    def at(base):
        monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
        monkeypatch.setenv("WATCHDOG_OPS", base)
        monkeypatch.delenv("WATCHDOG_LINK", raising=False)
    return at


def _ask(*args, iid=7):
    CLI.main(["issue-ask", str(iid), *args])


def test_kind_goes_to_settle(env, capsys):
    with Fake() as f:
        env(f.base)
        _ask(*CARD, "--kind", "screen")
    assert f.paths() == ["/issues/7/settle"]
    assert f.posts[0][1]["kind"] == "screen" and f.posts[0][1]["text"].startswith(tracker.DECISION_PREFIX)
    assert capsys.readouterr().out.splitlines()[0] == "물었다 7.1: 꺼져 있다 — 답을 기다려라"


def test_without_kind_goes_to_log_as_before(env, capsys):
    with Fake() as f:
        env(f.base)
        _ask(*CARD)
    assert f.paths() == ["/issues/7/log"]
    assert capsys.readouterr().out.startswith("asked #7")


@pytest.mark.parametrize("extra", [[], ["--wait"]])
def test_register_goes_as_outside(env, extra):
    with Fake() as f:
        env(f.base)
        _ask(*CARD, *REGISTER, *extra)
    assert f.paths() == ["/issues/7/settle"] and f.posts[0][1]["kind"] == "outside"


def test_notes_go_first_after_the_check(env):
    with Fake() as f:
        env(f.base)
        _ask(*CARD, "--kind", "fork", "--note", "만들 것은 간격뿐이다")
    assert f.paths() == ["/issues/7/log/check", "/issues/7/log", "/issues/7/settle"]
    assert f.posts[0][1]["kind"] == "fork"


SHORT = ["--short", "어느 사이트인가요?"]
APPROVE = ["--approve", "design", "--bg", "설계서를 썼다"]


@pytest.mark.parametrize("args,word", [
    ([*CARD, "--kind", "fork", "--wait"], "--wait"),
    ([*SHORT, "--kind", "screen"], "--short"),
    ([*APPROVE, "--kind", "fork"], "--approve"),
    ([*CARD, *REGISTER, "--kind", "outside"], "--register"),
    ([*CARD, "--kind", "nope"], "fork·outside·launch·screen·method"),
    ([*CARD, "--kind", ""], "fork·outside·launch·screen·method"),
])
def test_kind_with_wait_short_or_approve_is_refused(env, args, word):
    with Fake() as f:
        env(f.base)
        with pytest.raises(SystemExit) as e:
            _ask(*args)
    assert isinstance(e.value.code, str) and word in e.value.code and "--kind" in e.value.code   # rc=1 과 고칠 말
    assert f.posts == []


def test_secret_card_with_kind_is_refused_before_posting(env):
    opts = [x for lb in (tracker.SECRET_PUT_LABEL, tracker.SECRET_NO_LABEL) for x in ("--opt", lb.replace(" — ", " => ", 1))]
    with Fake() as f:
        env(f.base)
        with pytest.raises(SystemExit) as e:
            _ask(*CARD[:6], *opts, "--pick", "1", "--why", "필요하다", "--kind", "fork")
    assert "issue-secret" in e.value.code and f.posts == []


def test_old_console_falls_back(env, capsys):
    with Fake(settle=404) as f:
        env(f.base)
        _ask(*CARD, "--kind", "fork")
    assert f.paths() == ["/issues/7/settle", "/issues/7/log"]
    assert f.posts[1][1]["text"] == f.posts[0][1]["text"]
    out = capsys.readouterr().out
    assert out.startswith("물었다 #7: ") and "답을 기다려라" in out.splitlines()[0] and "정했다" not in out


@pytest.mark.parametrize("code", [400, 403, 422, 500, None])
def test_dropped_connection_or_failure_never_says_settled(env, capsys, code):
    with Fake(settle=code) as f:
        env(f.base)
        with pytest.raises(SystemExit) as e:
            _ask(*CARD, "--kind", "fork")
    assert e.value.code not in (0, None)
    out = capsys.readouterr()
    assert "정했다" not in out.out + out.err + str(e.value.code)
    assert f.paths() == ["/issues/7/settle"]          # 404 만 `/log` 로 다시 올린다


def test_settles_through_the_real_console(conn, origin_bound, env, monkeypatch, capsys):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(issues, "_launch_agents", lambda: origin_bound.agents)
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", origin_bound.sid + "-2222")
    with LiveConsole() as lc:
        env(lc.base)
        _ask(*CARD, "--kind", "fork", iid=origin_bound.iid)
    assert capsys.readouterr().out.splitlines()[0].startswith(f"정했다 {origin_bound.iid}.1: 2) 넓게 — ")


def test_prints_the_second_line_for_a_settled_register(conn, origin_bound, env, monkeypatch, capsys):
    """판 밖 등록을 정했으면 할 일(`issue-dispose … --settled`)까지 찍는다."""
    tracker.setting_set(conn, "settle.outside", "1")
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(issues, "_launch_agents", lambda: origin_bound.agents)
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *a: None)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", origin_bound.sid + "-2222")
    with LiveConsole() as lc:
        env(lc.base)
        _ask("--title", "단추 색", "--goal", "목록을 읽기 쉽게 한다", "--bg", "단추 색이 화면마다 다르다", *REGISTER,
             "--opt", "등록만 => 이슈로 남긴다", "--opt", "기록만 남긴다 => 이슈를 안 만든다", "--pick", "1", "--why", "급하지 않다",
             iid=origin_bound.iid)
    first, step, _link = capsys.readouterr().out.splitlines()
    assert first.startswith(f"정했다 {origin_bound.iid}.1: 1) 등록만 — ")
    assert step.startswith("다음: ") and "/issue-dispose " in step and step.endswith(f"--settled {origin_bound.iid}.1")
