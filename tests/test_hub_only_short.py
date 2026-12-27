"""이슈 #20676 판 8 task 9 — 세션을 안 받는 관제소 PC 의 짧은 Claude 호출(`-p`)이 세션 PC 에서 돈다. 다른 PC 로 넘기는 것은 안 했다는 것을 알 때만이다."""
import json
import subprocess

import pytest

import claude_run
import config
import dispatch
import errand
import issue_summary
import issue_triage
import issues
import pcpick
import pcready
import repos
import tracker
from test_far_acts import wd  # noqa: F401 — 픽스처
from test_far_launch import OUT, RUN, conn, local, logs, new  # noqa: F401 — 픽스처
from test_hub_only import alone, issue, trust, trusted_here  # noqa: F401 — 픽스처
from test_mirror_read import here, signed  # noqa: F401 — 픽스처
from test_pcpick import alive, mine, ready, two  # noqa: F401 — 픽스처

NONE = "repo:" + repos.NO_REPO
SAID = json.dumps({"result": "요약이다", "total_cost_usd": 0.1, "duration_ms": 5})


def refuse(code):
    return lambda name, args: ("refused", {"code": code, "reason": "지금은 안 된다"})


def answer(name, args):
    return "done", {"launch": {**OUT, "id8": ""}, "say": {"rc": 0, "out": SAID, "err": ""}}[name]


@pytest.fixture
def both(alone):  # noqa: F811
    """두 작업자가 `launch` 와 `say` 에 답한다. `w1` 이 먼저 골린다."""
    for r in alone.values():
        r.say = answer
    return alone


# ── 고르기 ──────────────────────────────────────────────────────────────────

def test_짧은_호출의_자리는_고르는_차례_그대로다(conn, both, trust):  # noqa: F811
    assert pcpick.short_pcs(conn) == (["w1", "w2"], "")
    trust["w1"] = False
    assert pcpick.short_pcs(conn) == (["w1", "w2"], "")                       # 폴더를 안 읽는 호출은 신뢰를 안 묻는다
    assert pcpick.short_pcs(conn, repos.NO_REPO)[0] == ["w2"]
    alive("w1", places=["/딴곳"])
    assert pcpick.short_pcs(conn, "aa") == (["w2"], "")
    alive("w2", places=["/딴곳"])
    assert pcpick.short_pcs(conn, "aa") == ([], "세션을 받는 PC 가운데 aa 저장소가 있는 곳이 없다")


def test_관제소_PC_가_세션을_받으면_여기서_돈다(conn, two):  # noqa: F811
    assert pcpick.short_pcs(conn) is None


def test_못_받는_PC_뿐이면_까닭을_낸다(conn, both, ready):  # noqa: F811
    ready.clear()
    got, why = pcpick.short_pcs(conn)
    assert got == [] and "갖출 것" in why


# ── 한 번짜리(재해석·판 짜기) ───────────────────────────────────────────────

def test_한_번짜리는_세션_PC_로_간다(conn, both, local):  # noqa: F811
    iid = issue(conn, "repo:aa")
    cwd, pc = dispatch.launch_place(conn, iid, kind="oneshot")
    assert pc == "w1"
    assert RUN("{wd_bin}/x", f"i{iid}re1", cwd=cwd, once=True, issue_id=iid)[1] == 0
    (name, args), = both["w1"].did
    assert name == "launch" and args["once"] is True and args["cwd"] == cwd and args["prompt"] == "{wd_bin}/x"
    assert local == [] and both["w2"].did == []
    assert [tuple(r) for r in conn.execute("SELECT kind, state FROM work")] == [("oneshot", "done")]


def test_저장소를_안_정한_이슈의_한_번짜리는_중립_폴더다(conn, both, local):  # noqa: F811
    iid = issue(conn, "")
    assert dispatch.launch_place(conn, iid, kind="oneshot") == (config.NEUTRAL_DIR, "w1")


def test_거절한_PC_는_넘기고_모르면_안_넘긴다(conn, both, local):  # noqa: F811
    iid = issue(conn, "repo:aa")
    for code in ("away", "error", "book"):
        both["w1"].say = refuse(code)
        assert RUN("x", f"i{iid}re1", once=True, issue_id=iid)[1] == 0
    assert both["w2"].names() == ["launch"] * 3
    both["w1"].say = lambda name, args: None
    with pytest.raises(errand.Unsure):
        RUN("x", f"i{iid}re1", once=True, issue_id=iid)
    assert both["w2"].names() == ["launch"] * 3 and local == []


def test_모두_거절하면_지금의_실패_꼴이다(conn, both, local):  # noqa: F811
    iid = issue(conn, "repo:aa")
    both["w1"].say = both["w2"].say = refuse("away")
    name, rc, out = RUN("x", f"i{iid}re1", once=True, issue_id=iid)
    assert rc == 2 and out.startswith("refused: w2") and local == []


def test_했는지_모르는_한_번짜리는_정산이_끝낸다(conn, both, local):  # noqa: F811
    iid = issue(conn, "repo:aa")
    both["w1"].say = lambda name, args: None
    with pytest.raises(errand.Unsure):
        RUN("x", f"i{iid}re1", once=True, issue_id=iid)
    assert "oneshot" in errand.KINDS
    import batch
    assert batch.ASK_NAMES.keys() == set(errand.KINDS)


