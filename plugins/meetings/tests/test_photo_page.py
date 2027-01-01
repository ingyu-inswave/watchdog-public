"""사진의 화면(`photo_page.py`, 이슈 #20792 판단표 3절) — 상태마다 글과 단추, 회의록과 목록과 알림에 끼는 말, 라우트의 답. 묶음과 회의록을
실제로 세워 잰다. 세션은 늘 대역이고 회의는 지어낸 것이며 시각은 어제에서 센다."""
import builtins
import html as htmllib
import importlib.util
import json
import os
import re
import time

import pytest

import apprec
import ideaseed
import meetings
import memos
import notify
import photo_page
import photofit
import photoread
import photos
import pickroute
import recdoor
import tracker
import ui
import went

from test_photodoor import jpeg, launched, stamp  # noqa: F401 — 세션 대역은 픽스처다
from test_photofit import record, seed, text as doc_text

_spec = importlib.util.spec_from_file_location("meetings_plugin_t", os.path.join(os.path.dirname(photo_page.__file__), "plugin.py"))     # `plugin` 은 이름이 겹친다
plugin = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plugin)
# 첫 녹음을 켠 때 — 어제 오전 10시. 지금 시각에서 세면 밤 11시대에 회의가 자정을 넘고, 화면은 찍은 날과 다른 날의 회의에 날짜를 붙인다.
T = int(time.mktime((*time.localtime(time.time() - 86400)[:3], 10, 0, 0, 0, 0, -1)))
P, P2, P3 = "a" * 32, "b" * 32, "c" * 32
KEY = "tok"


def shoot(at, pid=P, count=2, want="meeting", to="", words=("입고 화면 개편\n1. 조회 속도 먼저",)):
    """다 받은 묶음. `words` 는 앞에서부터의 글이고 모자란 사진은 아직 안 옮긴 채다."""
    for n in range(1, count + 1):
        photos.put(pid, n, jpeg(), stamp(at))
    photos.commit(pid, want=want, to=to, src="file")
    photofit.settle(pid)
    for n, text in enumerate(words, 1):
        read(pid, n, text)
    return pid


def read(pid, n, text=None, state="done"):
    if text is not None:
        photos.save_text(pid, n, text)
    photos.update(pid, lambda r: photos._find(r, n).update(read=state, edited=""))


def meet(at=T, name="입고 화면 개편 범위", minutes=60, notes=True):
    mid = seed(at, minutes, name)
    if notes:
        with open(f"{meetings.MEETINGS_DIR}/{mid}/notes.md", "w", encoding="utf-8") as f:
            f.write("# 요약\n\n- 조회 속도를 먼저 고친다\n")
        meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "완료", "subject": name})
    return mid


def page(mid):
    code, html = meetings.render_detail_page(mid, KEY)
    assert code == 200
    return html


def memo(pid=P):
    code, html, loc = photo_page.memo_page(pid, KEY)
    assert (code, loc) == (200, None)
    return html


def said(html):
    """본문에 보이는 글 — 스타일과 스크립트, 감춘 원문은 뺀다."""
    body = re.sub(r"<(style|script)\b.*?</\1>|<div data-raw hidden>.*?</div>|<span class=\"msr[^>]*>.*?</span>", "", html, flags=re.S)
    return " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def buttons(html):
    """`{(data-act, 글)}`"""
    out = set()
    for attrs, body in re.findall(r"<button\b([^>]*data-act=[^>]*)>(.*?)</button>", html, flags=re.S):
        label = re.sub(r'<span class="msr[^>]*>.*?</span>', "", body)
        out.add((re.search(r'data-act="(\w+)"', attrs).group(1), " ".join(htmllib.unescape(re.sub(r"<[^>]+>", " ", label)).split())))
    return out


def clock(at):
    return time.strftime("%H:%M", time.localtime(at))


def get(path, **q):
    return photo_page.get(path, {k: [v] for k, v in q.items()}, KEY)


def post(verb, pid=P, **form):
    code, body, ctype = plugin._photo_post(f"/photos/{pid}/{verb}", {k: [str(v)] for k, v in form.items()}, KEY)
    return (code, json.loads(body)) if ctype == "application/json" else (code, body, ctype)


def test_notice_tail_only_on_the_first_tidy(pushed):
    mid = meet()
    shoot(T + 1800)
    for label in ("run-1", "run-2"):                # 정리와 재정리
        meetings._write_meta(mid, {**meetings.load_meta(mid), "run": {"label": label}})
        assert pickroute.tidied(mid, {})[1]["told"] is True
    first, again = (c["title"] + c.get("body", "") for c in pushed)
    assert "사진 2장이 붙었다" in first and "사진" not in again


@pytest.fixture
def pushed(monkeypatch):
    calls = []

    def emit(kind, title, **kw):
        assert not photos._held and not photofit.join._depth
        calls.append({"kind": kind, "title": title, **kw})
        return True, ""
    monkeypatch.setattr(notify, "emit_detail", emit)
    return calls


# ── 사진 메모의 사정 ────────────────────────────────────────────────────────

