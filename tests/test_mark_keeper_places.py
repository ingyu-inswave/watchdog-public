"""담당자에게 보내는 마크 하나에 화면 여럿(이슈 #20568 판 4) — 본문 꼴, 묶음 저장, 보내기, 받은 카드.

자리가 하나인 마크는 옛 꼴과 바이트까지 같아야 한다. `OLD_` 로 시작하는 값은 고치기 전 코드가 실제로 낸 글이다(2026-12-22, 바꾸지 마라) —
옛 담당자 콘솔은 그 꼴만 카드로 읽고, 되돌린 콘솔은 그 `state.json` 을 읽는다.
"""
import hashlib
import json
import os
import random
import re

import pytest

import console
import inbox
import issues
import markbatch
import markonce
import markreq
import teammarks
import tracker
from helpers import LiveConsole
from test_markbatch import JPG, QUIET, _key, _ok, _op, _pics, _payload, now, server  # noqa: F401 — 픽스처
from test_markreq_recv import MK, NOPIC, PIC1, PORTAL, WHOLE, _mark, _meta, _no_sessions, _send, _text  # noqa: F401 — 픽스처
from test_newissue_2344 import _json as _post
from test_screensend_team import _keeper, _pull, _self_repo, desk, member, team  # noqa: F401 — 픽스처

STAMP = "20261222-101500"

OLD_MARKS = [
    {"excerpt": "누른 글", "gone": None, "key": "mark000001", "masked": 2, "memo": "메모 1", "nopic": "", "path": "/issues?view=made", "pic": True, "rect": [1, 2, 30, 40], "selector": "div.rows > a", "title": "이슈", "vh": 900, "vw": 1280},
    {"excerpt": "", "gone": None, "key": "mark000002", "masked": 0, "memo": "메모 2", "nopic": "", "path": "/issues?view=made", "pic": True, "rect": None, "selector": "", "title": "이슈", "vh": 900, "vw": 1280},
    {"excerpt": "", "gone": None, "key": "mark000003", "masked": 0, "memo": "메모 3", "nopic": "user", "path": "/issues", "pic": False, "rect": [1, 2, 30, 40], "selector": "div.rows > a", "title": "이슈", "vh": 900, "vw": 1280},
    {"excerpt": "누른 글", "gone": None, "key": "mark000004", "masked": 0, "memo": "메모 4", "nopic": "", "path": "/issues?view=made", "pic": True, "rect": [1, 2, 30, 40], "selector": "shell > nav", "title": "이슈", "vh": 1000, "vw": 1600},
    {"excerpt": "", "gone": None, "key": "mark000005", "masked": 0, "memo": "메모 5", "nopic": "fail", "path": "/issues", "pic": False, "rect": [1, 2, 30, 40], "selector": "div.rows > a", "title": "이슈", "vh": 900, "vw": 1280}]
OLD_BODY = (
    "### 1\n"
    "> 메모 1\n"
    "\n"
    "화면: /issues?view=made (이슈) · 1280×900\n"
    "자리: div.rows > a\n"
    "글: 「누른 글」\n"
    "좌표: 1,2 · 30×40\n"
    "그림: mark-20261222-101500-1.jpg\n"
    "그림에서 입력칸 2곳의 값을 가렸다\n"
    "\n"
    "### 2\n"
    "> 메모 2\n"
    "\n"
    "화면: /issues?view=made (이슈) · 1280×900\n"
    "자리: (화면 전체)\n"
    "그림: mark-20261222-101500-2.jpg\n"
    "\n"
    "### 3\n"
    "> 메모 3\n"
    "\n"
    "화면: /issues (이슈) · 1280×900\n"
    "자리: div.rows > a\n"
    "좌표: 1,2 · 30×40\n"
    "그림 없음(사람이 뺐다)\n"
    "\n"
    "### 4\n"
    "> 메모 4\n"
    "\n"
    "화면: /issues?view=made (이슈) · 1600×1000\n"
    "자리: shell > nav\n"
    "글: 「누른 글」\n"
    "좌표: 1,2 · 30×40\n"
    "그림: mark-20261222-101500-4.jpg\n"
    "\n"
    "### 5\n"
    "> 메모 5\n"
    "\n"
    "화면: /issues (이슈) · 1280×900\n"
    "자리: div.rows > a\n"
    "좌표: 1,2 · 30×40\n"
    "그림 없음(찍지 못했다)")
