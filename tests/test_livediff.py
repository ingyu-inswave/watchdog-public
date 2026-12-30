"""라이브 관전 `/live`(2026-09-07) — 기준선·허용목록·뷰어·지문·세션 배지.

지키는 것.
① **기준선은 브랜치 base 다.** 세션이 커밋해도 보던 것이 화면에서 안 사라진다
   — `git diff HEAD` 만 보던 설계가 정확히 그 불편을 재생산했다.
② **경로는 입력에서 오지 않는다.** 슬러그는 허용목록의 키, 경로는 *지금 그
   갈래의 변경 집합* 안에 있는 것만. 밖은 404 다(임의 파일 읽기를 막는 한 줄).
③ **못 물어본 것과 없는 것을 가른다.** `agents` 조회가 실패하면 알림 카드를
   내지, 전부 '세션 없음'으로 그리지 않는다.
④ **자르면 잘랐다고 말한다**(규칙 15).
⑤ 이 화면엔 POST 가 없다 — 세션 제어·편집은 이번 판 밖이다.
"""
import html as html_mod
import json
import os
import re
import subprocess
import sys
import urllib.parse

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import codeopen  # noqa: E402
import config  # noqa: E402
import gitlog  # noqa: E402
import livediff  # noqa: E402
import ui  # noqa: E402
from helpers import (LiveConsole, inline_assets, module_sources,  # noqa: E402
                     web_css_files, web_js_files)
from test_codecache import _ENV, _g, _commit  # noqa: E402

PNG_A = b"\x89PNG\r\n\x1a\n" + b"A" * 40
PNG_B = b"\x89PNG\r\n\x1a\n" + b"B" * 80


@pytest.fixture(autouse=True)
def _fresh_memos():
    """모듈 메모를 테스트마다 비운다. `tmp_path_retention_policy = failed` 라 통과한
    테스트의 tmp 가 지워지고 **다음 테스트가 같은 경로를 다시 받는다** — 메모 키
    `(슬러그, 경로, 갈래)` 가 겹쳐 TTL 안이면 앞 테스트의 집합(다른 HEAD)이 나온다.
    두 커밋이 같은 초면 SHA 가 같아 통과하고 초를 넘기면 빨강이라 반쯤만 깨졌다(#925)."""
    livediff._changes_cache.clear()
    livediff._probe_cache.update(at=0.0, key=None, rows=None)
    yield


