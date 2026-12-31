"""이 일 지켜보기(이슈 #20791) — 이슈 화면. 단추와 칸과 줄, `POST·GET /issues/<번호>/watch`, 대화 면 ⋮ 메뉴의 줄."""
import datetime as dt
import json
import re

import pytest

import applink
import console
import issues
import livewatch
import livewatch_view as lv
import notify
import talkview
import tracker
import ui
from helpers import LiveConsole
from test_apppush import _phone
from test_livewatch_facts import conn, issue, iso, merge, world  # noqa: F401 — 고정구

NOW = dt.datetime.now().replace(microsecond=0)
TOK = "tok"


@pytest.fixture(autouse=True)
def fresh(conn, monkeypatch):  # noqa: F811
    monkeypatch.setattr(console, "_read_token", lambda: TOK)
    livewatch._DOWN.clear()
    yield
    livewatch._DOWN.clear()


@pytest.fixture
def phone(conn, monkeypatch):  # noqa: F811
    """알림이 가는 폰 하나."""
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: ["app"])
    return _phone(conn, "https://team.example", "p1")[0]


def post(iid, form, src="web"):
    """콘솔이 요청마다 심는 출처까지 — `web` 이면 사람이 화면에서 눌렀다."""
    tracker.set_src(src, "POST /issues/1/watch")
    try:
        return issues.handle_watch(iid, form)
    finally:
        tracker.clear_src()


def act(iid, what, **more):
    """화면의 fetch 와 같은 꼴 → (코드, 답)."""
    code, body, loc = post(iid, {"act": [what], "fmt": ["json"], **{k: [v] for k, v in more.items()}})
    assert loc == ""
    return code, json.loads(body)


def on(conn):  # noqa: F811
    r = livewatch.current(conn)
    return r and r["issue_id"]


# ── 켜고 끄고 되돌리기 ─────────────────────────────────────────────────

def test_on_off_undo(conn, phone):  # noqa: F811
    a = issue(conn)
    code, j = act(a, "on")
    assert (code, j["ok"], j["on"], j["undo"], j["swapped"], j["said"]) == (200, True, True, True, 0, "이 일을 지켜본다")
    assert on(conn) == a and "폰에 세우는 중" in j["line"]
    assert act(a, "on")[1]["undo"] is False                 # 이미 켜져 있었다 — 되돌리면 앞의 것을 끈다
    code, j = act(a, "off")
    assert (code, j["on"], j["undo"], j["line"], j["said"]) == (200, False, True, "", "그만 지켜본다")
    assert on(conn) is None
    code, j = act(a, "undo")
    assert (code, j["on"], j["undo"], j["said"]) == (200, True, False, "되돌렸다")
    assert on(conn) == a
    code, j = act(a, "undo")
    assert code == 409 and j["ok"] is False and "되돌리지 못했다" in j["said"] and j["on"] is True


def test_off_when_not_on_offers_no_undo(conn, phone):  # noqa: F811
    a = issue(conn)
    code, j = act(a, "off")
    assert (code, j["on"], j["undo"]) == (200, False, False)


def test_swap_says_which_and_undo_brings_it_back(conn, phone):  # noqa: F811
    a, b = issue(conn), issue(conn)
    act(a, "on")
    code, j = act(b, "on")
    assert (code, j["swapped"], j["said"]) == (200, a, f"#{a} 대신 이 일을 지켜본다")
    code, j = act(b, "undo")
    assert (code, j["on"], j["said"]) == (200, False, f"되돌렸다 · #{a} 지켜보는 중")
    assert on(conn) == a


def test_unknown_act_and_missing_issue(conn, phone):  # noqa: F811
    a = issue(conn)
    assert act(a, "more")[0] == 400 and act(999999, "on")[0] == 404
    assert on(conn) is None


def test_form_without_script_goes_back(conn, phone):  # noqa: F811
    a = issue(conn)
    code, body, loc = post(a, {"act": ["on"], "back": ["/issues"]})
    assert (code, body) == (200, "") and loc.startswith(f"/issues/{a}") and on(conn) == a


# ── 못 켜는 때 ─────────────────────────────────────────────────────────

