"""회의록 화면(이슈 #2310 판 3, 시안 판단 9·10·16~19) — 목록과 한 건.

지키는 것:
- 아직 사람이 볼 일이 남은 회의록(확인 필요·정리 중·정리 실패)이 먼저 선다. 「날짜순」은 새것부터다.
- 상태는 아이콘 + 색 + 낱말이고 알약이 없다. 행은 두 줄이고 행 전체가 그 회의록으로 가는 자리다.
- 목록에서 바로 확인하고 되돌린다. 돌아온 목록은 차례와 거르던 글을 지닌다.
- STT 업로드 폼은 찾아 들어온 사람(`upload=1`)과 회의록이 하나도 없을 때만 선다.
- 한 건은 요약부터 읽힌다. 화자·용어·메일·재정리·확인 해제·삭제는 「회의록 손질」 한 줄 안이고 삭제가 맨 끝이다.
- 손질 안에서 폼을 내면 그 줄이 펼쳐진 채 돌아온다. 접힌 것이 두 겹이어도 앵커가 다 펴고 착지한다.
"""
import html as _html
import json
import os
import re
import sqlite3
import sys
import urllib.parse

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CORE = os.path.dirname(os.path.dirname(_PLUGIN))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, _CORE)                           # 핵심 — 플러그인→핵심 import 는 허용
sys.path.insert(0, os.path.join(_CORE, "tests"))

import meetings  # noqa: E402
import share  # noqa: E402
import tracker  # noqa: E402
import ui  # noqa: E402
from test_sessionchat_js import _node  # noqa: E402

# 상태마다 한 건 — 날짜는 NEED 가 가장 옛것이고 DONE 이 가장 새것이다
NEED, RUN, FAIL, ISSUES, DONE = "20261201-100000", "20261202-100000", "20261203-100000", "20261204-100000", "20261205-100000"


def _put(mid, **kw):
    os.makedirs(os.path.join(meetings.MEETINGS_DIR, mid))
    meetings._write_meta(mid, {"title": f"파일_{mid}", "created": f"{mid[:4]}-{mid[4:6]}-{mid[6:8]} 10:00", "source": "audio",
                               "orig_name": "", "orig_encoding": "utf-8", "status": "완료", **kw})


@pytest.fixture
def box(monkeypatch, tmp_path):
    """빈 회의록 자리와 빈 트래커. 산 정리 세션은 `live` 하나다."""
    monkeypatch.setattr(meetings, "MEETINGS_DIR", str(tmp_path / "m"))
    monkeypatch.setattr(tracker, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: {"live"})
    os.makedirs(meetings.MEETINGS_DIR)


@pytest.fixture
def five(box, monkeypatch):
    _put(NEED, no=41, subject="가람은행 연동", orig_name="통화 261201.m4a")
    _put(RUN, no=42, status="처리중", run={"label": "live", "at": 1, "rc": 0})
    _put(FAIL, no=43, status="처리중", run={"label": "gone", "at": 1, "rc": 1})
    _put(ISSUES, no=44, subject="담은 회의")
    _put(DONE, no=45, subject="끝난 회의", reviewed={"at": "2026-12-05 12:00"})
    monkeypatch.setattr(meetings, "_extracted_mids", lambda: {ISSUES})


def _list(**kw):
    return meetings.render_list_page("TOK", **kw)


def _rows(page):
    """회의 id → 행 HTML(화면 차례 그대로)."""
    body = page[page.index("data-wd-meets>"):page.index("data-wd-fzero")]
    parts = body.split('<div class="rp-2 mt-row"')[1:]
    return {re.search(r'href="/meetings/([0-9-]+)"', p).group(1): p for p in parts}


def _text(html):
    return _html.unescape(re.sub(r"<[^>]+>", "", html)).strip()


def _tail(row):
    return _text(re.search(r'<div class="rp-tail">(.*?)</div>', row, re.S).group(1))


# ── 차례 ────────────────────────────────────────────────────────────────────

def test_unfinished_meetings_come_first_and_date_order_is_one_press_away(five):
    assert list(_rows(_list())) == [FAIL, RUN, NEED, DONE, ISSUES]              # 묶음 안은 새것 먼저
    assert list(_rows(_list(sort="date"))) == [DONE, ISSUES, FAIL, RUN, NEED]
    assert list(_rows(_list(sort="nope"))) == [FAIL, RUN, NEED, DONE, ISSUES]   # 모르는 값은 기본


def _segs(page):
    nav = re.search(r'<div class="chips wf-seg".*?</div>', page, re.S).group(0)
    return [(_html.unescape(re.search(r'href="([^"]*)"', a).group(1)), _text(re.sub(r'<span class="msr".*?</span>', "", a)),
             "aria-current" in a, "data-keepq" in a) for a in re.findall(r"<a .*?</a>", nav, re.S)]


def test_order_buttons_keep_the_filter_text(five):
    assert _segs(_list()) == [("/meetings", "확인 필요부터", True, True), ("/meetings?sort=date", "날짜순", False, True)]
    q = "a&b #1"
    got = _segs(_list(q=q, sort="date"))
    assert [(n, on, keep) for _h, n, on, keep in got] == [("확인 필요부터", False, True), ("날짜순", True, True)]
    assert [urllib.parse.parse_qs(urllib.parse.urlsplit(h).query) for h, *_ in got] == [{"q": [q]}, {"sort": ["date"], "q": [q]}]


# ── 상태 ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("status,how,failed,key,icon,cls,word", [
    ("처리중", None, True, "fail", "warning", "mt-fail", "정리 실패"),
    ("처리중", "manual", False, "run", "hourglass_top", "mt-run", "정리 중"),     # 재정리 중이면 옛 확인보다 먼저다
    ("완료", None, False, "need", "priority_high", "mt-need", "확인 필요"),
    ("완료", "issues", False, "issues", "check_circle", "mt-done", "이슈로 확인"),
    ("완료", "manual", False, "done", "check_circle", "mt-done", "확인함"),
])
def test_state_table(status, how, failed, key, icon, cls, word):
    assert meetings._state({"status": status}, how, failed) == {"key": key, "icon": ui.icon(icon), "cls": cls, "word": word}


