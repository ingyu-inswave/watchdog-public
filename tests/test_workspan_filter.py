"""#20134 판 C Task 12 — 거르기 칸: 처음 이슈 번호로 그 일 전부 걸리고, 칸 아래에 일 상태 한 줄이 선다(판단 46·56).

규칙 전문은 시안 `specs/2026-12-10-work-span-mockups/decisions.md` 판단 43·46·56. 세 보기(차례별·만든 순·상태별)가 같은 규칙이다 —
행의 `data-first`(그 행이 든 일의 처음 이슈 번호)가 칸 글과 **같을** 때만 그 일의 행이 걸리고(앞자리 맞춤은 아니다), 한 줄은 칸 글이
이슈 둘 이상인 일의 처음 이슈 번호일 때만 선다. 글은 `workspan.filter_line` 한 곳이 짓는다(판단 27).
시각은 지금에서 거꾸로 잰 상대값만 쓴다(픽스처 절대 날짜 금지)."""
import html as htmllib
import json
import re

import pytest

import flow_view as fv
import issues
import made_view as mv
import tracker
import workspan
from test_workspan_list import _build, _close, _issue, _launch, capped, cold  # noqa: F401 — 픽스처


@pytest.fixture
def works(conn):
    """일 둘과 혼자인 이슈. 숫자 앞자리가 서로 안 겹치게 사이 번호를 비운다(앞자리 맞춤이 구성원을 우연히 걸지 않게)."""
    c = {}
    for i in range(30):                                   # 번호가 두 자리 아래로 내려오지 않게 — 「처음 번호」 앞자리 시험의 재료
        _issue(conn, f"채움 {i}", age=1000)
    # 일 A — 처음 이슈 닫힘(a), 이어 생긴 띄운 b(열림), 안 띄운 열린 l(남겨 둠)
    c["a"] = _issue(conn, "일A 처음", age=300)
    c["b"] = _issue(conn, "일A 이어 생김", age=290, came_from=c["a"])
    c["l"] = _issue(conn, "일A 남겨 둠", age=280, came_from=c["a"])
    _launch(conn, c["a"], 299)
    _launch(conn, c["b"], 270)
    _close(conn, c["a"], 260)
    # 일 E — 처음 이슈와 이어 생긴 것이 모두 닫혀 일이 끝났다(목록 상한 밖이면 행이 없다)
    c["e"] = _issue(conn, "일E 처음", age=200)
    c["f"] = _issue(conn, "일E 이어 생김", age=190, came_from=c["e"])
    _launch(conn, c["e"], 199)
    _launch(conn, c["f"], 180)
    _close(conn, c["e"], 150)
    _close(conn, c["f"], 100)
    # 혼자인 이슈 — 이슈 하나뿐인 일(판단 21)
    c["z"] = _issue(conn, "혼자 열림", age=50)
    return c


def _rows(conn):
    return _build(conn)


def _data_first(html, iid):
    m = re.search(rf'data-key="issue-{iid}"[^>]*', html)
    assert m, iid
    f = re.search(r'data-first="(\d+)"', m.group(0))
    return int(f.group(1)) if f else None


def _wline(html):
    m = re.search(r'<p class="wf-wline" data-wline([^>]*)>([^<]*)</p>', html)
    assert m, "한 줄 자리가 없다"
    return htmllib.unescape(m.group(2)) if "hidden" not in m.group(1) else ""


# ── 규칙 한 곳(tracker.filter_match·SQL) ────────────────────────────────────────

def test_filter_match_first_needs_equality_not_prefix():
    m = tracker.filter_match
    assert m("20059", "무관", [20060], first=20059) and m("#20059", "무관", [20060], first=20059)
    assert not m("2005", "무관", [20060], first=20059)           # 앞자리는 처음 번호 맞춤을 안 탄다(같을 때만)
    assert not m("20059", "무관", [20060])                       # 일 없는 행은 그대로
    assert m("20059 정리", "정리 건", [20060], first=20059)       # 낱말 모두 규칙은 그대로 — 둘째 낱말은 제목에서
    assert not m("20059 없는말", "정리 건", [20060], first=20059)


def test_sql_filter_takes_whole_work_for_first_number(conn, works):
    c = works
    want = {c["a"], c["b"], c["l"]}
    got = {r["id"] for r in tracker.list_issues(conn, q=str(c["a"]))}
    assert want <= got and c["z"] not in got                       # 상태별 몸통 — 처음 번호가 같으면 구성원이 모두
    made = {r["id"] for r in tracker.made_rows(conn, q=str(c["a"]))["rows"]}
    assert want <= made
    assert tracker.made_count(conn, str(c["a"])) == tracker.made_rows(conn, q=str(c["a"]))["total"]
    assert want <= {r["id"] for r in tracker.made_rows(conn, q=f"#{c['a']}")["rows"]}
    # 구성원 번호·혼자인 이슈 번호는 그 이슈(와 앞자리)만 — 일을 끌고 오지 않는다
    assert c["a"] not in {r["id"] for r in tracker.list_issues(conn, q=str(c["b"]))}
    assert {r["id"] for r in tracker.list_issues(conn, q=str(c["z"]))} == {c["z"]}


