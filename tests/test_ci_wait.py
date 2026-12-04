"""`bin/ci-wait`(이슈 #362) — 종료코드 계약과 출력 모양.

gh 는 가짜로 갈아 끼운다(네트워크·GitHub 상태에 기대지 않는다). 시계와
잠은 주입한다 — 실제로 자면 540초짜리 시험이 된다. 재는 축: ① 0/1/2/3
종료코드 ② 시간 초과 때 같은 실행을 잇는 재호출 명령 ③ 상태가 바뀔 때만
한 줄 ④ 실패 로그를 step 마다 묶은 요약(앞 job 이 가려지지 않는다).
"""
import importlib.machinery
import importlib.util
import json
import os

import pytest

CLI = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "bin", "ci-wait")


@pytest.fixture
def mod():
    spec = importlib.util.spec_from_loader(
        "ci_wait_cli", importlib.machinery.SourceFileLoader("ci_wait_cli", CLI))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run(status, conclusion="", jobs=None):
    return {"status": status, "conclusion": conclusion, "displayTitle": "제목",
            "headSha": "abcdef1234567", "url": "https://x/runs/7",
            "jobs": jobs or []}


class FakeGh:
    """gh 인자 → 응답 대본. view 는 순서대로 하나씩 꺼낸다(예외면 던진다)."""

    def __init__(self, mod, views, runs=None, log=""):
        self.mod, self.views, self.runs, self.log = mod, list(views), runs, log
        self.calls = []

    def __call__(self, args, timeout=60):
        self.calls.append(args)
        if args[:2] == ["run", "list"]:
            return json.dumps(self.runs or [])
        if "--log-failed" in args:
            return self.log
        item = self.views.pop(0)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item)


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s

    def __call__(self):
        return self.t


def _main(mod, argv, fake, monkeypatch):
    monkeypatch.setattr(mod, "gh", fake)
    clock = Clock()
    return mod.main(["ci-wait"] + argv, sleep=clock.sleep, clock=clock)


JOBS_RUNNING = [{"name": "빌드", "status": "in_progress", "conclusion": ""},
                {"name": "검사", "status": "queued", "conclusion": ""}]


def test_success_after_progress_prints_changes_once(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [_run("queued"), _run("in_progress", jobs=JOBS_RUNNING),
                        _run("in_progress", jobs=JOBS_RUNNING),
                        _run("completed", "success")])
    assert _main(mod, ["7", "-R", "o/r"], fake, monkeypatch) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "실행 7 (o/r)"
    assert out[1] == "제목 (abcdef1234) https://x/runs/7"
    # 같은 상태를 두 번 재도 한 줄만 — 출력이 간격마다 늘지 않는다.
    assert out.count("in_progress · job 0/2 끝 · 진행: 빌드") == 1
    assert out[-1] == "끝: success"


def test_timeout_exits_3_with_rerun_command(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [_run("in_progress", jobs=JOBS_RUNNING)] * 50)
    rc = _main(mod, ["7", "-R", "o/r", "--timeout", "60", "--interval", "20"],
               fake, monkeypatch)
    assert rc == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert "아직 진행 중" in last
    cmd = last.split("이어 기다리려면: ", 1)[1].split()
    # 절대경로 — watchdog bin/ 은 PATH 에 없어 이름만 찍으면 127 이다.
    assert os.path.isabs(cmd[0]) and cmd[0].endswith("ci-wait")
    assert cmd[1:] == ["7", "-R", "o/r", "--timeout", "60"]


def test_rerun_command_keeps_non_default_options(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [_run("in_progress")] * 50)
    _main(mod, ["7", "-R", "o/r", "--timeout", "540", "--interval", "45",
                "--no-log"], fake, monkeypatch)
    cmd = capsys.readouterr().out.splitlines()[-1].split(": ", 1)[1].split()
    assert cmd[1:] == ["7", "-R", "o/r", "--interval", "45", "--no-log"]


def test_timeout_zero_means_unbounded(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [_run("in_progress")] * 100 + [_run("completed", "success")])
    assert _main(mod, ["7", "-R", "o/r", "--timeout", "0"], fake,
                 monkeypatch) == 0


