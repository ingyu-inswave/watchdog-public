"""bin/field-wrapup — 현장 마무리 자료 모음·본문 구획·인자 파서(이슈 #1934)."""
import http.server
import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse

import pytest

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


def _clock(text):
    return int(time.mktime(time.strptime(text, "%Y-%m-%d %H:%M")))


@pytest.mark.parametrize("at, day", [
    (_clock("2026-12-29 17:00"), "2026-12-29"),       # 녹음한 날 — 글은 이튿날 새벽에 올라왔다
    (0, "2026-12-30"), (-1, "2026-12-30"), (10 ** 30, "2026-12-30"), ("어제", "2026-12-30")])    # 못 읽으면 올린 날이다
def test_a_joined_meeting_is_dated_by_its_first_recording(tmp_path, monkeypatch, at, day):
    m = tmp_path / "m"
    for mid, hour in (("a", "17"), ("b", "18")):
        _meeting(m, mid, {"source_key": f"261229_{hour}0000_회의", "title": mid, "created": "2026-12-30 03:10"})
    _meeting(m, "j", {"source": "join", "source_key": "", "title": "회의", "created": "2026-12-30 03:10"})
    (m / "j" / "join.json").write_text(json.dumps({"v": 1, "at": 1, "undone": False, "into": "", "parts": [
        {"mid": "a", "at": at, "offset": 0, "length": 1}, {"mid": "b", "at": at, "offset": 1, "length": 1}]}), encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_MEETINGS_DIR", str(m))
    assert [(x["id"], x["date"]) for x in fw.meetings_on({day})] == [("j", day)]


def test_field_wrapup_counts_the_joined_one_once(tmp_path, monkeypatch):
    m = tmp_path / "m"
    day = "2026-11-18 16:00"

    def joined(mid, parts, **over):
        _meeting(m, mid, {"source": "join", "source_key": "", "title": "261101_팀회의", "created": day})
        rec = {"v": 1, "at": 1, "undone": False, "into": "",
               "parts": [{"mid": p, "at": _clock(day), "offset": 0, "length": 1} for p in parts], **over}
        (m / mid / "join.json").write_text(json.dumps(rec), encoding="utf-8")

    for mid in ("a", "b", "c", "d"):
        _meeting(m, mid, {"source_key": "261118_141920_" + mid, "title": mid})
    joined("j1", ["a", "b"], into="j2")           # 다른 합친 회의록에 들어갔다
    joined("j2", ["a", "b"])
    joined("u1", ["c", "d"], undone=True)         # 되돌렸다
    joined("j3", [], into="u1")                   # 되돌린 것에 들어갔던 표시는 없는 것으로 친다
    monkeypatch.setenv("WATCHDOG_MEETINGS_DIR", str(m))
    got = fw.meetings_on({"2026-11-18"})
    assert [(x["id"], x["date"]) for x in got] == [("c", "2026-11-18"), ("d", "2026-11-18"), ("j2", "2026-11-18"),
                                                 ("j3", "2026-11-18")]


def test_a_part_named_by_hand_is_its_joined_one(tmp_path, monkeypatch):
    m = tmp_path / "m"
    _db(tmp_path / "t.db", [("2026-11-18T10:00:00", "[현장] a")])

    def joined(mid, parts, day, **over):
        _meeting(m, mid, {"source": "join", "source_key": "", "title": mid, "created": day})
        rec = {"v": 1, "at": 1, "undone": False, "into": "",
               "parts": [{"mid": p, "at": _clock(day), "offset": 0, "length": 1} for p in parts], **over}
        (m / mid / "join.json").write_text(json.dumps(rec), encoding="utf-8")

    for mid in "abcdef":
        _meeting(m, mid, {"source_key": "261118_141920_" + mid, "title": mid})
    joined("j1", "ab", "2026-11-18 16:00")
    joined("i1", "cd", "2026-11-01 16:00", into="j3")       # 날이 달라 저절로는 안 든다
    joined("j3", "cd", "2026-11-01 16:00")
    joined("u1", "ef", "2026-11-18 16:00", undone=True)
    monkeypatch.setenv("WATCHDOG_MEETINGS_DIR", str(m))
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))

    def got(*picked):
        g = fw.gather(7, dates=["2026-11-18"], picked=picked)
        assert g["missing_meetings"] == []
        return [(x["id"], x.get("picked", False)) for x in g["meetings"]]
    base = [("e", False), ("f", False), ("j1", False)]
    assert got("a") == got("a", "j1", "e") == base
    assert got("c", "d", "i1") == [*base, ("j3", True)]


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
    doubled = fw.replace_section("a", "- 1") + fw.START + "\n사람 글\n"
    with pytest.raises(ValueError):
        fw.replace_section(doubled, "- 2")


# ── 회의록의 고른 기록(이슈 #20788, 설계 3.6) ──────────────────────────

MID, MID2 = "20261118-141920", "20261118-160937"