def test_watch_without_phone_refused(conn, monkeypatch):  # noqa: F811
    a = issue(conn)
    code, j = act(a, "on")
    assert code == 409 and j["ok"] is False and on(conn) is None
    assert j["why"] == {"head": "이은 폰이 없다",
                        "text": "단계를 세울 폰이 아직 없다. 폰에 관제소 앱을 받아 이으면 여기서 바로 누를 수 있다.",
                        "go": "폰 잇기", "href": "/settings#sec-app"}
    code, body, loc = post(a, {"act": ["on"]})      # 스크립트가 없을 때
    assert code == 409 and loc == "" and "이은 폰이 없다" in body and 'href="/settings#sec-app"' in body


def test_watch_when_push_does_not_go_refused(conn, phone, monkeypatch):  # noqa: F811
    a = issue(conn)
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: ["discord"])
    code, j = act(a, "on")
    assert code == 409 and j["why"]["head"] == "알림을 폰으로 보내지 않는다" and on(conn) is None
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: ["app"])
    conn.execute("UPDATE app_phone SET permit='', addr=''")
    conn.commit()
    assert act(a, "on")[1]["why"]["head"] == "알림을 폰으로 보내지 않는다"


def test_line_says_so_when_the_app_sink_is_removed_later(conn, phone, monkeypatch):  # noqa: F811
    a = issue(conn)
    act(a, "on")
    monkeypatch.setattr(notify, "enabled_sinks", lambda env=None, conn=None: ["discord"])
    line = livewatch.page_line(conn, a, dt.datetime.now())
    assert (line.tone, line.state, line.go) == ("warn", "off", ("폰 앱 설정", "/settings#sec-app")) and "보내지 않아" in line.text


def test_unwatchable_issues_refused(conn, phone):  # noqa: F811
    never, shut, field = issue(conn, sess=None), issue(conn, state="done", done=5), issue(conn)
    conn.execute("UPDATE issue SET tags='기술지원' WHERE id=?", (field,))
    landed = issue(conn)                       # 착지했고 남은 일이 없다
    merge(conn, landed, "merged", 5)
    conn.commit()
    for iid in (never, shut, field, landed):
        assert livewatch.offered(conn, iid) is False
        code, j = act(iid, "on")
        assert code == 409 and "지켜볼" in j["said"], iid
    assert on(conn) is None


def test_offered(conn):  # noqa: F811
    fresh_, going, closing = issue(conn), issue(conn), issue(conn, state="done", done=5)
    merge(conn, going, "waiting", 5)
    merge(conn, closing, "waiting", 5)         # 닫혔지만 머지가 아직 안 끝났다
    assert [livewatch.offered(conn, i) for i in (fresh_, going, closing)] == [True] * 3


def test_route_needs_token(conn, phone):  # noqa: F811
    a = issue(conn)
    with LiveConsole() as c:
        got = c.post(f"/issues/{a}/watch", {"act": "on", "fmt": "json"}, token="아님")
        assert got[0] == 403 and on(conn) is None
        got = c.post(f"/issues/{a}/watch", {"act": "on", "fmt": "json"}, token=TOK)
        assert got[0] == 200 and on(conn) == a
        code, body = c.get(f"/issues/{a}/watch")
        assert code == 200 and json.loads(body)["on"] is True
        assert c.get("/issues/999999/watch")[0] == 404
    assert "watch" in console.ISSUE_FORM_ACTIONS and console.parse_issue_path(f"/issues/{a}/watch") == (a, "watch")


