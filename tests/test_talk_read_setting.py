"""이슈 #20662 — 대화 글 줄 길이(`talk.width`, 대화 면 뿌리), 줄 간격(`view.talk_gap`)과 글꼴(`view.talk_font`, 문서 뿌리)이 화면에 실리고
CSS 가 그 속성만 따른다. 저장·다른 창·팀 잠금은 보기 값 길이라 `test_view*.py` 가 잰다(여기는 두 키 몫만)."""
import re

import pytest

import defaults
import keytable
import people
import talkview
import tracker
import ui
import view
from test_view import SERVER as BOOT_SERVER, _boot
from test_view_js import _run

GAP_ON = ':root[data-talk-gap]:not([data-talk-gap="1"]) #sessionchat.talk>.sc-body :is(.ln.say,.ap-full) .md'


def _css():
    return re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)


# ── 줄 길이 ──────────────────────────────────────────────────────────────────

def test_width_choice_reaches_the_talk_root(tmp_path):
    conn = tracker.connect(str(tmp_path / "t.db"))
    s = defaults.spec("talk.width")
    assert (s.group, s.scope, s.default, [k for k, _n in s.options]) == ("ui", "person", "wide", ["short", "mid", "wide"])
    assert talkview.read_prefs(conn) == 'data-width="wide" data-focus-line="always" data-sync="1" data-pair="end" data-sync-mb="30" '
    for v in ("short", "mid", "wide"):
        tracker.setting_set(conn, "talk.width", v)
        assert talkview.read_prefs(conn) == f'data-width="{v}" data-focus-line="always" data-sync="1" data-pair="end" data-sync-mb="30" '
    tracker.setting_set(conn, "talk.width", 'x" onload="')
    assert talkview.read_prefs(conn) == 'data-width="wide" data-focus-line="always" data-sync="1" data-pair="end" data-sync-mb="30" '


def test_unreadable_width_falls_back_to_factory():
    class Broken:
        def execute(self, *a, **k):
            raise RuntimeError("깨짐")
    assert talkview.read_prefs(Broken()) == 'data-width="wide" data-focus-line="always" data-sync="1" data-pair="end" data-sync-mb="30" '


# ── 줄 간격·글꼴: 서버와 머리 인라인 ─────────────────────────────────────────

def test_specs_and_root_attrs():
    g, f = defaults.spec("view.talk_gap"), defaults.spec("view.talk_font")
    assert (g.group, g.scope, g.default) == (f.group, f.scope, "3") == ("view", "person", "3")
    assert [k for k, _n in g.options] == ["1", "2", "3", "4", "5"]
    assert f.default == "pretendard" and [k for k, _n in f.options] == ["pretendard", "noto", "notocjk", "plex"]
    a = view.root_attrs(dict(view.factory(), talk_gap=5, talk_font="plex"))
    assert ' data-talk-gap="5" data-talk-font="plex"' in a
    bad = view.root_attrs(dict(view.factory(), talk_gap="9", talk_font='x" onload="'))
    assert ' data-talk-gap="3" data-talk-font="pretendard"' in bad


def test_state_reads_and_folds_bad_values():
    conn = tracker.connect()
    try:
        people.pref_set(conn, "view.talk_gap", None, "5")
        people.pref_set(conn, "view.talk_font", None, "nope")
        st = view.state(conn, None)
        assert st["talk_gap"] == 5 and st["talk_font"] == "pretendard" and st["at"]
    finally:
        for k in ("view.talk_gap", "view.talk_font"):
            people.pref_clear(conn, k, None)
        conn.close()


def test_boot_takes_the_device_copy_only_for_keys_it_has():
    """배포 앞의 기기 사본에는 두 키가 없다 — 사본이 이기는 때에도 그 키는 서버 값이다."""
    srv = dict(BOOT_SERVER, **{"data-talk-gap": "4", "data-talk-font": "plex"})
    old = "store['wd.view'] = JSON.stringify({theme:'term-hc', fz_desk:20, fz_phone:20, pending:[], at:'2026-12-11T20:00:00', srv:'2026-12-11T20:00:00'})"
    r = _boot(old, srv)
    assert r["a"]["data-theme"] == "term-hc" and (r["a"]["data-talk-gap"], r["a"]["data-talk-font"]) == ("4", "plex")
    r = _boot(old.replace("pending:", "talk_gap:2, talk_font:'noto', pending:"), srv)
    assert (r["a"]["data-talk-gap"], r["a"]["data-talk-font"]) == ("2", "noto")


