"""글 속 맨 URL·파일 경로를 새 창 링크로(이슈 #1638) — `ui.esc_links(path_href=)`·`ui.link_html`·`textlinks`.

정본은 `plans/2026-11-10-text-links-1638.md` 「시험」 절이다. 저장소·자리는 tmp git 저장소와 monkeypatch 로
세운다 — 실제 `~/git/EdgeSquare` 에 기대지 않는다."""
import os
import random
import re
import shutil
import time

import pytest

import config
import gitlog
import mdrender
import textlinks
import ui
from helpers import git


def _a(href, text):
    return f'<a href="{href}" target="_blank" rel="noopener">{text}</a>'


def _repo(root, files, base="develop"):
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", base)
    for rel, body in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "첫 커밋")
    return root


@pytest.fixture()
def world(tmp_path, monkeypatch):
    """저장소 둘(r1·r2) + 허용 자리 하나 + 가짜 HOME. 메모는 시험마다 비운다."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    r1 = _repo(tmp_path / "r1", {
        "webapp-manager/src/main/X.java": "class X {}\n",
        "docs/shared.md": "# 둘 다\n",
        "docs/only1.md": "# 하나\n",
        "bin/esq-test": "#!/bin/sh\n",
        "a.md": "top\n",
    })
    r2 = _repo(tmp_path / "r2", {
        "docs/shared.md": "# 둘 다\n",
        "tools/watchdog/mdrender.py": "x = 1\n",
    }, base="main")
    for key in list(config.MERGE_REPOS):
        monkeypatch.delitem(config.MERGE_REPOS, key)
    monkeypatch.setitem(config.MERGE_REPOS, "r1", {"label": "R1", "path": str(r1), "base": "develop"})
    monkeypatch.setitem(config.MERGE_REPOS, "r2", {"label": "R2", "path": str(r2), "base": "main"})
    docs = home / "Documents"
    (docs / "sub").mkdir(parents=True)
    (docs / "sub" / "note.txt").write_text("메모\n")
    (docs / ".env").write_text("SECRET=1\n")
    monkeypatch.setattr(config, "SEARCH_PLACES", {"documents": "~/Documents"})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", ())
    monkeypatch.setattr(config, "BASE_PATH", "")
    textlinks.clear()
    yield {"r1": r1, "r2": r2, "home": home, "docs": docs, "tmp": tmp_path}
    textlinks.clear()


# --- ui.esc_links: path_href 없으면 출력 불변 ---------------------------------------

@pytest.mark.parametrize("raw", [
    "리포트 https://x.example/r/1 를 보라",
    "경로 webapp-manager/src/main/X.java 와 ~/Documents/a.txt",
    "<b>x</b> & \"q\" 'y' /srv/u/a/b.py:12",
    "",
    None,
])
def test_esc_links_without_path_href_is_unchanged(raw):
    """`path_href` 를 안 주면 #1498 계약 그대로 — 경로는 글자다(기존 테스트가 그 계약이다)."""
    t = "" if raw is None else raw
    want, at = [], 0
    for m in ui._URL_RE.finditer(t):
        want.append(ui.esc(t[at:m.start()]))
        u = ui.esc(m.group(0))
        want.append(_a(u, u))
        at = m.end()
    want.append(ui.esc(t[at:]))
    assert ui.esc_links(raw) == "".join(want)
    assert ui.esc_links(raw, None) == ui.esc_links(raw)


# --- ui.esc_links: 경로 후보 꼴 -------------------------------------------------------

def _rec():
    seen = []

    def ph(path, line=None):
        seen.append((path, line))
        return f"/x/{path}" + (f"#L{line}" if line else "")
    return seen, ph


@pytest.mark.parametrize("raw,want", [
    ("보라 webapp-manager/src/X.java 끝", [("webapp-manager/src/X.java", None)]),
    ("절대 /srv/u/a/b.py:12 끝", [("/srv/u/a/b.py", 12)]),
    ("범위 docs/a.md:3-9 끝", [("docs/a.md", 3)]),
    ("물결 ~/Documents/x.txt.", [("~/Documents/x.txt", None)]),
    ("폴더 docs/superpowers/evidence/2026-11-10-x/ 끝", [("docs/superpowers/evidence/2026-11-10-x/", None)]),
    ("괄호 (docs/a.md) 낫표 「bin/esq-test」 『x/y.md』 [z/w.md]",
     [("docs/a.md", None), ("bin/esq-test", None), ("x/y.md", None), ("z/w.md", None)]),
    ("구두점 docs/a.md, bin/x; c/d.md: 끝", [("docs/a.md", None), ("bin/x", None), ("c/d.md", None)]),
    ("백틱 `docs/a.md` 안", [("docs/a.md", None)]),
    ("맨 이름 mdrender.py:19 와 `A.java:92-106`", [("mdrender.py", 19), ("A.java", 92)]),   # 이슈 #1643
])
def test_path_candidates(raw, want):
    seen, ph = _rec()
    ui.esc_links(raw, ph)
    assert seen == want


@pytest.mark.parametrize("raw", [
    "메일 someone@example.com 만",
    "파일 이름만 issues.py 와 mdrender.py",      # 줄 번호 없는 맨 이름(#1643 은 `이름:줄` 만 후보로 넓혔다)
    "주소 안 https://x.example/a/b.md 는 URL 이다",
    "포트 뒤 192.0.2.1:8097/issues/12 는 경로가 아니다",
    "앞이 글자면 foo/srv/x 의 /srv 은 절대가 아니다",
])
def test_not_path_candidates(raw):
    seen, ph = _rec()
    ui.esc_links(raw, ph)
    assert all(p != "/srv/x" for p, _l in seen)
    if "foo/srv" not in raw:
        assert seen == []


