"""고객 하나의 기록(이슈 #20796, `customer_log.py`) — 회의록, 이슈, 메일, 납품을 한 줄 꼴로 모으고 안 끝난 것을 가른다."""
import json

import pytest

import customer
import customer_log as log
import defaults
import migrate
import plugin_registry
import teamschema
import tracker

NOW = "2026-12-30T12:00:00"


class Notes:
    """회의록 제공자 대역 — `meetsheet` 가 내는 꼴 그대로다."""

    def __init__(self):
        self.rows, self.asked, self.listed = [], [], 0

    def add(self, mid, at, title, *items, ready=True, parts=()):
        self.rows.append(({"id": mid, "at": at, "title": title, "text": title, "who": "배 과장", "ready": ready, "parts": list(parts)},
                          {"id": mid, "at": at, "title": title, "who": "배 과장", "topic": "", "decisions": [], "items": list(items), "left": 0}))

    def titles(self):
        self.listed += 1
        return [t for t, _s in sorted(self.rows, key=lambda r: r[0]["at"], reverse=True)]

    def sheets(self, ids, conn):
        self.asked.append(list(ids))
        have = {t["id"]: s for t, s in self.rows}
        return [have[i] for i in ids if i in have]


class Mail:
    """메일 제공자 대역 — 받는 도중에 끼울 일(`during`)과 실패(`err`)를 낸다."""

    def __init__(self):
        self.rows, self.full, self.err, self.during, self.asked, self.on = [], False, None, None, [], True

    def add(self, key, title, at, who="배 과장", **over):
        self.rows.append({"key": key, "title": title, "who": who, "addr": "bae@example.com", "mine": False, "auto": False, "own": False,
                          "at": at, "url": f"https://mail.example.com/{key}", "n": 1, **over})

    def available(self):
        return self.on

    def fetch(self, names, days, limit):
        self.asked.append((names, days, limit))
        if self.during:
            self.during()
        if self.err:
            raise self.err
        return {"rows": self.rows, "full": self.full}


class Sites:
    def __init__(self):
        self.got = []

    def add(self, site, at, title="정기 판", **over):
        self.got.append({"site": site, "key": f"{at}-app.md", "at": at, "tag": "v2.4.0", "title": title, "sent": True, "withdrawn": False,
                         "url": f"/code/{site}/{at}", **over})

    def rows(self):
        return self.got


class Event:
    row = None

    def next(self, cid, conn):
        return self.row


@pytest.fixture
def conn():
    c = tracker.connect()
    customer.save(c, 0, "가온물산", ["가온"])
    customer.save(c, 0, "마루운수", ["마루"])
    yield c
    c.close()


def _slot(monkeypatch, name, box):
    monkeypatch.setitem(plugin_registry.PROVIDERS, name, box)
    return box


@pytest.fixture(autouse=True)
def bare(monkeypatch):
    for name in ("meeting_sheet", "customer_mail", "customer_event", "deliveries"):
        monkeypatch.delitem(plugin_registry.PROVIDERS, name, raising=False)


@pytest.fixture
def notes(monkeypatch):
    return _slot(monkeypatch, "meeting_sheet", Notes())


@pytest.fixture
def mail(monkeypatch):
    return _slot(monkeypatch, "customer_mail", Mail())


@pytest.fixture
def sites(monkeypatch):
    return _slot(monkeypatch, "deliveries", Sites())


@pytest.fixture
def event(monkeypatch):
    return _slot(monkeypatch, "customer_event", Event())


def _cid(conn, name="가온물산"):
    return next(c["id"] for c in customer.book(conn).all() if c["name"] == name)


def _item(text="할 일", **over):
    return {"k": text, "text": text, "owner": "", "g": "me", "act": "", "issue": 0, "used": False, "field": 0, "done": False, **over}


def _issue(conn, title, closed="", **over):
    iid = tracker.create(conn, title, size="S", **over)
    if closed:
        tracker.update(conn, iid, state="done")
        _set(conn, iid, done_at=closed)
    return iid


def _set(conn, iid, **cols):
    conn.execute(f"UPDATE issue SET {','.join(c + '=?' for c in cols)} WHERE id=?", (*cols.values(), iid))
    conn.commit()


def _seal(conn, old, new):
    migrate.ensure_map(conn)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, data, at) VALUES('seal', ?, ?, ?, ?)",
                 (old, new, json.dumps({"url": f"/issues/{new}"}), NOW))
    conn.commit()


def _keys(rows):
    return [(r["kind"], r["key"]) for r in rows]


def _open(got):
    return [(r["kind"], r.get("id") or r["text"]) for r in got["open"]]


# ── 고객 하나 ───────────────────────────────────────────────────────────

