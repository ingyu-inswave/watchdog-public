"""녹음을 지워도 된다는 승인(이슈 #20838)의 핵심 쪽 — 카드의 글, 사람 답만 승인, 거두기, 머지 큐를 안 건드리기. 녹음은 가짜 제공자가 낸다.
진짜 저장소에서 지우는 것은 `plugins/meetings/tests/test_thoughts_drop.py` 가 잰다."""
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
import time
import urllib.parse

import pytest

import batch
import console
import decision_panel
import decisions
import issues
import launchmode
import plugin_registry
import tracker
from helpers import LiveConsole, new_issue

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = "tok"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
CLI = {"X-Watchdog-Src": "cli:issue-answer", "X-Watchdog-Session": "abcd1234"}
TAG = "[녹음 지우기 승인]"


def rid(n):
    return f"{n:032x}"[::-1]          # 앞 열두 자리가 서로 다르게


def at(*when):
    return int(time.mktime((*when, 0, 0, 0, -1)))


class Door:
    """녹음 넷. 4 는 아직 받는 중이다."""
    rows = {rid(1): at(2026, 12, 29, 14, 32), rid(2): at(2026, 12, 29, 15, 1), rid(3): at(2026, 12, 30, 9, 10),
            rid(4): at(2026, 12, 30, 9, 11)}

    @classmethod
    def cards(cls, ids):
        return [{"id": i, "at": cls.rows[i], "getting": i == rid(4)} for i in ids if i in cls.rows]


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def world(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "thoughts", Door)
    monkeypatch.setattr(batch, "push_new_decision", lambda *a, **kw: None)
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    tracker.clear_src()
    yield
    tracker.clear_src()


def _text(kind="thoughts", **kw):
    text, hints = decisions.compose_approve(kind, **{"bg": ["세 건을 이슈 둘로 옮겨 적었다"], "goal": "녹음한 것을 이슈로 옮긴다", **kw})
    assert hints == [], hints
    return text


def _post(iid, ids, text=None, **kw):
    tracker.set_src("cli", "issue-ask", "abcd1234")
    try:
        return issues.handle_approve_ask(iid, {"kind": ["thoughts"], "ids": [ids], "text": [text or _text()],
                                               **{k: [v] for k, v in kw.items()}})[:2]
    finally:
        tracker.clear_src()


def _ask(conn, iid, *ns):
    code, said = _post(iid, ",".join(map(rid, ns)))
    assert code == 200, said
    d = max(tracker.decisions(conn, iid), key=lambda d: d["id"])
    assert f"thoughts --delete {iid}.{d['seq']}" in said
    return d["id"]


def _answer(did, hdrs=None, **fields):
    body = urllib.parse.urlencode({"token": TOKEN, **fields}).encode()
    with LiveConsole() as c:
        code, _h, page = c.request("POST", f"/decisions/{did}/answer", headers={**FORM, **(hdrs or {})}, body=body)
    assert code == 302, page


def _addr(conn, did):
    d = tracker.get_decision(conn, did)
    return f"{d['issue_id']}.{d['seq']}"


def _logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(TAG)]


def _oks(conn):
    return [tuple(r) for r in conn.execute("SELECT issue_id, kind, repo, branch, did, tip FROM launch_ok ORDER BY id")]


def test_the_console_writes_what_goes(conn):
    iid = new_issue(conn, "옮기기")
    did = _ask(conn, iid, 3, 1, 2, 1)
    d = tracker.get_decision(conn, did)
    assert d["title"] == f"{TAG} 이 녹음을 지워도 될까"
    assert tracker.decision_options(d) == ["승인한다 — 「지울 것」에 적힌 녹음의 글과 소리를 모두 지운다. 되돌릴 수 없다. 일부만이면 고칠 곳을 적는다", tracker.APPROVE_FIX_THOUGHTS]
    assert not d["default_opt"]
    m = decisions.decision_model(d)
    assert m["see"] == [("지울 녹음 3건", "/thoughts?only=" + ",".join(rid(n)[:12] for n in (1, 2, 3)))]
    assert decisions.bg_lines(m["pre"])[0] == "지울 것 3건: 12/29 14:32, 15:01, 12/30 09:10"
    (a,) = conn.execute("SELECT * FROM launch_ask").fetchall()
    assert (a["issue_id"], a["kind"], a["repo"], a["branch"], a["pc"]) == (iid, "thoughts", "", ",".join(map(rid, (3, 1, 2))), "")
    assert "지우지 않는다" in decisions._reason_line(m, d["title"]) and decision_panel._fix_mark(m)