def test_waiting_for_an_unknown_recording():
    shoot(T)
    html, until = memo(), photos.load(P)["until"]
    when = time.localtime(until)
    assert "회의록이 되면 저절로 붙는다" in html
    assert f"{clock(T)} 무렵의 녹음을 찾는다. {photo_page._long(stamp(until))} 까지 안 오면 메모로 남는다." in said(html)
    assert f"{when.tm_mon}월 {when.tm_mday}일 {clock(until)}" in said(html)
    assert {("move", "회의록 고르기"), ("stay", "기다리지 않기")} <= buttons(html)


def test_waiting_for_a_known_recording():
    record(T)
    shoot(T + 1800)
    assert f"회의록이 되면 저절로 붙는다 {clock(T)} 녹음을 글로 옮기는 중이다." in said(memo())


def test_waiting_for_a_recording_that_failed():
    import apprec
    apprec.update(record(T), state="failed", why="")
    shoot(T + 1800)
    assert f"{clock(T)} 녹음을 글로 못 옮겼다. 회의록 화면에서 다시 옮기면 붙는다." in said(memo())


def test_two_meetings_fit():
    a, b = meet(T, "입고 화면 개편 범위"), meet(T + 3600 + 120, "물류 점검 차례", 40)
    shoot(T + 3600 + 240)
    html = memo()
    no = [meetings.load_meta(m)["no"] for m in (a, b)]
    assert "맞는 회의록이 둘이다 누르면 그 회의록에 붙는다." in said(html)
    assert buttons(html) >= {
        ("yes", f"입고 화면 개편 범위 M{no[0]} · {clock(T)} ~ {clock(T + 3600)} · 찍기 4분 전에 끝났다"),
        ("yes", f"물류 점검 차례 M{no[1]} · {clock(T + 3720)} ~ {clock(T + 3720 + 2400)} · 찍을 때 녹음 중이었다"),
        ("stay", "둘 다 아니다. 메모로 둔다")}
    assert html.index("입고 화면 개편 범위") < html.index("물류 점검 차례")


@pytest.mark.parametrize("gap, why", [(120, "녹음을 켠 지 2분 만에 찍었다. 앞 회의의 것일 수 있다."), (-180, "녹음을 켜기 3분 전에 찍었다.")])
def test_one_meeting_just_started(gap, why):
    mid = meet()
    shoot(T + gap)
    html = memo()
    assert f"이 회의의 사진인가 {why}" in said(html)
    assert {("yes", "붙이기"), ("stay", "아니다. 메모로 둔다")} <= buttons(html)
    assert f'href="/meetings/{mid}"' in html           # 어느 회의인지 보고 누른다
    assert f"{clock(T + gap)} 에 찍은 사진 2장이 이 회의의 것인가 {why}" in said(page(mid))


def test_the_meeting_asks_at_its_head():
    a, b = meet(T), meet(T + 3600 + 120, "물류 점검 차례", 40)
    shoot(T + 3600 + 240)
    html = page(a)
    assert (f"{clock(T + 3840)} 에 찍은 사진 2장이 이 회의의 것인가 이 녹음이 끝나고 4분 뒤에 찍었다. 맞는 회의록이 하나 더 있다."
            in said(html))
    assert {("yes", "붙이기"), ("no", "아니다")} <= buttons(html)
    assert html.count(f"/photos/{P}/1s.jpg") == html.count(f"/photos/{P}/2s.jpg") == 1
    assert "앞 회의의 것" not in said(page(b)) and "맞는 회의록이 하나 더 있다." in said(page(b))
    assert 'id="photos"' not in html
    post("no", mid=a)
    assert "이 회의의 것인가" not in page(a)
    post("move", to=b)
    assert "이 회의의 것인가" not in page(b) and 'id="photos"' in page(b)


@pytest.mark.parametrize("wait, word", [("6h", "6시간 동안"), ("1d", "하루 동안"), ("2d", "이틀 동안")])
def test_waited_long_enough(wait, word):
    conn = tracker.connect()
    photofit.defaults.put(conn, photofit.WAIT.key, wait)
    conn.close()
    shoot(T)
    photofit.settle(P, now=time.time() + 3 * 86400)
    html = memo()
    assert f"{word} 맞는 회의록이 없어 메모로 뒀다 뒤늦게 회의록이 되면 여기서 직접 붙인다." in said(html)
    assert ("move", "회의록에 붙이기") in buttons(html)


def test_taken_off_a_meeting():
    mid = meet()
    shoot(T + 1800)
    assert post("move", to="") == (200, {"ok": True, "go": f"/photos/{P}", "back": mid, "line": "붙어 있던 회의록에서 떼었다"})
    html = memo()
    assert "붙어 있던 회의록에서 떼었다 입고 화면 개편 범위에서 왔다." in said(html)
    assert ("move", "회의록에 붙이기") in buttons(html)
    assert post("move", to=mid)[1]["line"] == "「입고 화면 개편 범위」로 옮겼다"


