"""기술지원 시작(이슈 #2022) — `fieldstart` 의 제목·입력 검사·본문 채우기·발사·살려 둠과 세 길(API·화면·CLI).

발사는 사람 발사 알맹이(`issues._launch_core`)를 가짜로 바꾼다 — 진짜 세션은 띄우지 않는다. 라우트 시험의 발사는
루트 conftest 의 `dispatch.run_claude` 스텁이 받는다(`backgrounded · deadbeef`).
"""
import datetime
import json
import os
import subprocess
import sys

import pytest

import console
import fieldstart
import issues
import sitecfg
import tracker
from helpers import LiveConsole

WD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = datetime.date(2026, 11, 24)


def _ok_launch(calls, bg="abcd1234"):
    """`_launch_core` 대역 — 받은 인자를 적고 세션 행을 실제로 남긴다(살려 둠이 그 행을 켠다)."""
    def launch(conn, iid, row, opts, prompt):
        calls.append((iid, dict(opts), prompt))
        tracker.add_session(conn, iid, "t", "", bg, auto_next=0, ctx_max=opts["ctx_max"],
                            model=opts["model"], effort=opts["effort"], skip_perms=1, perm_mode="", notify=1)
        return issues.LaunchResult("ok", bg=bg)
    return launch


def _free(conn, iid):
    return True, "", ""


# ── 순수 부품 ───────────────────────────────────────────────────────────


def test_title_and_input_checks():
    assert fieldstart.title_for("한빛", "2026-11-24") == "[기술지원] 2026-11-24 한빛"
    assert fieldstart.clean_site("  한빛 은행 ") == "한빛 은행"
    for bad in ("", "   ", "가" * 41, "a\nb", "a\tb", "x{wd_bin}"):
        with pytest.raises(fieldstart.Refused):
            fieldstart.clean_site(bad)
    assert fieldstart.clean_site("가" * 40) == "가" * 40
    assert fieldstart.clean_date("", today=DAY) == "2026-11-24"
    assert fieldstart.clean_date("2026-02-28") == "2026-02-28"
    for bad in ("2026-02-30", "26-11-24", "2026/11/24", "2026-11-24x"):
        with pytest.raises(fieldstart.Refused):
            fieldstart.clean_date(bad)


def test_render_body_fills_placeholders_site_last():
    body = fieldstart.render_body("{{date}}사이트", "2026-11-24", 77)
    assert "{{issue}}" not in body and "{{date}}" not in body.replace("{{date}}사이트", "")
    assert "오늘 사이트는 {{date}}사이트 다" in body                  # 사이트 속 자리표시는 다시 안 채운다
    assert "watchdog issue-log 77 " in body and "#77 2026-11-24" in body
    assert "keep-session" not in body and "이번 판 합격선" not in body and "발사 방법" not in body
    assert "살려 둠은 관제소가 켜 두었다" in body


def test_template_has_no_location_literal_or_single_braces():
    with open(fieldstart.TEMPLATE, encoding="utf-8") as f:
        text = f.read()
    assert "<이 이슈 번호>" not in text
    stripped = (text.replace("{{issue}}", "").replace("{{site}}", "").replace("{{date}}", "")
                .replace("{{quick}}", ""))
    assert "{" not in stripped and "}" not in stripped
    assert "tools/watchdog" not in text and "curl" not in text


def test_quick_commands_only_for_field_issues(conn):
    """빠른 명령(이슈 #2395) — 기술지원 태그가 있는 이슈만 `QUICK` 차례 그대로, 아니면 빈 목록."""
    field = tracker.get(conn, tracker.create(conn, "[기술지원] 2026-11-24 한빛", tags="기술지원,repo:x", size="S"))
    other = tracker.get(conn, tracker.create(conn, "보통 이슈", tags="기술지원팀", size="S"))
    got = fieldstart.quick_commands(field)
    assert [q["cmd"] for q in got] == ["마무리", "고쳐", "패치", "답장", "메모"]
    assert got[0] == {"cmd": "마무리", "desc": "현장 마무리 이슈 띄우기", "text": "마무리"}
    assert got[-1]["text"] == "이걸 [현장 메모]로 남겨 줘: "
    assert fieldstart.quick_commands(other) == [] and fieldstart.quick_commands(None) == []
    assert fieldstart.quick_commands({"tags": None}) == []


