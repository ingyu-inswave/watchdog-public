"""이름 원천(이슈 #1409 T4) — 색인기의 `names` 원천이 원천마다 항목을 만들고 `NameIndex` 를 짓고 내건다.

계획 `plans/2026-11-02-search-v2-p2-1409.md` 결정 1·2·8·15, T4. 설계 4.2(말뭉치), 4.7(팀 범위·보존), 9.2(검색 경로는
짓지 않는다), 9.3(팀 범위의 이름 몫·보존 기간). 말뭉치는 작은 대역 저장소·자리·tracker 로 만든다(라이브 자료 없음).

`corpus()` 는 T5 의 수용 시험(`test_name_accept.py`)도 같이 쓴다.
"""
import json
import os
import sqlite3
import subprocess
import time

import pytest

import config
import indexer
import nameindex
import namesrc
import searchrecent
import textindex
import tracker
from helpers import sync_index

CONFIGKEY = "webapp-manager/src/main/java/com/inswave/edgesquare/config/ConfigKey.java"
CONFIGKEY_LINE = 6
DDL = "webapp-manager/src/main/resources/db/ddl/postgreSQL/DDL_manager.sql"
DDL_LINE = 4
SMSC = "webapp-manager/src/main/java/com/inswave/edgesquare/StartManagerSpringConfig.java"
MP4 = b"\x00\x01kit-roundtrip-video" * 50


def _git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


def _repo(path, files, branch):
    path.mkdir(parents=True)
    _git(path, "init", "-q", "-b", branch)
    _git(path, "config", "user.email", "t@example.com")
    _git(path, "config", "user.name", "t")
    for rel, body in files.items():
        p = path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(body if isinstance(body, bytes) else body.encode("utf-8"))
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", "init")
    return _git(path, "rev-parse", "HEAD")


def _java(name, body=""):
    return f"package com.inswave.edgesquare;\n\npublic class {name} {{\n{body}}}\n"


EDGE_FILES = {
    CONFIGKEY: ("package com.inswave.edgesquare.config;\n\npublic enum ConfigKey {\n"
                "    SSE_ECHO(\n        \"x\",\n"
                "        \"edgesquare.common.session.sse.echo.interval\", EnumSet.of(ConfigSource.PREFERENCE),\n"
                "        \"edgesquare.common.only.in.configkey\", EnumSet.of(ConfigSource.PREFERENCE));\n}\n"),
    "webapp-manager/src/main/resources/application.yml": (
        "# 서버\nserver:\n  port: 8081\n  servlet:\n    context-path: /esq\n"
        "edgesquare:\n  common:\n    session:\n      sse:\n        echo:\n          interval: 30\n"
        "  banner: |\n    not: a key\n"),
    "webapp-manager/src/main/resources/application-search.yml": "search:\n  places:\n    - a\n  depth: 3\n",
    "webapp-manager/src/main/resources/config/SiteA/application.yml": "site_a:\n  only: 1\n",
    DDL: "-- 관리\n\n\nCREATE TABLE emg_ts_help_content (\n  id INT\n);\ncreate table IF NOT EXISTS emg_lower (id INT);\n",
    "webapp-manager/src/main/resources/db/ddl/db2/DDL_manager.sql": "CREATE TABLE db2_only_table (id INT);\n",
    "webapp-manager/src/main/resources/config/SiteA/DDL/DDL_manager.sql": "CREATE TABLE site_a_only_table (id INT);\n",
    SMSC: _java("StartManagerSpringConfig", "".join(f"    // {i}\n" for i in range(45))),
    "webapp-manager/src/main/java/com/inswave/edgesquare/ClusterSseEmitterService.java":
        _java("ClusterSseEmitterService", "    public void clearSession() {\n    }\n"),
    "webapp-manager/src/main/java/com/inswave/edgesquare/EdgeLogController.java": _java("EdgeLogController"),
    "webapp-manager/src/main/java/com/inswave/edgesquare/CacheStoreMapEntry.java": _java("CacheStoreMapEntry"),
    "docs/triage-sheet-2026-09-21.md": "# triage\n",
    "docs/triage-sheet-2026-09-21-notes.md": "# notes\n",
    "evidence/2026-10-06-180207/summary.json": "{}\n",
    "evidence/2026-10-07-000000/summary.json": "{\"x\": 1}\n",
    "tools/dev/devtool.sh": "echo dev\n",
    "tools/dev/README.md": "dev\n",
    "dev-notes.txt": "dev\n",
}

CLAUDE_FILES = {
    "tools/harvest/harvest.py": "import os\n\n\ndef harvest_names(x):\n    return x\n\n\nclass Harvester:\n    pass\n",
    "projects/-home/abc123.jsonl": "{}\n",
    ".local/evolving-ui-backups/2026-10-01/kit-roundtrip.mp4": MP4,
    "skills/.trash/old.py": "def trashed_def():\n    pass\n",
    "notes/dev-handoff.md": "dev\n",
}


