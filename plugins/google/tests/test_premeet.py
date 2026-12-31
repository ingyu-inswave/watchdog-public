"""한 장의 자료 「지난번 이야기」(이슈 #20789, `premeet.py`) — 고객을 정하고 지난 회의, 하기로 한 것, 이슈, 메일을 모은다."""
import subprocess
from email.utils import format_datetime
from datetime import datetime

import ghelpers  # noqa: F401 — 플러그인·관제소 루트·핵심 tests 를 sys.path 에 얹는다

import pytest  # noqa: E402

import console  # noqa: E402,F401 — 켜진 플러그인의 표를 싣는다
import assist  # noqa: E402
import cache  # noqa: E402
import cal_source  # noqa: E402
import customer  # noqa: E402
import customer_log  # noqa: E402
import defaults  # noqa: E402
import draftbox  # noqa: E402
import plugin_registry  # noqa: E402
import premeet  # noqa: E402
import tracker  # noqa: E402

NOW = "2026-12-29T13:30:00"
START = "2026-12-29T14:00:00"
ME = "seo@example.com"
_GMAIL = premeet._gmail         # 시험마다 막히기(`isolate`) 전의 진짜


class Notes:
    """회의록 제공자 대역 — `meetsheet` 가 내는 꼴 그대로다."""

    def __init__(self):
        self.rows, self.asked = [], []

    def add(self, mid, at, title, *items, ready=True, left=0, parts=()):
        self.rows.append(({"id": mid, "at": at, "title": title, "text": title, "who": "배 과장", "ready": ready,
                           "parts": list(parts)},
                          {"id": mid, "at": at, "title": title, "who": "배 과장", "topic": "단말 교체", "decisions": ["첫째 주에 한다"],
                           "items": list(items), "left": left}))

    def titles(self):
        return [t for t, _s in sorted(self.rows, key=lambda r: r[0]["at"], reverse=True)]

    def sheets(self, ids, conn):
        self.asked.append(list(ids))
        have = {t["id"]: s for t, s in self.rows}
        return [have[i] for i in ids if i in have]


class Box:
    """메일함 대역 — `gmail.py list --with-meta` 의 출력을 짓고, 받는 도중에 끼울 일(`during`)과 실패(`err`)를 낸다."""

    def __init__(self):
        self.mails, self.asked, self.err, self.during = [], [], "", None

    def add(self, subject, frm="배 과장 <bae@example.com>", thread="", at="2026-12-28T16:20:00"):
        self.mails.append((subject, frm, thread or f"t{len(self.mails)}", datetime.fromisoformat(at).astimezone()))

    def __call__(self, query):
        self.asked.append(query)
        if self.during:
            self.during()
        if self.err:
            raise RuntimeError(self.err)
        out = []
        for n, (subject, frm, thread, at) in reversed(list(enumerate(self.mails))):
            out.append(f"[UID:{n}] {format_datetime(at)}\n  From: {frm}\n  Subject: {subject}\n  Message-ID: <m{n}@example.com>\n"
                       f"  Unread: no\n  Internal-Date: {at.isoformat()}\n  Thread-Id: {thread}\n")
        return "\n".join(out) or "메일이 없습니다."


@pytest.fixture
def conn():
    c = tracker.connect()
    customer.save(c, 0, "가온물산", ["가온"])
    customer.save(c, 0, "새론식품", ["새론"])
    yield c
    c.close()


@pytest.fixture(autouse=True)
def notes(monkeypatch):
    box = Notes()
    monkeypatch.setitem(plugin_registry.PROVIDERS, "meeting_sheet", box)
    return box


@pytest.fixture(autouse=True)
def box(monkeypatch):
    monkeypatch.setattr(draftbox, "available", lambda: True)
    monkeypatch.setattr(draftbox, "address", lambda: ME)
    got = Box()
    monkeypatch.setattr(premeet, "_gmail", got)
    return got


@pytest.fixture(autouse=True)
def calendar(monkeypatch):
    """비서의 일정 캐시 대역 — `put(<받은 때>, 일정…)`. 받은 때부터 `ensure` 가 도는 때까지가 나이다."""
    got = {}

    def put(at, *events):
        got.update(at=datetime.fromisoformat(at), rows=list(events))

    def load(name, ttl):
        assert (name, ttl) == (assist.CAL3_FRAG, float("inf"))
        return (got["rows"], int((datetime.fromisoformat(tracker._now()) - got["at"]).total_seconds())) if got else None
    monkeypatch.setattr(cache, "load", load)
    return put


@pytest.fixture
def clock(monkeypatch):
    """벽시계를 세운다 — `clock(<때>)`."""
    def at(now):
        monkeypatch.setattr(tracker, "_now", lambda: now)
    at(NOW)
    return at


def _cid(conn, name="가온물산"):
    return next(c["id"] for c in customer.book(conn).all() if c["name"] == name)


def _ev(title="가온 단말 교체 점검", when="2026-12-29 14:00 ~ 15:00", eid="ev1", place="3층"):
    return {"id": eid, "title": title, "when": when, "place": place}


def _item(text="할 일", **over):
    return {"k": "k", "text": text, "owner": "", "g": "me", "act": "", "issue": 0, "used": False, "field": 0, "done": False, **over}