@pytest.mark.parametrize("cli", [{"X-Watchdog-Caller": "session"}, {"X-Watchdog-Src": "cli:issue-log", "X-Watchdog-Session": "abcd1234"}])
def test_only_a_person_turns_it_on(conn, phone, cli):  # noqa: F811
    """켜기와 되돌리기는 사람 손만이다 — 세션과 명령이 사람의 지켜보기를 밀어내면 안 된다. 끄기는 해가 없어 막지 않는다."""
    a, b = issue(conn), issue(conn)
    act(a, "on")
    head = {"Content-Type": "application/x-www-form-urlencoded", "X-Watchdog-Token": TOK, **cli}
    with LiveConsole() as c:
        def told(iid, what):
            got = c.request("POST", f"/issues/{iid}/watch", head, f"act={what}&fmt=json&token={TOK}".encode())
            return got[0], got[-1] if isinstance(got[-1], str) else got[-1].decode()
        code, body = told(b, "on")
        assert code == 403 and on(conn) == a and "사람이 화면에서" in body and json.loads(body)["on"] is False
        assert told(a, "off")[0] == 200 and on(conn) is None
        assert told(a, "undo")[0] == 403 and on(conn) is None
    code, html, loc = post(b, {"act": ["on"]}, src="cli")
    assert code == 403 and loc == "" and "사람이 화면에서" in html and on(conn) is None


# ── 켜짐 줄 ────────────────────────────────────────────────────────────

def start(conn, iid, *, sec=0, until=None):  # noqa: F811
    """`sec` 초 전에 켰다."""
    wid = livewatch.start(conn, iid, NOW)["id"]
    at = NOW - dt.timedelta(seconds=sec)
    conn.execute("UPDATE live_watch SET began=?, until=?, sent_at=? WHERE id=?",
                 (iso(at), iso(until or at + dt.timedelta(hours=12)), iso(at), wid))
    conn.commit()
    return wid


def got(conn, pid, at):  # noqa: F811
    applink._mark(conn, pid, "got", iso(at))
    conn.commit()


def sent(conn, pid, at):  # noqa: F811
    applink._mark(conn, pid, applink.SENT_MARK, iso(at))
    conn.commit()


def drawn(conn, pid, wid, *, bar=1, blocked=0):  # noqa: F811
    conn.execute("INSERT OR REPLACE INTO live_drawn(phone_id, watch_id, at, bar, blocked) VALUES(?,?,?,?,?)", (pid, wid, iso(NOW), bar, blocked))
    conn.commit()


DAY = dt.datetime.combine(NOW.date(), dt.time(9, 0))


def line(conn, iid, now=NOW):  # noqa: F811
    """(색, 글, 링크) — 형편(`state`)은 test_next_follows_the_state 가 잰다."""
    got = livewatch.page_line(conn, iid, now)
    return got and tuple(got[:3])


def test_line_none_when_off(conn, phone):  # noqa: F811
    assert line(conn, issue(conn)) is None


def test_line_rising_then_late(conn, phone):  # noqa: F811
    a = issue(conn)
    start(conn, a, sec=5)
    assert line(conn, a) == ("on", "폰에 세우는 중", None)
    got(conn, phone, NOW - dt.timedelta(minutes=10))        # 켜기 전에 받은 다른 알림이다
    assert line(conn, a)[1] == "폰에 세우는 중"
    assert line(conn, a, NOW + dt.timedelta(seconds=60)) == ("warn", "폰에 아직 안 섰다 · 폰이 인터넷에 닿으면 선다", None)


@pytest.mark.parametrize("days,word", [(0, "오늘"), (1, "내일")])
def test_line_up_says_until(conn, phone, days, word):  # noqa: F811
    a = issue(conn)
    wid = start(conn, a, sec=3600, until=DAY + dt.timedelta(days=days, hours=11, minutes=49))
    drawn(conn, phone, wid)
    assert line(conn, a) == ("on", f"폰에서 지켜보는 중 · {word} 20:49까지", None)


def test_line_plain_note_is_not_a_fault(conn, phone):  # noqa: F811
    """막대를 못 세우는 폰은 말하지 않는다 — 보통 알림으로 서는 것이 정상이다."""
    a = issue(conn)
    drawn(conn, phone, start(conn, a, sec=3600), bar=0)
    assert line(conn, a)[1].startswith("폰에서 지켜보는 중") and "옛 판" not in line(conn, a)[1]


LATE = ("warn", "폰에 아직 안 섰다 · 폰이 인터넷에 닿으면 선다", None)
OLD = ("on", "폰에서 지켜보는 중 · 오늘 20:49까지. 앱이 옛 판이라 단계 막대는 없다", ("앱 새로 받기", "/settings#sec-app"))


