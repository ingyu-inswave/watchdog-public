"""다른 PC 의 세션이 쓴 글의 경로 링크(이슈 #20676) — 그 PC 의 것을 가리키고, 관제소 PC 의 같은 경로로는 안 간다. 거울과 DB 와 git 은 진짜이고
창구는 대역이다."""
import json
import subprocess
import time

import pytest

import codeview
import config
import fileview
import livediff
import mirror
import talkmedia
import textlinks
import tracker
import wtread

HERE, W1 = "aaaaaaaa", "bbbbbbbb"


def _git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                          capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def lab(tmp_path, monkeypatch):
    """저장소 `demo` 와 그 워크트리 `i1` 이 관제소 PC 와 w1 의 같은 자리에 있다. 브랜치와 파일은 다르다."""
    home = tmp_path / "home"
    repo = home / "git" / "demo"
    (repo / "docs").mkdir(parents=True)
    (home / "Documents" / "sub").mkdir(parents=True)
    (home / "Documents" / "sub" / "note.txt").write_text("관제소의 것")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv(mirror.ROOT_ENV, str(tmp_path / "mirror"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    _git(repo, "init", "-q", "-b", "main")
    (repo / "docs" / "a.md").write_text("a\n")
    (repo / ".gitignore").write_text(".worktrees/\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    wt = repo / ".worktrees" / "i1"
    _git(repo, "worktree", "add", "-q", "-b", "far", str(wt), "main")
    (wt / "docs" / "far.md").write_text("far\n")
    _git(wt, "add", "-A")
    _git(wt, "commit", "-qm", "far")
    head = _git(wt, "rev-parse", "HEAD")
    _git(wt, "checkout", "-q", "-b", "here", "main")
    (wt / "docs" / "here.md").write_text("here\n")
    _git(repo, "update-ref", "refs/pc/w1/heads/far", head)
    _git(repo, "update-ref", "refs/pc/w1/heads/main", base)
    monkeypatch.setattr(config, "MERGE_REPOS", {"demo": {"path": str(repo), "base": "main", "label": "demo"}})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo),))
    monkeypatch.setattr(config, "SEARCH_PLACES", {"documents": "~/Documents"})
    monkeypatch.setattr(config, "BASE_PATH", "")
    rows = [wtread.Change("?", "docs/new.md"), wtread.Change("D", "docs/a.md")]
    monkeypatch.setattr(livediff, "changes", lambda w, view: wtread.pack(view, head, "기준", head, "far", rows, set(), 300))
    memos = (codeview._BRANCH_MAP_CACHE, codeview._FAR_TIPS, wtread._behind, wtread._lists)

    class Lab:
        trees = [{"path": str(repo), "branch": "main", "head": base, "main": True, "ts": 1},
                 {"path": str(wt), "branch": "far", "head": head, "main": False, "ts": 1}]

        def join(self):
            d = tmp_path / "mirror" / "w1"
            d.mkdir(parents=True, exist_ok=True)
            (d / "trees.json").write_text(json.dumps({"at": 1, "repos": {"demo": {"tips": "x", "trees": self.trees}}}))
            self.fresh()

        def fresh(self):
            textlinks.clear()
            for memo in memos:
                memo.clear()

        def session(self, bg, pc):
            conn = tracker.connect()
            conn.execute("INSERT INTO bg_launch(bg_id,at,via,driver,pc) VALUES(?,?,?,?,?)", (bg, "2026-12-25T00:00:00", "", "", pc))
            conn.commit()
            conn.close()
    lab = Lab()
    lab.home, lab.repo, lab.wt, lab.head, lab.base = home, repo, wt, head, base
    lab.fresh()
    yield lab
    lab.fresh()


@pytest.fixture
def far(lab):
    lab.session(HERE, "")
    lab.session(W1, "w1")
    lab.join()
    return lab


def _by(bg):
    return textlinks.by_session(bg=bg)


def _href(bg, path, line=None):
    with _by(bg):
        return textlinks.path_href(str(path), line)


FAR = "/code/demo/far"


