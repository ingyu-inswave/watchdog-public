"""「아이디어」 화면(`thoughts_page`, 이슈 #20744)의 서버 몫 — 목록, 보기, 필터, 쪽, 소리, 단추의 답. 자리는 `isolate.py` 가 tmp 로 돌린다."""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

import apprec
import console
import ideacall
import memos
import memounits
import recdoor
import thoughts
import thoughts_page as tp
import tidy
import tracker
import ui
import went
from helpers import LiveConsole
from test_recdoor import tool  # noqa: F401 — 글로 바꾸는 도구가 깔린 자리(자동)
from test_thoughts import OGG, ogg_page
from test_tidy import account, ran, setting, thought  # noqa: F401
from test_went import _memo

NOW = time.mktime((2026, 12, 26, 16, 22, 0, 0, 0, -1))


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(tp, "_now", lambda: NOW)


def stamp(at):
    return int(time.mktime(time.strptime(at, "%y%m%d_%H%M%S")))


def patch(rid, **over):
    thoughts._write_meta(dict(thoughts.load_meta(rid), **over))


def pending(at, state="queued", n=0, **over):
    """아직 글이 아닌 바로 녹음."""
    data = OGG + ogg_page(48000 * (30 + n), at.encode())
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "name": "q.ogg", "title": "", "kind": "quick",
                      "src": "quick", "at": at}, "폰 1")["id"]
    if state == "receiving":
        apprec.part(rid, 0, data[:len(data) // 2])
        return rid
    apprec.part(rid, 0, data)
    if state != "queued" or over:
        apprec.update(rid, state=state, **over)
    return rid


def draw(**q):
    code, body, ctype, *_ = tp.page("/thoughts", {k: [str(v)] for k, v in q.items()}, token="tok")
    assert code == 200 and ctype is None
    return body


def rows(html):
    return re.findall(r'<article class="[^"]*" id="([0-9a-f]{32})"', html)


def row(html, rid):
    return re.search(rf'<article class="[^"]*" id="{rid}".*?</article>', html, re.S).group(0)


def chips(html):
    seg = re.search(r'<div class="chips wf-seg".*?</div>', html, re.S).group(0)
    return re.findall(r">([^<>]*)</a>", seg)


def memo(state="완료", title="신입 교육", **over):
    mid = memos.create_memo("글", title, "quick", extra={"who": "edge03", "at": int(NOW), **over})
    meta = dict(memos.load_meta(mid), status=state)
    memos._write_meta(mid, meta)
    return mid


# ── 목록 ────────────────────────────────────────────────────────────────────


def test_list_mixes_done_and_pending_by_time():
    a, b, c = thought("셋째", "261226_143200"), pending("261226_160000"), thought("어제 것", "261225_221400", 72)
    d, e = pending("261226_150000", "receiving", n=1), pending("261224_084100", "text", n=2)
    html = draw()
    assert rows(html) == [b, d, a, c, e]
    assert re.findall(r"<h2>([^<]*)</h2>(?:<span>([^<]*)</span>)?", html) == [("오늘", "12월 26일 (토)"), ("어제", "12월 25일 (금)"), ("12월 24일 (목)", "")]
    assert "차례를 기다린다" in row(html, b) and re.search(r"받는 중 (49|50)%", row(html, d)) and "글로 옮기는 중" in row(html, e)
    assert "1분 12초" in row(html, c) and "22:14" in row(html, c)
    assert f'/thoughts/{b}/audio"' in row(html, b) and "<audio" not in row(html, d)      # 다 받기 전에는 들을 것이 없다
    # 글이 안 된 것도 지우려고 고른다(이슈 #20838). 받는 중인 것만 못 고른다
    assert 'data-pick="1"' in row(html, a) and 'data-pick="1"' in row(html, b) and "disabled" not in row(html, b)
    assert 'data-pick="0"' in row(html, d) and "disabled" in row(html, d)


def test_a_recording_in_both_places_is_listed_once():
    """폴더를 만들고 `done` 을 적기 전에 죽으면 둘 다에 있다 — 글이 된 쪽만 선다."""
    rid = thought("생각")
    assert apprec.load(rid)["state"] != "done"
    html = draw()
    assert rows(html) == [rid] and "생각" in row(html, rid)
    assert chips(html) == ["모두", "정리 안 한 것 1", "정리한 것 0", "이슈가 된 것 0"]


def test_views_count_everything_not_just_the_page():
    for n in range(120):
        thought(f"생각 {n}", time.strftime("%y%m%d_%H%M%S", time.localtime(NOW - 600 * n)))
    bad = pending("261220_090000", "failed", why="empty")
    html = draw()
    assert len(rows(html)) == 50 and chips(html)[:2] == ["모두", "정리 안 한 것 120"]
    assert "1–50" in html and re.search(r'전체 <span class="num">121<', html)
    assert len(rows(draw(page=3))) == 21 and rows(draw(view="fail")) == [bad]
    assert 'href="/thoughts?view=todo&amp;page=2"' in draw(view="todo")


def test_failed_view_falls_back_when_nothing_failed():
    rid = thought("생각")
    html = draw(view="fail")
    assert rows(html) == [rid] and 'data-view=""' in html


def test_failed_line_stands_above_the_list_only_when_something_failed():
    """못 옮긴 녹음은 보기 칸이 아니라 「모두」 위의 한 줄이다(이슈 #20856)."""
    thought("생각")
    assert "th-fl" not in draw().split("data-th-list")[0].rsplit("</style>", 1)[1]
    bad = pending("261220_090000", "failed", why="empty")
    html = draw()
    assert "글로 못 옮긴 녹음 1건" in html and '<a class="th-lk" href="/thoughts?view=fail">그것만 보기</a>' in html
    assert all("못 옮긴 것" not in c for c in chips(html)) and "글로 못 옮긴 녹음 1건" not in draw(view="todo")
    html = draw(view="fail", q="못")
    assert "글로 못 옮긴 녹음만 보인다" in html and 'href="/thoughts?q=%EB%AA%BB">모두 보기</a>' in html
    html = draw(view="fail")
    assert rows(html) == [bad] and re.search(r'<a class="chip on" href="/thoughts" data-keepq data-view=""', html)


def test_failed_rows_offer_again_but_not_without_the_tool(tool, monkeypatch):  # noqa: F811
    empty, many = pending("261226_094800", "failed", why="empty"), pending("261226_090000", "failed", n=1, why="repeat")
    wait = pending("261226_080000", n=2)
    html = draw()
    assert "글로 못 옮김 — 말소리가 없다" in row(html, empty) and "글로 못 옮김 — 5번 해도 안 됐다" in row(html, many)
    assert f'action="/thoughts/{empty}/again"' in row(html, empty) and "/again" not in row(html, wait)
    assert "spk-setup" not in html

    monkeypatch.setattr(recdoor, "_stopped", lambda: True)
    html = draw()
    assert "/again" not in html and "「녹음 받기」가 꺼져 있다" in html and 'href="/batch"' in html
    assert "글로 못 옮김 — 「녹음 받기」가 꺼져 있다" in row(html, wait)

    open(os.path.join(tool, ".installing"), "w").close()
    html = draw()
    assert "/again" not in html and html.count("data-copy=") == 1
    assert re.search(r'<code>[^<]*/plugins/meetings/bin/spk-setup</code>', html) and "글로 바꾸는 도구가 이 PC 에 없다" in row(html, wait)


def test_text_is_escaped():
    rid = thought('<script>alert(1)</script> & "따옴표"')
    r = row(draw(q="script"), rid)
    assert "<script" not in r and "&lt;<mark>script</mark>&gt;" in r and "&amp;" in r


def test_late_arrival_and_unknown_length():
    late, soon = thought("늦게 온 것", "261226_110500", 167), thought("곧 온 것", "261226_120000")
    patch(late, arrived=stamp("261226_140500"))
    patch(soon, arrived=stamp("261226_120100"), secs=None)
    html = draw()
    assert "14:05 도착" in row(html, late) and "2분 47초" in row(html, late)
    assert "도착" not in row(html, soon) and "초</span>" not in row(html, soon)
    assert html.count("마지막 도착 오늘 14:05") == 2         # 도구 줄과 폰의 첫 날짜 줄


# ── 「새로」 ────────────────────────────────────────────────────────────────


def test_get_does_not_mark_seen():
    rid = thought("생각")
    patch(rid, made=int(NOW) - 60)
    assert "새로" in row(draw(), rid) and "새로" in row(draw(), rid)
    code, body, ctype = tp.post_seen("/thoughts/seen", {"at": [str(int(NOW) - 61)]})
    assert (code, ctype) == (200, "application/json") and "새로" in row(draw(), rid)       # 화면을 그린 때까지만 본 것이다
    tp.post_seen("/thoughts/seen", {"at": [str(int(NOW) + 9999)]})
    assert thoughts.seen_at() == int(NOW) and "새로" not in row(draw(), rid)
    tp.post_seen("/thoughts/seen", {"at": ["5"]})
    assert thoughts.seen_at() == int(NOW)                                                 # 뒤로 가지 않는다
    assert "새로" in row(draw(seen=int(NOW) - 100), rid)                                   # 화면이 열 때의 기준을 되돌려 준다


# ── 정리한 메모 ─────────────────────────────────────────────────────────────


def test_memo_states_in_the_row(monkeypatch):
    rid, plain = thought("생각"), thought("둘째", "261226_120000")
    old, new = memo(title="앞 메모"), memo(title="뒤 메모")
    thoughts.add_memo(rid, old, "edge03"), thoughts.add_memo(rid, new, "edge03")
    html = draw()
    r = row(html, rid)
    assert "tidied" in r.split(">")[0] and r.index("뒤 메모") < r.index("외 1") < r.index("앞 메모") and f'href="/memos/{new}"' in r
    assert chips(html)[:2] == ["모두", "정리 안 한 것 1"] and rows(draw(view="todo")) == [plain]
    assert rows(draw(view="todo", stay=rid)) == [rid, plain]          # 방금 정리한 것은 그 보기에서 바로 사라지지 않는다

    run = memo("처리중", run={"label": "s", "at": stamp("261226_162200")})
    thoughts.add_memo(plain, run, "edge03")
    calls = []
    monkeypatch.setattr(tidy.meetings, "_live_run_labels", lambda: calls.append(1) or {"s"})
    html = draw()
    assert "정리 중 · edge03 계정 · 16:22 시작" in row(html, plain) and chips(html)[1] == "정리 안 한 것 1" and len(calls) == 1
    monkeypatch.setattr(tidy.meetings, "_live_run_labels", lambda: set())
    r = row(draw(), plain)
    assert "정리가 끝나지 못했다" in r and f'href="/memos/{run}"' in r and rows(draw(view="todo")) == [plain]


def test_deleted_memo_returns_the_row_to_todo():
    rid, mid = thought("생각"), memo()
    thoughts.add_memo(rid, mid, "edge03")
    assert chips(draw())[:2] == ["모두", "정리 안 한 것 0"]
    assert "쌓인 것을 모두 정리했다" in draw(view="todo")
    shutil.rmtree(os.path.join(memos.MEMOS_DIR, mid))
    html = draw(view="todo")
    assert rows(html) == [rid] and mid not in html


# ── 필터와 쪽 ───────────────────────────────────────────────────────────────


def test_search_finds_text_and_memo_title():
    a, b = thought("표의 열 정렬", "261226_143200"), thought("교육장 예약", "261225_091000")
    thoughts.add_memo(b, memo(title="신입 교육 첫 주"), "edge03")
    assert rows(draw(q="정렬")) == [a] and rows(draw(q="신입 첫")) == [b] and rows(draw(q="어제")) == [b]
    assert rows(draw(q="12/25")) == [b] and rows(draw(q="12월 26일")) == [a] and rows(draw(q="14:32")) == [a]
    html = draw(q="없는말", view="todo")
    assert rows(html) == [] and "「없는말」이 든 녹음을 못 찾았다" in html and chips(html)[1] == "정리 안 한 것 1"
    assert 'value="정렬"' in draw(q="정렬") and "view=todo&amp;q=%EC%A0%95%EB%A0%AC" in draw(q="정렬")


def test_form_filter_lands_on_the_script_address():
    code, body, _ctype, head = tp.page("/thoughts", {"find": ["정 렬"], "view": ["todo"]})
    assert (code, dict(head)["Location"]) == (302, "/thoughts?view=todo&q=%EC%A0%95%20%EB%A0%AC")


def test_at_opens_the_page_that_holds_the_row():
    ids = [thought(f"생각 {n}", time.strftime("%y%m%d_%H%M%S", time.localtime(NOW - 600 * n))) for n in range(60)]
    html = draw(at=ids[55])
    assert ids[55] in rows(html) and 'data-page="2"' in html and "<details class=\"th-op\" open" in row(html, ids[55])
    assert rows(draw(at="f" * 32)) == ids[:50]                       # 지운 것이면 조용히 목록


def test_day_header_lists_the_whole_day_across_pages():
    ids = [thought(f"생각 {n}", time.strftime("%y%m%d_%H%M%S", time.localtime(NOW - 600 * n))) for n in range(60)]
    raw = re.search(r"data-ids='([^']*)'", draw()).group(1)
    assert [i for i, *_ in json.loads(raw)] == ids and json.loads(raw)[0][1:] == ["16:22", int(NOW), 1]


def test_day_header_counts_what_can_be_deleted_too():
    """하루 모두는 지울 수 있는 것 전부다 — 끝의 수가 글이 된 것(「정리」가 읽는 것)을 가른다. 받는 중인 것은 뺀다."""
    a, b = thought("생각", "261226_143200"), pending("261226_120000", "failed", why="empty")
    pending("261226_150000", "receiving", n=1)
    got = json.loads(re.search(r"data-ids='([^']*)'", draw()).group(1))
    assert [(i[0], i[3]) for i in got] == [(a, 1), (b, 0)]


def test_only_shows_the_asked_recordings():
    """지우기를 청한 카드의 「볼 것」이 오는 보기 — 그 녹음만 서고, 이미 없는 것은 수로 말한다. 꼴이 아닌 값은 못 본 것으로 친다."""
    a, b, c = thought("하나", "261226_143200"), thought("둘", "261225_143200"), pending("261224_120000", "failed", why="empty")
    html = draw(only=f"{a[:12]},{c[:12]},{'0' * 12}", view="todo", q="없는 말")
    assert rows(html) == [a, c] and "고른 녹음 <b>2건</b>만 보인다 · 1건은 이미 없다" in html
    assert "wf-bar" not in html[html.index('id="th"'):html.index("data-th-list")] and f'data-only="{a[:12]},{c[:12]},{"0" * 12}"' in html
    assert 'data-fab-pact="pick"' in html and 'data-fab-pact="find"' not in html
    gone = draw(only="0" * 12)
    assert "이 녹음은 이미 지웠다" in gone and 'data-empty="1"' in gone         # 열어 둔 화면이 못 읽은 것으로 보지 않는다
    assert rows(draw(only="<b>,abc")) == [a, b, c]


def test_empty_and_unreadable(monkeypatch):
    html = draw()
    assert "폰에서 「음성메모」로 말하면 여기에 글로 쌓인다" in html and 'href="/settings#sec-app"' in html and 'class="chips wf-seg"' not in html

    def boom():
        raise PermissionError(13, "비밀 경로")
    monkeypatch.setattr(thoughts, "all_items", boom)
    html = draw()
    assert "쌓인 녹음을 못 읽었다" in html and "PermissionError" in html and "비밀 경로" not in html and "다시 읽기" in html


@pytest.mark.parametrize("why, say", [("tool", "글로 바꾸는 도구가 이 PC 에 없다"), ("stopped", "「녹음 받기」가 꺼져 있다")])
def test_empty_list_says_why_nothing_will_come(monkeypatch, why, say):
    """처음 여는 사람은 첫 녹음을 기다린다 — 와도 글이 안 되는 형편이면 빈 목록이 먼저 말한다."""
    monkeypatch.setattr(tp.recdoor, "can", lambda: {"why": why})
    html = draw()
    assert say in html and html.index(say) < html.index("폰에서 「음성메모」로 말하면")
    assert ("data-copy=" in html) == (why == "tool")


def test_stay_keeps_rows_pushed_to_the_next_page():
    ids = [thought(f"생각 {n}", time.strftime("%y%m%d_%H%M%S", time.localtime(NOW - 600 * n))) for n in range(60)]
    assert rows(draw(stay=",".join(ids[1:51]))) == ids[:51]                  # 새것 하나가 밀어낸 51번째
    assert rows(draw(stay=ids[55], q="16:12")) == [ids[1]]                   # 필터에 안 맞는 것은 남기지 않는다


def test_phone_acts_only_with_a_list():
    assert 'data-fab-pact="pick"' not in draw()
    thought("생각")
    html = draw()
    assert 'data-fab-pact="pick"' in html and 'data-pact="pick"' in html and 'data-pact="find"' in html and "정리 안 한 것" in html
    assert re.search(r'<a [^>]*href="/thoughts\?view=done"[^>]*>(?:<span[^>]*>)?stacks<', html)
    html = draw(view="issue")               # 이슈 행은 고를 수 없다
    assert 'data-fab-pact="pick"' not in html and "stacks" in html


def test_picking_views_mark_the_root():
    """폰에서도 체크 칸이 늘 서는 보기 둘 — 꼴은 `thoughts.css` 의 `.th-cb` 다(이슈 #20856)."""
    thought("생각")
    assert [f'class="th{c}" id="th"' in draw(view=v) for v, c in (("", ""), ("todo", " th-cb"), ("done", " th-cb"), ("issue", ""))] == [True] * 4


def test_fragment_is_the_same_body_without_the_shell():
    thought("생각")
    frag = draw(frag="1")
    assert frag.startswith('<div class="th"') and "<html" not in frag and frag in draw()


def test_buttons_follow_the_rules():
    """공용 단추 규칙 그물(`tests/test_button_rules.py`)은 이 화면을 빈 채로도 안 그린다 — 여기서 채워 재고 같은 판정을 쓴다."""
    import test_button_rules
    thoughts.add_memo(thought("생각"), memo(), "edge03")
    pending("261226_094800", "failed", why="empty"), pending("261226_150000", "receiving", n=1)
    html = draw(q="1")
    assert len(rows(html)) == 3 and test_button_rules.check(html) == []


# ── 고른 것 줄 ──────────────────────────────────────────────────────────────


def test_reader_line(monkeypatch):
    thought("생각")
    account("edge03", 73)
    html = draw()
    assert 'data-reader="acct:edge03"' in html and "<b>edge03</b> 계정이 글을 쓴다" in html and '<span class="th-wk">이번 주 </span>73% 씀' in html
    assert 'href="/infra/claude"' in html
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("model", "opus"))
    html = draw(frag="1")                                                    # 조각으로 잰다 — 문서에는 스크립트의 주석이 있다
    assert "<b>opus</b> 모델이 글을 쓴다" in html and "이번 주" not in html and "계정 바꾸기" not in html
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("acct", "edge03", 98, True))
    monkeypatch.setattr(tp.acctroom, "rows", lambda: {"rows": [{"name": "edge03", "resets_at": "2026-12-28T14:00:00"}]})
    assert "98% 씀 · 12/28 14:00에 채워진다" in draw()


