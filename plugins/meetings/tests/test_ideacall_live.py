"""아이디어 통화의 쪽(`/thoughts/call`, 이슈 #20896) — 뼈대의 글(5.1·5.2절)과 상태를 그리는 판단(`web/ideacall.js`). 글은 시안 decisions.md 4.1절의 표와 글자까지 견준다.
DOM 과 껍데기는 라이브 하네스 `tests/live/ideacall.mjs` 몫이다."""
import ast
import html
import json
import pathlib
import re
import shutil
import subprocess

import pytest

import defaults
import ideacall_live as il
import plugin_registry
import tidy
import tracker
import ui

ROOT = pathlib.Path(__file__).resolve().parents[3]
SPEC = ROOT / "specs/2027-01-01-idea-call-20896-mockups/decisions.md"
COLOR = {"없음": "", "노랑": "warn", "파랑": "go", "초록": "ok", "빨강": "bad"}


@pytest.fixture(autouse=True)
def _seat(monkeypatch):
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("acct", "edge03", 73))
    monkeypatch.setattr(ui, "call_on", lambda: True)


def page(**sets):
    conn = tracker.connect()
    try:
        for k, v in sets.items():
            defaults.put(conn, k.replace("_", "."), v)
    finally:
        conn.close()
    return il.page(il.PATH, {}, "tok")[1]


def words(body):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", body, flags=re.S)))


def test_first_time_has_the_rules_and_the_reader():
    got = words(page())
    for line in ("아이디어 통화 — 처음 한 번", "떠오르는 대로 말하면 된다. 말이 끊겨도 기다린다", "조용할 때 나는 「똑」은 듣고 있다는 소리다", "화면이 켜져 있는 동안만 이어진다",
                 "대답이 듣고 싶으면 「네 생각은?」이라고 말하거나 「의견 묻기」를 누른다", "끝내면 글로 정리해 「아이디어」에 남긴다. 소리는 남기지 않는다", "끝나면 edge03 계정이 읽고 정리한다"):
        assert line in got, line


def test_settings_change_the_rules():
    got = words(page(idea_cue="off", idea_end="keep"))
    assert "「똑」" not in got and "끝내면 오간 말을 「아이디어」에 남긴다. 소리는 남기지 않는다" in got and "끝나면 정리하지 않고 남긴다" in got


def test_an_unknown_reader_means_keeping_only_everywhere(monkeypatch):
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("none"))
    body = page()
    assert 'data-end="keep"' in body and "끝나면 남기기만 한다 · 읽을 계정을 모른다" in words(body) and "끝내면 글로 정리해" not in words(body)


@pytest.mark.parametrize("name,soon,label", [("아르고", "아르고가 곧 대답한다", "아이디어 통화 · 아르고"), ("준", "준이 곧 대답한다", "아이디어 통화 · 준"), ("", "곧 대답한다", "아이디어 통화")])
def test_name_reaches_three_places(name, soon, label):
    body = page(call_name=name)
    assert f'data-soon="{soon}"' in body and f'aria-label="{label}"' in body and f'data-name="{name or "통화 답"}"' in body


def test_without_the_engine_there_is_no_call(monkeypatch):
    monkeypatch.setattr(ui, "call_on", lambda: False)
    body = page()
    assert "이 관제소에는 통화 도구가 없다" in body and 'data-cp="dial"' not in body and "wdIdeaPage" not in body


# ── 판단 ──

def js(body):
    node = shutil.which("node")
    if not node:
        pytest.skip("node 없음")
    src = "var window = {};\n" + str(ui.CALLWAIT_JS) + il.JS + "\nvar P = window.wdIdeaPure, N = 1e12;\nconsole.log(JSON.stringify((function(){" + body + "})()));"
    p = subprocess.run([node, "-"], input=src, capture_output=True, text=True, timeout=30)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout.strip().splitlines()[-1])


def face(o=None, **st):
    base = {"on": True, "idea": True, "s": "listen", "s_at": 1e12 - 100, "t0": 1e12 - 161000, "muted": False}
    return js(f"return P.face({json.dumps({**base, **st})}, Object.assign({{now:N, soon:'아르고가 곧 대답한다'}}, {json.dumps(o or {})}));")


