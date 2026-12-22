"""설정 화면의 팀 값(이슈 #20575) — `web/teamset.js` 의 셈만 하는 함수(`window.wdTeamSet`)와, 팀에 이어진 콘솔에서만 서는
`web/settingsfind.js`(「팀이 정한 칸」 보기)·`web/settings.js`(저장 줄)의 행동. 판을 여닫고 줄을 갈아 끼우는 것은 사본 콘솔에서 눈으로 본다."""
import json
import re

import pytest

import settings_page
import teamset_notes
import teamset_view
import ui
from test_filterbox_js import _HARNESS
from test_fboxmenu_js import _tree
from test_sessionchat_js import _node
from test_settingsfind_js import _MORE, _SRC, _card, _row

_NUM = {"l": "크기", "k": "int", "f": "30", "b": [10, 90], "u": "%", "o": [["30", "30%"], ["40", "40%"]]}
_BOOL = {"l": "자동", "k": "bool", "f": "0", "o": [["1", "켬"], ["0", "끔"]]}


def _fn(expr):
    """`wdTeamSet` 을 `F` 로 두고 식 하나를 돌린다 — 설정 화면이 아닌 문서라 듣개는 하나도 안 선다."""
    return _node("var window = {}, document = {querySelector: function(){ return null; }};\n" + ui.SETROW_JS + "\n" + ui.TEAMSET_JS
                 + f"\nvar F = window.wdTeamSet, NUM = {json.dumps(_NUM)}, BOOL = {json.dumps(_BOOL)};\nconsole.log(JSON.stringify({expr}));")


# ── 셈만 하는 함수 ────────────────────────────────────────────────────

def test_particle_is_the_server_rule():
    words = ["켬", "끔", "하루", "30%", "35", "10", "opus", "high", "medium", "「빈 값」", "ㄱ", "9건", "A b.", "sonnet", "xhigh"]
    assert _fn(f"{json.dumps(words)}.map(function(w){{ return F.josa(w, '이', '가'); }})") == [teamset_notes._josa(w, "이", "가") for w in words]


def test_shown_value_reads_labels_units_and_empty_text():
    assert _fn("[F.shown(NUM, '40'), F.shown(NUM, ' 35 '), F.shown(BOOL, 'true'), F.shown(BOOL, ''), F.shown({k:'text'}, ''),"
               " F.shown({k:'text'}, new Array(80).join('가')).length]") == ["40%", "35%", "켬", "끔", "빈 값", 61]


def test_effect_fills_the_value_and_waits_for_a_whole_number():
    s = {**_NUM, "r": {"*": "크기가 {v}{이가} 된다", "40": "마흔이다"}}
    assert _fn(f"['35', '40', '-', ''].map(function(v){{ return F.effect({json.dumps(s)}, v); }}).concat(F.effect(NUM, '35'))") == [
        "크기가 35%가 된다", "마흔이다", "", "", ""]


def test_facts_line_tells_only_what_differs():
    assert _fn("[F.facts(NUM, null, '40'), F.facts(NUM, {v:'35',m:'lock'}, '35'), F.facts(NUM, {v:'35',m:'lock'}, '40'), F.facts(BOOL, {v:'1',m:'default'}, '0')]") == [
        "10~90% · 공장값 30%", "10~90% · 지금 팀 값 35% · 공장값 30%", "10~90% · 지금 팀 값 35% · 내 값 40% · 공장값 30%",
        "지금 팀 값 켬 · 내 값 끔 · 공장값 끔"]


