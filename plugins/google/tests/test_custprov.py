"""고객 화면의 메일과 다가오는 일정 제공자(이슈 #20796) — 메일 도구와 일정 캐시는 대역이다."""
import json
import subprocess
from datetime import datetime, timedelta
from email.utils import format_datetime

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import console  # noqa: E402,F401 — 켜진 플러그인의 표를 싣는다
import assist  # noqa: E402
import cache  # noqa: E402
import customer  # noqa: E402
import custprov  # noqa: E402
import draftbox  # noqa: E402
import plugin_registry  # noqa: E402
import premeet  # noqa: E402
import tracker  # noqa: E402

ME = "seo@example.com"
OURS = ME.split("@")[1].upper()          # 도메인은 대소문자를 가리지 않는다
NOW = "2026-12-29T09:00:00"


def _listing(*mails):
    """`gmail.py list --with-meta` 의 출력 — `(제목, 보낸이, 대화 id, 때)`."""
    out = []
    for n, (subject, frm, thread, at) in enumerate(mails):
        at = datetime.fromisoformat(at).astimezone()
        out.append(f"[UID:{n}] {format_datetime(at)}\n  From: {frm}\n  Subject: {subject}\n  Message-ID: <m{n}@example.com>\n"
                   f"  Unread: no\n  Internal-Date: {at.isoformat()}\n  Thread-Id: {thread}\n")
    return "\n".join(out) or "메일이 없습니다."


@pytest.fixture
def gmail(monkeypatch):
    """`got["mails"]` 를 목록으로 내는 대역. `got["asked"]` 는 `(검색식, 상한)`."""
    got = {"mails": [], "asked": [], "err": None}
    monkeypatch.setattr(draftbox, "available", lambda: True)
    monkeypatch.setattr(draftbox, "address", lambda: ME)

    def run(argv):
        got["asked"].append((argv[argv.index("--query") + 1], int(argv[argv.index("--limit") + 1])))
        if got["err"]:
            raise got["err"]
        return _listing(*got["mails"])
    monkeypatch.setattr(assist, "_run", run)
    monkeypatch.setattr(premeet, "_gmail", _GMAIL)
    return got


_GMAIL = premeet._gmail         # 다른 시험의 대역이 남지 않게


def test_fetch_rows_and_search(gmail):
    gmail["mails"] = [("가온 단말 목록", "배 과장 <bae@vendor.test>", "a", "2026-12-26T09:00:00"),
                      ("RE: 가온 단말 목록", f"서지안 <{ME.upper()}>", "a", "2026-12-27T09:00:00"),
                      ("회신: 가온 단말 목록", "배 과장 <bae@vendor.test>", "a", "2026-12-28T16:20:00"),
                      ("가온 방문 안내", f"서지안 <{ME}>", "b", "2026-12-28T10:00:00"),
                      ("가온·마루 합동 시연", f"동료 <peer@{OURS}>", "c", "2026-12-28T09:00:00"),
                      ("초대: 가온 점검", "배 과장 <bae@vendor.test>", "d", "2026-12-28T11:00:00"),
                      ("전달: [회의록] 가온 통화", "배 과장 <bae@vendor.test>", "e", "2026-12-28T12:00:00")]
    got = custprov.fetch(["가온물산", '가"온'], 90, 300)
    assert gmail["asked"] == [('subject:("가온물산" OR "가 온") newer_than:90d -in:drafts', 300)]
    assert got["full"] is False
    assert got["rows"] == [
        {"key": "a", "title": "가온 단말 목록", "who": "배 과장", "addr": "bae@vendor.test", "mine": False, "auto": False, "own": False,
         "at": "2026-12-28T16:20:00", "n": 3, "url": assist.gmail_link("<m2@example.com>")},
        {"key": "b", "title": "가온 방문 안내", "who": "서지안", "addr": ME, "mine": True, "auto": False, "own": True,
         "at": "2026-12-28T10:00:00", "n": 1, "url": assist.gmail_link("<m3@example.com>")},
        {"key": "c", "title": "가온·마루 합동 시연", "who": "동료", "addr": f"peer@{OURS}", "mine": False, "auto": False, "own": True,
         "at": "2026-12-28T09:00:00", "n": 1, "url": assist.gmail_link("<m4@example.com>")}]


@pytest.mark.parametrize("addr,auto", [("no-reply@a.test", True), ("NoReply@a.test", True), ("donotreply@a.test", True),
                                       ("notification@a.test", True), ("notifications@a.test", True), ("mailer-daemon@a.test", True),
                                       ("drive-shares-noreply@a.test", True), ("noreply+x7@a.test", True),
                                       ("do-not-reply@a.test", True), ("do_not.reply@a.test", True), ("no_reply@a.test", True),
                                       ("no.reply@a.test", True), ("reno.reply@a.test", False),
                                       ("reply@a.test", False), ("kim.noreplyman@a.test", False), ("bae@noreply.test", False)])
