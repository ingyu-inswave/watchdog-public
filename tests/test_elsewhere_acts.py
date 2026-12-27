"""이슈 #20676 — 화면 처리기와 배치가 다른 PC 의 세션을 만나면 아무것도 안 하고 말한다. 본체의 시험은 `test_elsewhere.py` 다."""
import json
import os

import pytest

import batch
import chatsched
import claude_run
import codesend
import console
import coord
import dispatch
import forcerelay
import issues
import limitwake
import merge_worker
import notify
import peersock
import permask
import plainchat
import repos
import secretary
import sessguard
import sessionacts
import sessionchat
import sessionctl
import sessionwake
import teampromote
import teamschema
import tempsec
import tracker
import transcript
import test_chatsched as cs
from test_elsewhere import AWAY, FAR, FAR_START, quiet, smash_root  # noqa: F401 — 픽스처
from test_mirror_read import signed, A, B, C, Pc, bound_agent, far_row, here, issue, local_record, wd  # noqa: F401 — 픽스처

NO = {"error": AWAY, "elsewhere": "w1"}
LOST = "w1 이 닿지 않는다(3분 전 값) — 그 PC 의 세션이 도는지 모른다"


def never(what):
    return lambda *a, **k: pytest.fail(what)


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(notify, "emit", lambda kind, title, **kw: out.append((kind, title, kw.get("body", ""))) or 1)
    return out


@pytest.fixture
def still(conn):
    """시험이 끝날 때까지 DB 에 쓴 것이 없어야 한다."""
    def mark():
        n = conn.total_changes
        return lambda: conn.total_changes == n
    return mark


def far(conn, *alive, sid=A, age=0):
    iid = issue(conn, sid, pc="w1")
    Pc("w1").live(*alive, age=age)
    return iid


def logs(conn, iid):
    return [r["text"] for r in tracker.logs(conn, iid)]


# ── 답 하나 ────────────────────────────────────────────────────────────────

def test_거절의_꼴(wd, conn, here):  # noqa: F811
    assert sessguard.elsewhere_answer(A) is None
    far(conn, far_row(A))
    here(B)
    assert sessguard.elsewhere_answer(A) == sessguard.elsewhere_answer(bg=A[:8]) == (409, NO) and sessguard.elsewhere_answer(B) is None
    Pc("w1").age(180)
    assert sessguard.elsewhere_answer(A) == (409, {"error": LOST, "elsewhere": "w1"})


def test_못_읽으면_502(wd):  # noqa: F811
    smash_root(wd)
    code, obj = sessguard.elsewhere_answer(A)
    assert code == 502 and "거울을 못 읽었다" in obj["error"] and "elsewhere" not in obj


# ── 대화 패널 ──────────────────────────────────────────────────────────────

def _act(conn, iid, op, sid=A, **fields):
    kw = {k: fields.pop(k) for k in ("stop_session", "resume", "post") if k in fields}
    return sessionacts.act(conn, iid, op, {"sid": [sid], **{k: [v] for k, v in fields.items()}}, agents={}, agents_err="",
                           agents_all=kw.pop("agents_all", never("목록을 물었다")), registry=sessguard.registry_rows(),
                           **{"stop_session": never("껐다"), "resume": never("이어 띄웠다"), "post": never("글을 넣었다"), **kw})


@pytest.mark.parametrize("alive", [True, False])
@pytest.mark.parametrize("op", ["stop", "stop/cancel", "kill", "kill-answer", "card", "resend", "model"])
def test_패널_조작은_409_이고_아무것도_안_쓴다(wd, conn, quiet, still, monkeypatch, op, alive):  # noqa: F811
    monkeypatch.setattr(permask, "card_of", lambda *a, **k: ({"input": {"questions": []}}, None))
    iid = far(conn, *([far_row(A, status="busy")] if alive else []))
    clean = still()
    assert _act(conn, iid, op, mid="m1", picks="[]", how="swap", model="opus", effort="high") == (409, NO) and clean()


def test_훅_행이_있는_카드는_DB_에만_답한다(wd, conn, quiet, monkeypatch):  # noqa: F811
    monkeypatch.setattr(permask, "card_of", lambda *a, **k: ({"input": {"questions": []}}, {"id": 7}))
    monkeypatch.setattr(permask, "answer_card", lambda *a, **k: (True, ""))
    monkeypatch.setattr(sessionacts, "card_answers", lambda *a: {})
    assert _act(conn, far(conn, far_row(A)), "card", picks="[]") == (200, {"ok": True, "state": "answered"})


