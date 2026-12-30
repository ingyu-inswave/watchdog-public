"""고객 하나의 화면(이슈 #20796, `customer_page`) — 자료는 `customer_log.gather` 가 모으고 여기서는 그 글과 자리만 잰다."""
import html
import re

import pytest

import customer
import customer_log
import customer_page
import plugin_registry
import tracker
from helpers import LiveConsole
from test_customer_log import (_cid, _issue, _item, _set, bare, conn, event, mail, notes, sites)  # noqa: F401

NOW = "2026-12-30T12:00:00"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    monkeypatch.setattr(tracker, "_now", lambda: NOW)


def _draw(conn, name="가온물산", **more):
    return customer_page.render(conn, _cid(conn, name), "tok", **more)


def _text(got):
    """눈에 보이는 글 — 판의 틀(`<template>`)과 아이콘만 든 단추는 뺀다."""
    got = re.sub(r'<template.*?</template>|<button[^>]*class="cu-ib.*?</button>', " ", got, flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", got)).split())


def _pane(got, kind="all"):
    """거르기 하나의 목록."""
    return got.split(f'data-cu-pane="{kind}"')[1].split("data-cu-pane=")[0].split("</section>")[0]


def _when(got, mode):
    """메일의 형편(`wait`·`lost`·`still`)이 `mode` 일 때 보이는 글."""
    out, depth, skip = [], 0, None
    for tag in re.findall(r"<[^>]+>|[^<]+", got):
        name = re.match(r"</?(\w+)", tag)
        if name and name[1] in ("br", "input"):
            continue
        if name and tag[1] != "/":
            depth += 1
            on = re.search(r'data-cu-on="([^"]*)"', tag)
            if on and skip is None and mode not in on[1].split():
                skip = depth
        elif name:
            if skip == depth:
                skip = None
            depth -= 1
        elif skip is None:
            out.append(tag)
    return " ".join(html.unescape(" ".join(out)).split())


# ── 안 끝난 것 ─────────────────────────────────────────────────────────

def test_open_card_stands_in_the_order_of_the_mockup(conn, notes, mail, event):
    iid = _issue(conn, "가온물산 창고별 단말 수량표를 새 배치에 맞게 고친다")
    _set(conn, iid, state="doing", updated="2026-12-23T10:00:00")
    event.row = {"id": "e", "title": "가온 단말 교체 점검", "start": "2026-12-30T14:00", "until": "2026-12-30T15:00", "allday": False,
                 "place": "본관 3층 회의실", "url": "/assist/meet/e"}
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("초안을 써서 보낸다", act="reply"), _item("음영 구역을 잰다"),
              _item("수령 날짜를 정한다", g="un"), _item("명단을 보내 준다", g="ot", owner="배 과장"))
    mail.add("t1", "가온물산 단말 목록", "2026-12-28T16:20", n=3)
    customer_log.mail_fetch(conn, _cid(conn))
    said = _text(_draw(conn).split("지난 기록")[0])
    assert said.startswith("안 끝난 것")
    marks = ["event 가온 단말 교체 점검 오늘 14:00 · 본관 3층 회의실 · 지난번 이야기 열기", "안 끝났다 2",
             f"가온물산 창고별 단말 수량표를 새 배치에 맞게 고친다 이슈 #{iid} · 진행 중 · 12월 23일에 움직임",
             "초안을 써서 보낸다 내 몫 · 회신 초안을 아직 안 썼다 · 12월 18일 회의", "끝났는지 적히지 않았다 3 · 내 몫 1 · 12월 18일 회의",
             "음영 구역을 잰다 내 몫", "수령 날짜를 정한다 담당 미정", "명단을 보내 준다 배 과장 몫", "답하지 않은 메일 1",
             "가온물산 단말 목록 배 과장이 보냄 · 3통 · 12월 28일"]
    at = [said.find(m) for m in marks]
    assert -1 not in at and at == sorted(at), dict(zip(marks, at))


