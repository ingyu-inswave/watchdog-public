"""음성 메시지 화면 조각(이슈 #20347) — 받아쓰는 말풍선의 상태 여섯과 약속한 속성, 재생 줄이 서는 세 자리, 대화 면의 입구·그릇,
서랍 차례. 서버 쪽 조작(`voice/edit` 등)은 `test_chatstt.py`."""
import datetime as dt
import re

import pytest

import chatsched
import chatsched_view
import chatstt
import chatstt_view as vv
import people
import sessionchat
import sessionchat_data as sd
import talkdrawer
import talkflow
import talkview
import tracker
import ui
import voicefile
from test_chatstt import SAID, Stt, _kst, _row, _voice, env  # noqa: F401 — `env`·`_kst` 는 픽스처다

ONCE = "0123456789abcdef"
NOW = dt.datetime(2026, 12, 29, 10, 0, 0)
TRACES = ('data-voice="', 'data-act="voice"', "tk-mic", "tk-vrule", "tk-verr", "tk-vrec", "tk-vpend")


def _r(state="stt", **kw):
    return dict({"id": 3, "issue_id": 7, "mid": "v1", "sid": "", "state": state, "stt_then": "send", "text": "", "reason": "",
                 "voice_dur": 37, "sound": True, "once": ONCE, "updated": "2026-12-29T09:59:00", "via": "",
                 "created": "2026-12-29T08:18:00", "fids": "", "due": ""}, **kw)


def _line(row, etas=None):
    (h,) = vv.lines(7, [row], keys=sessionchat._Keys(), now=NOW.timestamp(), etas=etas or {})
    return h


def _acts(h):
    return re.findall(r'data-vact="(\w+)"', h)


def _said(h):
    return re.search(r'<span class="vt">([^<]*)</span>', h).group(1)


def _attr(h, name):
    m = re.search(rf' {name}="([^"]*)"', h[:h.index(">")])
    return m and m.group(1)


def _markup(page):
    """`<script>`·`<style>` 을 뺀 마크업 — 셸의 스크립트와 CSS 는 음성이 안 될 때도 선택자 글자를 든다."""
    return re.sub(r"<(script|style)\b.*?</\1>", "", page, flags=re.S)


# ── 말풍선 상태 여섯 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("sec,said", [(1, "10초쯤"), (31, "40초쯤"), (50, "50초쯤"), (51, "1분쯤"), (60, "1분쯤"), (110, "2분쯤")])
def test_eta_text(sec, said):
    assert vv.eta_text(sec) == said


@pytest.mark.parametrize("then,said,acts", [
    ("send", "받아쓰는 중 · 예상 2분쯤 · 앱을 닫아도 보낸다", ["edit", "delete"]),
    ("edit", "받아쓰는 중 · 예상 2분쯤 · 다 되면 글 칸에 넣는다", ["delete"]),
])
def test_listening_bubble(then, said, acts):
    h = _line(_r(stt_then=then, sound=True), {3: 110})
    assert h.startswith('<div class="ln mine vm" data-k="m:v1" data-h="') and 'id="m-v1"' in h
    assert (_attr(h, "data-vm"), _attr(h, "data-st"), _attr(h, "data-then")) == ("3", "stt", then)
    assert (_attr(h, "data-once"), _attr(h, "data-eta")) == (ONCE, "110")
    assert _attr(h, "data-at") == str(int(dt.datetime(2026, 12, 29, 9, 59).timestamp() * 1000))
    assert _said(h) == said and _acts(h) == acts and ui.icon("progress_activity") in h and 'class="txt"' not in h
    assert f'<audio preload="none" src="{ui.base()}/issues/7/sessionchat/voice/3">' in h and ">0:37<" in h


def test_ready_text_waits_for_its_turn():
    h = _line(_r(text="<b> 받아쓴 글"), {3: 110})
    assert _said(h) == vv.WAITING and _acts(h) == ["edit", "delete"] and _attr(h, "data-eta") is None
    assert '<div class="txt">&lt;b&gt; 받아쓴 글</div>' in h and _attr(h, "data-once") == ONCE


@pytest.mark.parametrize("why,said", [
    (chatstt.SILENT, "들린 말이 없다 · 보내지 않았다"),
    (f"{chatstt.STT_FAIL} — 시간이 다 됐다", "받아쓰지 못했다 — 시간이 다 됐다 · 보내지 않았다"),
])
def test_failed_transcription(why, said):
    h = _line(_r("failed", reason=why))
    assert 'class="ln mine vm bad"' in h and _said(h) == said and _acts(h) == ["again", "delete"]
    assert ui.icon("warning") in h and vv.AGAIN in h and _attr(h, "data-once") == ONCE and _attr(h, "data-eta") is None
    gone = _line(_r("failed", reason=why, sound=False))           # 소리가 없으면 다시 받아쓸 것이 없고 기기의 녹음도 그대로 둔다
    assert _acts(gone) == ["delete"] and f'<div class="tk-vgone">{vv.GONE}</div>' in gone and _attr(gone, "data-once") is None
    assert "<audio" not in gone


