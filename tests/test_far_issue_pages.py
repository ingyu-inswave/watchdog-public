"""이슈 화면들이 다른 PC 의 워크트리를 읽나(이슈 #20676 판 5 task 4) — 회차의 원장, HANDOFF.md, 강제 이어달리기의 인계문, 바로가기, 작업 폴더의 상태.

`test_wtread.World` 의 가짜 창구(진짜 몸통)와 진짜 git 을 쓴다. 모르는 것을 「없다」고 하지 않나와, 목록이 창구를 기다리지 않나를 함께 본다."""
import os
import shutil
import subprocess
import threading
import time

import pytest

import chain_state
import farside
import flow
import forcerelay
import issues
import links
import mirror
import sessguard
import sessionlist
import sessionsteps
import talkflow
import tracker
import workledger
import wtread
from test_wtread import World, _commit, _g, fresh  # noqa: F401 — `fresh` 는 autouse 다

SID = "aaaaaaaa-0000-4000-8000-000000000001"
REAL = {name: getattr(links, name) for name in ("branch_map_for", "worktree_index", "folder_map_for", "folder_state")}      # 막기 전(수집 때)
PLAN = "## Task 1: 첫 일\n\n## Task 2: 둘째 일\n"


@pytest.fixture
def far(tmp_path, monkeypatch, conn):
    """이슈 #7 의 세션이 w1 에서 돌았고 그 워크트리 `i7` 이 거기 있다."""
    for memo in (workledger._FAR, workledger._READ, links._STATUS_MEMO, links._DIFF_MEMO, sessguard._TOLD):
        memo.clear()
    w = World(tmp_path, monkeypatch)
    w.conn = conn
    while (iid := tracker.create(conn, title=f"이슈 {time.monotonic_ns()}", body="본문", size="S")) < 7:
        pass
    assert iid == 7
    conn.execute("UPDATE issue SET state='doing' WHERE id=7")
    conn.execute("INSERT INTO issue_session(issue_id, bg_id, claude_sid, tmux, origin, created, pc) VALUES(7, ?, ?, '', 'launch', '2026-12-25T10:00:00', 'w1')",
                 (SID[:8], SID))
    conn.commit()
    return w


def settle():
    """뒤에서 재는 것이 끝날 때까지."""
    for row in list(wtread._behind.values()):
        if row[2] is not None:
            assert row[2].wait(20)


def stale():
    """다음에 물으면 새로 잰다."""
    for row in wtread._behind.values():
        row[0] = -1e9 if row[0] is not None else None


def slow(world, monkeypatch, sec=3):
    """창구가 답을 `sec` 초 끈다 → 부른 스레드들."""
    who = []

    def ask(pc, do, args, *, timeout):
        who.append(threading.current_thread())
        time.sleep(sec)
        return world.road(pc, do, args, timeout=timeout)
    monkeypatch.setattr("farside.ask", ask)
    return who


# ── HANDOFF.md ────────────────────────────────────────────────────────────

def test_handoff_page_draws_the_text_of_the_other_pc(far):
    (far.wt / "HANDOFF.md").write_text("# 인계\n\n첫 액션은 **이것**\n")
    code, html = issues.render_handoff(7)
    assert code == 200 and ">이것</" in html and f"w1:{far.wt}/HANDOFF.md" in html
    assert chain_state.find_handoff(7) == f"w1:{far.wt}/HANDOFF.md"


def test_no_handoff_there_is_404_and_unknown_is_not(far):
    far.road.down = "w1 에 안 닿는다"
    code, html = issues.render_handoff(7)
    assert code == 200 and issues.HANDOFF_UNKNOWN in html and "w1 에 안 닿는다" in html and issues.HANDOFF_MISSING not in html
    row = chain_state.build(far.conn, 7, live=set())["open"][0]
    assert row["handoff"] == "" and "w1 에 안 닿는다" in row["handoff_unknown"]
    assert "모름 — w1:i7: " in issues._chain_state_lines(chain_state.build(far.conn, 7, live=set()), iid=7)
    far.road.down = ""
    stale()
    chain_state.find_handoff(7)
    settle()
    code, html = issues.render_handoff(7)
    assert code == 404 and issues.HANDOFF_MISSING in html
    assert "handoff_unknown" not in chain_state.build(far.conn, 7, live=set())["open"][0]