def test_link_text_is_original_and_escaped():
    out = ui.esc_links("보라 docs/a+b.md:12 끝", lambda p, line=None: "/code/r/x/blob/a?q=1&t=2#L12")
    assert out == "보라 " + _a("/code/r/x/blob/a?q=1&amp;t=2#L12", "docs/a+b.md:12") + " 끝"


def test_none_from_path_href_leaves_text():
    assert ui.esc_links("보라 a/b <x>", lambda p, line=None: None) == "보라 a/b &lt;x&gt;"


def test_hangul_particle_glued_to_path_is_retried():
    """`docs/a.md를` — 조사를 뗀 경로로 한 번 더 묻고, 조사는 글자로 남긴다."""
    seen = []

    def ph(path, line=None):
        seen.append(path)
        return "/x" if path == "docs/a.md" else None
    out = ui.esc_links("보라 docs/a.md를 끝", ph)
    assert seen == ["docs/a.md를", "docs/a.md"]
    assert out == "보라 " + _a("/x", "docs/a.md") + "를 끝"


def test_url_hash_is_not_path_and_url_still_links():
    seen, ph = _rec()
    out = ui.esc_links("리포트 https://192.0.2.1:8097/issues/1624/report/1499 · 나머지", ph)
    assert seen == []
    u = "https://192.0.2.1:8097/issues/1624/report/1499"
    assert out == "리포트 " + _a(u, u) + " · 나머지"


def test_url_with_ampersand_escapes():
    u = "https://x.example/q?a=1&b=2"
    out = ui.esc_links(f"보라 {u}", lambda p, line=None: "/x")
    assert out == "보라 " + _a("https://x.example/q?a=1&amp;b=2", "https://x.example/q?a=1&amp;b=2")


# --- ui.link_html -----------------------------------------------------------------

def test_link_html_skips_existing_anchor_and_attrs():
    ph = lambda p, line=None: "/x/" + p  # noqa: E731
    src = ('<a href="https://y.example/docs/a.md">docs/a.md https://y.example</a> '
           '<span title="docs/b.md">docs/c.md</span>')
    out = ui.link_html(src, ph)
    assert out.startswith('<a href="https://y.example/docs/a.md">docs/a.md https://y.example</a> ')
    assert '<span title="docs/b.md">' + _a("/x/docs/c.md", "docs/c.md") + "</span>" in out


def test_link_html_links_inside_code():
    out = ui.link_html("<code>docs/a.md</code>", lambda p, line=None: "/x")
    assert out == "<code>" + _a("/x", "docs/a.md") + "</code>"


def test_link_html_round_trips_escaped_text():
    src = ui.esc("<b>&amp;</b> \"q\" 'y' 글")
    assert ui.link_html(src, lambda p, line=None: None) == src
    assert ui.link_html(src) == src


def test_link_html_links_bare_url():
    u = "https://x.example/a?b=1&c=2"
    out = ui.link_html(ui.esc(f"보라 {u} 끝"))
    assert out == "보라 " + _a(ui.esc(u), ui.esc(u)) + " 끝"


# --- textlinks.path_href ----------------------------------------------------------

def test_relative_path_in_one_repo(world):
    assert textlinks.path_href("webapp-manager/src/main/X.java") == \
        "/code/r1/develop/blob/webapp-manager/src/main/X.java"
    assert textlinks.path_href("tools/watchdog/mdrender.py", 19) == \
        "/code/r2/main/blob/tools/watchdog/mdrender.py#L19"


def test_relative_path_in_two_repos_is_none(world):
    assert textlinks.path_href("docs/shared.md") is None


def test_relative_path_missing_is_none(world):
    assert textlinks.path_href("docs/nope.md") is None
    assert textlinks.path_href("a/b") is None
    assert textlinks.path_href("../docs/only1.md") is None
    assert textlinks.path_href("././docs/only1.md") is None      # 떼는 것은 맨 앞 `./` 하나뿐
    assert textlinks.path_href("./") is None


def test_relative_folder_is_tree_and_drops_line(world):
    assert textlinks.path_href("webapp-manager/src/") == "/code/r1/develop/tree/webapp-manager/src"
    assert textlinks.path_href("webapp-manager/src", 3) == "/code/r1/develop/tree/webapp-manager/src"


def test_absolute_path_in_repo(world):
    p = str(world["r1"] / "docs" / "only1.md")
    assert textlinks.path_href(p, 12) == "/code/r1/develop/blob/docs/only1.md#L12"
    assert textlinks.path_href(str(world["r1"] / "docs")) == "/code/r1/develop/tree/docs"


def test_absolute_untracked_file_in_repo_is_none(world):
    (world["r1"] / "loose.txt").write_text("x\n")
    assert textlinks.path_href(str(world["r1"] / "loose.txt")) is None


def test_tilde_and_place(world):
    assert textlinks.path_href("~/Documents/sub/note.txt") == "/f/documents/sub/note.txt"
    assert textlinks.path_href(str(world["docs"] / "sub" / "note.txt"), 2) == "/f/documents/sub/note.txt#L2"
    assert textlinks.path_href("~/Documents/nonexistent.txt") is None
    assert textlinks.path_href("~/Documents/sub") is None          # 자리는 정규 파일만


