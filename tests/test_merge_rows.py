"""머지 큐 행·줄 자료(이슈 #2413 판 1) — 순수 dict 로 꼬리 글·시각·나눔을 잰다.

그물의 축: ① 도는 중·자동 차례·승인 대기·실패 행의 꼬리와 오른쪽 시각 ② 정지한 줄·머지 뒤 작업 줄의 차례는 「시각 모름」
③ 손댈 것 / 도는 중·차례 나눔 ④ 해소된 실패는 해소한 오늘 머지 행에 묶이고, 전부 보기에서는 제 행 ⑤ 줄 행(작업 3).
글자는 시안 `work/core.js` 의 말이 정본이다(`queueRow`·`runRow`·`failRow`·`mergedTail`·`laneBusy`).
"""
import datetime as dt
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest  # noqa: E402

import config  # noqa: E402
import merge_rows  # noqa: E402
import merge_rows_view  # noqa: E402
import merge_queue  # noqa: E402
import merge_worker  # noqa: E402
import tracker  # noqa: E402

NOW = dt.datetime(2026, 12, 4, 15, 0, 0)


def _mr(rid, state, branch="b", repo="edge", issue=7, updated="2026-12-04T14:00:00", detail="", created=None,
        bump=0, base="develop"):
    return {"id": rid, "issue_id": issue, "repo": repo, "branch": branch, "base": base, "state": state,
            "detail": detail, "green": "초록", "created": created or updated, "updated": updated, "bump": bump}


def _run_band(**over):
    b = {"state": "running", "idx": 2, "total": 7, "current": {"name": "pytest"}, "no_stage_data": False,
         "remote_batch": False, "elapsed_sec": 273, "normal": {"sec": 389.0, "seed": False}, "late_sec": None,
         "expect_end_hm": "15:01", "stages": []}
    b.update(over)
    return b


def _q_band(start="15:06", end="15:18", **over):
    b = {"state": "approved", "expect_start_hm": start, "expect_end_hm": end, "start_unknown": False,
         "normal": {"sec": 389.0, "seed": False}, "stages": []}
    b.update(over)
    return b


def _facts(**over):
    f = {"now": NOW, "rows": [], "halts": {}, "halt_meta": {}, "repairs": {}, "bands": {}, "normals": {},
         "briefs": {}, "titles": {}, "alive": {"edge": True, "claude": True, "watchdog": True}, "owned": set(),
         "deploying": False, "pending": {}, "marks": {}, "auto": True}
    f.update(over)
    f["rows"] = sorted(f["rows"], key=lambda r: -r["id"])
    return f


def _by_id(items, rid):
    return next(x for x in items if x["id"] == rid)


def _live(f, rid):
    out = merge_rows.live_items(f)
    return _by_id(out["needs"] + out["live"], rid)


# ── 도는 중 ─────────────────────────────────────────────────────────────────

def test_run_item_tail_and_time():
    rows = [_mr(1, "running")]
    it = _live(_facts(rows=rows, bands={1: _run_band()}, titles={7: "제목"}), 1)
    assert it["tail"] == "pytest 2/7 · 4분 33초째 / 보통 6분 29초"
    assert it["time"] == "15:01쯤 머지"
    assert (it["kind"], it["word"], it["title"], it["two"]) == ("run", "도는 중", "#7 제목", True)
    assert it["band"]["idx"] == 2 and it["repo"] == "edge" and it["repo_label"] == "EdgeSquare"
    it = _live(_facts(rows=rows, bands={1: _run_band(late_sec=60)}), 1)
    assert it["tail"].endswith(" · 보통보다 1분 늦음") and it["time"] == "늦음"
    it = _live(_facts(rows=rows, bands={1: _run_band(normal={"sec": None, "seed": False}, expect_end_hm=None)}), 1)
    assert it["tail"] == "pytest 2/7 · 4분 33초째 / 보통 기록 없음" and it["time"] == "시각 모름"
    it = _live(_facts(rows=rows, bands={1: _run_band(no_stage_data=True, remote_batch=True, elapsed_sec=365,
                                                     normal={"sec": 768.5, "seed": False})}), 1)
    assert it["tail"] == "원격 게이트(단계 모름) · 6분 5초째 / 보통 12분 48초"
    it = _live(_facts(rows=rows, bands={1: _run_band(no_stage_data=True)}), 1)
    assert it["tail"].startswith("단계 자료 없음 · ")


# ── 자동 차례 ───────────────────────────────────────────────────────────────

def test_a_run_of_a_home_that_went_silent_is_unknown(monkeypatch):
    """집이 안 닿으면 돌던 머지가 아직 도는지 모른다 — 「도는 중」도 지난 시간도 말하지 않고 줄도 같다(이슈 #20676)."""
    f = _facts(rows=[{**_mr(1, "running"), "pc": "w1"}], bands={1: _run_band()}, titles={7: "제목"})
    monkeypatch.setitem(merge_rows.config.MERGE_REPOS, "edge", {**merge_rows.config.MERGE_REPOS["edge"], "home": "w1"})
    lost = [""]
    monkeypatch.setattr(merge_rows.pcmark, "lost_text", lambda pc: lost[0])
    assert _live(f, 1)["word"] == "도는 중"
    lost[0] = "w1 이 3분째 닿지 않는다 · 마지막 값"
    it, lane = _live(f, 1), next(x for x in merge_rows.lane_rows(f) if x["key"] == "edge")
    assert (it["word"], it["tail"], it["time"], it["band"]) == ("모름", "모름 — " + lost[0], "시각 모름", None)
    assert lane["word"] == "모름" and lane["cells"]["now"] == ("lost", "#7 모름") and lane["cells"]["gate"] == "#7 모름"
    page = merge_rows.merge_queue.merge_rows_view.item_html(it) + merge_rows.merge_queue.merge_rows_view.lane_html(lane)
    assert "progress_activity" not in page and page.count("priority_high") >= 2


def test_queue_item_tail_and_time():
    it = _live(_facts(rows=[_mr(1, "approved")], bands={1: _q_band()}), 1)
    assert (it["tail"], it["time"], it["kind"], it["word"]) == ("다음 차례 · 15:06 시작", "15:18쯤 머지", "queue",
                                                                "자동 차례")
    assert it["band"] is None and it["two"] is True
    rows = [_mr(1, "approved"), _mr(2, "approved"), _mr(3, "approved")]
    it = _live(_facts(rows=rows, bands={3: _q_band("15:30", "15:42")}), 3)
    assert it["tail"] == "3째 · 15:30 시작"
    it = _live(_facts(rows=[_mr(1, "approved")],
                      bands={1: _q_band(None, None, start_unknown=True)}), 1)
    assert (it["tail"], it["time"]) == ("다음 차례 · 시작 시각 모름", "시각 모름")
    it = _live(_facts(rows=[_mr(1, "approved", detail="보류(1/3): 충돌 예측")], bands={1: _q_band()}), 1)
    assert it["tail"] == "다음 차례 · 보류 — 보류(1/3): 충돌 예측 · 15:06 시작"
    it = _live(_facts(rows=[_mr(1, "approved")], bands={1: _q_band()}, alive={"edge": False}), 1)
    assert it["tail"] == "다음 차례 · 워커가 안 떠 있음 — 5분 안에 타이머가 집는다 · 15:06 시작"


def test_queue_item_in_halted_lane():
    """정지한 줄의 차례 — 수리가 있으면 「정지 풀리면 n째」와 띠의 시각, 없으면 「시각 모름」(Review Focus 3)."""
    halt = {"halts": {"edge": "게이트 red"}, "halt_meta": {"edge": {"issue": 9, "row": 50, "branch": "x", "reds": 1}}}
    q = [_mr(52, "approved", issue=3), _mr(53, "approved", issue=4)]
    repair = _mr(51, "running", issue=9)
    bands = {51: _run_band(), 52: _q_band(), 53: _q_band()}
    f = _facts(rows=q + [repair], bands=bands, titles={9: "수리감"}, **halt)
    it = _live(f, 53)
    assert it["tail"] == "정지 풀리면 2째 · 15:06 시작" and it["time"] == "15:18쯤 머지"
    assert _live(f, 51)["title"].endswith(" (수리)")
    f = _facts(rows=q, bands=bands, **halt)
    it = _live(f, 53)
    assert (it["tail"], it["time"]) == ("정지 — 풀려야 2째 · 시작 시각 모름", "시각 모름")


def test_a_queue_item_of_a_home_nobody_could_ask_says_no_start_time():
    rows, bands = [_mr(2, "approved")], {2: _q_band()}
    assert _live(_facts(rows=rows, bands=bands), 2)["tail"] == "다음 차례 · 15:06 시작"
    assert _live(_facts(rows=rows, bands=bands, unsure={"edge"}), 2)["tail"] == "다음 차례 · 시작 시각 모름"


