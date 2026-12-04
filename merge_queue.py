"""머지 큐(이슈 #107 6항, 자동 처리 #113) — 워크트리 세션의 머지 경로.

전수 점검(2026-08-19) 실측: 워크트리 격리 세션이 메인 체크아웃의 git 을 못
건드려 develop 머지를 로그로만 남기고 넘긴 것이 3회(#81·#82·#85). 이 모듈은
세션이 브랜치를 큐에 등록하는 길(handle_request_api ← `bin/merge-request`)과,
그 큐를 `/merge` 화면에서 조작하는 길(승인·취소·재시도·자동 토글)을 둔다.

**실행 주체는 워커다**(#113 사용자 결정 2026-08-20, #107 의 "사람 버튼"
기본값을 대체) — 등록은 기본으로 `approved` 로 바로 들어가고
`merge_worker.drain()` 이 순서대로(FIFO) 실제 `--no-ff` 머지를 한다. 승인
필수 모드는 `merge.auto` 설정으로 여전히 남아 있다 — 끄면 등록이 `waiting`
에서 멈추고 사람이 이 화면에서 승인해야 `approved` 로 올라간다(그 뒤는 모드와
무관하게 워커 몫이다). 사람이 이 화면에서 하는 일은 승인·취소·재시도와
자동/승인 모드 전환뿐이다 — **"머지 실행" 버튼을 눌러야 머지가 되는 화면이
아니다.** 등록은 여전히 **무엇이 초록인지(green)** 를 필수로 받는다 — 리뷰를
안 거친 브랜치가 큐를 타고 조용히 들어가면 이 판이 오히려 게이트를
무너뜨린다(이슈 본문 명시). push 는 워커도 하지 않는다 — 배치 push
규칙(점심·퇴근) 그대로다. EdgeSquare 의 post-merge 훅(슬롯 자동 재기동)은
로컬 머지에 그대로 걸린다 — 이 큐가 우회하지 않는다.

**저장소는 1급 값이다**(이슈 #170) — 등록·화면·정지 셋 다 `config.MERGE_REPOS`
의 키로 갈린다. 그전엔 워커가 EdgeSquare 하나만 알아서 claude-home 브랜치가
등록되면 **항상** "브랜치가 없다"로 내려갔고, 세션은 손 머지로 우회하면서
워크트리 백업(`archive_after_merge`)을 통째로 빠뜨렸다(큐 37, 2026-08-25).
"""
import ast
import datetime as _dt
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.parse

import batch
import cache
import claude_run
import config
import deploymark   # 배포 표 읽기·판정(이슈 #2298) — deploymark 는 config 만 부른다
import dispatch
import fetchstate  # 받기 번호·상태(이슈 #1374) — fetchstate 는 merge_queue 를 머리에서 import 하지 않는다
import flow_view     # 머지 띠 그림(이슈 #1082) — flow_view 는 ui 만 import 한다
import gatelog
import gitlog
import links
import merge_band    # 머지 진행 띠 자리·도는 줄(이슈 #1217 마크 2) — merge_band 는 이 모듈을 함수 안에서만 부른다
import merge_predict  # 등록 전 대기열 충돌 예측(이슈 #1539) — merge_predict 는 tracker·config 만 부른다
import merge_progress
import merge_worker
import notify
import pan_ledger   # 판 번호 검사·승계(이슈 #1779) — pan_ledger 는 tracker·config·gitlog 만 부른다
import sessguard     # 수리 세션이 살았나(이슈 #1217 마크 1) — sessguard 는 이 모듈을 안 부른다
import textlinks
import tracker
import ui
import work
from config import OPS_SVC_BASE


def run(rid):
    """(ok, 한 줄 요약) — 락을 쥐고 단발 머지를 도는 진입점.

    #113(Task 10) 이후 `/merge` 화면은 이 함수를 더 이상 버튼으로 걸지
    않는다(waiting 은 승인, approved 이후는 워커가 처리) — `POST
    /merge/<id>/run`(`handle_run`) 라우팅은 남아 있지만 화면 어디서도
    이 경로로 폼을 내지 않는다. `drain()` 이 자기 락으로 `process` 를
    직접 부르는 정상 경로와 별개로, 이 함수는 여전히 테스트·수동 API 호출이
    같은 락 계약으로 단발 머지를 걸 수 있게 남겨 둔 것이다.

    **배포는 이 경로에 안 달린다**(이슈 #705). `merge_worker.
    _deploy_after_drain` 은 `drain()` 안에만 있다 — 여기는 콘솔 HTTP 스레드
    안이라 `bin/deploy-console` 이 `console.service` 를 재시작하면 **콘솔이
    자기를 죽이고** 그 응답은 영영 안 온다. 화면이 이 라우트로 폼을 내지
    않는 지금은 실해가 없지만, 되살리는 사람이 배포까지 옮겨 붙이지 않도록
    여기 적어 둔다.

    **머지 뒤 자동 push(이슈 #777)도 이 경로엔 없다** — `_push_after_drain`
    역시 `drain()` 안에만 있다. 그래서 이 길로 머지된 claude-home 행은
    `[머지 완료]` 줄이 말하는 "이 패스 끝에 자동" push 를 못 받고, 다음 워커
    패스의 push 나 화면의 push 버튼이 올린다. 되살린다면 push 는 배포와 달리
    콘솔을 죽이지 않으니 옮겨 붙일 수 있다(상한 `PUSH_TIMEOUT_SEC` 만큼 응답이
    늦어지는 것은 감수해야 한다).

    **머지 코드는 merge_worker.process 하나다**(둘 다 `run_local` 의 `merge_local` 일 안에서
    부른다). 버튼과 워커가 서로 다른 머지
    코드를 타면 '버튼으로는 되는데 자동으로는 안 되는' 갈래가 생긴다. 순환
    import 는 없다(merge_worker 는 merge_queue 를 함수 안에서만 쓴다 — `--tick`·배포 뒤
    다시 띄우기, 이슈 #1538) — 굳이 함수 안에서 늦게 import 할 이유가 없어 모듈 상단으로 옮겼다.

    **락은 여기서 잡는다, process 안이 아니다**(2026-08-20 독립 리뷰 round
    2 — round 1 의 상태 문턱은 순차 재생만 막고 진짜 동시 제출(두 스레드가
    거의 동시에 이 함수를 부르는 경우, `console.py` 가 `ThreadingHTTPServer`
    라 실제로 일어난다)은 못 막는다는 걸 재현으로 확인했다. `drain` 은
    이미 자기 루프 앞에서 락을 쥐고 `process` 를 부른다 — 사람 버튼도 같은
    락을 잡아야 `drain` 과 이 함수가 동시에 메인 체크아웃의 git 을 만지는
    사고도, 두 버튼 클릭이 겹치는 사고도 같이 막힌다. `process` 자신은
    락을 잡지 않는다 — Linux flock 은 같은 프로세스라도 파일서술자가
    다르면 서로 독립으로 경합해(실측: task-5-report.md round-2), `process`
    가 제 락을 또 잡으면 이미 락을 쥔 `drain` 호출 안에서 매번 즉시
    실패한다.

    **팀 모드는 콘솔 머신에서 머지하지 않는다**(이슈 #1161, preflight F10) — approved 요청이면 자동 등록과 같은 길
    (`merge_worker.enqueue_team_local`)로 그 요청 실행기의 `merge_local` 일을 넣고, 아니면 거절한다."""
    if config.is_team():
        return _run_team(rid)
    # 행을 먼저 읽는다 — 락이 저장소마다라(이슈 #1538) 어느 락을 잡을지가 그 행의 저장소다. 읽은 뒤 잡기 전의
    # 상태 변화는 `process` 입구 문턱이 다시 거른다(그 행을 다시 읽는다).
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
    finally:
        conn.close()
    if row is None:
        return False, "없는 요청이다"
    try:
        lock = merge_worker.acquire_lock(_repo_of(row))
    except ValueError:
        return False, f"저장소 키가 아니다: {_repo_of(row)!r}"
    if lock is None:
        return False, "같은 저장소의 다른 머지가 진행 중이다 — 잠시 후 다시 시도해라"
    try:
        # 머지 한 건이 `merge_local` 일 하나다(팀 콘솔 P2) — 워커(`drain`)와 같은 길이다.
        ok, summary, _verdict = merge_worker.run_local(row)
        return ok, summary
    finally:
        lock.close()


def _run_team(rid):
    """팀 모드 `run` — (넣었나, 한 줄). 머지는 그 요청 실행기가 한다."""
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
        if row is None:
            return False, "없는 요청이다"
        if row["state"] != "approved":
            return False, (f'팀 모드에서는 실행기가 머지한다 — approved 요청만 실행기로 넣는다'
                           f'(지금 {row["state"]})')
        got = merge_worker.enqueue_team_local(conn, rid)
    finally:
        conn.close()
    if not got:
        return False, "실행기로 넣지 못했다 — 이미 넣은 일이 있거나, 그 개인 큐가 섰거나, 실행기가 폐기됐다"
    return True, f'실행기 {row["executor"]} 의 merge_local 일 #{got[0]} 로 넣었다'


# `spawn_worker` 가 자식에게 넘길 환경변수 접두. **콘솔의 환경을 그대로
# 물려주던 자리를 대신한다** — `systemd-run` 은 호출자 환경을 안 물려주고
# 사용자 매니저의 환경에서 시작하므로, 옮기지 않으면 `console.service` 가
# 주던 `WATCHDOG_RELAY_SSH`·jira-cred·테스트의 `WATCHDOG_TRACKER_DB` 가
# 통째로 사라진다(그 결손은 조용하다 — 워커는 그냥 다른 DB 를 본다).
_SPAWN_ENV_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "NTFY_", "JIRA_")

# 워커 transient 유닛의 런타임 상한(이슈 #708). 코드가 git·게이트·배포에 각자
# 시간을 끊어 두지만 그 밖에서 걸리면 유닛이 무한히 남는다 — 이 값은 그 합이
# 아니라 "진짜 hang" 을 거두는 안전망이다. **`systemd/merge-worker.service.in` 의
# `TimeoutStartSec` 과 같은 값**이어야 timer 진입점과 발사 진입점의 안전망이
# 갈리지 않는다(테스트가 둘을 대조한다). 2026-09-21~10-07 발사 169회 중 가장
# 긴 것이 17.8분이었다. 이슈 #1538 뒤로 `--tick` 은 보통 저장소마다 워커를 띄우고 곧 끝나지만, 띄우기에
# 실패하면 그 자리에서 drain 을 돌므로(옛 동작) 유닛의 상한 근거는 그대로다.
WORKER_RUNTIME_MAX = "90min"


def spawn_worker(repo=None):
    """저장소 `repo` 의 워커를 **자기 transient 유닛**으로 띄운다(`merge_worker.py --drain --repo <repo>`).

    **저장소마다 띄운다**(이슈 #1538) — 워커·락·줄이 저장소마다라, 부르는 쪽(등록·승인·재시도·깨우기·정지 해제·
    확인 불가 풀기·`--tick`)이 그 행의 저장소를 넘긴다. `repo` 를 모르면(None) 일이 있는 저장소
    (`tracker.merge_req_lanes`)마다 하나씩 띄운다 — 전부 떴으면(또는 띄울 것이 없으면) True. 키 꼴 밖이면
    띄우지 않고 False 다(argv·락 이름에 실린다).

     콘솔 HTTP 응답을 막지 않으려
    기다리지 않는다 — 성공 여부는 유닛이 떴는지까지고, 워커가 실제로 항목을
    미는지는 여기서 알 수 없다(그건 이슈 로그·`/merge` 화면이 말한다).

    **`setsid` 가 아니라 `systemd-run` 인 이유**(이슈 #705): `setsid` 는
    세션만 옮기고 **cgroup 은 못 뗀다**. 그래서 옛 판의 자식은
    `console.service` 의 cgroup 에 남았고, 그 유닛은 `KillMode=control-group`
    이라 **콘솔이 재시작하면 워커도 함께 SIGTERM 을 받는다**(라이브 실측
    2026-09-21; 같은 사실을 `issue_triage` 머리말이 이미 적어 뒀다 — 그땐
    "콘솔은 평소 안 멈추니까" 가 안전의 근거였다).

    그 전제가 #705 로 깨졌다. 이제 claude-home 머지 끝에 워커 자신이
    `bin/deploy-console` 을 부르고 그 스크립트가 `console.service` 를
    재시작한다 — 즉 **워커가 자기 배포에 죽는다**. 죽는 자리가 하필
    `cp`·재시작 **뒤**라, 배포 스크립트의 헬스체크 네 단(도달·본문 마커·
    아이콘 폰트·셸 자산)과 워커의 이슈 로그·`blocked` 알림이 통째로 안 돈다.
    "라이브가 낡았는데 아무도 모른다"를 고치려다 "라이브가 깨졌는데 아무도
    모른다"로 옮기는 것이라, 발사 방식을 바꾸는 것이 답이다.

    처방은 이 저장소의 선례와 같다(`issue_triage._spawn` — 그 처방을 처음 쓴 옛
    `nightly.kick` 은 143 으로 옮겨 #742 에서 걷었다).
    **유닛 이름은 짓지 않는다** — systemd 가 `run-p<PID>-i<ID>.service` 를 붙여 주므로(이 장비 실측)
    연달아 등록해도 "이미 있는 유닛" 으로 실패하지 않고, 동시 실행은 워커의
    `flock` 이 이미 막는다(같은 저장소의 둘째는 즉시 나간다). `--collect` 가 끝난 유닛을
    걷으므로 **좀비도 `_SPAWNED_PROCS` 같은 장부도 필요 없다** — 옛 판의
    `Popen` 핸들 회수 절이 통째로 사라진 이유다. 출력은 journal 로 간다
    (옛 판은 `DEVNULL` 로 버려 "큐가 죽은 걸 알 길이 없다" 가 계약이었다).

    **실패하면 False 다 — `setsid` 로 되돌아가지 않는다.** 되돌아가면 방금
    고친 창이 조용히 다시 열린다. 등록은 이미 커밋된 사실이고
    `merge-worker.timer`(5분)가 approved 를 회수하므로, 못 띄운 비용은
    지연뿐이다."""
    if repo is None:
        try:
            conn = tracker.connect()
            try:
                lanes = tracker.merge_req_lanes(conn)
            finally:
                conn.close()
        except sqlite3.Error as e:
            print(f"merge_queue.spawn_worker: 저장소 목록을 못 읽었다 — {e}"[:600], file=sys.stderr, flush=True)
            return False
        return all([spawn_worker(key) for key in lanes])
    if not merge_worker.valid_repo_key(repo):
        print(f"merge_queue.spawn_worker: 저장소 키가 아니다 — {repo!r}"[:600], file=sys.stderr, flush=True)
        return False
    workdir = os.path.dirname(os.path.abspath(__file__))
    worker = os.path.join(workdir, "merge_worker.py")
    argv = ["systemd-run", "--user", "--collect",
            f"--working-directory={workdir}",
            f"--property=RuntimeMaxSec={WORKER_RUNTIME_MAX}"]
    for k, v in sorted(os.environ.items()):
        if k.startswith(_SPAWN_ENV_PREFIXES):
            argv.append(f"--setenv={k}={v}")
    argv += ["--", sys.executable, worker, "--drain", "--repo", repo]
    # **실패 사유는 stderr 로 낸다**(이슈 #708) — 콘솔의 stderr 는
    # console.service journal 로 간다. `capture_output` 이 삼킨 채 False 만
    # 돌려주면 워커가 안 뜬 이유가 어디에도 안 남는다. 성공은 조용하다.
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"merge_queue.spawn_worker: systemd-run 실패 — "
              f"{e.__class__.__name__}: {e}"[:600], file=sys.stderr, flush=True)
        return False
    if p.returncode != 0:
        why = ((p.stderr or "") + (p.stdout or "")).strip() or "출력 없음"
        print(f"merge_queue.spawn_worker: systemd-run rc={p.returncode} — "
              f"{why[-500:]}", file=sys.stderr, flush=True)
    return p.returncode == 0


def _repo_of(row):
    """행의 저장소 키 — 빈 값은 기본값이다.

    `repo` 컬럼이 생기기 전 행은 전부 EdgeSquare 였으므로 기본값이 곧
    사실이다(tracker 의 마이그레이션 기본값과 같은 근거)."""
    return (row.get("repo") or config.MERGE_REPO_DEFAULT)


def _repo_label(key):
    """화면에 낼 저장소 이름.

    등록 목록 밖 키(손으로 고친 행·레지스트리에서 지운 키)는 **키를 그대로**
    낸다 — 이름을 못 찾았다고 빈 칸으로 두면 그 행이 어느 저장소로 가는지가
    화면에서 통째로 사라진다."""
    spec = config.merge_repo(key)
    return spec["label"] if spec else key


def _repo_keys_text():
    """거절 문구에 실을 유효한 키 목록.

    "모르는 저장소다" 만 돌려주면 등록에 실패한 세션은 무엇이 유효한지 모른 채
    같은 값으로 다시 물어본다 — 목록을 실어 한 번에 고치게 한다."""
    return " · ".join(sorted(config.MERGE_REPOS))


def _branch_elsewhere(repo, branch):
    """`repo` 밖의 등록 저장소 중 `branch` 가 「있다」로 재지는 키들 — 「못 쟀다」는 안 센다."""
    return [key for key, other in config.MERGE_REPOS.items()
            if key != repo and merge_predict.branch_state(
                os.path.expanduser(other.get("path") or ""), branch)[0] == "present"]


def _absent_branch_text(iid, repo, spec, branch, pan=0):
    """그 저장소에 없는 브랜치의 거절 글(이슈 #1709) — 다른 등록 저장소에 있으면 그 키로 다시 등록하라고 한다.

    다른 저장소도 「없다」/「못 쟀다」를 가른다 — 「있다」인 키만 안내한다. 거절 갈래에서만 도는 git 이라 등록 경로의
    벽시계는 늘지 않는다."""
    elsewhere = _branch_elsewhere(repo, branch)
    head = f'등록하지 않았다 — {spec["label"]}({repo}) 에 브랜치 {branch} 가 없다'
    if elsewhere:
        target = elsewhere[0] if len(elsewhere) == 1 else "<키>"
        return (f"{head}. 그 브랜치는 {' · '.join(elsewhere)} 에 있다 — "
                f"merge-request {iid} {branch} --repo {target}{_pan_arg(pan)} 로 다시 등록해라")
    return f"{head}. 브랜치 이름이 맞는지, 커밋했는지 확인해라"


def _push_note(spec):
    """등록 응답의 push 안내 — 저장소 축이다(이슈 #777). "배치 규칙 그대로" 로
    박혀 있으면 머지 뒤 곧장 미는 저장소(claude-home)에서 세션이 손으로 push
    하거나 사람에게 "배치로 나간다" 고 틀리게 안내한다."""
    if merge_worker.after_merge_push(spec):
        return "push 는 머지 뒤 워커가 곧장 origin 으로 한다"
    return "push 는 배치 규칙 그대로다"


# 등록 API 의 `mode` 값(이슈 #1539) — ''=예측하고 충돌이면 막는다 · check=예측만 · anyway=예측과 무관하게 등록 ·
# wait=충돌이면 상대 이슈 머지 뒤 재개를 걸고 등록 안 함.
REQUEST_MODES = ("", "check", "anyway", "wait")
# 판 번호 글자(이슈 #1779) — 자리 상한을 정규식이 먼저 건다. 상한 없이 int() 에 넘기면 수천 자리 글자가 ValueError(500)다.
PAN_RE = r"[0-9]{1,6}"


def _pan_arg(k):
    """다시 올리는 명령에 붙일 판 번호 인자 — 판 번호가 없으면 "" 라 안내 글이 바이트 그대로다."""
    return f" --pan {k}" if k else ""


def _request_pan(conn, issue_row, branch, pan):
    """등록할 판 번호 → (판 번호, 로그 꼬리). 준 판이 장부에 없으면 (None, "").

    `pan` 을 줬으면 이슈 본문 장부에 그 판이 있어야 한다. 안 줬으면 같은 (이슈, 브랜치) 의 가장 최근 행이 `failed`
    이고 판 번호가 있을 때 그 번호를 물려받는다 — 수리 세션이 `--pan` 을 빼먹고 다시 올려도 착지가 판을 닫는다.
    물려받은 번호는 장부를 다시 재지 않는다(착지 때 판이 없으면 「끝남을 못 씀」 줄이 남는다 — 수리 재등록을 막지
    않는다)."""
    iid = issue_row["id"]
    if pan:
        k = int(pan)
        pans = pan_ledger.parse_ledger(issue_row["body"] or "") or []
        return (k, "") if any(p.k == k for p in pans) else (None, "")
    last = conn.execute("SELECT * FROM merge_request WHERE issue_id=? AND branch=? ORDER BY id DESC LIMIT 1",
                        (iid, branch)).fetchone()
    if last is not None and last["state"] == "failed":
        k = pan_ledger.row_pan(last)
        if k > 0:
            return k, f" · 판 {k} 번호를 큐 {last['id']} 에서 물려받음"
    return 0, ""


def handle_request_api(iid, branch, green, repo=None, mode="", pan=""):
    """POST /issues/<id>/merge-request — 세션이 부르는 CLI 평문 경로
    (`bin/merge-request`, close API 와 같은 계약: 헤더 토큰·쿼리 파라미터).

    등록만 이 함수의 책임이다 — 실행은 자동 모드면 방금 띄운 워커가, 승인
    모드면 사람이 `/merge` 에서 한다. **자동이 기본값이다**(사용자 결정
    2026-08-20) — 워크트리 세션은 메인 체크아웃의 git 을 못 건드려 등록으로
    손을 뗄 수밖에 없는데, 그 뒤를 다시 사람이 눌러줘야 한다면 #107 이
    없애려던 벽(develop 머지를 로그로만 남기고 3 회 넘긴 것)이 형태만 바꿔
    남는다.

    `repo` 는 `bin/merge-request` 가 브랜치가 있는 등록 저장소로 판별해 붙이는 값이다(이슈 #1709) —
    안 오면 기본 저장소(EdgeSquare)라 옛 호출부는 그대로 돈다. **그 저장소에 브랜치가 없으면(`branch_state`
    「없다」) 행·로그·알림 없이 400 이다** — 다른 등록 저장소에 있으면 그 키를 안내한다. 못 쟀으면 지금처럼 등록한다.

    팀 모드는 `_handle_request_team` 이다 — 요청을 돌릴 실행기를 고른다.

    **등록 전에 대기열 충돌을 예측한다**(이슈 #1539, `merge_predict`) — 같은 저장소의 앞선 열린 요청을 큐 순서로
    쌓은 위에 이 브랜치를 얹어 본다. 충돌이 예측되면 행을 만들지 않고 409 로 상대와 파일, 고를 길(`--wait`·
    `--anyway`)을 돌려준다 — 워커 차례에 지고 수리 세션이 지금 base 에만 맞춰 풀면 앞선 요청이 착지한 뒤 또 진다
    (2026-11-06 큐 1272·1275·1280). 예측이 실패하거나 시간을 넘기면 막지 않고 예전처럼 등록한다. `mode` 는
    `REQUEST_MODES` 다.

    `pan` 은 이 머지가 끝내는 판 장부의 판 번호다(이슈 #1779, `--pan`) — 1 이상 정수 글자만 받고(그 밖 400), 이슈
    본문 장부에 그 판이 없으면 409 다. 착지하면 머지 워커가 그 판에 끝남을 적는다. 없이 온 요청은 같은 (이슈, 브랜치)
    의 가장 최근 행이 실패이고 판 번호가 있으면 그 번호를 물려받는다(수리 세션의 재등록). 팀 모드도 같다(이슈 #2078) —
    팀 모드의 「착지」는 개인 큐 머지(개인 develop)이고, `wait:merge` 재개도 그때 돈다(#1161 설계 9.1·Y20)."""
    mode = mode or ""
    if mode not in REQUEST_MODES:
        return 400, f"모르는 mode 다: {mode} — check · anyway · wait 중 하나거나 비워라"
    pan = pan or ""
    if pan and not (re.fullmatch(PAN_RE, pan) and int(pan) >= 1):     # 자리 상한이 먼저다 — 긴 글자의 int() 는 ValueError
        return 400, f"판 번호는 1 이상 정수다(6자리까지): {pan[:20]!r}"
    if config.is_team():
        if mode in ("check", "wait"):
            # 팀 모드 등록은 충돌 예측 판 밖이다 — 예측 없이 「예측만」·「대기」를 받으면 check 가 등록해 버린다.
            return 400, "팀 모드 등록은 충돌 예측을 하지 않는다 — --check·--wait 는 개인 콘솔에서만 쓴다"
        return _handle_request_team(iid, branch, green, repo, pan)
    repo = repo or config.MERGE_REPO_DEFAULT
    spec = config.merge_repo(repo)
    if spec is None:
        # DB 를 열기 전에 거절한다 — 인자만 보면 판정이 끝나고, fail-closed 가
        # 이 판의 계약이다(모르는 키를 기본값으로 눕히면 claude-home 브랜치가
        # EdgeSquare develop 로 간다).
        return 400, (f"모르는 저장소다: {repo} — 등록된 키는 "
                     f"{_repo_keys_text()} 다")
    try:
        conn = tracker.connect()
        try:
            # 「머지 안 받음」(이슈 #1165 A6) — 전환 뒤 개인 콘솔의 `edge` 는 머지를 팀 콘솔에서 받는다. 이슈를 보기
            # 전에 거절한다: 행·로그·알림을 남기지 않고, 세션이 어디로 가야 하는지만 알려 준다. 칸이 비면 지금과 같다.
            import repos
            redirect = repos.merge_redirect(conn, repo)
            if redirect:
                return 409, f"이 저장소의 머지는 {redirect} 에서 받는다 — 등록하지 않았다"
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            title = row["title"]
            track = _track_kind(conn, iid, row)
            pan_k, inherited = _request_pan(conn, row, branch, pan)
            if pan_k is None:
                return 409, f"판 장부에 판 {int(pan)} 가 없다 — 장부를 먼저 등록하라"
            # 한 줄 정규화 — merge_req_create 내부 정규화와 같은 값으로 로그를
            # 남기기 위해 진입점에서도 한 번 접는다(raw curl 다줄 입력 대비).
            green = " ".join((green or "").split())
            # 그 저장소에 브랜치가 없으면 행·로그·알림 없이 거절한다(이슈 #1709) — 예측 오류로 접고 등록하면 오판별이
            # 워커 차례에서야 「브랜치가 없다」로 드러난다(큐 37·524·916·1081·1360·1426). 못 쟀으면 지금처럼 간다.
            path = os.path.expanduser(spec.get("path") or "")
            state, head_sha = merge_predict.branch_state(path, branch)
            if state == "absent":
                return 400, _absent_branch_text(iid, repo, spec, branch, pan_k)
            head_sha, pred = merge_predict.for_request(conn, repo, spec, branch, head=head_sha)
            if mode == "check":
                # 예측만 — 행·로그·알림 어느 것도 안 남긴다(수리 세션이 풀기 전에 묻는 자리다). 큐가 서 있으면 그
                # 사실을 한 줄 더한다(이슈 #1860) — 수리 세션이 「사용자가 할 일 없음」 으로 보고하고 멈추지 않게.
                return 200, merge_predict.detail_text(pred) + _halt_line(conn, repo)
            if pred["status"] in ("queue_conflict", "base_conflict") and mode != "anyway":
                return _blocked_by_prediction(conn, row, branch, pred, mode, repo, pan_k)
            rid = tracker.merge_req_create(conn, iid, branch, green, repo=repo, head_sha=head_sha, pan=pan_k)
            if rid is None:
                return 400, (
                    "등록하지 못했다 — 브랜치 형식(-로 시작 금지)·"
                    f'{spec["base"]} 과 동일·빈 --green(검증 증적 필수)·같은 '
                    "저장소 같은 브랜치의 대기 중복 중 하나다")
            # 설정 기본값도 "1"(자동) — merge.auto 를 아직 아무도 안 건드린
            # 새 설치에서도 #107 이 남긴 벽이 다시 서지 않는다.
            auto = tracker.setting_get(conn, "merge.auto", "1") == "1"
            # **그 저장소의** 정지를 본다 — 전역 하나로 보면 claude-home 이
            # 선 동안 EdgeSquare 등록에도 "정지 상태다" 라고 답한다(반대도
            # 같다). 응답 문구는 세션이 손을 뗄지 말지를 정하는 근거다.
            halted = tracker.setting_get(conn, merge_worker.halt_key(repo), "")
            # 이 이슈가 세운 정지면 이 행은 정지 중에도 집힌다(이슈 #1527) — 「사람이 풀어야 밀린다」 는 거짓이 된다
            own_halt = bool(halted) and merge_worker._halt_issue(conn, repo) == iid
            if auto:
                # 등록과 승격을 같은 커넥션에서 — 승격만 빠지면 waiting 으로
                # 남아 워커가 못 집는다.
                tracker.merge_req_mark(conn, rid, "approved", "자동 처리 대기")
            # **저장소를 로그에도 박는다**(독립 리뷰 I3) — 카드엔 알약이
            # 있지만 이슈 로그엔 브랜치 이름뿐이라, 같은 이름이 두 저장소에
            # 사는 지금(중복 검사가 (repo, branch) 다) 어느 쪽이 등록됐는지
            # 나중에 가릴 방법이 없다. 오판별은 여기서 눈에 띄어야 한다.
            # `--anyway` 는 무엇을 알고도 올렸는지 로그에 짧게 남긴다 — 그 행이 워커 차례에 지면 수리 세션이 읽는다.
            forced = f" — --anyway({merge_predict.summary(pred)[:160]})" if mode == "anyway" else ""
            tracker.add_log(conn, iid,
                            f'[머지 대기] 큐 {rid} {spec["label"]} {branch} — '
                            f"초록: {green[:120]}{forced}{inherited}")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    # **어느 저장소로 들어갔는지 응답이 말한다**(독립 리뷰 I3) — repo 는
    # CLI 자동 판별(브랜치 소재, 이슈 #1709)로도 정해진다. 세션이 그 값을 눈으로 못 보면 오판별은
    # 워커가 남의 저장소 동명 브랜치를 머지한 뒤에야 드러난다.
    head = (f"merge-request 등록 — 큐 {rid} · {OPS_SVC_BASE}/merge\n"
            f'저장소: {spec["label"]}\n')
    # 예측 한 줄(이슈 #1539) — 깨끗하면 응답은 예전 그대로다. 못 했으면 못 했다고, 강행이면 무엇을 강행했는지 말한다.
    if pred["status"] == "error":
        head += f"{merge_predict.summary(pred)} — 예측 없이 등록했다\n"
    elif mode == "anyway":
        head += f"--anyway: {merge_predict.summary(pred)}\n"
    tail = _request_tail(spec["base"], iid=iid, track=track)
    try:
        # 알림은 모드와 무관하게 남긴다 — 실패해도 등록 응답은 막지 않는다
        # (결정 알림과 같은 계약).
        notify.emit("merge", f"🔀 머지 대기: #{iid} {title}",
                    body=f"{branch} — 초록: {green[:200]}",
                    url=f"{OPS_SVC_BASE}/merge", issue_id=iid,
                    tags=["twisted_rightwards_arrows"])
    except Exception:  # noqa: BLE001
        pass
    if auto:
        try:
            spawn_worker(repo)
        except Exception:  # noqa: BLE001
            # 등록은 이미 커밋된 사실이다 — 발사만 실패해도 등록을 물리지
            # 않는다. timer 의 `--tick` 이 approved 를 다시 집는다.
            pass
        # **응답 문구가 실제 동작과 갈라야 한다** — 자동인데 "사람이 누른다"고
        # 안내하면 세션이 오지 않을 사람을 기다린다(#107 이 고치려던 벽).
        # 큐가 정지 중이면 "곧 처리한다" 도 같은 종류의 거짓말이다 — 사람이
        # 화면에서 풀기 전엔 아무것도 안 밀린다.
        if own_halt:
            return 200, (head +
                         f"⛔ 큐가 지금 정지 상태다({halted[:120]}) — 이 이슈가 세운 "
                         "정지라 이 행은 정지 중에도 집는다. 그 게이트가 초록으로 머지되면 "
                         "정지가 저절로 풀린다" + tail)
        if halted:
            return 200, (head +
                         f"⛔ 다만 큐가 지금 정지 상태다({halted[:120]}) — "
                         "사람이 /merge 에서 해제해야 밀린다. 바로 처리되지 "
                         "않으니 기다리지 마라" + tail)
        return 200, (head +
                     "자동 처리가 켜져 있다. 큐가 순서대로 밀고 곧 처리한다 — "
                     f"결과는 이슈 로그에 남는다. {_push_note(spec)}"
                     + tail)
    return 200, (head +
                 "승인 대기 모드다. 사람이 /merge 에서 승인하면 워커가 민다. "
                 + _push_note(spec) + tail)