def test_quick_commands_match_the_prompt():
    """지침의 「빠른 명령」 절은 `QUICK` 에서 채우고, 「마무리」 트리거·「고쳐 줘」「패치 만들어 줘」 요청 글이 지침과 같다."""
    body = fieldstart.render_body("한빛", "2026-11-24", 77)
    assert "{{quick}}" not in body
    for _cmd, desc, text in fieldstart.QUICK:
        assert f"- 「{text.strip()}」 — {desc}" in body
    assert "사람이 「마무리」라고 하면" in body
    assert "「고쳐 줘」「패치 만들어 줘」" in body
    texts = {t for _c, _d, t in fieldstart.QUICK}
    assert {"마무리", "고쳐 줘", "패치 만들어 줘"} <= texts


def test_recent_sites_newest_first_unique(conn):
    for t in ("[기술지원] 2026-11-20 가", "[기술지원] 2026-11-21 나", "[기술지원] 2026-11-22 가", "다른 이슈"):
        tracker.create(conn, t, size="S")
    assert fieldstart.recent_sites(conn) == ["가", "나"]


def test_extra_tags_from_site(tmp_path, monkeypatch):
    p = tmp_path / "site.toml"
    p.write_text('[field]\ntags = "repo:x"\n', encoding="utf-8")
    monkeypatch.setenv("WATCHDOG_SITE", str(p))
    sitecfg.reset_for_tests()
    assert fieldstart.extra_tags() == "repo:x"


# ── start ───────────────────────────────────────────────────────────────


def test_start_creates_issue_launches_probe_and_keeps(conn):
    calls = []
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch(calls), guard=_free)
    assert got["launched"] and got["created"] and not got["existing"] and got["kept"] and got["bg"] == "abcd1234"
    row = tracker.get(conn, got["issue"])
    assert row["title"] == "[기술지원] 2026-11-24 한빛" and row["owner"] == "me" and row["size"] == "S"
    assert row["tags"].split(",")[0] == "기술지원"
    assert (row["launch_model"], row["launch_effort"]) == ("opus", "high")
    assert f"watchdog issue-log {got['issue']} " in row["body"] and "오늘 사이트는 한빛 다" in row["body"]
    (iid, opts, prompt), = calls
    assert iid == got["issue"]
    assert opts == {"model": "opus", "effort": "high", "ctx_max": 90, "notify": 1, "skip_perms": 1,
                    "perm_mode": "", "mode": "probe"}
    assert prompt.startswith(f'관제소 이슈 #{iid} 「{row["title"]}」 조사.\n')   # 조사만 방향의 발사문
    assert "오늘 사이트는 한빛 다" in prompt and "issue-close 를 부르지 마라" in prompt
    keep = conn.execute("SELECT keep FROM issue_session WHERE issue_id=? AND bg_id=?",
                        (iid, "abcd1234")).fetchone()[0]
    assert keep == 1
    logs = [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (iid,))]
    assert "[기술지원 시작] 세션 abcd1234 — 살려 둠 켬" in logs


def test_start_with_live_session_does_not_launch(conn):
    first = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    calls = []
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch(calls),
                           guard=lambda c, i: (False, "abcd1234", "이 이슈에 산 세션이 있다"))
    assert calls == [] and got["existing"] and not got["launched"] and got["bg"] == "abcd1234"
    assert got["issue"] == first["issue"] and not got["created"]


def test_start_concurrent_calls_launch_once(conn):
    """발사 중 두 번째 누름(머지 전 리뷰 Important) — 세션 행은 발사가 돌아온 뒤에 기록되니, 잠금이 없으면 두
    번째 요청이 가드를 지나 같은 이슈에 세션이 둘 뜬다. 잠금이 있으면 두 번째는 산 세션을 보고 `existing` 이다."""
    import threading
    import time
    calls, results = [], []
    inner = _ok_launch(calls)

    def slow_launch(c, iid, row, opts, prompt):
        time.sleep(0.3)
        return inner(c, iid, row, opts, prompt)

    def guard(c, iid):
        live = c.execute("SELECT bg_id FROM issue_session WHERE issue_id=?", (iid,)).fetchone()
        return (False, live[0], "이 이슈에 산 세션이 있다") if live else (True, "", "")

    def one():
        c = tracker.connect()
        try:
            results.append(fieldstart.start(c, "한빛", "2026-11-24", launch=slow_launch, guard=guard))
        finally:
            c.close()

    ts = [threading.Thread(target=one) for _ in range(2)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(10)
    assert len(calls) == 1
    assert sorted((r["launched"], r["existing"]) for r in results) == [(False, True), (True, False)]
    assert len({r["issue"] for r in results}) == 1


def test_start_existing_rekeeps_live_session(conn):
    first = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    conn.execute("UPDATE issue_session SET keep=0 WHERE issue_id=?", (first["issue"],))
    conn.commit()
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]),
                           guard=lambda c, i: (False, "abcd1234", "이 이슈에 산 세션이 있다"))
    assert got["existing"] and got["kept"]
    assert conn.execute("SELECT keep FROM issue_session WHERE issue_id=?", (first["issue"],)).fetchone()[0] == 1