@pytest.mark.parametrize("go, head", [(issues._launch_reinterpret, "[재해석]"), (issues._launch_milestone, "[이정표 발사]")])
def test_떴는지_모르는_한_번짜리는_다시_눌러도_10분_동안_안_뜬다(conn, both, local, go, head):  # noqa: F811
    iid = issue(conn, "repo:aa")
    row, said = tracker.get(conn, iid), lambda: [x for x in logs(conn, iid) if x.startswith(head)]
    both["w1"].say = both["w2"].say = refuse("away")
    assert go(conn, row).startswith("발사하지 못했다") and said() == []         # 안 떴다는 것을 안다 — 바로 다시 누른다
    both["w1"].did.clear()
    both["w1"].say = lambda name, args: None
    err = go(conn, row)
    assert "떴는지 모른다" in err and "10분 뒤" in err and len(both["w1"].did) == 1
    (line,) = said()
    assert "떴는지 모른다" in line
    assert "10분 뒤" in go(conn, row) and len(both["w1"].did) == 1 and both["w2"].names() == ["launch"]


def test_이슈_없는_한_번짜리는_관제소_PC_에_남는다(conn, both, local):  # noqa: F811
    """회의록과 메모 정리는 관제소 PC 의 녹취 파일을 읽고 쓴다."""
    assert dispatch.launch_place_open(kind="oneshot") == (config.NEUTRAL_DIR, "")
    assert RUN("x", 1700000000, cwd=config.NEUTRAL_DIR, once=True)[1] == 0
    assert len(local) == 1 and both["w1"].did == []


def test_관제소_PC_가_세션을_받으면_한_번짜리는_지금과_같다(conn, two, local):  # noqa: F811
    iid = issue(conn, "repo:aa")
    assert dispatch.launch_place(conn, iid, kind="oneshot")[1] == ""
    assert RUN("x", f"i{iid}re1", once=True, issue_id=iid)[1] == 0 and len(local) == 1


# ── 글을 넣고 글을 받는 둘(`say`) ───────────────────────────────────────────

def test_요약이_세션_PC_에서_돌고_진_곳은_넘긴다(conn, both):  # noqa: F811
    iid = issue(conn, "repo:aa")
    sid = tracker.summary_start(conn, iid, "sonnet", now=tracker._now(), cutoff="", abandoned="")
    both["w1"].say = refuse("busy")
    issue_summary.run_job(sid, iid, "sonnet")
    (name, args), = both["w2"].did
    assert name == "say" and set(args) == {"what", "model", "effort", "prompt", "limit"} and args["what"] == "summary"
    row = conn.execute("SELECT state, body FROM issue_summary WHERE id=?", (sid,)).fetchone()
    assert tuple(row) == ("done", "요약이다")


def test_분류는_어느_PC_도_안_되면_회차를_멈출_까닭이다(conn, both):  # noqa: F811
    iid = issue(conn, "repo:aa")
    both["w1"].say = both["w2"].say = refuse("away")
    assert "지금은 안 된다" in issue_triage.run_job(iid)
    both["w1"].say = lambda name, args: None
    both["w2"].did.clear()
    assert issue_triage.run_job(iid) and both["w2"].did == []              # 됐는지 모르면 안 넘긴다


def test_작업자는_제_표에서_인자를_짓는다(monkeypatch, wd):  # noqa: F811
    ran = []
    monkeypatch.setattr(issue_summary, "_run", lambda argv, text, limit: ran.append((argv, text, limit)) or (0, "답", ""))
    a = {"what": "triage", "model": "opus", "effort": "high", "prompt": "글", "limit": 360}
    assert errand.TABLE["say"].check(a) is a
    assert errand._outcome(errand.TABLE["say"], a) == ("done", {"rc": 0, "out": "답", "err": ""})
    assert ran == [(issue_triage.build_argv("opus", "high"), "글", 360)]

    def late(argv, text, limit):
        raise subprocess.TimeoutExpired("claude", limit, stderr="늦다".encode())
    monkeypatch.setattr(issue_summary, "_run", late)
    assert errand._outcome(errand.TABLE["say"], a) == ("done", {"rc": None, "out": "", "err": "늦다"})


@pytest.mark.parametrize("bad", [{"what": "draft"}, {"model": "x"}, {"effort": "x"}, {"limit": 0}, {"limit": 9999}, {"prompt": 1}, {"argv": []}])
def test_작업자가_안_받는_say(bad):
    a = {"what": "summary", "model": "sonnet", "effort": "", "prompt": "글", "limit": 180, **bad}
    with pytest.raises(errand.Refused):
        errand.TABLE["say"].check(a)


def test_say_가_몰려도_띄우기의_자리는_남고_장부에_글이_안_남는다(monkeypatch):
    a = {"what": "summary", "model": "sonnet", "effort": "", "prompt": "글", "limit": 180}
    assert errand.SAYS < errand.AT_ONCE
    held = [errand._SAYING.acquire(blocking=False) for _ in range(errand.SAYS)]
    try:
        assert all(held)
        state, got = errand._outcome(errand.TABLE["say"], a)
        assert state == "refused" and got["code"] == "busy"
    finally:
        for _ in held:
            errand._SAYING.release()
    assert errand._for_book("say", a, {"rc": 0, "out": "답", "err": "글"}) == {"rc": 0}
    assert errand._keys("say", a) == set()
