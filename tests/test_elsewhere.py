"""이슈 #20676 — 다른 PC 에 있는 세션을 관제소 PC 가 끄거나 잇거나 또 띄우지 않는다."""
import os

import pytest

import dispatch
import launchgate
import mirror
import peersock
import sessguard
import tracker
import work
from test_mirror_read import A, B, C, Pc, far_row, here, issue, local_record, wd  # noqa: F401 — 픽스처

# 루트 conftest 가 발사 함수를 대역으로 바꾼다 — 진짜는 모듈 머리에서 잡아 둔다
STOP, RESUME = dispatch.stop_session, dispatch.resume_claude
FAR = "이 세션은 w1 에 있다 — 여기서는 볼 수만 있다"
AWAY = "w1 에 지금 일을 시킬 수 없다 — 다리가 이어지지 않았다"         # 이 파일의 w1 에는 다리가 없다. 다리가 있는 w1 은 `test_far_acts.py` 다


@pytest.fixture
def quiet(monkeypatch):
    """명령과 소켓이 하나도 안 나가야 한다."""
    monkeypatch.setattr(dispatch.subprocess, "run", lambda *a, **k: pytest.fail("명령을 냈다"))
    monkeypatch.setattr(peersock.socket, "socket", lambda *a, **k: pytest.fail("소켓을 열었다"))


def smash_root(wd):  # noqa: F811
    """`mirror/` 를 못 훑는다."""
    (wd / "mirror").write_text("폴더가 아니다", encoding="utf-8")


# ── elsewhere ──────────────────────────────────────────────────────────────

def test_다른_PC_가_없으면_stat_둘로_빈_글이다(wd, conn, monkeypatch):  # noqa: F811
    issue(conn, A)
    assert sessguard.elsewhere(A) == ""             # 프로세스에 한 번 묻는다
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: pytest.fail("DB 를 열었다"))
    monkeypatch.setattr(sessguard, "_claude_rows", lambda *a, **k: pytest.fail("등록부를 읽었다"))
    seen, real = [], os.stat
    monkeypatch.setattr(os, "stat", lambda p, *a, **k: (seen.append(p) if str(p).startswith(mirror.root()) else None, real(p, *a, **k))[1])
    assert sessguard.elsewhere(A) == "" and seen == [mirror.root()] * 2


def test_산_목록과_세션_행과_기록_순으로_다른_PC_를_찾는다(wd, conn):  # noqa: F811
    w1 = Pc("w1").live(far_row(A))
    issue(conn, B, pc="w1")
    w1.record(C)
    for sid in (A, B, C):
        assert sessguard.elsewhere(sid) == "w1", sid
    assert sessguard.elsewhere(bg=A[:8]) == sessguard.elsewhere(bg=B[:8]) == "w1"
    assert sessguard.elsewhere("dddddddd-1111-4222-8333-944455556666") == "" and sessguard.elsewhere() == ""
    w1.age(60)
    assert sessguard.elsewhere(A) == sessguard.elsewhere(B) == "w1"


def test_이_PC_에서_도는_세션은_옛_사본이_있어도_이_PC_것이다(wd, conn, here):  # noqa: F811
    issue(conn, A, pc="w1")
    Pc("w1").live(far_row(A), age=60).record(A)
    here(A)
    assert sessguard.elsewhere(A) == sessguard.elsewhere(bg=A[:8]) == ""


def test_닿는_PC_의_것을_먼저_고른다(wd, conn):  # noqa: F811
    Pc("w1").live(far_row(A), age=60)
    Pc("w2").live(far_row(A))
    assert sessguard.elsewhere(A) == "w2"


def test_못_읽으면_빈_글이_아니라_예외다(wd, conn):  # noqa: F811
    smash_root(wd)
    with pytest.raises(sessguard.RegistryError):
        sessguard.elsewhere(A)


def test_글은_닿는_PC_와_모르는_PC_를_가른다(wd):  # noqa: F811
    w1 = Pc("w1").live()
    assert sessguard.elsewhere_why("w1") == FAR and sessguard.elsewhere_why("") == ""
    w1.age(180)
    assert sessguard.elsewhere_why("w1") == "w1 이 닿지 않는다(3분 전 값) — 그 PC 의 세션이 도는지 모른다"