@pytest.fixture
def wt(tmp_path, monkeypatch):
    """저장소 하나 + 워크트리 하나. 워크트리 브랜치 `feat` 는 base(`main`)에서
    갈라져 **커밋 1건 + 미커밋 1건 + 미추적 1건**을 든다 — 두 갈래(판 전체 /
    지금 편집 중)가 서로 다른 답을 내야 하는 최소 형상이다."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _g(repo, "init", "-q", "-b", "main")
    _commit(repo, "base", **{
        "src/a.py": "def a():\n    return 1\n",
        "src/keep.py": "x = 1\n",
        "doc/r.md": "# 제목\n\n본문\n",
        "data/t.csv": "h1,h2\n1,2\n",
        "img/logo.png": PNG_A,
        "bin/blob.bin": b"\x00\x01\x02\x03",
        "gone.txt": "지워질 파일\n"})
    work = tmp_path / "feat-wt"
    _g(repo, "worktree", "add", "-q", "-b", "feat", str(work))
    # ① 커밋된 변경 — `지금 편집 중` 에선 안 보이고 `이 판 전체` 에선 보여야 한다
    _commit(work, "커밋된 변경", **{"src/a.py": "def a():\n    return 2\n",
                                "img/logo.png": PNG_B})
    _g(work, "rm", "-q", "gone.txt")
    _g(work, "commit", "-q", "-m", "삭제")
    # ② 미커밋 변경
    (work / "doc/r.md").write_text("# 제목\n\n본문 고침\n")
    # ③ 미추적
    (work / "new.txt").write_text("새로 만든 것\n")
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo),))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    return repo, work


_NOAGENTS = object()          # `agents=None`("못 물어봤다")과 기본값을 가른다


def h(path, q=None, agents=_NOAGENTS, err=""):
    return livediff.handle(path, q or {},
                           agents=({} if agents is _NOAGENTS else agents),
                           agents_error=err)


def _rows(html):
    return re.findall(r'row-name">\s*<a href="([^"]+)"', html)


def _paths(html, slug):
    pre = f"/live/{slug}/f/"
    return [u[len(pre):].partition("?")[0]
            for u in _rows(html) if u.startswith(pre)]


# ── T1 · 순수 파서 ────────────────────────────────────────────────────────

def test_fold_xy_picks_index_then_worktree():
    assert livediff._fold_xy("?? ") == "?"
    assert livediff._fold_xy("M ") == "M"
    assert livediff._fold_xy(" M") == "M"
    assert livediff._fold_xy("MM") == "M"
    assert livediff._fold_xy("D ") == "D"
    assert livediff._fold_xy("A ") == "A"
    assert livediff._fold_xy("R ") == "R"
    assert livediff._fold_xy("UU") == "U"


def test_parse_status_z_rename_puts_new_path_first():
    """porcelain `-z` 는 `XY <새경로>\\0<옛경로>\\0` 다 — `--name-status` 와 반대라
    순서를 뒤집으면 옛 경로가 링크에 실리고 그 링크는 404 가 된다."""
    raw = "R  new.py\0old.py\0M  keep.py\0?? fresh.txt\0"
    got = livediff.parse_status_z(raw)
    assert [(c.code, c.path, c.orig) for c in got] == [
        ("R", "new.py", "old.py"), ("M", "keep.py", ""), ("?", "fresh.txt", "")]


def test_parse_name_status_z_rename_puts_old_path_first():
    raw = "M\0a.py\0R100\0old.py\0new.py\0D\0gone.txt\0"
    got = livediff.parse_name_status_z(raw)
    assert [(c.code, c.path, c.orig) for c in got] == [
        ("M", "a.py", ""), ("R", "new.py", "old.py"), ("D", "gone.txt", "")]


def test_parse_numstat_z_handles_binary_and_rename():
    raw = "3\t1\ta.py\0-\t-\timg.png\x005\t0\t\0old.py\0new.py\0"
    assert livediff.parse_numstat_z(raw) == {
        "a.py": ("3", "1"), "img.png": ("-", "-"), "new.py": ("5", "0")}


def test_view_of_defaults_to_all_and_rejects_junk():
    assert livediff.view_of("") == livediff.VIEW_ALL
    assert livediff.view_of("wt") == livediff.VIEW_WT
    assert livediff.view_of("HEAD~1") == livediff.VIEW_ALL


# ── T2 · 기준선 ───────────────────────────────────────────────────────────

def test_all_view_uses_merge_base_and_wt_view_uses_head(wt):
    repo, work = wt
    w = livediff.resolve("feat-wt")
    base, label, err = livediff.baseline(w, livediff.VIEW_ALL)
    assert err == "" and base == _g(repo, "rev-parse", "main") and "main" in label
    assert livediff.baseline(w, livediff.VIEW_WT) == ("HEAD", "HEAD(미커밋만)", "")


def test_unknown_trunk_says_so_instead_of_falling_back_to_head(wt, monkeypatch):
    """base 브랜치를 모르면 **조용히 HEAD 로 눕지 않는다** — 그러면 커밋된 변경이
    사라진 화면을 '변경 없음'으로 오해한다."""
    monkeypatch.setattr(livediff, "_trunk_map", dict)
    w = livediff.resolve("feat-wt")
    base, _l, err = livediff.baseline(w, livediff.VIEW_ALL)
    assert base == "" and "base 브랜치를 모른다" in err
    body = h("/live/feat-wt").body
    assert "기준선을 못 잡았다" in body and "지금 편집 중" in body


def test_detached_head_worktree_still_renders(wt):
    repo, work = wt
    _g(work, "checkout", "-q", "--detach")
    body = h("/live/feat-wt").body
    assert "detached" in body
    assert "조회 실패" not in body


# ── T3 · 변경 집합 — 이 판 전체 vs 지금 편집 중 ───────────────────────────

def test_committed_change_shows_in_all_view_but_not_in_wt_view(wt):
    """이 판의 존재 이유 — 세션이 커밋해도 보던 것이 안 사라진다."""
    all_paths = _paths(h("/live/feat-wt").body, "feat-wt")
    wt_paths = _paths(h("/live/feat-wt", {"view": ["wt"]}).body, "feat-wt")
    assert "src/a.py" in all_paths, "커밋된 변경이 「이 판 전체」에 없다"
    assert "gone.txt" in all_paths, "커밋으로 지운 파일이 「이 판 전체」에 없다"
    assert "src/a.py" not in wt_paths
    assert "src/keep.py" not in all_paths       # 안 건드린 파일은 어디에도 없다


def test_untracked_file_appears_in_both_views(wt):
    """미추적은 `git diff` 관할 밖이라 status 로 따로 걷어야 한다 — 안 얹으면
    방금 만든 파일이 「이 판 전체」에서 통째로 안 보인다."""
    for q in ({}, {"view": ["wt"]}):
        assert "new.txt" in _paths(h("/live/feat-wt", q).body, "feat-wt")


def test_uncommitted_edit_appears_in_both_views(wt):
    for q in ({}, {"view": ["wt"]}):
        assert "doc/r.md" in _paths(h("/live/feat-wt", q).body, "feat-wt")


# ── T4 · 허용목록(fail-closed) ────────────────────────────────────────────

def test_unknown_slug_is_404_without_running_git(wt, monkeypatch):
    calls = []
    real = gitlog.subprocess.run

    def spy(argv, *a, **k):
        calls.append(argv)
        return real(argv, *a, **k)
    monkeypatch.setattr(gitlog.subprocess, "run", spy)
    r = h("/live/nope")
    assert r.code == 404
    assert not any("status" in c or "diff" in c for c in calls), calls


@pytest.mark.parametrize("bad", ["../etc/passwd", "/etc/passwd", "a/../b",
                                 "./a", "a//b", "..", "."])
def test_path_outside_normal_form_is_404(wt, bad):
    assert h(f"/live/feat-wt/f/{bad}").code == 404


def test_path_not_in_change_set_is_404_even_though_it_exists(wt):
    """**임의 파일 읽기를 막는 한 줄이 이것이다.** `src/keep.py` 는 워크트리에
    실제로 있고 읽을 수도 있지만, 이 갈래에서 안 바뀌었으므로 열리면 안 된다."""
    repo, work = wt
    assert (work / "src/keep.py").exists()
    assert h("/live/feat-wt/f/src/keep.py").code == 404
    assert h("/live/feat-wt/raw/src/keep.py").code == 404


def test_committed_path_is_404_in_wt_view_and_200_in_all_view(wt):
    """허용목록은 **갈래마다** 다르다 — 넓은 갈래의 경로가 좁은 갈래에서 통과하면
    안 된다."""
    assert h("/live/feat-wt/f/src/a.py").code == 200
    assert h("/live/feat-wt/f/src/a.py", {"view": ["wt"]}).code == 404


def test_unknown_action_is_404(wt):
    assert h("/live/feat-wt/nope/src/a.py").code == 404


def test_ambiguous_slug_is_dropped_from_the_allowlist(wt, monkeypatch):
    """같은 이름이 두 저장소에 있으면 **아무것도 안 연다** — 아무거나 열면 사람이
    엉뚱한 워크트리를 자기 것으로 믿는다(`codeopen.resolve` 와 같은 판단)."""
    repo, work = wt
    monkeypatch.setattr(codeopen, "worktree_map",
                        lambda repos=None: {"dup": [str(work), str(repo)]}
                        if repos == [str(repo)] else {})
    monkeypatch.setattr(config, "CODE_OPEN_REPOS", (str(repo), str(repo)))
    assert "dup" not in livediff.worktrees()
    assert h("/live/dup").code == 404


# ── T5 · 뷰어 ─────────────────────────────────────────────────────────────

def test_code_file_shows_real_diff_hunks(wt):
    body = h("/live/feat-wt/f/src/a.py").body
    assert re.search(r'<div class="l h">@@', body), "hunk 머리가 없다"
    assert '<div class="l a">+    return 2</div>' in body
    assert '<div class="l d">-    return 1</div>' in body


def test_deleted_file_renders_removals_only(wt):
    body = h("/live/feat-wt/f/gone.txt").body
    assert "삭제" in body
    assert len(re.findall(r'<div class="l d">', body)) >= 1
    assert not re.findall(r'<div class="l a">', body)
    assert h("/live/feat-wt/raw/gone.txt").code == 404      # 지금 실체가 없다


def test_untracked_file_renders_as_added(wt):
    """미추적은 HEAD 블롭이 없다 — `--no-index`(rc 1 이 정상)로 같은 diff 를 얻는다."""
    body = h("/live/feat-wt/f/new.txt").body
    assert '<div class="l a">+새로 만든 것</div>' in body


def test_modified_image_shows_before_and_after(wt):
    body = h("/live/feat-wt/f/img/logo.png").body
    srcs = re.findall(r'<img src="([^"]+)"', body)
    assert len(srcs) == 2, srcs
    assert "a=1" in srcs[0] and "a=1" not in srcs[1]
    assert "이전(기준)" in body and "지금" in body
    now = h("/live/feat-wt/raw/img/logo.png")
    was = h("/live/feat-wt/raw/img/logo.png", {"a": ["1"]})
    assert (now.code, now.ctype, now.body) == (200, "image/png", PNG_B)
    assert (was.code, was.ctype, was.body) == (200, "image/png", PNG_A)


def test_added_image_has_no_before_pane(wt):
    repo, work = wt
    (work / "img/fresh.png").write_bytes(PNG_A)
    srcs = re.findall(r'<img src="([^"]+)"',
                      h("/live/feat-wt/f/img/fresh.png").body)
    assert len(srcs) == 1 and srcs[0].startswith("/live/feat-wt/raw/img/fresh.png")
    assert "a=1" not in srcs[0]
    assert h("/live/feat-wt/raw/img/fresh.png", {"a": ["1"]}).code == 404


def test_binary_says_so_instead_of_dumping_bytes(wt):
    repo, work = wt
    (work / "bin/blob.bin").write_bytes(b"\x00\xff\x00\xff")
    body = h("/live/feat-wt/f/bin/blob.bin").body
    assert "이진 파일" in body and "raw 내려받기" in body
    assert "\x00" not in body


def test_md_is_rendered_and_still_shows_the_diff(wt):
    body = h("/live/feat-wt/f/doc/r.md").body
    assert "<h1" in body, "마크다운이 안 그려졌다"
    assert '<div class="l a">+본문 고침</div>' in body


def test_csv_is_rendered_as_a_table(wt):
    repo, work = wt
    (work / "data/t.csv").write_text("h1,h2\n1,2\n9,9\n")
    body = h("/live/feat-wt/f/data/t.csv").body
    assert '<table class="csv">' in body and "<td>9</td>" in body


def test_symlink_pointing_outside_the_worktree_is_not_read(wt, tmp_path):
    """`?? CLAUDE.md` 는 실제로 워크트리 밖을 가리키는 심링크다(실측). 내용을
    읽어 내면 관전 화면이 임의 파일 열람 창구가 된다 — 사유만 말하고 안 읽는다."""
    repo, work = wt
    secret = tmp_path / "secret.txt"
    secret.write_text("비밀\n")
    os.symlink(str(secret), str(work / "link.txt"))
    body = h("/live/feat-wt/f/link.txt").body
    assert "비밀" not in body
    assert h("/live/feat-wt/raw/link.txt").code == 404


def test_symlink_pointing_inside_the_worktree_shows_its_own_link_text(wt):
    """P25(이슈 #746 I1 재리뷰) — 안을 가리키는 심링크는 **따라가지 않는다**.
    `.gitignore` 된 파일을 가리키면 `git status` 는 심링크 자신(`??`)만 미추적
    으로 찍으므로, 대상을 그대로 읽으면 gitignore 관문을 심링크로 우회한다.
    git 의 심링크 blob 과 같은 뜻으로 그 글자(가리키는 경로 문자열)를 낸다."""
    repo, work = wt
    (work / ".gitignore").write_text(".env\n")
    (work / ".env").write_text("SECRET=1\n")
    os.symlink(".env", str(work / "link.txt"))
    body = h("/live/feat-wt/f/link.txt").body
    assert "SECRET" not in body and ".env" in body
    raw = h("/live/feat-wt/raw/link.txt")
    assert raw.code == 200 and raw.body == b".env"


def test_symlink_target_with_non_utf8_bytes_does_not_break_the_stream(wt):
    """회귀(1차 재리뷰 fix round 1 이 만든 버그, Important) — `os.readlink(str).
    encode()` 는 대상 글자가 UTF-8 이 아니면(예: 옛 EUC-KR 바이트) `UnicodeEncodeError`
    를 던진다 — `except OSError` 가 그 예외를 못 잡아 스트림 전체가 「조회 실패」로
    떨어졌다(8841eacd3 에선 이 다섯 자리가 전부 정상이었다). `os.readlink(bytes)`
    로 바이트를 직접 받아야 인코딩 단계 자체가 없다."""
    repo, work = wt
    os.symlink(b"\xb0\xa1.txt", str(work / "bad.txt"))   # 끊긴 링크 · 대상 글자가 UTF-8 이 아니다
    stream = h("/live/feat-wt")
    assert stream.code == 200 and "조회 실패" not in stream.body
    assert "bad.txt" in stream.body
    fr = h("/live/feat-wt/f/bad.txt")
    assert fr.code == 200 and "조회 실패" not in fr.body
    raw = h("/live/feat-wt/raw/bad.txt")
    assert raw.code == 200 and "조회 실패" not in (raw.body if isinstance(raw.body, str) else "")


def test_list_truncation_is_announced_and_hidden_paths_still_open(wt, monkeypatch):
    monkeypatch.setattr(livediff, "LIST_MAX", 1)
    body = h("/live/feat-wt").body
    assert "목록을 잘랐다" in body
    assert re.search(r"\d+개 중 1개만 보인다", body)
    assert len(_paths(body, "feat-wt")) == 1
    # 목록에서 잘려도 열람 자체는 막지 않는다(by_path 는 전수다)
    assert h("/live/feat-wt/f/new.txt").code == 200


def test_diff_line_budget_is_announced(wt, monkeypatch):
    monkeypatch.setattr(livediff, "DIFF_MAX_LINES", 2)
    body = h("/live/feat-wt/f/src/a.py").body
    assert "잘림" in body


# ── T6 · 지문(폴링) ───────────────────────────────────────────────────────

def _fp(path, q=None):
    return json.loads(h(path, q).body)["fp"]


def test_fingerprint_is_stable_when_nothing_changes(wt):
    assert _fp("/live/feat-wt/v") == _fp("/live/feat-wt/v")


def test_fingerprint_changes_when_a_file_changes(wt):
    repo, work = wt
    was = _fp("/live/feat-wt/v")
    (work / "doc/r.md").write_text("# 제목\n\n또 고침\n")
    assert _fp("/live/feat-wt/v") != was


def test_fingerprint_changes_when_a_new_commit_lands(wt):
    """**HEAD sha 가 지문에 들어가는 이유** — 세션이 커밋하면 작업트리는 오히려
    깨끗해지는데 화면(판 전체)은 바뀐다. HEAD 를 빼면 그 순간 갱신이 멈춘다."""
    repo, work = wt
    was = _fp("/live/feat-wt/v")
    _commit(work, "새 커밋", **{"src/keep.py": "x = 2\n"})
    assert _fp("/live/feat-wt/v") != was


def test_fingerprint_differs_per_view(wt):
    assert _fp("/live/feat-wt/v") != _fp("/live/feat-wt/v", {"view": ["wt"]})


def test_index_fingerprint_marks_unknown_sessions_differently(wt):
    known = json.loads(h("/live", {"fp": ["1"]}, agents={}).body)["fp"]
    unknown = json.loads(h("/live", {"fp": ["1"]}, agents=None).body)["fp"]
    assert known != unknown


# ── T7 · 라이브 세션 배지 ─────────────────────────────────────────────────

def _agent(cwd, **kw):
    row = {"id": "aaaa1111", "sid": "s-1", "name": "세션", "kind": "background",
           "cwd": cwd, "state": "working", "status": "busy", "pid": "4242"}
    row.update(kw)
    return row


def test_다른_PC_의_세션은_같은_이름의_폴더에_안_붙는다(wt):
    _repo, work = wt
    assert livediff.sessions_by_worktree({"a": _agent(str(work), pc="w1", lost=False)}, livediff.worktrees()) == {}


def test_session_matches_worktree_root_and_subdirectory(wt):
    repo, work = wt
    m = livediff.worktrees()
    for cwd in (str(work), str(work / "src"), str(work) + "/"):
        got = livediff.sessions_by_worktree({"a": _agent(cwd)}, m)
        assert list(got) == [str(work)], cwd


def test_session_in_repo_root_does_not_leak_into_the_worktree(wt):
    """`.worktrees/` 는 저장소 루트 **아래**라 루트도 접두로 걸린다 — 가장 긴
    일치를 안 고르면 모든 워크트리 세션이 메인 체크아웃에 붙는다."""
    repo, work = wt
    nested = repo / "sub" / "deep-wt"
    _g(repo, "worktree", "add", "-q", "-b", "deep", str(nested))
    m = livediff.worktrees()
    got = livediff.sessions_by_worktree({"a": _agent(str(nested / "x"))}, m)
    assert list(got) == [str(nested)]


def test_session_of_a_closed_issue_is_not_counted(wt):
    """닫힌 이슈에만 걸린 세션(이슈 #20158) — 사람이 fleet 화면에서 지난 회차를 열어 pid 가 서도 세지 않는다. 지문도
    같은 거르기를 지나 목록과 갈리지 않는다."""
    repo, work = wt
    m = livediff.worktrees()
    rows = {"a": _agent(str(work), state="blocked"), "b": _agent(str(work), id="bbbb2222")}
    got = livediff.sessions_by_worktree(rows, m, closed={"aaaa1111"})
    assert [a["id"] for a in got[str(work)]] == ["bbbb2222"]
    assert livediff.sessions_by_worktree({"a": rows["a"]}, m, closed={"aaaa1111"}) == {}
    assert list(livediff.sessions_by_worktree({"a": rows["a"]}, m)) == [str(work)]       # 거르기 없이는 선다
    only = {"a": rows["a"]}
    body = livediff.handle("/live", {}, agents=only, agents_error="", closed={"aaaa1111"}).body
    assert "blocked · 세션" not in body
    assert "blocked · 세션" in livediff.handle("/live", {}, agents=only, agents_error="").body
    fp = lambda **kw: json.loads(livediff.handle("/live", {"fp": ["1"]}, agents=only, agents_error="", **kw).body)["fp"]
    assert fp(closed={"aaaa1111"}) != fp()


def test_session_with_unmatched_cwd_is_ignored(wt, tmp_path):
    m = livediff.worktrees()
    assert livediff.sessions_by_worktree({"a": _agent(str(tmp_path))}, m) == {}
    assert livediff.sessions_by_worktree({"a": _agent("")}, m) == {}


def test_worktrees_with_sessions_sort_to_the_top(wt):
    repo, work = wt
    body = h("/live", agents={"a": _agent(str(work))}).body
    order = [u for u in _rows(body)]
    assert order[0] == "/live/feat-wt", order


# ── 목록의 두 구획 — 움직이는 것은 위, 쉬는 것은 접이(이슈 #2309 판단 9) ───

def _probe(slug, n_all=0, n_wt=0, err=""):
    return livediff.Probe(wt=livediff.WT(slug=slug, path=f"/w/{slug}", repo="/w/repo", trunk="main"), head="a" * 40, branch=slug,
                          n_all=n_all, n_wt=n_wt, err=err)


def _index(monkeypatch, probes, agents, err="", q=None):
    """(움직이는 카드의 슬러그, 접이의 슬러그, 접이 머리 글 또는 None, 본문) — `agents` 는 `(슬러그, 세션 칸)` 목록이다."""
    monkeypatch.setattr(livediff, "worktrees", lambda: {p.wt.slug: p.wt for p in probes})
    monkeypatch.setattr(livediff, "probe_all_cached", lambda wts: list(probes))
    rows = None if agents is None else {
        str(i): _agent(f"/w/{slug}", id=f"{i:08d}", sid="", **kw) for i, (slug, kw) in enumerate(agents)}
    body = h("/live", q or {"frag": ["1"]}, agents=rows, err=err).body
    top, _, rest = body.partition("<details")
    m = re.search(r"<summary>(.*?)</summary>", rest)
    cut = [[u.rsplit("/", 1)[1] for u in _rows(x)] for x in (top, rest)]
    return cut[0], cut[1], re.sub(r"<[^>]+>", "", m.group(1)) if m else None, body


def _st(state, status=""):
    return {"state": state, "status": status}


def test_moving_worktrees_stand_above_the_resting_fold(monkeypatch):
    """기다리는 것, 일하는 것 차례이고 각 안은 변경 많은 순·슬러그다. 둘 다 도는 곳은 기다리는 쪽이다."""
    probes = [_probe("work-a", 9), _probe("work-b", 50), _probe("wait-a", 1), _probe("wait-b", 1), _probe("both", 30),
              _probe("done", 99, 2), _probe("none", 70)]
    top, rest, line, body = _index(monkeypatch, probes, [
        ("work-a", _st("working")), ("work-b", _st("working")), ("wait-b", _st("blocked")), ("wait-a", _st("blocked")),
        ("both", _st("working")), ("both", _st("blocked")), ("done", _st("done", "idle"))])
    assert top == ["both", "wait-a", "wait-b", "work-b", "work-a"]
    assert rest == ["done", "none"]
    assert line == "쉬는 워크트리 2 · 미커밋 있는 것 1"
    assert "워크트리 7개 · 움직이는 것 5<" in body
    assert '<details class="card" data-wd-fgroup data-keep-tab="rest"><summary>' in body, "처음엔 접혀 있고 펼침은 탭이 기억한다"


def test_row_find_text_skips_empty_parts(monkeypatch):
    """맞출 글은 빈 조각(브랜치 없음·저장소 없음)을 건너뛰어 잇는다 — 공백이 겹치거나 끝에 남지 않는다(이슈 #20485 Minor 7)."""
    p = _probe("detached-x", 3)
    p = p._replace(branch="") if hasattr(p, "_replace") else livediff.Probe(**{**p.__dict__, "branch": ""})
    _top, _rest, _line, body = _index(monkeypatch, [p], [])
    titles = re.findall(r'data-title="([^"]*)"', body)
    assert titles and all("  " not in t and t == t.strip() for t in titles), titles


def test_index_rows_carry_slug_at(monkeypatch):
    """필터 칸(이슈 #20485 판단 56·57) — 뿌리 `data-wd-rows`, 행 `data-at=<슬러그>`·맞출 글(슬러그·브랜치·저장소), 이름 링크, 접이도 같은 속성·접이 표지.
    칸은 폴링이 갈아 끼우는 `#livebody` 밖이고(조각엔 없다), 전체 화면에 서며, 분모는 몸통 안 표지가 알린다."""
    probes = [_probe("work-a", 9), _probe("rest-a", 1)]
    _top, _rest, _line, body = _index(monkeypatch, probes, [("work-a", _st("working"))])
    assert body.count("data-wd-rows") == 1 and 'data-wd-total-n="2"' in body
    assert body.count('data-at="work-a"') == 1 and body.count('data-at="rest-a"') == 1
    assert 'data-title="work-a work-a repo"' in body and 'data-title="rest-a rest-a repo"' in body
    assert body.count("data-wd-name") == 2 and body.count("data-wd-fgroup") == 2, "움직이는 카드와 쉬는 접이가 묶음이다"
    assert body.index('data-wd-rows') < body.index('data-at="work-a"') < body.index('data-at="rest-a"') < body.index("data-wd-fzero")
    assert "data-wd-fbox" not in body, "조각에는 칸이 없다 — 칸은 #livebody 밖"
    page = h("/live", {}, agents={"0": _agent("/w/work-a", id="00000000", sid="", **_st("working"))}).body
    assert page.index('placeholder="워크트리·브랜치 필터"') < page.index('id="livebody"')
    assert 'data-unit="워크트리"' in page and 'data-pact="find"' in page and "_wdRowFind" in page
    assert "wd:regrown" in livediff.LIVE_JS, "조각을 갈아 끼운 뒤 칸이 새 뿌리에 다시 붙는다"
    q = h("/live", {"q": ["work"]}, agents=None).body
    assert 'value="work"' in q


@pytest.mark.parametrize("state,status,moving", [
    ("working", "idle", True), ("blocked", "idle", True), ("done", "busy", False), ("failed", "busy", False),
    ("", "busy", True), ("", "shell", True), ("", "waiting", True), ("", "idle", False), ("", "", False)])
def test_session_state_decides_the_section_and_status_only_fills_in(monkeypatch, state, status, moving):
    top, rest, _line, _body = _index(monkeypatch, [_probe("a", 1)], [("a", _st(state, status))])
    assert (top, rest) == ((["a"], []) if moving else ([], ["a"]))


def test_ended_session_without_pid_neither_moves_nor_wears_a_badge(monkeypatch):
    """막힌 채 끝난 세션은 `state=blocked` 를 달고 목록에 남는다 — 산 세션이 아니다."""
    dead = dict(_st("blocked"), pid="", name="끝난 세션")
    top, rest, _line, body = _index(monkeypatch, [_probe("dead", 5), _probe("both", 1)],
                                    [("dead", dead), ("both", dead), ("both", _st("working"))])
    assert (top, rest) == (["both"], ["dead"])
    assert "움직이는 것 1<" in body and "끝난 세션" not in body


def test_waiting_status_ranks_with_blocked_and_wears_its_color(monkeypatch):
    top, _rest, _line, body = _index(monkeypatch, [_probe("busy", 9), _probe("wait", 1)],
                                     [("busy", _st("", "busy")), ("wait", _st("", "waiting"))])
    assert top == ["wait", "busy"]
    assert '<span class="pill warn"><span class="msr" aria-hidden="true">hourglass_top</span> waiting · 세션</span>' in body


def test_resting_fold_puts_failures_and_uncommitted_first(monkeypatch):
    probes = [_probe("big", 90), _probe("small", 2), _probe("dirty-s", 3, 1), _probe("dirty-b", 8, 8),
              _probe("fail", 0, 5, err="기준선을 못 잡았다")]
    top, rest, line, body = _index(monkeypatch, probes, [])
    assert top == [] and rest == ["fail", "dirty-b", "dirty-s", "big", "small"]
    assert line == "쉬는 워크트리 5 · 미커밋 있는 것 2 · 조회 실패 1"       # 실패한 행은 미커밋 수를 안 적으니 세지 않는다
    assert "지금 움직이는 워크트리가 없다" in body and "워크트리 5개 · 움직이는 것 0<" in body


def test_resting_line_drops_empty_parts_and_the_fold_itself(monkeypatch):
    assert _index(monkeypatch, [_probe("a", 4)], [])[2] == "쉬는 워크트리 1"
    assert _index(monkeypatch, [_probe("a", err="x")], [])[2] == "쉬는 워크트리 1 · 조회 실패 1"
    top, rest, line, body = _index(monkeypatch, [_probe("a", 4)], [("a", _st("working"))])
    assert (top, rest, line) == (["a"], [], None) and "<details" not in body
    body = _index(monkeypatch, [], [])[3]
    assert "워크트리가 없다" in body and "<details" not in body and "움직이는 워크트리가 없다" not in body


def test_unknown_sessions_keep_one_open_list(monkeypatch):
    """못 물어봤으면 무엇이 쉬는지 모른다 — 접지도 않고 「움직이는 것 0」이라고도 안 한다."""
    top, rest, line, body = _index(monkeypatch, [_probe("a", 1), _probe("b", 7, 1), _probe("c")], None, err="ssh 실패")
    assert (top, rest, line) == (["b", "a", "c"], [], None)
    assert "워크트리 3개<" in body and "움직이는" not in body


def test_index_fingerprint_follows_the_state_that_is_shown(monkeypatch):
    """구획을 가르는 값이 지문에 없으면 상태만 바뀐 세션이 화면에 안 온다."""
    probes = [_probe("a", 1), _probe("b", 1)]

    def fp(*rows):
        return livediff.index_fingerprint(probes, {"/w/a": [dict(id=i, state=st, status=su) for i, st, su in rows]})["fp"]
    assert fp(("1", "", "busy")) != fp(("1", "", "idle"))
    assert fp(("1", "done", "busy")) == fp(("1", "done", "idle")), "화면에 안 나오는 값으로 흔들리면 안 된다"
    assert fp(("1", "", "busy"), ("1", "", "idle")) == fp(("1", "", "idle"), ("1", "", "busy"))


def test_badge_shows_name_and_state_and_has_no_controls(wt):
    repo, work = wt
    body = h("/live", agents={"a": _agent(str(work), name="관전 세션")}).body
    assert "working · 관전 세션" in body          # 상태가 앞이다(#760 G5-11 — 말줄임이 이름만 자른다)
    assert "<form" not in body, "관전 화면엔 조작 폼이 없다(이번 판 밖)"


def test_badge_pill_can_shrink_and_keeps_the_full_name_in_a_tooltip(wt):
    """세션 이름은 **길이 상한이 없다**. `.pill` 은 nowrap 이라 감싸개(`.sessb`)가
    폭 상한을 열어 주지 않으면 폰 390 에서 문서가 408 로 넘치고, 그 넘침이
    `position:fixed` 하단 탭을 화면 밖으로 민다(이슈 #395 · main 선병합 실측).
    잘린 글자는 `title` 이 갖는다 — 상한만 걸고 전문을 버리면 배지가 이름을
    못 하게 된다."""
    repo, work = wt
    long_name = "#392 i392x1 KB The K 모니터링 — 아주 길게 이어지는 세션 이름"
    body = h("/live", agents={"a": _agent(str(work), name=long_name)}).body
    assert 'class="sessb"' in body, "알약 폭 상한을 여는 감싸개가 없다"
    assert f'title="working · {html_mod.escape(long_name, quote=True)}"' in body   # #760 G5-11 순서
    assert ".sessb>.pill" in ui.CSS, "감싸개만 있고 폭 상한 규칙이 없다"


def test_worktree_rows_live_inside_a_card(wt):
    """`.rows` 의 음수 가로여백(-12px)은 **카드 안쪽여백을 되받는** 값이다.
    카드 없이 두면 본문 바깥으로 2px 씩 새어 폰 390 에서 문서가 392 가 된다
    (이슈 #395 · main 선병합 실측). 저장소의 다른 `.rows` 는 전부 카드 안이다."""
    repo, work = wt
    body = h("/live", agents={"a": _agent(str(work))}).body
    assert '<div class="rows">' in body
    assert '<div class="card" data-wd-fgroup><div class="rows">' in body, \
        "목록이 카드 밖에 있다 — 음수 여백이 본문 밖으로 샌다"


def test_badge_without_a_resolvable_session_has_no_dead_link(wt, monkeypatch):
    """갓 뜬 세션은 mangru 에 아직 없다 — 링크를 걸면 200 + '못 불러왔다' 로
    떨어지는 죽은 링크가 된다(404 마스킹). 배지만 내고 링크는 안 낸다."""
    repo, work = wt
    monkeypatch.setattr(livediff, "_session_href", lambda sid: "")
    body = h("/live", agents={"a": _agent(str(work))}).body
    assert "working · 세션" in body                # 상태가 앞이다(#760 G5-11)
    assert "/ai/s/" not in body
    monkeypatch.setattr(livediff, "_session_href",
                        lambda sid: f"/ai/s/claude-code/{sid}")
    assert "/ai/s/claude-code/s-1" in h("/live", agents={"a": _agent(str(work))}).body


def test_unknown_agents_render_an_alert_not_silent_idle(wt):
    body = h("/live", agents=None, err="ssh 실패(rc=255)").body
    assert "라이브 세션을 못 물어봤다" in body
    assert "ssh 실패(rc=255)" in body
    assert "모른다" in body


# ── T8 · 조각·실패 접기 ───────────────────────────────────────────────────

def test_fragment_is_a_single_livebody_root(wt):
    """AJAX 계약 — 전체 문서를 내면 `template.innerHTML` 이 그걸 삼키고
    `firstElementChild` 가 `<meta>` 를 집어 조용히 빈 스왑이 된다."""
    body = h("/live/feat-wt", {"frag": ["1"]}).body
    assert body.lstrip().startswith('<div id="livebody"')
    assert body.count('id="livebody"') == 1
    assert "<!doctype" not in body.lower() and "<nav>" not in body


def test_fragment_failure_stays_a_fragment(wt):
    r = h("/live/feat-wt/f/src/keep.py", {"frag": ["1"]})
    assert r.code == 200
    assert r.body.lstrip().startswith('<div id="livebody"')
    assert "이 갈래엔 지금 없다" in r.body


def test_no_exception_escapes_the_handler(wt, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("git 이 터졌다")
    monkeypatch.setattr(livediff, "_git", boom)
    r = h("/live/feat-wt")
    assert r.code == 200 and "조회 실패" in r.body and "git 이 터졌다" in r.body


def test_render_escapes_paths(wt):
    """이스케이프가 방어선이다 — 파일 이름도 예외가 아니다(공격자가 이름을 짓는
    자리가 실제로 있다: 세션이 만드는 파일)."""
    repo, work = wt
    name = 'x<img src=x onerror=alert(1)>"&.txt'
    (work / name).write_text("hi\n")
    body = h("/live/feat-wt").body
    assert "x&lt;img src=x onerror=alert(1)&gt;&quot;&amp;.txt" in body
    assert "<img src=x onerror" not in body
    fbody = h("/live/feat-wt/f/" + name).body
    assert "<img src=x onerror" not in fbody


# ── T9 · 배선 ─────────────────────────────────────────────────────────────

def test_screen_is_registered_in_nav_group_and_hotkeys():
    assert ("/live", "관전") in [(p, l) for p, l, _ic
                                  in ui.SUBNAV["/issues"]]
    assert ui.GROUP["/live"] == "/issues"
    assert ui.HOTKEY_DEFAULTS["/live"] == "w"


def test_route_is_wired_in_console_source():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(here, "console.py"), encoding="utf-8").read()
    assert 'u.path == "/live" or u.path.startswith("/live/")' in src
    assert "livediff.handle(" in src
    assert "_agents_or_none()" in src.split('u.path == "/live"')[1][:600]
    # POST 라우트는 없다 — 이번 판은 읽기 전용이다
    assert '"/live' not in src.split("def do_POST")[1]


def test_module_never_writes_through_git():
    """`git read-tree` 계열 쓰기는 이 모듈에 없다 — 라이브 세션이 도는
    워크트리에 손대면 그 세션이 무엇을 잃는지 아무도 모른다."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(here, "livediff.py"), encoding="utf-8").read()
    argv = set(re.findall(r'_git\w*\([^,]+,\s*"([a-z-]+)"', src))
    argv |= set(re.findall(r'"git", "-C", \w+, "([a-z-]+)"', src))
    # 다른 PC 의 창구와 함께 쓰는 읽기(#20676). `git(…)`·`git_rc(…)`·`_repo_git(wt, …)`·`gitlog._run(…)` 이 git 을 부르는 꼴 전부다
    src = open(os.path.join(here, "wtread.py"), encoding="utf-8").read()
    shared = set(re.findall(r'\bgit(?:_rc)?\(\s*"([a-z-]+)"', src)) | set(re.findall(r'(?:_repo_git\(wt|_run\(wt\.repo), "([a-z-]+)"', src))
    assert {"ls-files", "merge-base", "status"} <= shared
    assert argv | shared <= {"status", "diff", "show", "merge-base", "rev-parse", "cat-file", "ls-files", "for-each-ref"}, argv | shared
    # 쓰는 것은 임시 색인을 세우는 둘과 임시 객체 폴더에 적는 하나다. 저장소의 색인과 객체가 그대로인지는 `test_wtread.py` 가 실물로 잰다
    assert set(re.findall(r'\*git, "([a-z-]+)"', src)) == {"update-index"}
    assert set(re.findall(r'tmp_git\(\s*"([a-z-]+)"', src)) == {"hash-object", "rev-parse", "update-index"}
    assert src.count('"update-index"') == src.count('"GIT_INDEX_FILE"') == 2 and src.count('"hash-object"') == src.count('"GIT_OBJECT_DIRECTORY": ') == 1


def test_data_attributes_are_unique_to_livediff():
    """**`data-*` 는 전역 이름공간이다.** 처음 지은 `data-frag` 은 `ui.FRAG_JS`
    의 이름이었고, 전 화면에 실리는 그 스크립트가 `[data-frag]` 를 훑어 우리
    앵커를 자기 방식대로 `replaceWith` 했다 — 우리 `box` 는 문서에서 떨어졌고
    (`isConnected=false`) 그 뒤 갱신이 **아무 데도 안 그려졌다**(fetch 200 ·
    예외 0 · 조용한 실패). 라이브 브라우저에서만 잡힌 결함이라 그물로 고정한다
    (`tests/test_keys.py` 의 `data-hk` 유일성 검사와 같은 계열)."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    mine = set(re.findall(r"data-[a-z]+", livediff._wrap(
        "", fp="f", v_url="v", frag_url="g", poll=1)))
    assert mine == {"data-lvfp", "data-lvv", "data-lvfrag", "data-lvpoll"}, mine
    others = set()
    for path in module_sources():
        if os.path.basename(path) != "livediff.py":
            others |= set(re.findall(r"data-[a-z]+",
                                     open(path, encoding="utf-8").read()))
    for p in web_js_files() + web_css_files():   # ui.py 에서 옮긴 셸 스크립트·CSS(#735·#738)
        others |= set(re.findall(r"data-[a-z]+", p.read_text(encoding="utf-8")))
    assert not (mine & others), mine & others
    # 앵커가 실제로 쓰는 이름과 스크립트가 읽는 이름이 같아야 한다
    for a in ("lvfp", "lvv", "lvfrag", "lvpoll"):
        assert f"dataset.{a}" in livediff.LIVE_JS, a