# ── 라우트 ──────────────────────────────────────────────────────────────────


@pytest.fixture
def live(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    with LiveConsole() as c:
        yield c.base


class _Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def call(url, form=None, head=None):
    data = None if form is None else urllib.parse.urlencode({"token": "tok", **form}, doseq=True).encode()
    try:
        with urllib.request.build_opener(_Stay).open(urllib.request.Request(url, data, head or {}), timeout=10) as r:
            return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read()


def test_audio_answers_a_range(live):
    rid, wait = thought("생각"), pending("261226_100000")
    sound = bytes(range(200))
    with open(os.path.join(thoughts.QUICK_DIR, rid, "audio.ogg"), "wb") as f:
        f.write(sound)
    url = f"{live}/thoughts/{rid}/audio"
    code, head, body = call(url)
    assert (code, body, head["Content-Type"], head["Accept-Ranges"]) == (200, sound, "audio/ogg", "bytes")
    assert head["Cache-Control"] == "no-store" and head["X-Content-Type-Options"] == "nosniff"
    code, head, body = call(url, head={"Range": "bytes=10-19"})
    assert (code, body, head["Content-Range"]) == (206, sound[10:20], "bytes 10-19/200")
    assert call(url, head={"Range": "bytes=200-"})[0] == 416
    assert call(f"{live}/thoughts/{wait}/audio")[0] == 200            # 글이 되기 전에도 듣는다
    thoughts.delete(rid, recdoor.inbox_dir())
    assert call(url)[0] == 404
    for bad in ("nope", "../x", rid.upper()):
        assert call(f"{live}/thoughts/{bad}/audio")[0] == 404
    assert call(f"{live}/thoughts/{wait}")[0] == 404


def test_meeting_recording_has_no_sound_here(live):
    rid = apprec.new({"sha256": hashlib.sha256(OGG).hexdigest(), "size": len(OGG), "name": "회의.ogg", "title": "", "kind": "meeting",
                      "src": "voice", "at": "261226_101010"}, "폰 1")["id"]
    apprec.part(rid, 0, OGG)
    assert call(f"{live}/thoughts/{rid}/audio")[0] == 404 and rid not in draw()
    assert call(f"{live}/thoughts/{rid}/delete", {})[0] == 302 and apprec.load(rid) is not None


def test_tidy_refusal_is_json_409(live, ran):  # noqa: F811
    rid = thought("생각")
    account("a1", 10)
    code, head, body = call(f"{live}/thoughts/tidy", {"pick": [rid], "who": "acct:old", "once": "o1"})
    got = json.loads(body)
    assert (code, got["error"], got["reader"]["key"]) == (409, "who", "acct:a1") and "<b>a1</b>" in got["who_html"] and not ran
    assert head["Content-Type"] == "application/json" and got["message"]
    code, _h, body = call(f"{live}/thoughts/tidy", {"who": "acct:a1", "once": "o1"})
    assert (code, json.loads(body)["error"]) == (409, "none")
    code, _h, body = call(f"{live}/thoughts/tidy", {"pick": [rid], "who": "acct:a1", "once": "o1"})
    assert code == 200 and [json.loads(body)["mid"]] == ran
    assert "one" not in memos.load_meta(ran[0])                       # 정리는 이슈 글 하나를 쓰는 메모가 아니다
    assert call(f"{live}/thoughts/tidy", {"token": "bad"})[0] == 403


def test_delete_asks_and_removes(live):
    rid, other = thought("생각"), thought("둘째", "261226_120000")
    thoughts.add_memo(rid, memo(), "edge03")
    r = row(draw(view="todo", stay=rid, q="생각"), rid)
    assert "12월 26일 (토) 14:32 녹음을 지울까요?" in r and "되돌릴 수 없다" in r and "이미 정리한 메모는 남는다" in r and "return confirm(" in r
    assert "이미 정리한 메모" not in row(draw(), other)
    code, head, _b = call(f"{live}/thoughts/{rid}/delete", {"view": "todo", "q": "생각", "page": "2"})
    assert (code, head["Location"]) == (302, "/thoughts?view=todo&q=%EC%83%9D%EA%B0%81&page=2")
    assert thoughts.load_meta(rid) is None and rows(draw()) == [other]
    assert call(f"{live}/thoughts/{rid}/delete", {})[1]["Location"] == "/thoughts"        # 이미 없으면 목록일 뿐이다
    getting = pending("261226_160000", "receiving")
    assert "/delete" not in row(draw(), getting) and "다 받은 뒤에 지울 수 있다" in row(draw(), getting)


def test_open_row_has_a_visible_delete_that_shares_the_form():
    a, b, c = thought("생각"), pending("261226_120000", "failed", why="empty"), pending("261226_160000", "receiving", n=1)
    html = draw()
    for rid in (a, b):
        r = row(html, rid)
        assert re.search(rf'<div class="th-pl">.*<button type="submit" form="del-{rid}" class="th-lk th-rm"[^>]*>지우기</button></div>', r)
        assert r.count(f'id="del-{rid}"') == 1 and r.count("return confirm(") == 1
    assert "th-rm" not in row(html, c)


def test_many_are_deleted_at_once(live, monkeypatch):
    a, b, keep = thought("하나"), thought("둘", "261226_120000"), thought("셋", "261226_110000")
    bad, getting = pending("261226_100000", "failed", why="empty"), pending("261226_160000", "receiving", n=1)
    gone = "f" * 32
    code, _h, body = call(f"{live}/thoughts/delete", {"pick": [a, b, bad, getting, gone, a]})
    assert (code, json.loads(body)) == (200, {"done": [a, b, bad, gone], "left": [getting]})
    assert rows(draw()) == [getting, keep] and thoughts.audio_file(a) is None
    assert call(f"{live}/thoughts/delete", {})[0] == 409

    def boom(rid, inbox):
        raise PermissionError(13, "비밀 경로")
    monkeypatch.setattr(thoughts, "delete", boom)
    code, _h, body = call(f"{live}/thoughts/delete", {"pick": keep})
    assert json.loads(body) == {"done": [], "left": [keep]} and "비밀" not in body.decode()


def test_a_session_cannot_press_the_screen_delete(live):
    """`bin/console post` 로 치는 세션은 승인 카드를 건너뛰지 못한다(이슈 #20838)."""
    rid = thought("생각")
    me = {"X-Watchdog-Caller": "session"}
    code, _h, body = call(f"{live}/thoughts/delete", {"pick": rid}, me)
    assert code == 403 and "--approve thoughts" in json.loads(body)["message"]
    code, _h, body = call(f"{live}/thoughts/{rid}/delete", {}, me)
    assert code == 403 and "--approve thoughts" in body.decode() and thoughts.load_meta(rid)


def test_again_queues_and_stays_in_place(live):
    rid = pending("261226_094800", "failed", why="repeat", tries=5)
    code, head, _b = call(f"{live}/thoughts/{rid}/again", {"view": "fail"})
    assert (code, head["Location"]) == (302, f"/thoughts?view=fail&stay={rid}")
    assert (apprec.load(rid)["state"], apprec.load(rid)["tries"]) == ("queued", 0)
    assert call(f"{live}/thoughts/{'e' * 32}/again", {})[1]["Location"] == "/thoughts"


def test_seen_is_a_mark_not_a_press(live):
    assert call(f"{live}/thoughts/seen", {"at": str(int(NOW))})[0] == 200 and thoughts.seen_at() == int(NOW)
    assert console._human_press("/thoughts/seen", {}) is False and console._human_press("/thoughts/tidy", {}) is True


# ── 일 아님과 되돌리기(이슈 #20856) ─────────────────────────────────────────


def topic():
    """녹음 하나를 정리한 메모의 주제 하나. (mid, rid, uid)."""
    rid = thought("생각")
    mid = memo(thoughts=[rid])
    with open(os.path.join(memos.MEMOS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write("# 폰\n\n## 제목이 잘린다\n두 줄까지\n")
    return mid, rid, memounits.uid(mid, "제목이 잘린다")


def now_of(u):
    mid, _meta, unit = went.find(u)
    conn = tracker.connect()
    try:
        view = went.view(conn)
    finally:
        conn.close()
    return view.of(mid, unit), view


def press(base, what, ids):
    code, _h, body = call(f"{base}/thoughts/{what}", {"pick": ids} if ids else {})
    return code, json.loads(body)


def ledger():
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "rb") as f:
        return f.read()


def test_일_아님과_되돌리기(live):
    _mid, rid, u = topic()
    patch(rid, memos=[])                    # 정리한 녹음에는 「일 아님」이 없다
    gone = [f"u-{_mid}-0000000000", "e" * 32, "../x"]
    for _ in range(2):      # 다시 눌러도 같은 답이고 줄이 늘지 않는다
        assert press(live, "off", [u, rid, u, *gone]) == (200, {"done": [u, rid]})
        was, view = now_of(u)
        assert was["act"] == "off" and view.off(rid)
        assert len(json.loads(ledger())["rows"]) == 2
    for _ in range(2):
        assert press(live, "back", [u, rid, *gone]) == (200, {"done": [u, rid]})
        was, view = now_of(u)
        assert was is None and not view.off(rid)


def test_일_아님은_화면이_단추를_둔_녹음에만_적는다(live, monkeypatch):
    """여럿을 골라 보내도 행의 단추와 같은 잣대다 — 정리했거나 정리하는 중이거나 아직 글이 아닌 것은 건너뛴다."""
    monkeypatch.setattr(tp.meetings, "_live_run_labels", lambda: {"도는 것"})
    monkeypatch.setattr(tp.tidy, "memo_state", lambda mid, live_: {"mid": mid, "title": "t", "who": "", "kind": "acct", "at": 0,
                                                                  "state": {"완료": "done", "정리중": "run"}.get(memos.load_meta(mid)["status"], "fail"), "one": False,
                                                                  "each": False, "batch": ""})
    plain, done, run, broke = (thought(t, f"261230_09{n:02d}00") for n, t in enumerate(("가", "나", "다", "라")))
    for rid, state in ((done, "완료"), (run, "정리중"), (broke, "실패")):
        thoughts.add_memo(rid, memo(state), "edge03")
    failed, queued = pending("261226_094800", "failed", why="empty"), pending("261226_094900", n=1)
    every = [plain, done, run, broke, failed, queued]
    html = draw()
    assert [r for r in every if 'data-do="off"' in row(html, r)] == [plain, broke]
    assert press(live, "off", every) == (200, {"done": [plain, broke]})
    assert [r["rid"] for r in json.loads(ledger())["rows"]] == [plain, broke]
    assert press(live, "off", [done, failed]) == (200, {"done": []})


def test_묶어_정리함도_되돌린다(live):
    mid, _rid, u = topic()
    went.add([went.row(mid, memos.load_meta(mid), went.of_memo(mid)[0], "into", into="20260101-000000")])
    assert press(live, "back", [u]) == (200, {"done": [u]})
    assert now_of(u)[0] is None


def test_이슈가_된_것은_일_아님이_안_된다(live):
    mid, rid, u = topic()
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "제목이 잘린다", size="S")
    finally:
        conn.close()
    went.add([went.row(mid, memos.load_meta(mid), went.of_memo(mid)[0], "issue", issue=iid)])
    before = ledger()
    assert press(live, "off", [u, rid]) == (200, {"done": []})
    assert press(live, "back", [u]) == (200, {"done": []})
    assert now_of(u)[0]["act"] == "issue" and ledger() == before


@pytest.mark.parametrize("what", ["off", "back"])
def test_고른_것이_없거나_기록이_깨졌으면_바꾸지_않는다(live, what):
    _mid, rid, u = topic()
    assert press(live, what, [])[0] == 409
    assert press(live, what, ["e" * 32, "u-x"])[0] == 409
    path = os.path.join(thoughts.QUICK_DIR, "went.json")
    with open(path, "wb") as f:
        f.write(b"{not json")
    assert press(live, what, [u, rid]) == (409, {"message": "기록을 읽지 못해 바꾸지 않았다"})
    assert ledger() == b"{not json"


def test_묶어_정리함은_일_아님이_안_된다(live):
    """새 메모로 가는 이음이 지워지지 않는다."""
    mid, _rid, u = topic()
    os.makedirs(os.path.join(memos.MEMOS_DIR, "20260101-000000"))
    went.add([went.row(mid, memos.load_meta(mid), went.of_memo(mid)[0], "into", into="20260101-000000")])
    before = ledger()
    assert press(live, "off", [u]) == (200, {"done": []})
    assert now_of(u)[0]["into"] == "20260101-000000" and ledger() == before


@pytest.mark.parametrize("what", ["off", "back"])
def test_트래커를_못_읽으면_바꾸지_않는다(live, what, monkeypatch):
    _mid, _rid, u = topic()

    def boom(conn):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(went, "view", boom)
    assert press(live, what, [u]) == (409, {"message": "기록을 읽지 못해 바꾸지 않았다"})
    assert not os.path.exists(os.path.join(thoughts.QUICK_DIR, "went.json"))


# ── 녹음에서 바로 쓴 이슈 글(이슈 #20856) ──────────────────────────────────

ONE, ONE2 = "20261226-160000-aa", "20261226-161000-bb"


def sessions(monkeypatch, *labels):
    calls = []
    monkeypatch.setattr(tidy.meetings, "_live_run_labels", lambda: calls.append(1) or set(labels))
    return calls


def writing(rid, mid=ONE, *topics, state="처리중", one=True, **meta):
    """녹음에 달린 메모. `topics` 는 다 된 메모의 주제 제목이다."""
    notes = "# 이슈 글\n" + "".join(f"\n## {t}\n{t}의 글\n" for t in topics)
    _memo(mid, notes, status=state, thoughts=[rid], recs=[rid], units=[], who="edge03", at=stamp("261226_162200"),
          run={"label": mid, "at": stamp("261226_162200")}, **({"one": True} if one else {}), **meta)
    thoughts.add_memo(rid, mid, "edge03")
    return mid


def filed(mid):
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "담은 것", size="S")
    finally:
        conn.close()
    went.add([went.whole_row(mid, memos.load_meta(mid), iid)])
    return iid


