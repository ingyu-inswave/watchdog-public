"""이슈 #20676 판 4 — 부르는 자리의 둘째 묶음. 일반 대화의 다시 시작, 조정자, 한도 깨우기, 멈춤 뒤의 글, `/code` 우편, 조수, 작업자의 명령. 도우미는
`test_far_callers`, 다리는 `test_far_acts.Road` 다."""
import json

import pytest

import acctroom
import batch
import claude_run
import codesend
import coord
import dispatch
import errand
import forcerelay
import issues
import limitwake
import mirror
import pclink
import pcs
import peersock
import plainchat
import repos
import secretary
import sentact
import sessguard
import sessionacts
import sessionchat
import sessionctl
import talkacts
import tempsec
import tracker
import transcript
from test_far_acts import RESUME, road, still, wd  # noqa: F401 — 픽스처
from test_far_callers import chat, clean, far  # noqa: F401 — 픽스처
from test_mirror_read import A, B, Pc, bound_agent, far_row, here, issue, local_record  # noqa: F401 — 픽스처

BUSY = ("refused", {"code": "busy", "reason": "이미 돈다"})


# ── 일반 대화 ──────────────────────────────────────────────────────────────

def test_닿는_PC_에_살아_있는_대화는_새로_안_뜬다(road, conn, still, monkeypatch):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_core", lambda *a, **k: pytest.fail("띄웠다"))
    iid, _made = plainchat.create(conn, "안녕", repo="none", nonce="n1")
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    conn.execute("UPDATE issue_session SET created='2026-12-24T10:00:00'")
    plainchat._set(conn, iid, turn="")
    Pc("w1").live(far_row(A))
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {A[:8]: {"id": A[:8], "sid": A, "pid": 7, "pc": "w1"}})
    with pytest.raises(plainchat.Refused, match="앞 대화가 남아 있다"):
        plainchat.restart(conn, iid, "다시")
    plainchat._set(conn, iid, fail_kind="glitch")
    assert plainchat.start(conn, iid)["ok"] and road.did == []


# ── 조정자 ─────────────────────────────────────────────────────────────────

@pytest.fixture
def box(conn, monkeypatch):
    """w1 에서 도는 조정자의 칸, 조정 이슈와 하위 이슈."""
    monkeypatch.setattr(coord, "UP_EVERY_S", 0)
    monkeypatch.setattr(coord, "UP_WAIT_S", 0.3)
    iid = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    tracker.coord_slot_set(conn, A, A[:8], 1)
    conn.execute("UPDATE coord_slot SET since='2026-01-01T00:00:00'")
    conn.commit()
    pc = Pc("w1").live(far_row(A))
    pc.record(A, json.dumps({"type": "user", "cwd": "/w/x"}) + "\n")
    return iid, tracker.create(conn, "하위", size="S", parent_id=iid)


def ended(cwd="/only/on/w1"):
    Pc("w1").live().put(f"jobs/{A[:8]}/state.json", json.dumps({"state": "done", "sessionId": A, "cwd": cwd}))


def call(conn, iid, **kw):
    return coord.call(conn, iid, who="시험", **{"resume": RESUME, "agents_all": lambda: pytest.fail("이 PC 의 목록을 물었다"), **kw})


def deliver(conn, notes=None, **kw):
    return coord.deliver_all(conn=conn, resume=RESUME, agents_all=lambda: pytest.fail("이 PC 의 목록을 물었다"),
                             alert=lambda rows, why: (notes if notes is not None else []).append(why), **kw)


def event(conn, eid):
    return dict(conn.execute("SELECT * FROM coord_event WHERE id=?", (eid,)).fetchone())


def test_산_조정자에게_부탁으로_넣는다(road, conn, still, box):  # noqa: F811
    assert call(conn, box[0])[0] and road.names() == ["chat"]
    eid = tracker.coord_event_add(conn, *box, "close", "닫혔다")
    assert deliver(conn) == "posted" and event(conn, eid)["delivered_at"]


def test_끝난_조정자는_그_PC_의_폴더로_깨운다(road, conn, still, box):  # noqa: F811
    ended()
    assert call(conn, box[0])[0] and road.names() == ["resume"] and road.did[0][1]["cwd"] == "/only/on/w1"
    assert sessionchat.waking(A)


