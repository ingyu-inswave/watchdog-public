"""talkpair_view — 흐름 줄의 이음과 흐름 끝의 짝 그리기, 도장(이슈 #20883 Task 3, 계획 2절·2.1절). 시각은 지금 기준 상대값이다."""
import datetime
import re

import pytest

import defaults
import sessionacts
import sessionchat
import talk_data as tk
import talkpair
import talkpair_view
import talkview
import tracker
import transcript
import transcript_data as td
import ui
from test_talkpair_last import A, B, C, LONG, conn, end, mine, say, t  # noqa: F401 — conn·t 는 고정값(fixture)

WAITING = "네, 시험이 끝나기를 기다립니다."
CARD = sessionacts.card_text([{"question": "어느 쪽"}], {"어느 쪽": "가"})


def draw(t, registry="live", **kw):
    registry = t.reg() if registry == "live" else registry
    code, h = talkview.render_flow(t.conn, t.iid, sid="", token="t", agents={}, registry=registry, **kw)
    return h if code == 200 else code


def line(h, key):
    """열쇠가 그것인 흐름 줄 하나 — 다음 줄 앞까지."""
    log = h[h.index('class="sc-log"'):h.index('class="tk-pairx"')]
    got = log[log.index(f'data-k="{key}"'):]
    return re.split(r'<div class="[^"]*" data-k="', got)[0]


def box_of(h):
    return h[h.index('<div class="tk-pairx"'):]


def attr(h, name):
    m = re.search(rf'\b{name}="([^"]*)"', h)
    return m and m[1]


def asked(t, *, between=True):
    """A 를 묻고 답 u2 를 받은 대화 — `between` 이면 답 앞에 다른 세션 글이 있다."""
    t.send(A, 10, "어느 쪽이 <b>낫나</b>")
    t.write(mine(A, 11), *([say("먼저 본다", 12, "u1")] if between else []), say(LONG, 20, "u2"), end(21))


# ── 흐름 줄의 이음 ────────────────────────────────────────────────────────────

def test_answer_line_and_bubble_point_at_each_other(t):
    asked(t)
    h = draw(t)
    ans, bubble = line(h, "u2"), line(h, f"m:{A}")
    assert attr(ans, "data-ans") == A
    ref = re.search(r'<button type="button" class="ap-ref" data-ap="ask" data-mid="(\w+)" title="내 글로" aria-label="([^"]*)"><span>([^<]*)</span></button>', ans)
    assert ref.groups() == (A, "이 답의 내 글: 어느 쪽이 &lt;b&gt;낫나&lt;/b&gt; — 내 글로", "어느 쪽이 &lt;b&gt;낫나&lt;/b&gt;")
    assert ans.index("ap-ref") < ans.index('class="md"')
    assert re.search(rf'<div class="sa-line ok">답함 [^<]+ · <button type="button" class="ap-see" data-ap="ans" data-mid="{A}" title="이 글의 답으로">답 보기</button></div>',
                     bubble)
    assert h.count("data-ans=") == 1


def test_nothing_between_only_marks_the_answer(t):
    asked(t, between=False)
    h = draw(t)
    assert attr(line(h, "u2"), "data-ans") == A
    assert "ap-ref" not in h and "ap-see" not in h


def test_every_group_is_joined_and_a_group_shares_one_answer(t):
    asked(t)
    t.send(B, 30, "둘")
    t.send(C, 31, "셋")
    t.write(mine(B, 31), mine(C, 32), say("본다", 33, "u3"), say(LONG, 40, "u4"), end(41))
    h = draw(t)
    assert [attr(line(h, k), "data-ans") for k in ("u1", "u2", "u3", "u4")] == [None, A, None, f"{B} {C}"]
    assert attr(line(h, "u4"), "data-mid") == B                    # 내 글 한 줄은 그 묶음의 첫 글이다
    assert [f'data-ap="ans" data-mid="{m}"' in line(h, f"m:{m}") for m in (A, B, C)] == [True] * 3