def test_the_last_read_handoff_stays_when_the_pc_goes_away(far):
    (far.wt / "HANDOFF.md").write_text("# 앞서 읽은 글\n")
    issues.render_handoff(7)
    far.road.down = "w1 에 안 닿는다"
    stale()
    chain_state.find_handoff(7)
    settle()
    code, html = issues.render_handoff(7)
    assert code == 200 and "앞서 읽은 글" in html and issues.HANDOFF_OLD in html and "w1 에 안 닿는다" in html


def test_the_seam_says_unknown_until_the_pc_answers(far):
    """대화의 인계 이음매 — 못 읽는 동안은 「찾을 수 없다」가 아니다."""
    issue = {"tags": ""}
    far.road.down = "w1 에 안 닿는다"
    assert talkflow._handoff_place(7, issue, True) == "unknown" and talkflow._handoff_place(7, issue, False) == "gone"
    settle()
    assert talkflow._handoff_place(7, issue, True) == "unknown"
    far.road.down = ""
    for text, want in ((None, "gone"), ("인계", "file")):
        if text:
            (far.wt / "HANDOFF.md").write_text(text)
        stale()
        talkflow._handoff_place(7, issue, True)
        settle()
        assert talkflow._handoff_place(7, issue, True) == want


def test_the_last_read_handoff_goes_with_its_worktree(far):
    """닿았는데 워크트리가 없으면 앞서 읽은 것도 버린다 — 목록이 아직 옛것이어도 그렇다."""
    (far.wt / "HANDOFF.md").write_text("# 앞서 읽은 글\n")
    issues.render_handoff(7)
    assert workledger._READ
    _g(far.far, "worktree", "remove", "--force", str(far.wt))
    stale()
    chain_state.find_handoff(7)
    settle()
    code, html = issues.render_handoff(7)
    assert code == 404 and "앞서 읽은 글" not in html and not workledger._READ
    assert "handoff_unknown" not in chain_state.build(far.conn, 7, live=set())["open"][0]


def test_a_list_that_did_not_come_is_unknown_only_for_issues_of_that_pc(far):
    other = tracker.create(far.conn, title="여기서 돈 이슈", body="본문", size="S")
    os.remove(far.mirror / "w1/trees.json")
    workledger._FAR.clear()
    rows = {i: chain_state.build(far.conn, i, live=set())["open"][0] for i in (7, other)}
    assert "w1 에서 워크트리 목록이 아직 안 왔다" in rows[7]["handoff_unknown"] and "handoff_unknown" not in rows[other]
    probe = links.Probe()
    assert probe.work_state(7) == "?" and probe.work_state(other) is None


def test_the_handoff_of_this_pc_comes_first(far, tmp_path):
    here = far.hub / ".worktrees/i7-here"
    here.mkdir(parents=True)
    (here / "HANDOFF.md").write_text("# 여기\n")
    assert chain_state.find_handoff(7) == str(here / "HANDOFF.md") and not far.road.asked


# ── 회차의 원장 ───────────────────────────────────────────────────────────

def ledger_of(far, live=True):
    notes = []
    rnd = sessionlist.Round(7, 1, 1, SID[:8], SID, "launch", "2026-12-25T10:00:00", "" if live else "2026-12-25T12:00:00", pc="w1")
    return sessionsteps._ledger_for(far.conn, rnd, {"tags": ""}, live=live, notes=notes), notes