def test_sql_filter_without_a_number_word_never_reads_the_work_index(conn, works, monkeypatch):
    monkeypatch.setattr(workspan, "index", lambda c: (_ for _ in ()).throw(AssertionError("읽으면 안 된다")))
    assert [r["id"] for r in tracker.list_issues(conn, q="혼자")] == [works["z"]]


# ── 차례별(render_list) ────────────────────────────────────────────────────────

def test_turn_rows_carry_data_first_only_for_works_of_two_or_more(conn, cold, works):
    c = works
    h = fv.render_list(_rows(conn), token="T")
    assert _data_first(h, c["b"]) == _data_first(h, c["l"]) == c["a"]
    assert _data_first(h, c["a"]) == c["a"]                        # 처음 이슈 행도 제 번호(「일 아직」 행)
    assert _data_first(h, c["z"]) is None                          # 이슈 하나뿐인 일 — 싣지 않는다


def test_turn_first_number_takes_every_row_of_the_work_and_a_line_stands(conn, cold, works):
    c = works
    idx = workspan.index(conn)
    h = fv.render_list(_rows(conn), token="T", q=str(c["a"]))
    keys = set(re.findall(r'data-key="issue-(\d+)"', h))
    assert {str(c["a"]), str(c["b"]), str(c["l"])} <= keys and str(c["z"]) not in keys
    shown = len({k for k in keys if int(k) in idx and idx[int(k)]["first"] == c["a"]})
    assert shown >= 2
    assert _wline(h) == workspan.filter_line(idx[c["a"]], shown)
    assert _wline(h).startswith(f"#{c['a']} · 일 아직 — 막는 것 #{c['b']}")
    assert f" · 남겨 둠 1건 · 이 일 3건 가운데 목록에 {shown}건" in _wline(h)
    # `#` 를 앞에 붙여도 같다
    assert _wline(fv.render_list(_rows(conn), token="T", q=f"#{c['a']}")) == _wline(h)


def test_turn_line_stands_with_zero_rows_when_the_whole_work_is_off_the_list(conn, cold, capped, works):
    """목록 상한·최근 끝남 밖의 끝난 일 — 행이 하나도 없어도 한 줄이 선다(판단 56)."""
    c = works
    idx = workspan.index(conn)
    h = fv.render_list(_rows(conn), token="T", q=str(c["e"]))
    assert not re.findall(r'data-key="issue-\d+"', h)
    assert _wline(h) == workspan.filter_line(idx[c["e"]], 0)
    assert "일 끝남 " in _wline(h) and _wline(h).endswith("이 일 2건 가운데 목록에 0건")
    assert 'data-wd-fzero' in h and '「' in h                       # 0건 줄·길잡이는 그대로 선다


def test_turn_line_does_not_stand_for_prefix_member_single_or_plain_words(conn, cold, works):
    c = works
    for q in (str(c["a"])[:-1], str(c["b"]), str(c["l"]), str(c["z"]), "일A", f"{c['a']} 처음", "", "99999"):
        assert _wline(fv.render_list(_rows(conn), token="T", q=q)) == "", q


def test_turn_prefix_does_not_take_the_work_by_first_number(conn, cold, works):
    """앞자리만 같은 글은 처음 번호 맞춤을 안 탄다 — 구성원은 번호가 앞자리로 맞을 때만 걸린다."""
    c = works
    q = str(c["a"])[:-1]                                           # 일 A 처음 번호의 앞자리(두 자리)
    h = fv.render_list(_rows(conn), token="T", q=q)
    keys = {int(k) for k in re.findall(r'data-key="issue-(\d+)"', h)}
    assert keys and all(str(k).startswith(q) or q in (_title(conn, k) or "") for k in keys)


def _title(conn, iid):
    r = conn.execute("SELECT title FROM issue WHERE id=?", (iid,)).fetchone()
    return r["title"] if r else None


def test_turn_head_carries_works_json_for_the_screen_filter(conn, cold, works):
    c = works
    idx = workspan.index(conn)
    h = fv.render_list(_rows(conn), token="T")
    raw = re.search(r"data-works='([^']*)'", h).group(1)
    got = json.loads(htmllib.unescape(raw))
    assert got[str(c["a"])] == [workspan.filter_head(idx[c["a"]]), 3]
    assert str(c["z"]) not in got                                   # 이슈 하나뿐인 일은 안 싣는다
    assert "data-works" not in fv.render_list([], token="T")        # 일에 든 행이 없으면 속성이 없다
    # 화면 글과 서버 글이 같은 낱말을 쓴다 — 앞부분 + 「 · 이 일 S건 가운데 목록에 k건」
    assert workspan.filter_line(idx[c["a"]], 2) == f"{got[str(c['a'])][0]} · 이 일 {got[str(c['a'])][1]}건 가운데 목록에 2건"


