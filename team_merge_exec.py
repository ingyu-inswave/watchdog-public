"""팀 머지 큐의 실행기 몫(git 일) — 팀 콘솔 P5(이슈 #1161, 하위 설계 4 의 4.2~4.4·5.4·6.1·7.1~7.3·9.2).

실행기 데몬(`executor.py`)이 머지 계열 일을 받으면 이 모듈의 처리기를 부른다. 콘솔 DB 를 열지 않는다 — 결과는
사전으로 돌려주고, 콘솔 쪽 기록 몫(`team_queue.record_*`)이 그 사전을 제출 칸에 옮긴다. 결과 꼴은 `team_queue` 머리말이 정본이다.

제출자 실행기의 일(개인 락 — 페이로드 저장소의 `merge_worker.acquire_lock(repo)`, `~/.watchdog/merge-worker.<저장소>.lock`
— 이슈 #1538 부터 저장소마다다):
- `submit`(`do_submit`): 개인 develop(로컬 `<base>`)에 쌓였고 아직 `origin/<base>` 에 없는 커밋을 bundle 하나로 떠서
  콘솔에 올린다(4.2). 결과는 키 하나 — `submitted`(제출 번호) · `empty`(올릴 것 없음, 제출 줄을 만들지 않는다) ·
  `too_big`(50MB 를 넘어 올리지 않았다, `bytes`·`commits` 를 같이 싣는다).
- `submit_after`(`do_submit_after`): 착지 뒤 개인 develop 따라잡기(9.2). 결과는 키 하나 — `fast_forwarded`(따라잡은
  sha) · `kept`(개인 develop 이 그새 움직여 그대로 둔 그 sha).
- `gate`(`do_gate`, 두 락 밖 — 게이트 자리만 쓴다): M bundle 을 받아 `refs/watchdog/gate/s<번호>` 로 들이고, 게이트
  워크트리(`.worktrees/_gate-s<번호>`, detached)에서 `origin/<base>` 커밋본 선언의 제출 게이트를 돈다(5.2). 결과는
  `verdict`(`green`·`red`·`infra`)·`sha`·`tail`·`secs`·`where`. 게이트 워크트리와 ref 는 끝나면 지운다.

머지 실행기의 일(팀 락 — `acquire_team_lock()`, `~/.watchdog/merge-team.lock`):
- `merge_prepare`(`do_prepare`): 제출 bundle 을 받아 `refs/watchdog/team/s<번호>` 로 들이고(4.3), `origin/<base>` 위에
  M 을 만들어 `refs/watchdog/team/m<번호>` 에 두고, M bundle 을 올린다(4.4). 결과 `prepared`·`m_sha` 또는 `conflict`.
- `merge_land`(`do_land`): M 의 첫 부모가 `origin/<base>` 면 비강제 push(6.1). 거절(non-ff)이나 base 이동이면 새 끝
  위의 M' 을 올리고 `regate`(5.4). 충돌이면 `conflict`, push 자격 거절이면 끝 상태 `failed` 에 `class = "push-auth"`.
  죽은 뒤 재기 때는 다시 하지 않고 잰다(`measure_land`, 결정 Y14).
- `merge_after`(`do_after`): 착지 뒤 켜진 `[[on.merge]]` 가운데 `command` 를 이 체크아웃에서 돌리고, `session`·`plugin`
  작업 키는 콘솔이 띄우도록 돌려준다(preflight F7).

락 flock 을 못 잡으면(`LOCK_NB` 라 기다리지 않는다) 끝 상태 `done` 에 키 `not_done`(사유)을 싣는다(preflight F4) —
실패가 아니다. 콘솔이 기다렸다가 같은 일을 다시 낸다.

팀 일은 로컬 `<base>` 를 움직이지 않는다 — 머지 실행기가 바꾸는 ref 는 `refs/watchdog/team/*` 와 GitHub 쪽 `<base>`
(와 push 뒤 `refs/remotes/origin/<base>`)뿐이다. M 은 체크아웃 안 임시 워크트리(`.worktrees/_team-s<번호>`, detached)에서
만든다. 여기서 로컬 `<base>` 를 움직이는 것은 `submit_after` 의 fast-forward 하나다.
"""
import fcntl
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse

import merge_bundles
import merge_worker
import repo_jobs
import repos

# 개인 develop 을 `origin/<base>` 로 fast-forward 할 때의 reflog 꼴 — 저장소의 `post-merge` 훅이 이 글자를 소스
# 브랜치 이름으로 읽는다(함께 내릴 워크트리 슬롯이 없는 이름이다, 하위 설계 4 의 9.2).
SYNC_ACTION = "watchdog sync"
_HEX_RE = re.compile(r"[0-9a-f]{7,64}")     # 콘솔이 준 머지 sha(줄인 꼴 포함) — 16진만 git 인자로 넘긴다
LOCK_BUSY = "개인 락을 다른 일이 쥐고 있다(게이트나 야간 실행) — 끝나지 않음"
# 팀 락(전역 제약) — 머지 실행기의 준비·착지·머지 뒤 작업이 한 번에 하나. 시험이 `tmp_path` 로 돌린다.
TEAM_LOCK_PATH = os.path.expanduser("~/.watchdog/merge-team.lock")
TEAM_LOCK_BUSY = "팀 락을 다른 일이 쥐고 있다(준비·착지·머지 뒤 작업) — 끝나지 않음"
MISSING_PREREQ = "제출자의 origin/{base} 가 GitHub 에 없는 커밋을 가리킨다"
CRASHED = "머지 실행기가 착지 도중 멈췄다"
# M 을 만드는 임시 워크트리에서는 저장소 훅(post-checkout·post-merge — 슬롯 재기동 따위)을 돌리지 않는다.
_NO_HOOKS = ("-c", "core.hooksPath=/dev/null")
# push 자격 거절(401·403) — GitHub https 와 ssh 의 문구.
_AUTH_RE = re.compile(r"\b40[13]\b|Authentication failed|Permission to \S+ denied|Permission denied \(publickey"
                      r"|could not read Username|Invalid username or password", re.I)