def test_long_lists_fold_and_say_what_is_left(conn, notes, mail):
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", *(_item(f"내 일 {n}") for n in range(3)),
              *(_item(f"상대 일 {n}", g="ot", owner="배 과장") for n in range(3)))
    for n in range(4):
        mail.add(f"t{n}", f"가온물산 메일 {n}", f"2026-12-2{n}T10:00")
    customer_log.mail_fetch(conn, _cid(conn))
    got = _draw(conn)
    un = got.split('id="cu-f-un" hidden>')[1]
    assert "상대 일 0" in un.split("상대 몫 3개 더")[0] and "내 일 2" not in un
    assert "가온물산 메일 1" in got.split('id="cu-f-re" hidden>')[1].split("2개 더")[0]


def test_nothing_left_is_one_line_and_names_only_what_was_read(conn, notes, mail):
    customer_log.mail_fetch(conn, _cid(conn))
    assert "안 끝난 것 check_circle 열린 이슈, 적힌 할 일, 답하지 않은 메일이 없다" in _text(_draw(conn))


def test_empty_customer_with_every_plugin_off(conn):
    got = _text(_draw(conn))
    assert "열린 이슈가 없다" in got and "아직 모인 기록이 없다." in got and "가온물산, 가온" in got
    for word in ("메일", "납품", "할 일", "모른다", "프로젝트"):
        assert word not in got, word
    assert "회의록" not in got and 'data-cu-tpl="meeting"' not in _draw(conn)


def test_todo_keys_differ_between_the_two_lists(conn, notes):
    """열쇠를 잃은 할 일은 차례로 가른다 — 두 목록이 저마다 0 부터 센다."""
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("초안을 쓴다", k="", act="reply"), _item("음영 구역을 잰다", k=""))
    keys = re.findall(r'data-cu-id="(todo:[^"]*)"', _draw(conn))
    assert len(keys) == 2 == len(set(keys)), keys

    assert _draw(conn).count('data-k="todo"') == 2


def test_todo_with_nothing_to_do_is_not_a_button(conn, notes, monkeypatch):
    """고를 열쇠도 열 자리도 없는 할 일은 빈 판을 열지 않게 글로만 선다."""
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("음영 구역을 잰다", k=""))
    told = customer_log.story_todos
    monkeypatch.setattr(customer_log, "story_todos", lambda *a: ({b: [{**t, "url": ""} for t in rows] for b, rows in told(*a)[0].items()}, *told(*a)[1:]))
    line = re.search(r'<div class="cu-w" data-cu-id="todo:.*?</div></div>|<div class="cu-w" data-cu-id="todo:.*?</button></div>', _draw(conn))[0]
    assert "음영 구역을 잰다" in line and "<button" not in line


def test_reason_names_what_matched(conn, notes):
    """모은 까닭은 제목에서 걸린 이름을 그대로 든다 — 이름이 여럿인 고객에서 어느 것인지 알게."""
    notes.add("m1", "2026-12-18T10:00", "가온 주간 통화", _item("초안을 쓴다"))
    tracker.update(conn, _issue(conn, "가온물산 단말을 바꾼다"), state="done")
    got = _draw(conn)
    assert "제목의 「가온」을 보고 모았다" in got and "제목의 「가온물산」을 보고 모았다" in got and 'data-name="가온물산"' in got


# ── 못 읽었거나 늦을 때 ───────────────────────────────────────────────

def test_unread_kind_says_it_does_not_know(conn, notes, sites, monkeypatch):
    def boom(*_a):
        raise OSError("가온물산 자료")
    monkeypatch.setattr(notes, "titles", boom)
    monkeypatch.setattr(sites, "rows", boom)
    monkeypatch.setattr(customer_log, "_issues", boom)
    got = _text(_draw(conn))
    assert "회의에서 하기로 한 것이 남았는지 모른다 회의록을 못 읽었다" in got and "열린 이슈가 있는지 모른다 이슈를 못 읽었다" in got
    assert "회의록, 이슈를 못 읽어 여기 빠져 있다" in got and "납품 기록을 못 읽었다" in got
    assert " 없다" not in got.split("지난 기록")[0] and "이은 납품 사이트가 없다" not in got


