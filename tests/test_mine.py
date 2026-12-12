"""「내가 할 일」 탭의 순수 모델(이슈 #20152 판 1 작업 1) — 탭 판정, 갈래, 구획과 차례, 때 낱말, 메모 토막, 옮기기 표.
기준일은 2026-12-09(수)이고 이름은 모두 지어낸 것이다."""
from datetime import date

import pytest

import mine

D = date(2026, 12, 9)        # 수요일


def _it(iid, **kw):
    base = {"iid": iid, "gal": "todo", "pin": False, "pin_rank": None, "due": None, "rc": False, "closed": False,
            "team": False, "keep_pin": False, "project": "", "wait_from": None, "done_at": ""}
    base.update(kw)
    return base


# ── 담당 「직접」과 탭 판정 ──

def test_is_direct():
    assert mine.is_direct("me", "", "") is True
    assert mine.is_direct("me", "kim", "") is False
    assert mine.is_direct("me", "Kim", "kim") is True
    assert mine.is_direct("claude", "", "") is False


def _row(**kw):
    base = {"direct": True, "free": False, "field": False, "bucket": "wait", "rc_only": False, "work_wait": False,
            "lead": "wait", "closed": False, "session": None}
    base.update(kw)
    return base


def test_on_tab_rules():
    assert mine.on_tab(_row(bucket="wait")) is True
    assert mine.on_tab(_row(bucket="done", lead="done", session={"live": False})) is True
    assert mine.on_tab(_row(bucket="done", lead="done", closed=True)) is True
    assert mine.on_tab(_row(bucket="me", rc_only=True, lead="me")) is True
    assert mine.on_tab(_row(bucket="me", lead="bad")) is False
    assert mine.on_tab(_row(bucket="me", lead="me")) is False           # 물음·답 거리 — 작업 탭
    assert mine.on_tab(_row(bucket="resv")) is False
    assert mine.on_tab(_row(bucket="run")) is False
    assert mine.on_tab(_row(work_wait=True)) is False
    assert mine.on_tab(_row(field=True)) is False
    assert mine.on_tab(_row(direct=False)) is False
    assert mine.on_tab(_row(free=True)) is False


def test_direct_live_session_stays_work():
    """Review Focus 1 — 산 세션이 있는 동안은 작업 탭, 끝나면 「내가 할 일」."""
    assert mine.on_tab(_row(bucket="done", session={"live": True})) is False
    assert mine.on_tab(_row(bucket="wait", session={"live": True})) is False
    assert mine.on_tab(_row(bucket="done", session={"live": False})) is True


def test_gallery():
    assert mine.gallery("") == "todo"
    assert mine.gallery("repo:x,mine:decide") == "decide"
    assert mine.gallery("mine:wait") == "wait"
    assert mine.gallery("mine:decide,mine:wait") == "wait"
    assert mine.gallery(None) == "todo"


def test_item_of_row():
    row = {"iid": 7, "pin": True, "pin_rank": 3, "closed": False, "rc": {"at": "2026-12-01"}, "rc_only": True,
           "done_at": "", "issue": {"id": 7, "due": "2026-12-10", "pinned": 1}}
    it = mine.item_of_row(row)
    assert it["iid"] == 7 and it["due"] == "2026-12-10" and it["pin"] is True and it["pin_rank"] == 3
    assert it["rc"] is True and it["closed"] is False and it["gal"] == "todo"
    assert mine.item_of_row({"iid": 8, "issue": {"id": 8}, "tags": "mine:wait"})["gal"] == "wait"
    assert mine.item_of_row({"iid": 9, "issue": None})["due"] is None


def test_today_n_none_is_zero():
    assert mine.today_n([_it(1, due="2026-12-08")], None) == 0


# ── 기다림 시작 날 ──

def test_wait_from_skips_undone():
    logs = [{"id": 1, "at": "2026-11-01T09:00:00", "text": "[옮김] 할 일 → 기다리는 것 · 기다림 시작"},
            {"id": 2, "at": "2026-12-01T09:00:00", "text": "[옮김] 할 일 → 기다리는 것 · 기다림 시작"},
            {"id": 3, "at": "2026-12-01T09:00:05", "text": "[되돌림] #2 할 일 → 기다리는 것"}]
    assert mine.wait_from(logs) == "2026-11-01"
    assert mine.wait_from([]) is None
    assert mine.wait_from([{"id": 1, "at": "2026-11-01T09:00:00", "text": "그냥 메모"}]) is None