def test_state_shows_as_icon_color_and_word_without_a_pill(five):
    page = _list()
    rows = _rows(page)
    for mid, icon, cls, word in ((FAIL, "warning", "mt-fail", "정리 실패"), (RUN, "hourglass_top", "mt-run", "정리 중"),
                                 (NEED, "priority_high", "mt-need", "확인 필요"), (ISSUES, "check_circle", "mt-done", "이슈로 확인"),
                                 (DONE, "check_circle", "mt-done", "확인함")):
        assert f'<span class="rp-ic {cls}" aria-hidden="true">{ui.icon(icon)}</span>' in rows[mid], mid
        assert re.search(rf'<div class="rp-tail"><span class="{cls}"[^>]*>{word}</span> · ', rows[mid]), mid
        assert "pill" not in rows[mid], mid
    for cls, token in (("need", "warn"), ("fail", "danger"), ("run", "muted"), ("done", "ok")):
        assert f".mt-row .mt-{cls}{{color:var(--{token})}}" in meetings.CSS, cls


# ── 행 ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("meta,kind", [
    ({"orig_name": "통화 녹음 박도윤.m4a", "title": "x"}, "통화"), ({"orig_name": "", "title": "통화 박도윤"}, "통화"),
    ({"orig_name": "음성 1.m4a", "title": "261208_100136_통화"}, "통화"),
    ({"orig_name": "음성 통화 품질.m4a", "title": "품질 통화 회의"}, "회의"), ({"title": None, "orig_name": None}, "회의"), ({}, "회의"),
])
def test_kind(meta, kind):
    assert meetings._kind(meta) == kind


@pytest.mark.parametrize("names,anon,who", [
    ([], 0, ""), ([], 2, "익명 2"), (["김하늘 팀장"], 0, "김하늘 팀장"), (["김하늘 팀장"], 2, "김하늘 팀장 외 2"),
    (["김하늘 팀장", "박도윤 프로", "이서연 프로"], 0, "김하늘 팀장 외 2"), (["김하늘 팀장", "박도윤 프로"], 1, "김하늘 팀장 외 2"),
])
def test_who(monkeypatch, names, anon, who):
    monkeypatch.setattr(meetings, "_attendee_names", lambda mid: (names, anon))
    assert meetings._who("m") == who


def test_row_is_two_lines_and_leads_to_the_meeting(five, monkeypatch):
    monkeypatch.setattr(meetings, "_attendee_names", lambda mid: (["김하늘 팀장", "박도윤 프로"], 1) if mid == NEED else ([], 0))
    monkeypatch.setattr(ui, "ts", lambda raw, **kw: f"<i>{raw}</i>")
    rows = _rows(_list())
    r = rows[NEED]
    assert r.count("data-nav-item") == 1 and f'<a class="rp-txt" data-nav-main href="/meetings/{NEED}">' in r
    assert '<div class="rp-t" data-wd-name>가람은행 연동</div>' in r
    assert _tail(r) == "확인 필요 · M41 · 2026-12-01 10:00 · 통화 · 김하늘 팀장 외 2"
    assert _tail(rows[DONE]) == "확인함 · M45 · 2026-12-05 10:00 · 회의"         # 사람을 모르면 꼬리가 거기서 끝난다
    for mid, row in rows.items():
        head, seen = row.split(">", 1)
        assert "박도윤" not in row, mid                                           # 참석자 전체는 행에 없다
        assert (f"파일_{mid}" in _text(seen)) == (mid in (RUN, FAIL)), mid        # 파일 이름은 주제가 없을 때 제목으로만
        assert f"파일_{mid}" in head, mid                                         # 거르는 글에는 늘 있다
        assert row.count('<span class="msr rp-cue" aria-hidden="true">chevron_right</span>') == 1


def test_review_form_stands_only_where_it_can_change_something(five):
    rows = _rows(_list(q="a&b", sort="date"))
    for mid, mode, word in ((NEED, "set", "확인함으로"), (DONE, "clear", "확인 해제")):
        r = rows[mid]
        assert f'data-swipe-l="{mode}"' in r[:r.index(">")], mid
        f = re.search(r'<form class="mt-ok".*?</form>', r, re.S).group(0)
        assert f'action="/meetings/{mid}/reviewed" method="post"' in f
        for name, v in (("token", "TOK"), ("next", "list"), ("mode", mode), ("sort", "date")):
            assert f'name="{name}" value="{v}"' in f, (mid, name)
        assert '<input type="hidden" name="q" value="a&amp;b" data-keepq>' in f
        assert f'<button type="submit" class="btn sm ghost">{word}</button>' in f
        assert r.index("</a>") < r.index("<form")                                 # 폼은 링크 밖이다
    for mid in (ISSUES, RUN, FAIL):
        assert "<form" not in rows[mid] and "data-swipe-l" not in rows[mid], mid
    assert "여기서 못 푼다" in rows[ISSUES]                                        # 왜 못 푸는지 말한다


def test_titles_people_and_filter_text_are_escaped(box, monkeypatch):
    _put(NEED, subject='<b>"주제"', title="<i>파일")
    monkeypatch.setattr(meetings, "_attendee_names", lambda mid: (["<u>김"], 0))
    page = _list(q='"><script>x')
    for raw in ('<b>"', "<i>파일", "<u>김", "<script>x"):
        assert raw not in page, raw
    assert "&lt;b&gt;&quot;주제&quot;" in page and "&lt;u&gt;김" in page