def test_secret_in_place_is_none(world):
    assert textlinks.path_href("~/Documents/.env") is None


def test_db_and_people_in_place_are_not_links(world):
    """관제소 DB·WAL·백업·사람 설정(#1642) — 파일이 있어도 기록 줄의 경로가 내려받기 링크가 되지 않는다."""
    for name in ("tracker.db", "tracker.db-wal", "tracker.db.bak-i146", "tracker.db.before-restore", "people.json"):
        (world["docs"] / name).write_text("x\n")
        assert textlinks.path_href("~/Documents/" + name) is None, name
    (world["docs"] / "db-notes.md").write_text("x\n")                 # 반대 상태 — 낱말만 닮은 보통 파일
    assert textlinks.path_href("~/Documents/db-notes.md") == "/f/documents/db-notes.md"


def test_outside_everything_is_none(world):
    (world["tmp"] / "else").mkdir()
    (world["tmp"] / "else" / "x.txt").write_text("x")
    assert textlinks.path_href(str(world["tmp"] / "else" / "x.txt")) is None


def test_base_prefix(world, monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    assert textlinks.path_href("docs/only1.md") == "/wd/code/r1/develop/blob/docs/only1.md"
    assert textlinks.path_href("~/Documents/sub/note.txt") == "/wd/f/documents/sub/note.txt"


def test_git_failure_is_none(world, monkeypatch):
    def boom(*a, **k):
        raise gitlog.GitError("x")
    monkeypatch.setattr(gitlog, "_run", boom)
    textlinks.clear()
    assert textlinks.path_href("docs/only1.md") is None


def test_tree_listing_failure_is_not_held(world, monkeypatch):
    """`ls-tree` 가 한 번 실패해도 그 판(sha)을 쥐지 않는다 — 다음 렌더가 다시 물어 링크가 돌아온다(#1638 리뷰)."""
    real = gitlog.tree_files
    monkeypatch.setattr(gitlog, "tree_files", lambda *a, **k: None)
    textlinks.clear()
    assert textlinks.path_href("docs/only1.md") is None
    monkeypatch.setattr(gitlog, "tree_files", real)
    assert textlinks.path_href("docs/only1.md") is not None


def test_memo_sweeps_expired_keys(monkeypatch):
    """시한이 지난 열쇠는 다른 열쇠를 쓸 때 걷힌다 — 사라진 워크트리의 파일 목록이 콘솔에 쌓이지 않는다(#1638 리뷰)."""
    now = [1000.0]
    monkeypatch.setattr(textlinks.time, "monotonic", lambda: now[0])
    textlinks.clear()
    textlinks._memo(("wtfiles", "/gone"), lambda: "big")
    now[0] += textlinks.TTL_SEC + 1
    textlinks._memo(("sha", "/r", "main"), lambda: "abc")
    assert ("wtfiles", "/gone") not in textlinks._MEMO
    assert ("sha", "/r", "main") in textlinks._MEMO
    textlinks.clear()


def test_hangul_right_after_slash_is_not_parent_link():
    """`webapp-manager/설명을` — 조사를 떼면 부모 폴더만 남는다. 뒤 이름까지 가는 링크로 읽히므로 걸지 않는다."""
    seen = []

    def ph(path, line=None):
        seen.append(path)
        return "/x" if path == "webapp-manager/" else None
    assert ui.esc_links("보라 webapp-manager/설명을 끝", ph) == ui.esc("보라 webapp-manager/설명을 끝")
    assert "webapp-manager/" not in seen


def test_base_listing_is_memoized(world, monkeypatch):
    """한 화면이 경로 수십 개를 그려도 git 은 처음 한 번 — `rev-parse` 도 시한 메모로."""
    calls = []
    real = gitlog._run

    def counted(repo, *args, **kw):
        calls.append(args[0])
        return real(repo, *args, **kw)
    monkeypatch.setattr(gitlog, "_run", counted)
    textlinks.clear()
    for _ in range(5):
        assert textlinks.path_href("docs/only1.md")
        assert textlinks.path_href("bin/esq-test")
    first = list(calls)
    assert first and len(first) <= 4, first          # 저장소 둘 × (rev-parse + ls-tree)
    textlinks.path_href("webapp-manager/src/main/X.java")
    assert calls == first


def test_search_shares_the_listing(world, monkeypatch):
    """ls-tree 목록은 search 와 한 함수다 — 두 벌이 아니다."""
    import search
    sha = gitlog.resolve(str(world["r1"]), "develop")
    assert search._develop_files(str(world["r1"]), sha) is gitlog.tree_files(str(world["r1"]), sha)


# --- 워크트리 ----------------------------------------------------------------------

@pytest.fixture()
def wt(world, monkeypatch):
    r1 = world["r1"]
    w = r1 / ".worktrees" / "feat-x"
    git(r1, "worktree", "add", "-q", "-b", "feat-x", str(w), "develop")
    (w / "new").mkdir()
    (w / "new" / "made.py").write_text("y = 2\n")                 # 미커밋 새 파일
    (w / ".gitignore").write_text("ignored.log\n")
    (w / "ignored.log").write_text("x\n")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(r1),))
    import codeview
    codeview._BRANCH_MAP_CACHE.clear()
    textlinks.clear()
    yield w
    codeview._BRANCH_MAP_CACHE.clear()


