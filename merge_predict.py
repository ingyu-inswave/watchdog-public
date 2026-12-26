"""머지 등록 전 대기열 충돌 예측(이슈 #1539).

등록(`merge_queue.handle_request_api`)은 같은 저장소에 먼저 줄 선 요청을 보지 않았다. 충돌은 워커 차례가 와 실제로
머지할 때에야 드러나고, 수리 세션은 **지금의** base 에만 맞춰 풀고 줄 끝에 다시 선다 — 앞에 선 요청이 같은 줄을
건드리면 또 충돌한다. 2026-11-06 실측: `customizing.html` 하나로 큐 1272·1275·1280 세 번이 그렇게 졌다. 손으로
`git merge-tree --write-tree` 를 큐 순서대로 쌓아 보니 그 재충돌이 몇 초 만에 예측됐다 — 이 모듈이 그 흉내다.

쌓기: `S = base 끝`, 앞선 요청 X 마다 `merge-tree S X` 가 깨끗하면 `S = commit-tree(<트리>, S, X)`, 마지막에
`merge-tree S <내 브랜치>` 의 충돌 파일이 답이다. 앞선 X 가 스스로 쌓기와 충돌하면 그 X 는 제 차례에 실패로 빠질
것이라 건너뛴다 — 넣으면 그 뒤 예측 전부가 「어차피 안 들어올 변경」 위에 선다.

**예측은 등록을 막지 않는 쪽으로 틀린다** — git 이 실패하거나 시간 예산을 넘기면 `error` 로 접고 호출자는 예전처럼
등록한다. 예측기가 고장 나서 머지 큐 입구가 닫히는 것이 예측이 빗나가는 것보다 비싸다.

`merge-tree`·`commit-tree` 가 저장소 객체 저장소에 쓰는 트리·커밋은 어떤 ref 도 가리키지 않는다 — `git gc` 가 거둘
수 있는 쓰레기이고, 작업 트리·index·ref 는 하나도 안 건드린다(메인 체크아웃에서 돌려도 되는 이유).
"""
import os
import subprocess
import time

import config
import tracker

# 예측 한 번의 벽시계 예산(초). CLI 요청 시한(30초, `bin/merge-request`) 안에 등록까지 끝나야 하므로 그 절반이다.
BUDGET_S = 15
# 응답·로그에 늘어놓는 파일 수 — 넘치면 「외 N개」로 접는다. 충돌 파일이 수십 개면 목록보다 개수가 정보다.
FILES_SHOWN = 8

# 커밋 신원을 환경으로 박는다 — `commit-tree` 는 user.name/email 이 없으면 거절하는데, 콘솔 계정의 git 설정에
# 기대면 그 설정이 없는 머신에서 예측이 늘 `error` 로 떨어진다. 날짜도 고정해 같은 입력이 같은 객체를 만든다.
_GIT_ENV = {
    "LC_ALL": "C",
    "GIT_AUTHOR_NAME": "merge-predict", "GIT_AUTHOR_EMAIL": "merge-predict@localhost",
    "GIT_COMMITTER_NAME": "merge-predict", "GIT_COMMITTER_EMAIL": "merge-predict@localhost",
    "GIT_AUTHOR_DATE": "2000-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2000-01-01T00:00:00Z",
}


class _Fail(Exception):
    """예측을 접는 사유 — 밖으로는 안 나간다(`predict` 가 `error` 결과로 바꾼다)."""


class _Git:
    """마감 시각 하나를 나눠 쓰는 git 호출자 — 호출마다 남은 시간만큼만 기다린다."""

    def __init__(self, repo_path, budget_s):
        self.path = repo_path
        self.deadline = time.monotonic() + budget_s
        self.env = dict(os.environ, **_GIT_ENV)
        self.env.pop("LANGUAGE", None)

    def run(self, *args):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise _Fail("시간 예산을 넘겼다")
        try:
            p = subprocess.run(["git", "-C", self.path, *args], capture_output=True, text=True,
                               env=self.env, timeout=left, shell=False)
        except subprocess.TimeoutExpired:
            raise _Fail("시간 예산을 넘겼다") from None
        except OSError as e:
            raise _Fail(f"git 을 못 돌렸다: {e.__class__.__name__}") from None
        return p.returncode, p.stdout, p.stderr

    def sha(self, rev):
        """`rev` 의 커밋 sha. 못 읽으면 None."""
        rc, out, _e = self.run("rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}")
        out = out.strip()
        return out if rc == 0 and out else None