def test_a_chosen_memo_says_nothing_but_can_still_be_attached():
    shoot(T, want="memo")
    html = memo()
    assert 'class="jn"' not in html and "저절로 붙는다" not in said(html)
    assert ("move", "회의록에 붙이기") in buttons(html)
    assert f"사진 메모 · {photo_page._long(stamp(T))}" in said(html)
    assert ("issue", "이슈로") in buttons(html)


# ── 사진 하나의 상태 ─────────────────────────────────────────────────────────

def test_being_read():
    shoot(T, words=())
    read(P, 1, state="run")
    read(P, 2, state="run")
    html = memo()
    assert "사진 2장 글로 옮기는 데 1~2분 걸린다. 닫아도 된다" in said(html) and said(html).count("글로 옮기는 중") == 2
    assert not {b for b in buttons(html) if b[0] in ("edit", "again", "copy", "issue")}


@pytest.mark.parametrize("words, state", [
    ("글자", "글로 옮겼다"), ("[[못 읽음]]대 [[?문태오]]", "못 읽은 곳 1 · 헷갈린 곳 1"), ("[[못 읽음]]", "못 읽은 곳 1"), ("[[?가]]", "헷갈린 곳 1")])
def test_done(words, state):
    shoot(T, count=1, words=(words,))
    html = memo()
    assert f"사진 1 {clock(T)} · 누르면 크게 {state} " in said(html)
    assert {("edit", "글 고치기"), ("copy", "글 복사")} <= buttons(html)
    assert f"<div data-raw hidden>{words}</div>" in html


def test_done_by_hand():
    shoot(T, count=1, words=("[[못 읽음]]대",))
    assert post("text", n=1, words="8대\r\n[[못 읽음]]") == (200, {"ok": True, "go": f"/photos/{P}", "sum": photos.sum_of("8대\n[[못 읽음]]")})
    assert photos.text(P, 1) == "8대\n[[못 읽음]]"
    assert "사람이 고쳤다" in said(memo()) and "못 읽은 곳" not in said(memo())


def test_empty_words_are_saved_only_when_said_so():
    shoot(T, count=1, words=("8대",))
    for form in ({"n": 1}, {"n": 1, "words": ""}):
        code, got = post("text", **form)
        assert code == 400 and got["why"] and photos.text(P, 1) == "8대"
    assert post("text", n=1, empty="1")[0] == 200 and photos.text(P, 1) == ""


def test_failed_and_nothing_written():
    shoot(T, words=())
    read(P, 1, state="fail")
    read(P, 2, state="none")
    html = memo()
    assert "글로 못 옮겼다 사진을 읽던 세션이 끝까지 못 갔다. 사진은 그대로 있다." in said(html)
    assert "글자가 없다 그림만 있다고 봤다. 글이 있으면 직접 적는다." in said(html)
    assert {("again", "다시 옮기기"), ("edit", "직접 적기")} <= buttons(html)


def test_failed_says_why_it_did_not_start():
    shoot(T, count=1, words=())
    read(P, 1, state="fail")
    photos.update(P, lambda r: r.update(run={"why": "한도가 찼다", "ended": 1}))
    assert "한도가 찼다. 사진은 그대로 있다." in said(memo())


def test_not_read_yet_always_offers_to_read(monkeypatch):      # 「누를 때만」이거나, 받은 직후 콘솔이 멈췄다
    shoot(T, count=1, words=())
    assert {("again", "글로 옮기기"), ("edit", "직접 적기")} <= buttons(memo())
    monkeypatch.setattr(photoread, "can", lambda: False)
    read(P, 1, state="fail")
    assert {b for b in buttons(memo()) if b[0] in ("again", "edit")} == {("edit", "직접 적기")}


# ── 글 ──────────────────────────────────────────────────────────────────────

def test_words_are_escaped_before_marks():
    got = photo_page.words_html('<script>x</script> [[?<b>]] 한도윤(?) [못 읽음] [[못 읽음]] [[못 읽음]]', P, 3)
    assert "<script" not in got and "<b>" not in got and "&lt;script&gt;" in got
    assert '<span class="ph-q">&lt;b&gt;(?)</span> 한도윤(?) [못 읽음] <button' in got
    assert re.findall(r'data-n="(\d)" data-i="(\d)"', got) == [("3", "0"), ("3", "1")]
    shoot(T, count=1, words=("<img src=x onerror=y>",))
    assert "<img src=x" not in memo()


# ── 회의록 ──────────────────────────────────────────────────────────────────

def test_no_photos_no_card(monkeypatch):
    mid = meet()
    shoot(T - 86400, P2)                # 다른 날의 사진은 이 회의록을 안 바꾼다
    html = page(mid)
    body = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)      # 「사진 붙이기」의 손맛은 늘 실린다
    assert not re.search(r'/photos/|id="photos"|class="ph-|사진 \d', body) and body.count("사진 붙이기") == 1
    for name in ("card", "ask_lines", "mail_line"):
        monkeypatch.setattr(photo_page, name, lambda *_a: "")
    monkeypatch.setattr(photo_page, "count", lambda _mid: 0)
    assert page(mid) == html


