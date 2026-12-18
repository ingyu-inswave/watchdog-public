"""「이슈로 바꾸기」 화면과 바뀐 파일 보기(이슈 #20544 판 1 Task 12) — 확인 판, 고치기 시작한 줄, 커밋 줄의 손잡이와 판.

범위는 진짜 git 저장소로 잰다. 대화로 시작하지 않은 이슈의 흐름은 `tests/test_plain_talk.py` 의 골든이 지킨다."""
import re
import shutil

import pytest

import commits
import helpers
import plainchat
import plaindiff
import repos
import talk_data as tk
import talkview
import teampromote
import tracker
import transcript_data as td
from helpers import git


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    monkeypatch.setattr(plainchat, "_rules", lambda: teampromote._secret_rules(values=[]))
    monkeypatch.setattr(plainchat, "tell_soon", lambda iid: None)
    plaindiff._memo.clear()


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _chat(conn, text="토큰 <b> 어디에 있지?", repo=repos.NO_REPO, rows=(), tmp_path=None, monkeypatch=None):
    iid, _new = plainchat.create(conn, text, repo=repo, nonce="")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    if tmp_path is not None:
        sid, _bg = tk.session(conn, iid, 0, n=1)
        tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user(text + plainchat.tail(iid), "p1", ts=tk.z(1)), *rows, td.answer("했다.", ts=tk.z(90))])
    return iid


def _flow(conn, iid):
    code, h = talkview.render_flow(conn, iid, sid="", frm=tk.loc(-60), token="tok", agents={}, registry=(), now=tk.T0 + 3600)
    assert code == 200
    return h


def _made(name="EnterWorktree", inp=None, err=False):
    res = td.tool_result("w1", "ok", ts=tk.z(31))
    if err:
        res["message"]["content"][0]["is_error"] = True
    return [td.tool_use(name, "w1", inp or {"name": "x"}, ts=tk.z(30)), res]


# ── 확인 판 ─────────────────────────────────────────────────────────────────

def test_promote_panel_says_the_three_facts_and_holds_the_title(conn):
    iid = _chat(conn)
    code, h = plaindiff.handle_panel(f"/talk/{iid}/promote", {})
    assert code == 200 and h.count("<li>") == 3
    for t in ("이 목록에도 같은 자리에 「이슈」로 남는다", "10초 안에 되돌릴 수 있다", "팀원에게는 보이지 않는다"):
        assert t in h
    assert 'value="토큰 &lt;b&gt; 어디에 있지?"' in h and "<b>" not in h
    assert h.count('class="btn pri"') == 1 and "token" not in h


def test_team_repo_panel_says_neither_text_nor_files_go_and_names_the_report(conn, monkeypatch):
    iid = _chat(conn)
    assert "팀에는 보이지 않는다" not in plainchat.promote_facts(conn, iid)["sentence"]
    monkeypatch.setattr(plainchat, "_team_repo", lambda c, i: True)
    _code, h = plaindiff.handle_panel(f"/talk/{iid}/promote", {})
    assert "이 대화의 글과 붙인 파일은 팀에 안 올라간다" in h
    assert "제목, 고친 내용, 커밋, 리포트가 팀에 올라간다" in h       # 지금 올리기가 리포트까지 보낸다(teampromote._children)


def test_promote_panel_refuses_an_issue_and_a_number_that_never_was_a_chat(conn):
    iid = _chat(conn)
    plainchat.promote(conn, iid, "제목")
    assert plaindiff.handle_panel(f"/talk/{iid}/promote", {})[0] == 409
    plain = tracker.create(conn, "보통 이슈", body="본문", size="S")
    assert plaindiff.handle_panel(f"/talk/{plain}/promote", {})[0] == 404
    assert plaindiff.handle_panel(f"/talk/{plain}/files", {"sha": ["a" * 40]})[0] == 404


def test_panel_paths_are_only_the_two():
    assert plaindiff.is_panel_path("/talk/7/files") and plaindiff.is_panel_path("/talk/7/promote")
    assert not any(plaindiff.is_panel_path(p) for p in ("/talk/7", "/talk/7/unpromote", "/talk/list", "/talk/x/files"))


# ── 고치기 시작한 줄 ─────────────────────────────────────────────────────────

LINK = '>이슈로 바꾸기</button>'


@pytest.mark.parametrize("name,inp", [("EnterWorktree", {"name": "x"}), ("Bash", {"command": "cd a && git -C b worktree add ../w -b x"})])
def test_line_where_the_work_folder_was_made_ends_with_the_link(conn, tmp_path, monkeypatch, name, inp):
    iid = _chat(conn, rows=_made(name, inp), tmp_path=tmp_path, monkeypatch=monkeypatch)
    h = _flow(conn, iid)
    assert h.count("코드를 고치기 시작했다") == 1 and h.count(LINK) == 1 and f'/talk/{iid}/promote"' in h
    assert "머지할 때는 팀 이슈가 된다" not in h