def test_unknown_customer_is_none(conn, notes):
    assert log.gather(conn, 999, NOW) is None and notes.listed == 0


def test_log_is_one_line_shape_newest_first(conn, notes, mail, sites, event):
    cid = _cid(conn)
    event.row = {"id": "e1", "title": "가온 점검", "start": "2026-12-30T14:00:00", "until": "2026-12-30T15:00:00", "allday": False,
                 "place": "3층", "url": "/assist/meet/e1"}
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    notes.add("m2", "2026-12-28T09:00", "가온물산 새 회의", ready=False)
    shut = _issue(conn, "가온물산 수량표", closed="2026-12-20T09:00:00")
    mail.add("t1", "가온 견적", "2026-12-29T18:20:00", n=3)
    mail.add("t2", "가온 일정", "2026-12-19T18:20:00", mine=True)
    customer.fix(conn, "site", "gaon-wms", cid)
    sites.add("gaon-wms", "2026-12-21")
    sites.add("gaon-wms", "2026-12-11", withdrawn=True)
    sites.add("gaon-wms", "2026-12-10", sent=False)
    sites.add("other-pda", "2026-12-22")
    log.mail_fetch(conn, cid, NOW)
    got = log.gather(conn, cid, NOW)
    assert got["customer"] == {"id": cid, "name": "가온물산", "aliases": ["가온"]} and got["names"] == ["가온물산", "가온"]
    assert got["event"] == event.row and got["fails"] == {}
    assert _keys(got["log"]) == [("mail", "t1"), ("meeting", "m2"), ("site", "gaon-wms"), ("issue", str(shut)), ("mail", "t2"),
                                 ("meeting", "m1"), ("site", "gaon-wms"), ("site", "gaon-wms")]
    assert [r["meta"] for r in got["log"]] == [
        "배 과장이 보냄 · 3통", "배 과장 · 정리 중", "v2.4.0 · gaon-wms", f"#{shut} 닫음", "내가 보냄", "배 과장",
        "거둬들였다 · v2.4.0 · gaon-wms", "보냈는지 적히지 않았다 · v2.4.0 · gaon-wms"]
    assert [r["url"] for r in got["log"][:4]] == ["https://mail.example.com/t1", "/meetings/m2", "/code/gaon-wms/2026-12-21", f"/issues/{shut}"]
    assert [r["out"] for r in got["log"][:4]] == [True, False, False, False]
    assert [r["why"] for r in got["log"][:4]] == ["title", "title", "hand", "title"]
    assert got["sites"] == [{"site": "gaon-wms", "n": 3, "last": "2026-12-21"}]


def test_nothing_is_there_without_plugins(conn):
    iid = _issue(conn, "가온물산 수량표")
    got = log.gather(conn, _cid(conn), NOW)
    assert _open(got) == [("issue", iid)]
    assert (got["event"], got["unknown"], got["reply"], got["log"], got["sites"], got["fails"]) == (None, [], [], [], [], {})
    assert got["mail"] == {"state": "off", "at": "", "err": "", "stale": False} and got["more_from"] == ""
    assert log.mail_stale(conn, _cid(conn), NOW) is False


def test_projects_carry_the_next_date(conn):
    pid = tracker.project_create(conn, "gaon-wms", "가온물산 창고 단말")
    tracker.project_create(conn, "maru", "마루운수 배차")
    for label, due in (("지난 것", "2026-12-01"), ("2차", "2027-02-01"), ("1차 교체", "2026-12-30")):
        tracker.milestone_add(conn, pid, label, due)
    got = log.gather(conn, _cid(conn), NOW)["projects"]
    assert got == [{"key": "gaon-wms", "name": "가온물산 창고 단말", "state": "active", "next": {"label": "1차 교체", "due": "2026-12-30"}}]


def test_dropped_rows_of_this_customer(conn, notes, mail):
    cid = _cid(conn)
    customer.fix(conn, "issue", "7", 0, "가온물산 옛 일", cid)
    assert log.gather(conn, cid, NOW)["dropped"] == [{"kind": "issue", "key": "7", "title": "가온물산 옛 일", "at": ""}]
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    mail.add("t1", "가온물산 견적", "2026-12-28T16:20")
    log.mail_fetch(conn, cid)
    customer.fix(conn, "meeting", "m1", 0, "가온물산 통화", cid)
    customer.fix(conn, "mail", "t1", 0, "가온물산 견적", cid)
    when = {d["kind"]: d["at"] for d in log.gather(conn, cid, NOW)["dropped"]}
    assert when == {"issue": "", "meeting": "2026-12-18T10:00", "mail": "2026-12-28T16:20"}
    assert log.gather(conn, _cid(conn, "마루운수"), NOW)["dropped"] == []