def test_list_stands_when_the_tracker_does_not_open(box, monkeypatch):
    _put(NEED)
    _put(DONE, reviewed={"at": "2026-12-05 12:00"})

    def boom():
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(tracker, "connect", boom)
    rows = _rows(_list())
    assert _tail(rows[NEED]).startswith("확인 필요 · ") and _tail(rows[DONE]).startswith("확인함 · ")


# ── 도구 줄·업로드 ──────────────────────────────────────────────────────────

def test_tool_bar_holds_order_filter_count_and_upload(five):
    page = _list(q="주간")
    bar = page[page.index('<div class="wf-bar mt-bar">'):page.index("data-wd-meets>")]
    at = [bar.index(s) for s in ('class="chips wf-seg"', "data-wd-fbox", '<span class="mt-n">회의록 5</span>',
                                 '<a class="mt-up" href="/meetings?upload=1" aria-label="STT 업로드"')]
    assert at == sorted(at)
    assert 'data-tip="STT 업로드"' in bar and "mt-up" in bar and "> STT 업로드</a>" not in bar      # 아이콘만 단추(규칙 1-3)
    assert 'value="주간"' in bar and 'data-wd-lst="[data-wd-meets]"' in bar
    assert f"<style>{meetings.CSS}</style>" in page and f"<script>{meetings.JS}</script>" in page


def test_meetings_upload_act_and_swipe_loaded(five):
    """폰은 머리 「더 보기」 대신 떠 있는 메뉴의 「이 화면」 칸 「STT 업로드」(이슈 #20111 판 3). 밀기 엔진은 화면이 직접 싣는다."""
    page = _list()
    here = page[page.index('<div class="fabsec fabhere"'):page.index('<label class="fabmain"')]
    assert f'<a class="fabact" href="/meetings?upload=1" data-fk="upload">{ui.icon("mic")}<span class="fabn">STT 업로드</span></a>' in here
    assert "data-more-src" not in page and "topmore" not in page
    swipe = f'<script src="{ui.SWIPE_JS_URL}"></script>'
    assert page.count(swipe) == 1 and page.index(f"<script>{meetings.JS}</script>") < page.index(swipe)
    asked = _list(upload=True)                                                    # 폼이 펴졌으면 칸도 엔진도 없다(`mt-press`)
    assert "fabhere" not in asked and swipe not in asked and "mt-press" in asked


def test_upload_form_stands_only_when_asked_or_when_empty(five, monkeypatch):
    plain, asked = _list(), _list(upload=True)
    assert 'action="/meetings/upload"' not in plain and meetings._UPLOAD_JS not in plain
    assert asked.index('action="/meetings/upload"') < asked.index('<div class="wf-bar mt-bar">')
    assert meetings._UPLOAD_JS in asked and "data-wd-fhide>" not in asked          # 칸 위에 선 카드가 접히면 칸이 튄다
    assert re.search(r'<a [^>]*href="/meetings">닫기</a>', asked)
    assert len(_rows(asked)) == 5                                                  # 목록은 그대로 선다
    assert "fabhere" not in asked and 'class="mt-up"' not in asked                # 편 화면으로 다시 가는 길은 두지 않는다
    monkeypatch.setattr(meetings, "list_meetings", lambda: [])
    empty = _list()
    assert 'action="/meetings/upload"' in empty and meetings._UPLOAD_JS in empty
    assert "닫기</a>" not in empty and 'class="wf-bar' not in empty and "fabhere" not in empty


# ── 돌아가는 주소 ───────────────────────────────────────────────────────────

def _back(**form):
    code, _body, loc = meetings.handle_reviewed(NEED, {k: [v] for k, v in form.items()})
    assert code == 302
    return loc


def test_review_returns_to_the_same_list(box):
    _put(NEED)
    assert _back(next="list") == "/meetings"
    assert _back(next="list", sort="date") == "/meetings?sort=date"
    assert _back(next="list", sort="//evil") == "/meetings"
    for q in ("주간 회의", "a&b=c", "#12", "줄\r\nSet-Cookie: x", "100%"):
        loc = _back(next="list", sort="date", q=q)
        assert loc.startswith("/meetings?sort=date&q=") and loc.isascii() and not re.search(r"[\s#]", loc), q
        assert urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query) == {"sort": ["date"], "q": [q]}


def test_list_address_is_spelled_like_the_filter_box_spells_it():
    """거르기 칸이 고친 주소와 폼을 낸 뒤의 주소가 글자까지 같아야 셸이 스크롤 자리를 되돌린다."""
    q = "4.0 (가)~!*'&#"
    got = _node("var window = {}, document = {addEventListener: function(){}};\n"
                f"new Function('window', 'document', {json.dumps(ui.FILTERBOX_JS)})(window, document);\n"
                f"console.log(JSON.stringify(window.wdFilter.withQ('/meetings?sort=date', {json.dumps(q)})));")
    assert meetings._list_path("date", q) == got


def test_next_takes_only_the_keyword(box):
    _put(NEED)
    for nxt in ("https://evil.example", "//evil.example", "/meetings", ""):
        assert _back(next=nxt, sort="date", q="글") == f"/meetings/{NEED}", nxt


# ── 폰 밀기 ─────────────────────────────────────────────────────────────────

_FAKE = r"""
var on = {}, won = {};
function keep(o){ return function(t, f){ var g = o[t]; o[t] = g ? function(e){ g(e); f(e); } : f; }; }
var window = {addEventListener: keep(won)};
var document = {addEventListener: keep(on), querySelector: function(){ return null; }, querySelectorAll: function(){ return []; }};
new Function('window', 'document', %s)(window, document);
"""


def _run(js):
    return _node(_FAKE % json.dumps(meetings.JS) + js)