def test_auto_address(gmail, addr, auto):
    gmail["mails"] = [("가온 알림", addr, "a", "2026-12-28T16:20:00")]
    (row,) = custprov.fetch(["가온"], 30, 300)["rows"]
    assert (row["auto"], row["who"], row["addr"]) == (auto, addr, addr)


def test_full_counts_messages_not_conversations(gmail):
    gmail["mails"] = [("가온 건", "bae@vendor.test", "a", f"2026-12-2{d}T09:00:00") for d in range(3)]
    assert custprov.fetch(["가온"], 30, 3)["full"] is True
    assert custprov.fetch(["가온"], 30, 4)["full"] is False


def test_provider_does_not_read_the_name_table(gmail, monkeypatch):
    monkeypatch.setattr(customer, "book", lambda conn: pytest.fail("제공자는 고객을 가리지 않는다"))
    gmail["mails"] = [("상관없는 제목", "bae@vendor.test", "a", "2026-12-28T16:20:00")]
    assert len(custprov.fetch(["가온"], 30, 300)["rows"]) == 1


@pytest.mark.parametrize("err,shown", [
    (subprocess.TimeoutExpired(["gmail.py", "가온"], 20), f"Gmail 이 {assist.TIMEOUT}초 안에 답하지 않았다"),
    (RuntimeError("구글 로그인이 풀렸다"), "구글 로그인이 풀렸다"),
    (RuntimeError("KeyError: 'email'"), premeet.MAIL_BROKE),
    (RuntimeError("검색을 못 했다: subject:(\"가온\")"), premeet.MAIL_BROKE),
    (OSError("가온 경로"), premeet.MAIL_BROKE)])
def test_failure_is_one_line_without_names(gmail, err, shown):
    gmail["err"] = err
    with pytest.raises(RuntimeError) as e:
        custprov.fetch(["가온"], 30, 300)
    assert type(e.value) is RuntimeError and str(e.value) == shown


def test_available_follows_mail_setup(monkeypatch):
    for on in (True, False):
        monkeypatch.setattr(draftbox, "available", lambda on=on: on)
        assert custprov.available() is on


# ── 다가오는 일정 ──────────────────────────────────────────────────────

@pytest.fixture
def conn(monkeypatch):
    c = tracker.connect()
    customer.save(c, 0, "가온물산", ["가온"])
    customer.save(c, 0, "마루운수", ["마루"])
    monkeypatch.setattr(tracker, "_now", lambda: NOW)
    yield c
    c.close()


@pytest.fixture(autouse=True)
def calendar(monkeypatch):
    """비서의 일정 캐시 대역 — `put(<받은 때>, 일정…)`."""
    got = {}

    def put(at, *events):
        got.update(at=datetime.fromisoformat(at), rows=list(events))

    def load(name, ttl):
        assert (name, ttl) == (assist.CAL3_FRAG, float("inf"))
        return (got["rows"], int((datetime.fromisoformat(tracker._now()) - got["at"]).total_seconds())) if got else None
    monkeypatch.setattr(cache, "load", load)
    return put


def _cid(conn, name="가온물산"):
    return next(c["id"] for c in customer.book(conn).all() if c["name"] == name)


def _row(conn, eid, title, start, until, allday=0, place="", seen="2026-12-28T00:00:00"):
    with conn:
        conn.execute("INSERT INTO premeet(event_id, title, start, until, allday, place, seen) VALUES(?,?,?,?,?,?,?)",
                     (eid, title, start, until, allday, place, seen))


def _ev(eid, title, when, place=""):
    return {"id": eid, "title": title, "when": when, "place": place}


def test_next_event_from_both_places(conn, calendar):
    cid = _cid(conn)
    assert custprov.event.next(cid, conn) is None
    _row(conn, "over", "가온 지난 회의", "2026-12-29T07:00:00", "2026-12-29T08:00:00")
    _row(conn, "other", "마루 점검", "2026-12-29T10:00:00", "2026-12-29T11:00:00")
    _row(conn, "later", "가온 정기 점검", "2027-01-05T10:00:00", "2027-01-05T11:00:00", place="본관")
    assert custprov.event.next(cid, conn) == {
        "id": "later", "title": "가온 정기 점검", "start": "2027-01-05T10:00:00", "until": "2027-01-05T11:00:00",
        "allday": False, "place": "본관", "url": premeet.url_of("later")}
    calendar("2026-12-29T08:50:00", _ev("soon", "가온 납품 회의", "2026-12-30 14:00 ~ 15:00", "3층"),
             _ev("x", "마루 통화", "2026-12-29 09:30 ~ 10:00"), _ev("", "가온 이름 없는 줄", "2026-12-29 09:30 ~ 10:00"),
             _ev("bad", "가온 깨진 때", "모름"))
    got = custprov.event.next(cid, conn)
    assert (got["id"], got["start"], got["place"], got["url"]) == ("soon", "2026-12-30T14:00:00", "3층", premeet.url_of("soon"))


