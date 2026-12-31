"""나뉜 녹음 합치기의 화면(이슈 #20811) — 확인, 회의록 머리의 이음 줄, 목록과 카드의 줄. 글의 정본은 시안 `decisions.md` 4.1절이고
상태마다 시험 하나가 보이는 글과 폼의 주소를 잰다. 회의와 사람은 모두 지어낸 것이다."""
import collections
import hashlib
import html as _html
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import time

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))

import pytest  # noqa: E402

import apprec  # noqa: E402
import audiofind  # noqa: E402
import config  # noqa: E402
import join  # noqa: E402
import join_page  # noqa: E402
import join_pick  # noqa: E402
import joinroute  # noqa: E402
import meetings  # noqa: E402
import picks  # noqa: E402
import recdoor  # noqa: E402
import reply  # noqa: E402
import tracker  # noqa: E402

TOKEN = "join-page-token"
NOW = time.time()                      # 권하기는 올린 지 이레까지라 날짜를 오늘에서 센다
TODAY, BEFORE = (time.strftime("%y%m%d", time.localtime(NOW - n * 86400)) for n in (1, 2))
DAY, EVE = (f"{d[2:4]}-{d[4:]}" for d in (TODAY, BEFORE))
SECS = {}


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(config, "ME_NAME", "한도윤")
    monkeypatch.setattr(meetings, "launch", lambda mid: None)
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())
    monkeypatch.setattr(recdoor, "wake", lambda: None)
    monkeypatch.setattr(recdoor, "tool_ok", lambda: True)
    SECS.clear()

    def seconds(p):
        with open(p, encoding="utf-8") as f:
            return float(SECS[f.read()])
    monkeypatch.setattr(audiofind, "seconds", seconds)


# ── 심기와 읽기 ────────────────────────────────────────────────────────────

_n = [0]


def _base():
    _n[0] += 1
    return f"20{TODAY}-15{_n[0] // 60 % 60:02d}{_n[0] % 60:02d}"


def made(name, at, minutes, subject="", day=TODAY, todo=()):
    """회의록 하나 — `at` 은 `HHMM` 이고 비면 시작을 모르는 붙여 넣은 글이다. `subject` 가 있으면 정리가 끝난 것이다."""
    text = f"00:00\n{name} 첫 말\n{minutes // 60:02d}:{minutes % 60:02d}:00\n{name} 끝 말\n" if minutes else f"{name} 받아쓴 글\n"
    mid = meetings.create_meeting(text, name, "audio" if at else "paste", orig_name=f"{name}_{day}_{at}00.m4a" if at else "", base=_base(),
                                  created=f"20{day[:2]}-{day[2:4]}-{day[4:]} {at[:2] or '15'}:{at[2:] or '00'}")
    if subject:
        tidied(mid, subject, todo)
    return mid


def path(mid, name):
    return os.path.join(meetings.MEETINGS_DIR, mid, name)