def _settled(bg, path):
    """커밋 안 한 것은 뒤에서 읽는다 — 읽은 뒤의 답."""
    _href(bg, path)
    end = time.monotonic() + 5
    while any(r[2] is not None for r in wtread._behind.values()) and time.monotonic() < end:
        time.sleep(0.01)
    return _href(bg, path)


def test_the_same_path_opens_the_writers_file(far):
    assert _href(W1, far.wt / "docs" / "far.md", 3) == FAR + "/blob/docs/far.md#L3"
    assert _href(HERE, far.wt / "docs" / "here.md") == "/code/demo/here/blob/docs/here.md"
    assert _href(HERE, far.wt / "docs" / "far.md") is None
    assert _href(W1, far.wt / "docs" / "here.md") is None          # 관제소 PC 에만 있다


def test_uncommitted_files_of_the_other_pc(far):
    assert _settled(W1, far.wt / "docs" / "new.md") == FAR + "/blob/docs/new.md"
    assert _href(W1, far.wt / "docs" / "a.md") is None             # 거기서 지웠다
    assert _href(W1, str(far.wt / "docs") + "/") == FAR + "/tree/docs"


def test_the_main_checkout_of_the_other_pc(far):
    """`/code/demo/main` 은 관제소의 본체다. 그 PC 의 것은 받은 ref 로 연다."""
    ref = "/code/demo/" + "refs/pc/w1/heads/main".replace("/", "%2F")
    assert _href(W1, far.repo / "docs" / "a.md") == ref + "/blob/docs/a.md"
    assert _href(HERE, far.repo / "docs" / "a.md") == "/code/demo/main/blob/docs/a.md"


def test_relative_paths(far):
    assert _href(W1, "docs/a.md") == "/code/demo/main/blob/docs/a.md"
    assert _href(W1, "docs/far.md") == FAR + "/blob/docs/far.md"
    assert _href(W1, "docs/here.md") is None
    assert _href(HERE, "docs/here.md") == "/code/demo/here/blob/docs/here.md"
    assert _href(W1, ".worktrees/i1/docs/far.md") == FAR + "/blob/docs/far.md"
    assert _href(W1, ".worktrees/i1/docs/here.md") is None


def test_outside_the_repos_the_link_names_the_pc(far):
    note = far.home / "Documents" / "sub" / "note.txt"
    assert _href(HERE, note, 2) == "/f/documents/sub/note.txt#L2"
    assert _href(W1, note, 2) == "/f/documents/sub/note.txt?pc=w1#L2"
    assert _href(W1, "~/Documents/only there.txt") == "/f/documents/only%20there.txt?pc=w1"
    for name in (".env", "x.key", "db.env", "sub", ".ssh/config.txt"):
        assert _href(W1, f"~/Documents/{name}") is None, name
    with _by(W1):
        assert talkmedia.place_href(str(note.with_name("p.png"))) == "/f/documents/sub/p.png?pc=w1"


def test_no_disk_of_this_pc_is_asked(far, monkeypatch):
    def no(*a, **k):
        raise AssertionError("이 PC 의 파일을 물었다")
    monkeypatch.setattr(fileview, "resolve", no)
    monkeypatch.setattr(textlinks, "_wt_sets", no)
    monkeypatch.setattr(textlinks, "_worktrees", no)
    for path in (far.wt / "docs" / "far.md", far.home / "Documents" / "a.txt", ".worktrees/i1/docs/far.md", "docs/far.md"):
        with _by(W1):
            assert textlinks._resolve(str(path)) is not None, path


def test_an_unknown_writer_gets_no_absolute_link(far):
    paths = (far.wt / "docs" / "here.md", far.repo / "docs" / "a.md", far.home / "Documents" / "sub" / "note.txt", "docs/here.md")
    for path in paths:
        assert _href("cccccccc", path) is None
        with textlinks.by(None):
            assert textlinks.path_href(str(path)) is None
    assert _href("cccccccc", "docs/a.md") == "/code/demo/main/blob/docs/a.md"      # 저장소의 파일 이름은 어느 PC 에서나 같다


