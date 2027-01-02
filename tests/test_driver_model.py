"""고른 모델이 구동기를 정한다(이슈 #20731) — 설정 `driver.on` 이 `both` 일 때만이다. 발사 앞의 물음과 `dispatch.run_claude` 가 같은 답을 내고,
상자의 막이(`driver.require`·표식 `driver:api`)와 조정·조수 이슈의 막이는 어느 모델에도 안 뚫린다."""
import time

import pytest

import acctroom
import batch
import coord
import defaults
import dispatch
import driver
import farwait
import helpers
import inbox
import issues
import launchgate
import merge_worker
import pcpick
import plainchat
import repos
import secretary_ledger
import sessguard
import tracker
from test_driver_route import _no_claude, _put, broken, fake  # noqa: F401 — 픽스처

TAG = tracker.DRIVER_TAG_PREFIX + "api"
CLAUDE_MODEL, API_MODEL = "sonnet", "fake-big"
MODELS = ["", CLAUDE_MODEL, API_MODEL]


def _set(conn, on="both", default="claude", **kw):
    defaults.put(conn, "driver.on", on)
    defaults.put(conn, "driver.default", default)
    for key, value in kw.items():
        defaults.put(conn, key.replace("__", "."), value)


def _want(on, default, model):
    """그 모델로 띄우면 갈 구동기."""
    if on != "both":
        return on
    return {"": default, CLAUDE_MODEL: "claude", API_MODEL: "api"}[model]


@pytest.fixture
def world(fake, conn, monkeypatch):  # noqa: F811
    """Claude 의 몸통만 대역이다. `went()` 는 그 뒤로 어느 구동기로 떴나, 안 떴으면 빈 글."""
    w = type("World", (), {})()
    w.conn, w.api, w.claude, seen = conn, fake, [], [0, 0]
    monkeypatch.setattr(dispatch, "_launch_now",
                        lambda **kw: w.claude.append(kw) or ("cl", 0, f"backgrounded · {len(w.claude):08x} · cl"))
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: [])
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(dispatch, "agents_all", lambda: [])
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)

    def went():
        now = [len(w.claude), len(fake.live())]
        got = "claude" * (now[0] - seen[0]) + "api" * (now[1] - seen[1])
        seen[:] = now
        return got
    w.went = went
    return w


def _issue(conn, model="", tags="", state="doing", **kw):
    iid = tracker.create(conn, "이슈", size="M", **kw)
    tracker.add_issue_tag(conn, iid, f"repo:{repos.NO_REPO}")
    if tags:
        tracker.add_issue_tag(conn, iid, tags)
    if model:
        tracker.set_launch_preset(conn, iid, model=model)
    tracker.update(conn, iid, state=state)
    return iid


def _full():
    acctroom.publish([{"name": "a1", "weekly_pct": 95, "resets_at": None, "active": True}])


# ── 고르는 표 ──

@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("default", ["claude", "api"])
@pytest.mark.parametrize("on", ["claude", "api", "both"])
def test_question_and_launch_agree(world, on, default, model):
    """켠 구동기 × 고른 모델 — 모델로 물은 것, 이슈로 물은 것, 맨 발사, 이슈의 자동 발사와 사람 발사가 모두 같다."""
    conn, want = world.conn, _want(on, default, model)
    _set(conn, on, default)
    iid = _issue(conn, model)
    assert driver.pick(conn, model or "-") == driver.pick(conn, iid=iid) == want
    assert driver.refusal(conn, iid) == driver.refusal(conn, model=model or "-") == ""
    assert driver.launches_claude(conn, iid) is driver.launches_claude(conn, model=model or "-") is (want == "claude")
    assert dispatch.run_claude("안녕", "s", cwd="/tmp", model=model or None)[1] == 0 and world.went() == want
    line = issues._auto_launch(conn, iid, None, by="own")
    assert line.startswith("launched") and world.went() == want, line
    hand = _issue(conn, model)
    opts = issues.manual_launch_opts(conn, hand)
    assert issues._launch_core(conn, hand, tracker.get(conn, hand), opts, "글").kind == "ok" and world.went() == want
    used = driver.launch_values(model, "")[0]
    assert (used in driver.get("api").models().names) is (want == "api") or used in ("", "-")


@pytest.mark.parametrize("name", [None, "", "-", "no-such-model", "haiku"])
@pytest.mark.parametrize("default", ["claude", "api"])
def test_a_name_nobody_lists_goes_to_the_default(world, default, name):
    _set(world.conn, "both", default)
    assert driver.pick(world.conn, name) == default


