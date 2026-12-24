"""이동 기록 읽기(`navlog.py`, 이슈 #20060·#20671) — 줄 파서와 묶음 셈."""
import os
import subprocess
import sys

import pytest

import changes
import navlog as nr

TOOL = os.path.join(os.path.dirname(__file__), "live", "nav_report.py")

LINES = [
    "2026-12-08 07:00:01 GET /fresh hdr_token=N -> 200 move=page:issue,how:open,bf:0,paint:120,ttfb:40",
    "2026-12-08 07:00:02 GET /fresh hdr_token=N -> 200 via=relay move=page:issue,how:open,bf:0,paint:900,ttfb:300",
    "2026-12-08 07:00:03 GET /fresh hdr_token=N -> 200 move=page:issue,how:open,bf:0,paint:-,ttfb:60",
    "2026-12-09 07:00:04 GET /fresh hdr_token=N -> 200 move=page:issue,how:back,bf:1,paint:16,ttfb:- ua=headless",
    "2026-12-08 07:00:05 GET /fresh hdr_token=N -> 200 move=bad",
    "2026-12-08 07:00:06 GET /fresh?since=1&boot=b&wait=1 hdr_token=N -> 304",
    "2026-12-08 07:00:07 GET /issues hdr_token=N -> 200",
]


def test_parse_reads_only_good_move_lines():
    assert nr.parse(LINES[0]) == {"day": "2026-12-08", "at": "07:00:01", "page": "issue", "how": "open", "bf": 0,
                                  "paint": 120, "ttfb": 40, "way": "local", "headless": False}
    assert nr.parse(LINES[1])["way"] == "relay" and nr.parse(LINES[2])["paint"] is None
    assert nr.parse(LINES[3])["headless"] is True and nr.parse(LINES[3])["ttfb"] is None
    assert [nr.parse(x) for x in LINES[4:]] == [None, None, None]
    auto = "2026-12-08 07:00:00 GET /fresh hdr_token=N -> 200 move=page:merge,how:auto,bf:0,paint:90,ttfb:30"
    assert nr.parse(auto)["how"] == "auto"       # fresh.js 가 스스로 건 다시 받기는 따로 센다


def test_parse_reads_every_word_the_server_keeps():
    """읽는 도구는 콘솔 모듈을 import 하지 않아 낱말을 따로 든다 — 서버가 남기는 낱말을 하나도 놓치지 않는지 견준다."""
    for how in changes.MOVE_HOWS:
        line = f"2026-12-09 12:00:00 GET /fresh hdr_token=N -> 200 move=page:issues,how:{how},bf:0,paint:9,ttfb:3"
        assert nr.parse(line)["how"] == how


def test_summarize_groups_by_page_way_how_and_restore():
    got = nr.summarize([nr.parse(x) for x in LINES[:3]])
    assert got == [
        {"page": "issue", "way": "local", "how": "open", "bf": 0, "n": 2,
         "paint_med": 120, "paint_p90": 120, "ttfb_med": 50, "ttfb_p90": 60},
        {"page": "issue", "way": "relay", "how": "open", "bf": 0, "n": 1,
         "paint_med": 900, "paint_p90": 900, "ttfb_med": 300, "ttfb_p90": 300},
    ]
    assert nr.p90(list(range(1, 11))) == 9 and nr.p90([5]) == 5 and nr.p90([]) is None


def test_load_filters_days_and_headless(tmp_path):
    log = tmp_path / "ops.log"
    log.write_text("\n".join(LINES) + "\n")
    assert len(nr.load(str(log))) == 3
    assert len(nr.load(str(log), headless=True)) == 4
    assert [r["day"] for r in nr.load(str(log), since="2026-12-09", headless=True)] == ["2026-12-09"]
    assert nr.load(str(log), until="2026-12-07") == []


def _back(at, way="", page="issue", day="2026-12-10"):
    return nr.parse(f"{day} {at} GET /fresh hdr_token=N -> 200{way} move=page:{page},how:stage-back,bf:0,paint:16,ttfb:-")