@pytest.mark.parametrize("kind,session,linked", [("web", "", True), ("batch", "", True), ("", "", True), ("cli", HERE, True),
                                                 ("cli", W1, False), ("cli", "", False), ("tool", "", False), ("cli", "cccccccc", False)])
def test_rows(far, kind, session, linked):
    with textlinks.by_row({"src_kind": kind, "src_session": session}):
        got = textlinks.path_href(str(far.wt / "docs" / "here.md"))
    assert (got is not None) == linked


def test_a_row_without_its_author_columns_is_unknown(far):
    with textlinks.by_row({"text": "x"}):
        assert textlinks.path_href(str(far.repo / "docs" / "a.md")) is None


def test_a_decision_belongs_to_the_session_that_asked(far):
    conn = tracker.connect()
    ids = [conn.execute("INSERT INTO issue_log(issue_id,at,text,src_kind,src_session) VALUES(1,'2026-12-25T00:00:00','x','cli',?)", (bg,)).lastrowid
           for bg in (HERE, W1)]
    conn.commit()
    conn.close()
    got = []
    for lid in (*ids, None):
        with textlinks.by_decision({"log_id": lid}):
            got.append(textlinks.path_href(str(far.repo / "docs" / "a.md")))
    assert got[0] == "/code/demo/main/blob/docs/a.md" and "refs%2Fpc%2Fw1" in got[1] and got[2] is None


def test_an_unreadable_mirror_is_not_this_pc(far, monkeypatch):
    def broken():
        raise mirror.Unreadable("깨졌다")
    monkeypatch.setattr(mirror, "pcs", broken)
    textlinks.clear()
    assert _href(HERE, far.repo / "docs" / "a.md") is None


def test_the_writer_is_forgotten_after_the_text(far):
    p = str(far.repo / "docs" / "a.md")
    with pytest.raises(ZeroDivisionError), _by(W1):
        1 / 0
    with _by(W1), textlinks.by(""):
        assert textlinks.path_href(p) == "/code/demo/main/blob/docs/a.md"
    assert textlinks.path_href(p) == "/code/demo/main/blob/docs/a.md"


def test_talk_log_and_decision_texts_carry_their_writer(far):
    """자리마다 배선 — 같은 경로가 쓴 세션에 따라 다른 곳을 연다."""
    import decision_panel
    import decisions
    import inbox
    import sessionchat
    import talkview
    path = str(far.wt / "docs" / "far.md")
    log = {"id": 1, "text": f"보라 {path}", "at": "2026-12-25T00:00:00", "src_kind": "cli", "src_session": W1}
    want = f'href="{FAR}/blob/docs/far.md"'
    assert want in inbox._log_html(log)
    assert want in talkview._hist_parts(1, {"kind": "log", "row": log})[2]
    assert want in talkview._bodypop_html(1, "제목", {"body": path, "src_kind": "cli", "src_session": W1})
    rows = [{"kind": "say", "text": path}]
    ctx = type("Ctx", (), {"sid": W1 + "-0000", "turns": None, "joiner": None, "tail": lambda self: rows,
                           "mine": lambda self, c: [textlinks.esc(c["text"])]})()
    assert want in "".join(sessionchat.session_lines([], ctx))
    conn = tracker.connect()
    lid = conn.execute("INSERT INTO issue_log(issue_id,at,text,src_kind,src_session) VALUES(1,'2026-12-25T00:00:00','x','cli',?)", (W1,)).lastrowid
    did = tracker.add_decision(conn, issue_id=1, title="제목", body=f"보라 {path}", options=["가", "나"], log_id=lid)
    did = did["id"] if isinstance(did, dict) else did
    row = dict(conn.execute("SELECT * FROM issue_decision WHERE id=?", (did,)).fetchone())
    conn.close()
    assert want in decisions._decision_row("tok", row)
    assert want in decision_panel._card_article("tok", 1, row, decision_panel.model(row, pre=True), cur=True, rest="")