@pytest.fixture
def corpus(tmp_path, monkeypatch):
    """대역 말뭉치 — edge(develop 자리는 `develop`)·claude-home(main) 저장소, 밖 자리 셋, tracker 이슈 넷.
    `sync_index(["symbols", "names"])` 한 번이면 이름 색인이 내걸린다."""
    edge = tmp_path / "edge"
    _repo(edge, EDGE_FILES, "develop")
    claude = tmp_path / "claude"
    _repo(claude, CLAUDE_FILES, "main")
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "path", str(edge))
    monkeypatch.setitem(config.MERGE_REPOS["edge"], "base", "develop")
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "path", str(claude))
    monkeypatch.setitem(config.MERGE_REPOS["claude"], "base", "main")
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(tmp_path / "no-such-worktree"))

    dl = tmp_path / "home" / "Downloads"
    docs = tmp_path / "home" / "Documents"
    wd = tmp_path / "home" / ".watchdog"
    for d in (dl, docs, wd):
        d.mkdir(parents=True)
    (dl / "EdgeSquare-project-servers-20261006.xlsx").write_bytes(b"PK\x03\x04xlsx")
    (dl / "kit-roundtrip.mp4").write_bytes(MP4)
    (docs / "kit-roundtrip.mp4").write_bytes(MP4)
    (docs / "proj").mkdir()
    (docs / "proj" / "kit-roundtrip.mp4").write_bytes(MP4)
    (docs / "tone-arch.png").write_bytes(b"\x89PNG")
    for skip in ("node_modules", "jobs", ".worktrees", "code-cache", "talk", "backup", "build", "spk-venv"):
        (docs / skip).mkdir()
        (docs / skip / f"hidden-in-{skip}.txt").write_text("x", encoding="utf-8")
    (docs / ".cache" / "session-proof").mkdir(parents=True)
    (docs / ".cache" / "session-proof" / "proof-shot.png").write_bytes(b"x")
    (docs / ".cache" / "kept-cache.txt").write_text("x", encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret-outside.txt").write_text("x", encoding="utf-8")
    os.symlink(outside, docs / "linked-dir")
    os.symlink(outside / "secret-outside.txt", docs / "linked-file.txt")
    (wd / "memo.md").write_text("x", encoding="utf-8")
    monkeypatch.setattr(config, "SEARCH_PLACES",
                        {"downloads": str(dl), "documents": str(docs), "watchdog": str(wd)})

    c = tracker.connect()
    try:
        ids = {
            "합격선": tracker.create(c, "이번 판 합격선 정하기", size="M"),
            "done": tracker.create(c, "끝난 이슈 제목", size="S"),
            "archived": tracker.create(c, "보관 중인 이슈 제목", size="S"),
            "plain": tracker.create(c, "배치 트리거 붙이기", size="S"),
        }
        c.execute("UPDATE issue SET state='done' WHERE id=?", (ids["done"],))
        c.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (ids["archived"],))
        c.commit()
    finally:
        c.close()
    return {"edge": edge, "claude": claude, "dl": dl, "docs": docs, "wd": wd, "ids": ids,
            "develop": _git(edge, "rev-parse", "develop"), "head": _git(claude, "rev-parse", "HEAD")}


def build_names():
    """심볼 원천(심볼 파일)과 이름 원천을 한 회차 돌린다 → 내건 색인."""
    res = sync_index(["symbols", "names"])
    assert res["sources"]["names"]["error"] is None, res
    ix = nameindex.current()
    assert ix is not None
    return ix


def _items(ix, prefix=""):
    return {it.key: it for it in ix.items if it.key.startswith(prefix)}


def _note():
    conn = sqlite3.connect(textindex.db_path())
    try:
        row = conn.execute("SELECT note FROM source_state WHERE name='names'").fetchone()
    finally:
        conn.close()
    return json.loads(row[0])


# ── 원천별 항목 ────────────────────────────────────────────────────────────────

def test_edge_files_from_ls_tree(corpus):
    ix = build_names()
    files = _items(ix, "f:edge:")
    assert set(files) == {f"f:edge:{p}" for p in EDGE_FILES}
    it = files[f"f:edge:{SMSC}"]
    assert it.kind == "file" and it.name == "StartManagerSpringConfig.java" and it.path == SMSC
    assert it.size == len(EDGE_FILES[SMSC].encode("utf-8"))           # 사본 묶음의 원본이 되려면 크기가 있다
    assert it.href == f"/code/edge/develop/blob/{SMSC}"
    assert it.place == ""


def test_claude_home_files_personal_only(corpus, monkeypatch):
    ix = build_names()
    files = _items(ix, "f:claude:")
    assert "f:claude:tools/harvest/harvest.py" in files
    assert not any(k.startswith("f:claude:projects/") for k in files)    # 세션 전사는 이름 색인에 없다
    bak = files["f:claude:.local/evolving-ui-backups/2026-10-01/kit-roundtrip.mp4"]
    assert bak.place == namesrc.COPY_PLACE and bak.size == len(MP4)      # 백업은 「사본까지」 자리
    assert files["f:claude:tools/harvest/harvest.py"].href == "/code/claude/main/blob/tools/harvest/harvest.py"
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    sync_index(["names"])
    assert not _items(nameindex.current(), "f:claude:")


def test_outside_places_walk_excludes_and_caps(corpus, monkeypatch):
    ix = build_names()
    x = _items(ix, "x:")
    names = {it.name for it in x.values()}
    assert {"EdgeSquare-project-servers-20261006.xlsx", "kit-roundtrip.mp4", "tone-arch.png", "memo.md",
            "kept-cache.txt"} <= names
    assert not any(n.startswith("hidden-in-") for n in names), names     # jobs·.worktrees·node_modules 등
    assert "proof-shot.png" not in names                                  # .cache/session-proof
    assert "secret-outside.txt" not in names and "linked-file.txt" not in names   # 링크는 안 따라간다
    it = x["x:downloads:EdgeSquare-project-servers-20261006.xlsx"]
    assert it.kind == "file" and it.place == "downloads" and it.size == 8
    assert it.href == "/f/downloads/EdgeSquare-project-servers-20261006.xlsx"
    assert x["x:documents:proj/kit-roundtrip.mp4"].href == "/f/documents/proj/kit-roundtrip.mp4"
    # 자리마다 상한 — 넘으면 그 자리 쪽지에 잘림
    monkeypatch.setattr(namesrc, "PLACE_CAP", 2)
    got, cut = namesrc.place_items(config.SEARCH_PLACES, cap=2)
    assert "documents" in cut and sum(1 for it in got if it.place == "documents") == 2


def test_outside_places_skip_compiled_artifacts(tmp_path):
    """밖 자리의 컴파일 산출물(`.class`·`.pyc` 등)은 이름으로 넣지 않는다 — 같은 이름의 소스는 남는다(#1409 결정 이력
    53, `~/Downloads` 에 푼 패치 묶음의 `.class` 가 `ClusterSse` 결과를 덮었다)."""
    d = tmp_path / "patch" / "com" / "x"
    d.mkdir(parents=True)
    for n in ("ClusterSseEmitterService.class", "ClusterSseEmitterService.java", "Mod.PYC", "a.o", "b.obj",
              "keep.jar", "report.xlsx"):
        (d / n).write_bytes(b"x")
    got, _cut = namesrc.walk_place("dl", str(tmp_path))
    assert sorted(it.name for it in got) == ["ClusterSseEmitterService.java", "keep.jar", "report.xlsx"]