def test_이_PC_의_세션은_그대로_멈추고_꺼진다(wd, conn, here, tmp_path):  # noqa: F811
    Pc("w1").live(far_row(B))
    iid = issue(conn, A)
    here(A, status="busy")
    os.makedirs(os.path.join(sessionctl.root(), A))
    with open(os.path.join(sessionctl.root(), A, "cap"), "w") as f:
        f.write(sessionctl.GATE_VERSION)
    assert _act(conn, iid, "stop")[1]["ok"] and sessionctl.marker(A)
    assert _act(conn, iid, "stop/cancel") == (200, {"ok": True}) and sessionctl.marker(A) is None
    did = []
    assert _act(conn, iid, "kill", stop_session=lambda bg: did.append(bg) or (True, "stopped"))[1]["ok"] and did == [A[:8]]


# ── 글 보내기 ──────────────────────────────────────────────────────────────

def _send(conn, iid, sid=A, **kw):
    return sessionchat.send(conn, iid, {"sid": [sid], "text": ["글"]}, [], agents={}, agents_err="",
                            **{"agents_all": never("목록을 물었다"), "resume": never("이어 띄웠다"), "post": never("글을 넣었다"), **kw})


@pytest.mark.parametrize("alive", [True, False])
def test_대화_보내기는_409_이고_행도_없다(wd, conn, quiet, still, monkeypatch, alive):  # noqa: F811
    monkeypatch.setattr(claude_run, "unarchive", never("되돌렸다"))
    iid = far(conn, *([far_row(A)] if alive else []))
    clean = still()
    assert _send(conn, iid) == (409, NO)
    assert _send(conn, iid, hold_on_limit=True, limit=lambda *a: True) == (409, NO)      # 기다려도 못 가는 글을 예약으로 받지 않는다
    assert clean() and not tracker.session_chats(conn, iid, A)


@pytest.mark.parametrize("alive", [True, False])
def test_들고_있을_글도_다른_PC_면_받지_않는다(wd, conn, quiet, still, alive):  # noqa: F811
    iid = far(conn, *([far_row(A)] if alive else []))
    clean = still()
    assert _send(conn, iid, hold=5, wake_async=True) == (409, NO) and clean()


@pytest.mark.parametrize("fields", [{}, {"how": "all"}])
def test_이미_간_글의_취소와_모두_멈춤은_409_다(wd, conn, quiet, still, fields):  # noqa: F811
    iid = far(conn, far_row(A, status="busy"))
    tracker.add_session_chat(conn, iid, A, "c0000001", "socket", "글", [], state="sent")
    clean = still()
    assert _act(conn, iid, "mine/undo", mid="c0000001", **fields) == (409, NO) and clean()


def test_다른_PC_의_글에는_멈춤과_끄기를_그리지_않는다(wd, conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sessionctl, "stoppable", lambda *a: True)
    reg = {"sid": A, "pid": 1, "status": "busy"}
    acts = sessionchat.acts_of(conn, A, reg, job=False, path="", moved=None)
    assert acts.can_stop and acts.can_kill and acts.busy
    acts = sessionchat.acts_of(conn, A, {**reg, "pc": "w1"}, job=False, path="", moved=None)
    assert not (acts.can_stop or acts.can_kill or acts.stopping) and acts.busy


def test_닿지_않는_PC_면_그렇게_말하고_못_읽으면_502(wd, conn, quiet):  # noqa: F811
    iid = far(conn, age=180)
    assert _send(conn, iid) == (409, {"error": LOST, "elsewhere": "w1"})


def test_마킹은_화면을_찍기_전에_거절한다(wd, conn, quiet, still, monkeypatch):  # noqa: F811
    iid = far(conn, far_row(A))
    monkeypatch.setattr(sessionchat, "own_url", lambda base, path: "http://x" + path)
    agents = {A[:8]: bound_agent(A, pid="w1:4242", pc="w1")}
    clean = still()
    got = sessionchat.send_mark(conn, iid, json.dumps({"path": "/issues", "memo": "여기", "vw": 390, "vh": 800}),
                                agents=agents, agents_err="", base="http://x", capture=never("화면을 찍었다"),
                                resume=never("이어 띄웠다"), agents_all=never("목록을 물었다"))
    assert got == (409, NO) and clean()


def test_이_PC_의_끝난_세션은_그대로_깨운다(wd, conn, local_record):  # noqa: F811
    iid = issue(conn, A)
    local_record(A)
    Pc("w1").live(far_row(B))
    started = []
    code, obj = _send(conn, iid, agents_all=lambda: ([{"sid": A, "cwd": "/tmp"}], ""), spawn=started.append)
    assert (code, obj.get("state"), len(started)) == (200, "waking", 1), obj
    sessionwake._jobs.pop(A, None)
    sessionchat._release_wake(A, False)


# ── 예약 발송 ──────────────────────────────────────────────────────────────

SID = cs.sd.SID


