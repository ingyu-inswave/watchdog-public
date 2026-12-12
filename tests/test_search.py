"""통합검색(이슈 #68 1항) — 키워드 하나로 관제소 전체를 가로지른다."""
import os
import re
import sqlite3
import urllib.parse
from html import unescape

import issue_report
import plugin_registry
import search
import tracker
from helpers import LiveConsole, index_docs, sync_index


# ── 순위·항 — 본문 색인의 순위로(이슈 #1382 T5) ─────────────────────────────
#
# 옛 `score()` 계약(자리 가중치의 합, 「같은 항은 가장 높은 자리 하나만 센다」)은 색인의 등급으로 바뀌었다 —
# 0 제목 구, 1 제목에 모든 덩어리, 2 요약·본문에 모든 덩어리, 3 필드에 흩어짐, 4 trigram 만. **같은 등급
# 안에서는 bm25 라 그 낱말이 자주 나오는 문서가 위다**(바뀐 계약). 아래 넷은 옛 의도 — 제목이 본문을
# 이긴다, AND, 본문 반복이 제목 한 번을 못 이긴다, 대소문자·전각 — 를 색인 순위로 다시 잰다.

def _issues(*rows):
    """`(제목, 본문)` 들로 이슈를 만들고 색인을 맞춘다 → id 목록."""
    c = tracker.connect()
    ids = [tracker.create(c, t, body=b, size="M") for t, b in rows]
    c.close()
    sync_index(["tracker"])
    return ids


def _issue_hrefs(q):
    return [h["href"] for h in search.search_all(q)["이슈"]]


def test_title_hit_outranks_body_hit():
    """제목에 든 낱말이 본문 어딘가에 스친 것보다 위여야 목록 첫 줄이 쓸모 있다."""
    lo, hi = _issues(("무관한 제목", "배치 이야기가 잠깐"), ("배치 스케줄러", "무관한 본문"))
    assert _issue_hrefs("배치") == [f"/issues/{hi}", f"/issues/{lo}"]


def test_all_terms_must_hit():
    """두 낱말을 쳤는데 하나만 든 건이 섞이면 목록이 금세 못 쓰게 된다."""
    one, both = _issues(("배치 스케줄러", ""), ("배치 툴팁", ""))
    assert _issue_hrefs("배치 툴팁") == [f"/issues/{both}"]


def test_body_repetition_does_not_beat_a_title_hit():
    """옛 「같은 항은 가장 높은 자리만 센다」 의 의도 — 본문에 열 번 나오는 것이 제목에 한 번 있는 것을
    이기면 목록 첫 줄이 쓸모없어진다. 등급이 자리를 먼저 가르므로 빈도는 같은 등급 안에서만 든다."""
    noisy, exact = _issues(("무관", "배치 " * 10), ("배치", "무관"))
    assert _issue_hrefs("배치") == [f"/issues/{exact}", f"/issues/{noisy}"]


def test_case_and_width_are_ignored():
    upper, wide = _issues(("Weekly Report", ""), ("ＡＢＣ 묶음", ""))
    assert _issue_hrefs("weekly") == [f"/issues/{upper}"]
    assert _issue_hrefs("abc") == [f"/issues/{wide}"]


def test_like_wildcards_do_not_leak():
    """`%` 를 친 사람이 전건 목록을 받으면 검색이 아니라 사고다(설계 9.1 이 남기라고 한 `%` 몫 — 색인 쪽
    LIKE 경로의 몫은 `test_textindex.py::test_like_wildcards_do_not_widen_trigram`)."""
    _issues(("100% 완료", "%% 가 든 본문"), ("아무 제목", "아무 본문"))
    assert search.terms("%") == []
    for q in ("%", "%%%", "%%"):
        assert all(v == [] for v in search.search_all(q).values()), q


# ── 갈래별 수집 ──────────────────────────────────────────────────────────

def _seed():
    c = tracker.connect()
    pid = tracker.project_create(c, "console-hub", "관제소 허브")
    tracker.brief_set(c, pid, "현재: 배치 골격 설계 중", "", "web")
    iid = tracker.create(c, "배치 트리거 붙이기", body="목요일 아침 세션 발사", size="M")
    other = tracker.create(c, "무관한 이슈", body="딴 이야기", size="M")
    tracker.set_issue_projects(c, iid, [pid])
    tracker.add_log(c, other, "배치 실행 주기는 10분으로 정했다")
    tracker.add_report(c, other, "배치 1차 결과 리포트", 100)
    c.close()
    sync_index()
    return iid, other


def test_issue_title_hit_links_to_the_issue():
    iid, _ = _seed()
    hits = search.search_all("배치 트리거")
    assert any(h["href"] == f"/issues/{iid}" for h in hits["이슈"])


def test_issue_body_is_searchable():
    iid, _ = _seed()
    assert any(h["href"] == f"/issues/{iid}"
               for h in search.search_all("목요일 아침")["이슈"])


def test_project_brief_hit_links_to_the_project():
    _seed()
    hits = search.search_all("골격 설계")
    assert any(h["href"] == "/projects/console-hub" for h in hits["프로젝트"])


def test_decision_log_hit_lands_on_its_issue():
    """로그는 제 화면이 없다 — 그 로그를 품은 이슈로 데려가야 한다."""
    _, other = _seed()
    hits = search.search_all("10분")
    assert hits["결정 로그"]
    assert hits["결정 로그"][0]["href"] == f"/issues/{other}"


def test_report_hit_opens_the_report_itself():
    _, other = _seed()
    hits = search.search_all("1차 결과")
    assert hits["리포트"]
    assert hits["리포트"][0]["href"].startswith(f"/issues/{other}/report/")


# ── 리포트 본문(이슈 #619 4단계) ─────────────────────────────────────────

def _report(conn, iid, title, body):
    """리포트 한 장 — 메타는 DB, 본문은 파일. 두 겹을 실제로 만들어야 본문
    갈래를 잰다(`tracker.add_report` 만 부르면 파일이 없다). 넣은 뒤 색인을 맞춘다."""
    rid = issue_report.save(conn, iid, title, body.encode("utf-8"))
    sync_index(["tracker", "reports"])
    return rid


def test_report_body_is_searchable():
    """제목에 없는 낱말이 본문에만 있어도 찾아야 한다 — 이 갈래의 존재 이유다."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    rid = _report(c, iid, "9월 3주 작업 리포트",
                  "<html><body><p>압착 비율이 0.62 로 떨어졌다</p></body></html>")
    c.close()
    hits = search.search_all("압착")["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{rid}"]
    assert "압착" in hits[0]["detail"]


def test_report_body_hit_ranks_below_title_hit():
    """리포트엔 소스 diff 가 통째로 들어간다 — 본문에 스친 것이 제목에 든 것을
    이기면 목록 첫 줄이 쓸모없어진다(모듈의 가중치 관례)."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    body_only = _report(c, iid, "무관한 제목", "<p>압착 작업 기록</p>")
    in_title = _report(c, iid, "압착 결과 리포트", "<p>딴 이야기</p>")
    c.close()
    hits = search.search_all("압착")["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{in_title}",
                                         f"/issues/{iid}/report/{body_only}"]
    assert hits[0]["score"] > hits[1]["score"]


