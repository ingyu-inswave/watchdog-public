"""도는 이슈 행 밀어 가기(이슈 #2376) — 「이슈」 진행 중 행이 표식(왼쪽 대화 · 오른쪽 정보)을 달고, `/issues` 쪽이 밀기 엔진을
싣고, 엔진의 띠 글 표가 한 곳이다. 옛 「지금」 돌고 있음 행은 #20145 판 2 로 걷었다. 손짓 실행은 `tests/live/swipe-go.mjs` 가 잰다."""
import re

import config
import flow_view as fv
import ui
from test_flow_page import _fact, _issue, _row_blocks, _rows, _sess

SWIPE = open(fv.__file__.rsplit("/", 1)[0] + "/web/swipe.js", encoding="utf-8").read()


def _attrs(h):
    return dict(re.findall(r'(data-swipe-go|data-swipe-[lr]|data-go-\w+)(?:="([^"]*)")?', h))


def test_issue_list_go_rows_are_me_run_done():
    """내 차례·진행 중·최근 끝남 이슈 행이 민다(이슈 #2417 판단 11·25) — 대화 주소는 가장 나중 세션 자리(`#s-<sid8>`)까지.
    대기 행·이슈 없는 세션 행은 안 민다."""
    rows = _rows([_issue(1, "doing"), _issue(2), _issue(3), _issue(4, "done", done_at="2026-10-14T13:00:00")],
                 sess=[_sess(1, "work", "working"), _sess(3, "wait", "decision", bg="33333333"),
                       _sess(None, "work", "working", bg="bbbbbbbb")],
                 ffacts={1: {**_fact(1, "doing", sess_n=1), "sid8": "abcd1234"}, 4: _fact(4, "done")})
    h = fv.render_list(rows, token="T") + fv.render_list(rows, tab="done", token="T")   # 끝난 행은 셋째 탭 「끝남」(이슈 #20361)
    blocks = {b: blk for blk in _row_blocks(h) for b in re.findall(r'data-key="([^"]+)"', blk)[:1]}
    assert {r["key"]: r["bucket"] for r in rows if not r["free"]} == {"issue-1": "run", "issue-2": "wait",
                                                                       "issue-3": "me", "issue-4": "done"}
    run1 = _attrs(blocks["issue-1"].split(">", 1)[0])
    assert run1["data-swipe-l"] == "talk" and run1["data-swipe-r"] == "info"
    assert run1["data-go-talk"] == "/issues/1/talk#s-abcd1234" and run1["data-go-info"] == "/issues/1#info"
    assert '<a class="wf-gl" href="/issues/1/talk#s-abcd1234" data-tap="talk" data-nav-main' in blocks["issue-1"]   # 누르면 대화(#20027)
    # 끝남 탭에서 거를 때의 작업 탭 층(옛 그림)도 같은 곳으로 간다
    assert '<a class="wf-go" href="/issues/1/talk#s-abcd1234" data-tap="talk" data-nav-main' in fv.render_list(rows, tab="done", token="T", q="#1")
    assert _attrs(blocks["issue-3"].split(">", 1)[0])["data-go-talk"] == "/issues/3/talk"
    assert _attrs(blocks["issue-4"].split(">", 1)[0])["data-go-info"] == "/issues/4#info"
    for k in ("issue-2", "bg-bbbbbbbb"):                                     # 대기 행 · 이슈 없는 세션 행
        assert "data-swipe-go" not in blocks[k].split(">", 1)[0], k


def test_unfinished_rows_with_a_session_open_talk_on_tap_and_the_rest_open_info():
    """행을 누르면 산 세션이 있거나, 안 끝났고 세션을 띄운 적이 있는 이슈가 대화다(이슈 #20145 판단 3). 끝난 이슈는 정보이고(이슈 #20090)
    대화로 한 번에 가는 왼쪽 밀기가 남는다. 세션을 띄운 적이 있는 대기 행도 민다(`had_session`). 세션이 없던 행은 정보에 밀기도 없다."""
    rows = _rows([_issue(1), _issue(2), _issue(3), _issue(4, "done", done_at="2026-10-14T13:00:00")],
                 sess=[_sess(3, "wait", "decision", bg="33333333")],
                 ffacts={1: {**_fact(1, sess_n=2), "sid8": "abcd1234"}, 2: _fact(2),
                         4: {**_fact(4, "done", sess_n=1), "sid8": "44444444"}})
    h = fv.render_list(rows, token="T") + fv.render_list(rows, tab="done", token="T")   # 끝난 행은 셋째 탭 「끝남」(이슈 #20361)
    blocks = {b: blk for blk in _row_blocks(h)
              for b in re.findall(r'data-key="([^"]+)"', blk)[:1]}
    assert {r["key"]: r["bucket"] for r in rows} == {"issue-1": "wait", "issue-2": "wait", "issue-3": "me",
                                                         "issue-4": "done"}
    assert '<a class="wf-gl" href="/issues/1/talk#s-abcd1234" data-tap="talk" data-nav-main' in blocks["issue-1"]   # 세션이 멈췄다
    assert '<a class="wf-go" href="/issues/4" data-nav-main' in blocks["issue-4"]         # 끝난 이슈 → 정보
    assert _attrs(blocks["issue-4"].split(">", 1)[0])["data-go-talk"] == "/issues/4/talk#s-44444444"
    a = _attrs(blocks["issue-1"].split(">", 1)[0])
    assert a["data-go-talk"] == "/issues/1/talk#s-abcd1234" and a["data-go-info"] == "/issues/1#info"
    assert '<a class="wf-gl" href="/issues/3/talk" data-tap="talk" data-nav-main' in blocks["issue-3"]   # 산 세션 → 대화
    assert '<a class="wf-gl" href="/issues/2" data-nav-main' in blocks["issue-2"]
    assert "data-swipe-go" not in blocks["issue-2"].split(">", 1)[0]          # 세션 기록 0 인 대기 행은 안 민다


def test_page_and_refresh_fragment_aim_rows_the_same_way(monkeypatch):
    """맨 `/issues` 와 30초 조각이 같은 재료(`_build`)로 행을 짓는다 — 한쪽만 재료가 빠지면 갱신 뒤 누름이 정보로 돌아간다."""
    rows = _rows([_issue(1, "doing")], sess=[_sess(1, "work", "working")],
                 ffacts={1: {**_fact(1, "doing", sess_n=1), "sid8": "abcd1234"}})
    monkeypatch.setattr(fv, "_build", lambda now: (rows, [], "", {}, {}))
    monkeypatch.setattr(fv, "_halts", lambda: [])
    monkeypatch.setattr(fv, "_sink_band", lambda: "")
    want = '<a class="wf-gl" href="/issues/1/talk#s-abcd1234" data-tap="talk" data-nav-main'
    assert want in fv.render_page("T") and want in fv.render_list_fragment("T")


def test_go_hrefs_carry_base_path(monkeypatch):
    monkeypatch.setattr(config, "BASE_PATH", "/watchdog")
    a = _attrs(fv.swipe_go_attrs(7))
    assert a["data-go-talk"] == "/watchdog/issues/7/talk" and a["data-go-info"] == "/watchdog/issues/7#info"


def test_issues_page_loads_swipe_engine(monkeypatch):
    monkeypatch.setattr(fv, "_build", lambda now: ([], [], "", {}, {}))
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