def tidied(mid, subject, todo=()):
    meta = meetings.load_meta(mid)
    meta.pop("wait", None)
    meetings._write_meta(mid, {**meta, "status": "완료", "subject": subject})
    with open(path(mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(f"# {subject}\n\n요약 첫 줄이다.\n\n## 액션 아이템\n\n" + "".join(f"- [ ] (한도윤) {t} [⏱ {at}]\n" for at, t in todo))


def pick(mid, *acts):
    conn = tracker.connect()
    try:
        rows = picks.board(mid, conn)["items"]
        picks.apply(mid, conn, [{"key": r["k"], "act": a, "rev": r["rev"], "group": ""} for r, a in zip(rows, acts)])
        conn.commit()
    finally:
        conn.close()


def no(mid):
    return f'M{meetings.load_meta(mid)["no"]}'


def send(name, at, minutes, got=True, day=TODAY):
    """앱 녹음 하나 — `got` 이 아니면 아직 받는 중이다."""
    data = (name + at).encode()
    SECS[name + at] = minutes * 60
    rid = apprec.new({"sha256": hashlib.sha256(data).hexdigest(), "size": len(data) if got else 100, "name": f"{name}.m4a", "title": name,
                      "kind": "meeting", "src": "voice", "at": f"{day}_{at}00"}, "phone-1")["id"]
    apprec.part(rid, 0, data if got else b"x" * 64)
    if got:
        apprec.update(rid, secs=float(minutes * 60), told=True)
    return rid


def text(rid):
    n = int(apprec.load(rid)["secs"]) // 60
    assert recdoor.handle_text(rid, {"text": [f"00:00\n첫 말\n{n:02d}:00\n끝 말\n"]})[0] == 302
    return apprec.load(rid)["doc"].partition("/")[2]


def said(page):
    """보이는 글만 — 스타일과 스크립트, 아이콘, 태그를 걷고 빈칸을 하나로."""
    page = re.sub(r"<(style|script)\b.*?</\1>", " ", page, flags=re.S)
    page = re.sub(r'<span class="msr[^"]*"[^>]*>[^<]*</span>', "", page)
    return " ".join(_html.unescape(re.sub(r"<[^>]+>", " ", page)).split())


def forms(page):
    """`{단추의 글: (주소, [(이름, 값)])}` — 토큰이 없는 폼은 여기서 진다."""
    out = {}
    for tag, inner in re.findall(r"(<form\b[^>]*>)(.*?)</form>", page, re.S):
        fields = [(a, _html.unescape(b)) for a, b in re.findall(r'<input type="hidden" name="([^"]*)" value="([^"]*)"', inner)]
        assert dict(fields).get("token") == TOKEN and 'method="post"' in tag, tag
        key = re.search(r'id="([^"]+)"', tag)
        label = re.search(r"<button(?![^>]* form=)[^>]*>(.*?)</button>", inner, re.S)      # `form=` 인 단추는 다른 폼의 것이다
        out[said(label.group(1)) if label else key.group(1)] = (re.search(r'action="([^"]*)"', tag).group(1),
                                                               [x for x in fields if x[0] != "token"])
    return out


def confirm(*mids, order=(), at="", code=200, **kw):
    got, page = join_page.confirm(list(mids), list(order), TOKEN, at=at, **kw)
    assert got == code
    page = page[page.index('<div class="jn-cf">'):]
    return page[:page.index("<script>")]


def head(mid, apart=()):
    return join_page.lines(mid, meetings.load_meta(mid), TOKEN, apart)


def hrefs(page):
    return [_html.unescape(h) for h in re.findall(r'<a [^>]*href="([^"]*)"', page)]


@pytest.fixture
def two():
    return [made("팀회의1", "1302", 47, "출고 화면 개편 범위"), made("팀회의2", "1356", 35, "출고 화면 개편 일정과 담당")]


@pytest.fixture
def joined(two):
    mid = join.make(two)
    tidied(mid, "출고 화면 개편 범위와 일정", [("00:00", "시험 일정을 잡는다"), ("47:00", "조회 화면 시안을 돌린다")])
    return mid


# ── 확인 화면 ─────────────────────────────────────────────────────────────

def test_confirm_with_known_starts(two, monkeypatch):
    monkeypatch.setattr(audiofind, "resolve_audio", lambda *a, **k: "/소리/있음.m4a")
    monkeypatch.setattr(audiofind, "seconds", lambda p: 0.0)
    page = confirm(*two)
    assert said(page) == (
        "녹음 2개를 이 차례로 합친다 13:02 ~ 14:31 · 말한 시간 1시간 22분 녹음 시작 길이 "
        "1 출고 화면 개편 범위 팀회의1 · 13:02 시작 13:02 47분 7분 비었다 2 출고 화면 개편 일정과 담당 팀회의2 · 13:56 시작 13:56 35분 "
        "회의록 하나가 새로 생기고 이 2건은 목록에서 빠진다. 요약과 할 일은 회의 전체로 다시 정리한다. 끝나면 알림이 온다. "
        "언제든 되돌릴 수 있다. 합친 뒤에 고른 할 일만 합친 회의록에 남는다. 그만 따로 두기 이대로 합치기")
    assert forms(page)["이대로 합치기"] == ("/meetings/join", [("m", two[0]), ("m", two[1])])
    assert forms(page)["jn-apart"] == ("/meetings/join/apart", [("k", f"{TODAY}_130200"), ("k", f"{TODAY}_135600"), ("next", "list")])
    assert "disabled" not in page and "빼기" not in page and "jn-gap w" not in page
    assert hrefs(page) == ["/meetings"]


def test_confirm_returns_to_the_meeting_it_came_from(two):
    page = confirm(*two, at=two[1])
    assert ("at", two[1]) in forms(page)["이대로 합치기"][1] and ("at", two[1]) in forms(page)["jn-apart"][1]
    assert hrefs(page) == [f"/meetings/{two[1]}"]
    assert hrefs(confirm(*two, at="https://evil.example")) == ["/meetings"]            # 고른 것 가운데 하나일 때만 쓴다


def test_confirm_with_an_unknown_start(two):
    paste = made("받아쓴 글 붙여 넣기", "", 0, "받아쓴 글 붙여 넣기")
    page = confirm(two[0], paste, order=[two[0], paste])
    words = said(page)
    assert "말한 시간 47분 넘음 · 시작이나 길이를 모르는 녹음 1개" in words and "사이를 모른다" in words
    assert "시작 시각을 모른다 모름 길이 모름 위로 아래로" in words
    assert "시작 시각을 모르는 녹음이 있다. 차례가 맞는지 보고 「위로」와 「아래로」로 바꾼다." in words
    up, = [h for h in hrefs(page) if "order=" in h]
    assert up.endswith(f"order={paste},{two[0]}") and page.count('aria-disabled="true">아래로') == 1
    assert [k for k, _ in forms(page)["이대로 합치기"][1]] == ["m", "m", "order"] and "따로 두기" not in words


def test_known_starts_keep_their_order(two):
    page = confirm(*two, order=reversed(two))
    assert page.index("출고 화면 개편 범위") < page.index("출고 화면 개편 일정과 담당")


@pytest.mark.parametrize("a,b,words", [
    ((TODAY, "1302", 47), (TODAY, "1648", 52), "2시간 59분 비었다. 다른 회의일 수 있다"),
    ((TODAY, "1302", 47), (TODAY, "1337", 20), "12분 겹친다. 같은 때의 다른 녹음일 수 있다"),
    ((BEFORE, "2325", 30), (TODAY, "0005", 20), "10분 비었다. 그 사이 날이 바뀌었다"),
    ((BEFORE, "1302", 47), (TODAY, "1302", 20), "날이 다르다. 다른 회의일 수 있다")])
def test_a_doubtful_gap_warns(a, b, words):
    page = confirm(*(made(f"회의{n}", at, minutes, f"주제 {n}", day=day) for n, (day, at, minutes) in enumerate((a, b))))
    assert f"{words} 2 " in said(page) and page.count('class="jn-gap w"') == 1
    many = a[0] != b[0]
    assert (f"{EVE} {a[1][:2]}:{a[1][2:]} 시작" in said(page)) is many and "이대로 합치기" in forms(page)


def test_no_gap_reads_as_one(two):
    third = made("팀회의3", "1431", 10, "끝")
    assert "바로 이어졌다" in said(confirm(two[1], third))


def test_three_can_drop_one_in_place(two):
    third = made("현장회의", "1730", 52, "주간 운영 회의")
    page = confirm(*two, third, at=third)
    drops = [h for h in hrefs(page) if h.startswith("/meetings/join?")]
    assert drops[2] == f"/meetings/join?m={two[0]}&m={two[1]}" and drops[0] == f"/meetings/join?m={two[1]}&m={third}&at={third}"
    assert page.count("data-jn-swap") == 3 and 'aria-label="팀회의1 빼기"' in page


def test_confirm_counts_what_was_already_picked(two):
    tidied(two[0], "출고 화면 개편 범위", [("00:00", "단말이 준비되는 날을 확인한다"), ("47:00", "조회 화면 시안을 돌린다")])
    pick(two[0], "issue", "drop")
    words = said(confirm(*two))
    assert "팀회의1 · 13:02 시작 · 고른 할 일 2" in words
    assert "이미 고른 할 일 2건은 합친 회의록으로 옮긴다. 만든 이슈도 그대로 쓴다. 다시 정리한 글에서 못 찾은 것만 다시 묻는다." in words


def test_confirm_warns_when_the_sound_is_gone(two):
    assert ("소리가 지워진 녹음이 있어 같은 사람이 둘로 나뉠 수 있다. 합친 뒤 둘에 같은 이름을 붙이면 글에 한 이름으로 나온다."
            in said(confirm(*two)))


def test_confirm_adds_to_a_joined_meeting(joined):
    third = made("팀회의3", "1435", 18, "시험 준비")
    page = confirm(joined, third)
    words, m = said(page), no(joined)
    assert re.search(rf"{m} 에 녹음 1개를 합친다 출고 화면 개편 범위와 일정 · 13:02 ~ 14:53 · 말한 시간 1시간 40분", words)
    assert re.search(rf"{m} [이가] 그대로 남고 녹음만 1개 는다\.", words)
    assert f"되돌리면 녹음 3개가 모두 따로 나뉘고, 합친 뒤에 고른 할 일은 {m} 에 남는다." in words
    assert page.count(">빼기</a>") == 1 and 'aria-label="팀회의3 빼기"' in page          # 이미 든 녹음은 여기서 못 뺀다


def test_confirm_with_two_joined_meetings(joined):
    other = join.make([made("분기계획1", "1600", 20, "분기 계획"), made("분기계획2", "1625", 15, "분기 계획 끝")])
    tidied(other, "분기 계획 모음")
    words = said(confirm(joined, other))
    assert re.search(rf"{no(other)} 의 녹음이 {no(joined)} (으로|로) 들어가고 {no(other)} [은는] 목록에서 빠진다\.", words)
    assert f"{no(joined)} 에 녹음 2개를 합친다" in words and "그대로 남고" not in words


def _stopped(page, soon=False):
    """멎은 확인 화면 — 단추가 꺼졌고 까닭이 기다리면 풀리는 것인지 고칠 것인지 꼴로 갈린다."""
    assert ('role="status"' in page, 'role="alert"' in page) == (soon, not soon)
    assert ('jn-note hold' in page, 'jn-note bad' in page) == (soon, not soon)
    assert "이대로 합치기" not in page or re.search(r'class="btn jn-cta" disabled>', page)
    return said(page)


def test_refuse_a_missing_one_and_a_lone_one(two):
    page = confirm(two[0], "20200101-000000", code=404)
    assert _stopped(page) == "없는 회의록이 섞였다 지워졌거나 주소가 틀렸다. 목록에서 다시 고르기" and hrefs(page) == ["/meetings"]
    assert _stopped(confirm(two[0])) == "하나 더 골라야 합친다 이어진 회의록을 목록에서 고른다. 목록에서 고르기"


def test_refuse_more_than_ten():
    page = confirm(*(made(f"연속{i}", f"{6 + i // 6:02d}{i % 6}0", 9, f"연속 {i}") for i in range(12)))
    assert "한 번에 10개까지 합친다 녹음이 12개다. 2개를 빼면 합칠 수 있다." in _stopped(page) and page.count(">빼기</a>") == 12


def test_refuse_more_than_six_hours():
    page = confirm(*(made(f"긴회의{i}", at, 160, f"긴 회의 {i}") for i, at in enumerate(("0600", "0900", "1200"))))
    assert "6시간까지 합친다 이으면 8시간이다. 하나를 빼면 합칠 수 있다." in _stopped(page)


def test_refuse_one_already_inside(two, joined):
    third = made("팀회의3", "1435", 18, "시험 준비")
    page = confirm(two[0], third)
    assert re.search(rf"이미 다른 회의록에 들어 있다 「출고 화면 개편 범위」는 {no(joined)} 에 합쳐졌다\. 나머지를 {no(joined)} 에 합칠 수 있다\. "
                     rf"{no(joined)} [과와] 합치기", _stopped(page))
    assert hrefs(page)[0] == f"/meetings/join?m={joined}&m={third}"


def test_all_inside_the_same_one_goes_there(two, joined):
    assert joinroute.page("/meetings/join", {"m": two}, TOKEN) == (302, f"/meetings/{joined}", "redirect")


def test_refuse_a_broken_pick_record(two):
    with open(path(two[0], "picks.json"), "w", encoding="utf-8") as f:
        f.write("{")
    assert "합치지 않았다 「출고 화면 개편 범위」의 고른 할 일 기록(picks.json)을 못 읽었다. 회의록은 모두 그대로다." in _stopped(confirm(*two))


def _refreshes(page):
    return 'http-equiv="refresh"' in page


@pytest.mark.parametrize("why", ["tidying", "replying", "waiting", "bare"])
def test_what_time_mends_waits_and_reloads(two, joined, monkeypatch, why):
    third, mids = made("팀회의3", "1435", 18, "시험 준비"), None
    after = "끝나면 알림이 오고, 이 화면을 열어 두면 저절로 풀린다."
    if why == "tidying":
        monkeypatch.setattr(join, "_busy", lambda mid: mid == joined)
        mids, words = [joined, third], rf"{no(joined)} [을를] 정리하는 중이다\. {after}"
    elif why == "replying":
        monkeypatch.setattr(reply, "running", lambda mid: mid == third)
        mids, words = [joined, third], rf"「시험 준비」의 회신 초안을 쓰는 중이다\. {after}"
    elif why == "waiting":
        a, b = send("가격협의", "1802", 20), send("가격협의2", "1825", 15)
        apprec.group([a, b])
        mids, words = [text(a), third], r"「가격협의」는 하나로 받기로 한 녹음을 기다린다\. 다 되면 저절로 합쳐진다\."
    else:
        with open(path(third, "raw.txt"), "w", encoding="utf-8") as f:
            f.write("")
        mids, words = [joined, third], r"「시험 준비」는 원문이 아직 없다\."
    page = confirm(*mids)
    assert re.search("아직 못 합친다 " + words, _stopped(page, soon=True))
    assert _refreshes(join_page.confirm(mids, [], TOKEN)[1]) and not _refreshes(join_page.confirm([*mids, "20200101-000000"], [], TOKEN)[1])


def test_a_press_refused_late_says_why_and_reloads_by_address(two):
    page = confirm(*two, why="그새 다른 데 합쳐졌다")
    assert "합치지 않았다 그새 다른 데 합쳐졌다." in _stopped(page)
    full = join_page.confirm(two, [], TOKEN, "잠깐 기다린다", soon=True)[1]
    assert re.search(r'<meta http-equiv="refresh" content="30;url=/meetings/join\?m=', full)       # POST 를 되풀이하지 않는다


def test_refuse_an_undone_joined_meeting(joined):
    join.undo(joined)
    third = made("팀회의3", "1435", 18, "시험 준비")
    assert ("되돌린 합친 회의록이 섞였다 「출고 화면 개편 범위와 일정」은 합치기를 되돌린 회의록이다. 나뉜 회의록을 골라 합친다."
            in _stopped(confirm(joined, third)))


# ── 회의록의 머리 ─────────────────────────────────────────────────────────

def test_head_offers_the_neighbours(two):
    third = made("팀회의3", "1435", 18, "시험 준비")
    a, b, c = (said(head(m)) for m in (*two, third))
    n1, n2, n3 = map(no, (*two, third))
    tail = "먼저 합치면 할 일을 한 번만 고른다"
    assert a == f"뒤 녹음과 이어진 것 같다 {n2} 팀회의2 · {n3} 팀회의3 · 사이 7분, 4분 · {tail}"
    assert b == f"앞뒤 녹음과 이어진 것 같다 {n1} 팀회의1 · {n3} 팀회의3 · 사이 7분, 4분 · {tail}"
    assert c.startswith("앞 녹음과 이어진 것 같다 ")
    assert hrefs(head(two[1])) == [f"/meetings/join?m={two[0]}&m={two[1]}&m={third}&at={two[1]}"]


def test_head_offers_one_not_yet_text():
    a, b = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    mid = text(a)
    tidied(mid, "출고 화면")
    apprec.update(b, state="text")
    assert said(head(mid)) == "뒤 녹음과 이어진 것 같다 팀회의2 · 사이 7분 · 글로 옮기는 중" and hrefs(head(mid)) == ["/meetings#rec"]


def test_head_is_empty_without_a_reason():
    assert head(made("외딴 회의", "0900", 30, "외딴 회의")) == ""


def test_head_of_a_joined_meeting(two, joined):
    page = head(joined)
    assert said(page) == ("녹음 2개를 합쳤다 말한 시간 1시간 22분 1 출고 화면 개편 범위 팀회의1 · 13:02 시작 · 47분 00:00 "
                          "2 출고 화면 개편 일정과 담당 팀회의2 · 13:56 시작 · 35분 47:00 2건이 모두 목록에 돌아간다. 합치기 되돌리기")
    assert forms(page) == {"합치기 되돌리기": (f"/meetings/{joined}/unjoin", [])}
    assert hrefs(page) == [f"/meetings/{two[0]}", "#part1", f"/meetings/{two[1]}", "#part2"]
    assert '<details class="jn-d" data-keep-tab="join"><summary' in page and 'id="join"' in page       # 접힌 채다. 펴는 것은 `#join` 이다


def test_head_counts_what_was_picked_after_joining(joined):
    pick(joined, "issue", "drop")
    assert ("2건이 모두 목록에 돌아간다. 합친 뒤에 고른 할 일 2건은 이 회의록에 남고, 나뉜 회의록에서는 아직 안 고른 것으로 보인다."
            in said(head(joined)))


def test_head_of_one_inside(two, joined):
    page = head(two[0])
    assert said(page) == f"합친 회의록에 들어 있다 {no(joined)} 출고 화면 개편 범위와 일정"
    assert hrefs(page) == [f"/meetings/{joined}"] and "<form" not in page


def test_confirm_of_the_undone_same_pair_does_not_promise_a_new_tidy(two, joined):
    """같은 차례로 다시 합치면 정리해 둔 회의록이 그대로 돌아온다 — 다시 정리한다는 글이 서면 사람이 안 올 알림을 기다린다."""
    join.undo(joined)
    page = said(confirm(*two))
    assert "그대로 돌아오고 이 2건은 목록에서 빠진다" in page and "다시 정리한다" not in page and "언제든 되돌릴 수 있다" in page


def test_head_of_an_undone_one(two, joined):
    join.undo(joined)
    page = head(joined)
    assert "다시 합치면 이 회의록이 그대로 돌아온다. 다시 합치기" in said(page) and "00:00" not in said(page)
    assert forms(page) == {"다시 합치기": (f"/meetings/{joined}/rejoin", [])}
    assert head(two[0]) == ""                  # 되돌린 짝은 다시 권하지 않는다


@pytest.mark.parametrize("why", ["elsewhere", "deleted", "replying"])
def test_rejoin_that_cannot_be_says_why(two, joined, monkeypatch, why):
    join.undo(joined)
    link = []
    if why == "elsewhere":
        other = join.make([two[1], made("팀회의3", "1435", 18, "시험 준비")])
        words = (rf"다시 못 합친다\. 「출고 화면 개편 일정과 담당」이 {no(other)} 에 들어 있다\. {no(other)} [을를] 되돌리면 다시 합칠 수 있다\. "
                 rf"{no(other)} 열기")
        link = [f"/meetings/{other}"]
    elif why == "deleted":
        meetings.handle_delete(two[1])
        words = r"다시 못 합친다\. 나뉜 회의록 하나가 지워졌다\. 남은 것은 목록에서 골라 합친다\."
    else:
        monkeypatch.setattr(reply, "running", lambda mid: mid == two[0])
        words = r"아직 다시 못 합친다\. 「출고 화면 개편 범위」의 회신 초안을 쓰는 중이다\. 끝나면 알림이 온다\."
    page = head(joined)
    assert re.search(words + "$", said(page)) and "<form" not in page
    assert hrefs(page)[-len(link):] == link if link else True


def _broken(state, why="", root="팀회의", hour=13):
    """셋을 하나로 받기로 했는데 셋째가 빠진 채 합쳐진 회의록."""
    a, b, c = (send(f"{root}{n}", at, minutes) for n, at, minutes in ((1, f"{hour:02d}02", 47), (2, f"{hour:02d}56", 35), (3, f"{hour + 1:02d}35", 18)))
    gid = apprec.group([a, b, c])
    text(a), text(b)
    if state != "late":
        apprec.update(c, state=state, **({"why": why} if why else {}))
    mid = join.settle(gid, force=True)
    tidied(mid, "출고 화면 개편")
    late = text(c) if state == "late" else ""
    return mid, c, late


def test_head_says_a_recording_failed():
    mid, rid, _ = _broken("failed", "repeat")
    page = head(mid)
    assert said(page).endswith(f"셋째 녹음은 글로 못 옮겼다 팀회의3 · {apprec.TRY_MAX}번 해도 안 됐다. 「다시」는 {apprec.TRY_MAX}번 더 해 본다 다시")
    assert forms(page)["다시"] == (f"/meetings/rec/{rid}/again", [("at", mid)]) and 'aria-label="팀회의3 다시 글로 옮기기"' in page
    assert recdoor.handle_again(rid, mid) == (302, "", f"/meetings/{mid}")


def test_head_says_a_recording_was_silent():
    mid, _, _ = _broken("failed", "empty")
    assert said(head(mid)).endswith("셋째 녹음은 글로 못 옮겼다 팀회의3 · 말소리가 없다. 다시 해도 같다") and "다시" not in forms(head(mid))


def test_head_says_a_recording_is_not_text_yet():
    mid, _, _ = _broken("text")
    page = head(mid)
    assert said(page).endswith("셋째 녹음은 아직 글이 안 됐다 팀회의3 · 글로 옮기는 중. 글이 되면 합칠지 여기서 묻는다") and list(forms(page)) == ["합치기 되돌리기"]


def test_head_says_a_recording_came_late():
    mid, _, late = _broken("late")
    page = head(mid)
    assert "셋째 녹음이 이제 글이 됐다 팀회의3 · 하나로 받기로 했던 녹음이다. 합치면 회의록 하나가 된다 합치기 따로 두기" in said(page)
    assert forms(page)["합치기"] == ("/meetings/join", [("m", mid), ("m", late), ("at", mid)])
    assert forms(page)["따로 두기"] == ("/meetings/join/apart", [("k", f"{TODAY}_135600"), ("k", f"{TODAY}_143500"), ("at", mid)])
    assert "이어진 것 같다" not in said(page)           # 빠진 것이 있으면 권하지 않는다


def test_head_of_a_meeting_made_before_the_group():
    a, b = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    mid = text(a)
    tidied(mid, "출고 화면")
    apprec.group([a, b])
    apprec.update(b, state="text")
    page = head(mid)
    assert said(page) == "다 되면 회의록 하나가 된다 팀회의2 · 글로 옮기는 중. 여기서 고른 할 일은 이어진다 되돌리기"
    assert forms(page)["되돌리기"] == ("/meetings/join/rec", [("r", a), ("r", b), ("off", "1")]) and 'aria-label="하나로 받기 되돌리기"' in page


def test_waiting_meeting_shows_each_recording():
    a, b, c = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35), send("팀회의3", "1435", 18)
    apprec.group([a, b, c])
    mid = text(a)
    apprec.update(b, state="text")
    apprec.update(c, state="failed", why="repeat", tries=apprec.TRY_MAX)
    assert head(mid) == ""
    page, until = join_page.wait_box(mid, TOKEN), time.strftime("%H:%M", time.localtime(apprec.waiting_until(apprec.all_recs())))
    assert re.fullmatch(
        rf"녹음 3개 가운데 1개가 글이 됐다 팀회의1 글이 됐다 · 47분 팀회의2 글로 옮기는 중 팀회의3 글로 못 옮겼다 — {apprec.TRY_MAX}번 해도 안 됐다 다시 "
        rf"(내일 )?{until} 까지 달라지는 것이 없으면 온 것만으로 정리한다\. 그 뒤에 글이 된 녹음은 합칠지 여기서 묻는다\. "
        "지금 있는 것만으로 정리 하나로 받기 되돌리기", said(page))
    got = forms(page)
    assert got["지금 있는 것만으로 정리"] == (f"/meetings/{mid}/now", []) and got["다시"] == (f"/meetings/rec/{c}/again", [("at", mid)])
    assert got["하나로 받기 되돌리기"] == ("/meetings/join/rec", [("r", a), ("r", b), ("r", c), ("off", "1")])


def test_head_says_the_record_is_unreadable(joined):
    with open(path(joined, "join.json"), "w", encoding="utf-8") as f:
        f.write("{깨짐")
    page = head(joined)
    assert said(page) == "합친 기록을 읽지 못했다 어느 녹음을 합쳤는지 모른다. 요약과 원문은 그대로 볼 수 있다" and "<form" not in page


# ── 목록 ──────────────────────────────────────────────────────────────────

def test_list_offers_the_newest_three(two):
    page = join_page.offers(TOKEN)
    assert said(page) == f"이어진 녹음 같다 {no(two[0])} 팀회의1 · {no(two[1])} 팀회의2 · 사이 7분"
    assert hrefs(page) == [f"/meetings/join?m={two[0]}&m={two[1]}"]
    for n, hour in enumerate(("16", "18", "20")):
        made(f"{'가나다'[n]}협의1", hour + "00", 20, "앞"), made(f"{'가나다'[n]}협의2", hour + "25", 15, "뒤")
    words = said(join_page.offers(TOKEN))
    assert words.count("이어진 녹음 같다") == 3 and [w for w in ("다협의1", "나협의1", "가협의1") if w in words] == ["다협의1", "나협의1", "가협의1"]
    assert "팀회의1" not in words and words.index("다협의1") < words.index("나협의1") < words.index("가협의1")


def test_a_long_line_is_shortened():
    mids = [made(f"팀회의{i}", at, 20, f"주제 {i}") for i, at in enumerate(("1300", "1325", "1350", "1415"))]
    assert said(join_page.offers(TOKEN)) == f"이어진 녹음 같다 {no(mids[0])} 팀회의0 외 3 · 사이 5분, 5분, 5분"


def test_just_kept_apart_can_be_taken_back(two):
    keys = [f"{TODAY}_130200", f"{TODAY}_135600"]
    join.keep_apart(keys)
    page = join_page.offers(TOKEN, keys)
    assert re.fullmatch(rf"따로 두었다 {no(two[0])} 팀회의1 · {no(two[1])} 팀회의2 [은는] 다시 권하지 않는다 되돌리기", said(page))
    assert forms(page)["되돌리기"] == ("/meetings/join/apart", [("k", k) for k in keys] + [("next", "list"), ("off", "1")])
    page = head(two[0], keys)
    assert said(page) == "따로 두었다 이 둘은 다시 권하지 않는다 되돌리기" and ("at", two[0]) in forms(page)["되돌리기"][1]
    assert join_page.offers(TOKEN) == "" == head(two[0])
    assert join_page.apart_keys(",".join(keys)) == keys and join_page.apart_keys("x,y") == [] == join_page.apart_keys(f"{keys[0]},{TODAY}_200000")


def test_tails_say_how_many_and_what_is_missing(two, joined):
    mid, _, _ = _broken("failed", "repeat", "현장점검", 9)
    got = {m: said(t) for m, t in join_page.tails([joined, mid, two[0]]).items()}
    assert got == {joined: "녹음 2개", mid: "녹음 1개 빠짐"}
    row = said(meetings.render_list_page(TOKEN))
    assert "녹음 1개 빠짐" in row and "녹음 2개" in row


# ── 「폰에서 받은 녹음」 카드 ────────────────────────────────────────────────

def card(apart=()):
    return recdoor.card(TOKEN, apart)


def test_card_asks_about_two():
    a, b = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35, got=False)
    page = card()
    assert "두 녹음이 이어진 것 같다 13:02 시작 47분, 13:56 시작 · 사이 7분 하나로 받기 따로 두기" in said(page)
    assert forms(page)["하나로 받기"] == ("/meetings/join/rec", [("r", a), ("r", b)]) and 'data-pact="join-rec"' in page
    assert forms(page)["따로 두기"] == ("/meetings/join/apart", [("k", f"{TODAY}_130200"), ("k", f"{TODAY}_135600")])


