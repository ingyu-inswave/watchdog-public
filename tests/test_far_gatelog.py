"""집이 작업자인 저장소의 게이트 로그(이슈 #20676) — feeder 가 앞에서부터 그대로 올리고 관제소의 `gatelog.path` 가 그 자리를 고른다."""
import datetime as dt
import os
import sqlite3

import pytest

import gatelog
import merge_gate_view as view
import merge_halts
import merge_queue
import merge_worker
import mirror
import tracker
from test_feeder import w                                                   # noqa: F401 — 같은 관과 다리의 대역


@pytest.fixture
def two(w, tmp_path, monkeypatch):                                          # noqa: F811
    """`(판, 작업자로 서기, 관제소로 서기)` — 두 PC 의 게이트 로그 자리는 다르다."""
    def at(name):
        monkeypatch.setattr(gatelog, "DIR", str(tmp_path / name))
    at("home-gate")
    return w, lambda: at("home-gate"), lambda: at("hub-gate")


def seen(hub, home, rid):
    hub()
    try:
        return gatelog.read(rid)
    finally:
        home()


def test_running_log_grows_on_the_hub_from_the_front(two):
    w, home, hub = two                                                      # noqa: F811
    f = gatelog.open_live(41, "[1/3] 준비\n")
    w.feeder(loopback=False)
    w.run(3)
    assert seen(hub, home, 41) == "[1/3] 준비\n"
    f.write("x\n".encode() * 200_000)
    f.flush()
    w.run(4)
    assert seen(hub, home, 41) == "[1/3] 준비\n" + "x\n" * 200_000                       # 머리도 끝도 안 자른다 — 자리가 바이트 번호다
    assert not w.wire.of("put", "merge-gate/41.log")                                    # 처음부터 다시 보내지 않았다
    f.close()


def test_final_text_replaces_the_running_one(two):
    w, home, hub = two                                                      # noqa: F811
    f = gatelog.open_live(41)
    f.write(b"half\n" * 50)
    f.close()
    w.feeder(loopback=False)
    w.run(3)
    gatelog.write(41, "판정과 같은 글\n")
    w.run(4)
    assert seen(hub, home, 41) == "판정과 같은 글\n"


def test_only_recent_numbers_go_up_and_other_files_do_not(two, monkeypatch):
    import feeder
    w, home, hub = two                                                      # noqa: F811
    monkeypatch.setattr(feeder, "GATE_MAX", 2)
    for i, at in ((1, 30), (2, 10), (3, 20)):
        gatelog.write(i, f"{i}")
        os.utime(gatelog.path(i), (at, at))
    with open(os.path.join(gatelog.DIR, "memo.txt"), "w") as fh:
        fh.write("사람의 것")
    w.feeder(loopback=False)
    w.run(3)
    assert [seen(hub, home, i) for i in (1, 2, 3)] == ["1", None, "3"]                   # 번호가 아니라 바뀐 때로 — 옛 번호도 다시 돈다
    assert w.got("merge-gate/memo.txt") is None


def test_loopback_does_not_send_them(two):
    w, _home, _hub = two                                                    # noqa: F811
    gatelog.write(1, "x")
    w.feeder()
    w.run(3)
    assert w.got("merge-gate/1.log") is None


def put(pc, rid, text, at):
    p = os.path.join(mirror.root(), pc, "merge-gate", f"{rid}.log")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(text)
    os.utime(p, (at, at))
    return p


def test_the_row_says_which_place_to_read(conn):
    """행의 `gate_log` 에 PC 가 있으면 그 거울, 없으면 이 PC 의 것 — 새것이 어느 쪽이든."""
    far_row, here_row = request(conn), request(conn, mark="")
    for rid in (far_row, here_row):
        put("w1", rid, "집의 것", 1_000)
        gatelog.write(rid, "여기 것")
    assert gatelog.read(far_row) == "집의 것" and gatelog.read(here_row) == "여기 것"


def test_newest_place_wins_and_writing_stays_here(two):
    w, _home, _hub = two                                                    # noqa: F811
    far = put("w1", 7, "집의 것", 2_000)
    assert gatelog.path(7) == far and gatelog.exists(7)
    gatelog.write(7, "여기서 다시 돌았다")                                                # 집을 되돌린 뒤 같은 번호가 여기서 돌았다
    assert gatelog.path(7) == os.path.join(gatelog.DIR, "7.log")
    assert open(far).read() == "집의 것"
    os.utime(gatelog.path(7), (1_000, 1_000))
    assert gatelog.read(7) == "집의 것"
    put(mirror.LOOP, 8, "제 거울", 2_000)
    assert not gatelog.exists(8)


