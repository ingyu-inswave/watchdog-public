"""끊긴 PC 에서 옮긴 이슈가 떠 두기 앞에 또 끊겼을 때(이슈 #20676 판 7) — 관제소가 가진 것은 다 따라가고, 빠졌을 수 있는 것은 말한다."""
import datetime
import json
import shutil
import time
from pathlib import Path

import pytest

import gather
import pcmove
import tracker
import wipsnap
from test_farside import git
from test_gather import lab  # noqa: F401 — 픽스처
from test_pcmove import BRANCH, ISSUE, PC, files, mess, move, sha, status  # noqa: F401


ZONE = datetime.datetime.now().astimezone().tzinfo


class Twice:
    """이슈 77 이 `w1`(진짜 저장소)에 옮겨 와 있고 거기서 회차가 떴다. 떠 둔 것은 그 앞의 PC `w2` 의 것이고 이제 관제소 PC 로 옮긴다."""

    def __init__(self, m, monkeypatch, die=None):
        self.m, self.mp, self.lab, self.conn = m, monkeypatch, m.lab, m.conn
        self.conn.execute("INSERT INTO issue(id, title, state, created, updated) VALUES (?, '옮길 것', 'doing', '', '')", (ISSUE,))
        self.first = mess(m)
        (die or (lambda m: m.dies()))(m)
        got = m.carry()
        self.got, self.at, self.dir = got, m.new(), self.lab.mirror / PC
        self.row("w2", PC, got, "2026-12-26T10:00:00")
        tracker.add_session(self.conn, ISSUE, "x", "", "bbbbbbbb", pc=PC)
        self.conn.execute("UPDATE issue_session SET created='2026-12-26T10:00:10'")
        self.conn.commit()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.began, self.live = got["laid_at"] + 20, []
        monkeypatch.setattr("mirror.live", lambda pc: type("L", (), {"rows": self.live if pc == PC else []}))
        self.listed()
        self.told(None)

    def row(self, pc, to, got, at, src=None):
        more = {k: got[k] for k in ("was", "path", "branch", "base", "wip_at", "notes", "others", "laid_at", "lack") if got.get(k)}
        self.conn.execute("INSERT INTO pc_move(pc, issue_id, to_pc, head, wip, done_at, more, back_at) VALUES (?,?,?,?,?,?,?,'x')",
                          (pc, ISSUE, to, got["head"], got["wip"], at, json.dumps({**more, "src": src or pc})))
        self.conn.commit()

    def iso(self, t):
        return datetime.datetime.fromtimestamp(t, ZONE).isoformat(timespec="seconds")

    def listed(self, late=100, rows=None):
        """`w1` 의 워크트리 목록 — 지은 뒤 `late` 초의 것."""
        top = str(self.lab.far.resolve())
        rows = rows if rows is not None else [{"path": top, "branch": "main", "head": self.lab.first, "main": True, "ts": 1},
                                              {"path": str(self.at), "branch": git(self.at, "branch", "--show-current").stdout.strip(), "head": sha(self.at), "main": False, "ts": 1}]
        (self.dir / "trees.json").write_text(json.dumps({"at": self.iso(self.got["laid_at"] + late), "repos": {"edge": {"tips": "t", "trees": rows}}, "lost": {}}))

    def told(self, late, looked=0, **more):
        """`w1` 의 떠 두기 요약 — 회차가 뜬 뒤 `late` 초의 것. `looked` 는 이 워크트리를 뜬 때(회차가 뜬 뒤의 초, 안 주면 `late`)이고 None 이면 그 칸이 없는 옛 요약이다."""
        at = "" if late is None else self.iso(self.began + late)
        if looked is not None:
            more = {"looked": {} if late is None else {str(self.at): int(self.began + (looked or late))}, **more}
        (self.dir / "wip.json").write_text(json.dumps({"v": 1, "at": at, "errors": [], "partial": [], "failed": 0, **more}))
        self.live = [] if late is None and set(more) <= {"looked"} else [{"bg": "bbbbbbbb", "started_at": int(self.began * 1000), "cwd": str(self.at)}]

    def snap(self, at):
        """`w1` 이 `at` 에 떴다."""
        with self.mp.context() as c:
            for k in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
                c.setenv(k, f"@{int(at)} +0000")
            assert not [r for r in wipsnap.snapshot_repo(str(self.lab.far), PC) if r["error"]]
        git(self.lab.hub, "fetch", "-q", str(self.lab.far), f"+refs/wip/{PC}/*:refs/wip/{PC}/*")

    def pulled(self):
        git(self.lab.hub, "fetch", "-q", str(self.lab.far), f"+refs/heads/{BRANCH}:refs/pc/{PC}/heads/{BRANCH}")
        self.listed()

    def go(self, src=PC, to=""):
        got = pcmove.carry(self.conn, ISSUE, src, to)
        return got, Path(got["path"] or self.lab.root / "없다")          # 빈 자리면 지금 폴더를 읽게 된다

    def text(self, got):
        return " / ".join(got["notes"])