def _blocked_by_prediction(conn, row, branch, pred, mode, repo="", pan=0):
    """충돌이 예측된 등록(이슈 #1539) — 행을 만들지 않는다. (코드, 글).

    `wait` 이고 다른 이슈의 상대가 있으면 이 이슈가 그 상대 이슈를 선행으로 기다리게 하고 `wait:merge` 를 단다 —
    상대가 머지되면 워커의 머지 재개(`batch.resume_on_merge`)가 이 이슈 세션을 다시 띄운다. 그 세션이 할 일은 발사
    프롬프트의 로그 창에 실리는 `[머지 충돌 예측 — 대기]` 줄이 말한다. 나머지는 로그 한 줄 + 409 다 — 로그를 남기는
    이유는 같다: 이 응답을 받은 세션이 끝난 뒤 다음에 뜨는 세션이 왜 등록이 안 됐는지 읽어야 한다.

    이 이슈가 이미 `done` 이면 **다시 연다** — 머지 재개는 열린 이슈만 깨우고(`batch.merge_waiters`), 충돌 수리 세션은
    대개 닫힌 이슈 위에서 뜬다(등록이 곧 인계라 세션이 등록 직후 닫는다 — 11-06 #1524 실측). 다시 열지 않으면 연속 수리의
    실제 자리에서 `--wait` 가 늘 거절된다. 머지가 아직 안 끝났으니 열림이 사실이기도 하다. 선행 쪽은 `done` 이어도
    건다(`allow_done`): 기다릴 상대 이슈도 같은 이유로 대개 이미 `done` 이다."""
    iid = row["id"]
    target = merge_predict.wait_target(pred, iid) if pred["status"] == "queue_conflict" else None
    halt = _halt_line(conn, repo)
    if mode == "wait" and target is not None and halt and merge_worker._halt_issue(conn, repo) == iid:
        # 이 이슈가 세운 정지 아래의 대기는 교착이다(이슈 #1860, 11-16 #1789 실측 1시간) — 기다릴 상대는 이 정지
        # 때문에 안 밀리고, 정지는 이 이슈의 요청이 초록으로 머지돼야 풀린다. 선행·표식·다시 열기 어느 것도 남기지 않는다.
        tracker.add_log(conn, iid, f"{merge_predict.conflict_log(pred, branch)} · --wait 거절: 자기 정지 아래"[:500])
        return 409, merge_predict.own_halt_wait_text(pred, iid, branch, repo, pan) + halt
    if mode == "wait" and target is not None:
        why = _other_open_deps(conn, iid, target["issue_id"])
        if why is None:
            why = tracker.add_dep(conn, iid, target["issue_id"], allow_done=True)
        if why is None and row["state"] == "done":
            # 조건부로 연다 — 그새 사람이 상태를 바꿨으면 덮지 않는다(그때는 그 상태 그대로 둔다)
            if tracker.update(conn, iid, state="open", end_kind="", expect={"state": "done"}):
                tracker.add_log(conn, iid, "[머지 충돌 예측 — 대기] 완료였던 이슈를 다시 열었다 — 머지 재개는 열린 이슈만 깨운다")
        if why is None and not (tracker.add_issue_tag(conn, iid, batch.WAIT_MERGE_TAG)
                                or batch.WAIT_MERGE_TAG in (tracker.get(conn, iid)["tags"] or "").split(",")):
            why = "wait:merge 표식을 달지 못했다(그새 이슈가 닫혔다)"
        if why is None and (tracker.merge_req(conn, target["rid"]) or {}).get("state") not in tracker.MERGE_OPEN_STATES:
            # 예측(최대 15초)이 도는 사이 상대가 착지했다 — 그 머지 이벤트는 이미 지나가 표식을 깨울 일이 없다.
            # 조용한 영구 대기 대신 지금 풀게 돌려보낸다(독립 리뷰 Important).
            tracker.claim_issue_tag(conn, iid, batch.WAIT_MERGE_TAG)
            why = (f'상대 요청(큐 {target["rid"]})이 방금 착지했다 — 기다릴 머지가 없다, 지금 base 를 브랜치에 '
                   "머지해 풀고 다시 등록해라")
        if why is None:
            tracker.add_log(conn, iid, merge_predict.wait_log(pred, branch, target, pan))
            return 200, merge_predict.wait_text(pred, target, pan) + halt
        tracker.add_log(conn, iid, f"{merge_predict.conflict_log(pred, branch)} · --wait 못 함: {why}"[:500])
        return 409, f"--wait 를 걸지 못했다: {why}\n" + merge_predict.conflict_text(pred, iid, branch, repo, pan) + halt
    tracker.add_log(conn, iid, merge_predict.conflict_log(pred, branch))
    return 409, merge_predict.conflict_text(pred, iid, branch, repo, pan) + (halt if mode == "wait" else "")


def _halt_line(conn, repo):
    """그 저장소 큐가 서 있으면 정지 사유와 정지를 건 이슈 한 줄(끝 줄바꿈 포함), 아니면 빈 글(이슈 #1860).

    `--check`·`--wait` 응답 끝에 붙는다 — 정지를 건 이슈가 다른 이슈여도 낸다. 누가 세웠는지 모르는 정지(meta 없는 옛
    정지·팀 모드)는 「모름」 이다."""
    reason = merge_worker._halt_reason(conn, repo)
    if not reason:
        return ""
    who = merge_worker._halt_issue(conn, repo)
    by = f"#{who}" if who is not None else "모름"
    return f"⛔ 큐 정지 중 — 정지를 건 이슈: {by} · 사유: {' '.join(reason.split())[:160]}\n"


def _other_open_deps(conn, iid, target_issue):
    """대상 말고 남은 미완 확정 선행 — 있으면 거절 사유, 없으면 None.

    머지 재개(`batch.merge_waiters`)는 깨운 이슈 말고 미완 확정 선행이 하나라도 남은 대기자를 보류한다. 그런 이슈에
    「다시 띄운다」 고 200 을 주면 응답이 동작과 갈려 조용한 영구 대기가 된다(독립 리뷰 Important) — 지난 `--wait`
    가 남긴 선행이 그새 다시 열린 경우도 이 자리에 걸린다."""
    others = [r[0] for r in conn.execute(
        "SELECT d.dep_id FROM issue_dep d JOIN issue_task b ON b.id=d.dep_id "
        "WHERE d.issue_id=? AND d.proposed=0 AND d.dep_id<>? AND b.state<>'done' ORDER BY d.dep_id",
        (iid, target_issue))]
    if not others:
        return None
    return ("미완 선행 " + " ".join(f"#{d}" for d in others)
            + " 이 남아 상대 머지만으로는 이 이슈가 다시 뜨지 않는다")


def _track_kind(conn, iid, row):
    """등록 꼬리 갈래(이슈 #2006) — "ledger"(판 장부) · "scope"(합격선만) · ""(보통 이슈·조각·조정 이슈).

    `issues.same_issue_track` 과 같은 잣대다. 다만 조각과 조정 이슈는 `issue-followup` 이 갈래 가리지 않고
    409 라(#863·#841) 같은 이슈 잇기를 권하면 거절되는 명령을 권하게 된다 — 그 둘은 보통 갈래로 둔다."""
    import coord     # 지연 import — issues 가 coord 를 머리에서 부른다(순환 없음)
    import issues
    body = row["body"] or ""
    if not issues.same_issue_track(body):
        return ""
    if coord.is_coord(row) or coord.parent_coord(conn, iid, row):
        return ""
    return "ledger" if pan_ledger.parse_ledger(body) else "scope"


def _request_tail(base, iid=None, track=""):
    """등록 응답의 꼬리 — 개인 모드와 팀 모드가 같이 쓴다. `base` 는 그 저장소의 base(리포트 범위 안내).
    `track` 은 `_track_kind` 의 갈래다 — 판 장부·합격선 이슈는 같은 이슈의 다음 회차로 넘긴다(이슈 #2006)."""
    # **등록이 곧 인계다 — 머지 완료를 기다리지 마라**(2026-08-28 사용자 확정,
    # #212 세션). 이 응답은 세션이 손을 떼기 직전에 읽는 마지막 문장이라, 남은
    # 절차를 여기서 말한다. 옛 문구는 "[머지 완료] 확인 후 닫기"를 요구해 세션이
    # 비동기 워커를 폴링하며 대기했는데, 그 대기가 규칙으로 뒤집혔다. 다만 #198
    # 실사고(등록 직후 result 로 턴을 닫아 이슈 닫기 방치)의 교훈은 유지한다 —
    # 기다리지 말라는 것이지 닫기를 건너뛰라는 게 아니다: 리포트 부착과
    # issue-close 는 등록 직후 그 자리에서 끝낸다. 머지 결과는 워커가 이슈 로그에
    # 남기고, 실패는 관제소가 알림으로 받는다.
    # 모드(자동/정지/승인대기)가 갈려도 남은 절차는 같으므로 꼬리는 공통이다.
    # 리포트 절차 포인터는 이 꼬리에 반드시 실린다(이슈 #238) — 이 문장이
    # CLI 이름만 말하던 08-28~30 창에서 세션들이 diff-report 를 건너뛰고
    # 1~5KB 손글씨 조각을 올렸다. 마지막 문장이 절차의 전부로 읽히므로,
    # 도구·범위까지 여기서 말해야 한다.
    # 종료 유형은 후속 유무가 아니라 이슈 상태로 가른다(이슈 #883) — 조각은 후속을 못
    # 붙이니(`issue-followup` 409) 「안 붙였으면 완료」는 조각에 거짓이다. 닫기 게이트
    # 409 의 세 줄·`session_prompt` 지침과 같은 정의다.
    # 워크트리 삭제·무시 파일 미백업(이슈 #2006, 메모리 #123·#841 실측) — 워커는 머지 뒤 워크트리를 지운다
    # (그 이슈에 산 세션이 있으면 세션이 끝난 뒤 정리 스윕이 지운다, #1779 판 2). 백업은 SDD 진척 파일
    # (`copy_sdd_ledgers`) 말고는 git 무시 파일을 담지 않는다. 등록 전에 읽을 자리가 없으니 여기서 말한다.
    gone = ("\n워커는 머지 뒤 이 워크트리를 지운다(이 이슈에 산 세션이 있으면 그 세션이 끝난 뒤에) — "
            "등록 뒤 그 워크트리에서 빌드·검증을 새로 시작하지 마라(더 잴 것은 머지된 메인 체크아웃에서). "
            "백업은 SDD 진척 파일(progress.md) 사본 말고는 git 무시 파일을 담지 않는다 — 남길 것은 "
            "워크트리 밖(이슈 로그·후속 본문·커밋)으로 옮겨라.")
    n = str(iid) if iid else "<이슈>"
    report = ("결과 리포트는 등록 전에 붙였어야 한다 — 안 붙였으면 지금 메인 트리에서 diff-report 로 "
              f"--range '{base}..<브랜치>'(워커 머지가 이미 끝났으면 이슈 로그의 [머지 완료] 커밋으로 "
              "--range '<머지커밋>^..<머지커밋>') 리포트를 만들어 issue-report 로 붙여라(손글씨 HTML 은 "
              "issue-report 가 거절한다). ")
    # 같은 이슈에 잇는 트랙(이슈 #2006) — 판 장부나 합격선이 있으면 `issue-followup` 이 새 번호 없이 같은 이슈에
    # 다음 회차를 잇는다(`issues.same_issue_track`). 옛 꼬리는 그런 이슈에도 「닫고 세션을 정리하라」고 해
    # session-report ⑥ 과 엇갈렸고, 장부 이슈는 판이 착지 전이라 닫기 게이트가 409 를 냈다.
    if track == "ledger":
        return ("\n등록이 곧 인계다 — [머지 완료] 를 기다리지 마라(결과는 워커가 이슈 로그에 남긴다). "
                "판 장부 이슈라 이 회차는 닫지 않는다 — 판의 끝남은 착지 때 적혀서 지금 닫으면 거절된다. "
                f"issue-followup {n} \"<다음 판>\" --body-file <인계문> --wait-merge 로 넘기고 멈춘다"
                "(같은 이슈에 남고, 착지하면 같은 이슈의 다음 회차가 뜬다 — 이 판이 마지막이면 그 회차가 닫는다). "
                + report + "절차 전문은 watchdog:session-report 스킬 ⑥" + gone)
    if track == "scope":
        return ("\n등록이 곧 인계다 — [머지 완료] 를 기다리지 마라(결과는 워커가 이슈 로그에 남긴다). "
                "합격선 이슈다 — 이 등록으로 합격선 안을 다 닫았으면 issue-report 뒤 issue-close 로"
                "(--end <완료|절단|인계>) 지금 닫고, 합격선 안이 남았으면 "
                f"issue-followup {n} \"<남은 일>\" --body-file <인계문> --wait-merge 로 같은 이슈에 넘기고 "
                "멈춘다(그때는 닫지 마라 — 닫으면 이어 둔 트랙이 끝난다). 닫는 세션이 본업이 남은 세션이면 "
                "--keep-session 을 단다(issue-close 는 부른 세션을 정리한다). "
                + report + "절차 전문은 watchdog:session-report 스킬 ⑥" + gone)
    return ("\n등록이 곧 인계다 — [머지 완료] 를 기다리지 마라(결과는 워커가 "
            "이슈 로그에 남긴다). 대신 닫기는 지금 그 자리에서 끝낸다: "
            "issue-report 로 결과 리포트를 붙이고 issue-close 로(--end <완료|절단|"
            "인계> — 이 등록 뒤에 후속을 붙였으면 인계, 합격선 안을 다 닫았으면 "
            "완료, 남은 일을 두고 그만두면 절단이다) "
            "닫은 뒤 세션을 정리하라 — issue-close 는 부른 세션을 정리하니, 본업이 남은 세션이 "
            "곁일 이슈를 닫을 때는 --keep-session 을 단다. 리포트는 손글씨 HTML 이 아니라 "
            "diff-report 산출물이다"
            "(마커 없는 HTML 은 issue-report 가 거절한다) — 등록 전에 안 만들어 "
            # base 는 저장소별이다(edge=develop, claude=main) — 하드코딩하면
            # 다른 저장소 세션에 틀린 range 를 가르친다.
            f"뒀으면 지금 바로 메인 트리에서 --range '{base}..<브랜치>' 로 "
            "만들어라(워커 머지가 이미 끝났으면 그 범위는 비니, 이슈 로그의 "
            "[머지 완료] 커밋으로 --range '<머지커밋>^..<머지커밋>'). "
            "절차 전문은 watchdog:session-report 스킬" + gone)


def _request_executor(conn, principal):
    """팀 모드 등록의 실행기 행 — 세션 토큰이면 그 세션의 실행기, 사람이면 그 사람의 기본 실행기(하위 설계 4 의 7.1).
    없으면 None."""
    import people   # 지연 import — 개인 모드 화면은 사람 모듈을 안 싣는다
    want = ""
    if getattr(principal, "via", "") == "session":
        want = getattr(principal, "executor_id", "")
    elif getattr(principal, "user_id", None) is not None:
        row = people.get(conn, principal.user_id)
        want = row["default_executor"] if row is not None else ""
    return people.executor_get(conn, want) if want else None