def test_live_js_polls_forever_and_escapes(wt):
    js = livediff.LIVE_JS
    for needle in ("livebody", "dataset.lvfp", "document.hidden", "esc(", "livepill",
                   "cache:'no-store'", "visibilitychange"):
        assert needle in js, needle
    # 상한이 있는 FRAG_JS(4회)·CODE_JS(15회)와 달리 **멈추지 않는다** —
    # 대신 실패하면 주기를 늘리고(30초 상한) 그 사실을 말한다.
    assert "polls++<" not in js and "n<4" not in js
    assert "30000" in js and "화면이 낡았다" in js


# ── T10 · 라이브 라우트(진짜 소켓) ────────────────────────────────────────

def test_live_routes_through_the_real_handler(wt, monkeypatch):
    """렌더 함수를 직접 부르는 테스트는 `do_GET` 분기를 한 줄도 안 지난다."""
    import console
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    with LiveConsole() as live:
        code, html = live.get("/live")
        assert code == 200 and "feat-wt" in html
        code, html = live.get("/live/feat-wt")
        assert code == 200 and "src/a.py" in html
        code, html = live.get("/live/feat-wt/f/src/a.py")
        assert code == 200 and "@@" in html
        code, txt = live.get("/live/feat-wt/v")
        assert code == 200 and set(json.loads(txt)) == {"fp", "n", "head", "at"}
        code, _html = live.get("/live/feat-wt/f/src/keep.py")
        assert code == 404