@pytest.fixture
def twice(move, monkeypatch):  # noqa: F811
    return Twice(move, monkeypatch)


GONE = "w1 로 옮겨 온 뒤 거기서 바꾼 커밋 안 한 것은 못 받았다"


def test_the_changes_follow_when_the_second_pc_never_sent_its_own(twice):
    got, at = twice.go()
    assert files(at) == files(twice.m.at) and status(at) == status(twice.at) and got["branch"] == BRANCH and got["wip"] == twice.got["wip"]
    assert GONE in got["lack"] and GONE in twice.text(got) and "옮겨 올 때의 커밋 안 한 변경이다" in twice.text(got) and "브랜치의 끝" not in twice.text(got)
    again, _at = twice.go()
    assert (again["wip"], again["path"]) == (got["wip"], got["path"])


def test_three_in_a_row(twice):
    """셋째 PC 도 뜨기 앞에 끊긴다 — 떠 둔 것은 여전히 첫 PC 의 이름으로 있다."""
    got = {**twice.got, "path": str(twice.at), "notes": ["앞의 말"], "wip": twice.got["wip"]}
    twice.conn.execute("DELETE FROM pc_move")
    twice.row("w9", PC, got, "2026-12-26T10:00:00")          # w2 → w9 → w1
    got, at = twice.go()
    assert files(at) == files(twice.m.at) and "w1 로 옮겨 올 때의 말: 앞의 말" in twice.text(got)


def test_what_the_session_committed_is_not_laid_twice(twice):
    git(twice.at, "add", "-A", "-f")
    git(twice.at, "commit", "-qm", "담았다")
    twice.pulled()
    got, at = twice.go()
    assert got["wip"] == "" and status(at) == [""] and files(at) == files(twice.at) and "다 들어 있다" in twice.text(got) and GONE in got["lack"]


def test_the_rest_stands_on_the_new_commit(twice):
    """일부만 커밋했다 — 나머지가 그 커밋 위에 커밋 안 한 채로 선다. 두 번 불러도 같다."""
    git(twice.at, "commit", "-qm", "하나만", "--", "고칠 것.txt")
    twice.pulled()
    got, at = twice.go()
    assert files(at) == files(twice.at) and sha(at) == sha(twice.at) == got["base"] and got["branch"] == BRANCH and got["wip"] != twice.got["wip"]
    assert "고칠 것.txt" not in "".join(status(at)) and (at / "HANDOFF.md").read_text() == "인계"
    assert twice.go()[0]["wip"] == got["wip"]


