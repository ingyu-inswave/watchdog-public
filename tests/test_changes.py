"""화면 신선도 감시기(이슈 #20004 설계 2.3) — 다른 연결의 쓰기를 낱말·이슈 번호·seq 로 바꾸는지."""
import threading

import pytest

import changes
import tracker


@pytest.fixture
def db(tmp_path):
    p = str(tmp_path / "t.db")
    c = tracker.connect(p)
    yield p, c
    c.close()


def _armed(p):
    w = changes.Watcher(p, boot="b0")
    assert w.poll() is False            # 첫 회차는 바탕만 잡는다
    assert w.stamp() == ("b0", 0)
    return w


def test_issue_write_from_other_connection_bumps_seq_with_issue_id(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    tracker.update(c, iid, state="doing")
    assert w.poll() is True
    assert w.stamp() == ("b0", 1)
    assert w.since(0, "b0") == {"boot": "b0", "seq": 1, "kinds": ["issues"], "iids": [iid]}
    assert w.poll() is False            # 쓰기가 없으면 그대로


def test_log_only_write_makes_no_word(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    tracker.add_log(c, iid, "세션 로그 한 줄")
    assert w.poll() is False and w.stamp()[1] == 0


def test_decision_open_answer_defer_reopen_each_bump_decisions(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    did = tracker.add_decision(c, iid, title="고를 것", body="b", options=["A", "B"])
    assert w.poll() is True
    assert w.since(0, "b0")["kinds"] == ["decisions"] and w.since(0, "b0")["iids"] == [iid]
    tracker.defer_decision(c, did, True)            # deferred_at 만 바뀐다
    assert w.poll() is True and w.since(1, "b0")["kinds"] == ["decisions"]
    tracker.answer_decision(c, did, answer="A", answer_opt=1, by="user")
    assert w.poll() is True and w.since(2, "b0")["iids"] == [iid]
    tracker.reopen_decision(c, did)
    assert w.poll() is True and w.stamp()[1] == 4


def test_since_resets_on_other_boot_or_lost_ring(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = changes.Watcher(p, boot="b0", keep=2)
    w.poll()
    for st in ("doing", "open", "doing"):
        tracker.update(c, iid, state=st)
        w.poll()
    assert w.stamp()[1] == 3
    assert w.since(3, "b0")["kinds"] == []
    assert w.since(2, "b0")["kinds"] == ["issues"]
    assert w.since(0, "b0")["kinds"] == [changes.ALL]       # 고리 밖
    assert w.since(3, "old")["kinds"] == [changes.ALL]      # 기동이 바뀌었다
    assert w.since(9, "b0")["kinds"] == [changes.ALL]       # 앞서간 번호


def test_fail_after_baseline_bumps_all_once(db):
    p, _c = db
    w = _armed(p)
    w.fail()
    assert w.since(0, "b0")["kinds"] == [changes.ALL]
    assert w.poll() is False                    # 다시 연 첫 회차는 바탕
    assert w.stamp()[1] == 1


def test_stamp_sync_catches_a_commit_the_thread_has_not_seen(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    tracker.update(c, iid, state="doing")
    assert w.stamp() == ("b0", 0)
    assert w.stamp(sync=True) == ("b0", 1)


def test_reply_three_ways(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    slots = threading.BoundedSemaphore(1)
    q = {"since": ["0"], "boot": ["b0"]}
    assert changes.reply(q, w, slots) == (200, {"boot": "b0", "seq": 0, "kinds": [], "iids": [], "wait": 1})
    assert changes.reply(dict(q, wait=["1"]), w, slots, budget=0.05) == (304, None)
    slots.acquire()
    code, obj = changes.reply(dict(q, wait=["1"]), w, slots, budget=5)
    assert code == 200 and obj["wait"] == 0          # 자리 없음 — 곧바로, 5초 묻기로 내린다
    slots.release()
    tracker.update(c, iid, state="doing")
    t = threading.Timer(0.1, w.poll)
    t.start()
    code, obj = changes.reply(dict(q, wait=["1"]), w, slots, budget=5)
    t.join()
    assert code == 200 and obj["kinds"] == ["issues"] and obj["iids"] == [iid] and obj["wait"] == 1


def test_module_stamp_without_thread_is_boot_zero(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    assert changes.stamp() == (changes.BOOT, 0)


def test_start_thread_is_a_named_daemon(monkeypatch, tmp_path):
    ran = threading.Event()
    monkeypatch.setattr(changes, "_W", None)
    monkeypatch.setattr(changes, "_loop", lambda w, **_kw: ran.set())
    th = changes.start_thread(str(tmp_path / "t.db"))
    th.join(5)
    assert th.name == "fresh-watcher" and th.daemon and ran.is_set()


def test_console_main_starts_the_fresh_watcher(monkeypatch, _no_console_threads):
    from test_indexer import _run_main
    _run_main(monkeypatch)
    assert "fresh-watcher" in _no_console_threads


def test_fresh_route_is_json_no_store():
    import json
    from helpers import LiveConsole
    from test_transfer import _raw
    with LiveConsole() as c:
        s, h, b = _raw(c, f"/fresh?since=0&boot={changes.BOOT}")
        assert s == 200 and h.get("Cache-Control") == "no-store"
        assert h["Content-Type"].startswith("application/json")
        assert json.loads(b) == {"boot": changes.BOOT, "seq": 0, "kinds": [], "iids": [], "wait": 1}
        _s, _h, b = _raw(c, "/fresh?since=0&boot=other")
        assert json.loads(b)["kinds"] == [changes.ALL]


def test_fail_takes_the_poll_lock(db):
    p, _c = db
    w = _armed(p)
    w._lock.acquire()
    t = threading.Thread(target=w.fail)
    t.start()
    t.join(0.2)
    assert t.is_alive() and w._conn is not None      # 요청 스레드가 쓰는 연결을 닫지 않고 기다린다
    w._lock.release()
    t.join(5)
    assert w._conn is None and w.since(0, "b0")["kinds"] == [changes.ALL]


def test_console_get_takes_the_stamp_before_routing(monkeypatch):
    """`do_GET` 들머리에서 한 번만 잰다 — 라우트가 경로를 심기 전(그리기 전)이다(최종 리뷰 I1)."""
    import ui
    from helpers import LiveConsole
    calls = []

    class W:
        def stamp(self, sync=False):
            calls.append(ui.request_path())
            return "abcd1234", len(calls)
    monkeypatch.setattr(changes, "_W", W())
    with LiveConsole() as c:
        _s, body = c.get("/infra")
    assert calls == [None]
    assert 'data-fresh-seq="1" data-fresh-boot="abcd1234"' in body
