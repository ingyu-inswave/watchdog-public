"""web/busy.js 의 판정(이슈 #20026) — 순수 함수라 node 로 바로 부른다. 정본은 `specs/2026-12-07-busy-motion-mockups/decisions.md` 4절.

시안 `src/check.cjs` 의 판정 23건을 그대로 옮기고(시나리오는 초로 적고 부를 때 밀리초로 바꾼다), 시안에 없던 서버 신호의 꼴 — 턴이 끝난
채 busy, 새 턴의 첫 줄이 아직 없음, 시각을 모름 — 을 더한다.
"""
import json

import pytest

import ui
from test_sessionchat_js import _node

_HEAD = "var window = {};\n" + ui.BUSY_JS + r"""
var B = window.WDBusy;
/* 초로 적은 상황 → 밀리초. `sig` 는 시안의 이름이고 서버 신호로는 본 세션의 마지막 줄(`row`)이다 */
function ms(v){ return v === null || v === undefined ? v : Math.round(v * 1000); }
function facts(o){
  var s = Object.assign({t: 0, sig: 0, ok: 0, turn: 0, kind: 'busy', sub: '', ended: null, tools: [], subs: null, back: null}, o);
  ['t', 'ok', 'turn', 'ended', 'back', 'backT', 'lostT'].forEach(function(k){ s[k] = ms(s[k]); });
  s.row = ms(s.sig); delete s.sig;
  s.tools = s.tools.map(function(x){ return {id: x[2] || 'x', name: x[0], t0: ms(x[1])}; });
  if (s.subs) s.subs = {n: s.subs.n, sig: ms(s.subs.sig), tool: s.subs.tool ? {name: s.subs.tool[0], t0: ms(s.subs.tool[1])} : null};
  return s;
}
function J(o){ return B.judge(facts(o)); }
"""


def _judge(**o):
    """상황 하나의 판정 결과 전부."""
    return _node(_HEAD + f"console.log(JSON.stringify(J({json.dumps(o)})));")


# 시안 `check.cjs` 의 판정 23건 — 이름: (상황, 「모양|첫 낱말|뒤 글|움직임」)
CASES = {
    "생각59": (dict(t=59, ok=59), "prog|작업 중|59초|true"),
    "생각60": (dict(t=60, ok=60), "open|조용함 1분||false"),
    "Bash59": (dict(t=59, ok=59, tools=[["Bash", 0]]), "prog|작업 중|Bash 59초|true"),
    "Bash60": (dict(t=60, ok=60, tools=[["Bash", 0]]), "alive|작업 중|Bash 1분|false"),
    "Bash599": (dict(t=599, ok=599, tools=[["Bash", 0]]), "alive|작업 중|Bash 9분 59초|false"),
    "Bash600": (dict(t=600, ok=600, tools=[["Bash", 0]]), "open|조용함|Bash 10분|false"),
    "Read119": (dict(t=119, ok=119, tools=[["Read", 0]]), "alive|작업 중|Read 1분 59초|false"),
    "Read120": (dict(t=120, ok=120, tools=[["Read", 0]]), "open|조용함|Read 2분|false"),
    "배경1799": (dict(t=1799, ok=1799, kind="shell"), "alive|작업 중|백그라운드 작업 29분 59초|false"),
    "배경1800": (dict(t=1800, ok=1800, kind="shell"), "open|조용함|백그라운드 작업 30분|false"),
    "도구둘_새줄있음": (dict(t=700, ok=700, sig=690, tools=[["Bash", 0], ["Read", 690]]), "prog|작업 중|Bash 11분 40초|true"),
    "도구둘_오래된것이상한넘음": (dict(t=700, ok=700, sig=630, tools=[["Bash", 0], ["Read", 630]]), "open|조용함|Bash 11분 40초|false"),
    "턴열림_도구가하위작업": (dict(t=90, ok=90, tools=[["Agent", 0]], subs=dict(n=1, sig=85, tool=None)),
                         "prog|작업 중|하위 작업 1분 30초|true"),
    "턴열림_본세션60초조용_하위작업자람": (dict(t=90, ok=90, subs=dict(n=1, sig=85, tool=None)), "prog|작업 중|하위 작업 1분 30초|true"),
    "턴열림_본세션30초_하위작업자람": (dict(t=30, ok=30, subs=dict(n=1, sig=28, tool=None)), "prog|작업 중|30초|true"),
    "하위작업이긴Bash": (dict(t=300, ok=300, kind="shell", subs=dict(n=1, sig=100, tool=["Bash", 100])), "alive|작업 중|하위 작업 5분|false"),
    "하위작업조용": (dict(t=300, ok=300, kind="shell", subs=dict(n=1, sig=200, tool=None)), "open|조용함 1분 40초|하위 작업|false"),
    "조용한데응답26초늦음": (dict(t=126, ok=100), "open|조용함 2분 5초||false"),
    "일하는데응답26초늦음": (dict(t=36, ok=10, sig=8), "alive|작업 중|35초|false"),
    "응답30초": (dict(t=40, ok=10, sig=8), "open|상태 모름||false"),
    "돌아온직후": (dict(t=9999, ok=20, sig=18, back=0.2, backT=20), "alive|작업 중|20초|false"),
    "돌아와1초": (dict(t=9999, ok=20, sig=18, back=1.2, backT=20), "open|불러오는 중||false"),
    "돌아와5초": (dict(t=9999, ok=20, sig=18, back=5, backT=20), "open|상태 모름||false"),
}


