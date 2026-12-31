"""지난 회의의 요점과 할 일을 다른 화면에 내주는 제공자(`meetsheet.py`, 이슈 #20789)."""
import json
import os
import re
import sys

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pytest  # noqa: E402

import console  # noqa: E402,F401 — 켜진 플러그인을 싣는다
import customer  # noqa: E402
import join  # noqa: E402
import meetings  # noqa: E402
import meetsheet  # noqa: E402
import picks  # noqa: E402
import plugin_registry  # noqa: E402
import tracker  # noqa: E402
from test_picks import RAW, SIX, SUBJECT, _env, _mk, _notes, _path, _pick, conn  # noqa: E402,F401


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: set())


def _body(mid, text):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "notes.md"), "w", encoding="utf-8") as f:
        f.write(text)


def _meta(mid, **changes):
    meetings._write_meta(mid, {**meetings.load_meta(mid), **changes})


def _speakers(mid, names):
    with open(os.path.join(meetings.MEETINGS_DIR, mid, "speakers.json"), "w", encoding="utf-8") as f:
        json.dump({"status": "ok", "clusters": [{"name": n} for n in names]}, f)


def _sheet(mid, conn):
    got, = meetsheet.sheets([mid], conn)
    return got


def _decisions(conn, text):
    mid = _mk()
    _body(mid, text)
    return _sheet(mid, conn)["decisions"]


# ── 목록 ───────────────────────────────────────────────────────────────

def test_titles_newest_first_with_judging_text():
    recent = _mk()
    old = _mk()                                                       # 나중에 올렸지만 먼저 있었던 회의
    _meta(old, orig_name="통화녹음_250101_100000.m4a", subject="")
    _body(old, "# 새론식품 배송 앱 시험 통화\n\n요약\n")
    _speakers(recent, ["배 과장", "서지안", None])
    rows = meetsheet.titles()
    assert [r["id"] for r in rows] == [recent, old]
    assert rows[0] == {"id": recent, "at": rows[0]["at"], "title": SUBJECT, "text": f"통화 / {SUBJECT} / 회의",
                       "who": "배 과장 외 2", "ready": True, "parts": []}
    assert rows[0]["at"] == f"{recent[:4]}-{recent[4:6]}-{recent[6:8]}T{recent[9:11]}:{recent[11:13]}"
    assert (rows[1]["at"], rows[1]["title"], rows[1]["who"]) == ("2025-01-01T10:00", "새론식품 배송 앱 시험 통화", "")
    assert rows[1]["text"] == "통화 /  / 새론식품 배송 앱 시험 통화"


def test_a_joined_meeting_is_not_counted_beside_its_parts():
    a, b = _mk(), _mk()
    mid = join.make([a, b], launch=False)
    assert [(r["id"], r["parts"]) for r in meetsheet.titles()] == [(mid, [a, b])]
    assert {meetsheet.title(m)["id"] for m in (mid, a, b)} == {mid}       # 나뉜 것에서 만든 이슈의 고객도 합친 것을 따른다
    join.undo(mid)
    assert meetsheet.title(mid) is None and meetsheet.title(a)["id"] == a


def test_a_joined_meeting_names_what_went_inside(monkeypatch):
    one, two = [_mk(), _mk()], [_mk(), _mk()]
    a, b = join.make(one, launch=False), join.make(two, launch=False)
    for mid in (a, b):
        _body(mid, "# 회의\n"), _meta(mid, status="완료")
    assert join.make([a, b], launch=False) == a
    row, = meetsheet.titles()
    assert row["id"] == a and set(row["parts"]) == {*one, *two, b}


def test_a_joined_meeting_stands_at_the_first_recording():
    a, b = _mk(), _mk()
    _meta(a, orig_name="회의1_250101_100000.m4a")
    _meta(b, orig_name="회의2_250101_110000.m4a")
    join.make([a, b], launch=False)                                   # mid 는 올린 때다
    row, = meetsheet.titles()
    assert row["at"] == "2025-01-01T10:00"


def test_title_is_the_one_people_see():
    long = "가" * 60
    mid = _mk()
    _meta(mid, subject="")
    _body(mid, f"##\n# {long}\n")
    assert meetsheet.titles()[0]["title"] == meetings._subject_of(mid, meetings.load_meta(mid)) == long[:40]
    _body(mid, "머리글이 없다\n")
    assert meetsheet.titles()[0]["title"] == "통화"