def test_meetings_unread_leave_open_issues_unsaid(conn, notes, mail, monkeypatch):
    """회의록으로만 고객이 정해지는 이슈는 함께 빠진다 — 「열린 이슈가 없다」고 하지 않는다."""
    def boom(*_a):
        raise OSError("자료")
    monkeypatch.setattr(notes, "titles", boom)
    customer_log.mail_fetch(conn, _cid(conn))
    top = _draw(conn).split("지난 기록")[0]
    assert "답하지 않은 메일이 없다" in _text(top) and "열린 이슈가 없다" not in _text(top) and "열린 이슈," not in _text(top)


@pytest.mark.parametrize("broken", ["meeting", "issue", "site"])
def test_no_records_is_not_said_while_a_kind_is_unread(conn, notes, sites, monkeypatch, broken):
    def boom(*_a):
        raise OSError("자료")
    where = {"meeting": (notes, "titles"), "issue": (customer_log, "_issues"), "site": (sites, "rows")}[broken]
    monkeypatch.setattr(*where, boom)
    got = _draw(conn)
    assert "못 읽" in got and "아직 모인 기록이 없다" not in got


def test_no_records_is_said_only_after_the_mail_came(conn, mail):
    cid, none = _cid(conn), "아직 모인 기록이 없다"
    never = _draw(conn, fetch="always")
    assert all(none not in _when(never, mode) for mode in ("wait", "lost", "still"))
    customer_log.mail_fetch(conn, cid)
    got = _draw(conn, fetch="always")
    assert none in _when(got, "still") and none not in _when(got, "wait") and none not in _when(got, "lost")
    mail.err = RuntimeError("Gmail 이 답하지 않았다")
    customer_log.mail_fetch(conn, cid)
    assert none not in _when(_draw(conn), "still")


def test_renamed_with_mail_rows_standing_says_there_may_be_more(conn, mail):
    """이름을 바꾸면 받은 때는 모르는데 줄은 남는다 — 메일 줄 위에서 「빠져 있다」고 하지 않는다."""
    cid = _cid(conn)
    mail.add("t1", "가온물산 견적", "2026-12-28T10:00")
    customer_log.mail_fetch(conn, cid)
    customer.save(conn, cid, "가온물산", ["가온", "가온상사"])
    past = _when(_draw(conn), "still").split("지난 기록")[1]
    assert "가온물산 견적" in past and "빠져 있다" not in past and "메일을 아직 안 받아 여기 더 있는지 모른다" in past


@pytest.mark.parametrize("bad", ["2026-13-45T10:00:00", "내일쯤"])
def test_one_bad_time_empties_its_text_and_stands_last(conn, notes, mail, sites, event, bad):
    shut = [_issue(conn, f"가온물산 닫은 일 {n}", closed=f"2026-12-1{n}T10:00:00") for n in range(2)]
    _set(conn, shut[0], done_at=bad)
    old = _issue(conn, "가온물산 때 틀린 열린 일")
    _set(conn, old, updated=bad)
    new = _issue(conn, "가온물산 멀쩡한 열린 일")
    _set(conn, new, updated="2026-12-20T10:00:00")
    notes.add("m0", bad, "가온물산 때 틀린 회의", _item("옛 할 일"))
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", _item("음영 구역을 잰다"))
    mail.add("t0", "가온물산 때 틀린 메일", bad)
    mail.add("t1", "가온물산 견적", "2026-12-28T10:00")
    event.row = {"id": "e", "title": "가온 점검", "start": bad, "until": "", "allday": False, "place": "본관", "url": "/assist/meet/e"}
    customer_log.mail_fetch(conn, _cid(conn))
    got = _draw(conn)
    top, past = got.split("지난 기록")[0], _text(_pane(got))
    said = _text(top)
    assert "가온 점검 본관" in said and "음영 구역을 잰다" in said and "옛 할 일" not in said
    assert said.index("멀쩡한 열린 일") < said.index("때 틀린 열린 일") and "에 움직임" not in said.split("때 틀린 열린 일")[1].split("음영")[0]
    assert said.index("가온물산 견적") < said.index("가온물산 때 틀린 메일")
    for title in ("때 틀린 회의", "때 틀린 메일", "닫은 일 0"):
        assert past.index("가온물산 통화") < past.index(title) and past.index("가온물산 견적") < past.index(title), title
    assert bad not in _text(got) and 'class="cu-mon"></h3>' not in got