def _merge_tree(g, one, two):
    """(트리, 충돌 파일 목록) — 깨끗하면 목록이 비었다. git 이 판정을 못 내면 `_Fail`.

    `--no-messages` 를 모르는 git 이면 그것을 빼고 다시 부른다 — 그때 출력은 파일 목록 뒤 빈 줄 하나 다음에
    안내문이 붙으므로 빈 줄 앞까지만 읽는다. `--write-tree` 자체를 모르는 git(2.38 전)은 `_Fail` 이다."""
    rc, out, err = g.run("merge-tree", "--write-tree", "--name-only", "--no-messages", one, two)
    if rc not in (0, 1) and "no-messages" in err:
        rc, out, err = g.run("merge-tree", "--write-tree", "--name-only", one, two)
    if rc not in (0, 1):
        raise _Fail(f"merge-tree rc={rc}: {' '.join(err.split())[:160]}")
    lines = out.split("\n")
    tree = lines[0].strip()
    if not tree:
        raise _Fail("merge-tree 가 트리를 안 냈다")
    files = []
    for ln in lines[1:]:
        if not ln:
            break                                   # 안내문 앞의 빈 줄 — 파일 목록 끝
        if ln not in files:                         # --name-only 도 단계마다 같은 경로를 되풀이할 수 있다
            files.append(ln)
    if rc == 1 and not files:
        raise _Fail("merge-tree 가 충돌이라면서 파일을 안 냈다")
    return tree, files


