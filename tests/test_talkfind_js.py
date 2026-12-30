"""web/talkfind.js — 대화 면 「이 대화에서 찾기」(이슈 #20301). 앞부분은 순수 판단(`window.WDTalkFind` 의 범위 칩·누가·발췌·회차 묶음·요약·
노란 줄·판 꼴·오가기 위치 글), 뒷부분은 화면에 붙이기(찾기 판 폰 시트·붙는 칸·뜬 판, 쉼·거두기, 고르기와 찾은 곳 오가기, 안 불러온 회차,
도구 칸 펴고 접기, 내 글 오가기·내 글 목록과 한 번에 하나, 길게 누르기·Space 펼침, Ctrl+F 알림). 정본은
`specs/2026-12-11-20253-pan3-mockups/decisions.md` 판단 14~32·37~45 와 설계 4.2(범위 칩 둘 — 결정 20253.11).

작은 DOM 은 `tests/test_talkmine_js.py` 의 `_DOM` 을 그대로 쓴다(사건 거품·innerHTML 풀기·하나짜리 고르개). 서버 응답은 계약 꼴의 대역
JSON 이다(`talkfind.py` 는 다른 시험이 잰다). node 가 없으면 건너뛴다."""
import json

import ui
from test_sessionchat_js import _node
from test_talkmine_js import _DOM

_HEAD = "var window = {};\n" + ui.TALKMINE_JS + "\n" + ui.TALKFIND_JS + "\nvar F = window.WDTalkFind;\n"


def _js(expr):
    return _node(_HEAD + f"console.log(JSON.stringify({expr}));")


def _hit(k, **kw):
    base = {"round": 1, "sid8": "aaaaaaaa", "k": k, "at": "2026-12-08T10:15:00", "who": "session", "tool_name": "",
            "excerpt": "배포 로그 " + k, "body": "배포 로그 전문 " + k}
    return {**base, **kw}


# ── 순수 판단 ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_chip_toggle_never_turns_both_off():
    """처음은 글만. 둘 다 끌 수 없다 — 마지막 하나를 끄면 다른 하나가 켜진다(결정 20253.11)."""
    r = _js("""[F.toggle({text: true, tool: false}, 'tool'), F.toggle({text: true, tool: true}, 'text'),
              F.toggle({text: true, tool: false}, 'text'), F.toggle({text: false, tool: true}, 'tool'),
              F.scopeFrom(''), F.scopeFrom('all'), F.scopeFrom('tool'), F.scopeFrom('zz'),
              F.scopeOf({text: true, tool: false}), F.scopeOf({text: false, tool: true}), F.scopeOf({text: true, tool: true})]""")
    assert r[:4] == [{"text": True, "tool": True}, {"text": False, "tool": True},
                     {"text": False, "tool": True}, {"text": True, "tool": False}]
    assert r[4] == {"text": True, "tool": False} and r[5] == {"text": True, "tool": True}
    assert r[6] == {"text": False, "tool": True} and r[7] == {"text": True, "tool": False}
    assert r[8:] == ["text", "tool", "all"]


def test_who_labels():
    r = _js("""[F.who({who: 'me'}), F.who({who: 'session'}), F.who({who: 'log'}), F.who({who: 'tool', tool_name: 'Bash'}),
              F.who({who: 'tool'}), F.who({who: 'tool', tool_name: 'Bash', tool_part: 'input'}),
              F.who({who: 'tool', tool_name: 'Read', tool_part: 'both'}), F.who({who: 'tool', tool_name: 'Bash', tool_part: 'result'}),
              F.who({who: 'me', label: '결정 2294.3 답'}), F.who({who: 'me', label: ''})]""")
    assert r == ["나", "세션", "기록", "도구 Bash 결과", "도구 결과", "도구 Bash 호출", "도구 Read 호출·결과", "도구 Bash 결과",
                 "결정 2294.3 답", "나"]


def test_snip_keeps_the_tag_and_starts_16_before_a_far_match():
    """판단 40 — 첫 맞은 자리가 41자 뒤면 그 앞 16자부터 「…」, 줄 머리 꼬리표(16자 안)는 늘 남긴다. 가까우면 처음부터, 낱말마다 칠."""
    far = "[현장 메모] " + "가" * 60 + "0123456789ABCDEF10초 대기"
    r = _js(f"""[F.snip({json.dumps(far)}, '10초'), F.snip('짧은 10초 글과 10초', '10초 글'), F.snip('<b>10초</b>', '10초'),
              F.snip('아무 말', '없는'), F.snip('{"x" * 50}10초', '10초')]""")
    assert r[0] == "[현장 메모] …0123456789ABCDEF<mark>10초</mark> 대기"
    assert r[1] == "짧은 <mark>10초</mark> <mark>글</mark>과 <mark>10초</mark>"
    assert r[2] == "&lt;b&gt;<mark>10초</mark>&lt;/b&gt;"
    assert r[3] == "아무 말"
    assert r[4] == "…" + "x" * 16 + "<mark>10초</mark>"


def test_paint_merges_overlapping_words_case_insensitively():
    assert _js("F.paint('Deploy deploy', 'dep ploy')") == "<mark>Deploy</mark> <mark>deploy</mark>"


def test_groups_number_newest_first_and_head_rounds():
    hs = [_hit("a", round=3, round_at="2026-12-09T08:00:00"), _hit("b", round=3), _hit("c", round=1, sid8="11111111"),
          _hit("d", round=None, sid8=""), _hit("e", round=1, sid8="11111111")]
    r = _js(f"""F.groups({json.dumps(hs)}, function(s){{ return s !== '11111111'; }}).map(function(g){{
              return [g.n, g.head, g.drawn, g.items.map(function(x){{ return [x.k, x.no]; }})]; }})""")
    assert r == [[3, "3회차 · 12-09 08:00 시작", True, [["a", 1], ["b", 2]]],
                 [1, "1회차", False, [["c", 3], ["e", 5]]],
                 [None, "회차 밖", True, [["d", 4]]]]


