"""「정리한 것」과 「이슈가 된 것」 보기(`thoughts_work`, 이슈 #20856 설계 4.5)의 서버 몫. 자리는 `isolate` 의 임시 폴더다."""
import html as html_
import json
import os
import re
import shutil
import time

import pytest

import ideacall
import memos
import memounits
import tidy
import thoughtclean
import thoughts
import thoughts_page as tp
import thoughts_work as tw
import tracker
import went
from test_tidy import account, thought
from test_went import _memo

NOW = time.mktime((2026, 12, 30, 16, 22, 0, 0, 0, -1))
OLD, MID, NEW = "20261228-091500-aa", "20261230-091500-ab", "20261230-100000-cd"


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(tp, "_now", lambda: NOW)


def notes(*topics, todos=()):
    out = "# 제목\n\n" + "\n\n".join(f"## {t}\n{b}" for t, b in topics)
    return out + ("\n\n## 액션 아이템\n" + "\n".join(f"- [ ] {t}" for t in todos) if todos else "") + "\n"


def three(mid=MID, todos=("차이를 적는다", "다시 재기"), **meta):
    """주제 셋, 할 일 둘인 메모와 그 주제들의 uid."""
    _memo(mid, notes(("제목이 잘린다", "- 두 줄까지\n- **뒤쪽**이 다르다"), ("알림이 겹친다", "둘이 함께 온다"), ("보던 자리", "맨 위로 간다"), todos=todos),
          at=int(NOW) - 3600, **meta)
    return [memounits.uid(mid, u.key) for u in went.of_memo(mid)]


def issue(title="만든 이슈", state="open"):
    conn = tracker.connect()
    try:
        return tracker.create(conn, title, size="S", state=state)
    finally:
        conn.close()


def go(u, act, **more):
    went.add([went.row(*went.find(u), act, **more)])


def draw(**q):
    code, body, ctype, *_ = tp.page("/thoughts", {k: [str(v)] for k, v in q.items()}, token="tok")
    assert code == 200 and ctype is None
    return body


def units(html):
    return re.findall(r'data-rid="(u-[^"]+)"', html)


def row(html, rid):
    return re.search(rf'<article class="[^"]*" id="{rid}".*?</article>', html, re.S).group(0)


def chips(html):
    return re.findall(r">([^<>]*)</a>", re.search(r'<div class="chips wf-seg".*?</div>', html, re.S).group(0))


def picks_of(html):
    return [json.loads(html_.unescape(x)) for x in re.findall(r'data-th-day[^>]* data-ids="([^"]*)"', html)]


def broken():
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w") as f:
        f.write("{깨짐")


# ── 정리한 것 ───────────────────────────────────────────────────────────────


def test_주제가_행이고_할_일은_접힌_줄_뒤에_선다():
    us = three()
    html = draw(view="done")
    assert units(html) == us and chips(html) == ["모두", "정리 안 한 것 0", "정리한 것 3", "이슈가 된 것 0"]
    r = row(html, us[0])
    for part in ('data-kind="unit"', 'data-pick="1"', f'data-at="{int(NOW) - 3600}"', 'data-when="제목이 잘린다"', "data-nav-item", f'value="{us[0]}"',
                 'data-do="make"', 'data-do="off"', 'data-do="copy"', f'href="/memos/{MID}"'):
        assert part in r, part
    assert "**" not in r and "뒤쪽이 다르다" in r
    fold = html.index("할 일 2줄")
    assert html.index(f'id="{us[2]}"') < fold < html.index(f'id="{us[3]}"')
    assert " todo" in row(html, us[3]).split(">")[0] and " todo" not in r.split(">")[0]
    assert '<a href="/memos/' + MID + '">폰 불편</a>' in html and "15:22" in html


def test_머리의_체크_칸은_남은_주제만_고른다():
    us = three()
    go(us[1], "off")
    ids, = picks_of(draw(view="done"))
    assert ids == [[us[0], "제목이 잘린다", int(NOW) - 3600, 2], [us[2], "보던 자리", int(NOW) - 3600, 2]]


def test_바로_녹음에서_나온_다_된_메모만_선다():
    thought("생각"), three(OLD, source="upload"), three(NEW, status="처리중")
    html = draw(view="done")
    assert units(html) == [] and chips(html)[2] == "정리한 것 0" and "아직 정리한 것이 없다" in html


