"""web/talkmenu.js 의 순수 판단(이슈 #20061) — 5절 상태표, 모델 시트 글과 단추, 끊기는 것의 이름(빈칸 3), 알림 줄 글. 정본은
`specs/2026-12-08-talk-menu-20061-mockups/decisions.md` 와 `proto.html` 의 `menuHtml`·`modelHtml`·`ACT`. node 가 없으면 건너뛴다."""
import json
import re

import pytest

import claude_run
import driver
import ui
from test_sessionchat_js import _node

_ALL = ["low", "medium", "high", "xhigh", "max"]


def _table(*extra, **over):
    """서버 `talkview._model_data` 꼴의 모델 표 — Claude 셋에 `extra` 줄을 잇는다."""
    rows = [[n, n.capitalize(), "claude", _ALL] for n in ("opus", "sonnet", "fable")] + [list(r) for r in extra]
    return {"levels": _ALL, "rows": rows, "pick": "claude", "instead": "opus",
            "labels": {"claude": "Claude", "api": "API"}, "short": list(claude_run.SHORT_MODELS), **over}


API = ("p/big", "p/big", "api", ["low", "high"])
# 페이지처럼 손맛 모듈과 짝 맞추기(`modelpick.js`)가 먼저
_HEAD = ("var window = {};\n" + ui.FEEL_JS + "\n" + ui.MODELPICK_JS + "\n" + ui.TALKMENU_JS
         + "\nvar M = window.WDTalkMenu;\nM.use(" + json.dumps(_table()) + ");\n")
CUR = {"name": "Opus 5.5 high", "model": "opus", "effort": "high"}
SON = {"model": "sonnet", "effort": "high"}


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


def _sheet(**st):
    base = {"c": "busy", "term": False, "fresh": False, "n": 2, "cur": CUR, "next": None, "dflt": None,
            "draft": SON, "cut": "", "unread": 0, "moved": False}
    return _js("M.sheet(" + json.dumps({**base, **st}) + ")")


@pytest.mark.parametrize("v,want", [
    ({"kind": "busy"}, "busy"), ({"kind": "shell"}, "busy"), ({"kind": "busy", "sub": "stop"}, "busy"),
    ({"kind": "busy", "sub": "kill"}, "rest"), ({"kind": "idle"}, "idle"), ({"kind": "gone"}, "off"),
    ({"kind": "none"}, "off"), ({"kind": "card"}, "wait"), ({"kind": "perm"}, "wait"), ({"kind": "wait"}, "wait"),
    ({"kind": "limit"}, "wait"), ({"kind": "waking"}, "rest"), ({"kind": "relay"}, "rest"),
    ({"kind": "loading"}, "rest"), ({"kind": "unknown"}, "rest"), ({"kind": "busy", "lost": True}, "rest"),
    ({"kind": "perm_term"}, "wait"), ({"kind": "ask"}, "wait"), ({"kind": "held"}, "wait"),
    ({"kind": ""}, "off"), ({"kind": "zzz"}, "rest"), ({}, "off"),
    ({"kind": "frelay"}, "rest"), ({"kind": "frelay_fail"}, "off")])
def test_state_class(v, want):
    assert _js("M.cls(" + json.dumps(v) + ")") == want


def test_plan_follows_the_state_table():
    r = _js("""['busy','idle','off','wait','rest'].map(function(c){
      return M.plan({c: c, pinned: false, coord: false, relaunch: 'next', rounds: 2}); })""")
    busy, idle, off, wait, rest = r
    assert (busy["relaunch"], busy["kill"], busy["model"]) == (None, True, {"rest": False})
    assert (idle["relaunch"], idle["kill"]) == (None, True)
    assert off["relaunch"] == {"label": "다시 띄우기", "round": 3} and off["kill"] is False
    assert (wait["relaunch"], wait["kill"], wait["model"]) == (None, True, {"rest": False})
    assert (rest["relaunch"], rest["kill"], rest["model"]) == (None, False, {"rest": True})
    assert busy["sid"] is True and busy["pin"] == {"on": False, "label": "이슈 고정"}


def test_plan_relay_row():
    """⋮ 「새 세션으로 넘어가기」(이슈 #20300 판단 2·13) — 산 세션이 있을 때(busy·idle·wait)만, 조정 이슈·넘기는 중이면 없다. 쉬는
    세션이 없을 때(off)는 그 자리에 「다시 띄우기」가 선다 — 둘이 함께 서지 않는다."""
    r = _js("""['busy','idle','wait','off','rest'].map(function(c){
      return M.plan({c: c, pinned: false, coord: false, relaunch: 'next', rounds: 6}); })""")
    busy, idle, wait, off, rest = r
    for p in (busy, idle, wait):
        assert p["relay"] == {"round": 6, "dim": "6회차를 끄고 7회차로"} and p["relaunch"] is None
    assert off["relay"] is None and off["relaunch"] == {"label": "다시 띄우기", "round": 7}
    assert rest["relay"] is None
    r2 = _js("""[M.plan({c: 'idle', coord: true, rounds: 2}), M.plan({c: 'busy', fr: true, rounds: 2})]""")
    assert r2[0]["relay"] is None and r2[1]["relay"] is None


def test_plan_edges():
    r = _js("""[M.plan({c: 'off', pinned: true, coord: true, relaunch: 'launch', rounds: 0}),
                M.plan({c: 'off', pinned: false, coord: false, relaunch: '', rounds: 1})]""")
    assert r[0]["relaunch"] == {"label": "띄우기", "round": 1} and r[0]["model"] is None
    assert r[0]["pin"] == {"on": True, "label": "고정 해제"}
    assert r[1]["relaunch"] is None and r[1]["sid"] is False


def test_relaunch_names_the_pc_it_runs_on():
    r = _js("""['launch', 'next'].map(function(k){ return M.plan({c: 'off', relaunch: k, pc: 'w1', rounds: 1}).relaunch.label; })""")
    assert r == ["w1 에 띄우기", "w1 에 다시 띄우기"]