@pytest.mark.parametrize("how, to", [("line", ""), ("line", "w3"), ("rewritten", "")])
def test_what_does_not_apply_is_kept_apart_and_said(twice, how, to):
    if how == "line":
        (twice.at / "고칠 것.txt").write_text("전혀 다른 고침")
        git(twice.at, "commit", "-qm", "다르게", "--", "고칠 것.txt")
    else:
        git(twice.at, "reset", "-q", "--hard", twice.lab.first)
        (twice.at / "new").write_text("n")
        git(twice.at, "add", "new")
        git(twice.at, "commit", "-qm", "다시")
    twice.pulled()
    sent = []
    if to:
        twice.mp.setattr(gather, "push", lambda key, pc, refs, **k: sent.extend(refs) or {})
        twice.mp.setattr(pcmove, "_make", lambda pc, args: {"path": "/srv/x", "on": args["branch"], "base": args["head"], "seated": False, "note": "", "at": 1})
        twice.mp.setattr(pcmove, "_kept", lambda *a: {})
        got = pcmove.carry(twice.conn, ISSUE, PC, to)
    else:
        got, at = twice.go()
        assert sha(at) == sha(twice.at) and status(at) == [""]
    ref = next(r for r in git(twice.lab.hub, "for-each-ref", "--format=%(refname)", "refs/wip/w2/").stdout.split())
    assert got["wip"] == "" and "펴지 못했다" in got["lack"] and ref in twice.text(got)
    assert not to or ref in sent and pcmove._there(ref) in twice.text(got)


def test_a_newer_summary_that_saw_it_clean_is_believed(twice):
    twice.told(pcmove.SURE_SEC)
    got, at = twice.go()
    assert got["wip"] == "" and not got["lack"] and twice.text(got) == "" and status(at) == [""]


@pytest.mark.parametrize("late, more", [(pcmove.SURE_SEC - 60, {}), (9999, {"failed": 3}), (9999, {"errors": "here", "failed": 1})])
def test_a_summary_that_may_not_have_seen_it_is_not(twice, late, more):
    if more.get("errors"):
        more = {**more, "errors": [{"path": str(twice.at), "why": "크다"}]}
    twice.told(late, **more)
    got, at = twice.go()
    assert files(at) == files(twice.m.at) and GONE in got["lack"]


@pytest.mark.parametrize("looked", [{}, {"/srv/other": 2 ** 40}, {"at": -100}, {"at": "x"}, None])
def test_a_new_summary_that_did_not_look_at_this_worktree_is_not_believed(twice, looked):
    """떠 두기는 산 세션이 든 폴더와 번호가 같은 워크트리만 뜬다 — 요약이 새것이어도 이 워크트리를 회차가 뜬 뒤에 안 떴으면 「깨끗하다」가 아니다. None 은 `looked` 칸이 없는
    옛 요약(배포 도중)이다."""
    if looked and "at" in looked:
        looked = {str(twice.at): looked["at"] if looked["at"] == "x" else int(twice.began) + looked["at"]}
    twice.told(pcmove.SURE_SEC + 100, **({"looked": None} if looked is None else {"looked": 0}))
    if looked is not None:
        d = json.loads((twice.dir / "wip.json").read_text())
        (twice.dir / "wip.json").write_text(json.dumps({**d, "looked": looked}))
    got, at = twice.go()
    assert files(at) == files(twice.m.at) and GONE in got["lack"] and GONE in twice.text(got)


def test_the_summary_says_when_each_worktree_was_looked_at(twice):
    """진짜 떠 두기: 번호가 다른 세션이 저장소 뿌리에 서 있으면 워크트리는 안 뜨고, 들어가면 깨끗해도 뜬 때가 선다."""
    import feeder
    w = feeder.Wip(PC, registered=lambda: [])
    top = str(twice.lab.far.resolve())
    w.rounds, w.read, w.repos = 1, True, {gather._common(top): "main"}
    git(twice.at, "checkout", "-q", "HEAD", "--", ".")
    git(twice.at, "clean", "-fdqx")

    def turn(folder):
        w.see({"s": (frozenset({folder}), 99)})
        w.due = 0
        w.turn()
        return json.loads(w.take())["looked"]
    assert set(turn(top)) == {top}
    before = int(time.time())
    assert turn(str(twice.at))[str(twice.at)] >= before


def test_its_own_newer_snapshot_wins(twice):
    (twice.at / "더 한 것").write_text("w1 에서")
    twice.told(60)
    twice.snap(twice.began + 60)
    got, at = twice.go()
    assert (at / "더 한 것").read_text() == "w1 에서" and not got["lack"]