def test_summary_counts_and_rounds_high_first():
    assert _js(f"F.summary({json.dumps([_hit('a', round=2), _hit('b', round=1), _hit('c', round=2)])})") == "3곳 · 2·1회차"
    assert _js("F.summary([])") == "0곳"


def test_notices_cap_partial_and_unread():
    """판단 41(전체 수 `total` 과 실린 회차)·45(시간 넘음·못 읽은 회차) — 결과는 그대로 둔다."""
    r = _js(f"""[F.notices({{capped: true, total: 1340, hits: {json.dumps([_hit('a', round=6), _hit('b', round=4)])}}}),
              F.notices({{capped: true, total: 230, hits: {json.dumps([_hit('a', round=3), _hit('b', round=2)])}}}),
              F.notices({{capped: true, total: 210, hits: {json.dumps([_hit('a', round=1)])}}}),
              F.notices({{hits: [], partial: true, unread_rounds: [2, 5]}}), F.notices(null)]""")
    assert r[0] == ["1,340곳 중 새 것부터 2곳에서 멈췄다 — 4회차까지 실렸고 1~3회차는 안 봤다. 낱말을 더 넣어 좁힌다."]
    assert r[1] == ["230곳 중 새 것부터 2곳에서 멈췄다 — 2회차까지 실렸고 1회차는 안 봤다. 낱말을 더 넣어 좁힌다."]
    assert r[2] == ["210곳 중 새 것부터 1곳에서 멈췄다 — 1회차까지 실렸고 더 옛 곳이 남았다. 낱말을 더 넣어 좁힌다."]
    assert r[3] == ["5초 안에 다 못 찾았다 — 온 데까지다. 낱말을 더 넣어 좁힌다.", "2·5회차 기록을 읽지 못했다 — 그 회차는 빠졌다."]
    assert r[4] == []


def _st(**kw):
    base = {"q": "로그", "sc": {"text": True, "tool": False}, "status": "", "res": None, "open": {}, "cur": None, "rounds": 3, "desk": True}
    return {**base, **kw}


def _res(hits, **kw):
    base = {"q": "로그", "hits": hits, "total": len(hits), "text_hits": len(hits), "tool_hits": 0, "capped": False, "partial": False,
            "unread_rounds": []}
    return {**base, **kw}


def test_panel_head_input_chips_and_rows():
    st = _st(res=_res([_hit("h:2", round=2, who="log", excerpt="[판 밖 발사] 로그 다시"), _hit("m:c1", who="me", excerpt="내 로그")],
                      text_hits=2, tool_hits=5), cur="m:c1")
    h = _js(f"F.panelHtml({json.dumps(st)})")
    assert "<h2>이 대화에서 찾기</h2>" in h and 'data-fda="close"' in h and 'aria-label="닫기"' in h
    assert 'type="search"' in h and 'aria-label="찾을 말"' in h and 'value="로그"' in h
    assert '<button type="button" class="fd-chip" data-fda="chip-text" aria-pressed="true"><span class="msr" aria-hidden="true">check</span>' \
           '<span>글</span><span class="n">2곳</span></button>' in h
    assert '<button type="button" class="fd-chip" data-fda="chip-tool" aria-pressed="false"><span class="msr" aria-hidden="true">build</span>' \
           '<span>도구 호출·결과</span><span class="n">5곳</span></button>' in h
    assert '<span class="fd-sum" aria-live="polite">2곳 · 2·1회차</span>' in h
    assert '<h3 class="ml-gh">2회차</h3>' in h and '<h3 class="ml-gh">1회차</h3>' in h
    assert '<span class="who">기록</span>[판 밖 발사] <mark>로그</mark> 다시' in h and '<span class="who">나</span>' in h
    rows = h.split('<button type="button" class="ml-row fd-row')[1:]
    assert 'data-fk="h:2" data-no="1"' in rows[0] and 'aria-current' not in rows[0]
    assert 'data-fk="m:c1" data-no="2" aria-current="true" aria-expanded="false"' in rows[1]
    assert '<span class="tm"><span>10:15</span><span>12-08</span></span>' in rows[1]


def test_open_row_shows_the_body_painted():
    st = _st(res=_res([_hit("h:2", excerpt="짧은 로그", body="긴 전문 로그 끝")]), open={"h:2": 1})
    h = _js(f"F.bodyHtml({json.dumps(st)})")
    assert 'class="ml-row fd-row open"' in h and 'aria-expanded="true"' in h and "긴 전문 <mark>로그</mark> 끝" in h


def test_not_drawn_round_head():
    h = _js(f"""F.bodyHtml(Object.assign({json.dumps(_st(res=_res([_hit('a', round=1)])))}, {{drawn: function(){{ return false; }}}}))""")
    assert '<h3 class="ml-gh">1회차<span class="nl">· 흐름에 아직 없음</span></h3>' in h


def test_empty_hint_names_rounds_and_desktop_keys():
    d = _js(f"F.bodyHtml({json.dumps(_st(q=''))})")
    assert "이 이슈의 3개 회차 — 흐름에 아직 안 불러온 회차까지 — 내 글·세션 글·기록 줄에서 찾는다. 낱말을 띄어 쓰면 모두 든 줄만 남는다." in d
    assert "<kbd>↓</kbd>" in d and "<kbd>Enter</kbd>" in d and "<kbd>Space</kbd>" in d and "<kbd>Esc</kbd>" in d
    p = _js(f"F.bodyHtml({json.dumps(_st(q='', desk=False, rounds=None, sc={'text': True, 'tool': True}))})")
    assert "이 이슈의 모든 회차" in p and "내 글·세션 글·기록 줄·도구 호출·결과에서" in p and "<kbd>" not in p


def test_zero_with_tool_hits_hides_chips_and_offers_the_tool_button():
    """판단 28·39 — 글 0곳에 도구 쪽만 있으면 칩을 숨기고 다음 동작 단추 하나(「도구 호출·결과까지 찾기」)."""
    st = _st(res=_res([], text_hits=0, tool_hits=4))
    h = _js(f"F.panelHtml({json.dumps(st)})")
    assert "「로그」 든 글이 없다 — 3개 회차 모두 봤다. 도구 호출·결과에는 4곳 있다." in h
    assert 'data-fda="tool"' in h and "도구 호출·결과까지 찾기" in h and "fd-chip" not in h and 'data-fda="global"' not in h