def test_no_link_when_the_setting_is_off_or_it_is_already_an_issue(conn, tmp_path, monkeypatch):
    iid = _chat(conn, rows=_made(), tmp_path=tmp_path, monkeypatch=monkeypatch)
    tracker.setting_set(conn, "chat.promote_hint", "0")
    h = _flow(conn, iid)
    assert "코드를 고치기 시작했다" in h and LINK not in h
    tracker.setting_set(conn, "chat.promote_hint", "1")
    plainchat.promote(conn, iid, "제목")
    h = _flow(conn, iid)
    assert "코드를 고치기 시작했다" in h and LINK not in h


def test_team_folder_says_it_becomes_a_team_issue(conn, tmp_path, monkeypatch):
    monkeypatch.setattr(plainchat, "_team_repo", lambda c, i: True)
    iid = _chat(conn, rows=_made(), tmp_path=tmp_path, monkeypatch=monkeypatch)
    assert "원래 코드는 그대로다. 머지할 때는 팀 이슈가 된다 · <button" in _flow(conn, iid)


# ── 「이슈 #N 이 됐다」 줄 ─────────────────────────────────────────────────────

def _josa(n):
    return "이" if str(n)[-1] in "013678" else "가"


def test_became_line_josa_follows_the_last_digit():
    for n, j in ((2550, "이"), (14, "가"), (13, "이"), (2, "가"), (6, "이"), (9, "가")):
        assert f"이슈 #{n} {j} 됐다" in plaindiff.became_html({"id": n})


def _became(conn, iid, sec=40):
    import datetime
    plainchat.promote(conn, iid, "제목", now=datetime.datetime.fromtimestamp(tk.T0 + sec))


def test_became_line_stands_at_the_time_of_the_change_personal_repo(conn):
    iid = _chat(conn)
    assert "됐다" not in _flow(conn, iid)
    _became(conn, iid)
    h = _flow(conn, iid)
    assert h.count("됐다") == 1 and f"이슈 #{iid} {_josa(iid)} 됐다</b>" in h and "팀에 안 올라간다" not in h and "add_task" in h


def test_became_line_in_a_team_repo_says_what_does_not_go(conn, monkeypatch):
    monkeypatch.setattr(plainchat, "_team_repo", lambda c, i: True)
    iid = _chat(conn)
    _became(conn, iid)
    h = _flow(conn, iid)
    assert (f"이슈 #{iid} {_josa(iid)} 됐다</b> · 팀 저장소라 이슈로 올려 머지한다. 이 대화의 글과 붙인 파일은 팀에 안 올라간다") in h


def test_became_line_goes_with_the_undo_and_is_never_a_row(conn):
    iid = _chat(conn)
    logs, files = len(tracker.logs(conn, iid)), len(tracker.files_for(conn, iid))
    import datetime
    plainchat.promote(conn, iid, "제목", now=datetime.datetime.now())
    assert "됐다" in _flow(conn, iid)
    assert (len(tracker.logs(conn, iid)), len(tracker.files_for(conn, iid))) == (logs, files)   # 팀에 올라가는 기록에 안 낀다
    plainchat.unpromote(conn, iid)
    assert "됐다" not in _flow(conn, iid)


def test_failed_or_other_tools_do_not_start_the_line(conn, tmp_path, monkeypatch):
    rows = _made(err=True)
    assert plaindiff.worktree_at(rows) is None
    assert plaindiff.worktree_at(_made("Bash", {"command": "git worktree list; echo add"})) is None
    assert plaindiff.worktree_at(_made()[:1]) is None            # 아직 끝나지 않은 부름


def test_ordinary_issue_gets_neither(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "보통", body="본문", size="S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p1", ts=tk.z(1)), *_made(), td.answer("끝", ts=tk.z(90))])
    tracker.commit_add(conn, iid, "a" * 40, subject="x", at=tk.loc(40))
    h = _flow(conn, iid)
    assert "고치기 시작했다" not in h and "바뀐 파일" not in h and "po-" not in h


# ── 바뀐 파일 ────────────────────────────────────────────────────────────────

@pytest.fixture
def repo(tmp_path, monkeypatch):
    p = tmp_path / "repo"
    p.mkdir()
    git(p, "init", "-q", "-b", "main")
    (p / "a.txt").write_text("1\n2\n")
    (p / "gone.txt").write_text("x\n")
    git(p, "add", "-A")
    git(p, "commit", "-qm", "처음")
    helpers.use_repo(monkeypatch, "edge", p, base="main")
    return p


