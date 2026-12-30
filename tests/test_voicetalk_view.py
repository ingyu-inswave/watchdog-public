"""음성 대화의 서버 몫(이슈 #20349) — 대화 면의 입구·그릇, 뿌리의 설정 셋, 흐름 조각의 `data-said`·`data-said-at`·`data-decsay`.
브라우저 고리(`web/talkvoice.js`)는 `test_talkvoice_js.py`, 음성 메시지 화면은 `test_chatstt_view.py`."""
import datetime as dt
import html
import json
import re

import pytest

import chatstt
import defaults
import decisions
import sessionchat_data as sd
import talkdrawer
import talkview
import tracker
import transcript_data as td
import ui
from test_chatstt import Stt, _kst, env  # noqa: F401 — `env`·`_kst` 는 픽스처다

# 음성 대화의 흔적 — 받아쓰기를 못 하는 관제소의 마크업에는 하나도 없어야 한다
TRACES = ("vtalk", "tk-vloop", "tk-vintro", "data-vread", "data-vrate", "data-vlisten", "data-said", "data-decsay")


def _markup(page):
    return re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S)


@pytest.fixture
def stt(monkeypatch):
    monkeypatch.setattr(chatstt, "door", Stt)


@pytest.fixture
def page(conn, env, monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))

    def draw(door):
        monkeypatch.setattr(chatstt, "door", lambda: door)
        code, body = talkview.render_page("tok", env.iid, agents=sd.live(), registry=[sd.reg()])
        assert code == 200
        return body
    return draw


def _flow(conn, iid, **kw):
    kw.setdefault("sid", "")
    kw.setdefault("token", "t")
    kw.setdefault("agents", sd.live())
    kw.setdefault("registry", [sd.reg()])
    code, h = talkview.render_flow(conn, iid, **kw)
    assert code == 200
    return h


def _root(frag, name):
    """조각 뿌리 태그의 속성 값(풀어 쓴 글). 없으면 None."""
    m = re.search(rf' {name}="([^"]*)"', frag[:frag.index(">")])
    return html.unescape(m.group(1)) if m else None


def _says(frag):
    return re.findall(r'class="ln say[^"]*" data-k="([^"]*)"', frag)


def _ms(sec):
    return int(dt.datetime(2026, 9, 30, 2, 20, sec, tzinfo=dt.timezone.utc).timestamp() * 1000)


def _write(tmp_path, monkeypatch, rows):
    sd.rows_file(tmp_path, monkeypatch, rows)


def _done(uid="", sec=2):
    return td.turn_end(ts=td.T(sec), uuid=uid)


def _say(text, sec, uid):
    return dict(td.answer(text, ts=td.T(sec)), uuid=uid)


def _ask(pid, sec, text="해 줘"):
    return td.turn_user(text, pid, ts=td.T(sec), uuid="u" + pid)


# ── 입구·그릇 ────────────────────────────────────────────────────────────────

def test_page_has_the_loop_entries_and_containers(page):
    body = page(Stt())
    m = _markup(body)
    assert f'data-d="vtalk" data-act="vtalk">{ui.icon("record_voice_over")}<span>음성 대화</span>' in m
    assert m.index('data-d="voice"') < m.index('data-d="vtalk"')
    row = re.search(r'<button type="button" class="tk-mi tk-mgd" role="menuitem" data-act="vtalk">.*?</button>', m).group(0)
    assert "음성 대화" in row and "<kbd>Alt+Shift+V</kbd>" in row
    assert m.index('<div class="tk-vrec"') < m.index('<div class="tk-vintro" role="dialog" aria-label="음성 대화 — 처음 한 번" hidden>') < m.index(
        '<div class="tk-vloop" role="group" aria-label="음성 대화" tabindex="-1" hidden></div>') < m.index('class="sc-form"')
    intro = m[m.index('class="tk-vintro"'):m.index('class="tk-vloop"')]
    assert intro.count("<li") == 3 and "2초" in intro and "화면" in intro
    assert re.search(r'<button type="button" class="btn ghost" data-vl="close">닫기</button>\s*'
                     r'<button type="button" class="btn pri" data-vl="go">시작</button>', intro)
    assert body.index(ui.TALKREC_JS) < body.index(ui.TALKVOICE_JS)
    assert "타워" not in intro