def test_zero_anywhere_offers_global_search_and_partial_drops_the_all_seen_claim():
    st = _st(res=_res([], text_hits=0, tool_hits=0), sc={"text": True, "tool": True})
    h = _js(f"F.panelHtml({json.dumps(st)})")
    assert "「로그」 든 글·도구 호출·결과가 없다 — 3개 회차 모두 봤다." in h and 'data-fda="global"' in h and "통합 검색에서 찾기" in h
    assert h.count("fd-chip") == 2
    p = _js(f"F.panelHtml({json.dumps(_st(res=_res([], partial=True)))})")
    assert "「로그」 든 글이 없다." in p and "모두 봤다" not in p and "5초 안에 다 못 찾았다" in p


def test_error_and_loading_states():
    e = _js(f"F.bodyHtml({json.dumps(_st(status='err'))})")
    assert '<div class="ml-state err">' in e and "관제소에 닿지 않아 찾지 못했다" in e and 'data-fda="retry"' in e and "다시 찾기" in e
    assert "찾는 중" in _js(f"F.bodyHtml({json.dumps(_st(status='loading'))})")
    again = _st(status="loading", res=_res([_hit("a")]))
    assert "progress_activity" in _js(f"F.ctlHtml({json.dumps(again)})") and 'data-fk="a"' in _js(f"F.bodyHtml({json.dumps(again)})")


def test_notes_are_yellow_lines_above_results():
    st = _st(res=_res([_hit("a", round=2)], capped=True, total=900, unread_rounds=[1]))
    h = _js(f"F.panelHtml({json.dumps(st)})")
    notes = h[h.index('data-fdn="1"'):h.index('data-fdb="1"')]
    assert notes.count('<div class="fd-note">') == 2 and "warning" in notes and "900곳 중 새 것부터 1곳에서 멈췄다" in notes
    assert "1회차 기록을 읽지 못했다 — 그 회차는 빠졌다." in notes


def test_pos_html_phone_desktop_and_loading():
    r = _js("[F.posHtml(5, 7, '10초', true, 0), F.posHtml(5, 7, '10초', false, 0), F.posHtml(1, 7, 'x', false, 2), F.posHtml(1, 7, 'x', true, '첫 회차 전 기록 받는 중')]")
    assert r[0] == "<span>찾은 곳</span><span><b>5</b>/7</span>"
    assert r[1] == '<span class="fd-q">「10초」</span><span><b>5</b>/7</span>'
    assert "progress_activity" in r[2] and "<span>2회차 받는 중</span>" in r[2]
    assert "<span>첫 회차 전 기록 받는 중</span>" in r[3]


def test_ring_css_reaches_nested_lines_and_mine_bubbles():
    r = _js("[F.ringCss('t:1'), F.ringCss('m:c1'), F.ringCss('h:\"x')]")
    assert r[0] == '#sessionchat .sc-log [data-k="t:1"]{outline:2px solid var(--accent);outline-offset:2px}'
    assert r[1] == '#sessionchat .sc-log [data-k="m:c1"]>div{outline:2px solid var(--accent);outline-offset:2px}'
    assert r[2].startswith('#sessionchat .sc-log [data-k="h:\\"x"]')


# ── 화면에 붙이기 — 작은 DOM ─────────────────────────────────────────────────────────────────────────────────────────

_FDOM = r"""
function wait(ms){ return new Promise(function(r){ setTimeout(r, ms); }); }
/* 대화 면 한 벌 — 머리 찾기 단추 · ⋮ 메뉴 그릇(회차 수) · 흐름 · 바닥 칸(경고 줄·오가기 줄 둘·＋·서랍 찾기 칸). 내 글 오가기와 찾기를 함께 묶는다 */
function fpage(o){
  o = o || {};
  env.phone = !!o.phone;
  var root = new N('div');
  root.innerHTML = '<div id="sessionchat" class="sc talk tv-' + (o.view || 'b') + '" data-flow="/x/issues/7/talk/flow">'
    + '<header class="hd"><button type="button" class="btn ghost tk-find" data-act="find" aria-expanded="false">f</button></header>'
    + '<div class="tk-menu" data-rounds="3" hidden></div>'
    + '<div class="sc-body"><div class="sc-frag" data-mine="2" data-mine-v="2:9:t"><div class="sc-log"></div></div></div>'
    + '<div class="sc-dockwrap"><div class="tk-subrow"><div class="sc-subslot"></div><div class="tk-mined">'
    + '<button type="button" class="btn ghost" data-act="mine-list">내 글 목록</button>'
    + '<button type="button" class="btn ghost" data-act="mine-last">마지막 내 글</button></div></div>'
    + '<div class="tk-mwarn" role="status" hidden></div><div class="tk-mnav" hidden></div><div class="tk-fnav" hidden></div>'
    + '<form class="sc-form"><button type="button" class="tk-plus">+</button>'
    + '<div class="tk-drawer" hidden><button type="button" class="tk-dt" data-d="find" data-act="find">대화에서 찾기</button></div></form></div></div>';
  var r = root.firstElementChild;
  env.root = r; env.body = r.querySelector('.sc-body'); env.log = r.querySelector('.sc-log'); env.frag = r.querySelector('.sc-frag');
  env.body.clientHeight = 300;
  rows(o.keys || []);
  env.calls = [];
  env.befores = o.befores || 0;
  r.scApi = {body: env.body,
    from: function(c){ env.calls.push(['from', c]); },
    unfold: function(s){ env.calls.push(['unfold', s]); },
    earlier: function(s){ env.calls.push(['earlier', s]); if (env.befores > 0) { env.befores--; return true; } return false; },
    pends: function(){ return []; },
    composeHold: function(on){ env.calls.push(['hold', on]); if (on) r.classList.add('tk-hold'); else r.classList.remove('tk-hold'); },
    toLine: function(el, off){ env.calls.push(['line', el.getAttribute('data-k'), off]); return true; },
    toEnd: function(){ env.calls.push(['end']); },
    state: function(){ return {}; }};
  window.WDTalkMine.bind(r);
  window.WDTalkFind.bind(r);
  return r;
}
/* 묶음(`.tb`) 안 도구 줄 하나를 흐름 끝에 더한다 */
function bundle(bk, tk){
  var tb = new N('div'); tb.setAttribute('class', 'tb'); tb.setAttribute('data-k', bk);
  tb.innerHTML = '<div class="tg" role="button" aria-expanded="false">묶음</div><div class="gin"><div class="ln tool" data-k="' + tk
    + '" aria-expanded="false"><div class="out">배포 로그 결과</div></div></div>';
  env.log.appendChild(tb);
  return tb;
}
function fhost(){ return env.sheet ? env.sheet.querySelector('.tk-fd') : q('.tk-fd'); }
function fq(){ return fhost().querySelector('[data-fdq]'); }
function typeIn(v){ var i = fq(); i.value = v; fire(i, 'input'); }
function frows(){ return fhost().querySelectorAll('[data-fk]').map(function(x){ return x.getAttribute('data-fk'); }); }
function fpos(){ var p = q('.tk-fnav').querySelector('.tk-mpos'); return p.textContent.replace(/progress_activity/, '').trim(); }
function fpt(){ var s = q('#tk-findpt'); return s ? s.textContent : null; }
function fb(m){ return q('.tk-fnav').querySelector('[data-fn=' + m + ']'); }
function hit(k, o){ return Object.assign({round: 1, sid8: 'aaaaaaaa', k: k, at: '2026-12-08T10:15:00', who: 'session', tool_name: '',
  excerpt: '배포 로그 ' + k, body: '배포 로그 전문 ' + k}, o || {}); }
function res(hs, o){ return Object.assign({hits: hs, total: hs.length, text_hits: hs.length, tool_hits: 0, capped: false, partial: false,
  unread_rounds: []}, o || {}); }
/* 찾기 판을 머리 단추로 열고 말을 쳐서 첫 받기에 답한다 */
async function found(word, hs, o){
  click(q('.tk-find'));
  typeIn(word); await wait(230);
  reply(fetches.length - 1, 200, res(hs, o)); await flush();
}
"""