# ── 만든 순·상태별 ─────────────────────────────────────────────────────────────

def test_made_view_filters_the_whole_work_and_stands_the_line(conn, works):
    c = works
    idx = workspan.index(conn)
    h = mv.render_page({"q": [str(c["a"])]})
    ids = set(map(int, re.findall(r'data-id="(\d+)"', h)))
    assert {c["a"], c["b"], c["l"]} <= ids and c["z"] not in ids
    assert _data_first(h, c["b"]) == c["a"]
    shown = len([i for i in ids if i in idx and idx[i]["first"] == c["a"]])
    assert _wline(h) == workspan.filter_line(idx[c["a"]], shown) and shown == 3
    assert h.count('<p class="wf-wline"') == 1 and h.index('<p class="wf-wline"') < h.index("<div class=\"mv-tbl\"")   # 한 자리 — 표 위에 선다
    assert _wline(mv.render_page({"q": [str(c["b"])]})) == ""
    assert _wline(mv.render_page({})) == ""
    assert "data-works" in mv.render_page({})


def test_made_view_line_stands_when_the_state_chip_hides_every_row(conn, works):
    c = works
    h = mv.render_page({"q": [str(c["e"])], "state": ["open"]})      # 일 E 는 모두 닫혔다 — 열림 칩에는 행이 없다
    assert not re.findall(r'data-id="\d+"', h)
    assert _wline(h).startswith(f"#{c['e']} · 일 끝남 ") and _wline(h).endswith("이 일 2건 가운데 목록에 0건")


def test_state_list_filters_the_whole_work_and_stands_the_line(conn, cold, works):
    c = works
    idx = workspan.index(conn)
    h = issues.render_issues_page("T", q=str(c["a"]))
    keys = set(map(int, re.findall(r'data-key="issue-(\d+)"', h)))
    assert {c["b"], c["l"]} <= keys and c["z"] not in keys          # 열린 구성원은 처음 번호 하나로 모두 선다(a 는 닫혀 「완료」 줄 몫)
    assert _data_first(h, c["b"]) == c["a"]
    live = [k for k in keys if k in idx and idx[k]["first"] == c["a"]]
    assert live and _wline(h) == workspan.filter_line(idx[c["a"]], len(live))
    assert _wline(issues.render_issues_page("T", q=str(c["z"]))) == ""


# ── 머지 전 리뷰 고침(final-review.md) ────────────────────────────────────────

@pytest.fixture
def builds(monkeypatch):
    """`workspan.index` 를 지은 수 — 요청 하나에 한 번이어야 한다(리뷰 Important 2: 번호를 치면 세 번 지었다)."""
    calls = {"n": 0}
    real = workspan.index

    def index(conn):
        calls["n"] += 1
        return real(conn)

    monkeypatch.setattr(workspan, "index", index)
    return calls


def test_number_query_builds_the_work_index_once_per_view(conn, cold, works, builds):
    """차례별(조각·쪽)·만든 순·상태별 — 처음 이슈 번호를 쳐도 한 요청에 일 색인은 한 번만 짓는다. 거른 결과는 그대로다."""
    c = works
    q = str(c["a"])
    h = fv.render_list_fragment("T", q=q)
    assert builds["n"] == 1 and _wline(h).startswith(f"#{c['a']} · 일 아직")
    builds["n"] = 0
    fv.render_page("T", q=q)
    assert builds["n"] == 1
    builds["n"] = 0
    code, h = mv.render_rows({"q": [q]})
    assert code == 200 and builds["n"] == 1 and _data_first(h, c["b"]) == c["a"]
    builds["n"] = 0
    mv.render_page({"q": [q]})
    assert builds["n"] == 1
    builds["n"] = 0
    h = issues.render_issues_page("T", q=q)
    assert builds["n"] == 1 and _data_first(h, c["b"]) == c["a"]


def test_turn_line_for_a_work_off_the_list_reuses_the_same_index(conn, cold, capped, works, builds):
    """목록에 그 일의 행이 없어 칸 아래 한 줄을 색인에서 찾을 때도 다시 짓지 않는다(`render_list(works=)`)."""
    c = works
    h = fv.render_list_fragment("T", q=str(c["e"]))
    assert builds["n"] == 1 and _wline(h).startswith(f"#{c['e']} · 일 끝남 ")


def test_leading_zero_number_does_not_take_the_work_in_sql_either(conn, works):
    """리뷰 Minor — 앞자리가 0 인 글(`0` + 처음 번호)은 `filter_match`·화면처럼 SQL 도 처음 번호 맞춤을 안 탄다(글자로 견준다)."""
    c = works
    q = "0" + str(c["a"])
    assert not tracker.filter_match(q, "무관", [c["b"]], first=c["a"])
    assert c["b"] not in {r["id"] for r in tracker.list_issues(conn, q=q)}
    assert c["b"] not in {r["id"] for r in tracker.made_rows(conn, q=q)["rows"]}
    assert tracker.made_count(conn, q) == tracker.made_rows(conn, q=q)["total"] == 0