@pytest.mark.parametrize("cwd,shut,want", [("", False, "작업 폴더를 모른다"), ("/w", True, "w1 에 지금 일을 시킬 수 없다")])
def test_못_깨울_조정자를_없다고_안_한다(road, conn, still, box, cwd, shut, want):  # noqa: F811
    """「없다」면 둘째 조정자가 뜬다."""
    ended(cwd)
    if not cwd:
        Pc("w1").record(A, "{}\n")          # 잡 상태에도 기록 머리에도 폴더가 없다
    if shut:
        road.tell(state=pclink.CUT)
    ok, line = call(conn, box[0], run=lambda *a, **k: pytest.fail("새로 띄웠다"))
    assert not ok and line.startswith("launch-blocked:") and want in line and road.did == []


def test_이미_도는_조정자는_소켓이_선_뒤에_넣는다(road, conn, still, box, monkeypatch):  # noqa: F811
    ended()
    seen = []

    def say(name, args):
        if name == "resume":
            Pc("w1").live(far_row(A, sock=""))
            return BUSY
        return "done", {}
    road.say = say
    eid = tracker.coord_event_add(conn, *box, "close", "닫혔다")
    assert deliver(conn) == "waking" and road.names() == ["resume"]
    assert event(conn, eid)["claimed_at"] is None and event(conn, eid)["tries"] == 0
    ended()
    sessionchat._waking.clear()

    def nap(_s):
        seen.append(1)
        Pc("w1").live(far_row(A))
    monkeypatch.setattr(coord.time, "sleep", nap)
    assert deliver(conn) == "posted" and road.names() == ["resume", "resume", "chat"] and seen


@pytest.mark.parametrize("read", [True, False])
def test_떴는지_모르는_배달은_읽혔나_보고_나서만_다시_간다(road, conn, still, box, read):  # noqa: F811
    ended()
    notes, eid = [], tracker.coord_event_add(conn, *box, "close", "닫혔다")
    road.say = lambda *a: None
    assert deliver(conn, notes) == "unsure"
    got = event(conn, eid)
    assert got["tries"] == 0 and got["claimed_at"] and not got["delivered_at"] and not notes and sessionchat.waking(A)
    assert deliver(conn, notes) == "none"                                   # 선점을 쥔 동안
    sent = road.did[0][1]["prompt"]
    conn.execute("UPDATE coord_event SET claimed_at='2026-01-01T00:00:00'")
    conn.commit()
    Pc("w1").live(far_row(A)).record(A, "".join(json.dumps(r) + "\n" for r in (
        {"type": "queue-operation", "operation": "enqueue", "content": sent},
        {"type": "user", "isMeta": True, "message": {"content": sent if read else "다른 글"}})))
    mirror._index.clear()
    road.say = lambda *a: ("done", {})
    more = tracker.coord_event_add(conn, *box, "merge", "머지됐다")
    assert deliver(conn, notes) == "posted" and event(conn, eid)["delivered_at"] and event(conn, more)["delivered_at"]
    body = road.did[-1][1]["text"]
    assert ("닫혔다" in body) is not read and "머지됐다" in body


def test_모르는_채_닫힌_길을_만나도_표식이_남고_실패로_센다(road, conn, still, box):  # noqa: F811
    ended()
    notes, eid = [], tracker.coord_event_add(conn, *box, "close", "닫혔다")
    road.say = lambda *a: None
    assert deliver(conn, notes) == "unsure"
    road.tell(up=False)
    for n in range(1, coord.DELIVER_ALERT_TRIES + 2):
        conn.execute("UPDATE coord_event SET claimed_at='2026-01-01T00:00:00'")
        conn.commit()
        assert deliver(conn, notes) == "failed"
        assert event(conn, eid)["claimed_at"] and event(conn, eid)["tries"] == n
    assert len(notes) == 1 and "w1" in notes[0]


def test_부르기는_떴는지_모른다고_답하고_명령줄을_안_싣는다(road, conn, still, box):  # noqa: F811
    ended()
    road.say = lambda *a: None
    ok, line = call(conn, box[0])
    assert not ok and line.startswith("launch-failed: 떴는지 모른다") and A[:8] in line
    sessionchat._waking.clear()

    def slow(*a, **k):
        raise dispatch.subprocess.TimeoutExpired(["claude", "--비밀 발사문"], 20)
    line = call(conn, box[0], resume=slow)[1]
    assert line.startswith("launch-failed: 떴는지 모른다") and "비밀" not in line
    assert call(conn, box[0])[1].startswith("launch-blocked:")              # 자리를 쥐고 있다