def _run(scenario):
    return _node("var window = {};\n" + _DOM + _FDOM + ui.TALKMINE_JS + "\n" + ui.TALKFIND_JS + "\n(async function(){\n" + scenario
                 + "\n})().then(function(r){ console.log(JSON.stringify(r)); },"
                 " function(e){ console.error(e && e.stack || e); process.exit(3); });")


def test_header_button_opens_a_floating_panel_waits_then_fetches_text_scope():
    """머리 단추 → 머리 아래 뜬 판(대화 칸이 960 밑), 칸에 초점, `aria-expanded`. 치고 200ms 쉰 뒤 한 번 받는다(`scope=text` — 처음은 글만)."""
    r = _run("""var root = fpage({keys: ['h:1']});
      var b = q('.tk-find'); b.focus(); click(b);
      var p = q('.tk-fpanel'), out = {open: [p.hidden, p.getAttribute('role'), p.getAttribute('aria-label'), b.getAttribute('aria-expanded'),
        doc.activeElement === fq(), p.classList.contains('dock')], hint: fhost().textContent.indexOf('이 이슈의 3개 회차') >= 0};
      typeIn('배포'); typeIn('배포 로그');
      out.early = fetches.length;
      await wait(230);
      out.url = fetches.map(function(f){ return f.url; });
      out.loading = fhost().textContent.indexOf('찾는 중') >= 0;
      reply(0, 200, res([hit('h:2', {round: 2}), hit('h:1')], {tool_hits: 3})); await flush();
      out.rows = frows(); out.sum = fhost().querySelector('.fd-sum').textContent;
      out.chips = fhost().querySelectorAll('.fd-chip').map(function(c){ return [c.getAttribute('data-fda'), c.getAttribute('aria-pressed'), c.textContent]; });
      return out;""")
    assert r["open"] == [False, "dialog", "이 대화에서 찾기", "true", True, False] and r["hint"] is True
    assert r["early"] == 0 and r["url"] == ["/x/issues/7/talk/find?q=%EB%B0%B0%ED%8F%AC%20%EB%A1%9C%EA%B7%B8&scope=text"]
    assert r["loading"] is True and r["rows"] == ["h:2", "h:1"] and r["sum"] == "2곳 · 2·1회차"
    assert r["chips"] == [["chip-text", "true", "check글2곳"], ["chip-tool", "false", "build도구 호출·결과3곳"]]


def test_composition_waits_for_the_end_and_a_newer_search_wins():
    """한글 조합 중에는 부르지 않는다. 앞 요청이 늦게 와도 새 요청 답만 그린다(앞 요청은 거둔다)."""
    r = _run("""var root = fpage();
      click(q('.tk-find'));
      var i = fq();
      fire(i, 'compositionstart'); i.value = '배'; fire(i, 'input'); await wait(230);
      var during = fetches.length;
      fire(i, 'compositionend'); await wait(230);
      typeIn('배포'); await wait(230);
      reply(1, 200, res([hit('h:new')])); await flush();
      reply(0, 200, res([hit('h:old')])); await flush();
      return [during, fetches.map(function(f){ return decodeURIComponent(f.url.split('q=')[1]); }), frows()];""")
    assert r[0] == 0 and r[1] == ["배&scope=text", "배포&scope=text"] and r[2] == ["h:new"]


