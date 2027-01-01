"""아이디어 통화를 녹음처럼 골라 이슈로(이슈 #20896 의 통화, #20897 의 묶음) — 하나씩이든 하나로든 만들어지고, 글 쓰는 세션은 두 사람 말로 읽고,
통화는 이슈가 돼도 저절로 지워지지 않는다. 자리는 `isolate` 의 임시 폴더고 진짜 세션은 안 띄운다."""
import hashlib
import importlib.util
import os
import re
import time

import pytest

import ideabatch
import ideacall
import ideacall_page
import ideafrom
import ideamake
import ideaseed
import make_page
import memos
import thoughtclean
import thoughts
import thoughts_make as tk
import thoughts_page as tp
import tidy
from test_ideabatch import A, B, C, TA, TC, items, live, one_text, ran, start, view, write  # noqa: F401 — live·ran 은 픽스처다
from test_ideamake import T, down, here, made, rounds, timers, told  # noqa: F401 — timers·told 는 픽스처다
from test_tidy import call as talked
from test_tidy import prompts, setting, thought  # noqa: F401 — prompts 는 픽스처다
from test_thoughts_make import same

TB = "12-27 18:02"          # `talked` 의 때
TB_ = "12-26 15:00"         # 이어 간 통화의 때


def three(ran, live):
    """녹음, 통화, 녹음의 글이 다 써진 묶음."""
    rids = [thought("가", A), talked(), thought("다", C)]
    bid = start(rids)
    first = [it["rids"][0] for it in items(bid)]
    at = {rids[0]: TA, rids[1]: TB, rids[2]: TC}
    write(ran[-1], *((f"{n}째", at[r]) for n, r in enumerate(first, 1)), live=live)
    ideabatch.refresh(bid)
    return rids, bid


def page(rid):
    return ideacall_page.page("/thoughts/call/" + rid, {"frag": ["1"]}, "tok")[1]


def plain(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))


# ── 글 쓰는 세션의 지시문 ───────────────────────────────────────────────────


def test_each_prompt_reads_a_call_as_two_people(prompts):
    start([thought("가", A), talked()])
    raw, said = memos.read_text(memos.list_memos()[0]["id"], "raw.txt"), " ".join(prompts[0].split())
    assert "EXACTLY 2 `## <제목>` sections" in said and "Part of the material is a phone call" in said and "`(아르고)`" in said
    assert "gets EXACTLY ONE `## ` section" in said and re.search(r"## \d\. 2026-12-27 18:02 통화 \(312초\)", raw)
    assert memos.list_memos()[0]["calls"] == ["아르고"]


def test_one_prompt_has_the_note_without_the_each_line(prompts):
    start([thought("가", A), talked()], "one")
    said = " ".join(prompts[0].split())
    assert "exactly one `## <제목>` section" in said and "phone call" in said and "numbered recordings" not in said


def test_recordings_only_keep_the_each_prompt_byte_for_byte(prompts):
    start([thought("가", A), thought("나", C)])
    assert "phone call" not in prompts[0] and "통화" not in prompts[0]
    got = memos.PROMPT_EACH.format(d="/D", shut_note="SHUT", title="T", glossary="/G", notify_done="N", call_note="", n=2)
    assert hashlib.sha256(got.encode()).hexdigest() == "7a4ce22e5f5cb32681d50a19c813ca53978d48e35d1565c8c2a547f0237ac363"      # 통화를 더하기 전의 것


# ── 만들기와 지우기 ─────────────────────────────────────────────────────────


def test_a_call_among_recordings_makes_its_own_issue_and_stays(ran, live, told):
    (a, c, b), bid = three(ran, live)
    assert len(items(bid)) == 3 and not any(it["raw"] for it in items(bid))
    assert all(made(bid)) and len(set(made(bid))) == 3
    assert set(rounds(bid)[0]["rids"]) == {a, b}                # 지울 것으로 세지 않는다
    ideamake.seen(bid, T)
    assert down(bid)["n"] == 2 and "녹음 2건을" in plain(make_page.strip([ideabatch.load(bid)], T))
    assert ideamake.due(T + 11) == 2 and here(a, c, b) == [False, True, False]
    assert down(bid, T + 12) == {"state": "done", "n": 2, "left": 0, "stay": 0}      # 통화를 「남겼다」로 세지도 않는다
    assert view().solo(c) and thoughtclean.wipe([c]) == ([], [c])