def test_left_swipe_submits_the_row_form():
    """엔진은 쪽 끝에 실려 문서가 다 읽힌 뒤에야 있다 — 그때 물린다."""
    got = _run(r"""
      var bound = [], sent = [];
      window.esqSwipe = {bind: function(root, row, f){ bound.push([root, row]); window.f = f; }};
      on.DOMContentLoaded();
      function row(mode){
        var r = {style: 'transform', getAttribute: function(){ return mode; }, removeAttribute: function(k){ delete r[k]; },
                 querySelector: function(s){ return {requestSubmit: function(){ sent.push(mode + ' ' + s); }}; }};
        return r;
      }
      var set = row('set'), clear = row('clear'), a = window.f(set, 'l'), b = window.f(clear, 'l');
      a.run(set);
      won.pageshow({persisted: false});
      var kept = set.style;
      won.pageshow({persisted: true});
      b.run(clear);
      console.log(JSON.stringify({bound: bound, right: window.f(set, 'r'), a: [a.label, a.icon], b: [b.label, b.icon], sent: sent,
        kept: kept, back: set.style || ''}));
    """)
    assert got["bound"] == [["[data-wd-meets]", ".mt-row[data-swipe-l]"]]
    assert got["right"] is None and got["a"] == ["확인함으로", "check_circle"] and got["b"] == ["확인 해제", "visibility"]
    assert got["sent"] == ["set form.mt-ok", "clear form.mt-ok"]
    assert got["kept"] == "transform" and got["back"] == ""                        # 뒤로 가기로 되살아나면 밀린 행이 제자리다


def test_script_is_quiet_without_the_engine():
    assert _run("on.DOMContentLoaded(); console.log('true');") is True


# ── 한 건(판단 9·16·17·18·19) ───────────────────────────────────────────────

NOTES = """# 가람은행 연동

## 1. 결정

- 넥사브릿지(?) 연동은 확인한다. 다온(?)도 같다.

## 액션 아이템

- [ ] (담당) 첫째 <b>할 일</b> [⏱ 01:15]
- [x] (팀장) 둘째 할 일
- [ ] 셋째 할 일
- [ ] (담당) 넷째 할 일
- [ ] (담당) 다섯째 할 일
"""
RAW = "00:00\n첫 발화\n\n01:10\n둘째 발화\n"


def _file(mid, name, text):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, name), "w", encoding="utf-8") as f:
        f.write(text)


def _full(mid, notes=NOTES, named=1, anon=0, **kw):
    """정리본, 원문, 화자를 갖춘 한 건."""
    _put(mid, **{"no": 41, "subject": "가람은행 연동 협의", **kw})
    _file(mid, "raw.txt", RAW)
    if notes is not None:
        _file(mid, "notes.md", notes)
    cs = [{"cid": i, "name": f"사람{i}" if i < named else None, "minutes": 3, "score": 0.9, "turns": [[0, 60]], "emb": [1.0],
           "quotes": [], "clips": [] if i < named else [f"spkclip{i}_0.wav"]} for i in range(named + anon)]
    if cs:
        _file(mid, "speakers.json", json.dumps({"status": "ok", "clusters": cs}))


@pytest.fixture
def one(box, tmp_path, monkeypatch):
    monkeypatch.setattr(meetings, "GLOSSARY", str(tmp_path / "g.tsv"))
    monkeypatch.setattr(meetings, "SPEAKER_GALLERY", str(tmp_path / "gal.json"))
    monkeypatch.setattr(meetings, "ONCE_LOG_DIR", str(tmp_path))
    monkeypatch.setattr(share, "PEOPLE_PATH", str(tmp_path / "people.json"))


def _page(mid):
    code, page = meetings.render_detail_page(mid, "TOK")
    assert code == 200
    return page


def _head(page):
    return re.search(r'<header class="card mt-head">.*?</header>', page, re.S).group(0)


def _seen(html):
    """아이콘 이름(`aria-hidden`)을 뺀 보이는 글."""
    return re.sub(r"\s+", " ", _text(re.sub(r'<span class="msr[^"]*"[^>]*>.*?</span>', "", html)))


def test_one_meeting_reads_summary_first(one):
    _full(NEED, anon=1)
    page = _page(NEED)
    marks = ['<header class="card mt-head">', '<div class="mt-two">', '<div class="card mt-sum" data-mt-sum>', "넥사브릿지",
             f"<script>{meetings.JS}</script>", "액션 아이템 — 이슈로 담기", '<details class="card mt-tools" id="tools"', "원문 보기"]
    at = [page.index(m) for m in marks]
    assert at == sorted(at), at
    assert page.count(f"<style>{meetings.CSS}</style>") == 1 and page.count(f"<script>{meetings.JS}</script>") == 1
    assert page.count('<button type="button" class="mt-rest" hidden>요약 나머지 읽기</button>') == 1     # 스크립트가 없으면 접지도 않고 단추도 없다
    assert 'class="pill' not in page[page.index('<header class="card mt-head">'):page.index("원문 보기")]


def test_failed_meeting_says_so_before_the_old_summary(one):
    _full(NEED, status="처리중", run={"label": "gone", "at": 1, "rc": 1})
    page = _page(NEED)
    at = [page.index(m) for m in ('<header class="card mt-head">', "정리 세션이 완료 표시 없이 끝났다", '<div class="mt-two">', 'id="tools"')]
    assert at == sorted(at), at


