"""머지 큐가 보는 저장소를 따른다(이슈 #20179 판 4 작업 6 — 판단 62·63·84, r2 12절).

고른 저장소면 그 줄의 행·줄 표 한 줄만, 오늘 정지 줄은 그 줄 조각만. 줄 카드 머리에 「<이름> 줄」과 「머지·배포 정본」(그 저장소 절).
머지 줄이 없는 범위(저장소 없음·안 정함·줄 없는 키)는 빈 상태와 「전체 줄 보기」.
"""
import json
import re
import urllib.parse

import pytest

import merge_queue
import merge_worker
import repos
import scope
import tracker
import ui


@pytest.fixture(autouse=True)
def clean_scope(monkeypatch):
    for name in ("_LAST_MARKS", "_LAST_UNC", "_LAST_LANEX"):
        monkeypatch.setattr(merge_queue, name, {})
    ui.clear_scope()
    yield
    ui.clear_scope()


@pytest.fixture
def db():
    """줄 둘(edge·claude)에 차례 기다림 하나씩."""
    conn = tracker.connect()
    a = tracker.create(conn, "엣지 머지", size="S")
    b = tracker.create(conn, "홈 머지", size="S")
    ra = tracker.merge_req_create(conn, a, "i-edge", "초록", repo="edge")
    rb = tracker.merge_req_create(conn, b, "i-home", "초록", repo="claude")
    for r in (ra, rb):
        tracker.merge_req_mark(conn, r, "approved", "자동 처리 대기")
    conn.commit()
    yield conn, {"a": ra, "b": rb, "ia": a, "ib": b}
    conn.close()


def _lanes(html):
    return set(re.findall(r'id="lane-([\w-]+)"', html))


def _items(html):
    return {int(n) for n in re.findall(r'id="mq(\d+)"', html)}


def test_page_shows_only_the_shown_lane(db):
    _conn, r = db
    html = merge_queue.render_page("T")
    assert _lanes(html) == {"edge", "claude"} and {r["a"], r["b"]} <= _items(html)
    assert '<div class="mq-sec-h" data-app-name-room>저장소별 머지</div>' in html and 'class="mq-doc"' not in html          # 「전체」에서는 없다(판단 63)
    ui.set_scope("claude", None)
    html = merge_queue.render_page("T")
    assert _lanes(html) == {"claude"} and r["b"] in _items(html) and r["a"] not in _items(html)
    assert '<div class="mq-sec-h" data-app-name-room>claude-home 머지' in html
    ui.set_scope("claude", "edge")                                  # 잠시 보기가 이긴다
    html = merge_queue.render_page("T")
    assert _lanes(html) == {"edge"} and r["a"] in _items(html) and r["b"] not in _items(html)


def test_fragment_follows_the_shown_lane(db):
    conn, r = db
    ui.set_scope("edge", None)
    frag = merge_queue.live_slot_html(conn)
    assert _lanes(frag) == {"edge"} and r["a"] in _items(frag) and r["b"] not in _items(frag)


def test_no_lane_scope_shows_the_empty_state(db):
    """r2 12절 — 저장소 없음·안 정함에는 머지 줄이 없다. 「전체 줄 보기」는 보는 저장소를 전체로 바꾼다(`data-scope-to="all"`)."""
    for sc in (repos.NO_REPO, ""):
        ui.set_scope(sc, None)
        html = merge_queue.render_page("T")
        assert f"{scope.name(sc)}에는 머지 줄이 없다" in html
        assert "머지 줄은 저장소마다 하나다. 이 칸의 이슈는 저장소를 정한 뒤에 머지한다." in html
        assert re.search(r'<a class="ni-new" href="/merge\?repo=all" data-scope-to="all"[^>]*>.*?전체 줄 보기</a>', html)
        assert not _lanes(html)