def test_the_23_judgments_of_the_mockup():
    assert len(CASES) == 23
    got = _node(_HEAD + "var C = " + json.dumps({k: v[0] for k, v in CASES.items()}) + r""", out = {};
      Object.keys(C).forEach(function(k){ var r = J(C[k]);
        out[k] = [r.shape, r.w + (r.wt ? ' ' + r.wt : ''), r.rest, r.move].join('|'); });
      console.log(JSON.stringify(out));""")
    assert got == {k: v[1] for k, v in CASES.items()}


@pytest.mark.parametrize("what, o, d, ds, tail", [
    ("생각", dict(t=109, ok=109, sig=100), "생각하는 중 — 다음 도구나 답을 쓴다", "턴 1분 49초", "생각하는 중"),
    ("도구", dict(t=62, ok=62, sig=20, tools=[["Bash", 20]]), "", "42초 · 턴 1분 2초", ""),
    ("짧은 도구", dict(t=62, ok=62, sig=57, tools=[["Bash", 57]]), "", "5초 · 턴 1분 2초", ""),
    ("도구 상한 넘음", dict(t=685, ok=685, sig=20, tools=[["Bash", 20]]), "", "11분 5초 · 턴 11분 25초", ""),
    ("조용함", dict(t=180, ok=180, sig=106), "새 줄이 없다 — 연결은 이어져 있다", "1분 14초 · 턴 3분", "새 줄이 없다 — 연결은 이어져 있다"),
    ("하위 작업", dict(t=190, ok=190, kind="shell", subs=dict(n=2, sig=185, tool=None)), "하위 작업 2개를 기다리는 중",
     "하위 작업 3분 10초", "하위 작업 2개를 기다리는 중"),
    ("하위 작업 조용함", dict(t=190, ok=190, kind="shell", subs=dict(n=2, sig=116, tool=None)), "새 줄이 없다 — 연결은 이어져 있다",
     "1분 14초", "새 줄이 없다 — 연결은 이어져 있다"),
    ("백그라운드", dict(t=300, ok=300, kind="shell"), "백그라운드 작업이 끝나기를 기다리는 중", "백그라운드 작업 5분",
     "백그라운드 작업이 끝나기를 기다리는 중"),
    ("백그라운드 30분", dict(t=1870, ok=1870, kind="shell"), "새 줄이 없다 — 연결은 이어져 있다", "백그라운드 작업 31분 10초",
     "새 줄이 없다 — 연결은 이어져 있다"),
    ("깨우는 중", dict(t=18, ok=18, kind="waking", turn=None, text="지금 글"), "지금 글", "18초", "지금 글"),
])
def test_desktop_and_tail_texts_follow_the_table(what, o, d, ds, tail):
    """4.2 표의 데스크톱 설명·시간과 폰 흐름 끝. 도구는 설명이 비고 `tool` 이 그 도구다(이름과 명령은 부르는 쪽이 그린다)."""
    r = _judge(**o)
    assert (r["d"], r["ds"], r["tail"]) == (d, ds, tail)
    assert bool(r["tool"]) == ("도구" in what)


