"""콘솔에 단 비밀값 문(이슈 #20765) — 모든 POST 가 저장되기 앞에서 `secretgate.scan` 을 지난다. 견본 값은 모두 조각을 이어 짓는 가짜다."""
import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.parse

import pytest

import auth
import batch
import config
import console
import issue_file
import issues
import launchmode
import notify
import permask
import plainchat
import secretgate
import selfcheck
import teampromote
import tooldoor
import tooltoken
import tracker
from helpers import LiveConsole, capture_notes, relay_request

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok-for-test"
VALUE = "demo-" + "1234"
PW_LINE = "pw" + "d: " + VALUE
BAD = "첫 줄\n" + PW_LINE
FORM = "application/x-www-form-urlencoded"
FORM_CT = {"Content-Type": FORM}
JSON = {"Accept": "application/json"}
HDR = {"X-Watchdog-Token": TOKEN}
OVER = "비밀값 검사를 사람이 넘겼다 — "


@pytest.fixture(autouse=True)
def setup(monkeypatch):
    real = teampromote._secret_rules
    monkeypatch.setattr(teampromote, "_secret_rules", lambda values=None: real([]))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    monkeypatch.setattr(auth, "_shared_token", lambda: TOKEN)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    secretgate.reset()
    yield
    secretgate.reset()
    tracker.clear_src()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def lc():
    with LiveConsole() as c:
        yield c


@pytest.fixture
def iid(conn):
    return tracker.create(conn, "문 시험", size="S")


def form(**kv):
    return urllib.parse.urlencode({"token": TOKEN, **kv}).encode()


def multi(*parts):
    """[(칸, 글)] 또는 [(칸, 파일 이름, 바이트)] → (머리, 본문). 토큰 칸은 늘 붙는다."""
    out = b""
    for p in (("token", TOKEN), *parts):
        name = f'; filename="{p[1]}"' if len(p) == 3 else ""
        data = p[-1] if isinstance(p[-1], bytes) else p[-1].encode()
        out += f'--BnD\r\nContent-Disposition: form-data; name="{p[0]}"{name}\r\n\r\n'.encode() + data + b"\r\n"
    return {"Content-Type": "multipart/form-data; boundary=BnD"}, out + b"--BnD--\r\n"


def logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def passed_lines(conn, iid, timeout=5.0):
    """「넘겼다」 줄 — 답이 나간 뒤에 남으니 잠깐 기다린다."""
    end = time.monotonic() + timeout
    while not (got := [t for t in logs(conn, iid) if OVER in t]) and time.monotonic() < end:
        time.sleep(0.02)
    return got


def gate_of(text):
    """응답 → `secret_gate` — JSON 이든 화면 속 스크립트든."""
    m = re.search(r'<script type="application/json" id="wd-secret-gate">(.*?)</script>', text, re.S)
    return json.loads(m[1] if m else text)["secret_gate"]


def stored(needle=VALUE):
    """DB 와 첨부 폴더, 감사 로그에 그 글자가 든 파일."""
    files = [*glob.glob(tracker.DB_PATH + "*"), console.OPS_LOG,
             *glob.glob(os.path.join(issue_file.FILES_DIR, "**"), recursive=True)]
    out = []
    for f in files:
        if os.path.isfile(f):
            with open(f, "rb") as fh:
                if needle.encode() in fh.read():
                    out.append(os.path.basename(f))
    return out


def _decision(conn, iid):
    return tracker.add_decision(conn, iid, title="고를 것", body="b", options=["가", "나"])


# ── 자리마다 ──────────────────────────────────────────────────────────

def _cases(conn, iid):
    """(이름, 길, 머리, 글 → 본문)."""
    did = _decision(conn, iid)
    tracker.project_create(conn, "gate-key", "문 시험 프로젝트")
    mark = {"path": "/issues", "title": "이슈"}
    return {
        "log": (f"/issues/{iid}/log", FORM_CT, lambda t: form(text=t)),
        "body": (f"/issues/{iid}", FORM_CT, lambda t: form(title="제목", body=t, state="open")),
        "new": ("/issues/new", FORM_CT, lambda t: form(title="새 이슈", body=t, size="S")),
        "new-multi": ("/issues/new", *_m(lambda t: [("title", "새 이슈"), ("body", t), ("fmt", "json")])),
        "answer": (f"/decisions/{did}/answer", FORM_CT, lambda t: form(option="1", text=t)),
        "chat": (f"/issues/{iid}/sessionchat", *_m(lambda t: [("text", t)])),
        "talk": ("/talk/new", *_m(lambda t: [("text", t)])),
        "file": (f"/issues/{iid}/file", *_m(lambda t: [("file", "memo.txt", t.encode())])),
        "mark": ("/inbox/mark", FORM_CT, lambda t: form(payload=json.dumps({**mark, "memo": t}))),
        "brief": ("/projects/gate-key/brief", HDR, lambda t: t.encode()),
        "run": ("/claude-run", FORM_CT, lambda t: form(prompt=t)),
        "api": (f"/api/issues/{iid}", {**HDR, **FORM_CT}, lambda t: urllib.parse.urlencode({"body": t}).encode()),
    }