def test_dropped_parts_of_a_joined_meeting_are_not_listed(conn, notes):
    """나뉜 회의록 둘을 뺀 채 합치면 합친 것도 빠진다(`customer.inherit`) — 뺀 기록에는 합친 것 한 줄만 선다. 나뉜 것은 되돌릴 자리가 없다."""
    cid = _cid(conn)
    for mid in ("m1", "m2", "j"):
        customer.fix(conn, "meeting", mid, 0, "가온물산 통화", cid)
    customer.fix(conn, "issue", "m1", 0, "열쇠만 같은 이슈", cid)
    notes.add("j", "2026-12-18T10:00", "가온물산 통화", parts=("m1", "m2"))
    assert sorted((d["kind"], d["key"]) for d in log.gather(conn, cid, NOW)["dropped"]) == [("issue", "m1"), ("meeting", "j")]


# ── 이슈 ───────────────────────────────────────────────────────────────

def test_open_issue_is_not_in_the_log(conn):
    live, shut = _issue(conn, "가온물산 열린 일"), _issue(conn, "가온물산 닫힌 일", closed="2026-12-20T09:00:00")
    got = log.gather(conn, _cid(conn), NOW)
    assert _open(got) == [("issue", live)] and _keys(got["log"]) == [("issue", str(shut))]
    assert got["log"][0]["at"] == "2026-12-20T09:00:00"            # 닫은 때 — 고친 때가 아니다


def test_only_issues_a_person_asked_for(conn):
    for closed in ("", "2026-12-20T09:00:00"):
        _set(conn, _issue(conn, f"가온물산 자동 {closed}", closed), asker="auto")
        _set(conn, _issue(conn, f"가온물산 배치 {closed}", closed), src_kind="batch", asker="me")
        _issue(conn, f"가온물산 수리 {closed}", closed, tags=tracker.REPAIR_TAG)
    got = log.gather(conn, _cid(conn), NOW)
    assert got["open"] == [] and got["log"] == []


def test_sealed_old_number_is_left_out(conn):
    old, new = _issue(conn, "가온물산 올린 일", closed="2026-12-20T09:00:00"), _issue(conn, "가온물산 올린 일")
    _seal(conn, old, new)
    got = log.gather(conn, _cid(conn), NOW)
    assert _open(got) == [("issue", new)] and got["log"] == []


def test_colleague_is_named(conn):
    teamschema.ensure_tables(conn)
    tracker.setting_set(conn, "team.login", "seo")
    conn.execute("INSERT INTO team_person(login, name, disabled, updated) VALUES('hana', '한 대리', 0, ?)", (NOW,))
    mine, hers, bare = (_issue(conn, f"가온물산 {n}") for n in ("내 일", "동료 일", "이름 모름"))
    shut = _issue(conn, "가온물산 동료가 닫은 일", closed="2026-12-20T09:00:00")
    for iid, who in ((mine, "Seo"), (hers, "Hana"), (bare, "duri"), (shut, "hana")):
        _set(conn, iid, assignee=who)
    got = log.gather(conn, _cid(conn), NOW)
    assert {r["id"]: r["owner"] for r in got["open"]} == {mine: "", hers: "한 대리", bare: "duri"}
    assert got["log"][0]["meta"] == f"#{shut} 닫음 · 담당 한 대리"


def test_issue_stands_where_the_issue_book_says(conn, notes):
    """제목은 가온, 프로젝트는 마루면 가온에만 선다. 뺀 이슈는 할 일 줄로도 되살아나지 않는다."""
    gaon, maru = _cid(conn), _cid(conn, "마루운수")
    pid = tracker.project_create(conn, "maru", "마루운수 배차")
    both = _issue(conn, "가온물산 수량표", projects=(pid,))
    gone = _issue(conn, "입고 화면", source="meeting:m1#1")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("입고", act="issue", issue=gone))
    assert _open(log.gather(conn, gaon, NOW)) == [("issue", gone), ("issue", both)]
    assert _open(log.gather(conn, maru, NOW)) == []
    customer.fix(conn, "issue", str(gone), 0, "입고 화면", gaon)
    assert _open(log.gather(conn, gaon, NOW)) == [("issue", both)]


# ── 하기로 한 것 ────────────────────────────────────────────────────────