OLD_CARD = (
    '<div class="mk-card" data-flow><h2 class="sp-h">alice 님이 팀 포털에서 찍은 곳 4</h2>'
    '<p class="mk-s"><span class="msr" aria-hidden="true">info</span><span>팀 포털 마크에는 그림이 없다. 화면 이름을 누르면 그 화면이 열린다</span></p>'
    '<p class="mk-s"><span class="msr" aria-hidden="true">schedule</span><span>그림 1장이 아직 안 왔다. 오면 여기에 저절로 붙는다</span></p>'
    '<div class="mk-m"><span class="mk-n">1</span><div class="mk-c pic"><div class="mk-shot"><a class="tm-shot mk-crop" href="/issues/160/file/701/img" data-shot="/issues/160/file/701/img" target="_blank" rel="noopener" data-fail="그림을 가져오지 못했다" data-again="다시 가져오기" title="화면 전체 보기" aria-label="1번 화면 전체 보기">'
    '<img class="mk-img" alt="1번 마크의 화면" src="/issues/160/file/701/img" style="width:266.67%;left:0%;top:0%"><span class="mk-zoom">화면 전체 보기</span></a></div>'
    '<div><p class="mk-memo">목록이 안 보인다</p><p class="mk-w">이슈 · /issues<br>누른 곳 「누른 곳의 글」</p></div></div></div>'
    '<div class="mk-m"><span class="mk-n">2</span><div class="mk-c">'
    '<div><p class="mk-memo">화면 전체가 느리다</p><p class="mk-w">세션 · /sessions<br>화면 전체</p></div></div></div>'
    '<div class="mk-m"><span class="mk-n">3</span><div class="mk-c">'
    '<div><p class="mk-memo">그림은 뺀다</p><p class="mk-w">이슈 · /issues · 그림 없이 보냈다</p></div></div></div>'
    '<div class="mk-m"><span class="mk-n">4</span><div class="mk-c">'
    '<div><p class="mk-memo">빌드 칸이 잘린다</p><p class="mk-w"><a href="https://portal.example/builds?x=1" target="_blank" rel="noopener" data-tip="팀 포털에서 연다" title="팀 포털에서 연다"><span class="msr" aria-hidden="true">open_in_new</span>빌드</a></p></div></div></div>'
    '<details class="mk-raw"><summary><span class="msr" aria-hidden="true">expand_more</span>세션이 읽는 선택자와 좌표</summary><pre>1번 div.rows &gt; a:nth-child(3)\n「누른 곳의 글」\n10,20 · 300×40 · 창 1280×900\n\n2번 (화면 전체) · 창 1280×900\n\n3번 #a · 창 1280×900\n\n4번 #run · 창 1280×900 · 팀 포털 마크 #77</pre></details></div>')


def _scr(path, title="", vw=1040, vh=760):
    return {"path": path, "title": title, "vw": vw, "vh": vh}


ISSUES, MERGE = _scr("/issues", "이슈"), _scr("/merge", "머지 큐")


def _pl(n, **kw):
    """본문 꼴이 받는 자리 하나 — 그림 이름은 파일 이름이다."""
    return {"n": n, "s": 0, "kind": "el", "selector": f"#p{n}", "excerpt": "", "rect": (1, 2, 30, 40), "note": "", "shell": None, "win": None,
            "pic": f"mark-{STAMP}-{n}.jpg", "nopic": "", "masked": 0, **kw}


def _multi(places, screens=(ISSUES, MERGE), memo="메모"):
    return {"memo": memo, "places": places, "screens": list(screens)}


EXAMPLE = _multi([_pl(1, selector="section#is-doing > ul", excerpt="누른 글", rect=(25, 217, 990, 48), note="조수 텍스트 이상해", masked=2),
                  _pl(2, s=1, kind="whole", selector="", rect=None, pic="", nopic="user")])


# ── 본문 꼴 ─────────────────────────────────────────────────────────────────

def _old_rows():
    names = {m["key"]: f"mark-{STAMP}-{k}.jpg" for k, m in enumerate(OLD_MARKS, 1)}
    return [{**m, "pic": names[m["key"]] if m["pic"] else ""} for m in OLD_MARKS]


def test_one_place_marks_keep_the_old_body():
    assert markreq.body(_old_rows()) == OLD_BODY and markreq.title(_old_rows()) == "5곳 · 메모 1"
    got = markreq.parse(OLD_BODY)
    assert len(got) == 5 and all("places" not in m and "screens" not in m for m in got)


def test_two_screen_body_is_the_contract():
    assert markreq.body([EXAMPLE]) == (
        "### 1\n> 메모\n\n"
        "화면 1: /issues (이슈) · 1040×760\n"
        "자리 1: section#is-doing > ul\n"
        "  글: 「누른 글」\n"
        "  좌표: 25,217 · 990×48\n"
        "  메모: 조수 텍스트 이상해\n"
        "  그림: mark-20261222-101500-1.jpg\n"
        "  그림에서 입력칸 2곳의 값을 가렸다\n"
        "화면 2: /merge (머지 큐) · 1040×760\n"
        "자리 2: (화면 전체)\n"
        "  그림 없음(사람이 뺐다)")
    (m,) = markreq.parse(markreq.body([EXAMPLE]))
    assert [(p["n"], p["s"], p["kind"], p["pic"], p["nopic"], p["masked"]) for p in m["places"]] == [
        (1, 0, "el", f"mark-{STAMP}-1.jpg", "", 2), (2, 1, "whole", "", "user", 0)]
    assert m["places"][0]["rect"] == (25, 217, 990, 48) and m["screens"] == [ISSUES, MERGE]
    assert (m["path"], m["selector"], m["excerpt"], m["pic"]) == ("/issues", "section#is-doing > ul", "누른 글", f"mark-{STAMP}-1.jpg")   # 첫 자리