def test_live_raw_serves_image_bytes_with_the_right_type(wt, monkeypatch):
    import console
    import urllib.request
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    with LiveConsole() as live:
        with urllib.request.urlopen(
                live.base + "/live/feat-wt/raw/img/logo.png", timeout=10) as r:
            assert r.headers.get("Content-Type") == "image/png"
            assert r.headers.get("X-Content-Type-Options") == "nosniff"
            assert r.read() == PNG_B


def test_live_index_survives_an_agents_failure(wt, monkeypatch):
    import console
    monkeypatch.setattr(console, "live_agents",
                        lambda force=False: (_ for _ in ()).throw(
                            RuntimeError("ssh 실패")))
    with LiveConsole() as live:
        code, html = live.get("/live")
        assert code == 200
        assert "라이브 세션을 못 물어봤다" in html and "ssh 실패" in html


# ── T11 · 독립 리뷰 수리(2026-09-07) ──────────────────────────────────────
#
# 각 항목은 **수리 전이면 빨개지는** 자리를 잡는다.

def test_image_url_carries_the_fingerprint_and_moves_when_bytes_change(wt):
    """Critical — 같은 URL 이면 브라우저가 **메모리 캐시를 다시 쓴다**. 조각을
    갈아 끼워도, `Cache-Control: no-store` 를 붙여도 그림은 옛것 그대로다
    (실측: 같은 URL 40x40 → 40x40 · 서버 재요청 0회 / 쿼리를 바꾸면 90x90 · 1회).
    그러면 알약은 "방금 바뀌었다"인데 그림만 옛것인 **거짓말하는 화면**이 된다."""
    repo, work = wt
    srcs = re.findall(r'<img src="([^"]+)"', h("/live/feat-wt/f/img/logo.png").body)
    assert all("fp=" in u for u in srcs), srcs
    (work / "img/logo.png").write_bytes(PNG_B + b"C" * 60)      # 바이트가 바뀌었다
    srcs2 = re.findall(r'<img src="([^"]+)"', h("/live/feat-wt/f/img/logo.png").body)
    assert srcs2 != srcs, "그림 URL 이 안 바뀐다 — 브라우저가 옛 그림을 그대로 쓴다"
    # 두 상태 대조 ①: 서버는 이 파라미터를 안 본다(`render_raw` 는 `a` 만 읽는다).
    plain = h("/live/feat-wt/raw/img/logo.png")
    busted = h("/live/feat-wt/raw/img/logo.png", {"fp": ["deadbeef"]})
    assert (plain.code, plain.ctype, plain.body) == (busted.code, busted.ctype, busted.body)
    was = h("/live/feat-wt/raw/img/logo.png", {"a": ["1"], "fp": ["deadbeef"]})
    assert (was.code, was.body) == (200, PNG_A)


def test_chip_for_a_path_absent_from_the_other_view_goes_to_the_list(wt):
    """Important 2 — 방금 커밋한 워크트리는 `git status` 가 0건이라 「지금 편집 중」
    링크가 404 였고, 그 404 엔 폴링 앵커가 없어 관전이 거기서 멈췄다."""
    body = h("/live/feat-wt/f/src/a.py").body       # 커밋분: wt 갈래엔 없다
    chips = dict(re.findall(r'<a class="chip[^"]*" href="([^"]+)"[^>]*>([^<]+)</a>', body))
    to_wt = [u for u, lab in chips.items() if "지금 편집 중" in lab]
    assert to_wt and to_wt[0] == "/live/feat-wt?view=wt", to_wt
    # 두 상태 대조 ②: 저쪽에도 있는 파일은 여전히 **파일**을 가리킨다.
    body = h("/live/feat-wt/f/doc/r.md").body       # 미커밋: 두 갈래 모두에 있다
    chips = dict(re.findall(r'<a class="chip[^"]*" href="([^"]+)"[^>]*>([^<]+)</a>', body))
    to_wt = [u for u, lab in chips.items() if "지금 편집 중" in lab]
    assert to_wt and to_wt[0] == "/live/feat-wt/f/doc/r.md?view=wt", to_wt


def test_a_404_keeps_polling_and_offers_a_way_out(wt):
    """Important 2 — 파일이 잠깐 사라지는 건 정상이다(커밋하면 wt 갈래에서 빠진다).
    앵커 없는 404 를 내면 관전이 **영구히** 멈춘다."""
    r = h("/live/feat-wt/f/src/a.py", {"view": ["wt"]})
    assert r.code == 404
    assert 'id="livebody"' in r.body
    assert 'data-lvv="/live/feat-wt/v?view=wt&amp;p=src%2Fa.py"' in r.body
    assert 'data-lvfrag="' in r.body and "livediff" not in r.body[:40]
    assert "이 갈래엔 지금 없다" in r.body
    assert 'href="/live/feat-wt?view=wt"' in r.body       # 목록으로
    assert 'href="/live/feat-wt"' in r.body               # 다른 갈래로
    assert livediff.LIVE_JS in r.body                     # 스크립트도 실린다


def test_no_index_failure_is_not_rendered_as_no_difference(wt):
    """Important 3 — `--no-index` 의 rc 1 은 "다르다"와 **진짜 실패**를 겸한다.
    실측 재현: 디렉터리 심링크는 `git status -uall` 이 미추적으로 내고 목록에 서는데
    `git diff --no-index` 는 rc 1 · 빈 stdout · stderr `error: Could not access` 다."""
    repo, work = wt
    (work / "realdir").mkdir()
    os.symlink("realdir", str(work / "linkdir"))
    assert "linkdir" in _paths(h("/live/feat-wt").body, "feat-wt")   # 목록엔 선다
    body = h("/live/feat-wt/f/linkdir").body
    assert "diff 조회 실패" in body
    assert "Could not access" in body
    assert "차이 없음" not in body


def test_binary_branch_also_reports_why_it_could_not_read(wt, tmp_path):
    """Important 4 — 다른 갈래는 전부 사유를 내는데 이진만 빠져 있었다."""
    repo, work = wt
    secret = tmp_path / "outside.bin"
    secret.write_bytes(b"\x00\xff" * 8)
    (work / "bin/blob.bin").unlink()
    os.symlink(str(secret), str(work / "bin/blob.bin"))
    body = h("/live/feat-wt/f/bin/blob.bin").body
    assert "이진 파일" in body
    assert "지금 파일을 못 읽었다" in body
    assert "심링크" in body


def test_body_byte_cap_is_announced_for_md_and_csv(wt, monkeypatch):
    """Important 5 — 목록·diff 줄·csv 행 상한은 전부 잘랐다고 말하는데 바이트
    상한만 조용했다. 실측: 4,356,600 B·121행 csv 가 59행만 뜨고 200행 상한은
    발화하지 않아 표시가 0 이었다 — 반쪽 표를 온전한 표로 읽는다."""
    monkeypatch.setattr(livediff, "TEXT_MAX_BYTES", 40)
    repo, work = wt
    (work / "doc/r.md").write_text("# 제목\n\n" + "본문 " * 200)
    body = h("/live/feat-wt/f/doc/r.md").body
    assert "본문 을(를) 잘랐다" in body and "40 B 까지만" in body
    assert "raw 로 전체" in body
    (work / "data/t.csv").write_text("h1,h2\n" + "".join(f"{i},{i}\n" for i in range(60)))
    body = h("/live/feat-wt/f/data/t.csv").body
    assert "표 을(를) 잘랐다" in body
    assert f"{livediff.CSV_MAX_ROWS}행까지" not in body      # 행 상한은 발화조차 안 한다


def test_index_probe_is_memoized_within_its_ttl(wt, monkeypatch):
    """Important 6 — 지문(`?fp=1`)과 조각(`?frag=1`)이 연달아 와서 같은 조회를 두 번
    돌았다. 목록 한 번이 git 하위 프로세스 78개·CPU 1,732ms 다."""
    calls = []
    real = livediff.probe
    monkeypatch.setattr(livediff, "probe", lambda w: (calls.append(w.slug), real(w))[1])
    livediff._probe_cache.update(at=0.0, key=None, rows=None)
    h("/live", {"fp": ["1"]})
    n = len(calls)
    assert n > 0
    h("/live", {"frag": ["1"]})
    assert len(calls) == n, "TTL 안인데 다시 조회했다"
    livediff._probe_cache.update(at=0.0, key=None, rows=None)
    h("/live", {"frag": ["1"]})
    assert len(calls) == 2 * n, "무효화 뒤에도 안 돌면 캐시가 영구다"


def test_polling_skips_screens_that_are_not_rendered():
    """Important 6 — 옛 `/dev` 셸(#748 에서 걷음)이 폰 폭에서 `.devgrid{display:none}` 로
    패널을 감췄는데 그건 `document.hidden` 을 안 켰다. 안 보이는 패널이 영원히 목록을
    폴링했다 — 셸이 없어진 뒤에도 가드는 남긴다."""
    assert "box.offsetParent===null" in livediff.LIVE_JS
    assert livediff.POLL_MS_INDEX >= 10000