def _handle_request_team(iid, branch, green, repo, pan=""):
    """팀 모드 `POST /issues/<id>/merge-request` — 요청을 그 실행기의 개인 큐에 올린다(하위 설계 4 의 7.1·8.1).

    `pan` 은 개인 모드와 같은 판 번호다(이슈 #2078, `_request_pan`) — 행에 적어 두면 개인 큐 머지 결과를 콘솔이
    적는 자리(`merge_worker._replay` 의 resume → `_resume_waiters`)가 그 판에 끝남을 쓰고 같은 이슈를 깨운다. 팀 큐
    착지(origin push)를 기다리지 않는 것은 `wait:merge` 재개와 같은 자리에 맞춘 것이다(#1161 설계 9.1·Y20).

    실행기는 `_request_executor`, 권한은 `people.can_personal_queue(…, "request")`(세션 토큰은 그 세션의 실행기만).
    저장소는 콘솔 등록 표의 켜진 행이다 — 콘솔 머신에 체크아웃이 없어도 된다(머지는 그 실행기가 한다). 자동 처리와
    정지는 그 실행기의 키(`merge_worker.auto_key`·`halt_key`)다. 자동이고 서 있지 않으면 곧장 `merge_local` 일을
    넣는다(`merge_worker.enqueue_team_local`) — 개인 모드의 `spawn_worker` 자리다."""
    import auth
    import people
    import repos
    principal = auth.current()
    repo = repo or config.MERGE_REPO_DEFAULT
    try:
        conn = tracker.connect()
        try:
            reg = repos.get(conn, repo)
            if reg is None or not reg["enabled"]:
                return 400, (f"모르는 저장소다: {repo} — 팀 콘솔 등록 표에 켜진 저장소가 아니다")
            ex = _request_executor(conn, principal)
            if ex is None:
                return 400, ("이 요청을 돌릴 실행기가 없다 — 세션 토큰의 실행기나 사람의 기본 실행기가 "
                             "있어야 한다")
            ex_name = ex["name"] or ex["id"]
            if not people.can_personal_queue(principal, ex, "request"):
                return 403, f"그 실행기({ex_name})의 개인 큐에 요청할 수 없다"
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            title = row["title"]
            track = _track_kind(conn, iid, row)
            pan_k, inherited = _request_pan(conn, row, branch, pan)
            if pan_k is None:
                return 409, f"판 장부에 판 {int(pan)} 가 없다 — 장부를 먼저 등록하라"
            green = " ".join((green or "").split())
            rid = tracker.merge_req_create(conn, iid, branch, green, repo=repo, executor=ex["id"],
                                           requested_by=principal.user_id, pan=pan_k)
            if rid is None:
                return 400, (
                    "등록하지 못했다 — 브랜치 형식(-로 시작 금지)·"
                    f'{reg["base"]} 과 동일·빈 --green(검증 증적 필수)·같은 '
                    "저장소 같은 브랜치의 대기 중복 중 하나다")
            auto = tracker.setting_get(conn, merge_worker.auto_key(ex["id"]), "1") == "1"
            halted = tracker.setting_get(conn, merge_worker.halt_key(repo, ex["id"]), "")
            if auto:
                tracker.merge_req_mark(conn, rid, "approved", "자동 처리 대기")
            label = reg["label"] or repo
            tracker.add_log(conn, iid,
                            f"[머지 대기] 큐 {rid} {label} {branch} — 실행기 {ex_name} — "
                            f"초록: {green[:120]}{inherited}")
            if auto and not halted:
                merge_worker.enqueue_team_local(conn, rid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, f"저장하지 못했다: {e}"
    head = (f"merge-request 등록 — 큐 {rid} · {OPS_SVC_BASE}/merge\n"
            f"저장소: {label}\n실행기: {ex_name}\n")
    tail = _request_tail(reg["base"], iid=iid, track=track)
    note = "개인 develop 에 머지되면 제출(팀 큐)로 origin 에 올라간다."
    try:
        notify.emit("merge", f"🔀 머지 대기: #{iid} {title}",
                    body=f"{branch} — 초록: {green[:200]}",
                    url=f"{OPS_SVC_BASE}/merge", issue_id=iid,
                    tags=["twisted_rightwards_arrows"])
    except Exception:  # noqa: BLE001
        pass
    if auto and halted:
        return 200, (head +
                     f"⛔ 다만 이 실행기의 개인 큐가 지금 정지 상태다({halted[:120]}) — "
                     "주인이 /merge 에서 해제해야 밀린다. 바로 처리되지 않으니 기다리지 마라" + tail)
    if auto:
        return 200, (head + "자동 처리가 켜져 있다. 그 실행기가 순서대로 밀고 곧 처리한다 — "
                     f"결과는 이슈 로그에 남는다. {note}" + tail)
    return 200, (head + f"승인 대기 모드다. 사람이 /merge 에서 승인하면 그 실행기가 민다. {note}" + tail)

# ── 화면(/merge) ────────────────────────────────────────────────────────

_STATE_PILL = {"waiting": ("warn", "승인 대기"), "approved": ("warn", "등록, 자동 차례"),
               "running": ("ok", "진행 중"), "merged": ("ok", "머지됨"),
               "failed": ("bad", "실패"), "canceled": ("idle", "취소")}


def _btn_form(rid, action, token, label, ic, *, ghost=False, confirm=""):
    """상태별 버튼 하나 — 폼 골격은 기존 취소 버튼 그대로, 라벨·아이콘·확인
    문구만 상태에 맞춰 바꾼다.

    **`confirm` 은 raw 텍스트로 넘겨라** — 여기서 JS 리터럴(`json.dumps`)로
    만든 뒤 HTML 속성으로 escape 한다. 호출부가 `ui.esc` 를 미리 걸면 이중
    이스케이프라 사람에게 엔티티가 그대로 보인다.

    옛 판은 `confirm('{문구}')` 로 작은따옴표 안에 끼워 넣었다(독립 리뷰
    Minor): `html.escape` 가 `'` 를 `&#x27;` 로 바꾸고 브라우저가 속성값에서
    그걸 `'` 로 되돌리므로 JS 문자열이 그 자리에서 끊기고 — **확인 창이
    조용히 사라진 채 폼이 그냥 제출된다**. 지금은 `tracker._BRANCH_RE` 가
    브랜치명에서 `'` 를 막아 도달 불가지만(2026-08-24 실측), 정규식이 나중에
    넓어지면 조용히 되살아나는 종류라 escape 를 값에 의존하지 않게 뒀다."""
    # `ensure_ascii=False` — 기본값은 한글을 \uXXXX 로 부풀려 페이지 소스에서
    # 문구를 읽을 수 없게 만든다(브라우저 동작은 같지만 바이트만 는다).
    onsubmit = (' onsubmit="return confirm('
                + html.escape(json.dumps(confirm, ensure_ascii=False)) + ')"'
                if confirm else "")
    cls = "btn sm ghost" if ghost else "btn sm"
    return (f'<form action="{ui.base()}/merge/{rid}/{action}" method="post" '
            f'style="margin:0"{onsubmit}>' + ui.hidden("token", token)
            + f'<button type="submit" class="{cls}">{ui.icon(ic)} '
            f'{label}</button></form>')


def _detail_parts(r, known=frozenset()):
    """(머지 커밋 링크, detail 글 문단) — 둘 다 빈 글일 수 있다. merged 행은 첫 토큰이 머지 커밋 sha 다
    (`merge_worker` 의 archive 갈래가 같은 규약을 읽는다) — 그 sha 만 `/git/<repo>/<sha>` 로 걸어 링크 줄
    (`_links_line`)로 보내고, 나머지 글은 문단으로 남긴다. sha 꼴이 아니면(타임아웃 사유가 앞에 온 옛 행) 링크 없이
    글자 그대로.

    `known` 은 **실존하는 이슈 번호 집합**이다(이슈 #715) — 본문의 `#N` 을
    그만큼만 링크한다. 빈 집합이면 하나도 안 건다."""
    text = r.get("detail") or ""
    if not text:
        return "", ""
    if r.get("state") == "merged":
        first, _sep, rest = text.partition(" ")
        if gitlog.SHA_RE.fullmatch(first):
            link = (f'<a href="{ui.base()}/git/{_repo_of(r)}/{first}">'
                    f'<code>{ui.esc(first[:8])}</code></a>')
            return link, (f'<p class="meta">{ui.link_refs(ui.esc(rest), known)}</p>'
                          if rest.strip() else "")
    return "", f'<p class="meta">{ui.link_refs(ui.esc(text), known)}</p>'


def _range_link(r):
    """머지 **전** 카드의 diff 링크(spec 1-4) — 무엇을 승인하는지 볼 길. merged 행은
    `_detail_parts` 가 머지 커밋 sha 로 이미 걸므로 여기선 안 낸다. rev 문법 `a..b` 는
    `gitlog.REV_RE` 가 받고, 브랜치 이름은 등록 때 `tracker._BRANCH_RE` 를 지난 값이라
    `/`·`.` 밖 문자가 없다 — 그래도 속성엔 esc 를 두른다."""
    if r.get("state") == "merged":
        return ""
    rev = f'{r["base"]}..{r["branch"]}'
    return (f'<a href="{ui.base()}/git/{_repo_of(r)}/{ui.esc(rev)}">'
            f'{ui.icon("description")} {ui.esc(rev)}</a>')


def _screen_links(r, bmap, wts):
    """행에서 바로 갈 화면 입구(이슈 #715 → #1119) — 브랜치 바로가기 묶음(`links.branch_entries`: 코드 ·
    code-server · 관전). 라벨과 아이콘은 묶음이 함께 낸다 — 여기 따로 표를 두면 묶음에 줄이 늘 때 그 줄이 엉뚱한
    아이콘으로 선다(옛 라벨→아이콘 표는 code-server 줄을 문서 아이콘으로 그렸을 것이다). 항목이 없으면 아무것도
    안 찍는다(대상이 하나로 안 정해지는 링크는 빌더가 이미 뺀다).

    **머지된 행의 「코드」는 머지 커밋으로 간다**: `base..branch` 가 비어 범위 diff 는 빈 화면이라, 묶음이 머지 커밋
    `/git/<repo>/<sha>`(브랜치 전체 diff)를 낸다. 워크트리 두 항목은 그 워크트리가 살아 있을 때만이다 — 머지 뒤에도
    슬롯이 떠 못 지운 워크트리(이슈 #280)는 "왜 안 지워졌나" 를 보는 자리가 정확히 관전이다.

    링크 조각의 목록을 낸다 — 줄 감싸기는 `_links_line` 몫이다(이슈 #1139 마크 4).

    `bmap`(저장소당 한 번 만든 브랜치 맵)과 `wts`(화면당 한 번 푼 워크트리
    허용목록)는 **둘 다 화면이 만들어 넘긴다** — 행마다 풀면 행 수만큼
    `git worktree list` 가 뜬다(리뷰 1차 Important, 실측 12행 24회)."""
    entries = links.branch_entries(_repo_of(r), r["branch"], r["base"], state=r.get("state") or "",
                                   merge_sha=links.merge_sha_of(r), branch_map=bmap, worktrees=wts)
    return [f'<a href="{ui.addr(ui.esc(href))}"{links.new_tab(label)}>'
            f'{ui.icon(ic)} {ui.esc(label)}</a>'
            for label, href, ic in entries]


def _log_link(r):
    """게이트 로그 링크(spec 4-2) — 파일이 있는 카드마다(초록 포함). 파일 유무를 카드마다
    본다(`os.path.isfile` 한 번 — 화면엔 닫힌 카드가 CLOSED_SHOWN 장까지만 실린다)."""
    if not gatelog.exists(r["id"]):
        return ""
    return (f'<a href="{ui.base()}/merge/{r["id"]}/gate">'
            f'{ui.icon("description")} 게이트 로그</a>')


def _links_line(parts):
    """카드의 링크 줄 하나 — 범위 diff·코드·code-server·관전·머지 커밋·게이트 로그를 ` · ` 로 잇는다(이슈 #1139
    마크 4). 링크마다 `<p>` 로 감싸던 동안 카드 한 장이 링크 셋에 세 줄을 써, 목록은 세로로 길고 가로는 비었다.
    좁은 폭에서는 줄이 접힌다(`.meta.links` 는 감싸기만 한다). 조각이 없으면 빈 글."""
    parts = [p for p in parts if p]
    if not parts:
        return ""
    return '<p class="meta links">' + " · ".join(parts) + "</p>"


def _req_card(token, r, halted="", superseded=False, known=frozenset(),
              bmap=None, wts=None, wait=None, repair=None, deployed=None, lane_pos=None, now=None):
    """요청 카드 하나. `halted` 는 **이 행의 저장소** 정지 사유다(빈 문자열이면
    안 섰다) — 승인 확인 문구가 그 저장소 얘기를 해야 한다.

    `superseded`(이슈 #189 7항): 같은 (저장소·브랜치·base) 의 **뒤** 요청이
    이미 머지됐다 — 이 실패는 해소된 과거다. 그런데 화면은 종전대로 빨간
    '실패' + 살아 있는 재시도 버튼을 냈고, 누르면 빈 --no-ff 커밋이 생기는
    바로 그 함정이었다(큐 28 과 같은 형태를 화면이 부추겼다). 해소된 실패는
    재시도를 아예 안 그리고 내리기만 남긴다.

    `bmap`·`wts`: 이 행 저장소의 브랜치 맵과 워크트리 허용목록 — 화면이
    저장소당 한 번·화면당 한 번 만들어 내린다(이슈 #715).

    `wait`: approved 행의 대기 이유 `(글, 「지금 처리」를 낼까)` — `wait_reason` 이 화면 한 장의 재료로 센다.

    `repair`: failed 행의 수리 상태(`repair_state` 의 값, 이슈 #1217 마크 1) — 재등록됨·수리 중·수리 멈춤·수리 보류면
    알약이 그 말이 되고 그 아래 한 줄이 이유를 단다. 재등록됨은 재시도를 안 그린다(같은 브랜치가 이미 큐에 있다).

    `deployed`: 머지된 행이 상주 사본에 놓였나(이슈 #2298, `deploy_marks` 의 `state`) — "ok"·"pre" 면 상태 알약 옆에
    「배포됨」·「배포 전」 알약을 단다. None 이면(배포 안 하는 저장소, 표 없음, 저장소에 없는 sha) 안 단다.

    `lane_pos`: approved 행(보류 행도)의 줄 안 차례(`lane_positions`, 이슈 #2362) — 「줄 n째」 알약을 달고, 2째부터는
    대기 줄에 「다음 차례로」 단추를 낸다. None 이면(팀 모드 카드·approved 밖) 둘 다 없다. 당긴 행은 큐에 서 있는
    동안 「당김 · 누가 · n분 전」 알약이 붙는다(`_bump_mark`, `now` 는 그 시각의 기준)."""
    kind, label = _STATE_PILL.get(r["state"], ("idle", r["state"]))
    ic = ""
    state = r["state"]
    rkey = (repair or {}).get("key", "")
    if state == "failed" and superseded:
        kind, label = "idle", "실패(해소됨)"
    elif state == "failed" and rkey in _REPAIR_PILL:
        kind, label, ic = _REPAIR_PILL[rkey]
    btns = ""
    if state == "waiting":
        # 승인 대기 — 사람이 큐에 올릴지(승인) 내릴지(취소) 정한다. 승인은
        # 워커가 곧바로 집어갈 수 있어 실행 확인 문구를 붙인다.
        btns = ('<div class="btns end">'
                + _btn_form(r["id"], "approve", token, "승인", "check",
                           confirm=f"{r['branch']} 을 큐에 올린다. "
                           + ("큐가 정지 상태라 승인해도 지금은 안 민다 — "
                              "정지를 해제해야 돈다. 승인할까?" if halted else
                              "승인하면 워커가 순서대로 민다. 승인할까?"))
                + _btn_form(r["id"], "cancel", token, "취소",
                           "delete_outline", ghost=True)
                + '</div>')
    elif state == "approved":
        # 워커가 곧 집는다 — 되돌릴 수 있는 건 취소뿐이다(재승인은 의미
        # 없다, 이미 승인된 상태).
        btns = ('<div class="btns end">'
                + _btn_form(r["id"], "cancel", token, "취소",
                           "delete_outline", ghost=True)
                + '</div>')
    elif state == "failed":
        # 워커가 실패로 끝냈다 — 재시도는 approved 로 되돌려 다시 줄을
        # 세운다(브랜치를 고쳐 재등록할 필요 없이 같은 요청을 다시 민다).
        #
        # **내리기가 나란히 선다**(이슈 #165 사각 2): 실패가 이미 다른
        # 요청으로 해소된 경우(같은 브랜치 재등록 → 머지)가 실제로 있었고
        # (큐 28), 그때 화면이 주는 유일한 선택지가 재시도였다.
        #
        # 확인 문구는 **재시도 쪽**에 붙는다 — 이 둘 중 위험한 쪽이 그쪽이다.
        # 누르면 워커를 즉시 깨우는데(`_transition` → `spawn_worker`),
        # 브랜치가 이미 base 에 담겨 있으면 빈 --no-ff 머지 커밋이 생긴다.
        # 내리기는 waiting 행의 '취소' 와 같은 등급이라 확인을 안 붙인다.
        if superseded:
            # 재시도를 안 그린다 — 같은 브랜치의 뒤 요청이 이미 머지됐으니
            # 재시도의 결과는 빈 머지 커밋뿐이다. 남는 동작은 내리기 하나.
            btns = ('<p class="meta">같은 브랜치의 뒤 요청이 이미 머지됐다 — '
                    '이 실패는 해소된 과거라 재시도가 없다.</p>'
                    '<div class="btns end">'
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True)
                    + '</div>')
        elif rkey == "reregistered":
            # 재시도를 안 그린다 — 같은 브랜치의 뒤 요청이 이 일을 이어받았다(큐에 서 있거나 그것도 실패). 재시도하면 같은 브랜치 요청이 둘이
            # 되고, 앞의 것이 머지되면 뒤의 것은 빈 머지 커밋이 된다. 그쪽 카드로 가는 링크와 내리기만 남긴다.
            later = int(repair["later"])
            btns = (f'<p class="meta mq-repair">같은 브랜치를 다시 등록했다 → <a href="#mq{later}">큐 {later}</a>'
                    ' — 그쪽이 이 일을 이어받았으니 재시도가 없다.</p>'
                    '<div class="btns end">'
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True)
                    + '</div>')
        else:
            btns = (_repair_note(repair)
                    + '<div class="btns end">'
                    + _btn_form(r["id"], "retry", token, "재시도", "replay",
                               confirm=f"{r['branch']} 을 큐에 다시 올린다. "
                               "이미 다른 요청으로 머지됐다면 빈 머지 커밋이 "
                               "생긴다 — 재시도할까?")
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True)
                    + '</div>')
    # running 은 버튼 없음 — 워커가 지금 이 항목을 붙잡고 있어(락) 사람이
    # 끼어들 수 없다. merged/canceled 도 종결이라 버튼이 없다.
    sha_link, detail = _detail_parts(r, known)
    if state == "approved" and wait:
        # 승인된 행의 detail(「자동 처리 대기」·「사람이 승인」…)은 등록 때 박힌 글이라 「얼마나 기다리나」에 답하지
        # 못했다(이슈 #1139 마크 2) — 보는 시점의 이유로 바꾸고, 원래 글은 툴팁으로 남긴다
        # 보류 사유는 사람이 정리할 것이라 폰에서도 보여야 한다 — 툴팁으로 숨기지 않고 그 아래 대기 줄을 덧붙인다
        detail = (detail if is_held(r) else "") + _wait_html(token, r, *wait, bump=bool(lane_pos and lane_pos > 1))
    # 저장소 알약은 **항상** 낸다 — 기본값일 때만 숨기면 옛 행(repo 컬럼이
    # 없던 시절 = 전부 EdgeSquare)과 새 EdgeSquare 행이 화면에서 똑같이 보여,
    # "이 카드는 어느 저장소인가" 가 알약의 유무라는 암묵 규칙이 된다. 브랜치
    # 이름만으로는 저장소를 못 가른다(같은 이름이 두 곳에 살 수 있다).
    repo_pill = ui.pill("idle", _repo_label(_repo_of(r)))
    # 종결 카드(머지됨·해소된 실패·취소)의 초록은 두 줄에서 자르고 전문은
    # title 에 싣는다(#760 G3-20) — 끝난 카드 15장이 폰에서 초록 4~7줄씩을
    # 펴, 이 화면의 목적(대기·실패 확인)과 무관한 이력이 스크롤을 먹었다.
    # 결과 확인은 알약·sha·게이트 로그로 충분하다. 살아 있는 카드는 그대로 편다.
    closed = state in ("merged", "canceled") or (
        state == "failed" and superseded)
    clamp = (' style="display:-webkit-box;-webkit-line-clamp:2;'
             '-webkit-box-orient:vertical;overflow:hidden"'
             f' title="{ui.esc(r["green"])}"' if closed else "")
    return (
        f'<div class="card" tabindex="-1" id="mq{int(r["id"])}">'
        '<div class="card-head">'
        f'<span class="card-title">{ui.esc(r["branch"])} → '
        f'{ui.esc(r["base"])}</span>{repo_pill}{ui.pill(kind, label, ic)}{_deploy_pill(deployed)}'
        + (ui.pill("idle", f"줄 {int(lane_pos)}째") if lane_pos and state == "approved" else "")
        + _bump_mark(r, now) + '</div>'
        # 요청 id 는 **`큐 N`** 으로, `#` 은 이슈 번호 전용이다 — 카드·응답·로그
        # 어디에도 요청 id 가 없어 사람이 "372" 를 찾을 곳이 없었고(2026-09-14),
        # 세션은 그걸 `#372` 로 적어 이슈처럼 읽히게 했다.
        f'<p class="meta">큐 {r["id"]} · <a href="{ui.base()}/issues/{r["issue_id"]}">'
        f'#{r["issue_id"]}</a> · {ui.ts(r["created"])}</p>'
        f'<p class="meta"{clamp}>초록: '
        f'{ui.link_refs(textlinks.esc(r["green"]), known)}</p>'
        + _links_line([_range_link(r), *_screen_links(r, bmap or {}, wts or {}),
                       sha_link, _log_link(r)])
        + detail + btns + '</div>')


# ── 대기 이유(이슈 #1139 마크 2) ────────────────────────────────────────────
#
# 「자동 처리 대기」는 등록 때 박힌 글이라 사람이 「얼마나 기다리나」「지금 못 미나」를 물을 자리가 없었다. 보는
# 시점의 재료(앞 차례·진행 중 행·워커 프로세스)로 이유를 센다. **워커를 깨우는 길만 연다** — 직접 머지 `run()` 은
# 배포·자동 push 가 안 붙어(그 docstring) 화면에 다시 내지 않는다. 깨우기는 `spawn_worker` 라 이미 도는 워커가
# 있으면 둘째가 락을 못 잡고 곧 나간다(무해).
GATE_MIN = merge_worker.GATE_TIMEOUT_SEC // 60
# approved 행에 박히는 **평이한** detail — 등록·승인·재시도·회수가 쓰는 글이다(`handle_request_api`·`handle_approve`·
# `handle_retry`·`merge_worker.reap_stale_running`). 이 밖의 detail 은 워커가 보류하며 남긴 사유(`보류(k/3): …`,
# 스테이지 보류)라 사람이 정리해야 풀린다 — 덮지 않고 그대로 보이고, 깨우기 단추도 안 낸다(깨워도 같은 보류다).
# 정본은 `tracker.MERGE_PLAIN_APPROVED`·`tracker.merge_req_held` 다(이슈 #2362 — 당기기가 같은 판정으로 「앞」을 센다).
_PLAIN_APPROVED = tracker.MERGE_PLAIN_APPROVED


def is_held(r):
    """approved 행이 워커 보류 사유를 달고 있나 — 평이한 detail 밖이면 보류다(`tracker.merge_req_held`)."""
    return tracker.merge_req_held(r)


def _worker_argvs():
    """떠 있는 머지 워커들의 argv(글자 목록) — `/proc` 를 읽어 하나씩 낸다. `/proc` 를 못 열면 OSError."""
    pids = [d for d in os.listdir("/proc") if d.isdecimal()]
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                raw = f.read().split(b"\0")
        except OSError:
            continue
        argv = [a.decode("utf-8", "replace") for a in raw]
        if any(a.endswith("merge_worker.py") for a in argv) and ("--drain" in argv or "--tick" in argv):
            yield argv


def worker_alive(repo=None):
    """머지 워커 프로세스가 떠 있나 — True·False, 못 읽으면 None. `/proc` 의 명령줄을 **읽기만** 한다.

    `repo` 를 주면 그 저장소를 미는 워커만 센다(이슈 #1538): argv 에 `--repo <repo>` 가 있거나, `--repo` 없는 옛 꼴
    `--drain`·`--tick`(모든 저장소를 돈다 — `--tick` 은 띄우기에 실패하면 그 자리에서 돈다)이다.

    락을 잡아 보는 길은 쓰지 않는다: 잡아 본 그 순간 막 뜬 워커가 락을 못 잡고 즉시 나간다(`acquire_lock` 은
    둘째를 내보낸다) — 화면 새로고침 한 번이 머지를 5분 미루는 꼴이다."""
    try:
        for argv in _worker_argvs():
            if repo is None or "--repo" not in argv:
                return True
            i = argv.index("--repo")
            if i + 1 < len(argv) and argv[i + 1] == repo:
                return True
    except OSError:
        return None
    return False