def test_issue_and_merge_texts_carry_their_writer(far, monkeypatch):
    """이슈의 본문과 기록, 머지 요청의 초록, 다른 PC 의 HANDOFF.md 와 문서."""
    import chain_state
    import issues
    import merge_queue
    path = str(far.wt / "docs" / "far.md")
    want, here = f'href="{FAR}/blob/docs/far.md"', str(far.wt / "docs" / "here.md")
    conn = tracker.connect()
    iid = tracker.create(conn, title="제목", body=f"보라 `{path}` `{here}`", size="S")
    conn.execute("UPDATE issue SET src_kind='cli', src_session=? WHERE id=?", (W1, iid))
    conn.execute("INSERT INTO issue_log(issue_id,at,text,src_kind,src_session) VALUES(?,'2026-12-25T00:00:00',?,'cli',?)", (iid, f"[메모] {path}", W1))
    conn.commit()
    log = dict(conn.execute("SELECT * FROM issue_log WHERE issue_id=? AND src_session=?", (iid, W1)).fetchone())
    for html in (issues._log_body(log, "/x"), issues._log_row("t", iid, "/", "/x", log, 0), issues._log_item("t", iid, "/", "/x", log, 0)):
        assert want in html
    with textlinks.by_row(log):
        assert textlinks.path_href(here) is None
    assert 'href="/code/demo/here/' in issues._log_body({**log, "text": here, "src_session": HERE}, "/x")
    html = issues.render_issue_detail("t", iid)[1]
    body = html[html.index('class="id-clip"'):]
    assert want in body[:body.index('class="bodylbl"')] and "/code/demo/here/" not in html
    for pc in ("w1", ""):
        conn.execute("INSERT INTO merge_request(issue_id,repo,branch,base,green,state,detail,created,updated,pc) "
                     "VALUES(?,'demo',?,'main',?,'waiting','','2026-12-25T00:00:00','2026-12-25T00:00:00',?)", (iid, f"b{pc}", f"{path} {here}", pc))
        row = dict(conn.execute("SELECT * FROM merge_request ORDER BY id DESC LIMIT 1").fetchone())
        html = merge_queue._req_detail("t", row)
        assert (want in html, 'href="/code/demo/here/' in html) == (pc == "w1", pc == "")
    conn.close()
    monkeypatch.setattr(chain_state, "find_handoff", lambda iid: f"w1:{far.wt}/HANDOFF.md")
    monkeypatch.setattr(chain_state, "far_handoff", lambda iid, **k: (f"w1:{far.wt}/HANDOFF.md", f"`{path}`", ""))
    assert want in issues.render_handoff(iid)[1]


def test_a_document_of_the_other_pc_links_to_that_pc(far, monkeypatch):
    path = str(far.wt / "docs" / "far.md")
    ch = livediff.changes(None, "all")
    c = wtread.Change("?", "docs/new.md", src=wtread.Source(far.head))
    ch.rows.append(c)
    ch.by_path["docs/new.md"] = c
    monkeypatch.setattr(livediff, "changes", lambda w, view: ch)
    monkeypatch.setattr(wtread, "fetch", lambda *a, **k: None)
    monkeypatch.setattr(livediff, "_kind_of", lambda *a: ("md", f"`{path}`".encode(), "", False))
    monkeypatch.setattr(livediff, "_diff_card", lambda *a, **k: "")
    html = livediff.render_file(wtread.far_tree("w1:i1"), "all", "docs/new.md", {})
    assert f'href="{FAR}/blob/docs/far.md"' in html


# ── 글 하나의 메모와 상한(이슈 #20727) ──────────────────────────────────

def _gits(monkeypatch):
    import gitlog
    seen, real = [], gitlog._run
    monkeypatch.setattr(gitlog, "_run", lambda repo, *a, **k: seen.append(a) or real(repo, *a, **k))
    return seen


def test_one_text_with_two_writers_opens_each_ones_file(far):
    """결정 판은 여러 결정을 글 하나로 묶는다 — 앞사람의 답을 뒷사람의 같은 경로에 쓰지 않는다."""
    path = str(far.wt / "docs")
    with textlinks.one_text():
        assert [_href(bg, path) for bg in (HERE, W1, HERE)] == ["/code/demo/here/tree/docs", FAR + "/tree/docs", "/code/demo/here/tree/docs"]
        assert _href("cccccccc", path) is None