def test_every_kind_has_its_shape_and_first_word():
    """4.7 표 — 지금 줄 종류 16개와 세션 없음."""
    kinds = ["loading", "busy", "shell", "waking", "relay", "card", "perm", "perm_term", "wait", "ask", "held", "limit", "idle", "gone",
             "unknown", "new", "none"]
    got = _node(_HEAD + f"var K = {json.dumps(kinds)};" + r"""
      console.log(JSON.stringify(K.map(function(k){ var r = J({t: 18, ok: 18, kind: k, text: '지금 글'});
        return [k, r.shape, r.tone, r.w, r.move, B.subtitle(r, 7, '컨텍스트 9%').filter(Boolean).join(' · ')]; })));""")
    me = lambda k, w, rest="": [k, "me", "warn", w, False, f"{w}{rest} · #7 · 컨텍스트 9%"]   # noqa: E731
    assert got == [
        ["loading", "open", "", "불러오는 중", False, "불러오는 중 · #7"],
        ["busy", "prog", "ok", "작업 중", True, "작업 중 · 18초 · #7 · 컨텍스트 9%"],
        ["shell", "prog", "ok", "작업 중", True, "작업 중 · 백그라운드 작업 18초 · #7 · 컨텍스트 9%"],
        ["waking", "prog", "ok", "깨우는 중", True, "깨우는 중 · 18초 · #7 · 컨텍스트 9%"],
        ["relay", "prog", "ok", "다음 회차 뜨는 중", True, "다음 회차 뜨는 중 · 18초 · #7 · 컨텍스트 9%"],
        me("card", "답 기다림"), me("perm", "답 기다림", " · 권한 요청"), me("perm_term", "나를 기다림", " · 권한 요청"),
        me("wait", "나를 기다림"), me("ask", "나를 기다림"), me("held", "나를 기다림"), me("limit", "계정 한도"),
        ["idle", "rest", "", "쉬는 중", False, "쉬는 중 · #7 · 컨텍스트 9%"],
        ["gone", "rest", "", "종료됨", False, "종료됨 · #7 · 컨텍스트 9%"],
        ["unknown", "open", "", "상태 모름", False, "상태 모름 · #7"],
        ["new", "open", "", "상태 모름", False, "상태 모름 · #7"],
        ["none", "", "", "", False, "#7 · 컨텍스트 9%"],
    ]


def test_quiet_words_for_waking_and_a_late_card_wins_over_idle():
    assert _judge(t=65, ok=65, kind="waking", turn=None)["w"] == "조용함"
    r = _judge(t=65, ok=65, kind="idle", card=True)
    assert (r["kind"], r["w"], r["shape"]) == ("card", "답 기다림", "me")
    assert _judge(t=65, ok=65, kind="perm", card=True)["rest"] == "권한 요청"      # 권한 요청 보기도 같은 카드 꼴이다


def test_waking_counts_from_its_own_start_not_from_the_last_turn_that_ended():
    """깨우거나 다음 회차를 띄우는 세션의 기록에는 앞 턴의 끝이 남아 있다 — 거기서 세면 막 깨운 세션이 「조용함 1시간」이고 글 칸은
    「보내면 바로 읽는다」가 된다."""
    for kind, w in (("waking", "깨우는 중"), ("relay", "다음 회차 뜨는 중")):
        r = _judge(t=3618, ok=3618, sig=3600, ended=0, turn=None, kind=kind, text="지금 글")
        assert (r["w"], r["rest"], r["shape"], r["tail"], r["ph"]) == (w, "18초", "prog", "지금 글", "")


def test_stopping_changes_only_the_word_and_keeps_the_server_text():
    r = _judge(t=42, ok=42, sub="stop", text="Bash 가 끝나면 선다 — 세션은 산다", tools=[["Bash", 0]])
    assert (r["w"], r["rest"], r["d"], r["shape"]) == ("멈추는 중", "Bash 42초", "Bash 가 끝나면 선다 — 세션은 산다", "prog")
    assert _judge(t=5, ok=5, sub="kill")["w"] == "끄는 중"