class PushUnmeasured(subprocess.TimeoutExpired):
    """착지 push 가 모호하게 끝났고(시간 초과 따위) 다시 잴 수도 없다 — 올라갔는지 모른다. `TimeoutExpired` 라서 실행기
    `_call` 이 `uncertain` 으로 접는다(결정 Y14 의 「확인 불가」 — 콘솔이 머지 실행기를 막고 사람이 푼다)."""

    def __init__(self, msg):
        super().__init__(["git", "push"], 0)
        self.msg = msg

    def __str__(self):
        return self.msg


class GitError(Exception):
    """git 한 걸음이 실패했다 — 실행기가 일을 `failed` 로 보고한다(`executor._call` 의 접기)."""


def _checkout(conf, repo):
    """이 실행기의 그 저장소 체크아웃(`executor.toml` 의 `[repos]`). 없으면 GitError — 콘솔이 넣은 경로를 믿지 않는다."""
    path = ((conf.get("repos") or {}).get(repo) or "") if isinstance(repo, str) else ""
    if not path:
        raise GitError(f"이 실행기에 저장소 {repo!r} 의 체크아웃이 없다 — executor.toml [repos] 를 확인")
    return path


def _personal_lock(repo):
    """그 저장소의 개인 락(`merge_worker.acquire_lock(repo)`) — 열린 락 또는 None(다른 일이 쥐었다). 저장소 키가 락
    이름에 못 실을 꼴이면(executor.toml `[repos]` 의 키) 이 모듈의 보통 실패인 GitError 다(ValueError 를 새지 않는다)."""
    if not merge_worker.valid_repo_key(repo):
        raise GitError(f"저장소 키 {repo!r} 는 락 이름에 못 싣는 꼴이다 — executor.toml [repos] 를 확인")
    return merge_worker.acquire_lock(repo)


def _git(cwd, *args, env_extra=None):
    rc, out, err = merge_worker._git(cwd, *args, env_extra=env_extra)
    if rc != 0:
        raise GitError(f"git {' '.join(args[:2])} 실패(rc={rc}): {(err or out)[:300]}")
    return out


def _fetch(cwd, *args):
    """`git fetch …` — 실패하면 한 번 다시 친다(하위 설계 4 의 7.2 — 두 락의 일이 같은 `refs/remotes/origin/*` 을 써서
    ref 잠금 충돌이 날 수 있다). 두 번째도 실패하면 GitError."""
    if merge_worker._git(cwd, "fetch", *args)[0] != 0:
        _git(cwd, "fetch", *args)


def _fetch_base(cwd, base):
    """`git fetch origin <base>` — `refs/remotes/origin/<base>` 를 고친다."""
    _fetch(cwd, "origin", base)


