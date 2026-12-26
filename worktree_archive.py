#!/usr/bin/env python3
"""머지 끝난 워크트리 백업(이슈 #113) — git 이 모르는 것만 담는다.

**왜 통째 tar 가 아닌가**(2026-08-20 실측): 머지 끝난 i111 워크트리는 전체
1021MB 인데 빌드 산출물이 344MB(webapp-manager/build 265 + .gradle 51 +
build 28)고 나머지는 git 에 이미 있는 소스다. **git 이 모르는 것은 0 KB**
였다. 복원에 필요한 고유 정보는 미커밋 diff·untracked 파일·브랜치 SHA 뿐이고
그건 대개 수 KB 다 — 그래서 보존 기간을 넉넉히 잡아도 부담이 없다.

삭제 결정을 미루게 만들던 건 '지우면 되돌릴 수 없다'는 부담이었다. 이 모듈이
그 부담을 없애는 것이 목적이라, **복원 절차를 사람이 읽고 실행할 수 있는
형태**(RESTORE.md)로 함께 남긴다. 그리고 그 목적 때문에 이 모듈은 **자신이
담은 것에 대해 정직해야 한다** — 담지 못한 게 있으면 조용히 빠뜨리지 않고
RESTORE.md 에 경고로 남긴다(독립 리뷰 Critical, 2026-08-20).
"""
import datetime as dt
import filecmp
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import wdhome

ARCHIVE_DIR = wdhome.path("worktree-archive")
GIT_TIMEOUT_SEC = 60
# `bin/dev-ls` 는 /proc 전수 스캔을 한 번 돈다 — 실측 0.44s(중지 9 슬롯)에서
# 최대 6.8s 였다. 넉넉히 주되 무한 대기는 막는다(제거는 어차피 다음 tick 이 있다).
DEVLS_TIMEOUT_SEC = 60
# `bin/dev-ls` 의 상태 컬럼 중 "이 워크트리로 프로세스가 살아있다"는 값들.
# `실행중`(포트 LISTEN) 뿐 아니라 `기동중(N초)`(포트는 아직인데 프로세스는
# 살아있다 — 부팅 중이거나 종료 중)도 포함해야 한다: post-merge 훅이 부르는
# `bin/dev-restart --async` 는 **즉시 반환**하고(스스로를 setsid 로 다시 띄운다)
# 슬롯은 그 뒤에 내려갔다 올라온다. 그 구간이 정확히 이 검사가 잡아야 할 창이다.
DEVLS_LIVE_STATES = ("실행중", "기동중")
# 백업 보존 일수 — 30 → 5(이슈 #280, 2026-09-02 사용자 결정). 백업은 git 이 모르는
# 것만 담아 수 KB 라 기간이 비용은 아니다. 줄인 건 되돌릴 창이 그만큼이면 되기
# 때문이다 — 복원이 실제로 필요했던 건은 지금까지 0건이고, 5일이면 금요일 머지도
# 다음 주 수요일까지 덮는다. `merge_worker --tick` 이 매 tick 이 값으로 `prune` 한다.
PRUNE_DAYS = 5
# 손 정리 CLI 가 담는 무시 파일의 합 상한 — 넘으면 담지 않고 거절한다. 백업은 수 KB 를 전제로 며칠 쌓이는 자리다.
IGNORED_MAX_BYTES = 200 * 2 ** 20


def _git(cwd, *args):
    """텍스트 출력용(rev-parse·ls-files 등). `errors="replace"` 다 — strict 디코드는
    출력 어딘가의 비UTF-8 바이트 하나로 백업 전체를 죽인다(이슈 #280: i210·i212 가
    `UnicodeDecodeError` 로 백업도 제거도 빠졌다). 본문을 그대로 담아야 하는
    diff 는 이 함수가 아니라 `_git_bytes` 로 받는다 — 치환은 손실이다."""
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                        text=True, errors="replace", timeout=GIT_TIMEOUT_SEC)
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def _git_bytes(cwd, *args):
    """디코드하지 않고 바이트로 받는다 — `uncommitted.patch` 본문용.

    저장소엔 비UTF-8 파일이 실재한다(develop 의
    `evidence/2026-08-31-webtop-404-json/smoke-selfboot.txt`, 실측). 그 파일이
    diff 에 걸리는 워크트리는 텍스트 모드로는 어떤 errors 정책이든 틀린다 —
    strict 는 죽고 replace 는 패치를 망가뜨려 `git apply` 가 거부한다.
    바이트 그대로 담아야 복원 레시피가 성립한다. 끝의 공백도 깎지 않는다 — 바이너리 패치는
    빈 줄로 끝나고, 빈 줄로 끝나는 문맥도 있어서 깎으면 `git apply` 가 거부한다(이슈 #20613)."""
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True,
                        timeout=GIT_TIMEOUT_SEC)
    return p.returncode, p.stdout or b"", (p.stderr or b"").decode("utf-8", "replace").strip()


