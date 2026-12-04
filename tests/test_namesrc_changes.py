"""새 파일 이름 원천 `edge-changes`(이슈 #1722 Task 6, spec D8 · 시안 B9).

브랜치에서 새로 생긴 파일(`A`)과 워크트리의 새 파일(`?`·`A`) 가운데 develop 에 없는 경로만 이름 색인에 싣는다 — 경로마다
항목 하나, 그 경로를 넣은 자리들(`places`, 대표가 맨 앞)을 단다. 버전은 (경로, 자리 이름·종류·커밋) 집합의 서명이라
워크트리 파일의 수정 시각만 바뀐 회차에는 이름 색인을 다시 짓지 않는다.

대역 저장소는 `changes_fixture` 가 tmp 안에 짓고, 검색 자리는 conftest 가 테스트마다 임시 경로로 돌린다(라이브 무관).
"""
import json
import os
import time

import branchsearch
import config
import nameindex
import namesrc
import searchstream
from changes_fixture import VO, _write
from helpers import sync_index
from test_branch_search import _edge, _slow

NEW = "webapp-manager/src/main/java/a/New.java"


def _develop_paths(e):
    return {p for p, _size in namesrc.ls_tree(e.path, e.develop)}


def test_change_items_only_new_files_not_in_develop(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    m = branchsearch.load_manifest()
    its = {it.key: it for it in namesrc.change_items(m, e.develop, _develop_paths(e))}
    assert f"bf:{VO}" in its                                                         # 브랜치 A
    assert f"bf:{NEW}" in its                                                        # 워크트리 ?
    assert not any(k.endswith("/Keep.java") for k in its)                            # M 은 develop 이름 행이 있다
    assert not any(k.endswith("/한글 문서.md") for k in its)                         # 지운 파일·develop 에 있는 경로
    it = its[f"bf:{VO}"]
    assert (it.kind, it.sub, it.name, it.path, it.loc) == ("file", "edge-changes", "IntegrityErrorEquipVO.java", VO, VO)
    assert [(p["label"], p["kind"]) for p in it.places] == [("for-site", "branch")]
    assert it.places[0]["aliases"] == ["origin/for-site"] and it.places[0]["line"] is None
    assert it.href == it.places[0]["href"] and "#L" not in it.href
    assert it.when == it.places[0]["when"] and it.line is None and it.size is None and it.place == ""
    assert [(p["label"], p["kind"]) for p in its[f"bf:{NEW}"].places] == [("wt-a", "worktree")]
    assert its[f"bf:{NEW}"].href == its[f"bf:{NEW}"].places[0]["href"]


def test_change_items_put_worktree_place_first(tmp_path, monkeypatch):
    """같은 새 경로를 브랜치와 워크트리가 둘 다 넣었으면 자리 둘, 미커밋이 앞(D8 「자리 순서는 종류 다음 커밋 시각」)."""
    e = _edge(tmp_path, monkeypatch, sync=False)
    _write(os.path.join(e.path, ".worktrees", "wt-a"), VO, "package a;\npublic class IntegrityErrorEquipVO { int wt; }\n")
    sync_index(["changes"])
    m = branchsearch.load_manifest()
    its = {it.key: it for it in namesrc.change_items(m, e.develop, _develop_paths(e))}
    assert [(p["label"], p["kind"]) for p in its[f"bf:{VO}"].places] == [("wt-a", "worktree"), ("for-site", "branch")]
    assert its[f"bf:{VO}"].href == its[f"bf:{VO}"].places[0]["href"]


def test_change_items_skip_paths_develop_already_has(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    m = branchsearch.load_manifest()
    its = {it.key for it in namesrc.change_items(m, e.develop, _develop_paths(e) | {VO})}
    assert f"bf:{VO}" not in its and f"bf:{NEW}" in its


def test_name_index_version_ignores_worktree_mtime_only(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch)
    memo = namesrc.Memo()
    assert namesrc.refresh(memo, now=1000.0) is True
    assert memo.parts["edge-changes"].error is None and memo.parts["edge-changes"].items
    old_ver = memo.parts["edge-changes"].version
    p = os.path.join(e.path, ".worktrees", "wt-a", NEW)
    with open(p, "rb") as f:
        body = f.read()
    with open(p, "wb") as f:
        f.write(body)                                                                 # 같은 내용 — 수정 시각만
    later = time.time() + 120
    os.utime(p, (later, later))
    built = branchsearch.load_manifest().built
    sync_index(["changes"])
    man = branchsearch.load_manifest()
    wt = next(s for s in man.slots if s["kind"] == "worktree" and s["dir"] == "wt-a")
    assert man.files[wt["slot"]][NEW]["mtime"] >= later - 1 and man.built >= built     # 목록은 새 시각을 실었다
    assert namesrc.refresh(memo, now=1001.0) is False                                # 이름 색인은 다시 짓지 않는다
    assert memo.parts["edge-changes"].version == old_ver
    # 대비 — 새 파일이 생기면 버전이 바뀌고 다시 짓는다(시험이 무는지)
    _write(os.path.join(e.path, ".worktrees", "wt-a"), "webapp-manager/src/main/java/a/Newer.java", "class Newer {}\n")
    sync_index(["changes"])
    assert namesrc.refresh(memo, now=1002.0) is True
    assert any(it.key.endswith("/Newer.java") for it in memo.parts["edge-changes"].items)


def test_name_index_rebuilds_when_worktree_ref_changes_only(tmp_path, monkeypatch):
    """M2 — 워크트리가 같은 HEAD 의 다른 브랜치로 바뀌면(이름·종류·커밋은 그대로, ref 만) 이름 행 링크가 새 브랜치 이름의
    코드 화면을 가리켜야 한다. ref 바뀜은 수정 시각만 바뀐 회차(결정 1722.8)가 아니라 다시 짓는다."""
    _edge(tmp_path, monkeypatch)
    memo = namesrc.Memo()
    assert namesrc.refresh(memo, now=1000.0) is True
    old = next(it for it in memo.parts["edge-changes"].items if it.key == f"bf:{NEW}")
    assert "/code/edge/wt-a/" in old.href
    path = branchsearch.manifest_path()
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    wt = next(s for s in raw["slots"] if s["kind"] == "worktree" and s["dir"] == "wt-a")
    wt["ref"] = "refs/heads/wt-a-renamed"                                             # ref 만 바꾼다
    with open(path, "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False)
    assert namesrc.refresh(memo, now=1001.0) is True
    it = next(it for it in memo.parts["edge-changes"].items if it.key == f"bf:{NEW}")
    assert "/code/edge/wt-a-renamed/" in it.href and it.places[0]["ref"] == "refs/heads/wt-a-renamed"


def test_missing_manifest_is_the_part_error_not_a_crash(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch, sync=False)
    memo = namesrc.Memo()
    namesrc.refresh(memo, now=1000.0)
    assert "목록이 아직 없다" in memo.parts["edge-changes"].error
    assert memo.parts["edge-files"].error is None and memo.parts["edge-files"].items   # 다른 원천은 그대로


def _name_chunk(q, tab, drop=""):
    for b in searchstream.response(q, tab, drop=drop):
        ch = json.loads(b)
        if ch["contrib"] == "name":
            return ch
    raise AssertionError("이름 조각 없음")


def test_branch_file_rows_carry_places_and_drop_with_branch_key(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    res = sync_index(["names"])
    assert res["sources"]["names"]["error"] is None
    assert any(it.key == f"bf:{VO}" for it in nameindex.current().items)
    _slow(monkeypatch, "name", "branch")
    got = _name_chunk("IntegrityErrorEquipVO", "file")
    row = next(r for r in got["items"] if r["key"] == f"bf:{VO}")
    assert row["kind"] == "file" and row["title"] == "IntegrityErrorEquipVO.java"
    assert [p["label"] for p in row["places"]] == ["for-site"] and row["href"] == row["places"][0]["href"]
    assert set(row) == set(searchstream.ROW_KEYS)
    assert f"bf:{VO}" not in [r["key"] for r in _name_chunk("IntegrityErrorEquipVO", "file", "branch")["items"]]
    assert f"bf:{VO}" in [r["key"] for r in _name_chunk("IntegrityErrorEquipVO", "file", "place")["items"]]  # 밖 자리가 아니다
    assert f"bf:{VO}" in [r["key"] for r in _name_chunk("IntegrityErrorEquipVO", "file", "edge")["items"]]
    assert f"bf:{VO}" in [r["key"] for r in _name_chunk("IntegrityErrorEquipVO", "all")["items"]]
    assert f"bf:{VO}" not in [r["key"] for r in _name_chunk("IntegrityErrorEquipVO", "all", "branch")["items"]]


def test_develop_file_rows_have_no_places(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    sync_index(["names"])
    _slow(monkeypatch, "name")
    got = _name_chunk("Keep.java", "file")
    keep = [r for r in got["items"] if r["title"] == "Keep.java"]
    assert keep and all(r["places"] is None for r in keep) and all(r["key"].startswith("f:edge:") for r in keep)


def test_team_mode_has_no_edge_changes_part(monkeypatch):
    assert "edge-changes" in namesrc.parts() and namesrc.PERSONAL_PARTS[-1] == "edge-changes"
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert "edge-changes" not in namesrc.parts()
    assert "edge-changes" not in namesrc.TEAM_PARTS
