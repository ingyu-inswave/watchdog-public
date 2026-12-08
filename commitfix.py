"""옛 번호 커밋 접두 고치기(이슈 #20080) — 팀으로 올린 이슈의 브랜치에 남은 `[#옛 번호]` 접두를 새 번호로 바꾼다.

팀 레포 머지는 커밋 제목의 `[#번호]` 가 팀원 PC 에서도 같은 이슈를 가리켜야 한다. 개인 번호로 일하던 세션이 팀으로 올라간 뒤
새 번호로 잇더라도 이미 쓴 커밋은 옛 번호 접두를 달고 있다 — 팀원 PC 에서는 다른 이슈에 붙는다. 그래서 머지 등록
(`merge_queue.handle_request_api`)이 옛 접두가 남은 팀 레포 브랜치를 막고, 세션은 `bin/commit-renumber <옛> <새>` 로 고친다.

고치는 곳은 **제목 머리 접두**(`commits.ISSUE_PREFIX_RE` 가 맞춘 자리)뿐이고 번호가 정확히 옛 번호인 `#옛` 만이다. 꼬리·다른
번호·`Revert "[#옛] …"` 처럼 접두 밖은 그대로다. 기준 브랜치(`<base>..HEAD` 밖)의 커밋은 손대지 않는다 — 다시 쓰는 것은 이
브랜치가 더한 커밋뿐이다. 기록 다시 쓰기는 `git filter-branch --msg-filter` 라 트리는 그대로이고 커밋 id 만 바뀐다(로컬
브랜치 한정 — 아직 push 하지 않은 일이라는 전제)."""
import os
import re
import subprocess
import sys


# 필터 프로세스(`--msg-filter`)가 커밋마다 새로 떠서 무거운 `commits`(config·tracker 를 싣는다)를 import 하지 않게 접두 정규식을
# 복사했다 — `commits.ISSUE_PREFIX_RE` 와 같은지는 `tests/test_commitfix.py` 가 잰다.
PREFIX_RE = re.compile(r"^\s*\[#(\d{1,9}(?:\s*,\s*#?\d{1,9})*)\]")


class CommitFixError(RuntimeError):
    """git 이 실패했거나 작업 트리가 깨끗하지 않아 고치지 못했다."""


def renumber_subject(subject, old, new):
    """제목 머리 접두 안에서만 번호가 정확히 `old` 인 `#old` 를 `#new` 로 → 새 제목. 접두 밖·다른 번호는 그대로."""
    m = PREFIX_RE.match(subject or "")
    if not m:
        return subject
    head = re.sub(rf"(?<!\d)(#?){int(old)}(?!\d)", lambda mm: f"{mm.group(1)}{int(new)}", m.group(1))
    # 접두 첫 번호는 `#` 없이 `[#` 뒤에 바로 오고(`group(1)` 이 `#` 를 빼고 담는다) 나머지는 `#` 가 있을 수도 없을 수도 있다.
    return subject[:m.start(1)] + head + subject[m.end(1):]


def _subject_issues(subject):
    """제목 접두의 이슈 번호 집합 — `commits.subject_issues` 와 같다(위 복사 정규식으로)."""
    m = PREFIX_RE.match(subject or "")
    return {int(n) for n in re.findall(r"\d{1,9}", m.group(1))} if m else set()


def _git(repo, *args, env=None, input=None):
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=300,
                           env=env, input=input)
    except (OSError, subprocess.SubprocessError) as e:
        raise CommitFixError(f"git {args[0]} 을 못 돌렸다: {e}") from e
    if r.returncode != 0:
        raise CommitFixError(f"git {args[0]} 실패(rc={r.returncode}): {(r.stderr or r.stdout).strip()[:300]}")
    return r.stdout


def stale_commits(repo, base, branch, old):
    """`<base>..<branch>` 커밋 가운데 제목 접두에 `old` 가 있는 것 → `[(sha, 제목)]`."""
    out = _git(repo, "log", "--format=%H%x00%s", f"{base}..{branch}")
    found = []
    for line in out.splitlines():
        sha, _, subject = line.partition("\x00")
        if sha and int(old) in _subject_issues(subject):
            found.append((sha, subject))
    return found


def renumber(repo, base, old, new):
    """`<base>..HEAD` 의 옛 접두 커밋 제목을 새 번호로 다시 쓴다 → 고친 수(0 이면 아무것도 안 했다).

    추적 중인 파일에 커밋하지 않은 변경이 있으면 거절한다 — `filter-branch` 가 작업 트리를 다시 쓴다(추적 안 하는 파일은 세지
    않는다: 관제소 워크트리에는 늘 추적 안 하는 `CLAUDE.md` 심링크가 있다). HEAD 가 떨어져 있어도 거절한다. 끝나면 `refs/original/` 의 지금 브랜치
    백업 ref 를 지운다(남기면 옛 커밋이 가비지로 안 지워지고 다음 `filter-branch` 가 거절한다)."""
    if _git(repo, "status", "--porcelain", "--untracked-files=no").strip():
        raise CommitFixError("커밋하지 않은 변경이 있다 — 커밋하거나 치운 뒤 다시 부른다")
    n = len(stale_commits(repo, base, "HEAD", old))
    if n == 0:
        return 0
    try:
        head_ref = _git(repo, "symbolic-ref", "-q", "HEAD").strip()
    except CommitFixError:
        raise CommitFixError("브랜치를 체크아웃한 상태에서 부른다 — HEAD 가 떨어져 있다") from None
    env = dict(os.environ, FILTER_BRANCH_SQUELCH_WARNING="1")
    me = os.path.abspath(__file__)
    filt = f"{_quote(sys.executable)} {_quote(me)} --msg-filter {int(old)} {int(new)}"
    _git(repo, "filter-branch", "-f", "--msg-filter", filt, "--", f"{base}..HEAD", env=env)
    r = subprocess.run(["git", "-C", repo, "update-ref", "-d", f"refs/original/{head_ref}"],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        print(f"commitfix: 백업 ref refs/original/{head_ref} 를 못 지웠다 — {(r.stderr or r.stdout).strip()[:200]}"
              " (다음 filter-branch 가 -f 로 덮는다)", file=sys.stderr)
    return n


def _quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


def _msg_filter(old, new):
    """`git filter-branch --msg-filter` 몸통 — stdin 메시지의 첫 줄에만 `renumber_subject` 를 적용해 stdout 에 쓴다."""
    data = sys.stdin.buffer.read()
    first, sep, rest = data.partition(b"\n")
    sys.stdout.buffer.write(renumber_subject(first.decode("utf-8", "surrogateescape"), old, new)
                            .encode("utf-8", "surrogateescape") + sep + rest)
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--msg-filter":
        sys.exit(_msg_filter(int(sys.argv[2]), int(sys.argv[3])))
    sys.exit("usage: commitfix.py --msg-filter <old> <new>")