def test_the_card_stands_after_the_summary():
    mid = meet()
    shoot(T + 1800)
    shoot(T + 2400, P2, count=1)
    html = page(mid)
    assert html.index("data-mt-sum") < html.index('id="photos"') < html.index('id="tools"')
    assert '<a href="#photos">사진 3장</a>' in html
    assert f"사진 3장 {clock(T + 1800)} ~ {clock(T + 2400)} 찍음" in said(html)
    assert re.findall(r"<b>사진 (\d)</b>", html) == ["1", "2", "3"]
    assert buttons(html) >= {("move", "다른 곳으로 옮기기")} and html.count('data-act="move"') == 2      # 함께 찍은 것째 옮긴다
    assert photo_page.memo_page(P, KEY) == (302, None, f"/meetings/{mid}#photos")
    assert get(f"/photos/{P}") == (302, f"/meetings/{mid}#photos", "redirect")


def test_the_card_stands_before_the_summary_is_written():
    mid = meet(notes=False)
    shoot(T + 1800)
    html = page(mid)
    assert html.count('id="photos"') == 1 and "요약에는" not in said(html)


def test_did_the_summary_read_it():
    mid = meet()
    shoot(T + 1800)
    assert "요약에는 이 글이 안 들었다. 재정리하면 함께 읽는다." in said(page(mid))
    photos.update(P, lambda r: r.update(sum=[mid]))
    assert "요약은 이 글도 함께 읽고 썼다." in said(page(mid))


def test_words_left_behind_in_the_summary():
    a, b = meet(), meet(T + 7200, "물류 점검 차례")
    shoot(T + 1800)
    photos.update(P, lambda r: r.update(sum=[a]))
    post("move", to=b)
    html = page(a)
    assert "옮긴 사진의 글이 요약에 남아 있다" in said(html) and ("retidy", "재정리") in buttons(html)
    assert '<a href="#photos">' not in html and "메일에 안 싣는다" not in html and "요약이 사진의 글도 읽었다" in html
    assert photo_page.MARK_LEFT not in page(b)


def test_delete_says_how_many():
    mid = meet()
    plain = "이 회의록을 삭제할까요? 되돌릴 수 없습니다"
    assert plain in page(mid)
    shoot(T + 1800)
    assert ("이 회의록을 삭제할까요? 사진 2장도 함께 지운다. 남기려면 취소하고 먼저 「다른 곳으로 옮기기」를 쓴다. 되돌릴 수 없습니다"
            in page(mid))


def _press_delete(mid, drawn):
    """손질의 삭제를 누른다 — `drawn` 은 그 폼을 그릴 때 실린 장수이고 None 이면 싣지 않는다. 플러그인의 라우트 표를 지난다."""
    return dict(plugin._M)["/delete"](mid, {} if drawn is None else {"pics": [str(drawn)]})


@pytest.mark.parametrize("drawn, now, grew", [(0, 0, 0), (2, 2, 0), (2, 1, 0), (0, 2, 2), (1, 2, 1), (None, 0, 0), (None, 2, 2), ("x", 2, 2)])
def test_delete_only_what_the_question_said(drawn, now, grew):
    mid = meet()
    if now:
        shoot(T + 1800, count=now, to=mid, words=())
    code, html, loc = _press_delete(mid, drawn)
    if not grew:
        assert (code, loc) == (302, "/meetings") and meetings.load_meta(mid) is None and photos.load(P) is None
        return
    assert (code, loc) == (409, None) and f"그새 사진 {grew}장이 붙었다. 다시 보고 지운다" in html and f'href="{ui.base()}/meetings/{mid}"' in html
    assert meetings.load_meta(mid) is not None and len(photos.load(P)["shots"]) == now


def test_the_delete_form_carries_the_count_it_asked_about():
    mid = meet()
    assert 'name="pics" value="0"' in page(mid)
    shoot(T + 1800, to=mid)
    assert 'name="pics" value="2"' in page(mid)
    assert _press_delete(mid, 2)[0] == 302


def test_a_set_added_to_the_count_keeps_everything():
    """다른 묶음이 더 붙어도 같다 — 먼저 있던 것까지 하나도 안 지운다."""
    mid = meet()
    shoot(T + 1800, count=1, to=mid)
    drawn = page(mid)
    shoot(T + 1900, P2, count=3, to=mid, words=())
    assert 'name="pics" value="1"' in drawn and _press_delete(mid, 1)[0] == 409
    assert photos.load(P) and photos.load(P2) and meetings.load_meta(mid)


def test_turning_into_a_memo_does_not_count_photos(monkeypatch):
    monkeypatch.setattr(memos, "launch", lambda mid: None)
    rid = record(T)
    mid = doc_text(rid)
    meetings._write_meta(mid, {**meetings.load_meta(mid), "status": "완료"})
    shoot(T + 1800, to=mid, words=())
    assert recdoor.convert(f"meetings/{mid}", "memo").startswith("memos/")
    assert meetings.load_meta(mid) is None and len(photos.load(P)["shots"]) == 2