def test_queue_item_after_merge_work():
    """머지 뒤 작업(배포가 도는 중 · 명시 워커가 줄을 쥠, 도는 행 0) 동안의 차례는 「시각 모름」."""
    assert merge_worker.deploy_spec(merge_rows.config.MERGE_REPOS["claude"])
    rows = [_mr(1, "approved", repo="claude"), _mr(2, "approved", repo="claude")]
    bands = {1: _q_band(), 2: _q_band()}
    it = _live(_facts(rows=rows, bands=bands, deploying=True), 2)
    assert (it["tail"], it["time"]) == ("2째 · 머지 뒤 작업이 끝나면 · 시작 시각 모름", "시각 모름")
    rows = [_mr(1, "approved"), _mr(2, "approved")]
    it = _live(_facts(rows=rows, bands=bands, owned={"edge"}), 2)
    assert (it["tail"], it["time"]) == ("2째 · 머지 뒤 작업이 끝나면 · 시작 시각 모름", "시각 모름")
    # 배포 저장소가 아니면 배포가 돌아도, 줄에 도는 행이 있으면 워커가 쥐어도 보통 차례다
    assert _live(_facts(rows=rows, bands=bands, deploying=True), 2)["tail"] == "2째 · 15:06 시작"
    run = _mr(3, "running")
    it = _live(_facts(rows=rows + [run], bands={**bands, 3: _run_band()}, owned={"edge"}), 2)
    assert it["tail"] == "2째 · 15:06 시작"
    assert _live(_facts(rows=rows, bands=bands, owned=None), 2)["tail"] == "2째 · 15:06 시작"


# ── 나눔 ────────────────────────────────────────────────────────────────────

def test_needs_and_live_split():
    rows = [_mr(1, "waiting", updated="2026-12-04T14:10:00"),
            _mr(2, "failed", branch="f2", updated="2026-12-04T14:20:00"),
            _mr(3, "failed", branch="f3", updated="2026-12-04T14:30:00"),
            _mr(4, "failed", branch="f4"), _mr(5, "failed", branch="f5"),
            _mr(6, "failed", branch="m"), _mr(9, "merged", branch="m"),
            _mr(7, "running"), _mr(8, "approved", repo="claude"), _mr(10, "approved")]
    repairs = {2: {"key": "failed"}, 3: {"key": "repair_idle", "mins": 2}, 4: {"key": "repairing", "mins": 1},
               5: {"key": "reregistered", "later": 11}, 6: {"key": "superseded"}}
    out = merge_rows.live_items(_facts(rows=rows, repairs=repairs, bands={7: _run_band()}))
    assert [x["id"] for x in out["needs"]] == [3, 2, 1]
    # 수리 중(4)은 오늘 끝남이 아니라 도는 중 · 차례에 선다(이슈 #20030) — 도는 행 뒤, 차례 앞
    assert [x["id"] for x in out["live"]] == [7, 4, 10, 8]
    assert merge_rows.live_head(out["live"]) == "도는 중 1 · 수리 1 · 차례 2 · 보통 시간으로 셈"


def test_repair_rows_place_by_who_must_act():
    """사람 손이 필요한 수리 상태만 손댈 것, 일이 이어지는 것은 도는 중 · 차례, 이미 들어간 것은 오늘 끝남(이슈 #20030)."""
    rows = [_mr(i, "failed", branch=f"f{i}", updated="2026-12-04T10:00:00") for i in range(1, 8)]
    rows.append(_mr(8, "failed", branch="f8", updated="2026-12-03T10:00:00"))
    rows += [_mr(i, "failed", branch=f"f{i}", updated="2026-12-04T10:00:00") for i in (9, 10, 11, 12)]
    repairs = {1: {"key": "repairing", "mins": 52, "last": 3}, 2: {"key": "repair_wait", "wait": 2258},
               3: {"key": "repair_idle", "mins": 5, "ask": "perm"}, 4: {"key": "repair_held", "bg": "d4de07fb"},
               5: {"key": "repair_over", "last": 35, "waited": (2258, "merged")}, 6: {"key": "failed"},
               7: {"key": "landed"}, 8: {"key": "landed"},
               9: {"key": "repair_held", "stuck": "person", "bg": "cafecafe"}, 10: {"key": "repair_held", "stuck": "unswept"},
               11: {"key": "repair_wait", "wait": 2258, "stuck": "lane"},
               12: {"key": "repairing", "other": True, "mins": 10}}
    f = _facts(rows=rows, repairs=repairs)
    out = merge_rows.live_items(f)
    assert [(x["id"], x["kind"], x["word"]) for x in out["live"]] == [
        (1, "fix", "수리 중"), (12, "fix", "수리 중"), (2, "fixw", "머지 기다림"), (4, "fixh", "수리 보류")]
    assert {(x["id"], x["kind"]) for x in out["needs"]} == {(i, "fail") for i in (3, 5, 6, 9, 10, 11)}
    assert merge_rows.live_head(out["live"]).startswith("도는 중 0 · 수리 4 · ")
    tail = {x["id"]: x["tail"] for x in out["live"] + out["needs"]}
    assert tail[1].startswith("수리 세션 52분째 · 마지막 활동 3분 전 · ")
    assert tail[2].startswith("수리 멈춤 — 큐 2258 머지를 기다린다 · ")
    assert tail[3].startswith("수리 세션이 멈춰 권한 답을 기다린다(5분째) · ")
    assert tail[4].startswith("산 세션 d4de07fb 때문에 수리 발사 보류 · ")
    assert tail[5].startswith("수리 세션이 끝났는데 재등록 안 됨 · 기다리던 큐 2258 머지됨 · ")
    assert tail[6].startswith("수리 세션이 뜬 적 없음 · ")
    assert tail[9].startswith("사람을 기다리는 세션 cafecafe 때문에 수리 발사 보류 · ")
    assert tail[10].startswith("수리 발사 보류 — 저절로 다시 안 뜬다 · ")
    assert tail[11].startswith("수리 멈춤 — 큐 2258 머지를 기다린다(그 머지도 막혔다) · ")
    assert tail[12].startswith("이 이슈의 세션 10분째 · ")
    assert merge_rows.row_sig(f, rows[3]) != merge_rows.row_sig(f, rows[8]), "막힌 까닭이 바뀌면 몸통을 새로 받는다"
    done = merge_rows.done_items(f, {})["items"]
    assert [(x["id"], x["tail"]) for x in done] == [(7, "이미 들어감 — 다른 요청에 얹혀 머지됨")], "어제 것은 안 쌓인다"
    assert {x["id"] for x in merge_rows.done_items(f, {}, show_all=True)["items"]} == {7, 8}


# ── 전부 보기 쪽 나누기(이슈 #20252) ─────────────────────────────────────────────

def test_page_span_clamps():
    S = merge_rows.page_span
    assert S(250, 1) == {"n": 1, "pages": 3, "start": 0, "end": 100, "total": 250}
    assert S(250, 2) == {"n": 2, "pages": 3, "start": 100, "end": 200, "total": 250}
    assert S(250, 3) == {"n": 3, "pages": 3, "start": 200, "end": 250, "total": 250}           # 끝 쪽은 남은 만큼
    assert S(250, 9)["n"] == 3 and S(250, 0)["n"] == 1 and S(250, -4)["n"] == 1              # 범위 밖은 끝으로 붙는다
    assert S(250, "x")["n"] == 1 and S(250, None)["n"] == 1 and S(250, "2")["n"] == 2        # 숫자 아님은 1쪽
    assert S(0, 5) == {"n": 1, "pages": 1, "start": 0, "end": 0, "total": 0}                 # 없어도 1쪽 하나
    assert S(100, 2) == {"n": 1, "pages": 1, "start": 0, "end": 100, "total": 100}


def _many(n):
    """머지된 행 n 개 — id 가 클수록 늦게 바뀌었다(최근 것부터 = id 내림)."""
    base = dt.datetime(2026, 11, 1)
    return [_mr(i, "merged", branch=f"b{i}", updated=(base + dt.timedelta(minutes=i)).isoformat(timespec="seconds"))
            for i in range(1, n + 1)]


