"""브랜치 기여자(이슈 #1722 Task 5, spec D7·D10 서버 몫·D11) — 슬롯을 한 번에 훑어 같은 줄을 한 행으로 접고 자리 목록을 단다.

대역 저장소는 `changes_fixture` 가 tmp 안에 짓고, 검색 자리는 conftest 가 테스트마다 임시 경로로 돌린다(라이브 무관).
develop 코드 갈래는 대역 저장소의 `.worktrees/latest-develop` 을 읽는다.
"""
import hashlib
import json
import os
import subprocess
import time

import pytest

import branchsearch
import changesrc
import codecache
import codeview
import config
import livediff
import searchq
import searchstream
from changes_fixture import VO, _write, add_worktrees, make_edge
from helpers import LiveConsole, sync_index
from test_search_stream import _stream, _url

_REAL = searchstream.CONTRIBUTORS


def _edge(tmp_path, monkeypatch, sync=True):
    e = make_edge(tmp_path, monkeypatch)
    add_worktrees(e)
    if sync:
        res = sync_index(["changes"])
        assert res["sources"]["changes"]["error"] is None
    return e


def _slow(monkeypatch, *names):
    """기여자 마감을 늘린다 — 병렬 시험 부하에 250ms 가 잘려 행이 비지 않게."""
    keep = names or tuple(c.name for c in _REAL)
    monkeypatch.setattr(searchstream, "CONTRIBUTORS", tuple(c._replace(deadline_ms=5000) for c in _REAL
                                                            if c.name in keep))


def _chunks(q, tab="all", **opts):
    o = searchstream.parse_opts({k: [v] for k, v in opts.items()})
    return [json.loads(b) for b in searchstream.response(q, tab, opts=o)]


def _branch_chunk(q, tab="all", **opts):
    return next(ch for ch in _chunks(q, tab, **opts) if ch["contrib"] == "branch")


def _ctx(q, tab="all", opts=None):
    return searchstream._Ctx(searchq.parse(q), tab, False, searchstream._Shared(), time.monotonic() + 5, opts=opts)


# ── 열쇠·자리 ──────────────────────────────────────────────────────────────────

def test_line_key_ignores_slot_commit_and_line():
    k = branchsearch.line_key("a/B.java", "  public class X {  ")
    assert k == "b:a/B.java:" + hashlib.sha1("public class X {".encode()).hexdigest()[:12]
    assert branchsearch.line_key("a/B.java", "public class X {") == k
    assert branchsearch.file_key("a/B.java") == "bf:a/B.java"


def test_short_ref():
    assert branchsearch.short_ref("refs/heads/for-site") == "for-site"
    assert branchsearch.short_ref("refs/remotes/origin/for-site") == "origin/for-site"
    assert branchsearch.short_ref(None) is None


SHA = "a" * 40
P = "webapp-manager/src/main/java/a/한글 B.java"


def _man(slots, files=None):
    return branchsearch.Manifest(100.0, tuple(slots), (), (), (), files or {})


def test_place_href_follows_d10_table():
    br = {"slot": "b-x", "kind": "branch", "label": "for-site", "ref": "refs/heads/for-site", "dir": None,
          "sha": SHA, "aliases": ["origin/for-site"], "when": 50}
    wt = {"slot": "w-a", "kind": "worktree", "label": "wt-a", "ref": "refs/heads/wt-a", "dir": "wt-a",
          "sha": "b" * 40, "aliases": [], "when": 70}
    det = {"slot": "w-d", "kind": "worktree", "label": "wt-det", "ref": None, "dir": "wt-det",
           "sha": "c" * 40, "aliases": [], "when": 80}
    extra = {"mode": "re", "g": "", "c": "s", "w": ""}
    assert branchsearch.place_href(br, P, 6, "X") == codeview.url("edge", SHA, "blob", P, q="X") + "#L6"
    assert branchsearch.place_href(br, P, 6, "X", extra) == \
        codeview.url("edge", SHA, "blob", P, q="X", mode="re", c="s") + "#L6"
    assert branchsearch.place_href(wt, P, 22, "X") == codeview.url("edge", "wt-a", "blob", P, q="X") + "#L22"
    assert branchsearch.place_href(det, P, 3, "X") == livediff.url("wt-det", "f", P)
    assert branchsearch.place_href(br, P, None, "X") == codeview.url("edge", SHA, "blob", P, q="X")   # 파일 이름 행
    assert branchsearch.place_href(wt, P) == codeview.url("edge", "wt-a", "blob", P)

    man = _man([br, wt], {"w-a": {P: {"path": P, "mtime": 77}}, "b-x": {P: {"path": P, "mtime": None}}})
    p = branchsearch.place(br, P, man, 6, "X")
    assert p == {"label": "for-site", "kind": "branch", "aliases": ["origin/for-site"], "sha": SHA,
                 "ref": "refs/heads/for-site", "dir": None, "line": 6, "when": 50,
                 "href": codeview.url("edge", SHA, "blob", P, q="X") + "#L6"}
    assert branchsearch.place(wt, P, man, 22)["when"] == 77                  # 워크트리는 그 파일의 수정 시각


