"""이슈 본문·편집창 통합(이슈 #68 4항) — 같은 자리에서 읽고 고친다."""
import re

import issues
import tracker
import ui
from helpers import css_rule as _rule


def _mk(body="본문 한 줄", title="제목"):
    conn = tracker.connect()
    iid = tracker.create(conn, title, body=body, size="M")
    conn.close()
    return iid


def _html(iid, **kw):
    code, html = issues.render_issue_detail("tok", iid, **kw)
    # 빈 껍데기 `ui.page("t","")` 가 이미 23KB 라 길이 가드는 공허하다 —
    # 이 화면에만 있는 마커로 "정말 그 화면인가"를 잰다(독립 리뷰 Minor).
    assert code == 200 and 'class="card bodycard"' in html
    return html


# ── 통합 ────────────────────────────────────────────────────────────────

def test_edit_form_lives_in_the_body_card():
    """본문과 편집이 한 카드다 — 예전엔 편집이 리포트·계보 카드 **뒤**에 있어,
    한 줄 고치려면 화면 두 판을 지나 내려가야 했다."""
    html = _html(_mk())
    card = html[html.index('class="card bodycard"'):]
    card = card[:card.index("<!--/bodycard-->")]
    assert 'name="body"' in card and 'name="title"' in card
    assert "본문 한 줄" in card


def test_body_card_follows_the_log_when_there_is_nothing_to_read():
    """본문 열은 결정(`.ig-top`), 리포트(`.ig-rep`), 기록(`.ig-log`), 본문(`.ig-body`)의 차례다(이슈 #20621 판 3) —
    읽을 것이 없는 이슈도 기록이 본문보다 먼저고, 편집 중에는 본문이 기록 앞에 선다. 앞의 두 칸은 비어 카드가 없다."""
    iid = _mk()
    for edit, order in ((False, ("log", "body")), (True, ("body", "log"))):
        html = _html(iid, edit=edit)
        main = html[html.index('<div class="id-main">'):html.index('<aside class="id-side"')]
        at = [main.index(f'<div class="ig-{n}">') for n in ("top", "rep") + order]
        assert at == sorted(at), (edit, at)
        assert 'class="card' not in main[:at[1]]                           # 비어 있는 결정·리포트 자리
        assert main.index('class="card bodycard"') > main.index('<div class="ig-body">')


def test_no_separate_edit_details_card_remains():
    """옛 접기 카드가 남아 있으면 편집 입구가 둘이 된다(부재 단언)."""
    html = _html(_mk())
    assert f'<summary>{ui.icon("edit")} 편집</summary>' not in html
    assert html.count('name="body"') == 1       # 본문 입력칸은 하나뿐


def test_read_and_edit_panes_never_show_together():
    """둘 다 보이면 제목·본문이 화면에 두 번 나온다 — 편집을 접어 뒀던
    이슈 #25 6항의 이유가 그대로 되살아난다. CSS 가 한쪽만 남긴다."""
    assert "display:none" in _rule(ui.CSS, ".edittog:not(:checked)~.pane.edit")
    assert "display:none" in _rule(ui.CSS, ".edittog:checked~.pane.view")


def test_toggle_checkbox_precedes_both_panes():
    """`~` 는 **뒤따르는** 형제만 잡는다 — 순서가 뒤집히면 규칙이 통째로 죽는다."""
    html = _html(_mk())
    assert (html.index('class="edittog"') < html.index('class="pane view"')
            < html.index('class="pane edit"'))


# ── 열린 채로 오기 ───────────────────────────────────────────────────────

def _toggle_tag(html):
    """체크박스 태그 한 개만 떼어 온다 — 페이지 전체를 훑으면 CSS 의
    `:checked` 규칙이 걸려 늘 통과한다."""
    i = html.index('class="edittog"')
    return html[i:html.index(">", i)]


def test_edit_flag_opens_the_pane():
    iid = _mk()
    assert "checked" not in _toggle_tag(_html(iid))
    assert "checked" in _toggle_tag(_html(iid, edit=True))


