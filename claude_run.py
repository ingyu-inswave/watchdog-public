"""세션 발사·조회·종료의 argv 빌드 + 출력 파서. 순수 함수만 둔다(실행은 dispatch·
호출자 몫) — 여기서 만든 argv 는 전부 `SSH` 접두로 대상 머신(config.CLAUDE_RUN_SSH)에 간다 — ssh 이거나,
`"local"` 이면 이 머신의 셸(같은 join 의미, 아래 `SSH` 주석).

**2026-08-14 tmux → 백그라운드 에이전트(`claude --bg`) 전환(관제소 이슈 #25).**
종전엔 detached tmux 안에 인터랙티브 claude 를 띄웠다. 두 가지가 불편했다:
  ① 작업이 끝나도 tmux 세션이 남아 사람이 손으로 지워야 했다.
  ② `claude agents` 목록엔 사람이 그 세션에 **들어가서** 백그라운드로 넘긴
     뒤에야 나왔다 — 발사만 해서는 어디에도 안 보였다.
`claude --bg` 는 데몬 소유의 백그라운드 에이전트로 띄운다: tmux 를 아예 안 쓰고,
발사 즉시 `claude agents` 에 나오며, 종료는 `claude stop <id>` 한 줄이다.

CLI 계약(2026-08-14 실측, 이 모듈이 딛고 선 사실):
  - `claude --bg … "<프롬프트>"` → stdout 첫 줄 `backgrounded · <id8> · <이름>`,
    rc=0. **`--session-id` 는 무시된다**("--bg manages the session id" 경고) —
    그래서 발사 시점 uuid 를 미리 박아 두던 종전 방식을 버리고, 이 stdout 의
    id 를 동기 표식으로 쓴다(시간 기반 매핑 회피는 그대로 지켜진다).
  - `id8` = 세션 uuid 의 앞 8자다(`claude agents --json` 의 id/sessionId 대조로
    확인). 그래서 짧은 id 하나로 종료(`claude stop`)와 대화 딥링크(전체 uuid)를
    둘 다 얻는다 — 전체 uuid 는 agents 조회로 해석한다.
  - `claude stop <id8>` 은 **없는 id 에도 rc=0** 이고 "No job matching …" 을
    stdout 으로 낸다. rc 만 보면 안 지운 것을 지웠다고 말하게 된다 →
    `stopped_ok()` 로 출력을 봐야 한다.
  - `claude stop` 은 전체 uuid 를 안 받는다(짧은 id 전용, 실측).
"""
import base64
import datetime as _dt
import json
import os
import re
import shlex
import shutil
import subprocess

import claudedirs
import mirror
from config import CLAUDE_BIN, CLAUDE_RUN_LOCAL, CLAUDE_RUN_SSH, CLAUDE_WRAPPER

# 뒤에 붙는 인자를 공백으로 이어 셸 커맨드 하나로 돌린다 — ssh 가 원격 셸에 하는 일과 같다.
# 로컬 길(`run_ssh = "local"`)도 같은 꼴이어야 호출자가 argv 를 한 벌만 만든다. 세 겹이다.
# - `systemd-run --user --scope`: ssh 는 세션을 sshd 의 scope 로 떼어 줬다. 로컬로 그냥 띄우면 세션(과
#   처음 뜬 claude 데몬)이 호출 유닛(console.service·머지 워커)의 cgroup 에 남아 그 유닛이 재시작·종료될
#   때 함께 죽는다(setsid 로는 못 뗀다 — merge_queue.spawn_worker 머리말). scope 는 exec 라 입출력·
#   종료코드가 그대로 간다.
#   전제는 systemd 사용자 인스턴스다. **그것이 없는 자리**(`bin/install --no-systemd` — 컨테이너·WSL, 이슈 #20089)
#   에서는 이 겹을 빼고 셸 겹부터 쓴다(`systemd_user_ok`) — 떼어 낼 유닛도 없으니 잃는 것이 없다. 있는 자리에서
#   systemd-run 이 실패하면 그대로 rc≠0 이다(되돌아가지 않는다 — #705 의 창이 다시 열린다).
#   `--description` 을 주는 것은 기본 설명이 명령줄 전체(b64 프롬프트 포함)를 저널에 남겨서다.
# - PATH 에 `~/.local/bin`(install 이 까는 `watchdog`·claude 자리)을 앞세운다. 프로필은 읽지 않는다 —
#   `bash -l` 은 프로필 출력을 stdout 에 섞어 `claude agents --json` 파싱을 깼고, source 는 프로필의
#   `exec`·`exit` 가 명령을 rc=0 으로 삼키며, `~/.profile` 만 읽으면 `.bash_profile` 머신의 PATH 가 빠진다(리뷰 실측).
# - `eval "$*"`: 인자를 공백으로 잇고 셸이 다시 쪼갠다(`~` 확장 포함) — ssh 원격 셸과 같은 의미.
_SCOPE = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--description=watchdog-local", "--"]
_SHELL = ["bash", "-c", 'PATH="$HOME/.local/bin:$PATH"; eval "$*"', "watchdog-local"]


def systemd_user_ok():
    """이 자리에 systemd 사용자 인스턴스가 있나 — 로컬 세션 발사(`_LOCAL`)와 머지 일꾼(`merge_queue.spawn_worker`)이
    `systemd-run --user` 를 쓸지 이 함수 하나로 가른다(이슈 #20089).

    신호는 둘이다 — `systemd-run` 이 PATH 에 있고, 사용자 매니저의 개인 소켓
    `$XDG_RUNTIME_DIR/systemd/private`(없으면 `/run/user/<uid>`) 가 있다. 그 소켓은 사용자 매니저가 떠 있는 동안만
    있고 `systemd-run --user` 가 먼저 붙는 자리라, 파일 하나 보는 값으로 「띄우면 붙는다」를 가장 가깝게 잰다.
    `systemctl --user is-system-running` 같은 프로세스 호출은 import 때(`SSH`) 돌기엔 비싸고 걸릴 수 있어 쓰지 않는다.
    매니저가 있는데 기동만 실패하는 경우는 여기서 거르지 않는다 — 그건 거기서 rc≠0 로 드러나야 한다(#705)."""
    if not shutil.which("systemd-run"):
        return False
    rt = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.exists(os.path.join(rt, "systemd", "private"))


def low_prio_prefix():
    """긴 시험 argv 앞에 붙이는 우선순위 낮춤 접두 → list. 머지 게이트(`merge_worker._low_prio_prefix`, 이슈 #1527)와 공개
    발행의 시험(`bin/publish`, 이슈 #20121)이 함께 쓴다.

    사용자 systemd scope 를 `esqgate.slice`(CPUWeight=20)에 만들고 그 안에서 `nice -n 19 ionice -c 3` 으로 돈다 —
    시험이 대화형 세션을 느리게 하지 않게. `systemd-run --scope` 는 자식을 띄우지 않고 exec 로 명령이 되므로 pid·프로세스
    그룹이 그대로다. 부른 쪽의 제한 시간과 kill 이 그대로 닿는다. 사용자 systemd 인스턴스가 없는 머신은 빈 목록이다."""
    if not systemd_user_ok():
        return []
    return ["systemd-run", "--user", "--scope", "--quiet", "--slice=esqgate.slice",
            "--property=CPUWeight=20", "--", "nice", "-n", "19", "ionice", "-c", "3"]


def local_prefix(systemd=None):
    """로컬 길(`run_ssh = "local"`)의 접두. `systemd` 를 안 주면 `systemd_user_ok()` 로 잰다 — 시험은 양쪽을 직접 준다."""
    if systemd is None:
        systemd = systemd_user_ok()
    return (_SCOPE + _SHELL) if systemd else list(_SHELL)