def _issue(conn, title, **over):
    return tracker.create(conn, title, size="S", **over)


def _row(conn, eid="ev1"):
    return conn.execute("SELECT * FROM premeet WHERE event_id=?", (eid,)).fetchone()


def _texts(rows):
    return [r["text"] for r in rows]


# ── 시각과 주소 ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("when,want", [
    ("2026-12-29 14:00 ~ 15:00", (START, "2026-12-29T15:00:00", False)),
    ("2026-12-29 23:00 ~ 01:00", ("2026-12-29T23:00:00", "2026-12-30T01:00:00", False)),
    ("2026-12-31 (종일)", ("2026-12-31T00:00:00", "2027-01-01T00:00:00", True))])
def test_parse_when(when, want):
    assert premeet.parse_when(when) == want


@pytest.mark.parametrize("when", ["", "내일", "2026-13-40 (종일)", "2026-12-29 14:00"])
def test_parse_when_refuses_other_shapes(when):
    with pytest.raises(ValueError):
        premeet.parse_when(when)


def test_url_escapes_the_event_id():
    assert premeet.url_of("a/b?c_20261229T050000Z") == "/assist/meet/a%2Fb%3Fc_20261229T050000Z"


# ── 만들기 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("title,setup,state", [
    ("주간 운영 회의", "", "none"),
    ("가온·새론 합동 시연", "", "two"),
    ("가온 단말 교체 점검", "not", "not_customer"),
    ("가온 단말 교체 점검", "", "empty"),
    ("가온 단말 교체 점검", "mailfail", "fail"),
    ("가온 단말 교체 점검", "notes", "made"),
    ("가온 단말 교체 점검", "mail", "made"),
    ("가온 단말 교체 점검", "issue", "made"),
    ("가온 단말 교체 점검", "notes mailfail", "made"),
    ("가온 단말 교체 점검", "notes off", "off")])
def test_make_states(conn, notes, box, title, setup, state):
    if "notes" in setup:
        notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    if "mailfail" in setup:
        box.err = "연결이 끊겼다"
    elif "mail" in setup:
        box.add("가온물산 단말 목록")
    if "issue" in setup:
        _issue(conn, "가온물산 수량표")
    if "not" == setup:
        customer.fix(conn, "event", "ev1", 0)
    if "off" in setup:
        tracker.setting_set(conn, "premeet.on", "0")
    got = premeet.make(conn, _ev(title), NOW)
    assert got == {"state": state, "url": "/assist/meet/ev1", "told": False}
    assert _row(conn)["state"] == state
    assert bool(box.asked) == (state in ("empty", "fail", "made"))


def test_unreadable_notes_are_a_failure_without_private_text(conn, notes, capsys, monkeypatch):
    def broken():
        raise OSError("가온물산 회의록")
    monkeypatch.setattr(notes, "titles", broken)
    assert premeet.make(conn, _ev(), NOW)["state"] == "fail"
    assert "가온" not in capsys.readouterr().err
    assert premeet.history(conn)[0]["fail"] == "past"


def test_history_tells_which_failure(conn, notes, box, monkeypatch):
    """메일도 못 받고 회의록도 못 읽었으면 회의록 쪽이다 — 장이 통째로 못 선 까닭이다."""
    box.err = "연결이 끊겼다"
    premeet.make(conn, _ev(), NOW)
    assert (premeet.history(conn)[0]["state"], premeet.history(conn)[0]["fail"]) == ("fail", "mail")
    monkeypatch.setattr(notes, "titles", lambda: 1 / 0)
    premeet.make(conn, _ev(), NOW)
    assert (premeet.history(conn)[0]["fail"], premeet.history(conn)[0]["mail_err"]) == ("past", "연결이 끊겼다")
    customer.fix(conn, "event", "ev1", 0)
    assert premeet.history(conn)[0]["fail"] == ""


@pytest.mark.parametrize("err,said", [
    (RuntimeError("로그인이 안 된다"), "로그인이 안 된다"),
    (OSError("/tmp/x/가온물산"), "메일을 받다가 문제가 생겼다"),
    (KeyError("email"), "메일을 받다가 문제가 생겼다")])
def test_only_the_tools_own_words_reach_the_screen(conn, monkeypatch, err, said):
    def fail(query):
        raise err
    monkeypatch.setattr(premeet, "_gmail", fail)
    premeet.make(conn, _ev(), NOW)
    assert premeet.view(conn, "ev1", NOW)["mail"]["err"] == said


def test_make_without_the_meetings_plugin(conn, box, monkeypatch):
    monkeypatch.delitem(plugin_registry.PROVIDERS, "meeting_sheet")
    box.add("가온물산 단말 목록")
    assert premeet.make(conn, _ev(), NOW)["state"] == "made"
    assert premeet.view(conn, "ev1", NOW)["meetings"] == []


def test_make_twice_fetches_mail_once(conn, box):
    box.add("가온물산 단말 목록")
    premeet.make(conn, _ev(), NOW)
    assert premeet.make(conn, _ev(), "2026-12-29T13:59:00")["state"] == "made"
    assert len(box.asked) == 1
    premeet.make(conn, _ev(), "2026-12-29T14:01:00")
    assert len(box.asked) == 2