# ── 처리기 ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("alive", [True, False])
@pytest.mark.parametrize("age", [0, 60])
def test_처리기는_다른_PC_의_세션이면_아무것도_안_한다(wd, conn, quiet, local_record, age, alive):  # noqa: F811
    issue(conn, A, pc="w1")
    local_record(A)                 # 여기서 일하다 옮겨 간 세션 — 이 PC 에도 기록이 있다
    Pc("w1").live(*([far_row(A)] if alive else []), age=age)
    want = "닿지 않는다" if age else AWAY
    for fn, payload in ((dispatch._h_stop, {"bg_id": A[:8], "if_alive": B[:8], "idle_by": work._now(120)}),
                        (dispatch._h_resume, {"session_id": A, "prompt": "글", "cwd": "/w"}),
                        (dispatch._h_code_mail, {"sid": A, "full": "전문", "short": "짧게", "meta": {}})):
        with pytest.raises(dispatch.Elsewhere, match=want) as e:
            fn(payload)
        assert e.value.pc == "w1" and isinstance(e.value, work.Refused), fn


def test_감싸는_함수는_지금의_계약으로_접는다(wd, conn, quiet):  # noqa: F811
    issue(conn, A, pc="w1")
    Pc("w1").live(far_row(A))
    assert STOP(A[:8]) == (False, AWAY)
    assert RESUME(A, "글", "/w") == (False, AWAY)
    with pytest.raises(dispatch.Elsewhere):
        dispatch.post_code_mail(A, "전문", "짧게", {})
    assert [r[0] for r in conn.execute("SELECT state FROM work ORDER BY id")] == ["refused"] * 3


def test_거울을_못_읽으면_까닭과_함께_거절한다(wd, conn, quiet):  # noqa: F811
    smash_root(wd)
    for ok, why in (STOP(A[:8]), RESUME(A, "글", "/w")):
        assert not ok and "거울을 못 읽었다" in why
    with pytest.raises(work.Refused, match="거울을 못 읽었다") as e:
        dispatch.post_code_mail(A, "전문", "짧게", {})
    assert not isinstance(e.value, dispatch.Elsewhere)


def test_이_PC_의_세션은_다른_PC_가_있어도_그대로_된다(wd, conn, here, monkeypatch):  # noqa: F811
    Pc("w1").live(far_row(B))
    here(A)
    issue(conn, A)
    did = []
    monkeypatch.setattr(dispatch, "_stop_now", lambda bg: did.append(bg) or here.alive.clear() or (True, "stopped"))
    monkeypatch.setattr(dispatch, "_resume_now", lambda sid, *a: did.append(sid) or (True, "woke", sid[:8], ""))
    monkeypatch.setattr(dispatch.codeinbox, "post", lambda sid, *a: did.append(sid) or "m1")
    assert STOP(A[:8]) == (True, "stopped") and RESUME(A, "글", "/w")[0] and dispatch.post_code_mail(A, "전문", "짧게", {}) == "m1"
    assert did == [A[:8], A, A]


def test_소켓_찾기는_다른_PC_를_따로_말한다(wd, conn):  # noqa: F811
    w1 = Pc("w1").live(far_row(A))
    with pytest.raises(peersock.Elsewhere, match=AWAY) as e:
        peersock.lookup(A)
    assert e.value.pc == "w1" and isinstance(e.value, peersock.RegistryError)
    w1.age(60)
    with pytest.raises(peersock.Elsewhere, match="닿지 않는다"):
        peersock.lookup(A)
    issue(conn, B, pc="w1")
    w1.live()
    assert peersock.lookup(B) is None       # 닿는 PC 에서 끝난 것은 안다 — 정말 꺼졌다


# ── 새로 띄우기 ────────────────────────────────────────────────────────────

FAR_START = "이 이슈의 마지막 세션이 w1 에 있어 여기서 새로 띄우지 않는다 — 이어서 하려면 w1 에서 그 세션을 잇고, 여기서 따로 하려면 새 이슈로 띄워라"
WAIT = "w1 이 닿지 않아 기다린다"        # 저절로 띄우는 문은 그 PC 에서 띄울 참이라 닿기를 기다린다
AUTO = [by for by in launchgate._SEES if by != "hand"]


def _gate(conn, iid, by):
    return launchgate.block(conn, tracker.get(conn, iid), by=by)


def _launch(conn, iid, *a, **kw):
    return sessguard.clear_for_launch(conn, iid, *a, stop=lambda bg: pytest.fail("정지를 보냈다"), **kw)


def _handoff(conn, iid, old, new):
    sessguard.open_lease(conn, iid, "relay", old[:8], new[:8])
    tracker.lease_mark(conn, tracker.leases_open(conn, iid)[0]["id"], "closed_at")


