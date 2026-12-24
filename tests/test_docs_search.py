"""관제소 문서 검색 판 2(이슈 #2203) — 본문 색인의 문서 종류 `doc`, 색인기 원천 `docs`·`manual`.

계획 `plans/2026-12-01-console-docs-search-2203-plan.md`, 설계 `specs/2026-11-10-console-docs-1611-design.md`
6절·10절. 매뉴얼은 가짜 제공자로 잰다(핵심은 EdgeSquare 플러그인을 모른다)."""
import datetime
import json
import os

import pytest

import codecache
import docs_page
import docsections
import indexer
import plugin_registry
import search
import searchpreview
import searchq
import searchrank
import searchstream
import textindex
from helpers import sync_index


@pytest.fixture(autouse=True)
def _roomy_deadlines(monkeypatch):
    """진짜 기여자의 먼저 보내는 때를 넉넉히 편다 — 행의 수와 순서를 보는 시험이 부하 걸린 머지 게이트에서 먼저 온 조각이
    끼어 흔들리지 않게(이슈 #20119). 그 동작 자체는 `test_search_stream.py` 가 본다."""
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(soft_ms=max(c.soft_ms, 5000)) for c in searchstream.CONTRIBUTORS))


def _put(kind, key, title, body="", meta=None):
    conn = indexer.connect_rw()
    try:
        indexer.upsert_doc(conn, kind, key, title=title, body=body, meta=meta)
        conn.commit()
    finally:
        conn.close()


# ── Task 1: 종류·대역·상태 ─────────────────────────────────────────────────────

def test_doc_kinds_live_in_their_own_rowid_band():
    _put(textindex.KIND_ISSUE, "i:1", "띠바늘 이슈")
    _put(textindex.doc_kind("guide"), "doc:a.html", "띠바늘 안내")
    _put(textindex.KIND_TALK, "t:x", "", body="띠바늘 대화")
    conn = indexer.connect_rw()
    ids = dict(conn.execute("SELECT key, id FROM doc"))
    conn.close()
    assert ids["i:1"] < textindex.DOC_ID_BASE <= ids["doc:a.html"] < textindex.TALK_ID_BASE <= ids["t:x"]
    assert textindex._rowid_range((textindex.doc_kind("guide"), textindex.KIND_MANUAL)) == \
        (textindex.DOC_ID_BASE, textindex.TALK_ID_BASE)
    assert textindex._rowid_range(textindex.CONSOLE_KINDS) == (1, textindex.DOC_ID_BASE)


def test_doc_source_names():
    assert textindex.source_of(textindex.KIND_MANUAL) == "manual"
    assert textindex.source_of(textindex.doc_kind("canon")) == "docs"
    assert textindex.source_of(textindex.KIND_ISSUE) == "tracker"


def test_doc_state_and_body():
    assert textindex.doc_state().missing is True
    _put(textindex.doc_kind("ops"), "doc:x.md#a", "절", body="절 본문")
    st = textindex.doc_state()
    assert st.kinds == ("doc:ops",) and st.asof == {"docs": None, "manual": None} and st.note == {}
    assert textindex.doc_body("doc:x.md#a") == "절 본문" and textindex.doc_body("없다") is None


def test_provider_method_is_optional(monkeypatch):
    class P:
        pass
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", P())
    assert plugin_registry.provider_method("docs", "search_sections") is None and not textindex.manual_on()
    P.search_sections = lambda self, since=None: None
    assert callable(plugin_registry.provider_method("docs", "search_sections")) and textindex.manual_on()


# ── Task 3: 색인기 원천 docs·manual ───────────────────────────────────────────