def test_bad_delivery_date_keeps_the_page(conn, sites):
    sites.add("gaon-wms", "2026-13-40", "틀린 판")
    customer.fix(conn, "site", "gaon-wms", _cid(conn))
    assert "틀린 판 납품" in _text(_pane(_draw(conn)))
    sites.add("gaon-wms", "2026-12-17", "멀쩡한 판")
    said = _text(_pane(_draw(conn)))
    assert said.index("멀쩡한 판") < said.index("틀린 판") and "2026-13-40" not in said


def test_a_run_with_a_bad_time_names_only_the_readable_date(conn):
    for n in range(3):
        _issue(conn, f"가온물산 일 {n}", closed="내일쯤" if n == 0 else f"2026-12-1{n}T10:00:00")
    assert "닫은 이슈 3건 expand_more 12월 12일 · 가온물산 일 2 외" in _text(_draw(conn))


def test_broken_name_table_leaves_a_page(conn, monkeypatch, capsys):
    cid = _cid(conn)

    def boom(*_a):
        raise OSError("가온물산 자료")
    monkeypatch.setattr(customer, "book", boom)
    code, body = customer_page.page(f"/customers/{cid}", {}, "tok")
    assert code == 200 and "고객</title>" in body and "기록을 못 읽었다" in body
    assert "가온" not in capsys.readouterr().err


def test_nothing_readable_leaves_the_name_and_a_way_back(conn, monkeypatch, capsys):
    def boom(*_a, **_k):
        raise OSError("가온물산 자료")
    monkeypatch.setattr(customer_log, "gather", boom)
    got = _draw(conn)
    assert "기록을 못 읽었다" in got and "data-cu-again" in got and 'id="cu"' in got
    err = capsys.readouterr().err
    assert "OSError" in err and "가온" not in err


def test_mail_says_what_it_knows_in_each_state(conn, mail, monkeypatch):
    cid = _cid(conn)
    first = _draw(conn, fetch="stale")
    assert 'data-mail="wait"' in first and "답하지 않은 메일 progress_activity 받는 중" in _when(first, "wait")
    assert "메일 받는 중" in _when(first, "wait") and "받는 중" not in _when(first, "lost")
    assert "답하지 않은 메일이 있는지 모른다 메일을 못 받았다. 관제소가 답하지 않았다 refresh 다시 받기" in _when(first, "lost")
    assert "답하지 않은 메일이 없다" not in first and 'data-mail="still"' in _draw(conn)
    mail.err = RuntimeError("Gmail 이 20초 안에 답하지 않았다")
    customer_log.mail_fetch(conn, cid)
    got = _when(_draw(conn), "still")
    assert "답하지 않은 메일이 있는지 모른다 메일을 못 받았다. Gmail 이 20초 안에 답하지 않았다" in got and "메일을 못 받아 여기 빠져 있다" in got
    mail.err = None
    mail.add("t1", "가온물산 단말 목록", "2026-12-28T16:20")
    customer_log.mail_fetch(conn, cid)
    ok = _draw(conn, fetch="stale")
    assert 'data-mail="still"' in ok and "답하지 않은 메일 1 · 14일 안" in _when(ok, "still") and "메일 12:00에 받음" in _when(ok, "still")
    assert 'data-mail="wait"' in _draw(conn, fetch="always")
    monkeypatch.setattr(tracker, "_now", lambda: "2026-12-31T09:00:00")
    late = _draw(conn, fetch="stale")
    assert "답하지 않은 메일 1 · 어제 12:00에 받은 것까지 progress_activity 새로 받는 중" in _when(late, "wait")
    mail.err = RuntimeError("Gmail 이 답하지 않았다")
    customer_log.mail_fetch(conn, cid)
    old = _when(_draw(conn), "still")
    assert "그 뒤에 온 메일은 모른다 메일을 새로 못 받았다. Gmail 이 답하지 않았다" in old and "메일은 어제 12:00에 받은 것까지" in old
    assert "빠져 있다" not in old and "가온물산 단말 목록" in old


