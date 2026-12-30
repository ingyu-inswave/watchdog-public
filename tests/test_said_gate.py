"""#20836 — 처리를 안 남긴 사람 말을 막는 자리: 턴 끝 훅(`hooks/said-gate.py`)과 그 조회, 닫기, 조수의 저절로 남기기, 설정을 켠 때.
사람 글은 모두 지어낸 글이다."""
import http.server
import json
import os
import shlex
import subprocess
import sys
import threading
import urllib.parse

import pytest

import console
import coord
import defaults
import dispatch
import issues
import preflight
import said
import sessguard
import team_fixture
import teamapply
import teamschema
import teamset
import teamsync
import tracker
from helpers import LiveConsole, capture_notes, new_issue

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(WD, "claude-plugin", "hooks", "said-gate.py")
TOKEN = "tok-20836"
SID = "0f0e0d0c-1111-4222-8333-944455556666"
BG = SID[:8]
OTHER = "1a2b3c4d-1111-4222-8333-944455556666"
OLD = "2026-01-01T00:00:00"


@pytest.fixture(autouse=True)
def _setup(monkeypatch, conn):
    capture_notes(monkeypatch)
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    tracker.setting_set(conn, said.SINCE, OLD)
    tracker.clear_src()
    yield
    tracker.clear_src()


def _chat(conn, iid, n=1, text="글자를 키워 줘", sid=SID, at=""):
    mid = f"c{n:08x}"
    tracker.add_session_chat(conn, iid, sid, mid, "socket", text, ())
    if at:
        conn.execute("UPDATE issue_session_chat SET created=? WHERE mid=?", (at, mid))
        conn.commit()
    return mid


def _sess(conn, iid, sid=SID, origin="launch", at="2026-02-01T00:00:00"):
    if origin in ("launch", "repair"):
        tracker.add_session(conn, iid, "x", claude_sid=sid, bg_id=sid[:8], origin=origin, at=at)
    else:
        tracker.attach_session(conn, iid, sid[:8], {"sid": sid, "name": "x", "started": at}, origin=origin)


def _said(conn, iid, mid):
    said.mark(conn, iid, mid, "그대로", line="지금 한다")


# ---- 훅 ----

class Fake:
    """가짜 관제소 — `bare` 를 낸다. `code` 가 200 이 아니면 그 상태로, `raw` 가 있으면 그 글자를 그대로 낸다."""

    def __init__(self, *words, code=200, raw=None, issue=7):
        self.seen, self.words = [], list(words)
        fake = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                fake.seen.append(self.path)
                obj = {"issue": issue, "bare": [{"mid": m, "head": h, "issue": issue} for m, h in fake.words]}
                data = (json.dumps(obj) if raw is None else raw).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.srv.shutdown()
        self.srv.server_close()


@pytest.fixture
def box(tmp_path):
    (tmp_path / "jobs" / BG).mkdir(parents=True)
    (tmp_path / "home").mkdir()
    return tmp_path


def _hook(box, base, env=(), **data):
    e = {k: v for k, v in os.environ.items() if k != "CLAUDE_JOB_DIR"}
    e.update(HOME=str(box / "home"), WATCHDOG_TREE=WD, WATCHDOG_TOKEN=TOKEN, WATCHDOG_OPS=base,
             CLAUDE_JOB_DIR=str(box / "jobs" / BG), WATCHDOG_SESSION_CTL=str(box / "ctl"))
    e.update(env)
    d = {"hook_event_name": "Stop", "session_id": SID, "prompt_id": "p1", "stop_hook_active": False, "last_assistant_message": "끝났다", **data}
    p = subprocess.run([sys.executable, HOOK], input=json.dumps(d), env=e, capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stderr) == (0, "")
    return json.loads(p.stdout) if p.stdout else None


def test_each_word_is_shown_once(box):
    with Fake(("c00000001", "글자를 키워 줘"), ("dec-12", "반만 해라")) as f:
        out = _hook(box, f.base)
        assert out["decision"] == "block" and f.seen == [f"/api/session/{BG}/said"]
        r = out["reason"]
        assert "issue #7, message c00000001: 글자를 키워 줘" in r and "issue #7, message dec-12: 반만 해라" in r
        assert os.path.join(WD, "bin", "issue-said") in r and all(a in r for a in said.ACTS)
        assert (box / "ctl" / SID / "said").read_text(encoding="utf-8").split() == ["c00000001", "dec-12"]
        assert _hook(box, f.base, stop_hook_active=True) is None          # 제가 되돌린 턴의 끝
        assert _hook(box, f.base, prompt_id="p2") is None
        f.words.append(("c00000002", "하나 더"))
        r = _hook(box, f.base, stop_hook_active=True)["reason"]           # 다른 훅이 이은 턴이어도 새 말은 보인다
        assert "c00000002" in r and "c00000001" not in r and "dec-12" not in r
        assert _hook(box, f.base) is None