_INDEX_TOML = """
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


@pytest.fixture
def docs_dir(tmp_path, monkeypatch):
    d = tmp_path / "d"
    d.mkdir()
    (d / "index.toml").write_text(_INDEX_TOML, encoding="utf-8")
    (d / "g.html").write_text(
        "<html><head><title>머지 큐 안내</title></head><body><p>머지 큐를 쓰는 법</p>"
        '<h2 id="a">머지 큐 다루기</h2><p>큐를 본다</p><h2 id="b">멈춘 큐</h2><p>멈춘 큐를 다시 돌린다</p>'
        "</body></html>", encoding="utf-8")
    (d / "c.md").write_text("# 정본\n\n머리말\n\n## 첫 절\n본문\n### 둘째\n글", encoding="utf-8")
    monkeypatch.setattr(docs_page, "INDEX_ROOT", str(d))
    return d


def _rows():
    conn = indexer.connect_rw()
    try:
        return {k: (kind, i, json.loads(m or "{}")) for k, kind, i, m in conn.execute("SELECT key, kind, id, meta FROM doc")}
    finally:
        conn.close()


def test_docs_source_indexes_doc_and_section_rows(docs_dir):
    sync_index(["docs"])
    got = _rows()
    assert got["doc:g.html"][0] == "doc:guide" and got["doc:g.html#a"][0] == "doc:guide"
    assert got["doc:c.md"][0] == "doc:canon" and got["doc:c.md#둘째"][2]["parent"] == "첫 절"
    assert got["doc:c.md"][2]["n"] == 2 and got["doc:g.html"][2]["word"] == "안내서"


def test_doc_row_fields(docs_dir):
    sync_index(["docs"])
    conn = indexer.connect_rw()
    try:
        row = dict(zip(("title", "label", "body", "href"), conn.execute(
            "SELECT title, label, body, href FROM doc WHERE key = 'doc:g.html#b'").fetchone()))
        doc = conn.execute("SELECT title, body, href FROM doc WHERE key = 'doc:g.html'").fetchone()
    finally:
        conn.close()
    assert row == {"title": "멈춘 큐", "label": "멈춘 큐", "body": "멈춘 큐를 다시 돌린다",
                   "href": "/docs/console/g.html#b"}
    assert doc == ("머지 큐 안내", "머지 큐를 쓰는 법", "/docs/console/g.html")
    meta = _rows()["doc:g.html"][2]
    assert meta["secs"] == [["머지 큐 다루기", "a", ""], ["멈춘 큐", "b", ""]] and meta["file"] == "g.html"
    assert all(v[1] >= textindex.DOC_ID_BASE for v in _rows().values())


def test_unlisted_doc_goes_to_unsorted_and_flat_without_index(docs_dir):
    (docs_dir / "x.md").write_text("# 밖\n\n## 절\n글", encoding="utf-8")
    sync_index(["docs"])
    assert _rows()["doc:x.md"][0] == "doc:unsorted" and _rows()["doc:x.md"][2]["word"] == "문서"
    (docs_dir / "index.toml").unlink()
    sync_index(["docs"])                                            # 첫 회차는 배포 틈으로 보고 건넌다
    sync_index(["docs"])                                            # 둘째 회차에도 없으면 정말 뺀 것이다
    assert {v[0] for k, v in _rows().items()} == {"doc:all"}


def test_unchanged_files_are_not_read(docs_dir, monkeypatch):
    sync_index(["docs"])
    calls = []
    monkeypatch.setattr(docsections, "doc_info", lambda p: calls.append(p))
    sync_index(["docs"])
    assert calls == []


def test_redeploy_touch_keeps_rowids(docs_dir):
    sync_index(["docs"])
    before = {k: v[1] for k, v in _rows().items()}
    for p in docs_dir.iterdir():
        os.utime(p, ns=(p.stat().st_mtime_ns + 10**9,) * 2)   # 배포처럼 서명만 바뀐다
    sync_index(["docs"])
    assert {k: v[1] for k, v in _rows().items()} == before


def test_changed_section_only_and_vanished_removed(docs_dir):
    sync_index(["docs"])
    ids = {k: v[1] for k, v in _rows().items()}
    (docs_dir / "c.md").write_text("# 정본\n\n머리말\n\n## 첫 절\n바뀐 본문\n", encoding="utf-8")
    sync_index(["docs"])
    got = _rows()
    assert "doc:c.md#둘째" not in got and got["doc:c.md#첫-절"][1] != ids["doc:c.md#첫-절"]
    assert got["doc:g.html#a"][1] == ids["doc:g.html#a"]
    (docs_dir / "c.md").unlink()
    sync_index(["docs"])
    assert not [k for k in _rows() if k.startswith("doc:c.md")] and "doc:g.html" in _rows()


def test_missing_docs_dir_is_an_error_not_a_wipe(docs_dir, monkeypatch):
    sync_index(["docs"])
    monkeypatch.setattr(docs_page, "INDEX_ROOT", str(docs_dir / "없다"))
    res = sync_index(["docs"])
    assert res["sources"]["docs"]["error"] and "doc:g.html" in _rows()


def test_empty_docs_dir_mid_deploy_deletes_nothing(docs_dir):
    """리뷰 반영 — 배포는 `rm -rf docs && cp -r` 이다. 폴더는 있는데 문서가 0편인 틈의 회차는 지우지 않는다."""
    sync_index(["docs"])
    before = _rows()
    for p in docs_dir.iterdir():
        p.unlink()
    sync_index(["docs"])
    assert _rows() == before
    sync_index(["docs"])                                            # 다음 회차에도 비어 있으면 정말 비운 것이다
    assert _rows() == {}


def test_index_list_gone_mid_deploy_keeps_rows_and_kinds(docs_dir):
    """목록표(`index.toml`)가 있던 자리에서 사라진 틈 — 묶음이 「분류 안 됨」으로 뒤집히거나 지워지지 않는다."""
    sync_index(["docs"])
    before = _rows()
    (docs_dir / "index.toml").unlink()
    (docs_dir / "c.md").unlink()                                    # 아직 안 깔린 파일
    sync_index(["docs"])
    assert _rows() == before
    (docs_dir / "index.toml").write_text(_INDEX_TOML, encoding="utf-8")
    sync_index(["docs"])                                            # 목록표가 돌아오면 정말 없는 문서는 지운다
    assert {k.split("#")[0] for k in _rows()} == {"doc:g.html"}


def test_docs_source_respects_slice_budget(docs_dir, monkeypatch):
    monkeypatch.setattr(indexer, "_slice_over", lambda: True)
    res = sync_index(["docs"])["sources"]["docs"]
    assert res["more"] is True and {k.split("#")[0] for k in _rows()} == {"doc:g.html"}
    assert textindex.doc_state().asof["docs"] is None              # 끝까지 돌지 않은 회차는 asof 를 세우지 않는다
    for _ in range(5):                                              # 회차마다 적어도 한 문서씩 나아간다
        if not sync_index(["docs"])["sources"]["docs"]["more"]:
            break
    assert {k.split("#")[0] for k in _rows()} == {"doc:g.html", "doc:c.md"}
    assert textindex.doc_state().asof["docs"] is not None


def test_docs_source_runs_in_once_but_manual_does_not():
    assert "docs" not in indexer.CONSOLE_ONLY and "manual" in indexer.CONSOLE_ONLY
    assert [s.name for s in indexer.sources()][:4] == ["tracker", "reports", "docs", "manual"]


class FakeManual:  # 가짜 제공자 — Task 2 반환 꼴
    def __init__(self, rows, partial=False):
        self.rows, self.partial, self.calls = rows, partial, 0

    def search_sections(self, since=None):
        self.calls += 1
        sig = str(len(self.rows)) + str(self.partial)
        return {"sig": sig, "rows": None if since == sig else self.rows, "partial": self.partial,
                "brands": [{"key": "b1", "label": "B1"}]}


def _mrow(i, title, body="본문"):
    return {"id": f"{i:020d}", "title": title, "body": body, "level": 2, "doc": "가이드",
            "href": f"/docs/b1/g.html#s{i}", "brands": [{"key": "b1", "label": "B1", "href": f"/docs/b1/g.html#s{i}"}]}


def test_manual_rows_follow_provider_signature(monkeypatch):
    p = FakeManual([_mrow(1, "설치"), _mrow(2, "백업")])
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", p)
    sync_index(["manual"])
    sync_index(["manual"])
    assert {k for k in _rows() if k.startswith("doc:m:")} == {"doc:m:" + "0" * 19 + "1", "doc:m:" + "0" * 19 + "2"}
    p.rows = [_mrow(1, "설치")]
    sync_index(["manual"])
    assert {k for k in _rows() if k.startswith("doc:m:")} == {"doc:m:" + "0" * 19 + "1"}
    row = _rows()["doc:m:" + "0" * 19 + "1"]
    assert row[0] == textindex.KIND_MANUAL and row[2]["word"] == "매뉴얼" and row[2]["brands"][0]["key"] == "b1"
    assert textindex.doc_state().note == {"brands": [{"key": "b1", "label": "B1"}], "partial": False}


def test_same_manual_signature_writes_nothing(monkeypatch):
    p = FakeManual([_mrow(1, "설치")])
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", p)
    sync_index(["manual"])
    res = sync_index(["manual"])["sources"]["manual"]
    assert res["skipped"] is True and res["written"] == 0 and p.calls == 2


def test_partial_manual_round_deletes_nothing(monkeypatch):
    p = FakeManual([_mrow(1, "설치"), _mrow(2, "백업")])
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", p)
    sync_index(["manual"])
    p.rows, p.partial = [_mrow(1, "설치")], True
    sync_index(["manual"])
    assert len([k for k in _rows() if k.startswith("doc:m:")]) == 2


def test_manual_provider_error_keeps_rows(monkeypatch):
    p = FakeManual([_mrow(1, "설치")])
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", p)
    sync_index(["manual"])

    def boom(since=None):
        raise OSError("못 읽음")
    monkeypatch.setattr(p, "search_sections", boom)
    res = sync_index(["manual"])
    assert res["sources"]["manual"]["error"] and "doc:m:" + "0" * 19 + "1" in _rows()


def test_manual_rows_survive_runs_without_provider(monkeypatch, docs_dir):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", FakeManual([_mrow(1, "설치")]))
    sync_index(["manual"])
    monkeypatch.delitem(plugin_registry.PROVIDERS, "docs")
    res = sync_index()                                       # 제공자 없는 회차(docs 원천 포함)
    assert not res["sources"]["manual"]["error"] and "doc:m:" + "0" * 19 + "1" in _rows()
    assert indexer.main(["once", "--only", "docs"]) == 0 and "doc:m:" + "0" * 19 + "1" in _rows()


# ── Task 5: 검색 기여자 doc 와 탭·거르기 ─────────────────────────────────────────

def _mark(*names):
    """그 원천의 첫 회차가 끝난 것으로 세운다."""
    conn = indexer.connect_rw()
    try:
        for name in names:
            indexer.mark_source(conn, name)
        conn.commit()
    finally:
        conn.close()


def _stream(q, tab="all", **kw):
    return [json.loads(b) for b in searchstream.response(q, tab, **kw) if b.strip()]


def _doc_chunk(q, tab="all", **kw):
    return next(ch for ch in _stream(q, tab, **kw) if ch["contrib"] == "doc")


def _doc_items(q, tab="all", **kw):
    return _doc_chunk(q, tab, **kw)["items"]


@pytest.fixture
def no_manual(monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "docs", raising=False)


@pytest.fixture
def doc_index(docs_dir, no_manual):
    sync_index(["docs"])
    _mark("manual")
    return docs_dir


def test_doc_rows_carry_group_word_and_open_the_section(doc_index):
    it = next(r for r in _doc_items("멈춘", "doc") if r["key"] == "doc:g.html#b")
    assert it["kind"] == "doc:guide" and it["href"] == "/docs/console/g.html#b"
    assert it["doc"]["word"] == "안내서" and it["doc"]["title"] == "머지 큐 안내"
    assert it["doc"]["file"] == "g.html" and it["doc"]["src"] == "f:claude:tools/watchdog/docs/g.html"
    doc = next(r for r in _doc_items("머지 큐", "doc") if r["key"] == "doc:g.html")
    assert doc["tail"] == "절 2" and doc["doc"]["n"] == 2 and doc["doc"]["of"] is None


def test_doc_tab_groups_do_not_starve_each_other(monkeypatch):
    # 정본 절 400개가 「바늘」 본문 맞음(BODY_K 150 넘게), 안내서 절 3개·매뉴얼 절 3개는 그보다 먼저(낮은 rowid) 들어갔다
    for i in range(3):
        _put(textindex.doc_kind("guide"), f"doc:g.html#{i}", f"안내 {i}", body="바늘 안내")
        _put(textindex.KIND_MANUAL, f"doc:m:{i:020d}", f"매뉴얼 {i}", body="바늘 매뉴얼",
             meta={"word": "매뉴얼", "doc": "가이드", "brands": [{"key": "b1", "label": "B1", "href": "/x"}]})
    for i in range(400):
        _put(textindex.doc_kind("canon"), f"doc:c.md#{i}", f"정본 {i}", body="바늘 정본")
    _mark("docs", "manual")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", FakeManual([]))
    kinds = [r["kind"] for r in _doc_items("바늘", "doc")]
    assert kinds.count("doc:guide") == 3 and kinds.count("doc:manual") == 3
    assert kinds.index("doc:guide") < kinds.index("doc:manual") < kinds.index("doc:canon")


def _counts(rows):
    out = {}
    for r in rows:
        out[r["kind"]] = out.get(r["kind"], 0) + 1
    return out


def test_doc_tab_chunk_divides_rows_fairly_across_groups(monkeypatch):
    """리뷰 반영 — 조각은 `LIMIT` 행에서 잘린다. 묶음을 순위 순으로 이어 붙인 뒤 자르면 앞 묶음이 다 먹고 뒤 묶음
    (감사 기록 등)은 0이 된다. 맞음이 있는 묶음마다 차례로 한 줄씩 나눠 받고, 다 못 쓴 몫은 남은 묶음이 쓴다."""
    for i in range(60):
        _put(textindex.doc_kind("guide"), f"doc:g.html#{i}", f"안내 {i}", body="바늘 안내")
        _put(textindex.KIND_MANUAL, f"doc:m:{i:020d}", f"매뉴얼 {i}", body="바늘 매뉴얼",
             meta={"word": "매뉴얼", "doc": "가이드", "brands": [{"key": "b1", "label": "B1", "href": "/x"}]})
    for i in range(10):
        _put(textindex.doc_kind("canon"), f"doc:c.md#{i}", f"정본 {i}", body="바늘 정본")
        _put(textindex.doc_kind("record"), f"doc:r.md#{i}", f"기록 {i}", body="바늘 기록")
    _mark("docs", "manual")
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", FakeManual([]))
    ch = _doc_chunk("바늘", "doc")
    assert _counts(ch["items"]) == {"doc:guide": 15, "doc:manual": 15, "doc:canon": 10, "doc:record": 10}
    kinds = [r["kind"] for r in ch["items"]]
    assert kinds == sorted(kinds, key=lambda k: searchrank.DOC_GROUPS.index(k[4:]))   # 순서 계약은 그대로
    assert search.INDEX_CUT_NOTICE in (ch["error"] or "")


def test_doc_tab_expanded_sections_count_in_their_group_share(monkeypatch):
    """제목이 맞은 안내서 아래 펼친 절도 조각 행이다 — 그 묶음 몫 안에서 센다(정본을 밀어내지 않는다)."""
    secs = [[f"절 {i}", f"s{i}", None] for i in range(40)]
    _put(textindex.doc_kind("guide"), "doc:g.html", "바늘 안내서",
         meta={"word": "안내서", "doc": "바늘 안내서", "file": "g.html", "n": 40, "secs": secs})
    for i in range(30):
        _put(textindex.doc_kind("canon"), f"doc:c.md#{i}", f"바늘 정본 {i}")
    _mark("docs", "manual")
    ch = _doc_chunk("바늘", "doc")
    got = _counts(ch["items"])
    assert got == {"doc:guide": 25, "doc:canon": 25}
    keys = [r["key"] for r in ch["items"]]
    assert keys[0] == "doc:g.html" and keys[1:25] == [f"doc:g.html#s{i}" for i in range(24)]   # 절은 제 문서 행 바로 뒤
    assert search.INDEX_CUT_NOTICE in (ch["error"] or "")


def test_doc_tab_no_cut_notice_when_everything_fits(doc_index):
    assert search.INDEX_CUT_NOTICE not in (_doc_chunk("머지 큐", "doc")["error"] or "")


def test_all_tab_top15_has_at_most_five_doc_rows(no_manual):
    for i in range(12):
        _put(textindex.doc_kind("guide"), f"doc:g{i}.html", f"머지 안내 {i}")
    for i in range(12):
        _put(textindex.KIND_ISSUE, f"i:{i + 1}", f"머지 이슈 {i}")
    _mark("docs", "manual", "tracker")
    chunks = _stream("머지", "all")
    assert len(next(ch for ch in chunks if ch["contrib"] == "doc")["items"]) == searchstream.DOC_ALL_MAX
    rows = [it | {"_c": ch["contrib"]} for ch in chunks for it in ch["items"]]
    top = [r for r in searchrank.rank(rows, "머지") if not (r["_c"] in ("text", "doc") and (r["grade"] or 0) >= 2)][:15]
    assert sum(1 for r in top if r["kind"].startswith("doc:")) <= 5


def test_manual_rows_hidden_when_provider_off(monkeypatch, no_manual):
    _put(textindex.KIND_MANUAL, "doc:m:" + "0" * 19 + "1", "설치 바늘", meta={"word": "매뉴얼", "doc": "가이드"})
    _mark("docs", "manual")
    assert not [r for r in _doc_items("설치 바늘", "doc") if r["kind"] == textindex.KIND_MANUAL]
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", FakeManual([]))
    got = [r for r in _doc_items("설치 바늘", "doc") if r["kind"] == textindex.KIND_MANUAL]
    assert len(got) == 1 and got[0]["doc"]["word"] == "매뉴얼" and got[0]["doc"]["title"] == "가이드"


def test_doc_building_notice_until_first_docs_round(no_manual):
    _put(textindex.doc_kind("guide"), "doc:g.html", "바늘")
    ch = _doc_chunk("바늘", "doc")
    assert ch["items"] == [] and searchstream.DOC_BUILDING in (ch["error"] or "")


def test_failing_manual_source_is_not_building_forever(docs_dir, monkeypatch):
    """리뷰 반영 — 제공자가 첫 회차부터 매번 던지면 `manual` 의 asof 는 끝내 None 이다. 그것을 「처음 한 번 싣는 중」으로
    보이면 안내가 영영 붙는다 — 실패한 원천은 실패 안내를 단다(그 원천의 행은 여전히 안 낸다)."""
    p = FakeManual([])

    def boom(since=None):
        raise OSError("못 읽음")
    monkeypatch.setattr(p, "search_sections", boom)
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", p)
    sync_index(["docs", "manual"])
    sync_index(["manual"])
    ch = _doc_chunk("머지 큐", "doc")
    assert searchstream.DOC_BUILDING not in (ch["error"] or "")
    assert "못 읽음" in (ch["error"] or "") and ch["error"].startswith(searchstream.DOC_FAILED.split("{")[0])
    assert any(r["key"] == "doc:g.html" for r in ch["items"])          # 관제소 문서는 그대로 나온다


def test_doc_tab_lists_every_section_under_a_title_matched_guide(doc_index):
    rows = _doc_items("머지 큐", "doc")
    kids = [r["key"] for r in rows if (r["doc"] or {}).get("of") == "doc:g.html"]
    assert kids == ["doc:g.html#a", "doc:g.html#b"]                 # 「멈춘 큐」 는 머리에 말이 없어도 선다
    keys = [r["key"] for r in rows]
    assert keys.index("doc:g.html") + 1 == keys.index("doc:g.html#a")    # 절 행은 제 문서 행 바로 뒤
    assert keys.count("doc:g.html#a") == 1
    # 전체 탭은 절을 펼치지 않는다
    assert not [r for r in _doc_items("머지 큐", "all") if (r["doc"] or {}).get("of")]


def test_doc_tab_group_and_brand_filters(doc_index, monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", FakeManual([]))
    one = [{"key": "b1", "label": "B1", "href": "/a"}]
    _put(textindex.KIND_MANUAL, "doc:m:" + "0" * 19 + "1", "정본 매뉴얼 하나",
         meta={"word": "매뉴얼", "doc": "가이드", "brands": one})
    _put(textindex.KIND_MANUAL, "doc:m:" + "0" * 19 + "2", "정본 매뉴얼 둘",
         meta={"word": "매뉴얼", "doc": "가이드", "brands": one + [{"key": "b2", "label": "B2", "href": "/b"}]})
    assert [r for r in _doc_items("정본", "doc") if r["kind"] == "doc:canon"]
    assert not [r for r in _doc_items("정본", "doc", drop="canon") if r["kind"] == "doc:canon"]
    man = [r["key"] for r in _doc_items("정본", "doc", drop="brand:b1") if r["kind"] == textindex.KIND_MANUAL]
    assert man == ["doc:m:" + "0" * 19 + "2"]
    assert searchstream.parse_drop("doc", "guide,brand:B!,zz") == {"guide"}
    assert searchstream.parse_drop("doc", "guide,brand:b1,type") == {"guide", "brand:b1"}


def test_doc_chunk_note_lists_groups(doc_index, monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "docs", FakeManual([]))
    _put(textindex.KIND_MANUAL, "doc:m:" + "0" * 19 + "1", "정본 매뉴얼", meta={"word": "매뉴얼", "doc": "가이드"})
    note = _doc_chunk("정본", "doc")["note"]
    assert note["kind"] == "doc" and note["groups"] == ["guide", "manual", "canon"] and note["brands"] == []


def test_scope_and_console_prefix_skip_docs():
    assert "doc" not in searchstream.select(searchq.parse("머지"), "all", scope=codecache.path_scope("src"))
    assert "doc" not in searchstream.select(searchq.parse("?머지"), "all")
    assert "doc" in searchstream.select(searchq.parse("머지"), "all")
    assert searchstream.select(searchq.parse("머지"), "doc") == {"name", "doc"}


def test_quoted_query_on_the_doc_tab_reads_doc_bodies(doc_index):
    """정확히 「"…"」 는 본문만 찾는다 — 문서 탭에서 치면 그 본문은 문서 본문이다(문서 기여자만, 이름 색인은 안 묻는다).
    전체 탭도 제자리에서 찾고, 본문 탭은 코드 본문만이다."""
    assert searchstream.select(searchq.parse('"머지"'), "doc") == {"doc"}
    assert "doc" in searchstream.select(searchq.parse('"머지"'), "all")          # 전체 탭도 그 탭에 남아 문서까지 찾는다(이슈 #20646)
    assert searchstream.select(searchq.parse('"머지"'), "body") == {"code", "branch"}
    assert "doc:g.html#b" in [r["key"] for r in _doc_items('"멈춘"', "doc")]


def test_index_toml_groups_are_doc_drop_keys():
    groups, _ = docs_page.load_index(docs_page.CONSOLE_DIR)
    assert {g["key"] for g in groups} | {docs_page.UNSORTED["key"]} <= set(searchstream.DROP_KEYS["doc"])


# ── Task 8: 미리보기 몸통 ─────────────────────────────────────────────────────

def test_preview_of_a_section_shows_text_then_section_list_without_empty_day(doc_index):
    """결정 16 — 절 행은 맞은 낱말 둘레의 글이 먼저, 그다음 절 목록(줄마다 그 절 링크). 고친 날 값이 없으면 칸이 없다(10.4)."""
    body = searchpreview.render({"key": ["doc:g.html#b"], "href": ["/docs/console/g.html#b"], "q": ["멈춘"]})
    assert body.index("멈춘") < body.index("이 문서의 절 2")
    assert "이 문서의 절 2 — 누르면 그 절로 간다" in body
    assert 'href="/docs/console/g.html#a"' in body and "고친 날" not in body
    assert 'href="/code/claude/main/blob/tools/watchdog/docs/g.html"' in body and "원문은 코드 화면" in body


def test_preview_of_a_doc_lists_sections_first_then_lead(doc_index):
    body = searchpreview.render({"key": ["doc:g.html"], "kind": ["doc:guide"], "q": ["머지"]})
    assert body.index("이 문서의 절 2") < body.index('href="/docs/console/g.html#b"') < body.index("머지 큐를 쓰는 법")
    assert "고친 날" not in body


def test_preview_day_when_status_has_it(doc_index, docs_dir, monkeypatch):
    year = datetime.date.today().year
    (docs_dir / ".status.json").write_text('{"docs": {"g.html": {"modified": "%d-11-08"}}}' % year, encoding="utf-8")
    monkeypatch.setattr(docs_page, "CONSOLE_DIR", str(docs_dir))
    assert "고친 날 11-08" in searchpreview.render({"key": ["doc:g.html"], "q": ["머지"]})


def test_preview_of_a_manual_row_links_every_brand():
    """설계 10.2 2항 — 매뉴얼 행은 맞은 글 둘레와 브랜드별 열기 링크(주소 그대로, 이스케이프). 고친 날 칸은 없다."""
    key = "doc:m:" + "0" * 19 + "7"
    _put(textindex.KIND_MANUAL, key, "설치 절", body="앞말 " * 30 + "설치는 이렇게 한다",
         meta={"word": "매뉴얼", "doc": "설치 안내", "brands": [
             {"key": "b1", "label": "B1", "href": "/docs/b1/a.html#x"},
             {"key": "b2", "label": "B&2", "href": "/docs/b2/a.html?x=1&y=2#x"}]})
    body = searchpreview.render({"key": [key], "q": ["설치"]})
    assert "B1 에서 열기" in body and "B&amp;2 에서 열기" in body
    assert 'href="/docs/b1/a.html#x"' in body and 'href="/docs/b2/a.html?x=1&amp;y=2#x"' in body
    assert "설치는 이렇게" in body and body.count("앞말") <= 2          # 맞은 낱말 여섯 글자 앞에서 시작한다
    assert "고친 날" not in body


def test_preview_and_hub_links_carry_the_base_path(doc_index, monkeypatch):
    """팀 콘솔의 경로 접두(`config.BASE_PATH`) — 미리보기의 절·원문·브랜드 링크와 허브 「본문에서 찾기」 단추가 접두를 단다.
    콘솔 안 경로가 아닌 브랜드 주소는 링크로 내지 않는다."""
    import config
    monkeypatch.setattr(config, "BASE_PATH", "/wd")
    body = searchpreview.render({"key": ["doc:g.html#a"], "q": ["큐"]})
    assert 'href="/wd/docs/console/g.html#a"' in body and 'href="/wd/code/claude/' in body
    key = "doc:m:" + "0" * 19 + "2"
    _put(textindex.KIND_MANUAL, key, "설치 절", body="설치", meta={"word": "매뉴얼", "doc": "설치 안내", "brands": [
        {"key": "b1", "label": "B1", "href": "/docs/b1/a.html#x"},
        {"key": "b2", "label": "B2", "href": "//evil.example/x"}]})
    body = searchpreview.render({"key": [key], "q": ["설치"]})
    assert 'href="/wd/docs/b1/a.html#x"' in body and "evil" not in body
    assert 'href="/wd/search?tab=doc&amp;q=' in docs_page._body_button("백업")


def test_preview_of_a_missing_doc_is_empty(doc_index):
    assert searchpreview.render({"key": ["doc:없다.md#x"], "q": ["x"]}) == ""


# ── Task 9: 허브 「본문에서 찾기」 ─────────────────────────────────────────────

def _hub_fn(name):
    import ui
    src = ui.DOCS_HUB_JS
    i = src.index(f"function {name}(")
    return src[i:src.index("\n  }\n", i) + 4]


def test_hub_enter_rule_and_label():
    """결정 36 — Enter 는 고른 줄이 있으면 그 줄을 열고, 없으면 본문에서 찾는다. 단추 글은 친 말을 담는다(결정 30)."""
    from test_search_js import _node
    got = _node(_hub_fn("bodyLabel") + "\n" + _hub_fn("enterAct") + """
    console.log(JSON.stringify([enterAct(-1, 3), enterAct(0, 3), enterAct(0, 0), bodyLabel(''), bodyLabel('  '), bodyLabel('백업'), bodyLabel(' 백업 ')]));""")
    assert got == ["body", "open", "body", "본문에서 찾기", "본문에서 찾기", "본문에서 「백업」 찾기", "본문에서 「백업」 찾기"]


# ── Task 11: 설계 10.5 낱말 맞음 사실 ─────────────────────────────────────────

def test_word_matching_facts():
    """설계 10.5 에 적은 낱말 맞음 사실 — 문서 기여자와 같은 `textindex.search` 를 한 묶음 종류로 묻는다.
    ① 「백업」은 낱말 접두(`"백업"*`)라 「백업과」「백업을」「백업」에 걸린다 ② 「설치 백업」은 덩어리 AND 라 떨어져 있어도
    걸리고(등급 1), 제목에 붙어 있으면 등급 0 이다 ③ 뜻 바꾸기는 없다 — 「백업」은 「backup」에 안 걸린다 ④ 낱말 속 부분은
    세 글자부터 trigram(등급 4)으로 걸리고, 두 글자(「업과」)는 안 걸린다."""
    k = textindex.doc_kind("guide")
    for i, t in enumerate(["백업과 복원", "백업을 받는다", "설치 뒤 백업", "backup 폴더", "설치 백업 순서", "복원스크립트백업과정"]):
        _put(k, f"doc:w.html#s{i}", t)

    def got(q):
        return {h.title: h.grade for h in textindex.search(q, kinds=(k,), limit=50).hits}

    assert got("백업") == {"백업과 복원": 1, "백업을 받는다": 1, "설치 뒤 백업": 1, "설치 백업 순서": 1}
    assert got("설치 백업") == {"설치 백업 순서": 0, "설치 뒤 백업": 1}
    assert "backup 폴더" not in got("백업") and got("backup") == {"backup 폴더": 1}
    assert got("업과정") == {"복원스크립트백업과정": 4} and got("ack") == {"backup 폴더": 4}
    assert got("업과") == {}