def _two_that_ask():
    a, b = meet(T, "앞 범위"), meet(T + 3900, "뒤 범위")
    shoot(T + 3900 + 900, words=())
    assert photos.load(P)["to"] == "" and {r["id"] for r in photofit.asking(a)} == {P}
    return a, b


def test_not_this_one_says_where_it_went():
    a, b = _two_that_ask()
    got = photo_page.do_no(P, {"mid": [a]})
    assert got == {"ok": True, "go": f"/meetings/{a}", "line": "「뒤 범위」에 붙었다", "there": f"/meetings/{b}"}


def test_not_this_one_left_as_a_note_adds_no_line():
    a = meet(T, "앞 범위")
    shoot(T + 1800, words=())
    photofit.move(P, "")
    assert photo_page.do_no(P, {"mid": [a]}) == {"ok": True, "go": f"/meetings/{a}"}


def test_mail_line():
    mid = meet()
    assert "메일에 안 싣는다" not in page(mid)
    shoot(T + 1800)
    assert "사진 2장과 그 글은 메일에 안 싣는다. 이메일" not in said(page(mid))
    assert photo_page.mail_line(mid) == "사진 2장과 그 글은 메일에 안 싣는다."
    photos.update(P, lambda r: r.update(sum=[mid]))
    assert photo_page.mail_line(mid) == "사진 2장과 그 글은 메일에 안 싣는다. 요약이 사진의 글도 읽었다. 보내기 전에 훑어본다."
    assert photo_page.mail_line(mid) in said(page(mid))


def test_the_reply_card_and_the_wrapup_carry_the_photos(monkeypatch):
    mid = meet()
    board = json.loads(plugin._meeting_get(f"/meetings/{mid}/picks", {})[1])
    assert (board["pics"], board["photos"]) == ("", [])
    shoot(T + 1800, words=("[[?입고]] 화면\n[[못 읽음]]",))
    photos.update(P, lambda r: r.update(sum=[mid]))
    board = json.loads(plugin._meeting_get(f"/meetings/{mid}/picks", {})[1])
    assert board["pics"] == photo_page.mail_line(mid) and "요약이 사진의 글도 읽었다" in board["pics"]
    assert board["photos"] == [{"at": stamp(T + 1800), "path": photos.shot_path(P, n), "text": text}
                               for n, text in ((1, "입고(?) 화면\n(못 읽음)"), (2, ""))]
    monkeypatch.setattr(photofit, "on", lambda _mid: 1 / 0)
    assert json.loads(plugin._meeting_get(f"/meetings/{mid}/picks", {})[1])["photos"] is None


def test_notice_tail(pushed):
    mid = meet()
    conn = tracker.connect()
    pickroute._tell(conn, mid, meetings.load_meta(mid), "x")
    shoot(T + 1800)
    pickroute._tell(conn, mid, meetings.load_meta(mid), "y")
    conn.close()
    before, after = ((c["title"], c.get("body", "")) for c in pushed)
    assert "사진" not in "".join(before) and "".join(after) == "".join(before) + " · 사진 2장이 붙었다"


def test_a_broken_photo_does_not_take_the_meeting_down(monkeypatch):
    mid = meet()
    monkeypatch.setattr(photofit, "on", lambda _mid: 1 / 0)
    monkeypatch.setattr(photofit, "asking", lambda _mid: 1 / 0)
    monkeypatch.setattr(photofit, "left_behind", lambda _mid: 1 / 0)
    assert "입고 화면 개편 범위" in page(mid)
    monkeypatch.setattr(photofit, "shown", lambda: 1 / 0)
    assert "회의록 1</span>" in meetings.render_list_page(KEY)


# ── 목록 ────────────────────────────────────────────────────────────────────

def rows(html):
    return re.findall(r'data-wd-name>([^<]*)</div><div class="rp-tail">', html)


def test_list_has_memo_rows_and_total():
    mid = meet()
    meet(T + 7200, "주간 운영 회의")
    meet(T + 7200 + 3600 + 60, "물류 점검 차례")
    assert '<span class="mt-n">회의록 3</span>' in meetings.render_list_page(KEY)
    shoot(T + 1800)                                                             # 붙었다
    shoot(T - 86400, P2, want="memo", words=("단말 뒷면 번호표",))
    html = meetings.render_list_page(KEY)
    assert '<span class="mt-n">회의록 3 · 사진 메모 1</span>' in html
    assert f"/photos/{P}" not in html and html.count("사진 2장") == 1 + 2         # 붙은 회의록의 꼬리, 메모의 꼬리와 고르는 동안의 꼬리
    assert f'href="/photos/{P2}"' in html and "메모 · 사진 2장 · " in said(html)
    assert mid in html


