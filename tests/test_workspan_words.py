"""#20134 판 C Task 9 — 일 조각 글 순수 함수(`workspan.list_frag`·`list_title`·`filter_line`·`head_line`·`pill_word`).

글은 `specs/2026-12-10-work-span-mockups/decisions.md` 2.3 절 표 그대로다. 요약 dict(Brief)는 손으로 짓고, 시각 글은 함수에
넣는 값이지 DB 픽스처가 아니다(DB 를 열지 않는다)."""
import json

import workspan
from workspan import filter_line, head_line, list_frag, list_title, pill_word


def brief(first, *, state="open", closed=None, end=None, blocking=(), left=(), size=2, start="2026-12-08T04:48:00", ids=()):
    return {"first": first, "first_state": state, "first_closed": closed, "start": start, "end": end,
            "blocking": list(blocking), "left": list(left), "size": size, "ids": list(ids) or [first], "blocks": True}


def work(first, **kw):
    """`work_of` 꼴 — 같은 값을 다른 꼴로 싼다."""
    b = brief(first, **kw)
    return {"first": {"id": first, "title": "t", "state": b["first_state"], "closed_at": b["first_closed"]},
            "start": b["start"], "end": b["end"], "blocking": b["blocking"], "left": b["left"], "size": b["size"]}


# ── 거르기 칸 아래 한 줄: 2.3 절 표(서지 않는 경우 4 를 뺀 일곱 줄 + 다섯 밖 0건) ─────────────────────────────────────────

def test_filter_open_with_other_blockers():
    b = brief(20187, blocking=[20187, 20190, 20191, 20192], size=4)
    assert filter_line(b, 4) == "#20187 · 일 아직 — 막는 것 #20187 외 3건 · 이 일 4건 가운데 목록에 4건"


def test_filter_open_only_this_with_left():
    b = brief(2294, blocking=[2294], left=[2300, 2301, 2302], size=12)
    assert filter_line(b, 4) == "#2294 · 일 아직 — 막는 것 #2294 · 남겨 둠 3건 · 이 일 12건 가운데 목록에 4건"


def test_filter_closed_first_work_pending():
    b = brief(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134], size=6)
    assert filter_line(b, 2) == "#20059 · 일 아직 — 막는 것 #20134 · 이 일 6건 가운데 목록에 2건"


def test_filter_pending_with_left():
    b = brief(20111, state="done", closed="2026-12-09T10:00:00", blocking=[20202], left=[1, 2], size=7)
    assert filter_line(b, 4) == "#20111 · 일 아직 — 막는 것 #20202 · 남겨 둠 2건 · 이 일 7건 가운데 목록에 4건"


def test_filter_done():
    b = brief(2348, state="done", closed="2026-12-10T10:00:00", end="2026-12-10T10:19:00", size=14)
    assert filter_line(b, 2) == "#2348 · 일 끝남 12-10 10:19 · 이 일 14건 가운데 목록에 2건"


def test_filter_done_shown_zero_adds_nothing_more():
    b = brief(20093, state="done", closed="2026-12-10T09:00:00", end="2026-12-10T09:59:00", size=5)
    assert filter_line(b, 0) == "#20093 · 일 끝남 12-10 09:59 · 이 일 5건 가운데 목록에 0건"


def test_filter_done_with_left():
    b = brief(2457, state="done", closed="2026-12-09T20:00:00", end="2026-12-09T23:04:00", left=[7], size=10)
    assert filter_line(b, 1) == "#2457 · 일 끝남 12-09 23:04 · 남겨 둠 1건 · 이 일 10건 가운데 목록에 1건"


def test_filter_pending_more_blockers_after_closed_first():
    b = brief(5, state="done", closed="2026-12-09T08:50:00", blocking=[7, 8, 9], size=5)
    assert filter_line(b, 3) == "#5 · 일 아직 — 막는 것 #7 외 2건 · 이 일 5건 가운데 목록에 3건"


# ── 목록 꼬리 글 앞 조각: 다섯 경우 ────────────────────────────────────────────────────────────────────────────────

def test_frag_1_open_first_with_other_blockers():
    b = brief(20187, blocking=[20187, 20190, 20191, 20192], size=4)
    assert list_frag(b, 20187) == "일 아직 · 막는 것 이 이슈 외 3건"