@pytest.mark.parametrize("kw,issues,cls,icon,word,button", [
    ({}, False, "mt-need", "priority_high", "확인 필요", ("reviewed", "확인함으로")),
    ({"reviewed": {"at": "2026-12-05 12:00"}}, False, "mt-done", "check_circle", "확인함 2026-12-05 12:00", None),
    ({}, True, "mt-done", "check_circle", "이슈로 확인", None),
    ({"status": "처리중", "run": {"label": "live", "at": 1, "rc": 0}}, False, "mt-run", "hourglass_top", "정리 중", None),
    ({"status": "처리중", "run": {"label": "gone", "at": 1, "rc": 1}}, False, "mt-fail", "warning", "정리 실패", ("rerun", "재정리")),
])
def test_head_shows_state_and_only_the_next_action(one, monkeypatch, kw, issues, cls, icon, word, button):
    _full(NEED, orig_name="통화 1.m4a", **kw)
    monkeypatch.setattr(meetings, "_extracted_mids", lambda: {NEED} if issues else set())
    monkeypatch.setattr(ui, "ts", lambda raw, **k: f"<i>{raw}</i>")
    head = _head(_page(NEED))
    assert '<h2 class="mt-t">가람은행 연동 협의</h2>' in head
    assert f'<span class="{cls}">{ui.icon(icon)}' in head
    tail = re.search(r'<p class="mt-tail">(.*?)</p>', head, re.S).group(1)
    assert _seen(tail) == f"{word} · M41 · 2026-12-01 10:00 · 통화 · 파일_{NEED}"
    forms = re.findall(r'<form action="/meetings/[0-9-]+/(\w+)" method="post">.*?<button type="submit" class="btn sm">(.*?)</button></form>',
                       head, re.S)
    assert forms == ([button] if button else [])
    assert head.count("<button") == len(forms)                                   # 삭제는 머리에 없다


def test_state_colors_reach_the_detail_head():
    for cls, token in (("need", "warn"), ("fail", "danger"), ("run", "muted"), ("done", "ok")):
        assert re.search(rf"\.mt-head \.mt-{cls},[^{{}}]*\{{color:var\(--{token}\)\}}", meetings.CSS), cls


def test_head_links_to_speakers_only_when_someone_is_unnamed(one):
    _full(NEED, anon=2)
    _full(DONE)
    assert '<a href="#spk">익명 화자 2</a>' in _head(_page(NEED))
    assert "#spk" not in _head(_page(DONE))


def test_head_does_not_repeat_the_title_as_file_name(one):
    _full(NEED, notes=None, subject="")
    head = _head(_page(NEED))
    assert f'<h2 class="mt-t">파일_{NEED}</h2>' in head and head.count(f"파일_{NEED}") == 1


def test_one_meeting_escapes_what_people_and_files_wrote(one):
    _full(NEED, subject='<b>"주제"', title="<i>파일", orig_encoding="<u>x", source="<s>x")
    page = _page(NEED)
    for raw in ('<b>"', "<i>파일", "<u>x", "<s>x", "<b>할 일"):
        assert raw not in page, raw


# ── 손질 ──

def _tools(page):
    """손질 줄마다 (보이는 글, HTML) — 줄은 접이나 폼이나 글 줄이다."""
    body = page[page.index('<details class="card mt-tools"'):page.index('<details class="card mt-raw"')]
    out = []
    for m in re.split(r'(?=<(?:details|form|p) class="[^"]*\bmt-tool\b)', body)[1:]:
        label = re.search(r"<summary>(.*?)</summary>|<button[^>]*>(.*?)</button>|<p[^>]*>(.*?)</p>", m, re.S)
        out.append((_seen(next(g for g in label.groups() if g is not None)), m))
    return out


def test_tools_stand_in_one_folded_card_with_delete_last(one, monkeypatch):
    _full(NEED, named=2, anon=2, reviewed={"at": "2026-12-05 12:00"}, shared=[{"at": "2026-12-02 12:00", "to": ["a@b"]}])
    monkeypatch.setattr(meetings, "load_glossary", lambda: [("a", "b")] * 6)
    monkeypatch.setattr(ui, "ts", lambda raw, **k: f"<i>{raw}</i>")
    page = _page(NEED)
    assert '<details class="card mt-tools" id="tools" data-keep-tab="tools"><summary>회의록 손질</summary>' in page
    rows = _tools(page)
    assert [t for t, _ in rows] == ["화자 4(익명 2) — 이름 달기·조각 듣기", "용어 교정 6쌍 · 확인할 말 2", "메일 공유 — 최근 발송 2026-12-02 12:00",
                                    "재정리", "확인 해제", "회의록 삭제"]
    for (_t, html), icon in zip(rows, ("people", "spellcheck", "mail", "restart_alt", "visibility", "delete")):
        assert ui.icon(icon) in html.split("</summary>")[0], icon
    for (_t, html), key in zip(rows, ("spk", "terms", "share")):
        assert html.startswith(f'<details class="fold-inline mt-tool" id="{key}"><summary>'), key       # 줄을 누르면 그 자리에서 펴진다
    assert f'action="/meetings/{NEED}/reviewed"' in rows[4][1] and 'name="mode" value="clear"' in rows[4][1]
    assert "mt-del" in rows[5][1] and "confirm(" in rows[5][1] and f'action="/meetings/{NEED}/delete"' in rows[5][1]
    assert page.count("/delete\"") == 1 and page.count(f'action="/meetings/{NEED}/rerun"') == 1


def test_tools_leave_out_what_does_not_apply(one):
    _full(NEED, notes=None, named=0)
    assert [t for t, _ in _tools(_page(NEED))] == ["재정리", "회의록 삭제"]
    _full(DONE, notes="# 제목뿐\n\n- 내용\n", named=3)
    assert [t for t, _ in _tools(_page(DONE))] == ["화자 3 — 정정", "용어 교정 0쌍", "메일 공유", "재정리", "회의록 삭제"]


@pytest.mark.parametrize("status,word", [("no-audio", "화자 식별 생략 — 회의 음성 파일이 없다"), ("error", "화자 식별 실패 — spk-identify 로그 참조")])
def test_speaker_row_without_speakers_does_not_open(one, status, word):
    _full(NEED, named=0)
    _file(NEED, "speakers.json", json.dumps({"status": status, "clusters": []}))
    page = _page(NEED)
    text, html = _tools(page)[0]
    assert text == word and html.startswith('<p class="mt-tool') and 'id="spk"' not in page


