"""게이트 단계 가르기(이슈 #1328 D2) — 실제 게이트 로그 줄 꼴(`tests/fixtures/gate-logs/`)로 잰다.

그물의 축: ① claude 레인 줄은 그 단계의 **끝** 표지이고 다음 번호 단계가 그때 시작한다(발행 게이트 pubgate 는 번호 밖 레인)
② edge 는 gradle `> Task` 줄로 빌드·warInitBuild·test·jsTest 를 가르고 요약 블록(BUILD …)은 단계가 아니다
③ 판정 줄(`[claude-test] 판정`)·`esq-test 요약` 은 단계가 아니고 그 위치만 남는다 ④ 단계 위치는 바이트다
⑤ 첫 실패 줄은 한 줄, ANSI 를 지운 원문 ⑥ 게이트 명령으로 갈래를 고른다.
"""
import os
import re

import gate_stages as gs

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "gate-logs")


def _read(name):
    with open(os.path.join(FIX, name), encoding="utf-8", errors="replace") as f:
        return f.read()


def _feed_all(profile, text, head="", t=None):
    """줄마다 (바이트 위치, 받은 시각) 를 주며 먹인다 — t 는 줄 번호 → 시각 함수(없으면 시각 없음)."""
    p = gs.StageParser(profile)
    off = len(head.encode())
    p.begin(t(0) if t else None, off)
    for i, line in enumerate(text.splitlines(keepends=True), 1):
        p.feed(line, off, t(i) if t else None)
        off += len(line.encode())
    return p


def test_profile_of_gate_command():
    assert gs.profile_of(["bin/claude-test"]) == "claude"
    assert gs.profile_of(["/x/y/bin/esq-test", "--js"]) == "edge"
    assert gs.profile_of(["python3", "gate.py"]) == ""
    assert gs.profile_of([]) == ""
    assert gs.profile_of(["scripts/claude-home-test"]) == "claude-home"
    assert gs.profile_of(["/x/bin/claude-test", "--only", "precheck"]) == "claude-quick"
    assert gs.profile_of(["bin/claude-test", "--no-stop"]) == "claude", "끝까지 도는 명령은 전체 시험이다"
    assert gs.profile_of(["scripts/claude-home-test", "--only", "precheck"]) == "claude-home"


def test_claude_home_gate_parses_relayed_and_own_lane_lines():
    """claude-home 게이트(이슈 #2294 판 A 작업 5)는 1단계 동안 claude-test 줄을 그대로 옮겨 찍고(`[claude-test]`) 제 레인
    줄(`[claude-home-test]`)을 더한다 — 두 머리 다 단계 표지이고, 레인 이름이 같아도 갈래가 하나라 한 칸이다."""
    assert gs.DEFAULT_STAGES["claude-home"] == ("준비", "pytest", "plugin-edgesquare", "plugin-hooks", "diff-report",
                                               "plugin-personal", "hooks", "scrub-hooks", "facade", "올리기")
    assert gs.DEFAULT_LANES["claude-home"] == ("laptop-run", "pubgate")
    text = ("[claude-test] pytest : 실행됨 · 9 passed in 50.00s\n"
            "[claude-test] plugin-edgesquare : 실행됨 · 3 passed in 5.00s\n"
            "[claude-test] plugin-hooks : 실행됨 · 3/3 파일 rc=0\n"
            "[claude-test] diff-report : 실행됨 · 2 passed in 2.00s\n"
            "[claude-test] pubgate : 실행됨 · 고객사 0 in 30.00s\n"
            "[claude-home-test] plugin-personal : 실행됨 · 4 passed in 4.00s\n"
            "[claude-home-test] hooks : 실행됨 · 13/13 파일 rc=0\n"
            "[claude-home-test] scrub-hooks : 실패 · rc=1 · FAIL: 1 실패\n"
            "[claude-home-test] facade : 실행됨 · 12 passed in 3.00s\n"
            "[claude-home-test] laptop-run : 실행됨 · 88 passed in 199.00s\n"
            "[claude-home-test] 판정 : 빨강\n")
    p = _feed_all("claude-home", text, t=lambda i: 1000.0 + i * 10)
    names = [s["name"] for s in p.ordered() if not s["lane"]]
    assert names == ["pytest", "plugin-edgesquare", "plugin-hooks", "diff-report", "plugin-personal", "hooks",
                     "scrub-hooks", "facade"]
    assert p.stages["scrub-hooks"]["result"] == "fail" and p.failed_stage() == "scrub-hooks"
    assert p.stages["laptop-run"]["lane"] and p.stages["laptop-run"]["ended"] == 1100.0   # 받은 때가 시작+199초보다 이르다
    assert p.stages["pubgate"]["lane"] and p.stages["pubgate"]["result"] == "done"
    assert p.verdict_offset == text.encode().index("[claude-home-test] 판정".encode())
    assert gs.first_fail_line("claude-home", text) == "[claude-home-test] scrub-hooks : 실패 · rc=1 · FAIL: 1 실패"
    assert gs.first_fail_line("claude-home", "[claude-home-test] facade 진 테스트 · FAILED t.py::x - y\n") == (
        "FAILED t.py::x - y")


