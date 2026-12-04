"""도는 이슈 행 밀어 가기(이슈 #2376) — 「지금」 돌고 있음 행과 「이슈」 진행 중 행이 같은 표식(왼쪽 대화 · 오른쪽 정보)을 달고,
`/issues` 쪽이 밀기 엔진을 싣고, 엔진의 띠 글 표가 한 곳이다. 손짓 실행은 `tests/live/swipe-go.mjs` 가 잰다."""
import re

import config
import flow_view as fv
import now_view
import ui
from test_flow_page import _issue, _row_blocks, _rows, _sess
from test_now_view import _m, _run_row

SWIPE = open(fv.__file__.rsplit("/", 1)[0] + "/web/swipe.js", encoding="utf-8").read()


def _attrs(h):
    return dict(re.findall(r'(data-swipe-go|data-swipe-[lr]|data-go-\w+)(?:="([^"]*)")?', h))


def test_now_run_row_marks_talk_left_info_right():
    h = now_view.render_cards(_m(run=[_run_row(1149)]), token="T")
    a = _attrs(h)
    assert "data-swipe-go" in a and a["data-swipe-l"] == "talk" and a["data-swipe-r"] == "info"
    assert a["data-go-talk"] == "/issues/1149/talk#s-abcd1234" and a["data-go-info"] == "/issues/1149"


def test_now_issueless_session_row_has_no_go():
    h = now_view.render_cards(_m(free=[{"bg8": "abcd1234", "title": "잡"}]), token="T")
    assert "data-swipe-go" not in h


def test_issue_list_only_running_issue_rows_get_go():
    rows = _rows([_issue(1, "doing"), _issue(2)],
                 sess=[_sess(1, "work", "working"), _sess(None, "work", "working", bg="bbbbbbbb")])
    h = fv.render_list(rows, token="T")
    blocks = {b: blk for blk in _row_blocks(h) for b in re.findall(r'data-key="([^"]+)"', blk)[:1]}
    run1 = next(v for k, v in blocks.items() if k == "issue-1")
    a = _attrs(run1.split(">", 1)[0])
    assert a["data-swipe-l"] == "talk" and a["data-swipe-r"] == "info"
    assert a["data-go-talk"] == "/issues/1/talk" and a["data-go-info"] == "/issues/1"
    assert '<a class="wf-go" href="/issues/1" data-nav-main' in run1      # #2280 꼴(판 4) — 행 본문 링크 위에서도 민다
    others = [v.split(">", 1)[0] for k, v in blocks.items() if k != "issue-1"]
    assert others and all("data-swipe-go" not in o for o in others)   # 대기 행 · 이슈 없는 세션 행


def test_go_hrefs_carry_base_path(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    a = _attrs(fv.swipe_go_attrs(7))
    assert a["data-go-talk"] == "/watchdog/issues/7/talk" and a["data-go-info"] == "/watchdog/issues/7"
    n = _attrs(now_view.render_cards(_m(run=[_run_row(8)]), token="T"))
    assert n["data-go-talk"] == "/watchdog/issues/8/talk#s-abcd1234"


def test_issues_page_loads_swipe_engine(monkeypatch):
    monkeypatch.setattr(fv, "_build", lambda now: ([], [], ""))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_sink_band", lambda: "")
    page = fv.render_page("T")
    assert ui.SWIPE_JS in page


def test_engine_has_one_label_table_and_binds_go_rows():
    assert "GO={talk:{label:'대화',icon:'forum'},info:{label:'정보',icon:'article'}}" in SWIPE
    assert "bind('body','[data-swipe-go]'" in SWIPE
    # 떠나기 전에 기다리는 지연 동작을 보내고, bfcache 로 돌아오면 행을 제자리로
    assert "gone=r;leave();location.assign(href)" in SWIPE and "settle(r)" in SWIPE


def test_css_gives_go_rows_a_background():
    css = open(fv.__file__.rsplit("/", 1)[0] + "/web/shell.css", encoding="utf-8").read()
    assert ".wf-row[data-swipe-go]{background:var(--surface)}" in css