def test_todos_of_the_latest_meeting_and_picks_of_all(conn, notes):
    live = _issue(conn, "입고 화면", source="meeting:old#1")
    kept = _issue(conn, "보관한 일", source="meeting:old#2")
    _set(conn, kept, archived_until="2999-01-01")
    notes.add("old", "2026-12-04T10:00", "가온물산 점검", _item("이슈 된 것", act="issue", issue=live), _item("보관", act="issue", issue=kept),
              _item("옛 초안", act="reply"), _item("옛 모름"))
    notes.add("last", "2026-12-18T10:00", "가온물산 통화", _item("상대 것", g="ot", owner="배 과장"), _item("미정", g="un"), _item("내 것"),
              _item("끝남", done=True))
    got = log.gather(conn, _cid(conn), NOW)
    assert _open(got) == [("issue", live), ("todo", "보관"), ("todo", "옛 초안")]        # 이슈가 된 할 일은 이슈 줄 하나로 선다
    assert [(t["text"], t["who"]) for t in got["unknown"]] == [("내 것", "내 몫"), ("미정", "담당 미정"), ("상대 것", "배 과장")]
    first = got["unknown"][0]
    assert {k: first[k] for k in ("k", "mid", "g", "act", "at", "url")} == {
        "k": "내 것", "mid": "last", "g": "me", "act": "", "at": "2026-12-18T10:00", "url": "/meetings/last#pick"}


def test_story_todos_names_the_issues_that_stand_above(conn):
    live = _issue(conn, "입고 화면")
    got, above = log.story_todos(conn, [{"id": "m1", "at": "2026-12-18T10:00", "items": [_item("이슈", act="issue", issue=live), _item("끝", done=True)]}])
    assert above == {live} and [t["text"] for t in got["open"]] == ["이슈"] and [t["text"] for t in got["done"]] == ["끝"]


def test_story_todos_done_pick_is_closed_as_said(conn):
    """「끝났다」를 고른 줄은 끝난 칸이다 — 남은 이슈가 있어도 그 줄은 사람의 말을 따른다."""
    live = _issue(conn, "입고 화면")
    got, above = log.story_todos(conn, [{"id": "m1", "at": "2026-12-18T10:00", "items": [_item("통화", act="done", issue=live)]}])
    assert above == set() and got["open"] == [] == got["unknown"]
    assert [(t["text"], t["note"], t["issue"], t["act"]) for t in got["done"]] == [("통화", "끝났다고 적었다", 0, "done")]


# ── 메일 ───────────────────────────────────────────────────────────────

def _gather_mail(conn, mail):
    log.mail_fetch(conn, _cid(conn), NOW)
    return log.gather(conn, _cid(conn), NOW)


def test_reply_is_what_the_customer_said_last(conn, mail):
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    mail.add("t2", "가온 보냄", "2026-12-29T09:00:00", mine=True)
    mail.add("t3", "가온 사내", "2026-12-29T08:00:00", own=True)
    mail.add("t4", "가온 접수 알림", "2026-12-29T07:00:00", auto=True)
    mail.add("t5", "가온 2주 안", "2026-12-16T12:00:00")
    mail.add("t6", "가온 2주 전", "2026-12-16T11:59:59")
    got = _gather_mail(conn, mail)
    assert [r["key"] for r in got["reply"]] == ["t1", "t5"] and len(got["log"]) == 6
    assert got["reply"][0]["who"] == "배 과장" and got["reply"][0]["at"] == "2026-12-29T10:00:00"
    defaults.put(conn, "customer.reply_days", "0")
    assert log.gather(conn, _cid(conn), NOW)["reply"] == []


def test_quiet_mail_comes_back_when_they_write_again(conn, mail):
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    _gather_mail(conn, mail)
    log.quiet(conn, "t1", "2026-12-29T10:00:00")
    assert log.gather(conn, _cid(conn), NOW)["reply"] == []
    log.unquiet(conn, "t1", "2026-12-29T10:00:00")
    assert len(log.gather(conn, _cid(conn), NOW)["reply"]) == 1
    log.quiet(conn, "t1", "2026-12-29T10:00:00")
    mail.rows[0]["at"] = "2026-12-29T11:00:00"
    assert [r["key"] for r in _gather_mail(conn, mail)["reply"]] == ["t1"]


def test_mail_is_judged_when_read(conn, mail):
    """받은 것은 그대로 두고 읽을 때 이름표로 가린다 — 뺀 메일과 이름이 둘인 제목은 안 서고, 되돌리면 다시 받지 않아도 돌아온다."""
    cid = _cid(conn)
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    mail.add("t2", "가온·마루 합동 시연", "2026-12-29T09:00:00")
    mail.add("t3", "딴 이야기", "2026-12-29T08:00:00")
    customer.fix(conn, "mail", "t1", 0, "가온 견적", cid)
    assert _gather_mail(conn, mail)["log"] == []
    customer.unfix(conn, "mail", "t1")
    got = log.gather(conn, cid, NOW)
    assert _keys(got["log"]) == [("mail", "t1")] and [r["key"] for r in got["reply"]] == ["t1"]