def test_ddl_tables_postgres_only(corpus):
    ix = build_names()
    tables = _items(ix, "t:")
    assert set(tables) == {"t:emg_ts_help_content", "t:emg_lower"}      # db2·고객사 사본은 없다
    it = tables["t:emg_ts_help_content"]
    assert it.kind == "name" and it.sub == "table" and it.line == DDL_LINE
    assert it.href == f"/code/edge/develop/blob/{DDL}#L{DDL_LINE}"


def test_config_keys_from_yml_and_configkey(corpus):
    ix = build_names()
    keys = _items(ix, "k:")
    it = keys["k:edgesquare.common.session.sse.echo.interval"]
    # yml 에도 같은 키가 있지만 ConfigKey.java 의 선언 줄이 이긴다(B25)
    assert it.path == CONFIGKEY and it.line == CONFIGKEY_LINE
    assert it.href == f"/code/edge/develop/blob/{CONFIGKEY}#L{CONFIGKEY_LINE}"
    assert keys["k:server.port"].line == 3 and keys["k:server.servlet.context-path"].line == 5
    assert "k:edgesquare.common.only.in.configkey" in keys
    assert "k:search.depth" in keys and "k:edgesquare.banner" in keys
    assert not any("not" in k or k.startswith("k:kb") for k in keys), sorted(keys)   # 여러 줄 글·고객사 yml


def test_symbols_from_symbols_file_and_python_defs(corpus):
    ix = build_names()
    syms = _items(ix, "s:")
    smsc = [it for it in syms.values() if it.name == "StartManagerSpringConfig"]
    assert len(smsc) == 1 and smsc[0].sub == "T" and smsc[0].path == SMSC
    assert smsc[0].href == f"/code/edge/develop/blob/{SMSC}#L3"
    assert any(it.name == "clearSession" and it.sub == "M" for it in syms.values())
    defs = {it.name: it for it in syms.values() if it.key.startswith("s:claude:")}
    assert set(defs) == {"harvest_names", "Harvester"}                   # 휴지통(.trash)의 def 는 없다
    assert defs["harvest_names"].href == "/code/claude/main/blob/tools/harvest/harvest.py#L4"
    assert not [p for p in os.listdir(config.SEARCH_DIR) if p.startswith(namesrc.DEFS_TREE_PREFIX)]


def test_stale_symbol_file_is_used_with_its_sha(corpus):
    build_names()
    old = corpus["develop"]
    p = corpus["edge"] / "webapp-manager/src/main/java/com/inswave/edgesquare/NewThing.java"
    p.write_text(_java("NewThing"), encoding="utf-8")
    _git(corpus["edge"], "add", "-A")
    _git(corpus["edge"], "commit", "-q", "-m", "new")
    sync_index(["names"])                                  # 심볼 원천은 아직 안 돌았다 — 옛 파일로
    ix = nameindex.current()
    it = next(it for it in ix.items if it.name == "StartManagerSpringConfig" and it.kind == "name")
    assert it.href.startswith(f"/code/edge/{old}/blob/")
    assert ix.info["edge-symbols"]["ref"] == old
    assert "f:edge:webapp-manager/src/main/java/com/inswave/edgesquare/NewThing.java" in _items(ix)


def test_issue_titles_follow_palette_filter(corpus):
    ix = build_names()
    issues = _items(ix, "i:")
    ids = corpus["ids"]
    assert f"i:{ids['archived']}" not in issues                          # 보관 중 — 팔레트와 같은 절
    assert f"i:{ids['done']}" in issues                                   # 끝난 이슈는 제목으로 찾는다
    it = issues[f"i:{ids['합격선']}"]
    assert it.kind == "rec" and it.sub == "issue" and it.name == "이번 판 합격선 정하기"
    assert it.href == f"/issues/{ids['합격선']}" and it.loc.startswith(f"#{ids['합격선']}")


def test_screens_and_actions(corpus, monkeypatch):
    import hotkeys
    import ui
    ix = build_names()
    acts = _items(ix, "a:")
    want = {p for p, _l, _g in hotkeys.screens()} | {"/settings/menu"}   # 개인 모드는 고치기 화면 항목이 하나 더 선다. 설계 #1647 6.4 끝·판 3 Task 5
    assert {k[2:] for k in acts} == want
    p, label, group = hotkeys.screens()[0]
    assert acts[f"a:{p}"].name == label and acts[f"a:{p}"].href == p and acts[f"a:{p}"].kind == "act"
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    sync_index(["names"])
    team = {k[2:] for k in _items(nameindex.current(), "a:")}
    assert team == {p for p, _l, _g, _f in ui.fold_screens()}


def test_rebuild_only_changed_source(corpus, monkeypatch):
    build_names()
    calls = []
    real = namesrc._items
    monkeypatch.setattr(namesrc, "_items", lambda name, *a: calls.append(name) or real(name, *a))
    built = indexer._NAMES.built
    sync_index(["names"])
    # 버전이 그대로인 원천은 항목을 다시 만들지 않는다 — 화면은 늘 다시 읽고 견준다, 밖 자리는 60초 주기, 이슈는 tracker 에
    # 이슈 행 쓰기가 있을 때만(이슈 #2147)
    assert sorted(calls) == ["screens"]
    assert indexer._NAMES.built == built                                  # 항목이 같으면 다시 짓지 않는다
    c = tracker.connect()
    tracker.create(c, "새로 든 이슈 제목", size="S")
    c.close()
    calls.clear()
    sync_index(["names"])
    assert sorted(calls) == ["issues", "screens"] and indexer._NAMES.built == built + 1
    assert any(it.name == "새로 든 이슈 제목" for it in nameindex.current().items)
    (corpus["claude"] / "tools" / "new.py").write_text("def brand_new():\n    pass\n", encoding="utf-8")
    _git(corpus["claude"], "add", "-A")
    _git(corpus["claude"], "commit", "-q", "-m", "n")
    calls.clear()
    sync_index(["names"])
    assert sorted(calls) == ["claude-defs", "claude-files", "screens"]