def test_one_driver_does_not_read_the_model(world, monkeypatch):
    """하나만 켠 관제소는 고른 모델도 이슈도 안 본다 — `fit` 이 갈아 끼우는 것도 그대로다."""
    monkeypatch.setattr(issues, "next_model", lambda *a, **k: pytest.fail("이슈의 모델을 읽었다"))
    iid = _issue(world.conn, API_MODEL)
    for on in ("claude", "api"):
        _set(world.conn, on)
        assert driver.pick(world.conn, lambda: pytest.fail("모델을 물었다"), iid) == driver.pick(world.conn, iid=iid) == on
    res = dispatch.run_claude("안녕", "s", cwd="/tmp", model=CLAUDE_MODEL)
    assert world.went() == "api" and dispatch.replaced(res)[0]["model"] == "fake-small"


def test_an_api_only_console_launches_the_model_the_issue_picked(world, monkeypatch):
    """모델을 안 적은 띄우기(`bin/issue-launch <번호>`)가 이슈에 고른 모델을 첫 모델로 바꾸지 않는다. Claude 만 켠 관제소는 이슈를 읽지 않는다."""
    conn = world.conn
    _set(conn, "api")                       # 먼저 켠다 — Claude 만 켠 관제소는 이 모델을 판에 못 정한다
    iid = _issue(conn, "fake-big")
    assert issues.form_model(conn, iid, {}) == "fake-big"
    assert issues.form_model(conn, iid, {"model": ["fake-small"]}) == "fake-small"
    _set(conn, "api", launch__model="fake-big")                     # Claude 를 쓰던 때 정한 모델은 설정이 고른 API 모델을 밀어내지 않는다
    old = _issue(conn, CLAUDE_MODEL)
    assert tracker.get(conn, old)["launch_model"] == CLAUDE_MODEL and issues.form_model(conn, old, {}) == "fake-big"
    _set(conn, "claude")
    monkeypatch.setattr(issues, "next_model", lambda *a, **k: pytest.fail("이슈의 모델을 읽었다"))
    assert issues.form_model(conn, iid, {}) == driver.launch_settings(conn)["launch.model"]


def test_claude_only_never_asks_what_is_loaded(conn, monkeypatch):
    _set(conn, "claude")
    monkeypatch.setattr(driver, "_ensure", lambda: pytest.fail("구동기를 실었다"))
    assert [driver.pick(conn, m) for m in (None, CLAUDE_MODEL, API_MODEL)] == ["claude"] * 3


@pytest.mark.parametrize("kw, last, want", [
    ({}, None, "api"),                                                      # 공장값 opus 는 아무도 안 골랐다
    ({"launch__model": "sonnet"}, None, "claude"), ({"launch__model": API_MODEL}, None, "api"),
    ({}, {"model": "opus"}, "claude"), ({}, {"model": API_MODEL}, "api")])
def test_factory_model_is_not_a_choice(world, kw, last, want):
    """기본 구동기가 API 면 공장값 그대로인 설정 모델은 그 구동기의 기본이 된다. 사람이 고친 설정과 앞 회차의 모델은 고른 값이다."""
    _set(world.conn, "both", "api", **kw)
    iid = _issue(world.conn)
    line = issues._auto_launch(world.conn, iid, last, by="own")
    assert line.startswith("launched") and world.went() == want, line
    assert _set(world.conn, "both", "claude") is None and driver.launch_settings(world.conn) == defaults.load(world.conn, "launch")


def test_the_next_round_stays_on_the_driver_of_the_last(world):
    _set(world.conn, "both", "claude")
    iid = _issue(world.conn, API_MODEL)
    assert issues._auto_launch(world.conn, iid, None, by="own").startswith("launched") and world.went() == "api"
    tracker.set_launch_preset(world.conn, iid, model="")
    assert issues.next_model(world.conn, iid) == API_MODEL and driver.launches_claude(world.conn, iid) is False


# ── 상자의 막이 ──

@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("default", ["claude", "api"])
def test_a_box_request_never_leaves_the_box(world, default, model):
    conn = world.conn
    _set(conn, "both", default)
    iid, inside = _issue(conn, model), _want("both", default, model) == "api"
    with driver.requiring("api"):
        assert bool(driver.refusal(conn, iid)) is not inside
        assert driver.launches_claude(conn, iid) is False
        rc = dispatch.run_claude("안녕", "s", cwd="/tmp", model=model or None)[1]
        assert (rc == 0) is inside and world.went() == ("api" if inside else "")
        line = issues._auto_launch(conn, iid, None, by="own")
    assert line.startswith("launched") is inside and world.went() == ("api" if inside else ""), line
    assert driver.pinned(tracker.get(conn, iid)) == "api" and tracker.get(conn, iid)["launch_model"] == model


