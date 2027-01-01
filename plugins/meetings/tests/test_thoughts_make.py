"""「아이디어」 목록이 묶음에서 읽는 것(`thoughts_make`, 이슈 #20897 판 2 작업 5) — 글만 써진 녹음은 남은 일로 서 있고, 행은 그 묶음의 살펴보는 화면으로
간다. 고른 것 줄이 미리 보이는 건수는 서버가 묶는 건수와 같아야 한다. 자리는 `isolate` 의 임시 폴더고 진짜 세션은 안 띄운다."""
import html as html_
import json
import os
import re
import time

import pytest

import ideabatch
import ideamake
import memos
import memounits
import thoughts
import thoughts_make as tk
import thoughts_page as tp
import thoughts_work as tw
import tidy
import tracker
import went
from test_ideabatch import A, B, C, TA, TB, TC, live, made, one_text, ran, start, write  # noqa: F401 — live·ran 은 픽스처다
from test_sessionchat_js import _node
from test_thoughts_work import issue
from test_tidy import setting, thought
from test_went import _memo

D = "261226_170000"


def draw(**q):
    code, body, *_ = tp.page("/thoughts", {k: [str(v)] for k, v in q.items()}, token="tok")
    assert code == 200
    return body


def row(html, rid):
    return re.search(rf'<article class="[^"]*" id="{re.escape(rid)}".*?</article>', html, re.S).group(0)


def todo():
    return re.findall(r'<article class="[^"]*" id="([0-9a-f]{32})"', draw(view="todo"))