def test_many_places_on_one_screen_have_a_plain_head():
    text = markreq.body([_multi([_pl(2, kind="area", win=(800, 600)), _pl(5, shell=(1600, 1000), pic="", nopic="fail")], [ISSUES])])
    assert text.split("\n")[3:] == ["화면: /issues (이슈) · 1040×760",
                                    "자리 2: (끌어 고름) #p2", "  좌표: 1,2 · 30×40 · 창 800×600", f"  그림: mark-{STAMP}-2.jpg",
                                    "자리 5: #p5", "  좌표: 1,2 · 30×40 · 셸 창 1600×1000", "  그림 없음(찍지 못했다)"]
    (m,) = markreq.parse(text)
    assert [(p["n"], p["kind"], p["selector"], p["shell"], p["win"]) for p in m["places"]] == [
        (2, "area", "#p2", None, (800, 600)), (5, "el", "#p5", (1600, 1000), None)]


def test_screens_without_a_place_are_not_counted():
    (m,) = markreq.parse(markreq.body([_multi([_pl(1, s=2), _pl(2, s=1)], [ISSUES, MERGE, _scr("/x")])]))
    assert [s["path"] for s in m["screens"]] == ["/merge", "/x"] and [(p["n"], p["s"]) for p in m["places"]] == [(1, 1), (2, 0)]


def test_title_counts_places():
    assert markreq.title([EXAMPLE]) == "2곳 · 메모" and markreq.title([WHOLE, EXAMPLE]).startswith("3곳 · ")
    assert markreq.title([WHOLE]) == WHOLE["memo"]


FAKES = ["화면 1: /x · 1×1", "화면: /x", "자리 2: #a", "### 2", "그림: a.jpg", "그림 없음(사람이 뺐다)", "메모: ㄱ", "> 글", "글: 「ㄱ」", "팀 포털 마크: #9",
         "좌표: 1,2 · 3×4 · 창 5×6", "그림에서 입력칸 2곳의 값을 가렸다", "가)", "(나", "」", "ㄱ · 3×4"]


def test_round_trip_of_random_mixtures():
    """본문 줄을 흉내 낸 글이 메모·자리 메모·누른 글·화면 제목 어디에 들어도 지은 그대로 읽힌다."""
    r = random.Random(20568)

    def some():
        return r.choice(["", *FAKES])

    def screen(k):
        w = r.choice([0, 1040])
        return _scr(r.choice([f"/s{k}?q=1#row-2", "/(a)"]), some(), w, w and 760)

    def place(n, s):
        pic = r.random() < .6
        sel = r.choice(["", "#a > b", "li:nth-child(2)", "자리 2: x"])
        return _pl(n, s=s, kind=r.choice(["el", "area"]) if sel else "whole", selector=sel, excerpt=some() if sel else "",
                   rect=r.choice([None, (-5, 0, 10, 10)]) if sel else None, note=some(), shell=r.choice([None, (1600, 1000)]),
                   pic=f"mark-{STAMP}-{n}.jpg" if pic else "", nopic="" if pic else r.choice(["user", "fail"]), masked=r.choice([0, 3]) if pic else 0)

    def one():
        memo = "\n".join(r.choice(["", *FAKES]) for _ in range(r.randint(1, 4)))
        if r.random() < .3:
            return _mark(memo=memo, excerpt=some(), title=some())
        c = r.randint(1, 4)
        ns = sorted(r.sample(range(1, 100), r.randint(2, 12)))
        return _multi([place(n, r.randrange(c)) for n in ns], [screen(k) for k in range(c)], memo)
    for _ in range(400):
        ms = [one() for _ in range(r.randint(1, 4))]
        text = markreq.body(ms)                                         # `body` 가 도로 읽어 본다
        got = markreq.parse(text)
        assert markreq.body(got) == text and [m["memo"] for m in got] == [m["memo"] for m in ms]
        for g, m in zip(got, ms):
            assert ("places" in g) == ("places" in m)
            if "places" in m:
                assert [{k: p[k] for k in ("n", "kind", "selector", "excerpt", "rect", "note", "pic", "nopic", "masked")} for p in g["places"]] == [
                    {k: p[k] for k in ("n", "kind", "selector", "excerpt", "rect", "note", "pic", "nopic", "masked")} for p in m["places"]]
                assert [g["screens"][p["s"]]["path"] for p in g["places"]] == [m["screens"][p["s"]]["path"] for p in m["places"]]
        assert teammarks.marks_of_issue({"body": text}) == []


def test_edited_many_place_body_is_not_parsed():
    text = markreq.body([EXAMPLE, _mark()])
    assert len(markreq.parse(text)) == 2
    for a, b in [("화면 2:", "화면 3:"), ("화면 2:", "화면:"), ("자리 2:", "자리 1:"), ("자리 2:", "자리:"), ("  메모:", "메모:"), ("  글:", "   글:"),
                 ("  그림 없음(사람이 뺐다)", ""), ("  그림 없음(사람이 뺐다)", "  그림 없음(모른다)"), ("\n화면 2: /merge (머지 큐) · 1040×760", ""),
                 ("  좌표: 25,217 · 990×48\n  메모: 조수 텍스트 이상해", "  메모: 조수 텍스트 이상해\n  좌표: 25,217 · 990×48")]:
        assert a in text and markreq.parse(text.replace(a, b, 1)) is None, (a, b)
    assert markreq.parse(text.replace(f"  그림: mark-{STAMP}-1.jpg\n", "", 1)) is None      # 그림 줄을 지운 본문도 사람이 고친 글이다
    lone = "### 1\n> 메모\n\n화면 1: /issues\n자리 1: #a\n  그림: a.jpg"
    assert markreq.parse(lone) is None and markreq.parse(lone.replace("화면 1", "화면")) is None      # 자리 하나는 옛 꼴만이다