def test_chips_refetch_and_both_cannot_be_off_and_remembered():
    r = _run("""var store = {}; window.localStorage = {getItem: function(k){ return store[k] || null; }, setItem: function(k, v){ store[k] = v; }};
      var root = fpage();
      await found('로그', [hit('h:1')], {tool_hits: 2});
      click(fhost().querySelector('[data-fda=chip-tool]'));
      var u1 = fetches[1].url; reply(1, 200, res([hit('t:1', {who: 'tool', tool_name: 'Bash'}), hit('h:1')], {tool_hits: 2})); await flush();
      var who = fhost().querySelectorAll('.who').map(function(x){ return x.textContent; });
      click(fhost().querySelector('[data-fda=chip-text]'));
      var u2 = fetches[2].url; reply(2, 200, res([hit('t:1', {who: 'tool'})])); await flush();
      click(fhost().querySelector('[data-fda=chip-tool]'));                  /* 마지막 하나를 끄면 다른 하나가 켜진다 */
      var u3 = fetches[3].url;
      return {u: [u1, u2, u3].map(function(u){ return u.split('scope=')[1]; }), who: who, store: store,
              pressed: fhost().querySelectorAll('.fd-chip').map(function(c){ return c.getAttribute('aria-pressed'); })};""")
    assert r["u"] == ["all", "tool", "text"] and r["who"] == ["도구 Bash 결과", "세션"]
    assert r["store"] == {"talk:find-scope": "text"} and r["pressed"] == ["true", "false"]


def test_zero_tool_hint_turns_the_tool_chip_on_and_global_opens_the_search_window():
    r = _run("""var opened = []; window._sw = {open: function(t, o){ opened.push([t, o && o.q]); }};
      var root = fpage();
      await found('로그', [], {text_hits: 0, tool_hits: 4});
      var z = [fhost().querySelectorAll('.fd-chip').length, fhost().textContent.indexOf('도구 호출·결과에는 4곳 있다') >= 0];
      click(fhost().querySelector('[data-fda=tool]'));
      var u = fetches[1].url.split('scope=')[1];
      reply(1, 200, res([], {text_hits: 0, tool_hits: 0})); await flush();
      click(fhost().querySelector('[data-fda=global]'));
      return {z: z, u: u, opened: opened, panel: q('.tk-fpanel').hidden};""")
    assert r["z"] == [0, True] and r["u"] == "all" and r["opened"] == [["all", "로그"]] and r["panel"] is True


def test_error_retries():
    r = _run("""var root = fpage();
      click(q('.tk-find')); typeIn('로그'); await wait(230);
      fetches[0].rej(new Error('x')); await flush();
      var err = fhost().textContent.indexOf('관제소에 닿지 않아 찾지 못했다') >= 0;
      click(fhost().querySelector('[data-fda=retry]'));
      reply(1, 200, res([hit('h:1')])); await flush();
      return [err, fetches.length, frows()];""")
    assert r == [True, 2, ["h:1"]]


def test_choosing_a_drawn_hit_lands_at_a_third_and_walks():
    """고르면 판이 닫히고 그곳으로 — 흐름 높이 33%(300 → 99), 테는 그 줄, 오가기 줄 「「로그」 1/2」, 초점 ↑. ↑ 은 더 앞(수가 커진다),
    Enter 더 앞 · Shift+Enter 더 뒤, 끝에서 잠긴다. × 는 이 자리에 머물고 초점은 머리 찾기 단추(데스크톱)."""
    r = _run("""var root = fpage({keys: ['h:1', 'h:2', 'h:3']});
      await found('로그', [hit('h:3'), hit('h:1')]);
      click(fhost().querySelector('[data-fk="h:3"]'));
      var out = {panel: q('.tk-fpanel').hidden, nav: q('.tk-fnav').hidden, pos: fpos(), label: q('.tk-fnav').getAttribute('aria-label'),
        pt: fpt(), focus: doc.activeElement === fb('up'), line: env.calls.filter(function(c){ return c[0] === 'line'; }),
        hold: root.classList.contains('tk-hold'), dis: [fb('up').getAttribute('aria-disabled'), fb('down').getAttribute('aria-disabled')]};
      click(fb('up')); out.up = [fpos(), fpt().indexOf('"h:1"') >= 0, fb('up').getAttribute('aria-disabled')];
      click(fb('up')); out.locked = fpos();
      key(fb('down'), 'Enter', true); out.shift = fpos();
      key(fb('up'), 'Enter'); out.enter = fpos();
      key(fb('up'), 'Escape');
      out.off = [q('.tk-fnav').hidden, fpt(), root.classList.contains('tk-hold'), doc.activeElement === q('.tk-find')];
      return out;""")
    assert r["panel"] is True and r["nav"] is False and r["pos"] == "「로그」1/2" and r["label"] == "찾은 곳 오가기 — 로그"
    assert r["pt"] == '#sessionchat .sc-log [data-k="h:3"]{outline:2px solid var(--accent);outline-offset:2px}'
    assert r["focus"] is True and r["line"] == [["line", "h:3", 99]] and r["hold"] is True and r["dis"] == ["false", "true"]
    assert r["up"] == ["「로그」2/2", True, "true"] and r["locked"] == "「로그」2/2"
    assert r["shift"] == "「로그」1/2" and r["enter"] == "「로그」2/2"
    assert r["off"] == [True, "", False, True]


def test_phone_sheet_and_nav_text():
    """폰 — 셸 시트 92%(`full`), 이름 「이 대화에서 찾기」. 오가기 위치 글은 「찾은 곳 n/m」, × 뒤 초점은 ＋."""
    r = _run("""shell();
      var root = fpage({phone: true, keys: ['h:1']});
      click(q('.tk-drawer').querySelector('[data-d=find]'));
      var first = env.sh[0];
      typeIn('로그'); await wait(230);
      reply(0, 200, res([hit('h:1')])); await flush();
      click(env.sheet.querySelector('[data-fk="h:1"]'));
      var out = {open: [first[0], first[1]], sh: env.sh.map(function(c){ return c[0]; }), pos: fpos(), panel: !!q('.tk-fpanel')};
      click(fb('close'));
      out.focus = doc.activeElement === q('.tk-plus');
      return out;""")
    assert r["open"] == ["open", "이 대화에서 찾기"] and r["sh"] == ["open", "close"] and r["pos"] == "찾은 곳1/1"
    assert r["panel"] is False and r["focus"] is True


def test_sheet_gets_full_height():
    r = _run("""shell(); var opts = null, o0 = window.esqSheet.open;
      window.esqSheet.open = function(h, o){ opts = o; return o0(h, o); };
      var root = fpage({phone: true});
      click(q('.tk-find'));
      return [opts.full, opts.label];""")
    assert r == [True, "이 대화에서 찾기"]