def test_wait_from_takes_last_start():
    logs = [{"id": 1, "at": "2026-11-01T09:00:00", "text": "[옮김] 할 일 → 기다리는 것 · 기다림 시작"},
            {"id": 2, "at": "2026-11-20T09:00:00", "text": "[옮김] 기다리는 것 → 할 일"},
            {"id": 3, "at": "2026-12-02T09:00:00", "text": "[옮김] 할 일 → 기다리는 것 · 고정 풂 · 기다림 시작"}]
    assert mine.wait_from(logs) == "2026-12-02"


def test_wait_from_counts_add_line():
    """한 줄 담기(판 2)가 「기다리는 것」으로 담을 때 쓰는 `[담음]` 줄도 기다림 시작이다."""
    logs = [{"id": 5, "at": "2026-12-09T10:00:00", "text": "[담음] 기다리는 것 · 기다림 시작"}]
    assert mine.wait_from(logs) == "2026-12-09"


# ── 구획과 차례 ──

def test_section_precedence():
    assert mine.section_of(_it(1, pin=True, gal="wait"), D) == "now"
    assert mine.section_of(_it(2, due="2026-12-16", gal="decide"), D) == "now"
    assert mine.section_of(_it(3, due="2026-12-17", gal="wait"), D) == "soon"
    assert mine.section_of(_it(4, due="2026-12-24", gal="wait"), D) == "wait"
    assert mine.section_of(_it(5, closed=True, pin=True, due="2026-12-08"), D) == "done"
    assert mine.section_of(_it(6, rc=True, gal="wait"), D) == "now"
    assert mine.section_of(_it(7, gal="decide"), D) == "decide"
    assert mine.section_of(_it(8), D) == "todo"
    assert mine.section_of(_it(9, due="2026-12-01"), D) == "now"


def _now_set():
    return [_it(10, due="2026-12-10"), _it(11, pin=True, pin_rank=2), _it(12, due="2026-12-09"),
            _it(13, pin=True, due="2026-12-20"), _it(14, rc=True, gal="wait"), _it(15, due="2026-12-08"),
            _it(16, pin=True, pin_rank=1)]


def test_now_order():
    got = [x["iid"] for x in mine.order(_now_set(), "now", D)]
    assert got == [15, 12, 14, 16, 11, 10, 13]


def test_today_n():
    items = _now_set() + [_it(20, due="2026-12-01", closed=True)]
    assert mine.today_n(items, D) == 3


def test_todo_order_by_project():
    items = [_it(5, project="사아증권"), _it(9, project="가나은행"), _it(3, project="가나은행"), _it(1)]
    assert [x["iid"] for x in mine.order(items, "todo", D)] == [3, 9, 5, 1]
    assert [x["iid"] for x in mine.order(items, "decide", D)] == [3, 9, 5, 1]


def test_wait_soon_done_order():
    w = [_it(1, gal="wait"), _it(2, gal="wait", wait_from="2026-12-01"), _it(3, gal="wait", wait_from="2026-10-27"),
         _it(4, gal="wait", wait_from="2026-12-01")]
    assert [x["iid"] for x in mine.order(w, "wait", D)] == [3, 2, 4, 1]
    s = [_it(1, due="2026-12-20"), _it(2, due="2026-12-17"), _it(3, due="2026-12-17")]
    assert [x["iid"] for x in mine.order(s, "soon", D)] == [2, 3, 1]
    d = [_it(1, closed=True, done_at="2026-12-01T10:00:00"), _it(2, closed=True, done_at="2026-12-08T10:00:00")]
    assert [x["iid"] for x in mine.order(d, "done", D)] == [2, 1]


# ── 때와 꼬리 ──