@pytest.mark.parametrize("by", ["own", "event", "queue", "date"])
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("default", ["claude", "api"])
def test_a_tagged_issue_never_leaves_the_box_by_itself(world, default, model, by):
    conn = world.conn
    _set(conn, "both", default)
    iid, inside = _issue(conn, model, TAG), _want("both", default, model) == "api"
    row = tracker.get(conn, iid)
    assert bool(driver.pin_refusal(conn, row)) is not inside
    assert launchgate.is_pin(launchgate.block(conn, row, by=by)) is not inside
    line = issues._auto_launch(conn, iid, None, by=by)
    assert line.startswith("launched") is inside and world.went() == ("api" if inside else ""), line


def test_a_tagged_issue_is_held_when_the_model_changes_after_the_gate(world, monkeypatch):
    """문을 지난 뒤 다른 모델로 바뀌어도 발사가 표식을 다시 건다."""
    _set(world.conn, "both")
    iid = _issue(world.conn, CLAUDE_MODEL, TAG)
    monkeypatch.setattr(launchgate, "block", lambda *a, **k: None)
    assert not issues._auto_launch(world.conn, iid, None, by="own").startswith("launched") and world.went() == ""


def test_picking_a_model_never_writes_the_tag(world):
    _set(world.conn, "both")
    iid = _issue(world.conn, API_MODEL)
    assert issues._auto_launch(world.conn, iid, None, by="own").startswith("launched")
    assert driver.pinned(tracker.get(world.conn, iid)) == ""


# ── 조정과 조수 ──

@pytest.mark.parametrize("model", MODELS)
def test_coordinator_and_secretary_issues_go_only_to_claude(world, model):
    conn = world.conn
    _set(conn, "both", "claude")
    coord_iid, child = _issue(conn, model, tracker.COORD_TAG), _issue(conn, model)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (coord_iid, child))
    conn.commit()
    for iid in (coord_iid, child, _issue(conn, model, secretary_ledger.TAG), _issue(conn, model, secretary_ledger.TEMP_TAG)):
        rc, out = dispatch.run_claude("안녕", "s", cwd="/tmp", model=model or None, issue_id=iid)[1:]
        why = driver.refusal(conn, iid, model or "-")
        if model == API_MODEL:
            assert rc == 2 and why and why in out and world.went() == ""
        else:
            assert rc == 0 and why == "" and world.went() == "claude"


# ── 계정 여유 ──

@pytest.mark.parametrize("by", ["own", "event", "queue", "date"])
@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("default", ["claude", "api"])
def test_full_account_holds_only_what_goes_to_claude(world, default, model, by):
    conn = world.conn
    _set(conn, "both", default)
    _full()
    iid, claude = _issue(conn, model), _want("both", default, model) == "claude"
    assert bool(launchgate.acct_block(conn, by, iid=iid)) is claude
    assert launchgate.room_state(conn, iid=iid).state == ("full" if claude else "off")
    assert [r["id"] for r in launchgate.split(conn, by, [tracker.get(conn, iid)])] == ([] if claude else [iid])
    assert not launchgate.all_full(conn, by)
    line = issues._auto_launch(conn, iid, None, by=by)
    assert line.startswith("launch-held" if claude else "launched") and world.went() == ("" if claude else "api"), line


def _queued(conn, model):
    tracker.set_src("web", "판정 칸")
    try:
        return _issue(conn, model, state="open", owner="claude")
    finally:
        tracker.clear_src()


@pytest.fixture
def idle(monkeypatch):
    """산 이슈 세션이 하나도 없다."""
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda *a, **k: 0)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})


def test_queue_starts_the_api_issue_behind_held_claude_ones(world, idle):
    """앞줄이 계정 여유에 막혀도 뒤의 API 이슈는 뜬다."""
    conn = world.conn
    _set(conn, "both", launch__queue_cap="1")
    _full()
    ahead = [_queued(conn, CLAUDE_MODEL), _queued(conn, "")]
    last = _queued(conn, API_MODEL)
    n, said = batch.fill_launch_queue()
    assert (n, world.went()) == (1, "api"), said
    assert tracker.get(conn, last)["state"] == "doing" and {tracker.get(conn, i)["state"] for i in ahead} == {"open"}


