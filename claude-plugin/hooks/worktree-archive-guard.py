#!/usr/bin/env python3
"""
worktree-archive-guard — PreToolUse(Bash) hook.

`git worktree remove` 는 워크트리 수명의 **마지막 지점**이고, 그 뒤로는 되돌릴 수
없다. 워크트리 백업은 관제소 머지 큐(관제소 CLI `<관제소>/bin/merge-request` →
`merge_worker.archive_after_merge` → `worktree_archive.archive`)에 붙어 있어서,
큐를 타면 자동으로 뜨고 5일 보존된다(`~/.watchdog/worktree-archive/<날짜>-<브랜치>/`,
RESTORE.md 동봉). 문제는 그 바깥이다 — **손으로 머지하고 손으로 지우는 경로에는
아무것도 붙어 있지 않다.**

2026-08-21 에 실제로 그렇게 한 건이 백업 없이 사라졌다. 그날 세션이 규칙을 어긴 게
아니라 알 방법이 없었다: 백업은 큐 워커 안에 있고, 프로젝트 CLAUDE.md 에는 "리뷰 후
로컬 develop 에 --no-ff 머지" 라고만 적혀 있었다. 문서를 고쳐도 다음 세션이 그 줄을
못 읽을 수 있으므로, **삭제 지점 자체**를 기계로 잡는다.

막는 건 '손 머지' 가 아니라 '백업 없는 삭제' 다. 그 시점의 백업이 이미 있으면(큐를
탔든 손으로 떴든) 조용히 통과한다.

## 모르면 되묻는다 (fail-closed)

파괴 지점의 안전망에서 **침묵은 가장 비싼 방향**이다 — 놓쳤다는 신호조차 안 남는다.
그래서 세그먼트가 `worktree remove` 를 실행하는데 대상 경로를 해석하지 못하면
(`$(bin/wt …)`·변수·`xargs`·`bash -c`·for 루프) 통과시키지 않고 되묻는다. 같은 트랙의
`worktree_archive.running_slot` 이 "모르면 거절" 로 선 것과 같은 방향이다.

이게 특히 중요한 건, 이 저장소가 **문서로 권장하는 형태**가 정확히 그 부류이기 때문이다:
`cd <repo> && git worktree remove .worktrees/{브랜치} --force`(상대경로)와
`git worktree remove "$(bin/wt w06)"`(명령 치환) 둘 다 프로젝트 CLAUDE.md 가 적어 둔
관용구다. 초판은 이 둘을 조용히 통과시켰다(독립 리뷰 I1).

## 왜 `ask` 가 아니라 `deny` 인가 (2026-08-21 실측)

처음엔 `ask` 로 만들었다 — 사람의 판단 여지를 남기려는 뜻이었다. 그런데 **bypass
permissions 모드에서 훅의 `ask` 는 무시되고 그냥 통과한다**(실측: 백업 없는 워크트리가
아무 프롬프트 없이 삭제됐다. 훅은 실행됐다 — 로그로 확인). 그리고 사고가 난 모드가
정확히 그 모드다. 같은 실측에서 `deny` 는 bypass 에서도 차단됐다.

그래서 `deny` 로 세우되, **빠져나갈 문을 명시적으로 준다**: 명령에
`ESQ_NO_ARCHIVE_GUARD=1` 을 붙이면 통과한다(이 저장소가 `ESQ_NO_MERGE_RESTART=1` 로
쓰는 것과 같은 패턴). 의도적 우회는 한 줄이면 되고, 무심코 지나가는 것만 막힌다 —
가드가 사람의 판단을 대신하지 않으면서도 무음으로 뚫리지 않는다.

Fail-open(예외): 어떤 예외에서도 세션을 막지 않는다. 위의 fail-closed 는 '대상을 못
읽었을 때' 의 정책이고, 이건 '훅 자신이 깨졌을 때' 의 정책이라 서로 다른 축이다.

## 이 훅이 조용해지는 조건 (전부)

`deny` 가드에서 침묵은 관찰되지 않으므로, 조용해지는 길은 여기 **다 적어 둔다**.
목록에 없는 이유로 조용해졌다면 그건 결함이다.

  1. 명령이 아무것도 안 지운다 — 읽기 전용 세그먼트·주석·heredoc 본문(`strip_noise`)
  2. 대상이 지킬 저장소 목록(`guarded_repos`) **밖** 저장소이거나, 연결된 워크트리가
     아니다(메인 체크아웃·일반 디렉토리) — 백업이 애초에 안 뜨는 곳이다
  3. 지금 시점(브랜치+sha)의 백업이 이미 있다 — 큐를 탔든 손으로 떴든
  4. 명령에 `ESQ_NO_ARCHIVE_GUARD=1` 이 붙었다 — 사람이 명시한 판단
  5. 훅 자신이 예외로 죽었다 — 위 fail-open
  6. 관제소를 못 찾았거나(`watchdog` 명령이 없는 머신) 관제소가 머지 저장소를 하나도 안 든다
     (플러그인 사본) — 백업이 뜰 곳이 없어 안내할 길이 없다. `CLAUDE_WT_REPOS` 를 주면 이
     갈래를 타지 않는다

**목록이 비는 것은 여기 없다.** `CLAUDE_WT_REPOS=` 로 목록을 비우면 no-op 이 되는
게 아니라 전면 발화로 접힌다(아래 상수 주석 · `guarded_worktree_of`). 무음으로
꺼지는 문은 4번 하나뿐이어야 한다.
"""

