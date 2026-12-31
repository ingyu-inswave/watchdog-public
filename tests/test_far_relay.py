"""이슈 #20676 판 4 — 다른 PC 의 머지 요청, 새 세션으로 넘어가기, 조수 띄우기. 다리는 `test_far_launch` 의 것이다(`road` 는 띄우기에도 답한다)."""
import json
import os
import types
import urllib.parse

import pytest

import config
import console
import forcerelay
import issues
import merge_predict
import merge_queue
import notify
import owner
import pcs
import secretary
import sessguard
import tracker
import transcript
import work
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import OUT, STOP, conn, hand, local, new, old, road, there, told  # noqa: F401 — 픽스처
from test_mirror_read import A, B, C, Pc, far_row, here, local_record, signed  # noqa: F401 — 픽스처
from test_merge_request_cli import _cli_module

# ── 머지 요청 ──────────────────────────────────────────────────────────────

@pytest.fixture
def ask(conn, monkeypatch):  # noqa: F811
    """`merge-request` 하나 → (코드, 글, 남은 것이 있나). 받기와 git 은 대역이다 — 진짜는 `test_far_merge` 가 잰다."""
    monkeypatch.setattr(merge_queue, "pull_branch", lambda repo, pc, branch: ("present", ""))
    monkeypatch.setattr(merge_queue, "shown_for", lambda *a: ("", ""))
    monkeypatch.setattr(merge_predict, "branch_state", lambda *a, **k: ("present", "headsha"))
    monkeypatch.setattr(merge_predict, "for_request", lambda *a, **k: ("headsha", {"status": "clean", "rivals": [], "files": [], "skipped": [], "stacked": 0, "elapsed": 0.0, "note": ""}))
    monkeypatch.setattr(merge_queue, "spawn_worker", lambda *a, **k: None)
    monkeypatch.setattr(notify, "emit", lambda *a, **k: 1)
    signed(conn, "w1")
    iid = tracker.create(conn, "일", size="M")

    def go(sid, told_pc="", **kw):  # noqa: F811
        tracker.set_src("cli", "merge-request", session=sid[:8])
        try:
            code, text = merge_queue.handle_request_api(iid, "b", "초록", told_pc=told_pc, **kw)
        finally:
            tracker.clear_src()
        return code, text, bool(tracker.merge_reqs(conn) or tracker.logs(conn, iid))
    return go


@pytest.mark.parametrize("mode", ["", "check", "anyway", "wait"])
def test_다른_PC_의_머지_요청은_그_PC_의_브랜치로_적는다(ask, conn, mode):  # noqa: F811
    Pc("w1").live(far_row(A))
    code, text, wrote = ask(A, mode=mode, repo="edge")
    assert (code, wrote, _pcs(conn)) == (200, mode != "check", [] if mode == "check" else ["w1"]), text


def _pcs(conn):  # noqa: F811
    return [r["pc"] for r in tracker.merge_reqs(conn)]


@pytest.mark.parametrize("age", [0, 600])
def test_갓_뜬_작업자의_세션은_머리의_PC_로_안다(ask, conn, age):  # noqa: F811
    """거울도 세션 행도 아직 그 세션을 모른다. 끊긴 PC 여도 같다."""
    Pc("w1").live(age=age)
    assert ask(A, "w1", repo="edge")[0] == 200 and _pcs(conn) == ["w1"]


def test_거울이_아직_없는_작업자도_머리로_안다(ask, conn):  # noqa: F811
    assert not sessguard.has_far()
    assert ask(A, "w1", repo="edge")[0] == 200 and _pcs(conn) == ["w1"]


@pytest.mark.parametrize("sid, told_pc", [(A, ""), ("", ""), (A, "?"), ("", "이상한 이름 <b>")])
def test_어느_PC_인지_모르면_제_까닭으로_거절한다(ask, conn, sid, told_pc):  # noqa: F811
    Pc("w1").live()
    assert ask(sid, told_pc) == (409, merge_queue.UNKNOWN_PC, False)


def test_산_목록을_못_읽으면_까닭을_댄다(ask, conn, monkeypatch):  # noqa: F811
    Pc("w1").live()
    monkeypatch.setattr(sessguard, "home_pc", lambda *a: (_ for _ in ()).throw(sessguard.RegistryError("깨졌다")))
    code, text, wrote = ask(A)
    assert code == 409 and text.startswith(merge_queue.UNKNOWN_PC) and "깨졌다" in text and not wrote