def test_소켓을_아직_안_적은_조정자는_뜨는_중이다(road, conn, still, box):  # noqa: F811
    Pc("w1").live(far_row(A, sock=""))
    assert "방금 띄웠다" in call(conn, box[0])[1] and road.did == []


def test_넣는_순간에_닫힌_길은_소켓_실패가_아니다(road, conn, still, box):  # noqa: F811
    road.say = lambda *a: ("refused", {"code": "away", "reason": "코드를 맞추는 중이다"})
    assert call(conn, box[0])[1].startswith("launch-blocked:")
    road.say = lambda *a: None
    assert call(conn, box[0])[1].startswith("launch-failed: 들어갔는지 모른다")


# ── 한도 깨우기 ────────────────────────────────────────────────────────────

@pytest.fixture
def limited(monkeypatch, tmp_path):
    """두 PC 의 계정에 여유가 있고, 기록은 모두 한도 줄로 끝났다."""
    monkeypatch.setattr(acctroom, "pcs", lambda now=None: ["w1"])
    monkeypatch.setattr(acctroom, "active", lambda now=None, pc="": {"name": "나", "weekly": 10, "session": 10, "switch_pct": 95, "switched_at": 0})
    monkeypatch.setattr(limitwake, "_active_error", lambda now, pc="": False)
    monkeypatch.setattr(limitwake, "MAX_AGE_S", 10 ** 10)                   # 거울 픽스처의 기록은 옛날 것이다
    monkeypatch.setattr(transcript, "limit_case", lambda rows: {"uuid": "u1", "at": ""})
    return str(tmp_path / "woken.json")


def tick(conn, state, resume=RESUME, **kw):
    logs, cards = [], []
    n, _line = limitwake.run(
        conn, now=limitwake.time.time(), state_path=state, resume=resume, post_live=batch._post_live, check_wake=lambda c, bg: "",
        collect=lambda c: limitwake.collect_live(c, **{**dict(registry=sessguard.registry_rows, agents_all=lambda: [], catalog={},
                                                              live_of=batch._decision_live_session), **kw}),
        log_issue=lambda c, iid, line: logs.append(line), notify=None, card=cards.append)
    return n, logs, cards


@pytest.mark.parametrize("alive,name", [(True, "chat"), (False, "resume")])
def test_한도로_선_닿는_PC_의_세션을_깨운다(road, conn, still, limited, alive, name):  # noqa: F811
    far(conn, *([far_row(A)] if alive else []))
    assert tick(conn, limited)[0] == 1 and road.names() == [name]
    assert alive or road.did[0][1]["cwd"] == "/only/on/w1"
    assert tick(conn, limited)[0] == 0 and len(road.did) == 1


def test_배치가_띄운_꺼진_세션도_그_PC_에서_깨운다(road, conn, still, limited):  # noqa: F811
    far(conn)
    conn.execute("DELETE FROM issue_session")
    conn.execute("INSERT OR REPLACE INTO setting(key,value,updated) VALUES('launch.limit_wake_batch','1','t')")
    conn.commit()
    assert tick(conn, limited, catalog={"k": {"action": "session"}}, batch_runs=lambda c, k: (A[:8],))[0] == 1
    assert road.did[0][1]["session_id"] == A


@pytest.mark.parametrize("alive", [True, False])
def test_닫힌_길의_세션은_적지_않고_이어지면_깨운다(road, conn, still, limited, alive):  # noqa: F811
    far(conn, *([far_row(A)] if alive else []))
    road.tell(up=False)
    assert tick(conn, limited) == (0, [], [])
    road.tell()
    road.say = lambda *a: (road.tell(up=False), ("refused", {"code": "away", "reason": "코드를 맞추는 중이다"}))[1]      # 부탁하는 순간에 닫혔다
    assert tick(conn, limited) == (0, [], []) and len(road.did) == 1
    road.tell()
    road.say = lambda name, a: ("done", {"ok": True, "out": "woke", "id8": A[:8], "stray": ""} if name == "resume" else {})
    assert tick(conn, limited)[0] == 1