def test_live_round_reads_the_ledger_of_the_other_pc(far):
    d = far.wt / ".superpowers/sdd/p"
    d.mkdir(parents=True)
    _commit(far.wt, "계획", **{"plans/p.md": PLAN})
    far.gather()
    far.report()
    (d / "progress.md").write_text("plan: plans/p.md\nTask 1: complete\n")
    got, notes = ledger_of(far)
    assert got is None and "아직 안 읽었다" in notes[0]
    settle()
    got, notes = ledger_of(far)
    assert not notes and [(t.key, t.name, t.state) for t in got.tasks] == [("1", "첫 일", "d"), ("2", "둘째 일", "t")]
    far.road.down = "w1 에 안 닿는다"
    stale()
    ledger_of(far)
    settle()
    assert ledger_of(far)[0].tasks == got.tasks


def test_an_old_ledger_says_so_only_when_the_pc_was_reached(far, monkeypatch):
    """안 닿는 PC 는 행이 말한다. 닿았는데 읽기가 졌으면 앞서 읽은 진행이 지금 것처럼 서지 않게 까닭이 붙는다."""
    (far.wt / "HANDOFF.md").write_text("| # | 태스크 | 상태 |\n|---|---|---|\n| 1 | 첫 일 | ✅ |\n")
    ledger_of(far)
    settle()
    assert ledger_of(far)[1] == []
    for boom, said in ((farside.Away("w1 에 안 닿는다"), []), (farside.Failed("자리가 없다", "busy"), ["에 읽은 것이다 — 자리가 없다"])):
        def ask(*a, _boom=boom, **k):
            raise _boom
        monkeypatch.setattr("farside.ask", ask)
        stale()
        ledger_of(far)
        settle()
        got, notes = ledger_of(far)
        assert got.tasks and len(notes) == len(said) and all(s in n for s, n in zip(said, notes))


def test_a_round_without_a_ledger_is_known_to_have_none(far):
    ledger_of(far)
    settle()
    assert ledger_of(far) == (None, [])


def test_a_round_on_a_pc_without_a_mirror_is_unknown(far):
    shutil.rmtree(far.mirror / "w1")
    workledger._FAR.clear()
    got, notes = ledger_of(far)
    assert got is None and "거울이 없다" in notes[0]


def test_an_ended_round_reads_the_handoff_refs_of_the_other_pc(far):
    text = "| # | 태스크 | 상태 |\n|---|---|---|\n| 1 | 저쪽 일 | ✅ |\n"
    _g(far.wt, "add", "-A")
    (far.wt / "HANDOFF.md").write_text(text)
    _g(far.wt, "add", "-f", "HANDOFF.md")
    env = {**os.environ, "GIT_COMMITTER_DATE": "2026-12-25T11:00:00+09:00", "GIT_AUTHOR_DATE": "2026-12-25T11:00:00+09:00"}
    tree = _g(far.wt, "write-tree").strip()
    sha = subprocess.run(["git", "-C", str(far.wt), "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", tree, "-p", "HEAD", "-m", "[#7] 인계"],
                         env=env, capture_output=True, text=True, check=True).stdout.strip()
    _g(far.hub, "fetch", "-q", str(far.wt), f"+{sha}:refs/pc/w1/handoff/a/feat")
    workledger._LOG_MEMO.clear()
    got, notes = ledger_of(far, live=False)
    assert not notes and [t.name for t in got.tasks] == ["저쪽 일"]
    # 거기 상자가 쓴 판은 제목이 상자의 글이라 이슈에 안 선다(이슈 #20643)
    _g(far.hub, "update-ref", "-d", "refs/pc/w1/handoff/a/feat")
    _g(far.hub, "fetch", "-q", str(far.wt), f"+{sha}:refs/pc/w1/handoff/api/0123abcd/feat")
    assert workledger.handoff_versions(str(far.hub), "main", 7) == []


def test_box_handoffs_follow_the_page_of_the_other_pc(far, monkeypatch):
    """다른 PC 의 HANDOFF.md 화면에도 붙은 API 세션이 상자에서 저장한 것이 이어 선다. 상자의 글은 링크 없는 글자다."""
    monkeypatch.setattr(chain_state, "box_handoffs", lambda boxed, most: ([("0123abcd", "feat", "2026-12-25T10:00:00", "상자의 글", 13)], 0))
    (far.wt / "HANDOFF.md").write_text("# 저쪽 인계\n")
    code, html = issues.render_handoff(7)
    assert code == 200 and html.index("저쪽 인계") < html.index("refs/handoff/api/0123abcd/feat") < html.index("상자의 글")