def test_이_PC_의_세션과_터미널은_작업자가_있어도_그대로다(ask, conn, here):  # noqa: F811
    Pc("w1").live(far_row(B))
    here(A)
    assert ask(A)[0] == 200


@pytest.mark.parametrize("sid", [A, ""])
def test_관제소_PC_의_명령은_흔적이_없어도_이_PC_다(ask, conn, sid):  # noqa: F811
    Pc("w1").live(far_row(B))
    assert ask(sid, "-")[0] == 200


def test_관제소_PC_라고_해도_다른_PC_에_있는_세션이면_거절한다(ask, conn):  # noqa: F811
    Pc("w1").live(far_row(A))
    code, text, wrote = ask(A, "-")
    assert code == 409 and text.startswith(merge_queue.UNKNOWN_PC) and "w1" in text and not wrote


def test_자기_다리의_세션은_이_PC_의_것이다(ask, conn, here):  # noqa: F811
    here(A)
    Pc("loopback").live(far_row(A))
    assert ask(A)[0] == 200


def test_다른_PC_가_없으면_누가_불러도_같다(ask, conn):  # noqa: F811
    assert ask("")[0] == 200


@pytest.mark.parametrize("worker, name, want", [(False, "", "-"), (True, "w1", "w1"), (True, "", "?")])
def test_명령은_제_PC_를_머리에_싣는다(monkeypatch, worker, name, want):
    cli, got, checked = _cli_module(), [], []
    monkeypatch.setattr(cli, "MERGE_REPOS", {"aa": {}})
    monkeypatch.setattr(owner, "worker", lambda: worker)
    monkeypatch.setattr(owner, "pc_name", lambda: name)
    assert name or worker or config.here_headers() == {config.PC_HEADER: merge_queue.dispatch.CONSOLE_PC}
    monkeypatch.setattr(cli, "choose_repo", lambda repo, branch: "aa")
    monkeypatch.setattr(cli, "refuse_on_publish_hits", lambda *a: checked.append(a))
    monkeypatch.setattr(cli, "cli_token", lambda: ("t", "http://127.0.0.1:1"))

    class Said:
        headers, status = {}, 200

        def read(self):
            return b"ok"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(config.urllib.request, "urlopen", lambda req, **k: got.append(req) or Said())
    monkeypatch.setattr(config, "console_opener", lambda *a: None)
    cli.main(["merge-request", "7", "b", "--green", "초록"])
    assert got[0].get_header(config.PC_HEADER.capitalize()) == want
    assert "repo=aa" in got[0].full_url + (got[0].data or b"").decode() and checked == [("aa", "b")]      # 작업자도 저장소를 스스로 고르고 발행 점검을 한다


def test_콘솔이_머리를_넘긴다(monkeypatch):
    got = []
    monkeypatch.setattr(merge_queue, "handle_request_api", lambda *a, told_pc="", **k: (200, told_pc))
    me = types.SimpleNamespace(headers={config.PC_HEADER: "w1"}, path="/issues/7/merge-request", _send_plain=lambda *a: got.append(a))
    console.Handler._post_merge_request(me, urllib.parse.urlparse(me.path + "?branch=b&green=x"), 0)
    assert got == [(200, "w1")]


# ── 새 세션으로 넘어가기 ───────────────────────────────────────────────────

NEW = dict(OUT, id8=B[:8], out=f"backgrounded · {B[:8]} · 이름")
AWAY = "w1 에 지금 일을 시킬 수 없다 — 다리가 이어지지 않았다"
UNSURE = "w1 에 띄웠는지 모른다 — 다시 이어지면 확인한다"