@pytest.mark.parametrize("bad", [{"note": "두\n줄"}, {"pic": ""}, {"nopic": "user"}, {"pic": "a b.jpg"}, {"n": 2}, {"n": 0}, {"kind": "whole"},
                                 {"selector": "(화면 전체)"}, {"selector": "(끌어 고름) #a"}, {"s": 5}])
def test_body_refuses_a_place_it_could_not_read_back(bad):
    with pytest.raises(ValueError):
        markreq.body([_multi([{**_pl(1), **bad}, _pl(2)])])


# ── 담기 ───────────────────────────────────────────────────────────────────

ID = "m1a2b3c4d5"


def _raw(n, **kw):
    """브라우저가 싣는 자리 하나(시안 9절)."""
    return {"n": n, "kind": "el", "selector": f"#p{n}", "excerpt": f"글 {n}", "note": "", "pic": f"pic{n}", "nopic": "", "shell": None,
            "rect": {"x": 1, "y": 2, "w": 30, "h": 40}, **kw}


def _body(places, screens=None, memo="메모", **kw):
    c = (screens or [_scr("/issues?view=made", "이슈", 1280, 900)])[0]
    p = places[0]
    return json.dumps({**c, "memo": memo, "selector": p["selector"], "excerpt": p["excerpt"], "rect": p.get("rect"),
                       **({"screens": screens} if screens and len(screens) > 1 else {}), "places": places, **kw}, ensure_ascii=False)


def _put(now, payload, mid=ID, pics=None):                              # noqa: F811
    want = [p["pic"] for p in json.loads(payload).get("places", []) if p.get("pic")] if pics is None else pics
    return markbatch.add({"id": [mid], "payload": [payload]}, [{"name": n, "filename": "a.jpg", "data": JPG} for n in want], now)


def _two(memo="메모", **kw):
    return _body([_raw(1, note="첫째", masked=2), _raw(2, s=1, kind="area", **kw)], [ISSUES, MERGE], memo)


def _file():
    with open(markbatch._state_file(), encoding="utf-8") as f:
        return json.load(f)


def _key_of(payload, mid=ID):
    return hashlib.sha256((mid + "\0" + payload).encode()).hexdigest()[:24]


OLD_AS_PLACES = [
    _raw(1, selector="div.rows > a", excerpt="누른 글", masked=2),
    _raw(1, kind="whole", selector="", excerpt="", rect=None),
    _raw(1, selector="div.rows > a", excerpt="누른 글", pic="", nopic="user"),
    _raw(3, selector="shell > nav", excerpt="누른 글", shell={"vw": 1600, "vh": 1000}),
    _raw(1, selector="div.rows > a", excerpt="누른 글", pic="", nopic="fail"),
]


def test_one_place_in_the_new_request_is_stored_and_sent_like_the_old_one(server, now, monkeypatch):  # noqa: F811
    keys = []
    for k, p in enumerate(OLD_AS_PLACES, 1):
        payload = _body([p], memo=f"메모 {k}")
        _ok(_put(now, payload))
        keys.append(_key_of(payload))
    assert _file()["marks"] == [{**m, "key": k} for m, k in zip(OLD_MARKS, keys)]
    assert _pics() == sorted(keys[k] + ".jpg" for k in (0, 1, 3))
    job = markbatch._new_job(markbatch._load(now)["marks"], now)
    assert re.sub(r"mark-\d{8}-\d{6}-", f"mark-{STAMP}-", job["body"]) == OLD_BODY


def test_one_place_picked_by_dragging_or_in_another_window(server, now):  # noqa: F811
    _ok(_put(now, _body([_raw(4, kind="area", win={"vw": 800, "vh": 600})])))
    markbatch.tick(now + QUIET)
    body = server.made[0]["fields"]["body"]
    assert "화면: /issues?view=made (이슈) · 800×600\n자리: (끌어 고름) #p4\n글: 「글 4」\n좌표: 1,2 · 30×40\n그림: " in body
    assert "places" not in markreq.parse(body)[0]


def test_the_note_of_the_only_place_left_goes_with_the_memo(server, now):  # noqa: F811
    """자리 둘에서 하나를 빼면 자리 메모 칸이 본문에 없다 — 적은 글을 말없이 버리지 않고 메모 끝에 붙인다. 상한을 넘기면 인박스 길이 막히니 자른다."""
    _ok(_put(now, _body([_raw(2, note="이 자리 글")], memo="제목\n둘째 줄")))
    _ok(_put(now, _body([_raw(1, note="넘친다")], memo="가" * inbox.MARK_MEMO_MAX), mid="mark-id-long-1"))
    a, b = _file()["marks"]
    assert a["memo"] == "제목\n둘째 줄\n이 자리 글" and len(b["memo"]) == inbox.MARK_MEMO_MAX
    markbatch.tick(now + QUIET)
    assert "> 둘째 줄\n> 이 자리 글\n" in server.made[0]["fields"]["body"]


