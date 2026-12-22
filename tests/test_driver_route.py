"""발사, 이어 띄우기, 끝내기, 글 넣기, 권한 답이 그 세션의 구동기로 가는지(이슈 #20632)."""
import datetime as dt
import json
import os
import re
import subprocess
import time

import pytest

import claude_run
import codesend
import console
import defaults
import dispatch
import driver
import helpers
import issues
import launchgate
import newissue
import next_view
import notify
import peersock
import permask
import plainchat
import plainpage
import plugin_registry
import repo_state
import repos
import sessguard
import sessionacts
import sessionchat
import sessionctl
import sessionlist
import sessionwake
import settings_page
import talkview
import tracker
import transcript
import ui
import work
from test_sessionchat_js import _PAINT, _node, _run


_REAL_SUBPROCESS_RUN = subprocess.run


@pytest.fixture(autouse=True)
def _no_claude(monkeypatch):
    """공개 함수는 진짜를 되돌리고(루트 conftest 가 덮었다) Claude 쪽 몸통이 바깥에 닿는 두 자리를 막는다 — 시험이 고른
    것만 갈아 끼운다. 가짜 구동기는 `Popen` 이라 안 걸린다."""
    monkeypatch.setattr(dispatch, "run_claude", helpers._REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "resume_claude", helpers._REAL_RESUME_CLAUDE)
    monkeypatch.setattr(dispatch, "stop_session", helpers._REAL_STOP_SESSION)
    monkeypatch.setattr(dispatch, "agents", helpers._REAL_AGENTS)
    monkeypatch.setattr(dispatch, "agents_all", helpers._REAL_AGENTS_ALL)

    def boom(*a, **k):
        raise AssertionError(f"Claude 몫에 닿았다: {a}")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(peersock, "post", boom)
    monkeypatch.setattr(permask, "_notify_ask", lambda conn, rid, key: (True, ""))     # 폰에 간 것으로 쳐야 열린 채 남는다


@pytest.fixture(autouse=True)
def _fresh_said(monkeypatch):
    monkeypatch.setattr(driver, "_SAID", set(), raising=False)          # 「한 번만」 남기는 줄을 시험마다 새로


@pytest.fixture
def fake(monkeypatch, tmp_path):
    d = helpers.fake_driver(monkeypatch, tmp_path)
    _put("api")
    yield d
    monkeypatch.delenv("FAKEDRV_FAIL", raising=False)        # 「못 읽음」 시험 뒤에도 띄운 것은 끈다
    for r in d.live():
        d.stop(r["bg"])


def _put(on):
    import defaults
    conn = tracker.connect()
    try:
        defaults.put(conn, "driver.on", on)
    finally:
        conn.close()


def _core():
    import fakedrv_core
    return fakedrv_core


def _ledger(bg):
    conn = tracker.connect()
    try:
        r = conn.execute("SELECT via, driver FROM bg_launch WHERE bg_id=?", (bg,)).fetchone()
        return tuple(r) if r else None
    finally:
        conn.close()


def _launch(prompt="안녕", **kw):
    label, rc, out = dispatch.run_claude(prompt, "i1x1", cwd="/tmp", issue_id=None, **kw)
    assert rc == 0, out
    return label, claude_run.parse_bg_id(out)


def test_launch_goes_to_api(fake):
    label, bg = _launch()
    row, = fake.live()
    assert bg == row["bg"] and row["name"] == label
    assert _ledger(bg) == (label, "api")


def test_launch_output_keeps_the_id_within_the_cut(fake, monkeypatch):
    monkeypatch.setattr(fake, "start", lambda *a, **k: driver.Started("이름", 0, "가" * 500, "0123abcd"))
    _label, rc, out = dispatch.run_claude("안녕", "i1x1", issue_id=None)
    assert rc == 0 and len(out) == 200 and claude_run.parse_bg_id(out) == "0123abcd"


@pytest.mark.parametrize("given, got", [(("opus", "max"), ("fake-small", None)),
                                        (("fake-big", "high"), ("fake-big", "high")),
                                        ((None, None), ("fake-small", None))])
def test_model_falls_to_driver_default(fake, given, got):
    _label, bg = _launch(model=given[0], effort=given[1])
    s = _core().session(fake.live()[0]["sid"])
    assert (s["model"], s["effort"]) == got


def test_launch_refused_without_driver(monkeypatch):
    _put("api")
    monkeypatch.setattr(work, "run", lambda *a, **k: pytest.fail("일이 나갔다"))
    _label, rc, out = dispatch.run_claude("안녕", "i1x1", issue_id=None)
    assert rc == 2 and out.startswith("refused: 구동기 「API」")


def test_send_and_stop_reach_only_the_owner(fake, monkeypatch):
    _label, bg = _launch()
    row, = fake.live()
    posts, stops = [], []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **k: posts.append((sock, text)))
    monkeypatch.setattr(dispatch, "_stop_now", lambda b: stops.append(b) or (True, "stopped"))

    dispatch.post_chat(row["sock"], "api 로")
    assert posts == []
    assert "받았다: api 로" in open(fake.rows(row["sid"]), encoding="utf-8").read()
    dispatch.post_chat("/tmp/claude.sock", "claude 로")
    assert posts == [("/tmp/claude.sock", "claude 로")]
    assert "claude 로" not in open(fake.rows(row["sid"]), encoding="utf-8").read()

    assert dispatch.stop_session("abcd1234") == (True, "stopped")
    assert stops == ["abcd1234"] and [r["bg"] for r in fake.live()] == [bg]
    assert dispatch.stop_session(bg)[0] is True
    assert stops == ["abcd1234"] and fake.live() == []

    with pytest.raises(peersock.PeerError, match="끝났다"):      # 끝난 세션에 넣은 글은 소켓 실패 갈래로
        dispatch.post_chat(row["sock"], "늦은 글")
    assert posts == [("/tmp/claude.sock", "claude 로")]


def test_resume_goes_to_the_owner(fake):
    _label, bg = _launch()
    sid = fake.live()[0]["sid"]
    assert fake.stop(bg)[0]
    ok, out = dispatch.resume_claude(sid, "이어서", "/tmp")
    assert ok, out
    assert [r["sid"] for r in fake.live()] == [sid]


def test_resume_records_the_driver_when_the_ledger_has_no_row(fake):
    got = fake.start("안녕", "i1x1", cwd="/tmp")       # 원장을 안 거친 세션
    sid = fake.live()[0]["sid"]
    assert dispatch.resume_claude(sid, "이어서", "/tmp")[0]
    assert _ledger(got.id8) == ("resume", "api")


def test_resume_refused_when_owner_not_loaded(monkeypatch):
    sid = "0a1b2c3d-0000-4000-8000-000000000000"
    dispatch._record_bg_id(sid[:8], "옛 발사", "api")
    monkeypatch.setattr(work, "run", lambda *a, **k: pytest.fail("일이 나갔다"))
    ok, out = dispatch.resume_claude(sid, "이어서", "/tmp")
    assert ok is False and out.startswith("refused: 구동기 「API」 ")


def test_unanswered_owner_is_not_claude(fake, monkeypatch):
    def broken(x):
        raise OSError("디스크")
    monkeypatch.setattr(fake, "owns", broken)
    monkeypatch.setattr(dispatch, "_stop_now", lambda b: pytest.fail("옛 몸통"))
    monkeypatch.setattr(dispatch, "_resume_now", lambda *a: pytest.fail("옛 몸통"))
    ok, out = dispatch.stop_session("abcd1234")
    assert ok is False and "디스크" in out
    with pytest.raises(peersock.PeerError, match="디스크"):
        dispatch.post_chat("/tmp/claude.sock", "글")
    ok, out = dispatch.resume_claude("0a1b2c3d-0000-4000-8000-000000000000", "이어서", "/tmp")
    assert ok is False and out.startswith("refused: ") and "디스크" in out


def test_claude_payload_unchanged(monkeypatch):
    seen = []
    canned = {"launch": ("n", 0, "ok"), "resume": (True, "woke"), "stop": (True, "stopped"), "chat": None}
    monkeypatch.setattr(work, "run", lambda kind, payload, **k: seen.append((kind, payload)) or canned[kind])
    dispatch.run_claude("안녕", "i1x1", model="opus", effort="max", issue_id=None)
    dispatch.resume_claude("0a1b2c3d-0000-4000-8000-000000000000", "이어서", "/tmp")
    dispatch.stop_session("abcd1234")
    dispatch.post_chat("/tmp/claude.sock", "글")
    assert [k for k, _p in seen] == ["launch", "resume", "stop", "chat"]
    assert [sorted(p) for _k, p in seen] == [
        ["cwd", "display", "effort", "model", "once", "perm_mode", "prompt", "seq", "skip_perms"],
        ["cwd", "prompt", "session_id"], ["bg_id"], ["sock", "text", "timeout"]]
    assert seen[0][1]["model"] == "opus" and seen[0][1]["effort"] == "max"


def _ask(conn, sid, **extra):
    fields = {"session_id": sid, "session_name": "s", "tool_name": "Bash", "tool_input": {"command": "ls"}, **extra}
    rid, key, *_ = permask.open_request(conn, fields)
    return rid, key


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def test_permission_answer_reaches_driver(fake, conn, monkeypatch):
    _launch()
    sid = fake.live()[0]["sid"]
    rid, key = _ask(conn, sid)
    assert permask.answer(conn, key, "allow") == (True, "")
    assert _core().session(sid)["answers"] == [{"rid": rid, "decision": "allow", "reason": "", "answers": None}]

    rid, key = _ask(conn, sid)
    monkeypatch.setenv("FAKEDRV_FAIL", "answer")
    assert permask.answer(conn, key, "deny", "안 된다") == (False, "undelivered")
    row = permask.get(conn, rid)
    assert (row["state"], row["reason"], row["answered_at"]) == ("pending", "", None)
    code, body = permask.answer_page(conn, key, "allow", "", "UA")
    assert code == 502 and "세션에 전하지 못했다. 다시 누른다" in body and 'value="allow"' in body
    monkeypatch.delenv("FAKEDRV_FAIL")
    assert permask.answer(conn, key, "allow") == (True, "")       # 다시 누를 수 있다


def test_card_answer_reaches_driver(fake, conn, monkeypatch):
    _launch()
    sid = fake.live()[0]["sid"]
    rid, _key = _ask(conn, sid, tool_name="AskUserQuestion", tool_input={"questions": []}, can_answer=True)
    monkeypatch.setenv("FAKEDRV_FAIL", "answer")
    assert permask.answer_card(conn, rid, {"A?": "a"}) == (False, "undelivered")
    assert (permask.get(conn, rid)["state"], permask.get(conn, rid)["answers"]) == ("pending", "")
    monkeypatch.delenv("FAKEDRV_FAIL")
    assert permask.answer_card(conn, rid, {"A?": "a"}) == (True, "")
    assert _core().session(sid)["answers"] == [{"rid": rid, "decision": "allow", "reason": "",
                                                "answers": {"A?": "a"}}]


def test_code_mail_skips_driver_sessions(fake, tmp_path):
    _launch()
    row, = fake.live()
    theirs = driver.agent_row(row)
    mine = {"sid": "0a1b2c3d-0000-4000-8000-000000000000", "id": "0a1b2c3d", "name": "내것", "cwd": "/tmp", "pid": "1"}
    theirs["cwd"] = "/tmp"
    rows = codesend.targets("/tmp", [theirs, mine], {}, [theirs["id"]])
    assert [r["bg"] for r in rows] == ["0a1b2c3d"]