WATCHDOG_FILES = {
    "bin/claude-test": "#!/bin/sh\n",
    "inbox.py": "def mark_it(x):\n    return x\n",
    "projects/-home/abc123.jsonl": "{}\n",
}


def test_personal_parts_follow_the_registry(corpus, monkeypatch):
    """이름 색인 갈래(`parts()`)는 등록 저장소 키에서 나온다 — `edge` 가 아닌 등록 키마다 `<키>-files`·`<키>-defs` 다.
    셋째 행(`watchdog`)을 등록하면 그 갈래가 생기고, 안 하면 없다(이슈 #2294 판 A 작업 3)."""
    base = [p for p in namesrc.parts() if p.endswith(("-files", "-defs"))]
    assert base == ["edge-files", "claude-files", "claude-defs"], base
    assert "watchdog-files" not in namesrc.parts()
    monkeypatch.setitem(config.MERGE_REPOS, "watchdog", {"path": str(corpus["claude"]), "base": "main"})
    got = [p for p in namesrc.parts() if p.endswith(("-files", "-defs"))]
    assert got == ["edge-files", "claude-files", "watchdog-files", "claude-defs", "watchdog-defs"], got
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert namesrc.parts() == namesrc.TEAM_PARTS                          # 팀은 등록 저장소가 늘어도 그대로


def test_registered_third_repo_files_and_defs_are_indexed(corpus, tmp_path, monkeypatch):
    """셋째 등록 저장소(`watchdog`)의 추적 파일·Python def 가 `claude` 와 같은 꼴(`f:<키>:`·`s:<키>:`)로 색인에 든다.
    그러지 않으면 전환 뒤 관제소 파일이 이름 검색에서 사라진다. 세션 전사 `projects/` 는 빠진다."""
    wd = tmp_path / "watchdog-main"
    _repo(wd, WATCHDOG_FILES, "main")
    monkeypatch.setitem(config.MERGE_REPOS, "watchdog", {"path": str(wd), "base": "main", "label": "watchdog"})
    ix = build_names()
    files = _items(ix, "f:watchdog:")
    assert set(files) == {"f:watchdog:bin/claude-test", "f:watchdog:inbox.py"}, set(files)
    assert files["f:watchdog:inbox.py"].sub == "watchdog"
    assert "/code/watchdog/main/blob/inbox.py" in files["f:watchdog:inbox.py"].href
    defs = _items(ix, "s:watchdog:")
    assert [it.name for it in defs.values()] == ["mark_it"], defs
    assert _items(ix, "f:claude:") and _items(ix, "s:claude:")             # 앞 저장소는 그대로


def test_failed_part_keeps_other_parts_and_its_old_items(corpus, monkeypatch):
    build_names()
    real = namesrc._items

    def boom(name, *a):
        if name == "issues":
            raise RuntimeError("tracker 잠김")
        return real(name, *a)

    monkeypatch.setattr(namesrc, "_items", boom)
    c = tracker.connect()
    tracker.create(c, "실패 회차를 부르는 쓰기", size="S")      # 이슈 행 쓰기가 있어야 이슈 갈래를 다시 읽는다(#2147)
    c.close()
    res = sync_index(["names"])
    assert res["sources"]["names"]["error"] is None
    assert _note()["parts"]["issues"]["error"].startswith("RuntimeError")
    assert _items(nameindex.current(), "i:")                              # 지난 항목이 남는다


def test_names_source_is_console_only(corpus, capsys):
    assert "names" in indexer.CONSOLE_ONLY
    assert indexer.main(["once"]) == 0
    assert nameindex.current() is None                                    # 1회 실행은 이름 색인을 안 짓는다
    assert indexer.main(["once", "--only", "names"]) == 2
    assert "names" in capsys.readouterr().err


def test_first_round_publishes_and_records_counts(corpus):
    ix = build_names()
    note = _note()
    assert note["items"] == len(ix) and note["built"] and note["build_ms"] is not None
    assert note["parts"]["edge-files"]["items"] == len(EDGE_FILES)
    assert ix.asof and isinstance(ix.info, dict)


# ── 9.3 팀 범위(이름 몫) ───────────────────────────────────────────────────────

def test_team_mode_registers_edge_and_team_items_only(corpus, monkeypatch):
    """9.3 팀 범위 — 팀 콘솔은 claude-home·관제소 자료·홈 폴더·저장소 밖 원천을 **등록하지 않는다**(걸러 내지 않는다):
    원천 표에 없고, 그 원천을 읽는 함수가 불리지도 않는다. 대비로 개인 모드는 같은 말뭉치에서 그것들을 낸다."""
    ix = build_names()
    heads = {k.split(":", 1)[0] for k in _items(ix)}
    assert {"f", "x", "s", "t", "k", "i", "a"} <= heads                  # 대비 — 개인 콘솔은 낸다
    assert _items(ix, "f:claude:") and _items(ix, "s:claude:")
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert namesrc.parts() == namesrc.TEAM_PARTS
    # 관제소 문서 제목은 핵심 종류라 팀 모드에도 싣는다(이슈 #2203, 문서 설계 6.4 — 팀 `/docs` 가 같은 문서를 보인다)
    assert namesrc.TEAM_PARTS == ("edge-files", "edge-symbols", "ddl", "config", "issues", "screens", "docs")
    assert not {"claude-files", "claude-defs", "places"} & set(namesrc.parts())
    touched = []
    for fn in ("place_items", "walk_place", "python_defs"):
        real = getattr(namesrc, fn)
        monkeypatch.setattr(namesrc, fn, lambda *a, _r=real, _n=fn, **kw: touched.append(_n) or _r(*a, **kw))
    real_ls = namesrc.ls_tree
    monkeypatch.setattr(namesrc, "ls_tree", lambda path, sha: touched.append(path) or real_ls(path, sha))
    monkeypatch.setattr(indexer, "_NAMES", namesrc.Memo())
    sync_index(["names"])
    team = nameindex.current()
    assert touched == [str(corpus["edge"])], touched                      # claude-home·자리는 읽지도 않는다
    keys = _items(team)
    assert not [k for k in keys if k.startswith(("f:claude:", "s:claude:", "x:"))]
    assert {k.split(":", 1)[0] for k in keys} == {"f", "s", "t", "k", "i", "a"}
    assert f"i:{corpus['ids']['archived']}" not in keys
    assert not {it.place for it in team.items} - {""}