WHEN = {"dial": {"s": "dial"}, "dialslow": {"s": "dial", "s_at": 1e12 - 5000}, "listen": {}, "noise": {}, "voice": {"voice": True, "voice_at": 1e12 - 3000}, "words": {"voice": True, "words": True},
        "stuck": {"voice": True, "voice_at": 1e12 - 4000, "s_at": 1e12 - 9000}, "miss": {"miss_at": 1e12 - 3900}, "give": {"s": "quiet"}, "idle": {"s": "quiet", "idle": 1e12 + 23500}, "think": {"s": "think"}, "speak": {"s": "speak"},
        "relink": {"s": "relink", "s_at": 1e12 - 8000}, "paused": {"s": "paused", "by": "hidden", "s_at": 1e12 - 8000}, "reload": {"s": "paused", "by": "sound", "s_at": 1e12 - 8000}, "resuming": {"s": "resuming"}, "ending": {"s": "ending", "s_at": 1e12}}


def test_every_state_says_what_the_table_says():
    if not SPEC.exists():
        pytest.skip("시안은 공개판에 안 실린다")
    rows = [[c.strip() for c in r.split("|")[1:-1]] for r in SPEC.read_text(encoding="utf-8").split("### 4.1")[1].split("### 4.2")[0].splitlines() if r.startswith("| `")]
    assert len(rows) == 34 and {r[0].strip("`") for r in rows} == set(WHEN)
    asks = [{"on": True, "s": "listen", "s_at": 1e12 - 100, "t0": 1e12 - 161000, **WHEN[r[0].strip("`")], "muted": r[2] == "켬"} for r in rows]
    got = js(f"return {json.dumps(asks)}.map(function(s, i){{ return P.face(s, {{now:N, soon:'아르고가 곧 대답한다', noise:{json.dumps([r[0] == '`noise`' for r in rows])}[i]}}); }});")
    for r, f in zip(rows, got):
        key, _, _, pic, first, second, color, right, _, mute, mid, end = r
        want = [{"목소리 막대": "", "점": "."}.get(pic, pic.strip("`")), first, second, COLOR[color.split()[0].split("(")[0]], {"빈칸": "", "통화 시간": "2:41"}.get(right, "0:08"), mute != "잠김",
                {"의견 묻기(잠김)": "", "의견 묻기": "ask", "대답 멈춤": "stop", "이어 하기": "resume"}[mid], end.split("(")[0], "잠김" not in end]
        assert [f["i"], f["b"], f["s"], f["c"], f["t"], f["mu"], f["m"], f["x"], f["e"]] == want, r[:3]


def test_order_of_what_i_hear():
    assert face(words=True, voice=True, miss_at=1e12 - 100)["k"] == "words"
    assert face(voice=True, voice_at=1e12 - 100, miss_at=1e12 - 1600)["k"] == "voice"            # 다시 말하면 1.5초 만에 비킨다
    assert face(s="quiet", voice=True, voice_at=1e12 - 100, idle=1e12 + 9000)["k"] == "voice"
    assert face({"wrote": 1e12 - 1000}, voice=True, voice_at=1e12 - 9000, s_at=1e12 - 9000)["k"] == "voice"      # 방금까지 글이 나왔다
    assert face(muted=True, voice=True, miss_at=1e12 - 1)["b"] == "음소거"
    assert face({"tap": True}, s="speak")["s"] == "누르면 멎는다"


