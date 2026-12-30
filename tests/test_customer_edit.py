"""고객 화면의 고치기와 끝내기(이슈 #20796, `customer_edit`) — 주소마다의 거절과, 고친 것이 한 걸음씩 되돌아오는지."""
import html
import json
import re
import sqlite3

import pytest

import console
import customer
import customer_edit
import customer_log
import customer_page
import migrate
import newissue
import plugin_registry
import tracker
from helpers import LiveConsole
from test_customer_log import (_cid, _issue, _item, bare, conn, event, mail, notes, sites)  # noqa: F401

NOW = "2026-12-30T12:00:00"
BAD = "가온물산 <b>\"'</template></textarea><script>"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """누를 때마다 1초씩 간다."""
    tick = iter(range(10, 60))
    monkeypatch.setattr(tracker, "_now", lambda: f"2026-12-30T12:00:{next(tick, 59)}")


def _post(path, **form):
    code, body, go = customer_edit.post("/customers/" + path, {k: [str(v)] for k, v in form.items()})
    return code, json.loads(body), go


def _fix(cid, kind, key, to, **more):
    code, got, _go = _post(f"{cid}/fix", kind=kind, key=key, to=to, **more)
    assert code == 200, got
    return got


def _get(path, **q):
    return customer_edit.panel("/customers/" + path, {k: [str(v)] for k, v in q.items()})


def _held(conn, iid, notes=()):
    book = customer.book(conn)
    return customer.IssueBook(conn, book, {m["id"]: m["text"] for m in notes}).of(tracker.get(conn, iid))[0]


def _project(conn, key, name):
    return tracker.project_create(conn, key, name)


def _both(conn):
    """가온물산과 마루운수의 프로젝트에 함께 단 이슈."""
    iid = _issue(conn, "단말 수량표를 고친다")
    for key, name in (("gaon", "가온물산 구축"), ("maru", "마루운수 구축")):
        conn.execute("INSERT INTO issue_project(issue_id, project_id) VALUES(?,?)", (iid, _project(conn, key, name)))
    conn.commit()
    assert _held(conn, iid) == (_cid(conn), _cid(conn, "마루운수"))
    return iid


@pytest.fixture
def things(conn, notes, mail, sites):
    """종류마다 가온물산의 것 하나 — `{종류: 열쇠}`."""
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("초안을 보낸다"))
    mail.add("t1", "가온물산 단말 목록", "2026-12-28T16:20:00")
    sites.add("가온물산", "2026-12-01")
    customer_log.mail_fetch(conn, _cid(conn))
    return {"meeting": "m1", "mail": "t1", "site": "가온물산", "issue": str(_issue(conn, "가온물산 수량표"))}


def _now_of(conn, kind, key, cid):
    return customer_edit.Thing(conn, kind, key, cid).look(conn)[0]


# ── 고치기 ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("kind", ["meeting", "issue", "mail", "site"])
def test_removed_then_undone(conn, things, kind):
    cid, key = _cid(conn), things[kind]
    got = _fix(cid, kind, key, 0)
    assert got["ok"] and got["held"] == [] and _now_of(conn, kind, key, cid) == ()
    assert [(d["kind"], d["key"]) for d in customer.dropped(conn)[cid]] == [(kind, key)]
    assert _fix(cid, kind, key, 0)["why"] == customer_edit.CHANGED              # 두 번 누른 둘째
    assert _fix(cid, kind, key, "", undo=got["undo"]) == {"ok": True, "why": "", **({} if kind == "mail" else {"held": [{"id": cid, "name": "가온물산"}]})}
    assert _now_of(conn, kind, key, cid) == (cid,) and customer.dropped(conn) == {}
    assert not _fix(cid, kind, key, "", undo=got["undo"])["ok"]                 # 한 번만이다


@pytest.mark.parametrize("kind", ["meeting", "issue", "site"])
def test_moved_back_and_undone(conn, things, kind):
    cid, maru, key = _cid(conn), _cid(conn, "마루운수"), things[kind]
    got = _fix(cid, kind, key, maru)
    assert got["held"] == [{"id": maru, "name": "마루운수"}] and _now_of(conn, kind, key, cid) == (maru,)
    assert _fix(cid, kind, key, maru)["why"] == customer_edit.CHANGED
    assert _fix(maru, kind, key, cid)["ok"] and customer.fixed(conn, kind, key) is None        # 저절로 정해지는 고객이면 줄을 걷는다
    assert not _fix(cid, kind, key, "", undo=got["undo"])["ok"]                 # 그 고치기가 적은 줄이 아니다
    got = _fix(cid, kind, key, maru)                                            # 다시 옮기고 되돌리면 처음 고객이다
    assert got["held"][0]["id"] == maru 
    back = _fix(maru, kind, key, "", undo=got["undo"])
    assert back["ok"] and [h["id"] for h in back["held"]] == [cid] and _now_of(conn, kind, key, cid) == (cid,)