def test_site_inner_spaces_collapse():
    assert fieldstart.clean_site("  한빛   은행 ") == "한빛 은행"


def test_start_reuses_open_issue_without_live_session(conn):
    first = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    calls = []
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch(calls, bg="beef0001"), guard=_free)
    assert got["issue"] == first["issue"] and not got["created"] and got["launched"] and calls
    n = conn.execute("SELECT COUNT(*) FROM issue WHERE title=?", ("[기술지원] 2026-11-24 한빛",)).fetchone()[0]
    assert n == 1


def test_start_ignores_done_and_untagged_same_title(conn):
    done = tracker.create(conn, "[기술지원] 2026-11-24 한빛", size="S", tags="기술지원")
    tracker.update(conn, done, state="done")
    tracker.create(conn, "[기술지원] 2026-11-24 한빛", size="S", tags="다른")
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    assert got["created"] and got["issue"] not in (done,)


def test_start_launch_failure_keeps_issue_and_logs(conn):
    def fail(conn, iid, row, opts, prompt):
        return issues.LaunchResult("fail", code=502, reason="띄우지 못했다(rc=1) — 끊김")
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=fail, guard=_free)
    assert got["failed"] and not got["launched"] and got["issue"]
    assert tracker.get(conn, got["issue"]) is not None
    texts = [r[0] for r in conn.execute("SELECT text FROM issue_log WHERE issue_id=?", (got["issue"],))]
    assert any(t.startswith(issues.LAUNCH_FAIL_HEAD) for t in texts)
    again = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]), guard=_free)
    assert again["issue"] == got["issue"] and again["launched"]


def test_start_guard_refusal_without_live_session(conn):
    got = fieldstart.start(conn, "한빛", "2026-11-24", launch=_ok_launch([]),
                           guard=lambda c, i: (False, "", "세션 레지스트리를 못 읽었다"))
    assert got["refused"] and got["reason"].startswith("세션 레지스트리") and not got["launched"]


def test_start_bad_input_creates_nothing(conn):
    with pytest.raises(fieldstart.Refused):
        fieldstart.start(conn, "", "2026-11-24", launch=_ok_launch([]), guard=_free)
    assert conn.execute("SELECT COUNT(*) FROM issue").fetchone()[0] == 0


def test_default_guard_reads_sessguard(conn):
    """기본 가드는 산 세션 가드(`sessguard.check_start`) 그대로 — 빈 등록부면 띄워도 된다."""
    iid = tracker.create(conn, "x", size="S")
    assert fieldstart._guard(conn, iid) == (True, "", "")


def test_keep_session_helper(conn):
    iid = tracker.create(conn, "x", size="S")
    assert issues._keep_session(conn, iid, "nope0000") == (False, [])
    tracker.add_session(conn, iid, "t", "", "abcd1234")
    assert issues._keep_session(conn, iid, "abcd1234") == (True, [])


# ── API·화면 ─────────────────────────────────────────────────────────────


def test_parse_body_form_and_json():
    assert fieldstart.parse_body(b"site=%ED%95%9C&date=2026-11-24") == ("한", "2026-11-24")
    assert fieldstart.parse_body('{"site": "한"}'.encode(), "application/json") == ("한", "")
    with pytest.raises(fieldstart.Refused):
        fieldstart.parse_body(b"{x", "application/json")


@pytest.fixture
def tok(monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "tok")


def test_api_route_launches_and_keeps(tok):
    with LiveConsole() as c:
        code, _h, raw = c.request("POST", fieldstart.API_PATH,
                                  {"X-Watchdog-Token": "tok", "Content-Type": "application/x-www-form-urlencoded"},
                                  "site=%ED%95%9C%EB%B9%9B&date=2026-11-24".encode())
        obj = json.loads(raw)
        assert code == 200, raw
        assert obj["ok"] and obj["launched"] and obj["kept"] and obj["bg"] == "deadbeef"
        assert obj["url"].endswith(f"/issues/{obj['issue']}")
        code2, _h, raw2 = c.request("POST", fieldstart.API_PATH,
                                    {"X-Watchdog-Token": "tok", "Content-Type": "application/json"},
                                    json.dumps({"site": "", "date": ""}).encode())
        assert code2 == 400 and json.loads(raw2)["error"]
        code3, _h, _raw3 = c.request("POST", fieldstart.API_PATH, {"X-Watchdog-Token": "bad"}, b"site=x")
        assert code3 == 403