def predict(repo_path, base_ref, ahead, my_sha, *, budget_s=BUDGET_S):
    """`base + 앞선 요청들 + 내 브랜치` 를 큐 순서로 쌓아 충돌을 예측한다 → 결과 dict. 예외를 밖으로 내지 않는다.

    `ahead` 는 워커가 처리할 순서대로 `{rid, issue_id, branch, sha}` 다(`queue_ahead`). `sha` 가 비면(이 칸이 생기기
    전 행) 그 브랜치의 지금 끝으로 대신하고, 그것도 못 읽으면 그 행은 제 차례에 「브랜치가 없다」로 빠질 것이라
    건너뛴다. 결과:

    - `status` — `clean` · `queue_conflict`(상대가 있다) · `base_conflict`(충돌하지만 앞선 요청 누구도 그 파일을
      안 건드렸다 — base 자체와 충돌) · `error`
    - `files`(내 충돌 파일) · `rivals`(그 파일을 건드린 앞선 요청, 큐 순서, 각자 겹친 `files`) · `skipped`(쌓기에서
      뺀 요청과 `why`) · `stacked`(쌓은 수) · `elapsed`(초) · `note`(error 사유)"""
    t0 = time.monotonic()
    out = {"status": "error", "files": [], "rivals": [], "skipped": [], "stacked": 0, "elapsed": 0.0, "note": ""}
    try:
        if not repo_path or not os.path.isdir(repo_path):
            raise _Fail(f"저장소 경로가 없다: {repo_path}")
        g = _Git(repo_path, budget_s)
        base = g.sha(base_ref)
        if base is None:
            raise _Fail(f"base 를 못 읽었다: {base_ref}")
        mine = g.sha(my_sha) if my_sha else None
        if mine is None:
            raise _Fail(f"내 브랜치 끝을 못 읽었다: {my_sha or '(빈 값)'}")
        stack, used = base, []
        for item in ahead:
            sha = (item.get("sha") and g.sha(item["sha"])) or g.sha(ref(item["branch"], item.get("pc") or ""))
            if sha is None:
                out["skipped"].append({**_who(item), "why": "브랜치를 못 읽었다"})
                continue
            tree, files = _merge_tree(g, stack, sha)
            if files:
                # 이 요청은 제 차례에 충돌로 빠진다 — 그 변경은 base 에 안 실린다고 본다.
                out["skipped"].append({**_who(item), "why": "앞선 쌓기와 충돌", "files": files})
                continue
            rc, new, err = g.run("commit-tree", tree, "-p", stack, "-p", sha, "-m", "merge-predict")
            if rc != 0 or not new.strip():
                raise _Fail(f"commit-tree rc={rc}: {' '.join(err.split())[:160]}")
            stack = new.strip()
            used.append({**item, "sha": sha})
        out["stacked"] = len(used)
        _tree, files = _merge_tree(g, stack, mine)
        out["files"] = files
        if not files:
            out["status"] = "clean"
            return out
        hit = set(files)
        for item in used:
            # 상대 판정은 그 요청 **자신의** 변경이다 — base 와 갈린 지점부터 그 끝까지. 이름 바꿈은 옛·새 이름을 다
            # 세야 「옮겨 간 파일」을 건드린 요청을 놓치지 않는다(--no-renames).
            rc, mb, _e = g.run("merge-base", base, item["sha"])
            if rc != 0 or not mb.strip():
                continue                            # 공통 조상이 없으면 판정 재료가 없다 — 상대로 세지 않는다
            rc, diff, err = g.run("diff", "--name-only", "--no-renames", mb.strip(), item["sha"])
            if rc != 0:
                raise _Fail(f"diff rc={rc}: {' '.join(err.split())[:160]}")
            touched = [f for f in diff.split("\n") if f in hit]
            if touched:
                out["rivals"].append({**_who(item), "files": touched})
        out["status"] = "queue_conflict" if out["rivals"] else "base_conflict"
        return out
    except _Fail as e:
        out.update(status="error", note=str(e), files=[], rivals=[])
        return out
    except Exception as e:  # noqa: BLE001 — 예측기의 결함이 등록 입구를 닫으면 안 된다
        out.update(status="error", note=f"예측 중 오류: {e.__class__.__name__}: {e}"[:200], files=[], rivals=[])
        return out
    finally:
        out["elapsed"] = round(time.monotonic() - t0, 2)


def _who(item):
    return {"rid": item["rid"], "issue_id": item["issue_id"], "branch": item["branch"]}


def queue_ahead(conn, repo, branch):
    """`repo` 저장소에서 워커가 내 등록보다 먼저 처리할 열린 요청 — 처리 순서대로.

    순서는 워커를 그대로 따른다: 도는 것(`running`)이 먼저 착지하고, 그다음 `merge_worker.drain` 이 줄마다
    `tracker.merge_req_next` 로 approved 중 가장 낮은 id 를 집는다(저장소 안 FIFO, 이슈 #1538). `waiting`(승인 모드)
    은 승인되면 같은 id 순으로 집히므로 approved 와 한 줄로 id 순에 섞는다 — 사람이 승인할 순서는 모르니 id 가
    가장 가까운 추정이다. **같은 브랜치의 열린 행은 뺀다** — 그 행이 있으면 등록은 어차피 중복으로 거절된다.
    빈 `repo` 칸은 기본 저장소로 눕힌다(`tracker._merge_repo_where` 와 같은 근거)."""
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    rows = conn.execute(
        f"SELECT id, issue_id, branch, head_sha, pc FROM merge_request WHERE state IN ({marks}) "
        "AND COALESCE(NULLIF(repo,''), ?) = ? AND branch <> ? "
        "ORDER BY CASE state WHEN 'running' THEN 0 ELSE 1 END, id ASC",
        (*tracker.MERGE_OPEN_STATES, config.MERGE_REPO_DEFAULT, repo, branch)).fetchall()
    return [{"rid": r["id"], "issue_id": r["issue_id"], "branch": r["branch"], "sha": r["head_sha"] or "",
             **({"pc": r["pc"]} if r["pc"] else {})} for r in rows]


