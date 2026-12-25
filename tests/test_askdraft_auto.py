"""askdraft 저절로 뜨는 길과 상한(이슈 #20494 판 3 Task 5) — 설정 셋 × 보낸 사람 고름, 상한 다섯, 세대 바뀜, 계정 브레이크, tick 한 번에 하나.

사본은 `ask_copy_fixture`(서버 일지 줄을 지어 넣는다)로 세운다. 서버·세션은 띄우지 않는다 — 여기는 판정과 행 넣기·집기만 잰다."""
import datetime

import pytest

import askdraft
import batch
import defaults
import helpers
import launchgate
import teamapply
import tracker
from ask_copy_fixture import apply_changes, at, console, pull_page, send_changes, send_page, turn_page

ASK = 6001
NOW = at(0)
YESTERDAY = (datetime.datetime.fromisoformat(NOW) - datetime.timedelta(days=1)).isoformat()      # `at` 은 부를 때 시계를 읽는다 — 자정을 넘기며 돌면 NOW 와 같은 날이 된다


@pytest.fixture
def bob():
    c = console("bob")
    c.execute("INSERT INTO team_person(login, name, updated) VALUES ('alice', '이상민', 'x')")
    c.commit()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def no_brake(monkeypatch):
    monkeypatch.setattr(launchgate, "acct_block", lambda conn, by, **kw: None)


def mode(conn, value, frm=""):
    tracker.setting_set(conn, "ask.draft_mode", value)
    tracker.setting_set(conn, "ask.draft_from", frm)


def put(conn, iid=ASK, *, frm="alice", to="bob", questions=1, items=None):
    apply_changes(conn, send_changes(iid, frm, to, questions, items=items), "bob")


def rows(conn, **where):
    q, a = "SELECT * FROM ask_draft_run", []
    if where:
        q += " WHERE " + " AND ".join(f"{k}=?" for k in where)
        a = list(where.values())
    return [dict(r) for r in conn.execute(q + " ORDER BY id", a)]


# ── 설정 셋 × 보낸 사람 ────────────────────────────────────────────────

def test_manual_never_queues(bob):
    put(bob)
    mode(bob, "manual", "alice")
    assert askdraft.auto_why(bob, ASK, now=NOW) == "설정이 누를 때만이다"
    assert askdraft.offer_auto(bob, ASK, now=NOW) is False
    assert rows(bob) == []


@pytest.mark.parametrize("frm_setting,sender,queued", [("alice", "alice", True), ("carol,alice", "alice", True),
                                                       ("carol,Alice", "alice", True),      # 서버 login 은 COLLATE NOCASE
                                                       ("carol", "alice", False), ("", "alice", False)])
def test_picked_needs_the_sender_in_the_list(bob, frm_setting, sender, queued):
    put(bob, frm=sender)
    mode(bob, "picked", frm_setting)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is queued
    if queued:
        assert askdraft.auto_why(bob, ASK, now=NOW) == "이 차례에 이미 띄웠다"
    else:
        assert askdraft.auto_why(bob, ASK, now=NOW) == "고른 사람이 아니다"
        assert rows(bob) == []


def test_my_login_is_compared_without_case(bob):
    put(bob)
    mode(bob, "auto")
    bob.execute("UPDATE setting SET value='Bob' WHERE key='team.login'")
    bob.commit()
    assert askdraft.auto_why(bob, ASK, now=NOW) is None


@pytest.mark.parametrize("frm_setting", ["", "carol"])
def test_auto_ignores_the_list(bob, frm_setting):
    put(bob)
    mode(bob, "auto", frm_setting)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True
    [r] = rows(bob)
    assert (r["ask_id"], r["how"], r["state"], r["from_login"], r["model"]) == (ASK, "auto", "queued", "alice", "sonnet")
    assert r["turned_at"] and r["started"] == NOW


def test_model_setting_is_carried(bob):
    put(bob)
    mode(bob, "auto")
    tracker.setting_set(bob, "ask.draft_model", "opus")
    askdraft.offer_auto(bob, ASK, now=NOW)
    assert rows(bob)[0]["model"] == "opus"