def test_default_plans_follow_decision_6():
    assert gs.DEFAULT_STAGES["claude"] == ("준비", "짧은점검", "pytest", "plugin-edgesquare", "plugin-personal",
                                          "plugin-hooks", "diff-report", "off-plugins", "door", "올리기")
    assert gs.DEFAULT_LANES["claude"] == ("pubgate", "개인점검", "spk")
    assert gs.DEFAULT_STAGES["claude-quick"] == ("준비", "짧은점검", "올리기")
    assert gs.DEFAULT_LANES["claude-quick"] == ("pubgate", "개인점검", "spk")
    assert gs.DEFAULT_STAGES["edge"] == ("준비", "빌드", "warInitBuild", "test", "jsTest", "올리기")
    assert gs.DEFAULT_LANES["edge"] == ()
    assert gs.GENERIC_STAGES == ("준비", "게이트", "올리기")


def test_claude_lines_close_stage_and_open_next_at_receive_time():
    text = _read("claude-green-flaky.log")
    p = _feed_all("claude", text, t=lambda i: 1000.0 + i * 30)
    st = p.stages
    names = [s["name"] for s in p.ordered() if not s["lane"]]
    # 이 녹화 로그에는 `off-plugins` 줄이 없어(#20632 앞 꼴), diff-report 줄 뒤에 미리 연 칸이 남는다
    assert names == ["pytest", "plugin-edgesquare", "plugin-personal", "plugin-hooks", "diff-report", "off-plugins"]
    assert st["pytest"]["started"] == 1000.0, "첫 번호 단계는 게이트 명령 시작에 연다"
    assert st["pytest"]["ended"] == 1030.0 and st["pytest"]["result"] == "done"
    # pytest 줄 다음 줄은 flaky 줄 — plugin-edgesquare 는 pytest 줄을 받은 때 시작한다
    assert st["plugin-edgesquare"]["started"] == 1030.0
    assert st["plugin-edgesquare"]["ended"] == 1090.0
    assert st["diff-report"]["result"] == "done"
    lane = st["pubgate"]
    assert lane["lane"] and lane["started"] == 1000.0 and lane["result"] == "done"
    # pubgate 는 join 뒤에야 찍힌다(받은 때 1210) — 끝은 시작 + 그 줄의 「in 33.10s」
    assert lane["ended"] == 1000.0 + 33.10
    # 그 값이 받은 때보다 늦으면 받은 때가 끝이다(끝난 뒤에 받을 수는 없다)
    q = _feed_all("claude", text, t=lambda i: 1000.0 + i)
    assert q.stages["pubgate"]["ended"] == 1007.0
    assert p.verdict_offset == text.encode().index("[claude-test] 판정".encode())
    assert "판정" not in st and "경고" not in st