def _sched_far(conn, tmp_path, monkeypatch, **pc):
    iid = cs._ready(conn, tmp_path, monkeypatch)
    cid, p = cs._sched(conn, iid)
    w1 = Pc("w1").live(far_row(SID), **pc)
    env, notes = cs._Env(tmp_path, live=False), []

    def run(**kw):
        return cs._run(env, p, notes=notes, lookup=peersock.lookup, registry=sessguard.registry_rows(), **kw)
    return iid, cid, w1, env, notes, run


@pytest.mark.parametrize("limited", [True, False])
def test_예약_발송은_길이_없는_PC_면_실패하지_않고_기다린다(wd, conn, quiet, tmp_path, monkeypatch, limited):  # noqa: F811
    iid, cid, _w1, env, notes, run = _sched_far(conn, tmp_path, monkeypatch)
    n = len(cs._jobs(conn))
    _val, state, _got = run(limit=lambda *a: limited)
    row = tracker.session_chat_row(conn, iid, cid)
    assert (state, row["state"], row["reason"]) == ("held", "sched", chatsched.LIMIT if limited else "") and not notes
    assert len(cs._jobs(conn)) == n and not env.posts and not env.resumes and not env.spawned


def test_예약_발송은_모르는_PC_면_다시_본다(wd, conn, quiet, tmp_path, monkeypatch):  # noqa: F811
    iid, cid, w1, env, notes, run = _sched_far(conn, tmp_path, monkeypatch, age=180)
    n = len(logs(conn, iid))
    for _tick in range(3):
        _val, state, got = run()
        assert (state, got) == ("held", {"retry_sec": chatsched.RETRY_SEC, "reason": LOST})
    assert tracker.session_chat_row(conn, iid, cid)["state"] == "sched" and not notes and len(logs(conn, iid)) == n
    w1.live(far_row(SID))
    assert run()[1:] == ("held", {"retry_sec": chatsched.RETRY_SEC, "reason": AWAY}) and not notes     # 거울은 새것인데 부탁의 길이 없다


def test_지금_보내기는_409_이고_글은_그대로다(wd, conn, quiet, still, tmp_path, monkeypatch):  # noqa: F811
    iid, cid, _w1, env, _notes, _run = _sched_far(conn, tmp_path, monkeypatch)
    row, d = tracker.session_chat_row(conn, iid, cid), env.deps(lookup=peersock.lookup, registry=sessguard.registry_rows())
    clean = still()
    for limited in (True, False):
        assert chatsched.fire_now(conn, iid, row, d, now=cs.AT, limit=lambda *a, v=limited: v) == (409, NO)
    assert clean()


@pytest.mark.parametrize("limited", [True, False])
def test_받아쓴_음성도_길이_없는_PC_면_기다린다(wd, conn, quiet, tmp_path, monkeypatch, limited):  # noqa: F811
    import test_chatstt as ct
    env = cs._Env(tmp_path, live=False)
    env.iid, env.notes = cs._ready(conn, tmp_path, monkeypatch), []
    cid, p = ct._voice(conn, env, sid=SID)
    Pc("w1").live(far_row(SID))
    n = len(ct._jobs(conn))
    ct._run(env, p, limit=lambda *a: limited, lookup=peersock.lookup, registry=sessguard.registry_rows())
    row = ct._row(conn, cid)
    assert (row["state"], row["reason"]) == (("sched", chatsched.LIMIT) if limited else ("stt", "")) and not env.notes
    assert len(ct._jobs(conn)) == n + (0 if limited else 1)


# ── /code 보내기 ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("alive", [True, False])
@pytest.mark.parametrize("target", [{"mode": "session", "sid": A}, {"mode": "resume", "sid": A}, {"mode": "resume", "bg": A[:8]}])
def test_코드_보내기는_우편도_안_넣는다(wd, conn, quiet, still, monkeypatch, target, alive):  # noqa: F811
    monkeypatch.setattr(dispatch, "post_code_mail", never("우편을 넣었다"))
    iid = far(conn, *([far_row(A)] if alive else []))
    clean = still()
    p = codesend.clean({"items": [{"repo": "r", "ref": "b", "path": "a.py", "start": 1, "end": 1}], "target": {**target, "issue": str(iid)}})
    assert codesend.send(p, agents=[], where={}, conn=conn, launch=None, resume=never("이어 띄웠다"), agents_all=[]) == (409, NO) and clean()


# ── 잡 파일 ────────────────────────────────────────────────────────────────

FIVE = [lambda: claude_run.unarchive(A[:8]), lambda: claude_run.rename_session(A[:8], 7), lambda: claude_run.set_session_name(A[:8], "새"),
        lambda: claude_run.set_respawn_opts(A[:8], "opus", "high"), lambda: claude_run.strip_issue_tag(A[:8])]