def test_all_page_slices_on_the_server():
    rows = _many(250) + [_mr(999, "approved", branch="live")]           # 산 요청은 전부 보기 목록 밖
    first, span = merge_rows.all_page(rows, {}, {}, 1)
    assert [r["id"] for r in first] == list(range(250, 150, -1)) and span["total"] == 250
    mid, span = merge_rows.all_page(rows, {}, {}, 2)
    assert [r["id"] for r in mid] == list(range(150, 50, -1)) and span["n"] == 2
    last, span = merge_rows.all_page(rows, {}, {}, 3)
    assert [r["id"] for r in last] == list(range(50, 0, -1)) and span == {"n": 3, "pages": 3, "start": 200, "end": 250,
                                                                         "total": 250, "all": 250}
    over, span = merge_rows.all_page(rows, {}, {}, 40)
    assert [r["id"] for r in over] == [r["id"] for r in last] and span["n"] == 3
    # `at` — 그 큐 번호가 든 쪽이 쪽 번호를 이긴다. 목록에 없는 번호는 쪽 번호 그대로
    assert merge_rows.all_page(rows, {}, {}, 1, at=120)[1]["n"] == 2
    assert merge_rows.all_page(rows, {}, {}, 1, at="30")[1]["n"] == 3
    assert merge_rows.all_page(rows, {}, {}, 2, at=999)[1]["n"] == 2
    assert merge_rows.all_page(rows, {}, {}, 2, at="x")[1]["n"] == 2


def test_filter_reqs_matches_branch_repo_and_number():
    """필터 칸의 서버 거름(이슈 #20485 판단 4) — 브랜치·저장소·`#이슈번호`, 번호꼴은 이슈 번호·요청 번호의 앞자리."""
    rows = [_mr(11, "merged", branch="feat x", repo="edge", issue=123),
            _mr(12, "merged", branch="fix y", repo="claude", issue=45),
            _mr(13, "canceled", branch="feat z", repo="claude", issue=9)]
    ids = lambda q: [r["id"] for r in merge_rows.filter_reqs(rows, q)]   # noqa: E731
    assert ids("#123") == [11] and ids("123") == [11]
    assert ids("feat x") == [11] and ids("feat") == [11, 13]
    assert ids("claude") == [12, 13], "저장소 이름으로도 맞는다"
    assert ids("claude feat") == [13], "낱말은 모두 맞아야 한다"
    assert ids("13") == [13], "요청 번호의 앞자리"
    assert ids("") == [11, 12, 13] and ids("  ") == [11, 12, 13]
    assert ids("zzz") == []


def test_all_page_filters_before_paging_and_at_finds_in_filtered():
    rows = _many(250)
    page, span = merge_rows.all_page(rows, {}, {}, 1, q="b2")
    assert span["all"] == 250
    want = [r["id"] for r in sorted(rows, key=lambda r: -r["id"]) if "b2" in r["branch"]]
    assert span["total"] == len(want) and [r["id"] for r in page] == want[:100]
    assert merge_rows.all_page(rows, {}, {}, 1, at=want[-1], q="b2")[1]["n"] == (len(want) - 1) // 100 + 1, "거른 목록에서 at 이 든 쪽"
    assert merge_rows.all_page(rows, {}, {}, 1, at=999, q="b2")[1]["n"] == 1, "목록에 없는 at 은 쪽 번호 그대로"
    assert merge_rows.all_page(rows, {}, {}, 1, q="nope") == ([], merge_rows.page_span(0, 1) | {"all": 250})


def test_all_page_keeps_the_row_the_search_landed_on():
    """통합검색은 느슨하게 맞춰 친 글 그대로는 안 맞는 요청도 낸다(「feat/find-1」→ 215) — 고른 줄은 거른 목록에도 제 차례에 선다.
    화면 쪽 붙든 줄(`web/rowfind.js` `keep`)처럼 수에는 안 든다."""
    rows = _many(250)
    for at in (249, "115", 1):                                    # 맨 앞 · 가운데 · 맨 뒤
        page, span = merge_rows.all_page(rows, {}, {}, 1, at=at, q="b2")
        ids = [r["id"] for r in page]
        assert int(at) in ids and ids == sorted(ids, reverse=True)
        assert span["total"] == len(merge_rows.filter_reqs(rows, "b2")), "수는 맞은 것만"
    page, span = merge_rows.all_page(rows, {}, {}, 1, at=7, q="nope")
    assert [r["id"] for r in page] == [7] and span["total"] == 0
    page, span = merge_rows.all_page(rows, {}, {}, 1, at=2, q="b1")   # 맞은 것 111건, 2 는 그 사이 — 둘째 쪽
    assert span["n"] == 2 and 2 in [r["id"] for r in page]


def test_done_items_show_all_draws_one_page_only():
    f = _facts(rows=_many(250))
    d = merge_rows.done_items(f, {}, show_all=True, page=2)
    assert [x["id"] for x in d["items"]] == list(range(150, 50, -1))
    assert d["page"]["n"] == 2 and d["page"]["total"] == 250
    assert merge_rows.done_items(f, {})["page"] is None, "기본 화면은 쪽이 없다"


def test_fail_item_tail():
    row = _mr(1, "failed", detail="게이트 종료코드 1\n자세히", updated="2026-12-04T13:42:10")

    def it(brief, repair=None):
        f = _facts(rows=[row], briefs={1: brief}, repairs={1: repair or {"key": "failed"}})
        out = merge_rows.live_items(f)
        return _by_id(out["needs"] + out["live"], 1)
    x = it({"stage": "jsTest", "kind": "빨강"})
    # 수리 상태가 사유보다 앞이다(이슈 #20030) — 두 줄 꼬리에서 상태가 잘리면 화면만 보고 못 안다
    no = "수리 세션이 뜬 적 없음 · "
    assert (x["tail"], x["time"], x["kind"], x["word"]) == (no + "jsTest 단계 · 게이트 종료코드 1", "13:42", "fail", "실패")
    assert it({"stage": "pytest", "kind": "시한 초과"})["tail"] == no + "pytest 단계 · 시한 초과(부하 의심)"
    assert it({"stage": None, "kind": "빨강"})["tail"] == no + "게이트 종료코드 1"
    assert it({"stage": None, "kind": "빨강"}, {"key": "repair_idle", "mins": 10})["tail"] == (
        "수리 세션이 멈춰 답을 기다린다(10분째) · 게이트 종료코드 1")
    assert it({"stage": None, "kind": "빨강"}, {"key": "repair_held"})["tail"] == (
        "산 세션이 있어 수리 발사 보류 · 게이트 종료코드 1")
    row["detail"] = "충돌: main 와 머지 실패 — abort 했다: Auto-merging a.py\nCONFLICT"
    assert it({"stage": "준비", "kind": "빨강"})["tail"] == no + "준비 단계 · 충돌: main 와 머지 실패"


def test_wait_item():
    f = _facts(rows=[_mr(1, "waiting", created="2026-12-04T13:05:00", updated="2026-12-04T13:06:00")])
    x = _by_id(merge_rows.live_items(f)["needs"], 1)
    assert (x["tail"], x["time"], x["kind"], x["word"]) == ("승인해야 차례에 든다", "13:05", "wait", "승인 대기")


# ── 오늘 끝남 ───────────────────────────────────────────────────────────────

def test_resolver_map_first_merge_after_failure():
    rows = [_mr(3, "failed", branch="x"), _mr(5, "merged", branch="x"), _mr(8, "merged", branch="x"),
            _mr(4, "failed", branch="y", detail=merge_worker.BRANCH_ABSENT_HEAD + "y"),
            _mr(6, "merged", branch="y", repo="claude", base="main")]
    assert merge_rows.resolver_map(rows) == {3: 5, 4: 6}


def _resolver_map_ref(rows):
    """옛 `merge_rows.resolver_map`(이슈 #20060 전) — 새 함수가 같은 답을 내는지 대는 자."""
    sup = merge_rows.merge_queue.superseded_fn(rows)
    merged = [r for r in rows if r["state"] == "merged"]
    out = {}
    for f in rows:
        if not sup(f):
            continue
        fid = int(f["id"])
        same = [int(m["id"]) for m in merged if int(m["id"]) > fid
                and (merge_rows._repo(m), m["branch"], m["base"]) == (merge_rows._repo(f), f["branch"], f["base"])]
        if not same:
            same = [int(m["id"]) for m in merged if int(m["id"]) > fid and m["branch"] == f["branch"]
                    and merge_rows._repo(m) != merge_rows._repo(f)]
        if same:
            out[fid] = min(same)
    return out