def test_when_word():
    t = date(2026, 12, 11)
    assert mine.when_word("2026-12-11", t) == ("12/11(금) 오늘", "warn")
    assert mine.when_word("2026-12-09", t) == ("12/9(수) 2일 지남", "warn")
    assert mine.when_word("2026-12-12", t) == ("12/12(토) 내일", "")
    assert mine.when_word("2026-12-16", t) == ("12/16(수) 5일 뒤", "")
    assert mine.when_word(None, t) == ("", "")
    assert mine.when_word("", t) == ("", "")


def test_tail_word():
    assert mine.tail_word(_it(1, gal="wait", wait_from="2026-10-27"), D) == "43일째 기다림"
    assert mine.tail_word(_it(1, gal="wait"), D) == "기다림"
    assert "정할 것" in mine.tail_word(_it(2, gal="decide", pin=True), D)
    assert mine.tail_word(_it(2, gal="decide"), D) == ""                  # 「정할 것」 구획 안에서는 갈래 낱말이 없다
    assert mine.tail_word(_it(3, pin=True), D) == ""                      # 할 일은 기본 갈래라 낱말이 없다
    assert "팀 이슈" in mine.tail_word(_it(4, team=True), D)
    assert mine.tail_word(_it(5, pin=True, gal="decide", team=True), D) == "정할 것 · 팀 이슈"
    assert mine.tail_word(_it(6, due="2027-01-08"), D) == "1/8(금)까지"
    assert mine.tail_word(_it(7, due="2026-12-20"), D) == ""                  # 14일 안 기한은 때 열이 말한다


def test_tail_word_wait_starts_today():
    """R8 — 방금 기다림에 놓은 일(장면 7)."""
    assert mine.tail_word(_it(1, gal="wait", wait_from="2026-12-09"), D) == "오늘부터 기다림"
    assert mine.tail_word(_it(1, gal="wait", wait_from="2026-12-08"), D) == "1일째 기다림"


# ── 메모 ──

def _logs():
    return [{"id": 1, "at": "2026-12-08T09:00:00", "text": "[상태] 열림 → 진행", "src_kind": "web"},
            {"id": 2, "at": "2026-12-08T10:00:00", "text": "가나은행 담당자에게 전화함", "src_kind": "web"},
            {"id": 3, "at": "2026-12-08T11:00:00", "text": "회신 오후 두 시", "src_kind": ""},
            {"id": 4, "at": "2026-12-08T12:00:00", "text": "초안 만들어 둠", "src_kind": "cli"},
            {"id": 5, "at": "2026-12-09T08:00:00", "text": "교육은 오후 두 시부터", "src_kind": "sync"}]


def test_memo_chunks():
    ch = mine.memo("가나은행 점검 요청\n\n서버 두 대", _logs())
    assert [(c["day"], c["by"]) for c in ch] == [("", "me"), ("2026-12-08", "me"), ("2026-12-08", "session"),
                                                 ("2026-12-09", "me")]
    assert ch[0]["lines"] == ["가나은행 점검 요청", "서버 두 대"]
    assert ch[1]["lines"] == ["가나은행 담당자에게 전화함", "회신 오후 두 시"]
    assert all(not ln.startswith("[") for c in ch for ln in c["lines"])
    v = mine.memo_view(ch)
    assert v["last"] == [ch[3]]
    assert v["before_n"] == 5 and v["n"] == 6 and v["more_n"] == 0
    assert v["tail"] == "교육은 오후 두 시부터"


def test_memo_alternating_writers_split():
    logs = [{"id": 1, "at": "2026-12-08T10:00:00", "text": "a", "src_kind": "web"},
            {"id": 2, "at": "2026-12-08T11:00:00", "text": "b", "src_kind": "batch"},
            {"id": 3, "at": "2026-12-08T12:00:00", "text": "c", "src_kind": None}]
    ch = mine.memo("", logs)
    assert [c["by"] for c in ch] == ["me", "session", "me"]
    v = mine.memo_view(ch)
    assert v["last"] == ch and v["before_n"] == 0                    # 같은 날 토막은 모두 마지막 날이다