def test_live_worktree_path_goes_to_branch(wt):
    assert textlinks.path_href(str(wt / "docs" / "only1.md"), 4) == "/code/r1/feat-x/blob/docs/only1.md#L4"
    assert textlinks.path_href(str(wt / "new" / "made.py")) == "/code/r1/feat-x/blob/new/made.py"
    assert textlinks.path_href(str(wt / "new")) == "/code/r1/feat-x/tree/new"


def test_worktree_ignored_or_missing_is_none(wt):
    assert textlinks.path_href(str(wt / "ignored.log")) is None
    assert textlinks.path_href(str(wt / "docs" / "nope.md")) is None


def test_relative_path_only_in_worktree_goes_to_branch(wt):
    # 이슈 #1664 — 결정·기록에 적힌 상대 경로가 아직 머지 안 된 워크트리에만 있을 때
    assert textlinks.path_href("new/made.py", 1) == "/code/r1/feat-x/blob/new/made.py#L1"
    assert textlinks.path_href("new") == "/code/r1/feat-x/tree/new"
    assert textlinks.path_href("new/") == "/code/r1/feat-x/tree/new"


def test_root_relative_path_into_worktree_goes_to_branch(wt):
    # 이슈 #1729 — 기록에 저장소 뿌리 기준으로 적힌 `.worktrees/<이름>/…` 은 그 워크트리 브랜치로 간다
    assert textlinks.path_href(".worktrees/feat-x/new/made.py", 2) == "/code/r1/feat-x/blob/new/made.py#L2"
    assert textlinks.path_href(".worktrees/feat-x/docs/only1.md") == "/code/r1/feat-x/blob/docs/only1.md"
    assert textlinks.path_href(".worktrees/feat-x/new/") == "/code/r1/feat-x/tree/new"


def test_root_relative_worktree_path_ignored_or_missing_is_none(wt):
    assert textlinks.path_href(".worktrees/feat-x/ignored.log") is None
    assert textlinks.path_href(".worktrees/feat-x/new/nope.py") is None
    assert textlinks.path_href(".worktrees/feat-zz/new/made.py") is None


def test_relative_path_in_base_beats_worktree(wt):
    # base 판에 있는 경로는 종전대로 base 로 간다 — 워크트리 갈래는 base 가 못 찾을 때만 본다
    assert textlinks.path_href("docs/only1.md") == "/code/r1/develop/blob/docs/only1.md"


def test_relative_path_ignored_in_worktree_is_none(wt):
    assert textlinks.path_href("ignored.log") is None
    assert textlinks.path_href("new/nope.py") is None


def test_relative_path_in_two_worktrees_is_none(wt, world):
    r1 = world["r1"]
    w2 = r1 / ".worktrees" / "feat-y"
    git(r1, "worktree", "add", "-q", "-b", "feat-y", str(w2), "develop")
    (w2 / "new").mkdir()
    (w2 / "new" / "made.py").write_text("y = 3\n")
    import codeview
    codeview._BRANCH_MAP_CACHE.clear()
    textlinks.clear()
    assert textlinks.path_href("new/made.py") is None


def test_dead_worktree_falls_through_to_none(wt):
    p = str(wt / "docs" / "only1.md")
    shutil.rmtree(wt)
    import codeview
    codeview._BRANCH_MAP_CACHE.clear()
    textlinks.clear()
    assert not os.path.exists(p)
    assert textlinks.path_href(p) is None


# --- textlinks.esc / html 와 md_html -----------------------------------------------

def test_textlinks_esc_end_to_end(world):
    out = textlinks.esc("보라 docs/only1.md:3 · docs/shared.md · ~/Documents/sub/note.txt")
    assert _a("/code/r1/develop/blob/docs/only1.md#L3", "docs/only1.md:3") in out
    assert "docs/shared.md" in out and "/blob/docs/shared.md" not in out
    assert _a("/f/documents/sub/note.txt", "~/Documents/sub/note.txt") in out


def test_md_html_links_paths_and_code(world):
    out = mdrender.md_html("본문 `docs/only1.md` 와 [글](https://x.example/docs/only1.md)\n\n- bin/esq-test")
    assert "<code>" + _a("/code/r1/develop/blob/docs/only1.md", "docs/only1.md") + "</code>" in out
    assert '<a href="https://x.example/docs/only1.md" target="_blank" rel="noopener">글</a>' in out
    assert "<li>" + _a("/code/r1/develop/blob/bin/esq-test", "bin/esq-test") + "</li>" in out


def test_md_html_links_bare_url(world):
    out = mdrender.md_html("리포트 https://x.example/r/1 끝")
    assert _a("https://x.example/r/1", "https://x.example/r/1") in out


def test_md_html_email_unchanged(world):
    """메일 렌더는 손대지 않는다 — 상대 주소는 메일에서 무의미하다."""
    text = ("| a | b |\n|---|---|\n| docs/only1.md | https://x.example/a |\n\n"
            "본문 `docs/only1.md` https://x.example/b ~/Documents/sub/note.txt")
    out = mdrender.md_html(text, email=True)
    assert "<a " not in out
    assert "docs/only1.md" in out


def test_md_html_fence_is_not_linked(world):
    out = mdrender.md_html("```\ndocs/only1.md https://x.example/a\n```")
    assert "<a " not in out


# --- 이슈 #1641 — 주소 뒤 한글에서 끊기 · 맨 앞 `./` ------------------------------------