# ── 전하는 사이 닫힌 요청 ──────────────────────────────────────────────

def _api_sid(fake):
    _launch()
    return fake.live()[0]["sid"]


def _during(monkeypatch, fake, act, fail=True):
    """구동기가 답을 받는 사이 `act(다른 접속, rid)` 를 끼운다. `fail` 이면 그 뒤 못 전한다."""
    real = fake.answer

    def answer(sid, rid, decision, reason, answers):
        other = tracker.connect()
        try:
            act(other, rid)
        finally:
            other.close()
        if fail:
            raise driver.DriverError("못 전했다")
        return real(sid, rid, decision, reason, answers)
    monkeypatch.setattr(fake, "answer", answer)


def _row_of(conn, rid):
    return dict(conn.execute("SELECT state, reason, answers, answered_ua, late_why FROM perm_ask WHERE id=?",
                             (rid,)).fetchone())


def _card(conn, sid):
    return _ask(conn, sid, tool_name="AskUserQuestion", tool_input={"questions": []}, can_answer=True)[0]


@pytest.mark.parametrize("why", ["gone", "answered", "denied"])
def test_close_during_delivery_stays_closed(fake, conn, monkeypatch, why):
    rid, key = _ask(conn, _api_sid(fake))
    _during(monkeypatch, fake, lambda c, r: permask.close_terminal(c, r, why))
    assert permask.answer(conn, key, "deny", "안 된다") == (False, "expired")
    assert _row_of(conn, rid) == {"state": "expired", "reason": permask.CLOSE_REASONS[why], "answers": "",
                                  "answered_ua": "", "late_why": ""}
    code, body = permask.answer_page(conn, key, "allow", "", "UA")
    assert code == 409 and "다시 누른다" not in body and "늦었다" not in body


@pytest.mark.parametrize("why, got", [("answered", "terminal"), ("gone", "expired")])
def test_card_close_during_delivery_stays_closed(fake, conn, monkeypatch, why, got):
    rid = _card(conn, _api_sid(fake))
    _during(monkeypatch, fake, lambda c, r: permask.close_terminal(c, r, why))
    assert permask.answer_card(conn, rid, {"A?": "a"}) == (False, got)
    assert _row_of(conn, rid) == {"state": "expired", "reason": permask.CLOSE_REASONS[why], "answers": "",
                                  "answered_ua": "", "late_why": ""}


@pytest.mark.parametrize("card", [False, True])
def test_expire_during_delivery_stays_expired(fake, conn, monkeypatch, card):
    sid = _api_sid(fake)
    if card:
        rid = _card(conn, sid)
        press = lambda: permask.answer_card(conn, rid, {"A?": "a"})                  # noqa: E731
    else:
        rid, key = _ask(conn, sid)
        press = lambda: permask.answer(conn, key, "allow")                           # noqa: E731
    waiter = []
    _during(monkeypatch, fake, lambda c, r: waiter.append(permask.expire(c, r)))
    assert press() == (False, "expired")
    assert waiter == [("allow", "")]                  # 마감 직전에 적힌 답이 이긴다 — 기다리는 쪽이 받는 값은 그대로다
    assert _row_of(conn, rid) == {"state": "expired", "reason": "", "answers": "", "answered_ua": "", "late_why": ""}
    if card:
        assert permask.claim_late(conn, rid, {"A?": "a"})        # 마감 지난 카드처럼 새 글로 보낼 수 있다


@pytest.mark.parametrize("card, act, late", [
    (False, "close", permask.GONE_REASON),     # 권한 요청은 지금처럼 「늦었다」 까닭이 남는다
    (True, "close", ""), (False, "expire", ""), (True, "expire", "")])
def test_delivered_answer_leaves_no_mark(fake, conn, monkeypatch, card, act, late):
    sid = _api_sid(fake)
    rid, key = (_card(conn, sid), None) if card else _ask(conn, sid)
    _during(monkeypatch, fake, (lambda c, r: permask.close_terminal(c, r, "gone")) if act == "close"
            else (lambda c, r: permask.expire(c, r)), fail=False)
    got = permask.answer_card(conn, rid, {"A?": "a"}) if card else permask.answer(conn, key, "allow")
    assert got == (True, "")
    row = _row_of(conn, rid)
    assert (row["state"], row["late_why"]) == ("allow", late)


def test_claude_answer_leaves_no_mark(fake, conn):
    rid, key = _ask(conn, "0a1b2c3d-0000-4000-8000-000000000000")
    assert permask.answer(conn, key, "allow") == (True, "")
    assert _row_of(conn, rid)["late_why"] == ""
    card = _card(conn, "0a1b2c3d-0000-4000-8000-000000000000")
    assert permask.answer_card(conn, card, {"A?": "a"}) == (True, "")
    assert permask.close_terminal(conn, card) == ("allow", "") and _row_of(conn, card)["late_why"] == ""


@pytest.mark.parametrize("card", [False, True])
def test_owner_is_asked_before_the_answer_is_written(fake, conn, monkeypatch, card):
    sid = _api_sid(fake)
    rid, key = (_card(conn, sid), None) if card else _ask(conn, sid)

    def press():
        return permask.answer_card(conn, rid, {"A?": "a"}) if card else permask.answer(conn, key, "allow")
    seen = []

    def broken(x):
        other = tracker.connect()
        try:
            seen.append(permask.get(other, rid)["state"])
        finally:
            other.close()
        raise OSError("디스크")
    monkeypatch.setattr(fake, "owns", broken)
    before = conn.total_changes
    assert press() == (False, "undelivered")
    assert seen == ["pending"] and conn.total_changes == before and _row_of(conn, rid)["state"] == "pending"
    permask.close_terminal(conn, rid)
    assert press() == (False, "terminal" if card else "expired")      # 닫힌 요청은 「다시 누른다」가 아니다


def test_auto_approval_is_read_at_open(fake, conn):
    """자동 승인은 행이 처음부터 `allow` 라 `driver.answer` 가 안 불린다 — 구동기가 연 직후 행을 읽는다(`driver` 계약)."""
    import defaults
    defaults.put(conn, permask.MODE_KEY, "auto")
    dispatch.run_claude("권한 요청을 해라", "i1x1", cwd="/tmp", issue_id=None)
    row, = fake.live()
    s = _core().session(row["sid"])
    assert [(a["decision"], a["reason"]) for a in s["answers"]] == [("allow", "")] and s["asks"] == []
    assert row["state"] == "working"


# ── 코드 우편과 고아 세션 ──────────────────────────────────────────────

def _basket(mode, sid):
    return codesend.clean({"items": [{"repo": "edge", "ref": "feat", "path": "src/a.py", "start": 2, "end": 3}],
                           "note": "고쳐라", "target": {"mode": mode, "sid": sid, "bg": sid[:8]}})


@pytest.mark.parametrize("mode", ["session", "resume"])
def test_code_mail_is_refused_for_driver_sessions(fake, monkeypatch, tmp_path, mode):
    sid = _api_sid(fake)
    monkeypatch.setattr(dispatch, "post_code_mail", lambda *a: pytest.fail("우편이 나갔다"))
    agents_all = [{"sid": sid, "id": sid[:8], "cwd": str(tmp_path), "pid": ""}]
    code, obj = codesend.send(_basket(mode, sid), agents=None, where={}, conn=None, launch=None,
                              resume=lambda *a: pytest.fail("이어 띄웠다"), agents_all=agents_all)
    assert code == 409 and "코드 코멘트" in obj["error"] and "API" in obj["error"]

    monkeypatch.setattr(fake, "owns", lambda x: (_ for _ in ()).throw(OSError("디스크")))
    code, obj = codesend.send(_basket(mode, sid), agents=None, where={}, conn=None, launch=None,
                              resume=lambda *a: pytest.fail("이어 띄웠다"), agents_all=agents_all)
    assert code == 409 and "디스크" in obj["error"]


def test_code_mail_work_is_refused_for_driver_sessions(fake):
    sid = _api_sid(fake)
    with pytest.raises(work.Refused, match="API"):
        dispatch.post_code_mail(sid, "전문", "짧게", {})


def test_stray_session_is_recorded_with_its_driver(fake, monkeypatch):
    sid = _api_sid(fake)
    monkeypatch.setattr(fake, "resume", lambda *a: driver.Resumed(False, "다른 세션이 떴다", "", "feedbeef"))
    ok, _out = dispatch.resume_claude(sid, "이어서", "/tmp")
    assert ok is False and _ledger("feedbeef") == ("resume-stray", "api")


# ── 산 세션 목록과 대화 기록을 구동기까지 합쳐 읽는다 ──

_CLAUDE_SID = "cccccccc-1111-4222-8333-944455556666"
_AGENTS_JSON = ('[{"id":"cccccccc","sessionId":"%s","name":"c","kind":"background","cwd":"/tmp",'
                '"state":"working","status":"idle","pid":4242,"startedAt":1}]' % _CLAUDE_SID)


def _claude_session(monkeypatch):
    """Claude 등록부에 산 세션 한 행을 두고 `claude agents` 도 같은 한 행을 낸다."""
    helpers.write_session(sessguard.root(), _CLAUDE_SID)
    monkeypatch.setattr(sessguard, "proc_start", lambda pid: "100")
    calls = []

    def run(argv, **k):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, _AGENTS_JSON, "")
    monkeypatch.setattr(subprocess, "run", run)
    return calls


def _start_api(fake, text="안녕"):
    """설정과 상관없이 가짜 세션 하나를 더 띄운다 → sid."""
    got = fake.start(text, "i1x1", cwd="/tmp")
    assert got.rc == 0, got.out
    return next(r["sid"] for r in fake.live() if r["bg"] == got.id8)


def test_registry_rows_merge(fake, monkeypatch):
    _claude_session(monkeypatch)
    _put("both")
    mine = sessguard._claude_rows(lambda pid: "100")
    assert sessguard.registry_rows(lambda pid: "100") == mine
    before = dispatch.agents()
    sid = _start_api(fake)
    rows = sessguard.registry_rows(lambda pid: "100")
    new, = [r for r in rows if r["sid"] == sid]
    assert len(rows) == len(mine) + 1 and set(new) == set(mine[0])
    after = dispatch.agents()
    added, = [a for a in after if a["sid"] == sid]
    assert len(after) == len(before) + 1 and added["kind"] == claude_run.BG_KIND and set(added) == set(before[0])


