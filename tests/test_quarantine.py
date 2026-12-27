"""격리 — 옮긴 세션이 멈춘 것을 보기 전에는 그 PC 가 허가도 문도 콘솔도 못 받는다(이슈 #20676 판 7)."""
import json
import os
import time

import pytest

import mirror
import quarantine
import wdhome
from test_pcagent_link import errander, permit
from test_pclink import asked, bridge, forwards, linked, pclink, up, wait  # noqa: F401

S1 = {"sid": "a" * 8 + "-1", "bg": "a" * 8, "issue": 7}
S2 = {"sid": "b" * 8 + "-1", "bg": "b" * 8, "issue": 8}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("WATCHDOG_HOME", str(tmp_path))
    return tmp_path


def row(bg, name="", kind="bg"):
    return {"sid": bg + "-1", "bg": bg, "name": name, "kind": kind}


def test_a_test_never_writes_where_the_real_console_keeps_it(home, monkeypatch):
    """12-26 에 시험 하나가 운영의 `run/` 에 잠금 파일을 만들었다."""
    monkeypatch.setenv(wdhome.LIVE_HOME_TEST_ENV, str(home))
    root = home / ".watchdog"
    (root / "run").mkdir(parents=True)
    (root / "run" / "moved-w1.json").write_text(json.dumps({"sids": [S1]}))
    monkeypatch.setenv("WATCHDOG_HOME", str(root))
    before = sorted(os.listdir(root / "run"))
    for write in (lambda: quarantine.add("w2", [S1]), lambda: quarantine.remove("w1", [S1]), lambda: quarantine._write("w1", {}),
                  lambda: quarantine.clear("w1", "box", lambda bg: pytest.fail("멈추라 했다")), lambda: quarantine._alone("w1", "move").__enter__()):
        with pytest.raises(wdhome.LiveStateInTest):
            write()
    assert sorted(os.listdir(root / "run")) == before


class Far:
    """산 목록이 부를 때마다 새로 오는 작업자. `stays` 는 멈추라 해도 남는 세션이다."""

    def __init__(self, monkeypatch, *rows):
        self.rows, self.stays, self.lost, self.stopped = list(rows), set(), False, []
        monkeypatch.setattr(quarantine, "FRESH_SEC", 0)
        monkeypatch.setattr(quarantine, "WAIT_SEC", 0.05)
        monkeypatch.setattr(mirror, "live", lambda pc: mirror.Live(pc, None if self.rows is None else list(self.rows), 99.0 if self.lost else -0.5, self.lost, "b"))

    def stop(self, bg):
        self.stopped.append(bg)
        if bg in self.stays:
            return "말을 안 듣는다"
        self.rows = [r for r in self.rows if r["bg"] != bg]
        return ""


def clear(far, pc="w1", target="box"):
    return quarantine.clear(pc, target, far.stop, sleep=lambda s: time.sleep(0.01))


def test_only_the_moved_sessions_are_stopped_and_then_the_file_goes(home, monkeypatch):
    far = Far(monkeypatch, row(S1["bg"]), row("c" * 8, "#9 남은 것"), row("d" * 8, "#8 떴는지 모르던 것"), row("e" * 8, "#8 사람 창", "interactive"))
    quarantine.add("w1", [S1])
    quarantine.add("w1", [S1, S2, {"sid": "", "bg": "", "issue": 8}], gen=3, target="box")
    assert len(quarantine.read("w1")["sids"]) == 3 and quarantine.read("w1")["gen"] == 3
    assert clear(far) == "" and far.stopped == [S1["bg"], "d" * 8]
    assert quarantine.read("w1") is None and quarantine.names() == [] and clear(far) == ""


def test_what_does_not_stop_or_is_not_seen_keeps_the_file(home, monkeypatch):
    far = Far(monkeypatch, row(S1["bg"]))
    quarantine.add("w1", [S1])
    far.stays = {S1["bg"]}
    assert "안 멈춘다" in clear(far) and "말을 안 듣는다" in clear(far) and quarantine.read("w1")
    far.lost = True
    assert "모른다" in clear(far) and quarantine.read("w1")
    far.lost, far.rows = False, None
    assert "모른다" in clear(far) and quarantine.read("w1")


def test_a_list_made_before_the_stop_is_not_believed(home, monkeypatch):
    far = Far(monkeypatch)
    quarantine.add("w1", [S1])
    monkeypatch.setattr(mirror, "live", lambda pc: mirror.Live(pc, [], 2.0, False, "b"))      # 비었지만 2초 전 것이다
    assert "모른다" in clear(far) and quarantine.read("w1")