def test_a_call_alone_has_nothing_to_delete(ran, live, told):
    c = talked()
    bid = start([c])
    write(ran[-1], ("통화의 글", TB), live=live)
    ideabatch.refresh(bid)
    assert all(made(bid)) and rounds(bid)[0]["rids"] == [] and down(bid) is None
    ideamake.seen(bid, T)
    assert ideamake.wipe_now(bid) == {"done": [], "left": []} and ideamake.due(T + 99) == 0 and here(c) == [True]
    assert tk.soon_html([ideabatch.load(bid)], T) == '<div class="th-soon" data-th-soon></div>'


def test_a_call_and_a_recording_as_one(ran, live, told):
    a, c = thought("가", A), talked()
    bid = start([a, c], "one")
    write(ran[-1], ("하나로", f"{TA}, {TB}"), live=live)
    ideabatch.refresh(bid)
    n, = set(made(bid))
    assert n and {i["id"] for i in view().issues_of(c)} == {i["id"] for i in view().issues_of(a)} == {n}
    ideamake.seen(bid, T)
    assert ideamake.due(T + 11) == 1 and here(a, c) == [False, True]


def test_spoken_text_says_who_spoke_and_the_call_page_names_the_issue(ran, live, told):
    setting("thoughts.issue_text", "raw")
    c = talked()
    bid = start([c])
    it, = items(bid)
    assert not ran and it["raw"] and it["title"] == "아침 알림을 줄이고 싶어." and "「아르고」의 말은 제안이고" in it["body"] and "아르고: 밤에는" in it["body"]
    n, = made(bid)
    html = page(c)
    assert f"이슈로 만들었다 {n}" in plain(html).replace("#", "").replace("circle ", "") and 'data-do="tidy"' not in html
    assert ideacall.Door.tidy(c)["why"] == "made"


def test_a_call_already_picked_is_not_tidied_by_itself(ran, live, monkeypatch):
    """끊고 2분까지 다시 듣는 사이 받아쓴 그대로 골랐다 — 그 뒤의 저절로 하는 정리가 둘째 글을 만들지 않는다."""
    setting("thoughts.issue_text", "raw")
    monkeypatch.setattr(ideacall, "MINE_MIN", 1)
    c = talked()
    start([c])
    assert ideacall.Door.tidy(c) == {"why": "made", "say": "이미 이슈로 만들려고 골랐다"} and not ran


def test_the_issue_says_it_came_from_a_call(ran, live, told):
    (_a, c, _b), bid = three(ran, live)
    n = next(i for it, i in zip(items(bid), made(bid)) if it["rids"] == [c])
    assert {"label": f"통화 {TB}", "href": f"/thoughts/call/{c}"} in ideaseed.Door.origin(n)
    thoughts.delete(c, "/nowhere")
    assert {"label": "지운 통화", "href": ""} in ideaseed.Door.origin(n)


@pytest.mark.parametrize("many", ["each", "one"])
@pytest.mark.parametrize("plain_", [False, True])
def test_the_bar_counts_what_the_server_makes(ran, live, many, plain_):
    """통화 하나만, 녹음과 섞어, 글이 이미 있을 때 — 화면이 누르기 전에 세는 수와 서버가 묶는 수가 같다."""
    setting("thoughts.issue_text", "raw" if plain_ else "write")
    a, c, b = thought("가", A), talked(), thought("다", C)
    assert same([c], many, raw=plain_)["n"] == 1
    if not plain_:
        write(ran[-1], ("통화의 글", TB), live=live)
    got = same([a, c, b], many, raw=plain_)
    assert got["n"] == (3 if many == "each" else 1) and got["write"] is not plain_


# ── 행과 주소 ───────────────────────────────────────────────────────────────