def test_registry_rows_without_claude_folder(fake, monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", str(tmp_path / "없는 폴더"))
    sid = _api_sid(fake)
    assert [r["sid"] for r in sessguard.registry_rows()] == [sid]


def test_claude_is_not_asked_when_off(fake):
    """`driver.on` 이 api 면 `claude agents` 를 부르지 않는다(`_no_claude` 가 부르면 진다)."""
    sid = _api_sid(fake)
    assert [a["sid"] for a in dispatch.agents()] == [sid]
    assert [a["sid"] for a in dispatch.agents_all()] == [sid]


def test_setting_api_without_the_plugin_still_asks_claude(monkeypatch):
    calls = _claude_session(monkeypatch)
    _put("api")
    assert [a["id"] for a in dispatch.agents()] == ["cccccccc"] and len(calls) == 1


def test_one_live_session_guard_sees_api(fake, conn):
    iid = tracker.create(conn, "산 세션 하나", size="M")
    sid = _api_sid(fake)
    tracker.bg_launch_add(conn, sid[:8], driver="api")
    tracker.add_session(conn, iid, "lbl", sid, sid[:8])
    v = sessguard.check_start(conn, iid)
    assert not v.ok and sid[:8] in v.reason


def test_live_failure_is_not_empty(fake, monkeypatch):
    monkeypatch.setenv("FAKEDRV_FAIL", "live")
    with pytest.raises(sessguard.RegistryError, match="FAKEDRV_FAIL"):
        sessguard.registry_rows()
    for ask in (dispatch.agents, dispatch.agents_all):
        with pytest.raises(RuntimeError, match="FAKEDRV_FAIL"):
            ask()


def test_load_failure_is_not_empty(monkeypatch):
    def boom():
        raise driver._LoadError("구동기 플러그인을 못 실었다")
    monkeypatch.setattr(driver, "_ensure", boom)
    with pytest.raises(sessguard.RegistryError, match="못 실었다"):
        sessguard.registry_rows()
    for ask in (dispatch.agents, dispatch.agents_all):
        with pytest.raises(RuntimeError, match="못 실었다"):
            ask()


def _api_issue(conn, title="구동기가 깨진 동안"):
    """끝난 표시가 없는 API 회차 하나가 묶인 이슈 — 구동기는 싣지 않은 채다."""
    iid = tracker.create(conn, title, size="M")
    sid = driver.new_sid()
    tracker.bg_launch_add(conn, sid[:8], driver="api")
    tracker.add_session(conn, iid, "lbl", sid, sid[:8])
    return iid, sid[:8]


def test_broken_driver_holds_its_issue(conn, monkeypatch):
    monkeypatch.setattr(plugin_registry, "driver_failures", lambda: "apirun: 부서짐")
    iid, bg = _api_issue(conn)
    v = sessguard.check_start(conn, iid)
    assert not v.ok and "apirun: 부서짐" in v.reason and bg in v.reason
    assert sessguard.check_start(conn, iid, caller=bg, wake=True).ok      # 자기를 이어 깨우는 호출은 세지 않는다


def test_broken_driver_leaves_other_issues(conn, monkeypatch):
    monkeypatch.setattr(plugin_registry, "driver_failures", lambda: "apirun: 부서짐")
    iid = tracker.create(conn, "Claude 회차만", size="M")
    tracker.add_session(conn, iid, "lbl", _CLAUDE_SID, "cccccccc")
    assert sessguard.check_start(conn, iid).ok


def test_removed_plugin_holds_nothing(conn):
    assert plugin_registry.driver_failures() == ""
    iid, _bg = _api_issue(conn)
    assert sessguard.check_start(conn, iid).ok


def test_unrelated_failure_with_a_working_driver_holds_nothing(fake, conn, monkeypatch):
    monkeypatch.setattr(plugin_registry, "driver_failures", lambda: "남의것: 켤 목록에 있는데 못 찾았다")
    iid, _bg = _api_issue(conn)
    assert sessguard.check_start(conn, iid).ok


def test_lookup_and_records(fake):
    sid = _api_sid(fake)
    row = peersock.lookup(sid)
    assert os.path.exists(row["sock"]) and set(row) == {"pid", "sock", "status", "cwd", "name"}
    path = transcript.path_for(sid)
    assert path == fake.rows(sid) and transcript.path_for(sid) == path
    assert sid in transcript.sid_names(ttl=0)
    assert transcript.look_fresh(bg=sid[:8]) == sid and transcript.look_fresh(sid) == sid
    fake.stop(sid[:8])
    assert peersock.lookup(sid) is None and transcript.path_for(sid) == path


def test_lookup_failure_is_not_missing(fake, monkeypatch):
    sid = _api_sid(fake)
    monkeypatch.setenv("FAKEDRV_FAIL", "live")
    with pytest.raises(peersock.RegistryError, match="FAKEDRV_FAIL"):
        peersock.lookup(sid)


def test_finished_session_state(fake):
    bg = _api_sid(fake)[:8]
    assert sessionlist.job_state(bg)["state"] == "working"
    assert bg not in {a["id"] for a in claude_run.finished(dispatch.agents_all())}
    assert fake.stop(bg)[0]
    job = sessionlist.job_state(bg)
    assert job["state"] == "done" and job["updatedAt"].endswith("Z")
    woke = sessionwake.job_state(bg)
    assert woke["state"] == "done" and abs(woke["updatedAt"] - time.time()) < 60
    assert bg in {a["id"] for a in claude_run.finished(dispatch.agents_all())}


def test_job_state_failure_is_broken_not_missing(fake, monkeypatch):
    bg = _api_sid(fake)[:8]
    monkeypatch.setenv("FAKEDRV_FAIL", "live")
    assert sessionlist.job_state(bg) == sessionlist.JOB_BROKEN
    assert sessionwake.job_state(bg) is None
    assert sessionlist.job_state("cccccccc") is None          # 제 것이 아닌 id 는 구동기의 산 목록을 안 묻는다


def test_deferred_stop_of_api_session(fake):
    old, new = _start_api(fake)[:8], _start_api(fake)[:8]
    later = work._now(600)
    s = _core().session(next(r["sid"] for r in fake.live() if r["bg"] == old))
    with _core()._locked():
        _core()._write(dict(s, asks=[1]))                        # 일하는 중(답 기다림)
    got = dispatch._h_stop({"bg_id": old, "idle_by": later, "if_alive": new})
    assert got[1] == "held" and len(fake.live()) == 2
    with _core()._locked():
        _core()._write(dict(s, asks=[]))
    got = dispatch._h_stop({"bg_id": old, "idle_by": later, "if_alive": new})
    assert got[1] == "done" and [r["bg"] for r in fake.live()] == [new]


def test_no_plugin_no_extra_reads(monkeypatch):
    """콘솔 밖 프로세스에 구동기 플러그인이 없으면 켠 목록을 한 번만 읽고, 설정(DB)은 안 읽는다."""
    monkeypatch.setattr(plugin_registry, "_ALL_RAN", False)
    monkeypatch.setattr(driver, "_ready", False)
    calls, real = [], plugin_registry.config.enabled_plugin_dirs
    monkeypatch.setattr(plugin_registry.config, "enabled_plugin_dirs", lambda *a, **k: calls.append(1) or real(*a, **k))
    monkeypatch.setattr(driver, "enabled", lambda *a: pytest.fail("설정을 읽었다"))
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, "[]", ""))
    for _ in range(100):
        assert transcript.path_for(_CLAUDE_SID) is None
        assert sessguard.registry_rows() == []
    assert dispatch.agents() == [] and dispatch.agents_all() == []
    assert calls == [1]


# ── 깨진 구동기와 도는 Claude 세션을 없다고 읽지 않는다 ──

def test_running_claude_sessions_stay_listed_under_api(fake, monkeypatch):
    """`driver.on` 이 api 여도 등록부에 산 Claude 세션이 있으면 `claude agents` 에도 묻는다."""
    sid = _api_sid(fake)
    calls = _claude_session(monkeypatch)
    assert [a["sid"] for a in dispatch.agents()] == [_CLAUDE_SID, sid]
    assert [a["sid"] for a in dispatch.agents_all()] == [_CLAUDE_SID, sid]
    assert len(calls) == 2


def test_unreadable_claude_registry_is_not_empty_under_api(fake, monkeypatch):
    def boom(*a, **k):
        raise sessguard.RegistryError("등록부를 못 읽었다")
    monkeypatch.setattr(sessguard, "_claude_rows", boom)
    for ask in (dispatch.agents, dispatch.agents_all):
        with pytest.raises(RuntimeError, match="등록부"):
            ask()


def test_deferred_stop_sees_claude_successor_under_api(fake, monkeypatch):
    old = _api_sid(fake)[:8]
    _claude_session(monkeypatch)
    got = dispatch._h_stop({"bg_id": old, "if_alive": "cccccccc"})
    assert got[1] == "done" and fake.live() == []


def test_chat_delete_stops_the_running_claude_session_under_api(fake, conn, monkeypatch):
    _claude_session(monkeypatch)
    iid = _archived_chat(conn, "cccccccc", _CLAUDE_SID, "")
    stopped = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: stopped.append(bg) or (True, ""))
    monkeypatch.setattr(sessguard, "terminal_bg", lambda bg: False)
    plainchat.delete(conn, iid, {a["id"]: a for a in dispatch.agents()})
    assert stopped == ["cccccccc"]


@pytest.mark.parametrize("on, kept", [("api", True), ("claude", False)])
def test_session_ctl_sweep_under_api(fake, monkeypatch, on, kept):
    """claude 를 끈 관제소는 끝난 Claude 세션이 목록에 안 실린다 — 그 멈춤 표식을 쓸지 않는다."""
    gone = "eeee0000-0000-4000-8000-000000000002"
    os.makedirs(os.path.join(sessionctl.root(), gone))
    _put(on)
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    console._sweep_session_ctl()
    assert (gone in os.listdir(sessionctl.root())) is kept


def test_session_ctl_sweep_without_plugin_is_unchanged(monkeypatch):
    gone = "eeee0000-0000-4000-8000-000000000002"
    os.makedirs(os.path.join(sessionctl.root(), gone))
    _put("api")
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    console._sweep_session_ctl()
    assert gone not in os.listdir(sessionctl.root())


def _archived_chat(conn, bg, sid, driver_name):
    iid, _made = plainchat.create(conn, "지울 대화", repo="none", nonce="")
    tracker.bg_launch_add(conn, bg, driver=driver_name)
    tracker.add_session(conn, iid, "lbl", sid, bg)
    plainchat._set(conn, iid, turn="", archived_at=tracker._now())
    return iid


@pytest.fixture
def broken(monkeypatch, tmp_path):
    helpers.broken_driver(monkeypatch, tmp_path)


def _lease(conn, old, new, *, old_driver="", new_driver=""):
    iid = tracker.create(conn, "인계", size="M")
    for bg, name in ((old, old_driver), (new, new_driver)):
        tracker.bg_launch_add(conn, bg, driver=name)
    tracker.lease_add(conn, iid, "relay", old, new)
    return iid


_LATER = "2999-01-01T00:00:00"


@pytest.mark.parametrize("state", ["broken", "off"])
def test_lease_of_unseen_api_generation_stays_open(conn, request, state):
    if state == "broken":
        request.getfixturevalue("broken")
    old_gone = _lease(conn, "aaaa0001", "bbbb0001", old_driver="api")
    new_gone = _lease(conn, "aaaa0002", "bbbb0002", new_driver="api")
    claude = _lease(conn, "aaaa0003", "bbbb0003")
    live = [{"bg": "aaaa0002"}]
    sessguard.resolve_leases(conn, registry=lambda: live, now=_LATER, stop=lambda bg: None)
    held = {iid for iid in (old_gone, new_gone, claude) if tracker.leases_open(conn, iid)}
    assert held == ({old_gone, new_gone} if state == "broken" else set())


@pytest.mark.parametrize("state", ["broken", "off"])
def test_chat_delete_is_refused_while_the_driver_is_broken(conn, request, state):
    if state == "broken":
        request.getfixturevalue("broken")
    iid = _archived_chat(conn, "dddd0001", driver.new_sid(), "api")
    if state == "off":
        plainchat.delete(conn, iid, {})
        assert tracker.get(conn, iid) is None
        return
    with pytest.raises(plainchat.Refused, match="부서짐"):
        plainchat.delete(conn, iid, {})
    assert tracker.get(conn, iid) is not None


