"""구동기가 새 발사를 거절하는 동안(플러그인이 꺼졌거나 못 실렸다) 발사 길마다 무엇이 남나(이슈 #20632 작업 7 수리 3회차).

거절은 `issues._auto_launch` 가 쉬는 세션을 멈추기 앞에서 묻는다. `launch-blocked` 를 되풀이해 보는 길은 표식을 지킨다.
승인 대기열, 자리 대기, 머지 수리는 띄우기 전에 묻고 제 자리에서 기다린다. 한 번 막히면 사람에게 넘기는 길(날짜 예약, 기다리던
대화)은 그 설계 그대로 넘긴다."""
import datetime
import re

import pytest

import acctroom
import batch
import dispatch
import driver
import forcerelay
import helpers
import issues
import merge_queue
import merge_worker
import notify
import plainchat
import preflight
import repos
import sessguard
import test_forcerelay as relay
import tracker
from helpers import write_session

SID = "aaaaaaaa-1111-4222-8333-944455556666"
API = "구동기 「API」"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _real_launch(monkeypatch):
    """발사는 진짜 `run_claude` 이고 Claude 몸통에 닿으면 진다."""
    monkeypatch.setattr(dispatch, "run_claude", helpers._REAL_RUN_CLAUDE)
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: pytest.fail("Claude 로 띄웠다"))
    monkeypatch.setattr(dispatch, "agents", lambda: [])
    monkeypatch.setattr(driver, "_SAID", set())


@pytest.fixture
def alive(monkeypatch):
    """산 pid 표. 비워 두면 쉬는 세션이 사라진 것이다."""
    table = {}
    monkeypatch.setattr(sessguard, "proc_start", table.get)
    return table


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "_dispatch", lambda note: out.append(note) or True)
    return out


@pytest.fixture(params=["broken", "off"])
def refused(request, conn, monkeypatch, tmp_path):
    """설정은 API 인데 그 구동기를 못 쓴다."""
    if request.param == "broken":
        helpers.broken_driver(monkeypatch, tmp_path)
    _on(conn, "api")


def _on(conn, name):
    import defaults
    defaults.put(conn, "driver.on", name)


@pytest.fixture
def repair(monkeypatch, tmp_path):
    """부르면 구동기가 돌아온다."""
    got = []

    def go():
        got.append(helpers.fake_driver(monkeypatch, tmp_path))
        monkeypatch.setattr(driver, "_ready", True)
        monkeypatch.setattr(driver, "_failed", None)
        return got[0]
    yield go
    for d in got:
        for r in d.live():
            d.stop(r["bg"])


def _resting(conn, alive, title="쉬는 회차"):
    """관제소가 띄운 세션이 쉬고 있는 이슈."""
    iid = tracker.create(conn, title, size="M")
    tracker.update(conn, iid, state="doing")
    tracker.add_session(conn, iid, "lbl", SID, "aaaaaaaa")
    write_session(sessguard.root(), SID, pid=11, status="idle")
    alive[11] = "100"
    return iid


def _stops(monkeypatch, alive):
    out = []

    def stop(bg, *a, **k):
        out.append(bg)
        alive.pop(11, None)
        return True, "stopped"
    monkeypatch.setattr(dispatch, "stop_session", stop)
    return out


def _logs(conn, iid, head=""):
    return [r["text"] for r in tracker.logs(conn, iid) if r["text"].startswith(head)]


def _tags(conn, iid):
    return tracker.get(conn, iid)["tags"].split(",")


def test_refusal_is_asked_before_the_resting_session_is_stopped(refused, conn, alive, sent, repair, monkeypatch):
    stopped = _stops(monkeypatch, alive)
    iid = _resting(conn, alive)
    other = tracker.create(conn, "다른 이슈", size="M")
    for _tick in range(2):
        line = issues._auto_launch(conn, iid, {})
        assert line.startswith("launch-blocked: ") and API in line, line
        assert issues._auto_launch(conn, other, {}).startswith("launch-blocked: ")
    assert stopped == []
    assert len(_logs(conn, iid, issues.DRIVER_REFUSED_HEAD)) == len(_logs(conn, other, issues.DRIVER_REFUSED_HEAD)) == 1
    note, = sent                    # 관제소 전체에 하루 한 번
    assert note["kind"] == "launch_blocked" and note["lane"] == "alert" and API in note["body"]
    repair()
    assert issues._auto_launch(conn, iid, {}).startswith("launched") and stopped == ["aaaaaaaa"]


