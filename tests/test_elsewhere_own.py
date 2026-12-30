"""이슈 #20676 — 이 PC 에서 도는 세션은 이 PC 의 파일로 읽는다. 다른 PC 가 같은 번호를 올려도, 자기 자신의 거울이 늦어도 그렇다."""
import ast
import json
import os

import pytest

import bgtasks
import claude_run
import dispatch
import forcerelay
import mirror
import sessguard
import sessionchat
import sessionctl
import transcript
from helpers import tree_py
from test_mirror_read import A, B, C, Pc, _missed, agents, bound_agent, far_row, here, issue, local_record, wd  # noqa: F401 — 픽스처

D = "dddddddd-1111-4222-8333-944455556666"


# ── 다른 PC 가 같은 번호를 올렸다 ──────────────────────────────────────────

def test_여기서_도는_세션은_다른_PC_가_올린_것을_안_읽는다(wd, here, local_record, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("WATCHDOG_STATUSLINE_DIR", str(tmp_path))
    monkeypatch.setattr(bgtasks, "TMP_ROOT", str(tmp_path / "claude-tmp"))
    w1 = Pc("w1").live(far_row(A, status="busy"))
    theirs = w1.record(A, "{}\n" * 9)
    w1.put(f"statusline/{A}.json", '{"model": "far"}')
    w1.put(f"session-ctl/{A}/stop", "7 t 1")
    job = w1.put(f"jobs/{A[:8]}/state.json", json.dumps({"state": "blocked"}))
    w1.put(f"tasks/-w/{A}/tasks/b1.output", "멀리\n")

    def seen():
        return (transcript.path_for(A), sessionchat.statusline_of(A), sessionctl.marker(A) is not None,
                claude_run.job_path(A[:8], "state.json"), bgtasks._has_tmp(A))
    assert seen() == (theirs, {"model": "far"}, True, job, True)
    file = here(A)
    assert seen() == (None, None, False, claude_run.job_here(A[:8], "state.json"), False)      # 아직 안 지은 것은 없는 것이다
    mine = local_record(A)
    assert transcript.path_for(A) == mine and [r["pid"] for r in sessguard.registry_rows()] == [11]
    here.alive.clear()                                  # 등록부 파일만 남고 프로세스가 없다
    assert seen()[0] == theirs
    here.alive[11] = "100"
    assert seen()[0] == mine
    os.unlink(file)
    assert seen()[0] == theirs


# ── 자기 자신의 거울이 늦다 ────────────────────────────────────────────────

LINE = '{"type":"user","message":{"role":"user","content":"%s"}}\n'


@pytest.fixture
def lag(wd, here, local_record):  # noqa: F811
    """산 세션 A — 거울에는 첫 줄만 왔다. → (제 기록, 거울의 기록)"""
    here(A)
    lb = Pc("loopback").live(far_row(A))
    return local_record(A, LINE % "하나" + LINE % "둘"), lb.record(A, LINE % "하나")


def test_정하는_자리는_늦은_사본을_안_본다(lag, conn, monkeypatch):  # noqa: F811
    mine, copy = lag
    assert transcript.path_for(A) == copy and transcript.path_sure(A) == mine
    assert transcript.delivery_mark(A) == (mine, os.path.getsize(mine))
    iid, got = issue(conn, A), {}
    monkeypatch.setattr(sessionctl, "stop", lambda *a, **k: got.update(k) or (200, {"ok": True}))
    sessionchat._stop_now(conn, iid, A, {"status": "busy"})
    assert got["path"] == mine and len(got["rows"]) == 2
    got.clear()
    sessionctl._interrupt_now(A[:8])
    assert got["path"] == mine
    assert forcerelay.Deps().path_for(A) == mine


def test_정하는_자리도_다른_PC_의_기록은_거울에서_읽는다(lag):
    theirs = Pc("w1").live(far_row(B)).record(B)
    assert transcript.path_sure(B) == theirs == transcript.path_for(B)


# 자기 자신의 거울을 읽어도 되는 자리 — 그리기만 하고, 다음에 다시 그린다. 읽은 것으로 무엇을 보내거나 끄거나 띄우거나 적으면 여기 넣지 말고
# `transcript.path_sure` 를 써라. `newround.note` 는 `session-tail`(`forcerelay.tail_main`)이 찍을 것이 있나만 묻는다 — 같은 길로 찾아야 맞다.
DRAWS = {
    "forcerelay.tail_main", "merge_queue._session_last", "newround.note", "next_action._transcript_rows", "outpulse.facts", "permask.card_waits",
    "plainlist._path", "secretary_board._tail_rows", "sessionchat.issue_glance", "sessionchat.render_fragment", "sessionchat.head_kind", "sessionchat.issue_stamp",
    "sessionchat.session_view", "sessionlist._block_of", "sessionlist._limit_info", "sessionlist._sub_min", "sessionlist._term_of", "sessionlist._transcript_last",
    "sessionlist.collect",
    "sessionsteps._fingerprint", "sessionsteps.load_inputs", "statusbar._head_of", "talkfind.find", "talkflow.build", "talkflow.threads", "talkview._path_fn",
    "talkview._resolve", "transcript.path_sure",
}


def _callers():
    root = os.path.dirname(os.path.abspath(transcript.__file__))
    for path in tree_py(root):
        rel = os.path.relpath(path, root)
        if rel.startswith(("tests", "specs")):
            continue
        with open(path, encoding="utf-8") as f:
            src = f.read()
        if "path_for" not in src:
            continue
        for top in ast.parse(src).body:
            for fn in [top, *getattr(top, "body", [])] if isinstance(top, ast.ClassDef) else [top]:
                for n in ast.walk(fn):
                    if (isinstance(n, ast.Attribute) and n.attr == "path_for" and isinstance(n.value, ast.Name) and n.value.id == "transcript"
                            or rel == "transcript.py" and isinstance(n, ast.Name) and n.id == "path_for"):
                        yield f"{rel[:-3].replace(os.sep, '.')}.{getattr(fn, 'name', '?')}"


def test_늦은_사본을_읽어도_되는_자리는_이것뿐이다():
    assert set(_callers()) == DRAWS


def test_안_따라오는_사본은_몇_초_뒤에_이_PC_의_것으로_그린다(lag, wd, monkeypatch):  # noqa: F811
    mine, copy = lag
    now = [100.0]
    monkeypatch.setattr(transcript.time, "monotonic", lambda: now[0])
    assert transcript.path_for(A) == copy
    now[0] += transcript.SHORT_S - 1
    assert transcript.path_for(A) == copy and _missed(wd) == []
    now[0] += 2
    assert transcript.path_for(A) == mine and _missed(wd)[-1:] == [f"transcript {A}"]
    with open(mine, encoding="utf-8") as f:
        text = f.read()
    with open(copy, "w", encoding="utf-8") as f:
        f.write(text)
    assert transcript.path_for(A) == copy


# ── 다른 PC 하나를 못 읽는다 ───────────────────────────────────────────────

def test_한_PC_의_잡_폴더를_못_읽어도_나머지는_그대로다(wd, conn, agents):  # noqa: F811
    agents.append(bound_agent(A))
    iid = issue(conn, C, pc="w1")
    w1, w2 = Pc("w1").live(far_row(B)), Pc("w2").live(far_row(D))
    parked = json.dumps({"state": "blocked", "sessionId": C, "name": "물음"})
    w1.put(f"jobs/{C[:8]}/state.json", parked)

    def seen():
        return {r["sid"]: (r.get("pc", ""), r.get("lost", False)) for r in dispatch.agents()}
    assert seen() == {A: ("", False), B: ("w1", False), D: ("w2", False), C: ("w1", False)}
    os.rename(w1.path("jobs"), w1.path("away"))
    with open(w1.path("jobs"), "w", encoding="utf-8"):
        pass                                            # 폴더가 아니라 못 훑는다
    want = {A: ("", False), B: ("w1", True), D: ("w2", False), C: ("w1", True)}
    assert seen() == want
    sessguard._JOBS.clear()                             # 읽은 적이 없는 프로세스
    assert seen() == want and not sessguard.check_start(conn, iid).ok


def test_열린_잠금이_있어도_다른_PC_가_없으면_PC_를_안_묻는다(wd, conn, monkeypatch):  # noqa: F811
    iid = issue(conn, A)
    sessguard.open_lease(conn, iid, "relay", A[:8], B[:8])
    assert not sessguard.has_far()
    monkeypatch.setattr(sessguard.tracker, "pc_of_session", lambda *a, **k: pytest.fail("물었다"))
    sessguard.check_start(conn, iid)