def test_plan_hides_relaunch_while_a_registry_session_is_alive():
    """회차가 없어도 등록부에 산 세션이 있으면 서버가 look=live 로 거절한다 — 메뉴에 「띄우기」를 세우지 않는다."""
    r = _js("""[M.plan({c: 'off', pinned: false, coord: false, relaunch: 'launch', rounds: 0, live: true}),
                M.plan({c: 'off', pinned: false, coord: false, relaunch: 'launch', rounds: 0, live: false})]""")
    assert r[0]["relaunch"] is None and r[1]["relaunch"] == {"label": "띄우기", "round": 1}


def test_busy_sheet_offers_cut_then_reserve_last():
    s = _sheet(cut="Bash")
    assert s["lead"] == "지금 2회차는 Opus 5.5 high." and s["moved"] == ""
    assert s["btns"] == [{"act": "now", "cls": "risk", "label": "끊고 지금 Sonnet high로", "disabled": False},
                         {"act": "reserve", "cls": "pri", "label": "다음 회차부터 Sonnet high로", "disabled": False}]
    assert s["rows"][0] == {"tone": "bad", "icon": "warning", "t": "하던 일이 결과 없이 끊긴다 — Bash",
                            "d": "새 모델이 하던 일을 잇는다. 첫 답은 대화를 다시 읽어 느리고 한도를 더 쓴다."}
    assert s["rows"][1] == {"tone": "ok", "icon": "check", "t": "끊기는 일이 없다",
                            "d": "2회차는 Opus 5.5 high로 끝까지 간다."}


def test_thinking_only_has_no_tool_name_and_unread_adds_a_line():
    s = _sheet(cut="", unread=2)
    assert s["rows"][0]["t"] == "하던 일이 결과 없이 끊긴다"
    assert s["rows"][0]["d"].endswith(" 안 읽은 글 2건은 거둔다 — 뒤에 「다시 보내기」가 붙는다.")


def test_same_as_now_locks_cut_and_keeps_or_clears_the_reservation():
    s = _sheet(draft={"model": "opus", "effort": "high"})
    assert s["btns"][0] == {"act": "now", "cls": "risk", "label": "끊고 지금 바꾸기", "disabled": True}
    assert s["btns"][1] == {"act": "reserve", "cls": "pri", "label": "모델이나 effort 를 고른다", "disabled": True}
    s = _sheet(draft={"model": "opus", "effort": "high"}, next=SON)               # 빈칸 11 — 예약 풀기
    assert s["lead"] == "지금 2회차는 Opus 5.5 high. 다음 회차는 Sonnet high."
    assert s["btns"][1] == {"act": "reserve", "cls": "pri", "label": "다음 회차도 Opus 5.5 high로", "disabled": False}
    s = _sheet(next=SON)
    assert s["btns"][1]["label"] == "다음 회차는 이미 Sonnet high" and s["btns"][1]["disabled"] is True


def test_wait_and_terminal_sheets_offer_only_the_next_round():
    s = _sheet(c="wait")
    assert [b["act"] for b in s["btns"]] == ["reserve"] and s["rows"][0]["d"] == "나를 기다리는 동안 2회차 모델은 그대로 둔다."
    s = _sheet(c="idle", term=True)
    assert [b["act"] for b in s["btns"]] == ["reserve"]
    assert s["lead"] == "이 세션은 터미널에서 연 것이라 여기서 모델을 바꾸지 못한다"
    s = _sheet(c="busy", term=True)                        # 터미널 세션은 작업 중이어도 「끊고 지금」이 없다(빈칸 6)
    assert [b["act"] for b in s["btns"]] == ["reserve"] and len(s["rows"]) == 1 and s["rows"][0]["tone"] == "ok"


def test_idle_off_and_fresh_have_one_set_button():
    s = _sheet(c="idle")
    assert s["btns"] == [{"act": "set", "cls": "pri", "label": "Sonnet high로 바꾸기", "disabled": False}]
    assert s["rows"] == [{"tone": "ok", "icon": "check", "t": "쉬는 중이라 끊기는 일이 없다",
                          "d": "다음 글부터 이 모델이 답한다(뜨는 데 30초쯤). 첫 답은 대화를 다시 읽어 느리고 한도를 더 쓴다. "
                               "다음 회차도 이 모델이다."}]
    assert _sheet(c="off")["rows"][0]["t"] == "도는 세션이 없어 끊기는 일이 없다"
    s = _sheet(c="off", fresh=True, cur=None, dflt={"model": "opus", "effort": "high"})
    assert s["lead"] == "아직 띄운 적이 없다. 정하지 않으면 설정 기본값 Opus high로 뜬다."
    assert s["rows"][0]["d"] == "1회차가 이 모델로 뜬다."
    assert _sheet(c="idle", draft={"model": "opus", "effort": "high"})["btns"][0] == \
        {"act": "set", "cls": "pri", "label": "모델이나 effort 를 고른다", "disabled": True}


def test_fresh_without_a_real_default_does_not_print_a_blank_model():
    """서버가 기본값을 안 알리면(`data-dm` 빈 값) 「정하지 않음로」 같은 글이 나가지 않는다."""
    s = _sheet(c="off", fresh=True, cur=None, dflt=None)
    assert "정하지 않음" not in s["lead"] and s["lead"].startswith("아직 띄운 적이 없다.")
    s = _sheet(c="off", fresh=True, cur=None, dflt={"model": "", "effort": ""})
    assert "정하지 않음" not in s["lead"]


def test_unknown_current_model_opens_on_a_full_pick():
    odd = {"name": "Haiku 4 low", "model": "", "effort": ""}
    assert _sheet(c="idle", cur=odd, draft={"model": "", "effort": ""})["btns"][0]["disabled"] is True
    assert _sheet(c="idle", cur=odd, draft={"model": "sonnet", "effort": "low"})["btns"][0]["disabled"] is False
    assert _sheet(c="idle", cur=odd)["lead"] == "지금 2회차는 Haiku 4 low."
    s = _sheet(c="busy", cur=odd, draft={"model": "", "effort": ""})                  # 작업 중 — 「정하지 않음로」 가 안 나온다
    assert [b["label"] for b in s["btns"]] == ["모델이나 effort 를 고른다"] * 2 and all(b["disabled"] for b in s["btns"])
    s = _sheet(c="busy", cur=odd, draft={"model": "sonnet", "effort": "low"})
    assert s["btns"][0] == {"act": "now", "cls": "risk", "label": "끊고 지금 Sonnet low로", "disabled": False}


