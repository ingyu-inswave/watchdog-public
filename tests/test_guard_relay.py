"""handoff-relay 허가·잠금(이슈 #841 spec 9.3) — 관제소 쪽."""
import functools
import http.server
import importlib.util
import inspect
import json
import os
import runpy
import sqlite3
import subprocess
import sys
import threading

import pytest

import console
import issues
import sessguard
import tracker
from helpers import LiveConsole, write_session
from test_session_cli_team_forms import _issue as _team_issue, _session_token, team_console  # noqa: F401

SID_A = "aaaaaaaa-1111-4222-8333-944455556666"
SID_B = "bbbbbbbb-1111-4222-8333-944455556666"
WATCHDOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WATCHDOG, "bin", "relay-guard")
RELAY_PY = os.path.join(WATCHDOG, "claude-plugin", "lib", "relay.py")    # 트리 안 원본(claude-home 호환 심링크 아님)


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def alive(monkeypatch):
    t = {}
    monkeypatch.setattr(sessguard, "proc_start", t.get)
    return t


# ── issues.handle_relay_api ──────────────────────────────────────────────

def test_permit_when_the_caller_is_alone(conn, alive):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s", SID_A, "aaaaaaaa")
    write_session(sessguard.root(), SID_A, pid=11, status="busy")
    alive[11] = "100"
    code, obj = issues.handle_relay_api("permit", "aaaaaaaa")
    assert code == 200 and obj["ok"] and "1건" in obj["msg"]


def test_refuse_when_another_session_lives(conn, alive):
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s", SID_A, "aaaaaaaa")
    tracker.add_session(conn, iid, "s", SID_B, "bbbbbbbb")
    write_session(sessguard.root(), SID_B, pid=12)
    alive[12] = "100"
    code, obj = issues.handle_relay_api("permit", "aaaaaaaa")
    assert code == 409 and f"#{iid}" in obj["msg"] and "bbbbbbbb" in obj["msg"]