def test_a_place_on_a_later_screen_alone_carries_that_screen(server, now):  # noqa: F811
    _ok(_put(now, _body([_raw(1, s=1)], [ISSUES, MERGE])))
    assert [(m["path"], "places" in m) for m in _file()["marks"]] == [("/merge", False)]


def test_a_mark_without_places_is_the_whole_screen(server, now):  # noqa: F811
    _ok(_put(now, json.dumps({"path": "/issues", "title": "이슈", "vw": 1040, "vh": 760, "memo": "느리다", "selector": "", "excerpt": ""})))
    (m,) = _file()["marks"]
    assert (m["selector"], m["pic"], m["nopic"]) == ("", False, "fail")


def test_two_places_are_one_mark(member, server, now):  # noqa: F811
    payload = _two()
    st = _ok(_put(now, payload))
    key = _key_of(payload)
    (row,) = st["marks"]
    assert (row["key"], row["places"], row["screens"], row["pic"], row["whole"], row["nopic"]) == (key, 2, 2, True, False, "")
    assert (st["n"], st["room"], st["full"]) == (1, 18, False)
    assert _pics() == [f"{key}-1.jpg", f"{key}-2.jpg"] and markbatch.picture(key) == JPG and markbatch.picture(key + "-1") is None
    assert os.stat(os.path.join(markbatch._dir(), f"{key}-1.jpg")).st_mode & 0o777 == 0o600
    (m,) = _file()["marks"]
    assert m["places"] == [
        {"n": 1, "s": 0, "kind": "el", "selector": "#p1", "excerpt": "글 1", "rect": [1, 2, 30, 40], "note": "첫째", "shell": None, "win": None,
         "pic": True, "nopic": "", "masked": 2},
        {"n": 2, "s": 1, "kind": "area", "selector": "#p2", "excerpt": "글 2", "rect": [1, 2, 30, 40], "note": "", "shell": None, "win": None,
         "pic": True, "nopic": "", "masked": 0}]
    assert m["screens"] == [ISSUES, MERGE]
    # 되돌린 옛 코드는 `places` 를 모른다 — 나머지 칸만으로 첫 자리의 마크다
    assert {k: v for k, v in m.items() if k not in ("places", "screens")} == {
        "key": key, "memo": "메모", "path": "/issues", "title": "이슈", "vw": 1040, "vh": 760, "selector": "#p1", "excerpt": "글 1", "rect": [1, 2, 30, 40],
        "pic": True, "nopic": "", "masked": 2, "gone": None}
    _ok(markbatch.add({"key": [_key(2)], "payload": [_payload("옛 탭")]}, [{"name": "pic", "data": JPG}], now))      # 묵은 탭의 옛 꼴과 섞인다
    markbatch.tick(now + QUIET)
    (req,) = server.made
    two, one = markreq.parse(req["fields"]["body"])
    names = [p["pic"] for p in two["places"]] + [one["pic"]]
    assert req["fields"]["title"] == "3곳 · 메모" and [n[-6:] for n in names] == ["-1.jpg", "-2.jpg", "-3.jpg"]
    assert server.files == [(150, n) for n in names] and _pics() == []
    assert markbatch.status(now + QUIET)["note"]["n"] == 2


def test_the_draft_id_alone_does_not_decide_the_mark(server, now):  # noqa: F811
    """답을 못 들은 브라우저는 남은 자리를 같은 id 로 또 보낸다 — 내용이 다르면 새 마크이고, 앞의 것을 덮거나 삼키지 않는다."""
    first, rest = _two(), _body([_raw(3)], memo="메모")
    _ok(_put(now, first))
    _ok(_op(now, "send"))
    assert _ok(_put(now + 3, first))["state"] == "grace"                 # 같은 것의 되보내기는 보내기를 안 멈춘다
    st = _ok(_put(now + 4, rest))
    assert (st["n"], st["state"]) == (2, "wait") and [m["key"] for m in st["marks"]] == [_key_of(first), _key_of(rest)]
    markbatch.tick(now + 4 + QUIET)
    assert _ok(_put(now + 400, first))["n"] == 0                         # 이미 간 것
    assert _ok(_put(now + 400, _body([_raw(4)])))["n"] == 1
    assert _ok(_put(now + 400, first, mid="another0"))["n"] == 2         # 남이 찍은 같은 글