@pytest.mark.parametrize("state, name, ok", [("broken", "api", False), ("broken", "", True), ("off", "api", True)])
def test_stop_confirm_of_unseen_api_session(conn, request, state, name, ok):
    if state == "broken":
        request.getfixturevalue("broken")
    tracker.bg_launch_add(conn, "dddd0002", driver=name)
    got, why = sessguard.stop_confirm("dddd0002", stop=lambda bg: (True, "stopped"), registry=lambda: [])
    assert got is ok
    assert why == "정지 확인" if ok else ("확인하지 못했다" in why and "부서짐" in why)


@pytest.mark.parametrize("card", [False, True])
@pytest.mark.parametrize("state", ["broken", "off"])
def test_answer_to_unseen_api_session_stays_pending(conn, request, state, card):
    if state == "broken":
        request.getfixturevalue("broken")
    sid = driver.new_sid()
    tracker.bg_launch_add(conn, sid[:8], driver="api")
    rid, key = (_card(conn, sid), "") if card else _ask(conn, sid)
    got = permask.answer_card(conn, rid, {"q": "a"}) if card else permask.answer(conn, key, "allow")
    assert got == (False, "undelivered")
    assert permask.get(conn, rid)["state"] == "pending"


@pytest.mark.parametrize("card", [False, True])
def test_claude_answer_is_recorded_while_the_driver_is_broken(conn, broken, card):
    sid = driver.new_sid()
    tracker.bg_launch_add(conn, sid[:8])
    rid, key = (_card(conn, sid), "") if card else _ask(conn, sid)
    got = permask.answer_card(conn, rid, {"q": "a"}) if card else permask.answer(conn, key, "allow")
    assert got == (True, "")


# ── 사라진 API 세션, 한 세션만 읽기, 한 번 도는 세션, 일하는 중 ──

def test_killed_session_is_cut_and_stopped_one_is_done(fake):
    died, stopped = _api_sid(fake), _start_api(fake)
    s = _core().session(died)
    assert _core()._kill(s["pid"], s["proc_start"])
    assert fake.stop(stopped[:8])[0]
    assert sessionlist.ended_shape(sessionlist.job_state(died[:8])) == sessionlist.ENDED_CUT
    assert sessionlist.ended_shape(sessionlist.job_state(stopped[:8])) == sessionlist.ENDED_DONE
    rows = {r["sid"]: (r["pid"], r["state"]) for r in driver.live_rows(ended=True)}
    assert rows == {died: (0, "working"), stopped: (0, "done")}


def test_job_state_reads_only_its_session(fake, monkeypatch):
    bg = _api_sid(fake)[:8]
    _start_api(fake)
    core, read = _core(), []
    real = core._read
    monkeypatch.setattr(core, "_read", lambda sid: read.append(sid[:8]) or real(sid))
    with monkeypatch.context() as m:                            # `fake` 정리가 `live` 를 쓰므로 먼저 되돌린다
        m.setattr(fake, "live", lambda ended=False: pytest.fail("모든 세션을 읽었다"))
        assert driver.job_state(bg)["state"] == "working"
    assert set(read) == {bg}


def test_once_session_runs_one_turn_and_exits(fake):
    got = fake.start("안녕", "i1x1", cwd="/tmp", once=True)
    assert (got.rc, got.id8) == (0, "") and fake.live() == []
    row, = fake.live(ended=True)
    assert (row["pid"], row["state"], row["sock"]) == (0, "done", "") and fake.rows(row["sid"])


def test_fake_reports_busy_while_it_works(fake):
    sid = _start_api(fake, _core().BUSY_WORD)
    row, = fake.live()
    assert row["status"] == "busy" and row["state"] == "working"
    fake.send(row["sock"], "다음")
    assert fake.live()[0]["status"] == "idle"


def test_unreadable_record_leaves_a_line(fake, monkeypatch, capsys):
    sid = _api_sid(fake)

    def boom(*a):
        raise OSError("디스크")
    monkeypatch.setattr(fake, "rows", boom)
    monkeypatch.setattr(fake, "row_names", boom)
    transcript._PATH_MEMO.clear()
    assert transcript.path_for(sid) is None
    assert sid not in transcript.sid_names(ttl=0)
    assert capsys.readouterr().err.count("디스크") == 2


# ── handoff-relay 는 Claude 만 띄운다 ──

@pytest.mark.parametrize("name, code", [("api", 409), ("", 200)])
def test_relay_permit_refuses_api_caller(conn, name, code):
    tracker.bg_launch_add(conn, "dddd0003", driver=name)
    got, obj = issues.handle_relay_api("permit", "dddd0003")
    assert got == code, obj
    if code == 409:
        assert obj["msg"].startswith("refused: ") and "API" in obj["msg"]


# ── 코드 우편은 구동기를 못 물으면 거절로 답한다 ──

@pytest.mark.parametrize("mode", ["session", "resume"])
def test_code_mail_answers_409_when_the_work_refuses(monkeypatch, tmp_path, mode):
    """앞 검사를 지난 뒤 `code_mail` 일이 거절하면 예외가 새지 않고 409 와 사유다."""
    def refuse(*a):
        raise work.Refused("세션 주인을 못 물었다")
    monkeypatch.setattr(dispatch, "post_code_mail", refuse)
    sid = driver.new_sid()

    agents_all = [{"id": sid[:8], "sid": sid, "pid": "", "cwd": str(tmp_path)}]
    code, obj = codesend.send(_basket(mode, sid), agents=None, where={}, conn=None, launch=None,
                              resume=lambda *a: pytest.fail("이어 띄웠다"), agents_all=agents_all)
    assert code == 409 and "못 물었다" in obj["error"]
    assert sid not in sessionchat._waking


# ── 고른 API 모델이 이슈 발사에 실린다 ──

def _preset_issue(conn, model, effort=""):
    iid = tracker.create(conn, "모델을 정해 둔 이슈", size="S")
    conn.execute("UPDATE issue SET launch_model=?, launch_effort=? WHERE id=?", (model, effort, iid))
    conn.commit()
    return iid


def _launch_issue(conn, path, iid, model):
    """이슈 발사 길 둘 — 자동(`_auto_launch`)과 사람 손(`handle_session_launch`, 폼 값). 구동기가 받은 값(세션)을 돌려준다."""
    if path == "auto":
        got = issues._auto_launch(conn, iid, None, auto_next=False, by="answer")
        assert got.startswith("launched"), got
    else:
        code, body, _loc = issues.handle_session_launch(iid, {"model": [model], "pf_force": ["1"]})
        assert code in (200, 302, 303), body
    row, = _core().FakeDriver().live()
    return _core().session(row["sid"])


@pytest.mark.parametrize("path", ["auto", "hand"])
def test_saved_api_model_reaches_the_driver(fake, conn, path):
    iid = _preset_issue(conn, "fake-big", "high")
    got = _launch_issue(conn, path, iid, "fake-big")
    assert got["model"] == "fake-big"
    if path == "auto":
        assert got["effort"] == "high"


def test_one_click_options_keep_the_api_model(fake, conn):
    iid = _preset_issue(conn, "fake-big")
    assert issues.manual_launch_opts(conn, iid)["model"] == "fake-big"


@pytest.mark.parametrize("on, model", [("api", "gpt-none"), ("claude", "fake-big")])
def test_value_outside_the_lists_falls_to_the_setting(fake, conn, on, model):
    """어느 구동기도 모르는 값, 그리고 claude 만 켠 관제소의 API 값은 종전대로 설정 기본이다."""
    _put(on)
    iid = _preset_issue(conn, model, "nope")
    d = defaults.load(conn, "launch")
    got = issues.manual_launch_opts(conn, iid)
    assert (got["model"], got["effort"]) == (d["launch.model"], d["launch.effort"])


def _fold(conn, iid):
    opts = issues.manual_launch_opts(conn, iid)
    return issues.launch_fold("t", tracker.get(conn, iid), opts)


def test_launch_form_offers_the_driver_models(fake, conn):
    html = _fold(conn, _preset_issue(conn, "fake-big"))
    assert _values(html, "model") == ["-", "fake-small", "fake-big"] and _selected(html, "model") == ("fake-big", "fake-big")
    assert _values(html, "effort") == ["-", "low", "high"]
    _put("both")
    assert _values(_fold(conn, _preset_issue(conn, "fake-big")), "model") == \
        [v for v, _label in issues.SESSION_MODEL_OPTIONS] + ["fake-small", "fake-big"]


@pytest.mark.parametrize("on, default, asked, shown", [
    ("api", "claude", "opus", "fake-small"), ("both", "api", "opus", "fake-small"), ("both", "claude", "opus", "opus"),
    ("both", "claude", "fake-big", "opus"), ("api", "claude", "", "fake-small")])
def test_launch_form_starts_at_what_would_really_launch(fake, conn, on, default, asked, shown):
    _put(on)
    _setting("driver.default", default)
    html = _fold(conn, _preset_issue(conn, asked))
    assert _selected(html, "model")[0] == shown
    coord = issues._coord_form_fields("t", tracker.get(conn, _preset_issue(conn, "")), "", {"launch.model": asked or "-", "launch.effort": "max"})
    assert _selected(coord, "model")[0] == shown


def test_launch_form_keeps_and_marks_a_setting_no_driver_knows(conn):
    """플러그인을 뺀 뒤 설정에 남은 모델 — 첫 보기로 서서 다른 값으로 읽히지 않는다."""
    fields = issues._launch_selects("fake-big", "turbo")
    assert _selected(fields[0], "model") == ("fake-big", "fake-big (지금 못 쓰는 모델)")
    assert _selected(fields[1], "effort") == ("turbo", "turbo (지금 못 쓰는 effort)")


@pytest.mark.parametrize("on", ["claude", "api"])
def test_launch_form_without_plugin_is_unchanged(conn, on):
    _put(on)
    iid = _preset_issue(conn, "fake-big")
    html = _fold(conn, iid)
    assert "fake-" not in html
    assert issues._form_options(issues.SESSION_MODEL_OPTIONS, driver.model_names(conn)) == list(issues.SESSION_MODEL_OPTIONS)
    assert issues._form_options(issues.SESSION_EFFORT_OPTIONS, driver.effort_names(conn)) == list(issues.SESSION_EFFORT_OPTIONS)


# ── 바꿔 띄운 모델은 그대로 적는다 ──

def _claude_launches(monkeypatch, bg="c1a0de01"):
    """Claude 몸통만 갈아 끼운다 — 구동기가 받은 인자를 담아 돌려준다."""
    seen = {}
    monkeypatch.setattr(dispatch, "_launch_now",
                        lambda **kw: seen.update(kw) or ("cl", 0, f"backgrounded · {bg} · cl"))
    return seen


def _setting(key, value):
    conn = tracker.connect()
    try:
        defaults.put(conn, key, value)
    finally:
        conn.close()


def _claude_default(fake):
    _put("both")
    _setting("driver.default", "claude")


def _swaps(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid) if "띄웠다(고른 값" in r["text"]]


def _rows(conn, iid):
    return [(s["model"], s["effort"]) for s in tracker.sessions_for(conn, iid)]


@pytest.mark.parametrize("setting, got", [("sonnet", "sonnet"), ("-", claude_run.MODELS[0]), ("fake-big", claude_run.MODELS[0])])
def test_claude_replacement_is_the_setting_model(fake, conn, setting, got):
    tracker.setting_set(conn, "launch.model", setting)
    assert driver.fit("claude", "fake-big", "high") == (got, "high")