def test_next_event_still_running_and_all_day(conn, calendar):
    calendar("2026-12-29T08:50:00", _ev("day", "가온 현장 지원", "2026-12-29 (종일)"))
    got = custprov.event.next(_cid(conn), conn)
    assert (got["id"], got["allday"], got["until"]) == ("day", True, "2026-12-30T00:00:00")


@pytest.mark.parametrize("seen,cached_at,start", [("2026-12-28T00:00:00", "2026-12-29T08:50:00", "2027-01-08T10:00:00"),
                                                  ("2026-12-29T08:55:00", "2026-12-29T08:50:00", "2027-01-05T10:00:00")])
def test_next_event_newer_value_wins(conn, calendar, seen, cached_at, start):
    _row(conn, "ev", "가온 정기 점검", "2027-01-05T10:00:00", "2027-01-05T11:00:00", seen=seen)
    calendar(cached_at, _ev("ev", "가온 정기 점검", "2027-01-08 10:00 ~ 11:00"))
    assert custprov.event.next(_cid(conn), conn)["start"] == start


def test_next_event_follows_fixes(conn, calendar):
    _row(conn, "ev", "가온 정기 점검", "2027-01-05T10:00:00", "2027-01-05T11:00:00")
    with conn:
        conn.execute("INSERT INTO customer_fix(kind, key, customer_id, at) VALUES('event', ?, ?, ?)",
                     (customer.event_key("ev"), _cid(conn, "마루운수"), NOW))
    assert custprov.event.next(_cid(conn), conn) is None
    assert custprov.event.next(_cid(conn, "마루운수"), conn)["id"] == "ev"


# 받은 때 12-29 08:50 인 캐시는 12-29 부터 사흘(12-31 까지)을 담는다
@pytest.mark.parametrize("start,seen,more,left", [
    ("2026-12-30T14:00:00", "2026-12-28T00:00:00", 0, "later"),     # 창 안에서 사라졌다 — 지웠거나 밖으로 옮겼다
    ("2026-12-31T23:00:00", "2026-12-28T00:00:00", 0, "later"),     # 창의 마지막 날
    ("2027-01-01T00:00:00", "2026-12-28T00:00:00", 0, "gone"),      # 창 밖은 캐시가 말할 수 없다
    ("2026-12-28T09:00:00", "2026-12-28T00:00:00", 0, "gone"),      # 받기 전 날에 시작해 아직 안 끝난 것
    ("2026-12-30T14:00:00", "2026-12-29T08:55:00", 0, "gone"),      # 캐시가 적어 둔 것보다 옛 것
    ("2026-12-30T14:00:00", "2026-12-28T00:00:00", 29, "later"),
    ("2026-12-30T14:00:00", "2026-12-28T00:00:00", 30, "gone")])    # 상한까지 찬 목록은 잘렸을 수 있다
def test_next_event_drops_what_left_the_calendar(conn, calendar, start, seen, more, left):
    _row(conn, "gone", "가온 점검", start, "2027-01-02T00:00:00", seen=seen)
    _row(conn, "later", "가온 정기 점검", "2027-01-05T10:00:00", "2027-01-05T11:00:00")
    calendar("2026-12-29T08:50:00", *[_ev(f"e{n}", "다른 일", "2026-12-29 09:30 ~ 10:00") for n in range(more)])
    assert custprov.event.next(_cid(conn), conn)["id"] == left


def test_calendar_cache_is_fetched_with_the_same_window(monkeypatch):
    asked = []
    monkeypatch.setattr(assist, "_run", lambda argv: asked.append(argv) or "")
    assist.fetch_calendar()
    assert asked[0][-5:] == ["--days", str(assist.CAL3_DAYS), "--limit", str(assist.CAL3_LIMIT), "--with-id"]
    assert (assist.CAL3_DAYS, assist.CAL3_LIMIT) == (3, 30)


def test_slots_registered():
    reg = ghelpers.register()
    assert reg.providers["customer_mail"] is not None and reg.providers["customer_event"] is not None
