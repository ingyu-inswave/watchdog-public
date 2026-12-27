"""이슈 #20676 판 7 task 4 — 작업자 빼기. 걸음마다 죽어도 이어서 끝나나, 도는 것을 두고 거두지 않나, 뺀 뒤에 그 PC 의 이슈가 갇히지 않나.

다리와 거울은 `test_far_launch` 의 것이다. 집 옮기기(`repohome`)와 다리 거두기(`pclink.drop`)는 저마다 제 시험이 있어 여기서는 한 일만 적는 대역이다."""
import contextlib
import datetime
import json
import os
import subprocess
import time

import pytest

import batch
import config
import dispatch
import errand
import farside
import gather
import issues
import merge_worker
import mirror
import owner
import pcleave
import pclink
import pcpick
import pcready
import pcs
import repohome
import repos
import sessguard
import tracker
import work
from test_far_acts import GOOD, RESUME, wd  # noqa: F401 — 픽스처
from test_far_rounds import decide, reply
from test_far_launch import conn, local, new, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, far_row, here, issue  # noqa: F401 — 픽스처
from test_pcpick import NOW, PC, alive, auto, mine, ready, two  # noqa: F401 — 픽스처


class Kill(BaseException):
    """프로세스가 거기서 죽었다."""


@pytest.fixture
def site(conn, two, monkeypatch):  # noqa: F811
    """걸음이 부르는 바깥 일의 대역. `site.did` 에 한 일이 차례대로 선다."""
    class Site:
        did, stuck, refuse, left, pulls = [], [], {}, "", {}
        roads = two
    s = Site()
    for road in two.values():                               # 계정 플러그인이 없는 PC
        road.say = lambda name, args: ("refused", {"code": "refused", "reason": "플러그인이 꺼져 있다"}) if name == "acct" else ("done", GOOD[name])
    s.did, s.stuck, s.refuse, s.pulls, s.hands = [], [], {}, {}, []      # `hands` 는 `drop` 을 부를 때마다 그 PC 를 안 건드리게 했나

    def change(c, key, pc):
        if pc in s.refuse:
            raise repohome.Refused(s.refuse[pc])
        s.did.append(("home", key, pc))
        repos.set_home(c, key, "" if pc == "hub" else pc)

    def drop(name, target="", *, by_hand=False):
        if by_hand and owner.PERMIT in s.left:
            s.left = ""
        assert pcs.get(conn, name)["jobs"] == "run", "행이 「세션까지」인 채 거두면 다음 점검이 다리를 다시 놓는다"
        s.did.append(("drop", name, target))
        s.hands.append(by_hand)
        if name in s.roads:
            s.roads.pop(name).shut()
        mirror.forget(name)
        return s.left

    def pull(key, pc, branch=None, **kw):
        s.did.append(("pull", key, pc))
        if key in s.pulls:
            raise s.pulls[key]
        return {}
    monkeypatch.setattr(repohome, "show", lambda c, key: {"stuck": list(s.stuck)})
    monkeypatch.setattr(repohome, "change", change)
    monkeypatch.setattr(gather, "pull", pull)
    monkeypatch.setattr(pclink, "drop", drop)
    monkeypatch.setattr(pclink, "tend", lambda *a: None)
    return s


def key(c):
    return c.execute("SELECT key FROM repo ORDER BY rowid").fetchone()[0]


def at_home(c, pc="w1"):
    repos.set_home(c, key(c), pc)
    return key(c)


def leave(c, name="w1", **kw):
    pcleave.start(c, name, by="나", now=NOW, **kw)


def row(c, name="w1"):
    return pcs.get(c, name)


def why(c, name="w1"):
    got = pcleave.read(row(c, name))
    return got["step"], got["why"]


def seen(c, name="w1"):
    return pcleave.view(c, row(c, name))


def states(v):
    return {s["key"]: s["state"] for s in v["steps"]}


def queue(c, state="approved", pc="w1"):
    c.execute("INSERT INTO merge_request(issue_id, repo, branch, base, state, pc, created, updated) VALUES (1,?,'b','main',?,?,'','')", (key(c), state, pc))
    c.commit()


# ── 다 거둔다 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("delete", [False, True])
def test_한가한_작업자는_한_번에_빠진다(conn, site, delete):  # noqa: F811
    k = at_home(conn)
    pcready._write(pcready._file("w1"), b"{}")
    pcready._write(pcready._file("w1", "login"), b"{}")
    leave(conn, delete=delete)
    pcleave.go()
    assert [d[0] for d in site.did if d[1:2] != ("w2",)][:1] == ["home"] and site.did[-1] == ("drop", "w1", "me@w1")
    assert ("pull", k, "w1") in site.did and repos.get(conn, k)["home"] == "w2", "다른 세션 PC 가 먼저 받는다"
    assert (row(conn) is None) is delete
    if not delete:
        assert (row(conn)["jobs"], row(conn)["session_slots"], row(conn)["leaving"]) == ("run", 0, "")
    assert not pcready.logged_in("w1") and [x["pc"] for x in pcleave.logins_left(conn)] == ["w1"]
    assert pcleave.login_gone(conn, "w1") and pcleave.logins_left(conn) == [] and not pcleave.login_gone(conn, "w1")


def test_로그인이_남은_것은_같은_PC_를_다시_더하면_걷힌다(conn, site):  # noqa: F811
    pcready._write(pcready._file("w1", "login"), b"{}")
    leave(conn)
    pcleave.go()
    hand = pcleave.logins_left(conn)[0]["hand"]
    assert hand["cmd"] == "claude auth logout" and hand["ssh"].startswith("ssh -t me@w1 ") and "따로 쓰는" in hand["note"]
    form = {**{k: str(v) for k, v in PC.items()}, "name": "w1", "ssh": "me@other"}
    assert pcs._dispatch("update", form, "나", NOW)[0] == 200 and len(pcleave.logins_left(conn)) == 1, "다른 PC 의 것이다"
    pcs.update(conn, "w1", {**PC, "name": "w1", "ssh": "me@w1", "jobs": "run", "session_slots": 0}, NOW)
    assert pcs._dispatch("update", {**form, "ssh": "me@w1"}, "나", NOW)[0] == 200 and pcleave.logins_left(conn) == []


# ── 기다린다 ────────────────────────────────────────────────────────────────