def test_maybe_shows_no_words_above_the_answer(t):
    t.send(A, 10)
    t.write(mine(A, 11), say("본다", 12, "u1"), say(WAITING, 20, "u2"), end(21), td.note_turn("n1", tk.z(30)), say(LONG, 31, "u3"), end(32))
    h = draw(t)
    assert t.last()["st"] == "maybe"
    assert attr(line(h, "u3"), "data-ans") == A and "ap-ref" not in h
    assert 'data-ap="ans"' in line(h, f"m:{A}")


def test_line_is_replaced_when_the_answer_is_joined_later(t):
    """답으로 이어지는 것은 턴이 끝난 뒤다 — 글은 그대로여도 지문이 갈려야 화면이 줄을 바꾼다."""
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG, 20, "u2"))
    before = line(draw(t), "u2")
    t.write(end(21))
    after = line(draw(t), "u2")
    assert "data-ans" not in before and attr(after, "data-ans") == A
    assert attr(before, "data-h") != attr(after, "data-h")
    assert before.split(">", 1)[1] == after.split(">", 1)[1]


def test_words_of_others_are_not_joined(t):
    """거둔 글은 흐름에 없고 답을 기다리지도 않는다 — 짝·목록과 같은 고르기다."""
    asked(t)
    t.conn.execute("UPDATE issue_session_chat SET fate='drop' WHERE mid=?", (A,))
    t.conn.commit()
    assert "data-ans" not in draw(t) and t.last() is None


def test_picture_only_and_swapped_words_have_a_name(t):
    fid = tracker.add_file(t.conn, t.iid, "a.txt", 3)
    asked(t)
    t.conn.execute("UPDATE issue_session_chat SET text='', fids=? WHERE mid=?", (str(fid), A))
    t.conn.commit()
    assert "<span>파일 1개만 보냄</span></button>" in line(draw(t), "u2")
    t.conn.execute("UPDATE issue_session_chat SET text=?, fids='' WHERE mid=?", ("「앞의 글」 대신 이 글을 따른다.\n\n새 글", A))
    t.conn.commit()
    h = draw(t)
    assert "<span>새 글</span></button>" in line(h, "u2") and '<span class="ap-q"><span>새 글</span></span>' in box_of(h)


def test_info_face_has_no_joins(t):
    asked(t)
    rows = t.rows
    chats = [dict(r) for r in tracker.talk_chats(t.conn, t.iid, t.sid)]
    lines, _keys = sessionchat.render_log(rows, chats, transcript.ladders(rows, chats, alive=True), iid=t.iid, files={}, alive=True)
    assert "data-ans" not in "".join(lines) and "data-ap" not in "".join(lines)


def test_turns_are_not_parsed_again_for_the_joins(t, monkeypatch):
    """이음은 그리기가 지은 턴에서 잇는다 — 기록을 다시 가르는 것은 흐름 끝의 짝 몫 한 번뿐이다(값이 그대로면 그것도 메모리에서)."""
    asked(t)
    draw(t)                                                       # 짝 몫의 메모리를 채운다
    n, links = [], []
    real, link = transcript.turns, talkpair.link
    monkeypatch.setattr(transcript, "turns", lambda rows: n.append(1) or real(rows))
    monkeypatch.setattr(sessionchat, "_turns", lambda rows, f=sessionchat._turns: links.append("turns") or f(rows))
    monkeypatch.setattr(talkpair, "link", lambda *a, **k: links.append("link") or link(*a, **k))
    joins = talkpair.Joiner(t.conn, t.iid).join
    before = len(n)
    assert [x[1] for x in joins([tn for tn in real(t.rows)], sid=t.sid, path=t.path, reg=t.reg()[0])] == [[A]]
    assert len(n) == before
    links.clear()
    draw(t)
    assert links == ["turns", "link"]


# ── 질문 카드의 답 ────────────────────────────────────────────────────────────