def test_claude_offsets_are_bytes_of_the_stage_line():
    text = _read("claude-green-flaky.log")
    head = "REMOTE-RUN 인프라 실패 — 끊김\n"
    p = _feed_all("claude", text, head=head)
    raw = (head + text).encode()
    assert p.stages["plugin-personal"]["offset"] == raw.index("[claude-test] plugin-personal".encode())
    assert p.stages["pytest"]["started"] is None, "시각 없이 먹이면 시각은 비고 위치·결과만 남는다"
    assert p.stages["pytest"]["result"] == "done"


def test_claude_red_lane_is_fail_and_others_keep_running():
    p = _feed_all("claude", _read("claude-red.log"), t=lambda i: float(i))
    assert p.stages["pytest"]["result"] == "fail"
    assert p.stages["plugin-edgesquare"]["result"] == "done"
    assert p.failed_stage() == "pytest"


def test_red_precheck_closes_the_lanes_that_never_ran():
    """짧은 점검이 지면 나머지 레인이 안 돈다(이슈 #20121) — 실패는 짧은점검이고 미리 연 pytest 칸은 「안 함」이다."""
    text = ("[claude-test] pubgate : 실행됨 · 비밀 0 · 리터럴 0 · 고객사 0 in 40.00s\n"
            "[claude-test] 짧은점검 : 실패 · rc=1 · 1 failed, 306 passed in 30.00s\n"
            "[claude-test] 짧은점검 진 테스트 · FAILED tests/test_keys.py::t - x\n"
            "[claude-test] 멈춤 · 짧은 점검이 져서 나머지 시험은 돌지 않았다\n"
            "[claude-test] 판정 : RED\n")
    live = _feed_all("claude", text, t=lambda i: 1050.0 + i)
    p = gs.merge(live, gs.parse_text("claude", text), False, 1060.0)
    assert p.failed_stage() == "짧은점검"
    assert [(s["name"], s["result"]) for s in p.ordered() if not s["lane"]] == [("짧은점검", "fail"), ("pytest", "close")]
    assert p.stages["pubgate"]["result"] == "done"
    assert gs.first_fail_line("claude", text) == "FAILED tests/test_keys.py::t - x"


_QUICK = ("[claude-test] pubgate : 실행됨 · 비밀 0 · 리터럴 0 · 고객사 0 in 40.00s\n"
          "[claude-test] 개인점검 : 실행됨 · 114 passed in 5.00s\n"
          "[claude-test] spk : 건너뜀 · 이 브랜치가 화자 식별(spk) 파일을 고치지 않았다\n"
          "[claude-test] 짧은점검 : 실행됨 · 307 passed in 30.00s\n"
          "[claude-test] 판정 : 초록\n")


def _ended(profile, text, ok):
    """게이트가 끝난 뒤 워커가 적는 꼴(`merge_worker._live_end`) — 시작 1000초, 줄은 41초부터 1초에 하나, 끝 1060초."""
    live = _feed_all(profile, text, t=lambda i: 1000.0 + (40 + i if i else 0))
    return gs.merge(live, gs.parse_text(profile, text), ok, 1060.0)


def test_quick_profile_has_one_stage_and_two_lanes():
    """짧은 점검만 도는 게이트(이슈 #20121 판 3) — 전체 갈래로 읽으면 돌지도 않은 pytest 칸이 「끝남」으로 남는다."""
    p = _ended("claude-quick", _QUICK, True)
    assert [(s["name"], s["result"]) for s in p.ordered() if not s["lane"]] == [("짧은점검", "done")]
    assert {s["name"]: (s["result"], s["ended"]) for s in p.ordered() if s["lane"]} == {
        "pubgate": ("done", 1040.0), "개인점검": ("done", 1005.0), "spk": ("done", 1000.0)}
    assert p.failed_stage() is None and p.verdict_offset is not None
    assert gs.gate_plan("claude-quick") == ("짧은점검",)