def test_간_주제는_한_줄로_물러선다():
    us = three()
    n, done = issue(), issue("끝난 것", "done")
    _memo(NEW, notes(("묶은 것", "글")), subject="묶은 메모")
    go(us[0], "issue", issue=n), go(us[1], "into", into=NEW), go(us[3], "off"), go(us[4], "issue", issue=done)
    html = draw(view="done")
    a, b, c, d = (row(html, us[i]) for i in (0, 1, 3, 4))
    for r in (a, b, c, d):
        assert " gone" in r.split(">")[0] and 'data-pick="0"' in r and "<input" not in r and 'data-do="make"' not in r and 'data-do="off"' not in r
    assert f'href="/issues/{n}"' in a and "열림" in a and 'data-do="on"' not in a
    assert f'href="/memos/{NEW}"' in b and "묶어 정리함" in b and 'data-do="on"' in b
    assert "일 아님" in c and "되돌리기" in c and 'data-do="on"' in c
    assert "닫힘" in d and chips(html)[2:] == ["정리한 것 2", "이슈가 된 것 2"]


def test_묶어_정리한_메모를_지웠으면_링크가_없다():
    """지운 새 메모에서 이슈가 생겨 「묶어 정리함」이 남는 자리."""
    us = three()
    go(us[0], "into", into=NEW)
    conn = tracker.connect()
    try:
        went.add([{"mid": NEW, "key": "새 주제", "act": "issue", "issue": tracker.create(conn, "새 것", size="S")}])
    finally:
        conn.close()
    r = row(draw(view="done"), us[0])
    assert "묶어 정리함" in r and NEW not in r and 'data-do="on"' in r


def test_다_끝난_묶음은_남긴_것이_있을_때만_선다():
    us = three()
    for u in us[:3]:
        go(u, "off")
    html = draw(view="done")            # 할 일은 주제의 되풀이라 남아 있어도 묶음을 붙들지 않는다
    assert units(html) == [] and chips(html)[2] == "정리한 것 0" and "모두 갈 곳을 찾았다" in html
    assert units(draw(view="done", stay=us[1])) == us


def test_할_일만_있는_메모도_남은_것이_있으면_선다():
    _memo(MID, notes(todos=("차이를 적는다",)))
    u = memounits.uid(MID, "todo:차이를 적는다")
    html = draw(view="done")
    assert units(html) == [u] and chips(html)[2] == "정리한 것 0"
    go(u, "off")
    assert units(draw(view="done")) == []


def test_필터는_주제의_제목과_글과_메모_제목에_걸린다():
    a, b = three(), three(OLD, subject="신입 교육")
    assert units(draw(view="done", q="함께 온다")) == [a[1], b[1]]
    assert units(draw(view="done", q="잘린다")) == [a[0], b[0]]
    assert units(draw(view="done", q="교육")) == b
    html = draw(view="done", q="다시")
    assert units(html) == [a[4], b[4]] and 'data-keep-tab="td-' + MID + '" open' in html         # 걸린 할 일은 펴 둔다
    assert "<mark>다시</mark>" in html and [len(x) for x in picks_of(html)] == [0, 0]
    html = draw(view="done", q="없는말")
    assert units(html) == [] and "「없는말」이 든 정리한 것을 못 찾았다" in html


def test_주제로_쪽을_나누고_머리는_쪽마다_선다(monkeypatch):
    monkeypatch.setattr(tp, "PAGE_SIZE", 2)
    us = three()
    one, two = draw(view="done"), draw(view="done", page=2)
    assert units(one) == us[:2] and units(two) == us[2:]              # 할 일은 끝 주제가 선 쪽에
    assert one.count("폰 불편</a></h2>") == two.count("폰 불편</a></h2>") == 1 and [len(x) for x in picks_of(two)] == [3]
    assert 'data-total="3"' in one and 'href="/thoughts?view=done&amp;page=2"' in one
    assert units(draw(view="done", stay=us[2])) == us                 # 화면에 있던 것은 밀려나도 남는다


def test_글은_이스케이프한다():
    _memo(MID, notes(("<b>제목</b>", "- <script>1</script>")), subject='<i>메"모</i>')
    html = draw(view="done")
    assert "<b>제목" not in html and "&lt;script&gt;1" in html and "<i>메" not in html
    assert picks_of(html) == [[[units(html)[0], "<b>제목</b>", mock_at(), 2]]]


def mock_at():
    return int(time.mktime(time.strptime(MID[:15], "%Y%m%d-%H%M%S")))      # 발사한 때가 없는 옛 메모는 번호의 시각이다


