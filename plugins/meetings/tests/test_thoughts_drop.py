"""사람이 승인한 녹음만 지운다(이슈 #20838) — 카드 올리기, 화면의 답, `bin/thoughts --delete` 까지 진짜 저장소로. 자리는 `isolate.py` 가 tmp 로 돌린다."""
import hashlib
import importlib.machinery
import importlib.util
import os
import sys
import urllib.parse

import pytest

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(_ROOT, "tests"))

import apprec
import batch
import console
import decisions
import launchmode
import plugin_registry
import thoughtdrop
import thoughts
import tracker
from helpers import LiveConsole, new_issue

TOKEN = "tok"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
TAG = "[녹음 지우기 승인]"
SECRET = "아무에게도 말하지 않은 생각"


def received(n, at, kind="quick"):
    data = b"OggS" + bytes([n]) * 20
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": f"{SECRET}.ogg", "title": "",
                      "kind": kind, "src": "quick" if kind == "quick" else "voice", "at": at}, "폰")["id"]
    return rid, data


def made(n, at="261229_143200"):
    rid, data = received(n, at)
    rec = apprec.part(rid, 0, data)
    apprec.finish(rec["id"], lambda r: thoughts.make(r, SECRET))
    return rid


def there(*rids):
    return [thoughts.load_meta(r) is not None for r in rids]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def web(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "thoughts", thoughtdrop.Door)
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        yield c


def post(web, path, hdrs=None, **fields):
    return web.request("POST", path, headers={**FORM, **(hdrs or {})}, body=urllib.parse.urlencode({"token": TOKEN, **fields}).encode())


def ask(web, conn, iid, *rids):
    text, hints = decisions.compose_approve("thoughts", bg=["녹음한 것을 이슈 둘로 옮겨 적었다"], goal="녹음한 것을 이슈로 옮긴다")
    assert hints == []
    code, _h, said = post(web, f"/issues/{iid}/approve-ask", {"X-Watchdog-Src": "cli:issue-ask", "X-Watchdog-Session": "ab12cd34"},
                          kind="thoughts", ids=",".join(rids), text=text)
    assert code == 200, said
    return max(tracker.decisions(conn, iid), key=lambda d: d["id"])


def answer(web, d, opt, **kw):
    assert post(web, f"/decisions/{d['id']}/answer", opt=str(opt), **kw)[0] == 302