def test_떴는지_모르면_다시_안_깨우고_PC_를_댄다(road, conn, still, limited):  # noqa: F811
    far(conn)
    road.say = lambda *a: None
    n, logs, cards = tick(conn, limited)
    assert n == 1 and "w1 에서 떴는지 모름" in logs[0] and cards[0]["unsure"] == 1 and not (cards[0]["held"] or cards[0]["woken"] or cards[0]["failed"])
    assert tick(conn, limited) == (0, [], []) and road.names() == ["resume"]


def test_이미_도는_세션은_적지_않고_다음_차례에_글을_넣는다(road, conn, still, limited):  # noqa: F811
    far(conn)
    road.say = lambda name, a: BUSY if name == "resume" else ("done", {})
    assert tick(conn, limited) == (0, [], [])
    Pc("w1").live(far_row(A))
    assert tick(conn, limited)[0] == 1 and road.names() == ["resume", "chat"]


# ── 보낸 글 놓기와 대화 패널 ───────────────────────────────────────────────

def world(**kw):
    return sentact.World(**{**dict(agents={A[:8]: bound_agent(A, pc="w1", pid="w1:4242")}, agents_err="", agents_all=lambda: [],
                                   registry=sessguard.registry_rows(), resume=RESUME, lookup=peersock.lookup, post=dispatch.post_chat, guard=None,
                                   on_woke=None, path_for=lambda s: "", tail=lambda p, **k: [], now=None), **kw})


def test_옮기기는_산_목록이_묵은_때만_놓은_셈_친다(road, conn, still):  # noqa: F811
    """길만 닫힌 몇 초면 다시 누르면 되고, PC 가 통째로 안 닿으면 거기를 못 세우니 옮기기가 지나간다."""
    iid = far(conn, far_row(A))
    row = tracker.session_chat_row(conn, iid, chat(conn, iid, "sent"))
    road.tell(up=False)
    code, obj = sentact._let_go(conn, iid, row, world(), "move", "")
    assert code == 409 and obj["elsewhere"] == "w1"
    Pc("w1").live(far_row(A), age=60)
    code, obj = sentact._let_go(conn, iid, row, world(), "move", "")
    assert code == 200 and obj["did"] == "copy"


def test_다른_PC_의_대화로도_옮긴다(road, conn, still):  # noqa: F811
    assert sentact._dest(conn, far(conn, far_row(A)), world())[0][0] == A


def test_취소는_다른_PC_의_표식을_풀기_앞에서_읽는다(road, conn, still, monkeypatch):  # noqa: F811
    iid, seen = far(conn, far_row(A, status="busy")), []
    Pc("w1").put(f"session-ctl/{A}/stop", "7 t1 0\n")
    monkeypatch.setattr(sessionctl, "cancel", lambda *a, **k: (200, {"ok": True}))
    monkeypatch.setattr(sentact, "clear_stop", lambda c, sid, m, cid, **k: seen.append(m["id"]))
    assert act(conn, iid, "stop/cancel")[0] == 200 and seen == [7]


def act(conn, iid, op, **fields):
    never = lambda *a, **k: pytest.fail("이 PC 에서 했다")  # noqa: E731
    return sessionacts.act(conn, iid, op, {"sid": [A], **{k: [v] for k, v in fields.items()}}, agents={}, agents_err="", agents_all=never,
                           registry=sessguard.registry_rows(), stop_session=never, resume=never, post=never)


def test_모델을_고쳤는지_모르면_못_고쳤다고_안_한다(road, conn, still, monkeypatch):  # noqa: F811
    iid = far(conn)
    Pc("w1").put(f"jobs/{A[:8]}/state.json", json.dumps({"state": "done", "sessionId": A, "cwd": "/w", "respawnFlags": ["--model", "sonnet"]}))
    road.say = lambda *a: None
    code, obj = act(conn, iid, "model", how="swap", model="opus", effort="high")
    assert (code, obj) == (502, {"error": sessionacts.FLAGS_UNSURE, "killed": False}) and road.names() == ["job"]
    form = {"model": ["opus"], "effort": ["high"], "fm": ["sonnet"], "fe": [""], "sid": [A]}
    assert talkacts.undo(conn, iid, form, registry=sessguard.registry_rows())[1]["session"] == "unsure"
    road.say = lambda *a: ("done", {"ok": False})
    assert talkacts.undo(conn, iid, form, registry=sessguard.registry_rows())[1]["session"] == "failed"


# ── /code 우편 ─────────────────────────────────────────────────────────────

