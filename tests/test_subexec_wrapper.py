"""bin/subexec-claude-run 실행 계약 — 스크립트를 실제로 돌려서 잰다.

argv 빌드는 test_claude_run/test_dispatch 가 재지만, wrapper 자체를 실행하는
그물은 없었다 — 그래서 once 로그 정리 파이프라인이 glob 불일치(once-*.log 0개)로
rc=2 를 내고 `set -euo pipefail` 이 claude 발사 전에 스크립트를 죽이는 결함이
라이브에서만 드러났다(2026-08-15, 회의록 2건 '처리중' 고착). 한 번 로그가 비면
새 로그도 영영 안 생기는 자기지속 실패라 테스트는 반드시 '로그 0개' 상태를 잰다.
"""
import os
import stat
import subprocess
import time
from pathlib import Path

WRAPPER = Path(__file__).resolve().parents[1] / "bin" / "subexec-claude-run"
# 다 쓴 뒤 이름을 바꾼다 — `>` 는 빈 파일부터 만들어, once 의 setsid 자식을 기다리는 쪽이 빈 글을 읽고 진다(이슈 #20845).
STUB_RAN = '#!/bin/sh\necho "$@" > "$HOME/stub-ran.tmp"\nmv "$HOME/stub-ran.tmp" "$HOME/stub-ran"\n'
ACCEPT = '--settings {"crossSessionInbound":"accept","permissions":{"deny":["AskUserQuestion"]}}'


def _b64(s):
    import base64
    return base64.b64encode(s.encode()).decode()


def _run_once(home, label, extra=()):
    """임시 HOME 에서 once 모드 발사. claude 는 마커를 남기는 stub 으로 대체.
    extra: 7·8번째 위치 인자(effort·perms, 이슈 #45) — 생략하면 옛 6인자 호출
    그대로라, 옛 호출자 하위 호환도 이 헬퍼를 지나는 테스트 전부가 잰다."""
    stub = home / "claude-stub"
    stub.write_text(STUB_RAN)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, HOME=str(home), SUBEXEC_CLAUDE=str(stub))
    return subprocess.run(
        [str(WRAPPER), label, _b64("hello"), str(home), "-", "once", "-",
         *extra],
        env=env, capture_output=True, text=True, timeout=10)


