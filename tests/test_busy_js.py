"""web/busy.js 의 판정(이슈 #20026) — 순수 함수라 node 로 바로 부른다. 정본은 `specs/2026-12-07-busy-motion-mockups/decisions.md` 4절.

시안 `src/check.cjs` 의 판정 23건을 그대로 옮기고(시나리오는 초로 적고 부를 때 밀리초로 바꾼다), 시안에 없던 서버 신호의 꼴 — 턴이 끝난
채 busy, 새 턴의 첫 줄이 아직 없음, 시각을 모름 — 을 더한다.
"""
import json

import pytest

import ui
from test_sessionchat_js import _node

_HEAD = "var window = {};\n" + ui.BUSY_JS + ui.TALKBG_JS + r"""
var B = window.WDBusy;
/* 초로 적은 상황 → 밀리초. `sig` 는 시안의 이름이고 서버 신호로는 본 세션의 마지막 줄(`row`)이다 */
function ms(v){ return v === null || v === undefined ? v : Math.round(v * 1000); }
function facts(o){
  var s = Object.assign({t: 0, sig: 0, ok: 0, turn: 0, kind: 'busy', sub: '', ended: null, tools: [], subs: null, back: null}, o);
  ['t', 'ok', 'turn', 'ended', 'back', 'backT', 'lostT'].forEach(function(k){ s[k] = ms(s[k]); });
  s.row = ms(s.sig); delete s.sig;
  s.tools = s.tools.map(function(x){ return {id: x[2] || 'x', name: x[0], t0: ms(x[1])}; });
  if (s.subs) s.subs = {n: s.subs.n, sig: ms(s.subs.sig), tool: s.subs.tool ? {name: s.subs.tool[0], t0: ms(s.subs.tool[1])} : null};
  if (s.bg) {                          /* 도는 작업 [종류, 시작, 기다림] — 화면(`look`)처럼 요약을 `bgs` 로 넣는다 */
    s.bg = s.bg.map(function(x, i){ return {id: 'b' + i, kind: x[0], name: 'b' + i, t0: ms(x[1]), by: null, doing: '', wait: x.length > 2 ? ms(x[2]) : null}; });
    s.bgs = window.WDTalkBg.sum(s.bg);
  }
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


@pytest.mark.parametrize("what, o, shape, w, rest, ds", [
    ("하나 — 작업 시작부터 센다", dict(t=141, ok=141, ended=130, kind="shell", bg=[["shell", 10]]),
     "prog", "작업 중", "백그라운드 작업 2분 11초", "기다린 지 11초"),
    ("여럿", dict(t=163, ok=163, ended=100, kind="shell", bg=[["shell", 10], ["monitor", 20], ["agent", 30]],
                subs=dict(n=1, sig=160, tool=None)), "prog", "작업 중", "백그라운드 작업 3개", "기다린 지 1분 3초"),
    ("하위 작업만", dict(t=110, ok=110, ended=100, bg=[["agent", 10], ["agent", 20]], subs=dict(n=2, sig=108, tool=None)),
     "prog", "작업 중", "하위 작업 2개", "기다린 지 10초"),
    ("앞에서 부른 하위 작업", dict(t=90, ok=90, tools=[["Agent", 5]], bg=[["agent", 5]], subs=dict(n=1, sig=85, tool=None)),
     "prog", "작업 중", "하위 작업 1분 25초", "기다린 지 1분 30초"),
    ("여럿인 채 조용", dict(t=1970, ok=1970, ended=100, kind="shell", bg=[["shell", 10], ["shell", 20]]),
     "open", "조용함 31분 10초", "백그라운드 작업 2개", "기다린 지 31분 10초"),
    ("하나인 채 조용", dict(t=1970, ok=1970, ended=100, kind="shell", bg=[["shell", 10]]),
     "open", "조용함", "백그라운드 작업 32분 40초", "기다린 지 31분 10초"),
    # 조용한 시간은 하위 작업 기록의 마지막 줄부터, 기다린 시간은 턴 끝부터다
    ("하위 작업 여럿인 채 조용", dict(t=300, ok=300, ended=100, bg=[["agent", 10], ["agent", 20]], subs=dict(n=2, sig=200, tool=None)),
     "open", "조용함 1분 40초", "하위 작업 2개", "기다린 지 3분 20초"),
    ("턴 끝을 모른다", dict(t=141, ok=141, sig=None, turn=None, kind="shell", bg=[["shell", 10]]),
     "alive", "작업 중", "백그라운드 작업 2분 11초", ""),
])
def test_waiting_names_the_tasks_when_the_list_is_known(what, o, shape, w, rest, ds):
    """이슈 #20124 판단 2·8 — 하나면 그 작업이 돈 시간, 여럿이면 개수. 끝줄 글은 비고 단추(`bgw`)가 대신 선다."""
    r = _judge(**o)
    assert (r["shape"], " ".join(filter(None, (r["w"], r["wt"]))), r["rest"], r["ds"]) == (shape, w, rest, ds)
    assert (r["bgw"], r["d"], r["tail"]) == (True, "아래 작업이 끝나기를 기다리는 중", "")