@pytest.mark.parametrize("mark", [got, sent])
def test_line_old_app(conn, phone, mark):  # noqa: F811
    """옛 앱은 그렸다는 말을 모르고, 받았다는 말도 앱을 열 때나 한다 — 서버가 글을 받았으면 선 것으로 친다."""
    a = issue(conn)
    start(conn, a, sec=120, until=DAY + dt.timedelta(hours=11, minutes=49))
    mark(conn, phone, NOW - dt.timedelta(seconds=100))
    assert line(conn, a) == OLD


def test_line_new_app_that_is_offline_is_late(conn, phone):  # noqa: F811
    """막대를 그려 본 폰은 새 앱이다 — 서버가 받았어도 그렸다는 말이 없으면 아직 안 섰다."""
    a = issue(conn)
    start(conn, a, sec=120)
    drawn(conn, phone, 0)                                   # 지난 지켜보기의 보고
    sent(conn, phone, NOW - dt.timedelta(seconds=100))
    assert line(conn, a) == LATE
    got(conn, phone, NOW - dt.timedelta(seconds=100))       # 다른 알림을 받았을 뿐이다
    assert line(conn, a) == LATE


def test_line_brand_new_phone(conn, phone):  # noqa: F811
    """처음 지켜보는 폰은 1분까지 「세우는 중」이고, 그리면 섰다고 말한다."""
    a = issue(conn)
    wid = start(conn, a, sec=5)
    sent(conn, phone, NOW - dt.timedelta(seconds=4))
    assert line(conn, a)[1] == "폰에 세우는 중"
    drawn(conn, phone, wid)
    assert line(conn, a, NOW + dt.timedelta(minutes=5))[1].startswith("폰에서 지켜보는 중") and "옛 판" not in line(conn, a)[1]


def test_line_after_the_old_app_is_updated(conn, phone):  # noqa: F811
    a = issue(conn)
    wid = start(conn, a, sec=600, until=DAY + dt.timedelta(hours=11, minutes=49))
    sent(conn, phone, NOW - dt.timedelta(seconds=500))
    assert line(conn, a) == OLD
    drawn(conn, phone, wid)                                 # 새 앱이 다시 받아 그렸다
    assert line(conn, a) == ("on", "폰에서 지켜보는 중 · 오늘 20:49까지", None)
    wid = start(conn, issue(conn, "다음 일"), sec=120)
    b = conn.execute("SELECT issue_id FROM live_watch WHERE id=?", (wid,)).fetchone()[0]
    sent(conn, phone, NOW)
    assert line(conn, b) == LATE                            # 이제 새 앱이라 안 그렸으면 안 섰다


def test_line_without_the_server_taking_it_is_late(conn, phone):  # noqa: F811
    """켜기 전에 간 다른 알림이나, 이 지켜보기의 글이 아직 안 나간 것은 선 것이 아니다."""
    a = issue(conn)
    wid = start(conn, a, sec=120)
    sent(conn, phone, NOW - dt.timedelta(seconds=300))
    assert line(conn, a) == LATE
    sent(conn, phone, NOW)
    conn.execute("UPDATE live_watch SET sent_at='' WHERE id=?", (wid,))
    assert line(conn, a) == LATE


def test_line_old_phone_beats_an_offline_new_one(conn, phone):  # noqa: F811
    a = issue(conn)
    two = _phone(conn, "https://team.example", "p2")[0]
    start(conn, a, sec=120, until=DAY + dt.timedelta(hours=11, minutes=49))
    drawn(conn, two, 0)
    for p in (phone, two):
        sent(conn, p, NOW)
    assert line(conn, a) == OLD


def test_line_waits_before_calling_the_app_old(conn, phone):  # noqa: F811
    """받았다는 말이 그렸다는 말보다 먼저 온다 — 그 틈에 옛 판이라고 하지 않는다."""
    a = issue(conn)
    start(conn, a, sec=5)
    got(conn, phone, NOW - dt.timedelta(seconds=4))
    assert "옛 판" not in line(conn, a)[1] and line(conn, a)[1].startswith("폰에서 지켜보는 중")
    conn.execute("UPDATE live_watch SET began=?", (iso(NOW - dt.timedelta(hours=2)),))
    got(conn, phone, NOW - dt.timedelta(seconds=2))         # 두 시간 만에 인터넷에 닿았다
    assert "옛 판" not in line(conn, a)[1]


