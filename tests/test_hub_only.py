"""이슈 #20676 판 8 task 9 — 세션을 안 받는 관제소 PC. 저장소 없는 일, 대화, 조수, 조정자, 자리가 `console` 인 세션 배치가 세션 PC 로 간다."""
import json
import os
import time

import pytest

import batch
import config
import coord
import dispatch
import driver
import errand
import issues
import launchgate
import mirror
import pcpick
import pcready
import pcs
import plainchat
import repos
import sessguard
import tracker
import wdhome
import work
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import conn, form, hand, local, logs, new, press, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, far_row, here, signed  # noqa: F401 — 픽스처
from test_pcpick import alive, at_hub, full, loads, mine, ran, ready, two  # noqa: F401 — 픽스처
from test_pcready import ROW, home, judge  # noqa: F401 — 픽스처

NONE = "repo:" + repos.NO_REPO


@pytest.fixture
def trust(monkeypatch):
    """PC 마다 중립 작업 폴더를 신뢰하나."""
    got = {"w1": True, "w2": True}
    monkeypatch.setattr(pcready, "neutral", got.get)
    return got


@pytest.fixture(autouse=True)
def trusted_here(monkeypatch):
    monkeypatch.setattr(repos, "untrusted", lambda *a: False)


@pytest.fixture
def alone(conn, two, trust):  # noqa: F811
    """관제소 PC 는 세션을 안 받고, 작업자 둘에 저장소가 있다."""
    conn.execute("UPDATE pc SET jobs='run' WHERE ssh='local'")
    tracker.setting_set(conn, pcpick.PLANTED, "1")
    conn.commit()
    return two


def issue(c, tags):
    return tracker.create(c, "일", size="M", tags=tags)


# ── 고르기 ──────────────────────────────────────────────────────────────────

def test_저장소_없는_일과_조수와_조정자가_세션_PC_로_간다(conn, alone, monkeypatch):  # noqa: F811
    for tags in (NONE, "repo:aa," + tracker.COORD_TAG, "repo:aa,조수", NONE + ",임시조수", "repo:aa"):
        iid = issue(conn, tags)
        assert dispatch.launch_place(conn, iid, kind="auto")[1] == "w1", tags
    assert dispatch.launch_place(conn, issue(conn, NONE)) == (config.NEUTRAL_DIR, "w1")
    assert not os.path.exists(config.NEUTRAL_DIR)                    # 폴더는 그 PC 의 것이다
    monkeypatch.setattr(driver, "launches_claude", lambda *a, **kw: False)
    assert sessguard.launch_pc(conn, issue(conn, NONE)) == ""


def test_다음_회차는_앞_회차가_돈_PC_다(conn, alone):  # noqa: F811
    iid = issue(conn, NONE)
    tracker.add_session(conn, iid, "t", claude_sid=C, bg_id=C[:8], pc="w2", at="2026-12-24T10:00:00")
    assert dispatch.launch_place(conn, iid, kind="auto") == (config.NEUTRAL_DIR, "w2")
    conn.execute("UPDATE pc SET jobs='session' WHERE ssh='local'")        # 관제소 PC 가 다시 세션을 받아도 하던 일은 거기서 잇는다
    assert dispatch.launch_place(conn, iid, kind="auto") == (config.NEUTRAL_DIR, "w2")


def hub_ran(c, tags, **k):
    """앞 회차가 관제소 PC 에서 돈 이슈."""
    iid = issue(c, tags)
    c.execute("UPDATE issue SET kind=COALESCE(?, kind) WHERE id=?", (k.get("kind"), iid))
    tracker.add_session(c, iid, "t", claude_sid=C, bg_id=C[:8], at="2026-12-24T10:00:00")
    c.commit()
    return iid


LEAVES = [(NONE, None), ("repo:aa," + tracker.COORD_TAG, None), ("repo:aa,조수", None), (NONE + ",임시조수", None), ("repo:aa", tracker.CHAT_KIND)]