def test_a_session_that_works_or_an_unknown_list_keeps_the_old_texts():
    """기다리는 때가 아니면 작업이 돌아도 그대로이고(판단 3), 목록이 비었거나 모르면 이름 없는 글이다(판단 18)."""
    works = [dict(t=62, ok=62, sig=20, tools=[["Bash", 20]]), dict(t=109, ok=109, sig=100), dict(t=180, ok=180, sig=106),
             dict(t=5, ok=5, kind="idle"), dict(t=40, ok=10, kind="shell")]
    waits = [dict(t=300, ok=300, kind="shell"), dict(t=190, ok=190, kind="shell", subs=dict(n=2, sig=185, tool=None))]
    for o, bg in [*((o, [["shell", 0]]) for o in works), *((o, []) for o in waits)]:
        old = _judge(**o)
        assert _judge(**o, bg=bg) == old
        assert old["bgw"] is False


def test_stopping_text_wins_over_the_waiting_text():
    """멈추는 중의 글은 언제 서는지를 말한다(#20026) — 작업 이름을 알아도 그 글이 선다."""
    r = _judge(t=20, ok=20, sub="stop", text="지금 글", tools=[["Agent", 5]], bg=[["agent", 5]], subs=dict(n=1, sig=18, tool=None))
    assert (r["w"], r["d"], r["rest"], r["bgw"]) == ("멈추는 중", "지금 글", "하위 작업 15초", True)


def test_agent_waiting_on_its_own_command_is_alive_for_1800_seconds():
    """판단 10 — 그 하위 작업의 턴 끝부터 센다(본 세션의 턴 끝이 아니다). 기다리지 않는 하위 작업은 지금처럼 60초다."""
    def shape(t, wait):
        return _judge(t=t, ok=t, ended=40, bg=[["agent", 10, wait]], subs=dict(n=1, sig=50, tool=None))["shape"]
    assert [shape(109, 50), shape(110, 50), shape(1849, 50), shape(1850, 50)] == ["prog", "alive", "alive", "open"]
    assert [shape(110, None), shape(1849, None)] == ["open", "open"]


def test_every_kind_has_its_shape_and_first_word():
    """4.7 표 — 지금 줄 종류 20개와 세션 없음."""
    kinds = ["loading", "busy", "shell", "waking", "relay", "card", "perm", "perm_term", "wait", "ask", "still", "held", "limit", "merge", "push", "peer", "idle", "gone",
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
        me("wait", "나를 기다림"), me("ask", "나를 기다림"), me("still", "막힘"), me("held", "나를 기다림"), me("limit", "계정 한도"),
        ["merge", "rest", "", "머지 기다림", False, "머지 기다림 · #7 · 컨텍스트 9%"],
        ["push", "rest", "", "push 기다림", False, "push 기다림 · #7 · 컨텍스트 9%"],
        ["peer", "rest", "", "세션 기다림", False, "세션 기다림 · #7 · 컨텍스트 9%"],
        ["idle", "rest", "", "쉬는 중", False, "쉬는 중 · #7 · 컨텍스트 9%"],
        ["gone", "rest", "", "종료됨", False, "종료됨 · #7 · 컨텍스트 9%"],
        ["unknown", "open", "", "상태 모름", False, "상태 모름 · #7"],
        ["new", "open", "", "상태 모름", False, "상태 모름 · #7"],
        ["none", "", "", "", False, "#7 · 컨텍스트 9%"],
    ]