# ── 강제 이어달리기 ───────────────────────────────────────────────────────

def brief(far, cwd=None):
    f = forcerelay.gather(far.conn, 7, {"bg": SID[:8], "sid": SID, "cwd": str(cwd or far.wt), "pc": "w1"},
                          git=lambda *a: pytest.fail("이 PC 의 git 을 불렀다"), path_for=lambda sid: "")
    return f, *forcerelay.build_brief(f, first_msg=False)


def test_forced_relay_says_what_the_folder_there_holds(far):
    (far.wt / "HANDOFF.md").write_text("# 인계\n")
    f, text, parts = brief(far)
    assert f"{far.wt}/HANDOFF.md — 먼저 읽어라" in text and f"w1:{far.wt}" not in text
    assert f["branch"] == "feat" and f"{far.wt} · w1 · feat — 커밋 안 한 파일 {len(f['dirty'])}개" in text
    here = subprocess.run(["git", "-C", str(far.wt), "status", "--porcelain", "-uall"], capture_output=True, text=True, check=True).stdout
    assert sorted(f["dirty"]) == sorted(here.splitlines())
    assert {n: w for n, w, _l in parts}["작업 폴더"].endswith(f"커밋 안 한 파일 {len(f['dirty'])}개")


def test_forced_relay_with_nothing_there_says_none(far):
    _f, text, _parts = brief(far, far.far)
    assert "## HANDOFF.md\n없음" in text and "main — 커밋 안 한 파일 0개" in text


def test_forced_relay_of_a_lost_pc_keeps_the_reason(far):
    far.road.down = "w1 에 안 닿는다"
    _f, text, _parts = brief(far)
    assert "w1 의 폴더라 관제소가 못 찾아봤다" in text and "브랜치와 커밋 안 한 파일을 못 봤다" in text and "0개" not in text
    far.snap()
    _f, text, _parts = brief(far)
    assert "에 떠 둔 것이다 — 그 뒤에 바뀐 것은 모른다" in text and "new.txt" in text


# ── 바로가기와 작업 폴더 ──────────────────────────────────────────────────

def test_shortcuts_of_an_issue_open_the_worktree_there(far, monkeypatch):
    monkeypatch.setattr(links.codeopen, "local_base", lambda: "https://code.example")
    probe = links.Probe(worktrees=workledger.far_trees().trees)
    b = links.branch_of_issue(far.conn, 7, probe=probe)
    assert (b.repo, b.branch, b.worktree) == ("app", "feat", f"w1:{far.wt}")
    got = {label: href for label, href, _ic in links.shortcuts(b, probe)}
    assert got[links.WATCH_LABEL] == links.folder_watch(probe, 7) == "/live/w1%3Ai7"
    assert "refs/pc/w1/heads/feat" in got[links.CHANGES_LABEL].replace("%2F", "/") and links.EDIT_LABEL not in got


def test_a_request_of_that_pc_never_opens_the_same_name_here(far):
    """관제소에 다른 `feat` 가 펴져 있다. 그 PC 의 워크트리가 있을 때도, 목록에서 빠진 뒤에도 같은 브랜치를 연다."""
    _g(far.hub, "worktree", "add", "-q", "-b", "feat", str(far.hub / ".worktrees/i7-here"))
    b = links.of_request({"repo": "app", "branch": "feat", "base": "main", "state": "queued", "pc": "w1"})
    got = {label: href for label, href, _ic in links.shortcuts(b, links.Probe())}
    assert "refs/pc/w1/heads/feat" in got[links.CHANGES_LABEL].replace("%2F", "/") and got[links.WATCH_LABEL] == "/live/w1%3Ai7"
    shutil.rmtree(far.mirror / "w1")
    workledger._FAR.clear()
    got = {label: href for label, href, _ic in links.shortcuts(b, links.Probe())}
    assert "refs/pc/w1/heads/feat" in got[links.CHANGES_LABEL].replace("%2F", "/") and links.WATCH_LABEL not in got


