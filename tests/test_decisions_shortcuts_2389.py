"""결정 화면 바로 가기(이슈 #2389) — `/decisions` 묶음 카드의 「모두 제안대로」·대화 면 입구, 대화 면의 열린 결정 입구."""
import pytest

import tracker
from tests.test_decide_inline import _bulk_fields, _seeded_issue


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _group(h, iid):
    """`/decisions` html 에서 이슈 묶음 카드 하나."""
    part = h.split(f'class="card dz" data-iid="{iid}"', 1)[1]
    return part.split('class="card dz"', 1)[0].split("<script", 1)[0]


def test_group_bulk_sits_under_head_and_covers_proposals(conn):
    """묶음 머리 바로 아래 일괄 줄 — 덮는 목록이 아래라 「아래 N건」, 직접 답할 결정은 폼에 안 싣는다."""
    import decisions as dmod
    iid, ids = _seeded_issue(conn)
    g = _group(dmod.render_page("tok", {}), iid)
    head_end, bulk = g.index("</div>"), g.index('class="bulkf"')
    assert head_end < bulk < min(g.index(f'id="d{d}"') for d in ids)
    form = g[bulk:g.index("모두 제안대로</button>")]
    assert f'value="{ids[0]}:b"' in form and f'value="{ids[2]}:1"' in form and f'value="{ids[3]}:3"' in form
    assert f'value="{ids[1]}:' not in form and 'name="back" value="decisions"' in form
    assert 'data-where="아래"' in g and "아래 3건을 보이는 제안대로 한 번에 답한다" in g
    assert 'data-grace="10"' in g and 'data-wait="0"' in g and 'class="resbox"' in g


def test_group_head_links_to_talk_face(conn):
    import decisions as dmod
    iid, _ids = _seeded_issue(conn)
    g = _group(dmod.render_page("tok", {}), iid)
    head = g[:g.index("</div>")]
    assert f'href="/issues/{iid}/talk"' in head and f">{dmod.TALK_LINK}</a>" in head


def test_group_bulk_needs_two_proposals(conn):
    """제안 한 건이면 행의 「제안대로 답」이 같으니 일괄 줄을 내지 않는다."""
    import decisions as dmod
    iid = tracker.create(conn, "제안 하나", size="S")
    tracker.add_decision(conn, iid, title="하나", body="b", options=["가", "나"], default_opt=1)
    g = _group(dmod.render_page("tok", {}), iid)
    assert "bulkf" not in g and "제안대로 답</button>" in g


def test_parked_group_and_other_views_have_no_bulk(conn):
    """밀어 둔 묶음과 전체·만료 보기는 일괄 줄이 없다(합격선 밖)."""
    import decisions as dmod
    iid, ids = _seeded_issue(conn)
    for d in ids:
        conn.execute("UPDATE issue_decision SET deferred_at='2026-12-05T00:00:00' WHERE id=?", (d,))
    conn.commit()
    h = dmod.render_page("tok", {})
    assert "밀어 둔 결정" in h and "bulkf" not in _group(h, iid)
    assert "bulkf" not in _group(dmod.render_page("tok", {"f": ["all"]}), iid)


def test_accept_proposals_back_decisions_returns_there(conn, monkeypatch):
    """JS 없이 POST 된 일괄 폼은 `/decisions` 로 돌아온다."""
    import batch
    import decisions as dmod
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))
    iid, ids = _seeded_issue(conn)
    _c, obj, loc = dmod.handle_accept_proposals(iid, {"d": _bulk_fields(conn, ids[2:4]), "back": ["decisions"]})
    assert obj["ok"] == ids[2:4] and loc == "/decisions"


def test_issue_detail_bulk_keeps_its_words(conn):
    """이슈 상세 결정 카드는 종전 글 그대로 — 덮는 목록이 위다."""
    import issues
    iid, _ids = _seeded_issue(conn)
    h = issues.decision_card("tok", iid, "/issues")
    assert 'data-where="위"' in h and "위 3건을 보이는 제안대로 한 번에 답한다" in h


def test_decide_js_reads_where_and_restores_on_decisions():
    import ui
    js = ui.DECIDE_JS
    assert "getAttribute('data-where')" in js
    assert "document.querySelector('.chips')" in js


# --- 대화 면 → 결정 ----------------------------------------------------------------

def _talk(iid, monkeypatch):
    import commits
    import talkview
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    code, h = talkview.render_page("tok", iid, agents={}, registry=None)
    assert code == 200
    return h


def test_talk_band_under_head_links_to_decision_card(conn, monkeypatch):
    """머리 줄 바로 아래 띠 — 머리 줄에 끼우면 폰에서 제목이 한 글자로 줄어 띠로 뺐다."""
    iid, _ids = _seeded_issue(conn)
    conn.commit()
    h = _talk(iid, monkeypatch)
    head_end = h.index("</header>")
    band = h.index(f'<a class="tk-dec" href="/issues/{iid}#idec">')
    assert head_end < band < h.index('class="sc-body"')
    assert "답을 기다리는 결정 4건" in h and "결정 카드에서 답하기" in h
    assert "tk-dec" not in h[h.index('<header class="hd">'):head_end]


def test_talk_without_open_decisions_has_no_band(conn, monkeypatch):
    iid = tracker.create(conn, "결정 없음", size="S")
    conn.commit()
    assert 'class="tk-dec"' not in _talk(iid, monkeypatch)


def test_talk_css_styles_the_decision_band():
    import ui
    assert "#sessionchat.talk>.tk-dec{" in ui.TALK_CSS
