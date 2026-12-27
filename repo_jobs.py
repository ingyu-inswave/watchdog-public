"""repo_jobs — 저장소 선언 작업 해석과 `command` 일 처리기(팀 콘솔 P2, 이슈 #1155).

선언(`.watchdog/repo.toml`)의 유지관리 작업 셋 — `[[jobs]]`(주기), `[[on.merge]]`(머지 뒤),
`[[on.push]]`(push 뒤) — 을 `Task` 로 풀고, `action = "command"` 작업을 `work` 의 `command` 일로 돈다
(하위 설계 3 의 8절, 하위 설계 2 의 3.1).

불변식:
- 이 파일은 배치 표를 모른다. 행 만들기·스케줄·발사·이력은 `batch.py` 가 하고, 여기는 선언을 푸는 순수
  함수와 명령 실행만 든다(표를 아는 모듈은 둘뿐이라는 그물, `tests/test_batch_eff_net.py`).
- `command` 일의 페이로드는 저장소 키·작업 키·트리거와, 일을 넣는 콘솔이 `origin/<base>` 커밋본 선언
  (`repos.manifest`)에서 꺼낸 명령·제한 시간·그 커밋이다(`payload_for`, 결정 1158.4 f3). 명령은 그 선언에서만
  온다 — 머지 리뷰를 안 거친 글이 명령이 되는 길을 열지 않는다(하위 설계 2 의 3.1, 하위 설계 3 의 4.1).
  처리기(`run_command`)는 실행기 머신에서 돌므로 DB 를 열지 않고 페이로드의 명령만 돈다.
- 특정 저장소 키나 개인 경로를 적지 않는다(새 핵심 파일 그물).
"""
import os
import re
import subprocess
from typing import NamedTuple

import work

DEFAULT_TIMEOUT = 600   # 선언에 `timeout` 이 없을 때(하위 설계 3 의 8.1)
TAIL_CHARS = 600        # 결과에 남기는 출력 꼬리

AT_RE = re.compile(r"([01][0-9]|2[0-3]):[0-5][0-9]")   # fullmatch 로 쓴다(끝 줄바꿈도 거절)

_DOW_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")   # 월=0 … 일=6(배치 스케줄의 요일 꼴)
_DOW_WORDS = {"*": "*", "daily": "*", "weekday": "0,1,2,3,4", "weekend": "5,6"}

TRIGGERS = ("schedule", "merge", "push")
PUBLISH = "bin/main-check"      # 발행하는 명령 — 저장소의 집이 어디든, 선언에 무엇을 적었든 관제소 PC 에서만 돈다(설계서 7절)


def publishes(argv):
    """발행하는 명령인가 — `env X=1 bin/main-check`, `python3 bin/main-check` 처럼 앞에 낱말이 붙어도 그렇다."""
    return any(a == PUBLISH or a.endswith("/" + PUBLISH) for w in argv for a in str(w).split())


class Task(NamedTuple):
    """선언 작업 하나. `run` 은 `command` 면 문자열 목록, `plugin` 이면 `<플러그인>.<잡 키>`, `session` 이면
    None. `when` 은 `((요일 쉼표 목록, "HH:MM"), …)` — 요일은 `parse_dow` 를 거친 꼴이다. `after` 는
    `on.push` 가 적었을 때만 정수다(빠지면 None — plugin 동작은 카탈로그 항목의 값을 쓴다, 결정 6). `detach` 는
    `on.merge` 만 참일 수 있다 — 머지 줄 락 밖 분리 실행(이슈 #2380, `batch.run_merge_hooks`). `line` 은 무거운 시험 줄에 설 때의
    pc-run 종류다(주기 작업만, 빈 글이면 줄에 안 선다 — 이슈 #20701). `where` 는 도는 자리로 `home`(저장소의 집)이나 `console`(관제소 PC)이다
    (이슈 #20676). 머지 뒤 작업은 머지가 돈 집에서 늘 돈다."""
    trigger: str
    key: str
    name: str
    action: str
    run: object
    prompt: str
    when: tuple
    timeout: int
    lock: bool
    after: object
    detach: bool = False
    line: str = ""
    where: str = "home"


def parse_dow(s):
    """선언 요일 → 배치 스케줄의 요일 꼴(`*` 또는 0~6 쉼표 목록). `*`·`daily` → `*`, `weekday` → `0,1,2,3,4`, `weekend` → `5,6`,
    그 밖은 영문 세 글자(`mon`…`sun`)의 목록(`,`)과 구간(`-`, 앞이 뒤보다 늦으면 안 된다)을 섞은 꼴 →
    오름차순 쉼표 목록. 꼴 밖은 `ValueError`."""
    if not isinstance(s, str):
        raise ValueError(f"요일은 문자열이어야 한다: {s!r}")
    raw = s.strip()
    if raw in _DOW_WORDS:
        return _DOW_WORDS[raw]
    days = set()
    for part in raw.split(","):
        part = part.strip()
        lo, sep, hi = part.partition("-")
        if lo not in _DOW_NAMES or (sep and hi not in _DOW_NAMES):
            raise ValueError(f"요일 꼴이 아니다: {s!r} (mon…sun 의 목록·구간, *·daily·weekday·weekend)")
        a = _DOW_NAMES.index(lo)
        b = _DOW_NAMES.index(hi) if sep else a
        if b < a:
            raise ValueError(f"요일 구간이 거꾸로다: {part!r} (주를 넘는 구간은 목록으로 적는다)")
        days.update(range(a, b + 1))
    return ",".join(str(d) for d in sorted(days))