def _untracked(worktree):
    """ignored 를 뺀 untracked 경로 — `--others --exclude-standard` 가 정확히
    그 집합이다(status 파싱보다 안전하다).

    `-z`(NUL 구분)로 받는다 — 기본 출력은 `core.quotepath`(기본 true) 때문에
    비ASCII 경로를 8진 이스케이프 + 큰따옴표로 감싸(`"\\355\\225\\234..."`),
    그 리터럴 문자열로 `os.path.join`/`os.path.isfile` 을 태우면 항상 False
    라 파일이 조용히 스킵된다(독립 리뷰 Critical — 한글 파일명 재현 확인).
    같은 함정을 `merge_worker.dirty_paths`/`merge_paths` 가 이미 겪고 `-z` 로
    고쳤다(Task 3) — 여기도 같은 처방을 쓴다."""
    rc, out, _e = _git(worktree, "ls-files", "--others", "--exclude-standard",
                        "-z")
    if rc != 0:
        return []
    fields = out.split("\0") if out else []
    return [f for f in fields if f]


def running_slot(repo, worktree_path):
    """이 워크트리로 도는 dev 슬롯 — 있으면 사유, 없으면 None.

    spec §4.2 가 명시한 네 번째 안전 점검이다(`bin/dev-ls`). 없으면 이런 일이
    난다: 워커가 머지하면 EdgeSquare 의 `tools/githooks/post-merge` 가
    `bin/dev-restart --async --down-branch <branch>` 를 부르는데 그 스크립트는
    **즉시 반환**한다(스스로를 setsid 로 다시 띄운다). 곧바로 `git worktree
    remove --force` 가 돌면 아직 내려가는 중인 JVM 의 cwd 가 사라지고, 그
    JVM 은 포트를 쥔 채 남는다 — registry 는 `실행중` 이라 말하는데 `bin/dev-
    down` 은 워크트리를 못 찾아 정리도 안 된다.

    **모르면 거절한다**(fail-closed). `dev-ls` 를 못 돌렸으면 슬롯이 없다고
    말할 근거가 없고, 이 모듈에서 되돌릴 수 없는 쪽은 제거다(백업은 이미
    섰다 — 제거를 건너뛰는 대가는 워크트리가 남는 것뿐이다).

    **다른 머신의 슬롯은 세지 않는다** — registry 는 `~/.claude` 를 타고
    머신 간 공유돼 남의 슬롯 기록도 보이는데, `dev-ls` 는 그런 행의 상태를
    `타머신` 으로 찍는다. 이 머신에 없는 프로세스가 이 머신의 워크트리 제거를
    막으면 안 된다(소유 컬럼이 `-` 인 행만 본다).

    표 형식(실측 2026-08-21, `bin/dev-ls` 무옵션):
    `구분 slot 포트 HZ 상태 PID 최종사용 소유 worktree` — 첫 칸(구분)이 빈
    칸일 수 있어 **오른쪽에서** 센다. worktree 칸은 `basename` 이라 basename
    으로 대조한다 — 다른 경로의 동명 워크트리가 있으면 거절 쪽으로 넓게
    걸리는데, 그 방향이 안전한 쪽이다."""
    devls = os.path.join(str(repo), "bin", "dev-ls")
    want = os.path.basename(os.path.normpath(str(worktree_path)))
    try:
        p = subprocess.run([devls], cwd=str(repo), capture_output=True,
                           text=True, timeout=DEVLS_TIMEOUT_SEC)
    except (OSError, subprocess.SubprocessError) as e:
        return (f"dev 슬롯을 확인 못 했다({e.__class__.__name__}: {e}) — "
                f"{devls} 로 직접 확인하고 정리해라")
    if p.returncode != 0:
        return (f"dev 슬롯을 확인 못 했다(rc={p.returncode}): "
                f"{(p.stderr or p.stdout or '').strip()[:150]}")
    for line in (p.stdout or "").splitlines():
        cols = line.split()
        # 오른쪽 기준: [-1] worktree · [-2] 소유 · [-3] 최종사용 · [-4] PID ·
        # [-5] 상태. 헤더·요약 줄은 이 폭에 안 맞거나 basename 이 안 맞는다.
        if len(cols) < 5 or cols[-1] != want:
            continue
        owner, state = cols[-2], cols[-5]
        if owner != "-":
            continue  # 다른 머신의 슬롯 — 이 머신엔 프로세스가 없다
        if state.startswith(DEVLS_LIVE_STATES):
            return (f"이 워크트리로 도는 dev 슬롯이 있다(slot {cols[-8] if len(cols) >= 8 else '?'}"
                    f" · 상태 {state}) — 먼저 `bin/dev-down` 으로 내려라. "
                    "지금 지우면 JVM 이 cwd 를 잃은 채 포트를 쥔다")
    return None