# ── 내 차례·사실 물음 ────────────────────────────────────────────────

def test_not_my_turn(bob):
    mode(bob, "auto")
    put(bob, frm="bob", to="alice")                              # 내가 물은 요청
    assert askdraft.auto_why(bob, ASK, now=NOW) == "내 차례가 아니다"
    put(bob, 6002)
    bob.execute("UPDATE team_ask SET state='answered' WHERE issue_id=6002")
    bob.commit()
    assert askdraft.auto_why(bob, 6002, now=NOW) == "내 차례가 아니다"
    assert askdraft.auto_why(bob, 99999, now=NOW) == "내 차례가 아니다"       # 요청이 아니다
    assert rows(bob) == []


def test_no_open_fact_leaves_no_row(bob):
    mode(bob, "auto")
    put(bob, items=[{"seq": 1, "kind": "person", "round": 1}])
    assert askdraft.auto_why(bob, ASK, now=NOW) == "사실 물음이 없다"
    assert askdraft.offer_auto(bob, ASK, now=NOW) is False
    assert rows(bob) == []


def test_answered_fact_is_not_open(bob):
    mode(bob, "auto")
    put(bob, questions=2, items=[{"seq": 1, "kind": "fact", "round": 1}, {"seq": 2, "kind": "fact", "round": 1}])
    bob.execute("UPDATE issue_decision SET state='answered' WHERE issue_id=? AND seq=1", (ASK,))
    bob.commit()
    assert askdraft.auto_why(bob, ASK, now=NOW) is None             # 둘째가 아직 열렸다
    bob.execute("UPDATE issue_decision SET state='answered' WHERE issue_id=? AND seq=2", (ASK,))
    bob.commit()
    assert askdraft.auto_why(bob, ASK, now=NOW) == "사실 물음이 없다"


# ── 같은 차례는 한 번 ────────────────────────────────────────────────

def test_same_turn_once_but_a_new_turn_queues_again(bob):
    mode(bob, "auto")
    put(bob)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True
    assert askdraft.offer_auto(bob, ASK, now=NOW) is False        # 같은 줄을 다시 받았다(세대 바뀜)
    assert askdraft.auto_why(bob, ASK, now=NOW) == "이 차례에 이미 띄웠다"
    assert len(rows(bob)) == 1
    bob.execute("UPDATE team_ask SET turned_at=? WHERE issue_id=?", (at(5), ASK))        # 공이 다시 왔다
    bob.commit()
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True
    assert len(rows(bob)) == 2


def test_a_manual_row_of_this_turn_also_counts(bob):
    mode(bob, "auto")
    put(bob)
    askdraft._insert(bob, ASK, how="manual", model="sonnet", state="done", now=NOW)
    assert askdraft.auto_why(bob, ASK, now=NOW) == "이 차례에 이미 띄웠다"


# ── 상한 ────────────────────────────────────────────────────────────

def _fill(conn, n, *, frm="alice", how="auto", day=None, base=7000):
    for k in range(n):
        iid = base + k + (0 if frm == "alice" else 500)
        put(conn, iid, frm=frm)
        askdraft._insert(conn, iid, how=how, model="sonnet", state="done", now=day or NOW)


def test_constants():
    assert (askdraft.DAY_MAX, askdraft.DAY_MAX_PER_FROM) == (10, 5)


def test_day_cap_boundary(bob):
    mode(bob, "auto")
    for k in range(9):                                            # 서로 다른 보낸 사람 — 한 사람 상한에 안 걸리게
        put(bob, 7000 + k, frm=f"u{k}")
        askdraft._insert(bob, 7000 + k, how="auto", model="sonnet", state="done", now=NOW)
    put(bob)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True         # 10번째는 뜬다
    put(bob, 6002, frm="zed")
    assert askdraft.auto_why(bob, 6002, now=NOW) == "오늘 저절로 10번을 넘었다"       # 11번째는 안 뜬다
    assert askdraft.offer_auto(bob, 6002, now=NOW) is False
    assert len(rows(bob)) == 10