def test_mail_never_moves(conn, things):
    code, got, _go = _post(f"{_cid(conn)}/fix", kind="mail", key="t1", to=_cid(conn, "마루운수"))
    assert code == 400 and not got["ok"] and customer.fixed(conn, "mail", "t1") is None
    undo = _fix(_cid(conn), "mail", "t1", 0)["undo"]
    mac, body = undo.split(".", 1)
    said = json.loads(body)
    said[2] = [_cid(conn, "마루운수"), 0, "", NOW]                               # 되돌리기로 옮기는 길도 없다
    assert not _fix(_cid(conn), "mail", "t1", "", undo=f"{mac}.{json.dumps(said)}")["ok"]


def test_issue_of_two_comes_back_one_step_at_a_time(conn):
    iid, gaon, maru = _both(conn), _cid(conn), _cid(conn, "마루운수")
    one = _fix(gaon, "issue", iid, 0)
    assert one["held"] == [{"id": maru, "name": "마루운수"}] and customer.fixed(conn, "issue", str(iid))[:2] == [maru, gaon]
    two = _fix(maru, "issue", iid, 0)
    assert two["held"] == [] and customer.fixed(conn, "issue", str(iid))[:2] == [0, maru]
    assert not _fix(gaon, "issue", iid, "", undo=one["undo"])["ok"], "뒤의 고치기부터 되돌린다"
    assert _fix(maru, "issue", iid, "", undo=two["undo"])["ok"] and _held(conn, iid) == (maru,)
    assert _fix(gaon, "issue", iid, "", undo=one["undo"])["ok"] and _held(conn, iid) == (gaon, maru)


def test_dropped_list_puts_back_only_its_own(conn, things):
    cid, maru = _cid(conn), _cid(conn, "마루운수")
    _fix(cid, "meeting", "m1", 0)
    assert not _fix(maru, "meeting", "m1", "")["ok"]
    got = _fix(cid, "meeting", "m1", "")
    assert got["ok"] and _now_of(conn, "meeting", "m1", cid) == (cid,)
    assert got["held"] == [{"id": cid, "name": "가온물산"}] and customer.fixed(conn, "meeting", "m1") is None    # 저절로 정해지면 줄을 걷는다
    assert not _fix(cid, "meeting", "m1", "")["ok"]
    assert _fix(cid, "meeting", "m1", "", undo=got["undo"])["ok"] and _now_of(conn, "meeting", "m1", cid) == ()
    customer.fix(conn, "event", "e1", 0, "가온 점검", cid)                        # 여기서 못 고치는 종류도 뺀 기록에서는 되돌린다
    assert _fix(cid, "event", "e1", "")["ok"] and customer.fixed(conn, "event", "e1") is None


@pytest.mark.parametrize("kind", ["meeting", "site"])
def test_put_back_returns_a_record_linked_by_hand(conn, notes, sites, kind):
    notes.add("m2", "2026-12-20T10:00", "주간 회의")
    sites.add("abc", "2026-12-01")
    cid, key = _cid(conn), {"meeting": "m2", "site": "abc"}[kind]
    assert _fix(0, kind, key, cid)["ok"] and _fix(cid, kind, key, 0)["ok"]
    got = _fix(cid, kind, key, "")
    assert got["held"] == [{"id": cid, "name": "가온물산"}] and _now_of(conn, kind, key, cid) == (cid,)
    assert _fix(cid, kind, key, "", undo=got["undo"])["ok"] and _now_of(conn, kind, key, cid) == ()


def test_put_back_beats_a_title_that_now_names_another(conn):
    cid, iid = _cid(conn), _issue(conn, "가온물산 수량표")
    _fix(cid, "issue", iid, 0)
    conn.execute("UPDATE issue SET title=? WHERE id=?", ("마루운수 수량표", iid))
    conn.commit()
    assert _fix(cid, "issue", iid, "")["held"] == [{"id": cid, "name": "가온물산"}] and _held(conn, iid) == (cid,)