def test_unanswered_model_list_is_a_refusal_too(conn, alive, sent, repair, monkeypatch):
    d = repair()
    _on(conn, "api")

    def boom(self):
        raise OSError("서버가 답이 없다")
    monkeypatch.setattr(type(d), "models", boom)
    stopped = _stops(monkeypatch, alive)
    line = issues._auto_launch(conn, _resting(conn, alive), {})
    assert line.startswith("launch-blocked: ") and "모델 목록을 못 물었다" in line and stopped == [], line


def test_broken_plugin_is_not_asked_when_the_console_uses_claude(conn, alive, sent, monkeypatch, tmp_path):
    helpers.broken_driver(monkeypatch, tmp_path)
    _on(conn, "claude")
    stopped = _stops(monkeypatch, alive)
    monkeypatch.setattr(dispatch, "_launch_now", lambda **kw: ("x", 0, "backgrounded · c1a0de01 · x"))
    iid = _resting(conn, alive)
    assert issues._auto_launch(conn, iid, {}).startswith("launched") and stopped == ["aaaaaaaa"]
    assert not sent and not _logs(conn, iid, issues.DRIVER_REFUSED_HEAD)


# ── 다시 보는 길 — 표식을 지킨다 ──────────────

def test_push_wake_keeps_its_tag(refused, conn, alive, sent, repair, monkeypatch):
    monkeypatch.setattr(batch.repos, "repo_key_for", lambda c, iid: "edge")
    monkeypatch.setattr(batch, "_push_carries_merge", lambda *a: True)
    stopped = _stops(monkeypatch, alive)
    iid = _resting(conn, alive)
    tracker.add_issue_tag(conn, iid, batch.WAIT_PUSH_TAG)
    batch.resume_on_push(repo="edge", tip="0" * 40)                   # 기준선
    n, summary = batch.resume_on_push(repo="edge", tip="1" * 40)
    assert n == 0 and API in summary, summary
    assert batch.WAIT_PUSH_TAG in _tags(conn, iid) and stopped == []
    repair()
    assert batch.resume_on_push(repo="edge", tip="2" * 40)[0] == 1
    assert batch.WAIT_PUSH_TAG not in _tags(conn, iid)


def test_merge_wake_keeps_its_tag(refused, conn, sent, repair):
    done = tracker.create(conn, "앞 판", size="M")
    iid = tracker.create(conn, "뒤 판", size="M", parent_id=done)
    tracker.add_issue_tag(conn, iid, batch.WAIT_MERGE_TAG)
    n, summary = batch.resume_on_merge(done, "a" * 40, conn=conn)
    assert n == 0 and API in summary, summary
    assert batch.WAIT_MERGE_TAG in _tags(conn, iid)
    repair()
    assert batch.resume_on_merge(done, "b" * 40, conn=conn)[0] == 1
    assert batch.WAIT_MERGE_TAG not in _tags(conn, iid)


# ── 띄우기 전에 묻는 길 — 제 자리에서 기다린다 ──────────────

def _refusal_notes(sent):
    return [n for n in sent if n["kind"] == "launch_blocked"]


def test_approval_queue_keeps_its_place(refused, conn, sent, repair, monkeypatch):
    tracker.set_src("web", "판정 칸")
    iid = tracker.create(conn, "승인된 이슈", size="S", owner="claude")
    tracker.clear_src()
    acctroom.publish([{"name": "a1", "weekly_pct": 4, "resets_at": None, "active": True}])
    monkeypatch.setattr(issues, "_live_claude_active_count", lambda *a, **k: 0)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    before = dict(tracker.get(conn, iid))
    for _tick in range(2):
        assert batch.fill_launch_queue() == (0, "")
    row = tracker.get(conn, iid)
    assert tracker.NO_LAUNCH_TAG not in row["tags"].split(",") and dict(row) == before
    note, = sent
    assert note["kind"] == "launch_blocked" and API in note["body"]
    repair()
    assert batch.fill_launch_queue()[0] == 1