def say(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", re.sub(r'<span class="msr[^>]*>[^<]*</span>', "", html))).strip()


def root(html):
    return html_.unescape(re.search(r'<div class="th[^"]*" id="th"[^>]*>', html).group(0))


def three(ran, live):
    """녹음 셋을 하나씩 따로 쓴 묶음."""
    rids = [thought("가", A), thought("나", B), thought("다", C)]
    bid = start(rids)
    write(ran[-1], ("첫째", TA), ("둘째", TB), ("셋째", TC), live=live)
    return rids, bid


def off(u):
    went.add([went.row(*went.find(u), "off")])


BROKEN = lambda: open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w").write("{깨짐")  # noqa: E731


# ── 할 거리에서 빠지는 때(설계서 4.7) ──────────────────────────────────────


def test_글만_써진_녹음은_남은_일이다(ran, live):
    (a, b, c), bid = three(ran, live)
    assert sorted(todo()) == sorted((a, b, c))
    r = row(draw(view="todo"), a)
    assert "이슈 글 다 씀 · 이슈는 아직 없다" in say(r)
    made([{"rid": a}])
    assert a not in todo() and "이슈는 아직 없다" not in say(row(draw(), a))
    off(memounits.uid(ran[0], "둘째"))
    assert todo() == [c]


def test_글이_여럿이면_모두_갈_곳이_정해져야_빠진다(ran, live):
    a = thought("가", A)
    _mid, u = one_text(a, ran, live)
    _memo("20261226-190000-aa", "# 글\n\n## 다시 쓴 글\n글\n", thoughts=[a], recs=[a], one=True)
    thoughts.add_memo(a, "20261226-190000-aa", "x")
    off(u)
    assert todo() == [a]
    off(memounits.uid("20261226-190000-aa", "다시 쓴 글"))
    assert todo() == []


def test_주제로_나눈_정리는_지금처럼_빠진다(ran, live):
    a = thought("가", A)
    mid = tidy.start([a], tidy.reader()["key"], "t1")
    live.add(mid)
    assert todo() == [a]
    write(mid, ("주제", TA), live=live)
    assert todo() == []


def test_이슈를_지우면_돌아온다(ran, live):
    a = thought("가", A)
    n = made([{"rid": a}])
    assert todo() == []
    conn = tracker.connect()
    try:
        tracker.delete(conn, n)
    finally:
        conn.close()
    assert todo() == [a]


@pytest.mark.parametrize("second, back", [(None, True), ("off", False), ("issue", False)])
def test_메모를_지우면_남은_주제가_있는_녹음만_돌아온다(ran, live, second, back):
    a = thought("가", A)
    mid = tidy.start([a], tidy.reader()["key"], "t1")
    live.add(mid)
    write(mid, ("첫 주제", TA), ("둘째 주제", TB), live=live)
    first, other = (memounits.uid(mid, u.key) for u in went.of_memo(mid))
    went.add([went.row(*went.find(first), "issue", issue=issue("첫 주제"))])
    if second:
        went.add([went.row(*went.find(other), second, **({"issue": issue("둘째")} if second == "issue" else {}))])
    assert todo() == []
    memos.handle_delete(mid)
    assert todo() == ([a] if back else [])


def test_자기_이슈가_있는_녹음은_메모를_지워도_안_돌아온다(ran, live):
    a = thought("가", A)
    mid = tidy.start([a], tidy.reader()["key"], "t1")
    live.add(mid)
    write(mid, ("주제", TA), live=live)
    made([{"rid": a}])
    memos.handle_delete(mid)
    assert todo() == []


def press(name, *ids):
    code, body, *_ = getattr(tp, "post_" + name)("/thoughts/" + name, {"pick": list(ids)})
    assert code == 200, body
    return json.loads(body)["done"]


def gone(mid):
    conn = tracker.connect()
    try:
        view = went.view(conn)
    finally:
        conn.close()
    return {u.key: (view.of(mid, u) or {}).get("act") for u in went.of_memo(mid)}


def test_일_아님은_그_녹음만으로_쓴_글의_주제도_정하고_되돌리면_둘_다_돌아온다(ran, live):
    (a, b, c), bid = three(ran, live)
    assert press("off", a) == []                    # 안 끝난 묶음에 든 동안은 두지 않는다
    assert ideabatch.edit(bid, 1, out=True)         # 살펴보는 화면에서 뺀 건의 글은 써진 채 남는다
    assert press("off", a) == [a]
    assert gone(ran[0]) == {"첫째": "off", "둘째": None, "셋째": None} and sorted(todo()) == sorted((b, c))
    assert press("back", a) == [a]
    assert gone(ran[0]) == {"첫째": None, "둘째": None, "셋째": None} and sorted(todo()) == sorted((a, b, c))
    d = thought("라", D)
    mid = one_text(d, ran, live)[0]
    press("off", d)
    assert list(gone(mid).values()) == ["off"]
    press("back", d)
    assert list(gone(mid).values()) == [None]


def test_일_아님은_다른_녹음도_든_주제와_따로_정한_주제를_안_건드린다(ran, live):
    a, b = thought("가", A), thought("나", B)
    both, alone = "20261226-190000-aa", "20261226-190000-bb"
    for mid, recs, body in ((both, [a, b], "## 둘을 묶은 글\n글\n"), (alone, [a], "## 남은 글\n글\n\n## 따로 뺀 글\n글\n")):
        _memo(mid, "# 글\n\n" + body, thoughts=recs, recs=recs, one=True)
        for rid in recs:
            thoughts.add_memo(rid, mid, "x")
    off(memounits.uid(alone, "따로 뺀 글"))
    press("off", a)
    assert gone(both) == {"둘을 묶은 글": None} and gone(alone) == {"남은 글": "off", "따로 뺀 글": "off"}
    press("back", a)
    assert gone(alone) == {"남은 글": None, "따로 뺀 글": "off"}


# ── 행 ──────────────────────────────────────────────────────────────────────


def test_쓰는_중인_행은_살펴보는_화면으로_간다(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    r = row(draw(), a)
    page = f'href="/thoughts/make/{bid}"'
    assert re.search(rf'<a class="th-m run" {page}>.*?이슈 글 쓰는 중 · 이슈는 아직 없다', r)
    assert re.search(rf'<a class="th-lk" {page}>2건 살펴보고 만들기</a>', r)
    assert 'data-do="make"' not in r and 'data-do="raw"' not in r and f'href="/memos/{ran[0]}"' not in r and 'data-do="off"' not in r


def test_남은_건수가_단추에_선다(ran, live):
    (a, b, c), bid = three(ran, live)
    html = draw()
    link = f'<a class="th-lk" href="/thoughts/make/{bid}">%s살펴보고 만들기</a>'
    assert all(link % "3건 " in row(html, x) for x in (a, b, c))
    ideabatch.edit(bid, 1, out=True)
    html = draw()
    assert link % "2건 " in row(html, b) and bid not in row(html, a)
    # 뺀 건은 글이 있으니 그 글로 바로 간다
    u = memounits.uid(ran[0], "첫째")
    assert f'data-do="make" data-ids="{u}">살펴보고 만들기</button>' in row(html, a) and "이슈 글 다 씀 · 이슈는 아직 없다" in say(row(html, a))
    ideabatch.edit(bid, 2, out=True)
    assert link % "" in row(draw(), c)


def test_주제의_행도_그_묶음으로_간다(ran, live):
    _rids, bid = three(ran, live)
    html = draw(view="done")
    u = memounits.uid(ran[0], "둘째")
    assert f'<a class="th-lk th-mk" href="/thoughts/make/{bid}">3건 살펴보고 만들기</a>' in row(html, u)
    _memo("20261226-190000-aa", "# 글\n\n## 다른 주제\n글\n")
    other = memounits.uid("20261226-190000-aa", "다른 주제")
    assert '<button type="button" class="th-lk th-mk" data-do="make">살펴보고 만들기</button>' in row(draw(view="done"), other)


def test_못_쓴_행은_그_화면으로_간다(ran, live):
    a, b = thought("가", A), thought("나", B)
    bid = start([a, b])
    live.clear()
    r = row(draw(), a)
    assert "이슈 글을 못 썼다 · 이슈는 아직 없다" in say(r) and f'href="/thoughts/make/{bid}">2건 살펴보고 만들기</a>' in r
    assert 'data-do="rerun"' not in r and 'data-do="raw"' not in r
    assert ideabatch.load(bid)["mid"] == ran[0]                     # 알리기 전에는 거두지 않는다 — 거두면 아무도 모른다
    memos._write_meta(ran[0], {**memos.load_meta(ran[0]), "told": 1})
    r = row(draw(), a)
    assert not ideabatch.load(bid)["mid"] and "이슈 글을 못 썼다 · 이슈는 아직 없다" in say(r)


def test_못_만든_건은_그렇다고_한다(ran, live):
    (a, _b, _c), bid = three(ran, live)
    ideabatch.refresh(bid)
    with ideabatch.changing(bid) as x:
        x["items"][0]["why"] = "팀 서버가 답하지 않았다"
    html = draw()
    assert "이슈를 못 만들었다 · 이슈는 아직 없다" in say(row(html, a)) and say(html).count("이슈를 못 만들었다") == 1


def test_글이_없는_행의_단추는_글을_쓴다(ran, live):
    a = thought("가", A)
    r = row(draw(), a)
    assert r.count('data-do="make"') == 2 and re.findall(r'data-do="make">(?:<span[^>]*>add_task</span>)?([^<]*)</button>', r) == ["이슈 글 쓰기"] * 2
    setting("thoughts.issue_text", "raw")
    assert re.findall(r'data-do="make">(?:<span[^>]*>add_task</span>)?([^<]*)</button>', row(draw(), a)) == ["살펴보고 만들기"] * 2


def test_화면_어디에도_단추_이슈로가_없다(ran, live):
    three(ran, live)
    thought("라", D)
    _memo("20261226-190000-aa", "# 글\n\n## 다른 주제\n글\n\n## 액션 아이템\n- [ ] 할 일\n")
    for view in ("", "todo", "done", "issue", "fail"):
        html = draw(view=view)
        assert not re.search(r">\s*이슈로\s*</(button|a)>", html) and "「이슈로」" not in re.sub(r"<(script|style)>.*?</\1>", "", html, flags=re.S), view
        assert 'data-do="issue"' not in html and 'data-do="issueall"' not in html


def test_메모_상세는_새_이슈_창_그대로다():
    mid = "20261226-190000-aa"
    _memo(mid, "# 글\n\n## 다른 주제\n글\n")
    html = tp.memo_part(mid, memos.load_meta(mid), tw.book(), "tok")
    assert 'data-do="issue">이슈로</button>' in html and 'data-do="issueall"' in html and 'data-do="make' not in html and "data-th-two" not in html


def test_기록을_못_읽어도_녹음은_남은_일이다(ran, live):
    (a, _b, _c), _bid = three(ran, live)
    BROKEN()
    html = draw(view="todo")
    assert 'data-do="make"' not in html and a in html


# ── 묶음째 도는 글(「정리한 것」 맨 위) ─────────────────────────────────────


def test_하나로_묶어_쓰는_중(ran, live):
    _memo("20261226-190000-aa", "# 글\n\n## 다른 주제\n글\n")
    u = memounits.uid("20261226-190000-aa", "다른 주제")
    a = thought("가", A)
    bid = start([a, u], "one")
    html = draw(view="done")
    r = row(html, f"w-{ran[0]}")
    assert f'href="/thoughts/make/{bid}"' in r and "이슈 글 쓰는 중 · 이슈는 아직 없다" in say(r) and ">살펴보고 만들기</a>" in r and 'data-do="raw"' not in r
    assert f'<a class="th-is" href="/thoughts/make/{bid}">' in row(html, u) and "묶는 중" in row(html, u)


# ── 고른 것 줄 ──────────────────────────────────────────────────────────────


def test_고른_것_줄의_마크업():
    thought("가", A)
    html = draw()
    bar = html[html.index("<div class=\"th-bar\""):]
    bar = bar[:bar.index("<script")]
    acts = re.findall(r'<button type="button" class="(btn[^"]*)" data-do="(\w+)"[^>]*>([^<]*)</button>', bar)
    assert [(d, t) for _c, d, t in acts] == [("redo", ""), ("stop", "그만"), ("wipe", "지우기"), ("offall", "일 아님"), ("go", "정리"), ("makeall", "이슈 글 쓰기")]
    assert [d for c, d, _t in acts if "ghost" not in c and "danger" not in c] == ["makeall"]
    assert re.findall(r'<input type="radio" name="th-many" value="(\w+)"[^>]*><b>([^<]*)</b>', bar) == [("each", "하나씩 따로"), ("one", "하나로 묶기")]
    assert 'role="radiogroup" aria-label="몇 건으로 만드나"' in bar
    menu = bar[bar.index('class="rowmenu'):bar.index("</details>")]
    assert re.findall(r'data-do="(\w+)"', menu) == ["wipe", "offall"]       # 폰의 ⋯


def test_설정이_뿌리에_실린다():
    thought("가", A)
    assert 'data-many="each"' in root(draw()) and 'data-open="window"' in root(draw())
    setting("thoughts.issue_many", "last")
    assert 'data-many="last"' in root(draw())


# ── 누르기 전의 수는 서버가 묶는 수다 ──────────────────────────────────────

STAGE = "var window = globalThis; globalThis.addEventListener = function(){}; globalThis.document = {addEventListener: function(){}};\n"


def entries(html):
    """화면이 아는 것 — 행의 속성으로 지은 고른 것(`thoughts.js` 의 `entry`)."""
    out = {}
    for art in re.findall(r"<article [^>]*>", html):
        d = dict(re.findall(r'data-([a-z]+)="([^"]*)"', art))
        if d.get("pick") == "1":
            out[d["rid"]] = [d["rid"], d["when"], int(d["at"]), 3 if " data-call" in art else {"unit": 2, "text": 1}.get(d["kind"], 0),
                             [int(x) for x in d.get("made", "").split(",") if x], d.get("own", "")]
    return out


def guess(picks, many, raw=False):
    """화면이 누르기 전에 세는 것."""
    html = draw()
    have = {**entries(draw(view="done")), **entries(html)}
    jobs = json.loads(re.search(r"data-jobs='([^']*)'", root(html)).group(1))
    return _node(STAGE + tk.JS + "\nconsole.log(JSON.stringify(wdPick.count("
                            + ", ".join(map(json.dumps, ([have[p] for p in picks], jobs, raw))) + ")));")[many], [have[p] for p in picks]


def same(picks, many, **kw):
    """화면의 수와 서버가 묶은 수, 세션이 뜨나가 같다."""
    said, _xs = guess(picks, many, **kw)
    runs = len(memos.list_memos())
    try:
        b = ideabatch.load(start(picks, many))
    except tidy.NoTidy as e:
        assert e.word == "none" and said["n"] == 0, (said, e.message)
        return said
    assert said["n"] == len(ideabatch.left(b)) and said["write"] == (len(memos.list_memos()) > runs), (said, b)
    return said


def test_센_수와_묶는_수가_같다(ran, live):
    a, b, c, d = thought("가", A), thought("나", B), thought("다", C), thought("라", D)
    assert same([a], "each") == {"n": 1, "first": 1, "write": True}
    assert same([a, b, c], "each")["n"] == 3 and same([a, b, c], "one")["n"] == 1
    made([{"rid": a}])
    assert same([a, b, d], "each")["n"] == 2                    # 이미 이슈인 것은 빠진다
    assert same([a], "each")["n"] == 0


def test_글이_있는_것과_그_주제를_함께_골라도_한_건이다(ran, live):
    a, b = thought("가", A), thought("나", B)
    _mid, u = one_text(a, ran, live)
    assert same([a, u], "each") == {"n": 1, "first": 1, "write": False}
    assert same([a, u, b], "each") == {"n": 2, "first": 2, "write": True}
    assert same([a, b], "one")["write"] is True


def test_안_끝난_묶음을_다시_고르면_그_묶음의_남은_수다(ran, live):
    rids, bid = three(ran, live)
    ideabatch.refresh(bid)
    ideabatch.edit(bid, 1, out=True)
    assert same(rids, "each") == {"n": 2, "first": 3, "write": False} and len(ideabatch._every()) == 1
    assert same(rids, "one")["n"] == 1 and len(ideabatch._every()) == 2


def test_쓰는_중인_것을_다시_고르면_새로_안_쓴다(ran, live):
    a, b = thought("가", A), thought("나", B)
    start([a, b])
    assert same([a, b], "each") == {"n": 2, "first": 2, "write": False} and len(ran) == 1


def test_받아쓴_그대로면_안_쓴다(ran, live):
    setting("thoughts.issue_text", "raw")
    a, b = thought("가", A), thought("나", B)
    _mid, u = one_text(a, ran, live)
    assert same([a, b], "each", raw=True) == {"n": 2, "first": 2, "write": False}
    assert same([a, u], "each", raw=True)["n"] == 2             # 받아쓴 글과 써진 글은 다른 글이다


def test_묶은_이슈의_녹음은_다시_만들_수_있다(ran, live):
    """여럿을 묶은 이슈는 그 녹음 하나의 이슈가 아니다 — 서버가 다시 묶으니 화면도 뺀다고 하지 않는다."""
    a, b = thought("가", A), thought("나", B)
    made([{"rid": a, "solo": False}, {"rid": b, "solo": False}])
    assert same([a, b], "each")["n"] == 2


def test_글이_빈_녹음은_세지_않는다(ran, live):
    a, b = thought("가", A), thought("  ", B)
    assert same([a, b], "each")["n"] == 1


def test_날짜_머리의_모두도_같은_것을_안다(ran, live):
    a, b = thought("가", A), thought("나", B)
    _mid, u = one_text(a, ran, live)
    n = made([{"rid": b}])
    html = draw()
    got = {x[0]: x for x in json.loads(re.search(r"data-th-day[^>]*data-ids='([^']*)'", html, re.S).group(1))}
    assert got[a][4:] == [[], u] and got[b][4:] == [[n], "x"]
    assert entries(html)[a] == got[a] and entries(html)[b] == got[b]


# ── 지우기까지의 줄 ─────────────────────────────────────────────────────────


def _done(rids, bid, **over):
    made([{"rid": r} for r in rids])
    with ideabatch.changing(bid) as b:
        b["rounds"] = [{"nos": [1], "launch": False, "at": 1, "end": 2, "cut": False, "made": [1], "rids": rids, "due": 0, "kept": False, "done": [],
                        "stay": [], **over}]


def test_세는_묶음이_있으면_줄이_선다(ran, live):
    rids, bid = three(ran, live)
    soon = lambda: re.search(r'<div class="th-soon" data-th-soon>(.*?)</div><div class="th-bar"', draw(), re.S).group(1)  # noqa: E731
    assert soon() == ""
    _done(rids, bid)
    assert f'data-soon="new" data-bid="{bid}" hidden' in soon()
    _done(rids, bid, due=time.time() + 8)
    assert "녹음 3건을" in soon() and 'data-do="keep"' in soon()
    _done(rids, bid, kept=True)                                 # 남겨 둔 것은 「이슈가 된 것」의 줄이 맡는다
    assert soon() == ""


# ── 알림으로 온 길 `?make=` ─────────────────────────────────────────────────


def test_알림은_그_묶음의_화면으로_보낸다(ran, live):
    _rids, bid = three(ran, live)
    got = tp.page("/thoughts", {"make": [ran[0]]}, token="tok")
    assert got[0] == 302 and dict(got[3])["Location"] == f"/thoughts/make/{bid}"
    os.remove(ideabatch._path(bid))                             # 묶음은 14일 뒤 지워진다
    assert f'data-make="{",".join(memounits.uid(ran[0], t) for t in ("첫째", "둘째", "셋째"))}"' in root(draw(make=ran[0]))


# ── 걷은 것 ─────────────────────────────────────────────────────────────────


def test_저절로_여는_길과_장부가_없다():
    with open(os.path.join(os.path.dirname(tp.__file__), "web", "thoughts.js"), encoding="utf-8") as f:
        js = f.read()
    for gone in ("ripe", "onces", "settled(", "tag(", "mine", "/thoughts/issue'", "calm("):
        assert gone not in js, gone


@pytest.mark.parametrize("many, n", [("each", 2), ("one", 1)])
def test_두_번_눌러도_묶음은_하나다(ran, live, many, n):
    a, b = thought("가", A), thought("나", B)
    assert start([a, b], many) == start([b, a], many) and len(ran) == 1 and ideamake.countdown(ideabatch._every()[0], 0) is None
    assert issue() and len(ideabatch.left(ideabatch._every()[0])) == n
