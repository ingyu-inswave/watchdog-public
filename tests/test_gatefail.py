"""게이트 로그에서 진 시험 이름 읽기와 다시 돌기(이슈 #20121, `gatefail`).

이 이름으로 「main 에서도 지나」를 재고 그 답으로 빨간 요청을 머지한다. 그래서 그물의 축은 하나다: **덜 읽거나 다르게 읽은
것을 다 읽었다고 하지 않는다.** ① 진짜 게이트 로그의 줄을 읽는다 ② ` - ` 가 든 파라미터를 자르지 않고, 두 가지로 읽히면
못 읽었다고 한다 ③ 이름 없이 진 것(시한, 중단, 발행 게이트, 잘린 목록)이 섞이면 다 못 읽은 것이다 ④ 다시 돌기는 부른 이름마다
정확히 한 줄이 와야 쟀다고 한다.
"""
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import gatefail

RED = "[claude-test] 판정 : RED\n"
PUB = "[claude-test] pubgate : 실행됨 · 비밀 0 · 리터럴 0 · 고객사 0 in 31.20s\n"


def _log(*tests, lane="pytest", summary=None, head=PUB):
    """진 줄들이 든 게이트 로그 — `tests` 는 `진 테스트 · ` 뒤의 글이다."""
    n = len(tests)
    summary = summary or f"rc=1 · {n} failed, 18072 passed, 6 skipped, 1 warning, 36 subtests passed in 225.18s (0:03:45)"
    return head + f"[claude-test] {lane} : 실패 · {summary}\n" + "".join(
        f"[claude-test] {lane} 진 테스트 · {t}\n" for t in tests) + RED


# ── 이름 읽기 ─────────────────────────────────────────────────────────

# 2026-12-05 ~ 12-09 머지 게이트 로그의 줄 그대로(개인 묶음 경로는 바꿨고 ERROR 줄부터는 지었다)
@pytest.mark.parametrize("line,name", [
    ("FAILED tests/test_base_path.py::test_empty_prefix_pages_byte_identical - Asse...",
     "tests/test_base_path.py::test_empty_prefix_pages_byte_identical"),
    ("FAILED tests/test_personal_literals.py::test_publish_tree_has_no_personal_literal",
     "tests/test_personal_literals.py::test_publish_tree_has_no_personal_literal"),
    ("FAILED tests/test_repo_add.py::test_확인하지_않으면_쓰지_않는다[] - subproces...",
     "tests/test_repo_add.py::test_확인하지_않으면_쓰지_않는다[]"),
    ("FAILED tests/test_keys.py::test_validate_rejects_bad_chars[ ] - AssertionErro...",
     "tests/test_keys.py::test_validate_rejects_bad_chars[ ]"),
    (r"FAILED tests/test_reserve.py::test_both_places_read_the_same[0-backstop-True-\ud68c\ucc28\uac00 \ub108\ubb34-ledger]",
     r"tests/test_reserve.py::test_both_places_read_the_same[0-backstop-True-\ud68c\ucc28\uac00 \ub108\ubb34-ledger]"),
    ("FAILED tests/test_remotebranch.py::test_teammates_rule_28 - TypeError: git() ...",
     "tests/test_remotebranch.py::test_teammates_rule_28"),
    ("FAILED ../../../../srv/personal/acc/tests/test_acc_plugin.py::test_note[to_ok]",
     "../../../../srv/personal/acc/tests/test_acc_plugin.py::test_note[to_ok]"),
    ("ERROR tests/test_a.py::TestX::test_y - sqlite3.OperationalError: database is locked",
     "tests/test_a.py::TestX::test_y"),
    ("FAILED tests/test_a.py::test_list - assert [1, 2] - [3]", "tests/test_a.py::test_list"),
    ("FAILED tests/test_a.py::test_x[a - b] - AssertionError: 짧다", "tests/test_a.py::test_x[a - b]"),
    ("FAILED tests/test_a.py::test_x[a - b - c]", "tests/test_a.py::test_x[a - b - c]"),
    ("FAILED tests/test_a.py::test_x[가 - 나] - assert 0", "tests/test_a.py::test_x[가 - 나]"),
    ('FAILED tests/test_a.py::test_x[cmd = ["bin/t", "-q"]-x - y] - assert 0',
     'tests/test_a.py::test_x[cmd = ["bin/t", "-q"]-x - y]'),
])
def test_reads_names(line, name):
    assert gatefail.parse(_log(line)) == ([("pytest", name)], True)