# ── 보존 기간(계획 결정 8, 9.3) ─────────────────────────────────────────────────

def _open(user, key, at):
    searchrecent.record_open(user, {"key": key, "kind": "file", "title": key, "href": "/x"}, "q", now=at)


def test_retention_sweep_runs_daily(corpus, monkeypatch):
    """9.3 보존 기간의 주기 작업 몫 — 이름 원천의 회차 끝이 하루 한 번 `searchrecent.sweep` 을 부른다. 지운 시각은
    원천 쪽지(`swept`)에 남아 다음 회차들은 하루가 지날 때까지 건너뛴다."""
    now = time.time()
    _open(None, "f:edge:old", now - (searchrecent.OPEN_DAYS + 1) * searchrecent.DAY)
    _open(None, "f:edge:new", now)
    calls = []
    real = searchrecent.sweep
    monkeypatch.setattr(searchrecent, "sweep", lambda t: calls.append(t) or real(t))
    build_names()
    assert len(calls) == 1 and _note()["swept"] == calls[0]
    assert [r["key"] for r in searchrecent.recent(None, 10)] == ["f:edge:new"]
    sync_index(["names"])
    assert len(calls) == 1                                                # 같은 날 — 다시 안 돈다
    conn = sqlite3.connect(textindex.db_path())
    note = _note()
    note["swept"] = now - indexer.SWEEP_EVERY_SEC - 1
    conn.execute("UPDATE source_state SET note=? WHERE name='names'", (json.dumps(note),))
    conn.commit()
    conn.close()
    sync_index(["names"])
    assert len(calls) == 2


def test_place_metadata_only_change_does_not_rebuild_until_stale(tmp_path, monkeypatch):
    """밖 자리에서 시각·크기만 바뀐 파일(1분마다 자라는 로그·공유 메모리 파일)은 `PLACE_META_REBUILD_SEC` 안에서는 다시
    짓지 않는다 — 이름이 새로 생기거나 사라지면 바로 다시 짓는다(#1409 결정 이력 52)."""
    root = tmp_path / "pl"
    root.mkdir()
    log = root / "ops.log"
    log.write_text("a")
    monkeypatch.setattr(namesrc, "PERSONAL_PARTS", ("places",))
    monkeypatch.setattr(namesrc, "TEAM_PARTS", ("places",))
    monkeypatch.setattr(namesrc.fileview, "places", lambda: {"pl": str(root)})
    m = namesrc.Memo()
    assert namesrc.refresh(m, now=1000.0) is True
    namesrc.build(m, asof="t")
    assert m.built_at is not None
    m.built_at = 1000.0                       # 시험 시계(refresh 의 now 와 같은 축)
    log.write_text("abc")
    os.utime(log, (2_000_000_000, 2_000_000_000))
    assert namesrc.refresh(m, now=1000.0 + namesrc.PLACE_EVERY_SEC) is False           # 크기·시각만 — 안 짓는다
    (root / "new.md").write_text("x")
    assert namesrc.refresh(m, now=1000.0 + 2 * namesrc.PLACE_EVERY_SEC) is True         # 새 이름 — 짓는다
    namesrc.build(m, asof="t")
    m.built_at = 1000.0 + 2 * namesrc.PLACE_EVERY_SEC
    log.write_text("abcdef")
    assert namesrc.refresh(m, now=1000.0 + 3 * namesrc.PLACE_EVERY_SEC) is False
    log.write_text("abcdefgh")
    later = m.built_at + namesrc.PLACE_META_REBUILD_SEC + namesrc.PLACE_EVERY_SEC
    assert namesrc.refresh(m, now=later) is True                                        # 오래됐으면 시각·크기도 따라간다


def test_issue_updated_only_change_does_not_rebuild_but_title_and_state_do(monkeypatch):
    """이슈 항목의 `when`(updated)만 바뀐 회차는 다시 짓지 않는다 — tracker 는 몇 초마다 `updated` 를 고쳐, 견주기만 하면
    바쁜 날 회차마다 18만 항목을 다시 지었다(#1409 머지 전 리뷰 3). 반대 상태: 제목·상태(loc)가 바뀌거나 이슈가 들고 나면
    바로 다시 짓는다. 시각만의 변화도 `PLACE_META_REBUILD_SEC` 가 지나면 따라간다(밖 자리와 같은 규칙)."""
    state = {"rows": [(1, "합격선 정하기", "열림", "2026-11-02 10:00"), (2, "둘째", "열림", "2026-11-02 10:00")]}

    def fake(_conn, day=None):
        return [namesrc.Item(f"i:{i}", "rec", "issue", t, "", f"#{i} · {s}", f"/issues/{i}", None, w)
                for i, t, s, w in state["rows"]]

    monkeypatch.setattr(namesrc, "PERSONAL_PARTS", ("issues",))
    monkeypatch.setattr(namesrc, "TEAM_PARTS", ("issues",))
    monkeypatch.setattr(namesrc, "issue_items", fake)
    m = namesrc.Memo()
    cf = lambda: type("C", (), {"close": lambda self: None})()          # noqa: E731
    assert namesrc.refresh(m, now=1000.0, conn_factory=cf) is True
    namesrc.build(m, asof="t")
    m.built_at = 1000.0
    state["rows"] = [(1, "합격선 정하기", "열림", "2026-11-02 10:05"), (2, "둘째", "열림", "2026-11-02 10:00")]
    assert namesrc.refresh(m, now=1005.0, conn_factory=cf) is False                      # updated 만 — 안 짓는다
    state["rows"][0] = (1, "합격선 다시 정하기", "열림", "2026-11-02 10:06")
    assert namesrc.refresh(m, now=1010.0, conn_factory=cf) is True                       # 제목 — 짓는다
    namesrc.build(m, asof="t")
    m.built_at = 1010.0
    assert [it.name for it in m.parts["issues"].items][0] == "합격선 다시 정하기"
    state["rows"][1] = (2, "둘째", "끝남", "2026-11-02 10:07")
    assert namesrc.refresh(m, now=1015.0, conn_factory=cf) is True                       # 상태(loc) — 짓는다
    namesrc.build(m, asof="t")
    m.built_at = 1015.0
    state["rows"].append((3, "새 이슈", "열림", "2026-11-02 10:08"))
    assert namesrc.refresh(m, now=1020.0, conn_factory=cf) is True                       # 새 이슈 — 짓는다
    namesrc.build(m, asof="t")
    m.built_at = 1020.0
    state["rows"][2] = (3, "새 이슈", "열림", "2026-11-02 10:09")
    assert namesrc.refresh(m, now=1025.0, conn_factory=cf) is False
    later = 1020.0 + namesrc.PLACE_META_REBUILD_SEC + 1
    assert namesrc.refresh(m, now=later, conn_factory=cf) is True                        # 오래되면 시각도 따라간다