def test_memo_long_and_markdown():
    body = "# 제목\n- 항목\n* 별 항목\n| a | b |\n|---|---|\n| 1 | 2 |\n뒤 글\n```\ncode1\ncode2\n```\n![그림](x.png)"
    ch = mine.memo(body, [{"id": 1, "at": "2026-12-09T09:00:00",
                           "text": "\n".join(f"줄 {i}" for i in range(11)), "src_kind": "web"}])
    assert ch[0]["lines"] == ["제목", "항목", "별 항목", "정보에서 보기", "뒤 글", "정보에서 보기"]
    v = mine.memo_view(ch)
    assert v["more_n"] == 3 and v["n"] == 17 and v["before_n"] == 6 and v["tail"] == "줄 10"


def test_memo_body_only_and_empty():
    v = mine.memo_view(mine.memo("한 줄", []))
    assert v["n"] == 1 and v["before_n"] == 0 and v["tail"] == "한 줄" and len(v["last"]) == 1
    assert mine.memo_view(mine.memo("", [])) == {"last": [], "before_n": 0, "more_n": 0, "n": 0, "tail": ""}


# ── 옮기기 표(r2 4절) ──

@pytest.mark.parametrize("name,item,to,want", [
    ("고정 없는 할 일 → 지금", _it(1), "now", {"pin": True, "log": "[옮김] 고정", "gal": "todo", "off": False}),
    ("할 일 → 기다리는 것", _it(1), "wait",
     {"gal": "wait", "wait_start": True, "log": "[옮김] 할 일 → 기다리는 것 · 기다림 시작", "stays": "wait"}),
    ("할 일 → 할 일", _it(1), "todo", {"here": True, "off": True, "log": "", "preview": "여기 있다"}),
    ("고정만으로 지금 → 정할 것", _it(1, pin=True), "decide",
     {"gal": "decide", "pin": False, "log": "[옮김] 할 일 → 정할 것 · 고정 풂", "stays": "decide"}),
    ("기한 7일 안 할 일 → 정할 것", _it(1, due="2026-12-12"), "decide", {"gal": "decide", "stays": "now"}),
    ("기한 7일 안 할 일 → 할 일", _it(1, due="2026-12-12"), "todo",
     {"off": True, "here": False, "preview": "그대로다", "log": ""}),
    ("기한 8~14일 할 일 → 지금", _it(1, due="2026-12-20"), "now", {"pin": True, "stays": "now"}),
    ("고정 + 기다림 → 기다리는 것", _it(1, pin=True, gal="wait"), "wait",
     {"pin": False, "gal": "wait", "wait_start": False, "log": "[옮김] 고정 풂", "stays": "wait"}),
    ("팀 이슈 → 정할 것", _it(1, team=True), "decide",
     {"off": True, "preview": "팀 이슈라 갈래는 바꾸지 않는다. 고정만 한다", "log": ""}),
    ("팀 이슈 고정 → 제 갈래", _it(1, team=True, pin=True), "todo",
     {"pin": False, "gal": "todo", "off": False, "log": "[옮김] 고정 풂"}),
    ("챙길 날 옴 + 기다림 → 기다리는 것", _it(1, rc=True, gal="wait"), "wait", {"here": True, "off": True}),
    ("정할 것 고정 + 할 일로 바꾸기", _it(1, pin=True, gal="decide", keep_pin=True), "todo",
     {"gal": "todo", "pin": True, "stays": "now", "log": "[옮김] 정할 것 → 할 일"}),
    ("고정만으로 지금 → 지금", _it(1, pin=True), "now", {"here": True, "off": True, "log": ""}),
    ("기다리는 것 → 지금", _it(1, gal="wait", wait_from="2026-11-01"), "now",
     {"pin": True, "gal": "wait", "wait_start": False, "log": "[옮김] 고정"}),
    ("고정 + 기한 7일 안 → 기다리는 것", _it(1, pin=True, due="2026-12-12"), "wait",
     {"gal": "wait", "pin": False, "wait_start": True, "stays": "now",
      "log": "[옮김] 할 일 → 기다리는 것 · 고정 풂 · 기다림 시작"}),
])
def test_move_plan_table(name, item, to, want):
    got = mine.move_plan(item, to, D)
    assert {k: got[k] for k in want} == want, name