def test_fold_one_row_per_path_and_text_rep_order():
    slots = [
        {"slot": "r", "kind": "branch", "label": "origin/x", "ref": "refs/remotes/origin/x", "dir": None,
         "sha": "1" * 40, "aliases": [], "when": 100},
        {"slot": "l1", "kind": "branch", "label": "a", "ref": "refs/heads/a", "dir": None, "sha": "2" * 40,
         "aliases": [], "when": 50},
        {"slot": "l2", "kind": "branch", "label": "b", "ref": "refs/heads/b", "dir": None, "sha": "3" * 40,
         "aliases": ["origin/b"], "when": 80},
        {"slot": "w", "kind": "worktree", "label": "wt", "ref": None, "dir": "wt", "sha": "4" * 40,
         "aliases": [], "when": 999},
    ]
    man = _man(slots, {"w": {"p.java": {"path": "p.java", "mtime": 10}}})
    hits = [("r/p.java", 3, "  foo  ", ((2, 5),)), ("l1/p.java", 4, "foo", ((0, 3),)),
            ("l2/p.java", 5, "foo", ((0, 3),)), ("w/p.java", 6, "\tfoo", ((1, 4),)),
            ("l1/p.java", 9, "foo bar", ((0, 3),)), ("gone/p.java", 1, "foo", ((0, 3),)),
            ("r/q.java", 2, "foo", ((0, 3),))]
    lines = branchsearch.fold(hits, man, "foo")
    assert [(L.path, L.text.strip()) for L in lines] == [("p.java", "foo"), ("p.java", "foo bar"), ("q.java", "foo")]
    first = lines[0]
    assert [p["label"] for p in first.places] == ["wt", "b", "a", "origin/x"]      # 미커밋 > 로컬(최근 먼저) > 원격
    assert [p["line"] for p in first.places] == [6, 5, 4, 3]                        # 자리마다 제 줄 번호(B42)
    assert first.text == "\tfoo" and first.spans == ((1, 4),)                       # 행의 글자·자리는 대표 자리의 것
    assert first.places[1]["aliases"] == ["origin/b"]
    assert branchsearch.place_order(first.places[0]) < branchsearch.place_order(first.places[1])


def test_note_counts_and_state_names():
    man = branchsearch.Manifest(
        123.0, ({"slot": "b", "kind": "branch"}, {"slot": "c", "kind": "branch"}, {"slot": "w", "kind": "worktree"}),
        ({"kind": "branch", "label": "origin/main"},), ({"kind": "worktree", "label": "wt-new"},), (), {})
    n = branchsearch.note(branchsearch.State("ready", man), {"kind": "strip", "from": "a.", "to": "a"})
    assert n == {"kind": "branch", "state": "ready", "built": 123.0, "searched": {"branch": 2, "worktree": 1},
                 "over": [{"kind": "branch", "label": "origin/main"}],
                 "pending": [{"kind": "worktree", "label": "wt-new"}],
                 "retry": {"kind": "strip", "from": "a.", "to": "a"}}
    assert branchsearch.note(branchsearch.State("building", None)) == {
        "kind": "branch", "state": "building", "built": None, "searched": {"branch": 0, "worktree": 0},
        "over": [], "pending": [], "retry": None}


# ── 기여자 ────────────────────────────────────────────────────────────────────

def test_contributor_rows(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch)
    with LiveConsole() as lc:
        status, got = _stream(lc, _url("IntegrityErrorEquipVO", tab="all"))
    assert status == 200
    br = next(ch for _t, ch in got if ch["contrib"] == "branch")
    assert br["error"] is None
    assert br["note"]["kind"] == "branch" and br["note"]["state"] == "ready"
    assert br["note"]["searched"] == {"branch": 4, "worktree": 2}
    assert [o["label"] for o in br["note"]["over"]] == ["origin/main"]
    assert br["asof"] == br["note"]["built"]
    it = br["items"][0]
    assert set(it) == set(searchstream.ROW_KEYS) and it["kind"] == "branch"
    assert it["key"] == branchsearch.line_key(VO, "public class IntegrityErrorEquipVO {")
    assert it["places"][0]["label"] == "for-site" and it["places"][0]["aliases"] == ["origin/for-site"]
    assert it["href"] == it["places"][0]["href"] and it["line"] == it["places"][0]["line"] == 2
    assert it["href"].startswith(f"/code/edge/{it['places'][0]['sha']}/blob/") and it["href"].endswith("#L2")
    assert "q=IntegrityErrorEquipVO" in it["href"]
    assert it["tail"] == VO and it["title"] == "…/java/a/IntegrityErrorEquipVO.java:2"
    assert "IntegrityErrorEquipVO" in it["loc"] and it["phrase"] is False and it["loose"] is None
    code = next(ch for _t, ch in got if ch["contrib"] == "code")
    assert code["items"] == []                                       # develop 에는 없는 말 — 섞이지 않는다