# ── 이슈 #2150 — 바뀐 갈래의 조각만 다시 짓는다 ────────────────────────────────────

def _seg_items(prefix, names):
    return [namesrc.Item(f"{prefix}:{n}", "rec", "name", n, "T", f"{prefix}/{n}", f"/x/{n}", None, None)
            for n in names]


def _three_parts(monkeypatch):
    for names in ("PERSONAL_PARTS", "TEAM_PARTS"):
        monkeypatch.setattr(namesrc, names, ("config", "ddl", "screens"))
    m = namesrc.Memo()
    m.parts["config"] = namesrc.Part("v1", _seg_items("c", ["alphaKey", "betaKey"]), None, 0.0, None)
    m.parts["ddl"] = namesrc.Part("v1", _seg_items("d", ["gammaTable", "deltaTable"]), None, 0.0, None)
    m.parts["screens"] = namesrc.Part(None, _seg_items("s", ["epsilonScreen"]), None, 0.0, None)
    return m


def test_build_reuses_unchanged_part_segments(monkeypatch):
    """갈래 항목 목록 객체가 그대로면 그 갈래의 조각을 다시 쓴다 — 바뀐 갈래 하나만 새로 짓는다(#2150)."""
    m = _three_parts(monkeypatch)
    ix1 = namesrc.build(m, asof="t")
    before = dict(m.segs)
    assert list(before) == ["config", "ddl", "screens"]
    old = m.parts["ddl"]
    m.parts["ddl"] = namesrc.Part("v2", old.items + _seg_items("d", ["zetaTable"]), None, 0.0, None)
    ix2 = namesrc.build(m, asof="t")
    assert m.segs["config"] is before["config"] and m.segs["screens"] is before["screens"]
    assert m.segs["ddl"] is not before["ddl"]
    assert [h.item.name for h in ix2.search("zetaTable").rows][:1] == ["zetaTable"]
    assert not ix1.search("zetaTable").rows
    assert [h.item.name for h in ix2.search("alphaKey").rows][:1] == ["alphaKey"]       # 쓰던 조각의 항목도 그대로 찾는다


def test_build_drops_segment_of_gone_part(monkeypatch):
    m = _three_parts(monkeypatch)
    namesrc.build(m, asof="t")
    assert set(m.segs) == {"config", "ddl", "screens"}
    del m.parts["ddl"]
    ix = namesrc.build(m, asof="t")
    assert set(m.segs) == {"config", "screens"}
    assert not ix.search("gammaTable").rows
    monkeypatch.setattr(namesrc, "PERSONAL_PARTS", ("config",))                      # 모드가 바뀌어 목록에서 빠진 갈래도
    monkeypatch.setattr(namesrc, "TEAM_PARTS", ("config",))
    namesrc.build(m, asof="t")
    assert set(m.segs) == {"config"}


def test_refresh_keeps_equal_items_object(monkeypatch):
    """원천이 버전만 바꾸고 같은 항목을 내면 지난 목록 객체를 그대로 둔다 — 조각을 다시 쓰게(#2150)."""
    state = {"ver": "v1", "rows": ["alphaKey", "betaKey"]}
    for names in ("PERSONAL_PARTS", "TEAM_PARTS"):
        monkeypatch.setattr(namesrc, names, ("config",))
    monkeypatch.setattr(namesrc, "_version", lambda *a, **kw: state["ver"])
    monkeypatch.setattr(namesrc, "_items", lambda name, *a: (_seg_items("c", state["rows"]), None))
    m = namesrc.Memo()
    assert namesrc.refresh(m, now=1000.0) is True
    first = m.parts["config"].items
    namesrc.build(m, asof="t")
    seg = m.segs["config"]
    state["ver"] = "v2"                                                              # 버전만 바뀌고 항목은 같다
    assert namesrc.refresh(m, now=1010.0) is False
    assert m.parts["config"].version == "v2" and m.parts["config"].items is first
    namesrc.build(m, asof="t")
    assert m.segs["config"] is seg
    state["ver"], state["rows"] = "v3", ["alphaKey", "betaKey", "gammaKey"]          # 항목이 달라지면 새 목록·새 조각
    assert namesrc.refresh(m, now=1020.0) is True
    assert m.parts["config"].items is not first
    namesrc.build(m, asof="t")
    assert m.segs["config"] is not seg


def test_all_items_follows_parts_after_equal_refresh(monkeypatch):
    """`all_items` 를 읽는 쪽은 목록 객체 재사용과 무관하게 갈래 순서대로 항목을 얻는다."""
    m = _three_parts(monkeypatch)
    assert [it.name for it in namesrc.all_items(m)] == [
        "alphaKey", "betaKey", "gammaTable", "deltaTable", "epsilonScreen"]


# ── 이슈 #2147 — 쓰기가 없으면 읽지 않는다 ─────────────────────────────────────────

def _old(path, sec=1_000_000_000):
    os.utime(path, (sec, sec))