def test_result_says_what_was_replaced_only_when_it_was(fake):
    res = dispatch.run_claude("안녕", "i1x1", issue_id=None, model="opus", effort="max")
    used, note = dispatch.replaced(res)
    assert res[1] == 0 and used == {"model": "fake-small", "effort": ""}
    assert note == ("API 구동기에 없는 모델이라 fake-small 모델로 띄웠다(고른 값 opus) · "
                    "API 구동기에 없는 effort 라 effort 지정 없이 띄웠다(고른 값 max)")
    for kw in ({"model": "fake-big", "effort": "high"}, {}):
        res = dispatch.run_claude("안녕", "i1x1", issue_id=None, **kw)
        assert type(res) is tuple and dispatch.replaced(res) == ({}, ""), kw


def test_claude_result_is_a_plain_tuple(monkeypatch):
    _claude_launches(monkeypatch)
    res = dispatch.run_claude("안녕", "i1x1", issue_id=None, model="sonnet", effort="high")
    assert type(res) is tuple and dispatch.replaced(res) == ({}, "")


@pytest.mark.parametrize("path", ["auto", "hand"])
def test_issue_launch_records_the_api_model_used(fake, conn, path):
    iid = _preset_issue(conn, "opus", "max")
    if path == "auto":
        got = issues._auto_launch(conn, iid, None, auto_next=False, by="answer")
        assert got.startswith("launched") and "고른 값 opus" in got and "판에 정한 값" not in got, got
    else:
        code, body, _loc = issues.handle_session_launch(iid, {"model": ["opus"], "effort": ["max"], "pf_force": ["1"]})
        assert code in (200, 302, 303), body
    assert _rows(conn, iid) == [("fake-small", "")]
    line, = _swaps(conn, iid)
    assert line.startswith("[발사 옵션] API 구동기에 없는 모델이라 fake-small 모델로 띄웠다(고른 값 opus)")
    assert not [r for r in tracker.logs(conn, iid) if "판에 정한 값으로 띄웠다" in r["text"]]


@pytest.mark.parametrize("path", ["auto", "hand"])
def test_issue_launch_records_the_claude_model_used(fake, conn, monkeypatch, path):
    _claude_default(fake)
    _setting("launch.model", "sonnet")
    seen = _claude_launches(monkeypatch)
    iid = _preset_issue(conn, "fake-big", "high")
    if path == "auto":
        got = issues._auto_launch(conn, iid, None, auto_next=False, by="answer")
        assert got.startswith("launched") and "고른 값 fake-big" in got, got
    else:
        code, body, _loc = issues.handle_session_launch(iid, {"model": ["fake-big"], "effort": ["high"], "pf_force": ["1"]})
        assert code in (200, 302, 303), body
    assert seen["model"] == "sonnet"
    assert _rows(conn, iid) == [("sonnet", "high")]
    line, = _swaps(conn, iid)
    assert line == "[발사 옵션] Claude 구동기에 없는 모델이라 sonnet 모델로 띄웠다(고른 값 fake-big)"


@pytest.mark.parametrize("path", ["auto", "hand"])
def test_nothing_replaced_leaves_no_line(fake, conn, path):
    iid = _preset_issue(conn, "fake-big", "high")
    _launch_issue(conn, path, iid, "fake-big")
    assert _rows(conn, iid)[0][0] == "fake-big" and _swaps(conn, iid) == []


@pytest.mark.parametrize("on, asked, used", [("api", "opus", "fake-small"), ("claude", "fake-big", "sonnet")])
def test_coordinator_records_the_model_used(fake, conn, monkeypatch, on, asked, used):
    import coord
    if on == "claude":
        _claude_default(fake)
        _setting("launch.model", "sonnet")
        _claude_launches(monkeypatch)
    monkeypatch.setattr(dispatch, "launch_place", lambda *a, **k: ("/tmp", ""))
    iid = tracker.create(conn, "조정 이슈", size="M", tags="조정")
    ok, line = coord._launch_new(conn, iid, who="사람", text="", model=asked, effort="", gen=1, why="시험", run=None,
                                 registry=lambda: [])
    assert ok, line
    assert [m for m, _e in _rows(conn, iid)] == [used]
    logs = [r["text"] for r in tracker.logs(conn, iid)]
    assert any(f"발사({used}·" in t for t in logs), logs
    assert len(_swaps(conn, iid)) == 1 and f"고른 값 {asked}" in _swaps(conn, iid)[0]


@pytest.mark.parametrize("on, asked, used", [("api", "opus", "fake-small"), ("claude", "fake-big", "sonnet")])
def test_batch_records_the_model_used(fake, monkeypatch, on, asked, used):
    import batch
    if on == "claude":
        _claude_default(fake)
        _setting("launch.model", "sonnet")
        _claude_launches(monkeypatch)
    ok, detail, _burn = batch._launch_session({"id": 7, "key": "k"}, {}, "일", "/tmp", asked, None)
    assert ok, detail
    first, opts, note = detail.split("\n")
    assert opts == f"model {used}" and f"고른 값 {asked}" in note
    assert tracker._LAUNCH_DETAIL_RE.match(first)


@pytest.mark.parametrize("on, asked, used", [("api", "opus", "fake-small"), ("claude", "fake-big", "sonnet")])
def test_chat_record_of_a_found_session_uses_that_drivers_model(fake, conn, on, asked, used):
    if on == "claude":
        _claude_default(fake)
        _setting("launch.model", "sonnet")
    iid, _made = plainchat.create(conn, "대화", repo="none", nonce="")
    tracker.bg_launch_add(conn, "abcd0001", driver="api" if on == "api" else "")
    tracker.update(conn, iid, launch_model=asked)
    issue = tracker.get(conn, iid)
    assert plainchat._record(conn, issue, "abcd0001", plainchat._opts(conn, issue)).kind == "ok"
    assert [m for m, _e in _rows(conn, iid)] == [used]
    assert len(_swaps(conn, iid)) == 1


# ── 저장해 둔 모델은 지우지 않는다 ──

def _selected(html, name):
    block = re.search(rf'<select name="{name}"[^>]*>(.*?)</select>', html, re.S).group(1)
    return re.search(r'<option value="([^"]*)" selected>([^<]*)</option>', block).groups()


def _values(html, name):
    return re.findall(r'<option value="([^"]*)"', re.search(rf'<select name="{name}"[^>]*>(.*?)</select>', html, re.S).group(1))


@pytest.mark.parametrize("state", ["raise", "off"])
def test_editing_the_issue_keeps_a_model_no_driver_knows(conn, request, monkeypatch, state):
    if state == "raise":
        d = request.getfixturevalue("fake")
        monkeypatch.setattr(d, "models", lambda: (_ for _ in ()).throw(RuntimeError("곳이 안 답한다")))
    iid = _preset_issue(conn, "fake-big", "turbo")
    conn.execute("UPDATE issue SET kind='normal' WHERE id=?", (iid,))
    conn.commit()
    _code, html = issues.render_issue_detail("tok", iid)
    model, effort = _selected(html, "launch_model"), _selected(html, "launch_effort")
    assert model == ("fake-big", "fake-big (지금 못 쓰는 모델)")
    assert effort == ("turbo", "turbo (지금 못 쓰는 effort)")

    issues.handle_update(iid, {"title": ["고친 제목"], "state": ["open"], "size": ["S"], "launch_preset_form": ["1"],
                               "launch_model": [model[0]], "launch_effort": [effort[0]]})
    row = tracker.get(conn, iid)
    assert (row["title"], row["launch_model"], row["launch_effort"]) == ("고친 제목", "fake-big", "turbo")

    assert not tracker.update(conn, iid, launch_model="딴-모델")
    assert not tracker.update(conn, iid, launch_effort="딴-노력")
    row = tracker.get(conn, iid)
    assert (row["launch_model"], row["launch_effort"]) == ("fake-big", "turbo")


# ── 기본 모델 보기는 실제로 띄울 값 ──

def test_menu_and_new_chat_show_what_would_launch(fake, conn):
    import plainpage
    import talkview
    _setting("launch.model", "opus")
    iid = tracker.create(conn, "기본 모델", size="M")
    facts = talkview._menu_facts(conn, iid, tracker.get(conn, iid))
    assert facts["dm"] == "fake-small"
    models, first, _src = plainpage._models(conn)
    assert first == ("fake-small", "-") and first in models             # 「-」(지정 안 함)은 그대로다
    _setting("launch.effort", "max")
    assert plainpage._models(conn)[1] == ("fake-small", "")             # 구동기가 안 받는 effort 는 빈다


# ── Claude 에만 있는 기능과 화면을 가린다 — 세션마다 ──

def test_can_follows_the_owner(fake):
    sid = _api_sid(fake)
    for feature in ("swap_model", "rename", "attach"):
        assert not driver.can(sid, feature) and not driver.can(sid[:8], feature), feature
        assert driver.can(driver.new_sid(), feature) and driver.can("", feature), feature


def test_unanswered_owner_keeps_the_given_fallback(fake, monkeypatch, capsys):
    monkeypatch.setattr(fake, "owns", lambda x: (_ for _ in ()).throw(RuntimeError("곳이 안 답한다")))
    with pytest.raises(driver.DriverError):
        driver.can(driver.new_sid(), "swap_model")
    assert driver.shows("0123abcd", "swap_model", False) is False and driver.shows("0123abcd", "attach", True) is True
    assert "세션 주인을 못 물었다" in capsys.readouterr().err


def _api_issue_session(conn, fake):
    sid = _api_sid(fake)
    iid = tracker.create(conn, "API 세션", size="M")
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sid, bg_id=sid[:8])
    return iid, sid


def _swap(conn, iid, sid, monkeypatch):
    stops = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda b: pytest.fail("Claude 몫에 닿았다"))
    got = sessionacts.act(conn, iid, "model", {"sid": [sid], "how": ["swap"], "model": ["opus"], "effort": ["high"]},
                          agents={}, agents_err="", agents_all=dict, registry=sessguard.registry_rows(), resume=None,
                          stop_session=lambda bg: stops.append(bg) or (True, ""))
    return got, stops


def test_model_swap_of_an_api_session_is_refused_before_the_kill(fake, conn, monkeypatch):
    iid, sid = _api_issue_session(conn, fake)
    got, stops = _swap(conn, iid, sid, monkeypatch)
    assert got == (409, {"error": "이 구동기는 뜬 세션의 모델을 못 바꾼다"})
    assert stops == [] and [r["sid"] for r in fake.live()] == [sid]
    assert tracker.get(conn, iid)["launch_model"] == ""


def test_model_swap_with_an_unanswered_owner_says_why(fake, conn, monkeypatch):
    iid, sid = _api_issue_session(conn, fake)
    registry = sessguard.registry_rows()
    monkeypatch.setattr(fake, "owns", lambda x: (_ for _ in ()).throw(RuntimeError("곳이 안 답한다")))
    stops = []
    code, obj = sessionacts.act(conn, iid, "model", {"sid": [sid], "how": ["swap"], "model": ["opus"], "effort": ["high"]},
                                agents={}, agents_err="", agents_all=dict, registry=registry, resume=None,
                                stop_session=lambda bg: stops.append(bg) or (True, ""))
    assert code == 502 and "세션 주인을 못 물었다" in obj["error"] and stops == []


def _dock(conn, iid, sid):
    code, html = talkview.render_flow(conn, iid, sid=sid, token="t", agents={}, registry=sessguard.registry_rows())
    assert code == 200, html
    return html