def test_line_blocked(conn, phone):  # noqa: F811
    a = issue(conn)
    drawn(conn, phone, start(conn, a, sec=30), bar=0, blocked=1)
    got(conn, phone, NOW)
    assert line(conn, a) == ("warn", "폰이 알림을 막아 두었다 · 폰 설정에서 「지켜보는 일」 알림을 켜면 선다", None)


def test_line_one_good_phone_is_enough(conn, phone):  # noqa: F811
    a = issue(conn)
    two = _phone(conn, "https://team.example", "p2")[0]
    wid = start(conn, a, sec=3600)
    drawn(conn, phone, wid, blocked=1)
    drawn(conn, two, wid)
    assert line(conn, a)[0] == "on" and "지켜보는 중" in line(conn, a)[1]
    applink.off(conn, two)                               # 끊은 폰의 보고는 세지 않는다
    assert "막아 두었다" in line(conn, a)[1]


def test_next_follows_the_state(conn, phone):  # noqa: F811
    """다시 묻는 간격 — 폰에 세우는 중만 3초이고 나머지는 60초다. 안 서는 폰을 하루 내내 3초마다 묻지 않는다."""
    def now_at(iid, now=NOW):
        got = livewatch.page_line(conn, iid, now)
        return (got and got.state), lv._next(got)
    a = issue(conn)
    assert now_at(a) == (None, 0)
    wid = start(conn, a, sec=5)
    assert now_at(a) == ("rising", 3)
    assert now_at(a, NOW + dt.timedelta(seconds=60)) == ("late", 60)
    drawn(conn, phone, wid, blocked=1)
    assert now_at(a) == ("blocked", 60)
    drawn(conn, phone, wid)
    assert now_at(a) == ("up", 60)
    conn.execute("DELETE FROM live_drawn")
    conn.execute("UPDATE live_watch SET began=? WHERE id=?", (iso(NOW - dt.timedelta(minutes=5)), wid))
    got(conn, phone, NOW - dt.timedelta(minutes=4))
    assert now_at(a) == ("old", 60)


# ── 이슈 화면 ──────────────────────────────────────────────────────────

def page(iid):
    code, html = issues.render_issue_detail("T", iid)
    assert code == 200
    return html


def button(html):
    m = re.search(r'<button [^>]*data-pact="id-watch"[^>]*>', html)
    return m and m.group(0)


def test_page_has_button_cell_and_line(conn, phone):  # noqa: F811
    a = issue(conn)
    html = page(a)
    b = button(html)
    assert 'aria-label="이 일 지켜보기"' in b and 'aria-pressed="false"' in b and "data-pc" in b and 'title="이 일 지켜보기 — 단계를 폰 잠금 화면에 세운다"' in b
    assert html.index('data-pact="id-pin"') < html.index('data-pact="id-watch"') < html.index('id="imore"')
    assert re.search(r'<form action="/issues/%d/watch" method="post"[^>]*>.*?name="act" value="on"' % a, html, re.S)
    assert re.search(r'data-fab-pact="id-watch"[^>]*aria-pressed="false"', html)
    act(a, "on")
    html = page(a)
    b = button(html)
    assert 'aria-label="이 일 지켜보기"' in b and 'aria-pressed="true"' in b and 'title="그만 지켜보기 — 폰에 세운 알림을 내린다"' in b
    box = html[html.index('data-rk-part="watch"'):]
    assert "폰에 세우는 중" in box[:600] and html.index('data-rk-part="tail"') < html.index('data-rk-part="watch"') < html.index('data-rk-part="line"')
    assert ">그만 지켜보기</span>" in html


def test_page_without_the_button(conn, phone):  # noqa: F811
    for iid in (issue(conn, sess=None), issue(conn, state="done", done=5)):
        html = page(iid)
        assert button(html) is None and 'data-rk-part="watch"' not in html and "id-watch" not in re.sub(r"<script>.*?</script>", "", html, flags=re.S)