def test_merge_wait_names_the_issue_it_waits_for():
    assert _judge(t=65, ok=65, kind="merge", ref="#20132")["w"] == "#20132 머지 기다림"
    assert _judge(t=65, ok=65, kind="peer", ref="#20682")["w"] == "#20682 세션 기다림"
    assert _judge(t=65, ok=65, kind="merge", ref="#20132", card=True)["kind"] == "card"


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
    assert _judge(t=110, ok=110, turn=0, ended=100, sig=100, subs=dict(n=2, sig=108, tool=None), hold=5)["ph"] == "보내면 5초 뒤 읽는다"   # 이슈 #20705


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


def test_turn_is_true_only_while_a_turn_runs():
    """이슈 #20111 판 3 시안 6절 첫 표 — 조수 대화의 보내기는 `o.turn` 일 때만 「보내는 때」 메뉴를 연다. 턴이 도는 중(조용함도 든다)이면
    참, 턴은 끝났고 하위 작업·백그라운드 셸만 돌면 거짓, 멈추는·끄는 중이면 거짓, 끊겼거나 쉬거나 모르면 거짓이다."""
    running = [_judge(t=5, ok=5)["turn"], _judge(t=120, ok=120)["turn"],              # 생각하는 중, 조용함(60초 넘음)
               _judge(t=30, ok=30, tools=[["Bash", 0]])["turn"]]
    ended = [_judge(t=90, ok=90, turn=10, ended=50, subs=dict(n=1, sig=85, tool=None))["turn"],
             _judge(t=30, ok=30, kind="shell")["turn"]]
    stopping = [_judge(t=5, ok=5, sub="stop")["turn"], _judge(t=5, ok=5, sub="kill")["turn"]]
    other = [_judge(t=40, ok=10, sig=8)["turn"], _judge(kind="idle")["turn"], _judge(kind="unknown")["turn"],
             _judge(kind="waking")["turn"], _judge(kind="perm")["turn"]]
    assert running == [True, True, True]
    assert ended == [False, False]
    assert stopping == [False, False]
    assert other == [False, False, False, False, False]


def test_force_relay_stage_words():
    """새 세션으로 넘어가기(이슈 #20300 판단 34) — 폰 부제는 단계 동안 「새 세션으로 넘기는 중」, 띄우기 실패 뒤 회색 「띄울 차례」.
    단계는 일하는 세션이 아니다(`work` 거짓) — 참이면 `nowSync` 가 서버가 그린 단계 글(「n회차를 끄는 중」)을 판정 글로 덮는다."""
    a, b = _node(_HEAD + "console.log(JSON.stringify([J({kind: 'frelay'}), J({kind: 'frelay_fail'})]));")
    assert (a["w"], a["tone"], a["shape"], a["work"], a["turn"]) == ("새 세션으로 넘기는 중", "ok", "alive", False, False)
    assert (b["w"], b["tone"], b["shape"], b["work"]) == ("띄울 차례", "", "rest", False)
    assert a["d"] == "" and b["d"] == ""        # 지금 줄 글은 서버 몫 — 판정은 덧글을 짓지 않는다


def test_limit_subtitle_reads_the_case_tail():
    """한도 판정이 실리면(`lim`, 서버 `sessionchat.limit_sig`) 폰 부제는 「계정 한도 · 00:00 깨움」(시안 나3) — 관제소 몫은 흐린 점,
    사람 몫은 호박. 한도로 끝난 세션(`gone`)도 「종료됨」이 아니라 같은 꼴이다(이슈 #20290)."""
    got = _node(_HEAD + r"""
      var L = [['limit', {w: '계정 한도', rest: '00:00 깨움', me: false}], ['gone', {w: '로그인 끊김', rest: '계정 바뀌면 깨움', me: false}],
               ['limit', {w: '계정 한도', rest: '00:00 풀림', me: true}]];
      console.log(JSON.stringify(L.map(function(x){ var r = J({t: 18, ok: 18, kind: x[0], lim: x[1]});
        return [r.shape, r.tone, B.subtitle(r, 7, '').filter(Boolean).join(' · ')]; })));""")
    assert got == [["rest", "", "계정 한도 · 00:00 깨움 · #7"], ["rest", "", "로그인 끊김 · 계정 바뀌면 깨움 · #7"],
                    ["me", "warn", "계정 한도 · 00:00 풀림 · #7"]]


