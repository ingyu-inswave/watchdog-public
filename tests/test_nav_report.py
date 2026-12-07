"""재는 줄 읽기(`tests/live/nav_report.py`, 이슈 #20060) — 줄 파서와 묶음 셈."""
import importlib.util
import os

import pytest

_PATH = os.path.join(os.path.dirname(__file__), "live", "nav_report.py")
if not os.path.exists(_PATH):  # 발행 트리는 tests/live 를 싣지 않는다(이슈 #2379)
    pytest.skip("tests/live/nav_report.py 없음(발행 트리)", allow_module_level=True)
_spec = importlib.util.spec_from_file_location("nav_report_t", _PATH)
nr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(nr)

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
    assert nr.parse(LINES[0]) == {"day": "2026-12-08", "page": "issue", "how": "open", "bf": 0, "paint": 120,
                                  "ttfb": 40, "way": "local", "headless": False}
    assert nr.parse(LINES[1])["way"] == "relay" and nr.parse(LINES[2])["paint"] is None
    assert nr.parse(LINES[3])["headless"] is True and nr.parse(LINES[3])["ttfb"] is None
    assert [nr.parse(x) for x in LINES[4:]] == [None, None, None]
    auto = "2026-12-08 07:00:00 GET /fresh hdr_token=N -> 200 move=page:merge,how:auto,bf:0,paint:90,ttfb:30"
    assert nr.parse(auto)["how"] == "auto"       # fresh.js 가 스스로 건 다시 받기는 따로 센다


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