@pytest.mark.parametrize("calls, title, goes, see, line", [
    ((2,), "이 녹음과 통화를 지워도 될까", "녹음의 글과 소리, 통화의 오간 말을", "지울 녹음 1건과 통화 1건", "지울 것 2건: 12/29 14:32, 15:01(통화)"),
    ((1, 2), "이 통화를 지워도 될까", "통화의 오간 말을", "지울 통화 2건", "지울 것 2건: 12/29 14:32(통화), 15:01(통화)")])
def test_a_card_with_calls_says_so(conn, monkeypatch, calls, title, goes, see, line):
    """통화에는 소리가 없다 — 「녹음의 글과 소리」라고 하면 무엇이 지워지는지 잘못 안다."""
    monkeypatch.setattr(Door, "cards", classmethod(lambda cls, ids: [{"id": i, "at": cls.rows[i], "getting": False, **({"call": True} if i in map(rid, calls) else {})} for i in ids]))
    iid = new_issue(conn, "옮기기")
    did = _ask(conn, iid, 1, 2)
    d = tracker.get_decision(conn, did)
    m = decisions.decision_model(d)
    assert d["title"] == f"{TAG} {title}" and m["see"][0][0] == see and decisions.bg_lines(m["pre"])[0] == line
    assert tracker.decision_options(d) == [f"승인한다 — 「지울 것」에 적힌 {goes} 모두 지운다. 되돌릴 수 없다. 일부만이면 고칠 곳을 적는다", tracker.APPROVE_FIX_THOUGHTS]
    _answer(did, opt="1")
    assert [r[4] for r in _oks(conn)] == [did]


def test_refused_cards_leave_nothing(conn, monkeypatch):
    iid = new_issue(conn, "옮기기")
    for ids, code, word in (("", 400, "--ids"), (" , ,", 400, "--ids"), ("a", 400, "녹음 id 가 아니다: a"), (rid(1).upper() + "Z", 400, "녹음 id"),
                            (f"{rid(1)},{rid(9)}", 422, rid(9)), (rid(4), 422, rid(4)),
                            (",".join(rid(n) for n in range(100, 121)), 400, "20건까지")):
        got = _post(iid, ids)
        assert got[0] == code and word in got[1], got
        assert _post(iid, ids, check="1") == got
    for forged in ("지울 것 1건: 12/01 10:00", "지울 것: 하나", "볼 것: 지울 녹음 /thoughts?only=aaaaaaaaaaaa"):
        text = _text().replace("세 건을", f"{forged} — 세 건을")
        got = _post(iid, rid(1), text)
        assert got[0] == 422 and "--ids" in got[1], (forged, got)
    assert _post(iid, rid(1), check="1") == (200, "ok")
    assert _post(999999, rid(1))[0] == 404
    monkeypatch.delitem(plugin_registry.PROVIDERS, "thoughts")
    got = _post(iid, rid(1))
    assert got[0] == 409 and "플러그인이 꺼져" in got[1]
    assert tracker.decisions(conn, iid) == [] and tracker.logs(conn, iid) == [] and not conn.execute("SELECT 1 FROM launch_ask").fetchone()


def test_hand_written_card_is_refused():
    assert any("--approve thoughts" in p for p in decisions.lint_decision(_text()))
    assert decisions.lint_decision(_text(), approve="thoughts") == []