@pytest.mark.parametrize("raw,url,rest", [
    ("채팅 http://192.0.2.43:28083/nsightui-manager에서 본다",
     "http://192.0.2.43:28083/nsightui-manager", "에서 본다"),
    ("https://x.example/a/b를", "https://x.example/a/b", "를"),
    ("https://x.example/aㄱ 끝", "https://x.example/a", "ㄱ 끝"),
    ("https://x.example/q?k=v은요", "https://x.example/q?k=v", "은요"),
])
def test_url_stops_at_hangul(raw, url, rest):
    """주소 뒤에 붙은 한글 조사는 주소가 아니다 — 한글(가-힣·ㄱ-ㆎ)에서 끊는다. 경로 판정이 있어도 같다."""
    for ph in (None, lambda p, line=None: None):
        out = ui.esc_links(raw, ph)
        assert _a(ui.esc(url), ui.esc(url)) in out, out
        assert out.endswith(ui.esc(rest)), out


def test_url_percent_encoded_hangul_stays():
    u = "https://x.example/%ED%95%9C/a"
    assert ui.esc_links(f"보라 {u}") == "보라 " + _a(u, u)


def test_dot_slash_relative_resolves(world):
    """맨 앞 `./` 하나만 떼고 푼다 — 머지 큐 초록 줄의 `./bin/esq-test`."""
    assert textlinks.path_href("./bin/esq-test") == "/code/r1/develop/blob/bin/esq-test"
    assert textlinks.path_href("./docs/only1.md", 3) == "/code/r1/develop/blob/docs/only1.md#L3"
    assert textlinks.path_href("./webapp-manager/src/") == "/code/r1/develop/tree/webapp-manager/src"
    assert textlinks.path_href("./docs/shared.md") is None       # 두 저장소 — 종전 규칙 그대로
    assert textlinks.path_href("./../docs/only1.md") is None
    assert textlinks.path_href("./~/Documents/sub/note.txt") is None   # 떼고 남은 것은 상대 경로로만
    assert textlinks.path_href("./" + str(world["r1"] / "docs" / "only1.md")) is None   # `.//…`


def test_dot_slash_link_text_is_original(world):
    out = textlinks.esc("초록 ./bin/esq-test rc=0 · ./docs/only1.md:3")
    assert _a("/code/r1/develop/blob/bin/esq-test", "./bin/esq-test") in out
    assert _a("/code/r1/develop/blob/docs/only1.md#L3", "./docs/only1.md:3") in out


# --- 맨 파일 이름 + 줄 번호(이슈 #1643) ------------------------------------------------

def test_bare_name_with_line_links_unique_file(world):
    """「/」 없는 `X.java:3-9` — 등록 저장소 전체에서 그 이름이 하나뿐이면 그 blob 의 첫 줄로 간다."""
    href = textlinks.path_href("X.java", 3)
    assert href == textlinks._code_url("r1", "develop", "blob", "webapp-manager/src/main/X.java") + "#L3"
    out = ui.esc_links("근거 X.java:3-9 를 보라", textlinks.path_href)
    assert out == "근거 " + _a(ui.esc(href), "X.java:3-9") + " 를 보라"


def test_bare_name_needs_line_and_uniqueness(world):
    """줄 번호가 없거나(맨 이름은 글에 흔하다) 같은 이름이 둘 이상이면(어느 것인지 모른다) 글자로 둔다."""
    assert textlinks.path_href("X.java", None) is None
    assert ui.esc_links("X.java 를 보라", textlinks.path_href) == "X.java 를 보라"
    assert textlinks.path_href("shared.md", 1) is None          # r1·r2 둘 다
    assert textlinks.path_href("nope.java", 1) is None
    assert ui.esc_links("nope.java:4", textlinks.path_href) == "nope.java:4"


@pytest.mark.parametrize("raw", [
    "시각 12:30 과 v1.2:3",           # 확장자 꼴이 아니다(`v1.2` 의 끝이 숫자)
    "host.example:8097",              # 줄 번호 뒤 lookahead 는 통과하지만 실재 판정이 거른다
    "X.java:3:4",                     # 줄:열 꼴은 후보가 아니다
    "a/X.java:3",                     # 「/」 경로 갈래 몫 — 맨 이름으로 다시 풀지 않는다(없는 경로)
])
def test_bare_name_non_candidates(world, raw):
    assert ui.esc_links(raw, textlinks.path_href) == ui.esc(raw)


def test_bare_name_in_md_code_span(world):
    """md 표 칸의 `` `X.java:3-9` `` — 코드 모양은 그대로, 안쪽에 앵커(관제소 화면 마크 #1643 자리)."""
    out = mdrender.md_html("| 근거 |\n|---|\n| `X.java:3-9` |\n")
    href = ui.esc(textlinks.path_href("X.java", 3))
    assert "<code>" + _a(href, "X.java:3-9") + "</code>" in out


# --- 중간부터 쓴 경로 · 쉼표 든 경로(이슈 #1723) ----------------------------------------