import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "lib"))
import wdtree  # noqa: E402 — 플러그인 lib/ 의 관제소 찾기

def _parse_repos(raw):
    """`<경로>[=<base>]` 콜론 목록 → {확장경로: base or None}.

    공백만 든 항목은 버린다. `if p` 로만 거르면 `CLAUDE_WT_REPOS='  '` 가 경로
    '  ' 하나짜리 목록이 돼 어떤 저장소와도 안 맞고, 가드는 조용히 꺼진다 —
    빈 문자열과 완전히 같은 사고인데 필터만 통과한다.
    """
    out = {}
    for item in raw.split(":"):
        path, _sep, base = item.partition("=")
        path = path.strip()
        if not path:
            continue
        out[os.path.expanduser(path)] = base.strip() or None
    return out


# env 오버라이드는 테스트용이다 — 그물이 머신의 실제 아카이브·저장소 상태에 기대면
# 조용히 SKIP 되거나 남의 상태에 따라 결과가 흔들린다(git-merge-guards 와 같은 처방).
#
# 두 상수는 **한 관례**로 읽는다: `os.environ.get(키, 기본값)` — env 가 있으면 빈
# 값이라도 그 값을 쓰고, 없을 때만 기본값으로 간다. `get(키) or 기본값` 은 그 반대라
# 쓰지 않는다. 빈 값은 '설정을 안 했다' 가 아니라 '설정이 깨졌다' 이고, 이 훅에서
# 깨진 설정의 착지점은 침묵이 아니라 발화여야 한다: ARCHIVE_DIR 이 비면 백업을 못
# 찾아 발화하고, 저장소 목록이 비면 `guarded_worktree_of` 가 전부 대상으로
# 접는다. 한쪽만 `or` 로 두면 파일 안에 관례가 둘 생기고, 다음 사람이 어느 쪽을
# 베끼느냐로 deny 가드가 켜졌다 꺼졌다 한다.
ARCHIVE_DIR = os.environ.get(
    "CLAUDE_WT_ARCHIVE_DIR", os.path.join(wdtree.wd_home(), "worktree-archive"))
# 큐가 백업하는 저장소들과 각 저장소의 base 브랜치. 목록인 이유는 **큐가 저장소를
# 하나만 다루지 않기** 때문이다 — 워커는 큐 행의 `repo` 로 저장소를
# 골라(`config.MERGE_REPOS`) 그 저장소의 워크트리를 `archive_after_merge` 로
# 백업한다. 목록 밖 저장소에는 발화하지 않는다 — 백업이 애초에 안 뜨는 곳에 이 안내를
# 띄우면 갈 곳 없는 잔소리가 된다.
#
# base 를 함께 싣는 이유는 안내문의 백업 명령이다(`_cmd_for`).
# `worktree_archive.py` 의 `--base` 기본값이 `develop` 이라(그 파일 main 의
# add_argument), base 가 `main` 인 저장소의 워크트리에 그 명령을 그대로 치면 base 를 못 찾아
# "base 'develop' 를 찾을 수 없다" 경고를 내고 `merged_sha` 가 빈 채로 백업된다 —
# RESTORE.md 가 '어디에 머지된 상태였나' 를 통째로 잃는다. 백업을 뜨라고 안내하는
# 가드가 반쪽짜리 백업을 안내하면 안 된다.
#
# 정본은 관제소의 `config.MERGE_REPOS`(등록 표 `repo`·`executor_repo` 에서 짓는 머지 저장소 행)다. 플러그인
# 사본은 저장소 목록을 박지 않고 그 정본을 읽는다(5단계 판 B) — 팀원마다 저장소 자리가 달라서다.
# PreToolUse 는 **Bash 호출마다** 도는 자리라 import 는 `worktree remove` 세그먼트가 있을
# 때만 한다(`guarded_repos`) — 나머지 호출의 비용은 그대로다.
# ⚠ 목록 중 **없는 경로**는 그 저장소에 한해 이 훅을 no-op 으로 만든다(소유 저장소
# 비교가 늘 실패). 목록이 **비는** 것은 다르다 — no-op 이 아니라 전면 발화다.
GIT_TIMEOUT_SEC = 3