def test_empty_approval_queue_says_nothing(refused, conn, sent):
    assert batch.fill_launch_queue() == (0, "") and not sent


def test_slot_wait_keeps_its_tag(refused, conn, sent, repair, monkeypatch):
    iid = tracker.create(conn, "자리를 기다리는 이슈", size="S")
    for tag in (tracker.WAIT_SLOT_TAG, issues.SPAWN_TAG):
        tracker.add_issue_tag(conn, iid, tag)
    monkeypatch.setattr(issues, "_launch_agents", lambda: {})
    monkeypatch.setattr(issues, "_spawn_live_count", lambda *a, **k: 0)
    for _tick in range(2):
        assert batch.resume_on_slot() == (0, "")
    assert tracker.WAIT_SLOT_TAG in _tags(conn, iid) and not _logs(conn, iid, "[판 밖 발사 실패]")
    note, = sent
    assert note["kind"] == "launch_blocked" and API in note["body"]
    repair()
    assert batch.resume_on_slot()[0] == 1
    assert tracker.WAIT_SLOT_TAG not in _tags(conn, iid)


@pytest.fixture
def merge_tree(monkeypatch, tmp_path):
    """수리 발사 둘레 — 워크트리는 있다."""
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": str(tmp_path)})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(merge_worker, "repair_prompt", lambda *a: "고쳐라")


def _failed_merge(conn, iid):
    rid = tracker.merge_req_create(conn, iid, "b", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "failed", "충돌: 선병합 실패")
    return tracker.merge_req(conn, rid)


def test_merge_repair_waits_without_stopping_the_session(refused, conn, alive, sent, repair, merge_tree, monkeypatch):
    stopped = _stops(monkeypatch, alive)
    iid = _resting(conn, alive)
    row = _failed_merge(conn, iid)
    merge_worker.launch_repair(row, "conflict", row["detail"])
    held, = _logs(conn, iid, "[머지 수리 보류]")
    assert API in held and merge_worker.HELD_DRIVER_TAIL in held and "산 세션" not in held
    for _tick in range(2):
        out = merge_worker.sweep_held_repairs(conn)
        assert out["relaunched"] == 0 and out["waiting"] == 1 and API in out["reasons"][0], out
    assert stopped == [] and len(_logs(conn, iid, "[머지 수리 보류]")) == 1 and not _logs(conn, iid, "[머지 수리 재개]")
    note, = _refusal_notes(sent)
    assert API in note["body"]
    repair()
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1
    assert stopped == ["aaaaaaaa"] and len(_logs(conn, iid, "[머지 수리 발사]")) == 1


def test_merge_repair_sweep_asks_before_stopping(conn, alive, sent, repair, merge_tree, monkeypatch, tmp_path):
    """산 세션에 막혀 보류된 뒤에 구동기가 깨졌다 — 스윕이 쉬는 세션을 멈추지 않는다."""
    _on(conn, "claude")
    stopped = _stops(monkeypatch, alive)
    iid = _resting(conn, alive)
    write_session(sessguard.root(), SID, pid=11, status="busy")
    row = _failed_merge(conn, iid)
    merge_worker.launch_repair(row, "conflict", row["detail"])
    write_session(sessguard.root(), SID, pid=11, status="idle")
    helpers.broken_driver(monkeypatch, tmp_path)
    _on(conn, "api")
    for _tick in range(2):
        assert merge_worker.sweep_held_repairs(conn)["waiting"] == 1
    assert stopped == [] and not _logs(conn, iid, "[머지 수리 재개]")
    assert len(_refusal_notes(sent)) == 1
    repair()
    assert merge_worker.sweep_held_repairs(conn)["relaunched"] == 1 and stopped == ["aaaaaaaa"]