@pytest.mark.parametrize("risk, state, text, off", [
    (False, {"seen": None, "value": "40", "mode": "default"}, "팀 기본값으로 걸기", False),
    (False, {"seen": None, "value": "40", "mode": "lock"}, "잠금으로 걸기", False),
    (True, {"seen": None, "value": "40", "mode": "lock"}, "잠금으로 걸기", True),
    (True, {"seen": None, "value": "40", "mode": "lock", "ack": True}, "잠금으로 걸기", False),
    (False, {"seen": {"v": "40", "m": "lock"}, "value": "40 ", "mode": "lock"}, "지금 팀 값과 같다", True),
    (False, {"seen": {"v": "40", "m": "lock"}, "value": "40", "mode": "default"}, "팀 기본값으로 걸기", False),
    (False, {"seen": None, "value": "40", "mode": "lock", "busy": True}, "거는 중", True),
])
def test_submit_button(risk, state, text, off):
    s = {**_NUM, **({"r": {"*": "{v}"}} if risk else {})}
    assert _fn(f"F.button({json.dumps(s)}, {json.dumps(state)})") == {"text": text, "off": off}


@pytest.mark.parametrize("seen, prev, over", [
    (None, None, False),
    (None, {"value": "35", "mode": "default"}, True),                    # 판을 연 사이 남이 걸었다
    ({"v": "35", "m": "default"}, {"value": "35", "mode": "default"}, False),
    ({"v": "35", "m": "default"}, {"value": "35", "mode": "lock"}, True),
    ({"v": "35", "m": "default"}, {"value": "40", "mode": "default"}, True),
    ({"v": "35", "m": "default"}, None, True),                           # 남이 풀었다
    (None, {"value": "35", "mode": ""}, False),                          # 풀린 자리 표지는 없는 것이다
])
def test_overwrote_compares_what_was_on_screen(seen, prev, over):
    assert _fn(f"F.overwrote(NUM, {json.dumps(seen)}, {json.dumps(prev)})") is over


def test_overwrote_reads_switch_spellings_as_one():
    assert _fn("F.overwrote(BOOL, {v:'1',m:'lock'}, {value:'true',mode:'lock'})") is False


def test_undo_sets_the_previous_row_or_clears():
    assert _fn("[F.undoBody({value:'35',mode:'lock',by:'a'}), F.undoBody({value:'',mode:'default'}), F.undoBody(null), F.undoBody({value:'1',mode:''})]") == [
        {"act": "set", "value": "35", "mode": "lock", "confirm": "1", "undo": "1"},
        {"act": "set", "value": "", "mode": "default", "confirm": "1", "undo": "1"},
        {"act": "clear", "undo": "1"}, {"act": "clear", "undo": "1"}]


def test_failure_says_the_server_reason_or_that_it_did_not_answer():
    assert _fn("[F.why({ok:false,msg:'이제 팀 관리자가 아니다'}), F.why({ok:false}), F.why(null)]") == [
        "이제 팀 관리자가 아니다", "팀 서버가 답하지 않는다", "팀 서버가 답하지 않는다"]


def test_head_swaps_the_hint_for_the_view_buttons():
    assert _fn("[F.headShow(0,false,false), F.headShow(3,false,false), F.headShow(0,true,false), F.headShow(0,false,true)]") == [
        {"seg": False, "hint": True}, {"seg": True, "hint": False}, {"seg": True, "hint": True}, {"seg": False, "hint": False}]


def test_follow_reload_lands_on_the_row_and_keeps_the_filter():
    assert _fn("[F.landUrl('/settings', '?t=1&at=x&done=2', 'view.theme'), F.landUrl('/c/a/settings', '', 'desk.window')]") == [
        "/settings?t=1&at=view.theme", "/c/a/settings?at=desk.window"]


# ── 화면의 두 스크립트 — 팀에 이어진 콘솔 ─────────────────────────────

def _team_row(html, *, tv="35", cls="def", ctl=True, own=False, ft=True):
    """`_row` 의 줄에 팀 줄을 붙인다. `ctl` 이 거짓이면 잠긴 칸이다(컨트롤도 `data-set` 도 없다)."""
    team = f'<div class="tm {cls}"><button type="button" class="tm-b">팀 기본값</button>{"<button data-ts=own>이 값을 내 값으로</button>" if own else ""}</div>'
    html = html.replace('</div><div class="set-h">', team + '</div><div class="set-h">', 1)
    if ft:
        html = html.replace(" data-at=", " data-ft data-at=", 1)
    if tv is not None:
        html = html.replace(" data-at=", f' data-tv="{tv}" data-at=', 1)
    if not ctl:
        html = re.sub(r"<input[^>]*>", '<div class="lockv">켬</div>', re.sub(r' data-set="[^"]*"', "", html, count=1), count=1)
    return html