def test_parked_rounds_wait_by_their_own_model(world):
    conn = world.conn
    _set(conn, "claude")
    _full()
    parked = {}
    for model in (CLAUDE_MODEL, API_MODEL):
        parked[model] = _issue(conn)
        assert issues._auto_launch(conn, parked[model], {"model": model}, by="own").startswith("launch-held")
    _set(conn, "both")
    n, said = batch.resume_on_acct()
    assert (n, world.went()) == (1, "api"), said
    waits = {m: tracker.WAIT_ACCT_TAG in tracker.get(conn, i)["tags"] for m, i in parked.items()}
    assert waits == {CLAUDE_MODEL: True, API_MODEL: False}


def test_slot_waiters_go_by_their_own_model(world):
    conn = world.conn
    _set(conn, "both")
    _full()
    ids = {}
    for model in (CLAUDE_MODEL, API_MODEL):
        ids[model] = tracker.create(conn, "바로", size="S")
        for tag in (f"repo:{repos.NO_REPO}", issues.SPAWN_TAG, tracker.WAIT_SLOT_TAG):
            tracker.add_issue_tag(conn, ids[model], tag)
        tracker.set_launch_preset(conn, ids[model], model=model)
    n, said = batch.resume_on_slot()
    assert (n, world.went()) == (1, "api"), said
    assert tracker.WAIT_SLOT_TAG in tracker.get(conn, ids[CLAUDE_MODEL])["tags"]


# ── 폴더 신뢰와 PC ──

def test_folder_trust_is_asked_by_the_model(world, monkeypatch):
    conn = world.conn
    _set(conn, "both")
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    api, claude = _issue(conn, API_MODEL), _issue(conn, CLAUDE_MODEL)
    repos.check_launch(conn, api)
    assert dispatch.launch_place(conn, api)[1] == ""
    with pytest.raises(repos.PickRefused, match="폴더 신뢰"):
        repos.check_launch(conn, claude)
    with driver.choosing(claude, API_MODEL):            # 폼에서 이번만 고른 모델이 이슈의 것을 이긴다
        repos.check_launch(conn, claude)
        with pytest.raises(repos.PickRefused, match="폴더 신뢰"):
            repos.check_launch(conn, _issue(conn, CLAUDE_MODEL))        # 다른 이슈에는 안 듣는다
    repos.check_pick(conn, repos.NO_REPO, API_MODEL)
    with pytest.raises(repos.PickRefused, match="폴더 신뢰"):
        repos.check_pick(conn, repos.NO_REPO, CLAUDE_MODEL)
    issue = tracker.get(conn, claude)
    res = issues._launch_core(conn, claude, issue, {**issues.manual_launch_opts(conn, claude), "model": API_MODEL}, "글")
    assert res.kind == "ok" and world.went() == "api"


def test_pc_facts_answer_per_issue(world):
    _set(world.conn, "both")
    f, api, claude = pcpick.Facts(world.conn, ()), _issue(world.conn, API_MODEL), _issue(world.conn, CLAUDE_MODEL)
    assert (f.claude(api), f.claude(claude), f.claude(api), f.claude()) == (False, True, False, True)
    with driver.choosing(model=API_MODEL):
        assert f.claude() is False


# ── 이슈 밖의 발사 ──

@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("default", ["claude", "api"])
def test_batch_job_goes_by_its_model(world, monkeypatch, default, model):
    """게이트와 자리의 물음까지 잡의 모델로 답한다."""
    _set(world.conn, "both", default)
    want, asked = _want("both", default, model), []
    monkeypatch.setitem(batch.CATALOG, "t-job", {"title": "t", "action": "session", "payload": "글", "gate": "t-gate"})
    monkeypatch.setitem(batch.GATES, "t-gate", lambda manual=False: asked.append(driver.pick()) or (True, ""))
    monkeypatch.setattr(batch, "_session_place", lambda repo, home: asked.append(driver.pick()) or ("/tmp", "", None))
    job = {"id": 1, "key": "t", "catalog_key": "t-job", "model": model, "effort": ""}
    ok, said, _burn = batch._launch(job, {}, prefix="머리")
    assert ok and asked == [want, want] and world.went() == want, said


def test_chat_goes_by_the_picked_model(world):
    conn = world.conn
    _set(conn, "both", chat__model=API_MODEL)
    _full()
    assert plainchat._model(conn) == API_MODEL and plainchat.room(conn)["state"] == "off"
    iid = plainchat.new(conn, "안녕", [], repo=repos.NO_REPO, nonce="n1", model=CLAUDE_MODEL)["id"]
    assert plainchat.room(conn, of=iid)["state"] == "full" and issues.next_model(conn, iid) == CLAUDE_MODEL