def forget_issue(iid):
    conn = tracker.connect()
    try:
        tracker.delete(conn, iid)
    finally:
        conn.close()


def uids(mid):
    return [memounits.uid(mid, u.key) for u in went.of_memo(mid)]


def test_running_issue_text_row(monkeypatch):
    rid, other = thought("생각"), thought("다른 것", "261226_140000")
    writing(rid), writing(other, ONE2, one=False)
    calls = sessions(monkeypatch, ONE, ONE2)
    html = draw()
    r = row(html, rid)
    assert len(calls) == 1
    assert 'class="th-m run"' in r and "이슈 글 쓰는 중 · 이슈는 아직 없다 · edge03 계정 · 16:22 시작 · 보통 1~3분" in r
    assert f'<button type="button" class="th-lk" data-do="raw" data-mid="{ONE}">기다리지 않고 받아쓴 그대로 열기</button>' in r
    assert 'data-do="rerun"' not in r and 'data-do="make"' not in r and 'data-do="off"' not in r
    assert r.index("이슈 글 쓰는 중") < r.index('data-do="raw"')
    o = row(html, other)        # 정리하는 중에는 받아쓴 그대로 열 것이 없다
    assert "정리 중 · edge03 계정" in o and 'data-do="raw"' not in o and 'data-do="rerun"' not in o