_CARD = "세션 발사 기본값"
_TEAM_ROWS = (_row("a.ctx", "컨텍스트 상한", fd=True, card=_CARD), _team_row(_row("a.model", "세션 모델", card=_CARD), own=True),
              _team_row(_row("a.lock", "잠긴 칸", fd=True, card=_CARD), ctl=False))


def _page(scenario, *, on=False, c=False, rows=_TEAM_ROWS, done=None):
    ctx = {"admin": True, "warn": "", "portal": "", "res": {}}
    n = sum(" data-ft" in r for r in rows)
    html = (f'<div class="set" data-set-root data-at="" data-c="{int(c)}" data-t="{int(on)}">{settings_page._toc([("sec-a", _CARD)])}<div class="set-main">'
            f'{settings_page._find_bar("", c, None, total=len(rows), n_fd=1, team=(ctx, n, on))}{teamset_view.head(ctx, total=len(rows), n=n, on=on)}'
            f'<form class="set-form"><input type="hidden" name="_fq" value=""><input type="hidden" name="_fc" value=""><input type="hidden" name="_ft" value="">'
            f'{_card("sec-a", _CARD, "".join(rows))}{settings_page._save_bar(done)}</form></div></div>'
            '<button type="button" data-fab-pact="team" aria-pressed="false"></button>')
    return _node(f"var SRC = {json.dumps(_SRC)};\nvar TREE = {json.dumps(_tree('<div>' + html + '</div>'), ensure_ascii=False)};\n" + _HARNESS + _MORE + r"""
      function hit(sel){ fire(D.querySelector(sel), 'click'); }
      function seen(){ return D.querySelectorAll('.set-row').filter(function(x){ return x.getClientRects().length; }).map(function(x){ return x.getAttribute('data-at'); }); }
      function look(){ var m = D.querySelector('[data-fkey=t]'), f = D.querySelector('[data-fkey=c]');
        return {rows: seen(), all: D.querySelector('.tl-s [data-tl=all]').getAttribute('aria-pressed'), team: D.querySelector('.tl-s [data-tl=team]').getAttribute('aria-pressed'),
          fab: D.querySelector('[data-fab-pact=team]').getAttribute('aria-pressed'), menu: [f.getAttribute('aria-checked'), m.getAttribute('aria-checked')], url: URL.search}; }
      function save(){ return D.querySelector('.set-bar').querySelectorAll('button').filter(function(b){ return b.at.type === 'submit'; })[0]; }
""" + "console.log(JSON.stringify((function(){\n" + scenario + "\n})()));")


def test_team_view_shows_only_team_rows_and_goes_to_the_address():
    got = _page("start(''); var a = look(); hit('.tl-s [data-tl=team]'); var b = look(); hit('.tl-s [data-tl=all]'); return [a, b, look()];")
    assert got[0]["rows"] == ["a.ctx", "a.model", "a.lock"] and got[0]["all"] == "true"
    assert got[1] == {"rows": ["a.model", "a.lock"], "all": "false", "team": "true", "fab": "true", "menu": ["false", "true"], "url": "?t=1"}
    assert got[2] == {**got[0], "url": ""}


def test_all_button_counts_what_this_device_draws():
    """「전체 N」은 서버 수가 아니라 필터 칸의 전체 수(이 기기에 선 항목)를 따른다."""
    got = _page("""start(''); return [D.querySelector('.tl-s [data-tl=all] .num').textContent,
      D.querySelector('[data-set-find]').getAttribute('data-wd-total-all')];""")
    assert str(got[0]) == str(got[1]) == "3"