def test_card_asks_about_three_and_leaves_the_rest_below():
    lone = send("현장 소리", "0700", 5)
    apprec.update(lone, state="failed", why="repeat")
    [send(n, at, m) for n, at, m in (("팀회의3", "1435", 18), ("팀회의1", "1302", 47), ("팀회의2", "1356", 35))]
    words = said(card())
    assert "세 녹음이 이어진 것 같다 13:02 ~ 14:53 · 사이 7분, 4분" in words
    where = [words.index(x) for x in ("팀회의1", "팀회의2", "팀회의3", "세 녹음이", "현장 소리")]
    assert where == sorted(where)


def test_card_asks_when_the_first_is_a_meeting_already():
    a, b = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    mid = text(a)
    tidied(mid, "출고 화면")
    page = card()
    assert re.search(rf"「팀회의1」 회의록과 이어진 것 같다 {no(mid)} · 팀회의1 이 끝나고 7분 뒤에 시작했다", said(page))
    assert forms(page)["하나로 받기"][1] == [("r", a), ("r", b)]


def test_card_after_pressing_and_a_third_that_arrives():
    a, b = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    apprec.group([a, b])
    page = card()
    assert "다 되면 회의록 하나가 된다 늦어지면 온 것부터 정리하고 나머지는 합칠지 묻는다 되돌리기" in said(page) and "이어진 것 같다" not in said(page)
    where, fields = forms(page)["되돌리기"]
    assert where == "/meetings/join/rec" and sorted(fields[:2]) == sorted([("r", a), ("r", b)]) and fields[2:] == [("off", "1")]
    c = send("팀회의3", "1435", 18)
    page = card()
    assert "「팀회의3」도 이어진 것 같다 하나로 받기로 한 녹음이 끝나고 4분 뒤에 시작했다" in said(page)
    assert forms(page)["하나로 받기"][1] == [("r", a), ("r", b), ("r", c)]
    assert forms(page)["따로 두기"][1] == [("k", f"{TODAY}_135600"), ("k", f"{TODAY}_143500")]


