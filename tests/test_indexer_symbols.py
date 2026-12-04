"""본문 색인기의 symbols 원천(이슈 #1382 T4, 결정 10의 `git archive` 원천 — 결정 이력 31) — edge 저장소의
develop SHA 를 직접 읽어 `git archive <sha>` 의 심볼 파일 종류만 `SEARCH_DIR` 안 임시 트리로 풀고 심볼 색인을
`SEARCH_DIR/symbols/<sha>.symbols` 로 짓는다. 저장소·워크트리에는 아무것도 쓰지 않는다.

계획 `plans/2026-10-30-search-v2-p1-1382.md` T4·결정 10, 설계 8절 1단계 행·4.6 코드 줄(「머지 뒤 60초 안에」)."""
import json
import os
import sqlite3
import subprocess

import pytest

import config
import indexer
import symbols
import textindex
from helpers import sync_index


def _git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _commit(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def wt(tmp_path, monkeypatch):
    """edge 저장소 대역(develop 자리는 main). latest-develop 워크트리는 일부러 없다 — 원천이 워크트리에 매이지
    않는다(워크트리 갱신 타이머의 지연이 머지 → 심볼 60초를 넘겼다, 결정 이력 31)."""
    repo = tmp_path / "edge"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "t")
    _commit(repo, "Foo.java", "class Foo { }\n")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(repo))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "main")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(tmp_path / "no-such-worktree"))
    return repo


def _symfiles():
    try:
        return sorted(os.listdir(textindex.symbols_dir()))
    except FileNotFoundError:
        return []


def _state():
    conn = sqlite3.connect(textindex.db_path())
    conn.row_factory = sqlite3.Row
    try:
        return {r["name"]: dict(r) for r in conn.execute("SELECT * FROM source_state")}
    finally:
        conn.close()


def _note():
    return json.loads(_state()["symbols"]["note"])


def _tree(root):
    """워크트리의 모든 파일(`.git` 안 포함) → (크기, mtime_ns)."""
    out = {}
    for cur, _dirs, files in os.walk(root):
        for name in files:
            p = os.path.join(cur, name)
            st = os.stat(p)
            out[os.path.relpath(p, root)] = (st.st_size, st.st_mtime_ns)
    return out


def _sync():
    res = sync_index(["symbols"])
    assert res["sources"]["symbols"]["error"] is None, res
    return res


def test_symbols_source_runs_in_both_modes_every_15s(monkeypatch):
    src = {s.name: s for s in indexer.sources()}["symbols"]
    assert (src.kinds, src.interval_sec, src.personal_only) == ((), 15, False)
    # 이름 색인(#1409)만 그 뒤다 — 그 원천이 이 회차에 지은 심볼 파일을 같은 회차에 읽는다
    assert [s.name for s in indexer.sources()][-2:] == ["symbols", "names"]
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert "symbols" in [s.name for s in indexer.sources()]


def test_symbols_are_built_from_develop_without_a_worktree_and_write_nothing_there(wt):
    head = _git(wt, "rev-parse", "main")
    before = _tree(wt)
    _sync()
    assert _tree(wt) == before                       # 저장소에는 아무것도 안 썼다(.git 안도)
    assert _symfiles() == [head + indexer.SYMBOLS_SUFFIX]
    ix = symbols.load(os.path.join(textindex.symbols_dir(), head + indexer.SYMBOLS_SUFFIX))
    assert [h.name for h in ix.find("Foo")] == ["Foo"]
    assert oct(os.stat(textindex.symbols_dir()).st_mode & 0o777) == "0o700"
    # 임시 트리는 짓고 나면 지운다
    assert [n for n in os.listdir(config.SEARCH_DIR) if n.startswith(".sym")] == []


def test_symbols_follow_develop_not_the_checked_out_head(wt):
    """원천은 develop 의 SHA 다 — 저장소에서 체크아웃한 것(워크트리 HEAD)이 뒤처져 있어도 develop 으로 짓는다."""
    c1 = _git(wt, "rev-parse", "HEAD")
    _git(wt, "checkout", "-q", "-b", "side")
    _git(wt, "checkout", "-q", "main")
    c2 = _commit(wt, "Bar.java", "class Bar { }\n")
    _git(wt, "checkout", "-q", "side")               # 체크아웃은 c1 에 머문다
    assert _git(wt, "rev-parse", "HEAD") == c1
    _sync()
    assert _symfiles() == [c2 + indexer.SYMBOLS_SUFFIX]
    ix = symbols.load(os.path.join(textindex.symbols_dir(), c2 + indexer.SYMBOLS_SUFFIX))
    assert [h.name for h in ix.find("Bar")] == ["Bar"]