def test_module_error_name_is_the_file():
    """xdist 로 돌면 수집 오류가 있어도 나머지 시험은 다 돌고 rc=1 이다(pytest 9.0.2 실측)."""
    text = _log("ERROR tests/test_col.py - ImportError while importing test module '/w/tests/test_co...",
                summary="rc=1 · 18072 passed, 1 error in 225.18s (0:03:45)")
    assert gatefail.parse(text) == ([("pytest", "tests/test_col.py")], True)


@pytest.mark.parametrize("line", [
    "FAILED tests/test_a.py::test_x[a - b",                             # 끝내 안 닫힌다
    "FAILED tests/test_a.py::test_x[a - AssertionError: 짧...",
    "FAILED tests/test_a.py::test_x[a] - b]",                           # `[a]` 인가 `[a] - b]` 인가
    "FAILED tests/test_a.py::test_x[a] - b] - assert 0",
    "FAILED tests/test_a.py::test_x[a] - assert [1] == [2]",            # 사유가 `]` 로 끝나도 이름일 수 있다
    "FAILED tests - 디렉터리",
    "ERROR    root:app.py:12 로그 글",                                  # 잡은 로그 줄이지 시험이 아니다
    "SUBFAILED(i=0) tests/test_a.py::T::test_s - AssertionError: 0 != 5",
])
def test_unclosed_or_ambiguous_name_is_not_read(line):
    names, whole = gatefail.parse(_log("FAILED tests/test_b.py::test_ok - x", line))
    assert whole is False and names == [("pytest", "tests/test_b.py::test_ok")]


def test_plugin_hooks_name_is_the_file_only():
    text = (PUB + "[claude-test] plugin-hooks : 실패 · 5/7 파일 통과 · 실패: test_a.py(rc=1 · x (y)); test_b.py(타임아웃)\n"
            "[claude-test] plugin-hooks 진 테스트 · test_a.py(rc=1 · AssertionError: f(rc=2 · z) - k)\n"
            "[claude-test] plugin-hooks 진 테스트 · test_b.py(타임아웃)\n" + RED)
    assert gatefail.parse(text) == ([("plugin-hooks", "test_a.py"), ("plugin-hooks", "test_b.py")], True)


def test_lanes_stay_apart_and_repeats_fold_in_first_seen_order():
    body = "FAILED tests/test_b.py::t - x"
    twice = ("FAILED tests/test_a.py::t - boom", "ERROR tests/test_a.py::t - teardown")      # 본문에서 지고 정리에서 또
    text = (_log(body, lane="짧은점검").replace(RED, "")
            + _log(body, *twice, head="", summary="rc=1 · 2 failed, 9 passed, 1 error in 3.00s"))
    assert gatefail.parse(text) == (
        [("짧은점검", "tests/test_b.py::t"), ("pytest", "tests/test_b.py::t"), ("pytest", "tests/test_a.py::t")], True)


# ── 다 못 읽은 것 ─────────────────────────────────────────────────────

ONE = "FAILED tests/test_a.py::t - x"