def test_put_back_of_an_issue_of_two(conn):
    iid, gaon, maru = _both(conn), _cid(conn), _cid(conn, "마루운수")
    _fix(gaon, "issue", iid, 0)
    assert [h["id"] for h in _fix(gaon, "issue", iid, "")["held"]] == [gaon, maru]        # 한쪽에서만 뺐으면 줄을 걷는다
    assert customer.fixed(conn, "issue", str(iid)) is None
    _fix(gaon, "issue", iid, 0), _fix(maru, "issue", iid, 0)
    assert _fix(maru, "issue", iid, "")["held"] == [{"id": maru, "name": "마루운수"}], "뺀 기록을 누른 고객에게만 돌아온다"


def test_put_back_of_a_record_that_is_gone_clears_the_line(conn):
    cid = _cid(conn)
    for kind, key in (("mail", "t9"), ("issue", "99999")):
        customer.fix(conn, kind, key, 0, "가온 점검", cid)
        assert _fix(cid, kind, key, "")["ok"] and customer.fixed(conn, kind, key) is None


@pytest.mark.parametrize("spoil", [lambda u: u[:-1], lambda u: u.replace("m1", "m9", 1), lambda u: u.split(".", 1)[1], lambda u: u.split(".", 1)[0],
                                   lambda u: "0" * 64 + u[64:], lambda u: "가.나", lambda u: "[" * 5000,
                                   lambda u: json.dumps(["meeting", "m1", None, json.loads(u.split(".", 1)[1])[3]])])
def test_forged_undo_is_refused(conn, things, spoil):
    cid = _cid(conn)
    undo = spoil(_fix(cid, "meeting", "m1", 0)["undo"])
    row = customer.fixed(conn, "meeting", "m1")
    got = _fix(cid, "meeting", "m1", "", undo=undo)
    assert not got["ok"] and got["why"] and customer.fixed(conn, "meeting", "m1") == row


@pytest.mark.parametrize("kind, key, before", [("project", "p", [0, 0, "", NOW]), ("meeting", "없는것", [0, 0, "가" * 10_001, NOW]),
                                               ("issue", "007", [0, 0, "", NOW])])
def test_undo_nobody_issued_writes_nothing(conn, things, kind, key, before):
    got = _fix(_cid(conn), kind, key, "", undo=json.dumps([kind, key, before, None], ensure_ascii=False))
    assert not got["ok"] and not conn.execute("SELECT 1 FROM customer_fix").fetchone()


def test_undo_of_one_record_is_not_taken_for_another(conn, things):
    cid = _cid(conn)
    undo = _fix(cid, "meeting", "m1", 0)["undo"]
    assert not _fix(cid, "site", "m1", "", undo=undo)["ok"] and not _fix(cid, "meeting", "m2", "", undo=undo)["ok"]


def test_undo_does_not_survive_a_restart(conn, things, monkeypatch):
    cid = _cid(conn)
    undo = _fix(cid, "meeting", "m1", 0)["undo"]
    monkeypatch.setattr(customer_edit, "_SECRET", b"x" * 32)                   # 다시 띄운 콘솔의 비밀
    assert "만료" in _fix(cid, "meeting", "m1", "", undo=undo)["why"] and _now_of(conn, "meeting", "m1", cid) == ()


def test_undo_is_refused_once_the_issue_moved_to_a_new_number(conn, things):
    cid, maru, iid = _cid(conn), _cid(conn, "마루운수"), things["issue"]
    _fix(cid, "issue", iid, maru)
    undo = _fix(maru, "issue", iid, cid)["undo"]                               # 적힌 줄이 없는 채라 앞뒤 견주기로는 안 걸린다
    migrate.ensure_map(conn)
    conn.execute("INSERT INTO migrate_map(kind, old_id, new_id, at) VALUES('seal', ?, ?, ?)", (int(iid), int(iid) + 500, NOW))
    conn.commit()
    assert "번호" in _fix(cid, "issue", iid, "", undo=undo)["why"] and customer.fixed(conn, "issue", iid) is None


