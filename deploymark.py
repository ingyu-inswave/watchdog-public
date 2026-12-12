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
import datetime as _dt
import json
import os
import re
import subprocess
import threading

import config

FILE = "DEPLOYED_FROM"
_SHA_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")     # 표의 sha — sha1 40자 · sha256 64자, 전체 길이만
_ABBREV_RE = re.compile(r"[0-9a-f]{7,64}")                  # 머지 행의 sha — 워커가 `rev-parse --short` 로 적는다
GIT_TIMEOUT_S = 10
_MEMO_MAX = 256          # 끝남 뒤 단계(#2415)의 reflog·회차 판정·push 시각이 같은 기억을 나눠 쓴다 — 갱신 한 번에 열쇠 수십
_MEMO = {}               # 열쇠 → 값, 가장 오래 안 쓴 것이 앞(`_recall` 이 쓴 열쇠를 뒤로 옮긴다)
_MEMO_LOCK = threading.Lock()


def _recall(key):
    """기억한 값, 없으면 None — 찾은 열쇠는 가장 최근 쓴 것으로 뒤로 옮긴다."""
    with _MEMO_LOCK:
        if key not in _MEMO:
            return None
        val = _MEMO.pop(key)
        _MEMO[key] = val
        return val


def _remember(key, val):
    """기억에 넣는다 — 가득 차면 가장 오래 안 쓴 열쇠부터 내보낸다(통째로 비우면 다음 갱신이 git 을 수백 번 다시 친다).
    실패(None)는 넣지 않는다 — 부르는 쪽이 거른다."""
    with _MEMO_LOCK:
        _MEMO.pop(key, None)
        while _MEMO and len(_MEMO) >= _MEMO_MAX:
            del _MEMO[next(iter(_MEMO))]
        _MEMO[key] = val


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
    hit = _recall(key)
    if hit is not None:
        return hit
    got = None
    if repo_path and mark_sha and _SHA_RE.fullmatch(mark_sha):
        try:
            got = _split(repo_path, mark_sha, want)
        except (OSError, subprocess.SubprocessError):
            got = None
    if got is None:
        return None
    _remember(key, got)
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


# ── 끝남 뒤 단계(이슈 #2415)가 쓰는 공개 도우미 — 읽기만, fetch 없음(그 판 판단 15) ──

PENDING = FILE + ".pending"     # `bin/deploy-console` 이 복사·재시작 뒤 확인 전에 남기는 미완 표식


def ref_sha(path, ref):
    """`ref` 가 가리키는 커밋의 전체 sha — 없거나 git 이 실패하면 "". 기억하지 않는다(부르는 쪽이 한 번에 저장소마다
    한 번 부르고, 그 값이 `reflog`·`deployed_split` 기억의 열쇠가 된다)."""
    if not path or not ref:
        return ""
    try:
        rc, out = _git(path, "rev-parse", "--verify", "-q", ref + "^{commit}")
    except (OSError, subprocess.SubprocessError):
        return ""
    sha = out.strip()
    return sha if rc == 0 and _SHA_RE.fullmatch(sha) else ""


def pending(dst=None):
    """배포 자리에 미완 표식(`DEPLOYED_FROM.pending`)이 있나 — 복사·재시작은 지났는데 확인을 못 지난 배포."""
    dst = deploy_dir() if dst is None else dst
    return bool(dst) and os.path.exists(os.path.join(dst, PENDING))


def bad_copy(dst=None):
    """안 뜬 사본(`<배포 자리>.bad`)이 있나 — 배포 명령이 되돌릴 때 비켜 놓고(되돌리기가 져도 남는다) 다음 배포가 파일을 옮기기 전에 지운다."""
    dst = deploy_dir() if dst is None else dst
    return bool(dst) and os.path.isdir(dst + ".bad")


def _naive_local(stamp):
    """`2026-12-05T18:44:02+09:00` → 로컬 naive `2026-12-05T18:44:02`. 못 읽으면 ""."""
    try:
        d = _dt.datetime.fromisoformat(stamp)
    except ValueError:
        return ""
    if d.tzinfo is not None:
        d = d.astimezone().replace(tzinfo=None)
    return d.strftime("%Y-%m-%dT%H:%M:%S")


def reflog(path, ref, n=200, *, head=None):
    """원격 추적 ref `refs/remotes/<ref>` 의 reflog → `[(로컬 naive 시각, 전체 sha)]` 시각 오름차순. 못 읽으면 [].

    (저장소, ref, 그 ref 의 sha, n) 열쇠로 기억한다 — ref 가 움직이면(새 push) 열쇠가 바뀌어 다시 읽는다. 실패는
    기억하지 않는다. `head` = 부르는 쪽이 이미 잰 그 ref 의 sha(주면 rev-parse 를 다시 띄우지 않는다)."""
    head = ref_sha(path, ref) if head is None else head
    if not head:
        return []
    key = ("reflog", path, ref, head, int(n))
    hit = _recall(key)
    if hit is not None:
        return list(hit)
    try:
        rc, out = _git(path, "reflog", "show", "--date=iso-strict", "--format=%H%x09%gd",
                       "refs/remotes/" + ref, "-n", str(int(n)))
    except (OSError, subprocess.SubprocessError):
        return []
    if rc != 0:
        return []
    got = []
    for ln in out.splitlines():
        sha, _, sel = ln.partition("\t")
        m = re.search(r"@\{([^}]*)\}$", sel)
        at = _naive_local(m.group(1)) if m else ""
        if _SHA_RE.fullmatch(sha) and at:
            got.append((at, sha))
    got.reverse()                     # git 은 새것 먼저 — 같은 초에 둘이 와도 차례를 지키게 뒤집기만 한다
    _remember(key, tuple(got))
    return got


def reset_for_tests():
    with _MEMO_LOCK:
        _MEMO.clear()