@pytest.mark.parametrize("tags, kind", LEAVES)
def test_관제소_PC_에_남긴_것이_없는_이슈는_앞_회차가_거기였어도_새로_고른다(conn, alone, tags, kind):  # noqa: F811
    iid = hub_ran(conn, tags, kind=kind)
    assert dispatch.launch_place(conn, iid, kind="auto")[1] == "w1"
    assert sessguard.launch_places(conn, [iid])[iid][0] == sessguard.launch_spot(conn, iid)
    assert sessguard.check_start(conn, iid, there=None).ok and sessguard.check_start(conn, iid, there="w1").ok
    at_hub(C)                                           # 산 세션이 관제소 PC 에 있다 — 둘이 뜨지 않는다
    assert sessguard.launch_spot(conn, iid) == ("", sessguard.LIVE_HERE_WHY, "")
    assert sessguard.launch_places(conn, [iid])[iid][0].pc == ""
    v = sessguard.check_start(conn, iid, there="w1")
    assert not v.ok and v.live


def test_산_세션이_있는지_모르면_어디에도_안_띄운다(conn, alone, monkeypatch):  # noqa: F811
    iid, now = hub_ran(conn, NONE), work._now()
    conn.execute("INSERT INTO work(kind, issue_id, payload, state, created, updated, lease_until, executor_id) VALUES ('launch', ?, '{}', 'started', ?, ?, ?, 'local')",
                 (iid, now, now, work._now(60)))
    conn.commit()
    v = sessguard.check_start(conn, iid, there="w1")
    assert not v.ok and "관제소 PC 에 띄우는 중이라" in v.reason

    def broken(*a, **k):
        raise sessguard.RegistryError("못 읽었다")
    monkeypatch.setattr(sessguard, "registry_rows", broken)
    with pytest.raises(repos.PcUnread, match="못 읽었다"):
        dispatch.launch_place(conn, iid)


def test_저장소_이슈는_워크트리가_있는_관제소_PC_에서_잇고_까닭을_남긴다(conn, alone):  # noqa: F811
    iid = hub_ran(conn, "repo:aa")
    assert dispatch.launch_place(conn, iid, kind="auto")[1] == "" and sessguard.check_start(conn, iid, there=None).ok
    assert sessguard.launch_spot(conn, iid) == ("", pcpick.STAYS, "")
    issues._log_pc(conn, iid, "", issues._spot_why(conn, iid, ""))
    assert logs(conn, iid)[-1] == f"[띄운 PC] 관제소 PC — {pcpick.STAYS}"
    assert dispatch.launch_place(conn, iid, pc="w2")[1] == "w2"            # 사람이 고르면 간다
    conn.execute("UPDATE pc SET jobs='session' WHERE ssh='local'")
    assert sessguard.launch_spot(conn, iid) == sessguard.launch_spot(conn, hub_ran(conn, NONE)) == ("", "", "")


def test_신뢰가_없으면_갖출_것의_까닭으로_선다(conn, alone, trust):  # noqa: F811
    trust["w1"] = False
    assert sessguard.launch_pc(conn, issue(conn, NONE)) == "w2"
    trust["w2"] = None
    assert "w2 의 갖출 것을 다시 확인할 때까지" in sessguard.launch_spot(conn, issue(conn, NONE)).hold
    conn.execute("DELETE FROM pc WHERE name='w2'")
    spot = sessguard.launch_spot(conn, issue(conn, NONE))
    assert spot.pc == "w1" and spot.hold == "w1 에 갖출 것이 모자라(중립 작업 폴더의 신뢰가 없다) 사람이 고칠 때까지 기다린다"
    with pytest.raises(repos.FarUnready, match="사람이 고칠 때까지"):
        dispatch.launch_place(conn, issue(conn, NONE), kind="auto")
    with tracker.hand_press(preview=True), pytest.raises(repos.FarUnready, match="폴더 신뢰가 없다"):
        dispatch.launch_place(conn, issue(conn, NONE))
    assert sessguard.launch_pc(conn, issue(conn, "repo:aa")) == "w1"       # 저장소의 일은 안 막는다


HUB_ONLY = "세션을 받는 PC 가운데 aa 저장소가 있는 곳이 없"


