"""통합검색 순위 열쇠 `searchrank`(이슈 #1409 T5, 계획 결정 6·이력 15~17, UX 결정 12·48, B9·B17).

화면 `web/search.js` 의 `rankKey` 와 같은 고정 표(`tests/fixtures/search_rank_cases.json`)를 통과해야 한다 —
node 쪽은 `tests/test_search_js.py::test_rank_key_matches_python_fixture` 가 같은 파일로 잰다."""
import json
import os

import pytest

import searchrank
import searchrecent

FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "search_rank_cases.json")


def _cases():
    with open(FIXTURE, encoding="utf-8") as f:
        return json.load(f)["cases"]


def test_rank_key_cases():
    """결정 12 ①~⑩ 각각 한 쌍 이상과 B17 의 두 줄(같은 등급이면 최근 연 것이 위, 고른 횟수 문턱을 넘으면 1위 —
    바로 가기 다음)을 담은 표 전부."""
    cases = _cases()
    assert {f"12-{n}" for n in range(1, 11)} <= {c["rule"].split()[0] for c in cases}
    bad = []
    for c in cases:
        pk = searchrank.promoted(c.get("picks") or [], c["q"])
        qs = searchrank.qshape(c["q"])
        got = [r["key"] for r in sorted(c["rows"], key=lambda r: searchrank.key(r, qs, pk))]
        if got != c["want"]:
            bad.append((c["name"], got, c["want"]))
    assert not bad, bad


def test_rank_helper_sorts_one_array():
    c = next(c for c in _cases() if c["name"] == "promoted-between-jump-and-exact")
    assert [r["key"] for r in searchrank.rank(c["rows"], c["q"], c.get("picks"))] == c["want"]


def test_picked_min_is_searchrecent_one_constant():
    """문턱은 `searchrecent.PICKED_MIN` 한 곳 — 이 모듈은 다시 정하지 않는다(결정 이력 8)."""
    assert searchrank.PICKED_MIN is searchrecent.PICKED_MIN
    src = open(searchrank.__file__, encoding="utf-8").read()
    assert "PICKED_MIN = searchrecent.PICKED_MIN" in src and "PICKED_MIN = 3" not in src


@pytest.mark.parametrize("q,shape,first", [
    ("#1409", "jump", "rec"), ("m58", "jump", "rec"), ("1055", "jump", "rec"), ("리포트 12", "jump", "rec"),
    ("kit-roundtrip.mp4", "file", "file"), ("StartManagerSpringConfig.java:40", "file", "file"),
    ("ClusterSse", "name", "name"), ("CSES", "name", "name"), ("SMSC", "name", "name"),
    ("합격선", "hangul", "act"), ("ㅎㄱㅅ", "hangul", "act"),
    ("dev", "plain", "name"), ("sse emitter", "plain", "name"),
])
def test_qshape(q, shape, first):
    """결정 48 — 확장자 → 파일, CamelCase·대문자 머리글자 → 코드 이름, `#N`·`m58`·`리포트 N` → 기록(바로 가기 꼴),
    한글 → 동작·기록."""
    got = searchrank.qshape(q)
    assert got["shape"] == shape and got["order"][0] == first


def test_qshape_exact_drops_line_tail_and_dirs():
    assert searchrank.qshape("StartManagerSpringConfig.java:40")["exact"] == "startmanagerspringconfigjava"
    assert searchrank.qshape("2026-10-06-180207/summary.json")["exact"] == "summaryjson"
    assert searchrank.qshape("Foo#L12")["exact"] == "foo"


def test_exact_file_name_beats_a_report_that_mentions_it():
    """B9 의 열쇠 몫 — 파일 이름이 정확히 같은 행이, 그 이름을 제목에 담아 등급 0 으로 맞은 리포트보다 위다."""
    q = "triage-sheet-2026-09-21.md"
    rows = [
        {"key": "r:1", "kind": "report", "title": "triage-sheet-2026-09-21.md 정리 리포트", "grade": 0, "mru": 3},
        {"key": "x:watchdog:triage-sheet-2026-09-21.md", "kind": "file", "title": q, "grade": 0, "gap": 0},
        {"key": "f:edge:docs/triage-sheet-2026-09-21-notes.md", "kind": "file",
         "title": "triage-sheet-2026-09-21-notes.md", "grade": 1},
    ]
    assert [r["key"] for r in searchrank.rank(rows, q)][0] == "x:watchdog:triage-sheet-2026-09-21.md"