def test_archive_holds_only_the_file_types_symbols_reads(wt, monkeypatch):
    """`symbols.build` 가 읽는 종류(java·js·py·xml)만 푼다 — 그 밖의 파일은 임시 트리에 없다."""
    _commit(wt, "app.js", "function hello() {}\n")
    _commit(wt, "big.png", "not really a png\n")
    _commit(wt, "notes.md", "# notes\n")
    os.makedirs(wt / "deep" / "er")
    _commit(wt, "deep/er/Screen.xml", '<w2:x xmlns:w2="x" id="screenOne"/>\n')
    seen = []
    real = symbols.build

    def spy(root, out=None):
        for cur, _d, files in os.walk(root):
            seen.extend(os.path.relpath(os.path.join(cur, f), root) for f in files)
        return real(root, out=out)
    monkeypatch.setattr(symbols, "build", spy)
    _sync()
    assert sorted(seen) == ["Foo.java", "app.js", "deep/er/Screen.xml"]


def test_symbols_rebuilt_only_when_develop_changes(wt, monkeypatch):
    built = []
    real = symbols.build
    monkeypatch.setattr(symbols, "build", lambda root, out=None: built.append(root) or real(root, out=out))
    c1 = _git(wt, "rev-parse", "HEAD")
    _sync()
    _sync()
    assert len(built) == 1
    n1 = _note()
    assert (n1["head"], n1["develop"]) == (c1, c1)
    assert n1["built"] and n1["develop_seen"] and isinstance(n1["ms"], (int, float))
    c2 = _commit(wt, "Bar.java", "class Bar { }\n")
    _sync()
    assert len(built) == 2
    assert _symfiles() == sorted([c1 + indexer.SYMBOLS_SUFFIX, c2 + indexer.SYMBOLS_SUFFIX])
    n2 = _note()
    assert (n2["head"], n2["develop"]) == (c2, c2)
    _sync()
    assert len(built) == 2
    assert _note()["develop_seen"] == n2["develop_seen"]          # 같은 develop 은 처음 본 시각을 지킨다


def test_old_symbol_files_are_pruned_to_two(wt):
    shas = [_git(wt, "rev-parse", "HEAD")]
    _sync()
    for i in range(3):
        shas.append(_commit(wt, f"N{i}.java", f"class N{i} {{ }}\n"))
        _sync()
    assert _symfiles() == sorted(s + indexer.SYMBOLS_SUFFIX for s in shas[-2:])


def test_failed_build_leaves_no_temp_file_and_records_the_error(wt, monkeypatch):
    def boom(root, out=None):
        with open(out, "w") as f:
            f.write("반쯤")
        raise symbols.SymbolsError("rg 터짐")
    monkeypatch.setattr(symbols, "build", boom)
    res = sync_index(["symbols"])
    assert "rg 터짐" in res["sources"]["symbols"]["error"]
    assert _symfiles() == []
    assert [n for n in os.listdir(config.SEARCH_DIR) if n.startswith(".sym")] == []


def test_missing_develop_is_an_error_not_a_crash(wt, monkeypatch):
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "no-such-branch")
    res = sync_index()
    assert "develop" in res["sources"]["symbols"]["error"]
    assert {"tracker", "reports", "symbols"} <= set(res["sources"])
    assert _symfiles() == []


def test_archive_globs_cover_every_file_type_symbols_reads():
    """`symbols` 의 레인이 새 종류를 읽게 되면 원천이 그 종류도 풀어야 한다."""
    import re as _re
    src = open(symbols.__file__, encoding="utf-8").read()
    used = {g for g, _p, _k in symbols._LANES} | set(_re.findall(r'_rg(?:_files)?\(root, "(\*\.\w+)"', src))
    assert used and used <= set(indexer.SYMBOL_GLOBS)