@pytest.mark.parametrize("text", [
    "", RED, PUB + RED,
    _log(ONE, "… 외 320건", summary="rc=1 · 340 failed, 1 passed in 3.00s"),
    _log(ONE, head="[claude-test] pubgate : 실패 · 고객사 1 in 2.00s\n[claude-test] pubgate 적중 · 고객사 · a.py:1\n"),
    _log(ONE, head="[claude-test] pubgate : 건너뜀 · 고객사 목록 없음 in 2.00s — 큐 마크를 찍지 않는다\n"),
    _log(summary="pytest 타임아웃(900초)"),                                                # 이름 없이 진 레인
    _log(summary="pytest 타임아웃(900초) · 돌던 시험 1개: tests/test_h.py::test_h(880초째) · 끝난 시험 9개"),
    _log(ONE, head=PUB + "[claude-test] diff-report : 실패 · pytest 타임아웃(900초)\n"),     # 이름 있는 레인 옆의 이름 없는 레인
    _log(ONE, summary="rc=2 · 1 error in 3.00s"),                                          # 수집에서 중단 — 나머지가 안 돌았다
    _log(ONE, summary="rc=-9 · (출력 없음)"),
    _log(ONE).replace(RED, ""),                                                            # 게이트가 도중에 죽었다
    PUB + "[claude-test] pytest 진 테스트 · " + ONE + "\n" + RED,                          # 레인 줄이 없다
    _log(ONE, summary="rc=1 · 3 failed, 9 passed in 3.00s"),                               # 요약보다 이름이 적다(unittest subTest)
])
def test_not_everything_was_read(text):
    assert gatefail.parse(text)[1] is False


@pytest.mark.parametrize("summary", [
    "rc=1 · 2026-12-08T21:10:29 GET /api/v1/repos -> 200",                                 # 꼬리가 다른 글이면 수를 못 센다
    "rc=1 · 1 failed, 9 passed in 3.00s · 재실행도 빨강(3 failed in 0.20s)",
    "rc=1 · Traceback (most recent call last): · 재실행도 빨강(3 failed in 1.36s)",
])
def test_real_summaries_with_noise_still_read(summary):
    assert gatefail.parse(_log(ONE, summary=summary)) == ([("pytest", "tests/test_a.py::t")], True)


# ── 안 돈 레인 ────────────────────────────────────────────────────────

MARKS = ("짧은점검 : 실행됨", "pytest : 실행됨", "pubgate : 실행됨", "판정 : 초록")


def test_ran_all_tells_a_stopped_gate_from_a_finished_one():
    early = "[claude-test] 짧은점검 : 실행됨 · 3 passed in 1.00s\n"
    assert gatefail.ran_all(_log(ONE, head=PUB + early), MARKS)
    stopped = _log(ONE, lane="짧은점검").replace(RED, "[claude-test] 멈춤 · 짧은 점검이 져서 나머지 시험은 돌지 않았다\n" + RED)
    assert not gatefail.ran_all(stopped, MARKS)
    assert gatefail.ran_all(stopped, ("짧은점검 : 실행됨", "pubgate : 실행됨", "판정 : 초록"))
    assert not gatefail.ran_all(_log(ONE), ("모르는 꼴의 마크",))


# ── 다시 돌기 ─────────────────────────────────────────────────────────

NAMES = [("pytest", "tests/test_a.py::test_x[a - b · 짐]"), ("plugin-hooks", "test_b.py"), ("pytest", "tests/test_c.py::t")]


def _rerun(out, rc=0, names=NAMES, err=""):
    seen = []

    def run(argv, cwd, env, timeout):
        seen.append((argv, cwd, env, timeout))
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr=err)
    got = gatefail.rerun(["bin/t", "--rerun"], "/w", names, env={"A": "1"}, timeout=7, run=run)
    return got, seen


def _said(*vals):
    return "".join(f"[claude-test] 다시 · {lane}={name} · {v}\n" for (lane, name), v in zip(NAMES, vals))


def test_rerun_returns_a_verdict_per_name():
    got, seen = _rerun(_said("짐", "통과", "없음"))
    assert got == dict(zip(NAMES, ("짐", "통과", "없음")))
    assert seen == [(["bin/t", "--rerun", "pytest=tests/test_a.py::test_x[a - b · 짐]", "plugin-hooks=test_b.py",
                      "pytest=tests/test_c.py::t"], "/w", {"A": "1", gatefail.COLLECT_ENV: "1"}, 7)]