def test_file_page_polls_only_its_own_file(wt):
    """Important 7 — 파일 화면이 워크트리 전체 지문을 보면 남의 파일이 바뀔 때마다
    `#livebody` 가 통째로 갈리고, 새 요소라 `.diff{overflow-x:auto}` 의 가로
    스크롤이 0 으로 되돌아간다 — 옆으로 밀어 읽던 자리를 2초마다 잃는다."""
    repo, work = wt
    page = h("/live/feat-wt/f/doc/r.md").body
    assert 'data-lvv="/live/feat-wt/v?p=doc%2Fr.md"' in page
    mine = _fp("/live/feat-wt/v", {"p": ["doc/r.md"]})
    whole = _fp("/live/feat-wt/v")
    assert mine != whole
    (work / "new.txt").write_text("남의 파일이 바뀌었다\n")        # 다른 파일
    assert _fp("/live/feat-wt/v", {"p": ["doc/r.md"]}) == mine, "남의 변경에 갈렸다"
    assert _fp("/live/feat-wt/v") != whole                       # 목록 지문은 바뀐다
    (work / "doc/r.md").write_text("# 제목\n\n내 파일이 바뀌었다\n")
    assert _fp("/live/feat-wt/v", {"p": ["doc/r.md"]}) != mine


def test_file_fingerprint_still_moves_when_a_commit_lands(wt):
    """두 상태 대조 ③ — 파일 단위로 좁혔다고 **커밋 순간**을 놓치면 안 된다.
    커밋하면 그 파일은 디스크에서 한 글자도 안 바뀌는데(작업 트리는 오히려
    깨끗해진다) 기준선이 base 라 화면은 바뀌어야 한다. HEAD sha 가 그 몫이다."""
    repo, work = wt
    was = _fp("/live/feat-wt/v", {"p": ["doc/r.md"]})
    before = (work / "doc/r.md").stat().st_mtime_ns
    _g(work, "add", "-A")
    _g(work, "commit", "-q", "-m", "그 파일을 커밋")
    assert (work / "doc/r.md").stat().st_mtime_ns == before      # 디스크는 그대로
    assert _fp("/live/feat-wt/v", {"p": ["doc/r.md"]}) != was


def test_missing_file_fingerprint_is_stable_and_touches_no_disk(wt, monkeypatch):
    """집합 밖 경로의 지문은 **안정**이어야 한다(안 그러면 404 조각을 무한히 다시
    받는다). 그리고 **그 경로로** 파일시스템을 만지면 안 된다 — 입력은 키일 뿐이다.

    `_stat_sig` 호출을 통째로 금지하지 않는다: 워크트리 전체 지문은 git 이 준
    경로로 정당하게 stat 한다(그게 그 지문의 재료다). 재는 것은 **사용자가 준
    경로가 그 인자에 실리는가** 하나다."""
    seen = []
    real = livediff._stat_sig
    monkeypatch.setattr(livediff, "_stat_sig",
                        lambda w, path: (seen.append(path), real(w, path))[1])
    a = _fp("/live/feat-wt/v", {"p": ["src/keep.py"]})
    assert a == _fp("/live/feat-wt/v", {"p": ["src/keep.py"]}) == livediff.GONE_FP
    assert "src/keep.py" not in seen, seen
    assert h("/live/feat-wt/v", {"p": ["../../etc/passwd"]}).code == 404
    assert not [x for x in seen if "passwd" in x], seen


# ── T12 · 재리뷰 수리(2026-09-07) — 광고 지문과 `/v` 는 같아야 한다 ───────

def _anchor(body):
    """조각이 실제로 배선한 (광고 지문, `/v` URL). 문서에서 읽는다 — 내가 그럴
    거라고 믿는 값이 아니라 **화면이 정말 싣고 있는** 값을 재야 한다."""
    fp = re.search(r'data-lvfp="([^"]*)"', body).group(1)
    v = html_mod.unescape(re.search(r'data-lvv="([^"]*)"', body).group(1))
    return fp, v


def _follow(v_url):
    """그 `data-lvv` 를 그대로 두드려 `/v` 가 내는 지문을 받는다."""
    u = urllib.parse.urlparse(v_url)
    r = h(u.path, urllib.parse.parse_qs(u.query))
    assert r.ctype and "json" in r.ctype, (r.code, r.ctype)
    return json.loads(r.body)["fp"]


@pytest.mark.parametrize("path,q", [
    ("/live/feat-wt/f/doc/r.md", {}),                      # 집합 안
    ("/live/feat-wt/f/src/a.py", {"view": ["wt"]}),        # 집합 밖(커밋되어 빠졌다)
])
def test_advertised_fingerprint_equals_what_v_returns(wt, path, q):
    """**이 판의 불변식**: 조각이 `data-lvfp` 로 광고한 글자와 `/v` 가 내는 글자가
    같아야 한다. 어긋나면 `String(j.fp)===was` 가 늘 거짓이라 서 있는 화면을 매
    주기 통째로 다시 받는다 — 알약은 "방금 바뀌었다"를 켜고, 지문 장치가 막으려던
    "읽던 자리를 잃는" 일이 그 화면에서만 상시로 일어난다. `fails` 가 0 이라
    백오프도 안 걸린다(재리뷰 실측: `data-lvfp="gone"` vs `{"fp":"2184f8…"}`).

    **값이 아니라 성질을 박는다** — `== "gone"` 만 재면 다음 어긋남을 못 잡는다."""
    body = h(path, dict(q, frag=["1"])).body
    fp, v_url = _anchor(body)
    assert fp and fp == _follow(v_url), (fp, v_url)


def test_advertised_fingerprint_agrees_when_the_render_blows_up(wt, monkeypatch):
    """실패 갈래도 같은 계열이다 — 렌더만 터지고 지문은 멀쩡할 때(결정론적 결함)
    리터럴을 박아 두면 서 있는 실패 화면을 2초마다 다시 받는다."""
    monkeypatch.setattr(livediff, "_diff_card",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("렌더가 터졌다")))
    body = h("/live/feat-wt/f/doc/r.md", {"frag": ["1"]}).body
    assert "조회 실패" in body and "렌더가 터졌다" in body
    fp, v_url = _anchor(body)
    assert fp != livediff.ERR_FP                      # 지문은 셀 수 있었다
    assert fp == _follow(v_url)


def test_unresolvable_fingerprint_falls_back_to_the_literal(wt, monkeypatch):
    """지문**조차** 못 셀 때만 리터럴이다 — 워크트리가 통째로 사라진 경우가 그렇다.
    그때는 `/v` 도 JSON 을 못 내므로 클라이언트가 파싱 실패로 백오프에 든다
    (= 다시 받는 게 맞는 상태다)."""
    monkeypatch.setattr(livediff, "worktrees", dict)      # 워크트리가 사라졌다
    r = h("/live/feat-wt/f/doc/r.md", {"frag": ["1"]})
    fp, v_url = _anchor(r.body)
    assert fp == livediff.ERR_FP
    assert h(urllib.parse.urlparse(v_url).path,
             urllib.parse.parse_qs(urllib.parse.urlparse(v_url).query)).code == 404


def test_gone_is_stable_and_still_self_heals(wt):
    """`GONE_FP` 가 재조회를 멈추지만 **되살아남을 막지는 않는다**."""
    repo, work = wt
    q = {"view": ["wt"]}
    fp1, v_url = _anchor(h("/live/feat-wt/f/src/a.py", dict(q, frag=["1"])).body)
    assert fp1 == livediff.GONE_FP
    assert _follow(v_url) == livediff.GONE_FP          # 재조회가 멈춘다
    (work / "src/a.py").write_text("def a():\n    return 3\n")   # 파일이 돌아왔다
    back = _follow(v_url)
    assert back != livediff.GONE_FP and len(back) == 16
    fp2, _ = _anchor(h("/live/feat-wt/f/src/a.py", dict(q, frag=["1"])).body)
    assert fp2 == back                                 # 되살아난 화면도 일치한다


def test_full_404_page_advertises_the_same_value_too(wt):
    """조각이 아닌 **첫 로드**도 같아야 한다 — 아니면 뜨자마자 한 번 헛돈다."""
    r = h("/live/feat-wt/f/src/a.py", {"view": ["wt"]})
    assert r.code == 404
    fp, v_url = _anchor(r.body)
    assert fp == livediff.GONE_FP == _follow(v_url)


# ── T13 · 목록 지문도 어긋나면 안 된다(재분류, 2026-09-07) ────────────────

def _cold():
    """메모를 식힌다 — **실사용이 늘 이 상태다**(폴링 10초 > TTL 2초). 따뜻한
    캐시로 재면 이 절의 테스트가 통째로 공허해진다."""
    livediff._probe_cache.update(at=0.0, key=None, rows=None)


def test_index_fingerprint_does_not_depend_on_list_order(wt):
    """계열을 닫는 쪽 — 재료가 같으면 **어떤 순서로 줘도** 같은 값이다.
    이러면 어떤 호출자가 목록을 정렬하든 지문이 안 흔들린다."""
    _cold()
    probes = livediff.probe_all_cached(livediff.worktrees().values())
    assert len(probes) >= 2, "순서를 뒤집을 게 없으면 이 테스트는 공허하다"
    a = livediff.index_fingerprint(probes, {})["fp"]
    b = livediff.index_fingerprint(list(reversed(probes)), {})["fp"]
    assert a == b


def test_index_fingerprint_sorts_session_rows_too(wt):
    """같은 세션 묶음을 다른 차례로 줘도 값이 같아야 한다 — `claude agents --json`
    의 차례는 우리가 정하는 게 아니다."""
    _cold()
    probes = livediff.probe_all_cached(livediff.worktrees().values())
    path = probes[0].wt.path
    one, two = _agent(path, id="aaaa1111"), _agent(path, id="bbbb2222")
    a = livediff.index_fingerprint(probes, {path: [one, two]})["fp"]
    b = livediff.index_fingerprint(probes, {path: [two, one]})["fp"]
    assert a == b


def test_probe_cache_is_not_mutated_by_a_consumer(wt):
    """캐시는 사본으로 나간다 — 소비자가 제자리 정렬해도 캐시 안 순서가 안 바뀐다.
    이게 안 되면 어긋남이 '한 번 나고 저절로 낫는' 것처럼 보여 진단이 어긋난다."""
    _cold()
    wts = livediff.worktrees().values()
    first = livediff.probe_all_cached(wts)
    order = [p.wt.slug for p in first]
    assert len(order) >= 2
    first.sort(key=lambda p: p.wt.slug, reverse=True)     # 소비자가 뒤집는다
    second = livediff.probe_all_cached(wts)               # TTL 안 → 캐시 적중
    assert second is not first
    assert [p.wt.slug for p in second] == order


def test_index_advertised_fingerprint_equals_fp_route_on_a_cold_cache(wt):
    """**실사용 그대로의 차례**: 식은 캐시에서 `?fp=1` 이 먼저 오고, 뒤이어 오는
    조각은 따뜻한 캐시를 정렬해 쓴다. 두 값이 어긋나면 목록 화면이 10초마다 통째로
    다시 그려지고 알약이 「방금 바뀌었다」를 켠다 — 아무것도 안 바뀌었는데.

    **식은 캐시가 조건이다** — 따뜻하게 두고 재면 통과해 버려 아무것도 안 지킨다."""
    _cold()
    fp_route = json.loads(h("/live", {"fp": ["1"]}).body)["fp"]
    body = h("/live", {"frag": ["1"]}).body                # 화면은 구획과 정렬을 거친다
    advertised = re.search(r'data-lvfp="([^"]*)"', body).group(1)
    assert advertised == fp_route, (advertised, fp_route)
    # 순서가 실제로 갈리는 픽스처인지 확인한다 — 안 갈리면 위 단언이 공허하다
    _cold()
    natural = [p.wt.slug for p in livediff.probe_all_cached(livediff.worktrees().values())]
    shown = re.findall(r'row-name">\s*<a href="/live/([^"]+)"', body)
    assert shown and shown != natural, (shown, natural)


# 「식은 채로 두 번 물어도 같다」는 테스트는 **일부러 안 둔다** — 변이 주입에서
# 결함(순서 의존 지문)을 넣어도 초록이었다. `_cold()` 가 정렬된 목록째 캐시를
# 버려서, 재려던 부수효과가 측정 전에 사라진다. 결함 아래서 통과하는 그물은
# 없는 것보다 나쁘다(가짜 초록). 그 성질은 위 두 단위 테스트가 직접 잰다.


# ── T14 · 스트림(2차 판) — 내용이 바로 펴져 있다 ──────────────────────────
#
# 1차는 목록이었다. 2차의 몸통은 **최근순으로 내용이 펴진 스트림**이고, 무엇을
# 펴 둘지는 예산이 정한다. 아래 그물은 시안 검증이 실제로 잡은 결함 자리에 건다.

def _secs(html):
    """(경로, 접혔나) — 화면에 선 차례 그대로."""
    out = []
    for attrs in re.findall(r'<div class="lvsec"([^>]*)>', html):
        m = re.search(r'data-lvpath="([^"]*)"', attrs)
        if m:
            out.append((html_mod.unescape(m.group(1)), "data-lvlazy" in attrs))
    return out