def test_hub_keeps_only_so_many_of_each_pc(two, monkeypatch):
    monkeypatch.setattr(gatelog, "KEEP", 2)
    for i in (1, 2, 3):
        put("w1", i, "x", 1_000)
    mirror.trim()
    assert sorted(os.listdir(os.path.join(mirror.root(), "w1", "merge-gate"))) == ["2.log", "3.log"]


# ── 끝났는데 아직 안 온 로그 ──────────────────────────────────────────────────

FINAL = "[pytest] 도는 중\nFAILED tests/test_a.py::test_x\n[claude-test] 빨강\n"
NOW = dt.datetime(2026, 12, 26, 1, 0, 0)


@pytest.fixture
def conn(two):
    c = tracker.connect()
    yield c
    c.close()


def heard(pc="w1"):
    """그 PC 의 산 목록이 방금 섰다 — 닿는 PC 다."""
    os.makedirs(os.path.join(mirror.root(), pc), exist_ok=True)
    with open(os.path.join(mirror.root(), pc, "live.json"), "w") as f:
        f.write('{"rows": [], "boot": ""}')


@pytest.fixture(autouse=True)
def fresh_memory(monkeypatch):
    getattr(gatelog, "_lost", {}).clear()
    monkeypatch.setattr(gatelog, "_quiet_sec", lambda pc, rid: 3600, raising=False)   # 방금 `put` 한 파일은 받는 중이 아니다


def request(conn, state="failed", mark=None, ago=5):
    iid = tracker.create(conn, "먼 로그", size="S")
    rid = tracker.merge_req_create(conn, iid, f"i{iid}-x", "초록", repo="edge")
    at = (NOW - dt.timedelta(seconds=ago)).strftime("%Y-%m-%dT%H:%M:%S")
    conn.execute("UPDATE merge_request SET state=?, detail='게이트 red', gate_log=?, updated=? WHERE id=?",
                 (state, gatelog.mark("w1", FINAL) if mark is None else mark, at, rid))
    conn.commit()
    return rid


def test_the_page_is_not_over_until_the_end_of_the_log_is_here(conn):
    """상태는 DB 문으로 바로 오고 로그는 feeder 를 거쳐 나중에 온다."""
    rid = request(conn)
    heard()
    put("w1", rid, FINAL[:20], 1_000)
    got = view.poll(conn, rid, live=True, now=NOW)
    assert not got["final"] and got["live"] and "w1 에서 안 왔다" in got["wait"]
    put("w1", rid, FINAL, 1_001)
    got = view.poll(conn, rid, start=got["end"], live=True, now=NOW)
    assert got["final"] and got["rebuild"] and not got["wait"] and "빨강" in "".join(p["text"] for p in got["parts"])


def test_only_a_pc_out_of_reach_is_waited_for(conn):
    rid = request(conn)
    put("w1", rid, FINAL[:20], 1_000)
    late = view.poll(conn, rid, live=True, now=NOW + dt.timedelta(minutes=9))
    assert not late["final"] and "w1 이 닿지 않는다" in late["wait"]
    heard()                                                                                 # 막 돌아왔다 — 로그가 올 틈을 준다
    back = view.poll(conn, rid, live=True, now=NOW + dt.timedelta(minutes=9))
    assert not back["final"] and "w1 에서 안 왔다" in back["wait"]


@pytest.mark.parametrize("part", ["", FINAL[:20]])
def test_a_log_nothing_explains_is_said_not_to_have_come(conn, part):
    """PC 는 닿고 거울은 끝난 뒤에도 돌았다 — 더 기다리지 않는다."""
    rid = request(conn, ago=600)
    heard()
    if part:
        put("w1", rid, part, 1_000)
    got = view.poll(conn, rid, live=True, now=NOW)
    assert got["final"] and "안 왔다" in got["end_html"] and "닿" not in got["end_html"]


@pytest.mark.parametrize("why", ["returned", "sending"])
def test_a_pc_still_catching_up_is_waited_for(conn, monkeypatch, why):
    """끊겼다 돌아온 지 얼마 안 됐거나 그 로그를 아직 받는 중이면 아무도 묻지 않았어도 기다린다."""
    rid = request(conn, ago=600)
    put("w1", rid, FINAL[:20], 1_000)
    if why == "returned":
        mirror.Sink("w1", lambda m: None).take({"feed": "live"}, b'{"rows": [], "boot": ""}')
    else:
        heard()
        monkeypatch.setattr(gatelog, "_quiet_sec", lambda pc, rid: 0)
    got = view.poll(conn, rid, live=True, now=NOW)
    assert not got["final"] and "w1 에서 안 왔다" in got["wait"]