def test_twenty_pictures_fill_it(server, now):  # noqa: F811
    st = _ok(_put(now, _body([_raw(n) for n in range(1, 13)])))
    assert (st["room"], st["full"], st["marks"][0]["places"], st["marks"][0]["screens"]) == (8, False, 12, 1)
    code, r = _put(now, _body([_raw(n) for n in range(1, 10)]))
    assert code == 409 and r["error"] == "한 번에 그림 20장까지다. 담은 것을 먼저 보낸다" and r["batch"]["room"] == 8 and len(_pics()) == 12
    first = st["marks"][0]["key"]
    st = _ok(_put(now, _body([_raw(n) for n in range(1, 9)] + [_raw(9, pic="", nopic="user")])))
    assert (st["room"], st["full"], st["n"]) == (0, True, 2)
    assert _put(now, _body([_raw(1, pic="", nopic="user")], memo="그림 없이"))[0] == 200       # 자리가 남은 마크는 그림이 없으면 더 담긴다
    st = _ok(_op(now, "drop", first))
    assert (st["room"], st["full"]) == (12, False)
    _ok(_put(now, _body([_raw(n) for n in range(1, 3)], memo="둘")))
    code, r = _op(now, "undrop", first)
    assert code == 409 and "그림 20장" in r["error"]
    markbatch.tick(now + QUIET)
    assert len(server.files) == 10


def test_a_place_without_picture_keeps_its_text_and_query_home(server, now):  # noqa: F811
    c = [_scr("/search?q=비밀#row-3", "찾기"), _scr("/issues?view=made", "이슈")]
    _ok(_put(now, _body([_raw(1, excerpt="비밀 글", nopic="user"), _raw(2, s=1), _raw(3, s=1, excerpt="비밀 둘", pic="", nopic="fail"),
                         _raw(4, s=1, excerpt="비밀 셋", pic="", nopic="")], c)))
    with open(markbatch._state_file(), encoding="utf-8") as f:
        assert "비밀" not in f.read()
    assert [f[-6:] for f in _pics()] == ["-2.jpg"]                      # 뺀다고 한 그림은 실려 와도 안 담는다
    markbatch.tick(now + QUIET)
    (m,) = markreq.parse(server.made[0]["fields"]["body"])
    assert [p["nopic"] for p in m["places"]] == ["user", "", "fail", "fail"] and [s["path"] for s in m["screens"]] == ["/search#row-3", "/issues"]
    assert (m["pic"], m["nopic"]) == ("", "user")


def test_first_picture_is_the_first_one_there_is(server, now):  # noqa: F811
    st = _ok(_put(now, _body([_raw(1, pic="", nopic="user"), _raw(2)])))
    assert (st["marks"][0]["pic"], st["marks"][0]["nopic"]) == (True, "") and markbatch.picture(st["marks"][0]["key"]) == JPG
    st = _ok(_put(now, _body([_raw(1, pic="", nopic="user"), _raw(2, pic="", nopic="user")])))
    assert (st["marks"][1]["pic"], st["marks"][1]["nopic"]) == (False, "user") and markbatch.picture(st["marks"][1]["key"]) is None


def test_a_bad_picture_costs_only_that_place(server, now):  # noqa: F811
    payload = _body([_raw(1), _raw(2), _raw(3)])
    got = markbatch.add({"id": [ID], "payload": [payload]}, [{"name": "pic1", "data": JPG}, {"name": "pic2", "data": b"\x89PNG"}], now)
    assert _ok(got)["marks"][0]["places"] == 3
    assert [(p["pic"], p["nopic"]) for p in _file()["marks"][0]["places"]] == [(True, ""), (False, "fail"), (False, "fail")]


@pytest.mark.parametrize("payload,why", [("{", "마크 형식이 아니다"), (_body([_raw(1)], memo=" "), "메모가 비었다"),
                                         (_body([_raw(n) for n in range(1, 14)]), "자리는 12곳까지다"), (_body([_raw(1, s=3)]), "자리 형식이 아니다"),
                                         (_body([_raw(1)], [_scr("//evil")]), "화면 주소가 관제소 경로가 아니다")],
                         ids=["json", "memo", "cap", "screen", "path"])
def test_bad_requests_are_refused_like_the_authors(server, now, payload, why):  # noqa: F811
    code, r = markbatch.add({"id": [ID], "payload": [payload]}, [], now)
    assert code == 400 and why in r["error"] and not os.path.exists(markbatch._state_file())


def test_odd_places_never_wedge_the_batch(server, now):  # noqa: F811
    odd = [_raw(1, selector="(화면 전체)", note="화면 2: /x\n자리 9: y"), _raw(2, selector="(끌어 고름) #a", note="\x00"),
           _raw(3, selector="a b\nc", excerpt="ㄱ」\r\n\x00ㄴ", note="  그림: a.jpg \ud800"), _raw(4, kind="area", selector="(화면 전체)", rect={"x": 1})]
    payload = json.dumps({**json.loads(_body(odd, memo="### 2\n\n화면 1: /x")), "title": "가) · 3×4\n(나\x00", "vw": "x"})
    _ok(_put(now, payload))
    markbatch.tick(now + QUIET)
    (m,) = markreq.parse(server.made[0]["fields"]["body"])
    assert m["memo"] == "### 2\n\n화면 1: /x" and [p["n"] for p in m["places"]] == [1, 2, 3, 4]
    assert m["places"][0]["note"] == "화면 2: /x 자리 9: y" and m["places"][2]["excerpt"] == "ㄱ」 ㄴ"
    assert markbatch.status(now + QUIET)["note"]["kind"] == "sent"