def job_key(repo, task_key):
    """저장소 작업 행의 키(하위 설계 3 의 8.1)."""
    return f"repo.{repo}.{task_key}"


def task_key_of(repo, key):
    """`job_key` 의 역. 그 저장소의 행 키가 아니면 ""."""
    prefix = f"repo.{repo}."
    return key[len(prefix):] if key.startswith(prefix) else ""


def plugin_ref(run):
    """`action = "plugin"` 의 `run`(`<플러그인>.<잡 키>`) → `(플러그인, 잡 키)`. 꼴은 선언 검증이 이미 봤다."""
    plugin, _, ref = run.partition(".")
    return plugin, ref


def _task(trigger, t):
    when = tuple((parse_dow(w.get("dow", "*")), w["at"]) for w in t.get("when", ()))
    return Task(trigger=trigger, key=t["key"], name=t.get("name") or t["key"], action=t["action"],
                run=t.get("run"), prompt=t.get("prompt", ""), when=when,
                timeout=t.get("timeout", DEFAULT_TIMEOUT), lock=bool(t.get("lock", False)),
                after=t.get("after") if trigger == "push" else None,
                detach=bool(t.get("detach", False)) if trigger == "merge" else False,
                line=t.get("line", "") if trigger == "schedule" else "",
                where="console" if t["action"] == "command" and publishes(t["run"]) else
                t.get("where", "home") if trigger != "merge" else "home")


def tasks_of(manifest):
    """검증된 선언 사전 → `[Task]`. `jobs` → `schedule`, `on.merge` → `merge`, `on.push` → `push` 순."""
    on = manifest.get("on") or {}
    sections = (("schedule", manifest.get("jobs") or []), ("merge", on.get("merge") or []),
                ("push", on.get("push") or []))
    return [_task(trigger, t) for trigger, items in sections for t in items]


def find(manifest, trigger, key):
    """그 트리거·키의 작업. 없으면 None."""
    for t in tasks_of(manifest or {}):
        if t.trigger == trigger and t.key == key:
            return t
    return None


def _tail(*parts):
    text = "\n".join(p for p in parts if p).strip()
    return text[-TAIL_CHARS:]


def payload_for(conn, repo, task, trigger, *, executor_id=None):
    """`command` 일의 페이로드 — 일을 넣는 콘솔 쪽. `{"repo", "task", "trigger", "command", "timeout", "commit"}`.

    `executor_id` 가 없으면(개인 모드·콘솔 머신에서 도는 길) `config.merge_repo(repo, fresh=True)` 로 등록 행을
    실행 직전에 다시 재고(하위 설계 3 의 4.1 「쓰기 직전에 읽는다」), 그 직후 저장된 선언 사본에서 트리거·키의
    작업을 찾아 명령과 제한 시간을 싣는다. `executor_id` 를 주면(팀 모드, 부른 쪽이 `work.route` 로 고른 실행기)
    콘솔 머신을 재지 않고 그 실행기의 저장된 선언 사본(`repos.manifest(…, executor_id=)`)을 쓴다 — 그 저장소가
    콘솔 머신에 없어도 된다. `commit` 은 그 선언을 읽은 `origin/<base>` 커밋이다. 저장소를 못 쓰거나 작업이
    없거나 `command` 가 아니면 `work.Refused`."""
    import config
    import repos
    if executor_id is None:
        spec = config.merge_repo(repo, fresh=True) if repo else None
        if not spec:
            raise work.Refused(f"저장소를 쓸 수 없다: {repo} — {config.repo_problem(repo) or '등록·경로 없음'}")
        m, sha = repos.manifest(conn, repo), repos.manifest_sha(conn, repo)
    else:
        m = repos.manifest(conn, repo, executor_id=executor_id) if repo else None
        if m is None:
            raise work.Refused(f"저장소를 쓸 수 없다: {repo} — 실행기 {executor_id} 의 선언 사본이 없거나 깨졌다")
        sha = repos.manifest_sha(conn, repo, executor_id)
    t = find(m, trigger, task)
    if t is None:
        raise work.Refused(f"선언에 없는 작업이다: {repo} {trigger}.{task}")
    if t.action != "command":
        raise work.Refused(f"command 작업이 아니다: {repo} {trigger}.{task} ({t.action})")
    return {"repo": repo, "task": t.key, "trigger": trigger, "command": list(t.run),
            "timeout": t.timeout, "commit": sha}