def test_card_answer_is_not_my_word_anywhere(t):
    """마감 뒤 새 글로 간 카드 답은 앞 글의 묶음을 닫지 않는다 — 흐름, 목록, 흐름 끝의 짝이 같은 답을 댄다."""
    t.send(A, 10, "어느 쪽이 낫나")
    t.write(mine(A, 11), say(WAITING, 12, "u1"), end(13))
    t.send(B, 20, CARD)
    t.write(td.note_turn("n1", tk.z(19)), mine(B, 21), say(LONG, 30, "u2"), end(31))
    got, h = t.last(), draw(t)
    assert (got["mids"], got["st"], got["akey"]) == ([A], "maybe", "u2")
    assert t.items()[A]["a"]["key"] == got["key"] and "a" not in t.items()[B]
    assert attr(line(h, "u2"), "data-ans") == A and attr(box_of(h), "data-key") == "maybe:u2"
    assert "ap-see" not in line(h, f"m:{B}")


@pytest.mark.parametrize("text,via", [(sessionchat.WAKE_HEADS[0] + " — 이어서 일한다", ""), ("앞 글은 빼라", "drop")])
def test_console_words_do_not_close_my_question(t, text, via):
    """한도 깨우기 글과 「이 글은 빼라」는 내 물음이 아니다 — 그 뒤에 온 답도 앞 물음의 답이다."""
    t.send(A, 10, "어느 쪽이 낫나")
    t.write(mine(A, 11))
    t.send(B, 20, text)
    t.conn.execute("UPDATE issue_session_chat SET via=? WHERE mid=?", (via, B))
    t.conn.commit()
    t.write(end(19), mine(B, 21), say(LONG, 30, "u2"), end(31))
    got = t.last()
    assert (got["mids"], got["st"], got["akey"]) == ([A], "ans", "u2")
    assert attr(line(draw(t), "u2"), "data-ans") == A


# ── 짝의 마크업 ───────────────────────────────────────────────────────────────

NOW = tk.T0 + 600


def pair(st="ans", **kw):
    has = st not in ("wait", "none")
    return {"mids": [A], "texts": ["어느 쪽이 낫나"], "asked": tk.loc(10), "st": st, "key": f"{st}:{'u2' if has else ''}", "akey": "u2" if has else "",
            "at": tk.loc(20) if has else "", "lead": "앞부분" if has else "", "more": has, "html": '<div class="md"><p>전문</p></div>' if has else "",
            "held": None, "after": 0, "between": False, "seen": False, "older": 0, **kw}


def box(p, ndec=0, now=NOW):
    return talkpair_view.box(p, ndec=ndec, now=now)


def acts(h):
    return re.findall(r'data-ap="(\w+)"', h)