def test_waiting_for_background_work_does_not_excuse_it(box):
    with Fake(("c00000001", "글")) as f:
        assert _hook(box, f.base, background_tasks=[{"id": "b1", "status": "running"}])["decision"] == "block"
        assert _hook(box, f.base, background_tasks=[{"id": "b1", "status": "running"}]) is None


def test_other_sessions_are_not_even_asked_about(box):
    with Fake(("c00000001", "글")) as f:
        assert _hook(box, f.base, env={"CLAUDE_JOB_DIR": ""}) is None      # 사람이 앉은 터미널
        assert _hook(box, f.base, agent_id="a1") is None                   # subagent
        assert _hook(box, f.base, session_id=OTHER) is None                # 백그라운드 세션이 부른 `claude -p`
        assert _hook(box, f.base, session_id="../밖") is None
        assert _hook(box, f.base, env={"WATCHDOG_TREE": ""}) is None
        assert f.seen == []


@pytest.mark.parametrize("kw", [
    {"code": 404, "raw": '{"error": "잘못된 경로"}'}, {"code": 500}, {"code": 403}, {"raw": "<html>"}, {"raw": "[]"}, {"raw": "null"},
    {"raw": '{"issue": 7}'}, {"raw": '{"issue": 7, "bare": null}'}, {"raw": '{"issue": 7, "bare": ["c1"]}'},
    {"raw": '{"issue": null, "bare": [{"mid": "c1"}]}'}, {"raw": '{"issue": 7, "bare": [{"mid": 3}]}'},
    {"raw": '{"issue": null, "bare": []}'}, {"raw": '{"issue": 7, "bare": []}'}])
def test_bad_answers_never_hold_the_session(box, kw):
    with Fake(("c00000001", "글"), **kw) as f:
        assert _hook(box, f.base) is None and f.seen
        assert not (box / "ctl").exists()


def test_unreachable_console_or_unusable_mark_never_holds(box):
    assert _hook(box, "http://127.0.0.1:9") is None
    p = subprocess.run([sys.executable, HOOK], input="{깨진", env=dict(os.environ, CLAUDE_JOB_DIR=str(box / "jobs" / BG)),
                       capture_output=True, text=True, timeout=30)
    assert (p.returncode, p.stdout, p.stderr) == (0, "", "")
    with Fake(("c00000001", "글")) as f:
        (box / "ctl" / SID / "said").mkdir(parents=True)        # 있는데 못 읽는다 — 이미 보였는지 모른다
        assert _hook(box, f.base) is None
        (box / "ctl" / SID / "said").rmdir()
        (box / "ctl" / SID).rmdir()
        (box / "ctl").rmdir()
        (box / "ctl").write_text("디렉터리가 아니다", encoding="utf-8")
        assert _hook(box, f.base) is None


def test_slow_console_is_given_up_on(box):
    """훅의 시한(3초)이 hooks.json 의 시한(10초)보다 먼저 온다."""
    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            done.wait(20)

        def log_message(self, *a):
            pass
    done, srv = threading.Event(), http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
    try:
        assert _hook(box, "http://127.0.0.1:%d" % srv.server_address[1]) is None
    finally:
        done.set()
        srv.shutdown()
        srv.server_close()


def test_hook_with_the_real_console(box, conn):
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid)
    one, two, three = (_chat(conn, iid, n, f"부탁 {n}") for n in (1, 2, 3))
    _said(conn, iid, one)
    with LiveConsole() as lc:
        r = _hook(box, lc.base)["reason"]
        assert one not in r and f"issue #{iid}, message {two}: 부탁 2" in r and three in r
        env = dict(os.environ, HOME=str(box / "home"), WATCHDOG_TOKEN=TOKEN, WATCHDOG_OPS=lc.base)
        p = subprocess.run([sys.executable, os.path.join(WD, "bin", "issue-said"), str(iid), two, "그대로", "지금 한다"], env=env,
                           capture_output=True, text=True, timeout=60)
        assert p.returncode == 0, p.stderr
        assert _hook(box, lc.base) is None
        four = _chat(conn, iid, 4, "부탁 4")
        r = _hook(box, lc.base)["reason"]
        assert four in r and three not in r