@pytest.mark.parametrize("out,rc", [
    (_said("짐", "짐", "짐"), 2), (_said("짐", "짐", "짐"), 1), (_said("짐", "짐", "짐"), -15),   # 0 밖이면 못 쟀다
    (_said("짐", "짐"), 0),                                                                     # 줄이 빠졌다
    (_said("짐", "짐", "짐") + _said("짐"), 0),                                                 # 두 번 나왔다
    (_said("짐", "짐", "짐") + _said("통과"), 0),                                               # 말이 엇갈린다
    (_said("짐", "짐", "짐") + "[claude-test] 다시 · pytest=tests/test_z.py::t · 짐\n", 0),     # 안 부른 이름
    (_said("짐", "짐", "모름"), 0),
    ("", 0),
])
def test_rerun_that_did_not_measure_everything_is_none(out, rc):
    assert _rerun(out, rc)[0] is None


def test_rerun_reads_stdout_only():
    assert _rerun(_said("짐", "짐"), err="[claude-test] 다시 · pytest=tests/test_c.py::t · 짐\n")[0] is None


def test_rerun_tells_why_it_did_not_measure():
    def why(**kw):
        def run(argv, cwd, env, timeout):
            if "exc" in kw:
                raise kw["exc"]
            return subprocess.CompletedProcess(argv, kw["rc"], stdout=kw.get("out", ""), stderr=kw.get("err", ""))
        got = []
        assert gatefail.rerun(["bin/t"], "/w", NAMES, env={}, timeout=7, run=run, why=got) is None
        return got
    line = "[claude-test] 못 잼 · 'pytest=tests/test_c.py::t' · 시한 300초를 넘겼다"
    assert why(rc=2, err=f"경고\n{line}\n\n") == [f"종료코드 2 · {line}"]
    assert why(rc=2) == ["종료코드 2"]
    assert why(exc=subprocess.TimeoutExpired(["x"], 7, stderr=b"a\nlast\n")) == ["시한 7초를 넘겼다 · last"]
    assert why(exc=subprocess.TimeoutExpired(["x"], 7)) == ["시한 7초를 넘겼다"]
    assert "FileNotFoundError" in why(exc=FileNotFoundError("bin/t"))[0]
    assert why(rc=0, out=_said("짐")) == ["판정 줄이 부른 이름과 안 맞는다"]
    long, = why(rc=2, err="x" * 900 + " 까닭")
    assert long.endswith("x 까닭") and len(long) < 330


def test_rerun_without_names_measures_nothing():
    """빈 목록은 「모두 짐」이 참이 된다 — 부르지 않고 못 쟀다고 한다."""
    got, seen = _rerun("", names=[])
    assert got is None and seen == []


@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired(["x"], 7), FileNotFoundError("bin/t"), PermissionError("bin/t")])
def test_rerun_that_could_not_run_is_none(exc):
    def run(argv, cwd, env, timeout):
        raise exc
    assert gatefail.rerun(["bin/t"], "/w", NAMES, env={}, timeout=7, run=run) is None


# ── 시한에 끊긴 레인의 시험 기록(이슈 #20218) ─────────────────────────────

LATE = "pytest 타임아웃(900초) · 돌던 시험 1개: tests/test_h.py::test_h[a - b](880초째) · 끝난 시험 9개"


def test_timed_out_reads_the_note_of_each_cut_lane():
    text = _log(ONE, head=PUB + f"[claude-test] diff-report : 실패 · {LATE}\n"
                "[claude-test] plugin-x : 실패 · pytest 타임아웃(900초)\n")
    assert gatefail.timed_out(text) == [("diff-report", LATE.partition(" · ")[2])]
    assert gatefail.timed_out(_log(ONE)) == [] and gatefail.timed_out("") == []