def test_moved_line():
    assert _sheet(moved=True)["moved"] == "그새 세션이 일을 시작했다. 아직 바꾸지 않았다."


@pytest.mark.parametrize("args,want", [((["Bash"], 0, False), "Bash"), ((["Bash", "Read", "Edit"], 0, False), "Bash 외 2개"),
                                       (([], 2, False), "백그라운드 작업 2개"), (([], 0, True), "백그라운드 작업"), (([], 0, False), "")])
def test_cut_what(args, want):
    assert _js("M.cutWhat(" + ",".join(json.dumps(a) for a in args) + ")") == want


def test_small_helpers():
    r = _js("""[M.ro('Sonnet high'), M.ro('Opus medium'), M.label('fable', 'max'), M.label('', ''),
                M.parseCur('Opus 5.5 high'), M.parseCur(''), M.parseCur('Haiku 4 low')]""")
    assert r[:4] == ["Sonnet high로", "Opus medium으로", "Fable max", "정하지 않음"]
    assert r[4] == {"name": "Opus 5.5 high", "model": "opus", "effort": "high"} and r[5] is None
    assert r[6] == {"name": "Haiku 4 low", "model": "", "effort": "low"}


def test_note_texts():
    r = _js("""[M.noteText('pin-on', {}), M.noteText('pin-off', {n: 1, own: true}), M.noteText('pin-off', {n: 3}),
                M.noteText('pin-fail', {on: true}), M.noteText('reserve', {label: 'Sonnet high', clear: false, n: 2}),
                M.noteText('reserve', {label: 'Opus 5.5 high', clear: true, n: 2}),
                M.noteText('set', {label: 'Sonnet high', fresh: false}), M.noteText('set', {label: 'Sonnet high', fresh: true}),
                M.noteText('now', {label: 'Sonnet high'}), M.noteText('model-fail', {}),
                M.noteText('undo', {label: 'Opus high', next: true}), M.noteText('error', {t: '서버 글'})]""")
    assert r[0] == {"t": "고정했다. 이슈 목록 맨 위에 둔다.", "undo": True, "retry": False, "bad": False}
    assert r[1]["t"] == "고정을 풀었다." and r[1]["undo"] is True
    assert r[2] == {"t": "사슬의 고정 3건을 풀었다.", "undo": False, "retry": False, "bad": False}
    assert r[3] == {"t": "고정을 못 했다 — 관제소에 닿지 않았다. 고정 상태는 그대로다.", "undo": False, "retry": True, "bad": True}
    assert r[4]["t"] == "다음 회차부터 Sonnet high. 2회차는 그대로다." and r[4]["undo"] is True
    assert r[5]["t"] == "다음 회차도 Opus 5.5 high. 2회차는 그대로다."
    assert r[6]["t"] == "Sonnet high로 바꿨다. 다음 글부터 이 모델이 답한다." and r[6]["undo"] is True
    assert r[7]["t"] == "Sonnet high로 바꿨다. 1회차가 이 모델로 뜬다."
    assert r[8] == {"t": "Sonnet high로 바꿨다. 하던 일을 잇는 중이다.", "undo": False, "retry": False, "bad": False}
    assert r[9]["t"] == "모델을 못 바꿨다 — 관제소에 닿지 않았다. 모델과 세션은 그대로다." and r[9]["retry"] is True
    assert r[10]["t"] == "되돌렸다. 다음 회차는 Opus high."
    assert r[11] == {"t": "서버 글", "undo": False, "retry": False, "bad": True}


def test_pin_undo_only_for_one_own_pin_and_undo_failures_show_the_server_text():
    """판정 14 — 되돌리기는 풀린 고정이 이 이슈 하나일 때만. 되돌리기가 `failed`/`unknown` 이면 서버 글을 붙인다."""
    r = _js("""[M.noteText('pin-off', {n: 1, own: false}), M.noteText('pin-off', {n: 1, own: true}),
                M.noteText('pin-fail', {on: false}), M.noteText('undo-fail', {t: '세션을 못 되돌렸다'}),
                M.noteText('undo-fail', {}), M.noteText('undo', {label: 'Opus high', next: false})]""")
    assert r[0]["t"] == "고정을 풀었다." and r[0]["undo"] is False
    assert r[1]["undo"] is True
    assert _js("M.noteText('pin-off', {n: 1}).undo") is False                    # own 을 안 알리면 되돌리기 없음
    assert r[2]["t"] == "고정 해제를 못 했다 — 관제소에 닿지 않았다. 고정 상태는 그대로다."
    assert r[3] == {"t": "되돌리지 못했다 — 세션을 못 되돌렸다", "undo": False, "retry": False, "bad": True}
    assert r[4]["t"] == "되돌리지 못했다" and r[4]["bad"] is True
    assert r[5]["t"] == "되돌렸다. 모델은 Opus high."


def test_missing_round_number_never_prints_undefined():
    s = _sheet(n=None)
    assert "undefined" not in json.dumps(s) and s["lead"] == "지금 Opus 5.5 high."
    assert _sheet(c="wait", n=None)["rows"][0]["d"] == "나를 기다리는 동안 모델은 그대로 둔다."
    assert _js("M.noteText('reserve', {label: 'Sonnet high', clear: false})")["t"] == "다음 회차부터 Sonnet high."


# ── 모델 시트·보기 설정 시트 HTML(작업 8) ────────────────────────────────────────────────────────────────────────────────