def test_talk_dock_of_an_api_session_offers_no_model_menu(fake, conn, monkeypatch):
    iid, sid = _api_issue_session(conn, fake)
    monkeypatch.setattr(sessionchat, "statusline_of", lambda *a: {"model": {"display_name": "Fake Big"}})
    monkeypatch.setattr(sessionchat, "_statusline_mtime", lambda *a: 1.0)
    html = _dock(conn, iid, sid)
    assert 'data-noswap="1"' in html and 'data-opts=""' in html
    assert '<span class="sl-m">Fake Big</span>' in html and 'data-act="model"' not in html

    claude = driver.new_sid()
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=claude, bg_id=claude[:8])
    html = _dock(conn, iid, claude)
    assert 'data-noswap="0"' in html and '<button type="button" class="sl-m" data-act="model"' in html


def test_talk_pane_of_an_api_session_says_nothing_about_statusline(fake, conn):
    """statusline 값 파일은 Claude 만 쓴다 — 산 API 세션은 줄이 없고 끝난 세션은 끝났다는 말만 한다."""
    iid, sid = _api_issue_session(conn, fake)
    assert "statusline" not in _dock(conn, iid, sid)
    assert "statusline" not in sessionchat.render_fragment(conn, iid, sid, token="t", agents={}, registry=sessguard.registry_rows())[1]
    fake.stop(sid[:8])
    html = _dock(conn, iid, sid)
    assert sessionchat.SL_GONE in html and sessionchat.SL_GONE_NONE not in html

    claude = driver.new_sid()
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=claude, bg_id=claude[:8])
    assert sessionchat.SL_NOFILE in _dock(conn, iid, claude)


@pytest.mark.parametrize("ledger", ["api", ""])
def test_talk_pane_without_the_ledger_driver_says_so(conn, ledger):
    """플러그인을 뺀 뒤의 API 세션 — 곧 읽는다고 약속하지 않는다. Claude 세션의 글은 그대로다."""
    sid = driver.new_sid()
    iid = tracker.create(conn, "세션", size="M")
    tracker.bg_launch_add(conn, sid[:8], driver=ledger)
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sid, bg_id=sid[:8])
    html = _dock(conn, iid, sid)
    gone = sessionchat.NOW_NODRIVER.format(name="API")
    assert ('data-rest="nodriver"' in html) is bool(ledger)          # 폰은 이 표지가 있는 지금 줄만 보인다
    assert (gone in html, sessionchat.NOW_TEXT["new"] in html, "statusline" in html) == (
        (True, False, False) if ledger else (False, True, True))


def test_now_line_when_the_driver_broke():
    """플러그인이 깨져 산 세션 목록을 못 읽어도(「상태 모름」) 까닭을 말한다. 산 행이 있는 상태는 그대로 둔다."""
    assert "실리지 않아" in sessionchat._now_html({"kind": "unknown", "nodriver": "API"})
    assert "실리지 않아" not in sessionchat._now_html({"kind": "busy", "nodriver": "API"})


def test_resting_api_session_reads_resting_on_the_session_list(fake, conn, monkeypatch):
    iid, sid = _api_issue_session(conn, fake)
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **k: subprocess.CompletedProcess(argv, 128, "", "")
                        if argv[0] == "git" else pytest.fail(f"바깥에 닿았다: {argv}"))      # 목록이 저장소를 묻는다

    def row():
        return next(r for r in sessionlist._assembled(False, dt.datetime.now())[0][0] if r["sid"] == sid)
    r = row()
    assert (r["status"], r["kind"], r["group"], r["live"]) == ("쉬는 중", "idle", "work", True)
    assert sessionlist.mark(["idle"]) == sessionlist.mark(["merge"]) != sessionlist.mark(["working"])
    fake.send(fake.live()[0]["sock"], "바쁘게")
    r = row()
    assert (r["status"], r["kind"], r["group"]) == ("일하는 중", "working", "work")


# ── 폴더 신뢰는 Claude 로 갈 발사에만 묻는다 ──

@pytest.mark.parametrize("on, default, asks", [("api", "claude", False), ("both", "api", False), ("both", "claude", True),
                                               ("claude", "claude", True)])
def test_folder_trust_is_asked_only_for_claude(fake, conn, monkeypatch, tmp_path, on, default, asks):
    _put(on)
    _setting("driver.default", default)
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    repos.add(conn, "aa", github="o/aa", base="main")
    repos.bind(conn, "aa", "local", str(tmp_path))
    for key in (repos.NO_REPO, "aa"):
        if asks:
            with pytest.raises(repos.PickRefused, match="폴더 신뢰"):
                repos.check_pick(conn, key)
        else:
            repos.check_pick(conn, key)
    judged = {j["key"]: j for j in repo_state.judge_all(conn)}
    assert judged["aa"]["can_launch"] is not asks and judged["aa"]["trusted"] is False


def test_folder_trust_without_a_plugin_is_still_asked(conn, monkeypatch):
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    with pytest.raises(repos.PickRefused, match="폴더 신뢰"):
        repos.check_pick(conn, repos.NO_REPO)


def test_new_issue_picks_follow_the_driver_setting(fake, conn):
    api = newissue._pick_key(conn)
    _put("claude")
    assert newissue._pick_key(conn) != api


def test_talk_dock_without_a_plugin_carries_no_swap_mark(conn):
    iid = tracker.create(conn, "Claude 세션", size="M")
    sid = driver.new_sid()
    tracker.add_session(conn, iid, f"i{iid}x1", claude_sid=sid, bg_id=sid[:8])
    assert "data-noswap" not in _dock(conn, iid, sid)


def test_claude_fragment_after_an_api_one_opens_the_model_menu(fake, conn, monkeypatch):
    """조각을 합치는 `paint` 는 새 조각의 속성을 얹기만 하고 빠진 것을 걷지 않는다 — API 세션 뒤에 같은 칸에 선 Claude 세션이
    `data-noswap="1"` 을 물려받으면 새로고침할 때까지 모델 메뉴가 닫힌다."""
    iid, sid = _api_issue_session(conn, fake)
    api = _dock(conn, iid, sid)
    claude = driver.new_sid()
    tracker.add_session(conn, iid, f"i{iid}x2", claude_sid=claude, bg_id=claude[:8])
    after = _dock(conn, iid, claude)
    monkeypatch.setattr(subprocess, "run", _REAL_SUBPROCESS_RUN)      # node
    got = _run(_PAINT + f"""
      var p = paneBoot(), o = {{}};
      await draw(p, {json.dumps(api)});
      var fr = p.body.children[0];
      o.api = fr.getAttribute('data-noswap');
      await draw(p, {json.dumps(after)}, true);
      o.claude = [p.body.children[0] === fr, fr.getAttribute('data-noswap')];
      return o;
    """)
    assert got == {"api": "1", "claude": [True, "0"]}


def test_talk_page_loads_the_model_guard_only_with_a_driver_plugin(conn, request):
    iid = tracker.create(conn, "대화", size="M")
    _code, plain = talkview.render_page("t", iid, agents={}, registry=[])
    assert ui.TALKDRIVER_JS not in plain
    request.getfixturevalue("fake")
    _code, page = talkview.render_page("t", iid, agents={}, registry=[])
    assert page.index(ui.TALKMENU_JS) < page.index(ui.TALKDRIVER_JS)


_GUARD = r"""
var heard = {}, noswap = %s, closed = 0, attrs = {}, stopped = 0;
var label = {textContent: '모델 바꾸기'};
var row = {style: {}, setAttribute: function(k, v){ attrs[k] = v; }, removeAttribute: function(k){ delete attrs[k]; },
           getAttribute: function(k){ return k in attrs ? attrs[k] : null; }, querySelector: function(){ return label; }};
var frag = {getAttribute: function(){ return noswap ? '1' : null; }};
var root = {querySelector: function(s){ return s === '.sc-frag' ? frag : row; },
            addEventListener: function(t, f, c){ (heard[t + (c ? ':c' : '')] = heard[t + (c ? ':c' : '')] || []).push(f); },
            querySelectorAll: function(){ return []; }, tkMenu: {close: function(){ closed++; }}};
var document = {getElementById: function(){ return root; }, querySelector: function(){ return {}; }};
var window = {};
%s
(heard['tk:state'] || []).forEach(function(f){ f(); });
var ev = {target: {closest: function(){ return row; }}, preventDefault: function(){}, stopPropagation: function(){ stopped++; }};
(heard['click:c'] || []).forEach(function(f){ f(ev); });
var was = {label: label.textContent, dim: !!row.style.color, press: row.style.pointerEvents !== 'none'};
noswap = false;
(heard['tk:state'] || []).forEach(function(f){ f(); });
console.log(JSON.stringify({disabled: attrs['aria-disabled'] || '', closed: closed, stopped: stopped, was: was,
                            back: [label.textContent, row.style.color || '', row.style.pointerEvents || '']}));
"""


@pytest.mark.parametrize("noswap", [True, False])
def test_model_guard_keeps_the_claude_list_shut(noswap, monkeypatch):
    monkeypatch.setattr(subprocess, "run", _REAL_SUBPROCESS_RUN)      # node
    got = _node(_GUARD % ("true" if noswap else "false", ui.TALKDRIVER_JS))
    back = ["모델 바꾸기", "", ""]              # 바꿀 수 있는 세션으로 옮기면 줄이 되돌아온다(`aria-disabled` 는 talkmenu.js 가 뗀다)
    assert got == ({"disabled": "true", "closed": 1, "stopped": 1, "back": back,
                    "was": {"label": "모델", "dim": True, "press": False}} if noswap else
                   {"disabled": "", "closed": 0, "stopped": 0, "back": back,
                    "was": {"label": "모델 바꾸기", "dim": False, "press": True}})


@pytest.mark.parametrize("detach", [False, True])
def test_attach_and_detach_of_an_api_session_skip_the_rename(fake, conn, monkeypatch, detach):
    sid = _api_sid(fake)
    iid = tracker.create(conn, "붙이기", size="M")
    for name in ("rename_session", "set_session_name", "strip_issue_tag"):
        monkeypatch.setattr(claude_run, name, lambda *a, **k: pytest.fail("이름을 고쳤다"))
    if detach:
        tracker.attach_session(conn, iid, sid[:8], {"claude_sid": sid, "name": "n", "created": ""})
    res = issues._attach_core(iid, sid[:8], "attach", detach)
    assert res["code"] == 200 and res["renamed"] is None, res
    assert "세션 이름" not in res["msg"]


def test_end_confirm_does_not_offer_attach_for_api(fake):
    sid = _api_sid(fake)
    row = {"id": sid[:8], "sid": sid, "name": "n", "kind": claude_run.BG_KIND, "state": "working", "cwd": "/tmp"}
    card = console._agent_card(row, "t")
    assert "claude attach" not in card and "이 화면에서 답한다" in card
    other = console._agent_card(dict(row, id="abcd1234", sid=driver.new_sid()), "t")
    assert "`claude attach`로 다시 열 수 있습니다" in other


@pytest.mark.parametrize("kind", ["held", "wait", "perm_term"])
def test_now_line_of_an_api_session_points_at_this_screen(kind):
    api = sessionchat._now_html({"kind": kind, "noattach": True})
    assert "claude attach" not in api and "이 화면에서 답한다" in api
    assert "claude attach" in sessionchat._now_html({"kind": kind})


def test_session_view_marks_an_api_session_as_not_attachable(fake, conn):
    iid, sid = _api_issue_session(conn, fake)
    v = sessionchat.session_view(conn, iid, sid, agents={}, registry=sessguard.registry_rows())
    assert isinstance(v, dict) and v["nl"]["noattach"] is True, v


