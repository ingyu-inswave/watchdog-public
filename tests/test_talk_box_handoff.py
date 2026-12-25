"""API 세션이 상자에서 저장한 인계문을 화면이 보여 주는가(이슈 #20643).

인계문은 구동기가 원래 저장소의 `refs/handoff/api/<세션 id 앞 8자>/<브랜치>` 로 가져온다. 제목은 상자가 지은 글이라 어느 이슈의 것인지는
그 세션이 트래커에서 붙은 이슈로만 정한다."""
import subprocess
import time

import pytest

import chain_state
import config
import issues
import sessionlist
import sessionsteps
import talk_data as tk
import talkflow
import tracker
import transcript_data as td
import workledger


def _git(repo, *args, inp="", at=None):
    env = None
    if at is not None:
        import os
        env = {**os.environ, "GIT_COMMITTER_DATE": tk.loc(at), "GIT_AUTHOR_DATE": tk.loc(at)}
    p = subprocess.run(["git", "-C", str(repo), *args], input=inp, capture_output=True, text=True, timeout=30, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-b", "main")
    _git(r, "config", "user.email", "t@t")
    _git(r, "config", "user.name", "t")
    _git(r, "commit", "--allow-empty", "-m", "base")
    monkeypatch.setattr(config, "MERGE_REPOS", {"t": {"path": str(r), "base": "main"}})
    return r


def _save(repo, bg, text, *, at, subject="[#999] 상자가 지은 제목", branch="feat"):
    """구동기가 가져온 판 하나."""
    blob = _git(repo, "hash-object", "-w", "--stdin", inp=text)
    tree = _git(repo, "mktree", inp=f"100644 blob {blob}\tHANDOFF.md\n")
    sha = _git(repo, "commit-tree", tree, "-p", "HEAD", "-m", subject, at=at)
    _git(repo, "update-ref", f"refs/handoff/api/{bg}/{branch}", sha)


def _session(conn, iid, sec, *, n, origin="launch", driver="api"):
    sid, bg = tk.session(conn, iid, sec, n=n, origin=origin)
    conn.execute("UPDATE issue_session SET driver=? WHERE bg_id=?", (driver, bg))
    conn.commit()
    return sid, bg


def _relayed(tmp_path, monkeypatch, conn, iid, *, driver="api"):
    """세 회차를 인계로 잇는다 → [(sid, bg)]."""
    s = [_session(conn, iid, 100 * (n - 1), n=n, origin="inherit" if n > 1 else "launch", driver=driver) for n in (1, 2, 3)]
    for n, (sid, _bg) in enumerate(s):
        tk.transcript(tmp_path, monkeypatch, sid, [td.answer("일", ts=tk.z(100 * n + 10))])
    return s


def _seams(conn, iid):
    f = talkflow.build(conn, iid, frm=tk.loc(0))
    return [it["ho"] for it in f["items"] if it["kind"] == "seam" and it["th"]["seam"] == "handoff"]


def test_box_bgs_are_the_bound_api_sessions(repo):
    """커밋 제목으로 붙은 행과 Claude 세션은 아니고, 두 이슈에 붙은 세션은 두 이슈의 것이다."""
    conn = tracker.connect()
    a, b = (tracker.create(conn, t, size="S") for t in ("가", "나"))
    _s1, own = _session(conn, a, 0, n=1)
    _session(conn, a, 10, n=2, driver="")
    _session(conn, a, 20, n=3, origin="commit")
    conn.execute("INSERT INTO issue_session(issue_id,tmux,created,bg_id,origin,driver) VALUES(?,?,?,?,'attach','api')",
                 (b, "x", tk.loc(30), own))
    conn.commit()
    assert tracker.box_bgs(conn, a) == {own} and tracker.box_bgs(conn, b) == {own}


def test_api_relay_seams_link_to_the_handoff_the_old_session_saved(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    assert _seams(conn, iid) == ["gone", "gone"]                      # 저장한 것이 없다
    _save(repo, s[0][1], "# 첫 인계\n<script>alert(1)</script>", at=50)
    assert _seams(conn, iid) == ["file", "gone"]                      # 이음매마다 그 앞 세션의 것을 본다
    _save(repo, s[1][1], "# 둘째 인계", at=150)
    assert _seams(conn, iid) == ["file", "file"]
    code, html = issues.render_handoff(iid)
    assert code == 200 and html.index("둘째 인계") < html.index("첫 인계")
    assert "<script>alert(1)" not in html and "&lt;script&gt;" in html
    assert f"refs/handoff/api/{s[1][1]}/feat" in html


def test_one_talk_build_asks_git_for_box_handoffs_once_per_repo(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    _save(repo, s[0][1], "첫 인계", at=50)
    calls, real = [], chain_state.workledger._git
    monkeypatch.setattr(chain_state.workledger, "_git", lambda r, *a: calls.append(a[0]) or real(r, *a))
    assert _seams(conn, iid) == ["file", "gone"] and calls.count("for-each-ref") == 1


def test_a_box_handoff_does_not_reach_an_issue_its_title_names(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    mine = tracker.create(conn, "내 것", size="S")
    other = tracker.create(conn, "남의 것", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, mine)
    _save(repo, s[0][1], "상자가 쓴 판", at=50, subject=f"[#{other}] 남의 이슈를 적은 제목")
    assert issues.render_handoff(other)[0] == 404
    assert "상자가 쓴 판" in issues.render_handoff(mine)[1]


def test_a_box_handoff_is_shown_as_plain_text_not_markdown(repo, tmp_path, monkeypatch):
    """상자가 지은 글이라 md 로 읽지 않는다. 워크트리의 HANDOFF.md 는 그대로 md 다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    path = repo / ".claude" / "worktrees" / f"i{iid}-x" / "HANDOFF.md"
    path.parent.mkdir(parents=True)
    path.write_text("**워크트리**")
    _save(repo, s[0][1], "# 머리\n**굵게** [글](https://a.example)", at=50)
    html = issues.render_handoff(iid)[1]
    assert "<b>워크트리</b>" in html
    assert "# 머리\n**굵게** [글](https://a.example)</pre>" in html


def test_a_huge_hostile_handoff_does_not_stall_the_page(repo, tmp_path, monkeypatch):
    """`[` 만 이은 512KB 는 md 로 그리면 몇 분을 GIL 을 쥔 채 돈다. 앞부분만 보이고 그렇다고 말한다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    for n, (_sid, bg) in enumerate(s):
        _save(repo, bg, "[" * 512 * 1024, at=50 + n)
    monkeypatch.setattr(issues, "md_html", lambda *a, **k: pytest.fail("상자의 글을 md 로 그렸다"))
    t0 = time.process_time()
    code, html = issues.render_handoff(iid)
    assert time.process_time() - t0 < 1
    assert code == 200 and html.count("앞 65,536바이트만 보인다") == 3 and "524,288바이트" in html
    assert html.count("[") < 3 * workledger.BOX_HANDOFF_MAX + 2000


def test_the_page_shows_the_newest_five_and_counts_the_rest(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    for n in range(5):
        _save(repo, s[0][1], f"판 {n}.", at=50 + n, branch=f"b{n}")
    assert "더 오래된 인계문" not in issues.render_handoff(iid)[1]
    for n in range(5, 7):
        _save(repo, s[0][1], f"판 {n}.", at=50 + n, branch=f"b{n}")
    html = issues.render_handoff(iid)[1]
    assert [n for n in range(7) if f"판 {n}." in html] == [2, 3, 4, 5, 6]
    assert "더 오래된 인계문 2개는 싣지 않았다" in html
    assert _seams(conn, iid) == ["file", "gone"]


def test_an_unbound_sessions_handoff_does_not_appear(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    _relayed(tmp_path, monkeypatch, conn, iid)
    _save(repo, "fedc9876", "안 붙은 세션의 판", at=50, subject=f"[#{iid}] 인계")
    assert _seams(conn, iid) == ["gone", "gone"] and issues.render_handoff(iid)[0] == 404


def test_the_worktree_file_comes_first_and_box_handoffs_follow(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    path = repo / ".claude" / "worktrees" / f"i{iid}-x" / "HANDOFF.md"
    path.parent.mkdir(parents=True)
    path.write_text("워크트리의 판")
    _save(repo, s[0][1], "상자의 판", at=50)
    html = issues.render_handoff(iid)[1]
    assert html.index("워크트리의 판") < html.index("상자의 판")


def test_claude_sessions_ask_git_nothing_for_box_handoffs(repo, tmp_path, monkeypatch):
    """Claude 로 도는 이슈의 화면과 캐시 열쇠는 그대로다."""
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid, driver="")
    _save(repo, s[0][1], "있어도 안 본다", at=50)
    monkeypatch.setattr(chain_state.workledger, "_git", lambda *a: pytest.fail(f"git {a[1]}"))
    assert _seams(conn, iid) == ["gone", "gone"] and issues.render_handoff(iid)[0] == 404
    (rnd, *_rest) = sessionlist.rounds_of(conn, iid)
    assert "box" not in sessionsteps._fingerprint(conn, rnd)


def test_the_past_round_ledger_reads_the_bound_box_handoff(repo, tmp_path, monkeypatch):
    conn = tracker.connect()
    iid = tracker.create(conn, "보통", size="S")
    s = _relayed(tmp_path, monkeypatch, conn, iid)
    first = sessionlist.rounds_of(conn, iid)[0]
    was = sessionsteps._fingerprint(conn, first)
    _save(repo, s[0][1], "| # | 태스크 | 상태 | x |\n|---|---|---|---|\n| 1 | 상자 일 | ✅ | |\n", at=50)
    notes = []
    got = sessionsteps._ledger_for(conn, first, tracker.get(conn, iid), live=False, notes=notes)
    assert notes == [] and [t.name for t in got.tasks] == ["상자 일"]
    assert was.endswith(f"|box:{','.join(sorted(bg for _s, bg in s))}")      # 붙은 세션이 늘면 영구 캐시를 다시 짓는다