def test_resolver_map_matches_reference_on_edge_rows():
    a = merge_worker.BRANCH_ABSENT_HEAD
    rows = [
        _mr(1, "failed", branch="x"), _mr(5, "merged", branch="x"), _mr(8, "merged", branch="x"),   # 뒤 머지 가운데 가장 작은 것
        _mr(9, "merged", branch="t"), _mr(10, "failed", branch="t"),                                # 머지가 실패보다 앞 — 해소 아님
        _mr(4, "failed", branch="y", detail=a + "y"), _mr(7, "merged", branch="y", repo="watchdog", base="main"),
        _mr(6, "merged", branch="y", repo="claude", base="main"),                                   # 다른 저장소 여럿 — 가장 작은 것
        _mr(11, "failed", branch="z", detail=a + "z"), _mr(12, "merged", branch="z", repo="claude"),
        _mr(15, "merged", branch="z"),                                                              # 같은 키가 있으면 같은 키가 이긴다
        _mr(20, "failed", branch="w", detail=a + "w"), _mr(22, "merged", branch="w", base="main"),  # 같은 저장소 다른 base — 아님
        _mr(30, "failed", branch="v", repo=""), _mr(31, "merged", branch="v", repo=config.MERGE_REPO_DEFAULT),  # 빈 저장소 = 기본값
        _mr(40, "failed", branch="u"), _mr(41, "merged", branch="u", repo="claude"),                # 브랜치 없음 사유가 아니면 남의 저장소 머지는 아님
        _mr(50, "canceled", branch="x"), _mr(51, "waiting", branch="x"),
    ]
    assert merge_rows.resolver_map(rows) == _resolver_map_ref(rows) == {1: 5, 4: 6, 11: 15, 30: 31}


def test_resolver_map_matches_reference_on_random_rows():
    rnd = random.Random(20060)
    for _ in range(400):
        rows = [{"id": i, "state": rnd.choice(["merged", "failed", "failed", "canceled", "waiting"]),
                 "repo": rnd.choice(["", "edge", "claude", "watchdog"]), "branch": rnd.choice(["a", "b", "c"]),
                 "base": rnd.choice(["main", "develop"]),
                 "detail": rnd.choice(["", merge_worker.BRANCH_ABSENT_HEAD + " x", "게이트 종료코드 1"])}
                for i in range(1, rnd.randint(1, 40))]
        rnd.shuffle(rows)
        assert merge_rows.resolver_map(rows) == _resolver_map_ref(rows), rows


def test_resolver_map_matches_reference_on_copy():
    """라이브 DB 사본의 모든 행 — `MQ_COPY_DB` 가 있을 때만(`tests/test_merge_queue.py` 의 조각 시간 시험과 같은 손잡이)."""
    path = os.environ.get("MQ_COPY_DB")
    if not path:
        pytest.skip("MQ_COPY_DB 없음 — 라이브 사본에서만 잰다")
    c = tracker.connect(path)
    try:
        rows = tracker.merge_reqs(c)
    finally:
        c.close()
    assert merge_rows.resolver_map(rows) == _resolver_map_ref(rows)


def test_done_items_uses_given_resolver(monkeypatch):
    rows = [_mr(3, "failed", branch="x"), _mr(5, "merged", branch="x")]
    monkeypatch.setattr(merge_rows, "resolver_map", lambda rows: (_ for _ in ()).throw(AssertionError("다시 셌다")))
    out = merge_rows.done_items(_facts(rows=rows), {}, resolved={3: 5})
    assert [it["folded"] for it in out["items"] if it["id"] == 5] == [[3]]


def _sup(*ids):
    return {i: {"key": "superseded"} for i in ids}


def test_done_folds_failures_under_todays_merge_only():
    """해소된 실패는 해소한 머지가 오늘 행일 때만 그 행에 묶인다 — 아니면 숨고, 전부 보기에서 제 행(Review Focus 4)."""
    rows = [_mr(10, "merged", branch="a", updated="2026-12-04T14:50:00"),
            _mr(7, "failed", branch="a", updated="2026-12-04T13:00:00"),
            _mr(8, "failed", branch="a", updated="2026-12-04T14:00:00"),
            _mr(4, "merged", branch="c", updated="2026-12-03T10:00:00"),
            _mr(3, "failed", branch="c", updated="2026-12-03T09:00:00")]
    briefs = {7: {"stage": "pytest", "kind": "빨강"}, 8: {"stage": None, "kind": "빨강"}}
    f = _facts(rows=rows, repairs=_sup(3, 7, 8), briefs=briefs)
    out = merge_rows.done_items(f, {})
    assert [x["id"] for x in out["items"]] == [10]
    top = out["items"][0]
    assert top["folded"] == [7, 8] and "실패 2번 뒤(pytest, 게이트)" in top["tail"] and top["two"] is True
    out = merge_rows.done_items(f, {}, show_all=True)
    assert [x["id"] for x in out["items"]] == [10, 8, 7, 4, 3]
    assert all(x["folded"] == [] for x in out["items"])
    for rid, by in ((7, 10), (8, 10), (3, 4)):
        x = _by_id(out["items"], rid)
        assert (x["word"], x["kind"], x["tail"]) == ("실패", "fail", f"해소됨 — 큐 {by} 머지")


def test_done_merged_tail_and_head():
    row = _mr(10, "merged", repo="claude", updated="2026-12-04T14:56:29")
    prog = {10: {"picked_at": "2026-12-04T14:50:00", "finished_at": "2026-12-04T14:56:29", "gate_skipped": 0}}
    x = merge_rows.done_items(_facts(rows=[row]), prog)["items"][0]
    assert (x["tail"], x["time"], x["kind"], x["word"], x["two"]) == ("게이트 6분 29초", "14:56", "ok", "머지됨", False)
    skip = {10: dict(prog[10], gate_skipped=1)}
    assert merge_rows.done_items(_facts(rows=[row]), skip)["items"][0]["tail"] == "게이트 건너뜀"
    marks = {"claude": {"mark": {"sha": "abc"}, "err": False, "pre": 1, "state": {10: "pre"}, "top": None}}
    assert merge_rows.done_items(_facts(rows=[row], marks=marks), prog)["items"][0]["tail"] == "게이트 6분 29초 · 배포 전"
    marks["claude"]["state"] = {10: "ok"}
    assert "배포" not in merge_rows.done_items(_facts(rows=[row], marks=marks), prog)["items"][0]["tail"]
    # 머리 — 오늘 머지·실패·취소, 실패가 모두 해소됐으면 괄호
    rows = [_mr(10, "merged", branch="a"), _mr(11, "merged", branch="b5"), _mr(12, "merged", branch="b6"),
            _mr(5, "failed", branch="b5"), _mr(6, "failed", branch="b6"), _mr(14, "canceled", branch="z")]
    f = _facts(rows=rows, repairs=_sup(5, 6))
    assert merge_rows.done_items(f, {})["head"] == "머지 3 · 실패 2(모두 다시 올려 머지) · 취소 1"
    f = _facts(rows=rows + [_mr(15, "failed", branch="q")], repairs={**_sup(5, 6), 15: {"key": "failed"}})
    assert merge_rows.done_items(f, {})["head"] == "머지 3 · 실패 3 · 취소 1"
    assert merge_rows.done_items(_facts(rows=rows[:3]), {})["head"] == "머지 3"
    many = [_mr(100 + i, "merged", branch=f"m{i}", updated=f"2026-12-04T{10 + i // 6:02d}:{i % 6 * 10:02d}:00")
            for i in range(17)]
    out = merge_rows.done_items(_facts(rows=many), {})
    assert len(out["items"]) == 15 and out["more"] == 2
    assert merge_rows.done_items(_facts(rows=many), {}, show_all=True)["more"] == 0


def test_done_open_failures_and_canceled():
    rows = [_mr(20, "failed", branch="r", updated="2026-12-03T09:00:00"),
            _mr(21, "failed", branch="s", updated="2026-12-04T10:00:00"),
            _mr(22, "canceled", branch="t", detail="사람이 취소\n더", updated="2026-12-04T11:00:00"),
            _mr(23, "canceled", branch="u", updated="2026-12-04T11:30:00")]
    repairs = {20: {"key": "repairing", "mins": 3, "bg": "abc", "issue": 7},
               21: {"key": "reregistered", "later": 12}}
    f = _facts(rows=rows, repairs=repairs)
    out = merge_rows.done_items(f, {})
    assert [x["id"] for x in out["items"]] == [21], "수리 중(20)은 끝난 일이 아니다(이슈 #20030)"
    assert _by_id(out["items"], 21)["tail"] == "다시 등록 — 큐 12"
    assert all(x["kind"] == "fail" for x in out["items"])
    out = merge_rows.done_items(f, {}, show_all=True)
    c = _by_id(out["items"], 22)
    assert (c["kind"], c["word"], c["tail"]) == ("off", "취소", "사람이 취소")
    assert _by_id(out["items"], 23)["tail"] == "취소"
    assert 20 not in [x["id"] for x in out["items"]]
    assert _by_id(merge_rows.live_items(f)["live"], 20)["time"] == "12-03 09:00", "오늘이 아닌 행은 날짜를 붙인다"


# ── 줄 행(작업 3) ────────────────────────────────────────────────────────────