def test_more_from_only_at_the_limit(conn, mail):
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    mail.add("t2", "딴 이야기", "2026-08-06T10:00:00")
    assert _gather_mail(conn, mail)["more_from"] == ""
    mail.full = True
    assert _gather_mail(conn, mail)["more_from"] == "2026-08-06"
    assert mail.asked[0] == (["가온물산", "가온"], 365, 300)


def test_when_mail_is_stale(conn, mail):
    cid = _cid(conn)
    assert log.gather(conn, cid, NOW)["mail"] == {"state": "none", "at": "", "err": "", "stale": True}
    log.mail_fetch(conn, cid, NOW)
    assert log.gather(conn, cid, NOW)["mail"] == {"state": "ok", "at": NOW, "err": "", "stale": False}
    assert not log.mail_stale(conn, cid, "2026-12-30T12:29:59") and log.mail_stale(conn, cid, "2026-12-30T12:30:00")
    defaults.put(conn, "customer.mail_days", "30")
    assert log.mail_stale(conn, cid, NOW)
    log.mail_fetch(conn, cid, NOW)
    assert not log.mail_stale(conn, cid, NOW)
    customer.save(conn, cid, "가온물산", ["가온", "한들"])
    assert log.mail_stale(conn, cid, NOW) and log.mail_stale(conn, 999, NOW) is False


@pytest.mark.parametrize("err, said", [(RuntimeError("Gmail 이 20초 안에 답하지 않았다"), "Gmail 이 20초 안에 답하지 않았다"),
                                       (ValueError("가온물산 비밀"), log.MAIL_BROKE), (RuntimeError(), log.MAIL_BROKE)])
def test_failed_mail_keeps_what_was_received(conn, mail, capsys, err, said):
    cid = _cid(conn)
    mail.err = err
    assert _gather_mail(conn, mail)["mail"] == {"state": "fail", "at": "", "err": said, "stale": True}
    mail.err = None
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    assert _gather_mail(conn, mail)["mail"]["state"] == "ok"
    mail.err = err
    log.mail_fetch(conn, cid, "2026-12-30T13:00:00")
    got = log.gather(conn, cid, "2026-12-30T13:00:00")
    assert got["mail"] == {"state": "fail", "at": NOW, "err": said, "stale": True} and _keys(got["log"]) == [("mail", "t1")]
    assert "가온" not in capsys.readouterr().err


def test_mail_fetched_under_an_old_name_is_thrown_away(conn, mail):
    cid = _cid(conn)
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    mail.during = lambda: customer.save(conn, cid, "가온물산", ["한들"])
    log.mail_fetch(conn, cid, NOW)
    assert conn.execute("SELECT COUNT(*) FROM customer_mail").fetchone()[0] == 0
    mail.during = lambda: customer.remove(conn, cid)
    for mail.err in (None, RuntimeError("못 받았다")):
        log.mail_fetch(conn, cid, NOW)
        assert conn.execute("SELECT COUNT(*) FROM customer_mail").fetchone()[0] == 0
    assert log.gather(conn, cid, NOW) is None
    asked = len(mail.asked)
    log.mail_fetch(conn, cid, NOW)
    assert len(mail.asked) == asked


def test_late_failure_does_not_mark_newer_mail(conn, mail):
    cid = _cid(conn)

    def other():
        mail.during, mail.err = None, None
        log.mail_fetch(conn, cid, "2026-12-30T12:00:05")
        mail.err = RuntimeError("못 받았다")
    mail.during = other
    assert _gather_mail(conn, mail)["mail"] == {"state": "ok", "at": "2026-12-30T12:00:05", "err": "", "stale": False}


@pytest.mark.parametrize("change", ["names", "days"])
def test_old_fetch_time_does_not_stand_for_a_new_search(conn, mail, change):
    """이름이 바뀌거나 날 수가 늘면 앞에 받은 때와 범위는 지금 찾는 것의 것이 아니다. 새로 받기가 져도 옛 때가 돌아오지 않는다."""
    cid = _cid(conn)
    defaults.put(conn, "customer.mail_days", "30")
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    mail.full = True
    assert _gather_mail(conn, mail)["more_from"] == "2026-12-29"
    if change == "names":
        customer.save(conn, cid, "가온물산", ["가온", "한들"])
    else:
        defaults.put(conn, "customer.mail_days", "90")
    got = log.gather(conn, cid, NOW)
    assert got["mail"] == {"state": "none", "at": "", "err": "", "stale": True} and got["more_from"] == ""
    assert _keys(got["log"]) == [("mail", "t1")]                     # 받아 둔 줄은 지금의 이름표로 다시 가려 선다
    mail.err = RuntimeError("못 받았다")
    for _ in range(2):
        log.mail_fetch(conn, cid, "2026-12-30T12:10:00")
        got = log.gather(conn, cid, "2026-12-30T12:10:00")
        assert got["mail"] == {"state": "fail", "at": "", "err": "못 받았다", "stale": True} and got["more_from"] == ""
        assert _keys(got["log"]) == [("mail", "t1")]
    mail.err = None
    log.mail_fetch(conn, cid, "2026-12-30T12:20:00")
    got = log.gather(conn, cid, "2026-12-30T12:20:00")
    assert got["mail"] == {"state": "ok", "at": "2026-12-30T12:20:00", "err": "", "stale": False} and got["more_from"] == "2026-12-29"