def test_back_on_a_pc_with_an_older_snapshot_of_the_same_place(twice):
    """첫 PC 로 돌아왔다. 거기의 떠 둔 것은 다시 짓기 앞의 것이라 안 쓴다."""
    (twice.at / "옛 것").write_text("옛날")
    twice.snap(twice.got["laid_at"] - 5000)
    got, at = twice.go()
    assert not (at / "옛 것").exists() and files(at) == files(twice.m.at) and GONE in got["lack"]


def test_the_first_pc_came_back_and_moved_its_snapshot_on(twice):
    """원본의 ref 가 넘어갔거나 지워졌어도 커밋이 남아 있으면 쓴다."""
    ref = git(twice.lab.hub, "for-each-ref", "--format=%(refname)", "refs/wip/w2/").stdout.strip()
    git(twice.lab.hub, "update-ref", "-d", ref)
    got, at = twice.go()
    assert files(at) == files(twice.m.at) and git(twice.lab.hub, "for-each-ref", "--format=%(objectname)", pcmove.HELD).stdout.strip() == got["wip"]
    twice.conn.execute("UPDATE pc_move SET wip=?", ("d" * 40,))
    shutil.rmtree(at)
    git(twice.lab.hub, "worktree", "prune")
    got, at = twice.go()
    assert got["wip"] == "" and "관제소에 없다" in got["lack"] and "d" * 12 in twice.text(got)


def test_cut_before_the_list_knew_the_worktree(twice):
    top = {"path": str(twice.lab.far.resolve()), "branch": "main", "head": twice.lab.first, "main": True, "ts": 1}
    twice.listed(late=-10, rows=[top])
    git(twice.lab.hub, "update-ref", "-d", f"refs/pc/{PC}/heads/{BRANCH}")          # 브랜치도 못 받았다
    got, at = twice.go()
    assert files(at) == files(twice.m.at) and got["branch"] == BRANCH
    twice.listed(late=500, rows=[top])                                              # 지은 뒤의 목록에 없으면 거기서 치운 것이다
    assert twice.go()[0]["path"] == ""


def test_a_clean_move_still_says_what_may_be_missing(twice):
    twice.conn.execute("UPDATE pc_move SET wip=''")
    got, at = twice.go()
    assert got["wip"] == "" and GONE in got["lack"] and GONE in twice.text(got)


def test_what_the_second_pc_had_not_sent_yet_comes_from_the_one_before(twice):
    """`w1` 이 증거와 임시 파일을 올리기 앞에 끊겼다 — 앞서 있던 `w2` 의 거울의 것이 가고, 같은 이름은 `w1` 의 것이 이긴다. 옮겨 온 적 없는 PC 의 거울은 안 읽는다."""
    for pc, rel, text in (("w2", "scratch/i77/next.md", "w2 의 인계"), ("w2", "proof/77/before.png", "전"), ("w2", "scratch/i77/a", "옛"),
                          (PC, "scratch/i77/a", "새"), ("w9", "scratch/i77/b", "남")):
        p = twice.lab.mirror / pc / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    got, _at = twice.go()
    sent = {f"{t}/{p.relative_to(twice.lab.root / t)}": p.read_text() for t in ("hub-proof", "hub-cache") for p in (twice.lab.root / t).rglob("*") if p.is_file()}
    assert sorted(sent.values()) == ["w2 의 인계", "새", "전"] and got["skipped"] == [] and got["kept_at"] > 0, sent


@pytest.mark.parametrize("how", ["reverted", "removed", "edited"])
def test_what_was_committed_and_then_changed_does_not_come_back(twice, how):
    git(twice.at, "add", "-A", "-f")
    git(twice.at, "commit", "-qm", "담았다")
    if how == "reverted":
        git(twice.at, "revert", "--no-edit", "HEAD")
    elif how == "removed":
        git(twice.at, "rm", "-q", "HANDOFF.md")
        git(twice.at, "commit", "-qm", "인계 지움")
    else:
        (twice.at / "고칠 것.txt").write_text("한 번 더")
        git(twice.at, "commit", "-qam", "더")
    twice.pulled()
    got, at = twice.go()
    assert got["wip"] == "" and status(at) == [""] and files(at) == files(twice.at) and GONE in got["lack"]
    assert "펴지 못했다" not in got["lack"] and "다시 안 폈다" in twice.text(got)