def test_waiting_with_nothing_else_never_says_there_is_no_mail(conn, mail):
    customer_log.mail_fetch(conn, _cid(conn))
    got = _draw(conn, fetch="always")
    assert "열린 이슈가 없다" in _when(got, "wait") and "메일이 없다" not in _when(got, "wait")
    assert "열린 이슈와 답하지 않은 메일이 없다" in _when(got, "still")


def test_without_the_reply_list_the_retry_moves_down(conn, mail):
    """답하지 않은 메일을 안 두는 관제소(`customer.reply_days` 0)는 위 카드가 메일을 말하지 않고, 다시 받기는 「지난 기록」에 선다."""
    tracker.setting_set(conn, "customer.reply_days", "0")
    mail.err = RuntimeError("Gmail 이 답하지 않았다")
    customer_log.mail_fetch(conn, _cid(conn))
    top, past = _when(_draw(conn), "still").split("지난 기록")
    assert "메일" not in top and "메일을 못 받았다. Gmail 이 답하지 않았다 refresh 다시 받기" in past


def test_mail_never_fetched_is_not_none(conn, mail):
    got = _when(_draw(conn), "still")
    assert "답하지 않은 메일이 있는지 모른다 메일을 아직 안 받았다" in got and "메일을 아직 안 받아 여기 빠져 있다" in got


def test_ids_are_unique_and_folds_point_at_their_box(conn, notes, mail):
    """형편마다 글을 세 벌 그려도 접힌 자리는 하나다. 단추가 가리키는 상자가 늘 있다."""
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화", *(_item(f"내 일 {n}") for n in range(6)))
    for n in range(5):
        mail.add(f"t{n}", f"가온물산 메일 {n}", f"2026-12-2{n}T10:00")
        _issue(conn, f"가온물산 일 {n}", closed=f"2026-11-1{n}T10:00:00")
    customer.fix(conn, "issue", "99", 0, "가온물산 옛 일", was=_cid(conn))
    customer_log.mail_fetch(conn, _cid(conn))
    got = _draw(conn, fetch="always")
    ids = re.findall(r' id="([^"]+)"', got)
    assert len(ids) == len(set(ids)) and set(re.findall(r'aria-controls="([^"]+)"', got)) == {i for i in ids if i.startswith(("cu-f-", "cu-r-"))}
    assert len(re.findall(r'aria-controls=', got)) == 4


# ── 지난 기록 ──────────────────────────────────────────────────────────

def test_records_wear_months_dates_and_tails(conn, notes, mail, sites):
    shut = _issue(conn, "가온물산 라벨", closed="2026-11-20T10:00:00")
    notes.add("m1", "2026-12-18T10:00", "가온물산 통화")
    notes.add("m0", "", "가온물산 때 없는 회의")
    notes.add("m9", "2025-12-01T10:00", "가온물산 작년 회의")
    mail.add("t1", "가온물산 견적", "2026-12-29T10:00", mine=True, n=2)
    sites.add("gaon-wms", "2026-12-17T10:00", "정기 판", withdrawn=True, sent=False)
    sites.add("gaon-wms", "2026-12-16T10:00", "급한 판", sent=False)
    customer.fix(conn, "site", "gaon-wms", _cid(conn))
    customer_log.mail_fetch(conn, _cid(conn))
    said = _text(_pane(_draw(conn)))
    marks = ["12월 어제 mail 가온물산 견적 어제 · 메일 · 내가 보냄 · 2통", "12월 18일 mic 가온물산 통화 12월 18일 · 회의록 · 배 과장",
             "정기 판 12월 17일 · 납품 · 거둬들였다 · v2.4.0 · gaon-wms", "급한 판 12월 16일 · 납품 · 보냈는지 적히지 않았다 · v2.4.0",
             f"11월 11월 20일 tag 가온물산 라벨 11월 20일 · 이슈 · #{shut} 닫음", "2025년 12월", "가온물산 때 없는 회의 회의록 · 배 과장"]
    at = [said.find(m) for m in marks]
    assert -1 not in at and at == sorted(at), (dict(zip(marks, at)), said)
    assert "<b>거둬들였다</b>" in _draw(conn) and said.count("12월 12월") <= 1