def test_failure_under_earlier_names_is_not_said_of_the_new_ones(conn, mail):
    cid = _cid(conn)
    mail.err = RuntimeError("못 받았다")
    log.mail_fetch(conn, cid, NOW)
    customer.save(conn, cid, "가온물산", ["한들"])
    assert log.gather(conn, cid, NOW)["mail"] == {"state": "none", "at": "", "err": "", "stale": True}


def test_fewer_days_keep_the_fetch_time(conn, mail):
    cid = _cid(conn)
    _gather_mail(conn, mail)
    defaults.put(conn, "customer.mail_days", "30")
    assert log.gather(conn, cid, NOW)["mail"] == {"state": "ok", "at": NOW, "err": "", "stale": True}
    mail.err = RuntimeError("못 받았다")
    log.mail_fetch(conn, cid, "2026-12-30T12:10:00")
    assert log.gather(conn, cid, NOW)["mail"] == {"state": "fail", "at": NOW, "err": "못 받았다", "stale": True}


def test_late_success_does_not_overwrite_newer_mail(conn, mail):
    cid = _cid(conn)
    mail.add("t2", "가온 새 글", "2026-12-30T11:00:00")

    def other():
        mail.during = None
        log.mail_fetch(conn, cid, "2026-12-30T12:00:05")
        mail.rows = []
        mail.add("t1", "가온 옛 글", "2026-12-29T10:00:00")
    mail.during = other
    got = _gather_mail(conn, mail)
    assert got["mail"]["at"] == "2026-12-30T12:00:05" and _keys(got["log"]) == [("mail", "t2")]


def test_broken_availability_does_not_raise(conn, mail, monkeypatch, capsys):
    monkeypatch.setattr(mail, "available", _boom)
    assert log.mail_stale(conn, _cid(conn), NOW) is False
    log.mail_fetch(conn, _cid(conn), NOW)
    assert mail.asked == []
    said = capsys.readouterr().err
    assert "ValueError" in said and "가온" not in said


def test_stored_row_missing_a_field_drops_only_that_customers_mail(conn, notes, mail):
    cid, maru = _cid(conn), _cid(conn, "마루운수")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    log.mail_fetch(conn, cid, NOW)
    mail.rows = []
    mail.add("t2", "마루 견적", "2026-12-29T10:00:00")
    log.mail_fetch(conn, maru, NOW)
    conn.execute("UPDATE customer_mail SET rows=? WHERE customer_id=?", (json.dumps([{"key": "t1", "title": "가온 견적"}]), cid))
    conn.commit()
    got = log.gather(conn, cid, NOW)
    assert got["fails"] == {"mail": log.FAILS["mail"]} and got["mail"]["state"] == "fail"
    assert _keys(got["log"]) == [("meeting", "m1")] and got["reply"] == []
    rows = {r["id"]: (r["mail"], r["fails"], r["last"]["kind"]) for r in log.overview(conn, NOW)}
    assert rows == {cid: ("fail", ["mail"], "meeting"), maru: ("ok", [], "mail")}


# ── 못 읽은 때 ──────────────────────────────────────────────────────────

def _boom(*_a, **_k):
    raise ValueError("가온물산 비밀 제목")


def test_one_failure_leaves_the_rest(conn, notes, mail, sites, event, monkeypatch, capsys):
    cid = _cid(conn)
    live = _issue(conn, "가온물산 열린 일")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("고른 것", act="issue", issue=live), _item("모름"))
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00")
    customer.fix(conn, "site", "gaon-wms", cid)
    sites.add("gaon-wms", "2026-12-21")
    log.mail_fetch(conn, cid, NOW)
    whole = log.gather(conn, cid, NOW)
    assert whole["fails"] == {} and len(whole["log"]) == 3
    for box, name, kind in ((notes, "titles", "meeting"), (notes, "sheets", "meeting"), (sites, "rows", "site"), (event, "next", "event"),
                            (mail, "available", "mail"), (customer, "IssueBook", "issue"), (tracker, "project_list", "project")):
        with monkeypatch.context() as m:
            m.setattr(box, name, _boom)
            got = log.gather(conn, cid, NOW)
        assert list(got["fails"]) == [kind] and got["fails"][kind]
        assert _keys(got["log"]) == [k for k in _keys(whole["log"]) if k[0] != kind]
        if kind == "issue":
            assert _open(got) == [("todo", "고른 것")]        # 이슈 줄이 없으니 할 일 줄이 그것을 말한다
        else:
            assert _open(got) == [("issue", live)]
        assert bool(got["unknown"]) is (kind != "meeting")
        assert got["mail"]["state"] == ("fail" if kind == "mail" else "ok")
    said = capsys.readouterr().err
    assert "ValueError" in said and "가온" not in said and "비밀" not in said