def test_issue_derived_review_cannot_be_cleared_here(one, monkeypatch):
    _full(NEED)
    monkeypatch.setattr(meetings, "_extracted_mids", lambda: {NEED})
    assert "확인 해제" not in [t for t, _ in _tools(_page(NEED))]


def test_naming_and_terms_come_back_to_the_open_row(one):
    _full(NEED, anon=1)
    assert meetings.handle_name_speaker(NEED, {"cid": ["1"], "name": ["새 이름"]})[2] == f"/meetings/{NEED}#spk"
    assert meetings.handle_add_term(NEED, {"wrong": ["가"], "right": ["나"]})[2] == f"/meetings/{NEED}#terms"


def test_raw_says_where_it_came_from(one):
    _full(NEED)
    page = _page(NEED)
    raw = page[page.index('<details class="card mt-raw"'):]
    at = [raw.index(s) for s in ("원문 보기", '<p class="meta">출처 녹음 · 인코딩 utf-8</p>', '<div class="q">')]
    assert at == sorted(at)
    assert "audio" not in _head(page)


# ── 액션 아이템 ──

def _acts(page):
    f = page[page.index('<form class="mt-take"'):page.index('<details class="card mt-tools"')]
    body = f[f.index('<div class="card rows mt-acts">'):f.index("data-pickbar") if "data-pickbar" in f else len(f)]
    return f, re.split(r'(?=<(?:label|div) class="row mt-act">)', body)[1:]


def test_action_rows_are_read_before_they_are_picked(one):
    _full(NEED)
    f, rows = _acts(_page(NEED))
    assert _seen(re.search(r'<div class="mt-h">(.*?)</div>', f, re.S).group(1)) == "액션 아이템 — 이슈로 담기 5 · 미완 4"
    assert len(rows) == 5
    r = rows[0]
    assert r.startswith('<label class="row mt-act"><input type="checkbox" name="pick" value="0">')       # 체크 칸이 왼쪽
    full = "첫째 &lt;b&gt;할 일&lt;/b&gt;"
    assert f'<div class="row-name" title="{full}">{full}</div>' in r                                     # 두 줄에서 잘려도 전문이 남는다
    assert _seen(re.search(r'<div class="row-detail">(.*?)</div>', r, re.S).group(1)) == "담당 · 미완 · 01:15 원문"
    assert 'href="#t70"' in r                                                                            # 그 발화가 시작된 블록
    assert "회의록에 완료 표시" in rows[1]


def test_taken_rows_link_to_their_issue(one):
    _full(NEED)
    meetings.handle_to_issues(NEED, {"pick": ["0"]})
    f, rows = _acts(_page(NEED))
    assert "5 · 미완 4 · 담음 1" in _seen(f)
    assert rows[0].startswith(f'<div class="row mt-act"><span class="mt-done">{ui.icon("check_circle")}</span>')
    assert 'name="pick"' not in rows[0] and '<a href="/issues/1">담음 #1</a>' in rows[0]


@pytest.mark.parametrize("n,phone,wide", [(2, None, None), (3, "1개 더", None), (4, "2개 더", None), (5, "3개 더", "1개 더"), (13, "11개 더", "9개 더")])
def test_long_action_lists_fold_by_width(one, n, phone, wide):
    """폰은 둘, 그 밖은 넷을 보인다. 남는 것이 없는 폭에는 펴는 줄도 없다."""
    _full(NEED, notes="## 액션 아이템\n\n" + "".join(f"- [ ] 할 일 {i}\n" for i in range(n)))
    f, rows = _acts(_page(NEED))
    assert len(rows) == n                                                      # 접힌 것도 폼 안에 있다 — 고른 채 접어도 담긴다
    m = re.search(r'<details class="mt-more( mt-pmore)?" data-keep-tab="acts"><summary>(.*?)</summary></details></div>', f, re.S)
    if phone is None:
        assert m is None and "mt-more" not in f
        return
    assert bool(m.group(1)) == (wide is None)
    assert re.findall(r'<span class="mt-mp">(.*?)</span>', m.group(2)) == [phone]
    assert re.findall(r'<span class="mt-mw">(.*?)</span>', m.group(2)) == ([wide] if wide else [])
    assert '<span class="mt-mo">접기</span>' in m.group(2)


def test_action_fold_rules_hide_rows_only_while_closed():
    css = re.sub(r"/\*.*?\*/", "", meetings.CSS, flags=re.S)
    phone = "".join(re.findall(r"@media \(max-width:1179px\) and \(pointer:coarse\)\{\n(.*?)\n\}", css, re.S))
    rule = ".mt-acts:not(:has(>.mt-more[open]))>.mt-act:nth-child(n+%d){display:none}"
    assert rule % 5 in css and rule % 3 in phone and rule % 5 not in phone
    assert ".mt-take:has(input[name=pick]:checked) .mt-hint{display:none}" in css      # 고르면 안내 글이 사라진다


def test_take_buttons_say_how_many_and_why_they_are_locked(one):
    _full(NEED)
    f, _r = _acts(_page(NEED))
    assert re.findall(r'<button type="submit" name="mode" value="(\w+)" class="([^"]+)" data-pickmin="(\d)">', f) == [
        ("each", "btn sm", "1"), ("one", "btn sm ghost", "2")]
    assert "고른 아이템 담기 (0)" in _seen(f) and "한 건으로 묶어 담기" in f
    assert '<p class="mt-hint">고르면 단추가 켜진다</p>' in f and meetings._PICK_JS in f