def _halt(conn, key, iid, rid):
    tracker.setting_set(conn, merge_worker.halt_key(key), "게이트 red — 큐 1")
    tracker.setting_set(conn, merge_worker.halt_meta_key(key),
                        json.dumps({"issue": iid, "row": rid, "branch": "i-red", "reds": 1}))
    conn.commit()


def test_other_lane_halt_stays_off_the_scoped_page(db):
    conn, r = db
    red_i = tracker.create(conn, "정지 건 일", size="S")
    red = tracker.merge_req_create(conn, red_i, "i-red", "초록", repo="edge")
    tracker.merge_req_mark(conn, red, "failed", "게이트 red")
    _halt(conn, "edge", red_i, red)
    ui.set_scope("claude", None)
    html = merge_queue.render_page("T")
    assert 'id="halt-edge"' not in html and "EdgeSquare 는 정지" not in html and "지금 EdgeSquare 큐가" not in html
    ui.set_scope("edge", None)
    html = merge_queue.render_page("T")
    assert 'id="halt-edge"' in html and "EdgeSquare 는 정지" in html


def _needs_sec(h):
    head = '<section class="mq-sec" data-sec="needs">'
    if head not in h:
        return ""
    i = h.index(head)
    return h[i:h.index("</section>", i)]


def test_branch_absent_failure_resolved_in_another_lane_stays_resolved_when_scoped(db):
    """해소 판정은 행 전부로 짓는다(`superseded_fn` 계약, 이슈 #1760) — 「브랜치가 없다」 실패는 같은 브랜치가 **다른 저장소**에서 더 늦게
    머지됐으면 해소다. 저장소를 골라 그 줄만 그려도 손댈 것 재시도 행으로 되살아나지 않는다(화면·4초 조각 둘 다)."""
    conn, _r = db
    i = tracker.create(conn, "저장소를 잘못 고른 일", size="S")
    bad = tracker.merge_req_create(conn, i, "i-moved", "초록", repo="edge")
    tracker.merge_req_mark(conn, bad, "failed", merge_queue.merge_worker.BRANCH_ABSENT_HEAD + "i-moved")
    ok = tracker.merge_req_create(conn, i, "i-moved", "초록", repo="claude")
    tracker.merge_req_mark(conn, ok, "merged", "")
    conn.commit()
    assert f'id="mq{bad}"' not in _needs_sec(merge_queue.render_page("T"))              # 「전체」 — 해소로 접힌다
    ui.set_scope("edge", None)
    assert f'id="mq{bad}"' not in _needs_sec(merge_queue.render_page("T"))
    assert f'id="mq{bad}"' not in _needs_sec(merge_queue.live_slot_html(conn))


def test_fixing_row_in_a_halted_lane_does_not_raise_the_stop_marker():
    """판단 84 의 머리 끝 「저장소 정지로 멈춤」은 멈춘 도는 행(`stop`)과 정지 줄의 차례 행만 센다 — 정지한 줄의 수리 중 실패 행은 「수리 중」으로
    돌고 있어 멈춘 것이 아니다."""
    import datetime as dt
    import merge_rows
    now = dt.datetime(2026, 12, 4, 15, 0, 0)
    row = {"id": 5, "issue_id": 7, "repo": "edge", "branch": "b", "base": "develop", "state": "failed", "detail": "",
           "green": "초록", "created": "2026-12-04T14:00:00", "updated": "2026-12-04T14:00:00", "bump": 0}
    f = {"now": now, "rows": [row], "halts": {"edge": "게이트 red"}, "halt_meta": {}, "bands": {}, "normals": {},
         "repairs": {5: {"key": "repairing", "mins": 3}}, "briefs": {}, "titles": {}, "alive": {"edge": True},
         "owned": set(), "deploying": False, "pending": {}, "marks": {}, "auto": True}
    live = merge_rows.live_items(f)["live"]
    assert [x["kind"] for x in live] == ["fix"]
    assert merge_rows.STOP_HEAD not in merge_rows.live_head(live)
    q = dict(row, id=6, state="approved")
    live = merge_rows.live_items(dict(f, rows=[q, row]))["live"]
    assert merge_rows.live_head(live).endswith(" · " + merge_rows.STOP_HEAD)         # 정지 줄의 차례 행은 센다