def test_report_body_snippet_has_no_tags():
    """스니펫에 태그가 남으면 폰 한 줄이 `<td class="…">` 로 다 찬다."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    _report(c, iid, "무관한 제목",
            '<table><tr><td class="k">지표</td><td>압착 비율 0.62</td></tr></table>')
    c.close()
    detail = search.search_all("압착")["리포트"][0]["detail"]
    assert "<" not in detail and ">" not in detail
    assert "압착 비율 0.62" in detail


def test_report_markup_only_hit_is_dropped():
    """낱말이 태그 **안쪽**에만 있으면 사람이 읽을 본문이 아니다 — 잡음이라
    버린다. 안 버리면 `href`·`class` 에 걸린 리포트가 목록을 채운다."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    _report(c, iid, "무관한 제목",
            '<div class="batch-row"><p>여기엔 그 낱말이 없다</p></div>')
    c.close()
    assert search.search_all("batch")["리포트"] == []


def test_report_body_requires_every_term():
    """두 낱말을 친 사람은 좁히려는 것이다 — 한 낱말만 든 리포트가 섞이면
    본문 갈래가 통째로 못 쓰게 된다(모듈 머리말의 AND 계약)."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    both = _report(c, iid, "무관한 제목", "<p>압착 비율과 지연 시간을 같이 쟀다</p>")
    _report(c, iid, "무관한 제목 2", "<p>압착 비율만 쟀다</p>")
    c.close()
    hits = search.search_all("압착 지연")["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{both}"]


def test_report_title_search_survives_a_missing_reports_tree():
    """본문 트리가 없어도(첫 설치·백업 복원 직후) 제목 검색은 살아야 한다."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    tracker.add_report(c, iid, "압착 결과 리포트", 100)
    c.close()
    sync_index(["tracker", "reports"])
    assert not os.path.isdir(issue_report.REPORTS_DIR)
    assert len(search.search_all("압착")["리포트"]) == 1


def test_each_kind_is_capped():
    c = tracker.connect()
    for i in range(search.MAX_PER_KIND + 5):
        tracker.create(c, f"배치 이슈 {i}", size="M")
    c.close()
    sync_index(["tracker"])
    assert len(search.search_all("배치")["이슈"]) == search.MAX_PER_KIND


def test_blank_query_finds_nothing():
    _seed()
    assert not any(search.search_all("   ").values())


# ── 화면·라우트 ──────────────────────────────────────────────────────────

def test_page_lists_hits_with_links():
    iid, _ = _seed()
    html = search.render_page("배치")
    assert f'href="/issues/{iid}"' in html
    assert "관제소 허브" in html            # 프로젝트 갈래도 같은 화면에


def test_page_without_query_explains_itself(monkeypatch):
    """빈 질의 화면은 입력 + 접두 안내 + (비어도) `#hits` 뿌리다 — 최근이 없어도
    JS 가 갈아 끼울 자리는 있어야 한다(이슈 #346 에서 옛 빈 안내를 접두 안내로 바꿈)."""
    monkeypatch.setattr(search, "recent_items", lambda limit=10: [])
    html = search.render_page("")
    assert 'name="q"' in html and '<div id="hits">' in html
    assert "<code>#</code> 심볼" in html and "<code>?</code> 관제소" in html


def test_page_says_when_nothing_matched():
    _seed()
    html = search.render_page("없는낱말입니다")
    # "없" 한 글자는 ui.CSS 의 한국어 주석에서도 나온다 — 안내 블록을 통째로
    # 지워도 초록이었다(독립 리뷰 Minor).
    assert "맞는 게 없다" in html and 'name="q"' in html


def test_search_route_is_reachable():
    iid, _ = _seed()
    with LiveConsole() as c:
        code, html = c.get("/search?q=%EB%B0%B0%EC%B9%98")   # '배치'
    assert code == 200 and f'href="/issues/{iid}"' in html


def test_every_page_offers_a_way_in():
    """어느 화면에서든 검색으로 갈 수 있어야 한다 — 요건은 '어디를 열지 모를 때'다."""
    import ui
    assert 'href="/search"' in ui.page("아무 화면", "<p>x</p>")


# ── 독립 리뷰 I6: 순위와 실패 격리는 화면까지 이어져야 한다 ────────────────

def test_result_order_follows_the_score():
    """CLAUDE.md 가 계약으로 적은 순위(제목 3 > 태그·요약 2 > 본문 1)가 **결과
    목록**에 반영되는지는 아무도 안 쟀다 — `_top` 의 정렬을 지워도 초록이었다."""
    conn = tracker.connect()
    body_hit = tracker.create(conn, "무관한 제목", body="배치 이야기가 잠깐", size="M")
    title_hit = tracker.create(conn, "배치 트리거", size="M")
    conn.close()
    sync_index(["tracker"])
    hrefs = [h["href"] for h in search.search_all("배치")["이슈"]]
    assert hrefs.index(f"/issues/{title_hit}") < hrefs.index(f"/issues/{body_hit}")


def test_newest_first_when_scores_tie():
    conn = tracker.connect()
    old = tracker.create(conn, "배치 하나", size="M")
    conn.execute("UPDATE issue SET updated='2020-01-01T00:00:00' WHERE id=?", (old,))
    conn.commit()
    new = tracker.create(conn, "배치 둘", size="M")
    conn.close()
    sync_index(["tracker"])
    hrefs = [h["href"] for h in search.search_all("배치")["이슈"]]
    assert hrefs.index(f"/issues/{new}") < hrefs.index(f"/issues/{old}")