def test_repair_button_does_not_point_at_a_session_when_the_driver_refused(refused, conn, sent, merge_tree,
                                                                           monkeypatch):
    monkeypatch.setattr(merge_queue, "branch_in_base", lambda r: False)
    row = _failed_merge(conn, tracker.create(conn, "판", size="M"))
    code, body, _loc = merge_queue.handle_repair(row["id"], {})
    text = re.sub(r"<[^>]+>", "", body)
    assert API in text and "구동기가 돌아오면 관제소가 띄운다" in text and "그 세션" not in text, text


def test_date_wake_is_marked_as_tried(refused, conn, alive, sent, monkeypatch):
    stopped = _stops(monkeypatch, alive)
    iid = tracker.create(conn, "날짜 예약", size="M")
    day = (datetime.date.fromisoformat(tracker.today_str()) - datetime.timedelta(days=1)).isoformat()
    conn.execute("UPDATE issue SET resv_at=? WHERE id=?", (day, iid))
    conn.commit()
    _ok, summary = batch.wake_waiting_pans(conn=conn)
    assert "막힘" in summary, summary
    row = tracker.get(conn, iid)
    assert row["resv_at"] == day and row["resv_woke"] and stopped == []
    assert any(API in t for t in _logs(conn, iid, batch.ROW_WAKE_TAG))


def test_held_chat_keeps_its_text_and_can_be_started_again(refused, conn, sent, repair):
    with pytest.MonkeyPatch.context() as m:
        m.setattr(plainchat, "room", lambda c, now=None, iid=0: {"ok": False})
        got = plainchat.new(conn, "디스크를 봐 줘", [], repo="home", nonce="nonce-0001", later=True)
    assert got.get("held"), got
    acctroom.publish([{"name": "a1", "weekly_pct": 4, "resets_at": None, "active": True}])
    assert plainchat.start_held(conn) == 0
    row = plainchat.get(conn, got["id"])
    assert row["fail_kind"] == "glitch" and API in row["fail_text"] and not row["hold_at"]
    repair()
    assert plainchat.start(conn, got["id"])["ok"]


# ── 사람이 누른 띄우기 ──────────────

@pytest.mark.parametrize("quick", [True, False])
def test_stop_and_launch_by_hand_asks_first(refused, conn, alive, repair, monkeypatch, quick):
    monkeypatch.setattr(preflight, "check_body", lambda b: ([], ""))
    stopped = _stops(monkeypatch, alive)
    iid = _resting(conn, alive)
    form = {"stop_first": ["1"], "pf_force": ["1"], **({"quick": ["1"]} if quick else {})}
    code, body, loc = issues.handle_session_launch(iid, form)
    assert stopped == [] and code == 502, body
    if quick:
        assert loc.endswith("#launch") and any(API in t for t in _logs(conn, iid, issues.LAUNCH_FAIL_HEAD))
    else:
        assert API in re.sub(r"<[^>]+>", "", body)
    repair()
    issues.handle_session_launch(iid, form)
    assert stopped == ["aaaaaaaa"] and len(tracker.sessions_for(conn, iid)) == 2


def test_moving_a_chat_asks_before_stopping_its_old_session(refused, conn, monkeypatch):
    got = plainchat.new(conn, "디스크를 봐 줘", [], repo="home", nonce="nonce-0002")
    assert not got["ok"]
    plainchat._set(conn, got["id"], fail_bg="0ldbeef0")
    before = tracker.get(conn, got["id"])["tags"]
    monkeypatch.setattr(plainchat, "_usable", lambda c, key, *a: True)
    monkeypatch.setattr(plainchat, "_stop_old", lambda *a: pytest.fail("옛 세션을 끄러 갔다"))
    with pytest.raises(plainchat.Refused, match="API"):
        plainchat.place(conn, got["id"], "edge")
    assert tracker.get(conn, got["id"])["tags"] == before and plainchat.get(conn, got["id"])["fail_bg"] == "0ldbeef0"


def _nothing_stopped(env):
    assert env.stops == [] and env.kills == [] and env.launches == [] and [r["bg"] for r in env.rows] == ["aaaaaaaa"]