def test_a_call_the_app_holds_says_the_state_table():
    """앱이 쥔 통화 — 글은 specs/2026-12-31-voice-call-20871-mockups/background/decisions.md 의 상태표다."""
    app = {"app": True, "ear": "Buds", "mic": "ear", "mic_at": 0}
    got = js(f"return [[{{s:'paused', hold:'phone'}}, {{s:'paused', hold:'rec'}}, {{s:'paused', hold:'ear', hold_at:N-20000}}, {{s:'relink', broke_at:N-48000}}, {{s:'listen', mic_at:N-1000}}, {{s:'quiet', mic_at:N-1000, mic:'phone'}}, {{s:'ending', hold:'phone'}}]]"
             f"[0].map(function(s){{ var f = P.face(Object.assign({json.dumps({'t0': 1, **app})}, s), {{now:N}}); return [f.b, f.s, f.c, f.m, f.mu, !!f.no, f.t ? 1 : 0]; }});")
    assert got == [["잠시 멎었다", "다른 통화 중", "warn", "", False, True, 0], ["잠시 멎었다", "녹음 중", "warn", "", False, True, 0], ["이어폰 끊김", "0:20 · 2분까지", "warn", "speaker", False, True, 0],
                   ["다시 잇는 중", "0:48 · 2분까지", "bad", "", True, False, 0], ["듣는 중", "이어폰 마이크", "", "ask", True, False, 1], ["말을 기다리는 중", "폰 마이크", "ok", "ask", True, False, 1],
                   ["끝내는 중", "말한 것을 남긴다", "", "", False, False, 1]]
    p = js("return P.pan({on:false, err:'hold', why:'녹음 중이라 걸 수 없다', lines:[]}, {now:N});")
    assert (p["i"], p["b"], p["s"], p["a"]) == ("warning", "녹음 중이라 걸 수 없다", "끝나면 걸 수 있다", [["다시 걸기", "again"]])


def test_time_does_not_run_while_parked():
    assert face(s="resuming", park={"until": 1e12 + 4000, "how": "tidy"})["t"] == "2:35"


def pan(o=None, **st):
    base = {"on": False, "s": "off", "err": "", "why": "", "lines": [{"line": 1, "who": "me", "text": "말"}], "linked": True, "rid": "", "fin": {"why": "user", "how": "tidy"}}
    return js(f"return P.pan({json.dumps({**base, **st})}, Object.assign({{now:N}}, {json.dumps(o or {})}));")


def room_ends():
    """통화 방이 보내는 끝난 까닭의 글. 다른 플러그인을 import 하지 않고 소스의 표를 읽는다."""
    got = {}
    for name in ("call_room", "call_idearoom"):
        tree = ast.parse((ROOT / f"plugins/call/{name}.py").read_text(encoding="utf-8"))
        got |= next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "ENDS")
    return got


def ended(why, kept, err="", **st):
    """방이 진짜로 보내는 끝 — 까닭마다 글이 함께 온다."""
    return pan(err=err, why=room_ends()[why], fin={"why": why, "how": "", "kept": kept}, **st)


OFF, HELD, LOST = ("아이디어를 담는 기능이 꺼졌다. 다시 켜면 말한 데까지 남는다", "말한 것은 관제소에 남아 있다. 목록에는 뒤늦게 생긴다",
                   "말한 것을 다 적지 못했다. 이 화면을 떠나면 없어질 수 있다")


@pytest.mark.parametrize("why, kept, err, head, say", [
    ("user", "off", "", "통화가 끊겼다", OFF), ("user", "held", "", "통화를 끝냈다", HELD), ("user", "lost", "", "통화를 끝냈다", LOST),
    ("idle", "held", "", "통화를 끝냈다", "말이 없어 통화를 끝냈어요. " + HELD), ("long", "off", "", "통화가 끊겼다", "한 시간이 되어 통화를 끝냈어요. " + OFF),
    ("long", "lost", "", "통화를 끝냈다", "한 시간이 되어 통화를 끝냈어요. " + LOST), ("net", "held", "lost", "통화가 끊겼다", "연결이 끊겨 통화를 끝냈어요. " + HELD),
    ("net", "lost", "lost", "통화가 끊겼다", "연결이 끊겨 통화를 끝냈어요. " + LOST), ("engine", "held", "engine", "지금은 통화를 받을 수 없다", "통화 엔진이 멎었어요. " + HELD)])
def test_words_that_did_not_become_an_item_say_where_they_are(why, kept, err, head, say):
    got = ended(why, kept, err)
    assert (got["b"], got["s"]) == (head, say) and "정리" not in [a[0] for a in got["a"]]