def test_card_after_keeping_apart():
    send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    keys = [f"{TODAY}_130200", f"{TODAY}_135600"]
    join.keep_apart(keys)
    page = card(keys)
    assert "따로 두었다 이 둘은 다시 권하지 않는다 되돌리기" in said(page)
    assert forms(page)["되돌리기"] == ("/meetings/join/apart", [("k", k) for k in keys] + [("off", "1")])
    assert "따로 두었다" not in said(card())


# ── 읽지 못할 때 ───────────────────────────────────────────────────────────

def test_a_broken_index_leaves_the_card_and_the_lines_quiet(two, monkeypatch, capsys):
    rid = send("팀회의3", "1435", 18)

    def boom(*a, **k):
        raise RuntimeError("색인이 깨졌다")
    for name in ("offers", "leftover", "parent"):
        monkeypatch.setattr(join, name, boom)
    monkeypatch.setattr(join_page.joinfile, "records", boom)
    assert head(two[0]) == "" == join_page.offers(TOKEN) and join_page.tails(two) == {} and join_page.borders(two[0]) == []
    assert join_page.rec_groups([apprec.load(rid)], TOKEN) == [([apprec.load(rid)], "")]
    assert "색인이 깨졌다" in capsys.readouterr().err


# ── 목록에서 고르기 ────────────────────────────────────────────────────────