def test_model_sheet_markup_keeps_the_safe_button_last():
    h = _js("""M.modelHtml(M.sheet({c: 'busy', term: false, fresh: false, n: 2, cur: {name: 'Opus 5.5 high', model: 'opus',
               effort: 'high'}, next: null, dflt: null, draft: {model: 'sonnet', effort: 'high'}, cut: 'Bash', unread: 0,
               moved: false}), {model: 'sonnet', effort: 'high'})""")
    assert h.index('id="tk-msh-t"') < h.index('role="radiogroup" aria-label="모델"') < h.index('role="radiogroup" aria-label="effort"')
    assert h.index('data-tm="now"') < h.index('data-tm="reserve"')
    assert 'data-tm="m" data-v="sonnet" aria-checked="true"' in h and 'data-tm="e" data-v="high" aria-checked="true"' in h
    assert 'class="btn risk"' in h and 'class="btn pri"' in h and "높을수록 오래 생각하고 한도를 더 쓴다" in h
    assert 'data-tm="shut" aria-label="닫기"' in h


def test_view_sheet_markup():
    h = _js("""M.viewHtml({view: 'l', pct: 120, theme: 'term-dark', win: '/issues/7/talk?chrome=0'})""")
    assert "보기 설정" in h
    assert 'data-tm="v" data-v="l" aria-checked="true"' in h and ">120%<" in h
    assert 'href="/issues/7/talk?chrome=0"' in h and "새 창으로 열기" in h
    assert "흐름을 두 손가락으로 집어도 바뀐다" in h
    assert "새 창으로 열기" not in _js("M.viewHtml({view: 'b', pct: 100, theme: 'default', win: ''})")


def _with_view(expr, attrs=None):
    """진짜 `web/view.js`(`test_view_js` 하네스 위)로 `wdView` 를 지은 뒤 같은 창에서 ⋮ 메뉴 스크립트를 돈다 — 테마 견본 줄은
    보기 설정 판과 같은 그리기(`wdView.themeRows`)다."""
    import re
    import view
    from test_view_js import SERVER, _H
    boot = re.fullmatch(r"<script>(.*)</script>", view.boot_script(), re.S).group(1)
    js = (f"var BOOT = {json.dumps(boot)}; var SRC = {json.dumps(ui.VIEW_JS)};" + _H + f"run({json.dumps(dict(SERVER, **(attrs or {})))});\n"
          + "var window = {wdView: wdView};\n" + ui.FEEL_JS + "\n" + ui.TALKMENU_JS + "\nvar M = window.WDTalkMenu;\n"
          + f"console.log(JSON.stringify({expr}));")
    return _node(js)


def test_viewhtml_lead_and_grid():
    """판단 13 — 머리글은 「글자 크기와 테마는 관제소 모든 화면에, 줄 간격과 글꼴은 대화 화면에만 걸린다. 도구 줄 보기는 이 기기에만 남는다.」, 테마는 드롭다운이 아니라
    폰 보기 설정 판과 같은 두 줄 격자 견본 라디오 열 개(`.vph .vthl`). 줄마다 이 시트의 `data-tm="th"` 를 단다."""
    import re
    h = _with_view("M.viewHtml({view: 'b', pct: 100, theme: 'term-dark', gap: 3, font: 'pretendard', win: ''})")
    assert '<p class="tm-lead">글자 크기와 테마는 관제소 모든 화면에, 줄 간격과 글꼴은 대화 화면에만 걸린다. 도구 줄 보기는 이 기기에만 남는다.</p>' in h
    assert "tk-msh-th\"" not in h and "<select" not in h and "대화 테마" not in h
    grid = h[h.index('id="tk-msh-thl"') - len('<div class="tm-lg" '):]
    fonts = re.findall(r'<button type="button" class="vthi" role="radio"[^>]*data-tm="fo" data-v="(\w+)"', h[:len(h) - len(grid)])
    assert fonts == ["pretendard", "noto", "notocjk", "plex"] and h.count('data-tm="g"') == 3 and ">넓게 3/5</button>" in h      # 이슈 #20662
    assert '<div class="tm-lg" id="tk-msh-thl">테마</div><div class="vthl" role="radiogroup" aria-labelledby="tk-msh-thl">' in grid
    radios = re.findall(r'<button type="button" class="vthi" role="radio"[^>]*>', grid)
    assert len(radios) == 10 and all('data-tm="th" data-v="' in r and "data-vtheme" not in r for r in radios)
    on = [r for r in radios if 'aria-checked="true"' in r]
    assert len(on) == 1 and 'data-v="term-dark"' in on[0] and 'tabindex="0"' in on[0]
    assert 'class="vsw" data-sw="light"' in grid and 'class="vsw" data-sw="term-cool"' in grid


def test_viewhtml_locked_by_team():
    """팀이 잠근 손잡이(이슈 #20575) — 크기 세 단추는 꺼지고 테마 줄은 흐리고 설정의 그 칸으로 가는 줄 하나가 선다. 안 잠겼으면 없다."""
    import re
    expr = "M.viewHtml({view: 'b', pct: 100, theme: 'default', win: ''})"
    both = _with_view(expr, {"data-view-lock": "view.theme view.fz_desk"})
    assert len(re.findall(r'data-tm="z"[^>]* disabled>', both)) == 3 and both.count('data-tm="th"') == both.count('aria-disabled="true"') == 10
    assert re.findall(r'<a class="tlock vlock" href="([^"]*)">([^<]*)</a>', both) == [("/settings?at=view.theme", "팀이 잠갔다 — 설정에서 보기")]
    size = _with_view(expr, {"data-view-lock": "view.fz_desk"})
    assert "at=view.fz_desk" in size and "aria-disabled" not in size and len(re.findall(r'data-tm="z"[^>]* disabled>', size)) == 3
    free = _with_view(expr)
    assert "tlock" not in free and "disabled" not in free