def row(rid, **q):
    html = tp.page("/thoughts", {k: [v] for k, v in q.items()}, token="tok")[1]
    return re.search(rf'<article class="[^"]*" id="{rid}".*?</article>', html, re.S).group(0), html


def test_the_row_uses_the_new_names(ran, live):
    c = talked()
    got, html = row(c)
    assert got.count('data-do="make"') == 2 and ">이슈 글 쓰기</button>" in got and "이슈로</button>" not in html
    assert f'["{c}", ' in html and re.search(rf'\["{c}", "[^"]*", \d+, 3\]', html)       # 하루 모두 고르기도 통화로 센다
    bid = start([c])
    assert "이슈 글 쓰는 중 · 이슈는 아직 없다" in row(c)[0] and f'href="/thoughts/make/{bid}"' in row(c)[0]
    assert "이슈 글 쓰는 중" in plain(page(c))
    write(ran[-1], ("통화의 글", TB), live=live)
    assert "이슈 글 다 씀" in row(c, view="todo")[0]


def test_written_text_of_a_call_outside_a_batch_opens_the_call(ran, live):
    c = talked()
    mid = tidy.start([c], tidy.reader()["key"], "o", one=True)
    live.add(mid)
    write(mid, ("통화의 글", TB), live=live)
    got = row(c)[0]
    assert f'href="/thoughts/call/{c}"><span' in got.replace(' data-memo="' + mid + '"', "") and "살펴보고 만들기" in got and f"/memos/{mid}" not in got


def test_one_prefix_serves_the_call_the_batch_and_the_sound(ran, live):
    """접두 `/thoughts/` 는 하나뿐이다 — 한쪽 화면만 이으면 다른 쪽이 404 다."""
    spec = importlib.util.spec_from_file_location("meetings_plugin_call", os.path.join(os.path.dirname(ideacall.__file__), "plugin.py"))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    a, c = thought("가", A), talked()
    bid = start([a, c])
    assert "오간 말" in plugin._thoughts_get("/thoughts/call/" + c, {}, "tok")[1]
    assert "살펴보고 만들기" in plugin._thoughts_get("/thoughts/make/" + bid, {}, "tok")[1]
    assert plugin._thoughts_get("/thoughts/make/room", {}, "tok")[0] == 200
    with open(os.path.join(thoughts.QUICK_DIR, a, "audio.ogg"), "wb") as f:
        f.write(b"OggS")
    assert plugin._thoughts_get(f"/thoughts/{a}/audio", {}, "tok")[0] == 200
    assert plugin._thoughts_get(f"/thoughts/call/{a}", {}, "tok")[0] == 404


# ── 이어 간 통화(이슈 #20896 판 2) ──────────────────────────────────────────


def onward(ref, at=B, key="이어"):
    """`ref` 를 이어 간 통화 하나. 찾은 것도 하나 있다."""
    return ideacall.Door.keep({"key": key, "at": int(time.mktime(time.strptime(at, "%y%m%d_%H%M%S"))), "secs": 60, "device": "폰", "name": "아르고", "why": "user",
                               "seed": ref, "finds": [{"title": "#12 알림 줄이기", "href": "/issues/12"}],
                               "lines": [{"who": "me", "text": "아침 한 번이면 된다"}, {"who": "call", "text": "점심은요?"}]})


def test_a_call_that_went_on_is_written_with_what_it_went_on_from(ran, live, told, prompts):
    """통화만 골라도 「정리」와 같은 글이다. 앞의 녹음도 이 이슈로 간 것이라 함께 지워지고, 통화는 남아 지운 것을 안다."""
    a = thought("알림이 잦다", A)
    c = onward(a)
    bid = start([c])
    b, meta = ideabatch.load(bid), memos.load_meta(ran[-1])
    assert (b["picks"], b["n"], b["gone"], b["items"][0]["rids"], b["items"][0]["talk"]) == ([c], 1, 0, [a, c], c) and start([c]) == bid and len(ran) == 1
    assert (meta["recs"], meta["talk"], meta["one"], meta["batch"]) == ([a, c], c, True, bid) and memos.GOES_ON in memos.read_text(ran[-1], "raw.txt")
    write(ran[-1], ("아침에 한 번", f"{TA}, {TB_}"), live=live)
    ideabatch.refresh(bid)
    assert make_page.ONWARD in make_page.get(f"/thoughts/make/{bid}", {"frag": ["1"]})[1]
    n, = made(bid)
    assert {i["id"] for i in view().issues_of(a)} == {i["id"] for i in view().issues_of(c)} == {n} and rounds(bid)[0]["rids"] == [a]
    ideamake.seen(bid, T)
    assert ideamake.due(T + 11) == 1 and here(a, c) == [False, True]
    assert ideafrom.origin(a) == ("지운 녹음", "") and "이어 온 글 · 지운 녹음" in plain(page(c))