@pytest.mark.parametrize("fn", FIVE)
@pytest.mark.parametrize("archived", [True, False])
def test_잡_파일을_고치는_다섯(wd, conn, tmp_path, monkeypatch, fn, archived):  # noqa: F811
    """여기서 일하다 옮겨 간 세션의 잡 폴더가 남아 있다."""
    jobs, arch = tmp_path / "j" / "jobs", tmp_path / "j" / "arch"
    monkeypatch.setattr(claude_run, "jobs_dir", lambda: str(jobs))
    monkeypatch.setattr(claude_run, "jobs_archive_dir", lambda: str(arch))
    d = (arch if archived else jobs) / A[:8]
    d.mkdir(parents=True)
    text = json.dumps({"name": "#3 옛", "respawnFlags": ["--model", "sonnet"]})
    (d / "state.json").write_text(text)
    issue(conn, A, pc="w1")
    w1 = Pc("w1").live(far_row(A))
    assert fn() is False and (d / "state.json").read_text() == text
    w1.live()
    conn.execute("UPDATE issue_session SET pc=''")
    conn.commit()
    assert fn() is True


def test_폴더를_준_부름은_그_폴더만_본다(wd, conn, tmp_path):  # noqa: F811
    far(conn, far_row(A))
    (tmp_path / A[:8]).mkdir()
    (tmp_path / A[:8] / "state.json").write_text('{"name": "옛"}')
    assert claude_run.rename_session(A[:8], 7, jobs_dir=str(tmp_path)) is True


# ── 새 세션으로 넘어가기 ───────────────────────────────────────────────────

def _relay(conn, iid):
    return forcerelay.handle_post(iid, {"confirm_state": ["idle"], "text": ["첫 글"]}, [], spawn=never("넘기기를 띄웠다"))


def test_넘어가기는_다른_PC_의_세션이면_거절한다(wd, conn, quiet, still):  # noqa: F811
    iid = far(conn, far_row(A))
    clean, want = still(), (409, {**NO, "code": "elsewhere"})
    assert _relay(conn, iid) == want == forcerelay.preview(conn, iid) and clean()
    assert not tracker.relay_active(conn, iid) and not tracker.parked_chats(conn, iid)


@pytest.mark.parametrize("age, why", [(180, LOST), (0, AWAY)])
def test_넘어가기는_다른_PC_때문에_못_띄울_이슈를_산_세션이_없다고_하지_않는다(wd, conn, quiet, still, age, why):  # noqa: F811
    """w1 의 마지막 값에 세션이 없어도 「다시 띄우기를 쓴다」는 거짓이다 — 다시 띄우기도 거절된다."""
    iid = far(conn, age=age)
    clean, want = still(), (409, {"error": why, "elsewhere": "w1", "code": "elsewhere"})
    assert _relay(conn, iid) == want == forcerelay.preview(conn, iid) and clean()


def test_넘어가기는_끈_뒤에_못_띄울_이슈면_끄기_전에_거절한다(wd, conn, quiet, here):  # noqa: F811
    """옛 세션은 여기 살아 있고 가장 새 세션은 w1 에서 끝났다. 다리가 없어 w1 에 못 띄운다."""
    iid = issue(conn, B)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    here(B)
    Pc("w1").live()
    assert _relay(conn, iid) == (409, {"error": AWAY, "elsewhere": "w1", "code": "elsewhere"})


def test_누른_뒤에_옮겨_갔으면_하나도_안_끈다(wd, conn, here):  # noqa: F811
    iid = issue(conn, B)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    here(B)
    Pc("w1").live(far_row(A))
    rid = tracker.relay_begin(conn, iid, {"old_bg": B[:8], "old_sid": B})
    tracker.relay_set(conn, rid, "asked", olds=[[B[:8], B], [A[:8], A]], sec=True)
    deps = forcerelay.Deps()._replace(stop=never("정지를 보냈다"), kill=never("끝냈다"), launch=never("띄웠다"), lookup=lambda sid: None)
    assert forcerelay.run(rid, deps=deps, conn=conn) == "failed"
    d = tracker.relay_by_id(conn, rid)["d"]
    assert (d["fail"], d["why"]) == ("stop", AWAY)
    assert forcerelay._stop_one(A[:8], deps, never("단계를 바꿨다")) == AWAY


def test_다른_PC_가_있어도_이_PC_의_이슈는_넘어간다(wd, conn, here):  # noqa: F811
    iid = issue(conn, B)
    here(B)
    Pc("w1").live(far_row(A))
    assert forcerelay._away(conn, iid, None) is None