def test_per_sender_cap_boundary(bob):
    mode(bob, "auto")
    _fill(bob, 4)
    put(bob)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True         # 5번째는 뜬다
    put(bob, 6002)
    assert askdraft.auto_why(bob, 6002, now=NOW) == "오늘 이상민 의 요청으로 5번을 넘었다"   # 6번째는 안 뜬다
    put(bob, 6003, frm="carol")
    assert askdraft.auto_why(bob, 6003, now=NOW) is None          # 다른 사람 것은 뜬다


def test_caps_count_auto_rows_of_today_only(bob):
    mode(bob, "auto")
    _fill(bob, 5, how="manual")                                   # 누른 것은 안 센다
    _fill(bob, 5, day=YESTERDAY, base=8000)                       # 어제 것은 안 센다
    put(bob)
    assert askdraft.auto_why(bob, ASK, now=NOW) is None


# ── 계정 브레이크 ────────────────────────────────────────────────────

def test_account_brake_leaves_an_error_row_with_the_reason(bob, monkeypatch):
    mode(bob, "auto")
    put(bob)
    seen = []
    monkeypatch.setattr(launchgate, "acct_block", lambda conn, by, **kw: (seen.append(by), "계정 여유가 없다(x)")[1])
    assert askdraft.auto_why(bob, ASK, now=NOW) == "계정 여유가 없다(x)"
    assert askdraft.offer_auto(bob, ASK, now=NOW) is False
    assert seen[0] == "askdraft"
    [r] = rows(bob)
    assert (r["state"], r["how"], r["error"], r["ended"]) == ("error", "auto", "계정 여유가 없다(x)", NOW)
    assert askdraft.last(bob, ASK, now=NOW)["state"] == "error"
    assert askdraft.offer_auto(bob, ASK, now=NOW) is False        # 같은 차례에 다시 오면 행을 더 안 만든다
    assert len(rows(bob)) == 1


def test_brake_comes_after_the_caps(bob, monkeypatch):
    mode(bob, "auto")
    _fill(bob, 5)
    put(bob)
    monkeypatch.setattr(launchgate, "acct_block", lambda conn, by, **kw: "계정 여유가 없다(x)")
    assert askdraft.auto_why(bob, ASK, now=NOW).startswith("오늘 이상민")


# ── 커밋 뒤 한 줄 ────────────────────────────────────────────────────

def test_run_after_offers_when_the_ball_comes_to_me(bob):
    mode(bob, "auto")
    pull_page(bob, send_page(iid=ASK, frm="alice", to="bob", questions=1))
    assert [(r["ask_id"], r["state"]) for r in rows(bob)] == [(ASK, "queued")]


def test_run_after_leaves_manual_and_my_own_asks_alone(bob):
    pull_page(bob, send_page(iid=ASK, frm="alice", to="bob", questions=1))          # manual(공장값)
    mode(bob, "auto")
    pull_page(bob, send_page(iid=ASK + 1, frm="bob", to="alice", questions=1))      # 내가 물었다
    assert rows(bob) == []


