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
import contextlib
import html
import json
import os
import re
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse

import autorepair    # 자동 수리 이슈 줄(이슈 #20277) — autorepair 는 이 모듈을 안 부르고 batch 는 함수 안에서만 부른다
import batch
import cache
import claude_run
import config
import linewords
import defaults    # 설정 칸의 값은 차례(잠금·내 값·팀 기본값)를 지켜 읽고 쓴다(이슈 #20575)
import deploymark   # 배포 표 읽기·판정(이슈 #2298) — deploymark 는 config 만 부른다
import dispatch
import farside
import fetchstate  # 받기 번호·상태(이슈 #1374) — fetchstate 는 merge_queue 를 머리에서 import 하지 않는다
import flow_view     # 머지 띠 그림(이슈 #1082) — flow_view 는 ui 만 import 한다
import gatelog
import gitlog
import launchmode     # 사람 승인 없는 머지 막이(이슈 #20611) — launchmode 는 이 모듈을 안 부른다
import links
import mainfix        # 마지막 전체 시험 기록(이슈 #20277) — mainfix 는 config·deploymark·tracker 만 부른다
import merge_band    # 머지 진행 띠 자리·도는 줄(이슈 #1217 마크 2) — merge_band 는 이 모듈을 함수 안에서만 부른다
import merge_halts    # 오늘 정지 집계 한 줄(이슈 #20102) — merge_halts 는 config·merge_worker·tracker 만 부른다
import merge_lane    # 머지 큐 줄 판 단계(이슈 #2413 판 3) — merge_lane 은 이 모듈·merge_rows 를 import 하지 않는다
import merge_predict  # 등록 전 대기열 충돌 예측(이슈 #1539) — merge_predict 는 tracker·config 만 부른다
import merge_progress
import merge_rows_view  # 머지 큐 행·줄·절 그리기(이슈 #2413) — merge_queue 를 import 하지 않는다
import merge_worker
import mergehome     # 저장소의 집이 다른 PC 면 거기에 시킨다(이슈 #20676)
import movedrow      # 다른 PC 로 옮겨 간 회차(이슈 #20676) — movedrow 는 함수 안에서만 다른 모듈을 부른다
import mirror        # PC 이름의 꼴(이슈 #20676) — mirror 는 이 모듈을 안 부른다
import notify
import pcmark
import pan_ledger   # 판 번호 검사·승계(이슈 #1779) — pan_ledger 는 tracker·config·gitlog 만 부른다
import redfollow     # 상한에 닿은 요청이 어디까지 갔나(이슈 #20837) — redfollow 는 이 모듈을 함수 안에서만 부른다
import scope  # 알림 주소에 저장소 낱말을 잇는다(판 6) — scope 는 config 만 부른다
import sessguard     # 수리 세션이 살았나(이슈 #1217 마크 1) — sessguard 는 이 모듈을 안 부른다
import sessionlist   # 끝난 수리 세션의 잡 상태(이슈 #20030) — sessionlist 는 이 모듈을 안 부른다
import textlinks
import tracker
import transcript    # 수리 세션 대화 기록 자리(이슈 #20030)
import ui
import view   # 팀이 잠근 칸의 손잡이 곁 링크(이슈 #20575) — view 는 표준 라이브러리만 싣는다
import work          # 확인 불가 일 읽기(이슈 #2413 판 2) — work 는 표준 라이브러리만 부른다
from config import OPS_SVC_BASE
import wdhome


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
    실패한다."""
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
    later = []
    token = merge_worker._FAR_LATER.set(later)
    watching = merge_worker._WATCH.set(merge_worker._watching(_repo_of(row)))
    try:
        if why := mergehome.not_here(_repo_of(row)):
            return False, why
        # 머지 한 건이 `merge_local` 일 하나다(팀 콘솔 P2) — 워커(`drain`)와 같은 길이다.
        ok, summary, _verdict = merge_worker.run_local(row)
    finally:
        merge_worker._FAR_LATER.reset(token)
        merge_worker._WATCH.reset(watching)
        lock.close()
    merge_worker._tidy_later(later)
    return ok, summary


# `spawn_worker` 가 자식에게 넘길 환경변수 접두. **콘솔의 환경을 그대로
# 물려주던 자리를 대신한다** — `systemd-run` 은 호출자 환경을 안 물려주고
# 사용자 매니저의 환경에서 시작하므로, 옮기지 않으면 `console.service` 가
# 주던 `WATCHDOG_RELAY_SSH`·jira-cred·테스트의 `WATCHDOG_TRACKER_DB` 가
# 통째로 사라진다(그 결손은 조용하다 — 워커는 그냥 다른 DB 를 본다).
_SPAWN_ENV_PREFIXES = ("WATCHDOG_", "OPS_SVC_", "JIRA_")

# 워커 transient 유닛의 런타임 상한(이슈 #708). 코드가 git·게이트·배포에 각자
# 시간을 끊어 두지만 그 밖에서 걸리면 유닛이 무한히 남는다 — 이 값은 그 합이
# 아니라 "진짜 hang" 을 거두는 안전망이다. **`systemd/merge-worker.service.in` 의
# `TimeoutStartSec` 과 같은 값**이어야 timer 진입점과 발사 진입점의 안전망이
# 갈리지 않는다(테스트가 둘을 대조한다). 2026-09-21~10-07 발사 169회 중 가장
# 긴 것이 17.8분이었다. 이슈 #1538 뒤로 `--tick` 은 보통 저장소마다 워커를 띄우고 곧 끝나지만, 띄우기에
# 실패하면 그 자리에서 drain 을 돌므로(옛 동작) 유닛의 상한 근거는 그대로다.
WORKER_RUNTIME_MAX = "90min"

# systemd 사용자 인스턴스가 없는 자리에서 떼어 띄운 워커의 출력(이슈 #20089, `_spawn_detached`).
SPAWN_LOG_PATH = wdhome.path("merge-worker.log")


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
    지연뿐이다.

    **systemd 사용자 인스턴스가 아예 없는 자리**(`bin/install --no-systemd` — 컨테이너·WSL, 이슈 #20089)만은
    `_spawn_detached` 로 떼어 띄운다. 판별은 실패 뒤가 아니라 띄우기 **앞**에서 `claude_run.systemd_user_ok()`
    하나로 한다 — 있는 자리에서 유닛 기동이 실패하면 위 말대로 False 다. 없는 자리엔 떼어 낼 유닛도
    `merge-worker.timer` 도 없어서, False 로 두면 머지가 영영 안 돈다.

    **저장소의 집이 다른 PC 면 거기에 시킨다**(이슈 #20676, `mergehome.spawn`). 갈림은 여기 하나다. 그 PC 가 안 닿으면 False 이고, 5분
    점검이 닿을 때까지 다시 부른다."""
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
    try:
        pc = mergehome.where(repo)
        why = "" if pc is None else mergehome.spawn(repo, pc)
    except farside.Trouble as e:
        pc, why = "", e.why
    if pc is None:
        return spawn_here(repo)
    if why:
        print(f"merge_queue.spawn_worker: {repo} — {why}"[:600], file=sys.stderr, flush=True)
    return not why


def spawn_here(repo):
    """이 PC 에 그 저장소의 워커를 띄운다 → 떴나. 집인지 묻지 않는다 — `spawn_worker` 와 집에서 도는 부탁(`mergehome.do_spawn`)이 부른다."""
    return _spawn_unit("--drain", "--repo", repo)


def spawn_owed():
    """집이 작업자인 저장소의 뒷일(`mergehome.pay`)을 할 프로세스를 띄운다 → 떴나. 콘솔을 다시 띄워도 안 끊기게 따로 돈다."""
    return _spawn_unit("--owed")


def spawn_deployed():
    """**배포본의** 워커로 5분 점검 한 번을 지금 띄운다 → 떴나. 배포 전의 코드로 도는 쪽(`main-check`)이 부른다 — 제 자리의 워커를 띄우면 배포를
    막아 둔 바로 그 코드가 운영에서 머지하고 배포한다. 배포 자리를 안 쓰는 관제소는 제자리가 곧 운영이다."""
    dst = deploymark.deploy_dir()
    if dst and not os.path.isfile(os.path.join(dst, "merge_worker.py")):
        return False
    return _spawn_unit("--tick", workdir=dst)


def _spawn_unit(*args, workdir=""):
    workdir = workdir or os.path.dirname(os.path.abspath(__file__))
    worker = os.path.join(workdir, "merge_worker.py")
    if not claude_run.systemd_user_ok():
        return _spawn_detached(workdir, [sys.executable, worker, *args])
    argv = ["systemd-run", "--user", "--collect",
            f"--working-directory={workdir}",
            f"--property=RuntimeMaxSec={WORKER_RUNTIME_MAX}"]
    for k, v in sorted(os.environ.items()):
        if k.startswith(_SPAWN_ENV_PREFIXES):
            argv.append(f"--setenv={k}={v}")
    argv += ["--", sys.executable, worker, *args]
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


def _spawn_detached(workdir, argv, *, log_path=None, who="merge_queue.spawn_worker"):
    """systemd 사용자 인스턴스가 없는 자리의 분리 발사(이슈 #20089) — `spawn_worker` 와 저장소 선언 작업
    (`batch._spawn_repo_job`)이 함께 쓴다. `log_path` 를 안 주면 `SPAWN_LOG_PATH`, `who` 는 실패 줄의 머리다.

    `start_new_session=True` 로 콘솔의 세션·프로세스 그룹에서 떼어 콘솔 종료 신호(Ctrl+C·SIGHUP)가 안 닿게 한다.
    cgroup 은 못 떼지만(#705) 이 자리엔 콘솔을 거두는 유닛 자체가 없으니 그 창도 없다. 환경은 콘솔의 것을 통째로
    물려준다 — 유닛 길이 `_SPAWN_ENV_PREFIXES` 로 옮기는 값을 모두 포함한다. 작업 폴더·argv 는 유닛 길과 같다.
    출력은 `SPAWN_LOG_PATH` 에 이어 쓴다(유닛 길의 journal 자리). **`RuntimeMaxSec` 대신은 없다** — 걸린 워커는
    사람이 끈다(코드 안의 git·게이트 시간 상한은 그대로 돈다). 기다리지 않는다 — 버린 `Popen` 은 CPython 이
    다음 `Popen` 때 거둔다(`subprocess._cleanup`)."""
    log_path = log_path or SPAWN_LOG_PATH
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "ab") as log:
            subprocess.Popen(argv, cwd=workdir, stdin=subprocess.DEVNULL, stdout=log,
                             stderr=subprocess.STDOUT, start_new_session=True)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"{who}: 떼어 띄우기 실패(systemd 사용자 인스턴스 없음) — "
              f"{e.__class__.__name__}: {e}"[:600], file=sys.stderr, flush=True)
        return False
    return True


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


def _branch_elsewhere(repo, branch, pc=""):
    """`repo` 밖의 등록 저장소 중 그 PC 의 `branch` 가 「있다」로 재지는 키들 — 「못 쟀다」는 안 센다."""
    return [key for key, other in config.MERGE_REPOS.items()
            if key != repo and merge_predict.branch_state(
                os.path.expanduser(other.get("path") or ""), branch, pc=pc)[0] == "present"]


def _absent_branch_text(iid, repo, spec, branch, pan=0, pc=""):
    """그 저장소에 없는 브랜치의 거절 글(이슈 #1709) — 다른 등록 저장소에 있으면 그 키로 다시 등록하라고 한다.

    다른 저장소도 「없다」/「못 쟀다」를 가른다 — 「있다」인 키만 안내한다. 거절 갈래에서만 도는 git 이라 등록 경로의
    벽시계는 늘지 않는다."""
    elsewhere = _branch_elsewhere(repo, branch, pc)
    head = f'등록하지 않았다 — {pc and pc + " 의 "}{spec["label"]}({repo}) 에 브랜치 {branch} 가 없다'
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


def _request_pan(conn, issue_row, branch, pan, pc=""):
    """등록할 판 번호 → (판 번호, 로그 꼬리). 준 판이 장부에 없으면 (None, "").

    `pan` 을 줬으면 이슈 본문 장부에 그 판이 있어야 한다. 안 줬으면 같은 (이슈, 브랜치, 그 PC) 의 가장 최근 행이 `failed`
    이고 판 번호가 있을 때 그 번호를 물려받는다 — 수리 세션이 `--pan` 을 빼먹고 다시 올려도 착지가 판을 닫는다.
    물려받은 번호는 장부를 다시 재지 않는다(착지 때 판이 없으면 「끝남을 못 씀」 줄이 남는다 — 수리 재등록을 막지
    않는다)."""
    iid = issue_row["id"]
    if pan:
        k = int(pan)
        pans = pan_ledger.parse_ledger(issue_row["body"] or "") or []
        return (k, "") if any(p.k == k for p in pans) else (None, "")
    last = conn.execute("SELECT * FROM merge_request WHERE issue_id=? AND branch=? AND pc=? ORDER BY id DESC LIMIT 1",
                        (iid, branch, pc)).fetchone()
    if last is not None and last["state"] == "failed":
        k = pan_ledger.row_pan(last)
        if k > 0:
            return k, f" · 판 {k} 번호를 큐 {last['id']} 에서 물려받음"
    return 0, ""


def _open_elsewhere(conn, repo, branch, pc):
    """이름이 같은 다른 PC 의 요청이 열려 있어 못 올린다는 글, 없으면 "" — 그 PC 가 안 돌아오면 그 요청은 저절로 안 끝난다(이슈 #20676)."""
    marks = ",".join("?" * len(tracker.MERGE_OPEN_STATES))
    r = conn.execute(f"SELECT id, pc FROM merge_request WHERE repo=? AND branch=? AND pc!=? AND state IN ({marks})",
                     (repo, branch, pc, *tracker.MERGE_OPEN_STATES)).fetchone()
    if r is None:
        return ""
    return (f"등록하지 않았다 — 같은 이름의 요청이 먼저 열려 있다: 큐 {r['id']}({r['pc'] or '관제소 PC'} 의 브랜치 {branch}). 그것이 끝난 뒤 다시 "
            f"부른다. 안 올릴 것이면 사람이 {OPS_SVC_BASE}/merge 에서 큐 {r['id']} 을 취소한다")


def _stale_prefix_refusal(conn, iid, repo, path, spec, branch, pc=""):
    """팀으로 올린 이슈의 팀 레포 브랜치에 옛 개인 번호 접두 `[#옛]` 커밋이 남았으면 거절 글(이슈 #20080) — 팀원 PC 에서는 그
    번호가 다른 이슈를 가리킨다. 팀 레포가 아니거나 올려서 생긴 이슈가 아니면 빈 값. git 을 못 읽으면 막지 않는다(stderr 한 줄)."""
    import teamrange
    if not teamrange.joined(conn):          # 합류 안 한 콘솔은 팀 모듈(`teamsync` 를 싣는 `teampromote`)을 싣지 않는다
        return ""
    if not conn.execute("SELECT 1 FROM repo WHERE key=? AND team=1", (repo,)).fetchone():
        return ""
    import commitfix
    import teampromote
    old = teampromote.promoted_from(conn, iid)
    if old is None:
        return ""
    try:
        stale = commitfix.stale_commits(path, spec["base"], merge_predict.ref(branch, pc) if pc else branch, old)
    except commitfix.CommitFixError as e:
        print(f"merge_queue: 옛 번호 접두 점검을 못 했다 — {e}", file=sys.stderr)
        return ""
    if not stale:
        return ""
    return (f"브랜치 {branch} 에 옛 번호 접두 [#{old}] 커밋이 {len(stale)}건 남았다 — 팀원 PC 에서 다른 이슈에 붙는다. "
            f"워크트리에서 commit-renumber {old} {iid} 로 고친 뒤 다시 등록하라")


UNKNOWN_PC = "부른 세션이 어느 PC 에서 도는지 몰라 등록하지 않았다 — 같은 이름의 브랜치가 PC 마다 다를 수 있다"


def caller_pc(told_pc):
    """머지 요청이나 머지를 기다리는 후속(`issue-followup --wait-merge`)을 부른 명령이 있는 PC → `(PC, 거절할 글)`. 관제소 PC 면 빈 글이다(이슈
    #20676). 이것이 그 브랜치가 어느 PC 의 것인지를 정하니 짐작하지 않는다. `told_pc` 는 명령이 머리로 댄 제 PC 다(`config.here_headers`): 등록된
    작업자의 이름, 관제소 PC 면 `dispatch.CONSOLE_PC`. 안 댔으면 부른 세션(출처 머리)이 어디 있나로 가리고, 이 PC 라는 것도 흔적이 있어야 한다.
    관제소 PC 라면서 다른 PC 의 세션이면 어느 쪽인지 모르는 것이다. 다른 PC 가 없으면(`sessguard.has_far`) 묻지 않는다."""
    here = told_pc in (dispatch.CONSOLE_PC, mirror.LOOP)
    if told_pc and not here:
        return (told_pc, "") if _worker_pc(told_pc) else ("", UNKNOWN_PC)
    sid = tracker._src_now()[2]
    try:
        if not sessguard.has_far():
            return "", ""
        pc = sessguard.elsewhere(bg=sid)
    except sessguard.RegistryError as e:
        return "", f"{UNKNOWN_PC}({e})"
    if pc:
        return ("", f"{UNKNOWN_PC}(명령은 관제소 PC 에서 돌았는데 그 세션은 {pc} 의 것이다)") if here else (pc, "")
    if here or sid and (sessguard.alive_here(bg=sid) or dispatch._job_dir_exists(sid)):
        return "", ""
    return "", UNKNOWN_PC


def _worker_pc(name):
    """등록된 작업자 PC 의 이름인가. 못 읽으면 아니다."""
    import showreg
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return showreg.worker_pc(conn, name)
    except sqlite3.Error:
        return False


def shown_for(repo_path, branch):
    """관제소 PC 에서 부른 요청의 `branch` 가 모음이 옮겨 놓은 작업자의 것이면 `(그 PC, "")`, 관제소 PC 의 것이면 `("", "")`(이슈 #20676). 옮겨
    놓은 것은 사본이라 원천의 새 커밋을 모른다. 옮길 때 적은 값(`refs/pc/<PC>/shown/`) 그대로이고 여기의 워크트리에 안 펴져 있을 때만 그렇다.
    그런 PC 가 둘이거나 못 읽었으면 `("", 거절할 글)`. 다른 PC 가 없으면(`sessguard.has_far`) git 을 안 부른다."""
    import farside
    import gather
    import showreg
    try:
        if not sessguard.has_far():
            return "", ""
        refs = gather._refs(repo_path, f"refs/heads/{branch}", f"refs/pc/*/shown/{branch}")
        tip, tail = refs.get(f"refs/heads/{branch}"), f"/shown/{branch}"
        names = sorted(r[8:-len(tail)] for r, sha in refs.items() if r.startswith("refs/pc/") and r.endswith(tail) and tip and sha == tip)
        if names:
            with contextlib.closing(tracker.connect()) as conn:
                names = [n for n in names if showreg.worker_pc(conn, n)]
        if not names or branch in gather._out(repo_path):
            return "", ""
    except (sessguard.RegistryError, farside.Trouble, sqlite3.Error) as e:
        return "", f"브랜치 {branch} 가 어느 PC 의 것인지 못 읽었다({e})"
    if len(names) > 1:
        return "", f"브랜치 {branch} 가 어느 PC 의 것인지 모른다 — {' 와 '.join(names)} 에 같은 이름으로 있다. 그 브랜치를 만든 PC 에서 부른다"
    return names[0], ""


ASK_PULL_SEC = 10          # 요청을 받으며 다른 PC 의 브랜치를 받는 초 — 명령은 30초를 기다리고 충돌 예측이 15초까지 쓴다


def pull_branch(repo, pc, branch):
    """다른 PC 의 그 브랜치를 지금 받는다 → `("present", "")` · `("absent", 까닭)`(닿았고 없다) · `("unknown", 까닭)`(못 받았다)."""
    import farside
    import gather
    try:
        gather.pull(repo, pc, branch, sec=ASK_PULL_SEC)
    except farside.Gone as e:
        return "absent", e.why
    except farside.Away as e:
        return "unknown", f"{pc} 에 닿지 않아 브랜치 {branch} 를 못 받았다{'' if e.why.endswith('닿지 않는다') else f'({e.why})'}. 이어진 뒤 다시 부른다"
    except farside.Trouble as e:
        return "unknown", f"{pc} 에서 브랜치 {branch} 를 못 받았다({e.why}). 잠시 뒤 다시 부른다"
    except Exception as e:  # noqa: BLE001 — 무엇으로 졌든 못 받은 것이다
        return "unknown", f"{pc} 에서 브랜치 {branch} 를 못 받았다({e.__class__.__name__}: {e})"
    return "present", ""