def _m(parts):
    return {"Content-Type": "multipart/form-data; boundary=BnD"}, lambda t: multi(*parts(t))[1]


NAMES = ("log", "body", "new", "new-multi", "answer", "chat", "talk", "file", "mark", "brief", "run", "api")


@pytest.mark.parametrize("name", NAMES)
def test_every_place_is_stopped_and_clean_text_passes(lc, conn, iid, name, monkeypatch, capfd):
    monkeypatch.setattr(plainchat, "handle_new", lambda f, fs: (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"}))
    monkeypatch.setattr(console, "sessionchat_send", lambda i, f, fs: (200, {"ok": True}))
    monkeypatch.setattr(console, "handle_claude_run", lambda t, p: (200, "떴다"))
    path, head, body = _cases(conn, iid)[name]
    code, h, text = lc.request("POST", path, head, body(BAD))
    assert code == 422 and VALUE not in text
    if h["content-type"].startswith("text/plain"):          # 명령만 쓰는 길
        assert name == "brief" and "2번째 줄" in text
    else:
        assert gate_of(text)["hits"][0]["kind"] == "비밀번호" and gate_of(text)["hits"][0]["line"] == 2
    assert stored() == []
    out = capfd.readouterr()
    assert VALUE not in out.out + out.err

    code = lc.request("POST", path, head, body("걸릴 것이 없는 글"))[0]
    assert code < 400
    monkeypatch.setattr(console.secretgate, "scan", lambda *a: secretgate._CLEAN)      # 문이 없을 때와 같은 코드다
    if name not in ("answer", "new"):
        assert lc.request("POST", path, head, body("걸릴 것이 없는 다른 글"))[0] == code


# ── 응답 꼴 ───────────────────────────────────────────────────────────

def test_three_shapes(lc, iid):
    log = f"/issues/{iid}/log"
    code, h, page = lc.request("POST", log, FORM_CT, form(text=BAD))
    assert code == 422 and h["content-type"].startswith("text/html") and h["cache-control"] == "no-store"
    want = {"where": "글", "line": 2, "kind": "비밀번호"}
    gate = gate_of(page)
    assert gate["hits"] == [want] and gate["can"] == "make" and gate["issue"] == iid and gate["name"] == "PASSWORD"
    code, h, text = lc.request("POST", log, {**FORM_CT, **JSON}, form(text=BAD))
    assert code == 422 and h["content-type"].startswith("application/json")
    assert json.loads(text) == {"error": "비밀번호로 보이는 글이 있어 저장하지 않았다 — 글 2번째 줄. 값을 [가림] 으로 바꿔 다시 쓴다", "secret_gate": gate}
    for path in (log, f"/issues/{iid}/scope"):
        code, h, text = lc.request("POST", path, {**HDR, **FORM_CT, **config.cli_src_headers("issue-log"), **JSON}, form(text=BAD))
        assert code == 422 and h["content-type"].startswith("text/plain") and text.startswith("비밀번호로 보이는 글이 있어")
    # `/api/` 를 부르는 명령은 거절을 늘 `{"error": …}` 로 읽는다
    code, _h, text = lc.request("POST", f"/api/issues/{iid}", {**HDR, **FORM_CT, **config.cli_src_headers("issue")}, form(body=BAD))
    assert code == 422 and list(json.loads(text)) == ["error"]


def test_file_name_cannot_break_out_of_the_page(lc, iid):
    head, body = multi(("file", "<script><b>x.p12", b"\x00\x01"))
    code, _h, page = lc.request("POST", f"/issues/{iid}/file", head, body)
    assert code == 422 and "<b>x" not in page and "<script><b" not in page
    assert gate_of(page)["hits"][0]["where"] == "<script><b>x.p12" and gate_of(page)["can"] == "binary"


def test_query_text_is_scanned_and_not_logged(lc, conn, iid):
    code, _h, text = lc.request("POST", f"/issues/{iid}/close?" + urllib.parse.urlencode({"note": PW_LINE}), HDR)
    assert code == 422 and VALUE not in text and stored() == []
    assert tracker.get(conn, iid)["state"] != "done"
    with open(console.OPS_LOG, encoding="utf-8") as f:
        assert f"POST /issues/{iid}/close hdr_token=Y -> 422" in f.read()


def test_wrong_token_learns_nothing(lc, iid):
    """토큰 없이 물으면 이 PC 의 비밀값을 하나씩 맞혀 볼 수 있다 — 걸렸는지 말하지 않고 라우트의 403 이 간다."""
    bad = urllib.parse.urlencode({"token": "wrong", "text": BAD}).encode()
    ok = urllib.parse.urlencode({"token": "wrong", "text": "걸릴 것 없는 글"}).encode()
    for path in (f"/issues/{iid}/log", "/secret/check?for=/issues/1/log"):
        assert lc.request("POST", path, FORM_CT, bad)[::2] == lc.request("POST", path, FORM_CT, ok)[::2]
        assert lc.request("POST", path, FORM_CT, bad)[0] == 403


def test_wrong_token_is_not_scanned(lc, iid, monkeypatch):
    """틀린 토큰으로 큰 본문을 보내 훑기를 시키지 못한다 — 토큰을 먼저 잰다."""
    monkeypatch.setattr(console.secretgate, "scan", lambda *a: pytest.fail("토큰이 틀렸는데 훑었다"))
    bad = urllib.parse.urlencode({"token": "wrong", "text": BAD}).encode()
    for head in (FORM_CT, {**FORM_CT, "X-Watchdog-Token": "wrong"}):
        assert lc.request("POST", f"/issues/{iid}/log", head, bad)[0] == 403
    assert lc.request("POST", "/secret/check?for=/issues/1/log", FORM_CT, bad)[0] == 403
    assert stored() == []


def test_lone_surrogate_token_does_not_skip_the_scan(lc, conn, capfd):
    """JSON `token` 에 짝 없는 서로게이트가 들어도 훑기가 깨지지 않는다."""
    tracker.project_create(conn, "gate-key", "문 시험 프로젝트")
    body = json.dumps({"token": "\ud800", "text": PW_LINE}).encode()
    assert secretgate.scan("/projects/gate-key/brief", "", "application/json", body).hits
    head = {**HDR, "Content-Type": "application/json"}
    assert lc.request("POST", "/projects/gate-key/brief", head, body)[0] == 422 and stored() == []
    assert "[secretgate]" not in capfd.readouterr().err
    assert lc.request("POST", "/projects/gate-key/brief", head, json.dumps({"token": "\ud800", "text": "글"}).encode())[0] < 400


# ── 권한 요청의 거절 사유(키가 자격) ──────────────────────────────────

def _perm(conn, monkeypatch):
    capture_notes(monkeypatch)
    fields = {"session_id": "0f0e0d0c-1111-4222-8333-944455556666", "session_name": "probe", "cwd": "/tmp/w",
              "tool_name": "Bash", "tool_input": {"command": "ls"}, "watch": 1}
    rid, key, _exp, _sent = permask.open_request(conn, fields)
    return rid, key


def _deny(lc, key, reason, head=None):
    body = urllib.parse.urlencode({"decision": "deny", "reason": reason}).encode()
    return lc.request("POST", f"/perm/{key}/answer", {**FORM_CT, **(head or {})}, body)


@pytest.mark.parametrize("who", ["hand", "json", "command"])
def test_perm_reason_is_refused_without_the_write_token(lc, conn, monkeypatch, who):
    rid, key = _perm(conn, monkeypatch)
    head = {"hand": {}, "json": JSON, "command": config.cli_src_headers("x")}[who]
    code, h, page = _deny(lc, key, PW_LINE, head)
    assert code == 422 and h["content-type"].startswith("text/html")
    assert h["cache-control"] == "no-store" and "script-src 'sha256-" in h["content-security-policy"]
    assert "저장하지 않았다" in page and "까닭 1번째 줄" in page and f'href="/perm/{key}"' in page
    assert TOKEN not in page and VALUE not in page
    assert 'name="token"' not in page and "/secret/" not in page and "그대로 저장" not in page
    assert permask.get(conn, rid)["state"] == "pending" and permask.get(conn, rid)["reason"] in ("", None)
    assert stored() == []
    with open(console.OPS_LOG, encoding="utf-8") as f:
        log = f.read()
    assert key not in log and "POST /perm/<key>/answer hdr_token=N -> 422" in log


def test_perm_ordinary_reason_is_still_stored(lc, conn, monkeypatch):
    rid, key = _perm(conn, monkeypatch)
    assert _deny(lc, key, "지금은 안 된다")[0] == 200
    assert permask.get(conn, rid)["state"] == "deny" and permask.get(conn, rid)["reason"] == "지금은 안 된다"


def test_perm_dead_or_unknown_key_reveals_nothing(lc, conn, monkeypatch):
    """끝난 키와 없는 키는 걸리든 안 걸리든 같은 답이고 훑지도 않는다."""
    _rid, key = _perm(conn, monkeypatch)
    assert _deny(lc, key, "지금은 안 된다")[0] == 200
    monkeypatch.setattr(console.secretgate, "scan", lambda *a: pytest.fail("자격 없는 요청을 훑었다"))
    for k, want in ((key, 409), ("x" * 32, 404)):
        hit, ok = _deny(lc, k, PW_LINE), _deny(lc, k, "글")
        assert hit[0] == want and hit[::2] == ok[::2]
    assert lc.request("POST", "/perm/short/answer", FORM_CT, b"reason=x")[0] == 404
    assert stored() == []


def test_perm_key_check_failure_stores_nothing(lc, conn, monkeypatch):
    """키를 못 확인하면 걸린 글은 라우트의 DB 고장 답으로 돌려보낸다."""
    rid, key = _perm(conn, monkeypatch)

    def locked(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(permask, "by_key", locked)
        code, _h, page = _deny(lc, key, PW_LINE)
    assert code == 500 and page == permask.render_missing() and stored() == []
    assert permask.get(conn, rid)["state"] == "pending"


def test_perm_key_stays_out_of_the_error_line(lc, conn, monkeypatch, capfd):
    _rid, key = _perm(conn, monkeypatch)

    def broken(values=None):
        raise ValueError("깨진 파일")
    monkeypatch.setattr(teampromote, "_secret_rules", broken)
    assert _deny(lc, key, PW_LINE)[0] == 200
    err = capfd.readouterr().err
    assert "[secretgate]" in err and "/perm/<key>/answer" in err and key not in err


# ── 사람과 명령 가르기 ────────────────────────────────────────────────

@pytest.mark.parametrize("mark", [{"X-Watchdog-Session": "abcd1234"}, {"X-Watchdog-Src": "bad"}, {"X-Watchdog-Src": "cli:x y"}])
def test_either_command_header_counts_as_a_command(lc, conn, iid, mark):
    log = f"/issues/{iid}/log"
    sum_ = gate_of(lc.request("POST", log, {**FORM_CT, **JSON}, form(text=BAD))[2])["sum"]
    assert _allow(lc, sum_, mark)[0] == 403
    assert lc.request("POST", log, FORM_CT, form(text=BAD))[0] == 422          # 명령의 승인은 남지 않았다
    assert _allow(lc, sum_)[0] == 200
    code, h, _t = lc.request("POST", log, {**FORM_CT, **mark}, form(text=BAD))
    assert code == 422 and h["content-type"].startswith("text/plain")
    assert lc.request("POST", f"/secret/check?for={log}", {**FORM_CT, **mark}, form(text=BAD))[0] == 422
    assert lc.request("POST", "/secret/make", {**FORM_CT, **mark}, form(issue=iid, name="A"))[0] == 403
    assert stored() == []
    assert lc.request("POST", log, FORM_CT, form(text=BAD))[0] == 302          # 사람의 승인은 그대로 듣는다


# ── 미리 묻기, 그대로 저장, 값 카드 ───────────────────────────────────

def _allow(lc, sum_, head=None, **kw):
    return lc.request("POST", "/secret/allow", {**FORM_CT, **(head or {})}, form(sum=sum_, **kw))


def test_check_says_the_same_and_stores_nothing(lc, conn, iid):
    log = f"/issues/{iid}/log"
    ask = f"/secret/check?for={urllib.parse.quote(log)}"
    before = len(logs(conn, iid))
    code, _h, text = lc.request("POST", ask, FORM_CT, form(text=BAD))
    real = gate_of(lc.request("POST", log, {**FORM_CT, **JSON}, form(text=BAD))[2])
    assert code == 422 and gate_of(text) == real and VALUE not in text
    code, _h, text = lc.request("POST", ask, FORM_CT, form(text="걸릴 것 없는 글"))
    assert (code, json.loads(text)) == (200, {"ok": True})
    assert _allow(lc, real["sum"])[0] == 200
    assert lc.request("POST", ask, FORM_CT, form(text=BAD))[0] == 200           # 이미 그대로 저장하기로 한 글
    assert len(logs(conn, iid)) == before and stored() == []
    # 화면은 폼의 주소를 그대로 준다 — 온 주소에 질의가 있으면 그것까지 본다
    full = urllib.parse.quote(f"{lc.base}/issues/{iid}/close?note={urllib.parse.quote(PW_LINE)}")
    assert lc.request("POST", f"/secret/check?for={full}", FORM_CT, form())[0] == 422
    assert lc.request("POST", "/secret/check", FORM_CT, form(text=BAD))[0] == 400


def test_allow_saves_once_more_and_leaves_a_line(lc, conn, iid):
    log = f"/issues/{iid}/log"
    sum_ = gate_of(lc.request("POST", log, FORM_CT, form(text=BAD))[2])["sum"]
    code, _h, text = _allow(lc, sum_)
    assert (code, json.loads(text)) == (200, {"ok": True})
    code = lc.request("POST", log, {**FORM_CT, **config.cli_src_headers("issue-log")}, form(text=BAD))[0]
    assert code == 422                                                          # 명령은 승인이 있어도 못 지난다
    assert lc.request("POST", log, {**FORM_CT, "X-Watchdog-Caller": "session"}, form(text=BAD))[0] == 422
    assert not any(OVER in t for t in logs(conn, iid))
    assert lc.request("POST", log, FORM_CT, form(text=BAD))[0] == 302
    assert BAD in logs(conn, iid)
    [line] = passed_lines(conn, iid)
    assert line.endswith(OVER + "비밀번호, 글 2번째 줄") and line.startswith("[") and VALUE not in line
    assert conn.execute("SELECT COUNT(*) FROM issue_decision WHERE issue_id=?", (iid,)).fetchone()[0] == 0
    assert lc.request("POST", log, FORM_CT, form(text=BAD + "x"))[0] == 422      # 글이 바뀌면 다시 잰다


def test_allow_page_for_a_form_without_script(lc):
    code, h, page = _allow(lc, "0" * 32, back="1")
    assert code == 200 and h["content-type"].startswith("text/html") and "한 번 더 누르면 저장된다" in page
    assert _allow(lc, "nope")[0] == 400
    for head in (config.cli_src_headers("issue-log"), {"X-Watchdog-Caller": "session"}):
        assert _allow(lc, "0" * 32, head)[0] == 403
    assert lc.request("POST", "/secret/allow", FORM_CT, b"token=wrong&sum=" + b"0" * 32)[0] == 403


@pytest.mark.parametrize("name", ["new", "new-multi", "talk"])
def test_line_lands_on_the_new_issue(lc, conn, iid, name, monkeypatch):
    if name == "talk":
        monkeypatch.setattr(plainchat, "handle_new", lambda f, fs: (200, {"ok": True, "id": iid, "loc": f"/talk/{iid}"}))
    path, head, body = _cases(conn, iid)[name]
    assert _allow(lc, gate_of(lc.request("POST", path, head, body(BAD))[2])["sum"])[0] == 200
    assert lc.request("POST", path, head, body(BAD))[0] in (200, 302)
    new = iid if name == "talk" else conn.execute("SELECT MAX(id) FROM issue_task").fetchone()[0]
    assert (new != iid) == (name != "talk") and len(passed_lines(conn, new)) == 1
    assert name == "talk" or not any(OVER in t for t in logs(conn, iid))


def test_no_line_when_the_save_is_refused_or_has_no_issue(lc, conn, iid, monkeypatch):
    log = f"/issues/{iid}/log"
    assert _allow(lc, gate_of(lc.request("POST", log, FORM_CT, form(text=BAD))[2])["sum"])[0] == 200
    monkeypatch.setattr(issues, "handle_log", lambda i, f: (400, "안 받는다", ""))
    assert lc.request("POST", log, FORM_CT, form(text=BAD))[0] == 400
    path, head, body = _cases(conn, iid)["run"]
    monkeypatch.setattr(console, "handle_claude_run", lambda t, p: (200, "떴다"))
    assert _allow(lc, gate_of(lc.request("POST", path, head, body(BAD))[2])["sum"])[0] == 200
    assert lc.request("POST", path, head, body(BAD))[0] == 200
    assert conn.execute("SELECT COUNT(*) FROM issue_log WHERE text LIKE ?", (f"%{OVER}%",)).fetchone()[0] == 0


def test_make_opens_a_card(lc, conn, iid):
    code, _h, text = lc.request("POST", "/secret/make", {**FORM_CT, **JSON}, form(issue=iid, name="PASSWORD"))
    out = json.loads(text)
    assert code == 200 and out["url"] == f"/secret/{out['did']}"
    code, h, _t = lc.request("POST", "/secret/make", FORM_CT, form(issue=iid, name="PASSWORD"))
    assert (code, h["location"]) == (303, out["url"])                            # 기다리는 같은 이름의 카드
    assert lc.request("POST", "/secret/make", {**FORM_CT, **JSON}, form(issue="x", name="PASSWORD"))[0] == 400
    assert lc.request("POST", "/secret/make", {**FORM_CT, **JSON}, form(issue=iid, name="bad name"))[0] == 400
    assert lc.request("POST", "/secret/make", {**FORM_CT, **config.cli_src_headers("x")}, form(issue=iid, name="A"))[0] == 403


# ── 중계, 끊긴 본문 ───────────────────────────────────────────────────

def test_relay_request_is_the_same(relay_srv, conn, iid):
    log = f"/issues/{iid}/log"
    code, h, data = relay_request(relay_srv, "POST", log, {**FORM_CT, **JSON}, form(text=BAD))
    assert code == 422 and gate_of(data.decode())["hits"] == [{"where": "글", "line": 2, "kind": "비밀번호"}]
    ask = f"/secret/check?for={urllib.parse.quote(log)}"
    assert gate_of(relay_request(relay_srv, "POST", ask, FORM_CT, form(text=BAD))[2].decode()) == gate_of(data.decode())
    sum_ = gate_of(data.decode())["sum"]
    assert relay_request(relay_srv, "POST", "/secret/allow", FORM_CT, form(sum=sum_))[0] == 200
    code, h, _d = relay_request(relay_srv, "POST", log, FORM_CT, form(text=BAD))
    assert code == 302 and BAD in logs(conn, iid)
    assert relay_request(relay_srv, "POST", log, FORM_CT, form(text="걸릴 것 없는 글"))[0] == 302
    assert "걸릴 것 없는 글" in logs(conn, iid)


def _cut(lc, path, head, body, more=40):
    """`Content-Length` 를 `more` 만큼 크게 부르고 끊는다(폰 연결이 보내는 도중 끊긴 꼴) → (상태, 답 글)."""
    head = {**head, "Content-Length": str(len(body) + more), "Host": "x"}
    s = socket.create_connection(lc.srv.server_address, timeout=10)
    s.sendall((f"POST {path} HTTP/1.0\r\n" + "".join(f"{k}: {v}\r\n" for k, v in head.items()) + "\r\n").encode() + body)
    s.shutdown(socket.SHUT_WR)
    got = b""
    while chunk := s.recv(65536):
        got += chunk
    s.close()
    return int(got.split(None, 2)[1]), got.decode("utf-8", "replace")


def _cut_case(iid, name, text):
    """(길, 머리, 본문, 끊긴 글을 라우트가 받던 답)."""
    return {
        "log": (f"/issues/{iid}/log", FORM_CT, form(text=text), 302),
        "body": (f"/issues/{iid}", FORM_CT, form(title="제목", body=text, state="open"), 302),
        "new": ("/issues/new", FORM_CT, form(title="새 이슈", body=text, size="S"), 302),
        "inbox": ("/inbox/new", FORM_CT, form(text=text), 302),
        "file": (f"/issues/{iid}/file", *multi(("file", "memo.txt", text.encode())), 400),
        "chat": (f"/issues/{iid}/sessionchat", *multi(("text", text)), 400),
    }[name]


@pytest.mark.parametrize("name", ["log", "body", "new", "inbox", "file", "chat"])
def test_cut_body_is_scanned(lc, conn, iid, name):
    """끊겨 온 본문도 훑는다 — 끊김을 거절하지 않는 라우트는 잘린 글을 저장한다. 안 걸리면 라우트의 답 그대로다."""
    path, head, body, _was = _cut_case(iid, name, BAD)
    code, got = _cut(lc, path, {**head, **JSON}, body)
    assert code == 422 and "secret_gate" in got and VALUE not in got
    assert stored() == []
    path, head, body, was = _cut_case(iid, name, "걸릴 것 없는 글")
    assert _cut(lc, path, head, body)[0] == was


def test_cut_body_from_a_command_is_scanned(lc, conn, iid):
    head = {**HDR, **FORM_CT, **config.cli_src_headers("issue-log")}
    code, got = _cut(lc, f"/issues/{iid}/log", head, urllib.parse.urlencode({"text": BAD}).encode())
    assert code == 422 and VALUE not in got and stored() == []


def test_cut_body_through_the_relay(relay_srv, iid):
    head, body = multi(("text", BAD))
    path = f"/issues/{iid}/sessionchat"
    code, _h, data = relay_request(relay_srv, "POST", path, {**head, **JSON, "Content-Length": str(len(body) + 50)}, body)
    assert code == 422 and gate_of(data.decode())["hits"]
    head, body = multi(("text", "걸릴 것 없는 글"))
    code, _h, data = relay_request(relay_srv, "POST", path, {**head, **JSON, "Content-Length": str(len(body) + 50)}, body)
    assert code == 400 and "끊겼다" in data.decode()


def test_socket_file_is_closed_after_two_swaps(relay_srv, iid, monkeypatch):
    """중계의 주소 되돌리기와 문이 차례로 읽기 파일을 갈아 끼워도 원래 소켓 파일을 닫는다."""
    seen, real = [], console.Handler.setup

    def setup(self):
        real(self)
        seen.append(self.rfile)
    monkeypatch.setattr(console.Handler, "setup", setup)
    relay_request(relay_srv, "POST", f"/issues/{iid}/log", FORM_CT, form(text="글"))
    assert len(seen) == 1 and seen[0].closed


def test_skipped_path_is_not_read(lc, monkeypatch):
    monkeypatch.setattr(console.secretgate, "scan", lambda *a: pytest.fail("안 훑는 길이다"))
    monkeypatch.setattr(console.Handler, "_swap_body", lambda *a: pytest.fail("본문을 읽었다"))
    assert lc.request("POST", "/settings/save", FORM_CT, form(x=BAD))[0] < 500


# ── 명령 ──────────────────────────────────────────────────────────────

def _cli(lc, tmp_path, *args):
    env = {**os.environ, "WATCHDOG_TOKEN": TOKEN, "WATCHDOG_OPS": lc.base, "HOME": str(tmp_path)}
    return subprocess.run([sys.executable, os.path.join(WD, "bin", args[0]), *map(str, args[1:])], env=env, cwd=WD,
                          capture_output=True, text=True, timeout=60)


def test_commands_say_why_and_exit_1(lc, conn, iid, tmp_path):
    before = conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0], conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0]
    brief = tmp_path / "brief.md"
    brief.write_text(BAD, encoding="utf-8")
    tracker.project_create(conn, "gate-key", "문 시험 프로젝트")
    calls = [
        ("issue-log", iid, BAD),
        ("issue-new", "새 이슈", "--size", "S", "--body", BAD),
        ("issue-followup", iid, "후속", "--size", "S", "--body", BAD),
        ("issue-close", iid, "끝 " + PW_LINE, "--end", "완료", "--no-report", "시험이라 없다"),
        ("issue-scope", iid, BAD),
        ("issue-dispose", iid, "등록만", "제목", "--size", "S", "--body-file", brief, "--why", "까닭"),
        ("issue-attach", iid, "--bg", "aaaaaaaa", "--origin", PW_LINE),
        ("issue-pan", iid, "1", "기다림", "2099-01-01", "—", PW_LINE),
        ("issue-said", iid, "c0000abcd", "그대로", PW_LINE),
        ("issue-decided", iid, "정한 것", "--chose", "가", "--over", "나", "--why", PW_LINE),
        ("issue", "set", iid, "--body", BAD),
        ("project-brief", "set", "gate-key", brief),
        ("console", "post", f"/issues/{iid}/log", f"text={BAD}"),
    ]
    wrong = {}
    for args in calls:
        p = _cli(lc, tmp_path, *args)
        said = p.stdout + p.stderr
        if p.returncode != 1 or "값을 [가림] 으로 바꿔 다시 쓴다" not in said or VALUE in said or "{" in said or "<" in said:
            wrong[args[0]] = (p.returncode, said[-300:])
    assert not wrong, "\n".join(f"{k}: {v}" for k, v in wrong.items())
    assert before == (conn.execute("SELECT COUNT(*) FROM issue_log").fetchone()[0], conn.execute("SELECT COUNT(*) FROM issue_task").fetchone()[0])
    assert stored() == []


def test_issue_ask_says_why(lc, iid, tmp_path):
    p = _cli(lc, tmp_path, "issue-ask", iid, "--title", "어느 쪽인가", "--goal", "시험", "--bg", "지금 정해야 이어서 한다", "--why", "까닭 " + PW_LINE,
             "--opt", "가 => 이쪽으로 간다", "--opt", "나 => 저쪽으로 간다", "--pick", "1")
    assert p.returncode == 1 and "값을 [가림] 으로 바꿔 다시 쓴다" in p.stdout + p.stderr and VALUE not in p.stdout + p.stderr


def test_merge_request_says_why(lc, iid, monkeypatch):
    spec = importlib.util.spec_from_loader("merge_request_gate", importlib.machinery.SourceFileLoader(
        "merge_request_gate", os.path.join(WD, "bin", "merge-request")))
    mr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mr)
    monkeypatch.setattr(mr, "choose_repo", lambda repo, branch: "x")
    monkeypatch.setattr(mr, "MERGE_REPOS", {})
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    monkeypatch.setenv("WATCHDOG_OPS", lc.base)
    with pytest.raises(SystemExit) as e:
        mr.main(["merge-request", str(iid), "some-branch", "--green", PW_LINE])
    assert "값을 [가림] 으로 바꿔 다시 쓴다" in e.value.code and VALUE not in e.value.code