def test_model_sheet_markup_details():
    """고른 것만 `tabindex="0"`(아무것도 안 골랐으면 첫 칸), 「그새」 줄은 알림 꼴, 잠긴 단추는 `disabled`, 모든 글은 이스케이프한다.
    새 창 링크는 같은 이슈를 같은 창 이름(`wd-talk-<id>`)으로 연다."""
    h = _js("""M.modelHtml(M.sheet({c: 'idle', term: false, fresh: false, n: 1, cur: {name: '<b>Haiku 4</b>', model: '', effort: ''},
               next: null, dflt: null, draft: {model: '', effort: ''}, cut: '', unread: 0, moved: true}), {model: '', effort: ''})""")
    assert "<b>Haiku" not in h and "&lt;b&gt;Haiku 4&lt;/b&gt;" in h
    assert 'data-tm="m" data-v="opus" aria-checked="false" tabindex="0"' in h
    assert 'data-tm="m" data-v="sonnet" aria-checked="false" tabindex="-1"' in h
    assert '<div class="tm-moved" role="alert">' in h and "그새 세션이 일을 시작했다. 아직 바꾸지 않았다." in h
    assert 'data-tm="set" disabled>모델이나 effort 를 고른다<' in h
    assert '<div class="tm-cut ok">' in h and '<p class="tm-d">' in h
    v = _js("""M.viewHtml({view: 'a', pct: 100, theme: 'default', win: '/base/issues/12/talk?chrome=0'})""")
    assert 'target="wd-talk-12"' in v and 'data-tm="win"' in v and 'data-tm="z" data-v="-1" aria-label="글자 작게"' in v
    assert 'data-tm="z" data-v="0" aria-label="기본 크기로"' in v and 'data-tm="z" data-v="1" aria-label="글자 크게"' in v
    assert "전부 펼침" in v


def test_sheet_css_lives_outside_the_root_and_keeps_the_feel_values():
    """시트 글은 셸 시트(뿌리 밖)에도 서니 `.tm-*` 은 `#sessionchat` 에 가두지 않고 토큰을 다시 쥔다. 실행 단추 꼴은 셸 시트와 뜬 칸
    둘 다에서 서고(판정 3), 폰은 48px. 뜬 칸은 고정 자리·z 15·열기 300ms(들어오는 곡선)·움직임 줄이기면 없음(9절). 바닥 손잡이는
    단추 초기화와 초점 테(판정 13). 빨강은 `--danger`(판정 3)."""
    css = ui.TALK_CSS
    assert ".tm-sh{--fs-meta:12px;--fs-code:13px;--fs-body:14px;--w-strong:600;--tap:32px;" in css
    assert "@media (pointer:coarse){.tm-sh{--tap:44px}}" in css
    assert ".tm-cut.bad{color:var(--danger)}" in css and ".tm-cut.ok{color:var(--ok)}" in css and "var(--bad)" not in css
    assert ".tm-d{margin:4px 0 0;padding-left:24px;font-size:calc(13px * var(--uz, 1));line-height:1.5;color:var(--muted);word-break:keep-all;" in css
    assert ":is(#sessionchat,.sheet) .tm-go .btn.risk{background:var(--surface);border:1px solid var(--danger);color:var(--danger)}" in css
    assert "@media (max-width:1179px) and (pointer:coarse),(max-width:767px){:is(#sessionchat,.sheet) .tm-go .btn{min-height:48px}}" in css
    assert ".tm-seg>button[aria-checked=true]{background:var(--sel-bg);" in css
    assert "#sessionchat.talk>.tk-msheet{position:fixed;z-index:15;" in css
    assert ".tk-msheet.in{opacity:1;transform:none;transition-timing-function:cubic-bezier(0.05,0.7,0.1,1)}" in css
    assert "@media (prefers-reduced-motion:reduce){#sessionchat.talk>.tk-msheet{transition:none}}" in css
    assert "#sessionchat.talk>.tk-msheet[hidden]{display:none}" in css
    assert "#sessionchat.talk button.sl-m:focus-visible{outline:2px solid var(--accent);outline-offset:2px}" in css


def test_menu_opener_is_drawer_tile():
    """#20071 결정 18(16절 1·2·4) — 폰 ⋮ 손잡이는 ＋ 서랍 「메뉴」 칸(`[data-d=menu]`)이고 머리 줄 ⋮(`.tk-more`)는 없다. 메뉴 항목·
    차례·이름은 #20061 그대로이고, 넓은 창의 「화면 보내기」(#20110)가 둘째 묶음 끝에, 다음 결정·결정 목록(#20435)이 그 묶음 앞에, 「여기서 묻기」(#20628)가 「새 창으로 열기」 앞에, 「집중 보기」(#20741, `data-fo`)가 「보기 설정」 뒤에 더 섰다."""
    import re

    import talkview
    assert ".tk-more" not in ui.TALKMENU_JS and ".tk-more" not in ui.SESSIONCHAT_JS
    assert "[data-d=menu]" in ui.TALKMENU_JS and "[data-d=menu]" in ui.SESSIONCHAT_JS
    facts = {"pinned": False, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 2}
    h = talkview._menu_html(7, None, token="t", facts=facts)
    assert re.findall(r'data-act="([a-z-]+)"', h) == ["pin", "model", "relaunch", "relay-now", "tl-open", "find", "sheet", "viewset", "newwin", "tl-open",
                                                       "kill"]          # 새 세션으로 넘어가기(이슈 #20300)는 다시 띄우기 바로 뒤
    assert re.findall(r'<span class="l">([^<]+)</span>', h) == \
        ["이슈 고정", "모델 바꾸기", "다시 띄우기", "새 세션으로 넘어가기", "다음 결정", "결정 목록", "이슈 정보", "대화 목록", "이 대화에서 찾기", "받는 세션 바꾸기", "보기 설정", "집중 보기", "여기서 묻기", "새 창으로 열기", "대화 목록", "보기 설정", "화면 보내기", "세션 끄기"]