def safe_to_remove(repo, worktree_path, branch, base, *, slots=True, tip=None):
    """제거해도 되나 — 통과 None, 아니면 사유.

    spec §4.2 의 네 가지를 본다: 경로가 있는지 · 지금 체크아웃된 브랜치가
    등록된 이름과 같은지 · **그 워크트리로 도는 dev 슬롯이 없는지** ·
    미머지 커밋이 없는지.

    디렉토리명이 곧 브랜치가 아니다: 2026-07-30 실측에서 다른 세션이 같은
    디렉토리를 다른 브랜치로 갈아타 커밋을 얹어 둔 적이 있다. 이름만 믿고
    --force 로 지우면 활성 세션을 깨뜨린다.

    `slots=False` 는 **dev 슬롯 개념 자체가 없는 저장소**(claude-home)용이다
    (이슈 #170 — 큐가 저장소를 1급으로 다루면서 생긴 갈래). `running_slot` 은
    `<repo>/bin/dev-ls` 를 못 돌리면 "모르니 거절"로 fail-closed 하는데, 그
    판단이 옳은 건 슬롯이 **있을 수 있는** 저장소에서다. 그 파일이 애초에 존재할
    수 없는 저장소에선 거절이 상수가 돼 백업만 서고 제거는 영영 안 된다 — 없는
    위험을 막느라 큐가 워크트리를 못 치운다. 기본값이 True 라 기존 호출부는
    그대로다(슬롯을 가진 저장소가 실수로 검사를 건너뛰는 일은 없다).

    **원격 보기 워크트리는 맨 앞에서 거절한다**(이슈 #1374 C26) — 저장소마다 하나인 영구 워크트리다. detached
    라 아래 HEAD 검사도 거절하지만, 그 사유(「HEAD 를 못 읽었다」)는 사람이 고칠 거리로 읽히므로 전용 사유를 낸다.

    `tip` 은 머지한 끝의 sha 다(이슈 #20676 — 작업자 PC 에서 부른다). 주면 `base` 를 안 보고 HEAD 가 그것 그대로일 때만 통과한다. 작업자의
    기준 브랜치는 낡아 있어 머지된 것도 「미머지」로 읽힌다. 등록 표를 읽는 `remoteview` 도 안 싣는다 — detached 는 HEAD 검사가 거절한다."""
    if tip is None:
        import remoteview
        if remoteview.key_of_path(worktree_path):
            return "원격 보기 워크트리다(영구) — 지우지 않는다"
    if not os.path.isdir(worktree_path):
        return f"워크트리 경로가 없다: {worktree_path}"
    rc, head, err = _git(worktree_path, "symbolic-ref", "--short", "HEAD")
    if rc != 0:
        return f"워크트리 HEAD 를 못 읽었다: {err}"
    if head != branch:
        return (f"워크트리가 지금 {head} 에 있다(등록은 {branch}) — "
                 "다른 세션이 갈아탔다. 지우지 않는다")
    if slots:
        slot = running_slot(repo, worktree_path)
        if slot:
            return slot
    if tip is not None:
        rc, now, _e = _git(worktree_path, "rev-parse", "--verify", "--quiet", "HEAD^{commit}")
        return None if rc == 0 and tip and now == tip else f"HEAD 가 머지한 끝({tip[:10]})이 아니다 — 지우지 않는다"
    rc, out, _e = _git(worktree_path, "log", "--oneline", f"{base}..HEAD")
    if rc == 0 and out:
        n = len(out.splitlines())
        return f"미머지 커밋이 {n}건 남았다 — 지우지 않는다"
    return None


def _alloc_archive_dir(day, safe_branch):
    """`{day}-{branch}` 디렉토리를 절대 덮어쓰지 않는다.

    같은 날 같은 브랜치를 두 번 아카이브하는 시나리오는 실재한다 — 1차
    archive() 가 큰 diff 를 담았는데 safe_to_remove() 가 거부해 삭제가
    미뤄지고, 그 사이 워크트리가 바뀌어 재시도가 들어오면 두 번째
    archive() 가 더 작은(또는 빈) 내용으로 첫 백업을 지워버린다 — 안전망이
    재시도에 자기 자신을 파괴한다(독립 리뷰 Important #3). 충돌하면 접미사를
    붙인 형제 디렉토리를 만든다 — 접두는 그대로 둬 목록이 여전히 브랜치별로
    시간순으로 읽힌다."""
    base_name = f"{day}-{safe_branch}"
    candidate = os.path.join(ARCHIVE_DIR, base_name)
    if not os.path.exists(candidate):
        return candidate
    n = 2
    while True:
        candidate = os.path.join(ARCHIVE_DIR, f"{base_name}-{n}")
        if not os.path.exists(candidate):
            return candidate
        n += 1


def _headline(branch, sha, base, merged_sha, issue_id):
    """RESTORE.md 첫 줄 — **담지 못한 것/모르는 것을 말하지 않는다**.

    `merged_sha` 가 비어 있다는 건 '이 브랜치가 base 에 아직 없다' 는 뜻이다. 그때
    "머지 완료" 를 적으면, 한 달 뒤 이 파일을 읽는 사람이 `git branch -D` 를 쳐도
    된다고 읽는다 — 그 순간 미머지 커밋이 사라진다.
    """
    parts = []
    if merged_sha:
        parts.append(f"머지 완료: `{merged_sha}`")
    else:
        parts.append(f"⚠ **{base} 에 머지되지 않았다** — 이 브랜치 ref 를 지우지 마라")
    parts.append(f"브랜치 SHA: `{sha}`")
    if issue_id not in (None, "", "None"):
        parts.append(f"이슈 #{issue_id}")
    return " · ".join(parts)