def ref(branch, pc=""):
    """그 브랜치의 온 이름 — `pc` 가 다른 PC 면 거기서 받아 둔 것이다(이슈 #20676, `gather.pull`)."""
    return f"refs/pc/{pc}/heads/{branch}" if pc else f"refs/heads/{branch}"


def branch_state(repo_path, branch, *, pc="", budget_s=5):
    """메인 체크아웃 refs 에서 `branch`(`pc` 가 있으면 그 PC 에서 받아 둔 것)를 잰다 → `("present", sha)` · `("absent", "")` · `("unknown", "")`.

    **「없다」와 「못 쟀다」를 가른다**(이슈 #1709) — `rev-parse --verify --quiet` 의 rc 1 만 「없다」다. 경로가 없음·
    시간 초과·OSError·그 밖의 rc(git 저장소가 아님 128 등)는 「못 쟀다」다. 등록 거절은 「없다」에서만 한다 —
    「못 쟀다」로 막으면 측정기 고장이 머지 큐 입구를 닫는다(예측과 같은 fail-open)."""
    try:
        if not repo_path or not os.path.isdir(repo_path):
            return "unknown", ""
        rc, out, _e = _Git(repo_path, budget_s).run(
            "rev-parse", "--verify", "--quiet", f"{ref(branch, pc)}^{{commit}}")
    except _Fail:
        return "unknown", ""
    out = out.strip()
    if rc == 0 and out:
        return "present", out
    if rc == 1:
        return "absent", ""
    return "unknown", ""


def branch_sha(repo_path, branch, *, budget_s=5):
    """메인 체크아웃 refs 에서 `branch` 의 끝 sha — 없거나 못 읽으면 ''. 등록 행의 `head_sha` 를 채운다."""
    return branch_state(repo_path, branch, budget_s=budget_s)[1]


def commits_after(repo_path, old, new, *, budget_s=5):
    """`old` 위에 `new` 까지 더 붙은 커밋 수 — `old` 가 `new` 의 조상이 아니거나(다시 쓴 브랜치) 못 재면 None."""
    try:
        if not repo_path or not os.path.isdir(repo_path):
            return None
        g = _Git(repo_path, budget_s)
        if g.run("merge-base", "--is-ancestor", old, new)[0] != 0:
            return None
        rc, out, _e = g.run("rev-list", "--count", f"{old}..{new}")
    except _Fail:
        return None
    return int(out) if rc == 0 and out.strip().isdecimal() else None


def for_request(conn, repo, spec, branch, *, budget_s=BUDGET_S, head=None):
    """등록 한 건의 예측 → (내 브랜치 sha, 결과). 경로는 레지스트리 행의 메인 체크아웃이다(워커가 머지하는 자리).

    `head` 는 호출자가 이미 잰 브랜치 끝이다(`branch_state`) — 주면 git 을 다시 부르지 않는다."""
    path = os.path.expanduser(spec.get("path") or "")
    if head is None:
        head = branch_sha(path, branch)
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    if conn.execute(f"SELECT 1 FROM merge_request WHERE state IN ({marks}) AND COALESCE(NULLIF(repo,''), ?) = ? "
                    "AND branch = ?", (*tracker.MERGE_OPEN_STATES, config.MERGE_REPO_DEFAULT, repo, branch)).fetchone():
        # 같은 브랜치가 이미 줄에 있다 — 등록은 중복으로 거절된다(400). 예측이 409 로 그 사유를 가리지 않게 접는다.
        return head, {"status": "error", "files": [], "rivals": [], "skipped": [], "stacked": 0, "elapsed": 0.0,
                      "note": "같은 브랜치가 이미 줄에 있다"}
    ahead = queue_ahead(conn, repo, branch)
    res = predict(path, f'refs/heads/{spec["base"]}', ahead, head, budget_s=budget_s)
    return head, res