def test_failed_mail_is_tried_again_and_keeps_what_was_received(conn, box):
    box.add("가온물산 단말 목록")
    premeet.make(conn, _ev(), NOW)
    box.err = "연결이 끊겼다"
    assert premeet.make(conn, _ev(), "2026-12-29T14:10:00")["state"] == "made"
    mail = premeet.view(conn, "ev1", NOW)["mail"]
    assert (mail["state"], mail["err"], mail["at"], len(mail["rows"])) == ("fail", "연결이 끊겼다", NOW, 1)
    premeet.make(conn, _ev(), "2026-12-29T14:11:00")
    assert len(box.asked) == 3


def test_failed_fetch_keeps_mail_stored_meanwhile(conn, box):
    """겹쳐 받은 둘 가운데 늦은 쪽이 지면, 먼저 적힌 메일과 그 상태가 남는다."""
    box.add("가온물산 단말 목록")

    def overlap():
        box.during = None
        assert premeet.make(conn, _ev(), NOW)["state"] == "made"
        box.err = "연결이 끊겼다"
    box.during = overlap
    assert premeet.make(conn, _ev(), NOW)["state"] == "made"
    mail = premeet.view(conn, "ev1", NOW)["mail"]
    assert (mail["state"], len(mail["rows"]), len(box.asked)) == ("ok", 1, 2)


def test_moved_event_clears_told(conn):
    premeet.make(conn, _ev(), NOW)
    assert premeet.told(conn, "ev1", START)
    assert premeet.make(conn, _ev(), NOW)["told"] is True
    assert premeet.make(conn, _ev(when="2026-12-29 16:00 ~ 17:00"), NOW)["told"] is False


def test_told_ignores_old_start(conn):
    premeet.make(conn, _ev(when="2026-12-29 16:00 ~ 17:00"), NOW)
    assert not premeet.told(conn, "ev1", START)
    assert not premeet.told(conn, "없는 일정", START)
    assert _row(conn)["told"] == ""


def test_mail_fetched_for_old_customer_is_not_kept(conn, box):
    box.add("가온물산 단말 목록")
    box.add("새론식품 배송 앱")
    premeet.make(conn, _ev(), NOW)
    saeron = _cid(conn, "새론식품")

    box.during = lambda: customer.fix(conn, "event", "ev1", saeron)
    mail = premeet.fetch_mail(conn, "ev1")
    assert [r["title"] for r in mail["rows"]] == ["새론식품 배송 앱"]
    row = _row(conn)
    assert (row["customer_id"], row["mail_for"]) == (saeron, saeron) and "가온" not in row["mail"]


def test_event_moved_while_mail_is_fetched(conn, box, notes):
    """받는 도중 옮겨진 일정 — 옛 시작으로 잰 상태를 적지 않고, 알린 때도 그대로다."""
    notes.add("m1", "2026-12-29T15:00", "가온물산 통화")            # 옮긴 때로만 지난 회의다
    premeet.make(conn, _ev(), NOW)

    def move():
        box.during = None
        premeet.make(conn, _ev(when="2026-12-29 16:00 ~ 17:00"), NOW)
        premeet.told(conn, "ev1", "2026-12-29T16:00:00")
    box.during = move
    premeet.fetch_mail(conn, "ev1")
    row = _row(conn)
    assert (row["start"], row["state"], bool(row["told"])) == ("2026-12-29T16:00:00", "made", True)


def test_removed_customer_falls_back_to_title(conn, notes):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    customer.fix(conn, "event", "ev1", _cid(conn, "새론식품"))
    premeet.make(conn, _ev(), NOW)
    assert premeet.view(conn, "ev1", NOW)["customer"]["name"] == "새론식품"
    customer.remove(conn, _cid(conn, "새론식품"))
    got = premeet.view(conn, "ev1", NOW)
    assert (got["customer"]["name"], got["why"], got["word"]) == ("가온물산", "title", "가온")
    assert premeet.make(conn, _ev(), NOW)["state"] == "made"


def test_repeating_event_keeps_fix_next_time(conn, box):
    first, second = "rep_20261229T050000Z", "rep_20270105T050000Z"
    premeet.make(conn, _ev("3층 정기 점검", eid=first), NOW)
    customer.fix(conn, "event", customer.event_key(first), _cid(conn))
    premeet.make(conn, _ev("3층 정기 점검", "2027-01-05 14:00 ~ 15:00", second), NOW)
    got = premeet.view(conn, second, NOW)
    assert (got["customer"]["name"], got["why"], got["ev"]["repeats"]) == ("가온물산", "hand", True)
    premeet.make(conn, _ev(), NOW)
    assert premeet.view(conn, "ev1", NOW)["ev"]["repeats"] is False


# ── 고객이 안 정해진 장 ─────────────────────────────────────────────────