@pytest.fixture()
def deep(tmp_path, monkeypatch):
    """문서가 `appplatform/…`·`config/Demo/…` 처럼 공통 머리를 줄여 적는 저장소 하나 + 같은 이름 둘."""
    for key in list(config.MERGE_REPOS):
        monkeypatch.delitem(config.MERGE_REPOS, key)
    r = _repo(tmp_path / "r", {
        "wm/src/main/java/com/x/appplatform/config/Wem.java": "class Wem {}\n",
        "wm/src/main/resources/config/Demo/application-local.yml": "a: 1\n",
        "wm/src/main/resources/db/ddl/oracle,tibero/DDL_manager.sql": "x\n",
        "wm/src/main/resources/db/ddl/maria,mysql/DDL_manager.sql": "x\n",
        "wm/src/main/java/com/x/webtop/A.java": "class A {}\n",
        "wm/src/test/java/com/x/webtop/ATest.java": "class ATest {}\n",
        "wm/src/main/resources/menu/m.json": "{}\n",
        "other/menu/m.json": "{}\n",
    })
    monkeypatch.setitem(config.MERGE_REPOS, "r", {"label": "R", "path": str(r), "base": "develop"})
    monkeypatch.setattr(config, "SEARCH_PLACES", {})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", ())
    monkeypatch.setattr(config, "BASE_PATH", "")
    textlinks.clear()
    yield r
    textlinks.clear()


def test_suffix_path_links_unique_file(deep):
    """루트부터 안 적은 경로도 그 꼴로 끝나는 파일이 하나뿐이면 링크 — 맨 이름(#1643)보다 정보가 많은데 못 걸던 구멍."""
    assert textlinks.path_href("appplatform/config/Wem.java", 45) == \
        "/code/r/develop/blob/wm/src/main/java/com/x/appplatform/config/Wem.java#L45"
    assert textlinks.path_href("config/Demo/application-local.yml") == \
        "/code/r/develop/blob/wm/src/main/resources/config/Demo/application-local.yml"


def test_suffix_path_links_unique_folder(deep):
    assert textlinks.path_href("config/Demo") == "/code/r/develop/tree/wm/src/main/resources/config/Demo"
    assert textlinks.path_href("config/Demo/", 3) == "/code/r/develop/tree/wm/src/main/resources/config/Demo"
    assert textlinks.path_href("main/java/com/x/webtop/") == "/code/r/develop/tree/wm/src/main/java/com/x/webtop"


def test_suffix_path_ambiguous_or_partial_name_is_none(deep):
    assert textlinks.path_href("menu/m.json", 1) is None            # wm/…/menu/m.json 과 other/menu/m.json
    assert textlinks.path_href("com/x/webtop/") is None             # main 쪽과 test 쪽
    assert textlinks.path_href("Demo/application-local") is None    # 조각 경계가 아니면 접미사가 아니다
    assert textlinks.path_href("fig/Demo/application-local.yml") is None
    assert textlinks.path_href("x/Wem.java", 1) is None


def test_suffix_needs_two_segments(deep):
    """한 조각 폴더(`webtop/`)는 맨 이름과 같다 — 접미사로 찾지 않는다."""
    assert textlinks.path_href("Demo/") is None
    assert textlinks.path_href("appplatform") is None


def test_exact_root_path_beats_suffix(world):
    """루트 기준으로 맞는 경로는 종전대로 그 경로 — 정확 일치가 둘이면(두 저장소) 접미사로 넘어가지 않는다."""
    assert textlinks.path_href("docs/only1.md") == "/code/r1/develop/blob/docs/only1.md"
    assert textlinks.path_href("docs/shared.md") is None
    assert textlinks.path_href("src/main/X.java") == "/code/r1/develop/blob/webapp-manager/src/main/X.java"


def test_exact_worktree_path_beats_suffix(wt, world):
    """#1664 워크트리 정확 일치가 base 판 접미사 일치보다 먼저다."""
    (world["r1"] / "z" / "new").mkdir(parents=True)
    (world["r1"] / "z" / "new" / "made.py").write_text("z\n")
    git(world["r1"], "add", "-A")
    git(world["r1"], "commit", "-q", "-m", "z")
    textlinks.clear()
    assert textlinks.path_href("new/made.py") == "/code/r1/feat-x/blob/new/made.py"


@pytest.mark.parametrize("raw,want", [
    ("벤더 db/ddl/oracle,tibero/DDL_manager.sql 끝", [("db/ddl/oracle,tibero/DDL_manager.sql", None)]),
    ("첫 조각 oracle,tibero/DDL_manager.sql:3 끝", [("oracle,tibero/DDL_manager.sql", 3)]),
    ("폴더 `db/ddl/maria,mysql/`", [("db/ddl/maria,mysql/", None)]),
    ("빈칸 뒤는 끊는다 docs/a.md, bin/x", [("docs/a.md", None), ("bin/x", None)]),
    ("끝 쉼표 docs/a.md,", [("docs/a.md", None)]),
])
def test_comma_inside_path_is_one_candidate(raw, want):
    seen, ph = _rec()
    ui.esc_links(raw, ph)
    assert seen == want


def test_comma_path_resolves_end_to_end(deep):
    out = mdrender.md_html("벤더 `db/ddl/oracle,tibero/DDL_manager.sql` 와 `ddl/maria,mysql/`")
    assert _a("/code/r/develop/blob/wm/src/main/resources/db/ddl/oracle%2Ctibero/DDL_manager.sql",
              "db/ddl/oracle,tibero/DDL_manager.sql") in out
    assert _a("/code/r/develop/tree/wm/src/main/resources/db/ddl/maria%2Cmysql",
              "ddl/maria,mysql/") in out


