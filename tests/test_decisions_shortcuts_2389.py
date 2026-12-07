"""결정 화면 바로 가기(이슈 #2389) — `/decisions` 묶음 카드의 「제안대로 n건 보내기」·대화 면 입구, 대화 면의 열린 결정 입구."""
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


def test_group_head_links_to_talk_face(conn):
    """「전체」 보기의 묶음 카드 머리는 그 이슈 대화 면 입구를 그대로 둔다. 열림 보기는 줄 자체가 대화 화면으로 간다(이슈 #2403)."""
    import decisions as dmod
    iid, _ids = _seeded_issue(conn)
    g = _group(dmod.render_page("tok", {"f": ["all"]}), iid)
    head = g[:g.index("</div>")]
    assert f'href="/issues/{iid}/talk"' in head and f">{dmod.TALK_LINK}</a>" in head


def test_decisions_screen_has_no_bulk_now(conn):
    """이슈 #2403 판단 1·39 — 결정 화면 열림 보기는 목록만이라 #2389 의 묶음 일괄 줄이 없다(밀어 둔 구역·전체 보기도).
    「제안대로 n건 보내기」는 이슈 상세 결정 카드에 그대로다(`test_issue_detail_bulk_keeps_its_words`)."""
    import decisions as dmod
    iid, ids = _seeded_issue(conn)
    assert "bulkf" not in dmod.render_page("tok", {})
    for d in ids[:2]:
        conn.execute("UPDATE issue_decision SET deferred_at='2026-12-05T00:00:00' WHERE id=?", (d,))
    conn.commit()
    h = dmod.render_page("tok", {})
    assert "밀어 둔 결정" in h and "bulkf" not in h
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
    """이슈 상세 결정 카드는 덮는 목록이 위다."""
    import issues
    iid, _ids = _seeded_issue(conn)
    h = issues.decision_card("tok", iid, "/issues")
    assert 'data-where="위"' in h and "위에 보이는 답 4건이 나간다 · 10초 안에 되돌릴 수 있다" in h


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


def test_talk_band_under_head_opens_decision_card(conn, monkeypatch):
    """머리 줄 바로 아래 띠 — 머리 줄에 끼우면 폰에서 제목이 한 글자로 줄어 띠로 뺐다. 누르면 바닥 칸 결정 카드를 편다
    (`#dec`, 이슈 #2403 판단 28)."""
    iid, _ids = _seeded_issue(conn)
    conn.commit()
    h = _talk(iid, monkeypatch)
    head_end = h.index("</header>")
    band = h.index('<a class="tk-dec" href="#dec"')
    assert head_end < band < h.index('class="sc-body"')
    assert "남은 결정 4건" in h and "결정 카드 펴기" in h and "priority_high" in h[band:band + 300]
    assert "건 답함" not in h[band:h.index('class="sc-body"')]            # 이번 묶음에 답한 것이 없으면 「m건 중 k건」을 안 단다
    assert "tk-dec" not in h[h.index('<header class="hd">'):head_end]


def test_talk_without_open_decisions_has_no_band(conn, monkeypatch):
    iid = tracker.create(conn, "결정 없음", size="S")
    conn.commit()
    assert 'class="tk-dec"' not in _talk(iid, monkeypatch)


def test_talk_css_styles_the_decision_band():
    import ui
    assert "#sessionchat.talk>.tk-dec{" in ui.TALK_CSS