def _came_back(conn, alive, monkeypatch, status="idle"):
    """이슈 #1384 의 밤 — 닫힌 relay 잠금(aaaaaaaa → bbbbbbbb)의 옛 세대가 되살아나 있고, 새 세대가 다음 인계를
    부른다. 정지는 가짜(부르면 그 pid 를 죽인다)고 사람 알림은 모은다."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s", SID_A, "aaaaaaaa")
    tracker.attach_session(conn, iid, "bbbbbbbb", {"sid": SID_B}, origin="inherit")
    sessguard.open_lease(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    tracker.lease_mark(conn, tracker.leases_open(conn, iid)[0]["id"], "closed_at")
    write_session(sessguard.root(), SID_A, pid=11, status=status)
    write_session(sessguard.root(), SID_B, pid=12, status="busy")
    alive.update({11: "100", 12: "100"})
    stops, alerts = [], []

    def stop(bg):
        stops.append(bg)
        alive.pop({"aaaaaaaa": 11}.get(bg), None)
        return True, "stopped"
    monkeypatch.setattr(sessguard.dispatch, "stop_session", stop)
    monkeypatch.setattr(sessguard.notify, "emit", lambda kind, title, **kw: alerts.append((kind, title, kw)) or True)
    return iid, stops, alerts


def test_permit_stops_a_handed_off_generation_that_came_back(conn, alive, monkeypatch):
    iid, stops, alerts = _came_back(conn, alive, monkeypatch)
    code, obj = issues.handle_relay_api("permit", "bbbbbbbb")
    assert code == 200 and obj["ok"] and obj["issues"] == [iid]
    assert stops == ["aaaaaaaa"] and 11 not in alive and alerts == []


def test_permit_passes_the_relay_time_budget(conn, alive, monkeypatch):
    """허가는 정지에 relay-guard 시간 제한보다 짧은 예산을 건다 — 안 걸면 기본 대기(15초)로 답이 끊길 수 있다."""
    seen = []
    monkeypatch.setattr(sessguard, "clear_for_launch",
                        lambda c, iid, caller="", **kw: seen.append(kw) or (True, ""))
    _came_back(conn, alive, monkeypatch)
    assert issues.handle_relay_api("permit", "bbbbbbbb")[0] == 200
    assert seen == [{"budget_s": sessguard.RELAY_STOP_BUDGET_S}] and sessguard.RELAY_STOP_BUDGET_S < 15


def test_permit_refusal_alerts_a_person_once(conn, alive, monkeypatch):
    """그래도 거절이면(넘겨준 세대가 일하는 중) 정지하지 않고 사람에게 한 번 알린다 — 답의 `alerted` 가 그것을 싣는다."""
    iid, stops, alerts = _came_back(conn, alive, monkeypatch, status="busy")
    code, obj = issues.handle_relay_api("permit", "bbbbbbbb")
    assert code == 409 and obj["alerted"] is True and "aaaaaaaa(일하는 중)" in obj["msg"]
    assert stops == [] and 11 in alive
    [(kind, title, kw)] = alerts
    assert kind == "launch_blocked" and f"#{iid}" in title and kw["issue_id"] == iid
    assert kw["url"].endswith(f"/issues/{iid}") and "aaaaaaaa(일하는 중)" in kw["body"]


def test_permit_refusal_says_it_did_not_alert_when_the_alert_fails(conn, alive, monkeypatch):
    _came_back(conn, alive, monkeypatch, status="busy")

    def boom(*a, **kw):
        raise RuntimeError("발송처 없음")
    monkeypatch.setattr(sessguard.notify, "emit", boom)
    code, obj = issues.handle_relay_api("permit", "bbbbbbbb")
    assert code == 409 and obj["alerted"] is False


def test_lease_records_one_per_bound_issue(conn):
    a = tracker.create(conn, "판", size="M")
    b = tracker.create(conn, "판2", size="M")
    tracker.add_session(conn, a, "s", SID_A, "aaaaaaaa")
    tracker.attach_session(conn, b, "aaaaaaaa", {"sid": SID_A}, origin="attach")
    code, obj = issues.handle_relay_api("lease", "aaaaaaaa", "cccccccc")
    assert code == 200
    assert {(L["issue_id"], L["new_bg"]) for L in tracker.leases_open(conn)} \
        == {(a, "cccccccc"), (b, "cccccccc")}


def test_bad_ids_are_rejected(conn):
    assert issues.handle_relay_api("permit", "x; rm")[0] == 400
    assert issues.handle_relay_api("lease", "aaaaaaaa", "")[0] == 400
    assert issues.handle_relay_api("nope", "aaaaaaaa")[0] == 400


def test_route_is_registered():
    r = console.POST_ROUTES.resolve("POST", "/api/guard/relay")
    assert r is not None and r.auth == "header" and r.resp == "json"


def test_permit_with_no_bound_issue_passes(conn):
    assert issues.handle_relay_api("permit", "aaaaaaaa") == (
        200, {"ok": True, "msg": "ok: 묶인 이슈 없음", "issues": [], "team": False})


def test_permit_counts_only_open_issues_bound_by_a_session_origin(conn, alive):
    """끝난 이슈와 commit 묶음(커밋 메시지로 우연히 붙음)은 묶인 이슈가 아니다 — 거기에 남의 산
    세션이 있어도 인계를 막지 않는다(spec 9.1)."""
    done = tracker.create(conn, "끝난 판", size="M")
    loose = tracker.create(conn, "커밋으로만 붙은 판", size="M")
    for iid in (done, loose):
        tracker.add_session(conn, iid, "s", SID_B, "bbbbbbbb")           # 남의 산 세션
    tracker.add_session(conn, done, "s", SID_A, "aaaaaaaa")
    tracker.update(conn, done, state="done")
    tracker.attach_session(conn, loose, "aaaaaaaa", {"sid": SID_A}, origin="commit")
    write_session(sessguard.root(), SID_B, pid=12)
    alive[12] = "100"
    assert issues.handle_relay_api("permit", "aaaaaaaa") == (
        200, {"ok": True, "msg": "ok: 묶인 이슈 없음", "issues": [], "team": False})


def test_permit_refuses_the_next_handoff_while_the_last_one_is_open(conn, alive):
    """새 세대가 다음 인계를 부르면 옛 세대가 멎기 전에는 「인계 중」 거절이다 — 허가는 이어
    깨우기(wake)가 아니다(spec 9.3)."""
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s", SID_A, "aaaaaaaa")                       # 옛 세대
    tracker.attach_session(conn, iid, "bbbbbbbb", {"sid": SID_B}, origin="inherit")  # 새 세대
    sessguard.open_lease(conn, iid, "relay", "aaaaaaaa", "bbbbbbbb")
    write_session(sessguard.root(), SID_A, pid=11)
    alive[11] = "100"
    code, obj = issues.handle_relay_api("permit", "bbbbbbbb")
    assert code == 409 and obj["msg"].startswith(f"refused: #{iid} 인계 중")


def test_a_storage_error_is_a_500(monkeypatch):
    def boom(*a, **k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    assert issues.handle_relay_api("permit", "aaaaaaaa") == (
        500, {"ok": False, "msg": "저장소 오류: database is locked"})


# ── relay.py 와 같은 묶음을 보나 ─────────────────────────────────────────

def _load_relay():
    """handoff-relay 의 relay.py — 관제소 모듈이 아니라 파일로 싣는다(relay 도 관제소를 import 하지 않는다).

    `relay.CLAUDE` 는 **싣는 순간** 환경 변수 `HANDOFF_RELAY_CLAUDE` 나 PATH 의 진짜 `claude` 로 정해지고
    `build_argv`·`agents_rows`·`schedule_stop` 의 기본 인자에 얼어붙는다. 진짜 `claude` 로 얼어붙은 모듈은 방어가 뚫린
    테스트 한 번에 진짜 세션을 띄운다 — 싣는 동안만 `/bin/false` 로 돌리고 환경을 되돌린다.
    relay.py 는 트리 안 플러그인 원본을 싣는다(이슈 #2294 판 A — claude-home 의 호환 심링크는 전환 커밋이 지운다)."""
    spec = importlib.util.spec_from_file_location("relay_under_test", RELAY_PY)
    mod = importlib.util.module_from_spec(spec)
    held = os.environ.get("HANDOFF_RELAY_CLAUDE")
    os.environ["HANDOFF_RELAY_CLAUDE"] = "/bin/false"
    try:
        spec.loader.exec_module(mod)
    finally:
        if held is None:
            os.environ.pop("HANDOFF_RELAY_CLAUDE", None)
        else:
            os.environ["HANDOFF_RELAY_CLAUDE"] = held
    return mod


def test_permit_names_the_same_issues_the_lease_locks(conn, alive):
    """relay 는 DB 를 열지 않는다(이슈 #1159 Task 12) — 묶인 이슈는 허가 답(`issues`)이 알려 준다. 그 목록과 잠금이
    잠그는 이슈가 같아야 한다(주 이슈 먼저)."""
    a = tracker.create(conn, "발사로 묶임", size="M")
    b = tracker.create(conn, "손으로 붙임", size="M")
    done = tracker.create(conn, "끝남", size="M")
    loose = tracker.create(conn, "커밋으로만", size="M")
    tracker.add_session(conn, a, "s", SID_A, "aaaaaaaa")
    tracker.attach_session(conn, b, "aaaaaaaa", {"sid": SID_A}, origin="attach")
    tracker.add_session(conn, done, "s", SID_A, "aaaaaaaa")
    tracker.update(conn, done, state="done")
    tracker.attach_session(conn, loose, "aaaaaaaa", {"sid": SID_A}, origin="commit")
    write_session(sessguard.root(), SID_A, pid=11, status="busy")
    alive[11] = "100"
    code, obj = issues.handle_relay_api("permit", "aaaaaaaa")
    assert code == 200 and obj["issues"] == [a, b] and obj["team"] is False
    assert issues.handle_relay_api("lease", "aaaaaaaa", "cccccccc")[0] == 200
    assert sorted(L["issue_id"] for L in tracker.leases_open(conn)) == [a, b]


# ── relay 의 fail-closed 거절(최종 리뷰 I-4 → 이슈 #1159 Task 12) ─────────────────────
# relay 의 인계 허가는 관제소 답 하나로 닫힌다 — relay 는 DB 를 열지 않으므로 묶였는지도 관제소만 안다. 관제소에 못 물어보면
# (`_ask_guard` 가 OSError·타임아웃·0 아닌 종료 코드), 답이 JSON 이 아니거나 묶인 이슈를 안 알려 주면(옛 관제소) 거절한다.
# 둘 다 `tests/test_plugin_relay.py`·`tests/test_relay_http.py` 도 재지만 게이트가 도는 이 스위트에서도 잰다.
# **안전**: relay 는 진짜 `claude` 를 띄운다. `relay` 픽스처는 모듈을 `CLAUDE=/bin/false` 로 싣고, 세션을 띄우거나 멈추는
# 함수·관제소 이어달리기 호출을 불리면 바로 AssertionError 인 함수로 갈아 끼운다 — 나중에 relay 가 fail-open 으로
# 뒤집히면 진짜 세션이 뜨는 대신 테스트가 크게 빨개진다.

OLD = "abcd1234"                                    # 옛 세대 bg id — CLAUDE_CODE_SESSION_ID 의 앞 여덟 자
OLD_SID = "abcd1234-1111-4222-8333-944455556666"
SAFETY_NET = ("launch", "schedule_stop", "agents_rows", "console_relay")   # 세션·정지·관제소 기록을 건드린다
PERMIT_OK = '{"ok": true, "msg": "ok: 묶인 이슈 1건 — 인계해도 된다", "issues": [5], "team": false}'


class _Done:
    """`subprocess.run` 결과 가짜."""

    def __init__(self, rc, out="", err=""):
        self.returncode, self.stdout, self.stderr = rc, out, err


def _never(*a, **kw):
    raise AssertionError("관제소에 묻지 않는다")


def _raises(exc):
    def run(*a, **kw):
        raise exc
    return run


# 허가가 아닌 여섯 모양 — 호출 자체가 안 되거나(OSError·타임아웃), 0 아닌 종료 코드(거절 1 · 못 닿음 2), 0 인데 JSON 이
# 아니거나 묶인 이슈를 안 알려 준다(옛 관제소 — relay 가 묶였는지 모른다).
CONSOLE_DOWN = {
    "oserror": _raises(OSError("없음")),
    "timeout": _raises(subprocess.TimeoutExpired(cmd="relay-guard", timeout=20)),
    "refused-rc1": lambda *a, **kw: _Done(1, '{"ok": false, "msg": "refused: #5 이 이슈에 산 세션이 있다"}'),
    "unreachable-rc2": lambda *a, **kw: _Done(2, "", "관제소에 닿지 못했다(https://x): timed out"),
    "not-json": lambda *a, **kw: _Done(0, "ok: 묶인 이슈 1건 — 인계해도 된다\n"),
    "old-console": lambda *a, **kw: _Done(0, '{"ok": true, "msg": "ok: 묶인 이슈 1건"}'),
}


def _loud(name):
    def boom(*a, **kw):
        raise AssertionError(f"relay.{name} 가 불렸다 — fail-closed 방어가 뚫렸다(진짜였다면 Claude 세션이 떴다)")
    return boom


@pytest.fixture
def relay_log():
    return []


@pytest.fixture
def relay(monkeypatch, relay_log):
    """안전망을 두른 relay 모듈. 관제소 CLI 는 `/bin/false` 로 돌려, 방어가 뚫려 진짜 `subprocess.run` 이 나가도
    진짜 `relay-guard` 에는 안 닿는다. 로그는 저장소의 `logs/relay.log` 가 아니라 목록에 쌓는다."""
    mod = _load_relay()
    assert mod.CLAUDE == "/bin/false"
    for name in SAFETY_NET:
        monkeypatch.setattr(mod, name, _loud(name))
    monkeypatch.setattr(mod, "GUARD_CLI", "/bin/false")
    monkeypatch.setattr(mod, "append_log", lambda line, path=None: relay_log.append(line))
    return mod


def _run_main(relay, monkeypatch, tmp_path, capsys, permit_run):
    """`relay.main()` 을 이 프로세스에서 한 번 돌린다 — (종료 코드, stdout, stderr). 옛 세대는 abcd1234 이고
    HANDOFF.md 는 판으로 저장된 것으로 친다(전제 `handoff_gate` 를 통과로 꽂는다 — git 은 안 부른다). `agents_rows` 는
    main 이 **허가 앞에서** 한 번 묻는 읽기 전용 조회라 안전망의 raiser 대신 무해한 답을 준다 — 허가 뒤에 부르면 발사
    갈래가 따로 막는다. `permit_run` 은 허가 호출의 `subprocess.run` 자리에 꽂는다(진짜 `guard_permit` 이 그대로 돈다)."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", OLD_SID)
    monkeypatch.setattr(relay, "handoff_gate", lambda cwd: (True, "판 저장됨(테스트)"))
    monkeypatch.setattr(relay, "ensure_exclude", lambda cwd: None)
    monkeypatch.setattr(relay, "load_job_state", lambda bg, jobs_dir=None: {"name": "제목 2"})
    monkeypatch.setattr(relay, "agents_rows", lambda *a, **kw: [{"id": OLD, "kind": "background"}])
    monkeypatch.setattr(relay, "guard_permit", functools.partial(relay.guard_permit, run=permit_run))
    rc = relay.main(["--cwd", str(tmp_path)])
    out = capsys.readouterr()
    return rc, out.out, out.err


UNASKED = ("oserror", "timeout", "unreachable-rc2")     # 관제소가 답하지 못했다 — 허가 거절이 아니다(리뷰 M3)


def _refused(rc, out, err, relay_log, tmp_path, how=""):
    """main 이 documented 거절(rc 4)로 끝났고 이유가 세 군데(stdout 허가 줄 · stderr · relay.log)에 같다. 못 물어본
    갈래는 「허가하지 않았다」가 아니라 「못 물어봤다 — 콘솔이 떠 있는지 보라」다."""
    assert rc == 4
    why = [ln[len("허가    "):] for ln in out.splitlines() if ln.startswith("허가    ")]
    assert len(why) == 1 and why[0], out
    head = ("관제소에 못 물어봤다 — 콘솔이 떠 있는지 보라" if how in UNASKED
            else "관제소가 인계를 허가하지 않았다")
    assert f"handoff-relay: 거부 — {head}({why[0]}). 옛 세션은 그대로 둔다." in err, err
    assert relay_log == [f"REFUSED old={OLD} cwd={tmp_path} {why[0]}"]
    return why[0]


def test_load_relay_pins_claude_to_a_harmless_binary_and_restores_the_environment(monkeypatch):
    monkeypatch.setenv("HANDOFF_RELAY_CLAUDE", "/opt/진짜-claude")
    mod = _load_relay()
    assert mod.CLAUDE == "/bin/false"
    assert inspect.signature(mod.agents_rows).parameters["claude"].default == "/bin/false"   # 기본 인자에 얼어붙은 값
    assert os.environ["HANDOFF_RELAY_CLAUDE"] == "/opt/진짜-claude"
    monkeypatch.delenv("HANDOFF_RELAY_CLAUDE")
    assert _load_relay().CLAUDE == "/bin/false"
    assert "HANDOFF_RELAY_CLAUDE" not in os.environ


def test_the_safety_net_is_loud(relay):
    """안전망이 조용히 썩지 않게 — 네 함수는 불리면 AssertionError 다(픽스처가 이름을 모르면 `monkeypatch.setattr` 가
    AttributeError 로 먼저 빨개진다)."""
    for name in SAFETY_NET:
        with pytest.raises(AssertionError, match=f"relay.{name} "):
            getattr(relay, name)()
    assert relay.GUARD_CLI == "/bin/false"


@pytest.mark.parametrize("how", list(CONSOLE_DOWN))
def test_relay_does_not_permit_when_the_console_cannot_be_asked(relay, how):
    """관제소에 못 물어보면(호출 실패·타임아웃·0 아닌 종료 코드), 답을 못 읽으면, 묶인 이슈를 안 알려 주면 허가가 아니라
    거절이다 — fail-closed. 묶였는지 모르는 채로 띄우면 남의 산 세션 위에 둘째 세션이 뜬다."""
    ok, why, seen = relay.guard_permit(OLD, run=CONSOLE_DOWN[how])
    assert ok is False and why and seen["asked"] is False
    assert seen.get("unreached", False) is (how in UNASKED)        # 못 물어봄만 표시한다 — 답한 거절은 아니다
    if how in ("oserror", "timeout"):
        assert why.startswith("관제소에 못 물어봤다(")
    if how == "refused-rc1":
        assert why.startswith("refused: #5")
    if how == "old-console":
        assert "묶인 이슈를 알려 주지 않았다" in why


@pytest.mark.parametrize("alerted,tail", [(True, True), (False, False), (None, False)])
def test_relay_refusal_says_the_console_alerted_a_person(relay, alerted, tail):
    """관제소가 거절하며 사람에게 알렸으면(`alerted` true) 거부 문구에 그렇게 덧붙인다(이슈 #1384) — 알리지 못했거나
    옛 관제소라 칸이 없으면 덧붙이지 않는다(알리지 않은 것을 알렸다고 말하면 사람이 오지 않는다)."""
    obj = {"ok": False, "msg": "refused: #5 이 이슈에 산 세션이 있다 — aaaaaaaa(일하는 중)"}
    if alerted is not None:
        obj["alerted"] = alerted
    ok, why, _ = relay.guard_permit(OLD, run=lambda argv, **kw: _Done(1, json.dumps(obj, ensure_ascii=False)))
    assert ok is False and why.startswith("refused: #5")
    assert why.endswith(" — 관제소가 사람에게 알렸다") is tail


def test_relay_permits_when_nothing_is_wrong(relay):
    """반대 면 — 위 거절이 「항상 거절」이 아니다. 관제소가 0 으로 답하고 묶인 이슈와 모드를 알려 주면 허가다(인자·시간
    제한까지 보낸다). 옛 id 가 없으면(세션 밖) 묻지도 않고 허가다."""
    calls = []

    def run(argv, **kw):
        calls.append((argv, kw))
        return _Done(0, PERMIT_OK + "\n")
    assert relay.guard_permit(OLD, run=run) == (
        True, "ok: 묶인 이슈 1건 — 인계해도 된다", {"asked": True, "issues": [5], "team": False})
    [(argv, kw)] = calls
    assert argv == ["/bin/false", "permit", OLD, "--json"] and kw["timeout"] == relay.GUARD_TIMEOUT_SEC
    assert relay.guard_permit("", run=_never)[:2] == (True, "이슈에 안 묶임")


@pytest.mark.parametrize("how", list(CONSOLE_DOWN))
def test_main_refuses_and_launches_nothing_when_the_console_cannot_be_asked(
        relay, relay_log, monkeypatch, tmp_path, capsys, how):
    """`main()` 이 documented 거절 코드(rc 4)로 끝난다 — 발사·관제소 기록·정지는 안전망이 불리면 터지는 함수라, 거절을
    넘어 한 걸음이라도 가면 이 테스트는 AssertionError 로 빨개진다."""
    rc, out, err = _run_main(relay, monkeypatch, tmp_path, capsys, CONSOLE_DOWN[how])
    _refused(rc, out, err, relay_log, tmp_path, how)


def test_main_reaches_the_launch_only_when_the_console_permits(relay, relay_log, monkeypatch, tmp_path, capsys):
    """반대 면 — 관제소가 허가하면 main 은 발사에 닿는다(발사가 안전망 함수라 그 닿음이 예외로 보인다). 이 줄이 없으면
    위 거절 테스트들은 main 이 어디서든 일찍 끝나는 우연으로도 초록이다."""
    with pytest.raises(AssertionError, match=r"relay\.launch "):
        _run_main(relay, monkeypatch, tmp_path, capsys, lambda argv, **kw: _Done(0, PERMIT_OK))
    assert relay_log == []


# ── bin/relay-guard ──────────────────────────────────────────────────────

def _cli(monkeypatch, capsys, *args, base, token="t0ken"):
    """bin/relay-guard 를 이 프로세스에서 한 번 돌린다 — (종료 코드, stdout, stderr). 스크립트가
    `sys.path` 앞에 제 폴더를 꽂으므로 부를 때마다 되돌린다."""
    monkeypatch.setenv("WATCHDOG_OPS", base)
    monkeypatch.setenv("WATCHDOG_TOKEN", token)
    monkeypatch.setattr(sys, "argv", ["relay-guard", *args])
    monkeypatch.setattr(sys, "path", list(sys.path))
    with pytest.raises(SystemExit) as e:
        runpy.run_path(CLI, run_name="__main__")
    out = capsys.readouterr()
    return e.value.code, out.out, out.err


def test_the_cli_asks_the_console_and_maps_the_answer_to_an_exit_code(conn, alive, monkeypatch,
                                                                      capsys):
    """CLI → 라우트 → `handle_relay_api` 왕복. 허가 0, 거절 1, 잠금 기록 0."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    iid = tracker.create(conn, "판", size="M")
    tracker.add_session(conn, iid, "s", SID_A, "aaaaaaaa")
    write_session(sessguard.root(), SID_A, pid=11, status="busy")
    alive[11] = "100"
    with LiveConsole() as lc:
        assert _cli(monkeypatch, capsys, "permit", "aaaaaaaa", base=lc.base) == (
            0, "ok: 묶인 이슈 1건 — 인계해도 된다\n", "")
        tracker.add_session(conn, iid, "s", SID_B, "bbbbbbbb")
        write_session(sessguard.root(), SID_B, pid=12)
        alive[12] = "100"
        rc, out, err = _cli(monkeypatch, capsys, "permit", "aaaaaaaa", base=lc.base)
        assert rc == 1 and out.startswith(f"refused: #{iid} ") and "bbbbbbbb(쉬는 중)" in out
        assert _cli(monkeypatch, capsys, "lease", "aaaaaaaa", "cccccccc", base=lc.base) == (
            0, "lease: 1건\n", "")
    [L] = tracker.leases_open(conn)
    assert (L["issue_id"], L["kind"], L["old_bg"], L["new_bg"]) == (
        iid, "relay", "aaaaaaaa", "cccccccc")


def test_the_cli_facts_reads_title_and_chain_from_the_console(conn, monkeypatch, capsys):
    """`facts <N>` → GET /api/issues/<N>/relay-facts 왕복 — handoff-relay 이름 짓기의 제목과 사슬 위치(이슈 #1212).
    사슬은 관제소가 센다(relay 는 DB 를 열지 않는다, #1159). 홀로인 이슈는 null, 없는 이슈 1, 꼴 틀림 2."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    root = tracker.create(conn, "설계", size="S")
    kid = tracker.create(conn, "구현", size="S", parent_id=root)
    lone = tracker.create(conn, "홀로", size="S")
    def old_keys(out):
        got = json.loads(out)
        # 이슈 #1994 — 다음 이름·이을 판 칸도 늘 싣는다(값은 관제소 `_session_display`·판 장부 몫 — 여기선 꼴만 잰다)
        assert isinstance(got.pop("next_name"), str) and got.pop("pan") is None, got
        return got
    with LiveConsole() as lc:
        rc, out, err = _cli(monkeypatch, capsys, "facts", str(kid), base=lc.base)
        assert (rc, old_keys(out), err) == (0, {"title": "구현", "pos": [2, 2], "root": root}, "")
        rc, out, err = _cli(monkeypatch, capsys, "facts", str(lone), base=lc.base)
        assert (rc, old_keys(out), err) == (0, {"title": "홀로", "pos": None, "root": lone}, "")
        rc, out, _err = _cli(monkeypatch, capsys, "facts", "999999", base=lc.base)
        assert rc == 1 and "없는 이슈" in out
        assert _cli(monkeypatch, capsys, "facts", "x", base=lc.base)[0] == 2


def _main_issue_facts(issue_no):
    """main(#1208/#1212) `relay.issue_facts` 의 DB 직접 읽기 — 같은 DB 에서 이름이 같은지 대조할 기준(옮겨 적음, 출발 번호는 #1225)."""
    conn = sqlite3.connect(f"file:{tracker.DB_PATH}?mode=ro", uri=True, timeout=5)
    try:
        row = conn.execute("SELECT title FROM issue_task WHERE id=?", (int(issue_no),)).fetchone()
        if row is None:
            return None
        root, seen = int(issue_no), {int(issue_no)}
        while True:
            r = conn.execute("SELECT parent_id FROM issue_task WHERE id=?", (root,)).fetchone()
            if r is None or r[0] is None or r[0] in seen:
                break
            root = r[0]
            seen.add(root)
        order, stack = [], [root]
        while stack:
            cid = stack.pop()
            if cid in order:
                continue
            order.append(cid)
            kids = [k for (k,) in conn.execute(
                "SELECT id FROM issue_task WHERE parent_id=? ORDER BY id", (cid,))]
            stack.extend(reversed(kids))
        pos = (order.index(int(issue_no)) + 1, len(order)) if len(order) >= 2 else None
        return row[0] or "", pos, root
    finally:
        conn.close()


def test_relay_names_match_main_for_the_same_db(relay, conn, monkeypatch, capsys):
    """개인 모드 이어달리기 이름이 main 의 DB 직접 읽기와 같다 — 사슬 셈을 관제소로 옮겨도 이름은 그대로다.
    갈래(한 부모에 자식 둘)는 id 순 깊이 우선, 제목 `[k/n]` 은 사슬 셈을 이긴다, 없는 이슈는 옛 제목."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    root = tracker.create(conn, "설계", size="S")
    a = tracker.create(conn, "구현 갑", size="S", parent_id=root)
    b = tracker.create(conn, "구현 을", size="S", parent_id=root)
    c = tracker.create(conn, "갑의 후속", size="S", parent_id=a)
    marked = tracker.create(conn, "[8/14] 손 번호 판", size="S", parent_id=b)
    lone = tracker.create(conn, "홀로", size="S")

    with LiveConsole() as lc:
        def run(argv, **_kw):
            rc, out, err = _cli(monkeypatch, capsys, *argv[1:], base=lc.base)
            return subprocess.CompletedProcess(argv, rc, out, err)

        over_http = functools.partial(relay.issue_facts, run=run)

        def old_three(iid):
            """옛 세 칸(제목·사슬 위치·출발 번호) — 관제소가 다음 이름을 못 줄 때 relay 가 짓는 길(이슈 #1994)."""
            f = over_http(iid)
            return (f["title"], f["pos"], f["root"]) if f else None
        assert old_three(c) == ("갑의 후속", (3, 5), root)     # root, a, c, b, marked
        assert old_three(b) == ("구현 을", (4, 5), root)
        for iid in (root, a, b, c, marked, lone, 999999):
            assert old_three(iid) == _main_issue_facts(iid), iid
            name = f"#{iid} 옛 제목 3"
            assert relay.next_name(name, issue_lookup=old_three) == \
                relay.next_name(name, issue_lookup=_main_issue_facts), iid
            # 관제소가 다음 이름을 주면 그것이 이긴다(상한만 건다)
            f = over_http(iid)
            want = (f["next_name"].strip()[:relay.NAME_LIMIT] if f and f["next_name"]
                    else relay.next_name(name, issue_lookup=_main_issue_facts))
            assert relay.next_name(name, issue_lookup=over_http) == want, iid
        assert relay.next_name(f"#{c} 옛 제목 3", issue_lookup=old_three) == f"#{c} {root}-3/5 4회 갑의 후속"
        assert relay.next_name(f"#{marked} 옛 제목", issue_lookup=old_three) == f"#{marked} {root}-8/14 2회 손 번호 판"
        assert relay.next_name(f"#{lone} 옛 제목", issue_lookup=old_three) == f"#{lone} 2회 홀로"
        assert relay.next_name("#999999 옛 제목 3", issue_lookup=over_http) == "#999999 4회 옛 제목"


def test_relay_facts_route_has_the_same_token_rule_as_the_issue(conn, monkeypatch):
    """GET /api/issues/<N>/relay-facts 는 GET /api/issues/<N> 과 같은 문 — 토큰 없으면 403, 숫자 아니면 404."""
    import urllib.error
    import urllib.request
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    iid = tracker.create(conn, "판", size="S")
    with LiveConsole() as lc:
        def get(path, token=None):
            req = urllib.request.Request(lc.base + path, headers={"X-Watchdog-Token": token} if token else {})
            try:
                with urllib.request.urlopen(req, timeout=5) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read())
        assert get(f"/api/issues/{iid}/relay-facts")[0] == 403
        assert get(f"/api/issues/{iid}/relay-facts", "wrong")[0] == 403
        assert get(f"/api/issues/{iid}/relay-facts", "t0ken") == (200, {"title": "판", "pos": None, "root": iid,
                                                                        "next_name": f"#{iid} 1회 판", "pan": None})
        assert get("/api/issues/abc/relay-facts", "t0ken")[0] == 404
        assert get("/api/issues/" + "9" * 5000 + "/relay-facts", "t0ken")[0] == 404
        assert get(f"/api/issues/{iid}/relay-factsx", "t0ken")[0] == 404


def test_a_session_token_reads_relay_facts_in_team_mode(team_console):
    """팀 모드 — 실행기가 띄운 세션의 토큰은 GET /api/issues/<N> 처럼 relay-facts 도 읽는다(이어달리기 이름)."""
    import urllib.request
    root = _team_issue("설계")
    kid = _team_issue("구현", parent_id=root)
    tok = _session_token(kid)
    facts = {"title": "구현", "pos": [2, 2], "root": root, "pan": None}     # next_name 은 이슈 #1994 — 꼴만 잰다
    for path, want in ((f"/api/issues/{kid}", None), (f"/api/issues/{kid}/relay-facts", facts)):
        req = urllib.request.Request(team_console.base + path, headers={"X-Watchdog-Token": tok})
        with urllib.request.urlopen(req, timeout=5) as r:
            assert r.status == 200
            if want is not None:
                got = json.loads(r.read())
                assert got.pop("next_name").startswith(f"#{kid} {root}-2/2 ") and got == want


@pytest.fixture
def stub():
    """정해 둔 (상태, 본문)을 돌려주고 받은 요청을 적는 최소 관제소."""
    seen = {"status": 200, "body": "{}", "paths": []}

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):                       # noqa: N802
            seen["paths"].append(self.path)
            seen["token"] = self.headers.get("X-Watchdog-Token")
            seen["src"] = self.headers.get("X-Watchdog-Src")
            body = seen["body"].encode()
            self.send_response(seen["status"])
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST                         # facts 는 GET 이다

        def log_message(self, *a):               # 테스트 출력 오염 방지
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{srv.server_port}", seen
    finally:
        srv.shutdown()
        srv.server_close()


def test_the_cli_sends_the_phase_the_ids_the_token_and_its_source(stub, monkeypatch, capsys):
    base, seen = stub
    seen["body"] = '{"ok": true, "msg": "lease: 2건"}'
    assert _cli(monkeypatch, capsys, "lease", "aaaaaaaa", "cccccccc", base=base) == (
        0, "lease: 2건\n", "")
    assert seen["paths"] == ["/api/guard/relay?phase=lease&caller=aaaaaaaa&new=cccccccc"]
    assert (seen["token"], seen["src"]) == ("t0ken", "cli:relay-guard")


@pytest.mark.parametrize("body, want", [
    ('{"title": "사이트별", "pos": null, "root": 1989, "next_name": "#1989 판3/3 11회 외부 지원 사이트",'
     ' "pan": [3, 3, "외부 지원 사이트"]}',
     {"title": "사이트별", "pos": None, "root": 1989, "next_name": "#1989 판3/3 11회 외부 지원 사이트",
      "pan": [3, 3, "외부 지원 사이트"]}),
    ('{"title": "옛", "pos": [1, 2], "root": 5}',
     {"title": "옛", "pos": [1, 2], "root": 5, "next_name": "", "pan": None}),
    ('{"title": "꼴", "pos": null, "root": 5, "next_name": 7, "pan": "3/3"}',
     {"title": "꼴", "pos": None, "root": 5, "next_name": "", "pan": None}),
], ids=["new-console", "old-console", "wrong-shape"])
def test_the_cli_facts_carries_the_next_name_and_the_pan(stub, monkeypatch, capsys, body, want):
    """이슈 #1994 — `facts <N>` 는 관제소가 지은 다음 이름(`next_name`)과 이을 판(`pan`)도 옮긴다. 옛 관제소는 안
    주니 빈 이름·null 이다(handoff-relay 가 옛 규칙으로 짓는다). 판의 속 꼴은 handoff-relay 가 잰다."""
    base, seen = stub
    seen["body"] = body
    rc, out, err = _cli(monkeypatch, capsys, "facts", "1989", base=base)
    assert (rc, json.loads(out), err) == (0, want, "")
    assert seen["paths"] == ["/api/issues/1989/relay-facts"]


@pytest.mark.parametrize("status, body, rc, said", [
    (409, '{"ok": false, "msg": "refused: #5 산 세션"}', 1, "refused: #5 산 세션"),
    (403, '{"error": "토큰 불일치"}', 1, "토큰 불일치"),
    (500, '{"ok": false, "msg": "저장소 오류: x"}', 2, "저장소 오류: x"),
    (200, "<html>옛 관제소</html>", 2, "JSON"),
    (404, "<html>없는 경로</html>", 2, "JSON"),
], ids=["409-refused", "403-token", "500-storage", "200-not-json", "404-not-json"])
def test_the_cli_exit_code_follows_the_answer(stub, monkeypatch, capsys, status, body, rc, said):
    """4xx 는 관제소가 답한 거절이라 1, 5xx·JSON 아님(옛 관제소에는 이 라우트가 없다)은 못 물어본
    것이라 2 다 — 1 은 stdout 한 줄, 2 는 stderr 다."""
    base, seen = stub
    seen["status"], seen["body"] = status, body
    got_rc, out, err = _cli(monkeypatch, capsys, "permit", "aaaaaaaa", base=base)
    assert got_rc == rc
    if rc == 1:
        assert (out, err) == (said + "\n", "")
    else:
        assert out == "" and said in err


def test_the_cli_cannot_ask_without_a_console_a_token_or_its_arguments(monkeypatch, capsys,
                                                                       tmp_path):
    rc, out, err = _cli(monkeypatch, capsys, "permit", "aaaaaaaa", base="http://127.0.0.1:9")
    assert rc == 2 and out == "" and "닿지 못했다" in err
    monkeypatch.setenv("HOME", str(tmp_path))                     # ~/.watchdog/token 도 없다
    rc, out, err = _cli(monkeypatch, capsys, "permit", "aaaaaaaa", base="http://127.0.0.1:9",
                        token="")
    assert rc == 2 and out == "" and "토큰" in err
    for args in ((), ("permit",), ("lease", "aaaaaaaa"), ("stop", "aaaaaaaa"),
                 ("permit", "aaaaaaaa", "cccccccc")):
        rc, out, err = _cli(monkeypatch, capsys, *args, base="http://127.0.0.1:9")
        assert rc == 2 and out == "" and "usage" in err, args


# ── tick.py 5분 점검 ─────────────────────────────────────────────────────

def test_tick_main_cleans_up_leases_every_round():
    """5분 점검이 잠금 정리를 부르고, 그 실패가 감시기를 죽이지 않는다. `tick.main()` 은 세션 목록
    ssh·실 DB 까지 건드려 스텁 없이는 못 부르므로 붙어 있는지만 본다(순서는 test_tick_runner 가 잰다). 들여쓰기로 감싸였는지 본다 — main() 본문은 4칸, try 두 겹 안이면 12칸이다."""
    import tick
    src = inspect.getsource(tick.main)
    assert "\n            for line in sessguard.resolve_leases(conn):" in src
    assert 'print(f"[watch] 인계 잠금 정리 실패: {e}", file=sys.stderr)' in src