def test_failed_issue_text_row_offers_both_ways(monkeypatch):
    rid, other = thought("생각"), thought("다른 것", "261226_140000")
    writing(rid), writing(other, ONE2, one=False)
    sessions(monkeypatch)
    html = draw()
    r = row(html, rid)
    assert 'class="th-m bad"' in r and "이슈 글을 못 썼다 · 이슈는 아직 없다" in r and "쓰는 중" not in r
    assert f'action="/memos/{ONE}/rerun" method="post"' in r and 'data-do="rerun">다시 하기</button>' in r
    assert f'data-do="raw" data-mid="{ONE}">받아쓴 그대로 열기</button>' in r and "기다리지 않고" not in r
    o = row(html, other)
    assert "정리가 끝나지 못했다" in o and f'action="/memos/{ONE2}/rerun"' in o and 'data-do="raw"' not in o
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w") as f:
        f.write("{깨짐")
    r = row(draw(), rid)        # 기록을 못 읽으면 고치는 단추가 없다
    assert "이슈 글을 못 썼다" in r and 'data-do="rerun"' not in r and 'data-do="raw"' not in r


def test_finished_issue_text_offers_what_is_left(monkeypatch):
    rid = thought("생각")
    writing(rid, ONE, "첫째", "둘째", state="완료")
    sessions(monkeypatch, ONE2)
    two = uids(ONE)
    button = f'<button type="button" class="th-lk" data-do="make" data-ids="{",".join(two)}">2건 살펴보고 만들기</button>'
    for html in (draw(), draw(view="todo", stay=rid)):
        r = row(html, rid)
        assert button in r and r.count('data-do="make"') == 1 and "이슈 글 다 씀 · 이슈는 아직 없다" in r
    assert rid in rows(draw(view="todo"))                     # 글만 있고 이슈가 없으니 남은 일이다
    conn = tracker.connect()
    try:
        went.add([went.row(*went.find(two[0]), "off")])
    finally:
        conn.close()
    assert f'data-ids="{two[1]}">살펴보고 만들기<' in row(draw(), rid)
    went.add([went.row(*went.find(two[1]), "off")])
    assert 'data-do="make"' not in row(draw(), rid) and rid not in rows(draw(view="todo"))