def test_comma_joined_paths_fall_back_to_pieces():
    """빈칸 없이 쉼표로 이은 두 경로·쉼표 뒤 한글 — 통째로 못 풀면 조각마다 종전대로 링크한다."""
    ok = {"docs/a.md", "bin/x", "db/ddl/oracle,tibero/X.sql"}
    ph = lambda p, line=None: ("/x/" + p) if p in ok else None  # noqa: E731
    assert ui.esc_links("둘 docs/a.md,bin/x 끝", ph) == \
        "둘 " + _a("/x/docs/a.md", "docs/a.md") + "," + _a("/x/bin/x", "bin/x") + " 끝"
    assert ui.esc_links("뒤 docs/a.md,그리고", ph) == "뒤 " + _a("/x/docs/a.md", "docs/a.md") + ",그리고"
    assert ui.esc_links("조사 db/ddl/oracle,tibero/X.sql를 끝", ph) == \
        "조사 " + _a("/x/db/ddl/oracle,tibero/X.sql", "db/ddl/oracle,tibero/X.sql") + "를 끝"
    assert ui.esc_links("없음 q/w,e/r 끝", ph) == "없음 q/w,e/r 끝"


def test_worktree_rows_resolve_each_place_once(monkeypatch):
    """워크트리마다 브랜치 표를 처음부터 훑지 않는다(이슈 #20668) — 자리를 푸는 수가 워크트리 수에 비례하고 제곱으로 늘지 않는다."""
    import codeview
    import livediff
    names = [f"feat-{i}" for i in range(40)]
    wts = {n: livediff.WT(n, f"/x/r1/.worktrees/{n}", "/x/r1", "main") for n in names}
    asked = []
    monkeypatch.setattr(livediff, "worktrees", lambda: wts)
    monkeypatch.setattr(codeview, "_branch_map", lambda p: asked.append(p) or {
        **{n: [w.path] for n, w in wts.items()}, "main": ["/x/r1"], "둘": ["/x/a", "/x/b"]})
    real, seen = os.path.realpath, []
    monkeypatch.setattr(os.path, "realpath", lambda p, **k: seen.append(p) or real(p, **k))
    rows = textlinks._load_worktrees((("r1", "/x/r1", "main"),))
    assert sorted(r[3] for r in rows) == sorted(names) and {r[2] for r in rows} == {"r1"}
    assert asked == ["/x/r1"], "브랜치 표는 저장소마다 한 번"
    assert len(seen) == len(set(seen)) <= len(names) + 5, f"자리 {len(set(seen))}곳을 {len(seen)}번 풀었다"


# --- 글 하나의 시간과 상한(이슈 #20727) ------------------------------------------------
# 글은 이슈 로그와 API 세션의 상자로도 들어온다. 그리는 시간이 길이의 제곱으로 늘면 글 하나가 콘솔을 멈춘다.

_PATH_BOMBS = {"commas": "a,", "words": "a.b-c,", "after_slash": "a/,.,.", "names": "x.py,", "hangul": "가,1", "slashes": "a/", "pieces": "a/b,"}