def test_다시_정리한_메모는_앞_글에서_만든_이슈를_말한다():
    old = three(OLD)
    n = issue()
    go(old[0], "issue", issue=n)
    three(redo_of=OLD)
    three(NEW, redo_of=MID)                                       # 두 번 다시 정리해도 이어 본다
    html = draw(view="done")
    assert html.count("앞 글에서 이미 이슈가 된 것") == 2
    assert re.search(rf'앞 글에서 이미 이슈가 된 것 <a href="/issues/{n}">#{n}</a>', html)


def test_주제에_녹음의_시각이_선다():
    rid, other = thought("생각", "261229_185200"), thought("둘째", "261228_120000")
    _memo(MID, notes(("제목", "녹음: 12-29 18:52\n글"), ("시각 없음", "글")), thoughts=[rid, other])
    html = draw(view="done")
    a, b = units(html)
    assert "녹음 12/29 18:52<" in row(html, a) and "녹음 12/28 12:00, 12/29 18:52<" in row(html, b) and "녹음 2건" in html


def called(key, at):
    return ideacall.Door.keep({"key": key, "at": int(time.mktime(time.strptime(at, "%y%m%d_%H%M%S"))), "secs": 440, "device": "폰", "name": "아르고", "why": "user",
                               "lines": [{"who": "me", "text": "이어폰만 끼고 부리고 싶다."}]})


def test_통화에서_나온_주제는_통화의_시각을_말한다():
    """녹음과 섞였으면 둘을 따로 적고, 지운 통화는 녹음이라고 하지 않는다."""
    rid, other, gone = called("c1", "261229_185200"), thought("둘째", "261228_120000"), called("c2", "261228_090000")
    _memo(MID, notes(("통화만", "녹음: 12-29 18:52\n글"), ("섞인 것", "글")), thoughts=[rid, other], calls=["아르고"])
    html = draw(view="done")
    a, b = units(html)
    assert '"th-sr">통화 12/29 18:52<' in row(html, a) and "녹음 12/28 12:00 · 통화 12/29 18:52<" in row(html, b) and "녹음 1건 · 통화 1건" in html
    _memo(MID, notes(("통화만", "글")), thoughts=[gone], calls=["아르고"])
    assert " · 통화 1건" in draw(view="done")
    thoughts.delete(gone, "")
    html = draw(view="done")
    assert "지운 통화" in html and "지운 녹음" not in html


# ── 이슈가 된 것 ────────────────────────────────────────────────────────────


def test_이슈가_행이고_열린_것이_위다():
    rid = thought("생각", "261229_185200")
    us = three(thoughts=[rid])
    n, done = issue("열린 <것>"), issue("닫힌 것", "done")
    go(us[0], "issue", issue=done), go(us[1], "issue", issue=n), go(us[2], "issue", issue=n)
    html = draw(view="issue")
    assert re.findall(r'data-rid="(wi-\d+)"', html) == [f"wi-{n}", f"wi-{done}"] and chips(html)[3] == "이슈가 된 것 2"
    r = row(html, f"wi-{n}")
    assert f'href="/issues/{n}"' in r and "열린 &lt;것&gt;" in r and "<input" not in r and 'data-pick="0"' in r
    assert r.count(f'href="/memos/{MID}"') == 1 and "녹음 12/29 18:52" in r and "열림" in r
    assert " gone" in row(html, f"wi-{done}").split(">")[0] and html.index("<h2>열린 것</h2>") < html.index("<h2>닫힌 것</h2>")
    assert re.findall(r'data-rid="(wi-\d+)"', draw(view="issue", q=f"#{done}")) == [f"wi-{done}"]
    assert re.findall(r'data-rid="(wi-\d+)"', draw(view="issue", q="폰 불편 열린")) == [f"wi-{n}"]


def test_이슈의_필터는_행에_보이는_것에_걸린다():
    """메모 제목은 지금 것, 녹음 날짜는 다른 보기와 같은 꼴이다. 행에 없는 글(옛 제목, 주제)에는 안 걸린다."""
    rid = thought("생각", "261229_185200")
    us = three(thoughts=[rid])
    n = issue("고친 이슈 제목")
    go(us[0], "issue", issue=n)
    memos._write_meta(MID, dict(memos.load_meta(MID), subject="새로 지은 이름"))
    got = lambda q: bool(re.findall(r'data-rid="wi-', draw(view="issue", q=q)))  # noqa: E731
    assert [q for q in ("새로 지은", "어제", "12월 29일", "12-29", "12/29", "18:52", f"#{n} 고친") if not got(q)] == []
    assert [q for q in ("폰 불편", "제목이 잘린다", "12-28") if got(q)] == []
    assert "<mark>새로</mark>" in draw(view="issue", q="새로")