def _cli():
    loader = importlib.machinery.SourceFileLoader("thoughts_20838", os.path.join(_ROOT, "bin", "thoughts"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def delete(capsys, addr):
    rc = _cli().main(["--delete", addr])
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err
    return rc, out.out.strip(), out.err.strip()


def logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


def test_yes_deletes_exactly_the_card_once(web, conn, capsys):
    a, b, keep = made(1), made(2, "261229_150100"), made(3)
    iid = new_issue(conn, "옮기기")
    d = ask(web, conn, iid, b, a)
    addr = f"{iid}.{d['seq']}"
    assert "지울 것 2건: 12/29 14:32, 15:01" in d["body"]
    rc, _out, err = delete(capsys, addr)
    assert rc == 1 and "아직 답하지" in err and there(a, b, keep) == [True] * 3
    answer(web, d, 1)
    line = f"{TAG} 결정 {addr} 사람이 승인해 녹음 2건을 지웠다"
    assert delete(capsys, addr) == (0, line, "")
    assert there(a, b, keep) == [False, False, True]
    assert logs(conn, iid).count(line) == 1 and SECRET not in "\n".join(logs(conn, iid)) + d["body"]
    src = conn.execute("SELECT src_kind, src_detail FROM issue_log WHERE text=?", (line,)).fetchone()
    assert src["src_kind"] == "cli"
    rc, _out, err = delete(capsys, addr)
    assert rc == 1 and "이미 썼거나" in err and "--approve thoughts" in err and logs(conn, iid).count(line) == 1


def test_calls_are_counted_as_calls(web, conn, capsys):
    a = made(1)
    talk = thoughts.make_call("c" * 32, {"at": 1798700000, "secs": 60, "device": "폰", "name": "", "why": "user"}, f"나: {SECRET}")
    iid = new_issue(conn, "옮기기")
    d = ask(web, conn, iid, a, talk)
    assert "(통화)" in d["body"] and "통화를 지워도" in d["title"]
    answer(web, d, 1)
    addr = f"{iid}.{d['seq']}"
    assert delete(capsys, addr) == (0, f"{TAG} 결정 {addr} 사람이 승인해 녹음 1건과 통화 1건을 지웠다", "") and there(a, talk) == [False, False]


def test_nothing_goes_without_a_standing_yes(web, conn, capsys):
    a = made(1)
    iid, other = new_issue(conn, "옮기기"), new_issue(conn, "딴 일")
    by_session, fixed, reopened, good = (ask(web, conn, iid, a) for _ in range(4))
    plain = tracker.add_decision(conn, other, title="지울까", body="", options=["지운다", "둔다"])
    assert post(web, f"/decisions/{by_session['id']}/answer", {"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": "ab12cd34"},
                opt="1")[0] == 302
    answer(web, reopened, 1)
    tracker.reopen_decision(conn, reopened["id"])
    answer(web, good, 1)
    answer(web, {"id": plain}, 1)
    answer(web, fixed, 2, text="그건 두자")                         # 같은 녹음에 「고칠 곳」이라 답하면 `good` 의 승인도 거둔다
    for addr in [f"{iid}.{d['seq']}" for d in (by_session, fixed, reopened, good)] + [f"{other}.1", f"{iid}.99", "엉뚱", ""]:
        rc, out, err = delete(capsys, addr)
        assert rc == 1 and not out and err, addr
    assert there(a) == [True] and not any("지웠다" in t for t in logs(conn, iid))


def test_the_request_cannot_name_ids(web, conn):
    a, b = made(1), made(2)
    iid = new_issue(conn, "옮기기")
    d = ask(web, conn, iid, a)
    answer(web, d, 1)
    code, _h, said = post(web, "/thoughts/drop", decision=f"{iid}.{d['seq']}", ids=b, pick=b)
    assert code == 200 and "1건을 지웠다" in said and there(a, b) == [False, True]
    assert web.request("POST", "/thoughts/drop", headers=FORM, body=b"token=no&decision=1.1")[0] == 403


def test_a_broken_delete_keeps_the_approval_and_retry_finishes(web, conn, capsys, monkeypatch):
    a, b, c = made(1), made(2), made(3)
    iid = new_issue(conn, "옮기기")
    d = ask(web, conn, iid, a, b, c)
    addr = f"{iid}.{d['seq']}"
    answer(web, d, 1)
    real = thoughts.delete

    def broken(rid, inbox):
        if rid == b:
            raise PermissionError(13, "Permission denied", f"/x/{SECRET}")
        return real(rid, inbox)
    monkeypatch.setattr(thoughts, "delete", broken)
    rc, out, err = delete(capsys, addr)
    stopped = f"{TAG} 결정 {addr} 녹음 1건을 지우고 멈췄다(Permission denied). 2건이 남았고 승인은 그대로다"
    assert (rc, out, err) == (1, "", stopped) and there(a, b, c) == [False, True, True] and stopped in logs(conn, iid)
    monkeypatch.setattr(thoughts, "delete", real)
    assert delete(capsys, addr) == (0, f"{TAG} 결정 {addr} 사람이 승인해 녹음 2건을 지웠다(이미 없던 것 1건)", "")
    assert there(a, b, c) == [False] * 3
    assert delete(capsys, addr)[0] == 1


def test_cards_take_only_quick_recordings_that_arrived(conn):
    done = made(1)
    waiting, data = received(2, "261230_091000")
    apprec.part(waiting, 0, data)
    getting, _data = received(3, "261230_091100")
    memo, data = received(4, "261230_091200", kind="memo")
    apprec.part(memo, 0, data)
    gone = made(5)
    thoughts.delete(gone, "/nonexistent")
    rows = thoughtdrop.Door.cards([done, waiting, getting, memo, gone, "0" * 32])
    assert [(r["id"], r["getting"]) for r in rows] == [(done, False), (waiting, False), (getting, True)]
    assert all(set(r) == {"id", "at", "getting"} for r in rows)


def test_not_yet_text_can_go_too(web, conn, capsys):
    rid, data = received(2, "261230_091000")
    apprec.part(rid, 0, data)
    iid = new_issue(conn, "옮기기")
    d = ask(web, conn, iid, rid)
    answer(web, d, 1)
    assert delete(capsys, f"{iid}.{d['seq']}")[0] == 0 and apprec.load(rid) is None


def test_console_down_and_no_token(monkeypatch, capsys):
    monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
    monkeypatch.setenv("WATCHDOG_OPS", "http://127.0.0.1:9")
    rc, _out, err = delete(capsys, "7.1")
    assert rc == 1 and "닿지 못했다" in err


def test_slot_and_registration():
    assert plugin_registry.PROVIDER_SLOTS["thoughts"] == ("cards",)
    assert launchmode.KIND_TAG["thoughts"] == decisions.APPROVE_CARDS["thoughts"][0] == TAG
    spec = importlib.util.spec_from_file_location("wdplugin_meetings_drop", os.path.join(_ROOT, "plugins", "meetings", "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    reg = plugin_registry.Reg("meetings")
    plugin.register(reg)
    assert reg.providers["thoughts"] is thoughtdrop.Door