def test_save_and_stay_returns_with_edit_open():
    """'저장하고 계속'은 편집을 이어 하겠다는 뜻이다 — 닫힌 채로 돌려보내면
    고칠 때마다 편집을 다시 열어야 한다."""
    assert issues.detail_loc(7, "/issues", edit=True) == "/issues/7?edit=1"
    assert issues.detail_loc(7, "/plan", edit=True) == "/issues/7?back=/plan&edit=1"
    assert issues.detail_loc(7, "/issues") == "/issues/7"   # 종전 그대로


def test_stay_button_lands_on_edit_open_url():
    iid = _mk()
    code, _, loc = issues.handle_update(
        iid, {"token": ["tok"], "title": ["새 제목"], "body": ["x"],
              "state": ["open"], "prio": ["normal"], "stay": ["1"]})
    assert code == 200 and loc.endswith("edit=1")


def test_empty_body_still_offers_edit():
    html = _html(_mk(body=""))
    assert 'class="pane edit"' in html and 'name="body"' in html


def test_console_route_passes_the_edit_flag(monkeypatch):
    """서버가 `?edit=1` 을 안 넘기면 '저장하고 계속'이 만든 URL 이 무의미해진다.
    렌더 함수가 아니라 **라우트를 지나** 재야 인자 누락이 잡힌다."""
    import console
    from helpers import LiveConsole
    monkeypatch.setattr(console, "_agents_or_none", lambda: ({}, ""))
    iid = _mk()
    with LiveConsole() as c:
        code, closed = c.get(f"/issues/{iid}")
        code2, opened = c.get(f"/issues/{iid}?edit=1")
    assert code == 200 and code2 == 200
    assert "checked" not in _toggle_tag(closed)
    assert "checked" in _toggle_tag(opened)


def test_edit_pane_can_be_closed_again():
    """옛 `<details>` 는 summary 를 다시 눌러 접혔다. 토글로 바꾸면서 닫는 길이
    사라지면, '저장하고 계속'이 `?edit=1` 로 돌아오므로 새로고침해도 편집
    상태다 — 고친 결과를 읽으려면 목록에 나갔다 다시 들어와야 했다(리뷰 I5)."""
    iid = _mk()
    html = _html(iid)
    card = html[html.index('class="card bodycard"'):html.index("<!--/bodycard-->")]
    edit_pane = card[card.index('class="pane edit"'):]
    assert f'for="edittog{iid}"' in edit_pane          # 편집 pane 안에 닫는 길
    assert "읽기로</label>" in edit_pane               # 라벨이 온전히 닫힌다


def _view(iid):
    html = _html(iid)
    return html[html.index('<div class="pane view">'):html.index('<div class="pane edit">')]


def test_reading_pane_has_a_phone_clip():
    """폰과 한 칸 배치는 본문을 세 줄만 보이고 「본문 모두 보기」로 편다(이슈 #2309) — 스크립트 없이 체크 칸이 가르고, 펼친 기억은 탭에 남는다."""
    iid = _mk("첫 줄\n\n둘째 줄")
    view = _view(iid)
    tog = re.search(r'<input type="checkbox" class="bodytog"[^>]*>', view).group(0)
    assert f'id="bodytog{iid}"' in tog and 'data-keep-tab="body"' in tog and "data-fresh-ignore" in tog
    assert view.index('class="bodytog"') < view.index('<div class="id-clip">') < view.index(f'<label class="bodylbl" for="bodytog{iid}"')
    clip = view[view.index('<div class="id-clip">'):view.index('<label class="bodylbl"')]
    assert "둘째 줄" in clip and "편집" not in clip
    assert "본문 모두 보기" in view and "본문 접기" in view


def test_empty_body_has_nothing_to_unfold():
    view = _view(_mk(""))
    assert "본문이 없다" in view and "bodytog" not in view and "편집" in view