def test_an_unknown_list_opens_the_tracker_no_more(far, monkeypatch):
    (far.mirror / "w1" / "trees.json").write_text("{")
    workledger._FAR.clear()
    opened, real = [], tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: opened.append(1) or real(*a, **k))
    row = chain_state._open_row(far.conn, tracker.get(far.conn, 7), "", set(), "2026-12-25")
    assert not opened and "목록을 못 읽었다" in row["handoff_unknown"]


def test_a_branch_open_on_both_pcs_has_no_watch_link(far):
    _g(far.hub, "worktree", "add", "-q", "-b", "feat", str(far.hub / ".worktrees/i7-here"))
    here = links.livediff.WT("i7-here", str(far.hub / ".worktrees/i7-here"), str(far.hub), "main")
    got = links.branch_entries("app", "feat", branch_map={"feat": [here.path]}, worktrees={here.slug: here, **workledger.far_trees().trees})
    assert [label for label, _h, _i in got] == [links.CHANGES_LABEL] and got[0][1].startswith("/code/app/feat/")
    alone = links.branch_entries("app", "feat", branch_map={"feat": [here.path]}, worktrees={here.slug: here})
    assert links.WATCH_LABEL in [label for label, _h, _i in alone]


def state(iid=7):
    return links.Probe().work_state(iid)


def test_folder_state_there_is_unknown_then_measured_then_remembered(far):
    assert state() == "?"
    settle()
    assert state() == "code"
    _g(far.wt, "checkout", "-q", "main~0", "--", ".")
    _g(far.wt, "reset", "-q", "--hard", "main")
    _g(far.wt, "clean", "-qfd")
    far.gather()
    stale()
    state()
    settle()
    assert state() == "none"
    (far.wt / "note.md").write_text("글\n")
    stale()
    state()
    settle()
    assert state() == "doc"
    far.road.down = "w1 에 안 닿는다"
    stale()
    state()
    settle()
    assert state() == "doc"
    links._STATUS_MEMO.clear()
    assert state() == "?"


def test_a_commit_the_hub_lacks_is_not_read_as_nothing(far):
    _g(far.wt, "reset", "-q", "--hard", "main")
    _g(far.wt, "clean", "-qfd")
    _commit(far.wt, "아직 안 받은 커밋", **{"doc/x.md": "x\n"})
    state()
    settle()
    assert state() == "?"
    far.gather()
    assert state() == "doc"


def test_a_cut_name_list_is_not_read_as_documents_only(far, monkeypatch):
    monkeypatch.setattr(wtread, "NAMES_MAX", 1)
    _g(far.wt, "reset", "-q", "--hard", "main")
    _g(far.wt, "clean", "-qfd")
    (far.wt / "a.md").write_text("글\n")
    (far.wt / "z.py").write_text("x = 1\n")
    state()
    settle()
    assert state() == "?"


# ── 목록은 PC 를 안 기다리고, 다른 PC 가 없으면 하는 일이 그대로다 ────────

def draw(conn):
    """이슈 목록 한 번과 열린 사슬 — 행들과 걸린 초."""
    at = time.monotonic()
    got, _notes, _stale = flow.build(conn)
    chain_state.open_chains(conn, live=set())
    return got, time.monotonic() - at


def test_the_issue_list_never_waits_for_a_pc(far, monkeypatch):
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), ""))
    draw(far.conn)
    settle()
    _rows, quick = draw(far.conn)
    who = slow(far, monkeypatch)
    for memo in (wtread._behind, workledger._FAR, workledger._READ, links._STATUS_MEMO):
        memo.clear()
    rows, late = draw(far.conn)
    assert [r["iid"] for r in rows if r.get("iid") == 7] == [7]
    assert late < quick + 1 and threading.current_thread() not in who
    settle()
    assert who and threading.current_thread() not in who
    far.road.down = "w1 에 안 닿는다"
    stale()
    _rows, gone = draw(far.conn)
    assert gone < quick + 1
    settle()