def test_repair_session_has_no_model(world, monkeypatch):
    """수리 세션은 모델을 안 고른다 — 이슈에 API 모델이 정해져 있어도 물음은 기본 구동기로 답한다."""
    asked = []
    real = driver.refusal
    monkeypatch.setattr(driver, "refusal", lambda conn=None, iid=None, model=None: asked.append(model) or real(conn, iid, model))
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda path, branch: "/tmp")
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": "/tmp"})
    monkeypatch.setattr(merge_worker.mergehome, "base_here", lambda key: ("main", ""))
    monkeypatch.setattr(merge_worker, "_notify", lambda *a, **k: None)
    monkeypatch.setattr(merge_worker, "repair_prompt", lambda *a, **k: "고쳐라")
    _set(world.conn, "both")
    iid = _issue(world.conn, API_MODEL)
    row = {"id": 1, "issue_id": iid, "branch": "b", "repo": "", "pc": "", "detail": ""}
    merge_worker.launch_repair(row, "conflict", "충돌")
    assert asked == ["-"] and world.went() == "claude"


def test_short_calls_keep_the_default(world):
    _set(world.conn, "both", "claude")
    assert driver.short_route(API_MODEL, "-", world.conn) == ("claude", API_MODEL, "-")
    with driver.choosing(model=API_MODEL):
        assert driver.short_route("haiku", "-", world.conn)[0] == "claude"


# ── 실리지 않은 구동기 ──

@pytest.mark.parametrize("default", ["claude", "api"])
def test_a_choice_whose_driver_is_missing_is_refused(conn, _no_claude, monkeypatch, default):  # noqa: F811
    """플러그인이 없는 관제소 — API 의 것일 수 있는 모델은 Claude 로 안 넘기고, Claude 모델은 뜬다."""
    _set(conn, "both", default)
    seen = []
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: seen.append(kw["model"]) or ("cl", 0, "backgrounded · c1a0de01 · cl"))
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)
    iid = _issue(conn, CLAUDE_MODEL)
    conn.execute("UPDATE issue SET launch_model=? WHERE id=?", (API_MODEL, iid))      # 플러그인이 있을 때 고른 값
    conn.commit()
    assert issues.manual_launch_opts(conn, iid)["model"] == API_MODEL
    assert "실리지 않아" in driver.refusal(conn, iid) and driver.launches_claude(conn, iid) is False
    assert dispatch.run_claude("안녕", "s", cwd="/tmp", model=API_MODEL)[1] == 2
    assert issues._auto_launch(conn, iid, None, by="own").startswith("launch-blocked") and seen == []
    assert dispatch.run_claude("안녕", "s", cwd="/tmp", model=CLAUDE_MODEL)[1] == 0 and seen == [CLAUDE_MODEL]
    rc = dispatch.run_claude("안녕", "s", cwd="/tmp")[1]
    assert rc == (0 if default == "claude" else 2)


def test_queue_passes_over_a_missing_driver(conn, _no_claude, idle, monkeypatch):  # noqa: F811
    """구동기가 없는 이슈가 앞에 서도 Claude 이슈는 뜨고, 막힌 것은 표식 없이 줄에 남는다."""
    _set(conn, "both", launch__queue_cap="1")
    told = []
    monkeypatch.setattr(issues, "driver_alert", lambda why, what: told.append(what))
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: ("cl", 0, "backgrounded · c1a0de01 · cl"))
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: [])
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)
    lost, good = _queued(conn, CLAUDE_MODEL), _queued(conn, CLAUDE_MODEL)
    conn.execute("UPDATE issue SET launch_model=? WHERE id=?", (API_MODEL, lost))
    conn.commit()
    n, said = batch.fill_launch_queue()
    assert n == 1 and tracker.get(conn, good)["state"] == "doing", said
    assert tracker.get(conn, lost)["state"] == "open" and tracker.NO_LAUNCH_TAG not in tracker.get(conn, lost)["tags"] and len(told) == 1


def test_unanswered_model_list_refuses_only_the_unknown_name(world, monkeypatch):
    _set(world.conn, "both")

    def boom(self):
        raise OSError("디스크")
    monkeypatch.setattr(type(world.api), "models", boom)
    assert "모델 목록을 못 물었다" in driver.refusal(world.conn, model=API_MODEL)
    assert driver.refusal(world.conn, model=CLAUDE_MODEL) == driver.refusal(world.conn, model="-") == ""


# ── 발사 앞의 물음은 띄울 모델로 한다 ──

def _form(**kw):
    return {k: [v] for k, v in {"token": "t", "skip_perms": "1", "pf_force": "1", **kw}.items()}


