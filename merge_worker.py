#!/usr/bin/env python3
"""머지 큐 워커(이슈 #113) — 승인된 항목을 순서대로 민다.

#107 이 만든 머지 큐는 **사람이 버튼을 항목마다 누르는** 구조였다. 2026-08-20
실측에서 대기 3건 중 2건이 이미 머지된 잔재였고, 실제로 밀 1건은 base 가 낡아
develop 선병합+전체 레인을 사람이 손으로 채웠다. 이 모듈이 그 손을 대신한다.

**콘솔 안에서 돌리지 않는다** — 게이트가 항목당 2~10분이라(실측 1m49s) HTTP
스레드를 점유한다. 등록 API 가 setsid 로 이 모듈을 띄우고, timer 가 놓친 걸
회수한다. `flock` 이 둘을 하나로 만든다.

**줄과 락은 저장소마다다**(이슈 #1538) — 워커는 한 저장소만 민다(`drain(repo=…)`, 락
`merge-worker.<저장소>.lock`). 한 저장소 안은 FIFO·한 워커이고, 저장소끼리는 서로 기다리지
않는다. 하나였던 동안 claude-home 요청이 EdgeSquare 게이트 여섯 개 뒤에서 1.5시간을
기다렸다(2026-11-06) — 두 저장소는 게이트 자리·체크아웃이 달라 나눠 쓰는 것이 없었다.

**실패는 종류로 가른다**(사용자 결정 2026-08-20): 충돌은 그 브랜치 고유 문제라
다음 항목으로 넘어가고, 게이트 red 는 기준 브랜치 자체가 의심될 때만 큐를
세운다(`_base_suspect`, 이슈 #20837). 둘 다 수리 세션을 띄우되 **세션은 develop 을 만지지 않는다** —
워크트리에서 고쳐 큐에 재등록하는 것이 계약이다. 셋째 종류 **경합**(이슈
#551 · `index.lock`·더티 트리 같은 다른 git 프로세스와의 순간 겹침)은 브랜치
결함이 아니라서 수리 세션 없이 그 항목만 내리고 사람에게 재등록만 청한다.

**그 정지는 사람이 풀 때까지 간다**(`merge.halted`, 최종 리뷰 C3) — 코드의
`break` 만으로는 timer(5분)·등록·승인이 큐를 곧바로 다시 깨워 "정지"가
5분짜리 일시정지가 된다. 예상 못 한 예외는 다르다: 그 항목만 `failed` 로
내리고 큐는 계속 간다(`_fail_crashed_row` 참조). 개인 모드는 기계 증거로도
풀린다(이슈 #1527) — 정지 중에도 정지를 건 이슈의 행은 집고, 그 행이 게이트
초록으로 머지되면 `_auto_release` 가, 또 졌어도 기준 브랜치의 의심이 걷혔으면
`_release_unsuspected` 가 푼다. 같은 이슈가 상한(`_too_many`)에 닿으면 보통 수리
대신 `_past_limit` 의 길로 간다.

**저장소는 행에서 온다**(이슈 #170) — 모듈 상수 `REPO` 는 없다. 그 상수가
있던 동안 claude-home 브랜치를 등록하면 워커가 EdgeSquare 에서 그 브랜치를
찾다 못 찾고 항상 "브랜치가 없다"(terminal)로 내렸다(실측: 큐 37
`i167-console-rail`). 경로·게이트·슬롯 유무는 `config.MERGE_REPOS` 의
spec 이 갖고, 행의 `repo` 키가 그 spec 을 고른다. 정지도 저장소별이다
(`halt_key` 참조).

**짧은 점검으로 머지하는 저장소**(`[gate.quick]`, 이슈 #20121)는 큐를 세우지 않는다.
빨강이면 진 시험을 머지 커밋과 base 에서 다시 돌아 이 요청 탓, base 탓, 흔들림으로 가른다(`_gate_quick`, 이슈 #20837).
그 명령이 없는 저장소는 혼자 돈 게이트가 지면 한 번 더 줄을 세워 처음부터 다시 돈다(`_red_again`).
"""
import contextlib
import contextvars
import copy
import dataclasses
import datetime as dt
import fcntl
import functools
import glob
import importlib
import json
import os
import queue
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import claude_run  # noqa: E402
import commits  # noqa: E402
import config  # noqa: E402
import dbdoor  # noqa: E402
import deployhold  # noqa: E402
import deploymark  # noqa: E402
import dispatch  # noqa: E402
import driver  # noqa: E402
import errand  # noqa: E402
import farside  # noqa: E402
import flakyfix  # noqa: E402
import gate_stages  # noqa: E402
import gatefail  # noqa: E402
import gatelog  # noqa: E402
import gateroom  # noqa: E402
import hold  # noqa: E402
import launchgate  # noqa: E402
import lineseat  # noqa: E402
import mainfix  # noqa: E402
import merge_predict  # noqa: E402
import mergebundle  # noqa: E402
import mergehome  # noqa: E402
import notify  # noqa: E402
import owner  # noqa: E402
import pcrun  # noqa: E402
import pcs  # noqa: E402
import prompt_pieces  # noqa: E402
import redfollow  # noqa: E402
import scope  # noqa: E402
import sessguard  # noqa: E402
import tmpsweep  # noqa: E402
import tracker  # noqa: E402
import work  # noqa: E402
import worktree_archive  # noqa: E402
import worktree_procs  # noqa: E402
# 기본 저장소 키는 `config.MERGE_REPO_DEFAULT` 를 부를 때 읽는다 — 첫 등록 뒤 `config.repos_reload()` 가 다시 채운다
# (이슈 #1267 T3). 이름째 든 사본은 import 때 값에 묶인다.
from config import OPS_SVC_BASE  # noqa: E402
import wdhome  # noqa: E402

GIT_TIMEOUT_SEC = 60
# 브랜치가 그 저장소에 없을 때 남기는 실패 사유의 머리(terminal) — `merge_queue.superseded_fn` 이 이 머리로 「저장소를
# 잘못 골라 실패한 행」을 알아본다(이슈 #1760). 문구를 바꾸면 그 판정이 조용히 꺼지니 둘이 이 상수 하나를 본다.
BRANCH_ABSENT_HEAD = "브랜치가 없다: "
# `index.lock` 경합 재시도 폭 — 메인 체크아웃의 index 는 세션 statusline ·
# Claude 하네스의 `git status` 가 0.3초 미만으로 자주 잡는다(2026-09-01 실측,
# 이슈 #121). 보유가 짧으니 몇 초 안에 거의 항상 풀린다.
INDEX_LOCK_RETRIES = 5
INDEX_LOCK_WAIT_SEC = 1.0
# 최종 머지 직전 스테이지 대기 폭(이슈 #1088) — auto-sync 의 `git add -A` → commit
# 사이는 보통 1초 남짓이지만 큐 844 는 37초 걸렸다(15:18:50 스테이지 → 15:19:27
# 커밋). 이 폭 안에 안 풀리면 held 로 다음 tick 에 맡긴다 — 더 기다리지 않는다.
STAGED_WAIT_RETRIES = 6
STAGED_WAIT_SEC = 5.0
# 게이트는 실측 1m49s 였다. 빌드 캐시가 식은 첫 실행까지 보고 20분을 준다. 저장소 선언의
# `[gate] timeout` 이 있으면 그 저장소는 그 값을 쓴다(`gate_budget`, 이슈 #1456 — edge 게이트가 13~15분이
# 되어 바쁜 날 시한에 걸렸다).
GATE_TIMEOUT_SEC = 1200
# 빨강이 난 시험만 머지 커밋과 base 에서 다시 도는 시간의 합(`_sort_red`, 이슈 #20121·#20837) — `[gate.quick]` 저장소의 예산에 얹힌다(`gate_budget`).
BASE_RERUN_TIMEOUT_SEC = 600
# 원격 게이트(이슈 #803, spec 9.2) — 무거운 게이트를 원격(등록 PC)에서 돌린다. 켜는 조건은 `_remote_enabled`, 원격
# 마감은 `config.MERGE_REPOS[*]["remote"]["args"]` 의 `--deadline` 이다. 클라이언트는 `PCRUN_CLIENT`(관제소의
# 등록 PC 보내기, 이슈 #20228 판 3) 하나뿐이다 — 트리에 실행 파일로 있고 끄기 표지(`config.PCRUN_OFF`)가 없으면 켜진다.
# 옛 remote-run(EdgeSquare 호스트 실행기) 갈래는 판 6(이슈 #20228)에서 걷었다 — 설정 파일·킬 스위치를
# 더 읽지 않고, `PCRUN_CLIENT` 가 아닌 클라이언트를 선언한 저장소는 원격 없이 로컬로 돈다(`_foreign_client_warning`).
# 원격이 인프라로 지면 이 머신에서 이어 돌지 않는다 — 보류하거나 줄로 돌아간다(`_remote_gate`).
# 관제소의 등록 PC 보내기 클라이언트(이슈 #20228 판 3) — 저장소 선언 `[gate.remote] client` 가 이 값이어야 원격이다.
PCRUN_CLIENT = config.PCRUN_CLIENT
# 게이트 예산을 넘긴 클라이언트에게 SIGTERM 뒤 주는 유예 — 그동안 클라이언트가 원격 실행을
# 취소한다. 지나도 살아 있으면 SIGKILL 이다.
REMOTE_KILL_GRACE_SEC = 15
# 한 패스(drain)의 벽시계 상한 — systemd `merge-worker.service` 의 `TimeoutStartSec`(90분)와 같아야 한다
# (테스트가 대조한다). 그 상한에 닿으면 systemd 가 게이트째 워커를 끊어 도는 행이 확인 불가로 남는다.
# 게이트 시한이 저장소마다 길어지면서(edge 28분, 이슈 #1456) 한 패스가 몇 건이면 닿는지가 짧아졌으니,
# 다음 행을 집기 전에 그 저장소 게이트 시한 + 여유가 남았는지 보고, 모자라면 다음 tick(5분 뒤)에 넘긴다.
DRAIN_WALL_SEC = 90 * 60
DRAIN_WALL_MARGIN_SEC = 300
# 예산 시계. 테스트가 이 이름을 덮어 시간을 흘린다 — 부를 때 모듈 전역으로 읽는다.
_clock = time.monotonic
# 원격 클라이언트의 인프라 끝 줄 모양 — `pcrun.infra_line`(이슈 #20228). 옛 remote-run 의 `REMOTE-RUN 인프라 실패 — ` 는 걷었다(판 6).
_INFRA_PREFIXES = ('PC-RUN 인프라 실패 — ',)
_INFRA_TAIL = re.compile(r'\. 빨강이 아니다\..*\Z')
# 게이트 연속 보류의 상한 — 이 횟수째 보류는 경합 실패로 내려간다.
HOLD_LIMIT = 3
# 연속 보류의 detail 접두(spec 0.3 의 5) — merge_request 표에 횟수 칸이 없어 detail 로 센다.
_HOLD_RE = re.compile(rf'^보류\(([0-9]+)/{HOLD_LIMIT}\): (.*)\Z', re.S)
# 세 번째 연속 보류가 경합으로 내려갈 때의 요약 머리. process 의 경합 갈래가 이 머리로 이슈
# 로그의 괄호 설명을 가른다 — index.lock 경합의 설명은 이 경우에 맞지 않는다. 「원격」 을
# 말하지 않는다: 게이트 도중 브랜치가 움직인 보류는 원격이 없는 저장소(claude-home)에서도 난다.
_HOLDS_PREFIX = f"경합: 게이트가 {HOLD_LIMIT}회 연속 보류됐다"
_SYNC_HOLDS_PREFIX = f"경합: 따라 받기가 {HOLD_LIMIT}회 연속 보류됐다"      # 이슈 #2420
# 트리 단위 게이트 기록(이슈 #1527, 설계 4.4·5장) — `gate_ledger` 저장소(edge)만 쓴다. 기록 CLI 는 게이트 워크트리
# (M) 안의 것이다 — 메인 체크아웃은 core.bare 라 작업 파일이 없다. 쓰는 동사는 plan·beat·finish 셋뿐이다.
LEDGER_CLI = "bin/gate-ledger"
LEDGER_BEAT_SEC = 60            # 주인 생존 표시 간격 — 기록이 낡았다고 보는 300초(STALE_SEC)보다 넉넉히 짧게
LEDGER_PLAN_TIMEOUT_SEC = 120   # plan 은 스냅샷(트리 계산)을 떠서 beat·finish 보다 길다
# 남이 같은 트리를 돌리는 중이거나 전체 시험의 임시 자리가 모자라다 — 보류와 달리 `HOLD_LIMIT` 에 세지 않는다(이 요청 탓이 아니다).
WAIT_PREFIX = "대기:"
ROOM_WAIT_PREFIX = f"{WAIT_PREFIX} 자리 부족 — "      # 뒤는 `tmpsweep.room_for_full` 의 글(이슈 #20354)
# 무거운 시험 한 줄(이슈 #20701)의 대기 글. 줄이 제 할 일을 하는 것이라 알리지 않는다(`_wait_held`).
LINE_WAIT = f"{WAIT_PREFIX} 무거운 시험 줄에서 차례를 기다린다"
LINE_BACK = f"{WAIT_PREFIX} 줄로 돌아갔다 — "            # 뒤는 불린 PC 에서 못 돈 까닭
# 누구 탓인지 못 가린 빨강이나 진 시험만 다시 돌 수 없는 저장소의 빨강이 한 번 더 도는 대기 글(이슈 #20837). 워커가 스스로 푸는 것이라 알리지 않는다. 이미 섰는지는 이 글이 아니라
# 행의 `again` 칸이 든다 — 무거운 시험 줄에 서면 이 글은 `LINE_WAIT` 로 덮인다.
AGAIN_WAIT = f"{WAIT_PREFIX} 다시 재기 1/1 — "
# plan 의 skip evidence 머리(EdgeSquare `lines.ledger_evidence`). 이 머리로 시작하지 않는 skip 은 계약 밖이라 믿지 않는다.
LEDGER_REUSE_HEAD = "게이트 기록 재사용"
# 기록 CLI 가 없거나 깨져 옛 규칙으로 물러났는데 브랜치가 base 를 담았다 — run_gate 가 이 요약을 내면 process 는
# 옛 생략 갈래(게이트 건너뜀, 브랜치 `--no-ff`)를 탄다.
_LEDGER_OLD_SKIP = "게이트 건너뜀 — 기록 CLI 없음, 브랜치가 base 를 담았다(옛 규칙)"
# 선언이 없어 게이트 없이 머지했다는 완료 줄 꼬리(이슈 #20089 작업 5)
NO_GATE_NOTE = "게이트 없음 — 저장소에 선언 파일이 없다"
# 배포 명령(`config.MERGE_REPOS[*]["deploy"]` 에 상한이 없을 때)의 기본 상한.
# 정상 소요가 아니라 **끊긴 헬스체크에 워커가 매달리지 않게** 하는 안전망이다.
DEPLOY_TIMEOUT_SEC = 300
# `bin/deploy-console` 의 종료코드 — 새 콘솔이 확인을 못 지나 직전 배포로 되돌렸고 옛 콘솔이 떴다(이슈 #20121). 그 명령의 뜻이라
# 관제소 저장소(`mainfix.REPO_KEY`)에서만 이렇게 읽는다.
DEPLOY_ROLLED_BACK = 5

# 폰 알림 본문 상한 — `_notify` 가 이 길이로 자른다. 출력 꼬리를 싣는 호출부는
# `_with_tail` 로 이 안에 꼬리의 **끝**을 맞춘다(이슈 #708).
NOTIFY_BODY_MAX = 200
# 머지 뒤 자동 push(이슈 #777)의 상한 — 화면 버튼의 `merge_queue.
# PUSH_DIRECT_TIMEOUT` 과 같은 값이다. 이 동안 락을 쥐고 있으므로 끊긴 원격에
# 워커가 매달려 다음 머지를 막지 않게 하는 안전망이다.
PUSH_TIMEOUT_SEC = 120
# 락 자리(이슈 #1538) — 머지 워커 락은 **저장소마다** `merge-worker.<저장소>.lock` 이다(`lock_path`). 예전엔
# 저장소를 가리지 않는 한 개(`LOCK_PATH`)여서 claude-home 요청이 EdgeSquare 게이트 여섯 개 뒤에서 1.5시간을
# 기다렸다(2026-11-06) — 두 저장소는 게이트 자리·체크아웃이 달라 나눠 쓰는 것이 없다.
# 락은 **기계 전체**다(이슈 #20204 리뷰) — 저장소 체크아웃과 배포 순서를 지키는 것이라 벌마다 갈리면 두 벌 워커가 같은
# 체크아웃에서 동시에 돈다. 바깥 계약(EdgeSquare `bin/nightly-full` 이 기본 뿌리 글자를 박았다)도 기본 뿌리다.
LOCK_DIR = wdhome.default_root()
# 옛 단일 락 — 바깥과의 계약 파일이라 **지우지 마라**. edge-follow 는 EX 로, nightly-full 은 워커와 같은 꼴(이
# 파일 SH + `merge-worker.edge.lock` EX, #1540)로 잡는다. 새 워커는 SH 로 쥔다(`acquire_lock` 머리말).
LOCK_PATH = os.path.join(LOCK_DIR, "merge-worker.lock")
# 저장소 키 꼴 — 락 파일 이름·발사 argv 에 들어가므로 경로를 거스르는 글자를 막는다(등록 키 `PROJECT_KEY_RE` 는
# 이 꼴의 부분집합이다).
REPO_KEY_RE = re.compile(r"[A-Za-z0-9_-]+\Z")
# 배포 락·세대 표식(이슈 #1538) — 머리말은 `_deploy_after_drain`.
DEPLOY_LOCK_NAME = "merge-deploy.lock"
DEPLOY_STAMP_NAME = "merge-deploy.stamp"
DEPLOY_LOCK_WAIT_SEC = 60
DEPLOY_BEAT_SEC, DEPLOY_STALE_SEC = 20, 90        # 배포 알림(`deploy_state`)의 맥박을 올리는 사이 · 이보다 묵으면 배포하던 것이 죽었다
STALE_RUNNING_MIN = 30
REAPED = "워커가 멈춰 회수했다 — 다시 집는다"      # `tracker.MERGE_PLAIN_APPROVED` 에 든 글이다
# 재시도 스윕(이슈 #280)이 되돌아보는 창과 한 tick 상한. 창은 머지 뒤 슬롯이
# 며칠씩 떠 있던 실측(i137 은 9일)을 덮되, 표는 이력을 영구 보관하므로 창이
# 없으면 반년 전 행까지 매 tick `git worktree list` 를 친다. 상한은 후보마다
# `bin/dev-ls`(/proc 전수, 최대 6.8초 실측)가 돌기 때문이다.
LEFTOVER_DAYS = 14
LEFTOVER_LIMIT = 10
# 보류된 수리 재집기(이슈 #959)가 되돌아보는 창과 한 tick 발사 상한. 보류는 산 세션이
# 끝나기를 기다리는 것이라 보통 몇 분이면 풀린다 — 창은 주말을 넘는 정도로 두고, 그보다
# 오래된 실패는 사람이 이미 봤거나 볼 몫이다. 상한은 한 tick 에 수리 세션이 몰려 뜨는 것을 막는다.
HELD_REPAIR_DAYS = 3
HELD_REPAIR_LIMIT = 2
# 게이트 red 로 세운 큐의 정지 플래그(setting KV). **사람이 화면에서 풀 때까지
# 유지된다** — 코드의 `break` 만으로는 정지가 5분짜리 일시정지에 그친다(timer
# 5분 · 등록마다 spawn_worker · 승인/재시도마다 spawn_worker 셋 다 큐를 다시
# 깨운다). 사용자 결정(축 4)의 뜻은 "develop 조합이 의심스러우니 사람이 볼
# 때까지 멈춘다" 이므로, 그 뜻이 사는 곳은 프로세스 수명보다 오래 가는 DB 다.
# 이 이름은 **기본 저장소 전용**이다 — 갈래는 `halt_key` 참조.
HALT_KEY = "merge.halted"


def halt_key(repo):
    """저장소별 정지 키 — 기본 저장소는 **옛 키를 그대로 쓴다**.

    옛 키를 유지하는 이유는 이관 회피다: 살아있는 DB 에 이미 `merge.halted`
    가 걸려 있을 수 있고, 키를 바꾸면 그 정지가 조용히 풀린 것처럼 보인다
    (사람이 원인을 보기 전에 큐가 다시 도는, 정확히 이 플래그가 막는 상황).

    정지를 저장소별로 가르는 이유(이슈 #170): 전역으로 두면 이 판이 **없던
    결합**을 새로 만든다 — claude-home 게이트 red 가 EdgeSquare 머지를
    얼린다. 큐가 저장소를 다루기 전엔 claude-home 이 아예 큐 밖이었으니
    그 결합은 회귀가 아니라 신규다."""
    return HALT_KEY if repo == config.MERGE_REPO_DEFAULT else f"{HALT_KEY}.{repo}"


def halt_meta_key(repo):
    """정지를 건 행의 구조 기록 키 — 정지 키 옆이다(이슈 #1527, 설계 6장). 값은 JSON
    `{"issue", "row", "branch", "reds"}` 이고 개인 모드만 쓴다. 정지 문안(사람이 읽는 글)은 그대로 두고, 자동 해제가
    읽을 이슈 번호를 여기 따로 둔다 — 문안 속 `#<이슈>` 를 다시 파싱하지 않는다."""
    return halt_key(repo) + ".meta"


def green_key(repo):
    """큐가 초록으로 잰 기준 브랜치 커밋(온전한 sha)을 적는 설정(이슈 #20837). 진 요청이 줄을 세울지를 이것으로 가른다(`_base_suspect`).
    아무도 안 잰 트리를 올린 머지는 적지 않는다(`_put_green`) — 적으면 깨진 기준 브랜치 위에서 뒤의 요청이 하나씩 다 떨어진다."""
    return f"merge.green.{repo}"


# 이번 프로세스에서 `_lift_halt` 가 **실제로** 정지를 비운 행(큐 id). drain 은 이 표지가 있을 때만 메모리 정지를 푼다 —
# DB 에 정지가 없다는 사실만으로 풀면 `_set_halt` 기록이 실패한 패스에서 red 를 낸 저장소가 남의 행을 민다(drain 머리 주석).
# 개인 모드 drain 은 한 프로세스·한 스레드에서 행을 차례로 돌므로(`run_local` → `process`) 모듈 집합이면 된다.
_AUTO_RELEASED = set()

# 같은 이슈의 요청이 제 탓으로 진 수(`OWN_HEADS`)의 상한(이슈 #1527·#20837) — 닿으면 보통 수리 세션을 더 띄우지 않는다(`_too_many`·`_past_limit`).
# 수리 행이 빨강일 때마다 수리 세션이 다시 뜨면 무한히 돈다. 정지 기록의 `reds` 는 화면 글일 뿐 상한이 아니다.
REPAIR_RED_LIMIT = 3
# 까닭을 가리지 않고 같은 이슈의 요청이 이어 진 수의 상한 — 못 가린 빨강이나 충돌만 되풀이해도 수리 세션이 끝없이 뜨지 않게 막는다(이슈 #20837).
STUCK_LIMIT = 6

# 줄을 세우지 않은 빨강 행의 `detail` 끝에 붙는 표지(이슈 #20121·#20837). 정지 집계(`merge_halts.is_halt`)와 수리 지시문이 이 글로 알아본다.
NO_HALT_TAIL = " · 큐는 계속 돈다"
# 줄을 세운 빨강의 꼬리 — 뒤에 까닭(`_base_suspect`)이 붙는다. 설정 때문에만 선 것은 그 요청 탓의 표지를 지닌다.
HALT_TAIL = " · 줄을 세운다: "
HALT_BY_SETTING = "설정이 늘 세운다"
# 머지 커밋에서 두 번 지고 base 에서는 안 져 이 요청 탓으로 가려낸 사유의 머리 — 세 번 상한(`_too_many`)과 수리 지시문이 이 글로 알아본다.
# 옛 행의 `이 요청 탓: ` 은 머지 커밋에서 다시 재 보지 않은 것이라 일부러 안 맞는다(이슈 #20837).
MINE_HEAD = "이 요청 탓(머지 커밋에서 두 번 졌다): "
# 진 시험만 다시 도는 명령이 없는 저장소의 두 머리(`_red_again`, 이슈 #20837): 게이트를 두 번 돌아 다 졌는데 함께 진 시험이 없다, 설정대로 한
# 번만 돌고 졌다. 상한(`_too_many`)은 `MINE_HEAD` 와 함께 세지만 「가려졌다」로 읽는 자리는 `MINE_HEAD` 뿐이다.
TWICE_HEAD = "두 판에서 다 졌다: "
ONCE_HEAD = "한 판만 돌고 졌다: "
OWN_HEADS = (MINE_HEAD, TWICE_HEAD, ONCE_HEAD)
# 한 번 다시 서고도 누구 탓인지 못 가린 사유의 머리.
UNSURE_HEAD = "가리지 못했다(다시 재기 1번 뒤): "
QUICK_WHAT = "짧은 점검"          # 짧은 점검을 부르는 이름 — 도는 행 `detail` 의 머리라 화면이 시한을 고를 때 읽는다(`running_limit`)


# 자동 처리(등록이 곧 approved) 설정 키.
AUTO_KEY = "merge.auto"


def auto_key():
    """자동 처리 설정 키 — `merge.auto` 하나."""
    return AUTO_KEY


def _repo_key(row):
    """행이 가리키는 저장소 키. 빈 값이면 기본 저장소다.

    `repo` 컬럼은 `DEFAULT 'edge'` 로 붙었고 옛 행은 전부 EdgeSquare 였다 —
    빈 값을 기본값으로 눕히는 건 그 사실을 그대로 옮기는 것이지 추측이 아니다.
    **모르는 키를 눕히는 것과는 다르다**(`_spec` 참조)."""
    return (row.get("repo") or config.MERGE_REPO_DEFAULT)


# 일 범위 spec 메모(팀 콘솔 P2) — `merge_local` 처리기가 도는 동안만 사전이고, 밖에서는 None.
# 한 머지가 `_spec` 을 여러 자리(precheck·_process·수리·보관)에서 부르는데 `fresh=True` 마다
# 등록 저장소 탐침(git·DB 쓰기)이 붙었다 — 일 하나에 탐침 한 번이면 충분하다.
# contextvar 다(#1158 잔여) — 모듈 전역이면 다른 스레드의 일이 메모를 보거나 지운다.
_JOB_SPECS = contextvars.ContextVar("merge_job_specs", default=None)


def _spec(row):
    """행의 저장소 spec(사본) 또는 None — 등록 목록 밖이면 None(fail-closed).

    None 을 받은 호출부는 **terminal** 실패로 내린다(`precheck`). 사람이
    체크아웃을 정리해서 풀리는 종류가 아니기 때문이다 — 미등록 키를 풀려면
    `config.MERGE_REPOS` 에 등재해야 하고, 그건 큐가 다시 집어서 되는 일이
    아니다. 기본값으로 눕히면 오타 하나가 남의 저장소 브랜치를 EdgeSquare
    `develop` 로 밀어 넣는다 — 되돌릴 수 없는 쪽이 정확히 그 방향이다.

    `merge_local` 일 안(`_JOB_SPECS` 가 사전)에서는 키마다 처음 한 번만 탐침(`fresh=True`)하고
    그 뒤는 그 결과의 사본을 준다. 일 밖은 지금처럼 매번 탐침한다."""
    key = _repo_key(row)
    memo = _JOB_SPECS.get()
    if memo is None:
        return config.merge_repo(key, fresh=True)
    if key not in memo:
        memo[key] = config.merge_repo(key, fresh=True)
    return copy.deepcopy(memo[key])


def _unknown_repo_reason(row):
    """미등록 저장소 거절 사유 — 무엇을 어디에 등재해야 하는지까지 적는다.

    등록 표에 있으나 막힌 저장소(선언 오류·꺼짐·이 실행기에 경로 없음)는 「모른다」가 아니다 — 그 사유
    (`config.repo_problem`)를 그대로 올린다. 그래야 사람이 등재 대신 선언을 고치러 간다."""
    problem = config.repo_problem(_repo_key(row))
    if problem:
        return (f"등록 저장소가 막혔다: {_repo_key(row)} — {problem}. 선언(base 에 머지된 판)이나 "
                "등록을 고친 뒤 머지 요청을 다시 올려라")
    return (f'모르는 저장소다: {_repo_key(row)} — 큐가 아는 키는 '
            f'{", ".join(sorted(config.MERGE_REPOS))} 다. 등록 목록'
            "(`config.MERGE_REPOS`)에 없으면 어느 체크아웃에서 머지해야 "
            "하는지 알 수 없어 밀지 않는다")


def _gate_cmd(spec):
    """그 저장소의 게이트를 사람이 그대로 칠 수 있는 한 줄로 — 워크트리 루트
    기준이다. `gate_cwd` 가 있으면 이동까지 붙인다."""
    if not spec:
        return ""
    cmd = " ".join(spec.get("gate") or ())
    cwd = spec.get("gate_cwd") or ""
    if not cmd:
        return ""
    return f"cd {cwd} && {cmd}" if cwd else cmd


def gate_timeout(spec):
    """전체 게이트 명령 하나의 시한(초) — 선언 `[gate] timeout`(spec `gate_timeout`), 없으면 `GATE_TIMEOUT_SEC`."""
    t = (spec or {}).get("gate_timeout")
    return t if isinstance(t, int) and not isinstance(t, bool) and t > 0 else GATE_TIMEOUT_SEC


def gate_budget(spec):
    """그 저장소 게이트의 워커 시한(초) — `gate_timeout`.

    원격 마감(`[gate.remote]` args 의 `--deadline`)은 따로다. 원격 클라이언트도 이 값에서 끊는다(이슈 #1456).

    `[gate.quick]` 저장소는 base 에서 다시 돌기 몫을 더한 한 요청의 예산이다(이슈 #20121). 게이트 명령 하나의 시한은
    `quick` 을 뗀 명세 사본(`_gate_copy`)으로 부를 때의 값이다."""
    return gate_timeout(spec) + (BASE_RERUN_TIMEOUT_SEC if (spec or {}).get("quick") else 0)


def repo_gate_budget(key):
    """저장소 키 → `gate_budget`. 등록 밖이거나 선언을 못 읽으면 `GATE_TIMEOUT_SEC` — 화면·임대가 부르는 길이라
    던지지 않는다."""
    try:
        spec = config.MERGE_REPOS.get(key or config.MERGE_REPO_DEFAULT)
    except Exception:                                  # noqa: BLE001 — 선언 탐침 실패는 기본 시한으로 눕힌다
        spec = None
    return gate_budget(spec)


def repo_sync_budget(key):
    """저장소 키 → 따라 받기 시한(초, `[sync]` timeout). 선언이 없거나 못 읽으면 0(이슈 #2420)."""
    try:
        spec = config.MERGE_REPOS.get(key or config.MERGE_REPO_DEFAULT) or {}
    except Exception:                                  # noqa: BLE001 — `repo_gate_budget` 과 같은 이유
        return 0
    return (spec.get("sync") or {}).get("timeout") or 0


def _quick_of(key):
    """저장소 키 → 선언 `[gate.quick]` 명세, 없거나 못 읽으면 None."""
    try:
        return (config.MERGE_REPOS.get(key or config.MERGE_REPO_DEFAULT) or {}).get("quick")
    except Exception:                                  # noqa: BLE001 — `repo_gate_budget` 과 같은 이유
        return None


def repo_request_wall(key):
    """요청 하나가 시험에 쓸 수 있는 가장 긴 시간(초) — 다음 행을 집을지(`drain`)와 일 임대가 이 값을 본다.

    `[gate.quick]` 저장소는 앞 판 몫을 더한다(이슈 #20121). 전체 시험을 먼저 받는 요청이 짧은 점검에서 멈췄고 그것이 base 탓이면
    게이트와 다시 돌기가 두 번씩 돈다(`_gate_quick`). 한 번 몫만 남기고 집으면 유닛 상한이 도는 요청을 끊는다. 앞 판은 짧은 점검의
    시한으로 센다 — 그보다 길었으면 `_gate_quick` 이 둘째 판을 돌지 않아 이 셈이 참이다(이슈 #20631)."""
    quick = _quick_of(key)
    first = quick["timeout"] + BASE_RERUN_TIMEOUT_SEC if quick else 0
    return first + repo_gate_budget(key) + repo_sync_budget(key)


def pass_end_reserve(key):
    """패스 끝 작업(배포·push 등)에 남길 시간(초) — 배포 시한이 기본보다 긴 저장소는 여유 위에 그 시한을 더한다(이슈 #20121). 모자라면 유닛
    상한이 배포를 되돌리는 도중에 끊는다."""
    try:
        timeout = (deploy_spec(config.MERGE_REPOS.get(key or config.MERGE_REPO_DEFAULT)) or {}).get("timeout") or 0
    except Exception:                                  # noqa: BLE001 — `repo_gate_budget` 과 같은 이유
        timeout = 0
    return DRAIN_WALL_MARGIN_SEC + (timeout if timeout > DEPLOY_TIMEOUT_SEC else 0)


def running_limit(row):
    """도는 요청의 지금 게이트 명령 → (시한 초, 넘기면 보류인가). 머지 진행 화면이 쓴다. `[gate.quick]` 저장소는 짧은 점검과 전체
    시험의 시한이 달라 워커가 적은 `detail`(`_gate_quick`)로 가른다."""
    key = _repo_key(row)
    quick = _quick_of(key)
    if not quick:
        return repo_gate_budget(key), False
    if (row["detail"] or "").startswith(QUICK_WHAT):
        return quick["timeout"], True
    return repo_gate_budget(key) - BASE_RERUN_TIMEOUT_SEC, True


def valid_repo_key(repo):
    """락 이름·발사 argv 에 실어도 되는 저장소 키인가 — `REPO_KEY_RE`."""
    return isinstance(repo, str) and bool(REPO_KEY_RE.match(repo))


def lock_path(repo):
    """저장소 `repo` 의 워커 락 자리 — `LOCK_DIR/merge-worker.<repo>.lock`. 키 꼴 밖이면 ValueError."""
    if not valid_repo_key(repo):
        raise ValueError(f"락을 잡을 저장소 키가 아니다: {repo!r}")
    return os.path.join(LOCK_DIR, f"merge-worker.{repo}.lock")


def _try_flock(path, how=fcntl.LOCK_EX):
    """`path` 를 `how | LOCK_NB` 로 잡아 본다 → 열린 파일(닫으면 풀린다) 또는 None."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f = open(path, "a")
    try:
        fcntl.flock(f.fileno(), how | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


class RepoLock:
    """`acquire_lock` 이 돌려주는 락 — 옛 단일 락 SH 와 저장소 락 EX 두 fd 를 함께 쥐고, `close()` 가 둘 다 놓는다."""

    def __init__(self, legacy, repo):
        self._files = [repo, legacy]

    def close(self):
        files, self._files = self._files, []
        for f in files:
            f.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def acquire_lock(repo):
    """그 저장소의 단일 실행 보장(이슈 #1538). 잡으면 `RepoLock`(`close()` 로 풀림), 못 잡으면 None.

    **`repo` 는 필수다** — 조용한 전역 기본값을 두면 저장소를 빠뜨린 호출 하나가 남의 저장소 워커와 한 락을
    두고 다투거나(줄이 다시 하나가 된다) 아무와도 안 다툰다. 키 꼴 밖이면 ValueError(`lock_path`).

    **옛 단일 락(`LOCK_PATH`)은 바깥과의 계약이라 지우지 마라.** 저장소 락(`LOCK_EX | LOCK_NB`)보다 먼저 옛 락을
    `LOCK_SH | LOCK_NB` 로 잡고 **돌려준 락이 닫힐 때까지 쥔다**. 이 파일을 EX 로 잡던 바깥 쪽
    `watchdog-personal/team-143/edge-follow/edge-follow` 는 143 옛 팀 콘솔과 함께 걷었다(#2294 판 E 정리, 2026-12-13).
    계약은 옛 코드 워커와 아래 nightly-full 때문에 그대로 둔다. EdgeSquare `bin/nightly-full` 의 `take_merge_lock` 은 무거운 레인 동안 워커와 같은 꼴(이 파일 SH +
    `merge-worker.edge.lock` EX)로 잡는다(#1540). 그래서:
    - 저장소가 다른 새 워커끼리는 SH 를 함께 쥔다(서로 안 막는다).
    - 새 워커가 하나라도 돌면 바깥 쪽(과 옛 코드 워커)의 EX 는 못 잡고 비켜선다 — 한 체크아웃에 쓰는 쪽이 둘이 되지 않는다.
    - 바깥 쪽이 EX 를 쥐면 새 워커는 저장소를 가리지 않고 None 이다. nightly-full 은 워커와 같은
      꼴(옛 락 SH + edge 락 EX)이라 edge 줄만 서고 claude 줄은 안 선다(#1540).
    저장소 락을 못 잡으면 SH 도 곧 놓는다 — 남기면 그 프로세스가 사는 동안 바깥 EX 가 막힌다.

    반환값을 버리면 GC 가 파일을 닫아 락이 조용히 풀린다 — 호출자는 반드시
    변수에 들고 있어야 한다."""
    path = lock_path(repo)
    legacy = _try_flock(LOCK_PATH, fcntl.LOCK_SH)
    if legacy is None:
        return None
    mine = _try_flock(path)
    if mine is None:
        legacy.close()
        return None
    return RepoLock(legacy, mine)


# ── 배포 락·세대 표식(이슈 #1538) — 머리말은 `_deploy_after_drain` ──────────────────────

def deploy_lock_path():
    return os.path.join(LOCK_DIR, DEPLOY_LOCK_NAME)


def deploy_stamp_path():
    return os.path.join(LOCK_DIR, DEPLOY_STAMP_NAME)


def deploy_stamp():
    """배포 세대 표식의 지금 값 — 없거나 못 읽으면 빈 문자열."""
    try:
        with open(deploy_stamp_path(), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def _touch_deploy_stamp():
    """배포 세대를 한 칸 올린다 — 시각(ns)·pid 라 같은 초의 두 배포도 다른 값이다. 쓰기 실패는 삼킨다(배포는
    이미 끝났다 — 도는 워커가 그 배포를 못 알아챌 뿐이고, 그 워커는 다음 패스에 새 코드로 다시 뜬다)."""
    try:
        os.makedirs(LOCK_DIR, exist_ok=True)
        tmp = deploy_stamp_path() + f".{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(f"{time.time_ns()}-{os.getpid()}\n")
        os.replace(tmp, deploy_stamp_path())
    except OSError:
        pass


def deploy_running():
    """지금 배포가 도는 중인가 — 배포 락을 `LOCK_SH | LOCK_NB` 로 잡아 보고 곧 놓는다. 못 잡으면 True.

    작업자 PC 에서는 관제소가 DB 에 적은 알림으로 본다(이슈 #20676, `tell_deploy`) — 배포는 관제소 PC 에서만 돌고 그 락은 여기서 안 보인다. 못
    읽으면 None 이다. 「안 돈다」가 아니므로 부르는 쪽은 다음 행을 안 집는다."""
    if owner.worker():
        try:
            with contextlib.closing(tracker.connect()) as conn:
                said = tracker.deploy_said(conn)
        except (sqlite3.Error, OSError):
            return None
        return said is not None and abs(said["age"]) < DEPLOY_STALE_SEC         # 시계가 뒤로 가면 음수다
    f = _try_flock(deploy_lock_path(), fcntl.LOCK_SH)
    if f is None:
        return True
    f.close()
    return False


class _DeployTold:
    """쥔 배포 락과 그것을 알리는 `deploy_state` 의 행. `close()` 가 행을 지우고 락을 놓는다. 알림이 져도 배포는 간다 — 다음 맥박이 다시 적는다."""

    def __init__(self, lock, sha):
        self.lock, self.sha, self.at = lock, sha, int(time.time())
        self.unit = f"{os.path.basename(sys.argv[0]) or 'python'}:{os.getpid()}"
        self.over = threading.Event()
        self._say(tracker.deploy_say, self.sha)
        self.beat = threading.Thread(target=self._beats, name="deploy-beat", daemon=True)
        self.beat.start()

    def _say(self, do, *more):
        try:
            with contextlib.closing(tracker.connect()) as conn:
                do(conn, self.unit, self.at, *more)
        except Exception as e:  # noqa: BLE001 — 알림이 배포를 세우지 않는다
            print(f"[merge_worker] 배포 알림을 못 적었다: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)

    def _beats(self):
        while not self.over.wait(DEPLOY_BEAT_SEC):
            self._say(tracker.deploy_say, self.sha)

    def close(self):
        self.over.set()
        self.beat.join()
        self._say(tracker.deploy_hush)
        self.lock.close()


def tell_deploy(lock, path=""):
    """쥔 배포 락을 다른 PC 의 머지 워커에 알린다 → 닫으면 알림과 락이 함께 풀리는 것. 다른 PC 가 없거나 락을 못 쥐었으면(None) 받은 그대로다.
    `path` 는 배포할 체크아웃이다."""
    if lock is None or not mergehome._others():
        return lock
    return _DeployTold(lock, _git(path, "rev-parse", "HEAD")[1].strip()[:40] if path else "")


def _wait_deploy_lock(how, wait):
    """배포 락을 `how` 로 `wait` 초까지 0.1초마다 잡아 본다 → 열린 파일 또는 None."""
    end = time.monotonic() + wait
    while True:
        f = _try_flock(deploy_lock_path(), how)
        if f is not None or time.monotonic() >= end:
            return f
        time.sleep(0.1)


def _deploy_moved(stamp0):
    """패스를 시작한 뒤 배포가 끼었나 — 지금 도는 중이거나(작업자가 못 읽었으면 도는 것으로 친다) 세대 표식이 바뀌었으면 True. 관제소가 멈춘
    것(`hold`)도 같다: 다음 행을 안 집는다.

    검사 자체가 OSError 로 죽으면 False(「배포 없음」)로 접는다 — 새면 drain 의 예외 갈래로 떨어져 이미 머지된
    행의 배포·push·훅이 통째로 빠진다. 놓친 배포의 값은 옛 판 모듈로 한 행 더 미는 것뿐이다."""
    try:
        return bool(hold.why()) or deploy_running() is not False or deploy_stamp() != stamp0
    except OSError:
        return False


# 워커 진입 때 읽은 배포 표식 — (LOCK_DIR, 값). `main` 이 맨 먼저 적고 `drain` 이 그 값과 견준다: 진입 뒤(미리 싣기·
# 재기·회수 도중)에 끝난 배포도 놓치지 않게. LOCK_DIR 가 다르면(시험이 자리를 옮겼다) 쓰지 않는다.
_ENTRY_STAMP = None


def _pass_stamp():
    """이 패스가 견줄 배포 표식 — 진입 때 읽은 값이 있으면 그것, 없으면 지금 값."""
    if _ENTRY_STAMP is not None and _ENTRY_STAMP[0] == LOCK_DIR:
        return _ENTRY_STAMP[1]
    return deploy_stamp()


# ── 작업 허가와 집(이슈 #20676 판 7) ── 집이 작업자인 저장소의 워커가 기준 브랜치를 옮기기 바로 앞과 push 바로 앞에서 본다. 끊긴 PC 의
# 집은 옮겨지고, 그때 옛 워커는 게이트 한가운데일 수 있다. 관제소 PC 의 워커는 아무것도 안 본다.

class Shut(Exception):
    """이 PC 가 지금 올리면 안 된다 — 글이 그 까닭이다. 아무것도 안 올린 자리에서만 던진다."""


@dataclasses.dataclass
class _Watch:
    """작업자에서 도는 패스 하나."""
    repo: str
    seen: bool = False       # 이 패스가 허가 파일을 본 적이 있나
    work: int | None = None  # 지금 요청의 `merge_local` 일
    up: bool = False         # 지금 요청을 올리기 시작했나 — 그 뒤의 예외는 올라갔는지 모르는 것이라 대기로 되돌리지 않는다


_WATCH = contextvars.ContextVar("merge_watch", default=None)


@functools.lru_cache(maxsize=1)
def _permit():
    """허가를 읽는 규칙은 세션의 훅과 하나다 — 플러그인 `lib/permit.py`. 그 폴더를 sys.path 에 얹지 않는 까닭은 `worktree_archive._wtloss`."""
    import importlib.util
    for name in ("wdtree", "permit"):
        if name == "wdtree" and name in sys.modules:
            continue
        spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(os.path.abspath(__file__)), "claude-plugin", "lib", f"{name}.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if name == "wdtree":
            sys.modules[name] = mod          # `permit` 이 이름으로 싣는다
    return mod


def permit_late():
    """→ `(이 PC 의 작업 허가가 묵은 까닭, 허가를 보는 PC 인가)`. 파일이 없으면 허가를 안 보는 PC 라 훅처럼 지나간다. 묵은 것, 다른 부팅의 것,
    못 읽는 것은 묵은 것이다."""
    if not owner.worker():
        return "", False
    try:
        lib = _permit()
        kind, age, _mark_ = lib.look()
    except Exception as e:  # noqa: BLE001 — 못 보면 끊긴 것으로 친다
        return f"이 PC 의 작업 허가를 못 읽었다({e.__class__.__name__})", True
    if kind == lib.LATE:
        return "관제소와 끊겨 있다" + (f"(작업 허가가 {age // 60}분 묵었다)" if age is not None and age >= 0 else "(작업 허가가 이번 부팅의 것이 아니다)"), True
    return "", kind != lib.NONE


def _watching(repo):
    """패스를 시작하며 `_WATCH` 에 둘 값 — 관제소 PC 면 None 이고 파일을 안 읽는다."""
    return _Watch(repo, seen=permit_late()[1]) if owner.worker() else None


def shut(conn=None):
    """기준 브랜치를 옮기거나 push 하기 **바로 앞에서** 묻는다 → 하면 안 되는 까닭, 해도 되면 빈 글. 기다린 뒤에는 다시 묻는다.

    허가와 집을 함께 본다. 끊긴 동안 집이 옮겨진 뒤에 이어지면 허가는 새것인데 집은 딴 곳이고, 끊긴 채면 집을 물을 수 없는데 허가는 묵는다.
    집을 못 물으면 안 된다고 답한다 — 올린 것을 적을 길도 없다.

    허가 파일이 없으면 이렇게 가른다. 이 패스에서 한 번도 못 봤으면 허가를 안 받는 PC 라 집만 본다 — 그런 PC 의 집은 사람이 옮긴다.
    보던 것이 없어졌으면 거둔 것이다(`pcagent._no_permit` — 작업자에서 뺐거나 관제소가 됐다). 작업자면 올리지 않고, 관제소가 됐으면 집만 본다.

    답이 「된다」인 뒤에 남는 틈: 이때 허가는 9분 안의 것이고 집은 마지막 허가에서 20분이 지나야 옮긴다. 그래서 11분 안에 끝나는 git 명령은
    (머지 60초, push 120초) 옮기기와 안 겹친다. 이 답과 git 이 ref 를 바꾸는 사이에 PC 가 11분 넘게 멎었다 깨는 것만 남는다."""
    w = _WATCH.get()
    if w is None:
        return ""
    late, there = permit_late()
    if late or w.seen and not there and owner.worker():
        return late or "이 PC 의 작업 허가를 거뒀다"
    w.seen = w.seen or there
    try:
        why = mergehome.not_here(w.repo, conn)
    except Exception as e:  # noqa: BLE001 — 모르면 안 올린다
        why = f"저장소의 집을 못 물었다({e.__class__.__name__}: {e})"[:200]
    return why or permit_late()[0]                     # 문은 끊기면 60초를 두드린다 — 그사이 묵었을 수 있다


def _guard(conn=None):
    if why := shut(conn):
        raise Shut(why)


def _move_mine(conn, rid, state, detail, also=(), allowed=("approved", "running")):
    """이 워커가 아직 쥔 요청만 옮긴다 → 옮겼나. 새 집이 이 일을 이미 쟀거나(`settle_uncertain`) 새 일로 다시 집었으면 그쪽 것이다 — 덮으면
    한 요청이 두 번 들어간다."""
    wid = _WATCH.get().work
    cur = conn.execute(
        f"UPDATE merge_request SET state=?, detail=?, updated=? WHERE id=? AND state IN ({','.join('?' * len(allowed))}) AND work_id=? "
        "AND NOT EXISTS (SELECT 1 FROM work WHERE id=? AND (state='uncertain' OR result LIKE '%\"settled\"%'))",
        (state, detail, tracker._now(), rid, *allowed, wid, wid))
    return tracker._commit_with(conn, cur, also)


def _fenced():
    w = _WATCH.get()
    return w is not None and w.work is not None


CUT_TELL = 2                    # 한 요청이 이만큼 거듭 못 올라가면 사람에게 한 번 알린다
_CUT_RE = re.compile(r" · 못 올림 ([0-9]+)번째")
_DIED_RE = re.compile(rf" · 워커 멈춤 ([0-9]+)/{HOLD_LIMIT}")


# 다른 PC 의 브랜치를 못 받은 보류의 글(`_pull`). 판정이 아니라 못 올라간 것이라 `대기:` 글처럼 수를 나른다.
_FAR_HOLD_RE = re.compile(r" 에(?:서| 닿지 않아) 브랜치 \S+ 를 못 받았다")


def _carries(detail):
    """이 글이 꼬리로 수를 나르는 글인가."""
    return detail.startswith(WAIT_PREFIX) or _FAR_HOLD_RE.search(detail) is not None


def _counts(detail):
    """`대기:` 글과 브랜치를 못 받은 보류 글이 이어 온 `(끊긴 횟수, 워커가 죽은 횟수)`."""
    detail = detail or ""
    return tuple(int(m[1]) if _carries(detail) and (m := rx.search(detail)) else 0 for rx in (_CUT_RE, _DIED_RE))


def _tails(cuts, deaths, k):
    """대기 글의 꼬리. 보류 수는 맨 뒤다(`_WAIT_HOLDS_RE`)."""
    return ((f" · 못 올림 {cuts}번째" if cuts else "") + (f" · 워커 멈춤 {deaths}/{HOLD_LIMIT}" if deaths else "")
            + (f" · 보류 {k}/{HOLD_LIMIT} 유지" if k else ""))


def without_counts(detail):
    """끊긴 횟수와 워커가 죽은 횟수의 꼬리를 뗀 글 — 글을 통째로 견주는 자리의 몫이다."""
    return _DIED_RE.sub("", _CUT_RE.sub("", detail or ""))


def _send_back(conn, row, was, why, *, died=False, mine=False):
    """올리지 못한 요청을 대기로 돌리고 무엇을 기다리는지 이슈에 적는다 → 돌렸나. `was` 는 집기 전의 글이다.

    끊긴 횟수와 워커가 죽은 횟수는 보류 수와 따로 센다. 앞의 보류 수는 꼬리로 그대로 나른다. 끊긴 것(`died` 거짓)은 요청 탓이 아니라
    몇 번이든 실패로 안 내리고, `CUT_TELL` 번째에 한 번 알린다. 워커가 죽은 것은 `HOLD_LIMIT` 번째면 안 돌리고 거짓이다 — 돌 때마다
    워커를 죽이는 요청이 게이트를 끝없이 되풀이하지 않게. 게이트가 판정을 내면 두 수는 처음부터다."""
    cuts, deaths = _counts(was)
    cuts, deaths, k = cuts + (not died), deaths + died, _wait_kept_holds(was)
    if died and deaths >= HOLD_LIMIT:
        return False
    detail = f"{WAIT_PREFIX} {why} — 올리지 않았다{_tails(cuts, deaths, k)}"
    note = None
    if not died and cuts == CUT_TELL:
        note = _note(row, "머지가 거듭 멈춘다", f"{why}. 실패가 아니라 줄에 그대로 있고, 저장소의 집이 관제소와 이어지면 저절로 다시 돈다. "
                     "계속 끊기면 그 PC 의 망을 보거나 저장소의 집을 옮긴다", about="", gist=f"관제소와 끊겨 머지를 {cuts}번째 못 올렸다",
                     kind="blocked", dedup=f"merge_cut:{row['id']}")
    also = _also(note, "approved")
    if not (_move_mine(conn, row["id"], "approved", detail, also, ("running",)) if mine else
            tracker.merge_req_mark_if(conn, row["id"], ("running",), "approved", detail, also=also)):
        return False
    then = (f"다음 워커가 다시 돈다. 워커가 {deaths}번째 멈췄고 {HOLD_LIMIT}번째면 실패로 내린다" if died else
            f"저장소의 집이 관제소와 이어지면 거기서 처음부터 다시 돈다({cuts}번째)")
    _log(conn, row["issue_id"], f'[머지 멈춤] {row["branch"]} — {why}. 아무것도 올리지 않았다. {then}')
    if note:
        note(owed=True)
    return True


def _leave(rid, prev_detail, why):
    """올리지 않고 그만둔다 → `process` 의 결과. 요청과 함께 태운 것을 대기로 돌려(`_send_back`) 그때의 집이 처음부터 다시 돌게 한다. DB 에 못
    닿으면 `running` 으로 남기고 까닭을 이 PC 에 적어 둔다(`_left_put`) — 다음 워커가 그것을 보고 끊긴 것과 죽은 것을 가른다."""
    seat, w = _SEAT.get(), _WATCH.get()
    riders = seat.riders if seat is not None else []
    all_ = [(rid, "" if prev_detail is _UNSET else prev_detail or ""), *((r.row["id"], r.detail or "") for r in riders)]
    try:
        with contextlib.closing(tracker.connect()) as conn:
            for i, was in all_:
                if row := tracker.merge_req(conn, i):
                    _send_back(conn, row, was, why, mine=w.work is not None)
        riders.clear()                                 # 다 내려놓았다 — `_get_off` 가 새 집이 집은 것을 또 되돌리지 않게
    except sqlite3.Error as e:
        print(f"[merge_worker] 올리지 않은 요청을 대기로 못 되돌렸다({rid}): {e}", file=sys.stderr, flush=True)
        _left_put(w.repo, "cut", {str(i): {"work": w.work, "why": why, "was": was} for i, was in all_})
    return False, f"{WAIT_PREFIX} {why} — 올리지 않았다", "held"


def _cut_off(rid, prev_detail, e):
    """예외 `e` 가 관제소와 끊겨서 난 것이고 아직 아무것도 안 올렸으면 그만둔다(`_leave`) → 그 결과, 아니면 None. 문의 시한에 진 문장은 지금
    이어져 있어도 끊긴 것이다."""
    w = _WATCH.get()
    if w is None or w.up:
        return None
    lost = isinstance(e, dbdoor.NotOwner) or isinstance(e, sqlite3.OperationalError) and str(e).startswith(("database is locked", "DB 문"))
    why = permit_late()[0] or (f"관제소의 DB 와 끊겼다({e})"[:200] if lost else shut())
    return _leave(rid, prev_detail, why) if why else None


# DB 에 못 적은 것을 이 PC 에 적어 두는 자리. 저장소의 머지 잠금을 쥔 워커만 읽고 쓴다.

def _left_path(repo):
    return wdhome.path("run", f"merge-left-{repo}.json")


def _left(repo):
    try:
        with open(_left_path(repo), encoding="utf-8") as f:
            got = json.load(f)
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _left_put(repo, what, more):
    got = _left(repo)
    got[what] = {**got.get(what, {}), **more}
    path = _left_path(repo)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".new", "w", encoding="utf-8") as f:
            json.dump(got, f, ensure_ascii=False)
        os.replace(path + ".new", path)
    except OSError as e:
        print(f"[merge_worker] 못 적은 것을 이 PC 에도 못 남겼다({what}): {e}", file=sys.stderr, flush=True)


def _pick_up(conn, repo):
    """이 PC 에 적어 둔 것을 DB 로 옮기고 지운다. 확인 불가를 다 잰 뒤에 부른다 — 그때까지 `running` 인 것은 일을 못 적은 채 끊긴 요청이다."""
    got = _left(repo)
    if not got:
        return
    for rid, job in got.get("cut", {}).items():
        if (row := tracker.merge_req(conn, int(rid))) and row["state"] == "running":
            _send_back(conn, row, job["was"], job["why"])
    owed = {row["id"]: row for row, _home in unpushed(conn, repo)}
    for rid, job in got.get("push", {}).items():
        if row := owed.get(int(rid)):
            _say_unpushed(conn, repo, row["base"], row, job["why"], f'({job["at"]})')
    os.unlink(_left_path(repo))


def reap_stale_running(conn, repo=None, minutes=STALE_RUNNING_MIN):
    """죽은 워커가 남긴 running 을 approved 로 되돌린다. 회수 건수 반환.

    `repo` 를 주면 그 저장소만이다(이슈 #1538) — 그 저장소 락을 쥔 `drain` 이 부른다. 다른 저장소의 도는 게이트는
    그 저장소 락이 지키므로, 30분이 넘었다고 여기서 거두면 산 머지를 다시 집게 만든다."""
    n = 0
    for row in tracker.merge_req_stale_running(conn, minutes=minutes, repo=repo):
        try:
            tracker.merge_req_mark(conn, row["id"], "approved", REAPED)
            n += 1
        except sqlite3.Error:
            pass
    return n


def reap_lost_running(conn, repo):
    """일을 새로 적기 전에 죽은 워커가 집어 둔 요청(`tracker.merge_req_lost_running`)을 잰다(이슈 #20701) — base 에 들었으면 머지됨,
    아니면 대기로. 그 저장소 락을 쥐고 확인 불가인 일이 없을 때만 부른다. 줄에 섰던 요청은 `work_id` 가 남아 있어 30분 회수가 안 거두고,
    앞장이 태울 요청을 고르는 동안이 바로 그 틈이다."""
    for row in tracker.merge_req_lost_running(conn, repo):
        spec = config.merge_repo(_repo_key(row))
        if spec is None:
            continue
        verdict, sha = _measure_git(spec["path"], row["base"], row["branch"], head=row["head_sha"], **_pc_kw(row),
                                    **({} if mergehome._alone(spec) else {"far": True}))
        if verdict == "merged":
            _late_merged(conn, row, sha, row["base"], row["branch"])
        elif verdict == "failed":
            _put_back(conn, row["id"], REAPED)


def deploy_spec(spec):
    """저장소 spec 의 배포 성질(`config.MERGE_REPOS[*]["deploy"]`) 또는 **None**.

    None 은 "이 저장소는 머지 뒤 배포하지 않는다" 이고 fail-closed 다 —
    `config.merge_repo` 가 모르는 키에 None 을 내는 것, `merge_queue.push_spec`
    이 push 에 같은 계약을 두는 것과 같은 근거다(눕혀서 기본값으로 밀면 오타
    하나가 남의 저장소에 배포 명령을 친다). `edge` 에는 키가 없다."""
    return (spec or {}).get("deploy") or None


def _said(out):
    """시한에 끊긴 명령이 그때까지 한 말 → 글. `TimeoutExpired` 는 `text=True` 여도 bytes 를 싣고, 한 말이 없으면 None 이다."""
    return (out.decode("utf-8", "replace") if isinstance(out, bytes) else out or "").strip()


def run_deploy(spec):
    """(rc, 출력 꼬리) — 저장소의 배포 명령을 친다. **예외를 밖으로 안 낸다.**

    **저장소 사본에서 친다**(배포 사본이 아니다): `bin/` 은 배포 대상이 아니라
    배포 사본에 아예 없다(`bin/deploy-console` 머리말). 그래서 경로를
    `spec["path"]` + `cwd` 로 조립하고 그 cwd 에서 실행한다.

    출력은 **꼬리**를 남긴다 — `deploy-console` 은 "갱신: <파일>" 을 파일마다
    찍고 실패 사유는 마지막에 온다. 머리를 남기면 갱신 목록만 보이고 정작
    무엇이 죽었는지가 잘린다(`merge_queue.push_direct` 와 같은 근거).

    **stderr 는 성공이어도 뒤에 둔다** — 앞에 두면 `갱신:` 줄이 많은 큰 배포에서
    `주의:` 경고가 꼬리 자르기에 먼저 잘려 조용히 사라진다(이슈 #708 리뷰).
    성공 줄이 그 경고로 끝나 실패처럼 읽히는 문제는 `_deploy_headline` 이 푼다.

    **시한에 걸려도 그때까지의 출력을 남긴다**(이슈 #20767) — 이슈 로그는 마지막 줄만 실으므로 두 흐름의 끝 줄을 그 줄에 함께 적는다."""
    dep = deploy_spec(spec) or {}
    cmd = list(dep.get("cmd") or ())
    if not cmd:
        return 1, "배포 명령이 비었다 — config.MERGE_REPOS 의 deploy.cmd 확인"
    cwd = os.path.join(spec["path"], dep.get("cwd") or "")
    timeout = dep.get("timeout") or DEPLOY_TIMEOUT_SEC
    argv = [os.path.join(cwd, cmd[0])] + cmd[1:]
    try:
        p = subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout,
                           **({"env": {**os.environ, **spec["env"]}} if spec.get("env") else {}))
    except subprocess.TimeoutExpired as e:
        out, err = (_said(x) for x in (e.stdout, e.stderr))
        ends = [f"{name} {x.splitlines()[-1][:n]}" for name, x, n in (("끝 줄:", out, 70), ("stderr:", err, 30)) if x]
        last = f"시간 초과({timeout}초) — {' '.join(cmd)} · {' · '.join(ends) or '출력 없음'}"
        return 124, f"{out}\n{err}"[-(599 - len(last)):].strip() + "\n" + last
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{e.__class__.__name__}: {e}"[:600]
    text = ((p.stdout or "") + (p.stderr or "")).strip() or "출력 없음"
    return p.returncode, text[-600:]


def _deploy_headline(rc, tail):
    """이슈 로그에 실을 배포 결과 한 줄(이슈 #708).

    실패면 꼬리의 마지막 줄(사유)이다. 성공이면 **`주의:` 가 아닌 마지막 줄**
    (stdout 요약 "배포 완료 — …")을 앞에 세우고 `주의:` 줄은 건수로 덧붙인다 —
    `deploy-console` 의 경고는 모두 그 접두로 시작하고 stderr 라 꼬리 끝에
    온다. 마지막 줄을 그대로 쓰면 성공이 「rc=0 · 주의: …」로 실패처럼 읽혔다
    (라이브 2026-09-24~25, 4건). 경고는 버리지 않는다 — 「배포 사본에만 있음」
    경고를 사람이 읽은 유일한 자리가 이 한 줄이었다."""
    lines = tail.splitlines() or [""]
    if rc != 0:
        return lines[-1][:150]
    warns = [ln for ln in lines if ln.startswith("주의:")]
    summary = next((ln for ln in reversed(lines) if not ln.startswith("주의:")), "")
    if not warns or not summary:
        return lines[-1][:150]
    return f"{summary[:90]} · 주의 {len(warns)}건 — {warns[-1][3:].strip()[:60]}"


def _merged_issue_refs(rows, cap=5):
    """알림 문구에 실을 이슈 번호들 — 등장 순서대로, 중복 없이 `#a·#b`.
    `cap` 을 넘으면 `외 N건` 으로 접는다(본문이 `NOTIFY_BODY_MAX` 에 잘린다)."""
    ids = list(dict.fromkeys(row["issue_id"] for row in rows))
    refs = "·".join(f"#{i}" for i in ids[:cap])
    return refs + (f" 외 {len(ids) - cap}건" if len(ids) > cap else "")


def _with_tail(prefix, tail):
    """`prefix` 뒤에 출력 꼬리를 **끝에서부터** 남는 자리만큼 붙인다 — 실패
    사유("고치기: …")는 꼬리의 끝에 온다. 고정 길이로 자르고 `_notify` 가 다시
    앞에서 자르면 정작 그 끝이 잘린다."""
    room = NOTIFY_BODY_MAX - len(prefix)
    return prefix + (tail[-room:] if room > 0 else "")


def after_merge_push(spec):
    """저장소 spec 이 머지 뒤 자동 push 를 켰나(이슈 #777) — bool.

    `push.how == "direct"` **이고** `push.after_merge` 가 참일 때만 켜진다.
    키가 없으면 안 민다(fail-closed) — `deploy_spec` 과 같은 계약이다. edge 는
    `how="batch"` 라 켜질 수 없다: EdgeSquare push 는 팀 Discord 로 나가 횟수가
    곧 소음이라 하루 세 번 배치 잡(`edge-push`)이 맡는다."""
    push = (spec or {}).get("push") or {}
    return push.get("how") == "direct" and bool(push.get("after_merge"))


def run_push(spec):
    """(rc, 출력 꼬리) — `git -C <path> push origin <base>`. **예외를 밖으로 안 낸다.**

    **봉합하지 않는다**(이슈 #477 원칙 그대로): non-fast-forward 여도 pull·
    merge·force 를 치지 않고 git 이 뱉은 말을 그대로 돌려준다. auto-sync 가
    수시로 커밋하는 저장소라, 조용한 자동 병합은 사람이 못 본 충돌 해결을
    만든다. 화면 버튼(`merge_queue.push_direct`)과 같은 명령·같은 계약이다 —
    그쪽을 부르지 않는 이유는 `merge_queue` 가 이 모듈을 import 하기 때문이다.

    `GIT_TERMINAL_PROMPT=0` 은 무인 실행이라서다 — 인증이 풀렸을 때 물어볼
    사람이 없으니 프롬프트에 매달리지 말고 곧장 실패해 알림으로 가야 한다."""
    argv = ["git", "-C", spec["path"], "push", "origin", spec["base"]]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        p = subprocess.run(argv, capture_output=True, text=True, env=env,
                           encoding="utf-8", errors="replace",
                           timeout=PUSH_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        return 124, (f"시간 초과({PUSH_TIMEOUT_SEC}초) — "
                     f"git push origin {spec['base']}")
    except (OSError, subprocess.SubprocessError) as e:
        return 1, f"{e.__class__.__name__}: {e}"[:600]
    text = ((p.stdout or "") + (p.stderr or "")).strip()
    if not text:
        text = ("출력 없음" if p.returncode == 0
                else f"rc={p.returncode} · 출력 없음")
    return p.returncode, text[-600:]


def _deploy_after_drain(conn, merged, out, lock=None, at=None):
    """이번 패스에서 머지된 저장소마다 **한 번** 배포한다(이슈 #705) → `[(저장소, spec, 행들, rc, 출력 꼬리), …]`.

    `merged` 는 `{repo: [row, ...]}` — 성공한 행만 담긴다.

    **왜 루프 뒤인가**: FIFO 로 여러 건을 소진하는 도중 매 건 배포하면 상주
    서비스 재기동이 그 수만큼 난다(claude-home 은 2026-09-20 하루에만 커밋
    46건). 보고 있는 화면이 끊기는 비용을 사용자가 수용한 것은 "머지마다 한
    번"까지지 "커밋마다 여러 번"이 아니다.

    **왜 배포 락 안인가**(이쪽이 더 중요하다): `deploy-console` 은 배포 사본의 `*.py`
    를 **파일 단위 `cp`** 로 덮으므로 `merge_worker.py` 는 새것인데
    `tracker.py` 는 옛것인 창이 열린다. 그 창에 timer(`--tick`)나 등록
    발사(`--drain`)가 새 워커를 띄우면 **두 버전이 섞인 워커**가 돈다. 락이 하나였을
    때는 그 락을 쥔 채 배포하는 것으로 새 워커가 `acquire_lock()` 에서 나갔다. 락이
    저장소마다가 된 뒤로(이슈 #1538) 저장소 락은 그 창을 못 닫는다 — claude 배포 도중
    edge 워커가 뜬다. 그래서 배포는 **배포 락**(`LOCK_DIR/merge-deploy.lock`)을
    `LOCK_EX` 로 쥔 채 친다(최대 `DEPLOY_LOCK_WAIT_SEC` 기다리고, 못 잡으면 배포
    실패 갈래로 알리고 배포하지 않는다):
    - 워커 진입점(`main` 의 `--drain`·`--tick`)은 DB 를 열기 전에 `LOCK_SH | LOCK_NB` 를 잡아
      보고 **곧바로 놓는다** — 못 잡으면 배포 중이라 아무것도 안 하고 나간다(timer·다음
      발사가 집는다). drain 내내 쥐지 않는 이유: 쥐면 claude 배포가 한 시간짜리 edge
      drain 을 기다린다.
    - 이미 도는 다른 저장소 워커는 모듈을 다 실었지만 함수 안의 지연 import 가 새 파일을
      실을 수 있다. 그래서 배포가 끝나면 세대 표식(`merge-deploy.stamp`)을 올리고,
      `drain` 은 다음 행을 집기 전마다 표식·배포 락을 본다 — 바뀌었으면 패스를 접고
      (`redeployed`) 락을 놓은 뒤 제 저장소 워커를 새로 띄운다. 워커 진입점은 지연
      import 하는 모듈을 미리 싣는다(`_preload`).
    표식은 배포 rc 와 무관하게 올린다 — 헬스체크 실패는 `cp` **뒤**라 파일이 이미 바뀌었다.
    헛 올림의 값은 패스 한 번 접고 다시 뜨는 것뿐이다. 사람이 손으로 친 `bin/deploy-console`
    도 같은 락을 EX 로 잡고 세대 표식을 올린다(이슈 #20167). 이 함수가 쥔 채 부른 실행은 스크립트가 「락을 쥔
    프로세스가 내 조상이다」(`/proc/<pid>/fdinfo`)로 알아보고 잡지 않는다 — 그래서 **배포 명령을 이 프로세스의 자손으로
    부르는 꼴을 바꾸지 마라**(분리 유닛·원격 실행으로 옮기면 스크립트가 제 부모의 락을 600초 기다리다 시한에 걸린다).
    손 배포가 락을 `DEPLOY_LOCK_WAIT_SEC` 넘게 쥐면 이쪽 배포는 위의 「못 잡았다」 실패 갈래로 알린다.

    **배포 실패는 머지 실패가 아니다**(사용자 결정 2026-09-21): 머지는 이미
    끝난 사실이라 `_set_halt` 를 걸면 **배포 사유로 머지 큐가 선다**. 특히
    `deploy-console` 의 유닛 드리프트 게이트는 새 유닛 템플릿(`systemd/*.in`)이 들어온
    머지마다 정상적으로 실패하는 물건이라(그게 그 게이트의 목적이다), 그걸
    정지 사유로 쓰면 큐가 자기 기능 추가 때마다 선다. 알림 한 건과 이슈 로그
    한 줄로 끝낸다.

    알림 종류는 실패일 때 **`blocked`(요구)** 다 — `merge` 는 2026-09-13 부터
    통지 묶음이라 배지 밖으로 빠진다(`notify.NOTICE_KINDS`). 사람이 손으로
    `bin/deploy-console` 을 쳐야 풀리는 상태를 읽히지 않는 서랍에 넣으면 이
    판이 없애려던 #703 의 모양이 그대로 돌아온다. 성공은 알리지 않는다 —
    머지 알림이 이미 갔고, 정상 경로마다 폰을 울리면 배지가 버려진다.

    **집이 작업자면 여기서 배포하지 않는다**(이슈 #20676). 배포 원본도 상주 사본도 관제소 PC 의 것이라, 착지와 함께 적어 둔 할 일을 이제 해도 된다고
    적고 찌른다. 관제소의 따로 도는 유닛이 제 체크아웃을 거기까지 당긴 뒤 이 함수를 부른다(`mergehome._ship`).
    그쪽은 체크아웃을 옮기기 앞에 이미 쥔 배포 락을 `lock` 으로 준다. 첫 배포가 쓰고 놓으며, 다음 저장소는 새로 쥔다.
    배포를 했으면 결과가 무엇이든 끝에 작업자의 워커를 깨운다(`mergehome.wake_after_deploy`).

    `at` 은 기준 브랜치의 끝이 아닌 커밋을 놓을 저장소다(`{저장소: 그 커밋을 꺼낸 클론의 명세}`, `deployhold.pass_end`). 거기서 같은 명령을 친다.
    락을 기다리는 사이 더 새것이 배포됐으면(손 배포) 치지 않고 돌려주는 목록에도 안 넣는다 — 행이 멈춤 칸에 남아 다음 패스가 다시 본다.

    관제소 배포가 되돌려졌으면(`DEPLOY_ROLLED_BACK`) 로그와 알림이 그렇게 말한다. 콘솔은 앞 배포로 떠 있고, 손으로 다시 배포할
    일이 아니라 수리 이슈(`_fix_after_deploy`)가 맡는다."""
    done, ran = [], False
    for repo, rows in merged.items():
        spec = config.merge_repo(repo, fresh=True)
        if not deploy_spec(spec) or not rows:
            continue
        if owner.worker():
            mergehome.ready(conn, repo, [r["id"] for r in rows], "deploy")
            out.setdefault("deploy", {})[repo] = {"asked": mergehome.HUB_WORD}
            continue
        src = (at or {}).get(repo) or spec
        sha = src.get("at", "")
        held, lock = lock or _wait_deploy_lock(fcntl.LOCK_EX, DEPLOY_LOCK_WAIT_SEC), None       # 받은 락은 한 번 쓰고 놓는다
        if held is None:
            rc, tail = 1, (f"배포 락({DEPLOY_LOCK_NAME})을 {DEPLOY_LOCK_WAIT_SEC}초 안에 못 잡았다 — "
                           "배포하지 않았다")
        elif sha and deployhold.newer(spec, sha):
            held.close()
            deployhold.drop(src)
            out.setdefault("deploy", {}).setdefault(repo, {})["skipped"] = f"그 사이 {sha[:9]} 보다 새것이 배포됐다"
            continue
        else:
            held, ran = tell_deploy(held, src["path"]), True
            try:
                rc, tail = run_deploy(src)
                _touch_deploy_stamp()
            finally:
                held.close()
        if sha:
            deployhold.drop(src)
            spec, tail = {**spec, "at": sha}, tail.replace(src["path"], spec["path"])       # 「고치기:」 줄이 지운 자리를 가리키지 않게
        out.setdefault("deploy", {})[repo] = {"rc": rc, "tail": tail[-200:], **({"at": sha} if sha else {})}
        done.append((repo, spec, rows, rc, tail))
        back = rc == DEPLOY_ROLLED_BACK and repo == mainfix.REPO_KEY
        head = "[배포]" if rc == 0 else "[배포 되돌림]" if back else "[배포 실패]"
        # **머지된 행 전부의 이슈에 적는다** — #703 의 발견 경로가 그물이
        # 아니라 사용자 질문이었다. 이슈 소유자가 자기 이슈에서 "내 머지가
        # 라이브에 올라갔나" 를 읽을 수 있어야 그물이다.
        last = _deploy_headline(rc, tail) + (f" · {sha[:9]} 까지, 그 뒤의 머지는 전체 시험을 기다린다" if sha else "")
        for row in rows:
            _log(conn, row["issue_id"], f"{head} {repo} — rc={rc} · {last}")
        if rc == 0:
            continue
        if back:
            _notify(rows[-1], "배포 되돌림",
                    _with_tail(f"{repo} 머지 {len(rows)}건({_merged_issue_refs(rows)})은 됐지만 새 콘솔이 안 떠 직전 배포로 "
                               f"되돌렸다 — 콘솔은 앞 배포로 떠 있고 수리 이슈를 연다 · ", tail),
                    kind="blocked", about="", gist=f"{repo} 새 콘솔이 안 떠 직전 배포로 되돌렸다")
            continue
        # 실패 지점이 둘이고 남은 상태가 다르다 — 문구가 그 둘을 갈라야
        # 사람이 무엇을 할지 안다. 드리프트 게이트는 `cp` **앞**에서 죽어
        # 상주 사본이 낡았지만 일관적이고, 헬스체크는 `cp`·재시작 **뒤**에서
        # 죽어 콘솔이 이미 새 코드로 재기동된 상태다.
        #
        # **알림은 한 건이되 그 패스의 머지를 전부 이름으로 든다**(이슈 #708):
        # 사람이 칠 명령이 하나라 행마다 알리면 배지가 같은 일로 N개 쌓인다.
        # 배지는 마지막 행에 붙지만 문구가 어느 머지들의 일인지 말한다.
        _notify(rows[-1], "배포 실패",
                _with_tail(f"{repo} 머지 {len(rows)}건({_merged_issue_refs(rows)})"
                           f"은 됐지만 상주 사본 반영이 rc={rc} 로 실패했다 — "
                           f"큐는 안 세웠다. 직접{'(재지 않은 머지까지 나간다)' if sha else ''}: bin/deploy-console · ", tail),
                kind="blocked", about="", gist=f"{repo} 머지는 됐지만 배포 반영이 실패했다")
    if ran:                                             # 배포 락을 다 놓은 뒤다 — 다음 저장소의 배포 앞에 깨우면 워커가 도로 나간다
        mergehome.wake_after_deploy()
    return done


def _fix_after_deploy(conn, deployed, out):
    """관제소 배포가 되돌려졌으면 수리 이슈를 하나 열고, 지났으면 그 칸을 비운다(`mainfix`, 이슈 #20121 설계서 7절).

    `deployed` 는 `_deploy_after_drain` 이 돌려준 것이다. 배포 락 밖이고 push·머지 뒤 작업 **다음**이다 — 관제소 명령을 부르는 일이라
    몇 분까지 걸릴 수 있다. 저장소 락 안이라 다음 패스의 배포가 앞지르지 않는다.

    「변경 없음」으로 끝난 배포도 지난 것이다: 되돌린 자리에는 미완 표식이 남아, 누가 끝까지 지난 뒤에야 그 길로 끝난다. 0 도 5 도 아닌
    종료코드는 고장이 풀렸는지 말하지 않으므로 칸을 그대로 둔다.

    예외를 밖으로 안 낸다 — 수리 이슈를 못 여닫아도 머지 보고는 그대로다. 여는 쪽이 졌으면 사람을 부른다: 이슈를 연다는 알림은 이미 갔다."""
    for repo, spec, rows, rc, tail in deployed:
        if repo != mainfix.REPO_KEY or rc not in (0, DEPLOY_ROLLED_BACK):
            continue
        try:
            sha = spec.get("at") or _git(spec["path"], "rev-parse", "HEAD")[1].strip()
            state = os.path.expanduser(mainfix.DEFAULT_STATE)
            if rc == 0:
                issue = mainfix.settle("deploy", f"콘솔 배포가 지났다 — {sha[:12]}", state_path=state)
                got = {"issue": issue, "did": "settled"} if issue else None
            else:
                ids = list(dict.fromkeys(row["issue_id"] for row in rows))
                got = mainfix.open_fix("deploy", "배포한 콘솔이 안 떠서 되돌렸다", _rollback_body(conn, rows, sha, tail), (), sha,
                                       state_path=state, blamed=ids if len(ids) == 1 else ())  # 여럿이면 누구 탓인지 모른다
        except Exception as e:  # noqa: BLE001
            out["deploy_fix_error"] = why = f"{e.__class__.__name__}: {e}"[:200]
            if rc == DEPLOY_ROLLED_BACK:
                _notify(rows[-1], "배포 수리 이슈 실패",
                        f"{repo} 배포를 되돌렸는데 수리 이슈를 열다가 졌다 — 수리 세션이 안 떴을 수 있다 · {why}", kind="blocked",
                        about="", gist=f"{repo} 배포를 되돌렸지만 수리 이슈를 못 열었다")
            continue
        if got:
            out["deploy"][repo]["fix"] = got


def _rollback_body(conn, rows, sha, tail):
    """되돌린 배포의 수리 이슈 본문."""
    shas = [((tracker.merge_req(conn, row["id"]) or {}).get("detail") or "").partition(" ")[0] or "?" for row in rows]
    merges = [f"- `{s}` #{row['issue_id']} 브랜치 `{row['branch']}`" for s, row in zip(shas, rows)]
    mark = deploymark.read()
    up = [f"떠 있는 배포는 `{mark['sha'][:12]}` 다. 까닭이 위 머지에 없으면 그 뒤에 들어온 것을 본다: "
          f"`git log --first-parent --oneline {mark['sha'][:12]}..{sha[:12]}`", ""] if mark else []
    return "\n".join([
        f"main {sha[:12]} 을 배포했는데 새 콘솔이 확인을 못 지나 직전 배포로 되돌렸다. 콘솔은 앞 배포로 떠 있다. 고칠 때까지 머지마다 "
        "배포를 다시 해 보고, 안 뜨면 또 되돌린다.", "",
        "## 진 확인", "", *(f"    {ln}" for ln in tail.splitlines()[-8:]), "",
        "## 이 패스의 머지", "", *merges, "", *up,
        "## 할 일", "",
        "까닭을 찾아 고치거나, 그 머지를 되돌리는 커밋을 만들어 머지 큐에 올린다. 머지되면 배포가 저절로 다시 돈다. 안 뜬 사본은 다음 배포 "
        "전까지 `<배포 자리>.bad` 에 있고, 콘솔이 남긴 말은 `journalctl --user -u console` 에 있다. 저장소 밖이 까닭일 수도 있다(개인 "
        "플러그인, 사이트 설정, 이 컴퓨터의 상태). DB 는 되돌리지 않았다.", "", mainfix.revert_note()])


UNPUSHED = "merge.unpushed."     # `setting` 의 열쇠 머리. 뒤는 머지 요청, 값은 `{"repo", "home"}` — `home` 에서 착지했고 아직 밀어 보지 않았다
                                 # (안 민다고 이슈에 적었으면 `"told"` 에 그 까닭)


def unpushed(conn, repo):
    """착지했는데 밀어 보지 않은 요청들 → `[(요청 행, 착지한 PC)]`. 작업자가 머지됨을 적는 그 트랜잭션에 적고(`_owes`) 밀어 본 뒤 지운다. 그 PC 가 아직
    집이면 그 집의 다음 패스가 민다(`_push_after_drain`). 집이 옮겨졌으면 새 집의 몫이다."""
    out = []
    for key, value in conn.execute("SELECT key, value FROM setting WHERE key LIKE ? ORDER BY key", (UNPUSHED + "%",)).fetchall():
        job = json.loads(value)
        if job["repo"] == repo and (row := tracker.merge_req(conn, int(key[len(UNPUSHED):]))):
            out.append((row, job["home"]))
    return out


def _drop_unpushable(conn, repo):
    """아무도 밀 일이 없는 `unpushed` 행을 지운다 — 요청 행이 없거나 그 저장소가 이제 머지 뒤에 안 민다. 남기면 5분 점검이 워커를 끝없이 깨운다.
    명세를 못 읽은 것(None)은 안 미는지 모르는 것이라 남긴다."""
    mine = [key for key, value in conn.execute("SELECT key, value FROM setting WHERE key LIKE ?", (UNPUSHED + "%",)).fetchall()
            if json.loads(value)["repo"] == repo]
    if not mine:
        return
    spec = config.merge_repo(repo, fresh=True)
    off = spec is not None and not after_merge_push(spec)
    gone = [(key,) for key in mine if off or tracker.merge_req(conn, int(key[len(UNPUSHED):])) is None]
    if gone:
        conn.executemany("DELETE FROM setting WHERE key=?", gone)
        conn.commit()


def _say_unpushed(conn, repo, base, row, why, at=""):
    """안 민다고 이슈에 적는다 → 적었거나 이미 적었나. 같은 까닭은 한 번이다 — 패스가 거듭 돌아도, 까닭 속의 수(허가의 나이)가 달라져도."""
    key, said, job = f"{UNPUSHED}{row['id']}", re.sub(r"[0-9]+", "", why), None
    with contextlib.suppress(sqlite3.Error):
        got = conn.execute("SELECT value FROM setting WHERE key=?", (key,)).fetchone()
        job = got and json.loads(got[0])
    if job and job.get("told") == said:
        return True
    if not _log(conn, row["issue_id"], f"[push 안 함] {repo} → origin/{base} — {why}{at}"):
        return False
    if job:
        with contextlib.suppress(sqlite3.Error):
            conn.execute("UPDATE setting SET value=? WHERE key=?", (json.dumps({**job, "told": said}, ensure_ascii=False), key))
            conn.commit()
    return True


def unpushed_lanes(conn):
    """집에 할 일이 남은 저장소들 — 밀 것이 있거나(착지한 PC 가 아직 집인 것만), 집을 넘겨받고 첫 일(`_take_over`)을 안 끝냈다. 대기하는 요청이 없어도 5분 점검이
    그 집의 워커를 깨우게. 다른 PC 를 안 쓰면 안 묻는다."""
    if not any(spec.get("home") for spec in config.MERGE_REPOS.values()) and not mergehome._others():
        return []
    return sorted(r[0] for r in conn.execute(
        "SELECT r.key FROM setting s JOIN repo r ON r.key=json_extract(s.value, '$.repo') AND COALESCE(r.home, '')=json_extract(s.value, '$.home') "
        "WHERE s.key LIKE ? UNION SELECT r.key FROM setting s JOIN repo r ON s.key=?||r.key", (UNPUSHED + "%", TAKEN)))


# ── 넘겨받은 집 ── 끊긴 PC 에서 집을 넘겨받은(`repohome.adopt`) 집의 첫 패스

TAKEN = "repo.home_taken."       # `setting` 의 열쇠 머리. 뒤는 저장소, 값은 `{"from": [옛 집, 거기가 첫 일을 못 끝내고 물려준 앞 집…], "to", "at": 옮긴 때(초),
                                 # "base": 물려받은 끝}` 과 못 끝낸 까닭 `"why"`.
                                 # 집을 바꾸는 트랜잭션이 적고, 새 집이 원격과 견준 뒤 지운다. 있는 동안 새 집은 아무것도 안 올린다
FOUND = "repo.home_found."       # 그때 본 것 `{"from", "to", "at", "apart": [원격에 없는 수, 여기 없는 수] | null, "lost": [요청 번호]}`. 관제소의 5분 점검이 알리고 지운다
LOST_DAYS = 3                    # 옛 집의 마지막 착지에서 이만큼 앞까지의 착지를 본다


def landed_by(conn, repo, pc):
    """작업자 `pc` 가 집일 때 착지한 요청들 — 마지막 착지의 `LOST_DAYS` 앞까지. 옮긴 때나 끊긴 때에서 안 센다: 끊긴 지 며칠 뒤에 옮겨도 끊기기 바로 앞의 착지를 본다."""
    where, args = tracker._merge_repo_where(repo)
    have = f"FROM merge_request m JOIN work w ON w.id=m.work_id WHERE m.state='merged' AND json_extract(w.payload, '$.home')=?{where}"
    if not (last := conn.execute(f"SELECT MAX(w.created) {have}", (pc, *args)).fetchone()[0]):
        return []
    since = (dt.datetime.fromisoformat(last) - dt.timedelta(days=LOST_DAYS)).isoformat(timespec="seconds")
    return conn.execute(f"SELECT m.* {have} AND w.created>=? ORDER BY m.id", (pc, *args, since)).fetchall()


def _gone(path, row, refs):
    """착지한 요청이 `refs` 에 없나. 브랜치를 다시 등록해 들어간 것(`head_sha` 가 든 것)은 잃은 것이 아니다."""
    return not (_is_in(path, row, refs) or row["head_sha"] and _is_in(path, {**row, "detail": ""}, refs))


def _tell_alone(conn):
    """알릴 5분 점검이 안 도는 관제소(`pcmove.tend`)에서 여기서 알린다. 못 알려도 머지는 간다 — 남은 것은 다음 패스가 알린다."""
    import repohome
    try:
        repohome.tell_found(conn)
    except Exception as e:  # noqa: BLE001
        conn.rollback()
        print(f"[집] 넘겨받은 것을 못 알렸다: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


def _take_over(conn, repo):
    """넘겨받은 집이 무엇보다 먼저 하는 것 → 아직 머지를 돌리면 안 되는 까닭, 다 했거나 넘겨받은 집이 아니면 빈 글.

    원격을 받아 견준다. 옛 집이 밀고 관제소가 못 받은 착지는 거기에만 있어, 견주기 앞에 재면 「안 들었다」가 되어 두 번 들어간다. 원격이 앞서 있으면 거기까지 당기고,
    갈라졌으면 합치지 않고 사람에게 넘긴다. 옛 집에서 착지했는데 어디에도 없는 요청과, 옛 집이 못 민 착지도 여기서 가른다. 저장소의 잠금을 쥔 자리에서만 부른다.
    몇 번을 불러도 같다: 표시는 다 한 뒤에 한 트랜잭션으로 지운다. 견주는 사이에 집이 또 옮겨졌으면 아무것도 안 적는다 — 그 표시는 다음 새 집의 것이다."""
    alone = mergehome._alone(config.MERGE_REPOS.get(repo))
    if alone and not errand.used():                    # 끊긴 PC 를 등록에서 지운 뒤에도 표시는 남는다
        return ""
    rows = dict(conn.execute("SELECT key, value FROM setting WHERE key IN (?, ?)", (TAKEN + repo, FOUND + repo)).fetchall())
    if not (got := rows.get(TAKEN + repo)):
        if alone and FOUND + repo in rows:
            _tell_alone(conn)
        return ""
    job = json.loads(got)
    why, seen = _look_over(conn, repo, job)
    me = owner.pc_name()
    mine = "WHERE key=? AND value=? AND EXISTS (SELECT 1 FROM repo WHERE key=? AND COALESCE(home, '')=?)"
    mark = (TAKEN + repo, got, repo, me)
    if why:
        why = f"{' · '.join(job['from'])} 에서 집을 넘겨받았는데 {why}"
        if job.get("why") != why:
            conn.execute(f"UPDATE setting SET value=? {mine}", (json.dumps({**job, "why": why}, ensure_ascii=False), *mark))
            conn.commit()
        return why
    apart, lost, push, drop = seen
    if not conn.execute(f"DELETE FROM setting {mine}", mark).rowcount:
        conn.rollback()
        return "원격과 견주는 사이에 집이나 넘겨받은 표시가 바뀌었다"
    conn.executemany("DELETE FROM setting WHERE key=?", [(f"{UNPUSHED}{i}",) for i in drop])
    conn.executemany("UPDATE setting SET value=? WHERE key=?", [(json.dumps({"repo": repo, "home": me}, ensure_ascii=False), f"{UNPUSHED}{i}") for i in push])
    if apart or lost:
        conn.execute(tracker._SETTING_PUT, (FOUND + repo, json.dumps({k: job[k] for k in ("from", "to", "at")} | {"apart": apart, "lost": lost}, ensure_ascii=False),
                                            tracker._now()))
    conn.commit()
    if alone:
        _tell_alone(conn)
    return ""


def _hub_owes(conn, repo):
    """관제소 PC 가 끊긴 집에서 넘겨받아 아직 안 민 착지가 있나. 다른 PC 를 쓴 적이 없으면 안 묻는다."""
    return (errand.used() or not mergehome._alone(config.MERGE_REPOS.get(repo))) and conn.execute(
        "SELECT 1 FROM setting WHERE key LIKE ? AND json_extract(value, '$.repo')=? AND json_extract(value, '$.home')='' LIMIT 1", (UNPUSHED + "%", repo)).fetchone() is not None


def _look_over(conn, repo, job):
    """→ `(못 견준 까닭, (갈라진 수, 잃은 요청들, 여기서 밀 요청들, 밀 것이 없어진 요청들))`."""
    spec = config.merge_repo(repo)
    if spec is None:
        return "등록 저장소가 막혔다", None
    path, base = spec["path"], spec["base"]
    here, there = f"refs/heads/{base}", f"refs/remotes/origin/{base}"
    if "origin" in _git(path, "remote")[1].split():
        rc, out, err = _git(path, "fetch", "-q", "origin")
        if rc:
            return f"원격을 못 받아 견주지 못했다({((err or out).splitlines() or [f'rc={rc}'])[0][:120]})", None
    refs, apart = [here], None
    if _git(path, "rev-parse", "--verify", "--quiet", there + "^{commit}")[0] == 0:
        refs.append(there)
        rc, out, _e = _git(path, "rev-list", "--left-right", "--count", f"{here}...{there}")
        if rc:
            return f"원격과 못 견줬다(rc={rc})", None
        ahead, behind = map(int, out.split())
        if behind and ahead:
            apart = [ahead, behind]
        elif behind and (why := _catch_up(conn, path, base, there)):
            return why, None
    lost = {row["id"] for pc in job["from"] for row in landed_by(conn, repo, pc) if _gone(path, row, refs)}
    push, drop = [], []
    for row, home in unpushed(conn, repo):
        if home == owner.pc_name():
            continue
        if _is_in(path, row, [here]):
            push.append(row["id"])
            continue
        drop.append(row["id"])
        if _gone(path, row, refs):
            lost.add(row["id"])
    return "", (apart, sorted(lost), push, drop)


def _catch_up(conn, path, base, there):
    """원격이 앞서 있는 기준 브랜치를 거기까지 당긴다 → 못 당긴 까닭."""
    import gather
    import pccode
    if why := shut(conn):
        return why
    with pccode.no_deploy() as free:
        try:
            return gather.follow_base(path, base, _git(path, "rev-parse", there)[1]) if free else "배포가 도는 중이라 기준 브랜치를 못 당겼다"
        except farside.Trouble as e:
            return f"기준 브랜치를 못 당겼다({e.why})"


def _is_in(path, row, refs):
    """착지한 요청의 커밋이 `refs` 의 어느 하나에 들었나. 이 저장소에 없는 커밋은 안 든 것이다 — 기준 브랜치의 이력은 다 있다. git 이 답을 못 하면 던진다."""
    sha = ((row["detail"] or "").split() or [""])[0]
    if not re.fullmatch(r"[0-9a-f]{7,64}", sha) and not (sha := row["head_sha"] or ""):
        return True                                    # 무엇을 볼지 모르는 것을 잃었다고 안 한다
    rc, out, err = _git(path, "rev-parse", f"--disambiguate={sha}")
    if rc:
        raise RuntimeError(f"커밋을 못 찾아 봤다: {err[:120]}")
    for one in out.split():
        for ref in refs:
            rc = _git(path, "merge-base", "--is-ancestor", one, ref)[0]
            if rc == 0:
                return True
            if rc == 124:
                raise RuntimeError("git 이 제때 답하지 않았다")
    return False


def _push_after_drain(conn, merged, out, repo=None):
    """이번 패스에서 머지된 저장소마다 **한 번** origin 으로 push 한다(이슈 #777).

    `merged` 는 `_deploy_after_drain` 과 같은 `{repo: [row, ...]}` 다. 켜는 것은
    저장소 spec 의 `push.after_merge` 다(`after_merge_push`) — 사용자 결정
    2026-09-28: 관제소 작업은 완료되면 지연 없이 적용되길 바란다. 그전엔 머지가
    로컬 main 에만 쌓여 원격이 이틀 넘게 44커밋 뒤처져 있었다(push 길이 화면
    버튼과 `/sync` 뿐이었다).

    **배포 뒤에 친다** — 상주 사본 반영이 먼저다. 끊긴 원격에 최대
    `PUSH_TIMEOUT_SEC` 매달려도 배포를 늦추지 않는다. 배포가 실패해도 push 는
    친다: 머지는 이미 끝난 사실이고, 원격에 올리는 것과 상주 사본 반영은 별개다.
    **락 안인 것**은 drain 의 나머지와 같다 — 두 워커가 같은 체크아웃에서 동시에
    밀지 않는다.

    **push 실패는 머지 실패가 아니다** — 배포와 같은 근거로 큐를 안 세우고
    `blocked` 알림 한 건과 머지된 모든 이슈의 로그 한 줄로 끝낸다. 밀린 커밋은
    다음 머지의 push 가 함께 올리거나 사람이 `/merge` 의 push 버튼으로 올린다.
    성공은 알리지 않는다(머지 알림이 이미 갔다).

    작업자에서는 저장소마다 밀기 바로 앞에 `shut` 을 묻는다. 막히면 안 밀고 로그만 남긴다(DB 도 끊겼으면 이 PC 에 적어 두고 다음 패스가 옮긴다).
    못 민 것은 `unpushed` 에 남아, 여기가 그대로 집이면 다음 패스가 민다. 아무도 밀 일이 없어진 것은 그 패스가 지운다(`_drop_unpushable`). `repo` 는 관제소 PC 에서 그것을 함께 볼 저장소다 — 끊긴 집이 못 민 것을
    넘겨받았을 수 있다."""
    watch = _WATCH.get()
    lane = watch.repo if watch is not None else repo
    if lane:
        have = {row["id"] for row in merged.get(lane, ())}
        with contextlib.suppress(sqlite3.Error):       # 끊겼으면 아래의 `shut` 이 말한다
            _drop_unpushable(conn, lane)
            late = [row for row, home in unpushed(conn, lane) if home == owner.pc_name() and row["id"] not in have]
            if late:
                merged = {**merged, lane: [*late, *merged.get(lane, ())]}
    for repo, rows in merged.items():
        spec = config.merge_repo(repo, fresh=True)
        if not after_merge_push(spec) or not rows:
            continue
        if why := shut(conn):                          # 옛 집이 밀면 새 집의 push 와 갈라진다
            out.setdefault("push", {})[repo] = {"skipped": why}
            told = [_say_unpushed(conn, repo, spec["base"], row, why) for row in rows]
            if not all(told):
                _left_put(repo, "push", {str(row["id"]): {"why": why, "at": tracker._now()} for row, ok in zip(rows, told) if not ok})
            continue
        rc, tail = run_push(spec)
        out.setdefault("push", {})[repo] = {"rc": rc, "tail": tail[-200:]}
        head = "[push]" if rc == 0 else "[push 실패]"
        last = (tail.splitlines() or [""])[-1][:150]
        for row in rows:
            _log(conn, row["issue_id"],
                 f"{head} {repo} → origin/{spec['base']} — rc={rc} · {last}")
        if lane:                                       # 진 push 도 지운다 — 아래에서 알리고, 되풀이하지 않는다
            with contextlib.suppress(sqlite3.Error):
                conn.executemany("DELETE FROM setting WHERE key=?", [(f"{UNPUSHED}{row['id']}",) for row in rows])
                conn.commit()
        if rc == 0:
            continue
        # 알림 한 건 · 머지 전부를 이름으로 — `_deploy_after_drain` 과 같은 근거.
        _notify(rows[-1], "push 실패",
                _with_tail(f"{repo} 머지 {len(rows)}건({_merged_issue_refs(rows)})"
                           f"은 됐지만 origin 으로의 push 가 rc={rc} 로 실패했다 — "
                           f"큐는 안 세웠고 pull·merge·force 는 치지 않았다. "
                           f"직접: /merge 의 push · ", tail),
                kind="blocked", about="", gist=f"{repo} 머지는 됐지만 origin 으로 push 가 실패했다")


def _hooks_after_drain(conn, merged, out):
    """이번 패스에서 머지된 저장소마다 **한 번** 선언의 머지 뒤 작업(`[[on.merge]]`)을 돈다(이슈 #1155).

    `merged` 는 `{repo: [row, ...]}` 이되 배포·push 와 달리 깃발로 거르지 않은 전부다. 돌릴 행 고르기와
    실행·이력·알림은 `batch.run_merge_hooks` 가 한다(배치 표를 아는 쪽이다). 돌려준 줄이 있으면
    `out["hooks"][repo]` 에 담는다.

    **배포·push 뒤이고 락 안이다**(하위 설계 3 의 8.2) — 상주 사본과 원격이 먼저 머지를 받고, 훅은 그 결과를
    본다. 그래서 `lock = true` 작업도 락을 다시 잡지 않는다: 이 프로세스가 이미 쥐고 있어 잡으려 하면 늘
    못 잡는다(`batch.run_merge_hooks` 가 `command` 를 분리 실행이 아니라 이 프로세스 안에서 도는 이유).
    락 안에서 도는 동안 그 저장소의 다음 머지는 기다린다. 그래서 오래 걸리는 작업은 선언에 `detach = true` 를
    적는다(이슈 #2380) — 여기서는 대기만 서고, `drain` 이 락을 놓은 뒤 `_fire_detached_hooks` 가 분리 유닛으로
    띄운다(그 실행은 이 저장소 머지와 겹쳐 돈다 — 같은 작업끼리만 겹치지 않는다).

    **훅 실패는 머지 실패가 아니다**(8.3) — 배포·push 와 같은 근거로 큐를 안 세운다. 저장소 하나의 예상 못 한
    예외는 그 저장소에서 접는다 — 뒤 저장소의 훅을 건너뛰지 않게. 접은 예외는 `out["hook_error"]` 와 그 저장소에
    머지된 이슈마다 로그 한 줄(`[머지 훅 실패]`)로 남긴다(`_push_after_drain` 의 실패 로그와 같은 자리)."""
    import batch  # 지연 import — 워커는 배치 골격을 평소 모른다
    errors = []
    for repo, rows in merged.items():
        if not rows:
            continue
        try:
            lines = batch.run_merge_hooks(conn, repo, rows)
        except Exception as e:  # noqa: BLE001 — 한 저장소의 사고가 다른 저장소의 훅을 막으면 안 된다
            why = _crash_summary(e)[:200]
            errors.append(f"{repo}: {why}")
            for iid in dict.fromkeys(r["issue_id"] for r in rows):
                _log(conn, iid, f"[머지 훅 실패] {repo} — 머지 뒤 작업이 예외로 끝났다 · {why}")
            continue
        if lines:
            out.setdefault("hooks", {})[repo] = lines
    if errors:
        out["hook_error"] = " · ".join(errors)[:400]


def drain(limit=50, repo=None):
    """그 저장소(`repo`)의 approved 를 FIFO 로 소진한다. limit 은 폭주 방지 상한이다.

    **줄은 저장소마다다**(이슈 #1538) — 그 저장소 락(`acquire_lock(repo)`)을 쥐고 그 저장소 행만 집는다. 다른
    저장소 행은 그 저장소 워커 몫이라 절대 안 집는다. 예전엔 락 하나·줄 하나가 저장소를 가로질러 FIFO 로 돌아
    claude-home 요청이 EdgeSquare 게이트 여섯 개(건당 15~26분) 뒤에서 1.5시간을 기다렸다(2026-11-06). 한 저장소
    안은 그대로다 — FIFO, 한 번에 한 워커.

    `repo` 없이 부르는 것은 **옛 꼴·손 실행 경로**다(`merge_worker.py --drain` 에 `--repo` 가 없을 때): 일이 있는
    저장소(`tracker.merge_req_lanes`)마다 차례로 이 함수를 그 저장소로 부르고 `{저장소: 결과}` 를 돌려준다(각각 제
    락 아래). 자동 경로(발사·`--tick`)는 늘 저장소를 준다.

    락을 못 잡으면 **아무것도 안 하고** 즉시 나간다 — 그 저장소 워커가 이미 돈다는
    뜻이고, 둘이 같은 메인 체크아웃의 git 을 만지면 서로를 깨뜨린다. 저장소의 집이 이 PC 가 아니어도 그렇다(이슈 #20676,
    `mergehome.not_here` — 락을 쥔 뒤에 본다). `--tick` 의 그 자리 drain 과 손 실행도 여기서 막힌다.

    **정지는 저장소별이다**(이슈 #170) — 그 저장소가 정지 중이면 **상태를 안 건드린 채** 건너뛴다. 줄이
    저장소마다가 된 뒤로 한 패스는 한 저장소라, claude-home 게이트 red 가 EdgeSquare 머지를 얼릴 길은 아예 없다
    (`halt_key` 참조).

    **배포가 끼면 패스를 접는다**(이슈 #1538) — 다음 행을 집기 전마다 배포 락·세대 표식을 본다
    (`_deploy_moved`). 다른 저장소 워커가 배포를 치는 중이거나 마쳤으면 남은 행은 새 코드 워커가 밀어야 한다:
    `out["redeployed"]` 에 못 집은 행 번호를 적고, 락을 놓은 뒤 제 저장소 워커를 새로 띄운다(`_respawn`).

    그리고 **이 함수는 예외를 밖으로 내지 않는다** — 항목 하나가 예상 못 한
    예외를 내도 그 행만 `failed` 로 내리고 계속한다."""
    if repo is None:
        return _drain_lanes(limit)
    if not valid_repo_key(repo):
        return {"merged": 0, "failed": 0, "held": 0, "stopped": False,
                "skipped": f"저장소 키가 아니다: {repo!r}"}
    lock = acquire_lock(repo)
    if lock is None:
        return {"merged": 0, "failed": 0, "held": 0, "stopped": False,
                "skipped": "다른 워커가 돌고 있다"}
    out = {"merged": 0, "failed": 0, "held": 0, "raced": 0, "stopped": False}
    calls, blocked = set(), {}                         # 집어 본 줄의 부름들, 잴 수 없는 저장소
    later, left = [], ""                               # left 는 더 집지 않고 나간 까닭(`shut`)
    token, watch = _FAR_LATER.set(later), _watching(repo)
    watching = _WATCH.set(watch)
    try:
        conn = tracker.connect()
        try:
            if why := mergehome.not_here(repo, conn):
                return {**out, "skipped": why}
            if why := _take_over(conn, repo):          # 견주기 앞에 재면 원격에만 있는 착지를 「없다」로 읽는다
                return {**out, "skipped": why}
            # 죽은 워커가 남긴 `merge_local` 을 먼저 잰다(팀 콘솔 P2) — 락을 쥔 이 자리만 부른다.
            # 잴 수 없는 저장소(`blocked`)는 정지 저장소와 같은 갈래로 건너뛴다. 재기 자체가 죽으면
            # (DB 오류) 보고에만 남기고 큐는 돈다 — 확인 불가 요청은 `running` 이라 다시 집히지 않는다.
            # 재기·회수는 **이 저장소 것만**이다(이슈 #1538) — 락이 저장소마다라 「락을 쥐었으니 started 는 죽은
            # 워커의 것」은 이 저장소 일에만 참이다. 저장소를 안 가르면 claude 워커가 edge 의 산 게이트를 확인
            # 불가로 내려(또는 30분 넘은 running 을 approved 로 되돌려) edge 큐를 세운다.
            try:
                blocked = settle_uncertain(conn, repo)["blocked"]
            except Exception as e:  # noqa: BLE001 — 재기가 큐를 죽이면 안 된다
                blocked = {}
                out["uncertain_error"] = f"{e.__class__.__name__}: {e}"[:200]
            reap_stale_running(conn, repo)
            try:
                if not blocked and "uncertain_error" not in out:
                    if watch is not None:
                        _pick_up(conn, repo)
                    reap_lost_running(conn, repo)
            except Exception as e:  # noqa: BLE001 — 재기가 큐를 죽이면 안 된다
                out["uncertain_error"] = f"{e.__class__.__name__}: {e}"[:200]
            stamp0 = _pass_stamp()
            held = set()
            # 저장소 → 정지 사유("" 면 안 걸림). 저장소마다 한 번만 DB 를
            # 본다(옛 코드도 패스당 한 번이었다). **이번 패스의 gate_red 도
            # 여기 담는다** — 정지를 DB 에 박는 건 `process` 지만(Fix B)
            # `_set_halt` 는 sqlite3.Error 를 삼키므로, 기록이 실패해도 red
            # 를 낸 저장소의 다음 행이 같은 패스에서 곧장 머지되면 안 된다.
            halted = {}
            # 저장소 → 정지를 건 이슈(개인 모드, `_halt_issue` — 모르면 None). 정지 중에도 그 이슈의 행은 집는다(이슈
            # #1527, 설계 6장) — 그 행의 초록 머지가 정지를 푸는 근거다. 이번 패스의 gate_red 도 그 행의 이슈로 담는다.
            halt_issue = {}
            # 저장소 → 정지 때문에 이번 패스에서 건너뛴 행. 자동 해제되면 같은 패스에서 다시 집는다.
            halt_skipped = {}
            skipped_repos = []
            # 저장소 → 이번 패스에서 **성공한** 행들. 배포와 push 는 루프
            # 뒤에 저장소당 한 번이다(`_deploy_after_drain`·`_push_after_drain`).
            # `merged_rows` 는 배포·push 깃발이 있는 저장소만, `merged_all` 은 머지가 있는
            # 저장소 전부다 — 머지 뒤 작업(`on.merge`)은 깃발과 무관하다(`_hooks_after_drain`).
            merged_rows = {}
            merged_all = {}
            drain_t0, took = _clock(), False
            for _ in range(limit):
                if left := shut(conn):
                    break
                # 보류(held)된 항목은 approved 로 남아 다시 뽑히므로, 한 번
                # 돈 것은 건너뛴다 — 안 그러면 같은 항목을 무한히 집는다.
                row, seat = _next_row(conn, held, repo, calls)
                if row is None:
                    break
                if repo not in halted:
                    halted[repo] = _halt_reason(conn, repo)
                    halt_issue[repo] = _halt_issue(conn, repo) if halted[repo] else None
                if repo in blocked:
                    # 확인 불가로 선 저장소다 — 정지 저장소와 같은 갈래(상태 안 건드림). 사람이
                    # 확인 불가를 풀 때까지(`uncertain_release_hint`) 이 저장소 것은 안 민다.
                    held.add(row["id"])
                    out["stopped"] = True
                    continue
                if halted[repo] and (halt_issue.get(repo) is None or row["issue_id"] != halt_issue[repo]):
                    # 게이트 red 로 세운 저장소다 — 사람이 `/merge` 에서 풀기
                    # 전엔 이 저장소 것은 아무것도 안 민다. 여기서 안 막으면
                    # timer·등록·승인이 5분 안에 큐를 다시 깨워 "정지"가
                    # 이름뿐이 된다.
                    #
                    # **상태는 안 건드린다**(계약) — held 처럼 approved 로
                    # 다시 찍으면 detail 이 덮여 사람이 해제 뒤에 볼 원래
                    # 보류 사유가 사라진다. 같은 패스에서 다시 뽑히지만
                    # 않으면 되므로 skip 집합만 쓴다.
                    held.add(row["id"])
                    halt_skipped.setdefault(repo, []).append(row["id"])
                    if repo not in skipped_repos:
                        skipped_repos.append(repo)
                    out["stopped"] = True
                    continue
                # read-then-write 가 아니라 조건부 UPDATE 로 집는다(독립
                # 리뷰 round 1) — merge_req_next 로 읽은 뒤 이 호출 전에
                # 콘솔이 같은 행을 취소하면(approved→canceled) rowcount=0 으로
                # 떨어진다. 그 경우 이 행은 이미 사람이 물렸으니 머지를
                # 강행하면 안 되고, held 와 같은 이유로 이번 패스에서 다시
                # 뽑히면 안 된다(같은 skip 집합을 재사용).
                # 남은 벽시계가 이 행 게이트 시한 + 여유보다 짧으면 집지 않고 다음 tick 에 넘긴다(`DRAIN_WALL_SEC`).
                # 첫 행은 늘 선다 — 시한이 상한보다 긴 선언은 검증기가 아니라 이 자리가 막을 일이 아니다.
                # 맨 앞 행에서 멈추고 뒤의 짧은 예산 행을 건너뛰어 집지 않는다 — 저장소 안 FIFO 를 지킨다.
                # 여유(`pass_end_reserve`)는 실측값이 아니라 마지막 행의 게이트 밖 시간·패스 끝 작업을 덮는 안전망 몫이다.
                if took and (_clock() - drain_t0) + repo_request_wall(repo) + pass_end_reserve(repo) > DRAIN_WALL_SEC:
                    out["deferred"] = row["id"]
                    if seat is not None:
                        calls.discard(_call_key(seat))     # 아직 안 돌아 봤다 — 패스 뒤에 새 워커가 잇는다
                    break
                # 배포가 끼었으면 이 프로세스(옛 코드)로 더 집지 않는다 — `_deploy_after_drain` 머리말.
                if _deploy_moved(stamp0):
                    out["redeployed"] = row["id"]
                    break
                prev_detail = row["detail"]
                if watch is not None:
                    watch.work, watch.up = None, False
                _AUTO_RELEASED.discard(row["id"])          # 지난 패스의 표지가 이 행의 해제로 읽히지 않게
                door0 = dbdoor.stats()                     # 이 요청이 DB 문을 기다린 것을 재는 시작점
                if not tracker.merge_req_claim(conn, row["id"], "처리 중"):
                    out["raced"] += 1
                    held.add(row["id"])
                    continue
                _forget_log(conn, row)
                took, riders = True, []                    # riders 는 이 요청의 게이트에 함께 태운 요청들(`_board` 가 채운다)
                # **예상 못 한 예외도 큐를 죽이면 안 된다**(최종 리뷰 C1
                # 재현): 게이트의 `bin/esq-test` 가 없는 옛 base 브랜치는
                # `FileNotFoundError`, 권한 문제는 `PermissionError`, fork
                # 실패는 `OSError` 를 내는데 `process` 는 `TimeoutExpired`
                # 밖에 안 잡는다. 여기서 안 받으면 drain 이 traceback 으로
                # 죽고, 그 행은 `running` 인 채 남아 30분 뒤 reaper 가
                # `approved` 로 되돌리고, id 가 가장 낮아 다음 tick 이 또
                # 먼저 집어 또 죽는다 — 영구 head-of-line 봉쇄다. 게다가
                # 워커의 출력은 DEVNULL 로 버려져 사람은 큐가 죽은 걸 알
                # 길이 없다(알림이 유일한 통로다).
                try:
                    # `prev_detail` — claim 이 detail 을 "처리 중" 으로
                    # 덮기 **전에** 읽은 값이다. 보류 알림 중복 억제(아래
                    # process 참조)가 이 값으로 "같은 사유인가" 를 가른다.
                    # 머지 한 건이 `merge_local` 일 하나다(팀 콘솔 P2) — 안에서 `process`.
                    ok, summary, verdict = _run_in_seat(conn, row, prev_detail, seat, riders)
                except Exception as e:  # noqa: BLE001 — 큐를 죽이는 것보다 낫다
                    if cut := _cut_off(row["id"], prev_detail, e):
                        ok, summary, verdict = cut
                    else:
                        verdict, summary = "error", _crash_summary(e)
                        _fail_crashed_row(conn, row, summary)
                finally:
                    # 끝이 무엇이든(실패·보류·위의 실패 기록이 문 때문에 던진 것까지) 한 줄 남긴다.
                    _note_door_wait(row, door0)
                if verdict in HALT_VERDICTS:
                    # 정지 자체는 `process` 가 이미 걸었다(Fix B) — verdict
                    # 를 만드는 곳에 불변식을 두어야 `drain` 을 안 거치는
                    # 수동 경로(`POST /merge/<id>/run`)도 같이 지켜진다.
                    # 여기서 또 걸면 사유 문자열의 시각만 덮어써 "무엇이
                    # 세웠나" 가 두 번 적히므로 부르지 않는다.
                    #
                    # 예전엔 여기서 `break` 로 큐 전체를 세웠다. 이제는 red
                    # 가 난 **그 저장소만** 이번 패스에서 막고 다른 저장소는
                    # 계속 민다(이슈 #170) — 남은 행 중 이 저장소 것은 위
                    # skip 갈래로 떨어진다. 정지의 지속성은 여전히 DB 가
                    # 갖는다.
                    out["failed"] += 1
                    out["stopped"] = True
                    halted[repo] = summary or "게이트 red"
                    halt_issue[repo] = row["issue_id"]
                    if repo not in skipped_repos:
                        skipped_repos.append(repo)
                    continue
                done = [r.row for r in riders if r.sha]    # 함께 올라간 요청들 — 앞장과 똑같이 센다
                if verdict == "held":
                    out["held"] += 1
                    held.add(row["id"])
                # 집계는 ok 가 아니라 verdict 로 가른다 — ok=True 인데 verdict 가
                # 실패(예: conflict)면 머지로 잘못 셀 수 있다. "error"(예상
                # 못 한 예외)는 아래 else 로 떨어져 failed 로 센다.
                elif verdict == "ok":
                    done.insert(0, row)
                else:
                    # conflict · contention(이슈 #551 — 경합, 큐는 안 세운다)
                    # · failed · error — 그 항목만 실패로 세고 다음으로 간다.
                    out["failed"] += 1
                if halted[repo] and row["id"] in _AUTO_RELEASED:
                    # 정지를 건 이슈의 행이 초록으로 머지됐거나 기준 브랜치의 의심이 걷혀(이슈 #20837) `_lift_halt` 가 정지를 실제로
                    # 비웠다. 이번 패스에 건너뛴 그 저장소 행을 다시 집는다(설계 6장 「같은 패스가 나머지를」). DB 를 다시 읽어 정지가
                    # 없다는 것만으로는 풀지 않는다 — 정지 기록이 실패한 패스면 그 「없음」 은 해제가 아니다.
                    _AUTO_RELEASED.discard(row["id"])
                    halted[repo], halt_issue[repo] = "", None
                    held.difference_update(halt_skipped.pop(repo, []))
                    if repo in skipped_repos:
                        skipped_repos.remove(repo)
                    out.setdefault("released", []).append(repo)
                if done:
                    out["merged"] += len(done)
                    merged_all.setdefault(repo, []).extend(done)
                    # 배포·push 대상 고르기는 깃발만 본다 — 탐침하지 않는다. 배포·push 루프가
                    # 저장소마다 한 번 `fresh=True` 로 다시 잰다.
                    spec = config.merge_repo(repo)
                    if deploy_spec(spec) or after_merge_push(spec):
                        merged_rows.setdefault(repo, []).extend(done)
            # **락 안이다** — 근거는 `_deploy_after_drain` 머리말(섞인 버전의
            # 워커가 뜨는 창을 락이 닫는다). 여기서 새면 위 루프가 만든 집계를
            # 통째로 잃으므로 예외를 받아 보고에만 남긴다.
            #
            # 관제소의 재지 않은 변경은 main 전체 시험이 초록일 때까지 여기서 빠진다(`deployhold`, 이슈 #20816). 막혀 있던 것은
            # 집어 든 행이 없는 패스에서도 본다. push 와 훅은 막지 않으므로 아래 둘은 `merged_rows`·`merged_all` 을 그대로 받는다.
            deployed = None
            try:
                # 끝을 모르는 머지가 있으면 체크아웃을 못 믿는다 — 막아 둔 것을 풀지 않고 다음 패스로 둔다(이번 패스에 머지된 것도 없다)
                sure = repo not in blocked and "uncertain_error" not in out
                todo, at = deployhold.pass_end(conn, merged_rows, out, repo) if sure else (merged_rows, {})
                deployed = _deploy_after_drain(conn, todo, out, **({"at": at} if at else {}))
                deployhold.done(conn, deployed)
            except Exception as e:  # noqa: BLE001 — 배포가 머지 보고를 먹으면 안 된다
                out["deploy_error"] = f"{e.__class__.__name__}: {e}"[:200]
            # push 는 배포와 따로 받는다 — 배포 사고가 push 를 막거나 그 반대가
            # 되면 안 된다(`_push_after_drain` 머리말).
            try:
                _push_after_drain(conn, merged_rows, out, *((repo,) if watch is None and _hub_owes(conn, repo) else ()))
            except Exception as e:  # noqa: BLE001 — push 가 머지 보고를 먹으면 안 된다
                out["push_error"] = f"{e.__class__.__name__}: {e}"[:200]
            # 머지 뒤 작업은 배포·push **다음**이고 역시 락 안이다(`_hooks_after_drain` 머리말). `detach = true`
            # 작업은 여기서 대기만 서고 락을 놓은 뒤에 뜬다(아래 `_fire_detached_hooks`, 이슈 #2380).
            try:
                _hooks_after_drain(conn, merged_all, out)
            except Exception as e:  # noqa: BLE001 — 훅이 머지 보고를 먹으면 안 된다
                out["hook_error"] = f"{e.__class__.__name__}: {e}"[:200]
            _fix_after_deploy(conn, deployed or (), out)
            skipped = [left] if left else []
            if skipped_repos:
                skipped.append("큐 정지 상태인 저장소는 건너뛰었다: "
                               + ", ".join(skipped_repos))
            skipped += [f"확인 불가 — {why}" for why in blocked.values()]
            if skipped:
                out["skipped"] = " · ".join(skipped)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — drain 은 절대 예외를 내보내지 않는다
        # 계약: **이 함수는 예외를 던지지 않는다.** `main("--tick")` 의 단계
        # 독립(세이프티 넷은 한 단계가 죽어도 나머지가 돌아야 한다)이 이
        # 계약 위에 서 있다 — 여기서 새면 `worktree_archive.prune` 이
        # 조용히 안 돈다(최종 리뷰 C1). 예전엔 `sqlite3.Error` 만 잡았다.
        out["error"] = f"{e.__class__.__name__}: {e}"
    finally:
        _FAR_LATER.reset(token)
        _WATCH.reset(watching)
        lock.close()
    if out.get("merged") or owner.worker():            # 집이 작업자면 남은 대기를 관제소가 워커를 깨워 돌린다(`mergehome.nudge`)
        # 락 밖 머지 훅(`detach = true`, 이슈 #2380)은 락 안에서 대기만 섰다 — 락을 놓은 **뒤**에 띄워야 긴 작업이
        # 이 저장소의 다음 머지를 붙들지 않는다. 못 띄운 대기는 tick 이 줍는다. (이 자리를 만든 공개 레포 발행은 이제
        # 머지 훅이 아니라 3시간 주기 작업 `public-publish` 다.)
        fired = _fire_detached_hooks(repo)
        if fired:
            out["hooks_fired"] = fired
    if out.get("redeployed"):
        # 락을 놓은 **뒤**에 띄운다 — 쥔 채 띄우면 새 워커가 이 락을 못 잡고 곧 나간다.
        out["respawned"] = _respawn(repo)
    elif not blocked and not left and "error" not in out and _called_late(repo, calls):
        out["respawned"] = _respawn(repo)
    _tidy_later(later)         # 맨 뒤다 — 느린 PC 를 기다리는 동안 남은 일이 없다
    return out


def _note_door_wait(row, since):
    """머지 요청 하나가 DB 문을 기다린 것을 `door-wait.jsonl` 에 `req` 와 함께 적는다(이슈 #20676) — `since`
    (`dbdoor.stats()`)와의 차이이고, 문을 지난 문장이 있을 때만이다. `bin/pc-link report` 가 읽는다.

    무엇이 잘못돼도 던지지 않는다 — 기록 때문에 머지를 깨거나 늦추지 않는다."""
    try:
        now = dbdoor.stats()
        diff = {k: now[k] - since[k] for k in ("stmts", "wait", "conns", "reconnects", "lost")}
        if diff["stmts"] <= 0:
            return
        dbdoor.note("door-wait", {"req": row["id"], "repo": _repo_key(row), "stmts": diff["stmts"],
                                  "sec": round(diff["wait"], 4), "conns": diff["conns"],
                                  "reconnects": diff["reconnects"], "lost": diff["lost"]})
    except Exception as e:  # noqa: BLE001 — 기록이 머지를 죽이면 안 된다
        print(f"[merge_worker] DB 문 대기 기록 실패: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


def _fire_detached_hooks(repo):
    """락을 놓은 뒤 그 저장소의 대기 중인 락 밖 머지 훅을 띄운다(`batch.fire_merge_hooks`) → 줄 목록.
    예외를 내지 않는다 — drain 의 계약이고, 남은 대기는 배치 tick 이 다시 줍는다."""
    try:
        import batch  # 지연 import — 워커는 배치 골격을 평소 모른다
        return batch.fire_merge_hooks(repo)
    except Exception as e:  # noqa: BLE001 — 훅 발사가 머지 보고를 먹으면 안 된다
        why = f"{e.__class__.__name__}: {e}"[:200]
        print(f"[merge_worker] 락 밖 머지 훅을 못 띄웠다({repo}): {why}", file=sys.stderr, flush=True)
        return [f"{repo}: 락 밖 머지 훅을 못 띄웠다 — {why}"]


def _drain_lanes(limit):
    """`drain()`(저장소 없음)의 몸 — 일이 있는 저장소마다 차례로 `drain(repo=…)` → `{저장소: 결과}`.

    옛 꼴·손 실행 경로다(`merge_worker.py --drain` 에 `--repo` 가 없을 때). 저장소 목록 조회가 죽으면
    `{"error": …}` 다 — `drain` 은 예외를 내지 않는다."""
    try:
        conn = tracker.connect()
        try:
            lanes = tracker.merge_req_lanes(conn)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — drain 은 절대 예외를 내보내지 않는다
        return {"error": f"{e.__class__.__name__}: {e}"}
    out, stamp0 = {}, _pass_stamp()
    for key in lanes:
        # 앞 저장소 패스가 배포를 쳤으면 이 프로세스(옛 판 모듈)로 뒤 저장소를 밀지 않는다 — 그 저장소 워커를 새로
        # 띄운다(`drain` 의 `redeployed` 와 같은 근거, `_deploy_after_drain` 머리말).
        if _deploy_moved(stamp0):
            out[key] = {"merged": 0, "failed": 0, "held": 0, "stopped": False,
                        "skipped": "배포가 끼었다 — 새 워커가 민다", "respawned": _respawn(key)}
            continue
        out[key] = drain(limit, repo=key)
    return out


def _respawn(repo):
    """배포로 접은 패스의 저장소 워커를 새로 띄운다(새 코드로) → 띄웠나. 패스 뒤에 남은 줄의 부름(`_called_late`)도 이 길이다.

    배포 락이 풀리기를 `DEPLOY_LOCK_WAIT_SEC` 까지 기다린다 — 배포 도중 띄우면 새 워커가 진입 검사에서 곧 나간다.
    그래도 안 풀리면 그냥 띄운다(나가도 무해하고, timer 가 5분 안에 다시 집는다). 실패는 삼킨다."""
    if owner.worker():
        end = time.monotonic() + DEPLOY_LOCK_WAIT_SEC
        while deploy_running() is not False and time.monotonic() < end:
            time.sleep(2)
    elif (f := _wait_deploy_lock(fcntl.LOCK_SH, DEPLOY_LOCK_WAIT_SEC)) is not None:
        f.close()
    try:
        import merge_queue  # 지연 — merge_queue 가 이 모듈을 import 한다. 워커 진입점이 미리 싣는다(`_preload`)
        return bool(merge_queue.spawn_worker(repo))
    except Exception as e:  # noqa: BLE001 — 못 띄워도 timer 가 회수한다
        print(f"[merge_worker] 배포 뒤 워커를 다시 못 띄웠다({repo}): {e.__class__.__name__}: {e}",
              file=sys.stderr, flush=True)
        return False


def _crash_summary(e):
    """예상 못 한 예외를 사람이 폰 알림으로 읽을 한 줄로 접는다."""
    return f"{e.__class__.__name__}: {e}"[:300]


def _fail_crashed_row(conn, row, summary):
    """예외로 죽은 항목을 failed 로 내리고 사람에게 알린다.

    `failed` 로 내리는 이유: `running` 으로 두면 reaper 가 30분 뒤 `approved`
    로 되살려 같은 예외를 영원히 반복한다. `failed` 에서 나가는 길은 사람의 재시도와
    5분 점검의 한 번뿐인 다시 줄 세우기(`redfollow`, 이슈 #20837)라 반복이 끊긴다.

    **정지(halt)는 걸지 않는다** — 지속 정지는 "develop 조합 자체가 의심"
    이라는 게이트 red 전용 신호다(사용자 결정 축 4). 한 항목의 예외로 큐
    전체를 세우면 이 수정이 없애려는 head-of-line 봉쇄를 형태만 바꿔
    되살린다. 그 항목만 실패로 내리고 큐는 계속 간다."""
    note = _note(row, "머지 처리 오류", f"{summary} — 큐는 다음 항목으로 계속한다",
                 about="", gist="머지 처리 중 예상 못 한 오류 — 이 건은 실패로 내렸다")
    owed = _mark(conn, row["id"], "failed", f"{CRASH_HEAD}{summary}", note=note)
    _log(conn, row["issue_id"],
         f'[머지 실패] {row["branch"]} — 워커 예상 못 한 오류: {summary[:120]}')
    note(owed=owed)


def _halt_reason(conn, repo):
    """그 저장소의 정지 사유 — 안 걸려 있으면 빈 문자열."""
    try:
        return tracker.setting_get(conn, halt_key(repo), "")
    except sqlite3.Error:
        return ""  # 조회 실패로 큐를 세우진 않는다 — 정지는 명시 기록이 근거다


# 줄을 세우는 verdict(`_halt_and_repair`)와 정지 문안에 적는 이름 — 화면(`merge_queue._halt_card`)이 이름으로 설명을 가른다.
HALT_VERDICTS = ("gate_red", "sync_conflict")
GATE_HALT, SYNC_HALT = "게이트 red", "따라 받기 충돌"


def _set_halt(conn, row, summary, what=GATE_HALT):
    """정지를 DB 에 박는다 — 무엇이 세웠는지(`what`: 게이트 red·따라 받기 충돌)까지 적는다.

    사람이 화면에서 해제할 때 "무엇을 해제하는지" 를 알아야 한다 — 브랜치와
    실패 사유가 없으면 해제 버튼이 그냥 '모르는 것을 푸는' 버튼이 된다.

    **그 행의 저장소만 세운다**(이슈 #170) — 키가 `halt_key(repo)` 다."""
    when = dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    text = (f'{when} · 큐 {row["id"]} #{row["issue_id"]} {row["branch"]} {what} — '
            f'{_halt_brief(summary or "")}')
    repo = _repo_key(row)
    # **정지를 건 이슈와 종류를 구조로 남긴다**(이슈 #1527, 설계 6장) — 정지를 푸는 자리(`_lift_halt`·`_halt_stays`)와 화면이
    # 읽는다. 이미 같은 이슈로 서 있으면 `reds` 만 올리고 원래 빨강 행(큐 id·브랜치)은 처음 것 그대로 둔다 —
    # 해제 알림이 그 행이 아직 failed 인지 말한다. → 이번 `reds`, 기록 실패면 None(부른 쪽은 지금처럼 수리 세션을 띄운다).
    prev = _halt_meta(conn, repo) if _halt_reason(conn, repo) else None
    same = prev is not None and prev["issue"] == row["issue_id"]
    # 같은 이슈의 게이트 빨강은 따라 받기 충돌로 선 정지를 덮지 않는다 — 덮으면 충돌이 남았는데 그다음 빨강이 정지를 푼다(이슈 #20837)
    keep = same and what == GATE_HALT and _halt_kind(conn, repo) == SYNC_HALT
    if not keep:
        try:
            tracker.setting_set(conn, halt_key(repo), text)
        except sqlite3.Error:
            return None  # 기록 실패로 머지 결과까지 뒤집지 않는다 — 다음 red 가 다시 적는다
    if same:
        meta = dict(prev, reds=prev["reds"] + 1, what=SYNC_HALT if keep else what)
    else:
        meta = {"issue": row["issue_id"], "row": row["id"], "branch": row["branch"], "reds": 1, "what": what}
    try:
        tracker.setting_set(conn, halt_meta_key(repo), json.dumps(meta, ensure_ascii=False))
    except sqlite3.Error:
        return None
    return meta["reds"]


def _halt_brief(summary):
    """정지 글에 싣는 요약 — 200자에서 자르되 줄을 세운 까닭(`HALT_TAIL` 뒤)은 남긴다. 진 시험이 많으면 까닭이 먼저 잘려 나갔다."""
    head, tail, why = summary.rpartition(HALT_TAIL)
    return head[:max(0, 200 - len(tail + why))] + tail + why if tail else summary[:200]


def _halt_meta(conn, repo):
    """정지 meta(dict) 또는 None — 없음·깨진 값·조회 실패는 None 이다. None 이면 어느 이슈가 세운
    정지인지 모르는 것이니 자동 해제도 같은 이슈 집기도 없다(배포 전에 걸린 옛 정지가 여기 든다 — 지금처럼 사람이 푼다)."""
    try:
        raw = tracker.setting_get(conn, halt_meta_key(repo), "")
        meta = json.loads(raw) if raw else None
    except (sqlite3.Error, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    ints = [meta.get(k) for k in ("issue", "row", "reds")]
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in ints):
        return None
    return dict(meta, branch=str(meta.get("branch") or "?"))


def _halt_kind(conn, repo):
    """그 저장소를 세운 것(`GATE_HALT`·`SYNC_HALT`), 안 섰으면 빈 글. 종류를 안 적은 옛 기록은 정지 글로 읽는다."""
    reason = _halt_reason(conn, repo)
    if not reason:
        return ""
    return (_halt_meta(conn, repo) or {}).get("what") or (SYNC_HALT if f" {SYNC_HALT} — " in reason else GATE_HALT)


def _halt_issue(conn, repo):
    """그 저장소의 정지를 건 이슈 번호 — 정지 중이 아니거나 모르면 None(`_halt_meta`)."""
    if not _halt_reason(conn, repo):
        return None
    meta = _halt_meta(conn, repo)
    return meta["issue"] if meta else None


def _lift_halt(conn, row):
    """이 행의 이슈가 건 정지를 비운다 → 비운 정지의 기록(meta), 그 이슈의 정지가 아니거나 못 비웠으면 None. drain 의 메모리 정지도 풀리게
    표지를 남긴다(`_AUTO_RELEASED`)."""
    repo = _repo_key(row)
    # 게이트가 도는 사이 사람이 풀었거나 다른 이슈가 다시 세웠을 수 있다 — 지금도 이 이슈의 정지일 때만 푼다
    if _halt_issue(conn, repo) != row["issue_id"]:
        return None
    meta = _halt_meta(conn, repo)
    try:
        tracker.setting_set(conn, halt_key(repo), "")
        tracker.setting_set(conn, halt_meta_key(repo), "")
    except sqlite3.Error as e:
        print(f"[merge_worker] 정지를 자동 해제하지 못했다(큐 {row['id']}): {e}", file=sys.stderr, flush=True)
        return None
    _AUTO_RELEASED.add(row["id"])
    return meta


def _auto_release(conn, row, summary):
    """정지를 건 이슈의 행이 초록으로 머지됐다 — 정지와 meta 를 비우고 로그·알림을 남긴다(이슈 #1527, 설계 6장).

    근거는 그 행의 머지 트리 초록이다(큐가 직접 돈 게이트이거나 같은 트리의 기록 재사용). 허용 목록 생략(`allow:`)은
    근거가 아니다 — 부르는 쪽(process)이 거른다(R13). 그 트리에 최신 base 가
    들었으니 「base 자체가 빨강인가, 조합이 빨강인가」 가 초록 하나로 둘 다 답해진다 — #113 이 사람에게 맡긴 판단이다.
    해제는 이슈에 묶여 원래 빨강 브랜치는 고쳐지지 않은 채 남을 수 있다. 그래서 알림에 원래 빨강 행의 지금 상태를 적는다.
    `summary` 는 그 행의 게이트 요약이다(로그 몫)."""
    meta = _lift_halt(conn, row)
    if meta is None:
        return
    try:
        orig = tracker.merge_req(conn, meta["row"])
    except sqlite3.Error:
        orig = None
    state = orig["state"] if orig else "?"
    text = (f'자동 해제 — 수리 #{meta["issue"]} 큐 {row["id"]} 초록 · '
            f'원래 빨강 큐 {meta["row"]} {meta["branch"]}: {state}')
    _log(conn, row["issue_id"], f'[머지 큐 정지 자동 해제] {text} — 게이트: {(summary or "")[:120]}')
    _notify(row, "머지 큐 정지 자동 해제", text, kind="merge")


# ── 무거운 시험 한 줄(이슈 #20701) ── 전체 시험이 드는 요청은 원장에 자리(`lineseat`)를 두고 `approved` 로 남는다. 콘솔의 펌프가 차례를
# 대신 묻고 불리면 이 저장소 워커를 띄운다. 이미 도는 워커가 있으면 새 워커는 락에서 바로 나가므로, 도는 쪽이 행을 고를 때마다 자리를 새로 읽는다.

@dataclasses.dataclass
class Rider:
    """앞장의 게이트에 함께 태운 요청(이슈 #20701 판 3)."""
    row: dict
    detail: str              # 못 올라가면 되돌릴 글 — 집기 전 글이고, 그 요청 탓의 보류면 보류 글로 바뀐다
    sha: str = ""            # 올라간 제 머지 커밋 — 이것이 서면 어느 길로 끝나도 대기로 안 돌아간다
    finished: bool = False   # 끝맺기가 안 던지고 끝났나
    note: object = None      # 대기로 되돌릴 때 함께 적을 보류 알림(`_note`) — 작업자에서만 선다


@dataclasses.dataclass
class Seat:
    """지금 도는 요청이 쥔 자리."""
    rid: int                 # 원장 `pc_run` 의 행
    pc: str
    here: bool               # 불린 PC 가 이 머신인가
    ran: bool = False        # 게이트를 돌렸나 — 끝까지 거짓이면 자리가 필요 없던 것이다
    rc: int | None = None    # 판정한 게이트의 종료코드
    back: bool = False       # `pc-run` 이 줄로 돌려보냈나(75)
    again: bool = False      # 제 탓 없이 되돌아가나 — 자리를 닫자마자 온 때를 지닌 채 다시 선다
    riders: list = dataclasses.field(default_factory=list)


_SEAT = contextvars.ContextVar("merge_line_seat", default=None)


def _called(conn, repo, seats, calls):
    """이 저장소의 불린 요청들 → `(행, 자리)`. `calls` 에 든 부름은 뺀다."""
    for name, s in seats.items():
        if s["call"] == "called" and _call_key(s) not in calls:
            row = tracker.merge_req(conn, lineseat.parse(name)[1])
            if row is not None and row["state"] == "approved" and _repo_key(row) == repo:
                yield row, s


def _call_key(s):
    return s["id"], s["pc"], s["called"]


def _called_late(repo, calls):
    """이번 패스가 집어 보지 않은 부름이 남았나. 행을 다 본 뒤 배포나 push 가 락을 쥔 동안 온 부름이다 — 펌프가 띄운 워커는 락에서 바로
    나갔고 그 부름으로는 다시 띄우지 않아, 두면 불린 PC 가 부름 한도까지 논다. 정지한 저장소는 정지를 건 이슈의 요청만 센다."""
    try:
        with contextlib.closing(tracker.connect()) as conn:
            seats = lineseat.seats(conn, prefix="merge:", now=time.time())
            return any(not _halt_reason(conn, repo) or _halt_issue(conn, repo) == row["issue_id"]
                       for row, _s in _called(conn, repo, seats, calls))
    except sqlite3.Error as e:
        print(f"[merge_worker] 패스 뒤의 부름을 못 봤다({repo}): {e}", file=sys.stderr, flush=True)
        return False


def _next_row(conn, held, repo, calls):
    """다음에 볼 행과 그 자리 → `(행, 자리)`. 줄에서 불린 요청이 먼저고(이번 패스에 보류로 넣어 둔 것이라도), 기다리는 요청은 건너뛴다.

    `calls` 는 이번 패스에 집어 본 부름들이다 — 부름마다 한 번만 앞세운다. 안 그러면 정지한 저장소의 불린 행을 끝없이 집는다."""
    seats = lineseat.seats(conn, prefix="merge:", now=time.time())
    for row, s in _called(conn, repo, seats, calls):
        calls.add(_call_key(s))
        return row, s
    skip = held | {lineseat.parse(name)[1] for name, s in seats.items() if s["call"] in ("waiting", "running")}
    row = tracker.merge_req_next(conn, repo=repo)
    while row is not None and row["id"] in skip:
        row = _next_after(conn, skip, repo)
    return row, seats.get(f'merge:{row["id"]}') if row is not None else None


def _seat_take(conn, call):
    """집은 요청의 자리를 도는 것으로 바꾼다 → `(Seat, 이 머신의 잠금 또는 None)`, 지금 못 돌면 None(줄에는 남는다)."""
    if call["call"] == "blind":        # 차례를 받을 길이 없다 — 이 머신이 비었을 때만 차례 없이 돈다
        got = lineseat.take_here(conn, call["id"])
        return got and (Seat(call["id"], got[0], True), got[1])
    here = lineseat.here(conn)      # 집기 앞에 읽는다 — 집은 뒤에 터지면 아무도 안 도는 채 PC 를 쥔다
    pc = lineseat.take(conn, call["id"], now=time.time())
    if not pc:
        return None
    if pc not in here:
        return Seat(call["id"], pc, False), None
    lock, why = None, "줄 밖에서 시작한 시험이 돌고 있다"
    try:
        lock = pcrun.heavy_slot(wait_s=pcrun.LINE_LOCK_S)
    except Exception as e:  # noqa: BLE001 — 이미 집은 자리다. 새면 아무도 안 도는 채 PC 를 쥔다
        why = f"이 머신의 잠금을 못 쥐었다({e.__class__.__name__}: {e})"
    if lock is None:
        lineseat.back(conn, call["id"], why, now=time.time())
        return None
    return Seat(call["id"], pc, True), lock


def _seat_end(conn, seat):
    """자리를 닫는다. 줄로 돌아간 자리는 닫지 않는다 — `pc-run` 의 되돌리는 알림이 콘솔에 못 닿아 아직 도는 것으로 남았을 때만 여기서
    되돌린다. 이미 돌아간 행을 또 되돌리면 그새 펌프가 부른 것을 지운다."""
    now = time.time()
    if not seat.back:
        lineseat.end(conn, seat.rid, "cancelled" if not seat.ran else "failed" if seat.rc is None else "done", now=now, rc=seat.rc)
    elif conn.execute("SELECT 1 FROM pc_run WHERE id=? AND state='running'", (seat.rid,)).fetchone():
        lineseat.back(conn, seat.rid, "", now=now)


def _put_back(conn, rid, detail, note=None):
    """집은 요청을 대기로 되돌린다. 그새 사람이 취소했으면 그대로 둔다. 끝내 못 쓰면 던지지 않는다 — 던지면 실패로 적힌다. 그때는 다음
    워커의 회수(`reap_stale_running`·`reap_lost_running`) 몫이다."""
    for again in (True, False):
        try:
            also = _also(note, "approved")
            if (_move_mine(conn, rid, "approved", detail, also, ("running",)) if _fenced() else
                    tracker.merge_req_mark_if(conn, rid, ("running",), "approved", detail, also=also)) and note:
                note(owed=True)
            return
        except sqlite3.Error as e:
            print(f"[merge_worker] 요청을 대기로 못 되돌렸다({rid}): {e}", file=sys.stderr, flush=True)
            if again:
                _sleep(1)


def _board(conn, row, prev_detail, seat):
    """차례가 온 요청(앞장)의 게이트에 기다리던 요청을 태운다 — 집은 것을 `seat.riders` 에 담는다. 저장소 선언이 묶기를 켰고
    정지하지 않았을 때만이다. 고르는 규칙은 `mergebundle.riders`. 태우다 던져도 앞장은 태운 데까지로 돈다."""
    import defaults
    repo = _repo_key(row)
    try:
        if not (_spec(row) or {}).get("gate_bundle") or _halt_reason(conn, repo):
            return
        room = defaults.get(conn, "line.bundle") - 1
        if room < 1:
            return
        rows = tracker.merge_reqs(conn, "approved") + tracker.merge_reqs(conn, "failed")     # 진 요청은 혼자 돌 까닭을 보는 데 쓴다
        for r in mergebundle.riders({**row, "detail": prev_detail}, rows, {}, len(rows) + 1):
            if len(seat.riders) >= room:
                break
            if _pull(r, wait=BOARD_WAIT_SEC)[1] or precheck(r)[0]:
                continue                               # 까닭은 제 차례에 말한다
            try:
                got = tracker.merge_req_claim(conn, r["id"], f'처리 중 — 큐 {row["id"]} 과 한 묶음이다')
            except sqlite3.Error:
                _put_back(conn, r["id"], r["detail"])
                raise
            if got:
                _forget_log(conn, r)
                seat.riders.append(Rider(r, r["detail"]))
                _progress_pick(conn, r["id"])          # 게이트 시각은 앞장에만 적는다 — 판 수를 요청 수로 세지 않게
        if seat.riders:
            lineseat.note(conn, seat.rid, "묶음 — 큐 " + _queue_ids(r.row["id"] for r in seat.riders), now=time.time())
    except Exception as e:  # noqa: BLE001 — 묶기는 덤이다. 앞장의 머지를 막지 않는다
        print(f"[merge_worker] 묶다 멈췄다({row['id']}): {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


def _queue_ids(ids):
    return "·".join(str(i) for i in ids)


def _get_off(conn, riders):
    """앞장이 끝났다 — 아직 `running` 인 태운 요청을 남기지 않는다. 올라간 것은 머지됨이다. 끝맺기의 표시만 잠긴 DB 에 막혔으면 다시 적고,
    끝맺기를 못 마쳤으면 늦은 확인(`_late_merged`)이나 여기서 기다리던 이슈를 깨우고 조정자 사건을 낸다."""
    for r in riders:
        if not r.sha:
            _put_back(conn, r.row["id"], r.detail, r.note)
            continue
        try:
            if r.finished:
                tracker.merge_req_mark_if(conn, r.row["id"], ("running",), "merged", r.sha, also=_owes(conn, r.row))
            elif not _late_merged(conn, r.row, r.sha, r.row["base"], r.row["branch"]):
                # 머지됨까지는 적고 던졌다. 이미 깬 이슈는 태그가 없어 두 번 안 깬다
                _resume_waiters(conn, r.row, r.sha)
                _coord_after(r.row["id"], "ok", f'{r.row["branch"]} → {r.row["base"]} 머지 완료({r.sha})')
        except Exception as e:  # noqa: BLE001 — 하나가 던져도 나머지를 내려놓는다. `running` 이면 다음 워커가 재서 적는다(`reap_lost_running`)
            print(f"[merge_worker] 올라간 요청을 못 끝맺었다({r.row['id']}): {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


def _run_in_seat(conn, row, prev_detail, call, riders):
    """`run_local` 을 자리와 잠금을 쥔 채 돈다. `call` 이 없으면(아직 줄에 안 선 요청) 그대로 부른다. 자리를 못 집었으면
    행을 집기 전으로 되돌리고 보류로 친다. 함께 태운 요청은 부른 쪽의 빈 목록 `riders` 에 담긴다 — 던지고 끝나도 올라간 것을 셀 수 있게."""
    if call is None:
        return run_local(row, prev_detail=prev_detail)
    try:
        got = _seat_take(conn, call)
    except (sqlite3.Error, OSError) as e:
        print(f"[merge_worker] 줄의 자리를 못 집었다({row['id']}): {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)
        got = None
    if got is None:
        _put_back(conn, row["id"], prev_detail)
        return False, prev_detail, "held"
    seat, lock = got
    seat.riders = riders
    token = _SEAT.set(seat)
    try:
        with lineseat.beating(seat.rid):
            _board(conn, row, prev_detail, seat)       # 일의 페이로드보다 먼저 — 죽으면 거기 적힌 번호로 잰다
            return run_local(row, prev_detail=prev_detail)
    finally:
        _SEAT.reset(token)
        if lock is not None:
            lock.close()                               # 원장보다 먼저 — 다음에 불린 것이 잠금에 막히지 않게
        _get_off(conn, riders)
        try:
            _seat_end(conn, seat)
            if seat.again:
                lineseat.again(conn, seat.rid, now=time.time(), came=pcs._came(conn, f'merge #{row["id"]} {row["branch"]}'))
        except sqlite3.Error as e:                     # 소식이 끊겨 저절로 빠진다 — 끝난 머지를 실패로 만들지 않는다
            print(f"[merge_worker] 줄의 자리를 못 닫았다({row['id']}): {e}", file=sys.stderr, flush=True)


def _line_stand(spec, rid, remote):
    """전체 시험이 드는 요청을 줄에 세운다(이미 서 있으면 그 자리다). DB 가 잠겨 못 세워도 던지지 않는다 — 요청이 `approved` 로 남아
    다음 패스가 다시 세운다."""
    kind = next(iter(spec["remote"].get("args") or ()), "gate") if remote else "gate"
    try:
        with contextlib.closing(tracker.connect()) as conn:
            row = tracker.merge_req(conn, rid)
            repo, label = _repo_key(row), f"merge #{rid} {row['branch']}"
            lineseat.stand(conn, f"merge:{rid}", repo=repo, kind=kind, caller="merge", label=label, issue_id=row["issue_id"],
                           now=time.time(), tower=not remote or pcs.can_use_tower(repo, kind), remote=remote,
                           came=pcs._came(conn, label))
    except sqlite3.Error as e:
        print(f"[merge_worker] 줄에 못 세웠다({rid}): {e}", file=sys.stderr, flush=True)


def _next_after(conn, held, repo=None):
    """held 를 건너뛴 다음 approved 1건 — 줄 차례(`tracker.merge_lane_key`, 당긴 행 먼저 그다음 FIFO, 이슈 #2362).
    `repo` 를 주면 그 저장소 줄 안에서만(이슈 #1538 — 보류 행을 건너뛰다 남의 저장소 행을 집으면 줄을 가른 뜻이 샌다).

    `tracker.merge_reqs(conn, state="approved")` 는 `ORDER BY id DESC` 다
    (tracker.py 실측). 그대로 순회하면 가장 높은 id 를 먼저 집어 LIFO 가
    되어버려 큐 순서가 뒤집힌다 — 여기서 `merge_req_next` 와 같은 열쇠로 다시
    정렬한다."""
    for row in sorted(tracker.merge_reqs(conn, state="approved"),
                      key=tracker.merge_lane_key):
        if row["id"] not in held and (repo is None or _repo_key(row) == repo):
            return row
    return None


def _git(repo_path, *args, env_extra=None):
    """`git -C <repo_path> ...` 를 돌리고 (rc, stdout, stderr) 를 반환한다.
    예외를 새지 않는다 — 타임아웃도 rc!=0 튜플로 눌러 담는다(호출자 전부가
    "항상 튜플" 계약을 전제로 하고, precheck 의 fail-closed 도 이 계약 위에
    선다).

    **경로가 첫 인자다**(이슈 #170) — 모듈 상수 `REPO` 가 있던 자리다. 어느
    저장소에 거는지를 호출부가 매번 말하게 만들어야, 행마다 저장소가 다른
    큐에서 남의 체크아웃에 git 을 거는 일이 조용히 안 생긴다.

    **메시지 로케일은 C 로 고정한다**(이슈 #1088, 큐 845) — 경합·스테이지
    판정(`_CONTENTION_PATTERNS`·`_OVERWRITE_PHRASES`)이 git 의 영문 문구를
    본다. 노트북(`LANG=ko_KR.UTF-8`, git 한국어 카탈로그 있음)에선 거절이
    "병합 때문에 추적하지 않는 … 덮어씁니다" 로 나와 경합을 못 알아봤다.

    `env_extra` 는 그 호출에만 얹는 환경 변수다 — 게이트한 머지 커밋으로 base 를
    fast-forward 할 때 post-merge 훅이 읽는 `GIT_REFLOG_ACTION` 을 브랜치 이름으로
    맞추는 데 쓴다(이슈 #1137, `_process`)."""
    env = dict(os.environ, LC_ALL="C", **(env_extra or {}))
    env.pop("LANGUAGE", None)
    try:
        p = subprocess.run(["git", "-C", repo_path, *args],
                           capture_output=True, env=env,
                           text=True, timeout=GIT_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        # 까닭을 앞에 둔다 — 부르는 쪽이 `err[:200]` 으로 자르는데, 인자(경로·sha)가 길면 뒤에 둔 까닭이
        # 잘려 나간다(이슈 #20228 판 4 — 등록 PC 의 긴 임시 자리에서 「(timeout)」 이 잘린 것을 실측).
        return (124, "",
                f"{GIT_TIMEOUT_SEC}초 안에 안 끝났다(timeout): git {' '.join(args)}")
    return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()


def _sleep(sec):
    """기다림 한 자리 — 테스트가 이것만 갈아 끼운다."""
    time.sleep(sec)


def _is_index_lock_error(out, err):
    return "index.lock" in (err or "") or "index.lock" in (out or "")


def staged_paths(repo_path):
    """인덱스가 HEAD 와 다른 경로(스테이지) — (정렬된 목록, None) 또는 실패 시
    (None, 사유). precheck 과 최종 머지 직전 확인(이슈 #1088)이 같은 판정을 쓴다."""
    rc, out, err = _git(repo_path, "diff", "--cached", "--name-only", "-z")
    if rc != 0:
        return None, f"스테이지 목록을 못 읽었다(rc={rc}): {err or '원인 불명'}"
    return sorted(f for f in out.split("\0") if f), None


def _staged_reason(staged):
    names = ", ".join(staged[:5])
    more = f" 외 {len(staged) - 5}건" if len(staged) > 5 else ""
    return (f"스테이지된 변경이 있다({names}{more}) — git merge 는 "
            "인덱스가 HEAD 와 다르면 겹침과 무관하게 거절한다, 커밋되면 "
            "다음 tick 에 다시 집는다")


_OVERWRITE_PHRASES = (
    "local changes to the following files would be overwritten",
    "Your local changes would be overwritten",
)


def _is_staged_refusal(repo_path, out, err):
    """「local changes … would be overwritten」 거절이 **인덱스≠HEAD** 때문인가
    (이슈 #1088). 문구만으로는 작업 트리 겹침(진짜 겹침)과 못 가르니 지금
    스테이지가 있는지를 본다 — 있으면 auto-sync 가 커밋하면 풀리는 종류다.
    미추적 파일 거절("untracked working tree files")은 스테이지와 무관하니 넣지
    않는다. 스테이지 조회가 실패하면 거짓(지금처럼 경합)으로 둔다."""
    text = (out or "") + "\n" + (err or "")
    if not any(p in text for p in _OVERWRITE_PHRASES):
        return False
    staged, _e = staged_paths(repo_path)
    return bool(staged)


def _wait_index_clean(repo_path, retries=None, wait=None):
    """최종 머지 직전 스테이지 확인(이슈 #1088) — 깨끗하면 None, 짧게 기다려도
    안 풀리면 held 사유. precheck 은 게이트 **전** 이라, 게이트가 몇 분 도는 사이
    auto-sync 가 다시 스테이지하면 거기서 못 잡는다."""
    retries = STAGED_WAIT_RETRIES if retries is None else retries
    wait = STAGED_WAIT_SEC if wait is None else wait
    for attempt in range(retries + 1):
        staged, err = staged_paths(repo_path)
        if staged is None:
            return err
        if not staged:
            return None
        if attempt < retries:
            _sleep(wait)
    return _staged_reason(staged)


# git 이 **다른 프로세스·더티 트리와 겹쳐** 죽을 때 내는 문구(이슈 #551).
# 전부 브랜치 결함이 아니다 — 워크트리에서 고칠 것이 없고 재등록이 답이다.
_CONTENTION_PATTERNS = (
    "index.lock",
    "Another git process seems to be running",
    "local changes to the following files would be overwritten",
    "Your local changes would be overwritten",
    "untracked working tree files would be overwritten",
)


def _is_contention_error(out, err):
    """`git merge` 실패가 **경합**(다른 git 프로세스·더티 트리와의 순간 겹침)
    인가. 충돌(`CONFLICT`)과 갈라야 한다 — 2026-09-08 큐 415 는 게이트
    워크트리의 `index.lock` 을 `충돌:` 로 보고해 사람에게 없는 충돌을 풀라고
    했다. 실체는 재등록 한 번이다."""
    text = (out or "") + "\n" + (err or "")
    return any(p in text for p in _CONTENTION_PATTERNS)


def _git_merge_retrying_index_lock(repo_path, *args, retries=None, wait=None,
                                   sleep=None, env_extra=None, check=None):
    """`_git(repo_path, "merge", *args)` 인데 **`index.lock` 경합이면 잠깐
    기다렸다 다시 건다**(이슈 #121, 2026-09-01).

    git 은 index.lock 을 만나면 기다리지 않고 즉시 죽는다. 메인 체크아웃의
    index 는 세션 statusline(`git status`)과 Claude 하네스가 0.3초 미만으로
    자주 잡아서, 단발 `git merge` 는 순전히 운으로 실패했다(같은 날 5건 중
    3건 — 브랜치엔 아무 결함이 없는데 수리 세션이 떴다). 보유가 짧으니
    1초씩 몇 번이면 거의 항상 풀린다.

    재시도 전에 `merge --abort` 를 한 번 건다 — 실패가 index 를 **쓰는**
    단계였으면 MERGE_HEAD 가 남아 다음 시도가 "You have not concluded your
    merge" 로 막히고, 시작 단계였으면 abort 는 "no merge to abort" 로 무해하다.
    index.lock 이 아닌 실패(충돌 등)는 그대로 돌려준다 — 재시도해도 같다.

    **스테이지 거절도 재시도한다**(이슈 #1088) — 「local changes … would be
    overwritten」 중 지금 인덱스가 HEAD 와 다른 경우(`_is_staged_refusal`)는
    auto-sync 의 add→commit 사이에 걸린 것이라 기다리면 풀린다. 작업 트리
    미커밋 겹침(스테이지 없음)은 기다려도 같으니 곧장 돌려준다.

    `check` 는 명령을 걸 때마다 바로 앞에서 부른다 — 기다린 뒤에도. 던지면 아무것도 안 올린 채 올라간다."""
    retries = INDEX_LOCK_RETRIES if retries is None else retries
    wait = INDEX_LOCK_WAIT_SEC if wait is None else wait
    sleep = _sleep if sleep is None else sleep
    # env 를 안 줄 땐 키워드를 아예 안 넘긴다 — `_git` 대역(테스트)이 `(path, *args)` 모양이다.
    kw = {"env_extra": env_extra} if env_extra else {}
    if check:
        check()
    rc, out, err = _git(repo_path, "merge", *args, **kw)
    for _ in range(retries):
        if rc == 0 or not (_is_index_lock_error(out, err)
                           or _is_staged_refusal(repo_path, out, err)):
            break
        _git(repo_path, "merge", "--abort")
        sleep(wait)
        if check:
            check()
        rc, out, err = _git(repo_path, "merge", *args, **kw)
    return rc, out, err


# 만든 머지 커밋을 올리기 전에 산 폴더의 끝이 또 움직였을 때(auto-sync 커밋) 새 끝 위에 다시 만드는 횟수.
MERGE_REMAKE = 5


def _make_merge(repo_path, target, msg):
    """산 폴더의 HEAD 와 `target` 을 합친 머지 커밋을 **작업 트리와 인덱스를 안 만지고** 만든다 → (rc, 커밋 sha, err).
    못 만들면 rc != 0 이고 둘째·셋째 칸은 `git merge` 가 내던 문구다(충돌이면 `CONFLICT …`). HEAD 가 이미 `target` 을 담았으면
    (0, "", "") 다.

    `git merge` 가 부르던 문구 훅 둘(`prepare-commit-msg`·`commit-msg`)은 여기서 부른다 — EdgeSquare 가 제목 접두를 거기서 본다.
    `pre-merge-commit` 은 합친 인덱스를 보는 훅이라 부르지 않는다(인덱스가 없다). 큐가 게이트에서 만드는 머지 커밋은 전처럼 그 훅을 탄다."""
    rc, out, err = _git(repo_path, "rev-parse", "HEAD^{commit}", f"{target}^{{commit}}")
    if rc != 0:
        return rc, "", err
    head, tip = out.split()
    rc, _o, err = _git(repo_path, "merge-base", "--is-ancestor", tip, head)
    if rc != 1:
        return rc, "", err
    rc, out, err = _git(repo_path, "merge-tree", "--write-tree", "--name-only", "--messages", head, tip)
    if rc == 1:                                        # 트리, 충돌한 파일들, 빈 줄, 문구
        return rc, (out.partition("\n\n")[2] or out) + "\nAutomatic merge failed", err
    if rc != 0:
        return rc, "", err or out
    tree = out.split("\n", 1)[0]
    with tempfile.TemporaryDirectory(prefix="watchdog-merge-") as d:
        path = os.path.join(d, "MERGE_MSG")
        with open(path, "w", encoding="utf-8") as f:
            f.write(msg + "\n")
        for hook in (("prepare-commit-msg", "--", path, "merge"), ("commit-msg", "--", path)):
            rc, out, err = _git(repo_path, "hook", "run", "--ignore-missing", *hook, env_extra={"GIT_EDITOR": ":"})
            if rc != 0:
                return rc, out, err or f"{hook[0]} 훅이 머지 커밋을 거절했다(rc={rc})"
        # commit-tree 는 `commit.gpgSign` 을 안 본다 — `git merge` 처럼 서명하게 건넨다
        sign = ["-S"] if _git(repo_path, "config", "--type=bool", "commit.gpgSign")[1] == "true" else []
        return _git(repo_path, "commit-tree", *sign, tree, "-p", head, "-p", tip, "-F", path)


def _merge_outside(repo_path, target, msg, env_extra, check=None):
    """산 폴더에 `git merge --no-ff <target> -m <msg>` 를 한 것과 같은 결과를 내되, **거절되면 산 폴더를 한 번도 안 만진다**
    (이슈 #20748). 머지 커밋을 폴더 밖에서 만들고(`_make_merge`) 다 만들어졌을 때만 `--ff-only` 로 올린다.

    산 폴더에서 `git merge --no-ff` 를 부르는 옛 꼴로 되돌리지 마라. 그 명령은 전략이 거절하면(미커밋 변경과 겹침) `stash create`,
    `read-tree --reset -u`, `stash apply` 로 되돌린다. 그 사이 다른 세션이 쓴 줄은 사라지고, 되붙이기가 지면 폴더의 미커밋 변경이
    통째로 빠진다. 충돌이면 충돌 표식을 산 파일에 쓰고 `--abort` 로 되돌린다. fast-forward 는 겹침을 다 본 뒤에만 쓰기 시작한다.
    `merge-tree` 로 미리 보기만 하고 본 머지를 거는 꼴도 안 된다 — 본 뒤에 생긴 겹침이 같은 되돌리기를 부른다.

    만드는 사이 HEAD 가 움직였으면(auto-sync) 새 끝 위에 다시 만든다. 거듭 움직이면 fast-forward 거절을 그대로 돌려준다.

    `check` 는 올리는 명령을 걸 때마다 바로 앞에서 부른다(`_git_merge_retrying_index_lock`) — 만드는 동안은 올리는 것이 없어 안 부른다."""
    kw = {"check": check} if check else {}             # 안 줄 땐 키워드를 안 넘긴다 — 시험 대역이 모른다
    for _ in range(MERGE_REMAKE):
        rc, made, err = _make_merge(repo_path, target, msg)
        if rc != 0:
            return rc, made, err
        if not made:
            return 0, "Already up to date.", ""
        rc, out, err = _git_merge_retrying_index_lock(repo_path, "--ff-only", made, env_extra=env_extra, **kw)
        if rc in (0, 124) or not _ff_refused(out, err):
            break
    return rc, out, err


def dirty_paths(repo_path):
    """미커밋 경로 집합 — 수정·스테이지·untracked 를 모두 센다.
    반환은 (경로집합, None) 또는 실패 시 (None, 사유).

    `-z`(NUL 구분)로 받는다 — 기본 출력은 비ASCII 경로를 8진 이스케이프 +
    큰따옴표로 감싸는데(core.quotepath), 이게 `merge_paths` 의 기본 출력과
    글자 그대로 어긋나 교집합이 조용히 비게 만든다(독립 리뷰 Critical,
    2026-08-20: 한글 파일명이 dirty 이자 머지 대상인데 안 걸림). `-z` 는 이
    인용을 아예 끄고 raw UTF-8 경로를 NUL 로만 나눠 내보내 어긋남의 원인을
    없앤다.

    rename 은 화살표(`R  old -> new`)가 아니다 — 실측(2026-08-20, `git status
    --porcelain -z`로 실제 rename 파일을 만들어 확인): 필드가 둘로 나뉘고
    **새 경로가 먼저(XY 접두 포함), 원래 경로가 다음 필드(접두 없음)** 다.
    화살표 파싱을 걷어내고 이 순서로 다시 짰다.

    `-uall` 도 같은 종류의 어긋남을 막는다(실사고 2026-08-21 이슈 #150):
    기본값(-unormal)은 **통째로 미추적인 디렉토리를 `evi/` 한 줄로 접어** 내는데
    `merge_paths` 는 `evi/README.md` 파일 경로를 내므로 교집합이 조용히 비고,
    precheck 를 통과한 머지가 `git merge` 안에서 "untracked working tree files
    would be overwritten" 로 죽었다. 실측 비용은 0 이다 — 이 저장소 메인
    체크아웃에서 `-uall` 과 기본값이 똑같이 0.05초(무시 대상은 `-uall` 도 안
    펼친다). 이 플래그를 빼지 마라."""
    rc, out, err = _git(repo_path, "status", "--porcelain", "-z", "-uall")
    if rc != 0:
        return None, (f"git status 확인 실패(rc={rc}): {err or '원인 불명'} "
                      "— 메인 체크아웃에서 git status 를 직접 돌려봐라")
    fields = out.split("\0") if out else []
    paths = set()
    i, n = 0, len(fields)
    while i < n:
        line = fields[i]
        i += 1
        if len(line) < 4:
            continue
        xy, path = line[:2], line[3:]
        if "R" in xy or "C" in xy:
            # rename/copy: 이 필드 = XY + 새 경로, 다음 필드 = 원래 경로.
            # 어느 쪽이 겹쳐도 위험하니 둘 다 담는다.
            paths.add(path)
            if i < n and fields[i]:
                paths.add(fields[i])
            i += 1
        else:
            paths.add(path)
    return paths, None


def _ref(row, full=False):
    """이 요청의 브랜치를 git 에 댈 이름(이슈 #20676). 다른 PC 의 것은 거기서 받아 둔 `refs/pc/<PC>/heads/<브랜치>` 다 — 이름이 같은 이 PC 의
    브랜치와 안 섞인다. 이 PC 의 것(`_here`)은 맨 이름이고 `full` 이면 `refs/heads/` 를 붙인다. 이 파일에서 `row["branch"]` 는 사람에게 보이는
    글과 폴더 이름에만 쓴다(그물 `tests/test_far_merge_ref.py`)."""
    if _here(row):
        return merge_predict.ref(row["branch"]) if full else row["branch"]
    return merge_predict.ref(row["branch"], row.get("pc") or mergehome.hub())


def _here(row):
    """그 요청의 브랜치가 이 PC 의 것인가. `pc` 가 빈 행은 관제소의 것이라, 워커가 작업자(저장소의 집)에서 돌면 남의 것이다. 제 이름을 모르는
    작업자에게는 무엇도 제 것이 아니다."""
    me = owner.pc_name()
    return (row.get("pc") or "") == me and (bool(me) or not owner.worker())


def _hook_name(row):
    """머지 훅이 읽을 브랜치 이름. 다른 PC 의 것은 `<PC>:<브랜치>` 다(이슈 #20676) — 훅은 이름으로 이 PC 의 dev 슬롯을 거두는데 여기의 같은 이름은 딴
    브랜치다. 콜론은 브랜치 이름에 못 들어 무엇과도 안 맞는다."""
    return row["branch"] if _here(row) else f'{row.get("pc") or mergehome.hub()}:{row["branch"]}'


def _pc_kw(row):
    """브랜치의 이름을 받는 함수에 함께 줄 PC — 관제소의 행이면 빈 사전이다."""
    return {"pc": row["pc"]} if row.get("pc") else {}


PULL_SEC = 120          # 다른 PC 의 브랜치 하나를 받는 초. 움직일 때마다 모음이 미리 받아 두어 보통은 묻기 한 번이다
BOARD_WAIT_SEC = 20     # 태울 요청을 고르며 남의 받기를 기다리는 초 — 안 태워도 제 차례가 오니 앞장을 오래 안 세운다


def _pull(row, wait=PULL_SEC):
    """다른 PC 의 요청이면 그 브랜치를 지금 거기서 받아 온다(이슈 #20676) → `(받은 끝, 못 받은 까닭, 다시 집어도 같은가)`. 이 PC 의 요청이면
    묻지 않고 `("", "", False)` 다. 워커가 작업자(저장소의 집)에서 돌면 관제소가 날라 준다(`mergehome.fresh`). 까닭이 있으면 받아 둔 옛 끝이 남아 있어도 그것으로 가지 않는다 — 그 PC 가 지금 무엇을 들었는지 모른다.
    닿았고 그 브랜치가 없다는 답만 셋째가 참이다. `wait` 은 같은 저장소의 남의 받기를 기다리는 초다 — 짧으면 큰 저장소를 처음 받는 동안
    게이트한 판을 버린다."""
    pc, branch = row.get("pc") or "", row.get("branch")
    if _here(row):
        return "", "", False
    who = pc or mergehome.HUB_WORD
    import gather
    try:
        sha = mergehome.fresh(_repo_key(row), pc, branch, wait=wait) if owner.worker() else \
            gather.pull(_repo_key(row), pc, branch, sec=PULL_SEC, wait=wait)["sha"]
    except farside.Gone as e:
        return "", f"{BRANCH_ABSENT_HEAD}{branch} — {e.why}. 이미 삭제됐는지, 머지 요청의 브랜치명이 맞는지 확인해라", True
    except farside.Away as e:
        return "", f"{who} 에 닿지 않아 브랜치 {branch} 를 못 받았다{'' if e.why.endswith('닿지 않는다') else f' — {e.why}'}", False
    except farside.Trouble as e:
        return "", f"{who} 에서 브랜치 {branch} 를 못 받았다 — {e.why}", False
    except Exception as e:  # noqa: BLE001 — 무엇으로 졌든 못 받은 것이다
        return "", f"{who} 에서 브랜치 {branch} 를 못 받았다 — {e.__class__.__name__}: {e}", False
    return (sha, "", False) if sha else ("", f"{who} 에서 브랜치 {branch} 를 못 받았다 — 받은 끝을 못 읽었다", False)


def _moved(repo_path, row, tip, far=""):
    """`tip` 을 잰 뒤로 그 요청의 브랜치가 움직였나. `far` 는 원천 PC 에서 방금 받은 끝이다(`_pull`) — 받아 둔 ref 는 그새 다리가 옮길 수 있어
    둘 다 잰 끝이어야 한다."""
    rc, now, _e = _git(repo_path, "rev-parse", "--verify", "--quiet", f"{_ref(row, True)}^{{commit}}")
    return rc != 0 or now != tip or bool(far) and far != tip


def _far_detail(reason, last):
    """브랜치를 못 받은 보류의 글 — 직전 글 `last` 가 이어 온 수를 꼬리로 붙인다."""
    return reason + _tails(*_counts(last), _wait_kept_holds(last))


def _follow_issue(conn, row):
    """그 요청의 브랜치가 이슈와 함께 끊긴 PC 에서 다른 PC 로 옮겨 갔으면 요청도 따라간다 → 지금의 행. 옮기는 쪽(`pcmove._mark`)도 대기하는 요청의 `pc` 를 고친다 — 그 앞에 집은
    것이나 그때 돌던 것을 여기서 맞춘다. 잣대는 거기와 같다: 함께 옮긴 브랜치(`pc_move.more`)만이고, 안 옮긴 브랜치의 요청은 옛 PC 를 기다린다. 옛 PC 는 돌아왔어도 거기의 옮긴
    브랜치는 이제 이슈의 것이 아니다. 거기에 그 뒤의 회차가 떴거나 이슈가 거기로 돌아갔으면 그대로 둔다."""
    pc = row.get("pc") or ""
    if not pc:
        return row
    import teampromote  # 지연 import — 다른 PC 의 요청만 묻는다
    iid = teampromote.promoted_to(conn, row["issue_id"]) or row["issue_id"]        # 요청은 옛 번호로 남고 장부와 회차는 팀 번호를 따라간다
    moves = conn.execute("SELECT pc, to_pc, more FROM pc_move WHERE issue_id=? AND done_at<>'' ORDER BY id DESC", (iid,)).fetchall()
    got = next((m for m in moves if m["pc"] == pc), None)
    if not got or moves[0]["to_pc"] == pc or row["branch"] not in (json.loads(got["more"] or "{}").get("branches") or ()):
        return row
    if conn.execute(f"SELECT 1 FROM issue_session WHERE issue_id=? AND pc=? AND bg_id<>'' AND moved_at='' AND origin IN ({','.join('?' * len(sessguard.BOUND_ORIGINS))}) LIMIT 1",
                    (iid, pc, *sessguard.BOUND_ORIGINS)).fetchone():
        return row
    to = got["to_pc"]
    conn.execute("UPDATE merge_request SET pc=? WHERE id=? AND pc=?", (to, row["id"], pc))
    conn.commit()
    _log(conn, row["issue_id"], f'[머지 이어 감] {row["branch"]} (큐 {row["id"]}) — 이슈가 {pc} 에서 {to or mergehome.HUB_WORD} 로 옮겨 가 브랜치를 거기서 받는다')
    return {**row, "pc": to}


def _unlisted(conn, pc):
    """그 PC 가 등록에서 빠졌나. 못 읽었으면 아니라고 한다 — 기다리는 쪽이다."""
    try:
        return bool(pc) and sessguard.unlisted(conn, pc)
    except sessguard.RegistryError:
        return False


def _end_far(conn, rid, row):
    """등록에서 뺀 PC 의 브랜치를 기다리던 요청을 끝낸다 → `process` 의 결과."""
    pc = row["pc"]
    reason = f"{pc} 가 세션을 받는 PC 로 등록돼 있지 않아 브랜치 {row['branch']} 를 받을 수 없다. 그 브랜치를 다른 PC 에 놓고 다시 등록하거나, {pc} 를 다시 더한 뒤 재시도한다"
    note = _note(row, "머지 실패", reason, about="", gist=f"{pc} 가 등록돼 있지 않아 브랜치를 받을 수 없다 — 다른 PC 에서 다시 등록한다")
    owed = _mark(conn, rid, "failed", reason, note=note)
    _log(conn, row["issue_id"], f'[머지 실패] {row["branch"]} — {reason[:150]}')
    note(owed=owed)
    return False, reason, "failed"


def _hold_far(conn, rid, row, reason, prev_detail):
    """다른 PC 의 브랜치를 못 받은 보류. 등록에서 뺀 PC 면 안 돌아오니 끝낸다(`_end_far`). `HOLD_LIMIT` 에 안 센다 — 그 PC 가 돌아오면 저절로 간다. 뒤에 붙는 까닭은 다시 이을 때마다
    달라지니 알림은 앞머리가 바뀔 때만 낸다."""
    if _unlisted(conn, row.get("pc")):
        return _end_far(conn, rid, row)
    last, note = row["detail"] if prev_detail is _UNSET else prev_detail, None
    if not (last or "").startswith(reason.partition(" — ")[0]):
        pc = row.get("pc") or mergehome.HUB_WORD
        when = "그 PC 가 이어지면 다시 간다" if reason.startswith(f"{pc} 에 닿지 않아") else "다음 차례에 다시 받는다"
        note = _note(row, "머지 보류", reason, about="",
                     gist=f'{pc} 의 브랜치를 못 받아 머지가 보류됐다 — {when}. 안 올릴 것이면 머지 큐에서 취소한다')
    owed = _mark(conn, rid, "approved", _far_detail(reason, last), note=note)
    if note:
        note(owed=owed)
    return False, reason, "held"


def merge_paths(repo_path, base, ref):
    """머지가 건드릴 경로 — base...ref 의 세 점 diff.
    반환은 (경로집합, None) 또는 실패 시 (None, 사유).

    두 점(`base branch`)이 아니라 세 점이다. 두 점은 base 가 앞선 변경까지
    세어, 머지가 안 건드릴 파일을 겹침으로 오인한다.

    `dirty_paths` 와 같은 이유로 `-z` 를 쓴다(비ASCII 경로 인용 어긋남 제거).
    rename 은 실측 결과 화살표도, 필드 분리도 없다 — `--name-only` 는 기본
    rename 탐지가 켜져 있어도 새 경로 한 줄만 낸다(2026-08-20 실측). 그래서
    여기엔 rename 특수 처리가 없다 — rename 쪽 안전은 dirty_paths 의 몫이다."""
    rc, out, err = _git(repo_path, "diff", "--name-only", "-z",
                        f"{base}...{ref}")
    if rc != 0:
        return None, (f"머지 대상 경로 확인 실패(rc={rc}): {err or '원인 불명'} "
                      f"— {base} 와 {ref} 가 공통 조상을 공유하는지 확인해라")
    fields = out.split("\0") if out else []
    return {f for f in fields if f}, None


def hold_paths_reason(spec, base, target):
    """`target` 이 선언의 보류 경로(`[merge] hold_paths`, 이슈 #20114)를 바꾸면 보류 사유, 아니면 빈 글.

    claude-home 의 대화 기록처럼 추적하지 않는 산 파일의 자리다. 무시 파일이라 `dirty_paths` 에도 git 의 덮어쓰기
    거절에도 안 걸려, 그 경로를 더한 브랜치를 머지하면 산 파일이 브랜치 판으로 덮인다(`--no-overwrite-ignore` 도 안
    막는다). 못 재면 통과가 아니라 보류다. 패턴은 git 이 직접 맞춘다 — 파이썬 `fnmatch` 는 `**` 의 뜻이 다르다."""
    globs = spec.get("hold_paths") or ()
    if not globs:
        return ""
    rc, out, err = _git(spec["path"], "diff", "--name-only", "--no-renames", "-z", f"{base}...{target}", "--",
                        *(f":(top,glob){g}" for g in globs))
    if rc != 0:
        return f"보류 경로를 바꿨는지 못 쟀다(rc={rc}): {err or '원인 불명'}"
    hit = sorted(f for f in out.split("\0") if f)
    if not hit:
        return ""
    more = f" 외 {len(hit) - 5}건" if len(hit) > 5 else ""
    return (f"머지하지 않기로 선언한 경로를 브랜치가 바꿨다({', '.join(hit[:5])}{more}) — 머지하면 메인 체크아웃의 산 파일이 "
            f"덮이거나 지워진다. 브랜치에 기준 브랜치({base})를 머지하고 그 파일들을 그쪽과 같게 되돌려 커밋하면 다시 집는다")


FULL_UNKNOWN = "전체 시험을 먼저 받을 요청인지 못 쟀다"        # `full_first_reason` 이 못 쟀을 때의 머리


def full_first_reason(spec, base, ref):
    """`ref` 가 전체 시험을 먼저 받는 까닭(이슈 #20121), 짧은 점검이면 되면 빈 글.

    선언 `[gate.quick]` 의 `full_paths`(git glob)를 바꿨거나, 시험 폴더를 뺀 `*.py` 에서 더하거나 지운 줄이 `full_grep` 에
    걸린 요청이다. 못 재면 전체 시험이다. `--no-renames` 를 빼지 마라 — 스키마 줄이 든 파일을 통째로 옮긴 요청이 안 걸린다."""
    q = spec["quick"]
    looks = (("바꾼 파일", (), [f":(top,glob){g}" for g in q["full_paths"]]),
             ("DB 스키마 줄을 바꾼 파일", (f'-G{q["full_grep"]}',), [":(top,glob)**/*.py", ":(top,exclude,glob)**/tests/**"]))
    for what, grep, paths in looks:
        rc, out, err = _git(spec["path"], "diff", "--name-only", "--no-renames", "-z", *grep, f"{base}...{ref}", "--", *paths)
        if rc != 0:
            return f"{FULL_UNKNOWN}(rc={rc}): {(err or '원인 불명')[:200]}"
        hit = sorted(f for f in out.split("\0") if f)
        if hit:
            return f"{what} {_few(hit)}"
    return ""


def _few(items, n=3):
    """앞의 `n` 개와 남은 수 — 로그와 화면에 싣는 목록."""
    return ", ".join(items[:n]) + (f" 외 {len(items) - n}건" if len(items) > n else "")


def precheck(row):
    """머지 전 안전 확인 — `(사유, terminal)`. 통과는 `(None, False)`.

    DB 를 쓰지 않는다 — 실패해도 큐 상태는 그대로고, 호출자가 이유를 보고
    판단한다. 앞 세 검사(작업 폴더·HEAD·브랜치 존재)도, 뒤 두 검사(미커밋·
    머지 대상 조회)도 전부 실패는 통과가 아니라 거절이다 — 겹침 판정은
    이 함수의 존재 이유라, 조회가 안 됐을 때 "모르니까 통과"로 새면 안전
    장치가 그 자리에서 무력화된다(독립 리뷰 Important, 2026-08-20).

    **`terminal` 은 "다시 집으면 달라지나"를 가른다**(이슈 #165 사각 1).
    거절의 기본값은 False — 사람이 정리하면 풀리는 것들이라 `approved` 로
    되돌려 다음 tick 에 맡긴다. 그런데 **브랜치 부재는 그 전제 밖이다**:
    등록한 이슈가 이미 닫혔으면 아무도 안 풀어 5분마다 영구 재시도하고,
    봉쇄도 알림도 없어 증상이 조용하다(큐 23 이 3일 걸렸다). 그래서 그것만
    True 로 내려 `process` 가 `failed` 로 끝낸다.

    **미등록 저장소도 terminal 이다**(이슈 #170) — 같은 시험을 통과한다.
    체크아웃을 정리해서 풀리는 종류가 아니라 `config.MERGE_REPOS` 에 등재를
    해야 풀리는 것이라, 5분마다 다시 집어봐야 답이 같다.

    새 사유를 더할 땐 기본값(False)을 그대로 두고, "사람이 할 수 있는 일이
    정말로 없나" 가 참일 때만 True 로 올려라 — 반대로 넘치면 상시 수정
    파일 하나가 큐를 죽인다.

    **새 호출부는 반드시 언패킹해라.** 안 하면 안 죽는다 —
    `reason = precheck(row)` 는 그냥 성공하고 `if reason:` 이 통과값
    `(None, False)` 까지 truthy 로 받아 **통과를 보류로 뒤집는다**.
    지금 안전한 근거는 계약이 스스로를 지켜서가 아니라 production 호출부가
    아래 `process` 한 곳뿐이고 그것이 언패킹하기 때문이다(독립 리뷰 I4 —
    "튜플이라 옛 호출부가 즉시 깨진다" 는 첫 판의 서술은 사실과 반대였다)."""
    spec = _spec(row)
    if spec is None:
        return _unknown_repo_reason(row), True
    repo_path = spec["path"]
    rc, out, err = _git(repo_path, "rev-parse", "--is-inside-work-tree")
    if rc != 0 or out != "true":
        return (f"{repo_path} 가 작업 폴더가 아니다({err or out}) — "
                "core.bare 부터 확인해라"), False
    rc, head, err = _git(repo_path, "symbolic-ref", "--short", "HEAD")
    if rc != 0:
        return (f"HEAD 를 못 읽었다({err}) — detached HEAD 이거나 손상됐을 "
                f"수 있다, {repo_path} 에서 git status 로 직접 확인해라"), False
    if head != row["base"]:
        return (f"{repo_path} 가 {head} 에 있다 — {row['base']} 로 옮긴 뒤 "
                "실행해라"), False
    rc, _out, err = _git(repo_path, "rev-parse", "--verify", "--quiet",
                         _ref(row) + "^{commit}")
    if rc == 1:
        # 유일한 terminal — 다시 집어도 같은 답이다(위 docstring).
        # **rc 를 뭉개면 안 된다**(독립 리뷰 I2): `rev-parse --quiet` 는 진짜
        # 부재에만 1 을 낸다. 그 밖의 fatal 은 128, `_git` 타임아웃은 124 인데
        # (`GIT_TIMEOUT_SEC`), 둘 다 "다시 집으면 달라질 수 있는" 것이라
        # terminal 이 아니다. 뭉개면 일시적 실패가 영구 failed 로 떨어지고,
        # 게다가 사유에 "이미 삭제됐는지 확인해라" 라는 **거짓 진단**이
        # 폰 알림과 이슈 로그에 박힌다.
        return (f"{BRANCH_ABSENT_HEAD}{row['branch']} — 이미 삭제됐는지, 머지 "
                "요청의 브랜치명이 맞는지 확인해라"), True
    if rc != 0:
        return (f"브랜치 확인 실패(rc={rc}): {err or '원인 불명'} — "
                f"{row['branch']}"), False
    held = hold_paths_reason(spec, row["base"], _ref(row))
    if held:
        return held, False
    dirty, derr = dirty_paths(repo_path)
    if dirty is None:
        return f"미커밋 목록을 못 읽었다 — {derr}", False
    touched, terr = merge_paths(repo_path, row["base"], _ref(row))
    if touched is None:
        return f"머지 대상 경로를 못 읽었다 — {terr}", False
    overlap = dirty & touched
    if overlap:
        names = ", ".join(sorted(overlap)[:5])
        more = f" 외 {len(overlap) - 5}건" if len(overlap) > 5 else ""
        return (f"미커밋 변경이 머지 대상과 겹친다({names}{more}) — "
                "정리한 뒤 다시 집는다"), False
    # **스테이지된 변경은 겹침과 무관하게 막는다**(2026-09-05 실측, 큐 225 ·
    # 이슈 #349): `git merge`(ort/recursive)는 인덱스가 HEAD 와 다르면 머지가
    # 그 파일을 건드리지 않아도 "Your local changes … would be overwritten"
    # 으로 거절한다(git 2.51 재현). 위 겹침 검사만 보면 precheck 는 통과시키고
    # 머지가 죽어 failed + 수리 세션까지 뜬다 — claude-home 은 auto-sync 가
    # 메인 체크아웃에서 `git add -A` → commit 을 도는 사이(1초 남짓)가 딱
    # 그 창이다. 커밋이 끝나면 풀리는 종류라 held 다(terminal 아님).
    # 게이트 뒤 최종 머지 직전에도 같은 판정을 한 번 더 한다(`_wait_index_clean`,
    # 이슈 #1088) — 여기는 게이트 전이라 게이트가 도는 사이의 스테이지를 못 본다.
    staged, serr = staged_paths(repo_path)
    if staged is None:
        return serr, False
    if staged:
        return _staged_reason(staged), False
    return None, False


def base_is_merged(repo_path, base, ref):
    """브랜치가 현재 base 를 이미 담고 있나 — 참이면 게이트를 생략한다.

    2026-08-20 실측 사고: 큐 등록 시점엔 base 를 담고 있었는데, 사람이 버튼을
    누를 때는 develop 이 전진해 있었다 — 검증 안 된 조합이 나갈 뻔했다. 이
    함수가 "base 가 그새 움직였나"를 판정해 게이트 재실행 여부를 가른다.
    생략해도 저장소가 `[gate.skip_check]` 를 선언했으면 그 짧은 점검은 돈다(이슈 #2285, `run_skip_check`)."""
    rc, _out, _err = _git(repo_path, "merge-base", "--is-ancestor", base,
                          ref)
    return rc == 0


def gate_verdict(spec, text, rc):
    """게이트 출력을 판정한다. (초록?, 한 줄 요약).

    **종료코드만 보면 안 된다** — EdgeSquare 는 `-PrunTests` 를 빼면 gradle 이
    `test SKIPPED` 와 `BUILD SUCCESSFUL` 을 함께 내고, `-PappId` 없이 돌면
    설정 없는 제3의 classpath 로 돈다. 그래서 저장소마다 "출력에 무엇이
    있어야 초록인가"(`spec["gate_marks"]`)를 **전부** 요구한다 — edge 의 세
    줄(test·jsTest·warInitBuild, jsTest 는 2026-09-03 추가)이 그 판정이고,
    claude-home 의 `passed` 도 같은 종류의 매듭이다
    (아무것도 수집 못 한 pytest 는 `passed` 를 안 낸다 — 종료코드만으로는
    "돌긴 돌았나" 를 못 가른다).

    빈 튜플이면 종료코드만 본다 — 그런 저장소를 등록할 땐 "게이트가 실제로
    돌았다" 를 다른 곳에서 보장해야 한다.

    초록인데 재실행으로 넘긴 테스트(`flaky_lines`)가 있으면 요약 끝에 ` · flaky N건 재실행 통과` 를 붙인다(이슈
    #1322). 머리(`게이트 초록(`)는 그대로라 process 의 갈래가 바뀌지 않는다."""
    if rc != 0:
        return False, f"게이트 종료코드 {rc}"
    marks = tuple(spec.get("gate_marks") or ())
    for mark in marks:
        if mark not in text:
            return False, f"게이트 출력에 '{mark}' 이 없다"
    flaky = flaky_lines(text)
    tail = f" · flaky {len(flaky)}건 재실행 통과" if flaky else ""
    if not marks:
        return True, "게이트 초록(종료코드 0)" + tail
    return True, "게이트 초록(종료코드 0 · " + " · ".join(marks) + ")" + tail


# ── flaky 누적(이슈 #1322) ─────────────────────────────────────────────────────
#
# 게이트가 진 테스트를 한 번 더 돌려 넘기면(claude-test `_pytest_lane`) 그 이름이 `[<게이트>] <레인> flaky ·
# <테스트>` 줄로 나온다. 초록 게이트마다 그 줄을 `merge_flaky` 에 적고, 한 테스트가 FLAKY_WINDOW_DAYS 안에
# FLAKY_ISSUE_AT 번 넘어가거나 서로 다른 이슈의 요청 FLAKY_ACROSS_AT 개를 흔들면(이슈 #20837) 이슈를 하나 올린다 — 재실행이 흔들림을
# 덮기만 하면 고칠 차례가 영영 오지 않는다.
# 줄 모양은 게이트 이름을 안 묶는다 — 다른 게이트도 같은 모양을 내면 같은 표에 쌓인다. 줄 끝의 ` · 처음 사유: <한 줄>`
# (이슈 #1973 — 처음 판이 진 까닭, 사람이 게이트 로그에서 읽는다)은 테스트 이름이 아니다. 떼지 않으면 사유가 판마다
# 달라 같은 테스트가 다른 이름으로 쌓이고 문턱에 영영 안 닿는다.
FLAKY_ISSUE_AT = 3
FLAKY_WINDOW_DAYS = 30
FLAKY_ACROSS_AT = flakyfix.ACROSS_AT     # 서로 다른 이슈의 요청 이만큼을 흔들었으면 FLAKY_ISSUE_AT 를 안 기다린다(이슈 #20837)
FLAKY_TAGS = "관제소,머지큐,flaky"
FLAKY_SOURCE = "merge-flaky:{repo}:{test}"      # 이슈 출처 칸(`issue.source`, 유일) — 동시 두 번째 올리기를 막는다
_FLAKY_LINE = re.compile(r"^\[[\w-]+\] (?P<lane>\S+) flaky · (?P<test>\S.*?)(?: · 처음 사유: .*?)?\s*$", re.M)


def flaky_lines(text):
    """게이트 출력의 flaky 줄 → [(레인, 테스트)] — 나온 순서, 같은 쌍은 한 번. 처음 사유 꼬리는 뗀다."""
    return list(dict.fromkeys((m["lane"], m["test"]) for m in _FLAKY_LINE.finditer(text or "")))


def _flaky_since(now=None):
    t = (now or dt.datetime.now()) - dt.timedelta(days=FLAKY_WINDOW_DAYS)
    return t.strftime("%Y-%m-%dT%H:%M:%S")


def _record_flaky(conn, row, flaky):
    """초록 게이트가 재실행으로 넘긴 테스트를 적고 문턱을 넘은 테스트에 이슈를 올린다 → 올린 이슈 번호 목록.
    **예외를 흘리지 않는다** — 기록은 덤이라 이것 때문에 머지가 서면 안 된다(`_record_commits` 와 같은 계약)."""
    raised = []
    try:
        # 꼴 고르기도 try 안이다 — 대역이 꼴 밖이어도 머지를 세우지 않는다.
        flaky = [(str(l), str(t)) for l, t in (flaky or ())]
        if not flaky:
            return []
        repo = _repo_key(row)
        for lane, test in flaky:
            tracker.merge_flaky_add(conn, row["id"], repo, lane, test)
        since = _flaky_since()
        for test in dict.fromkeys(t for _l, t in flaky if gatefail.is_test(t)):      # 레인 하나나 「못 읽음」을 고치라는 이슈는 맡을 사람이 없다
            iid = _raise_flaky_issue(conn, row, repo, test, since)
            if iid:
                raised.append(iid)
    except Exception as e:  # noqa: BLE001 — 기록 실패가 머지 결과를 오염시키면 안 된다
        # 행은 `sqlite3.Row` 일 수 있다(`.get` 이 없다) — 이 줄이 다시 던지면 위 계약이 무너진다.
        try:
            rid = row["id"]
        except Exception:  # noqa: BLE001
            rid = "?"
        print(f"[merge_worker] flaky 기록 실패(요청 {rid}): {type(e).__name__}: {e}",
              file=sys.stderr, flush=True)
    return raised


def _raise_flaky_issue(conn, row, repo, test, since):
    """그 테스트가 창 안에서 FLAKY_ISSUE_AT 번이나 서로 다른 이슈 FLAKY_ACROSS_AT 개에 닿았고 열린 이슈가 없으면 하나 올린다 → 번호 또는 None.
    앞 이슈가 있으면 그 일이 끝난 때(`flakyfix.fixed_at`) 뒤의 흔들림만 센다 — 고침이 들어가는 사이에 돈 게이트로 새 이슈가 열리지 않게(이슈 #20837)."""
    prev, span = flakyfix.owner_of(conn, repo, test), f"최근 {FLAKY_WINDOW_DAYS}일에"
    if prev is not None:
        fixed = flakyfix.fixed_at(conn, repo, test, prev)
        if fixed is None:
            return None
        if fixed > since:
            since, span = fixed, f"{fixed[:16].replace('T', ' ')} 뒤로"
    g = next(iter(tracker.merge_flaky_since(conn, since, repo=repo, test=test)), None)
    if g is None or (g["n"] < FLAKY_ISSUE_AT and len(g["issues"]) < FLAKY_ACROSS_AT):
        return None
    hit = (f"{FLAKY_WINDOW_DAYS}일 안 {FLAKY_ISSUE_AT}번" if g["n"] >= FLAKY_ISSUE_AT
           else f"서로 다른 이슈의 요청 {FLAKY_ACROSS_AT}개")
    # 큐 번호에 `#` 를 붙이지 않는다 — 이슈 본문의 `#N` 은 이슈 번호로 이어진다(`ui.link_refs`).
    ids = ", ".join(str(i) for i in g["mr_ids"])
    shaken = ", ".join(f"#{i}" for i in g["issues"])
    body = (f"머지 게이트가 진 테스트를 한 번 더 돌려 넘긴 일이 {span} {g['n']}번이다"
            f"(문턱: {hit}, 이슈 #1322·#20837).\n\n"
            f"- 테스트: `{test}`\n- 레인: {g['lanes']}\n- 저장소: {repo}\n- 횟수: {g['n']}\n"
            f"- 흔들린 요청의 이슈: {shaken}\n"
            f"- 머지 큐 번호: {ids}(각 요청의 게이트 로그 `/merge/<번호>/log`)\n\n"
            + (f"앞 이슈 #{prev} 가 닫힌 뒤 다시 흔들렸다 — 거기 적힌 까닭부터 읽어라.\n" if prev is not None and tracker.get(conn, prev) is not None else "")
            + "재실행이 흔들림을 덮고 있다 — 그 테스트를 고치거나 흔들리는 까닭을 적어라. 이 이슈가 열려 있는 동안에는 이 테스트의 "
            "이슈를 더 올리지 않는다. 닫은 뒤 다시 문턱에 닿으면 새 이슈가 열린다.")
    # 출처 칸은 유일해서 앞 이슈 번호를 붙인다 — 다시 여는 이슈가 앞 것과 안 부딪친다
    source = FLAKY_SOURCE.format(repo=repo, test=test) + (f"@{prev}" if prev is not None else "")
    # 저장소 태그(이슈 #2005, 머리는 `repos.REPO_TAG_PREFIX`) — 그 흔들림을 본 게이트의 저장소다. 고칠 세션이
    # site 기본 저장소가 아니라 거기서 뜬다.
    tags = tracker.norm_tags(f"{FLAKY_TAGS},repo:{repo}") if repo else FLAKY_TAGS
    iid = tracker.create(conn, f"flaky 테스트 반복 — {test}"[:200], body=body, tags=tags, size="S",
                         source=source,
                         # 출처(이슈 #619 A2) — 사람 손 없이 머지 워커가 연 이슈다.
                         src=("batch", f"머지 워커 flaky 집계(요청 {row['id']})"))
    if iid is None:
        # 같은 출처의 이슈가 이미 있다 — 동시에 다른 부름이 먼저 올렸거나, 표 기록 전에 죽은 판이 남겼다. 그 이슈를
        # 표에 잇는다(안 이으면 화면의 이슈 칸이 영영 빈다). 새로 올린 것은 아니므로 None 이다.
        r = conn.execute("SELECT id FROM issue_task WHERE source=? ORDER BY id LIMIT 1", (source,)).fetchone()
        if r is not None:
            tracker.merge_flaky_issue_set(conn, repo, test, r[0])
        return None
    tracker.merge_flaky_issue_set(conn, repo, test, iid)
    _log(conn, row["issue_id"], f"[flaky] {test} — 최근 {FLAKY_WINDOW_DAYS}일 {g['n']}번, 이슈 #{iid} 를 올렸다")
    return iid


def _worktree_for(repo_path, branch, listing=None):
    """브랜치가 체크아웃된 워크트리 경로 — 없으면 None. `listing` 은
    `git worktree list --porcelain` 출력을 미리 받아 둔 것(스윕이 저장소당
    한 번만 치려고 넘긴다).

    `git worktree list --porcelain` 은 `branch refs/heads/<name>` 처럼
    풀네임(refs/heads/ 접두)을 낸다. 브리프 원안은 `rsplit("/", 1)[-1]` 로
    마지막 세그먼트만 비교했는데, 이 저장소엔 슬래시가 든 브랜치명이 실재해서
    (`feat/mode-classification`) 그 비교가 어긋난다 — `mode-classification` 을
    찾으면 `feat/mode-classification` 워크트리에 잘못 매치되고,
    `feat/mode-classification` 을 찾으면 마지막 세그먼트만 남은 값과 비교돼
    아예 매치가 안 된다. `refs/heads/` 접두만 벗기고 나머지 전체를 그대로
    비교해야 한다(2026-08-20 실측, task-4-report.md 참조)."""
    if listing is None:
        rc, out, _err = _git(repo_path, "worktree", "list", "--porcelain")
        if rc != 0:
            return None
    else:
        out = listing
    path = None
    prefix = "refs/heads/"
    for line in out.splitlines():
        if line.startswith("worktree "):
            path = line.split(" ", 1)[1]
        elif line.startswith("branch ") and path:
            ref = line.split(" ", 1)[1]
            name = ref[len(prefix):] if ref.startswith(prefix) else ref
            if name == branch:
                return path
    return None


def _cleanup_temp_worktree(repo_path, temp):
    """게이트가 만드는 임시 워크트리(`_gate-`·`_skip-`·`_base-<branch>`)를 지운다 — 등록이 있든 없든, 디렉터리가
    있든 없든 조용히 넘어간다(2026-08-20 독립 리뷰 Important round 1: `worktree
    add` 가 post-checkout 훅 실패 등으로 등록은 마친 채 비영코드를 낼 수 있다.
    임시 경로가 브랜치마다 고정이라, 이 등록이 남으면 다음 시도부터
    "already exists" 로 영구 봉쇄된다). `git worktree remove` 가 실패해도
    디렉터리가 남아있으면 강제로 지우고, `prune` 으로 등록 잔재까지 정리한다.

    **`-f` 를 두 번 준다**(이슈 #1980) — 시간 초과로 죽은 `worktree add` 는 등록에
    `locked`(사유 `initializing`)를 남긴다. `--force` 한 번은 잠금에 막히고 `prune` 은 잠긴
    등록을 안 지워, 디렉터리 없는 잠긴 등록이 그 브랜치의 다음 `add` 를 영영 막았다.
    대상은 워커가 고른 그 세 고정 경로뿐이라 남의 잠금을 풀 일이 없다."""
    _git(repo_path, "worktree", "remove", "-f", "-f", temp)
    if os.path.isdir(temp):
        shutil.rmtree(temp, ignore_errors=True)
    _git(repo_path, "worktree", "prune")


def _as_text(v):
    if v is None:
        return ""
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else v


def _save_gate_log(rid, text):
    """spec 4-1 — rid 없는 호출(테스트·손 실행)은 안 쓴다. 실패는 gatelog 가 삼킨다."""
    if rid is not None:
        _tell_log(rid, text, gatelog.write(rid, text))


def _tell_log(rid, text=None, wrote=True):
    """작업자에서 도는 게이트의 로그가 어느 PC 에 있고 끝 글이 무엇인지 행에 적는다 — 화면은 상태보다 늦게 오는 로그를 이것으로 기다린다(이슈 #20676)."""
    if rid is not None and owner.worker():
        _progress_conn(None, lambda c: tracker.merge_req_set_log(c, rid, gatelog.mark(owner.pc_name(), text, wrote)))


def _forget_log(conn, row):
    """집(관제소)에서 다시 도는 행에 남은 작업자의 `gate_log` 를 지운다 — 옛 파일로 새 로그의 끝을 가리지 않게."""
    if row.get("gate_log") and not owner.worker():
        try:
            tracker.merge_req_set_log(conn, row["id"], "")
        except Exception as e:  # noqa: BLE001 — 집은 요청을 `running` 으로 남기고 죽지 않게
            print(f"[merge_worker] 옛 게이트 로그 표지를 못 지웠다: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


# ── 원격 게이트(이슈 #803, spec 9.2) ─────────────────────────────────────────
#
# 원격 클라이언트(관제소 `bin/pc-run esq-test --priority merge …`)는 스스로 로컬로
# 폴백하지 않는다. esq-test 의 0·1·2 는 그대로 돌려주고, 그 밖은 모두 69 와 인프라 끝 줄
# `PC-RUN 인프라 실패 — <사유>. 빨강이 아니다. …` 이다. 69 는 빨강이 아니라
# 보류다. 보류는 `보류:` 요약으로 process 에 가서 행을
# approved 로 되돌리고(다음 tick 에 다시 집는다), 세 번 연속이면 경합으로 내린다.

# 게이트 명령이 제 시한(`bin/esq-test --timeout`, `bin/claude-test` 의 pytest 레인 시한)에 스스로 끊긴 종료코드 — 타워가 바빠 못 끝낸 것이지 빨강이 아니라 보류한다
# (이슈 #2596, 7일에 네 번 이 갈래로 큐가 섰다). 로그에 진 시험이 있어도 글자로 가르지 않는다 — 진짜 실패면 끝까지 돈 다음 판이
# 1 로 드러낸다. 문안에 초를 넣지 마라: 문안이 같아야 다시 알리지 않는다(`_hold_next`). PC 에서 난 것은 `pcrun.ended` 가 69 로 바꾼다.
GATE_LATE_RC = 124
GATE_LATE_HOLD = "보류: 로컬 게이트가 제 시한에 끊겼다(종료코드 124, 시험 실패로 치지 않는다)"


def _remote_reason(text, rc):
    """원격 클라이언트 출력의 마지막 비지 않은 줄에서 사유를 뽑는다. 없으면 종료코드."""
    last = next((ln.strip() for ln in reversed((text or '').splitlines()) if ln.strip()), '')
    head = next((h for h in _INFRA_PREFIXES if last.startswith(h)), None)
    if head:
        last = _INFRA_TAIL.sub('', last[len(head):])
    return (last or '클라이언트 종료코드 %s' % rc)[:200]


def _next_hold(prev_detail, summary):
    """'보류: …' 요약과 직전 detail → (k, 사유, 직전 사유 또는 None). k 는 이번이 몇 번째 연속 보류인가."""
    reason = summary[len('보류:'):].strip()
    m = _HOLD_RE.match(prev_detail or '')
    if m:
        return int(m.group(1)) + 1, reason, m.group(2)
    k = _wait_kept_holds(prev_detail)
    if k:
        return k + 1, reason, None                     # 대기는 계수를 늘리지도 지우지도 않는다(이슈 #1527)
    return 1, reason, None


# `대기:` detail 이 직전 연속 보류 횟수를 실어 나르는 꼬리(이슈 #1527) — 대기는 보류가 아니라 계수를 늘리지 않지만,
# detail 을 덮으므로 꼬리가 없으면 다음 보류가 1 부터 다시 센다(보류·대기가 번갈면 HOLD_LIMIT 에 영영 안 닿는다).
# `보류(` 모양을 쓰지 않는다 — 대기 detail 이 보류로 읽히면 안 된다.
_WAIT_HOLDS_RE = re.compile(rf' · 보류 ([0-9]+)/{HOLD_LIMIT} 유지\Z')


def _wait_kept_holds(detail):
    """detail 이 이어 온 연속 보류 횟수 — `보류(k/N):` 면 k, 꼬리 달린 `대기:`·못 받은 보류면 그 k, 아니면 0."""
    detail = detail or ''
    m = _HOLD_RE.match(detail)
    if m:
        return int(m.group(1))
    if _carries(detail):
        m = _WAIT_HOLDS_RE.search(detail)
        if m:
            return int(m.group(1))
    return 0


def _foreign_client_warning(spec):
    """`[gate.remote]` 의 client 가 `PCRUN_CLIENT` 가 아니면 게이트 로그에 적을 경고 한 줄(끝 개행 포함), 아니면 빈 문자열.
    선언 오류가 아니다 — fork 저장소가 옛 클라이언트(`bin/remote-run`)를 아직 선언해도 큐는 선다. 원격 없이 이 머신에서 돈다."""
    remote = spec.get("remote")
    if not remote or remote.get("client") == PCRUN_CLIENT:
        return ""
    return (f"머지 워커: [gate.remote] client `{remote.get('client')}` 는 지원하지 않는다"
            f"(`{PCRUN_CLIENT}` 만 쓴다) — 원격 없이 이 머신에서 게이트를 돈다\n")


def _remote_enabled(spec, gate_root):
    """원격 게이트가 켜졌나 — 셋이 모두 참이어야 한다. spec 에 `remote` 가 있고 그 client 가 `PCRUN_CLIENT` 이고,
    게이트 워크트리(M 의 트리)에 클라이언트가 실행 파일로 있고, 끄기 표지(`config.PCRUN_OFF`)가 없다. 트리에 클라이언트가
    없으면 지금처럼 로컬로 돈다 — 그래서 저장소 쪽이 머지되는 순간 원격이 저절로 켜진다. 다른 client 는 켜지 않는다
    (`_foreign_client_warning` 이 로그에 한 줄 남긴다)."""
    remote = spec.get("remote")
    if not remote or remote["client"] != PCRUN_CLIENT:
        return False
    client = os.path.join(gate_root, remote["client"])
    if not (os.path.isfile(client) and os.access(client, os.X_OK)):
        return False
    return not os.path.exists(config.PCRUN_OFF)


def _killpg(pgid, sig):
    try:
        os.killpg(pgid, sig)
    except ProcessLookupError:
        pass                                           # 그룹이 이미 비었다


def _run_remote_client(argv, cwd, t0, budget=None, env=None):
    """원격 클라이언트를 제 세션(프로세스 그룹)으로 띄워 게이트 예산 안에서 기다린다 →
    (출력, rc). 예산은 `budget`(호출자가 `gate_budget(spec)` 을 넘긴다), 없으면 `GATE_TIMEOUT_SEC` 다 —
    `_remote_gate` 의 남은 예산과 같은 값이어야 매달린 클라이언트를 끊은 뒤 보류로 접힌다(이슈 #1456).

    `subprocess.run(…, timeout=)` 을 쓰지 않는 이유: 시한에 곧장 SIGKILL 이라 클라이언트가
    원격 실행을 취소하지 못한다. 그래서 예산에 닿으면 그룹째 SIGTERM 을 보내 취소할 틈을
    주고, `REMOTE_KILL_GRACE_SEC` 뒤에도 살아 있으면 그룹째 SIGKILL 한다(클라이언트가
    띄운 ssh·git 자식까지 거둔다). 그때 rc 는 69 로 보고, 멈춘 사정을 끝 줄로 덧붙인다 —
    그 줄이 없으면 사유가 「클라이언트 종료코드 69」 라는 사실 아닌 말이 된다.

    출력은 한 파이프다(stderr 를 stdout 으로). 143 에서 받은 로그 본문이 그대로 지나가므로
    UTF-8 이 아닌 바이트는 대체 문자로 읽는다(예외로 새면 행이 보류가 아니라 크래시가 된다).
    띄우지도 못하면 69 다 — 빨강이 아니다."""
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace",
                             start_new_session=True)
    except OSError as e:
        return (f"머지 워커: 원격 클라이언트를 띄우지 못했다 — "
                f"{e.__class__.__name__}: {e}\n"), 69
    if budget is None:
        budget = GATE_TIMEOUT_SEC
    try:
        out, _err = p.communicate(timeout=max(1, budget - (_clock() - t0)))
        return out or "", p.returncode
    except subprocess.TimeoutExpired:
        pass
    sig = signal.SIGTERM
    _killpg(p.pid, sig)
    try:
        out, _err = p.communicate(timeout=REMOTE_KILL_GRACE_SEC)
    except subprocess.TimeoutExpired:
        sig = signal.SIGKILL
        _killpg(p.pid, sig)
        out, _err = p.communicate()
    out = out or ""
    if out and not out.endswith("\n"):
        out += "\n"
    return (out + f"머지 워커: 원격 클라이언트가 게이트 예산({budget}초) 안에 "
            f"끝나지 않아 {sig.name} 로 멈췄다\n"), 69


# 도는 게이트의 받은 줄을 받는 자리(이슈 #1328 D5) — `_local_gate` 가 걸고 `_run_gate_cmd` 가 읽는다. 인자가 아니라
# contextvar 인 이유: 테스트가 `_run_gate_cmd` 를 (argv, cwd, env, timeout) 꼴 가짜로 덮는다 — 인자를 늘리면 그 가짜들이
# 깨진다. 가짜로 덮이면 덧붙임이 없을 뿐이고, 단계는 끝난 뒤 최종 파일로 다시 잰다(`_live_end`).
_LIVE = contextvars.ContextVar("merge_gate_live", default=None)
# 한 게이트 실행의 표지 — `run_gate` 가 걸고 `_judge` 가 판정한 출력을 적는다.
_GATE_STATE = contextvars.ContextVar("merge_gate_state", default=None)
# 도는 동안 받은 줄을 단계 사건으로 옮기는 간격(초) — 화면 갱신(4초, 결정 14)보다 촘촘하면 된다.
GATE_POLL_SEC = 0.5


def _run_gate_cmd(argv, cwd, env, timeout):
    """게이트 명령을 제 세션(프로세스 그룹)으로 띄워 시한 안에서 기다린다 → CompletedProcess.

    `subprocess.run(timeout=)` 을 쓰지 않는 이유(이슈 #823): 시한에 직계 자식(bash)만 SIGKILL
    이라 그 아래 `timeout … gradle` 은 산 채로 남는데, 호출자는 돌아오자마자 `heavy.lock` 을
    놓으므로 다음 로컬 실행이 그 gradle 과 겹친다. 그래서 시한이면 그룹째 SIGTERM 을 보내고
    `REMOTE_KILL_GRACE_SEC` 뒤에도 살아 있으면 그룹째 SIGKILL 한 뒤에 TimeoutExpired 를 낸다
    (`_run_remote_client` 와 같은 순서). 그때의 output·stderr 는 거둘 때까지 읽은 글이다.
    UTF-8 이 아닌 바이트는 대체 문자로 읽고, 띄우지 못하면 OSError 그대로다(호출자가 red 로
    접는다). 테스트는 이 이름을 가짜로 덮는다.

    **읽는 대로 흘린다**(이슈 #1328 D5) — stdout·stderr 를 스레드 둘이 줄 단위로 읽고, `_LIVE` 가 걸려 있으면 받은
    줄을 게이트 로그에 덧붙이고 단계 표지를 읽는다(`_GateLive`). 돌려주는 output·stderr 는 예전처럼 따로 모은
    두 글이다 — 판정 글(stdout+stderr 이어 붙임)은 바뀌지 않는다."""
    live = _LIVE.get()
    p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, errors="replace", env=env, start_new_session=True)
    bufs = ([], [])

    def pump(pipe, buf):
        try:
            for line in iter(pipe.readline, ""):
                buf.append(line)
                if live is not None:
                    live.feed(line)                    # 던지지 않는다(`_GateLive.feed`)
        except (OSError, ValueError):
            pass                                       # 파이프가 닫혔다 — 모은 만큼이 출력이다

    threads = [threading.Thread(target=pump, args=(p.stdout, bufs[0]), name="gate-out", daemon=True),
               threading.Thread(target=pump, args=(p.stderr, bufs[1]), name="gate-err", daemon=True)]
    for t in threads:
        t.start()
    deadline = time.monotonic() + timeout
    busy = True
    try:
        while True:
            busy = p.poll() is None or any(t.is_alive() for t in threads)
            left = deadline - time.monotonic()
            if not busy or left <= 0:
                break
            try:
                p.wait(timeout=min(GATE_POLL_SEC, left))
            except subprocess.TimeoutExpired:
                pass
            else:
                for t in threads:                     # 끝났다 — 파이프에 남은 줄을 다 읽게 둔다
                    t.join(min(GATE_POLL_SEC, max(0.0, deadline - time.monotonic())))
            if live is not None:
                live.drain()
    except BaseException:
        # 워커 자신이 신호나 예외로 빠지는 길이다. 그룹을 거두지 않으면 gradle 이 남는다.
        _killpg(p.pid, signal.SIGKILL)
        p.wait()
        raise
    if busy:
        _killpg(p.pid, signal.SIGTERM)
        try:
            p.wait(timeout=REMOTE_KILL_GRACE_SEC)
        except subprocess.TimeoutExpired:
            _killpg(p.pid, signal.SIGKILL)
            p.wait()
        for t in threads:
            t.join(REMOTE_KILL_GRACE_SEC)
        if any(t.is_alive() for t in threads):
            # 직계는 TERM 에 끝났는데 TERM 을 무시하는 자손이 파이프를 쥐었다 — 그대로 닫으면 그 자손이 끝날 때까지 함께 멈춘다(이슈 #20631)
            _killpg(p.pid, signal.SIGKILL)
            for t in threads:
                t.join(REMOTE_KILL_GRACE_SEC)
    else:
        p.wait()
    for pipe in (p.stdout, p.stderr):
        try:
            pipe.close()
        except OSError:
            pass
    if live is not None:
        live.drain()
    out, err = "".join(bufs[0]), "".join(bufs[1])
    if busy:
        raise subprocess.TimeoutExpired(argv, timeout, output=out, stderr=err)
    return subprocess.CompletedProcess(argv, p.returncode, out, err)


# ── 머지 진행 기록(이슈 #1328 D1·D2) ──────────────────────────────────────────────
#
# 요청마다 네 시각(집음·게이트 시작·게이트 끝·끝남)과 단계 사건을 `merge_progress`·`merge_stage` 에 남긴다. 화면
# (`merge_progress.py`)이 경과·예상·단계 칸을 그린다. **기록은 머지를 바꾸지 않는다** — DB 오류는 삼키고 한 줄 남긴다.

# 진행 시각의 벽시계 — 테스트가 이 이름을 덮어 시각을 고정한다(예산 시계 `_clock` 과 따로다).
_wall = time.time
_STAGE_SEQ_PREP, _STAGE_SEQ_UPLOAD = 0, 1000


def _ts(t):
    return None if t is None else time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t))


def _progress_conn(conn, fn):
    """진행 기록 한 번 — `conn` 이 없으면 짧게 연다."""
    own = conn is None
    try:
        c = tracker.connect() if own else conn
    except Exception:  # noqa: BLE001 — 진행 기록은 머지를 바꾸지 않는다(이슈 #1328 리뷰)
        return
    try:
        fn(c)
    except Exception as e:  # noqa: BLE001 — 기록 코드의 버그도 초록 게이트 뒤 머지를 끊지 않게
        print(f"[merge_worker] 진행 기록 실패: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)
    finally:
        if own:
            c.close()


def _progress_pick(conn, rid):
    """워커가 집었다 — 지난 처리의 진행을 비우고 집은 때와 「준비」를 연다(결정 9: 경과·보통의 시작)."""
    now = _ts(_wall())

    def go(c):
        tracker.merge_progress_reset(c, rid, now)
        tracker.merge_stage_put(c, rid, gate_stages.PREP, seq=_STAGE_SEQ_PREP, started_at=now, result="run")
    _progress_conn(conn, go)


def _progress_gate_start(rid, profile, where):
    """게이트 명령 예산이 시작했다(머지 커밋 M 을 만든 뒤) — 20분 시한의 시작. 「준비」를 닫는다."""
    now = _ts(_wall())

    def go(c):
        tracker.merge_progress_set(c, rid, gate_start_at=now, gate_where=where, gate_profile=profile)
        tracker.merge_stage_put(c, rid, gate_stages.PREP, seq=_STAGE_SEQ_PREP, ended_at=now, result="done")
    _progress_conn(None, go)


def _progress_skip(conn, rid):
    """게이트를 건너뛰었다(D7) — 「준비」를 닫고 「올리기」를 연다."""
    now = _ts(_wall())

    def go(c):
        tracker.merge_progress_set(c, rid, gate_skipped=1)
        tracker.merge_stage_put(c, rid, gate_stages.PREP, seq=_STAGE_SEQ_PREP, ended_at=now, result="done")
        tracker.merge_stage_put(c, rid, gate_stages.UPLOAD, seq=_STAGE_SEQ_UPLOAD, started_at=now, result="run")
    _progress_conn(conn, go)


def _stage_fields(s):
    return {"seq": s["seq"] + 1, "lane": int(bool(s["lane"])), "started_at": _ts(s["started"]),
            "ended_at": _ts(s["ended"]), "result": s["result"], "log_offset": s["offset"]}


def _write_stages(c, rid, parser, drop=()):
    for s in parser.ordered():
        tracker.merge_stage_put(c, rid, s["name"], commit=False, **_stage_fields(s))
    tracker.merge_stage_drop(c, rid, [n for n in drop if n not in parser.stages], commit=False)
    c.commit()


def _progress_gate_end(rid, parser, ok, *, timed_out=False, drop=()):
    """게이트 명령이 끝났다 — 단계 사건을 최종 값으로 쓰고 게이트 끝 시각·판정을 적는다. 초록이면 「올리기」를 연다."""
    now = _ts(_wall())

    def go(c):
        _write_stages(c, rid, parser, drop)
        tracker.merge_progress_set(c, rid, gate_end_at=now, gate_ok=int(bool(ok)), gate_timeout=int(bool(timed_out)),
                                   verdict_offset=parser.verdict_offset)
        if ok:
            tracker.merge_stage_put(c, rid, gate_stages.UPLOAD, seq=_STAGE_SEQ_UPLOAD, started_at=now, result="run")
    _progress_conn(None, go)


def _progress_finish(conn, rid, state):
    """머지됨·실패로 끝났다 — 끝 시각을 적고 아직 도는 단계(대개 「올리기」)를 닫는다(머지됨이면 끝남, 아니면 실패)."""
    now = _ts(_wall())

    def go(c):
        tracker.merge_progress_set(c, rid, finished_at=now)
        res = "done" if state == "merged" else "fail"
        for s in tracker.merge_stages_map(c, [rid]).get(rid, []):
            if s["result"] == "run":
                tracker.merge_stage_put(c, rid, s["name"], commit=False, ended_at=s["ended_at"] or now, result=res)
        c.commit()
    _progress_conn(conn, go)


class _GateLive:
    """로컬 게이트가 도는 동안 받은 줄 — 게이트 로그에 덧붙이고(D5) 단계 표지를 읽어 사건으로 옮긴다(D2).

    `feed` 는 읽는 스레드 둘이 부른다: 받은 때(`_wall`)를 찍고 잠금 안에서 파일에 덧붙여 그 줄의 바이트 위치를 얻는다.
    파싱과 DB 쓰기는 `drain` 이 기다리는 스레드 하나에서만 한다(sqlite 접속을 스레드 사이에 나누지 않는다). 받은
    파일은 stdout·stderr 를 받은 차례대로 섞은 글이고, 게이트가 끝나면 `_save_gate_log` 가 예전대로 stdout+stderr
    를 이은 글로 덮는다 — 그때 단계 위치는 최종 파일로 다시 잰다(`_live_end`)."""

    def __init__(self, rid, head, profile):
        self.rid, self.head, self.profile = rid, head, profile
        self._dead = False
        self.parser = gate_stages.StageParser(profile)
        self.parser.begin(_wall(), len(head.encode("utf-8", "replace")))
        self._lock = threading.Lock()
        self._q = queue.SimpleQueue()
        self._pos = len(head.encode("utf-8", "replace"))
        self._f = gatelog.open_live(rid, head)
        _tell_log(rid)
        self._written = set()
        self._sig = None
        self.drain(force=True)

    def feed(self, line):
        try:
            self._feed(line)
        except Exception as e:  # noqa: BLE001 — 받은 줄 기록이 게이트 출력 모으기를 끊으면 안 된다
            self._broken(e)

    def _broken(self, e):
        if not self._dead:
            self._dead = True
            print(f"[merge_worker] 진행 기록을 멈춘다(요청 {self.rid}): {e.__class__.__name__}: {e}",
                  file=sys.stderr, flush=True)

    def _feed(self, line):
        if self._dead:
            return
        t = _wall()
        data = line.encode("utf-8", "replace")
        with self._lock:
            off = self._pos
            if self._f is not None:
                try:
                    self._f.write(data)
                    self._f.flush()
                except (OSError, ValueError):
                    self._f = None                    # 덧붙이기 실패는 머지를 바꾸지 않는다 — 끝의 덮어쓰기가 정본이다
            self._pos += len(data)
        self._q.put((line, off, t))

    def drain(self, force=False):
        """받은 줄을 파싱해 단계 사건을 적는다. 던지지 않는다 — 파서가 깨져도 게이트와 판정은 그대로 간다."""
        if self._dead:
            return
        try:
            self._drain(force)
        except Exception as e:  # noqa: BLE001
            self._broken(e)

    def _drain(self, force):
        while True:
            try:
                line, off, t = self._q.get_nowait()
            except queue.Empty:
                break
            self.parser.feed(line, off, t)
        sig = tuple((s["name"], s["started"], s["ended"], s["result"], s["offset"]) for s in self.parser.ordered())
        if (force or sig != self._sig) and self.profile:
            drop = self._written - set(self.parser.stages)
            _progress_conn(None, lambda c: _write_stages(c, self.rid, self.parser, drop))
            self._written = set(self.parser.stages)
            self._sig = sig

    def close(self):
        with self._lock:
            f, self._f = self._f, None
        if f is not None:
            try:
                f.close()
            except OSError:
                pass


def _live_end(live, head, text, ok, timed_out=False):
    """로컬 게이트가 끝났다 — 받은 시각과 최종 파일에서 다시 잰 위치를 합쳐 적는다(`gate_stages.merge`)."""
    if live is None:
        return
    live.close()
    live.drain()
    try:
        final = gate_stages.parse_text(live.profile, text, len(head.encode("utf-8", "replace")))
        merged = gate_stages.merge(live.parser, final, ok, _wall(), timed_out)
    except Exception as e:  # noqa: BLE001 — 기록은 판정을 바꾸지 않는다
        live._broken(e)
        merged = gate_stages.StageParser(live.profile)
    _progress_gate_end(live.rid, merged, ok, timed_out=timed_out, drop=live._written)


def _start_live(rid, head, spec):
    """`_GateLive` 를 연다 — 못 열면(파서·파일 오류) None 이고 게이트는 예전처럼 돈다."""
    try:
        return _GateLive(rid, head, gate_stages.profile_of(spec.get("gate")))
    except Exception as e:  # noqa: BLE001
        print(f"[merge_worker] 받은 줄 기록을 못 열었다(요청 {rid}): {e.__class__.__name__}: {e}",
              file=sys.stderr, flush=True)
        return None


# 게이트 자식에게 넘기지 않는 변수 — 콘솔의 플러그인 설정이다(판 B 머지 전 리뷰 Critical). 워커는
# 콘솔 환경의 `WATCHDOG_*` 를 물려받는데(`merge_queue._SPAWN_ENV_PREFIXES`), 배포 뒤 콘솔의
# `WATCHDOG_PLUGIN_PATH` 는 tests/ 가 없는 개인 플러그인 배포 사본이다. 게이트가 그 값을
# 받으면 브랜치의 플러그인 대신 배포본을 재고, 격리 훅이 isolate.py 를 못 찾는다. 루트 conftest 도
# 같은 값을 고정하지만(두 겹), 게이트는 브랜치의 conftest 를 싣는다 — 옛 conftest 를 가진 브랜치가
# 게이트를 탈 때 이 겹이 막는다. 워커 자신의 환경은 그대로다.
_GATE_ENV_DROP = ("WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS")


def _gate_env():
    """로컬 게이트 자식의 환경 — 워커 환경에서 `_GATE_ENV_DROP` 을 빼고 `ESQ_TEST_LOCAL=1` 을 둔다."""
    env = {k: v for k, v in os.environ.items() if k not in _GATE_ENV_DROP}
    env["ESQ_TEST_LOCAL"] = "1"
    # 파이썬 게이트(`bin/claude-test`)가 파이프에서도 줄마다 내보내게 한다(이슈 #1328) — 안 걸면 레인 줄이 블록
    # 버퍼에 쌓였다가 끝에 한꺼번에 와서 단계 시각(받은 때)이 전부 게이트 끝이 된다.
    env["PYTHONUNBUFFERED"] = "1"
    # 게이트 기록은 워커가 주인이다(이슈 #1527) — 자식 esq-test 가 같은 트리를 따로 적거나 워커 자신의 claim 을
    # 남의 실행으로 보고 기다리지 않게 끈다.
    env["ESQ_GATE_LEDGER"] = "off"
    # 이 게이트는 낮은 우선순위로 돈다(이슈 #1527, `_low_prio_prefix`) — esq-test 가 같은 사실을 알게 표지를 둔다.
    env["ESQ_TEST_LOW_PRIO"] = "1"
    return env


def _low_prio_prefix():
    """타워 로컬 게이트 argv 앞에 붙이는 우선순위 낮춤 접두(이슈 #1527, 설계 6.5) → list. 값은 공개 발행의 시험과 함께
    쓰는 `claude_run.low_prio_prefix` 가 든다. pid·프로세스 그룹이 그대로라 `_run_gate_cmd` 의 `start_new_session` 과
    `_killpg` 가 닿는다. EdgeSquare `localrun.low_prio_prefix()` 와 값이 같아야 한다(서로 import 하지 않는다)."""
    # 판별은 `claude_run.systemd_user_ok()` 하나로 한다(이슈 #20089) — `systemd-run` 만 보면 매니저 없는 자리(systemd 없는
    # WSL, 패키지만 든 컨테이너)에서 `--user --scope` 가 실패해 게이트가 빨개지고 큐가 선다. 짝인 EdgeSquare
    # `localrun.low_prio_prefix()` 는 아직 `systemd-run` 만 볼 수 있다 — 그쪽 판별은 이 저장소 밖이라 여기서 맞추지 않았다.
    return claude_run.low_prio_prefix()


def _room_wanted():
    """설정 `gate.room` — 못 읽으면 자리를 안 낸다(게이트는 그대로 돈다)."""
    import defaults
    try:
        with contextlib.closing(tracker.connect()) as conn:
            return defaults.get(conn, "gate.room")
    except sqlite3.Error:
        return False


def _local_gate(spec, gate_cwd, rid, warn=""):
    """게이트 명령을 이 머신에서 돌린다 → (초록?, 요약, flaky 쌍들). 짧은 점검이 아니면 줄의 자리(`_seat_take`)가 `heavy.lock` 을 이미 쥐었다.

    env 에 늘 `ESQ_TEST_LOCAL=1` 을 둔다 — 사람이 세션 안에서 워커를 손으로 돌려
    `CLAUDECODE=1` 이 새어 들어와도 esq-test 가 143 으로 위임하지 않게 한다. 콘솔의 플러그인
    변수는 뺀다(`_gate_env`).

    `warn` 은 gatelog 머리에 붙는 경고 줄이다(`_foreign_client_warning`). 판정은 게이트의 출력만 본다. 게이트 명령이 제 시한에
    끊겼으면(`GATE_LATE_RC`) 판정하지 않고 보류한다. 워커 시한을 넘기면 게이트 타임아웃이고, 명세 사본의 `late_holds` 표지(`_gate_copy`)가
    있으면 `보류:` 다. 그 문안에 초를 넣지 않는 까닭은 `GATE_LATE_RC` 와 같다."""
    late = f"게이트 타임아웃({gate_budget(spec)}초)"
    if spec.get("late_holds"):
        # 부하지 이 브랜치의 결함이 아니다(이슈 #20121·#20631)
        late = f"보류: {QUICK_WHAT if spec.get('light') else '전체 시험'}이 워커 시한에 끊겼다(시험 실패로 치지 않는다)"
    live = None
    if rid is not None:
        live = _start_live(rid, warn, spec)            # 받는 대로 게이트 로그에 덧붙이고 단계를 가른다(이슈 #1328)
    token = _LIVE.set(live)
    try:
        with gateroom.held(_room_wanted()):            # 도는 동안 세션의 무거운 실행을 뒤로 세운다(이슈 #20816)
            g = _run_gate_cmd([*_low_prio_prefix(), *spec["gate"]], cwd=gate_cwd, timeout=gate_budget(spec), env=_gate_env())
    except subprocess.TimeoutExpired as e:
        # 타임아웃도 남긴다(spec 4-1) — 20분 뒤 어디서 멈췄는지가 곧 원인이다. 시한을 넘긴
        # 게이트는 `_run_gate_cmd` 가 그룹째 거둔 뒤에야 여기로 온다 — 그래서 호출자가
        # 잠금을 놓을 때 gradle 이 남아 있지 않다. `stdout` 은 가짜가 bytes 로 줄 수 있다.
        _LIVE.reset(token)
        text = _as_text(e.stdout) + _as_text(e.stderr)
        if live is not None:
            live.close()
        _save_gate_log(rid, warn + text)
        _live_end(live, warn, text, ok=False, timed_out=True)
        return False, late, []
    except OSError as e:
        # **게이트 명령이 그 저장소에 없다** — 실행 파일이 없거나 실행
        # 권한이 없다. 안 잡으면 `FileNotFoundError` 가 `process` 를 뚫고
        # 나가 `drain` 의 크래시 처리가 그 행을 "예상 못 한 오류" 로
        # 내린다: 원인이 안 읽히고, 충돌·게이트 red 분류도 못 탄다
        # (2026-08-25 라이브 하네스가 실제로 이 모양으로 걸렸다 —
        # `gate` 를 `bin/claude-test` 로 바꾸자 게이트 명령이 없는
        # 저장소에서 곧장 재현됐다). red 로 접는 것이 맞다: 그 조합이
        # 검증됐다고 말할 근거가 없고, 정지가 걸려 사람이 본다.
        _LIVE.reset(token)
        _live_end(live, warn, "", ok=False)
        return False, (f'게이트 명령을 못 돌렸다: {" ".join(spec["gate"])} '
                       f'(cwd {spec["gate_cwd"] or "."}) — '
                       f'{e.__class__.__name__}: {e}'), []
    except BaseException:
        _LIVE.reset(token)
        if live is not None:
            live.close()
        raise
    _LIVE.reset(token)
    text = (g.stdout or "") + (g.stderr or "")
    if live is not None:
        live.close()                                   # 받은 파일 손잡이를 놓고 정본으로 덮는다
    _save_gate_log(rid, warn + text)                   # 판정 **전에**, 판정과 무관하게
    if g.returncode == GATE_LATE_RC:
        # 판정으로 넘기지 않는다 — `judged` 가 비어야 게이트 기록이 infra 이고, 짧은 점검 저장소가 base 와 견주지 않는다
        _live_end(live, warn, text, ok=False, timed_out=True)
        return False, GATE_LATE_HOLD, []
    res = _judge(spec, text, g.returncode)
    _live_end(live, warn, text, ok=res[0])
    return res


def _judge(spec, text, rc):
    """게이트 출력 하나의 판정 → (초록?, 요약, flaky 쌍들). flaky 는 초록일 때만 싣는다 — 빨간 게이트의 재실행
    통과는 그 머지를 넘기지 못했으니 「넘긴 일」이 아니다(이슈 #1322)."""
    ok, summary = gate_verdict(spec, text, rc)
    st = _GATE_STATE.get()
    if st is not None:
        st["judged"] = (ok, text, rc)                  # 게이트 기록 몫(이슈 #1527) — 실제 출력이 판정한 실행만 green·red 다
    return ok, summary, (flaky_lines(text) if ok else [])


def _remote_gate(spec, temp, gate_cwd, branch, rid, t0):
    """원격 게이트 한 번 → (초록?, 요약, flaky 쌍들). 예산은 t0(M 을 만든 순간)부터 센다.

    - 클라이언트가 0·1·2 면 그 출력이 곧 게이트 텍스트다(gatelog 첫 줄이 원격 헤더).
    - 75 는 줄로 돌아간 것이고, 그 밖은 보류다. 빨강이 아니고, 이 머신의 차례를 받은 것이 아니라 여기서 이어 돌지도 않는다. 보류도
      원격 출력은 gatelog 에 남긴다 — 사람이 왜 보류됐는지 읽을 자리다.

    부르는 요청은 줄에서 다른 PC 로 불린 것이라 늘 자리(`_SEAT`, 이슈 #20701)가 있다. 클라이언트에 그 차례표를 넘긴다."""
    remote = spec["remote"]
    argv = [os.path.join(temp, remote["client"]), *remote["args"],
            "--label", f"merge #{rid} {branch}"]
    if spec["gate"][1:]:
        argv += ["--", *spec["gate"][1:]]              # `bin/pc-run` 은 `--` 뒤를 PC 쪽 명령 끝에 잇는다(`--no-stop` 등)
    seat = _SEAT.get()
    text, rc = _run_remote_client(argv, gate_cwd, t0, gate_budget(spec), env=dict(os.environ, **{pcrun.TICKET_ENV: f"{seat.rid}:{seat.pc}"}))
    _save_gate_log(rid, text)                          # 판정 **전에**, 판정과 무관하게
    if rc in (0, 1, 2):
        # pc-run 이 PC 를 바꿔 다시 보냈으면 앞 시도의 출력은 로그에만 — 판정·base 다시 돌기·flaky 는 마지막 시도 몫이다
        return _judge(spec, pcrun.last_attempt(text), rc)
    reason = _remote_reason(text, rc)
    if rc == pcrun.BACK_RC:
        seat.back = True
        return False, LINE_BACK + reason.removeprefix("PC-RUN 줄로 돌아간다 — "), []
    return False, f"보류: 원격 게이트 인프라 실패 — {reason}", []


# ── 트리 단위 게이트 기록(이슈 #1527, 설계 4.4·5장) ─────────────────────────────
#
# edge 게이트는 M 의 트리마다 한 번이다. 워커는 EdgeSquare 의 기록 CLI(`LEDGER_CLI`)를 subprocess 로만 부르고
# import 하지 않는다. CLI 가 없거나(그 저장소에 아직 머지 전) 깨졌으면 `_ledger_call` 이 None 이고, 그때는 옛 규칙이다.
# 기록의 판정 줄(`marks`)과 plan 의 JSON 원문은 게이트 로그·증적·알림 어디에도 옮겨 적지 않는다 — 옮긴 사본이
# 하류의 판정에 초록 게이트처럼 읽힌다. 워커가 내보내는 CLI 글은 `_ledger_text` 를 거친다.

def _ledger_call(temp, args, timeout=60):
    """`<temp>/bin/gate-ledger <args…>` → 마지막 비지 않은 줄의 JSON dict. 실행 파일이 아니거나, 띄우지 못하거나,
    시한을 넘기거나, rc≠0 이거나, dict JSON 이 아니면 None(기록 없이 옛 규칙). 제 세션으로 띄워 시한이면 그룹째
    거둔다 — CLI 가 띄운 git 이 파이프를 쥐고 남아 워커가 매달리지 않게."""
    cli = os.path.join(temp, LEDGER_CLI)
    if not (os.path.isfile(cli) and os.access(cli, os.X_OK)):
        return None
    try:
        p = subprocess.Popen([cli, *args], cwd=temp, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, errors="replace",
                             start_new_session=True)
    except OSError:
        return None
    try:
        out, _err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _killpg(p.pid, signal.SIGKILL)
        p.communicate()
        return None
    if p.returncode != 0:
        return None
    last = next((ln for ln in reversed((out or "").splitlines()) if ln.strip()), "")
    try:
        got = json.loads(last)
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def _ledger_text(spec, value, cap=200):
    """CLI 가 준 글 한 조각을 워커의 글(증적·대기 사유)로 — 첫 줄만, 길이 상한, 그 저장소의 판정 문자열은 깬다
    (EdgeSquare `lines.plain` 과 같은 모양: 마지막 글자 앞에 빈칸). CLI 가 이미 깼어도 한 겹 더 막는다."""
    text = (value if isinstance(value, str) else str(value or "")).strip()
    text = (text.splitlines() or [""])[0][:cap]
    for mark in spec.get("gate_marks") or ():
        if len(mark) > 1:
            text = text.replace(mark, mark[:-1] + " " + mark[-1])
    return text


def _ledger_plan(temp, spec, rid, base_tip):
    """판정과 claim 을 한 번에(E3 계약). 남의 빨강 기록은 믿지 않으므로 `--rerun-red` 로 claim 해 스스로 돈다.
    → 계약 모양이 맞는 dict 또는 None. None 은 기록 CLI 를 못 쓴다는 뜻이다(옛 규칙)."""
    got = _ledger_call(temp, ["plan", "--worktree", temp, "--owner", f"merge:{rid}",
                              "--where", f"머지 큐 {rid}", "--base", base_tip, "--rerun-red",
                              "--", *spec["gate"][1:]], timeout=LEDGER_PLAN_TIMEOUT_SEC)
    if got is None:
        return None
    action = got.get("action")
    if action in ("off", "run-unrecorded"):
        return got
    if action == "run":
        ok = all(isinstance(got.get(k), str) and got[k] for k in ("key", "token"))
        return got if ok else None
    if action == "skip":
        ev = got.get("evidence")
        return got if isinstance(ev, str) and ev.startswith(LEDGER_REUSE_HEAD) else None
    if action == "wait":
        return got if isinstance(got.get("record"), dict) else None
    return None                                        # red(--rerun-red 면 안 온다)·모르는 동작


_LEDGER_ALLOW_WHY = re.compile(r"allow:([0-9a-f]{7,40})\Z")


def _ledger_skip_refusal(spec, temp, got, base_tip):
    """CLI 가 낸 skip 을 워커가 직접 대조한다 → 거절 사유(그러면 게이트를 돈다) 또는 None(믿는다).

    CLI 는 머지하려는 브랜치가 담은 판(`<temp>/bin/gate-ledger`)이라, 그 판의 열쇠·판정에 회귀가 있으면 남의 트리
    초록으로 skip 을 낸다(최종 리뷰 I1). 그래서 생략 근거를 워커 쪽에서 다시 잰다 — 기록이 green 이고, 기록의 트리가
    워커가 읽은 트리(same-tree 면 M, `allow:<sha>` 면 그 sha — base 끝의 조상이어야 한다)와 같고, 기록의 판정 줄이
    그 저장소의 `gate_marks` 를 모두 담아야 한다. 허용 목록 diff 판정 자체는 여기서 다시 하지 않는다."""
    rec = got.get("record")
    if not isinstance(rec, dict):
        return "기록이 dict 가 아니다"
    if rec.get("state") != "green":
        return f"기록 상태가 green 이 아니다({_ledger_text(spec, rec.get('state'), cap=20)})"
    why = got.get("why")
    allow = _LEDGER_ALLOW_WHY.match(why) if isinstance(why, str) else None
    if why == "same-tree":
        rev = "HEAD"
    elif allow:
        rev = allow.group(1)
        rc, _o, _e = _git(temp, "merge-base", "--is-ancestor", rev, base_tip)
        if rc != 0:
            return f"허용 목록 근원 {rev[:10]} 가 base 끝의 조상이 아니다"
    else:
        return f"모르는 생략 근거({_ledger_text(spec, why, cap=40)})"
    rc, tree, _e = _git(temp, "rev-parse", "--verify", "--quiet", f"{rev}^{{tree}}")
    if rc != 0 or not tree:
        return f"{rev[:10]} 의 트리를 못 읽었다"
    if rec.get("tree") != tree:
        return (f"기록 트리({_ledger_text(spec, rec.get('tree'), cap=12)})가 "
                f"{'M' if rev == 'HEAD' else rev[:10]} 의 트리({tree[:12]})와 다르다")
    marks = rec.get("marks")
    rows = [m for m in marks if isinstance(m, str)] if isinstance(marks, list) else []
    missing = [m for m in spec.get("gate_marks") or () if not any(m in r for r in rows)]
    if missing:
        return f"기록에 판정 줄 {len(missing)}개가 없다"
    return None


def _ledger_beater(temp, key, token):
    """주인의 마지막 확인을 `LEDGER_BEAT_SEC` 마다 갱신하는 데몬 스레드를 띄운다 → 멈춤 Event(set 하면 멈춘다).
    로컬 게이트는 bash 가 gradle 을 `wait` 로 기다려 poll 이 없다 — 이것이 없으면 13분짜리 게이트가 5분 뒤
    「주인이 사라짐」 으로 읽혀 남이 같은 트리를 또 돈다(설계 4.4). beat 실패는 삼킨다."""
    stop = threading.Event()

    def loop():
        while not stop.wait(LEDGER_BEAT_SEC):
            _ledger_call(temp, ["beat", key, token])

    threading.Thread(target=loop, name="gate-ledger-beat", daemon=True).start()
    return stop


def _ledger_finish(temp, key, token, state, text, where):
    """주인이 기록을 닫는다 — state 는 green|red|infra. 출력 전체를 임시 파일로 넘긴다(판정 줄은 CLI 가 뽑는다).
    실패는 삼킨다 — 닫지 못한 running 은 beat 가 멈췄으니 300초 뒤 없는 것으로 읽힌다."""
    path = None
    try:
        fd, path = tempfile.mkstemp(prefix="gate-ledger-", suffix=".log")
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
            f.write(text or "")
        _ledger_call(temp, ["finish", key, token, "--state", state, "--output-file", path,
                            "--where", where])
    except OSError as e:
        print(f"[merge_worker] 게이트 기록을 못 닫았다({state}): {e.__class__.__name__}: {e}",
              file=sys.stderr, flush=True)
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


def _ledger_decide(spec, temp, rid, base_tip):
    """M 을 만든 뒤 기록으로 할 일을 정한다 → 다음 하나.

    - ("old",)            CLI 를 못 쓴다 — 옛 규칙(부른 쪽이 브랜치가 base 를 담았는지로 가른다)
    - ("plain",)          기록 없이 돈다(off·run-unrecorded)
    - ("skip", evidence, kind)  같은 트리(kind "same-tree") 또는 허용 목록(kind "allow") 초록 기록이 있고 워커가
      `_ledger_skip_refusal` 로 대조했다. 대조에 어긋나면 skip 대신 ("plain",) 이다
    - ("run", key, token)  claim 을 이겼다 — 돌고 닫는다
    - ("wait", 요약)      `대기:` — 남이 같은 트리를 돌리는 중이다. 여기서 기다리면 불린 PC 가 놀아 다음 차례에 다시 본다"""
    got = _ledger_plan(temp, spec, rid, base_tip)
    if got is None:
        return ("old",)
    action = got.get("action")
    if action == "skip":
        refused = _ledger_skip_refusal(spec, temp, got, base_tip)
        if refused is None:
            kind = "same-tree" if got.get("why") == "same-tree" else "allow"
            return ("skip", _ledger_text(spec, got["evidence"], cap=300), kind)
        # 믿지 못한 skip 은 기록 없이 돈다 — ("old",) 로 보내면 base 를 담은 브랜치가 옛 규칙으로 무게이트 머지된다
        print(f"[merge_worker] 게이트 기록 skip 을 믿지 않는다(큐 {rid}): {refused} — 기록 없이 게이트를 돈다",
              file=sys.stderr, flush=True)
        return ("plain",)
    if action == "wait":
        owner = _ledger_text(spec, got["record"].get("owner") or "?", cap=120)
        return ("wait", f"{WAIT_PREFIX} 같은 트리를 {owner} 가 돌리는 중 — 다음 차례에 다시 본다")
    if action == "run":
        return ("run", got["key"], got["token"])
    return ("plain",)


# 빨강으로 적는 게이트 종료코드 — esq-test 의 0(판정 줄 모자람)과 1(시험 실패)뿐이다. 그 밖(69·124·76·75 등, 게이트가
# 스스로 시한에 끊긴 `--timeout` 의 124 포함)은 결과가 아니라 인프라다(설계 4.2) — 빨강으로 적으면 세션이 그 트리를
# 돌지도 않고 기록된 빨강을 받는다.
LEDGER_RED_RCS = (0, 1)


def _ledger_state(ok, judged):
    """끝난 게이트를 기록 상태로 — 초록 판정이면 green, 실제 출력이 종료코드 0·1 로 빨강 판정됐으면 red, 그 밖(보류·
    인프라·시간 초과·게이트 명령을 못 돌림·예외·0·1 밖 종료코드)은 infra. → (상태, 출력)."""
    if judged is not None:
        j_ok, text, rc = judged
        if ok and j_ok:
            return "green", text
        if not j_ok and not ok and rc in LEDGER_RED_RCS:
            return "red", text
    return "infra", ""


def _merge_msg(row):
    """그 요청의 머지 커밋 문구."""
    return (f'[#{row["issue_id"]}] 머지: {row["branch"]} — 관제소 머지 큐'
            f'(초록: {row["green"][:80]})')


def _couple(spec, temp, base, chain, riders):
    """앞장의 머지 커밋 위에 태운 브랜치를 차례로 합쳐 `chain` 을 잇는다 → (빠진 요청 번호들, 더 못 가는 까닭 또는 빈 글).

    못 합친 요청은 빼고 간다 — 앞장이 올라간 뒤 제 차례에 base 와 직접 견준다. 뺀 자리가 깨끗하지 않으면 게이트가 섞인 트리를 재므로 멈춘다.
    보류 경로(`hold_paths`)는 여기서 한 번 더 본다. 태울 때는 브랜치 이름으로 봤고, 올라가는 것은 여기서 읽은 끝이다."""
    dropped = []
    for r in riders:
        rid, branch, head = r.row["id"], r.row["branch"], chain[-1]["merge"]
        rc, tip, _e = _git(temp, "rev-parse", "--verify", "--quiet", f"{_ref(r.row, True)}^{{commit}}")
        if rc != 0 or not tip or hold_paths_reason(spec, base, tip):
            dropped.append(rid)
            continue
        rc, _o, _e = _git_merge_retrying_index_lock(temp, "--no-ff", tip, "-m", _merge_msg(r.row))
        if rc == 0:
            rc, merge_sha, _e = _git(temp, "rev-parse", "HEAD")
            if rc == 0 and merge_sha:
                chain.append({"rid": rid, "branch": branch, "tip": tip, "base": head, "merge": merge_sha, **_pc_kw(r.row)})
                continue
        dropped.append(rid)
        _git(temp, "merge", "--abort")
        for args in (("reset", "--hard", head), ("clean", "-ffdq")):      # 시한에 끊긴 머지는 abort 로 안 걷힌다
            rc, _o, err = _git(temp, *args)
            if rc != 0:
                return dropped, f"보류: 묶음에서 {branch} 를 뺀 자리를 못 치웠다: {err[:200]}"
    return dropped, ""


def run_gate(spec, branch, base, rid, msg=None, *, merged_base=False, riders=(), pc=""):
    """base 끝에서 최종 머지 커밋 M 을 미리 만들어 그 저장소의 게이트를 돌린다.
    (초록?, 요약, 게이트 기록) — 기록은 초록이면 `{"merge": M, "base": 게이트한 base 끝,
    "branch": 게이트한 브랜치 끝}` 이고, 판정한 출력이 있는 빨강이면 거기에 게이트 출력 `"text"` 가 더 든다(부르는 쪽이 진 시험을
    읽는다, 이슈 #20121·#20837). 그 밖은 None 이다. 게이트가 재실행으로 넘긴 테스트가 있으면 기록에
    `"flaky": [(레인, 테스트)…]` 가 붙는다(이슈 #1322).

    게이트 명령·게이트를 돌릴 워크트리 내 상대 경로·초록의 판정 기준은 전부
    spec 이 갖는다(`gate` · `gate_cwd` · `gate_marks`, 이슈 #170) — 여기에
    `bin/esq-test` 를 박아 두면 claude-home 브랜치에서 없는 명령을 돌린다.

    **M 은 base 쪽에서 만든다**(이슈 #1137). 임시 워크트리를 base 끝에서 detached 로
    파고 `git merge --no-ff <브랜치 끝> -m <큐 머지 메시지>` 를 한다 — 그 커밋이 곧
    `process` 가 base 에 올릴 최종 머지 커밋이다. 그래서 게이트가 본 트리와 base 에
    들어가는 트리가 사후 대조가 아니라 구조로 같다(`process` 가 base 를 M 으로
    fast-forward 한다). 예전엔 브랜치 쪽에서 `merge --no-ff <base>` 를 해 초록이면 브랜치
    ref 를 그 커밋으로 밀고 최종 머지를 또 `--no-ff` 로 해서, 게이트를 도는 머지 1건마다
    커밋이 둘 생겼다(브랜치 쪽 「Merge branch '<base>' into <브랜치>」 — 30일 64건 실측).

    **브랜치 ref 는 건드리지 않는다.** linked worktree 는 저장소의 refs 를 공유하므로
    브랜치를 체크아웃해 커밋하면 그 커밋이 곧장 `refs/heads/<branch>` 를 움직인다 —
    detached 로 파는 이유다(2026-08-20 독립 리뷰 Critical round 1). M 은 어느 ref 에도
    안 걸리고, 실패 경로(충돌·게이트 red·타임아웃·예외)에서는 워크트리와 함께
    버려진다. 재시도는 게이트를 다시 정직하게 돈다.

    M 의 두 부모는 이름이 아니라 **미리 읽은 sha** 다 — 게이트 도중 브랜치나 base 가
    움직여도 M 은 게이트를 시작할 때의 두 끝을 합친 커밋 그대로다. 초록 뒤 브랜치가
    그새 움직였으면 `보류: 게이트 도중 브랜치가 움직였다` 를 낸다(그 커밋을 떨어뜨리지
    않는다). base 가 움직였는지는 `process` 가 올리기 직전에 본다(그쪽이 마지막 순간이다).

    임시 워크트리 경로는 브랜치마다 고정(`.worktrees/_gate-<branch>`)이라
    이전 실행이 반쯤 등록만 남기고 죽었을 수 있다 — 만들기 전에 먼저
    정리하고, `worktree add` 자체도 finally 로 감싸 실패해도 등록이 새지
    않게 한다.

    게이트 출력은 판정과 무관하게 요청 `rid` 의 gatelog 에 남긴다(spec 4-1) —
    위치 인자다(테스트 스텁 `lambda *a` 호환). `msg` 가 없으면 git 기본 문구다.

    **게이트는 다른 PC 나 이 머신에서 돈다**(이슈 #803, spec 9.2). 다른 PC 로 불렸으면
    원격 클라이언트(`_remote_gate`), 아니면 로컬 경로(`_local_gate`)다. 원격의 예산
    (`gate_budget`)은 M 을 만든 순간부터 센다. 원격의 인프라 실패는 빨강이 아니라
    `보류:` 다 — process 가 행을 approved 로 되돌리고 세 번 연속이면 경합으로 내린다.

    **`gate_ledger` 저장소는 M 을 만든 뒤 트리 기록을 본다**(이슈 #1527, `_ledger_decide`). 초록 기록이면 게이트 없이
    plan 의 evidence 를 요약으로 M 을 돌려주고, claim 을 이기면 beat 하며 돌고 green·red·infra 로 닫는다. 남이 같은
    트리를 돌리는 중이면 `대기:` 다. CLI 를 못 쓰면 옛 규칙이다 — `merged_base`(브랜치가 base 를 담았다, process
    가 키워드로만 넘긴다)면 `_LEDGER_OLD_SKIP` 을 돌려 process 가 옛 생략 갈래를 타게 한다.

    **전체 시험은 무거운 시험 줄의 자리(`_SEAT`)를 받아야 돈다**(이슈 #20701). 없으면 줄에 세우고 `LINE_WAIT` 다. 불린 PC 가
    이 머신인지가 로컬과 원격을 가른다. 짧은 점검(`light`)과 기록이 초록인 요청은 줄에 서지 않는다.

    **태운 요청 `riders`(`Rider` 들)가 있으면** M 위에 그 브랜치들을 차례로 합친 사슬의 끝에서 트리 기록과 게이트를 한 번 돈다(`_couple`).
    기록의 `"merge"` 는 사슬의 끝이고 `"chain"`(요청마다 `{"rid", "branch", "tip", "base", "merge"}`, 앞장이 처음)과 `"dropped"`(빠진 요청
    번호)가 더 든다. 판정한 출력이 없는 빨강에도 이 둘은 준다. 사슬이 둘 이상이면 브랜치가 움직였는지는 여기서 안 본다 — 어느 요청이 움직였나를
    가려 적어야 해서 `process` 몫이다(`_bundle_moved`).

    `pc` 는 그 브랜치가 있는 작업자다(`_pc_kw`, 이슈 #20676). 비면 관제소다. 이 PC 가 아니면 거기서 받아 둔 끝을 읽는다."""
    repo_path, ref = spec["path"], _ref({"branch": branch, "pc": pc}, True)
    temp = os.path.join(repo_path, ".worktrees", f"_gate-{branch}")
    # 이전 실행의 반쯤 등록된 잔재를 먼저 치운다
    _cleanup_temp_worktree(repo_path, temp)
    # 두 끝을 먼저 sha 로 읽는다 — 이 값이 M 의 부모이자 process 의 비교 기준이다.
    rc, base_tip, err = _git(repo_path, "rev-parse", "--verify", "--quiet",
                             f"refs/heads/{base}^{{commit}}")
    if rc != 0 or not base_tip:
        return False, f"경합: 게이트 기준 {base} 의 끝을 못 읽었다: {err[:200]}", None
    rc, branch_tip, err = _git(repo_path, "rev-parse", "--verify", "--quiet",
                               f"{ref}^{{commit}}")
    if rc != 0 or not branch_tip:
        return False, f"경합: 게이트할 브랜치 {branch} 의 끝을 못 읽었다: {err[:200]}", None
    try:
        rc, _o, err = _git(repo_path, "worktree", "add", "--detach", temp,
                           base_tip)
        if rc != 0:
            # **까닭이 무엇이든 보류다**(이슈 #1980·#20837) — 부하로 체크아웃이 `GIT_TIMEOUT_SEC` 을 넘겼거나 디스크가 찬 기계
            # 사정이지 브랜치 결함이 아니다. 접두 없이 내면 빨강으로 읽혀 줄의 요청마다 수리 세션이 뜬다. 세 번 연속이면
            # process 가 경합으로 내린다(`HOLD_LIMIT`).
            return False, f"보류: 게이트용 워크트리를 못 만들었다: {err[:200]}", None

        # **최종 머지와 같은 재시도 경로를 탄다**(이슈 #551). 게이트
        # 워크트리도 저장소의 `.git` 아래 index 를 갖고, 그 위를 statusline·
        # 하네스의 `git status` 가 스친다 — 단발 `subprocess.run` 은 그 순간
        # `index.lock` 을 만나면 곧장 죽어 요청 자체를 실패로 내렸다(2026-
        # 09-08 큐 415). `_git` 은 TimeoutExpired 를 (124, "", "…(timeout): git …")
        # 로 눌러 담으므로 여기서 예외를 잡을 필요는 없다 — rc 로 가른다.
        msg = msg or f"Merge branch '{branch}' into {base}"
        rc_m, out_m, err_m = _git_merge_retrying_index_lock(
            temp, "--no-ff", branch_tip, "-m", msg)
        if rc_m == 124:
            # 머지 커밋 타임아웃은 그 브랜치 고유 문제다 — 충돌과 같은 계열로
            # 다뤄야 Task 5 가 "이 브랜치만 건너뛰고 다음으로" 를 선택한다.
            # 게이트(1200초)와 시간 단위가 달라 뭉뚱그리면 60초짜리 행이
            # 20분 타임아웃으로 오보고된다(독립 리뷰 Important round 1).
            return False, f"충돌: 머지 커밋 생성 타임아웃({GIT_TIMEOUT_SEC}초)", None
        if rc_m != 0:
            _git(temp, "merge", "--abort")
            detail = (err_m or out_m or "").strip()[:300]
            if _is_contention_error(out_m, err_m):
                # 재시도를 다 써도 lock·더티 트리가 안 풀렸다 — 브랜치 결함이
                # 아니다. `충돌:` 로 적으면 process 가 conflict 로 분류해
                # 없는 충돌을 풀라는 수리 세션을 띄운다(이슈 #551).
                return False, f"경합: 머지 커밋 생성 실패 — abort 했다: {detail}", None
            return False, f"충돌: {base} 와 머지 실패 — abort 했다: {detail}", None
        chain, extra = [], {}
        if riders:
            rc, head, err = _git(temp, "rev-parse", "HEAD")
            if rc != 0 or not head:
                return False, f"보류: 묶을 머지 커밋 SHA 를 못 읽었다: {err[:200]}", None
            chain.append({"rid": rid, "branch": branch, "tip": branch_tip, "base": base_tip, "merge": head, **_pc_kw({"pc": pc})})
            dropped, stuck = _couple(spec, temp, base, chain, riders)
            if stuck:
                return False, stuck, None
            extra = {"chain": chain, "dropped": dropped}

        t0 = _clock()                                  # 원격의 예산은 M 을 만든 뒤부터 센다
        # 트리 단위 기록(이슈 #1527) — M 의 워크트리 안 CLI 로만 부를 수 있어 여기서 본다. `gate_ledger` 가 아닌
        # 저장소(claude-home)는 부르지 않는다.
        heavy, seat = not spec.get("light"), _SEAT.get()
        led = _ledger_decide(spec, temp, rid, base_tip) if spec.get("gate_ledger") else ("old",)
        if led[0] == "old" and merged_base and len(chain) < 2:
            return True, _LEDGER_OLD_SKIP, None        # CLI 없음·깨짐 — 옛 규칙: 브랜치가 base 를 담았으면 건너뛴다
        if led[0] == "wait":
            _save_gate_log(rid, led[1] + "\n")
            return False, led[1], None
        if led[0] == "skip":
            rc, merge_sha, err = _git(temp, "rev-parse", "HEAD")
            if rc != 0 or not merge_sha:
                return False, f"게이트 기록은 초록인데 머지 커밋 SHA 를 못 읽었다: {err[:200]}", None
            _save_gate_log(rid, led[1] + "\n")         # 증적 한 줄만 — 기록의 판정 줄은 옮기지 않는다
            _progress_skip(None, rid)
            # `skip` 은 생략 종류다 — 허용 목록 생략은 정지 해제 근거가 아니다(설계 6장, R13, process 가 본다)
            return True, led[1], {"merge": merge_sha, "base": base_tip, "branch": branch_tip, "skip": led[2], **extra}
        claim = led[1:3] if led[0] == "run" else None
        gate_cwd = os.path.join(temp, spec.get("gate_cwd") or "")
        remote = _remote_enabled(spec, temp)
        if heavy and (seat is None or not seat.here and not remote):
            # 차례를 받기 전에는 전체 시험을 돌지 않는다(이슈 #20701). 다른 PC 로 불렸는데 원격이 그새 꺼졌어도 다시 선다.
            if claim:
                _ledger_finish(temp, *claim, "infra", "", f"머지 큐 {rid}")
            if seat is not None:
                import repo_state       # 함수 안 — 조사 도우미만 쓴다
                return False, f"{LINE_BACK}{repo_state.josa(seat.pc, '으로', '로')} 불렸는데 원격 게이트가 꺼졌다", None
            _line_stand(spec, rid, remote)
            return False, LINE_WAIT, None
        if seat is not None and heavy:
            remote, seat.ran = not seat.here, True
        warn = _foreign_client_warning(spec)           # 원격 없이 로컬로 돈다는 한 줄(고른 client 가 `PCRUN_CLIENT` 가 아닐 때)
        profile = gate_stages.profile_of(spec.get("gate"))
        _progress_gate_start(rid, profile, "remote" if remote else "local")       # 20분 시한의 시작(이슈 #1328)
        state = {"judged": None}
        token = _GATE_STATE.set(state)
        beat_stop = _ledger_beater(temp, *claim) if claim else None
        ok = False
        try:
            ok, summary, flaky = (_remote_gate(spec, temp, gate_cwd, branch, rid, t0) if remote
                                  else _local_gate(spec, gate_cwd, rid, warn=warn))
        finally:
            _GATE_STATE.reset(token)
            if seat is not None and seat.ran:
                seat.rc = state["judged"][2] if state["judged"] is not None else None
            if beat_stop is not None:
                beat_stop.set()
                where = f"머지 큐 {rid} · " + ("원격" if remote else "타워 로컬")
                _ledger_finish(temp, *claim, *_ledger_state(ok, state["judged"]), where)
        if remote:
            # 원격은 출력을 끝에 한꺼번에 받는다 — 단계는 뒤늦게 위치·결과만 가른다(시각은 모른다, 결정 33).
            try:
                final = gate_stages.parse_text(profile, gatelog.read(rid) or "")
                parsed = gate_stages.merge(gate_stages.StageParser(profile), final, ok, None)
            except Exception:  # noqa: BLE001 — 기록은 판정을 바꾸지 않는다
                parsed = gate_stages.StageParser(profile)
            _progress_gate_end(rid, parsed, ok)
        if not ok:
            rc, merge_sha, _e = _git(temp, "rev-parse", "HEAD")
            if state["judged"] is None or rc != 0 or not merge_sha:        # 판정한 출력이 없으면(시한, 명령 없음) 견줄 이름도 없다
                return False, summary, extra or None
            return False, summary, {"merge": merge_sha, "base": base_tip, "branch": branch_tip, "text": state["judged"][1], **extra}
        rc, merge_sha, err = _git(temp, "rev-parse", "HEAD")
        if rc != 0 or not merge_sha:
            return False, f"게이트는 초록인데 머지 커밋 SHA 를 못 읽었다: {err[:200]}", None
        # 게이트 도중 그 브랜치에 커밋이 들어왔으면 M 은 그 커밋을 안 담는다 — 올리면
        # 그 커밋이 머지된 줄 알고 큐가 끝난다. 보류로 돌려 다음 tick 이 새 끝으로 다시
        # 게이트를 돈다.
        rc_n, now, _e = _git(repo_path, "rev-parse", ref)
        if len(chain) < 2 and (rc_n != 0 or now != branch_tip):
            return False, f"보류: 게이트 도중 {mergebundle.MOVED}", None
        gated = {"merge": merge_sha, "base": base_tip, "branch": branch_tip, **extra}
        if flaky:
            gated["flaky"] = flaky                     # 재실행으로 넘긴 테스트(이슈 #1322) — process 가 적는다
        return True, summary, gated
    finally:
        _cleanup_temp_worktree(repo_path, temp)


SKIP_CHECK_HITS_MAX = 5        # 생략 점검 빨강 요약에 싣는 줄 상한 — `적중`·`진 테스트` 각각


def run_skip_check(spec, branch, rid=None, *, pc=""):
    """게이트 생략 갈래의 짧은 점검(이슈 #2285) → (초록?, 요약, 셋째). 셋째는 초록이면 잰 브랜치 끝 sha,
    빨강이면 `{"branch": 그 끝, "text": 점검의 출력(못 돌렸으면 빈 글)}`, 보류면 None 이다.

    브랜치가 base 를 이미 담으면(`base_is_merged`) 게이트를 통째로 건너뛴다 — 큐 2015 는 등록 초록 문구가 pytest
    뿐이었는데 그 트리의 pubgate 고객사 적중이 그대로 main 에 들어갔다. 그래서 선언(`spec["skip_check"]`)이 있는
    저장소는 이 갈래에서도 그 점검만은 큐가 직접 돈다(관제소는 `bin/claude-test --only precheck`, 이슈 #20121). 시험이
    들어 있으니 게이트처럼 낮은 우선순위로 돈다(`_low_prio_prefix`).

    **브랜치 끝 트리를 잰다** — base 가 브랜치의 조상이라, 점검 사이 base 가 그대로면 `--no-ff` 머지 결과 트리가 곧 브랜치
    끝 트리다(auto-sync 가 끼면 3-way 지만 끼어든 커밋은 이미 base 에 있던 것이라 이 브랜치의 적중을 숨기지 못한다). 끝을 sha 로
    먼저 읽어 그 sha 를 임시 워크트리(`.worktrees/_skip-<branch>`, detached)에 판다. 호출자는 그 sha 만 머지하고, 그새
    브랜치가 움직였으면 보류한다. 판정은 게이트와 같은 `gate_verdict`(종료코드 + `marks` 전부)다.

    인프라 실패(끝을 못 읽음·워크트리를 못 팜·점검 시한 초과)는 빨강이 아니라 `보류:` 다 — process 가 approved 로
    되돌리고 세 번째면 경합으로 내린다. 점검 명령이 없거나 못 돌면 빨강이다(`_local_gate` 와 같은 이유)."""
    sc = spec["skip_check"]
    repo_path = spec["path"]
    rc, tip, err = _git(repo_path, "rev-parse", "--verify", "--quiet", f"{_ref({'branch': branch, 'pc': pc}, True)}^{{commit}}")
    if rc != 0 or not tip:
        return False, f"보류: 생략 점검할 브랜치 {branch} 의 끝을 못 읽었다: {err[:200]}", None
    temp = os.path.join(repo_path, ".worktrees", f"_skip-{branch}")
    _cleanup_temp_worktree(repo_path, temp)            # 이전 실행의 반쯤 등록된 잔재를 먼저 치운다
    try:
        rc, _o, err = _git(repo_path, "worktree", "add", "--detach", temp, tip)
        if rc != 0:
            return False, f"보류: 생략 점검용 워크트리를 못 만들었다: {err[:200]}", None
        argv = list(sc["cmd"])
        cwd = os.path.join(temp, sc.get("cwd") or "")
        try:
            p = _run_gate_cmd([*_low_prio_prefix(), *argv], cwd=cwd, env=_gate_env(), timeout=sc["timeout"])
        except subprocess.TimeoutExpired as e:
            _save_gate_log(rid, _as_text(e.stdout) + _as_text(e.stderr))
            return False, f'보류: 생략 점검 타임아웃({sc["timeout"]}초)', None
        except OSError as e:
            return False, (f'생략 점검 빨강 — 점검 명령을 못 돌렸다: {" ".join(argv)} '
                           f'(cwd {sc.get("cwd") or "."}) — {e.__class__.__name__}: {e}'), {"branch": tip, "text": ""}
        text = (p.stdout or "") + (p.stderr or "")
        _save_gate_log(rid, text)                      # 판정 **전에**, 판정과 무관하게
        ok, verdict = gate_verdict({"gate_marks": tuple(sc["marks"])}, text, p.returncode)
        if ok:
            return True, f'생략 점검 초록({" · ".join(sc["marks"])})', tip
        # 적중 자리(파일:줄)와 진 시험 이름을 요약에 싣는다 — 수리 세션과 사람이 실패 사유만 읽고 찾게.
        hits = [ln.strip() for word in ("적중", " 진 테스트 · ")
                for ln in [x for x in text.splitlines() if word in x][:SKIP_CHECK_HITS_MAX]]
        return False, "생략 점검 빨강 — " + " · ".join([verdict, *hits]), {"branch": tip, "text": text}
    finally:
        _cleanup_temp_worktree(repo_path, temp)


# ── 짧은 점검으로 머지하는 저장소(`[gate.quick]`, 이슈 #20121) ─────────────────────────

def _gate_copy(spec, cmd, marks, timeout, *, light=False):
    """`run_gate` 에 넘길 명세 사본 — 돌릴 명령과 그 마크, 시한만 바꾼다. `late_holds` 는 시한 초과를 `보류:` 로 내라는 표지다. `quick` 을 떼어야 시한에 다시 돌기 몫이 안 얹힌다.
    `light` 는 짧은 점검이다 — 줄에 서지 않고 `heavy.lock` 도 쥐지 않으며, `remote` 를 떼어 타워에서만 돈다(전체 시험만
    원격으로 간다, 이슈 #20228 판 3)."""
    out = dict(spec, gate=list(cmd), gate_marks=tuple(marks), gate_timeout=timeout, late_holds=True, light=light)
    del out["quick"]
    if light:
        out.pop("remote", None)
    return out


def _sort_red(spec, branch, gated):
    """빨강 기록의 진 시험만 게이트한 머지 커밋과 base 에서 다시 돌아 가른다 → (`gatefail.Sorted`, 이름을 다 읽었나, 못 읽은 까닭 글).

    이름이 아니라 게이트가 잰 sha 둘(`gated["merge"]`·`gated["base"]`)을 판다. 다시 도는 시간은 모두 합쳐 `BASE_RERUN_TIMEOUT_SEC` 이고, 남은
    시간이 없거나 워크트리를 못 만든 판은 못 잰 것이다(이슈 #20837). 이름을 하나도 못 읽었으면 아무것도 안 돈다."""
    names, whole = gatefail.parse(gated["text"])
    # 시한에 끊긴 레인이면 그때 돌던 시험과 오래 걸린 시험을 싣는다 — 수리 세션과 사람이 이 줄만 보고 볼 시험을 안다(이슈 #20218)
    unread = "" if whole else "진 시험 이름을 다 못 읽었다" + "".join(
        f" · {lane} 시한에 끊김 — {note}" for lane, note in gatefail.timed_out(gated["text"]))
    if not names:
        return gatefail.Sorted({}, [], [], [], ""), whole, unread
    repo_path = spec["path"]
    temp = os.path.join(repo_path, ".worktrees", f"_base-{branch}")
    end = _clock() + BASE_RERUN_TIMEOUT_SEC

    def at(sha):
        def measure(who):
            _cleanup_temp_worktree(repo_path, temp)    # 이전 실행의 반쯤 등록된 잔재를 먼저 치운다
            try:
                rc, _o, err = _git(repo_path, "worktree", "add", "--detach", temp, sha)
                if rc != 0:
                    return {}, f"임시 워크트리를 못 만들었다: {err[:200]}"
                left = int(end - _clock())
                if left <= 0:
                    return {}, f"다시 도는 시간 {BASE_RERUN_TIMEOUT_SEC}초를 다 썼다"
                return gatefail.measure([*_low_prio_prefix(), *spec["gate_rerun"]], os.path.join(temp, spec.get("gate_cwd") or ""),
                                        who, env=_gate_env(), timeout=left, run=_run_gate_cmd)
            finally:
                _cleanup_temp_worktree(repo_path, temp)
        return measure
    return gatefail.sort_red(names, at(gated["merge"]), at(gated["base"])), whole, unread


def _names(tests):
    """`[(레인, 이름)…]` → 화면과 로그에 싣는 이름 목록."""
    return _few(list(dict.fromkeys(name for _lane, name in tests)))


def _shaky_again(conn):
    """설정 `gate.shaky` 가 「게이트를 한 번 더 돈다」인가 — 못 읽으면 공장값(머지한다)이다."""
    import defaults
    try:
        return defaults.get(conn, "gate.shaky") == "again"
    except sqlite3.Error:
        return False


def _gate_quick(conn, rid, row, spec, msg):
    """`[gate.quick]` 저장소의 요청 하나를 잰다 → (머지해도 되나, 요약, 게이트 기록, 완료 줄에 남길 글). 요약과 기록은 `run_gate` 와
    같은 뜻이고, base 도 지는 채로 머지하는 기록에는 `"base_red"` 가 붙는다.

    - 짧은 점검을 돌고, `full_first_reason` 에 걸린 요청만 전체 시험을 먼저 받는다. 브랜치가 base 를 담았어도 건너뛰지 않는다.
    - 관제소는 그런 요청도 짧은 점검만 받는다(`deployhold.wanted`, 이슈 #20816). 전체 시험은 머지 뒤 main 에서 돌고, 그것이 초록일 때까지
      패스 끝이 배포를 막는다.
    - 전체 시험 앞에서 임시 자리를 잰다(`tmpsweep.room_for_full`). 모자라면 돌지 않고 `대기:` 로 돌려보낸다 — 돌면 sqlite 가
      디스크가 찼다며 지고 그 빨강이 이 요청 탓이 된다(이슈 #20354).
    - 빨강이면 진 시험을 가른다(`_sort_red`, 이슈 #20837). 이 요청 탓이 하나라도 있으면 실패다. 흔들림이 `gatefail.SHAKY_MAX` 를 넘거나, 못 잰
      시험이나 안 돈 레인이 있으면 머지하지 않고 한 번만 다시 줄을 세운다(`AGAIN_WAIT`). 이미 섰으면 실패다. 나머지는 게이트한 M 을 그대로 올린다.
    - 흔들림만 남은 머지는 게이트 안의 재실행이 넘긴 초록과 같게 다룬다. 넘긴 시험은 `"flaky"` 에 담아 `_record_flaky` 가 적는다.
    - 전체 시험이 앞의 짧은 점검에서 멈췄으면 나머지는 아무도 안 쟀다. 그 빨강이 base 탓이면 `gate_all` 로 끝까지 돌아 그 결과로
      정한다. 앞 판이 짧은 점검의 시한보다 길었으면 돌지 않고 보류한다 — 한 요청의 벽시계 셈(`repo_request_wall`)을 넘긴다.
    - 잰 sha 가 근거의 전부다. 견주는 동안 브랜치가 움직였으면, 또는 고를 때와 다른 끝을 게이트해 전체 시험을 받아야 할 요청이
      짧은 점검만 받았으면 보류한다."""
    base, branch, q = row["base"], row["branch"], spec["quick"]
    full = gate_timeout(spec)
    why, after = full_first_reason(spec, base, _ref(row)), _full_after(conn, row, spec)
    later = f" — 전체 시험은 머지 뒤에({why})" if after and why else ""
    if later:
        deployhold.owe(conn, rid)
    if why and not after:
        _mark(conn, rid, "running", "전체 시험 앞 — 임시 자리를 재는 중")
        short = tmpsweep.room_for_full()
        if short:
            return False, ROOM_WAIT_PREFIX + short, None, ""
        runs = [(f"전체 시험({why})", _gate_copy(spec, spec["gate"], spec["gate_marks"], full)),
                (f"끝까지 도는 전체 시험({why})", _gate_copy(spec, spec["gate_all"], spec["gate_marks"], full))]     # 앞이 멈췄을 때만
    else:
        runs = [(QUICK_WHAT, _gate_copy(spec, q["cmd"], q["marks"], q["timeout"], light=True))]
    shaky, passed = [], []                             # 다시 도니 통과한 시험, 거기에 게이트 안에서 넘긴 것까지 — 두 판을 돌면 앞 판의 것도 센다
    while True:
        what, one = runs.pop(0)
        _mark(conn, rid, "running", f"{what} 실행 중")
        t0 = _clock()
        ok, summary, gated = _gate_result(run_gate(one, branch, base, rid, msg, **_pc_kw(row)))
        took = _clock() - t0
        if gated is None and not ok:
            # 빨강이 아니거나(갈래는 요약의 머리가 정한다) 판정한 출력이 없는 빨강이다 — 견줄 이름이 없다
            return False, summary if summary.startswith(("보류:", "충돌:", "경합:", WAIT_PREFIX)) else f"{summary} — {what}", None, ""
        if gated is None:
            return True, summary, None, f"{what} 초록{later}"
        if not after and not why and full_first_reason(spec, gated["base"], gated["branch"]):
            return False, "보류: 시험을 고르는 사이 브랜치가 움직였다 — 다시 고른다", None, ""
        if ok:
            if passed:
                gated = dict(gated, flaky=list(dict.fromkeys([*passed, *gated.get("flaky", ())])))
            return True, summary, gated, f"{what} 초록{later}"
        _mark(conn, rid, "running", f"{what} 빨강 — 진 시험을 다시 도는 중")
        red, whole, unread = _sort_red(spec, branch, gated)
        rc, now, _e = _git(spec["path"], "rev-parse", "--verify", "--quiet", f"{_ref(row, True)}^{{commit}}")
        if rc != 0 or now != gated["branch"]:
            return False, f"보류: {base} 와 견주는 동안 브랜치가 움직였다 — 다시 게이트한다", None, ""
        if red.mine:
            word = {"통과": f"{base} 에서 통과", "없음": f"{base} 에 없음", gatefail.IDLE: f"{base} 에서 안 짐"}
            mine = list(dict.fromkeys(f"{name}({word[v]})" for (_lane, name), v in red.mine.items()))
            return False, f"{summary} — {what} · {MINE_HEAD}{_few(mine)}", None, ""
        shaky = list(dict.fromkeys([*shaky, *red.shaky]))
        passed = list(dict.fromkeys([*passed, *flaky_lines(gated["text"]), *red.shaky]))
        again = tracker.merge_req(conn, rid)["again"]  # 손에 든 행은 집을 때의 것이다
        # 못 가린 까닭 — 순서가 판정 표의 차례다. 까닭이 서면 머지하지 않는다
        if len(shaky) > gatefail.SHAKY_MAX:
            unsure = f"다시 도니 통과한 시험이 {len(shaky)}건이라 한꺼번에 돌 때만 나는 고장일 수 있다"
        elif not whole or red.blind:
            lost = f"진 시험 {len(red.blind)}개를 다시 재지 못했다" + (f": {red.why}" if red.why else "") if red.blind else ""
            unsure = " · ".join(x for x in (unread, lost) if x)
        elif not gatefail.ran_all(gated["text"], one["gate_marks"]):
            if runs:
                if took > q["timeout"]:
                    return False, "보류: 앞 판이 오래 걸려 끝까지 도는 전체 시험을 이번 패스에 돌지 않는다", None, ""
                _progress_again(conn, rid)
                continue
            unsure = "안 돈 시험이 있다"
        elif shaky and not again and _shaky_again(conn):
            unsure = f"다시 도니 통과한 시험이 있어 설정대로 게이트를 한 번 더 돈다: {_names(shaky)}"
        else:
            _progress_conn(conn, lambda c: tracker.merge_stage_put(
                c, rid, gate_stages.UPLOAD, seq=_STAGE_SEQ_UPLOAD, started_at=_ts(_wall()), result="run"))
            note = f"{what} 빨강 — " + " · ".join(
                [f"다시 도니 통과: {_names(shaky)}"] * bool(shaky) + [f"{base} 에서도 진다: {_names(red.theirs)}"] * bool(red.theirs))
            return True, note, dict(gated, flaky=passed, **({"base_red": True} if red.theirs else {})), note + later
        if again:
            return False, f"{summary} — {what} · {UNSURE_HEAD}{unsure}", None, ""
        _guard(conn)                                   # 집이 옮겨졌으면 이 행은 새 집의 것이다 — 거기서 다시 설 기회를 쓰지 않는다
        # 칸을 먼저 적고 행을 돌린다 — 거꾸로면 그 사이에 죽었을 때 다시 선 줄을 몰라 끝없이 돈다
        tests = list(dict.fromkeys([*red.theirs, *shaky, *red.blind]))
        tracker.merge_req_set_again(conn, rid, json.dumps({"why": unsure, "tests": tests, "at": tracker._now()}, ensure_ascii=False))
        return False, AGAIN_WAIT + unsure, None, ""


def _runs(row):
    """`again` 칸의 두 판 → `(앞 판에서 진 시험, 이번 판에서 진 시험)`, 저마다 `[(레인, 이름)…]`. 다시 안 섰거나 아직 다시 안 졌으면 그쪽은 빈 목록이다."""
    cell = tracker.merge_req_again(row)
    return tuple([(str(lane), str(name)) for lane, name in cell.get(k) or ()] for k in ("tests", "last"))


def _twice(row):
    """두 판에서 함께 진 시험 `[(레인, 이름)…]`. 이름을 못 읽은 것과 레인이 통째로 진 것은 같은 시험이라는 증거가 아니다."""
    first, last = _runs(row)
    return [t for t in first if t in last and gatefail.is_test(t[1])]


def _went_back(row):
    """진 뒤 다시 줄을 섰던 요청인가 — `again` 칸이 찼나로 본다. 깨진 칸을 빈 칸으로 읽으면 끝없이 돈다. 한 판만 돌고 적은 칸(`once`)은 아니다."""
    return bool(row["again"]) and not tracker.merge_req_again(row).get("once")


def _passed(row, tip):
    """다시 돈 판이 `tip` 에서 초록일 때 앞 판에서 져 놓고 통과한 시험. 적어 둔 끝과 다르면 그새 브랜치를 고친 것이라 흔들림이 아니다."""
    if not _went_back(row):
        return []
    was = tracker.merge_req_again(row).get("tip")
    return [] if was and was != tip else _runs(row)[0]


def _red_again_on(conn):
    """설정 `gate.red_again` 이 켬인가 — 못 읽으면 공장값(켬)이다."""
    import defaults
    try:
        return defaults.get(conn, "gate.red_again") == "on"
    except sqlite3.Error:
        return True


def _red_again(conn, rid, row, summary, text, skipped, tip):
    """진 시험만 다시 도는 명령이 없는 저장소에서 혼자 돈 게이트가 졌다(이슈 #20837) → (수리에 넘길 행, 요약).

    처음이면 `again` 칸을 적고 `AGAIN_WAIT` 로 시작하는 요약을 준다. 부른 쪽이 줄로 돌려보낸다. 이미 다시 섰으면 이번 판의 시험을 칸에 더하고
    두 판을 견준 표지를 요약에 붙인다. 설정이 끔이면 다시 서지 않지만 진 시험은 칸에 적는다(`once`) — 다른 이슈의 빨강이 같은 시험인지
    `_base_suspect` 가 이 칸으로 견준다. `text` 는 진 판의 출력(없으면 None), `skipped` 는 생략 점검의 빨강인가, `tip` 은 진 판이 게이트한
    브랜치 끝(모르면 None)이다."""
    tests = gatefail.failed(text)
    _guard(conn)                                       # 집이 옮겨졌으면 이 행은 새 집의 것이다 — 거기서 다시 설 기회를 쓰지 않는다
    if not _went_back(row):
        cell = {"why": "게이트가 졌다", "tests": tests, "at": tracker._now(), **({"skip": True} if skipped else {}),
                **({"tip": tip} if tip else {})}
        if not _red_again_on(conn):
            row = dict(row, again=json.dumps(dict(cell, why="한 판만 돌았다", once=True), ensure_ascii=False))
            with contextlib.suppress(sqlite3.Error):   # 못 적어도 진 것은 진 것이다
                tracker.merge_req_set_again(conn, rid, row["again"])
            return row, f"{summary} — {ONCE_HEAD}{_names(tests)}"
        # 칸을 먼저 적고 행을 돌린다 — 거꾸로면 그 사이에 죽었을 때 다시 선 줄을 몰라 끝없이 돈다
        tracker.merge_req_set_again(conn, rid, json.dumps(cell, ensure_ascii=False))
        return row, f"{AGAIN_WAIT}앞 판에서 진 시험: {_names(tests)}"
    cell = dict(tracker.merge_req_again(row), last=tests)
    row = dict(row, again=json.dumps(cell, ensure_ascii=False))
    with contextlib.suppress(sqlite3.Error):           # 못 적어도 진 것은 진 것이다
        tracker.merge_req_set_again(conn, rid, row["again"])
    both = _twice(row)
    return row, f"{summary} — " + (MINE_HEAD + _names(both) if both else
                                   f"{TWICE_HEAD}{_names(_runs(row)[0] or [gatefail.UNREAD])} / {_names(tests)}")


def _full_after(conn, row, spec):
    """그 요청의 전체 시험을 머지 뒤로 미루나(`deployhold.wanted`). 설정을 못 읽으면 머지 전에 돈다."""
    try:
        return deployhold.wanted(conn, _repo_key(row), spec)
    except sqlite3.Error:
        return False


def _progress_again(conn, rid):
    """같은 처리 안에서 게이트를 처음부터 다시 돈다 — 앞 게이트의 끝과 판정을 비운다. 집은 때는 그대로다."""
    def go(c):
        p = tracker.merge_progress_map(c, [rid]).get(rid) or {}
        tracker.merge_progress_reset(c, rid, p.get("picked_at"))
    _progress_conn(conn, go)


def run_sync(spec, target, rid=None):
    """게이트 전에 원 저장소를 base 로 따라 받는다(`[sync]` 선언, 이슈 #2420) → (갈래, 요약).

    base 체크아웃에서 선언한 명령(포크의 `bin/upstream-sync --no-push`)을 돈다. 갈래는 넷이다.
    - `ok` 따라 받았거나 이미 최신이다. 요약은 명령의 마지막 줄이다.
    - `skip` 충돌하지만 브랜치가 `ref` 를 이미 담았다. 충돌을 브랜치에서 풀어 온 것이라 따라 받기 없이 게이트로 간다.
      이 갈래가 없으면 푼 브랜치도 base 에서 같은 충돌을 다시 만나 큐가 풀리지 않는다.
    - `conflict` base 와 `ref` 가 충돌한다.
    - `hold` 그 밖(네트워크, 더티 트리, 시한)이다. 요약은 `보류:` 로 시작한다.

    **충돌은 명령의 종료코드가 아니라 `merge-tree` 로 잰다** — `bin/upstream-sync` 는 「로컬 base 와 origin 이 갈라졌다」
    에도 충돌과 같은 1 을 낸다. 그것을 충돌로 읽으면 풀 충돌이 없는 수리 세션이 뜨고 큐가 선다."""
    sy, repo_path, base = spec["sync"], spec["path"], spec["base"]
    argv, ref = list(sy["cmd"]), sy["ref"]

    def merging():
        return _git(repo_path, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0
    if merging():
        # 이 명령이 만든 것이 아니다 — 남이 풀던 머지를 아래 뒷정리가 되돌리면 안 된다.
        return "hold", f"보류: {repo_path} 에 끝나지 않은 머지(MERGE_HEAD)가 있다 — 정리한 뒤 다시 집는다"
    try:
        p = _run_gate_cmd(argv, cwd=repo_path, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"), timeout=sy["timeout"])
        rc, text = p.returncode, (p.stdout or "") + (p.stderr or "")
    except subprocess.TimeoutExpired as e:
        rc, text = 124, _as_text(e.stdout) + _as_text(e.stderr) + f'\n시간 초과({sy["timeout"]}초) — {repo_path} 에 반쯤 바뀐 파일이 남았는지 확인해라'
    except OSError as e:
        rc, text = 127, f"{e.__class__.__name__}: {e}"
    tail = ([ln.strip() for ln in text.splitlines() if ln.strip()] or ["출력 없음"])[-1][:150]
    if rc == 0:
        return "ok", tail
    _save_gate_log(rid, text)
    if merging():
        _git(repo_path, "merge", "--abort")            # 머지 도중 끊겼다 — 남기면 다음 머지가 모두 막힌다
    if rc == 1:
        rc_t, out, _err = _git(repo_path, "merge-tree", "--write-tree", "--name-only", "--no-messages", base, ref)
        if rc_t == 1:
            if base_is_merged(repo_path, ref, target):
                return "skip", f"{ref} 따라 받기는 건너뛰었다 — 브랜치가 이미 담았다"
            files = [x for x in out.splitlines()[1:] if x.strip()]
            more = f" 외 {len(files) - 5}건" if len(files) > 5 else ""
            return "conflict", f'{SYNC_HALT}: {ref} 를 {base} 에 merge 하지 못했다 — {", ".join(files[:5])}{more}'
    return "hold", f'보류: {ref} 를 따라 받지 못했다(종료코드 {rc}) — {tail}'


# process() 가 그대로 받아들이는 상태 — drain 이 approved 를 집어 running 으로
# 올린 뒤 process 를 부르므로 이 둘이 곧 "지금 처리해도 되는" 문턱이다.
MERGE_PROCESSABLE_STATES = ("approved", "running")

# `prev_detail` 를 안 준 호출과 "빈 문자열을 줬다" 를 가르는 표식.
_UNSET = object()


def process(rid, prev_detail=_UNSET):
    """한 항목을 끝까지 처리한다 — 본체는 `_process`(독스트링도 거기). 끝난 결과를 조각
    사건으로 남긴다(이슈 #841 spec 8절) — `drain` 과 사람 버튼(`merge_queue.run`)이 둘 다
    이 함수를 부르므로 한 자리에서 두 경로를 다 잡는다. 예외는 사건을 남긴 뒤 그대로
    올린다 — 행을 failed 로 내리는 것은 부른 쪽(`drain`)의 계약이다."""
    try:
        res = _process(rid, prev_detail)
    except Shut as e:
        return _leave(rid, prev_detail, str(e))
    except Exception as e:
        if cut := _cut_off(rid, prev_detail, e):       # 올리기 시작한 뒤의 것은 다음 워커가 잰다
            return cut
        _coord_after(rid, "error", _crash_summary(e))
        raise
    _coord_after(rid, res[2], res[1])
    return res


# 조각 사건이 되는 끝난 결과 — held(보류)는 다시 집히므로 사건이 아니다.
_COORD_FINAL = {"ok": "merge", "failed": "merge_fail", "conflict": "merge_fail",
                "gate_red": "merge_fail", "sync_conflict": "merge_fail", "contention": "merge_fail",
                "error": "merge_fail"}


# `merge_local` 의 started 임대 — 게이트 기한 + 10분(하위 설계 4 의 7.3). 저장소 선언이 시한을 늘렸으면
# 그 저장소의 임대도 같이 는다(`merge_local_lease_sec`, 이슈 #1456) — 이 상수는 선언 없는 저장소의 값이다.
MERGE_LOCAL_LEASE_SEC = GATE_TIMEOUT_SEC + 600


def merge_local_lease_sec(repo_key):
    """그 저장소 `merge_local` 일의 임대(초) — 게이트 시한 + 따라 받기 시한(포크만, `repo_request_wall`) + 600."""
    return repo_request_wall(repo_key) + 600

# 처리기가 `done` 으로 적는 verdict — 보류(held)는 실패가 아니라 다음 tick 에 맡긴 것이다.
_LOCAL_DONE_VERDICTS = ("ok", "held")


def run_local(row, prev_detail=_UNSET):
    """머지 한 건을 `merge_local` 일로 돌린다 — 반환은 `process` 와 같다 (ok, 요약, verdict).

    `drain` 과 화면 단발(`merge_queue.run`)이 둘 다 이것을 부른다. 락은 부른 쪽이 쥔다(`process`
    와 같은 계약). `process` 의 예외는 `work.run` 이 일을 `failed` 로 적고 그대로 다시 던진다."""
    payload = {"request": row["id"], "repo": _repo_key(row), "base": row["base"],
               "branch": row["branch"], "issue": row["issue_id"], "green": row["green"]}
    watch = _WATCH.get()
    if watch is not None and prev_detail is _UNSET:
        prev_detail = row["detail"]                    # 화면 단발도 앞의 보류 수를 잃지 않게
    if prev_detail is not _UNSET:
        payload["prev_detail"] = prev_detail
    if watch is not None:
        payload["home"] = owner.pc_name()              # 끊길 수 있는 집에서 돌았다 — 도중에 끝났으면 실패가 아니라 다시 돈다(`_measure`)
    seat = _SEAT.get()
    if seat is not None and seat.riders:
        payload["riders"] = [r.row["id"] for r in seat.riders]      # 죽으면 이 번호들도 잰다(`_settle_riders`)
    try:
        return work.run("merge_local", payload, issue_id=row["issue_id"],
                        requested_by="merge-queue", lease_sec=merge_local_lease_sec(payload["repo"]))
    except sqlite3.Error as e:
        if cut := _cut_off(row["id"], prev_detail, e):         # `process` 에 들기 앞이나 끝을 적다가 끊겼다
            return cut
        raise


def _merge_local(payload):
    """`merge_local` 처리기 — ((ok, 요약, verdict), 끝 상태, 결과 사전).

    기계 몫(`merge_local_machine`)과 기록 몫(`record_merge_local`)을 같은 프로세스에서 차례로 부른다. 기록 몫을
    여기서 부르므로 일 표에는 기록 몫을 붙이지 않는다(`record=None`, preflight F14 — 두 번 돌지 않게)."""
    value, state, result = merge_local_machine(payload)
    _record_here(payload, state, result)
    return value, state, result


def merge_local_machine(payload):
    """`merge_local` 의 기계 몫(하위 설계 4 의 7.1) → (값 (ok, 요약, verdict), 끝 상태, 결과 사전).

    같은 머신에 콘솔 DB 가 있다 — 페이로드가 가리키는 행이 없거나 저장소·base·브랜치가 다르면
    거절하고(쌓인 일이 그 사이 다른 요청이 된 행을 밀면 안 된다), `process` 가 DB 에 곧장 쓴다. 결과는
    `{"verdict", "summary", "request"}` 이고 기록 몫이 `sha` 를 채운다."""
    rid = payload.get("request")
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
        if row is None:
            raise work.Refused(f"없는 머지 요청이다: {rid}")
        for k, have in (("repo", _repo_key(row)), ("base", row["base"]),
                        ("branch", row["branch"])):
            if payload.get(k) != have:
                raise work.Refused(f"머지 요청 {rid} 의 {k} 가 일과 다르다: "
                                   f"{payload.get(k)!r} ≠ {have!r}")
        wid = work.current_id()
        if wid is not None:
            try:
                for i in (rid, *payload.get("riders", ())):      # 태운 요청도 — 확인 불가 화면과 풀기가 일 번호로 찾는다
                    tracker.merge_req_set_work(conn, i, wid)
                if _WATCH.get() is not None:
                    _WATCH.get().work = wid
            except sqlite3.Error as e:
                if _WATCH.get() is not None:
                    raise                              # 일 번호 없이는 옛 워커의 쓰기를 못 막는다(`_move_mine`)
                # 기록 한 칸 때문에 머지를 세우지 않는다(`work` 의 원칙과 같다).
                print(f"[merge_worker] work_id 기록 실패({rid}): {e}", file=sys.stderr, flush=True)
    finally:
        conn.close()
    token = _JOB_SPECS.set({})
    try:
        # 모듈 전역 이름으로 부른다 — 테스트가 `merge_worker.process` 를 갈아 끼운다.
        value = process(rid, prev_detail=payload.get("prev_detail", _UNSET))
    finally:
        _JOB_SPECS.reset(token)
    ok, summary, verdict = value
    result = {"verdict": verdict, "summary": (summary or "")[:300], "request": rid}
    return value, ("done" if verdict in _LOCAL_DONE_VERDICTS else "failed"), result


def _record_here(payload, state, result):
    """처리기 안에서 기록 몫을 부른다. 접속을 못 열어도 던지지 않는다 — 머지는 이미 사실이고, 던지면
    `drain` 이 머지된 행을 failed 로 내린다. 그때 `sha` 는 빈 값이다."""
    if result.get("verdict") == "ok":
        result["sha"] = ""
    try:
        conn = tracker.connect()
    except sqlite3.Error:
        return
    try:
        record_merge_local(conn, {"id": work.current_id(), "kind": "merge_local",
                                  "executor_id": work.LOCAL_EXECUTOR, "payload": payload}, state, result)
    finally:
        conn.close()


def record_merge_local(conn, row, state, result):
    """`merge_local` 의 기록 몫(`work.register(…, record=)` 계약 — 넷을 받는다). `row` 는 일 행 사전.

    처리기 `_merge_local` 가 같은 프로세스에서 부른다: 기계 몫이 DB 에 이미 썼다 — `ok` 면 결과의 `sha` 를
    요청 행 `detail` 의 첫 토큰(`_process` 가 적는 줄인 sha)으로 채운다."""
    if result.get("verdict") == "ok":
        try:
            mr = tracker.merge_req(conn, (row.get("payload") or {}).get("request")) or {}
        except sqlite3.Error:
            mr = {}
        result["sha"] = ((mr.get("detail") or "").split() or [""])[0]


# ---------------------------------------------- 확인 불가 재기(팀 콘솔 P2, 결정 Y14)
#
# 머지 도중 워커가 죽으면 그 `merge_local` 일은 `started` 로, 요청은 `running` 으로 남는다. 예전엔
# 30분 뒤 회수(`reap_stale_running`)가 요청을 `approved` 로 되돌려 **같은 머지를 다시 했다** — 머지가
# 이미 base 에 있으면 빈 머지 커밋을 하나 더 얹는다. 이제 다음 워커가 락을 잡자마자 base 를 잰다.

def settle_uncertain(conn, repo=None):
    """죽은 워커가 남긴 `merge_local` 을 재서 정리한다 — {"merged": n, "failed": n, "blocked": {저장소: 사유}}.

    **반드시 그 저장소 개인 락을 쥔 자리(`drain`)에서만 부른다.** 락을 쥐었으니 `started` 인 `merge_local` 은
    죽은 워커의 것이다 — 하위 설계 4 의 7.3 은 임대 만료로 재지만, 개인 모드는 같은 머신의 flock 이 더
    빠른 확증이다. 만료(`expire`)도 `merge_local` 만 — 다른 종류(`command` 등)는 머지 락과 무관하게
    돌 수 있다(검토 f3).

    **락이 저장소마다라 `repo` 의 일만 본다**(이슈 #1538) — 그 확증은 쥔 락의 저장소에만 참이다. 저장소를 안
    가르면 claude 워커가 게이트 도중인 edge 의 `merge_local` 을 확인 불가로 내려 edge 큐를 세운다. `repo` 없이
    부르는 것은 옛 꼴(모든 저장소)이고, 그 저장소 락을 다 쥔 자리에서만 맞다.

    `blocked` 의 값은 `큐 <rid>: <사유> — 풀기: <명령>` — 저장소마다 처음 막힌 요청 하나. 그 저장소 큐만
    선다. 잴 수 없는 일마다 `blocked` 알림을 한 건씩 낸다(일 id 로 dedup — 다음 drain 은 다시 안 울린다)."""
    lane = {"repo": repo, "default_repo": config.MERGE_REPO_DEFAULT}
    work.orphan(conn, kinds=("merge_local",), **lane)
    work.expire(conn, kinds=("merge_local",), **lane)
    out = {"merged": 0, "failed": 0, "blocked": {}}
    for wrow in work.open_rows(conn, "merge_local", **lane):
        p = wrow["payload"]
        repo = p.get("repo") or config.MERGE_REPO_DEFAULT
        try:
            verdict = _measure(conn, wrow)
        except Exception as e:  # noqa: BLE001 — 한 행이 재기를 죽이면 다른 저장소까지 선다
            verdict = f"unknown:재다가 오류 — {_crash_summary(e)[:150]}"
        if verdict in ("merged", "failed"):
            out[verdict] += 1
            continue
        if verdict == "again":
            continue
        rid, reason = p.get("request"), verdict.split(":", 1)[-1]
        if asked := p.get("release"):       # 관제소에서 사람이 풀라고 했다(`clear_uncertain`) — 여기서도 못 재면 푼다
            row = tracker.merge_req(conn, asked["request"])
            held, keep = "", False
            if row is None or _seen_row(row) != asked["was"]:
                held = "누른 뒤 요청이 그새 바뀌어 안 풀었다. 지금 모습을 보고 다시 누른다"
            elif (landed := _landed(p, row)) is None:
                held, keep = "등록 저장소가 막혀 착지했는지 못 재 아직 안 풀었다. 등록을 고치면 다시 잰다", True
            elif landed:
                held = "착지한 머지라 안 푼다. 끝나지 않은 머지를 걷으면(`git merge --quit`) 머지됨으로 선다"
            elif _release_uncertain(conn, row["id"], row, [wrow])[0]:
                continue
            if held:
                reason += f" — {held}"
                if not keep:
                    work.ask_release(conn, wrow, None)
                # 단추의 답은 집에서 재기 앞에 나갔다 — 안 푼 까닭은 누름마다 알림으로 간다
                _notify({"issue_id": p.get("issue"), "branch": p.get("branch"), "repo": repo}, "확인 불가 안 풀었다", held,
                        kind="blocked", dedup=f"merge_uncertain_held:{wrow['id']}:{asked.get('at')}",
                        about="", gist=f"{repo} 확인 불가를 안 풀었다", of=rid)
        release = uncertain_release_hint(rid)
        out["blocked"].setdefault(repo, f"큐 {rid}: {reason} — 풀기: {release}")
        # **일 하나에 알림 한 건**(dedup 은 일 id) — 이 판 전엔 죽은 워커의 요청이 30분 뒤 다시 돌고 실패면
        # `[머지 실패]` 가 갔다. 확인 불가로 세운 뒤 알림이 없으면 그 저장소 큐가 소리 없이 선다(tick 보고에만
        # 남는다). 요구 종류(`blocked`)다 — 사람이 체크아웃을 보고 풀어야 끝난다.
        _notify({"issue_id": p.get("issue"), "branch": p.get("branch"), "repo": repo}, "머지 확인 불가",
                f"{reason} — {repo} 저장소 큐가 섰다. 메인 체크아웃을 본 뒤 풀기: {release}",
                kind="blocked", dedup=f"merge_uncertain:{wrow['id']}",
                about="", gist=f"{repo} 머지 확인 불가 — 저장소 큐가 섰다", of=rid)
    return out


def _seen_row(row):
    """사람이 「확인 불가 풀기」를 누를 때 본 요청의 모습 — 달라졌으면 그 누름은 버린다."""
    return [row["state"], row["detail"], row["updated"]]


def _landed(payload, row):
    """그 브랜치 끝이 이미 base 에 있나 — 끝나지 않은 머지가 남아 `_measure` 가 못 잰 체크아웃에서도 본다. 착지한 머지는 `failed` 로 안 푼다.
    등록이 막혀 못 보면 None 이다."""
    spec = config.merge_repo(_repo_key(row))
    if spec is None:
        return None
    return _measure_git(spec["path"], row["base"], row["branch"], tip=_put_tip(payload, row["id"]),
                                             head=row["head_sha"], unfinished=False, **_pc_kw(row), **_far_kw(payload))[0] == "merged"


def uncertain_release_hint(rid):
    """확인 불가를 푸는 길 한 줄 — `POST /merge/<id>/uncertain-clear` 를 치는 명령(`handle_uncertain_clear`).

    화면에서는 손댈 것의 확인 불가 행 시트·판에 같은 손잡이의 풀기 단추가 있다(이슈 #2413 판 2) — 알림 본문은 화면
    밖에서도 쓰게 명령으로 둔다."""
    return f"bin/console post /merge/{rid}/uncertain-clear"


def _settle_by_row(conn, wrow, row):
    """규칙 1 — 요청 행이 이미 `running` 이 아니면 그 상태대로 일을 정리한다.

    `merged` 면 대기 재개도 부른다 — 행을 `merged` 로 적은 뒤 재개 전에 죽으면 `wait:merge` 이슈가 영영
    안 깬다. 재개는 태그가 남은 이슈만 깨우므로 이미 깬 이슈를 두 번 띄우지 않는다(검토 f4)."""
    state = (row or {}).get("state") or "없음"
    result = {"request": wrow["payload"].get("request"), "row_state": state}
    if state == "merged":
        sha = ((row.get("detail") or "").split() or [""])[0]
        _resume_waiters(conn, row, sha)
        work.settle(conn, wrow["id"], "done", {**result, "verdict": "ok", "sha": sha},
                    how="row-final")
        return "merged"
    work.settle(conn, wrow["id"], "failed", result, how="row-final")
    return "failed"


def _measure(conn, wrow):
    """확인 불가 일 하나를 잰다 — "merged"·"failed"·"again"·"unknown:<사유>". 다시 머지하지 않는다. "again" 은 끊길 수 있는 집에서 돌던
    일(`payload["home"]`)이 아무것도 안 올린 채 끝난 것이다 — 요청을 대기로 돌렸다.

    잣대는 「요청 브랜치 끝이 개인 base(로컬 `<base>`)의 조상인가」 하나다(`_measure_git`). 잴 수 없으면(등록이 막힘, 메인 체크아웃에 끝나지 않은 머지, git 이 답을
    못 함) 일은 `uncertain` 그대로 두고 사람이 푼다."""
    p = wrow["payload"]
    rid, base, branch = p.get("request"), p.get("base"), p.get("branch")
    row = tracker.merge_req(conn, rid) if rid is not None else None
    if row is None or row["state"] != "running":
        why = _settle_riders(conn, p)
        return f"unknown:{why}" if why else _settle_by_row(conn, wrow, row)
    spec = config.merge_repo(p.get("repo") or config.MERGE_REPO_DEFAULT)
    if spec is None:
        return "unknown:등록 저장소가 막혔다"
    verdict, what = _measure_git(spec["path"], base, branch, tip=_put_tip(p, rid), head=row["head_sha"], **_pc_kw(row), **_far_kw(p))
    if verdict == "unknown":
        return f"unknown:{what}"
    merged, sha = verdict == "merged", what
    again = not merged and bool(p.get("home")) and _late_again(conn, row, p, wrow["id"])
    mine = _late_merged(conn, row, sha, base, branch, **_far_kw(p)) if merged else again or _late_failed(conn, row, branch)
    why = _settle_riders(conn, p)                      # 일을 닫기 앞에 — 여기서 또 죽거나 못 재면 다음 워커가 이 일로 마저 잰다
    if why:
        return f"unknown:{why}"
    if not mine:
        return _settle_by_row(conn, wrow, tracker.merge_req(conn, rid))
    if merged:
        work.settle(conn, wrow["id"], "done", {"verdict": "ok", "sha": sha}, how="measured")
        return "merged"
    if again:
        work.settle(conn, wrow["id"], "cancelled", {"verdict": "held", "summary": LATE_AGAIN_WHY}, how="measured")
        return "again"
    work.settle(conn, wrow["id"], "failed", {"verdict": "failed", "summary": LATE_FAILED_WHY},
                how="measured")
    return "failed"


def _settle_riders(conn, payload):
    """죽은 워커가 함께 태운 요청 가운데 `running` 인 것을 잰다(이슈 #20701) → 못 재는 까닭 또는 빈 글. base 에 들었으면 머지됨이고, 아니면
    대기로 돌린다 — 실패로 적지 않는다. 제 차례가 온 적이 없는 요청이다. 이미 머지됨이면 앞장(`_settle_by_row`)처럼 기다리던 이슈를
    깨운다 — 머지됨을 적고 깨우기 앞에서 죽었을 수 있다."""
    rows = []
    for r in (tracker.merge_req(conn, i) for i in payload.get("riders") or ()):
        if r and r["state"] == "running":
            rows.append(r)
        elif r and r["state"] == "merged":
            _resume_waiters(conn, r, ((r["detail"] or "").split() or [""])[0])
    if not rows:
        return ""
    spec = config.merge_repo(_repo_key(rows[0]))       # 묶음은 한 저장소다
    if spec is None:
        return "등록 저장소가 막혔다"
    lead = payload.get("request")
    together = (tracker.merge_req(conn, lead) or {}).get("state") == "merged"
    for row in rows:
        verdict, what = _measure_git(spec["path"], row["base"], row["branch"], tip=_put_tip(payload, row["id"]), head=row["head_sha"],
                                     **_pc_kw(row), **_far_kw(payload))
        if verdict == "unknown":
            return what
        if verdict == "failed":
            _put_back(conn, row["id"], REAPED)
            continue
        if together:
            for i in (lead, row["id"]):
                _set_bundle(conn, i, bundle=lead)
        _late_merged(conn, row, what, row["base"], row["branch"], **_far_kw(payload))
    return ""


# 죽은 머지를 잰 결과 — 브랜치 끝이 base 에 없다.
LATE_FAILED_WHY = "실행기가 머지 도중 멈췄다 — base 에 머지가 없다. 다시 등록하라"
CRASH_HEAD, TIMEOUT_HEAD = "예상 못 한 오류 — ", "merge 타임아웃 — "
# 게이트의 판정도 충돌도 아닌 실패의 머리(이슈 #20837) — 브랜치에 고칠 것이 없을 수 있어 5분 점검이 먼저 한 번 다시 줄에 세우고(`redfollow`),
# 수리 지시문은 「게이트가 졌고 큐가 섰다」고 말하지 않는다
RELEASED_HEAD = "확인 불가를 사람이 풀었다"
TROUBLE_HEADS = (CRASH_HEAD, TIMEOUT_HEAD, "실행기가 머지 도중 멈췄다", RELEASED_HEAD)


LATE_AGAIN_WHY = "워커가 관제소와 끊기거나 멈춰 올리지 못했다 — 다시 돈다"


def _late_again(conn, row, payload, wid):
    """끊길 수 있는 집에서 돌던 요청이 base 에 없다 — 대기로 돌린다(`_send_back`) → 돌렸나. 거짓이면 실패로 내려간다.

    끊긴 워커는 까닭을 이 PC 에 적어 두고 나간다. 그것이 없는데 여기서 돌던 것이면 워커가 죽은 것이다. 다른 PC 에서 돌던 것이면 그 PC 를 잃고
    집이 옮겨진 것이라 끊긴 것으로 친다."""
    home, was = payload["home"], payload.get("prev_detail")
    left = _left(_repo_key(row)).get("cut", {}).get(str(row["id"]))
    if left and left["work"] in (None, wid):
        return _send_back(conn, row, was, left["why"])
    if home != owner.pc_name():
        return _send_back(conn, row, was, f"{home} 에서 돌다 끝을 못 적었다(그 PC 가 끊겼거나 꺼졌다)")
    return _send_back(conn, row, was, "워커가 머지 도중 멈췄다", died=True)


def _put_tip(payload, rid):
    """올리기 바로 앞에 그 일에 적어 둔 끝(`_process`), 없으면 빈 글."""
    return (payload.get("tips") or {}).get(str(rid), "")


def _far_kw(payload):
    """다른 PC 에서 돌던 일이면 그렇게 재라는 인자."""
    return {"far": True} if payload.get("home") is not None and payload["home"] != owner.pc_name() else {}


def _measure_git(path, base, branch, *, pc="", tip="", head="", unfinished=True, far=False):
    """체크아웃 `path` 에서 「`branch` 끝이 로컬 `base` 의 조상인가」를 잰다 → ("merged", 줄인 sha) · ("failed", "")
    · ("unknown", 사유). sha 는 그 브랜치를 base 로 들인 첫 커밋(`--ancestry-path`)이다. failed 면 그 브랜치의 게이트
    임시 워크트리(`_gate-<브랜치>`, 생략 점검의 `_skip-<브랜치>`, 빨강을 견주던 `_base-<브랜치>`)를 치운다. `pc` 는 그 브랜치가 있는 다른 PC 다.

    워커가 죽은 뒤에도 브랜치는 움직이고 지워진다. `tip`(올리려던 끝)이 있으면 이름 대신 그것으로 잰다. 없는데 브랜치도 없으면 등록 때의
    끝 `head` 로 잰다. `unfinished` 가 거짓이면 끝나지 않은 머지가 있어도 이력만 본다.

    `far` 는 집을 넘겨받은 뒤 옛 집의 일을 재는 것이다. 여기 없는 커밋은 안 든 것이다(기준 브랜치의 이력은 다 있다). 옛 집이 밀고 간 것이 원격에만 있을 수 있어
    `origin/<base>` 도 본다."""
    ref = tip or _ref({"branch": branch, "pc": pc})
    if unfinished and _git(path, "rev-parse", "-q", "--verify", "MERGE_HEAD")[0] == 0:
        return "unknown", "메인 체크아웃에 끝나지 않은 머지가 있다"
    rc, out, err = _git(path, "merge-base", "--is-ancestor", ref, base)
    if rc not in (0, 1) and head and not tip and _git(path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")[0] == 1:
        ref = head
        rc, out, err = _git(path, "merge-base", "--is-ancestor", ref, base)
    if far and rc not in (0, 1) and _git(path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")[0] == 1:
        rc = 1
    elif far and rc == 1 and _git(path, "merge-base", "--is-ancestor", ref, f"refs/remotes/origin/{base}")[0] == 0:
        rc, base = 0, f"refs/remotes/origin/{base}"
    if rc not in (0, 1):
        line = ((err or out or f"rc={rc}").splitlines() or [""])[0]
        return "unknown", f"git {line[:150]}"
    if rc == 0:
        _rc, listing, _e = _git(path, "rev-list", "--ancestry-path", "--reverse",
                                f"{ref}..{base}")
        first = (listing.splitlines() or [ref])[0]
        rc2, sha, _e = _git(path, "rev-parse", "--short", first)
        return "merged", (sha if rc2 == 0 and sha else "?")
    _cleanup_temp_worktree(path, os.path.join(path, ".worktrees", f"_gate-{branch}"))
    _cleanup_temp_worktree(path, os.path.join(path, ".worktrees", f"_skip-{branch}"))   # 생략 점검(이슈 #2285)
    _cleanup_temp_worktree(path, os.path.join(path, ".worktrees", f"_base-{branch}"))   # 진 시험 다시 돌기(이슈 #20121)
    return "failed", ""


def _late_merged(conn, row, sha, base, branch, allowed=("running",), far=False):
    """잰 결과가 「머지됐다」 — 요청을 `running`(`allowed`)에서 `merged`
    로(detail 첫 토큰이 sha), 로그·알림·대기 재개·조정자 사건. 요청이 그새 그 상태가
    아니면 아무것도 안 하고 False. `far` 면 끊긴 집이 남긴 것이라 그 집이 졌을 뒷일(push, 배포)을 여기서 진다."""
    rid = row["id"]
    detail = f"{sha} — 확인 불가 뒤 잼: 실행기가 머지 도중 멈췄고 머지는 {base} 에 있다"
    if not tracker.merge_req_mark_if(conn, rid, allowed, "merged", detail, also=_owes(conn, row, far=far)):
        return False
    _log(conn, row["issue_id"],
         f"{tracker.MERGED_LATE_LOG_HEAD} {branch} → {base} ({sha}) — 워커가 도중에 멈췄다. "
         "커밋 기록·트리 대조는 건너뛰었다(워크트리는 정리 스윕이 마저 한다)")
    _notify(row, "머지 완료(늦은 확인)",
            f"{sha} — 워커가 머지 도중 멈췄고 머지는 {base} 에 있다", kind="merge")
    _resume_waiters(conn, row, sha)
    # 조정자 사건 — 죽은 워커는 `process` 래퍼의 사건에 못 닿았다. 규칙 1(행이 이미 끝남)에서는
    # 부르지 않는다: `coord.record_event` 는 멱등이 아니라 이미 낸 사건이 두 번 들어간다.
    _coord_after(rid, "ok", detail)
    return True


def _late_failed(conn, row, branch, allowed=("running",)):
    """잰 결과가 「머지가 없다」 — 요청을 `running`(`allowed`)에서 `failed` 로, 로그·알림·조정자 사건. 수리 세션도
    정지도 없다(빨강을 본 것이 아니다). 요청이 그새 그 상태가 아니면 False."""
    rid = row["id"]
    note = _note(row, "머지 실패(확인 불가 뒤 잼)", LATE_FAILED_WHY, about="", gist="확인 불가였던 머지가 결국 실패했다")
    if not tracker.merge_req_mark_if(conn, rid, allowed, "failed", LATE_FAILED_WHY, also=_also(note, "failed")):
        return False
    _log(conn, row["issue_id"], f"[머지 실패] {branch} — {LATE_FAILED_WHY}")
    note(owed=True)
    _coord_after(rid, "failed", LATE_FAILED_WHY)
    return True


def clear_uncertain(conn, rid):
    """사람이 확인 불가를 푼다 — (풀었나, 한 줄). 저장소의 집이 다른 PC 면 첫 값이 None 이다: 여기서 안 재고, 부른 쪽이 그 집의 워커를
    깨운다. 관제소의 체크아웃은 집을 뒤따라가는 사본이라 여기서 재면 착지한 머지를 실패로 적는다. 그 집이 안 닿으면 아무것도 안 적는다.

    **먼저 다시 잰다**(`_measure`) — 사람이 메인 체크아웃을 정리했으면(예: 훅 도중 죽어 커밋은 base 에
    있는데 남은 `MERGE_HEAD` 를 `git merge --quit` 로 걷음) 진실대로 `merged`·`failed` 로 정리한다.
    풀기가 언제나 `failed` 면 base 에 있는 머지를 실패로 적고 `wait:merge` 후속도 안 깬다.
    그래도 잴 수 없을 때만 일을 `cancelled` 로 풀고, 요청은 `running` 이면 `failed` 로 내린다.
    하위 설계 4 의 8.1 은 개인 큐의 확인 불가를 주인이 푼다고 했고, 개인 모드의 주인은 토큰을 가진
    한 사람이다. 일은 요청의 `work_id` 만이 아니라 페이로드의 `request` 로도 찾는다 — `work_id`
    기록이 실패한 행(`_merge_local`)도 그 저장소를 막으므로 풀 길이 있어야 한다."""
    row = tracker.merge_req(conn, rid)
    if row is None:
        return False, "없는 요청이다"
    mine = [w for w in work.open_rows(conn, "merge_local")
            if w["id"] == row.get("work_id") or rid in (w["payload"].get("request"), *w["payload"].get("riders", ()))]
    if not mine:
        return False, "확인 불가 상태가 아니다"
    try:
        home = mergehome.where(_repo_key(row))
    except farside.Trouble as e:
        return False, f"{e.why} — 잠시 뒤 다시 누른다"
    if home is not None:
        if home and (why := mergehome.unreachable(home)):
            return False, f"{why}. 집이 닿아야 한다 — 닿은 뒤 다시 누른다"
        for w in mine:
            work.ask_release(conn, w, {"request": rid, "was": _seen_row(row), "at": tracker._now()})
        return None, f"집({home or mergehome.HUB_WORD})에서 다시 잰다. 거기서도 못 재면 거기서 푼다"
    measured = []
    for w in mine:
        try:
            verdict = _measure(conn, w)
        except Exception as e:  # noqa: BLE001 — 재기 실패는 「잴 수 없다」와 같다
            verdict = f"unknown:재다가 오류 — {_crash_summary(e)[:150]}"
        if verdict in ("merged", "failed"):
            measured.append(verdict)
    if measured:
        label = "머지됨" if "merged" in measured else "실패"
        return True, f"다시 재서 정리했다 — {label}"
    return _release_uncertain(conn, rid, row, mine)


def _release_uncertain(conn, rid, row, mine):
    """잴 수 없는 확인 불가를 사람의 말대로 푼다 → (풀었나, 한 줄). `row` 는 누른 요청, `mine` 은 그 일들이다."""
    why = RELEASED_HEAD
    # **요청을 먼저 내리고 일을 닫는다**(이슈 #20701) — 여기는 저장소 락이 없다. 일부터 닫으면 그 사이에 도는 워커가 「일은 끝났는데
    # `running` 인 요청」으로 보고 대기로 되살린다(`reap_lost_running`). 한 묶음이던 요청도 머지됐는지 모르기는 같아 함께 내린다.
    marked = tracker.merge_req_mark_if(conn, rid, ("running",), "failed", why)
    lowered = []
    for i in dict.fromkeys(i for w in mine for i in (w["payload"].get("request"), *w["payload"].get("riders", ()))):
        if i is not None and i != rid and tracker.merge_req_mark_if(conn, i, ("running",), "failed", why):
            lowered.append(i)
    cleared = [w["id"] for w in mine if work.settle(conn, w["id"], "cancelled", {}, how="human")]
    if not cleared and not marked and not lowered:
        return False, "확인 불가 상태가 아니다"
    _log(conn, row["issue_id"],
         f'[확인 불가 풀기] {row["branch"]} — 사람이 풀었다'
         + (". 요청은 failed 로 내렸다 — 메인 체크아웃을 본 뒤 다시 등록하라" if marked
            else f'. 요청은 그대로다(지금 {(tracker.merge_req(conn, rid) or {}).get("state")})'))
    if marked:
        _coord_after(rid, "failed", why)
    for i in lowered:
        other = tracker.merge_req(conn, i)
        _log(conn, other["issue_id"], f'[확인 불가 풀기] {other["branch"]} — 한 묶음이던 큐 {rid} 를 사람이 풀었다. '
                                      "메인 체크아웃을 본 뒤 다시 등록하라")
        _coord_after(i, "failed", why)
    return True, "확인 불가를 풀었다" + ("" if marked else " — 요청 상태는 그새 바뀌었다")


def _coord_after(rid, verdict, summary):
    """조각의 머지 결과를 조정자 우편에 넣고 콘솔을 찌른다. 실패는 삼킨다 — 머지는 이미
    사실이다. 보내기는 콘솔이 한다(`coord.poke`, spec 8절)."""
    kind = _COORD_FINAL.get(verdict)
    if kind is None:
        return
    try:
        import coord  # 지연 import — 워커는 조정자를 평소 모른다
        conn = tracker.connect()
        try:
            row = tracker.merge_req(conn, rid)
            if row is None:
                return
            text = (f"{row['branch']} → {row['base']} ({row['detail']})" if kind == "merge"
                    else f"{row['branch']} — {(summary or row['detail'] or '')[:200]}")
            eid = coord.record_event(conn, row["issue_id"], kind, text)
        finally:
            conn.close()
        if eid:
            coord.poke()
    except Exception as e:  # noqa: BLE001
        print(f"[merge_worker] 조정 사건 기록 실패({rid}): {e}", file=sys.stderr, flush=True)


def _process(rid, prev_detail=_UNSET):
    """한 항목을 끝까지 처리한다. (ok, 요약, verdict).

    verdict 로 큐 진행을 가른다 — "conflict" 는 다음으로, "gate_red"(기준 브랜치가
    의심되는 빨강, 이슈 #20837 — 의심이 없는 빨강은 "failed" 로 다음으로 간다)와
    "sync_conflict"(포크가 원 저장소를 따라 받다 충돌, 이슈 #2420)는 정지,
    "contention"(이슈 #551 — index.lock·더티 트리 경합, 충돌 아님)은 conflict
    처럼 다음으로 가되 수리 세션 없이 재등록만 청하고,
    "held" 는 approved 로 되돌려 다음 tick 에 맡긴다(단, 아래 상태 문턱에
    걸린 held 는 상태를 안 건드린다 — 이미 approved/running 이 아닌 행을
    함부로 approved 로 승격하면 안 된다). run_gate 의 `보류:`(이슈 #803 —
    원격 인프라 실패·게이트 도중 움직인 브랜치)도 held 인데, 세 번 연속이면
    contention 으로 내린다.

    **입구에서 상태를 한 번 더 거른다**(2026-08-20 독립 리뷰 Important —
    재현: process 를 같은 rid 로 두 번 부르면 두 번째가 실제로 다시
    머지하거나, 이미 끝난 항목을 게이트 재실행 중 일시 오류로 failed/
    gate_red 로 뒤집어 drain 이 큐 전체를 세운다). 재생·중복 POST 로
    `/merge/<id>/run` 이 두 번 와도, 자동 워커가 같은 rid 를 두 번 집어도
    이 문턱이 막는다 — 버튼이 안 보이는 건 UI 수준 방어일 뿐 코드 수준
    가드가 아니다.

    - merged/failed/canceled(종결) — 그대로 거절, 상태는 안 건드린다.
    - waiting(승인 대기) — 사람이 승인 버튼으로 approved 로 올려야 한다.
      여기서 승격시키면 승인 게이트가 무의미해진다.

    **이 문턱은 동시 제출(진짜 경합)까지는 못 막는다**(2026-08-20 독립
    리뷰 round 2 재현: 두 스레드가 거의 동시에 `/merge/<id>/run` 을 치면
    둘 다 이 read-then-branch 를 통과할 수 있다 — `merge_req_mark` 는
    UPDATE 일 뿐 compare-and-swap 이 아니라 아무도 행을 "선점"하지 않는다.
    특히 base 가 이미 merged 인 빠른 경로는 여기부터 `git merge --no-ff`
    까지 상태 변경이 전혀 없어 두 스레드가 나란히 같은 체크아웃에 git 을
    건다). **진짜 방어는 락이다** — `merge_queue.run` 이 그 행 저장소의 `merge_worker.
    acquire_lock(repo)` 을 쥐고서만 이 함수를 부른다(`drain` 도 이미 그렇게
    한다). `process` 자신은 락을 잡지 않는다 — Linux `flock(2)` 는 같은
    프로세스 안에서도 파일서술자가 다르면 서로 독립으로 경합하므로
    (실측: `/tmp/flock_test.py`, task-5-report.md round-2 참조), `process`
    가 제 락을 또 잡으면 이미 락을 쥔 `drain` 의 루프 안에서 매 항목마다
    즉시 실패한다. 아래 `running` 마크는 그 위에 얹는 **관측성·창 축소**
    일 뿐 락의 대체가 아니다 — 동시 두 번째 호출이 "approved" 대신
    "running" 을 보게 해 상태를 정직하게 유지한다."""
    conn = tracker.connect()
    try:
        row = tracker.merge_req(conn, rid)
        if row is None:
            return False, "없는 요청이다", "held"
        if row["state"] not in MERGE_PROCESSABLE_STATES:
            if row["state"] == "waiting":
                reason = (f'큐 {rid} 는 아직 승인 대기(waiting)다 — 관제소 '
                          "승인 버튼으로 approved 로 올린 뒤에 처리한다")
            else:
                reason = f'이미 {row["state"]} 상태다 — 다시 처리하지 않는다'
            return False, reason, "held"
        # 문턱을 통과하자마자 running 으로 찍는다 — 락이 진짜 방어선이고
        # 이건 그 위의 관측성/창 축소일 뿐이다(위 docstring).
        _mark(conn, rid, "running", "처리 중")
        _progress_pick(conn, rid)                      # 집은 때(이슈 #1328 D1)
        # 다른 PC 의 브랜치는 읽기 직전에 받는다(이슈 #20676). 모르는 저장소는 `precheck` 이 거른다
        row = _follow_issue(conn, row)
        came, reason, terminal = _pull(row) if _spec(row) else ("", "", False)
        if reason and not terminal:
            return _hold_far(conn, rid, row, reason, prev_detail)
        if not reason:
            reason, terminal = precheck(row)
        # `precheck` 이 미등록 저장소를 이미 terminal 로 걸렀다 — 여기까지
        # 왔으면 spec 은 None 이 아니다(그 순서를 뒤집지 마라).
        spec = _spec(row)
        if reason and terminal:
            # **다시 집어도 같은 답인 거절은 큐에서 내린다**(이슈 #165 사각 1).
            # `approved` 로 되돌리는 held 와 갈리는 지점이고, 갈라야 하는
            # 이유는 held 의 전제("사람이 정리하면 풀린다")가 여기선 거짓이기
            # 때문이다 — 등록한 이슈가 닫혔으면 풀 사람이 없다.
            #
            # **수리 세션은 안 띄운다**: 충돌·게이트 red 는 워크트리에서 고쳐
            # 재등록할 대상이 있지만, 브랜치가 없으면 고칠 것이 없다.
            # 사람에게 알리는 것으로 끝낸다 — 한 번 나고 끝이라 held 의
            # 중복 억제(아래)와 달리 억제할 반복이 없다.
            note = _note(row, "머지 실패", reason, about="", gist="머지가 실패했다 — 사유를 보고 다시 등록")
            owed = _mark(conn, rid, "failed", reason, note=note)
            _log(conn, row["issue_id"],
                 f'[머지 실패] {row["branch"]} — {reason[:150]}')
            note(owed=owed)
            return False, reason, "failed"
        if reason:
            # **같은 사유면 다시 알리지 않는다**(최종 리뷰 C4): 보류된 행은
            # `approved` 로 남아 5분마다 다시 뽑히고, 그때마다 알리면 폰이
            # 하루 288 번 울린다. 겹침의 단골이 `dev-menus.json`(시안 메뉴 —
            # 사실상 상시 수정)이라 가정이 아니라 실측된 상시 상태다.
            # 비교 기준은 **직전에 저장돼 있던 detail**(=지난번 보류 사유)
            # 이다. drain 은 claim 이 그 값을 "처리 중" 으로 덮기 전에 읽어
            # `prev_detail` 로 넘긴다. 사유가 **바뀌면** 다시 알린다 —
            # 목적은 반복을 죽이는 것이지 입을 막는 것이 아니다.
            last, note = row["detail"] if prev_detail is _UNSET else prev_detail, None
            if reason != (last or ""):
                note = _note(row, "머지 보류", reason, about="", gist="머지가 보류됐다 — 사유를 보고 풀어라")
            owed = _mark(conn, rid, "approved", reason, note=note)
            if note:
                note(owed=owed)
            return False, reason, "held"
        repo_path = spec["path"]
        # **포크는 게이트 전에 원 저장소를 따라 받는다**(이슈 #2420) — base 가 움직이면 아래 `base_is_merged` 와 게이트가
        # 따라 받은 base 를 본다. 그래서 precheck 뒤, base 를 처음 읽기 앞이다.
        sync_note = ""
        if spec.get("sync"):
            _mark(conn, rid, "running", f'{spec["sync"]["ref"]} 를 따라 받는 중')
            _guard(conn)                               # 따라 받기도 기준 브랜치를 옮긴다
            kind, summary = run_sync(spec, _ref(row), rid)
            _guard(conn)
            if kind == "hold":
                held, _k, reason = _hold_next(conn, rid, row, prev_detail, summary)
                return held or _fail_holds(conn, rid, row, reason, why=_SYNC_HOLDS_WHY, prefix=_SYNC_HOLDS_PREFIX)
            if kind == "conflict":
                _mark(conn, rid, "failed", summary, _owes(conn, row, "sync_conflict", summary))
                _log(conn, row["issue_id"], f'[머지 실패] {row["branch"]} — {summary[:400]}')
                return _halt_and_repair(conn, rid, row, summary, "sync_conflict")
            sync_note = summary
        seat = _SEAT.get()                             # 태운 요청은 자리에 있다(이슈 #20701)
        gate_note = ""                                 # 완료 줄과 실패 행의 꼬리 — 무엇으로 초록이라 봤나
        gated = None                                   # 게이트한 M(run_gate) — 게이트를 건너뛰면 None
        msg = _merge_msg(row)
        # **기록 저장소는 브랜치가 base 를 담아도 M 에서 기록을 본다**(이슈 #1527, 설계 5장) — 세션이 전체 시험을
        # 의무로 돌지 않으니 `base_is_merged` 만으로 건너뛰면 한 번도 시험 안 된 트리가 들어간다. 기록 CLI 는 M 의
        # 임시 워크트리에만 있으므로 run_gate 로 간다. CLI 가 없거나 깨졌으면 run_gate 가 `_LEDGER_OLD_SKIP` 을
        # 내고 옛 생략 갈래로 온다. 기록 저장소가 아니면 지금 그대로다.
        ledger = bool(spec.get("gate_ledger"))
        merged_base = base_is_merged(repo_path, row["base"], came or _ref(row))
        # **정지를 건 이슈의 행은 게이트를 건너뛰지 않는다**(이슈 #1527, 설계 6장) — 그 행의 머지 트리 초록이 정지를
        # 푸는 근거라, 브랜치가 base 를 담았다는 것만으로 건너뛰면 근거 없이 풀린다. 기록 재사용(같은 트리 초록)은
        # 근거로 친다. 허용 목록 생략(`allow:`)과 옛 규칙의 생략(`_LEDGER_OLD_SKIP`)은 안 친다 — 옛 생략을 막으려고
        # `merged_base` 를 거짓으로 넘긴다.
        releases = _halt_issue(conn, _repo_key(row)) == row["issue_id"]
        # **선언이 없는 저장소는 게이트가 없다**(이슈 #20089 작업 5, 결정 20089.2) — 명세의 `gate` 가 빈 목록이다. 돌릴 것이 없으니
        # 건너뛴 갈래(브랜치를 `--no-ff` 로 건다)로 가고 완료 줄에 그렇다고 남긴다. 있는데 깨진 선언은 명세가 안 서서 여기 못 온다.
        no_gate = not spec.get("gate")
        # 짧은 점검으로 머지하는 저장소(이슈 #20121)는 요청마다 잰다 — 브랜치가 base 를 담았어도 건너뛰지 않는다.
        quick = bool(spec.get("quick"))
        quick_note = ""
        gate_ran = (quick or ledger or not merged_base or releases) and not no_gate
        if quick:
            ok, summary, gated, quick_note = _gate_quick(conn, rid, row, spec, msg)
        elif gate_ran:
            _mark(conn, rid, "running", "게이트 실행 중 — 정지를 건 이슈의 행이다" if releases
                  else "게이트 실행 중 — 트리 기록을 본다" if merged_base
                  else "게이트 실행 중 — base 가 움직였다")
            ok, summary, gated = _gate_result(
                run_gate(spec, row["branch"], row["base"], rid, msg, **_pc_kw(row),
                         **({"merged_base": merged_base and not releases} if ledger else {}),
                         **({"riders": seat.riders} if seat is not None and seat.riders else {})))
            if ok and summary == _LEDGER_OLD_SKIP:
                gate_ran = False
        # **생략 갈래도 선언한 점검은 큐가 직접 돈다**(이슈 #2285) — 큐 2015 는 브랜치가 base 를 담아 게이트가 통째로
        # 빠졌고, 등록 초록 문구(pytest 뿐)가 안 잰 pubgate 고객사 적중이 main 에 들어갔다. 초록이면 잰 끝(sha)만 아래에서
        # 머지하고, 빨강·보류는 게이트 실패와 같은 갈래(`보류:` → 보류, 그 밖은 빨강)를 탄다.
        checked = None                                 # 생략 점검이 잰 브랜치 끝 — 점검을 안 돌았으면 None
        skip_red, red = False, gated or {}             # red 는 진 판이 잰 것 — 게이트의 기록이거나 생략 점검의 것이다
        if no_gate:
            gate_note = NO_GATE_NOTE
        if not gate_ran and spec.get("skip_check"):
            _mark(conn, rid, "running", "생략 점검 실행 중 — 브랜치가 base 를 담았다")
            ok, summary, checked = run_skip_check(spec, row["branch"], rid, **_pc_kw(row))
            if ok:
                gate_note = summary
            else:
                gate_ran, gated, skip_red, red, checked = True, None, True, checked or {}, None
        # 게이트가 도는 동안 집이 옮겨졌으면 초록이든 빨강이든 여기 것이 아니다 — 빨강을 적으면 새 집이 도는 요청을 실패로 내리고 큐를 세운다
        _guard(conn)
        # 허용 목록 생략(`allow:`)으로 머지된 행은 정지를 풀지 않는다(설계 6장, R13) — 해제 근거는 큐가 직접 돈 초록과
        # 같은 트리 기록 초록 둘뿐이다. 허용 목록 생략은 그 트리를 아무도 돌지 않았다.
        allow_skipped = gate_ran and ok and (gated or {}).get("skip") == "allow"
        # base 가 이미 지던 시험으로 빨간 채 올리는 머지(이슈 #20121)도 정지를 풀 초록이 아니다. 흔들린 시험만 넘긴 머지는 초록이다(이슈 #20837).
        base_red = bool((gated or {}).get("base_red"))
        chain = (gated or {}).get("chain") or []
        bundled = len(chain) > 1                       # 태운 것이 다 빠져 앞장만 남았으면 지금까지의 요청 하나와 같다
        if gate_ran:
            if not ok:
                if summary.startswith(WAIT_PREFIX):
                    # **남이 같은 트리를 돌리는 중이거나**(이슈 #1527) **임시 자리가 모자라거나**(이슈 #20354) **짧은 점검이
                    # 누구 탓인지 못 가려 한 번 더 돈다**(`_gate_quick`, 이슈 #20837) — 이 행의 빨강도
                    # 경합도 아니고, 이 행 탓도 아니라 보류 계수(`HOLD_LIMIT`)에 넣지 않는다. 같은 문안이면 다시 알리지 않는다.
                    return _wait_held(conn, rid, row, summary, prev_detail)
                if summary.startswith("보류:"):
                    # **게이트가 판정을 못 낸 것이지 빨강이 아니다**(이슈 #803, spec
                    # 9.2) — 원격이 인프라로 졌거나, 게이트
                    # 도중 브랜치가 움직였다. approved 로 되돌려 다음 tick 에 맡긴다.
                    # 연속 횟수는 detail 의 `보류(k/3):` 로 센다(표에 칸이 없다).
                    # 기준은 claim 이 detail 을 「처리 중」 으로 덮기 전에 drain 이
                    # 읽은 값이다 — 그걸 안 보면 보류가 영원히 1/3 이다. 사유가
                    # 같으면 다시 알리지 않는다(위 사전 점검 보류와 같은 억제).
                    held, k, reason = _hold_next(conn, rid, row, prev_detail, summary)
                    if held:
                        return held
                    # 세 번째는 경합이다 — 아래 경합 갈래를 그대로 탄다(행을 failed 로
                    # 내리고 알림 한 번, 큐를 세우지 않고 수리 세션도 띄우지 않는다).
                    summary = f"{_HOLDS_PREFIX} — {reason}"
                stop = ""                              # 진 요청이 줄을 세울 까닭(이슈 #20837)
                if summary.startswith("충돌:"):
                    verdict = "conflict"
                elif summary.startswith("경합:"):
                    verdict = "contention"
                elif bundled:
                    return _split_red(conn, rid, row, prev_detail, seat, chain, summary)
                else:
                    verdict = "gate_red"
                    if spec.get("gate_bundle"):
                        _set_bundle(conn, rid, pack=mergebundle.pack_text([rid]))      # 고쳐 다시 올려도 안 묶인다
                    if not quick:
                        row, summary = _red_again(conn, rid, row, summary, red.get("text"), skip_red, red.get("branch"))
                        if summary.startswith(AGAIN_WAIT):
                            return _wait_held(conn, rid, row, summary, prev_detail)
                        stop = _base_suspect(conn, row, spec, gated, red.get("text")) or _halt_stays(conn, row)
                    # 행에 적기 전에 붙인다 — 상한(`_too_many`)과 정지 집계가 적힌 글을 센다
                    summary = _halt_words(summary, stop) if stop else summary + NO_HALT_TAIL
                note = _note(row, "머지 경합", _contention_notice(row, summary),
                             about="", gist="머지가 연속 보류 끝에 경합으로 졌다 — 재등록" if summary.startswith(_HOLDS_PREFIX)
                             else "머지가 다른 git 작업과 겹쳤다 — 재시도하거나 재등록") if verdict == "contention" else None
                owed = _mark(conn, rid, "failed", summary, () if note else _owes(conn, row, verdict, summary), note=note)
                if verdict == "contention":
                    # **경합은 수리할 것이 없다**(이슈 #551) — index.lock·
                    # 더티 트리와의 순간 겹침이라 워크트리도 브랜치도 멀쩡
                    # 하다. `launch_repair` 를 띄우면 없는 충돌을 풀라는
                    # 세션이 뜨므로 안 띄운다. 큐는 conflict 처럼 이 항목만
                    # 내리고 다음으로 간다(drain 은 verdict 를 else 갈래로
                    # failed 에 센다). 사람에겐 재등록만 청한다.
                    #
                    # 괄호 설명은 원인을 말한다(이슈 #803) — 게이트의 3회 연속 보류에
                    # index.lock 경합의 설명을 붙이면 사람이 없는 git 겹침을 찾는다.
                    # 그 밖의 경합은 옛 문구 그대로다.
                    why = (_HOLDS_WHY if summary.startswith(_HOLDS_PREFIX)
                           else "다른 git 프로세스와 겹침, 충돌 아님")
                    _log(conn, row["issue_id"],
                         f'[머지 실패] {row["branch"]} — 경합({why}) — '
                         f'재등록하라: {summary[:120]}')
                    note(owed=owed)
                    return False, summary, verdict
                _log(conn, row["issue_id"],
                     f'[머지 실패] {row["branch"]} — {summary[:400]}')
                if stop:
                    return _halt_and_repair(conn, rid, row, summary, verdict)
                if verdict == "gate_red":
                    if not quick:
                        _release_unsuspected(conn, row)
                    return _red_one(conn, rid, row, summary)
                _repair_or_call(conn, rid, row, verdict, summary)
                return False, summary, verdict
            if summary.startswith(LEDGER_REUSE_HEAD):
                gate_note = summary                    # 기록 재사용 증적(plan 의 evidence 그대로, R5)
            if quick:
                gate_note = quick_note                 # 무엇을 돌았고 왜 머지했나
            # flaky 는 초록 게이트 하나에 한 번 적는다(이슈 #1322) — 원격과 로컬이 모두 run_gate
            # 하나로 모여 판정 하나를 내는 자리가 여기다. 뒤의 보류로 같은 요청이 다시 게이트를 돌아도 표의 유일
            # 제약이 같은 머지를 두 번 세지 않는다.
            #
            # 진 뒤 한 번 더 돈 요청이면 앞 판에서 진 시험도 흔들린 것이다(이슈 #20837). 허용 목록 생략은 그 트리를 아무도 안 돌아 통과가 아니다
            passed = [] if quick or allow_skipped else _passed(row, (gated or {}).get("branch"))
            _record_flaky(conn, row, [*((gated or {}).get("flaky") or ()), *passed])
            stale = bundled and _bundle_moved(conn, rid, row, prev_detail, seat, chain, repo_path, "게이트 도중")
            if stale:
                return stale
        else:
            _progress_skip(conn, rid)                  # 게이트 건너뜀(이슈 #1328 D7)
            # 생략 점검이 졌다가 다시 돌아 통과했다. 게이트가 진 요청이 그새 base 를 담아 건너뛴 것은 다시 돈 것이 아니다
            passed = _passed(row, checked) if checked is not None and tracker.merge_req_again(row).get("skip") else []
            _record_flaky(conn, row, passed)
        if passed:
            gate_note = " · ".join(x for x in (gate_note, f"다시 도니 통과: {_names(passed)}") if x)
        done_tail = "".join(f" · {n}" for n in (sync_note, gate_note) if n)
        # 실패 행 몫(이슈 #823 8.1). 재시도는 게이트를 새로 돌아 새 글을 얻지만 이번에 무엇으로 초록이라
        # 봤는지는 여기서 잃으면 어디에도 없다.
        #
        # **게이트 초록 뒤의 보류·실패는 재시도에서 게이트를 통째로 다시 돈다**(이슈 #1137,
        # 받아들인 비용) — 옛 경로는 초록이면 브랜치를 base 를 담은 커밋으로 밀어 재시도의
        # `base_is_merged` 가 참이었지만, 이제 브랜치를 안 건드린다. 스테이지 보류(#1088)
        # 한 번이 EdgeSquare 게이트 한 판(약 20분)을 더 쓴다. M 을 ref 로 남겨 재사용하는
        # 길은 합격선 밖이라 두지 않았다.
        fail_tail = f" — {gate_note}" if gate_note else ""
        # **게이트 뒤에도 스테이지를 다시 본다**(이슈 #1088) — precheck 은 게이트
        # 전이라, 게이트가 몇 분 도는 사이 auto-sync 가 `git add -A` 를 해 두면
        # 머지가 겹침과 무관하게 거절당해 failed 로 떨어졌다(큐 844). 짧게 기다려도
        # 남으면 precheck 과 같은 held 다 — 커밋되면 다음 tick 에 사람 손 없이 간다.
        staged_hold = _wait_index_clean(repo_path)
        if staged_hold:
            return _hold_plain(conn, rid, row, staged_hold, prev_detail)
        # **올리기 직전에 원천 PC 에서 한 번 더 받는다**(이슈 #20676) — 받아 둔 ref 는 그 PC 가 끊긴 사이의 커밋을 모른다. 아래의 막이들은
        # 여기서 받은 것을 본다. 못 받으면 올리지 않는다.
        far_tips = {}
        for m in chain if bundled else ({"rid": rid},):
            rider = next((r for r in seat.riders if r.row["id"] == m["rid"]), None) if bundled else None
            far_tips[m["rid"]], away, _gone = _pull(rider.row if rider else row)
            if away and rider is None:
                return _hold_far(conn, rid, row, away, prev_detail)
            if away:                                   # 혼자 섰을 때와 같은 보류다 — 여기서 알려야 제 차례가 같은 까닭으로 읽고 잠자코 있어도 된다
                _hold_far(conn, m["rid"], rider.row, away, rider.detail)
                rider.detail = _far_detail(away, rider.detail)
                _put_back(conn, rid, prev_detail)
                seat.again = True
                return False, f'묶음을 올리지 않았다 — 큐 {m["rid"]}: {away}', "held"
        # **게이트 뒤 브랜치가 움직였으면 올리지 않는다**(이슈 #1137 독립 리뷰 Important 1) —
        # run_gate 는 게이트가 끝난 순간만 대조하고, 위 스테이지 대기가 그 뒤 최대 30초다.
        # 그사이 들어온 커밋은 M 에 없으니 올리고 「머지 완료」 로 적으면 그 커밋이 머지된
        # 줄로 기록된다. 보류해 다음 tick 이 새 끝으로 다시 게이트한다. 이 확인 뒤로는 브랜치
        # 이름이 아니라 게이트한 끝(sha)만 쓴다 — 목록·3-way 머지·타임아웃 판정 모두.
        target = _ref(row)
        if bundled:
            target = gated["branch"]                   # 움직였는지는 올리기 직전에 사슬을 통째로 본다
        elif gated is not None:
            if _moved(repo_path, row, gated["branch"], far_tips[rid]):
                held, k, reason = _hold_next(conn, rid, row, prev_detail,
                                             f"보류: 게이트 뒤 {mergebundle.MOVED} — 다시 게이트한다")
                return held or _fail_holds(conn, rid, row, reason)
            target = gated["branch"]
        elif checked is not None:
            # 생략 점검(이슈 #2285)도 같다 — 잰 끝 뒤에 들어온 커밋은 아무도 안 쟀다. 잰 sha 만 머지한다.
            if _moved(repo_path, row, checked, far_tips[rid]):
                held, k, reason = _hold_next(conn, rid, row, prev_detail,
                                             f"보류: 생략 점검 뒤 {mergebundle.MOVED} — 다시 점검한다")
                return held or _fail_holds(conn, rid, row, reason)
            target = checked
        elif came:
            # 아무것도 안 잰 갈래도 처음 받은 끝만 올린다 — 「브랜치가 base 를 담았다」를 그 끝에서 봤다
            if _moved(repo_path, row, came, far_tips[rid]):
                held, k, reason = _hold_next(conn, rid, row, prev_detail, f"보류: 받아 온 뒤 {mergebundle.MOVED} — 다시 받는다")
                return held or _fail_holds(conn, rid, row, reason)
            target = came
        # 보류 경로는 **올릴 끝에서** 한 번 더 본다(이슈 #20114) — precheck 은 게이트 전이라 그 뒤 들어온 커밋을 못 봤고,
        # 덮인 산 파일은 git 에 없어 되살릴 수 없다.
        path_hold = hold_paths_reason(spec, row["base"], target)
        if path_hold:
            return _hold_plain(conn, rid, row, path_hold, prev_detail)
        # 3-way 머지도 만든 커밋의 sha 를 올리니 훅이 읽을 브랜치 이름을 준다(아래 ff 와 같은 이유).
        reflog = {"GIT_REFLOG_ACTION": f"merge {_hook_name(row)}"}
        # **커밋 목록은 머지 전에 걷는다**(이슈 #139) — 머지 뒤엔
        # `base..branch` 가 비어 아무것도 안 나온다. 박는 건 성사된 뒤다.
        exclude = {"exclude": spec["sync"]["ref"]} if spec.get("sync") else {}
        pending = branch_commits(repo_path, row["base"], target, **exclude)
        if bundled:
            # 태운 요청의 범위는 사슬에서 제 앞까지다 — 앞 요청이 담은 커밋을 두 번 적지 않는다
            pending = {rid: pending, **{m["rid"]: branch_commits(repo_path, m["base"], m["tip"], **exclude) for m in chain[1:]}}
            stale = _bundle_moved(conn, rid, row, prev_detail, seat, chain, repo_path, "게이트 뒤", far_tips)
            if stale:
                return stale
        # **게이트한 M 이 있으면 base 를 M 으로 fast-forward 한다**(이슈 #1137) — base 가
        # 게이트를 시작할 때의 끝 그대로일 때만이다. 그러면 base 에 들어가는 트리가 게이트한
        # 트리 자체다. 그사이 base 가 움직였으면 `_base_move_plan` 이 가른다: 끼어든 커밋이
        # 전부 auto-sync 면 곧장 3-way(claude-home 은 세션마다 auto-sync 가 끼어 그것까지
        # 재게이트하면 영영 못 올라간다 — 30일 58회 중 25회), 그 밖은 보류해 다음 tick 이
        # 새 끝에서 다시 게이트하고, 세 번째에도 움직였으면 굶주림을 끊으려 3-way 로 머지한다
        # (그 트리는 게이트가 못 본 것이라 `_tree_check` 가 결정 카드를 세운다 — 사용자 결정
        # 2026-10-16). 게이트를 건너뛴 경로(`base_is_merged`)와 게이트 대역은 종전대로
        # 브랜치를 `--no-ff` 로 건다 — 생략 점검을 돈 행은 브랜치 이름 대신 잰 sha 를 건다(이슈 #2285).
        #
        # `_git` 은 내부에서 TimeoutExpired 를 이미 삼켜 (124, "", 사유) 로
        # 눌러 담는다(모듈 상단 계약 주석) — 여기서 예외를 또 잡을 필요는
        # 없다. rc==124 로 타임아웃만 골라 구분된 메시지를 낸다(2026-08-20
        # 독립 리뷰 Minor: try/except 는 절대 발동하지 않는 죽은 코드였다).
        # 이 뒤에 죽으면 올라갔는지를 이것으로 잰다(`_measure_git`). 아무것도 안 잰 이 PC 의 브랜치는 이름뿐이라 안 적는다
        tips = {m["rid"]: m["tip"] for m in chain} if bundled else {rid: target} if target != _ref(row) else {}
        if tips:
            work.put({"tips": tips})
        how, fallback = "--no-ff", ""
        watch = _WATCH.get()

        def last_look():
            watch.up = False                           # 앞의 시도는 못 올리고 걷혔다
            _guard(conn)
            watch.up = True
        look = {"check": last_look} if watch is not None else {}
        for attempt in range(2):
            if gated is not None and not fallback:
                plan, n = _base_move_plan(repo_path, row["base"], gated["base"])
                if plan == "ff":
                    how = "ff"
                elif plan == "autosync" and not base_red and not bundled:
                    how, fallback = "--no-ff", (f'게이트 뒤 {row["base"]} 에 auto-sync {n}건만 '
                                                "끼어들어 3-way 로 머지했다")
                else:
                    # 사유에 끼어든 건수를 넣지 않는다 — 회차마다 달라 같은 보류가 매번 알린다.
                    held, k, _reason = _hold_next(
                        conn, rid, row, prev_detail,
                        f'보류: 게이트 도중 {row["base"]} 가 움직였다 — 다시 게이트한다')
                    if held:
                        return held
                    if base_red or bundled:
                        # 빨간 채로 올리는 근거는 잰 base 하나다 — 안 잰 조합을 3-way 로 올리지 않는다(이슈 #20121). 묶음도 같다
                        return _fail_holds(conn, rid, row, _reason)
                    how, fallback = "--no-ff", (f'게이트 도중 {row["base"]} 가 {k}회 연속 움직여 '
                                                "굶주림을 끊으려 3-way 로 머지했다")
            if how == "ff":
                # 훅이 머지한 브랜치를 읽는 자리(EdgeSquare post-merge 의 슬롯 회수)가
                # `GIT_REFLOG_ACTION` 이다 — 안 맞추면 「merge <M 의 sha>」 가 되어 브랜치를 잃는다.
                # 묶음이면 훅이 거둘 브랜치가 여럿이다 — `WATCHDOG_MERGED_BRANCHES` 로도 빈칸으로 이어 준다(이슈 #20701).
                names = " ".join(map(_hook_name, chain)) if bundled else _hook_name(row)
                rc, out, err = _git_merge_retrying_index_lock(
                    repo_path, "--ff-only", gated["merge"],
                    env_extra={"GIT_REFLOG_ACTION": f"merge {names}",
                               **({"WATCHDOG_MERGED_BRANCHES": names} if bundled else {})}, **look)
            else:
                rc, out, err = _merge_outside(repo_path, target, msg, reflog, **look)
            refused = rc not in (0, 124) and _ff_refused(out, err)
            if refused and watch is not None:
                watch.up = False                       # 거절이라 올라간 것이 없다 — 이 뒤의 예외는 올리기 전의 것이다
            if refused and how == "ff" and attempt == 0:
                how = "--no-ff"                        # 확인과 올리기 사이에 base 가 움직였다 — 다시 가른다
                continue
            break
        if refused:
            # 다시 가른 뒤에도(3-way 면 새 끝 위에 거듭 만든 뒤에도) 거절됐다 — base 가 거듭 움직이는 중이지 충돌이 아니다.
            held, k, reason = _hold_next(
                conn, rid, row, prev_detail,
                f'보류: fast-forward 직전 {row["base"]} 가 또 움직였다 — 다시 게이트한다')
            return held or _fail_holds(conn, rid, row, reason)
        how_txt = "게이트한 머지 커밋으로 fast-forward" if how == "ff" else "--no-ff"
        fb_tail = f" · {fallback}" if fallback else ""
        release = summary if releases and gate_ran and not allow_skipped and not base_red else None

        def finish(sha, late=False):
            kw = {"how_txt": how_txt, "tail": fb_tail + done_tail, "late": late, "release": release}
            done = (_finish_bundle(conn, row, spec, seat, chain, pending, **kw) if bundled else
                    _finish_merged(conn, row, spec, sha, pending=pending, tree=(sha, gated, target), **kw))
            # 짧은 점검만 돈 초록과 허용 목록 생략, base 가 지던 채 올린 머지는 그 트리를 다 잰 초록이 아니다(이슈 #20837)
            if gated is not None and not (quick or allow_skipped or base_red):
                _put_green(conn, row, repo_path, gated, "" if how == "ff" else sha)
            return done

        def landed():
            """시한에 끊긴 머지가 성사됐나. 묶음은 사슬의 끝이 HEAD 에 들었나로 잰다 — 방금 만든 커밋이라 예전 머지와 헷갈리지 않고,
            늦은 훅이 도는 사이 그 위에 커밋이 더 얹혔어도 맞다."""
            if not bundled:
                return _merge_landed(repo_path, target)
            return _git(repo_path, "merge-base", "--is-ancestor", gated["merge"], "HEAD")[0] == 0
        up = bundled and (rc == 0 or landed())
        if up:
            tops = {m["rid"]: m["merge"][:12] for m in chain}
            for r in seat.riders:
                r.sha = tops.get(r.row["id"], "")
            rc = rc and 124                            # 올라갔는데 명령만 진 것은 시한에 끊긴 것과 같은 갈래다
        if bundled and not up:
            # 잰 커밋을 fast-forward 로 못 올린 것은 충돌이 아니라 체크아웃 사정(스테이지, 더티 트리, 시한)이고 앞장 탓인지도 모른다.
            # 앞장을 실패로 내리지 않고 보류한다 — 되풀이되면 앞장이 혼자 돌아 지금까지의 갈래를 탄다.
            _git(repo_path, "merge", "--abort")
            held, k, reason = _hold_next(conn, rid, row, prev_detail, f"보류: 잰 묶음을 못 올렸다: {(err or out)[:200]}")
            return held or _fail_holds(conn, rid, row, reason)
        if rc == 124:
            # **타임아웃은 "안 됐다"가 아니다**(최종 리뷰 C5). `git merge` 는
            # 커밋을 먼저 쓰고 **그 다음** post-merge 훅을 돌린다 —
            # EdgeSquare 의 post-merge 는 `bin/dev-restart` 를 부르므로 60초
            # 를 넘길 수 있고, 그때 죽으면 머지 커밋은 이미 develop 에 있다.
            # 확인 없이 failed 로 적으면 사람이 재시도해 게이트 20분을 다시
            # 돌고 `--no-ff` 를 또 걸어 **빈 머지 커밋을 하나 더** 얹는다
            # (이 판이 이미 세 태스크에서 세 번 고친 "이미 끝난 머지를 다시
            # 돌린다" 부류다).
            if landed():
                # **`MERGE_HEAD` 를 여기서 걷어낸다**(Fix A · 2026-08-21
                # /tmp 실측). 훅 도중 kill 이면 커밋은 남았는데 `MERGE_HEAD`
                # 도 남아 있다. 그대로 두면 **다음 항목이 큐를 막는다** —
                # 실측: 다음 `git merge` 가 `fatal: You have not concluded
                # your merge (MERGE_HEAD exists).` rc=128 로 떨어진다. 형제
                # 갈래(미성사)가 오늘 안 막히는 건 거기 `--abort` 가 우연히
                # 치워 주기 때문일 뿐, 이 갈래엔 그런 게 없었다.
                #
                # `--abort` 가 아니라 `--quit` 인 이유는 **뜻**이다 — 우리는
                # 이 머지를 성사로 받아들인다. 실측상 `--quit` 은 머지
                # 커밋을 그대로 두고(부모 2개 유지) 관련 없는 dirty 파일도
                # 안 건드린다(둘 다 실측).
                _git(repo_path, "merge", "--quit")
                rc2, sha, _e = _git(repo_path, "rev-parse", "--short", "HEAD")
                sha = sha if rc2 == 0 else "?"
                return finish(sha, late=True)
            # 진짜로 안 남았을 때만 실패다 — 형제 갈래(rc != 0)와 같은 폭의
            # 뒷정리를 한다(abort · 로그 · 알림 · 수리 세션). 이 갈래만
            # `_log`·`_notify`·`launch_repair` 가 빠져 있었다.
            detail = (f"{TIMEOUT_HEAD}커밋은 남지 않았다, abort 시도함: "
                      + (err or out)[:200])
            _git(repo_path, "merge", "--abort")
            _mark(conn, rid, "failed", detail + fail_tail, _owes(conn, row, "conflict", detail))
            _log(conn, row["issue_id"],
                 f'[머지 실패] {row["branch"]} — {detail[:120]}{fail_tail}')
            _repair_or_call(conn, rid, row, "conflict", detail)
            return False, "머지 타임아웃", "conflict"
        if rc != 0:
            _git(repo_path, "merge", "--abort")
            detail = (err or out)[:400]
            if _is_staged_refusal(repo_path, out, err):
                # 위 확인과 머지 명령 사이에 스테이지가 끼었고 재시도 폭 안에 안
                # 풀렸다(이슈 #1088) — 경합 failed 가 아니라 held 다.
                staged, _e = staged_paths(repo_path)
                return _hold_plain(conn, rid, row, _staged_reason(staged or ["그새 커밋됨"]), prev_detail)
            if _is_contention_error(out, err):
                # 재시도를 다 쓰고도 메인 체크아웃의 lock·더티 트리가 안
                # 풀렸다(이슈 #551) — 게이트 경로와 같은 이유로 수리 세션은
                # 안 띄운다: 고칠 것이 없고 재등록이 답이다.
                detail = f"경합: 머지 실패 — abort 했다: {detail[:300]}"
                note = _note(row, "머지 경합", _contention_notice(row, detail),
                             about="", gist="머지가 다른 git 작업과 겹쳤다 — 재시도하거나 재등록")
                owed = _mark(conn, rid, "failed", detail + fail_tail, note=note)
                _log(conn, row["issue_id"],
                     f'[머지 실패] {row["branch"]} — 경합(다른 git '
                     f'프로세스와 겹침, 충돌 아님) — 재등록하라: '
                     f'{detail[:120]}{fail_tail}')
                note(owed=owed)
                return False, detail, "contention"
            detail = f"충돌: {detail}"           # 나중에 뜨는 수리도 이 머리로 충돌인 줄 안다(`manual_verdict`, 이슈 #20837)
            _mark(conn, rid, "failed", detail, _owes(conn, row, "conflict", detail))
            _log(conn, row["issue_id"],
                 f'[머지 실패] {row["branch"]} — {detail[:120]}')
            _repair_or_call(conn, rid, row, "conflict", detail)
            return False, f"머지 실패(충돌 등) — abort 했다", "conflict"
        rc2, sha, _e = _git(repo_path, "rev-parse", "--short", "HEAD")
        sha = sha if rc2 == 0 else "?"
        return finish(sha)
    finally:
        conn.close()


def _finish_merged(conn, row, spec, sha, *, how_txt, tail, pending, late=False, tree=None, release=None):
    """base 에 올라간 요청 하나를 끝맺는다 → `_process` 의 결과. 머지됨 표시, 로그, 커밋 기록, 트리 대조, 정지 해제, 워크트리 치우기,
    기다리던 이슈 깨우기의 차례다.

    `late` 는 merge 명령이 시한에 끊겼는데 커밋은 남은 때다. `pending` 은 올리기 전에 걷은 `branch_commits` 의 결과, `tree` 는 대조할
    `(올라간 끝의 sha, 게이트 기록, 올린 브랜치의 끝)` 이고 없으면 대조하지 않는다(묶음). `release` 는 이 머지가 정지를 풀 초록이면 그
    게이트 요약이다(이슈 #1527)."""
    rid, repo_path = row["id"], spec["path"]
    if late:
        _mark(conn, rid, "merged", f"{sha} — merge 명령은 타임아웃했지만 커밋은 남았다"
                                   "(post-merge 훅이 늦은 것으로 보인다)", _owes(conn, row))
        _log(conn, row["issue_id"],
             f'{tracker.MERGED_LOG_HEAD} {row["branch"]} → {row["base"]} {how_txt} '
             f'({sha}) — merge 명령은 타임아웃했지만 커밋은 남았다. '
             f"post-merge 훅(슬롯 재기동)이 끝났는지 확인해라{tail}")
        _notify(row, "머지 완료(타임아웃)",
                f"{sha} — 커밋은 남았다. 훅이 끝났는지 확인해라", kind="merge")
    else:
        _mark(conn, rid, "merged", sha, _owes(conn, row))
        # push 는 저장소 축이다 — 이 줄이 "배치 규칙대로" 로 박혀 있으면
        # 머지 뒤 곧장 미는 저장소(이슈 #777)에서 거짓말이 된다.
        push_note = ("push 는 이 패스 끝에 자동(origin)"
                     if after_merge_push(spec) else "push 는 배치 규칙대로")
        _log(conn, row["issue_id"],
             f'{tracker.MERGED_LOG_HEAD} {row["branch"]} → {row["base"]} {how_txt} ({sha}) '
             f"— {push_note}{tail}")
    entries, err = pending
    _record_commits(conn, row, entries, repo_path, err)
    if tree is not None:
        _tree_check(conn, row, tree[0], repo_path, *tree[1:])
    if release is not None:
        _auto_release(conn, row, release)              # 정지를 건 이슈의 행이 초록으로 머지됐다(이슈 #1527)
    archive_after_merge(conn, row, sha)
    _resume_waiters(conn, row, sha)
    return True, f'{row["branch"]} → {row["base"]} 머지 완료({sha})', "ok"


# ── 묶음(이슈 #20701 판 3) ── 게이트 하나에 요청 여럿이다. 사슬(`run_gate` 기록의 `"chain"`)의 끝을 한 번에 올려 base 의 끝이 늘 게이트가
# 잰 트리가 되게 한다. 태운 요청을 대기로 되돌리는 것은 어느 길로 끝나든 `_get_off` 하나다.

def _set_bundle(conn, rid, **cols):
    """`pack`·`bundle` 칸을 적는다. 못 적어도 머지를 막지 않는다 — `pack` 이 비면 같은 묶음으로 한 번 더 돌 뿐이다."""
    try:
        tracker.merge_req_set_bundle(conn, rid, **cols)
    except sqlite3.Error as e:
        print(f"[merge_worker] 묶음 칸을 못 적었다({rid}): {e}", file=sys.stderr, flush=True)


def _bundle_moved(conn, rid, row, prev_detail, seat, chain, repo_path, when, far_tips=None):
    """잰 뒤로 사슬의 브랜치가 하나라도 움직였거나 태운 요청이 `running` 이 아니면(사람이 취소했다) 아무것도 안 올리는 `_process` 의 결과,
    그대로면 None. 보류는 움직인 요청에만 센다. 나머지는 집기 전 글로 돌아가고, 앞장은 온 때를 지닌 채 바로 다시 선다. `far_tips` 는
    요청마다 원천 PC 에서 방금 받은 끝이다(`_moved`)."""
    moved, gone = [], []
    for m in chain:
        off = _moved(repo_path, m, m["tip"], (far_tips or {}).get(m["rid"], ""))
        if m["rid"] != rid and (tracker.merge_req(conn, m["rid"]) or {}).get("state") != "running":
            gone.append(m["rid"])
        elif off:
            moved.append(m["rid"])
    if not moved and not gone:
        return None
    summary = f"보류: {when} {mergebundle.MOVED} — 다시 게이트한다"
    for i in moved:            # 앞장의 보류 글은 다시 줄에 서며 「줄에서 기다린다」로 덮인다 — 혼자 돌 표지는 칸에 남긴다
        _set_bundle(conn, i, pack=mergebundle.pack_text([i]))
    for r in seat.riders:
        if r.row["id"] in moved:
            k, reason, prev_reason = _next_hold(r.detail, summary)      # 두 번 보류된 요청은 태우지 않으니 상한에 안 닿는다
            r.detail = f"보류({k}/{HOLD_LIMIT}): {reason}"
            if reason != prev_reason:
                note = _note(r.row, "머지 보류", r.detail, about="", gist=f"머지가 보류됐다({k}/{HOLD_LIMIT}) — 사유를 보고 풀어라")
                if owner.worker():
                    r.note = note           # 상태는 내릴 때(`_get_off`) 적는다
                else:
                    note()
    if rid in moved:
        held, _k, reason = _hold_next(conn, rid, row, prev_detail, summary)
        return held or _fail_holds(conn, rid, row, reason)
    _put_back(conn, rid, prev_detail)
    seat.again = True
    why = [f"큐 {_queue_ids(ids)} {what}" for ids, what in ((moved, "의 브랜치가 움직였다"), (gone, "이 대기에서 내려갔다")) if ids]
    return False, f"묶음을 올리지 않았다 — {', '.join(why)}", "held"


def _split_red(conn, rid, row, prev_detail, seat, chain, summary):
    """둘 이상을 잰 게이트가 빨강이다 — 누구 탓인지 모르니 저장소를 세우지도 수리 세션을 띄우지도 않고, 반으로 갈라 다시 세운다. 그새 취소된
    요청은 뺀다. 하나가 남아도 그 하나를 잰 빨강이 아니라 혼자 다시 돈다."""
    rows = {rid: row, **{r.row["id"]: r.row for r in seat.riders}}
    ids = [m["rid"] for m in chain if m["rid"] == rid or (tracker.merge_req(conn, m["rid"]) or {}).get("state") == "running"]
    parts = mergebundle.split(ids) if len(ids) > 1 else [ids]
    line = f'묶음이 빨강이라 갈라 다시 돈다 — 큐 {" / ".join(_queue_ids(p) for p in parts)}'
    for part in parts:
        for i in part:                                 # 대기로 돌리기 앞에 — 사이에 죽어도 같은 묶음으로 또 돌지 않는다
            _set_bundle(conn, i, pack=mergebundle.pack_text(part))
            _log(conn, rows[i]["issue_id"], f'[머지 묶음] {rows[i]["branch"]} — {line}: {summary[:300]}')
    _put_back(conn, rid, prev_detail)
    seat.again = True
    return False, line, "held"


def _finish_bundle(conn, row, spec, seat, chain, pending, **kw):
    """한 번에 올라간 요청들을 차례로 끝맺는다 → 앞장의 결과. 하나의 끝맺기가 던져도 나머지는 끝맺는다 — 모두 이미 base 에 있다. 던진
    요청의 이슈 깨우기는 앞장이면 여기서, 태운 요청이면 `_get_off` 가 마저 한다.

    트리 대조(`_tree_check`)는 하지 않는다. 묶음은 잰 사슬의 끝을 fast-forward 로만 올려 그 커밋이 곧 게이트한 커밋이다."""
    lead, riders = row["id"], {r.row["id"]: r for r in seat.riders}
    kw["tail"] += f' · 한 묶음(큐 {_queue_ids(m["rid"] for m in chain)})'
    shas = {}
    for m in chain:
        rc, short, _e = _git(spec["path"], "rev-parse", "--short", m["merge"])
        shas[m["rid"]] = short if rc == 0 and short else m["merge"][:12]
    out = None
    for i, sha in shas.items():
        mine = riders[i].row if i in riders else row
        _set_bundle(conn, i, bundle=lead)
        try:
            res = _finish_merged(conn, mine, spec, sha, pending=pending[i], **kw)
            threw = False
        except Exception as e:  # noqa: BLE001 — 머지는 이미 사실이다
            print(f"[merge_worker] 묶음의 끝맺기가 멈췄다({i}): {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)
            _log(conn, mine["issue_id"], f'[머지 뒤처리 실패] {mine["branch"]} ({sha}) — 머지는 {mine["base"]} 에 있다: {_crash_summary(e)[:150]}')
            res, threw = (True, f'{mine["branch"]} → {mine["base"]} 머지 완료({sha})', "ok"), True
        if i == lead:
            out = res                                  # 조정자 사건은 `process` 가 낸다
            if threw:
                try:
                    _resume_waiters(conn, mine, sha)
                except Exception as e:  # noqa: BLE001 — 태운 요청의 끝맺기가 남았다
                    print(f"[merge_worker] 기다리던 이슈를 못 깨웠다({i}): {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)
            continue
        riders[i].sha, riders[i].finished = sha, not threw
        if not threw:
            _coord_after(i, "ok", res[1])
    return out


def _gate_result(res):
    """run_gate 결과 → (초록?, 요약, 게이트 기록). 게이트 대역(테스트)이 옛 모양 (초록?, 요약)
    을 돌려주면 기록은 None 이다 — 게이트한 M 이 없으니 최종 머지는 종전대로 브랜치를
    `--no-ff` 로 건다."""
    ok, summary, *rest = res
    return ok, summary, (rest[0] if rest else None)


def _base_move_plan(repo_path, base, gated_base):
    """게이트한 base 끝 이후 base 에 끼어든 커밋으로 올리는 방식을 가른다(이슈 #1137).
    → ("ff", 0) 안 움직였다 · ("autosync", n) 끼어든 n 건이 전부 auto-sync ·
    ("moved", 설명) 그 밖. 끼어든 커밋을 못 걷으면 moved 다 — 모르는 상태에서 3-way 로
    접으면 게이트 안 한 트리를 조용히 올린다."""
    rc, now, err = _git(repo_path, "rev-parse", "--verify", "--quiet",
                        f"refs/heads/{base}^{{commit}}")
    if rc != 0 or not now:
        return "moved", f"끝을 못 읽었다: {err[:80] or rc}"
    if now == gated_base:
        return "ff", 0
    rc, out, err = _git(repo_path, "log", "--format=%s", f"{gated_base}..{now}")
    if rc != 0:
        return "moved", f"끼어든 커밋을 못 걷었다: {err[:80] or rc}"
    subjects = [x for x in out.splitlines() if x.strip()]
    if subjects and all(x.startswith(AUTO_SYNC_SUBJECT) for x in subjects):
        return "autosync", len(subjects)
    return "moved", f"커밋 {len(subjects)}건"


def _ff_refused(out, err):
    """`merge --ff-only` 가 fast-forward 할 수 없어 거절했나 — 확인과 올리기 사이에 base 가
    움직인 경우다(`_git` 이 로케일을 C 로 고정하므로 영문 문구를 본다)."""
    return "not possible to fast-forward" in ((out or "") + "\n" + (err or "")).lower()


_HOLDS_WHY = (f"게이트 {HOLD_LIMIT}회 연속 보류(원격 인프라 실패, 로컬 게이트 시간 초과, 게이트 도중·뒤 브랜치 이동 또는 "
              "fast-forward 직전 base 이동), 충돌도 게이트 red 도 아님")


def _hold_next(conn, rid, row, prev_detail, summary):
    """`보류:` 요약 하나를 연속 보류로 센다 → (held 결과 또는 None, k, 사유). k 가 `HOLD_LIMIT` 미만이면
    행을 approved 로 되돌리고 사유가 직전과 다를 때만 알린 결과를 준다. `HOLD_LIMIT` 번째면 None —
    부른 쪽이 그다음을 정한다(게이트·브랜치 이동은 경합 failed, base 이동은 3-way).
    기준은 claim 이 detail 을 「처리 중」 으로 덮기 전에 drain 이 읽은 값이다."""
    last = row["detail"] if prev_detail is _UNSET else prev_detail
    k, reason, prev_reason = _next_hold(last, summary)
    if k >= HOLD_LIMIT:
        return None, k, reason
    detail = f"보류({k}/{HOLD_LIMIT}): {reason}"
    note = _note(row, "머지 보류", detail, about="",
                 gist=f"머지가 보류됐다({k}/{HOLD_LIMIT}) — 사유를 보고 풀어라") if reason != prev_reason else None
    owed = _mark(conn, rid, "approved", detail, note=note)
    if note:
        note(owed=owed)
    return (False, detail, "held"), k, reason


# 따라 받기(이슈 #2420)의 세 번째 보류 — 게이트 탓이라고 적으면 사람이 없는 게이트 사고를 찾는다.
_SYNC_HOLDS_WHY = f"원 저장소 따라 받기 {HOLD_LIMIT}회 연속 보류(네트워크, 더티 트리, 갈라진 base 등), 충돌 아님"


def _fail_holds(conn, rid, row, reason, why=_HOLDS_WHY, prefix=_HOLDS_PREFIX):
    """세 번째 연속 보류 — 게이트 경로의 경합 갈래와 같은 뒤처리(failed · 로그 · 알림 한 번,
    큐 정지도 수리 세션도 없다 — 고칠 것이 없고 재등록이 답이다)."""
    summary = f"{prefix} — {reason}"
    note = _note(row, "머지 경합", _contention_notice(row, summary),
                 about="", gist="머지가 연속 보류 끝에 경합으로 졌다 — 재등록")
    owed = _mark(conn, rid, "failed", summary, note=note)
    _log(conn, row["issue_id"],
         f'[머지 실패] {row["branch"]} — 경합({why}) — 재등록하라: {summary[:120]}')
    note(owed=owed)
    return False, summary, "contention"


def _only_auto_sync(repo_path, old, new):
    """`old` 에서 `new` 까지 auto-sync 커밋만 얹혔나. 같은 커밋이어도 그렇다. git 이 못 답하면 거짓이다."""
    if old == new:
        return True
    if _git(repo_path, "merge-base", "--is-ancestor", old, new)[0] != 0:
        return False
    rc, out, _e = _git(repo_path, "log", "--format=%s", f"{old}..{new}")
    subjects = [x for x in out.splitlines() if x.strip()]
    return rc == 0 and bool(subjects) and all(x.startswith(AUTO_SYNC_SUBJECT) for x in subjects)


def _put_green(conn, row, repo_path, gated, sha):
    """기준 브랜치에 방금 올린 초록 커밋을 `green_key` 에 적는다(이슈 #20837). 못 적어도 머지를 막지 않는다 — 기록이 없으면 줄이 설 뿐이다.

    `sha` 가 비면 게이트한 M 을 그대로 올린 것이다. 있으면 3-way 로 만든 커밋이라, 잰 두 끝을 합쳤고 그사이 auto-sync 만 끼었을 때만
    적는다. 굶주림을 끊은 머지와 그 뒤에 남이 얹은 커밋이 여기서 걸러진다."""
    if not sha:
        top = gated["merge"]
    else:
        rc, out, _e = _git(repo_path, "rev-parse", f"{sha}^{{commit}}", f"{sha}^1", f"{sha}^2")
        top, first, second = out.split() if rc == 0 and len(out.split()) == 3 else ("", "", "")
        if not top or second != gated["branch"] or not _only_auto_sync(repo_path, gated["base"], first):
            return
    try:
        tracker.setting_set(conn, green_key(_repo_key(row)), top)
    except sqlite3.Error as e:
        print(f"[merge_worker] 초록으로 잰 끝을 못 적었다(큐 {row['id']}): {e}", file=sys.stderr, flush=True)


def _red_tests(row, text=None):
    """그 요청이 두 판과 이번 출력(`text`)에서 진 것 `{(레인, 이름)…}`. 레인이 통째로 진 것과 gradle 태스크도 든다 — 기준 브랜치가 깨지면
    그렇게 진다. 이름을 못 읽은 것만 뺀다."""
    first, last = _runs(row)
    return {*first, *last, *(gatefail.failed(text) if text else ())} - {gatefail.UNREAD}


def _base_suspect(conn, row, spec, gated, text=None):
    """확정된 빨강이 줄을 세울 까닭, 기준 브랜치를 의심할 것이 없으면 빈 글(이슈 #20837). 못 읽은 것은 의심으로 친다 — 깨진 기준 브랜치에서
    안 서면 뒤의 요청이 하나씩 다 떨어진다. `gated` 가 없는 빨강(생략 점검)은 지금의 끝으로 본다. `text` 는 진 판의 출력이고, 비었으면
    (시한, 명령 없음) 판정이 없는 빨강이다. 그런 빨강과 어느 판에서도 이름을 못 읽은 빨강은 누구 탓인지 아무도 모르고 다음 요청도 똑같이 진다."""
    if not text:
        return "게이트가 판정을 내지 못했다"
    repo, base, path = _repo_key(row), row["base"], spec["path"]
    tip = (gated or {}).get("base") or _git(path, "rev-parse", "--verify", "--quiet", f"refs/heads/{base}^{{commit}}")[1]
    try:
        green, rows = tracker.setting_get(conn, green_key(repo), ""), tracker.merge_reqs(conn)
    except sqlite3.Error as e:
        return f"{base} 의 형편을 못 읽었다({e.__class__.__name__})"
    if not green or not tip or not _only_auto_sync(path, green, tip):
        return f"{base} 의 끝을 초록으로 잰 기록이 없다"
    mine = _red_tests(row, text)
    if not mine:
        return "진 시험 이름을 못 읽었다"
    rows = [r for r in rows if _repo_key(r) == repo]
    landed = max((r["updated"] for r in rows if r["state"] == "merged"), default="")
    for r in rows:
        if r["issue_id"] == row["issue_id"] or r["state"] not in ("failed", "approved") or not r["again"]:
            continue
        cell = tracker.merge_req_again(r)
        # 둘째 판까지 진 것은 떨어진 때이고, 다시 서 있거나 딴 까닭으로 떨어진 것은 첫 판에 진 때다
        when = r["updated"] if r["state"] == "failed" and cell.get("last") else cell.get("at") or ""
        if when >= landed and mine & _red_tests(r):
            return f'큐 {r["id"]}(#{r["issue_id"]})도 같은 시험으로 졌다'
    import defaults
    with contextlib.suppress(sqlite3.Error):           # 맨 뒤에 본다 — 정말 의심되는 빨강은 설정과 상관없이 그 요청 탓으로 세지 않는다
        if defaults.get(conn, "gate.red_halt") == "always":
            return HALT_BY_SETTING
    return ""


def _halt_stays(conn, row):
    """이미 선 줄인데 이 빨강으로 풀 것이 아니면 그 까닭, 아니면 빈 글. 남이 세웠거나 누가 세웠는지 모르는 정지, 따라 받기 충돌로 선
    정지다 — 충돌은 기준 브랜치의 시험이 초록이어도 남아 있다."""
    repo = _repo_key(row)
    kind = _halt_kind(conn, repo)
    if not kind:
        return ""
    if _halt_issue(conn, repo) != row["issue_id"]:
        return "다른 요청이 이미 줄을 세웠다"
    return f"{SYNC_HALT}로 선 줄이다" if kind == SYNC_HALT else ""


def _halt_words(summary, stop):
    """줄을 세운 빨강의 글 — 기준 브랜치가 의심되면 그 요청 탓의 표지를 떼어 세 번 상한에 안 들게 한다. 시험 이름은 남긴다."""
    if stop != HALT_BY_SETTING:
        for head in OWN_HEADS:
            summary = summary.replace(head, "진 시험: ")
    return f"{summary}{HALT_TAIL}{stop}"


def _release_unsuspected(conn, row):
    """줄을 세운 이슈의 요청이 또 졌는데 이제 기준 브랜치를 의심할 것이 없다 — 그 정지를 푼다(이슈 #20837). 알림은 내지 않는다."""
    if _lift_halt(conn, row) is not None:
        _log(conn, row["issue_id"], f'[머지 큐 정지 자동 해제] 큐 {row["id"]} 이 또 졌지만 {row["base"]} 의 끝은 초록으로 잰 것이다 — '
                                    "이 요청만 떨어지고 줄은 다시 돈다")


def _halt_and_repair(conn, rid, row, summary, verdict):
    """그 저장소 줄을 세우고 수리 세션을 띄운다(`HALT_VERDICTS`) → `_process` 의 결과. 행을 failed 로 내리고 로그를
    남기는 것은 부른 쪽이 먼저 한다."""
    # **정지는 verdict 가 만들어지는 여기서 건다**(최종 리뷰
    # Fix B). 예전엔 `drain` 만 걸었는데 `POST
    # /merge/<id>/run`(수동 API 경로)은 `drain` 을 안 거치고
    # 이 함수로 곧장 온다. 그 경로에선 수리 세션 프롬프트가
    # "이 실패로 머지 큐 전체가 정지했다 — `/merge` 에서
    # '정지 해제' 를 눌러라" 라고 말하는데 `merge.halted` 는
    # 비어 있어 배너도 그 버튼도 렌더되지 않는다. 사람을
    # 없는 버튼으로 보내는 셈이다.
    #
    # `launch_repair` 보다 **먼저** 걸어야 프롬프트의 그
    # 문장이 발사 시점에 참이다(수리 세션은 발사되자마자
    # 화면을 볼 수 있다).
    _set_halt(conn, row, summary, SYNC_HALT if verdict == "sync_conflict" else GATE_HALT)
    _repair_or_call(conn, rid, row, verdict, summary)  # 상한이면 정지는 그대로 두고 사람을 부른다
    return False, summary, verdict


def _many_reds(conn, rid, row, title, said):
    """수리 세션을 띄우는 대신 사람을 부른다. 로그 머리는 「자동 길이 띄우지 못하고 남긴 로그」 목록(`next_view.AUTO_MISS_HEADS`)에
    있는 것을 쓴다. `said` 는 무엇을 센 수인지 말하는 글이다(`_too_many`)."""
    note, owed = _note(row, title, f'#{row["issue_id"]} {said} — 사람 판단 필요', about="", gist=f"{said} — 사람 판단 필요"), False
    if owner.worker():                      # 실패와 함께 적어 둔 수리를 이 알림으로 바꾼다(이슈 #20676)
        with contextlib.suppress(sqlite3.Error):
            owed = mergehome.forgive(conn, "repair", rid, _also(note, "failed"))
    _log(conn, row["issue_id"],
         f'[머지 수리 미발사] {row["branch"]} (큐 {rid}) — 같은 이슈가 {said}, '
         "수리 세션을 더 띄우지 않는다 — 사람 판단 필요")
    note(owed=owed)


def _red_one(conn, rid, row, summary):
    """줄을 세우지 않는 빨강 — 이 요청만 내리고 수리 세션을 띄운다 → `_process` 의 결과. 큐를 세우던 까닭은 base 자체가 빨강일 수
    있어서인데 그것은 `[gate.quick]` 저장소면 `_sort_red`(이슈 #20121)가, 아니면 `_base_suspect`(이슈 #20837)가 가렸다. 행을 failed 로 내리고 로그를 남기는 것은 부른 쪽이 먼저 한다."""
    _repair_or_call(conn, rid, row, "gate_red", summary)
    return False, summary, "failed"


def red_counts(rows, issue, repo):
    """그 이슈, 그 저장소의 마지막 머지 뒤에 진 요청 → `(그 요청 탓인 수, 까닭을 가리지 않은 수)`(이슈 #20837). `rows` 의 차례는 묻지 않는다."""
    failed = redfollow.run(rows, issue, repo)
    return sum(any(head in (r["detail"] or "") for head in OWN_HEADS) for r in failed), len(failed)


def over_limit(mine, stuck, verdict):
    """그 수(`red_counts`)면 수리 세션을 더 안 띄우나 → 닿은 상한(`mine`·`stuck`), 아니면 빈 글. 충돌은 시험이 진 것이 아니라 뒤의 것만 본다."""
    if verdict == "gate_red" and mine >= REPAIR_RED_LIMIT:
        return "mine"
    return "stuck" if stuck >= STUCK_LIMIT else ""


def _too_many(conn, row, verdict):
    """보통 수리 세션을 더 띄우지 않을 때인가 → `_past_limit` 에 줄 `(알림 제목, 글)`, 아직이면 None(이슈 #20837).

    정지 기록 대신 머지 요청 표에서 센다. 화면(`merge_queue.halt_repair`)도 같은 셈으로 「더 고치지 않는다」를 말한다."""
    mine, stuck = red_counts(tracker.merge_reqs_for(conn, row["issue_id"]), row["issue_id"], _repo_key(row))
    limit = over_limit(mine, stuck, verdict)
    if not limit:
        return None
    return (("수리 연속 빨강", f"이 요청 탓으로 {mine}회 졌다") if limit == "mine" else
            ("머지 연속 실패", f"까닭을 가리지 않고 {stuck}회 이어 못 들어갔다"))


def _repair_or_call(conn, rid, row, verdict, detail):
    """진 요청에 수리 세션을 띄운다. 같은 이슈가 상한에 닿았으면(`_too_many`) `_past_limit` 의 길로 간다."""
    many = _too_many(conn, row, verdict)
    if many:
        _past_limit(conn, rid, row, verdict, detail, *many)
    else:
        launch_repair(row, verdict, detail)


def _past_limit(conn, rid, row, verdict, detail, title, said):
    """상한에 닿은 요청 → 간 길(`redfollow.after_limit`) — 이어지는 실패에 한 번은 앞 실패를 모두 읽는 진단 세션을 띄우고, 그 뒤로는 결정 카드를 청한다(이슈 #20837, 설정
    `gate.red_end`). `title`·`said` 는 `_too_many` 의 것이다. 진단에는 `[머지 수리 미발사]` 를 안 적는다 — `batch._fail_left` 가 사람에게 넘어간 것으로
    읽는다. 카드의 것은 카드가 정말 올라간 때 적는다."""
    how = redfollow.after_limit(conn, row)
    if how == "diagnose":
        _log(conn, row["issue_id"], f'[머지 진단] {row["branch"]} (큐 {rid}) — 같은 이슈가 {said}, 앞 회차를 모두 읽는 세션을 띄운다')
        launch_repair(row, verdict, detail)
    elif how == "card":
        if owner.worker():                  # 실패와 함께 적어 둔 수리를 거둔다(이슈 #20676)
            with contextlib.suppress(sqlite3.Error):
                mergehome.forgive(conn, "repair", rid)
    else:
        _many_reds(conn, rid, row, title, said)
    return how


def _wait_held(conn, rid, row, summary, prev_detail):
    """`대기:` — 같은 트리를 남이 돌리는 중이거나(이슈 #1527), 전체 시험의 임시 자리가 모자라 안 돌았거나
    (`ROOM_WAIT_PREFIX`, 이슈 #20354), 한 번 더 돈다(`AGAIN_WAIT`, 이슈 #20837).
    approved 로 되돌리고 detail 에 그 문안을 쓴다. 보류 계수는 늘리지도 지우지도 않는다 — 직전 연속 보류 k 를 꼬리(` · 보류 k/N 유지`)로 실어
    다음 보류가 k+1 로 잇게 한다(`_next_hold`). 끊긴 횟수와 워커가 죽은 횟수(`_send_back`)도 나른다 — 게이트가 판정을 낸 것이 아니다. 같은 detail 이면 다시 알리지 않고, 무거운 시험 줄에 서거나 돌아간 것(이슈 #20701)과
    한 번 더 도는 것은 아예 알리지 않는다. 반환 모양은 `_hold_next` 와 같다."""
    last = row["detail"] if prev_detail is _UNSET else prev_detail
    detail = summary + _tails(*_counts(last), _wait_kept_holds(last))
    note = None
    if detail != (last or "") and not summary.startswith((LINE_WAIT, LINE_BACK, AGAIN_WAIT)):
        note = _note(row, "머지 대기", detail, about="",
                     gist="임시 폴더 자리가 모자라 전체 시험을 못 돌고 머지가 대기한다" if summary.startswith(ROOM_WAIT_PREFIX)
                     else "같은 트리를 남이 돌리는 중이라 머지가 대기한다")
    owed = _mark(conn, rid, "approved", detail, note=note)
    if note:
        note(owed=owed)
    return False, detail, "held"


def _hold_plain(conn, rid, row, reason, prev_detail):
    """게이트 뒤의 스테이지 보류(이슈 #1088)와 보류 경로(이슈 #20114) — precheck 의 held 와 같은 갈래다:
    approved 로 되돌리고, 사유가 직전 detail 과 같으면 다시 알리지 않는다.
    수리 세션도 큐 정지도 없다(#551 — 고칠 것이 없다)."""
    last = row["detail"] if prev_detail is _UNSET else prev_detail
    note = _note(row, "머지 보류", reason, about="", gist="머지가 보류됐다 — 사유를 보고 풀어라") if reason != (last or "") else None
    owed = _mark(conn, rid, "approved", reason, note=note)
    if note:
        note(owed=owed)
    return False, reason, "held"


def _resume_waiters(conn, row, sha):
    """머지 완료 → `wait:merge` 후속 자동 재개(이슈 #262, batch.resume_on_merge).

    성공 갈래의 **마지막**에 둔다 — 커밋 기록·트리 검사·워크트리 백업이
    끝난 뒤라야 깨어난 세션이 머지된 develop 을 본다. 재개 실패는 머지
    실패가 아니다(머지는 이미 사실) — 삼키고 로그 한 줄로 남긴다.
    작업자(저장소의 집)에서는 머지됨과 함께 적어 둔 것(`_owes`)을 하라고 관제소를 찌른다(이슈 #20676)."""
    if owner.worker():
        mergehome.poke("resume", _repo_key(row))
        return
    # 판 번호를 단 머지면 그 판에 끝남을 적는다(이슈 #1779) — 재개보다 먼저라야 깨어난 세션이 끝남이 적힌 장부를
    # 본다. 장부 쓰기 실패도 머지 실패가 아니다 — 로그 한 줄로 남기고 재개는 계속한다. 로그 줄의 판 번호는 칸 그대로
    # 미리 읽는다 — 판 장부 모듈의 import 가 깨졌을 때 핸들러가 같은 import 로 다시 터져 재개를 건너뛰지 않게.
    pan = dict(row).get("pan", "?")
    try:
        import pan_ledger  # 지연 import — 워커는 판 장부를 이 한 자리에서만 쓴다
        pan_ledger.mark_landed(conn, row, sha or "")
    except Exception as e:  # noqa: BLE001
        _log(conn, row["issue_id"], f"[판 장부] 판 {pan} 끝남을 못 씀 — 오류 {str(e)[:150]}")
    try:
        # 판 번호·기준 브랜치는 같은 이슈 깨우기의 앞머리 글에 쓰인다(이슈 #1779 D2-2). 판 장부 import 가 깨져도 재개는
        # 탄다 — 앞머리 글이 판 번호만 잃는다(위 끝남 쓰기와 같은 격리).
        pan_k = _row_pan(row)
    except Exception:  # noqa: BLE001 — 기준 칸도 `dict(...).get` 으로 읽는다(칸이 빠진 행이 재개를 건너뛰지 않게)
        pan_k = 0
    try:
        import batch  # 지연 import — 워커는 배치 골격을 평소 모른다
        res = batch.resume_on_merge(row["issue_id"], sha or "",
                                    branch=row["branch"], conn=conn,
                                    pan=pan_k, base=dict(row).get("base") or "",
                                    rid=dict(row).get("id") or 0)
        n, summary = res
        own = getattr(res, "own", "")      # 같은 이슈 깨우기 outcome(이슈 #1779 D2-2) — 두 칸만 주는 대역은 ""
        if own in batch.SELF_RESUME_QUIET:
            # 같은 착지를 다시 밀었거나(`_settle_by_row` 재개) 예약·보관 같은 까닭으로 안 띄우는 것이 맞는 이슈다 —
            # 실패도 성공도 아니다. 그 줄은 `_resume_self` 가 남겼다.
            own = ""
        if summary or own:
            # n==0 인데 요약이 있으면 전부 막힘·실패·보류다 — 성공 접두로
            # 적으면 사람이 "떴구나"로 읽는다(독립 리뷰 Minor). 같은 이슈도
            # 띄우거나 전했을 때만 성공이다 — 백스톱·막힘·모름은 실패 머리로
            # 남아야 이슈 상세의 「자동 길이 못 띄운」 줄에 선다. 같은 이슈 줄은
            # `_resume_self` 가 이미 남겼으니 여기는 outcome 꼬리만 붙인다.
            # 산 세션에 깨우기 글을 넣은 대기 후속(`.delivered`, 이슈 #2371)도 깨운 것이다 — 발사 수에 없어도 실패가 아니다.
            woke = n + (getattr(res, "delivered", 0) or 0)
            ok = (woke > 0 if summary else True) and (own in batch.SELF_RESUME_OK if own else True)
            head = "[머지 재개]" if ok else "[머지 재개 실패]"
            text = f"{head} 대기 후속 {n}건 발사 — {summary[:200]}" if summary else f"{head} 대기 후속 없음"
            if own:
                text += f" · 같은 이슈 {own}"
            _log(conn, row["issue_id"], text)
    except Exception as e:  # noqa: BLE001 — 재개가 머지 결과를 오염시키면 안 된다
        _log(conn, row["issue_id"],
             f"[머지 재개 실패] 대기 후속 확인 중 오류 — {str(e)[:150]}")


def _row_pan(row):
    """머지 요청 행의 판 번호(이슈 #1779) — 칸이 없거나 비면 0(`sqlite3.Row` 는 `.get` 이 없다)."""
    import pan_ledger  # 지연 import — `_resume_waiters` 와 같은 이유
    return pan_ledger.row_pan(row)


def _owes(conn, row, verdict="", detail="", far=False):
    """작업자(저장소의 집)에서 끝난 요청의 뒷일 가운데 관제소가 할 것 — 끝 상태를 적는 그 트랜잭션에 함께 적는다. 뒤에 따로 적으면 사이에 망이
    끊기거나 집이 꺼졌을 때 무엇을 빚졌는지 아는 것이 없다. `verdict` 가 있으면 진 요청의 수리이고 없으면 머지된 것이다.
    `far` 는 관제소 PC 가 끊긴 집의 착지를 이어받아 적는 것이다."""
    if not owner.worker() and not far:
        return ()
    repo, rid = _repo_key(row), row["id"]
    if verdict:
        return (mergehome.debt("repair", repo, rid, verdict=verdict, detail=detail),)
    import batch  # 지연 import — 워커는 배치 골격을 평소 모른다
    try:
        hooks = bool(batch.merge_hook_jobs(conn, repo))
    except Exception:  # noqa: BLE001 — 모르면 적어 둔다. 없으면 관제소가 할 것이 없을 뿐이다
        hooks = True
    # 워커의 사전은 뜰 때 굳었다. 새로 재는 것은 `origin/<base>` 라, 이 착지가 처음 선언한 배포는 다음 착지부터다
    spec = config.merge_repo(repo, fresh=True) or config.merge_repo(repo)
    whats = ("resume", *(("deploy",) if deploy_spec(spec) else ()), *(("hooks",) if hooks else ()))
    push = ((f"{UNPUSHED}{rid}", json.dumps({"repo": repo, "home": owner.pc_name()}, ensure_ascii=False)),) if after_merge_push(spec) else ()
    return (*(mergehome.debt(what, repo, rid) for what in whats), *push)


def _note(row, title, message, *, about, gist, **kw):
    """상태와 함께 적을 알림(이슈 #20676) — `_mark(…, note=)` 에 주고 로그를 남긴 뒤 `note(owed=<적었나>)` 로 부른다. 작업자에서 따로 적으면 그 사이에
    문이 끊긴 때 상태만 남고, 같은 까닭의 보류는 다시 안 알려 끝내 안 들린다. 관제소 PC 에서는 늦게 부르는 `_notify` 일 뿐이다."""
    return functools.partial(_notify, row, title, message, about=about, gist=gist, **kw)


def _also(note, state):
    """그 알림의 할 일 행 — `state` 를 적는 트랜잭션에 싣는다. 관제소 PC 면 없다."""
    return (mergehome.notice(*note.args, state=state, **note.keywords),) if note and owner.worker() else ()


def _mark(conn, rid, state, detail="", owes=(), note=None):
    """`owes` 는 함께 적을 뒷일(`_owes`)이고 `note` 는 함께 적을 알림(`_note`)이다. → 적었나."""
    done = False
    try:
        done = (_move_mine if _fenced() else tracker.merge_req_mark)(conn, rid, state, detail, (*owes, *_also(note, state)))
    except sqlite3.Error:
        pass
    if state in ("merged", "failed"):
        _progress_finish(conn, rid, state)             # 끝 시각(이슈 #1328 D1)
    return done


# 워커 로그 줄의 출처 — env 유도(`tracker._src_now`)에 맡기지 않는다. 콘솔이 `systemd-run` 으로 띄우는 즉시 워커
# (`merge_queue.spawn_worker`)에는 `WATCHDOG_BATCH_JOB` 가 없어 `direct` 가 되고, 그러면 팀원 콘솔의 받기가 이 PC 의
# `[머지 완료]` 줄을 머지 워커의 것으로 알아보지 못해 대기자를 깨우지 않는다(이슈 #2294 판 5 재리뷰,
# `teamapply.MERGE_WORKER_SRC`). `issue_triage.run_job` 이 `set_src` 로 직접 세우는 것과 같은 사정이다.
LOG_SRC = ("batch", "merge-worker")


def _log(conn, iid, line):
    """→ 적었나."""
    try:
        tracker.add_log(conn, iid, line, src=LOG_SRC)
        return True
    except sqlite3.Error:
        return False  # 머지는 이미 사실 — 로그 실패로 실패를 말하면 재실행을 부른다


def branch_commits(repo_path, base, ref, exclude=""):
    """`base..ref` 의 커밋들 → (entries, 실패 사유 or None).

    **머지 전에 걷어야 한다** — 머지가 끝나면 그 범위는 비어(브랜치가 base
    의 조상이 된다) 정확히 아무것도 안 나온다. 그래서 `process` 는 `git
    merge` 를 걸기 직전에 이 함수를 부르고, 성사된 뒤에 그 결과를 박는다.

    **머지 커밋을 걸러내지 않는다**(2026-08-21 결정 — 독립 리뷰가 물었다).
    세션이 손으로 선병합한 브랜치 안엔 `Merge branch 'develop' into …` 가
    섞이는데(큐 게이트는 이슈 #1137 부터 브랜치 쪽에 그 커밋을 안 만든다),
    `--no-merges` 로 빼면 목록이 **이 머지가 base 에 더하는 것**과 더 이상
    같지 않아진다. 카드의 뜻은 "무엇이
    들어갔나" 지 "무엇을 손으로 썼나" 가 아니다.

    조회 실패를 빈 목록과 **가르는** 이유: 둘 다 "행이 0건"으로 끝나지만
    뜻이 다르다(이미 머지된 브랜치는 정상적으로 0건이다). 사유를 되돌려야
    이슈 로그가 '커밋이 없었다' 와 '못 걷었다' 를 구분해 말한다.

    `exclude` 는 빼고 걷을 ref 다(이슈 #2420) — 포크가 원 저장소 충돌을 브랜치에서 풀어 오면 `base..branch` 에 밀린 원
    저장소 커밋이 모두 들어와, 남의 커밋이 이 이슈 것으로 박히거나 상한(200건)을 넘어 제 커밋까지 안 박힌다."""
    rc, out, err = _git(repo_path, *commits.log_argv([f"{base}..{ref}", *([f"^{exclude}"] if exclude else [])]))
    if rc != 0:
        return [], (f"git log {base}..{ref} 실패(rc={rc}): "
                    f"{err or out or '원인 불명'}")
    return commits.parse_log(out), None


def gh_repo(repo_path):
    """그 저장소의 GitHub 슬러그(`org/repo`) 또는 "" — 커밋 카드의 링크 근거.

    `git config` 실패·GitHub 아닌 origin 은 "" 이고, 그러면 카드가 종전대로
    글자만 낸다(fail-closed). 머지마다 한 번 묻는 값이라 캐시하지 않는다 —
    origin 이 바뀌는 일은 드물지만, 캐시가 있으면 바뀐 뒤에도 옛 저장소로
    보내는 링크가 남는다."""
    # rc 를 따로 안 본다 — 실패하면 `out` 이 비고 `gh_slug("")` 가 "" 라
    # 결과가 같다. 아무것도 안 지키는 조건은 다음 독자를 헷갈리게 한다.
    _rc, out, _err = _git(repo_path, "config", "--get",
                          "remote.origin.url")
    return commits.gh_slug(out)


def _record_commits(conn, row, entries, repo_path, err=None):
    """걷어 둔 커밋을 이슈에 박는다(이슈 #139). 예외를 안 흘린다 — 머지는
    이미 사실이라, 기록 실패로 머지를 실패라 말하면 재실행을 부른다(`_log`
    와 같은 계약).

    상한 초과는 **자르지 않고 거절**하고 그 사실을 로그로 말한다 — 조용히
    앞 200 건만 박으면 목록이 '이게 전부' 로 읽힌다."""
    return _save_commits(conn, row, entries, err, lambda: gh_repo(repo_path))


def _save_commits(conn, row, entries, err, slug):
    """걷은 커밋을 이슈에 박는 몸통 — `slug()` 가 GitHub 슬러그(박을 것이 있을 때만 부른다). 예외를 안 흘린다
    (`_record_commits` 의 계약)."""
    try:
        if err:
            _log(conn, row["issue_id"],
                 f'[커밋 기록] 못 걷었다 — {err[:150]}')
            return 0
        if not entries:
            return 0
        res = tracker.commit_add_many(conn, row["issue_id"], entries,
                                      branch=row["branch"], source="merge",
                                      gh_repo=slug())
        if res is None:
            _log(conn, row["issue_id"],
                 f'[커밋 기록] {len(entries)}건은 상한'
                 f'({tracker.COMMIT_MAX}건)을 넘어 박지 않았다 — '
                 "필요하면 `bin/issue-commit` 으로 범위를 좁혀 등록해라")
            return 0
        added, _skipped, filled = res
        if added:
            _log(conn, row["issue_id"], f'[커밋 기록] {added}건')
        elif filled:
            # 이미 CLI 로 박혀 있던 커밋에 저장소만 채운 경우 — 새로 박은 게
            # 없다고 조용히 넘기면 로그가 "아무 일도 없었다" 로 읽힌다.
            _log(conn, row["issue_id"], f'[커밋 기록] 링크 {filled}건 보강')
        return added
    except Exception:  # noqa: BLE001
        # **`sqlite3.Error` 로 좁히면 약속이 깨진다**(2026-08-21 독립 리뷰 I1,
        # 재현으로 확인): 그 밖의 예외는 `process` 밖으로 새고 `drain` 의
        # `except Exception` 이 받아 `_fail_crashed_row` 를 부른다 — 머지는
        # 이미 develop 에 올라갔는데 큐 행은 `failed`, 이슈엔 `[머지 완료]` 와
        # `[머지 실패]` 가 나란히 박히고, 폰 알림과 수리 세션이 뜬다. 이
        # 호출이 `_tree_check`·`archive_after_merge` **앞**이라 워크트리 백업·
        # 제거까지 통째로 건너뛴다. 같은 파일의 `drain`(위)이 이미 같은
        # 이유로 `sqlite3.Error` 에서 `Exception` 으로 넓힌 자리다.
        return 0


def _merge_landed(repo_path, ref):
    """타임아웃된 `git merge` 가 실제로 커밋을 남겼나.

    **`MERGE_HEAD` 는 보지 않는다 — 이 함수가 존재하는 바로 그 상황에서
    거꾸로 답한다**(최종 리뷰 Fix A · 2026-08-21 /tmp 실측, git 2.51.0).
    git 은 `MERGE_HEAD` 를 **post-merge 훅이 끝난 뒤에야** 지운다. 그래서
    늦은 post-merge 훅(EdgeSquare 는 `bin/dev-restart --async` 를 부른다)
    도중에 타임아웃이 git 을 SIGKILL 하면 `MERGE_HEAD` 는 디스크에 남아
    있는데 머지 커밋은 이미 develop 에 올라가 있다. 실측:

        죽은 지점        | MERGE_HEAD | HEAD^2 == 브랜치 끝 | 진실
        post-merge 훅     |   있음     |        예           | 성사
        pre-merge-commit |   없음     |  HEAD 가 머지 아님  | 미성사

    남은 조건 하나(HEAD 의 두 번째 부모 == 브랜치 끝)로 충분하고, 거짓
    양성이 **불가능**하다 — 이미 머지된 브랜치는 `git merge --no-ff` 가
    "Already up to date" 로 rc 0 을 내지 rc 124 를 내지 않으므로 이 함수가
    애초에 불리지 않는다. `merge-base --is-ancestor` 를 안 쓰는 이유도
    같다: 그건 "예전에 머지됐다" 까지 참이라 이번 머지의 성사와 구별이
    안 되지만, 부모 대조는 방금 만들어진 커밋인지까지 말해 준다.

    조회 자체가 실패하면(rc != 0, 타임아웃 124 포함) **성사가 아닌 쪽**으로
    떨어진다 — 모르는 상태에서 merged 로 접으면 안 한 머지를 했다고 적는다.
    그 방향의 대가는 기존 동작(failed + 수리 세션)이라 새 위험이 없다."""
    rc1, second, _e1 = _git(repo_path, "rev-parse", "--verify", "--quiet",
                            "HEAD^2")
    rc2, tip, _e2 = _git(repo_path, "rev-parse", "--verify", "--quiet",
                         ref + "^{commit}")
    return rc1 == 0 and rc2 == 0 and bool(second) and second == tip


AUTO_SYNC_SUBJECT = "auto-sync"


def _autosync_only_count(repo_path, sha, since=None):
    """머지 커밋 `sha` 에서 게이트 뒤 base 에 끼어든 커밋(`<since>..sha^1`)이
    **전부** 제목 `auto-sync` 로 시작하면 그 수를, 아니면 0 을 돌려준다.

    `since` 는 게이트한 base 끝이다(이슈 #1137 — 게이트한 M 이 있는 머지). 없으면
    `sha^2` 다 — 게이트를 건너뛴 머지는 브랜치가 base 를 이미 담았으므로 두 번째 부모가
    곧 게이트 시점의 base 를 담는다. 게이트한 머지에선 브랜치가 base 를 안 담아
    `sha^2..sha^1` 이 브랜치가 갈라진 뒤의 base 커밋 전부가 되니 쓰면 안 된다.

    claude-home main 에는 세션이 시작될 때마다 auto-sync 커밋(세션 기록·
    메모리 동기화)이 들어와 게이트와 머지 사이에 거의 늘 끼어든다(이슈 #992
    실측 — 결정 카드 32건 중 31건이 auto-sync 만 끼어든 경우였다). 하나라도
    다른 커밋이 섞이거나, 끼어든 커밋이 없거나, git 이 실패하면 0 이다 —
    그 방향의 대가는 종전 동작(카드)이라 새 위험이 없다. 파일이 안 겹치는
    일반 커밋은 일부러 0 이다 — 파일이 달라도 동작은 얽힐 수 있다."""
    rc, out, _e = _git(repo_path, "log", "--format=%s",
                       f"{since or sha + '^2'}..{sha}^1")
    subjects = [s for s in out.splitlines() if s.strip()] if rc == 0 else []
    if subjects and all(s.startswith(AUTO_SYNC_SUBJECT) for s in subjects):
        return len(subjects)
    return 0


def _tree_check(conn, row, sha, repo_path, gated=None, tip=""):
    """게이트 트리 == 머지 트리인지 대조한다. 다르면 로그로 남기고, 그
    경고를 **볼 사람**에게 보낸다.

    `gated`(run_gate 의 게이트 기록)가 있으면 머지 커밋의 트리를 게이트한 M 의 트리와
    잰다(이슈 #1137). M 으로 fast-forward 했으면 같은 커밋이라 늘 같다 — 다른 것은
    3-way 로 물러난 머지(auto-sync 만 끼었거나 재게이트 상한)뿐이다. 없으면(게이트를
    건너뛴 머지) 종전대로 base 트리와 브랜치 트리를 잰다.

    병합했는데도 트리가 다를 수 있다 — 게이트와 머지 사이에 base 가 또
    움직이면 게이트에 없던 커밋이 얹힌다(2026-07-29 실측). 원 이슈에만
    남기면 응답률이 낮다(이슈 #579 실측 — 5건 중 #123 만 응답했고 #385·
    #552 는 무응답으로 흘렀다) — 이어받을 `wait:merge` 자식이 있으면 그
    자식이 다음 회차에 볼 로그로 넘기고, 없으면 원 이슈에 자유답변형
    `[결정 필요]` 카드를 세운다. 끼어든 커밋이 전부 auto-sync 면 카드도
    자식 로그도 없이 원 이슈에 한 줄만 남긴다(이슈 #992).

    git 으로 재는 몫(`_tree_facts`)과 DB 에 적는 몫(`_tree_record`)이 따로다."""
    facts = _tree_facts(row, sha, repo_path, gated, tip)
    _tree_record(conn, row, facts)


def _tree_facts(row, sha, repo_path, gated=None, tip=""):
    """게이트 트리와 머지 트리를 잰다 → `{"sha", "differ", "autosync"}`. 같거나 못 재면 `differ` 가 거짓이다.
    `autosync` 는 다를 때만 잰다(`_autosync_only_count`). 게이트 기록이 없으면 올린 끝 `tip` 과 견준다 — 이름은 그새 움직인다."""
    if gated:
        rc1, t1, _e = _git(repo_path, "rev-parse", f"{sha}^{{tree}}")
        rc2, t2, _e = _git(repo_path, "rev-parse", f'{gated["merge"]}^{{tree}}')
    else:
        rc1, t1, _e = _git(repo_path, "rev-parse", f'{row["base"]}^{{tree}}')
        rc2, t2, _e = _git(repo_path, "rev-parse", f'{tip or _ref(row)}^{{tree}}')
    if not (rc1 == 0 and rc2 == 0 and t1 != t2):
        return {"sha": sha, "differ": False, "autosync": 0}
    return {"sha": sha, "differ": True,
            "autosync": _autosync_only_count(repo_path, sha, gated["base"] if gated else None)}


def _tree_record(conn, row, facts):
    """`_tree_facts` 의 결과를 적는다 — 다르면 원 이슈 줄, 그다음 이어받을 자식 로그나 결정 카드(`_tree_check`)."""
    if not facts.get("differ"):
        return
    sha = facts.get("sha") or ""
    iid, base = row["issue_id"], row["base"]
    n_sync = facts.get("autosync") or 0
    if n_sync:
        # 끼어든 것이 세션 기록 동기화뿐이다 — 볼 사람에게 보낼 것이 없다.
        _log(conn, iid,
             f'[머지 확인] 게이트 트리 ≠ 머지 트리({sha}) — auto-sync 만 '
             f'끼어듦 — 영향 없음(그 사이 {base} 에 auto-sync {n_sync}건)')
        return
    # 원 이슈 줄은 **가장 먼저** 남긴다 — 아래 갈래(자식 탐색·결정 카드)가
    # 터져도 이 기록만은 잃지 않는다(기록 연속성).
    _log(conn, iid,
         f'[머지 확인] 게이트 트리 ≠ 머지 트리({sha}) — 그 사이 '
         f'{base} 가 움직였다. 빠진 커밋의 영향을 확인해라')
    try:
        import batch  # 지연 import — 워커는 배치 골격을 평소 모른다
        waiting, held = batch.merge_waiters(conn, iid)
    except Exception:  # noqa: BLE001 — 대조 실패가 머지 결과를 오염시키면 안 된다
        waiting, held = [], []
    children = waiting + held
    if children:
        # 이어받을 사람이 이미 정해져 있다 — 그 자식이 다음 회차에 이 로그를
        # 본다(`process` 안에서 `_tree_check` 가 `_resume_waiters` 보다
        # 먼저 돈다). hold 자식도 같다: 발사만 미루는 것이지 사람이 없는
        # 게 아니다.
        for child in children:
            _log(conn, child["id"],
                 f'[머지 확인] 선행 #{iid} 머지({sha}) — 게이트 트리 ≠ 머지 '
                 f'트리, 그 사이 {base} 가 움직였다. 빠진 커밋의 영향을 이 '
                 '회차에서 확인해라')
        return
    # 이어받을 후속이 없다 — 사람이 직접 답할 결정 카드를 원 이슈에 세운다.
    # 자유답변형으로 둔다: `N)`·`기본값:` 이 들어가면 선택지가 생기고 60분
    # 자동 확정이 붙는다.
    text = (f'[결정 필요] 게이트 트리 ≠ 머지 트리({sha}) — 그 사이 {base} 가 '
            '움직였는데 이어받을 wait:merge 후속이 없다. 머지된 '
            f'{base} 에서 빠진 커밋의 영향을 확인하고 결과를 답해라')
    try:
        import issues  # 지연 import — issues 는 merge_worker 를 모른다(순환 없음)
        issues.handle_log(iid, {"text": [text]})
    except Exception:  # noqa: BLE001 — 결정 카드 실패가 머지 결과를 오염시키면 안 된다
        pass


def _notify(row, title, message, kind="merge_fail", dedup="", sent_only=False, about="", gist="", of=None, owed=False):
    """실패·보류를 폰으로 알린다.

    **기본은 요구(`merge_fail`)이고, 끝났다는 통보만 호출부가 `merge` 를 명시한다**
    (이슈 #1231). `merge` 는 통지라(`notify.NOTICE_KINDS`) 배지 밖이고 폰에도 안
    간다 — 기본이 통지면 실패·보류·경합처럼 사람이 손봐야 풀리는 알림이 원장에만
    남는다(이슈 #705 가 그 서랍을 처음 짚었다). 그래서 빠뜨려도 사람을 부르는 쪽이
    기본이다. 요구 둘(`merge_fail`·보류·경합의 `blocked`)은 **배너(prio 4)** 로 나간다 — 소리만 나면 실패가
    묻힌다. `merge` 통지는 기본 우선순위다. 보류·경합 `blocked` 는 이상 갈래다(`lane="alert"` — 종류 기본은 세션 막힘이라 답 필요).

    `notify._dispatch` 가 발송처마다 예외를 삼키고 False 를 돌려주지만,
    여기 문자열 가공이나 원장 쪽이 새 예외를 낼 수 있으니 한 번 더 감싼다 —
    알림 실패가 `process` 로 새면 이미 끝난 머지가 실패로 오보고된다.

    원장 행에는 머지 요청 행 id 를 판정 근거(`refs`, 이슈 #2355)로 싣는다 — 해소된 알림 거두기(`retract`)가 머지 뒤
    push·배포 실패를 그 요청의 머지 sha 로 잰다. `sent_only` 는 dedup 을 폰에 닿은 행만으로 센다(`notify.emit` 의
    `dedup_sent_only`) — 몰림에 걸린 첫 시도가 그 열쇠를 태우지 않게.

    `about`·`gist` 는 폰 알림 꼴의 두 칸(이슈 #20415 판 3)을 `notify.emit` 에 그대로 넘긴다 — 이슈 알림이라 `about=""` 이면
    손질이 이슈에서 `#N <이슈 제목>` 을 짓고, `gist` 는 사람 말 한 줄이다. 부르는 자리가 준다(`tests/test_notify_shape_callers.py`).

    작업자(저장소의 집)에는 폰으로 보낼 발송처가 없다 — 할 일로 적고 관제소가 이 함수를 다시 부른다(`mergehome.tell`, 이슈 #20676). `of` 는
    그때만 쓴다: id 없는 행이 말하는 머지 요청의 번호다. `owed` 는 상태와 함께 이미 적었다는 뜻이다(`_note`)."""
    if owner.worker():
        mergehome.tell(row, title, message, owed=owed, of=of, kind=kind, dedup=dedup, sent_only=sent_only, about=about, gist=gist)
        return
    try:
        notify.emit(kind, f'{title}: #{row["issue_id"]} {row["branch"]}',
                    body=message[:NOTIFY_BODY_MAX], url=_merge_list_url(row),
                    issue_id=row["issue_id"], dedup=dedup, refs=_req_refs(row), dedup_sent_only=sent_only,
                    about=about, gist=gist,
                    **({"prio": 4} if kind in ("merge_fail", "blocked") else {}),
                    **({"lane": "alert"} if kind == "blocked" else {}),
                    tags=["twisted_rightwards_arrows"])
    except Exception:  # noqa: BLE001 — 알림 실패로 큐를 세우면 안 된다
        pass


def _merge_list_url(row):
    """머지 갈래 알림이 여는 주소 — 그 행의 저장소를 싣는다(이슈 #20179 판 6). 키를 못 읽어도 알림은 나간다(맨 `/merge`)."""
    try:
        key = _repo_key(row)
    except Exception:  # noqa: BLE001 — 주소 때문에 알림을 잃지 않는다
        key = None
    return scope.list_url(f"{OPS_SVC_BASE}/merge", key)


def _req_refs(row):
    """머지 요청 행 → 판정 근거 `{"merge_request": id}`. id 가 없는 행(`머지 확인 불가` 의 조각 dict)은 None(근거 없음)."""
    try:
        rid = row["id"]
    except (KeyError, IndexError, TypeError):
        return None
    return {"merge_request": rid} if isinstance(rid, int) and not isinstance(rid, bool) else None


def repair_display(row):
    """수리 세션의 `claude --name` — `merge-<큐 id>-<브랜치>`(이슈 #1994). 이 이름이 세션 행(`tmux` 칸)에 그대로
    남고, 화면의 수리 상태 판정(`merge_queue.repair_state`)이 `merge-<큐 id>-` 접두로 그 요청에 잇는다 — 큐 번호를
    빼면(옛 `merge-<브랜치>`) 같은 브랜치의 두 요청을 못 가른다."""
    return f'merge-{int(row["id"])}-{row["branch"]}'


def repair_prompt(row, verdict, detail, base_ref="", flaky=()):
    """수리 세션에게 줄 지시문.

    **세션은 develop 을 만지지 않는다** — 워크트리에서 고쳐 관제소 `merge-request`
    (`config.CLI_BIN`)로 큐에 재등록하는 것이 계약이다. 수리 세션이 직접 머지까지 해버리면
    이미 한 번 실패한 조합이 게이트를 다시 거치지 않고 develop 에 들어가
    자동 큐가 지키려던 문(=워커) 을 그 세션 스스로 우회하게 된다 — 사람이
    가장 자세히 봐야 할 실패 직후에 검증 경로가 사라지는 셈이다. 그래서
    이 규칙은 힌트가 아니라 프롬프트 본문에 명시로 박는다.

    **게이트 명령은 spec 에서 조립한다**(이슈 #170) — 여기에 `bin/esq-test`
    를 박아 두면 claude-home 세션에게 그 저장소엔 없는 명령을 시킨다. 세션은
    없는 명령을 보고 "무엇을 돌려야 초록인가" 를 스스로 지어내게 된다.

    다른 PC 의 행이면 그 PC 에서 도는 세션의 글이다(이슈 #20676). `base_ref` 는 관제소가 거기 보내 둔 지금의 기준 브랜치이고 명령 자리는 그
    PC 가 채운다. `flaky` 는 진 시험 가운데 다른 열린 이슈가 이미 맡은 것 `[(시험, 이슈 번호)]` 이다(`_known_flaky`, 이슈 #20837)."""
    spec = _spec(row)
    bin_ = "{wd_bin}" if row.get("pc") else config.CLI_BIN
    gate = _gate_cmd(spec) or "그 저장소의 게이트"
    base = row["base"]
    # 판 번호를 단 머지면 다시 올리는 명령에도 단다(이슈 #1779) — 서버가 실패 행에서 물려받는 것이 그물이고 이것은
    # 보이는 안내다. 판 번호가 없으면 지시문은 한 글자도 안 바뀐다.
    pan = _row_pan(row)
    pan_arg = f" --pan {pan}" if pan else ""
    common = (
        f'관제소 머지 큐가 브랜치 `{row["branch"]}` 를 '
        f'`{base}` 에 머지하려다 실패했다(이슈 #{row["issue_id"]}).\n\n'
        # 실패 내용(게이트 출력)은 콘솔이 지은 글이 아니다 — `protect` 로 감싸 실행기의 채우기가 그 속
        # `{wd_…}` 를 바꾸거나 남은 자리표시로 발사를 거절하지 않게 한다(이슈 #1153).
        f"실패 내용:\n```\n{prompt_pieces.protect(detail[:1200])}\n```\n\n"
        f"**계약(반드시 지켜라)**: 메인 체크아웃의 `{base}` 는 절대 만지지 "
        f"마라 — 직접 머지하지 말고, {base} 를 체크아웃하거나 push 하지 "
        f'마라. 수리는 이 브랜치(`{row["branch"]}`)의 워크트리 안에서만 '
        # 저장소 안의 `bin/` 이 아니라 관제소 CLI 다 — EdgeSquare 엔 `bin/merge-request` 가 없다(이슈 #1456)
        f"하고, 끝나면 `{bin_}/merge-request "
        f'{row["issue_id"]} {row["branch"]} --green "<무엇이 초록인지>"{pan_arg}` 로 '
        "큐에 다시 등록해라. 그러면 자동 워커가 게이트를 다시 돌리고 순서대로 "
        "민다 — 직접 머지하면 이 검증을 건너뛰게 된다.\n\n")
    if base_ref and not row.get("pc"):
        common += (f"**이 저장소의 머지는 다른 PC 에서 돈다.** 여기의 `{base}` 는 낡았을 수 있다. 관제소가 거기의 지금 `{base}` 를 `{base_ref}` 로 받아 "
                   f"두었다 — 아래의 base 는 모두 그것이다. 합칠 때는 `git merge {base_ref}` 를 하고, 그 이름은 옮기거나 지우지 마라. "
                   "실패 내용에 적힌 임시 폴더는 그 PC 에 있어 여기서는 안 열린다.\n\n")
    elif base_ref:
        common += (f'**이 세션은 `{row["pc"]}` 에서 돈다.** 여기의 `{base}` 는 낡았을 수 있다. 관제소가 지금의 `{base}` 를 `{base_ref}` 로 '
                   f"보내 두었다 — 아래의 base 는 모두 그것이다. 합칠 때는 `git merge {base_ref}` 를 하고, 그 이름은 옮기거나 지우지 마라. "
                   "실패 내용에 적힌 게이트 로그와 임시 폴더는 관제소 PC 에 있어 여기서는 안 열린다.\n\n")
    if spec and (spec.get("remote") or {}).get("client") == PCRUN_CLIENT:
        # **세션의 게이트 호출은 등록 PC 로 보내진다**(pc-run, #20228 판 6) — 15분 넘게 걸려 전경 Bash 시한(10분)에
        # 끊기면 PC 실행도 취소되고, 69 는 인프라 실패다. 그 뜻을 모르는 수리 세션은 69 를 빨강으로 읽고 없는 결함을
        # 찾는다. pc-run 원격이 없는 저장소의 프롬프트는 한 글자도 바뀌지 않는다.
        common += (f"`{gate}` 는 세션에서 부르면 등록 PC 로 보내진다 — Bash 의 run_in_background 로 부르고 완료 "
                   "알림을 기다려라. 종료코드 69 는 인프라 실패라 빨강이 아니니 같은 명령을 다시 불러라.\n\n")
    if flaky and verdict == "gate_red":
        owned = ", ".join(f"`{name}` 은 #{iid} 가 고친다" for name, iid in flaky)
        # 누구 탓인지 가린 빨강에만 잘라 말한다 — 안 가린 빨강이면 이 브랜치가 그 시험을 정말 깼을 수 있다
        common += (f"**이미 맡은 이슈가 있는 시험이다 — 여기서 파지 마라**: {owned}.\n" if MINE_HEAD in detail else
                   f"**전에 흔들려 맡은 이슈가 있는 시험이다**: {owned}. 이번에도 흔들린 것인지는 아직 가리지 않았다. 이 브랜치가 그 시험이나 그것이 재는 "
                   "코드를 고쳤는지 먼저 보고, 고쳤거나 다시 돌려도 지면 여기서 고친다. 아니면 파지 말고 그 이슈에 맡긴다.\n")
        if not _twice(row) and re.search(r"\) 외 \d+건", detail.partition(MINE_HEAD)[2]):      # 두 판을 돈 요청의 것은 칸이 다 들어 이미 뺐다
            common += "실패 내용의 「이 요청 탓」 목록이 잘렸다. 위 시험이 거기 드는지 게이트 로그로 먼저 확인하고, 들면 여기서 고친다.\n"
        common += "\n"
    if verdict == "conflict":
        # 풀기 전에 대기열을 먼저 본다(이슈 #1539) — 지금 base 에만 맞춰 풀고 줄 끝에 서면, 앞에 선 요청이 같은 줄을
        # 건드릴 때 그 요청이 착지한 뒤 또 진다(2026-11-06 큐 1272·1275·1280). 그 요청을 기다렸다 한 번만 푼다.
        common += (f"먼저 `{bin_}/merge-request {row['issue_id']} {row['branch']} "
                   '--green "<같은 증적>" --check` 로 대기열 충돌을 예측해라. 다른 이슈의 앞선 대기 요청과 '
                   "충돌한다고 나오면 지금 풀지 말고 같은 명령을 `--wait` 로 불러 멈춰라 — 그 요청이 머지된 뒤 "
                   "다시 떠 한 번만 푼다(이 이슈가 닫혀 있었으면 `--wait` 가 다시 연다 — 멈출 때 닫지 마라). 그렇지 않으면 아래대로 "
                   "한다 — `--wait` 가 거절됐으면 아래대로 풀되 재등록은 `--anyway` 를 붙여라(그 충돌은 등록이 다시 막는다).\n\n")
    if verdict == "conflict" and spec and spec.get("gate_ledger"):
        # 기록 저장소(이슈 #1527)는 머지 트리마다 전체 시험을 큐가 한 번 돈다 — 수리 세션에게 게이트 전체를 시키면
        # 같은 트리를 두 번 돌린다. 세션은 바꾼 곳의 표적 시험까지만 한다.
        return common + (
            "할 일: 워크트리에서 base 를 선병합하며 충돌을 해결하고, 바꾼 곳의 표적 시험을 돌린 뒤 "
            "재등록해라. 전체 시험은 큐가 머지 트리에서 한 번 돈다. 충돌 해결의 "
            "판단 근거를 이슈 로그에 한 줄 남겨라.")
    if verdict == "conflict" and spec and spec.get("quick"):
        # 전체 시험은 main 에서 따로 돈다(이슈 #20121) — 충돌마다 세션이 한 벌씩 돌면 걷은 부하가 되살아난다.
        return common + (
            "할 일: 워크트리에서 base 를 선병합하며 충돌을 해결하고, 바꾼 곳의 시험과 짧은 점검 "
            f"`{_gate_cmd(dict(spec, gate=spec['quick']['cmd']))}` 를 돌려 초록을 확인한 뒤 재등록해라. 충돌 해결의 "
            "판단 근거를 이슈 로그에 한 줄 남겨라.")
    if verdict == "conflict":
        return common + (
            "할 일: 워크트리에서 base 를 선병합하며 충돌을 해결하고, "
            f"`{gate}` 를 돌려 초록을 확인한 뒤 재등록해라. 충돌 해결의 "
            "판단 근거를 이슈 로그에 한 줄 남겨라.")
    if verdict == "contention":
        # 되풀이된 경합의 진단 세션(`redfollow`, 이슈 #20837)과 알림·화면이 쓰는
        # 안내다. 이슈 #551: 옛 문안이 없는 충돌을 풀라고 시켰다.
        return common + _contention_guidance(row, pan_arg)
    release = ("수리했으면 같은 이슈 번호로 재등록해라. 그 행의 큐 게이트가 초록으로 머지되면 "
               "정지가 저절로 풀린다. 사람의 '정지 해제' 버튼도 그대로 있다.")
    if verdict == "sync_conflict":
        ref = ((spec or {}).get("sync") or {}).get("ref") or "원 저장소 ref"
        fetch = "git fetch " + ref.replace("/", " ", 1)
        test = ("바꾼 곳의 표적 시험을 돌려라. 전체 시험은 큐가 머지 트리에서 한 번 돈다. "
                if spec and spec.get("gate_ledger") else f"`{gate}` 를 돌려 초록을 확인해라. ")
        return common + (
            f"할 일: 이 저장소는 포크라 큐가 게이트 전에 원 저장소 `{ref}` 를 `{base}` 로 따라 받는데, 거기서 충돌했다. "
            "이 브랜치 탓이 아닐 수 있다. **이 실패로 이 저장소의 머지 큐가 정지했다.** 충돌은 이 브랜치에서 푼다 — "
            f"워크트리에서 `git merge {base_ref or base}` 로 base 를 먼저 합치고, `{fetch}` 뒤 `git merge {ref}` 를 해 충돌을 "
            f"해결하고 커밋해라(rebase 하지 마라). {test}재등록 직전에 `{fetch}` 를 한 번 더 해 `{ref}` 가 움직였으면 "
            f"다시 merge 해라 — 큐는 브랜치가 지금의 `{ref}` 를 담고 있을 때만 따라 받기를 건너뛰고 게이트로 간다. "
            "충돌 해결의 판단 근거를 이슈 로그에 한 줄 남겨라. ") + release
    halted = HALT_TAIL in detail or detail.startswith(("게이트", "생략 점검 빨강")) and NO_HALT_TAIL not in detail      # 꼬리가 없던 때의 빨강은 늘 줄을 세웠다
    if verdict == "gate_red" and not halted and NO_HALT_TAIL not in detail:       # 판정이 없는 실패(`TROUBLE_HEADS`) — 없는 빨강과 없는 정지를 찾게 하지 않는다
        return common + (
            "할 일: 게이트가 진 것이 아니라 머지 도중에 탈이 나 이 요청만 내렸다. 큐는 계속 돈다. 실패 내용과 이슈 로그로 까닭부터 가려라. 이 브랜치 "
            "탓이면 고쳐 재등록하고, 관제소나 기계의 탈이라 브랜치에 고칠 것이 없으면 까닭을 이슈에 한 줄 적고 같은 증적으로 재등록해라.")
    if spec and spec.get("quick"):
        # 큐를 세우지 않는 저장소(이슈 #20121) — 정지 안내가 남으면 세션이 없는 정지를 풀러 간다.
        return common + (
            "할 일: base 와 합친 머지 커밋의 시험이 졌다. 이 요청만 내렸고 큐는 계속 돈다. "
            + (f"머지 커밋에서 다시 돌아도 졌고 {base} 에서는 통과하는 시험이다(거기 없다고 적혔으면 이 브랜치가 더한 시험이다). "
               if MINE_HEAD in detail
               else "한 번 더 돌고도 누구 탓인지 못 가렸다. 이 브랜치 탓인지부터 가려라. " if UNSURE_HEAD in detail
               else f"진 시험을 {base} 에서 견주지 못했으니 이 브랜치 탓인지부터 가려라. ")
            + "워크트리에서 base 를 합쳐 고치고, 진 시험과 바꾼 곳의 시험, 짧은 점검 "
            f"`{_gate_cmd(dict(spec, gate=spec['quick']['cmd']))}` 를 돌려 초록을 확인한 뒤 같은 이슈 번호로 재등록해라. "
            "원인을 이슈에 한 줄 적어라.")
    kept = not halted                                  # 줄을 안 세운 빨강(이슈 #20837) — 없는 정지를 풀러 가지 않게 한다
    red = (
        f"할 일: base 와 합친 머지 커밋의 게이트가 red 다. 이 요청만 내렸고 큐는 계속 돈다. `{base}` 의 끝은 초록으로 잰 것이라 이 브랜치나 "
        "그 둘의 조합부터 의심해라. 원인을 이슈에 한 줄 적어라. ") if kept else (
        "할 일: base 와 합친 머지 커밋의 게이트가 red 다. **이 실패로 이 저장소의 머지 "
        "큐가 정지했다** — 같은 저장소의 다른 대기 항목도 밀리지 않고 막혀 "
        f'있으니 먼저 원인을 가려라. `{base}` 자체가 red 인지(그러면 이 '
        "브랜치만의 문제가 아니다) 이 브랜치와의 조합이 red 인지 판정하고, 결과를 "
        "이슈에 적어라. ")
    first, last = _runs(row)
    if last:
        said = [", ".join(f"`{n}`" for n in dict.fromkeys(name for _lane, name in run)) or "모른다" for run in (first, last)]
        red += prompt_pieces.protect(f"\n\n게이트를 두 번 돌아 다 졌다.\n- 앞 판에서 진 시험: {said[0]}\n- 이번 판에서 진 시험: {said[1]}\n\n")
    # 같은 이슈의 초록 머지가 정지를 푼다(이슈 #1527, `_auto_release`).
    return common + red + ("수리했으면 같은 이슈 번호로 재등록해라." if kept else release)


def _contention_guidance(row, pan_arg=""):
    """경합 실패의 안내문(이슈 #551) — **이것은 충돌이 아니다** 를 먼저 말한다.

    `index.lock`·더티 트리는 다른 git 프로세스(statusline·하네스의 `git
    status`·동시 세션)와 순간 겹친 것이라 워크트리에 고칠 것이 없다. 할 일은
    같은 증적으로 다시 등록하는 것뿐이다. 이 문안에 「충돌을 해결」류의
    지시를 넣지 마라 — 그 문장이 사람을 없는 결함 찾기로 보냈다."""
    return (
        "할 일: **이것은 충돌이 아니다** — index.lock 이나 더티 트리 때문에 "
        "다른 git 프로세스와 순간 겹친 경합이라, 워크트리에도 브랜치에도 고칠 "
        "것이 없다. 재시도 폭을 다 써도 안 풀려 이 항목만 내렸다(큐는 계속 "
        "돈다). 할 일은 같은 증적으로 **재등록** 하나뿐이다 — 가장 짧은 길은 "
        "관제소 `/merge` 의 실패 행에 있는 「재시도」 버튼(failed→approved)이고, "
        f"셸에서는 `{config.CLI_BIN}/merge-request "
        f'{row["issue_id"]} {row["branch"]} --green "<같은 증적>"{pan_arg}` (repo bin/ 이 '
        "아니고 PATH 에도 없다 — 경로째로 쳐라). "
        "여전히 같은 자리에서 막히면 그 체크아웃에서 `git status` 로 남은 "
        "lock·미커밋 변경이 있는지만 확인해라.")


def _contention_notice(row, detail):
    """폰 알림용 한 줄 — `_notify` 가 200자로 자르므로 행동을 앞에 둔다."""
    return (f'충돌 아님(경합) — 한 시간 뒤 관제소가 이어 간다. 바로 하려면 /merge 「재시도」 또는 재등록: '
            f'{config.CLI_BIN}/merge-request '
            f'{row["issue_id"]} {row["branch"]} --green "<같은 증적>" / '
            f"{detail[:100]}")


# verdict → 알림 제목. **키를 명시로 둔다** — 예전 `"머지 충돌" if conflict
# else "머지 게이트 red"` 는 새 verdict 가 조용히 게이트 red 로 불렸다.
_REPAIR_TITLE = {
    "conflict": "머지 충돌",
    "gate_red": "머지 게이트 red",
    "sync_conflict": "따라 받기 충돌",
    "contention": "머지 경합",
}


# 구동기의 거절로 남긴 보류 줄의 꼬리 — 머리는 산 세션 보류와 같아 `sweep_held_repairs` 가 함께 집고, 사람이 누른 띄우기의
# 결과 화면(`merge_queue.handle_repair`)이 이 꼬리로 둘을 가른다
HELD_DRIVER_TAIL = "구동기가 돌아오면 tick 이 다시 띄운다"
HELD_FAR_TAIL = "그 세션이 끝난 것을 알게 되면 tick 이 다시 띄운다"
HELD_AWAY_TAIL = "그 PC 가 이어지면 tick 이 다시 띄운다"
HELD_GONE_TAIL = "저절로는 안 뜬다 — 머지 큐에서 「수리 세션 띄우기」를 눌러라"          # 등록에서 지운 PC — 기다려도 알 길이 없다
UNSTARTED_LIMIT = 3                     # 안 뜬 것으로 밝혀진 수리를 다시 띄우는 상한 — 넘으면 사람에게 넘긴다


def _driver_alert(why, iid):
    """구동기의 거절로 못 띄운 수리를 알린다 — 관제소 전체에 하루 한 통(`issues.driver_alert`)."""
    import issues  # 지연 import — issues 는 무겁고 거절할 때만 쓴다
    issues.driver_alert(why, f"#{iid} 의 머지 수리")


def _far_seat(row):
    """다른 PC 의 요청을 고칠 자리(이슈 #20676) → `(워크트리, 거기서 보이는 지금 기준 브랜치의 이름, 못 찾은 까닭, 기다리면 되는 까닭인가)`.

    워크트리는 그 PC 가 올린 목록에서 찾고 지금도 그 브랜치인지 그 PC 에 묻는다. 기준 브랜치는 `refs/pc/<이 PC>/heads/<base>` 로 보낸다 — 거기 펴진
    기준 브랜치를 안 건드리면서 충돌을 풀 커밋이 그 PC 에 있게 한다."""
    import gather
    import wtread
    pc, key, branch, base = row["pc"], _repo_key(row), row["branch"], row["base"]
    try:
        tree = next((t for t in wtread._list_of(pc).get(key, ()) if t["branch"] == branch), None)
        if tree is None:
            if _list_older(pc, row):
                return "", "", f"{pc} 의 목록에 아직 그 워크트리가 없다", True
            return "", "", f"{pc} 에 워크트리 없음", False
        _head, data = farside.ask(pc, "probe", {"repos": {key: [[tree["path"], []]]}}, timeout=gather.ASK_SEC)
        now = json.loads(data)[tree["path"]]
        if now[1] != branch:
            return "", "", f"{pc} 의 {tree['path']} 에 그 브랜치가 없다({now[5] or now[1] or 'detached'})", False
        home = gather.home(key)
        ref = f"refs/heads/{base}" if home in ("", pc) else f"refs/pc/{home}/heads/{base}"
        if home != pc:
            ref = next(iter(gather.push(key, pc, [ref], sec=PULL_SEC)))
        return tree["path"], ref, "", False
    except farside.Trouble as e:
        return "", "", f"{pc}: {e.why}", isinstance(e, farside.Away) or e.code == "busy"       # 그 밖은 이어져도 안 풀린다
    except (OSError, ValueError, LookupError, TypeError) as e:
        return "", "", f"{pc} 의 워크트리를 못 읽었다({e.__class__.__name__})", True


def _list_older(pc, row):
    """그 PC 의 워크트리 목록이 요청보다 먼저 온 것인가 — 만든 지 몇 초 안의 워크트리는 아직 목록에 없다. 파일 시각은 관제소의 시계다. 요청의
    시각은 초에서 끊겨 같은 초면 먼저 온 것으로 친다."""
    import mirror
    if not row.get("created"):
        return False
    came = os.stat(os.path.join(mirror.root(), pc, "trees.json")).st_mtime
    return came < dt.datetime.fromisoformat(row["created"]).timestamp() + 1


def _repair_place(row):
    """`sessguard.clear_for_launch` 에 줄 수리의 자리 — 브랜치가 있는 PC 다."""
    return {"pick": row["pc"]} if row.get("pc") else {"here": True}


def _hold_repair(conn, row, title, why, tail):
    """보류 줄 — 큐 번호와 판정을 박는다. 막은 것이 풀린 뒤 `sweep_held_repairs` 가 이 줄로 행과 판정을 되찾아 다시 띄운다(이슈 #959, 형식은
    `_HELD_RE`)."""
    _log(conn, row["issue_id"], f'[머지 수리 보류] {row["branch"]} (큐 {row["id"]} · {title}) — {why[:150]} — {tail}')


def _put_off_repair(row, title, detail, why):
    """그 PC 가 지금 못 받아 미룬 수리 — 보류 줄과 알림 한 통. 이어진 PC 가 발사를 거듭 못 받으면 훑을 때마다 여기 온다 — 훑기가 부른
    것(`swept`)은 앞의 보류 줄이 있으면 조용하다. 워커의 새 실패와 사람의 누름은 알린다(「재시도」는 같은 큐 번호를 다시 쓴다)."""
    told = False
    try:
        with contextlib.closing(tracker.connect()) as conn:
            told = row.get("swept") and any((m := _HELD_RE.match(x["text"])) and int(m.group(1)) == row["id"] and x["text"].endswith(HELD_AWAY_TAIL)
                       for x in tracker.logs(conn, row["issue_id"]))
            _hold_repair(conn, row, title, why, HELD_AWAY_TAIL)
    except Exception:  # noqa: BLE001 — 못 적었으면 저절로는 안 뜬다. 알림은 가야 한다
        why, told = why + " — 보류를 못 적어 저절로는 안 뜬다", False
    if told:
        return
    import repo_state       # 함수 안 — 조사 도우미만 쓴다
    _notify(row, title, f"{detail[:90]} / 수리 세션 미발사 — {why[:90]}", about="",
            gist=f'{title} — {repo_state.josa(row["pc"], "이", "가")} 지금 못 받아 수리 세션을 미뤘다')


def _unstarted(conn, row, since):
    """`repair_not_started` 가 이번 실패(가장 새 `[머지 실패]` 줄) 뒤에 건 보류의 수. None 이면 할 일이 없다 — 그 부탁(`since` 에 보냈다) 뒤에
    사람에게 넘겼거나, 수리가 떴거나 재개됐다. 넘긴 뒤에 사람이 띄운 부탁이 안 뜨면 수를 돌려줘 사람에게 다시 알리게 한다."""
    n = 0
    for x in tracker.logs(conn, row["issue_id"]):
        text = x["text"] or ""
        if text.startswith(f'[머지 실패] {row["branch"]} '):
            break
        m = _RESUMED_RE.match(text)
        if text.startswith(f'[머지 수리 넘김] {row["branch"]} (큐 {row["id"]})') and (not since or x["at"] >= since):
            return None
        if since and (text.startswith(f'[머지 수리 발사] {row["branch"]} ') and x["at"] >= since
                      or m and int(m.group(1)) == row["id"] and x["at"] > since):       # 같은 초의 재개는 이 부탁을 보낸 그 재개다
            return None
        m = _HELD_RE.match(text)
        n += bool(m and int(m.group(1)) == row["id"] and f'수리 세션이 {row["pc"]} 에 안 떴다' in text)
    return n


def repair_not_started(conn, rid, verdict, why, since=""):
    """떴는지 모르던 수리가 안 뜬 것으로 밝혀졌다(`errand.settle`) — 보류 줄과 알림을 남겨 tick 이 다시 띄운다. 다시 띄운 것이 거절되면 여느 발사 실패처럼
    사람에게 간다. 안 뜬 것이 `UNSTARTED_LIMIT` 번을 넘으면 보류 없이 사람에게 넘긴다. 두 번 불러도 한 번이고, 요청이 이미 `failed` 를 벗어났거나
    그 부탁(`since`) 뒤에 사람이 띄웠으면 아무것도 안 한다."""
    row = tracker.merge_req(conn, rid) if rid else None
    if not row or row["state"] != "failed" or _held(conn, row):
        return
    n = _unstarted(conn, row, since)
    if n is None:
        return
    title = _REPAIR_TITLE.get(verdict, f"머지 실패({verdict})")
    why = f"수리 세션이 {row['pc']} 에 안 떴다" + (f"({' '.join(why.split())[:60]})" if why else "")
    if n >= UNSTARTED_LIMIT:
        _log(conn, row["issue_id"], f'[머지 수리 넘김] {row["branch"]} (큐 {row["id"]}) — {why[:150]}. {n}번 다시 띄웠다 — 더 안 띄운다')
        _notify(row, title, f"{why} / {n}번 다시 띄웠다 — 직접 봐야 한다", about="", gist=f"{title} — 수리 세션이 거듭 안 떠서 직접 봐야 한다")
        return
    _hold_repair(conn, row, title, why, HELD_AWAY_TAIL)
    _notify(row, title, f"{why} — {HELD_AWAY_TAIL}", about="", gist=f"{title} — 수리 세션이 안 떠서 다시 띄우려 기다린다")


def _alone(row, mark, run):
    """`sessguard.launch_alone` 으로 띄운다 — 부른 쪽의 연결은 이미 닫혔다."""
    with contextlib.closing(tracker.connect()) as conn:
        return sessguard.launch_alone(conn, row["issue_id"], run, mark=mark)


def _known_flaky(conn, row, verdict, detail):
    """진 게이트 로그의 시험 가운데 다른 열린 이슈가 이미 맡은 것(이슈 #20837) → `[(시험, 이슈 번호)]`. 이 요청 탓으로 가려진 것
    (`MINE_HEAD` 뒤, 두 판에서 함께 진 것)은 뺀다. **못 읽으면 빈 목록이다** — 덤이라 발사를 막지 않는다."""
    if verdict != "gate_red":
        return []
    try:
        twice = {name for _lane, name in _twice(row)}
        names = [name for _lane, name in gatefail.failed(gatelog.read(row["id"])) if gatefail.is_test(name) and name not in twice]
        # 파라미터 이름에 빈칸·쉼표·괄호가 들 수 있어 목록을 가르지 않고 `이름(` 이 있나로 본다
        mine = detail.partition(MINE_HEAD)[2]
        return flakyfix.known(conn, _repo_key(row), [n for n in names if f"{n}(" not in mine], but=row["issue_id"])
    except Exception as e:  # noqa: BLE001 — 수리를 띄우는 것이 먼저다
        print(f"[merge_worker] 흔들린 시험 조회 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return []


def _diagnosis(conn, row):
    """상한에 닿은 요청이면 진단 절(`redfollow.section`). 누가 띄우든 같게 그 큐 번호의 사건으로 안다(이슈 #20837). 못 지으면 빈 글이다 —
    보통 수리라도 뜨는 것이 낫다."""
    try:
        return redfollow.section(conn, row)
    except Exception as e:  # noqa: BLE001 — 가드가 이미 쉬는 세션을 멈췄다
        print(f"[merge_worker] 진단 절을 못 지었다: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        return ""


def launch_repair(row, verdict, detail):
    """수리 세션을 띄운다. 처음 내려간 `contention` 으로는 부르지 않는다(이슈 #551 —
    경합은 고칠 것이 없다; `process` 가 알림만 보낸다). 다시 줄에 세운 뒤에도 되풀이된 것만
    진단으로 온다(`redfollow`, 이슈 #20837).

    **발사 결과를 안 뒤에만** "떴다"는 로그를 남긴다 — 발사(dispatch.run_claude)
    가 예외를 내거나 rc!=0 이면 세션은 실제로 안 뜬 것인데, 그걸 뜬 것처럼
    로그에 적으면 사람이 "누가 수리 중이겠지"하고 넘어가 실패 갈래의 재개
    의사가 증발한다(2026-08-19 durable — 과거 이 프로젝트에서 같은 모양의
    버그가 플래그를 발사 전에 지워 실패 갈래를 잃은 적 있다). 실패해도
    사람에게는 반드시 알린다 — 자동 수리가 안 떴다는 사실 자체가 가장 급한
    정보다.

    **가드(이슈 #841)** — 그 이슈에 산 세션이 있으면 띄우지 않는다
    (`sessguard.clear_for_launch`, 자동 발사와 같은 가드다: 쉬는 관제소 세션은 정지를
    확인한 뒤 띄우고, 일하는 세션·사람이 띄운 세션·레지스트리 조회 실패는 막는다).
    막으면 이슈 로그 `[머지 수리 보류]` 와 알림 한 통을 남기고 돌아간다. 가드를 못
    물었을 때(DB 연결 실패 등)도 띄우지 않는다 — 두 수리 세션이 한 워크트리를 만지는
    쪽이 더 비싸다. 띄우면 `repair` 묶음 행을 남긴다 — 그 행이 있어야 다음 가드가 이
    세션을 산 세션으로 센다.

    **브랜치가 있는 PC 에서 띄운다**(이슈 #20676) — 이 PC 의 행이면 앞 회차가 다른 PC 에서 돌았어도 끝난 것이 확실하면 여기서 고친다. 거기서 돌거나
    끝났는지 모르면 보류다(`clear_for_launch(here=)`). 다른 PC 의 행이면 거기의 워크트리를 찾아 지금의 기준 브랜치를 보낸 뒤(`_far_seat`) 가드를
    묻고 그 PC 에 띄운다. 지금 안 닿으면 보류이고 이어진 tick 이 띄운다.

    **구동기의 거절(이슈 #20632)은 가드보다 앞에서 묻는다** — 가드가 쉬는 세션을 멈추므로 그 뒤에 거절을 받으면 세션만 잃는다.
    거절이면 산 세션 때와 같은 머리의 보류 줄을 남겨 구동기가 돌아온 tick 이 띄운다."""
    title = _REPAIR_TITLE.get(verdict, f"머지 실패({verdict})")
    if owner.worker():                      # 집에서는 못 띄운다. 여기의 같은 이름 워크트리는 딴 브랜치일 수도 있다(이슈 #20676)
        mergehome.poke("repair", _repo_key(row))        # 할 일은 실패와 함께 적혀 있다(`_owes`)
        return
    # **그 브랜치의 워크트리에서 시작시킨다** — 프롬프트는 "이 브랜치의
    # 워크트리 안에서만 고쳐라" 라고 말하는데 정작 어디인지는 안 말한다.
    # `cwd` 를 안 주면 `dispatch.run_claude` 의 기본값이 `~` 라 세션이 홈에서
    # 떠 워크트리를 스스로 찾아야 하고, 못 찾으면 메인 체크아웃으로 흘러갈
    # 위험이 있다(계약이 금지하는 바로 그 방향이다). **워크트리가 없으면
    # 발사하지 않는다**(이슈 #267 리뷰) — 종전엔 홈에서 auto 모드로 떠 분류기에
    # 막혀 무해·무용했지만, 권한을 bypass 로 명시한 뒤로는 그 세션이 미신뢰
    # 홈에서 권한 없이 도는 것이 된다. 워크트리가 사라진 상태는 어차피 사람
    # 손이 가야 하니 알림으로 넘긴다.
    spec = _spec(row)
    far_pc = row.get("pc") or ""            # 여기의 같은 이름은 다른 브랜치의 워크트리다(이슈 #20676)
    base_ref, lack, later = "", "워크트리 없음", False
    if far_pc and spec:
        wt, base_ref, lack, later = _far_seat(row)
    else:
        wt = _worktree_for(spec["path"], row["branch"]) if spec else None
        base_ref = mergehome.base_here(_repo_key(row))[0] if wt else ""
    if not wt and later:
        _put_off_repair(row, title, detail, lack)
        return
    if not wt:
        _notify(row, title,
                f'{detail[:120]} / {lack} — 수리 세션 미발사, 직접 봐야 한다',
                about="", gist=f"{title} — {far_pc} 에서 고칠 자리를 못 잡아 수리 세션을 못 띄웠다" if far_pc
                else f"{title} — 워크트리가 없어 수리 세션을 못 띄웠다")
        return
    # 한 이슈에 산 세션은 하나다(이슈 #841) — 발사 **앞**에서 묻는다. 연결을 여는 데서
    # 터지든 판정 중에 터지든 못 물었으면 띄우지 않는다(fail-closed). 이 함수는 어떤
    # 예외도 `process` 로 새면 안 되므로(아래 뒷정리와 같은 이유) 여기서 다 받는다.
    try:
        conn = tracker.connect()
        try:
            refused = driver.refusal(conn, row["issue_id"], "-")     # 수리 세션은 모델을 안 고른다
            mark = sessguard.launch_mark(conn, row["issue_id"])
            cleared, reason = (False, refused) if refused else sessguard.clear_for_launch(
                conn, row["issue_id"], **_repair_place(row))
            far = launchgate.is_far(reason)
            if not cleared:
                tail = HELD_DRIVER_TAIL if refused else (HELD_FAR_TAIL if sessguard.waits(reason) else HELD_GONE_TAIL) if far \
                    else "산 세션이 끝나면 tick 이 다시 띄운다"
                _hold_repair(conn, row, title, reason, tail)
            flaky = _known_flaky(conn, row, verdict, detail) if cleared else []
            first = _diagnosis(conn, row) if cleared else ""
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 가드를 못 물었으면 띄우지 않는다
        _notify(row, title,
                f'{detail[:100]} / 수리 세션 미발사 — 가드 확인 실패'
                f'({e.__class__.__name__})',
                about="", gist=f"{title} — 가드를 못 물어 수리 세션을 안 띄웠다")
        return
    if not cleared:
        if refused:
            _driver_alert(refused, row["issue_id"])
        why = "구동기를 못 써" if refused else "세션이 끝났는지 몰라" if far else "산 세션이 있어"
        _notify(row, title, f'{detail[:100]} / 수리 세션 미발사 — {reason[:120]}',
                about="", gist=f"{title} — {why} 수리 세션을 안 띄웠다")
        return
    try:
        # 무인 발사 — 권한은 명시 bypass. 안 주면 auto 모드 분류기가
        # `bin/esq-test`·`git commit`·push 를 막아 수리 세션이 사람에게
        # 떠넘기고 끝난다(08-28 큐 91 실측, 이슈 #267).
        held, res = _alone(row, mark, lambda: dispatch.run_claude(
            first + repair_prompt(row, verdict, detail, **({"base_ref": base_ref} if base_ref else {}), **({"flaky": flaky} if flaky else {})),
            seq=row["id"],
            cwd=wt, display=repair_display(row), skip_perms=True,
            issue_id=row["issue_id"],       # seq 가 머지 요청 번호라 이슈를 따로 싣는다 — 담당 문턱(판 C 3.9)
            **({"pc": far_pc, "tie": {"origin": "repair", "branch": row["branch"], "rid": row["id"], "verdict": verdict}} if far_pc else {})))
        if held:                            # 가드를 함께 지난 다른 띄우기가 먼저 갔다
            with contextlib.closing(tracker.connect()) as conn:
                _hold_repair(conn, row, title, held, HELD_FAR_TAIL)
            if sessguard.outrun(held):      # 이 이슈의 세션이 방금 떴다. 그 세션이 끝나면 tick 이 보류 줄을 주워 띄우고 그때 알린다(이슈 #20910)
                return
            _notify(row, title, f"{detail[:100]} / 수리 세션 미발사 — {held[:120]}",
                    about="", gist=f"{title} — 같은 이슈를 먼저 띄우는 일이 있어 수리 세션을 안 띄웠다")
            return
        _label, rc, out = res
    except errand.Unsure as e:              # 보냈는데 떴는지 모른다 — 다시 띄우면 둘이 된다. 정산(`errand.settle`)이 확인해 이슈에 붙인다
        _notify(row, title, f"{detail[:90]} / 수리 세션이 {far_pc} 에 떴는지 모른다 — {e.reason[:60]}",
                about="", gist=f"{title} — 수리 세션이 떴는지 {far_pc} 에 확인하는 중이다")
        return
    except Exception as e:  # noqa: BLE001 — 발사 실패도 process 로 새면 안 된다
        _notify(row, title,
                f'{detail[:120]} / 수리 세션 발사 실패'
                f'({e.__class__.__name__}) — 직접 봐야 한다',
                about="", gist=f"{title} — 수리 세션 발사에 실패했다")
        return
    if far_pc and isinstance(res, dispatch.PutOff):
        _put_off_repair(row, title, detail, res.why or out)
        return
    if rc != 0:
        # CLI 가 낸 거절 사유를 싣는다(이슈 #755). 워크트리가 신뢰 폴더 밑이
        # 아니면 CLI 2.1.281+ 는 `--bg` 를 rc=1 「Workspace not trusted. Run
        # `claude` in <폴더> once and accept…」로 거절하는데, rc 만 보내면 사람은
        # 이유를 journal 에서 찾아야 한다. `_notify` 가 200자로 자르므로 상세를
        # 줄여 사유 자리를 낸다(70 + 사유 90 + 틀 33 = 193, 한 자리 rc 기준).
        why = " ".join((out or "").split())[:90]
        _notify(row, title,
                f'{detail[:70]} / 수리 세션 발사 실패(rc={rc}'
                f'{": " + why if why else ""}) — 직접 봐야 한다',
                about="", gist=f"{title} — 수리 세션 발사가 거절됐다")
        return
    # 발사(rc==0)는 이미 사실이다 — 여기서부터는 그 사실을 기록하는
    # 뒷정리일 뿐인데, `tracker.connect()` 가 던지면(예: DB 잠김) 이 블록
    # 전체가 예외로 새 `process()` 의 finally 를 뚫고 나간다. `process()` 는
    # 이미 verdict(conflict/gate_red)를 계산해 `_mark`·`_log` 까지 마친
    # 뒤 이 함수를 부르므로, 여기서 새는 예외는 그 계산된 verdict 를
    # `drain` 에 영영 못 돌려주게 만든다(2026-08-20 독립 리뷰 Important) —
    # `_log` 내부의 `sqlite3.Error` 스왈로우는 `add_log` 호출 자체만 덮지
    # `tracker.connect()` 는 안 덮는다. 사람에게 알리는 것만은 반드시
    # 살아남아야 하므로(로그 한 줄은 없어도 되지만 사람이 모르면 안 된다)
    # 이 블록 전체를 감싼다.
    try:
        bg = claude_run.parse_bg_id(out)
        conn = tracker.connect()
        try:
            _log(conn, row["issue_id"],
                 f'[머지 수리 발사] {row["branch"]} — 세션 {bg or "id 못 읽음"}')
            if bg:
                # `repair` 묶음 행 — 가드(`sessguard`)가 이 세션을 그 이슈의 산 세션으로
                # 센다(이슈 #841). 같은 연결로 쓰고, 실패는 아래 바깥 except 가 받는다.
                tracker.add_session(conn, row["issue_id"], _label, "", bg,
                                    skip_perms=1, origin="repair", pc=far_pc or sessguard.row_pc(bg=bg))
                import issues  # 지연 import — issues 는 무겁다
                issues._await_seen(conn, row["issue_id"], far_pc, bg)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 뒷정리 실패도 process 로 새면 안 된다
        _notify(row, title,
                f'{detail[:120]} / 수리 세션은 떴는데 뒷정리 기록에 실패'
                f'({e.__class__.__name__}) — 직접 확인해라',
                about="", gist=f"{title} — 수리 세션은 떴지만 기록에 실패했다")
        return
    _notify(row, title, f'{detail[:120]} / 수리 세션 {bg or ""} 발사',
            about="", gist=f"{title} — 수리 세션을 띄웠다")


def archive_after_merge(conn, row, sha, *, retry=False):
    """머지된 브랜치의 워크트리를 백업하고 정리한다. 결과 문자열을 돌려준다
    (`removed`·`kept: <사유>`·`failed: <사유>`·`no-worktree`, 다른 PC 의 것을 락 밖으로 미뤘으면 `later`) — 머지 경로는
    그 값으로 분기하지 않고, 재시도 스윕이 tick 보고에 싣는다.

    **그 이슈에 산 세션이 있으면 지우지 않는다**(이슈 #1779 판 2) — `kept: 산 세션`, 레지스트리를 못 읽으면
    `kept: 세션 확인 실패`. 세션이 끝난 뒤는 재시도 스윕이 지운다.

    **백업이 먼저다** — 안전 점검에 걸려 제거를 건너뛰더라도 백업은 남는다.
    삭제 결정을 미루게 만들던 부담(지우면 되돌릴 수 없다)을 없애는 게 목적
    이라, 그 부담을 다시 만들면 안 된다. 백업보다 먼저 SDD 원장을 `ledger_copy` 로
    뜬다(이슈 #1024) — 보관본은 `.superpowers/` 를 안 담는다.

    **`retry=True` 는 재시도 스윕(이슈 #280)의 호출이다** — 두 가지가 다르다.
    ① 워크트리가 **깨끗할 때만** 같은 시점(브랜치+sha) 백업을 재사용해 지운다
    (`worktree_archive.dirty_reason` — sha 는 커밋만 말하므로 1차 백업 뒤 얹힌
    미커밋 작업은 그 백업에 없다. 더러우면 `kept` 로 물러난다, 리뷰 C1). 재사용
    덕에 tick 마다 백업이 하나씩 늘지 않는다. ② 건너뛴 사유든 실패든 이슈
    로그에 **적지 않는다** — 첫 호출이 이미 적었고, 5분 tick 마다 같은 줄이
    쌓이면 사람이 읽는 이슈 로그가 무너진다. 전부 반환값으로 tick 보고에만
    실린다.

    **여기서 난 예외는 절대 process() 로 새지 않는다** — 이 함수가 불릴
    시점엔 머지가 이미 성공해 `merged` 로 기록까지 끝났다. 백업/정리 실패로
    process 가 실패를 보고하면 이미 끝난 머지를 사람이 다시 돌리게 만든다
    (이 클래스의 버그가 이 plan 안에서 두 번 나왔다 — launch_repair 의
    뒷정리 격리와 같은 논거). `worktree_archive.archive` 는 git 타임아웃 등
    OSError 가 아닌 예외도 낼 수 있어 안쪽 OSError 처리만으론 부족하다 —
    함수 전체를 바깥에서 한 번 더 감싼다.

    **바깥 except 자신도 새면 안 된다**(독립 리뷰 Minor) — 그 안에서
    `row["branch"]` 를 다시 인덱싱하면 row 에 그 키가 없을 때 `_log`(
    `sqlite3.Error` 만 삼킨다)를 통과 못 하는 새 예외가 나 이 함수 밖으로
    나간다. 그래서 `row` 인덱싱은 맨 위 한 번, `.get()` 으로만 한다 —
    핸들러가 무조건 쓸 수 있는 로컬을 만드는 것이 목적이다.

    **백업이 이미 섰는데 그 뒤에서 예외가 나면, 실패 로그에도 그 경로를
    싣는다**(독립 리뷰 Important) — `archive()` 성공 후 `safe_to_remove()`
    등에서 예외가 나는 상황은 안전 점검 거부와 사실상 같다(워크트리는
    남고 백업은 유효하다). 그런데 여기서 경로를 빼먹으면 사람이 백업을 못
    찾는다 — 이 태스크 전체의 목적(백업이 있으면 찾을 수 있어야 한다)에
    바로 어긋난다. `out` 을 미리 `None` 으로 묶어 두고 `archive()` 가
    끝나야 채운다 — 바깥 except 가 그 값을 그대로 읽는다.

    **partial-archive 는 archive() 자신이 치운다**(독립 리뷰 round 2 —
    round 1 은 로그로 "archive-root 아래 남았을 수 있다"고 알리는 것으로
    막았는데, 그건 사람에게 수색을 떠넘긴 것이었고 정작 `archive()` 진입
    직후(`os.makedirs` 다음 `_git` 호출)에서 나는 `TimeoutExpired`(OSError
    아님)엔 적용도 안 됐다 — 그 경로는 `out` 이 끝내 `None` 인 채 바깥
    except 로 떨어져 archive-root 언급조차 없었다). 지금은 `archive()` 가
    `os.makedirs(out)` 이후를 통째로 감싸 실패하면 자기가 만든 디렉토리를
    스스로 지우고 원래 예외를 다시 던진다 — 정상 실패 경로엔 고아가 안
    남는다. 아래 두 로그의 `ARCHIVE_DIR` 언급은 그 자체 정리마저 실패했을
    때(예: `shutil.rmtree` 가 `ignore_errors=True` 로 조용히 못 지운 경우)
    를 위한 belt-and-braces 다 — 평소엔 훑어도 없는 게 정상이다."""
    branch = row.get("branch", "?")
    issue_id = row.get("issue_id")
    base = row.get("base")
    out = None
    try:
        spec = _spec(row)
        if spec is None:
            # 여기까지 왔다는 건 머지가 이미 끝났다는 뜻이라 조용히 넘기면
            # 백업이 통째로 빠진 걸 아무도 모른다 — 로그로 말하고 나간다.
            _log(conn, issue_id,
                 f'[워크트리 백업 실패] {branch} — {_unknown_repo_reason(row)}')
            return "failed: 모르는 저장소"
        repo_path = spec["path"]
        if owner.worker():                      # 받아 둔 남의 브랜치만 걷는다. 세션이 도는지는 관제소가 안다. 거기의 정리 스윕이 그 워크트리의 PC 에서 치운다(이슈 #20676)
            if not _here(row):
                mergehome.drop_landed(_repo_key(row), _ref(row, True), _merged_tip(_repo_key(row), repo_path, base, sha))
            return "later"
        if row.get("pc"):                       # 워크트리가 거기 있다. 여기의 같은 이름은 다른 브랜치다(이슈 #20676)
            later = None if retry else _FAR_LATER.get()
            if later is None:
                return _tidy_far(conn, row["pc"], [(row, sha)], retry=retry)[0]
            later.append((row, sha, _last_session(conn, issue_id)))
            return "later"
        wt = _worktree_for(repo_path, branch)
        if wt is None:
            return "no-worktree"
        copy_sdd_ledgers(conn, row, wt, quiet=retry)  # 이슈 #1024 — 제거 전에. 안 던진다(재시도 스윕은 로그 없이)
        rc, branch_sha, _e = _git(repo_path, "rev-parse", _ref({**row, "branch": branch}))
        if retry:
            # 백업 재사용은 sha 로 찾는데 sha 는 커밋만 말한다 — 1차 백업 뒤
            # 얹힌 미커밋 작업은 그 백업에 없다. 더러우면 지우지 않는다(C1).
            dirty = worktree_archive.dirty_reason(wt)
            if dirty:
                return f"kept: {dirty}"
            out = worktree_archive.find_archive(branch,
                                                branch_sha if rc == 0 else "")
        if out is None:
            try:
                out = worktree_archive.archive(
                    repo_path, wt, branch, branch_sha if rc == 0 else "",
                    base, sha, issue_id)
            except OSError as e:
                if not retry:
                    _log(conn, issue_id,
                         f'[워크트리 백업 실패] {branch}({wt}) — {e} (워크트리는 '
                         "남긴다) — archive() 가 실패 시 자체 정리하지만 혹시 "
                         f"남았다면 {worktree_archive.ARCHIVE_DIR} 아래를 확인해라")
                return f"failed: 백업 실패 — {e}"
        status, why = _session_hold(conn, issue_id)
        if status:
            if not retry:
                _log(conn, issue_id, f"[워크트리 보관] {branch} — {why}")
            return status
        # `slots` 는 spec 이 준다(이슈 #170) — dev 슬롯 개념이 없는 저장소
        # 에선 `running_slot` 이 `<repo>/bin/dev-ls` 부재로 상수 거절이 돼
        # 백업만 서고 제거는 영영 안 된다.
        reason = worktree_archive.safe_to_remove(repo_path, wt, branch, _home_base(_repo_key(row), repo_path, base) or base,
                                                 slots=spec["slots"])
        if reason:
            if not retry:
                _log(conn, issue_id,
                     f'[워크트리 보관] {out} — 제거는 건너뛴다: {reason}')
            return f"kept: {reason}"
        rc, _o, err = _git(repo_path, "worktree", "remove", wt, "--force")
        if rc != 0:
            if not retry:
                _log(conn, issue_id,
                     f'[워크트리 보관] {out} — 제거 실패: {err[:150]}')
            return f"failed: 제거 실패 — {err[:150]}"
        how = "재시도로 제거" if retry else "백업 후 제거"
        _log(conn, issue_id,
             f'[워크트리 정리] {branch} {how} — 복원은 '
             f'{os.path.join(out, "RESTORE.md")}')
        _reap_worktree_procs(conn, issue_id, branch, wt)
        return "removed"
    except Exception as e:  # noqa: BLE001 — 머지는 이미 끝났다. 새면 재실행을 부른다
        if retry:
            # 재시도의 실패는 반환값으로만 — 5분마다 같은 줄이 쌓인다(I1)
            return f"failed: {e.__class__.__name__}: {e}"
        if out:
            where = f' — 백업은 {out} 에 있다'
        else:
            # archive() 가 진입 직후(os.makedirs 다음 첫 _git 호출 등)에서
            # 실패하면 out 은 끝내 채워지지 않는다 — 그 경우도 archive()
            # 가 자체 정리하므로 평소엔 archive-root 에 아무것도 없다.
            where = (' — archive() 가 실패 시 자체 정리하지만 혹시 '
                     f'남았다면 {worktree_archive.ARCHIVE_DIR} 아래를 '
                     "확인해라")
        _log(conn, issue_id,
             f'[워크트리 정리 실패] {branch} — 예상 못한 오류'
             f'({e.__class__.__name__}: {e}){where} — 워크트리를 직접 '
             "확인해라")
        return f"failed: {e.__class__.__name__}"


# 저장소 락을 쥔 자리(`drain`, `merge_queue.run`)가 착지한 다른 PC 의 워크트리를 모아 두는 목록이다(이슈 #20676). 그 PC 가 느리면 정리에 몇 분이 걸려 락을
# 놓은 뒤 `_tidy_later` 가 치운다. 그 앞에 죽으면 정리 스윕이 한다. None 이면 그 자리에서 치운다.
_FAR_LATER = contextvars.ContextVar("far_tidy_later", default=None)


def _tidy_later(later):
    """모아 둔 `(행, 머지한 sha, 그때 이 이슈의 가장 새 세션 행)` 을 PC 마다 묶어 치운다. 락 밖에서 부른다. 던지지 않는다 — 머지는 이미 사실이다."""
    if not later:
        return
    by_pc = {}
    for x in later:
        by_pc.setdefault(x[0]["pc"], []).append(x)
    try:
        with contextlib.closing(tracker.connect()) as conn:
            for pc, xs in by_pc.items():
                for i in range(0, len(xs), errand.TREES_MAX):
                    part = xs[i:i + errand.TREES_MAX]
                    try:
                        _tidy_far(conn, pc, [(row, sha) for row, sha, _last in part], since=[last for _row, _sha, last in part])
                    except Exception as e:  # noqa: BLE001 — 한 PC 의 탈이 다른 PC 의 몫을 막지 않는다
                        for row, _sha, _last in part:
                            _log(conn, row.get("issue_id"), f'[워크트리 정리 실패] {row.get("branch")} — {pc} 의 워크트리를 치우다 멈췄다'
                                                            f"({e.__class__.__name__}: {e}). 정리 스윕이 다시 한다")
    except Exception as e:  # noqa: BLE001 — 남은 것은 정리 스윕이 한다
        print(f"[merge_worker] 다른 PC 의 워크트리를 못 치웠다: {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)


def _last_session(conn, issue_id):
    return conn.execute("SELECT COALESCE(MAX(id), 0) FROM issue_session WHERE issue_id=?", (issue_id,)).fetchone()[0]


def _just_woken(conn, issue_id, last):
    """세션 행 `last` 뒤로 이 이슈에 세션이 떴거나 뜨는 중인가 → 까닭 또는 빈 글. 착지가 깨운 회차는 그 PC 의 등록부에 아직 없을 수 있다."""
    going = "SELECT 1 FROM work WHERE issue_id=? AND kind IN ('launch','session') AND state IN ('leased','started','uncertain') LIMIT 1"
    if _last_session(conn, issue_id) <= last and conn.execute(going, (issue_id,)).fetchone() is None:
        return ""
    return "이 이슈의 세션이 방금 떴거나 뜨는 중이다(끝나면 정리 스윕이 지운다)"


def _session_hold(conn, issue_id):
    """그 이슈에 산 세션이 있어 워크트리를 남겨야 하나 → `(상태, 로그에 적을 까닭)`, 없으면 빈 글 둘(이슈 #1779 판 2, 사용자 승인 1779.4). 인계하고
    멈추려는 세션도 센다. 세션이 끝난 뒤는 정리 스윕(`sweep_leftover_worktrees`)이 지운다."""
    try:
        rows = sessguard.registry_rows()
        live = sessguard.live_bound(conn, issue_id, rows)
        # 못 실은 구동기의 세션은 등록부에 없다(이슈 #20632) — 「없다」가 아니라 「못 물어봤다」다
        # 닿지 않는 PC 의 세션도 같다(이슈 #20676)
        unseen = "" if live else (sessguard._broken_driver_hold(conn, issue_id, set())
                                  or sessguard.lost_hold(conn, issue_id, rows))
        if unseen:
            raise sessguard.RegistryError(unseen)
    except sessguard.RegistryError as e:
        return "kept: 세션 확인 실패", f"제거는 건너뛴다: 세션 확인 실패 — {str(e)[:150]}"
    if live:
        return "kept: 산 세션", (f'산 세션 {", ".join(s["bg"] for s in live)} 이 이 이슈에서 일하는 중이라 '
                              "제거를 미룬다(세션이 끝나면 정리 스윕이 지운다)")
    return "", ""


def _home_base(key, repo_path, base):
    """집이 다른 PC 인 저장소를 관제소에서 볼 때 「기준 브랜치에 들었나」를 물을 ref, 그 밖에는 빈 글이다(이슈 #20676) — 부르는 쪽은 비면 제 기준
    브랜치에 묻는다. 관제소의 기준 브랜치는 손댄 것이 있으면 못 따라와, 착지한 것을 끝내 「안 머지됐다」로 읽는다. 받아 둔 ref 는 뒤처질 수만
    있어 덜 지우는 쪽으로 틀린다. 집을 못 읽었거나 받아 둔 것이 없어도 빈 글이다 — 없는 ref 를 대면 `safe_to_remove` 가 통과시킨다."""
    if owner.worker():
        return ""
    import gather
    try:
        home = gather.home(key)
        ref = gather._base_ref(gather.Repo(repo_path, base, home, True)) if home else ""
    except farside.Trouble:
        return ""
    return ref if ref and _git(repo_path, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")[0] == 0 else ""


def _merged_tip(key, repo_path, base, sha):
    """머지 커밋 `sha` 가 들인 브랜치의 끝 — 둘째 부모다(이슈 #20676). 다른 PC 의 워크트리는 HEAD 가 이것 그대로일 때만 지운다. 조상인지만 보면
    같은 이름으로 기준 브랜치에서 새로 판 것도 「머지됨」이다. 지금 기준 브랜치에 든 머지가 아니거나 못 읽으면 빈 글이다."""
    if not re.fullmatch(r"[0-9a-f]{7,64}", sha or ""):
        return ""
    rc, tip, _e = _git(repo_path, "rev-parse", "--verify", "--quiet", f"{sha}^2^{{commit}}")
    if rc or not tip or _git(repo_path, "merge-base", "--is-ancestor", sha, _home_base(key, repo_path, base) or f"refs/heads/{base}")[0]:
        return ""
    return tip


def _far_trees(pc, name, trees):
    """정리의 한 걸음을 그 PC 에 시킨다 → `([워크트리마다의 답] 또는 None, 못 들은 까닭, 했을 수도 있나)`. 다시 보내지 않는다."""
    try:
        got = errand.call(pc, name, {"trees": trees}).get("trees")
    except errand.Refused as e:
        return None, e.reason, False
    except errand.Unsure as e:
        return None, e.reason, True
    if not isinstance(got, list) or len(got) != len(trees) or not all(isinstance(x, dict) for x in got):
        return None, f"{pc} 의 답을 못 읽었다", True
    return got, "", False


def _tidy_far(conn, pc, items, *, retry=False, since=None):
    """다른 PC 에 있는 머지된 워크트리들을 그 PC 에서 치운다(이슈 #20676) → `items`(`(행, 머지한 sha)`)마다 `archive_after_merge` 의 답.

    두 걸음이다. `wt_keep` 이 원장을 읽고 백업한 뒤 HEAD 를 말하면, 여기서 원장을 적고 그 HEAD 가 머지한 끝인지와 산 세션이 없는지를 보고,
    `wt_drop` 이 그 HEAD 그대로일 때만 지운다. 묶음 하나가 걸음마다 부탁 하나다. 안 닿거나 도중에 끊기면 그대로 두고 정리 스윕이 처음부터 다시 한다.
    손댄 것은 관제소의 워크트리처럼 다룬다: 착지 바로 뒤면 백업이 그것을 모두 들었는지 그 PC 가 보고 지우고, 훑기(`retry`)는 남긴다. `since` 는 `items` 마다
    착지할 때의 가장 새 세션 행이다(`_just_woken`)."""
    out, asks = [""] * len(items), []

    def done(i, status, why="", tag="워크트리 보관"):
        out[i] = status
        if why and not retry:
            _log(conn, items[i][0].get("issue_id"), f'[{tag}] {items[i][0].get("branch")} — {why}')
    for i, (row, sha) in enumerate(items):
        spec = _spec(row)
        if spec is None:
            done(i, "failed: 모르는 저장소", _unknown_repo_reason(row), "워크트리 백업 실패")
            continue
        tip = _merged_tip(_repo_key(row), spec["path"], row["base"], sha)
        held = retry and _session_hold(conn, row.get("issue_id"))[0]     # 훑기에서 못 지울 것을 알면 그 PC 가 백업을 늘리지 않는다
        asks.append((i, spec, {"repo": _repo_key(row), "branch": row["branch"], "base": row["base"], "merged": sha if tip else "", "tip": tip,
                               "issue": row.get("issue_id") or 0, **({"held": True} if held else {})}))
    if not asks:
        return out
    got, why, _maybe = _far_trees(pc, "wt_keep", [a for _i, _s, a in asks])
    if got is None:
        for i, _spec_, _a in asks:
            done(i, f"kept: {why}", f"{pc} 의 워크트리를 못 치웠다: {why}. 정리 스윕이 다시 한다")
        return out
    drops = []
    for (i, spec, a), t in zip(asks, got):
        row = items[i][0]
        if t.get("gone"):
            out[i] = "no-worktree"
            continue
        head, path, backup = (str(t.get(k) or "") for k in ("head", "path", "backup"))
        if not (head and path and backup):
            why = str(t.get("why") or "답을 못 읽었다")[:200]
            done(i, f"kept: {why}", f"{pc} 의 워크트리를 못 치웠다: {why}")
            continue
        unwritten = _far_ledgers(conn, row, pc, path, t, quiet=retry)
        when = f', {t["at"]} 에 뜬 것' if t.get("at") else ""       # 손댄 것이 있으면 그 뒤에 바뀐 것은 거기 없다
        at = f"{pc} 의 {path}(백업은 {pc} 의 {backup}{when})"
        if unwritten:                       # 지우면 원장이 백업에만 남는다. 훑기가 처음부터 다시 한다
            done(i, f"kept: {unwritten}", f"{at} — {unwritten}. 지우지 않는다")
        elif head != a["tip"]:
            why = "머지한 끝을 못 읽었다" if not a["tip"] else f'HEAD 가 머지한 끝({a["tip"][:10]})이 아니다'
            done(i, f"kept: {why}", f"{at} — {why}. 지우지 않는다")
        elif t.get("dirty") and retry:
            out[i] = f'kept: {t["dirty"]} — {at}'
        elif since and (why := _just_woken(conn, row.get("issue_id"), since[i])):
            done(i, "kept: 방금 뜬 세션", f"{at} — {why}")
        elif (held := _session_hold(conn, row.get("issue_id")))[0]:
            done(i, held[0], f"{at} — {held[1]}")
        else:
            drops.append((i, at, backup, {"repo": a["repo"], "branch": a["branch"], "path": path, "sha": a["tip"], "slots": bool(spec["slots"]),
                                         "work": not retry, "left": t.get("left") or []}))
    if not drops:
        return out
    got, why, maybe = _far_trees(pc, "wt_drop", [a for _i, _at, _b, a in drops])
    for n, (i, at, backup, a) in enumerate(drops):
        t = got[n] if got is not None else {"why": f"지웠는지 모른다({why})" if maybe else why}
        if t.get("removed") is True:
            out[i], issue_id = "removed", items[i][0].get("issue_id")
            _log(conn, issue_id, f'[워크트리 정리] {a["branch"]} {"재시도로 제거" if retry else "백업 후 제거"} — '
                                 f'복원은 {pc} 의 {os.path.join(backup, "RESTORE.md")}')
            if t.get("procs"):
                _log(conn, issue_id, f'[워크트리 프로세스] {a["branch"]} — {pc} 에서 {str(t["procs"])[:600]}')
        elif t.get("gone"):
            out[i] = "no-worktree"
        else:
            why_not = str(t.get("why") or "답을 못 읽었다")[:300]
            done(i, f"kept: {why_not}", f"{at} — 제거는 건너뛴다: {why_not}")
    return out


def _far_ledgers(conn, row, pc, path, got, quiet):
    """`copy_sdd_ledgers` 의 다른 PC 몫 — 거기서 읽어 온 원장을 적는다. 자리는 `<PC>:<경로>` 다. 두 PC 의 같은 경로는 다른 폴더다. 못 적었으면
    까닭을 답한다."""
    branch, issue_id = row["branch"], row.get("issue_id")
    try:
        for rel, text in got.get("ledgers") or ():
            tracker.ledger_copy_add(conn, issue_id=issue_id, repo=row.get("repo", ""), branch=branch, wt_path=f"{pc}:{path}", file_path=rel, content=text)
    except Exception as e:  # noqa: BLE001
        return f"원장 사본을 DB 에 못 적었다({e.__class__.__name__}: {e})"
    if got.get("left") and not quiet:
        _log(conn, issue_id, f'[원장 사본 건너뜀] {branch} {", ".join(map(str, got["left"]))[:300]} — 크거나 못 읽어 DB 에 안 적었다. '
                             f'{pc} 의 백업이 그대로 들지 못하면 워크트리를 남긴다')
    return ""


def _reap_worktree_procs(conn, issue_id, branch, wt):
    """방금 지운 워크트리를 cwd 로 둔 프로세스를 거두고, 남긴 것과 함께 이슈 로그 한 줄로 알린다(이슈 #1635).

    **절대 던지지 않는다** — 제거는 이미 끝났다. 없으면 아무것도 안 적는다. 판정은
    `worktree_procs.classify`(주인 없는 고아만 거두고 세션·바깥 디렉터리를 쓰는 것은 남긴다)."""
    try:
        res = worktree_procs.sweep(under=wt)
        line = worktree_procs.summary_line(res)
        if line:
            _log(conn, issue_id, f"[워크트리 프로세스] {branch} — {line}")
    except Exception:  # noqa: BLE001 — 덤 정리다. 남은 것은 tick 스윕과 `watchdog worktree-procs` 가 본다
        pass


def sweep_stray_procs():
    """지워진 워크트리에 남은 고아 프로세스를 거둔다 → tick 보고 dict(이슈 #1635).

    머지 큐 밖에서 지운 워크트리(손 `git worktree remove`·`rm -rf`·worktree-cleanup)도 덮는
    자리다 — 지운 길과 상관없이 /proc 를 본다. 남긴 것은 `kept` 로 보고한다."""
    res = worktree_procs.sweep()
    return {"reaped": len(res["reaped"]), "reaped_mb": res["reaped_kb"] // 1024,
            "kept": [f"{p['pid']} {p['name']}: {p['reason']}" for p in res["kept"]][:10]}


# SDD 원장(이슈 #1024 spec 5.5) — 워크트리 제거 전에 tracker.db 로 사본을 뜬다.
SDD_LEDGER_GLOB = (".superpowers", "sdd", "*", "progress.md")
LEDGER_COPY_MAX_BYTES = 256 * 1024


def copy_sdd_ledgers(conn, row, wt, *, quiet=False):
    """워크트리의 SDD 진척 파일을 `ledger_copy` 로 사본 뜬다 → `"copied N"` 또는 `"failed: …"`.

    **절대 던지지 않는다** — 머지는 이미 끝났고, 사본은 화면을 위한 덤이다. 실패는 이슈 로그 한 줄
    (`[원장 사본 실패]`)로 남기고 돌아간다. 너무 큰 파일(`LEDGER_COPY_MAX_BYTES` 초과)은 건너뛰고
    `[원장 사본 건너뜀]` 한 줄을 남긴다 — 진척 파일이 그만큼 크면 원장이 아니라 다른 것이다.
    `quiet=True`(재시도 스윕)면 두 줄 다 안 적는다 — 스윕은 5분마다 돌아 같은 줄이 쌓인다."""
    branch = row.get("branch", "?")
    issue_id = row.get("issue_id")
    try:
        n = 0
        for path in sorted(glob.glob(os.path.join(wt, *SDD_LEDGER_GLOB))):
            rel = os.path.relpath(path, wt)
            if os.path.getsize(path) > LEDGER_COPY_MAX_BYTES:
                if not quiet:
                    _log(conn, issue_id, f"[원장 사본 건너뜀] {branch} {rel} — "
                                         f"{LEDGER_COPY_MAX_BYTES // 1024}KB 를 넘는다")
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                content = f.read()
            if tracker.ledger_copy_add(conn, issue_id=issue_id, repo=row.get("repo", ""),
                                       branch=branch, wt_path=wt, file_path=rel,
                                       content=content):
                n += 1
        return f"copied {n}"
    except Exception as e:  # noqa: BLE001 — 머지는 이미 사실이다
        if not quiet:
            _log(conn, issue_id, f"[원장 사본 실패] {branch} — {e.__class__.__name__}: {e}")
        return f"failed: {e.__class__.__name__}"


DIRTY_NOTE = "사람이 봐야 한다"


def _note_dirty_leftover_once(conn, row, reason):
    """더러워서 못 지운 잔존을 이슈 로그에 **한 번만** 적는다(리뷰 N1).

    재시도 스윕은 건너뛴 사유를 tick 보고에만 싣는다(로그 스팸 방지). 그런데
    "미커밋 작업이 얹혀 있어 무인 제거 대상이 아니다" 는 사람이 봐야 풀리는
    상태라, 어디에도 안 적히면 14일 창이 닫힌 뒤 원래 문제(잔존이 조용히
    쌓인다)로 되돌아간다. 같은 브랜치에 이미 적혀 있으면 안 적는다 — 판정
    근거는 이슈 로그 자체라 표를 새로 만들지 않는다."""
    iid = row.get("issue_id")
    branch = row.get("branch") or ""
    marker = f"[워크트리 보관] {branch} — {DIRTY_NOTE}"
    try:
        if any(marker in (entry.get("text") or "")
               for entry in tracker.logs(conn, iid)):
            return
    except sqlite3.Error:
        return
    _log(conn, iid, f"{marker}: {reason} — 지우지 않는다. 워크트리를 직접 "
                    "보고 커밋하거나 정리해라(재시도 스윕, 이슈 #280)")


def sweep_leftover_worktrees(conn, days=LEFTOVER_DAYS, limit=LEFTOVER_LIMIT):
    """머지됐는데 워크트리가 남은 행을 다시 정리한다(이슈 #280). 결과 dict.

    제거는 원래 머지 직후 `archive_after_merge` 한 번뿐이었다 — 그때 dev 슬롯이
    떠 있으면 건너뛰고(정당하다) **다시는 안 봤다**. 2026-09-02 실측: 슬롯이
    내려간 뒤에도 i137(9일)·i218·i224 가 그대로 남았고, 백업이 죽은 i210·i212 는
    백업도 제거도 없었다. 이 스윕이 그 "다시 보기"다 — 최근 `days` 일 안에
    `merged` 로 끝난 행 중 워크트리가 아직 있는 것을 `retry=True` 로 다시 민다.

    **브랜치 끝이 그 행이 머지한 커밋의 조상일 때만 지운다**(`kept_unmerged`) —
    머지 뒤 새 커밋이 얹혔거나, 머지 뒤 같은 이름으로 다시 판 브랜치(이슈 #1513)면
    사람이 그 워크트리를 쓰는 중이다. 큐를 다시 타면 그때 `archive_after_merge` 가
    새로 돈다.

    다른 PC 의 행은 그 PC 가 올린 목록에 아직 있는 것만 모아 PC 마다 한 번 묻는다(`_sweep_far`, 이슈 #20676).

    같은 (저장소, 브랜치)가 여러 행에 있으면(재등록) 최신 행 하나만 본다 —
    `merge_reqs` 가 id 내림차순이라 처음 만난 것이 최신이다.

    **상한은 비싼 검사에만 건다**(리뷰 I2) — `git worktree list` 는 저장소당
    한 번, `merge-base` 는 싸서 전부 돌고, `bin/dev-ls`(최대 6.8초)가 도는
    `archive_after_merge` 만 `limit` 건이다. 그리고 **후보 순서를 tick 마다
    돌린다** — id 고정 순서면 상시 `kept` 인 10건이 매 tick 같은 자리를 차지해
    11번째는 창이 닫힐 때까지 한 번도 시도되지 않는다."""
    cutoff = (dt.datetime.now() - dt.timedelta(days=days)).isoformat(
        timespec="seconds")
    out = {"removed": 0, "kept": 0, "kept_unmerged": 0, "failed": 0,
           "deferred": 0, "reasons": []}
    seen = set()
    listings = {}
    candidates = []
    far = {}
    for row in tracker.merge_reqs(conn, state="merged"):
        if (row.get("updated") or "") < cutoff:
            continue
        key = (_repo_key(row), row.get("branch"), row.get("pc") or "")
        if key in seen:
            continue
        seen.add(key)
        if row.get("pc"):
            far.setdefault(row["pc"], []).append(row)  # 그 워크트리는 다른 PC 에 있다
            continue
        # 경로만 본다 — 탐침하지 않는다(행마다 git·DB 쓰기가 붙던 자리).
        spec = config.merge_repo(_repo_key(row))
        if spec is None:
            continue
        repo_path = spec["path"]
        if repo_path not in listings:
            rc, lst, _e = _git(repo_path, "worktree", "list", "--porcelain")
            listings[repo_path] = lst if rc == 0 else ""
        branch = row.get("branch") or ""
        if _worktree_for(repo_path, branch, listing=listings[repo_path]) is None:
            continue
        # 잣대는 base 가 아니라 **그 요청이 머지한 커밋**이다(이슈 #1513) — 머지 뒤 같은 이름으로
        # base 에서 새로 판 브랜치는 끝이 base 의 조상이라 base 잣대로는 「머지됨」으로 읽혀, 옛 행이
        # 새 워크트리를 지웠다(납품 브랜치 `<사이트>-delivery-<날짜>` 의 같은 날 재빌드). sha 를 못
        # 읽으면 지우지 않는다 — 이 스윕은 잔존을 치우는 덤이라 남기는 쪽이 안전하다.
        merged_sha = ((row.get("detail") or "").split() or [""])[0]
        rc = 1
        if re.fullmatch(r"[0-9a-f]{7,40}", merged_sha):
            rc, _o, _e = _git(repo_path, "merge-base", "--is-ancestor",
                              _ref(row), merged_sha)
        if rc != 0:
            out["kept_unmerged"] += 1
            continue
        candidates.append(row)
    for pc, rows in far.items():
        _sweep_far(conn, pc, rows, limit, out)
    if not candidates:
        return out
    start = int(time.time() // 300) % len(candidates)
    rotated = candidates[start:] + candidates[:start]
    for i, row in enumerate(rotated):
        branch = row.get("branch") or ""
        if i >= limit:
            out["deferred"] += 1
            continue
        # merged 행의 detail 은 sha 로 시작한다(타임아웃 갈래는 사유가 뒤에
        # 붙는다) — RESTORE.md 머리에 sha 만 실리게 첫 토큰만 넘긴다.
        merged_sha = ((row.get("detail") or "").split() or [""])[0]
        _tally(conn, out, row, archive_after_merge(conn, row, merged_sha, retry=True), branch)
    return out


def _tally(conn, out, row, status, name):
    if status == "removed":
        out["removed"] += 1
    elif status.startswith("kept"):
        out["kept"] += 1
        out["reasons"].append(f"{name}: {status[6:][:120]}")
        if DIRTY_NOTE in status:
            _note_dirty_leftover_once(conn, row, status[6:])
    elif status.startswith("failed"):
        out["failed"] += 1
        out["reasons"].append(f"{name}: {status[8:][:120]}")


def _sweep_far(conn, pc, rows, limit, out):
    """한 PC 의 잔존을 묶어 한 번 묻는다. 목록은 그 PC 가 올려 둔 것이라 남은 것이 없으면 아무것도 안 묻는다. 못 읽은 목록은 「없다」가 아니다."""
    import wtread
    try:
        trees = wtread._list_of(pc)
    except (OSError, ValueError) as e:
        out["reasons"].append(f"{pc}: {wtread._why_no_list(pc, e)}"[:160])
        return
    todo = []
    for row in rows:
        spec, sha = config.merge_repo(_repo_key(row)), ((row.get("detail") or "").split() or [""])[0]
        tree = next((t for t in trees.get(_repo_key(row), ()) if t["branch"] == row.get("branch") and not t["main"]), None)
        if spec is None or tree is None:
            continue
        tip = _merged_tip(_repo_key(row), spec["path"], row["base"], sha)
        if not tip or tree["head"] not in ("", tip):
            out["kept_unmerged"] += 1
        else:
            todo.append((row, sha))
    if not todo:
        return
    start = int(time.time() // 300) % len(todo)
    todo = todo[start:] + todo[:start]
    out["deferred"] += len(todo[limit:])
    try:
        got = _tidy_far(conn, pc, todo[:limit], retry=True)
    except Exception as e:  # noqa: BLE001 — 한 PC 의 탈이 다른 PC 의 몫을 막지 않는다
        got = [f"failed: {e.__class__.__name__}: {e}"] * len(todo[:limit])
    for (row, _sha), status in zip(todo, got):
        _tally(conn, out, row, status, f'{pc}:{row.get("branch")}')


# `launch_repair` 의 보류 줄과 재집기의 재개 줄(이슈 #959). 큐 번호로 행에 잇는다 —
# 브랜치만으로는 재등록한 같은 브랜치의 옛 행과 갈리지 않는다.
_HELD_RE = re.compile(r"^\[머지 수리 보류\] \S+ \(큐 (\d+) · ([^)]*)\)")
_RESUMED_RE = re.compile(r"^\[머지 수리 재개\] \S+ \(큐 (\d+)\)")
_TITLE_VERDICT = {v: k for k, v in _REPAIR_TITLE.items()}


def _held(conn, row):
    """그 행이 아직 보류 중이면 (보류 때의 verdict, 보류 줄 글), 아니면 None.

    보류 중 = 그 큐 번호의 `[머지 수리 보류]` 가 있고, 그보다 뒤의 `[머지 수리 재개]`
    가 없다. 재개 뒤에 다시 보류되면(재개 직후 새 세션이 끼어든 경합) 다시 보류 중이다.
    로그는 id 내림차순이라 처음 만난 줄이 최신이다."""
    held = resumed = None
    for entry in tracker.logs(conn, row["issue_id"]):
        text = entry.get("text") or ""
        m = _HELD_RE.match(text)
        if held is None and m and int(m.group(1)) == row["id"]:
            held = (entry["id"], m.group(2), text)
        m = _RESUMED_RE.match(text)
        if resumed is None and m and int(m.group(1)) == row["id"]:
            resumed = entry["id"]
        if held is not None and resumed is not None:
            break
    if held is None or (resumed is not None and resumed > held[0]):
        return None
    verdict = _TITLE_VERDICT.get(held[1])
    return None if verdict is None else (verdict, held[2])


def held_driver_why(text):
    """보류 줄(`_held` 의 글)이 구동기의 거절로 남은 것이면 그 사유, 아니면 빈 글 — 화면은 이때 막은 세션이 아니라 이 사유를 말한다."""
    m = _HELD_RE.match(text)
    if not m or not text.endswith(HELD_DRIVER_TAIL):
        return ""
    return text[m.end():].removesuffix(HELD_DRIVER_TAIL).strip().strip("—").strip()


def manual_verdict(detail, held=None, sync=False):
    """사람이 띄우는 수리(`merge_queue.handle_repair`, 이슈 #20252)의 verdict — 워커가 실패 때 고른 것과 같은 자로 되짚는다.
    보류 줄의 verdict(`_held`)가 있으면 그것, 따라 받기 충돌 정지(`sync`)면 `sync_conflict`, 실패 글이 「충돌:」이면
    `conflict`, 「경합:」이면 None(경합은 고칠 것이 없다 — 이슈 #551, 재등록이 길이다), 그 밖은 `gate_red`."""
    if held:
        return held
    if sync:
        return "sync_conflict"
    d = detail or ""
    if d.startswith("충돌:"):
        return "conflict"
    if d.startswith("경합:"):
        return None
    return "gate_red"


def _held_verdict(conn, row):
    """그 행이 아직 보류 중이면 보류 때의 verdict, 아니면 None(`_held`)."""
    h = _held(conn, row)
    return h[0] if h else None


def held_sweeper(rows, days=HELD_REPAIR_DAYS, now=None):
    """보류된 실패 행을 `sweep_held_repairs` 가 아직 집는가 — 행을 받아 참·거짓을 내는 함수. 머지 큐의 판정(`merge_queue._settle`)도 이것으로
    「기다리면 관제소가 띄운다」를 정한다. `rows` 는 머지 요청 전부다(취소된 뒤 요청도 앞 보류를 끝낸다)."""
    cutoff = ((now or dt.datetime.now()) - dt.timedelta(days=days)).isoformat(timespec="seconds")

    def lane(r):
        return _repo_key(r), r.get("branch"), r.get("executor") or "", r.get("pc") or ""       # 다른 PC 의 같은 이름은 딴 브랜치다
    latest = {}
    for r in rows:
        latest[lane(r)] = max(latest.get(lane(r), 0), r["id"])
    return lambda r: (r.get("updated") or "") >= cutoff and latest.get(lane(r), 0) <= r["id"]


def _guard_refusal(conn, row):
    """지금 이 행의 수리를 띄우면 막힐 까닭, 안 막히면 빈 글. 로그도 알림도 안 남긴다. 가드라 쉬는 관제소 세션은 멈춘다."""
    try:
        _wt, _ref_there, reason, later = _far_seat(row) if row.get("pc") else ("", "", "", False)     # 안 닿는 동안 줄과 알림이 쌓이지 않게
        cleared, reason = (False, reason) if later else sessguard.clear_for_launch(conn, row["issue_id"], **_repair_place(row))
    except Exception as e:  # noqa: BLE001 — 못 물었으면 띄우지 않는다
        cleared, reason = False, f"가드 확인 실패({e.__class__.__name__})"
    return "" if cleared else reason or "가드가 막았다"


def repair_refusal(conn, row):
    """`_guard_refusal` 에 구동기의 거절까지 — 거절을 가드보다 먼저 묻는다(`launch_repair` 와 같은 까닭)."""
    return driver.refusal(conn, row["issue_id"], "-") or _guard_refusal(conn, row)


def sweep_held_repairs(conn, days=HELD_REPAIR_DAYS, limit=HELD_REPAIR_LIMIT):
    """보류된 수리 세션을, 막던 것(산 세션, 구동기의 거절)이 풀린 뒤 한 번 다시 띄운다(이슈 #959·#20632).

    `launch_repair` 는 그 이슈에 산 세션이 있으면 `[머지 수리 보류]` 와 알림만 남기고
    돌아간다(이슈 #841 가드). 그 세션이 실패를 받아 고치면 좋지만, 「등록이 곧 인계」
    흐름의 세션은 등록 직후 닫고 몇 초 뒤의 충돌을 모른다 — 큐 645 는 보류 10초 뒤
    세션이 닫혀 하루 동안 방치됐다. 이 단계가 그 "다시 보기"다.

    대상: 최근 `days` 일 안에 갱신된 `failed` 행 중 보류 중(`_held_verdict`)이고, 같은
    (저장소, 브랜치)로 더 뒤에 등록된 요청이 없는 것(재등록했으면 그 세션이 받은 것이다).
    `failed` 를 벗어난 행(사람의 「재시도」·취소)은 표에서 이미 빠진다.

    **가드를 먼저 조용히 묻는다** — 아직 산 세션이 있으면 로그도 알림도 남기지 않고
    다음 tick 을 기다린다(`launch_repair` 를 바로 부르면 5분마다 보류 줄과 알림이 쌓인다).
    통과하면 `[머지 수리 재개]` 를 먼저 적고 `launch_repair` 를 부른다 — 재개 줄이 이 행을
    대상에서 빼므로 발사가 워크트리 없음·rc≠0 으로 실패해도 다시 시도하지 않는다(그 실패는
    `launch_repair` 가 사람에게 알린다). 가드를 못 물었으면 띄우지 않는다(fail-closed).

    고른 구동기가 새 발사를 거절하면(`driver.refusal`, 이슈 #20632) 가드를 묻지 않는다 — 가드가 쉬는 세션을 멈춘다. 재개 줄도
    남기지 않아 다음 tick 이 다시 보고, 알림은 관제소 전체에 하루 한 통이다."""
    out = {"relaunched": 0, "waiting": 0, "deferred": 0, "reasons": []}
    sweeps = held_sweeper(tracker.merge_reqs(conn), days)
    refused = None                              # 보류 행이 있을 때만 한 번 묻는다
    for row in reversed(tracker.merge_reqs(conn, state="failed")):
        if not sweeps(row):
            continue
        held = _held(conn, row)
        if held is None:
            continue
        verdict = held[0]
        branch = row.get("branch") or ""
        if _unlisted(conn, row.get("pc")):              # 사흘을 말없이 기다리지 않고 여기서 끝낸다
            why = f"{row['pc']} 가 세션을 받는 PC 로 등록돼 있지 않아 수리 세션을 못 띄운다. 그 브랜치를 다른 PC 에 놓고 다시 등록한다"
            if _log(conn, row["issue_id"], f'[머지 수리 재개] {branch} (큐 {row["id"]}) — 띄우지 않고 끝낸다. {why}'):
                _notify(row, "머지 수리를 못 한다", why, about="", kind="blocked", dedup=f"merge_repair_unlisted:{row['id']}",
                        gist=f"{row['pc']} 가 등록돼 있지 않아 수리 세션을 못 띄운다")
            continue
        if out["relaunched"] >= limit:
            out["deferred"] += 1
            continue
        if refused is None and (refused := driver.refusal(conn)):
            _driver_alert(refused, row["issue_id"])
        if why := refused or driver.refusal(conn, row["issue_id"], "-"):       # 조정 하위 이슈는 그 행만 막힌다
            out["waiting"] += 1
            out["reasons"].append(f"{branch}: {why[:120]}")
            continue
        if reason := _guard_refusal(conn, row):
            out["waiting"] += 1
            out["reasons"].append(f"{branch}: {reason[:120]}")
            continue
        _log(conn, row["issue_id"],
             f'[머지 수리 재개] {branch} (큐 {row["id"]}) — 보류하게 한 세션이 끝났다, '
             "수리 세션을 다시 띄운다(이슈 #959)")
        launch_repair(dict(row, swept=True) if row.get("pc") else row, verdict, row.get("detail") or "")
        out["relaunched"] += 1
    return out


# 정지가 막 선 줄은 알리지 않는다(초) — `_set_halt` 와 `launch_repair` 사이(같은 처리 안)에 잰 「뜬 적 없음」은 거짓이라 그
# 알림이 열쇠를 태운다. tick 한 번(5분)이 지나면 발사 결과가 판정에 든다
HALT_ALERT_AFTER_S = 300


def notify_unrepaired_halts(conn, now=None, emit=None):
    """정지했는데 아무도 안 고치는 줄을 사람에게 한 번 알린다(이슈 #20252) → `{"sent": [dedup 열쇠]}`(쉬면 `skipped` 에 까닭).

    판정은 화면 정지 행과 같은 자다 — `merge_queue.repair_map`(브랜치 착지는 git 으로 잰다 — `branch_in_base`)으로 실패마다 수리
    상태를 읽고 `merge_rows.halt_fixing` 이 그 줄을 풀 수리를 고르며, `merge_queue.halt_alert` 가 「아무도 안 고친다」일 때만 알림을
    낸다. 고친 요청이 큐에 있거나 세션이 일하거나 기다리면 이어지는 줄, 막 선 정지(`HALT_ALERT_AFTER_S`)는 조용하다.

    **한 정지에 한 통** — 열쇠(`halt-norepair:<저장소>:<행>:<빨강 수>:<정지 시각>`)를 알림 원장의 dedup 이 30일 거르되 **폰에 닿은
    행만** 센다(`sent_only`) — 몰림에 걸린 시도가 열쇠를 태우지 않는다. 조용시간·음소거·최소 중요도에 걸리는 동안은 부르지 않는다
    — 부르면 그 시도가 tick 마다 원장에 쌓이고, 조용시간이 끝난 첫 tick 이 보낸다. `emit` 은 시험이 바꾸는 발송 자리다."""
    import merge_queue    # 지연 import — merge_queue 가 이 모듈을 머리에서 부른다
    import merge_rows
    emit = emit or _notify
    halts = merge_queue._halts(conn)
    if not halts:
        return {"sent": []}
    now = now or dt.datetime.now()
    gate = notify.gate_of("merge_fail", 4, now.strftime("%H:%M"), notify.load_pref(conn))
    if gate:
        return {"sent": [], "skipped": gate}
    rows = tracker.merge_reqs(conn)
    facts = {"halts": halts, "halt_meta": {k: _halt_meta(conn, k) for k in halts}, "rows": rows,
             "repairs": merge_queue.repair_map(conn, rows, now, in_base=merge_queue.branch_in_base), "uncertain": {}}
    sent = []
    for repo, reason in halts.items():
        meta = facts["halt_meta"][repo]
        since = merge_queue.halt_since(reason)
        if since is None and meta:
            row = next((r for r in rows if int(r["id"]) == int(meta["row"])), None)
            since = merge_queue.halt_since((row or {}).get("updated"))
        if since is None or (now - since).total_seconds() < HALT_ALERT_AFTER_S:
            continue
        got = merge_queue.halt_alert(repo, meta, merge_rows.halt_fixing(facts, repo),
                                     since=since.isoformat(timespec="seconds"))
        if got is None:
            continue
        dedup, title, body = got
        emit({"id": meta["row"], "issue_id": meta["issue"], "branch": meta["branch"], "repo": repo}, title, body, dedup=dedup,
             sent_only=True, about="", gist=f"{merge_queue._repo_label(repo)} 머지 큐가 섰는데 고치는 수리가 없다")
        sent.append(dedup)
    return {"sent": sent}


# 워커 진입점이 미리 싣는 지연 import 모듈(이슈 #1538) — 도는 워커가 함수 안에서 처음 import 하면 다른 저장소
# 워커의 배포가 그새 덮은 **새 판** 파일을 실을 수 있다(옛 판 워커 안에 섞인 버전). 진입 때 다 실어 두면 그 창이
# 배포 검사(`deploy_running`) 직후로 좁혀진다. 모두 이 모듈을 import 하거나 모르는 쪽이라 순환은 없다(이 모듈은 이미
# 다 실린 뒤다). 하나가 실패해도 워커는 돈다 — 그 모듈은 쓰는 자리에서 옛 방식대로 import 된다.
_PRELOAD = ("batch", "coord", "defaults", "issues", "repos", "merge_queue")
# 플러그인 자리도 같은 창을 탄다(이슈 #2378) — 발송처(`notify`)·프롬프트 조각(`prompt_pieces`)은 처음 쓸 때 플러그인
# `plugin.py` 를 디스크에서 읽어 이미 실린 `plugin_registry.Reg` 에 넣는다. 워커가 **제 손으로** 배포한 뒤 그 첫 발송이
# 오면 새 플러그인이 옛 `Reg` 를 만나 등록이 깨진다(2026-12-04 20:19 「머지 훅 실패」 알림이 「등록 안 된 발송처」 사유로
# 못 나갔다). 그래서 진입 때 함께 싣는다.
_PRELOAD_PLUGINS = (("notify", "preload_sinks"), ("prompt_pieces", "preload"))


def _preload():
    for name in _PRELOAD:
        try:
            importlib.import_module(name)
        except Exception as e:  # noqa: BLE001 — 미리 싣기 실패로 워커를 세우지 않는다
            print(f"[merge_worker] 미리 싣기 실패({name}): {e.__class__.__name__}: {e}", file=sys.stderr, flush=True)
    for name, fn in _PRELOAD_PLUGINS:
        try:
            getattr(importlib.import_module(name), fn)()
        except Exception as e:  # noqa: BLE001
            print(f"[merge_worker] 플러그인 미리 싣기 실패({name}.{fn}): {e.__class__.__name__}: {e}",
                  file=sys.stderr, flush=True)


def _repo_arg(argv):
    """`--repo <키>` → (있나, 키 또는 None). 값이 없으면 (True, "")."""
    if "--repo" not in argv:
        return False, None
    i = argv.index("--repo")
    return True, (argv[i + 1] if i + 1 < len(argv) else "")


def _known_repo(repo):
    """CLI 가 받을 저장소인가 — 등록 표에 있거나, 줄에 그 저장소 일이 남아 있다(등록에서 지운 키의 남은 행은
    워커가 집어 「모르는 저장소」로 내려야 한다 — 거절하면 그 행이 소리 없이 approved 로 남는다)."""
    if repo in config.MERGE_REPOS or config.merge_repo(repo) is not None:
        return True
    try:
        conn = tracker.connect()
        try:
            return repo in tracker.merge_req_lanes(conn)
        finally:
            conn.close()
    except sqlite3.Error:
        return False


TICK_DEFERRED = "미뤘다 — 앞 저장소의 그 자리 drain 이 행을 집어 다음 tick 에 한다"


def _hold_here(conn):
    """배포를 막아 둔 머지가 있고 그 저장소의 집이 이 PC 인가 — 워커를 띄워 풀렸는지 본다. 집이 다른 PC 면 띄워도 볼 것이 없다."""
    try:
        return deployhold.any_held(conn) and mergehome.where(mainfix.REPO_KEY) is None
    except farside.Trouble:
        return False


def _took_rows(res):
    """drain 결과가 행을 하나라도 집었나(머지·실패·보류) — 그 자리 drain 의 벽시계를 쓴 패스인가."""
    return isinstance(res, dict) and any(res.get(k) for k in ("merged", "failed", "held"))


def _tick_lanes(lanes):
    """`--tick` 의 저장소마다 — 그 저장소 워커를 띄우고(`merge_queue.spawn_worker(repo)`), 못 띄운 저장소는 그 자리에서
    `drain(repo=…)` 을 돈다(옛 동작) → `{저장소: "띄움" | drain 결과 | TICK_DEFERRED}`.

    **그 자리 drain 은 한 패스까지다**: 모두 이 `--tick` 프로세스 안에서 차례로 돌고, 저장소마다 `drain` 이 벽시계
    (`DRAIN_WALL_SEC`)를 새로 잰다 — 둘이 각자 한도를 쓰면 합이 유닛의 `TimeoutStartSec`(90분)을 넘어 유닛째
    끊긴다. 그래서 한 저장소가 행을 집었으면 남은 저장소는 다음 tick 으로 미룬다. 띄우기는 모든 저장소에 먼저 한다."""
    try:
        import merge_queue  # 지연 — merge_queue 가 이 모듈을 import 한다(진입점이 `_preload` 로 이미 실었다)
        spawn = merge_queue.spawn_worker
    except Exception:  # noqa: BLE001 — 못 실으면 전부 그 자리에서 돈다
        spawn = None
    out, inline = {}, []
    for key in lanes:
        try:
            ok = bool(spawn(key)) if spawn is not None else False
        except Exception:  # noqa: BLE001 — 발사 사고는 그 자리 drain 으로 메운다
            ok = False
        if ok:
            out[key] = "띄움"
        else:
            inline.append(key)
    ran = False
    for key in inline:
        if ran:
            out[key] = TICK_DEFERRED
            continue
        out[key] = drain(repo=key)
        ran = _took_rows(out[key])
    return out


def main(argv):
    """CLI 진입점 — 등록 API 가 `--drain --repo <저장소>` 로 즉시 발사하고(`merge_queue.
    spawn_worker`), 안전망 timer 가 `--tick` 으로 주기 호출한다(발사가 죽었거나
    실패한 경우 회수). `--drain` 에 `--repo` 가 없으면 옛 꼴·손 실행이다(일이 있는 저장소마다 차례로 — `drain`).

    **배포 중이면 아무것도 안 한다**(이슈 #1538) — DB 를 열기 전에 배포 락을 `LOCK_SH | LOCK_NB` 로 잡아 보고 곧
    놓는다(`deploy_running`). 머리말은 `_deploy_after_drain`. 그 뒤 지연 import 모듈을 미리 싣는다(`_preload`).

    `--tick` 은 **저장소마다 워커를 띄운다**(이슈 #1538) — 일이 있는 저장소(`tracker.merge_req_lanes`)마다
    `spawn_worker(repo)` 이고, 못 띄우면 그 자리에서 `drain(repo=…)` 이다(한 저장소가 행을 집었으면 나머지는 다음
    tick — `_tick_lanes`). 예전엔 여기서 락 밖 회수
    (`reap_stale_running`)를 먼저 치고 drain 을 그 자리에서 돌았다 — 회수는 이제 저장소 락을 쥔 `drain` 안에서만
    한다(락 밖 회수는 다른 저장소의 30분 넘은 게이트를 「죽은 워커」로 거둔다).

    `--tick` 의 단계들은 서로 독립이어야 한다(독립 리뷰 round 1 Important) —
    이 세이프티 넷은 무인·영구 반복이라, 한 단계가 죽으면 나머지도 조용히
    안 도는 쪽이 훨씬 위험하다. DB 조회(`merge_req_lanes`)
    가 `sqlite3.Error`(동시 `drain` 과의 lock 경합은 이 모듈 상단 docstring 이
    이미 실측을 적어 뒀다 — 드문 일이 아니다)를 던져도, `prune` 은 DB 에
    기대지 않으므로 그 실패와 무관하게 돌아야 한다. 코드 순서 때문에
    건너뛰는 게 아니라 각 단계가 독립적으로 시도되고, 무엇을 했고 무엇을
    건너뛰었는지 반환 dict 로 남긴다 — 죽었는데 조용한 게 세이프티 넷에서
    가장 나쁜 실패 모드다."""
    global _ENTRY_STAMP
    _ENTRY_STAMP = (LOCK_DIR, deploy_stamp())          # 맨 먼저 — 견줄 기준은 진입 시점이다(`_pass_stamp`)
    tick, drain_cli, owed = "--tick" in argv, "--drain" in argv, "--owed" in argv
    has_repo, repo = _repo_arg(argv)
    if not (tick or drain_cli or owed) or (has_repo and not valid_repo_key(repo)):
        print("usage: merge_worker.py --drain [--repo <저장소>] | --tick | --owed")
        return 2
    if owed:
        owner.require("merge_worker --owed")
    if tick:
        # 5분 점검은 관제소 PC 만 돈다. `--drain` 은 막지 않는다 — 작업자 PC 가 DB 문으로 머지를 돌린다(이슈 #20676).
        owner.require("merge_worker --tick")
    if said := hold.why():
        print({"merged": 0, "skipped": f"관제소가 멈춰 있다({said}) — 풀리면 다음 tick 이 집는다"})
        return 0
    if (busy := deploy_running()) is not False:
        print({"merged": 0, "skipped": ("배포 중" if busy else "배포 중인지 모른다") + " — 다음 tick·발사가 집는다"})
        return 0
    if has_repo and not _known_repo(repo):
        print(f"모르는 저장소다: {repo}\nusage: merge_worker.py --drain [--repo <저장소>] | --tick")
        return 2
    _preload()
    if owed:
        print(mergehome.pay(deploy=True))
        return 0
    if tick:
        result = {}
        try:
            conn = tracker.connect()
            try:
                # 대기 요청이 없어도 죽은 워커의 `merge_local` 은 재야 한다(팀 콘솔 P2) — 그 행의 저장소도 줄이다.
                lanes = tracker.merge_req_lanes(conn)
                if late := unpushed_lanes(conn):
                    lanes = sorted({*lanes, *late})
                if _hold_here(conn):
                    lanes = sorted({*lanes, mainfix.REPO_KEY})
            finally:
                conn.close()
        except sqlite3.Error as e:
            result["db_error"] = str(e)
            result["skipped"] = "DB 조회 실패 — 워커를 띄우지 않음"
        else:
            if lanes:
                result["lanes"] = _tick_lanes(lanes)
            else:
                result.update({"merged": 0, "skipped": "대기 없음"})
        try:
            result["pruned"] = worktree_archive.prune()
        except OSError as e:
            # 아카이브 정리 실패로 머지 처리 결과까지 지우지 않는다 — 다음
            # tick 이 다시 시도한다. 무엇이 실패했는지는 보고에 남긴다.
            result["prune_error"] = str(e)
        # 잔존 워크트리 재시도(이슈 #280) — 위 단계들과 독립이다. DB 조회가
        # 실패하면 이 단계만 접고 보고에 남긴다(drain 의 결과는 이미 위에 있다).
        try:
            conn = tracker.connect()
            try:
                result["leftovers"] = sweep_leftover_worktrees(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 위 단계 보고까지 잃는다
            result["leftover_error"] = f"{e.__class__.__name__}: {e}"
        # 지워진 워크트리의 고아 프로세스(이슈 #1635) — 위 단계들과 독립이다. DB 를 안 쓴다.
        try:
            result["stray_procs"] = sweep_stray_procs()
        except Exception as e:  # noqa: BLE001 — 새면 위 단계 보고까지 잃는다
            result["stray_proc_error"] = f"{e.__class__.__name__}: {e}"
        # 작업자가 집인 저장소의 뒷일 가운데 못 찔러 남은 것(이슈 #20676) — 위 단계들과 독립이다.
        try:
            if mergehome._others():
                result["owed"] = mergehome.pay()
        except Exception as e:  # noqa: BLE001 — 새면 위 단계 보고까지 잃는다
            result["owed_error"] = f"{e.__class__.__name__}: {e}"
        # 보류된 수리 재집기(이슈 #959) — 위 단계들과 독립이다.
        try:
            conn = tracker.connect()
            try:
                result["held_repairs"] = sweep_held_repairs(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 위 단계 보고까지 잃는다
            result["held_repair_error"] = f"{e.__class__.__name__}: {e}"
        # 여러 번 진 요청의 카드와 답, 다시 줄 세우기, 아무도 안 맡은 실패(이슈 #20837) — 위 단계들과 독립이다. 아래 알림보다 먼저여야
        # 한 실패에 카드와 알림이 함께 안 간다.
        try:
            conn = tracker.connect()
            try:
                result["red_follow"] = redfollow.sweep(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 위 단계 보고까지 잃는다
            result["red_follow_error"] = f"{e.__class__.__name__}: {e}"
        # 정지했는데 아무도 안 고치는 줄 알림(이슈 #20252) — 위 단계들과 독립이다. 한 정지에 한 통(dedup).
        try:
            conn = tracker.connect()
            try:
                result["unrepaired_halts"] = notify_unrepaired_halts(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 위 단계 보고까지 잃는다
            result["unrepaired_halt_error"] = f"{e.__class__.__name__}: {e}"
        # 산 세션에 못 전한 머지 깨우기 다시 밀기(이슈 #20031) — 위 단계들과 독립이다.
        try:
            import batch  # 지연 import — `_resume_waiters` 와 같은 이유
            conn = tracker.connect()
            try:
                result["missed_wakes"] = batch.retry_missed_wakes(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 아래 단계 보고까지 잃는다
            result["missed_wake_error"] = f"{e.__class__.__name__}: {e}"
        # 조건 대상이 끝난 기다림 깨우기(이슈 #20348) — 위 단계들과 독립이다. 착지·닫기를 따로 걸지 않고 5분마다 한 자리에서 훑는다.
        try:
            import batch  # 지연 import — `_resume_waiters` 와 같은 이유
            conn = tracker.connect()
            try:
                result["cond_wakes"] = batch.wake_cond_met(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 아래 단계 보고까지 잃는다
            result["cond_wake_error"] = f"{e.__class__.__name__}: {e}"
        # 「X 머지 뒤 깨운다」가 X 실패로 끝났다는 알림(이슈 #20348) — 위 단계들과 독립이다.
        try:
            import batch  # 지연 import — `_resume_waiters` 와 같은 이유
            conn = tracker.connect()
            try:
                result["merge_wait_fail"] = batch.notice_failed_merge_waits(conn)
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 새면 아래 단계 보고까지 잃는다
            result["merge_wait_fail_error"] = f"{e.__class__.__name__}: {e}"
        # 여러 이슈의 요청을 흔든 시험의 이슈 맡기기(이슈 #20837) — 위 단계들과 독립이다. 마지막 단계다.
        try:
            conn = tracker.connect()
            try:
                result["flaky_handed"] = flakyfix.hand_over(conn, _flaky_since())
            finally:
                conn.close()
        except Exception as e:  # noqa: BLE001 — 마지막 단계다. 새면 위 단계 보고까지 잃는다
            result["flaky_handed_error"] = f"{e.__class__.__name__}: {e}"
        print(result)
        return 0
    print(drain(repo=repo))
    return 0


# 처리기는 기록 몫을 제 안에서 부른다 — 일 표의 기록 몫은 비운다(preflight F14, 두 번 돌지 않게).
work.register("merge_local", _merge_local, record=None)


if __name__ == "__main__":
    # `python merge_worker.py` 로 뜬 이 파일은 `__main__` 이고, `merge_queue` 등이 import 하면 `merge_worker` 로 한 벌 더 실린다. 일 표엔 나중에
    # 실린 쪽의 처리기가 남아, 여기 `main` 을 그대로 부르면 `drain` 이 건 자리(`_SEAT`)를 게이트가 못 본다. 도는 것을 한 벌로 모은다.
    import merge_worker
    sys.exit(merge_worker.main(sys.argv[1:]))
