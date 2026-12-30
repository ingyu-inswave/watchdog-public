"""API 구동기 세션의 이어달리기, 관제소 몫(이슈 #20643) — `issues._relay_heir` 가 허가, 띄우기, 기록을 한 요청에 한다.

구동기는 가짜(`tests/fake_driver`)다. 브랜치를 가져오고 클론에 세우는 것은 구동기 플러그인의 시험이 잰다. 여기서 재는 것은 거절이면
아무것도 안 뜨고 옛 세션이 사는가, 성공이면 Claude 의 이어달리기와 같은 기록이 남는가다."""
import json
import re
import sqlite3
import subprocess
import threading
import types
import urllib.parse

import pytest

import claude_run
import console
import coord
import defaults
import dispatch
import driver
import helpers
import issues
import peersock
import prompt_pieces
import sessguard
import tracker

HEAD = "a" * 40
NOTE = "# HANDOFF — 이을 일\n"
CLAUDE_OLD, CLAUDE_NEW = "aaaa1111", "bbbb2222"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def fake(monkeypatch, tmp_path, conn):
    """가짜 구동기만 켠 관제소. Claude 를 부르는 자리는 닿으면 진다."""
    for name in ("run_claude", "stop_session", "agents", "agents_all"):
        monkeypatch.setattr(dispatch, name, getattr(helpers, "_REAL_" + name.upper()))

    def boom(*a, **k):
        raise AssertionError(f"Claude 몫에 닿았다: {a}")
    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(peersock, "post", boom)
    d = helpers.fake_driver(monkeypatch, tmp_path)
    defaults.put(conn, "driver.on", "api")
    return d


def launch(conn, iid, cwd="/tmp"):
    label, rc, out = dispatch.run_claude("안녕", f"i{iid}x1", cwd=str(cwd), issue_id=iid, display=f"#{iid} 하던 일")
    assert rc == 0, out
    bg = claude_run.parse_bg_id(out)
    tracker.add_session(conn, iid, label, "", bg, model="fake-big", effort="high")
    return bg


@pytest.fixture
def old(fake, conn, tmp_path):
    """이슈 하나에 붙어 도는 API 세션 → (이슈 번호, 세션 id)."""
    iid = tracker.create(conn, "이을 일", size="M")
    return types.SimpleNamespace(iid=iid, bg=launch(conn, iid, tmp_path), cwd=str(tmp_path))


def form(bg, **kw):
    return {k: [v] for k, v in {"old_id8": bg, "branch": "feat", "head": HEAD, "prompt": "이어 받아라", "handoff": NOTE, **kw}.items()}


def relay(o, **kw):
    return issues.handle_relay_issue_api(kw.pop("iid", o.iid), form(o.bg, **kw))


def ids(fake):
    return {r["bg"] for r in fake.live()}


def core(bg):
    import fakedrv_core
    return next(s for s in map(fakedrv_core.session, fakedrv_core._stems(".json")) if s["sid"].startswith(bg))


def stops(conn):
    return [json.loads(r["payload"]) for r in conn.execute("SELECT payload FROM work WHERE kind='stop'")]


def trace(conn):
    """거절이 남기면 안 되는 것 — 원장, 이슈 세션, 잠금, 구동기 표식, 예약된 정지."""
    return ([tuple(r) for r in conn.execute("SELECT bg_id, via FROM bg_launch ORDER BY bg_id")],
            [tuple(r) for r in conn.execute("SELECT issue_id, bg_id, origin FROM issue_session ORDER BY id")],
            [tuple(r) for r in conn.execute("SELECT issue_id, old_bg, new_bg FROM session_lease ORDER BY id")],
            [tuple(r) for r in conn.execute("SELECT id, tags FROM issue ORDER BY id")], stops(conn))


def refused(fake, conn, call, why, code=409):
    """`call` 이 까닭을 말하며 거절하고, 뜬 것과 남은 기록이 하나도 없다."""
    was, live = trace(conn), ids(fake)
    got, obj = call()
    assert (got, obj["ok"]) == (code, False) and why in obj["msg"], obj
    assert ids(fake) == live and trace(conn) == was and not issues._HEIRS
    return obj


# ── 성공 ─────────────────────────────────────────────