def test_ended_turn_with_subagents_is_waiting_even_when_the_registry_says_busy():
    """4.3 — 턴이 끝났고 하위 작업이 남았다(등록부가 busy 여도). 시간은 턴이 끝난 때부터이고 턴 시간은 안 붙는다. 본 세션이 60초 안에
    움직였어도 하위 작업이다."""
    r = _judge(t=110, ok=110, turn=0, ended=100, sig=100, subs=dict(n=2, sig=108, tool=None))
    assert (r["w"], r["rest"], r["ds"], r["shape"]) == ("작업 중", "하위 작업 10초", "하위 작업 10초", "prog")
    assert r["ph"] == "보내면 바로 읽는다"                                         # 판단 12


def test_new_turn_after_an_ended_one_is_not_quiet_before_its_first_row():
    """한 시간 쉰 세션에 글을 보내면 등록부가 먼저 busy 가 되고 첫 줄은 조금 뒤에 쓰인다 — 그 사이 「조용함 1시간」이 서면 안 된다.
    앞 턴의 끝보다 늦게 시작한 턴은 새 턴이라 남은 하위 작업을 기다리는 것도 아니다."""
    r = _judge(t=3605, ok=3605, sig=0, ended=0, turn=3600)
    assert (r["w"], r["rest"], r["shape"]) == ("작업 중", "5초", "prog")
    assert _judge(t=3605, ok=3605, sig=0, ended=0, turn=3600, subs=dict(n=1, sig=3600, tool=None))["rest"] == "5초"


def test_unknown_times_never_claim_progress_or_silence():
    """기록도 턴 시작도 없는 busy(`row` null) — 살아 있다는 답만 안다. 도구 시작 시각을 모르면 마지막 줄로 잰다."""
    r = _judge(t=900, ok=900, sig=None, turn=None)
    assert (r["w"], r["rest"], r["ds"], r["shape"], r["move"], r["beat"]) == ("작업 중", "", "", "alive", False, True)
    r = _judge(t=90, ok=90, sig=20, turn=None, tools=[["Bash", None]])
    assert (r["rest"], r["ds"], r["shape"]) == ("Bash 1분 10초", "1분 10초", "alive")


def test_motion_lease_ends_at_the_first_of_signal_and_answer():
    """`left` — 신호가 더 안 오면 움직임이 저절로 서는 때. 응답을 받은 때(`ok`)로는 안 바뀐다 — 304 마다 움직임을 고쳐 걸면 스타일을
    다시 계산한다(독립 확인 1회차). 응답 25초는 `late` 가 움직임을 내린다."""
    assert _judge(t=10, ok=10, sig=0)["left"] == 50000
    assert _judge(t=50, ok=50, sig=0)["left"] == 10000
    assert _judge(t=30, ok=10, sig=0)["left"] == _judge(t=30, ok=30, sig=0)["left"] == 30000
    assert _judge(t=36, ok=10, sig=8)["left"] == 0


def test_still_freezes_at_the_last_confirmed_moment():
    got = _node(_HEAD + r"""var S = function(o){ return B.still(facts(o)) / 1000; };
      console.log(JSON.stringify([S({t: 34, ok: 10}), S({t: 35, ok: 10}), S({t: 39, ok: 10}), S({t: 99, ok: 10, back: 3, backT: 12}),
        S({t: 99, ok: 98, lost: true, lostT: 13})]));""")
    assert got == [34, 35, 35, 12, 13]


def test_skew_keeps_the_smaller_gap_until_the_clock_is_reset():
    """전송 시간은 차이를 늘리기만 한다 — 큰 값을 따르면 초가 뒤로 간다. 2초 넘게 벌어지면 시계가 고쳐진 것이다."""
    got = _node(_HEAD + r"""var a = B.skew(null, 30500, 500), b = B.skew(a, 41900, 11000), c = B.skew(b, 50100, 20200), d = B.skew(c, 60000, 60010);
      console.log(JSON.stringify([a, b, c, d]));""")
    assert got == [30000, 30000, 29900, -10]


def test_dot_classes():
    got = _node(_HEAD + r"""console.log(JSON.stringify([
      B.mkCls(J({t: 5, ok: 5})), B.mkCls(J({t: 5, ok: 5}), true), B.mkCls(J({t: 211, ok: 211, tools: [['Bash', 0]]}), true),
      B.mkCls(J({t: 74, ok: 74}), true), B.mkCls(J({kind: 'card'})), B.mkCls(J({kind: 'idle'})), B.mkCls(J({kind: 'none'}))]));""")
    assert got == ["mk ok", "mk ok ring", "mk ok", "mk ink open", "mk warn", "mk", "mk no"]