def test_panel_that_saw_nobody_does_not_take_over(conn, notes):
    notes.add("m2", "2026-12-20T10:00", "주간 회의")
    cid, maru = _cid(conn), _cid(conn, "마루운수")
    assert _fix(0, "meeting", "m2", maru)["ok"]                                # 판을 연 뒤에 누가 정했다
    for of in (0, cid):
        assert _fix(of, "meeting", "m2", cid)["why"] == customer_edit.CHANGED
    assert _now_of(conn, "meeting", "m2", cid) == (maru,)


def test_choosing_a_holder_changes_nothing(conn, things):
    iid, gaon, maru = _both(conn), _cid(conn), _cid(conn, "마루운수")
    both = [{"id": gaon, "name": "가온물산"}, {"id": maru, "name": "마루운수"}]
    for to in (gaon, maru):
        assert _fix(gaon, "issue", iid, to) == {"ok": True, "why": "", "held": both}
    assert _fix(gaon, "meeting", "m1", gaon) == {"ok": True, "why": "", "held": both[:1]}
    assert not conn.execute("SELECT 1 FROM customer_fix").fetchone()


def test_the_write_lock_covers_the_look_and_the_write(conn, things, monkeypatch):
    """보고 적는 사이에 다른 연결이 못 쓴다 — `step`·`back` 의 `BEGIN IMMEDIATE` 를 빼면 진다."""
    cid, seen, real, other = _cid(conn), [], customer.fixed, tracker.connect()
    other.execute("PRAGMA busy_timeout=0")

    def fixed(c, *a):
        try:
            customer.fix(other, "meeting", "다른 것", 0)
            seen.append("wrote")
        except sqlite3.OperationalError:
            seen.append("locked")
        return real(c, *a)
    monkeypatch.setattr(customer, "fixed", fixed)
    got = _fix(cid, "meeting", "m1", 0)
    assert got["ok"] and set(seen) == {"locked"}
    seen.clear()
    assert _fix(cid, "meeting", "m1", "", undo=got["undo"])["ok"] and set(seen) == {"locked"}
    other.close()


@pytest.mark.parametrize("form", [dict(kind="meeting", key="없는것", to=0), dict(kind="issue", key="99999", to=0), dict(kind="issue", key="x", to=0),
                                  dict(kind="site", key="없는곳", to=0), dict(kind="mail", key="없음", to=0), dict(kind="event", key="e", to=0),
                                  dict(kind="project", key="p", to=0), dict(kind="x", key="e", to=0), dict(kind="meeting", key="", to=0),
                                  dict(kind="meeting", key="m1", to=999), dict(kind="meeting", key="m1", to="둘")])
def test_unknown_things_are_refused_in_place(conn, things, form):
    code, got, _go = _post(f"{_cid(conn)}/fix", **form)
    assert (code, got["ok"]) == (200, False) and got["why"] and not conn.execute("SELECT 1 FROM customer_fix").fetchone()


def test_customer_changed_meanwhile(conn, things):
    cid = _cid(conn)
    customer.save(conn, cid, "가온상사", [])
    for kind in ("meeting", "issue", "mail", "site"):
        assert _fix(cid, kind, things[kind], 0)["why"] == customer_edit.CHANGED


def test_deciding_for_the_first_time(conn, notes):
    notes.add("m2", "2026-12-20T10:00", "주간 회의")
    maru = _cid(conn, "마루운수")
    assert _post("0/fix", kind="meeting", key="m2", to=0)[1]["ok"] is False
    assert _post("0/fix", kind="meeting", key="m2", to=maru)[1]["held"] == [{"id": maru, "name": "마루운수"}]
    assert _post("0/fix", kind="meeting", key="m2", to=_cid(conn))[1]["why"] == customer_edit.CHANGED
    assert _post("0/quiet", thread="t", last="", on=0)[0] == _post("999/fix", kind="meeting", key="m2", to=0)[0] == 404


def test_broken_meetings_are_not_called_a_change(conn, notes, monkeypatch, capsys):
    iid = _issue(conn, "수량표를 고친다")
    monkeypatch.setattr(notes, "titles", lambda: 1 / 0)
    assert _fix(_cid(conn), "issue", iid, 0)["why"] == _fix(_cid(conn), "meeting", "m1", 0)["why"] == customer_log.FAILS["meeting"]
    assert set(capsys.readouterr().err.split("\n")) == {"[customer_edit] meeting: ZeroDivisionError", ""}


# ── 끝내기 ─────────────────────────────────────────────────────────────