def test_저장소가_관제소_PC_에만_있는_이슈는_눌러도_까닭과_할_일로_거절하고_고르면_거기_뜬다(conn, alone):  # noqa: F811
    alive("w1", places=["/딴곳"]), alive("w2", places=["/딴곳"])
    iid = issue(conn, "repo:aa")
    hold = sessguard.launch_spot(conn, iid).hold
    assert hold.startswith(HUB_ONLY) and "저장소를 놓" in hold and "관제소 PC 를 고를 때까지" in hold and sessguard.waits(hold)
    with tracker.hand_press(preview=True):
        with pytest.raises(repos.FarUnready, match="저장소를 놓"):
            dispatch.launch_place(conn, iid)
        assert sessguard.check_start(conn, iid, there=None).reason == hold
        assert dispatch.launch_place(conn, iid, pc=dispatch.pick_pc(conn, dispatch.CONSOLE_PC, iid))[1] == ""
    seen = issues.launch_pcs(conn, iid)
    assert seen.blocked == hold and next(why for v, _n, why in seen.opts if v == dispatch.CONSOLE_PC) == ""
    assert issues.launch_marks(conn, [iid], lambda _i: "aa")[iid]["launch_shut"]


def test_저장소가_관제소_PC_에만_있는_대화는_거기_뜨고_까닭이_남는다(conn, alone, ran):  # noqa: F811
    alive("w1", places=["/딴곳"]), alive("w2", places=["/딴곳"])
    got = plainchat.new(conn, "안녕", [], repo="aa", nonce="n1")
    assert got["ok"] and ran == [""]
    assert any(x.startswith("[띄운 PC] 관제소 PC — " + HUB_ONLY) for x in logs(conn, got["id"]))
    asst = issue(conn, "repo:aa,조수")                                     # 조수도 PC 를 고르는 칸이 없다
    assert sessguard.launch_spot(conn, asst).hold.startswith(HUB_ONLY)
    with tracker.hand_press(preview=True):
        assert dispatch.launch_place(conn, asst)[1] == ""


def test_저장소가_관제소_PC_에만_있는_대화가_늘어도_목록의_SQL_수가_같다(conn, alone):  # noqa: F811
    alive("w1", places=["/딴곳"]), alive("w2", places=["/딴곳"])

    def cost(n):
        ids, said = [issue(conn, "repo:aa") for _ in range(n)], []
        conn.set_trace_callback(said.append)
        sessguard.launch_places(conn, ids)
        conn.set_trace_callback(None)
        return len(said)
    cost(1)
    assert cost(2) == cost(6)


@pytest.mark.parametrize("tags", [NONE, "repo:aa"])
def test_세션_PC_를_모두_빼_두면_사람이_눌러도_까닭으로_거절한다(conn, alone, ran, tags):  # noqa: F811
    iid, why = issue(conn, tags), "w2 를 빼 두어 기다린다"
    mirror_off(conn)
    with pytest.raises(repos.FarUnready, match=why):
        dispatch.launch_place(conn, iid, kind="auto")
    with tracker.hand_press(preview=True):
        with pytest.raises(repos.FarUnready, match=why):
            dispatch.launch_place(conn, iid)
        v = sessguard.check_start(conn, iid, there=None)
        assert not v.ok and v.reason.endswith(why)
        assert dispatch.launch_place(conn, iid, pc=dispatch.pick_pc(conn, dispatch.CONSOLE_PC, iid))[1] == ""       # 관제소 PC 를 골랐다
        assert sessguard.check_start(conn, iid, there=None, pick=dispatch.CONSOLE_PC).ok
    assert sessguard.launch_places(conn, [iid])[iid][1].why.endswith(why)
    assert issues.launch_pcs(conn, iid).blocked.endswith(why)
    with pytest.raises(repos.NoLaunchRepo, match="빼 둔 PC"):
        dispatch.pick_pc(conn, "w1", iid)
    hub_only_repo = issue(conn, tags)
    pcs.set_off(conn, "w2", 0, "나", time.time())
    with tracker.hand_press(preview=True):
        assert dispatch.launch_place(conn, hub_only_repo)[1] == "w2"
    assert ran == []