def test_success_records_the_same_lines_as_a_claude_relay(fake, conn, old, monkeypatch):
    other = tracker.create(conn, "손으로 붙인 일", size="M")
    tracker.attach_session(conn, other, old.bg, {"sid": core(old.bg)["sid"], "name": "x", "started": ""})
    code, got = relay(old)
    assert code == 200, got
    new = got["new_id8"]
    assert ids(fake) == {old.bg, new} and new != old.bg             # 옛 세션은 늦춘 정지 때까지 산다
    s = core(new)
    assert s["heir"] == [old.bg, "feat", HEAD, NOTE] and s["cwd"] == old.cwd
    assert {r["issue_id"] for r in tracker.issues_of_session(conn, new)} == {old.iid, other}
    assert [(L["old_bg"], L["new_bg"]) for i in (old.iid, other) for L in tracker.leases_open(conn, i)] == [(old.bg, new)] * 2
    assert stops(conn) == [{"bg_id": old.bg, "if_alive": new}]
    assert tracker.driver_of_bg(conn, new) == driver.API and driver.pinned(tracker.get(conn, old.iid)) == driver.API
    assert got["lines"][0].startswith(f"발사    {new} 「#{old.iid} ")

    # 같은 묶음의 Claude 세션을 같은 처리기로 잇는다. 번호와 시각만 빼면 뒤의 줄이 한 글자도 다르지 않다
    a, b = (tracker.create(conn, t, size="M") for t in ("발사", "손"))
    tracker.bg_launch_add(conn, CLAUDE_OLD, via="x")
    tracker.add_session(conn, a, "x", "", CLAUDE_OLD)
    tracker.attach_session(conn, b, CLAUDE_OLD, {"sid": "", "name": "x", "started": ""})
    monkeypatch.setattr(issues.claude_run, "session_meta", lambda bg, *a, **k: {"sid": "", "name": "y", "started": "2026-10-20T09:00:00"})
    code, claude = issues.handle_relay_issue_api(a, {"old_id8": [CLAUDE_OLD], "new_id8": [CLAUDE_NEW], "stop": ["1"]})
    assert code == 200, claude

    def plain(lines):
        return [re.sub(r"\d\d:\d\d:\d\d|일 #\d+|\b[0-9a-f]{8}\b", "_", x) for x in lines]
    assert plain(got["lines"][1:]) == plain(claude["lines"])


def test_the_console_names_the_heir_whatever_the_box_says(fake, conn, old):
    """`batch-…` 로 시작하는 이름은 배치 세션으로 읽힌다. 상자가 보낸 이름은 거절도 하지 않고 안 읽는다."""
    code, got = relay(old, name="batch-edge-push")
    assert code == 200 and core(got["new_id8"])["name"].startswith(f"#{old.iid} ") and "batch-" not in json.dumps(got, ensure_ascii=False)


@pytest.mark.parametrize("text", ["{wd_bin}/issue 1 을 부른다", "{wd_nope} 는 없는 이름이다", "{{wd_home}} {{{wd_ctx}}}", "{x} { } }{ {wd_bin"])
def test_braces_in_the_prompt_reach_the_heir_as_written(fake, conn, old, text):
    """자리표시로 읽으면 관제소의 경로가 상자로 들어가거나, 모르는 이름이라 발사가 거절된다."""
    code, got = relay(old, prompt=text, handoff=text)
    assert code == 200, got
    with open(fake.rows(core(got["new_id8"])["sid"]), encoding="utf-8") as f:
        assert json.loads(f.readline())["message"]["content"] == text
    assert core(got["new_id8"])["heir"][3] == text
    assert not any(v in json.dumps(got, ensure_ascii=False) for v in prompt_pieces.paths().values())


# ── 다시 부르기와 겹쳐 부르기 ──────────────────────────────

def test_asking_again_after_a_lost_answer_gives_the_same_heir(fake, conn, old):
    first = relay(old)[1]
    was = trace(conn)
    code, again = relay(old)
    assert code == 200 and again["new_id8"] == first["new_id8"] and len(ids(fake)) == 2 and trace(conn) == was
    assert [x[:6] for x in again["lines"]] == [x[:6] for x in first["lines"]]


class Died(BaseException):
    """그 자리에서 콘솔이 죽었다. `except Exception` 이 삼키면 안 된다."""


def dies(monkeypatch, where, after, nth=1):
    """`where`(모듈, 이름)의 `nth` 번째 부름에서 죽는다. `after` 면 그 부름이 끝난 바로 뒤다."""
    real, seen = getattr(*where), []

    def fn(*a, **k):
        seen.append(1)
        if len(seen) < nth:
            return real(*a, **k)
        if after:
            real(*a, **k)
        raise Died(where[1])
    monkeypatch.setattr(*where, fn)