def test_index_failure_is_isolated_to_the_console_card(monkeypatch):
    """docstring 이 요건으로 못 박은 격리다 — 본문 색인을 못 읽어도(`sqlite3.Error`) 화면이 통째로 「검색
    실패」 가 되지 않는다. 관제소 카드만 안내가 되고 나머지 갈래(대화)는 산다. 옛 「갈래 하나 실패」
    격리(회의록 디렉터리·결정 로그 갈래)는 색인 한 번이 갈래 모두를 내므로 이 꼴로 옮겼다."""
    import sqlite3 as _sq
    import searchq
    import textindex
    _seed()
    real = textindex.search

    def broken(q, *, kinds, **kw):
        if textindex.KIND_ISSUE in kinds:
            raise _sq.OperationalError("깨짐")
        return real(q, kinds=kinds, **kw)

    monkeypatch.setattr(textindex, "search", broken)
    monkeypatch.setattr(search, "_talk_hits",
                        lambda query, limit: ([search._hit("대화", "산 갈래", "/ai/s/x")], None))
    got = search.find_all(searchq.parse("배치"), "all")
    assert got["console"] == [] and "깨짐" in got["notice"]["console"]
    assert got["notice"]["console"].startswith(search.INDEX_ERROR_NOTICE)
    assert [h["title"] for h in got["talk"]] == ["산 갈래"]
    html = search.render_hits("배치", "all")
    assert search.INDEX_ERROR_NOTICE in html and "산 갈래" in html


# ── 이슈 #346: 갈래 7종을 한 함수로(`find_all`) ─────────────────────────────

class _FakeSrc:
    """가짜 코드 원천(`search._CodeSource` 꼴, 이슈 #1381 ③) — 이름 색인·파일 목록·본문 자리를
    손으로 세운다. `index()` 는 `(Index 또는 None, 기준 sha, 뒤처진 수, 안내문)` 이다."""

    def __init__(self, ix=None, why=None, files=(), text_root="/latest", ref=None, behind=0):
        self.spec = {"base": "develop", "path": "/no-such-edge"}
        self.sha = "1" * 40
        self.text_root = text_root
        self._ix = (ix, ref, behind, why)
        self._files = list(files)

    def files(self):
        return self._files

    def text_head(self):
        return None

    def index(self):
        return self._ix


def test_find_all_splits_by_tab(monkeypatch, tmp_path):
    """전체 탭은 갈래별 상위 N 만 담는다."""
    import searchq
    q = searchq.parse("Foo")
    monkeypatch.setattr(search, "_code_source", lambda: _FakeSrc(ix=object()))
    monkeypatch.setattr(search, "_name_hits",
                        lambda query, kinds, limit, ix, spec, ref=None, note="": [
                            search._hit("타입", f"Foo{i}", "/x") for i in range(20)][:limit])
    monkeypatch.setattr(search, "_file_hits", lambda query, limit, files, spec: [])
    monkeypatch.setattr(search, "_text_hits", lambda query, limit, root, spec, opts=None, **kw: [])
    monkeypatch.setattr(search, "_console_hits", lambda query, limit: [])
    got = search.find_all(q, "all")
    assert len(got["type"]) == search.ALL_CAPS["type"]


def test_prefix_narrows_kinds(monkeypatch):
    """`#` 접두면 이름 갈래만 돈다 — 본문은 아예 안 부른다."""
    import searchq
    called = []
    monkeypatch.setattr(search, "_code_source", lambda: _FakeSrc(ix=object()))
    monkeypatch.setattr(search, "_text_hits",
                        lambda query, limit, root, spec, opts=None, **kw: called.append("text") or [])
    monkeypatch.setattr(search, "_file_hits",
                        lambda query, limit, files, spec: called.append("file") or [])
    monkeypatch.setattr(search, "_name_hits", lambda query, kinds, limit, ix, spec, **kw: [])
    monkeypatch.setattr(search, "_console_hits", lambda query, limit: called.append("console") or [])
    search.find_all(searchq.parse("#CSES"), "all")
    assert called == []


def test_quoted_query_runs_text_only(monkeypatch):
    """`"…"` 접두(spec D6 본문 정확 문자열)는 본문 갈래만 돈다 — 이름·관제소는
    부르지도 않는다. 파서가 `exact` 를 내도 실행부가 안 읽으면 접두는 글자만
    벗기는 장식이 된다(독립 리뷰 Important 1)."""
    import searchq
    called = []
    monkeypatch.setattr(search, "_code_source", lambda: _FakeSrc(ix=object()))
    monkeypatch.setattr(search, "_text_hits",
                        lambda query, limit, root, spec, opts=None, **kw: called.append("text") or [])
    monkeypatch.setattr(search, "_file_hits",
                        lambda query, limit, files, spec: called.append("file") or [])
    monkeypatch.setattr(search, "_name_hits",
                        lambda query, kinds, limit, ix, spec, **kw: called.append("name") or [])
    monkeypatch.setattr(search, "_console_hits", lambda query, limit: called.append("console") or [])
    search.find_all(searchq.parse('"new SseEmitter("'), "all")
    assert called == ["text"]


def test_no_index_gives_notice_not_crash(monkeypatch):
    """이름 색인이 없으면 — 심볼 갈래는 비고 **안내를 실어** 나머지는 정상이어야
    한다(spec D1·§4). 빈 목록만 주면 화면이 "없음" 과 "못 봤음" 을 못 가른다."""
    import searchq
    monkeypatch.setattr(search, "_code_source",
                        lambda: _FakeSrc(ix=None, why=search.NO_INDEX_NOTICE))
    monkeypatch.setattr(search, "_file_hits",
                        lambda query, limit, files, spec: [search._hit("파일", "Foo.py", "/f")])
    monkeypatch.setattr(search, "_text_hits", lambda query, limit, root, spec, opts=None, **kw: [])
    monkeypatch.setattr(search, "_console_hits", lambda query, limit: [])
    monkeypatch.setattr(search, "_talk_hits", lambda query, limit: ([], None))   # 본문 색인 안내는 따로 잰다
    got = search.find_all(searchq.parse("Foo"), "all")
    assert got["type"] == [] and got["symbol"] == [] and got["screen"] == []
    assert got["notice"] == {s: search.NO_INDEX_NOTICE for s in search.NAME_KINDS}
    assert got["file"], "색인이 없다고 파일 갈래까지 죽었다"
    # 색인이 있으면 안내가 없다 — 안내는 '색인 없음' 에만 붙는다.
    monkeypatch.setattr(search, "_code_source", lambda: _FakeSrc(ix=object()))
    monkeypatch.setattr(search, "_name_hits", lambda query, kinds, limit, ix, spec, **kw: [])
    assert search.find_all(searchq.parse("Foo"), "all")["notice"] == {}
    # 저장소가 없거나 ref 가 안 풀리면 코드 갈래 전부 빈 목록·안내 없음(`_code` 와 같은 판단).
    monkeypatch.setattr(search, "_code_source", lambda: None)
    got = search.find_all(searchq.parse("Foo"), "all")
    assert got["notice"] == {} and got["file"] == [] and got["type"] == []


