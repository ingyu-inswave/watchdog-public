"""이슈 #1947 — 사슬 상태 API(`/api/issues/<N>/chain`·`/api/chains`)와 CLI(`bin/chain`, 글 꼴은 `chain_cli`).
글 꼴 함수는 서버 없이 dict 로 재고, 길은 `LiveConsole`(격리 DB)로 라우트를 지나가며 잰다."""
import io
import json
import os
import runpy
import stat
import subprocess
import sys
import urllib.error
import urllib.request

import pytest

import chain_cli
import chain_state
import config
import console
import tracker
from helpers import LiveConsole

WATCHDOG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(WATCHDOG, "bin", "chain")


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


def _get(lc, path, token=None):
    req = urllib.request.Request(lc.base + path, headers={"X-Watchdog-Token": token} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def _run_cli(monkeypatch, capsys, *args, base=None, token="t0ken"):
    """bin/chain 을 이 프로세스에서 한 번 돌린다 — (종료 코드, stdout, stderr)."""
    if base:
        monkeypatch.setenv("WATCHDOG_OPS", base)
        monkeypatch.setenv("WATCHDOG_TOKEN", token)
    monkeypatch.setattr(sys, "argv", ["chain", *args])
    monkeypatch.setattr(sys, "path", list(sys.path))
    code = 0                                      # 끝까지 돌고 나가면 종료 코드 0
    try:
        runpy.run_path(CLI, run_name="__main__")
    except SystemExit as e:
        code = e.code or 0
    out = capsys.readouterr()
    return code, out.out, out.err


BROKEN = {
    "root": {"id": 1649, "title": "esqdash 확장 설계", "state": "done"},
    "members": [
        {"id": 1649, "title": "esqdash 확장 설계", "state": "done", "depth": 0, "role": "root", "cur": False, "outside": False, "end": "인계"},
        {"id": 1653, "title": "esqdash 확장 구현", "state": "open", "depth": 1, "role": "tail", "cur": True, "outside": False, "end": ""},
    ],
    "open": [{"id": 1653, "title": "esqdash 확장 구현", "state": "open", "role": "tail", "kind": "broken", "word": "끊김",
              "why": "자동 발사가 막힌 뒤 아무도 안 띄움",
              "miss": "[결정 재개 실패] launch-blocked: 프리플라이트 실패 — ~/.local/state/esqdash/state.json: 경로 없음",
              "restart": "막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch 1653)", "handoff": "", "next": [],
              "at": "2026-11-11T11:01:30"}],
    "done": False, "live_unknown": False,
}


# ---------------------------------------------------------------- API

def test_api_chain_token_and_shape(conn, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    monkeypatch.setattr(chain_state, "live_ids", lambda conn, ids: set())
    iid = tracker.create(conn, "판", size="S")
    with LiveConsole() as lc:
        assert _get(lc, f"/api/issues/{iid}/chain")[0] == 403
        assert _get(lc, f"/api/issues/{iid}/chain", "wrong")[0] == 403
        code, body = _get(lc, f"/api/issues/{iid}/chain", "t0ken")
        assert code == 200 and body["root"]["id"] == iid and body["open"][0]["kind"] == "idle"
        assert _get(lc, "/api/chains")[0] == 403
        assert _get(lc, "/api/chains", "wrong")[0] == 403
        code, body = _get(lc, "/api/chains", "t0ken")
        assert code == 200 and [c["root"]["id"] for c in body["chains"]] == [iid]
        assert body["chains"][0]["tails"][0]["kind"] == "idle"


def test_api_chain_unknown_issue_404(conn, monkeypatch):
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    monkeypatch.setattr(chain_state, "live_ids", lambda conn, ids: set())
    with LiveConsole() as lc:
        code, body = _get(lc, "/api/issues/999999/chain", "t0ken")
        assert code == 404 and body == {"error": "없는 이슈다: #999999"}
        assert _get(lc, "/api/issues/abc/chain", "t0ken")[0] == 404
        assert _get(lc, "/api/issues/" + "9" * 5000 + "/chain", "t0ken")[0] == 404
        assert _get(lc, "/api/issues/1/chainx", "t0ken")[0] == 404
        assert _get(lc, "/api/issues/" + "9" * 20 + "/chain", "t0ken") == (404, {"error": "잘못된 경로"})
        assert _get(lc, "/api/issues/" + "9" * 9 + "/chain", "t0ken")[0] == 404          # 9자리는 길이 안 — 없는 이슈


# ---------------------------------------------------------------- 글 꼴

def test_format_chain_broken():
    text = chain_cli.format_chain(BROKEN)
    lines = text.splitlines()
    assert lines[0] == "사슬 #1649 → #1653  (2단)"
    assert text.count("\n") + 1 == len(lines)
    root_line, tail_line = lines[1], lines[2]
    assert root_line.startswith("  #1649 esqdash 확장 설계") and root_line.rstrip().endswith("닫힘(인계)")
    assert tail_line.startswith("▸ #1653 esqdash 확장 구현") and tail_line.rstrip().endswith("꼬리 · 끊김")
    assert "     왜: 자동 발사가 막힌 뒤 아무도 안 띄움 (11-11 11:01)" in lines
    assert any(l.startswith("     막힌 줄: [결정 재개 실패] launch-blocked: 프리플라이트 실패") for l in lines)
    assert "     다시: 막힌 원인부터 복구 → 관제소에서 띄우기 (issue-launch 1653)" in lines
    assert "     다음: (없음)" in lines


def test_format_chain_why_has_no_time_without_at_and_closed_without_end():
    d = json.loads(json.dumps(BROKEN))
    d["open"][0]["at"] = ""
    d["members"][0]["end"] = ""
    d["members"][0]["title"] = None                      # 제목이 None 이어도 죽지 않는다
    lines = chain_cli.format_chain(d).splitlines()
    assert "     왜: 자동 발사가 막힌 뒤 아무도 안 띄움" in lines
    assert lines[1].startswith("  #1649 ") and lines[1].rstrip().endswith("닫힘") and "None" not in lines[1]
    del d["open"][0]["at"], d["members"][0]["end"]       # 옛 서버의 JSON(키 없음)도 같은 글
    assert chain_cli.format_chain(d).splitlines()[1:3] == lines[1:3]


def test_format_chain_lines_are_omitted_when_empty_and_next_is_listed():
    d = json.loads(json.dumps(BROKEN))
    o = d["open"][0]
    o.update(kind="wait", word="기다림", miss="", restart="", why="머지 기다림 · 태그 뒤 갱신 0일",
             next=[{"id": 1700, "title": "다음 판", "auto": True},
                   {"id": 1701, "title": "그다음", "auto": False, "follow": "close"},
                   {"id": 1702, "title": "또", "auto": False, "follow": "push", "launch": "opus·high"},
                   {"id": 1703, "title": "끝", "auto": False}])
    text = chain_cli.format_chain(d)
    assert "막힌 줄" not in text and "다시:" not in text
    assert "꼬리 · 기다림" in text
    nxt = next(l for l in text.splitlines() if l.startswith("     다음:"))
    assert "#1700 다음 판" in nxt and "#1701 그다음" in nxt and "#1702 또" in nxt and "#1703 끝" in nxt
    assert "(자동)" in nxt and "(닫으면 자동)" in nxt and "(push 뒤 자동 · opus·high)" in nxt


def test_format_chain_shapes_single_done_multi_tail_and_unknown():
    one = {"root": {"id": 5, "title": "홀로", "state": "open"},
           "members": [{"id": 5, "title": "홀로", "state": "open", "depth": 0, "role": "tail", "cur": True, "outside": False}],
           "open": [{"id": 5, "title": "홀로", "state": "open", "role": "tail", "kind": "idle", "word": "대기",
                     "why": "아직 안 띄움", "miss": "", "restart": "첫 회차 띄우기 (issue-launch 5)", "handoff": "", "next": []}],
           "done": False, "live_unknown": True}
    text = chain_cli.format_chain(one)
    assert text.splitlines()[0] == "사슬 #5  (1단)"
    assert "세션을 확인하지 못했다" in text                    # live_unknown 이면 한 줄 알린다
    done = {"root": {"id": 7, "title": "끝", "state": "done"},
            "members": [{"id": 7, "title": "끝", "state": "done", "depth": 0, "role": "root", "cur": True, "outside": False}],
            "open": [], "done": True, "live_unknown": False}
    text = chain_cli.format_chain(done)
    assert text.splitlines()[0] == "사슬 #7  (1단) · 모두 닫힘"
    assert "왜:" not in text
    # 꼬리 둘 · 중간 · 바깥 표시(spec 5.4 꼴대로 깊이 들여쓰기는 없다)
    multi = json.loads(json.dumps(BROKEN))
    multi["root"] = {"id": 1, "title": "뿌리", "state": "done"}
    multi["members"] = [
        {"id": 1, "title": "뿌리", "state": "done", "depth": 0, "role": "root", "cur": False, "outside": False},
        {"id": 2, "title": "중간", "state": "open", "depth": 1, "role": "mid", "cur": False, "outside": False},
        {"id": 3, "title": "꼬리갑", "state": "open", "depth": 2, "role": "tail", "cur": False, "outside": False},
        {"id": 4, "title": "꼬리을", "state": "open", "depth": 2, "role": "tail", "cur": False, "outside": True}]
    base = multi["open"][0]
    multi["open"] = [dict(base, id=3, role="tail"), dict(base, id=4, role="tail"), dict(base, id=2, role="mid")]
    lines = chain_cli.format_chain(multi).splitlines()
    assert lines[0] == "사슬 #1 → #3, #4  (4단)"
    assert any(l.startswith("  #2 중간") and "중간 · 끊김" in l for l in lines)
    assert any(l.startswith("  #3 꼬리갑") for l in lines)
    assert any("#4 꼬리을" in l and "바깥" in l for l in lines)


def test_format_list_one_line_per_chain():
    tail = {"id": 1653, "title": "구현", "state": "open", "role": "tail", "kind": "broken", "word": "끊김",
            "why": "자동 발사가 막힌 뒤 아무도 안 띄움", "miss": "x", "restart": "", "handoff": "", "next": []}
    idle = dict(tail, id=20, kind="idle", word="대기", why="아직 안 띄움")
    chains = [{"root": {"id": 1649, "title": "설계", "state": "done"}, "tails": [tail], "broken_mid": []},
              {"root": {"id": 20, "title": "홀로", "state": "open"}, "tails": [idle], "broken_mid": []}]
    lines = chain_cli.format_list(chains).splitlines()
    assert lines == ["끊김 #1653  사슬 #1649→#1653 · 자동 발사가 막힌 뒤 아무도 안 띄움",
                     "대기 #20  사슬 #20 · 아직 안 띄움"]
    # 꼬리는 평온한데 중간이 끊겼으면 그 중간이 줄 머리다
    mid = dict(tail, id=30, role="mid")
    calm = dict(idle, id=31)
    one = chain_cli.format_list([{"root": {"id": 29, "title": "r", "state": "done"}, "tails": [calm], "broken_mid": [mid]}])
    assert one.splitlines()[0].startswith("끊김 #30  사슬 #29→#31 ")
    assert chain_cli.format_list([]) == "열린 사슬이 없다"


# ---------------------------------------------------------------- CLI

def test_cli_unknown_issue(monkeypatch, capsys):
    """404 → 종료 코드 1 + stderr 한 줄. HTTP 는 가짜다 — 네트워크를 타지 않는다."""
    def fake(name, path, **kw):
        assert name == "chain" and path == "/api/issues/999999/chain"
        raise urllib.error.HTTPError("http://x" + path, 404, "nf", {}, io.BytesIO('{"error": "없는 이슈다: #999999"}'.encode()))
    monkeypatch.setattr(config, "cli_token", lambda: ("t", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", fake)
    rc, out, err = _run_cli(monkeypatch, capsys, "999999")
    assert rc == 1 and out == ""
    assert err.strip() == "없는 이슈다: #999999" and len(err.strip().splitlines()) == 1


def test_cli_other_404_is_not_no_such_issue(monkeypatch, capsys):
    """옛 콘솔의 404 `잘못된 경로` 는 「없는 이슈」가 아니다 — 종료 코드 2 + stderr 한 줄."""
    def fake(name, path, **kw):
        raise urllib.error.HTTPError("http://x" + path, 404, "nf", {}, io.BytesIO('{"error": "잘못된 경로"}'.encode()))
    monkeypatch.setattr(config, "cli_token", lambda: ("t", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", fake)
    rc, out, err = _run_cli(monkeypatch, capsys, "5")
    assert rc == 2 and out == "" and err.startswith("잘못된 경로") and len(err.strip().splitlines()) == 1


def test_cli_without_token_exits_like_bin_issue(monkeypatch, capsys):
    monkeypatch.setattr(config, "cli_token", lambda: ("", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", lambda *a, **k: pytest.fail("토큰이 없으면 요청하지 않는다"))
    rc, out, err = _run_cli(monkeypatch, capsys, "5")
    assert rc == "토큰이 없다 — WATCHDOG_TOKEN 또는 $WATCHDOG_HOME/token(기본 ~/.watchdog/token)" and out == ""


def test_cli_non_json_200_exits_2(monkeypatch, capsys):
    class Page(io.BytesIO):
        status = 200
    monkeypatch.setattr(config, "cli_token", lambda: ("t", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", lambda *a, **k: Page(b"<html>proxy</html>"))
    rc, out, err = _run_cli(monkeypatch, capsys, "5")
    assert rc == 2 and out == "" and "JSON 이 아니다" in err and "Traceback" not in err


def test_cli_connection_failure_exits_2(monkeypatch, capsys):
    def fake(name, path, **kw):
        raise urllib.error.URLError("refused")
    monkeypatch.setattr(config, "cli_token", lambda: ("t", "http://127.0.0.1:9"))
    monkeypatch.setattr(config, "cli_request", fake)
    for args in (("5",), ()):
        rc, out, err = _run_cli(monkeypatch, capsys, *args)
        assert rc == 2 and out == "" and "관제소에 닿지 못했다" in err


def test_cli_round_trip_text_and_json(conn, monkeypatch, capsys):
    monkeypatch.setattr(console, "_read_token", lambda: "t0ken")
    monkeypatch.setattr(chain_state, "live_ids", lambda conn, ids: set())
    root = tracker.create(conn, "설계", size="S")
    kid = tracker.create(conn, "구현", size="S", parent_id=root)
    with LiveConsole() as lc:
        rc, out, err = _run_cli(monkeypatch, capsys, str(kid), base=lc.base)
        assert (rc, err) == (0, "") and out.startswith(f"사슬 #{root} → #{kid}  (2단)\n")
        rc, out, err = _run_cli(monkeypatch, capsys, "--json", str(kid), base=lc.base)
        assert rc == 0 and json.loads(out)["open"][0]["id"] == kid
        rc, out, err = _run_cli(monkeypatch, capsys, base=lc.base)
        assert rc == 0 and f"#{root}→#{kid}" in out
        rc, out, err = _run_cli(monkeypatch, capsys, "--json", base=lc.base)
        assert rc == 0 and json.loads(out)["chains"][0]["root"]["id"] == root
        rc, out, err = _run_cli(monkeypatch, capsys, "999999", base=lc.base)
        assert rc == 1 and err.strip() == "없는 이슈다: #999999"
        rc, out, err = _run_cli(monkeypatch, capsys, "abc", base=lc.base)
        assert rc == 2 and out == ""                         # argparse 용법 오류


def test_bin_chain_is_executable_and_listed_by_help():
    assert os.stat(CLI).st_mode & stat.S_IXUSR
    assert open(CLI, encoding="utf-8").readline().strip() == "#!/usr/bin/env python3"
    out = subprocess.run([os.path.join(WATCHDOG, "bin", "watchdog"), "help"], capture_output=True, text=True, timeout=30).stdout
    assert "chain" in [l.strip() for l in out.splitlines()]
