"""web/secwin.js(이슈 #20243 판 2 작업 7·8) — 조수 창. 데스크톱 오른쪽 패널의 폭·좁을 때 차례·폭 키(작업 7)와 창 머리의 저장소 칩·고르개·빈 꼴
(작업 8). DOM 없는 판정은 `wdSecWin.pure` 로 모았고 node 위의 작은 가짜 창에서 잰다(`tests/test_secretary_js.py` 의 실행 꼴)."""
import json
import re
import shutil
import subprocess

import pytest

import ui


def _node(js):
    """node 로 JS 한 토막을 돌려 마지막 `console.log` 의 JSON 을 돌려준다(표준 입력)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — secwin.js 검사를 건너뛴다")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


# 가짜 창 — 순수 판정만 쓰므로 창을 짓지 않는 문서(칸 문서 `body.slot`)로 싣는다. `wdSecWin` 은 그래도 선다(pure 를 내놓는다)
_DOM = r"""
var store = {}, L = {};
function El(cls){ return {className: cls, classList: {contains: function(c){ return (' ' + cls + ' ').indexOf(' ' + c + ' ') >= 0; },
  add: function(){}, remove: function(){}}, getAttribute: function(){ return null; }, hasAttribute: function(){ return false; }}; }
var document = {body: El('slot'), documentElement: El(''), readyState: 'complete', addEventListener: function(k, f){ (L[k] = L[k] || []).push(f); },
  querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }, getElementById: function(){ return null; }};
var location = {href: 'https://wd.test/issues', origin: 'https://wd.test', pathname: '/issues', search: '', hash: ''};
var sessionStorage = {getItem: function(k){ return k in store ? store[k] : null; }, setItem: function(k, v){ store[k] = String(v); },
  removeItem: function(k){ delete store[k]; }};