def test_team_view_and_factory_filter_are_one_at_a_time():
    got = _page(r"""
      start('?c=1'); var r = [];
      hit('[data-pact=team]'); r.push(look());
      D.querySelector('[data-wd-fline]').dispatchEvent(new (function(){ this.type = 'wd:fmenu'; this.detail = {key: 'c', on: true}; })()); r.push(look());
      hit('.tl-s [data-tl=all]'); r.push(look());
      return r;""", c=True)
    assert [x["url"] for x in got] == ["?t=1", "?c=1", ""]
    assert [x["rows"] for x in got] == [["a.model", "a.lock"], ["a.ctx", "a.lock"], ["a.ctx", "a.model", "a.lock"]]
    assert [x["team"] for x in got] == ["true", "false", "false"]
    assert got[0]["menu"][0] == "false" and got[2]["menu"] == ["false", "false"]


def test_team_view_keeps_the_row_whose_undo_is_standing():
    rows = (_team_row(_row("a.ctx", "컨텍스트 상한", card=_CARD), tv=None, cls="done", ft=False),) + _TEAM_ROWS[1:]
    assert _page("start('?t=1'); return seen();", on=True, rows=rows) == ["a.ctx", "a.model", "a.lock"]


def test_empty_team_view_offers_the_way_back():
    got = _page(r"""
      start('?t=1'); var z = D.querySelector('[data-wd-fzt]'), b = D.querySelector('[data-tall]'), r = [z.textContent, b.hidden, D.querySelector('.set-main').hasAttribute('data-team')];
      hit('[data-tall]'); return r.concat([b.hidden, seen().length, D.activeElement === D.querySelector('[data-set-find]')]);""", on=True, rows=_TEAM_ROWS[:1])
    assert got == ["팀이 정한 칸이 없다", False, False, True, 1, True]


def test_locked_row_is_reached_through_its_team_line_and_not_saved():
    got = _page(r"""
      start('?t=1'); var i = D.querySelector('[data-set-find]');
      row('a.model').removeAttribute('data-ft'); WIN.wdSetFind.rerun();
      fire(i, 'keydown', {key: 'ArrowDown'}); return [seen(), D.activeElement.className];""", on=True)
    assert got == [["a.lock"], "tm-b"]


def test_save_bar_on_a_team_console():
    got = _page(r"""
      start(''); var r = {}, n = function(){ return D.querySelector('.set-n').textContent; }, own = row('a.model').querySelector('[data-ts=own]');
      r.idle = [n(), save().disabled, own.hidden];
      type('set-a_ctx', '나'); type('set-a_model', '나');
      r.on = [n(), save().disabled, own.hidden, was('a.ctx'), was('a.model')];
      hit('.tl-s [data-tl=team]'); fire(D.querySelector('.set-form'), 'submit'); r.sent = [hid('_ft'), hid('_fc'), hid('_changed')];
      type('set-a_ctx', '가'); type('set-a_model', '가'); r.off = [n(), save().disabled, own.hidden];
      return r;""", done=2)
    assert got["idle"] == ["저장했다 2건", True, False]
    assert got["on"] == ["저장 전 2건", False, True, "저장 전 — 전 값 가", "저장 전 — 전 값 가 · 내 값만 바뀐다"]
    assert got["sent"] == ["1", "", "a_ctx,a_model"]
    assert got["off"] == ["저장 전 없음", True, False]


def test_save_bar_rereads_a_swapped_row():
    """줄이 갈리면 옛 칸이 아니라 새 칸을 센다 — 잠긴 채 돌아온 칸은 저장 줄에서 빠진다."""
    got = _page(r"""
      start(''); var n = function(){ return D.querySelector('.set-n').textContent; };
      type('set-a_model', '나'); var a = n(); row('a.model').removeAttribute('data-set'); WIN.wdSetBar.scan(); return [a, n(), WIN.wdSetBar.n(), save().disabled];""")
    assert got == ["저장 전 1건", "저장 전 없음", 0, True]