def test_closed_issues_in_a_row_fold_into_one(conn, notes):
    for n in range(3):
        _issue(conn, f"가온물산 일 {n}", closed=f"2026-12-1{n}T10:00:00")
    notes.add("m1", "2026-12-01T10:00", "가온물산 통화")
    got = _draw(conn)
    run = got.split("data-cu-run")[1]
    assert "닫은 이슈 3건 expand_more 12월 10일 ~ 12월 12일 · 가온물산 일 2 외" in _text(got)
    assert 'aria-expanded="false"' in run and " hidden>" in run.split("가온물산 일 1")[0]


def test_twenty_lines_then_thirty_more_and_the_filter(conn, notes, monkeypatch):
    for n in range(28):
        notes.add(f"m{n:02}", f"2026-{12 - n // 10}-{28 - n % 10:02}T10:00", f"가온물산 회의 {n:02}")
    _issue(conn, "가온물산 라벨", closed="2026-12-30T10:00:00")
    got = _draw(conn)
    first, rest = _pane(got).split("data-cu-more", 1)
    assert "회의 18" in first and "회의 19" not in first and "11월 19일부터 9건" in _text(rest) and "data-cu-chunk hidden" in rest
    assert 'data-cu-pane="meeting" hidden' in got and _pane(got, "meeting").split("data-cu-more")[0].count('class="cu-w cu-has"') == 20
    assert "전체 회의록 28 이슈 1" in _text(got) and "제목에 이름이 없는 회의록은 빠져 있다" in _pane(got, "meeting")
    assert 'data-cu-pane="all" hidden' in _draw(conn, open_kind="issue") and 'data-cu-pane="all" hidden' not in _draw(conn, open_kind="site")
    more = _pane(got).split("data-cu-more", 1)[1]
    assert not re.search(r"cu-mon[^>]*>11월", more)              # 같은 달이 이어진다
    monkeypatch.setattr(notes, "rows", notes.rows[:5])
    assert "data-cu-kind" not in _draw(conn)


def test_mail_limit_is_said_at_the_very_end(conn, mail):
    mail.full = True
    mail.add("t1", "가온물산 견적", "2026-08-06T10:00")
    customer_log.mail_fetch(conn, _cid(conn))
    assert _text(_draw(conn)).split("모은 기준")[0].strip().endswith("메일은 8월 6일부터 보인다")


# ── 오른쪽 ─────────────────────────────────────────────────────────────

def test_projects_names_sites_and_what_was_taken_out(conn, sites, notes):
    pid = tracker.project_create(conn, "gaon", "가온물산 창고 단말")
    tracker.milestone_add(conn, pid, "1차 교체", "2027-01-11")
    sites.add("gaon-wms", "2026-12-17T10:00")
    customer.fix(conn, "site", "gaon-wms", _cid(conn))
    customer.fix(conn, "meeting", "m7", 0, "가온물산 <잘못> 통화", was=_cid(conn))
    notes.add("m8", "2026-12-18T10:00", "가온물산 다른 통화")
    customer.fix(conn, "meeting", "m8", 0, "가온물산 다른 통화", was=_cid(conn))
    got = _draw(conn)
    said = _text(got)
    assert 'href="/projects/gaon"' in got and "가온물산 창고 단말 진행 · 2027년 1월 11일 1차 교체 D-12" in said
    assert "가온물산, 가온 제목에 이 이름이 있으면 모은다" in said and "gaon-wms 이 사이트의 납품을 모은다" in said
    assert "뺀 기록 2건" in said and "가온물산 <잘못> 통화 되돌리기 · 회의록" in said and "가온물산 다른 통화 되돌리기 · 12월 18일 · 회의록" in said


# ── 글 가리기와 링크 ───────────────────────────────────────────────────