def test_a_red_lane_alone_is_the_first_stage_failure():
    """같이 도는 레인만 졌으면 실패한 단계는 첫 번호 단계 `짧은점검` 이다 — 안 그러면 머지 화면이 「단계 모름」이다. 화면은
    적힌 단계 결과를 읽으므로(`merge_progress._fail_info`) 끝날 때 그 칸의 결과도 실패로 남긴다."""
    for profile in ("claude", "claude-quick"):
        for lane, line in (("pubgate", "pubgate : 실행됨"), ("개인점검", "개인점검 : 실행됨"), ("spk", "spk : 건너뜀")):
            text = _QUICK.replace(line, f"{lane} : 실패").replace("판정 : 초록", "판정 : RED")
            assert gs.parse_text(profile, text).failed_stage() == "짧은점검", (profile, lane)
            p = _ended(profile, text, False)
            assert p.failed_stage() == "짧은점검" and p.stages["짧은점검"]["result"] == "fail"
            assert p.stages[lane]["result"] == "fail"
            assert "pytest" not in p.stages or p.stages["pytest"]["result"] == "close"
            assert gs.first_fail_line(profile, text).startswith(f"[claude-test] {lane} : 실패 · ")


def test_a_numbered_failure_still_names_itself():
    """끝까지 도는 명령(`--no-stop`)이면 레인과 번호 단계가 같이 질 수 있다 — 번호 단계가 이긴다."""
    text = (_QUICK.replace("pubgate : 실행됨", "pubgate : 실패").replace("[claude-test] 판정 : 초록\n", "")
            + "[claude-test] pytest : 실패 · rc=1 · 1 failed in 90.00s\n[claude-test] 판정 : RED\n")
    p = _ended("claude", text, False)
    assert gs.parse_text("claude", text).failed_stage() == p.failed_stage() == "pytest"
    assert p.stages["짧은점검"]["result"] == "done"


def test_claude_home_lane_failure_reads_as_before():
    """claude-home 갈래에는 짧은 점검이 없다 — 레인만 졌을 때의 읽기를 바꾸지 않는다."""
    text = ("[claude-home-test] pytest : 실행됨 · 9 passed in 5.00s\n"
            "[claude-home-test] laptop-run : 실패 · 1 failed in 9.00s\n[claude-home-test] 판정 : 빨강\n")
    p = _ended("claude-home", text, False)
    assert p.failed_stage() is None and p.stages["pytest"]["result"] == "done"


def test_old_log_without_the_personal_precheck_line_is_not_a_failure():
    text = _QUICK.replace("[claude-test] 개인점검 : 실행됨 · 114 passed in 5.00s\n", "")
    for profile in ("claude", "claude-quick"):
        p = _ended(profile, text, True)
        assert p.stages["개인점검"]["result"] == "done" and p.failed_stage() is None
        assert gs.parse_text(profile, text).failed_stage() is None


def test_quick_profile_reads_the_first_failure_like_claude():
    red = _read("claude-red.log")
    assert gs.first_fail_line("claude-quick", red) == gs.first_fail_line("claude", red) != ""


def test_claude_unknown_lane_name_takes_the_speculative_slot():
    """`plugin-a-b` 처럼 기본 목록 밖 이름이 오면 미리 연 칸(plugin-edgesquare)의 시작을 넘겨받고, 그 칸은 지운다."""
    text = ("[claude-test] pytest : 실행됨 · 1 passed in 1.00s\n"
            "[claude-test] plugin-a-b : 실행됨 · 2 passed in 1.00s\n"
            "[claude-test] plugin-personal : 실행됨 · 3 passed in 1.00s\n")
    p = _feed_all("claude", text, t=lambda i: float(i))
    names = [s["name"] for s in p.ordered() if not s["lane"]]
    assert names[:3] == ["pytest", "plugin-a-b", "plugin-personal"]
    assert "plugin-edgesquare" not in p.stages
    assert p.stages["plugin-a-b"]["started"] == 1.0
    assert p.stages["plugin-personal"]["started"] == 2.0