def test_titles_rereads_changed_notes():
    mid = _mk()
    assert meetsheet.titles()[0]["text"].endswith("/ 회의")
    _body(mid, "# 마루운수 배차 화면 회의\n")
    assert meetsheet.titles()[0]["text"].endswith("/ 마루운수 배차 화면 회의")


def test_ready_only_when_tidied():
    tidying = _mk(status="처리중")
    done = _mk()
    assert {r["id"]: r["ready"] for r in meetsheet.titles()} == {tidying: False, done: True}


# ── 한 장 ──────────────────────────────────────────────────────────────

def test_sheet_head(conn):
    mid = _mk()
    _speakers(mid, ["배 과장"])
    got = _sheet(mid, conn)
    assert (got["id"], got["title"], got["who"], got["decisions"]) == (mid, SUBJECT, "배 과장", [])
    assert got["at"] == meetsheet.titles()[0]["at"]


@pytest.mark.parametrize("line", [
    "- **주제**: 창고 **단말** 교체를 1월에 시작한다", "**주제:** 창고 단말 교체를 1월에 시작한다",
    "* 주제 ： 창고 단말 교체를 1월에 시작한다", "주제: 창고 단말 교체를 1월에 시작한다"])
def test_topic_is_the_line_in_the_notes_head(conn, line):
    mid = _mk()
    _body(mid, f"# 회의\n\n- **일시**: 2026-12-18\n{line}\n\n---\n\n## 1. 안건\n\n내용\n")
    assert _sheet(mid, conn)["topic"] == "창고 단말 교체를 1월에 시작한다"


def test_topic_is_blank_without_the_line(conn):
    mid = _mk()
    _meta(mid, subject="")
    _body(mid, "# 회의\n\n- **주제**:\n\n## 1. 안건\n\n- **주제**: 안건 속의 줄은 머리가 아니다\n")
    assert _sheet(mid, conn)["topic"] == ""


def test_topic_same_as_title_is_given_as_is(conn):
    """화면이 제목과 견준다 — 여기서 비우면 「주제가 적히지 않았다」와 못 가른다."""
    mid = _mk()
    _body(mid, f"# 회의\n\n- **주제**: {SUBJECT}\n")
    assert _sheet(mid, conn)["topic"] == SUBJECT


def test_decisions_first_section_with_the_word(conn):
    assert _decisions(conn, "# 결정 회의\n\n- 머리글 하나짜리는 절이 아니다\n\n"
                            "## 3. 결정 사항\n\n- **시험 단말** 두 대를 먼저 바꾼다 [⏱ 02:41]\n1. 반품은 `다음 주`로 미룬다\n"
                            "### 세부\n  - 창고는 따로 잰다\n\n## 4. 액션 아이템\n\n- [ ] 할 일\n\n## 결정 덧\n\n- 둘째 절\n") == [
        "시험 단말 두 대를 먼저 바꾼다", "반품은 다음 주로 미룬다", "창고는 따로 잰다"]
    assert _decisions(conn, "## 1. 안건\n\n- 아니다\n\n### 결정된 것\n\n* 교대표를 받는다\n\n## 2. 다음\n\n- 아니다\n") == [
        "교대표를 받는다"]


@pytest.mark.parametrize("open_head", ["미결정 사항", "미결·확인 필요 (결정 전)", "결정 미정 항목"])
def test_decisions_skip_the_undecided_heading(conn, open_head):
    assert _decisions(conn, f"## 3. {open_head}\n\n- 아직이다\n\n## 4. 결정 사항\n\n- 1월에 바꾼다\n") == ["1월에 바꾼다"]
    assert _decisions(conn, f"## 3. {open_head}\n\n- 아직이다\n") == []


def test_decisions_section_named_for_decisions_beats_an_agenda_with_the_word(conn):
    agenda = "## 2. 배포 방식 결정 논의\n\n- 안건이다\n\n"
    for head in ("## 13. 결정 사항", "## **결정**", "### 결정된 것", "## 주요 결정"):
        assert _decisions(conn, f"{agenda}{head}\n\n- 1월에 바꾼다\n") == ["1월에 바꾼다"], head
    assert _decisions(conn, agenda) == ["안건이다"]                      # 그런 절이 없으면 낱말이 든 첫 절이다
    assert _decisions(conn, "## 미결정 사항\n\n- 아직이다\n\n" + agenda) == ["안건이다"]