def _lane(f, key):
    return next(x for x in merge_rows.lane_rows(f) if x["key"] == key)


_META = {"issue": 2351, "row": 2101, "branch": "i2351-x", "reds": 1}
_REASON = "게이트 red — 큐 2101 i2351-x (테스트 3건 실패) 이 길어서 자르는 글"


def test_lane_halt_variants():
    """정지가 이기고(판단 34) 꼬리가 수리를 말한다. meta 없는 옛 정지는 「누가 세웠는지 모름」(Review Focus 3)."""
    base = dict(halts={"edge": _REASON}, halt_meta={"edge": _META},
                briefs={2101: {"stage": "jsTest", "kind": "빨강"}})
    rep = _mr(2103, "running", issue=2351)
    lane = _lane(_facts(rows=[rep], bands={2103: _run_band(elapsed_sec=365, expect_end_hm="15:06")}, **base), "edge")
    assert lane["tail"][0] == "#2351 jsTest 실패로 정지 · 수리(큐 2103) pytest 2/7 6분 5초째 · 초록이면 15:06쯤 풀림"
    assert (lane["kind"], lane["word"]) == ("halt", "정지")
    assert lane["cells"]["now"] == ("halt", "정지 — #2351 jsTest 실패")
    assert lane["cells"]["gate"] == "수리 #2351 6분 5초째" and lane["kick"] is None
    lane = _lane(_facts(rows=[_mr(2103, "approved", issue=2351)], **base), "edge")
    assert lane["tail"][0] == "#2351 jsTest 실패로 정지 · 수리(큐 2103) 차례 · 초록이면 풀림"
    assert lane["q"] == 1
    lane = _lane(_facts(**base), "edge")
    assert lane["tail"][0] == "#2351 jsTest 실패로 정지 · 수리 없음 — 눌러서 정지 해제"
    failed = _mr(2101, "failed", issue=2351)
    sigs = set()
    # 머리가 지금 일하는 세션이 있나다(이슈 #20252). 아무도 안 고치면 「수리 세션을 돌려야 한다」, 띄울 실패 행을 알면 「눌러서 띄우기」
    for x, want in (({"key": "repairing", "mins": 12}, "일하는 중 — 수리 세션 12분째 · 기다리면 된다"),
                    ({"key": "repair_held", "bg": "d4de07fb"}, "산 세션 d4de07fb 때문에 수리 발사 보류 · 기다리면 된다"),
                    ({"key": "repair_idle", "mins": 5, "ask": "ask"},
                     "일하는 세션 없음 — 수리 세션이 멈춰 물음의 답을 기다린다(5분째) — 눌러서 보기"),
                    ({"key": "repair_held", "stuck": "unswept"},
                     "일하는 세션 없음 — 수리 발사 보류 — 저절로 다시 안 뜬다 · 수리 세션을 돌려야 한다 — 눌러서 띄우기"),
                    ({"key": "failed", "unread": True}, "수리 세션 상태를 못 읽음 — 눌러서 보기"),
                    ({"key": "landed"}, "수리 없음 — 눌러서 정지 해제"),
                    ({"key": "failed"}, "일하는 세션 없음 — 수리 세션이 뜬 적 없음 · 수리 세션을 돌려야 한다 — 눌러서 띄우기")):
        lane = _lane(_facts(rows=[failed], repairs={2101: x}, **base), "edge")
        assert lane["tail"][0] == f"#2351 jsTest 실패로 정지 · {want}"
        sigs.add(lane["sig"])
    assert len(sigs) == 6, "수리 상태가 바뀌면 줄 몸통을 새로 받는다(못 읽음과 뜬 적 없음만 같다)"
    busy = dict(rows=[failed], repairs={2101: {"key": "repairing", "mins": 12}})
    reds = dict(base, halt_meta={"edge": dict(_META, reds=3)})
    assert _lane(_facts(**busy, **reds), "edge")["tail"][0].endswith(" · 일하는 중 — 수리 세션 12분째 · 기다리면 된다")
    for x in ({"key": "failed"}, {"key": "repair_held"}):
        lane = _lane(_facts(rows=[failed], repairs={2101: x}, **reds), "edge")
        assert lane["tail"][0].endswith(" · 일하는 세션 없음 — 세 번 이어 실패해 더 고치지 않는다 — 눌러서 보기")
    busy["rows"] = [failed, _mr(2100, "running", issue=7)]
    lane = _lane(_facts(**busy, uncertain={2100: "2026-12-04T14:30:00"}, **base), "edge")
    assert lane["tail"][0].endswith(" · 일하는 중 — 수리 세션 12분째 · 확인 불가부터 푼다")
    timeout = dict(base, briefs={2101: {"stage": "pytest", "kind": "시한 초과"}})
    lane = _lane(_facts(**timeout), "edge")
    assert lane["tail"][0].startswith("#2351 시한 초과(부하 의심)로 정지 · ")
    assert lane["cells"]["now"] == ("halt", "정지 — #2351 시한 초과")
    red = dict(base, briefs={2101: {"stage": None, "kind": "빨강"}})
    assert _lane(_facts(**red), "edge")["tail"][0].startswith("#2351 게이트 빨강으로 정지 · ")
    old = dict(base, halt_meta={"edge": None})
    lane = _lane(_facts(**old), "edge")
    assert lane["tail"][0] == "누가 세웠는지 모름 — " + _REASON[:60] and lane["kind"] == "halt"


def test_lane_run_post_queue_ok():
    normals = {"edge": {"sec": 389.0, "seed": False}, "claude": {"sec": 346.2, "seed": True}}
    run = _mr(2103, "running", issue=2346)
    lane = _lane(_facts(rows=[run], bands={2103: _run_band()}, normals=normals), "edge")
    assert lane["tail"][0] == "#2346(큐 2103) pytest 2/7 · 4분 33초째 / 보통 6분 29초 · 15:01쯤 머지"
    assert (lane["kind"], lane["word"]) == ("run", "도는 중")
    assert lane["cells"]["now"] == ("run", "#2346 pytest") and lane["cells"]["gate"] == "#2346 4분 33초째"
    assert lane["cells"]["batch"] == "—"
    # 머지 뒤 작업 — 배포가 도는 중(배포 저장소) · 명시 워커가 줄을 쥠
    lane = _lane(_facts(deploying=True, normals=normals), "claude")
    assert (lane["kind"], lane["word"]) == ("post", "머지 뒤 작업")
    assert lane["tail"][0] == "머지 뒤 작업 — 배포가 도는 중 · 끝나야 다음 차례 — 시각 모름"
    assert lane["cells"]["now"] == ("post", "머지 뒤 작업")
    assert _lane(_facts(deploying=True), "edge")["kind"] == "ok", "배포 저장소가 아니다"
    lane = _lane(_facts(owned={"edge"}), "edge")
    assert lane["tail"][0] == "머지 뒤 작업 — 워커가 줄을 쥐고 있다 · 끝나야 다음 차례 — 시각 모름"
    assert _lane(_facts(owned=None), "edge")["kind"] == "ok", "못 읽은 워커는 머지 뒤 작업이 아니다"
    assert _lane(_facts(rows=[run], bands={2103: _run_band()}, owned={"edge"}), "edge")["kind"] == "run"
    # 차례 기다림
    a = 40
    rows = [_mr(a, "approved")]
    lane = _lane(_facts(rows=rows, alive={"edge": False}), "edge")
    assert (lane["kind"], lane["word"], lane["q"]) == ("queue", "차례 기다림", 1)
    assert lane["tail"][0] == f"다음은 큐 {a} · 워커가 안 떠 있음 — 5분 안에 타이머가 집는다"
    assert lane["kick"] == a and lane["cells"]["now"] == ("queue", "워커 기다림")
    lane = _lane(_facts(rows=rows, alive={"edge": True}), "edge")
    assert lane["tail"][0] == f"다음은 큐 {a} · 워커가 도는 중 — 곧 집는다"
    assert lane["kick"] is None and lane["cells"]["now"] == ("queue", "곧 집는다")
    # 쉼
    lane = _lane(_facts(normals=normals), "edge")
    assert (lane["kind"], lane["word"], lane["q"]) == ("ok", "쉼", 0)
    assert lane["tail"][0] == "게이트 보통 6분 29초" and lane["cells"]["gate"] == "보통 6분 29초"
    assert lane["cells"]["now"] == ("ok", "쉼")
    assert _lane(_facts(normals=normals), "claude")["tail"][0] == "게이트 보통 5분 46초(로그 추정)"
    assert _lane(_facts(), "edge")["tail"][0] == "게이트 보통 기록 없음"
    assert [x["key"] for x in merge_rows.lane_rows(_facts())] == list(merge_rows.config.MERGE_REPOS)
    assert _lane(_facts(), "edge")["label"] == "EdgeSquare"