def test_fold_steps_follow_the_order_until_the_title_has_room():
    """머리 줄 접기(이슈 #20278, 단추 규칙 2.5절) — 다 편 꼴에서 시작해 제목 칸이 `min` 을 채우는 첫 단계에서 멈춘다. 폭이 0 인 단계(좁은 꼴이
    이미 접은 것)는 지나가고, 다 접어도 모자라면 모든 단계다."""
    r = _js("""[[240, [40, 40, 66, 113]], [239, [40, 40, 66, 113]], [200, [40, 40, 66, 113]], [161, [40, 40, 66, 113]], [121, [40, 40, 66, 113]],
      [60, [40, 40, 66, 113]], [-50, [40, 40, 66, 113]], [225, [0, 40, 0, 0]], [100, []]].map(function(c){ return M.foldSteps(c[0], c[1], 240); })""")
    assert r == [0, 1, 1, 2, 3, 4, 4, 2, 0]


def test_folded_rows_sit_at_the_end_of_the_move_group():
    """머리에서 빠진 세 단추의 줄은 「옮겨 가기·보기」 묶음 끝에 접는 차례로, 숨은 채 선다(판단 74, 보기 설정은 이슈 #20502). 새 창 줄은 이슈 창의 판을 닫는 표(`tk-win1`)를 든다."""
    import re

    import talkview
    facts = {"pinned": False, "coord": False, "pm": "", "pe": "", "dm": "", "de": "", "rounds": 2}
    h = talkview._menu_html(7, None, token="t", facts=facts, session="ab12cd34")
    rows = re.findall(r'<(?:a|button)[^>]*data-fold="(\d)"[^>]*>', h)
    tags = re.findall(r'<(?:a|button)[^>]*data-fold="\d"[^>]*>', h)
    assert rows == ["1", "2", "4"] and all(" hidden" in t for t in tags) and 'class="tk-mi tk-win1"' in tags[0]
    assert "session=ab12cd34" in tags[0] and h.index('data-act="viewset"') < h.index('data-fold="1"') < h.index('data-ss-open=".tk-dmore"')


def test_feel_values_come_from_the_shared_module():
    """손맛 값(알림 줄 4초·둘째 누름 막기 600ms·진동 10ms)은 공용 손맛 모듈 `esqFeel.K` 한 곳이다(이슈 #20186) — 머리에 따로 안 둔다."""
    assert _js("[typeof M.FEEL, window.esqFeel.K.note, window.esqFeel.K.again, window.esqFeel.K.buzz]") == ["undefined", 4000, 600, 10]
    js = ui.TALKMENU_JS
    for s in ("K().again", "K().note", "window.esqFeel.buzz("):
        assert s in js, s
    assert "FEEL" not in js and "vibrate" not in js


def test_secretary_menu_stop_row_follows_the_turn():
    """이슈 #20111 결정 30 — 조수·임시 조수 대화의 ⋮ 메뉴에는 「세션 끄기」 위에 멈춤(`data-act="stop"`)이 있다(폰 보내기가 멈춤으로
    바뀌지 않는 대신). 일하는 중일 때만 서고 쉬거나 멈추는 중이면 숨는다. 누르면 지금 줄 [멈춤]과 같은 조작이다."""
    from test_talk_js import _menu_run
    r = _menu_run("""var w = bootMenu({}, {pre: function(o){
        var b = at(new El('BUTTON'), 'tk-mi tk-mgp'); b.setAttribute('data-act', 'stop'); b.hidden = true; o.menu.sel['[data-act=stop]'] = b; o.stopRow = b;
      }}), o = w.one, out = {};
      w.reply(w.lastLoad(), 200, mfrag('s1', 'busy')); await flush(); o.root.tkMenu.sync();
      out.busy = [o.stopRow.hidden, o.kill.hidden];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s2', 'idle')); await flush(); o.root.tkMenu.sync();
      out.idle = [o.stopRow.hidden, o.kill.hidden];
      w.fire(); w.reply(w.lastLoad(), 200, mfrag('s3', 'unknown')); await flush(); o.root.tkMenu.sync();
      out.unknown = o.stopRow.hidden;
      w.emit(o.root, 'click', {target: {closest: function(){ return o.stopRow; }}}); await flush();
      out.post = w.posts().map(function(c){ return c.url; });
      return out;""")
    assert r["busy"] == [False, False]
    assert r["idle"] == [True, False]
    assert r["unknown"] is True
    assert r["post"] == ["/issues/7/sessionchat/stop"]


def test_plan_has_no_kill_or_relay_for_a_session_open_in_a_terminal():
    """사람 터미널에 켜져 있는 세션(`term`)은 일하는 중·쉬는 중·기다림 어느 때도 「세션 끄기」와 「새 세션으로 넘어가기」가 안 선다.
    같은 값에서 `term` 만 빼면 전처럼 둘 다 선다."""
    for c in ("busy", "idle", "wait"):
        p = _js("M.plan({c: '%s', rounds: 2, term: true})" % c)
        assert p["kill"] is False and p["relay"] is None, c
        p = _js("M.plan({c: '%s', rounds: 2})" % c)
        assert p["kill"] is True and p["relay"] is not None, c


def test_plan_hides_the_model_line_of_a_plain_chat_without_saved_options():
    """일반 대화인데 저장 옵션이 없으면(`opts` '0' — 터미널에서 연 세션이 그렇다) 고를 것이 다음 회차뿐이라 모델 줄이 안 선다. 이슈 대화는 그대로다."""
    assert _js("M.plan({c: 'idle', rounds: 1, plain: true, opts: '0'})")["model"] is None
    assert _js("M.plan({c: 'idle', rounds: 1, plain: true, opts: '1'})")["model"] is not None
    assert _js("M.plan({c: 'idle', rounds: 1, opts: '0'})")["model"] is not None


def _with_table(table, expr):
    return _node(_HEAD + f"M.use({json.dumps(table)});\nconsole.log(JSON.stringify({expr}));")


def _api_sheet(draft, table=None, **st):
    base = {"c": "busy", "term": False, "fresh": False, "n": 2, "cur": CUR, "next": None, "dflt": None,
            "draft": draft, "cut": "", "unread": 0, "moved": False, "driver": "claude"}
    state = json.dumps({**base, **st})
    table = table or _table(API, pick="api", instead="p/big")
    return _with_table(table, f"[M.sheet({state}), M.modelHtml(M.sheet({state}), {json.dumps(draft)})]")


