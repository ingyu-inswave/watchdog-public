"""구동기 「둘 다」의 고르는 칸 묶음과 「API」 표지(이슈 #20731)."""
import datetime as dt

import pytest

import batch
import defaults
import driver
import flow
import flow_view
import group_view
import helpers
import inbox
import issues
import mine_view
import next_view
import sessionlist
import settings_page
import tracker
import ui
from test_driver_route import _put, _values, conn, fake  # noqa: F401 — 픽스처
from test_flow import _issue, _rows, _sess

CLAUDE_GROUP, API_GROUP = '<optgroup label="Claude">', '<optgroup label="API">'
BASE = [("-", "기본 모델"), ("opus", "opus(기본)"), ("fake-small", "fake-small"), ("fake-big", "fake-big")]


def _setting(key, value):
    c = tracker.connect()
    try:
        defaults.put(c, key, value)
    finally:
        c.close()


def _grouped(html):
    assert CLAUDE_GROUP in html and API_GROUP in html
    head, api = html.split(API_GROUP, 1)
    assert 'value="fake-big"' in api.split("</optgroup>")[0]
    assert 'value="opus"' in head.split(CLAUDE_GROUP, 1)[1]


# ── 묶음 ──

def test_groups_split_by_driver_with_neutral_first_and_unknown_last(fake):
    _put("both")
    options = [("", "정하지 않음"), ("-", "기본 모델"), ("opus", "opus"), ("fake-big", "fake-big"), ("gone/m", "gone/m")]
    assert driver.option_groups(options, driver.group_owners()) == [
        ("", [("", "정하지 않음"), ("-", "기본 모델")]), ("Claude", [("opus", "opus")]),
        ("API", [("fake-big", "fake-big")]), ("", [("gone/m", "gone/m")])]


@pytest.mark.parametrize("on", ["claude", "api"])
def test_one_driver_keeps_one_flat_group(fake, on):
    _put(on)
    assert driver.option_groups(BASE, driver.group_owners()) == [("", BASE)]


def test_no_plugin_keeps_one_flat_group():
    _put("both")
    assert driver.option_groups(BASE, driver.group_owners()) == [("", BASE)]


def test_option_tags_of_a_flat_group_are_plain_options():
    assert ui.option_tags([("", [("a", "A"), ("b", "B<")])], "b") == \
        '<option value="a">A</option><option value="b" selected>B&lt;</option>'


# ── 자리마다 ──

def _job():
    return {"catalog_key": "cut-gate-effect", "key": "k", "model": "fake-big", "effort": ""}


def _detail(conn, model):
    iid = tracker.create(conn, "모델을 정해 둔 이슈", size="S")
    conn.execute("UPDATE issue SET launch_model=? WHERE id=?", (model, iid))
    conn.commit()
    return iid, issues.render_issue_detail("t", iid)[1]


def _idea_detail(conn):
    inbox.handle_new({"text": ["조각"]})
    return inbox.render_detail("t", tracker.list_ideas(conn)[0]["id"])


def _pages(conn):
    """모델 칸이 서는 화면의 글 — 발사 폼·다음 발사 칸(상세), 조각 발사 칸, 배치 두 꼴, 설정."""
    _setting("launch.model", "fake-big")
    return {"상세": _detail(conn, "fake-big")[1], "조각": _idea_detail(conn), "배치": batch._opts_rows(_job()),
            "머지 카드": batch._mq_opts(_job()), "설정": settings_page.render_page("t")}


def _select_of(html, name):
    return html.split(f'name="{name}"', 1)[1].split("</select>", 1)[0]


def test_both_mode_groups_every_model_select(fake, conn):
    _put("both")
    pages = _pages(conn)
    for place, name in (("상세", "model"), ("상세", "launch_model"), ("조각", "model"), ("배치", "model"), ("머지 카드", "model"),
                        ("설정", defaults.form_name("launch.model"))):
        _grouped(_select_of(pages[place], name))
    assert CLAUDE_GROUP not in _select_of(pages["상세"], "effort")