def test_lane_out_part(monkeypatch):
    lane = _lane(_facts(pending={"edge": (3, "")}), "edge")
    assert lane["tail"][-1] == "push 대기 3" and lane["cells"]["out"] == "push 대기 3"
    assert _lane(_facts(pending={"edge": (None, "")}), "edge")["tail"][-1] == "push 대기 세는 중"
    assert _lane(_facts(pending={"edge": (None, "fetch 실패")}), "edge")["tail"][-1] == "push 대기 확인 못 함"
    monkeypatch.setitem(merge_rows.config.MERGE_REPOS, "watchdog", {
        "label": "관제소", "path": "/nonexistent/fake-wd", "base": "main", "gate": ["bin/claude-test"],
        "push": {"how": "direct", "window": False, "after_merge": True},
        "deploy": {"cmd": ["bin/deploy-console"], "cwd": "", "timeout": 300}})
    rows = [_mr(20, "merged", repo="watchdog", branch="w20", updated="2026-12-04T14:45:00"),
            _mr(21, "merged", repo="watchdog", branch="w21", updated="2026-12-04T14:57:00")]
    marks = {"watchdog": {"mark": {"sha": "abc"}, "err": False, "pre": 2, "state": {20: "pre", 21: "pre"},
                          "top": None}}
    pending = {"watchdog": (0, "")}
    lane = _lane(_facts(rows=rows, marks=marks, pending=pending), "watchdog")
    assert lane["tail"][-1] == "push 대기 0 · 배포 전 1건", "10분 넘은 것만 꼬리에(판단 36)"
    assert lane["cells"]["out"] == "push 대기 0 · 배포 전 2건"
    marks["watchdog"].update(pre=0, state={20: "ok", 21: "ok"})
    lane = _lane(_facts(rows=rows, marks=marks, pending=pending), "watchdog")
    assert lane["cells"]["out"] == "push 대기 0 · 배포 최신" and lane["tail"][-1] == "push 대기 0"
    marks["watchdog"].update(mark=None, state={}, pre=0)
    assert _lane(_facts(rows=rows, marks=marks, pending=pending), "watchdog")["cells"]["out"].endswith(
        "배포 기록 없음")


# ── 판 2: 오늘 끝남 더 보기 수 · 상태 서명 ─────────────────────────────────────

def test_done_more_counts_only_todays_merges():
    """해소 안 된 실패는 자르지 않고, 남는 자리에 오늘 머지 — `more` 는 못 실은 오늘 머지 수(판 1 리뷰 Minor ②)."""
    many = [_mr(100 + i, "merged", branch=f"m{i}", updated=f"2026-12-04T1{i % 10}:0{i % 6}:00") for i in range(17)]
    fails = [_mr(1, "failed", branch="f1", updated="2026-12-03T09:00:00"),
             _mr(2, "failed", branch="f2", updated="2026-12-03T08:00:00")]   # 오래된 실패도 잘리지 않는다
    repairs = {1: {"key": "reregistered", "later": 98}, 2: {"key": "reregistered", "later": 99}}
    out = merge_rows.done_items(_facts(rows=many + fails, repairs=repairs), {})
    ids = [x["id"] for x in out["items"]]
    assert len(ids) == 15 and 1 in ids and 2 in ids
    assert out["more"] == 4
    ups = [x["row"]["updated"] for x in out["items"]]
    assert ups == sorted(ups, reverse=True)


def _sig(f, r):
    import merge_queue
    return merge_rows.row_sig(f, r, merge_queue.lane_positions(f["rows"]))


def test_row_sig_tracks_what_the_body_draws():
    import merge_queue
    a = _mr(40, "approved", detail="자동 처리 대기")
    f = _facts(rows=[a])
    assert _sig(f, a) == _sig(_facts(rows=[a]), a)
    base = _sig(f, a).split("|")
    assert "k" not in base and "b" not in base and "held" not in base and "h" not in base
    assert "k" in _sig(_facts(rows=[a], alive={"edge": False}), a).split("|")
    front = _mr(30, "approved", detail="자동 처리 대기")
    assert "b" in _sig(_facts(rows=[a, front]), a).split("|")
    held = dict(a, detail="보류(1/3): 충돌 예측")
    assert "held" in _sig(_facts(rows=[held]), held).split("|")
    assert "h" in _sig(_facts(rows=[a], halts={"edge": "x"}), a).split("|")
    fl = _mr(5, "failed")
    assert _sig(_facts(rows=[fl], repairs={5: {"key": "failed"}}), fl) != _sig(
        _facts(rows=[fl], repairs={5: {"key": "repairing", "mins": 1}}), fl)
    w = _mr(6, "waiting")
    assert _sig(_facts(rows=[w]), w) != _sig(_facts(rows=[w], halts={"edge": "x"}), w)
    assert merge_rows.row_sig(f, a) == merge_rows.row_sig(f, a, None)
    f = _facts(rows=[a, front, fl, w], repairs={5: {"key": "failed"}})
    pos = merge_queue.lane_positions(f["rows"])
    li = merge_rows.live_items(f)
    for it in li["needs"] + li["live"]:
        assert it["sig"] == merge_rows.row_sig(f, it["row"], pos), it["id"]
    for it in merge_rows.done_items(f, {})["items"]:
        assert it["sig"] == merge_rows.row_sig(f, it["row"])


def test_lane_sig_tracks_the_lane_body():
    def sig(**over):
        return _lane(_facts(**over), "edge")["sig"]
    seen = [sig(halts={"edge": _REASON}, halt_meta={"edge": _META})]
    seen.append(sig(halts={"edge": _REASON}, halt_meta={"edge": _META},
                    rows=[_mr(2103, "approved", issue=2351, detail="자동 처리 대기")]))
    seen.append(sig(pending={"edge": (0, "")}))
    seen.append(sig(pending={"edge": (3, "")}))
    seen.append(sig(pending={"edge": (None, "")}))
    seen.append(sig(rows=[_mr(40, "approved", detail="자동 처리 대기")], alive={"edge": False}))
    assert len(set(seen)) == len(seen), seen
    assert sig() == sig()


# ── 판 2: 확인 불가 ───────────────────────────────────────────────────────────

def test_uncertain_item_and_lane():
    unc = {5: "2026-12-04T14:40:00"}
    rows = [_mr(5, "running")]
    f = _facts(rows=rows, uncertain=unc)
    out = merge_rows.live_items(f)
    assert 5 not in [x["id"] for x in out["live"]]
    it = _by_id(out["needs"], 5)
    assert (it["kind"], it["word"], it["time"]) == ("unc", "확인 불가", "14:40")
    assert it["tail"] == "워커가 머지 도중 멈춰 결과를 못 쟀다 · 풀기 전엔 이 저장소가 안 민다"
    assert it["sig"].endswith("|u")
    lane = _lane(f, "edge")
    assert (lane["kind"], lane["word"]) == ("unc", "확인 불가")
    assert lane["tail"][0] == "#7(큐 5) 확인 불가 — 눌러서 풀기"
    assert lane["cells"]["now"] == ("unc", "확인 불가 — 큐 5")
    assert lane["cells"]["gate"] == _lane(_facts(), "edge")["cells"]["gate"]
    assert _lane(_facts(rows=rows, uncertain=unc, halts={"edge": "x"}), "edge")["kind"] == "halt"
    failed = _facts(rows=[_mr(5, "failed")], uncertain=unc, repairs={5: {"key": "failed"}})
    assert _by_id(merge_rows.live_items(failed)["needs"], 5)["kind"] == "fail"
    assert _lane(failed, "edge")["kind"] != "unc"


# ── 판 3: 단계 빠르기 ─────────────────────────────────────────────────────────

def test_stage_pace_rules():
    def b(el, norm, **over):
        return _run_band(current={"name": "pytest", "elapsed_sec": el, "normal_sec": norm}, **over)
    assert merge_rows.stage_pace(b(113, 100)) == ("pytest", 13)
    assert merge_rows.pace_text(b(113, 100)) == "pytest 보통보다 13% 느림"
    assert merge_rows.stage_pace(b(105, 100)) is None, "5% 는 말하지 않는다"
    assert merge_rows.stage_pace(b(106, 100)) is None, "10초 미만 차이"
    assert merge_rows.stage_pace(b(30, 10)) == ("pytest", 200)
    assert merge_rows.stage_pace(b(113, None)) is None
    assert merge_rows.stage_pace(b(113, 100, no_stage_data=True)) is None
    assert merge_rows.stage_pace(b(1125, 1000)) == ("pytest", 13), "12.5 → 13"
    assert merge_rows.pace_text(b(105, 100)) == ""