def test_다른_PC_에서_끝난_세션의_이슈는_여기서_새로_안_뜬다(wd, conn):  # noqa: F811
    held, mine, fresh = issue(conn, A, pc="w1"), issue(conn, C), issue(conn)
    Pc("w1").live()
    v = sessguard.check_start(conn, held)
    assert (v.ok, v.reason, v.live, v.error) == (False, FAR_START, (), "") and _launch(conn, held) == (False, FAR_START)
    assert sessguard.check_start(conn, held, wake=True).ok      # 있는 세션을 깨우는 것은 새로 띄우기가 아니다
    for iid in (mine, fresh):
        assert _launch(conn, iid) == (True, "") and [_gate(conn, iid, by) for by in launchgate._SEES] == [None] * len(launchgate._SEES)
    assert {by: _gate(conn, held, by) for by in AUTO} == dict.fromkeys(AUTO, WAIT) and _gate(conn, held, "hand") is None
    assert launchgate.live_block(conn, tracker.get(conn, held), by="event") == WAIT
    line = launchgate.held_line(FAR_START)
    assert line == f"launch-held: {FAR_START}" and launchgate.held_why(line) == FAR_START


def test_닿지_않는_PC_면_모른다고_말한다(wd, conn):  # noqa: F811
    iid = issue(conn, A, pc="w1")
    Pc("w1").live(age=180)
    why = "w1 이 닿지 않는다(3분 전 값) — 그 PC 의 세션이 도는지 모른다"
    assert sessguard.check_start(conn, iid).reason == why and _gate(conn, iid, "own") == WAIT
    assert launchgate.held_line(why) == f"launch-held: {why}"


def test_PC_칸이_비었어도_기록이_거기에만_있으면_안_뜬다(wd, conn, local_record):  # noqa: F811
    """거울을 못 읽은 채 붙였거나 옛 콘솔이 붙인 행이다."""
    iid = issue(conn, A)
    w1 = Pc("w1").live()
    assert sessguard.check_start(conn, iid).ok
    w1.record(A)
    assert sessguard.check_start(conn, iid).reason == FAR_START and _gate(conn, iid, "queue") == WAIT
    local_record(A)
    assert sessguard.check_start(conn, iid).ok and _gate(conn, iid, "queue") is None


def test_다른_PC_의_산_세션이면_어디서_이을지_말한다(wd, conn):  # noqa: F811
    iid = issue(conn, A, pc="w1")
    Pc("w1").live(far_row(A))
    v = sessguard.check_start(conn, iid)
    assert v.reason == f"이 이슈에 산 세션이 있다 — {A[:8]}(쉬는 중, w1). w1 의 세션은 여기서 볼 수만 있다. 이어서 하려면 w1 에서 이어라"
    assert _launch(conn, iid) == (False, v.reason) and _gate(conn, iid, "event") == v.reason
    assert launchgate.held_line(v.reason) == f"launch-held: {v.reason}"


def test_가장_새_세션으로_가른다(wd, conn, here):  # noqa: F811
    iid = issue(conn, A, pc="w1")
    tracker.add_session(conn, iid, "t2", claude_sid=B, bg_id=B[:8])
    Pc("w1").live()
    assert sessguard.check_start(conn, iid).ok and _gate(conn, iid, "own") is None
    moved = issue(conn, C, pc="w1")
    here(C)                         # 행에는 w1 이지만 지금 여기서 돈다 — 산 세션에 글을 넣을 수 있다
    assert _gate(conn, moved, "event") is None and sessguard.check_start(conn, moved, C[:8]).ok


@pytest.mark.parametrize("new_is_bound", [True, False])
def test_인계로_넘긴_세대는_빼되_새_세대가_안_떴으면_안_뺀다(wd, conn, new_is_bound):  # noqa: F811
    iid = issue(conn, B if new_is_bound else C)
    tracker.add_session(conn, iid, "다시 붙은 옛 세대", claude_sid=A, bg_id=A[:8], pc="w1")
    _handoff(conn, iid, A, B)
    Pc("w1").live()
    assert sessguard.check_start(conn, iid).ok is new_is_bound and (_gate(conn, iid, "own") is None) is new_is_bound