def test_지운_메모와_녹음은_링크_없이_남는다():
    us = three(thoughts=["a" * 32])
    n = issue()
    go(us[0], "issue", issue=n)
    import shutil
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, MID))
    r = row(draw(view="issue"), f"wi-{n}")
    assert "폰 불편" in r and "/memos/" not in r and "지운 녹음" in r


def test_아무것도_없으면_다음_걸음을_말한다():
    thought("생각")
    html = draw(view="issue")
    assert "아직 이슈로 만든 것이 없다" in html and 'href="/thoughts?view=done"' in html


# ── 녹음 행의 자취와 「일 아님」 ─────────────────────────────────────────────


def test_녹음_행에_그_녹음의_이슈_번호가_선다():
    rid, other = thought("생각", "261230_090500"), thought("둘째", "261229_120000")
    us = three(thoughts=[rid])
    thoughts.add_memo(rid, MID, "edge03")
    n = issue()
    go(us[0], "issue", issue=n)
    html = draw()
    r = row(html, rid)
    assert r.index("폰 불편") < r.index(f'href="/issues/{n}"') and f"이미 정리한 메모는 남는다. 이미 만든 이슈 #{n} 는 남는다." in r
    assert f'data-made="{n}"' in r and "/issues/" not in row(html, other) and "data-made" not in row(html, other)


def test_일_아님인_녹음은_정리_안_한_것에서_빠진다():
    a, b = thought("하나", "261230_090500"), thought("둘", "261229_120000")
    assert row(draw(), a).count('data-do="off"') == 2                 # ⋯ 와 펼친 행
    went.add([{"rid": a, "act": "off"}])
    html = draw()
    r = row(html, a)
    assert chips(html)[1] == "정리 안 한 것 1" and "일 아님" in r and r.count('data-do="on"') == 1 and 'data-do="off"' not in r
    assert re.findall(r'data-rid="([0-9a-f]{32})"', draw(view="todo")) == [b]
    assert re.findall(r'data-rid="([0-9a-f]{32})"', draw(view="todo", stay=a)) == [a, b]


def test_정리한_녹음에는_일_아님을_두지_않는다():
    a = thought("하나")
    _memo(MID, notes(("제목", "글")), thoughts=[a])
    thoughts.add_memo(a, MID, "edge03")
    assert 'data-do="off"' not in row(draw(), a)


# ── 못 읽는 기록 ────────────────────────────────────────────────────────────


@pytest.mark.parametrize("view", ["", "todo", "done", "issue"])
def test_기록을_못_읽으면_말하고_고치는_단추를_안_세운다(view):
    a = thought("하나")
    us = three()
    broken()
    html = draw(view=view)
    assert html.count("이슈로 간 기록을 읽지 못했다 — 녹음과 정리한 글은 그대로다") == 1 and 'data-broken="1"' in html
    listed = html[html.index("data-th-list"):html.index("data-th-bar")]
    assert not re.search(r'data-do="(issue|off|on)"', listed)
    assert chips(html) == ["모두", "정리 안 한 것 1", "정리한 것", "이슈가 된 것"]
    if view == "done":
        assert units(html) == us and "<input" not in row(html, us[0]) and 'data-pick="0"' in row(html, us[0])
    elif view != "issue":
        assert a in html
    with open(os.path.join(thoughts.QUICK_DIR, "went.json")) as f:
        assert f.read() == "{깨짐"


def test_그릴_때_기다리던_것을_맞추고_실패는_삼킨다(monkeypatch):
    us = three()
    _memo(NEW, notes(("묶은 것", "글")), status="처리중")
    went.wait(NEW, [went.row(*went.find(us[0]), "into", into=NEW)])
    assert " gone" not in row(draw(view="done"), us[0]).split(">")[0]
    _memo(NEW, notes(("묶은 것", "글")))
    assert "묶어 정리함" in row(draw(view="done"), us[0])

    def boom():
        raise PermissionError(13, "자리")
    monkeypatch.setattr(went, "settle", boom)
    assert units(draw(view="done"))


def test_녹음을_다_지워도_정리한_것은_보인다():
    us = three()
    html = draw(view="done")
    assert units(html) == us and "data-reader" in html
    assert "쌓인 녹음이 없다" in draw()


def test_행은_혼자서도_그려진다():
    """메모 상세(`memos`)가 같은 행을 쓴다."""
    us = three()
    meta, unit = memos.load_meta(MID), went.of_memo(MID)[0]
    assert tw.unit_row(MID, meta, unit, None, [], NOW) == row(draw(view="done"), us[0])