def test_pairs_count_back_lines_within_a_second():
    """한 손짓 = 한 단계(판단 49·54) — 같은 길의 잇단 stage-back 두 줄이 1초 안이면 짝 하나. 로그 눈금이 1초라 0 이면
    「500ms 안 두 줄」도 0 이다."""
    assert nr.pairs([_back("07:00:01"), _back("07:00:01", page="issues")]) == 1      # 같은 초 두 줄
    assert nr.pairs([_back("07:00:01"), _back("07:00:02")]) == 1                     # 1초 차 — gap_s 안
    assert nr.pairs([_back("07:00:01"), _back("07:00:03")]) == 0                     # 2초 떨어짐
    assert nr.pairs([_back("07:00:01"), _back("07:00:01", way=" via=relay")]) == 0   # 다른 길
    assert nr.pairs([_back("07:00:01"), _back("07:00:01", day="2026-12-11")]) == 0   # 다른 날
    assert nr.pairs([_back("07:00:01"), _back("07:00:01"), _back("07:00:01")]) == 1  # 짝은 겹쳐 세지 않는다
    tab = nr.parse("2026-12-10 07:00:01 GET /fresh hdr_token=N -> 200 move=page:issue,how:stage-tab,bf:0,paint:9,ttfb:-")
    assert nr.pairs([_back("07:00:01"), tab]) == 0                                    # 다른 방식은 안 센다
    assert nr.pairs([tab, tab], how="stage-tab") == 1
    assert nr.pairs([_back("07:00:01"), _back("07:00:03")], gap_s=2) == 1


def _mv(tail, at="07:00:01", day="2026-12-11"):
    return nr.parse(f"{day} {at} GET /fresh hdr_token=N -> 200 move={tail}")


def test_live_summary():
    """상한 재기(이슈 #20200 판 3 작업 6) — `stage-lost` 수와 그 줄들의 최소 live, `stage-*` 줄의 live 분포. 규칙: lost 0 이면 8 그대로,
    있으면 그 줄들의 live 최솟값 - 2(하한 4)."""
    recs = [_mv("page:issue,how:stage-open,bf:0,paint:9,ttfb:3,live:3"), _mv("page:issues,how:stage-back,bf:0,paint:9,ttfb:-,live:8"),
            _mv("page:other,how:stage-lost,bf:0,paint:-,ttfb:-,live:6"), _mv("page:issue,how:stage-tab,bf:0,paint:9,ttfb:-")]
    assert all(recs)
    assert [r.get("live") for r in recs] == [3, 8, 6, None]
    assert nr.live_summary(recs) == "stage-lost 1, 최소 live 6"
    assert nr.live_summary(recs[:2]) == "stage-lost 0, 최소 live -"
    assert nr.live_dist(recs) == {3: 1, 8: 1}                        # stage-lost 줄과 live 없는 줄은 분포에 넣지 않는다
    assert nr.live_dist([]) == {}


def test_mark_regex_matches_stage_live_and_lost():
    """`_MARK` 가 서버 `move_mark` 가 남기는 꼴(live 꼬리·stage-lost)을 놓치지 않는다."""
    for line in ("page:issue,how:stage-open,bf:0,paint:9,ttfb:3,live:5", "page:other,how:stage-lost,bf:0,paint:-,ttfb:-",
                 "page:other,how:stage-lost,bf:0,paint:-,ttfb:-,live:99"):
        assert changes.move_mark(line) == line
        assert _mv(line) is not None, line
    assert _mv("page:issue,how:open,bf:0,paint:9,ttfb:3,live:5") is None       # 서버가 안 남기는 꼴
    assert _mv("page:issue,how:stage-open,bf:0,paint:9,ttfb:3,live:100") is None


def test_served_keeps_only_fresh_opens_with_a_first_byte():
    """새로 연 이동만 — 되돌아가기·스스로 다시 받기·첫 바이트 없는 줄은 사람이 기다린 값이 아니다."""
    keep = [h for h in changes.MOVE_HOWS if nr.served({"how": h, "ttfb": 5})]
    assert keep == ["open", "reload", "slot-open", "slot-reload", "slot-wake", "stage-open"]
    assert not nr.served({"how": "open", "ttfb": None})


@pytest.mark.skipif(not os.path.exists(TOOL), reason="발행 트리는 tests/live 를 싣지 않는다(이슈 #2379)")
def test_tool_prints_the_table_from_any_folder(tmp_path):
    log = tmp_path / "ops.log"
    log.write_text("\n".join(LINES) + "\n")
    out = subprocess.run([sys.executable, TOOL, "--log", str(log)], cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert out.splitlines()[1].split("\t") == ["issue", "local", "open", "0", "2", "120", "120", "50", "60"]