def test_the_card_says_what_the_page_says(conn):
    rid = request(conn, ago=10 ** 7)                                                        # 카드는 지금 시각으로 잰다
    heard()
    assert "안 왔다" in view.poll(conn, rid, live=True, now=NOW)["end_html"]
    link = merge_queue._log_link(tracker.merge_req(conn, rid))
    assert "(안 왔다)" in link and "아직" not in link


def test_a_locked_db_does_not_get_out_of_forgetting_the_old_log(conn, monkeypatch, capsys):
    def locked(*_a):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "merge_req_set_log", locked)
    merge_worker._forget_log(conn, {"id": 1, "gate_log": "w1"})
    assert "database is locked" in capsys.readouterr().err


def test_a_full_disk_here_is_named_and_not_waited_for(conn, monkeypatch):
    rid, memo = request(conn), {}
    heard()
    monkeypatch.setattr(mirror, "_disk_free", lambda: (20 << 20, 1 << 40))
    got = view.poll(conn, rid, live=True, now=NOW)
    assert got["final"] and "관제소 PC 의 디스크에 자리가 없다(남은 20MB)" in got["end_html"]
    row = tracker.merge_req(conn, rid)
    assert "디스크에 자리가 없다" in gatelog.absent(rid, row["gate_log"])
    assert "못 받았다" in merge_queue._log_link(row)
    merge_halts.today_halts(conn, NOW, gatelog.read, memo=memo)
    assert not memo                                                                         # 자리가 나면 온다
    running = request(conn, state="running", mark=gatelog.mark("w1"))
    assert "디스크에 자리가 없다" in view.poll(conn, running, live=True, now=NOW)["wait"]


def test_a_few_megabytes_of_gate_log_pass_under_the_share_kept_free(two, monkeypatch):
    said = []
    monkeypatch.setattr(mirror, "_disk_free", lambda: (50 << 30, 1 << 40))                    # 남은 몫 5%
    sink = mirror.Sink("w1", said.append)
    sink.take({"feed": "add", "f": "merge-gate/7.log", "at": 0, "mtime": 1}, b"x" * (4 << 20))
    sink.take({"feed": "put", "f": "merge-gate/8.log", "at": 0, "size": 1, "mtime": 1}, b"y")
    assert sorted(os.listdir(os.path.join(mirror.root(), "w1", "merge-gate"))) == ["7.log", "8.log"]
    sink.take({"feed": "put", "f": "proof/1/a", "at": 0, "size": 1, "mtime": 1}, b"z")
    assert "남은 몫" in said[-1]["why"]
    monkeypatch.setattr(mirror, "_disk_free", lambda: (20 << 20, 1 << 40))
    sink.take({"feed": "add", "f": "merge-gate/9.log", "at": 0, "mtime": 1}, b"x")
    assert "자리가 없다" in said[-1]["why"]


def test_a_home_that_could_not_write_says_so(conn, monkeypatch):
    rid = request(conn, state="running", mark="")
    monkeypatch.setattr(merge_worker.owner, "worker", lambda: True)
    monkeypatch.setattr(merge_worker.owner, "pc_name", lambda: "w1")
    monkeypatch.setattr(gatelog, "write", lambda *a: False)
    merge_worker._save_gate_log(rid, FINAL)
    mark = tracker.merge_req(conn, rid)["gate_log"]
    assert mark == gatelog.mark("w1", FINAL, wrote=False) != gatelog.mark("w1")
    done = request(conn, mark=mark)
    heard()
    for part in ("", FINAL[:20]):
        if part:
            put("w1", done, part, 1_000)
        got = view.poll(conn, done, live=True, now=NOW)
        assert got["final"] and "w1 이 게이트 로그를 못 썼다" in got["end_html"]


def test_a_log_of_the_same_length_is_not_taken_for_the_final_one(conn):
    """도는 동안의 글은 stdout 과 stderr 를 온 차례로 섞은 것이라 끝의 글과 길이가 같을 수 있다."""
    rid = request(conn)
    put("w1", rid, "".join(reversed(FINAL.splitlines(True))), 1_000)
    assert not view.poll(conn, rid, live=True, now=NOW)["final"]


def test_a_worker_that_died_before_the_end_does_not_keep_the_page_waiting(conn):
    rid = request(conn, mark=gatelog.mark("w1"))
    heard()
    put("w1", rid, FINAL[:20], 1_000)
    assert not view.poll(conn, rid, now=NOW)["final"]
    got = view.poll(conn, rid, now=NOW + dt.timedelta(minutes=9))
    assert got["final"] and "빠졌을 수 있다" in got["end_html"]