def test_run_after_survives_a_failure(bob, monkeypatch, capsys):
    mode(bob, "auto")
    monkeypatch.setattr(askdraft, "offer_auto", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    pull_page(bob, send_page(iid=ASK, frm="alice", to="bob", questions=1))
    assert "askdraft" in capsys.readouterr().err


def test_run_after_new_turn_after_asked_back(bob):
    mode(bob, "auto")
    pull_page(bob, send_page(iid=ASK, frm="alice", to="bob", questions=1))
    pull_page(bob, turn_page(ASK, "bob", "asked_back", turned_at=at(1)))
    pull_page(bob, turn_page(ASK, "alice", "waiting", turned_at=at(2)))
    assert len(rows(bob)) == 2


# ── 집기(take_queued) ────────────────────────────────────────────────

def _queue(conn, iid, now=NOW):
    return askdraft._insert(conn, iid, how="auto", model="sonnet", state="queued", now=now)


def test_take_queued_takes_the_oldest_and_starts_it_now(bob):
    put(bob, 6001), put(bob, 6002)
    a, b = _queue(bob, 6001, at(-30)), _queue(bob, 6002, at(-20))
    got = askdraft.take_queued(bob)
    assert got == a
    r = rows(bob, id=a)[0]
    assert r["state"] == "running" and r["started"] >= at(-1)       # 넣은 때가 아니라 지금 — 곧바로 중단됨으로 안 읽힌다
    assert askdraft.last(bob, 6001)["state"] == "running"
    assert rows(bob, id=b)[0]["state"] == "queued"


def test_take_queued_does_not_pick_while_one_runs(bob):
    put(bob, 6001), put(bob, 6002)
    askdraft._open_running(bob, 6001, how="manual", model="sonnet", now=tracker._now())
    q = _queue(bob, 6002)
    assert askdraft.take_queued(bob) is None
    assert rows(bob, id=q)[0]["state"] == "queued"


def test_take_queued_closes_a_stale_running_row_and_goes_on(bob):
    put(bob, 6001), put(bob, 6002)
    old = askdraft._insert(bob, 6001, how="manual", model="sonnet", state="running", now=at(-60 * 24))
    q = _queue(bob, 6002)
    assert askdraft.take_queued(bob) == q
    assert (rows(bob, id=old)[0]["state"], rows(bob, id=old)[0]["error"]) == ("error", askdraft.ABANDONED)


def test_take_queued_nothing_queued(bob):
    assert askdraft.take_queued(bob) is None


def test_take_queued_is_race_safe(bob):
    put(bob, 6001), put(bob, 6002)
    _queue(bob, 6001), _queue(bob, 6002)
    first = askdraft.take_queued(bob)
    assert first is not None and askdraft.take_queued(bob) is None   # 하나가 돌면 둘째는 못 집는다


# ── tick ─────────────────────────────────────────────────────────────

def test_tick_spawns_one_and_not_while_running(bob, monkeypatch):
    mode(bob, "auto")
    put(bob, 6001), put(bob, 6002)
    a, b = _queue(bob, 6001), _queue(bob, 6002)
    spawned = []
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: spawned.append(rid))
    assert askdraft.tick(bob) == 1 and spawned == [a]
    assert askdraft.tick(bob) == 0 and spawned == [a]               # a 가 running 이라 b 는 기다린다
    assert rows(bob, id=b)[0]["state"] == "queued"


def test_tick_leaves_queued_while_the_account_brake_holds(bob, monkeypatch):
    mode(bob, "auto")
    put(bob)
    q = _queue(bob, ASK)
    monkeypatch.setattr(launchgate, "acct_block", lambda conn, by, **kw: "계정 여유가 없다(x)")
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: pytest.fail("띄우면 안 된다"))
    assert askdraft.tick(bob) == 0
    assert rows(bob, id=q)[0]["state"] == "queued"


def test_tick_closes_queued_rows_when_the_setting_is_switched_off(bob, monkeypatch):
    put(bob)
    mode(bob, "auto")
    askdraft.offer_auto(bob, ASK, now=NOW)
    mode(bob, "manual")                                              # 줄 선 뒤 사용자가 끈다
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: pytest.fail("띄우면 안 된다"))
    assert askdraft.tick(bob) == 0
    [r] = rows(bob)
    assert (r["state"], r["error"]) == ("error", askdraft.SWITCHED_OFF)
    mode(bob, "auto")                                                # 다시 켜도 옛 줄은 안 살아난다
    assert askdraft.tick(bob) == 0
    assert rows(bob)[0]["state"] == "error"