def test_todo_goes_through_the_provider(conn, notes, monkeypatch):
    seen, kept = [], "이슈 #7 은 그새 손을 대서 남겨 두었다"
    notes.choose = lambda *a: seen.append(a[:3]) or {"ok": True, "why": "", "issue": 7, "rev": 3}
    notes.undo = lambda *a: seen.append(a[:3]) or {"ok": True, "why": kept}
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("초안을 보낸다"))
    cid = _cid(conn)
    assert _post(f"{cid}/todo", mid="m1", key="k", act="issue")[1] == {"ok": True, "why": "", "issue": 7, "rev": 3}
    assert _post(f"{cid}/todo/undo", mid="m1", key="k", rev=3)[1] == {"ok": True, "why": kept}
    assert seen == [("m1", "k", "issue"), ("m1", "k", 3)]
    for bad in (dict(act="reply"), dict(act=""), dict(key=""), dict(mid="m9")):
        assert not _post(f"{cid}/todo", **{"mid": "m1", "key": "k", "act": "done", **bad})[1]["ok"]
    for path in ("todo", "todo/undo"):
        assert _post(f"{_cid(conn, '마루운수')}/{path}", mid="m1", key="k", act="done", rev=3)[1]["why"] == customer_edit.CHANGED
    assert len(seen) == 2
    monkeypatch.delitem(plugin_registry.PROVIDERS, "meeting_sheet")
    for path in ("todo", "todo/undo"):
        assert _post(f"{cid}/{path}", mid="m1", key="k", act="done", rev=1)[1] == {"ok": False, "why": "회의록 기능이 꺼져 있다"}
    for to in (0, ""):
        assert _fix(cid, "meeting", "m1", to)["why"] == "회의록 기능이 꺼져 있다"


def test_quiet_needs_the_last_mail_the_person_saw(conn, things):
    cid = _cid(conn)

    def asks():
        return [r["key"] for r in customer_log.gather(conn, cid, NOW)["reply"]]
    assert asks() == ["t1"]
    assert "새 메일" in _post(f"{cid}/quiet", thread="t1", last="2026-12-27T10:00:00", on=1)[1]["why"] and asks() == ["t1"]
    assert _post(f"{cid}/quiet", thread="t1", last="2026-12-28T16:20:00", on=1)[1]["ok"] and asks() == []
    customer_log.quiet(conn, "t1", "2026-12-29T09:00:00")                       # 그새 더 새 글에 「답할 것이 없다」가 적혔다
    assert not _post(f"{cid}/quiet", thread="t1", last="2026-12-28T16:20:00", on=0)[1]["ok"]
    assert conn.execute("SELECT last_at FROM customer_mail_quiet").fetchone()[0] == "2026-12-29T09:00:00"
    customer_log.quiet(conn, "t1", "2026-12-28T16:20:00")
    assert _post(f"{cid}/quiet", thread="t1", last="2026-12-28T16:20:00", on=0)[1]["ok"] and asks() == ["t1"]
    assert not _post(f"{cid}/quiet", thread="t9", last="", on=1)[1]["ok"] and not _post(f"{cid}/quiet", thread="t1", last="", on=2)[1]["ok"]


# ── 이름과 빼기 ─────────────────────────────────────────────────────────

def test_save_and_delete(conn):
    code, got, _go = _post("save", cid=0, name="도담제약", aliases="도담\n도담 제약\n")
    assert code == 200 and got == {"ok": True, "why": "", "id": _cid(conn, "도담제약")}
    assert _post("save", cid=got["id"], name="도담제약", aliases="마루")[:2] == (200, {"ok": False, "why": "「마루」는 마루운수가 이미 쓴다"})
    at = f"{got['id']}/delete"
    assert not _post(at)[1]["ok"] and _cid(conn, "도담제약")
    assert _post(at, sure=1) == (200, {"ok": True, "why": ""}, "")
    assert _post(at, sure=1)[0] == 404 and customer_page.answer(f"/customers/{got['id']}", {}, "t")[0] == 404


def test_broken_table_never_says_a_name(conn, monkeypatch, capsys):
    monkeypatch.setattr(customer, "save", lambda *a: (_ for _ in ()).throw(RuntimeError("가온물산")))
    assert _post("save", cid=0, name="가온물산", aliases="")[1] == {"ok": False, "why": "적지 못했다"}
    assert capsys.readouterr().err == "[customer_edit] RuntimeError\n"