def test_frag_1_open_first_only_this():
    assert list_frag(brief(2294, blocking=[2294], left=[5, 6, 7], size=12), 2294) == "남겨 둠 3건"
    assert list_frag(brief(9, blocking=[9]), 9) == ""


def test_frag_2_closed_first_pending():
    b = brief(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134], size=6)
    assert list_frag(b, 20059) == "일 아직 · 막는 것 #20134 · 이슈 닫힘 12-09 08:50"
    b["blocking"] = [20134, 20135, 20136]
    assert list_frag(b, 20059) == "일 아직 · 막는 것 #20134 외 2건 · 이슈 닫힘 12-09 08:50"
    b["left"] = [1]                                       # 남겨 둔 것은 말하지 않는다(막는 것이 먼저)
    assert "남겨 둠" not in list_frag(b, 20059)


def test_frag_3_done_first():
    b = brief(2348, state="done", closed="2026-12-10T10:00:00", end="2026-12-10T10:19:00", size=14)
    assert list_frag(b, 2348) == "일 끝남 12-10 10:19"
    b["end"] = "2026-12-10T10:00:40"                      # 같은 분이면 조각 없음
    assert list_frag(b, 2348) == ""


def test_frag_5_done_with_left():
    b = brief(2457, state="done", closed="2026-12-09T20:00:00", end="2026-12-09T23:04:00", left=[7, 8], size=10)
    assert list_frag(b, 2457) == "일 끝남 12-09 23:04 · 남겨 둠 2건"
    b["end"] = "2026-12-09T20:00:30"                      # 같은 분
    assert list_frag(b, 2457) == "일 끝남 · 남겨 둠 2건"


def test_frag_4_member_rows():
    b = brief(20059, blocking=[20059, 20134], left=[20300], size=4, ids=[20059, 20134, 20300, 20301])
    assert list_frag(b, 20134) == "처음 #20059"
    assert list_frag(b, 20300) == "처음 #20059 · 남겨 둠"
    done = brief(20059, state="done", closed="2026-12-09T08:50:00", end="2026-12-09T09:00:00")
    assert list_frag(done, 20134) == "처음 #20059"          # 닫힌 일의 구성원도 같다


def test_row_parts_s1_words():
    rp = workspan.row_parts
    b = brief(20187, blocking=[20187, 20203], left=[1], size=4)
    assert rp(b, 20187)["block"] == "이 이슈와 #20203" and rp(b, 20187)["wait"]
    assert rp(b, 20187)["left_n"] == 1                                         # 막혀도 남겨 둔 것 수는 싣는다
    b = brief(20187, blocking=[20187, 20203, 20210, 20211])
    assert rp(b, 20187)["block"] == "이 이슈와 #20203 외 2건"
    done = dict(state="done", closed="2026-12-09T08:50:00")
    assert rp(brief(20181, blocking=[20190, 20182], **done), 20181)["block"] == "#20182 · #20190"   # 작은 번호부터
    assert rp(brief(20181, blocking=[20190, 20182, 20183], **done), 20181)["block"] == "#20182 외 2건"
    assert rp(brief(20181, blocking=[20182, 20190, 20183], left=[20300, 20301], **done), 20181)["left_n"] == 2
    assert rp(brief(20181, blocking=[20182], **done), 20181)["end"] == ""      # 「이슈 닫힘 …」은 조각에 없다(S5)
    m = rp(brief(20059, blocking=[20134], left=[20300]), 20300)
    assert (m["first"], m["left_mark"], m["block"]) == (20059, True, "")
    assert rp(brief(2294, blocking=[2294], left=[5, 6, 7], size=12), 2294) == \
        {"block": "", "wait": False, "first": None, "left_n": 3, "left_mark": False, "end": ""}
    assert rp(brief(9, blocking=[9]), 9)["block"] == "" and not rp(brief(9, blocking=[9]), 9)["wait"]