class _Console(http.server.BaseHTTPRequestHandler):
    """`/meetings/<id>/picks`·`/fielded` 만 흉내 낸다. 답은 `server.answers[경로]`(코드, dict), 받은 요청은 `server.seen`."""

    def _reply(self, form):
        self.server.seen.append((self.command, self.path, self.headers.get("X-Watchdog-Token"),
                                 self.headers.get("X-Watchdog-Src"), form))
        code, body = self.server.answers.get(self.path, (404, {"ok": False, "why": "없는 회의록이다"}))
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._reply({})

    def do_POST(self):
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")
        self._reply(urllib.parse.parse_qs(raw))

    def log_message(self, *args):
        pass


@pytest.fixture
def console(tmp_path, monkeypatch):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Console)
    srv.answers, srv.seen = {}, []
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("WATCHDOG_OPS", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setenv("WATCHDOG_TOKEN", "tok")
    monkeypatch.setenv("WATCHDOG_TRACKER_DB", str(tmp_path / "t.db"))
    monkeypatch.setenv("WATCHDOG_MEETINGS_DIR", str(tmp_path / "m"))
    yield srv
    srv.shutdown()
    srv.server_close()


def _visit(tmp_path):
    _db(tmp_path / "t.db", [("2026-11-18T10:00:00", "[현장] a")])
    for mid, no in ((MID, 83), (MID2, 84)):
        _meeting(tmp_path / "m", mid, {"source_key": "261118_141920_kb", "no": no, "status": "완료"})


def _item(k, text, act="", done=False, issue=0, field=0):
    return {"k": k, "g": "me", "owner": "한도윤", "text": text, "at": "02:41", "quote": "긴 원문", "act": act,
            "done": done, "issue": issue, "field": field, "rev": 0}


def test_gather_prints_keys_and_what_was_chosen(tmp_path, console, capsys):
    _visit(tmp_path)
    console.answers[f"/meetings/{MID}/picks"] = (200, {"v": 1, "items": [
        _item("aa11", "패치 절차를 보낸다"), _item("bb22", "방화벽을 묻는다", "issue", issue=21),
        _item("cc33", "교육 일정을 잡는다", "todo", issue=22), _item("dd44", "견적을 답한다", "reply"),
        _item("ee55", "로고를 바꾼다", "drop", issue=23), _item("ff66", "점검표를 쓴다", "field", field=30),
        _item("0077", "이미 끝낸 것", done=True), _item("1188", "풀어 둔 것", issue=24),
        _item("2299", "전화로 끝냈다", "done"), _item("33aa", "손으로 끝냈다", "done", issue=25)]})
    console.answers[f"/meetings/{MID2}/picks"] = (200, {"v": 1, "items": []})
    assert fw.main(["gather", "7"]) == 0
    out = capsys.readouterr().out
    for line in ("aa11 · 패치 절차를 보낸다 · 안 고름", "bb22 · 방화벽을 묻는다 · 이슈로 #21",
                 "cc33 · 교육 일정을 잡는다 · 내 할 일로 #22", "dd44 · 견적을 답한다 · 회신 초안",
                 "ee55 · 로고를 바꾼다 · 버림(이슈 #23 남음)", "ff66 · 점검표를 쓴다 · 현장 마무리 #30 에서 정한다",
                 "0077 · 이미 끝낸 것 · 회의록에 완료 표시", "1188 · 풀어 둔 것 · 안 고름(이슈 #24 남음)",
                 "2299 · 전화로 끝냈다 · 끝났다고 적음", "33aa · 손으로 끝냈다 · 끝났다고 적음(이슈 #25 남음)"):
        assert f"    - {line}\n" in out
    assert "긴 원문" not in out and "못 읽었다" not in out
    method, path, token, src, _form = console.seen[0]
    assert (method, path, token) == ("GET", f"/meetings/{MID}/picks", "tok") and src
    assert fw.main(["gather", "7", "--json"]) == 0
    meets = json.loads(capsys.readouterr().out)["meetings"]
    assert [i["k"] for i in meets[0]["items"]][:2] == ["aa11", "bb22"] and meets[1]["items"] == []
    assert meets[0]["items"][5] == {"k": "ff66", "owner": "한도윤", "text": "점검표를 쓴다", "act": "field",
                                    "done": False, "issue": 0, "field": 30, "chosen": "현장 마무리 #30 에서 정한다"}


def test_gather_carries_the_photos_of_each_meeting(tmp_path, console, capsys):
    _visit(tmp_path)
    pics = [{"at": "2026-11-18T15:02:10", "path": "/p/1.jpg", "text": "조회 속도\n패치(?)", "n": 1},
            {"at": "2026-11-18T15:03:00", "path": "/p/2.jpg", "text": "", "n": 2}]
    console.answers[f"/meetings/{MID}/picks"] = (200, {"v": 1, "items": [], "photos": pics})
    console.answers[f"/meetings/{MID2}/picks"] = (200, {"v": 1, "items": [], "photos": None})
    assert fw.main(["gather", "7"]) == 0
    out = capsys.readouterr().out
    assert "    - 2026-11-18 15:02:10 · /p/1.jpg\n      조회 속도\n      패치(?)\n" in out and "/p/2.jpg\n      (아직 글이 없다)\n" in out
    assert out.count("사진을 못 읽었다") == 1
    assert fw.main(["gather", "7", "--json"]) == 0
    meets = json.loads(capsys.readouterr().out)["meetings"]
    assert meets[0]["photos"] == [{k: p[k] for k in ("at", "path", "text")} for p in pics] and meets[1]["photos"] is None


def test_gather_says_once_when_the_console_is_away_and_keeps_the_rest(tmp_path, console, capsys, monkeypatch):
    _visit(tmp_path)
    calls = []

    def away(path, resolved, want_json):
        calls.append(path)
        raise urllib.error.URLError("refused")

    monkeypatch.setattr(fw, "_get", away)
    assert fw.main(["gather", "7"]) == 0
    assert calls == [f"/meetings/{MID}/picks"]      # 둘째 회의록은 부르지 않는다 — 수만큼 시한을 기다리게 된다
    out = capsys.readouterr().out
    assert out.count("고른 것을 못 읽었다") == 1 and "M83" in out and "[현장] a" in out and "raw.txt" in out
    assert fw.main(["gather", "7", "--json"]) == 0
    assert [m["items"] for m in json.loads(capsys.readouterr().out)["meetings"]] == [None, None]


def test_gather_reads_the_others_when_one_meeting_is_refused(tmp_path, console, capsys):
    _visit(tmp_path)
    console.answers[f"/meetings/{MID}/picks"] = (503, {"ok": False, "why": "기록이 깨졌다"})
    console.answers[f"/meetings/{MID2}/picks"] = (200, {"v": 1, "items": [_item("aa11", "가")]})
    assert fw.main(["gather", "7"]) == 0
    out = capsys.readouterr().out
    assert out.count("고른 것을 못 읽었다") == 1 and "M83(503 기록이 깨졌다)" in out and "aa11 · 가 · 안 고름" in out


def test_mark_posts_the_keys_and_prints_what_was_skipped(console, capsys):
    console.answers[f"/meetings/{MID}/fielded"] = (200, {"ok": True, "marked": ["aa11"], "skipped": ["bb22"]})
    assert fw.main(["mark", MID, "--issue", "#30", "--keys", "aa11,bb22"]) == 0
    out = capsys.readouterr().out
    assert "적었다: aa11" in out and "건너뛰었다(이미 골랐거나 없는 열쇠): bb22" in out
    method, path, token, _src, form = console.seen[0]
    assert (method, path, token) == ("POST", f"/meetings/{MID}/fielded", "tok")
    assert form == {"issue": ["30"], "keys": ["aa11,bb22"], "token": ["tok"]}


def test_mark_refusal_is_reported(console, capsys):
    assert fw.main(["mark", MID, "--issue", "30", "--keys", "aa11"]) == 1
    assert "없는 회의록이다" in capsys.readouterr().err


def test_mark_answer_of_another_shape_is_a_failure_not_a_traceback(console, capsys):
    console.answers[f"/meetings/{MID}/fielded"] = (200, {"ok": True})
    assert fw.main(["mark", MID, "--issue", "30", "--keys", "aa11"]) == 1
    assert "답의 꼴이 다르다" in capsys.readouterr().err


@pytest.mark.parametrize("argv", [
    ["mark", MID, "--issue", "30"], ["mark", MID, "--keys", "a"], ["mark", "--issue", "30", "--keys", "a"],
    ["mark", "../x", "--issue", "30", "--keys", "a"], ["mark", MID, "--issue", "x", "--keys", "a"]])
def test_mark_with_a_missing_or_bad_slot_is_usage(argv, capsys):
    assert fw.main(argv) == 2
    assert capsys.readouterr().err


def test_keys_prints_only_the_key_lines_of_the_wrapup_issue(tmp_path):
    """답을 새 세션이 받으면 리포트에는 열쇠가 없다 — 이슈 로그의 줄을 읽을 길이 있어야 한다(`issue show` 는 로그를 안 싣는다)."""
    line = "[현장 마무리] 회의 할 일 열쇠 — 3 → 20261118-141920:aa11 (표시함)"
    _db(tmp_path / "t.db", [("2026-11-18T18:00:00", "[결정 필요] 처분"), ("2026-11-18T18:01:00", line),
                            ("2026-11-18T18:02:00", "[현장 마무리] 처리 — 이슈 #1")])
    r = _run(tmp_path, "keys", "7")
    assert r.returncode == 0, r.stderr
    assert r.stdout == f"2026-11-18T18:01:00 {line}\n"
    r = _run(tmp_path, "keys", "8")
    assert r.returncode == 1 and "없는 이슈다: #8" in r.stderr


def test_keys_says_when_there_is_no_line(tmp_path):
    _db(tmp_path / "t.db", [])
    r = _run(tmp_path, "keys", "7")
    assert r.returncode == 0 and r.stdout == "열쇠를 적은 줄이 없다\n"