def _sig_of(html, path):
    for attrs in re.findall(r'<div class="lvsec"([^>]*)>', html):
        if f'data-lvpath="{path}"' in attrs:
            return re.search(r'data-lvsig="([^"]*)"', attrs).group(1)
    raise AssertionError(f"절이 없다: {path}")


def _diff_rows(html):
    return len(re.findall(r'<div class="l ', html))


def _stamp(work, oldest_first, start=1_600_000_000_000_000_000):
    """최근순 정렬을 **결정론으로** 만든다. 픽스처가 만든 차례에 기대면 같은 순간에
    쓰인 파일들의 앞뒤가 파일시스템 해상도에 좌우돼 그물이 간헐로 빨개진다."""
    for i, rel in enumerate(oldest_first):
        t = start + (i + 1) * 1_000_000_000
        os.utime(str(work / rel), ns=(t, t))


def test_stream_puts_the_most_recently_touched_file_first(wt):
    """**대화창처럼 방금 한 일이 맨 위다.** 경로순(`changes().rows`)으로 세우면
    "지금 뭘 하고 있나"가 목록 한가운데 파묻힌다."""
    repo, work = wt
    _stamp(work, ["src/a.py", "img/logo.png", "doc/r.md", "new.txt"])
    paths = [p for p, _lazy in _secs(h("/live/feat-wt").body)]
    assert paths == ["new.txt", "doc/r.md", "img/logo.png", "src/a.py", "gone.txt"]
    # 경로순과 실제로 다른 차례인지 — 같으면 위 단언이 공허하다
    assert paths != sorted(paths)
    # 사라진 파일은 맨 뒤다(정렬 키가 없다 — 시각을 지어내지 않는다)
    assert paths[-1] == "gone.txt"


def test_recency_beats_the_path_order_truncation(wt, monkeypatch):
    """**전수(`by_path`)에서 세운 뒤 자른다.** 경로순으로 먼저 자르면 방금 고친
    파일이 `LIST_MAX` 밖이라는 이유로 통째로 안 보인다 — 화면의 존재 이유가 그
    파일인데."""
    repo, work = wt
    monkeypatch.setattr(livediff, "LIST_MAX", 1)
    _stamp(work, ["src/a.py", "img/logo.png", "doc/r.md", "new.txt"])
    body = h("/live/feat-wt").body
    assert [p for p, _l in _secs(body)] == ["new.txt"]     # 경로순 첫 칸은 doc/r.md 다
    assert "목록을 잘랐다" in body


def test_line_budget_expands_from_the_top_and_the_rest_is_collapsed(wt, monkeypatch):
    repo, work = wt
    monkeypatch.setattr(livediff, "STREAM_BUDGET", 3)
    _stamp(work, ["src/a.py", "img/logo.png", "doc/r.md", "new.txt"])
    body = h("/live/feat-wt").body
    got = _secs(body)
    assert got == [("new.txt", False), ("doc/r.md", True), ("img/logo.png", False),
                   ("src/a.py", True), ("gone.txt", True)], got
    assert "예산 3줄을 다 썼다" in body
    # 잘랐다는 말이 **자른 자리에** 선다
    note = body.index('class="lvcut"')
    assert body.index('data-lvpath="new.txt"') < note < body.index('data-lvpath="doc/r.md"')
    # 접힌 절은 머리만 있다 — diff 줄이 하나도 없다
    tail = body[body.index('data-lvpath="src/a.py"'):]
    assert '<div class="diff">' not in tail.split("</div></div>")[0]
    assert "변경 5개 · 펼친 2개 · 2줄 / 예산 3 · 그림 1장" in body


def test_collapsed_sections_do_not_call_git(wt, monkeypatch):
    """예산 밖 파일까지 diff 를 뜨면 화면 한 장이 워크트리 전체를 그리는 셈이다.
    경계에 선 파일 **하나**만 그려 보고 버린다(그건 예산 판정에 필요하다)."""
    repo, work = wt
    monkeypatch.setattr(livediff, "STREAM_BUDGET", 1)
    _stamp(work, ["src/a.py", "img/logo.png", "doc/r.md", "new.txt"])
    seen = []
    real = livediff._diff_text
    monkeypatch.setattr(livediff, "_diff_text",
                        lambda w, ch, c: (seen.append(c.path), real(w, ch, c))[1])
    h("/live/feat-wt")
    assert seen == ["new.txt"], seen


def test_a_file_over_the_per_file_cap_is_capped_and_offers_the_full_view(wt, monkeypatch):
    repo, work = wt
    monkeypatch.setattr(livediff, "STREAM_PER_FILE", 3)
    (work / "src/a.py").write_text("".join(f"line {i}\n" for i in range(40)))
    one = h("/live/feat-wt/f/src/a.py", {"sec": ["1"]}).body
    assert _diff_rows(one) == 3
    assert re.search(r"전문 보기 — \d+줄 더", one), one[-400:]
    full = h("/live/feat-wt/f/src/a.py", {"sec": ["1"], "full": ["1"]}).body
    assert _diff_rows(full) > 3
    assert "전문 보기" not in full
    # 「N줄 더」는 지어낸 수가 아니다 — 전문에서 그린 줄과 상한의 차다
    rest = int(re.search(r"전문 보기 — ([\d,]+)줄 더", one).group(1).replace(",", ""))
    assert rest == _diff_rows(full) - 3


def test_the_full_view_still_stops_at_the_hard_cap(wt, monkeypatch):
    """'전문' 이 무한을 뜻하게 두지 않는다 — 이 머신엔 OOM 이력이 있다. 하드 상한에
    걸리면 눌러도 더 안 나오는 손잡이 대신 raw 로 안내한다."""
    repo, work = wt
    monkeypatch.setattr(livediff, "DIFF_MAX_LINES", 4)
    monkeypatch.setattr(livediff, "STREAM_PER_FILE", 2)
    (work / "src/a.py").write_text("".join(f"line {i}\n" for i in range(40)))
    full = h("/live/feat-wt/f/src/a.py", {"sec": ["1"], "full": ["1"]}).body
    assert _diff_rows(full) == 4
    assert "4줄에서 잘랐다" in full and "raw 로 전체" in full
    assert "전문 보기" not in full


def test_images_stay_open_past_the_budget_and_stop_at_their_own_cap(wt, monkeypatch):
    """**시안 검증이 잡은 결함 ①.** 최근순 + 줄 예산만 두면 위쪽 큰 텍스트가 예산을
    다 먹어 그림이 **한 장도** 안 보인다(실측: 그림 5장이 26~30번째라 전멸). 그림은
    줄 비용이 0 이고 정보 밀도는 가장 높다 — 예산 **밖의 별도 패스**가 그 처방이다."""
    repo, work = wt
    monkeypatch.setattr(livediff, "STREAM_BUDGET", 1)      # 텍스트는 첫 칸부터 예산 밖
    monkeypatch.setattr(livediff, "STREAM_IMAGES", 2)
    for i in range(5):
        (work / f"img/shot{i}.png").write_bytes(PNG_A + bytes([i]) * 3)
    # 그림을 전부 **맨 아래**로 민다 — 순수 예산 규칙이면 차례가 오지도 않는 자리다
    _stamp(work, ["img/logo.png", "img/shot0.png", "img/shot1.png", "img/shot2.png",
                  "img/shot3.png", "img/shot4.png",
                  "src/a.py", "doc/r.md", "new.txt"])
    body = h("/live/feat-wt").body
    got = dict(_secs(body))
    texts = {p: lazy for p, lazy in got.items() if not p.startswith("img/")}
    assert all(texts.values()), texts                      # 텍스트는 전부 접혔다
    open_imgs = [p for p, lazy in _secs(body) if p.startswith("img/") and not lazy]
    assert open_imgs == ["img/shot4.png", "img/shot3.png"], open_imgs
    assert len([p for p in got if p.startswith("img/")]) == 6   # 나머지 넷은 접힌 채 선다
    assert "그림 2장" in body
    # 그림 절은 예산 안내 **뒤**에 있다 — 예산과 무관하게 열렸다는 증거
    assert body.index('class="lvcut"') < body.index('data-lvpath="img/shot4.png"')


def test_section_fragment_is_a_bare_section(wt):
    """`?sec=1` 은 조각보다 더 작다 — `#livebody` 껍데기도 파일 머리도 없다.
    클라이언트가 접힌 절 자리에 그대로 끼워 넣기 때문이다(페이지 이동 없음)."""
    r = h("/live/feat-wt/f/doc/r.md", {"sec": ["1"]})
    assert r.code == 200
    b = r.body
    assert b.lstrip().startswith('<div class="lvsec"')
    assert 'id="livebody"' not in b
    assert 'class="crumbs"' not in b and 'id="livepill"' not in b
    assert "<!doctype" not in b.lower() and "<nav>" not in b
    assert livediff.LIVE_JS not in b
    # 새 동작은 안 만들었다 — 검증 관문이 하나여야 한다
    assert livediff.ACTIONS == ("f", "raw", "v")


@pytest.mark.parametrize("path", ["doc/r.md", "img/logo.png", "gone.txt"])
def test_section_fragment_and_the_initial_render_agree(wt, path):
    """**둘이 갈리면 눌러서 편 절만 모양이 다르고, 그 다름은 브라우저에서만 보인다.**
    같은 함수를 쓰는지를 글자 동일성으로 잰다."""
    body = h("/live/feat-wt").body
    assert (path, False) in _secs(body), "그 절이 접혀 있으면 이 단언은 공허하다"
    frag = h(f"/live/feat-wt/f/{path}", {"sec": ["1"]}).body.strip()
    assert frag in body, frag[:200]


def test_a_collapsed_section_matches_its_server_form_too(wt, monkeypatch):
    """접힌 절도 같은 함수가 낸다 — 실측(`code-find-in-files` 40파일): 접힌 26절이
    26/26 글자까지 같았다. 여기선 픽스처로 그 성질만 고정한다."""
    repo, work = wt
    monkeypatch.setattr(livediff, "STREAM_BUDGET", 1)
    _stamp(work, ["src/a.py", "img/logo.png", "doc/r.md", "new.txt"])
    w = livediff.resolve("feat-wt")
    ch = livediff.changes(w, livediff.VIEW_ALL)
    body = h("/live/feat-wt").body
    shut = [p for p, lazy in _secs(body) if lazy]
    assert shut, shut
    for path in shut:
        assert livediff.section(w, ch, ch.by_path[path], collapsed=True)[0] in body, path


def test_section_fragment_still_obeys_the_allowlist(wt):
    """`sec=1` 도 `check_path` 를 지난다 — 새 입구가 임의 파일 읽기의 뒷문이 되면
    안 된다. 실패는 **절 모양 200** 이다: 404 면 fetch 가 예외로 떨어져 눌러도
    아무 일이 안 일어난 것처럼 보인다(조용한 실패)."""
    repo, work = wt
    r = h("/live/feat-wt/f/src/keep.py", {"sec": ["1"]})
    assert r.code == 200
    assert r.body.lstrip().startswith('<div class="lvsec"')
    assert "이 절을 못 폈다" in r.body
    assert "x = 1" not in r.body
    assert 'id="livebody"' not in r.body
    assert h("/live/feat-wt/f/../../etc/passwd", {"sec": ["1"]}).body.count("root:") == 0


def test_stream_marker_is_only_on_the_stream_screen(wt):
    """스크립트는 전 화면에 실리되 **표식이 없으면 스스로 물러난다** — 목록·파일
    화면은 1차에서 검증된 동작 그대로여야 한다."""
    assert 'data-lvstream="1"' in h("/live/feat-wt").body
    assert 'data-lvstream="1"' not in h("/live").body
    assert 'data-lvstream="1"' not in h("/live/feat-wt/f/doc/r.md").body
    assert livediff.STREAM_JS in h("/live").body
    assert "#livebody[data-lvstream]" in livediff.STREAM_JS


def test_empty_and_baseline_error_screens_can_still_become_a_stream(wt, monkeypatch):
    """**표식이 없는 화면에서도 스크립트는 살아 있어야 한다**(재리뷰 Important 1).

    옛 계약은 "표식이 없으면 스크립트가 첫 줄에서 물러난다"였다 — 그런데 0건 화면은
    막다른 길이 아니라 **스트림 바로 앞 상태**다(갓 만든 워크트리 · 세션이 방금
    커밋한 `?view=wt`). 물러나 버리면 잠시 뒤 스트림이 스왑으로 들어와도 스크립트가
    안 붙어 그 화면에서만 손잡이가 전부 죽는다. 표식은 매 호출 다시 찾는다."""
    monkeypatch.setattr(livediff, "_trunk_map", dict)
    body = h("/live/feat-wt").body
    assert "기준선을 못 잡았다" in body
    assert 'data-lvstream="1"' not in body          # 몸통엔 아직 표식이 없다
    assert livediff.STREAM_JS in body               # 그래도 스크립트는 실린다
    js = livediff.STREAM_JS
    # 첫 줄에서 **영영** 물러나지 않는다 — 표식 검사는 `box()` 안에 있다
    assert js.lstrip().startswith("(function(){\n  if(!window.fetch)return;\n")
    assert "if(!document.querySelector('#livebody[data-lvstream]'))return;" not in js
    assert "function box(){return document.querySelector('#livebody[data-lvstream]');}" in js
    # 표식이 없을 때 갈고리 셋은 **없는 것처럼** 군다(목록·파일 화면의 1차 동작 보존)
    assert "want:function(fp){\n      if(!box())return true;" in js
    assert "pre:function(){if(!box())return;" in js
    assert "post:function(){\n      if(!box())return;" in js
    assert "if(!box()||S.focus)return;" in js                    # scroll
    assert "if(!t||!t.closest||!box())return;" in js             # click