def test_wide_pane_docks_and_outside_click_keeps_it_while_float_closes():
    r = _run("""var root = fpage({keys: ['h:1']});
      root.clientWidth = 1200; env.body.offsetTop = 56; env.body.offsetHeight = 500;
      click(q('.tk-find'));
      var p = q('.tk-fpanel'), out = {dock: [p.classList.contains('dock'), root.classList.contains('tk-fdock'), p.style.top, p.style.height]};
      click(env.body); out.kept = p.hidden;
      click(fhost().querySelector('[data-fda=close]'));
      out.closed = [p.hidden, root.classList.contains('tk-fdock'), doc.activeElement === q('.tk-find')];
      root.clientWidth = 800;
      click(q('.tk-find')); out.float = [p.classList.contains('dock'), root.classList.contains('tk-fdock')];
      click(env.body); out.out = p.hidden;
      return out;""")
    assert r["dock"] == [True, True, "56px", "500px"] and r["kept"] is False
    assert r["closed"] == [True, False, True]
    assert r["float"] == [False, False] and r["out"] is True


def test_undrawn_round_loads_then_arrives_and_too_long_warns():
    """흐름에 없는 회차 — `scApi.from('s:<sid8>')`, 오가기 줄 「1회차 받는 중」. 조각이 와서 줄이 생기면 도착. 이음매는 왔는데 줄이 없으면
    앞부분을 세 걸음 넓히고 그래도 없으면 talkmine 의 「길어 흐름에 다 못 실었다」 경고(판단 26)."""
    r = _run("""var root = fpage({keys: ['s:bbbbbbbb', 'h:9'], befores: 5});
      await found('로그', [hit('h:9', {round: 2, sid8: 'bbbbbbbb'}), hit('h:1', {round: 1, sid8: 'aaaaaaaa'}), hit('h:0', {round: 1, sid8: 'aaaaaaaa'})]);
      var drawnNote = fhost().textContent.indexOf('1회차· 흐름에 아직 없음') >= 0;
      click(fhost().querySelector('[data-fk="h:1"]'));
      var out = {note: drawnNote, from: env.calls.filter(function(c){ return c[0] === 'from'; }), pos: fpos(), pt: fpt()};
      rows(['s:aaaaaaaa', 'h:1', 's:bbbbbbbb', 'h:9']); env.root.dispatchEvent({type: 'tk:frag'});
      out.after = [fpos(), fpt().indexOf('"h:1"') >= 0];
      click(fb('up'));
      env.root.dispatchEvent({type: 'tk:frag'}); env.root.dispatchEvent({type: 'tk:frag'}); env.root.dispatchEvent({type: 'tk:frag'});
      out.warn = [q('.tk-mwarn').hidden, q('.tk-mwarn').textContent, env.calls.filter(function(c){ return c[0] === 'earlier'; }).length];
      return out;""")
    assert r["note"] is True
    assert r["from"] == [["from", "s:aaaaaaaa"]] and r["pos"] == "1회차 받는 중" and r["pt"] == ""
    assert r["after"] == ["「로그」2/3", True]
    assert r["warn"][0] is False and r["warn"][1].endswith("이 글이 있는 앞부분이 길어 흐름에 다 못 실었다 — 목록에서 글을 읽는다")
    assert r["warn"][2] == 3


def test_tool_hit_opens_only_that_bundle_and_refolds_unless_touched():
    """판단 27 — 묶음 보기여도 그 묶음과 도구 칸만 펴고, 떠나면 다시 접는다. 사람이 만진 칸은 둔다. 보기 설정(`tv-b`)은 그대로."""
    r = _run("""var root = fpage({keys: ['h:1']});
      var tb = bundle('b:1', 't:1'), tool = tb.querySelector('.tool'), tg = tb.querySelector('.tg');
      await found('로그', [hit('t:1', {who: 'tool', tool_name: 'Bash'}), hit('h:1')]);
      click(fhost().querySelector('[data-fk="t:1"]'));
      var st = function(){ return [tb.classList.contains('open'), tg.getAttribute('aria-expanded'), tool.classList.contains('open'), tool.getAttribute('aria-expanded')]; };
      var out = {open: st(), pt: fpt().indexOf('[data-k="t:1"]{') >= 0, view: root.classList.contains('tv-b')};
      click(fb('up')); out.left = st();
      click(fb('down')); out.back = st();
      click(tool);                                          /* 사람이 만졌다 */
      click(fb('up')); out.touched = st();
      click(fb('close'));                                   /* × — 이 자리에 머문다: 그 칸은 그대로 */
      tb.classList.remove('open'); tool.classList.remove('open');
      click(q('.tk-find')); click(fhost().querySelector('[data-fk="t:1"]'));
      click(fb('close')); out.stay = st();
      tb.classList.remove('open'); tool.classList.remove('open');
      click(q('.tk-find')); click(fhost().querySelector('[data-fk="t:1"]'));
      click(fb('home')); out.home = st();
      return out;""")
    assert r["open"] == [True, "true", True, "true"] and r["pt"] is True and r["view"] is True
    assert r["left"] == [False, "false", False, "false"]
    assert r["back"] == [True, "true", True, "true"]
    assert r["touched"] == [True, "true", True, "true"]
    assert r["stay"] == [True, "true", True, "true"] and r["home"] == [False, "false", False, "false"]


def test_tool_hit_in_expanded_view_does_not_touch_the_bundle():
    r = _run("""var root = fpage({view: 'a'});
      var tb = bundle('b:1', 't:1'), tool = tb.querySelector('.tool');
      await found('로그', [hit('t:1', {who: 'tool'})]);
      click(fhost().querySelector('[data-fk="t:1"]'));
      return [tb.classList.contains('open'), tool.classList.contains('open'), root.classList.contains('tv-a')];""")
    assert r == [False, False, True]