def shown(page):
    """스크립트와 스타일을 걷은 목록이나 한 건 — 고르는 조각의 선택자 글자가 마크업으로 읽히지 않게."""
    return re.sub(r"<(style|script)\b.*?</\1>", " ", page, flags=re.S)


def picked_row(page, mid):
    """목록의 한 행 → `(고르는 재료 또는 None, 고르는 동안의 꼬리)`."""
    row = next(r for r in page.split('<div class="rp-2 mt-row"')[1:] if f'data-mid="{mid}"' in r)
    data = re.search(r"data-jp='([^']*)'", row)
    return json.loads(_html.unescape(data.group(1))) if data else None, said(re.search(r'<div class="rp-tail jp-t">(.*?)</div>', row, re.S).group(1))


def test_rows_carry_what_choosing_needs(two, joined):
    a, b = made("현장회의1", "1000", 52, "주간 운영 회의", day=BEFORE), made("", "", 31, "받아쓴 회의")
    page = shown(meetings.render_list_page(TOKEN))
    at = int(time.mktime(time.strptime(BEFORE + "1000", "%y%m%d%H%M")))
    assert picked_row(page, a) == ({"no": no(a), "at": at, "len": 52 * 60, "s": f"{EVE} 10:00", "e": f"{EVE} 10:52", "n": 1},
                                   f"확인 필요 · {no(a)} · {EVE} 10:00 · 52분")
    data, tail = picked_row(page, b)
    assert "s" not in data and data["len"] == 31 * 60 and tail == f"확인 필요 · {no(b)} · 시작 시각을 모른다 · 31분"
    data, tail = picked_row(page, joined)
    assert data["n"] == 2 and data["j"] == 1 and data["len"] == 82 * 60 and tail.startswith(f"확인 필요 · 녹음 2개 · {no(joined)} · ")
    assert not any(f'data-mid="{m}"' in page for m in two)           # 합쳐진 것은 목록에 없으니 고를 수도 없다