def _work(p, iid):
    """딴 작업 폴더에서 커밋 둘 → 두 sha. 기준 브랜치는 그새 앞으로 간다."""
    w = p.parent / "w"
    git(p, "worktree", "add", "-q", str(w), "-b", "feat")
    (w / "a.txt").write_text("1\n2\n3\n")
    (w / "한글 <b>.bin").write_bytes(b"\0\1\2")
    git(w, "add", "-A")
    git(w, "commit", "-qm", f"[#{iid}] 하나")
    one = git(w, "rev-parse", "HEAD")
    git(w, "rm", "-q", "gone.txt")
    git(w, "commit", "-qm", f"[#{iid}] 둘")
    (p / "other.txt").write_text("남의 것\n")
    git(p, "add", "-A")
    git(p, "commit", "-qm", "남의 커밋")
    return one, git(w, "rev-parse", "HEAD")


def _found(monkeypatch, iid, shas):
    commits.remember(iid, [{"sha": s, "at": tk.loc(40 + n), "subject": f"[#{iid}] {n}", "repo": "edge", "gh_repo": "", "source": "git",
                            "unmerged": True, "branch": "feat"} for n, s in enumerate(shas)])


def _files(iid, sha):
    return plaindiff.handle_panel(f"/talk/{iid}/files", {"sha": [sha]})


def test_last_commit_line_counts_the_branch_and_the_panel_lists_it(conn, tmp_path, monkeypatch, repo):
    iid = _chat(conn, repo="edge", tmp_path=tmp_path, monkeypatch=monkeypatch)
    one, two = _work(repo, iid)
    _found(monkeypatch, iid, (one, two))
    h = _flow(conn, iid)
    assert h.count("개 보기</button>") == 1 and "바뀐 파일 3개 보기" in h and f"/talk/{iid}/files?sha={two}" in h
    code, h = _files(iid, two)
    assert code == 200 and "바뀐 파일 3개" in h and "원래 코드는 아직 그대로다" in h
    assert '<bdi>a.txt</bdi></span><span class="n">+1 −0<' in h and '<bdi>gone.txt</bdi></span><span class="n">+0 −1<' in h
    assert "바이너리" in h and "한글 &lt;b&gt;.bin" in h and "<b>" not in h and "other.txt" not in h and "+1 −1" in h


def test_two_or_more_commits_fold_into_one_row_that_opens_to_each_commit(conn, tmp_path, monkeypatch, repo):
    iid = _chat(conn, repo="edge", tmp_path=tmp_path, monkeypatch=monkeypatch)
    one, two = _work(repo, iid)
    _found(monkeypatch, iid, (one, two))
    h = _flow(conn, iid)
    assert "커밋 2개 · [#%d] 0 외 1개" % iid in h and h.count('class="po-cm"') == 1
    row = re.search(r'<div class="po-cm"><details class="more"[^>]*>.*?</details></div>', h, re.S).group(0)
    assert row.count("<code>") == 2 and f"[#{iid}] 0" in row and f"[#{iid}] 1" in row     # 열면 커밋마다 한 줄
    assert h.count("바뀐 파일 3개 보기") == 1 and h.index("바뀐 파일 3개 보기") > h.index("</details>")   # 손잡이는 묶음 아래에 그대로


def test_total_deadline_leaves_the_rest_unread_and_unremembered(conn, tmp_path, monkeypatch, repo):
    iid = _chat(conn, repo="edge", tmp_path=tmp_path, monkeypatch=monkeypatch)
    one, two = _work(repo, iid)
    _found(monkeypatch, iid, (one, two))
    monkeypatch.setattr(plaindiff, "TOTAL_SEC", -1)             # 마감이 이미 지났다 — git 을 한 번도 안 부른다
    calls = []
    real = plaindiff.gitlog._run
    monkeypatch.setattr(plaindiff.gitlog, "_run", lambda *a, **k: calls.append(a) or real(*a, **k))
    h = _flow(conn, iid)
    assert ">바뀐 파일 보기</button>" in h and "바뀐 파일 3개" not in h and not calls
    assert not plaindiff._memo and not plaindiff._flying      # 못 잰 값을 메모에 안 남겨 다음 GET 이 이어 잰다
    monkeypatch.setattr(plaindiff, "TOTAL_SEC", 8)
    assert "바뀐 파일 3개 보기" in _flow(conn, iid)


def test_every_git_call_gets_a_bounded_time(conn, monkeypatch, repo):
    seen = []
    real = plaindiff.gitlog._run
    monkeypatch.setattr(plaindiff.gitlog, "_run", lambda *a, **k: seen.append(k.get("timeout")) or real(*a, **k))
    one, _two = _work(repo, 7)
    plaindiff.span("edge", one, (), dl=plaindiff.time.monotonic() + 3)
    assert seen and all(t is not None and t <= 3 for t in seen)           # 이름 푸는 한 번도 60초 기본값이 아니다