def test_unsent_text_is_sent_again():
    h = _line(_r("failed", text=SAID, reason=chatsched.GONE_SESSION))
    assert _said(h) == f"보내지 못했다 — {chatsched.GONE_SESSION}" and _acts(h) == ["again", "delete"] and vv.RESEND in h


def test_failure_after_a_session_was_picked_uses_the_ordinary_resend():
    h = _line(_r("failed", text=SAID, reason="답이 안 왔다", sid=sd.SID))
    assert _acts(h) == ["resend"] and f'data-vact="resend" data-sid="{sd.SID}" data-mid="v1"' in h
    assert 'class="ln mine vm bad"' in h


def test_row_without_sound_or_text_keeps_the_devices_recording():
    assert _attr(_line(_r(sound=False)), "data-once") is None
    assert _attr(_line(_r(sound=False, text=SAID)), "data-once") == ONCE


def test_dropped_rows_are_not_drawn():
    assert vv.lines(7, [_r(reason=tracker.STT_DROP)], keys=sessionchat._Keys(), now=0, etas={}) == []
    assert vv.lines(7, [], keys=sessionchat._Keys(), now=0, etas={}) == []


# ── 소리 — `talkflow.build` 의 `sound` ──────────────────────────────────────

def test_sound_follows_the_resend_chain(conn, env):
    cid, _p = _voice(conn, env)
    new = tracker.add_session_chat(conn, env.iid, sd.SID, "c00again1", "socket", SAID, [], state="failed", resend_of=cid)
    conn.execute("UPDATE issue_session_chat SET voice_dur=10, stt_then='send' WHERE id=?", (new,))
    conn.commit()
    assert voicefile.find(env.iid, new) is None
    f = talkflow.build(conn, env.iid, agents=sd.live(), registry=[sd.reg()])
    got = {c["id"]: c["sound"] for c in f["stt"]}
    assert got[cid] is True and got.get(new, True) is True and chatstt.sound(conn, env.iid, new)
    voicefile.remove(env.iid, cid)
    assert talkflow.build(conn, env.iid, agents=sd.live(), registry=[sd.reg()])["stt"][0]["sound"] is False


def test_conversation_without_voice_looks_at_no_file(conn, env, monkeypatch):
    tracker.add_session_chat(conn, env.iid, sd.SID, "c00plain1", "socket", "그냥 글", [])
    tracker.add_session_chat(conn, env.iid, "", "c00plain2", "socket", "내일 볼 것", [], state="kept")

    def boom(*a, **k):
        raise AssertionError("음성 행이 없는데 파일을 봤다")
    monkeypatch.setattr(chatstt, "sound", boom)
    monkeypatch.setattr(voicefile, "find", boom)
    f = talkflow.build(conn, env.iid, agents=sd.live(), registry=[sd.reg()])
    assert f["pre"] and all("sound" not in c for c in f["pre"]) and f["stt"] == []


# ── 임시저장과 보낸 글 ──────────────────────────────────────────────────────

def _pre(row):
    (h,) = chatsched_view.pre_lines(7, [row], keys=sessionchat._Keys(), now=NOW, files={})
    return h


def test_kept_voice_bubble():
    h = _pre(_r("kept", stt_then="edit", text=SAID))
    assert "임시저장 · 받아쓴 글 · 08:18" in h and ui.icon("draft") in h and 'class="tm-audio tk-vplay" data-len="37"' in h
    assert _attr(h, "data-voice") == "37" and _attr(h, "data-once") == ONCE
    assert h.index('class="txt"') < h.index("tk-vplay") < h.index("tk-prem")
    gone = _pre(_r("kept", stt_then="edit", text=SAID, sound=False))
    assert vv.GONE in gone and _attr(gone, "data-once") == ONCE                   # 글은 관제소에 있다
    plain = _pre(_r("kept", voice_dur=None, text=SAID))
    assert "임시저장 · 08:18 씀" in plain and "tk-v" not in plain and _attr(plain, "data-voice") is None


def _mine(**kw):
    c = dict({"id": 3, "mid": "v1", "mode": "socket", "created": "2026-12-29T09:00:00", "updated": "2026-12-29T09:00:00",
              "state": "sent", "text": SAID, "fids": "", "sid": "s"}, **kw)
    return sessionchat._mine_html(7, c, None, {}, key="m:v1")


def test_sent_voice_message_plays_and_carries_the_tail():
    h = _mine(voice_dur=37, stt_then="send", sound=True, issue_id=7)
    assert h.index('class="txt"') < h.index("tk-vplay") < h.index('class="tk-vtail"')
    assert f'<div class="tk-vtail">{ui.icon("mic")}음성 · 받아쓴 글</div>' in h and "/issues/7/sessionchat/voice/3" in h
    gone = _mine(voice_dur=37, stt_then="send", sound=False, issue_id=7)
    assert "소리는 지웠다" in gone and "tk-vtail" in gone and "<audio" not in gone


def test_other_messages_are_drawn_byte_for_byte_as_before():
    plain = _mine()
    assert "tk-v" not in plain
    assert _mine(voice_dur=None, stt_then="", resend_of=None, once="") == plain
    assert _mine(voice_dur=37, stt_then="edit", sound=True) == plain            # 고쳐서 보낸 글은 보통 글이다