def test_edge_task_lines_group_into_decision_6_stages():
    text = _read("edge-green.log")
    lines = text.splitlines(keepends=True)
    p = _feed_all("edge", text, t=lambda i: float(i))
    names = [s["name"] for s in p.ordered()]
    assert names == ["빌드", "warInitBuild", "test", "jsTest"]
    raw = text.encode()

    def line_no(prefix):
        return next(i for i, ln in enumerate(lines, 1) if ln.startswith(prefix))
    w = line_no("> Task :webapp-manager:warInitBuild")
    t_ = line_no("> Task :webapp-manager:test\n")
    n = line_no("> Task :webapp-manager:npmInstallForTests")
    b = line_no("BUILD SUCCESSFUL")
    assert p.stages["빌드"]["started"] == 0.0 and p.stages["빌드"]["offset"] == 0
    assert p.stages["빌드"]["ended"] == float(w)
    assert p.stages["warInitBuild"]["started"] == float(w)
    assert p.stages["warInitBuild"]["offset"] == raw.index(b"> Task :webapp-manager:warInitBuild")
    assert p.stages["test"]["started"] == float(t_)
    assert p.stages["jsTest"]["started"] == float(n), "npmInstallForTests 부터 jsTest 단계다"
    assert p.stages["jsTest"]["ended"] == float(b), "BUILD 줄이 마지막 단계를 닫는다"
    assert all(s["result"] == "done" for s in p.stages.values())
    assert p.verdict_offset == raw.index(b"BUILD SUCCESSFUL")
    # 요약 블록의 「test task : 실행됨」·「warInitBuild : 실행됨」은 단계 표지가 아니다
    assert p.stages["warInitBuild"]["offset"] < p.verdict_offset


def test_edge_red_marks_the_failed_task_stage():
    p = _feed_all("edge", _read("edge-red.log"), t=lambda i: float(i))
    assert p.stages["test"]["result"] == "fail"
    assert p.stages["warInitBuild"]["result"] == "done"
    assert "jsTest" not in p.stages
    assert p.failed_stage() == "test"


def test_edge_build_failed_without_task_mark_fails_running_stage():
    text = "> Task :webapp-manager:compileJava\nerror: x\nBUILD FAILED in 3s\n"
    p = _feed_all("edge", text, t=lambda i: float(i))
    assert p.stages["빌드"]["result"] == "fail"


def test_edge_going_backwards_is_ignored():
    text = ("> Task :webapp-manager:test\n> Task :webapp-manager:warInitBuild\n"
            "> Task :webapp-manager:jsTest\n")
    p = _feed_all("edge", text, t=lambda i: float(i))
    # 표지 없이 건너뛴 warInitBuild 는 시작=끝인 끝남, 뒤늦은 warInitBuild 표지는 되돌리지 않는다
    assert [s["name"] for s in p.ordered()] == ["빌드", "warInitBuild", "test", "jsTest"]
    assert p.stages["warInitBuild"]["started"] == p.stages["warInitBuild"]["ended"] == 1.0
    assert (p.stages["test"]["started"], p.stages["test"]["ended"]) == (1.0, 3.0)


def _side_clock(text):
    """새 꼴 로그의 받은 때 — 앞줄은 그때까지 본 `[task-time]` 끝, 옆줄 출력은 모두 앞줄이 끝난 때(한꺼번에 붙는다)."""
    out, now, side = [0.0], 0.0, False
    for ln in text.splitlines():
        side = side or "옆줄 출력" in ln
        m = re.match(r"\[task-time\] \S+ start=\d+ end=(\d+)", ln)
        if m and not side:
            now = max(now, int(m.group(1)) / 1000)
        out.append(now)
    return lambda i: out[i]