# 파이프도 나눈다. 형제 훅 git-merge-guards 는 `git log … | grep …` 을 한 덩어리로
# 봐야 해서 파이프를 안 나누지만, 이 훅엔 그런 조합 검사가 없다. 안 나누면
# `echo <path> | xargs git worktree remove` 가 첫 낱말 `echo` 때문에 통째로
# 읽기 전용으로 분류돼 빠져나간다(자체 그물 실측).
SEGMENT = re.compile(r"\|\||&&|;|\n|\|")
# 세그먼트의 첫 낱말이 읽기 전용이면 그 안의 'git worktree remove' 는 문자열일 뿐이다
# (`echo git worktree remove …`). git-merge-guards 와 같은 처방.
READONLY_HEAD = {"grep", "rg", "cat", "head", "tail", "less", "wc", "echo",
                 "printf", "ls", "man"}
# 전역 옵션을 허용한다 — `git -C <path> worktree remove`, `git -c k=v …`,
# `git --no-pager …`. 초판은 `-C <path>` 한 겹만 허용해서 `git -c`·`--no-pager`·
# `-C` 두 번이 조용히 빠져나갔다(독립 리뷰 I1). 형제 훅 git-merge-guards 의 GIT_MERGE
# 와 같은 모양이다.
GIT_WT_REMOVE = re.compile(
    r"\bgit(?:\s+-{1,2}[\w-]+(?:=\S+)?(?:\s+[^-\s]\S*)?)*\s+worktree\s+remove\b")
# 셸이 풀어야 알 수 있는 조각 — 이게 대상 자리에 있으면 우리는 경로를 모른다.
UNRESOLVABLE = re.compile(r"[$`*?\[\]]")
CD_SEG = re.compile(r"^cd\s+(?P<path>\S+|\"[^\"]*\"|'[^']*')\s*$")


def guarded_repos(env=None):
    """{확장경로: base or None} — 지킬 저장소 목록. 지킬 것이 없으면 None(이 훅은 조용히 끝난다).

    env `CLAUDE_WT_REPOS` 가 **있으면** 빈 값이라도 그 값을 쓴다(테스트용 — 그물이 머신의 실제
    저장소에 기대지 않게). 없으면 관제소 트리(`wdtree.tree`)의 `config.MERGE_REPOS` 를 읽는다.
    None 은 둘이다: 트리를 못 찾았다(관제소 없는 머신), 또는 config 가 머지 저장소를 하나도 안
    든다(큐가 백업할 저장소가 없다). 트리는 찾았는데 config 를 못 실으면 빈 목록 — 「못 읽었다」라
    전면 발화로 접는다(아래 `guarded_worktree_of`)."""
    env = os.environ if env is None else env
    if "CLAUDE_WT_REPOS" in env:
        return _parse_repos(env["CLAUDE_WT_REPOS"])
    tree = wdtree.tree(env)
    if not tree:
        return None
    try:
        if tree not in sys.path:
            sys.path.insert(0, tree)
        import config
        rows = {os.path.expanduser(spec["path"]): spec.get("base") or None
                for spec in config.MERGE_REPOS.values() if spec.get("path")}
    except Exception:                       # noqa: BLE001 — 못 읽은 목록은 빈 목록(전면 발화)
        return {}
    return rows or None


