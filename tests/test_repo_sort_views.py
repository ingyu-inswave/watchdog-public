"""이슈 #20179 판 5 작업 2 수정 1 — 「안 정함」 정리 칸이 `/issues` 의 모든 보기(차례별 · 만든 순 · 상태별)에 선다.

차례별은 `test_flow_view.py` 가 잰다. 여기서는 만든 순(`made_view`)과 상태별(`issues.render_issues_page`)이 같은 머리 글·제안 꼬리·어긋남 절·
「저장소 없음」 빈 칸·행 표지(`data-repo-iid`·`data-repo-pick`)·머리 링크를 내는지, 그리고 보는 저장소를 안 골랐을 때는 아무것도 안 달리는지 잰다.
표는 사이트 설정(`WATCHDOG_SITE` + `sitecfg.reset_for_tests()`)으로 세운다 — 운영자 설정에 기대지 않는다."""
import re

import pytest

import flow_view as fv
import issues
import made_view as mv
import repo_suggest
import repos
import sitecfg
import tracker
import ui

TODAY = "2026-12-04"


@pytest.fixture(autouse=True)
def _scope_clean():
    ui.clear_scope()
    yield
    ui.clear_scope()


@pytest.fixture
def world(monkeypatch, tmp_path):
    """등록 저장소 edge(EdgeSquare)·r1, 제안 표 하나, 이슈 다섯: 제안(꼬리표 낱말) · 제안 없음 · 제안 「저장소 없음」 · 어긋남 · 「맞다」로 닫은 어긋남."""
    p = tmp_path / "site.toml"
    p.write_text('[repo_suggest.edge]\ntags = ["bug"]\n[repo_suggest.none]\nwords = ["문의"]\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    conn = tracker.connect()
    try:
        repos.add(conn, "edge", github="own/edge", base="main", label="EdgeSquare")
        repos.add(conn, "r1", github="own/r1", base="main", label="r1")
        ids = {
            "sug": tracker.create(conn, "그냥 제목", size="S", tags="bug"),
            "bare": tracker.create(conn, "아무 단서 없음", size="S"),
            "none": tracker.create(conn, "고객 문의 정리", size="S"),
            "mis": tracker.create(conn, "r1 점검", size="S", tags="repo:edge"),
            "ok": tracker.create(conn, "r1 확인", size="S", tags="repo:edge"),
        }
        tracker.add_log(conn, ids["ok"], repo_suggest.confirm_text("edge"))
    finally:
        conn.close()
    return ids


def _row(h, iid):
    """`data-key="issue-<iid>"` 가 든 행 한 칸(다음 행 앞까지)."""
    at = h.index(f'data-key="issue-{iid}"')
    nxt = re.search(r'data-key="issue-\d+"', h[at + 10:])
    return h[at:at + 10 + nxt.start()] if nxt else h[at:]


def _marks(html):
    """인라인 스크립트(고르는 판 `web/repopanel.js` 가 속성 이름을 글자로 든다)를 뺀 마크업 — 표지가 없다는 단언은 마크업만 본다."""
    return re.sub(r"<script\b.*?</script>", "", html, flags=re.S) if isinstance(html, str) else html


def _made(**qs):
    return _marks(mv.render_page({k: [v] for k, v in qs.items()}, today=TODAY, token="T"))


def _state(**kw):
    return _marks(issues.render_issues_page("T", **kw))


# ── 만든 순 ─────────────────────────────────────────────────────────────────

def test_made_view_sort_list_tails_and_hooks(world):
    ui.set_scope("", None)
    h = _made()
    lead = h[h.index("data-repo-sort"):]
    assert "안 정함 3건" in lead[:300] and "눌러서 저장소를 고른다" in lead[:400] and ui.icon("label_outline") in h
    a, b, c = (_row(h, world[k]) for k in ("sug", "bare", "none"))
    assert f'data-repo-iid="{world["sug"]}" data-repo-pick="sort"' in a and 'data-repo-pick="sort"' in b and 'data-repo-pick="sort"' in c
    assert '제안 <b class="wf-sug">EdgeSquare</b> · 꼬리표 bug' in a and 'class="mv-t2 mv-rn"' in a
    assert '제안 <b class="wf-sug">저장소 없음</b> · 제목 낱말 「문의」' in c
    assert "wf-sug" not in b and "mv-rn" not in b                     # 제안이 없으면 그 꼬리가 없다
    assert "<button" not in a                                          # 행 안 단추 없음
    # 거른 이슈는 안 정함 칸에 안 든다
    assert f'data-key="issue-{world["mis"]}"' not in h.split('id="wf-g-mis"')[0]


def test_made_view_mismatch_section_only_in_undecided(world):
    ui.set_scope("", None)
    h = _made()
    sec = h[h.index('id="wf-g-mis"'):]
    assert "저장소와 제목이 어긋나 보이는 것 1건" in sec and "data-repo-mis" in sec[:200]
    row = _row(sec, world["mis"])
    assert f'data-repo-iid="{world["mis"]}" data-repo-pick="mis"' in row and "지금 EdgeSquare · 제목은 r1" in row
    assert f'data-key="issue-{world["ok"]}"' not in sec                # 「맞다」로 닫은 것은 뺀다
    assert h.index("data-repo-sort") < h.index('id="wf-g-mis"')
    # 다른 범위에서는 절이 없고 행 꼬리에만 노란 「제목은 X」가 선다
    ui.set_scope("edge", None)
    e = _made()
    assert 'id="wf-g-mis"' not in e and "data-repo-sort" not in e and "data-repo-pick" not in e
    assert f'<span class="wf-mis">{ui.icon("difference")}제목은 r1</span>' in _row(e, world["mis"])
    assert "wf-mis" not in _row(e, world["ok"])
    ui.clear_scope()
    assert 'id="wf-g-mis"' not in _made() and "data-repo-sort" not in _made()      # 「전체」는 정리 칸이 아니다


def test_made_view_no_repo_empty_state(world):
    ui.set_scope("none", None)
    h = _made()
    assert "코드와 무관한 일을 모으는 자리" in h
    assert f'제안이 「저장소 없음」인 안 정함 이슈 1건 — <a href="{ui.addr("/issues/%d" % world["none"])}">#{world["none"]}</a>' in h
    assert "안 정함 3건 보기</a>" in h and 'data-scope-token="T"' in h
    assert "이 거르기에 맞는 이슈가 없다" not in h
    # 거르기가 걸리면 그 칸의 빈 상태가 아니라 거르기 0건 줄이다
    assert "이 거르기에 맞는 이슈가 없다" in _made(state="hold")


def test_made_view_head_link_and_fragment(world):
    h = _made()
    assert "<span data-unl-t>안 정함 3 · 어긋남 1</span>" in h and 'data-unl=""' in h
    ui.set_scope("edge", None)
    assert "<span data-unl-t>전체 안 정함 3 · 어긋남 1</span>" in _made()
    ui.set_scope("", None)
    assert "wf-unl" not in _made()                                       # 「안 정함」을 보는 동안은 링크가 없다
    # 거르기 칸이 받는 조각(offset 0)·덧붙임 조각도 같은 표지·꼬리를 낸다
    code, frag = mv.render_rows({})
    assert code == 200 and "data-repo-sort" in frag and 'id="wf-g-mis"' in frag
    assert "제안" in _row(frag, world["sug"])
    code, chunk = mv.render_rows({"offset": ["1"]})
    assert code == 200 and "data-mv-chunk" in chunk and 'id="wf-g-mis"' not in chunk
    code, q = mv.render_rows({"q": ["점검"]})
    assert "data-repo-sort" not in q and 'id="wf-g-mis"' not in q          # 거르는 동안은 머리 글·절이 없다
    for f in ({"state": ["hold"]}, {"report": ["1"]}, {"from": ["2026-12-01"]}):     # 상태·리포트·날짜 거르기도 일부만 보이는 목록이다
        code, part = mv.render_rows(f)
        assert code == 200 and 'id="wf-g-mis"' not in part, f


def test_made_view_filters_drop_the_sort_lead_but_keep_the_row_hooks(world):
    """상태·리포트·날짜로 거른 목록에는 머리 글(「안 정함 n건 — 눌러서 저장소를 고른다」)이 안 선다 — 그 수는 거르기와 상관없는 전체라 일부 목록과
    어긋난다(어긋남 절과 같은 규칙, 이슈 #20332). 행은 그대로 고르는 판 표지를 단다."""
    ui.set_scope("", None)
    for f in ({"state": "open"}, {"report": "1"}, {"from": "2026-12-01"}):
        h = _made(**f)
        assert "data-repo-sort" not in h and 'id="wf-g-mis"' not in h, f
        code, part = mv.render_rows({k: [v] for k, v in f.items()})
        assert code == 200 and "data-repo-sort" not in part, f
    h = _made(state="open")
    assert f'data-repo-iid="{world["sug"]}" data-repo-pick="sort"' in _row(h, world["sug"])
    assert "data-repo-sort" in _made()                                    # 거르기가 없으면 그대로 선다


# ── 상태별 ──────────────────────────────────────────────────────────────────

def test_state_view_sort_list_tails_and_hooks(world):
    ui.set_scope("", None)
    h = _state()
    assert "data-repo-sort" in h and "안 정함 3건" in h and "눌러서 저장소를 고른다" in h
    a, b, c = (_row(h, world[k]) for k in ("sug", "bare", "none"))
    assert f'data-repo-iid="{world["sug"]}" data-repo-pick="sort"' in a and 'data-repo-pick="sort"' in c
    assert '제안 <b class="wf-sug">EdgeSquare</b> · 꼬리표 bug' in a
    assert '제안 <b class="wf-sug">저장소 없음</b> · 제목 낱말 「문의」' in c
    assert "wf-sug" not in b


def test_state_view_mismatch_section_and_scopes(world):
    ui.set_scope("", None)
    h = _state()
    sec = h[h.index('id="wf-g-mis"'):]
    assert "저장소와 제목이 어긋나 보이는 것 1건" in sec and "data-repo-mis" in sec[:120]
    row = _row(sec, world["mis"])
    assert f'data-repo-iid="{world["mis"]}" data-repo-pick="mis"' in row and "지금 EdgeSquare · 제목은 r1" in row
    assert f'data-key="issue-{world["ok"]}"' not in sec
    assert 'id="wf-g-mis"' not in _state(state="open")                    # 거르는 목록에는 절이 없다
    ui.set_scope("edge", None)
    e = _state()
    assert 'id="wf-g-mis"' not in e and "data-repo-sort" not in e
    assert f'<span class="wf-mis">{ui.icon("difference")}제목은 r1</span>' in _row(e, world["mis"])
    ui.clear_scope()
    all_ = _state()
    assert "data-repo-sort" not in all_ and 'id="wf-g-mis"' not in all_ and "wf-mis" in _row(all_, world["mis"])


def test_state_view_no_repo_empty_state_and_head_link(world):
    ui.set_scope("none", None)
    h = _state()
    assert "코드와 무관한 일을 모으는 자리" in h and "안 정함 3건 보기</a>" in h and "#%d" % world["none"] in h
    assert "<span data-unl-t>전체 안 정함 3 · 어긋남 1</span>" in h
    ui.clear_scope()
    assert "<span data-unl-t>안 정함 3 · 어긋남 1</span>" in _state()
    ui.set_scope("", None)
    assert "wf-unl" not in _state()
    # 조각(`frag=True`)도 같은 머리 글을 싣는다 — 거르기 칸이 갈아 끼우는 몸통
    assert "data-repo-sort" in _state(frag=True)


def test_other_views_unchanged_without_repo_context(world, monkeypatch):
    """사실을 못 읽으면(None) 꼬리·절·링크만 빠지고 목록은 선다."""
    monkeypatch.setattr(fv, "repo_ctx", lambda conn: None)
    ui.set_scope("", None)
    assert "data-repo" not in _made() and "wf-unl" not in _made()
    assert "data-repo" not in _state() and "wf-unl" not in _state()


def test_open_scopes_reads_open_issues_only(world):
    conn = tracker.connect()
    try:
        done = tracker.create(conn, "끝난 것", size="S", tags="repo:edge")
        conn.execute("UPDATE issue SET state='done' WHERE id=?", (done,))
        conn.commit()
        got = repos.open_scopes(conn)
        assert got[world["mis"]] == "edge" and got[world["sug"]] == "" and done not in got
        assert sum(1 for k in got.values() if k == "") == repos.unpicked_open(conn) == 3     # 안 정함 수는 두 길이 같다
    finally:
        conn.close()