def test_only_a_person_approves(conn, monkeypatch):
    iid = new_issue(conn, "옮기기")
    monkeypatch.setattr(launchmode, "_tip", lambda *a: pytest.fail("브랜치를 찾았다"))
    did = _ask(conn, iid, 1, 2)
    assert "아직 답하지" in launchmode.thoughts_card(conn, _addr(conn, did))[1]
    _answer(did, CLI, opt="1")
    assert _oks(conn) == [] and "사람이 관제소 화면에서 고른 것이 아니라" in _logs(conn, iid)[-1]
    card, why = launchmode.thoughts_card(conn, _addr(conn, did))
    assert card is None and "--approve thoughts" in why
    did = _ask(conn, iid, 1, 2)
    _answer(did, opt="1")
    assert _oks(conn) == [(iid, "thoughts", "", f"{rid(1)},{rid(2)}", did, "")]
    card, why = launchmode.thoughts_card(conn, _addr(conn, did))
    assert why == "" and card["branch"] == f"{rid(1)},{rid(2)}"
    note = decisions.fixables(conn, [tracker.get_decision(conn, did)])[did]
    assert "녹음을 지우는 승인도 거둔다" in note and "머지" not in note
    assert launchmode.design_ok(conn, iid) is None and launchmode.open_merge_ok(conn, iid) == [] and not launchmode.launch_ok(conn, iid)


def test_a_yes_with_words_is_not_an_approval(conn):
    """「승인한다」에 「하나는 남겨 둬」를 붙이면 전부 지우라는 뜻이 아니다 — 승인으로 안 적고, 겹치는 앞 승인도 거둔다."""
    iid = new_issue(conn, "옮기기")
    first = _ask(conn, iid, 1)
    _answer(first, opt="1")
    did = _ask(conn, iid, 1, 2)
    _answer(did, opt="1", text="2번은 남겨 둬")
    assert _oks(conn) == [] and any("글이 붙어 승인으로 치지 않았다" in x for x in _logs(conn, iid))
    assert launchmode.thoughts_card(conn, _addr(conn, did))[0] is None and launchmode.thoughts_card(conn, _addr(conn, first))[0] is None


@pytest.mark.parametrize("addr", ["", "7", "7.x", "0.0", "99999.1", "7.1.1", "٧.١"])
def test_bad_addresses(conn, addr):
    card, why = launchmode.thoughts_card(conn, addr)
    assert card is None and why


def test_another_card_is_not_this_approval(conn):
    """설계·머지·띄우기 승인과 보통 결정의 주소로는 못 지운다."""
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    _answer(_ask(conn, a, 1), opt="1")
    plain = tracker.add_decision(conn, b, title="지울까", body="", options=["지운다", "둔다"])
    dids = [plain] + [launchmode.ask(conn, b, _text(k), kind=k, repo=r, branch=br)
                      for k, r, br in (("design", "", ""), ("merge", "edge", "x"), ("launch", "", str(a)))]
    for did in dids:
        _answer(did, opt="1")
        card, why = launchmode.thoughts_card(conn, _addr(conn, did))
        assert card is None and "카드가 아니다" in why


def test_no_and_reopen_withdraw_and_leave_the_queue(conn):
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    for iid in (a, b):                                                      # 설계 승인을 거두는 길로 새면 내려갈 요청
        conn.execute("UPDATE issue SET launch_mode='approve' WHERE id=?", (iid,))
        conn.commit()
        tracker.merge_req_create(conn, iid, f"feat{iid}", "초록", repo="edge")
    conn.execute("UPDATE merge_request SET created='2099-01-01T00:00:00', updated='2099-01-01T00:00:00'")
    conn.commit()
    queue = [tuple(r) for r in conn.execute("SELECT * FROM merge_request ORDER BY id")]
    first = _ask(conn, a, 1, 2)
    _answer(first, opt="1")
    second, other = _ask(conn, b, 2, 3), _ask(conn, b, 3)
    _answer(second, CLI, opt="2", text="둔다")                              # 세션의 답은 거두지도 않는다
    assert len(_oks(conn)) == 1 and _logs(conn, b) == []
    _answer(other, opt="2", text="2번은 두자")                               # 겹치지 않는 카드의 답은 남의 승인을 안 건드린다
    assert len(_oks(conn)) == 1 and _logs(conn, b) == []
    third = _ask(conn, b, 2)
    _answer(third, opt="2", text="이건 두자")
    assert _oks(conn) == [] and _logs(conn, b) == [f"{TAG} 결정 {_addr(conn, third)} 의 답으로 먼저 받은 승인을 거뒀다: 결정 {_addr(conn, first)}"]
    assert launchmode.thoughts_card(conn, _addr(conn, first))[0] is None
    fourth = _ask(conn, a, 1)
    _answer(fourth, opt="1")
    tracker.reopen_decision(conn, fourth)
    assert _oks(conn) == [] and _logs(conn, a)[-1] == f"{TAG} 결정 {_addr(conn, fourth)} 의 답을 다시 열어 녹음을 지우는 승인을 거뒀다"
    said = len(_logs(conn, a))
    _answer(fourth, opt="2", text="두자")
    assert queue == [tuple(r) for r in conn.execute("SELECT * FROM merge_request ORDER BY id")] and len(queue) == 2
    assert len(_logs(conn, a)) == said and launchmode.thoughts_card(conn, _addr(conn, fourth))[0] is None