def test_api_route_refuses_on_guard(tok, monkeypatch):
    monkeypatch.setattr(fieldstart, "_guard", lambda conn, iid: (False, "", "인계 중"))
    with LiveConsole() as c:
        code, _h, raw = c.request("POST", fieldstart.API_PATH,
                                  {"X-Watchdog-Token": "tok", "Content-Type": "application/x-www-form-urlencoded"},
                                  b"site=x&date=2026-11-24")
    obj = json.loads(raw)
    assert code == 409 and obj["issue"] and obj["error"] == "인계 중"


def test_page_and_form_route(tok):
    conn = tracker.connect()
    tracker.create(conn, "[기술지원] 2026-11-20 한빛", size="S", tags="기술지원")
    conn.close()
    with LiveConsole() as c:
        code, page = c.get(fieldstart.PATH)
        assert code == 200 and 'action="/field/start"' in page and '<option value="한빛">' in page
        assert 'type="date"' in page
        code, loc, _b = c.post(fieldstart.START_PATH, {"site": "새사이트", "date": "2026-11-24"}, token="tok")
        assert code == 302 and loc.startswith("/issues/"), (code, loc)
        code, _loc, body = c.post(fieldstart.START_PATH, {"site": "", "date": ""}, token="tok")
        assert code == 400 and "띄우지 못했다" in body
        code, _loc, _b = c.post(fieldstart.START_PATH, {"site": "x"}, token="bad")
        assert code == 403


def test_issues_head_has_field_link(tok):
    with LiveConsole() as c:
        _code, flow = c.get("/issues")
        _code, lst = c.get("/issues?view=list")
    assert 'href="/field"' in flow and 'href="/field"' in lst and "기술지원 시작" in flow


# ── CLI ─────────────────────────────────────────────────────────────────


def _cli():
    import importlib.machinery
    import importlib.util
    path = os.path.join(WD, "bin", "field-start")
    loader = importlib.machinery.SourceFileLoader("field_start_cli", path)
    spec = importlib.util.spec_from_loader("field_start_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_cli_parse_args():
    m = _cli()
    assert m.parse_args(["한빛", "은행"]) == ("한빛 은행", "", False, "")
    assert m.parse_args(["한빛", "--date", "2026-11-24", "--json"]) == ("한빛", "2026-11-24", True, "")
    assert m.parse_args([])[3] == "사이트 이름이 없다"
    assert m.parse_args(["x", "--date"])[3] == "--date 뒤에 값이 없다"
    assert m.parse_args(["x", "--date", "11/24"])[3].startswith("날짜는")
    assert m.parse_args(["x", "--nope"])[3] == "모르는 옵션이다: --nope"


def test_cli_lines():
    m = _cli()
    base = "https://h"
    assert m.line({"issue": 5, "bg": "abcd1234", "kept": True, "launched": True}, base) == \
        "launched #5 https://h/issues/5 · 세션 abcd1234 · 살려 둠 켬"
    assert m.line({"issue": 5, "bg": "abcd1234", "existing": True}, base) == \
        "existing #5 https://h/issues/5 · 세션 abcd1234 이 살아 있다 — 새로 띄우지 않았다"


def test_cli_against_live_console(tok, monkeypatch, capsys):
    m = _cli()
    with LiveConsole() as c:
        rc = m.run("한빛", "2026-11-24", False, ("tok", c.base))
        out = capsys.readouterr().out.strip()
        assert rc == 0 and out.startswith("launched #") and out.endswith("세션 deadbeef · 살려 둠 켬"), out
        rc = m.run("", "", False, ("tok", c.base))
        err = capsys.readouterr().err
        assert rc == 1 and "띄우지 못했다(400)" in err


def test_cli_help_and_usage(tmp_path):
    env = dict(os.environ, WATCHDOG_OPS="http://127.0.0.1:9", WATCHDOG_TOKEN="dummy", HOME=str(tmp_path))
    r = subprocess.run([sys.executable, os.path.join(WD, "bin", "field-start"), "--help"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and r.stdout.startswith("field-start — ")
    r = subprocess.run([sys.executable, os.path.join(WD, "bin", "field-start")], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "usage: field-start" in r.stderr
    r = subprocess.run([sys.executable, os.path.join(WD, "bin", "field-start"), "x"], cwd=WD, env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 1 and "닿지 못했다" in r.stderr