# ── 들고 있기와 보내기 ─────────────────────────────────────────────────────────

def test_a_lost_picture_file_costs_only_that_place(server, now):  # noqa: F811
    key = _ok(_put(now, _two()))["marks"][0]["key"]
    os.unlink(os.path.join(markbatch._dir(), f"{key}-1.jpg"))
    markbatch.tick(now + QUIET)
    (m,) = markreq.parse(server.made[0]["fields"]["body"])
    assert [(bool(p["pic"]), p["nopic"], p["masked"]) for p in m["places"]] == [(False, "fail", 0), (True, "", 0)] and len(server.files) == 1


def test_pictures_live_and_go_with_their_mark(server, now):  # noqa: F811
    a, b = _two("하나"), _two("둘")
    _ok(_put(now, a))
    _ok(_put(now, b))
    for f in (f"{_key_of(a)}-3.jpg", "a" * 24 + "-1.jpg", _key_of(a) + ".jpg"):      # 상태가 안 가리키는 그림
        with open(os.path.join(markbatch._dir(), f), "wb") as h:
            h.write(JPG)
    _ok(_op(now, "hold"))
    assert len(_pics()) == 4
    _ok(_op(now + 1, "drop", _key_of(a)))
    assert len(_pics()) == 4 and _ok(_op(now + 5, "undrop", _key_of(a)))["n"] == 2
    _ok(_op(now + 6, "drop", _key_of(a)))
    markbatch.tick(now + 16)
    assert _pics() == [f"{_key_of(b)}-1.jpg", f"{_key_of(b)}-2.jpg"]
    server.issue = (503, {"error": "down"})
    markbatch.tick(now + 6 + QUIET)                                      # 보내는 중에도 들고 있다


def test_sending_keeps_the_pictures_until_it_is_done(server, now, monkeypatch):  # noqa: F811
    _ok(_put(now, _two()))
    real = markbatch.newissue._to_keeper
    monkeypatch.setattr(markbatch.newissue, "_to_keeper", lambda *a, **kw: (500, {}, ""))
    markbatch.tick(now + QUIET)
    assert len(_pics()) == 2 and markbatch.status(now + QUIET)["state"] == "sending" and markbatch.picture(_key_of(_two())) == JPG
    monkeypatch.setattr(markbatch.newissue, "_to_keeper", real)
    markbatch.tick(now + QUIET + 31)
    assert len(server.files) == 2 and _pics() == []


@pytest.mark.parametrize("hurt", [lambda m: m["places"].pop(), lambda m: m["places"][0].pop("rect"), lambda m: m["places"][1].update(s=7),
                                  lambda m: m.pop("screens"), lambda m: m["places"][1].update(n=1), lambda m: m["screens"][0].update(path=3),
                                  lambda m: m["places"][0].update(shell=[1]), lambda m: m.update(places=None, screens=None)],
                         ids=["one_left", "no_rect", "screen_index", "no_screens", "same_n", "path", "shell", "null"])
def test_a_broken_place_sets_the_file_aside_with_its_pictures(server, now, hurt):  # noqa: F811
    a, b = _two("하나"), _two("둘")
    _ok(_put(now, a))
    _ok(_put(now, b))
    s = _file()
    hurt(s["marks"][0])
    with open(markbatch._state_file(), "w", encoding="utf-8") as f:
        json.dump(s, f)
    st = markbatch.status(now)
    assert [m["key"] for m in st["marks"]] == [_key_of(b)] and "깨져" in st["note"]["why"]
    (aside,) = [d for d in os.listdir(markbatch._dir()) if d.startswith("broken-")]
    assert sorted(os.listdir(os.path.join(markbatch._dir(), aside))) == [f"{_key_of(a)}-1.jpg", f"{_key_of(a)}-2.jpg", "state.json"]
    assert _pics() == [f"{_key_of(b)}-1.jpg", f"{_key_of(b)}-2.jpg"]


def test_no_keeper_puts_every_place_in_the_inbox_once(member, server, now, monkeypatch):  # noqa: F811
    _ok(_put(now, _two("첫 줄\n둘째 줄", note="둘째 자리", win={"vw": 800, "vh": 600}, shell=None)))
    _pull(member, _keeper(""))
    real, n = markbatch._edit_job, []

    def cut(job, at, **kw):                                              # 담고 나서 적기 전에 죽는다
        if kw.get("inbox", {}).get("done") and not n:
            n.append(1)
            raise SystemExit
        return real(job, at, **kw)
    monkeypatch.setattr(markbatch, "_edit_job", cut)
    with pytest.raises(SystemExit):
        markbatch.tick(now + QUIET)
    markbatch.tick(now + QUIET + 31)
    (r,) = tracker.list_ideas(member, parent_id=inbox.open_mark_group(member)["id"])
    assert r["title"] == "첫 줄" and r["body"] == (
        "화면 1: /issues (이슈) · 1040×760\n자리 1: #p1\n  글: 「글 1」\n  좌표: 1,2 · 30×40\n  메모: 첫째\n"
        "화면 2: /merge (머지 큐) · 1040×760\n자리 2: (끌어 고름) #p2\n  글: 「글 2」\n  좌표: 1,2 · 30×40 · 창 800×600\n  메모: 둘째 자리\n\n둘째 줄")
    assert markbatch.status(now + QUIET + 31)["note"]["kind"] == "inbox" and _pics() == [] and server.made == []