def test_fold_happens_before_the_row_cap(tmp_path, monkeypatch):
    e = _edge(tmp_path, monkeypatch, sync=False)
    e.run("checkout", "-q", "-b", "for-copy", "develop")
    _write(e.path, VO, "package a;\npublic class IntegrityErrorEquipVO {\n}\n")
    e.run("add", "-A")
    e.run("commit", "-q", "-m", "for-copy")
    e.run("checkout", "-q", "develop")
    sync_index(["changes"])
    _slow(monkeypatch, "branch")
    monkeypatch.setattr(searchstream, "LIMIT", 1)
    br = _branch_chunk("IntegrityErrorEquipVO")
    assert len(br["items"]) == 1                                     # 자리 둘이 두 행으로 상한을 먹지 않는다
    assert sorted(p["label"] for p in br["items"][0]["places"]) == ["for-copy", "for-site"]


def test_file_tab_runs_note_only(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch, "branch")
    calls = []
    monkeypatch.setattr(codecache, "grep_ranked", lambda *a, **kw: calls.append(a) or codecache.GrepResult([], False))
    br = _branch_chunk("IntegrityErrorEquipVO", "file")
    assert br["items"] == [] and br["error"] is None
    assert [o["label"] for o in br["note"]["over"]] == ["origin/main"] and br["note"]["state"] == "ready"
    assert calls == []                                               # rg 를 부르지 않는다
    off = _branch_chunk("IntegrityErrorEquipVO", "all")             # 같은 판에서 전체 탭은 찾는다 — 시험이 무는지
    assert calls and off["note"]["state"] == "ready"


def test_drop_branch_skips_the_contributor():
    for tab in ("all", "file"):
        assert "branch" in searchstream.select(searchq.parse("Foo"), tab)
        assert "branch" not in searchstream.select(searchq.parse("Foo"), tab, searchstream.parse_drop(tab, "branch"))
    assert searchstream.DROP_KEYS["all"][-1] == "branch" and searchstream.DROP_KEYS["file"][-1] == "branch"
    assert searchstream.FILE_REPO_SUB["branch"] == branchsearch.BRANCH_SUB == "edge-changes"


def test_team_mode_has_no_branch_contributor(monkeypatch):
    assert "branch" in [c.name for c in searchstream.contributors()]
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    assert "branch" not in [c.name for c in searchstream.contributors()]


def test_state_building_ready_stale(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch, sync=False)
    _slow(monkeypatch, "branch")
    assert branchsearch.state() == branchsearch.State("building", None)
    br = _branch_chunk("IntegrityErrorEquipVO")
    assert br["items"] == [] and br["error"] is None and br["asof"] is None
    assert br["note"]["state"] == "building" and br["note"]["searched"] == {"branch": 0, "worktree": 0}

    sync_index(["changes"])
    assert branchsearch.state().state == "ready"
    assert _branch_chunk("IntegrityErrorEquipVO")["items"]

    def broken(*a, **kw):
        raise changesrc.GitFailure("for-each-ref 실패")
    monkeypatch.setattr(changesrc, "list_refs", broken)
    assert "GitFailure" in sync_index(["changes"])["sources"]["changes"]["error"]
    st = branchsearch.state()
    assert st.state == "stale" and st.manifest is not None
    br = _branch_chunk("IntegrityErrorEquipVO")
    assert br["note"]["state"] == "stale" and br["items"]                    # 행은 지난 목록으로


def test_retry_note_when_trailing_punct_is_stripped(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch, "branch")
    br = _branch_chunk("IntegrityErrorEquipVO.")
    assert br["note"]["retry"] == {"kind": "strip", "from": "IntegrityErrorEquipVO.", "to": "IntegrityErrorEquipVO"}
    assert br["items"] and "q=IntegrityErrorEquipVO#" in br["items"][0]["href"]


def test_loose_rows_carry_loose_grade(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch, "branch")
    br = _branch_chunk("IntegrityErrorEquipVO public")                     # 차례가 바뀐 낱말 줄
    assert br["note"]["retry"]["kind"] == "loose"
    it = br["items"][0]
    assert it["loose"] is True and it["grade"] == searchstream.LOOSE_GRADE and "q=" not in it["href"]


def test_bad_regex_is_chunk_error(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch, "branch")
    br = _branch_chunk("(", mode="re")
    assert br["error"].startswith("정규식 오류") and br["items"] == []
    assert br["note"]["state"] == "ready"