def archive(repo, worktree_path, branch, sha, base, merged_sha, issue_id, *,
            ignored=(), detached=False):
    """git 이 모르는 것 + 복원 레시피를 담는다. 만든 디렉토리 경로 반환.

    `ignored` 는 무시되는 파일 가운데 함께 담을 상대 경로다. 손 정리 CLI 만 준다(이슈 #20613 —
    `claude-plugin/lib/wtloss.py` 가 고른다). `detached` 면 `branch` 는 브랜치가 아니라 백업 이름이라, 복원
    레시피가 브랜치 대신 sha 로 워크트리를 만든다.

    `os.makedirs(out)` 이후는 통째로 감싼다 — 이 디렉토리를 만든 게 이
    함수이니 담다가 죽어도 이 함수가 치운다(2026-08-20 독립 리뷰 round 2:
    처음엔 실패 로그로 "archive-root 아래 partial 백업이 남았을 수 있다"고만
    알렸는데, 그건 사람에게 수색을 떠넘기는 것이었다 — 정확한 경로를 아는
    건 이 함수뿐이라 이 함수가 지우는 게 맞다). 지운 뒤 원래 예외를 그대로
    다시 던진다(삼키지 않는다) — 호출자(`merge_worker.archive_after_merge`)
    는 실패했다는 사실 자체는 알아야 한다."""
    day = dt.date.today().isoformat()
    safe_branch = branch.replace("/", "_")
    out = _alloc_archive_dir(day, safe_branch)
    os.makedirs(out)
    try:
        rc, diff, _e = _git_bytes(worktree_path, "diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD")
        if rc != 0:
            diff = b""
        if diff:
            with open(os.path.join(out, "uncommitted.patch"), "wb") as f:
                f.write(diff)

        # git 이 보고한 것과 실제로 복사에 성공한 것을 따로 센다 — meta.json 과
        # RESTORE.md 는 "실제로 담은 것"만 말해야 한다. git 이 셌지만 복사가 안 된
        # 파일(깨진 심볼릭 링크 등)이 있으면 그 사실 자체를 경고로 남긴다(독립
        # 리뷰 Critical — "숫자가 실제 내용과 다르면 백업이 없는 것보다 나쁘다").
        reported = _untracked(worktree_path)
        copied = []
        uncopied = []
        for rel in reported:
            src = os.path.join(worktree_path, rel)
            if not os.path.isfile(src):
                uncopied.append(rel)
                continue
            dst = os.path.join(out, "untracked", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(rel)
        for rel in ignored:
            dst = os.path.join(out, "ignored", rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(os.path.join(worktree_path, rel), dst)

        meta = {"branch": branch, "sha": sha, "base": base,
                "merged_sha": merged_sha, "worktree_path": worktree_path,
                "repo": repo, "issue_id": issue_id,
                "archived_at": dt.datetime.now().isoformat(timespec="seconds"),
                "untracked_count": len(copied), "untracked_uncopied": uncopied,
                "ignored_count": len(ignored), "detached": detached,
                "has_patch": bool(diff)}
        with open(os.path.join(out, "meta.json"), "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

        add = (f"git worktree add --detach {worktree_path} {sha}" if detached else
               f"git worktree add {worktree_path} {branch}"
               f"   # 브랜치 ref 가 없으면: git worktree add {worktree_path} {sha}")
        lines = [
            f"# 복원 — {branch} ({day})",
            "",
            f"브랜치 없는 워크트리(detached) · HEAD: `{sha}`" if detached else
            _headline(branch, sha, base, merged_sha, issue_id),
            "",
            "## 워크트리 다시 만들기",
            "",
            "```bash",
            f"cd {repo}",
            add,
            "```",
            "",
        ]
        if diff:
            lines += [
                "## 미커밋 변경 되돌리기",
                "",
                "```bash",
                f"cd {worktree_path} && git apply "
                f"{os.path.join(out, 'uncommitted.patch')}",
                "```",
                "",
            ]
        if copied:
            lines += [
                f"## untracked 파일 {len(copied)}건 되돌리기",
                "",
                "```bash",
                f"cp -r {os.path.join(out, 'untracked')}/. {worktree_path}/",
                "```",
                "",
            ]
        if ignored:
            lines += [
                f"## 무시되는 파일 {len(ignored)}건 되돌리기",
                "",
                "```bash",
                f"cp -r {os.path.join(out, 'ignored')}/. {worktree_path}/",
                "```",
                "",
            ]
        if uncopied:
            lines += [
                "## ⚠ 백업하지 못한 untracked 파일",
                "",
                (f"git 은 untracked 로 보고했지만 실제로 복사하지 못했다"
                 f"({len(uncopied)}건) — 깨진 심볼릭 링크이거나 백업 시점과 조회"
                 " 시점 사이 지워졌을 수 있다. 워크트리를 지우기 전에 아래 경로를"
                 " 직접 확인해라:"),
                "",
            ] + [f"- `{p}`" for p in uncopied] + [""]
        lines += [
            "## 담지 않은 것",
            "",
            "- `build/`·`.gradle/` 등 gitignore 대상 — 재빌드로 생긴다"
            + ("(위에 적은 것은 담았다)" if ignored else ""),
            "- 커밋된 소스 — git 이 들고 있다(위 SHA)",
            "",
        ]
        with open(os.path.join(out, "RESTORE.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
    except Exception:
        shutil.rmtree(out, ignore_errors=True)
        raise
    return out


def stale_index(worktree_path):
    """워크트리의 「미커밋 변경」이 낡은 index 일 뿐이면 `(T, HEAD)`, 아니면 None.

    머지 큐가 **워크트리 밖에서** 그 브랜치 ref 를 옮기면(base 선병합·머지 —
    임시 워크트리에서 만든 커밋을 `update-ref`) 워크트리의 HEAD 는 새 커밋을
    가리키는데 index 와 작업 파일은 옛 트리 그대로다. 그러면 `git status`·
    `git diff HEAD` 가 머지가 들여온 것의 **정확한 역방향**을 staged 변경으로
    보여 준다 — 삭제·되돌림처럼 보이지만 아무도 stage 하지 않았다(실측: 워크트리
    3곳의 「미커밋 변경」 70건이 전부 이 꼴이었다).

    T 는 **이 워크트리 HEAD reflog 의 마지막 값**이다 — 밖에서의 ref 이동은 브랜치
    reflog 만 쓰고 워크트리의 `logs/HEAD` 는 안 건드리므로, T 는 이 워크트리가 마지막
    으로 스스로 놓인 커밋이다. `git log -g -1 --format=%H HEAD` 로 읽는다 —
    `rev-parse HEAD@{0}` 은 쓰지 마라: git 이 `@{0}` 을 ref 의 **현재 값**으로
    특례 처리해 언제나 HEAD 와 같게 나온다(픽스처 실측). 파일을 직접 읽지 않는 것은
    reftable 저장소엔 `logs/HEAD` 파일이 없어서다.

    낡은 index 로 판정하는 조건(다섯 다 참이어야 한다): HEAD ≠ T · index 가 T 의
    트리와 같다 · 작업 파일이 index 와 같다 · (심볼릭 링크 아닌) untracked 가 없다 ·
    T 가 HEAD 의 조상이다(T 의 내용이 HEAD 이력에 다 있다). 전부 읽기만 한다 —
    `write-tree` 같은 쓰기 없음. git 이 하나라도 실패하면 None(판정 못 함 =
    낡은 index 라고 말하지 않는다)."""
    wt = str(worktree_path)
    try:
        rc, head, _e = _git(wt, "rev-parse", "--verify", "--quiet", "HEAD")
        if rc != 0 or not head:
            return None
        rc, t, _e = _git(wt, "log", "-g", "-1", "--format=%H", "HEAD")
        if rc != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", t):
            return None
        if t == head:
            return None
        for args in (("diff", "--cached", "--quiet", t, "--"),
                     ("diff", "--quiet", "--"),
                     ("merge-base", "--is-ancestor", t, head)):
            if _git(wt, *args)[0] != 0:
                return None
        # `_untracked` 는 git 실패를 빈 목록으로 돌려 여기선 「깨끗함」으로 읽힌다 —
        # 판정은 fail-safe 여야 하니 rc 를 직접 본다.
        rc, out, _e = _git(wt, "ls-files", "--others", "--exclude-standard", "-z")
        if rc != 0:
            return None
        if any(f and not os.path.islink(os.path.join(wt, f))
               for f in out.split("\0")):
            return None
    except (OSError, subprocess.SubprocessError):
        return None
    return t, head


def dirty_reason(worktree_path):
    """워크트리에 git 이 모르는 것이 있으면 사유, 없으면 None(이슈 #280 리뷰 C1).

    재시도 스윕은 "같은 sha 백업이 있으면 재사용" 하는데 sha 는 **커밋**만
    말한다 — 1차 백업 뒤 사람이 그 워크트리에 미커밋 작업을 얹으면 sha 는
    그대로고 백업엔 그 작업이 없다. 그 상태로 `--force` 제거하면 작업물이
    어디에도 남지 않는다(독립 리뷰가 재현). 그래서 재시도는 워크트리가
    **깨끗할 때만** 백업을 재사용해 지우고, 더러우면 지우지 않는다 — 머지된
    워크트리에 미커밋 작업이 얹혀 있다는 것은 사람 활동 신호라 무인 제거
    대상이 아니다(재백업도 안 한다 — 제거가 안 되는 채 tick 마다 백업이
    늘어난다).

    untracked 중 **심볼릭 링크는 세지 않는다** — EdgeSquare 워크트리마다
    `CLAUDE.md` 가 `~/.claude/project-configs/` 로 가는 링크로 서 있어
    (`worktree-cleanup` 스킬이 같은 이유로 그 줄을 거른다) 링크를 세면 모든
    워크트리가 영원히 "더럽다". 링크의 내용은 밖에 산다.

    `diff HEAD` 가 더럽다고 해도 그것이 낡은 index(`stale_index` — 머지 큐가 브랜치를
    워크트리 밖에서 옮긴 자국)면 사유를 따로 말한다. 지우지 않는 판정은 같다 —
    잃을 것이 없다는 것까지가 기계 몫이고 제거는 사람 몫이다."""
    rc, _o, err = _git(worktree_path, "diff", "HEAD", "--quiet")
    if rc == 1:
        st = stale_index(worktree_path)
        if st:
            t, head = st
            # 사유는 바뀌어도 판정(지우지 않음)은 그대로다 — 끝의 「사람이 봐야 한다」가
            # `merge_worker.DIRTY_NOTE` 라 재시도 스윕이 이 설명을 이슈 로그에 한 번 적는다.
            # tick 보고는 사유를 120자에서 자르니 판정과 두 sha 를 앞에 둔다.
            return (f"index 가 낡았다(stale index) — 브랜치가 워크트리 밖에서 "
                    f"{t[:10]} → {head[:10]} 로 옮겨졌고, staged 로 보이는 변경은 그 "
                    "이동의 역방향이라 잃을 것이 없다. "
                    "작업 파일·index 가 옛 커밋 그대로라 그 사이 편집이 없었으면 "
                    f"`git -C {worktree_path} reset -q --hard` 로 HEAD 에 맞춰도 된다 "
                    "— 지울지는 사람이 봐야 한다")
        return "미커밋 변경이 있다 — 사람이 봐야 한다"
    if rc != 0:
        return f"미커밋 변경을 확인 못 했다(rc={rc}): {err[:120]}"
    rc, out, err = _git(worktree_path, "ls-files", "--others", "--exclude-standard", "-z")
    if rc != 0:                     # `_untracked` 는 실패를 빈 목록으로 준다 — 여기서는 「깨끗하다」로 읽힌다
        return f"untracked 파일을 확인 못 했다(rc={rc}): {err[:120]}"
    files = [f for f in out.split("\0")
             if f and not os.path.islink(os.path.join(str(worktree_path), f))]
    if files:
        return (f"untracked 파일 {len(files)}개가 있다({files[0]}"
                f"{' 외' if len(files) > 1 else ''}) — 사람이 봐야 한다")
    return None


def find_archive(branch, sha, ok=None):
    """(브랜치, sha) 시점의 백업 디렉토리 경로 — 없으면 None. `ok(경로)` 를 주면 그것이 참인 것만 친다.

    **브랜치가 먼저다** — `hooks/worktree-archive-guard.py` 와 같은 규칙. sha 부터
    보면 방금 분기해 같은 커밋을 가리키는 다른 브랜치의 백업이 거짓 통과한다.
    백업의 주인은 브랜치이고 sha 는 그 시점이다. `merge_worker` 의 재시도 스윕
    (이슈 #280)이 "이미 백업된 워크트리를 다시 백업하지 않기" 위해 부른다 —
    같은 시점 백업이 tick 마다 하나씩 늘면 prune 이 오기 전에 디렉토리가 수백
    개가 된다."""
    if not sha or not os.path.isdir(ARCHIVE_DIR):
        return None
    for name in sorted(os.listdir(ARCHIVE_DIR), reverse=True):
        path = os.path.join(ARCHIVE_DIR, name)
        try:
            with open(os.path.join(path, "meta.json"), "r",
                      encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        if meta.get("branch") == branch and meta.get("sha") == sha and (ok is None or ok(path)):
            return path
    return None


def archived_at(path):
    """그 백업을 뜬 때(`YYYY-MM-DDTHH:MM:SS`). 못 읽으면 빈 글이다."""
    try:
        with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
            return str(json.load(f).get("archived_at") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def holds_work(path):
    """그 백업에 미커밋 변경이나 untracked 파일이 들었나 — 깨끗할 때 뜬 것이면 거짓이다. 못 읽어도 거짓이다."""
    try:
        with open(os.path.join(path, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        return bool(meta.get("has_patch") or meta.get("untracked_count"))
    except (OSError, ValueError, AttributeError):
        return False


def holds_files(path, worktree, rels):
    """백업 `path` 가 워크트리의 무시되는 파일 `rels` 를 지금 바이트 그대로 들었나(이슈 #20676). 링크이거나 보통 파일이 아니거나 못 읽으면 거짓이다."""
    try:
        for rel in rels:
            a, b = os.path.join(worktree, rel), os.path.join(path, "ignored", rel)
            if os.path.islink(a) or not os.path.isfile(a) or not filecmp.cmp(a, b, shallow=False):
                return False
    except OSError:
        return False
    return True


def holds_now(path, worktree):
    """백업 `path` 가 그 워크트리에 지금 있는 손댄 것을 모두 그대로 들었나(이슈 #20676). 백업한 뒤에 손댔거나, 못 담은 것이 있거나, 하나라도 못 읽으면
    거짓이다. 링크는 `dirty_reason` 처럼 안 친다."""
    def data(p):
        with open(p, "rb") as f:
            return f.read()
    try:
        rc, diff, _e = _git_bytes(worktree, "diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD")
        patch = os.path.join(path, "uncommitted.patch")
        if rc or diff != (data(patch) if os.path.exists(patch) else b""):
            return False
        rc, out, _e = _git(worktree, "ls-files", "--others", "--exclude-standard", "-z")
        if rc:
            return False
        return all(data(os.path.join(worktree, f)) == data(os.path.join(path, "untracked", f))
                   for f in out.split("\0") if f and not os.path.islink(os.path.join(worktree, f)))
    except (OSError, subprocess.SubprocessError):
        return False


def prune(days=None):
    """보존 기간(기본 `PRUNE_DAYS`) 지난 아카이브 디렉토리를 지운다. 지운 건수 반환.

    만료 판정은 디렉토리 mtime 이 아니라 meta.json 의 archived_at 을 쓴다 —
    디렉토리 mtime 은 그 안 파일이 나중에 바뀌면(사람이 RESTORE.md 옆에 메모를
    남기는 것만으로도) 같이 갱신돼 보존 기간이 조용히 늘어난다(독립 리뷰
    Important #4). meta.json 이 없거나 읽을 수 없어 판정 근거가 없으면 **지우지
    않는다** — 삭제는 되돌릴 수 없어 fail-safe(모르면 보존) 쪽을 택했다. 판정
    불가를 만료로 취급해 지우는 쪽이 훨씬 위험하다 — 이 함수가 유일하게 하는
    일이 삭제라서 애매한 경우의 기본값이 특히 중요하다."""
    if days is None:
        days = PRUNE_DAYS
    if not os.path.isdir(ARCHIVE_DIR):
        return 0
    cutoff = time.time() - days * 86400
    n = 0
    for name in os.listdir(ARCHIVE_DIR):
        path = os.path.join(ARCHIVE_DIR, name)
        if not os.path.isdir(path):
            continue
        meta_path = os.path.join(path, "meta.json")
        try:
            with open(meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            archived_ts = dt.datetime.fromisoformat(
                meta["archived_at"]).timestamp()
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            continue  # 판정 근거 없음 — 보존(지우지 않음)
        if archived_ts < cutoff:
            shutil.rmtree(path, ignore_errors=True)
            n += 1
    return n


# ── 손 정리 경로용 진입점 ────────────────────────────────────────────────────
# 머지 큐(`merge_worker.archive_after_merge`)를 타면 백업은 자동이다. 문제는 그
# 바깥이다 — 손으로 머지하고 손으로 `git worktree remove` 를 치는 경로에는 아무것도
# 붙어 있지 않아, 2026-08-21 에 그렇게 지운 워크트리 하나가 백업 없이 사라졌다
# (실손실은 없었지만 30일 유예와 RESTORE.md 가 통째로 없었다).
#
# `archive()` 는 인자가 일곱 개라 사람이 손으로 부를 수 있는 물건이 아니다. 그래서
# **워크트리 경로 하나**에서 나머지를 유도한다. 유도할 수 없는 것(base·이슈)만 옵션이다.
def _main_repo(worktree):
    """이 워크트리를 소유한 메인 체크아웃 — `worktree list` 의 첫 항목이 그것이다."""
    rc, out, _e = _git(worktree, "worktree", "list", "--porcelain")
    if rc != 0:
        return None
    for line in out.splitlines():
        if line.startswith("worktree "):
            return line[len("worktree "):].strip()
    return None


def _wtloss():
    """삭제 훅과 함께 쓰는 판정 모듈 — 플러그인 `lib/` 에 있다(그 폴더의 `relay.py` 가 이 트리의 `relay` 와 이름이
    겹쳐 sys.path 에 얹지 않고 파일로 싣는다)."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-plugin", "lib", "wtloss.py")
    spec = importlib.util.spec_from_file_location("wtloss", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main(argv=None):
    import argparse

    ap = argparse.ArgumentParser(
        prog="worktree_archive",
        description="머지 끝난 워크트리를 백업한다(git 이 모르는 것만). "
                    "머지 큐를 안 타고 손으로 정리할 때 쓴다.")
    ap.add_argument("worktree", help="백업할 워크트리 경로")
    ap.add_argument("--base", default="develop", help="머지 대상 브랜치(기본 develop)")
    ap.add_argument("--issue", default=None, help="근거 이슈 번호(있으면)")
    # 가드(`hooks/worktree-archive-guard.py`)에는 있는 오버라이드가 여기 없으면,
    # 가드가 안내하는 명령의 e2e 스모크를 운영 아카이브에 쓰지 않고는 못 돌린다.
    ap.add_argument("--archive-dir", default=None,
                    help="백업을 담을 디렉토리($WATCHDOG_HOME/worktree-archive, 기본 ~/.watchdog/worktree-archive)")
    a = ap.parse_args(argv)

    wt = os.path.abspath(os.path.expanduser(a.worktree))
    if not os.path.isdir(wt):
        print(f"워크트리 경로가 없다: {wt}", file=sys.stderr)
        return 2

    if a.archive_dir:
        global ARCHIVE_DIR
        ARCHIVE_DIR = os.path.abspath(os.path.expanduser(a.archive_dir))

    # 메인 체크아웃은 워크트리가 아니다. 받아주면 `2026-08-21-develop` 백업이 생기고,
    # 그 순간 가드의 develop 판정이 '백업 있음' 으로 뒤집혀 **가드를 스스로 무력화**한다
    # (독립 리뷰 minor 실측). linked worktree 는 --git-dir 과 --git-common-dir 이 다르다.
    rc_a, own, _ea = _git(wt, "rev-parse", "--path-format=absolute", "--git-dir")
    rc_b, common, _eb = _git(wt, "rev-parse", "--path-format=absolute",
                             "--git-common-dir")
    if rc_a != 0 or rc_b != 0:
        print(f"git 저장소가 아니다: {wt}", file=sys.stderr)
        return 2
    if os.path.realpath(own) == os.path.realpath(common):
        print(f"메인 체크아웃은 백업 대상이 아니다(연결된 워크트리를 지정하라): {wt}",
              file=sys.stderr)
        return 2

    rc, branch, err = _git(wt, "symbolic-ref", "--short", "HEAD")
    branch = branch if rc == 0 else None        # None 이면 detached
    rc, sha, err = _git(wt, "rev-parse", "HEAD")
    if rc != 0:
        print(f"HEAD SHA 를 못 읽었다: {err}", file=sys.stderr)
        return 2

    repo = _main_repo(wt)
    if not repo:
        print(f"메인 체크아웃을 못 찾았다: {wt}", file=sys.stderr)
        return 2

    # 삭제 훅과 같은 잣대로 무시되는 파일 가운데 잃을 것을 고른다(이슈 #20613). 못 재면 옛 범위로 담고 그렇다고 말한다.
    wtloss = _wtloss()
    ignored = []
    try:
        loss = wtloss.measure(wt, branch=branch, sha=sha,
                              deadline=time.monotonic() + GIT_TIMEOUT_SEC)
        ignored = loss.ignored
    except wtloss.Unmeasured as e:
        if branch is None:
            print(f"브랜치 없는 워크트리라 재지 못하면 담지 않는다: {e}", file=sys.stderr)
            return 2
        print(f"경고: 무시되는 파일을 재지 못해 담지 않는다({e})", file=sys.stderr)
    else:
        if loss.commit:
            # 백업은 커밋을 담지 않는다. 닿는 브랜치가 없으면 git 이 언젠가 치우므로 이름부터 달게 한다.
            print(f"HEAD 커밋 {sha[:10]} 이 어느 브랜치에도 없다 — 먼저 브랜치를 달아라: "
                  f"git -C {wt} switch -c <이름>", file=sys.stderr)
            return 2
    size = sum(os.path.getsize(os.path.join(wt, f)) for f in ignored)
    if size > IGNORED_MAX_BYTES:
        print(f"무시되는 파일이 {size // 2**20}MB 라 백업에 담지 않는다({ignored[0]} 등 {len(ignored)}개) — "
              "남길 것을 워크트리 밖으로 옮기고 다시 돌려라", file=sys.stderr)
        return 2
    detached = branch is None
    branch = wtloss.archive_label(branch, sha)

    # base 가 이미 이 브랜치를 담고 있을 때만 그 SHA 가 '머지된 지점'이다.
    # **포함 여부를 실제로 본다** — 초판은 이 주석만 있고 검사가 없어서, 머지 전
    # 워크트리에도 base 의 현재 HEAD 를 '머지 완료' 로 박았다(독립 리뷰 C1). 그 거짓은
    # "이 브랜치 ref 를 지워도 되나" 를 판단하는 자리에서 읽히므로 커밋을 잃게 만든다.
    # 가드는 정의상 머지 여부를 모르는 자리(손 경로)에서 발화하니, 여기가 가장 틀리기
    # 쉬운 지점이다.
    merged_sha = ""
    rc, _o, _e = _git(repo, "merge-base", "--is-ancestor", sha, a.base)
    if rc == 0:
        rc2, merged_sha, _e = _git(repo, "rev-parse", a.base)
        if rc2 != 0:
            merged_sha = ""
    else:
        rc3, _o2, _e2 = _git(repo, "rev-parse", "--verify", a.base)
        if rc3 != 0:
            print(f"경고: base '{a.base}' 를 찾을 수 없다 — 이름이 맞는지 확인하라",
                  file=sys.stderr)
        else:
            print(f"경고: {branch} 는 {a.base} 에 아직 머지되지 않았다 — "
                  "'머지 완료' 를 적지 않고 담는다", file=sys.stderr)

    out = archive(repo, wt, branch, sha, a.base, merged_sha, a.issue,
                  ignored=ignored, detached=detached)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