def test_row_parts_end_matches_list_frag():
    """끝난 일(경우 3·5)의 `end` 는 `list_frag` 의 「일 끝남 …」 규칙과 같은 글이다."""
    rp = workspan.row_parts
    b = brief(2348, state="done", closed="2026-12-10T10:00:00", end="2026-12-10T10:19:00", size=14)
    assert rp(b, 2348)["end"] == "일 끝남 12-10 10:19" and not rp(b, 2348)["wait"]
    b["end"] = "2026-12-10T10:00:40"                      # 같은 분이면 조각 없음
    assert rp(b, 2348)["end"] == ""
    b = brief(2457, state="done", closed="2026-12-09T20:00:00", end="2026-12-09T23:04:00", left=[7, 8], size=10)
    assert (rp(b, 2457)["end"], rp(b, 2457)["left_n"]) == ("일 끝남 12-09 23:04", 2)
    b["end"] = "2026-12-09T20:00:30"                      # 같은 분
    assert rp(b, 2457)["end"] == "일 끝남" and rp(b, 2457)["left_n"] == 2


def test_row_parts_closed_first_waits_without_close_time():
    """닫힌 처음 이슈(경우 2)는 `wait` 이고 닫힌 때를 싣지 않는다 — work_of 꼴도 같다."""
    rp = workspan.row_parts
    w = work(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134], size=6)
    assert rp(w, 20059) == {"block": "#20134", "wait": True, "first": None, "left_n": 0, "left_mark": False, "end": ""}
    m = rp(w, 20134)
    assert (m["first"], m["left_mark"], m["wait"]) == (20059, False, False)


def test_list_title_first_row_only():
    tail = " — 띄우기 전에는 일의 끝을 막지 않는다"
    b = brief(5, blocking=[5, 6, 7], left=[8, 9])
    assert list_title(b, 5) == "막는 것: #5 · #6 · #7\n남겨 둔 것: #8 · #9" + tail
    assert list_title(brief(5, blocking=[5]), 5) == ""          # 열린 처음 이슈가 자기만 막으면 꼬리·값 표처럼 뺀다(이슈 #20284 규칙 6)
    done = dict(state="done", closed="2026-12-09T08:50:00", end="2026-12-09T09:00:00")
    assert list_title(brief(5, left=[8], **done), 5) == "남겨 둔 것: #8" + tail
    assert list_title(brief(5, **done), 5) == ""
    assert list_title(b, 6) == ""


# ── 상세 머리 둘째 줄·알약 낱말 ────────────────────────────────────────────────────────────────────────────────────

def test_head_line_only_when_closed_first_work_pending():
    w = work(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134], size=6, start="2026-12-08T04:48:00")
    assert head_line(w) == "이슈는 12-09 08:50 에 닫혔고 일은 아직이다 — 막는 것 #20134 · 이 일 6건 · 12-08 04:48 시작"
    assert head_line(brief(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134], size=6)) == head_line(w)
    assert head_line(work(1, blocking=[1])) == ""                                                  # 열림
    assert head_line(work(1, state="done", closed="2026-12-09T08:50:00", end="2026-12-09T09:00:00")) == ""   # 끝남


def test_pill_word_pair():
    w = work(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134], size=6)
    assert pill_word(w, 20059) == "닫힘 · 일 아직"
    assert pill_word(brief(20059, state="done", closed="2026-12-09T08:50:00", blocking=[20134]), 20059) == "닫힘 · 일 아직"
    assert pill_word(w, 20134) is None                                                              # 구성원 행은 자기 낱말
    assert pill_word(work(1, blocking=[1]), 1) is None
    assert pill_word(work(1, state="done", closed="2026-12-09T08:50:00", end="2026-12-09T09:00:00"), 1) is None


def test_words_survive_json_round_trip():
    """화면 캐시(JSON)를 오가도 같은 글 — 요약은 평범한 dict 라야 한다."""
    b = json.loads(json.dumps(brief(5, state="done", closed="2026-12-09T08:50:00", blocking=[7, 8], left=[9], size=4)))
    assert list_frag(b, 5) == "일 아직 · 막는 것 #7 외 1건 · 이슈 닫힘 12-09 08:50"
    assert filter_line(b, 1) == "#5 · 일 아직 — 막는 것 #7 외 1건 · 남겨 둠 1건 · 이 일 4건 가운데 목록에 1건"