# ── 줄 간격·글꼴: web/view.js ────────────────────────────────────────────────

def test_js_sets_root_and_posts_one_key_each():
    r = _run("wdView.stepGap(1); await settle(); wdView.setFont('plex')")
    bodies = [c["body"] for c in r["calls"]]
    assert len(bodies) == 2 and "view_talk_gap=4" in bodies[0] and "view_talk_font=plex" in bodies[1]
    assert (r["a"]["data-talk-gap"], r["a"]["data-talk-font"]) == ("4", "plex")
    assert r["store"]["talk_gap"] == 4 and r["store"]["talk_font"] == "plex" and r["store"]["pending"] == []


def test_js_steps_stop_at_the_ends_and_bad_values_are_dropped():
    r = _run("for (var i = 0; i < 9; i++) wdView.stepGap(1); X.hi = wdView.get().talk_gap; for (i = 0; i < 9; i++) wdView.stepGap(-1);"
             " X.lo = wdView.get().talk_gap; wdView.setGap(7); wdView.setFont('comic'); X.t = wdView.gapText(3)")
    assert r["x"] == {"hi": 5, "lo": 1, "t": "넓게 3/5"} and r["got"]["talk_gap"] == 1 and r["got"]["talk_font"] == "pretendard"


def test_js_locked_keys_do_not_move():
    r = _run("wdView.stepGap(1); wdView.bumpGap(1); wdView.setFont('noto')", attrs={"data-view-lock": "view.talk_gap view.talk_font"})
    assert r["calls"] == [] and r["got"]["talk_gap"] == 3 and r["got"]["talk_font"] == "pretendard"
    assert r["got"]["lock"] == {"theme": False, "fz": False, "gap": True, "font": True}


def test_js_holder_runs_around_every_change():
    """대화 면이 건넨 읽던 줄 지킴은 뿌리가 바뀌기 앞에 재고 뒤에 되돌린다. 던져도 값은 걸린다."""
    r = _run("X.log = []; wdView.holdBy(function(){ X.log.push('재기 ' + root.attrs['data-talk-gap']);"
             " return function(){ X.log.push('되돌리기 ' + root.attrs['data-talk-gap']); }; }); wdView.stepGap(1);"
             " wdView.holdBy(function(){ throw new Error('x'); }); wdView.stepGap(1)")
    assert r["x"]["log"] == ["재기 3", "되돌리기 4"] and r["a"]["data-talk-gap"] == "5"


def test_js_tables_match_python():
    src = ui.VIEW_JS
    gaps = re.findall(r"\[(\d), '([^']+)'\]", re.search(r"var GAPS = (\[\[.*?\]\])", src).group(1))
    fonts = re.findall(r"\['(\w+)', '([^']+)'\]", re.search(r"var FONTS = (\[\[.*?\]\])", src).group(1))
    assert [(int(a), b) for a, b in gaps] == list(view.TALK_GAPS) and fonts == list(view.TALK_FONTS)
    assert f"GAP_DEF = {view.GAP_DEF};" in src


# ── CSS ──────────────────────────────────────────────────────────────────────

def test_css_knows_the_values_that_differ_from_the_old_look():
    """`wide` 폭, 간격 1, `noto` 글꼴은 규칙이 없어야 옛 꼴 그대로다."""
    css = _css()
    assert set(re.findall(r"\[data-width=(\w+)\]", css)) == {"mid", "short"}
    assert set(re.findall(r':root\[data-talk-gap="(\d)"\]\{', css)) == {"2", "3", "4", "5"}
    assert set(re.findall(r"\[data-talk-font=(\w+)\]", css)) == {"pretendard", "plex", "notocjk"}