def test_recording_a_voice_message_keeps_both_walks_and_panels_shut():
    """이슈 #20347 — 녹음 줄이 선 동안에는 찾기 판·찾기 오가기·내 글 목록·마지막 내 글이 켜지지 않는다. 끝나면 그대로 켜진다."""
    r = _run("""var root = fpage({keys: ['m:a', 'm:b', 'h:1']}), on = false, asked = 0;
      root.tkRec = {busy: function(){ if (on) asked++; return on; }};
      await found('로그', [hit('h:1')]);
      on = true;
      click(fhost().querySelector('[data-fk="h:1"]'));
      var out = {hit: q('.tk-fnav').hidden, n: fetches.length};
      root.tkFind.closePanel(); click(q('.tk-find')); out.panel = q('.tk-fpanel').hidden;
      click(q('[data-act=mine-last]')); click(q('.tk-mined').querySelector('[data-act=mine-list]')); await flush();
      var ml = q('.tk-mlist'); out.mine = [q('.tk-mnav').hidden, !ml || ml.hidden]; out.n = fetches.length - out.n; out.asked = asked;
      on = false; click(q('.tk-find')); out.after = q('.tk-fpanel').hidden;
      return out;""")
    assert r == {"hit": True, "panel": True, "mine": [True, True], "n": 0, "asked": 4, "after": False}


def test_find_and_mine_take_turns():
    """판단 24·44 — 오가기 줄은 하나, 판도 하나. 찾기를 고르면 내 글 오가기가 꺼지고, 내 글 목록을 열면 찾기 판이 닫힌다."""
    r = _run("""var root = fpage({keys: ['m:a', 'm:b', 'h:1']});
      click(q('[data-act=mine-last]')); reply(0, 200, {v: '2:9:t', items: [it('a'), it('b')]}); await flush();
      var out = {mine: q('.tk-mnav').hidden};
      await found('로그', [hit('h:1')]);
      click(fhost().querySelector('[data-fk="h:1"]'));
      out.swap = [q('.tk-mnav').hidden, q('.tk-fnav').hidden, root.classList.contains('tk-hold')];
      click(q('[data-act=mine-last]')); await flush();
      out.back = [q('.tk-mnav').hidden, q('.tk-fnav').hidden, root.classList.contains('tk-hold'), q('#tk-findpt').textContent];
      click(q('.tk-find'));
      var fp = q('.tk-fpanel');
      click(q('.tk-mined').querySelector('[data-act=mine-list]'));
      out.panels = [fp.hidden, q('.tk-mlist').hidden];
      click(q('.tk-find'));
      out.again = [fp.hidden, q('.tk-mlist').hidden];
      return out;""")
    assert r["mine"] is False
    assert r["swap"] == [True, False, True]
    assert r["back"] == [False, True, True, ""]
    assert r["panels"] == [True, False] and r["again"] == [False, True]


def test_long_press_and_space_expand_in_place_without_going():
    r = _run("""var root = fpage({keys: ['h:1']});
      await found('로그', [hit('h:1', {body: '긴 전문 로그'})]);
      var row = function(){ return fhost().querySelector('[data-fk="h:1"]'); };
      fire(row(), 'pointerdown', {clientX: 10, clientY: 10, pointerId: 1, button: 0});
      await wait(540);
      fire(row(), 'pointerup', {pointerId: 1}); click(row());
      var out = {open: [row().getAttribute('aria-expanded'), row().textContent.indexOf('긴 전문') >= 0], nav: q('.tk-fnav').hidden,
                 panel: q('.tk-fpanel').hidden};
      row().focus(); key(row(), ' ');
      out.space = [row().getAttribute('aria-expanded'), doc.activeElement === row()];
      fire(row(), 'pointerdown', {clientX: 10, clientY: 10, pointerId: 2, button: 0});
      fire(row(), 'pointermove', {clientX: 40, clientY: 10, pointerId: 2});
      fire(row(), 'pointerup', {pointerId: 2}); click(row());
      await wait(540);
      out.moved = [row().getAttribute('aria-expanded'), q('.tk-fnav').hidden];
      return out;""")
    assert r["open"] == ["true", True] and r["nav"] is True and r["panel"] is False
    assert r["space"] == ["false", True]
    assert r["moved"] == ["false", True]


def test_panel_keys_input_down_rows_enter_and_esc():
    r = _run("""var root = fpage({keys: ['h:1', 'h:2']});
      var b = q('.tk-find'); b.focus();
      await found('로그', [hit('h:2'), hit('h:1')]);
      var i = fq();
      var e1 = key(i, 'ArrowDown'); var f1 = doc.activeElement && doc.activeElement.getAttribute('data-fk');
      var e2 = key(doc.activeElement, 'ArrowDown'); var f2 = doc.activeElement.getAttribute('data-fk');
      key(doc.activeElement, 'ArrowUp'); key(doc.activeElement, 'ArrowUp'); var f3 = doc.activeElement === fq();
      key(fq(), 'Escape');
      var esc = [q('.tk-fpanel').hidden, doc.activeElement === b];
      click(b); key(fq(), 'Enter');
      return {e: [e1.defaultPrevented, e1.stopped, e2.defaultPrevented], f: [f1, f2, f3], esc: esc, enter: [q('.tk-fnav').hidden, fpos()]};""")
    assert r["e"] == [True, True, True] and r["f"] == ["h:2", "h:1", True]
    assert r["esc"] == [True, True] and r["enter"] == [False, "「로그」1/2"]


def test_list_reopens_and_refetches_when_the_flow_changed():
    """판단 30 — 오가기 줄 「목록」으로 다시 열 때 흐름에 새 조각이 왔으면 같은 말로 다시 찾는다. 판이 열린 동안에는 그대로."""
    r = _run("""var root = fpage({keys: ['h:1']});
      await found('로그', [hit('h:1')]);
      click(fhost().querySelector('[data-fk="h:1"]'));
      click(fb('list'));
      var same = [fetches.length, q('.tk-fpanel').hidden, fhost().querySelector('[aria-current=true]').getAttribute('data-fk')];
      click(fhost().querySelector('[data-fda=close]'));
      env.root.dispatchEvent({type: 'tk:frag'});
      click(fb('list'));
      var again = fetches.length;
      reply(again - 1, 200, res([hit('h:5'), hit('h:1')])); await flush();
      return {same: same, again: again, url: fetches[again - 1].url, rows: frows(), pos: fpos()};""")
    assert r["same"] == [1, False, "h:1"] and r["again"] == 2
    assert r["url"].endswith("?q=%EB%A1%9C%EA%B7%B8&scope=text") and r["rows"] == ["h:5", "h:1"] and r["pos"] == "「로그」2/2"