def test_cut_lane_with_a_note_still_counts_as_died():
    """기록이 붙어도 끊긴 레인은 잰 것이 없는 레인이다 — 이름 없이 되풀이되는 빨강(`unnamed`)으로 세지 않는다."""
    assert gatefail.unnamed(_log(summary=LATE)) == {}
    assert gatefail.unnamed(_log(summary="pytest 타임아웃(900초)")) == {}


# ── 잰 것만 남기기와 가르기(이슈 #20837) ──────────────────────────────────

def _measure(out, rc=0, names=NAMES, err=""):
    def run(argv, cwd, env, timeout):
        assert env[gatefail.COLLECT_ENV] == "1"
        return subprocess.CompletedProcess(argv, rc, stdout=out, stderr=err)
    return gatefail.measure(["bin/t", "--rerun"], "/w", names, env={}, timeout=7, run=run)


def test_measure_returns_what_it_measured():
    assert _measure(_said("짐", "통과", "없음")) == (dict(zip(NAMES, ("짐", "통과", "없음"))), "")
    line = "[claude-test] 못 잼 · 'pytest=tests/test_c.py::t' · 시한 300초를 넘겼다"
    assert _measure(_said("짐", "통과"), rc=2, err=f"경고\n{line}\n") == (dict(zip(NAMES, ("짐", "통과"))), line)
    assert _measure("", rc=2) == ({}, "종료코드 2")
    assert _measure(_said("안 돎", "통과", "없음"))[0][NAMES[0]] == "안 돎"


@pytest.mark.parametrize("out,rc", [
    (_said("짐", "짐", "짐") + _said("짐"), 0), (_said("짐") + _said("짐"), 2),                            # 겹친 줄
    (_said("짐") + "[claude-test] 다시 · pytest=tests/test_z.py::t · 짐\n", 2),                          # 안 부른 이름
    (_said("짐", "짐"), 0),                                                                              # 0 인데 줄이 빠졌다
])
def test_measure_distrusts_lines_that_do_not_match(out, rc):
    assert _measure(out, rc, err="까닭") == ({}, "판정 줄이 부른 이름과 안 맞는다")


@pytest.mark.parametrize("rc", [1, -15])
def test_measure_takes_nothing_from_another_exit_code(rc):
    assert _measure(_said("짐", "짐", "짐"), rc, err="죽었다") == ({}, f"종료코드 {rc} · 죽었다")


def test_measure_that_could_not_run_tells_why():
    def run(argv, cwd, env, timeout):
        raise subprocess.TimeoutExpired(["x"], timeout)
    assert gatefail.measure(["bin/t"], "/w", NAMES, env={}, timeout=7, run=run) == ({}, "시한 7초를 넘겼다")
    assert _measure("", names=[]) == ({}, "다시 돌 이름이 없다")


def _sort(names, first, base=None, second=None):
    """세 번의 답을 차례로 주는 가짜 → (Sorted, 부른 기록). 답에 없는 이름은 못 잰 것이다."""
    calls, merges = [], [first, second or {}]

    def answer(where, table, who):
        calls.append((where, who))
        got = {n: table[n] for n in who if n in table}
        return got, "" if len(got) == len(who) else f"{where} 못 쟀다"
    return gatefail.sort_red(names, lambda who: answer("머지", merges.pop(0), who), lambda who: answer("기준", base or {}, who)), calls


T = ("pytest", "tests/test_a.py::t")