def test_a_topic_a_call_went_on_from_goes_into_the_same_issue(ran, live, told):
    a = thought("알림이 잦다", A)
    mid, u = one_text(a, ran, live, "알림을 줄인다")
    c = onward(u)
    bid = start([c])
    it, = items(bid)
    assert (it["rids"], it["tops"], it["talk"]) == ([c], [u], c)
    write(ran[-1], ("아침에 한 번", f"{TA}, {TB_}"), live=live)
    ideabatch.refresh(bid)
    assert ideabatch.rewrite(bid, tidy.reader()["key"])          # 다시 써도 이어 간 통화다
    assert memos.load_meta(ran[-1])["talk"] == c and set(memos.load_meta(ran[-1])["units"]) == {u}
    write(ran[-1], ("다시 쓴 글", f"{TA}, {TB_}"), live=live)
    ideabatch.refresh(bid)
    n, = made(bid)
    assert {i["id"] for i in view().issues_of(a)} == {n} and ideamake.seen(bid, T) and ideamake.due(T + 11) == 1 and here(a, c) == [False, True]


def test_a_call_and_its_source_picked_as_one_read_as_one_thought(ran, live):
    a = thought("알림이 잦다", A)
    c = onward(a)
    start([a, c], "one")
    assert memos.load_meta(ran[-1])["talk"] == c


def test_picked_one_by_one_a_call_stands_alone_and_its_source_is_kept(ran, live, told, prompts):
    """하나씩이면 고른 대로다. 이어 온 녹음은 이슈가 안 됐으니 안 지운다."""
    a, b = thought("알림이 잦다", A), thought("다른 것", C)
    c = onward(a)
    bid = start([c, b])
    assert [it["rids"] for it in items(bid)] == [[c], [b]] and "talk" not in memos.load_meta(ran[-1])
    write(ran[-1], ("통화", TB_), ("다른", TC), live=live)
    ideabatch.refresh(bid)
    assert all(made(bid)) and rounds(bid)[0]["rids"] == [b]
    ideamake.seen(bid, T)
    assert ideamake.due(T + 11) == 1 and here(a, b, c) == [True, False, True]


def test_each_prompt_keeps_its_rule_when_the_call_found_something(prompts):
    start([onward(thought("알림이 잦다", A)), thought("다른 것", C)])
    said = " ".join(prompts[0].split())
    assert "gets EXACTLY ONE `## ` section" in said and "Nobody said them" in said and "ONE thought" not in said


def test_a_source_being_written_makes_the_call_wait(ran, live):
    a = thought("알림이 잦다", A)
    start([a])
    c = onward(a)
    with pytest.raises(tidy.NoTidy) as e:
        start([c])
    assert e.value.word == "busy" and len(ran) == 1 and len(ideabatch._every()) == 1


def test_a_call_already_an_issue_does_not_file_its_source(ran, live, told):
    a = thought("알림이 잦다", A)
    c = onward(a)
    setting("thoughts.issue_text", "raw")           # 받아쓴 그대로는 고른 것만이다
    bid = start([c])
    assert items(bid)[0]["rids"] == [c] and all(made(bid)) and rounds(bid)[0]["rids"] == []
    setting("thoughts.issue_text", "write")
    with pytest.raises(tidy.NoTidy):
        start([c])
    assert here(a) == [True] and not view().issues_of(a)