def test_find_all_resolves_snapshot_and_index_once(monkeypatch, tmp_path):
    """전체 탭 한 질의에 코드 원천 해석(git resolve)과 이름 색인 고르기·파싱(4MB)은
    **한 번씩**이다 — 갈래마다 되풀이하면 200ms 예산의 절반이 같은 바이트를
    다시 읽는 데 나간다(리뷰 수리 1)."""
    import codecache
    import searchq
    import symbols
    ix_path = tmp_path / ".symbols"
    ix_path.write_text("Foo\x1fT\x1fa/Foo.java\x1f1\n", encoding="utf-8")
    resolves, loads = [], []
    monkeypatch.setattr(search, "_code_source",
                        lambda: resolves.append(1) or search._CodeSource(
                            {"base": "develop", "path": "/no-such-edge"}, "1" * 40,
                            str(tmp_path)))
    monkeypatch.setattr(search, "_symbol_index",
                        lambda path, sha: loads.append(sha) or (symbols.load(str(ix_path)),
                                                                None, 0, None))
    monkeypatch.setattr(search, "_develop_files", lambda path, sha: [])
    monkeypatch.setattr(codecache, "path_hits", lambda s, q, limit: [])
    monkeypatch.setattr(codecache, "grep_dir",
                        lambda root, q, **kw: codecache.GrepResult(hits=[], truncated=False))
    monkeypatch.setattr(search, "_console_hits", lambda query, limit: [])
    got = search.find_all(searchq.parse("Foo"), "all")
    assert got["type"] and got["type"][0]["title"] == "Foo"
    assert len(resolves) == 1, f"스냅샷을 {len(resolves)}번 해석했다"
    assert len(loads) == 1, f"색인을 {len(loads)}번 파싱했다"
    # 관제소 탭만 도는 질의는 스냅샷을 열지도 않는다.
    search.find_all(searchq.parse("?Foo"), "all")
    assert len(resolves) == 1


def test_name_kinds_derive_from_searchq():
    """이름 갈래 탭 → 종류 글자는 `searchq.KIND_TABS` 한 벌에서만 나온다 — 손 사본이
    생기면 탭 알약이 고른 갈래와 실제로 돈 갈래가 어긋난다."""
    import searchq
    assert search.NAME_KINDS == {s: k for s, k in searchq.KIND_TABS.items()
                                 if k and k not in searchq.NAMED_KINDS}
    # 제외 목록도 손 사본이 아니다 — `searchq.NAMED_KINDS` 가 정본이고, 새
    # 이름 갈래(이슈 #619 의 `talk`)가 늘 때 여기 한 줄을 고칠 일이 없어야 한다.
    assert set(searchq.NAMED_KINDS) <= set(searchq.KIND_TABS.values())
    assert set(search.NAME_KINDS) == {"type", "symbol", "screen"}


def test_console_tab_never_runs_code_kind(monkeypatch):
    """관제소 탭은 옛 6갈래만 접는다 — 코드 갈래(`_code`)는 본문 탭이 맡으니
    여기서 한 번 더 돌면 같은 rg 가 두 번 돈다(R10)."""
    import searchq
    _seed()
    # 예외를 던지는 가짜로는 못 잰다 — `search_all` 이 코드 갈래 예외를 삼키므로
    # 불렸어도 초록이다. 호출 자체를 세야 한다.
    called = []
    monkeypatch.setattr(search, "_code", lambda *a, **kw: called.append(1) or [])
    hits = search._console_hits(searchq.parse("배치"), 3)
    assert hits and all(h["kind"] != "코드" for h in hits)
    assert called == [], "관제소 탭이 코드 갈래를 돌렸다"


def test_file_hit_href_carries_the_line(monkeypatch):
    """`경로:숫자` 는 그 파일 그 줄로 바로 — 파일 갈래 href 에 `#L{n}` 이 붙는다(spec D6)."""
    import codecache
    import searchq
    snap, spec = ["a/b.py"], {"base": "develop"}
    monkeypatch.setattr(codecache, "path_hits", lambda s, q, limit: ["a/b.py"])
    hits = search._file_hits(searchq.parse("/a/b.py:12"), 5, snap, spec)
    assert hits and hits[0]["href"].endswith("/a/b.py#L12")
    plain = search._file_hits(searchq.parse("/a/b.py"), 5, snap, spec)
    assert plain[0]["href"].endswith("/a/b.py")


# ── 빈 질의의 최근(spec D7) ──────────────────────────────────────────────

def test_touch_recent_upserts_one_row():
    """같은 파일을 두 번 열어도 한 행 — (저장소, 경로)가 키다(열람자는 한 사람)."""
    search.touch_recent("edge", "a/Foo.java")
    search.touch_recent("edge", "a/Foo.java")
    conn = tracker.connect()
    try:
        n = conn.execute("select count(*) from code_recent").fetchone()[0]
    finally:
        conn.close()
    assert n == 1


def test_touch_recent_keys_by_repo_and_path(monkeypatch):
    """같은 경로라도 저장소가 다르면 다른 행이고, 최근 행의 링크는 저장된 저장소를 따른다.

    /code 는 MERGE_REPOS 전부를 서빙한다 — 경로만 키면 edge 와 claude-home 의
    CLAUDE.md 가 한 행을 덮어 링크가 남의 저장소(edge/develop)로 간다(리뷰 수리 1).
    """
    monkeypatch.setattr(search, "_recent_committed", lambda limit: [])
    search.touch_recent("edge", "CLAUDE.md")
    search.touch_recent("claude", "CLAUDE.md")
    conn = tracker.connect()
    try:
        n = conn.execute("select count(*) from code_recent").fetchone()[0]
    finally:
        conn.close()
    assert n == 2
    hits = search.recent_items()
    hrefs = sorted(h["href"] for h in hits)
    assert hrefs == ["/code/claude/main/blob/CLAUDE.md",
                     "/code/edge/develop/blob/CLAUDE.md"]
    # 같은 질의(빈 질의) 두 번 → 같은 결과.
    assert search.recent_items() == hits


def test_recent_opened_skips_unknown_repo(monkeypatch):
    """설정에서 빠진 저장소 키의 기록은 링크를 만들 수 없으니 행을 건너뛴다(눕히지 않음)."""
    monkeypatch.setattr(search, "_recent_committed", lambda limit: [])
    search.touch_recent("gone", "a/Foo.java")
    search.touch_recent("edge", "a/Foo.java")
    hits = search.recent_items()
    assert [h["href"] for h in hits] == ["/code/edge/develop/blob/a/Foo.java"]


def test_recent_items_survives_missing_table(monkeypatch):
    """테이블이 없어도 빈 질의 화면이 죽지 않는다."""
    def boom():
        raise sqlite3.OperationalError("no such table: code_recent")
    monkeypatch.setattr(tracker, "connect", boom)
    assert isinstance(search.recent_items(), list)


# ── 이슈 #346 Task 7: `/search` 화면 — 탭 알약·접두 안내·`#hits` 조각 ────────