def test_path_scope_applies_to_repo_paths(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch, "branch")
    q = "class|말|한글"
    every = _branch_chunk(q, mode="re")["items"]
    assert {it["tail"].split("/")[0] for it in every} >= {"webapp-manager", "docs"}     # 시험이 무는지
    web = _branch_chunk(q, mode="re", g="/webapp-manager")["items"]
    assert web and all(it["tail"].startswith("webapp-manager/") for it in web)
    assert all("g=" in it["href"] for it in web)
    docs = _branch_chunk(q, mode="re", g="docs")["items"]
    assert docs and all(it["tail"].startswith("docs/") for it in docs)
    assert 'docs/한글 "인용" 문서 2.md' in {it["tail"] for it in docs}


@pytest.mark.parametrize("q", ["^", ".*", r"\s*"])
def test_regex_matching_empty_lines_yields_no_filler_rows(tmp_path, monkeypatch, q):    # Review Focus 1
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch, "branch")
    man = branchsearch.load_manifest()
    kept = sum(f["kept"] for s in man.slots for f in s["files"])
    br = _branch_chunk(q, mode="re")
    assert br["error"] is None
    assert all(it["loc"].strip() for it in br["items"])
    assert len(br["items"]) <= kept


def test_branch_rows_survive_an_ignore_file_in_the_slot(tmp_path, monkeypatch):           # Review Focus 2
    _edge(tmp_path, monkeypatch)
    man = branchsearch.load_manifest()
    site = next(s for s in man.slots if s["label"] == "for-site")
    assert os.path.isfile(os.path.join(branchsearch.changes_dir(), site["slot"], ".ignore"))   # 전제 — 슬롯에 든 무시 파일
    _slow(monkeypatch, "branch")
    br = _branch_chunk("IntegrityErrorEquipVO")
    assert [it["tail"] for it in br["items"]] == [VO]


def test_search_with_old_manifest_survives_a_round_that_retires_its_slot(tmp_path, monkeypatch):  # Review Focus 4
    e = _edge(tmp_path, monkeypatch)
    m1 = branchsearch.load_manifest()
    old = next(s["slot"] for s in m1.slots if s["label"] == "for-site")
    e.run("checkout", "-q", "for-site")
    e.run("commit", "-q", "--allow-empty", "-m", "for-site 앞으로")
    e.run("checkout", "-q", "develop")
    e.run("push", "-q", "origin", "for-site")
    sync_index(["changes"])
    m2 = branchsearch.load_manifest()
    assert old in {r["slot"] for r in m2.retired} and old not in {s["slot"] for s in m2.slots}
    errs = []
    hits = branchsearch.grep_slots(m1, "IntegrityErrorEquipVO", 50, err=errs)
    assert hits and errs == []
    assert hits[0][0].startswith(old + "/")


def test_grep_slots_skips_a_slot_dir_that_vanished(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    m = branchsearch.load_manifest()
    gone = next(s["slot"] for s in m.slots if s["label"] == "for-site")
    import shutil
    shutil.rmtree(os.path.join(branchsearch.changes_dir(), gone))
    errs = []
    assert branchsearch.grep_slots(m, "IntegrityErrorEquipVO", 50, err=errs) == [] and errs == []
    assert branchsearch.grep_slots(m, "linkBranch|wtOnly", 50, err=errs, regex=True)   # 남은 슬롯은 찾는다
    assert errs == []


def test_develop_code_chunk_is_unchanged_by_the_branch_contributor(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    _slow(monkeypatch)
    with_branch = next(ch for ch in _chunks("Keep") if ch["contrib"] == "code")
    _slow(monkeypatch, *(c.name for c in _REAL if c.name != "branch"))
    chunks = _chunks("Keep")
    assert "branch" not in {ch["contrib"] for ch in chunks}
    without = next(ch for ch in chunks if ch["contrib"] == "code")
    assert with_branch["items"] and with_branch["items"] == without["items"]
    assert with_branch["error"] == without["error"] and with_branch["note"] == without["note"]


def test_branch_contributor_never_calls_git(tmp_path, monkeypatch):
    _edge(tmp_path, monkeypatch)
    argv = []
    real_run, real_popen = subprocess.run, subprocess.Popen

    def run(args, *a, **kw):
        argv.append(list(args))
        return real_run(args, *a, **kw)

    def popen(args, *a, **kw):
        argv.append(list(args))
        return real_popen(args, *a, **kw)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", popen)
    items, asof, err, note = searchstream._branch(_ctx("IntegrityErrorEquipVO"))
    assert items and err is None and note["state"] == "ready"
    assert argv and all(os.path.basename(a[0]) != "git" for a in argv)          # rg 만 떴다