# ---- 조회 ----

def _bare(bg=BG):
    code, text = issues.handle_session_said_api(bg)
    assert code == 200
    got = json.loads(text)
    return got["issue"], [w["mid"] for w in got["bare"]]


def test_route(conn):
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid)
    mid = _chat(conn, iid, text="가" * 50)
    with LiveConsole() as lc:
        status, _h, text = lc.request("GET", f"/api/session/{BG}/said", {"X-Watchdog-Token": TOKEN})
        assert (status, json.loads(text)) == (200, {"issue": iid, "bare": [{"mid": mid, "head": "가" * 40 + "…", "issue": iid}]})
        assert lc.request("GET", f"/api/session/{BG}/said", {})[0] == 403
        assert json.loads(lc.request("GET", "/api/session/%2e%2e/said", {"X-Watchdog-Token": TOKEN})[2]) == {"issue": None, "bare": []}


def test_nothing_for_chats_unbound_sessions_and_a_closed_gate(conn):
    assert _bare() == (None, [])
    chat = new_issue(conn, "잡담", kind=tracker.CHAT_KIND)
    _sess(conn, chat)
    _chat(conn, chat)
    assert _bare() == (None, [])
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid, OTHER)
    _chat(conn, iid, 2, sid=OTHER)
    assert _bare(OTHER[:8]) == (iid, ["c00000002"])
    defaults.put(conn, said.GATE, "0")
    assert _bare(OTHER[:8]) == (None, [])


def test_only_the_newest_generation_answers_for_the_issue(conn):
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid)
    old = _chat(conn, iid, 1, at="2026-02-02T00:00:00")
    assert _bare() == (iid, [old])
    _sess(conn, iid, OTHER, "inherit", at="2026-02-03T00:00:00")
    assert _bare() == (iid, []) and _bare(OTHER[:8]) == (iid, [old])
    late = _chat(conn, iid, 2, at="2026-02-04T00:00:00")                    # 사람이 앞 세대를 깨워 바로 말했다
    assert _bare() == (iid, [late])


@pytest.mark.parametrize("origin", ["repair", "attach", "commit"])
def test_helpers_answer_only_for_what_was_typed_to_them(conn, origin):
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid)
    word = _chat(conn, iid, 1)
    _sess(conn, iid, OTHER, origin, at="2026-02-03T00:00:00")               # 나중에 붙어도 이슈의 말은 일하는 세션 몫이다
    assert _bare() == (iid, [word])
    assert _bare(OTHER[:8])[1] == []
    aside = _chat(conn, iid, 2, sid=OTHER)
    assert _bare() == (iid, [word])
    assert _bare(OTHER[:8])[1] == ([] if origin == "commit" else [aside])   # 우연히 붙은 이슈뿐인 세션은 이슈가 없는 것과 같다


def test_repair_line_is_not_a_generation(conn):
    iid, third = new_issue(conn, "재는 이슈"), "2b3c4d5e-1111-4222-8333-944455556666"
    _sess(conn, iid)
    word = _chat(conn, iid, 1)
    _sess(conn, iid, OTHER, "repair", at="2026-02-03T00:00:00")
    _sess(conn, iid, third, "inherit", at="2026-02-04T00:00:00")            # 수리 세션이 이어달리기했다
    lid = tracker.lease_add(conn, iid, "relay", OTHER[:8], third[:8])
    tracker.lease_mark(conn, lid, "closed_at")
    assert _bare() == (iid, [word]) and _bare(third[:8]) == (iid, [])


def test_attached_session_works_alone(conn):
    """띄운 세션이 없으면 붙인 세션이 일하는 세션이다 — 나중에 붙은 하나다."""
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid, SID, "attach")
    did = tracker.add_decision(conn, iid, title="줄 간격", body="", options=["좁게", "넓게"])
    tracker.answer_decision(conn, did, answer="반만 해라", by="user")
    assert _bare() == (iid, [f"dec-{did}"])
    _sess(conn, iid, OTHER, "attach", at="2026-02-03T00:00:00")
    assert _bare() == (iid, []) and _bare(OTHER[:8]) == (iid, [f"dec-{did}"])