@pytest.mark.parametrize("bomb", _PATH_BOMBS.values(), ids=_PATH_BOMBS)
def test_path_scan_is_linear(bomb):
    """제곱이던 때 `a,` 는 16KB 에 2초, 이 길이면 8분이다. 지금은 0.3초 안쪽이라 바쁜 기계에서도 상한이 넉넉하다."""
    text = (bomb * (256 * 1024 // len(bomb) + 1))[:256 * 1024] + " /x:1"
    t0 = time.process_time()
    assert ui.esc_links(text, lambda p, line=None: None) == ui.esc(text)
    assert time.process_time() - t0 < 8


def test_skip_branch_changes_no_candidate():
    """지나가는 갈래(`skip`)를 뺀 정규식과 후보가 같다 — 쉼표·점·쌍점이 뒤섞인 글 4만 개로 견준다."""
    head, tail = ui._PATH_RE.pattern.split("|(?P<skip>")
    assert tail.count(")") - tail.count("(") == 2             # 갈래와 바깥 묶음을 닫는 괄호
    plain = re.compile(head + ")")
    rnd = random.Random(20727)
    bits = ["a", "b.py", ",", ",", "/", ":", ":1", "~", ".", "-", " ", "가", "~/", "x.java:3", "#", "\n"]
    hits = after_skip = 0
    for _ in range(40_000):
        s = "".join(rnd.choice(bits) for _ in range(rnd.randint(1, 14)))
        ms = list(ui._PATH_RE.finditer(s))
        got = [(m.span(), m["p"], m["l"], m["b"], m["bl"]) for m in ms if not m["skip"]]
        assert got == [(m.span(), m["p"], m["l"], m["b"], m["bl"]) for m in plain.finditer(s)], repr(s)
        hits += bool(got)
        after_skip += any(a["skip"] and not b["skip"] for a, b in zip(ms, ms[1:]))
    assert hits > 5000 and after_skip > 500


def _count(monkeypatch, mod, name):
    seen, real = [], getattr(mod, name)
    monkeypatch.setattr(mod, name, lambda *a, **k: seen.append(a) or real(*a, **k))
    return seen


def test_one_text_asks_each_candidate_once(world, monkeypatch):
    """같은 후보와 저장소 표는 글 하나에 한 번만 읽는다. 다음 글은 새로 읽는다."""
    asked, repos = _count(monkeypatch, textlinks, "_resolve"), _count(monkeypatch, config, "code_repo")
    out = mdrender.md_html("docs/only1.md 와 q/w\n\n- docs/only1.md:3\n- q/w\n\n|a|\n|-|\n|q/w|")
    assert out.count("<a ") == 2 and "#L3" in out
    assert [a[0] for a in asked] == ["docs/only1.md", "q/w", "docs/only1.md"]      # 줄 번호가 붙은 것은 따로 푼다
    assert len(repos) == 2                                                       # 저장소 둘
    textlinks.esc("q/w")
    assert len(asked) == 4 and len(repos) == 4


def test_disk_lookups_stop_at_the_cap_and_base_links_stay(wt, monkeypatch):
    """디스크를 봐야 하는 후보는 상한까지만 푼다. 그 뒤에도 base 판에 있는 경로는 링크가 선다."""
    monkeypatch.setattr(textlinks, "DISK_MAX", 3)
    looked = _count(monkeypatch, textlinks, "_relative_wt")
    text = " ".join(f"docs/no{i}.md" for i in range(20)) + " new/made.py docs/only1.md " + str(wt / "new" / "made.py")
    out = textlinks.esc(text + " docs/no19.md")
    assert len(looked) == 3
    assert out.count("<a ") == 1 and "/blob/docs/only1.md" in out
    assert "feat-x/blob/new/made.py" in textlinks.esc("new/made.py")             # 몫은 글마다 새로 센다
    out = mdrender.md_html("docs/no1.md\n\ndocs/no2.md\n\ndocs/no3.md\n\nnew/made.py")      # md 는 문단이 나뉘어도 글 하나다
    assert "<a " not in out


def test_too_many_asks_never_decide_unique(wt, world, monkeypatch):
    """둘에 있는 파일을 하나만 보고 「하나뿐」이라 하지 않는다 — 묻는 상한에 걸리면 글자로 둔다."""
    w2 = world["r1"] / ".worktrees" / "feat-y"
    git(world["r1"], "worktree", "add", "-q", "-b", "feat-y", str(w2), "develop")
    for w in (wt, w2):
        (w / "docs" / "both.md").write_text("둘\n")
    import codeview
    codeview._BRANCH_MAP_CACHE.clear()
    textlinks.clear()
    monkeypatch.setattr(textlinks, "ASK_MAX", 1)
    monkeypatch.setattr(textlinks, "ASK_WORKERS", 1)
    assert "<a " not in textlinks.esc("docs/both.md")
    (w2 / "docs" / "both.md").unlink()
    textlinks.clear()
    assert "feat-x/blob/docs/both.md" in textlinks.esc("docs/both.md")


def test_absent_first_piece_needs_no_stat_and_ignored_folder_asks_only_itself(wt, monkeypatch):
    """뿌리에 없는 이름(`a/b`)은 워크트리마다 찾지 않는다. base 판에 없는 폴더는 그 폴더만 묻는다."""
    (wt / ".gitignore").write_text("ignored.log\nbuild/\n")
    (wt / "build").mkdir()
    (wt / "build" / "out.js").write_text("x\n")
    textlinks.clear()
    stats = _count(monkeypatch, textlinks.os.path, "exists")
    textlinks.esc("읽기/쓰기")
    assert not [a for a in stats if str(wt) in str(a[0])]
    calls = _count(monkeypatch, gitlog, "_git")
    assert "<a " not in textlinks.esc("build/out.js build/ .git/config")
    assert [a[-1] for a in calls if "ls-files" in a] == [":(literal)build"]
    assert "feat-x/blob/new/made.py" in textlinks.esc("new/made.py")


def test_many_worktrees_are_asked_side_by_side(wt, world):
    """셋이 넘는 워크트리에 있는 경로 — 나란히 물어도 무시된 것은 빼고 하나뿐인 것을 찾는다."""
    for i in range(4):
        w = world["r1"] / ".worktrees" / f"feat-z{i}"
        git(world["r1"], "worktree", "add", "-q", "-b", f"feat-z{i}", str(w), "develop")
        (w / ".gitignore").write_text("new/\n")
        (w / "new").mkdir()
        (w / "new" / "made.py").write_text("무시\n")
    import codeview
    codeview._BRANCH_MAP_CACHE.clear()
    textlinks.clear()
    assert len(textlinks._worktrees()) == 5
    assert "feat-x/blob/new/made.py" in textlinks.esc("new/made.py")


def test_path_longer_than_the_os_allows_is_text(world):
    assert textlinks.path_href("/a" * textlinks.PATH_MAX) is None
    assert textlinks.path_href(str(world["docs"] / "sub" / "note.txt")) is not None


def test_worktree_is_asked_only_about_the_path(wt, monkeypatch):
    """워크트리 전체 목록을 뜨지 않는다 — 큰 저장소에서 하나에 100ms 라, 워크트리마다 다른 파일을 적은 글이 2초를 썼다. 새 폴더 아래는 한 번만 묻는다."""
    (wt / "docs" / "fresh.md").write_text("새\n")
    textlinks.clear()
    calls = _count(monkeypatch, gitlog, "_git")
    out = textlinks.esc(f"docs/fresh.md new/made.py new/none.py new/ {wt}/docs {wt}/docs/only1.md {wt}/ignored.log")
    asked = [a[a.index("--") + 1:] for a in calls if "ls-files" in a]
    assert asked == [(":(literal)" + p,) for p in ("docs/fresh.md", "new", "docs", "docs/only1.md", "ignored.log")]
    assert out.count("/feat-x/") - out.count(".worktrees/feat-x/") == 5