def test_only_the_latest_issue_text_gets_the_button(monkeypatch):
    rid, plain = thought("생각"), thought("다른 것", "261226_140000")
    writing(rid, ONE, "첫째", state="완료")
    writing(plain, ONE2, "둘째", state="완료", one=False)
    sessions(monkeypatch, "20261226-162000-cc")
    assert 'data-do="make"' in row(draw(), rid) and 'data-do="make"' not in row(draw(), plain)      # 정리한 것은 「정리한 것」에서 만든다
    writing(rid, "20261226-162000-cc")                        # 더 새것이 도는 중이다
    assert "이슈 글 쓰는 중" in row(draw(), rid)


def test_todo_row_offers_writing_in_menu_and_open_place(monkeypatch):
    rid = thought("생각")
    r = row(draw(), rid)
    assert r.count('data-do="make"') == 2 and "data-ids" not in r
    menu = r[r.index('class="rmenu"'):]
    assert re.search(r'^class="rmenu"><button type="button" class="mi" data-do="make">.*?add_task.*?이슈 글 쓰기</button>', menu)
    assert '<button type="button" class="th-lk" data-do="make">이슈 글 쓰기</button>' in r[:r.index('class="rmenu"')]
    sessions(monkeypatch, ONE)
    writing(rid)                                              # 쓰는 중에는 「일 아님」처럼 없다
    assert 'data-do="make"' not in row(draw(), rid)