def settled(fake, conn, old, issues_=()):
    """이어받은 세션이 하나 살아 있고, 이슈에 붙었고, 이슈마다 잠금이 하나 열렸고, 정지가 한 번 예약됐다 → 그 세션."""
    new, = ids(fake) - {old.bg}
    want = {old.iid, *issues_}
    assert {r["issue_id"] for r in tracker.issues_of_session(conn, new)} == want
    assert [(L["issue_id"], L["old_bg"], L["new_bg"]) for L in tracker.leases_open(conn)] == [(i, old.bg, new) for i in sorted(want)]
    assert stops(conn) == [{"bg_id": old.bg, "if_alive": new}]
    assert tracker.driver_of_bg(conn, new) == driver.API and driver.pinned(tracker.get(conn, old.iid)) == driver.API
    return new


@pytest.mark.parametrize("where, after, nth", [
    ((dispatch, "_record_bg_id"), False, 1),            # 떴는데 발사 원장에도 없다
    ((dispatch, "run_claude"), True, 1), ((issues, "_attach_core"), True, 1), ((issues, "relay_inherit"), True, 1), ((driver, "pin_launch"), True, 1),
    ((issues, "_relay_ledger"), True, 1), ((sessguard, "open_lease"), True, 1), ((sessguard, "open_lease"), True, 2),
    ((dispatch, "schedule_stop"), False, 1), ((dispatch, "schedule_stop"), True, 1)],
    ids=lambda x: x[1] if isinstance(x, tuple) else str(x))
def test_a_console_death_between_any_two_steps_is_finished_by_one_retry(fake, conn, old, where, after, nth):
    """띄우기, 승계, 원장, 잠금, 정지의 사이마다 죽인다. 그사이 옛 세션이 더 커밋했어도 마찬가지다."""
    other = tracker.create(conn, "손으로 붙인 일", size="M")
    tracker.attach_session(conn, other, old.bg, {"sid": core(old.bg)["sid"], "name": "x", "started": ""})
    with pytest.MonkeyPatch.context() as m:
        dies(m, where, after, nth)
        with pytest.raises(Died):
            relay(old)
    assert len(ids(fake)) == 2 and not issues._HEIRS
    code, got = relay(old, head="b" * 40)
    assert code == 200, got
    assert settled(fake, conn, old, [other]) == got["new_id8"]
    was = trace(conn)
    assert relay(old)[0] == 200 and trace(conn) == was          # 셋째 부름은 아무것도 더하지 않는다


def test_the_record_step_fails_after_inherit(fake, conn, old, monkeypatch):
    """이슈에 붙은 뒤 적기에서 졌다. 뜬 세션을 남의 산 세션으로 읽어 거절하면 둘 다 산 채로 남는다."""
    with monkeypatch.context() as m:
        def down(*a, **k):
            raise sqlite3.OperationalError("database is locked")
        m.setattr(issues, "_relay_record", down)
        assert relay(old)[0] == 500
    code, got = relay(old)
    assert code == 200 and settled(fake, conn, old) == got["new_id8"], got
    assert not any(x.startswith("커밋") for x in got["lines"])


def test_the_old_session_commits_again_before_the_retry(fake, conn, old, monkeypatch):
    """커밋이 달라도 셋째를 띄우지 않고, 그 뒤의 커밋이 어디 있는지 말한다."""
    with monkeypatch.context() as m:
        dies(m, (dispatch, "run_claude"), True)
        with pytest.raises(Died):
            relay(old)
    code, got = relay(old, head="b" * 40, branch="more")
    assert code == 200 and settled(fake, conn, old) == got["new_id8"], got
    said, = (x for x in got["lines"] if x.startswith("커밋"))
    assert HEAD[:9] in said and f"`api/{old.bg}/more` 에 있다" in said


def test_a_dead_heir_does_not_hold_the_next_launch(fake, conn, old):
    first = relay(old)[1]["new_id8"]
    fake.stop(first)
    conn.execute("UPDATE session_lease SET closed_at='2026-01-01T00:00:00'")       # 새 세대가 없는 잠금은 잠금 정리가 닫는다
    conn.commit()
    code, got = relay(old)
    assert code == 200 and got["new_id8"] != first and ids(fake) == {old.bg, got["new_id8"]}
    assert stops(conn) == [{"bg_id": old.bg, "if_alive": x} for x in (first, got["new_id8"])]