def test_a_screen_that_gave_up_alone_says_it_once_it_knows():
    assert pan(err="lost", fin={"why": "net", "how": "", "kept": "held"})["s"] == "30초 동안 다시 잇지 못했다. " + HELD
    assert ended("net", "item", "lost", rid="a" * 32)["s"] == "연결이 끊겨 통화를 끝냈어요. 말한 데까지 남겼다"


def test_after_the_end():
    assert pan(rid="a" * 32)["go"] is True
    assert pan(rid="a" * 32, fin={"why": "user", "how": "short"})["a"] == [["정리", "tidy"]]
    assert ended("user", "none", lines=[{"line": 1, "who": "call", "text": "네, 듣고 있어요."}])["s"] == "들린 말이 없어 남긴 것이 없다"      # 첫마디는 내 말이 아니다
    lost = pan(err="lost", rid="a" * 32)
    assert lost["s"] == "30초 동안 다시 잇지 못했다. 말한 데까지 남겼다" and [a[0] for a in lost["a"]] == ["정리", "다시 걸기"]
    assert pan(err="lost", linked=False, lines=[])["s"] == "관제소에 닿지 못했다"


def test_trouble_keeps_its_words():
    assert pan({"app": True}, err="mic")["s"].startswith("폰 설정의 관제소 앱 권한에서")
    assert [a[0] for a in pan({"memo": True}, err="engine")["a"]] == ["음성메모로", "다시 걸기"]
    assert pan({"phone": True}, err="busy", other={"device": "데스크톱", "iid": 0, "idea": True, "secs": 190}) == {
        "k": "busy", "i": "computer", "c": "warn", "b": "데스크톱에서 통화 중이다", "a": [["이 폰으로 옮기기", "take"]], "s": "아이디어 통화 · 3:10째"}
    assert pan(err="busy", other={"device": "폰", "iid": 20871, "secs": 190})["a"] == [["끝내고 새로 걸기", "take"]]


def test_flow_joins_my_lines_and_drops_unheard_answers():
    rows = js("""return P.flow({on:true, lines:[{line:1,who:'call',text:'네, 듣고 있어요.',done:true,upto:null,said:10},{line:2,who:'me',text:'하나',done:true},
      {line:3,who:'call',text:'못 들은 답',done:true,upto:0},{line:4,who:'me',text:'<둘>',done:false},{line:5,who:'call',text:'가나다라',done:true,upto:null,said:2}]}, '아르고');""")
    assert [(r["k"], r["cls"]) for r in rows] == [(1, "ic-you"), (2, "ic-me tail"), (5, "ic-you now")]
    assert '하나 <span class="wr">&#60;둘&#62;</span>' in rows[1]["html"] and '가나<span class="rest">다라</span>' in rows[2]["html"]


def test_keys_are_read_by_place():
    def key(f, **e):
        return js(f"return P.press({json.dumps({'code': '', 'key': '', 'altKey': False, 'shiftKey': False, 'ctrlKey': False, 'metaKey': False, **e})}, {json.dumps(f)});")
    ask, stop, held = {"m": "ask", "mu": True, "e": True}, {"m": "stop", "mu": True, "e": True}, {"m": "resume", "mu": False, "e": True}
    assert key(ask, code="Enter", key="Enter", altKey=True) == "mid" and key(stop, code="Enter", key="Enter", altKey=True) == ""
    assert key(stop, key="Escape") == "mid" and key(ask, key="Escape") == "" and key(held, key="Escape") == ""
    assert key(ask, code="KeyM", key="ㅡ", altKey=True) == "mute" and key(held, code="KeyM", altKey=True) == ""
    assert key(ask, code="KeyC", key="ㅊ", altKey=True, shiftKey=True) == "end" and key(ask, code="KeyC", shiftKey=True) == ""
    assert key(None, code="KeyC", altKey=True, shiftKey=True) == ""


def test_which_ends_are_tidied():
    got = js("return [{why:'user',how:'tidy'},{why:'user',how:'keep'},{why:'idle',how:''},{why:'hidden',how:''},{why:'moved',how:''}].map(function(f){ return P.tidies({fin:f}, 'tidy'); }).concat(P.tidies({fin:{why:'long',how:''}}, 'keep'));")
    assert got == [True, False, True, False, True, False]