class Stage:
    """`w1` 의 산 세션 A 와 그 이슈. 다리의 답이 산 목록을 바꾼다: 끄면 빠지고 띄우면 B 가 선다. `say` 로 답을 바꾼다."""

    def __init__(self, conn, road):  # noqa: F811
        self.conn, self.road, self.alive, self.say = conn, road, [far_row(A)], {}
        self.good, road.say = road.say, self._say
        signed(conn, "w1")
        self.iid = new(conn, A, pc="w1")
        self.w1 = there(*self.alive)

    def _say(self, name, args):
        got = self.say.get(name, lambda a: None)(args)
        if got == "cut":
            return None
        if got is None:
            if name == "stop":
                self.alive = [r for r in self.alive if r["bg"] != args["bg_id"]]
            if name == "launch":
                self.alive.append(far_row(B, sock="/tmp/new.sock"))
                got = "done", NEW
            there(*self.alive)
        return got or self.good(name, args)

    def press(self, text="", state="idle"):
        got = []
        code, obj = forcerelay.handle_post(self.iid, {"confirm_state": [state], "text": [text]}, [], spawn=got.append)
        return code, obj, got

    def run(self, rid):
        t = [0.0]
        deps = forcerelay.Deps()._replace(sleep=lambda s: t.__setitem__(0, t[0] + s), clock=lambda: t[0], launch=issues._launch_core,
                                          git=lambda cwd, args: pytest.fail(f"이 PC 의 {cwd} 에서 git 을 불렀다"))
        state = forcerelay.run(rid, deps=deps, conn=self.conn)
        return state, tracker.relay_by_id(self.conn, rid)["d"]

    def names(self):
        return [n for n in self.road.names() if n in ("stop", "launch", "kill", "chat")]

    def logs(self):
        return [r["text"] for r in tracker.logs(self.conn, self.iid)]


@pytest.fixture
def stage(conn, road, local, told, monkeypatch):  # noqa: F811
    monkeypatch.setattr(forcerelay.dispatch, "stop_session", STOP)
    monkeypatch.setattr(forcerelay.dispatch, "post_chat", POST)
    monkeypatch.setattr(forcerelay, "_kill", lambda *a: pytest.fail("이 PC 의 프로세스에 신호를 보냈다"))
    monkeypatch.setattr(forcerelay.chain_state, "find_handoff", lambda iid: pytest.fail("이 PC 에서 HANDOFF.md 를 찾았다"))
    yield Stage(conn, road)
    assert local == []


POST = forcerelay.dispatch.post_chat


def test_넘어가기는_앞_회차가_돈_PC_에서_끄고_띄운다(stage):
    code, obj, got = stage.press("첫 글")
    assert (code, obj["n_new"], len(got)) == (202, 2, 1)
    state, d = stage.run(got[0])
    assert state == "done", d
    assert stage.names() == ["stop", "launch", "chat"]
    assert [s["pc"] for s in tracker.sessions_for(stage.conn, stage.iid)] == ["w1", "w1"]
    assert "[띄운 PC] w1 — 앞 회차가 돈 PC" in stage.logs() and not tracker.parked_chats(stage.conn, stage.iid)


def test_다른_PC_의_인계문은_못_본_것과_까닭을_말한다(stage):
    path = stage.w1.record(A)
    f = forcerelay.gather(stage.conn, stage.iid, {"bg": A[:8], "sid": A, "cwd": "/w/x", "pc": "w1"},
                          git=lambda *a: pytest.fail("git 을 불렀다"))
    text, parts = forcerelay.build_brief(f, first_msg=False)
    assert f["transcript"] == path and path not in text and "옛 대화 기록: w1 에 있다" in text
    assert "/w/x · w1 — 그 PC 의 폴더라 관제소가 브랜치와 커밋 안 한 파일을 못 봤다" in text and "0개" not in text
    assert "w1 의 폴더라 관제소가 못 찾아봤다" in text
    said = {name: what for name, what, _n in parts}
    assert said["작업 폴더"] == "/w/x · 커밋 안 한 파일은 w1 의 폴더라 못 봤다" and said["HANDOFF.md"] == "w1 의 폴더라 못 봤다"
    code, obj = forcerelay.preview(stage.conn, stage.iid, deps=forcerelay.Deps()._replace(git=lambda *a: pytest.fail("git 을 불렀다")))
    assert (code, obj["dirty"]) == (200, None) and obj["parts"][2][1].endswith("은 w1 의 폴더라 못 봤다")


def test_인계문을_지을_때_이미_꺼진_다른_PC_의_세션도_이_PC_에서_안_찾는다(stage):
    _c, _o, got = stage.press()
    stage.alive.clear()
    there()
    state, d = stage.run(got[0])
    assert state == "done" and "w1 — 그 PC 의 폴더라" in d["brief"]