def test_undecided_view_reads_nothing(conn, notes, box, monkeypatch):
    def never(*_a):
        raise AssertionError("고객이 안 정해졌는데 읽었다")
    monkeypatch.setattr(notes, "titles", never)
    monkeypatch.setattr(customer_log, "open_issues", never)
    premeet.make(conn, _ev("가온·새론 합동 시연"), NOW)
    got = premeet.view(conn, "ev1", NOW)
    assert (got["customer"], got["why"], sorted(got["names"])) == (None, "two", ["가온물산", "새론식품"])
    assert [got[k] for k in ("meetings", "last", "pending", "open", "unknown", "done", "issues", "after")] == \
        [[], None, None, [], [], [], [], None]
    assert premeet.fetch_mail(conn, "ev1")["state"] == "none"
    assert notes.asked == [] and box.asked == []
    premeet.make(conn, _ev("주간 운영 회의", eid="ev2"), NOW)
    assert (premeet.view(conn, "ev2", NOW)["why"], premeet.view(conn, "ev2", NOW)["names"]) == ("none", [])


# ── 회의록 ─────────────────────────────────────────────────────────────

def test_past_meetings_only(conn, notes):
    notes.add("old", "2026-12-04T10:00", "가온물산 점검")
    notes.add("last", "2026-12-18T10:00", "가온물산 통화")
    notes.add("other", "2026-12-20T10:00", "새론식품 통화")
    notes.add("this", "2026-12-29T14:00", "가온물산 단말 점검", left=3)
    notes.add("next", "2026-12-29T17:00", "가온물산 추가 통화")
    premeet.make(conn, _ev(), NOW)
    got = premeet.view(conn, "ev1", "2026-12-29T18:00:00")
    assert [m["id"] for m in got["meetings"]] == ["last", "old"]
    assert got["meetings"][0] == {"id": "last", "at": "2026-12-18T10:00", "title": "가온물산 통화", "who": "배 과장"}
    assert got["last"]["id"] == "last" and got["last"]["topic"] == "단말 교체"
    assert got["after"] == {"id": "this", "title": "가온물산 단말 점검", "left": 3}
    assert got["ev"]["past"] is True
    assert len(notes.asked) == 1                                    # 한 장에 한 번 읽는다
    before = premeet.view(conn, "ev1", NOW)
    assert before["after"] is None and before["ev"]["past"] is False


@pytest.mark.parametrize("at,when,last,after", [
    ("2026-12-29T13:55", "2026-12-29 14:00 ~ 15:00", None, "m1"),           # 5분 먼저 켠 이 회의의 녹음
    ("2026-12-29T13:45", "2026-12-29 14:00 ~ 15:00", None, "m1"),
    ("2026-12-29T13:40", "2026-12-29 14:00 ~ 15:00", "m1", None),
    ("2026-12-28T23:55", "2026-12-29 (종일)", "m1", None),                  # 종일은 여유가 없다
    ("2026-12-29T00:00", "2026-12-29 (종일)", None, "m1")])
def test_recording_started_early_is_this_meeting(conn, notes, at, when, last, after):
    notes.add("m1", at, "가온물산 통화", _item("쓸 것", act="reply"))
    assert premeet.make(conn, _ev(when=when), NOW)["state"] == ("made" if last else "empty")
    before, ended = (premeet.view(conn, "ev1", t) for t in ("2026-12-29T14:30:00", "2026-12-30T09:00:00"))
    assert before["after"] is None                                  # 끝나기 전에는 내밀지 않는다
    for got in (before, ended):
        assert (got["last"] and got["last"]["id"]) == last and _texts(got["open"]) == (["쓸 것"] if last else [])
    assert (ended["after"] and ended["after"]["id"]) == after


def test_next_days_meeting_is_not_this_one(conn, notes):
    notes.add("later", "2026-12-30T14:00", "가온물산 통화")
    premeet.make(conn, _ev(), NOW)
    assert premeet.view(conn, "ev1", "2027-01-02T09:00:00")["after"] is None


def test_dropped_meeting_moves_up(conn, notes):
    notes.add("old", "2026-12-04T10:00", "가온물산 점검", _item("앞의 것", g="un"))
    notes.add("last", "2026-12-18T10:00", "가온 이름만 든 통화", _item("뒤의 것"))
    premeet.make(conn, _ev(), NOW)
    assert _texts(premeet.view(conn, "ev1", NOW)["unknown"]) == ["뒤의 것"]
    customer.fix(conn, "meeting", "last", 0, "가온 이름만 든 통화", was=_cid(conn))
    got = premeet.view(conn, "ev1", NOW)
    assert got["last"]["id"] == "old" and _texts(got["unknown"]) == ["앞의 것"]


def test_pending_meeting(conn, notes):
    notes.add("old", "2026-12-04T10:00", "가온물산 점검")
    notes.add("new", "2026-12-28T10:00", "가온물산 통화", ready=False)
    premeet.make(conn, _ev(), NOW)
    got = premeet.view(conn, "ev1", NOW)
    assert got["pending"] == {"at": "2026-12-28T10:00"} and got["last"]["id"] == "old"
    notes.add("newer", "2026-12-28T15:00", "가온물산 둘째 통화")
    assert premeet.view(conn, "ev1", NOW)["pending"] is None


# ── 하기로 한 것 ────────────────────────────────────────────────────────