def handle_request_api(iid, branch, green, repo=None, mode="", pan="", told_pc=""):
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

    **등록 전에 대기열 충돌을 예측한다**(이슈 #1539, `merge_predict`) — 같은 저장소의 앞선 열린 요청을 큐 순서로
    쌓은 위에 이 브랜치를 얹어 본다. 충돌이 예측되면 행을 만들지 않고 409 로 상대와 파일, 고를 길(`--wait`·
    `--anyway`)을 돌려준다 — 워커 차례에 지고 수리 세션이 지금 base 에만 맞춰 풀면 앞선 요청이 착지한 뒤 또 진다
    (2026-11-06 큐 1272·1275·1280). 예측이 실패하거나 시간을 넘기면 막지 않고 예전처럼 등록한다. `mode` 는
    `REQUEST_MODES` 다.

    `pan` 은 이 머지가 끝내는 판 장부의 판 번호다(이슈 #1779, `--pan`) — 1 이상 정수 글자만 받고(그 밖 400), 이슈
    본문 장부에 그 판이 없으면 409 다. 착지하면 머지 워커가 그 판에 끝남을 적는다. 없이 온 요청은 같은 (이슈, 브랜치)
    의 가장 최근 행이 실패이고 판 번호가 있으면 그 번호를 물려받는다(수리 세션의 재등록).

    이슈의 방향이 사람 승인을 받는 것이면(이슈 #20611) 승인 없는 등록은 409 와 승인을 청할 명령이다(`launchmode.refusal`). 방향이
    빈 이슈를 세션이 등록하면 그 세션이 발사된 이슈의 방향으로 본다(`launchmode._gate`).

    **그 브랜치는 부른 PC 의 것이다**(이슈 #20676, `caller_pc`, `told_pc` 는 `config.PC_HEADER` 머리). 관제소 PC 에서 불렀어도 모음이 옮겨
    놓은 작업자의 브랜치면 그 PC 의 것이다(`shown_for`). 어느 PC 인지 모르면 예측만 묻는
    것까지 409 다. 다른 PC 면 거기서 그 브랜치를 받은 뒤 아래의 검사를 받아 둔 것(`refs/pc/<PC>/heads/`)으로 돌고 행의 `pc` 에 적는다. 못
    받으면 409 이고 아무것도 안 남긴다. 저장소를 안 댄 요청은 기본 저장소로 눕히지 않는다 — 옛 명령이 그렇게 보낸다."""
    pc, why = caller_pc(told_pc)
    if why:
        return 409, why
    if pc and not repo:
        return 400, f"어느 저장소의 브랜치인지 안 댔다 — 등록하지 않았다. {pc} 의 관제소 코드가 낡았는지 보고, --repo <키> 를 준다"
    mode = mode or ""
    if mode not in REQUEST_MODES:
        return 400, f"모르는 mode 다: {mode} — check · anyway · wait 중 하나거나 비워라"
    pan = pan or ""
    if pan and not (re.fullmatch(PAN_RE, pan) and int(pan) >= 1):     # 자리 상한이 먼저다 — 긴 글자의 int() 는 ValueError
        return 400, f"판 번호는 1 이상 정수다(6자리까지): {pan[:20]!r}"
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
            # 팀 레포 머지는 팀 이슈에만(이슈 #2294 판 C 작업 13) — 쓰기 전에 거절한다. 합류 안 한 DB 는 `teamsync` 를
            # 싣지 않는다(값싼 합류 판정이 먼저).
            import teamrange
            if teamrange.joined(conn):
                import teamsync
                why = teamsync.merge_refusal(conn, iid, repo)
                if why:
                    return 400, why
            row = tracker.get(conn, iid)
            if row is None:
                return 404, f"없는 이슈다: #{iid}"
            path = os.path.expanduser(spec.get("path") or "")
            if not pc:
                pc, why = shown_for(path, branch)
                if why:
                    return 409, f"등록하지 않았다 — {why}"
            if mode != "check":
                # 사람 승인 없이는 등록하지 않는 방향(이슈 #20611) — 행·로그·알림을 남기지 않는다. 예측만 묻는 것은 막지 않는다.
                # 승인은 한 PC 의 브랜치에 받은 것이라 PC 를 정한 뒤에 묻는다(이슈 #20676).
                why = launchmode.refusal(conn, iid, repo, branch, pc)
                if why:
                    return 409, why
            title = row["title"]
            track = _track_kind(conn, iid, row)
            pan_k, inherited = _request_pan(conn, row, branch, pan, pc)
            if pan_k is None:
                return 409, f"판 장부에 판 {int(pan)} 가 없다 — 장부를 먼저 등록하라"
            # 한 줄 정규화 — merge_req_create 내부 정규화와 같은 값으로 로그를
            # 남기기 위해 진입점에서도 한 번 접는다(raw curl 다줄 입력 대비).
            green = " ".join((green or "").split())
            # 그 저장소에 브랜치가 없으면 행·로그·알림 없이 거절한다(이슈 #1709) — 예측 오류로 접고 등록하면 오판별이
            # 워커 차례에서야 「브랜치가 없다」로 드러난다(큐 37·524·916·1081·1360·1426). 못 쟀으면 지금처럼 간다.
            if pc:
                state, why = pull_branch(repo, pc, branch)
                if state == "absent":
                    return 400, _absent_branch_text(iid, repo, spec, branch, pan_k, pc)
                if why:
                    return 409, f"등록하지 않았다 — {why}"
            state, head_sha = merge_predict.branch_state(path, branch, **({"pc": pc} if pc else {}))
            if state == "absent":
                return 400, _absent_branch_text(iid, repo, spec, branch, pan_k, pc)
            if pc and not head_sha:
                return 409, f"등록하지 않았다 — {pc} 에서 받은 브랜치 {branch} 의 끝을 못 읽었다. 잠시 뒤 다시 부른다"
            why = _stale_prefix_refusal(conn, iid, repo, path, spec, branch, pc)
            if why:
                return 400, why
            head_sha, pred = merge_predict.for_request(conn, repo, spec, branch, head=head_sha)
            if mode == "check":
                # 예측만 — 행·로그·알림 어느 것도 안 남긴다(수리 세션이 풀기 전에 묻는 자리다). 큐가 서 있으면 그
                # 사실을 한 줄 더한다(이슈 #1860) — 수리 세션이 「사용자가 할 일 없음」 으로 보고하고 멈추지 않게.
                return 200, merge_predict.detail_text(pred) + _halt_line(conn, repo)
            if pred["status"] in ("queue_conflict", "base_conflict") and mode != "anyway":
                return _blocked_by_prediction(conn, row, branch, pred, mode, repo, pan_k)
            rid = tracker.merge_req_create(conn, iid, branch, green, repo=repo, head_sha=head_sha, pan=pan_k, pc=pc)
            if rid is None:
                other = _open_elsewhere(conn, repo, branch, pc)
                if other:
                    return 409, other
                return 400, (
                    "등록하지 못했다 — 브랜치 형식(-로 시작 금지)·"
                    f'{spec["base"]} 과 동일·빈 --green(검증 증적 필수)·같은 '
                    "저장소 같은 브랜치의 대기 중복 중 하나다")
            # 설정 기본값도 "1"(자동) — merge.auto 를 아직 아무도 안 건드린
            # 새 설치에서도 #107 이 남긴 벽이 다시 서지 않는다.
            auto = defaults.raw(conn, "merge.auto") == "1"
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
            moved = launchmode.tip_note(conn, iid, repo, branch, head_sha, pc)
            if moved:
                tracker.add_log(conn, iid, moved)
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
                    url=scope.list_url(f"{OPS_SVC_BASE}/merge", repo), issue_id=iid,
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
        if far := mergehome.stuck(repo):
            return 200, (head + f"⛔ 다만 {far} — 그 PC 가 이어지면 5분 안에 저절로 돈다. 바로 처리되지 않으니 기다리지 마라" + tail)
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
    그 요청이 머지되면 워커의 머지 재개(`batch.resume_on_merge`)가 이 이슈를 깨운다(이슈 #2360) — 산 세션이면 그 세션에 글을 넣고(이슈 #2371),
    없으면 세션을 다시 띄운다. 새로 뜬 세션이 할 일은 발사
    프롬프트의 로그 창에 실리는 `[머지 충돌 예측 — 대기]` 줄이 말한다. 나머지는 로그 한 줄 + 409 다 — 로그를 남기는
    이유는 같다: 이 응답을 받은 세션이 끝난 뒤 다음에 뜨는 세션이 왜 등록이 안 됐는지 읽어야 한다.

    이 이슈가 이미 `done` 이면 **다시 연다** — 머지 재개는 열린 이슈만 깨우고(`batch.merge_waiters`), 충돌 수리 세션은
    대개 닫힌 이슈 위에서 뜬다(등록이 곧 인계라 세션이 등록 직후 닫는다 — 11-06 #1524 실측). 다시 열지 않으면 연속 수리의
    실제 자리에서 `--wait` 가 늘 거절된다. 머지가 아직 안 끝났으니 열림이 사실이기도 하다. 선행 쪽은 `done` 이어도
    건다(`allow_done`): 기다릴 상대 이슈도 같은 이유로 대개 이미 `done` 이다."""
    import issues     # 지연 import — `_track_kind` 와 같은 자리
    iid = row["id"]
    target = merge_predict.wait_target(pred, iid) if pred["status"] == "queue_conflict" else None
    halt = _halt_line(conn, repo)
    if mode == "wait" and target is not None and halt and merge_worker._halt_issue(conn, repo) == iid:
        # 이 이슈가 세운 정지 아래의 대기는 교착이다(이슈 #1860, 11-16 #1789 실측 1시간) — 기다릴 상대는 이 정지
        # 때문에 안 밀리고, 정지는 이 이슈의 요청이 초록으로 머지돼야 풀린다. 선행·표식·다시 열기 어느 것도 남기지 않는다.
        tracker.add_log(conn, iid, f"{merge_predict.conflict_log(pred, branch)} · --wait 거절: 자기 정지 아래"[:500])
        return 409, merge_predict.own_halt_wait_text(pred, iid, branch, repo, pan) + halt
    if mode == "wait" and target is not None:
        # 앞 `--wait` 가 건 선행 가운데 기다린 요청이 끝난 것을 먼저 치운다(이슈 #20271) — 깨움 없이 끝난 대기(요청 실패·취소,
        # 착지했는데 못 깨웠다)의 선행이 남아 이 대기를 「미완 선행」으로 막는다. 사람이 건 선행은 표지가 없어 그대로다.
        issues.release_wait_deps(conn, iid, finished_only=True)
        why = _other_open_deps(conn, iid, target["issue_id"])
        made = False
        if why is None:
            made = issues._dep_created(conn, iid, target["issue_id"]) is None
            why = tracker.add_dep(conn, iid, target["issue_id"], allow_done=True)
            if why is None and made:
                # 대기가 풀리면 지울 선행이라는 표지 — 사람이 먼저 건 선행(이미 있던 행)에는 달지 않는다
                issues.note_wait_dep(conn, iid, target["issue_id"], target["rid"])
            made = made and why is None
        if why is None and row["state"] == "done":
            # 조건부로 연다 — 그새 사람이 상태를 바꿨으면 덮지 않는다(그때는 그 상태 그대로 둔다)
            if tracker.update(conn, iid, state="open", end_kind="", expect={"state": "done"}):
                tracker.add_log(conn, iid, "[머지 충돌 예측 — 대기] 완료였던 이슈를 다시 열었다 — 머지 재개는 열린 이슈만 깨운다")
        if why is None:
            # 무엇을 기다리는지 남긴다(이슈 #2360) — 머지 재개가 이 요청이 아닌 착지를 거른다. 표식보다 먼저다: 사건 없는
            # 표식은 선행 이슈의 아무 머지에나 깬다.
            tracker.add_event(conn, issues.CONFLICT_WAIT_EV, issue_id=iid, detail=str(target["rid"]))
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
            # 발사 문에 막혀 있으면 「없으면 새 세션」이 거짓이 된다 — 등록하는 세션이 알고 멈추게 경고를 싣는다(이슈 #20419)
            note = batch.wait_gate_note(conn, iid)
            if note:
                tracker.add_log(conn, iid, f"{batch.WAIT_GATE_TAG} {note}"[:500])
            return 200, merge_predict.wait_text(pred, target, pan) + (f"{note}\n" if note else "") + halt
        if made:
            # 선행을 건 뒤 대기를 못 걸었다(표식 실패, 예측 중 상대 착지) — 기다리지 않을 선행을 남기지 않는다(이슈 #20271)
            issues.release_wait_deps(conn, iid, dep=target["issue_id"], why="--wait 를 못 걸었다")
        tracker.add_log(conn, iid, f"{merge_predict.conflict_log(pred, branch)} · --wait 못 함: {why}"[:500])
        return 409, f"--wait 를 걸지 못했다: {why}\n" + merge_predict.conflict_text(pred, iid, branch, repo, pan) + halt
    tracker.add_log(conn, iid, merge_predict.conflict_log(pred, branch))
    return 409, merge_predict.conflict_text(pred, iid, branch, repo, pan) + (halt if mode == "wait" else "")


def _halt_line(conn, repo):
    """그 저장소 큐가 서 있으면 정지 사유와 정지를 건 이슈 한 줄(끝 줄바꿈 포함), 아니면 빈 글(이슈 #1860).

    `--check`·`--wait` 응답 끝에 붙는다 — 정지를 건 이슈가 다른 이슈여도 낸다. 누가 세웠는지 모르는 정지(meta 없는 옛
    정지)는 「모름」 이다."""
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
    """등록 꼬리 갈래(이슈 #2006) — "ledger"(판 장부) · "scope"(합격선만) · "chat"(일반 대화, 이슈 #20544) · ""(보통 이슈·조각·조정 이슈).

    `issues.same_issue_track` 과 같은 잣대다. 다만 조각과 조정 이슈는 `issue-followup` 이 갈래 가리지 않고
    409 라(#863·#841) 같은 이슈 잇기를 권하면 거절되는 명령을 권하게 된다 — 그 둘은 보통 갈래로 둔다."""
    import coord     # 지연 import — issues 가 coord 를 머리에서 부른다(순환 없음)
    import issues
    if tracker.is_chat(row):
        return "chat"          # 일반 대화(이슈 #20544) — 리포트도 닫기도 없는 갈래
    body = row["body"] or ""
    if not issues.same_issue_track(body):
        return ""
    if coord.is_coord(row) or coord.parent_coord(conn, iid, row):
        return ""
    return "ledger" if pan_ledger.parse_ledger(body) else "scope"


def _request_tail(base, iid=None, track=""):
    """등록 응답의 꼬리. `base` 는 그 저장소의 base(리포트 범위 안내).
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
    # 일반 대화(이슈 #20544)는 이슈가 아니라 리포트도 닫기도 없다. 머지 결과가 이 대화에 선다는 것(성공은 로그와 알림, 실패는 그 대화의
    # 일)을 말하고, 워크트리 삭제 경고(`gone`)는 그대로 싣는다 — 대화 세션도 등록 뒤 그 워크트리에서 새로 빌드하면 안 된다.
    if track == "chat":
        return ("\n등록이 곧 인계다 — [머지 완료] 를 기다리지 마라. 머지 결과는 이 대화에 선다(성공도 실패도 이 대화의 로그와 알림으로 온다). "
                "이 대화는 이슈가 아니라 따로 끝낼 절차가 없다 — 사람에게 올렸다고 한 줄로 알리고 멈춘다" + gone)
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


# ── 화면(/merge) ────────────────────────────────────────────────────────

_STATE_PILL = {"waiting": ("warn", "승인 대기"), "approved": ("warn", "등록, 자동 차례"),
               "running": ("ok", "진행 중"), "merged": ("ok", "머지됨"),
               "failed": ("bad", "실패"), "canceled": ("idle", "취소")}


_CF_CODE_RE = re.compile(r"`([^`\n]+)`")
_CF_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")


def _cf_marks(text):
    """확인 글의 `**굵게**`·`` `코드` `` 표지를 HTML 로(이스케이프 먼저) — 둘째 걸음 상자만 쓴다. 확인 화면
    (`_push_confirm_page`)은 바이트 그대로 둔다(표지가 글자로 보이던 것은 판 2 점검기가 둘째 걸음에서 잡았다)."""
    return _CF_BOLD_RE.sub(r"<b>\1</b>", _CF_CODE_RE.sub(r"<code>\1</code>", ui.esc(text)))


def _confirm_form(action, token, label, ic, msg, *, ghost=False, ok="", need=None, extra="", fields=(), tip="",
                  msg_html=None, form_attrs=""):
    """확인 둘째 걸음 폼(이슈 #2413 판 2, 판단 22·25) — 브라우저 `confirm()` 을 갈음한다. 첫 단추(`data-mqcf-go`)는
    제출하지 않고 숨은 확인 상자(`.mq-cf-box`)를 연다 — `web/mq.js` 몫. 상자 안 확인 단추가 진짜 제출이고, 「그만」이
    물린다. `need` = (name, value, text) 면 그 칸을 골라야 확인 단추가 켜진다(서버가 그 칸을 다시 본다 — 강행).

    `action` 은 접두 없는 경로다(`/merge/12/retry`·`/merge/resume?repo=edge`·`/merge/push`). 폼 칸은 지금 서버가 받는
    칸뿐이다(`fields` — 손잡이·칸 이름 그대로). 글은 모두 `ui.esc` 를 지난 HTML 글이다 — `msg_html` 을 주면 그것이
    확인 글이다(부르는 쪽이 이스케이프를 마친 HTML, `_cf_marks`). `form_attrs` 는 폼 여는 태그에 더할 속성(앞 공백 포함)이다."""
    cls = "btn sm ghost" if ghost else "btn sm"
    need_html = ""
    disabled = ""
    if need:
        n, v, text = need
        need_html = (f'<label class="mq-cf-need"><input type="checkbox" name="{ui.esc(n)}" value="{ui.esc(v)}" '
                     f'data-mqcf-need> {ui.esc(text)}</label>')
        disabled = " disabled"
    return (f'<form class="mq-cf" action="{ui.base()}{ui.esc(action)}" method="post" data-mqcf{form_attrs}>'
            + ui.hidden("token", token) + "".join(ui.hidden(n, v) for n, v in fields)
            + f'<button type="button" class="{cls}" data-mqcf-go{ui.tip(tip)}>{ui.icon(ic)} {ui.esc(label)}</button>'
            + '<div class="mq-cf-box" role="group" aria-label="확인" hidden>'
            + f'<p class="mq-cf-t">{ui.esc(msg) if msg_html is None else msg_html}</p>' + need_html + extra
            + f'<div class="btns"><button type="submit" class="btn sm"{disabled}>{ui.icon("check")} '
            + f'{ui.esc(ok or label + " 확인")}</button>'
            + '<button type="button" class="btn ghost sm" data-mqcf-stop>그만</button></div></div></form>')


def _unc_block(token, rid, uncertain):
    """확인 불가 풀기 글·단추(이슈 #2413 판 2) — 손댈 것 행 몸통과 줄 몸통(`_lane_detail`)이 같은 것을 싣는다
    (줄 꼬리가 「눌러서 풀기」라 말하므로 줄 판·시트에도 풀기 단추가 서야 한다 — 판 2 리뷰 Important 2)."""
    at = str(uncertain or "")[11:16]
    since = f"({ui.esc(at)}부터)" if at else ""
    return (f'<p class="meta">확인 불가 — 워커가 머지 도중 멈춰 결과를 못 쟀다{since}. 메인 체크아웃을 본 뒤 '
            '푼다 — 풀면 먼저 다시 재고, 그래도 모르면 요청을 실패로 내리고 이 저장소의 다음 차례를 깨운다.</p>'
            '<div class="btns end">'
            + _confirm_form(f"/merge/{int(rid)}/uncertain-clear", token, "확인 불가 풀기", "play_circle",
                            f"큐 {int(rid)} 의 확인 불가를 푼다. 메인 체크아웃을 봤을 때만 푼다 — "
                            "풀면 워커가 깨어난다.")
            + '</div>')


def _btn_form(rid, action, token, label, ic, *, ghost=False, confirm="", undo=""):
    """상태별 버튼 하나 — 폼 골격은 기존 취소 버튼 그대로, 라벨·아이콘만 상태에 맞춰 바꾼다.

    `confirm` 이 있으면 확인 둘째 걸음 폼(`_confirm_form`)이다 — **raw 텍스트로 넘겨라**. 확인 글은 둘째 걸음의
    HTML 글이라 `ui.esc` 만 건다(호출부가 미리 걸면 이중 이스케이프). 옛 `onsubmit` 의 `confirm('…')` 리터럴은
    작은따옴표에서 JS 문자열이 끊겨 확인 창이 조용히 사라진 채 제출됐다(독립 리뷰 Minor) — 이스케이프를 값(브랜치
    정규식)에 기대지 않는다는 그 결정은 그대로다.

    `undo` 가 있으면 폼에 되돌리기 표지(`data-mqundo`·`data-mqundo-sent`)를 단다 — `web/mq.js` 가 10초 유예 뒤
    보낸다(판단 24). 둘 다 없으면 옛 폼 그대로다."""
    if confirm:
        return _confirm_form(f"/merge/{rid}/{action}", token, label, ic, confirm, ghost=ghost)
    marks = (f' data-mqundo="{ui.esc(undo)}" data-mqundo-sent="{ui.esc(undo)} — 이미 보냈다"' if undo else "")
    cls = "btn sm ghost" if ghost else "btn sm"
    return (f'<form action="{ui.base()}/merge/{rid}/{action}" method="post" '
            f'style="margin:0"{marks}>' + ui.hidden("token", token)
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
    to = f'{r["base"]}..{merge_predict.ref(r["branch"], r["pc"])}' if r.get("pc") else rev      # 다른 PC 의 것은 여기의 같은 이름이 아니다
    return (f'<a href="{ui.base()}/git/{_repo_of(r)}/{ui.esc(to)}">'
            f'{ui.icon("description")} {ui.esc(rev)}</a>')


def _screen_links(r, bmap, wts):
    """행에서 바로 갈 화면 입구(이슈 #715 → #1119) — 브랜치 바로가기 묶음(`links.branch_entries`: 코드 ·
    code-server · 관전). 라벨과 아이콘은 묶음이 함께 낸다 — 여기 따로 표를 두면 묶음에 줄이 늘 때 그 줄이 엉뚱한
    아이콘으로 선다(옛 라벨→아이콘 표는 code-server 줄을 문서 아이콘으로 그렸을 것이다). 항목이 없으면 아무것도
    안 찍는다(대상이 하나로 안 정해지는 링크는 빌더가 이미 뺀다).

    **머지된 행의 「코드」는 머지 커밋으로 간다**: `base..branch` 가 비어 범위 diff 는 빈 화면이라, 묶음이 머지 커밋
    `/git/<repo>/<sha>`(브랜치 전체 diff)를 낸다. 워크트리 두 항목은 그 워크트리가 살아 있을 때만이다 — 머지 뒤에도
    슬롯이 떠 못 지운 워크트리(이슈 #280)는 "왜 안 지워졌나" 를 보는 자리가 정확히 관전이다.

    다른 PC 의 요청은 그 PC 의 브랜치를 연다(이슈 #20676) — 관제소의 같은 이름은 딴 브랜치일 수 있다.

    링크 조각의 목록을 낸다 — 줄 감싸기는 `_links_line` 몫이다(이슈 #1139 마크 4).

    `bmap`(저장소당 한 번 만든 브랜치 맵)과 `wts`(화면당 한 번 푼 워크트리
    허용목록)는 **둘 다 화면이 만들어 넘긴다** — 행마다 풀면 행 수만큼
    `git worktree list` 가 뜬다(리뷰 1차 Important, 실측 12행 24회)."""
    entries = links.branch_entries(_repo_of(r), r["branch"], r["base"], state=r.get("state") or "",
                                   merge_sha=links.merge_sha_of(r), branch_map=bmap, worktrees=wts, pc=r.get("pc") or "")
    return [f'<a href="{ui.addr(ui.esc(href))}"{links.new_tab(label)}>'
            f'{ui.icon(ic)} {ui.esc(label)}</a>'
            for label, href, ic in entries]


def _log_link(r):
    """게이트 로그 링크(spec 4-2) — 파일이 있는 카드마다(초록 포함). 파일 유무를 카드마다
    본다(`os.path.isfile` 한 번 — 화면엔 닫힌 카드가 CLOSED_SHOWN 장까지만 실린다). 아이콘은 제품의 다른 게이트 로그
    자리와 같은 `history`(이슈 #2413 판 3 — `description` 은 리포트 뜻, 그물 `tests/test_gate_log_icon.py`)."""
    if not gatelog.linked(r):
        return ""
    mark = r.get("gate_log") or ""
    there = gatelog.waiting(r["id"], mark)
    short = "" if not there else "(못 받았다)" if gatelog.blocked(mark) else f"(아직 {there} 에서 안 왔다)"
    if there and not gatelog.blocked(mark):
        import merge_gate_view as view      # 지연 import — 화면이 이 모듈을 싣는다
        age = merge_progress._sec(merge_progress._dt(r.get("updated")), merge_progress._now(None))
        if r.get("state") not in view.LIVE and gatelog.standing(r["id"], mark, age)[0]:
            short = "(안 왔다)"
    return f'<a href="{ui.base()}/merge/{r["id"]}/gate">{ui.icon("history")} 게이트 로그{ui.esc(short)}</a>'


def _links_line(parts):
    """카드의 링크 줄 하나 — 범위 diff·코드·code-server·관전·머지 커밋·게이트 로그를 ` · ` 로 잇는다(이슈 #1139
    마크 4). 링크마다 `<p>` 로 감싸던 동안 카드 한 장이 링크 셋에 세 줄을 써, 목록은 세로로 길고 가로는 비었다.
    좁은 폭에서는 줄이 접힌다(`.meta.links` 는 감싸기만 한다). 조각이 없으면 빈 글."""
    parts = [p for p in parts if p]
    if not parts:
        return ""
    return '<p class="meta links">' + " · ".join(parts) + "</p>"


def _req_detail(token, r, halted="", superseded=False, known=frozenset(),
                bmap=None, wts=None, wait=None, repair=None, deployed=None, lane_pos=None, now=None,
                uncertain=None):
    """요청 하나의 펼침 몸통(이슈 #2413 판 1 — 옛 요청 카드의 안쪽 글자 그대로, 바깥 `<div class="card" id="mq…">` 는
    행(`merge_rows_view.item_html`)이 갈음한다). `halted` 는 **이 행의 저장소** 정지 사유다(빈 문자열이면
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

    `lane_pos`: approved 행(보류 행도)의 줄 안 차례(`lane_positions`, 이슈 #2362) — 「대기 n째」 알약을 달고, 2째부터는
    대기 줄에 「다음 차례로」 단추를 낸다. None 이면(approved 밖) 둘 다 없다. 당긴 행은 큐에 서 있는
    동안 「당김 · 누가 · n분 전」 알약이 붙는다(`_bump_mark`, `now` 는 그 시각의 기준)."""
    kind, label = _STATE_PILL.get(r["state"], ("idle", r["state"]))
    ic = ""
    state = r["state"]
    rkey = (repair or {}).get("key", "")
    # 얹혀 든 실패는 해소한 머지 행이 없다 — 「이미 들어감」이나 「재등록됨」으로 말한다(이슈 #20405·#20754)
    resolved = superseded and rkey not in ("landed", "reregistered")
    if state == "failed" and resolved:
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
        if resolved:
            # 재시도를 안 그린다 — 같은 브랜치의 뒤 요청이 이미 머지됐으니
            # 재시도의 결과는 빈 머지 커밋뿐이다. 남는 동작은 내리기 하나.
            btns = ('<p class="meta">같은 브랜치의 뒤 요청이 이미 머지됐다 — '
                    '이 실패는 해소된 과거라 재시도가 없다.</p>'
                    '<div class="btns end">'
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True, undo=f"큐 {r['id']} 를 내렸다")
                    + '</div>')
        elif rkey == "landed":
            # 재시도를 안 그린다 — 브랜치의 내용이 이미 base 에 있어 다시 밀 것이 없다(이슈 #20030·#20754)
            btns = (f'<p class="meta">브랜치의 내용이 이미 {ui.esc(r["base"])} 에 들어 있다 — 다른 요청에 얹혀 머지됐으니 '
                    '재시도가 없다.</p><div class="btns end">'
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True, undo=f"큐 {r['id']} 를 내렸다")
                    + '</div>')
        elif rkey == "reregistered":
            # 재시도를 안 그린다 — 같은 브랜치의 뒤 요청이 이 일을 이어받았다(큐에 서 있거나 그것도 실패). 재시도하면 같은 브랜치 요청이 둘이
            # 되고, 앞의 것이 머지되면 뒤의 것은 빈 머지 커밋이 된다. 그쪽 카드로 가는 링크와 내리기만 남긴다.
            later = int(repair["later"])
            btns = (f'<p class="meta mq-repair">같은 브랜치를 다시 등록했다(<a href="#mq{later}">큐 {later}</a>)'
                    ' — 그쪽이 이 일을 이어받았으니 재시도가 없다.</p>'
                    '<div class="btns end">'
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True, undo=f"큐 {r['id']} 를 내렸다")
                    + '</div>')
        else:
            btns = (_repair_note(repair)
                    + '<div class="btns end">'
                    + _btn_form(r["id"], "retry", token, "재시도", "replay",
                               confirm=f"{r['branch']} 을 큐에 다시 올린다. "
                               "이미 다른 요청으로 머지됐다면 빈 머지 커밋이 "
                               "생긴다 — 재시도할까?")
                    + _btn_form(r["id"], "dismiss", token, "내리기",
                               "delete_outline", ghost=True, undo=f"큐 {r['id']} 를 내렸다")
                    + '</div>')
    elif state == "running" and uncertain:
        # 확인 불가(이슈 #2413 판 2) — 워커가 머지 도중 멈춰 결과를 못 쟀다. 풀기는 워커를 깨우므로 둘째 걸음이다
        # (손잡이 `handle_uncertain_clear` 그대로).
        btns = _unc_block(token, r["id"], uncertain)
    # running 은 (확인 불가 밖이면) 버튼 없음 — 워커가 지금 이 항목을 붙잡고 있어(락) 사람이
    # 끼어들 수 없다. merged/canceled 도 종결이라 버튼이 없다.
    sha_link, detail = _detail_parts(r, known)
    if state == "approved" and wait:
        # 승인된 행의 detail(「자동 처리 대기」·「사람이 승인」…)은 등록 때 박힌 글이라 「얼마나 기다리나」에 답하지
        # 못했다(이슈 #1139 마크 2) — 보는 시점의 이유로 바꾸고, 원래 글은 툴팁으로 남긴다
        # 보류 사유는 사람이 정리할 것이라 폰에서도 보여야 한다 — 툴팁으로 숨기지 않고 그 아래 대기 줄을 덧붙인다
        detail = (detail if real_hold(r) or again_talk(r) else "") + _wait_html(token, r, *wait, bump=bool(lane_pos and lane_pos > 1))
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
    with textlinks.by(r.get("pc")):
        green = ui.link_refs(textlinks.esc(r["green"]), known)
    return (
        '<div class="card-head">'
        f'<span class="card-title">{ui.esc(r["branch"])} 를 '
        f'{ui.esc(r["base"])} 에</span>{repo_pill}{ui.pill(kind, label, ic)}{_deploy_pill(deployed)}'
        + (ui.pill("idle", f"대기 {int(lane_pos)}째") if lane_pos and state == "approved" else "")
        + _bump_mark(r, now) + '</div>'
        # 요청 id 는 **`큐 N`** 으로, `#` 은 이슈 번호 전용이다 — 카드·응답·로그
        # 어디에도 요청 id 가 없어 사람이 "372" 를 찾을 곳이 없었고(2026-09-14),
        # 세션은 그걸 `#372` 로 적어 이슈처럼 읽히게 했다.
        f'<p class="meta">큐 {r["id"]} · <a href="{ui.base()}/issues/{r["issue_id"]}">'
        f'#{r["issue_id"]}</a> · {ui.ts(r["created"])}</p>'
        f'<p class="meta"{clamp}>초록: '
        f'{green}</p>'
        + _links_line([_range_link(r), *_screen_links(r, bmap or {}, wts or {}),
                       sha_link, _log_link(r)])
        + detail + btns)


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


def real_hold(r):
    """화면이 「보류」라고 말할 행인가 — `is_held` 에서 줄을 기다린다는 글(`LINE_WAIT`)만 뺀다(이슈 #2669). 그 글은 워커가 할 일을 한 것이라
    사람이 정리할 사유가 없다. 뒤에 「 · 보류 k/N 유지」가 붙으면 보류다. 끊긴 횟수와 워커가 죽은 횟수의 꼬리만 붙은 것은 보류가 아니다
    (이슈 #20676). 진 뒤 한 번 더 도는 것(`again_talk`)도 뺀다. 워커와 당기기의 판정(`tracker.merge_req_held`)은 그대로다."""
    return is_held(r) and merge_worker.without_counts(r["detail"]) != merge_worker.LINE_WAIT and not again_talk(r)


def again_talk(r):
    """진 뒤 한 번 더 돈다는 글(`AGAIN_WAIT`, 이슈 #20837)뿐인가 — 워커가 스스로 다시 도니 사람이 정리할 사유가 없다. 이어 온 보류의
    꼬리가 붙었으면 아니다."""
    said = r.get("detail") or ""
    return said.startswith(merge_worker.AGAIN_WAIT) and not merge_worker._wait_kept_holds(said)


def line_talk(r):
    """워커가 줄에 세우거나(`LINE_WAIT`) 줄로 돌려보내며(`LINE_BACK`) 적은 글, 한 번 더 돈다는 글(`again_talk`)뿐인가 — 이어 온 보류의 꼬리가
    붙었으면 아니다."""
    said = r.get("detail") or ""
    return again_talk(r) or said.startswith((merge_worker.LINE_WAIT, merge_worker.LINE_BACK)) and not merge_worker._wait_kept_holds(said)


def line_spot(r, line):
    """승인된 요청 `r` 이 시험 줄의 어디 있나 → `("call"|"wait", 글, 이어진 시간)`. 줄에 없거나 못 읽었으면(`linestate.for_view`)
    None 이고, 기다리는 자리가 있어도 진짜 보류면 None 이다 — 그 행은 지금처럼 보류를 말한다. 글은 `linewords` 의 것이라 맨 위 블록과 같다.
    자리가 돌기 시작한 뒤에도 요청이 잠깐 approved 로 남는다 — 그 틈도 「시작하는 중」이다."""
    if r["state"] != "approved" or not line or line.get("unread"):
        return None
    for x in line["running"]:
        if any(q["id"] == r["id"] for q in x["reqs"]):
            return "call", linewords.CALLED, linewords.ago(line["now"] - (x["called"] if x["state"] == "called" else x["started"]))
    x = next((x for x in line["waiting"] if any(q["id"] == r["id"] for q in x["reqs"])), None)
    if x is None or is_held(r) and not line_talk(r):
        return None
    return "wait", linewords.turn(x, line), linewords.ago(line["now"] - x["came"])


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

    집이 다른 PC 인 저장소(이슈 #20676)는 거기에 물은 답이고, 그 PC 가 안 닿으면 화면에 그대로 설 글이다(`mergehome.running`).

    `repo` 를 주면 그 저장소를 미는 워커만 센다(이슈 #1538): argv 에 `--repo <repo>` 가 있거나, `--repo` 없는 옛 꼴
    `--drain`·`--tick`(모든 저장소를 돈다 — `--tick` 은 띄우기에 실패하면 그 자리에서 돈다)이다.

    락을 잡아 보는 길은 쓰지 않는다: 잡아 본 그 순간 막 뜬 워커가 락을 못 잡고 즉시 나간다(`acquire_lock` 은
    둘째를 내보낸다) — 화면 새로고침 한 번이 머지를 5분 미루는 꼴이다."""
    if repo is not None and (there := mergehome.running(repo)) is not ...:
        return there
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


def worker_lanes(proc_root=None):
    """명시 `--repo <키>` 로 뜬 머지 워커가 쥔 저장소 키 모음 — 못 읽으면 None(이슈 #2413 「머지 뒤 작업」).

    `worker_alive` 와 달리 `--repo` 없는 옛 꼴(`--tick` 이 띄우기 실패 때 그 자리에서 도는 것)은 넣지 않는다 — 그 꼴은
    모든 저장소에 참이라 줄 판정에 쓰면 5분 타이머마다 줄 셋이 다 「머지 뒤 작업」으로 깜박인다. argv 판정은
    `_worker_argvs` 와 같고 `/proc` 를 **읽기만** 한다(자리는 `worktree_procs.proc_root()` — 시험이 돌린다). 집이 다른 PC 인
    저장소는 거기서 돈다고 들은 것만 든다."""
    import worktree_procs   # 지연 import — 화면 길에서만 쓴다
    root = proc_root or worktree_procs.proc_root()
    try:
        pids = [d for d in os.listdir(root) if d.isdecimal()]
    except OSError:
        return None
    out = set()
    for pid in pids:
        try:
            with open(os.path.join(root, pid, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0")]
        except OSError:
            continue
        if not (any(a.endswith("merge_worker.py") for a in argv) and ("--drain" in argv or "--tick" in argv)):
            continue
        if "--repo" in argv:
            i = argv.index("--repo")
            if i + 1 < len(argv) and argv[i + 1]:
                out.add(argv[i + 1])
    return out | mergehome.lanes()


def _minutes_since(stamp, now):
    try:
        then = _dt.datetime.fromisoformat(str(stamp)[:19])
    except ValueError:
        return None
    return max(0, int((now - then).total_seconds() // 60))


def wait_reason(r, rows, halted="", alive=False, now=None, halts=(), line=None):
    """(글, 「지금 처리」를 낼까) — approved 행 `r` 이 왜 아직 안 밀렸나. 순수 판정이라 화면도 시험도 이 함수 하나다.

    갈래: ① 그 저장소가 정지(해제가 먼저라 깨우기도 없다) ② 진행 중 행이 있다 — 차례(「앞 차례 N건」·「다음 차례」)만
    ③ 진행 중은 없고 워커가 떠 있다 — 곧 집는다 ④ 워커가 없다(또는 못 읽었다) — 타이머가 5분 안에 집는다, 이때만
    「지금 처리」. ②가 진행 중 큐 번호·몇 분째·게이트 상한을 행마다 달던 꼬리는 걷었다(이슈 #1217 결정 1) — 대기 행
    여덟 장이 같은 글을 여덟 번 말했고, 진행은 줄 행과 도는 행(`live_slot_html`, 이슈 #2413)이 말한다. 보류 행(`is_held`)은 ①③④ 대신 「사유를 정리해야 민다」이고 깨우기가 없다. 앞 차례는 워커의
    순서(`merge_req_next(repo)` — **그 저장소 줄 안**의 줄 차례 `tracker.merge_lane_key`, 이슈 #1538·#2362)대로 세고, 보류 행도
    센다 — 워커는 보류 행을 틱마다 다시 집어 게이트를 다시 돌린다(`drain` 의 `held` 는 한 패스 동안만 산다). 진행 중도 같은 저장소 행만이다 — 다른 저장소 게이트는 이 행을 막지 않는다. `alive` 는
    이 행 저장소의 워커다(`worker_alive(repo)`). `line` 은 시험 줄(`linestate.for_view`)이다 — 줄에 있는 요청은 ② 앞에서 줄의 말(`line_spot`)이고
    깨우기가 없다: 부르는 것은 줄이다(이슈 #2669). `halts`(정지한 저장소 키 모음)는 옛 호출 꼴로 남았다 — 같은
    저장소가 정지면 ① 갈래가 먼저다. `alive` 가 글이면(집이 안 닿는다, 이슈 #20676) 줄의 말보다 먼저 그 글이고 깨우기를 낸다."""
    if now is None:
        now = _dt.datetime.now()
    if halted:
        return (f"{_repo_label(_repo_of(r))} 큐가 정지해 안 민다 — 정지가 풀려야 돈다(까닭은 그 줄에)", False)
    spot = None if isinstance(alive, str) else line_spot(r, line)
    if spot:
        return spot[1], False
    lane = _repo_of(r)
    me = tracker.merge_lane_key(r)
    ahead = sum(1 for x in rows if x["state"] == "approved" and x["id"] != r["id"]
                and tracker.merge_lane_key(x) < me
                and _repo_of(x) == lane and _repo_of(x) not in halts)
    head = f"앞 차례 {ahead}건" if ahead else "다음 차례"
    if real_hold(r):
        return f"{head} · 보류 중 — 위 사유를 정리해야 민다(워커가 다시 볼 때마다 보류가 쌓인다)", False
    if isinstance(alive, str):
        return f"{head} · {alive}", True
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
    평이한 원래 detail 은 툴팁이다(보류 사유는 `_req_detail` 이 문단으로 따로 보인다)."""
    btn = (_kick_form(token, r["id"]) if kick else "") + (_bump_form(token, r["id"]) if bump else "")
    orig = "" if real_hold(r) or again_talk(r) else (r.get("detail") or "")
    title = f' title="{ui.esc(orig)}"' if orig else ""
    return (f'<div class="meta mq-wait"{title}>'
            f'<span>{"" if text == linewords.CALLED else "자동 처리 대기 — "}{ui.esc(text)}</span>{btn}</div>')


def _spawn_word(repo):
    """집이 다른 PC 인 저장소의 워커가 안 뜬 까닭 → `(글, 그 PC 가 안 닿나)`. 집이 이 PC 면 `("", False)`."""
    if why := mergehome.stuck(repo):
        return why, True
    try:
        pc = mergehome.where(repo)
    except farside.Trouble as e:
        return e.why, False
    return (f"{pc or mergehome.HUB_WORD} 에서 안 떴다(사유는 콘솔 journal)" if pc is not None else ""), False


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
        far, away = _spawn_word(_repo_of(row))
        return 200, ui.page(
            "머지 큐", ui.alert("워커를 못 띄웠다", far or "systemd-run 이 실패했다(사유는 콘솔 journal)",
                              "이어지면 5분 안에 저절로 돈다" if away else "5분 타이머가 그대로 집는다")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    return 200, "", f"/merge#mq{int(rid)}"


# ── 당기기(이슈 #2362) ──────────────────────────────────────────────────────────
#
# 자동 차례(approved) 요청 하나를 그 저장소 줄의 다음 차례로 당긴다. 순서의 정본은 `merge_request.bump`
# (`tracker.merge_req_bump`·`merge_lane_key`)이고, 여기는 화면·API 두 입구가 나눠 쓰는 한 자리(`bump`)와 이슈 로그다.
# 순서만 바꾸므로 워커를 깨우지 않는다.
BUMP_TIP = "이 저장소의 다음 차례로 당긴다 — 도는 중인 머지는 끊지 않는다. 밀린 요청의 이슈에 한 줄 남는다"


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
    """「누가」 — CLI(`X-Watchdog-Src: cli:<이름>`)면 세션 id8(`세션 abcd1234`)이나 `cli:<이름>`, 그 밖(화면)은
    「사람」이다. 출처는 콘솔이 요청마다 심은 값(`tracker.src_planted`)을 읽는다."""
    kind, detail, session = tracker.src_planted()
    if kind == "cli":
        return f"세션 {session}" if session else f"cli:{detail}"
    return "사람"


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
    """`POST /merge/<id>/bump` — 화면 단추. 성공(이미 다음 차례 포함)은 그 행으로 302, 못 당기면 알림 화면."""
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
    밖. 응답의 `passed` 는 지나간 요청(줄 차례 순)이다."""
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
            + f'>{ui.icon("move_up")} 다음 차례로</button></form>')


def _bump_mark(r, now=None):
    """당긴 행의 표지 「당김 · 누가 · n분 전」 — 큐에 서 있는 동안(approved·running)만. 아니면 ''."""
    if not r.get("bumped_at") or r["state"] not in ("approved", "running"):
        return ""
    mins = _minutes_since(r["bumped_at"], now or _dt.datetime.now())
    when = "방금" if not mins else f"{mins}분 전"
    who = r.get("bumped_by") or "?"
    return ui.pill("warn", f"당김 · {who} · {when}", "move_up")


# ── 실패 행의 수리 상태(이슈 #1217 마크 1) ───────────────────────────────────
#
# 실패하면 워커가 수리 세션을 띄우는데(`merge_worker.launch_repair`), 화면은 빨간 「실패」만 내 큐가 멈춘 것처럼 읽혔다
# (큐 1272 — 충돌 실패 뒤 수리 세션이 같은 브랜치를 큐 1280 으로 다시 등록해 둔 상태였다). 판정은 순수 함수
# `repair_state` 하나이고, 재료(수리 세션 행·산 세션 목록·보류 줄)는 화면 한 장에 한 번 `repair_inputs` 가 모은다.
#
# 수리 세션은 `issue_session` 의 `origin='repair'` 행이고, 이름(`tmux` 칸)이 `merge-{큐 번호}-{브랜치}` 다
# (`merge_worker.repair_display` — DB 에 실제 `claude --name` 이 남는다, 이슈 #1994). 그 앞 행은 wrapper 라벨
# `subexec-{큐 번호}-{슬러그}` 로 남아 있어(옛 행은 고치지 않는다) 두 접두를 다 읽는다 — 시각을 대 보지 않고 큐 번호로 잇는다.
REPAIR_ICON = "handyman"      # 고치는 연장 — 수리 세션(「수리 멈춤」 알약, 「수리 세션 띄우기」). 튜플·인자 자리라 `icon_scan._constant_icons` 가 이 이름으로 읽는다(이슈 #20504)
_REPAIR_PILL = {
    "reregistered": ("idle", "재등록됨", ""),
    "repairing": ("warn", "수리 중", "progress_activity"),
    "repair_idle": ("warn", "수리 멈춤", REPAIR_ICON),     # `pause_circle` 은 줄 「정지」 하나만(#2413 판 3)
    "repair_held": ("warn", "수리 보류", "snooze"),
    "repair_wait": ("idle", "머지 기다림", "schedule"),
    "repair_over": ("bad", "수리 끝남 · 재등록 안 됨", ""),
    "landed": ("idle", "실패(이미 들어감)", ""),
}
# 사람이 아직 볼 실패 — 해소됨·재등록됨은 뺀다(그 일은 이미 다른 요청이 맡았다). 요약 카드의 「실패 N건」이 이것을 센다.
OPEN_FAIL_KEYS = ("repairing", "repair_wait", "repair_idle", "repair_held", "repair_over", "failed")
# 기다리면 이어지는 상태 — 그 가운데 막힌 것은 `_settle` 이 `stuck` 을 붙인다. 물을 때는 `self_heals` 로 묻는다.
WAIT_FAIL_KEYS = ("repairing", "repair_wait", "repair_held")
# 뒤 요청이 이 상태면 그 일을 이어받은 것이다 — 실패도 든다(수리 세션이 다시 등록한 요청이 또 실패한 사슬: 앞 행까지
# 「실패」로 남으면 한 일이 두 건으로 세이고 앞 행 재시도가 같은 브랜치 시도를 겹친다, 이슈 #1217 리뷰). 머지됨은
# ① 해소가, 취소는 사람이 손을 뗀 것이라 뺀다.
_LATER_STATES = ("waiting", "approved", "running", "failed")


def _same_work(r):
    """「같은 일」로 치는 열쇠 — 저장소, 브랜치, 그 브랜치가 있는 PC, base. 이름이 같아도 PC 가 다르면 딴 브랜치다(이슈 #20676)."""
    return _repo_of(r), r.get("branch"), r.get("pc") or "", r.get("base")


def later_req_map(rows):
    """`_same_work` → 그 일을 이어받은(승인 대기·자동 차례·도는 중·실패) 요청의 가장 큰 id."""
    out = {}
    for r in rows:
        if r["state"] in _LATER_STATES:
            k = _same_work(r)
            out[k] = max(out.get(k, 0), int(r["id"]))
    return out


def _repair_label(rid):
    """그 요청의 수리 세션 이름 접두들 — 새 `merge-{id}-` 와 옛 `subexec-{id}-`(str.startswith 에 그대로 넘기는 튜플)."""
    return (f"merge-{int(rid)}-", f"subexec-{int(rid)}-")


def _live_of(s, live_rows):
    """세션 행의 산 등록부 행 또는 None — 맞추는 규칙은 `sessguard.live_bound` 와 같다(bg 또는 sid)."""
    bg, sid = s.get("bg_id") or "", s.get("claude_sid") or ""
    if not bg:
        return None
    return next((x for x in live_rows if x["bg"] == bg or (sid and x["sid"] == sid)), None)


def _awaited_req(rid, rows, later):
    """기다리는 요청 `rid` 의 지금 → (큐 번호, 상태). 그 요청이 실패했고 같은 브랜치가 다시 올랐으면 그 뒤 요청이다
    (`batch.resume_on_merge` 도 뒤 요청의 착지에 깨운다). 행이 없으면 (rid, "")."""
    by_id = {int(x["id"]): x for x in rows}
    t = by_id.get(int(rid))
    if t is None:
        return int(rid), ""
    key = _same_work(t)
    if t["state"] == "failed":
        if later.get(key, 0) > int(rid):
            t = by_id[later[key]]
        else:
            merged = [int(x["id"]) for x in rows if x["state"] == "merged" and int(x["id"]) > int(rid)
                      and _same_work(x) == key]
            if merged:
                t = by_id[min(merged)]
    return int(t["id"]), t["state"]


def repair_state(r, rows, sess_rows=(), live_rows=None, held_ids=frozenset(), now=None, *,
                 superseded=None, later=None, in_base=None, waits=None, last_fn=None):
    """failed 행 `r` 의 수리 상태 → `{"key": …}`(failed 가 아니면 None). 순수 판정이라 화면도 시험도 이 함수 하나다.

    위에서부터 먼저 맞는 것이 이긴다(이슈 #1217, 갈래를 늘린 것은 이슈 #20030):
    `superseded` — 뒤 요청이 이미 머지됨(`superseded_fn`).
    `reregistered` — 같은 (저장소·브랜치·base) 의 뒤 요청이 그 일을 이어받음(큐에 살아 있거나 그것도 실패 —
    `later_req_map`), `later` 에 그 큐 번호.
    `landed` — 브랜치의 내용이 이미 base 에 들었다(`in_base(r)` 가 True). 다른 브랜치에 얹혀 착지한 실패다(큐 2253).
    `repairing` — 이 요청의 수리 세션(`origin='repair'` 이고 이름이 `merge-{id}-` 또는 옛 `subexec-{id}-`)이나, 그 세션이
    끝난 뒤 이 이슈에 새로 뜬 세션(`relay`: 머지 재개가 띄운 세션)이 산 채로 일한다. `mins` 는 시작부터, `last` 는 대화
    기록의 마지막 활동부터 분.
    `repair_wait` — 세션은 쉬거나 끝났고, `merge-request --wait` 로 기다리는 요청(`waits[큐 번호]`)이 아직 큐에 있다.
    그 요청이 머지되면 관제소가 깨운다 — 사람이 할 일이 없다. `wait` 에 그 큐 번호.
    `repair_idle` — 수리 세션이 살아 있으나 멈췄다: 쉬는 중(`idle`)이거나 물음을 띄웠다(`waiting`, `ask` 는 권한이면
    `perm`, 아니면 `ask`). `mins` 는 그렇게 된 지 분.
    `repair_held` — 산 세션이 있어 수리 발사가 보류됨(`held_ids`). 그 세션을 알면 `bg`. 구동기의 거절로 보류했으면(`held_ids` 가
    dict 이고 값이 있으면) 그 사유가 `driver` 다.
    `repair_over` — 수리 세션이 끝났는데 다시 등록되지 않았다. `last` 는 마지막 활동부터 분.
    `failed` — 수리 세션이 뜬 적 없다. 재료를 못 읽어 모르면 `unread` 가 붙는다.

    기다리던 요청이 이미 끝났으면 `repair_idle`·`repair_over` 에 `waited`(큐 번호, 상태)가 붙는다.
    `live_rows` 가 None(레지스트리를 못 읽었다)이거나 `sess_rows` 가 None(재료를 통째로 못 읽었다)이면 세션 갈래를
    건너뛴다 — 틀려도 덜 말하는 쪽으로 틀린다. `superseded`·`later` 는 화면이 한 번 만든 것을 넘기는 자리다."""
    if r.get("state") != "failed":
        return None
    if now is None:
        now = _dt.datetime.now()
    sup = superseded or superseded_fn(rows, in_base=in_base or branch_in_base_peek)
    landed = getattr(sup, "landed", {})        # 해소 판정이 잰 「브랜치 끝이 base 에 들었나」(이슈 #20405)
    rid, iid = int(r["id"]), int(r["issue_id"])
    # 다른 요청에 얹혀 든 실패는 해소지만 화면 갈래는 종전대로 아래 `reregistered`·`landed`(「이미 들어감」 — 해소한 머지 행이 없다)
    if sup(r) and not landed.get(rid):
        return {"key": "superseded"}
    later = later_req_map(rows) if later is None else later
    nxt = later.get(_same_work(r), 0)
    if nxt > rid:
        return {"key": "reregistered", "later": nxt}
    if landed.get(rid) or (in_base is not None and rid not in landed and in_base(r) is True):
        return {"key": "landed"}
    last_fn = last_fn or (lambda bg, sid: None)

    def newest(s):
        return str(s.get("created") or ""), int(s.get("id") or 0)
    bound = sorted((s for s in sess_rows or () if int(s.get("issue_id") or 0) == iid and s.get("bg_id")),
                   key=newest, reverse=True)
    mine = [s for s in bound if s.get("origin") == "repair" and str(s.get("tmux") or "").startswith(_repair_label(rid))]

    def base(s, x=None):
        sid = (x or {}).get("sid") or s.get("claude_sid") or ""
        at = last_fn(s["bg_id"], sid)
        out = {"bg": s["bg_id"], "issue": iid}
        if at is not None:
            out["last"] = _minutes_since(at.isoformat(), now)
        return out
    wait = None
    if (waits or {}).get(rid):
        wait = _awaited_req(waits[rid], rows, later)
    waiting = wait is not None and wait[1] in tracker.MERGE_OPEN_STATES
    ended = {"waited": wait} if wait is not None and not waiting else {}
    if live_rows is not None:
        live = [(s, x) for s, x in ((s, _live_of(s, live_rows)) for s in mine) if x is not None]
        for s, x in live:
            if x.get("status") not in ("idle", "waiting"):
                return dict(base(s, x), key="repairing", mins=_minutes_since(s.get("created"), now))
        if live:
            s, x = live[0]
            if waiting and x.get("status") == "idle":
                return dict(base(s, x), key="repair_wait", wait=wait[0])
            mins = None
            if x.get("status_at"):
                mins = _minutes_since(_dt.datetime.fromtimestamp(x["status_at"] / 1000).isoformat(), now)
            out = dict(base(s, x), key="repair_idle", mins=mins, **ended)
            if x.get("status") == "waiting":
                out["ask"] = "perm" if str(x.get("waiting_for") or "").startswith("permission") else "ask"
            return out
        # 수리 세션이 끝난 뒤 이 이슈에 새로 뜬 세션 — 머지 재개·사람이 띄운 다음 회차가 이 일을 이어받았다
        for s in bound if mine else ():
            x = _live_of(s, live_rows)
            if x is not None and newest(s) > newest(mine[0]) and x.get("status") not in ("idle", "waiting"):
                return dict(base(s, x), key="repairing", relay=True, mins=_minutes_since(s.get("created"), now))
    if rid in held_ids:
        s = next((s for s in bound if _live_of(s, live_rows or ()) is not None), None)
        why = held_ids.get(rid) if isinstance(held_ids, dict) else ""
        return dict({"bg": s["bg_id"], "issue": iid} if s else {}, key="repair_held", **({"driver": why} if why else {}))
    if waiting and mine:
        return dict(base(mine[0]), key="repair_wait", wait=wait[0])
    if sess_rows is None or (mine and live_rows is None):
        return dict({"bg": mine[0]["bg_id"], "issue": iid} if mine else {}, key="failed", unread=True)
    if mine:
        return dict(base(mine[0]), key="repair_over", **ended)
    return {"key": "failed"}


def _repair_waits(conn, cand):
    """`merge-request --wait` 로 남의 머지를 기다리는 실패 → {큐 번호: 기다리는 큐 번호}. 이슈에 `wait:merge` 표식이 남아
    있고 마지막 머지 대기 사건이 충돌 대기(`issues.CONFLICT_WAIT_EV`)이며 그 실패 뒤에 남은 것만이다 — 앞 실패의 대기는
    이 행의 일이 아니다."""
    import issues     # 지연 import — `_blocked_by_prediction` 과 같은 자리
    out = {}
    for r in cand:
        row = tracker.get(conn, r["issue_id"])
        if row is None or batch.WAIT_MERGE_TAG not in (row["tags"] or "").split(","):
            continue
        ev = conn.execute("SELECT kind, detail, at FROM session_event WHERE issue_id=? AND kind IN (?,?,?)"
                          " ORDER BY id DESC LIMIT 1", (r["issue_id"], issues.SELF_WAIT_EV, issues.SELF_WOKEN_EV,
                                                         issues.CONFLICT_WAIT_EV)).fetchone()
        if (ev is not None and ev["kind"] == issues.CONFLICT_WAIT_EV and (ev["detail"] or "").isdecimal()
                and str(ev["at"]) >= str(r["updated"] or "")):
            out[int(r["id"])] = int(ev["detail"])
    return out


_LAST_MEMO = {}        # 기록 파일 → (그때의 `transcript.stamp`, 마지막 활동)


def _session_last(bg, sid):
    """그 세션 대화 기록에서 시각이 적힌 마지막 줄의 시각(지역) 또는 None. 파일 시각(mtime)은 쓰지 않는다 — 프로세스가
    끝날 때 붙는 기록 줄이 30분 뒤로 옮긴다(수리 세션 28c1e258: 마지막 활동 11:00, mtime 11:30). 파일이 그대로면 다시
    읽지 않는다(조각이 4초마다 부른다). 끝난 세션은 세션 행에 sid 가 빈 일이 있어(수리 세션 행) 잡 `state.json` 에서 푼다."""
    if not sid:
        job = sessionlist.job_state(bg)
        sid = str(job.get("sessionId") or "") if isinstance(job, dict) else ""
    path = transcript.path_for(sid) if sid else None
    if not path:
        return None
    stamp = transcript.stamp(path, "")
    hit = _LAST_MEMO.get(path)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    z = sessionlist._transcript_last(sid)
    at = sessionlist.utc_to_kst(z) if z else None
    if len(_LAST_MEMO) > 64:
        _LAST_MEMO.clear()
    _LAST_MEMO[path] = (stamp, at)
    return at


def repair_inputs(conn, rows, superseded=None):
    """`repair_state` 의 재료 → (이슈에 묶인 세션 행(옮겨 간 회차는 뺀다), 산 세션 목록 | None, 보류 중인 {큐 번호: 구동기 거절 사유}, 기다리는
    요청) — 화면 한 장에 한 번. 산 세션에 막힌 보류의 사유는 빈 글이다.

    물을 행은 해소되지도 재등록되지도 않은 실패뿐이다(실측 2026-12-07: 실패 200건 가운데 2건) — 그런 행이 없으면
    DB 도 레지스트리도 안 읽는다. 레지스트리는 세션 행이 있을 때만 한 번 읽고, 못 읽으면(`RegistryError`)
    None 이다. 보류는 `merge_worker._held`(큐 번호로 `[머지 수리 보류]` 줄을 잇고 뒤의 `[머지 수리 재개]` 를 본다)."""
    sup = superseded or superseded_fn(rows, in_base=branch_in_base_peek)
    later = later_req_map(rows)
    cand = [r for r in rows if r["state"] == "failed" and not sup(r)
            and later.get(_same_work(r), 0) <= int(r["id"])]
    if not cand:
        return [], None, {}, {}
    sess = [s for iid in dict.fromkeys(int(r["issue_id"]) for r in cand)
            for s in movedrow.stay(tracker.sessions_for(conn, iid)) if s.get("origin") in sessguard.BOUND_ORIGINS]
    live = None
    if sess:
        try:
            live = sessguard.registry_rows()
        except sessguard.RegistryError:
            live = None
    held = {int(r["id"]): merge_worker.held_driver_why(got[1])
            for r in cand if (got := merge_worker._held(conn, r))}
    return sess, live, held, _repair_waits(conn, cand)


def _settle_waits(conn, rows, reps):
    """`repair_wait`(다른 머지를 기다리는 수리)에 「저절로 풀리나」를 더한다 — 나머지 상태를 다 정한 뒤에 부른다. `reps` 를 고친다.

    기다리는 요청이 승인 전이거나 그 줄에 확인 불가가 있거나 그 줄이 저절로 안 풀리는 남의 정지에 막혔으면 `stuck` 이 `lane` 이다.
    정지가 저절로 풀리나는 그 정지의 수리가 정하고(`halt_repair`), 그 수리도 남의 머지를 기다릴 수 있다. 그래서 모두 막힌 것으로
    두고 풀리는 것을 하나씩 걷는다 — 서로 물고 기다리면(정지를 건 이슈가 제 줄의 남의 요청을 기다리는 교착, 이슈 #1860) 끝까지
    막힌 채로 남는다."""
    import merge_rows   # 지연 import — merge_rows 가 이 모듈을 머리에서 부른다
    todo = {rid for rid, x in reps.items() if x["key"] == "repair_wait"}
    if not todo:
        return
    by_id = {int(x["id"]): x for x in rows}
    for rid in todo:
        reps[rid] = dict(reps[rid], stuck="lane")
    unc = {_repo_of(by_id[i]) for i in uncertain_map(conn, rows) if i in by_id and by_id[i]["state"] == "running"}
    lanes = {_repo_of(by_id[reps[rid]["wait"]]) for rid in todo}
    halts = _halts(conn, lanes)
    metas = {k: merge_worker._halt_meta(conn, k) for k in halts}

    def moves(t):
        lane = _repo_of(t)
        if t["state"] == "waiting" or lane in unc:
            return False
        meta = metas.get(lane)
        if t["state"] == "running" or lane not in halts:
            return True
        return bool(meta) and (int(meta["issue"]) == int(t["issue_id"])
                               or merge_rows.repair_row({"halts": halts, "halt_meta": metas, "rows": rows}, lane) is not None
                               or self_heals(halt_repair(rows, reps, lane, meta)))
    while free := {rid for rid in todo if moves(by_id[reps[rid]["wait"]])}:
        for rid in free:
            reps[rid] = {k: v for k, v in reps[rid].items() if k != "stuck"}
        todo -= free


def _settle(conn, r, rep, sess, live, sweeps, now):
    """수리 상태(`repair_state` 의 값)에 「저절로 풀리나」를 더한다 — 안 풀리는 기다림에는 `stuck`(까닭)이 붙는다. 머지 큐,
    메뉴 숫자, 저장소 화면(`repo_state`)이 이 판정 하나를 읽는다(이슈 #20040).

    `repair_wait` 는 다른 실패의 판정에 기대므로 `_settle_waits` 가 맡는다.
    `repair_held` 는 막은 세션이 답을 기다리거나 사람이 터미널에서 띄워 쉬면 `person`, 일하는 세션이 없는데 스윕이 그 보류를 더
    집지 않으면 `unswept`, 세션을 못 읽으면 `unread` 다. 쉬는 관제소 세션은 스윕이 멈추고 수리를 띄운다
    (`sessguard.clear_for_launch`). 막은 세션이 지금 무엇을 하나는 `busy` 가 말한다(이슈 #20252) — `work`(일한다, `bg` 는 그
    세션) · `ask`(사람 답을 기다린다) · `idle`(쉰다) · `gone`(산 세션이 없다 — 스윕이 다음 점검에 띄운다). 수리 세션이 없거나 끝났어도(`failed`·`repair_over`) 이 이슈의 다른 세션이 일하면
    `repairing`(`other`)이다 — 수리 발사가 실패하면 사람에게 이슈에서 세션을 띄우라고 한다. 묶인 세션이 있는데 등록부를 못
    읽었으면 `unread` 가 붙는다."""
    key, iid = rep["key"], int(r["issue_id"])
    if rep.get("unread") or key not in ("repair_held", "repair_over", "failed"):
        return rep
    bound = [s for s in sess or () if int(s.get("issue_id") or 0) == iid and s.get("bg_id")]
    if bound and live is None:
        return dict(rep, unread=True, stuck="unread") if key == "repair_held" else dict(rep, key="failed", unread=True)
    alive = [(s, x) for s, x in ((s, _live_of(s, live or ())) for s in bound) if x is not None]
    works = next(((s, x) for s, x in alive if x["status"] not in ("idle", "waiting")), None)
    if key != "repair_held":
        if works is None:
            return rep
        s, x = works
        out = {"key": "repairing", "other": True, "bg": s["bg_id"], "issue": iid,
               "mins": _minutes_since(s.get("created"), now)}
        at = _session_last(s["bg_id"], x.get("sid") or s.get("claude_sid") or "")
        return out if at is None else dict(out, last=_minutes_since(at.isoformat(), now))
    owned = tracker.owned_bg_ids(conn) if any(x["status"] == "idle" for _, x in alive) else ()
    person = next(((s, x) for s, x in alive
                   if x["status"] == "waiting" or x["status"] == "idle" and s["bg_id"] not in owned), None)
    if person is not None:
        s, x = person
        return dict(rep, stuck="person", bg=s["bg_id"], issue=iid, busy="ask" if x["status"] == "waiting" else "idle")
    if works is not None:
        return dict(rep, bg=works[0]["bg_id"], issue=iid, busy="work")
    rest = dict(rep, busy="idle", bg=alive[0][0]["bg_id"], issue=iid) if alive else dict(rep, busy="gone")
    return rest if sweeps(r) else dict(rest, stuck="unswept")


def self_heals(rep):
    """사람이 손대지 않아도 이어지는 실패인가 — 세션이 고치는 중이거나 저절로 풀리는 기다림이다."""
    return (rep or {}).get("key") in WAIT_FAIL_KEYS and not rep.get("stuck")


def needs_hand(rep):
    """사람 손이 필요한 실패인가 — 해소됨·재등록됨·이미 들어감은 다른 손이 맡았거나 끝난 일이라 아니다."""
    return (rep or {}).get("key") in OPEN_FAIL_KEYS and not self_heals(rep)


def _is_contention(detail):
    """경합 실패인가 — 고칠 것이 없다(이슈 #551). 워커가 「경합:」으로 적는다(`merge_worker._process`)."""
    return str(detail or "").startswith("경합:")


def halt_repair(rows, repairs, repo, meta):
    """정지한 줄을 풀 수리의 상태 — 정지를 건 이슈가 그 줄에 올린 실패마다 `repairs`(`repair_map`)를 보고, 저절로 이어지는 것이
    하나라도 있으면 그것을, 없으면 가장 새 열린 실패를 낸다. 정지 기록의 요청은 처음 실패한 것 그대로라 다시 올려 또 실패하면
    수리 세션은 뒤 요청에 붙는다. 상한에 닿았으면(`merge_worker.over_limit`, 이슈 #20837) 관제소가 수리를 더 띄우지 않으니 `stuck` 이 `reds` 다 —
    일하는 세션이 있거나, 마지막 실패에 진단 세션을 띄웠고 아직 카드를 청하지 않았으면(`diagnosed`, `repair_map`) 아니다. 상한은 발사만 막고, 그 세션이 다시 올린 요청은 정지 중에도 돌아 초록이면 정지를 푼다.
    `rows` 는 새것부터(`tracker.merge_reqs`). 고른 상태에는 그 실패 행 번호가 `rid` 로 붙는다(이슈 #20252 — 수리 띄우기 단추).
    실패 행이 없으면 `{"key": "failed"}` 이고 `rid` 가 없다."""
    got = [dict(repairs[int(r["id"])], rid=int(r["id"]),
                **({"contention": True} if _is_contention(r.get("detail")) else {})) for r in rows
           if r["state"] == "failed" and int(r["issue_id"]) == int(meta["issue"])
           and int(r["id"]) >= int(meta["row"]) and _repo_of(r) == repo and repairs.get(int(r["id"]))]
    rep = (next((x for x in got if self_heals(x)), None) or next((x for x in got if x["key"] in OPEN_FAIL_KEYS), None)
           or (got[0] if got else {"key": "failed"}))
    if rep["key"] == "repairing":
        return rep
    issue = int(meta["issue"])
    last = max((r for r in rows if r["state"] == "failed" and r["issue_id"] == issue and _repo_of(r) == repo),
               key=lambda r: r["id"], default=None)    # 워커가 수리를 띄울지 마지막으로 가른 요청
    if last is not None and (repairs.get(int(last["id"])) or {}).get("diagnosed"):
        return rep
    said = str((last or {}).get("detail") or "")
    verdict = merge_worker.manual_verdict(said, sync=said.startswith(merge_worker.SYNC_HALT))
    counts = merge_worker.red_counts(rows, issue, repo)
    return dict(rep, stuck="reds") if merge_worker.over_limit(*counts, verdict) else rep


def _diagnosed(conn, rows, rids):
    """그 가운데 진단 세션까지 가고 아직 카드를 청하지 않은 요청들(이슈 #20837). 못 읽으면 없는 것으로 친다."""
    try:
        return [rid for rid, stage in redfollow.stages(conn, rows, rids).items() if stage == redfollow.DIAGNOSED_EV]
    except sqlite3.Error:
        return []


def repair_map(conn, rows, now=None, superseded=None, in_base=None):
    """failed 행마다 `repair_state` 에 「저절로 풀리나」(`_settle`)를 더한 것 → {큐 번호: 상태}. 재료를 못 읽으면 판정은 「실패」
    쪽으로 접힌다. `rows` 는 머지 요청 전부다(취소된 뒤 요청도 앞 보류를 끝낸다).

    `in_base` 는 「브랜치 끝이 base 에 들었나」다. 기본은 화면이 잰 값만 읽는 `branch_in_base_peek` 이고(조각 길은 git 을
    치지 않는다), 화면(`_page_parts`)만 `branch_in_base` 를 준다 — 해소되지도 재등록되지도 않은 실패마다
    `IN_BASE_TTL_S` 에 한 번(실측 2026-12-07: 2건, 한 건 12~18ms). 해소 판정을 받지 않았으면 같은 `in_base` 로 짓는다 —
    조각 길이 해소 판정에서 git 을 치지 않게(이슈 #20405)."""
    in_base = in_base or branch_in_base_peek
    sup = superseded or superseded_fn(rows, in_base=in_base)
    try:
        sess, live, held, waits = repair_inputs(conn, rows, sup)
    except Exception:                                   # noqa: BLE001 — 재료 하나가 화면을 죽이면 안 된다(실패로 접힌다)
        sess, live, held, waits = None, None, frozenset(), {}
    later = later_req_map(rows)
    now = now or _dt.datetime.now()
    sweeps = merge_worker.held_sweeper(rows, now=now) if held else None
    out = {}
    for r in rows:
        if r["state"] == "failed":
            rep = repair_state(r, rows, sess, live, held, now, superseded=sup, later=later,
                               in_base=in_base, waits=waits, last_fn=_session_last)
            out[int(r["id"])] = _settle(conn, r, rep, sess, live, sweeps, now)
    for rid in _diagnosed(conn, rows, [rid for rid, rep in out.items() if rep["key"] in OPEN_FAIL_KEYS]):
        out[rid] = dict(out[rid], diagnosed=True)
    _settle_waits(conn, rows, out)
    return out


def _ago(mins):
    return "방금" if not mins else f"{merge_band.dur(mins * 60)} 전"


def repair_text(rep, full=False):
    """수리 상태 한 줄 — 행 꼬리(`merge_rows`)와 판·시트(`_repair_note`, `full`)가 같이 쓴다(이슈 #20030). 세션과 무관한
    상태(해소됨·재등록됨·이미 들어감)는 빈 글이다. 끝난 세션의 마지막 활동은 `full` 에만 — 행 꼬리는 두 줄에서 잘린다."""
    rep = rep or {}
    key, mins, last = rep.get("key"), rep.get("mins"), rep.get("last")
    if rep.get("stuck") == "reds":
        return "여러 번 실패해 더 고치지 않는다"
    act = f" · 마지막 활동 {_ago(last)}" if last is not None else ""
    waited = ""
    if rep.get("waited"):
        rid, st = rep["waited"]
        waited = f" · 기다리던 큐 {rid} " + {"merged": "머지됨", "failed": "실패", "canceled": "취소됨"}.get(st, "없음")
    if key == "repairing":
        who = "이어받은 세션" if rep.get("relay") else "이 이슈의 세션" if rep.get("other") else "수리 세션"
        return (f"{who} {merge_band.dur(mins * 60)}째" if mins else f"{who} 도는 중") + act
    if key == "repair_wait":
        return f"수리 멈춤 — 큐 {rep['wait']} 머지를 기다린다" + ("(그 머지도 막혔다)" if rep.get("stuck") == "lane" else "")
    if key == "repair_idle":
        what = {"perm": "권한 답을", "ask": "물음의 답을"}.get(rep.get("ask"), "답을")
        return f"수리 세션이 멈춰 {what} 기다린다" + (f"({merge_band.dur(mins * 60)}째)" if mins else "") + waited
    if key == "repair_held":
        bg8, busy = str(rep.get("bg") or "")[:8], rep.get("busy")
        if rep.get("stuck") == "unswept":
            return "수리 발사 보류 — 저절로 다시 안 뜬다" + (f"(세션 {bg8} 쉬는 중)" if busy == "idle" and bg8 else "")
        if rep.get("driver"):                   # 막은 것은 세션이 아니라 구동기다(이슈 #20632)
            return f"수리 발사 보류 — {rep['driver']}"
        if rep.get("stuck") == "person":
            if busy == "ask":
                return f"수리 발사 보류 — 막은 세션 {bg8} 이 사람 답을 기다린다"
            if busy == "idle":
                return f"수리 발사 보류 — 사람이 띄운 세션 {bg8} 이 쉬는 중"
            return f"사람을 기다리는 세션 {bg8} 때문에 수리 발사 보류"
        # 막은 세션이 지금 무엇을 하나(이슈 #20252) — id 만으로는 그 세션이 살아 일하는지 사람이 알 수 없었다
        if busy == "work":
            return f"수리 발사 보류 — 막은 세션 {bg8} 이 일하는 중"
        if busy == "idle":
            return f"수리 발사 보류 — 막은 세션 {bg8} 이 쉬는 중, 다음 점검에 관제소가 띄운다"
        if busy == "gone":
            return "수리 발사 보류 — 막던 세션이 끝났다, 다음 점검에 관제소가 띄운다"
        return (f"산 세션 {bg8} 때문에" if bg8 else "산 세션이 있어") + " 수리 발사 보류"
    if key == "repair_over":
        return "수리 세션이 끝났는데 재등록 안 됨" + waited + (act if full else "")
    if key == "failed":
        return "수리 세션 상태를 못 읽음" if rep.get("unread") else "수리 세션이 뜬 적 없음"
    return ""


def repair_who(rep):
    """정지를 풀 수리(`halt_repair`·`merge_rows.halt_fixing` 의 값)에 **지금 일하는 세션이 있나**(이슈 #20252) →
    `work`(세션이 일한다 — 수리 세션이거나 보류를 건 세션) · `wait`(일하는 세션은 없지만 기다리면 이어진다 — 다른 머지 기다림,
    쉬는 관제소 세션을 다음 점검이 멈추고 띄움) · `ask`(수리 세션이 살아 사람 답을 기다린다) · `none`(아무도 안 고친다 — 수리
    세션을 돌려야 한다) · `stuck`(사람이 다른 것을 먼저 풀어야 한다 — 기다리는 요청이 막힘·확인 불가) · `unknown`(못 읽었다) ·
    `nofix`(고칠 실패가 없다 — 이미 들어감·재등록됨·해소됨, 남은 것은 정지 해제)."""
    rep = rep or {}
    key, stuck = rep.get("key"), rep.get("stuck")
    if rep.get("unread") or stuck == "unread":
        return "unknown"
    if key in ("landed", "reregistered", "superseded"):
        return "nofix"
    if key == "repairing":                      # 확인 불가가 막아도(`unc`) 세션은 일한다
        return "work"
    if key == "repair_idle":
        return "ask"
    if stuck in ("unc", "lane"):
        return "stuck"
    if stuck:                                   # reds · person · unswept — 저절로 안 뜬다
        return "none"
    if key == "repair_held":
        return "work" if rep.get("busy") == "work" else "wait"
    if key == "repair_wait":
        return "wait"
    return "none"                               # failed(뜬 적 없음) · repair_over(끝났는데 재등록 안 됨)


# 정지 행 꼬리의 첫 토막 — 지금 일하는 세션이 있나를 먼저 말한다(이슈 #20252)
WHO_WORD = {"work": "수리 세션 일하는 중", "wait": "일하는 세션 없음 · 기다리면 이어진다",
            "ask": "일하는 세션 없음 · 수리 세션이 답을 기다린다", "none": "일하는 세션 없음 · 수리 세션을 돌려야 한다",
            "stuck": "일하는 세션 없음 · 먼저 풀 것이 있다", "unknown": "수리 세션이 일하는지 못 읽었다",
            "nofix": "고칠 실패 없음 · 원인을 보고 정지를 푼다"}
NEED_LAUNCH = "수리 세션을 돌려야 한다"


def can_launch(rep):
    """정지 행·카드에 「수리 세션 띄우기」가 서나 — 아무도 안 고치고(`repair_who` 가 `none`) 띄울 실패 행(`rid`)을 안다. 서지 않는 셋:
    막은 세션이 사람을 기다린다(`stuck` 이 `person` — 한 이슈에 산 세션은 하나라 `sessguard.clear_for_launch` 가 거절한다, 할 일은
    그 세션에 답하거나 끝내는 것), 상한(`reds` — 워커가 일부러 보통 수리를 멈췄고 진단 세션·결정 카드·알림이 맡는다, `gate.red_end`), 경합 실패
    (`contention` — 고칠 것이 없다)."""
    rep = rep or {}
    return (repair_who(rep) == "none" and bool(rep.get("rid")) and rep.get("stuck") not in ("person", "reds")
            and not rep.get("contention"))


def halt_since(reason):
    """정지 사유 글 머리의 정지 시각(`merge_worker._set_halt` 가 `YYYY-MM-DDTHH:MM:SS · …` 로 적는다) → datetime 또는 None."""
    try:
        return _dt.datetime.fromisoformat(str(reason or "")[:19])
    except ValueError:
        return None


def halt_alert(repo, meta, rep, since=""):
    """정지했는데 아무도 안 고치는 줄의 알림 → `(dedup, 제목, 본문)` 또는 None(이슈 #20252). 정지 한 번에 한 통이다 — 열쇠가
    저장소·정지를 건 행·이어 빨강 수(`meta["reds"]`)·정지 시각(`since`, 정지 사유 머리)이라 같은 정지는 몇 tick 이 지나도 같은
    열쇠이고(알림 원장이 dedup 으로 거른다), 같은 이슈가 다시 빨강이거나 풀었다가 다시 서면 새 열쇠다. 누가 세웠는지 모르는
    정지(`meta` 없음), 고치는 손이 있거나 띄울 실패 행(`rid`)을 모르는 정지, 상한(`reds` — 진단 세션·결정 카드·알림이 맡는다)은
    None."""
    if (not meta or rep is None or repair_who(rep) != "none" or not rep.get("rid")   # None = 고친 요청이 큐에 있다
            or rep.get("stuck") == "reds"):
        return None
    text = repair_text(rep)
    return (f'halt-norepair:{repo}:{int(meta["row"])}:{int(meta["reds"])}:{since}',
            f"{_repo_label(repo)} 머지 큐 정지 · 수리 없음",
            f'{text + " — " if text else ""}{NEED_LAUNCH}. 머지 큐 화면 정지 행에서 띄운다.')


# 판·시트에서 상태 글 아래 서는 「그래서 사람은」 한 줄
_REPAIR_NEXT = {
    "repairing": "고치면 세션이 같은 브랜치를 다시 등록한다.",
    "repair_wait": "그 요청이 머지되면 관제소가 이 이슈를 깨워 다시 등록하게 한다.",
    "repair_idle": "대화에서 답하면 이어 간다.",
    "repair_held": "그 세션이 끝나면 관제소가 수리 세션을 띄운다.",
    "repair_over": "사람 손이 필요하다 — 대화를 읽고 이어 가게 하거나 재시도한다.",
    "failed": "사람 손이 필요하다 — 이슈에서 세션을 띄우거나 재시도한다.",
}
# 저절로 안 풀리는 기다림은 막힌 까닭(`stuck` — `_settle`·`_settle_waits`·`halt_repair`·`merge_rows.halt_fixing`)의 줄이 위 표를 갈음한다
_STUCK_NEXT = {
    "lane": "사람 손이 필요하다 — 그 요청을 승인하거나 그 줄의 정지를 푼다.",
    "person": "사람 손이 필요하다 — 그 세션에 답하거나 그 세션을 끝낸다.",
    "unswept": "사람 손이 필요하다 — 이슈에서 세션을 띄우거나 재시도한다.",
    "unread": "막은 세션이 일하는지 못 읽었다 — 이슈에서 세션을 본다.",
    "reds": "사람 손이 필요하다 — 실패한 까닭을 본다.",
    "unc": "고친 요청이 와도 확인 불가를 풀기 전에는 돌지 않는다.",
}


def _repair_note(repair):
    """판·시트의 수리 상태 — 상태 한 줄, 그 세션 대화로 가는 링크(이슈 대화 면의 그 회차 자리), 다음 할 일 한 줄."""
    text = repair_text(repair, full=True)
    if not text:
        return ""
    link = ""
    if repair.get("bg"):
        bg8 = str(repair["bg"])[:8]
        link = (f' · <a href="{ui.base()}/issues/{int(repair["issue"])}/talk#s-{ui.esc(bg8)}">'
                f'세션 {ui.esc(bg8)} 대화 보기</a>')
    stuck = repair.get("stuck")
    if repair.get("driver") and stuck not in ("unswept", "reds"):
        nxt = "구동기가 돌아오면 관제소가 수리 세션을 띄운다."
    else:
        nxt = _STUCK_NEXT.get(stuck) or _REPAIR_NEXT[repair["key"]]
    return f'<p class="meta mq-repair">{ui.esc(text)}{link}</p><p class="meta">{ui.esc(nxt)}</p>'


# ── 줄 · 손댈 것 · 도는 중 · 차례 자리(이슈 #2413 판 1 — 옛 맨 위 요약 카드 #1217 마크 2 를 갈음) ──────────────────
#
# 값은 `queue_facts` 한 곳이 모으고(`merge_rows` 의 `facts` 꼴), 행·줄 자료는 `merge_rows`, 그리기는 `merge_rows_view`
# 다. `merge_band._slot("queue", …)` 자리 하나라 `web/merge_band.js` 가 도는 중엔 4초, 아니면 30초마다 다시 받는다
# (`GET /merge/bands?k=queue` → `merge_band.queue_slot` → `live_slot_html`). **조각 길은 git·휴일 판정·워크트리 목록을
# 치지 않는다** — push 대기는 캐시만(`push_pending_peek`), 근무 창·push 세션은 안 부르고, 행 몸통은 빈 자리다(브라우저가
# 같은 `data-mpkeep` 의 옛 몸통을 옮겨 심는다). 몸통은 화면(`render_page`)이 30초마다 새로 그린다.


def _halts(conn, keys=None):
    """정지한 저장소 → 사유. **레지스트리 전체**를 훑는다(행이 없는 저장소도 정지해 있을 수 있다 — `render_page`).
    `keys` 를 주면 그 저장소만 — 저장소 화면(`repo_state`)은 이 프로세스의 지연 사전이 아니라 등록 표의 키로 묻는다."""
    return {k: v for k, v in (
        (k, tracker.setting_get(conn, merge_worker.halt_key(k), ""))
        for k in (config.MERGE_REPOS if keys is None else keys)) if v}


def _alive_for(alive, repo):
    """`alive` 재료에서 그 저장소 워커 값 — 저장소별 사전(`render_page`, 이슈 #1538)이면 그 칸(없으면 False), `...` 이면
    지금 `/proc` 을 훑고(`worker_alive(repo)`), 그 밖(True·False·None)은 그대로다."""
    if alive is ...:
        return worker_alive(repo)
    if isinstance(alive, dict):
        return alive.get(repo, False)
    return alive


def _deploying():
    """배포가 도는 중인가 — 배포하는 저장소가 있을 때만 배포 락을 비대기로 잰다. 못 재면 아니라고 본다."""
    if not _deploy_repos():
        return False
    try:
        return bool(merge_worker.deploy_running())
    except OSError:
        return False


def lane_scope():
    """지금 화면이 보는 저장소의 머지 줄(이슈 #20179 판 4 작업 6) → None(「전체」 — 줄 전부) 또는 범위 키. 잠시 보기가 이긴다
    (`ui.shown_scope()`). 줄이 없는 범위(저장소 없음·안 정함·등록 표에 줄이 없는 키)도 그 키 그대로다 — 화면이 빈 상태를 세운다."""
    return ui.shown_scope()


def deploy_doc_href(label):
    """줄 이름 → `docs/merge-and-deploy.md` 의 그 저장소 절 주소(접두 없는 콘솔 경로, 이슈 #20179 판단 63). `## 1.` 아래 `###` 절
    가운데 머리에서 번호와 `_DOC_HEAD_WORDS` 를 뺀 글이 줄 이름과 **똑같은** 절이 하나일 때만이다. 낱말 하나만 견주면 「관제소」가
    「관제소 앱 저장소」 절에도 맞아 링크가 사라진다(이슈 #20759). 없거나 둘 이상이면 빈 글 — 문서 첫머리로 보내지 않는다(새로 등록한
    저장소는 링크가 없다).
    절 읽기는 `docsections.doc_info`(파일 서명이 같으면 쥔 값)다."""
    import docs_page     # 지연 import — 문서 화면 모듈은 머지 큐 화면에만 쓴다
    import docsections
    if not label:
        return ""
    info = docsections.doc_info(os.path.join(docs_page.CONSOLE_DIR, DEPLOY_DOC))
    hits = [s for s in info.sections if s.level == 3 and s.parent.split()[:1] == ["1."]
            and [w for w in s.heading.split()[1:] if w not in _DOC_HEAD_WORDS] == label.split()]
    return docs_page.doc_href(DEPLOY_DOC, hits[0].anchor) if len(hits) == 1 else ""


DEPLOY_DOC = "merge-and-deploy.md"       # 머지·배포 정본(이슈 #20165) — 고른 줄의 카드 머리가 그 저장소 절로 잇는다
_DOC_HEAD_WORDS = ("저장소", "포크")       # 저장소 절 머리에서 이름이 아닌 말(「1.3 관제소 저장소」·「1.6 포크 EdgeSquare-vapid」)


def queue_facts(conn, now, *, rows=None, halts=None, repairs=None, pending_fn=None, shown=(), only=None, line=...):
    """머지 큐 행·줄 재료 한 벌(`merge_rows` 의 `facts` 꼴, 이슈 #2413). 화면은 이미 읽은 `rows`·`halts`·`repairs` 와
    `pending_fn=push_pending_cached` 를 넘기고, 조각은 안 넘겨 여기서 읽는다(push 대기는 캐시만 — `push_pending_peek`).

    워커 확인은 자동 차례가 있는 저장소만(`worker_alive`), 머지 뒤 작업은 명시 `--repo` 워커만(`worker_lanes`),
    배포 락은 배포 저장소가 있을 때만 잰다. 실패 요약(`fail_briefs`)은 손댈 것 실패와 정지를 건 행만, 이슈 제목은
    살아 있는 행과 손댈 것 행만 — 둘 다 게이트 로그를 안 읽는 묶음 질의다. 오늘 끝남 몫은 화면이 더한다.

    `shown` 은 배포 판정에 더할 행(`deploy_marks` 의 둘째 인자) — 전부 보기 화면은 행 전부를 넘겨 옛 종결 행에도
    배포 알약이 서게 한다. 기본 화면의 오늘 머지는 저장소마다 최근 `DEPLOY_PROBE` 건 안이라 빈 값이면 된다.

    `only` 는 보는 저장소의 줄 키(`lane_scope`, 이슈 #20179 판 4) — 주면 행·정지가 그 줄 것만 남고 `facts["only"]` 로 줄 행
    (`merge_rows.lane_rows`)도 그 줄 하나다. 오늘 정지 요약은 행 전부로 센다 — 끝난 실패의 판정 기억(`_HALT_MEMO`)이 범위를 바꿀
    때마다 버려지지 않게. 그 줄 조각만 고르는 것은 정지 줄(`_halts_html` 의 `only`)이다. `line` 은 부른 쪽이 이미 읽은 시험 줄
    (`linestate.safe` 의 것)이고, 안 넘기면 여기서 읽는다(이슈 #2669). 수리 판정(`repair_map`)도 거르기 전 행
    전부로 짓는다 — 해소 판정은 다른 저장소의 머지를 본다(`superseded_fn`, 이슈 #1760)."""
    import linestate    # 지연 import — 순환 피하기
    import merge_rows   # 지연 import — merge_rows 가 이 모듈을 머리에서 부른다(순환 피하기)
    rows = tracker.merge_reqs(conn) if rows is None else rows
    halts = _halts(conn) if halts is None else halts
    today = _today_halts(conn, now, rows)
    repairs = repair_map(conn, rows, now) if repairs is None else repairs      # 해소 판정은 행 전부로(`superseded_fn` 계약)
    if only is not None:
        rows = [r for r in rows if _repo_of(r) == only]
        halts = {k: v for k, v in halts.items() if k == only}
    pending_fn = pending_fn or push_pending_peek
    lb = merge_progress.live_bands(conn, now, repos=tuple(config.MERGE_REPOS))
    halt_meta = {k: merge_worker._halt_meta(conn, k) for k in halts}
    by_id = {int(r["id"]): r for r in rows}
    needs_fail = [r for r in rows if r["state"] == "failed"
                  and (repairs.get(int(r["id"])) or {}).get("key") in OPEN_FAIL_KEYS]
    meta_rows = [by_id[int(m["row"])] for m in halt_meta.values() if m and int(m["row"]) in by_id]
    brief_rows = list({int(r["id"]): r for r in needs_fail + meta_rows}.values())
    title_ids = [int(r["issue_id"]) for r in rows if r["state"] in ("waiting", "approved", "running")]
    title_ids += [int(r["issue_id"]) for r in needs_fail]
    return {"now": now, "rows": rows, "halts": halts, "halt_meta": halt_meta, "repairs": repairs, "only": only,
            "halts_today": today, "today": _lane_today(today),
            "bands": lb["bands"], "normals": lb["normals"],
            "briefs": merge_progress.fail_briefs(conn, brief_rows),
            "titles": tracker.issue_titles(conn, list(dict.fromkeys(title_ids))),
            "alive": {k: worker_alive(k) for k in dict.fromkeys(_repo_of(r) for r in rows if r["state"] == "approved")},
            "owned": worker_lanes(), "unsure": mergehome.unsure(), "deploying": _deploying(),
            "pending": {k: pending_fn(k) for k in push_repos()},
            "marks": _marks_for(rows, shown, peek=pending_fn is push_pending_peek),
            "uncertain": _uncertain_for(conn, rows, peek=pending_fn is push_pending_peek),
            "lanex": _lane_extras_for(conn, now, peek=pending_fn is push_pending_peek),
            "line": linestate.for_view(conn, now.timestamp(), line=line),
            "auto": defaults.raw(conn, "merge.auto") == "1"}


_HALT_MEMO = {}   # 끝난 실패 행의 정지 판정 — 번호 → (끝난 시각, 요약, 판정). 오늘 실패만 남는다(`merge_halts._verdict`)


def _today_halts(conn, now, rows):
    """오늘 정지 요약(`merge_halts.today_halts`, 이슈 #20179 판 3) — 줄 표 「오늘 머지」·「오늘 정지」 칸과 오늘 끝남
    머리 아래 정지 줄이 같이 쓴다. 4초 조각 길에서도 돌므로 끝난 행의 게이트 로그는 번호로 기억한다(`_HALT_MEMO`).
    계산이 터지면 None 이다 — 칸은 「—」, 정지 줄은 빈 글이고 화면은 선다(실패는 stderr 한 줄)."""
    try:
        return merge_halts.today_halts(conn, now, gatelog.read, rows=rows, memo=_HALT_MEMO)
    except Exception as e:                              # noqa: BLE001 — 보조 셈이 화면을 죽이면 안 된다
        print(f"[merge_queue] 오늘 정지 집계 실패: {e!r}", file=sys.stderr, flush=True)
        return None


def _lane_today(summary):
    """줄마다 오늘 값 → `{키: {"merged", "halts", "minutes"}}`(등록 표 전부). 요약이 None 이면 빈 사전 — 줄 표 칸은 「—」."""
    if summary is None:
        return {}
    by, merged = summary.get("by") or {}, summary.get("merged") or {}
    return {k: {"merged": int(merged.get(k, 0)), "halts": int((by.get(k) or {}).get("n", 0)),
                "minutes": int((by.get(k) or {}).get("minutes", 0))} for k in config.MERGE_REPOS}


def _clean_lane_answer(ans):
    """플러그인 답의 `gate` 꼴을 다듬는다 — `runs` 는 dict 만 남긴 목록, `last` 는 dict 아니면 None, `last.lanes` 는 dict 만.
    꼴이 어긋난 답이 `merge_rows.batch_word`·`merge_lane.batch_html` 에서 던지지 않게(리뷰 Minor 4). `gate` 가 dict 가
    아니면 뺀다."""
    if not isinstance(ans, dict):
        return None
    gate = ans.get("gate")
    if gate is None:
        return ans
    if not isinstance(gate, dict):
        return {k: v for k, v in ans.items() if k != "gate"}
    runs = gate.get("runs")
    gate = dict(gate, runs=[x for x in runs if isinstance(x, dict)] if isinstance(runs, list) else [])
    last = gate.get("last")
    if "last" not in gate or last is None:
        pass
    elif not isinstance(last, dict):
        gate["last"] = None
    else:
        lanes = last.get("lanes")
        gate["last"] = dict(last, lanes=[x for x in lanes if isinstance(x, dict) and x.get("key")]
                            if isinstance(lanes, list) else [])
    return dict(ans, gate=gate)


def _lane_answer(key, spec, now):
    """조각 자리 `merge.lane`(이슈 #2415)의 첫 dict 답(꼴을 다듬어서) — 그 저장소를 맡은 플러그인이 없으면 None."""
    import plugin_registry   # 지연 import — 플러그인 등록부는 화면 길에서만 친다
    return _clean_lane_answer(next((v for v in plugin_registry.fragment_results("merge.lane", repo=key, spec=spec,
                                                                               now=now) if isinstance(v, dict)), None))


def _lane_extras(conn, now):
    """줄 곁 값(판 3) — 저장소마다 merge.lane 답·다음 push 시각·머지 뒤 훅 마지막 실행·장비 이름. 칸마다 접는다
    (그 칸만 None·빈 글·빈 목록·빈 이름 — 화면을 죽이지 않는다). **30초 화면 길에서만** 부른다(`_lane_extras_for`)."""
    out = {"lane": {}, "push_next": {}, "hooks": {}, "hosts": {}}
    for key, spec in config.MERGE_REPOS.items():
        try:
            out["lane"][key] = _lane_answer(key, spec, now)
        except Exception:   # noqa: BLE001
            out["lane"][key] = None
        try:
            ps = push_spec(key) or {}
            nxt = batch.next_run_at(conn, ps["job"], now) if ps.get("how") == "batch" and ps.get("job") else None
            out["push_next"][key] = nxt.strftime("%Y-%m-%dT%H:%M:%S") if nxt else ""
        except Exception:   # noqa: BLE001
            out["push_next"][key] = ""
        try:
            out["hooks"][key] = batch.merge_hook_last(conn, key)
        except Exception:   # noqa: BLE001
            out["hooks"][key] = []
        try:
            out["hosts"][key] = merge_lane.hosts_of(key)
        except Exception:   # noqa: BLE001
            out["hosts"][key] = {"short": "", "long": "", "laptop": ""}
    return out


_LAST_LANEX = {}   # 화면(30초) 길이 마지막으로 잰 줄 곁 값 — 조각 길은 이것만 다시 쓴다(판 3)


def _lane_extras_for(conn, now, *, peek):
    """줄 곁 값. 화면 길은 `_lane_extras` 로 재고 남기며, 조각 길(`peek`)은 읽기 없이 화면이 남긴 값을 다시 쓴다
    (`_uncertain_for` 와 같은 갈래 — 줄 칸이 4초마다 「—」로 깜박이지 않는다). 화면이 아직 안 쟀으면 빈 값이다."""
    if peek:
        return _LAST_LANEX.get("v", {})
    lx = _lane_extras(conn, now)
    _LAST_LANEX["v"] = lx
    return lx


_LAST_MARKS = {}   # 화면(30초) 길이 마지막으로 잰 배포 판정 — 조각 길은 이것만 다시 쓴다


def _marks_for(rows, shown, *, peek):
    """배포 판정. 화면 길은 `deploy_marks` 로 재고 그 값을 남긴다. 조각 길(`peek`)은 git 을 치지 않고 화면이 남긴
    값을 다시 쓴다 — `deploymark` 는 실패를 기억하지 않아, 부하 중 git 이 시한에 걸리면 4초 조각마다 요청 스레드를
    최대 10초씩 붙잡기 때문이다(#2413 리뷰). 화면이 아직 안 쟀으면 빈 판정({})이다."""
    if peek:
        return _LAST_MARKS.get("v", {})
    marks = deploy_marks(rows, list(shown))
    _LAST_MARKS["v"] = marks
    return marks


def uncertain_map(conn, rows):
    """확인 불가 요청 → 그 일의 바뀐 때(이슈 #2413 판 2). `work` 의 `merge_local`·`uncertain` 일마다 페이로드 `request`,
    그리고 `rows` 가운데 `work_id` 가 그 일인 요청 — `merge_worker.clear_uncertain` 이 일을 찾는 두 길과 같다.
    질의는 `work.open_rows` 하나다."""
    by_work = {}
    for r in rows:
        if r.get("work_id"):
            by_work.setdefault(int(r["work_id"]), []).append(int(r["id"]))
    out = {}
    for w in work.open_rows(conn, "merge_local"):
        req = (w.get("payload") or {}).get("request")
        if isinstance(req, int) and not isinstance(req, bool):
            out[req] = w["updated"]
        elif isinstance(req, str) and req.isdecimal():
            out[int(req)] = w["updated"]
        for rid in by_work.get(int(w["id"]), ()):
            out[rid] = w["updated"]
    return out


_LAST_UNC = {}   # 화면(30초) 길이 마지막으로 잰 확인 불가 — 조각 길은 이것만 다시 쓴다


def _uncertain_for(conn, rows, *, peek):
    """확인 불가 모음. 화면 길은 `uncertain_map` 으로 재고 남기며, 조각 길(`peek`)은 질의 없이 화면이 남긴 값을 다시
    쓴다(`_marks_for` 와 같은 갈래). 늦어도 해가 없다 — 그리는 쪽은 `running` 행만 확인 불가로 본다."""
    if peek:
        return _LAST_UNC.get("v", {})
    unc = uncertain_map(conn, rows)
    _LAST_UNC["v"] = unc
    return unc


def _hold_html(conn, only):
    """줄 카드 발치의 「관제소 배포를 멈춰 두었다」(이슈 #20816, `deployhold.facts`). 멈춘 것이 없거나 다른 저장소의 줄만 보면 빈 글.
    재료를 못 읽은 것이 화면을 세우지 않는다(stderr 한 줄)."""
    if only not in (None, mainfix.REPO_KEY):
        return ""
    try:
        import deployhold      # 지연 import — deployhold 가 이 모듈을 부른다
        held = deployhold.facts(conn)
        return merge_rows_view.hold_line(held) if held else ""
    except Exception as e:                              # noqa: BLE001 — 보조 한 줄이 화면을 죽이면 안 된다
        print(f"[merge_queue] 멈춰 둔 배포 읽기 실패: {e!r}", file=sys.stderr, flush=True)
        return ""


def live_slot_html(conn, now=None, *, token="", facts=None, bodies=None, line=...):
    """줄 + 손댈 것 + 도는 중·차례 자리(`.mp-slot[data-mpk=queue]`). `facts` 는 화면이 모은 재료(없으면 여기서 모은다),
    `bodies` 는 `{"mq<id>"|"lane-<키>": 몸통 HTML}` — None 이면(조각) 모든 행이 빈 몸통이다. 도는 행이 있으면 4초 받기.
    `token` 은 옛 호출 꼴로 남았다 — 조각에는 폼이 없다(단추는 화면이 그린 몸통 안에만)."""
    import merge_rows   # 지연 import — 순환 피하기
    del token
    now = now or _dt.datetime.now().replace(microsecond=0)
    facts = queue_facts(conn, now, only=lane_scope(), line=line) if facts is None else facts
    li = merge_rows.live_items(facts)
    needs = merge_rows.halt_items(facts) + li["needs"]      # 정지 행이 맨 위, 머리 수도 함께 센다(이슈 #20115 결정 4)
    only = facts.get("only")                                # 보는 저장소의 줄 하나면 「<이름> 머지」와 정본 절 링크(판단 63)
    title, doc = ("저장소별 머지", "") if only is None else (f"{_repo_label(only)} 머지", deploy_doc_href(_repo_label(only)))
    lanes = merge_rows.lane_rows(facts)
    inner = ('<div class="mq-live" data-mplive>' + merge_rows_view.stale_line()
             + merge_rows_view.lanes_section(lanes, bodies, title=title, doc=doc, foot=_hold_html(conn, only))
             + merge_rows_view.list_section("needs", "손댈 것", str(len(needs)), needs, bodies)
             + merge_rows_view.list_section("live", "도는 중 · 차례", merge_rows.live_head(li["live"]), li["live"],
                                            bodies)
             + '</div>')
    # 불려서 시작하는 중인 머지는 요청이 아직 `approved` 다 — 그래도 4초마다 받는다
    busy = any(r["state"] == "running" for r in facts["rows"]) or any(ln["kind"] == "call" for ln in lanes)
    return merge_band._slot("queue", inner, busy, now)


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


def deploy_probe(rows, key, mark_sha, shown_ids=frozenset()):
    """(후보 행, 판정, 창 밖 머지 행이 있나) — 배포 알약이 재는 재료 한 벌. 후보는 그 저장소의 머지 sha 가 있는 행 가운데
    최근 `DEPLOY_PROBE` 건과 `shown_ids` 에 든 행이고, 판정은 `deploymark.deployed_split` 의 (배포됨, 배포 전) 또는 None.
    `/update` 화면(`updateinfo.author_pending`)이 같은 함수로 세어 두 화면이 같은 수를 말한다(이슈 #20310)."""
    mine = [r for r in rows if _repo_of(r) == key and links.merge_sha_of(r)]
    cand = [r for i, r in enumerate(mine) if i < DEPLOY_PROBE or int(r["id"]) in shown_ids]
    split = deploymark.deployed_split((config.merge_repo(key) or {}).get("path", ""), mark_sha,
                                      [links.merge_sha_of(r) for r in cand])
    return cand, split, len(mine) > len(cand)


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
        cand, split, _more = deploy_probe(rows, key, mark["sha"], shown_ids)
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
    name = f"{ui.esc(_repo_label(key))} 배포"
    # 관제소가 든 저장소의 배포 줄은 이름이 업데이트 화면으로 잇는다(이슈 #20310, 설계서 #20253 판 4 5절) — 그 화면이 이 관제소의 버전이다
    if key == _self_key():
        name = f'<a href="{ui.base()}/update" title="이 관제소의 버전 — 업데이트 화면">{name}</a>'
    mark = info["mark"]
    if mark is None:
        why = DEPLOY_ERR_TEXT if info.get("err") else DEPLOY_NONE_TEXT
        return _srow(f'<span{ui.tip(tip)}><b>{name}</b> · {ui.esc(why)}</span>', "",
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
    return _srow(f'<span{ui.tip(tip)}><b>{name}</b>'
                 + (" — " + " · ".join(parts) if parts else "") + "</span>", pill, repo=key, role="deploy")


def _self_key():
    """관제소가 든 머지 저장소 키 — `updateinfo.repo_key` 와 같은 값(못 쟀으면 `watchdog`)."""
    import updateinfo
    return updateinfo.repo_key()


def _auto_card(token, auto, halted_labels=(), locked=False):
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
            + f'<button type="submit" class="btn ghost sm"{" disabled" if locked else ""}{ui.tip(tip)}>{btn}</button>'
            '</form>' + (view.lock_link(merge_worker.auto_key()) if locked else ""))     # 팀이 잠갔다(이슈 #20575) — 단추가 꺼지고 링크가 선다
    return _srow(f'<b>머지 큐</b> {ui.esc(label)}', side)


def _halt_card(token, repo, halted, *, repair=None, queued=None, fixing=None):
    """정지 배너 — **크게 말한다**. 저장소 하나당 한 장이다.

    잊힌 정지는 "아무 일도 안 하는 큐" 라 조용한 실패의 전형이다. 그래서
    ① 목록보다 위 ② 실패 상자(`ui.alert`) ③ 무엇이 세웠는지(브랜치·사유·
    시각) ④ 해제 버튼을 한자리에 둔다. 등록한 세션은 "곧 처리한다" 는 답을
    받고 손을 뗀 상태라, 이 화면이 말하지 않으면 아무도 모른다.

    배너도 버튼도 **그 저장소 것이다**(#170) — 버튼 하나가 전부를 풀면 사람이
    원인을 본 적도 없는 저장소의 게이트 red 까지 같이 지운다. 그래서 해제
    경로에 `?repo=` 를 실어 보낸다.

    해제는 워커를 깨우므로 확인 둘째 걸음이다(이슈 #2413 판 2, 판단 23·25). 수리 요청(`merge_rows.repair_row`)이
    있거나, 아직 없어도 세션이 고치는 중이면(`fixing` — `merge_rows.halt_fixing` 이 저절로 이어지는 것) 「보통은 기다린다」를 먼저
    말하고 단추를 테두리로 낮춘다. 저절로 안 풀리는 `fixing` 은 상태와 할 일만 말한다. `queued` 는 그 줄의 자동 차례 수 — 모르면(None,
    재료 실패 화면) 수를 말하지 않는다(모르는 수를 0 으로 단정하지 않는다)."""
    label = _repo_label(repo)
    behind = "뒤 차례가 돈다" if queued is None else f"뒤 차례 {int(queued)}건이 돈다"
    if repair:
        note = (f'<p class="meta">보통은 기다린다 — 수리(큐 {int(repair["id"])})가 초록이면 스스로 풀린다. '
                '도는 게이트를 멈추는 길은 없다(워커가 락을 쥔다).</p>')
        msg = (f"수리(큐 {int(repair['id'])})가 아직 돈다. 지금 풀면 {label} 줄의 {behind} — "
               "원인을 봤을 때만 푼다.")
    elif self_heals(fixing):
        note = ('<p class="meta">보통은 기다린다 — 고친 요청이 올라와 초록이면 스스로 풀린다.</p>' + _repair_note(fixing))
        msg = (f"고치는 일이 아직 안 끝났다({repair_text(fixing)}). 지금 풀면 {label} 줄의 {behind} — "
               "원인을 봤을 때만 푼다.")
    else:
        note = _repair_note(fixing) if fixing else ""
        msg = f"{label} 큐를 다시 돌린다. {behind} — 원인을 봤을 때만 푼다."
    if fixing and not repair:
        # 지금 일하는 세션이 있나를 먼저 말한다(이슈 #20252) — 아무도 안 고치면 「수리 세션을 돌려야 한다」와 띄우기 단추
        note = f'<p class="meta mq-who"><b>{ui.esc(WHO_WORD[repair_who(fixing)])}</b></p>' + note
    launch = _launch_form(token, fixing) if fixing and not repair and can_launch(fixing) else ""
    waits = bool(repair) or self_heals(fixing)
    return (ui.alert(f"{label} 머지 큐가 정지했다 — 아무것도 안 밀고 있다",
                     halted,
                     ("원 저장소를 따라 받다 충돌하면 그 뒤 머지도 같은 자리에서 막혀 "
                      if f" {merge_worker.SYNC_HALT} — " in (halted or "")
                      else "게이트 red 는 기준 브랜치가 의심되거나 설정이 늘 세우라고 할 때 ")
                     + ("큐를 세운다. 지금은 고치는 중이다" if waits else "큐를 세운다. 원인을 확인한 뒤 해제해야 다시 돈다"))
            + '<div class="card">' + note + launch
            + _confirm_form(f"/merge/resume?repo={repo}", token, f"{label} 정지 해제 — 큐 다시 돌리기",
                            "play_circle", msg, ghost=waits or bool(launch))
            + '</div>')


LAUNCH_LABEL = "수리 세션 띄우기"


def _launch_form(token, fixing):
    """정지 카드의 「수리 세션 띄우기」(이슈 #20252) — `POST /merge/<실패 행>/repair`, 확인 둘째 걸음. 워커가 실패 때 띄우는 것과
    같은 발사(`merge_worker.launch_repair`)라 가드·로그·알림이 같다."""
    rid = int(fixing["rid"])
    return _confirm_form(
        f"/merge/{rid}/repair", token, LAUNCH_LABEL, REPAIR_ICON,
        f"큐 {rid} 의 수리 세션을 띄운다 — 워커가 실패 때 띄우는 것과 같은 세션이다(그 브랜치 워크트리, 권한 생략). "
        "이 이슈에 일하는 세션이 있으면 띄우지 않고 보류로 남긴다.",
        form_attrs=" data-launch")        # 셸 제출 가드가 누른 단추를 「띄우는 중」으로 잠근다(길면 20초)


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
# Claude 세션)가 제 스케줄대로 민다(시각의 정본은 설정 화면 머지 큐 카드 — 여기
# 적으면 낡는다, #760 G3-5·#20168). 「지금 push」는 그 잡을 **수동으로 당기는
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
        pc = mergehome.where(repo)
        if pc is not None:
            return mergehome.pending(repo, pc, path)
        # 받기 번호·상태·결과는 `fetchstate` 가 센다(이슈 #1374 C28) — 명령은 그대로 `_git` 이 친다
        rc, out = fetchstate.fetch(repo, path, _git)
        if rc != 0:
            return None, f"fetch 실패: {out.strip()[:120]}"
    except (OSError, subprocess.SubprocessError, ValueError, IndexError, farside.Trouble) as e:
        return None, f"{e.__class__.__name__}: {e}"[:160]
    return count_ahead(path, base)


def count_ahead(path, base):
    """(기준 브랜치에서 아직 안 민 커밋 수, 오류) — 받아 둔 `origin/<base>` 와 견준다."""
    try:
        rc, out = _git(path, "rev-list", "--count", f"origin/{base}..{base}",
                       timeout=30)
        if rc != 0:
            return None, f"rev-list 실패: {out.strip()[:120]}"
        return int(out.strip().splitlines()[-1]), ""
    except (OSError, subprocess.SubprocessError, ValueError, IndexError) as e:
        return None, f"{e.__class__.__name__}: {e}"[:160]


PUSH_PENDING_TTL = 60


def push_pending_key(repo):
    """`push_pending` 캐시의 이름. 집(작업자)이 끊긴 동안 센 답은 따로 둔다 — 이어지자마자 다시 센다(이슈 #20676)."""
    return f"merge-push-pending-{repo}{'@away' if mergehome.stuck(repo) else ''}"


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
            push_pending_key(repo), lambda: list(push_pending(repo)),
            ttl=PUSH_PENDING_TTL)
        n, err = rows
        return (None if n is None else int(n)), (err or "")
    except Exception as e:                                  # noqa: BLE001
        return None, f"{e.__class__.__name__}: {e}"[:160]


def push_pending_peek(repo=PUSH_REPO):
    """열 때 받기(`fetchstate.kick`, 이슈 #1214·#1374)와 머지 큐 조각(`queue_facts`) 용 — `push_pending_cached` 와 같은 캐시 키를 **기다리지 않고** 읽는다.

    캐시가 아예 없으면(첫 기동·만료 뒤 지움) `cache.cached_nowait` 가 백그라운드 수집을 걸고 `(None, "")` —
    「push 확인 중」. 첫 화면이 `git fetch`(최대 60초)를 물면 안 된다. 절대 동기 `git fetch` 를 부르지 않는다."""
    try:
        got = cache.cached_nowait(push_pending_key(repo), lambda: list(push_pending(repo)),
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
    표시만 보이고 정작 사유가 잘린다.

    집이 다른 PC 면(이슈 #20676) 거기서 민다. 시켜 놓고 답을 못 들었으면 첫 값이 None 이다 — 됐는지 모른다."""
    spec = config.merge_repo(repo, fresh=True)
    if spec is None:
        return False, f"모르는 저장소: {repo}"
    try:
        pc = mergehome.where(repo)
    except farside.Trouble as e:
        return False, e.why
    return push_out(spec["path"], spec["base"]) if pc is None else mergehome.push(repo, pc)


def push_out(path, base):
    """그 자리에서 `git push origin <base>` → `push_direct` 의 답. 작업자에서 관제소와 끊긴 채면 안 민다. 집은 부르는 쪽이 방금 봤다
    (`mergehome._mine`·`where`) — 여기는 부탁의 자식이라 DB 를 못 연다."""
    if why := merge_worker.permit_late()[0]:
        return False, f"밀지 않았다 — {why}"
    try:
        rc, out = _git(path, "push", "origin", base,
                       timeout=PUSH_DIRECT_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"{e.__class__.__name__}: {e}"[:600]
    text = (out or "").strip()
    if not text:
        # git 은 이미 최신이면 "Everything up-to-date" 를 내지만, 빈 출력도
        # 성공일 수 있다 — 빈 칸을 그대로 화면에 올리면 "됐다는 건가" 가 된다.
        text = "출력 없음" if rc == 0 else f"rc={rc} · 출력 없음"
    return rc == 0, text[-600:]


def running_push_session(jid, agents=None):
    """진행 중인 배치 push 세션의 bg id — 없으면 "". 판정의 정본은 `batch.running_push_session` 이다(이슈
    #2059 — 발사 게이트 `push_session_idle` 이 같은 판정으로 세 입구를 접는다). 여기는 카드가 버튼을 감추는
    표시에만 쓴다. 이름을 남긴 까닭: 카드 시험이 이 자리를 대역으로 바꾼다."""
    return batch.running_push_session(jid, agents=agents)


def _push_card(token, repo, pending, err, window, running):
    """저장소 하나의 「지금 push」 행 — 상태 카드에서 자동 처리 행 아래 저장소마다 한 줄(이슈 #1139 마크 3).

    **제목에 저장소 이름을 박는다**(#477 6항): 카드가 「지금 push」라고만 말하던
    동안 사용자가 주말 경고를 보고 claude-home push 까지 막힌 줄 알았다. 카드가
    하나뿐일 땐 제목이 화면 전체를 가리켰지만, 둘이 되면 같은 제목이 곧 오독이다.

    `pending` 은 대기 커밋 수(None = 확인 못 함, `err` 가 사유), `window` 는
    `push_window()` 의 (ok, 사유) — **창을 안 보는 저장소엔 호출부가 (True, "")
    를 준다**, `running` 은 진행 중 세션의 bg id(빈 문자열이면 없음).

    버튼을 **안 그리는 두 경우**: 대기 0건과 진행 중 세션이 있을 때(둘이 같은
    커밋을 밀려 든다 — 대신 머지 큐 설정 카드 링크). 확인 못 함(None)은 그린다 —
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
        # 근무 창 알약은 글만 — `schedule` 은 자동 차례·다음 회차 뜻 하나다(#2413 판 3, 결정 §5)
        pill = ui.pill("ok", "근무 창 안" + (f" · {reason}" if reason else ""))
    else:
        pill = ui.pill("warn", f"창 밖 — {reason}")
    if pending is None:
        count = f"대기 커밋 확인 못 함 — {err}" if err else "대기 커밋 확인 못 함"
    else:
        count = f"대기 커밋 {pending}건"
    title = f"{label} push"
    count_tip = ""
    if running:
        # `/sessions` 는 이슈 #354 에서 302 로 접혔다(그때 목적지는 판정,
        # 판정이 접힌 뒤로는 `/issues`) — "세션 화면" 이라 말하면서 이슈
        # 목록에 떨구는 꼴이다. 이 push 잡의 지난 실행이 보이는 자리는
        # 설정 화면 머지 큐 카드다 — 배치 화면 목록에서는 빠졌다(이슈 #20168).
        # 리다이렉트를 안 태우는 것은 `/pending` 이 세운 관례다.
        note = (f' · <span class="mq-sn"{ui.tip("끝나기 전엔 또 띄우지 않는다")}>'
                f'{ui.esc(spec.get("job") or "push")} 세션 <code>{ui.esc(running)}</code> 진행 중</span>'
                f' · <a href="{_merge_settings_href(repo)}">머지 큐 설정</a>')
        btn = ""
    elif pending == 0:
        why = ("밀 커밋이 없다 — " + ("누를 것이 없다." if direct else
                                    "게이트 빌드(약 20분)를 빈손으로 태우지 않는다."))
        # 「대기 커밋 0건」이 이미 말한다 — 왜 단추가 없는지는 그 글의 툴팁이다
        count_tip = why
        note, btn = "", ""
    else:
        tip = ("콘솔이 직접 민다 — 확인 한 번" if direct
               else "배치 push 세션을 당긴다 — 누르면 그 자리에서 근무 창 판정을 보이고 한 번 더 묻는다")
        # `repo` 를 hidden 으로 싣는다 — 라우트는 컬렉션 경로 하나(`/merge/push`)
        # 그대로고 대상은 폼이 말한다. 이 입력이 곧 행별 앵커라 그물도 이걸로
        # "어느 행에 버튼이 섰나" 를 잰다.
        note = ""
        btn = _push_step(token, repo, pending, window, tip=tip)
    return _srow(f'<b>{ui.esc(title)}</b> · <span{ui.tip(count_tip)}>{ui.esc(count)}</span>{note}',
                 pill + btn, repo=repo)


def _merge_settings_href(repo):
    """설정 화면의 그 저장소 머지 큐 카드 — 저장소 작업의 시각·켜고 끄기·지난 실행이 사는 자리(이슈 #20168)."""
    return f'{ui.url("/settings")}#merge-{ui.esc(repo)}'


def _pushed_banner(bg=""):
    return ('<div class="card"><div class="card-head">'
            f'<span class="card-title">{ui.icon("upload")} 지금 push 세션을 '
            '띄웠다 — 게이트 빌드 뒤 push 한다(약 20분)</span>'
            + ui.pill("ok", "발사됨") + '</div><p class="meta">발사는 '
            f'<a href="{_merge_settings_href(PUSH_REPO)}">머지 큐 설정</a>의 지난 실행에 '
            '<code>[수동·머지큐]</code> 로 남는다 — 그 표시는 띄웠다는 뜻뿐이고, push 됐는지는 origin 에, 안 했다면 그 까닭은 '
            '세션의 마지막 보고에 있다.</p></div>')


def _push_raced_banner():
    return ('<div class="card"><div class="card-head">'
            '<span class="card-title">다른 발사기가 이 슬롯을 방금 먼저 '
            '처리했다 — 아무것도 안 띄웠다</span>' + ui.pill("warn", "선점")
            + '</div><p class="meta">마침 배치 시각과 겹쳤거나 edge-push 세션이 '
              '이미 진행 중이다. 다시 누르지 마라 — '
              f'<a href="{_merge_settings_href(PUSH_REPO)}">머지 큐 설정</a>의 지난 실행에서 이미 뜬 세션을 보라.</p>'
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
            '<p class="meta">진 테스트를 한 번 더 돌려 통과하자 넘긴 머지다. 게이트가 스스로 다시 돈 것과, 게이트가 진 뒤 워커가 그 테스트만 '
            '다시 돈 것을 함께 센다. 한 테스트가 '
            f'{merge_worker.FLAKY_WINDOW_DAYS}일 안에 {merge_worker.FLAKY_ISSUE_AT}번에 닿거나 서로 다른 이슈의 요청 '
            f'{merge_worker.FLAKY_ACROSS_AT}개를 흔들면 이슈를 하나 올린다. 그 이슈를 바로 띄울지는 '
            f'<a href="{ui.base()}/settings?at=flaky.launch">설정</a>이 정한다.</p>'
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


def superseded_fn(rows, in_base=None):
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
    있어(큐 729) 「브랜치가 있었는데 다른 이유로 실패한」 행까지 남의 머지로 지우면 안 된다.

    **브랜치 끝이 이미 base 에 든 실패도 해소다**(이슈 #20405): 다른 이름의 브랜치에 얹혀 착지한 실패(큐 2675 — `pan4` 끝이
    `p4-3` 머지로 main 에 들었다)는 위 두 규칙으로 안 만나 화면·API 가 「머지 실패」로 남겼다. 위 둘로 안 접힌 실패만
    `in_base`(기본 `branch_in_base` — git 을 치지만 실패마다 60초 기억이고, 대개 0~몇 건이다)로 잰다. 못 재면(None)
    접지 않는다 — 모르는 것을 해소로 숨기면 사람이 다시 올려야 할 일이 사라진다."""
    merged_last = {}
    merged_by_branch = {}      # (브랜치, 그 PC) → {저장소: 마지막 merged id} — 저장소 오판별 해소용(이슈 #1760)
    landed = {}                # 큐 번호 → 브랜치 끝이 base 에 들었나(이슈 #20405)
    for r in rows:
        if r["state"] == "merged":
            key = _same_work(r)
            merged_last[key] = max(merged_last.get(key, 0), r["id"])
            per = merged_by_branch.setdefault((r["branch"], r.get("pc") or ""), {})
            per[_repo_of(r)] = max(per.get(_repo_of(r), 0), r["id"])

    def _superseded(r):
        if r["state"] != "failed":
            return False
        if merged_last.get(_same_work(r), 0) > r["id"]:
            return True
        if ((r.get("detail") or "").startswith(merge_worker.BRANCH_ABSENT_HEAD)
                and any(rid > r["id"] for repo, rid in merged_by_branch.get((r["branch"], r.get("pc") or ""), {}).items()
                        if repo != _repo_of(r))):
            return True
        rid = int(r["id"])
        if rid not in landed:                  # 한 판정 안에서는 실패마다 한 번만 잰다(화면이 행마다 여러 번 묻는다)
            landed[rid] = (in_base or branch_in_base)(r) is True
        return landed[rid]
    _superseded.landed = landed                # 얹혀 든 실패의 갈래를 `repair_state` 가 「이미 들어감」으로 말하게
    return _superseded


# 「다음 할 일」의 머지 실패(이슈 #1327 결정 8) — 브랜치가 base 에 들었나를 잰 값의 기억. 화면이 열릴 때마다 실패
# 요청 수만큼 git 을 치지 않게 같은 (저장소, 브랜치, base, 요청) 는 이 시간 동안 다시 재지 않는다.
IN_BASE_TTL_S = 60
_IN_BASE_MEMO = {}


def branch_in_base(row):
    """요청 행의 브랜치 끝이 그 저장소 로컬 base 에 이미 들었나 — True·False, 못 재면 None.

    `git merge-base --is-ancestor <branch> <base>` 의 rc 0 이 「들었다」, 1 이 「안 들었다」다. 브랜치가 지워졌으면 등록 때
    끝(`head_sha`)으로 한 번 더 묻는다 — 얹혀 착지한 브랜치는 정리가 지운다(이슈 #20030). 안 들었는데 등록 때 끝은 들었으면
    등록 뒤에 붙은 커밋의 내용까지 base 에 있을 때만 「들었다」다(`_tail_in_base`, 이슈 #20754). 등록 밖 저장소·
    그 sha 도 모르는 브랜치·git 오류는 None(모른다)이라 부르는 쪽은 「아직 안 든 실패」로 남긴다 — 모르는 것을 해소됐다고
    숨기면 사람이 다시 올려야 할 일이 사라진다."""
    key = (_repo_of(row), row.get("branch"), row.get("base"), row.get("id"))
    now = time.monotonic()
    hit = _IN_BASE_MEMO.get(key)
    if hit is not None and now - hit[0] < IN_BASE_TTL_S:
        return hit[1]
    spec = config.merge_repo(_repo_of(row))
    got, tail = None, False
    if spec is not None and row.get("branch") and row.get("base"):
        try:
            base = merge_worker._home_base(_repo_of(row), spec["path"], row["base"]) or row["base"]
            tip = merge_worker._ref(row)
            rc, _out = _git(spec["path"], "merge-base", "--is-ancestor", tip, base, timeout=10)
            got = True if rc == 0 else False if rc == 1 else None
            if rc != 0 and row.get("head_sha"):
                rc, _out = _git(spec["path"], "merge-base", "--is-ancestor", row["head_sha"], base, timeout=10)
                if got is None:                # 브랜치가 지워졌다
                    got = True if rc == 0 else False if rc == 1 else None
                elif rc == 0:                  # 등록한 것은 들었고 그 뒤에 커밋이 더 붙었다
                    got = _tail_in_base(spec["path"], base, tip)
                    tail = got is False
        except (OSError, subprocess.SubprocessError, ValueError):
            got, tail = None, False
    if len(_IN_BASE_MEMO) > 256:
        _IN_BASE_MEMO.clear()
    _IN_BASE_MEMO[key] = (now, got, tail)
    return got


def _tail_in_base(path, base, tip):
    """등록한 커밋이 base 에 든 브랜치에서, 그 뒤에 붙은 커밋의 내용도 모두 base 에 있나(이슈 #20754) — True·False, 못 재면 None.

    같은 고침이 새 해시로 들어가는 일(다시 얹기·골라 담기)이 있어 `git cherry` 로 내용을 견준다. `git cherry` 는 머지 커밋을 말없이
    건너뛰니, 손으로 푼 내용이 든 머지 커밋이 남았으면 안 든 것으로 본다.

    등록한 커밋이 안 든 브랜치에는 쓰지 않는다 — 되돌린 고침을 같은 내용으로 다시 올린 요청은 `git cherry` 로는 이미 든 것으로 보인다."""
    rc, out = _git(path, "cherry", base, tip, timeout=10)
    if rc != 0:
        return None
    if any(not line.startswith("- ") for line in out.splitlines()):
        return False
    rc, out = _git(path, "log", "--merges", "--diff-merges=remerge", "--name-only", "--format=", f"{base}..{tip}", "--", timeout=10)
    return None if rc != 0 else not out.strip()


def branch_in_base_peek(row):
    """`branch_in_base` 가 남긴 값만 읽는다(나이 무관, 없으면 None) — git 을 치지 않는 조각 길(4초·30초 받기) 몫이다."""
    hit = _IN_BASE_MEMO.get((_repo_of(row), row.get("branch"), row.get("base"), row.get("id")))
    return hit[1] if hit is not None else None


def tail_left_peek(row):
    """등록한 커밋은 base 에 들었고 그 뒤에 붙은 커밋만 남았나 — `branch_in_base` 가 남긴 값만 읽는다(git 을 치지 않는다)."""
    hit = _IN_BASE_MEMO.get((_repo_of(row), row.get("branch"), row.get("base"), row.get("id")))
    return hit is not None and hit[2]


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
        k = _same_work(r)
        last[k] = max(last.get(k, 0), int(r["id"]))
    out = []
    for r in rows:
        if r.get("state") != "failed":
            continue
        if last.get(_same_work(r), 0) > int(r["id"]):
            continue
        if in_base(r) is True:
            continue
        out.append(r)
    return out


def _push_ctx(key, agents=None):
    """(근무 창, 도는 push 세션) — 「지금 push」 행 재료. **창을 안 보는 저장소엔 `push_window()` 를 아예 안 부른다**:
    그 저장소와 무관한 주말 경고가 뜨는 것이 #477 6항이 고친 오독이고, 덤으로 `holiday_guard.py` subprocess 도 한 번
    덜 돈다. 배치 갈래만 도는 세션을 본다."""
    spec = push_spec(key) or {}
    running = (running_push_session(batch.catalog_job_id(spec.get("job")), agents=agents)
               if spec.get("how") == "batch" else "")
    return (push_window() if spec.get("window") else (True, "")), running


def _lane_band(facts, key):
    """그 줄 도는 행의 띠(첫 도는 행 — 확인 불가 행 빼고) 또는 None."""
    import merge_rows   # 지연 import — 순환 피하기
    run = merge_rows._running_in(facts, key)
    return (facts.get("bands") or {}).get(run[0]["id"]) if run else None


def _same_branch_merged(rows, r):
    """같은 (저장소·브랜치·base) 의 머지된 다른 행 가운데 가장 큰 id, 없으면 None — 화면 길이 이미 읽은 전체 행에서만
    찾는다(질의도 브랜치 판정도 없다 — 실패 시트 「다시 돌리기 전에」, #2413 판 3)."""
    me = _same_work(r)
    ids = [int(x["id"]) for x in rows if int(x["id"]) != int(r["id"]) and x["state"] == "merged"
           and _same_work(x) == me]
    return max(ids) if ids else None


def _lane_detail(token, lane, facts, window=(True, ""), running="", load=None):
    """줄 행의 펼침 몸통(판·시트) — 확인 불가 풀기·정지 배너(`_halt_card`, 시한 초과면 그 한 줄) 다음에 줄 판 단계
    (판 3 — 장비 · 머지 게이트 · 배치 게이트 · push/머지 뒤, `merge_lane.steps_html`), 그 아래 상태 카드(push 행
    `_push_card`·배포 행 `_deploy_row`·「지금 처리」 `_kick_form`), 맨 끝에 저장소 화면으로 가는 「저장소 정보」. `load` 는 화면 길이
    한 번 읽은 상태 줄 캐시다."""
    key = lane["key"]
    out = ""
    import merge_rows   # 지연 import — merge_rows 가 이 모듈을 머리에서 부른다
    if lane.get("kind") == "unc":
        # 꼬리가 「#N(큐 M) 확인 불가 — 눌러서 풀기」다 — 손댈 것 행과 같은 풀기 둘째 걸음을 맨 위에 둔다(판 2 리뷰
        # Important 2). 줄 서명이 `u{id}` 를 이미 잇는다.
        unc = merge_rows._unc_in(facts, key)
        if unc:
            out += ('<div class="card">' + _unc_block(token, unc[0]["id"],
                                                       (facts.get("uncertain") or {}).get(int(unc[0]["id"])))
                    + '</div>')
    if (facts.get("halts") or {}).get(key):
        out += _halt_card(token, key, facts["halts"][key], repair=merge_rows.repair_row(facts, key),
                         queued=lane["q"], fixing=merge_rows.halt_fixing(facts, key))
        meta = (facts.get("halt_meta") or {}).get(key)
        brief = (facts.get("briefs") or {}).get(int(meta["row"])) if meta else None
        if brief and brief.get("kind") == merge_progress.FAIL_KIND_TIMEOUT:      # 판단 37 — 기계가 아는 만큼만
            out += f'<p class="meta">#{int(meta["issue"])} 큐 {int(meta["row"])} — {merge_rows.TIMEOUT_TEXT}</p>'
    lost = pcmark.lost_home(key)
    band = None if lost else _lane_band(facts, key)
    lx = facts.get("lanex") or {}
    normal = (facts.get("normals") or {}).get(key)
    out += merge_lane.steps_html(
        key, config.MERGE_REPOS.get(key) or {}, normal=normal, band=band,
        hosts=(lx.get("hosts") or {}).get(key) or {}, lane_ans=(lx.get("lane") or {}).get(key),
        pending=((facts.get("pending") or {}).get(key) or (None, ""))[0],
        pending_err=((facts.get("pending") or {}).get(key) or (None, ""))[1],
        push_next=(lx.get("push_next") or {}).get(key) or "", hooks=(lx.get("hooks") or {}).get(key) or [],
        load=load, now=facts["now"], pace=merge_rows.pace_text(band) if band else "",
        normal_text=merge_rows._normal_text(normal), push_how=(push_spec(key) or {}).get("how", ""),
        batch_said=linewords.gate_cell(facts.get("line"), key), lost=lost)
    rows = []
    if push_spec(key):
        rows.append(_push_card(token, key, *((facts.get("pending") or {}).get(key) or (None, "")), window, running))
    if key in (facts.get("marks") or {}):
        rows.append(_deploy_row(key, facts["marks"][key]))
    if lane.get("kick"):
        rows.append(f'<div class="meta mq-wait">{_kick_form(token, lane["kick"])}</div>')
    if rows:
        out += '<div class="card mq-status">' + "".join(rows) + "</div>"
    # 이 저장소에 무엇이 되고 안 되면 왜인가(이슈 #20028 결정 63) — 정지와 단계가 먼저라 맨 끝이다
    import repos_page   # 지연 import — repos_page 가 merge_rows 를, merge_rows 가 이 모듈을 부른다
    # 그 아래 같은 꼴로 머지 큐 설정 카드(이슈 #20168 판단 17)
    return out + (f'<a class="mq-repo" href="{ui.url(repos_page.PATH)}#repo-{ui.esc(key)}">저장소 정보'
                  f'{ui.icon("chevron_right")}</a>'
                  f'<a class="mq-repo" href="{_merge_settings_href(key)}">머지 큐 설정{ui.icon("chevron_right")}</a>')


def _turn_note(after):
    """도움말의 차례 규칙 한 줄. `after` 는 `line.after_merge` 의 값이고 못 읽었으면 빈 글이다 — 그때는 말하지 않는다."""
    if not after:
        return ""
    rest = (" 돈다. 머지가 먼저이고 나머지는 온 차례다." if after == "came"
            else ", 머지·배치·세션 차례로 돈다. 같은 급은 온 차례다.")
    return f'<p class="meta">무거운 시험은 PC 마다 하나씩{rest}</p>'


def _help_card(halts, after=""):
    """하단 도움말 — 접힌 줄 「이 화면 도움말」 안(판단 27).

    **시제**를 바꾼다 — 줄이 「정지」인데 도움말이 「머지까지 한다」 면 화면이 두 말을 한다(최종 리뷰 Fix B 부속).
    문장을 덧대는 걸로는 부족하다: 현재형 단언이 그대로 남아 있으면 그게 곧 반박이다.

    push 시각을 여기 박지 않는다(#760 G3-5) — 박아 둔 「09:00·18:00」 은 머지 큐 카드에서 스케줄이 바뀐 뒤에도 그대로라
    틀린 시각을 말했고, 사람은 그 글을 보고 「지금 push」(=팀 알림 1회 더)를 누를지 판단한다. 시각은 스케줄 표에서
    그때그때 읽는다 — 표를 아는 `batch` 가 답한다(이 모듈이 표를 직접 읽으면 `tests/test_batch_eff_net.py` 의 「표를
    아는 모듈은 둘뿐」 그물이 깨진다). 답은 세 갈래다 — 켜진 스케줄이면 그 시각, 잡이나 스케줄이 꺼졌으면 「안 돈다」
    (「제 스케줄대로」 라고 하면 사람은 기다리는데 아무도 안 민다), 조회 실패(None)면 「못 읽었다」(모르는 것을 어느
    쪽으로도 단정하지 않는다). 「지금 push」는 꺼진 잡도 당긴다(`batch.run_one` 은 잡의 켜짐을 안 본다)."""
    stopped = " · ".join(_repo_label(k) for k in halts)
    tail = (('하는 것이 평상시 흐름인데, <b>지금 ' + ui.esc(stopped)
             + ' 큐가 정지 상태라 그쪽은 멈춰 있다</b> — 정지가 풀려야 다시 돈다. 「저장소별 머지」에서 그 저장소를 누르면 까닭과 할 일이 있다. ')
            if halts else
            '한다 — 사람은 승인·취소·재시도만 한다. ')
    sched = batch.catalog_sched_text((push_spec(PUSH_REPO) or {}).get("job"))
    if sched:
        push = ('EdgeSquare push 는 배치 잡이 제 스케줄대로 밀고'
                f'({html.escape(sched)} — <a href="{_merge_settings_href(PUSH_REPO)}">머지 큐 설정</a>이 정본), '
                '급하면 「지금 push」로 당긴다 — 팀 Discord 알림이 1회 더 간다. ')
    elif sched is None:
        push = (f'EdgeSquare push 스케줄을 지금 못 읽었다(<a href="{_merge_settings_href(PUSH_REPO)}">머지 큐 '
                '설정</a>이 정본). 「지금 push」를 누르면 팀 Discord 알림이 1회 간다. ')
    else:
        push = ('EdgeSquare 자동 push 는 지금 안 돈다(잡이나 스케줄이 꺼졌다 — '
                f'<a href="{_merge_settings_href(PUSH_REPO)}">머지 큐 설정</a>) — 밀 때는 「지금 push」이고, 누를 '
                '때마다 팀 Discord 알림이 1회 간다. ')
    return ('<div class="card"><p class="meta">워크트리 세션이 '
            '<code>bin/merge-request</code> 로 등록하면 여기 쌓인다. 자동 '
            '처리가 켜져 있으면 등록이 곧 승인이고, 워커가 순서대로 '
            '<code>--no-ff</code> 머지까지 ' + tail + push
            + 'claude-home 은 개인 저장소라 콘솔이 그 줄에서 바로 민다(근무 '
              '창 없음).</p>'
            + _turn_note(after) + '</div>')


def all_href(page=1, q=""):
    """전부 보기 한 쪽 경로(이슈 #20252, 접두 없음 — 부르는 쪽이 `ui.url`) — 1쪽은 쪽 번호를 안 단다(옛 `?all=1` 그대로).
    `q` 는 필터 칸의 글(이슈 #20485) — 이전·다음·최근만 보기가 같은 글로 거른 목록을 잇는다."""
    q = (q or "").strip()
    return ('/merge?all=1' + (f"&q={urllib.parse.quote(q, safe='')}" if q else "")
            + (f"&page={int(page)}" if int(page) > 1 else ""))


def pager_html(span, q=""):
    """전부 보기 쪽 줄 — 「이전 · 101–200 / 전체 2,595 · 다음 · 최근만 보기」(공용 `ui.pager`)."""
    return ui.pager(span, lambda n: all_href(n, q), label="전부 보기", cls="mq-more",
                    empty="맞는 것 0건" if (q or "").strip() else "끝난 것 0건",
                    tail=f'<a href="{ui.base()}/merge">최근만 보기</a>')


def _done_more(more, total, show_all, span=None, q=""):
    if show_all:
        return pager_html(span, q) if span else f'<p class="mq-more"><a href="{ui.base()}/merge">최근만 보기</a></p>'
    text = f"오늘 {more}건 더 · 전부 보기({total}건)" if more > 0 else f"전부 보기({total}건)"
    return f'<p class="mq-more"><a href="{ui.base()}/merge?all=1">{text}</a></p>'


def _halts_html(facts):
    """오늘 끝남 머리 아래 정지 집계 한 줄(이슈 #20102, `merge_halts`) — 정지가 0이거나 계산이 실패하면 빈 글.
    값은 `queue_facts` 가 센 요약(`halts_today`)이고, 줄마다 이름과 지금 상태를 단다(이슈 #20179 판 3 — 지금 선 줄은
    `halts`). 흐린 글자 그대로다 — 지금 정지의 빨강은 줄 표 「지금」 칸 몫. 집계가 화면을 세우지 않는다(실패는 stderr 한 줄).
    보는 저장소를 골랐으면 그 줄 조각만이다(`facts["only"]`, 판단 62)."""
    try:
        text = merge_halts.halt_line(facts.get("halts_today"), halted=tuple(facts.get("halts") or ()),
                                     labels={k: _repo_label(k) for k in config.MERGE_REPOS}, only=facts.get("only"))
    except Exception as e:                              # noqa: BLE001 — 보조 한 줄이 화면을 죽이면 안 된다
        print(f"[merge_queue] 오늘 정지 집계 실패: {e!r}", file=sys.stderr, flush=True)
        return ""
    return f'<p class="mq-halts">{ui.esc(text)}</p>' if text else ""


def _all_section(done, bodies, q):
    """전부 보기의 오늘 끝남 자리(이슈 #20485 판단 4·56·74) — 머리 아래 필터 칸, 그 아래 갈아 끼우는 뿌리 `[data-wd-rows]`
    (맨 앞 표지 `data-wd-total`·`data-q` = 서버가 이 글로 센 수, 목록, 0건 줄, 쪽 줄). 쪽 줄을 뿌리 안에 둔다 — 글을 고쳐
    조각을 받으면 이전·다음 링크와 수가 함께 바뀐다. 칸은 뿌리 밖이라 갈아 끼워도 치던 글이 남는다. `q` 로 거른 몸통이
    0건이어도 뿌리와 표지는 선다(조각 받기가 뿌리를 못 찾으면 실패로 읽는다)."""
    import merge_rows   # 지연 import — merge_rows 가 이 모듈을 머리에서 부른다
    span = done["page"]
    marker = f'<i hidden data-wd-total="{int(span["total"])}" data-q="{ui.esc(q)}"></i>'
    find = lambda it: ui.find_attrs(merge_rows.req_text(it["row"]), (it["row"].get("issue_id"), it["id"]), str(it["id"]))   # noqa: E731
    return ('<section class="mq-sec" data-sec="done">'
            f'<div class="mq-sec-h">전부 <span class="n num">{ui.esc(done["head"])}</span></div>'
            + ui.row_find_bar("이슈 번호·브랜치", "요청", q=q, total=span["all"])
            + f'<div data-wd-rows data-wd-paged>{marker}'
            + (merge_rows_view.list_html(done["items"], bodies, find) if done["items"] else "")
            + ui.filter_zero("요청이", "" if done["items"] else q)
            + pager_html(span, q) + '</div></section>')


def _done_section(rows, done, bodies, show_all, halts_html="", q=""):
    """오늘 끝남 절(판단 17·39·40) — 행이 없어도 절은 선다(「전부 보기」 길을 남긴다). 요청이 하나도 없으면 한 줄.
    `halts_html` 은 머리 바로 아래 정지 집계 한 줄(`_halts_html`)이다 — 기본 화면만 넘긴다. 전부 보기는 필터 칸이 서고
    (`_all_section`), `q` 는 그 칸의 글이다."""
    if not rows:
        return ('<section class="mq-sec" data-sec="done"><p class="mq-empty">머지 요청이 없다 — 워크트리 세션이 '
                '<code>bin/merge-request</code> 로 올리면 여기 쌓인다.</p></section>')
    if show_all and done.get("page") and (done["items"] or q):
        return _all_section(done, bodies, q)
    title = "전부" if show_all else "오늘 끝남"
    if not done["items"]:
        what = "끝난 머지가 없다" if show_all else "오늘 끝난 머지가 없다"
        link = (f'<a href="{ui.base()}/merge">최근만 보기</a>' if show_all
                else f'<a href="{ui.base()}/merge?all=1">전부 보기({len(rows)}건)</a>')
        return (f'<section class="mq-sec" data-sec="done"><div class="mq-sec-h">{title}</div>{halts_html}'
                f'<p class="mq-more">{what} · {link}</p></section>')
    return merge_rows_view.list_section("done", title, done["head"], done["items"], bodies,
                                        _done_more(done["more"], len(rows), show_all, done.get("page")),
                                        sub_html=halts_html)


def _page_parts(conn, token, rows, halts, now, show_all, agents=None, page=1, at=None, only=None, q="", line=...):
    """화면 한 장의 재료와 몸통 — (줄+손댈 것+도는 중·차례 자리, 오늘 끝남 절). 연결 하나에서 한 번씩 읽는다.

    몸통 재료는 **화면 한 장에 한 번**(이슈 #715): 참조 확인(`known_refs`)은 그리는 행의 글만, 브랜치 맵은 그 행의
    저장소마다, 워크트리 허용목록은 통째로 한 번 — 행마다 물으면 행 수만큼 `git worktree list` 가 뜬다(리뷰 1차 실측:
    12행 `/merge?all=1` 이 허용목록만 24회였다). 줄 안 차례(이슈 #2362)는 그리는 행이 아니라 전체 행으로 센다 —
    `GET /api/merge` 의 `lane_pos` 와 같은 셈이다.

    전부 보기는 `page` 쪽 행만 짓는다(이슈 #20252) — 배포 판정(`shown`)도 그 쪽 행만. `at` 은 그 큐 번호가 든 쪽으로 간다.

    `only` 는 보는 저장소의 줄(`lane_scope`) — 화면 재료는 그 줄 행만이고, 재료 모음(`queue_facts`)에는 행 전부와 `only` 를 넘긴다
    (오늘 정지 요약은 행 전부로 센다). 해소·수리 판정(`superseded_fn`·`repair_map`·`resolver_map`)도 행 전부로 짓는다."""
    import merge_rows   # 지연 import — merge_rows 가 이 모듈을 머리에서 부른다
    everything = rows
    # 해소 판정(해소·수리·해소한 행)은 행 전부로 짓는다 — 「브랜치가 없다」 실패는 다른 저장소의 머지가 해소한다(`superseded_fn`,
    # 이슈 #1760). 그 줄 행으로 지으면 고른 저장소에서 해소된 실패가 손댈 것 재시도로 되살아난다. 거르는 것은 그리는 재료뿐이다
    sup = superseded_fn(everything)
    repairs = repair_map(conn, everything, now, sup, in_base=branch_in_base)
    resolved = merge_rows.resolver_map(everything)
    if only is not None:
        rows = [r for r in rows if _repo_of(r) == only]
    shown = merge_rows.all_page(rows, repairs, resolved, page, at, q)[0] if show_all else ()
    facts = queue_facts(conn, now, rows=everything, halts=halts, repairs=repairs, pending_fn=push_pending_cached,
                        shown=shown, only=only, line=line)
    by_id = {int(r["id"]): r for r in rows}
    # 오늘 끝남은 두 번 고른다 — 첫 번은 그릴 행과 묶일 실패를 알려고, 그 행의 실패 요약·제목·게이트 시간을 읽은 뒤
    # 둘째 번이 꼬리를 쓴다(고르기는 순수 함수라 싸다).
    first = merge_rows.done_items(facts, {}, show_all=show_all, resolved=resolved, page=page, at=at, q=q)
    folded = [by_id[f] for it in first["items"] for f in it["folded"] if f in by_id]
    facts["briefs"].update(merge_progress.fail_briefs(conn, folded))
    facts["titles"].update(tracker.issue_titles(conn, [int(it["issue"]) for it in first["items"]]))
    progress = tracker.merge_progress_map(conn, [it["id"] for it in first["items"] if it["kind"] == "ok"])
    done = merge_rows.done_items(facts, progress, show_all=show_all, resolved=resolved, page=page, at=at, q=q)
    live = merge_rows.live_items(facts)
    lanes = merge_rows.lane_rows(facts)
    drawn = [it["row"] for it in live["needs"] + live["live"] + done["items"]] + folded
    known = tracker.known_refs(conn, *[t for r in drawn for t in (r["green"], r.get("detail") or "")])
    marks = facts["marks"]
    bmaps = {k: links.branch_map_for(k) for k in dict.fromkeys(_repo_of(r) for r in drawn)}
    wts = links.worktree_index() if drawn else {}
    lanepos = lane_positions(rows)
    load = merge_lane.read_load()          # 상태 줄 캐시는 화면 한 장에 한 번(판 3 — 줄 몸통·실패 몸통이 같이 쓴다)

    def fail_steps(r):
        """손댈 것 실패 행 몸통 끝 — 장비 · 「다시 돌리기 전에」(판 3). 이미 읽은 값만 쓴다(새 질의 없음)."""
        repo = _repo_of(r)
        band = _lane_band(facts, repo)
        hosts = ((facts.get("lanex") or {}).get("hosts") or {}).get(repo) or {}
        pace = merge_rows.pace_text(band) if band else ""
        return ('<ol class="mq-steps">' + merge_lane.machine_html(repo, hosts, band, load, now, pace=pace)
                + merge_lane.before_html(_repo_label(repo), halted=bool(halts.get(repo)), band=band,
                                         host=merge_lane.run_host(hosts, band, load, now), pace=pace,
                                         merged_id=_same_branch_merged(rows, r), base=r["base"],
                                         in_base=branch_in_base_peek(r), tail=tail_left_peek(r)) + '</ol>')

    def detail(r, superseded=None):
        repo = _repo_of(r)
        spot = line_spot(r, facts["line"])
        return _req_detail(token, r, halts.get(repo, ""),
                           superseded=sup(r) if superseded is None else superseded, known=known,
                           bmap=bmaps.get(repo), wts=wts,
                           wait=(wait_reason(r, rows, halts.get(repo, ""), _alive_for(facts["alive"], repo), now, halts,
                                             facts["line"])
                                 if r["state"] == "approved" else None),
                           repair=repairs.get(int(r["id"])),
                           deployed=marks.get(repo, {}).get("state", {}).get(int(r["id"])),
                           lane_pos=None if spot and spot[0] == "call" else lanepos.get(int(r["id"])), now=now,
                           uncertain=facts["uncertain"].get(int(r["id"])))
    live_bodies = {f'mq{it["id"]}': detail(it["row"]) + (fail_steps(it["row"]) if it["row"]["state"] == "failed" else "")
                   for it in live["needs"] + live["live"]}
    for ln in lanes:
        window, running = _push_ctx(ln["key"], agents=agents) if push_spec(ln["key"]) else ((True, ""), "")
        live_bodies[f'lane-{ln["key"]}'] = _lane_detail(token, ln, facts, window, running, load)
    done_bodies = {}
    for it in done["items"]:
        body = detail(it["row"])
        for f in it["folded"]:
            if f in by_id:
                body += f'<p class="meta mq-prev">앞선 실패 — 큐 {int(f)}</p>' + detail(by_id[f], superseded=True)
        done_bodies[f'mq{it["id"]}'] = body
    return (live_slot_html(conn, now, token=token, facts=facts, bodies=live_bodies),
            _done_section(rows, done, done_bodies, show_all, "" if show_all else _halts_html(facts), q=q))


_PUBLISHED = {"ok": "공개 발행됨", "todo": "공개 발행 기다림", "red": "공개 발행 실패", "stop": "공개 발행 멈춤 — 다음 점검이 다시 한다"}


def _last_check(state):
    """`main-check.json` 의 마지막 전체 시험 → `merge_rows_view.check_section` 의 `result`, 잰 적이 없으면 None.
    초록인데 발행본에서 졌거나 발행이 멈췄으면 아이콘이 그쪽을 따른다. 그 뒤로 못 잰 차례가 있으면 묵은 값이라고 말한다."""
    last = state.get("last")
    if not isinstance(last, dict) or last.get("verdict") not in ("green", "red"):
        return None
    tests = [str(t).split("::", 1)[-1] for t in last.get("tests") or ()]
    if last["verdict"] == "red":
        kind, word, tail = "fail", "전체 시험 실패" + (f" {len(tests)}건" if tests else ""), ["공개 발행 멈춤"]
    else:
        kind, word = {"red": "fail", "stop": "wait"}.get(last.get("publish"), "ok"), "전체 시험 통과"
        tail = [_PUBLISHED[last["publish"]]] if last.get("publish") in _PUBLISHED else []
    if last.get("todo"):                    # 수리 이슈를 못 열었다 — 줄이 안 서므로 무엇이 졌는지 여기서 말한다
        tail.append("수리 이슈가 아직 안 열림" + (f"({mainfix.few(tests, 1)})" if tests else ""))
    if state.get("unsure"):
        tail.append(f"그 뒤 {int(state['unsure'])}번 못 잼")
    return {"kind": kind, "word": word, "at": last.get("at") or "", "tail": tail}


def main_checks_html(conn, now, only=None):
    """「main 점검」(이슈 #20277) → (맨 위 막힘 한 줄, 자리들). 막힌 줄이 없으면 앞 것은 빈 글이다.

    자리는 저장소마다 `section#main-<키>` 다: 맞는 잡이 없는 자동 수리 이슈의 줄과, 관제소는 마지막 전체 시험 결과. 둘 다 없는 저장소는
    자리가 없다. 막힌 줄이 있는 저장소가 먼저, 다음이 등록 차례다. 머지 줄이 없는 저장소의 이슈도 선다 — 어디에도 안 보이는 빨강이
    없게 하는 그물이다. `only` 는 보는 저장소 하나다.

    재료 하나를 못 읽으면 그 말만 세우고 나머지는 그린다 — 화면도 머지 줄도 이 자리 때문에 서지 않는다."""
    lines, result, note = [], None, ""
    try:
        lines = [x for x in autorepair.lines(conn, live=autorepair.read_live(), now=now) if not x["job"]]
    except Exception as e:                              # noqa: BLE001 — 보조 자리가 화면을 죽이면 안 된다
        print(f"[merge_queue] main 점검 — 자동 수리 이슈 읽기 실패: {e!r}", file=sys.stderr, flush=True)
        note = "자동 수리 이슈를 못 읽었다"
    try:
        result = _last_check(mainfix.load(os.path.expanduser(mainfix.DEFAULT_STATE)))
    except Exception as e:                              # noqa: BLE001 — 위와 같다
        print(f"[merge_queue] main 점검 — 전체 시험 기록 읽기 실패: {e!r}", file=sys.stderr, flush=True)
    by_repo = {}
    for x in lines:
        by_repo.setdefault(x["repo"], []).append(x)
    note_at = mainfix.REPO_KEY if only is None else only    # 못 읽었다는 말은 보는 저장소의 자리에 선다
    for k in (mainfix.REPO_KEY if result else None, note_at if note else None):
        if k is not None:
            by_repo.setdefault(k, [])
    order = list(config.MERGE_REPOS)
    keys = sorted((k for k in by_repo if only in (None, k)),
                  key=lambda k: (not any(x["stuck"] for x in by_repo[k]), order.index(k) if k in order else len(order), k))
    stuck = [(k, _repo_label(k) or "관제소", n) for k in keys if (n := sum(1 for x in by_repo[k] if x["stuck"]))]
    return merge_rows_view.check_top(stuck), "".join(merge_rows_view.check_section(
        k, _repo_label(k) or "관제소", result if k == mainfix.REPO_KEY else None, [autorepair.line_html(x) for x in by_repo[k]],
        now=now, note=note if k == note_at else "") for k in keys)


NO_LANE_HOW = "머지 줄은 저장소마다 하나다. 이 칸의 이슈는 저장소를 정한 뒤에 머지한다."


def _line_read(now):
    """화면 한 장의 시험 줄 — 맨 위 블록과 저장소별 머지 표가 같은 읽기를 쓴다(이슈 #2669). 못 읽으면 None."""
    try:
        import linestate   # 지연 import — 순환 피하기
        conn = tracker.connect()
        try:
            return linestate.safe(conn, now.timestamp())
        finally:
            conn.close()
    except Exception as e:                              # noqa: BLE001 — 줄 자료가 화면을 죽이면 안 된다
        print(f"[merge_queue] 시험 줄 읽기 실패: {e!r}", file=sys.stderr, flush=True)
        return None


def _line_top(now, line=...):
    """화면 맨 위 「무거운 시험 줄」 자리(이슈 #2669) — 4초 조각과 같은 `merge_band.line_slot` 이 그려 첫 화면과 다음 받기가 같다."""
    try:
        import auth   # 지연 import — 화면을 그릴 때만 사람을 묻는다
        conn = tracker.connect()
        try:
            return merge_band.line_slot(conn, user_id=auth.acting_user(), now=now, line=line)
        finally:
            conn.close()
    except Exception as e:                              # noqa: BLE001 — 블록 하나가 화면을 죽이면 안 된다
        print(f"[merge_queue] 무거운 시험 줄 자리 실패: {e!r}", file=sys.stderr, flush=True)
        return merge_band.line_unread(now)


def no_lane_html(sc, token):
    """머지 줄이 없는 범위(저장소 없음·안 정함·줄이 없는 키)의 빈 상태(r2 12절) — 「<이름>에는 머지 줄이 없다」, 뜻 한 줄, 「전체 줄 보기」.
    누르면 보는 저장소를 「전체」로 바꾼다(`POST /scope` — 이슈 화면 빈 상태와 같은 셸 스크립트 `web/scope.js`), 못 바꾸면(사외 길)
    「전체」 잠시 보기 주소로 간다. 꼴은 이슈 화면 빈 상태(`flow_view.scope_empty`)와 같고, 클래스는 `.sc-empty` 다 — 셸 CSS 가 이슈 화면 빈 상태 규칙에 함께 묶는다."""
    import flow_view   # 지연 import — flow_view 는 merge_rows 를 거쳐 이 모듈을 부른다
    import scope
    # 잠시 보기 동안은 `scope_to` 가 빈 글이라 「전체」 잠시 보기 주소로 가는 맨 링크다(기억한 범위는 그대로, 이슈 #20179 판 4 작업 8)
    go = (f'<a class="ni-new" href="{ui.esc(ui.addr(f"/merge?repo={scope.ALL}"))}"{flow_view.scope_to(scope.ALL, token)} data-keep-label="next">'
          f'{ui.icon("account_tree")}전체 줄 보기</a>')
    return (f'<div class="card"><div class="sc-empty"><h3>{ui.icon("account_tree")}{ui.esc(scope.name(sc))}에는 머지 줄이 없다</h3>'
            f'<p>{NO_LANE_HOW}</p>{go}</div></div>')


def render_page(token, pushed=False, raced=False, show_all=False, agents=None, page=1, at=None, q=""):
    """`/merge`(와 `?all=1`) — main 점검 막힘 → 무거운 시험 줄(이슈 #2669) → 저장소별 머지 → 손댈 것 → 도는 중 · 차례 → main 점검 → 오늘 끝남 → 접힌 줄 셋(이슈 #2413 판 1, 시안 r1 뼈대).

    「main 점검」(이슈 #20277)은 큐를 세우지 않으므로 지금 손댈 것 아래이고, 지나간 일인 오늘 끝남보다는 위다. 막힌 줄이
    있으면 맨 위에 그 자리로 내려가는 한 줄이 더 선다 — 손댈 것이 긴 날에도 먼저 보인다.

    맨 위 요약 카드와 머리 부제는 걷었다(판단 2) — 수는 절 머리·줄 행 「차례 N」·도는 행이 한 번씩 말한다. 행을
    누르면 지금 카드 몸통이 데스크톱은 오른쪽 판(`aside.mq-panel`), 폰은 셸 상세 시트에 선다(판 2 — 같은 POST 손잡이,
    확인은 둘째 걸음). 줄 + 손댈 것 + 도는 중·차례는 `queue` 띠 자리라 4초·30초마다 다시 받고, 오늘 끝남·접힌 줄은
    30초 갱신 몫이다. 고른 행은 주소 조각(`#mq<id>`·`#lane-<키>`)에 남아 갱신 뒤에도 다시 고른다(`web/mq.js`).

    `agents` — 콘솔이 주는 세션 목록 읽기(`console._draw_target` 이 ctx 의 행으로 짓는다 — 행은 `console._merge_agents`
    가 캐시에서 든다). 운영 콘솔은 `__main__` 이라 이 모듈이 `import console` 로 캐시를 못 읽는다(이슈 #20060).

    `page`·`at` — 전부 보기의 쪽(`?page=`)과 그 쪽을 고르는 큐 번호(`?at=`, 이슈 #20252). 기본 화면에서는 안 읽는다.
    `q` — 전부 보기 필터 칸의 글(이슈 #20485 판단 4·73·74): 서버가 먼저 이 글로 거른 뒤 쪽을 나눈다(`at` 은 거른 목록에서 찾는다).
    위쪽 지금 도는 머지 줄은 거르지 않는다. 기본 화면은 칸이 없다 — 폰 ＋ 「필터 칸」이 전부 보기 쪽 칸으로 데려간다."""
    try:
        conn = tracker.connect()
        try:
            rows = tracker.merge_reqs(conn)
            auto = defaults.raw(conn, "merge.auto") == "1"
            auto_locked = defaults.is_locked(conn, merge_worker.auto_key())
            # **레지스트리 전체**를 훑는다 — 지금 목록에 행이 하나도 없는 저장소가 정지해 있을 수 있고(마지막 행이
            # 종결된 뒤 해제를 잊음), 그 정지는 다음 등록을 조용히 세운다. 행에서만 키를 모으면 그 줄이 「정지」로 안 선다.
            halts = _halts(conn)
            flaky = flaky_rows(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ui.page("머지 큐", ui.alert("조회 실패", str(e), ""),
                       active="/merge")
    # 보는 저장소(이슈 #20179 판 4 작업 6) — 고른 저장소면 그 줄의 행·줄 표 한 줄·그 줄의 정지만. 줄이 없는 범위는 빈 상태(r2 12절)
    only = lane_scope()
    now = _dt.datetime.now().replace(microsecond=0)
    try:
        conn = tracker.connect()
        try:
            stuck, checks = main_checks_html(conn, now, only)
        finally:
            conn.close()
    except Exception as e:                              # noqa: BLE001 — 보조 자리가 화면을 죽이면 안 된다
        print(f"[merge_queue] main 점검 자리 실패: {e!r}", file=sys.stderr, flush=True)
        stuck = checks = ""
    line = _line_read(now)
    top = _line_top(now, line)
    css = f"<style>{ui.MQ_CSS}{ui.LINE_CSS}{autorepair.CSS}</style>"     # 30초 갱신은 `.mq-col` 만 갈아서 줄이 나중에 서도 꼴이 있게 늘 싣는다
    if only is not None and only not in config.MERGE_REPOS:
        # 시험 줄은 머지 줄이 없는 저장소에서도 온다 — 빈 상태 위에 서고 4초·30초 받기 스크립트를 함께 싣는다
        return ui.page("머지 큐", f'{css}<div class="mq">{top}</div>' + no_lane_html(only, token)
                       + (f'<div class="mq">{checks}</div>' if checks else "") + f"<script>{ui.MERGE_BAND_JS}</script><script>{ui.LINE_JS}</script>",
                       active="/merge", refresh=None, acts=(ui.SCOPE_ACT,))
    if only is not None:
        halts = {k: v for k, v in halts.items() if k == only}
    after = ""                                              # 도움말의 차례 규칙 — 못 읽으면 빈 글
    try:
        conn = tracker.connect()
        try:
            after = defaults.get(conn, "line.after_merge")
            live, done = _page_parts(conn, token, rows, halts, now, show_all, agents=agents, page=page, at=at,
                                     only=only, q=q, line=line)
        finally:
            conn.close()
    except Exception as e:                              # noqa: BLE001 — 재료 하나가 화면을 죽이면 안 된다
        # 자리는 남긴다 — 회색 「못 읽음」 띠가 서고 띠 스크립트가 4초마다 다시 받는다(자리째 사라지면 갱신도 멈춘다).
        # 줄 몸통이 없으니 정지 해제는 옛 배너 그대로 맨 위에 둔다(해제 길을 잃지 않게).
        live = ("".join(_halt_card(token, k, v) for k, v in halts.items())
                + merge_band._slot("queue", merge_band.err_html(e), True, now))
        done = ""
    labels = [_repo_label(k) for k in halts]
    # 접힌 줄 글도 정지를 반박하지 않는다 — 정지 중 「순서대로 민다」 는 줄의 「정지」와 두 말이다(`_auto_card` 와 같은 까닭)
    stopped = " · ".join(labels)
    if auto:
        fold_t = (f"처리 방식 · 자동 — 다만 {stopped} 는 정지라 안 민다" if halts
                  else "처리 방식 · 자동 — 등록되면 순서대로 민다")
    else:
        fold_t = (f"처리 방식 · 승인 — 다만 {stopped} 는 정지라 승인해도 안 민다" if halts
                  else "처리 방식 · 승인 — 사람이 승인해야 민다")
    folds = merge_rows_view.fold_html(
        "auto", fold_t, '<div class="card mq-status">' + _auto_card(token, auto, labels, auto_locked) + "</div>")
    if flaky:
        folds += merge_rows_view.fold_html(
            "flaky", f"flaky {merge_worker.FLAKY_WINDOW_DAYS}일 · {sum(int(g['n']) for g in flaky)}번 · "
                     f"테스트 {len({g['test'] for g in flaky})}개", _flaky_card(flaky))
    folds += merge_rows_view.fold_html("help", "이 화면 도움말", _help_card(halts, after))
    # 띠 자리를 4초·30초마다 다시 받는 스크립트(이슈 #1217 마크 2), 공용 지연 실행 엔진(내리기 10초 되돌리기),
    # 판·시트·주소 조각(이슈 #2413)은 맨 끝에 둔다 — 엔진이 화면 스크립트보다 먼저다.
    reload_attr = "" if (pushed or raced) else ' data-mqreload="30"'
    body = (f'{css}<div class="mq"{reload_attr}><div class="mq-grid"><div class="mq-col">'
            + (_pushed_banner() if pushed else "")
            + (_push_raced_banner() if raced else "")
            + stuck + top + live + checks + done
            + f'<section class="mq-sec mq-folds">{folds}</section>'
            + '</div><aside class="mq-panel" id="mq-panel" aria-label="고른 것" tabindex="-1" hidden></aside></div></div>'
            + (ui.ROWFIND_SCRIPTS if show_all else "")
            + f"<script>{ui.MERGE_BAND_JS}</script><script>{ui.SWIPE_JS}</script><script>{ui.LINE_JS}</script><script>{ui.MQ_JS}</script>")
    # 30초 갱신은 `web/mq.js` 타이머다 — 둘째 걸음·되돌리기 유예·글 칸 초점이면 미룬다(meta refresh 는 미룰 수
    # 없다). pushed/raced 화면은 같은 주소로 돌아오면 배너가 되살아나므로 표지를 안 단다.
    # 「이 화면」 칸 「보는 저장소」(이슈 #20179 판 4 판단 58) — 폰 머리 이름표를 대신 누른다
    # 전부 보기는 폰 ＋ 「필터 칸」이 그 칸을 찾고, 기본 화면은 전부 보기 쪽 칸으로 데려간다(판단 56·81)
    acts = (ui.SCOPE_ACT, ui.FIND_ACT) if show_all else (ui.SCOPE_ACT, ("find", "필터 칸", "filter_list", "/merge?all=1#find"))
    return ui.page("머지 큐", body, active="/merge", refresh=None, acts=acts)


def handle_run(rid, _form):
    ok, detail = run(rid)
    if not ok and detail.startswith(merge_worker.LINE_WAIT):          # 실패가 아니다 — 불리면 워커가 잇는다(이슈 #20701)
        return 200, ui.page(
            "머지 큐", ui.alert("줄에 섰다", detail, "차례가 오면 저절로 머지한다")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 머지 큐로 돌아가기</a></p>', active="/merge"), ""
    if not ok:
        return 200, ui.page(
            "머지 큐", ui.alert("머지하지 못했다", detail,
                              "메인 체크아웃을 정리한 뒤 다시 눌러라")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 머지 큐로 돌아가기</a></p>', active="/merge"), ""
    return 200, "", "/merge"


def handle_cancel(rid, _form):
    """waiting(승인 전)·approved(워커가 아직 안 집음) 둘 다 취소 가능 —
    running 은 이미 워커가 락을 쥐고 있어 취소 대상이 아니다.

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
            canceled = (row is not None
                        and tracker.merge_req_cancel(conn, rid, "사람이 취소"))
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


def _transition(rid, allowed, to, detail, err_title, err_msg, *, wake=True, gate=False,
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

    `gate` 면 새로 합치기로 정하는 단추라 등록과 같은 승인 막이를 지난다(이슈 #20611, `launchmode.lacking`) — 등록할 때 있던
    승인이 그 뒤 거둬졌거나 다른 요청의 착지로 다 쓰였을 수 있다. 방향이 빈 이슈면 사람이 누른 단추는 그 자체가 사람의 결정이라
    지나고, 세션이 부른 것이면 등록과 똑같이 막힌다. 화면의 사람에게는 카드 없이 합치는 길도 알린다(`launchmode.hand_hint`).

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
            miss = launchmode.lacking(conn, row["issue_id"], _repo_of(row), row["branch"], row["pc"]) if gate else None
            if miss:
                hint = launchmode.hand_hint(conn, row["issue_id"])
                return 200, ui.page(
                    "머지 큐", ui.alert(err_title, f"{miss[0]}. 승인 카드에서 「승인한다」를 고른 뒤 다시 누른다."
                                     + (f" {hint}" if hint else ""),
                                     f"승인 카드가 없으면 이슈 #{row['issue_id']} 의 세션이 이 명령으로 올린다: {miss[1]}")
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
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert(err_title, str(e), ""),
                            active="/merge"), ""
    if wake:
        try:
            spawn_worker(_repo_of(row))
        except Exception:  # noqa: BLE001
            pass
    return 200, "", back


def handle_approve(rid, form):
    return _transition(rid, ("waiting",), "approved", "사람이 승인",
                       "승인하지 못했다", "승인 대기 상태가 아니다", form=form, gate=True)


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
    pc = row.get("pc") or ""
    state = pull_branch(repo, pc, row["branch"])[0] if pc else \
        merge_predict.branch_state(os.path.expanduser(spec.get("path") or ""), row["branch"])[0]
    if state != "absent":
        return ""
    head = (f'{pc and pc + " 의 "}{spec["label"]}({repo}) 에 브랜치 {row["branch"]} 가 없다 — 재시도해도 같은 '
            "「브랜치가 없다」로 실패한다")
    elsewhere = _branch_elsewhere(repo, row["branch"], pc)
    if elsewhere:
        target = elsewhere[0] if len(elsewhere) == 1 else "<키>"
        return (f"{head}. 그 브랜치는 {' · '.join(elsewhere)} 에 있다 — 이 요청은 내리고, 아직 머지 전이면 "
                f"merge-request {row['issue_id']} {row['branch']} --repo {target}{_pan_arg(pan_ledger.row_pan(row))} "
                "로 다시 등록해라")
    return f"{head}. 이 요청은 내리고, 브랜치 이름이 맞는지·커밋했는지 확인해라"


def handle_retry(rid, form, said="사람이 재시도"):
    """실패한 요청을 다시 줄에 세운다. `said` 는 행에 적을 글이다 — 저절로 세우는 길(`redfollow`)은 사람이 눌렀다고 적지 않는다
    (`tracker.MERGE_PLAIN_APPROVED` 의 것이어야 보류로 안 읽힌다)."""
    absent = _retry_absent_text(rid)
    if absent:
        import flow     # 함수 안 — flow 가 이 모듈을 import 한다(순환)
        undone = flow.back_loc(form or {}, toast=False) or "/merge"
        return 200, ui.page(
            "머지 큐", ui.alert("재시도하지 않았다", absent, "")
            + f'<p class="meta"><a href="{ui.addr(undone)}">← 돌아가기</a></p>', active="/merge"), ""
    # 당긴 채 실패한 요청의 옛 당김은 지운다(이슈 #2362) — 남으면 재시도한 행이 줄 맨 앞에 끼어든다
    return _transition(rid, ("failed",), "approved", said,
                       "재시도하지 못했다", "실패 상태가 아니다", form=form, clear_bump=True, gate=True)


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


def _repair_back(rid, title, why, hint, iid=None):
    talk = (f' · <a href="{ui.base()}/issues/{int(iid)}/talk">이슈 #{int(iid)} 대화 보기</a>' if iid else "")
    return 200, ui.page("머지 큐", ui.alert(title, why, hint)
                        + f'<p class="meta"><a href="{ui.base()}/merge">← 머지 큐로 돌아가기</a>{talk}</p>',
                        active="/merge"), ""


_REPAIR_LOCK = threading.Lock()      # 두 기기에서 같이 누른 띄우기 — 한 번에 하나만 판정하고 띄운다
# 방금 띄운 수리 세션이 등록부에 서기 전의 창(초) — 그사이 다시 누르면 판정이 「끝났는데 재등록 안 됨」으로 읽혀 둘째 세션이 뜬다
REPAIR_FRESH_S = 180


def _fresh_repair(sess, rid, now):
    """그 요청의 수리 세션 행(`merge-{id}-`)이 `REPAIR_FRESH_S` 안에 생겼나."""
    cut = (now - _dt.timedelta(seconds=REPAIR_FRESH_S)).isoformat(timespec="seconds")
    return any(s.get("origin") == "repair" and str(s.get("tmux") or "").startswith(_repair_label(rid))
               and str(s.get("created") or "") >= cut for s in sess)


def handle_repair(rid, _form):
    """`POST /merge/<id>/repair` — 실패 행의 수리 세션을 사람이 띄운다(이슈 #20252, 정지 카드 「수리 세션 띄우기」). 워커가 실패
    때 띄우는 발사(`merge_worker.launch_repair`)를 그대로 탄다 — 그 브랜치 워크트리·권한 생략·`repair` 묶음 행, 한 이슈에 산 세션은
    하나(`sessguard.clear_for_launch` — 쉬는 관제소 세션은 멈추고 띄우고, 일하는·사람이 띄운 세션이 있으면 `[머지 수리 보류]` 로
    남겨 그 세션이 끝난 뒤 tick 이 띄운다)·이슈 로그·알림이 모두 같다. verdict 는 `merge_worker.manual_verdict` 가 되짚는다.

    띄우기 전에 그 행의 수리 상태를 **서버에서 다시 잰다**(화면은 낡았을 수 있다) — `repair_map`(브랜치 착지는 git 으로)의 값이
    `can_launch` 를 못 넘으면(뒤 요청이 이어받음·이미 머지됨·이미 들어감·고치는 중·경합) 띄우지 않는다. 방금(`REPAIR_FRESH_S`) 띄운
    수리 세션이 있으면 등록부에 서기 전이라도 띄우지 않고, 두 기기의 동시 누름은 잠금 하나로 줄 세운다 — 둘째 누름이 가드에 막혀
    `[머지 수리 보류]` 를 남기면 그 세션이 끝난 뒤 tick 이 또 띄운다.

    결과는 발사가 남긴 이슈 로그 줄로 가른다 — `[머지 수리 발사]` 면 머지 큐 그 줄로, `[머지 수리 보류]` 면 그 사유를 말하는
    화면(구동기의 거절로 남긴 보류면 기다릴 세션이 없어 그렇게 말한다), 둘 다 없으면(워크트리 없음·발사 실패 — 발사가 알림으로 사유를 보냈다) 그 말을 하는 화면이다."""
    if not _REPAIR_LOCK.acquire(blocking=False):
        return _repair_back(rid, "수리 세션을 띄우지 않았다", "다른 화면에서 방금 띄우는 중이다", "머지 큐를 새로 본다")
    try:
        return _handle_repair(rid)
    finally:
        _REPAIR_LOCK.release()


def _handle_repair(rid):
    try:
        conn = tracker.connect()
        try:
            row = tracker.merge_req(conn, rid)
            if row is None or row["state"] != "failed":
                return _repair_back(rid, "수리 세션을 띄우지 않았다", f"큐 {int(rid)} 는 실패 상태가 아니다 — 이미 다시 올렸거나 끝났다",
                                    "머지 큐를 새로 본다")
            row = dict(row)
            rows = tracker.merge_reqs(conn)
            now = _dt.datetime.now()
            state = dict(repair_map(conn, rows, now, in_base=branch_in_base).get(int(rid)) or {}, rid=int(rid),
                         **({"contention": True} if _is_contention(row.get("detail")) else {}))
            if not can_launch(state) or _fresh_repair(tracker.sessions_for(conn, row["issue_id"]), rid, now):
                return _repair_back(rid, "수리 세션을 띄우지 않았다", "이미 고치는 중이거나 고칠 것이 없다 — "
                                    + (repair_text(state) or "뒤 요청이 이어받았거나 이미 들어갔다"),
                                    "머지 큐를 새로 본다", row["issue_id"])
            repo = _repo_of(row)
            meta = merge_worker._halt_meta(conn, repo)
            # 충돌로 선 줄에서도 이 요청은 시험이 져 떨어졌을 수 있다(이슈 #20837) — 그때는 게이트 빨강의 지시문이어야 한다
            sync = (merge_worker._halt_kind(conn, repo) == merge_worker.SYNC_HALT
                    and str(row.get("detail") or "").startswith(merge_worker.SYNC_HALT) and bool(meta) and int(meta["issue"]) == int(row["issue_id"]))
            verdict = merge_worker.manual_verdict(row.get("detail"), merge_worker._held_verdict(conn, row), sync)
            logs = tracker.logs(conn, row["issue_id"])
            before = logs[0]["id"] if logs else 0
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("수리 세션을 띄우지 못했다", str(e), ""), active="/merge"), ""
    if verdict is None:
        return _repair_back(rid, "수리 세션을 띄우지 않았다", "경합 실패는 고칠 것이 없다 — 다른 git 작업과 겹쳤을 뿐이다",
                            "「재시도」로 다시 올린다", row["issue_id"])
    with tracker.hand_press():          # 사람이 눌렀다 — 등록에서 지운 PC 의 회차가 막지 않는다(이슈 #20676)
        merge_worker.launch_repair(row, verdict, row.get("detail") or "")
    try:
        conn = tracker.connect()
        try:
            new = [e["text"] or "" for e in tracker.logs(conn, row["issue_id"]) if e["id"] > before]
        finally:
            conn.close()
    except sqlite3.Error:
        new = []
    if any(t.startswith("[머지 수리 발사]") for t in new):
        return 200, "", f"/merge#lane-{repo}"
    held = next((t for t in new if t.startswith("[머지 수리 보류]")), "")
    if held:
        then = ("구동기가 돌아오면 관제소가 띄운다. 기다리지 않으려면 플러그인을 켜거나 설정 「구동기」 를 바꾼다"
                if held.endswith(merge_worker.HELD_DRIVER_TAIL)
                else "그 PC 가 이어지면 관제소가 띄운다" if held.endswith(merge_worker.HELD_AWAY_TAIL)
                else "기다려도 안 뜬다. 이슈에서 세션을 띄우거나 직접 고친다" if held.endswith(merge_worker.HELD_GONE_TAIL)
                else "그 세션이 끝나면 관제소가 띄운다. 기다리지 않으려면 그 세션에 답하거나 끝낸다")
        return _repair_back(rid, "수리 세션을 바로 띄우지 못했다 — 보류로 남겼다", held, then, row["issue_id"])
    return _repair_back(rid, "수리 세션을 띄우지 못했다", "워크트리가 없거나 발사가 실패했다 — 사유는 방금 간 알림에 있다",
                        "이슈에서 세션을 띄우거나 재시도한다", row["issue_id"])


def handle_uncertain_clear(rid, _form):
    """확인 불가 풀기 — `POST /merge/<id>/uncertain-clear`(팀 콘솔 P2).

    죽은 워커가 남긴 머지를 워커가 재지 못해(메인 체크아웃에 끝나지 않은 머지 등) 그 저장소 큐가 서
    있을 때, 사람이 체크아웃을 본 뒤 푼다. 풀면 그 요청은 `failed` 이고 워커를 깨운다 — 정지 해제
    (`handle_resume`)와 같은 이유로, 같은 저장소의 다음 요청이 다음 timer tick 까지 서 있지 않게."""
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
    if ok is not False:             # None 은 집에서 잰다 — 거기의 워커를 깨운다
        try:
            spawn_worker(lane)
        except Exception:  # noqa: BLE001
            pass
    if ok:
        return 200, "", "/merge"
    head = "확인 불가를 못 풀었다" if ok is False else "집에서 다시 잰다"
    return 200, ui.page(
        "머지 큐", ui.alert(head, msg, "") + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""


def handle_resume(_form, repo=""):
    """정지 해제 — 사람이 원인을 본 뒤 **그 저장소의** 큐를 다시 돌린다.
    `POST /merge/resume?repo=<key>` — 경로 이름은 종전 그대로다.

    해제하자마자 워커를 깨운다(승인·재시도와 같은 이유) — 안 그러면 다음
    timer tick 까지 최대 5분을 더 서 있는데, 방금 "다시 돌려라" 고 누른
    사람에게는 정지가 안 풀린 것처럼 보인다.

    **목록 밖 키는 지우지 않고 거절한다**(#170): 오타 하나로 엉뚱한 설정 키를
    비우면 화면엔 아무 변화가 없고, 정작 원인을 본 저장소의 정지는 그대로
    남는다 — "풀었는데 안 돈다" 가 된다. 인자가 틀린 것이라 상태 경합 거절
    (200 + 안내)과 달리 400 이다."""
    repo = repo or config.MERGE_REPO_DEFAULT
    if config.merge_repo(repo) is None:
        return 400, ui.page(
            "머지 큐", ui.alert("정지를 못 풀었다", f"모르는 저장소다: {repo}",
                              f"등록된 키는 {_repo_keys_text()} 다")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 돌아가기</a></p>', active="/merge"), ""
    try:
        conn = tracker.connect()
        try:
            tracker.setting_set(conn, merge_worker.halt_key(repo), "")
            # 정지를 건 이슈의 기록도 함께 비운다(이슈 #1527) — 남기면 다음 빨강이 사람이 푼 정지까지 이어 센다
            tracker.setting_set(conn, merge_worker.halt_meta_key(repo), "")
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("정지를 못 풀었다", str(e), ""),
                            active="/merge"), ""
    try:
        spawn_worker(repo)
    except Exception:  # noqa: BLE001
        pass
    return 200, "", "/merge"


def _strip_queue(conn):
    """(자동 처리 켜짐, [(저장소 이름, 정지 사유)]) — 콘솔 전체 키(`_halts`)다."""
    auto = defaults.raw(conn, "merge.auto") == "1"
    return auto, [(name, why) for _key, name, why in halt_lanes(conn)]


def halt_lanes(conn):
    """정지한 저장소 [(줄 키, 이름, 사유)] — `_strip_queue`·`halt_rows` 의 출처에 줄 키를 붙인 것. 메뉴 숫자가 정지를 그 줄의 범위로
    센다(`menucount.merge_count`, 이슈 #20179 판 3)."""
    return [(k, _repo_label(k), v) for k, v in _halts(conn).items()]


def halt_rows(conn):
    """정지한 저장소 [(이름, 사유)] — 이슈 화면 「내 차례」의 정지 줄(`group_view.halt_rows`)의 재료(이슈 #2344 판단 48). 머지 큐 띠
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
            locked = defaults.is_locked(conn, merge_worker.auto_key())
        finally:
            conn.close()
    except sqlite3.Error as e:
        return flow_view.strip_fail(str(e))
    counts = tuple(sum(1 for r in rows if r["state"] == st) for st in ("waiting", "approved", "running"))
    pushes = []
    for key in push_repos():
        n, err = push_pending_cached(key)
        pushes.append((key, _repo_label(key), n, err, (push_spec(key) or {}).get("how") == "direct"))
    return flow_view.strip(token, auto=auto, halts=halts, counts=counts, pushes=pushes,
                           lock=view.lock_link(merge_worker.auto_key()) if locked else "")


def handle_auto_toggle(form):
    """자동 처리 토글 — 콘솔 전체 키 `merge.auto`."""
    to = "1" if (form.get("to") or ["1"])[0] == "1" else "0"
    try:
        conn = tracker.connect()
        try:
            defaults.put(conn, merge_worker.auto_key(), to)
        finally:
            conn.close()
    except defaults.Locked:
        return 409, ui.page("머지 큐", ui.alert("설정을 못 바꿨다", "팀이 잠갔다", ""),
                            active="/merge"), ""
    except sqlite3.Error as e:
        return 500, ui.page("머지 큐", ui.alert("설정을 못 바꿨다", str(e), ""),
                            active="/merge"), ""
    import flow       # 함수 안 — flow 가 이 모듈을 import 한다
    # 작업 흐름 머리 띠의 토글(`back=flow`, 이슈 #1082)이면 흐름으로 돌아간다
    return 200, "", flow.back_loc(form) or "/merge"


PUSH_FORCE_TEXT = "경고를 보았다 — 그래도 지금 push 한다(강행)"
PUSH_GATE_SKIP_TEXT = "게이트를 건너뛰고 머지 큐 초록 커밋을 바로 민다(통합 시험·node 임계 레인은 다음 정기 회차가 잰다)"


def _push_confirm_bits(repo, pending, window):
    """「지금 push」 확인의 말 — 확인 화면(`_push_confirm_page`)과 둘째 걸음(`_push_step`)이 같은 말을 쓴다(이슈
    #2413 판 2). → 사전: title·msg·label(확인 단추 글)·need(강행 칸 글, 창 밖만)·gate(게이트 생략 칸을 다나 — 배치만)."""
    spec = push_spec(repo) or {}
    base = (config.merge_repo(repo) or {}).get("base", "")
    label = _repo_label(repo)
    ok, reason = window
    count = "확인 못 함" if pending is None else f"{pending}건"
    if spec.get("how") == "direct":
        return {"title": f"정말 지금 push 할까 — {label}",
                "msg": (f"대기 커밋 {count} — 콘솔이 직접 민다: `git push origin {base}`. "
                        "실패하면 거기서 멈추고 사유를 그대로 낸다 — pull·merge·force 를 "
                        "콘솔이 대신 치지 않는다."),
                "label": f"지금 push — {label}", "need": "", "gate": False}
    if ok:
        return {"title": f"정말 지금 push 할까 — {label}",
                "msg": (f"대기 커밋 {count} — 게이트 빌드(약 20분)를 돌고 push 하는 배치 "
                        "세션을 지금 띄운다. 팀 Discord 알림이 1회 더 간다."),
                "label": "지금 push", "need": "", "gate": True}
    return {"title": f"근무외 push — {label}",
            "msg": (f"{reason} — 대기 커밋 {count}. 무인 발사라 강행하면 **실제로 push "
                    "되고** 팀 Discord 에 근무외 알림이 간다. 근무외 push 를 막던 훅은 "
                    "해제됐으니 이 경고가 마지막 자리다. 강행 체크 없이 누르면 아무것도 "
                    "안 띄운다."),
            "label": "강행 — 지금 push", "need": PUSH_FORCE_TEXT, "gate": True}


def _push_confirm_page(token, repo, pending, window):
    """확인 1단(폰 오탭 회피). **창을 보는 저장소만 두 벌**이다 — 창 안:
    체크박스 없음 / 창 밖: 경고 + `force=1` 체크박스(강행). 창을 안 보는
    저장소(claude-home)는 **한 벌**이고 강행 체크박스가 없다(#477 6항).

    문구에 대기 수와 **저장소 이름**을 싣는다 — 사람이 "무엇을 몇 건 밀려고
    누르나" 를 보고 누른다. 폼엔 `repo` 를 hidden 으로 실어 되돌아온 제출이
    어느 저장소였는지 잃지 않게 한다: 잃으면 기본 저장소로 떨어지고, 그게
    바로 남의 저장소를 미는 길이다.

    배치 갈래 두 벌엔 「게이트 생략」(`gate=skip`, #2067) 체크박스를 단다 — 기본
    꺼짐이고 재표시 때도 되싣지 않는다(옛 탭 재제출이 생략이 되지 않게).

    말은 `_push_confirm_bits` 가 정본이다(화면 둘째 걸음과 같은 말, 이슈 #2413 판 2). 이 화면은 `.mq` 밖이라
    인라인 style 라벨을 그대로 둔다."""
    b = _push_confirm_bits(repo, pending, window)
    extra = ui.hidden("repo", repo)
    if b["need"]:
        extra += ('<label class="meta" style="display:block;margin:.6em 0">'
                  f'<input type="checkbox" name="force" value="1"> {b["need"]}</label>')
    if b["gate"]:
        extra += ('<label class="meta" style="display:block;margin:.6em 0">'
                  f'<input type="checkbox" name="gate" value="skip"> {PUSH_GATE_SKIP_TEXT}</label>')
    return batch._confirm_page(b["title"], b["msg"], "/merge/push", token, b["label"], back="/merge",
                               page_title="머지 큐", extra=extra)


def _push_step(token, repo, pending, window, *, tip=""):
    """「지금 push」 둘째 걸음(이슈 #2413 판 2) — 확인 화면과 같은 말·같은 칸(`confirm=1`·`repo`·`force`·`gate`)을
    한 폼에 싣는다. 서버는 `confirm=1` 이면 확인 화면을 건너뛰고 그대로 실행한다(손잡이 그대로). `tip` 은 첫 단추
    툴팁(없으면 갈래별 기본 글)."""
    b = _push_confirm_bits(repo, pending, window)
    if not tip:
        tip = ("콘솔이 직접 민다 — 확인 한 번" if (push_spec(repo) or {}).get("how") == "direct"
               else "배치 push 세션을 당긴다 — 누르면 그 자리에서 근무 창 판정을 보이고 한 번 더 묻는다")
    gate = (f'<label class="mq-cf-need"><input type="checkbox" name="gate" value="skip"> {PUSH_GATE_SKIP_TEXT}</label>'
            if b["gate"] else "")
    msg = f"{b['title']} — {b['msg']}"
    return _confirm_form("/merge/push", token, "지금 push", "upload", msg, msg_html=_cf_marks(msg), ghost=True,
                         ok=b["label"], need=("force", "1", b["need"]) if b["need"] else None, extra=gate,
                         fields=(("confirm", "1"), ("repo", repo)), tip=tip)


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
            + ui.pill("ok" if ok else "bad", "push 됨" if ok else "모름" if ok is None else "실패")
            + f'</div><div class="q">{ui.esc(detail)}</div></div>')
    if ok is None:
        head = ui.alert(f"{label} push 가 됐는지 모른다", "저장소가 있는 PC 에 시켰는데 답을 못 들었다.",
                        "저절로 다시 밀지 않는다 — 대기 커밋 수를 다시 보고, 남았으면 다시 누른다")
    elif ok:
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
    label, bad = _repo_label(repo), "가 됐는지 모른다" if ok is None else "실패"
    count = "확인 못 함" if pending is None else f"{pending}건"
    notify.emit("merge" if ok else "merge_fail",
                (f"⏫ {label} push 완료 — 대기 {count}" if ok
                 else f"⚠ {label} push {bad} — 대기 {count}"),
                body=detail[:200], url=scope.list_url(f"{OPS_SVC_BASE}/merge", repo),
                **({} if ok else {"prio": 4}),     # 실패는 배너(prio 4), 성공 통지는 기본 우선순위
                about=label, gist=(f"push 완료 — 대기 {count}" if ok else f"push {bad} — 대기 {count}"),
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
    `True` 302 `/merge?pushed=1` · `None`(선점 패배·게이트 접음) `?raced=1`, 보낼 PC 가 못 받은 `None` 은 그 까닭의 alert · `False`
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
    if ok is None and (why := batch.unsent_why(detail)):        # 이미 도는 세션이 미는 것이 아니다. 200 은 세션에게 창 밖이라는 말이다
        return 503, ui.page(
            "머지 큐", ui.alert("지금은 push 세션을 안 띄웠다", why, "")
            + f'<p class="meta"><a href="{ui.base()}/merge">← 머지 큐로 돌아가기</a></p>', active="/merge"), ""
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
                body=detail[:200], url=scope.list_url(f"{OPS_SVC_BASE}/merge", repo),
                tags=["arrow_double_up"])
    return 200, "", "/merge?pushed=1"


# 평문 게이트 로그(`/merge/<id>/log`)가 도는 중의 부분이라는 표지(이슈 #1328 결정 20) — 값 "1". `bin/merge-status log` 가
# 읽고 「아직 도는 중 — 부분」을 오류 출력에 낸다.
GATE_RUNNING_HEADER = "X-Gate-Running"


def _far_log(rid):
    """→ `(행의 gate_log, 끝난 뒤의 초 — 안 끝났으면 None)`. 다른 PC 가 없으면 DB 를 안 연다."""
    row = None
    if rid is not None and mergehome._others():
        with contextlib.suppress(Exception), contextlib.closing(tracker.connect()) as conn:
            row = tracker.merge_req(conn, rid)
    if not row:
        return "", None
    end = merge_halts._parse(row["updated"]) if row["state"] in ("merged", "failed", "canceled") else None
    return row.get("gate_log") or "", (_dt.datetime.now() - end).total_seconds() if end else None


def log_absent(rid):
    """`/merge/<id>/log` 가 404 로 낼 말 — 작업자의 로그가 아직 안 온 것, 못 온 것, 지워진 것을 가른다(이슈 #20676)."""
    mark, age = _far_log(rid)
    return gatelog.absent(rid, mark, age) if mark else gatelog.ABSENT


def log_short(rid):
    """끝난 요청의 평문 로그 끝에 붙일 말 — 덜 왔거나 뒤가 빠졌을 수 있으면 그 까닭, 아니면 빈 글."""
    mark, age = _far_log(rid)
    return gatelog.standing(rid, mark, age)[1] if mark and age is not None else ""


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
    """API 행 한 건. `lane_pos` 는 approved 행(보류 행도)의 줄 안 차례(`lane_positions` — 전체 행으로 센 값), 그 밖은
    None. `held` 는 approved 행이 워커 보류 사유를 달고 있나(`real_hold` — 시험 줄에서 기다린다는 글은 뺀다) — 번호와 따로 읽는다."""
    out = {k: r.get(k) for k in API_ROW_FIELDS}
    out["repo"] = _repo_of(r)
    out["superseded"] = bool(superseded(r))
    out["closed"] = is_closed(r, superseded)
    out["log"] = f"/merge/{r['id']}/log" if gatelog.linked(r) else None
    out["lane_pos"] = (lanepos or {}).get(int(r["id"]))
    out["held"] = r["state"] == "approved" and real_hold(r)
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
    """(줄 차례 사전, 줄별 합계) — API 두 입구가 쓴다."""
    return lane_positions(rows), lane_counts(rows)


def _read_queue():
    """(rows, auto, halts) — `render_page` 머리와 같은 읽기."""
    conn = tracker.connect()
    try:
        rows = tracker.merge_reqs(conn)
        auto = defaults.raw(conn, "merge.auto") == "1"
        halts = {k: v for k, v in (
            (k, tracker.setting_get(conn, merge_worker.halt_key(k), ""))
            for k in config.MERGE_REPOS) if v}
    finally:
        conn.close()
    return rows, auto, halts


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
    `lane_counts`(저장소별 열린 상태 합계). `--repo` 로 걸러도 번호가 워커가 집는 차례 그대로여야 한다."""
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