def test_start_replaces_a_queued_auto_row_of_the_same_ask(bob, monkeypatch):
    put(bob, 6001), put(bob, 6002)
    mode(bob, "auto")
    q = _queue(bob, 6001)
    other = _queue(bob, 6002)
    spawned = []
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: spawned.append(rid))
    monkeypatch.setattr(askdraft, "_stop_why", lambda conn, iid: None)
    rid = askdraft.start(bob, 6001, how="manual")
    assert rid not in (q, other) and spawned == [rid]
    assert (rows(bob, id=q)[0]["state"], rows(bob, id=q)[0]["error"]) == ("error", askdraft.REPLACED)
    assert rows(bob, id=other)[0]["state"] == "queued"               # 다른 요청의 줄은 그대로
    assert askdraft.tick(bob) == 0 and spawned == [rid]              # 눌러 뜬 것이 돌고 있다 — tick 은 아무것도 안 집는다
    askdraft._close(bob, rid, state="done")
    assert askdraft.tick(bob) == 1 and spawned == [rid, other]       # 같은 요청 줄은 이미 닫혔다, 다른 요청 것만 집힌다


def test_start_that_hits_busy_keeps_the_queued_row(bob, monkeypatch):
    put(bob, 6001), put(bob, 6002)
    q = _queue(bob, 6001)
    askdraft._open_running(bob, 6002, how="manual", model="sonnet", now=tracker._now())
    monkeypatch.setattr(askdraft, "_stop_why", lambda conn, iid: None)
    with pytest.raises(RuntimeError):
        askdraft.start(bob, 6001, how="manual")
    assert rows(bob, id=q)[0]["state"] == "queued"


def test_rows_that_never_launched_do_not_use_the_caps(bob, monkeypatch):
    mode(bob, "auto")
    for k in range(10):                                              # 계정 브레이크로 안 뜬 줄 10개
        put(bob, 7000 + k, frm=f"u{k}")
        askdraft._insert(bob, 7000 + k, how="auto", model="sonnet", state="error", now=NOW, error="계정 여유가 없다(a 주간 99%, 기준 90%)")
    for k in range(5):                                               # 꺼짐·대신함으로 닫힌 줄, 한 사람 몫(alice)
        put(bob, 7100 + k)
        askdraft._insert(bob, 7100 + k, how="auto", model="sonnet", state="error", now=NOW,
                         error=(askdraft.SWITCHED_OFF, askdraft.REPLACED)[k % 2])
    put(bob)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True            # 11번째·6번째여도 뜬다
    for k in range(9):                                               # 돌다 실패한 줄은 센다(세션을 띄웠다)
        put(bob, 7200 + k, frm=f"v{k}")
        askdraft._insert(bob, 7200 + k, how="auto", model="sonnet", state="error", now=NOW, error="claude 가 실패했다")
    put(bob, 6002, frm="zed")
    assert askdraft.auto_why(bob, 6002, now=NOW) == "오늘 저절로 10번을 넘었다"


def test_a_re_asked_question_is_an_open_fact_by_the_same_seq(bob):
    """서버는 다시 묻기로 더한 물음도 결정 하나(`issue_decision`, 같은 seq)로 세우고 `ask.items` 에 `{seq, kind, round: 2}` 로 더한다
    (`server/asks.py:_add_questions`) — 1번은 답했고 2차 2번이 열린 꼴."""
    mode(bob, "auto")
    put(bob, questions=2, items=[{"seq": 1, "kind": "fact", "round": 1}, {"seq": 2, "kind": "fact", "round": 2}])
    bob.execute("UPDATE issue_decision SET state='answered' WHERE issue_id=? AND seq=1", (ASK,))
    bob.commit()
    assert askdraft.auto_why(bob, ASK, now=NOW) is None
    bob.execute("UPDATE issue_decision SET state='answered' WHERE issue_id=? AND seq=2", (ASK,))
    bob.commit()
    assert askdraft.auto_why(bob, ASK, now=NOW) == "사실 물음이 없다"


def test_tick_without_the_table_is_zero():
    c = tracker.connect()
    try:
        assert askdraft.tick(c) == 0
    finally:
        c.close()