# ── 판 2 — 찾은 것과 남긴 글로 거는 통화 ──

def _f(i, s="done", rows=0, **o):
    return {"id": i, "s": s, "q": f"말{i}", "rows": [{"kind": "이슈", "title": f"#{i}{k} 제목", "href": f"/issues/{i}{k}"} for k in range(rows)], "text": "", "miss": "", "at": 1e12, **o}


def found(*fs, after=0):
    got = js(f"return P.found({{finds: {json.dumps(list(fs))}}}, N + {after});")
    return [[g["id"], g["s"], len(g["rows"])] for g in got["groups"]], got["n"], got["line"] and (got["line"]["b"], got["line"]["s"])


def test_the_line_says_where_the_looking_is():
    assert found() == ([], 0, None)
    assert found(_f(1, "look")) == ([[1, "look", 0]], 0, ("찾는 중", "말1"))
    assert found(_f(1, "titles", 2)) == ([[1, "titles", 2]], 2, ("찾은 것 2", "코드도 읽는 중 · #10 제목"))
    assert found(_f(1, "titles")) == ([[1, "titles", 0]], 0, ("찾는 중", "코드를 읽는 중 · 말1"))
    assert found(_f(1, rows=2, text="두 문장")) == ([[1, "done", 2]], 2, ("찾은 것 2", "#10 제목"))
    assert found(_f(1, text="코드에 있다")) == ([[1, "done", 0]], 1, ("찾은 것 1", "코드에 있다"))


def test_nothing_found_stands_four_seconds_and_gives_the_line_back():
    for miss, s, b in (("", "none", "비슷한 것이 없다"), ("색인", "miss", "지금은 못 찾아봤다")):
        none = _f(2, miss=miss)
        assert found(none, after=3999) == ([[2, s, 0]], 0, (b, "말2")) and found(none, after=4000) == ([], 0, None)
        assert found(_f(1, rows=1), none, after=3999) == ([[2, s, 0], [1, "done", 1]], 1, (b, "말2"))
        assert found(_f(1, rows=1), none, after=4000) == ([[1, "done", 1]], 1, ("찾은 것 1", "#10 제목"))
    assert found(_f(2, at=0)) == ([], 0, None)                               # 다시 받은 것이다
    assert found(_f(1, "look"), _f(2, miss="밀림")) == ([[1, "look", 0]], 0, ("찾는 중", "말1"))       # 더 새 찾기에 밀려난 것은 말하지 않는다


def test_newest_first_and_the_same_thing_once():
    same = _f(1, rows=2)["rows"]
    assert found(_f(1, rows=2), _f(3, rows=1), _f(2, rows=0) | {"rows": same[:1]}) == ([[3, "done", 1], [2, "done", 1], [1, "done", 1]], 3, ("찾은 것 3", "#30 제목"))
    assert found(_f(1, rows=2), _f(2) | {"rows": same}) == ([[2, "done", 2]], 2, ("찾은 것 2", "#10 제목"))


def test_a_group_opens_only_places_of_this_console():
    got = js("return ['/issues/12', '/w/issues/12', '/issues/12#a', '//x.y/z', '/\\\\x.y', 'https://x.y/', 'javascript:alert(1)', '/a\\nb', '', null].map(function(h){ return [P.local(h, ''), P.local(h, '/w')]; });")
    assert got == [["/issues/12", "/w/issues/12"], ["/w/issues/12", "/w/issues/12"], ["/issues/12#a", "/w/issues/12#a"]] + [["", ""]] * 7
    got = js("return P.group({q: '<b>막힌 이슈', s: 'done', text: '<i>둘', rows: [{kind: '이슈', title: '<u>', href: '/issues/1'}, {kind: '글', title: 't', href: 'javascript:1'}]}, '/w');")
    assert "「&#60;b&#62;막힌 이슈」로 찾았다" in got and "<i>" not in got and "<u>" not in got and got.count("<a ") == 1 and 'href="/w/issues/1"' in got and "javascript" not in got
    assert js("return ['막힌 이슈', '배포 줄임', '서울', 'PDF', '판 3', '판 2'].map(P.ro);") == ["로", "으로", "로", "로", "으로", "로"]