def test_place_incremental_walk_reads_only_changed_dirs(tmp_path, monkeypatch):
    """디렉터리 표(`dirs`)를 주면 mtime 이 그대로인 디렉터리는 다시 읽지 않는다 — 새 이름이 든 디렉터리만 읽고, 나오는
    항목·순서는 표 없이 다 걸은 것과 같다. 뿌리는 늘 다시 읽는다(뿌리 바로 아래의 비밀 판정은 권한 비트를 본다)."""
    root = tmp_path / "pl"
    for d in ("a", "a/deep", "b"):
        (root / d).mkdir(parents=True)
        (root / d / "f.txt").write_text("x")
    (root / "top.md").write_text("x")
    for d in ("a/deep", "a", "b", ""):
        _old(root / d)                        # 뿌리까지 옛 시각 — 뿌리를 다시 읽는 것이 「막 바뀜」 덕이 아니게
    read = []
    real = namesrc._scan_dir

    def spy(name, root_, rr, rel, *a):
        read.append(rel)
        return real(name, root_, rr, rel, *a)

    monkeypatch.setattr(namesrc, "_scan_dir", spy)
    seen = {}
    full, _ = namesrc.walk_place("pl", str(root), seen=seen)
    assert sorted(read) == ["", "a", "a/deep", "b"]
    read.clear()
    seen2 = {}
    again, _ = namesrc.walk_place("pl", str(root), dirs=seen, seen=seen2)
    assert read == [""] and again == full                                # 뿌리만 읽는다
    (root / "a" / "deep" / "new.java").write_text("x")
    _old(root / "a" / "deep", 1_000_000_100)                              # 이름이 들면 mtime 이 바뀐다
    read.clear()
    inc, _ = namesrc.walk_place("pl", str(root), dirs=seen2, seen={})
    assert sorted(read) == ["", "a/deep"]
    assert inc == namesrc.walk_place("pl", str(root))[0]                  # 다 걸은 것과 같다(항목·순서)
    assert "x:pl:a/deep/new.java" in {it.key for it in inc}


def test_place_walk_skips_console_cache_dir(tmp_path, monkeypatch):
    """콘솔 화면 조각 캐시 폴더(해시 이름 파일이 몇 분마다 생긴다)는 밖 자리에서 빠진다 — 그 파일 하나하나가 이름 색인 전체
    재빌드를 불렀다(이슈 #2147). 같은 이름의 다른 폴더는 그대로다."""
    import cache as fragcache
    root = tmp_path / "wd"
    (root / "cache").mkdir(parents=True)
    (root / "cache" / "ss3-0123abcd.json").write_text("{}")
    (root / "notes" / "cache").mkdir(parents=True)
    (root / "notes" / "cache" / "keep.md").write_text("x")
    monkeypatch.setattr(fragcache, "CACHE_DIR", str(root / "cache"))
    keys = {it.key for it in namesrc.walk_place("wd", str(root))[0]}
    assert "x:wd:cache/ss3-0123abcd.json" not in keys
    assert "x:wd:notes/cache/keep.md" in keys


def test_place_incremental_walk_rereads_just_changed_dir(tmp_path):
    """막 바뀐(`DIR_FRESH_NS` 안) 디렉터리는 표에 서명 없이 적혀 다음 걷기에서도 다시 읽는다 — 같은 시각 눈금 안의 두 번째
    바뀜은 mtime 을 안 바꿀 수 있다."""
    root = tmp_path / "pl"
    (root / "a").mkdir(parents=True)
    (root / "a" / "f.txt").write_text("x")                                # 방금 — mtime 이 지금
    seen = {}
    namesrc.walk_place("pl", str(root), seen=seen)
    assert seen[("pl", os.path.realpath(root / "a"))][0] is None
    _old(root / "a")
    seen2 = {}
    namesrc.walk_place("pl", str(root), dirs=seen, seen=seen2)
    assert seen2[("pl", os.path.realpath(root / "a"))][0] is not None


def test_place_incremental_walk_keeps_cap_order(tmp_path):
    root = tmp_path / "pl"
    for d in ("a", "b", "c"):
        (root / d).mkdir(parents=True)
        for i in range(3):
            (root / d / f"{i}.txt").write_text("x")
        _old(root / d)
    seen = {}
    full, cut = namesrc.walk_place("pl", str(root), cap=5, seen=seen)
    inc, cut2 = namesrc.walk_place("pl", str(root), cap=5, dirs=seen)
    assert cut and cut2 and inc == full and len(inc) == 5


def test_places_part_walks_incrementally_and_fully_when_meta_stale(tmp_path, monkeypatch):
    """`places` 원천은 60초마다 디렉터리 표로 걷고, `PLACE_META_REBUILD_SEC` 마다 표 없이 다 읽어 시각·크기를 따라간다."""
    root = tmp_path / "pl"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "f.txt").write_text("x")
    _old(root / "sub")
    monkeypatch.setattr(namesrc, "PERSONAL_PARTS", ("places",))
    monkeypatch.setattr(namesrc, "TEAM_PARTS", ("places",))
    monkeypatch.setattr(namesrc.fileview, "places", lambda: {"pl": str(root)})
    calls = []
    real = namesrc.place_items

    def spy(p, **kw):
        calls.append(kw["dirs"] is None)
        return real(p, **kw)

    monkeypatch.setattr(namesrc, "place_items", spy)
    m = namesrc.Memo()
    namesrc.refresh(m, now=1000.0)
    namesrc.refresh(m, now=1000.0 + namesrc.PLACE_EVERY_SEC)
    namesrc.refresh(m, now=1000.0 + namesrc.PLACE_META_REBUILD_SEC)
    namesrc.refresh(m, now=1000.0 + namesrc.PLACE_META_REBUILD_SEC + namesrc.PLACE_EVERY_SEC)
    assert calls == [True, False, True, False]                           # 다 읽음 · 표 · 다 읽음 · 표


def _issue_reads(monkeypatch):
    calls = []
    real = namesrc.issue_items

    def spy(*a, **kw):
        calls.append(1)
        return real(*a, **kw)

    monkeypatch.setattr(namesrc, "issue_items", spy)
    return calls