# ── 묶어 정리하는 중(이슈 #20856 판 2) ───────────────────────────────────

RUN, RUN2 = "20261230-150000-aa", "20261230-151000-bb"


def live(monkeypatch, *labels):
    calls = []
    monkeypatch.setattr(tidy.meetings, "_live_run_labels", lambda: calls.append(1) or set(labels))
    return calls


def bundle(mid, us, recs=(), status="처리중", **meta):
    """주제 `us` 를 묶는 중인 새 메모."""
    _memo(mid, "", status=status, thoughts=list(recs), recs=list(recs), units=list(us), who="edge03", at=int(NOW),
          run={"label": mid, "at": int(NOW) - 600}, **meta)
    went.wait(mid, [went.row(*went.find(u), "into", into=mid) for u in us])
    return mid


def test_running_bundle_stands_on_top_of_done_view(monkeypatch):
    us = three()
    rid = thought("녹음", "261230_100000")
    bundle(RUN, us[:2], [rid])
    _memo(RUN2, "", status="처리중", thoughts=[rid], recs=[rid], units=[], run={"label": RUN2, "at": int(NOW)})    # 녹음뿐인 것
    calls = live(monkeypatch, RUN, RUN2)
    html = draw(view="done")
    assert len(calls) == 1
    top = html[html.index("data-th-list"):]
    assert top.index('data-g="run"') < top.index(f'data-g="{MID}"') and f'id="w-{RUN2}"' not in html
    r = row(html, f"w-{RUN}")
    for part in ('class="th-it th-r"', f'data-rid="w-{RUN}"', 'data-kind="run"', 'data-pick="0"', "정리한 것 2 · 녹음 1",
                 "정리 중 · edge03 계정 · 16:12 시작 · 보통 1~3분", f'href="/memos/{RUN}"'):
        assert part in r, part
    assert "<input" not in r and 'data-do="rerun"' not in r and 'data-do="raw"' not in r
    assert f'id="w-{RUN}"' not in draw() and f'id="w-{RUN}"' not in draw(view="issue")
    live(monkeypatch)
    r = row(draw(view="done"), f"w-{RUN}")
    assert "정리하지 못했다" in r and f'action="/memos/{RUN}/rerun"' in r and 'data-do="raw"' not in r
    memos._write_meta(RUN, {**memos.load_meta(RUN), "one": True})
    r = row(draw(view="done"), f"w-{RUN}")
    assert "이슈 글을 못 썼다" in r and 'data-do="rerun"' in r and f'data-mid="{RUN}">받아쓴 그대로 열기</button>' in r
    live(monkeypatch, RUN)
    r = row(draw(view="done"), f"w-{RUN}")
    assert "이슈 글 쓰는 중" in r and "기다리지 않고 받아쓴 그대로 열기" in r and 'data-do="rerun"' not in r
    n = issue()
    went.add([{"mid": RUN, "key": went.WHOLE, "act": "issue", "issue": n}])
    r = row(draw(view="done"), f"w-{RUN}")                       # 먼저 담은 것에는 단추가 없다
    assert 'data-do="raw"' not in r and 'data-do="rerun"' not in r


def test_running_bundle_stands_only_on_the_first_page(monkeypatch):
    us = three()
    bundle(RUN, us[:1])
    live(monkeypatch, RUN)
    monkeypatch.setattr(tp, "PAGE_SIZE", 1)
    assert f'id="w-{RUN}"' in draw(view="done") and f'id="w-{RUN}"' not in draw(view="done", page=2)


def test_bundled_topic_cannot_be_picked_until_it_fails(monkeypatch):
    us = three()
    bundle(RUN, us[:2])
    calls = live(monkeypatch, RUN)
    html = draw(view="done")
    assert len(calls) == 1
    r = row(html, us[0])
    assert 'data-pick="0"' in r and "<input" not in r and 'data-do="make"' not in r and 'data-do="off"' not in r
    assert re.search(rf'<a class="th-is" href="/memos/{RUN}"><span[^>]*>hourglass_top</span><span>묶는 중</span></a>', r)
    assert " gone" not in r.split(">")[0] and 'data-do="copy"' in r
    assert picks_of(html)[0] == [[us[2], "보던 자리", int(NOW) - 3600, 2]]
    assert chips(html)[2] == "정리한 것 3"
    detail = tp.memo_part(MID, memos.load_meta(MID), tw.book(), "tok")
    assert "묶는 중" in row(detail, us[0]) and 'data-pick="0"' in row(detail, us[0]) and picks_of(detail)[0][0][0] == us[2]
    live(monkeypatch)
    html = draw(view="done")
    r = row(html, us[0])
    assert 'data-pick="1"' in r and 'data-do="make"' in r and 'data-do="off"' in r and "묶는 중" not in r
    assert [p[0] for p in picks_of(html)[0]] == us[:3]