def mail(conn, iid, agents=(), **target):
    p = codesend.clean({"items": [{"repo": "r", "ref": "b", "path": "a.py", "start": 1, "end": 1}], "target": {**target, "issue": str(iid)}})
    return codesend.send(p, agents=list(agents), where={}, conn=conn, launch=None, resume=RESUME, agents_all=None, agents_all_err="안 물었다")


def test_코드_우편은_그_PC_의_우편함으로_가고_못_보는_것은_안_싣는다(road, conn, still):  # noqa: F811
    iid = far(conn, far_row(A))
    live = bound_agent(A, pc="w1", pid="w1:4242")
    code, obj = mail(conn, iid, [live], mode="session", sid=A)
    assert code == 200 and obj["ok"] and obj["mid"] == "" and "w1" in obj["note"] and road.names() == ["code_mail"]
    assert "관제소 PC" in road.did[0][1]["full"] and "같은 머신" not in road.did[0][1]["full"]
    assert "살아 있다" in mail(conn, iid, [live], mode="resume", bg=A[:8])[1]["error"]


@pytest.mark.parametrize("say,ok,word", [(None, False, "모른다"), (("done", {"ok": False, "out": "안 된다", "id8": "", "stray": ""}), False, "실패"),
                                         (BUSY, True, "이미 돌고"), (..., True, "w1 의 우편함")])
def test_끝난_세션에_보낸_코드는_폴더를_이_PC_에서_안_찾는다(road, conn, still, say, ok, word):  # noqa: F811
    good, iid = road.say, far(conn)
    road.say = lambda name, a: say if name == "resume" and say is not ... else good(name, a)
    code, obj = mail(conn, iid, mode="resume", bg=A[:8])
    assert (code, obj["ok"], obj["mid"], obj["sid"]) == (200, ok, "", A) and word in obj["note"]        # 우편은 들어갔다 — 바구니를 비운다
    assert road.names() == ["code_mail", "resume"] and road.did[1][1]["cwd"] == "/only/on/w1"


def test_코드_화면의_후보는_이_이슈의_닿는_세션이다(road, conn, tmp_path):  # noqa: F811
    iid = far(conn, far_row(A))
    wt = str(tmp_path)
    ref = f"worktree-i{iid}-x"
    mine, other = (bound_agent(s, pc="w1", pid="w1:1", cwd=wt) for s in (A, B))

    def rows(agents):
        return [(r["bg"], r["mode"], r["name"].endswith("w1"), r["why"]) for r in codesend.targets_response(ref, wt, agents, {}, conn)["rows"]]
    assert rows([mine, other]) == [(A[:8], "session", True, codesend._why(False, True, False))]
    assert [r[:2] for r in rows([])] == [(A[:8], "resume")]
    road.tell(up=False)
    assert rows([mine, other]) == [] and rows([]) == []


# ── 강제로 넘어가기 ────────────────────────────────────────────────────────

@pytest.mark.parametrize("alive", [True, False])
def test_앞_회차가_닿는_PC_에서_돌았으면_받고_끊기면_끄기_앞에서_거절한다(road, conn, still, here, alive):  # noqa: F811
    """새 회차는 그 PC 에서 뜬다(`test_far_relay`). 이 PC 에 산 옛 세션이 있어도 끊긴 동안에는 그것부터 끄지 않는다."""
    no = lambda *a, **k: pytest.fail("끄거나 띄웠다")  # noqa: E731
    iid = issue(conn, B)
    here(B)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    Pc("w1").live(*([far_row(A)] if alive else []))
    press = {"confirm_state": ["idle"], "text": ["첫 글"]}
    assert forcerelay.preview(conn, iid)[0] == 200
    code, obj = forcerelay.handle_post(iid, press, [], spawn=lambda rid: None)
    assert code == 202
    road.tell(up=False)
    assert forcerelay.run(obj["id"], deps=forcerelay.Deps()._replace(stop=no, kill=no, launch=no, lookup=lambda s: None), conn=conn) == "failed"
    code, obj = forcerelay.handle_post(iid, press, [], spawn=no)
    assert (code, obj["code"], obj["elsewhere"]) == (409, "elsewhere", "w1") and forcerelay.preview(conn, iid)[0] == 409
    assert road.did == []


# ── 조수 ───────────────────────────────────────────────────────────────────

