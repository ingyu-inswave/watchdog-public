"""짝 기록(이슈 #20161 판 2) — 사람 글 하나 때문에 한 일에 그 글의 번호(`src_mid`)를 남긴다.

콘솔은 `X-Watchdog-Src-Mid` 를 `do_POST` 한 곳에서 심고(`tracker.set_src_mid`), 새 이슈·인계 후속·기록 줄·띄우기·
답 알림을 만드는 핸들러가 그 값을 명시 인자로 넘긴다. 꼴 밖 값은 조용히 버리고 일은 그대로 한다(400 금지).
헤더 글자는 시험 파일에 적어도 된다 — 손글씨 헤더 그물(`tests/test_cli_src_headers.py`)은 `bin/` 만 본다.
"""
import json
import re
import urllib.parse

import pytest

import console
import dispatch
import issues
import preflight
import sessguard
import tracker
from helpers import LiveConsole

MID = "c0123abcd"
HDR = "X-Watchdog-Src-Mid"


@pytest.fixture(autouse=True)
def _clean_src(monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    monkeypatch.delenv("WATCHDOG_BATCH_JOB", raising=False)
    tracker.clear_src()
    yield
    tracker.clear_src()


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c


def _post(c, path, form=None, *, mid=None, src="cli:issue-log", raw=None):
    """(상태, Location, 본문) — 폼이면 토큰을 본문에도 싣는다(폼 라우트), 헤더에도 싣는다(API 라우트)."""
    headers = {"X-Watchdog-Token": "tok", "X-Watchdog-Src": src}
    if mid is not None:
        headers[HDR] = mid
    if raw is not None:
        body = raw.encode("utf-8")
        headers["Content-Type"] = "text/plain; charset=utf-8"
    else:
        body = urllib.parse.urlencode(dict(form or {}, token="tok")).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    status, h, text = c.request("POST", path, headers, body)
    return status, h.get("location", ""), text


def _q(sql, *args):
    conn = tracker.connect()
    try:
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def _issue(title="있던 이슈"):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="M")
    finally:
        conn.close()


def _new_form(title):
    # 묶이지 않은 세션의 issue-new 는 요건·저장소를 묻는다(이슈 #1556·#2005) — 짝 기록만 재므로 둘 다 준다.
    return {"title": title, "back": "/", "req": "none", "tags": "repo:claude"}


def test_issue_new_route_stores_src_mid(live):
    status, _loc, _t = _post(live, "/issues/new", _new_form("글 때문에 만든 이슈"), mid=MID, src="cli:issue-new")
    assert status in (200, 302)
    assert _q("SELECT src_mid FROM issue WHERE title=?", "글 때문에 만든 이슈") == [(MID,)]


def test_issue_log_route_stores_src_mid(live):
    iid = _issue()
    status, _loc, _t = _post(live, f"/issues/{iid}/log", {"text": "같은 이슈로 묶음"}, mid="dec-42")
    assert status in (200, 302)
    assert _q("SELECT src_mid FROM issue_log WHERE issue_id=? AND text=?", iid, "같은 이슈로 묶음") == [("dec-42",)]


def test_handoff_marks_child_only(live):
    parent = _issue("부모")
    status, _loc, text = _post(live, f"/issues/{parent}/handoff?" + urllib.parse.urlencode(
        {"title": "잔여", "launch": "0"}), raw="잔여 본문", mid=MID, src="cli:issue-followup")
    assert status == 200, text
    child = int(re.search(r"followup #(\d+)", text).group(1))
    assert _q("SELECT src_mid FROM issue WHERE id=?", child) == [(MID,)]
    parent_lines = _q("SELECT text, src_mid FROM issue_log WHERE issue_id=?", parent)
    assert parent_lines and all(m == "" for _t, m in parent_lines)
    assert _q("SELECT src_mid FROM issue WHERE id=?", parent) == [("",)]


@pytest.fixture
def fake_launch(monkeypatch):
    """발사 길 대역 — 산 세션 없음·프리플라이트 통과·`run_claude` 는 `backgrounded · def45678` 을 낸다."""
    calls = []
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))

    def run(prompt, seq, **kw):
        calls.append(seq)
        return "nm", 0, "backgrounded · def45678"
    monkeypatch.setattr(dispatch, "run_claude", run)
    return calls


def _req_lines(iid):
    return _q("SELECT text, src_mid FROM issue_log WHERE issue_id=? AND text LIKE ?", iid,
              issues.LAUNCH_REQ_HEAD + "%")


def test_launch_writes_one_request_line(live, fake_launch):
    iid = _issue("띄울 이슈")
    status, _loc, text = _post(live, f"/issues/{iid}/session", {"skip_perms": "1", "notify": "1"},
                               mid=MID, src="cli:issue-launch")
    assert status in (301, 302, 303), text
    assert len(fake_launch) == 1
    assert _req_lines(iid) == [(f"{issues.LAUNCH_REQ_HEAD} 대화 {MID}", MID)]


def test_launch_without_header_writes_no_request_line(live, fake_launch):
    iid = _issue("그냥 띄울 이슈")
    status, _loc, text = _post(live, f"/issues/{iid}/session", {"skip_perms": "1", "notify": "1"},
                               src="cli:issue-launch")
    assert status in (301, 302, 303), text
    assert len(fake_launch) == 1
    assert _req_lines(iid) == []