def test_hits_fragment_has_single_root(monkeypatch):
    """조각은 `#hits` 하나여야 한다 — 전체 문서를 내면 JS 스왑이 빈 화면이 된다."""
    monkeypatch.setattr(search, "find_all",
                        lambda q, tab, opts=None: {s: [] for s, _l in search.TABS})
    frag = search.render_hits("Foo", "all")
    assert frag.startswith('<div id="hits"')
    assert "<!doctype" not in frag.lower() and "<meta" not in frag.lower()


def test_page_marks_active_tab():
    html = search.render_page("Foo", tab="type")
    assert 'class="chip on"' in html or 'aria-current="true"' in html


def test_page_input_is_wired_to_the_fragment():
    """`ui.CODE_JS` 는 `#codeq` 에만 붙는다(R8) — 입력 id 와 `data-hits` 가 빠지면
    타이핑에 아무것도 따라오지 않는데 화면은 멀쩡해 보인다. 탭은 숨은 `#codetab`
    으로 조각에 실려 가야 한다."""
    import ui
    html = search.render_page("Foo", tab="type")
    assert 'id="codeq"' in html and 'data-hits="/search/hits"' in html
    assert 'id="codetab"' in html and 'value="type"' in html
    assert "codetab" in ui.CODE_JS


def test_empty_query_shows_recent(monkeypatch):
    monkeypatch.setattr(search, "recent_items", lambda limit=10: [
        search._hit("최근", "Foo.java", "/code/edge/develop/blob/a/Foo.java", detail="a/Foo.java")])
    html = search.render_page("", tab="all")
    assert "Foo.java" in html


def test_no_index_notice_reaches_the_screen(monkeypatch):
    """색인 없는 옛 스냅샷의 안내(spec §2 D1)는 조각까지 나와야 한다 — `find_all`
    이 `notice` 로 실어 보내는데 화면이 버리면 "없음" 과 "못 봤음" 이 같아진다."""
    def fake(q, tab, opts=None):
        out = {s: [] for s, _l in search.TABS}
        out["notice"] = {"type": search.NO_INDEX_NOTICE}
        return out
    monkeypatch.setattr(search, "find_all", fake)
    frag = search.render_hits("Foo", "all")
    assert search.NO_INDEX_NOTICE in frag and "맞는 게 없다" not in frag


def test_hits_route_returns_a_fragment():
    """라우트가 전체 문서를 내면 조각 계약이 깨진다 — 렌더 함수가 아니라 라우트를 잰다."""
    iid, _ = _seed()
    with LiveConsole() as c:
        code, html = c.get("/search/hits?q=%EB%B0%B0%EC%B9%98&tab=console")   # '배치'
    assert code == 200 and html.startswith('<div id="hits"')
    assert f'href="/issues/{iid}"' in html and "<!doctype" not in html.lower()


def test_hits_route_failure_stays_a_fragment(monkeypatch):
    """조각 라우트의 실패도 `#hits` 뿌리 하나로 나간다(R7) — 전체 오류 문서를
    내면 JS 스왑이 조용히 빈 화면을 만들어 실패가 '없음' 으로 보인다."""
    import console
    monkeypatch.setattr(console.search, "render_hits",
                        lambda q, tab, opts=None, **kw: (_ for _ in ()).throw(RuntimeError("깨짐")))
    with LiveConsole() as c:
        code, html = c.get("/search/hits?q=x&tab=all")
    assert code == 200 and html.startswith('<div id="hits"')
    assert "깨짐" in html and "<!doctype" not in html.lower()


# ── Task 14 위생: spec base·tab 정규화·maxlength·recent 병합 ───────────────────

def test_name_hits_use_spec_base_not_a_fallback():
    """위생 29 — `_snapshot()` 이 준 spec 을 쓴다. 'develop' 폴백이 없어야
    설정과 링크가 갈라지지 않는다(spec 없이 부르면 TypeError 가 맞다)."""
    import pytest
    import searchq
    import symbols
    ix = symbols.Index([("Foo", "T", "a/Foo.java", "3")])
    q = searchq.parse("Foo")
    hits = search._name_hits(q, None, 5, ix, {"base": "main"})
    assert hits[0]["href"] == "/code/edge/main/blob/a/Foo.java?q=Foo#L3"   # `q=` 를 싣는다(#390)
    with pytest.raises(TypeError):
        search._name_hits(q, None, 5, ix, None)
    # 낡은 색인(이슈 #1381 ③)이면 줄 번호가 그 판의 것이라 링크도 그 스냅샷 sha 로 연다.
    old = "a" * 40
    stale = search._name_hits(q, None, 5, ix, {"base": "main"}, ref=old,
                              note="기준 SHA aaaaaaa, 3커밋 뒤")
    assert stale[0]["href"] == f"/code/edge/{old}/blob/a/Foo.java?q=Foo#L3"
    assert stale[0]["detail"].endswith("기준 SHA aaaaaaa, 3커밋 뒤")


def test_hits_fragment_normalizes_tab(monkeypatch):
    """위생 30 — 조각 경로(`/search/hits`)는 render_page 의 tab 가드를 우회한다.
    모르는 tab 은 `all` 로 눕혀야 `want &= {tab}` 이 빈 집합이 안 된다."""
    seen = []
    monkeypatch.setattr(search, "find_all",
                        lambda query, tab="all", opts=None: seen.append(tab) or {"notice": {}})
    search.render_hits("x", "bogus")
    assert seen == ["all"]


def test_search_input_has_maxlength():
    """위생 30 — `/code` 입력(`codeview.py`)엔 있고 `/search` 엔 없었다."""
    import codecache
    assert f'maxlength="{codecache.Q_MAX}"' in search._form("x", "all")


def test_recent_items_merges_dedups_and_caps(monkeypatch):
    """위생 31 — 열람 기록이 앞, 커밋 층이 뒤, 같은 경로는 한 번, limit 에서 끊는다."""
    def h(detail, kind):
        return search._hit(kind, detail.rsplit("/", 1)[-1], "/x", detail=detail)
    monkeypatch.setattr(search, "_recent_opened", lambda limit: [h("a/1", "최근"), h("a/2", "최근")])
    monkeypatch.setattr(search, "_recent_committed",
                        lambda limit: [h("a/2", "바뀜"), h("a/3", "바뀜"), h("a/4", "바뀜")])
    got = search.recent_items(limit=3)
    assert [x["detail"] for x in got] == ["a/1", "a/2", "a/3"]
    assert [x["kind"] for x in got] == ["최근", "최근", "바뀜"]


# ── 최근 검색(이슈 #380 Task 7) ───────────────────────────────────────────

def _query_row_count():
    conn = tracker.connect()
    try:
        return conn.execute("select count(*) from code_query_recent").fetchone()[0]
    finally:
        conn.close()