def test_the_providers_own_words_about_deliveries(conn, sites, monkeypatch):
    def rows():
        raise RuntimeError("체크아웃이 없다")
    monkeypatch.setattr(sites, "rows", rows)
    assert log.gather(conn, _cid(conn), NOW)["fails"] == {"site": "체크아웃이 없다"}


# ── 묶기 ───────────────────────────────────────────────────────────────

def _lines(kinds):
    return [{"kind": {"i": "issue", "m": "meeting"}[k], "key": str(n), "at": f"2026-12-{30 - n:02}"} for n, k in enumerate(kinds)]


@pytest.mark.parametrize("kinds, run_min, want", [
    ("ii", 3, "ii"), ("iii", 3, "3"), ("iimi", 3, "iimi"), ("iiimiiii", 3, "3m4"), ("mii", 2, "m2"), ("iiii", 0, "iiii"), ("imi", 1, "imi"), ("", 3, ""),
])
def test_fold_runs(kinds, run_min, want):
    rows = _lines(kinds)
    got = log.fold_runs(rows, run_min)
    assert "".join(str(r["n"]) if r["kind"] == "run" else r["kind"][0] for r in got) == want
    assert [x for r in got for x in (r["rows"] if r["kind"] == "run" else [r])] == rows


def test_fold_run_spans_its_rows():
    rows = _lines("iii")
    assert log.fold_runs(rows, 3) == [{"kind": "run", "at": "2026-12-30", "until": "2026-12-28", "n": 3, "rows": rows}]


# ── 목록의 수 ───────────────────────────────────────────────────────────

def test_overview_counts_what_the_screen_shows(conn, notes, mail, sites):
    customer.save(conn, 0, "도담제약", [])
    gaon, maru = _cid(conn), _cid(conn, "마루운수")
    live = _issue(conn, "가온물산 열린 일")
    _issue(conn, "마루운수 닫힌 일", closed="2026-12-22T09:00:00")
    notes.add("a1", "2026-12-04T10:00", "가온물산 점검", _item("옛 초안", act="reply"), _item("옛 모름"))
    notes.add("a2", "2026-12-18T10:00", "가온물산 통화", _item("고름", act="issue", issue=live), _item("모름"), _item("모름 둘"))
    notes.add("b1", "2026-12-11T10:00", "마루운수 통화", _item("모름"))
    notes.add("c1", "2026-12-23T10:00", "팀 회의", _item("모름"))
    mail.add("t1", "가온 견적", "2026-12-29T10:00:00", mine=True)
    log.mail_fetch(conn, gaon, NOW)
    notes.asked.clear()
    notes.listed = 0
    rows = log.overview(conn, NOW)
    assert (notes.listed, len(notes.asked), sorted(notes.asked[0])) == (1, 1, ["a1", "a2", "b1"]) and len(mail.asked) == 1
    assert [(r["name"], r["open"], r["unknown"]) for r in rows] == [("가온물산", 2, 2), ("마루운수", 0, 1), ("도담제약", 0, 0)]
    assert [r["last"] and (r["last"]["kind"], r["last"]["at"], r["last"]["mine"]) for r in rows] == [
        ("mail", "2026-12-29T10:00:00", True), ("issue", "2026-12-22T09:00:00", False), None]
    assert rows[0]["aliases"] == ["가온"] and rows[0]["fails"] == []
    assert [r["mail"] for r in rows] == ["ok", "none", "none"]
    for r in rows:
        assert {k: r[k] for k in ("open", "unknown", "last")} == log.tally(log.gather(conn, r["id"], NOW))
    assert maru in {r["id"] for r in rows}


def test_overview_says_what_it_could_not_read(conn, notes, monkeypatch):
    monkeypatch.setattr(notes, "titles", _boom)
    assert [r["fails"] for r in log.overview(conn, NOW)] == [["meeting"], ["meeting"]]