_LOCAL = local_prefix()
SSH = (_LOCAL if CLAUDE_RUN_LOCAL
       else ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", CLAUDE_RUN_SSH])
WRAPPER = CLAUDE_WRAPPER     # 대상 머신 배포 경로(config 주석)

# 백그라운드 에이전트 id — 소문자 16진 8자(세션 uuid 앞 8자). 종료·로그 인자로
# 그대로 쓰이므로 **셸·옵션 오인 표면이 없는지**를 이 정규식 하나로 보장한다
# (`-` 로 시작할 수 없어 옵션으로 읽힐 여지가 없다).
BG_ID_RE = re.compile(r"\A[0-9a-f]{8}\Z")
# `backgrounded · <id> · <이름>` — 가운뎃점은 CLI 출력 그대로다. 이름엔 공백·
# 한글이 들어오므로 id 까지만 앵커한다.
_BG_LINE = re.compile(r"backgrounded\s*·\s*([0-9a-f]{8})\b")

# 이어 띄우기(`--bg --resume`, 이슈 #746 P23) 대상 — **전체 세션 UUID 만** 받는다.
# 8자 id(BG_ID_RE)는 여기서 거절한다: 짧은 id 로 `--resume` 하면 CLI 가 대화형
# "Resume session" 선택 창에서 "No sessions match" 로 멈춘다(스파이크 Task 3
# (g) 실측) — 그 상태는 ssh 로 뜬 무인 세션이라 아무도 답할 수 없다.
RESUME_SID_RE = re.compile(r"\A[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")

# `claude --agent` 의 값 — 정의 이름이나 `<플러그인>:<정의 이름>`
AGENT_RE = re.compile(r"\A[a-z0-9][a-z0-9-]*(?::[a-z0-9][a-z0-9-]*)?\Z")

# 이어 띄우기 cwd(이슈 #746 P50·P52) — 세션이 실제로 시작한 절대경로만 받는다.
# 이 값은 CLI 가 낸 `claude agents --json --all` 행(`cwd`)에서 그대로 온다 —
# 우리가 지어낸 값이 아니라 **외부 입력**이고, ssh 가 argv 를 공백으로 join 해
# 원격 셸 커맨드로 넘기므로(모듈 머리말) 공백·`;`·`$()` 가 섞이면 뒤 슬롯이
# 밀리거나 임의 명령이 실행된다. `~` 도 거절한다 — CLI 2.1.281 은 `~`(홈
# 디렉토리)를 세션마다 한 번만 믿는 미신뢰 폴더로 취급해 `--bg` 자체를
# 거절한다(판정 P50 실측: "Workspace not trusted…") — 애초에 세션은 `~` 에서
# 시작하지 않으므로 여기 오는 것 자체가 이상 신호다.
RESUME_CWD_RE = re.compile(r"\A/[A-Za-z0-9._@+/-]+\Z")

# CLI 가 세션마다 남기는 작업 디렉토리. **우리가 쓰는 파일이 아니다** — 읽기만
# 하고, 없어도(사용자가 지웠거나 relay 가 정리했거나) 그 자체는 오류가 아니다.
# `WATCHDOG_CLAUDE_JOBS` 는 사본 콘솔(라이브 하네스 `tests/live/flow1082_fixture.py`)이 심은 잡 폴더를 읽게
# 하는 자리다(이슈 #1117) — `WATCHDOG_CLAUDE_SESSIONS`(세션 레지스트리)와 같은 꼴. 운영은 비워 둔다.
JOBS_DIR = os.path.expanduser(os.environ.get("WATCHDOG_CLAUDE_JOBS") or "~/.claude/jobs")


def jobs_dir():
    """지금 읽을 잡 폴더. 순서는 「env `WATCHDOG_CLAUDE_JOBS` → 계정 문맥(`claudedirs`) → `JOBS_DIR`」이다.
    `JOBS_DIR` 은 부를 때마다 읽는다 — 시험 픽스처(conftest `_isolate_jobs_dir`)가 이 모듈 값을 바꿔치기한다."""
    if os.environ.get("WATCHDOG_CLAUDE_JOBS"):
        return JOBS_DIR
    return claudedirs.sub("jobs") or JOBS_DIR


_default_jobs_dir = jobs_dir     # `rename_session`·`strip_issue_tag` 는 인자 이름이 `jobs_dir` 라 가려진다.


def jobs_archive_dir():
    """끝난 잡 폴더의 보관 자리(이슈 #2134) — `jobs_dir()` 옆의 `jobs-archive`. env `WATCHDOG_CLAUDE_JOBS_ARCHIVE` 가
    이긴다(사본 콘솔·시험용, 운영은 비워 둔다).

    `claude agents` 가 1~3초마다·키마다 `jobs/*/state.json` 을 전부 다시 읽어, 잡 폴더가 2,549개면 글자 하나에
    0.7~2초가 걸렸다. 그래서 개인 플러그인 `jobs_sweep/jobs_archive.py` 가 끝난 잡 폴더를 여기로 옮긴다 —
    관제소의 잡 폴더 읽기는 `job_path` 로 이 자리까지 본다(끝난 세션의 이름·시작 시각·끝난 모양이 그대로 남게)."""
    env = os.environ.get("WATCHDOG_CLAUDE_JOBS_ARCHIVE")
    if env:
        return os.path.expanduser(env)
    return os.path.join(os.path.dirname(jobs_dir().rstrip("/")), "jobs-archive")


def _job_dir(id8, name):
    """`(이 PC 의 잡 폴더, 거기 있나)`, `id8`·`name` 이 꼴이 아니면 None."""
    if not BG_ID_RE.match(id8 or "") or not name or name in (".", "..") or "/" in name or os.sep in name:
        return None
    live = os.path.join(jobs_dir(), id8)
    if os.path.isdir(live):
        return live, True
    arch = os.path.join(jobs_archive_dir(), id8)
    return (arch, True) if os.path.isdir(arch) else (live, False)


def job_here(id8, name):
    """이 PC 의 잡 폴더 안 파일 `<id8>/<name>` 의 경로 — `jobs/<id8>` 폴더가 있으면 그쪽, 없고 보관 자리에 있으면 보관 자리,
    둘 다 없으면 `jobs/` 쪽 경로다(「없음」 갈래가 옮기기 전과 같다). 둘 다 있으면 `jobs/` 가 이긴다 — 하네스가 지금 쓰는
    쪽은 늘 `jobs/` 다(보관 자리의 것은 옛 사본이다).

    `id8` 이 `BG_ID_RE` 꼴이 아니거나 `name` 이 한 칸짜리 파일 이름이 아니면 None — 손상된 값이 두 폴더 밖
    (`../`)을 가리키지 못하게 한다."""
    d = _job_dir(id8, name)
    return None if d is None else os.path.join(d[0], name)


def job_path(id8, name):
    """**읽을** 잡 파일의 경로 — `job_here` 와 같고, 이 PC 에 그 잡 폴더가 없으면 다른 PC 의 거울에서 찾는다(이슈 #20676).
    파일을 고치거나 폴더가 있는지로 무엇을 정하는 자리는 `job_here` 를 쓴다 — 거울은 작업자가 올린 사본이다."""
    d = _job_dir(id8, name)
    if d is None:
        return None
    hit = None if d[1] else mirror.find("jobs", id8, name, loop=False)      # 자기 자신의 거울에만 남은 것은 여기서 지워진 것이다
    if hit is not None:
        import sessguard        # 함수 안 — `_away` 와 같다
        if not sessguard.alive_here(bg=id8):        # 여기서 도는 세션의 잡 파일은 아직 없어도 이 PC 의 것이다
            return hit[1]
    return os.path.join(d[0], name)


def _away(bg_id):
    """다른 PC 에 있는 세션인가(이슈 #20676) — 부탁이 없는 잡 파일 고치기 둘(`set_session_name`·`strip_issue_tag`)이 맨 앞에서 묻고, 그러면
    「못 고쳤다」(False)로 답한다. 여기 남은 옛 사본을
    고쳐도 그 PC 에 안 닿는다. 어느 PC 의 것인지 못 읽어도 True 다. 다른 PC 의 거울이 없으면 폴더 하나만 본다."""
    import sessguard            # 함수 안 — sessguard 가 dispatch 를 거쳐 이 모듈을 싣는다
    try:
        return bool(sessguard.elsewhere(bg=bg_id))
    except sessguard.RegistryError:
        return True


def _by_errand(op, bg_id, **more):
    """다른 PC 에 있는 세션의 잡 파일 고치기 하나를 거기에 시킨다(이슈 #20676) → 답. 이 PC 의 세션이면 `...` 이고 부르는 쪽이 제 손으로 고친다.
    안 했으면(닿지 않는다, 어느 PC 인지 못 읽었다) False, 됐는지 모르면 None 이다 — 셋 다 다시 해도 같은 일이다."""
    import dispatch             # 함수 안 — dispatch 가 이 모듈을 싣는다
    try:
        pc = dispatch._where(bg=bg_id)
        return dispatch.errand.call(pc, "job", {"op": op, "bg_id": bg_id, **more})["ok"] if pc else ...
    except dispatch.errand.Unsure:
        return None
    except dispatch.work.Refused:
        return False


def unarchive(id8, *, here=False):
    """보관 자리의 잡 폴더를 `jobs/` 로 되돌린다(이슈 #2134) — 끝난 세션을 깨우는 길(조정자 칸 `coord.slot_state`·
    `/code` 이어 띄우기·세션 대화 `sessionchat._resolve`·이어 띄우기 몸통 `dispatch._resume_now`)이 `claude agents
    --json --all` 조회나 `claude --bg --resume` **앞에서** 부른다. 그 둘은 `jobs/` 만 본다 — 보관 자리에 있는 세션은
    목록에 없어 「사라졌다」로 접히고, 이어 띄우기는 저장된 잡 상태(`respawnFlags`)를 못 찾아 새 id 의 사본을 띄운다.

    True: 이미 `jobs/` 에 있거나 되돌렸다. False: id8 꼴이 아님·보관 자리에도 없음·옮기기 실패(삼킨다). 다른 PC 의 세션이면 거기에
    시킨다(`_by_errand`, 됐는지 모르면 None). 둘 다 있으면
    손대지 않고 True(`jobs/` 가 이긴다, `job_path` 와 같은 규칙). 되돌린 폴더의 mtime 을 지금으로 찍는다 — 옮기는
    배치(`jobs_archive.py`)가 「방금 되돌림」을 보고 이어 띄우기가 끝나기 전에 다시 옮기지 않게. 되돌린 뒤 tmp 안 스냅샷
    워크트리의 저장소 쪽 등록을 새 자리로 고친다(`repair_job_worktrees`).

    `here` 면 어느 PC 의 세션인지 안 묻고 이 PC 의 폴더만 고친다(`rename_session`·`set_respawn_opts` 도 같다) — 관제소가 그 PC 를 찾아 시킨
    일(`errand`)이고, 거기서 물으면 DB 를 열어 제 세션을 다른 PC 의 것으로 읽는다.

    **콘솔과 잡 폴더가 같은 머신이라고 가정한다**(`job_here`·`archived_agent_rows` 도 같다). 원격(ssh) 실행기의 잡 폴더는
    그 머신에 있어 여기서 못 본다 — 보관 배치는 개인 플러그인으로 이 머신 잡 폴더만 옮기므로 그 갈래는 생기지 않는다."""
    if not BG_ID_RE.match(id8 or ""):
        return False
    if not here and (got := _by_errand("unarchive", id8)) is not ...:
        return got
    live = os.path.join(jobs_dir(), id8)
    if os.path.isdir(live):
        return True
    arch = os.path.join(jobs_archive_dir(), id8)
    if os.path.islink(arch) or not os.path.isdir(arch) or os.path.lexists(live):
        return False
    try:
        os.makedirs(os.path.dirname(live), exist_ok=True)
        os.rename(arch, live)
    except OSError:
        return False
    try:
        os.utime(live)
    except OSError:
        pass
    try:
        repair_job_worktrees(live)
    except Exception:  # noqa: BLE001 — 등록 고치기 실패가 깨우기를 막지 않는다(등록이 prunable 로 남을 뿐)
        pass
    return True


# 잡 폴더 안 linked 워크트리를 찾는 깊이 — tmp 안 스냅샷(`tmp/<이름>`)까지 넉넉히 닿게(실측 스냅샷은 모두 깊이 2).
JOB_WT_DEPTH = 4


def job_worktrees(top, depth=JOB_WT_DEPTH):
    """`top` 아래(자신 포함) linked 워크트리 `[(경로, gitdir)…]` — `.git` 이 *파일*(`gitdir: …`)인 자리. 저장소
    사본(.git 폴더)은 아니다. 잡 폴더를 옮기는 두 쪽(`unarchive`·개인 플러그인 `jobs_archive.py`)이 같은 걸음을 쓴다."""
    out = []

    def walk(d, left):
        try:
            entries = list(os.scandir(d))
        except OSError:
            return
        for e in entries:
            if e.name == ".git":
                if e.is_file(follow_symlinks=False):
                    try:
                        with open(e.path, encoding="utf-8") as f:
                            line = f.readline().strip()
                    except OSError:
                        continue
                    if line.startswith("gitdir:"):
                        out.append((d, line[len("gitdir:"):].strip()))
                continue
            if left > 0 and e.is_dir(follow_symlinks=False):
                walk(e.path, left - 1)

    walk(top, depth)
    return out


def repair_job_worktrees(job_dir, run=None):
    """옮긴 잡 폴더 안 linked 워크트리(리뷰 스냅샷)의 저장소 쪽 등록을 **지금 자리**로 고친다 → 고친 수.

    잡 폴더를 `os.rename` 으로 옮기면 스냅샷의 `.git` 파일은 그대로 맞지만 저장소의 `worktrees/<이름>/gitdir` 은 옛
    자리를 가리켜 「prunable」 이 된다 — 그 저장소에서 누가 `git worktree prune`(머지 워커·원격 보기가 돈다)을 하면 등록이
    걷혀 스냅샷이 「not a git repository」 로 깨진다. 지금 자리를 걸어 찾으므로 옮긴 쪽이 곧바로 다시 옮겨졌어도(옮기기 →
    되돌리기가 겹침) 없는 자리는 아무것도 안 고친다. 실패는 삼킨다(`git` 이 0 이 아니면 안 센다)."""
    run = run or subprocess.run
    n = 0
    for wt, gitdir in job_worktrees(job_dir):
        common = os.path.dirname(os.path.dirname(gitdir.rstrip("/")))   # <repo>/.git/worktrees/<name> → <repo>/.git
        try:
            r = run(["git", "--git-dir", common, "worktree", "repair", wt], capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        n += r.returncode == 0
    return n


def archived_ids():
    """보관 자리에 있는 잡 id8 집합(폴더 이름 한 번 읽기). 보관 자리가 없으면 빈 집합, 못 읽으면 None."""
    try:
        names = os.listdir(jobs_archive_dir())
    except FileNotFoundError:
        return set()
    except OSError:
        return None
    return {n for n in names if BG_ID_RE.match(n)}


# 보관 자리 세션 행 캐시 — `{"key": (보관 자리, mtime_ns), "rows": [...]}`. 보관 자리 폴더의 mtime 은 잡이 들고
# 날 때(옮기기·되돌리기)만 바뀐다. 이름 고치기(`rename_session`)는 그 아래 잡 폴더만 바꿔 캐시가 옛 이름을 낼 수 있다 —
# 후보 목록의 표시 이름일 뿐이라 받아들인다(sid·cwd 는 바뀌지 않는다).
_ARCHIVED_ROWS = {"key": None, "rows": []}


def _ms(iso):
    try:
        return str(int(_dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp() * 1000))
    except (TypeError, ValueError):
        return ""


def archived_agent_rows():
    """보관 자리 잡들을 `claude agents --json --all` 행 꼴(`parse_agents` 키)로 — 끝난 세션이라 `pid` 는 비었다.
    `claude agents` 는 `jobs/` 만 보므로, 끝난 세션을 후보로 싣는 자리(`/code` 받는 쪽 목록)가 이것을 덧붙인다.
    `jobs/` 에도 있는 id 는 뺀다(그쪽 행이 이긴다). 못 읽는 잡은 건너뛴다. 보관 자리를 못 읽으면 빈 목록.

    값: 보관 자리 state.json 을 전부 읽는다 — 2,546개 25MB 를 읽고 푸는 데 약 80ms(2026-11-27 hp 실측, 페이지 캐시가 찬
    때). 그래서 보관 자리 폴더 mtime 으로 캐시해 잡이 들고 나지 않은 동안은 다시 안 읽는다."""
    ad = jobs_archive_dir()
    try:
        key = (ad, os.stat(ad).st_mtime_ns)
    except OSError:
        return []
    if _ARCHIVED_ROWS["key"] != key:
        rows = []
        try:
            names = sorted(n for n in os.listdir(ad) if BG_ID_RE.match(n))
        except OSError:
            names = []
        for n in names:
            try:
                with open(os.path.join(ad, n, "state.json"), encoding="utf-8") as f:
                    s = json.load(f)
            except (OSError, ValueError):
                continue
            if not isinstance(s, dict):
                continue
            rows.append({"id": n, "sid": str(s.get("sessionId") or ""), "name": str(s.get("name") or ""),
                         "kind": BG_KIND, "cwd": str(s.get("cwd") or ""), "state": str(s.get("state") or ""),
                         "status": "", "pid": "", "startedAt": _ms(s.get("createdAt"))})
        _ARCHIVED_ROWS.update(key=key, rows=rows)
    jd = jobs_dir()
    return [r for r in _ARCHIVED_ROWS["rows"] if not os.path.isdir(os.path.join(jd, r["id"]))]


# 끝난 세션을 `jobs/` 에서 되찾을 때 쓰는 신선도 창(이슈 #378). `owned_bg_ids`
# (tracker.py)의 7일과 같은 값·같은 이유다 — id8 은 세션 uuid 앞 8자라 재사용이
# 원리적으로 가능한데 이 디렉토리는 영구히 남는다(실측 2026-09-07: 540개 중
# 349개가 7일 밖). 창이 없으면 오타 난 `--bg` 가 옛 작업 디렉토리와 맞는 순간
# 200 「붙였다」가 나가고, 그 반년 전 시작 시각이 `created` 로 들어가
# 회차 경계(`commits_in_session`)가 통째로 어긋난다.
JOBS_FRESH_DAYS = 7


# `claude agents` 상태 어휘 — 화면(issues·console)이 같은 글자를 봐야
# '끝났다'의 판정이 갈리지 않는다. **화이트리스트로 쓴다**: 모르는 상태를
# 끝난 것으로 접으면 일하는 세션이 정리 대상이 된다(console._finished 주석).
BG_KIND = "background"
DONE_STATE = "done"


def finished(rows):
    """정리 대상 — 끝난 **백그라운드** 세션 행 목록. `rows` 는 `parse_agents`
    형태의 순회 가능한 모음(list 또는 `dict.values()`).

    판정 SOT 를 여기 둔 이유는 **보는 곳이 둘 이상**이라서다: 화면
    (`console._finished`)과 무인 정리(`batch.sweep_finished`)가 같은 글자를
    봐야 '보인 것'과 '지워지는 것'이 갈리지 않는다.

    판정은 **화이트리스트**다(`state == "done"`). 블랙리스트(`not in
    (working, blocked)`)로 쓰면 모르는 상태가 전부 '끝난 것'이 된다 —
    `parse_agents` 는 형식이 바뀌어도 화면이 안 깨지게 `state` 를 `""` 로
    채우고, CLI 가 상태를 하나 더 추가하면(기동 직후 `starting` 류) 그 관용이
    곱해져 **일하는 세션을 쓸어간다**. 모르는 것은 안 죽인다. 다른 PC 의 세션(`pc`, 이슈 #20676)은 고르지 않는다 — 닿는 PC 의 것은 무인 정리가
    `batch._sweep_rows` 로 그 칸을 비워 넘긴다."""
    return [a for a in rows
            if a.get("kind") == BG_KIND and a.get("state") == DONE_STATE and not a.get("pc")]


def in_flight(job):
    """잡 상태(`state.json` dict)에 턴이 끝난 뒤에도 남은 일이 있나 — 도는 배경 명령·subagent·모니터(`tasks`)나 줄 선 글(`queued`). 순수.
    그 일이 끝나면 CLI 가 세션을 깨우므로, `state` 가 `done` 이어도 일을 마친 세션이 아니다(이슈 #20818)."""
    flight = job.get("inFlight") if isinstance(job, dict) else None
    return isinstance(flight, dict) and bool(flight.get("tasks") or flight.get("queued"))


def is_bg_id(value):
    return bool(BG_ID_RE.match(value or ""))


def slugify(prompt):
    s = re.sub(r"[^a-zA-Z0-9]+", "-", prompt).strip("-").lower()
    return s[:20].strip("-") or "run"


def session_name(seq, prompt):
    """발사 라벨. tmux 시절엔 **세션 이름**이라 실행에 쓰였지만, bg 전환 뒤로는
    화면·DB 표시용 문자열일 뿐이다(실행 키는 bg id). 형식을 그대로 둔 건 옛
    세션 행과 같은 얼굴로 보이게 하려는 것 — 목록에서 둘이 섞여 보인다."""
    return f"subexec-{seq}-{slugify(prompt)}"


# 이슈 세션 표시 이름(이슈 #1208·#1225) — `#N [R-k/n ]K회 제목`. agent view 는 오른쪽이
# 잘리므로 판 위치·회차를 **앞에** 둔다(끝에 붙이던 시절엔 긴 제목에 가려 안 보였다).
# 판 위치 앞의 R 은 사슬 출발 이슈 번호다 — `3/3` 만으로는 어느 사슬인지 모른다(#1225).
# 상한은 접두까지 넣은 최종 이름에 건다 — 옛 `f"{seq} {title}"[:40]` 뒤에 커밋 훅이
# `#N ` 을 덧붙여 40자를 넘긴 이름이 353개였다. 이어달리기(claude-plugin lib/relay.py)가
# 같은 꼴을 읽어 회차만 올리므로 꼴을 바꾸면 그쪽 `_ISSUE_NAME` 도 같이 바꿔라.
# 판 장부가 있는 이슈는 `#N 판k/n K회 판제목` 꼴이다(이슈 #1994) — 판이 사슬 위치·이슈 제목을 이긴다.
DISPLAY_LIMIT = 40
_CHAIN_MARK = re.compile(r"\A\[\d+/\d+\]\s*")


def cut_words(text, room):
    """room 자 안으로 자른다 — 단어 중간(`… — HT`)에서 끊기지 않게 앞쪽 절반 안에
    공백이 있으면 거기서 끊고, 끝에 매달린 구두점을 턴다."""
    text = (text or "").strip()
    if room <= 0:
        return ""
    if len(text) <= room:
        return text
    s = text[:room]
    i = s.rfind(" ")
    if not text[room].isspace() and i >= room // 2:     # 자른 자리가 단어 끝이면 그대로 둔다
        s = s[:i]
    return s.rstrip(" —–-:·,(/[「<|")


def issue_display(issue_no, title, session_no, chain_pos=None, limit=DISPLAY_LIMIT, chain_root=None, pan=None):
    """이슈 세션의 `claude --name`.

    chain_pos: (k, n) — 사슬에서 몇 번째 판인지. n < 2 거나 None 이면 안 붙인다.
    붙일 땐 제목 앞의 손 표기 `[k/n]` 을 뗀다(같은 정보가 두 번 서지 않게).
    chain_root: 사슬 출발 이슈 번호(`tracker.chain_root_id`) — 판 위치 앞에 `R-` 로 선다.
    모르면(None) 출발 번호 없이 옛 꼴 `k/n판` 으로 둔다 — 이어달리기가 아직 출발 번호를 안 주는
    관제소에 물었을 때다.
    session_no: 이 이슈의 몇 번째 세션인지 — 1 이어도 쓴다(`1회`).
    pan: (k, n, 판 제목) — 판 장부의 지금 판(이슈 #1994). 주면 `#N 판k/n K회 <판 제목>` 이고 chain_pos·
    chain_root·이슈 제목은 쓰지 않는다(판이 이긴다). 판 제목이 비면 이슈 제목을 쓴다.

    >>> issue_display(1148, "[5/7] 중계 v1 P3 구현", 2, (5, 7), chain_root=1144)
    '#1148 1144-5/7 2회 중계 v1 P3 구현'
    >>> issue_display(1202, "142서버 타워 대체 디스크 이전", 16)
    '#1202 16회 142서버 타워 대체 디스크 이전'
    >>> issue_display(1989, "사이트별 납품 한눈에 보기", 11, pan=(3, 3, "외부 지원 사이트"))
    '#1989 판3/3 11회 외부 지원 사이트'
    """
    head = f"#{int(issue_no)}"
    title = (title or "").strip()
    if pan:
        head += f" 판{int(pan[0])}/{int(pan[1])}"
        title = (pan[2] or "").strip() or title
    elif chain_pos and chain_pos[1] >= 2:
        k, n = int(chain_pos[0]), int(chain_pos[1])
        head += f" {int(chain_root)}-{k}/{n}" if chain_root else f" {k}/{n}판"
        title = _CHAIN_MARK.sub("", title)
    head += f" {max(int(session_no), 1)}회"
    rest = cut_words(title, limit - len(head) - 1)
    return f"{head} {rest}" if rest else head


# `claude --effort` 허용 값(2026-08-16 `claude --help` 실측) — CLI 계약이라 여기
# 둔다. 발사 카드 select(defaults.SESSION_EFFORT_OPTIONS — issues 는 재수출)·
# /settings 의 `launch.effort` 옵션·build_argv 검증이 전부 이 튜플에서 파생된다
# — 목록을 둘로 가르면 select 와 ssh 경계 검증이 갈린다.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

# `claude --permission-mode` 중 발사 카드가 고를 수 있는 값(이슈 #197). CLI 는
# acceptEdits·auto·bypassPermissions·manual·dontAsk·plan 을 받지만(2026-08-27
# `claude --help` 실측) 여기 여는 건 **plan 하나**다 — "이 이슈는 설계까지만"
# 이라는 표기 겸 강제가 목적이지 권한 정책 일반을 카드에 여는 게 아니다.
# bypassPermissions 는 이미 skip_perms(`--dangerously-skip-permissions`)가
# 맡는다. `--bg` 와의 조합은 실측(발사→done→stop 정상)으로 확인했다.
PERM_MODES = ("plan",)

# `claude --model` 중 발사 경로가 고를 수 있는 값. **effort·perm_mode 와 같은
# 자리에 둔다** — 셋 다 ssh 경계를 넘어 원격 셸 커맨드의 인자가 되는데, 여기
# 있기 전까지 model 만 `build_argv` 를 무검증으로 통과했다(effort 는 ValueError,
# model 은 그대로). 화면 검증(`defaults.SESSION_MODELS`)이 유일한 그물이었고,
# 화면을 안 지나는 호출부가 생기면 그물이 0겹이 된다 — 이슈 #477 3항이
# 배치 잡에 model 칸을 열면서 그 경로가 하나 늘었다.
#
# **목록을 늘릴 땐 `claude --help` 로 별칭을 실측하고 이 주석에 날짜를 남겨라.**
# 여기 없는 값은 화면에도 안 뜨고 발사도 안 된다(`defaults` 의 assert 가 두
# 목록이 갈리는 것을 부팅에서 막는다). 2026-09-12 기준 이 세 개는 기존
# `defaults.SESSION_MODEL_OPTIONS` 에서 그대로 옮겨 온 값이다 — 새 별칭을
# 추측으로 더하지 않았다(그 세션의 PATH 에 claude CLI 가 없어 못 쟀다).
MODELS = ("opus", "sonnet", "fable")

# 짧은 부름(`-p`)과 subagent 가 고르는 모델. haiku 는 여기에만 둔다 — `MODELS` 에 넣으면 발사 경로와 팀 서버가 받는 값까지 넓어진다.
SHORT_MODELS = ("haiku", "sonnet", "opus", "fable")

# 짧은 부름의 금액 상한에 곱하는 단가 배수(sonnet 상한 기준 — haiku 는 더 싸지만 상한을 줄이지 않는다).
COST = {"haiku": 1, "sonnet": 1, "opus": 2, "fable": 4}


def short_budget(base, model):
    """금액 상한 글 `base` 에 모델의 단가 배수를 곱한 것. 배수가 1 이면 글자 그대로다(argv 가 지금과 같게)."""
    n = COST.get(model, 1)
    return base if n == 1 else f"{float(base) * n:g}"


# 오래 생각하는 단계 — 짧은 부름의 시한을 늘린다
SLOW_EFFORTS = ("high", "xhigh", "max")


def short_limit(base, effort):
    """시한(초) `base` 를 effort 에 맞춘 것. 오래 생각하는 단계면 두 배, 아니면 그대로다."""
    return base * 2 if effort in SLOW_EFFORTS else base


def effort_args(effort):
    """짧은 부름의 `--effort` 인자. 빈 글과 "-" 는 모델 기본이라 안 붙인다. 목록 밖은 ValueError — ssh 너머 셸의 인자가 된다."""
    if effort in ("", "-"):
        return []
    if effort not in EFFORT_LEVELS:
        raise ValueError(f"effort 값이 아니다: {effort!r}")
    return ["--effort", effort]


def build_argv(prompt, seq, cwd="~", model=None, once=False, display="",
               effort=None, skip_perms=False, perm_mode=None, resume=None,
               extra_env=None, allow=None, agent=None, sid=None, shut=None):
    """발사 argv. 반환 (argv, 이름) — 이름은 display, 비면 label.

    argv = SSH + [wrapper, label, b64prompt, cwd, model('-'=기본), mode,
    b64display('-'=없음), effort('-'=기본), perms('skip'|'plan'|'shut'|'-'),
    resume('-'=이어 띄우기 아님)]. 인자에 공백이 없어야 한다(ssh 가 argv 를
    공백으로 join 해 원격 셸에 넘긴다) — 그래서 프롬프트와 표시 이름은 b64 로 싣는다.

    resume(이슈 #746 P23): 멈춘 세션을 이어 띄울 **전체 세션 UUID**. None 이면
    '-'(이어 띄우기 아님, 여느 발사). `RESUME_SID_RE` 밖 값(8자 id 포함)은
    ValueError — 이 문자열도 ssh 경계를 넘는다(effort·model 과 같은 논거).
    resume 이 채워지면 `cwd` 도 `RESUME_CWD_RE`(절대경로, 영문·숫자·`._@+-/`
    만)를 통과해야 한다(판정 P50·P52) — 이 값은 CLI 세션 행에서 온 외부
    입력이라 검증 없이는 ssh 경계를 그대로 넘는다. resume 이 아닌 호출은 이
    검증이 없다(`"~"` 등 옛 cwd 관용을 그대로 받는다).
    이 슬롯이 채워지면 wrapper 는 model·mode·display·effort·perms 슬롯을 전부
    무시하고 `--bg --resume <uuid> <prompt>` 만 실행한다(스파이크 실측: 그
    슬롯들이 뭐가 됐든 하나라도 실제 플래그로 번역되면 저장된 옵션 대신 그
    값이 이겨 새 id 의 사본이 뜬다) — 그래서 호출부(`dispatch.resume_claude`)는
    이 슬롯 말고 나머지를 전부 기본값으로 둔다.

    계정 문맥(이슈 #1163, `claudedirs.account`) 안이면 `SSH` 다음에 `CLAUDE_CONFIG_DIR=<dir>` 한
    낱말이 끼어든다(로컬 길은 `eval "$*"` 가, ssh 길은 원격 셸이 명령 env 로 읽는다). 문맥이
    없으면 argv 는 위 꼴 그대로다. `stop_argv`·`agents_argv` 도 같다.

    perms 슬롯은 하나다 — skip_perms 와 perm_mode 는 **상호 배타**라 같은 자리를
    나눠 쓴다(인자 수가 안 늘어 옛 wrapper 와 호환). 둘 다 주면 ValueError:
    한쪽을 조용히 이기게 하면 plan 을 고른 세션이 권한 생략으로 뜬다.

    model: `claude --model` 값. None·''·'-' 이면 '-' 를 보내고 wrapper 가
    플래그를 안 붙인다(계정 기본 모델). 그 밖은 MODELS 안이어야 하고 밖이면
    ValueError — effort 와 같은 논거다(ssh 경계를 넘는 문자열).
    effort: `claude --effort` 값. None 이면 '-'(플래그 없음 = 세션 기본).
    EFFORT_LEVELS 밖 값은 ValueError — 이 문자열은 ssh 경계를 넘어 원격 셸
    커맨드에 실리므로, 허용 목록 검증을 폴백으로 접지 않고 여기서 끊는다
    (bg id 의 stop_argv 와 같은 논거).
    skip_perms: True 면 wrapper 가 `--dangerously-skip-permissions` 를 붙인다.
    perm_mode: `claude --permission-mode` 값(PERM_MODES 안). None 이면 없음.
    once=False(기본) → mode `bg`: 백그라운드 에이전트. 사람이 이어서 말을 걸
    수 있고 `claude agents` 에 뜬다. 턴이 끝나도 프로세스는 남는다(실측 RSS
    ~390MB) — 정리는 `claude stop`.
    once=True → mode `once`: `claude -p` 비대화 1턴. 끝나면 프로세스가 사라져
    아무것도 안 남는다. **사람이 말 걸 일이 없는 자동 발사**(회의록·메모 정리)
    가 이걸 쓴다 — 그런 세션까지 bg 로 띄우면 하루에도 몇 개씩 done 에이전트가
    쌓여 메모리를 먹는다(타워 OOM 이력).
    display: `claude --name` — `claude agents` 목록에 뜨는 이름. 비면 wrapper 가
    label 로 폴백해, 어떤 경로로 뜬 세션이든 최소한 subexec-* 로는 식별된다.
    반환 이름은 실제 `claude --name` 이다(display, 비면 wrapper 폴백 label — 이슈 #1994). wrapper 인자
    자리의 label 은 그대로 subexec-* 다. 호출부는 이 반환 이름을 세션 행(`tmux` 칸)·원장(`via`)에 적으므로
    콘솔·`claude agents`·DB 의 이름이 같다.

    WRAPPER·cwd 의 `~` 는 ssh 가 원격 셸 커맨드로 join 할 때 확장된다(비대화
    셸도 tilde 확장을 한다). 그래서 wrapper 는 절대경로를 수신한다.

    extra_env(이슈 #1159, 열린 결정 2): 세션 env 사전. 주면 열 번째 자리
    b64env(JSON 객체의 base64)를 더하고 wrapper 가 `--settings` 의 `env` 칸으로 합친다(빈 사전이면 칸 없이
    `--settings` 만 간다). None(기본)이면 자리를 안 붙여 argv 가 지금과 같다.
    **resume 과 함께 주는 것은 저장된 옵션이 없는 세션의 첫 이어 띄우기에만이다**(이슈 #20544 — 관제소 밖 터미널
    세션, 실측: 같은 번호로 이어진다). 저장된 옵션이 있는 세션에 주면 그 플래그가 이겨 사본이 뜬다.

    allow(이슈 #20743): once 세션에 열어 줄 허용 규칙(`Read(//자리/**)` 꼴 글의 목록). 주면 열한 번째 자리 b64allow 로 싣고
    wrapper 가 `--settings` 의 `permissions.allow` 로 넘긴다. 비면 자리를 안 붙인다. once 가 아니면 ValueError.

    agent·sid(이슈 #20731): once 세션의 `claude --agent`(에이전트 정의 이름)와 `--session-id`(전체 UUID) — 열두·열세 번째 자리다. 띄우는
    쪽이 번호를 먼저 정해 두면 뜬 세션의 기록을 시각으로 짝짓지 않는다. 둘은 함께 주고, once 가 아니면 ValueError 다.

    shut(이슈 #20792): once 세션을 `allow` 의 규칙 안에 가둔다. 값은 여는 폴더의 절대경로 목록이고, 한 줄에 하나씩 적어 base64 로 열네 번째 자리에
    싣는다(한글이나 공백이 든 경로도 간다). 세션은 거기 든 것을 규칙 없이도 읽으니 비밀값이 있는 폴더를 주지 않는다.
    `allow` 만으로는 더하기뿐이라 사람의 전역 설정(auto 모드, 허용 규칙, MCP)이 합쳐진다. perms 자리에는 `shut` 을 적는다 — 이 자리를 모르는
    옛 wrapper(`~/bin` 은 배포나 사람이 따로 깐다)가 열린 채 띄우지 않고 거절한다. 그래서 `skip_perms`·`perm_mode` 와는 함께 못 준다."""
    if model not in (None, "", "-") and model not in MODELS:
        raise ValueError(f"model 값이 아니다: {model!r}")
    if effort is not None and effort not in EFFORT_LEVELS:
        raise ValueError(f"effort 값이 아니다: {effort!r}")
    if perm_mode is not None and perm_mode not in PERM_MODES:
        raise ValueError(f"permission-mode 값이 아니다: {perm_mode!r}")
    if perm_mode and skip_perms:
        raise ValueError("perm_mode 와 skip_perms 는 함께 줄 수 없다")
    if resume is not None and not RESUME_SID_RE.match(resume):
        raise ValueError(f"resume 대상이 전체 세션 UUID 꼴이 아니다: {resume!r}")
    if resume is not None and not RESUME_CWD_RE.match(cwd):
        raise ValueError(f"resume cwd 가 안전한 절대경로 꼴이 아니다: {cwd!r}")
    if extra_env is not None and not (isinstance(extra_env, dict) and all(
            isinstance(k, str) and isinstance(v, str) for k, v in extra_env.items())):
        raise ValueError(f"세션 env 는 글→글 사전이다: {extra_env!r}")
    if allow and (not once or resume is not None):
        raise ValueError("허용 규칙은 once 발사에만 싣는다")
    if allow and not (isinstance(allow, (list, tuple)) and all(isinstance(r, str) and r for r in allow)):
        raise ValueError(f"허용 규칙은 글의 목록이다: {allow!r}")
    if (agent or sid) and (not once or resume is not None or not AGENT_RE.match(agent or "") or not RESUME_SID_RE.match(sid or "")):
        raise ValueError(f"에이전트와 세션 번호는 once 발사에 함께 싣는다: {agent!r} {sid!r}")
    if shut is not None and (not once or resume is not None or not allow or skip_perms or perm_mode):
        raise ValueError("가둔 발사는 허용 규칙을 준 once 에만 있고 권한 모드를 따로 받지 않는다")
    if shut is not None and not (isinstance(shut, (list, tuple)) and shut and all(
            isinstance(d, str) and re.fullmatch(r"/[^\n\0]+", d) for d in shut)):
        raise ValueError(f"가둘 폴더가 절대경로의 목록이 아니다: {shut!r}")
    b64 = base64.b64encode(prompt.encode("utf-8")).decode("ascii")
    label = session_name(seq, prompt)
    argv = SSH + claudedirs.env_prefix() + [
        WRAPPER, label, b64, cwd, model or "-",
        "once" if once else "bg",
        base64.b64encode(display.encode("utf-8")).decode("ascii")
        if display else "-",
        effort or "-",
        "shut" if shut else "skip" if skip_perms else (perm_mode or "-"),
        resume or "-"]
    if extra_env is not None:
        env_json = json.dumps(extra_env, ensure_ascii=False, separators=(",", ":"))
        argv.append(base64.b64encode(env_json.encode("utf-8")).decode("ascii"))
    if allow or agent:
        if extra_env is None:
            argv.append("-")
        argv.append(base64.b64encode(json.dumps(list(allow), ensure_ascii=False).encode("utf-8")).decode("ascii") if allow else "-")
    if agent or shut:
        argv += [agent or "-", sid or "-"]
    if shut:
        argv.append(base64.b64encode("\n".join(shut).encode("utf-8")).decode("ascii"))
    return argv, display or label


def parse_bg_id(out):
    """발사 출력에서 bg id. 못 찾으면 빈 문자열 — 호출자는 이걸 '떴는지 알 수
    없다'로 다뤄야 한다(옛 wrapper 가 아직 ~/bin 에 깔려 tmux 를 띄웠다면 이
    줄이 안 나온다. 그때 '성공'으로 접으면 조작 불가능한 세션이 기록된다)."""
    m = _BG_LINE.search(out or "")
    return m.group(1) if m else ""


# 이어 띄우기 출력의 id8(이슈 #746 P41, 스파이크 Task 3 (g) 실측 문구 그대로) —
# 「woke session <id8> with its saved options (…)」. resume 은 새 bg id 를 발급받는
# 게 아니라(같은 세션을 잇는다) `backgrounded ·` 줄이 안 나온다 — 그래서
# `parse_bg_id` 로는 못 잡는다(P5/P6 의 "발사는 기록된다"를 지키려면 이 출력
# 전용 파서가 따로 있어야 한다).
_WOKE_LINE = re.compile(r"woke session ([0-9a-f]{8})\b")


def parse_woke_id(out):
    """이어 띄우기 출력에서 깨운 세션의 id8. 못 찾으면 빈 문자열 — 호출자
    (`dispatch.resume_claude`)는 그때 실패로 접는다(판정 P43 — `session_id
    [:8]` 로 갈음하던 P41 폴백은 걷혔다: 옛 `subexec-claude-run` 사본이 resume
    슬롯을 무시하고 새 세션을 rc=0 으로 띄우는 경우를 성공으로 잘못 접었었다).
    id8 은 세션 uuid 앞 8자다(모듈 머리말)."""
    m = _WOKE_LINE.search(out or "")
    return m.group(1) if m else ""


def agents_argv(include_ended=False):
    """`claude agents --json`(include_ended=False, 기본) — 살아 있는 세션
    (대화형+백그라운드) 목록.

    **발사와 같은 머신**을 봐야 한다(tmux 시절 `sessions_cmd` 의 계약 그대로) —
    갈리면 방금 띄운 세션이 목록에 없어 "실패했나" 싶어진다. `--all`
    (include_ended=True)은 종료된 과거 세션까지 수백 건을 싣는다(실측 120건+)
    — **생존 판정엔 쓰지 않는다**, 딱 하나 이어 띄우기(`dispatch.agents_all`,
    이슈 #746 P23)가 bg id8 을 sessionId 로 풀 때만 쓴다(그 세션은 이미
    감독자가 멈춰 살아있는 목록에서 빠졌을 수 있어 `--all` 이 아니면 못 찾는다).

    **대화형 행은 실리지만 `id` 도 `state` 도 없다**(이슈 #62 실측, CLI 2.1.233:
    대화형 claude 를 띄워 두고 조회 → `{pid, cwd, kind:'interactive', startedAt,
    sessionId, name, status}`). 그래서 `parse_agents` 의 `is_bg_id(id)` 게이트가
    그 행을 통째로 버린다 — **우리 화면에 닿는 행은 결과적으로 백그라운드뿐**
    이라, `kind` 로 뭘 더 걸러 봐야 걸리는 게 없다(옛 오늘 화면 관제 카드가 그
    필터를 뺀 이유였다). 트립와이어: `parse_agents` 를 "id 없으면 pid 로" 완화하면
    이 사실이 무너진다 — 그때 대화형 행이 화면에 닿으므로, console 의 kind
    검사 3곳(종료 버튼·`_finished`·stop 라우트 403)이 유일한 방어선이 된다.
    지우지 마라."""
    return SSH + claudedirs.env_prefix() + [CLAUDE_BIN, "agents", "--json"] + (["--all"] if include_ended else [])


def parse_agents(raw):
    """agents --json → 행 목록. 깨졌거나 형태가 다르면 빈 목록.

    필요한 키(id)가 없는 항목은 버린다 — CLI 출력 형식이 바뀌어도 화면이
    깨지는 대신 '세션 없음'으로 떨어진다. 다만 **호출자는 빈 목록과 조회 실패를
    구분해야 한다**: 여기서 빈 목록을 내는 건 "물어봤는데 없다"이고, ssh 실패는
    호출자(console.live_agents)가 예외로 올린다."""
    try:
        rows = json.loads(raw or "")
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(rows, list):
        return []
    out = []
    for r in rows:
        if not isinstance(r, dict) or not is_bg_id(str(r.get("id") or "")):
            continue
        out.append({"id": str(r["id"]),
                    "sid": str(r.get("sessionId") or ""),
                    "name": str(r.get("name") or ""),
                    "kind": str(r.get("kind") or ""),
                    "cwd": str(r.get("cwd") or ""),
                    "state": str(r.get("state") or ""),
                    "status": str(r.get("status") or ""),
                    # 살았음의 판정 근거(이슈 #746 P51) — `state` 철자("done" 등)는
                    # "턴이 끝났다"일 뿐 "프로세스가 죽었다"가 아니다. CLI 가 준
                    # pid 를 문자열로 그대로 보존한다("" = 없음 = 죽었다). 막힌 채
                    # 끝난 세션은 `--all` 없는 목록에도 pid 없이 남는다(2.1.340
                    # 실측, 이슈 #2309) — 목록에 있다고 산 것이 아니다.
                    "pid": str(r.get("pid") or ""),
                    # 세션이 실제로 시작한 시각(epoch ms). `session_meta` 가
                    # 붙이기의 `created` 를 여기서 얻는다 — 안 실으면 도는
                    # 세션을 붙여도 `created` 가 '붙인 시각'으로 떨어져 회차
                    # 경계가 spec §2.1 이 금지한 방식으로 어긋난다. CLI 는
                    # 백그라운드 행에도 이 칸을 준다(실측 2026-09-07, 5/5).
                    "startedAt": str(r.get("startedAt") or "")})
    return out


def parse_tmux_ls(raw):
    """'#{session_name}|#{session_created}|#{session_attached}' 줄 → 전 세션.

    `tmux_ls_argv` 와 같은 자리에 둔다 — argv 와 그 출력 파서가 갈리면 형식을
    한쪽만 고치는 날이 온다(발사·종료 argv/파서가 여기 함께 사는 것과 같은
    이유). `console.parse_tmux_ls` 는 이 함수의 재수출이다."""
    out = []
    for line in raw.splitlines():
        parts = line.split("|")
        if len(parts) == 3 and parts[0]:
            out.append({"name": parts[0], "created": parts[1],
                        "attached": parts[2] == "1"})
    return out


# 사람이 붙는 창구의 tmux 세션 이름 — `bin/hub-term` 이 `cc-<id8>` 을 보면 그
# 이름의 세션에서 `claude attach <id8>` 을 돈다. **이 이름이 곧 '사람이 이
# 세션에 붙어 있다'는 유일한 표식이다**: 붙어 있어도 `agents --json` 은
# `kind=background`·`state=done` 그대로다(2026-08-24 실측 — 붙은 채 조회해도
# 값이 안 바뀐다). 그래서 자동 정리는 상태만 보고는 '아무도 안 본다'를 알 수
# 없고, 이 tmux 이름을 함께 봐야 한다.
_ATTACH_NAME_RE = re.compile(r"\Acc-([0-9a-f]{8})\Z")


def attached_ids(tmux_rows):
    """`cc-<id8>` 창구가 살아 있는 bg id 집합 — 사람이 붙어 있는(또는 붙으려고
    연 창구가 남아 있는) 세션.

    **붙었는지(`attached`)를 따지지 않는다.** 창구가 열려 있으면 사람이 잠시
    떼었다가 돌아오는 중일 수 있고, 그때 죽이면 읽던 결과가 사라진다. 창구는
    claude 가 끝나면 함께 사라지므로(`hub-term` 의 `tmux new -A … attach`)
    잔재로 남지 않는다."""
    out = set()
    for r in tmux_rows or ():
        m = _ATTACH_NAME_RE.match(str(r.get("name") or ""))
        if m:
            out.add(m.group(1))
    return out


def stop_argv(bg_id):
    """`claude stop <id8>`. id 형식은 호출 전에 반드시 검증한다 — 형식이 아닌
    값이 여기 들어오면 ValueError 로 끊는다(ssh 는 argv 를 원격 셸 커맨드로
    join 하므로, 검증 없는 문자열이 그대로 셸에 닿는 자리다)."""
    if not is_bg_id(bg_id):
        raise ValueError(f"bg id 형식이 아니다: {bg_id!r}")
    return SSH + claudedirs.env_prefix() + [CLAUDE_BIN, "stop", bg_id]


def stop_all_line():
    """사람이 다른 PC 의 셸에서 칠 한 줄 — 거기서 도는 배경 세션을 모두 멈춘다. 실행 파일은 그 PC 의 `PATH` 에서 찾는다(`CLAUDE_BIN` 은 관제소 PC 의 자리다).
    사람 터미널의 행에는 `id` 가 없어 안 걸린다(`agents_argv`)."""
    ids = 'import json, sys; [print(r["id"]) for r in json.load(sys.stdin) if r.get("id")]'
    return " | ".join(map(shlex.join, (["claude", "agents", "--json"], ["python3", "-c", ids], ["xargs", "-rn1", "claude", "stop"])))


def stopped_ok(out):
    """`claude stop` 출력이 '실제로 멈췄다'인지. rc 는 없는 id 에도 0 이라
    (실측) 출력으로만 판정할 수 있다."""
    return "stopped" in (out or "").lower()


def blocked_transitions(prev, cur):
    """{bg_id: state} 스냅샷 두 장 → 새로 blocked 가 된 id(정렬). 신규 등장
    blocked 도 포함한다 — 발사 후 첫 주기 안에 막힌 세션을 놓치면 안 된다.
    유지 중(blocked→blocked)은 무알림, 재전이는 다시 알림(전이 기반)."""
    return sorted(b for b, s in cur.items()
                  if s == "blocked" and prev.get(b) != "blocked")


def ended_transitions(prev, cur):
    """prev 에 있고 cur 에 없는 bg_id(정렬). blocked_transitions 와 짝이다.

    **cur 이 비면 아무것도 안 낸다.** 에이전트 데몬이 재시작하면 목록이 한
    주기 통째로 비는데, 그걸 전이로 읽으면 살아 있는 세션 전부가 '종료'로
    나가 알림 폭탄이 된다. 수집 '실패'는 호출부가 따로 막지만, 수집이
    **성공하면서 빈 목록을 주는** 경우가 남는다 — 그 구멍을 여기서 닫는다."""
    if not cur:
        return []
    return sorted(b for b in prev if b not in cur)


def tmux_ls_argv():
    """대상 머신의 tmux 세션 목록(`/sessions` 화면의 '기타 세션' 절).

    발사 경로는 이제 tmux 를 안 쓰지만, 웹 터미널(ttyd → hub-term)이 만드는
    세션은 여전히 tmux 다 — 그것들을 보여 주는 자리가 하나는 있어야 한다.
    ssh 는 argv 를 공백 join 해 원격 셸 커맨드로 넘기므로 포맷의 `|` 를 인용
    없이 보내면 원격 셸이 파이프로 해석해 목록이 **항상 비어** 보였다
    (2026-08-08 실측, 조용한 실패). 원격에서 풀리도록 여기서 한 겹 인용한다."""
    fmt = shlex.quote("#{session_name}|#{session_created}|#{session_attached}")
    return SSH + ["tmux", "ls", "-F", fmt]


def _local_iso(dt):
    """tracker 가 쓰는 표기(로컬·초 단위·오프셋 없음)로 맞춘다."""
    return dt.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def session_meta(bg_id, agents=None, days=JOBS_FRESH_DAYS):
    """붙일 세션의 메타 — `{"sid","name","started"}` 또는 None.

    ① 살아 있는 목록(`dispatch.agents()` 결과) ② 없으면 CLI 가 남긴
    `~/.claude/jobs/<id8>/state.json`. **둘 다 없으면 None** 이고 부르는 쪽은
    붙이기를 거절한다 — id8 은 세션 uuid 앞 8자라 재사용이 원리적으로
    가능하고, 확인 못 한 id 를 붙이면 남의 세션이 이슈 이력에 실린다.

    **②에만 `days` 일 창을 건다**(`owned_bg_ids` 와 같은 7일, spec §2.2 3항).
    ①에는 창이 없다 — 지금 돌고 있는 세션은 얼마나 오래 떠 있었든 붙일 수
    있어야 한다. 죽은 세션만 신선도가 필요하다: `jobs/` 는 영구히 남아,
    오타 난 `--bg` 가 옛 디렉토리와 맞으면 반년 전 시작 시각이 `created` 로
    들어가 회차 경계가 통째로 어긋난다. **창을 판정할 수 없는 state.json
    (`createdAt` 이 없거나 못 읽는 값)도 거절**이다 — 신선도 확인 실패는
    확인 실패이고, 이 판의 방향은 fail-closed 다(spec §2.4). 라이브 539개는
    전부 문자열 ISO 라 이 갈래에 걸리는 실데이터는 없다(실측 2026-09-07).

    `started` 는 **로컬** 시각이다. 두 출처의 표기가 다르다 — 목록은 epoch
    ms(`'1788737764988'`), state.json 은 UTC ISO(`'…Z'`). 그대로 넣으면 회차
    경계(`commits_in_session`)가 9시간 어긋난다."""
    if not BG_ID_RE.match(bg_id or ""):
        return None
    a = (agents or {}).get(bg_id)
    if a:
        started = ""
        # **빈 값을 0 으로 접으면 안 된다**(최종 리뷰 Important 3). `or 0` 은
        # 「시작 시각 모름」을 1970-01-01 로 바꾸는데, 그 문자열은 **참**이라
        # `attach_session` 의 `meta.get("started") or _now()` 폴백이 안 걸린다.
        # 그러면 `created` 가 1970 으로 박혀 ① `sessions_for` 의
        # `ORDER BY created DESC` 에서 가장 새 세션이 회차 1 로 뒤집히고
        # ② 회차 카드가 1970 을 그리고 ③ `commits_in_session` 의 경계가
        # 1970 부터라 다음 회차 전의 커밋을 통째로 삼킨다(spec §2.1 금지).
        # `parse_agents` 가 없는 키를 `""` 로 정규화하므로 드문 갈래도 아니다.
        # 아래 jobs 갈래(`raw = s.get("createdAt") or ""` + `if raw:`)와 같은
        # 모양으로 맞춘다 — 저쪽은 부재를 fail-closed 로 다루는데 이쪽만
        # 1970 으로 바꾸고 있었다.
        raw = a.get("startedAt") or ""
        if raw:
            try:
                started = _local_iso(_dt.datetime.fromtimestamp(
                    int(raw) / 1000, _dt.timezone.utc))
            except (TypeError, ValueError):
                started = ""
        return dict(sid=a.get("sid") or "", name=a.get("name") or "",
                    started=started)
    try:
        s = mirror.read_json(job_path(bg_id, "state.json"))
    except (OSError, ValueError):
        return None
    if not isinstance(s, dict):
        return None
    started = ""
    raw = s.get("createdAt") or ""
    if raw:
        try:
            started = _local_iso(_dt.datetime.fromisoformat(raw))
        except (TypeError, ValueError):
            # createdAt 이 문자열이 아니면(JSON 정수 등) fromisoformat 이
            # TypeError 를 던진다 — ValueError 만 잡으면 그대로 크래시한다
            # (코드리뷰 Important 1, 실측: createdAt=12345 → 미포착 TypeError).
            # 바로 위 agents 경로(330행)와 같은 폭으로 맞춘다.
            started = ""
    # 신선도 창 — `owned_bg_ids` 와 같은 관용구다(지금에서 days 를 뺀 로컬 ISO
    # 문자열과 대소 비교. 두 값 모두 '%Y-%m-%dT%H:%M:%S' 로 자리수가 같다).
    since = (_dt.datetime.now()
             - _dt.timedelta(days=days)).isoformat(timespec="seconds")
    if not started or started < since:
        return None
    return dict(sid=s.get("sessionId") or "", name=s.get("name") or "",
                started=started)


_ISSUE_TAG = re.compile(r"\A#\d+\s+")


def rename_session(bg_id, issue_no, jobs_dir=None, *, here=False):
    """세션 목록에 이슈를 드러낸다 — `state.json` 의 `name` 앞에 `#N ` 을 박는다.

    **비지원 경로다.** 이 파일은 CLI 소유이고 우리는 읽기만 하는 것이 원칙인데,
    세션 picker 가 이슈를 담을 수 있는 자리가 이름 하나뿐이라(임의 메타데이터를
    붙이는 길이 없다) 여기만 예외로 연다. 실측(2026-09-07): 쓰면 즉시
    `claude agents --json` 에 반영된다.

    `nameSource` 를 'user' 로 함께 박는다 — 'auto' 면 harness 가 제목을 다시
    지어 우리가 쓴 이름을 덮는다.

    실패는 삼키고 False 를 낸다. 이름이 안 붙는 것과 연결이 없는 것은 다르다 —
    붙이기 자체는 이미 DB 에 남았다. **이미 그 이름이면 파일을 안 건드리고
    True** 다(`strip_issue_tag` 와 같은 계약) — 커밋 훅이 `[#N]` 커밋마다
    붙이기를 부르므로 무조건 쓰면 남의 파일을 하루에도 수십 번 갈아 끼운다. 다른 PC 의 세션이면 거기에 시킨다(`_by_errand`)."""
    if not BG_ID_RE.match(bg_id or ""):
        return False
    if not jobs_dir and not here and (got := _by_errand("rename_session", bg_id, issue_no=issue_no)) is not ...:
        return got
    # 인자가 없으면 보관 자리까지 본다(`job_here`, 이슈 #2134) — 인자를 준 부름은 그 폴더만이다.
    path = os.path.join(jobs_dir, bg_id, "state.json") if jobs_dir else job_here(bg_id, "state.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return False
    try:
        old_name = state.get("name") or bg_id
        base = _ISSUE_TAG.sub("", old_name).strip()
        want = f"#{int(issue_no)} {base}".strip()
    except (AttributeError, TypeError, ValueError):
        # 읽기만 감싸면 **변환**이 가드 밖으로 샌다 — 셋 다 미포착 크래시였다
        # (코드리뷰 Important 1, 실측): issue_no 가 숫자가 아니면 int() 가
        # ValueError/TypeError, name 이 문자열이 아니면 sub() 가 TypeError,
        # 최상위 JSON 이 dict 가 아니면 get() 이 AttributeError 다. 셋 다
        # "실패는 삼키고 False" 계약(위 docstring)을 깨고 부르는 쪽으로 샜다.
        # 바로 위 session_meta 의 변환 가드(345행)와 같은 폭으로 맞춘다.
        return False
    # **이미 그 이름이면 파일을 안 건드린다**(최종 리뷰 Important 4). 짝인
    # `strip_issue_tag` 가 "뗄 접두가 없으면 파일을 안 건드리고 True" 인 것과
    # 같은 모양이다 — 남의 파일이라 이유 없는 쓰기를 안 하는 것이 원칙이다.
    # 손 행동일 땐 사치였지만 커밋 훅(Task 5)이 `[#N]` 커밋마다 붙이기를
    # 부르면서 **커밋마다** 도는 자리가 됐다: 하루에도 수십 번 남의 state.json
    # 을 통째로 갈아 끼우고, 그때마다 우리 `json.load()` 와 `os.replace()`
    # 사이에 떨어진 CLI 의 쓰기가 사라진다(read-modify-write 유실 창).
    # `nameSource` 까지 보는 이유: 이름만 같고 출처가 'auto' 면 harness 가
    # 제목을 다시 지어 우리 이름을 덮는다 — 그 상태는 "이미 됐다"가 아니다.
    if want == old_name and state.get("nameSource") == "user":
        return True
    state["name"] = want
    state["nameSource"] = "user"
    return _write_state(path, state)


def set_session_name(bg_id, name, jobs_dir=None):
    """세션 이름을 `name` 으로 통째로 바꾼다 — 일반 대화(이슈 #20544)에 붙은 세션은 `#번호` 접두가 아니라 대화 이름을 쓴다.
    쓰기·실패 계약은 `rename_session` 과 같다(실패는 삼키고 False, 이미 그 이름이면 파일을 안 건드리고 True). 빈 이름은 False."""
    name = (name or "").strip()
    if not name or not BG_ID_RE.match(bg_id or "") or not jobs_dir and _away(bg_id):
        return False
    path = os.path.join(jobs_dir, bg_id, "state.json") if jobs_dir else job_here(bg_id, "state.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError, TypeError):
        return False
    if not isinstance(state, dict):
        return False
    if state.get("name") == name and state.get("nameSource") == "user":
        return True
    state["name"] = name
    state["nameSource"] = "user"
    return _write_state(path, state)


def _read_respawn_flags(bg_id, where=None):
    """`(경로, state, respawnFlags)` — 못 읽으면 None. 잡 파일이 없거나 JSON 이 아니거나 최상위가 dict 가 아니거나
    `respawnFlags` 가 문자열 리스트가 아니면 전부 None(fail closed). `where` 는 자리를 찾는 함수(기본 `job_path`)다."""
    path = (where or job_path)(bg_id, "state.json")
    if path is None:
        return None
    try:
        state = mirror.read_json(path)
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    flags = state.get("respawnFlags")
    if not isinstance(flags, list) or not all(isinstance(x, str) for x in flags):
        return None
    return path, state, flags


def _flag_span(flags, i, name):
    """`flags[i]` 가 `name` 플래그면 `(값, 차지한 칸 수, 등호 꼴인가)`, 아니면 None. 값이 없거나 다음 칸이 또 다른
    플래그(`-` 로 시작)면 값은 None 이고 1칸만 차지한다."""
    f = flags[i]
    if f == name:
        if i + 1 < len(flags) and not flags[i + 1].startswith("-"):
            return flags[i + 1], 2, False
        return None, 1, False
    if f.startswith(name + "="):
        return f[len(name) + 1:], 1, True
    return None


def respawn_opts(bg_id):
    """멈춘 세션이 깨어날 때 쓸 모델·effort — `state.json` 의 `respawnFlags` 에서 `--model`·`--effort` 만 읽는다
    (`--x v`·`--x=v` 두 꼴). `{"model": str|None, "effort": str|None}`, 못 읽으면 None. 같은 플래그가 둘이면 첫 값.
    비지원 경로 읽기다(`rename_session` 과 같은 예외, 이슈 #20061)."""
    got = _read_respawn_flags(bg_id)
    if got is None:
        return None
    flags = got[2]
    out = {}
    for key, name in (("model", "--model"), ("effort", "--effort")):
        out[key] = None
        i = 0
        while i < len(flags):
            span = _flag_span(flags, i, name)
            if span is not None:
                out[key] = span[0]
                break
            i += 1
    return out


def _with_pair(flags, name, value):
    """`flags` 에서 `name` 짝을 `value` 로 바꾼 새 리스트. 있으면 첫 자리에서 그 꼴(`--x v`·`--x=v`)로 값만 바꾸고
    같은 플래그의 둘째 이후는 지운다. 없으면 `value` 가 있을 때 끝에 `[name, value]` 를 붙인다. `value` 가 None 이면 짝을 지운다."""
    out, seen, i = [], False, 0
    while i < len(flags):
        span = _flag_span(flags, i, name)
        if span is None:
            out.append(flags[i])
            i += 1
            continue
        _val, width, eq = span
        i += width
        if seen or value is None:
            continue
        seen = True
        out.extend([f"{name}={value}"] if eq else [name, value])
    if not seen and value is not None:
        out.extend([name, value])
    return out


def set_respawn_opts(bg_id, model, effort, *, here=False):
    """멈춘 세션의 저장 옵션에서 `--model`·`--effort` 두 짝만 고친다 — 나머지 플래그와 `state.json` 의 다른 칸은 그대로.
    `None` 은 그 짝을 뺀다(계정 기본값). 값이 `MODELS`·`EFFORT_LEVELS` 밖이면 쓰기 전에 `ValueError`. 못 읽으면 False
    (파일 그대로), 썼으면 True. 이미 있는 짝은 그 자리 그 꼴로 값만 바꾸고, 없는 짝은 끝에 붙인다.

    **비지원 경로다**(`rename_session` 과 같은 예외) — 이슈 #20061 실측: 멈춘 세션의 이 두 칸을 고치고
    `--bg --resume <uuid> <글>` 로 깨우면 같은 id·같은 맥락으로 새 모델이 답한다. 인자로 옵션을 주면 새 id 사본이 뜬다.
    `--model` 없이 띄운 세션도 `["--model","opus"]` 가 저장돼 있고, 짝을 끝에 붙여도 같은 id 로 깨어난다(실측).

    다른 PC 의 세션이면 거기에 시킨다(`_by_errand`)."""
    if model is not None and model not in MODELS:
        raise ValueError(f"model {model!r} not in {MODELS}")
    if effort is not None and effort not in EFFORT_LEVELS:
        raise ValueError(f"effort {effort!r} not in {EFFORT_LEVELS}")
    if not here and (got := _by_errand("set_respawn_opts", bg_id, model=model, effort=effort)) is not ...:
        return got
    got = _read_respawn_flags(bg_id, job_here)
    if got is None:
        return False
    path, state, flags = got
    flags = _with_pair(flags, "--model", model)
    flags = _with_pair(flags, "--effort", effort)
    state["respawnFlags"] = flags
    return _write_state(path, state)


def _write_state(path, state):
    """`state.json` 을 통째로 갈아 끼운다 — 임시 파일 + `os.replace`.

    반쯤 쓰인 state.json 을 CLI 에 보이지 않기 위한 원자적 교체다. 실패는
    삼키고 False(쓰다 만 임시 파일도 치운다). `rename_session` 과
    `strip_issue_tag` 가 같은 계약을 공유해야 해서 여기 하나로 둔다."""
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return False
    return True


def strip_issue_tag(bg_id, jobs_dir=None):
    """세션 이름에서 `#N ` 접두를 뗀다 — `rename_session` 의 짝(이슈 #378).

    떼기(`detach`) 뒤 그 세션이 물고 있는 이슈가 하나도 안 남으면 이름의
    `#N` 도 같이 내려가야 한다. 안 내리면 세션 목록이 **이미 뗀 이슈**를
    계속 가리켜, 두 표시면(회차 카드 · 세션 목록)이 서로 다른 이슈를 말한다
    (spec §2.3 ③ 이 세션 목록의 `#N` 을 합격선에 넣었다).

    `rename_session(bg, None)` 을 「떼기」로 쓰지 않는 이유 — 저쪽은
    `is False`(못 고쳤다)로 계약이 이미 굳었고 그물이 서 있다. 「못 고쳤다」와
    「떼는 것이 맞다」를 한 반환값에 겹치면 부르는 쪽이 둘을 못 가른다.

    쓰기·실패 계약은 `rename_session` 과 같다(`_write_state`: 임시 파일 +
    `os.replace`, 실패는 삼키고 False). **뗄 접두가 없으면 파일을 안 건드리고
    True** 다 — 이 함수의 계약은 「이름이 이슈를 안 가리킨다」이고 그건 이미
    참이다. 남의 파일이라 이유 없는 쓰기를 안 하는 것이 원칙이다."""
    if not BG_ID_RE.match(bg_id or "") or not jobs_dir and _away(bg_id):
        return False
    # 인자가 없으면 보관 자리까지 본다(`job_here`, 이슈 #2134) — 인자를 준 부름은 그 폴더만이다.
    path = os.path.join(jobs_dir, bg_id, "state.json") if jobs_dir else job_here(bg_id, "state.json")
    try:
        with open(path, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return False
    try:
        name = state.get("name") or ""
        if not _ISSUE_TAG.match(name):
            return True                      # 뗄 것이 없다 — 안 건드린다
        state["name"] = _ISSUE_TAG.sub("", name).strip() or bg_id
    except (AttributeError, TypeError):
        # `rename_session` 의 변환 가드와 같은 폭 — 최상위 JSON 이 dict 가
        # 아니면 get() 이 AttributeError, name 이 문자열이 아니면 match() 가
        # TypeError 다. 둘 다 "실패는 삼키고 False" 계약 안이어야 한다.
        return False
    state["nameSource"] = "user"
    return _write_state(path, state)