@pytest.mark.parametrize("on", ["claude", "api"])
def test_one_driver_screens_have_no_groups(fake, conn, on):
    _put(on)
    assert not [p for p, html in _pages(conn).items() if "<optgroup" in html]


def test_no_plugin_screens_have_no_groups(conn):
    _put("both")
    assert not [p for p, html in _pages(conn).items() if "<optgroup" in html]


# ── 표지 ──

def _session(conn, iid, drv, model="fake-big", bg="abcdef01"):
    conn.execute("INSERT INTO issue_session(issue_id, tmux, created, model, effort, bg_id, driver) VALUES (?,?,?,?,?,?,?)",
                 (iid, "t", dt.datetime.now().isoformat(timespec="seconds"), model, "", bg, drv))
    conn.commit()


def test_mark_is_only_for_other_drivers():
    assert ui.driver_mark("api") == '<span class="drv-n">API</span> '
    assert ui.driver_mark("claude") == ui.driver_mark("") == ui.driver_mark(None) == ""


def test_issue_rows_carry_the_driver_of_the_last_session(conn):
    a, b = tracker.create(conn, "a", size="S"), tracker.create(conn, "b", size="S")
    _session(conn, a, "api")
    _session(conn, b, "", model="opus", bg="abcdef02")
    got = flow.models_of(conn, [a, b])
    rows = {r["iid"]: r for r in _rows([_issue(a), _issue(b)], models=got, model_dflt=("opus", ""))}
    assert rows[a]["drv"] == "api" and "drv" not in rows[b]
    mark = '<span class="drv-n">API</span>'
    for html in (flow_view.row_html(rows[a]), group_view.row_body(rows[a], "me", now=dt.datetime.now())):
        assert mark in html
    for html in (flow_view.row_html(rows[b]), group_view.row_body(rows[b], "me", now=dt.datetime.now())):
        assert "drv-n" not in html
    assert mark in mine_view.row_html(dict(rows[a], mb=mine_view.item_of(rows[a], dt.date.today())))


def test_session_list_marks_api_sessions(conn):
    a, b = tracker.create(conn, "a", size="S"), tracker.create(conn, "b", size="S")
    _session(conn, a, "api")
    _session(conn, b, "", model="opus", bg="abcdef02")
    rows, _notes = sessionlist.list_rows(conn)
    by = {r["iid"]: r for r in rows}
    assert by[a]["drv"] == "api" and "drv" not in by[b]
    assert '<span class="drv-n">API</span>' in sessionlist._row_html(by[a]) and "drv-n" not in sessionlist._row_html(by[b])


def test_free_session_of_another_driver_is_marked(fake, conn):
    got = fake.start("글", "i1x1", cwd=".", model="fake-big", once=False, display="d", effort=None, skip_perms=False, perm_mode=None)
    tracker.bg_launch_add(conn, got.id8, driver="api")          # 발사가 원장에 적는 것
    rows, _notes = sessionlist.list_rows(conn)
    assert [r["drv"] for r in rows if r["iid"] is None] == ["api"]


def test_issue_list_marks_a_free_session_of_another_driver():
    free = _rows([], [dict(_sess(None, "work", "working"), drv="api")])[0]
    assert free["drv"] == "api" and '<span class="drv-n">API</span>' in flow_view.row_html(free)
    assert "drv" not in _rows([], [_sess(None, "work", "working")])[0]


def test_issue_detail_marks_api_sessions(conn):
    a = tracker.create(conn, "a", size="S")
    _session(conn, a, "api")
    assert '<span class="drv-n">API</span>' in issues.render_issue_detail("t", a)[1]


def test_launch_line_says_the_driver_before_the_first_launch(fake, conn):
    _put("both")
    opts = issues.manual_launch_opts(conn, _detail(conn, "fake-big")[0])
    assert '<span class="drv-n">API</span> fake-big' in next_view.opt_words(opts)
    assert "drv-n" not in next_view.opt_words(opts, html=False)
    assert "drv-n" not in next_view.opt_words(issues.manual_launch_opts(conn, _detail(conn, "opus")[0]))