def test_닿지_않으면_하나도_안_끈다(stage):
    _c, _o, got = stage.press("쓴 글")
    stage.road.tell(up=False, why="")
    code, obj, none = stage.press()
    assert code == 409 and obj["code"] == "elsewhere" and obj["elsewhere"] == "w1" and none == []
    state, d = stage.run(got[0])
    assert (state, d["fail"], d["keep"]["text"]) == ("failed", "stop", "쓴 글") and d["why"].startswith("w1 에 지금 일을 시킬 수 없다")
    assert stage.names() == []


def test_그_PC_가_폴더를_안_알렸으면_끄기_앞에서_거절한다(stage):
    _c, _o, got = stage.press()
    there(*stage.alive, places=False)
    code, obj, _g = stage.press()
    assert code == 409 and obj["code"] == "busy_relay"          # 앞의 누름이 아직 돈다
    state, d = stage.run(got[0])
    assert (state, d["fail"]) == ("failed", "stop") and "w1" in d["why"] and stage.names() == []
    code, obj, _g = stage.press()
    assert (code, obj["code"]) == (409, "place") and "w1" in obj["error"]


def unsure(conn, iid, pc="w1"):  # noqa: F811
    """떴는지 모르는 띄우기 하나."""
    wid = work.enqueue(conn, "launch", {"pc": pc, "ask": "a" * 32, "display": "x"}, executor_id=work.LOCAL_EXECUTOR, issue_id=iid)
    conn.execute("UPDATE work SET state='uncertain' WHERE id=?", (wid,))
    conn.commit()


def test_떴는지_모르는_띄우기가_있으면_끄기_앞에서_거절한다(stage):
    _c, _o, got = stage.press()
    unsure(stage.conn, stage.iid)
    assert stage.press()[1] == {"error": UNSURE, "elsewhere": "w1", "code": "elsewhere"}
    state, d = stage.run(got[0])
    assert (state, d["fail"], d["why"]) == ("failed", "stop", UNSURE) and stage.names() == []


def test_자기_다리의_떴는지_모르는_띄우기도_끄기_앞에서_거절한다(conn, here, monkeypatch):  # noqa: F811
    """다른 PC 가 없어도 이 PC 의 띄우기가 다리를 지나면 물어야 한다(`has_far` 만 보면 끈 뒤에 거절을 받는다)."""
    here(A)
    iid = new(conn, A)
    monkeypatch.setattr(sessguard, "_looped", lambda: True)
    assert not sessguard.has_far()
    assert forcerelay._away(conn, iid, None) is None
    unsure(conn, iid, pc="loopback")
    code, obj = forcerelay._away(conn, iid, None)
    assert (code, obj["error"]) == (409, "이 PC 에 띄웠는지 모른다 — 다시 이어지면 확인한다")


def test_방금_띄운_세션은_끈_뒤의_거절을_미리_안다(stage):
    """끄면 산 목록에서 빠져 가드가 「방금 띄웠다」로 거절할 세션이다."""
    unsure(stage.conn, stage.iid)
    stage.conn.execute("UPDATE work SET state='done', result=?, updated=? WHERE kind='launch'", (json.dumps({"id8": A[:8]}), work._now()))
    stage.conn.commit()
    assert "방금" in stage.press()[1]["error"]


def test_껐는지_모르면_새로_안_띄운다(stage):
    _c, _o, got = stage.press("쓴 글")
    stage.say = {"stop": lambda a: "cut", "kill": lambda a: "cut"}
    stage.alive[0]["proc_start"] = "77"
    state, d = stage.run(got[0])
    assert (state, d["fail"]) == ("failed", "stop") and "모른다" in d["why"] and "launch" not in stage.names()
    assert d["keep"]["text"] == "쓴 글"


def test_떴는지_모르면_그렇게_말하고_또_안_띄운다(stage):
    _c, _o, got = stage.press("첫 글")
    stage.say = {"launch": lambda a: "cut"}
    state, d = stage.run(got[0])
    assert (state, d["fail"]) == ("failed", "launch") and UNSURE in d["why"]
    assert stage.names() == ["stop", "launch"] and len(tracker.parked_chats(stage.conn, stage.iid)) == 1
    assert not sessguard.check_start(stage.conn, stage.iid, there=None).ok