@pytest.fixture
def asked(monkeypatch):
    """구동기를 물을 때마다 본 모델."""
    seen, real = [], driver._choose

    def choose(conn, model=None, iid=None):
        seen.append(driver._asked_model(conn, model, iid))
        return real(conn, model, iid)
    monkeypatch.setattr(driver, "_choose", choose)
    return seen


OTHER_WAY = [(CLAUDE_MODEL, API_MODEL), (API_MODEL, CLAUDE_MODEL)]


@pytest.mark.parametrize("quick", ["", "1"])
@pytest.mark.parametrize("preset, picked", OTHER_WAY)
def test_a_refused_form_stops_nothing(world, monkeypatch, asked, preset, picked, quick):
    """조정 하위 이슈는 Claude 로만 뜬다 — 폼에서 API 모델을 고르면 쉬는 세션을 멈추기 전에 거절하고, 이슈에 API 모델이 있어도 폼에서 Claude 를
    고르면 뜬다."""
    conn, live, stopped = world.conn, [True], []
    _set(conn, "both")
    parent, iid = _issue(conn, "", tracker.COORD_TAG), _issue(conn, preset)
    conn.execute("UPDATE issue SET parent_id=? WHERE id=?", (parent, iid))
    conn.commit()
    busy = sessguard.Verdict(False, "산 세션", live=({"bg": "aaaa0001", "sid": "", "busy": False, "pc": ""},))
    monkeypatch.setattr(sessguard, "check_start", lambda *a, **k: busy if live[0] else sessguard.Verdict(True))
    monkeypatch.setattr(sessguard, "stop_confirm", lambda bg, **k: (stopped.append(bg), live.__setitem__(0, False), (True, ""))[-1])
    code, _body, loc = issues.handle_session_launch(iid, _form(model=picked, stop_first="1", quick=quick))
    assert set(asked) == {picked}
    if picked == CLAUDE_MODEL:
        assert (code, stopped, world.went()) == (200, ["aaaa0001"], "claude") and loc
    else:
        assert (stopped, world.went()) == ([], "") and code >= 400


@pytest.mark.parametrize("model", MODELS)
@pytest.mark.parametrize("default", ["claude", "api"])
def test_a_launch_without_a_model_goes_by_the_issue(world, asked, default, model):
    """`bin/issue-launch N` 과 새 이슈의 띄우기 — 저절로 뜨는 길과 같은 모델이다."""
    conn, want = world.conn, _want("both", default, model)
    _set(conn, "both", default)
    a, b = _issue(conn, model), _issue(conn, model)
    assert driver.pick(conn, iid=a) == want
    assert issues.handle_session_launch(a, _form())[2] and world.went() == want
    assert issues.launch_new(conn, b).launched and world.went() == want
    assert {driver._home(m) or default for m in asked} == {want}


def test_a_launch_without_a_model_keeps_the_settings_with_one_driver(world):
    """하나만 켠 관제소의 `issue-launch` 는 판에 정한 값을 안 본다(`docs/sessions.md`)."""
    conn = world.conn
    _set(conn, "claude", launch__model="opus")
    assert issues.handle_session_launch(_issue(conn, CLAUDE_MODEL), _form())[2] and world.claude[-1]["model"] == "opus"
    assert issues.launch_new(conn, _issue(conn, CLAUDE_MODEL)).launched and world.claude[-1]["model"] == "opus"


@pytest.mark.parametrize("default, picked", [("claude", API_MODEL), ("api", CLAUDE_MODEL)])
def test_inbox_asks_folder_trust_by_the_form(world, monkeypatch, default, picked):
    conn = world.conn
    _set(conn, "both", default)
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    iid = tracker.create(conn, "조각", kind="idea", tags=f"repo:{repos.NO_REPO}")
    code, body, loc = inbox.handle_launch(iid, _form(model=picked))
    if picked == API_MODEL:
        assert loc and world.went() == "api" and tracker.get(conn, iid)["kind"] != "idea"
    else:
        assert (code, loc, world.went(), tracker.get(conn, iid)["kind"]) == (409, "", "", "idea") and "띄우지 않았다" in body


def _jobs(monkeypatch, *models):
    monkeypatch.setitem(batch.CATALOG, "t-job", {"title": "t", "action": "session", "payload": "글"})
    monkeypatch.setattr(batch, "due_scheds", lambda *a, **k: [1])
    return [{"id": n, "key": f"t{n}", "catalog_key": "t-job", "model": m, "effort": ""} for n, m in enumerate(models, 1)]