def test_move_plan_said():
    got = mine.move_plan(_it(1, due="2026-12-12"), "decide", D)
    assert got["said"].endswith("12/12(토) 기한이라 「지금 할 것」에 남는다")
    assert not got["said"].startswith("#")
    assert mine.move_plan(_it(1), "now", D)["said"] == "고정했다. 「지금 할 것」에 선다"
    assert mine.move_plan(_it(1), "decide", D)["said"] == "「정할 것」으로 옮겼다"
    assert mine.move_plan(_it(1, gal="decide"), "todo", D)["said"] == "「할 일」로 옮겼다"
    assert mine.move_plan(_it(1, rc=True, gal="wait"), "todo", D)["said"].endswith(
        "챙길 날이 와서 「지금 할 것」에 남는다")
    assert mine.move_plan(_it(1), "todo", D)["said"] == "여기 있다"


def test_move_plan_preview():
    assert mine.move_plan(_it(1), "now", D)["preview"] == "놓으면 고정한다"
    assert mine.move_plan(_it(1, gal="wait"), "now", D)["preview"] == "놓으면 고정한다. 기다린 날은 그대로 센다"
    assert mine.move_plan(_it(1, pin=True), "wait", D)["preview"] == (
        "놓으면 갈래를 「기다리는 것」으로 바꾼다, 고정을 푼다, 오늘부터 기다린 날을 센다")
    assert mine.move_plan(_it(1, due="2026-12-12"), "decide", D)["preview"] == (
        "놓으면 갈래를 「정할 것」으로 바꾼다. 12/12(토) 기한이라 「지금 할 것」에 남는다")


def test_move_plan_closed_is_off():
    got = mine.move_table(_it(1, closed=True, done_at="2026-12-08T10:00:00"), D)
    assert all(v["off"] for v in got.values())


def test_move_plan_unknown_target():
    with pytest.raises(ValueError):
        mine.move_plan(_it(1), "soon", D)


def test_team_rules():
    t = mine.move_table(_it(1, team=True), D)
    assert list(t) == list(mine.TARGETS)
    assert t["decide"]["off"] and t["todo"]["off"] and t["wait"]["off"]
    assert not t["now"]["off"]
    assert t["decide"]["preview"] == "팀 이슈라 갈래는 바꾸지 않는다. 고정만 한다"


def test_move_table_matches_plan():
    it = _it(1, due="2026-12-12")
    t = mine.move_table(it, D)
    for to in mine.TARGETS:
        p = mine.move_plan(it, to, D)
        assert t[to] == {"off": p["off"], "here": p["here"], "preview": p["preview"]}


# ── 지문 ──

def test_was_of():
    rec = {"updated": "2026-12-09T09:00:00", "tags": "repo:x", "pinned": 0, "pin_rank": None, "state": "open"}
    w = mine.was_of(rec)
    assert w == mine.was_of(dict(rec))
    for k, v in (("updated", "2026-12-09T09:00:01"), ("tags", "repo:x,mine:wait"), ("pinned", 1),
                 ("pin_rank", 2), ("state", "done")):
        assert mine.was_of({**rec, k: v}) != w, k
    assert mine.was_of({**rec, "title": "다른 제목"}) == w          # 지문에 안 드는 칸
    assert mine.was_of({**rec, "pinned": None}) == w                 # 0 과 NULL 은 같은 「안 고정」


def test_constants():
    assert mine.TAB == "mine" and mine.TAG_DECIDE == "mine:decide" and mine.TAG_WAIT == "mine:wait"
    assert (mine.NOW_DAYS, mine.SOON_DAYS, mine.MEMO_LINES) == (7, 14, 8)
    assert [k for k, _ in mine.SECTIONS] == ["now", "wait", "soon", "todo", "decide", "done"]
    assert dict(mine.SECTIONS)["soon"] == "14일 안 기한"
    assert mine.TARGETS == ("now", "wait", "todo", "decide")
    assert mine.GAL_WORD == {"todo": "할 일", "decide": "정할 것", "wait": "기다리는 것"}


# ── 매주 하는 일(판 3) ──