def wait_target(res, issue_id):
    """`--wait` 가 기다릴 요청 — 다른 이슈의 상대 가운데 큐 순서로 마지막 것. 없으면 None.

    같은 이슈의 상대는 기다릴 수 없다 — 머지 재개(`batch.merge_waiters`)는 머지된 이슈 **자신**을 깨우지 않는다."""
    others = [r for r in res.get("rivals") or [] if r["issue_id"] != issue_id]
    return others[-1] if others else None


# ── 글 ─────────────────────────────────────────────────────────────────

def _files(files):
    shown = ", ".join(files[:FILES_SHOWN])
    more = len(files) - FILES_SHOWN
    return shown + (f" 외 {more}개" if more > 0 else "")


def _rival(r):
    return f'큐 {r["rid"]}(#{r["issue_id"]} {r["branch"]})'


def summary(res):
    """한 줄 요약 — 응답·`[머지 대기]` 로그에 싣는다."""
    st = res["status"]
    if st == "clean":
        return f'충돌 예측: 깨끗하다(앞선 요청 {res["stacked"]}건을 쌓아 봄, {res["elapsed"]}초)'
    if st == "queue_conflict":
        return ("충돌 예측: " + " · ".join(_rival(r) for r in res["rivals"])
                + f' 와 충돌 — {_files(res["files"])}')
    if st == "base_conflict":
        return f'충돌 예측: base 와 이미 충돌 — {_files(res["files"])}'
    return f'충돌 예측 못 함 — {res["note"]}'


def _skipped_line(res):
    if not res["skipped"]:
        return ""
    return ("쌓기에서 뺀 앞선 요청(제 차례에 실패로 빠질 것): "
            + " · ".join(f'{_rival(s)} {s["why"]}' for s in res["skipped"]) + "\n")


def detail_text(res):
    """예측 상세 여러 줄 — `--check` 응답과 409 응답의 몸통."""
    lines = [summary(res)]
    if res["status"] in ("queue_conflict", "base_conflict"):
        lines.append(f'충돌 파일: {_files(res["files"])}')
        for r in res["rivals"]:
            lines.append(f'  {_rival(r)} — {_files(r["files"])}')
    text = "\n".join(lines) + "\n" + _skipped_line(res)
    if res["status"] != "error":
        text += f'(앞선 요청 {res["stacked"]}건을 쌓아 봄, {res["elapsed"]}초)\n'
    return text


def _again(pan):
    """`--wait` 뒤 다시 등록하라는 말의 명령 이름 — 판 번호를 단 요청이면 그 번호를 같이 단다(이슈 #1779)."""
    return f"merge-request(--pan {pan})" if pan else "merge-request"


def conflict_text(res, issue_id, branch, repo="", pan=0):
    """409(등록 안 함) 응답 — 무엇과 부딪히는지와 고를 길 둘. 권장 명령에 저장소를 박는다 — cwd 판별이 다른 자리에서
    그대로 복사해도 같은 저장소로 간다. 판 번호를 단 요청이면 명령에 `--pan` 도 박는다(이슈 #1779)."""
    cmd = (f'{config.CLI_BIN}/merge-request {issue_id} {branch} --green "<같은 증적>"'
           + (f" --repo {repo}" if repo else "") + (f" --pan {pan}" if pan else ""))
    text = "등록하지 않았다 — 충돌이 예측된다\n" + detail_text(res)
    if res["status"] == "base_conflict":
        return text + ("base 와 이미 충돌한다 — 워크트리에서 base 를 브랜치에 머지해 충돌을 풀고 다시 등록해라.\n"
                       f"그래도 그대로 올리려면: {cmd} --anyway\n")
    target = wait_target(res, issue_id)
    if target is not None:
        text += (f'권장: {cmd} --wait\n'
                 f'  → #{target["issue_id"]} 의 요청(큐 {target["rid"]} {target["branch"]})이 머지된 뒤 이 이슈를 깨운다(이 세션이 살아 있으면 이 세션에 글이 오고, 없으면 새 세션이 뜬다). 그때 '
                 "base 를 브랜치에 머지해 충돌을 한 번만 풀고 등록한다\n")
    else:
        text += ("상대가 모두 이 이슈 자신의 요청이라 --wait 로 기다릴 수 없다(머지 재개는 머지된 이슈 자신을 "
                 "깨우지 않는다) — 그 요청이 머지된 뒤 base 를 브랜치에 머지해 풀고 다시 등록해라.\n")
    return text + f"그래도 지금 올리려면: {cmd} --anyway\n"