# ── 대화 면 ──────────────────────────────────────────────────────────────────

@pytest.fixture
def page(conn, env, monkeypatch):
    import commits
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))

    def draw(stt):
        monkeypatch.setattr(chatstt, "door", lambda: stt)
        code, body = talkview.render_page("tok", env.iid, agents=sd.live(), registry=[sd.reg()])
        assert code == 200
        return body
    return draw


def test_page_has_the_entries_and_containers_when_it_can_transcribe(page):
    body = page(Stt())
    m = _markup(body)
    assert 'data-voice="1" ' in m and '<div class="tk-pend"></div><div class="tk-vpend"></div>' in m
    assert 'data-d="voice"' not in m and m.count('data-act="voice"') == 1          # 입구는 작성 줄의 마이크 하나다(이슈 #20870)
    mic = re.search(r'<button type="button" class="btn icon tk-mic"[^>]*>', m).group(0)
    assert 'data-act="voice"' in mic and 'aria-label="음성 메시지 — Alt+V"' in mic
    assert m.index('class="tk-fnav') < m.index('<div class="tk-vrule" role="note" hidden>') < m.index(
        '<div class="tk-verr" role="alert" hidden></div>') < m.index(
        '<div class="tk-vrec" role="group" aria-label="음성 메시지 녹음" hidden></div>') < m.index('class="sc-form"')
    assert "<kbd>Alt</kbd><kbd>V</kbd> 음성 메시지" in m
    assert body.index(ui.TALKSCHED_JS) < body.index(ui.TALKREC_JS) and "data-vfull" not in m


@pytest.mark.parametrize("stt", [None, Stt(up=False)], ids=["제공자 없음", "지금 못 받음"])
def test_page_has_no_voice_trace_without_a_provider(page, stt):
    body = page(stt)
    m = _markup(body)
    assert [t for t in TRACES if t in m] == [] and ui.TALKREC_JS not in body and "Alt</kbd><kbd>V" not in m


def test_full_drafts_are_told_to_the_recorder(conn, env, monkeypatch):
    monkeypatch.setattr(chatstt, "door", Stt)
    monkeypatch.setattr(chatsched, "CAP", 1)
    tracker.add_session_chat(conn, env.iid, "", "c00full01", "socket", "담아 둔 글", [], state="kept")
    _c, h = talkview.render_flow(conn, env.iid, sid="", token="t", agents=sd.live(), registry=[sd.reg()])
    assert 'data-vfull="1"' in h
    monkeypatch.setattr(chatstt, "door", lambda: None)
    _c, h = talkview.render_flow(conn, env.iid, sid="", token="t", agents=sd.live(), registry=[sd.reg()])
    assert "data-vfull" not in h


def test_listening_bubble_stands_in_the_flow_before_the_drafts(conn, env, monkeypatch):
    cid, _p = _voice(conn, env)
    tracker.add_session_chat(conn, env.iid, "", "c00keep01", "socket", "담아 둔 글", [], state="kept")
    _c, h = talkview.render_flow(conn, env.iid, sid="", token="t", agents=sd.live(), registry=[sd.reg()])
    mid = _row(conn, cid)["mid"]
    assert h.index(f'id="m-{mid}"') < h.index('id="m-c00keep01"') and f'data-vm="{cid}"' in h and 'data-eta="' in h


# ── 서랍 차례 ────────────────────────────────────────────────────────────────

def test_drawer_has_no_voice_message_tile_and_keeps_a_saved_place():
    """음성 메시지는 글 칸 안 마이크로 나왔다(이슈 #20870) — 서랍 칸은 없고, 차례를 저장해 둔 사람의 저장값은 그대로 읽히고 저장된다."""
    def keys(**kw):
        return re.findall(r' data-d="([a-z]+)"', talkview._drawer_html(7, None, "", mine=1, **kw))
    assert keys(voice=True)[-3:] == ["to", "vtalk", "edit"] and "vtalk" not in keys()
    assert keys(voice=True, saved=["voice", "file"])[:2] == ["file", "pic"]
    assert '"voice"' in talkview._drawer_html(7, None, "", saved=["voice"]).replace("&quot;", '"')   # 저장값은 남는다


def test_a_saved_order_with_the_old_tile_can_still_be_saved(conn):
    people.pref_set(conn, talkdrawer.KEY, None, '["voice", "pic"]')
    assert talkdrawer.save(conn, '["pic", "voice", "file"]') == (200, "ok") and talkdrawer.load(conn) == ["pic", "voice", "file"]


def test_phone_puts_the_microphone_inside_the_text_box():
    """폰 꼴에서 마이크가 숨지 않고 글 칸 안 오른쪽에 선다 — 글이 밑으로 안 들어가게 여백을 비운다(이슈 #20870)."""
    css = ui.TALK_CSS
    assert ".btn.tk-mic{display:none}" not in css
    assert "margin-left:calc(-8px - var(--tap))" in css and "textarea{padding-right:var(--tap)}" in css and "touch-action:none;-webkit-touch-callout" in css