def test_decisions_table_rows_are_joined(conn):
    assert _decisions(conn, "## 결정 사항\n\n| 항목 | 정한 것 | 비고 |\n|---|:---:|---|\n| 단말 | **1월** 교체 |  |\n"
                            "| 교육 | 그 뒤 [⏱ 02:41] | 두 사람씩 |\n|  |  |  |\n") == [
        "단말 · 1월 교체", "교육 · 그 뒤 · 두 사람씩"]


def test_decisions_dash_row_does_not_eat_the_row_above(conn):
    assert _decisions(conn, "## 결정 사항\n\n| 항목 | 정한 것 |\n|---|---|\n| 납기 | 1월 말 |\n| - | - |\n\n"
                            "| 항목 | 정한 것 |\n|---|---|\n| 교육 | 그 뒤 |\n") == ["납기 · 1월 말", "교육 · 그 뒤"]


def test_decisions_none_words_are_dropped(conn):
    assert _decisions(conn, "## 결정 사항\n\n- 없음\n- 해당 없음.\n- 없다\n- 예산은 없다고 한다\n") == ["예산은 없다고 한다"]
    assert _decisions(conn, "## 결정 사항\n\n해당 없음\n\n---\n") == []


def test_decisions_paragraphs_without_bullets(conn):
    assert _decisions(conn, "## 결정 사항\n\n단말은 **1월**에 바꾼다.\n두 대를 먼저 한다.\n\n\n교육은 그 뒤다. [⏱ 1:02:34]\n\n"
                            "---\n\n## 다음\n\n아니다\n") == ["단말은 1월에 바꾼다. 두 대를 먼저 한다.", "교육은 그 뒤다."]


def test_sheets_keeps_order_and_leaves_out_unknown_ids(conn):
    first, second = _mk(), _mk()
    got = meetsheet.sheets([second, "20000101-000000", "../x", first], conn)
    assert [g["id"] for g in got] == [second, first]
    assert meetsheet.sheets([], conn) == []


def test_many_meetings_read_the_issue_table_and_live_sessions_once(conn, monkeypatch):
    mids = [_mk() for _ in range(3)]
    linked = [tracker.create(conn, "옛 이슈", size="S", source=f"meeting:{mid}#1") for mid in mids]
    for mid in mids:                                            # 말없이 끝난 초안 — 산 세션을 물어야 읽힌다
        _pick(mid, conn, 3, "reply")
        picks.new_reply(mid, conn, 0.0)                         # 오래전에 띄운 것
        rec = picks.load(mid)
        rec["replies"][-1]["label"] = "reply-gone"
        picks.save(mid, rec)
    asked = []
    monkeypatch.setattr(meetings, "_live_run_labels", lambda: asked.append(1) or set())
    seen = []
    conn.set_trace_callback(seen.append)
    got = meetsheet.sheets(mids, conn)
    conn.set_trace_callback(None)
    assert [g["items"][1]["issue"] for g in got] == linked
    scans = [q for q in seen if re.search(r"FROM issue(_task)?\b", q) and not re.search(r"WHERE id\s*=", q)]
    assert len(scans) == 1, scans
    assert len(asked) == 1


# ── 할 일 ──────────────────────────────────────────────────────────────

def test_items_follow_picks(conn):
    mid = _mk(SIX + ["- [x] (한도윤) 지난 회의록을 돌린다", "- [ ] 주차 안내를 보낸다"])
    legacy = tracker.create(conn, "옛 이슈", size="S", source=f"meeting:{mid}#1")
    _pick(mid, conn, 0, "issue")
    _pick(mid, conn, 3, "reply")
    n, _ = picks.new_reply(mid, conn, 0.0)
    rec = picks.load(mid)
    rec["replies"][-1]["state"] = "done"
    picks.save(mid, rec)
    _pick(mid, conn, 2, "reply")
    _pick(mid, conn, 4, "drop")
    got = _sheet(mid, conn)
    items = got["items"]
    assert n == 1
    assert [(i["g"], i["act"], bool(i["issue"]), i["used"], i["done"]) for i in items] == [
        ("me", "issue", True, False, False), ("me", "issue", True, False, False), ("un", "reply", False, False, False),
        ("un", "reply", False, True, False), ("ot", "drop", False, False, False), ("ot", "", False, False, False),
        ("me", "", False, False, True), ("un", "", False, False, False)]
    assert items[1]["issue"] == legacy
    board = picks.board(mid, conn)["items"]
    assert [(i["k"], i["text"], i["owner"]) for i in items] == [(i["k"], i["text"], i["owner"]) for i in board]
    assert got["left"] == picks.tally(mid, conn)["left"] == 1