def test_page_shows_the_button_even_without_phone(conn):  # noqa: F811
    assert button(page(issue(conn)))


def test_cells_never_overflow():
    import itertools
    for pinned, done, close, cu, go, watch in itertools.product((False, True), (False, True), (False, True), (False, True),
                                                                (None, ("답하기", "call_split")), (None, False, True)):
        acts = issues.detail_acts(1, pinned=pinned, go=go, done=done, close=close, cu=cu, watch=watch)
        ui._check_acts(acts)
        keys = [a[0] for a in acts]
        assert set(keys) >= {"talk", "pin", "edit", "more", "set"}
        rest = 5 + bool(go) + done + close
        assert ("watch" in keys) == (watch is not None and rest < 8)
        assert ("cu" in keys) == (cu and rest + ("watch" in keys) < 8)
        if "watch" in keys:
            assert keys[-1] == "watch" and acts[-1][1] == ("그만 지켜보기" if watch else "이 일 지켜보기")


def test_more_row_takes_over_when_the_cell_steps_back():
    assert " hidden" in lv.more_row(7, "T", on=False, seated=True, back="/issues").split(">")[0]
    row = lv.more_row(7, "T", on=True, seated=False, back="/issues")
    assert " hidden" not in row.split(">")[0] and "그만 지켜보기" in row and 'name="act" value="off"' in row


# ── 대화 면 ⋮ 메뉴 ─────────────────────────────────────────────────────

def test_talk_menu_row_sits_under_pin(conn, phone):  # noqa: F811
    a, never = issue(conn), issue(conn, sess=None)
    html = talkview.render_page("T", a, agents={}, registry=[])[1]
    menu = html[html.index('id="tk-menu"'):]
    assert menu.index('data-act="pin"') < menu.index('data-act="watch"') < menu.index("data-resv")
    row = re.search(r'<button [^>]*data-act="watch"[^>]*>.*?</button>', menu, re.S).group(0)
    assert 'role="menuitemcheckbox"' in row and 'aria-checked="false"' in row and "이 일 지켜보기" in row
    act(a, "on")
    html = talkview.render_page("T", a, agents={}, registry=[])[1]
    row = re.search(r'<button [^>]*data-act="watch"[^>]*>.*?</button>', html, re.S).group(0)
    assert 'aria-checked="true"' in row and "그만 지켜보기" in row
    assert 'data-act="watch"' not in re.sub(r"<script>.*?</script>", "", talkview.render_page("T", never, agents={}, registry=[])[1], flags=re.S)


# ── 지어 둔 화면 ───────────────────────────────────────────────────────

def test_prebuilt_page_is_dropped_when_the_watch_changes(conn, phone):  # noqa: F811
    a, b = issue(conn), issue(conn)
    was, other = console._pb_own(a), console._pb_own(b)
    wid = livewatch.start(conn, a, NOW)["id"]
    now = console._pb_own(a)
    assert was and now != was and console._pb_own(b) == other
    drawn(conn, phone, wid)
    up = console._pb_own(a)
    assert up != now
    livewatch.stop(conn, wid=wid, why="phone", now=NOW)
    assert console._pb_own(a) != up


def test_prebuilt_page_does_not_outlive_the_day(conn, phone):  # noqa: F811
    """켜 둔 동안은 날짜도 지문이다 — 자정 앞에 지은 쪽은 「내일 06:20까지」라고 말한다."""
    a, b = issue(conn), issue(conn)
    livewatch.start(conn, a, NOW)
    q = next(q for q in console._PB_OWN_SQL if "FROM live_watch WHERE" in q)
    assert [r[4] for r in console._pb_rows(conn, q, a)] == [dt.date.today().isoformat()] and console._pb_rows(conn, q, b) == []
    livewatch.stop(conn, iid=a, why="page", now=NOW)
    assert len(console._pb_rows(conn, q, a)[0]) == 5 and console._pb_rows(conn, q, a)[0][4] is None      # 끈 뒤에는 날이 바뀌어도 그대로다