def test_todo_split(conn, notes):
    live, shut = _issue(conn, "입고 화면", state="doing"), _issue(conn, "검수 문서")
    tracker.update(conn, shut, state="done")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화",
              _item("이슈 열림", act="issue", issue=live), _item("초안 안 씀", act="reply"),
              _item("초안 씀", act="reply", used=True), _item("안 고름", g="ot", owner="배 과장"),
              _item("이슈 닫힘", act="todo", issue=shut), _item("끝남", done=True), _item("버림", act="drop"),
              _item("현장", act="field", field=77, g="un"))
    premeet.make(conn, _ev(), NOW)
    got = premeet.view(conn, "ev1", NOW)
    pick = "/meetings/m1#pick"

    def said(box):
        return [(t["text"], t["who"], t["note"], t["state"], t["url"]) for t in got[box]]
    assert said("open") == [("이슈 열림", "내 몫", f"이슈 #{live}", "doing", f"/issues/{live}"),
                            ("초안 안 씀", "내 몫", "회신 초안을 아직 안 썼다", "", pick)]
    assert said("unknown") == [("초안 씀", "내 몫", "회신 초안을 썼다. 보냈는지는 모른다", "", pick),
                               ("현장", "담당 미정", "현장 마무리 #77", "", pick), ("안 고름", "배 과장", "", "", pick)]
    assert said("done") == [("이슈 닫힘", "내 몫", f"이슈 #{shut} 닫음", "done", f"/issues/{shut}"),
                            ("끝남", "내 몫", "회의록에 끝남으로 적힘", "", pick), ("버림", "내 몫", "안 하기로 했다", "", pick)]
    assert {t["at"] for box in ("open", "unknown", "done") for t in got[box]} == {"2026-12-18T10:00"}


def test_open_from_all_meetings_unknown_from_last_only(conn, notes):
    notes.add("old", "2026-12-04T10:00", "가온물산 점검", _item("옛 초안", act="reply"), _item("옛 모름"), _item("옛 끝", done=True))
    notes.add("last", "2026-12-18T10:00", "가온물산 통화", _item("새 남의 초안", act="reply", g="ot", owner="배 과장"),
              _item("새 모름"), _item("새 끝", done=True))
    premeet.make(conn, _ev(), NOW)
    got = premeet.view(conn, "ev1", NOW)
    assert _texts(got["open"]) == ["옛 초안", "새 남의 초안"]           # 내 몫이 먼저, 때는 그다음
    assert _texts(got["unknown"]) == ["새 모름"] and _texts(got["done"]) == ["새 끝"]


# ── 열린 이슈 ──────────────────────────────────────────────────────────

def test_an_issue_made_from_a_part_is_still_the_customers(conn, notes):
    part, inner = _issue(conn, "검수 기준", source="meeting:p1#2"), _issue(conn, "수량표", source="meeting:j2#1")
    _issue(conn, "딴 회의록", source="meeting:p9#1")
    notes.add("j1", "2026-12-18T10:00", "가온물산 통화", parts=["p1", "p2", "j2"])
    premeet.make(conn, _ev(), NOW)
    assert {i["id"] for i in premeet.view(conn, "ev1", NOW)["issues"]} == {part, inner}


def test_issue_sources(conn, notes):
    pid = tracker.project_create(conn, "gaon", "가온물산 구축")
    titled = _issue(conn, "가온물산 수량표")
    projected = _issue(conn, "수량표 고치기", projects=(pid,))
    noted = _issue(conn, "검수 기준", source="meeting:m1#2,3")
    above = _issue(conn, "입고 화면", source="meeting:m1#1")
    shut = _issue(conn, "가온물산 끝난 일")
    tracker.update(conn, shut, state="done")
    kept = _issue(conn, "가온물산 보관한 일")
    conn.execute("UPDATE issue SET archived_until='2999-01-01' WHERE id=?", (kept,))
    auto, batch = _issue(conn, "가온물산 자동"), _issue(conn, "가온물산 배치")
    conn.execute("UPDATE issue SET asker='auto' WHERE id=?", (auto,))
    conn.execute("UPDATE issue SET src_kind='batch', asker='me' WHERE id=?", (batch,))
    conn.commit()
    _issue(conn, "가온물산 수리", tags=tracker.REPAIR_TAG)
    _issue(conn, "새론식품 배송 앱")
    _issue(conn, "새론식품 연동 시험", projects=(pid,), source="meeting:m1#4")          # 제목의 고객이 프로젝트와 회의록보다 먼저다(#20796)
    _issue(conn, "딴 회의록", source="meeting:m9#1")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("입고", act="issue", issue=above))
    premeet.make(conn, _ev(), NOW)
    got = premeet.view(conn, "ev1", NOW)
    assert {i["id"] for i in got["issues"]} == {titled, projected, noted} and got["issues_above"] is True
    assert set(got["issues"][0]) == {"id", "title", "state", "at", "owner"} and got["issues"][0]["state"] == "open"
    notes.rows.clear()
    got = premeet.view(conn, "ev1", NOW)
    assert {i["id"] for i in got["issues"]} == {titled, projected} and got["issues_above"] is False


# ── 메일 ───────────────────────────────────────────────────────────────