def test_relay_record_is_not_retried():
    """막힌 이어달리기 기록은 다시 보내도 같은 답이다."""
    import relaylate
    assert 422 in relaylate.REFUSED


# ── 바깥 도구 ─────────────────────────────────────────────────────────

def test_tool_door(lc, conn):
    raw = tooltoken.add(conn, "board", "write")
    read = tooltoken.add(conn, "reader", "read")
    body = json.dumps({"key": "k1", "title": "도구 이슈", "body": BAD}).encode()

    def call(tok, body=body):
        code, _h, text = lc.request("POST", "/api/tool/v1/issues", {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, body)
        return code, json.loads(text)
    code, obj = call(raw)
    assert code == 422 and obj == {"v": 1, "code": "secret", "error": "비밀번호로 보이는 글이 있어 저장하지 않았다 — 본문 2번째 줄. 값을 [가림] 으로 바꿔 다시 쓴다"}
    assert tooldoor.ERRORS[422] == "secret" and stored() == []
    assert call("wdt_" + "x" * 20)[0] == 401 and call(read)[0] == 403
    assert call(raw, json.dumps({"key": "k1", "title": "도구 이슈", "body": "글"}).encode())[0] == 201       # 몫도 열쇠도 안 썼다


# ── 규칙을 못 읽음 ────────────────────────────────────────────────────

def test_unreadable_rules_save_and_alarm(lc, conn, iid, monkeypatch, capfd):
    good = teampromote._secret_rules

    def broken(values=None):
        raise ValueError("깨진 파일 " + VALUE)
    monkeypatch.setattr(teampromote, "_secret_rules", broken)
    assert lc.request("POST", f"/issues/{iid}/log", FORM_CT, form(text=BAD))[0] == 302
    assert BAD in logs(conn, iid)
    err = capfd.readouterr().err
    assert "[secretgate]" in err and "ValueError" in err and VALUE not in err

    def row():
        return next(c for c in selfcheck.gather(0) if c["name"] == "secret_rules")
    assert row()["ok"] is False and "ValueError" in row()["detail"] and VALUE not in row()["detail"]
    monkeypatch.setattr(teampromote, "_secret_rules", good)
    assert row()["ok"] is True
    assert lc.request("POST", f"/issues/{iid}/log", FORM_CT, form(text=BAD))[0] == 422


def test_broken_scan_saves(lc, conn, iid, monkeypatch, capfd):
    """문의 고장이 관제소의 쓰기를 세우지 않는다."""
    def boom(*a):
        raise RuntimeError(VALUE)
    monkeypatch.setattr(console.secretgate, "scan", boom)
    assert lc.request("POST", f"/issues/{iid}/log", FORM_CT, form(text="글"))[0] == 302
    err = capfd.readouterr().err
    assert "RuntimeError" in err and VALUE not in err


# ── 떠나며 보낸 답 ────────────────────────────────────────────────────

def test_beacon_answer_leaves_the_decision_open_and_notifies_once(lc, conn, iid, monkeypatch):
    sent = []
    monkeypatch.setattr(notify, "_dispatch", lambda note, *a, **k: sent.append(note) or (True, ""))
    did = _decision(conn, iid)
    path = f"/decisions/{did}/answer"
    assert lc.request("POST", path, {**FORM_CT, "Sec-Fetch-Mode": "cors"}, form(option="1", text=BAD))[0] == 422
    rows = "SELECT title, body, url, issue_id FROM notification"
    assert conn.execute(rows).fetchall() == []                                   # 화면이 떠 있으면 화면이 말한다
    for _ in range(2):
        assert lc.request("POST", path, {**FORM_CT, "Sec-Fetch-Mode": "no-cors"}, form(option="1", text=BAD))[0] == 422
    assert tracker.get_decision(conn, did)["answered_at"] is None
    got = [r for r in conn.execute(rows + " WHERE gate=''").fetchall()]
    assert len(got) == 1 and got[0]["issue_id"] == iid and got[0]["url"].endswith(f"/decisions?d={did}")
    assert VALUE not in "".join(map(str, tuple(got[0]))) and "답 2번째 줄" in got[0]["body"]
    assert launchmode._current(conn, did) == did