def test_run_tail_prefers_stage_pace_over_late():
    rows = [_mr(1, "running")]
    band = _run_band(current={"name": "pytest", "elapsed_sec": 113, "normal_sec": 100}, late_sec=60)
    it = _live(_facts(rows=rows, bands={1: band}), 1)
    assert it["tail"] == "pytest 2/7(13% 느림) · 4분 33초째 / 보통 6분 29초" and "늦음" not in it["tail"]
    assert it["tail_fold"] == " / 보통 6분 29초" and it["tail_fold"] in it["tail"]
    assert it["tail"].count("pytest") == 1, "꼬리는 단계 이름을 한 번만(긴 이름이 두 번이면 두 줄 꼬리가 잘린다)"
    assert it["time"] == "늦음"
    it = _live(_facts(rows=rows, bands={1: _run_band(late_sec=60)}), 1)
    assert it["tail"].endswith(" · 보통보다 1분 늦음")


def test_lane_gate_cell_carries_pace():
    run = _mr(2103, "running", issue=2346)
    band = _run_band(elapsed_sec=113, current={"name": "pytest", "elapsed_sec": 113, "normal_sec": 100})
    lane = _lane(_facts(rows=[run], bands={2103: band}), "edge")
    assert lane["cells"]["gate"] == "#2346 1분 53초째 · 13% 느림"
    lane = _lane(_facts(rows=[run], bands={2103: _run_band()}), "edge")
    assert lane["cells"]["gate"] == "#2346 4분 33초째"


# ── 판 3: 배치 게이트 칸·꼬리·다음 push·장비 짧은 이름 ───────────────────────────

def _ans(**gate):
    g = {"name": "배치 게이트", "runs": [{"start": "2026-12-04T11:20:02", "finish": "2026-12-04T11:50:39", "head": "a",
                                       "ok": True, "failed_lanes": []}], "running_since": None, "next": ""}
    g.update(gate)
    return {"gate": g}


def test_lane_batch_cell_tail_and_next_push():
    normals = {"edge": {"sec": 389.0, "seed": False}}

    def lane(ans, **over):
        lx = {"lane": {"edge": ans}, "push_next": {"edge": "2026-12-07T07:00:00"}, "hosts": {"edge": {"short": "lg"}}}
        return _lane(_facts(lanex=lx, pending={"edge": (3, "")}, normals=normals, **over), "edge")
    ln = lane(_ans())
    assert ln["cells"]["batch"] == "11:20 통과"
    assert ln["tail"][1] == "배치 게이트 11:20 통과"
    assert ln["tail"][-1] == "push 대기 3, 다음 월 07:00"
    assert ln["cells"]["out"] == "push 대기 3 · 다음 월 07:00"  # 시안 줄 표 내보내기 칸 「push 18:00」
    assert ln["tail"][0] == "게이트 lg 보통 6분 29초" and ln["cells"]["gate"] == "lg · 보통 6분 29초"
    base = _ans()["gate"]["runs"][0]
    assert lane(_ans(runs=[dict(base, ok=False)]))["cells"]["batch"] == "11:20 실패"
    assert lane(_ans(runs=[dict(base, ok=None)]))["cells"]["batch"] == "11:20 판정 못 함"
    assert lane(_ans(running_since="2026-12-04T14:20:00"))["cells"]["batch"] == "14:20부터 도는 중"
    assert lane(_ans(runs=[]))["cells"]["batch"] == "회차 없음"
    ln = lane(None)
    assert ln["cells"]["batch"] == "—" and len(ln["tail"]) == 2
    ln = _lane(_facts(pending={"edge": (3, "")}, normals=normals), "edge")
    assert ln["cells"]["batch"] == "—" and ln["tail"] == ["게이트 보통 6분 29초", "push 대기 3"]
    assert ln["cells"]["gate"] == "보통 6분 29초"
    assert merge_rows.batch_word(None, NOW) is None and merge_rows.batch_word({}, NOW) is None


# ── 정지 행(이슈 #20115 결정 4) ──────────────────────────────────────────────

def test_needs_rows_is_the_condition_live_items_uses():
    rows = [_mr(1, "waiting", updated="2026-12-04T14:10:00"), _mr(2, "failed", branch="f2", updated="2026-12-04T14:20:00"),
            _mr(3, "failed", branch="f3"), _mr(4, "running"), _mr(5, "running", repo="claude"), _mr(6, "approved")]
    repairs, unc = {2: {"key": "repair_over"}, 3: {"key": "repairing"}}, {4: "2026-12-04T14:30:00"}
    f = _facts(rows=rows, repairs=repairs, uncertain=unc, bands={5: _run_band()})
    assert [r["id"] for r in merge_rows.needs_rows(f["rows"], repairs, unc)] == [4, 2, 1]
    assert [x["id"] for x in merge_rows.live_items(f)["needs"]] == [4, 2, 1]
    assert [r["id"] for r in merge_rows.needs_rows(f["rows"], None, None)] == [1]


def test_halt_items_one_row_per_halted_repo():
    f = _facts(halts={"edge": "2026-12-04T13:16:05 · 큐 50 #9 x 게이트 red — y", "claude": "손으로 세움"},
               halt_meta={"edge": {"issue": 9, "row": 50, "branch": "x", "reds": 1}, "claude": None},
               briefs={50: {"stage": "pytest", "kind": "빨강"}})
    a, b = merge_rows.halt_items(f)
    assert (a["lane"], a["kind"], a["word"]) == ("edge", "halt", "정지")
    assert a["title"] == "머지 큐가 멈췄다 · EdgeSquare · 13:16 부터"
    lanes = {ln["key"]: ln for ln in merge_rows.lane_rows(f)}
    assert a["tail"] == lanes["edge"]["tail"][0] == "#9 pytest 실패로 정지 · 수리 없음 — 눌러서 정지 해제"
    assert b["lane"] == "claude" and b["title"].count(" · ") == 1 and b["tail"] == lanes["claude"]["tail"][0]
    assert merge_rows.halt_items(_facts()) == []


# ── 오늘 머지 · 오늘 정지 칸(이슈 #20179 판 3 작업 5) ─────────────────────────────

def test_lane_today_cells_and_phone_tail():
    """줄 표 칸 둘(「3」·「2번 · 39분」, 정지 0 이면 「0」)과 폰 꼬리 토막(둘 다 0 이면 없다). 값이 없으면 칸은 「—」.
    폰 꼬리는 세 줄에서 잘리므로 오늘 토막은 상태 토막 바로 뒤다 — 배치 게이트·내보내기 뒤면 도는 줄에서 안 보였다(판 3 독립 확인)."""
    today = {"edge": {"merged": 3, "halts": 2, "minutes": 39}, "claude": {"merged": 0, "halts": 0, "minutes": 0}}
    lanex = {"lane": {"edge": {"gate": {"running_since": "2026-12-04T14:00:00", "runs": []}}}}
    f = _facts(pending={"edge": (3, "")}, today=today, lanex=lanex)
    edge, claude = _lane(f, "edge"), _lane(f, "claude")
    assert edge["cells"]["today_merged"] == "3" and edge["cells"]["today_halts"] == "2번 · 39분"
    assert edge["tail"][1:] == ["오늘 머지 3 · 정지 2번", f"배치 게이트 {edge['cells']['batch']}", "push 대기 3"]
    assert claude["cells"]["today_merged"] == "0" and claude["cells"]["today_halts"] == "0"
    assert not any(t.startswith("오늘 머지") for t in claude["tail"])
    one = _lane(_facts(today={"edge": {"merged": 1, "halts": 0, "minutes": 0}}), "edge")
    assert one["tail"][1] == "오늘 머지 1 · 정지 0번"
    gone = _lane(_facts(), "edge")
    assert gone["cells"]["today_merged"] == "—" and gone["cells"]["today_halts"] == "—"
    assert not any(t.startswith("오늘 머지") for t in gone["tail"])


def test_lane_batch_cell_says_the_pc_wait():
    w = {"pc": "lg", "mins": 3, "holders": []}

    def lane(ans, waits):
        return _lane(_facts(lanex={"lane": {"edge": ans}, "batch_wait": waits}), "edge")
    for ans in (_ans(), _ans(running_since="2026-12-04T14:20:00")):
        ln = lane(ans, {"edge": w})
        assert ln["cells"]["batch"] == "lg 자리 기다림 · 3분" and "배치 게이트 lg 자리 기다림 · 3분" in ln["tail"]
    assert lane(_ans(), {"claude": w})["cells"]["batch"] == lane(_ans(), {})["cells"]["batch"] == "11:20 통과"
    assert lane(None, {"edge": w})["cells"]["batch"] == "—"