def test_list_order_and_words():
    done = meet(T, "확인한 회의")
    meetings.handle_reviewed(done, {"mode": ["set"]})
    shoot(T - 3 * 86400, P, words=("기다리는 것",))
    record(T - 86400)
    shoot(T - 86400 + 1800, P2, words=())
    read(P2, 1, state="run")
    shoot(T - 5 * 86400, P3, want="memo", words=("메모인 것",))
    named = rows(meetings.render_list_page(KEY))
    assert named == [f"{clock(T - 86400 + 1800)} 에 찍은 사진 2장", "기다리는 것", "확인한 회의", "메모인 것"]
    html = meetings.render_list_page(KEY)
    assert "회의록을 기다린다 · 사진 2장 · " in said(html) and "글로 옮기는 중" in said(html)
    assert rows(meetings.render_list_page(KEY, sort="date"))[0] == "확인한 회의"
    row = re.search(rf'<div class="[^"]*mt-row"[^>]*data-mid="p-{P2}"[^>]*>', html).group(0)
    assert "data-jp=" not in row and "data-swipe-l" not in row and "사진 메모" in row       # 합칠 것으로 못 고르고 밀지 못한다


def test_two_that_fit_say_choose_in_the_list():
    meet(T), meet(T + 3600 + 120, "물류 점검 차례", 40)
    shoot(T + 3600 + 240)
    assert "회의록 고를 것 · 사진 2장 · " in said(meetings.render_list_page(KEY))


def test_list_stands_with_no_meetings():
    shoot(T, words=("보드",))
    html = meetings.render_list_page(KEY)
    assert "회의록 0 · 사진 메모 1" in html and f'href="/photos/{P}"' in html and "아직 회의록이 없다" not in html


# ── 알림 ────────────────────────────────────────────────────────────────────

def test_two_matches_tell_once_quietly(pushed):
    a = meet(T)
    shoot(T + 3600 + 240)
    photofit.tell(P)
    assert pushed == []                             # 하나가 맞아 붙었다
    photos.drop(P)
    meet(T + 3600 + 120, "물류 점검 차례", 40)
    shoot(T + 3600 + 240, P2)
    photofit.arrived()
    photofit.arrived()
    photofit.sweep(time.time())
    (got,) = pushed
    assert (got["title"], got["body"], got["lane"]) == ("사진 2장을 어디에 붙일까", f"{clock(T + 3840)} 에 찍었다. 맞는 회의록이 둘이다", "result")
    assert got["url"].endswith(f"/photos/{P2}") and "입고" not in got["title"] + got["body"]
    assert notify.shape_note({**got, "lane": "result"}, issue_title="")["title"] == "결과 · 사진 2장을 어디에 붙일까"
    assert not photofit.answered(got, "")
    post("move", P2, to=a)
    assert photofit.answered(got, "") is True
    assert got["kind"] in photofit.notify.TODO_KINDS and got["dedup"].startswith(photofit.DEDUP)


def test_one_that_may_fit_is_not_told(pushed):
    meet()
    shoot(T + 60)
    photofit.arrived()
    assert pushed == [] and photos.load(P)["told"] == 0


def test_the_notice_is_taken_back_when_the_photos_are_gone():
    row = {"dedup": photofit.DEDUP + P}
    assert not photofit.answered(row, "")           # 못 본 묶음을 지운 것으로 치지 않는다
    shoot(T)
    photos.drop(P)
    assert photofit.answered(row, "") and not photofit.answered({"dedup": "photoask:.."}, "")


def two_asks():
    """둘이 맞아 물어보는 묶음 `P2` — 다음 `arrived` 가 알린다."""
    meet(T)
    meet(T + 3600 + 120, "물류 점검 차례", 40)
    shoot(T + 3600 + 240, P2)


def test_the_notice_stays_while_a_third_recording_comes_in(pushed, tmp_path):
    two_asks()
    photofit.arrived()
    (got,) = pushed
    rid = record(T + 3600 - 600, 30)                # 셋째가 아직 글이 아니다
    photofit.sweep(time.time())
    assert photofit.verdict(photos.load(P2))["act"] == "wait" and not photofit.answered(got, "")
    apprec.discard(rid, str(tmp_path))              # 다시 둘
    photofit.sweep(time.time())
    assert not photofit.answered(got, "") and len(pushed) == 1
    post("stay", P2)
    assert photofit.answered(got, "") is True


@pytest.mark.parametrize("shot_at", [T + 60, T + 3600 + 240], ids=["하나를 묻는다", "둘이라 알린다"])
def test_the_five_minute_job_does_not_reread_meetings_per_set(pushed, monkeypatch, shot_at):
    meet(T)
    if shot_at > T + 3600:
        meet(T + 3600 + 120, "물류 점검 차례", 40)
    for i in range(10):
        meet(T - 86400 * (i + 2), f"지난 회의 {i}")
    real, seen = builtins.open, []

    def counting(path, *a, **kw):
        seen.append(path)
        return real(path, *a, **kw)

    def sweep_opens(pids):
        for pid in pids:
            shoot(shot_at, pid, count=1, words=())
        seen.clear()
        with monkeypatch.context() as m:
            m.setattr(builtins, "open", counting)
            photofit.sweep(time.time())
        return len(seen)

    one = sweep_opens(["1" * 32])
    six = sweep_opens([str(n) * 32 for n in range(2, 7)])
    assert six - one <= 5 * 8                       # 묶음 하나가 더하는 것은 제 기록 몇 번뿐이다
    assert len(pushed) == (6 if shot_at > T + 3600 else 0)