def test_side_column_never_stretches_to_the_summary(one, monkeypatch):
    """액션이 없거나 트래커가 안 열려 카드·실패 상자가 대신 서도 요약 높이만큼 늘어나지 않는다. 요약은 그대로 읽힌다."""
    _full(NEED, notes="# 제목뿐\n\n- 내용\n")
    _full(DONE)

    def boom():
        raise sqlite3.OperationalError("database is locked")
    assert "액션 아이템 섹션이 없다" in _page(NEED)
    monkeypatch.setattr(tracker, "connect", boom)
    page = _page(DONE)
    assert page.index("넥사브릿지") < page.index("database is locked") < page.index('id="tools"')
    assert re.search(r"\.mt-sum~\*\{align-self:start;", meetings.CSS)


def test_meeting_without_notes_is_one_card(one):
    """정리 중이면 두 칸을 만들지 않는다 — 안내 하나와 자동 갱신이다."""
    _full(RUN, notes=None, status="처리중", run={"label": "live", "at": 1, "rc": 0})
    page = _page(RUN)
    assert "정리 중 — 완료되면 폰 알림이 온다" in page and "30초 갱신" in page
    assert '<div class="mt-two">' not in page and '<form class="mt-take"' not in page and "섹션이 없다" not in page
    assert page.count(f"<script>{meetings.JS}</script>") == 1                  # 앵커 착지는 여기서도 산다


# ── 한 건의 스크립트 ────────────────────────────────────────────────────────

_SUM = r"""
/* 요약 하나 — 덩이마다 [이름, 위, 아래, 글]. 요약의 위는 화면 100px 자리다 */
function sum(blocks, phone, kept){
  var q0 = '', md = {style: {}, focus: function(){}, setAttribute: function(){},
    getBoundingClientRect: function(){ return {top: 100, height: blocks[blocks.length - 1][2]}; },
    querySelectorAll: function(q){ var tags = q.split(',');
      return blocks.filter(function(b){ return tags.indexOf(b[0]) >= 0; }).map(function(b){
        return {textContent: b[3] || '', getBoundingClientRect: function(){ return {top: 100 + b[1], bottom: 100 + b[2]}; }}; }); }};
  var btn = {hidden: true, textContent: '요약 나머지 읽기', addEventListener: function(t, f){ btn[t] = f; }};
  var root = {querySelector: function(s){ return s === '.md' ? md : btn; }};
  var store = kept ? {'wd.mtsum': kept} : {};
  var window = {addEventListener: function(){}}, document = {addEventListener: function(){}, querySelector: function(s){ return s === '[data-mt-sum]' ? root : null; }};
  new Function('window', 'document', 'location', 'sessionStorage', 'matchMedia', JS)(window, document, {pathname: '/meetings/m1', hash: ''},
    {getItem: function(k){ return store[k] || null; }, setItem: function(k, v){ store[k] = v; }}, function(q){ q0 = q; return {matches: phone}; });
  var out = {h: md.style.maxHeight || '', hidden: btn.hidden, text: btn.textContent, q: q0};
  if (btn.click) { btn.click(); out.after = [md.style.maxHeight || '', btn.hidden, store['wd.mtsum']]; }
  return out;
}
"""


def test_phone_summary_folds_at_a_block_edge_and_names_what_follows():
    long = "[['h3',0,20,'제목'],['p',30,200],['li',210,440],['li',445,520],['h4',530,550,'2. 고객사 현황'],['p',560,900]]"
    calls = [f"sum({long},true)", "sum([['p',0,300],['h4',310,470,'다음 절'],['p',480,900]],true)", "sum([['p',0,900]],true)",
             "sum([['p',0,300],['p',310,640]],true)", f"sum({long},false)", f"sum({long},true,'/meetings/m1')", f"sum({long},true,'/meetings/m2')"]
    got = _node(f"var JS = {json.dumps(meetings.JS)};\n{_SUM}\nconsole.log(JSON.stringify([{', '.join(calls)}]));")
    assert got[0]["h"] == "440px" and got[0]["hidden"] is False                 # 480 안에 온전히 드는 마지막 덩이에서 자른다
    assert got[0]["text"] == "요약 나머지 읽기 — 2. 고객사 현황부터" and got[0]["after"] == ["", True, "/meetings/m1"]
    assert got[0]["q"] == "(max-width:1179px) and (pointer:coarse)"
    assert got[1]["h"] == "300px" and got[1]["text"].endswith("— 다음 절부터")     # 제목만 덩그러니 남기지 않는다
    assert got[2]["h"] == "480px" and got[2]["text"] == "요약 나머지 읽기"        # 덩이 하나가 길면 480, 뒤에 제목이 없으면 말하지 않는다
    for i in (3, 4, 5):                                                         # 640 까지, 마우스 창, 이 탭에서 편 회의록은 안 접는다
        assert got[i]["h"] == "" and got[i]["hidden"] is True, i
    assert got[6]["h"] == "440px"                                               # 다른 회의록을 편 기억은 쓰지 않는다


_JUMP = r"""
var on = {}, won = {}, log = [], loc = {hash: '', pathname: '/m'};
function El(id, parent, det){ this.id = id; this.parentElement = parent || null; this.tagName = det ? 'DETAILS' : 'P'; this.open = false; }
El.prototype.scrollIntoView = function(o){ log.push(this.id + ' ' + o.block); };
var tools = new El('tools', null, 1), spk = new El('spk', tools, 1), terms = new El('terms', tools, 1), raw = new El('raw', null, 1), t70 = new El('t70', raw);
var all = {tools: tools, spk: spk, terms: terms, t70: t70};
var window = {addEventListener: function(t, f){ won[t] = f; }};
var document = {addEventListener: function(t, f){ (on[t] = on[t] || []).push(f); }, querySelector: function(){ return null; },
  getElementById: function(id){ return all[id] || null; }};
function fire(t, e){ (on[t] || []).forEach(function(f){ f(e || {}); }); }
function shut(){ [tools, spk, terms, raw].forEach(function(d){ d.open = false; }); }
function state(){ return [tools, spk, terms, raw].map(function(d){ return d.open ? 1 : 0; }).join(''); }
function press(h, more){
  var e = {target: {closest: function(){ return {hash: h}; }}, button: 0, stopped: false, preventDefault: function(){ e.stopped = true; }};
  for (var k in more || {}) e[k] = more[k];
  fire('click', e); return e.stopped;
}
new Function('window', 'document', 'location', JS)(window, document, loc);
"""