def test_touch_query_upserts():
    """같은 저장소·질의는 한 행이고, 손잡이는 마지막 것으로 갱신된다."""
    search.touch_query("edge", "develop", "SseEmitter", {"word": True})
    search.touch_query("edge", "develop", "SseEmitter", {"word": False})
    rows = search.recent_queries()
    assert len([r for r in rows if r["q"] == "SseEmitter"]) == 1
    assert rows[0]["opts"] == {"word": False}


def test_touch_query_skips_blank_query():
    """빈 질의·공백만은 기억할 것이 없다 — 목록 첫 줄을 빈 칸이 차지하면 안 된다."""
    search.touch_query("edge", "develop", "   ", {})
    search.touch_query("edge", "develop", "", {})
    assert search.recent_queries() == []


def test_recent_queries_capped():
    for i in range(30):
        search.touch_query("edge", "develop", f"q{i}", {})
    assert len(search.recent_queries(limit=10)) == 10


def test_touch_query_prunes_the_table_itself():
    """읽기 쪽 `limit` 은 표가 부는 것을 가린다 — **표를 직접 센다**.

    `ts` 는 초 단위다. 한 초에 30건을 넣고 `WHERE ts NOT IN (… ORDER BY ts DESC
    LIMIT 20)` 으로 지우면 부분질의가 **같은 ts 를 20번** 내놔 `NOT IN` 이 한 행도
    안 맞고 표가 상한 없이 는다(컨트롤러 실측). rowid 로 잘라야 상한이 선다.
    """
    for i in range(30):
        search.touch_query("edge", "develop", f"q{i}", {})
    assert _query_row_count() == search.QUERY_RECENT_MAX
    # 남는 쪽은 **최근**이다 — 같은 초라도 나중에 넣은 것이 최신이라야 한다.
    assert [r["q"] for r in search.recent_queries(limit=3)] == ["q29", "q28", "q27"]


def test_recent_queries_survives_db_failure(monkeypatch):
    """DB 가 안 열려도 빈 질의 화면이 죽지 않는다(`recent_items` 와 같은 계약)."""
    def boom():
        raise sqlite3.OperationalError("no such table: code_query_recent")
    monkeypatch.setattr(tracker, "connect", boom)
    assert search.recent_queries() == []
    search.touch_query("edge", "develop", "SseEmitter", {})     # 기록도 안 죽는다


def test_typed_prefixes_collapse_into_the_last_one():
    """`/code` 조각은 **글자마다**(150ms 디바운스) 다시 온다 — 접두를 그대로 적으면
    표 스무 칸이 한 낱말의 접두로 찬다(실측: `getName` 을 치면 g·ge·get·getN·getName
    다섯 행이 남고 지난 질의 넷이 밀려난다). 창 안의 접두는 다음 글자가 흡수한다."""
    for q in ("g", "ge", "get", "getN", "getName"):
        search.touch_query("edge", "develop", q, {})
    assert [r["q"] for r in search.recent_queries()] == ["getName"]
    assert _query_row_count() == 1


def test_old_prefix_is_not_eaten(monkeypatch):
    """흡수는 **방금 친 것**에만 듣는다 — 어제 찾은 `get` 이 오늘의 `getName` 에
    먹히면 그건 흡수가 아니라 유실이다."""
    class _Clock:
        v = 1_700_000_000

        def time(self):
            return self.v

    clk = _Clock()
    monkeypatch.setattr(search, "time", clk)
    search.touch_query("edge", "develop", "get", {})
    clk.v += search.QUERY_PREFIX_WINDOW_SEC + 1
    search.touch_query("edge", "develop", "getName", {})
    assert sorted(r["q"] for r in search.recent_queries()) == ["get", "getName"]


# ── 코드 탭 손잡이 + 이어보기(이슈 #380 Task 9) ─────────────────────────────
#
# 손잡이가 듣는 탭은 **본문**(`text`)이다 — 계획서가 적은 `tab=코드` 는 이 화면에
# 없는 이름이라(`TABS` 에 없어 `render_page` 가 `all` 로 눕힌다) 실제로 rg 를 도는
# 탭 이름으로 고쳐 잰다. 손잡이가 결과를 바꾸는 갈래가 이 하나뿐이다.
#
# 라이브 코드 캐시(`~/.watchdog`)와 latest-develop 을 안 건드리도록 `_code_source` 를
# 갈아 끼운다(이슈 #1381 ③ — 옛 `_snapshot` 자리).

# 탭 슬러그는 URL 문법의 일부라 테스트도 글자 그대로 적는다(`body` = 본문 — 옛 `text` 는 302 로 여기 온다, #1409 결정 42).
_CODE_TAB_URL = "/search?q=def&tab=body"


def test_search_code_tab_has_controls(monkeypatch):
    """`/code` 와 **같은 DOM id** 여야 `ui.CODE_JS` 의 수집·이벤트가 그대로 듣는다 —
    id 가 갈리면 손잡이를 눌러도 조각이 다시 오지 않는다."""
    monkeypatch.setattr(search, "_code_source", lambda: None)
    with LiveConsole() as c:
        code, h = c.get(_CODE_TAB_URL)
    assert code == 200
    for ident in ('id="codeg"', 'id="codere"', 'id="codeword"', 'id="codecase"'):
        assert ident in h, ident


def test_search_other_tab_hides_code_controls():
    """손잡이는 rg 를 도는 탭에만 낸다 — 다른 탭에 내면 눌러도 아무것도 안 바뀐다."""
    with LiveConsole() as c:
        code, h = c.get("/search?q=def&tab=rec")
    assert code == 200
    assert 'id="codeword"' not in h and 'id="codeg"' not in h and 'id="codecase"' not in h


def test_search_code_tab_passes_opts_to_grep(monkeypatch):
    """URL 손잡이가 rg 까지 닿는지는 **라우트를 지나며** 잰다 — 렌더 함수를 직접
    부르면 `do_GET` 의 파라미터 전달을 한 줄도 안 지난다."""
    import codecache
    seen = {}
    monkeypatch.setattr(search, "_code_source", lambda: _FakeSrc(ix=object()))
    # 이슈 #1435 D1: 본문 갈래의 rg 입구는 `grep_ranked` 다 — `grep_dir` 은 단계 1 이 파일을 찾았을 때만 단계 2 로 돈다
    monkeypatch.setattr(codecache, "grep_ranked",
                        lambda root, q, **kw: seen.update(kw)
                        or codecache.GrepResult(hits=[], truncated=False))
    with LiveConsole() as c:
        code, _h = c.get("/search/hits?q=def&tab=text&w=1&c=i&g=%2A.py&mode=re")
    assert code == 200
    # 좁힘 칸은 경로 말로 읽어 rg glob 과 대소문자 안 가림으로 닿는다(이슈 #1720, `codecache.path_globs`)
    assert seen["word"] is True and seen["case"] == "i" and seen["globs"] == ["**/*.py"] and seen["glob_ci"] is True
    assert seen["regex"] is True