def test_다른_PC_가_없으면_넘어가기_판정에_SQL_이_없다(wd, conn, here):  # noqa: F811
    iid = issue(conn, B)
    here(B)
    assert not sessguard.has_far()
    rows, seen = sessguard.registry_rows(), []
    conn.set_trace_callback(seen.append)
    assert forcerelay._away(conn, iid, None) is None and sessguard.start_elsewhere(conn, iid, rows) == ("", "")
    assert sessguard.stop_elsewhere(conn, iid, rows, []) == ("", "") and plainchat._elsewhere(conn, iid) == ""
    conn.set_trace_callback(None)
    assert seen == []


# ── 끄고 띄우는 길 ─────────────────────────────────────────────────────────

def test_자동_발사는_어차피_못_띄울_이슈의_쉬는_세션을_안_끈다(wd, conn, here):  # noqa: F811
    iid = issue(conn, B)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    here(B)
    w1 = Pc("w1").live()
    assert sessguard.clear_for_launch(conn, iid, owned={B[:8]}, stop=never("정지를 보냈다")) == (False, FAR_START)
    assert issues._stop_with_look(conn, iid) == (False, "w1 에 지금 일을 시킬 수 없다 — 다리가 이어지지 않았다", "far")
    conn.execute("UPDATE issue_session SET pc=''")
    conn.commit()
    w1.live(far_row(C))

    def stop(bg):
        here.alive.clear()
        os.unlink(os.path.join(sessguard.root(), next(n for n in os.listdir(sessguard.root()) if n.endswith(".json"))))
        return True, "stopped"
    assert sessguard.clear_for_launch(conn, iid, owned={B[:8]}, stop=stop) == (True, "stopped")


def _no_trust(monkeypatch):
    def no(*a, **k):
        raise repos.NoLaunchRepo("폴더 신뢰가 없다", "폴더 신뢰가 없다")
    monkeypatch.setattr(dispatch, "launch_place", no)
    monkeypatch.setattr(repos, "pick", never("저장소를 붙였다"))
    monkeypatch.setattr(repos, "repo_key_for", lambda *a, **k: "")


@pytest.mark.parametrize("alive", ["없음", "여기", "거기"])
@pytest.mark.parametrize("form", [{}, {"quick": "1"}, {"stop_first": "1"}, {"quick": "1", "stop_first": "1"}, {"quick": "1", "fold": "1"}])
def test_띄우기는_어느_길이든_폴더보다_다른_PC_를_먼저_말한다(wd, conn, here, still, monkeypatch, form, alive):  # noqa: F811
    """저장소를 고르고 눌러도 꼬리표를 안 붙이고, 멈추고 다시 띄우기는 여기서 쉬는 옛 세션을 안 끈다."""
    _no_trust(monkeypatch)
    monkeypatch.setattr(sessguard, "stop_confirm", never("껐다"))
    iid = issue(conn, B)
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    if alive == "여기":
        here(B)
    Pc("w1").live(*([far_row(A)] if alive == "거기" else []))
    clean = still()
    code, page, loc = issues.handle_session_launch(iid, {"repo": ["none"], **{k: [v] for k, v in form.items()}})
    assert code == 409 and clean()
    if "quick" in form:
        assert "look=far" in loc and not page
    else:
        assert "w1" in page and "폴더 신뢰" not in page and not loc and "멈추고 다시 띄우기</button>" not in page


def test_이_PC_의_이슈는_저장소를_먼저_본다(wd, conn, here, monkeypatch):  # noqa: F811
    iid = issue(conn, B)
    Pc("w1").live(far_row(A))
    _no_trust(monkeypatch)
    monkeypatch.setattr(issues, "_pick_on_launch", lambda *a: "폴더 신뢰가 없다")
    assert "폴더 신뢰" in issues.handle_session_launch(iid, {"repo": ["none"]})[1]


def test_손_발사_화면은_까닭을_보이고_멈추기_단추가_없다(wd, conn):  # noqa: F811
    iid = far(conn, far_row(A))
    v = sessguard.check_start(conn, iid)
    page = issues._guard_page(iid, tracker.get(conn, iid), {}, v)
    assert issues._guard_look(v) == "far" and "w1 에서 이어라" in page and "stop_first" not in page and "말 걸기" not in page
    Pc("w1").live()
    v = sessguard.check_start(conn, iid)
    assert issues._guard_look(v, stop_first=True) == "far" and FAR_START in issues._guard_page(iid, tracker.get(conn, iid), {}, v)
    import next_view
    assert set(issues.LOOKS) == set(next_view.LOOK_TEXT)


# ── 끄기 단추 ──────────────────────────────────────────────────────────────

def test_이슈와_세션_목록의_끄기는_409_다(wd, conn, quiet, still, monkeypatch):  # noqa: F811
    iid = far(conn, far_row(A))
    monkeypatch.setattr(console, "live_agents", never("목록을 물었다"))
    clean = still()
    for code, page, loc in (issues.handle_session_kill(iid, {"bg_id": [A[:8]]}), console.handle_sessions_stop({"bg_id": [A[:8]]})):
        assert code == 409 and AWAY in page and loc == ""
    assert clean()


