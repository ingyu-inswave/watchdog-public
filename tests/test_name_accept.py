"""이름 색인 수용 시험(이슈 #1409 T5) — 설계 5절 B8·B9·B10·B12·B13·B14·B23·B24(주소 행)·B25·X1·X3 을 작은 대역 말뭉치
(`test_namesrc.corpus` — 대역 저장소 둘·밖 자리 셋·tracker)로 한 줄씩 판정한다. 라이브 말뭉치 판정은 T13 의
`tests/live/search_accept.py` 몫이다.

판정은 화면과 같은 길로 한다: `/search/stream` 의 조각을 도착 순으로 합쳐(같은 키는 먼저 온 행) 위쪽 묶음(본문·
대화 묶음 밖 — `web/search.js` 의 `bandOf`)을 `searchrank.rank` 로 줄 세운다. 그물 둘도 여기 있다: 설계 9.2(검색
경로는 이름 색인을 짓거나 내걸지 않는다)와 9.3 팀 범위의 흘려보내기 몫.
"""
import json

import pytest

import config
import nameindex
import namesrc
import searchrank
import searchstream
import tracker
from helpers import sync_index
from test_namesrc import CONFIGKEY, CONFIGKEY_LINE, DDL, DDL_LINE, SMSC, build_names, corpus  # noqa: F401


@pytest.fixture(autouse=True)
def _roomy_deadlines(monkeypatch):
    """마감(20~250ms)을 넉넉히 편다 — 순위를 보는 시험이 부하 걸린 기계에서 마감에 잘려 흔들리지 않게. 마감 자체는
    `test_search_stream.py::test_name_deadline_20ms_cut_ratio_reported` 가 본다."""
    monkeypatch.setattr(searchstream, "CONTRIBUTORS",
                        tuple(c._replace(deadline_ms=max(c.deadline_ms, 5000)) for c in searchstream.CONTRIBUTORS))


def _top(q, **kw):
    """(위쪽 묶음 순위 배열, 이름 조각 note, 조각들)."""
    chunks = [json.loads(b) for b in searchstream.response(q, **kw)]
    rows, seen, note = [], set(), None
    for ch in chunks:
        if ch["contrib"] == "name":
            note = ch["note"]
        for it in ch["items"]:
            bottom = ch["contrib"] in ("talk", "session", "code") or (
                ch["contrib"] == "text" and (it["grade"] or 0) >= 2)
            if it["key"] in seen or bottom:
                continue
            seen.add(it["key"])
            rows.append(it)
    return searchrank.rank(rows, q, note=note), note, chunks


def _keys(rows, n=None):
    return [r["key"] for r in rows][:n]


# ── B8 camel-hump ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("q,name", [("CSES", "ClusterSseEmitterService"), ("SMSC", "StartManagerSpringConfig"),
                                    ("ELC", "EdgeLogController")])
def test_b8_camel_hump_top3(corpus, q, name):
    build_names()
    rows, _n, _c = _top(q)
    assert name in [r["title"] for r in rows[:3]], [r["title"] for r in rows[:5]]
    if q == "CSES":
        assert "clearSession" not in [r["title"] for r in rows]              # 안쪽 대문자는 낱말 머리에만


# ── B9·X3 파일 이름 정확 일치 ───────────────────────────────────────────────────

def test_b9_exact_file_name_first_above_a_record_that_mentions_it(corpus):
    c = tracker.connect()
    tracker.create(c, "triage-sheet-2026-09-21.md 검토", size="S")
    c.close()
    sync_index()                                                             # 본문 색인에도 그 이슈가 든다
    build_names()
    rows, _n, chunks = _top("triage-sheet-2026-09-21.md")
    assert rows[0]["key"] == "f:edge:docs/triage-sheet-2026-09-21.md", _keys(rows, 5)
    mentions = [r for r in rows if r["kind"] == "issue"]
    assert mentions and rows.index(mentions[0]) > 0                         # 대비 — 언급한 기록도 결과에 있다


@pytest.mark.parametrize("q,key", [
    ("EdgeSquare-project-servers-20261006.xlsx", "x:downloads:EdgeSquare-project-servers-20261006.xlsx"),
    ("triage-sheet-2026-09-21.md", "f:edge:docs/triage-sheet-2026-09-21.md"),
    # 같은 (이름, 크기) 사본 셋 — 원본은 경로가 짧은 것, 같으면 키 순(결정 52)
    ("kit-roundtrip.mp4", "x:documents:kit-roundtrip.mp4"),
])
def test_x3_names_outside_the_repo_rank_first(corpus, q, key):
    build_names()
    rows, _n, _c = _top(q)
    assert rows[0]["key"] == key, _keys(rows, 5)


# ── B10 구분자 보존 ─────────────────────────────────────────────────────────────