def test_search_code_tab_has_continue_link(monkeypatch):
    """이어보기는 손잡이를 **하나도 안 흘리고** 옮겨야 한다 — 경로만 맞고 값이
    빠지면 `/code` 에서 다른 결과가 나와 '이어보기' 가 거짓말이 된다."""
    monkeypatch.setattr(search, "_code_source", lambda: None)
    with LiveConsole() as c:
        code, h = c.get(_CODE_TAB_URL + "&w=1&c=i&g=%2A.py&mode=re")
    assert code == 200
    links = re.findall(r'href="(/code/edge/develop\?[^"]*)"', h)
    assert len(links) == 1, links
    u = urllib.parse.urlsplit(unescape(links[0]))
    assert urllib.parse.parse_qs(u.query) == {
        "q": ["def"], "mode": ["re"], "g": ["**/*.py"], "c": ["i"], "w": ["1"]}   # 경로 말 → rg glob 꼴(#1720 15.1 규칙 4)


def test_search_code_continue_route_keeps_every_knob():
    """페이지 꼴 본문 탭 끝 「/code 에서 이어보기」(이슈 #20137)는 `/search/code` 를 거친다 — 302 가 옛 조각 꼬리와 같은
    주소를 짓는다(경로 말 → rg glob 은 서버 규칙). 값 하나만 빠져도 저쪽에서 다른 결과가 나온다."""
    with LiveConsole() as c:
        code, loc, _h = c.get_raw("/search/code?q=def&c=s&w=1&g=%2A.py&mode=re")
        page = c.get("/search?q=def&tab=body")[1]
    assert code == 302, code
    u = urllib.parse.urlsplit(loc)
    assert u.path.endswith("/code/edge/develop"), u.path
    assert urllib.parse.parse_qs(u.query) == {
        "q": ["def"], "mode": ["re"], "g": ["**/*.py"], "c": ["s"], "w": ["1"]}
    # 이어보기 줄을 세울 자리라고 부품에 알린다(edge 저장소가 있을 때만 — 옛 조각 꼬리와 같은 조건)
    assert re.search(r"<div class=\"swpage\" data-swpage data-cont ", page)


def test_search_code_continue_without_edge_is_404(monkeypatch):
    """edge 저장소가 없는 콘솔(팀 콘솔 등)은 이어볼 곳이 없다 — 302 가 빈 주소로 가지 않고, 부품에 이어보기 표지도 없다."""
    import config
    monkeypatch.setattr(config, "code_repo", lambda key: None)
    with LiveConsole() as c:
        code, _h = c.get("/search/code?q=def")
        page = c.get("/search?q=def&tab=body")[1]
    assert code == 404
    assert "data-swpage data-q=" in page and "data-cont" not in page


def test_search_still_does_not_build_snapshot(monkeypatch, tmp_path):
    """돋보기가 1.3초 내보내기를 트리거하면 안 된다 — 기존 계약.

    `pytest.fail` 을 스텁에 심지 않는다: 라우트는 다른 스레드에서 돌고 그 예외는
    `BaseException` 이라 스레드만 죽어 테스트가 초록으로 지나간다. 부름을 적어 두고
    본 스레드에서 잰다.

    `built == []` 만으로는 **그물이 아니다**(리뷰 I-7) — `search.py` 엔 애초에
    `codecache.snapshot` 부름이 0건이라 구현을 지워도 그 줄은 초록이다. 그래서
    같은 스텁 기제로 **부르는 쪽**을 함께 적는다: 하나는 불렸고 하나는 안 불렸다는
    대비가 서야 빈 목록이 무언가를 뜻한다. 이슈 #1381 ③ 이 코드 탭을 정확 SHA
    스냅샷(`codecache.load`)에서 latest-develop 워크트리 rg 로 옮겼으므로, 대비의
    「불린 쪽」은 이제 **코드 탭이 latest-develop 을 뿌리로 rg 를 부른다**이다.
    `codecache.load` 는 스냅샷을 고를 때도 부르지 않는다(읽을 때마다 utime 을 찍는다) —
    그것도 함께 잰다."""
    import codecache
    import config
    latest = tmp_path / "latest-develop"
    latest.mkdir()
    monkeypatch.setattr(config, "CODE_LATEST_WORKTREE", str(latest))
    built, loaded, grepped = [], [], []
    monkeypatch.setattr(codecache, "snapshot", lambda *a, **kw: built.append(a) or None)
    monkeypatch.setattr(codecache, "load", lambda *a, **kw: loaded.append(a) or None)
    # 이슈 #1435 D1: 코드 탭의 rg 입구는 `grep_ranked` 다 — 빈 트리에선 단계 2(`grep_dir`)가 돌 일이 없다
    real_grep_ranked = codecache.grep_ranked
    monkeypatch.setattr(codecache, "grep_ranked",
                        lambda root, q, **kw: grepped.append(root) or real_grep_ranked(root, q, **kw))
    # conftest 가 등록 저장소 경로를 **없는 곳**으로 돌려 놓으므로(fail closed) ref
    # 해석부터 실패한다 — 그러면 코드 갈래에 아예 못 닿아 아래 대비가 안 선다.
    # 해석만 가짜로 통과시킨다(git 은 여전히 0회 · 진짜 저장소엔 안 닿는다).
    monkeypatch.setattr(search.gitlog, "resolve", lambda *a, **kw: "0" * 40)
    with LiveConsole() as c:
        code, h = c.get(_CODE_TAB_URL)
    assert code == 200 and 'id="codeword"' in h        # 코드 탭 경로를 실제로 지났다
    assert grepped == [str(latest)], "코드 탭이 latest-develop rg 를 안 불렀다 — 스텁이 라우트에 안 걸렸다"
    assert built == []
    assert loaded == [], "돋보기가 codecache.load 를 불렀다 — utime 이 evict 순서를 흔든다"


# ── 1단계(이슈 #1382 T5): 옛 조각이 본문 색인에서 결과를 받는다 ─────────────────────

def _mark_sources(*names):
    """원천에 「끝까지 돌았다」 를 찍는다 — 문서 없이 넣은 원천도 첫 동기화를 마친 상태로."""
    import indexer
    conn = indexer.connect_rw()
    try:
        for n in names or ("tracker", "reports", "plugins", "talk"):
            indexer.mark_source(conn, n)
        conn.commit()
    finally:
        conn.close()