def test_a_stop_that_already_ran_and_failed_is_booked_again(fake, conn, old):
    """옛 세션이 아직 살아 있는데 예약은 끝난 일이다. 다시 안 걸면 옛 세션이 남는다."""
    new = relay(old)[1]["new_id8"]
    conn.execute("UPDATE work SET state='failed' WHERE kind='stop'")
    conn.commit()
    assert relay(old)[0] == 200 and stops(conn) == [{"bg_id": old.bg, "if_alive": new}] * 2


def test_a_mark_that_cannot_be_set_does_not_stop_the_record(fake, conn, old, monkeypatch):
    def down(*a):
        raise sqlite3.OperationalError("database is locked")
    with monkeypatch.context() as m:
        m.setattr(driver, "pin_launch", down)
        code, got = relay(old)
    assert code == 200 and any(x.startswith("표식") and "locked" in x for x in got["lines"])
    assert len(tracker.leases_open(conn, old.iid)) == len(stops(conn)) == 1
    assert relay(old)[0] == 200 and settled(fake, conn, old) == got["new_id8"]


def test_the_heir_of_another_session_is_someone_else(fake, conn, old):
    """이 세션이 아니라 다른 세션을 이어받은 산 세션은 여전히 남의 산 세션이다."""
    got = fake.start("x", "i1x9", heir=("cccc3333", "feat", HEAD, NOTE))
    tracker.attach_session(conn, old.iid, got.id8, {"sid": core(got.id8)["sid"], "name": "x", "started": ""})
    refused(fake, conn, lambda: relay(old), f"#{old.iid} ")