def test_edge_side_log_has_all_four_stages():
    """함께 도는 게이트(EdgeSquare #2684) — jsTest 의 표지가 첫 `BUILD SUCCESSFUL` 뒤에 온다(이슈 #20819)."""
    text = _read("edge-side.log")
    raw = text.encode()
    p = _feed_all("edge", text, t=_side_clock(text))
    assert [(s["name"], s["result"]) for s in p.ordered()] == [
        ("빌드", "done"), ("warInitBuild", "done"), ("test", "done"), ("jsTest", "done")]
    # 다른 모듈의 시험이 컴파일 도중에 나와도 test 를 열지 않는다
    assert p.stages["warInitBuild"]["offset"] == raw.index(b"> Task :webapp-manager:warInitBuild")
    assert p.stages["test"]["offset"] == raw.index(b"> Task :webapp-manager:test\n")
    assert p.stages["jsTest"]["offset"] == raw.index(b"> Task :webapp-manager:npmInstallForTests")
    assert p.verdict_offset == raw.index("────────── esq-test 요약".encode())
    # 옆줄은 끝에 한꺼번에 붙으니 jsTest 의 시각은 `[task-time]` 줄이 정한다
    assert (p.stages["jsTest"]["started"], p.stages["jsTest"]["ended"]) == (1798547859.133, 1798548096.924)
    assert p.stages["test"]["ended"] == 1798548890.387
    # 시각을 모르는 자리(원격 게이트)에서는 jsTest 만 시각을 갖지 않는다
    assert all(s["started"] is None and s["ended"] is None for s in gs.parse_text("edge", text).ordered())


def test_edge_side_failures_name_their_stage():
    text = _read("edge-side.log")
    front, side = text.split("[esq-test] ── 옆줄 출력 ──\n")

    def failed(body):
        p = gs.merge(gs.StageParser("edge"), gs.parse_text("edge", body), ok=False, t=None)
        return p.failed_stage(), {s["name"]: s["result"] for s in p.ordered()}
    js = text.replace("> Task :webapp-manager:jsTest\n", "> Task :webapp-manager:jsTest FAILED\n")
    assert failed(js) == ("jsTest", {"빌드": "done", "warInitBuild": "done", "test": "done", "jsTest": "fail"})
    # 태스크 줄에 표시가 없어도(시한에 끊김) 종료코드로 안다
    assert failed(text.replace("jsTest rc=0", "jsTest rc=124"))[0] == "jsTest"
    # 앞줄이 지면 옆줄은 도중에 거둬진다 — jsTest 는 진 것이 아니라 못 끝낸 것이다
    cut = "[esq-test] ── 옆줄 출력 ──\n" + side.split("[task-time] :webapp-manager:jsTest")[0]
    late = front.replace("앞줄 rc=0", "앞줄 rc=124") + cut
    assert failed(late) == ("test", {"빌드": "done", "warInitBuild": "done", "test": "fail", "jsTest": "close"})
    # 컴파일이 지면 시작도 못 한 test 를 끝남으로 채우지 않는다
    head = front.split("> Task :webapp-manager:compileTestJava")[0]
    broken = head + "> Task :webapp-manager:compileTestJava FAILED\nBUILD FAILED in 4m\n[esq-test] 앞줄 rc=1 240초\n" + cut
    assert failed(broken) == ("warInitBuild", {"빌드": "done", "warInitBuild": "fail", "jsTest": "close"})
    # 다른 모듈의 시험이 지면 실패 단계는 test 다
    module = front.replace(":mcp-server:test FROM-CACHE", ":mcp-server:test FAILED").replace("rc=0", "rc=1")
    assert failed(module)[0] == "test"
    # 4.2.1 컴파일이 진 것은 어느 단계의 몫도 아니다(옛 꼴과 같다)
    assert failed(text.replace("boot4 컴파일 rc=0", "boot4 컴파일 rc=1"))[0] is None