@pytest.mark.parametrize("state, late", [("pending", False), ("expired", True)])
def test_permission_block_of_an_api_session_points_at_this_screen(fake, conn, monkeypatch, state, late):
    monkeypatch.setattr(permask, "perm_path", lambda conn, rid: "")
    monkeypatch.setattr(sessionchat, "_is_late", lambda prow, now: late)
    prow = {"id": 1, "session_id": _api_sid(fake), "tool_input": "{}", "command": "ls", "tool_name": "Bash",
            "created_at": "", "agent_type": "", "state": state}
    html = sessionchat._perm_html(conn, prow, now=time.time())
    assert "claude attach" not in html and "이 화면에서 답한다" in html
    assert "claude attach" in sessionchat._perm_html(conn, dict(prow, session_id=driver.new_sid()), now=time.time())


def test_expiry_notice_of_an_api_session_points_at_this_screen(fake, conn, monkeypatch):
    sid = _api_sid(fake)
    sent = []
    monkeypatch.setattr(notify, "emit_detail", lambda *a, **k: sent.append((k["body"], k["gist"])) or (True, ""))
    permask._notify_expired(conn, {"id": 1, "session_id": sid})
    permask._notify_expired(conn, {"id": 2, "session_id": "abcd1234-0000-4000-8000-000000000000"})
    assert sent == [("이 화면에서 답한다", "이 화면에서 답한다"),
                    ("이제 터미널에서만 답한다 — claude attach abcd1234", "이제 터미널에서만 답한다")]


# ── 관제소 전체에서 가린다 ──

def test_uses_claude_without_a_plugin_reads_no_setting(monkeypatch):
    _put("api")
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 읽었다"))
    assert driver.uses_claude() is True


@pytest.mark.parametrize("on, used", [("claude", True), ("both", True), ("api", False)])
def test_uses_claude_follows_the_setting(fake, conn, on, used):
    _put(on)
    assert driver.uses_claude() is used and driver.uses_claude(conn) is used


def test_limit_jobs_return_at_once_without_claude(fake, monkeypatch):
    import batch
    import limitcard
    import limitwake
    for mod, name in ((limitwake, "run"), (limitcard, "tick")):
        monkeypatch.setattr(mod, name, lambda *a, **k: pytest.fail(f"{name} 를 불렀다"))
    assert batch.limit_wake() == (0, "")
    assert batch.limit_card() == {}


# ── API 로 갈 발사는 Claude 계정 여유를 보지 않는다 ──

def _full_account():
    import acctroom
    acctroom.publish([{"name": "a1", "weekly_pct": 95, "resets_at": None, "active": True}])


def _both(conn, on, default="claude"):
    defaults.put(conn, "driver.on", on)
    defaults.put(conn, "driver.default", default)


def _gates(conn):
    """(길마다 막히나, 계정 여유 판정)."""
    return ({by: bool(launchgate.acct_block(conn, by)) for by in launchgate.ACCT_BYS},
            launchgate.room_state(conn).state)


_GATED = ({by: True for by in launchgate.ACCT_BYS}, "full")
_OPEN = ({by: by == "askdraft" for by in launchgate.ACCT_BYS}, "off")     # 짧은 호출은 아직 Claude 다


@pytest.mark.parametrize("on, default, want", [("claude", "claude", _GATED), ("claude", "api", _GATED),
                                                ("both", "claude", _GATED), ("api", "claude", _OPEN),
                                                ("both", "api", _OPEN)])
def test_account_gate_follows_where_an_auto_launch_goes(fake, conn, on, default, want):
    _full_account()
    _both(conn, on, default)
    assert _gates(conn) == want


@pytest.mark.parametrize("on, claude", [("claude", True), ("api", False)])
def test_account_gate_without_a_plugin_follows_the_setting_and_walks_no_folder(conn, monkeypatch, on, claude):
    """플러그인이 없거나 꺼진 관제소도 설정 「구동기」 를 따른다 — API 로 정했으면 Claude 로 가는 발사가 아니라 계정 여유를 보지
    않고, 발사가 구동기의 거절을 낸다. 물을 때 플러그인 폴더를 걷지 않는다."""
    _full_account()
    _both(conn, on)
    for mod, name in ((plugin_registry, "driver_failures"), (plugin_registry.config, "enabled_plugin_dirs")):
        monkeypatch.setattr(mod, name, lambda *a, **k: pytest.fail("플러그인 폴더를 걸었다"))
    assert driver.launches_claude(conn) is claude
    assert _gates(conn) == (_GATED if claude else _OPEN)


@pytest.mark.parametrize("on, default, want", [("claude", "claude", _GATED), ("both", "claude", _GATED),
                                                ("api", "claude", _OPEN), ("both", "api", _OPEN)])
def test_account_gate_with_a_broken_plugin(conn, broken, on, default, want):
    _full_account()
    _both(conn, on, default)
    assert _gates(conn) == want


def _parked(conn, title):
    """설정이 Claude 일 때 계정 여유로 맡긴 이슈."""
    iid = tracker.create(conn, title, size="M")
    tracker.update(conn, iid, state="doing")
    assert issues._auto_launch(conn, iid, {"model": "sonnet"}, why="시험", by="own").startswith("launch-held")
    assert _waits(conn, iid)
    return iid


def _waits(conn, iid):
    return tracker.WAIT_ACCT_TAG in tracker.get(conn, iid)["tags"].split(",")


@pytest.mark.parametrize("on, default", [("api", "claude"), ("both", "api")])
def test_parked_issue_and_reservation_start_through_the_api_driver(fake, conn, monkeypatch, on, default):
    import batch
    _full_account()
    _both(conn, "claude")
    parked = _parked(conn, "맡김")
    booked = tracker.create(conn, "여유 예약", size="M")
    tracker.add_issue_tag(conn, booked, tracker.WAIT_ACCT_TAG)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=booked, detail=json.dumps(
        {"by": "date", "why": "계정 여유 예약", "wake": {"k": 0, "date": "", "room": 1, "cond": ""}}))
    assert batch.resume_on_acct() == (0, "")
    _both(conn, on, default)
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: pytest.fail("Claude 로 띄웠다"))
    n, summary = batch.resume_on_acct()
    assert n == 2, summary
    assert len(fake.live()) == 2 and not _waits(conn, parked) and not _waits(conn, booked)


def _alerts(monkeypatch):
    """발송처에 간 알림 — 원장·하루 한 번(dedup)은 진짜다."""
    sent = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: sent.append(note) or True)
    return sent


def _booked(conn):
    """설정이 Claude 일 때 건 「계정 여유가 돌아오면」 예약."""
    iid = tracker.create(conn, "여유 예약", size="M")
    tracker.add_issue_tag(conn, iid, tracker.WAIT_ACCT_TAG)
    tracker.add_event(conn, tracker.ACCT_WAIT_EV, issue_id=iid, detail=json.dumps(
        {"by": "date", "why": "계정 여유 예약", "wake": {"k": 0, "date": "", "room": 1, "cond": ""}}))
    return iid


def test_parked_issue_under_a_broken_plugin_says_why_and_stays(conn, request, monkeypatch):
    import batch
    _full_account()
    parked = _parked(conn, "맡김")
    request.getfixturevalue("broken")
    _both(conn, "api")
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: pytest.fail("Claude 로 띄웠다"))
    n, summary = batch.resume_on_acct()
    assert n == 0 and "구동기 「API」" in summary, summary
    assert _waits(conn, parked)
    assert not [r for r in tracker.logs(conn, parked) if r["text"].startswith(batch.ACCT_RESUME_FAIL_HEAD)]


@pytest.mark.parametrize("state", ["broken", "off"])
@pytest.mark.parametrize("account", ["room", "full"])
def test_refused_driver_keeps_parked_issues_and_alerts_once(state, account, request, conn, monkeypatch, tmp_path):
    """구동기가 거절하는 동안에는 아무것도 손대지 않고 하루 한 번 알린다. 돌아오면 다음 tick 이 띄운다."""
    import batch
    _full_account()
    parked = [_parked(conn, f"맡김 {i}") for i in range(5)]
    booked = _booked(conn)
    if account == "room":
        monkeypatch.setattr("acctroom.judged", lambda **kw: {"pct": 4, "name": "a1", "resets_at": None})
        monkeypatch.setattr("acctroom.read", lambda **kw: (4, "a1", 0))
    if state == "broken":
        request.getfixturevalue("broken")
    _both(conn, "api")
    sent = _alerts(monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(dispatch, "_launch_now", lambda **kw: pytest.fail("Claude 로 띄웠다"))
        m.setattr(dispatch, "stop_session", lambda *a, **k: pytest.fail("세션을 껐다"))
        m.setattr(sessguard, "clear_for_launch", lambda *a, **k: pytest.fail("발사 가드를 탔다"))
        for _tick in range(2):
            n, summary = batch.resume_on_acct()
            assert n == 0 and "6건" in summary and "구동기 「API」" in summary, summary
    assert all(_waits(conn, iid) for iid in [*parked, booked])
    note, = sent
    assert note["kind"] == "launch_blocked" and note["lane"] == "alert"
    assert "구동기 「API」" in note["body"] and "6건" in note["body"]
    fixed = helpers.fake_driver(monkeypatch, tmp_path)
    monkeypatch.setattr(driver, "_ready", True)
    monkeypatch.setattr(driver, "_failed", None)
    try:
        n, summary = batch.resume_on_acct()
        assert n == batch.ACCT_RESUME_MAX, summary
        assert batch.resume_on_acct()[0] == 3
        assert not any(_waits(conn, iid) for iid in [*parked, booked])
    finally:
        for r in fixed.live():
            fixed.stop(r["bg"])


@pytest.mark.parametrize("on", ["claude", "api"])
def test_healthy_or_claude_only_resume_sends_no_driver_alert(fake, conn, monkeypatch, on):
    import batch
    _full_account()
    _both(conn, "claude")
    parked = _parked(conn, "맡김")
    _both(conn, on)
    monkeypatch.setattr("acctroom.judged", lambda **kw: {"pct": 4, "name": "a1", "resets_at": None})
    monkeypatch.setattr("acctroom.read", lambda **kw: (4, "a1", 0))
    _claude_launches(monkeypatch)
    sent = _alerts(monkeypatch)
    n, summary = batch.resume_on_acct()
    assert n == 1 and not _waits(conn, parked), summary
    assert not [x for x in sent if "구동기" in x["title"]], sent


@pytest.mark.parametrize("floor", [90, 0])
def test_room_reservation_on_an_api_console_says_why(fake, conn, floor):
    """API 로 가는 관제소의 「계정 여유가 돌아오면」 — 기준이 켜져 있으면 꺼졌다고 말하지 않는다."""
    import resvact
    _full_account()
    defaults.put(conn, "launch.acct_floor", floor)
    iid = tracker.create(conn, "예약", size="M")
    code, said = resvact.book(conn, iid, "room", "", was="")
    assert code == 409, said
    code2, said2 = resvact.put_room(conn, iid, "")
    assert code2 == 200, said2
    if floor:
        why = "발사가 API 구동기로 가서"
        assert why in said and why in said2 and "꺼져 있어" not in said + said2, (said, said2)
    else:
        assert "기준이 꺼져 있어" in said and "기준이 꺼져 있어" in said2, (said, said2)


@pytest.mark.parametrize("state", ["broken", "off"])
def test_room_reservation_under_a_refused_driver_promises_no_next_tick(state, request, conn):
    import resvact
    _full_account()
    if state == "broken":
        request.getfixturevalue("broken")
    _both(conn, "api")
    iid = tracker.create(conn, "예약", size="M")
    code, said = resvact.put_room(conn, iid, "")
    assert code == 200 and "구동기가 돌아오면" in said and "10분" not in said and "밑이 되면" not in said, said


def test_room_reservation_on_a_claude_console_keeps_its_words(conn):
    import resvact
    defaults.put(conn, "launch.acct_floor", 0)
    iid = tracker.create(conn, "예약", size="M")
    code, said = resvact.book(conn, iid, "room", "", was="")
    assert code == 409 and said.startswith("계정 여유 기준이 꺼져 있어"), said


# ── 플러그인 없는 관제소의 값 ──

def test_claude_only_answer_reads_no_disk_after_the_first_load(conn, monkeypatch):
    import builtins
    assert driver.launches_claude(conn) is True
    with monkeypatch.context() as m:
        def disk(*a, **k):
            raise AssertionError(f"디스크를 읽었다: {a}")
        for mod, name in ((os, "stat"), (os, "listdir"), (os, "scandir"), (builtins, "open")):
            m.setattr(mod, name, disk)
        assert driver.launches_claude(conn) is True
    driver.drop(set())                                  # `load_all` 이 돌면 다시 묻는다
    monkeypatch.setattr(plugin_registry, "driver_failures", lambda *a, **k: "x: 부서짐")
    _put("api")
    assert driver.launches_claude(conn) is False


def test_driver_card_stays_when_plugin_is_gone(monkeypatch):
    _put("api")
    html = settings_page.render_page("T")
    assert 'id="sec-g-driver"' in html and "launch.limit_wake" in html and 'data-at="launch.model"' in html
    assert dispatch.run_claude("안녕", "i1x1", issue_id=None)[1] == 2
    settings_page.handle_save({"token": ["T"], "driver_on": ["claude"]})
    _claude_launches(monkeypatch)
    _label, rc, out = dispatch.run_claude("안녕", "i1x1", issue_id=None)
    assert rc == 0, out


# ── 남은 사소한 것(작업 8 뒤 정리) ──

@pytest.mark.parametrize("state", ["absent", "off", "healthy"])
def test_full_settings_save_keeps_the_hidden_driver_rows(state, request, monkeypatch):
    """카드 「구동기」가 감춰진 채 설정 전체 저장을 해도 저장된 `driver.*` 행은 그대로다."""
    if state == "healthy":
        request.getfixturevalue("fake")
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, "driver.on", "claude")
        tracker.setting_set(conn, "driver.default", "api")
    finally:
        conn.close()
    html = settings_page.render_page("T")
    assert ('name="driver_on"' in html) is (state == "healthy")
    if state == "healthy":
        return                      # 카드가 서면 화면이 지금 값을 실어 보낸다
    settings_page.handle_save({"token": ["T"], "_form": ["settings"], "launch_model": ["sonnet"]})
    conn = tracker.connect()
    try:
        rows = dict(conn.execute("SELECT key, value FROM setting WHERE key LIKE 'driver.%'").fetchall())
    finally:
        conn.close()
    assert rows == {"driver.on": "claude", "driver.default": "api"}