def test_failure_lists_jobs_and_step_tails(mod, monkeypatch, capsys):
    jobs = [{"name": "빌드", "status": "completed", "conclusion": "success"},
            {"name": "검사", "status": "completed", "conclusion": "failure"}]
    log = ("검사\t테스트\t2026-10-07T01:07:44.1Z ##[error]앞쪽 사유\n"
           + "".join(f"검사\t테스트\t2026-10-07T01:07:44.1Z 줄{i}\n"
                     for i in range(30))
           + "알림\t보내기\t2026-10-07T01:07:45.1Z 끝\n")
    fake = FakeGh(mod, [_run("completed", "failure", jobs)], log=log)
    assert _main(mod, ["7", "-R", "o/r"], fake, monkeypatch) == 1
    out = capsys.readouterr().out
    assert "  ✗ 검사 — failure" in out and "✗ 빌드" not in out
    assert "▸ 검사 / 테스트 (31줄 중 꼬리 15)" in out
    assert "  ##[error]앞쪽 사유" in out            # 꼬리 밖 error 줄도 싣는다
    assert "  줄29" in out and "  줄14" not in out   # 꼬리 15줄
    assert "2026-10-07T" not in out                   # 시각 머리는 벗긴다
    assert "▸ 알림 / 보내기" in out                    # 앞 job 이 가려지지 않는다


def test_no_log_flag_skips_log_call(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [_run("completed", "cancelled")])
    assert _main(mod, ["7", "-R", "o/r", "--no-log"], fake, monkeypatch) == 1
    assert not any("--log-failed" in c for c in fake.calls)


@pytest.mark.parametrize("concl", ["neutral", "skipped"])
def test_neutral_conclusions_are_ok(mod, monkeypatch, concl):
    fake = FakeGh(mod, [_run("completed", concl)])
    assert _main(mod, ["7", "-R", "o/r"], fake, monkeypatch) == 0


def test_404_fails_fast_without_retry(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [mod.GhError("failed to get run: HTTP 404: Not Found")])
    assert _main(mod, ["7", "-R", "o/r"], fake, monkeypatch) == 2
    assert len(fake.calls) == 1
    assert "-R·--workflow 를 확인하라" in capsys.readouterr().err


def test_transient_errors_are_retried_then_give_up(mod, monkeypatch, capsys):
    err = mod.GhError("HTTP 502")
    fake = FakeGh(mod, [err, _run("completed", "success")])
    assert _main(mod, ["7", "-R", "o/r"], fake, monkeypatch) == 0
    fake = FakeGh(mod, [err] * mod.MAX_GH_ERRORS)
    assert _main(mod, ["7", "-R", "o/r"], fake, monkeypatch) == 2


SHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def test_without_id_picks_latest_run_of_commit(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [_run("completed", "success")],
                  runs=[{"databaseId": 42}])
    assert _main(mod, ["-R", "o/r", "--commit", SHA], fake, monkeypatch) == 0
    lst = fake.calls[0]
    assert lst[:2] == ["run", "list"]
    assert ["--workflow", "develop-ci.yml"] == lst[lst.index("--workflow"):
                                                   lst.index("--workflow") + 2]
    assert lst[-2:] == ["--commit", SHA]
    assert capsys.readouterr().out.startswith("실행 42 (o/r)")


def test_short_sha_is_resolved_to_full(mod, monkeypatch, capsys):
    """gh run list --commit 은 40자만 맞춘다 — 짧은 SHA 를 그대로 넘기면 빈
    목록이라 「실행이 없다」가 된다(독립 리뷰 실측)."""
    seen = []

    class P:
        returncode, stdout = 0, SHA + "\n"

    def fake_run(cmd, **k):
        seen.append(cmd)
        return P()
    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    fake = FakeGh(mod, [_run("completed", "success")], runs=[{"databaseId": 9}])
    assert _main(mod, ["-R", "o/r", "--commit", "aaaaaaa"], fake, monkeypatch) == 0
    assert seen[0][:4] == ["git", "rev-parse", "--verify", "--quiet"]
    assert seen[0][4] == "aaaaaaa^{commit}"
    assert fake.calls[0][-2:] == ["--commit", SHA]


def test_unresolvable_short_sha_is_2(mod, monkeypatch, capsys):
    class P:
        returncode, stdout = 1, ""
    monkeypatch.setattr(mod.subprocess, "run", lambda *a, **k: P())
    fake = FakeGh(mod, [])
    assert _main(mod, ["--commit", "zzz"], fake, monkeypatch) == 2
    assert fake.calls == []
    assert "커밋을 못 풀었다" in capsys.readouterr().err


class RunsLater(FakeGh):
    """--commit 조회가 처음 n 번은 빈 목록 — push 직후 실행이 아직 안 생긴
    상태. 커밋 없는 최근 목록(품은 실행 찾기)은 `recent` 를 낸다."""

    def __init__(self, mod, views, empty_times, rid=77, recent=()):
        super().__init__(mod, views)
        self.empty_times, self.rid, self.recent = empty_times, rid, list(recent)

    def __call__(self, args, timeout=60):
        if args[:2] == ["run", "list"]:
            self.calls.append(args)
            if "--commit" not in args:
                return json.dumps(self.recent)
            if self.empty_times:
                self.empty_times -= 1
                return "[]"
            return json.dumps([{"databaseId": self.rid}])
        return super().__call__(args, timeout)