def test_the_page_says_what_it_waits_for(conn):
    rid = request(conn)
    heard()
    code, page = view.render_page(conn, rid, NOW)
    assert code == 200 and "w1 에서 안 왔다" in page and 'data-gl-live="1"' in page


def test_the_halt_summary_does_not_remember_a_log_that_is_not_all_here(conn):
    rid, memo = request(conn), {}
    heard()
    put("w1", rid, FINAL[:20], 1_000)
    halts = lambda: merge_halts.today_halts(conn, NOW, gatelog.read, memo=memo)          # noqa: E731
    halts()
    assert not memo
    put("w1", rid, FINAL, 1_001)
    halts()
    assert rid in memo


def test_not_here_yet_and_tidied_away_are_two_texts(conn, monkeypatch):
    rid = request(conn)
    heard()
    row = tracker.merge_req(conn, rid)
    assert "아직 w1 에서 안 왔다" in gatelog.absent(rid, row["gate_log"])
    assert f"/merge/{rid}/gate" in merge_queue._log_link(row)
    assert merge_queue._api_row(row, lambda r: False)["log"]
    monkeypatch.setattr(gatelog, "SEND", 2)
    for i in (1, 2):
        put("w1", rid + 9 + i, "x", 1_000)                                                   # 그 PC 는 가장 최근 것만 올린다 — 이제 안 온다
    assert "정리로 지워졌다" in gatelog.absent(rid, row["gate_log"])
    assert not merge_queue._log_link(row) and not merge_queue._api_row(row, lambda r: False)["log"]
    here = tracker.merge_req(conn, request(conn, mark=""))
    assert "정리로 지워졌다" in gatelog.absent(here["id"], "") and not merge_queue._log_link(here)


def test_the_page_of_a_log_that_will_not_come_is_over(conn, monkeypatch):
    rid = request(conn)
    monkeypatch.setattr(gatelog, "SEND", 1)
    put("w1", rid + 1, "x", 1_000)
    assert view.poll(conn, rid, now=NOW)["final"]


def test_the_home_writes_down_where_the_log_is_and_what_it_ends_with(conn, monkeypatch):
    rid = request(conn, state="running", mark="")
    monkeypatch.setattr(merge_worker.owner, "worker", lambda: False)
    merge_worker._save_gate_log(rid, FINAL)
    assert tracker.merge_req(conn, rid)["gate_log"] == ""
    monkeypatch.setattr(merge_worker.owner, "worker", lambda: True)
    monkeypatch.setattr(merge_worker.owner, "pc_name", lambda: "w1")
    live = merge_worker._GateLive(rid, "머리\n", "claude")
    live.close()
    assert tracker.merge_req(conn, rid)["gate_log"] == gatelog.mark("w1")
    merge_worker._save_gate_log(rid, FINAL)
    assert tracker.merge_req(conn, rid)["gate_log"] == gatelog.mark("w1", FINAL)


def test_a_run_here_forgets_where_the_last_log_was(conn, tmp_path, monkeypatch):
    """w1 에서 지고 집을 되돌려 다시 돈 행이 w1 의 파일로 끝을 가리지 않는다."""
    monkeypatch.setattr(merge_worker, "LOCK_PATH", str(tmp_path / "w.lock"))
    monkeypatch.setattr(merge_worker, "process", lambda rid, **_kw: (False, "게이트 red", "gate_red"))
    rid = request(conn, state="approved")
    merge_worker.drain(repo="edge")
    row = tracker.merge_req(conn, rid)
    assert row["state"] != "approved" and row["gate_log"] == ""                             # 집었고, 지웠다


def test_the_plain_log_says_it_is_short(conn, monkeypatch):
    rid = request(conn, mark=gatelog.mark("w1"), ago=600)
    monkeypatch.setattr(merge_queue.mergehome, "_others", lambda: True)
    heard()
    put("w1", rid, FINAL[:20], 1_000)
    assert "빠졌을 수 있다" in merge_queue.log_short(rid)
    put("w1", rid, FINAL, 1_001)
    full = request(conn, ago=600)
    put("w1", full, FINAL, 1_001)
    assert merge_queue.log_short(full) == "" and merge_queue.log_short(request(conn, state="running")) == ""


def test_the_next_thing_to_do_has_the_log_button_before_the_log_comes(conn):
    import next_action
    import next_view
    row = tracker.merge_req(conn, request(conn))
    hit = next_action.fail_hit(row, None, NOW)
    _main, sec = next_view._main_action({"kind": "fail", "action": {"kind": "retry"}, "hit": hit}, token="t")
    assert f"/merge/{row['id']}/log" in sec