def test_model_cells_come_from_the_server_table():
    """목록은 서버가 준 `rows` 다(이슈 #20644) — 이름표도 그 줄의 것이고, 머리의 모델 이름도 그 표로 읽는다."""
    r = _with_table(_table(API), "[M.modelHtml(M.sheet({c: 'idle', draft: {model: 'p/big', effort: 'high'}}), "
                                 "{model: 'p/big', effort: 'high'}), M.parseCur('p/big high'), M.label('p/big', 'low')]")
    assert re.findall(r'data-tm="m" data-v="([^"]+)"', r[0]) == ["opus", "sonnet", "fable", "p/big"]
    assert r[1] == {"name": "p/big high", "model": "p/big", "effort": "high"} and r[2] == "p/big low"


def test_a_model_of_another_driver_keeps_only_the_next_round_button_alive():
    """고른 모델이 지금 세션의 구동기 것이 아니면 「지금 바꾸기」만 꺼지고 그 줄이 까닭을 말한다. 다음 회차 단추는 산다."""
    sh, _h = _api_sheet({"model": "p/big", "effort": "high"})
    assert [(b["act"], b["disabled"]) for b in sh["btns"]] == [("now", True), ("reserve", False)]
    assert sh["rows"][0]["d"] == "이 세션은 Claude 로 돌고 있어 다음 회차부터 쓸 수 있다"
    sh, _h = _api_sheet({"model": "sonnet", "effort": "high"})                        # 같은 구동기의 것은 그대로
    assert [(b["act"], b["disabled"]) for b in sh["btns"]] == [("now", False), ("reserve", False)]


@pytest.mark.parametrize("c", ["idle", "off"])
def test_an_idle_or_stopped_session_gets_a_next_round_button_for_another_drivers_model(c):
    """쉬는 중·꺼짐은 「바꾸기」 하나뿐이라 그 단추를 끄면 고를 길이 없다 — 다음 회차 단추를 따로 세운다(맨 아래)."""
    sh, _h = _api_sheet({"model": "p/big", "effort": "high"}, c=c)
    assert [(b["act"], b["disabled"]) for b in sh["btns"]] == [("set", True), ("reserve", False)]
    assert sh["rows"][0]["d"] == "이 세션은 Claude 로 돌고 있어 다음 회차부터 쓸 수 있다" and len(sh["rows"]) == 2
    sh, _h = _api_sheet({"model": "p/big", "effort": "high"}, c=c, driver="")        # 세션이 없으면 다음 회차 값이다
    assert [(b["act"], b["disabled"]) for b in sh["btns"]] == [("set", False)]


def test_a_model_the_default_driver_does_not_take_says_what_the_next_round_runs():
    """기본 구동기가 안 받는 모델이면 다음 회차에도 못 쓴다 — 그렇게 적지 않고 무엇으로 뜨는지 안내 줄에 적는다."""
    sh, h = _api_sheet({"model": "p/big", "effort": "high"}, table=_table(API))
    assert sh["rows"][0]["d"] == "이 세션은 Claude 로 돌고 있어 지금은 못 바꾼다"
    assert sh["note"] == "기본 구동기 Claude 가 이 모델을 안 받아 opus 로 뜬다" and sh["note"] in h


def _told(draft, table, **st):
    """시트의 단추 글, 끝난 뒤 알림 글, 안내 줄, 흐린 줄 — 넷이 같은 말을 하는지 함께 본다."""
    base = {"c": "busy", "term": False, "fresh": False, "n": 2, "cur": CUR, "next": None, "dflt": None,
            "draft": draft, "cut": "", "unread": 0, "moved": False, "driver": "claude"}
    return _with_table(table, f"(function(){{var s = M.sheet({json.dumps({**base, **st})}), out = {{note: s.note, btns: {{}}, told: {{}}, "
                              "rows: s.rows.map(function(r){return r.d;})};"
                              "s.btns.forEach(function(b){out.btns[b.act] = [b.label, b.disabled]; out.told[b.act] = M.noteText(b.act, s.say[b.act]).t;});"
                              "return out;}())")


BOTH_CLAUDE = _table(API)                              # 켠 구동기 둘, 기본 claude
API_DEFAULT = _table(API, pick="api", instead="p/big")


@pytest.mark.parametrize("c", ["busy", "idle", "off", "wait"])
def test_next_round_button_and_toast_name_what_the_server_will_launch(c):
    """기본 구동기가 안 받는 모델을 골랐으면 다음 회차 단추와 알림이 실제로 뜨는 모델을 말한다. 단추는 산다(이슈 #20644)."""
    r = _told({"model": "p/big", "effort": "high"}, BOTH_CLAUDE, c=c)
    assert r["btns"]["reserve"] == ["다음 회차부터 Opus high로", False]
    assert r["told"]["reserve"] == "다음 회차부터 Opus high. 2회차는 그대로다."
    assert r["note"] == "기본 구동기 Claude 가 이 모델을 안 받아 opus 로 뜬다"


def test_a_session_swapped_to_a_model_the_next_round_cannot_take():
    """기본은 API, 받는 세션은 Claude — 지금 세션은 고른 모델로 바뀌고 다음 회차는 다른 것으로 뜬다."""
    r = _told(SON, API_DEFAULT, c="idle")
    assert r["btns"] == {"set": ["Sonnet high로 바꾸기", False]}
    assert r["told"]["set"] == "Sonnet high로 바꿨다. 다음 글부터 이 모델이 답한다. 다음 회차는 p/big high로 뜬다."
    assert r["note"] == "기본 구동기 API 가 이 모델을 안 받아 p/big 로 뜬다"
    assert "다음 회차도 이 모델이다" not in " ".join(r["rows"])
    r = _told(SON, API_DEFAULT)
    assert r["btns"] == {"now": ["끊고 지금 Sonnet high로", False], "reserve": ["다음 회차부터 p/big high로", False]}
    assert r["told"] == {"now": "Sonnet high로 바꿨다. 하던 일을 잇는 중이다.", "reserve": "다음 회차부터 p/big high. 2회차는 그대로다."}