def _wait_for(path, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if path.exists():
            return True
        time.sleep(0.05)
    return path.exists()


def test_once_launches_when_no_prior_logs(tmp_path):
    """once 로그가 하나도 없어도(첫 발사·전부 정리된 뒤) 발사가 죽으면 안 된다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_once(tmp_path, "t-empty")
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    assert "once ·" in p.stdout
    # setsid 로 뗀 자식이 stub 을 실제 실행했는지 — 발사 전에 죽었다면 마커가 없다
    assert _wait_for(tmp_path / "stub-ran"), "claude stub 이 실행되지 않았다"
    assert (tmp_path / ".watchdog" / "once-t-empty.log").exists()


def test_once_trims_old_logs_to_twenty(tmp_path):
    """정리 파이프라인 관대화(|| true)가 트림 자체를 죽이지 않았는지 — 양 상태."""
    wd = tmp_path / ".watchdog"
    wd.mkdir()
    for i in range(25):
        f = wd / f"once-old{i:02d}.log"
        f.write_text("x")
        past = time.time() - 1000 + i
        os.utime(f, (past, past))
    p = _run_once(tmp_path, "t-trim")
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    assert _wait_for(tmp_path / "stub-ran")
    remaining = sorted(f.name for f in wd.glob("once-old*.log"))
    assert len(remaining) == 20, remaining
    # 가장 오래된 5개(old00~old04)가 지워졌어야 한다
    assert remaining[0] == "once-old05.log"


def test_effort_and_skip_perms_flags_reach_claude(tmp_path):
    """7·8번째 인자(effort·perms, 이슈 #45)가 claude 플래그로 번역되는지 —
    wrapper 가 안 읽으면 카드에서 고른 값이 조용히 무시된다(옛 wrapper 잔재가
    정확히 이 모양의 실패다)."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_once(tmp_path, "t-flags", extra=("max", "skip"))
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    assert _wait_for(tmp_path / "stub-ran")
    args = (tmp_path / "stub-ran").read_text()
    assert "--effort max" in args
    assert "--dangerously-skip-permissions" in args


def test_plan_perms_token_becomes_permission_mode_flag(tmp_path):
    """perms 슬롯의 `plan`(이슈 #197)은 `--permission-mode plan` 이고 위험
    플래그는 안 붙는다 — 슬롯 하나를 둘이 나눠 쓰므로 양쪽을 함께 본다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_once(tmp_path, "t-plan", extra=("-", "plan"))
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    assert _wait_for(tmp_path / "stub-ran")
    args = (tmp_path / "stub-ran").read_text()
    assert "--permission-mode plan" in args
    assert "--dangerously-skip-permissions" not in args


def test_default_args_add_no_effort_or_perms_flags(tmp_path):
    """양 상태 — '-'·생략은 플래그를 안 붙인다. 위험 플래그가 기본으로 켜지면
    그게 사고다(명시 'skip' 토큰만 켠다)."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_once(tmp_path, "t-noflags", extra=("-", "-"))
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    assert _wait_for(tmp_path / "stub-ran")
    args = (tmp_path / "stub-ran").read_text()
    assert "--effort" not in args
    assert "--dangerously-skip-permissions" not in args


def _run_bg(home, label, model="-", disp="-", effort="-", perms="-", resume="-",
           prompt="PUMA 이어 띄우기"):
    """bg 모드 실행(9번째 인자=resume, 이슈 #746 P23). bg 는 wrapper 가 `exec`
    로 스텁을 그대로 이어받는다(once 처럼 setsid 로 안 뗀다) — `subprocess.run`
    이 돌아오면 스텁도 이미 끝나 있다."""
    stub = home / "claude-stub"
    stub.write_text(STUB_RAN)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, HOME=str(home), SUBEXEC_CLAUDE=str(stub))
    return subprocess.run(
        [str(WRAPPER), label, _b64(prompt), str(home), model, "bg", disp, effort, perms, resume],
        env=env, capture_output=True, text=True, timeout=10)


def test_resume_execs_only_bg_resume_and_the_prompt(tmp_path):
    """이슈 #746 P23 — 스파이크 실측: model·effort·perms·name 을 하나라도 더
    주면 저장된 옵션 대신 그 값이 이겨 새 id 의 사본이 뜬다. resume 슬롯이
    있으면 다른 슬롯이 뭐든 채워져 있어도 전부 무시하고
    `--bg --resume <id> <prompt>` 만 나가야 한다."""
    (tmp_path / ".watchdog").mkdir()
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    p = _run_bg(tmp_path, "t-resume", model="opus", effort="max", perms="skip",
               disp=_b64("사본 이름"), resume=sid)
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    args = (tmp_path / "stub-ran").read_text()
    assert args.strip() == f"--bg --resume {sid} PUMA 이어 띄우기"


def test_no_resume_slot_keeps_the_normal_bg_flags(tmp_path):
    """양 상태 — resume 슬롯이 '-'(기본)면 이어 띄우기 갈래를 안 타고 여느 bg
    발사처럼 flags 를 그대로 붙인다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_bg(tmp_path, "t-normal", model="opus", effort="max", perms="skip")
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    args = (tmp_path / "stub-ran").read_text()
    assert "--resume" not in args
    assert "--model opus" in args and "--effort max" in args
    assert "--dangerously-skip-permissions" in args


def test_eight_slot_call_still_works(tmp_path):
    """옛 콘솔(9번째 인자 없는 8칸 호출)도 그대로 받는다 — 머지와 배포 사이
    틈(판정 P23)."""
    stub = tmp_path / "claude-stub"
    stub.write_text(STUB_RAN)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    env = dict(os.environ, HOME=str(tmp_path), SUBEXEC_CLAUDE=str(stub))
    (tmp_path / ".watchdog").mkdir()
    p = subprocess.run(
        [str(WRAPPER), "t-8slot", _b64("안녕"), str(tmp_path), "-", "bg", "-", "-", "-"],
        env=env, capture_output=True, text=True, timeout=10)
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    args = (tmp_path / "stub-ran").read_text()
    assert args.strip() == f"--bg --name t-8slot {ACCEPT} 안녕"


def test_resume_rejects_a_short_bg_id(tmp_path):
    """짧은 8자 id 로 --resume 하면 대화형 선택 창에서 영영 멈춘다(스파이크
    실측) — wrapper 가 UUID 꼴이 아닌 값을 거절해 그 상태로 못 들어가게 막는다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_bg(tmp_path, "t-badresume", resume="abcd1234")
    assert p.returncode == 2, f"rc={p.returncode} err={p.stderr!r}"
    assert "resume" in p.stderr
    assert not (tmp_path / "stub-ran").exists()


def test_resume_rejects_shell_metacharacters(tmp_path):
    """resume 도 ssh 경계를 넘는 문자열이다 — UUID 꼴이 아닌 값은 부수효과
    (claude 발사) 전에 끊는다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_bg(tmp_path, "t-badresume2",
               resume="0f0e0d0c-1111-4222-8333-944455556666; rm -rf ~")
    assert p.returncode == 2, f"rc={p.returncode} err={p.stderr!r}"
    assert not (tmp_path / "stub-ran").exists()


def test_perms_near_miss_tokens_fail_loudly(tmp_path):
    """근접 오답("1"·"SKIP"·"true"·"bypass")은 위험 플래그를 켜지도, 조용히
    플래그 없이 띄우지도 않는다 — exit 2 로 끊고 claude 는 안 뜬다(이슈 #267).
    종전 계약("조용히 off")은 오타를 auto 모드 세션으로 바꿔 무인 발사가
    분류기에 막혀 서는 길이었다. 정확한 토큰은 skip·plan·- 셋뿐이다."""
    for i, tok in enumerate(("1", "SKIP", "true", "bypass")):
        home = tmp_path / f"h{i}"
        home.mkdir()
        (home / ".watchdog").mkdir()
        p = _run_once(home, f"t-near{i}", extra=("-", tok))
        assert p.returncode == 2, f"{tok!r}: rc={p.returncode} err={p.stderr!r}"
        assert "perms" in p.stderr
        assert not _wait_for(home / "stub-ran", timeout=0.5), \
            f"{tok!r}: 오답 토큰으로 claude 가 떴다"


def test_bg_launch_accepts_cross_session_messages(tmp_path):
    """이슈 #807 spec 6.4 — bg 세션은 콘솔 소켓 글을 붙들지 않게 accept 로 뜬다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_bg(tmp_path, "t-accept", perms="skip")
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    args = (tmp_path / "stub-ran").read_text()
    assert ACCEPT in args and args.index("--bg") < args.index("--settings")


def test_resume_and_once_do_not_get_the_accept_flag(tmp_path):
    """양 상태 — resume 은 저장 옵션으로 깨므로(F8) 플래그 0, once 는 사람이 말 걸 일이 없다."""
    (tmp_path / ".watchdog").mkdir()
    sid = "0f0e0d0c-1111-4222-8333-944455556666"
    p = _run_bg(tmp_path, "t-resume-noacc", resume=sid)
    assert p.returncode == 0, p.stderr
    assert "--settings" not in (tmp_path / "stub-ran").read_text()
    home = tmp_path / "once"
    home.mkdir()
    (home / ".watchdog").mkdir()
    _run_once(home, "t-once-noacc")
    assert _wait_for(home / "stub-ran")
    assert "--settings" not in (home / "stub-ran").read_text()


# ---- 이름 있는 벌의 뿌리·트리(이슈 #20204 판 3 작업 4)
SID = "0f0e0d0c-1111-4222-8333-944455556666"


def _run_env(home, mode="bg", resume="-", envb64=None):
    """가짜 claude 가 제 env 의 두 값과 argv 를 파일에 쓴다(다 쓴 뒤 이름을 바꿔 once 의 setsid 자식도 반쪽 파일을
    안 보인다). 부르는 쪽 env 에는 `WATCHDOG_HOME`·`WATCHDOG_TREE` 를 둔다."""
    stub = home / "claude-stub"
    stub.write_text("#!/bin/sh\n"
                    "printf '%s\\n' \"$@\" > \"$HOME/stub-args\"\n"
                    "printf 'HOME_V=%s\\nTREE_V=%s\\nHOME_SET=%s\\nTREE_SET=%s\\n' "
                    "\"$WATCHDOG_HOME\" \"$WATCHDOG_TREE\" \"${WATCHDOG_HOME+y}\" \"${WATCHDOG_TREE+y}\" "
                    "> \"$HOME/stub-env.tmp\"\n"
                    "mv \"$HOME/stub-env.tmp\" \"$HOME/stub-env\"\n")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    wdh = home / "wd-pub"
    wdh.mkdir(exist_ok=True)
    env = dict(os.environ, HOME=str(home), SUBEXEC_CLAUDE=str(stub),
               WATCHDOG_HOME=str(wdh), WATCHDOG_TREE="/srv/wd-pub")
    argv = [str(WRAPPER), "t-env", _b64("안녕"), str(home), "-", mode, "-", "-", "-", resume]
    if envb64 is not None:
        argv.append(envb64)
    return subprocess.run(argv, env=env, capture_output=True, text=True, timeout=10)


def _stub_env(home):
    return dict(line.split("=", 1) for line in (home / "stub-env").read_text().splitlines())


def test_bg_and_resume_drop_instance_env_before_claude(tmp_path):
    """④ bg·resume 은 두 값을 지우고 claude 를 부른다 — 데몬이 처음 뜰 때 콘솔 유닛의 `WATCHDOG_HOME` 을 물려받으면
    그 계정의 모든 세션이 이름 있는 벌로 간다. 세션의 두 값은 발사 settings `env` 가 준다."""
    for i, resume in enumerate(("-", SID)):
        home = tmp_path / f"h{i}"
        home.mkdir()
        p = _run_env(home, resume=resume)
        assert p.returncode == 0, p.stderr
        got = _stub_env(home)
        assert got["HOME_SET"] == "" and got["TREE_SET"] == "", (resume, got)


def test_once_keeps_instance_env(tmp_path):
    """⑤ once 는 그대로 — 1턴 세션은 데몬을 안 거치고 콘솔 env 가 그 벌 것이다."""
    p = _run_env(tmp_path, mode="once")
    assert p.returncode == 0, p.stderr
    assert _wait_for(tmp_path / "stub-env")
    got = _stub_env(tmp_path)
    assert got["HOME_V"] == str(tmp_path / "wd-pub") and got["TREE_V"] == "/srv/wd-pub"


def test_b64env_rides_settings_env_field(tmp_path):
    """⑥ b64env 를 주면 bg 의 `--settings` JSON 에 `env` 칸으로 실린다."""
    import json
    want = {"WATCHDOG_HOME": "/srv/h", "WATCHDOG_TREE": "/srv/t"}
    p = _run_env(tmp_path, envb64=_b64(json.dumps(want)))
    assert p.returncode == 0, p.stderr
    args = (tmp_path / "stub-args").read_text().splitlines()
    settings = json.loads(args[args.index("--settings") + 1])
    assert settings == {"crossSessionInbound": "accept", "permissions": {"deny": ["AskUserQuestion"]}, "env": want}


def test_once_carries_allow_rules(tmp_path):
    """열한 번째 자리(b64allow, 이슈 #20743) — `-p` 세션은 물을 사람이 없어 규칙이 안 실리면 제 파일도 못 읽고 끝난다."""
    import json
    (tmp_path / ".watchdog").mkdir()
    rules = ["Read(//tmp/메모/**)", "Bash(/x/bin/notify:*)"]
    p = _run_once(tmp_path, "t-allow", extra=("-", "-", "-", "-", _b64(json.dumps(rules, ensure_ascii=False))))
    assert p.returncode == 0, f"rc={p.returncode} err={p.stderr!r}"
    assert _wait_for(tmp_path / "stub-ran")
    args = (tmp_path / "stub-ran").read_text()
    got = args.split("--settings ", 1)[1].split(" -p hello")[0]
    assert json.loads(got) == {"permissions": {"allow": rules}}


def test_once_without_allow_rules_has_no_settings(tmp_path):
    (tmp_path / ".watchdog").mkdir()
    assert _run_once(tmp_path, "t-noallow", extra=("-", "-", "-", "-", "-")).returncode == 0
    assert _wait_for(tmp_path / "stub-ran")
    assert "--settings" not in (tmp_path / "stub-ran").read_text()


def test_bad_allow_rules_are_refused(tmp_path):
    """base64 가 아니거나 배열이 아니거나 bg 면 띄우기 전에 끊는다 — 규칙 없이 뜨면 조용히 멈춘다."""
    (tmp_path / ".watchdog").mkdir()
    for bad in ("한글", _b64('{"a":1}')):
        assert _run_once(tmp_path, "t-bad", extra=("-", "-", "-", "-", bad)).returncode == 2
    stub = tmp_path / "claude-stub"
    p = subprocess.run([str(WRAPPER), "t-bg", _b64("hello"), str(tmp_path), "-", "bg", "-", "-", "-", "-", "-", _b64("[]")],
                       env=dict(os.environ, HOME=str(tmp_path), SUBEXEC_CLAUDE=str(stub)), capture_output=True, text=True, timeout=10)
    assert p.returncode == 2 and "once" in p.stderr
    assert not (tmp_path / "stub-ran").exists()


def test_once_carries_agent_and_session_id(tmp_path):
    """열두·열세 번째 자리(이슈 #20731) — 확인자를 정의 이름과 미리 정한 번호로 띄운다."""
    (tmp_path / ".watchdog").mkdir()
    p = _run_once(tmp_path, "t-agent", extra=("-", "-", "-", "-", "-", "watchdog:independent-checker", SID))
    assert p.returncode == 0, p.stderr
    assert _wait_for(tmp_path / "stub-ran")
    assert f"--agent watchdog:independent-checker --session-id {SID} -p hello" in (tmp_path / "stub-ran").read_text()


def test_bad_agent_or_session_id_is_refused(tmp_path):
    (tmp_path / ".watchdog").mkdir()
    for i, bad in enumerate((("-", SID), ("a", "-"), ("a;b", SID), ("a", "0f0e0d0c"))):
        assert _run_once(tmp_path, f"t-bad{i}", extra=("-", "-", "-", "-", "-", *bad)).returncode == 2, bad
    p = subprocess.run([str(WRAPPER), "t-bg", _b64("hello"), str(tmp_path), "-", "bg", "-", "-", "-", "-", "-", "-", "a", SID],
                       env=dict(os.environ, HOME=str(tmp_path), SUBEXEC_CLAUDE=str(tmp_path / "claude-stub")), capture_output=True, text=True, timeout=10)
    assert p.returncode == 2 and "once" in p.stderr and not (tmp_path / "stub-ran").exists()


SHUT = ["--restricted", "--setting-sources", "", "--strict-mcp-config", "--tools", "Read,Write,Edit,Bash", "--permission-mode", "dontAsk", "--add-dir"]


def _run_argv(home, argv):
    """`build_argv` 가 지은 wrapper 인자로 부르고, 가짜 claude 가 받은 인자를 하나씩(빈 글까지) 돌려준다. 안 떴으면 None."""
    stub, out = home / "claude-args", home / "args"
    stub.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\0" "$a"; done > "$HOME/args.tmp"\nmv "$HOME/args.tmp" "$HOME/args"\n')
    stub.chmod(0o755)
    (home / ".watchdog").mkdir(exist_ok=True)
    out.unlink(missing_ok=True)
    p = subprocess.run([str(WRAPPER), *argv], env=dict(os.environ, HOME=str(home), SUBEXEC_CLAUDE=str(stub)), capture_output=True, text=True, timeout=10)
    if p.returncode:
        return p, None
    assert _wait_for(out)
    return p, out.read_bytes().decode().split("\0")[:-1]


def _argv(cwd, **kw):
    import claude_run
    argv, _name = claude_run.build_argv("hello", 1, str(cwd), once=True, allow=["Read(//w/p/**)"], **kw)
    return argv[argv.index(claude_run.WRAPPER) + 1:]


def test_shut_once_closes_everything_but_the_rules(tmp_path):
    """가둔 한 번짜리(이슈 #20792) — 사람의 설정과 MCP 를 안 읽고, 규칙에 없는 것은 묻지 않고 거절한다. 나머지 인자는 안 가둔 발사와 같다."""
    import json
    _p, opened = _run_argv(tmp_path, _argv(tmp_path))
    _p, shut = _run_argv(tmp_path, _argv(tmp_path, shut=["/w/p"]))
    at = shut.index("--restricted")
    assert shut[at:at + len(SHUT) + 1] == [*SHUT, "/w/p"]
    assert shut[:at] + shut[at + len(SHUT) + 1:] == opened
    assert json.loads(shut[shut.index("--settings") + 1]) == {"permissions": {"allow": ["Read(//w/p/**)"]}}


def test_bad_shut_is_refused_before_launch(tmp_path):
    good = _argv(tmp_path, shut=["/w/p"])
    assert len(good) == 14
    for at, bad in ((13, _b64("w/p")), (13, _b64("/w\np")), (13, _b64("/w\n\n/p")), (13, _b64("/")), (13, _b64("")), (13, "/w/p"), (13, "-"), (13, ""),
                    (7, "-"), (7, "skip"), (4, "bg"), (10, "-")):
        argv = [*good]
        argv[at] = bad
        p, ran = _run_argv(tmp_path, argv)
        assert p.returncode == 2 and ran is None, (at, bad)
    p, ran = _run_argv(tmp_path, good[:13])         # 폴더 없이 `shut` 만
    assert p.returncode == 2 and ran is None


def test_shut_opens_several_folders(tmp_path):
    """둘째부터는 읽기만 여는 폴더다(이슈 #20882) — 여기서는 모두 `--add-dir` 로 가고, 쓰기는 규칙이 가른다."""
    for dirs in (["/w/p", "/w"], ["/w/회의 기록 $(id)", "/w"]):          # 한글과 공백이 든 자리도 글자 그대로 간다
        _p, ran = _run_argv(tmp_path, _argv(tmp_path, shut=dirs))
        at = ran.index("--add-dir")
        assert ran[at + 1:at + 4] == [*dirs, "--settings"]


def test_shut_makes_the_session_folder_and_starts_there(tmp_path):
    """임시 폴더에 가두면 없는 폴더를 만들고 거기서 뜬다 — 부른 cwd(저장소)는 안 열린다. 다른 폴더는 만들지도 옮기지도 않는다."""
    import uuid
    at = Path("/tmp") / f"watchdog-i7re-{uuid.uuid4().hex[:12]}"
    stub = tmp_path / "claude-args"
    try:
        _p, _ran = _run_argv(tmp_path, _argv(tmp_path, shut=[str(at)]))
        assert at.is_dir() and at.stat().st_mode & 0o777 == 0o700
        stub.write_text('#!/bin/sh\npwd > "$HOME/pwd.tmp"\nmv "$HOME/pwd.tmp" "$HOME/pwd"\n')
        for shut, where in (([str(at)], at), ([str(tmp_path / "none")], tmp_path)):
            (tmp_path / "pwd").unlink(missing_ok=True)
            argv = [str(WRAPPER), *_argv(tmp_path, shut=shut)]
            assert subprocess.run(argv, env=dict(os.environ, HOME=str(tmp_path), SUBEXEC_CLAUDE=str(stub)), capture_output=True, timeout=10).returncode == 0
            assert _wait_for(tmp_path / "pwd") and (tmp_path / "pwd").read_text().strip() == str(where)
        assert not (tmp_path / "none").exists()
    finally:
        if at.is_dir():
            at.rmdir()