def test_filed_while_running_leaves_todo_and_returns_when_issue_deleted(monkeypatch):
    rid = thought("생각")
    writing(rid)
    sessions(monkeypatch, ONE)
    iid = filed(ONE)
    assert rid not in rows(draw(view="todo")) and chips(draw())[1] == "정리 안 한 것 0"
    r = row(draw(), rid)
    assert "이슈 글 쓰는 중" in r and "이슈는 아직 없다" not in r and 'data-do="raw"' not in r and 'data-do="make"' not in r and f"#{iid}" in r
    sessions(monkeypatch)                                         # 진 것도 이슈가 됐으면 단추가 없다
    r = row(draw(), rid)
    assert "이슈 글을 못 썼다" in r and 'data-do="rerun"' not in r and 'data-do="raw"' not in r
    forget_issue(iid)
    assert rid in rows(draw(view="todo")) and 'data-do="raw"' in row(draw(), rid)


def test_raw_filed_recording_leaves_todo(monkeypatch):
    rid = thought("생각")
    new = tidy.raw_memo(tidy.material([rid], [])[0])
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "담은 것", size="S")
    finally:
        conn.close()
    went.add([went.row(new, memos.load_meta(new), went.of_memo(new)[0], "issue", issue=iid)])
    assert rid not in rows(draw(view="todo")) and 'data-do="make"' not in row(draw(), rid)
    forget_issue(iid)                                         # 글은 「정리한 것」에 남고 그 행에서 다시 만든다
    assert f'data-ids="{uids(new)[0]}"' in row(draw(), rid) and uids(new)[0] in draw(view="done")


