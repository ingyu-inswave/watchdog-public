"""bin/field-wrapup — 현장 마무리 자료 모음·본문 구획·인자 파서(이슈 #1934)."""
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(WD, "bin", "field-wrapup")


def _load():
    loader = importlib.machinery.SourceFileLoader("field_wrapup", BIN)
    spec = importlib.util.spec_from_loader("field_wrapup", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


fw = _load()


def _db(path, logs, title="[기술지원] 외근"):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE issue (id INTEGER PRIMARY KEY, title TEXT)")
    conn.execute("CREATE TABLE issue_log (id INTEGER PRIMARY KEY AUTOINCREMENT, issue_id INTEGER, at TEXT, text TEXT)")
    conn.execute("INSERT INTO issue VALUES (7, ?)", (title,))
    conn.executemany("INSERT INTO issue_log (issue_id, at, text) VALUES (7, ?, ?)", logs)
    conn.commit()
    conn.close()


def _meeting(root, mid, meta, raw_lines=3):
    d = root / mid
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    (d / "raw.txt").write_text("x\n" * raw_lines, encoding="utf-8")
    (d / "notes.md").write_text("n\n", encoding="utf-8")


def _run(tmp_path, *args):
    env = dict(os.environ, WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"),
               WATCHDOG_MEETINGS_DIR=str(tmp_path / "m"),
               WATCHDOG_OPS="https://127.0.0.1:9", WATCHDOG_TOKEN="", HOME=str(tmp_path))
    return subprocess.run([sys.executable, BIN, *args], cwd=WD, env=env,
                          capture_output=True, text=True, timeout=60)


def test_meeting_date_prefers_recording_name_six_and_eight_digits():
    assert fw.meeting_date({"source_key": "261118_141920_kb패치1", "created": "2026-11-19 16:00"}) == "2026-11-18"
    assert fw.meeting_date({"source_key": "20260916_160338_IM뱅크", "created": ""}) == "2026-09-16"
    # 통화 녹음은 앞에 「통화 <상대>_」가 붙는다
    assert fw.meeting_date({"source_key": "통화 홍길동 프로_261118_174031_샘플은행"}) == "2026-11-18"
    # 앞 이름에 숫자가 섞인 통화 녹음(실데이터 M86)
    assert fw.meeting_date({"source_key": "통화 01012345678_261118_173146_샘플조합", "created": "2026-11-19 09:00"}) == "2026-11-18"
    assert fw.meeting_date({"source_key": "팀회의", "created": "2026-11-17 10:00"}) == "2026-11-17"
    assert fw.meeting_date({"source_key": "", "created": ""}) == ""


def test_gather_keeps_field_lines_of_visit_dates_and_same_day_meetings(tmp_path):
    _db(tmp_path / "t.db", [
        ("2026-11-17T09:00:00", "[현장] 전날 시험"),
        ("2026-11-18T10:00:00", "[현장] 기동 실패"),
        ("2026-11-18T10:01:00", "[결정 필요] 무관한 줄"),
        ("2026-11-18T18:00:00", "[현장 메모] 글씨가 작다"),
        ("2026-11-18T10:00:30", "[대화] 세션 ← 이미지 1장"),
        ("2026-11-20T10:00:00", "[현장 메모] 다른 날"),
    ])
    m = tmp_path / "m"
    _meeting(m, "a", {"source_key": "261118_141920_kb패치1", "no": 83, "status": "완료", "title": "kb패치1"}, 5)
    _meeting(m, "b", {"source_key": "261118_160937_kb패치2", "no": 84, "status": "정리 중", "title": "kb패치2"})
    _meeting(m, "c", {"source_key": "261119_100000_다른날", "no": 85, "status": "완료"})
    _meeting(m, "d", {"source_key": "261101_100000_사람지정", "no": 70, "status": "완료"})
    old = os.environ.copy()
    os.environ.update(WATCHDOG_TRACKER_DB=str(tmp_path / "t.db"), WATCHDOG_MEETINGS_DIR=str(m))
    try:
        g = fw.gather(7, dates=["2026-11-18"], picked=["d", "없는회의"])
    finally:
        os.environ.clear()
        os.environ.update(old)
    texts = [x["text"] for x in g["logs"]]
    assert texts == ["[현장] 기동 실패", "[대화] 세션 ← 이미지 1장", "[현장 메모] 글씨가 작다"]
    refs = [(x["ref"], x.get("picked", False)) for x in g["meetings"]]
    assert refs == [("M83", False), ("M84", False), ("M70", True)]
    assert g["meetings"][0]["raw_lines"] == 5
    assert g["missing_meetings"] == ["없는회의"]
    text = fw.render(g)
    assert "정리 중" in text and "사람 지정" in text and "지정한 회의록이 없다: 없는회의" in text


def test_gather_default_dates_are_field_line_dates(tmp_path):
    _db(tmp_path / "t.db", [("2026-11-18T10:00:00", "[현장] a"), ("2026-11-19T10:00:00", "[현장 메모] b")])
    (tmp_path / "m").mkdir()
    r = _run(tmp_path, "gather", "7", "--json")
    assert r.returncode == 0, r.stderr
    g = json.loads(r.stdout)
    assert g["dates"] == ["2026-11-18"]
    assert [x["text"] for x in g["logs"]] == ["[현장] a"]


def test_gather_missing_db_and_issue_fail_with_reason(tmp_path):
    r = _run(tmp_path, "gather", "7")
    assert r.returncode == 1 and "tracker.db 가 없다" in r.stderr
    _db(tmp_path / "t.db", [])
    r = _run(tmp_path, "gather", "8")
    assert r.returncode == 1 and "없는 이슈다: #8" in r.stderr


def test_gather_does_not_write_the_db(tmp_path):
    _db(tmp_path / "t.db", [("2026-11-18T10:00:00", "[현장] a")])
    before = (tmp_path / "t.db").read_bytes()
    assert _run(tmp_path, "gather", "7").returncode == 0
    assert (tmp_path / "t.db").read_bytes() == before


def test_replace_section_appends_then_replaces_and_reads_back():
    body = "## 기술지원 지침\n본문\n"
    once = fw.replace_section(body, "- 가 — M83:1\n")
    assert once.startswith(body.rstrip("\n"))
    assert fw.section_of(once) == "- 가 — M83:1"
    twice = fw.replace_section(once + "\n꼬리\n", "- 나 — M84:2")
    assert fw.section_of(twice) == "- 나 — M84:2"
    assert twice.count(fw.START) == 1 and twice.count(fw.END) == 1 and "- 가" not in twice
    assert twice.rstrip().endswith("꼬리") and twice.startswith("## 기술지원 지침")
    assert fw.section_of("구획 없음") == ""
    assert fw.section_of(fw.replace_section("", "- 다")) == "- 다"


def test_parse_rejects_bad_input():
    assert fw.parse(["gather", "#12"])[:2] == ("gather", 12)
    assert fw.parse(["gather", "12", "--date", "2026-11-18", "--date", "2026-11-19"])[2]["date"] == [
        "2026-11-18", "2026-11-19"]
    assert "YYYY-MM-DD" in fw.parse(["gather", "12", "--date", "11-18"])[3]
    assert "--items 와 --out" in fw.parse(["body", "12", "--items", "a"])[3]
    assert "모르는 옵션" in fw.parse(["reply", "12", "--json"])[3]
    assert "모르는 동작" in fw.parse(["zap", "1"])[3]
    assert "번호가 아니다" in fw.parse(["reply", "x1"])[3]


def test_body_and_reply_need_token(tmp_path):
    r = _run(tmp_path, "reply", "7")
    assert r.returncode == 1 and "토큰이 없다" in r.stderr


def test_replace_section_refuses_doubled_markers():
    import pytest
    doubled = fw.replace_section("a", "- 1") + fw.START + "\n사람 글\n"
    with pytest.raises(ValueError):
        fw.replace_section(doubled, "- 2")