def test_mail_filters_and_threads(conn, box):
    box.add("가온물산 단말 목록", thread="a", at="2026-12-26T09:00:00")
    box.add("RE: 가온물산 단말 목록", f"서지안 <{ME.upper()}>", thread="a", at="2026-12-27T09:00:00")
    box.add("회신: Re: 가온물산 단말 목록", thread="a", at="2026-12-28T16:20:00")
    box.add("가온물산 방문 안내", f"서지안 <{ME}>", at="2026-12-28T10:00:00")
    for subject in ("초대: 가온물산 점검", "Fwd: Updated invitation: 가온물산 점검", "취소된 일정: 가온물산 점검", "수락됨: 가온물산 점검",
                    "전달: [회의록] 가온물산 통화", "새론식품 배송 앱", "가온물산·새론식품 합동 시연", "추가온도 기록"):
        box.add(subject)
    premeet.make(conn, _ev(), NOW)
    mail = premeet.view(conn, "ev1", NOW)["mail"]
    assert (mail["state"], mail["at"], mail["err"], mail["days"]) == ("ok", NOW, "", 30)
    assert mail["rows"] == [
        {"key": "a", "title": "가온물산 단말 목록", "who": "배 과장", "addr": "bae@example.com", "mine": False, "auto": False,
         "own": True, "at": "2026-12-28T16:20:00", "n": 3, "url": assist.gmail_link("<m2@example.com>")},
        {"key": "t3", "title": "가온물산 방문 안내", "who": "서지안", "addr": ME, "mine": True, "auto": False, "own": True,
         "at": "2026-12-28T10:00:00", "n": 1, "url": assist.gmail_link("<m3@example.com>")}]


def test_mail_search_words(conn, box):
    customer.save(conn, _cid(conn), "가온물산", ["가온", '한"들'])
    tracker.setting_set(conn, "premeet.mail_days", "14")
    premeet.make(conn, _ev(), NOW)
    assert box.asked == ['subject:("가온물산" OR "가온" OR "한 들") newer_than:14d -in:drafts']


def test_gmail_command_and_timeout(monkeypatch):
    asked = []

    def run(argv):
        asked.append(argv)
        raise subprocess.TimeoutExpired(argv, 20)
    monkeypatch.setattr(assist, "_run", run)
    with pytest.raises(RuntimeError) as e:
        _GMAIL('subject:("가온")')
    assert "가온" not in str(e.value)
    assert asked == [["python3", "gmail.py", "list", "--folder", "all", "--with-meta", "--limit", "60", "--query", 'subject:("가온")']]


@pytest.mark.parametrize("said,shown", [("KeyError: 'email'", premeet.MAIL_BROKE), ("종료코드 1", "종료코드 1"),
                                        ("구글 로그인이 풀렸다", "구글 로그인이 풀렸다")])
def test_mail_tool_traceback_is_not_shown(conn, monkeypatch, said, shown):
    """메일 도구가 죽으면 오류의 글이 영문 traceback 끝 줄이다 — 고객 앞에서 보는 화면에 싣지 않는다."""
    def dead(argv):
        raise RuntimeError(said)
    monkeypatch.setattr(assist, "_run", dead)
    monkeypatch.setattr(premeet, "_gmail", _GMAIL)
    premeet.make(conn, _ev(), NOW)
    assert premeet.view(conn, "ev1", NOW)["mail"]["err"] == shown


def test_mail_off_when_not_configured(conn, box, notes, monkeypatch):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    monkeypatch.setattr(draftbox, "available", lambda: False)
    assert premeet.make(conn, _ev(), NOW)["state"] == "made"
    assert premeet.view(conn, "ev1", NOW)["mail"]["state"] == "off"
    assert premeet.fetch_mail(conn, "ev1")["state"] == "off"
    notes.rows.clear()
    assert premeet.make(conn, _ev(), NOW)["state"] == "empty"
    assert box.asked == []


def test_mail_of_another_customer_is_not_shown(conn, box):
    box.add("가온물산 단말 목록")
    premeet.make(conn, _ev(), NOW)
    customer.fix(conn, "event", "ev1", _cid(conn, "새론식품"))
    mail = premeet.view(conn, "ev1", NOW)["mail"]
    assert (mail["state"], mail["rows"]) == ("none", [])
    assert premeet.fetch_mail(conn, "ev1")["state"] == "ok"


# ── 비서의 일정 ─────────────────────────────────────────────────────────

def test_ensure_from_assist_cache(conn, box, calendar):
    assert premeet.ensure(conn, "ev1") is None                      # 캐시가 없다
    calendar(NOW, _ev(), _ev("망가진 줄", "언젠가", "bad"))
    assert premeet.ensure(conn, "ev9") is None and premeet.view(conn, "ev9", NOW) is None
    assert premeet.ensure(conn, "bad") is None
    row = premeet.ensure(conn, "ev1")
    assert (row["title"], row["place"], row["start"], row["until"]) == ("가온 단말 교체 점검", "3층", START, "2026-12-29T15:00:00")
    assert box.asked == []                                          # 열자마자 기다리지 않는다
    assert premeet.view(conn, "ev1", NOW)["mail"]["state"] == "none"
    calendar(NOW)
    assert premeet.ensure(conn, "ev1")["title"] == "가온 단말 교체 점검"


MOVED = "2026-12-29 16:00 ~ 17:00"