SEED = {"ref": "r7", "kind": "rec", "line": "오늘 13:10 녹음", "head": "어 <b>그러니까"}


def test_the_head_of_a_call_from_a_left_idea():
    got = js(f"return P.banner(P.seedOf({{from: 'r7', seed: {json.dumps(SEED)}}}));")
    assert ">mic<" in got and "이 글로 통화한다 · 오늘 13:10 녹음" in got and "어 &#60;b&#62;그러니까" in got
    mine = "{ref: 'r7', kind: 'call', line: '어제 18:05 통화', text: '글'}"
    assert js(f"return [P.seedOf({{from: 'r7'}}, {mine}).text, P.seedOf({{from: 'r8'}}, {mine}).text, P.seedOf({{}}, {mine}), P.banner(P.seedOf({{from: 'r8'}}, {mine})), P.banner(null)];") == ["글", "", None, "", ""]


def test_what_it_says_when_it_cannot_call_from_there():
    got = pan(err="seed", why="정리하는 중이다.", **{"from": "r7"})
    assert (got["b"], got["s"], got["a"]) == ("이 글로는 걸 수 없다", "정리하는 중이다", [["아이디어로", "list"], ["다시 걸기", "again"]])


def test_another_device_is_moved_only_when_it_is_the_same_call():
    other = {"device": "데스크톱", "iid": 0, "secs": 190, "idea": True}
    take = lambda o=other, **st: pan(err="busy", other=o, lines=[], **st)
    assert take()["a"][0][0] == "이 컴퓨터로 옮기기" and take({**other, "seed": SEED}, **{"from": "r7"})["a"][0][0] == "이 컴퓨터로 옮기기"
    got = take(**{"from": "r7"})
    assert got["a"] == [["끝내고 새로 걸기", "take"]] and got["s"].endswith("끝내면 말한 것은 정리해 남긴다")
    assert pan({"keep": True}, err="busy", other=other, lines=[], **{"from": "r7"})["s"].endswith("끝내면 말한 것은 남겨 둔다")


class _Door:
    def __init__(self, got):
        self.got = got

    def keep(self, call):
        return ""

    def seed(self, ref):
        if isinstance(self.got, Exception):
            raise self.got
        return self.got


@pytest.mark.parametrize("got,has,hasnt", [
    ({"ref": "r7", "kind": "rec", "line": "오늘 13:10 녹음", "text": '말 "한"\n것 ' + "가" * 900}, ['data-from="r7"', 'data-from-kind="rec"', 'data-from-line="오늘 13:10 녹음"', 'data-from-text="말 &quot;한&quot; 것 가'], ["data-from-why", "가" * 201]),
    ({"why": "정리하는 중이다"}, ['data-from="r7"', 'data-from-why="정리하는 중이다"'], ["data-from-text"]),
    (OSError("잠겼다"), ['data-from="r7"', 'data-from-line=""'], ["data-from-why", "잠겼다"]),
    (None, ['data-from="r7"', 'data-from-line=""'], ["data-from-why"])])
def test_the_page_carries_the_left_idea(monkeypatch, got, has, hasnt):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "idea_call", _Door(got))
    body = il.page(il.PATH, {"from": ["r7"]}, "tok")[1].split('id="ic"')[1].split(">")[0]
    assert all(x in body for x in has) and not any(x in body for x in hasnt), body


def test_a_number_that_cannot_be_one_is_dropped(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "idea_call", _Door(AssertionError("묻지 않는다")))
    for q in ({}, {"from": [""]}, {"from": ["a b"]}, {"from": ['"><x']}, {"from": ["../x/y"]}, {"from": ["가"]}, {"from": ["a" * 161]}):
        assert "data-from" not in il.page(il.PATH, q, "tok")[1].split('id="ic"')[1].split(">")[0], q
    monkeypatch.setitem(plugin_registry.PROVIDERS, "idea_call", object())                 # `seed` 가 없는 관제소 — 번호만 싣고 그대로 건다
    assert 'data-from="r7" data-from-kind="" data-from-line="" data-from-text=""' in il.page(il.PATH, {"from": ["r7"]}, "tok")[1]