def test_b10_separators_kept_path_tail_first(corpus):
    build_names()
    rows, _n, _c = _top("2026-10-06-180207/summary.json")
    assert rows[0]["key"] == "f:edge:evidence/2026-10-06-180207/summary.json", _keys(rows, 5)
    assert "f:edge:evidence/2026-10-07-000000/summary.json" not in _keys(rows[:1])


# ── B12 경로·줄 번호 ────────────────────────────────────────────────────────────

def test_b12_absolute_path_paste_and_line_suffix(corpus):
    build_names()
    rows, _n, _c = _top(f"{corpus['edge']}/{SMSC}")
    assert rows[0]["key"] == f"f:edge:{SMSC}", _keys(rows, 5)
    rows, _n, _c = _top(f"{corpus['dl']}/kit-roundtrip.mp4")
    assert rows[0]["key"] == "x:downloads:kit-roundtrip.mp4", _keys(rows, 5)
    for q in ("StartManagerSpringConfig.java:40", "StartManagerSpringConfig.java#L40"):
        rows, _n, _c = _top(q)
        # 파일 행은 같은 경로의 타입 행으로 접힌다(결정 13) — 그 행이 파일의 40행으로 연다
        assert rows[0]["title"] == "StartManagerSpringConfig" and rows[0]["loc"] == SMSC, (q, rows[:2])
        assert rows[0]["line"] == 40 and rows[0]["href"] == f"/code/edge/develop/blob/{SMSC}#L40"


# ── B13 자판 변환 · X1 초성 ─────────────────────────────────────────────────────

def test_b13_layout_top5_equals_dev_and_x1_chosung(corpus):
    """`ㅇㄷㅍ` 는 초성 질의이기도 하다 — 초성이 ㅇㄷㅍ 로 시작하는 제목(「엔드포인트 정리」)이 있어도 상위 5 는 `dev` 의
    상위 5 이고 「자판 변환: dev」 안내가 실린다(결정 이력 34). `ㅎㄱㅅ`(→`grt`, 앞머리로 맞는 이름 없음)은 초성이
    위라 「합격선」 이슈가 상위 5 에 든다(X1)."""
    c = tracker.connect()
    endpoint = tracker.create(c, "엔드포인트 정리", size="S")
    c.close()
    for n in ("dev-a.log", "dev-b.log", "devbox.txt", "m58-notes.md"):
        (corpus["dl"] / n).write_text("x", encoding="utf-8")
    build_names()
    rows, note, _c = _top("ㅇㄷㅍ")
    dev, _n2, _c2 = _top("dev")
    assert len(dev) >= 6
    assert _keys(rows, 5) == _keys(dev, 5), (_keys(rows, 5), _keys(dev, 5))
    assert note == {"kind": "layout", "from": "ㅇㄷㅍ", "to": "dev", "primary": True}
    assert f"i:{endpoint}" in _keys(rows)                                    # 초성 결과는 아래에 남는다
    rows, note, _c = _top("ㅎㄱㅅ")
    assert f"i:{corpus['ids']['합격선']}" in _keys(rows, 5), _keys(rows, 5)
    for q, to in (("ㅡ58", "m58"), ("ㅎdev-notes", "dev-notes")):
        _r, note, _c = _top(q)
        assert note and note["to"] == to, (q, note)


def test_b13_original_results_stay_on_top(corpus):
    """원 질의에 결과가 있으면 그게 위 — `vls` 는 영문 이름으로 맞고 한글 바꾼 말(`핀`) 결과는 아래에 붙는다."""
    c = tracker.connect()
    pin = tracker.create(c, "핀 고정 화면", size="S")
    c.close()
    (corpus["dl"] / "vls-config.yml").write_text("x", encoding="utf-8")
    build_names()
    rows, note, _c = _top("vls")
    assert rows[0]["key"] == "x:downloads:vls-config.yml"
    assert f"i:{pin}" in _keys(rows) and note == {"kind": "layout", "from": "vls", "to": "핀", "primary": False}


# ── B14 오타 ───────────────────────────────────────────────────────────────────

def test_b14_typo_answer_top3_and_never_mixed(corpus):
    build_names()
    rows, note, _c = _top("StartMangerSpringConfig")
    assert "StartManagerSpringConfig" in [r["title"] for r in rows[:3]] and note["kind"] == "typo"
    rows, note, _c = _top("StartManagerSpringConfig")
    assert note is None and not [r for r in rows if r["grade"] == 6]


# ── B23 사본 합치기 ────────────────────────────────────────────────────────────

def test_b23_copies_grouped_into_one_row(corpus):
    build_names()
    rows, _n, _c = _top("kit-roundtrip.mp4")
    same = [r for r in rows if r["title"] == "kit-roundtrip.mp4"]
    assert len(same) == 1 and same[0]["copies"] == 2, same                  # Downloads 원본 + Documents 두 곳
    assert "사본 2곳 더" in same[0]["tail"]
    assert {c["place"] for c in same[0]["copies_at"]} == {"documents", "downloads"}
    rows, _n, _c = _top("kit-roundtrip.mp4", inc=True)                       # 「사본까지」 — 백업 자리도 셈에 든다
    same = [r for r in rows if r["title"] == "kit-roundtrip.mp4"]
    assert len(same) == 1 and same[0]["copies"] == 3
    assert namesrc.COPY_PLACE in {c["place"] for c in same[0]["copies_at"]}