def test_이_PC_의_세션은_끄기_단추로_꺼진다(wd, conn, here, monkeypatch):  # noqa: F811
    iid = issue(conn, B)
    here(B)
    Pc("w1").live(far_row(A))
    did = []
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: did.append(bg) or (True, "stopped"))
    assert issues.handle_session_kill(iid, {"bg_id": [B[:8]]})[::2] == (200, f"/issues/{iid}") and did == [B[:8]]


# ── 배치 ───────────────────────────────────────────────────────────────────

def test_한도로_선_push_세션이_다른_PC_면_말없이_접는다(wd, conn, quiet, sent, monkeypatch):  # noqa: F811
    far(conn, far_row(A))
    ok, why = batch.stop_limit_stopped(A[:8], "edge-push")
    assert not ok and AWAY in why and not sent
    monkeypatch.setattr(dispatch, "stop_session", lambda bg: (True, "stopped"))
    assert batch.stop_limit_stopped(B[:8], "edge-push")[0] and len(sent) == 1


def test_머지_대기자의_PC_가_닿지_않으면_글을_안_넣는다(wd, conn, quiet, monkeypatch):  # noqa: F811
    monkeypatch.setattr(batch, "_post_to_live", never("글을 넣었다"))
    how, why, caller = batch._wake_waiter_live(conn, far(conn, far_row(A)), "착지했다")
    assert (how, caller) == ("far", "") and "w1 이 닿지 않아 기다린다" in why


def test_한도_깨우기는_다른_PC_의_배치_세션을_뺀다(wd, conn, local_record, monkeypatch):  # noqa: F811
    far(conn)
    for sid in (A, B):
        local_record(sid)
    monkeypatch.setattr(transcript, "limit_case", lambda rows: "limit")
    got = limitwake.collect_live(
        conn, registry=sessguard.registry_rows, agents_all=lambda: [{"id": s[:8], "sid": s, "cwd": "/w", "kind": "bg"} for s in (A, B)],
        batch_runs=lambda c, key: (A[:8], B[:8]), catalog={"k": {"action": "session"}}, live_of=lambda *a: None)
    assert [x["sid"] for x in got] == [B]


def test_수리_세션은_닿지_않는_동안_안_뜨고_한_번만_말한다(wd, conn, quiet, sent, monkeypatch, tmp_path):  # noqa: F811
    iid = far(conn, age=180)
    monkeypatch.setattr(merge_worker, "_spec", lambda row: {"path": str(tmp_path)})
    monkeypatch.setattr(merge_worker, "_worktree_for", lambda *a, **k: str(tmp_path))
    monkeypatch.setattr(dispatch, "run_claude", never("띄웠다"))
    rid = tracker.merge_req_create(conn, iid, "b", "초록", repo="claude")
    tracker.merge_req_mark(conn, rid, "failed", "충돌")
    merge_worker.launch_repair(tracker.merge_req(conn, rid), "conflict", "충돌")
    held, = [x for x in logs(conn, iid) if x.startswith("[머지 수리 보류]")]
    assert merge_worker.HELD_FAR_TAIL in held and "산 세션이 끝나면" not in held and len(sent) == 1
    n = len(logs(conn, iid))
    for _tick in range(3):
        out = merge_worker.sweep_held_repairs(conn)
        assert (out["relaunched"], out["waiting"]) == (0, 1)
    assert len(logs(conn, iid)) == n and len(sent) == 1


def test_이어달리기_줄에_관제소에서_띄우라는_말이_없다(wd, conn, quiet):  # noqa: F811
    iid = far(conn)
    assert issues._continue_round(conn, iid, A[:8]) == "미발사 — w1 이 닿지 않아 기다린다" + issues.PC_PARK_TAIL


# ── 조수와 조정자 ──────────────────────────────────────────────────────────