def test_ctrl_f_is_not_taken_and_tells_once_per_tab():
    r = _run("""var ss = {}, toasts = [];
      window.sessionStorage = {getItem: function(k){ return ss[k] || null; }, setItem: function(k, v){ ss[k] = v; }};
      window.esqSwipe = {toast: function(t, u, until, now, ms){ toasts.push([t, ms]); }};
      var root = fpage();
      var e = fire(env.body, 'keydown', {key: 'f', ctrlKey: true});
      fire(env.body, 'keydown', {key: 'f', ctrlKey: true});
      return [e.defaultPrevented, toasts];""")
    assert r == [False, [["브라우저 찾기는 그려진 글만 본다 — 안 불러온 회차까지는 f", 4000]]]


def test_menu_row_or_drawer_opener_returns_focus_to_plus_when_hidden():
    r = _run("""var root = fpage();
      var t = q('.tk-drawer').querySelector('[data-d=find]');
      t.focus(); click(t);
      key(fq(), 'Escape');
      return doc.activeElement === q('.tk-plus');""")
    assert r is True


def test_roundless_hit_loads_from_its_time_then_arrives():
    """첫 회차 전 곳(서버 `round: null` — 회차가 뜨기 전 이력 줄)은 「회차 밖」 머리에 「· 흐름에 아직 없음」이 서고, 고르면 회차 대신
    그 시각부터 한 번 받는다(`scApi.from('<지역 시각>')`, 오가기 줄 「첫 회차 전 기록 받는 중」). 조각이 와 줄이 생기면 도착하고, 그래도
    없으면 「길어 흐름에 다 못 실었다」 경고다. 내 글 오가기의 회차 없는 글은 그대로 「어느 회차인지 못 찾았다」(talkmine 시험)."""
    r = _run("""var root = fpage({keys: ['s:bbbbbbbb', 'h:9']});
      await found('로그', [hit('h:9', {round: 2, sid8: 'bbbbbbbb'}), hit('h:early', {round: null, sid8: '', at: '2026-12-01T09:30:00'})]);
      var head = fhost().querySelectorAll('.ml-gh').map(function(x){ return x.textContent; });
      click(fhost().querySelector('[data-fk="h:early"]'));
      var out = {head: head, from: env.calls.filter(function(c){ return c[0] === 'from'; }), pos: fpos(), warn: q('.tk-mwarn').hidden};
      rows(['h:early', 's:bbbbbbbb', 'h:9']); env.root.dispatchEvent({type: 'tk:frag'});
      out.after = [fpos(), fpt().indexOf('"h:early"') >= 0, env.calls.filter(function(c){ return c[0] === 'line'; }).pop()[1]];
      click(fb('down')); click(fb('up'));
      rows(['s:bbbbbbbb', 'h:9']);
      click(fb('down')); click(fb('up'));
      env.root.dispatchEvent({type: 'tk:frag'});
      out.miss = [q('.tk-mwarn').hidden, q('.tk-mwarn').textContent, env.calls.filter(function(c){ return c[0] === 'from'; }).length];
      return out;""")
    assert r["head"] == ["2회차", "회차 밖· 흐름에 아직 없음"]
    assert r["from"] == [["from", "2026-12-01T09:30:00"]] and r["pos"] == "첫 회차 전 기록 받는 중" and r["warn"] is True
    assert r["after"] == ["「로그」2/2", True, "h:early"]
    assert r["miss"][0] is False and r["miss"][1].endswith("이 글이 있는 앞부분이 길어 흐름에 다 못 실었다 — 목록에서 글을 읽는다")
    assert r["miss"][2] == 2


def test_research_while_walking_reanchors_the_pointer():
    """오가는 동안 「목록」으로 다시 열어 같은 말로 다시 찾았는데 가리킨 곳이 없어졌다 — 그 시각보다 옛 곳 가운데 가장 새 곳을 가리키고
    ↑↓ 가 잠기지 않는다. 남은 곳이 없으면 오가기를 끈다."""
    r = _run("""var root = fpage({keys: ['h:1', 'h:2', 'h:3']});
      await found('로그', [hit('h:3', {at: '2026-12-08T12:00:00'}), hit('h:2', {at: '2026-12-08T11:00:00'}), hit('h:1', {at: '2026-12-08T10:00:00'})]);
      click(fhost().querySelector('[data-fk="h:2"]'));
      env.root.dispatchEvent({type: 'tk:frag'});
      click(fb('list'));
      reply(fetches.length - 1, 200, res([hit('h:4', {at: '2026-12-08T13:00:00'}), hit('h:3', {at: '2026-12-08T12:00:00'}), hit('h:1', {at: '2026-12-08T10:00:00'})])); await flush();
      var out = {pos: fpos(), dis: [fb('up').getAttribute('aria-disabled'), fb('down').getAttribute('aria-disabled')], pt: fpt().indexOf('"h:1"') >= 0};
      click(fhost().querySelector('[data-fda=close]'));
      env.root.dispatchEvent({type: 'tk:frag'});
      click(fb('list'));
      reply(fetches.length - 1, 200, res([])); await flush();
      out.off = q('.tk-fnav').hidden;
      return out;""")
    assert r["pos"] == "「로그」3/3" and r["dis"] == ["true", "false"] and r["pt"] is True
    assert r["off"] is True


def test_time_cell_is_escaped():
    h = _js(f"""F.bodyHtml({json.dumps(_st(res=_res([_hit('a', at='2026-12-08T<b>:x')])))})""")
    assert "<b>" not in h.split('class="tm"')[1] and "&lt;b&gt;" in h