def test_far_text_asks_git_once_per_worktree(far, monkeypatch):
    """후보가 아무리 많아도 워크트리의 git 에는 base 판과 다른 것을 한 번 묻는다."""
    calls = _gits(monkeypatch)
    names = " ".join(f"docs/no{i}.md {far.wt}/docs/no{i}.md" for i in range(100))
    with _by(W1):
        out = textlinks.esc(f"{names} docs/far.md {far.wt}/docs/far.md {far.repo}/docs/a.md")
    assert out.count("<a ") == 3
    assert len([a for a in calls if a[0] == "diff-tree"]) == 2 and not [a for a in calls if a[0] == "ls-files"]
    assert len([a for a in calls if a[0] == "ls-tree"]) == 1            # base 판의 목록, 통합검색과 한 벌


def test_far_lookups_share_the_caps_of_the_text(far, monkeypatch):
    text = f"docs/no1.md docs/no2.md docs/far.md {far.wt}/docs/far.md docs/a.md"
    monkeypatch.setattr(textlinks, "DISK_MAX", 2)
    with _by(W1):
        out = textlinks.esc(text)
    assert out.count("<a ") == 1 and "/code/demo/main/blob/docs/a.md" in out


def test_far_lookups_never_decide_with_worktrees_left_unasked(far, monkeypatch):
    calls = _gits(monkeypatch)
    monkeypatch.setattr(textlinks, "ASK_MAX", 0)
    with _by(W1):
        assert "<a " not in textlinks.esc(f"docs/far.md {far.wt}/docs/far.md")
    assert not [a for a in calls if a[0] == "diff-tree"]
    monkeypatch.setattr(textlinks, "ASK_MAX", 1)
    with _by(W1):
        assert textlinks.esc("docs/far.md").count("<a ") == 1


def test_a_folder_emptied_there_has_no_link(far, monkeypatch):
    """`docs` 의 파일을 모두 지웠으면 폴더도 없다. 하나라도 남거나 새로 생겼으면 있다."""
    folder, seen = str(far.wt / "docs"), []
    for rows in ([("D", "docs/a.md"), ("D", "docs/far.md")], [("D", "docs/a.md")], [("D", "docs/a.md"), ("D", "docs/far.md"), ("?", "docs/x/y.md")]):
        far.fresh()
        ch = wtread.pack("wt", far.head, "기준", far.head, "far", [wtread.Change(*r) for r in rows], set(), 300)
        monkeypatch.setattr(livediff, "changes", lambda w, view, ch=ch: ch)
        seen.append(_settled(W1, folder))
    assert seen == [None, FAR + "/tree/docs", FAR + "/tree/docs"]


def test_a_commit_not_received_yet_has_no_link(far):
    far.trees[1]["head"] = "1" * 40
    far.join()
    assert _href(W1, far.wt / "docs" / "far.md") is None
    assert _href(W1, "docs/a.md") == "/code/demo/main/blob/docs/a.md"


# ── 다른 PC 가 없을 때 ──────────────────────────────────────────────────