def test_without_another_pc_these_screens_do_no_more_work(far, monkeypatch, conn):
    """새로 하는 일은 `sessguard.has_far` 한 번이 전부다 — 창구, 거울의 목록, git 이 하나도 안 는다."""
    shutil.rmtree(far.mirror)
    conn.execute("UPDATE issue_session SET pc=''")
    conn.commit()
    for memo in (workledger._FAR, sessguard._TOLD):
        memo.clear()
    for name, fn in REAL.items():                       # 루트 conftest 가 막은 진짜 조회들
        monkeypatch.setattr(links, name, fn)
    monkeypatch.setattr(sessionlist, "_assembled", lambda *a, **k: (([], [], 0), ""))
    here = far.hub / ".worktrees/i7-here"
    _g(far.hub, "worktree", "add", "-q", "-b", "feat7", str(here))
    (here / "HANDOFF.md").write_text("# 여기\n")
    (here / "x.py").write_text("x = 1\n")
    ids = [r[0] for r in conn.execute("SELECT id FROM issue ORDER BY id")]
    seen, real = {"far": 0, "git": 0, "mirror": 0}, (sessguard.has_far, subprocess.run, os.stat, os.scandir)
    root = mirror.root()

    def has_far():
        seen["far"] += 1
        return real[0]()

    def run(*a, **k):
        seen["git"] += 1
        return real[1](*a, **k)

    def on_disk(fn):
        def call(path=".", *a, **k):
            seen["mirror"] += str(path).startswith(root)
            return fn(path, *a, **k)
        return call
    monkeypatch.setattr(sessguard, "has_far", has_far)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(os, "stat", on_disk(real[2]))
    monkeypatch.setattr(os, "scandir", on_disk(real[3]))
    for name in ("far_trees", "far_probes", "ledger", "far_changes"):
        monkeypatch.setattr(wtread, name, lambda *a, _n=name, **k: pytest.fail(f"wtread.{_n} 를 불렀다"))
    monkeypatch.setattr(workledger, "FAR_TTL_S", 3600)

    def screens():
        for memo in (links.codeview._BRANCH_MAP_CACHE, links.codeview._WORKTREE_MAP_CACHE, links._STATUS_MEMO, links._DIFF_MEMO):
            memo.clear()
        probe = links.Probe()
        return [flow.build(conn), chain_state.open_chains(conn, live=set()), issues.render_handoff(7), issues.render_handoff(6),
                issues._chain_state_lines(chain_state.build(conn, 7, live=set()), iid=7),
                [(probe.work_state(i), links.branch_of_issue(conn, i, probe=probe), links.folder_watch(probe, i)) for i in ids]]
    new = screens()
    did = dict(seen)
    empty = wtread.Far({}, {})
    monkeypatch.setattr(workledger, "_far", lambda: (False, empty))
    seen.update(far=0, git=0, mirror=0)
    old = screens()
    assert new == old and did["git"] == seen["git"] and did["far"] - seen["far"] == 1
    assert did["git"] > 0 and new[2][0] == 200 and new[3][0] == 404 and new[-1][6][0] == "code" and new[-1][6][1].branch == "feat7"
    assert did["mirror"] - seen["mirror"] <= 2          # `has_far` 하나가 `mirror/` 를 보는 횟수


def test_the_handoff_refs_of_other_pcs_are_asked_only_with_another_pc(far, monkeypatch):
    asked, real = [], workledger._git
    monkeypatch.setattr(workledger, "_git", lambda repo, *a: (asked.append(a), real(repo, *a))[1])
    workledger._heads(str(far.hub), "main")
    assert workledger.FAR_HANDOFF_REFS in asked[-1]
    monkeypatch.setattr(workledger, "_far", lambda: (False, wtread.Far({}, {})))
    asked.clear()
    workledger._heads(str(far.hub), "main")
    assert len(asked) == 2 and asked[-1] == ("for-each-ref", "--format=%(refname) %(objectname)", "refs/handoff/")