@pytest.mark.parametrize("how", ["restored", "edited"])
def test_the_committed_part_stays_changed_and_the_rest_still_follows(twice, how):
    """일부만 커밋한 뒤 그 파일을 되돌리거나 고쳐 커밋했다 — 그 파일은 커밋한 대로이고 안 담은 것은 커밋 안 한 채로 선다."""
    git(twice.at, "commit", "-qm", "하나만", "--", "고칠 것.txt")
    (twice.at / "고칠 것.txt").write_text("앞" if how == "restored" else "한 번 더")
    git(twice.at, "commit", "-qm", "그 뒤", "--", "고칠 것.txt")
    twice.pulled()
    got, at = twice.go()
    assert files(at) == files(twice.at) and sha(at) == sha(twice.at) and (at / "HANDOFF.md").read_text() == "인계"
    assert "펴지 못했다" not in got["lack"] and "다시 안 폈다(고칠 것.txt)" in twice.text(got)
    assert twice.go()[0]["wip"] == got["wip"]


def _ahead(m):
    """`w2` 가 떠 둔 뒤에 커밋을 더 하고 끊겼다 — `w1` 에는 옛 바탕에 브랜치 없이 선다."""
    assert not [r for r in wipsnap.snapshot_repo(str(m.old), "w2") if r["error"]]
    (m.at / "뒤 일").write_text("Y")
    git(m.at, "add", "뒤 일")
    git(m.at, "commit", "-qm", "뒤", "--", "뒤 일")
    m.dies(snap=False)


@pytest.mark.parametrize("to, late", [("", None), ("w3", None), ("", pcmove.SURE_SEC + 100)])
def test_the_branch_tip_goes_along_from_a_branchless_worktree(move, monkeypatch, to, late):  # noqa: F811
    twice = Twice(move, monkeypatch, die=_ahead)
    tip = sha(move.lab.hub, f"refs/pc/w2/heads/{BRANCH}")
    assert twice.got["branch"] == "" and twice.got["head"] == tip != twice.got["base"]
    twice.told(late)
    if late:                                   # 브랜치 없는 것은 깨끗해도 뜬다
        twice.snap(twice.began + late)
    sent = []
    if to:
        monkeypatch.setattr(gather, "push", lambda key, pc, refs, **k: sent.extend(refs) or {})
        monkeypatch.setattr(pcmove, "_make", lambda pc, args: {"path": "/srv/x", "on": args["branch"], "base": args["head"], "seated": False, "note": "", "at": 1})
        monkeypatch.setattr(pcmove, "_kept", lambda *a: {})
    got = pcmove.carry(twice.conn, ISSUE, PC, to)
    said = next((x for x in got["notes"] if x.startswith(f"브랜치의 끝 {tip[:10]}")), "")
    ref = said.partition("`")[2].partition("`")[0]
    assert ref.startswith("refs/pc/") and sha(move.lab.hub, ref) == tip, got["notes"]
    assert not to or ref in sent


def test_the_person_and_the_next_session_read_it(twice, monkeypatch):
    got, _at = twice.go()
    monkeypatch.setattr(pcmove.quarantine, "add", lambda *a, **k: None)
    pcmove._mark(twice.conn, ISSUE, PC, "", PC, None, got, {"live": 0, "busy": False, "unsure": False, "turn": False}, True,
                 by=lambda conn, iid, pc, to, now, *, head, wip, more, then, **_k: tracker.session_moved(conn, iid, pc, [], to, now, head=head, wip=wip, more=more, then=lambda: then([])))
    log = [t for t, in twice.conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (ISSUE,)) if "[PC 옮김]" in t]
    assert len(log) == 1 and GONE in log[0]
    assert "1개는 커밋 안 한 변경이 빠졌을 수 있다" in pcmove.moved_text(twice.conn, PC, {"issues": {}, "moved": [ISSUE]})[1]
    t = {"branch": got["branch"], "head": got["head"], "wip": got["wip"]}
    assert pcmove._held(PC, "", t)[3].startswith("refs/wip/w2/")          # 다른 PC 에 뜨는 회차가 찾는 자리