# ── 시험 줄과 같은 자료(이슈 #2669) ──

def _line(running=(), waiting=(), **kw):
    from test_linewords import line_of
    return line_of(running=running, waiting=waiting, **kw)


def _held(q=1, state="called", **kw):
    from test_linewords import NOW as AT, merge, run
    reqs = [{"id": i, "issue_id": 7, "title": ""} for i in (q, *kw.pop("riders", ()))]
    return merge(q, reqs=reqs, pc="lg", state=state, called=AT - 5, **kw)


def test_called_merge_is_starting_and_leaves_the_waiting_count():
    rows = [_mr(1, "approved"), _mr(2, "approved"), _mr(3, "approved")]
    ln = _lane(_facts(rows=rows, line=_line(running=[_held(1, riders=(2,))])), "edge")
    assert (ln["word"], ln["kind"], ln["cells"]["now"]) == ("시작하는 중", "call", ("call", "시작하는 중"))
    assert ln["q"] == 1 and ln["kick"] is None
    assert merge_rows_view.lane_html(ln).count("play_arrow") == 2


def test_running_gate_keeps_its_word_and_drops_the_bundle_from_the_count():
    rows = [_mr(1, "running"), _mr(2, "approved"), _mr(3, "approved")]
    ln = _lane(_facts(rows=rows, bands={1: _run_band()}, line=_line(running=[_held(1, "run", riders=(2,))])), "edge")
    assert (ln["kind"], ln["q"]) == ("run", 1)


@pytest.mark.parametrize("seat", ["called", "run"])
def test_a_seat_that_stands_before_its_request_turns_running_is_starting(seat):
    # 자리가 running 이 된 뒤 잠깐은 앞 요청이 approved 다 — 블록은 「도는 중」인데 표가 「쉼 · 대기 0」이면 두 말이다
    ln = _lane(_facts(rows=[_mr(1, "approved")], line=_line(running=[_held(1, seat)])), "edge")
    assert (ln["kind"], ln["word"], ln["q"]) == ("call", "시작하는 중", 0)


def test_a_seat_whose_request_already_ended_is_not_starting():
    ln = _lane(_facts(rows=[_mr(1, "merged")], line=_line(running=[_held(1, "run")])), "edge")
    assert ln["kind"] != "call"


def test_line_off_counts_every_approved_row():
    rows = [_mr(1, "approved"), _mr(2, "approved")]
    off = _facts(rows=rows, line=None)
    assert _lane(off, "edge") == _lane(_facts(rows=rows), "edge") and _lane(off, "edge")["q"] == 2


def test_batch_cell_follows_the_line():
    from test_linewords import gate, merge, run, NOW as AT
    w = {"pc": "lg", "mins": 3, "holders": []}

    def cell(line, ans=None):
        f = _facts(lanex={"lane": {"edge": _ans() if ans is None else ans}, "batch_wait": {"edge": w}}, line=line)
        ln = _lane(f, "edge")
        assert f"배치 게이트 {ln['cells']['batch']}" in ln["tail"] or ln["cells"]["batch"] == "—"
        return ln["cells"]["batch"]
    assert cell(_line(waiting=[merge(), merge(), gate(), gate()])) == "줄 3·4번째"
    assert cell(_line(running=[run(cls="batch", label="batch-gate x", ran=480)])) == "lg 8분째"
    assert cell(_line()) == "11:20 통과"                        # 줄에 게이트가 없으면 옛 PC 기다림 말은 안 쓴다
    assert cell({"unread": True}) == "못 읽음"
    assert cell({"unread": True}, ans={"push": {}}) == "—"      # 게이트가 없는 저장소


# ── 줄에서 기다리는 머지는 보류가 아니다(최종 리뷰 Important 1) ──

def _waits(detail, q=2, **kw):
    from test_linewords import merge
    ln = _line(running=[_held(1, "run")], waiting=[merge(q, repo="edge")])
    return _facts(rows=[_mr(1, "running"), _mr(q, "approved", detail=detail)], bands={1: _run_band(), q: _q_band()}, line=ln,
                  alive={"edge": False}, **kw)


LINE_WORDS = "시험 줄 1번째 · 같은 저장소 앞 요청을 기다림"


@pytest.mark.parametrize("detail", ["자동 처리 대기", merge_worker.LINE_WAIT, merge_worker.LINE_BACK + "lg 가 꺼졌다"])
def test_a_merge_waiting_in_the_line_says_the_lines_words(detail):
    f = _waits(detail)
    it, r = _live(f, 2), _by_id(f["rows"], 2)
    assert (it["tail"], it["time"]) == (LINE_WORDS, "4분째")
    assert merge_queue.wait_reason(r, f["rows"], alive=False, now=NOW, line=f["line"]) == (LINE_WORDS, False)
    assert "k" not in it["sig"].split("|")


def test_the_repository_row_waits_for_its_turn():
    f = _waits(merge_worker.LINE_WAIT)
    f["rows"] = [r for r in f["rows"] if r["id"] == 2]
    f["line"]["running"] = []
    ln = _lane(f, "edge")
    assert (ln["cells"]["now"], ln["kick"]) == (("queue", "차례 기다림"), None)
    assert ln["tail"][0].startswith("다음은 큐 2 · 시험 줄 1번째 · ") and "보류" not in ln["tail"][0] and "타이머" not in ln["tail"][0]


def test_a_called_merge_is_starting_in_the_list_too():
    f = _facts(rows=[_mr(1, "approved", detail=merge_worker.LINE_WAIT)], bands={1: _q_band()}, line=_line(running=[_held(1)]))
    assert (_live(f, 1)["tail"], _live(f, 1)["time"]) == ("시작하는 중", "방금")


@pytest.mark.parametrize("detail", ["보류(1/3): 까닭", merge_worker.LINE_WAIT + " · 보류 2/3 유지"])
def test_a_real_hold_stays_a_hold_in_the_line(detail):
    f = _waits(detail)
    off = {**f, "line": None}
    assert _live(f, 2) == _live(off, 2) and "보류 — " in _live(f, 2)["tail"]
    assert _lane(f, "edge")["tail"][0] == _lane(off, "edge")["tail"][0]


@pytest.mark.parametrize("line", [None, {"unread": True}])
def test_line_wait_is_no_hold_without_the_line(line):
    f = _facts(rows=[_mr(2, "approved", detail=merge_worker.LINE_WAIT)], bands={2: _q_band()}, line=line, alive={"edge": False})
    assert "보류" not in _live(f, 2)["tail"] and _lane(f, "edge")["cells"]["now"] == ("queue", "워커 기다림")
    assert merge_queue.is_held(f["rows"][0]), "워커와 당기기의 판정은 그대로다"


def test_a_running_quick_check_keeps_the_now_cell():
    f = _facts(rows=[_mr(1, "running"), _mr(2, "approved")], bands={1: _run_band()}, line=_line(running=[_held(2)]))
    assert _lane(f, "edge")["kind"] == "run"
    f = _facts(rows=[_mr(2, "running")], bands={2: _run_band()}, line=_line(running=[_held(2)]))
    assert _lane(f, "edge")["kind"] == "call"


def test_post_merge_work_wins_over_the_line_in_the_list():
    """머지 뒤 작업이 도는 동안 목록은 표와 같은 까닭을 말한다(재검토 R3) — 줄이 꺼진 때와 같다."""
    f = _waits(merge_worker.LINE_WAIT, owned={"edge"})
    f["rows"] = [r for r in f["rows"] if r["id"] == 2]
    f["line"]["running"] = []
    it, off = _live(f, 2), _live({**f, "line": None}, 2)
    assert (it["tail"], it["time"]) == (off["tail"], off["time"]) and "머지 뒤 작업이 끝나면" in it["tail"]
    assert _lane(f, "edge")["kind"] == "post"
    called = _facts(rows=[_mr(1, "approved", detail=merge_worker.LINE_WAIT)], bands={1: _q_band()},
                    line=_line(running=[_held(1)]), owned={"edge"})
    assert _live(called, 1)["tail"] == "시작하는 중"            # 불린 것은 머지 뒤 작업보다 앞이다



def test_a_called_merge_is_not_post_merge_work_for_the_ones_behind_it():
    """앞 요청이 불려 워커만 떴고 아직 도는 행이 없는 동안, 뒤 요청의 까닭은 줄의 말이다."""
    f = _waits(merge_worker.LINE_WAIT, owned={"edge"})
    f["rows"] = [r for r in f["rows"] if r["id"] == 2]
    f["line"]["running"] = [_held(1)]
    assert "머지 뒤 작업" not in _live(f, 2)["tail"] and "시험 줄" in _live(f, 2)["tail"]
