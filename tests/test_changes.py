"""화면 신선도 감시기(이슈 #20004 설계 2.3) — 다른 연결의 쓰기를 낱말·이슈 번호·seq 로 바꾸는지."""
import re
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

        def snap(self):                 # `begin` 은 번호와 DB 번호를 한 번에 잡는다(이슈 #20060 판 3)
            return self.stamp(sync=True), None
    monkeypatch.setattr(changes, "_W", W())
    with LiveConsole() as c:
        _s, body = c.get("/infra")
    assert calls == [None]
    assert 'data-fresh-seq="1" data-fresh-boot="abcd1234"' in body


# ── 미리 짓기 손잡이(이슈 #20060 판 3) — DB 번호 (연결 회차, data_version) 와 「DB 바뀜」 콜백 ──

def test_dv_key_moves_and_on_dv_fires_once_per_commit(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    k0 = w.dv_key()
    assert k0 is not None and k0[0] == 1
    hits = []
    w.on_dv.append(hits.append)
    tracker.update(c, iid, state="doing")
    assert w.poll() is True
    k1 = w.dv_key()
    assert k1 != k0 and k1[0] == 1 and hits == [k1]
    assert w.poll() is False and hits == [k1]          # 커밋이 없으면 부르지 않는다


def test_on_dv_fires_on_a_commit_with_no_word(db):
    """로그만 쓴 커밋은 낱말(`seq`)을 안 올리지만 DB 번호는 바뀐다 — 지어 둔 본문(로그가 실린 상세)은 낡았다."""
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    hits = []
    w.on_dv.append(hits.append)
    tracker.add_log(c, iid, "세션 로그 한 줄")
    assert w.poll() is False and w.stamp()[1] == 0
    assert hits == [w.dv_key()]


def test_fail_drops_dv_key_and_reconnect_bumps_generation(db):
    p, _c = db
    w = _armed(p)
    g0, _dv = w.dv_key()
    hits = []
    w.on_dv.append(hits.append)
    w.fail()
    assert w.dv_key() is None and hits == []           # 연결이 없으면 번호도 없다
    w.poll()
    g1, _dv = w.dv_key()
    assert g1 == g0 + 1 and hits == [(g1, _dv)]        # 다시 연 연결의 dv 는 옛 것과 겹칠 수 있다 — 회차가 가른다


def test_raising_callback_does_not_break_polling(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    hits = []

    def boom(_k):
        raise RuntimeError("콜백이 넘어졌다")
    w.on_dv[:] = [boom, hits.append]
    tracker.update(c, iid, state="doing")
    assert w.poll() is True and w.stamp()[1] == 1
    assert hits == [w.dv_key()]
    tracker.update(c, iid, state="open")
    assert w.poll() is True and len(hits) == 2


def test_module_dv_key_without_watcher_is_none(monkeypatch):
    monkeypatch.setattr(changes, "_W", None)
    assert changes.dv_key() is None
    changes.begin()
    try:
        assert changes.dv_key() is None
    finally:
        changes.end()


def test_module_dv_key_in_request_is_the_one_taken_at_begin(db, monkeypatch):
    """요청 안의 DB 번호는 `begin` 이 번호(`held`)를 잡은 그 회차의 것이다 — 그 뒤 커밋은 다음 짓기 몫."""
    p, c = db
    iid = tracker.create(c, "가", size="S")
    w = _armed(p)
    monkeypatch.setattr(changes, "_W", w)
    tracker.update(c, iid, state="doing")              # 들머리 sync 가 잡는다
    changes.begin()
    try:
        k = changes.dv_key()
        assert changes.stamp() == ("b0", 1) and k == w.dv_key()
        tracker.update(c, iid, state="open")
        w.poll()                                       # 감시기 스레드가 그 사이 커밋을 봤다
        assert w.dv_key() != k and changes.dv_key() == k
    finally:
        changes.end()
    assert changes.dv_key() == w.dv_key()              # 요청 밖은 감시기의 지금 값


def test_on_change_reaches_the_watcher_whichever_comes_first(monkeypatch, tmp_path):
    monkeypatch.setattr(changes, "_W", None)
    monkeypatch.setattr(changes, "_ON", [])
    monkeypatch.setattr(changes, "_loop", lambda w, **_kw: None)
    f, g = (lambda _k: None), (lambda _k: None)
    changes.on_change(f)                               # 감시기를 띄우기 전
    changes.start_thread(str(tmp_path / "t.db")).join(5)
    changes.on_change(g)                               # 띄운 뒤
    assert changes._W.on_dv == [f, g]


# ── 권한 요청(이슈 #20020) ──

def _perm_stamp(t):
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def test_permission_requests_push_when_they_open_die_and_close(db):
    """열림·맥박 끊김·닫힘은 낱말 `perms` 와 그 세션의 이슈 번호를 낸다. 맥박을 적는 커밋은 내지 않는다. 맥박 끊김은 커밋이 없어도
    회차가 시계로 알아본다."""
    p, c = db
    iid = tracker.create(c, "가", size="S")
    tracker.add_session(c, iid, "i1", claude_sid="sid-1", bg_id="b1")
    t = [1_800_000_000]
    w = changes.Watcher(p, boot="b0", clock=lambda: t[0])
    assert w.poll() is False

    def put(sql, *a):
        c.execute(sql, a)
        c.commit()
    put("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, state) VALUES('h',?,?,'sid-1','Bash','pending')",
        _perm_stamp(t[0]), _perm_stamp(t[0] + 3 * 86400))
    assert w.poll() is True and w.since(0, "b0")["kinds"] == ["perms"] and w.since(0, "b0")["iids"] == [iid]
    t[0] += 50
    put("UPDATE perm_ask SET seen_at=?", _perm_stamp(t[0]))
    assert w.poll() is False
    t[0] += changes.PERM_STALE_S
    assert w.poll() is False
    t[0] += 1
    assert w.poll() is True and w.poll() is False                   # 쓰기 없이 끊겼다, 한 번만
    put("UPDATE perm_ask SET seen_at=?", _perm_stamp(t[0]))
    assert w.poll() is True                                         # 맥박이 돌아왔다
    put("UPDATE perm_ask SET state='deny', answered_at=?", _perm_stamp(t[0]))
    assert w.poll() is True and w.stamp()[1] == 4
    assert w.since(3, "b0") == {"boot": "b0", "seq": 4, "kinds": ["perms"], "iids": [iid]}


def test_question_cards_are_not_permission_requests(db):
    p, c = db
    w = _armed(p)
    c.execute("INSERT INTO perm_ask(key_hash, created_at, expires_at, session_id, tool_name, state, can_answer)"
              " VALUES('h','2099-01-01T09:00:00','2099-01-01T09:30:00','s','AskUserQuestion','pending',1)")
    c.commit()
    assert w.poll() is False


def test_stale_threshold_is_the_one_permask_uses():
    import permask
    assert changes.PERM_STALE_S == permask.SEEN_STALE_SEC


# ── 재는 줄(이슈 #20060 설계 2.1) — `GET /fresh?move=` 를 걸러 `ops.log` 꼬리로 ──────────────

def test_move_mark_keeps_only_known_words_and_bounded_numbers():
    ok = "page:issue,how:open,bf:0,paint:120,ttfb:42"
    assert changes.move_mark(ok) == ok
    assert changes.move_mark("page:issue,how:back,bf:1,paint:16,ttfb:-") == "page:issue,how:back,bf:1,paint:16,ttfb:-"
    assert changes.move_mark("page:now,how:open,bf:0,paint:007,ttfb:0") == "page:now,how:open,bf:0,paint:7,ttfb:0"
    assert changes.move_mark("") == ""
    assert changes.move_mark("page:merge,how:auto,bf:0,paint:90,ttfb:30") == "page:merge,how:auto,bf:0,paint:90,ttfb:30"
    for how in ("slot", "slot-open", "slot-back", "slot-reload", "slot-auto", "slot-wake"):       # 한 창 여러 칸(이슈 #20088)
        assert changes.move_mark(f"page:issues,how:{how},bf:0,paint:9,ttfb:-") == f"page:issues,how:{how},bf:0,paint:9,ttfb:-"
    for bad in ("page:issues,how:slot-x,bf:0,paint:1,ttfb:1", "page:x,how:open,bf:0,paint:1,ttfb:1", "page:now,how:open,bf:2,paint:1,ttfb:1",
                "page:now,how:open,bf:0,paint:600001,ttfb:1", "page:now,how:open,bf:0,paint:１２,ttfb:1",
                "page:now,how:open,bf:0,paint:1,ttfb:1,x:1", "how:open,page:now,bf:0,paint:1,ttfb:1",
                "page:now,how:open,bf:0,paint:1 ua=headless,ttfb:1", "page:now,how:open,bf:0,paint:1,ttfb:1" + "0" * 200):
        assert changes.move_mark(bad) == "bad", bad


def test_move_mark_keeps_stage_hows():
    """폰 단계 껍데기(이슈 #20200 판 2 작업 8)의 재는 줄 셋 — 칸은 같다(page·how·bf:0·paint·ttfb)."""
    for how in ("stage-open", "stage-back", "stage-tab"):
        line = f"page:issue,how:{how},bf:0,paint:42,ttfb:-"
        assert changes.move_mark(line) == line
    assert changes.move_mark("page:issue,how:stage-open,bf:0,paint:310,ttfb:88") == "page:issue,how:stage-open,bf:0,paint:310,ttfb:88"
    for bad in ("page:issue,how:stage-up,bf:0,paint:42,ttfb:-", "page:issue,how:stage,bf:0,paint:42,ttfb:-"):
        assert changes.move_mark(bad) == "bad", bad


def test_move_stage_live_tail():
    """폰 단계 껍데기 재는 줄의 꼬리 `live`(이슈 #20200 판 3 작업 6) — `stage-*` 줄에서만, 0..99, 없어도 받는다. `stage-lost` 는 앱 버려짐."""
    for how in ("stage-open", "stage-back", "stage-tab"):
        assert changes.move_mark(f"page:issue,how:{how},bf:0,paint:42,ttfb:-,live:5") == f"page:issue,how:{how},bf:0,paint:42,ttfb:-,live:5"
        assert changes.move_mark(f"page:issue,how:{how},bf:0,paint:42,ttfb:-") == f"page:issue,how:{how},bf:0,paint:42,ttfb:-"   # 판 2 껍데기
    assert changes.move_mark("page:issue,how:stage-open,bf:0,paint:42,ttfb:3,live:0") == "page:issue,how:stage-open,bf:0,paint:42,ttfb:3,live:0"
    assert changes.move_mark("page:issue,how:stage-open,bf:0,paint:42,ttfb:3,live:99") == "page:issue,how:stage-open,bf:0,paint:42,ttfb:3,live:99"
    assert changes.move_mark("page:issue,how:stage-open,bf:0,paint:42,ttfb:3,live:08") == "page:issue,how:stage-open,bf:0,paint:42,ttfb:3,live:8"
    for bad in ("page:issue,how:stage-open,bf:0,paint:42,ttfb:-,live:100", "page:issue,how:stage-open,bf:0,paint:42,ttfb:-,live:x",
                "page:issue,how:stage-open,bf:0,paint:42,ttfb:-,live:-1", "page:issue,how:stage-open,bf:0,paint:42,ttfb:-,live:",
                "page:issue,how:stage-open,bf:0,paint:42,ttfb:-,live:１",
                "page:issue,how:stage-open,bf:0,paint:42,ttfb:-,live:1,x:2", "page:issue,how:stage-open,bf:0,paint:42,ttfb:-,x:1",
                "page:issue,how:open,bf:0,paint:42,ttfb:-,live:5", "page:issue,how:slot-open,bf:0,paint:42,ttfb:-,live:5"):
        assert changes.move_mark(bad) == "bad", bad
    lost = "page:other,how:stage-lost,bf:0,paint:-,ttfb:-"
    assert changes.move_mark(lost) == lost
    assert changes.move_mark(lost + ",live:6") == lost + ",live:6"
    assert changes.move_mark(lost + ",live:100") == "bad"
    for bad in ("page:issue,how:stage-lost,bf:0,paint:-,ttfb:-", "page:now,how:stage-lost,bf:0,paint:-,ttfb:-,live:3",
                "page:other,how:stage-lost,bf:0,paint:12,ttfb:-", "page:other,how:stage-lost,bf:0,paint:-,ttfb:5",
                "page:other,how:stage-lost,bf:0,paint:0,ttfb:0,live:3"):      # 앱 버려짐 줄의 꼴은 고정이다
        assert changes.move_mark(bad) == "bad", bad
    assert changes.move_mark("page:other,how:stage-open,bf:0,paint:12,ttfb:5") == "page:other,how:stage-open,bf:0,paint:12,ttfb:5"   # 다른 how 는 그대로


def test_fresh_line_drops_query_and_carries_move_tail(tmp_path, monkeypatch):
    import console
    from helpers import LiveConsole, log_lines
    from test_transfer import _raw
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    with LiveConsole() as c:
        # `/fresh` 는 응답을 보낸 뒤 줄을 적는다 — 요청마다 그 줄을 기다려야 차례가 선다(이슈 #20143)
        for n, path in enumerate(("/fresh?move=page%3Aissue%2Chow%3Aback%2Cbf%3A0%2Cpaint%3A84%2Cttfb%3A31",
                                  "/fresh?move=page%3Aissue%20ua%3Dheadless",
                                  f"/fresh?since=0&boot={changes.BOOT}"), 1):
            _raw(c, path)
            log_lines(str(log), n)
    a, b, d = log.read_text().splitlines()
    assert re.match(r"^\S+ \S+ GET /fresh hdr_token=N -> 200 move=page:issue,how:back,bf:0,paint:84,ttfb:31$", a), a
    assert b.endswith("GET /fresh hdr_token=N -> 200 move=bad"), b
    assert d.endswith("GET /fresh hdr_token=N -> 200"), d          # 앞 요청의 꼬리가 새지 않고, 질의는 안 적힌다
    assert "since=" not in log.read_text()


def test_log_tail_order_and_fresh_query_strip(tmp_path, monkeypatch):
    import console
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    console._REQ.via, console._REQ.move = "relay", "page:now,how:open,bf:0,paint:9,ttfb:3"
    try:
        console._log("GET", "/fresh?since=1&boot=b&wait=1", False, 500)     # 예외 갈래도 같은 길
    finally:
        console._REQ.via = console._REQ.move = ""
    console._log("GET", "/issues?q=1", False, 200)
    a, b = log.read_text().splitlines()
    assert a.endswith("GET /fresh hdr_token=N -> 500 via=relay move=page:now,how:open,bf:0,paint:9,ttfb:3"), a
    assert b.endswith("GET /issues?q=1 hdr_token=N -> 200"), b             # 다른 경로는 질의를 그대로 적는다


# ── 닿지 않는 PC(이슈 #20676) ───────────────────────────────────────────────

def test_a_pc_going_silent_calls_the_list_once_and_rebuilds(db):
    p, c = db
    gone, fired = [], []
    a, b, done = (tracker.create(c, t, size="S") for t in "가나다")
    for iid, pc in ((a, "w1"), (b, ""), (done, "w1")):
        tracker.add_session(c, iid, "t", claude_sid=f"s{iid}", bg_id=f"0000000{iid}", pc=pc)
    tracker.update(c, done, state="done")
    c.commit()
    w = changes.Watcher(p, boot="b0", on_dv=[fired.append], lost=[lambda: list(gone)])
    assert w.poll() is False
    n = len(fired)
    gone.append("w1")
    assert w.poll() is True and w.since(0, "b0") == {"boot": "b0", "seq": 1, "kinds": ["issues"], "iids": [a]} and len(fired) == n + 1
    assert not w.poll() and not w.poll() and len(fired) == n + 1          # 끊겨 있는 동안은 조용하다
    gone.clear()
    assert w.snap()[0] == ("b0", 2) and len(fired) == n + 2 and w.since(1, "b0")["iids"] == [a]


def test_an_unreadable_mirror_does_not_stop_the_db_watch(db):
    p, c = db
    iid = tracker.create(c, "가", size="S")

    def bad():
        raise OSError("못 읽는다")
    w = changes.Watcher(p, boot="b0", lost=[bad])
    assert w.poll() is False
    tracker.update(c, iid, state="doing")
    assert w.poll() is True and w.stamp()[1] == 1