@pytest.mark.parametrize("default", ["claude", "api"])
def test_batch_holds_exactly_the_jobs_that_would_be_refused(world, monkeypatch, default):
    """신뢰 없는 폴더의 잡은 Claude 로 가는 것만 두고 기다린다 — 띄우면 거절이 10분마다 실패로 울린다."""
    conn = world.conn
    _set(conn, "both", default)
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: False)
    monkeypatch.setattr(repos, "launch_cwd", helpers._REAL_LAUNCH_CWD)
    jobs = _jobs(monkeypatch, *MODELS)
    held, why, refused = batch._held_session_jobs(conn, jobs, "2026-12-29T10:00:00")
    assert held == {j["id"] for j in jobs if _want("both", default, j["model"]) == "claude"}
    assert len(why) == len(refused) == 1 and "신뢰" in why[0][1]
    assert {j["id"] for j in jobs if not batch._launch(j, {}, prefix="머리")[0]} == held
    _set(conn, "api")
    assert batch._held_session_jobs(conn, jobs, "2026-12-29T10:00:00") == (set(), [], ())


def test_batch_holds_a_job_whose_driver_is_missing(conn, _no_claude, monkeypatch):  # noqa: F811
    _set(conn, "both")
    monkeypatch.setattr(repos, "trusted", lambda path, claude_json=None: True)
    held, why, _refused = batch._held_session_jobs(conn, _jobs(monkeypatch, *MODELS), "2026-12-29T10:00:00")
    assert held == {3} and "실리지 않아" in why[0][1]


# ── 대화 ──

def _chat(conn, **kw):
    return plainchat.new(conn, "안녕", [], repo=repos.NO_REPO, nonce=f"n{time.time_ns()}", **kw)["id"]


@pytest.mark.parametrize("first, then", [("claude", "api"), ("api", "claude")])
def test_a_paused_chat_waits_by_the_session_it_wakes(world, first, then):
    """멈춘 대화에 보내면 앞 세션이 깨어난다 — 그 뒤에 바꾼 기본 구동기나 대화 모델은 새로 시작하는 대화의 것이다."""
    conn = world.conn
    _set(conn, "both", first)
    iid = _chat(conn)
    assert world.went() == first
    _full()
    _set(conn, "both", then, chat__model={"claude": CLAUDE_MODEL, "api": API_MODEL}[then])
    assert bool(plainchat.room_wait(conn, iid, False, time.time())) is (first == "claude")
    assert plainchat.room(conn, of=iid, wakes=True)["ok"] is (first == "api")
    assert plainchat.room(conn, of=iid)["ok"] is plainchat.room(conn)["ok"] is (then == "api")


@pytest.mark.parametrize("chat, last", OTHER_WAY)
def test_a_chat_starts_by_itself_with_the_model_it_was_asked_about(world, monkeypatch, asked, chat, last):
    """앞 회차가 없으면 「대화 모델」이고, 있으면 그 회차의 모델이다."""
    conn = world.conn
    _set(conn, "both", chat__model=chat)
    iid = _chat(conn, model=last)
    assert world.went() == _want("both", "claude", last)
    tracker.set_launch_preset(conn, iid, model="")
    monkeypatch.setattr(sessguard, "clear_for_launch", lambda *a, **k: (True, ""))      # 가짜 구동기의 앞 세션이 아직 떠 있다
    for want in (last, chat):
        asked.clear()
        conn.execute("UPDATE work SET updated='2026-12-24T09:00:00'")      # 방금 띄운 것이면 산 목록에 보일 때까지 기다린다(이슈 #20910)
        conn.commit()
        opts, kind = batch._decision_resume_opts(conn, iid)[0], issues.wake_kind(conn, iid)
        assert issues.next_model(conn, iid, kind) == want
        assert issues._auto_launch(conn, iid, opts or None, by="date", kind=kind).startswith("launched")
        assert set(asked) == {want} and world.went() == _want("both", "claude", want)
        conn.execute("DELETE FROM issue_session WHERE issue_id=?", (iid,))
        conn.commit()


def test_a_chat_that_starts_over_is_asked_about_the_new_session(world, monkeypatch):
    """기다리게 했거나 못 띄운 대화는 앞 회차가 있어도 새 세션으로 시작한다."""
    conn = world.conn
    _set(conn, "both", chat__model=API_MODEL)
    iid = _chat(conn, model=CLAUDE_MODEL)
    tracker.set_launch_preset(conn, iid, model="")
    _full()
    plainchat._set(conn, iid, hold_at="2026-12-29T10:00:00", turn="")
    monkeypatch.setattr(plainchat, "start", lambda conn, iid, held=False: {"ok": True})
    assert plainchat.start_held(conn) == 1
    seen = []
    monkeypatch.setattr(driver, "refusal", lambda conn=None, iid=None, model=None: seen.append(model()) or "까닭")
    plainchat._set(conn, iid, hold_at="", fail_kind="glitch")
    with pytest.raises(plainchat.Refused, match="까닭"):
        plainchat.place(conn, iid, repos.NO_REPO)
    assert seen == [API_MODEL]