def test_days_near_today_are_said_as_words():
    now = time.mktime(time.strptime("2026-12-30 09:00", "%Y-%m-%d %H:%M"))
    word = lambda s: join_pick.when(time.mktime(time.strptime("2026-" + s, "%Y-%m-%d %H:%M")), True, 600, now)  # noqa: E731
    assert [word(s) for s in ("12-30 08:10", "12-29 23:50", "12-28 10:00")] == ["오늘 08:10 · 10분", "어제 23:50 · 10분", "12-28 10:00 · 10분"]
    assert join_pick.when(now, True, 0, now) == "오늘 09:00 · 길이 모름"


def test_two_kinds_of_rows_cannot_be_chosen(two):
    bare = made("장비점검", "0900", 20, "장비 점검 순서")
    os.remove(path(bare, "raw.txt"))
    a, b = send("팀회의7", "1002", 20), send("팀회의8", "1025", 15, got=False)
    apprec.group([a, b])
    waits = text(a)
    done = made("요건정리1", "1102", 20, "요건 정리")
    page = shown(meetings.render_list_page(TOKEN))
    assert picked_row(page, bare)[0] is None and picked_row(page, bare)[1].startswith("원문이 아직 없어 못 고른다 · ")
    assert picked_row(page, waits)[0] is None and picked_row(page, waits)[1].startswith("나머지를 기다리는 중이라 못 고른다 · ")
    assert picked_row(page, done)[0]