def test_open_page_follows_a_moved_and_renamed_event(conn, box, notes, calendar, clock):
    notes.add("m1", "2026-12-22T10:00", "새론식품 통화")
    box.add("가온물산 단말 목록")
    premeet.make(conn, _ev(), NOW)
    premeet.told(conn, "ev1", START)
    clock("2026-12-29T13:50:00")
    fresh = _ev("새론식품 배송 앱 시험", MOVED, place="공장동")
    calendar("2026-12-29T13:45:00", fresh)
    got = premeet.view(conn, "ev1")
    assert (got["ev"]["title"], got["ev"]["start"], got["ev"]["place"]) == ("새론식품 배송 앱 시험", "2026-12-29T16:00:00", "공장동")
    assert (got["customer"]["name"], got["last"]["id"], got["mail"]["state"]) == ("새론식품", "m1", "none")
    assert premeet.links(conn, [fresh])["ev1"]["customer"] == "새론식품"
    row = _row(conn)
    assert (row["told"], row["customer_id"], row["state"]) == ("", _cid(conn, "새론식품"), "made")
    assert len(box.asked) == 1                                      # 여는 것은 메일을 기다리지 않는다


def test_renamed_event_keeps_told_and_mail(conn, box, calendar, clock):
    box.add("가온물산 단말 목록")
    premeet.make(conn, _ev(), NOW)
    premeet.told(conn, "ev1", START)
    clock("2026-12-29T13:50:00")
    calendar("2026-12-29T13:45:00", _ev("가온물산 둘째 점검"))
    got = premeet.view(conn, "ev1")
    assert (got["ev"]["title"], got["word"], got["mail"]["state"], len(got["mail"]["rows"])) == ("가온물산 둘째 점검", "가온물산", "ok", 1)
    assert _row(conn)["told"] and _row(conn)["state"] == "made" and len(box.asked) == 1


def test_older_calendar_does_not_overwrite(conn, calendar, clock):
    premeet.make(conn, _ev(when=MOVED), NOW)
    clock("2026-12-29T13:50:00")
    before = tuple(_row(conn))
    for at in ("2026-12-29T13:20:00", "2026-12-29T13:30:10"):       # 둘째는 `make` 앞에 받기 시작했을 수 있다(받는 데 20초까지)
        calendar(at, _ev("옛 제목"))
        assert tuple(premeet.ensure(conn, "ev1")) == before
    calendar("2026-12-29T13:45:00", _ev(when=MOVED))                # 새것이지만 같은 값
    assert tuple(premeet.ensure(conn, "ev1")) == before
    calendar("2026-12-29T13:45:00", _ev(when="언젠가"))
    assert tuple(premeet.ensure(conn, "ev1")) == before


def test_links(conn, notes):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    rows = [_ev(), _ev("새론 방문", eid="ev2"), _ev("주간 운영 회의", eid="ev3"), _ev("가온 점검", eid="")]
    premeet.make(conn, rows[1], NOW)                                # 새론은 지난 자료가 없다
    assert premeet.links(conn, rows) == {
        "ev1": {"url": "/assist/meet/ev1", "customer": "가온물산", "why": "title", "names": [], "state": ""},
        "ev2": {"url": "", "customer": "새론식품", "why": "title", "names": [], "state": "empty"},
        "ev3": {"url": "", "customer": "", "why": "none", "names": [], "state": ""}}
    customer.fix(conn, "event", "ev2", _cid(conn))
    assert premeet.links(conn, rows)["ev2"]["url"] == "/assist/meet/ev2"      # 고객이 바뀌면 옛 「자료 없음」은 남의 것이다
    tracker.setting_set(conn, "premeet.on", "0")
    assert {v["url"] for v in premeet.links(conn, rows).values()} == {""}


# ── 기록 ───────────────────────────────────────────────────────────────

def test_history(conn, box):
    box.err = "연결이 끊겼다"
    _issue(conn, "가온물산 수량표")
    premeet.make(conn, _ev("주간 운영 회의", "2026-12-28 10:00 ~ 11:00", "a"), NOW)
    premeet.make(conn, _ev("가온·새론 시연", "2026-12-29 (종일)", "b"), NOW)
    premeet.make(conn, _ev(eid="c"), NOW)
    got = premeet.history(conn)
    assert [r["id"] for r in got] == ["c", "b", "a"]
    assert got[0] == {"id": "c", "start": START, "allday": False, "title": "가온 단말 교체 점검", "state": "made",
                      "customer": "가온물산", "word": "가온", "why": "title", "names": [], "repeats": False,
                      "mail_err": "연결이 끊겼다", "fail": ""}
    assert (got[1]["state"], got[1]["allday"], sorted(got[1]["names"])) == ("two", True, ["가온물산", "새론식품"])
    customer.fix(conn, "event", "a", _cid(conn))                    # 사람이 고르면 기록도 바로 붙임이 된다
    customer.fix(conn, "event", "c", 0)
    got = {r["id"]: r for r in premeet.history(conn)}
    assert (got["a"]["state"], got["a"]["customer"], got["a"]["why"]) == ("made", "가온물산", "hand")
    assert (got["c"]["state"], got["c"]["customer"], got["c"]["mail_err"]) == ("not_customer", "", "")


