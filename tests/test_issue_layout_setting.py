"""이슈 #20619 작업 2 — 설정 「이슈 목록 짜임」(`issues.layout`)·「다음 처리 카드 자리」(`issues.next_at`)와 도구 줄의 짜임 단추."""
import datetime as dt
import re

import pytest

import defaults
import flow
import flow_view as fv
import people
import tracker
from test_flow_page import NOW, _issue, _rows

_TAG = re.compile(r'<details class="rowmenu wf-lay".*?</details>', re.S)


def _set(key, value):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, key, value)
    finally:
        conn.close()


@pytest.mark.parametrize("key,values,default", [
    ("issues.layout", ["state", "under", "pins"], "state"),
    ("issues.next_at", ["wait", "top"], "wait"),
])
def test_spec_shape(key, values, default):
    s = defaults.spec(key)
    assert (s.group, s.kind, s.default, s.scope) == ("ui", "select", default, "person")
    assert [v for v, _ in s.options] == values
    assert key in people.PERSON_KEYS


def test_layout_reader_falls_back_to_factory(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    assert fv.layout_of(conn) == "state"
    tracker.setting_set(conn, "issues.layout", "pins")
    assert fv.layout_of(conn) == "pins"
    tracker.setting_set(conn, "issues.layout", "bogus")
    assert fv.layout_of(conn) == "state"

    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("깨짐")
    assert fv.layout_of(Broken()) == "state"


def test_next_at_is_read_into_wait_prefs(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    assert flow.wait_prefs(conn)["next_at"] == "wait"
    tracker.setting_set(conn, "issues.next_at", "top")
    assert flow.wait_prefs(conn)["next_at"] == "top"


@pytest.fixture
def one_row(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))


def _root(html):
    return re.search(r'<div class="wf-list lite"[^>]*>', html).group(0)


def test_page_and_fragment_pass_the_layout(one_row):
    """쪽·30초 조각이 같은 짜임을 싣는다 — 설정을 바꾸면 다음 조각부터 따라온다."""
    assert 'data-layout="state"' in _root(fv.render_page("TOK", now=NOW))
    _set("issues.layout", "under")
    assert 'data-layout="under"' in _root(fv.render_page("TOK", now=NOW))
    assert 'data-layout="under"' in _root(fv.render_list_fragment("TOK", now=NOW))


def test_subtitle_gets_the_layout(one_row, monkeypatch):
    seen = []
    real = fv.subtitle
    monkeypatch.setattr(fv, "subtitle", lambda *a, **kw: seen.append(kw.get("layout")) or real(*a, **kw))
    _set("issues.layout", "pins")
    fv.render_page("TOK", now=NOW)
    fv.render_list_fragment("TOK", now=NOW)
    assert seen == ["pins", "pins"]


def test_button_stands_only_in_the_work_tab_turn_view(one_row):
    page = fv.render_page("TOK", now=NOW)
    assert len(_TAG.findall(page)) == 1
    bar = page[page.index('<div class="wf-bar">'):]
    assert bar.index("wf-lay") < bar.index("wf-tools") < bar.index("ni-new")    # 줄 왼쪽에 짜임, ⋯ 는 「새 이슈」 바로 왼쪽
    assert 'class="wf-seg' not in page   # 보기 칩 줄은 걷었다 — 보기는 제목 탭이 고른다(이슈 #20619)
    for t in ("mine", "done"):
        assert not _TAG.findall(fv.render_page("TOK", now=NOW, t=t))
    for view in ("made", "list", "chains"):
        assert "wf-lay" not in fv.toolbar(view).split("<script", 1)[0]


def test_button_is_a_plain_form_with_a_check_on_the_current_layout():
    html = fv.layout_button("TOK", "under")
    assert re.search(r'<form[^>]* method="post" action="/settings/save"', html)
    assert 'name="token" value="TOK"' in html
    assert "_live" not in html          # 스크립트 없이 내면 204 가 아니라 화면 이동이어야 한다
    got = re.findall(r'<button type="submit" class="mi" role="menuitemradio" name="issues_layout" value="(\w+)"'
                     r' data-name="([^"]+)" aria-checked="(\w+)"', html)
    assert got == [("state", "상태마다 칸", "false"), ("under", "막는 이슈 밑에", "true"), ("pins", "고정 칸 따로", "false")]
    assert 'aria-label="이슈 목록 짜임 — 막는 이슈 밑에"' in html
    assert '<span class="wf-lay-name" data-wf-lay-name>막는 이슈 밑에</span>' in html
    for note in fv.LAYOUT_NOTE.values():
        assert note in html
    assert "disabled" not in html and "팀이 잠갔다" not in html


def test_locked_layout_cannot_be_chosen():
    html = fv.layout_button("TOK", "state", locked=True)
    assert len(re.findall(r'<button [^>]*name="issues_layout"[^>]* disabled>', html)) == 3
    assert "팀이 잠갔다" in html and "/settings?at=issues.layout" in html


def test_page_marks_the_button_locked(one_row, monkeypatch):
    monkeypatch.setattr(defaults, "is_locked", lambda conn, key: key == "issues.layout")
    assert "팀이 잠갔다" in _TAG.search(fv.render_page("TOK", now=NOW)).group(0)


def test_no_js_save_without_live_marker_lands_on_a_page():
    """단추의 폼을 그대로 내면(표식 없는 부분 POST) 저장하고 화면으로 돌린다 — 표식을 실으면 빈 204 라 스크립트 몫이다."""
    import settings_page
    code, _body, loc = settings_page.handle_save({"issues_layout": ["under"]})
    assert (code, loc) == (200, "/settings")        # console 이 loc 를 302 로 낸다
    conn = tracker.connect()
    try:
        assert fv.layout_of(conn) == "under"
    finally:
        conn.close()
    assert settings_page.handle_save({"issues_layout": ["pins"], "_live": ["1"]})[0] == 204