def test_edge_serial_log_is_read_as_before():
    """옆줄이 없는 로그는 예전 규칙 그대로다 — 첫 BUILD 줄에서 멈추고, 다른 모듈의 test 도 test 를 연다."""
    text = _read("edge-serial.log")
    raw = text.encode()
    p = _feed_all("edge", text, t=lambda i: float(i))
    assert [(s["name"], s["result"]) for s in p.ordered()] == [
        ("빌드", "done"), ("warInitBuild", "done"), ("test", "done"), ("jsTest", "done")]
    assert p.stages["test"]["offset"] == raw.index(b"> Task :recording-server:test\n")
    assert p.verdict_offset == raw.index(b"BUILD SUCCESSFUL")
    lines = text.splitlines()
    assert p.stages["jsTest"]["started"] == lines.index("> Task :webapp-manager:npmInstallForTests") + 1.0


def test_finish_closes_running_stage():
    p = gs.StageParser("edge")
    p.begin(10.0, 0)
    p.feed("> Task :webapp-manager:test\n", 0, 20.0)
    p.finish(ok=False, t=50.0, timed_out=True)
    assert p.stages["test"]["ended"] == 50.0 and p.stages["test"]["result"] == "fail"
    p = gs.StageParser("edge")
    p.begin(10.0, 0)
    p.finish(ok=True, t=30.0)
    assert p.stages["빌드"]["result"] == "done" and p.stages["빌드"]["ended"] == 30.0


def test_generic_profile_has_no_stages():
    p = _feed_all("", "hello\nBUILD SUCCESSFUL\n", t=lambda i: float(i))
    assert p.ordered() == []


def test_merge_live_times_with_final_offsets():
    """도는 동안 받은 시각 + 끝난 뒤 최종 파일에서 다시 잰 위치를 합친다(최종 파일은 stdout+stderr 를 잇는다)."""
    live = gs.StageParser("edge")
    live.begin(1.0, 0)
    live.feed("> Task :webapp-manager:test\n", 999, 5.0)
    final_text = "x\n> Task :webapp-manager:test\nBUILD SUCCESSFUL in 1s\n"
    merged = gs.merge(live, gs.parse_text("edge", final_text), ok=True, t=9.0)
    by = {s["name"]: s for s in merged.ordered()}
    assert by["test"]["started"] == 5.0 and by["test"]["offset"] == 2
    assert by["test"]["ended"] == 9.0 and by["test"]["result"] == "done"
    assert merged.verdict_offset == final_text.encode().index(b"BUILD")


def test_first_fail_line():
    assert gs.first_fail_line("claude", _read("claude-red.log")) == (
        "FAILED tests/test_personal_literals.py::test_publish_tree_has_no_personal_literal")
    assert gs.first_fail_line("edge", _read("edge-red.log")).startswith(
        "공지사항 수신 대상 역조회 (ESQ-719) > 한 공지의 대상 전량 조회")
    assert gs.first_fail_line("edge", _read("edge-green.log")) == ""
    assert gs.first_fail_line("edge", "\x1b[31mBUILD FAILED in 3s\x1b[0m\n") == "BUILD FAILED in 3s"
    assert gs.first_fail_line("claude", "[claude-test] plugin-hooks : 실패 · 1/3 파일 rc=1\n") == (
        "[claude-test] plugin-hooks : 실패 · 1/3 파일 rc=1")