def test_keeping_the_current_model_does_not_claim_the_next_round_keeps_it():
    r = _told({"model": "opus", "effort": "high"}, API_DEFAULT, next=SON)
    assert r["btns"]["reserve"] == ["다음 회차부터 p/big high로", False]
    assert r["told"]["reserve"] == "다음 회차부터 p/big high. 2회차는 그대로다."
    r = _told(SON, API_DEFAULT, c="wait", next=SON)
    assert r["btns"]["reserve"] == ["다음 회차는 이미 p/big high", True]
    r = _told({"model": "opus", "effort": "high"}, BOTH_CLAUDE, c="wait", next={"model": "opus", "effort": "high"})
    assert r["btns"]["reserve"] == ["다음 회차는 이미 Opus high", True]        # 뜨는 값이 같으면 지금까지의 글 그대로다


def test_the_first_line_names_the_next_round_as_it_will_run():
    """첫 줄의 「다음 회차는 …」은 같은 시트의 단추(「다음 회차는 이미 …」)와 같은 모델을 말한다 — 예약한 값이 아니라 뜨는 값이다."""
    big = {"model": "p/big", "effort": "high"}
    sh, _h = _api_sheet(big, table=BOTH_CLAUDE, next=big)
    assert sh["lead"].endswith(" 다음 회차는 Opus high.")
    sh, _h = _api_sheet(big, table=API_DEFAULT, next=big)
    assert sh["lead"].endswith(" 다음 회차는 p/big high.")
    sh, _h = _api_sheet(SON, table=API_DEFAULT, fresh=True, cur=None, driver="", dflt=SON)
    assert sh["lead"] == "아직 띄운 적이 없다. 정하지 않으면 설정 기본값 p/big high로 뜬다."


@pytest.mark.parametrize("fresh", [True, False])
def test_without_a_session_the_set_button_is_the_next_round(fresh):
    """바꿀 세션이 없으면 「바꾸기」도 다음 회차 값이다 — 단추와 알림과 흐린 줄이 뜨는 모델을 말한다."""
    r = _told(SON, API_DEFAULT, c="off", fresh=fresh, nosess=True, cur=None, driver="")
    assert r["btns"] == {"set": ["p/big high로 바꾸기", False]}
    assert r["told"]["set"] == "p/big high로 바꿨다. " + ("1회차가 이 모델로 뜬다." if fresh else "다음 글부터 이 모델이 답한다.")
    assert r["rows"] == [("1회차가" if fresh else "다음 회차가") + " p/big high로 뜬다."]


def test_an_effort_the_model_does_not_take_is_named_as_it_runs():
    r = _told({"model": "p/big", "effort": "max"}, API_DEFAULT, c="idle", driver="api")
    assert r["btns"] == {"set": ["p/big high로 바꾸기", False]}
    assert r["told"]["set"] == "p/big high로 바꿨다. 다음 글부터 이 모델이 답한다."
    assert "다음 회차도 이 모델이다" not in r["rows"][0]


@pytest.mark.parametrize("model", ["opus[1m]", "haiku", "claude-opus-4-1"])
def test_a_plain_console_says_nothing_new_about_a_model_outside_the_list(model):
    """다른 구동기가 없으면 목록 밖 모델도 서버가 그대로 띄운다 — 안내 줄도 단추 글 바뀜도 없다."""
    draft = {"model": model, "effort": "max"}
    name = model.capitalize() if model == "haiku" else model
    r = _told(draft, _table(off=[]), driver="")
    assert r["note"] == ""
    assert r["btns"] == {"now": [f"끊고 지금 {name} max로", False], "reserve": [f"다음 회차부터 {name} max로", False]}
    assert r["told"]["reserve"] == f"다음 회차부터 {name} max. 2회차는 그대로다."
    assert _told(draft, _table(off=[]), c="idle", driver="")["rows"][0].endswith(" 다음 회차도 이 모델이다.")


def test_model_names_are_capitalised_like_the_server_does():
    """표에 없는 이름은 서버 `driver.label` 처럼 — 짧은 이름만 키운다. 이 글이 이슈 로그의 앞 모델(`was`)로 남는다."""
    names = [*claude_run.SHORT_MODELS, "opus[1m]", "claude-opus-4-1", "p/big", "gpt"]
    assert _js(json.dumps(names) + ".map(function(n){ return M.label(n, ''); })") == [driver.label(n) for n in names]


def test_efforts_the_picked_model_does_not_take_are_off_and_a_picked_one_stays():
    """안 받는 단계는 끈다. 이미 고른 값이면 끄지 않고 안내 줄을 세운다."""
    sh, h = _api_sheet({"model": "p/big", "effort": "high"}, driver="")
    assert re.findall(r'data-tm="e" data-v="([^"]+)"[^>]* disabled', h) == ["medium", "xhigh", "max"]
    assert sh["note"] == "" and "tm-fitn" not in h
    sh, h = _api_sheet({"model": "p/big", "effort": "max"}, driver="")
    assert re.findall(r'data-tm="e" data-v="([^"]+)"[^>]* disabled', h) == ["medium", "xhigh"]
    assert sh["note"] == "이 모델은 max 를 안 받아 high 로 돈다"
    assert f'<p class="tm-fitn" role="status">{sh["note"]}</p>' in h


def test_a_model_without_effort_does_not_lock_the_sheet():
    """effort 를 안 받는 모델을 effort 없이 골랐으면 칸을 다 끄지 않는다 — 두 값이 다 있어야 단추가 살아 막힌다."""
    none = ("p/mini", "p/mini", "api", [])
    _sh, h = _api_sheet({"model": "p/mini", "effort": ""}, table=_table(none, pick="api", instead="p/mini"), driver="")
    assert not re.findall(r'data-tm="e"[^>]* disabled', h)
    _sh, h = _api_sheet({"model": "p/mini", "effort": "high"}, table=_table(none, pick="api", instead="p/mini"), driver="")
    assert re.findall(r'data-tm="e" data-v="([^"]+)"[^>]* disabled', h) == ["low", "medium", "xhigh", "max"]