def test_week_lead_section():
    """반복이 걸린 일은 기한이 `lead`일 안일 때만 「지금 할 것」(계획이 정한 것 7)."""
    assert mine.section_of(_it(1, rec="목", lead=1, due="2026-12-11"), D) == "soon"
    assert mine.section_of(_it(1, rec="목", lead=1, due="2026-12-10"), D) == "now"
    assert mine.section_of(_it(1, rec="목", lead=0, due="2026-12-10"), D) == "soon"
    assert mine.section_of(_it(1, rec="목", lead=None, due="2026-12-10"), D) == "now"     # 없으면 1
    assert mine.section_of(_it(1, rec="목", lead=1, due="2026-12-08"), D) == "now"        # 지난 차례
    assert mine.section_of(_it(1, due="2026-12-11"), D) == "now"                            # 반복 없는 같은 기한


def test_ready_draft_leads_and_counts():
    """초안이 와 있으면 기한과 상관없이 「지금 할 것」, 「오늘 n」에 들고 오늘 기한 무리의 맨 앞."""
    a = _it(30, due="2026-12-09")
    b = _it(31, due="2026-12-09", rec="수", draft="ready")
    c = _it(32, due="2026-12-10", rec="목", draft="ready")           # 기한 내일 — lead 0 이어도 초안이 와 있다
    c["lead"] = 0
    d = _it(33, due="2026-12-10")
    e = _it(34, due="2026-12-08")
    assert mine.section_of(c, D) == "now"
    got = [x["iid"] for x in mine.order([a, b, c, d, e], "now", D)]
    assert got == [34, 31, 32, 30, 33]
    assert mine.today_n([a, b, c, d, e], D) == 4                      # 지남 하나·오늘 둘·초안 하나(내일 기한)
    assert mine.today_n([_it(35, due="2026-12-20", draft="ready", closed=True)], D) == 0
    assert mine.section_of(_it(36, due="2026-12-20", rec="목", draft="make"), D) == "soon"


def test_tail_parts_week_first():
    parts = mine.tail_parts(_it(1, rec="월목", draft="ready", gal="decide", pin=True), D)
    assert parts[:2] == [("매주 월·목", ""), ("초안 확인할 차례", "warn")]
    assert parts[2:] == [("정할 것", "")]
    assert mine.tail_word(_it(1, rec="월목", draft="ready", gal="decide", pin=True), D) == \
        "매주 월·목 · 초안 확인할 차례 · 정할 것"
    later = {"days": "목", "draft": "later", "lead": 1, "st": {"k": "later", "rid": None, "at": "08:30", "why": ""}}
    it = _it(2, rec="목", draft="later", due="2026-12-10", week=later)
    assert mine.tail_parts(it, D) == [("매주 목", ""), ("12/10(목) 08:30 에 초안", "")]
    fail = {"k": "fail", "rid": None, "at": "08:30", "why": "08:30 에 띄운 세션이 초안 없이 끝났다"}
    it = _it(3, rec="목", draft="fail", due="2026-12-10", week={"days": "목", "draft": "fail", "st": fail})
    assert mine.tail_parts(it, D) == [("매주 목", ""), ("초안이 안 왔다", "bad")]
    assert mine.tail_parts(_it(4, rec="목", draft="off"), D) == [("매주 목", "")]
    assert mine.tail_parts(_it(5, rec="목", draft="ready", closed=True, team=True), D) == [("팀 이슈", "")]
    assert mine.tail_parts(_it(6, gal="wait", wait_from="2026-12-08"), D) == [("1일째 기다림", "")]


def test_item_of_row_reads_week():
    st = {"k": "make", "rid": None, "at": "08:30", "why": ""}
    row = {"iid": 7, "issue": {"id": 7, "due": "2026-12-10"},
           "week": {"days": "목", "draft": "make", "lead": 1, "st": st, "was": "abc"}}
    it = mine.item_of_row(row)
    assert it["rec"] == "목" and it["draft"] == "make" and it["lead"] == 1
    assert it["week"]["st"] == st and it["week"]["was"] == "abc"
    plain = mine.item_of_row({"iid": 8, "issue": {"id": 8}})
    assert plain["rec"] == "" and plain["draft"] == "" and plain["lead"] is None and plain["week"] is None