def test_notify_refs_carry_src_mid(live):
    status, _loc, text = _post(live, "/api/notify", {"title": "답했다", "body": "본문"}, mid=MID, src="cli:notify")
    assert status == 200, text
    (refs,), = _q("SELECT refs FROM notification WHERE title=?", "답했다")
    assert json.loads(refs) == {"src_mid": MID}


def test_notify_without_header_has_no_refs(live):
    assert _post(live, "/api/notify", {"title": "그냥 알림"}, src="cli:notify")[0] == 200
    assert _q("SELECT refs FROM notification WHERE title=?", "그냥 알림") == [("",)]


@pytest.mark.parametrize("bad", ["hello", "c0123abcde", "C0123ABCD", "dec-", ""])
def test_bad_mid_header_is_dropped_not_refused(live, bad):
    title = f"꼴 밖 {bad!r}"
    status, _loc, _t = _post(live, "/issues/new", _new_form(title), mid=bad, src="cli:issue-new")
    assert status in (200, 302)
    assert _q("SELECT src_mid FROM issue WHERE title=?", title) == [("",)]


def test_no_header_leaves_thread_clean(live):
    _post(live, "/issues/new", _new_form("헤더 있음"), mid=MID, src="cli:issue-new")
    _post(live, "/issues/new", _new_form("헤더 없음"), src="cli:issue-new")
    assert _q("SELECT src_mid FROM issue WHERE title=?", "헤더 없음") == [("",)]


def test_do_post_plants_and_clears_the_mid():
    """요청 층 — 심은 값은 라우트 안에서 보이고 요청이 끝나면(오류여도) 지워진다."""
    h = console.Handler.__new__(console.Handler)
    h.headers = {HDR: f"  {MID} "}
    h.path = "/issues/new"
    seen = []

    def boom():
        seen.append(tracker.src_mid_now())
        raise RuntimeError("라우트가 터졌다")
    h._do_post = boom
    with pytest.raises(RuntimeError):
        h.do_POST()
    assert seen == [MID]
    assert tracker.src_mid_now() == ""


# ── CLI 의 --src-mid(작업 3) ─────────────────────────────────────────────────

import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import config  # noqa: E402

BIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin")


def test_split_src_mid():
    assert config.split_src_mid(["7", "--src-mid", MID, "글"]) == (["7", "글"], MID, "")
    assert config.split_src_mid(["7", "글", "--src-mid", "dec-12"]) == (["7", "글"], "dec-12", "")
    assert config.split_src_mid(["7", "글"]) == (["7", "글"], "", "")
    for bad in (["7", "--src-mid"], ["7", "--src-mid", "hello"], ["7", "--src-mid", "c0123abcde"],
                ["--src-mid", MID, "--src-mid", MID]):
        rest, mid, err = config.split_src_mid(bad)
        assert (rest, mid) == (bad, "") and "--src-mid" in err
    # 값 자리(`--body --src-mid` 의 둘째)는 떼지 않는다
    assert config.split_src_mid(["제목", "--body", "--src-mid"], ("--body",)) == (
        ["제목", "--body", "--src-mid"], "", "")


@pytest.mark.parametrize("argv", [
    ["issue-new", "제목", "--size", "S", "--src-mid", "hello"],
    ["issue-followup", "7", "잔여", "--src-mid", "hello"],
    ["issue-log", "7", "글", "--src-mid", "hello"],
    ["issue-launch", "7", "--src-mid", "hello"],
])
def test_cli_rejects_bad_mid(argv):
    """서버 없이 파싱에서 끝난다 — 닿을 주소를 막아 두고(닫힌 포트) 토큰도 비운다."""
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="")
    p = subprocess.run([sys.executable, os.path.join(BIN, argv[0])] + argv[1:], capture_output=True,
                       text=True, env=env, timeout=60)
    assert p.returncode != 0
    assert "--src-mid" in p.stderr and "관제소에 닿지" not in p.stderr


def _load_notify():
    path = os.path.join(BIN, "notify")
    spec = importlib.util.spec_from_loader("bin_notify_20161", importlib.machinery.SourceFileLoader(
        "bin_notify_20161", path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_notify_bad_mid_still_sends_without_it(monkeypatch, capsys):
    """`bin/notify` 는 종료 코드가 늘 0 이다(알림 실패가 세션을 막지 않는다) — 꼴 밖 번호는 stderr 한 줄로 알리고
    번호 없이 보낸다. 꼴에 맞으면 콘솔 요청과 로컬 대체 길 둘 다 그 번호를 싣는다."""
    mod = _load_notify()
    sent = []
    monkeypatch.setattr(mod, "_post_console", lambda a, src=None: sent.append(("console", a.src_mid)) or False)
    monkeypatch.setattr(mod, "_emit_local", lambda a: sent.append(("local", a.src_mid)))
    monkeypatch.setattr(config, "cli_token", lambda: ("tok", "http://127.0.0.1:9"))
    assert mod.main(["notify", "답했다", "--src-mid", "hello"]) == 0
    assert sent == [("console", ""), ("local", "")]
    assert "--src-mid" in capsys.readouterr().err
    sent.clear()
    assert mod.main(["notify", "답했다", "--src-mid", MID]) == 0
    assert sent == [("console", MID), ("local", MID)]


def test_notify_local_fallback_carries_refs(monkeypatch):
    mod = _load_notify()
    import notify
    got = {}
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: got.update(kw))

    class A:
        kind, issue, title, body, url, prio, src_mid = "", None, "답", "", "", 3, MID
    mod._emit_local(A)
    assert got["refs"] == {"src_mid": MID}
    A.src_mid = ""
    mod._emit_local(A)
    assert got["refs"] is None