# ── 라우트 ───────────────────────────────────────────────────────────────────

def test_routes_take_the_authors_request(member, server):  # noqa: F811
    assert console.post_max_bytes("/mark/add", "multipart/form-data; boundary=x") == inbox.MARK_MAX_POST
    assert console.post_max_bytes("/mark/add", "application/x-www-form-urlencoded") == console.MAX_POST_BYTES
    markonce.reset()
    form = {"Content-Type": "application/x-www-form-urlencoded"}

    def enc(**kw):
        return console.urllib.parse.urlencode({"token": "tok", **kw}).encode()
    with LiveConsole() as c:
        def sent():
            return json.loads(c.get(f"/inbox/mark?id={ID}&at=/mark/add")[1])["sent"]
        assert sent()["state"] == "none"
        first = _two()
        files = [("pic1", "a.jpg", JPG), ("pic2", "a.jpg", JPG)]
        st, r = _post(c, "/mark/add", [("id", ID), ("payload", first)], files)
        assert (st, r["n"], r["room"], r["marks"][0]["places"]) == (200, 1, 18, 2)
        assert (sent()["state"], sent()["payload"]) == ("done", first)
        plain = _body([_raw(1, pic="", nopic="user")], memo="글만")
        st, _h, r = c.request("POST", "/mark/add", form, enc(id="second000", payload=plain))      # 그림이 없으면 urlencoded 다
        assert (st, json.loads(r)["n"]) == (200, 2)
        st, r = _post(c, "/mark/add", [("id", ID), ("payload", first)], files)      # 되보내기 — 한 마크이고 답은 지금 묶음이다
        assert (st, r["n"]) == (200, 2)
        assert c.request("POST", "/mark/add", form, enc(token="no", id=ID, payload=plain))[0] == 403
        st, _h, r = c.request("POST", "/mark/add", form, enc(id=ID, payload="{"))
        assert st == 400 and json.loads(r)["error"]
        assert c.get(f"/mark/pic/{_key_of(first)}")[0] == 200


# ── 받은 카드 ─────────────────────────────────────────────────────────────────

def test_one_place_card_is_unchanged(desk):  # noqa: F811
    marks = [_mark(masked=2), WHOLE, NOPIC, PORTAL]
    _send(desk, marks)
    _meta(desk, 701, PIC1, iid=MK)
    assert issues._mark_card(tracker.get(desk, MK), "alice", True, tracker.files_for(desk, MK), [], []) == OLD_CARD


def test_many_place_card(desk):  # noqa: F811
    memo = "<script>alert(1)</script>"
    marks = [_multi([_pl(1, excerpt="가" * 60, note="여기 <b>글자</b>", shell=(1600, 1000)), _pl(2, kind="whole", selector="", rect=None, pic="", nopic="user"),
                     _pl(3, s=1, note="셋째")], memo=memo), _mark(pic="b.jpg")]
    _send(desk, marks)
    _meta(desk, 701, f"mark-{STAMP}-1.jpg", iid=MK)
    html = issues._mark_card(tracker.get(desk, MK), "alice", True, tracker.files_for(desk, MK), [], [])
    text = _text(html)
    assert "찍은 곳 4" in text and re.findall(r'<span class="mk-n">(\d+)</span>', html) == ["1", "2"]
    assert "<script" not in html and "<b>글자" not in html
    order = [html.index(x) for x in ("alert(1)", "이슈 · /issues", "자리 1", "여기 ", "누른 곳 「" + "가" * 39 + "…」", "자리 2", "화면 전체 · 그림 없이 보냈다",
                                     "머지 큐 · /merge", "자리 3", "셋째", "목록이 안 보인다")]
    assert order == sorted(order)
    assert html.count("이슈 · /issues") == 2                             # 화면 이름은 화면마다 한 번이다(둘째는 다음 마크)
    assert html.count('class="tm-shot mk-crop"') == 1 and "1번 마크 자리 1" in html and "그림 2장이 아직 안 왔다" in text
    crop = issues._mark_crop({"vw": 1600, "vh": 1000, "rect": (1, 2, 30, 40)})
    assert f'style="{crop}"' in html                                     # 셸 틀의 자리는 셸 창 그림에서 오린다
    raw = html[html.index("<pre>"):html.index("</pre>")]
    assert raw == ("<pre>1번\n자리 1 #p1\n「" + "가" * 60 + "」\n1,2 · 30×40 · 셸 창 1600×1000\n자리 2 (화면 전체) · 창 1040×760\n"
                   "자리 3 #p3\n1,2 · 30×40 · 창 1040×760\n\n2번 div.rows &gt; a:nth-child(3)\n「누른 곳의 글」\n10,20 · 300×40 · 창 1280×900")
    assert issues._mark_card({**tracker.get(desk, MK), "body": markreq.body([_mark()])}, "", False, [], [], []).startswith('<div class="mk-card"')