def test_topics_all_waiting_still_count_as_left(monkeypatch):
    us = three(todos=())
    bundle(RUN, us)
    live(monkeypatch, RUN)
    html = draw(view="done")
    assert units(html) == us and chips(html)[2] == "정리한 것 3"
    assert picks_of(html) == [[]]


def test_make_opens_the_done_view_with_ids():
    us = three()
    root = lambda **q: draw(frag=1, **q).split(">")[0]        # noqa: E731
    got = root(make=MID)
    assert 'data-view="done"' in got and f'data-make="{",".join(us[:3])}"' in got
    n = issue()
    go(us[0], "issue", issue=n), go(us[1], "off")
    assert f'data-make="{us[2]}"' in root(make=MID)
    go(us[2], "issue", issue=n)
    assert f'data-make="{us[0]},{us[2]}"' in root(make=MID)       # 남은 것이 없으면 이슈가 된 주제
    for mid in ("20000101-000000-zz", "../x", ""):
        got = root(make=mid)
        assert "data-make" not in got and ('data-view="done"' in got) == bool(mid)
    _memo(RUN, notes(("아직", "글")), status="처리중")
    assert "data-make" not in root(make=RUN)


def test_make_of_a_memo_with_nothing_left_and_no_issue_opens_nothing():
    us = three(todos=())
    for u in us:
        go(u, "off")
    assert "data-make" not in draw(frag=1, make=MID).split(">")[0]


def test_memo_detail_root_and_bar(monkeypatch):
    three()
    account("edge03", 73)
    html = tp.memo_part(MID, memos.load_meta(MID), tw.book(), "tok")
    root = html.split(">")[0]
    assert 'data-reader="acct:edge03"' in root and 'data-text="write"' in root and 'data-open="window"' in root
    assert "<b>edge03</b> 계정이 읽는다" in html and 'data-do="go"' in html


def test_before_lists_issues_of_the_bundled_topics():
    us = three(OLD)
    n, other = issue(), issue("다른 것")
    _memo(MID, notes(("묶은 것", "글")), units=us[:3], at=int(NOW))
    go(us[0], "issue", issue=n), go(us[1], "off"), go(us[2], "into", into=MID)
    html = draw(view="done")
    said = re.findall(r'<p class="th-was".*?</p>', html)
    assert len(said) == 1 and f"#{n}</a>" in said[0] and f"#{other}<" not in said[0] and said[0].count("<a ") == 1
    assert said[0] in tp.memo_part(MID, memos.load_meta(MID), tw.book(), "tok")


# ── 진 묶음의 재료가 딴 데로 갔을 때(Task 3 리뷰) ─────────────────────────


def failed(monkeypatch, us, recs=(), **meta):
    """주제 `us` 를 묶다가 진 메모 `RUN`. 녹음 행에도 선다."""
    bundle(RUN, us, recs, one=True, **meta)
    for rid in recs:
        thoughts.add_memo(rid, RUN, "edge03")
    live(monkeypatch)
    return RUN


def offered(rid=None):
    """(「정리하는 것」에 진 묶음이 서나, 녹음 행의 (줄, 다시 하기, 받아쓴 그대로))."""
    top = f'id="w-{RUN}"' in draw(view="done")
    if rid is None:
        return top
    r = row(draw(), rid)
    return top, ('class="th-m bad"' in r, f'action="/memos/{RUN}/rerun"' in r, f'data-mid="{RUN}">받아쓴' in r)


HERE, GONE_AWAY = (True, (True, True, True)), (False, (True, False, False))     # 줄은 남고 단추와 묶음이 빠진다


@pytest.mark.parametrize("act", ["issue", "off"])
def test_failed_bundle_steps_back_when_material_is_taken(monkeypatch, act):
    us = three()
    rid = thought("녹음", "261230_100000")
    failed(monkeypatch, us[:2], [rid])
    assert offered(rid) == HERE
    go(us[2], "off")                                    # 재료가 아닌 주제는 상관없다
    assert offered(rid) == HERE
    go(us[1], act, **({"issue": issue()} if act == "issue" else {}))
    assert offered(rid) == GONE_AWAY
    if act == "off":
        went.undo([us[1]])
        assert offered(rid) == HERE