# ── 조각 ───────────────────────────────────────────────────────────────

def _buttons(got):
    """`[(주소의 고객, 보낼 고객, 글)]`."""
    return [(int(o), int(t), " ".join(html.unescape(re.sub("<[^>]+>", " ", body)).split()))
            for o, t, body in re.findall(r'data-of="(\d+)"[^>]*? data-to="(\d+)"[^>]*>(.*?)</button>', got)]


def test_pick_panel_puts_the_holder_first_and_removal_last(conn, things):
    maru, gaon = _cid(conn, "마루운수"), _cid(conn)
    customer.fix(conn, "meeting", "m1", maru)
    code, got = _get("pick", kind="meeting", key="m1")
    rows = _buttons(got)
    assert code == 200 and [r[:2] for r in rows] == [(maru, maru), (maru, gaon), (maru, 0)]
    assert rows[-1][2] == "delete_outline 고객 일이 아니다 어느 고객에도 안 선다. 회의록은 그대로다"
    iid = _issue(conn, "수량표")
    assert [r[:2] for r in _buttons(_get("pick", kind="issue", key=iid)[1])] == [(0, gaon), (0, maru)]             # 뺄 것이 없다
    assert [r[1:] for r in _buttons(_get("pick", kind="issue", key=_both(conn))[1])][-2:] == [
        (0, "delete_outline 가온물산 것이 아니다 이슈는 그대로다"), (0, "delete_outline 마루운수 것이 아니다 이슈는 그대로다")]
    assert _get("pick", kind="mail", key="t1")[0] == _get("pick", kind="x", key="t1")[0] == 404


def test_pick_panel_that_saw_nobody_posts_to_nobody(conn, notes):
    notes.add("m2", "2026-12-20T10:00", "주간 회의")
    assert [r[0] for r in _buttons(_get("pick", kind="meeting", key="m2")[1])] == [0, 0]


def test_pick_panel_without_names(conn, notes):
    notes.add("m1", "2026-12-18T10:00", "주간 회의")
    conn.execute("DELETE FROM customer"), conn.commit()
    got = _get("pick", kind="meeting", key="m1")[1]
    assert "고객 이름이 아직 없다" in got and 'href="/projects"' in got and "data-cu-fix" not in got


def test_missing_notes(conn, notes):
    for i in range(1, 8):
        notes.add(f"n{i}", f"2026-12-{i:02}T10:00", f"주간 회의 {i}")
    notes.add("mine", "2026-12-20T10:00", "가온물산 통화")
    notes.add("two", "2026-12-21T10:00", "가온물산과 마루운수")
    notes.add("no", "2026-12-22T10:00", "사내 점심")
    customer.fix(conn, "meeting", "no", 0)
    cid = _cid(conn)
    got = _get(f"{cid}/notes")[1]
    assert re.findall('data-key="(.*?)"', got) == ["two", "n7", "n6", "n5", "n4"] and "제목에 고객이 둘이다" in got and "더 옛것은" in got
    assert all(r[:2] == (0, cid) for r in _buttons(got))                       # 판이 본 고객은 없다
    assert re.findall('data-key="(.*?)"', _get(f"{cid}/notes", q="회의 1")[1]) == ["n1"]
    assert re.findall('data-key="(.*?)"', _get(f"{cid}/notes", q="점심")[1]) == ["no"]
    assert re.findall('data-key="(.*?)"', _get(f"{cid}/notes", q="12월 3일")[1]) == ["n3"]
    assert "맞는 회의록이 없다" in _get(f"{cid}/notes", q="없는 말")[1]
    assert _fix(0, "meeting", "n1", cid)["held"] == [{"id": cid, "name": "가온물산"}]
    assert _get("999/notes")[0] == 404


def test_sites_panel(conn, sites):
    cid, maru = _cid(conn), _cid(conn, "마루운수")
    for s in ("abc", "가온물산", "마루운수"):
        sites.add(s, "2026-12-01")
    got = _get(f"{cid}/sites")[1]
    assert re.findall('data-key="(.*?)"', got) == ["가온물산", "abc", "마루운수"]
    assert [r[:2] for r in _buttons(got)] == [(cid, 0), (0, cid), (maru, cid)]
    assert "지금 마루운수의 것. 누르면 옮겨 온다 · 1건" in got
    sites.rows = lambda: (_ for _ in ()).throw(RuntimeError("납품 기록을 못 열었다"))
    assert "납품 기록을 못 열었다" in _get(f"{cid}/sites")[1]
    assert _fix(0, "site", "abc", cid)["why"] == "납품 기록을 못 열었다"