def test_drawer_order_keeps_vtalk_right_after_voice():
    assert talkdrawer.TILES[talkdrawer.TILES.index("voice") + 1] == "vtalk"


@pytest.mark.parametrize("door", [None, Stt(up=False)], ids=["제공자 없음", "지금 못 받음"])
def test_page_and_flow_have_no_trace_without_a_provider(conn, env, page, door):
    body = page(door)
    m = _markup(body)
    assert [t for t in TRACES if t in m] == [] and ui.TALKVOICE_JS not in body
    assert "Alt+Shift+V" not in m
    frag = _flow(conn, env.iid)
    assert [t for t in TRACES if t in frag] == []


# ── 설정 셋 ──────────────────────────────────────────────────────────────────

def test_root_carries_the_factory_voice_prefs(page):
    m = _markup(page(Stt()))
    assert 'data-vread="brief" data-vrate="1.0" data-vlisten="tap" ' in m


def test_root_carries_the_saved_voice_prefs(conn, page):
    for key, value in (("talk.voice_read", "all"), ("talk.voice_rate", "1.25"), ("talk.voice_listen", "auto")):
        tracker.setting_set(conn, key, value)
    conn.commit()
    assert 'data-vread="all" data-vrate="1.25" data-vlisten="auto" ' in _markup(page(Stt()))


@pytest.mark.parametrize("key,options,factory", [
    ("talk.voice_read", ["brief", "all"], "brief"),
    ("talk.voice_rate", ["0.8", "1.0", "1.25", "1.5"], "1.0"),
    ("talk.voice_listen", ["tap", "auto"], "tap")])
def test_voice_specs(key, options, factory):
    s = defaults.spec(key)
    assert (s.group, s.scope, s.default) == ("voice", "person", factory) and [v for v, _n in s.options] == options


# ── data-said ────────────────────────────────────────────────────────────────

def test_running_turn_text_is_not_said(conn, env, stt, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, [_ask("p1", 0), _say("아직 하는 중", 1, "s1")])
    frag = _flow(conn, env.iid)
    assert _says(frag) == ["s1"] and _root(frag, "data-said") == "" and _root(frag, "data-said-at") == ""


def test_finished_turn_gives_the_key_of_its_last_say_line(conn, env, stt, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, [_ask("p1", 0), _say("먼저", 1, "s1"), _say("끝에", 2, "s2"), _done("e1", 3)])
    frag = _flow(conn, env.iid)
    assert _says(frag) == ["s1", "s2"]
    assert _root(frag, "data-said") == "s2" and _root(frag, "data-said-at") == str(_ms(3))


def test_the_running_turn_after_a_finished_one_keeps_the_older_answer(conn, env, stt, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, [_ask("p1", 0), _say("앞 답", 1, "s1"), _done("e1", 2),
                                   _ask("p2", 3, "하나 더"), _say("도는 중", 4, "s2")])
    frag = _flow(conn, env.iid)
    assert _says(frag) == ["s1", "s2"]
    assert _root(frag, "data-said") == "s1" and _root(frag, "data-said-at") == str(_ms(2))


def test_the_key_is_the_one_the_line_was_drawn_with_when_uuids_repeat(conn, env, stt, tmp_path, monkeypatch):
    """한 메시지의 글 둘은 uuid 가 같아 둘째 줄 열쇠에 `~2` 가 붙는다 — 열쇠를 따로 지으면 어긋난다."""
    two = dict(td.answer("첫", ts=td.T(1)), uuid="s1")
    two["message"]["content"].append({"type": "text", "text": "둘째"})
    _write(tmp_path, monkeypatch, [_ask("p1", 0), two, _done("e1", 2)])
    frag = _flow(conn, env.iid)
    assert _says(frag) == ["s1", "s1~2"] and _root(frag, "data-said") == "s1~2"