def test_console_card_says_the_index_is_missing():
    """색인 파일이 아직 없으면 관제소 카드가 그렇다고 말한다 — 조용한 0건 금지(B19). 파일을 만들지도
    않는다(검색 경로는 짓지 않는다)."""
    import config
    import searchq
    c = tracker.connect()
    tracker.create(c, "배치 트리거", size="M")
    c.close()
    got = search.find_all(searchq.parse("배치"), "all")
    assert got["console"] == [] and got["notice"]["console"] == search.INDEX_MISSING_NOTICE
    assert search.INDEX_MISSING_NOTICE in search.render_hits("배치", "all")
    assert not os.path.exists(config.SEARCH_DIR)


def test_console_card_says_the_index_is_building(monkeypatch):
    """원천의 첫 동기화가 끝나지 않았으면(`asof` 없음) 그 원천의 행은 내지 않고 「짓는 중」 이다(계획
    결정 3). 끝난 원천의 행은 낸다 — 반쯤 지은 색인의 0건이 「없음」 으로 읽히면 안 된다."""
    import searchq
    monkeypatch.setitem(plugin_registry.SEARCH_SOURCES, "가짜록",
                        ("fake", lambda: [], lambda _i: "", "/fake"))
    index_docs([dict(kind="plugin:가짜록", key="m:가짜록:a", title="배치 회의", label="배치 회의",
                     href="/fake/a")], asof=False)
    index_docs([dict(kind="project", key="p:x", title="배치 허브", label="배치 허브", href="/projects/x")])
    _mark_sources("reports")
    got = search.find_all(searchq.parse("배치"), "console")
    assert [h["href"] for h in got["console"]] == ["/projects/x"]
    assert got["asof"]["console"] == search.INDEX_BUILDING_NOTICE
    frag = search.render_hits("배치", "console")
    assert search.INDEX_BUILDING_NOTICE in frag and "/fake/a" not in frag
    _mark_sources("plugins")                               # 원천이 다 돌면 행이 서고 안내는 사라진다
    got = search.find_all(searchq.parse("배치"), "console")
    assert {h["href"] for h in got["console"]} == {"/projects/x", "/fake/a"}
    assert "console" not in got["asof"]


def test_console_card_says_more_when_the_index_cut(monkeypatch):
    """색인이 상한에 닿았으면(`cut`) 「더 있다」 — 다 본 0건·8건과 갈라 말한다."""
    import searchq
    import textindex
    index_docs([dict(kind="issue", key=f"i:{i}", body=f"흔한낱말 {i}", label=f"#{i} 이슈",
                     href=f"/issues/{i}") for i in range(1, 6)])
    _mark_sources()
    monkeypatch.setattr(textindex, "BODY_K", 2)
    got = search.find_all(searchq.parse("흔한낱말"), "console")
    assert got["console"] and got["asof"]["console"] == search.INDEX_CUT_NOTICE


def test_reports_are_not_grepped_per_query(monkeypatch):
    """리포트 본문은 질의마다 rg 로 훑지 않는다(설계 9.1 「매 질의 rg 인 `_report_bodies`」) — 색인에서 온다."""
    import codecache
    grepped = []
    monkeypatch.setattr(codecache, "grep_dir", lambda root, *a, **kw: grepped.append(root))
    assert not hasattr(codecache, "grep_spots") and not hasattr(codecache, "grep_files")
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    rid = _report(c, iid, "무관한 제목", "<p>압착 비율이 떨어졌다</p>")
    c.close()
    hits = search.search_all("압착", code=False)["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{rid}"]
    search.render_hits("압착", "console")
    assert issue_report.REPORTS_DIR not in grepped and grepped == [], grepped


def test_report_row_needs_its_db_row_to_open():
    """리포트는 DB 행이 있어야 열린다(`issue_report.read`) — 색인을 맞추기 전 사이에 지워진 리포트가
    색인에 남아 있어도 행으로 내지 않는다(설계 9.2 「DB 행이 있어야 연다」)."""
    c = tracker.connect()
    iid = tracker.create(c, "이슈 하나", size="M")
    keep = _report(c, iid, "압착 남는 리포트", "<p>본문</p>")
    gone = _report(c, iid, "압착 지울 리포트", "<p>본문</p>")
    c.execute("DELETE FROM issue_report WHERE id=?", (gone,))
    c.commit()
    c.close()
    hits = search.search_all("압착", code=False)["리포트"]
    assert [h["href"] for h in hits] == [f"/issues/{iid}/report/{keep}"]


def test_console_tab_has_plugin_kinds(monkeypatch):
    """관제소 탭은 이슈와 켠 플러그인 파일 갈래를 낸다 — 대화 문서는 관제소 탭에 안 섞인다."""
    import searchq
    monkeypatch.setitem(plugin_registry.SEARCH_SOURCES, "가짜록",
                        ("fake", lambda: [], lambda _i: "", "/fake"))
    index_docs([dict(kind="issue", key="i:1", title="팀범위낱말 이슈", label="#1 팀범위낱말 이슈",
                     href="/issues/1"),
                dict(kind="plugin:가짜록", key="m:가짜록:a", title="팀범위낱말 회의", label="회의",
                     href="/fake/a"),
                dict(kind="talk", key="t:x", body="팀범위낱말 발화", label="발화",
                     meta={"sid": "s1", "rel": "esq/s1.txt"})])
    personal = search.find_all(searchq.parse("팀범위낱말"), "console")["console"]
    assert {h["kind"] for h in personal} == {"이슈", "가짜록"}


def test_issue_number_is_an_exact_match_from_the_index(monkeypatch):
    """번호 질의(`#12`·`12`)는 색인의 그 이슈 문서를 정확히 고른다 — 한 글자 번호(`1`)는 본문을 돌지 않는
    문턱(설계 4.5) 밑이라 이것이 유일한 길이다. 원천이 짓는 중이면 내지 않는다."""
    index_docs([dict(kind="issue", key="i:1", title="알파", label="#1 알파", href="/issues/1"),
                dict(kind="issue", key="i:12", title="베타", label="#12 베타", href="/issues/12")])
    assert [h["href"] for h in search.search_all("1")["이슈"]] == ["/issues/1"]
    assert [h["href"] for h in search.search_all("#12")["이슈"]] == ["/issues/12"]


def test_first_start_notices_match_the_measured_build_time():
    """첫 기동의 본문 색인 짓기는 실측 약 3분(대화 2분 20초 남짓, 리포트 30초 — 계획 결정 이력 33)이다.
    「1분 안쪽」 은 거짓 약속이었다."""
    import inspect
    for text in (search.INDEX_MISSING_NOTICE, search.INDEX_BUILDING_NOTICE, inspect.getsource(search._talk_note)):
        assert "1분" not in text
    assert "3분" in search.INDEX_MISSING_NOTICE and "3분" in search.INDEX_BUILDING_NOTICE