def test_hostile_text_stays_text(conn, notes, sites):
    cid = customer.save(conn, 0, BAD, [BAD + "둘"])
    notes.add('m"<i>', "2026-12-18T10:00", BAD[4:])
    sites.add(BAD, "2026-12-01")
    pages = [_get("pick", kind="site", key=BAD)[1], _get("pick", kind="meeting", key='m"<i>')[1], _get(f"{cid}/notes", q=BAD[4:])[1],
             _get(f"{cid}/sites")[1], customer_page.name_form({"id": cid, "name": BAD, "aliases": [BAD]}, "t", "/customers/save"),
             customer_page.delete_page(f"/customers/{cid}/delete", {}, "t")[1].split("<form class=\"card cu-card")[1].split("</form>")[0],
             newissue.frag("t", {"customer": [str(cid)]})[1].split('name="text"')[1].split("</textarea>")[0]]
    for got in pages:
        assert "<b>" not in got and "<i>" not in got and "</template>" not in got and "<script" not in got and "&lt;b&gt;" in got


# ── 새 이슈 창 ──────────────────────────────────────────────────────────

def test_new_issue_starts_with_the_customer(conn):
    cid, plain = _cid(conn), newissue.frag("t", {})[1]
    got = newissue.frag("t", {"customer": [str(cid)]})[1]
    assert ">가온물산 </textarea>" in got and "data-ni-seed" in got and 'name="project"' not in got
    pid = _project(conn, "gaon", "가온물산 구축")
    _project(conn, "maru", "마루운수 구축")
    got = newissue.frag("t", {"customer": [str(cid)]})[1]
    assert re.findall('name="project" value="(\\d+)" checked', got) == [str(pid)] and got.count('name="project"') == 1
    conn.execute("UPDATE project SET team=1 WHERE id=?", (pid,))
    conn.commit()
    assert 'name="project"' not in newissue.frag("t", {"customer": [str(cid)]})[1], "팀 프로젝트는 고르지도 않았는데 고객 이름을 팀으로 보낸다"
    conn.execute("UPDATE project SET team=0 WHERE id=?", (pid,))
    conn.commit()
    _project(conn, "gaon2", "가온 유지보수")
    assert 'name="project"' not in newissue.frag("t", {"customer": [str(cid)]})[1]
    for odd in ("999", "x", ""):
        assert newissue.frag("t", {"customer": [odd]})[1] == plain


# ── 콘솔 ───────────────────────────────────────────────────────────────

def test_console_asks_for_the_token_and_keeps_names_out_of_the_log(conn, notes, monkeypatch, tmp_path):
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    monkeypatch.setattr(console, "_read_token", lambda: "tok")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    cid = _cid(conn)
    with LiveConsole() as c:
        for path in ("save", *(f"{cid}/{a}" for a in ("fix", "todo", "todo/undo", "quiet", "delete"))):
            st, _loc, body = c.post("/customers/" + path, {"sure": "1", "name": "몰래"})
            assert st == 403 and json.loads(body)["ok"] is False
        assert c.post(f"/customers/{cid}/nope", {}, token="tok")[0] == 404
        st, _loc, body = c.post(f"/customers/{cid}/fix", {"kind": "meeting", "key": "m1", "to": "0"}, token="tok")
        assert st == 200 and json.loads(body)["ok"]
        assert c.get(f"/customers/{cid}/notes?q=gaonsecret")[0] == 200
        for u in ("/search?q=gaonsecret", "/search/stream?q=gaonsecret&tab=issue"):
            c.get(u)
        assert "뺄까" in c.get(f"/customers/{cid}/delete")[1]
        st, loc, _b = c.post(f"/customers/{cid}/delete", {"sure": "1", "page": "1"}, token="tok")
        assert (st, loc) == (302, "/projects") and c.get(f"/customers/{cid}")[0] == 404
    said = log.read_text()
    assert "GET /search hdr" in said and "GET /search/stream hdr" in said
    assert f"GET /customers/{cid}/notes hdr" in said and "gaonsecret" not in said and "m1" not in said