def test_issues_part_reads_tracker_only_after_issue_writes(corpus, monkeypatch):
    """이슈 갈래는 tracker 에 이슈 행 쓰기(바뀜 일지 `issue`·`issue+logs`)가 있었을 때만 이슈 표를 읽는다. 로그만 쓰였거나
    아무것도 안 쓰였으면 읽지 않고, 날이 바뀌면(보관 절이 오늘을 본다) 다시 읽는다."""
    build_names()
    calls = _issue_reads(monkeypatch)
    sync_index(["names"])
    assert calls == []                                                    # 쓰기 없음
    c = tracker.connect()
    tracker.add_log(c, corpus["ids"]["plain"], "로그 한 줄")
    c.close()
    sync_index(["names"])
    assert calls == []                                                    # 로그만 — 이슈 항목과 무관
    c = tracker.connect()
    c.execute("UPDATE issue SET title=? WHERE id=?", ("배치 트리거 다시 붙이기", corpus["ids"]["plain"]))
    c.commit()
    c.close()
    sync_index(["names"])
    assert calls == [1]
    assert any(it.name == "배치 트리거 다시 붙이기" for it in nameindex.current().items)
    sync_index(["names"])
    assert calls == [1]
    monkeypatch.setattr(tracker, "today_str", lambda: "2999-01-02")      # 보관 중인 이슈가 돌아오는 날
    sync_index(["names"])
    assert calls == [1, 1]
    assert f"i:{corpus['ids']['archived']}" in _items(nameindex.current(), "i:")


def test_issues_part_rereads_when_journal_has_gap(corpus, monkeypatch):
    """일지가 잘려 지난번 뒤 번호가 비면(색인기가 그만큼 밀렸다) 무엇이 바뀌었는지 모르니 다시 읽는다."""
    build_names()
    calls = _issue_reads(monkeypatch)
    c = tracker.connect()
    for i in range(3):
        tracker.add_log(c, corpus["ids"]["plain"], f"로그 {i}")
    seq = c.execute("SELECT max(seq) FROM search_journal").fetchone()[0]
    c.execute("DELETE FROM search_journal WHERE seq <= ?", (seq - 1,))   # 잘라 내기 — 이슈 줄이 있었을지 모른다
    c.commit()
    c.close()
    sync_index(["names"])
    assert calls == [1]


def test_issues_part_keeps_one_tracker_connection(corpus, monkeypatch):
    """이슈 갈래의 tracker 연결은 회차마다 열지 않는다(열 때마다 스키마를 다시 읽는다) — 파일이 갈리면 새로 연다."""
    build_names()
    opened = []
    real = namesrc._tracker_ro

    def spy():
        opened.append(1)
        return real()

    monkeypatch.setattr(namesrc, "_tracker_ro", spy)
    for _ in range(3):
        sync_index(["names"])
    assert opened == []
    conn = indexer._NAMES.tracker["conn"]
    assert conn.execute("SELECT 1").fetchone() == (1,)                   # 회차 뒤에도 열려 있다


# ── 관제소 문서 제목(이슈 #2203 Task 6) ─────────────────────────────────────────

_DOCS_TOML = """
[[group]]
key = "guide"
label = "관제소 쓰는 법"
word = "안내서"
docs = ["g.html"]

[[group]]
key = "canon"
label = "고칠 때 읽는 정본"
word = "정본"
docs = ["c.md"]
"""


def _docs_folder(tmp_path, monkeypatch):
    import docs_page
    d = tmp_path / "name-docs"
    d.mkdir()
    (d / "index.toml").write_text(_DOCS_TOML, encoding="utf-8")
    (d / "g.html").write_text('<html><head><title>머지 큐 안내</title></head><body><h2 id="a">절</h2></body></html>',
                              encoding="utf-8")
    (d / "c.md").write_text("# 정본 머리\n\n## 첫 절\n글", encoding="utf-8")
    monkeypatch.setattr(docs_page, "INDEX_ROOT", str(d))
    monkeypatch.setattr(namesrc, "PERSONAL_PARTS", ("docs",))
    monkeypatch.setattr(namesrc, "TEAM_PARTS", ("docs",))
    return d


def test_doc_titles_enter_the_name_index(tmp_path, monkeypatch):
    """문서 제목(절 머리는 아니다)이 이름 색인에 종류 `doc`, 갈래 = 묶음 키로 들고, 흘려보내기의 이름 조각에 `doc:<묶음>`
    행과 `doc` 칸(종류 낱말·문서 제목·파일·같은 파일의 파일 행 키)으로 선다."""
    import docs_page
    import searchstream
    d = _docs_folder(tmp_path, monkeypatch)
    m = namesrc.Memo()
    assert namesrc.refresh(m, now=1000.0) is True
    ix = namesrc.build(m, asof="t")
    assert {it.key for it in ix.items} == {"doc:g.html", "doc:c.md"}       # 절 머리는 싣지 않는다
    first = ix.search("머지 큐", limit=5).rows[0].item
    assert (first.key, first.kind, first.sub, first.loc, first.href) == \
        ("doc:g.html", "doc", "guide", "안내서", "/docs/console/g.html")
    assert namesrc.refresh(m, now=1001.0) is False                         # 서명이 같으면 다시 만들지 않는다
    (d / "c.md").write_text("# 정본 새 머리\n", encoding="utf-8")
    assert namesrc.refresh(m, now=1002.0) is True
    nameindex.publish(namesrc.build(m, asof="t"))

    def name_rows(q, **kw):
        return [it for b in searchstream.response(q, "doc", **kw) for ch in [json.loads(b)]
                if ch["contrib"] == "name" for it in ch["items"]]
    row = next(it for it in name_rows("머지 큐") if it["key"] == "doc:g.html")
    assert row["kind"] == "doc:guide" and row["doc"]["word"] == "안내서" and row["doc"]["title"] == "머지 큐 안내"
    assert row["doc"]["src"] == "f:claude:tools/watchdog/docs/g.html" and row["doc"]["file"] == "g.html"
    assert [it for it in name_rows("정본") if it["kind"] == "doc:canon"]
    assert not [it for it in name_rows("정본", drop="canon") if it["kind"] == "doc:canon"]   # 끈 묶음은 색인 안에서 빠진다


def test_missing_docs_folder_is_an_error_not_a_wipe(tmp_path, monkeypatch):
    import docs_page
    _docs_folder(tmp_path, monkeypatch)
    m = namesrc.Memo()
    namesrc.refresh(m, now=1000.0)
    monkeypatch.setattr(docs_page, "INDEX_ROOT", str(tmp_path / "없다"))
    namesrc.refresh(m, now=1001.0)
    assert m.parts["docs"].error and {it.key for it in m.parts["docs"].items} == {"doc:g.html", "doc:c.md"}