def test_bar_has_five_buttons_with_one_filled():
    thought("생각")
    html = draw()
    bar = html[html.index("data-th-bar"):]
    got = re.findall(r'<button type="button" class="(btn[^"]*)" data-do="(\w+)"[^>]*>([^<]*)</button>', bar)
    assert got.pop(0)[1:] == ("redo", "") and 'data-do="redo" hidden>' in bar     # 폰에서 행 하나를 보내다 졌을 때만 스크립트가 말을 채워 세운다
    assert [(d, name) for _c, d, name in got] == [("stop", "그만"), ("wipe", "지우기"), ("offall", "일 아님"), ("go", "정리"), ("makeall", "이슈 글 쓰기")]
    assert [d for c, d, _n in got if "ghost" not in c and "danger" not in c] == ["makeall"]
    assert bar.index("data-th-who") < bar.index("<span data-th-if hidden></span>")       # 읽는 이 이름 바로 앞. 계정을 몰라도 있다
    account("edge03", 73)
    assert "<span data-th-if hidden></span><b>edge03</b> 계정이 글을 쓴다" in draw(frag="1")


def test_root_carries_settings():
    thought("생각")
    root = draw(frag="1").split(">")[0]
    assert 'data-text="write"' in root and 'data-open="window"' in root and "data-make" not in root
    setting("thoughts.issue_text", "raw"), setting("thoughts.issue_open", "row")
    root = draw(view="done", frag="1").split(">")[0]
    assert 'data-text="raw"' in root and 'data-open="row"' in root


def test_broken_ledger_keeps_recordings_tidyable():
    rid = thought("생각")
    os.makedirs(thoughts.QUICK_DIR, exist_ok=True)
    with open(os.path.join(thoughts.QUICK_DIR, "went.json"), "w") as f:
        f.write("{깨짐")
    html = draw()
    r = row(html, rid)
    assert 'data-pick="1"' in r and 'name="pick"' in r and 'data-do="go"' in html and "data-broken" in html
    assert 'data-do="make"' not in r and 'data-do="off"' not in r


def test_sets_reads_every_setting_over_one_connection(monkeypatch):
    setting("thoughts.issue_text", "raw"), setting("thoughts.issue_open", "row")
    calls, real = [], tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert tp._sets() == ' data-text="raw" data-open="row" data-many="each"' and len(calls) == 1
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: (_ for _ in ()).throw(sqlite3.OperationalError("잠김")))
    assert tp._sets() == ' data-text="write" data-open="window" data-many="each"'


def test_ready_is_measured_for_shown_rows_only(monkeypatch):
    old, new = thought("먼저", "261226_100000"), thought("나중", "261226_110000")
    seen, real = [], tp._ready
    monkeypatch.setattr(tp, "_ready", lambda item, *a: seen.append(item["id"]) or real(item, *a))
    monkeypatch.setattr(tp, "PAGE_SIZE", 1)
    assert rows(draw()) == [new] and seen == [new]
    seen.clear()
    assert rows(draw(page=2)) == [old] and seen == [old]
    seen.clear()
    assert rows(draw(stay=old)) == [new, old] and seen == [new, old]      # 화면에 남긴 행도 잰다
    seen.clear()
    draw(view="done"), draw(view="issue")
    assert seen == []


# ── 통화가 남긴 것(이슈 #20896) ─────────────────────────────────────────────


TALK = [("me", "어, 이어폰만 끼고 <b>관제소</b>를 부리면 어떨까."), ("call", "담는 것은 말로 하고, 되돌릴 수 없는 것은 화면으로요."), ("me", "운전 중에는 초안까지만 하자.")]


def called(key="c1", at="261226_180500", lines=TALK, **over):
    """끝난 통화 하나의 rid."""
    return ideacall.Door.keep({"key": key, "at": stamp(at) if isinstance(at, str) else at, "secs": 440, "device": "폰", "name": "아르고", "why": "user",
                               "lines": [{"who": w, "text": t} for w, t in lines], **over})