def test_도는_세션이_끝나야_거둔다(conn, site):  # noqa: F811
    new(conn, A, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    alive("w1", far_row(A), far_row(B, kind="interactive"))
    leave(conn)
    pcleave.go()
    v = seen(conn)
    assert site.did == [] and row(conn)["jobs"] == "session" and why(conn) == ("sessions", "1개가 끝나기를 기다린다")
    assert states(v) == {"block": "ok", "sessions": "now", "homes": "wait", "login": "wait", "link": "wait"} and v["n"] == 2
    assert [x["bg"] for x in v["live"]] == [A[:8]] and v["live"][0]["issue"] and v["terms"] == 1
    assert v["can"] == {"cancel": True, "force": False, "move": True, "permit_gone": False} and "돌고 있다" in v["no_force"]
    alive("w1")
    pcleave.go()
    assert site.did[-1][0] == "drop" and row(conn)["leaving"] == ""


def test_조각과_대화의_제목은_PC_의_화면에_안_선다(conn, site):  # noqa: F811
    idea = tracker.create(conn, "머릿속 조각", kind="idea")
    tracker.add_session(conn, idea, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    alive("w1", far_row(A, name="세션 이름"))
    leave(conn)
    assert [(x["issue"], x["title"]) for x in seen(conn)["live"]] == [(None, "세션 이름")]


def test_방금_띄워_아직_안_보이는_세션과_떴는지_모르는_것도_기다린다(conn, site):  # noqa: F811
    tracker.add_session(conn, new(conn), "t", claude_sid=A, bg_id=A[:8], pc="w1")
    leave(conn)
    pcleave.go()
    assert why(conn) == ("sessions", "방금 띄운 1개가 떴는지 기다린다") and site.did == []


def test_머지_요청이_그_PC_의_브랜치를_쓰는_동안_안_끊는다(conn, site):  # noqa: F811
    queue(conn)
    leave(conn)
    pcleave.go()
    assert why(conn)[0] == "homes" and "머지 요청 1 이" in why(conn)[1] and ("drop", "w1", "me@w1") not in site.did
    conn.execute("UPDATE merge_request SET state='merged'")
    conn.commit()
    pcleave.go()
    assert site.did[-1] == ("drop", "w1", "me@w1")


def test_마지막_커밋을_못_받으면_안_끊는다(conn, site):  # noqa: F811
    site.pulls[key(conn)] = farside.Failed("다른 프로세스가 받는 중이다")
    leave(conn)
    pcleave.go()
    assert why(conn)[0] == "homes" and "마지막 커밋을 못 받았다" in why(conn)[1] and row(conn)["jobs"] == "session"
    v = seen(conn)
    assert (v["n"], states(v)["login"], v["steps"][2]["text"]) == (3, "wait", why(conn)[1]) and "관제소가 거둔다" in v["steps"][3]["text"] and v["can"]["cancel"]
    site.pulls[key(conn)] = farside.Gone("없다")
    pcleave.go()
    assert row(conn)["jobs"] == "run"


# ── 저장소의 집 ─────────────────────────────────────────────────────────────

def test_집은_다른_세션_PC_로_가고_아무도_못_받으면_관제소_PC_로_간다(conn, site, ready):  # noqa: F811
    k = at_home(conn)
    site.refuse["w2"] = "w2 에 커밋 안 한 것이 있다"
    leave(conn)
    pcleave.go()
    assert ("home", k, "hub") in site.did and repos.get(conn, k)["home"] == ""


def test_집이_갈_곳이_없으면_까닭을_대고_기다린다(conn, site):  # noqa: F811
    k = at_home(conn)
    site.refuse.update(w2="w2 에서는 못 한다", hub="관제소 PC 에 저장소가 없다")
    leave(conn)
    pcleave.go()
    assert why(conn)[0] == "homes" and "w2 에서는 못 한다 / 관제소 PC 에 저장소가 없다" in why(conn)[1]
    assert repos.get(conn, k)["home"] == "w1" and row(conn)["jobs"] == "session"
    v = seen(conn)
    assert v["n"] == 3 and v["homes"] == [(k, "")] and v["steps"][2]["text"] == why(conn)[1]


def test_머지가_도는_집은_아무_데도_안_묻고_기다린다(conn, site):  # noqa: F811
    at_home(conn)
    site.stuck.append("머지가 도는 중이다")
    leave(conn)
    pcleave.go()
    assert why(conn) == ("homes", "머지가 도는 중이다") and site.did == []


@pytest.mark.parametrize("how", ["leaving", "off", "away", "takes"])
def test_집을_못_받을_PC_에는_안_묻는다(conn, site, ready, how):  # noqa: F811
    k = at_home(conn)
    if how == "leaving":
        alive("w2", far_row(B))
        leave(conn, "w2")
    elif how == "off":
        pcs.set_off(conn, "w2", pcs.OFF_UNTIL_ON, "나", NOW)
    elif how == "away":
        site.roads["w2"].tell(up=False)
    else:
        ready.discard("w2")
    leave(conn)
    pcleave.go()
    assert ("home", k, "hub") in site.did and ("home", k, "w2") not in site.did


# ── 걸음마다 죽는다 ─────────────────────────────────────────────────────────

def _die(monkeypatch, mod, name, after):
    """`mod.name` 을 부르는 자리(`after` 면 다 한 뒤)에서 죽는다."""
    real = getattr(mod, name)

    def fn(*a, **k):
        if after:
            real(*a, **k)
        raise Kill
    monkeypatch.setattr(mod, name, fn)
    return lambda: monkeypatch.setattr(mod, name, real)


@pytest.mark.parametrize("delete", [False, True])
@pytest.mark.parametrize("after", [False, True])
@pytest.mark.parametrize("mod,name", [(repohome, "change"), (gather, "pull"), (pcleave, "_cut"), (pclink, "drop"), (pcready, "forget"), (pcs, "running_why")])
def test_어느_걸음에서_죽어도_다음_회차가_끝낸다(conn, site, monkeypatch, mod, name, after, delete):  # noqa: F811
    if name == "running_why" and not delete:
        pytest.skip("지울 때만 본다")
    k = at_home(conn)
    leave(conn, delete=delete)
    heal = _die(monkeypatch, mod, name, after)
    with pytest.raises(Kill):
        pcleave.go()
    assert row(conn)["leaving"], "남은 일이 있다는 것을 잊지 않았다"
    cut = pcleave.read(row(conn))["cut"]
    assert bool(cut) == (name in ("drop", "forget", "running_why") or name == "_cut" and after) and (row(conn)["jobs"] == "run") == bool(cut)
    heal()
    pcleave.go()
    assert (row(conn) is None) if delete else row(conn)["leaving"] == "" and row(conn)["jobs"] == "run"
    assert repos.get(conn, k)["home"] == "w2" and sum(d[0] == "home" for d in site.did) == 1 and site.did[-1] == ("drop", "w1", "me@w1")


def test_허가를_못_거뒀으면_행이_남아_다시_거둔다(conn, site):  # noqa: F811
    site.left = "w1 에 작업 허가가 남았을 수 있다. rm -f /x/work-permit"
    leave(conn, delete=True)
    pcleave.go()
    v = seen(conn)
    assert row(conn)["jobs"] == "run" and why(conn) == ("link", site.left)
    assert v["n"] == 5 and states(v)["link"] == "bad" and v["steps"][4]["left"][1]["cmd"].endswith("/run/work-permit") and v["can"]["force"] and not v["can"]["cancel"]
    site.left = ""
    pcleave.go()
    assert row(conn) is None


def test_사람이_허가를_지웠다고_하면_더_안_묻는다(conn, site):  # noqa: F811
    leave(conn)
    with pytest.raises(pcs.Refused, match="끊은 PC 가 아니다"):
        pcleave.permit_gone(conn, "w1")
    site.left = "w1 에 작업 허가가 남았을 수 있다. rm -f /x/work-permit"
    pcleave.go()
    assert seen(conn)["can"]["permit_gone"] and seen(conn)["link_failed"] is None
    pcready._write(pclink.run_path(pclink.FAILED), b'{"at": "x", "why": "\\uae4c\\ub2ed"}')
    assert seen(conn)["link_failed"]["why"] == "까닭"
    pcleave.permit_gone(conn, "w1")
    pcleave.go()
    assert (row(conn)["jobs"], row(conn)["leaving"]) == ("run", "")


def test_그래도_빼도_이_PC_의_다리가_돌면_행을_안_지운다(conn, site):  # noqa: F811
    _lost(site, conn)
    site.left = "w1 의 다리를 못 멈췄다: 까닭"
    pcleave.force(conn, "w1", now=NOW)
    pcleave.go()
    assert row(conn) and why(conn) == ("link", site.left)


def test_지우는_행에_도는_실행이_있으면_그것이_끝난_뒤에_지운다(conn, site):  # noqa: F811
    rid = pcs.run_begin(conn, repo=key(conn), kind="t", caller="session", label="", sha="", issue_id=None, now=time.time())
    pcs.run_update(conn, rid, now=time.time(), pc="w1", state="running")
    pcleave.start(conn, "w1", delete=True, now=NOW)
    pcleave.go()
    assert why(conn) == ("row", "도는 실행이 있다 — 끝난 뒤 지운다") and row(conn)["jobs"] == "run"
    pcs.run_update(conn, rid, now=time.time(), state="done", rc=0)
    pcleave.go()
    assert row(conn) is None


# ── 취소 ────────────────────────────────────────────────────────────────────

def test_세션을_기다리는_동안_취소하면_앞과_똑같다(conn, site):  # noqa: F811
    was = row(conn)
    alive("w1", far_row(A))
    leave(conn)
    pcleave.go()
    assert pcleave.cancel(conn, "w1") == "w1 이 다시 세션을 받는다" and row(conn) == was
    alive("w1")
    pcleave.go()
    assert site.did == [] and row(conn) == was


def test_집을_옮긴_뒤_취소하면_집은_안_돌아온다고_말한다(conn, site):  # noqa: F811
    k = at_home(conn)
    leave(conn)
    site.pulls[k] = farside.Failed("바쁘다")
    pcleave.go()
    note = seen(conn)["home_note"]
    assert f"{k} 의 집은 이미 w2 로 갔고 돌아오지 않는다" in note and seen(conn)["homes"] == [(k, "w2")]
    assert note in pcleave.cancel(conn, "w1") and row(conn)["jobs"] == "session" and repos.get(conn, k)["home"] == "w2"


def test_도는_회차_사이에_취소한_것을_거두지_않는다(conn, site, monkeypatch):  # noqa: F811
    leave(conn)
    real = gather.pull
    monkeypatch.setattr(gather, "pull", lambda *a, **k: (pcleave.cancel(conn, "w1"), real(*a, **k))[1])
    pcleave.go()
    assert row(conn)["jobs"] == "session" and row(conn)["leaving"] == "" and not any(d[0] == "drop" for d in site.did)


def test_끊은_뒤에는_취소가_안_된다(conn, site):  # noqa: F811
    site.left = "남았다"
    leave(conn)
    pcleave.go()
    with pytest.raises(pcs.Refused, match="이미 거두기 시작했다"):
        pcleave.cancel(conn, "w1")


def test_마지막_물음_뒤에_뜬_세션이_있으면_안_끊는다(conn, site, monkeypatch):  # noqa: F811
    leave(conn)
    monkeypatch.setattr(pcleave, "_gather", lambda *a: alive("w1", far_row(A)) and "")
    pcleave.go()
    assert why(conn)[0] == "sessions" and row(conn)["jobs"] == "session"


def test_로그인을_거두는_명령은_세션이_끝난_뒤에만_준다(conn, site):  # noqa: F811
    leave(conn)
    alive("w1", far_row(A))
    v = seen(conn)
    assert states(v)["sessions"] == "now" and states(v)["login"] == "wait" and not v["steps"][3]["left"] and "세션이 끝난 뒤" in v["steps"][3]["text"]


# ── 닿지 않는 PC ────────────────────────────────────────────────────────────

def _lost(site, conn, *alive_rows):
    tracker.add_session(conn, new(conn), "t", claude_sid=A, bg_id=A[:8], pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    alive("w1", *alive_rows).age(600)
    site.roads["w1"].tell(state="", up=False)


def test_닿지_않으면_아무것도_안_거두고_남는_것과_명령을_말한다(conn, site):  # noqa: F811
    _lost(site, conn)
    leave(conn)
    pcleave.go()
    v = seen(conn)
    assert site.did == [] and row(conn)["jobs"] == "session" and v["lost"] and "다시 닿으면 이어서" in v["why"]
    assert [[i["key"] for i in s["left"]] for s in v["steps"] if s["left"]] == [["login"], ["stop", "permit", "owner"]] and v["can"] == {"cancel": True, "force": True, "move": False, "permit_gone": False}
    site.roads["w1"].tell()
    alive("w1")
    pcleave.go()
    assert row(conn)["jobs"] == "run"


def test_그래도_뺀다_는_등록만_지우고_이슈가_갇히지_않는다(conn, site, local):  # noqa: F811
    _lost(site, conn, far_row(A))
    iid = conn.execute("SELECT issue_id FROM issue_session").fetchone()[0]
    site.left = "w1 에 작업 허가가 남았을 수 있다. rm -f /x/work-permit"
    leave(conn)
    pcleave.force(conn, "w1", now=NOW)
    pcleave.go()
    assert row(conn) is None and site.did == [("drop", "w1", "me@w1")] and site.hands == [True] and tracker.pcs_left(conn) == {}
    assert auto(conn, iid)[0].endswith(sessguard.UNLISTED_TAIL), "거기서 아직 돌 수 있어 저절로는 안 띄운다"
    with tracker.hand_press(preview=True):
        assert sessguard.launch_pc(conn, iid) == "w2" == dispatch.launch_place(conn, iid)[1]


def _held(c, state="failed", rid=1):
    """`w1` 의 브랜치로 진 요청과 그 수리의 보류 줄."""
    queue(c, state)
    c.execute("UPDATE merge_request SET created=?, updated=? WHERE id=?", (tracker._now(), tracker._now(), rid))
    c.commit()
    r = dict(c.execute("SELECT * FROM merge_request WHERE id=?", (rid,)).fetchone())
    if state == "failed":
        merge_worker._hold_repair(c, r, "머지 충돌", "w1 이 정리하는 중", merge_worker.HELD_AWAY_TAIL)


def _logs(c, iid=1):
    return [x["text"] for x in tracker.logs(c, iid) if x["text"].startswith("[PC 빼기]")]


@pytest.mark.parametrize("die", [False, True])
def test_뺀_PC_에서_뜰_머지_수리는_사람에게_한_번_넘긴다(conn, site, told, monkeypatch, die):  # noqa: F811
    new(conn)
    _held(conn)
    leave(conn, delete=True)
    if die:
        heal = _die(monkeypatch, pcs, "running_why", False)
        with pytest.raises(Kill):
            pcleave.go()
        heal()
    pcleave.go()
    assert row(conn) is None and len(_logs(conn)) == 1 and "저절로 안 뜬다" in _logs(conn)[0] and "refs/pc/w1/heads/b" in _logs(conn)[0]
    assert [t for t, _b in told] == ["뺀 PC 의 머지: #1 b"]


def test_이미_다시_띄운_수리와_닫은_이슈는_안_넘긴다(conn, site, told):  # noqa: F811
    new(conn)
    _held(conn)
    tracker.add_log(conn, 1, "[머지 수리 재개] b (큐 1) — 다시")
    assert pcleave.stranded(conn, "w1") == []
    queue(conn, "merged")
    leave(conn)
    pcleave.go()
    assert row(conn)["leaving"] == "" and _logs(conn) == [] and told == []


def test_그래도_뺄_때_남는_머지_요청을_말하고_사람에게_넘긴다(conn, site, told):  # noqa: F811
    _lost(site, conn)
    _held(conn, "approved")
    assert "#1 b 의 머지 요청(큐 1)" in pcleave.force(conn, "w1", now=NOW)
    pcleave.go()
    assert row(conn) is None and "머지 큐에서 취소하고" in _logs(conn)[0] and len(told) == 1


def test_집인_PC_는_그래도_빼지_못한다(conn, site):  # noqa: F811
    _lost(site, conn)
    k = at_home(conn)
    with pytest.raises(pcs.Refused, match=f"{k} 의 집이 w1 에 있다"):
        pcleave.force(conn, "w1", now=NOW)
    leave(conn)
    assert "집이 w1 에 있다" in seen(conn)["no_force"] and not seen(conn)["can"]["force"] and pcleave.read(row(conn))["force"] is False


def test_도는_것이_보이면_그래도_빼지_못한다(conn, site):  # noqa: F811
    alive("w1", far_row(A))
    with pytest.raises(pcs.Refused, match="세션 1개가 돌고 있다"):
        pcleave.force(conn, "w1", now=NOW)


def test_산_목록이_새것이고_세션이_보이면_부탁의_길이_닫혀도_그래도_빼지_못한다(conn, site):  # noqa: F811
    alive("w1", far_row(A))
    site.roads["w1"].tell(state="", up=False)
    assert sessguard.away_why("w1") and not mirror.live("w1").lost
    with pytest.raises(pcs.Refused, match="세션 1개가 돌고 있다"):
        pcleave.force(conn, "w1", now=NOW)
    leave(conn)
    assert "돌고 있다" in seen(conn)["no_force"] and not seen(conn)["can"]["force"]
    alive("w1", far_row(A)).age(600)                # 산 목록도 끊겼다
    pcleave.force(conn, "w1", now=NOW)
    alive("w1", far_row(A))                         # 거두기 바로 앞에 돌아왔다
    pcleave.go()
    assert row(conn)["jobs"] == "session" and site.did == [] and "돌고 있다" in why(conn)[1]


def test_거둔_뒤에_그래도_빼기를_골라도_그_PC_를_안_건드린다(conn, site):  # noqa: F811
    site.left = "w1 에 작업 허가가 남았을 수 있다. rm -f /x/work-permit"
    leave(conn)
    pcleave.go()
    assert site.hands == [False]
    pcleave.force(conn, "w1", now=NOW)
    pcleave.go()
    assert row(conn) is None and site.hands == [False, True]


def test_그래도_뺀_뒤에_남은_허가를_말하고_세션을_먼저_끄라고_한다(conn, site):  # noqa: F811
    _lost(site, conn, far_row(A))
    pcleave.force(conn, "w1", now=NOW)
    pcleave.go()
    left = pcleave.logins_left(conn)[0]
    assert [i["key"] for i in left["more"]] == ["stop", "permit", "owner"] and "claude stop" in left["more"][0]["cmd"] and left["more"][0]["ssh"].startswith("ssh -t me@w1 ")
    assert "먼저" in left["more"][1]["note"]
    leave(conn, "w2")
    pcready._write(pcready._file("w2", "login"), b"{}")
    pcleave.go()
    assert [i["key"] for i in pcleave.logins_left(conn)[1]["more"]] == ["owner"], "다 거둔 PC 에는 허가가 없고, 작업자로 적힌 것은 빼기 앞의 글처럼 남는다"


@pytest.mark.parametrize("forced", [False, True])
def test_남는_것에_누구의_작업자인가를_적은_파일이_선다(conn, site, forced):  # noqa: F811
    """지우라는 말이 아니다: 그대로 두어도 되고, 혼자 쓸 때만 세션을 끈 뒤 지운다."""
    if forced:
        _lost(site, conn)
    text = "\n".join(pcleave.plan(conn, "w1", forced=forced))
    assert "이 관제소의 작업자로 적힌 채 남는다" in text and "그대로 두어도 된다" in text and "rm -f ~/.watchdog/owner.json" in text and "배경 세션을 끈 뒤" in text


def test_끄는_명령은_배경_세션만_멈춘다(tmp_path):
    d = tmp_path / "bin"
    d.mkdir()
    (d / "claude").write_text(f"""#!/bin/sh
[ "$1" = agents ] && echo '[{{"id": "{A[:8]}", "kind": "bg"}}, {{"kind": "interactive", "pid": 3}}, {{"id": "{B[:8]}"}}]' || echo "$@" >> {tmp_path}/did
""")
    (d / "claude").chmod(0o755)
    cmd = pcleave._by_hand("w1", "me@w1")["stop"]["cmd"]
    p = subprocess.run(["bash", "-c", cmd], env={**os.environ, "PATH": f"{d}:{os.environ['PATH']}"}, capture_output=True, text=True)
    assert (p.returncode, p.stderr) == (0, "") and (tmp_path / "did").read_text() == f"stop {A[:8]}\nstop {B[:8]}\n"


def test_그래도_빼기를_고른_뒤에도_끊기_전이면_취소가_된다(conn, site):  # noqa: F811
    was = row(conn)
    _lost(site, conn)
    pcleave.force(conn, "w1", now=NOW)
    pcleave.cancel(conn, "w1")
    pcleave.go()
    assert row(conn) == was and site.did == []


def test_그래도_빼는_회차가_끊는_순간_닿으면_물러서고_다음이_마지막_커밋을_받는다(conn, site, monkeypatch):  # noqa: F811
    _lost(site, conn)
    leave(conn)
    pcleave.force(conn, "w1", by="나", now=NOW)
    real = pcleave._force_stuck

    def back(c, name):                          # `_cut` 바로 앞에 돌아왔다
        got = real(c, name)
        monkeypatch.setattr(sessguard, "away_why", lambda pc: "")
        alive("w1")
        return got
    monkeypatch.setattr(pcleave, "_force_stuck", back)
    pcleave.go()
    assert row(conn)["jobs"] == "session" and site.did == [] and "다시 닿는다" in why(conn)[1]
    pcleave.go()
    assert [d[0] for d in site.did] == ["pull", "drop"] and site.hands == [False], "보통 걸음이다"


def test_세션을_맡은_적이_없는_PC_는_닿지_않아도_빠진다(conn, site):  # noqa: F811
    pcs.add(conn, {**PC, "name": "w3", "ssh": "me@w3"}, NOW)
    site.left = "w3 에 작업 허가가 남았을 수 있다. rm -f /x/work-permit"
    leave(conn, "w3")
    pcleave.go()
    assert (row(conn, "w3")["jobs"], row(conn, "w3")["leaving"]) == ("run", "") and pcleave.logins_left(conn) == []


# ── 그동안과 그 뒤의 발사 ───────────────────────────────────────────────────

def test_빼는_중인_PC_에는_새_회차도_고른_것도_안_뜬다(conn, site, local):  # noqa: F811
    iid = new(conn, A, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    assert auto(conn, iid) == ("", "w1")
    leave(conn)
    hold = "w1 이 세션을 정리하는 중이라 기다린다"
    assert auto(conn, iid) == (hold, hold) and sessguard.waits(hold)
    with tracker.hand_press(preview=True):
        assert sessguard.far_block(conn, iid) == hold and sessguard.launch_spots(conn, [iid])[iid][1].why == hold
        with pytest.raises(repos.FarUnready, match="정리하는 중"):
            dispatch.launch_place(conn, new(conn), pc="w1")
    assert sessguard.launch_pc(conn, new(conn)) == "w2"
    shown = {v: why for v, _name, why in issues.launch_pcs(conn, new(conn)).opts}
    assert shown["w1"] == hold and not shown["w2"]           # 고르는 자리도 같은 까닭으로 잠근다
    alive("w1", far_row(A))                     # 산 세션이 있으면 그것을 잇는 인계다
    assert sessguard.leaving_hold(conn, iid, "w1") == ""


@pytest.fixture
def says(site):
    """두 작업자가 띄우기와 이어 띄우기에 됐다고 답한다. `says` 는 받는 순간에 부를 함수를 든다."""
    at = []

    def say(name, args):
        for fn in at:
            fn()
        return "done", {"rc": 0, "out": f"backgrounded · {B[:8]} · 이름", "id8": B[:8], "via": "이름", "ok": True, "stray": ""}
    for r in site.roads.values():
        r.say = say
    return at


def _launch(iid, pc="w1"):
    return dispatch.run_claude("p", f"i{iid}" if iid else "chat", cwd="~", issue_id=iid, pc=pc, tie={})


def _old(c):
    iid = new(c, A, pc="w1")
    c.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    c.commit()
    return iid


@pytest.mark.parametrize("issue", [True, False])
def test_자리를_고른_뒤에_빼기가_끊었으면_안_띄운다(conn, site, local, says, monkeypatch, issue):  # noqa: F811
    iid = new(conn) if issue else None
    road, got, real = site.roads["w1"], [], pclink.drop

    def drop(name, target="", **kw):            # 다리는 아직 산다
        got.append(_launch(iid))
        return real(name, target, **kw)
    monkeypatch.setattr(pclink, "drop", drop)
    leave(conn)
    pcleave.go()
    assert got[0][1] == 2 and isinstance(got[0], dispatch.PutOff) and "세션을 받는 PC 로 등록돼 있지 않다" in got[0][2]
    assert [n for n, _a in road.did if n == "launch"] == [] and row(conn)["jobs"] == "run"


@pytest.mark.parametrize("issue", [True, False])
def test_보낸_띄우기가_끝나기_앞에는_안_끊는다(conn, site, local, says, issue):  # noqa: F811
    """띄우기의 행이 먼저 섰으면 빼기가 그것을 센다. 이슈 없는 대화도 같다."""
    iid, seen_ = new(conn) if issue else None, []

    def during():                               # 다리의 스레드다
        with contextlib.closing(tracker.connect()) as c:
            leave(c)
            pcleave.go()
            seen_.append((why(c), row(c)["jobs"]))
    says.append(during)
    assert _launch(iid)[1] == 0
    assert seen_ == [(("sessions", "방금 띄운 1개가 떴는지 기다린다"), "session")] and site.did == []


def test_빼는_중인_PC_에는_고른_뒤에도_안_보내고_산_세션의_인계만_보낸다(conn, site, local, says):  # noqa: F811
    iid = _old(conn)
    leave(conn)
    assert isinstance(got := _launch(iid), dispatch.PutOff) and "정리하는 중이라 기다린다" in got[2]
    assert isinstance(got := RESUME(A, "p", "/srv/a"), dispatch.Shut) and "정리하는 중이라 기다린다" in got[1]
    assert site.roads["w1"].did == []
    alive("w1", far_row(A))
    assert _launch(iid)[1] == 0 and [n for n, _a in site.roads["w1"].did if n == "launch"] == ["launch"]


def test_값에_PC_를_못_적은_이어_띄우기도_끊기_앞에_보인다(conn, site, local, says, monkeypatch):  # noqa: F811
    _old(conn)
    monkeypatch.setattr(dispatch, "_to", lambda **kw: {})           # 적을 때 PC 를 못 읽었다
    seen_ = []

    def during():
        with contextlib.closing(tracker.connect()) as c:
            leave(c)
            pcleave.go()
            seen_.append(why(c)[1])
    says.append(during)
    got = RESUME(A, "p", "/srv/a")
    assert got[0], got
    assert seen_ == ["방금 띄운 1개가 떴는지 기다린다"]
    p = json.loads(conn.execute("SELECT payload FROM work WHERE kind='resume'").fetchone()[0])
    assert p["pc"] == "w1" and p["ask"]


def _aged(c, sec, *cells):
    """일의 때를 `sec` 초 앞으로 — 끝난 지 오래거나(`updated`) 오래 걸린(`created`) 일이다."""
    t = datetime.datetime.now() - datetime.timedelta(seconds=sec)
    c.execute("UPDATE work SET " + ", ".join(f"{x}=?" for x in cells), (t.isoformat(timespec="seconds"),) * len(cells))
    c.commit()


@pytest.mark.parametrize("issue", [True, False])
def test_끝난_띄우기가_다음_기록에_서기_앞에는_안_끊는다(conn, site, local, says, monkeypatch, issue):  # noqa: F811
    iid, real, seen_ = new(conn) if issue else None, work._record_own_conn, []

    def rec(r, state, result):                  # 끝은 커밋됐고 발사 원장은 아직이다
        if r["kind"] in ("launch", "session"):
            with contextlib.closing(tracker.connect()) as c:
                leave(c)
                pcleave.go()
                seen_.append((why(c)[1], row(c)["jobs"]))
        return real(r, state, result)
    monkeypatch.setattr(work, "_record_own_conn", rec)
    assert _launch(iid)[1] == 0
    assert seen_ == [("방금 띄운 1개가 떴는지 기다린다", "session")] and site.did == []


def test_오래_걸린_이어_띄우기도_산_목록에_보일_때까지_센다(conn, site, local, says):  # noqa: F811
    _old(conn)
    conn.execute("INSERT INTO bg_launch(bg_id, at, via, driver, pc) VALUES (?,'2026-12-01T09:00:00','','','w1')", (A[:8],))
    conn.commit()
    site.roads["w1"].say = lambda name, args: ("done", {"ok": True, "out": "woke", "id8": A[:8], "stray": ""})
    assert RESUME(A, "p", "/srv/a")[0]
    _aged(conn, 17, "created")
    leave(conn)
    pcleave.go()
    assert why(conn) == ("sessions", "방금 띄운 1개가 떴는지 기다린다") and site.did == []
    alive("w1", far_row(A))
    pcleave.go()
    assert why(conn) == ("sessions", "1개가 끝나기를 기다린다"), "보이면 산 것으로만 센다"
    alive("w1")
    _aged(conn, sessguard.SEEN_SEC + 2, "created", "updated")
    pcleave.go()
    assert row(conn)["jobs"] == "run", "끝내 안 보인 것이 빼기를 붙들지 않는다"


def test_진_이어_띄우기가_남긴_딴_세션도_센다(conn, site, local, says):  # noqa: F811
    _old(conn)
    site.roads["w1"].say = lambda name, args: ("failed", {"ok": False, "out": "딴 세션이 떴다", "id8": "", "stray": B[:8]})
    assert not RESUME(A, "p", "/srv/a")[0]
    conn.execute("DELETE FROM bg_launch")
    conn.commit()
    assert [x[1] for x in tracker.spawning_on(conn, "w1", "2026-01-01T00:00:00")] == [B[:8]]
    leave(conn)
    pcleave.go()
    assert why(conn) == ("sessions", "방금 띄운 1개가 떴는지 기다린다")


@pytest.mark.parametrize("gone", [False, True])
def test_회차가_안_선_띄우기는_정산이_끝낼_때까지_세고_지운_이슈의_것은_놓는다(conn, site, local, says, gone):  # noqa: F811
    iid = new(conn)
    assert _launch(iid)[1] == 0
    _aged(conn, 40, "created", "updated")
    conn.execute("UPDATE bg_launch SET at='2026-12-01T09:00:00'")
    conn.commit()
    if gone:
        tracker.delete(conn, iid)
    leave(conn)
    pcleave.go()
    assert row(conn)["jobs"] == ("run" if gone else "session")


def test_끊은_것과_같은_초에_선_회차는_묶인_채_남는다(conn, site):  # noqa: F811
    iid = _old(conn)
    leave(conn, delete=True)
    pcleave.go()
    assert not sessguard._bound(conn, iid)
    conn.execute("UPDATE issue_session SET created=?", (tracker.pcs_left(conn)["w1"],))
    conn.commit()
    assert sessguard._bound(conn, iid) and tracker.any_far_session()
    assert auto(conn, iid)[0].endswith(sessguard.UNLISTED_TAIL)


def test_다시_더한_PC_에서_살아_있는_옛_회차는_가드가_본다(conn, site, local):  # noqa: F811
    iid = _old(conn)
    leave(conn)
    pcleave.go()
    conn.execute("UPDATE pc SET jobs='session', session_slots=2 WHERE name='w1'")
    conn.commit()
    alive("w1")
    assert not sessguard._bound(conn, iid) and sessguard.check_start(conn, iid).ok
    alive("w1", far_row(A))
    rows = sessguard.registry_rows()
    assert [x["bg"] for x in sessguard.live_bound(conn, iid, rows)] == [A[:8]] and sessguard.far_home(conn, iid, rows) == "w1"
    assert not sessguard.check_start(conn, iid).ok and sessguard.launch_spots(conn, [iid])[iid][1].why
    os.utime(os.path.join(mirror.root(), "w1", "live.json"), (time.time() - 60,) * 2)
    assert sessguard._bound(conn, iid) and not sessguard.check_start(conn, iid).ok, "끊긴 것은 끝난 것이 아니다"
    alive("w1")
    assert not sessguard._bound(conn, iid) and sessguard.check_start(conn, iid).ok


@pytest.mark.parametrize("delete", [False, True])
def test_빠진_PC_에서_돈_이슈는_새로_고른다(conn, site, delete):  # noqa: F811
    iid = new(conn, A, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    leave(conn, delete=delete)
    pcleave.go()
    assert auto(conn, iid) == ("", "w2")
    assert sessguard.launch_spots(conn, [iid])[iid] == ("w2", sessguard._Away(left=[]))
    tracker.add_session(conn, iid, "t2", claude_sid=B, bg_id=B[:8], pc="w1")        # 같은 이름으로 다시 더한 뒤의 회차
    conn.execute("UPDATE issue_session SET created='2099-01-01T00:00:00' WHERE bg_id=?", (B[:8],))
    conn.commit()
    assert sessguard.far_home(conn, iid) == "w1"


def test_빠진_PC_에서_돈_이슈의_답은_새_회차로_가고_못_넣었다는_줄이_없다(conn, site, local, says, told):  # noqa: F811
    iid = _old(conn)
    tracker.add_issue_tag(conn, iid, tracker.WAIT_DECISION_TAG)
    did = decide(conn, iid)
    leave(conn)
    pcleave.go()
    assert batch._answer_away(conn, iid) is None
    assert reply(conn, iid, did)[0] == "launched"
    assert [n for n, _a in site.roads["w2"].did if n == "launch"] == ["launch"] and "넣지 못했다" not in " ".join(x["text"] for x in tracker.logs(conn, iid))


def test_마지막_작업자를_빼면_다시_한_PC_다(conn, site, monkeypatch):  # noqa: F811
    new(conn, A, pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-01T09:00:00'")
    conn.commit()
    tracker.PC_WRITTEN.add(tracker.DB_PATH)
    assert sessguard.has_far()
    leave(conn)
    leave(conn, "w2")
    pcleave.go()
    assert not sessguard.has_far() and sessguard.launch_pc(conn, new(conn)) == ""


def test_집을_빼는_중인_PC_로_못_옮긴다(conn, two, monkeypatch):  # noqa: F811
    leave(conn)
    monkeypatch.setattr(repohome, "_Case", lambda c, k: type("C", (), {"hub": "hub", "old": "", "key": k, "spec": {}, "name": staticmethod(str)})())
    with pytest.raises(repohome.Refused, match="정리하는 중"):
        repohome.change(conn, "edge", "w1")


# ── 등록 폼 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def form(monkeypatch):
    kicked = []
    monkeypatch.setattr(pcleave, "kick", lambda: kicked.append(1))
    monkeypatch.setattr(pclink, "wake", lambda c: None)

    def send(op, **over):
        return pcs._dispatch(op, {**{k: str(v) for k, v in PC.items()}, "name": "w1", "ssh": "me@w1", **over}, "나", NOW)
    send.kicked = kicked
    return send


def test_낮추기와_지우기는_같은_걸음을_거친다(conn, site, form):  # noqa: F811
    assert form("update", jobs="run", session_slots="0", slots="7") == (200, None)
    got = pcleave.read(row(conn))
    assert (row(conn)["jobs"], row(conn)["session_slots"], row(conn)["slots"], got["del"]) == ("session", 2, 7, False) and form.kicked == [1]
    assert form("update", ssh="me@new")[0] == 400
    assert form("delete") == (200, None) and pcleave.read(row(conn))["del"]
    site.left = "남았다"
    pcleave.go()
    assert row(conn)["jobs"] == "run" and form("update", jobs="run", ssh="me@new")[0] == 400 and form("update")[0] == 400, "덜 거둔 PC 의 자리를 못 바꾼다"
    site.left = ""
    pcleave.go()
    assert row(conn) is None


def test_동작_넷(conn, site, form):  # noqa: F811
    assert form("leave", how="move")[0] == 200 and pcleave.read(row(conn))["how"] == "move" and form("leave-cancel")[0] == 200
    form.kicked.clear()
    assert form("leave")[0] == form("leave-cancel")[0] == 200 and form.kicked == [1, 1]
    assert form("leave-cancel")[0] == 400 and form("login-gone")[0] == 200
    assert form("leave", name="hub")[0] == 400 and form("leave", name="none")[0] == 400
    _lost(site, conn)
    assert form("leave-force")[0] == 200 and pcleave.read(row(conn))["force"]
    code, got = pcs.handle_api("leave", {"name": "w2"}, "s1", now=NOW)
    assert code == 200 and "세션을 정리한다" in got["text"] and pcleave.read(row(conn, "w2"))["by"] == "cli:s1"
    assert set(pcs.handle_api("list", {}, "", now=time.time())[1]["leaving"]["lines"]) == {"w1", "w2"}


def test_옮기기의_몸통이_서면_고른_대로_부른다(conn, site, monkeypatch):  # noqa: F811
    import pcmove
    alive("w1", far_row(A))
    monkeypatch.setattr(pcmove, "leave_all", lambda c, pc: alive(pc) and "")
    leave(conn, how="move")
    pcleave.go()
    assert row(conn)["jobs"] == "run"


def test_첫_작업자를_저장하기_바로_앞에_관제소_PC_를_옮겨_심는다(conn, wd, form):  # noqa: F811
    pcs.add(conn, {**PC, "name": "hub", "ssh": "local", "jobs": "run", "session_slots": 0}, NOW)
    assert form("add", jobs="run")[0] == 200 and row(conn, "hub")["jobs"] == "run"
    assert form("update")[0] == 200 and row(conn, "hub")["jobs"] == "session" and tracker.setting_get(conn, pcpick.PLANTED)
    assert form("update", name="hub", ssh="local", jobs="run")[0] == 200 and row(conn, "hub")["jobs"] == "run" and row(conn, "hub")["leaving"] == ""


def test_작업자가_있는_동안_저장한_관제소_PC_의_행은_사람이_고른_것이다(conn, two, form):  # noqa: F811
    conn.execute("DELETE FROM pc WHERE name='hub'")
    conn.commit()
    assert not tracker.setting_get(conn, pcpick.PLANTED)
    assert form("add", name="hub", ssh="local", jobs="run")[0] == 200 and tracker.setting_get(conn, pcpick.PLANTED) == "1"
    assert pcpick.Facts(conn).hub_runs and row(conn, "hub")["jobs"] == "run"


def test_저장이_지면_심은_것도_되돌아간다(conn, wd, form):  # noqa: F811
    pcs.add(conn, {**PC, "name": "hub", "ssh": "local", "jobs": "run", "session_slots": 0}, NOW)
    assert form("add", name="hub")[0] == 400 and row(conn, "hub")["jobs"] == "run" and not tracker.setting_get(conn, pcpick.PLANTED)


# ── 한 PC ───────────────────────────────────────────────────────────────────

def test_빼는_PC_가_없으면_점검이_DB_를_안_연다(conn, wd, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    pcleave.tend()
    pcs.write_state(config.PCS_STATE_PATH, [{"name": "hub", "ssh": "local", "jobs": "run", "leaving": ""}], time.time())
    pcleave.tend()
    assert pcleave.view(None, {"name": "hub", "leaving": ""}) is None and pcleave.logins_left(None) == [] and pcs._leaving_seen([{"name": "hub", "leaving": ""}]) == ({}, [])
    assert not errand.used() and not (wd / "run" / pcleave.LOCK).exists()
    pcs.write_state(config.PCS_STATE_PATH, [{"name": "w1", "leaving": "{}"}], time.time())
    did = []
    monkeypatch.setattr(pcleave, "go", lambda **kw: did.append(1))
    pcleave.tend()
    assert did == [1]


def test_점검의_회차는_시간을_넘기면_새_걸음을_안_시작한다(conn, site, monkeypatch):  # noqa: F811
    leave(conn)
    leave(conn, "w2")
    clock = [0.0]
    monkeypatch.setattr(pcleave.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(gather, "pull", lambda key, pc, sec=None, **kw: site.did.append(("pull", pc, sec)) or clock.__setitem__(0, clock[0] + 400))
    pcleave.go(sec=300)
    assert site.did == [("pull", "w2", 300), ("drop", "w2", "me@w2")] and row(conn, "w2")["jobs"] == "run" and row(conn)["jobs"] == "session"
    pcleave.go(sec=300)
    assert row(conn)["jobs"] == "run", "다음 점검이 잇는다"


def test_앞의_PC_가_늘_시한을_다_써도_뒤의_PC_의_차례가_온다(conn, site, monkeypatch):  # noqa: F811
    leave(conn)
    leave(conn, "w2")
    clock = [0.0]
    monkeypatch.setattr(pcleave.time, "monotonic", lambda: clock[0])

    def pull(key, pc, sec=None, **kw):
        if pc == "w2":
            clock[0] += 400
            raise farside.Away("느리다")
    monkeypatch.setattr(gather, "pull", pull)
    pcleave.go(sec=300)
    assert row(conn)["jobs"] == "session" and "못 받았다" in why(conn, "w2")[1]
    pcleave.go(sec=300)
    assert row(conn)["jobs"] == "run" and row(conn, "w2")["jobs"] == "session"


def test_시간을_다_쓴_회차는_받던_자리에서_멈춘다(conn, site):  # noqa: F811
    at_home(conn)
    assert pcleave._gather(conn, "w1", 0) == pcleave.LATER == pcleave._clear(conn, row(conn), {"how": "wait"}, 0)[1] and site.did == []


def test_낮추기는_저장과_함께_선다(conn, site, form, monkeypatch):  # noqa: F811
    """둘 사이에 죽으면 칸만 바뀌고 빼기가 안 시작된 채 남았다."""
    monkeypatch.setattr(pcs, "update", lambda *a: (_ for _ in ()).throw(Kill()))
    was = row(conn)
    with pytest.raises(Kill):
        pcs._dispatch("update", {**{k: str(v) for k, v in PC.items()}, "name": "w1", "ssh": "me@w1", "jobs": "run", "session_slots": "0", "rank": "7"}, "나", NOW)
    assert row(conn) == was
    monkeypatch.undo()


def test_미는_것은_한_번에_하나다(conn, site):  # noqa: F811
    leave(conn)
    with pcleave._turn(False) as mine_:
        assert mine_
        pcleave.go()
    assert site.did == []
    pcleave.go()
    assert site.did


def test_졌으면_까닭이_서고_뒤의_PC_는_그대로_민다(conn, site, monkeypatch):  # noqa: F811
    real = pcleave._gather
    monkeypatch.setattr(pcleave, "_gather", lambda c, name, *a: 1 / 0 if name == "w2" else real(c, name, *a))
    leave(conn)
    leave(conn, "w2")
    pcleave.go()
    assert "ZeroDivisionError" in why(conn, "w2")[1] and row(conn)["jobs"] == "run" and row(conn, "w2")["jobs"] == "session"


def test_깨진_칸도_빼는_중이다(conn, site):  # noqa: F811
    conn.execute("UPDATE pc SET leaving='{' WHERE name='w1'")
    conn.commit()
    assert pcleave.read(row(conn)) == {**pcleave.read({"leaving": json.dumps({})})} and pcpick.leaving(row(conn))
    pcleave.go()
    assert row(conn)["jobs"] == "run"


# ── 보낸 로그인 거두기(task 11) ────────────────────────────────────────────

@pytest.mark.parametrize("left", [False, True])
def test_세션이_끝난_뒤_보낸_로그인을_거두고_남은_것만_사람에게_말한다(conn, site, left):  # noqa: F811
    pcready._write(pcready._file("w1", "login"), b"{}")
    asked = []

    def say(name, args):
        asked.append((name, args, len(site.did)))
        return "done", {"gone": [] if left else ["지금 로그인"], "left": ["지금 로그인"] if left else [], "said": "거둔 것과 둔 것"}
    site.roads["w1"].say = say
    alive("w1", far_row(A))
    pcleave.start(conn, "w1", now=NOW)
    pcleave.push("w1")
    assert asked == []                                      # 도는 세션이 있다
    alive("w1")
    pcleave.push("w1")
    assert [a[:2] for a in asked] == [("acct", {"op": "clear"})]
    assert row(conn)["jobs"] == "run" and [x["pc"] for x in pcleave.logins_left(conn)] == (["w1"] if left else [])


def test_거두다_모르게_되면_칠_명령을_남긴다(conn, site):  # noqa: F811
    pcready._write(pcready._file("w1", "login"), b"{}")
    site.roads["w1"].say = lambda name, args: None
    pcleave.start(conn, "w1", now=NOW)
    pcleave.push("w1")
    assert pcleave.logins_left(conn)[0]["hand"]["cmd"] == "claude auth logout"


def _sayer(site, *answers):
    """w1 의 계정 플러그인 — 답을 차례대로 내고 마지막 것을 되풀이한다. 물은 때마다 그때까지의 걸음 수를 적는다."""
    asked = []

    def say(name, args):
        asked.append(len(site.did))
        return answers[min(len(asked), len(answers)) - 1]
    site.roads["w1"].say = say
    return asked


TOOK = ("done", {"gone": ["지금 로그인"], "left": [], "said": "보낸 로그인을 거뒀다"})
BUSY = ("refused", {"code": "busy", "reason": "그 PC 의 Claude Code 가 토큰을 갱신하는 중이다"})


def test_못_물리게_된_뒤에만_로그인을_거둔다(conn, site, monkeypatch):  # noqa: F811
    """마지막 물음과 끊기 사이에 세션이 떴다 — 그 세션이 로그인을 잃지 않고, 취소하면 앞과 같다."""
    asked, was = _sayer(site, TOOK), row(conn)
    leave(conn)
    with monkeypatch.context() as mp:
        mp.setattr(pcleave, "_gather", lambda *a: alive("w1", far_row(A)) and "")
        pcleave.go()
    assert asked == [] and states(seen(conn))["login"] == "wait"
    assert pcleave.cancel(conn, "w1") == "w1 이 다시 세션을 받는다" and row(conn) == was and asked == []


@pytest.mark.parametrize("spot", ["ask", "drop"])
def test_로그인을_거두다_죽어도_이어서_끝나고_화면이_그대로_말한다(conn, site, monkeypatch, spot):  # noqa: F811
    pcready._write(pcready._file("w1", "login"), b"{}")
    asked = _sayer(site, TOOK)

    def die(*a, **k):
        raise Kill
    leave(conn)
    with monkeypatch.context() as mp:
        mp.setattr(*((errand, "call") if spot == "ask" else (pclink, "drop")), die)
        with pytest.raises(Kill):
            pcleave.go()
    v = seen(conn)
    step = v["steps"][3]
    assert not v["can"]["cancel"] and pcleave.logins_left(conn) == []
    assert (v["n"], step["state"], step["text"], step["left"]) == ((4, "now", "거두는 중이다", []) if spot == "ask" else (5, "ok", "보낸 로그인을 거뒀다", []))
    pcleave.go()
    assert len(asked) == 1 and row(conn)["leaving"] == "" and pcleave.logins_left(conn) == [] and site.did[-1][0] == "drop"


@pytest.mark.parametrize("last", [TOOK, BUSY])
def test_갱신에_걸린_거절은_조금_기다려_다시_묻는다(conn, site, monkeypatch, last):  # noqa: F811
    pcready._write(pcready._file("w1", "login"), b"{}")
    slept = []
    monkeypatch.setattr(pcleave, "_pause", slept.append)
    asked = _sayer(site, BUSY, BUSY, last)
    leave(conn)
    pcleave.go()
    assert len(asked) == 3 and slept == list(pcleave.BUSY_SEC) and len(set(asked)) == 1
    assert row(conn)["jobs"] == "run" and len(pcleave.logins_left(conn)) == (last is BUSY)


def test_그래도_뺀_PC_에는_로그인도_안_묻는다(conn, site):  # noqa: F811
    asked = _sayer(site, TOOK)
    _lost(site, conn)
    leave(conn)
    v = seen(conn)
    assert (v["steps"][3]["state"], v["steps"][3]["text"]) == ("hand", "다시 닿으면 관제소가 거둔다")
    pcleave.force(conn, "w1", now=NOW)
    assert seen(conn)["steps"][3]["text"] == "사람이 친다"
    pcleave.go()
    assert asked == [] and row(conn) is None and len(pcleave.logins_left(conn)) == 1


def test_거둔_로그인은_정리하는_화면에도_됐다고_선다(conn, site):  # noqa: F811
    site.left = "다리를 못 멈췄다"
    _sayer(site, TOOK)
    leave(conn)
    pcleave.go()
    step = seen(conn)["steps"][3]
    assert (step["state"], step["text"], step["left"]) == ("ok", "보낸 로그인을 거뒀다", [])