def test_one_commit_stays_a_plain_line_with_the_handle(conn, tmp_path, monkeypatch, repo):
    iid = _chat(conn, repo="edge", tmp_path=tmp_path, monkeypatch=monkeypatch)
    one, _two = _work(repo, iid)
    _found(monkeypatch, iid, (one,))
    h = _flow(conn, iid)
    assert "po-cm" not in h and "외 " not in h.split("커밋")[1][:80] and h.count("바뀐 파일") == 1


def test_ordinary_issue_commit_rows_are_unchanged(conn, tmp_path, monkeypatch):
    iid = tracker.create(conn, "보통", body="본문", size="S")
    conn.execute("UPDATE issue SET created=? WHERE id=?", (tk.loc(-5), iid))
    conn.commit()
    sid, _bg = tk.session(conn, iid, 0, n=1)
    tk.transcript(tmp_path, monkeypatch, sid, [td.turn_user("일", "p1", ts=tk.z(1)), td.answer("끝", ts=tk.z(90))])
    for n in range(2):
        tracker.commit_add(conn, iid, f"{n + 1}" * 40, subject=f"[#{iid}] c{n}", at=tk.loc(40 + n))
    h = _flow(conn, iid)
    assert h.count("커밋 <code>") == 2 and "po-cm" not in h and "개 · " not in h and "po-" not in h


def test_after_the_merge_it_reads_the_merge_commit_even_without_the_branch(conn, tmp_path, monkeypatch, repo):
    iid = _chat(conn, repo="edge", tmp_path=tmp_path, monkeypatch=monkeypatch)
    one, two = _work(repo, iid)
    git(repo, "merge", "-q", "--no-ff", "-m", f"[#{iid}] 머지", "feat")
    m = git(repo, "rev-parse", "HEAD")
    git(repo, "worktree", "remove", "--force", str(repo.parent / "w"))
    git(repo, "branch", "-D", "feat")
    tracker.commit_add(conn, iid, two, subject="둘", at=tk.loc(41))             # 저장소를 모르는 행 — 머지한 저장소에서 찾는다
    monkeypatch.setattr(tracker, "merge_reqs_for", lambda c, i: [{"id": 9, "repo": "edge", "branch": "feat", "base": "main", "state": "merged",
                                                                   "detail": f"{m} main", "created": tk.loc(50), "updated": tk.loc(60), "green": ""}])
    assert "바뀐 파일 3개 보기" in _flow(conn, iid)
    code, h = _files(iid, two)
    assert code == 200 and "main 에 들어간 것이다." in h and f"{m}^1" not in h and f"..{m}" in h and "other.txt" not in h


def test_a_commit_that_is_gone_is_told_in_words(conn, tmp_path, monkeypatch, repo):
    iid = _chat(conn, repo="edge", tmp_path=tmp_path, monkeypatch=monkeypatch)
    _found(monkeypatch, iid, ("d" * 40,))
    assert ">바뀐 파일 보기</button>" in _flow(conn, iid)
    code, h = _files(iid, "d" * 40)
    assert code == 200 and "저장소에 남아 있지 않다" in h
    shutil.rmtree(repo)
    plaindiff._memo.clear()
    assert "읽지 못했다" in _files(iid, "d" * 40)[1]


def test_panel_takes_only_the_commits_of_this_chat(conn, repo):
    iid = _chat(conn, repo="edge")
    head = git(repo, "rev-parse", "HEAD")
    for sha in (head, "HEAD", "", "--output=/tmp/x", "main"):
        code, h = _files(iid, sha)
        assert code == 404 and "a.txt" not in h, sha


def test_long_list_is_cut(conn, monkeypatch, repo):
    iid = _chat(conn, repo="edge")
    for n in range(5):
        (repo / f"n{n}").write_text("1\n")
    git(repo, "checkout", "-qb", "feat")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "많다")
    sha = git(repo, "rev-parse", "HEAD")
    _found(monkeypatch, iid, (sha,))
    monkeypatch.setattr(plaindiff, "FILES_MAX", 2)
    h = _files(iid, sha)[1]
    assert "바뀐 파일 5개" in h and h.count("<bdi>") == 2 and "나머지 3개" in h


def test_the_code_screen_behind_the_panel_opens_without_code_server(conn, monkeypatch, repo):
    """판의 줄이 여는 범위 화면 — code-server 주소를 안 정한 관제소에서 열리지 않았다."""
    import gitlog
    iid = _chat(conn, repo="edge")
    one, two = _work(repo, iid)
    _found(monkeypatch, iid, (two,))
    monkeypatch.setattr(gitlog, "_codeopen_url", lambda path: None)
    h = _files(iid, two)[1]
    rev, anchor = re.search(r'/git/edge/([0-9a-f.]+)#(f-a\.txt)"', h).groups()
    code, page = gitlog.render_page("edge", rev)
    assert code == 200 and f'id="{anchor}"' in page and "code-server 그래프" not in page