def words(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", h))).strip()


def test_no_pair_is_an_empty_hidden_box():
    assert box(None) == '<div class="tk-pairx" hidden></div>'


def test_box_carries_the_facts_and_one_keyed_child():
    h = box(pair(mids=[A, B], texts=["하나", "둘"], seen=True))
    head = h[:h.index(">") + 1]
    assert head == (f'<div class="tk-pairx" hidden data-st="ans" data-key="ans:u2" data-mids="{A} {B}" data-seen="1" '
                    f'data-asked="{tk.ms(10)}" data-at="{tk.ms(20)}">')
    assert re.match(rf'<section class="ap" data-k="ap:{B}" data-h="[0-9a-f]{{10}}" data-open="false" aria-label="내 글과 답">', h[len(head):])
    assert h.count("data-k=") == 1 and h.endswith("</section></div>")
    assert 'data-at=""' in box(pair("wait"))


@pytest.mark.parametrize("st,acts_,text", [
    ("wait", ["place", "close"], "답 기다리는 중"),
    ("hold", ["place", "close"], "일을 이어 가는 중 · {at} 에 한 말"),
    ("short", ["place", "close"], "짧은 답 {at}"),
    ("none", ["place", "close", "again"], "답 없이 멈춤"),
    ("ans", ["toggle", "close", "open", "fold", "place"], "답함 {at} · 그 뒤 글 3개 답 모두 보기"),
    ("maybe", ["toggle", "close", "open", "fold", "place", "again"], "답일 수 있는 글 {at} · 그 뒤 글 3개 답 모두 보기"),
])
def test_each_state(st, acts_, text):
    h = box(pair(st, after=3))
    assert acts(h) == acts_
    got = words(h[h.index('<div class="ap-s">'):h.index('<div class="ap-s">') + h[h.index('<div class="ap-s">'):].index("</div>")])
    assert got == text.format(at=tk.loc(20)[11:16])
    opens = st in ("ans", "maybe")
    assert ('<div class="ap-a">앞부분 …</div>' in h) is opens
    assert ('<div class="ap-full">' in h) is opens
    assert ('<div class="ap-full all">' in h) is (st in ("hold", "short"))
    assert talkpair_view.WORDS[st][0] in h


def test_dots_only_when_there_is_more():
    assert '<div class="ap-a">앞부분</div>' in box(pair(more=False)) and 'data-ap="open"' in box(pair(more=False))


def test_opened_foot_is_fold_then_place():
    h = box(pair())
    assert h.endswith(
        '<div class="ap-f ap-on"><button type="button" class="ap-on" data-ap="fold">접기</button>'
        '<button type="button" class="ap-on" data-ap="place">대화 속 자리로</button></div></section></div>')
    assert '<div class="ap-f">' in box(pair(older=2)) and ">앞의 안 본 답 2개</button>" in box(pair(older=2))
    assert 'class="ap-f' not in re.sub(r"ap-full", "", box(pair("hold")))


def test_ask_again_only_fills_the_box():
    h = box(pair("none", texts=['"하나"', "둘\n셋"], mids=[A, B]))
    m = re.search(r'<button type="button" data-ap="again" title="글 칸에 담는다 — 보내지는 않는다" data-fill="([^"]*)">다시 묻기</button>', h)
    assert m[1] == "아까 물은 것에 답을 못 받았다: &quot;하나&quot;\n둘\n셋"


def test_maybe_keeps_the_earlier_words_above():
    h = box(pair("maybe", held={"at": tk.loc(15), "text": "네, <그렇게> 했다"}))
    assert f'<p class="ap-held">{tk.loc(15)[11:16]} 에 한 말: 네, &lt;그렇게&gt; 했다</p><div class="ap-a">' in h


def test_open_decisions_line_only_while_waiting():
    for st in talkpair_view.WORDS:
        h = box(pair(st), ndec=2)
        assert ('<a class="ap-dec" href="#dec" data-dec="">답할 결정이 2건 있다</a>' in h) is (st in ("wait", "hold")), st
    assert "ap-dec" not in box(pair("wait")) and "tk-dec" not in box(pair("wait"), ndec=1)      # 띠로 읽히면 카드 스크립트가 숨긴다


def test_date_stands_when_not_today():
    day = datetime.datetime.fromtimestamp(NOW) + datetime.timedelta(days=1)
    at = tk.loc(20)
    assert f"답함</b></span> {at[5:10]} {at[11:16]}" in box(pair(), now=day.timestamp())
    assert f"답함</b></span> {at[11:16]}" in box(pair())


def test_many_words_show_the_last_two():
    h = box(pair(mids=[A, B, C], texts=["하나", "둘", "<셋>"]))
    assert '<span class="ap-q many"><span>둘</span><span>&lt;셋&gt;</span><span class="ap-qn">앞의 내 글 1개도 함께</span></span>' in h


def test_fingerprint_moves_with_words_not_with_seen_or_time():
    base = attr(box(pair("wait")), "data-h")
    assert attr(box(pair("wait", seen=True)), "data-h") == base and attr(box(pair("wait"), now=NOW + 60), "data-h") == base
    assert attr(box(pair("wait"), ndec=1), "data-h") != base and attr(box(pair("wait", older=1)), "data-h") != base


# ── 조각과 도장 ───────────────────────────────────────────────────────────────

def test_flow_ends_with_the_pair_and_reading_writes_nothing(t):
    asked(t)
    n = t.conn.total_changes
    h = draw(t)
    assert t.conn.total_changes == n
    assert re.search(r'</div><div class="tk-pairx" hidden data-st="ans" ', h) and h.index('class="sc-log"') < h.index('class="tk-pairx"')
    assert attr(box_of(h), "data-seen") == "0"
    t.seen(A, "ans:u2")
    assert attr(box_of(draw(t)), "data-seen") == "1" and 'class="ap"' in box_of(draw(t))      # 본 것도 그린다 — 세울지는 화면이 정한다


def test_wait_counts_open_decisions(t):
    t.send(A, 10)
    t.write(mine(A, 11), say("본다", 12, "u1"))
    assert "ap-dec" not in draw(t)
    tracker.add_decision(t.conn, t.iid, title="어느 쪽", body="", options=["가", "나"])
    assert ">답할 결정이 1건 있다</a>" in box_of(draw(t))


def test_code_in_the_answer_is_drawn_like_the_flow(t):
    t.send(A, 10)
    t.write(mine(A, 11), say(LONG + "\n\n```python\nx = 1\n```", 20, "u2"), end(21))
    h = draw(t)
    block = re.search(r'<div class="md">.*?</div><time', line(h, "u2"), re.S)[0][:-len("</div><time")]
    assert block in box_of(h)


@pytest.fixture(params=[False, True], ids=["대화", "창"])
def secwin(request, monkeypatch):
    monkeypatch.setattr(ui, "secwin_on", lambda: request.param)
    return request.param


def test_stamp_moves_with_seen_and_settings(t, secwin, monkeypatch):
    asked(t)
    monkeypatch.setattr(tracker, "_now", lambda: tk.loc(50))       # 같은 초에 두 번 바뀐다
    stamps = [attr(draw(t), "data-stamp")]
    assert draw(t, stamp_in=stamps[0]) == 304

    def step(do):
        do()
        stamps.append(attr(draw(t), "data-stamp"))
    step(lambda: t.seen(A, "wait:"))
    step(lambda: t.seen(A, "ans:u2"))
    step(lambda: defaults.put(t.conn, "talk.pair", "off"))
    step(lambda: defaults.put(t.conn, "talk.pair_short", "0"))
    assert len(set(stamps)) == len(stamps)


def test_secretary_window_carries_the_pair_and_stays_still_for_tools(t, monkeypatch):
    """조수 창도 짝을 싣는다. 도구 줄만 늘면 도장이 그대로여야 기다리는 요청이 안 깬다."""
    monkeypatch.setattr(ui, "secwin_on", lambda: True)
    calls = []
    real = talkpair.last
    monkeypatch.setattr(talkpair, "last", lambda *a, **k: calls.append(1) or real(*a, **k))
    t.send(A, 10)
    t.write(mine(A, 11), say("본다", 12, "u1"))
    h = draw(t)
    assert attr(box_of(h), "data-st") == "wait" and len(calls) == 1      # 도장이 지은 짝을 다시 짓지 않는다
    t.write(td.tool_use("Bash", "t1", {"command": "ls"}, ts=tk.z(13)))
    assert draw(t, stamp_in=attr(h, "data-stamp")) == 304
    t.write(say(LONG, 20, "u2"), end(21))
    assert attr(box_of(draw(t, stamp_in=attr(h, "data-stamp"))), "data-key") == "ans:u2"


# ── 꼴 ────────────────────────────────────────────────────────────────────

def test_css_uses_tokens_only():
    css = ui.TALK_CSS[ui.TALK_CSS.index("내 글과 답(이슈 #20883)"):]
    css = css[css.index("*/") + 2:]
    assert ".ap-go" in css and not re.search(r"#[0-9a-fA-F]{3,8}\b(?![^{]*\{)", css) and "rgb" not in css