def test_끄고_띄우는_길은_끈_뒤에_뜰_자리가_없으면_안_끈다(conn, alone, monkeypatch):  # noqa: F811
    iid = hub_ran(conn, NONE)
    at_hub(C)
    monkeypatch.setattr(dispatch, "stop_session", lambda *a, **k: pytest.fail("껐다"))
    with tracker.hand_press(preview=True):
        assert sessguard.start_elsewhere(conn, iid, sessguard.registry_rows(), None) == ("", "")
        mirror_off(conn)
        assert "빼 두어" in sessguard.start_elsewhere(conn, iid, sessguard.registry_rows(), None)[1]
        assert "빼 두어" in sessguard.clear_for_launch(conn, iid, there=None, owned={C[:8]})[1]
        assert sessguard.start_elsewhere(conn, iid, sessguard.registry_rows(), None, skip={C[:8]}) == ("", "")      # 부른 세션은 안 끈다


def test_빼_둔_동안_새_대화는_까닭으로_거절되고_관제소_PC_에_안_뜬다(conn, alone, ran):  # noqa: F811
    mirror_off(conn)
    got = plainchat.new(conn, "안녕", [], repo=repos.NO_REPO, nonce="n1")
    assert not got["ok"] and "빼 두어" in json.dumps(got, ensure_ascii=False) and ran == []


def test_대화는_세션_PC_에_뜨고_관제소_PC_의_신뢰를_안_묻는다(conn, alone, ran, monkeypatch):  # noqa: F811
    monkeypatch.setattr(repos, "untrusted", lambda *a: True)
    assert plainchat.new(conn, "안녕", [], repo=repos.NO_REPO, nonce="n1")["ok"] and ran == ["w1"]
    repos.launchable(conn, repos.NO_REPO)


def test_관제소_PC_가_세션을_받으면_지금과_같다(conn, two, trust, monkeypatch):  # noqa: F811
    for tags in (NONE, "repo:aa,조수", "repo:aa," + tracker.COORD_TAG):
        assert sessguard.launch_spot(conn, issue(conn, tags)) == ("", "", "")
    assert dispatch.launch_place_open() == (config.NEUTRAL_DIR, "") and not pcpick.hub_only(conn)
    trust.clear()
    with pytest.raises(repos.NoLaunchRepo, match="저장소 없는 세션은 관제소 PC 에서만 뜬다") as e:
        repos.launch_path(conn, repos.NO_REPO, executor_id="w1")
    assert not isinstance(e.value, repos.FarUnready)