def test_a_leaving_generation_is_let_go(conn):
    iid = new_issue(conn, "재는 이슈")
    _sess(conn, iid)
    word = _chat(conn, iid)
    lid = tracker.lease_add(conn, iid, "relay", BG, "")                     # 새 세대가 아직 안 적혔다
    assert _bare() == (iid, [])
    tracker.lease_mark(conn, lid, "closed_at")
    assert _bare() == (iid, [word])
    conn.execute("INSERT INTO work(kind, state, executor_id, issue_id, payload, created, updated) VALUES('stop', 'queued', '', ?, ?, ?, '')",
                 (iid, json.dumps({"bg_id": BG}), OLD))
    conn.commit()
    assert _bare() == (iid, [])


def test_several_issues_and_the_open_one_leads(conn):
    done, iid = new_issue(conn, "끝난 이슈"), new_issue(conn, "재는 이슈")
    _sess(conn, done)
    _sess(conn, iid, SID, "attach")
    a, b = _chat(conn, done, 1), _chat(conn, iid, 2)
    tracker.update(conn, done, state="done", end_kind="완료")
    assert _bare() == (iid, [a, b])


def test_coordination_issue_belongs_to_the_slot(conn):
    iid = new_issue(conn, "조정할 일", tags=coord.COORD_TAG)
    _sess(conn, iid, SID, "attach")
    _sess(conn, iid, OTHER, "attach", at="2026-01-02T00:00:00")
    word = _chat(conn, iid, at="2026-02-02T00:00:00")
    tracker.coord_slot_set(conn, OTHER, OTHER[:8], 2)
    assert _bare() == (iid, []) and _bare(OTHER[:8]) == (iid, [word])


# ---- 닫기 ----

def _close(iid):
    return issues.handle_close_api(iid, "다 했다", no_report="작다", end="완료")


def test_close_needs_every_word_answered_for(conn):
    iid = new_issue(conn, "재는 이슈")
    a, b = _chat(conn, iid, 1, "가" * 60), _chat(conn, iid, 2)
    code, text = _close(iid)
    assert code == 409 and f"{a} {'가' * 40}…" in text and b in text and f"issue-said {iid} " in text and all(x in text for x in said.ACTS)
    assert tracker.get(conn, iid)["state"] != "done" and tracker.logs(conn, iid) == []
    _said(conn, iid, a)
    _said(conn, iid, b)
    assert _close(iid)[0] == 200
    _chat(conn, iid, 3)
    assert _close(iid)[0] == 200                    # 이미 끝난 이슈의 다시 닫기


def test_close_refusal_fits_the_cli(conn):
    """거절문이 `bin/issue-close` 의 상한에서 잘리면 명령부터 사라진다."""
    iid = new_issue(conn, "재는 이슈")
    for n in range(1, 30):
        _chat(conn, iid, n, "가나다라마바사 " * 9)
    code, text = _close(iid)
    assert code == 409 and len(text) < 2000 and "외 21건" in text


def test_close_passes_when_off_or_unmeasured(conn, monkeypatch, capsys):
    a, b = new_issue(conn, "하나"), new_issue(conn, "둘")
    _chat(conn, a, 1)
    _chat(conn, b, 2)
    with monkeypatch.context() as m:
        m.setattr(said, "asks", lambda *_a: 1 / 0)
        assert _close(a)[0] == 200 and "못 쟀다" in capsys.readouterr().err
    defaults.put(conn, said.GATE, "0")
    assert _close(b)[0] == 200


def test_reinterpreting_session_can_still_close(conn):
    """재해석 세션은 `issue-said` 를 칠 허가가 없다 — 발사문이 시킨 닫기 명령 그대로 지나야 한다."""
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid)
    tracker.add_log(conn, iid, "[재해석] 재해석 세션 발사")          # `_launch_reinterpret` 가 남기는 줄
    close = issues._redo_cmds(tracker.get(conn, iid), "/tmp/x.md")[1]
    args = shlex.split(close)
    why, end = args[args.index("--no-report") + 1], args[args.index("--end") + 1]
    assert issues.handle_close_api(iid, args[2], no_report=why, end="완료")[0] == 409
    assert issues.handle_close_api(iid, args[2], no_report=why, end=end)[0] == 200


def test_a_person_closes_on_the_page(conn):
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid)
    issues.handle_state(iid, {"state": ["done"], "back": ["/"]})
    assert tracker.get(conn, iid)["state"] == "done"


# ---- 조수 ----

@pytest.fixture
def sec(conn):
    return new_issue(conn, "조수", tags="조수")


def _acts(conn, iid):
    return [(m["mid"], m["act"], m["line"]) for m in said.marks(conn, iid)]