def test_section_signature_moves_on_a_content_edit(wt):
    """**시안 검증이 잡은 결함 ④의 절 판**. 재료를 개수로 세면 기존 절을 고쳐도
    값이 안 갈려 폴링이 그 변경을 통째로 놓친다 — 값으로 센다."""
    repo, work = wt
    was = _sig_of(h("/live/feat-wt").body, "doc/r.md")
    assert was == _sig_of(h("/live/feat-wt").body, "doc/r.md")
    # **numstat 이 안 움직이는 편집이어야 한다**(재리뷰 — 그물 검사). 줄 수가 바뀌는
    # 편집이면 `상태:추가:삭제` 만으로도 값이 갈려, `_stat_sig` 를 통째로 빼도 이
    # 검사가 초록으로 남는다(실측: 뮤테이션 뒤 102/102 통과).
    (work / "doc/r.md").write_text("# 제목\n\n본문 또 고침\n")
    now = _sig_of(h("/live/feat-wt").body, "doc/r.md")
    assert now != was
    assert now.rsplit(":", 2)[0] == was.rsplit(":", 2)[0], (was, now)   # 상태·+·- 는 그대로


def test_worktree_fingerprint_moves_on_content_but_the_count_does_not(wt):
    """같은 계열을 워크트리 지문에서 잰다 — 개수(`n`)는 그대로인데 지문은 갈려야
    한다. 개수로 셌다면 여기서 폴링이 멈춘다."""
    repo, work = wt
    before = json.loads(h("/live/feat-wt/v").body)
    assert json.loads(h("/live/feat-wt/v").body)["fp"] == before["fp"]
    old = (work / "doc/r.md").read_text()
    (work / "doc/r.md").write_text("y" * len(old))
    after = json.loads(h("/live/feat-wt/v").body)
    assert after["n"] == before["n"]
    assert after["fp"] != before["fp"]


def test_rest_line_count_agrees_with_the_renderer(wt):
    """「N줄 더」는 렌더러가 **실제로 그릴** 줄에서 뺀 값이다. `DIFF_SKIP_PREFIXES`
    가 `diff_report.render_diff` 와 갈리면 그 숫자가 조용히 거짓말이 된다 —
    전문을 한 번 더 렌더해 세지 않는 이유는 이 머신의 OOM 이력이다."""
    w = livediff.resolve("feat-wt")
    ch = livediff.changes(w, livediff.VIEW_ALL)
    for path in ("src/a.py", "doc/r.md", "new.txt", "gone.txt"):
        text = livediff._diff_text(w, ch, ch.by_path[path])
        _b, trunc, shown = gitlog.dr.render_diff(text, 10 ** 6)
        assert not trunc
        assert livediff._diff_lines(text) == shown, path