def test_인계_허가는_부른_세션의_PC_에서_뜨는_것만_지난다(wd, conn, here, monkeypatch):  # noqa: F811
    import issues
    iid, mine = issue(conn, A, pc="w1"), issue(conn, B)
    Pc("w1").live(far_row(A, status="busy"))
    here(B)
    assert _launch(conn, iid, A[:8], there="w1") == (True, "")
    assert _launch(conn, iid, A[:8]) == (False, FAR_START)
    assert _launch(conn, mine, B[:8]) == (True, "")
    ok, why = _launch(conn, mine, B[:8], there="w1")
    assert not ok and why == "이 이슈의 마지막 세션이 관제소 PC 에 있어 w1 에서 새로 띄우지 않는다"
    for bg in (A[:8], B[:8]):
        assert issues.handle_relay_api("permit", bg)[0] == 200, bg


def test_거울을_못_읽으면_발사_문은_지나가고_가드가_거절한다(wd, conn):  # noqa: F811
    iid = issue(conn, A, pc="w1")
    smash_root(wd)
    v = sessguard.check_start(conn, iid)
    assert _gate(conn, iid, "own") is None and not v.ok and "거울을 못 읽었다" in v.reason and v.error


def test_거울이_없으면_발사_가드는_SQL_이_늘지_않는다(wd, conn, monkeypatch):  # noqa: F811
    iid = issue(conn, A)
    row = tracker.get(conn, iid)
    for name in ("_record_pc", "home_pc", "_mirrored"):
        monkeypatch.setattr(sessguard, name, lambda *a, _n=name, **k: pytest.fail(_n) if _n != "_mirrored" else [])
    want, got = [], []
    for out, far in ((got, sessguard.far_home), (want, lambda *a, **k: "")):
        monkeypatch.setattr(sessguard, "far_home", far)
        conn.set_trace_callback(out.append)
        assert sessguard.check_start(conn, iid) == sessguard.Verdict(True) and all(launchgate.block(conn, row, by=by) is None for by in AUTO)
        conn.set_trace_callback(None)
    assert got == want and got


def test_조정자가_다른_PC_에서_끝났으면_새_세대를_안_띄운다(wd, conn):  # noqa: F811
    import coord
    issue(conn, A, pc="w1")
    Pc("w1").live()
    with pytest.raises(sessguard.RegistryError, match="w1 에 지금 일을 시킬 수 없다"):
        coord.slot_state({"sid": A, "bg_id": A[:8]}, agents_all=lambda: pytest.fail("목록을 물었다"))


# ── 세션 행과 원장의 PC 칸 ─────────────────────────────────────────────────

def _pcs(conn, table="issue_session"):
    return {r["bg_id"]: r["pc"] for r in conn.execute(f"SELECT bg_id, pc FROM {table}")}


def test_적을_값은_못_읽으면_빈_글이다(wd, conn):  # noqa: F811
    assert sessguard.row_pc(A) == ""
    smash_root(wd)
    assert sessguard.row_pc(A) == sessguard.row_pc(bg=A[:8]) == ""


def test_붙이기와_인계_원장이_PC_를_적는다(wd, conn, here):  # noqa: F811
    import coord
    import issues
    Pc("w1").live(far_row(A), far_row(B))
    here(C)
    old, mine = issue(conn, A, pc="w1"), issue(conn)
    tracker.bg_launch_add(conn, A[:8], via="test", pc="w1")
    assert issues._relay_ledger(conn, A[:8], B[:8]) == "등재"
    coord._attach(conn, old, B[:8], B)
    coord._attach(conn, mine, C[:8], C)
    assert _pcs(conn) == {A[:8]: "w1", B[:8]: "w1", C[:8]: ""} and _pcs(conn, "bg_launch") == {A[:8]: "w1", B[:8]: "w1"}


def test_세션_행을_쓰는_자리는_모두_PC_를_준다():
    """빠뜨린 자리의 세션은 그 PC 가 끊기면 이 PC 의 것으로 읽힌다."""
    import ast
    root = os.path.dirname(os.path.abspath(dispatch.__file__))
    seen = []
    for name in sorted(n for n in os.listdir(root) if n.endswith(".py") and n not in ("conftest.py", "tracker.py")):
        with open(os.path.join(root, name), encoding="utf-8") as f:
            text = f.read()
        if "tracker.add_session(" not in text and "tracker.attach_session(" not in text:
            continue
        for n in ast.walk(ast.parse(text)):
            if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("add_session", "attach_session")
                    and isinstance(n.func.value, ast.Name) and n.func.value.id == "tracker"):
                seen.append(name)
                assert any(k.arg == "pc" for k in n.keywords), f"{name}:{n.lineno}"
    assert len(seen) == 10, seen
