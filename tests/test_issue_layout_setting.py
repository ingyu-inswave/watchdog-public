"""이슈 목록 짜임(이슈 #20762) — 설정 화면에서 고른다(`issues.layout`). 도구줄에는 단추가 없고, 옛 짜임의 저장된 값은 공장값으로 읽는다."""
import datetime as dt
import re

import pytest

import defaults
import flow
import flow_view as fv
import people
import settings_page
import tracker
from test_flow_page import NOW, _issue, _rows


def _set(key, value):
    conn = tracker.connect()
    try:
        tracker.setting_set(conn, key, value)
    finally:
        conn.close()


def test_spec_shape():
    s = defaults.spec("issues.layout")
    assert (s.group, s.kind, s.default, s.scope) == ("ui", "select", "list", "person")
    assert s.options == (("list", "위에서 아래로"), ("cols", "세 열"), ("time", "시간 순 한 줄")) and tuple(v for v, _n in s.options) == fv.LAYOUTS
    assert "issues.layout" in people.PERSON_KEYS


def test_layout_reader_follows_the_setting_and_falls_back_to_the_factory(tmp_path):
    """고른 값을 읽는다. 안 골랐거나 옛 짜임의 값이거나 모르는 값이거나 못 읽으면 공장값이다."""
    conn = tracker.connect(str(tmp_path / "t.db"))
    for v, want in ((None, "list"), ("cols", "cols"), ("time", "time"), ("list", "list"), ("state", "list"), ("under", "list"), ("pins", "list"), ("bogus", "list")):
        if v:
            tracker.setting_set(conn, "issues.layout", v)
        assert fv.layout_of(conn) == want, v

    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("깨짐")
    assert fv.layout_of(Broken()) == "list"


@pytest.fixture
def one_row(monkeypatch):
    monkeypatch.setattr(flow, "build", lambda conn, now=None, **kw: (_rows([_issue(1)]), [], ""))


def _root(html):
    return re.search(r'<div class="wf-list lite"[^>]*>', html).group(0)


def test_page_and_fragment_pass_the_same_layout(one_row, monkeypatch):
    """쪽·30초 조각이 같은 짜임을 싣는다 — 정본은 `layout_of` 하나다."""
    for v in fv.LAYOUTS:
        monkeypatch.setattr(fv, "layout_of", lambda conn, v=v: v)
        assert f'data-layout="{v}"' in _root(fv.render_page("TOK", now=NOW))
        assert f'data-layout="{v}"' in _root(fv.render_list_fragment("TOK", now=NOW))


def test_the_settings_page_changes_the_next_draw(one_row):
    """설정 화면에서 저장하면 다음에 받는 쪽과 조각이 그 짜임이다."""
    for v in ("cols", "time", "list"):
        assert settings_page.handle_save({"issues_layout": [v]})[0] == 200
        assert f'data-layout="{v}"' in _root(fv.render_page("TOK", now=NOW)) and f'data-layout="{v}"' in _root(fv.render_list_fragment("TOK", now=NOW))


def test_only_the_columns_page_reads_the_remembered_tab_before_the_list(one_row, monkeypatch):
    """세 열의 고른 탭은 목록보다 먼저 뿌리에 적힌다 — 다른 열이 잠깐 보이지 않는다. 다른 짜임과 다른 탭에는 그 스크립트가 없다."""
    for v, t, there in (("cols", "work", True), ("cols", "done", False), ("list", "work", False), ("time", "work", False)):
        monkeypatch.setattr(fv, "layout_of", lambda conn, v=v: v)
        page = fv.render_page("TOK", now=NOW, t=t)
        assert (fv.COL_FIRST_JS in page) is there, (v, t)
    monkeypatch.setattr(fv, "layout_of", lambda conn: "cols")
    page = fv.render_page("TOK", now=NOW)
    assert page.index(fv.COL_FIRST_JS) < page.index('data-pane="list"')


def test_no_layout_button_on_any_issue_page(one_row):
    page = fv.render_page("TOK", now=NOW)
    assert "issues_layout" not in page and "wf-lay" not in page and "목록 짜임" not in page