def test_commit_waits_until_run_appears(mod, monkeypatch, capsys):
    fake = RunsLater(mod, [_run("completed", "success")], empty_times=2)
    assert _main(mod, ["-R", "o/r", "--commit", SHA], fake, monkeypatch) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0].startswith("커밋 aaaaaaaaaa 을 품은 develop-ci.yml 실행이 아직 없다")
    assert out[1] == "실행 77 (o/r)"
    assert sum(1 for ln in out if "아직 없다" in ln) == 1   # 대기 안내는 한 번만


def test_commit_without_run_times_out_with_commit_rerun(mod, monkeypatch, capsys):
    fake = RunsLater(mod, [], empty_times=999)
    rc = _main(mod, ["-R", "o/r", "--commit", SHA, "--timeout", "60"], fake,
               monkeypatch)
    assert rc == 3
    last = capsys.readouterr().out.splitlines()[-1]
    assert last.startswith("실행이 아직 안 생겼다")   # 「진행 중」이라 말하지 않는다
    cmd = last.split(": ", 1)[1].split()
    assert cmd[1:] == ["--commit", SHA, "-R", "o/r", "--timeout", "60"]


def test_commit_inside_batch_push_follows_covering_run(mod, monkeypatch, capsys):
    """배치 push 의 head 가 아닌 머지 커밋 — 자기 실행이 영영 없다. 그 커밋을
    품은 가장 이른 실행을 따라가 그 결론을 낸다(실패면 1). 품은 실행이 둘이면
    이른 쪽이다 — 늦은 쪽은 이 커밋 뒤 push 까지 섞인 결론이다."""
    recent = [{"databaseId": 3, "headSha": "c" * 40, "createdAt": "2026-10-07T03:00:00Z"},
              {"databaseId": 2, "headSha": "b" * 40, "createdAt": "2026-10-07T02:00:00Z"},
              {"databaseId": 1, "headSha": "e" * 40, "createdAt": "2026-10-07T01:00:00Z"}]
    fake = RunsLater(mod, [_run("completed", "failure")], empty_times=999,
                     recent=recent)
    anc = {"e" * 40: False, "b" * 40: True, "c" * 40: True}
    monkeypatch.setattr(mod, "is_ancestor", lambda sha, head: anc[head])
    rc = _main(mod, ["-R", "o/r", "--commit", SHA, "--no-log"], fake, monkeypatch)
    assert rc == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "커밋 aaaaaaaaaa 은 자기 실행이 없고 head bbbbbbbbbb 의 실행에 묶여 돌았다"
    assert out[1] == "실행 2 (o/r)"


def test_unknown_heads_hint_fetch(mod, monkeypatch, capsys):
    recent = [{"databaseId": 1, "headSha": "e" * 40, "createdAt": "x"}]
    fake = RunsLater(mod, [], empty_times=999, recent=recent)
    monkeypatch.setattr(mod, "is_ancestor", lambda sha, head: None)
    assert _main(mod, ["-R", "o/r", "--commit", SHA, "--timeout", "10"], fake,
                 monkeypatch) == 3
    assert "git fetch 뒤 다시 불러라" in capsys.readouterr().out


def test_without_id_and_commit_no_runs_is_2(mod, monkeypatch, capsys):
    fake = FakeGh(mod, [], runs=[])
    assert _main(mod, ["-R", "o/r"], fake, monkeypatch) == 2
    assert "실행이 없다" in capsys.readouterr().err


def test_run_id_and_commit_together_is_2(mod, monkeypatch):
    assert _main(mod, ["7", "--commit", SHA], FakeGh(mod, []), monkeypatch) == 2


def test_repo_default_is_edgesquare_not_cwd_origin(mod, monkeypatch):
    fake = FakeGh(mod, [_run("completed", "success")])
    _main(mod, ["7"], fake, monkeypatch)
    assert fake.calls[-1][fake.calls[-1].index("-R") + 1] == "inswave/EdgeSquare"


def test_error_lines_outside_tail_are_capped(mod):
    lines = "".join(f"j\ts\t##[error]오류{i}\n" for i in range(30)) + \
        "".join(f"j\ts\t꼬리{i}\n" for i in range(15))
    out = mod.summarize_failed_log(lines)
    assert out.count("##[error]오류") == mod.MAX_ERROR_LINES
    assert "(##[error] 20줄 더 생략)" in out


@pytest.mark.parametrize("argv", [["--timeout", "-1"], ["--interval", "0"],
                                  ["notanumber"]])
def test_usage_errors_are_2(mod, monkeypatch, argv, capsys):
    assert _main(mod, argv, FakeGh(mod, []), monkeypatch) == 2