def test_a_launch_that_was_never_recorded_is_picked_up_again(fake, conn, old, monkeypatch):
    """띄운 뒤 적기 앞에서 넘어졌다. 다시 부르면 산 세션을 찾아 기록이 마저 선다."""
    real = issues.relay_inherit

    def down(*a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(issues, "relay_inherit", down)
    code, obj = relay(old)
    assert code == 500 and "저장소 오류" in obj["msg"] and tracker.leases_open(conn, old.iid) == [] and stops(conn) == []
    new, = ids(fake) - {old.bg}
    monkeypatch.setattr(issues, "relay_inherit", real)
    code, got = relay(old)
    assert code == 200 and got["new_id8"] == new and ids(fake) == {old.bg, new}
    assert [L["new_bg"] for L in tracker.leases_open(conn, old.iid)] == [new]


def test_two_requests_at_once_start_one(fake, conn, old, monkeypatch):
    inside, go, real, got = threading.Event(), threading.Event(), fake.start, []

    def slow(*a, **k):
        inside.set()
        assert go.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(fake, "start", slow)
    t = threading.Thread(target=lambda: got.append(relay(old)))
    t.start()
    try:
        assert inside.wait(20)
        code, obj = relay(old)
        assert code == 409 and "이미 넘기는 중" in obj["msg"]
    finally:
        go.set()
        t.join(20)
    assert got[0][0] == 200 and len(ids(fake)) == 2 and len(tracker.leases_open(conn, old.iid)) == 1


# ── 거절 — 아무것도 안 뜨고 옛 세션이 산다 ─────────────────────

@pytest.mark.parametrize("kw, why", [
    ({"head": "HEAD"}, "커밋 번호가 아니다"), ({"head": ""}, "커밋 번호가 아니다"), ({"branch": ""}, "branch"), ({"branch": "b" * 201}, "branch"),
    ({"branch": "a\nb"}, "제어 문자"), ({"prompt": " "}, "prompt"), ({"handoff": ""}, "handoff"),
    ({"handoff": "가" * (64 * 1024 // 3 + 1)}, "64KB"), ({"prompt": "a" * (32 * 1024 + 1)}, "32KB"), ({"new_id8": CLAUDE_NEW}, "관제소가 띄운다")])
def test_a_bad_form_is_refused(fake, conn, old, kw, why):
    refused(fake, conn, lambda: relay(old, **kw), why, 400)


def test_only_the_primary_issue_of_the_session(fake, conn, old):
    other = tracker.create(conn, "남의 이슈", size="M")
    refused(fake, conn, lambda: relay(old, iid=other), f"주 이슈는 #{old.iid} 다")
    refused(fake, conn, lambda: relay(old, iid=0), f"주 이슈는 #{old.iid} 다")
    tracker.update(conn, old.iid, state="done")
    refused(fake, conn, lambda: relay(old), "묶인 열린 이슈가 없다")


def test_a_coordinator_or_secretary_does_not_relay_this_way(fake, conn, old, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(coord, "is_coord", lambda row: True)
        refused(fake, conn, lambda: relay(old), "coord-handover")
    with monkeypatch.context() as m:
        m.setattr(issues.secretary_ledger, "is_secretary", lambda row: True)
        refused(fake, conn, lambda: relay(old), "--ledger")


def test_an_issue_of_someone_else_in_the_team(fake, conn, old, monkeypatch):
    monkeypatch.setattr(tracker, "teamsync_for_issue",
                        lambda c, i: types.SimpleNamespace(launch_gate=lambda iid, conn=None: "담당이 다른 사람이다"))
    refused(fake, conn, lambda: relay(old), "담당이 다른 사람이다")


def test_another_live_session_on_the_issue(fake, conn, old):
    launch(conn, old.iid)
    refused(fake, conn, lambda: relay(old), f"#{old.iid} ")


def test_a_session_that_already_ended(fake, conn, old):
    fake.stop(old.bg)
    refused(fake, conn, lambda: relay(old), "살아 있지 않다")


def test_when_the_live_sessions_cannot_be_read(fake, conn, old, monkeypatch):
    was = trace(conn)
    monkeypatch.setenv("FAKEDRV_FAIL", "live")
    code, obj = relay(old)
    monkeypatch.delenv("FAKEDRV_FAIL")
    assert code == 409 and "FAKEDRV_FAIL" in obj["msg"] and trace(conn) == was and ids(fake) == {old.bg}


@pytest.mark.parametrize("scoped", [True, False])
@pytest.mark.parametrize("waits", [True, False])
def test_a_rest_is_said_once_and_names_the_way_that_waits(fake, conn, old, monkeypatch, waits, scoped):
    """쉬는 서버나 다 쓴 하루 금액 — 이 길은 상자의 커밋을 그 자리에서 건네야 해 줄에 못 선다. 줄에 서는 길을 말한다. 합격선이 없는 이슈의 `issue-followup` 은
    새 번호를 등록만 하므로 권하지 않는다."""
    kind = type(fake)
    models = kind.models
    monkeypatch.setattr(kind, "models", lambda self: models(self)._replace(refused={"fake-big": "서버가 21:30까지 쉰다"},
                                                                           waits=frozenset(["fake-big"] if waits else [])))
    if scoped:
        tracker.update(conn, old.iid, body=f"{issues.SCOPE_BEGIN}\n{issues.SCOPE_HEAD}\n파일 하나를 만든다\n{issues.SCOPE_END}")
    said = refused(fake, conn, lambda: relay(old), "서버가 21:30까지 쉰다")["msg"]
    assert said.startswith("refused: 구동기 「API」: 서버가 21:30까지 쉰다")
    assert (f"issue-followup {old.iid} " in said) is (waits and scoped)


def test_a_console_set_to_claude_refuses_before_stopping_anyone(fake, conn, old, monkeypatch):
    defaults.put(conn, "driver.on", "claude")
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda *a, **k: pytest.fail("못 띄울 것인데 쉬는 세션을 멈추는 자리에 왔다"))
    refused(fake, conn, lambda: relay(old), "구동기")


@pytest.mark.parametrize("wrote", ["fake-big", "", "gone-model"])
def test_with_both_drivers_on_the_heir_stays_on_the_api(fake, conn, old, wrote, monkeypatch):
    """「둘 다」이고 기본이 Claude 인 관제소 — 옛 세션의 모델이 비었거나 목록에서 없어졌어도 Claude 로 새지 않는다."""
    conn.execute("UPDATE issue_session SET model=? WHERE bg_id=?", (wrote, old.bg))
    conn.commit()
    monkeypatch.setattr(dispatch, "_claude_agents", list)       # Claude 세션은 하나도 없다
    defaults.put(conn, "driver.on", "both")
    defaults.put(conn, "driver.default", "claude")
    code, got = relay(old)
    assert code == 200 and tracker.driver_of_bg(conn, got["new_id8"]) == driver.API, got
    assert ids(fake) == {old.bg, got["new_id8"]}


def test_the_driver_changed_between_the_check_and_the_launch(fake, conn, old, monkeypatch):
    real = sessguard.clear_for_launch

    def flips(*a, **k):
        defaults.put(conn, "driver.on", "claude")
        return real(*a, **k)
    monkeypatch.setattr(sessguard, "clear_for_launch", flips)
    assert "로만 띄울 수 있는데" in refused(fake, conn, lambda: relay(old), "못 띄웠다")["msg"]      # 요청에 건 막이가 먼저 말한다


def test_run_claude_never_gives_an_heir_to_claude(fake, conn, old, monkeypatch):
    """요청이 구동기를 못 박지 않았어도 막힌다. Claude 로 뜨면 브랜치와 인계문이 없는 세션이다."""
    defaults.put(conn, "driver.on", "claude")
    monkeypatch.setattr(dispatch, "_launch_now", lambda *a, **k: pytest.fail("Claude 로 띄웠다"))
    _label, rc, out = dispatch.run_claude("이어", "i1x2", issue_id=old.iid, heir=(old.bg, "feat", HEAD, NOTE))
    assert rc == 2 and "Claude 로 띄우지 않는다" in out


def test_a_launch_that_fails(fake, conn, old, monkeypatch):
    monkeypatch.setattr(fake, "start", lambda *a, **k: driver.Started("x", 1, "원래 저장소에 그 브랜치가 없다", ""))
    refused(fake, conn, lambda: relay(old), "원래 저장소에 그 브랜치가 없다")


def test_an_heir_that_cannot_take_the_issue_is_stopped(fake, conn, old, monkeypatch):
    """이슈 없는 세션은 상자에서 아무것도 못 한다. 옛 세션까지 멈추면 일이 끊긴다. 뜬 적은 있으니 발사 원장의 줄은 남는다."""
    was = trace(conn)
    monkeypatch.setattr(issues, "_attach_core", lambda *a: {"code": 500, "msg": "저장소 오류", "primary": None, "renamed": None})
    code, obj = relay(old)
    assert code == 409 and "도로 멈췄다" in obj["msg"] and ids(fake) == {old.bg}
    assert trace(conn)[1:4] == was[1:4] and old.bg not in {p["bg_id"] for p in stops(conn)}


def test_the_form_does_not_choose_the_way(fake, conn, monkeypatch):
    """어느 길로 갈지는 발사 원장이 말한다. Claude 세션에 상자의 칸을 붙여 불러도 관제소가 세션을 띄우지 않는다."""
    iid = tracker.create(conn, "Claude 의 일", size="M")
    tracker.bg_launch_add(conn, CLAUDE_OLD, via="x")
    tracker.add_session(conn, iid, "x", "", CLAUDE_OLD)
    refused(fake, conn, lambda: issues.handle_relay_issue_api(iid, form(CLAUDE_OLD)), "new_id8", 400)


# ── 라우트 ────────────────────────────────────────────

def post(lc, path, fields):
    status, _h, text = lc.request("POST", path, {"X-Watchdog-Token": "t0ken", "Content-Type": "application/x-www-form-urlencoded"},
                                  urllib.parse.urlencode(fields).encode())
    return status, text


def test_the_old_id_in_the_query_wins_over_the_body(fake, conn, old, monkeypatch):
    """본문은 상자가 쓰고 질의의 `old_id8` 은 중계가 채운다. 본문에 남의 세션을 적어도 그 세션은 넘어가지 않는다."""
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    victim = tracker.create(conn, "남의 일", size="M")
    other = launch(conn, victim)
    fields = {"old_id8": other, "branch": "feat", "head": HEAD, "prompt": "이어", "handoff": "가" * 21000}
    with helpers.LiveConsole() as lc:
        status, text = post(lc, f"/api/issues/{victim}/relay?old_id8={old.bg}", fields)
        assert status == 409 and f"주 이슈는 #{old.iid} 다" in json.loads(text)["msg"] and ids(fake) == {old.bg, other}
        status, text = post(lc, f"/api/issues/{old.iid}/relay?old_id8={old.bg}", fields)      # 63KB 의 인계문도 들어간다
        assert status == 200, text
        new = json.loads(text)["new_id8"]
        assert core(new)["heir"][0] == old.bg and tracker.leases_open(conn, victim) == []


def test_only_the_relay_path_takes_the_long_body():
    assert console.post_max_bytes("/api/issues/7/relay") == issues.HEIR_POST_MAX > len(urllib.parse.quote("가" * 21000)) * 1.3
    assert console.post_max_bytes("/api/issues/7/x") < issues.HEIR_POST_MAX and console.post_max_bytes("/api/issues/7/relay/x") < issues.HEIR_POST_MAX