def test_step_runs_the_tick_and_survives_failure(bob, monkeypatch, capsys):
    """콘솔 상주 스레드의 한 바퀴(최종 리뷰 C1) — 제 연결로 `tick` 을 돌려 줄 선 행을 띄우고, 예외는 stderr 에 적고 0 이다."""
    mode(bob, "auto")
    put(bob)
    q = _queue(bob, ASK)
    spawned = []
    monkeypatch.setattr(askdraft, "spawn", lambda rid, runner=None: spawned.append(rid))
    assert askdraft.step(NOW) == 1 and spawned == [q]
    monkeypatch.setattr(askdraft, "tick", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    assert askdraft.step(NOW) == 0
    assert "RuntimeError: boom" in capsys.readouterr().err


def test_loop_keeps_going_after_a_failed_round(monkeypatch):
    calls, naps = [], []

    def tick(conn, now=None):
        calls.append(now)
        if len(calls) == 1:
            raise RuntimeError("첫 바퀴만 진다")
        return 0
    monkeypatch.setattr(askdraft, "tick", tick)
    askdraft._loop(rounds=3, sleep=naps.append)
    assert len(calls) == 3 and naps == [askdraft.LOOP_S] * 3


def test_only_the_console_thread_takes_queued_rows():
    """줄 선 행을 집는 곳은 콘솔 상주 스레드 하나다 — 배치(`batch.service`, Type=oneshot)는 몇 초 뒤 끝나 띄운 데몬 스레드와 claude 자식을
    함께 죽인다. 배치에 집는 단계가 돌아오면 그 둘이 다투어 짧게 사는 쪽이 이길 때 같은 사고가 난다."""
    src = open(batch.__file__, encoding="utf-8").read()
    for word in ("ask_drafts", "askdraft.tick", "askdraft.step", "take_queued", "import askdraft"):
        assert word not in src, word
    assert not hasattr(batch, "ask_drafts")


def test_console_main_starts_the_draft_thread(monkeypatch, _no_console_threads):
    import console as console_mod
    import helpers
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "ask-draft" in _no_console_threads
    assert _no_console_threads.index("ask-draft") > _no_console_threads.index("team-sync")
    monkeypatch.setattr(askdraft, "start_thread", lambda: "th")
    assert helpers._REAL_ASK_DRAFT() == "th"                    # autouse `_no_console_threads` 가 덮은 진짜
    assert console_mod._ask_draft is not helpers._REAL_ASK_DRAFT


# ── Claude 를 안 쓰는 관제소(이슈 #20643) ──────────────────────────────

@pytest.fixture(params=[True, False], ids=["loaded", "plugin-off"])
def api_only(request, bob, monkeypatch, tmp_path):
    """설정은 API 뿐인 관제소. 구동기 플러그인이 꺼져 있어도 Claude 를 부르지 않는다."""
    if request.param:
        helpers.fake_driver(monkeypatch, tmp_path)
    monkeypatch.setattr(askdraft, "spawn", lambda *a, **k: pytest.fail("초안 세션을 띄웠다"))
    return lambda: defaults.put(bob, "driver.on", "api")


def test_api_only_console_never_queues(bob, api_only):
    mode(bob, "auto")
    api_only()
    put(bob)
    assert askdraft.auto_why(bob, ASK, now=NOW) == askdraft.NO_CLAUDE
    assert askdraft.offer_auto(bob, ASK, now=NOW) is False and rows(bob) == []


def test_api_only_console_closes_what_was_queued(bob, api_only):
    """줄 선 뒤에 구동기를 바꿨다 — 두면 30초마다 다시 보고, 되돌리는 순간 한꺼번에 뜬다."""
    mode(bob, "auto")
    put(bob)
    assert askdraft.offer_auto(bob, ASK, now=NOW) is True
    api_only()
    assert askdraft.tick(bob, now=NOW) == 0
    [r] = rows(bob)
    assert (r["state"], r["error"], r["ended"]) == ("error", askdraft.NO_CLAUDE, NOW)
    assert askdraft._auto_today(bob, NOW) == 0                    # 띄우지 않았으니 하루 상한을 안 먹는다


def test_api_only_console_says_why_on_a_press(bob, api_only):
    put(bob)
    api_only()
    assert askdraft.blocked_why(bob, ASK) == askdraft.NO_CLAUDE and rows(bob) == []
    askdraft.start(bob, ASK, how="manual")
    [r] = rows(bob)
    assert (r["state"], r["error"]) == ("error", askdraft.NO_CLAUDE)
