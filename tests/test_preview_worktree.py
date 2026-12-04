"""연 것 기록 `place` 와 워크트리 자리 미리보기(이슈 #1722 Task 7, spec D10 「연 것 기록」·「미리보기」).

자리 목록에서 고른 것은 `search_click.act = place` 로 적고 연 것으로 센다(`OPEN_ACTS`). 워크트리 자리 미리보기는 창이
`dir`(워크트리 디렉터리 이름)·`path`(저장소 경로)를 함께 넘기고, 미리보기는 그 워크트리의 작업 사본을 워크트리 화면과
같은 경로 풀이(`livediff.resolve`·`norm_path`·`work_file`)로 읽는다 — 허용 범위는 변경분 목록의 그 슬롯 `files` 다.

대역 저장소는 `changes_fixture` 가 tmp 안에 짓고, 검색 자리·tracker 는 conftest 가 테스트마다 임시로 돌린다(라이브 무관).
"""
import json
import os
import re
import subprocess

import pytest

import branchsearch
import config
import console
import searchpreview
import searchrecent
import tracker
from changes_fixture import KEEP
from helpers import LiveConsole, sync_index
from test_branch_search import _edge

TOKEN = "preview-worktree-token"
NEW = "webapp-manager/src/main/java/a/New.java"
LINE_KEY = "b:a/B.java:0123456789ab"
HREF = "/code/edge/" + "a" * 40 + "/blob/a/B.java#L6"


def _q(**kw):
    return {k: [str(v)] for k, v in kw.items()}


def _rows(sql, args=()):
    c = tracker.connect()
    try:
        return c.execute(sql, args).fetchall()
    finally:
        c.close()


# ── 연 것 기록 ───────────────────────────────────────────────────────────────

def test_place_act_counts_as_open():
    assert searchrecent.OPEN_ACTS == ("open", "newtab", "place") and "place" in searchrecent.ACTS
    searchrecent.record_open("u", {"key": LINE_KEY, "kind": "branch", "title": "B.java:6", "href": HREF}, "B",
                             act="place")
    assert [tuple(r) for r in _rows("SELECT key, href, q FROM search_open WHERE user_id='u'")] == [(LINE_KEY, HREF, "B")]
    assert [tuple(r) for r in _rows("SELECT key, act FROM search_click WHERE user_id='u'")] == [(LINE_KEY, "place")]
    mru, _picked = searchrecent.query_marks("u", "B")
    assert mru.get(LINE_KEY, 0) > 0


def test_open_route_accepts_place(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: TOKEN)
    form = {"key": LINE_KEY, "kind": "branch", "title": "B.java:6", "href": HREF, "q": "B", "rank": "0", "sid": "w1",
            "act": "place", "token": TOKEN}
    with LiveConsole() as lc:
        status, _loc, body = lc.post("/search/open", form, token=TOKEN)
        assert status == 200 and json.loads(body) == {"ok": True}
        status, _loc, _body = lc.post("/search/open", {**form, "act": "places"}, token=TOKEN)
        assert status == 400                                                 # 표 밖의 값은 그대로 거절
    assert [r[0] for r in _rows("SELECT act FROM search_click WHERE key=?", (LINE_KEY,))] == ["place"]


# ── 워크트리 자리 미리보기 ──────────────────────────────────────────────────────

def _render(**kw):
    base = {"key": "b:x", "href": f"/code/edge/wt-a/blob/{kw.get('path', KEEP)}", "dir": "wt-a", "path": KEEP,
            "line": "4", "q": "wtOnly"}
    base.update(kw)
    return searchpreview.render(_q(**{k: v for k, v in base.items() if v is not None}))


def test_preview_reads_worktree_working_copy(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    html = _render()
    hit = re.search(r'<span class="sw-hit"><span class="sw-ln">(\d+)</span>([^<]*)</span>', html)
    assert hit and hit.groups() == ("4", "  int wtOnly = 3;")               # 커밋본이 아니라 작업 사본(미커밋 줄)
    committed = searchpreview.render(_q(key="b:x", href=f"/code/edge/wt-a/blob/{KEEP}#L4", line="4", q="wtOnly"))
    assert "wtOnly" not in committed                                       # 대비 — dir 없이 href 로 읽으면 커밋본
    new = _render(path=NEW, line="1", q="NewWt")
    assert "class NewWt {}" in new                                         # 미추적 새 파일도 읽힌다


def test_preview_worktree_symlink_shows_its_text(tmp_path, monkeypatch):
    """슬롯에 든 심링크는 따라가지 않고 그 글자(`os.readlink`)를 낸다 — 워크트리 화면과 같은 뜻."""
    e = _edge(tmp_path, monkeypatch, sync=False)
    wt = os.path.join(e.path, ".worktrees", "wt-a")
    os.symlink("New.java", os.path.join(wt, "webapp-manager/src/main/java/a/Link.java"))
    sync_index(["changes"])
    man = branchsearch.load_manifest()
    slot = next(s for s in man.slots if s["kind"] == "worktree" and s["dir"] == "wt-a")
    assert "webapp-manager/src/main/java/a/Link.java" in man.files[slot["slot"]]
    html = _render(path="webapp-manager/src/main/java/a/Link.java", line="1", q="")
    assert "New.java" in html and "NewWt" not in html


def test_preview_worktree_big_file_is_meta(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    monkeypatch.setattr(searchpreview, "MAX_BYTES", 8)
    html = _render()
    assert html.startswith('<p class="meta">') and "wtOnly" not in html


@pytest.mark.parametrize("kw", [
    {"path": "webapp-manager/src/main/java/a/Gone.java"},                 # 그 슬롯 files 에 없다
    {"path": "../edge/" + KEEP},
    {"path": "webapp-manager/../" + KEEP},
    {"dir": "wt-nope"},                                                    # 모르는 워크트리
    {"dir": "latest-develop"},                                             # 목록에 슬롯이 없는 워크트리
    {"path": "CLAUDE.md"},                                                 # 밖을 가리키는 개인 설정 심링크
    {"path": "out/x.txt"},                                                 # 빌드 산출물 — 모으지 않은 파일
    {"path": "agent-win/A.cs", "dir": "wt-det"},                           # 다른 워크트리의 files
])
def test_preview_refuses_paths_outside_the_slot(tmp_path, monkeypatch, kw):
    _edge(tmp_path, monkeypatch)
    assert _render(**kw) == ""


def test_preview_worktree_branch_without_manifest_is_empty(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch, sync=False)
    assert branchsearch.load_manifest() is None
    assert _render() == ""


def test_preview_worktree_never_calls_git(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _render()                                                              # 워크트리 목록 읽기를 데운다
    calls = []
    real = subprocess.run
    monkeypatch.setattr(subprocess, "run", lambda argv, *a, **kw: calls.append(argv) or real(argv, *a, **kw))
    assert "wtOnly" in _render()
    assert not [c for c in calls if "status" in c or "cat-file" in c], calls


def test_preview_worktree_is_empty_in_team_mode(tmp_path, monkeypatch):
    """팀 콘솔에는 브랜치 기여자가 없고 미리보기는 edge 저장소·이슈만 읽는다 — 워크트리 자리 갈래도 빈 몸통."""
    _edge(tmp_path, monkeypatch)
    assert "wtOnly" in _render()                                           # 대비 — 개인 모드는 읽는다
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert _render() == ""