def _post(lc, path, form, mid, src):
    h = {"X-Watchdog-Token": TOKEN, "X-Watchdog-Src": f"cli:{src}", "X-Watchdog-Src-Mid": mid,
         "Content-Type": "application/x-www-form-urlencoded"}
    status, _h, text = lc.request("POST", path, h, urllib.parse.urlencode({**form, "token": TOKEN}).encode())
    assert status in (200, 302, 303), text


def test_secretary_handing_over_is_recorded(conn, sec, monkeypatch):
    monkeypatch.setattr(sessguard, "proc_start", {}.get)
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    monkeypatch.setattr(dispatch, "run_claude", lambda prompt, seq, **kw: ("nm", 0, "backgrounded · def45678"))
    target = new_issue(conn, "받는 이슈")
    a, b, c, d = (_chat(conn, sec, n) for n in (1, 2, 3, 4))
    said.mark(conn, sec, d, "요청아님")
    with LiveConsole() as lc:
        _post(lc, "/issues/new", {"title": "맡긴 일", "back": "/", "req": "none", "tags": "repo:claude"}, a, "issue-new")
        _post(lc, f"/issues/{target}/session", {"skip_perms": "1", "notify": "1"}, b, "issue-launch")
        _post(lc, f"/issues/{target}/log", {"text": "전한 말"}, c, "issue-log")
        _post(lc, f"/issues/{target}/log", {"text": "전한 말 둘"}, d, "issue-log")
    [new] = conn.execute("SELECT id FROM issue WHERE title='맡긴 일'").fetchone()
    assert _acts(conn, sec) == [(d, "요청아님", ""), (a, "그대로", f"#{new} 에 맡김"), (b, "그대로", f"#{target} 에 맡김"),
                                (c, "그대로", f"#{target} 에 맡김")]


def test_only_handing_over_counts(conn, sec):
    iid, target = new_issue(conn, "보통 이슈"), new_issue(conn, "받는 이슈")
    mine, word = _chat(conn, iid, 1), _chat(conn, sec, 2)
    tracker.set_src_mid(mine)
    issues.handle_log(target, {"text": ["보통 이슈의 말"]})
    tracker.set_src_mid(word)
    issues.handle_log(sec, {"text": ["제 이슈에 적은 줄"]})
    issues.handle_log(target, {"text": [f"{tracker.DECISION_PREFIX} 무엇을 할까 — 1) 가 / 2) 나"]})
    assert _acts(conn, iid) == _acts(conn, sec) == []


def test_failed_record_does_not_fail_the_command(conn, sec, monkeypatch, capsys):
    target = new_issue(conn, "받는 이슈")
    tracker.set_src_mid(_chat(conn, sec))
    monkeypatch.setattr(said, "_put", lambda *a, **kw: 1 / 0)
    code, _b, loc = issues.handle_log(target, {"text": ["전한 말"]})
    assert loc and [r["text"] for r in tracker.logs(conn, target)] == ["전한 말"] and "못 남겼다" in capsys.readouterr().err


# ---- 설정 ----

def _since(conn):
    return tracker.setting_get(conn, said.SINCE)


def test_turning_it_on_starts_counting_then(conn):
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid, at="2026-02-02T00:00:00")
    defaults.put(conn, said.GATE, "1")                  # 켜진 것을 다시 저장
    defaults.follow_team(conn, said.GATE)
    assert _since(conn) == OLD and said.bare(conn, iid)
    defaults.put(conn, said.GATE, "0")
    assert _since(conn) == OLD
    defaults.put(conn, said.GATE, "1")
    assert _since(conn) > "2026-02-02" and said.bare(conn, iid) == []
    for on in (lambda: defaults.follow_team(conn, said.GATE), lambda: defaults.put(conn, said.GATE, "1")):
        defaults.put(conn, said.GATE, "0")
        tracker.setting_set(conn, said.SINCE, OLD)
        on()
        assert _since(conn) != OLD
    defaults.put(conn, "launch.pace", "low")            # 다른 칸은 상관없다
    tracker.setting_set(conn, said.SINCE, OLD)
    defaults.put(conn, "launch.pace", "high")
    assert _since(conn) == OLD