@pytest.mark.parametrize("first,base,second,kind", [
    ("통과", None, None, "shaky"),
    ("짐", "짐", None, "theirs"),
    ("짐", "통과", "통과", "shaky"), ("짐", "없음", "통과", "shaky"),
    ("짐", "통과", "짐", "mine"), ("짐", "없음", "짐", "mine"),
    ("없음", None, None, "blind"), (None, None, None, "blind"),
    ("짐", None, None, "blind"),
    ("짐", "통과", "없음", "blind"), ("짐", "없음", None, "blind"),
    # 「안 돎」은 머지 커밋에서는 통과의 증거가 아니고, 기준에서는 안 졌다는 증거다
    ("안 돎", None, None, "blind"), ("짐", "없음", "안 돎", "blind"), ("짐", "안 돎", "안 돎", "blind"),
    ("짐", "안 돎", "짐", "mine"), ("짐", "안 돎", "통과", "shaky"),
])
def test_sort_red_names_each_test_by_the_table(first, base, second, kind):
    table = [{T: v} if v else {} for v in (first, base, second)]
    got, calls = _sort([T], *table)
    want = {"mine": {T: base} if kind == "mine" else {}, "theirs": [], "shaky": [], "blind": []}
    if kind != "mine":
        want[kind] = [T]
    assert got._asdict() == {**want, "why": got.why}
    assert ("안 돌았다" in got.why) == ("안 돎" in (first, second))
    # 머지 커밋 → 기준(진 것만) → 머지 커밋(기준에서 안 진 것만)
    assert [w for w, _ in calls] == ["머지", "기준", "머지"][:1 + (first == "짐") + (base in ("통과", "없음", "안 돎"))]


def test_sort_red_confirms_only_the_first_candidates():
    names = [("pytest", f"tests/test_a.py::t{i}") for i in range(gatefail.CONFIRM_MAX + 1)]
    got, calls = _sort(names, dict.fromkeys(names, "짐"), dict.fromkeys(names, "통과"), dict.fromkeys(names, "짐"))
    assert list(got.mine) == names[:-1] and got.blind == names[-1:] and got.why == ""
    assert calls[-1] == ("머지", names[:-1])


def test_sort_red_keeps_the_rest_when_one_is_not_measured():
    a, b, c = names = [("pytest", f"tests/test_a.py::{x}") for x in "abc"]
    got, calls = _sort(names, {a: "짐", b: "통과"}, {a: "짐"})
    assert (got.theirs, got.shaky, got.blind, got.why) == ([a], [b], [c], "머지 못 쟀다")
    assert [who for _, who in calls] == [names, [a]], "빈 목록으로는 부르지 않는다"


# ── 다른 저장소의 로그에서도 이름 읽기(#20837) ─────────────────────────
# EdgeSquare 와 claude-home 의 2026-12 머지 게이트 로그에서 줄을 그대로 옮겼다

_VITE_A = "XhrFetchInterceptor — fetch wrap > default GET method when init 미지정"
_VITE_B = "떠나는 순간 페이지가 직접 보내는 거래 > 많이 쌓였으면 64KB 의 절반까지만, 늦게 만든 거래부터 한 번에 보낸다"
_GRADLE_A = "ScreenItemsTest > 커밋된_목록이_화면_소스와_같다()"
_GRADLE_B = "녹화 합치기 작업 > 스레드가 완료된 녹화를 스스로 집어 합친다"


def test_failed_reads_vitest_once_each():
    """색 코드와 `\\r` 이 섞여도 읽고, 통과 줄 속의 `×` 와 끝 요약의 ` FAIL  ` 줄은 세지 않는다."""
    text = ("> Task :webapp-manager:jsTest\n"
            " ❯ test/edge-log-client/edge_trx_collector.test.js (147 tests | 1 failed) 3699ms\n"
            "   ✓ 화면 크기 × 배율을 곱한다 656ms\n"
            "   ✓ 다시 돌아 통과한 것 (retry x1) 12ms\n"
            f"   \x1b[31m×\x1b[39m {_VITE_A} 289ms\r\n"
            "     → expected null to be 'GET' // Object.is equality\n"
            f"   × {_VITE_B} (retry x1) 1591ms\n"
            f" FAIL  test/edge-log-client/edge_trx_collector.test.js > {_VITE_A}\n"
            f"   × {_VITE_A}\n"
            "> Task :webapp-manager:jsTest FAILED\n"
            "BUILD FAILED in 5m 37s\n")
    assert gatefail.failed(text) == [("vitest", _VITE_A), ("vitest", _VITE_B)]