def test_hostile_words_stay_words(conn, notes, mail, sites, event):
    bad = '</template><script>x("1")</script>\'"&'
    customer.save(conn, 0, bad, [])
    cid = _cid(conn, bad)
    iid = _issue(conn, bad)
    _issue(conn, bad, closed="2026-12-20T10:00:00")
    notes.add('m"1', "2026-12-18T10:00", bad, _item(bad, g="ot", owner=bad))
    notes.rows[0][0]["who"] = bad
    mail.add('t"1', bad, "2026-12-28T10:00", who=bad)
    sites.add(bad, "2026-12-17T10:00", bad, tag=bad)
    customer.fix(conn, "site", bad, cid)
    customer.fix(conn, "mail", 'x"', 0, bad, was=cid)
    event.row = {"id": "e", "title": bad, "start": "2026-12-31T14:00", "until": "", "allday": True, "place": bad, "url": "/assist/meet/e"}
    customer_log.mail_fetch(conn, cid)
    got = customer_page.render(conn, cid, "tok")
    assert "<script" not in got and got.count("</template") == got.count("<template") == 7 and got.count(html.escape(bad)) > 8 and f"/issues/{iid}" in got
    assert "<script" not in customer_page.link(cid, bad) and f'href="/customers/{cid}"' in customer_page.link(cid, bad)


def test_hostile_name_stays_words_in_the_title(conn):
    bad = '</title><script>x("1")</script>'
    customer.save(conn, 0, bad, [])
    code, body = customer_page.page(f"/customers/{_cid(conn, bad)}", {}, "tok")
    assert code == 200 and '<script>x("1")' not in body and body.count("</title>") == 1


def test_only_outside_links_open_a_new_window(conn, mail, sites):
    mail.add("t1", "가온물산 견적", "2026-12-28T10:00")
    sites.add("gaon-wms", "2026-12-17T10:00", url="")
    customer.fix(conn, "site", "gaon-wms", _cid(conn))
    customer_log.mail_fetch(conn, _cid(conn))
    got = _draw(conn)
    for tag in re.findall(r"<a [^>]*>", got):
        assert ("mail.example.com" in tag) == ('target="_blank" rel="noopener"' in tag), tag
    assert 'href=""' not in got


# ── 주소 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", ["/customers/", "/customers/x", "/customers/٣", "/customers/99999", "/customers/-1", "/customers/" + "9" * 40,
                                  "/customers/1/zz"])
def test_unknown_customer_is_a_404_with_the_list(conn, path):
    code, body = customer_page.page(path, {}, "tok")
    assert code == 404 and "없는 고객이다" in body and 'href="/projects"' in body


def test_body_and_mail_addresses(conn, mail):
    cid = _cid(conn)
    mail.add("t1", "가온물산 견적", "2026-12-28T10:00")
    code, body = customer_page.fragment(f"/customers/{cid}/body", {}, "tok")
    assert code == 200 and body.startswith('<div id="cu"') and "가온물산 견적" not in body and mail.asked == []
    code, body = customer_page.mail_fragment(f"/customers/{cid}/mail", {}, "tok")
    assert code == 200 and body.startswith('<div id="cu"') and "가온물산 견적" in body and 'data-mail="still"' in body
    assert customer_page.fragment("/customers/99999/body", {}, "tok")[0] == 404 == customer_page.mail_fragment("/customers/99999/mail", {}, "tok")[0]


def test_live_console_serves_it_and_logs_only_the_number(conn, tmp_path, monkeypatch, capfd):
    import console
    log = tmp_path / "ops.log"
    monkeypatch.setattr(console, "OPS_LOG", str(log))
    cid = _cid(conn)
    with LiveConsole() as lc:
        code, body = lc.get(f"/customers/{cid}")
        assert code == 200 and "가온물산</title>" in body and "고객과 프로젝트" in body and 'data-ptr-go="/customers/' in body
        assert lc.get(f"/customers/{cid}/body")[0] == 200 and lc.get("/customers/99999")[0] == 404
    said = log.read_text(encoding="utf-8")
    assert f"/customers/{cid}" in said and "가온" not in said + capfd.readouterr().err


def test_customer_plugins_missing_from_core(conn):
    """핵심은 플러그인 자리로만 읽는다 — 자리가 비면 그 칸이 없다."""
    assert not any(plugin_registry.PROVIDERS.get(n) for n in ("meeting_sheet", "customer_mail"))
    assert "메일 다시 받기" not in customer_page.page(f"/customers/{_cid(conn)}", {}, "tok")[1]