def _temp(conn):
    import test_tempsec as t
    sec = t._sec(conn)
    cid = t._temp(conn, sec)
    tracker.add_session(conn, cid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    return sec, cid


@pytest.mark.parametrize("age,want", [(0, AWAY), (180, LOST)])
def test_임시_조수_접기는_닫지도_않는다(wd, conn, quiet, still, age, want):  # noqa: F811
    _sec, cid = _temp(conn)
    Pc("w1").live(far_row(A), age=age)
    clean = still()
    code, text = tempsec.fold(conn, cid, stop=never("껐다"))
    assert code == 409 and want in text and clean() and tracker.get(conn, cid)["state"] == "open"


def test_임시_조수_넘기기는_409_다(wd, conn, still):  # noqa: F811
    sec, cid = _temp(conn)
    Pc("w1").live(far_row(A))
    c = tracker.add_session_chat(conn, sec, B, "m-1", "socket", "글", [], state="unsure")
    conn.execute("UPDATE issue_session_chat SET child_id=? WHERE id=?", (cid, c))
    conn.commit()
    clean = still()
    assert tempsec.pass_back(conn, sec, "m-1", stop=never("껐다")) == (409, {"error": f"{AWAY}. 넘기지 않았다", "elsewhere": "w1"}) and clean()


def test_늦은_임시_조수_쓸기는_다른_PC_의_것을_건너뛴다(wd, conn, here):  # noqa: F811
    _sec, cid = _temp(conn)
    Pc("w1").live(far_row(A, name=f"#{cid} 부탁"))
    here(B, name=f"#{cid} 부탁")
    did = []
    tempsec._stop_late(conn, tracker.get(conn, cid), sessguard.registry_rows(), lambda bg: did.append(bg) or (True, ""))
    assert did == [B[:8]]


def test_조수_교체는_닿지_않는_PC_면_기다린다(wd, conn, quiet, monkeypatch):  # noqa: F811
    iid = far(conn, far_row(A))
    monkeypatch.setattr(secretary, "_open_secretary", lambda c, i: tracker.get(c, i))
    for alive in ([far_row(A)], []):
        Pc("w1").live(*alive)
        how, line, bg = secretary.renew(conn, iid=iid, launch=never("띄웠다"), post=never("글을 넣었다"))
        assert (how, bg) == ("busy", A[:8] if alive else "") and "w1" in line


def test_조정자가_다른_PC_면_그렇게_말한다(wd, conn, quiet, sent):  # noqa: F811
    far(conn, far_row(A))
    slot = {"bg_id": A[:8], "sid": A, "gen": 1, "since": ""}
    got = coord._reach_slot(conn, slot, "글", registry=None, agents_all=never("목록을 물었다"), post=never("글을 넣었다"), resume=never("깨웠다"))
    assert got == ("elsewhere", AWAY)


def test_조정자_부르기와_배달의_글(wd, conn, quiet, monkeypatch):  # noqa: F811
    far(conn, far_row(A))
    iid = tracker.create(conn, "조정", size="M", tags=tracker.COORD_TAG)
    monkeypatch.setattr(tracker, "coord_slot", lambda c: {"bg_id": A[:8], "sid": A, "gen": 1, "since": ""})
    assert coord.call(conn, iid, who="시험") == (False, f"launch-blocked: 1세대 이슈 조정 세션 {A[:8]} — {AWAY}")
    frag = tracker.create(conn, "하위", size="S")
    tracker.coord_event_add(conn, iid, frag, "close", "닫혔다")
    told = []
    for _tick in range(coord.DELIVER_ALERT_TRIES + 3):
        assert coord.deliver_all(conn=conn, alert=lambda rows, why: told.append(why)) == "failed"
    assert told == [f"이슈 조정 세션 — {AWAY}"]


# ── 일반 대화 ──────────────────────────────────────────────────────────────

def _chat(conn, **cols):
    iid, _made = plainchat.create(conn, "안녕", repo="none", nonce="n1")
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    plainchat._set(conn, iid, turn="", **cols)
    return iid


@pytest.mark.parametrize("age,want", [(0, AWAY), (180, LOST)])
def test_대화는_기록이_아직_안_왔어도_여기서_새로_안_뜬다(wd, conn, monkeypatch, age, want):  # noqa: F811
    monkeypatch.setattr(issues, "_launch_core", never("띄웠다"))
    monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {})
    signed(conn, "w1")
    iid = _chat(conn)
    Pc("w1").live(age=age)
    before = dict(plainchat.get(conn, iid))
    with pytest.raises(plainchat.Refused, match=want.split("(")[0]):
        plainchat.restart(conn, iid, "다시")
    plainchat._set(conn, iid, fail_kind="glitch")
    with pytest.raises(plainchat.Refused, match=want.split("(")[0]):
        plainchat.start(conn, iid)
    with pytest.raises(plainchat.Refused, match="폴더는 그대로다"):
        plainchat._stop_old(conn, iid, plainchat.get(conn, iid))
    assert dict(plainchat.get(conn, iid)) == {**before, "fail_kind": "glitch"}


def test_이름이_같은_다른_PC_의_세션을_이_대화의_것으로_안_본다(wd, conn, monkeypatch):  # noqa: F811
    iid, _made = plainchat.create(conn, "안녕", repo="none", nonce="n1")
    row = {**bound_agent(C, name=plainchat.session_name("안녕"), startedAt="9999999999999")}
    for more, want in (({}, ("lost", C[:8])), ({"pc": "w1", "pid": "w1:9"}, ("", ""))):
        monkeypatch.setattr(issues, "_launch_agents", lambda *a, **k: {C[:8]: {**row, **more}})
        assert plainchat._running(conn, tracker.get(conn, iid)) == want


