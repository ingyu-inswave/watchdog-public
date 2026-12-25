"""발사문의 「쓸 수 있는 PC」 절(이슈 #20228 판 3, 설계 2.6 「세션에게 알린다」)."""
import time

import pytest

import config, defaults, issues, pcs, tracker

NOW = 1_765_335_600.0
KINDS = {"claude-test": {"cmd": ["bin/claude-test", "--here"]}}

def _p(name, takes=True, free=1, slots=2, load=0.25, jobs="run"):
    return {"name": name, "takes": takes, "free": free, "slots": slots, "jobs": jobs,
            "sample": {"load15_core": load} if load is not None else None, "reasons": []}

def test_section_lists_taking_pcs_with_placeholders():
    s = pcs.prompt_section([_p("pc-b"), _p("pc-c", takes=False), _p("y", load=None, jobs="session")], KINDS, NOW)
    assert s.startswith("\n## 쓸 수 있는 PC\n") and "`{wd_bin}/pc-run <종류>`" in s and "`{wd_bin}/pc`" in s
    assert "- pc-b — 빈 실행 자리 1/2 · 부하 0.25/코어 · 무거운 실행만" in s
    assert "- y — 빈 실행 자리 1/2 · 무거운 실행만(「세션까지」는 아직 안 된다)" in s and "pc-c" not in s and "claude-test" in s

def test_section_empty_without_kinds_or_board():
    assert pcs.prompt_section([_p("pc-b")], {}, NOW) == "" and pcs.prompt_section(None, KINDS, NOW) == ""
    assert "지금 일을 받는 PC 가 없다" in pcs.prompt_section([_p("pc-b", takes=False)], KINDS, NOW)

def test_section_free_is_what_a_session_can_take():
    """세션이 잡을 수 있는 자리는 머지 몫 한 칸을 뺀다 — 카드의 날 빈 자리(2/2)와 다르다."""
    p = {**_p("pc-b", free=2, slots=2), "runs": []}
    assert "- pc-b — 빈 실행 자리 1/2" in pcs.prompt_section([p], KINDS, NOW)
    busy = {**_p("pc-b", free=1, slots=2), "runs": [{"pc": "pc-b", "state": "running", "caller": "session"}]}
    assert "- pc-b — 빈 실행 자리 0/2" in pcs.prompt_section([busy], KINDS, NOW)
    merge = {**_p("pc-b", free=1, slots=2), "runs": [{"pc": "pc-b", "state": "running", "caller": "merge"}]}
    assert "- pc-b — 빈 실행 자리 1/2" in pcs.prompt_section([merge], KINDS, NOW)

def test_prompt_carries_the_section_only_for_repos_that_can_send(monkeypatch):
    row = {"id": 7, "title": "t", "body": "b", "kind": "normal"}
    monkeypatch.setattr(issues, "_pc_board_now", lambda: [_p("pc-b")])
    monkeypatch.setattr(issues, "_pc_kinds_for", lambda r: (KINDS, False))
    with_pc = issues._pc_block(row, "do")
    assert "## 쓸 수 있는 PC" in with_pc and issues._pc_block(row, "probe") == ""
    assert "## 쓸 수 있는 PC" in issues._pc_block(row, "design")
    monkeypatch.setattr(issues, "_pc_kinds_for", lambda r: (None, False))          # 저장소나 선언을 모른다 — 「정해져 있지 않다」고 하지 않는다
    assert issues._pc_block(row, "do") == ""

def test_prompt_of_a_repo_without_kinds_tells_of_the_idle_pc(monkeypatch):
    """선언이 없는 저장소의 세션도 노는 PC 가 있다는 것과 선언하면 보낼 수 있다는 것을 안다(이슈 #20730)."""
    row = {"id": 7}
    monkeypatch.setattr(issues, "_pc_kinds_for", lambda r: ({}, False))
    monkeypatch.setattr(issues, "_pc_board_now", lambda: [{**_p("pc-b"), "ssh": "me@pc-b.example"}, {**_p("tower"), "ssh": "local"}])
    s = issues._pc_block(row, "do")
    assert "일을 받을 수 있는 PC 가 있다(pc-b)" in s and "[pcrun.kinds.<종류>]" in s and "{wd_bin}/pc-run" in s and "tower" not in s
    assert issues._pc_block(row, "probe") == ""
    for board in (None, [], [{**_p("tower"), "ssh": "local"}], [{**_p("pc-b", takes=False), "ssh": "me@pc-b.example"}],
                  [{**_p("pc-b", free=0), "ssh": "me@pc-b.example"}]):
        monkeypatch.setattr(issues, "_pc_board_now", lambda b=board: b)
        assert issues._pc_block(row, "do") == "", board