def test_a_skipped_personal_lane_is_not_a_failure():
    """개인 묶음이 없는 사본(공개 레포)의 claude-test 는 `plugin-personal : 건너뜀` 줄을 찍는다(이슈 #2294 판 A 작업 4).
    그 줄은 실패가 아니다 — 첫 실패 줄은 진짜 실패를 가리키고, 초록 게이트의 그 단계는 실패로 칠하지 않는다. 발행
    게이트의 건너뜀(고객사 대조를 못 했다 — 큐 마크가 빠져 머지가 빨강)만 실패로 친다."""
    skip = "[claude-test] plugin-personal : 건너뜀 · 개인 묶음이 없는 체크아웃(config.PERSONAL_SRC 빈 값) — 큐 마크를 찍지 않는다\n"
    red = ("[claude-test] pytest : 실행됨 · 9 passed in 5.00s\n"
           "[claude-test] plugin-edgesquare : 실행됨 · 3 passed in 1.00s\n" + skip +
           "[claude-test] plugin-hooks : 실패 · 2/3 파일 통과 · 실패: test_x.py(rc=1 · 졌다)\n"
           "[claude-test] diff-report : 실행됨 · 2 passed in 1.00s\n"
           "[claude-test] pubgate : 실행됨 · 고객사 0 in 1.00s\n"
           "[claude-test] 판정 : RED\n")
    assert gs.first_fail_line("claude", red).startswith("[claude-test] plugin-hooks : 실패 · ")
    p = _feed_all("claude", red, t=lambda i: float(i))
    assert p.stages["plugin-personal"]["result"] != "fail" and p.failed_stage() == "plugin-hooks"
    green = red.replace("plugin-hooks : 실패 · 2/3 파일 통과 · 실패: test_x.py(rc=1 · 졌다)",
                        "plugin-hooks : 실행됨 · 3/3 파일 rc=0").replace("판정 : RED", "판정 : 초록")
    assert gs.first_fail_line("claude", green) == ""
    q = gs.parse_text("claude", green)
    assert q.failed_stage() is None and all(s["result"] != "fail" for s in q.stages.values())
    pg = green.replace("pubgate : 실행됨 · 고객사 0 in 1.00s", "pubgate : 건너뜀 · 고객사 건너뜀(목록 없음) in 1.00s")
    assert gs.first_fail_line("claude", pg).startswith("[claude-test] pubgate : 건너뜀")
    assert gs.parse_text("claude", pg).stages["pubgate"]["result"] == "fail"


def test_first_fail_line_prefers_the_original_failure_line():
    """D8 「첫 실패 줄 원문 한 줄」 — 요약 줄보다 가장 구체적인 원문 실패 줄을 먼저 낸다(줄 순서가 아니라 꼴 순서)."""
    red = _read("claude-red.log")
    # 맨 pytest 출력(접두 없음 — 원격 게이트·라이브 견본의 꼴)이어도 요약 줄이 아니라 FAILED 줄이다
    raw = red.replace("[claude-test] pytest 진 테스트 · ", "")
    assert raw.splitlines()[0].startswith("[claude-test] pytest : 실패")
    assert gs.first_fail_line("claude", raw) == (
        "FAILED tests/test_personal_literals.py::test_publish_tree_has_no_personal_literal")
    # 수집 실패(ERROR)도 원문 실패 줄이다
    err = raw.replace("FAILED tests/test_personal_literals.py::test_publish_tree_has_no_personal_literal",
                      "ERROR tests/test_personal_literals.py - ImportError: x")
    assert gs.first_fail_line("claude", err) == "ERROR tests/test_personal_literals.py - ImportError: x"
    # 원문 실패 줄이 없으면 요약 줄로 물러선다
    summary_only = "\n".join(ln for ln in raw.splitlines() if not ln.startswith("FAILED "))
    assert gs.first_fail_line("claude", summary_only).startswith("[claude-test] pytest : 실패 · rc=1 · 1 failed")
    # 「ERROR」로 시작하는 아무 줄은 원문 실패 줄이 아니다(테스트 경로가 있어야 한다)
    assert gs.first_fail_line("claude", "ERROR: 무엇\n" + summary_only).startswith("[claude-test] pytest : 실패")
    # edge — 진 테스트 줄이 먼저, 없으면 `> Task … FAILED`, 그 다음 FAILURE·BUILD FAILED
    edge = _read("edge-red.log")
    assert gs.first_fail_line("edge", edge).endswith(
        "한 공지의 대상 전량 조회(저장 replace-all·상세 조립 공용) FAILED")
    no_tests = "\n".join(ln for ln in edge.splitlines() if not re.search(r"\sFAILED\s*$", ln)
                         or ln.startswith("> Task "))
    assert gs.first_fail_line("edge", no_tests) == "> Task :webapp-manager:test FAILED"


def test_strip_ansi():
    assert gs.strip_ansi("\x1b[33mwarn\x1b[39m ok\x1b[0m") == "warn ok"