def test_gap_steps_grow_and_keep_the_order_of_spaces():
    """단계가 오를수록 모든 값이 커지고, 단계마다 목록 < 문단 < 소제목 앞이다."""
    steps = [dict(re.findall(r"--(g\w):([\d.]+)", m)) for m in re.findall(r':root\[data-talk-gap="\d"\]\{([^}]*)\}', _css())]
    assert [s["gl"] for s in steps] == ["1.55", "1.65", "1.8", "2"]
    for k in ("gl", "gp", "gi", "gh", "gb", "gr"):
        v = [float(s[k]) for s in steps]
        assert v == sorted(set(v)), k
    assert all(float(s["gi"]) < float(s["gp"]) < float(s["gh"]) for s in steps)


def test_gap_touches_only_session_text_and_scales_with_the_size_knob():
    """간격 규칙은 흐름의 세션 글에만 걸리고, 길이는 모두 `--zk` 를 곱한다 — 글자 크기 손잡이와 어긋나지 않게."""
    rules = [r.strip() for r in re.findall(r"[^{}]+\{[^{}]*\}", _css()) if "[data-talk-gap]" in r]
    assert len(rules) >= 8
    for r in rules:
        sel, body = r.split("{", 1)
        assert sel.startswith(GAP_ON), sel
        assert "px" not in body, body
        for prop, val in re.findall(r"(margin[\w-]*|font-size):([^;}]+)", body):
            assert "var(--zk)" in val, (prop, val)


# ── 키 ───────────────────────────────────────────────────────────────────────

def test_gap_keys_are_listed_and_reach_the_layer():
    rows = {k.keys: k for k in keytable.ROWS if k.keys[0] == "Alt" and "대화 줄 간격" in k.d}
    assert set(rows) == {("Alt", "-"), ("Alt", "=")}
    keys, desk = ui._web("keys.js"), ui._web("desk.js")
    assert "if(gapKey(e,editing)){e.preventDefault();return;}" in keys
    assert keys.index("if(gapKey(e,editing))") < keys.index("if(editing||mod||e.altKey)return;")
    for code in ("Equal", "Minus", "NumpadAdd", "NumpadSubtract"):
        assert code in keys.split("var GAP_KEY=")[1].split("}")[0] and code in desk


def test_pretendard_keeps_line_width():
    """프리텐다드의 0 은 노토보다 넓어 ch 로 묶으면 줄이 길어진다 — 세 폭 모두 노토 ch(0.572em)로 옮긴 em 값이고, 고정폭 글꼴이 이기는 터미널 테마는 뺀다."""
    got = dict(re.findall(r":root\[data-talk-font=pretendard\]:not\(\[data-theme\^=term\]\) #sessionchat\.talk(?:\[data-width=(\w+)\])?\{--talkw:([\d.]+)em\}", _css()))
    assert set(got) == {"", "mid", "short"}
    for k, ch in (("", 160), ("mid", 120), ("short", 90)):
        assert abs(float(got[k]) / ch - 0.572) < 0.002, k


def test_line_height_covers_every_text_block_the_renderer_makes():
    """렌더러가 글을 바로 담는 덩어리는 모두 줄 간격 규칙에 든다 — 인용문은 안에 `<p>` 가 없어 빠졌었다."""
    import mdrender
    h = mdrender.md_html("# 큰\n\n### 작은\n\n글\n\n- 항목\n\n1. 차례\n\n> 인용\n")
    blocks = set(re.findall(r"<(p|li|blockquote|h[1-6])\b", h))
    assert {"p", "li", "blockquote"} <= blocks
    sel = re.search(re.escape(GAP_ON) + r" :is\(([^)]*)\)\{line-height:var\(--gl\)", _css()).group(1).split(",")
    assert blocks <= set(sel), blocks - set(sel)


def test_font_guard_keeps_the_line_until_the_file_lands():
    """글꼴 파일이 닿아 흐름 높이가 바뀌면 되돌리고, 사람이 굴리면 다시 재고, 다 받으면 놓는다(실제 브라우저 확인은 `tests/live/talk-fontswap.mjs`)."""
    js = open(ui.__file__.replace("ui.py", "web/talkzoom.js"), encoding="utf-8").read()
    assert "w.holdBy(held)" in js and "return function(){ back(); guard(back); };" in js
    assert "'loadingdone'" in js and "e.target.scrollTop === mine" in js