def test_moved_while_it_was_being_cleared(home, monkeypatch):
    far = Far(monkeypatch, row(S1["bg"]))
    quarantine.add("w1", [S1])
    stop = far.stop
    far.stop = lambda bg: (quarantine.add("w1", [S2]), stop(bg))[1]
    assert "더 있다" in clear(far) and [s["bg"] for s in quarantine.read("w1")["sids"]] == [S2["bg"]]
    far.stop = stop
    assert clear(far) == ""


def test_a_file_that_cannot_be_read_is_a_file(home, monkeypatch):
    far = Far(monkeypatch)
    os.mkdir(home / "run")
    for text in ("{", "[]", '{"sids": [{"sid": 1}]}', ""):
        (home / "run" / "moved-w1.json").write_text(text)
        assert quarantine.holding("w1") == ["w1"] and "못 읽었다" in clear(far) and quarantine.holding("w2", "box") == []
        with pytest.raises(quarantine.Unread):
            quarantine.add("w1", [S1])
        assert (home / "run" / "moved-w1.json").read_text() == text


def test_the_same_pc_under_a_new_name_is_held_too(home, monkeypatch):
    far = Far(monkeypatch, row(S1["bg"]))
    quarantine.add("old", [S1], target="box")
    assert quarantine.holding("w1", "box") == ["old"] and quarantine.holding("w1", "other") == [] == quarantine.holding("w1", "")
    assert clear(far) == "" and quarantine.names() == []


def test_an_issue_that_came_back_keeps_its_present_session(home, monkeypatch):
    """w1 → w2 → 다시 w1 로 온 이슈다. 이름의 이슈 번호로 견주는 것은 번호를 모르는 띄우기의 줄뿐이다."""
    far = Far(monkeypatch, row(S1["bg"], "#7 첫 회차"), row("c" * 8, "#7 지금 회차"))
    quarantine.add("w1", [S1])
    assert clear(far) == "" and far.stopped == [S1["bg"]] and [r["bg"] for r in far.rows] == ["c" * 8]


@pytest.mark.parametrize("step", range(8))
def test_killed_between_any_two_steps_the_next_turn_finishes(home, monkeypatch, step):
    """멈추기, 산 목록 읽기, 파일 지우기의 어느 앞에서 죽어도 산 세션이 있는 채로 파일이 없어지는 때가 없다."""
    far, at = Far(monkeypatch, row(S1["bg"]), row(S2["bg"])), [0]

    class Died(BaseException):
        pass

    def dies(fn):
        def inner(*a, **kw):
            at[0] += 1
            if at[0] == step + 1:
                raise Died
            got = fn(*a, **kw)
            assert quarantine.names() or not far.rows
            return got
        return inner
    quarantine.add("w1", [S1, S2])
    with monkeypatch.context() as m:
        m.setattr(mirror, "live", dies(mirror.live))
        m.setattr(quarantine, "remove", dies(quarantine.remove))
        m.setattr(quarantine, "_settle", dies(quarantine._settle))
        far.stop = dies(far.stop)
        try:
            clear(far)
        except Died:
            assert quarantine.names() or not far.rows
    assert clear(far) == "" and far.rows == [] and quarantine.names() == []


# ── 다리 ──────────────────────────────────────────────────────────────────

LIST = """
import threading, time
def beat():
    while True:
        rows = open(os.path.join(D, 'rows')).read()
        send({'feed': 'live'}, ('{"rows": %s, "boot": "b"}' % rows).encode())
        time.sleep(0.2)
threading.Thread(target=beat, daemon=True).start()
"""
STOPS = """
def hear(head, tail):
    say({"errand": "got", "id": head["id"]})
    note("e-stop", [head.get("name"), json.loads(tail or b"{}")])
    if not os.path.exists(os.path.join(D, "stuck")):
        bg = json.loads(tail)["bg_id"]
        at = os.path.join(D, "rows")
        left = [r for r in json.load(open(at)) if r["bg"] != bg]
        with open(at + ".new", "w") as f:
            json.dump(left, f)
        os.replace(at + ".new", at)
        end(head, b'{"stopped": true}')
    else:
        end(head, b'{"stopped": false, "out": "no"}')
up()
"""