# ── B24 주소 행 ────────────────────────────────────────────────────────────────

def test_b24_pasted_url_row_is_first(corpus):
    build_names()
    rows, _n, _c = _top("http://192.0.2.43:28081/")
    assert rows[0]["kind"] == "jump" and rows[0]["title"] == searchstream.URL_TITLE
    iid = corpus["ids"]["plain"]
    rows, _n, _c = _top(f"https://192.0.2.8:{config.CONSOLE_PORT}/issues/{iid}")
    assert [r["href"] for r in rows[:2]] == [f"https://192.0.2.8:{config.CONSOLE_PORT}/issues/{iid}",
                                             f"/issues/{iid}"] or \
        [r["href"] for r in rows[:2]] == [f"/issues/{iid}", f"https://192.0.2.8:{config.CONSOLE_PORT}/issues/{iid}"]
    assert all(r["kind"] == "jump" for r in rows[:2])


# ── B25 설정 키·테이블 ─────────────────────────────────────────────────────────

def test_b25_config_key_and_table_first(corpus):
    build_names()
    rows, _n, _c = _top("edgesquare.common.session.sse.echo.interval")
    assert rows[0]["key"] == "k:edgesquare.common.session.sse.echo.interval", _keys(rows, 3)
    assert rows[0]["href"] == f"/code/edge/develop/blob/{CONFIGKEY}#L{CONFIGKEY_LINE}" and rows[0]["kind"] == "config"
    rows, _n, _c = _top("emg_ts_help_content")
    assert rows[0]["key"] == "t:emg_ts_help_content" and rows[0]["kind"] == "table"
    assert rows[0]["href"] == f"/code/edge/develop/blob/{DDL}#L{DDL_LINE}"


# ── 9.3 팀 범위(흘려보내기의 이름 몫) ───────────────────────────────────────────

def test_team_stream_name_rows_are_edge_and_team_items_only(corpus, monkeypatch):
    """팀 콘솔의 이름 조각에는 claude-home·저장소 밖 자리 행이 0이다 — 그 원천이 등록되지 않아서다(걸러 내지 않는다).
    대비: 같은 말뭉치의 개인 콘솔은 낸다."""
    build_names()
    personal = {it["key"] for q in ("kit-roundtrip", "harvest", "memo")
                for ch in _top(q)[2] if ch["contrib"] == "name" for it in ch["items"]}
    assert any(k.startswith("x:") for k in personal) and any(k.startswith(("f:claude:", "s:claude:"))
                                                             for k in personal)
    monkeypatch.setattr(config, "CONSOLE_MODE", "team")
    sync_index(["names"])
    team = {it["key"] for q in ("kit-roundtrip", "harvest", "memo", "triage")
            for ch in _top(q)[2] if ch["contrib"] == "name" for it in ch["items"]}
    assert team and all(k.split(":", 1)[0] in ("f", "s", "t", "k", "i", "a") for k in team), team
    assert not [k for k in team if k.startswith(("x:", "f:claude:", "s:claude:"))]


# ── 9.2 검색 경로는 이름 색인을 짓거나 내걸지 않는다 ─────────────────────────────

def test_search_path_never_builds_or_publishes_the_name_index(corpus, monkeypatch):
    """설계 9.2 — 짓는 쪽(`namesrc`, 색인기)은 검색 경로 파일 목록 밖이고, 흘려보내기 한 번이 `NameIndex` 를 만들거나
    내걸기·원천 읽기를 부르지 않는다. 대비: 같은 흘려보내기가 내걸린 색인에서 이름 행을 받는다."""
    from test_talk import SEARCH_PATH_FILES
    assert "namesrc.py" not in SEARCH_PATH_FILES and "indexer.py" not in SEARCH_PATH_FILES
    assert "searchrank.py" in SEARCH_PATH_FILES and "searchstream.py" in SEARCH_PATH_FILES
    build_names()
    made = []
    real_init = nameindex.NameIndex.__init__
    monkeypatch.setattr(nameindex.NameIndex, "__init__",
                        lambda self, *a, **kw: made.append("NameIndex") or real_init(self, *a, **kw))
    monkeypatch.setattr(nameindex, "publish", lambda ix: made.append("publish"))
    monkeypatch.setattr(namesrc, "refresh", lambda *a, **kw: made.append("refresh"))
    monkeypatch.setattr(namesrc, "build", lambda *a, **kw: made.append("build"))
    rows, _n, _c = _top("StartManagerSpringConfig")
    assert any(r["title"] == "StartManagerSpringConfig" for r in rows)       # 대비
    assert made == []