def test_a_notice_that_failed_to_send_is_tried_again(pushed, monkeypatch):
    two_asks()
    send = notify.emit_detail

    def broken(*a, **kw):
        raise OSError("보내지 못했다")
    monkeypatch.setattr(notify, "emit_detail", broken)
    photofit.arrived()
    assert photos.load(P2)["told"] == 0
    monkeypatch.setattr(notify, "emit_detail", send)
    photofit.sweep(time.time())
    photofit.sweep(time.time())
    assert len(pushed) == 1 and photos.load(P2)["told"] == 1


def test_small_places_carry_the_small_copy(monkeypatch):
    shoot(T, count=1)
    html = memo()
    assert f'<img src="{ui.base()}/photos/{P}/1s.jpg"' in html and f'href="{ui.base()}/photos/{P}/1.jpg"' in html
    small = lambda pid, n: f"small-{n}" if n == 1 else None     # noqa: E731
    monkeypatch.setattr(photos, "small_path", small)
    code, body, ctype, head = get(f"/photos/{P}/1s.jpg")
    assert (code, str(body), ctype) == (200, "small-1", "image/jpeg") and head == photo_page.CACHE
    monkeypatch.setattr(photos, "small_path", photos.shot_path)         # 작은 판을 못 만들었다
    assert get(f"/photos/{P}/1s.jpg")[1:] == (*get(f"/photos/{P}/1.jpg")[1:3], photo_page.BRIEF) and get(f"/photos/{P}/1.jpg")[3] == photo_page.CACHE
    monkeypatch.setattr(photos, "small_path", small)
    assert get(f"/photos/{P}/2s.jpg")[0] == 404 and get(f"/photos/{P}/s.jpg")[0] == 404
    meet(T + 3600 + 120)
    mid = meet(T)
    shoot(T + 3600 + 240, P2, count=1)
    asked = photo_page.ask_lines(mid, KEY)
    assert f"/photos/{P2}/1s.jpg" in asked and f"/photos/{P2}/1.jpg" not in asked


# ── 새 이슈와 검색 ──────────────────────────────────────────────────────────

def test_seed_from_photo_memo():
    shoot(T, want="memo", words=("입고 화면 개편\n시험 단말 [[못 읽음]]대, [[?문태오]]", "다음에 할 일"))
    ref = f"p-{P}"
    assert ideaseed.Door.fill(ref) == {"text": "입고 화면 개편\n시험 단말 (못 읽음)대, 문태오(?)\n\n다음에 할 일", "line": "찍은 사진에서 왔다", "n": 1}
    conn = tracker.connect()
    iid = tracker.create(conn, "입고 화면", size="S")
    ideaseed.Door.made(ref, iid)
    assert ideaseed.Door.origin(iid) == [{"label": "입고 화면 개편", "href": f"/photos/{P}"}]
    assert went.view(conn).made() == []             # 「아이디어」의 이슈가 된 것에는 안 선다
    conn.close()
    photos.drop(P)
    assert ideaseed.Door.origin(iid) == [{"label": "지운 사진", "href": ""}]
    assert ideaseed.Door.fill(ref)["gone"] == [ref]
    with pytest.raises(LookupError):
        ideaseed.Door.made(ref, iid)


def test_seed_without_words_is_the_time_and_count():
    shoot(T, want="memo", words=())
    assert ideaseed.Door.fill(f"p-{P}")["text"] == f"{clock(T)} 에 찍은 사진 2장"


def test_text_door_answers_changed_and_the_card_carries_the_sum():
    """카드가 보이는 글의 지문을 실어, 다른 화면이 먼저 고친 글 위에는 안 적힌다."""
    shoot(T + 1800, words=("처음 글",))
    card = get(f"/photos/{P}/card")[1]
    assert f'data-sum="{photos.sum_of("처음 글")}"' in card and f'data-sum="{photos.sum_of("")}"' in card
    was = photos.sum_of("처음 글")
    code, got = post("text", n=1, words="다른 화면\r\n글", was=was)
    assert code == 200 and got["sum"] == photos.sum_of("다른 화면\n글")
    code, got = post("text", n=1, words="내 글", was=was)
    assert (code, got["ok"], got["word"], got["why"]) == (409, False, "changed", "그새 글이 바뀌었다")
    assert photos.text(P, 1) == "다른 화면\n글"
    assert post("text", n=1, words="내 글")[0] == 200 and photos.text(P, 1) == "내 글"


def test_search_finds_text_and_lands_on_the_meeting():
    mid = meet()
    shoot(T + 1800, words=("입고 화면 개편\n반품 사유 [[?열둘]]",))
    (row,) = photo_page.search_list()
    assert row["title"] == "입고 화면 개편" and "반품 사유 열둘(?)" in photo_page.search_text(row["id"])
    assert get(f"/photos/{row['id']}")[1] == f"/meetings/{mid}#photos"

    class Reg:
        def __getattr__(self, name):
            return lambda *a, **k: found.append(a) if name == "search_source" else None
    found = []
    plugin.register(Reg())
    assert [a[0] for a in found] == ["회의록", "메모", "사진"] and found[-1][3] == "/photos"