def test_stream_data_attributes_stay_inside_livediff():
    """`data-*` 는 전역 이름공간이다(`ui.FRAG_JS` 가 `[data-frag]` 를 가로챈 그
    사고). 절이 새로 쓰는 이름도 같은 그물에 넣는다 — `_wrap` 만 재는 기존 검사는
    이 이름들을 못 본다."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    src = open(os.path.join(here, "livediff.py"), encoding="utf-8").read()
    mine = set(re.findall(r"data-lv[a-z]+", src))
    assert {"data-lvpath", "data-lvsig", "data-lvsec", "data-lvfull",
            "data-lvlazy", "data-lvstream", "data-lvbusy", "data-lvopen"} <= mine, mine
    others = set()
    for path in module_sources():
        # keytable.py 는 키 표라 그 키를 받는 화면의 선택자를 그대로 옮겨 적는다 — 이름을 새로 다는 곳이 아니다(이슈 #20292)
        if os.path.basename(path) not in ("livediff.py", "keytable.py"):
            others |= set(re.findall(r"data-[a-z]+",
                                     open(path, encoding="utf-8").read()))
    for p in web_js_files() + web_css_files():   # ui.py 에서 옮긴 셸 스크립트·CSS(#735·#738)
        others |= set(re.findall(r"data-[a-z]+", p.read_text(encoding="utf-8")))
    assert not (mine & others), mine & others
    # 스크립트가 읽는 이름과 서버가 다는 이름이 같아야 한다
    for a in ("lvpath", "lvsig", "lvsec", "lvfull", "lvlazy", "lvbusy", "lvopen"):
        assert f"dataset.{a}" in livediff.STREAM_JS or f"data-{a}" in livediff.STREAM_JS, a


def test_stream_js_keeps_the_three_measured_traps():
    """시안 검증이 잡은 결함 ②·③, 그리고 전역 키 층과의 공존.

    **②·③ 의 진짜 검증은 브라우저에 있다** — `tests/live/livediff.mjs` 의 [2](스크롤을
    내려 두면 순서가 얼어붙고 배지로만 알린다)·[2.2](배지가 폴링 횟수가 아니라 변경을
    센다)가 그것이다. 여기서는 **그 방어가 소스에서 사라지는 것**만 막는다: 조각으로
    재면 뮤테이션이 통과한다(실측 — `S.seen=fp` 를 지워도, `want()` 를 언제나 true 로
    바꿔도 102/102 초록이었다). 그래서 함수 몸통을 글자 그대로 박는다."""
    js = livediff.STREAM_JS
    # ②·③ 갈고리의 몸통을 통째로 박는다 — 한 줄만 재면 그 줄만 남기고 지울 수 있다
    want = ("    want:function(fp){\n"
            "      if(!box())return true;\n"
            "      if(S.follow&&!S.focus)return true;\n"
            "      if(fp!==S.seen){S.seen=fp;badge(S.pend+1);}\n"
            "      return false;\n"
            "    },\n")
    assert want in js, "배지의 셈(S.seen)과 따라가기 방어(false 갈래)가 같이 서야 한다"
    # ③ 갈아엎을 때는 사람이 편 경로를 모아 되살린다(2차 방어)
    assert "pre:function" in js and "post:function" in js and "st.open.forEach" in js
    assert "window.LVSTREAM" in livediff.LIVE_JS
    assert "hk.pre(box)" in livediff.LIVE_JS and "hk.post(box)" in livediff.LIVE_JS
    assert "!hk.want(String(j.fp))" in livediff.LIVE_JS
    # 전역 키 층(ui.KEYS_JS)이 이미 j·k·n 을 쓴다 — `g` 무장 중엔 손대지 않고,
    # 입력 요소 안에서도 안 듣는다. 순서(먼저 실림)가 임자를 정한다.
    assert "hk-g" in js and "defaultPrevented" in js
    assert "input,textarea,select,[contenteditable]" in js
    assert livediff.STREAM_JS not in ui.KEYS_JS


def test_stream_screen_ships_the_script_after_live_js(wt):
    """`STREAM_JS` 는 `ui.KEYS_JS` 보다 **먼저** 실려야 한다 — 먼저 등록된
    listener 가 먼저 듣고, 키 층은 `defaultPrevented` 를 보고 물러난다."""
    body = inline_assets(h("/live/feat-wt").body)
    assert body.index(livediff.LIVE_JS) < body.index(livediff.STREAM_JS)
    assert body.index(livediff.STREAM_JS) < body.index(ui.KEYS_JS)


def test_stream_section_head_is_still_a_row_with_a_link(wt):
    """절 머리는 1차의 변경 행 그대로다 — JS 가 꺼져 있어도 파일 화면으로 가는
    길이 남고, 목록을 재던 그물(`_paths`·라이브 게이트의 `.rows .row`)이 같은
    자리를 계속 잰다."""
    body = h("/live/feat-wt").body
    assert '<div class="rows lvstream">' in body
    assert body.count('<div class="row lvhead" tabindex="0">') == len(_secs(body))
    assert set(_paths(body, "feat-wt")) == {p for p, _l in _secs(body)}


def test_stream_escapes_everything_it_puts_in_an_attribute(wt):
    """이스케이프가 방어선이다 — 절이 새로 다는 속성(경로·지문·URL)도 예외가 아니다."""
    repo, work = wt
    name = 'y" onmouseover=alert(1) x="<img src=x>.txt'
    (work / name).write_text("hi\n")
    body = h("/live/feat-wt").body
    # 속성 밖으로 못 나온다 — 따옴표가 닫히는 자리가 우리 것뿐이다
    assert '"y" onmouseover' not in body
    assert "<img src=x>" not in body
    assert ('data-lvpath="y&quot; onmouseover=alert(1) x=&quot;&lt;img src=x&gt;.txt"'
            in body)


# ── T15 · 2차 판 독립 리뷰 수리(2026-09-07) ───────────────────────────────
#
# 2차 판(스트림)에 대한 머지 전 독립 리뷰가 낸 Critical 1 · Important 5. 여기 그물은
# **그 결함 자리**에 건다 — 스트림의 값이 대부분 JS 에 있어 pytest 가 문자열로만 재는
# 자리는 라이브 게이트(`tests/live/livediff.mjs`)와 짝을 이룬다(그 짝을 각 docstring 에
# 적어 둔다 — 문자열 검사만 믿으면 뮤테이션이 그대로 통과한다).

def test_the_swap_restore_only_carries_sections_the_person_opened():
    """**Critical — 되살릴 집합이 스왑마다 커졌다.** `pre()` 가 DOM 에서 펴진 절을
    전부 모으면 거기엔 **직전 `post()` 가 되살린 것**이 들어 있다. 서버가 예산 안에서
    펴는 집합은 그대로인데 되살릴 집합만 자라니, 그 차이만큼 `?sec=1` 이 매 스왑
    새로 나간다(리뷰어 재현: 스텝 5 에 14건 · 8 에 29건 · 11 에 44건, 천장은
    `LIST_MAX`). 조각 한 건이 `.claude` 에서 CPU 480ms 다.

    브라우저 검증은 라이브 게이트 [14] 가 한다(배지를 눌러도 `?sec=1` 이 안 나가고,
    사람이 편 절 하나만 되살아난다)."""
    js = livediff.STREAM_JS
    assert "pre:function(){if(!box())return;S.prev={sig:sigmap(),open:mine()};}" in js
    assert "function mine(){\n    return all('.lvsec[data-lvopen]')" in js
    assert "open:opened()" not in js, "서버가 편 절까지 되살리면 그 집합이 다시 자란다"
    # 표는 **사람이 여는 자리**에서만 붙는다 — 접힌 절 펴기와 「전문 보기」 둘
    assert "stamp(n);marks();count();return n;});" in js
    assert "fetchSec(sec,sec.dataset.lvfull).then(function(n){stamp(n);marks();toHead(n);});" in js
    assert "n.setAttribute('data-lvopen','1')" in js
    # 「펼친 N / M」 셈은 전수 그대로다(사람이 편 것만 세면 그 숫자가 거짓말이 된다)
    assert "function opened(){" in js and "pos(T.op+o+T.sep+n);" in js


def test_section_fragments_share_one_walk_within_the_ttl(wt, monkeypatch):
    """**Critical 의 서버 쪽 절반.** 절 조각은 요청마다 변경 집합을 처음부터 다시
    세웠다(실측 CPU: EdgeSquare 131ms · `.claude` 480ms). 복원 요청은 **동시에**
    몰리므로 그 값이 그대로 곱해진다."""
    calls = []
    real = livediff.changes
    monkeypatch.setattr(livediff, "changes",
                        lambda w, v: (calls.append(v), real(w, v))[1])
    livediff._changes_cache.clear()
    h("/live/feat-wt/f/doc/r.md", {"sec": ["1"]})
    assert len(calls) == 1
    h("/live/feat-wt/f/new.txt", {"sec": ["1"]})
    assert len(calls) == 1, "TTL 안인데 또 훑었다"
    livediff._changes_cache.clear()
    h("/live/feat-wt/f/new.txt", {"sec": ["1"]})
    assert len(calls) == 2, "무효화 뒤에도 안 돌면 캐시가 영구다"


def test_the_changes_memo_never_hands_out_its_own_object(wt):
    """`probe_all_cached` 가 사본을 내는 그 이유(목록 지문 어긋남)를 여기서 되풀이하지
    않는다 — 다만 이쪽 재료는 **가변 dataclass** 라 얕은 사본으로는 부족하다."""
    livediff._changes_cache.clear()
    w = livediff.resolve("feat-wt")
    a = livediff.changes_cached(w, livediff.VIEW_ALL)
    b = livediff.changes_cached(w, livediff.VIEW_ALL)
    assert a is not b and a.by_path is not b.by_path and a.rows is not b.rows
    assert a.by_path["doc/r.md"] is not b.by_path["doc/r.md"]
    # 원본의 성질 하나 — `rows` 는 `by_path` 의 **그** 객체를 가리킨다
    assert a.rows[0] is a.by_path[a.rows[0].path]
    a.by_path["doc/r.md"].code = "X"
    a.rows.clear()
    a.status_paths.clear()
    c = livediff.changes_cached(w, livediff.VIEW_ALL)
    assert c.by_path["doc/r.md"].code == "M" and c.rows and c.status_paths


def test_a_file_that_arrives_after_the_memo_still_opens(wt):
    """**메모가 허용목록 판정을 낡게 만들면 안 된다.** 방금 들어온 파일을 「못 폈다」로
    돌려주면 눌러도 아무 일이 안 나는 손잡이가 된다 — 없다고 말하기 전에 한 번 더 센다."""
    repo, work = wt
    livediff._changes_cache.clear()
    h("/live/feat-wt/f/doc/r.md", {"sec": ["1"]})           # 메모를 채운다
    (work / "just_now.txt").write_text("방금 만든 파일\n")
    r = h("/live/feat-wt/f/just_now.txt", {"sec": ["1"]})
    assert r.code == 200 and "이 절을 못 폈다" not in r.body
    assert 'data-lvpath="just_now.txt"' in r.body
    # 집합에 정말 없는 경로는 그대로 막힌다(다시 세도 fail-closed 다)
    assert "이 절을 못 폈다" in h("/live/feat-wt/f/src/keep.py", {"sec": ["1"]}).body


def test_the_memo_does_not_reach_the_advertised_fingerprint(wt):
    """**메모를 지문 쌍까지 넓히지 마라.** 조각이 광고하는 값과 `/v` 가 서로 다른
    나이의 집합을 보면 서 있는 화면을 매 주기 통째로 다시 받는다 — 이 모듈이 이미
    두 번 겪은 계열이다(`file_fp`·`index_fingerprint`)."""
    repo, work = wt
    livediff._changes_cache.clear()
    h("/live/feat-wt/f/doc/r.md", {"sec": ["1"]})           # 메모를 채운다
    (work / "after_memo.txt").write_text("메모 뒤에 생긴 파일\n")
    adv = re.search(r'data-lvfp="([^"]*)"', h("/live/feat-wt", {"frag": ["1"]}).body)
    assert adv, "조각에 광고 지문이 없다"
    assert adv.group(1) == json.loads(h("/live/feat-wt/v").body)["fp"]


def test_the_stream_screen_polls_slower_than_a_single_file(wt):
    """**Important 3.** 2차에서 조각 한 장이 워크트리의 diff 를 통째로 뜨게 됐는데
    주기는 파일 화면과 같은 2초였다. 실측(CPU · git 자식 포함): 조각 한 장이
    `.claude` 1,476ms · webtop-copy-feature 479ms — 2초면 탭 하나가 코어의 98% 다."""
    assert livediff.POLL_MS_STREAM >= 4000
    assert livediff.POLL_MS_STREAM > livediff.POLL_MS_DETAIL
    assert f'data-lvpoll="{livediff.POLL_MS_STREAM}"' in h("/live/feat-wt").body
    # 파일 화면은 자기 파일 하나만 본다 — 그대로 2초다
    assert (f'data-lvpoll="{livediff.POLL_MS_DETAIL}"'
            in h("/live/feat-wt/f/doc/r.md").body)


def test_the_worktree_screen_walks_the_change_set_once(wt, monkeypatch):
    """같은 요청이 같은 집합을 두 번 세우면 그만큼이 순수 낭비다 — 실측 `.claude`
    조각 1,476ms 중 480ms 가 지문 자리의 중복이었다."""
    calls = []
    real = livediff.changes
    monkeypatch.setattr(livediff, "changes",
                        lambda w, v: (calls.append(v), real(w, v))[1])
    h("/live/feat-wt", {"frag": ["1"]})
    assert len(calls) == 1, calls


def test_a_zero_change_screen_becomes_a_stream_without_a_reload(wt):
    """**Important 1 — 이 화면이 존재하는 그 순간이 바로 0건 상태다.** 세션이 커밋한
    직후 `?view=wt` 는 0건이고(모듈 docstring 이 실측한 상태), 곧 첫 파일이 쓰이면
    스트림이 스왑으로 들어온다. 조각엔 `<script>` 가 없고 있어도 `template.innerHTML`
    은 실행하지 않으므로, 스크립트가 첫 화면에서 물러났으면 그 화면은 영영 죽는다."""
    repo, work = wt
    _g(work, "add", "-A")
    _g(work, "commit", "-q", "-m", "세션이 방금 커밋했다")
    body = h("/live/feat-wt", {"view": ["wt"]}).body          # [상태 1] 0건 화면
    assert "미커밋 변경이 없다" in body                        # 보기별 빈 상태 문구(#760 G5-12)
    assert 'data-lvstream="1"' not in body
    assert livediff.STREAM_JS in body
    assert 'id="lvbadge"' not in body                          # 바도 아직 없다
    (work / "first.txt").write_text("세션이 첫 파일을 썼다\n")
    frag = h("/live/feat-wt", {"view": ["wt"], "frag": ["1"]}).body   # [상태 2] 스트림
    assert 'data-lvstream="1"' in frag
    assert "<script" not in frag, "조각은 스크립트를 싣지 않는다 — 실행되지도 않는다"
    for handle in ('id="lvprev"', 'id="lvnext"', 'id="lvunit"', 'id="lvbadge"',
                   'id="lvunfocus"', 'id="lvfoll"'):
        assert handle in frag, handle
    assert 'data-lvpath="first.txt"' in frag


def test_the_badge_leaves_focus_and_unfocus_restores_follow():
    """**Important 2 — 눌러도 아무것도 안 오는 손잡이.** `want()` 는 집중 중엔 언제나
    false 라, 배지가 따라가기만 켜면 60ms 뒤 다시 false 가 되고 배지가 되돌아온다.
    따라잡기는 곧 집중에서 나오는 것이다. 같은 계열로 `scrollY=0` 에서 집중을 나가면
    scroll 이벤트가 안 나 화면이 「따라가기 멈춤」에 영영 앉아 있었다."""
    js = livediff.STREAM_JS
    assert "e.preventDefault();unfocus();setFollow(true);S.seen='';" in js
    assert "if(scrollY<40)setFollow(true);\n    marks();count();\n  }" in js
    # 집중 중엔 스왑이 없다는 성질은 그대로다(그게 배지가 뜨는 이유다)
    assert "if(S.follow&&!S.focus)return true;" in js


def test_the_unit_chip_is_redrawn_after_a_swap():
    """**Important 5.** 서버는 언제나 「단위: 파일」을 그린다 — `post()` 가 칩을 다시
    그리지 않으면 `n` 을 눌러 변경 단위로 바꿔 둔 사람의 화면에서 **칩과 동작이
    갈린다**(칩은 파일이라 적혀 있는데 `◀ ▶` 는 변경으로 움직인다)."""
    assert "단위: 파일" in livediff._stream_bar()
    assert "setUnit(S.unit);count();" in livediff.STREAM_JS


def test_the_more_line_never_promises_what_the_full_view_cannot_show(wt, monkeypatch):
    """**Important 4 — 「전문 보기 — N줄 더」가 못 내주는 수를 광고했다.** 기본값
    (파일당 300 · 하드 상한 600)에서 2,000줄짜리 파일이 「3,701줄 더」라 적고 눌러야
    300줄만 나왔다 — `rest` 가 `DIFF_MAX_LINES` 를 안 봤다. 600줄 넘는 diff 는 이
    저장소에서 흔하다(이 판의 `livediff.py` 가 그렇다)."""
    repo, work = wt
    monkeypatch.setattr(livediff, "DIFF_MAX_LINES", 20)
    monkeypatch.setattr(livediff, "STREAM_PER_FILE", 5)
    (work / "src/a.py").write_text("".join(f"line {i}\n" for i in range(200)))
    one = h("/live/feat-wt/f/src/a.py", {"sec": ["1"]}).body
    full = h("/live/feat-wt/f/src/a.py", {"sec": ["1"], "full": ["1"]}).body
    assert _diff_rows(one) == 5 and _diff_rows(full) == 20
    rest = int(re.search(r"전문 보기 — ([\d,]+)줄 더", one).group(1).replace(",", ""))
    assert rest == _diff_rows(full) - _diff_rows(one) == 15
    # 그 뒤가 더 있으면 **그 사실을 말한다** — raw 로만 볼 수 있다
    m = re.search(r"그 뒤 ([\d,]+)줄은 raw 로만", one)
    assert m, one[-300:]
    assert int(m.group(1).replace(",", "")) > 0
    assert "20줄에서 잘랐다" in full and "raw 로 전체" in full


# ── `p` 의 임자(이슈 #20110) ─────────────────────────────────────────────────

def test_worktree_page_shows_no_screen_send_key(wt):
    """변경 스트림 화면에서 `p` 는 「이전 변경」이다 — 머리 툴팁·빠른 액션이 화면 보내기 키로 적지 않는다. 아직 비어 있어도 스왑으로
    스트림이 들어오므로 같다. 목록과 파일 화면의 `p` 는 화면 보내기 그대로다."""
    for path, q, own in (("/live/feat-wt", {}, True), ("/live/feat-wt", {"view": ["wt"]}, True), ("/live", {}, False), ("/live/feat-wt/f/src/a.py", {}, False)):
        body = h(path, q).body
        send = re.search(r'<button type="button" class="topsend[^>]*>', body).group(0)
        # 툴팁은 늘 한 이름이고 `p` 글쇠는 툴팁 끝 상자가 `data-nokey` 를 보고 싣는다(이슈 #20278 판단 29)
        assert ("data-nokey" in send) is own and 'title="화면 보내기"' in send and "(p)" not in send, path
        assert ("<kbd>p</kbd>" in body.split("빠른 액션</span>", 1)[1].split("fabsep", 1)[0]) is not own, path


def test_lost_page_shows_no_screen_send_key(wt):
    """「이 갈래엔 지금 없다」 쪽도 폴링으로 스트림이 들어올 수 있다 — `p` 를 화면 보내기 키로 적지 않는다."""
    r = h("/live/feat-wt/f/src/keep.py", {})
    assert "이 갈래엔 지금 없다" in r.body
    send = re.search(r'<button type="button" class="topsend[^>]*>', r.body).group(0)
    assert "data-nokey" in send and "(p)" not in send


_KEY_SCENE = r"""
S.stream = async () => {
  const x = await start({ url: '/live/feat-wt' }), { page } = x, r = {}, st = () => page.evaluate(() => [document.getElementById('lvunit').textContent, document.getElementById('lvpos').textContent]), reset = () => page.keyboard.press('j');
  for (const [n, k] of [['n', { key: 'n', code: 'KeyN' }], ['nko', { key: 'ㅜ', code: 'KeyN' }], ['p', { key: 'p', code: 'KeyP' }], ['pko', { key: 'ㅔ', code: 'KeyP' }], ['pcaps', { key: 'P', code: 'KeyP' }], ['pshift', { key: 'P', code: 'KeyP', shiftKey: true }]]) {
    await reset(); const took = await key(page, k); r[n] = [took, (await st())[0]]; }
  await sleep(400); r.none = [await shots(page), await page.evaluate(() => wdScreenSend.isOpen())];
  await page.keyboard.press('?'); await page.waitForSelector('dialog.keyhelp[open]'); r.help = await page.evaluate(() => [...document.querySelectorAll('dialog.keyhelp p')].map((e) => e.textContent).filter((t) => /화면 (보내기|마킹)/.test(t)).length); await page.keyboard.press('Escape'); await sleep(100);
  r.keyFor = await page.evaluate(() => _keyActs.keyFor(document.querySelector('.topsend')));
  await x.hit('.topsend'); await x.ready(); r.button = [await shots(page), await page.$$eval('.ss-mode kbd', (l) => l.map((e) => e.textContent))]; await page.keyboard.press('Escape'); await sleep(400);
  await x.hit('.fabmain'); await sleep(250); await x.hit('.fabact[data-ss-open]'); await x.ready(); r.dial = await shots(page); await page.keyboard.press('Escape'); await sleep(400);
  await page.keyboard.press('m'); r.mark = await page.evaluate(() => [wdMark.on(), _keyActs.keyFor(document.querySelector('.topsend')).key]); return { ...r, x };
};
"""


def test_stream_page_keeps_p_for_the_previous_change(wt, tmp_path, monkeypatch):
    """진짜 스트림 화면 — 한글 자판(ㅔ·ㅜ)과 Caps Lock 에서도 변경 사이를 옮기고 화면 보내기 창은 안 열린다. 단추와 빠른 액션은 연다."""
    from test_decpanel_js import PW
    from test_screensend_entry import _WRAP
    from test_screensend_js import run_scene, write_payload
    if not os.path.isdir(PW):
        pytest.skip("Playwright 없음")
    d = tmp_path / "ss"
    d.mkdir()
    r = run_scene((write_payload(d, monkeypatch, lambda: h("/live/feat-wt").body, _WRAP + _KEY_SCENE), d / "p.json"))("stream")
    for k in ("n", "nko", "p", "pko", "pcaps"):
        assert r[k] == [True, "단위: 변경"], k
    assert r["pshift"] == [False, "단위: 파일"]
    assert r["none"] == [0, False] and r["help"] == 1 and r["keyFor"] is None      # 도움말에는 화면 마킹 줄만
    assert r["button"] == [1, ["m"]] and r["dial"] == 2 and r["mark"] == [True, "m"]