@pytest.fixture
def sec(road, conn):  # noqa: F811
    """w1 에서 도는 열린 조수."""
    good = road.say
    road.say = lambda name, a: ("done", {"ok": False, "id": None}) if name == "mark" else good(name, a)
    pcs.add(conn, {"name": "w1", "ssh": "me@h", "slots": 1, "session_slots": 1, "jobs": "session", "on_mode": "always", "rank": 1, "only_on_power": 0,
                   "only_on_net": "", "wd_dir": ""}, 1_800_000_000.0)          # 등록에서 지운 PC 로 읽히지 않게
    iid = secretary._create(conn, repos.NO_REPO)["id"]
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    Pc("w1").live(far_row(A)).record(A)
    return iid


def test_새벽_교체는_그_PC_의_조수에_글을_넣는다(road, conn, still, sec):  # noqa: F811
    how, line, bg = secretary.renew(conn, iid=sec)
    assert (how, bg) == ("ok", A[:8]) and road.names()[-1] == "chat" and "{wd_bin}" in road.did[-1][1]["text"], line


@pytest.mark.parametrize("at", ["앞", "mark", "chat"])
def test_닫힌_길의_교체는_기다렸다_끝에_PC_를_댄다(road, conn, still, sec, at):  # noqa: F811
    if at == "앞":
        road.tell(up=False)
    good = road.say
    road.say = lambda name, a: (road.tell(up=False), ("refused", {"code": "away", "reason": "맞추는 중"}))[1] if name == at else good(name, a)
    how, line, bg = secretary.renew(conn, iid=sec)
    assert (how, bg) == ("busy", A[:8]) and "w1" in line
    p = {"bg": bg, "iid": sec, "give_up": "9999"}
    assert secretary.run_renew(p)[1] == "held"
    assert secretary.run_renew({**p, "give_up": "0"})[1] == "failed" and "w1" in tracker.logs(conn, sec)[0]["text"]


def test_닫힌_이슈의_산_조수는_여기서_멈추라고_한다(road, conn, sec):  # noqa: F811
    tracker.update(conn, sec, state="done")
    why = secretary._guard(conn, None, repos.NO_REPO).reason
    assert "w1 에 아직 살아 있다" in why and "볼 수만" not in why


def temp(conn):
    import test_tempsec as t
    parent = t._sec(conn)
    cid = t._temp(conn, parent)
    tracker.add_session(conn, cid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    return tracker.get(conn, cid)


@pytest.mark.parametrize("lost", [True, False])
def test_닿지_않는_PC_의_임시_조수를_끝났다고_안_센다(road, conn, lost):  # noqa: F811
    row = temp(conn)
    Pc("w1").live(age=60 if lost else 0)
    tempsec._MISSING.clear()
    for _tick in range(tempsec.LOST_MISSES + 1):
        tempsec._check_lost(conn, row, sessguard.registry_rows(), set())
    assert tempsec._said(conn, row, tempsec.LOST_HEAD, f"결과 없이 끝났다 — 세션 {A[:8]}") is not lost


@pytest.mark.parametrize("shut", [True, False])
def test_늦게_남은_임시_조수는_닿는_PC_면_끈다(road, conn, shut):  # noqa: F811
    row, did = temp(conn), []
    Pc("w1").live(far_row(A, name=f"#{row['id']} 부탁"))
    road.tell(up=not shut)
    tempsec._stop_late(conn, row, sessguard.registry_rows(), lambda bg: did.append(bg) or (True, ""))
    assert did == ([] if shut else [A[:8]])


@pytest.mark.parametrize("alive", [True, False])
def test_빼_둔_PC_에서_한도로_선_것은_산_세션만_깨운다(road, conn, still, limited, alive):  # noqa: F811
    """꺼진 세션을 이어 띄우는 것은 빼 두기를 풀 때까지 기다린다."""
    iid = far(conn, *([far_row(A)] if alive else []))
    conn.execute("UPDATE issue SET tags='repo:aa' WHERE id=?", (iid,))
    conn.commit()
    pcs.set_off(conn, "w1", pcs.OFF_UNTIL_ON, "나", 1_800_000_000.0)
    assert tick(conn, limited)[0] == int(alive) and road.names() == (["chat"] if alive else [])
    if not alive:
        pcs.set_off(conn, "w1", 0, "나", 1_800_000_000.0)
        assert tick(conn, limited)[0] == 1 and road.names() == ["resume"]