def test_a_meeting_does_not_lead_to_choosing_when_the_rest_cannot_be_chosen():
    """목록에서 못 고르는 것(나머지를 기다린다, 원문이 없다)만 남으면 회의록 한 건에도 합치기의 길이 서지 않는다."""
    bare = made("장비점검", "0900", 20, "장비 점검 순서")
    os.remove(path(bare, "raw.txt"))
    a, b = send("팀회의7", "1002", 20), send("팀회의8", "1025", 15, got=False)
    apprec.group([a, b])
    text(a)
    done = made("요건정리1", "1102", 20, "요건 정리")
    assert "#pick-" not in shown(meetings.render_detail_page(done, TOKEN)[1])
    made("분기계획1", "1500", 20, "분기 계획")
    assert "#pick-" in shown(meetings.render_detail_page(done, TOKEN)[1])


def test_choosing_needs_two_meetings(two):
    bar = lambda page: "data-jp-bar" in page  # noqa: E731
    page = shown(meetings.render_list_page(TOKEN))
    assert bar(page) and 'data-jp-do="mode"' in page and 'data-fab-pact="join-pick"' in page and page.count("data-jp-bar hidden") == 1
    assert f'data-max="{join.MAX_PARTS}" data-secs="{join.MAX_SECS}"' in page
    page = shown(meetings.render_list_page(TOKEN, upload=True))              # 업로드 폼을 편 목록에서는 고르지 않는다
    assert not bar(page) and "join-pick" not in page
    meetings.handle_delete(two[1])
    page = shown(meetings.render_list_page(TOKEN))
    assert not bar(page) and "join-pick" not in page and "data-jp=" not in page


def test_plus_menu_holds_both_ways_to_join(two):
    send("팀회의7", "1002", 20), send("팀회의8", "1025", 15, got=False)      # 카드의 「하나로 받기」와 고르기는 아이콘이 같다
    page = shown(meetings.render_list_page(TOKEN))
    assert [k for k in re.findall(r'data-fk="([^"]*)"', page) if k.startswith("join:")] == ["join:pick", "join:rec"]


def test_a_meeting_leads_to_the_list_with_itself_chosen(two, joined):
    other = made("분기계획1", "1500", 20, "분기 계획")
    for mid in (other, joined):
        page = shown(meetings.render_detail_page(mid, TOKEN)[1])
        assert page.count(f'href="/meetings?sort=date#pick-{mid}"') == 2          # 손질의 한 줄과 폰 ＋ 의 한 칸
        assert "다른 회의록과 합치기" in said(page[page.index('id="tools"'):])
    assert "#pick-" not in shown(meetings.render_detail_page(two[0], TOKEN)[1])             # 합쳐진 것
    meetings.handle_delete(other)
    assert "#pick-" not in shown(meetings.render_detail_page(joined, TOKEN)[1])             # 합칠 다른 회의록이 없다


def test_choosing_that_cannot_be_read_leaves_the_list(two, monkeypatch):
    monkeypatch.setattr(join, "start_of", lambda *a: 1 / 0)
    page = shown(meetings.render_list_page(TOKEN))
    assert "출고 화면 개편 범위" in said(page) and "data-jp-bar" not in page
    assert "join-pick" not in page


def test_uncovered_list_reloads_only_after_its_history_is_rewound():
    """폰에서 합치고 돌아온 목록 — 다 쓴 고르기가 제 기록 칸을 걷는 되감기가 도는 중의 다시 싣기를 취소한다. 드러난 사건에서 바로 받지 않고
    걷기가 끝난 뒤(`wdBack.after`)에 받는다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    js = pathlib.Path(join_page.__file__).with_name("web").joinpath("joinnav.js").read_text(encoding="utf-8")
    out = subprocess.run([node, "-e", """