@pytest.mark.parametrize("status", ["idle", "busy"])
def test_relay_now_is_refused_before_the_session_is_stopped(refused, conn, status):
    env, spawned = relay.Env(), []
    iid = relay._issue(conn, env, status=status)
    code, body = relay._post(iid, env, text="이어서 해 줘", confirm=status, spawned=spawned)
    assert code == 409 and body["code"] == "driver" and API in body["error"], (code, body)
    assert spawned == [] and tracker.relay_row(conn, iid) is None and tracker.parked_chats(conn, iid) == []
    _nothing_stopped(env)


@pytest.mark.parametrize("status", ["idle", "busy"])
def test_relay_now_asks_again_before_stopping(conn, monkeypatch, tmp_path, status):
    """누를 때는 Claude 였고 끄기 전에 구동기가 깨졌다 — 끄지 않고 쓴 글을 돌려준다."""
    env, spawned = relay.Env(), []
    iid = relay._issue(conn, env, status=status)
    code, body = relay._post(iid, env, text="이어서 해 줘", confirm=status, spawned=spawned)
    assert code == 202, body
    helpers.broken_driver(monkeypatch, tmp_path)
    _on(conn, "api")
    assert relay._run(spawned[0], env, conn) == "failed"
    d = tracker.relay_row(conn, iid)["d"]
    assert d["fail"] == "stop" and API in d["why"] and d["keep"]["text"] == "이어서 해 줘", d
    assert tracker.parked_chats(conn, iid) == []
    _nothing_stopped(env)


def test_limit_stopped_push_session_is_not_stopped(refused, conn, sent, monkeypatch):
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: pytest.fail("한도로 선 세션을 껐다"))
    res = batch.stop_limit_stopped("abcd1234", "push")
    assert res[0] is False and API in res[1] and "abcd1234" in res[1], res
    note, = _refusal_notes(sent)
    assert API in note["body"]


@pytest.mark.parametrize("session", ["gone", "idle"])
def test_repair_held_by_the_driver_says_so(refused, conn, alive, sent, merge_tree, monkeypatch, session):
    """구동기의 거절로 보류한 수리는 「막던 세션」 을 말하지 않는다."""
    monkeypatch.setattr(merge_queue, "branch_in_base_peek", lambda r: False)
    iid = _resting(conn, alive)
    if session == "gone":
        alive.clear()
    row = _failed_merge(conn, iid)
    merge_worker.launch_repair(row, "conflict", row["detail"])
    rep = merge_queue.repair_map(conn, tracker.merge_reqs(conn))[row["id"]]
    assert rep["key"] == "repair_held" and rep["busy"] == session and not rep.get("stuck"), rep
    text = merge_queue.repair_text(rep)
    assert text.startswith("수리 발사 보류 — ") and API in text and "세션" not in text, text
    assert merge_worker.HELD_DRIVER_TAIL not in text
    note = re.sub(r"<[^>]+>", "", merge_queue._repair_note(rep))
    assert "구동기가 돌아오면 관제소가 수리 세션을 띄운다" in note and "그 세션이 끝나면" not in note, note


def test_repair_held_reason_keeps_its_dashes(conn):
    """사유 안의 「 — 」 는 꼬리가 아니다."""
    why = "구동기 「API」 가 실리지 못했다 — x: 부서짐"
    line = f"[머지 수리 보류] b (큐 3 · 머지 충돌) — {why} — {merge_worker.HELD_DRIVER_TAIL}"
    assert merge_worker.held_driver_why(line) == why
    assert merge_worker.held_driver_why("[머지 수리 보류] b (큐 3 · 머지 충돌) — 산 세션이 있다 — 산 세션이 끝나면 tick 이 다시 띄운다") == ""


def test_api_only_console_without_the_plugin_does_not_ask_for_claude_trust(refused, conn, tmp_path):
    assert driver.launches_claude(conn) is False
    assert repos.untrusted(conn, str(tmp_path), str(tmp_path / "claude.json")) is False

