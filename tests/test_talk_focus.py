"""이슈 #20741 — 대화 집중 보기. 아래 줄의 글을 짓는 순수 함수(`window.WDTalkFocus.say`, node), 설정 `talk.focus_line` 이 대화 면에
실리는 것, 들어가기 단추와 아래 줄이 서는 화면, 다른 스크립트에 둔 고리를 잰다. 실제 브라우저의 높이·자리·누름은 여기서 재지 않는다."""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest  # noqa: E402

import commits  # noqa: E402
import plainchat  # noqa: E402
import repos  # noqa: E402
import secretary_ledger  # noqa: E402
import talkview  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402


# ── 아래 줄의 글 ─────────────────────────────────────────────────────────────

def _say(o, s=None, t=100000, dec=None):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음 — talkfocus.js 동작 검사를 건너뛴다")
    js = ("var window = {};\n" + str(ui.TALKFOCUS_JS) + "\n;console.log(JSON.stringify(window.WDTalkFocus.say("
          + ",".join(json.dumps(v) for v in (o, s or {}, t, dec)) + ", function(ms){ return 'ms' + ms; })));")
    p = subprocess.run([node, "-"], input=js, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


DEC = {"n": 2, "did": "7", "title": "어느 쪽으로 갈까"}


@pytest.mark.parametrize("kind,word", [("card", "질문"), ("perm", "권한 요청")])
def test_question_and_permission_come_before_everything(kind, word):
    r = _say({"kind": kind, "lost": True, "shape": "me", "w": "작업 중"}, dec=DEC)
    assert (r["cls"], r["sym"], r["s"], r["act"]) == ("call", "ask", "끊김 · " + word, "ask") and r["go"]
    assert _say({"kind": kind, "w": "작업 중"}, dec=DEC)["s"] == word


def test_open_decision_comes_before_lost_and_waiting():
    r = _say({"lost": True, "shape": "me", "w": "상태 모름"}, dec=DEC)
    assert (r["cls"], r["sym"], r["act"], r["d"]) == ("call", "dec", "dec", DEC["title"]) and r["go"]
    assert r["s"] == "끊김 · 결정" and _say({"w": "작업 중"}, dec=DEC)["s"] == "결정"      # 끊긴 것도 함께 말한다
    assert "2" in _say({"w": "작업 중"}, dec={"n": 2, "title": ""})["d"]
    assert _say({"w": "작업 중", "work": True}, dec={"n": 0, "title": ""})["act"] != "dec"


def test_lost_stream_comes_before_waiting_and_work():
    r = _say({"lost": True, "shape": "me", "work": True, "w": "상태 모름", "tool": {"name": "Bash", "t0": 0}})
    assert (r["cls"], r["act"], r["s"]) == ("lost", "reload", "상태 모름") and r["go"]


def test_waiting_for_me_comes_before_background_work():
    r = _say({"shape": "me", "bgw": True, "w": "나를 기다림"}, {"bgs": {"first": {"name": "시험", "t0": 0}, "n": 1}})
    assert (r["cls"], r["sym"], r["act"], r["s"]) == ("call", "ask", "see", "나를 기다림") and r["go"]


def test_background_work_names_the_first_task_and_times_only_a_single_one():
    o = {"bgw": True, "work": True, "w": "작업 중", "tool": {"name": "Bash", "t0": 0}}
    r = _say(o, {"bgs": {"first": {"name": "전체 시험", "t0": 40000}, "n": 1}})
    assert (r["cls"], r["act"], r["s"], r["d"], r["tm"]) == ("", "bg", "기다리는 중", "전체 시험", "ms60000")
    r = _say(dict(o, quiet=True, w="조용함"), {"bgs": {"first": {"name": "전체 시험", "t0": 40000}, "n": 2, "more": "외 1"}})
    assert (r["s"], r["d"], r["tm"]) == ("조용함", "전체 시험 외 1", "")


def test_work_shows_the_stop_text_then_the_tool_then_the_tail():
    tool = {"name": "Bash", "t0": 70000}
    for sub in ("stop", "kill"):
        r = _say({"work": True, "w": "작업 중", "d": "멈추는 중", "tool": tool}, {"sub": sub})
        assert (r["d"], r["tm"], r["act"]) == ("멈추는 중", "", "")
    r = _say({"work": True, "w": "작업 중", "tool": tool, "tail": "뒤"})
    assert (r["d"], r["tm"], r["act"]) == ("Bash", "ms30000", "")
    r = _say({"work": True, "w": "작업 중", "tail": "생각하는 중", "rest": "12초"})
    assert (r["d"], r["tm"]) == ("생각하는 중", "12초")
    assert _say({"work": True, "quiet": True, "w": "조용함", "tail": "", "rest": "12초"})["tm"] == ""


def test_idle_says_when_the_turn_ended():
    r = _say({"kind": "idle", "w": "쉬는 중"}, {"ended": 0})
    assert re.fullmatch(r"턴 끝 \d\d:\d\d", r["d"]) and (r["cls"], r["act"], r["go"]) == ("", "", "")
    assert _say({"kind": "idle", "w": "쉬는 중", "rest": "03:00 에 깨움"}, {"ended": 0})["d"] == "03:00 에 깨움"
    assert _say({"kind": "idle", "w": "쉬는 중"}, {"ended": None})["d"] == ""


# ── 화면 ─────────────────────────────────────────────────────────────────────

@pytest.fixture
def pages(monkeypatch):
    monkeypatch.setattr(commits, "discover", lambda i: ([], ""))
    conn = tracker.connect()
    issue = tracker.create(conn, "보통 이슈", size="S")
    talk, _new = plainchat.create(conn, "그냥 묻는 말", repo=repos.NO_REPO, nonce="")
    sec = tracker.create(conn, "[조수] 관제소", size="S", tags=secretary_ledger.TAG)
    conn.commit()

    def page(iid):
        code, h = talkview.render_page("tok", iid, agents={}, registry=())
        assert code == 200
        return h
    yield conn, {"issue": issue, "talk": talk, "secretary": sec}, page
    conn.close()


def _markup(h):
    return re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", h[h.index('<div id="sessionchat"'):], flags=re.S)


def _root_tag(h):
    return re.search(r'<div id="sessionchat"[^>]*>', h).group(0)


def test_setting_is_a_personal_choice_that_starts_at_always():
    import defaults
    import people
    s = defaults.spec("talk.focus_line")
    assert (s.group, s.scope, s.default, [k for k, _n in s.options]) == ("ui", "person", "always", ["always", "call"])
    assert "talk.focus_line" in people.PERSON_KEYS


@pytest.mark.parametrize("value,want", [("always", "always"), ("call", "call"), ('x" onload="', "always")])
def test_setting_reaches_the_talk_root(pages, value, want):
    conn, ids, page = pages
    tracker.setting_set(conn, "talk.focus_line", value)
    conn.commit()
    tag = _root_tag(page(ids["issue"]))
    assert f'data-focus-line="{want}"' in tag and "onload" not in tag


@pytest.mark.parametrize("kind", ["issue", "talk", "secretary"])
def test_full_talk_pages_have_the_entries_and_the_line(pages, kind):
    _conn, ids, page = pages
    h = page(ids[kind])
    m = _markup(h)
    ins = re.findall(r'<button\b[^>]*data-fo="in"[^>]*>', m)
    assert sum('tk-fon' in b for b in ins) == 1 and sum('tk-fin' in b for b in ins) == 1
    assert len(ins) == 3      # 머리 줄, 모델 줄 끝, ⋯ 메뉴
    assert m.count('class="tk-fbar"') == 1
    for k in ("line", "write", "out"):
        assert m.count(f'data-fo="{k}"') == 1, k
    assert re.search(r'<div class="tk-fbar"[^>]*\bhidden\b', m)     # 켜기 전에는 감춘다
    assert "window.WDTalkFocus" in h


def test_assistant_sheet_has_none_of_it(pages):
    _conn, ids, page = pages
    try:
        ui.set_chrome(False)
        ui.set_secwin(True)
        h = page(ids["secretary"])
    finally:
        ui.set_chrome(True)
        ui.set_secwin(False)
    m = _markup(h)
    assert "data-fo=" not in m and "tk-fbar" not in m and "window.WDTalkFocus" not in h


# ── 다른 스크립트의 고리 ─────────────────────────────────────────────────────

def _function(src, name):
    """`function name(` 부터 그 함수의 닫는 중괄호까지."""
    at = src.index(f"function {name}(")
    depth = 0
    for i in range(src.index("{", at), len(src)):
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        if not depth:
            return src[at:i + 1]
    raise AssertionError(name)


def test_phone_shell_reads_the_mark_of_the_talk_frame():
    body = _function(ui._web("stage.js"), "hereSync")
    assert "focus-on" in body and "sg-focus" in body
    assert "body.stage-shell.sg-focus" in ui._web("stage.css")


def test_face_swipe_rests_while_focused():
    assert "focus-on" in _function(ui._web("swipe.js"), "faceBusy")


def test_z_and_r_go_to_the_talk_focus():
    keys = ui._web("keys.js")
    assert "window.wdTalkFocus" in _function(keys, "talkFocus")
    for name in ("zen", "zenOn", "compose"):
        assert "talkFocus()" in _function(keys, name), name
    assert "leave('write')" in _function(keys, "compose")


def test_decision_card_rests_while_focused():
    card, focus = ui._web("deccard.js"), ui._web("talkfocus.js")
    assert "root.dcApi" in card and "wdTalkFocus" in card
    for name in ("left", "fold", "rest"):
        assert re.search(rf"\b{name}: function", card), name
        assert f".{name}(" in focus, name