def test_뜬_뒤에_끊기면_그_PC_를_댄다(stage):
    _c, _o, got = stage.press("첫 글")

    def launch(args):
        stage.road.tell(up=False)
        return "done", NEW
    stage.say = {"launch": launch}
    state, d = stage.run(got[0])
    assert (state, d["fail"]) == ("failed", "launch") and d["why"].startswith(forcerelay.NOT_REGISTERED + " — w1 에 지금")
    assert len(tracker.parked_chats(stage.conn, stage.iid)) == 1


def test_넘기는_순간에_닫힌_길은_글을_실패시키지_않는다(stage):
    _c, _o, got = stage.press("첫 글")
    stage.say = {"chat": lambda a: ("refused", {"code": "away", "reason": "코드를 맞추는 중"})}
    state, d = stage.run(got[0])
    (row,) = tracker.parked_chats(stage.conn, stage.iid)
    assert state == "done" and row["reason"] == "first"
    assert any("w1 의 길이 닫혀 받아 둔 글 1개는 다음에 넘긴다" in t for t in stage.logs())
    stage.say = {}
    assert forcerelay.deliver_orphans(stage.conn) == 1 and not tracker.parked_chats(stage.conn, stage.iid)


def test_조수도_그_PC_에서_넘어간다(stage, monkeypatch):
    iid = tracker.create(stage.conn, "조수", size="S", tags="조수,repo:aa", body=secretary.INTRO)
    tracker.add_session(stage.conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    stage.conn.execute("DELETE FROM issue_session WHERE issue_id=?", (stage.iid,))
    stage.conn.commit()
    stage.iid = iid
    _c, _o, got = stage.press()
    state, d = stage.run(got[0])
    assert state == "done" and stage.names() == ["stop", "launch"], d
    assert tracker.sessions_for(stage.conn, iid)[0]["pc"] == "w1"


# ── 조수 띄우기 ────────────────────────────────────────────────────────────

@pytest.fixture
def ended(conn, road, local, told):  # noqa: F811
    """w1 에서 끝난 열린 조수."""
    signed(conn, "w1")
    there()
    iid = tracker.create(conn, "조수", size="S", tags="조수,repo:aa", body=secretary.INTRO)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    return iid


def test_꺼진_조수는_돌던_PC_에서_다시_뜬다(conn, ended, road, local):  # noqa: F811
    got = secretary.start(conn, repo="aa")
    assert got["launched"] and road.names() == ["launch"] and local == []
    assert tracker.sessions_for(conn, ended)[0]["pc"] == "w1"


def test_이_PC_에_그_저장소가_없어도_돌던_PC_에서_다시_뜬다(conn, ended, road, local, monkeypatch):  # noqa: F811
    def no(*a, **k):
        raise secretary.repos.PickRefused(409, "aa", "aa", "폴더 신뢰가 없다")
    monkeypatch.setattr(secretary.repos, "check_pick", no)
    assert secretary.start(conn, repo="aa")["launched"] and road.names() == ["launch"]


def test_새벽_교체도_돌던_PC_에서_띄운다(conn, ended, road, local, monkeypatch):  # noqa: F811
    monkeypatch.setattr(secretary.launchgate, "block", lambda *a, **k: "")
    how, line, bg = secretary.renew(conn, iid=ended)
    assert (how, road.names(), local) == ("ok", ["launch"], []) and "새 세대를 띄웠다" in line


def test_닿지_않는_PC_의_조수는_기다린다(conn, ended, road):  # noqa: F811
    road.tell(up=False)
    assert secretary.start(conn, repo="aa")["refused"]
    how, line, _bg = secretary.renew(conn, iid=ended)
    assert how == "busy" and "w1" in line and road.names() == []


def test_낮_교체는_돌던_PC_에서_꺼진_조수를_새벽에_맡긴다(conn, ended, monkeypatch):  # noqa: F811
    monkeypatch.setattr(secretary.launchgate, "block", lambda *a, **k: "")
    row = tracker.get(conn, ended)
    assert secretary._swap_why(conn, row, at=1, idle_min=1, now=0) == (None, "꺼져 있다 — 새벽 교체가 맡는다")


# ── 폴더, 녹음 올리기 ─────────────────────────────────────────────────

def test_다른_PC_에만_있는_기록의_시작_폴더는_거울에서_읽는다(wd, local_record):  # noqa: F811
    head = "".join(json.dumps({"cwd": c}) + "\n" for c in ("/w/x/sub", "/w/x"))
    Pc("w1").live().record(A, head, proj="-w-x")
    assert transcript.home_cwd(A) == "/w/x"
    local_record(A, json.dumps({"cwd": "/h"}) + "\n", proj="-h")
    assert transcript.home_cwd(A) == "/h"
    Pc("loopback").record(C, head, proj="-w-x")
    assert transcript.home_cwd(C) == ""


@pytest.mark.parametrize("worker", [False, True])
def test_녹음_글은_작업자에서_다리의_소켓으로_간다(tmp_path, monkeypatch, worker):
    monkeypatch.syspath_prepend(os.path.join(config.WD_DIR, "plugins", "meetings"))
    from spk import audio_ingest
    (tmp_path / "token").write_text("t")
    monkeypatch.setattr(audio_ingest, "TOKEN_FILE", str(tmp_path / "token"))
    went = []

    class Said:
        status, url = 200, "/x"
        __enter__ = lambda self: self  # noqa: E731
        __exit__ = lambda self, *a: False  # noqa: E731

    def go(way):
        return lambda req, timeout: went.append(way) or Said()
    monkeypatch.setattr(audio_ingest.urllib.request, "urlopen", go("바로"))
    opener = types.SimpleNamespace(open=go("소켓"))
    monkeypatch.setattr(audio_ingest.audiofind._wd_config(), "console_opener", lambda url: opener if worker else None)
    assert audio_ingest._post("/x", text="글") == (200, "/x") and went == ["소켓" if worker else "바로"]


def test_미리_보기는_누르면_될_것을_거절하지_않는다(conn, here, monkeypatch):  # noqa: F811
    """옛 회차가 등록에서 지운 w1 에서 돌았고 지금 세션은 이 PC 의 것이다."""
    signed(conn, "w1")
    iid = old(conn, new(conn))
    tracker.add_session(conn, iid, "t", claude_sid=B, bg_id=B[:8])
    here(B)
    there(age=700)
    deps = forcerelay.Deps()._replace(git=lambda *a: "")

    def asked():
        with hand():
            pressed = forcerelay._away(conn, iid, None)
        code, obj = forcerelay.preview(conn, iid, deps=deps)
        return pressed is None, code, obj.get("elsewhere")
    assert asked() == (False, 409, "w1")            # 등록돼 있으면 둘 다 기다린다
    pcs.delete(conn, "w1")
    assert asked() == (True, 200, None) and not tracker.pressed()


def test_끊긴_사이_띄운_새_세대가_적힐_때까지_셋째가_안_뜬다(conn, road, local):  # noqa: F811
    """허가를 받고 띄우는 사이 끊겼다. 다시 이어져도 부탁의 자식은 기록을 보낸 뒤에야 일을 받는다(`errand._late_relays`)."""
    iid = new(conn, B, "w1")
    tracker.bg_launch_add(conn, B[:8], pc="w1")

    def why():
        ok, said = sessguard.clear_for_launch(conn, iid)
        assert not ok and local == [] and road.names() == []
        return said
    there(far_row(B))
    assert issues.handle_relay_api("permit", B[:8])[0] == 200
    assert "새 세대가 기록되지 않아" in why()
    conn.execute("UPDATE session_lease SET started='2026-01-01T00:00:00'")
    conn.commit()
    road.tell(up=False)
    there(far_row(B), age=9999)
    assert "새 세대가 기록되지 않아" in why()                    # 끊긴 동안 잠금은 안 닫힌다
    there(far_row(B), far_row(A))                               # 산 목록은 왔는데 아직 일은 안 받는다
    assert "w1" in why()
    code, got = issues.handle_relay_issue_api(iid, {"old_id8": [B[:8]], "new_id8": [A[:8]], "stop": ["1"]})
    assert code == 200, got
    road.tell()
    assert f"새 세대 {A[:8]} 를" in why()
    assert [(s["bg_id"], s["pc"], s["origin"]) for s in tracker.sessions_for(conn, iid) if s["bg_id"] == A[:8]] == [(A[:8], "w1", "inherit")]