def test_moved_issue_keeps_the_approval(conn):
    a, b = new_issue(conn, "가"), new_issue(conn, "나")
    did = _ask(conn, a, 1)
    _answer(did, opt="1")
    launchmode.move(conn, a, b, {did: 7777})
    assert [(r[0], r[4]) for r in _oks(conn)] == [(b, 7777)]


def test_a_broken_write_says_answer_again(conn, monkeypatch):
    iid = new_issue(conn, "가")
    did = _ask(conn, iid, 1)

    def broken(*a):
        raise OSError("x")
    monkeypatch.setattr(launchmode, "_answer_thoughts", broken)
    _answer(did, opt="2", text="두자")
    assert "카드에서 다시 답한다" in _logs(conn, iid)[-1] and "머지 큐" not in _logs(conn, iid)[-1]


# ---- 명령 -----------------------------------------------------------------------

def _cli():
    loader = importlib.machinery.SourceFileLoader("issue_ask_20838", os.path.join(ROOT, "bin", "issue-ask"))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


@pytest.mark.parametrize("args, word", [
    (["--approve", "thoughts"], "--ids 가 있어야"), (["--approve", "thoughts", "--ids", " "], "--ids 가 있어야"),
    (["--approve", "thoughts", "--ids", "a", "--branch", "b"], "--ids 로 준다"), (["--approve", "design", "--ids", "a"], "thoughts 에만"),
    (["--approve", "launch", "--issues", "8", "--ids", "a"], "thoughts 에만"), (["--approve", "thoughts", "--ids", "a", "--issues", "8"], "launch 에만"),
    (["--short", "왜?", "--ids", "a"], "thoughts 에만")])
def test_issue_ask_rejects_wrong_mix(args, word):
    with pytest.raises(SystemExit) as e:
        _cli().parse_args(["7", *args])
    assert word in str(e.value)


def test_issue_ask_posts_the_ids(conn, monkeypatch, capsys):
    iid = new_issue(conn, "옮기기")
    with LiveConsole() as c:
        monkeypatch.setenv("WATCHDOG_TOKEN", TOKEN)
        monkeypatch.setenv("WATCHDOG_OPS", c.base)
        _cli().main(["issue-ask", str(iid), "--approve", "thoughts", "--ids", f"{rid(2)},{rid(1)}", "--goal", "녹음한 것을 이슈로 옮긴다",
                     "--bg", "두 건을 이슈로 옮겨 적었다", "--note", "알아 둘 것"])
    assert f"asked #{iid}.1" in capsys.readouterr().out
    assert conn.execute("SELECT branch FROM launch_ask").fetchone()[0] == f"{rid(2)},{rid(1)}"
    texts = [r["text"] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=? ORDER BY id", (iid,))]
    assert texts[0] == "알아 둘 것" and len(texts) == 2


@pytest.mark.parametrize("more", [["--json"], ["--since", "2026-12-01"], ["--until", "2026-12-01"]])
def test_delete_does_not_mix_with_reading(more, tmp_path):
    p = subprocess.run([sys.executable, os.path.join(ROOT, "bin", "thoughts"), "--delete", "7.1", *more], capture_output=True, text=True,
                       timeout=60, env=dict(os.environ, WATCHDOG_HOME=str(tmp_path), WATCHDOG_TOKEN="x", WATCHDOG_OPS="http://127.0.0.1:9"))
    assert p.returncode == 2 and "함께 못 쓴다" in p.stderr