@pytest.fixture
def worker(asked):  # noqa: F811
    errander(asked, STOPS)
    asked.feeder(LIST)
    with open(os.path.join(asked.d, "code", "rows"), "w") as f:
        json.dump([row(S1["bg"]), row("c" * 8)], f)
    return asked


def test_a_pc_that_comes_back_is_let_in_only_after_its_moved_sessions_stopped(worker):
    quarantine.add("w1", [S1])
    open(os.path.join(worker.d, "code", "stuck"), "w").close()
    b = bridge(worker, feed=True, const={"HOLD_GAP_SEC": 0.5})
    held = b.until(pclink.HELD, "안 멈춘다")
    assert "permit" not in held and permit(worker) is None
    ways = [forwards(a) for a in worker.calls() if " errand=w1" in a[-1]]
    assert ways and all(os.path.basename(to) == pclink.NOWHERE for way in ways for _at, to in way) and all(len(w) == 2 for w in ways if w)
    os.unlink(os.path.join(worker.d, "code", "stuck"))
    assert b.until(pclink.LINKED)
    wait(lambda: permit(worker))
    assert quarantine.names() == [] and forwards([a for a in worker.calls() if " errand=w1" in a[-1]][-1])[0][1].endswith("door.sock")
    with open(os.path.join(worker.d, "code", "rows")) as f:
        assert [r["bg"] for r in json.load(f)] == ["c" * 8]


def test_moved_while_it_is_linked_the_permit_stops_and_it_comes_back_held(worker):
    b = bridge(worker, feed=True)
    up(b)
    wait(lambda: permit(worker))
    quarantine.add("w1", [S1])
    wait(lambda: quarantine.names() == [])
    assert b.until(pclink.LINKED)


def test_the_permit_is_written_down_before_the_file_is_looked_for(home, monkeypatch):
    """옮기는 쪽은 파일을 적고 허가의 때를 읽는다. 다리가 거꾸로 보면 둘 다 상대를 못 보고 옮긴 세션이 허가를 받는다."""
    link, said = linked()
    quarantine.add("w1", [S1])
    with pytest.raises(pclink._End) as e:
        link._heard({"permit": 1}, b"")
    assert e.value.code == "held" and said == [] and json.loads((home / "run" / "link-w1.json").read_text())["permit"]
    link.shut, was = True, link.permit
    link._heard({"permit": 2}, b"")
    assert said == [] and link.permit == was


def test_a_pc_back_under_another_name_and_address_is_known_by_its_sessions(worker):
    """처음 허가를 주기 앞에 산 목록을 모든 격리 파일과 견준다. 다른 PC 로 옮겨 가 도는 새 세션은 이름의 이슈 번호가 같아도 안 멈춘다."""
    with open(os.path.join(worker.d, "code", "rows"), "w") as f:
        json.dump([row(S1["bg"]), row("c" * 8, "#7 옮겨 온 회차")], f)
    quarantine.add("old", [S1], target="elsewhere")
    b = bridge(worker, feed=True, const={"HOLD_GAP_SEC": 0.5})
    wait(lambda: permit(worker))
    with open(os.path.join(worker.d, "code", "rows")) as f:
        assert [r["bg"] for r in json.load(f)] == ["c" * 8]
    assert b.until(pclink.LINKED) and quarantine.names() == ["old"]


def test_a_bridge_that_has_linked_looks_for_the_file_after_it_wrote_so(home, monkeypatch):
    """옮기는 쪽은 파일을 적고 「이어졌나」를 읽는다. 상태를 적은 뒤에 안 보면 그 틈에 옮긴 PC 가 보통으로 이어진 채 남는다. 부탁을 모르는 옛 짝도 같다."""
    for mute in (False, True):
        link, _said = linked()
        link.mute, link.row = mute, {}
        save = link.save
        monkeypatch.setattr(link, "save", lambda save=save: save() and quarantine.add("w1", [S1]) is None)
        with pytest.raises(pclink._End) as e:
            link._heard({"ok": True, "link": 1, "version": 1}, b"")
        assert e.value.code == "held" and json.loads((home / "run" / "link-w1.json").read_text())["state"] == pclink.LINKED
        os.unlink(quarantine.path("w1"))