def test_overview_tells_failed_mail_from_no_record(conn, mail):
    def seen():
        return {r["name"]: (r["mail"], r["fails"], r["last"] and r["last"]["kind"]) for r in log.overview(conn, NOW)}
    never = ("none", [], None)
    assert seen() == {"가온물산": never, "마루운수": never}             # 한 번도 안 받았다
    mail.err = RuntimeError("못 받았다")
    log.mail_fetch(conn, _cid(conn), NOW)
    assert seen() == {"가온물산": ("fail", ["mail"], None), "마루운수": never}
    mail.err = None
    log.mail_fetch(conn, _cid(conn), NOW)
    assert seen() == {"가온물산": ("ok", [], None), "마루운수": never}
    mail.on = False
    assert seen() == {"가온물산": ("off", [], None), "마루운수": ("off", [], None)}


def test_meeting_without_a_time_stays_last(conn, notes):
    cid = _cid(conn)
    notes.add("m0", "", "가온물산 때 없는 회의", _item("모름"))
    got = log.gather(conn, cid, NOW)
    assert _keys(got["log"]) == [("meeting", "m0")] and got["log"][0]["at"] == ""
    assert log.tally(got)["last"] == {"kind": "meeting", "at": "", "mine": False, "own": False}
    shut = [_issue(conn, f"가온물산 일 {n}", closed=f"2026-12-2{n}T09:00:00") for n in (1, 2, 3)]
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    got = log.gather(conn, cid, NOW)
    assert _keys(got["log"]) == [("issue", str(i)) for i in reversed(shut)] + [("meeting", "m1"), ("meeting", "m0")]
    assert [r["kind"] for r in log.fold_runs(got["log"], 3)] == ["run", "meeting", "meeting"]
    assert [(r["name"], r["last"] and r["last"]["at"]) for r in log.overview(conn, NOW)] == [
        ("가온물산", "2026-12-23T09:00:00"), ("마루운수", None)]


# ── 자리와 설정 ─────────────────────────────────────────────────────────

def test_provider_slots():
    slots = plugin_registry.PROVIDER_SLOTS
    assert (slots["customer_mail"], slots["customer_event"], slots["deliveries"]) == (("available", "fetch"), ("next",), ("rows",))


@pytest.mark.parametrize("key, factory", [("run_min", 3), ("rows", 20), ("mail_days", 365), ("reply_days", 14)])
def test_settings(conn, key, factory):
    if key in ("run_min", "rows"):
        assert log.gather(conn, _cid(conn), NOW)[key] == factory
    assert defaults.get(conn, f"customer.{key}") == factory and defaults.spec(f"customer.{key}").group == "customer"


def test_overview_puts_recordless_customers_last(conn, notes):
    customer.save(conn, 0, "도담제약", [])
    notes.add("m0", "", "가온물산 때 없는 회의", _item("모름"))       # 때가 빈 기록만 있어도 기록이 없는 고객보다 앞이다
    notes.add("m1", "2026-13-45", "마루운수 틀린 때")
    assert [(r["name"], bool(r["last"])) for r in log.overview(conn, NOW)] == [
        ("가온물산", True), ("마루운수", True), ("도담제약", False)]
    notes.add("m2", "2026-12-18T10:00", "마루운수 통화")
    assert [r["name"] for r in log.overview(conn, NOW)] == ["마루운수", "가온물산", "도담제약"]


def test_overview_reads_only_the_asked_customers(conn, notes):
    notes.add("a1", "2026-12-18T10:00", "가온물산 통화", _item("모름"))
    notes.add("b1", "2026-12-11T10:00", "마루운수 통화", _item("모름"))
    got = log.overview(conn, NOW, cids=[_cid(conn, "마루운수")])
    assert [(r["name"], r["unknown"]) for r in got] == [("마루운수", 1)] and notes.asked == [["b1"]]


def test_overview_collects_sites_nobody_owns(conn, sites):
    customer.save(conn, 0, "도담제약", [])
    customer.fix(conn, "site", "gaon-wms", _cid(conn))
    customer.fix(conn, "site", "demo-kiosk", 0)                       # 사람이 고객이 아니라고 한 사이트는 다시 묻지 않는다
    for site, at in (("gaon-wms", "2026-12-21"), ("demo-kiosk", "2026-12-20"), ("srn-app", "2026-12-01"),
                     ("srn-app", "2026-12-11"), ("mr-dispatch", "2026-11-05"), ("마루-pda", "2026-12-05")):
        sites.add(site, at)
    free = {}
    log.overview(conn, NOW, free=free)
    assert free == {"srn-app": ["2026-12-01", "2026-12-11"], "mr-dispatch": ["2026-11-05"]}


def test_overview_without_customers_reads_nothing(conn, notes, sites):
    for c in customer.book(conn).all():
        customer.remove(conn, c["id"])
    sites.add("srn-app", "2026-12-11")
    free = {}
    assert log.overview(conn, NOW, free=free) == [] and free == {} and notes.listed == 0