def detail_of(state, result):
    """`command` 일의 끝 상태·결과 → 한 줄. `run_command` 가 돌려주는 값의 둘째와 같은 글이다 — 원격 결과를
    배치 이력에 적는 기록 몫이 같은 글을 쓰게 한 자리에 둔다. 거절은 동기 길의
    `except` 가 적는 꼴(`Refused: <사유>`)이다."""
    r = result or {}
    if state == "refused":
        return f"Refused: {r.get('reason') or ''}"
    tail = r.get("tail") or ""
    if r.get("error"):
        return f"{r['error']} — {tail}" if tail else str(r["error"])
    if state == "done":
        return tail or "종료 0"
    rc = r.get("rc")
    return f"종료 {rc} — {tail}" if tail else f"종료 {rc}"


def brief(detail, limit):
    """`detail_of` 글을 `limit` 자 안으로. 넘치면 머리(`종료 N`·오류 사유 — 첫 ` — ` 앞)와 출력 꼬리를 남기고 그 사이를
    `…` 로 줄인다. 명령의 실패 이유(`FAILED …`·`판정 · 빨강 — …`)는 출력 끝에 서는데, 앞에서 자르면 진행 줄만 남고
    그 줄이 먼저 사라진다(이슈 #2379 — 공개 레포 발행 실패 로그가 「원본 · 버전 · 번호 · 트리」에서 끊겼다)."""
    s = str(detail or "")
    if len(s) <= limit:
        return s
    if limit <= 0:
        return ""
    head, sep, body = s.partition(" — ")
    if not sep or len(head) + len(sep) > limit // 3:
        head, sep, body = "", "", s
    room = limit - len(head) - len(sep) - 1
    if room <= 0:
        return s[-limit:]
    cut = body[-room:]
    nl = cut.find("\n")
    if 0 <= nl < len(cut) - 1:          # 줄 중간에서 시작하지 않게 — 마지막 줄 하나가 자리를 넘으면 글자로 자른다
        cut = cut[nl + 1:]
    return f"{head}{sep}…{cut}"


def fail_line(name, detail, limit=300):
    """이슈 로그 한 줄 `[머지 훅 실패] <작업> — <꼬리를 남긴 detail>` — `limit` 자 안(`batch`·`team_queue` 공용)."""
    pre = f"[머지 훅 실패] {name} — "
    return pre + brief(detail, max(limit - len(pre), 0))


def _registry_path(repo):
    """개인 모드의 저장소 경로 — 등록 표 사본(`config.merge_repo`)의 `path`. 없으면 빈 값."""
    import config
    return (config.merge_repo(repo) or {}).get("path") or ""


def run_command(payload, *, resolve_path=None):
    """`work` 처리기 `command` — `((ok, 꼬리), 끝 상태, 결과)`.

    페이로드(`payload_for`)의 명령을 그 저장소 경로에서 제한 시간 안에 돈다. DB 를 열지 않는다. 경로는
    `resolve_path(repo) -> str` — 기본은 등록 표(`_registry_path`), 실행기 데몬은 제 설정의 `[repos]` 를 준다.
    경로를 못 찾거나 페이로드에 명령이 없으면 `work.Refused`. 종료 0 이 성공이고, 제한 시간을 넘기면
    `failed`(그 자식은 `subprocess.run` 이 죽인다). 환경에서 `WATCHDOG_TOKEN` 을 뺀다 — 선언 명령이 콘솔 동작
    토큰을 쥘 까닭이 없다."""
    import config
    repo, cmd, timeout = payload.get("repo"), payload.get("command"), payload.get("timeout")
    if (not isinstance(cmd, list) or not cmd or not all(isinstance(c, str) for c in cmd)
            or not isinstance(timeout, int) or isinstance(timeout, bool) or timeout <= 0):
        raise work.Refused(f"페이로드에 명령·제한 시간이 없다: {repo} {payload.get('trigger')}.{payload.get('task')}")
    path = (resolve_path or _registry_path)(repo) if repo else ""
    if not path:
        # 주입한 경로 찾기(실행기 데몬의 `[repos]`)면 등록 표를 읽지 않는다 — 기계 몫은 DB 를 열지 않는다.
        why = ("이 실행기의 [repos] 에 없다" if resolve_path is not None
               else config.repo_problem(repo) or "등록·경로 없음")
        raise work.Refused(f"저장소를 쓸 수 없다: {repo} — {why}")
    env = {k: v for k, v in os.environ.items() if k != "WATCHDOG_TOKEN"}
    try:
        r = subprocess.run(cmd, cwd=path, timeout=timeout, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", env=env)
    except subprocess.TimeoutExpired as e:
        out = e.stdout.decode("utf-8", "replace") if isinstance(e.stdout, bytes) else (e.stdout or "")
        err = e.stderr.decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
        result = {"error": f"제한 시간 {timeout}초를 넘겨 멈췄다", "tail": _tail(out, err)}
        return (False, detail_of("failed", result)), "failed", result
    tail = _tail(r.stdout, r.stderr)
    if r.returncode == 0:
        result = {"rc": 0, "tail": tail}
        return (True, detail_of("done", result)), "done", result
    result = {"rc": r.returncode, "tail": tail}
    return (False, detail_of("failed", result)), "failed", result


work.register("command", run_command)