def test_running_row_in_a_halted_lane_reads_stopped(db):
    """판단 84 — 지금 선 줄의 도는 행은 「도는 중」 대신 「멈춤 — 저장소 정지」와 빨간 아이콘, 절 머리 끝 「저장소 정지로 멈춤」. 수리 행은 그대로 돈다."""
    conn, r = db
    red_i = tracker.create(conn, "정지 건 일", size="S")
    red = tracker.merge_req_create(conn, red_i, "i-red", "초록", repo="edge")
    tracker.merge_req_mark(conn, red, "failed", "게이트 red")
    run_i = tracker.create(conn, "도는 일", size="S")
    run = tracker.merge_req_create(conn, run_i, "i-run", "초록", repo="edge")
    tracker.merge_req_mark(conn, run, "running", "")
    conn.commit()
    before = merge_queue.render_page("T")
    assert "멈춤 — 저장소 정지" not in before and "저장소 정지로 멈춤" not in before
    _halt(conn, "edge", red_i, red)
    html = merge_queue.render_page("T")
    item = html.split(f'id="mq{run}"', 1)[1].split("</button>", 1)[0]
    assert "멈춤 — 저장소 정지" in item and 'class="mq-ic k-halt"' in item and "report_problem" in item
    live = html.split('data-sec="live"', 1)[1].split("</div>", 1)[0]
    assert live.endswith(" · 저장소 정지로 멈춤</span>")
    ui.set_scope("claude", None)                                     # 다른 줄을 보면 그 머리 끝도 없다
    assert "저장소 정지로 멈춤" not in merge_queue.render_page("T")


@pytest.mark.parametrize("label, anchor", [("관제소", "13-관제소-저장소"), ("EdgeSquare", "14-edgesquare-저장소"),
                                           ("claude-home", "15-claude-home-저장소"),
                                           ("EdgeSquare-vapid", "16-포크-edgesquare-vapid"),
                                           ("관제소 앱", "110-관제소-앱-저장소")])
def test_deploy_doc_section_per_lane(label, anchor):
    """판단 63 — `docs/merge-and-deploy.md` 의 `## 1.` 아래 `###` 절 가운데 머리에서 번호와 「저장소」·「포크」를 뺀 글이 줄 이름과
    똑같은 절 하나. 「EdgeSquare」는 1.4 만, 「관제소」는 1.3 만 맞는다(1.10 은 「관제소 앱」, 이슈 #20759)."""
    assert merge_queue.deploy_doc_href(label) == f"/docs/console/merge-and-deploy.md#{urllib.parse.quote(anchor)}"


def test_deploy_doc_section_missing_lane_has_no_link():
    assert merge_queue.deploy_doc_href("새저장소") == ""
    assert merge_queue.deploy_doc_href("") == ""
    assert merge_queue.deploy_doc_href("저장소") == ""             # 절 이름이 아니라 절마다 붙는 말이다


def test_scoped_lane_head_links_the_deploy_doc(db, monkeypatch):
    ui.set_scope("edge", None)
    html = merge_queue.render_page("T")
    href = "/docs/console/merge-and-deploy.md#" + urllib.parse.quote("14-edgesquare-저장소")
    assert re.search(rf'<a class="mq-doc" href="{re.escape(href)}"[^>]*>.*?머지·배포 정본</a>', html)
    monkeypatch.setitem(merge_queue.config.MERGE_REPOS["edge"], "label", "새저장소")
    html = merge_queue.render_page("T")
    assert '<div class="mq-sec-h" data-app-name-room>새저장소 머지' in html and 'class="mq-doc"' not in html
