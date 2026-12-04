"""배포 표 읽기·판정(이슈 #2298) — 머지 큐 화면이 「그 머지가 상주 사본에 놓였나」를 말하는 재료.

**표는 배포 쪽이 적는다**(DB 가 아니다): `bin/deploy-console` 이 배포가 끝까지 지났을 때(「변경 없음」 종료와
「배포 완료」 직전 두 곳) 배포 사본에 `DEPLOYED_FROM` 을 쓴다 — `{"sha": 원본 HEAD, "at": ISO 시각, "dirty": bool}`.
헬스체크가 실패한 배포는 적지 않고, 복사·재시작 뒤 멈춘 배포는 미완 표식(`DEPLOYED_FROM.pending`)을 남겨 다음 배포가
파일이 같아도 「변경 없음」으로 빠지지 않고 재시작·확인을 다시 탄 뒤에야 적는다. 그래서 표는 늘 「마지막으로 끝까지 지난
배포」를 가리키고, 화면은 옛 sha 쪽으로 틀린다(배포됐는데 「배포 전」이라 말할 수는 있어도, 안 됐는데 「배포됨」이라
말하지는 않는다).

**「배포됐다」 = 머지 커밋이 표의 sha 의 조상이다.** 화면 한 장의 머지 sha 들을 `git rev-list ^<표 sha> <sha…>`
한 번으로 가른다 — 출력에 든 것이 「배포 전」, 나머지가 「배포됨」. 같은 (저장소, 표 sha, sha 묶음)을 잰 답은 다시
재지 않는다(30초 자동 갱신이 git 을 다시 띄우지 않게 — 못 잰 것은 기억하지 않는다). 저장소에 없는 sha 가 하나라도 섞이면 rev-list 가 통째로 죽으므로
먼저 `git cat-file --batch-check` 로 커밋인 것만 남긴다 — 걸러진 sha 는 어느 쪽으로도 판정하지 않는다(알약 없음).

이 모듈은 읽기와 판정만 한다. 그리기는 `merge_queue` 몫이다."""
import json
import os
import re
import subprocess

import config

FILE = "DEPLOYED_FROM"
_SHA_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")     # 표의 sha — sha1 40자 · sha256 64자, 전체 길이만
_ABBREV_RE = re.compile(r"[0-9a-f]{7,64}")                  # 머지 행의 sha — 워커가 `rev-parse --short` 로 적는다
GIT_TIMEOUT_S = 10
_MEMO_MAX = 64
_MEMO = {}


def deploy_dir():
    """배포 자리 — `bin/deploy-console` 의 `DST` 와 같은 식(`[paths] deploy_dir` 를 `~` 펴고 정규화). 비면 빈 글."""
    d = config.DEPLOY_DIR
    return os.path.normpath(os.path.expanduser(d)) if d else ""


def read(dst=None):
    """배포 표 `{"sha", "at", "dirty"}` — 없거나 깨졌으면 None. `dst` 를 안 주면 `deploy_dir()`.

    깨졌다 = JSON 이 아니다 · 사전이 아니다 · sha 가 전체 길이 소문자 16진이 아니다 · `dirty` 가 bool 이 아니다 ·
    `at` 이 글이 아니다. 어느 칸이든 못 믿으면 표 전체를 버린다 — 반쯤 믿은 표로 「배포됨」을 그리지 않는다."""
    dst = deploy_dir() if dst is None else dst
    if not dst:
        return None
    try:
        with open(os.path.join(dst, FILE), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    sha, at, dirty = d.get("sha"), d.get("at", ""), d.get("dirty")
    if not (isinstance(sha, str) and _SHA_RE.fullmatch(sha)) or not isinstance(at, str) or not isinstance(dirty, bool):
        return None
    return {"sha": sha, "at": at, "dirty": dirty}


def _git(path, *args, stdin=None):
    p = subprocess.run(["git", "-C", path, *args], input=stdin, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S)
    return p.returncode, p.stdout or ""


def _commits(path, revs):
    """`revs`(짧은 sha 도 된다) 가운데 이 저장소에 커밋으로 있는 것 → {받은 글: 전체 sha} — `git cat-file
    --batch-check` 한 번. 출력 줄은 입력 줄과 같은 순서다(없는 것은 `<글> missing`, 짧아 갈리는 것은 `<글> ambiguous`
    — 둘 다 빠진다). 못 물으면 None."""
    rc, out = _git(path, "cat-file", "--batch-check", stdin="".join(r + "\n" for r in revs))
    lines = out.splitlines()
    if rc != 0 or len(lines) != len(revs):
        return None
    got = {}
    for rev, ln in zip(revs, lines):
        parts = ln.split()
        if len(parts) >= 2 and parts[1] == "commit":
            got[rev] = parts[0]
    return got


def deployed_split(repo_path, mark_sha, shas):
    """(배포됨 집합, 배포 전 집합) — 받은 글(머지 행의 sha, 보통 `--short`) 그대로의 집합이다. 못 쟀으면 None.
    저장소에 없는 sha 는 둘 어디에도 안 든다.

    None 은 저장소 자리가 없거나 표 sha 가 이 저장소의 커밋이 아니거나 git 이 실패한 때다 — 부르는 쪽은 알약을
    그리지 않고 「못 쟀다」로 접는다. 같은 (저장소, 표 sha, sha 묶음)은 기억한 답을 낸다 — 새 배포나 새 머지가 오면
    열쇠가 바뀌어 다시 잰다. **실패는 기억하지 않는다**: 시한 초과 같은 한때의 실패가 다음 머지까지 화면에 눌어붙으면
    안 된다(다음 30초 갱신이 다시 잰다)."""
    want = tuple(sorted({s for s in shas if s and _ABBREV_RE.fullmatch(s)}))
    key = (repo_path, mark_sha, want)
    if key in _MEMO:
        return _MEMO[key]
    got = None
    if repo_path and mark_sha and _SHA_RE.fullmatch(mark_sha):
        try:
            got = _split(repo_path, mark_sha, want)
        except (OSError, subprocess.SubprocessError):
            got = None
    if got is None:
        return None
    if len(_MEMO) >= _MEMO_MAX:
        _MEMO.clear()
    _MEMO[key] = got
    return got


def _split(repo_path, mark_sha, want):
    known = _commits(repo_path, (mark_sha, *want))
    if known is None or known.get(mark_sha) != mark_sha:
        return None
    probe = {s: known[s] for s in want if s in known}
    if not probe:
        return set(), set()
    rc, out = _git(repo_path, "rev-list", "^" + mark_sha, *sorted(set(probe.values())))
    if rc != 0:
        return None
    ahead = set(out.split())
    before = {s for s, full in probe.items() if full in ahead}
    return set(probe) - before, before


def reset_for_tests():
    _MEMO.clear()