def test_failed_bundle_steps_back_while_another_bundle_holds_its_material(monkeypatch):
    us = three()
    failed(monkeypatch, us[:2])
    bundle(RUN2, us[1:2])
    live(monkeypatch, RUN2)
    assert not offered() and f'id="w-{RUN2}"' in draw(view="done")
    live(monkeypatch)                                   # 뒤의 것도 지면 둘 다 선다
    assert offered() and f'id="w-{RUN2}"' in draw(view="done")
    memos._write_meta(RUN2, {**memos.load_meta(RUN2), "status": "완료"})
    assert not offered()                                # 다 되면 그 메모로 묶였다
    went.undo([us[1]])
    assert offered()


def test_failed_redo_of_the_memo_that_holds_the_material_stays(monkeypatch):
    us = three()
    _memo(OLD, notes(("묶은 것", "글")), units=us[:2], at=int(NOW))
    go(us[0], "into", into=OLD), go(us[1], "into", into=OLD)
    failed(monkeypatch, [], redo_of=OLD)
    memos._write_meta(RUN, {**memos.load_meta(RUN), "units": us[:2]})
    assert offered()                                    # 제 앞 메모로 묶인 것은 제 것이다
    memos._write_meta(RUN, {**memos.load_meta(RUN), "redo_of": None})
    assert not offered()


def test_failed_rewrite_stays_while_it_holds_material(monkeypatch):
    """재료 하나가 이슈가 됐어도 이 메모로 묶인 것이 남았으면 줄이 선다 — 숨으면 그 생각이 어느 보기에도 없다."""
    us = three()
    failed(monkeypatch, us[:2])
    go(us[0], "issue", issue=issue())
    assert not offered()
    go(us[1], "into", into=RUN)
    assert offered()
    went.undo([us[1]])
    assert not offered() and f'id="{us[1]}"' in draw(view="done")


def test_buttons_of_a_memo_deleted_while_drawing_are_dropped(monkeypatch):
    us = three()
    failed(monkeypatch, us[:2])
    states = tw.States()
    m = states.get(RUN)
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, RUN))
    assert tw.memo_acts(m, tw.book(), "tok", states) == ""


def test_deleted_source_memo_does_not_count_against_a_failed_bundle(monkeypatch):
    us, others = three(), three(OLD)
    failed(monkeypatch, [us[0], others[0]])
    go(us[0], "issue", issue=issue())
    assert not offered()
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, MID))
    assert offered()
    go(others[0], "off")
    assert not offered()


@pytest.mark.parametrize("later", ["run", "fail", "done", ""])
def test_only_the_newest_memo_of_a_recording_offers_its_failed_line(monkeypatch, later):
    """녹음뿐인 메모 둘 — 뒤의 것이 있으면 앞의 못 쓴 줄에는 단추가 없다."""
    rid = thought("녹음", "261230_100000")
    failed(monkeypatch, [], [rid])
    if later:
        _memo(RUN2, "", status="완료" if later == "done" else "처리중", thoughts=[rid], recs=[rid], units=[], one=True,
              run={"label": RUN2, "at": int(NOW)})
        thoughts.add_memo(rid, RUN2, "edge03")
        live(monkeypatch, *([RUN2] if later == "run" else []))
        if later == "done":
            went.add([went.whole_row(RUN2, memos.load_meta(RUN2), issue())])
    r = row(draw(), rid)
    assert "이슈 글을 못 썼다" in r
    assert (f'action="/memos/{RUN}/rerun"' in r, f'data-mid="{RUN}">받아쓴' in r) == (not later, not later)
    assert (f'data-mid="{RUN2}">' in r) == (later in ("run", "fail"))
    assert (f'action="/memos/{RUN2}/rerun"' in r) == (later == "fail")


def test_filter_reaches_the_running_bundles(monkeypatch):
    us = three(subject="원래 메모")
    bundle(RUN, us[:2], subject="새 묶음")
    live(monkeypatch, RUN)
    here = lambda q: f'id="w-{RUN}"' in draw(view="done", q=q)      # noqa: E731
    assert here("") and here("잘린다") and here("겹친다") and here("새 묶음") and here("원래 메모")
    assert not here("보던 자리")                        # 재료가 아닌 주제
    html = draw(view="done", q="없는말")
    assert f'id="w-{RUN}"' not in html and 'data-g="run"' not in html
    assert "「없는말」이 든 정리한 것을 못 찾았다" in html and "필터 지우기</a>" in html


# ── 이슈가 된 녹음 지우기 ───────────────────────────────────────────────────