def test_alone_nothing_is_added(lab, monkeypatch):
    """같은 글자의 HTML 이고 git 과 SQL 은 하나도 안 늘고, `mirror/` 를 한 번 볼 뿐이다."""
    import gitlog
    calls = {"git": 0, "db": 0, "mirror": 0}

    def counted(name, fn):
        def run(*a, **k):
            calls[name] += 1
            return fn(*a, **k)
        return run
    lab.session(HERE, "")
    import sessguard
    sessguard.has_far()                                   # 「세션 행에 다른 PC 가 있나」는 프로세스에 한 번이다
    monkeypatch.setattr(gitlog, "_run", counted("git", gitlog._run))
    monkeypatch.setattr(subprocess, "run", counted("git", subprocess.run))
    monkeypatch.setattr(tracker, "connect", counted("db", tracker.connect))
    monkeypatch.setattr(mirror, "pcs", counted("mirror", mirror.pcs))
    text = " · ".join(map(str, (lab.wt / "docs" / "here.md", lab.repo / "docs" / "a.md", "docs/here.md", "docs/a.md", "~/Documents/sub/note.txt",
                                ".worktrees/i1/docs/here.md", lab.wt / "docs" / "far.md")))

    def drawn(who):
        lab.fresh()
        gitlog._TREE_MEMO.clear()
        calls.update(git=0, db=0, mirror=0)
        if who is None:
            return textlinks.esc(text), dict(calls)
        with who:
            return textlinks.esc(text), dict(calls)
    plain, n = drawn(None)
    assert plain.count("<a ") == 6 and n["git"] and not n["db"] and not n["mirror"]
    for who in (_by(HERE), _by("cccccccc"), textlinks.by(None), textlinks.by_row({"src_kind": "cli", "src_session": ""}),
                textlinks.by_decision({"log_id": 3})):
        html, m = drawn(who)
        assert html == plain and (m["git"], m["db"]) == (n["git"], 0) and m["mirror"] == 1
    with _by(HERE):                                       # 경로 없는 글은 그것도 안 본다
        lab.fresh()
        calls.update(mirror=0)
        textlinks.esc("경로 없는 글")
    assert not calls["mirror"]


def test_alone_the_issue_and_merge_screens_are_the_same(lab, monkeypatch):
    """쓴 쪽을 대는 것과 안 대는 것이 같은 글자이고 git 과 SQL 의 수도 같다."""
    import chain_state
    import issues
    import merge_queue
    import sessguard
    import talkflow
    lab.session(HERE, "")
    texts = " ".join(str(lab.repo / x) for x in ("docs/a.md", ".worktrees/i1/docs/here.md"))
    conn = tracker.connect()
    iid = tracker.create(conn, title="제목", body=f"보라 {texts}", size="S")
    lid = tracker.add_log(conn, iid, f"[메모] {texts}")
    row = {"id": 1, "state": "waiting", "branch": "b", "base": "main", "repo": "demo", "issue_id": iid, "created": "2026-12-25T00:00:00",
           "green": texts, "detail": "", "pc": ""}
    monkeypatch.setattr(config, "MERGE_REPOS", {"demo": {"path": str(lab.repo), "base": "main", "label": "demo"}})
    sessguard.has_far()
    ran, sql = [], []
    real_run, real_connect = subprocess.run, tracker.connect

    def connect(*a, **k):
        c = real_connect(*a, **k)
        c.set_trace_callback(sql.append)
        return c
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (ran.append(a), real_run(*a, **k))[1])
    monkeypatch.setattr(tracker, "connect", connect)

    def draw():
        c = connect()
        try:
            log = dict(c.execute("SELECT * FROM issue_log WHERE issue_id=? ORDER BY id DESC", (iid,)).fetchone())
        finally:
            c.close()
        return [issues._log_body(log, "/x"), issues._log_row("t", iid, "/", "/x", log, 0), issues._log_item("t", iid, "/", "/x", log, 0),
                merge_queue._req_detail("t", row), issues.render_handoff(iid), talkflow._handoff_place(iid, {"tags": ""}, True)]

    def counted():
        lab.fresh()
        draw()                                            # 처음 한 번만 읽는 것들을 데운다
        ran.clear(), sql.clear()
        return draw(), len(ran), len(sql)
    got = counted()
    monkeypatch.setattr(textlinks._Writer, "__enter__", lambda self: None)
    monkeypatch.setattr(textlinks._Writer, "__exit__", lambda self, *exc: None)
    monkeypatch.setattr(chain_state, "far_handoff", lambda iid, *a, **k: ("", "", ""))
    assert got == counted() and lid
    assert '/code/demo/main/blob/docs/a.md"' in got[0][0] and "/code/demo/here/blob/docs/here.md" in got[0][3] and got[0][5] == "gone"
    conn.close()