var L={},log=[],late=null,window=globalThis;
var document={visibilityState:'visible',addEventListener:function(t,f){L[t]=f},querySelector:function(){return null}};
globalThis.document=document;globalThis.addEventListener=function(){};globalThis.location={hash:''};
Object.defineProperty(globalThis,'sessionStorage',{value:{getItem:function(){return String(Date.now()+1000)}}});
window.wdFresh={check:function(w){log.push('get '+w)}};
window.wdBack={after:function(f){log.push('wait');late=f}};
""" + js + """
L.visibilitychange();log.push('event');
setTimeout(function(){late();console.log(log.join())},20);
"""], capture_output=True, text=True, timeout=60)
    assert out.stdout.strip() == "event,wait,get tab", out.stderr[-400:]


# ── 리뷰 뒤 고침: 이음 줄이 서로를 가리지 않고 회의록을 한 번만 읽는다 ──────

def test_plus_cell_presses_one_group_and_leads_to_the_card_for_two():
    """폰 ＋ 의 「하나로 받기」 — 묶음이 둘 이상이면 이름이 칸에 안 들어가니 말없이 첫 묶음을 누르지 않고 카드로 데려간다."""
    send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    cell = lambda: re.findall(r'<(?:a|button)[^>]*class="fabact"[^>]*data-fk="join:rec"[^>]*>', meetings.render_list_page(TOKEN))  # noqa: E731
    one = cell()
    assert len(one) == 1 and 'data-fab-pact="join-rec"' in one[0]
    send("현장점검1", "0902", 20), send("현장점검2", "0925", 15)
    two_ = cell()
    assert len(two_) == 1 and two_[0].startswith("<a ") and "/meetings#rec\"" in two_[0] and "data-fab-pact" not in two_[0]


@pytest.mark.parametrize("state", ["queued", "text"])
def test_card_leaves_a_recording_left_out_of_a_finished_group_to_the_meeting(state):
    """끝난 묶음에서 빠진 녹음은 회의록 머리가 「글이 되면 합칠지 여기서 묻는다」고 했다 — 카드가 같은 것을 또 권하지 않는다."""
    mid, c, _ = _broken(state)
    assert "글이 되면 합칠지 여기서 묻는다" in said(head(mid))
    page = card()
    assert "하나로 받기" not in said(page) and "이어진 것 같다" not in said(page) and "팀회의3" in said(page)


def test_kept_apart_line_stands_beside_a_left_out_recording():
    mid, _, _ = _broken("failed", "repeat")
    keys = [f"{TODAY}_200000", f"{TODAY}_210000"]
    words = said(head(mid, keys))
    assert "셋째 녹음은 글로 못 옮겼다" in words and "따로 두었다 이 둘은 다시 권하지 않는다 되돌리기" in words


def test_refusal_texts_carry_no_backticks():
    src = pathlib.Path(join_page.__file__).read_text(encoding="utf-8")
    assert not [line for line in src.splitlines() if re.search(r'_stop\(.*`', line)]


@pytest.mark.parametrize("broken", ["_offer", "_left", "_held"])
def test_one_failing_line_leaves_the_way_back(two, joined, monkeypatch, capsys, broken):
    """권하는 줄이나 빠진 줄이 져도 「합치기 되돌리기」는 선다."""
    def boom(*a, **k):
        raise ValueError("못 읽는다")
    if broken == "_left":
        monkeypatch.setattr(join, "leftover", lambda *a: [{"rid": "x", "mid": ""}])
    monkeypatch.setattr(join_page, broken, boom)
    assert "합치기 되돌리기" in said(head(joined)) and "못 읽는다" in capsys.readouterr().err


def test_offer_stands_down_when_the_recording_is_gone_meanwhile(monkeypatch, capsys):
    a, _ = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35, got=False)
    mid = text(a)
    tidied(mid, "출고 화면")
    assert "이어진 것 같다" in said(head(mid))
    monkeypatch.setattr(apprec, "load", lambda rid: None)
    assert "이어진 것 같다" not in said(head(mid)) and "Traceback" not in capsys.readouterr().err


@pytest.mark.parametrize("where", ["wait_box", "shut"])
def test_detail_stands_when_the_waiting_box_or_the_shut_test_fails(monkeypatch, capsys, where):
    def boom(*a, **k):
        raise ValueError("못 읽는다")
    a, b = send("팀회의1", "1302", 47), send("팀회의2", "1356", 35)
    apprec.group([a, b])
    mid = text(a)
    monkeypatch.setattr(join, {"wait_box": "group_of", "shut": "closed"}[where], boom)
    if where == "wait_box":
        monkeypatch.setattr(join, "waiting", lambda m: True)
    page = said(_screen_of(mid))
    assert "원문 보기" in page and "못 읽는다" in capsys.readouterr().err
    if where == "wait_box":
        assert "나머지 녹음이 오면 하나로 정리한다" in page


def _screen_of(mid):
    code, page = meetings.render_detail_page(mid, TOKEN)
    assert code == 200
    return page


def test_one_page_opens_each_join_record_once_or_twice(two, joined, monkeypatch):
    """요청 하나가 합친 기록을 되풀이해 열지 않는다 — 목록, 회의록, 합친 회의록. 요청이 끝나면 다시 읽는다."""
    for i, (x, y) in enumerate((("0900", "0925"), ("1100", "1125"))):
        join.make([made(f"현장점검{i}-1", x, 20, "현장 점검"), made(f"현장점검{i}-2", y, 15, "현장 점검")])
    lone = made("외딴 회의", "2000", 10, "외딴 회의")
    seen, real = collections.Counter(), open

    def counting(p, *a, **k):
        if str(p).endswith("join.json"):
            seen[str(p)] += 1
        return real(p, *a, **k)
    monkeypatch.setattr(join_page.joinfile, "open", counting, raising=False)
    for draw in (lambda: meetings.render_list_page(TOKEN), lambda: _screen_of(lone), lambda: _screen_of(joined), lambda: _screen_of(two[0])):
        seen.clear()
        draw()
        assert seen and max(seen.values()) <= 2, sorted(seen.values(), reverse=True)[:5]
    seen.clear()
    assert join_page.joinfile.load(meetings.MEETINGS_DIR, joined) and join_page.joinfile.load(meetings.MEETINGS_DIR, joined)
    assert sum(seen.values()) == 2          # 요청 밖에서는 적어 두지 않는다


def test_pasted_text_never_had_sound():
    """붙여 넣은 글에는 소리가 있은 적이 없다 — 「지워졌다」고 말하지 않는다."""
    mids = [made("붙인글1", "", 0, "붙인 글"), made("붙인글2", "", 0, "붙인 글")]
    assert "소리가 지워진" not in said(confirm(*mids))


def test_a_refused_press_is_shown_and_never_sent_again():
    """확인 화면에서 거절된 답은 받은 화면을 그대로 보인다 — 사람 대신 다시 누르면 두 번째에 합쳐질 수 있다."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node 가 없다")
    js = pathlib.Path(join_page.__file__).with_name("web").joinpath("joinnav.js").read_text(encoding="utf-8")
    harness = """
var window=globalThis,log=[],CASE=process.argv[1];
function form(tag){var b={disabled:false,textContent:'이대로 합치기'};return {tag:tag,action:'https://h/meetings/join',
  querySelector:function(){return b},addEventListener:function(t,f){this.go=f},submit:function(){log.push('resubmit')}};}
var first=form('first'),second=form('second'),focus={focus:function(){log.push('focus')}};
var fresh={querySelector:function(q){return q.indexOf('form')===0?second:focus}};
var old={replaceWith:function(n){log.push(n===fresh?'shown':'?')}};
var document={addEventListener:function(){},documentElement:{classList:{add:function(){}}},
  querySelector:function(q){return q==='.jn-cf'?old:q.indexOf('form')===0?first:null}};
globalThis.document=document;globalThis.addEventListener=function(){};
globalThis.location={hash:'',replace:function(u){log.push('go '+u)}};
globalThis.FormData=function(){return [['token','T'],['m','a'],['m','b']]};
globalThis.DOMParser=function(){this.parseFromString=function(h){return {querySelector:function(q){return q==='.jn-cf'&&h!=='other'?fresh:null}}}};
function answer(ok,redirected,url,body){return Promise.resolve({ok:ok,redirected:redirected,url:url,text:function(){return Promise.resolve(body)}})}
globalThis.fetch=function(){return CASE==='down'?Promise.reject(new Error('x')):CASE==='made'?answer(true,true,'https://h/meetings/x',''):
  answer(false,false,'https://h/meetings/join',CASE==='refused'?'CF':'other')};
""" + js + """
var e={preventDefault:function(){},defaultPrevented:false};
first.go(e);
setTimeout(function(){log.push(second.go?'wired':'-');console.log(log.join('|'))},20);
"""
    got = {case: subprocess.run([node, "-e", harness, case], capture_output=True, text=True, timeout=60).stdout.strip()
           for case in ("refused", "other", "made", "down")}
    assert got == {"refused": "shown|focus|wired", "other": "go https://h/meetings/join?m=a&m=b|-",
                   "made": "go https://h/meetings/x#join|-", "down": "resubmit|-"}