# 이슈 #20467 캡처 — #2522 2회차가 17:15 에 턴을 끝내고 인계했는데(다음 회차는 계정 여유 대기) 하위 작업이 붙든 백그라운드 셸이 남아
# 등록부는 busy 였다. 상태 줄이 「조용함 — 아래 작업이 끝나기를 기다리는 중」을 띄워 사람이 끝난 세션에 글을 보냈다
_HANDED = dict(t=4000, ok=4000, turn=0, ended=2000, sig=2000, bg=[["agent", 10, 1000]], subs=dict(n=1, sig=1000, tool=None))


def test_ended_turn_with_a_held_next_round_says_ended_not_waiting():
    before = _judge(**_HANDED)
    assert (before["w"], before["d"], before["bgw"]) == ("조용함", "아래 작업이 끝나기를 기다리는 중", True)
    r = _judge(**_HANDED, held="계정 여유 기다림")
    assert (r["w"], r["rest"], r["d"], r["ds"]) == ("끝남", "다음 회차 보류: 계정 여유 기다림", "다음 회차 보류: 계정 여유 기다림",
                                                    "끝난 지 33분 20초")
    assert (r["held"], r["work"], r["bgw"], r["tail"], r["shape"], r["move"], r["turn"]) == (True, False, False, "", "rest", False, False)
    assert r["ph"] == "보내면 이 세션이 다시 깨어난다 — 다음 회차는 관제소가 띄운다"
    # 폰 부제도 같은 말이다
    assert _node(_HEAD + "console.log(JSON.stringify(B.subtitle(J(" + json.dumps({**_HANDED, "held": "계정 여유 기다림"})
                 + "), 2522, '컨텍스트 30%')));") == ["끝남", "다음 회차 보류: 계정 여유 기다림 · #2522", "컨텍스트 30%"]


@pytest.mark.parametrize("o", [dict(kind="shell", ended=2000), dict(kind="shell", ended=None), dict(kind="idle", ended=2000)])
def test_shell_and_idle_sessions_with_a_held_next_round_are_ended_too(o):
    assert _judge(t=4000, ok=4000, held="자리 기다림", **o)["w"] == "끝남"


def test_held_next_round_does_not_hide_a_running_turn_or_a_stop():
    """사람이 끝난 세션에 글을 보내 새 턴이 돌면 「작업 중」이고, 멈추는·끄는 중과 멈춤은 사람이 한 일이라 그 글이 이긴다."""
    assert _judge(**{**_HANDED, "turn": 3990}, held="계정 여유 기다림")["w"] == "작업 중"
    assert _judge(t=4000, ok=4000, turn=0, ended=None, sig=3990, held="계정 여유 기다림")["w"] == "작업 중"
    assert _judge(**_HANDED, held="계정 여유 기다림", sub="stop") == _judge(**_HANDED, sub="stop")
    assert _judge(t=4000, ok=4000, kind="idle", sub="stopped", held="계정 여유 기다림")["w"] == "쉬는 중"


def test_plain_chat_rests_with_the_server_word_and_names_the_folder():
    """일반 대화(이슈 #20544) — 쉬든 꺼졌든 서버가 준 낱말이고, 폰 부제는 번호 대신 폴더다."""
    for kind in ("idle", "gone"):
        assert _node(_HEAD + "var r = J(" + json.dumps({"t": 4000, "ok": 4000, "kind": kind, "word": "답을 마침"})
                     + "); console.log(JSON.stringify([r.w, r.shape, r.work, B.subtitle(r, 7, '', '관제소 폴더').filter(Boolean).join(' · ')]));"
                     ) == ["답을 마침", "rest", False, "답을 마침 · 관제소 폴더"]