def test_after_the_file_was_seen_the_old_peer_is_asked_with_the_errand_word(home, monkeypatch):
    """`errand=` 없이 이으면 그새 새것이 된 짝이 허가 파일을 지워 멈춰 있던 세션이 풀린다."""
    link, _said = linked()
    link.mute = link.plain = True
    seen = []

    class Enough(BaseException):
        pass

    def once(bare=False):
        seen.append((link.mute, link.plain, link.shut))
        if len(seen) == 2:
            raise Enough
        quarantine.add("w1", [S1])
        raise pclink._End("옮겼다", "held")
    monkeypatch.setattr(link, "once", once)
    monkeypatch.setattr(pclink.owner, "state", lambda: type("O", (), {"here": True, "gen": 0})())
    with pytest.raises(Enough):
        link._keep()
    assert seen == [(True, True, False), (False, False, True)]


def test_a_file_that_appears_while_it_is_down_is_asked_with_the_errand_word_too(home, monkeypatch):
    link, _said = linked()
    seen = []

    class Enough(BaseException):
        pass

    def once(bare=False):
        link.linked = False
        seen.append((link.mute, link.shut))
        if len(seen) == 1:
            raise pclink._End("모르는 낱말", "bad-request", refused=True)
        if len(seen) == 3:
            raise Enough
        quarantine.add("w1", [S1])
        raise pclink._End("ssh 가 끝났다")
    monkeypatch.setattr(link, "once", once)
    monkeypatch.setattr(pclink.time, "sleep", lambda s: None)
    monkeypatch.setattr(pclink.owner, "state", lambda: type("O", (), {"here": True, "gen": 0})())
    with pytest.raises(Enough):
        link._keep()
    assert seen == [(False, False), (True, False), (False, True)]


def test_the_state_says_whether_the_bridge_sees_the_file(home):
    link, _said = linked()
    link.save()
    [r] = pclink.links()
    assert r["holds"] and pclink.sees_moved({**r, "alive": True})
    assert not pclink.sees_moved({**r, "alive": True, "holds": None}) and pclink.sees_moved({**r, "alive": False, "holds": None})


def test_every_link_leaves_a_new_mark_and_only_a_proper_one_counts_as_back(home):
    link, _said = linked()
    link._heard({"ok": True, "link": 1}, b"")
    first = (link.met, link.back)
    assert first[0] == first[1] != ""
    link.shut = True
    link._heard({"ok": True, "link": 1}, b"")
    assert link.met != first[0] and link.back == first[1]
    again = pclink.Link("w1", "box", errand=True)
    again._granted()
    assert (again.met, again.back) == (link.met, link.back)


@pytest.mark.parametrize("ends", [True, False])
def test_what_it_carries_ends_before_the_bridge_is_cut(home, monkeypatch, ends):
    """이어진 채 옮긴 PC 의 부탁과 DB 연결 — 끝나면 바로, 안 끝나면 시한에 끊는다. 그동안 허가는 안 주고 그 때도 안 적는다."""
    link, said = linked()
    now, busy = [1000.0], [1]
    monkeypatch.setattr(pclink.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(link, "_guests", lambda: busy[0])
    assert link._look_moved() is False
    quarantine.add("w1", [S1])
    assert link._look_moved() is True
    was = link.permit
    link._heard({"permit": 1}, b"")
    assert said == [] and link.permit == was
    busy[0] = None                                      # 못 센 것은 없는 것이 아니다
    now[0] += pclink.PART_SEC - 1
    assert link._look_moved() is True
    if ends:
        busy[0] = 0
    else:
        now[0] += 1
    with pytest.raises(pclink._End) as e:
        link._look_moved()
    assert e.value.code == "held"


def test_a_withdrawn_move_does_not_cut_what_waits(home, monkeypatch):
    """물러선 옮기기가 파일을 거두면 그대로 이어 간다. 다음 옮기기는 시한을 처음부터 센다."""
    link, said = linked()
    now = [1000.0]
    monkeypatch.setattr(pclink.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(link, "_guests", lambda: 1)
    for _ in range(2):
        quarantine.add("w1", [S1])
        assert link._look_moved() is True
        quarantine.remove("w1", [S1])
        assert link._look_moved() is False
        now[0] += pclink.PART_SEC + 1
    link._heard({"permit": 3}, b"")
    assert said


def test_a_bridge_that_has_just_linked_does_not_wait(home, monkeypatch):
    link, _said = linked()
    link.linked, link.row = False, {}
    monkeypatch.setattr(link, "_guests", lambda: 1)
    save = link.save
    monkeypatch.setattr(link, "save", lambda: save() and quarantine.add("w1", [S1]) is None)
    with pytest.raises(pclink._End):
        link._heard({"ok": True, "link": 1, "version": 1}, b"")