def test_다른_PC_가_없으면_SQL_이_없다(conn, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(pcs, "rows", None)
    conn.set_trace_callback(said.append)
    assert not pcpick.hub_only(conn) and dispatch.launch_place_open() == (config.NEUTRAL_DIR, "") and said == []
    conn.set_trace_callback(None)


# ── 배치 ────────────────────────────────────────────────────────────────────

def test_자리가_관제소인_세션_배치가_세션_PC_로_간다(conn, alone):  # noqa: F811
    assert batch._session_place(repos.NO_REPO, False) == (config.NEUTRAL_DIR, "w1", None)
    assert batch._session_place("aa", False)[1:] == ("w1", None)
    full(conn)
    conn.commit()
    assert batch._session_place("aa", False)[1:] == ("w1", None)          # 자리는 안 센다
    assert dispatch.launch_place_open(kind="oneshot") == (config.NEUTRAL_DIR, "")


def test_받을_PC_가_없으면_그_회차를_까닭과_함께_건너뛴다(conn, alone, trust):  # noqa: F811
    trust.update(w1=False, w2=False)
    ok, line, burn = batch._session_place(repos.NO_REPO, False)[2]
    assert ok is None and line.startswith(batch.FAR_SKIP + "w2 에 갖출 것이 모자라") and burn
    mirror_off(conn)
    ok, line, _burn = batch._session_place("aa", False)[2]
    assert ok is None and line.startswith(batch.FAR_SKIP) and "빼 두어" in line


@pytest.fixture
def roads(monkeypatch):
    """부탁의 길만 닫힌 PC 들. 다리는 이어져 있다."""
    shut = set()
    real = sessguard.away_why
    monkeypatch.setattr(sessguard, "away_why", lambda pc: f"{pc} 가 코드를 맞추는 중이다" if pc in shut else real(pc))
    monkeypatch.setattr(batch, "_road_shut", lambda pc: pc in shut)
    return shut


@pytest.mark.parametrize("repo", [repos.NO_REPO, "aa"])
def test_부탁의_길만_잠깐_닫혔으면_그_회차를_안_잃는다(conn, alone, roads, trust, ready, repo):  # noqa: F811
    def burn():
        ok, line, spent = batch._session_place(repo, False)[2]
        assert ok is None and line.startswith(batch.FAR_SKIP)
        return spent
    roads.update(("w1", "w2"))
    assert burn() is False
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", time.time())
    assert burn() is False                      # w2 는 길만 열리면 받는다
    trust["w2"] = False
    ready.discard("w2")
    assert burn() is True                       # 길이 열려도 빼 둔 w1 과 덜 갖춘 w2 뿐이다
    trust["w2"] = True
    ready.add("w2")
    pcs.set_off(conn, "w2", pcs.OFF_UNTIL_ON, "나", time.time())
    assert burn() is True


def mirror_off(c):
    for pc in ("w1", "w2"):
        pcs.set_off(c, pc, pcs.OFF_UNTIL_ON, "나", time.time())
    c.commit()


# ── 조정자 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def asked(monkeypatch):
    """조정자를 띄운 인자들. `asked.boom` 이 있으면 그것을 던진다."""
    class Got(list):
        boom = None
    got = Got()

    def run(prompt, seq, **k):
        got.append(k)
        if got.boom:
            raise got.boom
        return "이름", 0, f"backgrounded · {A[:8]} · 이름"
    monkeypatch.setattr(dispatch, "run_claude", run)
    monkeypatch.setattr(dispatch, "until_seen", lambda pc, bg: A)
    return got


def steer(c):
    return coord._launch_new(c, issue(c, "repo:aa," + tracker.COORD_TAG), who="나", text="", model="", effort="", gen=1, why="칸이 비었다", run=None, registry=None)


def test_조정자는_세션_PC_에서_뜨고_칸과_행에_그_PC_가_적힌다(conn, alone, asked):  # noqa: F811
    ok, line = steer(conn)
    assert ok, line
    assert asked[0]["pc"] == "w1" and asked[0]["tie"]["coord"] == 1
    slot, row = tracker.coord_slot(conn), conn.execute("SELECT pc, claude_sid FROM issue_session").fetchone()
    assert (slot["sid"], slot["gen"], *row) == (A, 1, "w1", A)


def test_떴는지_모르는_조정자를_두_번_안_띄우고_정산이_칸에_앉힌다(conn, alone, asked):  # noqa: F811
    asked.boom = errand.Unsure("launch", 5, "답이 없다")
    ok, line = steer(conn)
    assert not ok and line.startswith(launchgate.HELD_HEAD) and tracker.coord_slot(conn) is None
    iid = conn.execute("SELECT MAX(id) FROM issue").fetchone()[0]
    payload = {"pc": "w1", "tie": {"coord": 1, "coord_issue": iid}, "display": "1세대"}
    conn.execute("INSERT INTO work(kind, payload, state, created, updated, executor_id) VALUES ('launch', ?, 'uncertain', '2026-12-27T10:00:00', '2026-12-27T10:00:00', 'local')", (json.dumps(payload),))
    ok, line = steer(conn)
    assert not ok and "아직 모른다" in line and len(asked) == 1
    for _ in range(2):
        coord.bind_settled(conn, {"payload": payload}, {"id8": A[:8], "pc": "w1", "via": "이름"})
    assert tracker.coord_slot(conn)["bg_id"] == A[:8] and conn.execute("SELECT COUNT(*), MAX(pc) FROM issue_session WHERE issue_id=?", (iid,)).fetchone()[:] == (1, "w1")


def test_관제소_PC_에서_끝난_조정자는_깨우지_않고_세션_PC_에_새_세대를_띄운다(conn, alone, asked, monkeypatch):  # noqa: F811
    iid, woke = hub_ran(conn, "repo:aa," + tracker.COORD_TAG), []
    tracker.coord_slot_set(conn, C, C[:8], 3)
    conn.execute("UPDATE coord_slot SET since='2026-12-24T10:00:00'")
    conn.commit()
    ended = {"id": C[:8], "sid": C, "cwd": "/usr", "state": "stopped"}

    def call():
        return coord.call(conn, iid, who="나", text="봐 달라", agents_all=lambda: [ended], resume=lambda *a, **k: woke.append(a) or (True, C))
    monkeypatch.setattr(coord.sessionchat, "waking", lambda sid: True)
    call()
    assert asked == []                                      # 깨우는 중이면 곧 산 조정자다 — 둘을 안 띄운다
    woke.clear()
    monkeypatch.setattr(coord.sessionchat, "waking", lambda sid: False)
    coord.sessionchat._release_wake(C, False)
    ok, line = call()
    assert ok and woke == [] and asked[-1]["pc"] == "w1", line
    assert tracker.coord_slot(conn)["gen"] == 4


def test_관제소_PC_가_세션을_받으면_조정자의_발사는_그대로다(conn, two, asked):  # noqa: F811
    assert steer(conn)[0] and not {"pc", "tie"} & asked[0].keys()


# ── 갖출 것 ─────────────────────────────────────────────────────────────────

def test_중립_작업_폴더의_신뢰는_관제소_PC_가_세션을_안_받을_때만_말하고_PC_는_안_막는다():
    said = {"path": config.NEUTRAL_DIR, "trust": False}
    assert "neutral" not in judge({"neutral": said})[0]
    item = judge({"neutral": said}, hub={"only": True})[0]["neutral"]
    assert item["level"] == "notice" and item["cmd"].startswith("mkdir -p ") and item["on"] == "w1"
    assert "모른다" in judge(hub={"only": True})[0]["neutral"]["text"]                  # 옛 코드의 답
    assert "neutral" not in judge({"neutral": {**said, "trust": True}}, hub={"only": True})[0]


@pytest.mark.parametrize("trust, takes, due", [(True, (True, ""), False), (False, (False, "중립 작업 폴더의 신뢰가 없다"), True), (None, (False, "중립 작업 폴더의 신뢰를 아직 모른다"), True)])
def test_본_기록이_신뢰를_들고_없으면_곧_다시_본다(home, trust, takes, due):  # noqa: F811
    got = {"at": time.time() - 200, "ssh": "me@w1", "link": pcready._stamp("w1"), "placed": None, "running": 0, "front": [], "back": [], "repos": {}, "ok": True,
           "neutral": {"path": config.NEUTRAL_DIR, "trust": trust, "ask": True}}
    pcready._write(pcready._file("w1"), json.dumps(got).encode())
    assert pcready.neutral("w1") is trust and pcready.takes("w1", repos.NO_REPO) == takes and pcready.due(ROW) is due
    pcready._write(pcready._file("w1"), json.dumps({**got, "at": time.time() - 9 * 86400}).encode())
    assert pcready.neutral("w1") is None


def test_기록을_쓰는_길은_운영_자리를_거절한다():
    with pytest.raises(wdhome.LiveStateInTest):
        pcready._write(pcready._file("w1"), b"{}")
    with pytest.raises(wdhome.LiveStateInTest):
        pcready._dev_lock("aa")


def test_작업자가_중립_작업_폴더를_만들고_띄운다(monkeypatch):
    seen = []

    class Claude:
        @staticmethod
        def start(**kw):
            seen.append(os.path.isdir(config.NEUTRAL_DIR))
            return "이름", 0, "", A[:8]
    monkeypatch.setattr(driver, "get", lambda name: Claude)
    args = {"prompt": "안녕", "seq": "1", "cwd": config.NEUTRAL_DIR, "model": None, "once": False, "display": "", "effort": None, "skip_perms": True, "perm_mode": None}
    assert errand._launch(args)[0] == "done" and seen == [True]