def test_history_prunes_90_days(conn):
    premeet.make(conn, _ev("오래된 회의", "2026-09-29 10:00 ~ 11:00", "old"), "2026-09-29T09:30:00")
    premeet.make(conn, _ev("석 달 안", "2026-10-01 10:00 ~ 11:00", "kept"), "2026-10-01T09:30:00")
    premeet.make(conn, _ev(), NOW)
    assert [r["id"] for r in premeet.history(conn)] == ["ev1", "kept"]


# ── 고치기 ──────────────────────────────────────────────────────────────

def test_choices_put_the_recently_met_first(conn, notes):
    customer.save(conn, 0, "도담제약", [])
    customer.save(conn, 0, "너울건재", [])
    notes.add("m1", "2026-12-04T10:00", "가온물산 점검 회의")
    notes.add("m2", "2026-12-22T10:00", "새론식품 통화")
    notes.add("m3", "2026-12-18T10:00", "가온 일정 통화")
    notes.add("m4", "2026-12-27T10:00", "사내 주간 회의")
    assert [(c["name"], c["last"]) for c in premeet.choices(conn)] == [
        ("새론식품", "2026-12-22T10:00"), ("가온물산", "2026-12-18T10:00"), ("너울건재", ""), ("도담제약", "")]


def test_fix_remembers_where_the_meeting_was(conn, notes):
    """빠진 고객은 서버가 정한다 — 그새 일정의 고객이 바뀌었으면 남의 「뺀 회의록」에 넣지 않고 거절한다."""
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    premeet.make(conn, _ev(), NOW)
    premeet.fix(conn, "ev1", "meeting", "m1", "0")
    assert [d["key"] for d in customer.dropped(conn)[_cid(conn)]] == ["m1"]
    assert premeet.gone(conn, "ev1", "m1") == {"at": "2026-12-18T10:00", "title": "가온물산 통화"}
    premeet.fix(conn, "ev1", "meeting", "m1", "")
    assert customer.dropped(conn) == {} and premeet.gone(conn, "ev1", "m1") is None
    premeet.fix(conn, "ev1", "event", "ev1", str(_cid(conn, "새론식품")))
    with pytest.raises(ValueError, match="그새 고객이 바뀌었다"):
        premeet.fix(conn, "ev1", "meeting", "m1", "0")


def test_notes_inside_a_joined_one_are_not_listed_beside_it(conn, notes):
    """나뉜 회의록 둘을 뺀 채 합치면 합친 것도 빠진다(`customer.inherit`) — 목록에는 합친 것 한 줄만 선다."""
    cid = _cid(conn)
    for mid in ("m1", "m2", "j", "m3"):
        customer.fix(conn, "meeting", mid, 0, "가온물산 통화", cid)
    notes.add("j", "2026-12-18T10:00", "가온물산 통화", parts=("m1", "m2"))
    notes.add("m3", "2026-12-19T10:00", "가온물산 통화")
    dropped = next(c["dropped"] for c in premeet.names(conn) if c["id"] == cid)
    assert sorted(d["key"] for d in dropped) == ["j", "m3"]


@pytest.mark.parametrize("kind,key,to", [("event", "ev1", "999"), ("event", "ev1", "-1"), ("event", "ev1", "가온"), ("event", "", "0"),
                                         ("project", "1", "0"), ("meeting", "nope", "0")])
def test_fix_refuses_what_it_does_not_know(conn, kind, key, to):
    premeet.make(conn, _ev(), NOW)
    with pytest.raises(ValueError):
        premeet.fix(conn, "ev1", kind, key, to)
    assert conn.execute("SELECT count(*) FROM customer_fix").fetchone()[0] == 0


# ── 설정 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("spec,key,factory,good,bad", [
    (premeet.ON, "premeet.on", True, ["0", "1"], []),
    (premeet.LEAD_MIN, "premeet.lead_min", 30, ["10", "120"], ["9", "121"]),
    (premeet.ALLDAY_AT, "premeet.allday_at", "08:30", ["", "00:00", "11:59"], ["12:00", "8:30", "08:60"]),
    (premeet.MAIL_DAYS, "premeet.mail_days", 30, ["7", "90"], ["6", "91"]),
    (cal_source.CAL_LEAD, "cal.lead_min", 15, ["5", "60"], ["4", "61"])])
def test_settings(conn, spec, key, factory, good, bad):
    assert spec.key == key and defaults.get(conn, key) == factory == defaults.resolve_spec(conn, spec).value
    assert all(defaults.accepts(key, v) for v in good) and not any(defaults.accepts(key, v) for v in bad)


def test_empty_allday_time_is_read_back(conn):
    defaults.put(conn, "premeet.allday_at", "")
    assert defaults.resolve_spec(conn, premeet.ALLDAY_AT).value == ""


def test_names_and_gone_read_only_dropped_meetings(conn, notes):
    """뺀 줄은 종류가 여럿이어도 이름표 화면과 「뺐다」 줄은 회의록만 본다 — 열쇠가 같아도."""
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    premeet.make(conn, _ev(), NOW)
    cid = _cid(conn)
    customer.fix(conn, "issue", "m1", 0, "이슈 제목", cid)
    customer.fix(conn, "mail", "t1", 0, "메일 제목", cid)
    assert next(c for c in premeet.names(conn) if c["id"] == cid)["dropped"] == []
    assert premeet.gone(conn, "ev1", "m1") is None