def _git(cwd, *args):
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                       text=True, timeout=GIT_TIMEOUT_SEC)
    return p.returncode, (p.stdout or "").strip()


def strip_noise(cmd):
    """아무것도 실행하지 않는 텍스트를 걷어낸다 — 주석 줄과 heredoc 본문.

    둘 다 실측된 오탐이다(독립 리뷰): 문서에 삭제 절차를 적는 heredoc 이나
    `# 다음 단계: git worktree remove …` 주석에 발화하면, 아무것도 안 지우는 명령에
    "백업이 없습니다" 가 뜬다. 늑대소년 비용이 정확히 거기서 난다.
    """
    out = []
    heredoc_end = None
    for line in cmd.split("\n"):
        if heredoc_end is not None:
            if line.strip() == heredoc_end:
                heredoc_end = None
            continue
        m = re.search(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", line)
        if m:
            heredoc_end = m.group(2)
            # heredoc 을 여는 줄 자체는 명령이라 남긴다(`cat > x <<EOF`).
        if line.lstrip().startswith("#"):
            continue
        out.append(line)
    return "\n".join(out)


def scan(cmd, cwd):
    """`worktree remove` 를 실행하는 세그먼트마다 대상 경로를 준다.

    해석 못 한 세그먼트는 None 으로 남긴다 — 호출자가 fail-closed 로 접는다.
    앞 세그먼트의 `cd <path>` 를 따라가며 상대경로 기준을 옮긴다(이 저장소가 적어 둔
    `cd <repo> && git worktree remove .worktrees/…` 관용구가 정확히 그 형태다).
    """
    found = []
    base = cwd or os.getcwd()
    for seg in SEGMENT.split(cmd):
        seg = seg.strip()
        if not seg:
            continue
        m = CD_SEG.match(seg)
        if m:
            p = m.group("path").strip("\"'")
            if not UNRESOLVABLE.search(p):
                base = os.path.abspath(os.path.expanduser(p))
            continue
        words = seg.split()
        if words and os.path.basename(words[0]) in READONLY_HEAD:
            continue
        if not GIT_WT_REMOVE.search(seg):
            continue
        found.append(_target_of(seg, base))
    return found


def _target_of(seg, base):
    """세그먼트에서 삭제 대상 경로 하나를 뽑는다. 모르면 None."""
    try:
        toks = shlex.split(seg)
    except ValueError:
        return None
    try:
        i = toks.index("worktree")
    except ValueError:
        return None  # `bash -c "…"` 처럼 한 덩어리로 묶인 형태 — 모른다
    rest = toks[i + 1:]
    if not rest or rest[0] != "remove":
        # 방어적 가드다 — **그물이 못 잡는다는 걸 알고 남긴다.** 지워도 관찰 가능한
        # 차이가 없다(`git worktree lock <path>` 는 'lock' 을 경로로 집어 어차피
        # 침묵한다). 없앨 이유도 없어서 둔다.
        return None
    rest = rest[1:]
    if "--" in rest:                       # `--` 뒤는 무조건 경로다
        rest = rest[rest.index("--") + 1:]
    for tok in rest:
        if tok.startswith("-"):
            continue
        if UNRESOLVABLE.search(tok):
            return None                    # `$(bin/wt …)` · `$WT` — 모른다
        return os.path.abspath(os.path.join(base, os.path.expanduser(tok)))
    return None                            # 대상 없이 remove 만 — 모른다


def guarded_worktree_of(path, repos):
    """(지킬 대상인가, 그 저장소의 base or None).

    `repos`(`guarded_repos` 의 목록) 중 한 저장소의 **연결된 워크트리**여야 대상이다. 소유 저장소만
    보면 메인 체크아웃 자신과 저장소 안 아무 디렉토리까지 워크트리로 오인한다(실측:
    `git worktree remove <EdgeSquare루트>` 에 'develop 의 백업이 없습니다' 발화).
    linked worktree 는 `--git-dir` 과 `--git-common-dir` 이 다르다.

    base 를 **여기서 함께 내는** 이유는, 소유 저장소가 무엇인지 아는 지점이 이
    비교 한 곳뿐이기 때문이다. 안내문(`_cmd_for`)이 base 를 다시 찾게 하면 같은
    비교가 두 벌이 되고, 두 벌은 어긋난다.
    """
    if not os.path.isdir(path):
        return False, None
    rc, common = _git(path, "rev-parse", "--path-format=absolute",
                      "--git-common-dir")
    if rc != 0 or not common:
        return False, None
    owner = os.path.realpath(os.path.dirname(common))
    base = None
    if repos:
        for repo, repo_base in repos.items():
            if owner == os.path.realpath(repo):
                base = repo_base
                break
        else:
            return False, None
    # 목록이 비었으면 '지킬 저장소가 없다' 가 아니라 '목록을 못 읽었다' 로 본다 —
    # `reason_unknown` 과 같은 방향(모르면 차단)이다. 목록이 비는 유일한 길은 env 를
    # 빈 값·공백으로 준 것이고, 그걸 no-op 으로 눕히면 **환경변수 한 줄로 deny 가드가
    # 무음으로 꺼진다**. 의도적으로 끄는 문은 이미 명시적으로 있다
    # (`ESQ_NO_ARCHIVE_GUARD=1`) — 무음 스위치를 하나 더 둘 이유가 없다.
    rc, own = _git(path, "rev-parse", "--path-format=absolute", "--git-dir")
    if rc != 0 or not own:
        return False, None
    if os.path.realpath(own) == os.path.realpath(common):
        return False, None
    return True, base


def head_of(path):
    """(브랜치 or None, HEAD sha or None). detached 면 브랜치가 None."""
    rc, br = _git(path, "symbolic-ref", "--short", "HEAD")
    branch = br if rc == 0 and br else None
    rc, sha = _git(path, "rev-parse", "HEAD")
    return branch, (sha if rc == 0 and sha else None)


def find_archive(branch, sha):
    """('exact'|'stale'|None, 참고문자열) — 판정은 meta.json 이 정본이다.

    디렉토리 이름은 `_alloc_archive_dir` 이 `/`→`_` 로 뭉개므로 `feature/x` 와
    `feature_x` 를 못 가른다. 그리고 **이름만 맞으면 통과** 시키면, 같은 이름으로 다시
    판 워크트리가 한 달 전 백업 때문에 침묵한다(독립 리뷰 I2 실측) — 사고와 같은
    계열이라 sha 까지 본다.
    """
    if not os.path.isdir(ARCHIVE_DIR):
        return None, ""
    stale = ""
    try:
        names = os.listdir(ARCHIVE_DIR)
    except OSError:
        return None, ""
    for name in names:
        try:
            with open(os.path.join(ARCHIVE_DIR, name, "meta.json"),
                      encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        # **브랜치가 먼저다.** sha 부터 보면 방금 분기해 같은 커밋을 가리키는 다른
        # 브랜치의 백업이 이 워크트리를 침묵시킨다(자체 그물에서 실제로 그렇게 새어
        # 케이스 전부가 거짓 통과했다). 백업의 주인은 브랜치이고 sha 는 그 시점이다.
        if not branch or meta.get("branch") != branch:
            continue
        if sha and meta.get("sha") == sha:
            return "exact", name
        stale = name                       # 주인은 맞는데 시점이 다르다
    return ("stale", stale) if stale else (None, "")


ESCAPE = ("백업이 필요 없다고 판단했으면 명령 앞에 `ESQ_NO_ARCHIVE_GUARD=1` 을 붙여 "
          "다시 실행하세요 — 그 판단은 사람 몫입니다.")


def _howto():
    # 등록 명령은 관제소 CLI 다 — 맨 `bin/merge-request` 는 훅이 도는 저장소(EdgeSquare 등)
    # 기준으로 읽혀 없는 파일을 가리킨다(이슈 #1457). 백업 도구 줄과 같은 관제소 트리로 박는다.
    cli = os.path.join(wdtree.tree() or "<관제소>", "bin", "merge-request")
    return ("이 저장소의 워크트리 백업은 관제소 머지 큐에 붙어 있습니다 — "
            f"`{cli} <이슈> <브랜치> --green \"<검증 증적>\"` 로 등록하면 머지하면서 "
            "자동으로 뜨고 5일 보존됩니다($WATCHDOG_HOME/worktree-archive(기본 ~/.watchdog/worktree-archive), "
            "RESTORE.md 동봉). "
            "손으로 머지하고 손으로 지우면 그 백업이 통째로 빠집니다.")


def _cmd_for(path, base):
    # base 를 아는데 안 박으면 `--base` 기본값 `develop` 으로 돌아, base 가 `main` 인
    # 저장소(claude-home)에서는 경고 + 빈 `merged_sha` 로 백업된다(실측). base 를
    # 모르는 경우(목록이 비어 전면 발화로 접힌 때)에만 생략한다 — 틀린 base 를 찍어
    # 주는 것은 안 찍는 것보다 나쁘다. 백업 도구 자리는 찾은 관제소 트리다(못 찾았으면 자리표시).
    flag = f" --base {base}" if base else ""
    tool = os.path.join(wdtree.tree() or "<관제소>", "worktree_archive.py")
    return f"  python3 {tool} {path}{flag}"


def reason_missing(path, branch, base):
    return (f"WORKTREE ARCHIVE: '{branch}' 의 백업이 없습니다.\n\n{path}\n\n"
            f"{_howto()}\n\n지우기 전에 백업을 뜨려면:\n{_cmd_for(path, base)}\n\n"
            f"{ESCAPE}")


def reason_stale(path, branch, name, base):
    return (f"WORKTREE ARCHIVE: '{branch}' 의 백업은 있지만 **지금 이 워크트리의 것이 "
            f"아닙니다**({name}).\n\n{path}\n\n같은 이름으로 다시 판 워크트리이거나 그 "
            "뒤로 커밋이 얹혔습니다 — 지금 지우면 그 작업분은 어디에도 남지 않습니다.\n\n"
            f"지금 시점으로 다시 뜨려면:\n{_cmd_for(path, base)}\n\n{ESCAPE}")


def reason_detached(path, sha):
    return (f"WORKTREE ARCHIVE: 이 워크트리는 detached HEAD 라({sha or '?'}) "
            "브랜치 이름으로 백업을 확인할 수 없습니다.\n\n"
            f"{path}\n\n{_howto()}\n\n확인 없이 지우면 되돌릴 수 없습니다.\n\n{ESCAPE}")


def reason_unknown(cmd):
    return ("WORKTREE ARCHIVE: `git worktree remove` 의 대상 경로를 읽지 못했습니다 — "
            "백업이 있는지 확인할 수 없습니다.\n\n"
            f"{cmd.strip()[:200]}\n\n"
            "명령 치환·변수·`xargs`·`bash -c` 는 셸이 풀기 전에는 대상을 알 수 없어서, "
            "이 가드는 통과시키는 대신 묻습니다(파괴 지점에서 침묵은 되돌릴 수 없습니다).\n\n"
            "확인하려면 경로를 펼쳐 다시 치거나, 백업 상태를 직접 보세요:\n"
            f"  ls ${{WATCHDOG_HOME:-~/.watchdog}}/worktree-archive/\n\n{ESCAPE}")


def main():
    try:
        data = json.loads(sys.stdin.read())
    except (ValueError, OSError):
        return
    if data.get("tool_name") != "Bash":
        return
    cmd = (data.get("tool_input") or {}).get("command") or ""
    if not cmd:
        return
    # 명시적 탈출구 — 판단은 사람이 한다. 이게 없으면 deny 는 사람을 막다가
    # 결국 훅을 통째로 꺼 버리게 만든다.
    if "ESQ_NO_ARCHIVE_GUARD=1" in cmd:
        return

    targets = scan(strip_noise(cmd), data.get("cwd") or "")
    if not targets:
        return
    # 목록은 지울 세그먼트가 있을 때만 읽는다 — 관제소 config 를 싣는 비용을 모든 Bash 호출에
    # 붙이지 않는다. 관제소가 없으면 백업도 큐도 없으니 조용히 끝난다(머리말 6).
    repos = guarded_repos()
    if repos is None:
        return
    msgs = []
    for target in targets:
        if target is None:
            msgs.append(reason_unknown(cmd))
            continue
        guarded, base = guarded_worktree_of(target, repos)
        if not guarded:
            continue
        branch, sha = head_of(target)
        if branch is None:
            msgs.append(reason_detached(target, sha))
            continue
        state, name = find_archive(branch, sha)
        if state == "exact":
            continue
        if state == "stale":
            msgs.append(reason_stale(target, branch, name, base))
        else:
            msgs.append(reason_missing(target, branch, base))

    if not msgs:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "\n\n".join(msgs),
        }
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass  # fail-open: 가드 자신이 깨져서 세션을 막아서는 안 된다