# ── 맡겨 둔 회차, 조정 하위 이슈, 빈 목록 ──

@pytest.mark.parametrize("preset, parked", OTHER_WAY)
def test_a_round_parked_for_a_pc_is_asked_by_its_own_model(world, monkeypatch, preset, parked):
    conn, seen = world.conn, []
    _set(conn, "both")
    iid = _issue(conn, preset)
    held = farwait.Held(**{**{f: None for f in farwait.Held._fields}, "round": {"use_preset": False, "last": {"model": parked}}})
    monkeypatch.setattr(farwait, "read", lambda *a, **k: held)
    monkeypatch.setattr(farwait, "take", lambda *a, **k: None)
    monkeypatch.setattr(batch, "_pc_still", lambda *a, **k: ("", ""))
    monkeypatch.setattr(driver, "refusal", lambda conn=None, iid=None, model=None: seen.append(model()) or "")
    batch.resume_on_pc(conn, [tracker.get(conn, iid)])
    assert seen == [parked]


@pytest.mark.parametrize("preset, ledger", OTHER_WAY)
def test_a_coordinated_launch_is_guarded_by_the_ledger_model(world, monkeypatch, preset, ledger):
    conn, seen = world.conn, []
    _set(conn, "both")
    iid = _issue(conn, preset)
    monkeypatch.setattr(coord, "launch_gate", lambda conn, frag: (True, "", ledger, "low"))
    monkeypatch.setattr(sessguard, "check_start", lambda conn, iid, **k: seen.append(driver.pick(conn, iid=iid)) or sessguard.Verdict(False, "산 세션"))
    assert issues.handle_coord_launch_api(iid, "")[0] == 409
    assert seen == [_want("both", "claude", ledger)]


def test_a_driver_with_no_model_at_all_refuses(world, monkeypatch):
    monkeypatch.setattr(type(world.api), "models", lambda self: driver.Models((), ("low",), ""))
    _set(world.conn, "both", "api")
    with pytest.raises(driver.Refused, match="모델이 없다"):
        driver.fit("api", None, None)
    assert "모델이 없다" in driver.refusal(world.conn, model="-") and driver.refusal(world.conn, model=CLAUDE_MODEL) == ""
    assert dispatch.run_claude("안녕", "s", cwd="/tmp")[1] != 0 and world.went() == ""


def test_a_refused_press_says_the_reason_and_not_the_shell(world, monkeypatch):
    """구동기가 거절한 띄우기(쉬는 서버, 하루 금액)는 ssh 탓이 아니다."""
    monkeypatch.setattr(type(world.api), "models", lambda self: driver.Models((API_MODEL,), ("low",), API_MODEL, refused={API_MODEL: "21:14까지 쉰다"}))
    _set(world.conn, "both")
    iid = _issue(world.conn, API_MODEL)
    res = issues.launch_new(world.conn, iid)
    assert not res.launched and world.went() == ""
    got = issues._launch_core(world.conn, iid, tracker.get(world.conn, iid), issues.manual_launch_opts(world.conn, iid), "글")
    assert "21:14까지 쉰다" in got.html and "ssh" not in got.html and "세션은 뜨지 않았다" in got.html


@pytest.mark.parametrize("on, model, told", [("both", "opus", True), ("both", API_MODEL, False), ("claude", "opus", False)])
def test_launch_prompt_tells_claude_sessions_about_side_run(world, on, model, told):
    """「API 모델 일꾼」 절(`siderun.guide`) — 사람이 띄우는 길과 저절로 뜨는 길이 같다. API 세션은 상자 안이라 안 싣는다."""
    conn = world.conn
    _set(conn, on, launch__mode="do", launch__auto_mode="do")
    sent = []
    for by_hand in (True, False):
        iid = _issue(conn, model)
        if by_hand:
            assert issues._launch_core(conn, iid, tracker.get(conn, iid), issues.manual_launch_opts(conn, iid), "글").kind == "ok"
        else:
            assert issues._auto_launch(conn, iid, None, by="own").startswith("launched")
        went = world.went()
        assert went == ("api" if model == API_MODEL else "claude")
        sent.append(world.claude[-1]["prompt"] if went == "claude" else open(world.api.rows(world.api.live()[-1]["sid"]), encoding="utf-8").read())
    assert [("side-run" in x) for x in sent] == [told, told]