def _sha(cwd, ref):
    return _git(cwd, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")


def requests_in_bundle(cwd, merged, src, head):
    """묶음(`src..head`)에 든 개인 큐 요청 번호 — `merged` 는 (요청 번호, 머지 sha) 목록. 콘솔의 머지 sha 는 줄인 꼴
    (`merge_worker` 의 `rev-parse --short`)이라 먼저 이 체크아웃에서 커밋으로 푼다(`rev-parse --verify <sha>^{commit}`).
    못 풀면(없거나 모호하다) 뺀다. 푼 sha 가 `head` 의 조상이고 `src` 의 조상이 아니면 묶음 안이다
    (`git merge-base --is-ancestor`). 번호 순, 겹침 없이."""
    out = set()
    for rid, short in merged:
        if not _HEX_RE.fullmatch(short or ""):
            continue
        rc, sha, _err = merge_worker._git(cwd, "rev-parse", "--verify", "--quiet", f"{short}^{{commit}}")
        if rc != 0 or not sha:
            continue
        in_head = merge_worker._git(cwd, "merge-base", "--is-ancestor", sha, head)[0] == 0
        if in_head and merge_worker._git(cwd, "merge-base", "--is-ancestor", sha, src)[0] != 0:
            out.add(int(rid))
    return sorted(out)


def merged_candidates(client, repo):
    """콘솔이 아는 이 실행기의 `merged` 이고 아직 제출에 안 실린 요청 — (요청 번호, 머지 sha) 목록(결정 T8a,
    `GET /api/merge/submissions/merged?repo=`). 실행기 머신에는 콘솔 DB 가 없어 콘솔에 묻는다."""
    got = client.get(f"{merge_bundles.MERGED_API}?{urllib.parse.urlencode({'repo': repo})}")
    return [(int(r["id"]), str(r["sha"])) for r in got.get("merged") or []]


def do_submit(payload, conf, client):
    """`submit` 한 건(하위 설계 4 의 4.2). 개인 락 안에서: `git fetch origin <base>` → `src_origin_sha`(=`origin/<base>`),
    `head_sha`(=로컬 `<base>`) → 앞선 커밋이 0 이면 `empty` → 묶음에 든 요청을 가를 후보를 콘솔에서 받고
    (`merged_candidates`) → `git bundle create <임시> <base> --not <src>` → 크기가 `merge_bundles.BUNDLE_MAX` 를 넘으면
    올리지 않고 `too_big` → 아니면 `POST /api/merge/submissions?…`(R5, Task 7 이 정한 쿼리 꼴)로 올리고 `submitted`."""
    repo, base, trigger = payload.get("repo"), payload.get("base"), payload.get("trigger")
    cwd = _checkout(conf, repo)
    lock = _personal_lock(repo)
    if lock is None:
        return "done", {"not_done": LOCK_BUSY}
    try:
        _fetch_base(cwd, base)
        src = _sha(cwd, f"refs/remotes/origin/{base}")
        head = _sha(cwd, f"refs/heads/{base}")
        commits = int(_git(cwd, "rev-list", "--count", f"{src}..{head}"))
        if commits == 0:
            return "done", {"empty": True}
        merged = merged_candidates(client, repo)
        with tempfile.TemporaryDirectory(prefix="watchdog-submit-") as d:
            path = os.path.join(d, "submit.bundle")
            _git(cwd, "bundle", "create", path, f"refs/heads/{base}", "--not", src)
            size = os.path.getsize(path)
            if size > merge_bundles.BUNDLE_MAX:
                return "done", {"too_big": True, "bytes": size, "commits": commits}
            reqs = requests_in_bundle(cwd, merged, src, head)
            query = urllib.parse.urlencode({"repo": repo, "base": base, "head": head, "src": src,
                                            "commits": commits, "requests": ",".join(map(str, reqs)),
                                            "trigger": trigger})
            got = client.upload(f"{merge_bundles.API}?{query}", path)
        return "done", {"submitted": int(got["submission"])}
    finally:
        lock.close()


def do_submit_after(payload, conf):
    """`submit_after` 한 건(하위 설계 4 의 9.2). 개인 락 안에서 `git fetch origin <base>` 뒤, 로컬 `<base>` 가 아직
    `head_sha`(제출한 끝) 그대로면 체크아웃된 `<base>` 에서 `GIT_REFLOG_ACTION="watchdog sync" git merge --ff-only
    origin/<base>` → `fast_forwarded`. 그새 개인 큐가 더 머지해 움직였으면 그대로 둔다 → `kept`. 따로 머지 커밋을
    만들지 않는다(결정 Y21). 메인 체크아웃이 `<base>` 에 있지 않으면 `failed` — 개인 큐 머지와 같은 전제다."""
    repo, base, head_sha = payload.get("repo"), payload.get("base"), payload.get("head_sha")
    cwd = _checkout(conf, repo)
    lock = _personal_lock(repo)
    if lock is None:
        return "done", {"not_done": LOCK_BUSY}
    try:
        _fetch_base(cwd, base)
        local = _sha(cwd, f"refs/heads/{base}")
        if local != head_sha:
            return "done", {"kept": local}
        at = _git(cwd, "symbolic-ref", "--short", "HEAD")
        if at != base:
            raise GitError(f"{cwd} 가 {at} 에 있다 — {base} 를 체크아웃한 체크아웃만 따라잡는다")
        target = _sha(cwd, f"refs/remotes/origin/{base}")
        rc, out, err = merge_worker._git_merge_retrying_index_lock(
            cwd, "--ff-only", target, env_extra={"GIT_REFLOG_ACTION": SYNC_ACTION})
        # 시간 초과(124)여도 머지는 됐을 수 있다 — `post-merge` 훅(슬롯 재기동)이 길면 그렇다. 끝을 다시 잰다.
        if _sha(cwd, f"refs/heads/{base}") != target:
            raise GitError(f"fast-forward 실패(rc={rc}): {(err or out)[:300]}")
        return "done", {"fast_forwarded": target}
    finally:
        lock.close()


# ── 제출자 실행기의 팀 게이트(`gate`, 하위 설계 4 의 5.2·5.3) ──────────────────────────

# 게이트 자식 환경에서 지우는 이름(전역 제약) — 콘솔 자리와 토큰. 실행기 토큰은 env 가 아니라 `executor.toml` 의
# `token` 칸이라 게이트 코드가 그 파일을 읽는 것은 이것으로 못 막는다(spec Y15 와 같은 층의 대가).
GATE_ENV_SCRUB = ("CLAUDE_CONFIG_DIR", "CLAUDE_JOB_DIR", "WATCHDOG_TOKEN", "WATCHDOG_TOKEN_FILE", "WATCHDOG_OPS")
# 실행기 설정 `[gate] where = "remote"` 여도 팀 게이트는 로컬로 돈다(계획 결정 R3) — 꼬리 머리와 실행기 로그의 한 줄.
GATE_LOCAL_ONLY = "팀 게이트는 로컬로 돈다(실행기 설정 [gate] where = \"remote\" 는 개인 큐 게이트에만 먹는다)"
GATE_TAIL_CHARS = 8000      # 결과에 싣는 출력 꼬리 — 표식 줄은 이 밖에 있어도 따로 싣는다
_MARK_SPAN = 200            # 꼬리 밖 표식 줄이 길 때 표식 앞뒤로 싣는 글자 수


def _gate_ref(sid):
    return f"refs/watchdog/gate/s{int(sid)}"


def _gate_env():
    """팀 게이트 자식의 환경 — 개인 큐 게이트와 같은 몫(`merge_worker._gate_env`)에서 `GATE_ENV_SCRUB` 를 더 지운다."""
    env = merge_worker._gate_env()
    for k in GATE_ENV_SCRUB:
        env.pop(k, None)
    return env


def _gate_tail(text, marks):
    """출력 꼬리(`GATE_TAIL_CHARS`) — 꼬리에 없는 표식은 그 표식이 든 출력 줄(길면 표식 앞뒤 `_MARK_SPAN` 자)을 앞에
    붙인다. 콘솔이 이 꼬리로 표식을 다시 잰다(5.7). 표식 글자를 따로 지어 넣지 않는다 — 출력에 있는 줄만 싣는다."""
    tail = text[-GATE_TAIL_CHARS:]
    head = []
    for mark in marks:
        if not mark or mark in tail:
            continue
        i = text.rfind(mark)
        if i < 0:
            continue
        start = max(text.rfind("\n", 0, i) + 1, i - _MARK_SPAN)
        end = text.find("\n", i)
        end = len(text) if end < 0 else end
        head.append(text[start:min(end, i + len(mark) + _MARK_SPAN)])
    return "".join(f"{ln}\n" for ln in head) + tail


def _run_submit_gate(spec, gate_cwd, timeout):
    """제출 게이트 명령 한 번 → `(verdict, 출력, 요약 줄)`. 판정은 `merge_worker.gate_verdict` 그대로(종료코드 0 +
    표식 전부). 시한을 넘기면 그룹째 거두고(`merge_worker._run_gate_cmd`) 인프라 실패, 명령을 못 띄우면 빨강
    (개인 큐 `_local_gate` 와 같다 — M 의 트리에 게이트 명령이 없다)."""
    try:
        g = merge_worker._run_gate_cmd(spec["cmd"], cwd=gate_cwd, timeout=timeout, env=_gate_env())
    except subprocess.TimeoutExpired as e:
        out = merge_worker._as_text(e.stdout) + merge_worker._as_text(e.stderr)
        return "infra", out, f"팀 게이트가 제한 시간({timeout}초) 안에 끝나지 않았다"
    except OSError as e:
        return "red", "", (f'게이트 명령을 못 돌렸다: {" ".join(spec["cmd"])} (cwd {spec["cwd"] or "."}) — '
                           f"{type(e).__name__}: {e}")
    text = (g.stdout or "") + (g.stderr or "")
    ok, summary = merge_worker.gate_verdict({"gate_marks": spec["marks"]}, text, g.returncode)
    return ("green" if ok else "red"), text, summary


def do_gate(payload, conf, client, report_lease=None):
    """`gate` 한 건(하위 설계 4 의 5.2 다섯 걸음). 두 락 밖이다(게이트 자리는 콘솔이 센다, 7.2).

    1. `git fetch origin <base>` 뒤 선언을 `origin/<base>` 커밋본에서 읽는다 — `repos.read_manifest` →
       `validate_manifest` → `submit_of`(preflight F3). 페이로드에 명령 글자가 없다. 읽은 선언(`sha`·`text`)은 결과
       `manifest` 에 실린다 — 콘솔이 표식을 이 선언으로 재고 제 사본을 갈아 끼운다(콘솔과 실행기가 다른 선언으로 재지
       않게).
    2. M bundle(`GET …/<번호>/m`, 재게이트 횟수 없이 — 콘솔이 지금 M 을 준다, preflight F8)을 받아 선행 커밋을 보고
       (빠졌으면 `git fetch origin` 한 번 뒤 다시) `refs/watchdog/gate/s<번호>` 로 들인다. 끝이 `m_sha` 가 아니면 `failed`.
    3. `.worktrees/_gate-s<번호>` 를 M 에 detached 로 만들고(저장소 훅 없이) 선언 제출 게이트를 돈다. 시한은 선언의
       `timeout` 이다. 그 전에 `report_lease(timeout)` 로 콘솔 임대를 그 시한 + 600초로 늘린다 — 콘솔이 받았다고(참)
       답하지 않으면 페이로드 `deadline`(콘솔의 임대 = 기한 + 600초)이 더 짧을 때 그것이 시한이다. 환경은 `_gate_env`.
       실행기 설정 `[gate] where` 가 `remote` 여도 로컬로 돌고 꼬리 머리에 `GATE_LOCAL_ONLY` 한 줄(R3).
    4. 판정은 개인 큐와 같다. 시간 초과는 `infra`. 결과 `{"verdict", "sha", "tail", "secs", "where": "local",
       "manifest": {"sha", "text"}}` —
       빨강·인프라면 꼬리 끝 줄이 그 까닭이다(콘솔이 끝 줄을 사유로 쓴다).
    5. 게이트 워크트리와 ref 를 지운다 — 앞 실행의 잔재도 먼저 치운다. 지우기가 실패해도 결과는 보고한다.
    개인 develop 과 세션 워크트리는 건드리지 않는다. git 걸음이 실패하면 `failed`(콘솔은 인프라 실패로 친다)."""
    repo, base = payload.get("repo"), payload.get("base")
    sid, m_sha = int(payload["submission"]), str(payload.get("m_sha") or "")
    cwd = _checkout(conf, repo)
    ref, temp = _gate_ref(sid), os.path.join(cwd, ".worktrees", f"_gate-s{sid}")
    remote = ((conf.get("gate") or {}).get("where") or "local") == "remote"
    if remote:
        print(f"[team_merge_exec] 제출 #{sid}: {GATE_LOCAL_ONLY}", file=sys.stderr, flush=True)
    _gate_cleanup(cwd, ref, temp)
    try:
        _fetch_base(cwd, base)
        base_sha, text, err = repos.read_manifest(cwd, base, repos.DEFAULT_MANIFEST)
        if err:
            raise GitError(err)
        m, why = repos.validate_manifest(text, base=base)
        if m is None:
            raise GitError(f"선언 오류(origin/{base}): {why}")
        spec = repos.submit_of(m)
        with tempfile.TemporaryDirectory(prefix="watchdog-gate-") as d:
            bundle = os.path.join(d, "m.bundle")
            client.download(f"{merge_bundles.API}/{sid}/m", bundle)
            if not _bundle_ok(cwd, bundle):
                _fetch(cwd, "origin")
                if not _bundle_ok(cwd, bundle):
                    return "failed", {"error": f"M bundle 의 선행 커밋이 이 체크아웃에 없다(origin/{base} 를 받아도)"}
            _fetch(cwd, bundle, f"{_m_ref(sid)}:{ref}")
        got = _sha(cwd, ref)
        if got != m_sha:
            return "failed", {"error": f"M bundle 의 끝({got[:12]})이 페이로드 m_sha({m_sha[:12]})와 다르다"}
        _git(cwd, *_NO_HOOKS, "worktree", "add", "--detach", temp, got)
        deadline = payload.get("deadline")
        timeout = spec["timeout"]
        extended = report_lease is not None and report_lease(timeout) is True
        if not extended and isinstance(deadline, int) and not isinstance(deadline, bool) and 0 < deadline < timeout:
            timeout = deadline
        t0 = time.monotonic()
        verdict, out, summary = _run_submit_gate(spec, os.path.join(temp, spec["cwd"] or ""), timeout)
        secs = int(time.monotonic() - t0)
        tail = _gate_tail(out, spec["marks"])
        if remote:
            tail = f"{GATE_LOCAL_ONLY}\n{tail}"
        if verdict != "green":
            tail = (tail if not tail or tail.endswith("\n") else tail + "\n") + summary + "\n"
        return "done", {"verdict": verdict, "sha": got, "tail": tail, "secs": secs, "where": "local",
                        "manifest": {"sha": base_sha, "text": text}}
    except GitError as e:
        return "failed", {"error": str(e)}
    finally:
        _gate_cleanup(cwd, ref, temp)


def _gate_cleanup(cwd, ref, temp):
    """게이트 워크트리와 ref 를 지운다 — 없어도 조용히, 실패해도 결과 보고를 막지 않는다(stderr 한 줄)."""
    try:
        merge_worker._cleanup_temp_worktree(cwd, temp)
        rc, out, err = merge_worker._git(cwd, "update-ref", "-d", ref)
        if rc != 0:
            print(f"[team_merge_exec] {ref} 를 못 지웠다: {(err or out)[:200]}", file=sys.stderr, flush=True)
    except Exception as e:                                      # noqa: BLE001 — 정리는 최선 노력
        print(f"[team_merge_exec] 게이트 정리 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


# ── 머지 실행기의 팀 락 일(`merge_prepare`·`merge_land`·`merge_after`) ─────────────────

def acquire_team_lock():
    """팀 락 flock(`TEAM_LOCK_PATH`). 잡으면 파일 객체(닫으면 풀린다 — 부른 쪽이 들고 있어야 한다), 못 잡으면 None."""
    os.makedirs(os.path.dirname(TEAM_LOCK_PATH), exist_ok=True)
    f = open(TEAM_LOCK_PATH, "w")
    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _sub_ref(sid):
    return f"refs/watchdog/team/s{int(sid)}"


def _m_ref(sid):
    return f"refs/watchdog/team/m{int(sid)}"


_TEAM_REF_RE = re.compile(r"^refs/watchdog/team/[sm]([0-9]+)$")


def _drop_team_refs(cwd, sid):
    """그 제출의 팀 ref 둘(`s<n>`·`m<n>`)을 지운다 — 제출이 끝났다(4.3 4걸음). 없어도 조용히, 실패해도 결과를 막지 않는다."""
    for ref in (_sub_ref(sid), _m_ref(sid)):
        rc, out, err = merge_worker._git(cwd, "update-ref", "-d", ref)
        if rc != 0:
            print(f"[team_merge_exec] {ref} 를 못 지웠다: {(err or out)[:200]}", file=sys.stderr, flush=True)


def prune_team_refs(cwd, client, repo, keep):
    """끝난 제출의 팀 ref 를 지운다(4.3 4걸음) — 지운 제출 번호 목록. 착지·충돌처럼 실행기가 끝을 아는 것은 그 자리에서
    지우고(`_drop_team_refs`), 게이트 빨강·취소·인프라 상한처럼 콘솔이 정한 끝은 여기서 거둔다: 팀 락 일(준비·착지)이
    시작할 때 이 체크아웃의 `refs/watchdog/team/` 가운데 콘솔이 열렸다고 하지 않는 번호(`merge_bundles.OPEN_API`)를
    지운다. 지금 일의 제출(`keep`)은 남긴다. 팀 락 안에서 부르므로 그 사이 새 ref 가 생기지 않는다(ref 는 준비만 만든다).
    최선 노력 — 목록을 못 받거나 꼴이 틀리면 아무것도 지우지 않는다."""
    try:
        refs = _git(cwd, "for-each-ref", "--format=%(refname)", "refs/watchdog/team/").split()
        ids = {int(m.group(1)) for m in map(_TEAM_REF_RE.match, refs) if m} - {int(keep)}
        if not ids:
            return []
        got = (client.get(f"{merge_bundles.OPEN_API}?{urllib.parse.urlencode({'repo': repo})}") or {}).get("open")
        if not isinstance(got, list):
            return []
        gone = sorted(ids - {x for x in got if isinstance(x, int)})
        for n in gone:
            _drop_team_refs(cwd, n)
        return gone
    except Exception as e:                                      # noqa: BLE001 — 정리는 최선 노력
        print(f"[team_merge_exec] 끝난 제출의 팀 ref 정리 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return []


def _ancestor(cwd, a, b):
    """`a` 가 `b` 의 조상(같음 포함)인가. 없는 커밋이면 아니다."""
    return merge_worker._git(cwd, "merge-base", "--is-ancestor", a, b)[0] == 0


def _bundle_ok(cwd, path):
    """`git bundle verify` — 통과면 True, 빠진 선행 커밋이면 False, 그 밖의 실패(깨진 파일 따위)는 GitError."""
    rc, out, err = merge_worker._git(cwd, "bundle", "verify", path)
    if rc == 0:
        return True
    if "prerequisite" in f"{err}\n{out}".lower():
        return False
    raise GitError(f"제출 bundle 이 깨졌다(rc={rc}): {(err or out)[:300]}")


def _merge_on(cwd, sid, base, onto):
    """`onto`(그 순간의 `origin/<base>` 끝) 위에 제출 ref 를 `--no-ff` 로 합친 M → `(M, None)`, 충돌이면 `(None, 파일 목록)`.
    M 은 `refs/watchdog/team/m<번호>` 에 둔다. 임시 워크트리는 detached 라 브랜치를 움직이지 않고, 앞 실행이 남긴
    잔재를 먼저 치우고 끝나면 지운다(`merge_worker._cleanup_temp_worktree`)."""
    head = _sha(cwd, _sub_ref(sid))
    if _ancestor(cwd, head, onto):
        raise GitError(f"제출 #{sid} 의 묶음이 이미 origin/{base} 에 있다 — 만들 M 이 없다")
    temp = os.path.join(cwd, ".worktrees", f"_team-s{int(sid)}")
    merge_worker._cleanup_temp_worktree(cwd, temp)
    try:
        _git(cwd, *_NO_HOOKS, "worktree", "add", "--detach", temp, onto)
        rc, out, err = merge_worker._git(temp, *_NO_HOOKS, "merge", "--no-ff", "-m",
                                         f"Merge submission #{int(sid)} into {base}", head)
        if rc != 0:
            files = [f for f in _git(temp, "diff", "--name-only", "--diff-filter=U").splitlines() if f]
            if files:
                return None, files
            raise GitError(f"M 을 못 만들었다(rc={rc}): {(err or out)[:300]}")
        m = _sha(temp, "HEAD")
        _git(cwd, "update-ref", _m_ref(sid), m)
        return m, None
    finally:
        merge_worker._cleanup_temp_worktree(cwd, temp)


def _upload_m(cwd, client, sid, src, head, regate):
    """M bundle(`--not <src_origin_sha> <head_sha>` — 제출자 PC 가 이미 가진 둘, 4.4)을 떠서 `regate` 자리에 올린다."""
    with tempfile.TemporaryDirectory(prefix="watchdog-m-") as d:
        path = os.path.join(d, "m.bundle")
        _git(cwd, "bundle", "create", path, _m_ref(sid), "--not", src, head)
        client.upload(f"{merge_bundles.API}/{int(sid)}/m?{urllib.parse.urlencode({'regate': int(regate)})}", path)


def do_prepare(payload, conf, client):
    """`merge_prepare` 한 건(하위 설계 4 의 4.3·4.4). 팀 락 안에서: 제출 bundle 받기 → `git bundle verify`(빠진 선행
    커밋이면 `git fetch origin` 한 번 뒤 다시, 그래도면 `failed`) → `git fetch <bundle> <base>:refs/watchdog/team/s<n>`
    (끝이 `head_sha` 가 아니면 `failed`) → `git fetch origin <base>` → 그 끝 위에 M(충돌이면 `conflict`) → M bundle 을
    재게이트 0 자리에 올리고 `prepared`. 시작할 때 끝난 제출의 팀 ref 를 거두고(`prune_team_refs`), 충돌·실패로
    끝나면(그 제출은 끝난다) 이 제출의 팀 ref 도 지운다(4.3 4걸음)."""
    repo, base = payload.get("repo"), payload.get("base")
    cwd = _checkout(conf, repo)
    sid, head, src = int(payload["submission"]), payload.get("head_sha"), payload.get("src_origin_sha")
    lock = acquire_team_lock()
    if lock is None:
        return "done", {"not_done": TEAM_LOCK_BUSY}
    ended = False
    try:
        prune_team_refs(cwd, client, repo, sid)
        with tempfile.TemporaryDirectory(prefix="watchdog-prepare-") as d:
            bundle = os.path.join(d, "s.bundle")
            client.download(f"{merge_bundles.API}/{sid}/bundle", bundle)
            if not _bundle_ok(cwd, bundle):
                _fetch(cwd, "origin")
                if not _bundle_ok(cwd, bundle):
                    ended = True
                    return "failed", {"error": MISSING_PREREQ.format(base=base)}
            _fetch(cwd, bundle, f"{base}:{_sub_ref(sid)}")
        got = _sha(cwd, _sub_ref(sid))
        if got != head:
            ended = True
            return "failed", {"error": f"제출 bundle 의 끝({got[:12]})이 제출의 head_sha({str(head)[:12]})와 다르다"}
        _fetch_base(cwd, base)
        m, conflict = _merge_on(cwd, sid, base, _sha(cwd, f"refs/remotes/origin/{base}"))
        if conflict is not None:
            ended = True
            return "done", {"conflict": conflict}
        _upload_m(cwd, client, sid, src, head, 0)
        return "done", {"prepared": True, "m_sha": m}
    except GitError as e:
        ended = True
        return "failed", {"error": str(e)}
    finally:
        if ended:
            _drop_team_refs(cwd, sid)
        lock.close()


def _push(cwd, sid, base, m):
    """착지 push — `git push origin refs/watchdog/team/m<n>:refs/heads/<base>`, 비강제(6.1). → `"landed"` ·
    `"landed-measured"`(push 는 실패로 끝났지만 다시 재 보니 M 이 이미 `origin/<base>` 에 있다 — 시간 초과로 끊겼지만
    올라갔다. 추적 ref 는 그 fetch 가 이미 맞췄다) · `"rejected"`(non-ff — base 가 움직였다) · `("push-auth", 글)`.
    그 밖의 실패는 다시 잰다 — M 이 없으면 GitError(`failed`), 다시 잴 수도 없으면 `PushUnmeasured`(`uncertain`)."""
    rc, out, err = merge_worker._git(cwd, "push", "origin", f"{_m_ref(sid)}:refs/heads/{base}")
    if rc == 0:
        return "landed"
    text = f"{err}\n{out}".strip()
    if "[rejected]" in text:
        return "rejected"
    if _AUTH_RE.search(text):
        return "push-auth", text[:300]
    try:
        _fetch_base(cwd, base)
    except GitError as e:
        raise PushUnmeasured(f"push 가 모호하게 끝났고(rc={rc}: {text[:200]}) 다시 잴 수도 없다 — {e}") from None
    if _ancestor(cwd, m, f"refs/remotes/origin/{base}"):
        return "landed-measured"
    raise GitError(f"push 실패(rc={rc}): {text[:300]}")


def _track_landed(cwd, base, m):
    """push 가 성공한 뒤 `refs/remotes/origin/<base>` 를 M 으로 — 최선 노력. 개인 락 일의 fetch 가 같은 ref 를 잠그고
    있을 수 있어(7.2) 한 번 다시 치고, 그래도 안 되면 남기기만 한다. 착지는 이미 GitHub 에서 끝난 사실이라 이 실패로
    `landed` 를 잃지 않는다(다음 fetch 가 맞춘다)."""
    ref = f"refs/remotes/origin/{base}"
    for _ in range(2):
        rc, out, err = merge_worker._git(cwd, "update-ref", ref, m)
        if rc == 0:
            return
    print(f"[team_merge_exec] 착지 뒤 {ref} 를 못 옮겼다(다음 fetch 가 맞춘다): {(err or out)[:200]}",
          file=sys.stderr, flush=True)


def do_land(payload, conf, client):
    """`merge_land` 한 건(하위 설계 4 의 5.4·6.1). 팀 락 안에서 `git fetch origin <base>` 뒤, `origin/<base>` 가 M 의 첫
    부모면 비강제 push — 성공이면 `refs/remotes/origin/<base>` 를 M 으로 맞추고 `landed`. non-ff 거절이나 첫 부모가
    아니면(base 가 움직였다) 새 끝 위에 M' 을 만들어 다음 재게이트 자리(`regate_count + 1`, 상한
    `team_queue.REGATE_MAX` — 예약 중에는 그 자리를 덮는다)에 올리고 `regate`. 충돌이면 `conflict`. push 자격 거절
    (401·403)이면 끝 상태 `failed` 에 `class = "push-auth"`(관리자 알림은 콘솔 기록 몫). push 가 모호하게 끝났고 다시 잴
    수도 없으면 `PushUnmeasured` 를 올려 실행기가 `uncertain` 으로 보고한다. push 뒤 추적 ref 옮기기는 최선 노력이다.
    로컬 `<base>` 는 건드리지 않는다. 시작할 때 끝난 제출의 팀 ref 를 거두고(`prune_team_refs`), 제출이 끝나는 결과
    (착지·충돌·실패)면 이 제출의 팀 ref 도 지운다 — 재게이트와 확인 불가(`PushUnmeasured`)는 남긴다(4.3 4걸음)."""
    import team_queue       # 지연 import — 재게이트 상한 하나만 빌린다
    repo, base = payload.get("repo"), payload.get("base")
    cwd = _checkout(conf, repo)
    sid, head, src = int(payload["submission"]), payload.get("head_sha"), payload.get("src_origin_sha")
    regate = min(int(payload.get("regate_count") or 0) + 1, team_queue.REGATE_MAX)
    lock = acquire_team_lock()
    if lock is None:
        return "done", {"not_done": TEAM_LOCK_BUSY}
    ended = False
    try:
        prune_team_refs(cwd, client, repo, sid)
        _fetch_base(cwd, base)
        m = _sha(cwd, str(payload.get("m_sha") or ""))
        _git(cwd, "update-ref", _m_ref(sid), m)          # 착지하는 것은 게이트가 본 M 이다
        origin = _sha(cwd, f"refs/remotes/origin/{base}")
        if _sha(cwd, f"{m}^1") == origin:
            pushed = _push(cwd, sid, base, m)
            if pushed == "landed":
                _track_landed(cwd, base, m)
            if pushed in ("landed", "landed-measured"):
                ended = True
                return "done", {"landed": m}
            if pushed != "rejected":
                ended = True
                return "failed", {"class": "push-auth", "error": f"push 자격 거절: {pushed[1]}"}
            _fetch_base(cwd, base)
            origin = _sha(cwd, f"refs/remotes/origin/{base}")
        new_m, conflict = _merge_on(cwd, sid, base, origin)
        if conflict is not None:
            ended = True
            return "done", {"conflict": conflict}
        _upload_m(cwd, client, sid, src, head, regate)
        return "done", {"regate": new_m}
    except GitError as e:
        ended = True
        return "failed", {"error": str(e)}
    finally:
        if ended:
            _drop_team_refs(cwd, sid)
        lock.close()


def measure_land(payload, conf):
    """죽은 뒤 재기 때 `merge_land` 를 다시 하지 않고 잰다(결정 Y14, 7.3). `git fetch origin <base>` 뒤 `head_sha` 가
    `origin/<base>` 의 조상이면 `{"landed": <sha>, "measured": True}`(M 이 거기 있으면 M, 아니면 그 끝), 아니면
    `{"error": CRASHED …, "measured": True}`(실행기가 끝 상태 `failed` 로 보고한다). 잴 수 없으면(fetch 실패) GitError —
    실행기는 그대로 `uncertain` 을 보고한다. 팀 락은 잡지 않는다(데몬이 막 떠서 도는 팀 일이 없다)."""
    base, head, m = payload.get("base"), str(payload.get("head_sha") or ""), str(payload.get("m_sha") or "")
    cwd = _checkout(conf, payload.get("repo"))
    _fetch_base(cwd, base)
    origin = _sha(cwd, f"refs/remotes/origin/{base}")
    if head and _ancestor(cwd, head, origin):
        return {"landed": m if m and _ancestor(cwd, m, origin) else origin, "measured": True}
    return {"error": f"{CRASHED} — head_sha 가 origin/{base} 에 없다", "measured": True}


def _run_hook(cwd, repo, task, sha):
    """`command` 머지 뒤 작업 하나를 이 체크아웃에서(`repo_jobs.run_command`) → `{"key","ok","detail"}`."""
    p = {"repo": repo, "task": task.key, "trigger": "merge", "command": list(task.run), "timeout": task.timeout,
         "commit": sha}
    try:
        (ok, detail), _state, _result = repo_jobs.run_command(p, resolve_path=lambda _r: cwd)
    except Exception as e:                                      # noqa: BLE001 — Refused 포함
        ok, detail = False, f"{type(e).__name__}: {e}"
    return {"key": task.key, "ok": bool(ok), "detail": str(detail)[:300]}


def _sync_checkout(cwd, base, target, repo):
    """머지 뒤 작업 전에 머지 실행기 체크아웃을 착지한 끝으로 — 훅이 착지한 내용을 보게(결정 T9b). `do_submit_after`
    와 같은 길(`repo` 의 개인 락, `GIT_REFLOG_ACTION="watchdog sync" git merge --ff-only`)이고, 체크아웃이 `<base>` 에 있고 추적
    파일 변경이 없고 fast-forward 할 수 있을 때만 움직인다. 로컬 `<base>` 가 이미 `target` 을 품으면 그대로 둔다.
    → 훅이 착지한 내용을 보면 True, 아니면(다른 브랜치·더러움·갈라짐·개인 락 사용 중·ff 실패) False(`stale`)."""
    local = merge_worker._git(cwd, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}^{{commit}}")[1]
    at = merge_worker._git(cwd, "symbolic-ref", "--quiet", "--short", "HEAD")[1]
    if not local or at != base:
        return False
    if _ancestor(cwd, target, local):
        return True
    rc, dirty, _err = merge_worker._git(cwd, "status", "--porcelain", "--untracked-files=no")
    if rc != 0 or dirty or not _ancestor(cwd, local, target):
        return False
    lock = _personal_lock(repo)
    if lock is None:
        return False
    try:
        merge_worker._git_merge_retrying_index_lock(cwd, "--ff-only", target,
                                                     env_extra={"GIT_REFLOG_ACTION": SYNC_ACTION})
        # 시간 초과(124)여도 머지는 됐을 수 있다(`do_submit_after` 와 같다) — 끝을 다시 잰다.
        return merge_worker._git(cwd, "rev-parse", f"refs/heads/{base}")[1] == target
    finally:
        lock.close()


def do_after(payload, conf, report_lease=None):
    """`merge_after` 한 건(하위 설계 4 의 7.1, preflight F7). 팀 락 안에서 페이로드 `tasks`(콘솔의 켜진 머지 뒤 작업
    키, 행 순서 — `batch.run_merge_hooks` 와 같은 작업·순서)를 `git fetch origin <base>` 뒤 `origin/<base>` 커밋본
    선언(`.watchdog/repo.toml`)에서 찾는다. 선언에서 사라진 키는 건너뛴다. 선언을 읽은 뒤 `report_lease(command 작업
    제한 시간 목록)` 으로 임대를 다시 잰다(실행기가 `started` 를 다시 보고한다). `command` 는 이 체크아웃에서 차례로
    돌리고, `session`·`plugin` 작업 키는 `launch` 로 돌려준다(콘솔이 띄운다). 결과 `{"ran": [...], "launch": [...]}`.
    훅을 돌리기 전에 체크아웃의 `<base>` 를 착지한 끝(`origin/<base>`)으로 fast-forward 한다(`_sync_checkout`, 결정 T9b).
    못 하면 그래도 훅을 돌리고 결과에 `stale: true` 를 싣는다.
    켜진 작업이 없으면 git 도 치지 않는다. 선언을 못 읽으면 `failed`(콘솔이 「머지 훅 실패」로 알린다)."""
    repo, base = payload.get("repo"), payload.get("base")
    keys = [str(k) for k in payload.get("tasks") or []]
    cwd = _checkout(conf, repo)
    lock = acquire_team_lock()
    if lock is None:
        return "done", {"not_done": TEAM_LOCK_BUSY}
    try:
        if not keys:
            return "done", {"ran": [], "launch": []}
        _fetch_base(cwd, base)
        sha, text, err = repos.read_manifest(cwd, base, repos.DEFAULT_MANIFEST)
        if err:
            raise GitError(err)
        m, why = repos.validate_manifest(text, base=base)
        if m is None:
            raise GitError(f"선언 오류(origin/{base}): {why}")
        tasks = [t for t in (repo_jobs.find(m, "merge", k) for k in keys) if t is not None]
        commands = [t for t in tasks if t.action == "command"]
        if report_lease is not None:
            report_lease([t.timeout for t in commands])
        fresh = _sync_checkout(cwd, base, sha, repo) if commands else True
        ran = [_run_hook(cwd, repo, t, sha) for t in commands]
        out = {"ran": ran, "launch": [t.key for t in tasks if t.action != "command"]}
        if not fresh:
            out["stale"] = True
        return "done", out
    except GitError as e:
        return "failed", {"error": str(e)}
    finally:
        lock.close()