def own_halt_wait_text(res, issue_id, branch, repo="", pan=0):
    """`--wait` 거절 응답 — 이 이슈가 세운 큐 정지 아래라 기다리면 교착이다(이슈 #1860). 대신 지금 올릴 명령을 준다.

    정지 중에는 정지를 건 이슈의 요청만 집으므로(이슈 #1527) `--anyway` 로 올린 요청은 앞선 요청과 쌓이지 않고 base
    위에서 돈다 — 그 요청이 초록으로 머지되면 정지가 저절로 풀리고 앞선 요청들이 밀린다."""
    cmd = (f'{config.CLI_BIN}/merge-request {issue_id} {branch} --green "<같은 증적>"'
           + (f" --repo {repo}" if repo else "") + (f" --pan {pan}" if pan else ""))
    return ("--wait 를 걸지 않았다 — 이 저장소 큐는 이 이슈가 세운 정지 아래 있다\n"
            + detail_text(res)
            + "기다릴 상대는 이 정지 때문에 밀리지 않고, 정지는 이 이슈의 요청이 초록으로 머지돼야 풀린다 — 기다리면 "
              "사람이 정지를 풀 때까지 큐 전체가 멈춘다.\n"
              "대신 지금 올려라. base 와 충돌하면 base 를 브랜치에 머지해 먼저 풀고(정지 중에는 이 이슈의 요청만 집어 "
              f"앞선 요청과 쌓이지 않는다): {cmd} --anyway\n"
              "그 요청이 초록으로 머지되면 정지가 풀린다.\n")


def conflict_log(res, branch):
    """409 때 이슈 로그 한 줄 — 다음에 뜨는 세션이 발사 프롬프트의 로그 창에서 읽는다."""
    return f"[머지 충돌 예측] {branch} 등록 안 함 — {summary(res)[len('충돌 예측: '):]}"[:400]


def wait_log(res, branch, target, pan=0):
    """`--wait` 로 멈출 때 이슈 로그 한 줄 — 머지 재개로 다시 뜬 세션이 할 일을 이 줄에서 읽는다."""
    return (f'[머지 충돌 예측 — 대기] {branch} 는 {_rival(target)} 와 {_files(target["files"])} 에서 충돌한다 — '
            f'#{target["issue_id"]} 머지 뒤 이 이슈를 깨운다(산 세션이면 그 세션에 글, 없으면 새 세션). 깨면 base 를 브랜치에 머지해 충돌을 한 번만 '
            f"풀고 {_again(pan)} 로 다시 등록해라")[:500]


def wait_text(res, target, pan=0):
    """`--wait` 200 응답 — 세션이 지금 멈춰야 한다는 것이 첫 줄이다."""
    return (f'대기 걸었다 — #{target["issue_id"]} 의 요청(큐 {target["rid"]} {target["branch"]})이 머지되면 이 이슈를 깨운다 — 이 세션이 살아 있으면 이 세션에 글이 오고, 없으면 새 세션이 뜬다\n'
            + detail_text(res)
            + "지금 멈춰라. 이 이슈는 닫지 마라(닫으면 머지 재개가 깨우지 않는다). 깨면 base 를 브랜치에 "
              f"머지해 충돌을 한 번만 풀고 {_again(pan)} 로 다시 등록한다.\n")