var localStorage = sessionStorage;
var window = {addEventListener: function(){}, removeEventListener: function(){}, matchMedia: function(){ return {matches: false}; }};
/* 조수 판(secretary_board.board) — 조수 둘(관제소·EdgeSquare), 조수 없는 저장소 하나(claude) */
function board(o){
  var wd = {id: 7, repo: 'watchdog', label: '관제소', word: '쉬는 중', since: null, tail: '', url: '/secretary/7', see: 0, see_at: null,
            chat_at: 5, temps_n: 1, last: '', kids: [{id: 9, ask: '로그 훑기', url: '/secretary/9'}]};
  var ed = {id: 8, repo: 'edge', label: 'EdgeSquare', word: '작업 중', since: 1, tail: '', url: '/secretary/8', see: 2, see_at: 9,
            chat_at: 3, temps_n: 0, last: '답 한 줄', kids: []};
  return Object.assign({at: 100, name: '조수', sec: wd,
    temps: [{id: 9, ask: '로그 훑기', word: '작업 중', since: 1, given: '14:47', url: '/secretary/9'}],
    see: 2, full: false, busy: false, secs: [ed, wd],
    repos: [{key: 'claude', name: 'claude-home', sec: null}, {key: 'edge', name: 'EdgeSquare', sec: 8},
            {key: 'watchdog', name: '관제소', sec: 7}]}, o || {});
}
"""


def _pure(expr):
    return _node(_DOM + ui.SECWIN_JS + "\nvar P = window.wdSecWin.pure;\nconsole.log(JSON.stringify(" + expr + "));")


def test_restore_skips_the_secretary_chat_page_itself():
    """판 2 전체 리뷰 Important — 탭에 남은 열림(판단 22)은 데스크톱 보통 쪽·셸에서 되살린다. 조수 대화 쪽 자체(주소·태그)에서는 안
    살린다 — 같은 대화가 두 벌 서고 단추가 닫기·돌아가기 사이에서 갈린다. 셸은 주소가 앞 칸 주소라 늘 살린다. 폰은 늘 안 살린다(판단 49)."""
    r = _pure("""[P.restoreHere('1', false, false, false), P.restoreHere('1', false, false, true), P.restoreHere('1', false, true, true),
      P.restoreHere('1', true, false, false), P.restoreHere(null, false, false, false), P.restoreHere('1', true, true, false)]""")
    assert r == [True, False, True, False, False, False]


# ── 작업 7: 폭 ─────────────────────────────────────────────────────────────────

def test_clamp_width():
    assert _pure("[P.clampW(300), P.clampW(700), P.clampW(401.6), P.clampW(400), P.clampW(NaN), P.clampW('abc')]") == \
        [320, 640, 402, 400, 400, 400]


def test_fit_order_rail_values():
    """판단 15 — ① 창이 320 까지 준다 ② 그래도 모자라면 레일이 56 으로 접힌다(이미 56 이하면 건너뛴다) ③ 그래도 모자라면 본문이 좁은 꼴.
    앞 네 줄은 시제품 레일(252), 다섯째는 제품 셸의 768~1179 레일(56), 그 뒤는 레일 없는 보통 쪽과 넓힌 창."""
    r = _pure("[P.fit(1440, 252, 400), P.fit(1280, 252, 400), P.fit(960, 252, 400), P.fit(768, 252, 400), P.fit(960, 56, 400),"
              " P.fit(960, 0, 400), P.fit(700, 0, 400), P.fit(1440, 252, 640), P.fit(1280, 240, 640)]")
    assert r == [{"w": 400, "fold": False, "narrow": False}, {"w": 400, "fold": False, "narrow": False},
                 {"w": 320, "fold": True, "narrow": False}, {"w": 320, "fold": True, "narrow": True},
                 {"w": 344, "fold": False, "narrow": False}, {"w": 400, "fold": False, "narrow": False},
                 {"w": 320, "fold": False, "narrow": True}, {"w": 628, "fold": False, "narrow": False},
                 {"w": 480, "fold": False, "narrow": False}]


def test_key_step():
    """손잡이는 창 왼쪽 경계 — 왼쪽 화살표가 넓힌다(시제품 실측 「오른쪽 화살표 두 번 500 → 468」). Home 320, End 640, 그 밖은 null."""
    r = _pure("[P.keyStep(500, 'ArrowRight'), P.keyStep(P.keyStep(500, 'ArrowRight'), 'ArrowRight'), P.keyStep(500, 'ArrowLeft'),"
              " P.keyStep(636, 'ArrowLeft'), P.keyStep(330, 'ArrowRight'), P.keyStep(500, 'Home'), P.keyStep(500, 'End'),"
              " P.keyStep(500, 'a')]")
    assert r == [484, 468, 516, 640, 320, 320, 640, None]


def test_bundle_carries_secwin_after_secretary():
    parts = ui.SHELL_JS_PARTS
    # 새 이슈 창 속 자산 주소(이슈 #20485 판 2)가 둘 사이에 선다 — 창 틀이 읽기 전에 적혀 있어야 한다
    assert parts[parts.index(ui.SECRETARY_JS) + 1] == ui.NEWISSUE_URL_PART
    assert parts[parts.index(ui.SECRETARY_JS) + 2] == ui.SECWIN_JS
    assert ui.SECWIN_CSS in ui.SHELL_CSS and ui.SHELL_CSS.index(ui.SECRETARY_CSS) < ui.SHELL_CSS.index(ui.SECWIN_CSS)
    assert ui.SECWIN_JS_URL.startswith("/assets/secwin.")
    assert "조수" not in re.sub(r"/\*.*?\*/", "", ui.SECWIN_JS, flags=re.S)    # 이름은 서버 답(`name`)에서 읽는다


# ── 작업 8: 창 머리 ──────────────────────────────────────────────────────────────

def test_late_chat_leaves_the_focus_a_person_moved():
    """이슈 #20495 — 조수 대화가 실리는 동안 사람이 초점을 옮겼으면 실린 뒤 글 칸으로 가져오지 않는다. 초점을 바란 때(`a`)와 실린 때(`b`)의 자리
    {el: 초점 든 원소(바탕이면 null), fr: 그 원소가 든 iframe(위층이면 null)} 를 견준다. 바란 자리가 사라져 바탕으로 떨어진 것은 옮긴 것이 아니다."""
    r = _pure("""(function(){
      var btn = {n: 'btn'}, row = {n: 'row'}, ta = {n: 'ta'}, link = {n: 'link'}, sec = {n: 'sec'}, s1 = {n: 's1'}, s2 = {n: 's2'};
      function at(el, fr){ return {el: el || null, fr: fr || null}; }
      function m(a, b, live){ return P.moved(a, b, sec, ta, live !== false); }
      return {
        same: m(at(btn), at(btn)), row: m(at(btn), at(row)), key: m(at(null), at(null)), fromBody: m(at(null), at(row)),
        blank: m(at(btn), at(null)), gone: m(at(btn), at(null), false),
        slotSame: m(at(btn, s1), at(btn, s1)), slotRow: m(at(btn, s1), at(row, s1)), slotReload: m(at(null, s1), at(null, s1)),
        otherSlot: m(at(btn, s1), at(null, s2)), otherSlotGone: m(at(btn, s1), at(null, s2), false), topToSlot: m(at(btn), at(null, s1)),
        inSec: m(at(btn), at(null, sec)), inSecBox: m(at(btn), at(ta, sec)), inSecLink: m(at(btn), at(link, sec)), askAgain: m(at(link, sec), at(link, sec))
      };
    })()""")
    assert r == {"same": False, "row": True, "key": False, "fromBody": True,
                 "blank": True, "gone": False,
                 "slotSame": False, "slotRow": True, "slotReload": False,
                 "otherSlot": True, "otherSlotGone": True, "topToSlot": True,
                 "inSec": False, "inSecBox": False, "inSecLink": True, "askAgain": False}


def _head(expr):
    return _pure("(function(h){ return h && Object.assign({}, h, {sec: h.sec ? h.sec.id : null}); })(" + expr + ")")


def test_head_follows_the_board_then_the_picked_repo():
    """판단 9·10 — 고른 저장소가 없으면 판이 고른 조수(`sec`), 고르면 그 저장소 줄. 조수 없는 저장소는 빈 꼴과 저장소 이름(판단 12).
    판에 없는 옛 기억은 버리고 판을 따른다."""
    assert _head("P.head(board(), null)") == {"sec": 7, "label": "관제소", "word": "쉬는 중", "empty": False, "temps_n": 1,
                                             "repo": "watchdog"}
    assert _head("P.head(board(), 'edge')") == {"sec": 8, "label": "EdgeSquare", "word": "작업 중", "empty": False, "temps_n": 0,
                                               "repo": "edge"}
    assert _head("P.head(board(), 'claude')") == {"sec": None, "label": "claude-home", "word": "", "empty": True, "temps_n": 0,
                                                 "repo": "claude"}
    assert _head("P.head(board(), 'gone')")["sec"] == 7
    assert _head("P.head(null, 'edge')") == {"sec": None, "label": "", "word": "", "empty": False, "temps_n": 0, "repo": None}
    assert _head("P.head(board({sec: null, secs: [], temps: []}), null)") == \
        {"sec": None, "label": "", "word": "", "empty": True, "temps_n": 0, "repo": None}


def test_pick_rows_one_per_repo_and_the_picked_one_is_checked():
    """판단 10·41 — 저장소 줄마다 하나, 고른 줄만 `aria-checked="true"` 와 채운 `check`. 조수 없는 저장소 줄은 「없음」을, 볼 것은 수로 말한다."""
    r = _pure("""(function(){ var a = P.pickHtml(board(), null), b = P.pickHtml(board(), 'edge');
      function rows(h){ return (h.match(/role="menuitemradio"/g) || []).length; }
      function on(h){ return (h.match(/data-key="([^"]*)"[^>]*aria-checked="true"/) || [])[1]; }
      return {n: rows(a), on: on(a), onB: on(b), fills: (a.match(/msr--fill/g) || []).length,
              none: /claude-home[\\s\\S]*없음/.test(a), see: /class="secsee"[^>]*>2</.test(a)}; })()""")
    assert r == {"n": 3, "on": "watchdog", "onB": "edge", "fills": 1, "none": True, "see": True}


def test_keyless_old_secretary_is_the_last_row_named_undecided():
    """갈림길 F1 — `repo:` 없는 옛 조수(열쇠 "")는 판의 `repos` 에 없고 `secs` 에만 있다. 고르개 끝 줄 「안 정함」으로만 서고, 고르면 그
    조수다(이 콘솔에는 지금 없다 — 판 꼴로 잰다)."""
    r = _pure("""(function(){
      var old = {id: 11, repo: '', label: '안 정함', word: '쉬는 중', since: null, tail: '', url: '/secretary/11', see: 0, see_at: null,
                 chat_at: null, temps_n: 0, last: '', kids: []};
      var b = board(); b.secs.push(old);
      var h = P.pickHtml(b, ''), keys = (h.match(/data-key="[^"]*"/g) || []).map(function(x){ return x.slice(10, -1); });
      return {keys: keys, last: (h.split('data-key=""')[1] || '').indexOf('안 정함') >= 0, head: P.head(b, '').sec.id,
              checked: (h.match(/data-key="([^"]*)"[^>]*aria-checked="true"/) || [])[1]}; })()""")
    assert r == {"keys": ["claude", "edge", "watchdog", ""], "last": True, "head": 11, "checked": ""}


def test_window_keeps_its_secretary_while_the_board_moves():
    """7·8 리뷰 I1 — 창의 조수는 열 때 묶는다(`pinOf`): 열 때 받은 열쇠(볼 것으로 연 조수), 그 탭에서 고른 열쇠, 판이 고른 조수 차례.
    묶은 열쇠로 그리는 머리는 판이 고른 조수(`sec`)가 바뀌어도 그대로다. 판이 아직 없으면 정하지 않는다(undefined)."""
    r = _pure("""(function(){
      var b1 = board(), b2 = board({sec: board().secs[0]});            // 다음 판 — 판이 EdgeSquare 를 고른다
      var pin = P.pinOf(b1, null, null);
      return {pins: [pin, P.pinOf(b1, 'claude', null), P.pinOf(b1, 'claude', 'edge'), P.pinOf(null, null, null) === undefined,
                     P.pinOf(board({sec: null}), null, null) === undefined],
              heads: [P.head(b1, pin).sec.id, P.head(b2, pin).sec.id, P.head(b2, null).sec.id]}; })()""")
    assert r == {"pins": ["watchdog", "claude", "edge", True, True], "heads": [7, 7, 8]}


def test_window_has_no_own_undecided_word_and_rows_say_what_a_press_does():
    """7·8 리뷰 M5·M6 — 열쇠 없는 옛 조수의 이름은 서버가 싣는 `label`(정본 `repos.UNDECIDED_NAME`)이고 창에 따로 적지 않는다. 조수 없는
    저장소 줄은 「조수 없음」만 — 누르면 시작하지 않고 빈 꼴(시작 단추)로 간다."""
    import repos
    assert f"'{repos.UNDECIDED_NAME}'" not in ui.SECWIN_JS and "누르면 시작" not in ui.SECWIN_JS     # 글 값으로는 없다(주석은 이름을 든다)
    r = _pure("""(function(){ var old = {id: 11, repo: '', label: 'XX', word: '', kids: []}, b = board(); b.secs.push(old);
      return [P.head(b, '').label, /claude-home[\\s\\S]*?조수 없음</.test(P.pickHtml(b, null))]; })()""")
    assert r == ["XX", True]


# ── 조수 고르기 키(이슈 #20799) ─────────────────────────────────────────────────

def test_pick_key_is_alt_and_the_digit_row_zero():
    """글자판 숫자 줄의 0 과 왼쪽 Alt 만 — 숫자판 0(Windows 의 Alt 코드), 오른쪽 Alt(한/영), 다른 수정자는 아니다. 조합 중에도 받는다."""
    r = _pure("""(function(){
      function k(o){ return P.isPick(Object.assign({altKey: true, code: 'Digit0', getModifierState: function(){ return false; }}, o)); }
      return [k({}), k({key: 'º'}), k({isComposing: true}), k({altKey: false}), k({code: 'Numpad0'}), k({ctrlKey: true}), k({shiftKey: true}),
              k({metaKey: true}), k({code: 'Digit1'}), k({getModifierState: function(m){ return m === 'AltGraph'; }})]; })()""")
    assert r == [True, True, True, False, False, False, False, False, False, False]


def test_menu_number_and_dropped_keys():
    """번호는 Alt 를 안 뗀 것도 받는다. 버리는 글쇠는 글자를 내는 것뿐 — Tab·Esc·화살표·조합 키는 지나간다."""
    r = _pure("""[P.rowNum({code: 'Digit1'}), P.rowNum({code: 'Digit9', altKey: true}), P.rowNum({code: 'Digit0'}), P.rowNum({code: 'Digit2', ctrlKey: true}),
      P.rowNum({code: 'KeyA'}), P.writesKey({key: 'g'}), P.writesKey({key: 'Process', keyCode: 229}), P.writesKey({key: ' '}),
      P.writesKey({key: 'Tab'}), P.writesKey({key: 'Escape'}), P.writesKey({key: 'k', ctrlKey: true})]""")
    assert r == [1, 9, 0, 0, 0, True, True, True, False, False, False]


def test_menu_rows_carry_numbers_only_when_asked():
    """줄 끝 번호는 앞 아홉 줄, 켰을 때만(폰 고르개·단축키 끔에는 없다)."""
    r = _pure("""(function(){
      var many = board({repos: Array.from({length: 11}, function(_, i){ return {key: 'r' + i, name: 'R' + i, sec: null}; }), secs: []});
      function n(h){ return [(h.match(/<kbd/g) || []).length, (h.match(/aria-keyshortcuts="/g) || []).length]; }
      return [n(P.pickHtml(board(), null, '조수', true)), n(P.pickHtml(board(), null, '조수')), n(P.pickHtml(many, null, '조수', true))]; })()""")
    assert r == [[3, 3], [0, 0], [9, 9]]


# ── 작업 10: 폰 아래 시트(판단 24~30·47~49) ─────────────────────────────────────

def test_snap_prototype_scenes_and_the_close_threshold():
    """놓을 때의 높이(시제품 9절, 812 높이) — 낮은 높이(58%)에서 손잡이를 300px 천천히 위로 → 높은 높이(92%), 높은 높이에서 아래로 빠른
    튕김 → 낮은 높이(한 칸), 낮은 높이에서 260px 천천히 아래로 → 닫힘. 튕김 문턱 0.28px/ms. 닫힘 문턱은 낮은 높이의 25%(보이는 높이가
    낮은 높이의 75% 밑)."""
    vh = 812
    low, cut = 0.58 * vh, 0.58 * vh * 0.75
    r = _pure(f"""[P.snap({low + 300}, {vh}, -0.05), P.snap({0.92 * vh - 40}, {vh}, 1.2), P.snap({low - 260}, {vh}, 0.05),
      P.snap({cut - 1}, {vh}, 0), P.snap({cut + 1}, {vh}, 0),
      P.snap({low}, {vh}, 0.5), P.snap({low}, {vh}, -0.5), P.snap({0.92 * vh}, {vh}, 0.27), P.snap({low + 140}, {vh}, 0.29)]""")
    assert r == ["high", "low", "close", "close", "low", "close", "high", "high", "low"]


def test_history_plan():
    """뒤로 가기(판단 48·49·47 — 이 결정 문서가 정본). 열기는 `{sheet:1}` 한 칸, 높이를 바꿔도 칸을 더 안 쌓는다, ×·끌어 닫기는 그 칸을
    스스로 걷고(`back`) 그 한 번의 popstate 를 무시한다, 뒤로 가기(popstate)는 시트만 닫는다(쪽은 그대로), 고르개는 제 칸 `{pick:1}`,
    고르개에서 뒤로는 고르개만, 제 칸에 내려앉은 뒤로 가기(남의 칸이 걷혔다)는 그대로, 닫힌 채 제 칸이면 고아 칸이라 걷는다, 쪽을 다시 읽었는데 시트 칸에 서 있으면 그 칸을 비우고(`replace`) 안 연다, 크게 보기는 시트 칸을 그 대화 주소로
    바꿔 끼운다(`replace`) — 뒤로 가면 보던 화면이고 시트는 닫힌 채다."""
    S, P = '{"sheet":1}', '{"pick":1}'
    r = _pure(f"""[P.historyPlan('open', {{state: null, open: false}}),
      P.historyPlan('height', {{state: {S}, open: true}}),
      P.historyPlan('close', {{state: {S}, open: true}}),
      P.historyPlan('close', {{state: null, open: true}}),
      P.historyPlan('pop', {{state: null, open: true}}),
      P.historyPlan('pop', {{state: null, open: true, ignore: 1}}),
      P.historyPlan('pickOpen', {{state: null, open: false}}),
      P.historyPlan('pop', {{state: null, open: false, pick: true}}),
      P.historyPlan('pop', {{state: {S}, open: true, pick: true}}),
      P.historyPlan('pickClose', {{state: {P}, open: false, pick: true}}),
      P.historyPlan('load', {{state: {S}}}),
      P.historyPlan('load', {{state: {P}}}),
      P.historyPlan('load', {{state: null}}),
      P.historyPlan('big', {{state: {S}, open: true}}),
      P.historyPlan('big', {{state: null, open: true}}),
      P.historyPlan('pop', {{state: {S}, open: true}}),
      P.historyPlan('pop', {{state: {P}, open: false, pick: true}}),
      P.historyPlan('pop', {{state: {S}, open: false}}),
      P.historyPlan('pop', {{state: null, open: false}}),
      P.historyPlan('close', {{state: {{sw: 1}}, open: true}})]""")
    assert r == [
        {"push": {"sheet": 1}},                  # 열기 — 칸 하나
        {},                                      # 높이 바꿈 — 쌓지 않는다
        {"back": True, "ignorePop": True},       # × · 끌어 닫기 — 제 칸을 걷는다
        {},                                      # 제 칸이 없다(이미 걷혔다) — 뒤로 가지 않는다
        {"close": True},                         # 뒤로 가기 — 시트만 닫는다
        {"ignored": True},                       # 스스로 걷은 뒤로 가기 — 한 번 무시
        {"push": {"pick": 1}},                   # 고르개 — 제 칸
        {"closePick": True},                     # 고르개에서 뒤로 — 고르개만
        {"closePick": True},                     # 시트가 열린 채여도 고르개만(시트 칸은 남는다)
        {"back": True, "ignorePop": True},       # 고르개에서 골랐다·막을 눌렀다 — 제 칸을 걷는다
        {"replace": True},                       # 다시 읽은 쪽이 시트 칸 — 비우고 안 연다
        {"replace": True},
        {},
        {"replace": True},                       # 크게 보기 — 시트 칸을 그 대화로 바꿔 끼운다
        {},                                      # 시트 칸이 없으면 그냥 간다
        {},                                      # 제 칸에 내려앉았다 — 위에 쌓인 남의 칸(검색 창·메뉴 시트)이 걷혔다, 시트는 남는다(9-10 리뷰 I1)
        {},                                      # 고르개도 같다
        {"back": True, "ignorePop": True},       # 닫힌 채 제 칸 — 남이 위에 있을 때 × 로 닫아 남은 고아 칸, 한 칸 더 물러선다
        {},                                      # 닫힌 채 남의 칸 — 할 일 없다
        {},                                      # 남의 칸이 위에 있는 동안 × — 제 칸을 지금 못 걷는다(고아 칸은 뒤로 가기가 걷는다)
    ]


def test_a_buried_or_left_over_slot_does_not_move_the_screen():
    """폰 껍데기에서 창의 칸이 탭의 칸 밑에 묻힌 때와 남은 칸(고아)의 판정(이슈 #20835). 묻힌 칸은 × 가 걷지 않고(걷으면 탭이 되돌아간다), 위로
    다시 쌓은 칸이 걷히면 아래 옛 칸에 내려앉아도 창을 닫으며, 껍데기 스스로 되감은 것이면 옛 칸을 제 칸으로 삼고 열어 둔다."""
    S, P = '{"sheet":1,"n":1}', '{"pick":1,"n":2}'
    r = _pure(f"""[P.historyPlan('close', {{state: {S}, open: true, top: false}}),
      P.historyPlan('pickClose', {{state: {P}, open: true, pick: true, pickTop: false}}),
      P.historyPlan('pop', {{state: {S}, open: true, gone: true}}),
      P.historyPlan('pop', {{state: {S}, open: true, gone: true, mine: true}}),
      P.historyPlan('pop', {{state: null, open: true, gone: true, mine: true}}),
      P.historyPlan('pop', {{state: {P}, open: true, pick: true, pickGone: true}}),
      P.historyPlan('pop', {{state: {S}, open: true, pick: true, pickGone: true}}),
      P.historyPlan('pop', {{state: null, open: false, lost: 1}}),
      P.historyPlan('pop', {{state: null, open: false, lost: 1, mine: true}}),
      P.historyPlan('pop', {{state: {S}, open: true, gone: true, lost: 1}}),
      P.historyPlan('pop', {{state: {S}, open: false, buried: true}}),
      P.historyPlan('pop', {{state: null, open: true, lost: 1, ignore: 1}})]""")
    assert r == [
        {},                                      # 묻힌 칸 위의 × — 뒤로 가면 탭이 되돌아간다
        {},                                      # 고르개도 같다
        {"close": True},                         # 위에 다시 쌓은 칸이 걷혔다 — 아래 옛 칸에 섰어도 닫는다
        {"adopt": True},                         # 껍데기가 스스로 되감았다 — 창은 열린 채
        {"close": True},                         # 되감은 자리에 시트 칸이 없다
        {"closePick": True},
        {"closePick": True},                     # 고르개가 먼저다 — 창은 다음 뒤로
        {"more": True},                          # 고아 칸이 뒤로 한 번을 먹었다 — 한 번 더 물러선다
        {},                                      # 가린 칸의 고아 칸은 껍데기가 이미 뒤로 한 번으로 셌다
        {"close": True},                         # 닫을 창이 있으면 그것이 먼저다
        {},                                      # 고아 칸 위에 탭의 칸이 있다 — 걷으면 탭이 되돌아간다
        {"ignored": True},
    ]


def test_phone_button_carries_the_slot_mark_and_phone_top_is_unchanged():
    """폰 조수 단추는 자리 표지(`data-slot` — 길게 누르면 대화와 바뀐다, web/phoneslot.js)를 단다. 시트 머리의 누르는 것은 시트 안이라 `PHONE_TOP` 표와 상관없다."""
    html = ui.sec_html()
    assert html.startswith('<a class="secbtn" ') and ' data-slot="secretary"' in html and " data-sec " in html
    assert "secwin" not in repr(ui.PHONE_TOP)


# ── 새 이슈 창(이슈 #20485 판 2 3-1) — 한 열의 두 종류 ─────────────────────────

def test_kind_plan_shares_one_column():
    """설계서 8절 표 다섯 줄 그대로 — 닫힘에서 새 이슈, 조수 앞에서 새 이슈(조수는 숨는다), 새 이슈 닫기면 조수 복귀, 새 이슈 앞에서 조수,
    새 이슈만 열린 채 닫기."""
    r = _pure("""[P.kindPlan('openNew', {on: false}), P.kindPlan('openNew', {on: true, kind: 'sec'}),
      P.kindPlan('closeNew', {on: true, kind: 'new', under: true}), P.kindPlan('openSec', {on: true, kind: 'new', under: true}),
      P.kindPlan('closeNew', {on: true, kind: 'new', under: false}), P.kindPlan('toggleSec', {on: true, kind: 'new'}),
      P.kindPlan('toggleSec', {on: true, kind: 'sec'}), P.kindPlan('closeSec', {on: true, kind: 'new', under: true}),
      P.kindPlan('openNew', {on: true, kind: 'new', under: true})]""")
    assert r == [{"on": True, "kind": "new", "under": False, "column": "open"},
                 {"on": True, "kind": "new", "under": True, "column": "keep"},
                 {"on": True, "kind": "sec", "under": False, "column": "keep"},
                 {"on": True, "kind": "sec", "under": False, "column": "keep"},
                 {"on": False, "kind": "sec", "under": False, "column": "close"},
                 {"on": True, "kind": "sec", "under": False, "column": "keep"},
                 {"on": False, "kind": "sec", "under": False, "column": "close"},
                 {"on": True, "kind": "new", "under": True, "column": "keep"},
                 {"on": True, "kind": "new", "under": True, "column": "keep"}]


def test_new_host_documents():
    """창 주인(설계서 5절) — 셸·보통 쪽·위층 따로 창(크롬 끔)은 짓고, 칸 문서와 iframe 안 크롬 끈 문서는 건넨다."""
    r = _pure("""[['desk'], [], ['slot'], ['nochrome'], ['nochrome']].map(function(cls, i){
      return P.newHost(function(c){ return cls.indexOf(c) >= 0; }, i !== 4); })""")
    assert r == [True, True, False, True, False]


def test_screen_path_drops_slot_marks():
    r = _pure("""[P.appPath('/wd/merge', '?wdslot=1&x=2&chrome=0', '/wd'), P.appPath('/issues/3', '', ''),
      P.appPath('/wd', '?wdstage=1', '/wd'), P.appPath('/merge', '?secwin=1&wdiw=1', '')]""")
    assert r == ["/merge?x=2", "/issues/3", "/", "/merge"]


def test_shell_document_names_the_new_issue_asset_before_secwin():
    import desk
    html = desk.render_shell("/issues", stamp=("b", 0))
    assert ui.NEWISSUE_URL_PART.strip() in html
    assert html.index(ui.NEWISSUE_URL_PART.strip()) < html.index(ui.SECWIN_JS_URL)
    assert ui.NEWISSUE_JS_URL.startswith("/assets/newissue.")


def test_secwin_api_has_new_issue_hands():
    r = _pure("Object.keys(window.wdSecWin).filter(function(k){ return /[Nn]ew|isSecOpen/.test(k); }).sort()")
    assert r == ["closeNew", "hostsNew", "isNewOpen", "isSecOpen", "newFiles", "newIssue", "toggleNew"]