def test_a_call_is_a_row_like_a_recording():
    """시각 옆에 통화와 길이, 글은 내 첫 말이다. 소리 자리에는 아무것도 없고 오간 말로 가는 길과 복사가 선다."""
    rid = called(at="261226_140500")
    html = row(draw(), rid)
    assert "통화</span>" in html and "7분 20초" in html and 'data-kind="text"' in html and " data-call" in html
    assert "이어폰만 끼고 &lt;b&gt;관제소&lt;/b&gt;를" in html and "초안까지만" not in re.search(r'<p class="th-tx">.*?</p>', html).group(0)
    assert f'href="/thoughts/call/{rid}"' in html and "오간 말 보기" in html
    assert "<audio" not in html and "소리가 없다" not in html and "글 복사" not in html and " 통화\"></summary>" in html
    copied = re.search(r'data-copy="([^"]*)"', html).group(1)
    assert copied.splitlines()[0].startswith("나: 어,") and copied.splitlines()[1].startswith("아르고: 담는") and "상대" not in html
    for does in ("make", "off", "pick", "copy", "del", "drop"):
        assert f'data-do="{does}"' in html, does


def test_deleting_a_call_asks_about_the_talk_not_the_sound():
    rid = called(at="261226_140500")
    ask = re.search(r'data-ask="([^"]*)"', row(draw(), rid)).group(1)
    assert "통화를 지울까요?" in ask and "오간 말을 지운다" in ask and "소리" not in ask and "녹음" not in ask


def test_filter_finds_what_was_said_in_a_call():
    rid, other = called(at="261226_140500"), thought("회의를 줄인다.", "261226_130000")
    for q in ("초안까지만", "되돌릴", "통화", "통화 12/26"):
        assert rows(draw(q=q)) == [rid], q
    assert rows(draw(q="상대")) == [] and rows(draw(q="회의")) == [other]


def test_a_call_counts_as_ready_in_the_day_box():
    called(at="261226_140500")
    ids = json.loads(re.search(r"data-ids='([^']*)'", draw()).group(1))
    assert ids[0][3] == 3


def test_memo_of_one_call_opens_the_call_page():
    rid = called(at="261226_140500")
    mid = memo(recs=[rid], units=[], calls=["아르고"], thoughts=[rid])
    thoughts.add_memo(rid, mid, "edge03")
    html = row(draw(), rid)
    assert f'href="/thoughts/call/{rid}" data-memo="{mid}"' in html and "/memos/" not in html
    both = memo(recs=[rid, "a" * 32], units=[], calls=["아르고"], thoughts=[rid])
    thoughts.add_memo(rid, both, "edge03")
    assert f'/memos/{both}" data-memo="{both}"' in row(draw(), rid)


def test_the_dial_button_stands_only_where_an_idea_call_can_be_made(monkeypatch):
    """목록의 거는 단추(이슈 #20896, 시안 5.5절) — 툴팁이 글쇠와 끝나면 누가 정리하는지를 말한다."""
    thought("생각")
    monkeypatch.setattr(ui, "idea_on", lambda: False)
    assert "data-idea-call" not in draw()
    monkeypatch.setattr(ui, "idea_on", lambda: True)
    got = re.search(r'<button type="button" class="th-call" data-idea-call aria-label="아이디어 통화 걸기"([^>]*)>', draw())
    assert got and re.search(r'title="아이디어 통화 걸기 — Shift\+C · 끝나면 [^"]*정리한다|title="아이디어 통화 걸기 — Shift\+C · 끝나면 남기기만', got[1])


# ── 폰의 길게 누르기 ────────────────────────────────────────────────────────


def test_옛_시트의_일이_모두_펼친_행이나_메뉴에_있다(monkeypatch):
    """길게 누르기가 고르기가 되어 시트가 없다 — 시트에만 서는 일이 생기면 폰에서는 할 길이 없다."""
    sessions(monkeypatch)
    plain, both, lost, aside = (thought(t, f"261226_1{n}0000") for n, t in enumerate(("그냥", "메모와 이슈", "못 쓴 글", "일 아님")))
    writing(both, ONE, "첫째", "둘째", "셋째", state="완료", one=False)
    writing(lost, ONE2)
    broke, getting = pending("261226_094800", "failed", why="empty"), pending("261226_150000", "receiving", n=1)
    conn = tracker.connect()
    try:
        iid = tracker.create(conn, "담은 것", size="S")
    finally:
        conn.close()
    sent, off, left = uids(ONE)
    went.add([went.row(*went.find(sent), "issue", issue=iid), went.row(*went.find(off), "off"), {"rid": aside, "act": "off"}])
    html, done = draw(), draw(view="done")

    def lacks(r, *acts):
        return [a for a in acts if f'data-do="{a}"' not in r]

    def unit(u):
        return re.search(rf'<article class="[^"]*" id="{u}".*?</article>', done, re.S).group(0)

    assert lacks(row(html, plain), "make", "pick", "copy", "off", "del") == []
    r = row(html, both)
    assert lacks(r, "pick", "copy", "del") == [] and f'href="/memos/{ONE}"' in r and f'class="th-is" href="/issues/{iid}"' in r
    assert lacks(row(html, lost), "rerun", "raw", "pick", "copy", "del") == [] and f'href="/memos/{ONE2}"' in row(html, lost)
    assert lacks(row(html, aside), "on", "pick", "copy", "del") == []
    assert lacks(row(html, broke), "again", "pick", "del") == []
    assert "다 받은 뒤에 지울 수 있다" in row(html, getting) and lacks(row(html, getting), "pick", "del") == ["pick", "del"]
    assert lacks(unit(left), "make", "copy", "off") == [] and f'href="/memos/{ONE}">메모에서 보기</a>' in unit(left)
    assert lacks(unit(off), "on", "copy") == []
    assert lacks(unit(sent), "copy") == [] and f'class="th-is" href="/issues/{iid}"' in unit(sent)


def test_길게_누르기는_시트를_짓지_않는다():
    with open(os.path.join(os.path.dirname(tp.__file__), "web", "thoughts.js"), encoding="utf-8") as f:
        js = f.read()
    assert "lift:" in js and "sd-lines" not in js