@pytest.mark.parametrize("on", [False, True])
def test_the_hint_reads_the_line_setting_with_the_repo(monkeypatch, on):
    """자리 하나짜리 PC 는 한 줄이 꺼져 있으면 머지 몫이라 말하지 않고, 켜져 있으면 말한다. 설정은 저장소를 고르는 그 연결로 읽는다."""
    conn = tracker.connect()
    with conn:
        defaults.put(conn, "line.on", "1" if on else "0")
    conn.close()
    opened, real = [], tracker.connect
    monkeypatch.setattr(tracker, "connect", lambda *a, **k: opened.append(1) or real(*a, **k))
    monkeypatch.setattr(issues.repos, "repo_key_for", lambda conn, iid: "r")
    monkeypatch.setattr(config, "merge_repo", lambda key: {})
    monkeypatch.setattr(issues, "_pc_board_now", lambda: [{**_p("pc-b", free=1, slots=1), "ssh": "me@pc-b.example", "runs": []}])
    assert ("(pc-b)" in issues._pc_block({"id": 7}, "do")) is on and len(opened) == 1

def test_prompt_block_swallows_failures(monkeypatch):
    def boom(*a):
        raise RuntimeError("x")
    monkeypatch.setattr(issues, "_pc_kinds_for", boom)
    assert issues._pc_block({"id": 7}, "do") == ""

def test_board_now_is_none_for_missing_or_old_state(tmp_path, monkeypatch):
    path = tmp_path / "pcs.json"
    monkeypatch.setattr(config, "PCS_STATE_PATH", str(path))
    assert issues._pc_board_now() is None
    pcs.write_state(str(path), [_p("pc-b")], time.time())
    assert [p["name"] for p in issues._pc_board_now()] == ["pc-b"]
    pcs.write_state(str(path), [_p("pc-b")], time.time() - pcs.STATE_FRESH_S - 5)
    assert issues._pc_board_now() is None


def test_section_adds_the_usage_line_only_for_result_kinds():
    kinds = {"claude-test": {"cmd": ["bin/claude-test", "--here"], "results": False},
             "live": {"cmd": ["tests/live/pc_live.py"], "results": True,
                      "usage": "--harness tests/live/<이름>.mjs [--seed '<씨앗> {dir}'] [--env <이름>_BASE={base}] — 인자는 `tests/live/README.md` 「PC 에서 돌리기」"}}
    s = pcs.prompt_section([_p("pc-b")], kinds, NOW)
    assert "`{wd_bin}/pc-run live --out <자리> -- --harness tests/live/<이름>.mjs" in s
    assert "pc-run claude-test --out" not in s
    assert "--out" not in pcs.prompt_section([_p("pc-b")], KINDS, NOW)          # results 칸 없는 명세


def test_result_kind_without_usage_never_gets_the_live_harness_line():
    """EdgeSquare `nightly-full` 같은 캡처 종류가 live 하네스 쓰는 법으로 실리면 거짓이다 — 쓰는 법은 종류가 가진다."""
    kinds = {"nightly-full": {"cmd": ["bin/nightly-full"], "results": True},
             "live": {"cmd": ["tests/live/pc_live.py"], "results": True, "usage": "--harness tests/live/<이름>.mjs"}}
    s = pcs.prompt_section([_p("pc-b")], kinds, NOW)
    assert "`{wd_bin}/pc-run nightly-full --out <자리>`" in s
    nightly = [x for x in s.splitlines() if "nightly-full" in x and "--out" in x][0]
    assert "harness" not in nightly and "tests/live" not in nightly
    assert "`{wd_bin}/pc-run live --out <자리> -- --harness tests/live/<이름>.mjs`" in s


def test_section_does_not_tell_sessions_to_run_the_full_test():
    s = pcs.prompt_section([_p("pc-b")], {"claude-test": {}}, NOW)
    assert "여유 있는 PC 를 스스로 고른다" not in s
    assert "전체 시험은 머지 뒤 main 에서" in s and "짧은 점검" in s and "--rerun" in s
    assert "`{wd_bin}/pc-run claude-test`" in s                    # 자리표시자는 실행기가 채운다 — f-string 으로 바뀌면 여기서 선다
    assert "전체 시험" not in pcs.prompt_section([_p("pc-b")], {"live": {}}, NOW)