def test_failed_reads_gradle_test_lines_without_the_task_line():
    text = ("> Task :webapp-manager:test\n\n"
            f"{_GRADLE_A} FAILED\n    java.lang.AssertionError at ScreenItemsTest.java:41\n\n"
            "> Task :webapp-manager:test FAILED\nBUILD FAILED in 16m\n  FAILED 행 : 1\n")
    assert gatefail.failed(text) == [("gradle", _GRADLE_A)]
    # 태스크가 끝난 뒤에야 출력이 나오면 `FAILED` 머리 아래에 시험 줄이 온다
    assert gatefail.failed(f"> Task :recording-server:test FAILED\n\n{_GRADLE_B} FAILED\n") == [("gradle", _GRADLE_B)]


def test_failed_keeps_a_gradle_task_that_named_no_test():
    """시험 줄 없이 진 태스크는 태스크 이름을 남긴다 — 다른 태스크의 시험 이름이 그것을 가리지 않는다."""
    bare = "> Task :webapp-manager:test\n\n> Task :webapp-manager:test FAILED\n\nBUILD FAILED in 1m\n"
    assert gatefail.failed(bare) == [("gradle", "> Task :webapp-manager:test")]
    both = (f"> Task :recording-server:test\n\n{_GRADLE_B} FAILED\n\n> Task :recording-server:test FAILED\n"
            "> Task :webapp-manager:jsTest\nnot ok 5 - 지어낸 node 시험\n> Task :webapp-manager:jsTest FAILED\n")
    assert gatefail.failed(both) == [("gradle", _GRADLE_B), ("gradle", "> Task :webapp-manager:jsTest")]


def test_failed_reads_the_node_floor_line():
    text = ("node 하한 대조 : 어긋남 1 / 2 스위트 · 기준 develop c398c02ac2\n"
            "  NG   tools/site-ledger/lib.test.mjs: 시한 초과(rc=124) — 끝나지 않는 시험이 있다\n"
            "  ok   tools/site-manifest/lib.test.mjs: pass=82 = 하한\n"
            "  node 하한 : 어긋남 1 / 2 스위트\n")
    assert gatefail.failed(text) == [("node 하한", "tools/site-ledger/lib.test.mjs")]


def test_failed_reads_claude_home_lanes_in_first_seen_order():
    """진 테스트 줄이 없는 진 레인은 `레인 전체` 다. 다시 돌아 통과한 `flaky` 줄은 진 시험이 아니다."""
    node = "scripts/tests/test_https_addresses.py::test_no_legacy_http_console_address_in_instructions"
    text = ("[claude-home-test] plugin-personal : 실패 · rc=124 · 타임아웃(900초)\n"
            "[claude-home-test] hooks : 실패 · 11/11 파일 rc=0 · scripts/tests rc=1 · 1 failed in 48.08s\n"
            f"[claude-home-test] hooks 진 테스트 · FAILED {node}\n"
            f"[claude-home-test] hooks 진 테스트 · FAILED {node}\n"
            "[claude-home-test] facade : 실행됨 · 1 failed, 3 passed in 2.00s · 재실행 초록(flaky 1건)\n"
            "[claude-home-test] facade flaky · scripts/tests/test_x.py::test_y · 처음 사유: AssertionError\n"
            "[claude-home-test] 판정 : 빨강\n")
    assert gatefail.failed(text) == [("plugin-personal", "레인 전체"), ("hooks", node)]


@pytest.mark.parametrize("text", [
    "", None, "[esq-test] 시한 1500초를 넘겨 끊었다\n  종료코드  : 124\n",
    "> Task :webapp-manager:test\n\nBUILD FAILED in 1m\n  FAILED 행 : 1\n"])
def test_failed_says_unread_when_no_name_is_readable(text):
    assert gatefail.UNREAD == ("게이트", "이름을 못 읽음")
    assert gatefail.failed(text) == [gatefail.UNREAD]