def test_the_team_turning_it_on_counts_too(conn):
    team_fixture.joined(conn)
    tracker.setting_set(conn, teamset.HEAD_KEY, "0")
    ctx = teamapply.Ctx(ranges={k: tuple(v) for k, v in team_fixture.RANGES.items()}, me="bob", after=[], seen=None)
    seq = iter(range(1, 99))

    def team(op="upsert", value="0", mode="lock"):
        n = next(seq)
        row = {"key": said.GATE, "value": value, "mode": mode, "by": "alice", "updated": "2026-12-30T09:00:00"}
        with teamschema.applying(conn, "t"):
            teamapply.apply(conn, {"seq": n, "tx": n, "at": "2026-12-30T09:00:00", "by": "alice", "via": "console",
                                   "entity": "console_setting", "op": op, "id": said.GATE, "issue_id": None, "fields": [], "data": row}, ctx)

    def turned_on(how):
        team()
        assert not defaults.get(conn, said.GATE) and _since(conn) == OLD
        how()
        got = _since(conn) != OLD
        tracker.setting_set(conn, said.SINCE, OLD)
        return got and defaults.get(conn, said.GATE)
    assert turned_on(lambda: team("delete"))                                    # 잠금을 풀었다
    assert turned_on(lambda: team(value="1", mode="default"))
    assert turned_on(lambda: teamset.forget(conn))                              # 팀을 떠났다
    tracker.setting_set(conn, teamset.HEAD_KEY, "0")
    assert turned_on(lambda: teamset.swap(conn, {}, 200))                       # 다시 받았더니 없다
    tracker.setting_set(conn, teamset.HEAD_KEY, "0")
    assert turned_on(lambda: teamsync._set_many(conn, [], prefix="team.srv."))  # 새 팀에 합류했다
    tracker.setting_set(conn, teamset.HEAD_KEY, "0")
    team(value="1")
    team(value="1", mode="default")
    assert _since(conn) == OLD                                                  # 켜진 채 방식만 바뀌었다


# ---- 화면 검토 뒤 고친 것 ----

def test_reason_puts_the_unread_exception_first(box):
    """40자만 본 말은 적지 않는다는 예외가 목록과 명령보다 앞에 선다. 옮겨 온 말은 이슈 로그에서 읽는다."""
    with Fake(("c0000000a", "글자를 키워 줘")) as srv:
        text = _hook(box, srv.base)["reason"]
    first = text.split("- issue #7")[0]
    assert "do not record it from the excerpt" in first and "next turn" in first
    assert f"{WD}/bin/fetch /issues/<issue> --out <file>" in first and "in that file" in first
    assert text.index("next turn") < text.index("- issue #7") < text.index(f"{WD}/bin/issue-said")


def test_reason_names_the_title_limit_and_the_asked_back_form(box):
    """진짜 세션의 첫 시도가 제목 폭에서 422 였고, 결정 카드로 되물은 말은 미룸으로 적혀 폰이 두 번 울렸다."""
    with Fake(("c0000000a", "글자를 키워 줘")) as srv:
        text = _hook(box, srv.base)["reason"]
    kept = next(x for x in text.splitlines() if x.startswith("- Did it"))
    assert "그대로" in kept and "<issue>.<seq> 로 물었다" in kept and "decision card" in kept
    assert "one-line notification title" in text and "22 Korean characters" in text


@pytest.mark.parametrize("mode", [None, 0o644, 0o755])
def test_hook_is_silent_when_the_tree_cannot_record(box, mode):
    """플러그인이 트리보다 새로우면 `issue-said` 가 없다 — 칠 수 없는 명령을 시키며 막지 않는다."""
    tree = box / "tree"
    (tree / "bin").mkdir(parents=True)
    (tree / "bin" / "watchdog").write_text("#!/bin/sh\n")      # 트리로 인정받는 최소(`wdtree._is_tree`)
    for name in os.listdir(WD):
        if name != "bin":
            os.symlink(os.path.join(WD, name), tree / name)
    if mode is not None:
        (tree / "bin" / "issue-said").write_text("#!/bin/sh\n")
        (tree / "bin" / "issue-said").chmod(mode)
    with Fake(("c0000000a", "글자를 키워 줘")) as srv:
        out = _hook(box, srv.base, env={"WATCHDOG_TREE": str(tree)})
    assert (out is not None) == (mode == 0o755)                  # 0o755 는 대조 — 같은 가짜 트리에서 되돌린다
    assert (box / "ctl" / SID / "said").exists() == (mode == 0o755)


def test_typed_reinterpret_reason_does_not_skip_the_gate(conn):
    """사유 글은 아무나 칠 수 있다 — 발사 기록(`[재해석]`)이 있는 이슈만 지나간다."""
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid)
    assert issues.handle_close_api(iid, "닫는다", no_report=issues.REDO_WHY, end="인계")[0] == 409