def test_field_mark_shows_the_issue(conn):
    mid = _mk()
    key = picks.board(mid, conn)["items"][0]["k"]
    no = tracker.create(conn, "현장 마무리", size="S")
    picks.field_mark(mid, conn, [key], no)
    it = _sheet(mid, conn)["items"][0]
    assert (it["act"], it["field"]) == ("field", no)


def test_orphan_pick_with_open_issue_is_listed(conn):
    mid = _mk()
    _pick(mid, conn, 0, "issue")
    _pick(mid, conn, 4, "drop")
    _pick(mid, conn, 5, "drop")
    _pick(mid, conn, 5, "")                                            # 고른 것을 풀었다 — 사라지면 실을 것이 없다
    no = picks.board(mid, conn)["items"][0]["issue"]
    _notes(mid, ["- [ ] (한도윤) 전혀 다른 일"])
    got = _sheet(mid, conn)
    assert [(i["k"] == "", i["text"], i["g"], i["act"], i["issue"], i["done"]) for i in got["items"]] == [
        (False, "전혀 다른 일", "me", "", 0, False),
        (True, "입고 화면이 늦게 뜨는 까닭을 알려 준다", "me", "issue", no, False),
        (True, "작업자 명단과 교대표를 보내 준다", "ot", "drop", 0, False)]
    assert got["left"] == 1


def test_broken_picks_still_gives_the_sheet(conn):
    mid = _mk()
    no = tracker.create(conn, "옛 이슈", size="S", source=f"meeting:{mid}#1")
    with open(_path(mid), "w", encoding="utf-8") as f:
        f.write("{")
    got = _sheet(mid, conn)
    assert [(i["act"], i["issue"]) for i in got["items"]][:3] == [("", 0), ("issue", no), ("", 0)]
    assert len(got["items"]) == len(SIX) and got["left"] == 3


def test_provider_registered():
    assert plugin_registry.PROVIDER_SLOTS["meeting_sheet"] == ("titles", "sheets", "choose", "undo")
    assert plugin_registry.PROVIDERS["meeting_sheet"] is meetsheet


def test_choose_and_undo_write_the_same_record(conn):
    mid = _mk()
    k = _sheet(mid, conn)["items"][0]["k"]
    got = meetsheet.choose(mid, k, "done", conn)
    row = _sheet(mid, conn)
    assert got["ok"] and row["items"][0]["act"] == "done" and row["left"] == 3
    assert meetsheet.undo(mid, k, got["rev"], conn) == {"ok": True, "why": ""}
    assert _sheet(mid, conn)["items"][0]["act"] == ""


def test_one_title_matches_the_list_row(conn):  # noqa: F811
    """한 건만 볼 때의 `title` 은 목록의 그 줄과 같은 제목·같은 글이다(이슈 #20796 — 이슈 상세가 목록을 안 읽게)."""
    mid = _mk()
    row, = meetsheet.titles()
    assert meetsheet.title(mid) == {k: row[k] for k in ("id", "title", "text")}
    assert meetsheet.title("20990101-000000-nope") is None


def test_meeting_page_names_the_customer_or_offers_to_pick(conn):  # noqa: F811
    """회의록 머리의 「고객 가온물산」, 못 알아보면 「고객 정하기」, 이름표가 비면 아무것도 없다(이슈 #20796, 판단 19)."""
    mid = _mk()
    assert "data-cu-pick" not in meetings.render_detail_page(mid, "TOK")[1]
    other = customer.save(conn, 0, "마루운수", [])
    page = meetings.render_detail_page(mid, "TOK")[1]
    head = page[:page.index("</header>")]
    assert f'data-kind="meeting" data-key="{mid}"' in head and "고객 정하기" in head
    assert '<div class="mt-tool" hidden><button type="button" data-cu-pick' in page and 'data-pact="cu-pick"' not in page
    customer.fix(conn, "meeting", mid, other)
    page = meetings.render_detail_page(mid, "TOK")[1]
    head = page[:page.index("</header>")]
    assert f'href="/customers/{other}">마루운수</a>' in head and "data-cu-pick" not in head
    tools = page[page.index('id="tools"'):]
    assert 'data-pact="cu-pick"' in tools and "고객 고치기" in tools and '<div class="mt-tool"><button type="button" data-cu-pick' in tools and page.count('data-pact="cu-pick"') == 1
    assert 'data-fab-pact="cu-pick"' in page                                  # 폰 ＋ 의 「이 화면」