def test_anchors_open_every_fold_and_land_again_on_the_same_link():
    got = _node(f"var JS = {json.dumps(meetings.JS)};\n{_JUMP}" + r"""
      var out = {};
      fire('DOMContentLoaded'); out.none = [state(), log.length];
      loc.hash = '#spk'; fire('DOMContentLoaded'); out.first = [state(), log.slice()]; log.length = 0;
      shut(); out.same = [press('#spk'), state(), log.slice()]; log.length = 0;           /* 같은 해시는 hashchange 가 안 온다 */
      shut(); out.other = [press('#t70'), state(), log.slice()];                           /* 다른 해시는 브라우저가 옮기고 hashchange 가 온다 */
      loc.hash = '#t70'; won.hashchange(); out.raw = [state(), log.slice()]; log.length = 0;
      shut(); loc.hash = '#terms'; won.hashchange(); out.terms = [state(), log.slice()]; log.length = 0;
      shut(); out.mod = [press('#terms', {ctrlKey: true}), press('#terms', {button: 1}), state()];
      loc.hash = '#nope'; won.hashchange(); loc.hash = '#%E0'; won.hashchange(); out.bad = [state(), log.length];
      console.log(JSON.stringify(out));""")
    assert got["none"] == ["0000", 0]
    assert got["first"] == ["1100", ["spk start"]]                              # 손질과 화자 자리, 두 겹을 다 연다
    assert got["same"] == [True, "1100", ["spk start"]]
    assert got["other"] == [False, "0000", []]
    assert got["raw"] == ["0001", ["t70 center"]]
    assert got["terms"] == ["1010", ["terms start"]]
    assert got["mod"] == [False, False, "0000"]                                 # 새 탭으로 여는 누름은 건드리지 않는다
    assert got["bad"] == ["0000", 0]


def test_picked_count_covers_every_box_and_is_retaken_on_return():
    """세는 것은 폼 안 체크 칸 전부다(보이는지 묻지 않는다). 뒤로 가기는 change 없이 체크를 되살린다."""
    js = meetings._PICK_JS.strip()[len("<script>"):-len("</script>")]
    got = _node(r"""
      var n = 0, ev = {}, wev = {}, num = {textContent: ''}, each = {dataset: {pickmin: '1'}}, one = {dataset: {pickmin: '2'}}, asked = [];
      var form = {querySelectorAll: function(s){ asked.push(s); return {length: n}; }, addEventListener: function(t, f){ ev[t] = f; }};
      var bar = {closest: function(){ return form; }, querySelectorAll: function(s){ return s === '[data-pickn]' ? [num] : [each, one]; }};
      var window = {addEventListener: function(t, f){ wev[t] = f; }}, document = {currentScript: {previousElementSibling: bar}};
      new Function('window', 'document', %s)(window, document);
      function st(){ return [num.textContent, each.disabled, one.disabled]; }
      var out = [st()]; n = 1; ev.change(); out.push(st()); n = 3; wev.pageshow(); out.push(st());
      console.log(JSON.stringify({out: out, asked: asked[0]}));""" % json.dumps(js))
    assert got == {"out": [[0, True, True], [1, False, True], [3, False, False]], "asked": "input[name=pick]:checked"}


def test_open_tool_row_holds_the_auto_refresh():
    """정리 중 화면은 30초마다 다시 받는다 — 손질의 줄(화자 이름 폼)을 편 동안은 쉬어야 쓰던 글과 펼친 줄이 남는다(web/fresh.js·slot.js 가 표지를 본다)."""
    got = _node(f"var JS = {json.dumps(meetings.JS)};" + r"""
      var on = null, no = function(){}, document = {querySelector: no, addEventListener: function(t, f, cap){ if (t === 'toggle' && cap === true) on = f; }};
      new Function('window', 'document', 'location', JS)({addEventListener: no}, document, {hash: ''});
      function row(cls, open){
        var e = {open: open, held: false, matches: function(s){ return s === 'details.' + cls; },
                 toggleAttribute: function(n, v){ if (n === 'data-fresh-hold') this.held = v; }};
        on({target: e}); return e;
      }
      var r = row('mt-tool', true), out = [r.held]; r.open = false; on({target: r}); out.push(r.held);
      out.push(row('fold-inline', true).held); on({target: document});
      console.log(JSON.stringify(out));""")
    assert got == [True, False, False]


def test_upload_page_keeps_the_row_buttons_on_the_phone(five):
    """업로드 폼을 편 목록에는 「더 보기」가 없어 밀기 엔진도 안 실린다 — 폰에서도 행 안 단추가 서야 확인할 길이 남는다."""
    assert '<div class="card mt-list mt-press">' in _list(upload=True) and '<div class="card mt-list">' in _list()
    assert "body:not(.nochrome) .mt-list:not(.mt-press) .mt-ok{display:none}" in meetings.CSS


def test_page_script_leaks_no_global_names():
    """두 화면이 함께 쓰는 파일이다 — 전역에 이름을 흘리면 셸 스크립트와 부딪힌다(이슈 #735 발견 9)."""
    got = _node("var vm = require('vm'), no = function(){}, c = {document: {addEventListener: no, querySelector: no}, location: {hash: ''}};\n"
                "c.window = {addEventListener: no}; var had = Object.keys(c);\n"
                f"vm.runInNewContext({json.dumps(meetings.JS)}, c);\n"
                "console.log(JSON.stringify(Object.keys(c).filter(function(k){ return had.indexOf(k) < 0; })));")
    assert got == []