def test_load_failure_is_noted_before_the_lock_is_let_go(monkeypatch):
    """기다리던 스레드가 잠금을 얻자마자 실패 기록을 봐야 다시 다 싣지 않는다."""
    seen = []

    class Lock:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            seen.append(driver._failed)
            return False
    monkeypatch.setattr(plugin_registry, "LOAD_LOCK", Lock())
    monkeypatch.setattr(driver, "_ready", False)
    monkeypatch.setattr(driver, "_failed", None)

    def boom():
        raise RuntimeError("깨졌다")
    monkeypatch.setattr(plugin_registry, "load_drivers", boom)
    with pytest.raises(driver.DriverError, match="깨졌다"):
        driver.others()
    assert seen[0] is not None and "깨졌다" in seen[0][1]


def _empty(tmp_path):
    (tmp_path / "none").mkdir(exist_ok=True)
    return str(tmp_path / "none")


def test_console_load_drops_the_driver_of_a_failed_plugin(monkeypatch, tmp_path):
    """콘솔 밖 길로 먼저 실린 구동기 — `load_all` 이 그 플러그인을 지게 하면 표에서 빠진다."""
    from test_plugin_registry import FakeHost
    helpers.broken_driver(monkeypatch, tmp_path)
    other = helpers.fake_driver(monkeypatch, tmp_path)
    driver._OWNER[driver.API] = "brokendrv"
    monkeypatch.setattr(driver, "_ready", True)
    monkeypatch.setattr(plugin_registry, "CONSOLE_CTX", {})
    assert driver.others() == (other,)
    results = plugin_registry.load_all(FakeHost().host(), plugins_dir=_empty(tmp_path))
    assert [(r.name, r.state) for r in results] == [("brokendrv", "failed")]
    assert driver.others() == () and driver.API not in driver._OWNER
    assert "부서짐" in plugin_registry.driver_failures()


def test_console_load_keeps_the_driver_of_a_healthy_plugin(monkeypatch, tmp_path):
    from test_plugin_registry import FakeHost
    helpers.broken_driver(monkeypatch, tmp_path)
    other = helpers.fake_driver(monkeypatch, tmp_path)          # 주인은 `fakedrv` — 지는 것은 `brokendrv` 다
    monkeypatch.setattr(driver, "_ready", True)
    monkeypatch.setattr(plugin_registry, "CONSOLE_CTX", {})
    plugin_registry.load_all(FakeHost().host(), plugins_dir=_empty(tmp_path))
    assert driver.others() == (other,)


def _ctl(sid):
    os.makedirs(os.path.join(sessionctl.root(), sid))
    return sid


@pytest.mark.parametrize("state, ledger, kept", [("broken", True, True), ("broken", False, False), ("off", True, False),
                                                  ("absent", False, False)])
def test_session_ctl_sweep_waits_for_a_broken_api_driver(conn, request, monkeypatch, state, ledger, kept):
    if state == "broken":
        request.getfixturevalue("broken")
    if ledger:
        tracker.bg_launch_add(conn, "eeee0000", driver="api")
    gone = _ctl("eeee0000-0000-4000-8000-000000000002")
    monkeypatch.setattr(console, "_registry_or_none", lambda: ([], ""))
    monkeypatch.setattr(console, "_agents_all_or_none", lambda: ([], ""))
    console._sweep_session_ctl()
    assert (gone in os.listdir(sessionctl.root())) is kept


def _reg_row(bg):
    return {"bg": bg, "sid": "", "status": "idle", "kind": "bg", "cwd": "", "sock": ""}


@pytest.mark.parametrize("gone", ["old", "new"])
def test_held_lease_says_the_plugin_is_broken(conn, broken, gone):
    drivers = {"old_driver": "api"} if gone == "old" else {"new_driver": "api"}
    iid = _lease(conn, "aaaa0001", "bbbb0001", **drivers)
    live = [] if gone == "old" else [_reg_row("aaaa0001")]
    got = sessguard.check_start(conn, iid, registry=lambda: live, stop=lambda bg: (True, ""), alert=lambda *a: True)
    assert not got.ok and got.reason.startswith("인계 중(옛 세대 aaaa0001 정지 확인 전)") and "부서짐" in got.reason, got.reason


def test_held_claude_lease_keeps_its_words(conn, broken):
    iid = _lease(conn, "aaaa0001", "bbbb0001")
    got = sessguard.check_start(conn, iid, registry=lambda: [_reg_row("aaaa0001")], stop=lambda bg: (True, ""),
                                alert=lambda *a: True)
    assert got.reason == "인계 중(옛 세대 aaaa0001 정지 확인 전) — 새 세대 bbbb0001 를 깨우는 것 말고는 거절한다"


def test_stop_of_a_claude_session_never_asks_about_the_plugin(conn, broken, monkeypatch):
    tracker.bg_launch_add(conn, "cccc0001", driver="")
    monkeypatch.setattr(plugin_registry, "driver_failures", lambda *a: pytest.fail("플러그인 상태를 물었다"))
    monkeypatch.setattr(driver, "loaded", lambda: pytest.fail("구동기를 실었다"))
    assert sessguard._stop_unseen_why("cccc0001") == ""


def test_stop_of_an_unseen_api_session_is_not_confirmed(conn, broken, monkeypatch):
    tracker.bg_launch_add(conn, "cccc0002", driver="api")
    assert "부서짐" in sessguard._stop_unseen_why("cccc0002")
    monkeypatch.setattr(tracker, "driver_of_bg", lambda *a: (_ for _ in ()).throw(OSError("원장")))
    assert "부서짐" in sessguard._stop_unseen_why("cccc0001")          # 원장을 못 읽으면 「API 가 아니다」가 아니다


def _next_round_words(conn):
    iid = tracker.create(conn, "다음 회차", size="M")
    return next_view.opt_words(issues.manual_launch_opts(conn, iid), html=False)


def test_next_round_line_shows_the_model_that_would_run(fake, conn):
    words = _next_round_words(conn)
    assert words.startswith("fake-small · effort 기본 · ") and "opus" not in words, words


@pytest.mark.parametrize("on", ["claude", "api"])
def test_next_round_line_without_a_plugin_is_unchanged(conn, monkeypatch, on):
    _put(on)
    assert _next_round_words(conn).startswith("opus · effort 기본 · ")
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 읽었다"))
    assert driver.launch_values("opus", "max") == ("opus", "max")


def test_repeated_driver_lines_are_said_once(fake, monkeypatch, capsys):
    def boom(*a):
        raise RuntimeError("곳이 안 답한다")
    sid = _api_sid(fake)
    for name in ("models", "rows", "row_names"):
        monkeypatch.setattr(fake, name, boom)
    transcript._PATH_MEMO.clear()
    capsys.readouterr()
    for _ in range(3):
        driver.model_ok("fake-big")
        transcript.path_for(sid)
        transcript.sid_names(ttl=0)
    monkeypatch.setattr(fake, "owns", boom)
    for _ in range(3):
        driver.shows("0123abcd", "swap_model", False)
    said = capsys.readouterr().err.splitlines()
    assert len(said) == len(set(said)) == 4, said


def test_repeated_load_failure_line_is_said_once(monkeypatch, capsys):
    monkeypatch.setattr(driver, "others", lambda: (_ for _ in ()).throw(driver.DriverError("못 실었다")))
    for _ in range(3):
        assert not driver.model_ok("fake-big")
    assert capsys.readouterr().err.count("못 실었다") == 1


@pytest.mark.parametrize("launch", ["opus", "sonnet"])
def test_plain_model_tag_names_where_the_value_came_from(fake, conn, launch):
    """「대화」 모델에 API 의 값이 저장돼 있어도 그 칸은 Claude 목록 밖이라 안 읽힌다 — 값도 꼬리표도 세션 발사 기본값이다."""
    _put("claude")
    tracker.setting_set(conn, "chat.model", "fake-big")
    tracker.setting_set(conn, "launch.model", launch)
    _rows, got, said = plainpage._models(conn)
    assert (got[0], said) == (launch, "세션 발사 기본값")


def test_plain_model_tag_under_api_names_the_driver(fake, conn):
    tracker.setting_set(conn, "launch.model", "opus")
    _rows, got, said = plainpage._models(conn)
    assert (got[0], said) == ("fake-small", "「API」 구동기 기본값")