def _minutes_since(stamp, now):
    try:
        then = _dt.datetime.fromisoformat(str(stamp)[:19])
    except ValueError:
        return None
    return max(0, int((now - then).total_seconds() // 60))


def wait_reason(r, rows, halted="", alive=False, now=None, halts=()):
    """(글, 「지금 처리」를 낼까) — approved 행 `r` 이 왜 아직 안 밀렸나. 순수 판정이라 화면도 시험도 이 함수 하나다.

    갈래: ① 그 저장소가 정지(해제가 먼저라 깨우기도 없다) ② 진행 중 행이 있다 — 차례(「앞 차례 N건」·「다음 차례」)만
    ③ 진행 중은 없고 워커가 떠 있다 — 곧 집는다 ④ 워커가 없다(또는 못 읽었다) — 타이머가 5분 안에 집는다, 이때만
    「지금 처리」. ②가 진행 중 큐 번호·몇 분째·게이트 상한을 행마다 달던 꼬리는 걷었다(이슈 #1217 결정 1) — 대기 행
    여덟 장이 같은 글을 여덟 번 말했고, 진행은 맨 위 요약 카드(`queue_summary_html`) 한 곳이 말한다. 보류 행(`is_held`)은 ①③④ 대신 「사유를 정리해야 민다」이고 깨우기가 없다. 앞 차례는 워커의
    순서(`merge_req_next(repo)` — **그 저장소 줄 안**의 줄 차례 `tracker.merge_lane_key`, 이슈 #1538·#2362)대로 세고, 보류 행도
    센다 — 워커는 보류 행을 틱마다 다시 집어 게이트를 다시 돌린다(`drain` 의 `held` 는 한 패스 동안만 산다). 진행 중도 같은 저장소 행만이다 — 다른 저장소 게이트는 이 행을 막지 않는다. `alive` 는
    이 행 저장소의 워커다(`worker_alive(repo)`). `halts`(정지한 저장소 키 모음)는 옛 호출 꼴로 남았다 — 같은
    저장소가 정지면 ① 갈래가 먼저다."""
    if now is None:
        now = _dt.datetime.now()
    if halted:
        return (f"{_repo_label(_repo_of(r))} 큐가 정지해 안 민다 — 위 배너에서 해제해야 돈다", False)
    lane = _repo_of(r)
    me = tracker.merge_lane_key(r)
    ahead = sum(1 for x in rows if x["state"] == "approved" and x["id"] != r["id"]
                and tracker.merge_lane_key(x) < me
                and _repo_of(x) == lane and _repo_of(x) not in halts)
    head = f"앞 차례 {ahead}건" if ahead else "다음 차례"
    if is_held(r):
        return f"{head} · 보류 중 — 위 사유를 정리해야 민다(워커가 다시 볼 때마다 보류가 쌓인다)", False
    if any(x["state"] == "running" and _repo_of(x) == lane for x in rows):
        return head, False
    if alive:
        return f"{head} · 워커가 도는 중 — 곧 집는다", False
    if alive is None:
        return f"{head} · 워커 상태를 못 읽었다 — 5분 안에 타이머가 집는다", True
    return f"{head} · 워커가 안 떠 있음 — 5분 안에 타이머가 집는다", True


def _kick_form(token, rid):
    """작은 「지금 처리」 — 워커 깨우기(`POST /merge/<id>/kick`). 대기 줄과 맨 위 요약 카드가 같이 쓴다."""
    return (f'<form action="{ui.base()}/merge/{int(rid)}/kick" method="post">'
            + ui.hidden("token", token)
            + '<button type="submit" class="btn ghost sm"'
            + ui.tip("워커를 지금 깨운다 — 타이머를 기다리지 않는다. 순서와 게이트는 그대로다")
            + f'>{ui.icon("play_circle")} 지금 처리</button></form>')


def _wait_html(token, r, text, kick, bump=False):
    """approved 카드의 대기 줄 — 글과 (워커가 없을 때만) 작은 「지금 처리」, (줄 맨 앞이 아닐 때만) 작은 「다음 차례로」.
    평이한 원래 detail 은 툴팁이다(보류 사유는 `_req_card` 가 문단으로 따로 보인다)."""
    btn = (_kick_form(token, r["id"]) if kick else "") + (_bump_form(token, r["id"]) if bump else "")
    orig = "" if is_held(r) else (r.get("detail") or "")
    title = f' title="{ui.esc(orig)}"' if orig else ""
    return (f'<div class="meta mq-wait"{title}>'
            f'<span>자동 처리 대기 — {ui.esc(text)}</span>{btn}</div>')


def handle_kick(rid, _form):
    """`POST /merge/<id>/kick` — approved 행의 워커 깨우기(이슈 #1139 마크 2). 상태를 안 바꾸고 `spawn_worker` 만
    부른다. approved 가 아니면 깨울 이유가 없어 거절한다(이미 집혔거나 끝났다)."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.merge_req(conn, rid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("깨우지 못했다", str(e), ""), active="/merge"), ""
    if row is None or row["state"] != "approved":
        return 200, ui.page(
            "머지 큐", ui.alert("깨우지 못했다", "자동 차례(승인됨) 상태가 아니다 — 이미 집혔거나 끝났다", "")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    if not spawn_worker(_repo_of(row)):
        return 200, ui.page(
            "머지 큐", ui.alert("워커를 못 띄웠다", "systemd-run 이 실패했다(사유는 콘솔 journal)",
                              "5분 타이머가 그대로 집는다")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    return 200, "", f"/merge#mq{int(rid)}"


# ── 당기기(이슈 #2362) ──────────────────────────────────────────────────────────
#
# 자동 차례(approved) 요청 하나를 그 저장소 줄의 다음 차례로 당긴다. 순서의 정본은 `merge_request.bump`
# (`tracker.merge_req_bump`·`merge_lane_key`)이고, 여기는 화면·API 두 입구가 나눠 쓰는 한 자리(`bump`)와 이슈 로그다.
# 순서만 바꾸므로 워커를 깨우지 않는다. 팀 모드는 이번 판 밖이라 두 입구가 409 로 거절한다 — 팀 모드의 줄은 저장소가
# 아니라 실행기이고 일(`work`)의 정렬을 고쳐야 맞는다(설계 `specs/2026-12-04-merge-bump-2362-design.md` 「팀 모드」).
TEAM_BUMP_REFUSAL = "팀 모드 당기기는 아직 없다"
BUMP_TIP = "이 줄의 다음 차례로 당긴다 — 도는 중인 머지는 끊지 않는다. 밀린 요청의 이슈에 한 줄 남는다"


def lane_positions(rows):
    """{요청 id: 줄 안 차례(1부터)} — approved 행 전부(보류 행도), 저장소 줄마다 `tracker.merge_lane_key` 순.
    워커가 집는 순서 그대로다 — 워커는 보류 행을 틱마다 다시 집는다(`tracker._merge_lane_ahead`)."""
    lanes = {}
    for r in rows:
        if r["state"] == "approved":
            lanes.setdefault(_repo_of(r), []).append(r)
    out = {}
    for lane in lanes.values():
        for i, r in enumerate(sorted(lane, key=tracker.merge_lane_key), 1):
            out[int(r["id"])] = i
    return out


def _bump_who():
    """「누가」 — CLI(`X-Watchdog-Src: cli:<이름>`)면 세션 id8(`세션 abcd1234`)이나 `cli:<이름>`, 그 밖(화면)은 개인
    모드면 「사람」, 팀 모드면 로그인한 사람 이름(`_who_label`)이다. 출처는 콘솔이 요청마다 심은 값(`tracker.src_planted`)을
    읽는다."""
    kind, detail, session = tracker.src_planted()
    if kind == "cli":
        return f"세션 {session}" if session else f"cli:{detail}"
    if not config.is_team():
        return "사람"
    import auth
    principal = auth.current()
    conn = tracker.connect()
    try:
        return _who_label(conn, principal)
    finally:
        conn.close()


def _bump_logs(conn, row, passed, by):
    """당긴 쪽 이슈에 한 줄, 지나간 요청의 이슈마다 한 줄(같은 이슈면 한 번, 당긴 쪽 이슈는 뺀다)."""
    rid = int(row["id"])
    ahead = ", ".join(str(int(p["id"])) for p in passed)
    tracker.add_log(conn, row["issue_id"],
                    f'[머지 큐 당김] 큐 {rid}({row["branch"]})을 {_repo_label(_repo_of(row))} 줄 다음 차례로 당겼다'
                    f' — {by} · 앞에 있던 큐 {ahead}')
    per_issue = {}
    for p in passed:
        if p["issue_id"] != row["issue_id"]:
            per_issue.setdefault(p["issue_id"], []).append(str(int(p["id"])))
    for iid, ids in per_issue.items():
        tracker.add_log(conn, iid, f'[머지 큐 밀림] 큐 {rid}(이슈 #{row["issue_id"]})이 큐 {", ".join(ids)} 앞으로'
                                   f' 당겨졌다 — {by}')


def bump(rid, by):
    """당기기 한 건 — `tracker.merge_req_bump` 의 답에 `row`(당기기 전 행, 없으면 None)를 더해 돌려준다. 실제로 당겼을
    때만(ok 이고 already 아님) 이슈 로그를 남긴다 — 못 당긴 것을 당겼다고 적지 않는다(`handle_cancel` 과 같은 계약)."""
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
        res = dict(tracker.merge_req_bump(conn, rid, by))
        if res["ok"] and not res["already"]:
            _bump_logs(conn, row, res["passed"], by)
    finally:
        conn.close()
    res["row"] = row
    return res


def _bump_refusal(res):
    state = res["state"] or "없음"
    return f"자동 차례(승인됨) 요청이 아니다(지금 {state})"


def handle_bump(rid, _form):
    """`POST /merge/<id>/bump` — 화면 단추. 성공(이미 다음 차례 포함)은 그 행으로 302, 못 당기면 알림 화면, 팀 모드는 409."""
    if config.is_team():
        return _team_refuse(409, "당기지 못했다", TEAM_BUMP_REFUSAL)
    try:
        res = bump(rid, _bump_who())
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("당기지 못했다", str(e), ""), active="/merge"), ""
    if not res["ok"]:
        return 200, ui.page(
            "머지 큐", ui.alert("당기지 못했다", _bump_refusal(res),
                              "승인 대기면 승인한 뒤 당긴다 — 워커가 이미 집었거나 끝났으면 당길 것이 없다")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    return 200, "", f"/merge#mq{int(rid)}"


def handle_bump_api(rid):
    """`POST /api/merge/<id>/bump`(`bin/merge-bump`) → (code, json). 200 당김·이미 다음 차례, 404 없는 요청, 409 approved
    밖·팀 모드. 응답의 `passed` 는 지나간 요청(줄 차례 순)이다."""
    if config.is_team():
        return _api_json(409, {"ok": False, "error": TEAM_BUMP_REFUSAL})
    try:
        res = bump(rid, _bump_who())
    except sqlite3.Error as e:
        return _api_json(500, {"ok": False, "error": str(e)})
    row = res["row"]
    if row is None:
        return _api_json(404, {"ok": False, "error": f"없는 머지 요청이다: {rid}"})
    repo = _repo_of(row)
    out = {"ok": res["ok"], "already": res["already"], "state": res["state"], "rid": int(rid), "repo": repo,
           "repo_label": _repo_label(repo),
           "passed": [{"id": p["id"], "issue_id": p["issue_id"], "branch": p["branch"]} for p in res["passed"]]}
    if not res["ok"]:
        out["error"] = _bump_refusal(res)
        return _api_json(409, out)
    return _api_json(200, out)


def _bump_form(token, rid):
    """작은 「다음 차례로」(`POST /merge/<id>/bump`) — `_kick_form` 과 같은 꼴."""
    return (f'<form action="{ui.base()}/merge/{int(rid)}/bump" method="post">'
            + ui.hidden("token", token)
            + '<button type="submit" class="btn ghost sm"' + ui.tip(BUMP_TIP)
            + f'>{ui.icon("vertical_align_top")} 다음 차례로</button></form>')


def _bump_mark(r, now=None):
    """당긴 행의 표지 「당김 · 누가 · n분 전」 — 큐에 서 있는 동안(approved·running)만. 아니면 ''."""
    if not r.get("bumped_at") or r["state"] not in ("approved", "running"):
        return ""
    mins = _minutes_since(r["bumped_at"], now or _dt.datetime.now())
    when = "방금" if not mins else f"{mins}분 전"
    who = r.get("bumped_by") or "?"
    return ui.pill("warn", f"당김 · {who} · {when}", "vertical_align_top")


# ── 실패 행의 수리 상태(이슈 #1217 마크 1) ───────────────────────────────────
#
# 실패하면 워커가 수리 세션을 띄우는데(`merge_worker.launch_repair`), 화면은 빨간 「실패」만 내 큐가 멈춘 것처럼 읽혔다
# (큐 1272 — 충돌 실패 뒤 수리 세션이 같은 브랜치를 큐 1280 으로 다시 등록해 둔 상태였다). 판정은 순수 함수
# `repair_state` 하나이고, 재료(수리 세션 행·산 세션 목록·보류 줄)는 화면 한 장에 한 번 `repair_inputs` 가 모은다.
#
# 수리 세션은 `issue_session` 의 `origin='repair'` 행이고, 이름(`tmux` 칸)이 `merge-{큐 번호}-{브랜치}` 다
# (`merge_worker.repair_display` — DB 에 실제 `claude --name` 이 남는다, 이슈 #1994). 그 앞 행은 wrapper 라벨
# `subexec-{큐 번호}-{슬러그}` 로 남아 있어(옛 행은 고치지 않는다) 두 접두를 다 읽는다 — 시각을 대 보지 않고 큐 번호로 잇는다.
_REPAIR_PILL = {
    "reregistered": ("idle", "재등록됨", ""),
    "repairing": ("warn", "수리 중", "progress_activity"),
    "repair_idle": ("warn", "수리 멈춤", "pause_circle"),
    "repair_held": ("warn", "수리 보류", "snooze"),
}
# 사람이 아직 볼 실패 — 해소됨·재등록됨은 뺀다(그 일은 이미 다른 요청이 맡았다). 요약 카드의 「실패 N건」이 이것을 센다.
OPEN_FAIL_KEYS = ("repairing", "repair_idle", "repair_held", "failed")
# 뒤 요청이 이 상태면 그 일을 이어받은 것이다 — 실패도 든다(수리 세션이 다시 등록한 요청이 또 실패한 사슬: 앞 행까지
# 「실패」로 남으면 한 일이 두 건으로 세이고 앞 행 재시도가 같은 브랜치 시도를 겹친다, 이슈 #1217 리뷰). 머지됨은
# ① 해소가, 취소는 사람이 손을 뗀 것이라 뺀다.
_LATER_STATES = ("waiting", "approved", "running", "failed")


def later_req_map(rows):
    """(저장소, 브랜치, base) → 그 일을 이어받은(승인 대기·자동 차례·도는 중·실패) 요청의 가장 큰 id."""
    out = {}
    for r in rows:
        if r["state"] in _LATER_STATES:
            k = (_repo_of(r), r["branch"], r["base"])
            out[k] = max(out.get(k, 0), int(r["id"]))
    return out


def _repair_label(rid):
    """그 요청의 수리 세션 이름 접두들 — 새 `merge-{id}-` 와 옛 `subexec-{id}-`(str.startswith 에 그대로 넘기는 튜플)."""
    return (f"merge-{int(rid)}-", f"subexec-{int(rid)}-")


def repair_state(r, rows, sess_rows=(), live_rows=None, held_ids=frozenset(), now=None, *,
                 superseded=None, later=None):
    """failed 행 `r` 의 수리 상태 → `{"key": …}`(failed 가 아니면 None). 순수 판정이라 화면도 시험도 이 함수 하나다.

    우선순위: ① `superseded` — 뒤 요청이 이미 머지됨(`superseded_fn`) ② `reregistered` — 같은 (저장소·브랜치·base) 의
    뒤 요청이 그 일을 이어받음(큐에 살아 있거나 그것도 실패 — `later_req_map`), `later` 에 그 큐 번호 ③ `repairing` — 이 요청의 수리 세션(`sess_rows` 가운데
    `origin='repair'` 이고 이름이 `merge-{id}-` 또는 옛 `subexec-{id}-` 로 시작)이 산 세션 목록(`live_rows`)에 있고 쉬는 중이 아님, `mins` 는 시작부터
    분 ④ `repair_idle` — 같은 세션이 살아 있으나 쉬는 중(status `idle`), `mins` 는 쉰 지 분 ⑤ `repair_held` — 산 세션이
    있어 수리 발사가 보류됨(`held_ids` 에 이 id) ⑥ `failed`.

    `live_rows` 가 None 이면(레지스트리를 못 읽었다·팀 모드) ③④를 건너뛴다 — 틀려도 덜 말하는 쪽으로 틀린다. 산 세션을
    맞추는 규칙은 `sessguard.live_bound`·`issues.reg_status` 와 같다(bg 또는 sid). `superseded`·`later` 는 화면이 한 번
    만든 것을 넘기는 자리다 — 안 주면 `rows` 로 만든다."""
    if r.get("state") != "failed":
        return None
    if now is None:
        now = _dt.datetime.now()
    sup = superseded or superseded_fn(rows)
    if sup(r):
        return {"key": "superseded"}
    later = later_req_map(rows) if later is None else later
    nxt = later.get((_repo_of(r), r["branch"], r["base"]), 0)
    if nxt > int(r["id"]):
        return {"key": "reregistered", "later": nxt}
    if live_rows is not None:
        label = _repair_label(r["id"])
        mine = sorted((s for s in sess_rows
                       if s.get("origin") == "repair" and int(s.get("issue_id") or 0) == int(r["issue_id"])
                       and str(s.get("tmux") or "").startswith(label)),
                      key=lambda s: (str(s.get("created") or ""), int(s.get("id") or 0)), reverse=True)
        for s in mine:
            bg, sid = s.get("bg_id") or "", s.get("claude_sid") or ""
            if not bg:
                continue
            x = next((x for x in live_rows if x["bg"] == bg or (sid and x["sid"] == sid)), None)
            if x is None:
                continue
            base = {"bg": bg, "issue": int(r["issue_id"])}
            if x.get("status") != "idle":
                return dict(base, key="repairing", mins=_minutes_since(s.get("created"), now))
            mins = None
            if x.get("status_at"):
                mins = _minutes_since(_dt.datetime.fromtimestamp(x["status_at"] / 1000).isoformat(), now)
            return dict(base, key="repair_idle", mins=mins)
    if int(r["id"]) in held_ids:
        return {"key": "repair_held"}
    return {"key": "failed"}


def repair_inputs(conn, rows, superseded=None):
    """`repair_state` 의 재료 → (수리 세션 행, 산 세션 목록 | None, 보류 중인 큐 번호) — 화면 한 장에 한 번.

    물을 행은 해소되지도 재등록되지도 않은 실패뿐이다(실측 2026-11-06: 실패 86건 가운데 85건이 해소됨) — 그런 행이 없으면
    DB 도 레지스트리도 안 읽는다. 레지스트리는 수리 세션 행이 있을 때만 한 번 읽고, 못 읽으면(`RegistryError`) 또는 팀
    모드면 None 이다. 보류는 `merge_worker._held`(큐 번호로 `[머지 수리 보류]` 줄을 잇고 뒤의 `[머지 수리 재개]` 를 본다)."""
    sup = superseded or superseded_fn(rows)
    later = later_req_map(rows)
    cand = [r for r in rows if r["state"] == "failed" and not sup(r)
            and later.get((_repo_of(r), r["branch"], r["base"]), 0) <= int(r["id"])]
    if not cand:
        return [], None, frozenset()
    sess = [s for iid in dict.fromkeys(int(r["issue_id"]) for r in cand)
            for s in tracker.sessions_for(conn, iid) if s.get("origin") == "repair"]
    live = None
    if sess and not config.is_team():
        try:
            live = sessguard.registry_rows()
        except sessguard.RegistryError:
            live = None
    held = frozenset(int(r["id"]) for r in cand if merge_worker._held(conn, r))
    return sess, live, held


def repair_map(conn, rows, now=None, superseded=None):
    """failed 행마다 `repair_state` → {큐 번호: 상태}. 재료를 못 읽으면 판정은 「실패」 쪽으로 접힌다."""
    sup = superseded or superseded_fn(rows)
    try:
        sess, live, held = repair_inputs(conn, rows, sup)
    except Exception:                                   # noqa: BLE001 — 재료 하나가 화면을 죽이면 안 된다(실패로 접힌다)
        sess, live, held = [], None, frozenset()
    later = later_req_map(rows)
    return {int(r["id"]): repair_state(r, rows, sess, live, held, now, superseded=sup, later=later)
            for r in rows if r["state"] == "failed"}


def _repair_note(repair):
    """수리 상태 한 줄(수리 중·수리 멈춤·수리 보류) — 그 밖이면 빈 글. 세션 링크는 이슈 화면이다(머리에 산 세션이 선다)."""
    key = (repair or {}).get("key")
    if key not in ("repairing", "repair_idle", "repair_held"):
        return ""
    if key == "repair_held":
        return '<p class="meta mq-repair">산 세션이 있어 수리 발사를 보류했다 — 그 세션이 끝나면 다시 띄운다.</p>'
    link = (f'<a href="{ui.addr("/issues/%d" % int(repair["issue"]))}">'
            f'세션 {ui.esc(str(repair["bg"])[:8])}</a>')
    mins = repair.get("mins")
    if key == "repairing":
        text = f"수리 세션 {mins}분째" if mins is not None else "수리 세션이 도는 중"
    else:
        text = "수리 세션이 답을 기다린다" + (f" · 쉰 지 {mins}분" if mins is not None else "")
    return f'<p class="meta mq-repair">{text} · {link}</p>'


# ── 맨 위 「큐 요약」 카드(이슈 #1217 마크 2) ──────────────────────────────────
#
# 대기 행이 쌓이면 큐가 일하는지 한눈에 안 보였다 — 행마다가 아니라 맨 위 한 장이 넷(몇 건 · 지금 무엇 · 얼마나 진행 ·
# 얼마나 지남)에 답한다. 세 줄을 넘기지 않는다: 수 줄, 지금 처리 줄(도는 요청이 저장소마다 여럿이면 한 줄씩).
# `merge_band._slot("queue", …)` 자리라 `web/merge_band.js` 가 도는 중엔 4초, 아니면 30초마다 다시 받는다
# (`GET /merge/bands?k=queue` → `merge_band.queue_slot` → 이 함수). 숫자는 새로 세지 않는다 — 진행 재료는
# `merge_progress.band`, 그림은 「지금」 줄과 같은 `merge_band._run_line` 이다.
_SUM_TITLE_CUT = 40


def _halts(conn):
    """정지한 저장소 → 사유. **레지스트리 전체**를 훑는다(행이 없는 저장소도 정지해 있을 수 있다 — `render_page`)."""
    return {k: v for k, v in (
        (k, tracker.setting_get(conn, merge_worker.halt_key(k), ""))
        for k in config.MERGE_REPOS) if v}


def _cnt(n):
    """수 — `.num`, 0 은 흐리게."""
    return f'<span class="num{" zero" if not n else ""}">{int(n)}</span>'


def _sum_counts(rows, halts, repairs, now):
    waiting = sum(1 for r in rows if r["state"] == "waiting")
    approved = sum(1 for r in rows if r["state"] == "approved")
    running = sum(1 for r in rows if r["state"] == "running")
    states = [v["key"] for v in repairs.values() if v]
    fails = sum(1 for k in states if k in OPEN_FAIL_KEYS)
    sub = [(w, sum(1 for k in states if k == key))
           for key, w in (("repairing", "수리 중"), ("repair_idle", "수리 멈춤"), ("repair_held", "수리 보류"))]
    sub = " · ".join(f"{w} {_cnt(n)}" for w, n in sub if n)
    today = now.strftime("%Y-%m-%d")
    merged = sum(1 for r in rows if r["state"] == "merged" and str(r.get("updated") or "")[:10] == today)
    head = (f"⛔ {ui.esc(' · '.join(_repo_label(k) for k in halts))} 정지 · " if halts else "")
    return (f'<p class="mq-sum-n">{head}'
            f'<b>남은 차례</b> {_cnt(waiting + approved + running)}건'
            f'(진행 {_cnt(running)} · 자동 {_cnt(approved)} · 승인 대기 {_cnt(waiting)})'
            f' · <b>실패</b> {_cnt(fails)}건' + (f"({sub})" if sub else "")
            + f' · <b>오늘 머지</b> {_cnt(merged)}건</p>')


def _sum_run(r, b, title):
    """도는 요청 한 줄 — 저장소 알약 · 브랜치 → base · 이슈(행 `#mq{id}` 로) · 게이트 로그, 그 아래 진행."""
    meta, track = merge_band._run_line(b)
    if b.get("deadline_hm"):
        meta += (f' · 상한 {_num_s(str(b.get("gate_budget_min") or merge_progress.GATE_BUDGET_SEC // 60) + "분")}'
                 f'({_num_s(b["deadline_hm"])})')
    name = f'#{int(r["issue_id"])} {title}'
    cut = name[:_SUM_TITLE_CUT] + "…" if len(name) > _SUM_TITLE_CUT else name
    return (f'<div class="mq-sum-run" data-mplive data-rid="{int(r["id"])}">'
            f'<div class="mq-sum-h"><span class="mp-st run">{ui.icon("progress_activity")} 지금 처리</span>'
            f'{ui.pill("idle", _repo_label(_repo_of(r)))}'
            f'<span class="mq-sum-b">{ui.esc(r["branch"])} → {ui.esc(r["base"])}</span>'
            f'<a class="mq-sum-t" href="#mq{int(r["id"])}" title="{ui.esc(name)}">{ui.esc(cut)}</a>'
            f'{merge_band._log_btn(b)}</div>'
            f'<p class="mq-sum-m">{meta}</p>{track}</div>')


def _num_s(text):
    return f'<span class="num">{ui.esc(text)}</span>'


def _alive_for(alive, repo):
    """`alive` 재료에서 그 저장소 워커 값 — 저장소별 사전(`render_page`, 이슈 #1538)이면 그 칸(없으면 False), `...` 이면
    지금 `/proc` 을 훑고(`worker_alive(repo)`), 그 밖(True·False·None)은 그대로다."""
    if alive is ...:
        return worker_alive(repo)
    if isinstance(alive, dict):
        return alive.get(repo, False)
    return alive


def _sum_idle(token, rows, halts, now, alive):
    """도는 요청이 없을 때의 한 줄 — 다음 차례가 있으면 `wait_reason` 의 ③④ 글(워커가 없으면 「지금 처리」), 정지면
    배너로, 승인 대기뿐이면 그 말, 아무것도 없으면 「처리할 머지 없음」.

    「다음」은 워커가 집는 순서(`tracker.merge_lane_key`)의 첫 행이고 **보류 행도 든다**(이슈 #2366) — 워커는 보류 행을
    틱마다 다시 집는다(`tracker._merge_lane_ahead`). 맨 앞이 보류 행이면 그 행을 「다음」으로 이름하고, 같은 줄에 보류
    아닌 행이 있으면 「그 뒤 큐 M」을 그 행의 `wait_reason` 글로 잇는다 — 「지금 처리」도 그 행 몫이다(깨운 워커가 같은
    패스에서 보류 행을 다시 보고 이어 그 행을 민다). 자동 차례가 모두 보류면 단추 없이 「사유를 정리해야 민다」다(깨워도
    같은 보류다)."""
    queued = sorted((r for r in rows if r["state"] == "approved" and _repo_of(r) not in halts),
                    key=tracker.merge_lane_key)
    kick = ""
    if queued:
        first = queued[0]
        head = f'다음은 <a href="#mq{int(first["id"])}">큐 {int(first["id"])}</a>'
        if not is_held(first):
            text, can = wait_reason(first, rows, "", _alive_for(alive, _repo_of(first)), now, halts)
            out = f'지금 처리 없음 — {head} · {ui.esc(text.split(" · ", 1)[-1])}'
            kick = _kick_form(token, first["id"]) if can else ""
        elif all(is_held(r) for r in queued):
            out = f"지금 처리 없음 — {head}(보류 중) · 자동 차례가 모두 보류 중이라 사유를 정리해야 민다"
        else:
            out = f"지금 처리 없음 — {head}(보류 중 — 워커가 다시 집는다, 사유는 그 카드)"
            plain = next((r for r in queued if not is_held(r) and _repo_of(r) == _repo_of(first)), None)
            if plain is not None:
                text, can = wait_reason(plain, rows, "", _alive_for(alive, _repo_of(plain)), now, halts)
                out += (f' · 그 뒤 <a href="#mq{int(plain["id"])}">큐 {int(plain["id"])}</a>'
                        f' · {ui.esc(text.split(" · ", 1)[-1])}')
                kick = _kick_form(token, plain["id"]) if can else ""
    elif halts:
        out = (f'⛔ {ui.esc(" · ".join(_repo_label(k) for k in halts))} 큐가 정지해 아무것도 안 민다'
               ' — 위 배너에서 해제해야 돈다')
    elif any(r["state"] == "waiting" for r in rows):
        out = "지금 처리 없음 — 승인 대기만 있다, 승인해야 차례에 든다"
    else:
        out = "처리할 머지 없음"
    return f'<div class="mq-sum-idle meta mq-wait"><span>{out}</span>{kick}</div>'


def queue_summary_html(conn, now=None, *, token="", rows=None, halts=None, repairs=None, alive=...):
    """맨 위 요약 카드 자리(`.mp-slot[data-mpk=queue]`). `rows`·`halts`·`repairs` 는 화면(`render_page`)이 이미 센 것을
    넘기는 자리이고, 조각(`merge_band.queue_slot`)은 안 넘겨 여기서 센다. `alive` 는 워커 확인 값(안 주면 필요할 때만
    `/proc` 을 훑는다). 화면은 저장소별 사전(`{저장소: 값}`, 이슈 #1538)을 넘긴다 — `_alive_for`."""
    now = now or _dt.datetime.now().replace(microsecond=0)
    rows = tracker.merge_reqs(conn) if rows is None else rows
    halts = _halts(conn) if halts is None else halts
    repairs = repair_map(conn, rows, now) if repairs is None else repairs
    running = sorted((r for r in rows if r["state"] == "running"), key=lambda r: r["id"])
    lines = []
    for r in running:
        b = merge_progress.band(conn, r["id"], now, with_next=False)
        if b is None or b["state"] != "running":
            continue
        iss = tracker.get(conn, r["issue_id"]) or {}
        lines.append(_sum_run(r, b, iss.get("title") or ""))
    if not lines:
        lines.append(_sum_idle(token, rows, halts, now, alive))
    inner = '<div class="card mq-sum">' + _sum_counts(rows, halts, repairs, now) + "".join(lines) + "</div>"
    return merge_band._slot("queue", inner, bool(running), now)


def _status_card(rows):
    """상단 상태 카드 한 장(이슈 #1139 마크 3) — 자동 처리 행과 저장소별 push 행을 한 카드에 행으로 쌓는다. 그전엔
    카드 셋이 각자 전폭 단추를 달아 목록 위를 세 칸 먹었고, 「지금 push — 콘솔이 직접 민다」 같은 긴 단추가 카드 왼쪽에
    크게 떠 무엇이 주 화면인지 흐렸다. 행 = 왼쪽 글 · 오른쪽 알약과 짧은 `btn ghost sm`, 긴 설명은 툴팁이다(흐름 머리
    `flow_view.strip` 의 꼴)."""
    return '<div class="card mq-status">' + "".join(rows) + "</div>"


def _srow(text, side, *, repo="", role=""):
    """상태 카드의 행 하나 — 왼쪽 글(접힌다) · 오른쪽 알약과 단추(안 접힌다). push 행은 `data-repo` 로 그 저장소를
    말한다(그물이 「어느 행인가」를 이 속성으로 가른다). 같은 저장소의 다른 행(배포 행)은 `role` 이 `data-role` 을 더해
    push 행 앵커(`data-repo="…">`)와 갈린다."""
    attr = (f' data-repo="{ui.esc(repo)}"' if repo else "") + (f' data-role="{ui.esc(role)}"' if role else "")
    return (f'<div class="mq-srow"{attr}><span class="mq-sl">{text}</span>'
            f'<span class="mq-sr">{side}</span></div>')


# ── 배포 표(이슈 #2298) ────────────────────────────────────────────────────
#
# 머지됨 알약과 sha 만으로는 「그 머지가 상주 사본에 놓였나」를 몰랐다. 판정은 `deploymark`(배포가 남긴 표 +
# 조상 관계)가 하고 여기는 그리기만 한다 — 머지 카드 알약, 상태 카드 행, 머리 부제 셋. 배포하는 저장소
# (`merge_worker.deploy_spec`)만 대상이다 — EdgeSquare 는 배포가 아니라 push·슬롯이 있다.
#
# 상태 행의 「큐 N 까지」·「배포 전 k건」은 그리는 카드만 재면 「전부 보기」 여부와 다른 저장소 카드 수에 따라 흔들린다
# (종결 카드는 `CLOSED_SHOWN` 장뿐이다) — 그래서 그리는 카드에 그 저장소의 최근 머지 `DEPLOY_PROBE` 건을 더해 잰다.
# 배포 전 머지는 늘 가장 최근 쪽이라 그 안에 든다(머지 워커가 머지마다 배포를 치므로 보통 0~1건이다).
DEPLOY_PROBE = 30
DEPLOY_NONE_TEXT = "배포 기록 없음 — 다음 배포부터 보인다"
# 표는 있는데 판정을 못 했다(표 sha 가 이 저장소에 없다·git 시한 초과 등) — 「기록 없음」이라 하면 거짓이다. 실패는
# 기억하지 않으므로(`deploymark.deployed_split`) 한때의 실패는 다음 갱신에 풀린다.
DEPLOY_ERR_TEXT = "배포 표를 못 쟀다 — 다음 갱신에 다시 잰다"


def _deploy_repos():
    return [k for k, spec in config.MERGE_REPOS.items() if merge_worker.deploy_spec(spec)]


def deploy_marks(rows, shown):
    """{저장소: 판정} — 배포하는 저장소마다. 판정 칸: `mark`(배포 표, 표가 없거나 못 쟀으면 None) · `err`(표는 있는데
    판정을 못 했다) · `state`({요청 id:
    "ok"|"pre"} — 판정한 머지 행만) · `top`(배포된 머지 가운데 큐 번호가 가장 큰 행, 없으면 None) · `pre`(배포 전 머지
    수). 저장소에 없는 sha 의 행은 `state` 에 안 든다(알약 없음). git 은 저장소마다 한 번이고 `deploymark` 가 기억한다."""
    keys = _deploy_repos()
    if not keys:
        return {}
    mark = deploymark.read()
    shown_ids = {int(r["id"]) for r in shown}
    out = {}
    for key in keys:
        info = {"mark": None, "err": False, "state": {}, "top": None, "pre": 0}
        out[key] = info
        if mark is None:
            continue
        mine = [r for r in rows if _repo_of(r) == key and links.merge_sha_of(r)]
        cand = [r for i, r in enumerate(mine) if i < DEPLOY_PROBE or int(r["id"]) in shown_ids]
        split = deploymark.deployed_split((config.merge_repo(key) or {}).get("path", ""), mark["sha"],
                                          [links.merge_sha_of(r) for r in cand])
        if split is None:
            info["err"] = True
            continue
        dep, pre = split
        info["mark"] = mark
        for r in cand:
            sha = links.merge_sha_of(r)
            if sha in dep:
                info["state"][int(r["id"])] = "ok"
            elif sha in pre:
                info["state"][int(r["id"])] = "pre"
        ok_rows = [r for r in cand if info["state"].get(int(r["id"])) == "ok"]
        info["top"] = max(ok_rows, key=lambda r: int(r["id"])) if ok_rows else None
        info["pre"] = sum(1 for v in info["state"].values() if v == "pre")
    return out


def _deploy_pill(state):
    if state == "ok":
        return ui.pill("ok", "배포됨", "check_circle")
    if state == "pre":
        return ui.pill("warn", "배포 전", "hourglass_top")
    return ""


def _deploy_when(at):
    """표의 ISO 시각 → `12-03 14:20`(로컬). 못 읽으면 빈 글 — 시각 없이도 행은 선다."""
    try:
        dt = _dt.datetime.fromisoformat(at)
    except (TypeError, ValueError):
        return ""
    if dt.tzinfo is not None:
        dt = dt.astimezone()
    return dt.strftime("%m-%d %H:%M")


def _deploy_row(key, info):
    """상태 카드의 배포 행 — 「claude-home 배포 — 큐 N(#이슈) 까지 · 12-03 14:20」 · 알약(최신 / 배포 전 k건). 손 배포 명령은
    툴팁이다(머지 워커가 머지 뒤 자동으로 치고, 실패하면 사람이 친다)."""
    spec = config.merge_repo(key) or {}
    dep = merge_worker.deploy_spec(spec) or {}
    # 저장소 절대 경로는 안 싣는다 — 머신마다 다른 글자라 화면 골든이 흔들리고, 사람은 메인 체크아웃 자리를 안다
    where = f"메인 체크아웃의 {dep['cwd']} 에서 " if dep.get("cwd") else "메인 체크아웃에서 "
    tip = (f"손 배포: {where}{' '.join(dep.get('cmd') or ())} — 머지 워커가 머지 뒤 자동으로 치고, "
           "실패 알림이 오면 사람이 친다")
    label = _repo_label(key)
    mark = info["mark"]
    if mark is None:
        why = DEPLOY_ERR_TEXT if info.get("err") else DEPLOY_NONE_TEXT
        return _srow(f'<span{ui.tip(tip)}><b>{ui.esc(label)} 배포</b> · {ui.esc(why)}</span>', "",
                     repo=key, role="deploy")
    parts = []
    top = info["top"]
    if top is not None:
        parts.append(f'큐 {int(top["id"])}(<a href="{ui.base()}/issues/{int(top["issue_id"])}">'
                     f'#{int(top["issue_id"])}</a>) 까지')
    when = _deploy_when(mark["at"])
    if when:
        parts.append(ui.esc(when))
    if mark["dirty"]:
        parts.append("커밋 안 된 변경 포함")
    pill = (ui.pill("ok", "최신", "check_circle") if not info["pre"]
            else ui.pill("warn", f"배포 전 {info['pre']}건", "hourglass_top"))
    return _srow(f'<span{ui.tip(tip)}><b>{ui.esc(label)} 배포</b>'
                 + (" — " + " · ".join(parts) if parts else "") + "</span>", pill, repo=key, role="deploy")


def _deploy_subtitle(marks):
    """머리 부제에 붙일 조각 — ` · claude-home 배포 큐 N 까지`(+ ` · 배포 전 k건`). 표가 없으면 빈 글."""
    out = ""
    for key, info in marks.items():
        if info["mark"] is None:
            continue
        label = _repo_label(key)
        if info["top"] is not None:
            out += f' · {label} 배포 큐 {int(info["top"]["id"])} 까지'
            if info["pre"]:
                out += f' · 배포 전 {info["pre"]}건'
        elif info["pre"]:
            out += f' · {label} 배포 전 {info["pre"]}건'
    return out


def _auto_card(token, auto, halted_labels=()):
    """자동/승인 모드 토글 행 — 폰에서 첫눈에 "지금 자동인가"를 답해야 하는
    행이라 상태 카드 맨 위에 둔다.

    `halted_labels`(정지한 저장소 이름들)를 받는 이유: 모드와 무관하게 **정지
    중엔 그 저장소는 아무것도 안 민다**. "등록되면 큐가 순서대로 민다" 를
    그대로 두면 배너 바로 아래에서 배너를 반박한다 — 같은 화면이 두 말을 하면
    사람은 가까운 쪽(=버튼 옆 문구)을 믿는다.

    정지가 저장소별이 된 뒤로는 **어느 저장소가 섰는지까지 적는다**(#170) —
    이름 없이 "정지 상태라 안 민다" 만 남기면 claude-home 정지가 EdgeSquare
    까지 세운 것처럼 읽힌다. 그건 이 판이 일부러 안 만든 결합이다."""
    if halted_labels:
        stopped = " · ".join(halted_labels)
        label = (f"자동 처리 켜짐 — 다만 {stopped} 는 정지 상태라 안 민다"
                 if auto else
                 f"승인 대기 — 다만 {stopped} 는 정지 상태라 승인해도 안 민다")
    else:
        label = ("자동 처리 켜짐 — 등록되면 큐가 순서대로 민다" if auto else
                 "승인 대기 — 사람이 승인해야 큐가 민다")
    btn = "승인 대기로" if auto else "자동 처리로"
    tip = ("등록이 곧 승인이던 것을 사람 승인으로 바꾼다" if auto else
           "등록되면 큐가 순서대로 민다 — 사람 승인 없이")
    side = (ui.pill("ok" if auto else "warn", "자동" if auto else "승인")
            + f'<form action="{ui.base()}/merge/auto" method="post">'
            + ui.hidden("token", token)
            + ui.hidden("to", "0" if auto else "1")
            + f'<button type="submit" class="btn ghost sm"{ui.tip(tip)}>{btn}</button>'
            '</form>')
    return _srow(f'<b>머지 큐</b> {ui.esc(label)}', side)


def _halt_card(token, repo, halted):
    """정지 배너 — **크게 말한다**. 저장소 하나당 한 장이다.

    잊힌 정지는 "아무 일도 안 하는 큐" 라 조용한 실패의 전형이다. 그래서
    ① 목록보다 위 ② 실패 상자(`ui.alert`) ③ 무엇이 세웠는지(브랜치·사유·
    시각) ④ 해제 버튼을 한자리에 둔다. 등록한 세션은 "곧 처리한다" 는 답을
    받고 손을 뗀 상태라, 이 화면이 말하지 않으면 아무도 모른다.

    배너도 버튼도 **그 저장소 것이다**(#170) — 버튼 하나가 전부를 풀면 사람이
    원인을 본 적도 없는 저장소의 게이트 red 까지 같이 지운다. 그래서 해제
    경로에 `?repo=` 를 실어 보낸다."""
    label = _repo_label(repo)
    return (ui.alert(f"{label} 머지 큐가 정지했다 — 아무것도 안 밀고 있다",
                     halted,
                     "게이트 red 는 base 조합 자체가 의심스럽다는 신호라 "
                     "큐를 세운다. 원인을 확인한 뒤 해제해야 다시 돈다")
            + '<div class="card">'
              f'<form action="{ui.base()}/merge/resume?repo={ui.esc(repo)}" method="post" '
              'style="margin:0" class="btns end">'
            + ui.hidden("token", token)
            + f'<button type="submit" class="btn sm">{ui.icon("play_circle")} '
              f'{ui.esc(label)} 정지 해제 — 큐 다시 돌리기</button>'
              '</form></div>')


# ── 「지금 push」(이슈 #240 B · 저장소 축 #477 6항) ──────────────────────
#
# **push 성질은 저장소가 정한다** — `config.MERGE_REPOS[*]["push"]` 의 축이다:
#   ① `how`    "batch"  = 배치 잡을 수동으로 당긴다(콘솔은 git 을 안 친다)
#              "direct" = 콘솔이 직접 `git push origin <base>` 를 친다
#   ② `window` 근무 창(`push_window`) 판정을 볼 것인가
#   ③ `after_merge` 머지 뒤 워커가 곧장 밀 것인가(이슈 #777, direct 에서만
#              효력 — `merge_worker.after_merge_push`). 화면 카드는 이 축을
#              안 본다: 자동 push 가 실패했거나 머지 없이 쌓인 커밋이 있으면
#              카드에 대기 건수가 그대로 뜨고 버튼이 그 길이다.
# 성질이 없는 저장소는 카드도 안 그리고 `handle_push` 도 거절한다(fail-closed).
#
# **edge = batch · 창 봄.** 배치 잡 `edge-push`(게이트 빌드 약 20분 뒤 push 하는
# Claude 세션)가 제 스케줄대로 민다(시각의 정본은 /batch — 여기 적으면 낡는다,
# #760 G3-5). 「지금 push」는 그 잡을 **수동으로 당기는
# 것**이지 콘솔이 `git push` 를 치는 길이 아니다. 근무외·휴일은 막지 않고
# **경고 + 강행**이다(사용자 결정 2026-09-02). 강행은 프롬프트 첫 줄
# (`batch._force_push_prefix_line`)로 payload 1항(휴일 가드)을 넘긴다 — 근무외
# push 를 막던 `push-time-gate` 훅은 2026-09-08 에 해제돼 이 경고가 사람이 보는
# 마지막 자리다(`push-time-gate.py` 파일은 근무 창 상수의 정본으로 남아 있다 —
# `_work_hours`).
#
# **claude = direct · 창 안 봄.** 예전 이 자리의 "콘솔이 `git push` 를 치는 길이
# 아니다" 는 이제 edge 에만 참이다 — claude-home 은 콘솔이 직접 민다(이슈 #477
# 6항, 사용자 결정 2026-09-12). 개인 GitHub 저장소라 20분 게이트 빌드도 팀
# Discord webhook 도 없어 창 판정의 전제("push 횟수가 팀 채널 소음이다")가 통째로
# 없다 — 확인은 한 단이고 강행 체크박스가 없다. **실패는 봉합하지 않는다**:
# non-fast-forward 여도 pull·merge·force 를 콘솔이 치지 않고 git 이 뱉은 말을
# 그대로 화면에 올린다(auto-sync 훅이 수시로 커밋하는 저장소라, 조용한 자동
# 병합은 사람이 못 본 충돌 해결을 만든다).
PUSH_REPO = config.MERGE_REPO_DEFAULT
PUSH_HISTORY_MARK = "[수동·머지큐] "
PUSH_TIME_GATE = os.path.join(config.CLAUDE_HOME_PATH, "tools", "holidays",
                              "push-time-gate.py")
HOLIDAY_GUARD = os.path.join(config.CLAUDE_HOME_PATH, "tools", "holidays",
                             "holiday_guard.py")


def _work_hours():
    """(시작시, 끝시) — 근무 창의 정본은 `push-time-gate.py` 의
    `WORK_START_HOUR`/`WORK_END_HOUR` 다. **그 파일은 2026-09-08 부로 훅이
    아니라 상수 SOT 로만 산다** — 훅 등록이 없다고 지우면 이 창이 8·19 폴백으로
    조용히 굳는다. 숫자를 복제하지 않고 그 파일에서
    읽되 **import 는 안 한다**: 그 스크립트는 import 시점에 `TZ` 를 바꾸고
    `tzset()` 을 부른다(콘솔 프로세스 전역이 바뀐다). AST 로 상수만 뽑고,
    파일이 없거나 형식이 바뀌면 8·19 로 되돌아간다(정합은 테스트가 잰다)."""
    start, end = 8, 19
    try:
        tree = ast.parse(open(PUSH_TIME_GATE, encoding="utf-8").read())
        found = {}
        for node in tree.body:
            if (isinstance(node, ast.Assign) and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, int)):
                found[node.targets[0].id] = node.value.value
        start = found.get("WORK_START_HOUR", start)
        end = found.get("WORK_END_HOUR", end)
    except (OSError, SyntaxError, ValueError):
        pass
    return start, end


WORK_START_HOUR, WORK_END_HOUR = _work_hours()


def _holiday_rc():
    """`holiday_guard.py` 의 종료코드(0=평일, 1=주말·공휴일). 실패는 예외 —
    호출자가 "판정 못 함" 으로 가른다. 테스트는 이 함수를 막는다."""
    p = subprocess.run([sys.executable, HOLIDAY_GUARD], capture_output=True,
                       text=True, timeout=20)
    return p.returncode


def push_window(now=None):
    """(창 안인가, 사유). 순수 판정 — 평일 `WORK_START_HOUR`~`WORK_END_HOUR`
    면 `(True, "")`. 창 밖 사유는 "근무외 19:00~08:00"·"주말"·"공휴일" 셋.
    공휴일은 `holiday_guard.py` 의 rc 로 보되(**오늘** 기준 — 그 스크립트가
    날짜 인자를 안 받는다) subprocess 실패는 평일로 간주하고 사유에 "휴일
    판정 실패" 를 남긴다(창 안 + 빈 사유가 아니라 창 안 + 사유 — 화면이
    "확인 못 했다" 를 말할 수 있어야 한다)."""
    if now is None:
        now = _dt.datetime.now()
    elif isinstance(now, str):
        now = _dt.datetime.fromisoformat(now[:19])
    if now.weekday() >= 5:
        return False, "주말"
    if now.hour < WORK_START_HOUR or now.hour >= WORK_END_HOUR:
        return False, f"근무외 {WORK_END_HOUR:02d}:00~{WORK_START_HOUR:02d}:00"
    try:
        rc = _holiday_rc()
    except Exception as e:                                  # noqa: BLE001
        return True, f"휴일 판정 실패({e.__class__.__name__}) — 평일로 간주"
    # **rc 1 만 휴일이다.** rc 2 는 스크립트 없음(인터프리터가 파일을 못 열면
    # 2)·인자 오류라 "판정 못 함" 갈래다 — `!= 0` 으로 접으면 스크립트가
    # 사라진 날부터 매일이 공휴일이 된다(독립 리뷰 Minor 6).
    if rc == 1:
        return False, "공휴일"
    if rc != 0:
        return True, f"휴일 판정 실패(rc={rc}) — 평일로 간주"
    return True, ""


def _git(path, *args, timeout=60):
    """(rc, stdout) — 테스트는 이 함수를 막는다(실 저장소를 안 탄다).

    `errors="replace"` 는 `gitlog._run` 과 같은 방어다(독립 리뷰 Minor). git 의
    stderr 는 커밋 제목·브랜치명·원격 서버가 보낸 바이트를 그대로 싣는데,
    `text=True` 기본 디코드는 UTF-8 이 아닌 바이트에 `UnicodeDecodeError` 를
    던진다 — 그러면 push 결과 화면이 사유 대신 트레이스백으로 바뀐다.
    오늘 상주 콘솔은 `LANG=C.UTF-8` 이라 도달하지 않지만, 방어를 형제 함수와
    갈라 둘 이유가 없다."""
    p = subprocess.run(["git", "-C", path, *args], capture_output=True,
                       text=True, encoding="utf-8", errors="replace",
                       timeout=timeout)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def push_spec(repo):
    """저장소의 push 성질(`config.MERGE_REPOS[*]["push"]`) 또는 **None**.

    None 은 "이 저장소는 화면에서 push 하지 않는다" 이고 fail-closed 다 —
    `config.merge_repo` 가 모르는 키에 None 을 내는 것과 같은 계약이고 같은
    근거다(눕혀서 기본값으로 밀면 오타 하나가 남의 저장소를 민다)."""
    spec = config.merge_repo(repo)
    return (spec or {}).get("push") or None


def push_repos():
    """push 카드를 그릴 저장소 키 — **레지스트리 순서 그대로**(edge 가 먼저).

    큐의 행에서 모으지 않는다: 지금 대기 행이 하나도 없는 저장소에도 밀
    커밋은 쌓여 있다(`render_page` 의 정지 배너가 행이 아니라 레지스트리를
    훑는 것과 같은 근거)."""
    return [k for k in config.MERGE_REPOS if push_spec(k)]


def push_pending(repo=PUSH_REPO):
    """(대기 커밋 수, 오류) — `origin/<base>..<base>` 의 커밋 수.

    fetch 부터 한다(원격이 앞서 있으면 옛 기준으로 세어 없는 대기를 만든다).
    fetch·rev-list 실패는 **fail-open** 이다: 수는 None, 오류 문자열을 실어
    화면이 "확인 못 함" 을 말하고 버튼은 남긴다 — 네트워크 한 번 끊겼다고
    사람이 당기려는 push 를 막는 쪽이 더 비싸다(세션이 2항에서 다시 센다)."""
    spec = config.merge_repo(repo)
    if spec is None:
        return None, f"모르는 저장소: {repo}"
    path, base = spec["path"], spec["base"]
    try:
        # 받기 번호·상태·결과는 `fetchstate` 가 센다(이슈 #1374 C28) — 명령은 그대로 `_git` 이 친다
        rc, out = fetchstate.fetch(repo, path, _git)
        if rc != 0:
            return None, f"fetch 실패: {out.strip()[:120]}"
        rc, out = _git(path, "rev-list", "--count", f"origin/{base}..{base}",
                       timeout=30)
        if rc != 0:
            return None, f"rev-list 실패: {out.strip()[:120]}"
        return int(out.strip().splitlines()[-1]), ""
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        return None, f"{e.__class__.__name__}: {e}"[:160]


PUSH_PENDING_TTL = 60


def push_pending_cached(repo=PUSH_REPO):
    """`render_page` 용 — `push_pending` 을 `cache.cached` 60초 SWR 로 감싼다.

    `/merge` GET 마다 `git fetch origin`(timeout 60초) + `holiday_guard.py`
    subprocess 를 치면 화면 한 장이 네트워크 왕복을 진다(독립 리뷰 Important
    4). 화면은 마지막 값을 내고 1분에 한 번만 다시 센다(만료 방문은 스테일을
    즉시 내고 백그라운드 갱신). 실패 결과(None, 사유)도 값으로 60초 든다 —
    끊긴 원격을 GET 마다 60초씩 기다리는 쪽이 더 비싸다. 확인 단계
    (`handle_push`)는 캐시 없이 `push_pending` 을 직접 센다 — 사람이 "지금
    값" 을 보고 누르는 자리다."""
    try:
        rows, _age, _err, _ref = cache.cached(
            f"merge-push-pending-{repo}", lambda: list(push_pending(repo)),
            ttl=PUSH_PENDING_TTL)
        n, err = rows
        return (None if n is None else int(n)), (err or "")
    except Exception as e:                                  # noqa: BLE001
        return None, f"{e.__class__.__name__}: {e}"[:160]


def push_pending_peek(repo=PUSH_REPO):
    """지금 화면(이슈 #1214) 용 — `push_pending_cached` 와 같은 캐시 키를 **기다리지 않고** 읽는다.

    캐시가 아예 없으면(첫 기동·만료 뒤 지움) `cache.cached_nowait` 가 백그라운드 수집을 걸고 `(None, "")` —
    「push 확인 중」. 첫 화면이 `git fetch`(최대 60초)를 물면 안 된다. 절대 동기 `git fetch` 를 부르지 않는다."""
    try:
        got = cache.cached_nowait(f"merge-push-pending-{repo}", lambda: list(push_pending(repo)),
                                  ttl=PUSH_PENDING_TTL)
        if got is None:
            return None, ""
        n, err = got[0]
        return (None if n is None else int(n)), (err or "")
    except Exception as e:                                  # noqa: BLE001
        return None, f"{e.__class__.__name__}: {e}"[:160]


# 직접 push 의 timeout(초). 정상 push 에 필요한 시간이 아니라 **끊긴 원격에
# 상주 프로세스가 매달리지 않게** 하는 상한이다 — 콘솔은 ThreadingHTTPServer
# 라 매달린 요청 하나가 그 스레드를 통째로 문다. `push_pending` 의 fetch
# 상한(`_git` 기본 60초)보다 넉넉히 잡는 이유는 push 가 객체를 올리는 쪽이라
# 같은 링크에서도 더 오래 걸리기 때문이다.
PUSH_DIRECT_TIMEOUT = 120


def push_direct(repo):
    """(성공했나, 화면에 낼 git 출력) — `git -C <path> push origin <base>`.

    **화면에서 `git push` 를 치는 자리다**(이 절 머리의 저장소 축 설명 —
    `how="direct"`). 머지 뒤 자동 push 는 워커의 `merge_worker.run_push`(이슈
    #777)가 같은 명령·같은 계약으로 따로 친다 — 이 함수를 못 부르는 이유는
    이 모듈이 `merge_worker` 를 import 하기 때문이다(순환). 둘 중 하나의 계약을
    바꾸면 다른 쪽도 같이 바꿔라(저장소 spec 은 둘 다 `fresh=True` — 등록 저장소면 치기 직전에
    base 의 선언을 다시 잰다). 실패를 자동으로 봉합하지 않는다: non-fast-forward 여도
    pull·merge·force 를 치지 않고 git 이 뱉은 말을 그대로 올린다. 출력은
    **꼬리**를 자른다 — 실패 사유는 마지막 줄에 오고, 머리를 남기면 진척
    표시만 보이고 정작 사유가 잘린다."""
    spec = config.merge_repo(repo, fresh=True)
    if spec is None:
        return False, f"모르는 저장소: {repo}"
    try:
        rc, out = _git(spec["path"], "push", "origin", spec["base"],
                       timeout=PUSH_DIRECT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{e.__class__.__name__}: {e}"[:600]
    text = (out or "").strip()
    if not text:
        # git 은 이미 최신이면 "Everything up-to-date" 를 내지만, 빈 출력도
        # 성공일 수 있다 — 빈 칸을 그대로 화면에 올리면 "됐다는 건가" 가 된다.
        text = "출력 없음" if rc == 0 else f"rc={rc} · 출력 없음"
    return rc == 0, text[-600:]


def running_push_session(jid):
    """진행 중인 배치 push 세션의 bg id — 없으면 "". 판정의 정본은 `batch.running_push_session` 이다(이슈
    #2059 — 발사 게이트 `push_session_idle` 이 같은 판정으로 세 입구를 접는다). 여기는 카드가 버튼을 감추는
    표시에만 쓴다. 이름을 남긴 까닭: 카드 시험이 이 자리를 대역으로 바꾼다."""
    return batch.running_push_session(jid)


def _push_card(token, repo, pending, err, window, running):
    """저장소 하나의 「지금 push」 행 — 상태 카드에서 자동 처리 행 아래 저장소마다 한 줄(이슈 #1139 마크 3).

    **제목에 저장소 이름을 박는다**(#477 6항): 카드가 「지금 push」라고만 말하던
    동안 사용자가 주말 경고를 보고 claude-home push 까지 막힌 줄 알았다. 카드가
    하나뿐일 땐 제목이 화면 전체를 가리켰지만, 둘이 되면 같은 제목이 곧 오독이다.

    `pending` 은 대기 커밋 수(None = 확인 못 함, `err` 가 사유), `window` 는
    `push_window()` 의 (ok, 사유) — **창을 안 보는 저장소엔 호출부가 (True, "")
    를 준다**, `running` 은 진행 중 세션의 bg id(빈 문자열이면 없음).

    버튼을 **안 그리는 두 경우**: 대기 0건과 진행 중 세션이 있을 때(둘이 같은
    커밋을 밀려 든다 — 대신 `/batch` 링크). 확인 못 함(None)은 그린다 —
    fail-open. 진행 중 판정은 배치 갈래에만 있다(직접 push 는 세션을 안 띄운다).
    """
    spec = push_spec(repo) or {}
    direct = spec.get("how") == "direct"
    label = _repo_label(repo)
    ok, reason = window
    if not spec.get("window"):
        # 창을 안 보는 저장소에 「근무 창 안/밖」 알약을 달면, 안 보는 판정을
        # 화면이 말하는 꼴이라 그게 곧 이 판이 고치려던 오독이다. 글자는
        # **알약이 선 축이 아니라 실제 발사 방식**을 말한다 — 두 축은 따로
        # 움직이므로(batch + 창 안 봄도 가능) `how` 를 보고 고른다.
        pill = ui.pill("idle",
                       "콘솔이 직접 push" if direct else "근무 창 판정 없음",
                       "upload")
    elif ok:
        pill = ui.pill("ok", "근무 창 안" + (f" · {reason}" if reason else ""),
                       "schedule")
    else:
        pill = ui.pill("warn", f"창 밖 — {reason}", "schedule")
    if pending is None:
        count = f"대기 커밋 확인 못 함 — {err}" if err else "대기 커밋 확인 못 함"
    else:
        count = f"대기 커밋 {pending}건"
    title = f"{label} push"
    count_tip = ""
    if running:
        # `/sessions` 는 이슈 #354 에서 302 로 접혔다(그때 목적지는 판정,
        # 판정이 접힌 뒤로는 `/issues`) — "세션 화면" 이라 말하면서 이슈
        # 목록에 떨구는 꼴이다. 이 push 세션의 진행이 실제로 보이는
        # 자리는 그 잡의 이력 행이 사는
        # `/batch` 다(코드리뷰 라운드 2, Important-2 — 리다이렉트를 안
        # 태우는 것은 `/pending` 이 세운 관례).
        note = (f' · <span class="mq-sn"{ui.tip("끝나기 전엔 또 띄우지 않는다")}>'
                f'{ui.esc(spec.get("job") or "push")} 세션 <code>{ui.esc(running)}</code> 진행 중</span>'
                f' · <a href="{ui.base()}/batch">배치 이력</a>')
        btn = ""
    elif pending == 0:
        why = ("밀 커밋이 없다 — " + ("누를 것이 없다." if direct else
                                    "게이트 빌드(약 20분)를 빈손으로 태우지 않는다."))
        # 「대기 커밋 0건」이 이미 말한다 — 왜 단추가 없는지는 그 글의 툴팁이다
        count_tip = why
        note, btn = "", ""
    else:
        tip = ("콘솔이 직접 민다 — 확인 한 번" if direct
               else "배치 push 세션을 당긴다 — 확인 화면에서 근무 창을 본다")
        # `repo` 를 hidden 으로 싣는다 — 라우트는 컬렉션 경로 하나(`/merge/push`)
        # 그대로고 대상은 폼이 말한다. 이 입력이 곧 행별 앵커라 그물도 이걸로
        # "어느 행에 버튼이 섰나" 를 잰다.
        note = ""
        btn = (f'<form action="{ui.base()}/merge/push" method="post">'
               + ui.hidden("token", token) + ui.hidden("repo", repo)
               + f'<button type="submit" class="btn ghost sm"{ui.tip(tip)}>{ui.icon("upload")} '
                 '지금 push</button></form>')
    return _srow(f'<b>{ui.esc(title)}</b> · <span{ui.tip(count_tip)}>{ui.esc(count)}</span>{note}',
                 pill + btn, repo=repo)


def _pushed_banner(bg=""):
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("upload")} 지금 push 세션을 '
            '띄웠다 — 게이트 빌드 뒤 push 한다(약 20분)</span>'
            + ui.pill("ok", "발사됨") + '</div><p class="meta">발사는 '
            f'<a href="{ui.base()}/batch">배치</a> 이력에 <code>[수동·머지큐]</code> 로 '
            '남는다 — 그 표시는 띄웠다는 뜻뿐이고, push 됐는지는 origin 에, 안 했다면 그 까닭은 '
            '세션의 마지막 보고에 있다.</p></div>')


def _push_raced_banner():
    return ('<div class="card"><div class="card-head">'
            '<span class="card-title">다른 발사기가 이 슬롯을 방금 먼저 '
            '처리했다 — 아무것도 안 띄웠다</span>' + ui.pill("warn", "선점")
            + '</div><p class="meta">마침 배치 시각과 겹쳤거나 edge-push 세션이 '
              '이미 진행 중이다. 다시 누르지 마라 — '
              f'<a href="{ui.base()}/batch">배치</a> 이력에서 이미 뜬 세션을 보라.</p>'
              '</div>')


# flaky 누적 표의 행 상한(이슈 #1322) — 많은 순이라 잘린 것은 덜 흔들린 테스트다.
FLAKY_SHOWN = 20
# 한 줄에 싣는 큐 번호 상한 — 최근 것부터. 넘치면 「외 N」 으로 센다(자주 흔들린 테스트 한 줄이 칸을 덮지 않게).
FLAKY_IDS_SHOWN = 8


def flaky_rows(conn, now=None):
    """`/merge` 「flaky 누적」 표의 재료 — 최근 `merge_worker.FLAKY_WINDOW_DAYS` 일, 많은 순. 표가 없거나 못 읽으면
    빈 목록이다(이 표가 머지 큐 화면을 세우면 안 된다)."""
    try:
        return tracker.merge_flaky_since(conn, merge_worker._flaky_since(now))
    except sqlite3.Error:
        return []


def _flaky_card(groups):
    """flaky 누적 카드(이슈 #1322) — 진 테스트를 한 번 더 돌려 넘긴 머지가 어느 테스트에서 몇 번이었나. 없으면
    빈 글이다(흔들림이 없는 날 빈 카드가 화면을 차지하지 않게). 큐 번호는 그 요청의 게이트 로그로, 문턱
    (`merge_worker.FLAKY_ISSUE_AT`)을 넘어 올린 이슈가 있으면 그 이슈로 간다."""
    if not groups:
        return ""
    trs = []
    for g in groups[:FLAKY_SHOWN]:
        ids = [int(i) for i in g["mr_ids"]]
        # 게이트 로그는 최신 500장만 남는다(`gatelog`) — 지워진 번호는 링크 없이 글자로 낸다(404 로 보내지 않는다).
        logs = ", ".join(f'<a href="{ui.base()}/merge/{i}/gate">{i}</a>' if gatelog.exists(i) else str(i)
                         for i in ids[:FLAKY_IDS_SHOWN])
        if len(ids) > FLAKY_IDS_SHOWN:
            logs += f" 외 {len(ids) - FLAKY_IDS_SHOWN}"
        issue = (f'<a href="{ui.base()}/issues/{int(g["issue_id"])}">#{int(g["issue_id"])}</a>'
                 if g.get("issue_id") else "")
        trs.append(f'<tr><td><code>{ui.esc(g["test"])}</code></td><td>{ui.esc(g["lanes"])}</td>'
                   f'<td>{ui.esc(_repo_label(g["repo"]))}</td><td>{int(g["n"])}</td>'
                   f'<td>{ui.ts(g["last"])}</td><td>{logs}</td><td>{issue}</td></tr>')
    more = len(groups) - FLAKY_SHOWN
    tail = f'<p class="meta">{more}건 더 있다 — 많은 순 {FLAKY_SHOWN}건만 보인다.</p>' if more > 0 else ""
    return ('<div class="card"><div class="card-head"><span class="card-title">'
            f'{ui.icon("refresh")} flaky 누적(최근 {merge_worker.FLAKY_WINDOW_DAYS}일)</span></div>'
            '<p class="meta">게이트가 진 테스트를 한 번 더 돌려 넘긴 머지다. 한 테스트가 '
            f'{merge_worker.FLAKY_ISSUE_AT}번에 닿으면 이슈를 하나 올린다.</p>'
            '<div class="tablewrap"><table class="csv"><tr><th>테스트</th><th>레인</th><th>저장소</th>'
            '<th>횟수</th><th>마지막</th><th>큐 번호</th><th>이슈</th></tr>'
            + "".join(trs) + '</table></div>' + tail + '</div>')


# 종결 카드 기본 노출 수(이슈 #240 E3-15). 스윕 실측 — 이력 167장을 전부
# 그려 대기·진행 0건인 화면이 폰 32,975px 이었다. 활성(대기·승인·진행·미해소
# 실패)은 **전부**, 종결(머지됨·취소·해소된 실패)만 최근 N 건이다.
CLOSED_SHOWN = 15


def is_closed(r, superseded):
    """종결 판정 한 곳 — 화면 묶음(`_split_rows`)과 API 의 `closed` 칸이 같이 쓴다."""
    return r["state"] in ("merged", "canceled") or bool(superseded(r))


def _split_rows(rows, superseded):
    """(활성, 종결) — 순서는 `merge_reqs` 그대로(id 내림차순)."""
    act, closed = [], []
    for r in rows:
        if is_closed(r, superseded):
            closed.append(r)
        else:
            act.append(r)
    return act, closed


def superseded_fn(rows):
    """해소 판정(이슈 #189 7항) — 같은 (저장소·브랜치·base) 의 더 늦은 요청이
    merged 면 그보다 앞의 failed 는 해소된 과거다. id 로 선후를 가른다
    (등록 순 단조 증가 — created 문자열 비교보다 흔들릴 자리가 없다).

    화면(`render_page`)과 조회 API(`handle_api_list`, 이슈 #362)가 이 함수
    하나를 같이 쓴다 — 둘이 따로 세면 화면은 「종결」인데 CLI 는 「실패」라고
    말하는 갈림이 생긴다. **전체 행으로 만들어라** — 필터한 행으로 만들면
    걸러진 merged 행이 빠져 해소가 안 보인다.

    **저장소를 잘못 골라 실패한 행도 해소다**(이슈 #1760): 사유가 「브랜치가 없다」(`merge_worker.BRANCH_ABSENT_HEAD`)인
    실패는 같은 이름의 브랜치가 **다른 저장소**에서 더 늦게 머지됐으면 그 머지가 이 일을 끝낸 것이다(큐 1426→1427,
    1444→1446). (저장소·브랜치·base) 로만 묶으면 이 둘이 안 만나 재시도가 살아 있었고, 누르면 같은 「브랜치가 없다」로
    다시 떨어져 머지 실패 알림만 한 번 더 나갔다. 사유를 조건으로 거는 까닭: 같은 이름 브랜치가 두 저장소에 사는 일이
    있어(큐 729) 「브랜치가 있었는데 다른 이유로 실패한」 행까지 남의 머지로 지우면 안 된다."""
    merged_last = {}
    merged_by_branch = {}      # 브랜치 → {저장소: 마지막 merged id} — 저장소 오판별 해소용(이슈 #1760)
    for r in rows:
        if r["state"] == "merged":
            key = (_repo_of(r), r["branch"], r["base"])
            merged_last[key] = max(merged_last.get(key, 0), r["id"])
            per = merged_by_branch.setdefault(r["branch"], {})
            per[_repo_of(r)] = max(per.get(_repo_of(r), 0), r["id"])

    def _superseded(r):
        if r["state"] != "failed":
            return False
        if merged_last.get((_repo_of(r), r["branch"], r["base"]), 0) > r["id"]:
            return True
        if not (r.get("detail") or "").startswith(merge_worker.BRANCH_ABSENT_HEAD):
            return False
        return any(rid > r["id"] for repo, rid in merged_by_branch.get(r["branch"], {}).items()
                   if repo != _repo_of(r))
    return _superseded


# 「다음 할 일」의 머지 실패(이슈 #1327 결정 8) — 브랜치가 base 에 들었나를 잰 값의 기억. 화면이 열릴 때마다 실패
# 요청 수만큼 git 을 치지 않게 같은 (저장소, 브랜치, base, 요청) 는 이 시간 동안 다시 재지 않는다.
IN_BASE_TTL_S = 60
_IN_BASE_MEMO = {}


def branch_in_base(row):
    """요청 행의 브랜치 끝이 그 저장소 로컬 base 에 이미 들었나 — True·False, 못 재면 None.

    `git merge-base --is-ancestor <branch> <base>` 의 rc 0 이 「들었다」, 1 이 「안 들었다」다. 등록 밖 저장소·
    지워진 브랜치·git 오류는 None(모른다)이라 부르는 쪽은 「아직 안 든 실패」로 남긴다 — 모르는 것을 해소됐다고
    숨기면 사람이 다시 올려야 할 일이 사라진다."""
    key = (_repo_of(row), row.get("branch"), row.get("base"), row.get("id"))
    now = time.monotonic()
    hit = _IN_BASE_MEMO.get(key)
    if hit is not None and now - hit[0] < IN_BASE_TTL_S:
        return hit[1]
    spec = config.merge_repo(_repo_of(row))
    got = None
    if spec is not None and row.get("branch") and row.get("base"):
        try:
            rc, _out = _git(spec["path"], "merge-base", "--is-ancestor", row["branch"], row["base"], timeout=10)
            got = True if rc == 0 else False if rc == 1 else None
        except (OSError, subprocess.SubprocessError, ValueError):
            got = None
    if len(_IN_BASE_MEMO) > 256:
        _IN_BASE_MEMO.clear()
    _IN_BASE_MEMO[key] = (now, got)
    return got


def open_failures(rows, *, in_base=None):
    """사람이 다시 올려야 할 실패 요청 — 「다음 할 일」의 머지 실패 갈래(이슈 #1327 결정 8). 순서는 받은 그대로.

    `state='failed'` 이고 ① 같은 (저장소·브랜치·base) 의 **뒤** 요청이 하나도 없고(상태 무관 — 뒤 요청이 머지됐으면
    해소, 돌고 있으면 재시도가 같은 브랜치 요청을 하나 더 세운다, 취소됐어도 사람이 이미 다음 손을 썼다) ② 브랜치 끝이
    base 에 아직 안 든 것(`in_base`, 기본 `branch_in_base` — 이미 든 브랜치를 다시 밀면 빈 머지 커밋만 생긴다).
    `superseded_fn` 의 해소 규칙에 ②를 더한 꼴이다. **전체 행으로 불러라** — 뒤 요청을 보려면 걸러지지 않은 목록이
    필요하다."""
    in_base = in_base or branch_in_base
    last = {}
    for r in rows:
        k = (_repo_of(r), r.get("branch"), r.get("base"))
        last[k] = max(last.get(k, 0), int(r["id"]))
    out = []
    for r in rows:
        if r.get("state") != "failed":
            continue
        if last.get((_repo_of(r), r.get("branch"), r.get("base")), 0) > int(r["id"]):
            continue
        if in_base(r) is True:
            continue
        out.append(r)
    return out


def render_page(token, pushed=False, raced=False, show_all=False):
    if config.is_team():
        return _render_team_page(token)      # 두 칸(하위 설계 4 의 8.3) — 개인 화면은 아래 그대로다
    try:
        conn = tracker.connect()
        try:
            rows = tracker.merge_reqs(conn)
            auto = tracker.setting_get(conn, "merge.auto", "1") == "1"
            # **레지스트리 전체**를 훑는다 — 지금 목록에 행이 하나도 없는
            # 저장소가 정지해 있을 수 있고(마지막 행이 종결된 뒤 해제를 잊음),
            # 그 정지는 다음 등록을 조용히 세운다. 행에서만 키를 모으면 그
            # 배너가 아무 데도 안 뜬다.
            halts = _halts(conn)
            flaky = flaky_rows(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("머지 큐", ui.alert("조회 실패", str(e), ""),
                       active="/merge")
    stopped = " · ".join(_repo_label(k) for k in halts)
    # 「지금 push」 카드(이슈 #240 B2) — 자동 카드 아래에 **저장소마다 한
    # 장**(#477 6항). 조회 실패는 셋 다 버튼 유지 쪽으로 접는다(fail-open —
    # 헬퍼 docstring). **창을 안 보는 저장소엔 `push_window()` 를 아예 안
    # 부른다**: 그 저장소와 무관한 주말 경고가 뜨는 것이 이 판이 고치는
    # 오독이고, 덤으로 `holiday_guard.py` subprocess 도 한 번 덜 돈다.
    push_cards = []
    for key in push_repos():
        spec = push_spec(key)
        running = (running_push_session(batch.catalog_job_id(spec.get("job")))
                   if spec.get("how") == "batch" else "")
        push_cards.append(_push_card(
            token, key, *push_pending_cached(key),
            push_window() if spec.get("window") else (True, ""), running))
    _superseded = superseded_fn(rows)
    act, closed = _split_rows(rows, _superseded)
    hidden = 0 if show_all else max(0, len(closed) - CLOSED_SHOWN)
    shown = act + (closed if show_all else closed[:CLOSED_SHOWN])
    # 참조 확인은 **화면 한 장에 한 번**(이슈 #715) — 카드마다 물으면 큐가
    # 길수록 N+1 이다. 그리는 카드(`shown`)의 글만 본다.
    # 실패 행의 수리 상태와 맨 위 요약 카드도 같은 연결에서 한 번(이슈 #1217) — 요약을 못 그려도 화면은 산다.
    now = _dt.datetime.now().replace(microsecond=0)
    # 워커는 저장소마다라(이슈 #1538) 떠 있는지도 승인된 행이 있는 저장소마다 한 번 본다 — {저장소: 값}
    alive = {k: worker_alive(k) for k in dict.fromkeys(_repo_of(r) for r in rows if r["state"] == "approved")}
    repairs, summary = {}, ""
    try:
        conn = tracker.connect()
        try:
            known = tracker.known_refs(
                conn, *[t for r in shown
                        for t in (r["green"], r.get("detail") or "")])
            repairs = repair_map(conn, rows, now, _superseded)
            try:
                summary = queue_summary_html(conn, now, token=token, rows=rows, halts=halts,
                                             repairs=repairs, alive=alive)
            except Exception as e:                      # noqa: BLE001 — 요약 하나가 화면을 죽이면 안 된다
                summary = merge_band._slot("queue", merge_band.err_html(e), True, now)
        finally:
            conn.close()
    except sqlite3.Error as e:
        known = set()
        # 요약 자리는 남긴다 — 회색 「못 읽음」 띠가 서고 띠 스크립트가 4초마다 다시 받는다(자리째 사라지면 갱신도 멈춘다)
        summary = summary or merge_band._slot("queue", merge_band.err_html(e), True, now)
    # 보기 칩은 이슈 화면의 두 보기 몫이다(spec 1113 §4.6) — 머지 큐는 레일·subnav·서랍과 흐름의 머지 띠로 간다.
    # 요약 카드는 정지 배너 **아래**다 — 정지 갈래의 「위 배너에서 해제」가 그 배너를 가리킨다.
    # 배포 표(이슈 #2298) — 저장소마다 한 번 재고(같은 열쇠는 `deploymark` 가 기억한다) 카드 알약·상태 행·부제가 같이 쓴다.
    marks = deploy_marks(rows, shown)
    body = ("".join(_halt_card(token, k, v) for k, v in halts.items())
            + (_pushed_banner() if pushed else "")
            + (_push_raced_banner() if raced else "")
            + summary
            + _status_card([_auto_card(token, auto, [_repo_label(k) for k in halts])]
                           + push_cards + [_deploy_row(k, v) for k, v in marks.items()]))
    # 브랜치 맵도, 워크트리 허용목록도 **화면 한 장에 한 번**(이슈 #715) —
    # 행마다 물으면 행 수만큼 `git worktree list` 가 뜬다(리뷰 1차 실측:
    # 12행 `/merge?all=1` 이 허용목록만 24회였다). 맵은 그리는 행의 저장소마다
    # 한 번, 허용목록은 저장소 횡단이라 통째로 한 번이다.
    bmaps = {k: links.branch_map_for(k)
             for k in dict.fromkeys(_repo_of(r) for r in shown)}
    wts = links.worktree_index() if shown else {}
    # 대기 이유의 재료도 화면 한 장에 한 번 — 워커 프로세스 확인은 승인된 행이 있을 때만 /proc 을 훑는다(위에서 셌다)
    # 줄 안 차례(이슈 #2362)는 그리는 행이 아니라 전체 행으로 센다 — `GET /api/merge` 의 `lane_pos` 와 같은 셈이다
    lanepos = lane_positions(rows)
    cards = "".join(_req_card(token, r, halts.get(_repo_of(r), ""),
                              superseded=_superseded(r), known=known,
                              bmap=bmaps.get(_repo_of(r)), wts=wts,
                              wait=(wait_reason(r, rows, halts.get(_repo_of(r), ""), _alive_for(alive, _repo_of(r)),
                                                now, halts)
                                    if r["state"] == "approved" else None),
                              repair=repairs.get(int(r["id"])),
                              deployed=marks.get(_repo_of(r), {}).get("state", {}).get(int(r["id"])),
                              lane_pos=lanepos.get(int(r["id"])), now=now)
                    for r in shown)
    # 요청 카드는 자식 하나하나가 행인 목록이다(j/k, 이슈 #780 3k) — 빈 목록의
    # 안내 카드는 행이 아니라서 감싸지 않는다. display:contents 라 배치는 그대로다.
    body += ('<div data-rows style="display:contents">' + cards + '</div>'
             if cards else
             f'<div class="card">{ui.empty("머지 대기가 없다")}</div>')
    # 잘린 건수를 화면이 말한다 — 조용히 잘리면 "그 머지가 사라졌다" 로 읽힌다.
    if hidden:
        body += (f'<p class="meta"><a href="{ui.base()}/merge?all=1">'
                 f'종결 {hidden}건 더 — 전부 보기({len(rows)}건)</a></p>')
    elif show_all and len(closed) > CLOSED_SHOWN:
        body += f'<p class="meta"><a href="{ui.base()}/merge">최근만 보기</a></p>'
    body += _flaky_card(flaky)
    # 하단 도움말도 **시제**를 바꾼다 — 배너가 "안 밀고 있다" 인데 도움말이
    # "머지까지 한다" 면 화면이 두 말을 한다(최종 리뷰 Fix B 부속). 문장을
    # 덧대는 걸로는 부족하다: 현재형 단언이 그대로 남아 있으면 그게 곧
    # 반박이다.
    tail = (('하는 것이 평상시 흐름인데, <b>지금 ' + ui.esc(stopped)
             + ' 큐가 정지 상태라 그쪽은 멈춰 있다</b> — 위 배너의 해제 '
               '버튼을 눌러야 다시 돈다. ')
            if halts else
            '한다 — 사람은 승인·취소·재시도만 한다. ')
    # push 시각을 여기 박지 않는다(#760 G3-5) — 박아 둔 「09:00·18:00」 은
    # 배치 화면에서 스케줄이 바뀐 뒤에도 그대로라 틀린 시각을 말했고, 사람은
    # 그 글을 보고 「지금 push」(=팀 알림 1회 더)를 누를지 판단한다. 시각은
    # 스케줄 표에서 그때그때 읽는다 — 표를 아는 `batch` 가 답한다(이 모듈이
    # 표를 직접 읽으면 `tests/test_batch_eff_net.py` 의 「표를 아는 모듈은
    # 둘뿐」 그물이 깨진다). 답은 세 갈래다 — 켜진 스케줄이면 그 시각, 잡이나
    # 스케줄이 꺼졌으면 「안 돈다」(「제 스케줄대로」 라고 하면 사람은 기다리는데
    # 아무도 안 민다), 조회 실패(None)면 「못 읽었다」(모르는 것을 어느 쪽으로도
    # 단정하지 않는다). 「지금 push」는 꺼진 잡도 당긴다(`batch.run_one` 은 잡의
    # 켜짐을 안 본다).
    sched = batch.catalog_sched_text((push_spec(PUSH_REPO) or {}).get("job"))
    if sched:
        push = ('EdgeSquare push 는 배치 잡이 제 스케줄대로 밀고'
                f'({html.escape(sched)} — <a href="{ui.base()}/batch">배치 화면</a>이 정본), '
                '급하면 「지금 push」로 당긴다 — 팀 Discord 알림이 1회 더 간다. ')
    elif sched is None:
        push = (f'EdgeSquare push 스케줄을 지금 못 읽었다(<a href="{ui.base()}/batch">배치 '
                '화면</a>이 정본). 「지금 push」를 누르면 팀 Discord 알림이 1회 간다. ')
    else:
        push = ('EdgeSquare 자동 push 는 지금 안 돈다(잡이나 스케줄이 꺼졌다 — '
                f'<a href="{ui.base()}/batch">배치 화면</a>) — 밀 때는 「지금 push」이고, 누를 '
                '때마다 팀 Discord 알림이 1회 간다. ')
    body += ('<div class="card"><p class="meta">워크트리 세션이 '
             '<code>bin/merge-request</code> 로 등록하면 여기 쌓인다. 자동 '
             '처리가 켜져 있으면 등록이 곧 승인이고, 워커가 순서대로 '
             '<code>--no-ff</code> 머지까지 ' + tail + push
             + 'claude-home 은 개인 저장소라 콘솔이 그 카드에서 바로 민다(근무 '
               '창 없음).</p></div>')
    # 요약 카드 자리를 4초·30초마다 다시 받는 스크립트(이슈 #1217 마크 2) — 「지금」·흐름·이슈 상세와 같은 것. 카드들 뒤
    # 맨 끝에 둔다(카드 사이에 끼면 카드를 `<div class="card"` 로 자르는 그물들이 스크립트 글까지 카드로 읽는다).
    body += f"<script>{ui.MERGE_BAND_JS}</script>"
    waiting = sum(1 for r in rows if r["state"] == "waiting")
    approved = sum(1 for r in rows if r["state"] == "approved")
    running = sum(1 for r in rows if r["state"] == "running")
    # 큐잉(approved)도 세어야 한다 — 안 세면 워커를 기다리는 백로그가
    # 알약을 일일이 스크롤해 봐야만 보이는, 폰 한눈에 안 잡히는 사각이
    # 된다(독립 리뷰 round 1 Minor).
    subtitle = (f'{"자동" if auto else "승인"} 처리 · 승인 대기 {waiting}건 · '
               f'등록, 자동 차례 {approved}건 · 진행 중 {running}건' + _deploy_subtitle(marks))
    # 부제에도 박는다 — 배너를 스크롤로 지나쳐도 상태가 보인다. 어느 저장소가
    # 섰는지까지 넣는다: 한쪽만 선 것과 둘 다 선 것은 다른 사실이다.
    if halts:
        subtitle = f"⛔ {stopped} 큐 정지됨 · " + subtitle
    # 자동갱신(spec 4-3) — 이 화면엔 텍스트 입력이 없다(hidden 뿐, 실측). 텍스트 입력을 더하면
    # refresh 를 빼거나 '진행 중일 때만' 으로 좁혀라 — 테스트가 먼저 잡는다.
    return ui.page("머지 큐", body, active="/merge", subtitle=subtitle,
                   refresh=None if (pushed or raced) else 30)


def handle_run(rid, _form):
    ok, detail = run(rid)
    if not ok:
        return 200, ui.page(
            "머지 큐", ui.alert("머지하지 못했다", detail,
                              "메인 체크아웃을 정리한 뒤 다시 눌러라")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 머지 큐로 돌아가기</a></p>', active="/merge"), ""
    return 200, "", "/merge"


def handle_cancel(rid, _form):
    """waiting(승인 전)·approved(워커가 아직 안 집음) 둘 다 취소 가능 —
    running 은 이미 워커가 락을 쥐고 있어 취소 대상이 아니다. 팀 모드는 approved 요청의 일이 이미 실행기에 나갔으면
    (`leased`·`started`) 취소하지 않는다.

    **쓰기는 조건부다**(최종 리뷰 C7 — Task 10 deferred 승격). 읽고 나서
    무조건 쓰면 그 사이에 워커가 같은 행을 집어(`merge_req_claim` 이
    approved→running 으로 올리고 머지를 시작) 취소가 그 위를 덮는다 — 이슈
    로그엔 "큐에서 내림" 이 남는데 머지는 그대로 된다. 자동 모드에서 취소는
    사람이 가진 유일한 브레이크라, 창이 좁아도 그 브레이크가 헛돌면 안 된다.
    이 브랜치가 이미 `merge_req_claim` 으로 같은 문제의 정답 패턴을 만들어
    뒀다 — 반대 방향으로 한 번 더 쓴다. **로그는 실제로 취소됐을 때만
    남긴다** — 안 된 취소를 됐다고 적는 것이 이 결함의 본체였다."""
    try:
        conn = tracker.connect()
        try:
            row = tracker.merge_req(conn, rid)
            # 팀 모드는 아직 실행기에 안 나간(queued) 일도 함께 취소한다(`merge_worker.cancel_team_local`).
            cancel = merge_worker.cancel_team_local if config.is_team() else tracker.merge_req_cancel
            canceled = (row is not None
                        and cancel(conn, rid, "사람이 취소"))
            if not canceled:
                now = (tracker.merge_req(conn, rid) or {}).get("state", "없음")
                return 200, ui.page(
                    "머지 큐", ui.alert(
                        "취소하지 못했다",
                        f"승인 대기나 등록, 자동 차례 상태의 요청이 아니다"
                        f"(지금 {now})",
                        "워커가 이미 집었으면 취소할 수 없다 — 결과를 "
                        "보고 실패면 재시도, 성공이면 되돌림을 판단해라")
                    + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
            tracker.add_log(conn, row["issue_id"],
                            f'[머지 취소] {row["branch"]} — 큐에서 내림')
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("취소 실패", str(e), ""),
                            active="/merge"), ""
    return 200, "", "/merge"


def _transition(rid, allowed, to, detail, err_title, err_msg, *, wake=True,
                log_line=None, form=None, clear_bump=False):
    """승인/재시도/내리기 공통 골격 — 허용 상태 밖이면 화면으로 사유를 말하고
    바꾸지 않는다. 성공하면 워커를 깨운다(등록과 같은 이유 — 이미 자동으로
    돌고 있어도 spawn_worker 는 무해하고, 승인 모드에서 방금 승인된 항목을
    다음 timer tick 까지 기다리게 하지 않는다).

    **`wake=False` 는 큐를 진행시키지 않는 전이용이다**(이슈 #165 사각 2):
    항목을 *내리는* 동작은 밀 것을 늘리지 않으므로 워커를 깨울 이유가 없다.
    무해하다고 깨우면 "내렸는데 왜 도나" 를 로그에서 되짚게 만든다.

    **쓰기는 조건부다**(독립 리뷰 Minor): 읽은 뒤 워커가 그 행을 집으면
    (`merge_req_claim` 이 approved→running 으로 올리고 머지를 시작) 무조건
    UPDATE 가 그 위를 덮어 "내렸다고 적혔는데 머지는 됐다" 가 된다.
    `handle_cancel` 이 같은 결함(최종 리뷰 C7)으로 이미 조건부로 고쳐졌고,
    여기 셋(승인·재시도·내리기)만 read-then-write 로 남아 있었다.

    `detail`·`log_line` 은 문자열이거나 `row` 를 받는 함수다 — 이미 읽은
    행을 다시 읽지 않고 기존 사유를 이어붙이려면 그 행이 필요하다.

    `form` 의 `back=flow`(작업 흐름 행 동작, 이슈 #1082)면 성공 뒤 `/issues` 로 돌아간다 — 목적지는
    `flow.back_loc` 의 고정 값뿐이다. 거절 화면의 「돌아가기」도 같은 곳을 가리키되 토스트 표식(`?nx=`)은 뗀다 —
    두 번 누름·두 탭으로 거절된 재시도가 「머지 큐에 다시 올렸다」를 띄우면 안 된다.

    팀 모드는 워커를 깨우지 않고 approved 가 된 그 요청을 그 실행기의 `merge_local` 일로 넣는다
    (`merge_worker.enqueue_team_local`, preflight F10 — 콘솔 머신에서 머지하지 않는다).

    `clear_bump` 는 전이와 같은 조건부 UPDATE 에서 당김(이슈 #2362)을 지운다(`tracker.merge_req_mark_if`) — 재시도 몫."""
    import flow     # 함수 안 — flow 가 이 모듈을 import 한다(순환)
    back = flow.back_loc(form or {}) or "/merge"
    undone = flow.back_loc(form or {}, toast=False) or "/merge"      # 거절 화면의 「돌아가기」
    try:
        conn = tracker.connect()
        try:
            row = tracker.merge_req(conn, rid)
            if row is None or row["state"] not in allowed:
                return 200, ui.page(
                    "머지 큐", ui.alert(err_title, err_msg, "")
                    + f'<p class="meta"><a href="{ui.addr(undone)}">← 돌아가기</a></p>', active="/merge"), ""
            text = detail(row) if callable(detail) else detail
            if not tracker.merge_req_mark_if(conn, rid, allowed, to, text, clear_bump=clear_bump):
                # 읽은 뒤 상태가 바뀌었다 — 됐다고 말하면 안 된다.
                now = (tracker.merge_req(conn, rid) or {}).get("state", "없음")
                return 200, ui.page(
                    "머지 큐", ui.alert(
                        err_title,
                        f"그 사이 상태가 바뀌었다(지금 {now}) — 워커가 이미 "
                        "집었을 수 있다", "결과를 확인한 뒤 다시 판단해라")
                    + f'<p class="meta"><a href="{ui.addr(undone)}">← 돌아가기</a></p>', active="/merge"), ""
            if log_line:
                tracker.add_log(conn, row["issue_id"],
                                log_line(row) if callable(log_line)
                                else log_line)
            if wake and config.is_team():
                merge_worker.enqueue_team_local(conn, rid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert(err_title, str(e), ""),
                            active="/merge"), ""
    if wake and not config.is_team():
        try:
            spawn_worker(_repo_of(row))
        except Exception:  # noqa: BLE001
            pass
    return 200, "", back


def handle_approve(rid, form):
    return _transition(rid, ("waiting",), "approved", "사람이 승인",
                       "승인하지 못했다", "승인 대기 상태가 아니다", form=form)


def _retry_absent_text(rid):
    """재시도 전에 그 저장소에 브랜치가 있나 잰다(이슈 #1760) — 「없다」면 거절 글, 아니면 ''.

    #1709 는 **등록**만 막아, 그 전에 잘못된 저장소로 들어간 실패 행(큐 1426·1444)이 재시도로 되살아나 워커 차례에서
    같은 「브랜치가 없다」로 다시 떨어졌다. 「못 쟀다」는 지금처럼 보낸다 — 측정기 고장이 재시도를 막으면 안 된다(등록과 같은
    fail-open). 쓰기 전 읽기라 그 사이 브랜치가 생기는 경합은 워커의 같은 검사가 받는다."""
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
    finally:
        conn.close()
    if row is None or row["state"] != "failed":
        return ""          # 상태 거절은 `_transition` 이 제 말로 한다
    repo = _repo_of(row)
    spec = config.merge_repo(repo)
    if not spec:
        return ""
    state, _sha = merge_predict.branch_state(os.path.expanduser(spec.get("path") or ""), row["branch"])
    if state != "absent":
        return ""
    head = (f'{spec["label"]}({repo}) 에 브랜치 {row["branch"]} 가 없다 — 재시도해도 같은 '
            "「브랜치가 없다」로 실패한다")
    elsewhere = _branch_elsewhere(repo, row["branch"])
    if elsewhere:
        target = elsewhere[0] if len(elsewhere) == 1 else "<키>"
        return (f"{head}. 그 브랜치는 {' · '.join(elsewhere)} 에 있다 — 이 요청은 내리고, 아직 머지 전이면 "
                f"merge-request {row['issue_id']} {row['branch']} --repo {target}{_pan_arg(pan_ledger.row_pan(row))} "
                "로 다시 등록해라")
    return f"{head}. 이 요청은 내리고, 브랜치 이름이 맞는지·커밋했는지 확인해라"


def handle_retry(rid, form):
    absent = _retry_absent_text(rid)
    if absent:
        import flow     # 함수 안 — flow 가 이 모듈을 import 한다(순환)
        undone = flow.back_loc(form or {}, toast=False) or "/merge"
        return 200, ui.page(
            "머지 큐", ui.alert("재시도하지 않았다", absent, "")
            + f'<p class="meta"><a href="{ui.addr(undone)}">← 돌아가기</a></p>', active="/merge"), ""
    # 당긴 채 실패한 요청의 옛 당김은 지운다(이슈 #2362) — 남으면 재시도한 행이 줄 맨 앞에 끼어든다
    return _transition(rid, ("failed",), "approved", "사람이 재시도",
                       "재시도하지 못했다", "실패 상태가 아니다", form=form, clear_bump=True)


def handle_dismiss(rid, form):
    """failed 행을 큐에서 내린다(이슈 #165 사각 2).

    종전엔 failed 가 다는 버튼이 "재시도" 하나뿐이라, 이미 다른 요청으로
    해소된 실패 이력을 정리하려면 코드 경로를 타야 했다(큐 28 실사례).

    `waiting`·`approved` 를 내리는 것은 종전대로 '취소'(`handle_cancel`)의
    몫이다 — 한 경로가 두 상태를 다 받으면 이력에서 "무엇을 눌러 이렇게
    됐나" 가 갈리지 않는다. 그래서 detail 도 '사람이 취소' 와 다른 글자를
    쓴다. 워커는 깨우지 않는다(`wake=False`) — 미는 대신 내리는 동작이다."""
    # detail 은 실패 사유를 **이어붙인다**(독립 리뷰 Minor) — 덮어쓰면 행은
    # 화면에 영구히 남는데 왜 실패했는지가 사라진다. 이슈 로그도 한 줄
    # 남긴다(독립 리뷰 I3): 종결 실패는 `[머지 실패]` 를 이슈에 박는데 그걸
    # 닫는 쪽이 조용하면, 이슈만 보는 사람에겐 영구 미해결로 읽힌다 —
    # #165 가 없애려는 "해소됐는데 해소된 줄 모르는 상태" 그 자체다.
    return _transition(
        rid, ("failed",), "canceled",
        lambda row: f'사람이 내림 — {row["detail"][:80]}' if row["detail"]
        else "사람이 내림",
        "내리지 못했다", "실패 상태가 아니다", wake=False, form=form,
        log_line=lambda row: (f'[머지 취소] {row["branch"]} — 실패 항목을 '
                              "사람이 큐에서 내림"))


def handle_uncertain_clear(rid, _form):
    """확인 불가 풀기 — `POST /merge/<id>/uncertain-clear`(팀 콘솔 P2).

    죽은 워커가 남긴 머지를 워커가 재지 못해(메인 체크아웃에 끝나지 않은 머지 등) 그 저장소 큐가 서
    있을 때, 사람이 체크아웃을 본 뒤 푼다. 풀면 그 요청은 `failed` 이고 워커를 깨운다 — 정지 해제
    (`handle_resume`)와 같은 이유로, 같은 저장소의 다음 요청이 다음 timer tick 까지 서 있지 않게.

    팀 모드는 그 요청의 확인 불가 `merge_local` 일을 팀 큐와 같은 풀기(`team_queue.clear_uncertain`, 룰링 T11a)로
    넘긴다 — 머지는 실행기 머신에서 돌았으니 콘솔 머신 체크아웃을 재지 않는다. 대상 검사(그 요청 실행기의 주인)는
    콘솔이 했다(`request_action_allowed`)."""
    if config.is_team():
        return _uncertain_clear_team(rid)
    try:
        conn = tracker.connect()
        try:
            row = tracker.merge_req(conn, rid)
            lane = _repo_of(row) if row else None          # 깨울 워커의 저장소(이슈 #1538)
            ok, msg = merge_worker.clear_uncertain(conn, rid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("확인 불가를 못 풀었다", str(e), ""),
                            active="/merge"), ""
    if not ok:
        return 200, ui.page(
            "머지 큐", ui.alert("확인 불가를 못 풀었다", msg, "")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    try:
        spawn_worker(lane)
    except Exception:  # noqa: BLE001
        pass
    return 200, "", "/merge"


def _uncertain_clear_team(rid):
    import auth
    import team_queue
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
        wid = None
        if row is not None:
            for w in work.open_rows(conn, "merge_local", executor_id=row.get("executor") or ""):
                if w["id"] == row.get("work_id") or w["payload"].get("request") == rid:
                    wid = w["id"]
                    break
        ok = wid is not None and team_queue.clear_uncertain(conn, wid, _who_label(conn, auth.current()))
    finally:
        conn.close()
    if not ok:
        return _team_refuse(200, "확인 불가를 못 풀었다", "확인 불가 상태가 아니다")
    return 200, "", "/merge"


def handle_resume(_form, repo="", executor=""):
    """정지 해제 — 사람이 원인을 본 뒤 **그 저장소의** 큐를 다시 돌린다.
    `POST /merge/resume?repo=<key>` — 경로 이름은 종전 그대로다.

    해제하자마자 워커를 깨운다(승인·재시도와 같은 이유) — 안 그러면 다음
    timer tick 까지 최대 5분을 더 서 있는데, 방금 "다시 돌려라" 고 누른
    사람에게는 정지가 안 풀린 것처럼 보인다.

    **목록 밖 키는 지우지 않고 거절한다**(#170): 오타 하나로 엉뚱한 설정 키를
    비우면 화면엔 아무 변화가 없고, 정작 원인을 본 저장소의 정지는 그대로
    남는다 — "풀었는데 안 돈다" 가 된다. 인자가 틀린 것이라 상태 경합 거절
    (200 + 안내)과 달리 400 이다.

    **팀 모드는 그 실행기의 개인 큐 정지만 푼다**(결정 T3a) — `executor` 는 콘솔이 권한 검사에서 고른 실행기
    (`console.personal_queue_executor`)이고 키는 `merge.halted.<실행기 id>.<저장소>` 다. 콘솔 전체 키는 건드리지
    않는다. 저장소는 콘솔 등록 표로 잰다(콘솔 머신에 체크아웃이 없어도 된다). 풀면 워커 대신 그 실행기의 approved
    요청을 `merge_local` 일로 넣는다."""
    repo = repo or config.MERGE_REPO_DEFAULT
    team = config.is_team()
    if team and not executor:
        return 400, ui.page("머지 큐", ui.alert("정지를 못 풀었다", "어느 실행기의 개인 큐인지 모른다", ""),
                            active="/merge"), ""
    if not _repo_known(repo, team):
        return 400, ui.page(
            "머지 큐", ui.alert("정지를 못 풀었다", f"모르는 저장소다: {repo}",
                              f"등록된 키는 {_repo_keys_text()} 다")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    try:
        conn = tracker.connect()
        try:
            tracker.setting_set(conn, merge_worker.halt_key(repo, executor or None), "")
            if not team:
                # 정지를 건 이슈의 기록도 함께 비운다(이슈 #1527) — 남기면 다음 빨강이 사람이 푼 정지까지 이어 센다
                tracker.setting_set(conn, merge_worker.halt_meta_key(repo), "")
            if team:
                for (rid,) in conn.execute("SELECT id FROM merge_request WHERE state='approved' AND executor=?"
                                           " AND repo=? ORDER BY id", (executor, repo)).fetchall():
                    merge_worker.enqueue_team_local(conn, rid)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("정지를 못 풀었다", str(e), ""),
                            active="/merge"), ""
    if not team:
        try:
            spawn_worker(repo)
        except Exception:  # noqa: BLE001
            pass
    return 200, "", "/merge"


def _repo_known(repo, team):
    """정지를 풀 저장소인가 — 개인 모드는 등록 명세(`config.merge_repo`), 팀 모드는 콘솔 등록 표의 행."""
    if not team:
        return config.merge_repo(repo) is not None
    import repos
    try:
        conn = tracker.connect()
        try:
            return repos.get(conn, repo) is not None
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def _strip_queue(conn):
    """(자동 처리 켜짐, [(저장소 이름, 정지 사유)]) — 보는 사람의 큐다. 팀 모드는 그 사람 실행기의 키(`_viewer_queue_keys`),
    개인 모드는 콘솔 전체 키(`_halts`)."""
    if config.is_team():
        auto, team_halts = _viewer_queue_keys(conn)
        return auto, [(_repo_label(k), v) for k, v in team_halts.items()]
    auto = tracker.setting_get(conn, "merge.auto", "1") == "1"
    return auto, [(_repo_label(k), v) for k, v in _halts(conn).items()]


def halt_rows(conn):
    """정지한 저장소 [(이름, 사유)] — 이슈 화면 「내 차례」 맨 위 정지 행의 재료(이슈 #2344 판단 48). 머지 큐 띠
    (`render_strip`)가 정지 배너에 쓰던 것과 같은 출처다."""
    return _strip_queue(conn)[1]


def render_strip(token):
    """`GET /merge/strip` — 작업 흐름 머리의 머지 큐 띠(이슈 #1082, spec 1055 §3.3 「A 의 갱신」·§5.4 태스크 8).

    자동 처리 토글, 승인 대기·등록 자동 차례·진행 수, 저장소별 대기 커밋과 「지금 push」, 정지 배너. 흐름 쪽이
    `ui.frag` 로 비동기로 싣는다 — 대기 커밋 수는 `push_pending_cached`(60초 SWR)만 읽는다. `push_pending` 을
    직접 부르면 흐름 화면 한 장이 `git fetch` 왕복을 진다(`render_page` 와 같은 이유). 진행 중 push 세션 조회
    (`running_push_session` — 세션 목록 ssh)와 근무 창(`holiday_guard` subprocess)도 부르지 않는다 — 둘 다
    「지금 push」를 누른 뒤의 확인 단계(`handle_push`)가 다시 본다. 그림은 `flow_view.strip` 이 맡는다."""
    try:
        conn = tracker.connect()
        try:
            rows = tracker.merge_reqs(conn)
            auto, halts = _strip_queue(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return flow_view.strip_fail(str(e))
    counts = tuple(sum(1 for r in rows if r["state"] == st) for st in ("waiting", "approved", "running"))
    pushes = []
    for key in push_repos():
        n, err = push_pending_cached(key)
        pushes.append((key, _repo_label(key), n, err, (push_spec(key) or {}).get("how") == "direct"))
    return flow_view.strip(token, auto=auto, halts=halts, counts=counts, pushes=pushes)


def handle_auto_toggle(form, executor=""):
    """자동 처리 토글 — 개인 모드는 콘솔 전체 키 `merge.auto`. **팀 모드는 그 실행기의 키**
    (`merge_worker.auto_key(executor)`, 결정 T3a) — `executor` 는 콘솔이 권한 검사에서 고른 실행기이고, 없으면
    아무것도 바꾸지 않는다(멤버가 콘솔 전체 키를 바꾸면 안 된다)."""
    to = "1" if (form.get("to") or ["1"])[0] == "1" else "0"
    if config.is_team() and not executor:
        return 400, ui.page("머지 큐", ui.alert("설정을 못 바꿨다", "어느 실행기의 개인 큐인지 모른다", ""),
                            active="/merge"), ""
    try:
        conn = tracker.connect()
        try:
            tracker.setting_set(conn, merge_worker.auto_key(executor or None), to)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("설정을 못 바꿨다", str(e), ""),
                            active="/merge"), ""
    import flow       # 함수 안 — flow 가 이 모듈을 import 한다
    # 작업 흐름 머리 띠의 토글(`back=flow`, 이슈 #1082)이면 흐름으로 돌아간다
    return 200, "", flow.back_loc(form) or "/merge"


def _push_confirm_page(token, repo, pending, window):
    """확인 1단(폰 오탭 회피). **창을 보는 저장소만 두 벌**이다 — 창 안:
    체크박스 없음 / 창 밖: 경고 + `force=1` 체크박스(강행). 창을 안 보는
    저장소(claude-home)는 **한 벌**이고 강행 체크박스가 없다(#477 6항).

    문구에 대기 수와 **저장소 이름**을 싣는다 — 사람이 "무엇을 몇 건 밀려고
    누르나" 를 보고 누른다. 폼엔 `repo` 를 hidden 으로 실어 되돌아온 제출이
    어느 저장소였는지 잃지 않게 한다: 잃으면 기본 저장소로 떨어지고, 그게
    바로 남의 저장소를 미는 길이다.

    배치 갈래 두 벌엔 「게이트 생략」(`gate=skip`, #2067) 체크박스를 단다 — 기본
    꺼짐이고 재표시 때도 되싣지 않는다(옛 탭 재제출이 생략이 되지 않게)."""
    spec = push_spec(repo) or {}
    base = (config.merge_repo(repo) or {}).get("base", "")
    label = _repo_label(repo)
    ok, reason = window
    count = "확인 못 함" if pending is None else f"{pending}건"
    repo_field = ui.hidden("repo", repo)
    if spec.get("how") == "direct":
        return batch._confirm_page(
            f"정말 지금 push 할까 — {label}",
            f"대기 커밋 {count} — 콘솔이 직접 민다: `git push origin {base}`. "
            "실패하면 거기서 멈추고 사유를 그대로 낸다 — pull·merge·force 를 "
            "콘솔이 대신 치지 않는다.",
            "/merge/push", token, f"지금 push — {label}", back="/merge",
            page_title="머지 큐", extra=repo_field)
    gate_skip = ('<label class="meta" style="display:block;margin:.6em 0">'
                 '<input type="checkbox" name="gate" value="skip"> '
                 '게이트를 건너뛰고 머지 큐 초록 커밋을 바로 민다'
                 '(통합 시험·node 임계 레인은 다음 정기 회차가 잰다)</label>')
    if ok:
        return batch._confirm_page(
            f"정말 지금 push 할까 — {label}",
            f"대기 커밋 {count} — 게이트 빌드(약 20분)를 돌고 push 하는 배치 "
            "세션을 지금 띄운다. 팀 Discord 알림이 1회 더 간다.",
            "/merge/push", token, "지금 push", back="/merge",
            page_title="머지 큐", extra=repo_field + gate_skip)
    extra = (repo_field
             + '<label class="meta" style="display:block;margin:.6em 0">'
               '<input type="checkbox" name="force" value="1"> '
               '경고를 보았다 — 그래도 지금 push 한다(강행)</label>'
             + gate_skip)
    return batch._confirm_page(
        f"근무외 push — {label}",
        f"{reason} — 대기 커밋 {count}. 무인 발사라 강행하면 **실제로 push "
        "되고** 팀 Discord 에 근무외 알림이 간다. 근무외 push 를 막던 훅은 "
        "해제됐으니 이 경고가 마지막 자리다. 강행 체크 없이 누르면 아무것도 "
        "안 띄운다.",
        "/merge/push", token, "강행 — 지금 push", back="/merge",
        page_title="머지 큐", extra=extra)


def _merge_back_card(label="머지 큐로 돌아가기", href="/merge"):
    return f'<p class="meta"><a href="{ui.addr(href)}">← {ui.esc(label)}</a></p>'


def _push_direct_result_page(repo, ok, detail, pending):
    """직접 push 의 결과 화면 — 성공·실패 **같은 모양**이다.

    `?pushed=1` 리다이렉트로 접지 않는 이유: git 이 뱉은 말이 곧 결과라
    배너로 접으면 실패 사유가 통째로 사라지고, 화면은 "밀었다" 만 말하게
    된다(실패를 실패로 보이게 하는 것이 `ui.alert` 의 존재 이유다). 성공도
    같은 자리에 올려 둔다 — 한쪽만 출력을 내면 "출력이 보이면 실패" 라는
    엉뚱한 신호를 화면이 가르친다."""
    label = _repo_label(repo)
    base = (config.merge_repo(repo) or {}).get("base", "")
    count = "확인 못 함" if pending is None else f"{pending}건"
    # git 출력은 `.q`(pre-wrap + break-word + 스크롤 상한)에 넣는다 — 폰
    # 390 폭에서 `<pre>` 는 URL 한 줄이 가로 넘침을 만든다.
    dump = ('<div class="card"><div class="card-head">'
            '<span class="card-title">git 이 낸 말 그대로</span>'
            + ui.pill("ok" if ok else "bad", "push 됨" if ok else "실패")
            + f'</div><div class="q">{ui.esc(detail)}</div></div>')
    if ok:
        head = ('<div class="card"><div class="card-head">'
                f'<span class="card-title">{ui.icon("upload")} '
                f'{ui.esc(label)} push 완료 — 대기 {ui.esc(count)}</span>'
                + ui.pill("ok", "push 됨") + '</div>'
                '<p class="meta">콘솔이 직접 밀었다 — 배치 세션도 게이트 '
                '빌드도 없다.</p></div>')
    else:
        head = ui.alert(
            f"{label} push 실패",
            f"push 가 실패했다 — 아래가 `git push origin {base}` 출력이다.",
            "콘솔은 pull·merge·force 를 대신 치지 않는다 — 사유를 보고 사람이 "
            "저장소에서 풀어라(조용한 자동 병합은 사람이 못 본 충돌 해결을 만든다)")
    return ui.page("머지 큐", head + dump + _merge_back_card(), active="/merge")


def _handle_push_direct(token, repo, form, pending):
    """`how="direct"` 갈래 — 확인 1단 뒤 콘솔이 직접 `git push` 를 친다.

    **알림은 성공·실패 둘 다 1건**이다(배치 갈래는 성공 1건뿐). 배치 갈래의
    이력은 `batch_run` 행이 남기지만 직접 push 엔 그런 행이 없어, 알림이
    "언제 무엇을 밀었나(또는 왜 못 밀었나)" 의 유일한 흔적이다. 성공은 통지
    (`merge`)라 원장에만 남고, 실패는 사람이 저장소에서 풀어야 하는 요구
    (`merge_fail`)라 배너(prio 4)로 폰에 간다(이슈 #1231)."""
    if (form.get("confirm") or [""])[0] != "1":
        return 200, _push_confirm_page(token, repo, pending, (True, "")), ""
    ok, detail = push_direct(repo)
    label = _repo_label(repo)
    count = "확인 못 함" if pending is None else f"{pending}건"
    notify.emit("merge" if ok else "merge_fail",
                (f"⏫ {label} push 완료 — 대기 {count}" if ok
                 else f"⚠ {label} push 실패 — 대기 {count}"),
                body=detail[:200], url=f"{OPS_SVC_BASE}/merge",
                **({} if ok else {"prio": 4}),     # 실패는 배너(prio 4), 성공 통지는 기본 우선순위
                tags=["arrow_double_up"] if ok else ["warning"])
    return 200, _push_direct_result_page(repo, ok, detail, pending), ""


def handle_push(form):
    """`POST /merge/push`(이슈 #240 B2 · 저장소 축 #477 6항). (code, body, loc).

    대상 저장소는 **폼의 `repo`** 가 말한다 — 라우트는 컬렉션 경로
    하나(`/merge/push`) 그대로다(`/merge/resume` 가 이름을 그대로 두고 인자만
    더한 것과 같은 판단: 화면이 안 쓰는 두 번째 이름은 그물이 지키는 죽은
    표면이 된다). 값이 없으면 기본 저장소라 `repo` 를 안 싣는 옛 탭·
    `bin/console post /merge/push confirm=1` 은 종전 동작 그대로고,
    **모르는 키·push 성질이 없는 저장소는 fail-closed** 로 거절한다
    (`config.merge_repo` 와 같은 계약 — 눕히면 오타 하나가 남의 저장소를 민다).

    직접 갈래(`how="direct"`, claude-home)는 `_handle_push_direct` 로 간다 —
    확인 1단(강행 체크박스 없음) → `git push` → 화면 + 알림 1건.

    배치 갈래(`how="batch"`, edge): ① `confirm != "1"` → 확인 페이지.
    ② confirm 인데 창 밖이고 `force != "1"` → 400 이 아니라 **확인 페이지
    재표시**(발사 0회 — 체크를 빠뜨린 손이 에러 화면을 받으면 뒤로 가서 다시
    누르고, 그 두 번째가 강행이 된다).
    ③ **진행 중인 push 세션이 있으면 서버가 막는다** — 카드가 버튼을
    감추는 것만으론 낡은 탭·`bin/console post /merge/push confirm=1` 이
    두 번째 20분 게이트 세션을 띄운다(독립 리뷰 Important 1). 막는 자리는
    여기가 아니라 잡의 발사 게이트(`batch.push_session_idle`)다 — 배치 「지금
    실행」·예약 회차도 같은 판정을 타야 해서 옮겼다(이슈 #2059). 게이트가 접으면
    `run_one` 이 None 을 돌려 선점 패배와 같은 결과(`?raced=1`, 발사 0회·알림 0건)다.
    ④ `batch.run_one(jid, manual=True, prefix=…, mark=[수동·머지큐])`:
    `True` 302 `/merge?pushed=1` · `None`(선점 패배·게이트 접음) `?raced=1` · `False`
    alert. 이슈 로그는 없다(주어가 없다) — 이력은 `batch_run` 행이다.
    폼 `gate` 가 정확히 `skip` 이면 접두 끝에 `batch._skip_gate_suffix()` 를 붙인다(#2067).
    알림은 `notify.emit` 1건(대기 수·강행 여부)."""
    token = (form.get("token") or [""])[0]
    repo = (form.get("repo") or [""])[0] or PUSH_REPO
    spec = push_spec(repo)
    if spec is None:
        return 200, ui.page(
            "머지 큐", ui.alert("push 할 수 있는 저장소가 아니다",
                             f"모르는 키이거나 push 성질이 없다: {repo}",
                             f"등록된 저장소: {_repo_keys_text()}")
            + _merge_back_card(), active="/merge"), ""
    pending, _err = push_pending(repo)     # 사유는 카드가 말한다(여긴 수만 쓴다)
    if spec.get("how") == "direct":
        return _handle_push_direct(token, repo, form, pending)
    window = push_window() if spec.get("window") else (True, "")
    ok_window, reason = window
    force = (form.get("force") or [""])[0] == "1"
    skip_gate = (form.get("gate") or [""])[0] == "skip"
    if (form.get("confirm") or [""])[0] != "1":
        return 200, _push_confirm_page(token, repo, pending, window), ""
    if not ok_window and not force:
        return 200, _push_confirm_page(token, repo, pending, window), ""
    job_key = spec.get("job") or ""
    jid = batch.catalog_job_id(job_key)
    if jid is None:
        return 200, ui.page(
            "머지 큐", ui.alert("push 잡이 없다",
                             f"배치 화면에 `{job_key}` 잡이 안 서 있다",
                             "배치 화면을 한 번 열면 카탈로그 등록이 잡을 세운다")
            + _merge_back_card("배치로 가기", "/batch"),
            active="/merge"), ""
    forced = not ok_window and force
    prefix = (batch._force_push_prefix_line() if forced
              else batch._push_now_prefix_line())
    if skip_gate:
        prefix += batch._skip_gate_suffix()
    ok, detail = batch.run_one(jid, manual=True, prefix=prefix,
                               mark=PUSH_HISTORY_MARK)
    if ok is None:
        return 200, "", "/merge?raced=1"
    if not ok:
        return 200, ui.page(
            "머지 큐", ui.alert("지금 push 발사 실패", detail, "")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 머지 큐로 돌아가기</a></p>', active="/merge"), ""
    # 알림은 **띄운 뒤 1건** — 실패·선점은 화면이 말한다(발사 안 한 것을
    # "발사" 로 알리면 사람이 push 를 기다린다).
    count = "확인 못 함" if pending is None else f"{pending}건"
    notify.emit("batch",
                f"⏫ 지금 push 세션 발사 — 대기 {count}"
                + (f" · 강행({reason})" if forced else "")
                + (" · 게이트 생략" if skip_gate else ""),
                body=detail[:200], url=f"{OPS_SVC_BASE}/merge",
                tags=["arrow_double_up"])
    return 200, "", "/merge?pushed=1"


# 평문 게이트 로그(`/merge/<id>/log`)가 도는 중의 부분이라는 표지(이슈 #1328 결정 20) — 값 "1". `bin/merge-status log` 가
# 읽고 「아직 도는 중 — 부분」을 오류 출력에 낸다.
GATE_RUNNING_HEADER = "X-Gate-Running"


def gate_running(rid):
    """그 요청의 게이트 로그가 아직 자라는 중인가 — 요청이 running 이다. DB 를 못 읽으면 거짓(표지 없이 낸다)."""
    try:
        conn = tracker.connect()
    except Exception:  # noqa: BLE001 — 표지 하나 때문에 로그 열람을 막지 않는다
        return False
    try:
        row = tracker.merge_req(conn, rid)
        if not (row and row["state"] == "running"):
            return False
        # 보류 뒤 다시 집은 요청은 이번 게이트가 시작해 파일을 새로 열기 전까지 지난 실행의 로그가 남아 있다 —
        # 그 옛 글에 「도는 중의 부분」 표지를 달지 않는다(이슈 #1328 리뷰). 파일이 이번 게이트 시작 뒤에 쓰였을 때만.
        prog = tracker.merge_progress_map(conn, [rid]).get(int(rid)) or {}
        start = prog.get("gate_start_at")
        if not start:
            return False
        mtime = os.path.getmtime(gatelog.path(rid))
        return _dt.datetime.fromtimestamp(mtime).strftime("%Y-%m-%dT%H:%M:%S") >= start
    except Exception:  # noqa: BLE001
        return False
    finally:
        conn.close()


def parse_merge_path(path):
    """/merge/<id>/<action> → (id, action). 형식 밖은 (None, '') —
    batch.parse_batch_path 와 같은 방어(int 상한은 try 가 진짜 방어선)."""
    parts = path.strip("/").split("/")
    if len(parts) != 3 or parts[0] != "merge" or not parts[1].isdecimal():
        return None, ""
    try:
        return int(parts[1]), parts[2]
    except ValueError:
        return None, ""


# ------------------------------------------------ 조회 API(이슈 #362)
#
# `bin/merge-status` 의 서버 쪽 — `/api/issues` 와 같은 계약(헤더 토큰·JSON).
# 그전엔 큐를 볼 길이 `/merge` HTML 뿐이라 세션이 `curl … | tr '<' '\n' |
# grep` 을 매번 다른 패턴으로 즉석 작성했고, 화면 표기가 바뀌면 조용히
# 깨졌다. 판정(해소·정지·자동 모드)은 화면과 **같은 함수**에서 읽는다.

# 행에서 내보내는 칸 — 스키마에 칸이 늘어도 API 계약이 저절로 늘지 않게
# 화이트리스트로 둔다(`issues.API_FIELDS` 와 같은 이유).
API_ROW_FIELDS = ("id", "issue_id", "repo", "branch", "base", "green",
                  "state", "detail", "created", "updated",
                  "bump", "bumped_at", "bumped_by")      # 당기기(이슈 #2362)


def _api_json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False)


def _api_row(r, superseded, lanepos=None):
    """API 행 한 건. `lane_pos` 는 approved 행(보류 행도)의 줄 안 차례(`lane_positions` — 전체 행으로 센 값), 그 밖과
    팀 모드는 None. `held` 는 approved 행이 워커 보류 사유를 달고 있나(`is_held`) — 번호와 따로 읽는다."""
    out = {k: r.get(k) for k in API_ROW_FIELDS}
    out["repo"] = _repo_of(r)
    out["superseded"] = bool(superseded(r))
    out["closed"] = is_closed(r, superseded)
    out["log"] = f"/merge/{r['id']}/log" if gatelog.exists(r["id"]) else None
    out["lane_pos"] = (lanepos or {}).get(int(r["id"]))
    out["held"] = r["state"] == "approved" and is_held(r)
    return out


def lane_counts(rows):
    """{저장소 키: {waiting·approved·running: 건수}} — 열린 행이 있는 줄만(이슈 #2362, `merge-status` 머리 요약)."""
    out = {}
    for r in rows:
        if r["state"] in tracker.MERGE_OPEN_STATES:
            lane = out.setdefault(_repo_of(r), {s: 0 for s in tracker.MERGE_OPEN_STATES})
            lane[r["state"]] += 1
    return out


def _lane_view(rows):
    """(줄 차례 사전, 줄별 합계) — API 두 입구가 쓴다. 팀 모드는 (None, None): 팀 모드의 줄은 저장소가 아니라 실행기이고
    차례는 일(`work`)의 정렬이 정한다(설계 「팀 모드」) — 저장소 줄로 센 번호는 지어낸 차례다."""
    if config.is_team():
        return None, None
    return lane_positions(rows), lane_counts(rows)


def _read_queue():
    """(rows, auto, halts) — `render_page` 머리와 같은 읽기."""
    conn = tracker.connect()
    try:
        rows = tracker.merge_reqs(conn)
        if config.is_team():
            auto, halts = _viewer_queue_keys(conn)
        else:
            auto = tracker.setting_get(conn, "merge.auto", "1") == "1"
            halts = {k: v for k, v in (
                (k, tracker.setting_get(conn, merge_worker.halt_key(k), ""))
                for k in config.MERGE_REPOS) if v}
    finally:
        conn.close()
    return rows, auto, halts


def _viewer_executor(conn):
    """팀 모드에서 지금 보는 사람의 개인 큐 실행기 id — 세션 토큰이면 그 세션의 실행기, 사람이면 기본 실행기, 없으면 빈 값.
    `/merge/auto`·`/merge/resume` 이 쿼리 없이 올 때 바꾸는 실행기(`console.personal_queue_executor`)와 같은 고르기다."""
    import auth
    import people
    p = auth.current()
    if getattr(p, "executor_id", "") and getattr(p, "via", "") == "session":
        return p.executor_id
    uid = getattr(p, "user_id", None)
    row = people.get(conn, uid) if uid is not None else None
    return (row["default_executor"] if row is not None else "") or ""


def _viewer_queue_keys(conn):
    """팀 모드 읽기 쪽(룰링 T15a) — (자동 처리 켜짐, {저장소: 정지 사유}) 를 보는 사람 실행기의 키
    (`merge_worker.auto_key(실행기)`·`halt_key(저장소, 실행기)`, 결정 T3a)로 읽는다. 작업 흐름 띠의 토글은 쿼리 없이
    `/merge/auto` 를 치고 콘솔은 그 사람의 기본 실행기 키를 바꾸므로, 읽기가 콘솔 전체 키면 토글이 죽은 것처럼 보인다.
    실행기가 없으면 기본값(켜짐·정지 없음)이다 — 그 사람은 바꿀 큐가 없다."""
    import repos
    eid = _viewer_executor(conn)
    if not eid:
        return True, {}
    auto = tracker.setting_get(conn, merge_worker.auto_key(eid), "1") == "1"
    halts = {k: v for k, v in ((r["key"], tracker.setting_get(conn, merge_worker.halt_key(r["key"], eid), ""))
                               for r in repos.rows(conn, enabled_only=True)) if v}
    return auto, halts


def _q1(q, key):
    return ((q.get(key) or [""])[0] or "").strip()


def handle_api_list(q):
    """GET /api/merge[?state=&issue=&repo=&all=1] — (code, json 문자열).

    기본은 화면과 같은 묶음이다: 활성 전부 + 종결 최근 `CLOSED_SHOWN` 건,
    잘린 수는 `hidden` 이 말한다(조용히 잘리면 「그 머지가 사라졌다」로
    읽힌다 — 화면의 같은 배려). 필터는 해소 판정 **뒤에** 건다(`superseded_fn`
    docstring). `state=open` 은 큐가 아직 놓지 않은 셋(waiting·approved·
    running)의 별칭이다 — 「내 머지가 아직 큐에 있나」가 가장 흔한 물음이다.

    `counts` 는 필터·해소 판정 **전**의 상태별 전체 집계다 — `failed` 에는
    해소된 실패도 든다. 해소를 뺀 수는 `rows` 의
    `superseded` 로 센다.

    줄 안 차례(이슈 #2362)도 필터 **전** 전체 행으로 센다 — 행의 `lane_pos`(approved 전부, 보류 행도)와 응답의
    `lane_counts`(저장소별 열린 상태 합계). `--repo` 로 걸러도 번호가 워커가 집는 차례 그대로여야 한다. 팀 모드는
    둘 다 None 이다 — 팀 모드의 줄은 저장소가 아니라 실행기라 저장소 줄 차례를 지어내지 않는다(`_lane_view`)."""
    state = _q1(q, "state")
    allowed = tracker.MERGE_STATES + ("open",)
    if state and state not in allowed:
        return _api_json(400, {"error": f"모르는 state 다: {state!r} "
                                        f"(허용: {', '.join(allowed)})"})
    issue = _q1(q, "issue").lstrip("#")
    if issue and not (issue.isdecimal() and len(issue) <= 9):
        return _api_json(400, {"error": f"issue 는 번호다: {issue!r}"})
    repo = _q1(q, "repo")
    if repo and repo not in config.MERGE_REPOS:
        return _api_json(400, {"error": f"모르는 저장소다: {repo!r} "
                                        f"(허용: {_repo_keys_text()})"})
    show_all = _q1(q, "all") == "1"
    try:
        rows, auto, halts = _read_queue()
    except sqlite3.Error as e:
        return _api_json(500, {"error": str(e)})
    sup = superseded_fn(rows)
    counts = {s: sum(1 for r in rows if r["state"] == s)
              for s in tracker.MERGE_STATES}
    lanepos, lanecnt = _lane_view(rows)
    picked = [r for r in rows
              if (not state
                  or (r["state"] in tracker.MERGE_OPEN_STATES
                      if state == "open" else r["state"] == state))
              and (not issue or r["issue_id"] == int(issue))
              and (not repo or _repo_of(r) == repo)]
    act, closed = _split_rows(picked, sup)
    hidden = 0 if show_all else max(0, len(closed) - CLOSED_SHOWN)
    shown = act + (closed if show_all else closed[:CLOSED_SHOWN])
    return _api_json(200, {
        "auto": auto,
        "halts": halts,
        "counts": counts,
        "lane_counts": lanecnt,
        "hidden": hidden,
        "rows": [_api_row(r, sup, lanepos) for r in shown],
    })


def handle_api_show(rid):
    """GET /api/merge/<id> — 한 건. 해소 판정은 전체 행으로 한다."""
    try:
        rows, _auto, _halts = _read_queue()
    except sqlite3.Error as e:
        return _api_json(500, {"error": str(e)})
    for r in rows:
        if r["id"] == rid:
            return _api_json(200, _api_row(r, superseded_fn(rows), _lane_view(rows)[0]))
    return _api_json(404, {"error": f"없는 머지 요청이다: {rid}"})


# ------------------------------------------------ 팀 모드 /merge(팀 콘솔 P5 Task 15)
#
# 하위 설계 4 의 8.3 — 두 칸이다. 「내 개인 큐」는 내 실행기마다 한 묶음(개인 develop 줄 「아직 안 올린 머지 · 다음 제출 ·
# 지금 제출」, 요청 카드, 정지·확인 불가), 「팀 큐」는 저장소마다 머지 실행기 줄과 「오늘 착지 N회」와 제출 줄이다. 남의
# 개인 큐는 사람마다 한 줄 요약만. 화면과 `GET /api/merge/state` 는 같은 사전(`team_state`)을 읽는다 — 둘이 따로 세면
# 화면과 CLI 가 갈린다(`superseded_fn` 과 같은 이유). **모양은 evolving-ui 몫이다** — 여기는 기능이 도는 최소 HTML 이고
# 있는 카드 꼴(`card`·`mq-srow`)만 쓴다. 단추는 8.1 권한대로 보이고 숨으며, 서버는 같은 권한으로 다시 잰다(진입은
# `TEAM_POST_PERMS`, 대상은 핸들러의 `can_cancel_submission`·`can_personal_queue`).

# 제출 줄의 단계 키(하위 설계 4 의 8.3 의 여덟) — 순서는 화면 글 순서 그대로다.
TEAM_STAGES = ("prepare_wait", "gating", "gate_wait_slot", "submitter_offline", "land_wait", "regate", "reserved",
               "held")
STAGE_TEXT = {
    "prepare_wait": "준비 대기", "gating": "게이트 중", "gate_wait_slot": "게이트 대기 — 실행기 게이트 자리 참",
    "submitter_offline": "대기 — 제출자 실행기 꺼짐", "land_wait": "착지 대기", "regate": "재게이트",
    "reserved": "예약", "held": "보류 — 관리자",
}
# 개인 큐 요청 카드에 보이는 종결 행 수 — 지금 화면의 `CLOSED_SHOWN` 보다 짧다(실행기마다 한 묶음이라 여럿이 쌓인다).
TEAM_CLOSED_SHOWN = 5


def submission_stage(sub, work_row, submitter_online):
    """열린 제출 한 줄의 단계 키(`TEAM_STAGES`). `work_row` 는 제출이 지금 맡은 일(`work_id`)의 행이나 None,
    `submitter_online` 은 제출자 실행기가 꺼짐이 아닌가(`executor_api.state_of`).

    순서: 보류 > 예약(예약을 쥠·예약 줄) > 착지 대기(지금 M 의 초록이 닿았다, 착지 중 포함) > 게이트 단계 > 준비 대기.
    게이트 단계는 제출자 실행기가 꺼졌거나 게이트가 확인 불가면 `submitter_offline`(사람이 손을 대야 도는 쪽이 먼저),
    재게이트(`regate_count` > 0)면 `regate`, 게이트가 실행기에 나갔으면 `gating`, 아니면 줄에서 자리를 기다리는
    `gate_wait_slot`. 승인 대기(`waiting`)·준비 전·준비 중은 모두 `prepare_wait` 다 — 여덟 밖의 키를 내지 않는다."""
    if sub["held_by"] is not None:
        return "held"
    if sub["reserved"]:
        return "reserved"
    if sub["state"] == "running" and sub["gated_at"]:
        return "land_wait"
    if sub["state"] == "running" and sub["m_sha"]:
        wstate = work_row["state"] if work_row is not None and work_row["kind"] == "gate" else ""
        if not submitter_online or wstate == "uncertain":
            return "submitter_offline"
        if sub["regate_count"]:
            return "regate"
        return "gating" if wstate in ("leased", "started") else "gate_wait_slot"
    return "prepare_wait"


def _clock():
    """화면의 지금 — `_now()` 꼴 글(시험이 `_dt` 를 고정한다)."""
    return _dt.datetime.now().isoformat(timespec="seconds")


def _minutes(since, now):
    try:
        return max(0, int((_dt.datetime.fromisoformat(now[:19])
                           - _dt.datetime.fromisoformat(str(since)[:19])).total_seconds() // 60))
    except (TypeError, ValueError):
        return None


def _executor_repos(conn, eid, repo_rows):
    """그 실행기의 개인 큐 저장소 — 켜진 저장소 가운데 체크아웃이 묶였거나 그 실행기 요청이 있는 것(등록 순)."""
    import repos
    out = []
    for r in repo_rows:
        er = repos._er(conn, r["key"], eid) or {}
        if (er.get("local_path") or "").strip() or conn.execute(
                "SELECT 1 FROM merge_request WHERE executor=? AND repo=? LIMIT 1", (eid, r["key"])).fetchone():
            out.append(r["key"])
    return out


def _team_data(conn, principal, now=None):
    """(상태 사전, 화면 재료). 상태 사전은 `GET /api/merge/state` 그대로다 —
    `{"mine": [...], "team": [...], "others": [...]}`(브리프 꼴). 칸을 더한 것: `mine` 의 `executor_name`·`auto`·
    `submit_mode`·`uncertain`(확인 불가 개인 큐 일 `[{work, kind, request}]`), `team` 의 `halted`, 제출 줄의 `state`·
    `stage_note`(단계 글 꼬리)·`uncertain_work`(사람이 다시 눌러야 하는 확인 불가 게이트·준비 일). 화면 재료는 요청 카드
    (`_req_card`)와 취소 권한(`can_cancel_submission`)이 읽는 원래 행이다."""
    import executor_api
    import merge_bundles
    import people
    import repos
    import team_queue
    now = now or _clock()
    uid = getattr(principal, "user_id", None)
    users = {r["id"]: dict(r) for r in people.list_people(conn)}
    exs = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM executor")}
    repo_rows = repos.rows(conn, enabled_only=True)
    all_reqs = tracker.merge_reqs(conn)
    sup = superseded_fn(all_reqs)

    def ex_name(eid):
        r = exs.get(eid)
        return (r["name"] or eid) if r else (eid or "")

    def online(eid):
        r = exs.get(eid)
        return r is not None and executor_api.state_of(r, now) != "offline"

    def personal(eid, key):
        merged = merge_bundles.merged_unsubmitted(conn, eid, key)
        return {"ahead": len(merged), "requests": [m["id"] for m in merged],
                "next_submit": team_queue.next_submit_at(conn, eid, key, now),
                "halted": bool(tracker.setting_get(conn, merge_worker.halt_key(key, eid), ""))}

    raw = {"queue": {}, "subs": {}}
    mine = []
    for ex in (exs[r["id"]] for r in people.list_executors(conn, owner=uid) if not r["revoked_at"]) \
            if uid is not None else ():
        try:
            docker = json.loads(ex.get("hello") or "{}").get("docker") is True
        except (TypeError, ValueError, AttributeError):
            docker = False
        for key in _executor_repos(conn, ex["id"], repo_rows):
            rows = [r for r in all_reqs if r.get("executor") == ex["id"] and _repo_of(r) == key]
            act, closed = _split_rows(rows, sup)
            shown = act + closed[:TEAM_CLOSED_SHOWN]
            raw["queue"][(ex["id"], key)] = shown
            uncertain = []
            kinds = team_queue.PERSONAL_UNCERTAIN_KINDS
            for w in conn.execute("SELECT id, kind, payload FROM work WHERE executor_id=? AND state='uncertain'"
                                  f" AND kind IN ({','.join('?' * len(kinds))}) ORDER BY id", (ex["id"], *kinds)):
                try:
                    p = json.loads(w["payload"] or "{}")
                except (TypeError, ValueError):
                    p = {}
                if p.get("repo") == key:
                    uncertain.append({"work": w["id"], "kind": w["kind"], "request": p.get("request")})
            mine.append({"executor": ex["id"], "executor_name": ex_name(ex["id"]), "repo": key,
                         **personal(ex["id"], key), "docker_ok": docker,
                         "auto": tracker.setting_get(conn, merge_worker.auto_key(ex["id"]), "1") == "1",
                         "submit_mode": team_queue.submit_mode(conn, ex["id"], key), "uncertain": uncertain,
                         "queue": [_api_row(r, sup) for r in shown]})

    team = []
    for r in repo_rows:
        key = r["key"]
        me = team_queue.merge_executor_of(conn, r)
        mrow = exs.get(me)
        unc = None
        for w in conn.execute("SELECT id, payload FROM work WHERE executor_id=? AND kind='merge_land'"
                              " AND state='uncertain' ORDER BY id", (me,)):
            try:
                p = json.loads(w["payload"] or "{}")
            except (TypeError, ValueError):
                p = {}
            if p.get("repo") == key:
                unc = {"work": w["id"], "submission": p.get("submission")}
                break
        subs = [dict(s) for s in conn.execute(
            "SELECT * FROM merge_submission WHERE repo=? AND state IN ('waiting','approved','running') ORDER BY id",
            (key,))]
        lands = sorted((s for s in subs if s["state"] == "running" and s["gated_at"]),
                       key=lambda s: (s["gated_at"], s["id"]))
        items = []
        for s in subs:
            raw["subs"][s["id"]] = s
            wrow = work._get(conn, s["work_id"]) if s["work_id"] else None
            stage = submission_stage(s, wrow, online(s["executor"]))
            note = ""
            if stage == "gating" and wrow is not None:
                mins = _minutes(wrow["updated"], now)
                note = f"{ex_name(s['executor'])}" + (f"({mins}분째)" if mins is not None else "")
            elif stage == "land_wait":
                note = f"{[x['id'] for x in lands].index(s['id']) + 1}번째"
            elif stage == "regate":
                note = f"{s['regate_count']}/{team_queue.REGATE_MAX}"
            u = users.get(s["requested_by"]) or {}
            items.append({
                "id": s["id"], "by": u.get("name") or "", "github": u.get("github_login") or "",
                "commits": s["commits"], "stage": stage, "regate_count": s["regate_count"],
                "reserved": s["reserved"], "held": s["held_by"] is not None, "state": s["state"],
                "stage_note": note,
                "uncertain_work": (wrow["id"] if wrow is not None and wrow["state"] == "uncertain"
                                   and wrow["kind"] in ("gate", "merge_prepare") else None)})
        landed_today = conn.execute(
            "SELECT COUNT(*) FROM merge_submission WHERE repo=? AND state='landed' AND substr(updated,1,10)=?",
            (key, now[:10])).fetchone()[0]
        team.append({"repo": key, "label": r["label"] or key,
                     "merge_executor": {"id": me, "name": ex_name(me),
                                        "state": executor_api.state_of(mrow, now) if mrow else "none",
                                        "last_beat": (mrow or {}).get("last_beat") or "", "uncertain": unc},
                     "landed_today": landed_today, "halted": team_queue._halted(conn, key), "submissions": items})

    others = []
    for ouid, u in users.items():
        if ouid == uid or u["disabled"]:
            continue
        pairs = [(e["id"], key) for e in people.list_executors(conn, owner=ouid) if not e["revoked_at"]
                 for key in _executor_repos(conn, e["id"], repo_rows)]
        sums = [personal(e, key) for e, key in pairs]
        if not sums:
            continue
        nexts = sorted(x["next_submit"] for x in sums if x["next_submit"])
        others.append({"user": u["name"] or u["github_login"], "ahead": sum(x["ahead"] for x in sums),
                       "next_submit": nexts[0] if nexts else None, "halted": any(x["halted"] for x in sums),
                       "queues": [{"executor": e, "repo": k, "halted": x["halted"]}
                                  for (e, k), x in zip(pairs, sums)]})
    return {"mine": mine, "team": team, "others": others}, raw


def team_state(conn, principal, now=None):
    """`GET /api/merge/state`(팀 모드)의 사전 — `_team_data` 의 앞 몫."""
    return _team_data(conn, principal, now)[0]


def handle_api_state(principal):
    """GET /api/merge/state — (code, json 문자열). 팀 모드만(개인 모드는 콘솔이 이 길로 보내지 않는다 — 옛 갈래 404)."""
    if not config.is_team():
        return _api_json(404, {"error": "잘못된 경로"})
    try:
        conn = tracker.connect()
        try:
            return _api_json(200, team_state(conn, principal))
        finally:
            conn.close()
    except sqlite3.Error as e:
        return _api_json(500, {"error": str(e)})


def _post_btn(action, token, label, ic, *, ghost=True, confirm=""):
    """경로 하나로 가는 단추 폼 — `_btn_form` 의 꼴(확인 문구 escape 포함)을 요청 id 밖 경로에 쓴다."""
    onsubmit = (' onsubmit="return confirm('
                + html.escape(json.dumps(confirm, ensure_ascii=False)) + ')"'
                if confirm else "")
    cls = "btn sm ghost" if ghost else "btn sm"
    return (f'<form action="{ui.esc(ui.base() + action)}" method="post" style="margin:0"{onsubmit}>'
            + ui.hidden("token", token)
            + f'<button type="submit" class="{cls}">{ui.icon(ic)} {label}</button></form>')


def _when(iso, now):
    """다음 제출 시각 글 — 오늘이면 `HH:MM`, 아니면 `MM-DD HH:MM`."""
    if not iso:
        return ""
    return iso[11:16] if iso[:10] == now[:10] else f"{iso[5:10]} {iso[11:16]}"


def _qs(**kw):
    return "?" + "&".join(f"{k}={urllib.parse.quote(str(v), safe='')}" for k, v in kw.items())


def _mine_card(token, m, rows, now):
    eid, key = m["executor"], m["repo"]
    reqs = ", ".join(f"큐 {i}" for i in m["requests"])
    nxt = ({"immediate": "머지 뒤 바로 제출", "manual": "손으로 제출"}.get(m["submit_mode"])
           or (f"다음 제출 {_when(m['next_submit'], now)}" if m["next_submit"] else "다음 제출 시각 없음"))
    out = [f'<div class="mq-srow"><span class="mq-sl"><b>{ui.esc(m["executor_name"])} · {ui.esc(key)}</b> · 아직 안'
           f' 올린 머지 {m["ahead"]}개' + (f"({ui.esc(reqs)})" if reqs else "") + f" · {ui.esc(nxt)}</span>"
           '<span class="mq-sr">'
           + _post_btn(f"/merge/submit{_qs(executor=eid, repo=key)}", token, "지금 제출", "upload", ghost=False)
           + "</span></div>"]
    if not m["docker_ok"]:
        out.append('<div class="mq-srow"><span class="mq-sl">이 실행기에서는 팀 게이트를 못 돌린다(도커 없음)</span></div>')
    auto_to = "0" if m["auto"] else "1"
    out.append(f'<div class="mq-srow"><span class="mq-sl">자동 처리 {"켜짐" if m["auto"] else "꺼짐 — 사람이 승인"}'
               '</span><span class="mq-sr">'
               f'<form action="{ui.esc(ui.base() + "/merge/auto" + _qs(executor=eid))}" method="post" style="margin:0">'
               + ui.hidden("token", token) + ui.hidden("to", auto_to)
               + f'<button type="submit" class="btn sm ghost">{"승인 대기로" if m["auto"] else "자동으로"}</button>'
               "</form></span></div>")
    if m["halted"]:
        out.append('<div class="mq-srow"><span class="mq-sl">⛔ 이 실행기의 개인 큐가 정지 상태다</span>'
                   '<span class="mq-sr">'
                   + _post_btn(f"/merge/resume{_qs(repo=key, executor=eid)}", token, "정지 해제", "play_arrow",
                               confirm="원인을 본 뒤 이 개인 큐를 다시 돌린다. 해제할까?")
                   + "</span></div>")
    for u in m["uncertain"]:
        what = (f"큐 {ui.esc(str(u['request']))} 머지" if u["kind"] == "merge_local"
                else "따라잡기" if u["kind"] == "submit_after" else "제출")
        out.append(f'<div class="mq-srow"><span class="mq-sl">확인 불가 — {what}(일 #{u["work"]})</span>'
                   '<span class="mq-sr">'
                   + _post_btn(f"/merge/work/{u['work']}/uncertain-clear", token, "확인 불가 풀기", "lock_open",
                               confirm="그 실행기의 체크아웃을 본 뒤 푼다 — 일은 취소되고 요청은 실패(재시도 가능)가"
                                       " 된다. 풀까?")
                   + "</span></div>")
    halted = "이 실행기의 개인 큐 정지" if m["halted"] else ""
    cards = "".join(_req_card(token, r, halted, superseded=bool(m_q.get("superseded")))
                    for r, m_q in zip(rows, m["queue"]))
    return '<div class="card mq-status">' + "".join(out) + "</div>" + cards


def _team_card(token, t, raw, principal, admin, now):
    import people
    me = t["merge_executor"]
    state = {"online": "온라인", "suspect": "응답 늦음", "offline": "꺼짐", "none": "없음"}.get(me["state"], me["state"])
    beat = f" — 마지막 맥박 {_when(me['last_beat'], now)}" if me["state"] != "online" and me["last_beat"] else ""
    unc = me["uncertain"]
    rows = [f'<div class="mq-srow"><span class="mq-sl"><b>머지 실행기 {ui.esc(me["name"] or "없음")}</b> · {state}{beat}'
            + (f" · 확인 불가 — 제출 #{ui.esc(str(unc['submission']))}(머지 실행기 장부를 기다림)" if unc else "")
            + '</span><span class="mq-sr">'
            + (_post_btn(f"/merge/team/uncertain-clear/{unc['work']}", token, "확인 불가 풀기", "lock_open",
                         confirm="착지 일을 취소하고 그 제출을 실패로 돌린다. 풀까?") if unc and admin else "")
            + "</span></div>",
            f'<div class="mq-srow"><span class="mq-sl">오늘 착지 {t["landed_today"]}회'
            + (" · ⛔ 팀 큐 정지" if t["halted"] else "") + '</span><span class="mq-sr">'
            + ((_post_btn(f"/merge/team/{t['repo']}/unhalt", token, "팀 큐 정지 해제", "play_arrow")
                if t["halted"] else
                _post_btn(f"/merge/team/{t['repo']}/halt", token, "팀 큐 정지", "pause",
                          confirm="이 저장소의 준비·착지를 멈춘다. 정지할까?")) if admin else "")
            + "</span></div>"]
    for s in t["submissions"]:
        text = STAGE_TEXT[s["stage"]] + (f" — {s['stage_note']}" if s["stage_note"] else "")
        if s["state"] == "waiting":
            text = "승인 대기 — " + text
        btns = []
        if admin and s["state"] == "waiting":
            btns.append(_post_btn(f"/merge/team/approve/{s['id']}", token, "승인", "check", ghost=False))
        if admin:
            btns.append(_post_btn(f"/merge/submissions/{s['id']}/unhold", token, "보류 풀기", "play_arrow")
                        if s["held"] else
                        _post_btn(f"/merge/submissions/{s['id']}/hold", token, "보류", "pause"))
        if admin and s["uncertain_work"]:
            btns.append(_post_btn(f"/merge/team/uncertain-clear/{s['uncertain_work']}", token, "확인 불가 풀기",
                                  "lock_open"))
        elif s["uncertain_work"] and s["stage"] == "submitter_offline" \
                and people.can_regate_submission(principal, raw["subs"][s["id"]]):
            # 확인 불가 게이트(그 단계는 submitter_offline)는 제출자도 다시 누른다(7.3, 룰링 T15b)
            btns.append(_post_btn(f"/merge/submissions/{s['id']}/uncertain-clear", token, "게이트 다시 누르기",
                                  "refresh"))
        if people.can_cancel_submission(principal, raw["subs"][s["id"]]):
            btns.append(_post_btn(f"/merge/submissions/{s['id']}/cancel", token, "제출 취소", "delete_outline",
                                  confirm=f"제출 #{s['id']} — 착지 전에 거둔다. 취소할까?"))
        rows.append(f'<div class="mq-srow"><span class="mq-sl"><b>제출 #{s["id"]}</b> · {ui.esc(s["by"])}'
                    + (f"({ui.esc(s['github'])})" if s["github"] else "") + f" · 커밋 {s['commits']} · "
                    + ui.esc(text) + '</span><span class="mq-sr">' + "".join(btns) + "</span></div>")
    if not t["submissions"]:
        rows.append('<div class="mq-srow"><span class="mq-sl">열린 제출이 없다</span></div>')
    return (f'<div class="card mq-status"><div class="card-head"><span class="card-title">팀 큐 · '
            f'{ui.esc(t["label"])}</span></div>' + "".join(rows) + "</div>")


def _halt_others_btn(token, q):
    """관리자의 남의 개인 큐 정지 단추(8.1 「관리자는 남의 큐 정지」, 룰링 T15c) — 푸는 것은 주인이라 해제 단추는 없다."""
    return _post_btn(f"/merge/halt{_qs(repo=q['repo'], executor=q['executor'])}", token,
                     f"{q['repo']} 정지", "pause",
                     confirm="이 사람의 개인 큐를 세운다 — 푸는 것은 주인이다. 정지할까?")


def handle_halt(form, repo="", executor=""):
    """`POST /merge/halt?repo=&executor=`(팀 모드만, 룰링 T15c) — 그 실행기의 개인 큐를 세운다(`halt_key(저장소, 실행기)`,
    결정 T3a). 관리자는 남의 큐에(이상한 제출을 쏟아내는 실행기, 8.1), 주인은 제 큐에. 권한은 콘솔이 쟀다
    (`TEAM_PERSONAL_QUEUE` 의 `halt` → `people.can_personal_queue`). 해제는 주인의 `/merge/resume` 이다."""
    import auth
    if not config.is_team() or not executor:
        return 400, ui.page("머지 큐", ui.alert("정지하지 못했다", "어느 실행기의 개인 큐인지 모른다", ""),
                            active="/merge"), ""
    if not _repo_known(repo, True):
        return 400, ui.page("머지 큐", ui.alert("정지하지 못했다", f"모르는 저장소다: {repo}", ""),
                            active="/merge"), ""
    try:
        conn = tracker.connect()
        try:
            key = merge_worker.halt_key(repo, executor)
            if not tracker.setting_get(conn, key, ""):
                tracker.setting_set(conn, key, f"{_who_label(conn, auth.current())} 가 세웠다 — 주인이 원인을 본 뒤 푼다")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("정지하지 못했다", str(e), ""), active="/merge"), ""
    return 200, "", "/merge"


def _render_team_page(token):
    """팀 모드 `/merge` — 「내 개인 큐」·「팀 큐」 두 칸과 남의 개인 큐 요약(하위 설계 4 의 8.3, 기능 최소)."""
    import auth
    import people
    principal = auth.current()
    now = _clock()
    try:
        conn = tracker.connect()
        try:
            state, raw = _team_data(conn, principal, now)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("머지 큐", ui.alert("조회 실패", str(e), ""), active="/merge")
    admin = people.can(principal, "team_merge.admin")
    body = ('<div class="card"><div class="card-head"><span class="card-title">내 개인 큐</span></div>'
            + ("" if state["mine"] else ui.empty("내 실행기에 묶인 저장소가 없다 — watchdog executor repo <경로>"))
            + "</div>")
    body += "".join(_mine_card(token, m, raw["queue"][(m["executor"], m["repo"])], now) for m in state["mine"])
    body += '<div class="card"><div class="card-head"><span class="card-title">팀 큐</span></div>' \
        + ("" if state["team"] else ui.empty("켜진 저장소가 없다")) + "</div>"
    body += "".join(_team_card(token, t, raw, principal, admin, now) for t in state["team"])
    if state["others"]:
        body += ('<div class="card mq-status"><div class="card-head"><span class="card-title">남의 개인 큐</span></div>'
                 + "".join(f'<div class="mq-srow"><span class="mq-sl">{ui.esc(o["user"])} · 안 올린 머지 {o["ahead"]}개'
                           + (f" · 다음 제출 {_when(o['next_submit'], now)}" if o["next_submit"] else "")
                           + (" · ⛔ 정지" if o["halted"] else "") + '</span><span class="mq-sr">'
                           + "".join(_halt_others_btn(token, q) for q in o["queues"] if admin and not q["halted"])
                           + "</span></div>"
                           for o in state["others"])
                 + "</div>")
    lands = sum(len([s for s in t["submissions"] if s["stage"] == "land_wait"]) for t in state["team"])
    subtitle = f'팀 큐 제출 {sum(len(t["submissions"]) for t in state["team"])}건 · 착지 대기 {lands}건'
    return ui.page("머지 큐", body, active="/merge", subtitle=subtitle, refresh=30)


# 팀 큐 단추 라우트(팀 모드만) — `team_post_route` 가 경로를 (동작, 인자)로 읽고, 진입 권한은 이 표다(`console.post_perm`).
# 대상 검사(누구 제출인가·누구 실행기의 일인가)는 `handle_team_post` 가 마저 한다.
TEAM_POST_PERMS = {
    "sub_cancel": "merge.own", "hold": "team_merge.admin", "unhold": "team_merge.admin",
    "halt": "team_merge.admin", "unhalt": "team_merge.admin", "approve": "team_merge.admin",
    "team_uncertain_clear": "team_merge.admin", "work_uncertain_clear": "merge.own",
    "sub_uncertain_clear": "merge.own",
}


def _num(text):
    return int(text) if text.isdecimal() and len(text) <= 9 else None


def team_post_route(path):
    """팀 큐 단추 경로 → (동작, 인자) 또는 None. `/merge/submissions/<n>/cancel|hold|unhold`,
    `/merge/team/<저장소>/halt|unhalt`, `/merge/team/approve/<n>`, `/merge/team/uncertain-clear/<일>`,
    `/merge/work/<일>/uncertain-clear`(개인 큐 확인 불가 — 그 실행기 주인),
    `/merge/submissions/<n>/uncertain-clear`(그 제출의 확인 불가 게이트 다시 누르기 — 제출자나 관리자, 룰링 T15b)."""
    parts = path.strip("/").split("/")
    if len(parts) != 4 or parts[0] != "merge":
        return None
    _m, a, b, c = parts
    if a == "submissions" and _num(b) is not None and c in ("cancel", "hold", "unhold", "uncertain-clear"):
        return {"cancel": "sub_cancel", "uncertain-clear": "sub_uncertain_clear"}.get(c, c), _num(b)
    if a == "work" and _num(b) is not None and c == "uncertain-clear":
        return "work_uncertain_clear", _num(b)
    if a == "team" and b in ("approve", "uncertain-clear") and _num(c) is not None:
        return ("approve" if b == "approve" else "team_uncertain_clear"), _num(c)
    if a == "team" and b and c in ("halt", "unhalt"):
        return c, b
    return None


def _who_label(conn, principal):
    import people
    uid = getattr(principal, "user_id", None)
    row = people.get(conn, uid) if uid is not None else None
    return (row["name"] or row["github_login"]) if row is not None else "?"


def _team_refuse(code, title, msg):
    return code, ui.page("머지 큐", ui.alert(title, msg, "")
                         + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""


def handle_team_post(op, arg, principal):
    """팀 큐 단추 한 건 → (code, body, loc). 진입 권한(`TEAM_POST_PERMS`)은 콘솔이 쟀다 — 여기서는 대상을 잰다(못 하면
    `auth.Forbidden` → 403). 성공은 `/merge` 로 302, 없는 대상은 404, 상태가 맞지 않으면 409 화면."""
    import auth
    import people
    import repos
    import team_queue
    conn = tracker.connect()
    try:
        by = _who_label(conn, principal)
        if op in ("sub_cancel", "hold", "unhold"):
            sub = tracker.sub_get(conn, arg)
            if sub is None:
                return _team_refuse(404, "제출이 없다", f"제출 #{arg}")
            if op == "sub_cancel":
                if not people.can_cancel_submission(principal, sub):
                    raise auth.Forbidden("merge.own")
                try:
                    ok = team_queue.cancel(conn, arg, by)
                except team_queue.Conflict as e:
                    return _team_refuse(409, "취소하지 못했다", str(e))
            elif op == "hold":
                ok = team_queue.hold(conn, arg, principal.user_id)
            else:
                ok = team_queue.unhold(conn, arg)
        elif op in ("halt", "unhalt"):
            if repos.get(conn, arg) is None:
                return _team_refuse(404, "모르는 저장소다", arg)
            (team_queue.halt if op == "halt" else team_queue.unhalt)(conn, arg, by)
            ok = True                                    # 이미 그 상태면 그대로 — 사람이 바란 상태다
        elif op == "sub_uncertain_clear":
            sub = tracker.sub_get(conn, arg)
            if sub is None:
                return _team_refuse(404, "제출이 없다", f"제출 #{arg}")
            if not people.can_regate_submission(principal, sub):
                raise auth.Forbidden("merge.own")
            row = work._get(conn, sub["work_id"]) if sub["work_id"] else None
            if row is None or row["kind"] != "gate" or row["state"] != "uncertain":
                return _team_refuse(409, "다시 누를 게이트가 없다", f"제출 #{arg} 의 게이트가 확인 불가가 아니다")
            ok = team_queue.clear_uncertain(conn, row["id"], by)
        elif op == "approve":
            if tracker.sub_get(conn, arg) is None:
                return _team_refuse(404, "제출이 없다", f"제출 #{arg}")
            ok = team_queue.approve(conn, arg, by)
        else:
            row = work._get(conn, arg)
            if row is None:
                return _team_refuse(404, "일이 없다", f"일 #{arg}")
            kinds = (team_queue.TEAM_UNCERTAIN_KINDS if op == "team_uncertain_clear"
                     else team_queue.PERSONAL_UNCERTAIN_KINDS)
            if row["kind"] not in kinds:
                return _team_refuse(409, "여기서 풀 일이 아니다",
                                    f"일 #{arg} 은 {row['kind']} 다 — 팀 큐 일은 관리자가, 개인 큐 일은 그 실행기"
                                    " 주인이 푼다")
            if op == "work_uncertain_clear" and not people.can_personal_queue(
                    principal, people.executor_get(conn, row["executor_id"]), "uncertain_clear"):
                raise auth.Forbidden("merge.own")
            ok = team_queue.clear_uncertain(conn, arg, by)
    finally:
        conn.close()
    if not ok:
        return _team_refuse(409, "바꾸지 못했다", "그 사이 상태가 바뀌었거나 지금 상태에서는 할 수 없는 동작이다")
    return 200, "", "/merge"


# 팀 모드의 요청 단추(`/merge/<id>/<동작>`) → 그 요청 실행기 개인 큐의 동작(`people.can_personal_queue`, 8.1 첫 두 줄).
# 승인·처리·깨우기는 주인의 판단이라 세션 토큰에 열지 않는 동작(자동 승인·재시도)으로 잰다.
_REQUEST_QUEUE_ACTION = {"cancel": "cancel", "retry": "retry", "dismiss": "dismiss",
                         "uncertain-clear": "uncertain_clear", "approve": "auto", "run": "retry", "kick": "retry"}


def request_action_allowed(path, principal):
    """팀 모드 `POST /merge/<id>/<동작>` 의 대상 검사 — 그 요청 실행기의 주인이면 True. 요청 단추 경로가 아니거나 없는
    요청이면 True(핸들러가 404·거절을 말한다)."""
    rid, action = parse_merge_path(path)
    if rid is None or action not in _REQUEST_QUEUE_ACTION:
        return True
    import people
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
        if row is None:
            return True
        ex = people.executor_get(conn, row.get("executor")) if row.get("executor") else None
        return people.can_personal_queue(principal, ex, _REQUEST_QUEUE_ACTION[action])
    finally:
        conn.close()