def test_대화_지우기는_하나도_안_끄고_거절한다(wd, conn, here, monkeypatch):  # noqa: F811
    monkeypatch.setattr(dispatch, "stop_session", never("껐다"))
    iid = _chat(conn, archived_at="2026-12-01T00:00:00")
    tracker.add_session(conn, iid, "t", claude_sid=B, bg_id=B[:8])
    here(B)
    Pc("w1").live(far_row(A))
    agents = {B[:8]: bound_agent(B), A[:8]: bound_agent(A, pid="w1:4242", pc="w1")}
    with pytest.raises(plainchat.Refused, match=AWAY):
        plainchat.delete(conn, iid, agents)
    assert plainchat.get(conn, iid) is not None


# ── 닫힌 조수·팀으로 올리기·기록 넘기기 ────────────────────────────────────

def _closed_secretary(conn, sid=A, pc="w1"):
    iid = secretary._create(conn, repos.NO_REPO)["id"]
    tracker.add_session(conn, iid, "t", claude_sid=sid, bg_id=sid[:8], pc=pc)
    tracker.update(conn, iid, state="done")
    return iid


def _hidden_why(conn):
    return secretary._guard(conn, None, repos.NO_REPO).reason


def test_닫힌_조수가_다른_PC_에_살아_있으면_거기서_멈추라고_한다(wd, conn):  # noqa: F811
    iid = _closed_secretary(conn)
    Pc("w1").live(far_row(A))
    assert _hidden_why(conn) == (f"#{iid} 의 조수(세션 {A[:8]})가 w1 에 아직 살아 있다 — 여기서는 볼 수만 있다. "
                                 "w1 에서 그 세션을 멈춰라")


def test_닫힌_조수의_PC_가_안_닿으면_마지막_값에_없어도_새로_안_만든다(wd, conn):  # noqa: F811
    iid = _closed_secretary(conn)
    Pc("w1").live(age=180)
    assert _hidden_why(conn) == f"#{iid} 의 조수가 아직 도는지 모른다 — {LOST}"
    Pc("w1").live(far_row(A), age=180)
    assert _hidden_why(conn) == f"#{iid} 의 조수(세션 {A[:8]})가 아직 살아 있을 수 있다 — {LOST}"
    Pc("w1").live()                                             # 닿는 PC 에서 끝났으면 새로 만든다
    assert secretary._guard(conn, None, repos.NO_REPO).ok


def test_뒤의_조수가_있으면_더_옛_조수의_PC_는_안_묻는다(wd, conn):  # noqa: F811
    """뒤의 조수는 만들 때 앞 조수를 묻고 났다 — 옛 조수마다 물으면 꺼 둔 PC 하나가 조수를 영영 못 만들게 한다."""
    _closed_secretary(conn)
    _closed_secretary(conn, sid=B, pc="")
    Pc("w1").live(age=180)
    assert secretary._guard(conn, None, repos.NO_REPO).ok


def test_팀으로_올리기는_안_닿는_PC_의_세션을_기다린다(wd, conn):  # noqa: F811
    teamschema.ensure_tables(conn)
    teamschema.ensure_confirmed(conn)
    iid = far(conn, age=180)
    assert teampromote._ready(conn, iid, sessguard.registry_rows()) is False
    Pc("w1").live()
    assert teampromote._ready(conn, iid, sessguard.registry_rows()) is True


def test_기록_넘기기는_다른_PC_의_세션을_건너_이_PC_의_세션에_넣는다(wd, conn):  # noqa: F811
    iid = issue(conn, B)
    tracker.update(conn, iid, tags="기술지원,repo:x")
    tracker.add_session(conn, iid, "t", claude_sid=A, bg_id=A[:8], pc="w1")
    Pc("w1").live(far_row(A))
    got = []

    def lookup(sid):
        if sid == A:
            raise peersock.Elsewhere("w1", AWAY)
        return {"sock": "/tmp/mine.sock"}

    def forward():
        return sessionchat.forward(conn, iid, text="글", lookup=lookup, post=lambda sock, body: got.append(sock),
                                   sock_exists=lambda p: True, registry=lambda: [])

    res, why = forward()
    assert (res, got) == ("sent", ["/tmp/mine.sock"]), why
    with conn:
        conn.execute("DELETE FROM issue_session WHERE issue_id=? AND claude_sid=?", (iid, B))
    assert forward() == ("fail", f"Elsewhere: {AWAY}") and got == ["/tmp/mine.sock"]
    assert logs(conn, iid)[-1] == f"{sessionchat.FORWARD_FAIL} Elsewhere: {AWAY}"