def filed(text, at="261229_185200", title="만든 이슈"):
    """그 녹음에서 바로 만든 이슈 — 지울 것이다."""
    rid = thought(text, at)
    went.add([{"rid": rid, "act": "issue", "issue": issue(title)}])
    return rid


def clean_of(html):
    got = re.search(r'<div class="th-clean" data-th-clean.*?</button></div>', html, re.S)
    return got.group(0) if got else ""


def test_이슈가_된_것에_지울_수와_단추가_선다():
    filed("생각")
    html = draw(view="issue", frag=1)
    bar, button = clean_of(html), re.search(r'<button[^>]*data-do="clean"[^>]*>([^<]*)</button>', html)
    assert "<b>이슈가 된 녹음 1건</b>" in bar and "이슈는 지워지지 않는다" in bar and 'data-kept="0"' in bar and "data-wd-foot" in bar
    assert button.group(1) == "녹음 1건 지우기" and 'data-pact="clean"' in button.group(0) and 'class="btn sm danger"' in button.group(0)
    assert re.search(r'data-ids="([^"]*)"', bar).group(1).split(",") == thoughtclean.pile(tw.book(), tw.States()).ids
    assert 'class="th-kept"' not in html and html.index("data-th-list") < html.index('class="th-clean"') < html.index("data-th-bar")


@pytest.mark.parametrize("left, busy, unsure, say", [
    (0, 0, 0, "이슈는 지워지지 않는다"),
    (2, 0, 0, "다른 주제가 남은 녹음 2건은 빠졌다"),
    (0, 2, 0, "정리하는 중인 녹음 2건은 빠졌다"),
    (0, 0, 2, "어느 이슈가 됐는지 확실하지 않은 녹음 2건은 빠졌다"),
    (2, 0, 1, "주제가 남았거나 확실하지 않은 녹음 3건은 빠졌다"),
    (1, 2, 0, "주제가 남았거나 확실하지 않은 녹음 3건은 빠졌다")])
def test_뺀_까닭을_말한다(left, busy, unsure, say):
    got = tp.clean_html(thoughtclean.Pile(["a" * 32], left, busy, unsure), "")
    assert f">{say}</span>" in got and f'data-kept="{left + busy + unsure}"' in got


def test_지울_것이_없으면_단추가_없다():
    rid = thought("생각", "261229_185200")
    us = three(thoughts=[rid])
    thoughts.add_memo(rid, MID, "edge03")
    go(us[0], "issue", issue=issue())
    html = draw(view="issue")
    assert '<p class="th-kept">다른 주제가 남은 녹음 1건은 빠졌다</p>' in html and 'data-do="clean"' not in html and "data-fab-pact=\"clean\"" not in html
    assert tp.clean_html(thoughtclean.Pile([], 0, 0, 0), "") == ""


def test_필터가_걸리면_걸린_이슈의_녹음만():
    a = filed("하나", title="첫째 이슈")
    filed("둘", "261228_120000", title="둘째 이슈")
    bar = clean_of(draw(view="issue", q="첫째"))
    assert "<b>걸린 이슈의 녹음 1건</b>" in bar and f'data-ids="{a}"' in bar
    assert "<b>이슈가 된 녹음 2건</b>" in draw(view="issue")
    html = draw(view="issue", q="없는말")
    assert 'data-do="clean"' not in html and 'class="th-kept"' not in html


def test_다른_보기에는_안_선다():
    filed("생각")
    for view in ("", "todo", "done"):
        html = draw(view=view)
        assert "data-th-clean " not in html and 'data-do="clean"' not in html and 'data-fab-pact="clean"' not in html


def test_다음_쪽의_이슈도_센다(monkeypatch):
    monkeypatch.setattr(tp, "PAGE_SIZE", 1)
    ids = [filed("하나"), filed("둘", "261228_120000")]
    for page in (1, 2):
        bar = clean_of(draw(view="issue", page=page))
        assert "<b>이슈가 된 녹음 2건</b>" in bar and sorted(re.search(r'data-ids="([^"]*)"', bar).group(1).split(",")) == sorted(ids)


def test_기록을_못_읽으면_안_선다():
    filed("생각")
    broken()
    html = draw(view="issue")
    assert "data-th-clean " not in html and 'data-do="clean"' not in html and 'class="th-kept"' not in html


def test_폰_더하기에_녹음_지우기가_단추와_함께_선다():
    thought("생각")
    assert 'data-fab-pact="clean"' not in draw(view="issue")
    filed("지울 것", "261228_120000")
    assert 'data-fab-pact="clean"' in draw(view="issue")