@pytest.mark.parametrize("stop", ["interrupt", "superseded"])
def test_a_turn_that_ended_without_words_still_tells_when(conn, env, stt, tmp_path, monkeypatch, stop):
    rows = [_ask("p1", 0), _say("앞 답", 1, "s1"), _done("e1", 2), _ask("p2", 3, "그만할 일")]
    if stop == "interrupt":
        rows.append(td.user("[Request interrupted by user]", ts=td.T(4)))
        at = _ms(4)
    else:                                              # 끝 행 없이 다음 프롬프트가 열렸다 — 끊긴 턴은 끝난 턴이다
        rows = [dict(rows[0], promptId="a"), rows[1], _ask("p3", 3, "그만할 일"), dict(_ask("p4", 5, "다음"), promptId="b")]
        rows[2]["promptId"] = "a2"
        at = _ms(3)
    _write(tmp_path, monkeypatch, rows)
    frag = _flow(conn, env.iid)
    assert _root(frag, "data-said") == "" and _root(frag, "data-said-at") == str(at)


def test_a_say_line_outside_the_window_is_not_named(conn, env, stt, tmp_path, monkeypatch):
    _write(tmp_path, monkeypatch, [_ask("p1", 0), _say("답", 1, "s1"), _done("e1", 2)])
    real = talkview.render_items

    def cut(iid, f, **kw):                             # 흐름 줄이 실리지 않은 조각 — 열쇠는 비고 끝난 때는 남는다
        return [x for x in real(iid, f, **kw) if 'class="ln say' not in x]
    monkeypatch.setattr(talkview, "render_items", cut)
    frag = _flow(conn, env.iid)
    assert _root(frag, "data-said") == "" and _root(frag, "data-said-at") == str(_ms(2))


def test_compact_window_says_the_same_and_its_stamp_moves_when_the_turn_ends(conn, env, stt, tmp_path, monkeypatch):
    monkeypatch.setattr(ui, "secwin_on", lambda: True)
    rows = [_ask("p1", 0), _say("답", 1, "s1")]
    _write(tmp_path, monkeypatch, rows)
    first = _flow(conn, env.iid)
    assert _root(first, "data-said") == ""
    _write(tmp_path, monkeypatch, rows + [_done("e1", 2)])
    frag = _flow(conn, env.iid, stamp_in=_root(first, "data-stamp"))
    assert _says(frag) == ["s1"] and _root(frag, "data-said") == "s1" and _root(frag, "data-said-at") == str(_ms(2))


# ── data-decsay ──────────────────────────────────────────────────────────────

def _decide(conn, iid, title, options, state="open"):
    seq = conn.execute("SELECT COUNT(*) FROM issue_decision").fetchone()[0] + 1
    did = conn.execute("INSERT INTO issue_decision (issue_id, seq, title, options, state, created) VALUES (?,?,?,?,?,?)",
                       (iid, seq, title, json.dumps(options, ensure_ascii=False), state, "2026-09-30T11:00:00")).lastrowid
    conn.commit()
    return did


def _decsay(conn, iid):
    got = _root(_flow(conn, iid), "data-decsay")
    return json.loads(got) if got else got


def test_no_open_decision_is_empty(conn, env, stt):
    assert _decsay(conn, env.iid) == ""
    _decide(conn, env.iid, "답한 물음", ["예 (권장)"], state="answered")
    assert _decsay(conn, env.iid) == ""


def test_one_open_decision_names_the_recommended_head(conn, env, stt):
    _decide(conn, env.iid, '"따옴표" <물음>', ["아니오 — 그대로", "이대로 승인 — 합격선을 적는다 (권장, 담았다)"])
    assert _decsay(conn, env.iid) == {"n": 1, "q": '"따옴표" <물음>', "r": "이대로 승인"}


def test_several_open_decisions_speak_of_the_newest(conn, env, stt):
    _decide(conn, env.iid, "옛 물음", ["가 (권장)", "나"])
    _decide(conn, env.iid, "새 물음", ["다", "라"])
    assert _decsay(conn, env.iid) == {"n": 2, "q": "새 물음", "r": ""}


def test_the_recommend_head_drops_the_mark_and_the_reason(conn, env, stt):
    _decide(conn, env.iid, "물음", ["되돌린다 (권장, 안 막힌다) — 세션이 확인한다"])
    assert _decsay(conn, env.iid)["r"] == "되돌린다"