# ── 라우트 ──────────────────────────────────────────────────────────────────

def test_photo_and_card():
    shoot(T)
    code, path, ctype, headers = get(f"/photos/{P}/1.jpg")
    assert (code, ctype, path.read_bytes()) == (200, "image/jpeg", jpeg())
    assert dict(headers)["X-Content-Type-Options"] == "nosniff" and "max-age=31536000" in dict(headers)["Cache-Control"]
    code, html, ctype = get(f"/photos/{P}/card")
    assert (code, ctype) == (200, None) and html.startswith('<section class="card ph-card" id="photos"') and "<html" not in html
    mid = meet(T - 1800)
    photofit.arrived()
    assert get(f"/photos/{P}/card")[1] == photo_page.card(mid, KEY) != ""


def test_near():
    a = meet()
    b = meet(T - 86400, "주간 운영 회의")
    shoot(T + 3600 + 240)
    code, body, _ = get("/photos/near", id=P, q="")
    got = json.loads(body)
    no = [meetings.load_meta(m)["no"] for m in (a, b)]
    assert code == 200 and [(r["mid"], r["here"]) for r in got["rows"]] == [(a, True), (b, False)]
    assert got["rows"][0]["line"] == f"M{no[0]} · {clock(T)} ~ {clock(T + 3600)} · 지금 여기 붙어 있다"
    assert got["rows"][1]["line"] == f"M{no[1]} · {photo_page._day(stamp(T - 86400))} {clock(T - 86400)} ~ {clock(T - 86400 + 3600)}"
    assert [r["mid"] for r in json.loads(get("/photos/near", id=P, q="주간")[1])["rows"]] == [b]
    assert get("/photos/near", id=P2)[0] == 404


def test_photo_of_unknown_set_is_404():
    for path in (f"/photos/{P}", f"/photos/{P}/1.jpg", f"/photos/{P}/card"):
        assert get(path)[0] == 404
    for verb, form in (("move", {"to": ""}), ("no", {"mid": "20260101-000000"}), ("stay", {}), ("text", {"n": 1, "words": "가"}), ("again", {"n": 1}),
                       ("delete", {})):
        code, got = post(verb, **form)
        assert (code, got["ok"], bool(got["why"])) == (404, False, True), verb


def test_path_tricks():
    shoot(T, count=1)
    for tail in ("../x", f"{P}/..", f"{P}/../{P}/1.jpg", f"{P}a", f"{P}a/1.jpg", f"{P}/0.jpg", f"{P}/01.jpg", f"{P}/2.jpg", f"{P}/1.jpg.jpg", f"{P}/1.jpgx",
                 f"{P}/photo.json", f"{P}/", f"{P}/1.md", f"{P}/１.jpg", ""):
        assert get("/photos/" + tail)[0] == 404, tail
    assert get(f"/photos/{P}/1.jpg")[0] == 200


def test_a_refused_action_says_why():
    shoot(T, count=1)
    photos.save_text(P, 1, "고친 글")
    assert post("again", n=1) == (409, {"ok": False, "word": "edited", "why": "다시 옮기면 고친 글이 사라진다"})
    assert post("again", n=1, force=1) == (200, {"ok": True, "go": f"/photos/{P}"})
    assert post("again", n=1, force=1)[1]["word"] == "busy"
    assert post("text", n="x", words="가")[0] == 400
    assert post("move", to="../..")[0] == 404
    assert post("text", n=1, words="가" * photoread.TEXT_MAX)[0] == 413


def test_the_same_button_works_without_a_script():
    shoot(T, count=1)
    mid = meet(T - 86400, "주간 운영 회의")
    assert post("move", to=mid, page=1) == (302, f"/meetings/{mid}#photos", "redirect")
    assert post("move", to="", page=1) == (302, f"/photos/{P}", "redirect")
    code, html, ctype = post("move", to="20200101-000000", page=1)
    assert (code, ctype) == (404, None) and "없는 회의록이다" in html and f'href="/photos/{P}"' in html
    assert post("delete", page=1) == (302, "/meetings", "redirect") and photos.load(P) is None


def test_forms_carry_the_token():
    shoot(T, words=())
    html = memo()
    forms = re.findall(r"<form\b.*?</form>", html, flags=re.S)
    mine = [f for f in forms if f"/photos/{P}/" in f]
    assert len(mine) >= 4 and all(f'value="{KEY}"' in f and 'name="page"' in f for f in mine)


def test_every_icon_is_in_the_font():
    with open(photo_page.__file__, encoding="utf-8") as f:
        names = set(re.findall(r'ui\.icon\("(\w+)"\)', f.read()))
    assert names <= {"photo_camera", "hourglass_top", "priority_high", "sticky_note_2", "mic", "move_item", "edit", "content_copy", "add_task", "replay", "undo",
                     "warning", "check_circle", "info", "chevron_right", "delete"} and ui.icon("mic")
