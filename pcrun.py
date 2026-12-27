"""무거운 실행 보내기(`pcrun`, 이슈 #20228 판 3) — 고르기·타워 자리·실행 고리·출력 줄.

머지 게이트의 전체 시험, `bin/main-check`, 세션의 `bin/claude-test` 가 `bin/pc-run` 을 거쳐 부른다. 콘솔에는 API(`list`·
`run-begin`·`run-update`)로만 닿고 DB 를 열지 않는다. 바깥과 닿는 셋은 주입이다 — `api(action, form) -> dict`(못 닿으면
`ApiDown`), `ssh(target, words, input=None, raw=False, timeout=None)`(`pcs.Reply`, `raw` 면 `(rc, bytes, err)` —
`timeout` 은 캡처 묶음 `results` 에만 싣는다),
`local(argv, cwd, env, *, low_prio) -> rc`(출력은 부른 쪽 표준 출력으로 흘린다, 우선순위 낮춤 접두는 `local` 몫. 출력 사본을 남길 때만
`sink` 를 더 주고, 그러면 표준 출력의 바이트를 그 함수에 넘긴다 — 끝이 잘렸으면 마지막에 None).

고르기는 도는 실행이 없는 PC 가 맨 먼저(이슈 #2596), 다음이 안 바쁜 PC(콘솔이 실은 `crowded`), 그다음 등록부 차례(rank)다(이슈 #20545). 머지 게이트가 곧 PC 를 쓸 때(`merge_soon`)
타워에서도 도는 종류는 다른 PC 한 대를 비워 둔 채로만 간다(`reserved`, 결정 20545.4). 이미 PC 에서 돌던 것은 메모리로 거절된 머지가 그 PC 를 기다리면(원장 `queued` + `pc`)
`cancel` 하고 타워에서 처음부터 다시 돈다 — 머지는 `YIELD_WAIT_S` 까지만 기다린다(결정 20545.2). 배치는 타워에서 머지 게이트의
전체 시험이 도는 동안(`gate_mark`) 타워 자리를 잡지 않는다. 자리 셈은 PC 쪽 `pcagent.admit` 과 같다(머지 몫 하나는 늘 비워 둔다). 타워(`ssh = local`)는
원격 유닛이 아니라 자리 잠금 파일(`config.PCRUN_SLOT_DIR` 의 `M` 하나 + `1`~`slots-1`)을 잡고 이 머신에서 돈다. 타워에서 도는 옛 자리와
부른 자리는 `heavy.lock` 도 함께 쥔다 — 한 줄의 실행(`heavy_slot`, 이슈 #20701)은 그것을 혼자 쥔다. 원격은
`sync` 맞추기 → 씨앗 묻기(`seed-has`) → 스냅숏 push → `submit` → `poll`·`log` 고리이고, 받는 저장소의 ref 가 이 머신에
있는 커밋을 하나도 안 가리키는 PC 는 push 하지 않고 뺀다(저장소 전체를 보내다 push 시한을 넘긴다 — 사람이
`bin/pc seed <PC>` 로 한 번 심는다). 거절·닿지 않음·`lost` 면
원장 `note` 에 `<PC> <까닭>` 을 잇고 다음 후보로 간다. 기다리는 동안 30초(`BOARD_S`)마다 등록부를 다시 읽어 그 PC 가 사람·조건으로 빠졌으면(`TAKEN_OUT`)
`cancel` 하고 다른 PC 로 다시 보낸다 — 과부하(`busy`)는 취소하지 않는다. 타워를 못 쓰는 종류의 배치는 받는 PC 에 자리만 없으면 콘솔이 실은
`batch_wait` 초까지 기다리고(`wait_room`, 이슈 #20631), 타워도 쓰는 종류의 배치는 타워가 과부하일 때 그렇게 기다리되 `GATE_WAIT_S` 까지다(이슈 #20687). 나중에 온 머지 아닌 실행은 그 PC 로 가지 않는다. 기다리는 행은 원장의 `queued` + `pc` 다. 앞 시도가 출력을 흘렸으면 다음 시도 앞에
`RESEND_LINE` 한 줄을 찍고, 머지 워커는 마지막 그 줄 뒤만 판정한다(`last_attempt` — 로그는 전부 남는다).

이 모듈이 스스로 찍는 줄은 모두 `plain` 을 거쳐 게이트 마크(`X : 실행됨` 꼴)를 만들지 않는다. 원격 실행의 출력은 받은
바이트 그대로 흘린다(종류 명령의 마크는 살아야 한다). 기반 실패의 끝 줄은 `infra_line` 이고 rc 는 `INFRA_RC`(69)다.

등록부 답의 `line` 이 참이면(설정 `line.on`, 이슈 #20701) 위의 고르기와 기다림 대신 관제소 한 줄에 선다(`line_loop`). 차례는 콘솔의
`run-turn` 이 주고, 불린 PC 에서만 돈다 — 타워는 `heavy.lock` 을 혼자 쥐고(`heavy_slot`), 다른 PC 는 submit 의 `line` 으로 한 번 더 막는다.
어느 쪽으로 도나는 실행이 시작할 때 한 번 정한다.

`--ref-late <브랜치> --pin <파일>` 은 차례를 받은 자리에서 돌기 바로 앞에 잴 커밋을 정해 그 파일에 적는다(`pin_commit`) — 줄에 따로 선 두 몫이
같은 파일을 주면 먼저 불린 쪽의 커밋을 함께 잰다. 종류에 `here_cmd` 가 있으면 커밋을 정해 부른 실행(`--ref`·`--ref-late`)이 줄의 차례를 받아
이 머신에서도 돈다(커밋은 환경 `WATCHDOG_PCRUN_REF`). `--ref-late` 와 `--only-here` 는 줄에서만 뜻이 있어, 줄이 꺼졌으면 돌지 않고 `INFRA_RC` 다.

줄에서 세션이 작업본을 재는 실행은 열쇠(`join_key`)를 지닌다. 코드를 읽기 바로 앞에 콘솔에 알리면(`fix_source`, `run-fix`) 콘솔이 그때 줄에서 기다리던
같은 열쇠의 호출들을 이 실행에 맨다. 매인 호출은 돌지 않고, 이 실행이 `done` 이 되면 그 출력 사본(`_Copy`)과 rc 를 받아 끝난다(`take_result`).
못 받으면 제 온 때의 차례로 돈다.

원장 호출은 실패해도 실행을 막지 않는다(한 줄 경고). 상태 없는 `run-update` 는 살아 있다는 표지(beat)뿐이라 끝난 행을
되살리지 못하고, 끝 상태(`done`·`failed`·`cancelled`)는 beat 고리·스레드를 멈춘 뒤에만 보낸다.
"""
import base64
import contextlib
import dataclasses
import fcntl
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import zlib

import config
import heavyline
import owner
import pcagent
import pcs
import pcsnap
import repos
import sitecfg
import wdhome

INFRA_RC = 69
BACK_RC = 75                 # 불린 자리에서 못 돌아 원장 행을 줄로 되돌렸다(이슈 #20701)
TICKET_ENV = "WATCHDOG_LINE_TICKET"     # `<pc_run id>:<PC 이름>` — 머지 워커·배치가 받아 둔 자리를 이 실행에 넘긴다(빈 이름은 이 머신)
STEP_ENV = "WATCHDOG_LINE_STEP"         # 발행 회차 표지
JOB_ENV = "WATCHDOG_LINE_JOB"           # 배치 작업 번호
REF_ENV = "WATCHDOG_PCRUN_REF"          # 이 머신에서 도는 `here_cmd` 가 잴 커밋(40자)
LINE_OFF = "한 줄이 꺼져 있다"            # 줄에서만 되는 실행을 돌리지 않은 까닭 — 부른 쪽(EdgeSquare batchproxy)이 이 글로 옛 길을 고른다
TICKET_WAIT_S = 60           # 차례표를 든 실행이 등록부를 못 읽을 때 다시 읽는 한도
TICKET_RETRY_S = 5           # 그 사이 쉼 — 줄로 되돌리는 알림을 다시 보낼 때도
BACK_TRIES = 3               # 줄로 되돌리는 알림이 못 갔을 때 다시 보내는 수
POLL_S = 10                  # 원격 실행 poll·log 간격
BOARD_S = 30                 # 등록부 다시 읽기·beat 간격 — `pcs.RUN_STALE_S`(120) 보다 짧아야 한다
SESSION_WAIT_S = 60          # 세션이 빈 자리를 기다리는 한도 — 넘으면 「여기서 돈다」
CONN_RETRY_S = 180           # poll 이 이보다 오래 안 닿으면 그 PC 를 버리고 다음으로
DRAIN_TRIES = 3              # 끝난 뒤 출력 끝을 받는 시도 수 — 다 실패하면 머지는 인프라(69), 그 밖은 경고 한 줄
DRAIN_GAP_S = 2              # 그 시도 사이 쉼
RESULTS_TIMEOUT_S = 300      # 캡처 묶음(`results`) 한 번 받는 ssh 시한 — 시도 수·쉼은 `DRAIN_TRIES`·`DRAIN_GAP_S`
YIELD_WAIT_S = 90            # 메모리로 거절된 머지가 전체 시험이 비켜 주기를 기다리는 한도 — 알아채기 `BOARD_S` + 유닛 멈춤 30초를 담는다
TIGHT_RETRY_S = 120          # 자리를 기다리는 배치가 거절한 PC(메모리·자리)에 다시 보내 보기까지 — 그 PC 의 도는 실행이 바뀌면 바로 보낸다
PASSING = {"unseen", "busy"}      # 기다리던 PC 가 잠깐 안 받는 까닭 — 콘솔이 막 다시 떠 아직 안 쟀거나, 지금 도는 시험이 과부하를 냈다
DOWN_GRACE_S = 120           # 기다리던 PC 가 이만큼 이어서 안 닿아야 접는다 — 붐비는 PC 는 재기 한 번쯤 ssh 시한을 넘긴다
GATE_WAIT_S = 1200           # 타워에서도 도는 배치가 기다리는 한도(따로 센다) — 과부하인 타워를 두고 PC 자리를(`wait_room`, 마감 밖), 타워 게이트 전체 시험이 끝나기를(마감 안)
RUN_SHARE_S = 1600           # 그 기다림이 남은 마감에서 남겨 두는 전체 시험 한 벌 몫 — 12-18 타워에서 가장 길었던 것이 1592초다
TAKEN_OUT = pcs.TAKEN_OUT
KEPT = "머지 게이트 몫으로 비워 둔다"
TOWER_DEFAULT_SLOTS = 2      # 콘솔에 못 닿아 등록부가 없을 때 타워 자리 수
LINE_BLIND_S = 600            # 줄에 선 채 콘솔에 이만큼 이어서 못 닿으면 차례 없이 타워의 잠금만 쥐고 돈다(설계 4.4). 설정이 아니다
LINE_LOCK_S = 30              # 타워로 불린 실행이 `heavy.lock` 을 기다리는 한도 — 넘으면 줄 밖에서 시작한 시험이 남은 것이라 줄로 돌아간다
LINE_KEEP_S = 60              # 부른 한도(`heavyline.CALL_S`)가 이만큼 남도록 보낼 채비가 안 끝나면 원장을 `running` 으로 적어 부름을 지킨다
COPY_DAYS = 3                 # 매인 호출에게 넘긴 출력 사본을 두는 날 — 새 사본을 만들 때 넘은 것을 지운다
NO_PC = "받는 PC 가 없다"      # `heavyline.place` 가 갈 곳이 하나도 없을 때 말하는 까닭
DEADLINE_DEFAULT_S = 7200    # 마감이 없는 실행이 PC 에 싣는 `deadline_s`
REF_RE = re.compile(r"[0-9a-f]{7,40}")      # `--ref` 꼴 — 줄인 sha 도 받는다(전체 일치로 본다)
BRANCH_RE = re.compile(r"refs/heads/[^\s~^:?*\[\\]+")      # `--ref-late` 꼴 — 불릴 때마다 다시 읽을 브랜치의 전체 이름
DEADLINE_MIN_S = 60          # PC 가 받는 `deadline_s` 하한 — 남은 마감이 이보다 짧으면 마감에 닿은 것으로 본다
DEADLINE_MAX_S = 14400       # PC 가 받는 `deadline_s` 상한
_NOTE_MAX = 200              # 원장 note 한 조각 — API 는 한 번에 300자까지 받는다
_LABEL_MAX = 200
_TICKET_RE = re.compile(r"([0-9]+):((?:[a-z0-9][a-z0-9-]{0,23})?)")      # 이름 꼴은 등록 PC 이름과 같다. 빈 이름은 등록부에 없는 이 머신이다


class ApiDown(Exception):
    """콘솔 API 에 못 닿음·토큰 없음·HTTP 오류."""


class NoName(Exception):
    """콘솔이 이 작업자 PC 의 이름을 몰라 거절했다(`pcs.NO_NAME`, 이슈 #20676). `ApiDown` 이 아니다 — 못 닿은 것처럼 여기서 돌리면 원장 없이
    돈다."""


class _Deadline(Exception):
    """마감에 닿았거나 타워 자리를 끝내 못 잡았다 — `run` 이 원장 `failed` 와 인프라 끝 줄로 접는다(글이 비면 마감)."""


class _NoCommit(Exception):
    """잴 커밋을 못 정했다(`--pin` 파일의 글이 커밋이 아니거나 못 적는다) — `_Deadline` 처럼 원장 `failed` 와 인프라 끝 줄로 접는다."""


class _LineOff(Exception):
    """기다리는 사이 줄이 꺼졌다(설정 `line.on`) — 아직 안 도는 실행은 옛 방식으로 간다."""


class _NoLine(Exception):
    """이 실행은 줄에 설 수 없다 — 등록 안 된 저장소라 원장 행이 없다. 기다려도 차례가 오지 않는다."""


class HeavyBusy(Exception):
    """`heavy.lock` 을 줄의 실행이 혼자 쥐고 있다 — 머지 게이트의 전체 시험은 지금 못 돈다."""


def ticket(env):
    """환경의 차례표 → `(원장 행 id, PC 이름)`. 없거나 꼴이 틀리면 None(보통 실행이 된다)."""
    m = _TICKET_RE.fullmatch(env.get(TICKET_ENV) or "")
    return (int(m.group(1)), m.group(2)) if m else None


@dataclasses.dataclass
class Opts:
    kind: str
    priority: str = "session"
    deadline: int | None = None          # 초 — None 이면 부른 쪽 마감이 없다
    pick: str = ""                       # 먼저 써 볼 PC 이름(안 받으면 무시)
    label: str = ""
    extra: list = dataclasses.field(default_factory=list)      # 종류 명령 뒤에 붙일 인자
    out: str = ""                        # 캡처 자리 — 캡처를 돌려주는 종류(`results`)에만, 그 종류에는 반드시
    ref: str = ""                        # 보낼 커밋(`--ref`) — 주면 작업본 스냅숏 대신 그 커밋을 PC 에만 보낸다(줄에서는 `here_cmd` 가 있는 종류면 이 머신에서도 돈다)
    ref_late: str = ""                   # 불린 때의 커밋을 잴 브랜치(`--ref-late`, 전체 이름) — `pin` 과 함께만, `ref` 와는 못 쓴다
    pin: str = ""                        # 그 커밋을 적는 파일(`--pin`) — 이미 있으면 그 글의 커밋을 잰다
    only_here: bool = False              # 줄에서 이 머신의 차례만 받는다(`--only-here`) — `here_cmd` 가 있는 종류에만


# ── 줄 ───────────────────────────────────────────────────────────────────────

def plain(text):
    """클라이언트가 지은 줄 — `" : "` 를 `" - "` 로 바꿔 게이트 마크(`X : 실행됨`·`판정 : 초록`)를 못 만든다."""
    return str(text).replace(" : ", " - ")


def infra_line(reason):
    """기반 실패 끝 줄 — 머지 워커가 이 머리로 「빨강이 아니다」를 가른다."""
    return plain(f"PC-RUN 인프라 실패 — {reason}. 빨강이 아니다. (exit {INFRA_RC})")


# 다시 보낼 때 앞 시도가 출력을 흘렸으면 찍는 줄 — 머지 워커는 마지막 이 줄 뒤만 판정한다(`last_attempt`). `plain` 을
# 거쳐도 그대로인 글이라 게이트 마크를 못 만든다.
RESEND_LINE = plain("PC-RUN 다시 보낸다 — 이 줄 위는 앞 시도의 출력이라 판정에 넣지 않는다")


def last_attempt(text):
    """pc-run 출력에서 마지막 시도의 몫 — 줄 하나가 통째로 `RESEND_LINE` 인 마지막 줄 뒤, 없으면 전부."""
    lines = (text or "").splitlines(keepends=True)
    cut = max((i for i, ln in enumerate(lines) if ln.rstrip("\r\n") == RESEND_LINE), default=None)
    return text if cut is None else "".join(lines[cut + 1:])


# ── 고르기 ───────────────────────────────────────────────────────────────────

def free_for(pc, priority, runs):
    """그 PC 에 지금 `priority` 실행이 들어갈 자리 수 — `pcagent.admit` 과 같은 셈(`state == "running"` 행만 센다)."""
    mine = [r for r in runs if r.get("pc") == pc["name"] and r.get("state") == "running"]
    slots = int(pc.get("slots") or 0)
    if priority == "merge":
        return 1 if not any(r.get("caller") == "merge" for r in mine) and len(mine) < slots else 0
    return max(0, slots - 1 - sum(1 for r in mine if r.get("caller") != "merge"))


def seatless(pc):
    """실행 자리가 0 인 PC 인가 — 영영 안 비어 기다리지 않는다. 자리 칸이 없는 행은 모르는 것이라 아니다."""
    return pc.get("slots") == 0


def reserved(board, runs, skip=()):
    """머지 게이트가 곧 올 때 머지 아닌 실행을 안 보낼 다른 PC 이름들(결정 20545.4) — 게이트가 도는(또는 기다리는) PC 와, 보내면 빈 PC 가
    하나도 안 남는 PC 다. 게이트는 저장소마다 한 번에 하나라 한 대만 비우면 된다. 이 실행을 거절한 PC(`skip`)는 빈 PC 로 안 센다."""
    far = [p for p in board if p.get("ssh") != "local"]
    gate = {r.get("pc") for r in runs if r.get("caller") == "merge"}
    used = {r.get("pc") for r in runs if r.get("caller") != "merge" and r.get("state") == "running"}
    free = {p["name"] for p in far if p.get("takes")} - used - set(skip)
    return {p["name"] for p in far if p["name"] in gate or not free - {p["name"]}}


def candidates(board, runs, priority, *, pick="", skip=(), tower=True, merge_soon=False, lid=None):
    """받고(`takes`) `skip` 밖이고 빈 자리가 있는 PC 를 도는 실행이 없는 것 먼저, 다음 안 바쁜 것, 같으면 등록부 차례대로(이슈 #20545). `pick` 이
    그 안에 있으면 맨 앞(없으면 무시). 도는 실행을 먼저 보는 까닭은 5분 부하가 막 끝난 게이트의 여운과 도는 시험을 못 가리기 때문이다 — 빈 PC 를
    두고 시험이 도는 PC 로 간 게이트가 시한을 넘겼다(12-21 머지 3108). 세션과 배치도 같다: 어느 쪽이 나중에 가든 둘이 함께 느려진다(결정 2596.1).
    타워는 pc-run 밖의 일로도 바쁘니 실행 행이 없어도 바쁘면 도는 것으로 친다.
    `tower` 가 거짓(종류 선언 `tower = false`)이면 타워 자리(`ssh == "local"`)는 후보가 아니다.
    `merge_soon` 이면 머지 아닌 실행이고 타워도 쓰는 종류일 때 머지 몫 PC(`reserved`)는 후보가 아니고, 남은 다른 PC 는 차례가 뒤인 것부터다 —
    앞 차례 PC 를 머지에 남긴다. 머지 아닌 실행은 먼저 온(원장 id 가 `lid` 보다 작은, `lid` 가 없으면 모든) 배치가 자리를 기다리는 PC 로 가지
    않는다 — 짧은 세션 시험이 빈 자리를 번갈아 채우면 배치가 끝내 못 들어간다(이슈 #20631)."""
    first = () if priority == "merge" else {r.get("pc") for r in runs if r.get("caller") == "batch" and r.get("state") == "queued"
                                            and (lid is None or (r.get("id") or 0) < lid)}
    soon = merge_soon and priority != "merge"
    keep = reserved(board, runs, skip) if soon and tower else ()
    ok = [p for p in board if p.get("takes") and p.get("name") not in skip and p.get("name") not in first
          and free_for(p, priority, runs) > 0
          and (tower if p.get("ssh") == "local" else p.get("name") not in keep)]
    used = {r.get("pc") for r in runs if r.get("state") == "running"}
    ok.sort(key=lambda p: (p.get("name") in used or p.get("ssh") == "local" and bool(p.get("crowded")), bool(p.get("crowded")), soon and p.get("ssh") != "local",
                           (p.get("rank") or 0) * (-1 if soon else 1)))
    if pick:
        ok.sort(key=lambda p: p.get("name") != pick)
    return ok


def resolve_env(env, table, name=""):
    """종류 `env` 를 그 PC 의 값으로 푼다 → `(환경, 빠진 이름들)`. `site:<이름>` 은 사이트 설정 `[pcrun.env.<PC 이름>]` 이 먼저이고
    없으면 `[pcrun.env]` 다(이슈 #20547 — PC 마다 JDK 자리가 다르다). 없거나 줄바꿈이 들었거나 PC 표가 빈 글로 비운 이름이 빠진
    것이다 — 빈 글은 「이 PC 에는 없다」는 뜻이라 그 이름을 쓰는 종류가 그 PC 로 안 간다. `sync:` 는 PC 가 푼다."""
    table = table if isinstance(table, dict) else {}
    own = table.get(name) if name else None
    own = own if isinstance(own, dict) else {}
    got, missing = {}, []
    for key, val in env.items():
        kind, _, ref = val.partition(":")
        if kind == "site":
            v = own.get(ref, table.get(ref))
            if not isinstance(v, str) or "\n" in v or "\r" in v or ref in own and not v:
                missing.append(ref)
                continue
            val = v
        got[key] = val
    return got, missing


def remote_blocker(spec, repo, site):
    """그 종류가 다른 PC 로 아예 못 가는 까닭 — 갈 수 있으면 빈 글. PC 마다 갈리는 것은 `line_flags` 가 본다."""
    if os.path.exists(config.PCRUN_OFF):
        return "원격을 꺼 뒀다(pcrun-off 표지)"
    if not repo:
        return "등록 안 된 저장소다"
    sync = site("pcrun.sync", {}) or {}
    missing = [n for n in spec["sync"] if not isinstance(sync, dict) or not isinstance(sync.get(n), str)]
    if missing:
        return "사이트 설정 [pcrun.sync] 에 없다: " + ", ".join(missing)
    table = site("pcrun.env", {}) or {}
    _env, missing = resolve_env(spec["env"], table)
    if isinstance(table, dict):              # 어느 PC 표라도 대면 그 PC 에는 갈 수 있다 — PC 마다는 `remote` 가 가른다
        missing = [n for n in missing if not any(isinstance(v, dict) and v.get(n) for v in table.values())]
    if missing:
        return "사이트 설정 [pcrun.env] 에 없다: " + ", ".join(missing)
    return ""


def line_flags(spec, board, repo, site, *, tower, blocked=None):
    """한 줄에서 그 종류가 갈 수 있는 곳 → `run-turn` 에 싣는 `{"tower", "remote", "skip"}`(이슈 #20701). 줄을 모르는 옛 판의 PC 와 쓸 사이트 값이
    빈 PC 는 `skip` 이다. `blocked` 는 이미 아는 `remote_blocker` 의 답 — `pc-run` 은 시작할 때 한 번 정한 것을 끝까지 쓴다."""
    if blocked is None:
        blocked = remote_blocker(spec, repo, site)
    far = [p for p in board if p.get("ssh") != "local"]
    old = {p["name"] for p in far if ((p.get("sample") or {}).get("version") or 0) < pcs.LINE_AGENT_MIN}
    table = site("pcrun.env", {})
    skip = old | {p["name"] for p in far if resolve_env(spec["env"], table, p["name"])[1]}
    opened = set(heavyline.open_pcs(board))
    return {"tower": bool(tower), "remote": not blocked and any(p["name"] in opened - old for p in far), "skip": sorted(skip)}


def env_gap(name, missing):
    """그 PC 로 안 가는 까닭 한 줄 — `pc-run` 과 `bin/pc check` 가 함께 쓴다."""
    return f"사이트 설정 [pcrun.env.{name}] 에 쓸 값이 없다: {', '.join(missing)}"


def idle_pc(board, runs, mem_mb, *, merge_soon=False):
    """타워가 바쁠 때(바쁨·과부하) 그 종류를 지금 받을 한가한 원격 PC → `(이름, "")`, 없으면 `("", 까닭)`. 작은 시험을 보낼지 묻는
    자리다(`bin/pc idle`) — 머지 게이트가 곧 쓸 PC 와 `mem_mb` 가 안 들어가는 PC 는 세지 않는다."""
    tower = next((p for p in board if p.get("ssh") == "local"), None)
    codes = [r.get("code") for r in (tower or {}).get("reasons") or []]
    if tower is not None and not tower.get("crowded") and "busy" not in codes:
        return "", "타워가 바쁘지 않다"
    keep = reserved(board, runs) if merge_soon else ()
    for p in candidates(board, runs, "session", skip=keep, tower=False, merge_soon=merge_soon):
        avail = (p.get("sample") or {}).get("mem_avail")
        if not p.get("crowded") and (avail is None or (avail >> 20) - mem_mb >= pcagent.MEM_FLOOR_MB):
            return p["name"], ""
    return "", KEPT if keep else "한가한 PC 가 없다"


# ── 타워 자리 ────────────────────────────────────────────────────────────────

def slot_path(name):
    """타워 자리 잠금 파일 — 부를 때마다 `config.PCRUN_SLOT_DIR` 을 읽는다(시험이 갈아 끼운다)."""
    return os.path.join(config.PCRUN_SLOT_DIR, f"{name}.lock")


class _Held:
    """함께 쥔 잠금 파일들 — `close()` 하나로 다 놓는다(`merge_worker.RepoLock` 과 같은 꼴)."""

    def __init__(self, *files):
        self._files = [f for f in files if f is not None]

    def close(self):
        files, self._files = self._files, []
        for f in files:
            f.close()


def _flock(name, mode):
    """타워 잠금 파일 `name` 을 열어 기다리지 않고 `mode` 로 쥔다 → 열린 파일, 남이 쥐고 있으면 None. 파이썬이 연 fd 는
    자식에게 물려주지 않아, 종류 명령이 남긴 손자가 잠금을 붙잡지 않는다."""
    f = open(slot_path(name), "a+")
    try:
        fcntl.flock(f, mode | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def line_mark():
    """한 줄이 켜져 있다는 표지 파일 — 콘솔에 처음부터 못 닿은 실행이 어느 쪽으로 돌지 여기서 안다."""
    return os.path.join(config.PCRUN_SLOT_DIR, "line-on")


def remember_line(on):
    """콘솔에 닿을 때마다 표지를 맞춘다. 못 써도 실행을 막지 않는다."""
    with contextlib.suppress(OSError):
        if on:
            os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
            open(line_mark(), "a").close()
        else:
            os.remove(line_mark())


# `heavy.lock`(이슈 #20701 설계 4.3) — 한 줄의 차례를 받은 실행은 혼자(EX) 쥐고, 옛 자리들은 함께(SH) 쥔다. 옛 것끼리는
# 지금처럼 겹쳐 돌고, 옛 것과 줄의 것만 서로 비킨다. 줄을 켜고 끄는 사이에도 타워에서 둘이 겹치지 않게 하는 두 번째 막이다.

def heavy_slot(*, wait_s, clock=time.monotonic, sleep=time.sleep):
    """`heavy.lock` 을 혼자 쥔 열린 파일(닫으면 풀린다). 1초마다 다시 보고 `wait_s` 를 넘기면 None."""
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    end = clock() + wait_s
    while True:
        f = _flock("heavy", fcntl.LOCK_EX)
        if f is not None or clock() >= end:
            return f
        sleep(1)


def tower_slot(priority, slots, *, wait_s, clock=time.monotonic, sleep=time.sleep):
    """타워 자리 하나를 잡아 그 잠금을 돌려준다(`close()` 로 풀린다). 머지는 `M` 하나, 나머지는 `1`~`slots-1` 가운데 빈 것.
    `heavy.lock` 도 함께 쥔다 — 자리를 못 잡으면 그것도 곧 놓는다(쥔 채 기다리면 줄이 굶는다).
    1초마다 다시 보고 `wait_s` 를 넘기면 None. `slots <= 1` 이면 머지 아닌 것은 늘 None."""
    names = ["M"] if priority == "merge" else [str(i) for i in range(1, int(slots))]
    if not names:
        return None
    os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
    end = clock() + wait_s
    while True:
        try:
            heavy = _flock("heavy", fcntl.LOCK_SH)
            free = heavy is not None
        except OSError:                           # 못 연 것은 남이 쥔 것이 아니다 — 그것 없이 옛 자리만 잡는다
            heavy, free = None, True
        if free:
            for name in names:
                f = _flock(name, fcntl.LOCK_EX)
                if f is not None:
                    return _Held(f, heavy)
            if heavy is not None:
                heavy.close()
        if clock() >= end:
            return None
        sleep(1)


@contextlib.contextmanager
def gate_mark(*, wait_s=LINE_LOCK_S):
    """타워에서 머지 게이트의 전체 시험이 도는 동안 쥐는 표지(함께 쥐는 잠금) — 배치가 보고 비킨다(`gate_on`). 못 열어도 게이트는 돈다.

    `heavy.lock` 도 함께 쥔다. 줄의 실행이 혼자 쥐고 있으면 `wait_s` 까지 기다리고 `HeavyBusy` 를 던진다 — 타워에서 둘이 겹치지 않게."""
    files = []
    try:
        with contextlib.suppress(OSError):
            os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
            files.append(open(slot_path("gate"), "a+"))
            for _ in range(20):                   # `gate_on` 이 찰나에 쥐고 있을 수 있다 — 게이트를 막아 세우지는 않는다
                with contextlib.suppress(BlockingIOError):
                    fcntl.flock(files[-1], fcntl.LOCK_SH | fcntl.LOCK_NB)
                    break
                time.sleep(0.05)
        with contextlib.suppress(OSError):
            files.append(open(slot_path("heavy"), "a+"))
            end = time.monotonic() + wait_s
            while True:
                try:
                    fcntl.flock(files[-1], fcntl.LOCK_SH | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= end:
                        raise HeavyBusy("줄에서 차례를 받은 시험이 이 머신에서 돌고 있다") from None
                    time.sleep(0.1)
        yield
    finally:
        for f in files:
            f.close()


def gate_on():
    """타워에서 머지 게이트의 전체 시험이 도나 — 표지를 혼자 쥐어 보고 바로 놓는다."""
    try:
        with open(slot_path("gate"), "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


# ── 선언 ─────────────────────────────────────────────────────────────────────

def _kinds_and_why(root):
    path = os.path.join(root, repos.DEFAULT_MANIFEST)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return {}, f"선언 파일이 없다: {path}"
    base = ((repos.loose_manifest(text) or {}).get("repo") or {}).get("base")
    if not isinstance(base, str):
        return {}, "선언에 repo.base 가 없다"
    m, why = repos.validate_manifest(text, base=base)
    if m is None:
        return {}, why
    kinds = (m.get("pcrun") or {}).get("kinds") or {}
    return {n: {"cmd": list(k["cmd"]), "mem_mb": k["mem_mb"], "needs": list(k.get("needs", [])),
                "sync": list(k.get("sync", [])), "env": dict(k.get("env", {})),
                "results": bool(k.get("results", False)), "tower": bool(k.get("tower", True)),
                "here_lock": k.get("here_lock", ""), "here_cmd": list(k.get("here_cmd", [])),
                "usage": k.get("usage", "")} for n, k in kinds.items()}, ""


def kinds_at(root):
    """`<root>/<repos.DEFAULT_MANIFEST>` 의 검증한 `pcrun.kinds` — 종류 → `{cmd, mem_mb, needs, sync, env, results, tower, here_lock, here_cmd, usage}`. 없거나 깨졌으면 `{}`."""
    return _kinds_and_why(root)[0]


def _git_out(cwd, *args):
    try:
        p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def _commit(top, name):
    """이 머신 저장소에서 `name`(sha 나 ref)이 가리키는 커밋 → 보낼 것 `{sha, tree, head}`, 없으면 None."""
    try:
        ok = subprocess.run(["git", "cat-file", "-e", f"{name}^{{commit}}"], cwd=top, capture_output=True,
                            timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    sha = _git_out(top, "rev-parse", "--verify", "-q", f"{name}^{{commit}}") if ok else ""
    tree = _git_out(top, "rev-parse", "--verify", "-q", f"{sha}^{{tree}}") if sha else ""
    return {"sha": sha, "tree": tree, "head": sha} if tree else None


def pin_commit(path, ref, top):
    """`path` 에 적힌 커밋, 파일이 없으면 `ref` 의 지금 커밋을 적고 그것 → `_commit` 의 답. 안 되면 `_NoCommit`.

    임시 파일을 `os.link` 로 옮겨 적는다 — 두 몫이 같은 순간에 불려도 먼저 옮긴 쪽의 글 하나만 남고, 덜 쓰인 파일을 읽는 쪽도 없다.
    제가 적은 쪽도 파일을 다시 읽어 쓴다."""
    try:
        if not os.path.lexists(path):
            now = _commit(top, ref)
            if now is None:
                raise _NoCommit(f"{ref} 의 커밋을 못 읽었다")
            fd, tmp = tempfile.mkstemp(prefix=os.path.basename(path) + ".", dir=os.path.dirname(path))
            try:
                with os.fdopen(fd, "w") as f:
                    f.write(now["sha"])
                with contextlib.suppress(FileExistsError):
                    os.link(tmp, path)
            finally:
                os.unlink(tmp)
        with open(path, encoding="utf-8") as f:
            sha = f.read().strip()
    except (OSError, ValueError) as exc:
        raise _NoCommit(f"잴 커밋을 {path} 에 못 적거나 못 읽었다({type(exc).__name__}: {exc})") from None
    got = _commit(top, sha) if re.fullmatch(r"[0-9a-f]{40}", sha) else None
    if got is None:
        raise _NoCommit(f"{path} 의 글이 이 머신 저장소의 커밋(40자)이 아니다")
    return got


def _roots(cwd):
    """`(작업본 뿌리, 메인 체크아웃 뿌리)` — 워크트리면 둘이 다르다. 저장소 키는 메인 뿌리로 정한다(`bin/merge-request`
    `detect_repo` 와 같은 규칙), 스냅숏·선언은 작업본에서 읽는다. git 이 아니면 `("", "")`."""
    top = _git_out(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return "", ""
    common = _git_out(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return top, (os.path.dirname(common.rstrip("/")) if common else top)


def unpack_results(data, dest):
    """PC 의 `results` 묶음(tar.gz, 구성원은 `out/` 아래) → `dest` 에 같은 상대 경로로 옮긴 파일 수. `dest` 아래 임시
    자리에 `pcagent.unpack_members` 로 다 푼 뒤에만 옮기고 임시 자리는 늘 지운다 — 풀기 실패(`pcagent.Refusal`·
    `tarfile.TarError`·`EOFError`·`zlib.error`·`OSError`)는 그대로 던지고 `dest` 에 반쯤 쓴 파일을 남기지 않는다."""
    os.makedirs(dest, exist_ok=True)
    stage = tempfile.mkdtemp(prefix=".pcrun-results-", dir=dest)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            pcagent.unpack_members(tf, stage, "out", allow_empty=True)
        top, n = os.path.join(stage, "out"), 0
        for d, _dirs, files in os.walk(top):
            to = os.path.normpath(os.path.join(dest, os.path.relpath(d, top)))
            for f in files:
                os.makedirs(to, exist_ok=True)
                os.replace(os.path.join(d, f), os.path.join(to, f))
                n += 1
        return n
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def _new_rid():
    return time.strftime("r%y%m%d-%H%M%S") + "-" + secrets.token_hex(3)


def _b64(obj):
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _is_rc(v):
    return isinstance(v, int) and not isinstance(v, bool)


def copy_path(rid):
    """원장 행 `rid` 의 실행이 매인 호출에게 넘기는 출력 사본의 자리."""
    return wdhome.path("pcrun-out", f"{rid}.log")


class _Copy:
    """도는 동안 표준 출력에 쓰는 바이트의 사본. `.part` 에 쓰다가 다 쓴 뒤(`publish`)에만 제 이름이 된다 — 매인 호출이 남의 반쪽 출력을 읽지
    않게. 파일을 못 쓰면 사본만 버린다(실행은 그대로고, 매인 호출은 파일이 없어 제 차례로 돈다)."""
    def __init__(self, path):
        self.path, self.f = path, None
        home = os.path.dirname(path)
        wdhome.refuse_live_in_test(home, "출력 사본")
        try:
            os.makedirs(home, exist_ok=True)
            with os.scandir(home) as old:
                for e in old:
                    if e.stat().st_mtime < time.time() - COPY_DAYS * 86400:
                        os.unlink(e.path)
        except OSError:                   # 옆에서 같은 파일을 지웠다 — 남은 것은 다음 사본이 지운다
            pass
        with contextlib.suppress(OSError):
            self.f = open(path + ".part", "wb")

    def write(self, data):
        if self.f is not None:
            try:
                self.f.write(data)
            except OSError:
                self.drop()

    def publish(self):
        if self.f is not None:
            try:
                self.f.close()
                os.replace(self.path + ".part", self.path)
                self.f = None
            except OSError:
                self.drop()

    def drop(self):
        if self.f is not None:
            with contextlib.suppress(OSError):
                self.f.close()
            with contextlib.suppress(OSError):
                os.unlink(self.path + ".part")
            self.f = None


# ── 실행 고리 ────────────────────────────────────────────────────────────────

class _Run:
    def __init__(self, opts, *, cwd, env, api, ssh, local, out, clock, sleep, site):
        self.o, self.cwd, self.env = opts, cwd, env
        self.api, self.ssh, self.local, self.out = api, ssh, local, out
        self.clock, self.sleep, self.site = clock, sleep, site
        self.t0 = clock()
        self.top = self.root = ""
        self.spec = None
        self.lid = None                  # 원장 행 id(못 남겼으면 None)
        self.repo = ""
        self.board, self.runs = [], []
        self.merge_soon = False          # 머지 게이트가 곧 PC 를 쓴다(콘솔이 잰다) — 이때 타워도 쓰는 종류는 다른 PC 한 대를 비워 둔다
        self.tight = set()               # 메모리로 거절한 PC — 머지가 비켜 달라고 할 자리
        self.asked, self.ask_end = "", 0      # 머지가 비켜 주기를 기다리는 PC 와 그 끝 시각
        self.skip = set()
        self.batch_wait = 0              # 배치가 PC 자리를 기다리는 한도(초) — 콘솔이 설정 `pc.batch_wait` 로 싣는다
        self.waited = 0                  # 그렇게 기다린 시간 — 마감에서 뺀다
        self.wait_pc = ""                # 원장에 적은, 자리를 기다리는 PC
        self.wait_told = ""              # 기다린다는 줄을 찍은 PC
        self.awaited = set()             # 자리를 기다릴 만하다고 본 PC — 잠깐 안 받아도(`PASSING`) 기다림을 접지 않는다
        self.gone = {}                   # 기다리던 PC → 안 닿기 시작한 시각(`DOWN_GRACE_S`)
        self.refused = {}                # 메모리·자리로 거절한 PC → (그 시각, 그때 거기서 돌던 실행 id 들)
        self.pick_told = False           # `--pc` 로 집은 PC 를 못 쓰는 까닭을 이미 찍었나
        self.notes = []
        self.remote_off = ""             # 원격 후보를 모두 뺀 까닭(빈 글이면 원격도 쓴다)
        self.snap = None                 # 보낼 커밋 `{sha, tree, head}` — `--ref` 면 들머리에서, `--ref-late` 면 돌기 바로 앞에서, 아니면 첫 원격 후보에서
        self.packs = {}                  # sync 이름 → (바이트, sha256) 또는 예외
        self.active = None               # 지금 기다리는 원격 실행 `(target, rid)`
        self.relayed = False             # 이번 시도가 원격 출력을 흘렸나 — 다음 시도 앞에 `RESEND_LINE` 을 찍는다
        self.beat_warned = False
        self.line_on = self.line = False      # 콘솔이 마지막으로 말한 한 줄의 켜짐 / 이 실행이 줄에 서나(시작할 때 한 번 정한다)
        self.line_back = False           # 원장 행을 줄로 되돌려야 하나 — 콘솔에 닿을 때까지 지고 있다가 다시 묻기 전에 보낸다
        self.line_told = ""              # 마지막으로 찍은, 기다리는 까닭
        self.line_far = False            # 마지막으로 물을 때 비어 있는 다른 PC 가 있었나
        self.owed = {}                   # 줄의 실행이 원장에 못 적은 `running` — 다음 소식에 싣는다
        self.back_why = ""               # 불린 자리에서 못 돈 까닭
        self.same = ""                   # 같은 시험인지 가르는 열쇠(`join_key`) — 줄에 선 세션만, 빈 글이면 안 묶인다
        self.copy = None                 # 이번 시도의 출력 사본(`_Copy`) — 매인 호출이 있을 때만
        self.unread = 0                  # 결과를 못 읽은 앞 호출의 id — 다음 물음에 싣는다
        self.out_lock = threading.Lock()      # 소식 스레드의 경고 줄이 끼어도 표준 출력과 사본의 바이트 차례가 같게

    # ── 줄·원장 ──

    def write(self, data):
        with self.out_lock:
            self.out.write(data)
            self.out.flush()
            if self.copy is not None:
                self.copy.write(data)

    def say(self, text):
        self.write((plain(text) + "\n").encode("utf-8"))

    def ledger(self, **fields):
        """`run-update` 한 번 — 실패해도 실행을 막지 않는다. 칸이 없으면 beat 뿐이다. 줄의 실행이 `running` 을 못 적었으면
        다음 beat 에 싣는다 — 안 그러면 도는 행이 줄에 선 채로 남아 뒤의 것이 못 불린다."""
        if self.lid is None:
            return
        form = {"id": str(self.lid)}
        form.update({k: str(v) for k, v in (fields or self.owed).items()})
        try:
            self.api("run-update", form)
            if "state" in form:
                self.owed = {}
        except Exception as exc:          # 원장은 기록일 뿐 — 어떤 실패도 실행을 막지 않는다
            if self.line and fields.get("state") == "running":
                self.owed = fields
            if fields or not self.beat_warned:
                self.say(f"PC-RUN 경고 — 원장에 못 적었다({type(exc).__name__}: {exc})")
            self.beat_warned = self.beat_warned or not fields

    def attempt_start(self):
        """새 시도(원격 실행·로컬 실행) 바로 앞 — 앞 시도가 출력을 흘렸으면 `RESEND_LINE` 한 줄."""
        if self.relayed:
            self.say(RESEND_LINE)
            self.relayed = False

    def note(self, text):
        text = text[:_NOTE_MAX]
        self.notes.append(text)
        self.ledger(note=text)

    def finish(self, state, rc=None):
        fields = {"state": state}
        if _is_rc(rc) and -999 <= rc <= 999:
            fields["rc"] = rc
        self.ledger(**fields)

    @contextlib.contextmanager
    def beating(self, beat=None):
        """막고 도는 로컬 실행 동안 `BOARD_S` 마다 beat(`beat` 를 주면 그것) — 끝나면 스레드를 멈추고 기다린 뒤 돌아간다."""
        if self.lid is None:
            yield
            return
        stop = threading.Event()

        def loop():
            while not stop.wait(BOARD_S):
                (beat or self.ledger)()
        t = threading.Thread(target=loop, name="pcrun-beat", daemon=True)
        t.start()
        try:
            yield
        finally:
            stop.set()
            t.join()

    # ── 등록부 ──

    def read_board(self):
        got = self.api("list", {"root": self.root})
        if not isinstance(got, dict) or not isinstance(got.get("pcs"), list):
            raise ApiDown("콘솔 답의 꼴이 맞지 않는다")
        self.board = got["pcs"]
        self.merge_soon = bool(got.get("merge_soon"))
        self.line_on = bool(got.get("line"))
        remember_line(self.line_on)
        wait = got.get("batch_wait")
        self.batch_wait = wait if _is_rc(wait) else 0
        self.runs = [r for r in got.get("runs") or [] if self.lid is None or r.get("id") != self.lid]
        self.repo = got.get("repo") or self.repo

    def refresh(self):
        """등록부 다시 읽기 — 못 읽으면 앞 값을 그대로 쓴다. 도는 중에 이름을 잃은 것도 그렇다(차례를 다시 물을 때 거절된다)."""
        try:
            self.read_board()
            return True
        except (ApiDown, NoName):
            return False

    def deadline_left(self):
        if self.o.deadline is None:
            return None
        return self.o.deadline - (self.clock() - self.t0 - self.waited)

    def check_deadline(self):
        left = self.deadline_left()
        if left is not None and left < DEADLINE_MIN_S:
            raise _Deadline()

    def choices(self):
        got = candidates(self.board, self.runs, self.o.priority, pick=self.o.pick, skip=self.skip,
                         tower=self.tower_ok, merge_soon=self.merge_soon, lid=self.lid)
        if self.o.pick and not self.pick_told and self.o.pick not in self.skip \
                and not any(p.get("name") == self.o.pick for p in got):
            self.pick_told = True           # 집은 PC 를 못 쓰는 까닭은 한 번만 — 고르기는 받는 자리로 그대로 간다
            self.say(f"PC-RUN 집은 PC {self.o.pick} — 지금 못 쓴다({self.pick_why()}) — 받는 자리로 간다")
        return [p for p in got if p.get("ssh") == "local"] if self.remote_off else got

    def pick_why(self):
        row = next((p for p in self.board if p.get("name") == self.o.pick), None)
        if row is None:
            return "등록된 PC 가 아니다"
        if not row.get("takes"):
            why = row.get("reasons") or []
            return (why[0].get("text") if why else "") or "일을 안 받는다"
        return KEPT if self.kept(row) else "빈 자리가 없다"

    def kept(self, row):
        """그 PC 를 머지 게이트 몫으로 비워 두나 — `candidates` 가 빼는 것과 같은 조건."""
        return self.merge_soon and self.tower_ok and self.o.priority != "merge" and row.get("name") in reserved(self.board, self.runs, self.skip)

    @property
    def tower_ok(self):
        """줄이 꺼진 고르기에서 타워 자리를 후보로 쓰나 — 종류 선언 `tower` 가 참이고 `--ref` 가 없을 때만(그 커밋은 PC 에만 보낸다)."""
        return self.spec["tower"] and not self.o.ref

    def tower_row(self):
        return next((p for p in self.board if p.get("ssh") == "local"), None)

    def tower_over(self):
        """타워가 과부하라 일을 안 받나 — 이때 거기서 도는 전체 시험은 시한에 끊긴다(이슈 #20687, 12-24 두 차례)."""
        row = self.tower_row() or {}
        return not row.get("takes") and any(r.get("code") == "busy" for r in row.get("reasons") or [])

    # ── 들머리 ──

    def go(self):
        o = self.o
        if o.priority not in pcs.RUN_CALLERS:
            return self.usage(f"priority 는 {'·'.join(pcs.RUN_CALLERS)} 중 하나다: {o.priority}")
        self.top, self.root = _roots(self.cwd)
        if not self.top:
            return self.usage(f"git 저장소가 아니다: {self.cwd}")
        kinds, why = _kinds_and_why(self.top)
        self.spec = kinds.get(o.kind)
        if self.spec is None:
            return self.usage(f"선언 [pcrun.kinds] 에 종류 {o.kind} 가 없다" + (f" — {why}" if why else ""))
        if self.spec["results"] and not o.out:
            return self.usage(f"종류 {o.kind} 는 캡처를 돌려준다 — --out <자리> 가 필요하다")
        if o.out and not self.spec["results"]:
            return self.usage(f"종류 {o.kind} 는 캡처를 돌려주지 않는다 — --out 을 뺀다")
        if o.only_here and not self.spec["here_cmd"]:
            return self.usage(f"--only-here 는 선언에 here_cmd 가 있는 종류에만 쓴다: {o.kind}")
        if self.by_commit:
            why = self.resolve_ref()
            if why:
                return self.usage(why)
        seat = ticket(self.env)
        if seat is None:
            try:
                self.read_board()
                self.line = self.line_on
            except ApiDown as exc:
                self.line = os.path.exists(line_mark())      # 줄이 켜져 있었나 — 마지막으로 닿은 실행이 남겼다
                if not self.line:
                    return self.line_refuse(str(exc)) if self.needs_line else self.console_down(str(exc))
            if not self.line:
                if self.needs_line:
                    return self.line_refuse()
                self.begin()
            else:
                self.same = self.join_key()
        try:
            if seat:
                return self.ticket_run(*seat)
            return self.line_loop() if self.line else self.loop()
        except (_Deadline, _NoCommit) as exc:
            return self.deadline_hit(exc)
        except BaseException as exc:
            self.abort(exc)
            raise
        finally:
            self.drop_copy()

    def join_key(self):
        """같은 워크트리의 같은 시험인지 가르는 열쇠 — 작업본을 재는 세션 실행만, 그 밖은 빈 글. 캡처를 돌려주는 종류(`--out`)는 받을 자리가 저마다라
        빼고, 이 머신에서만 돌겠다는 실행(`--only-here`)은 다른 PC 의 결과를 받지 않게 뺀다. 작업자 PC 는 이름을 섞는다 — 경로가 같아도
        다른 PC 의 작업본은 다른 코드다(이슈 #20676)."""
        if self.o.priority != "session" or self.by_commit or self.o.out or self.o.only_here:
            return ""
        me = owner.pc_name()
        text = "\0".join([os.path.realpath(self.top), self.o.kind, *self.o.extra, self.o.pick, *([me] if me else [])])
        return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:32]

    @property
    def by_commit(self):
        """작업본이 아니라 커밋을 정해 부른 실행인가(`--ref`·`--ref-late`)."""
        return bool(self.o.ref or self.o.ref_late)

    @property
    def needs_line(self):
        """줄에서만 되는 실행인가 — 불린 때도, 이 머신의 차례도 줄이 꺼지면 없다."""
        return bool(self.o.ref_late or self.o.only_here)

    def resolve_ref(self):
        """`--ref` 를 PC 고르기 전에 가른다 → 틀린 까닭(빈 글이면 됐다). 꼴은 `REF_RE`, 이 머신 저장소에 있는 커밋이어야
        하고, 되면 `self.snap` 을 그 커밋(전체 sha·트리)으로 채운다 — 작업본은 보지 않는다. 씨앗도 그 커밋으로 민다.
        `--ref-late` 는 브랜치가 있는지만 본다 — 커밋은 돌기 바로 앞에 정한다(`fix_commit`)."""
        if self.o.ref_late:
            return "" if _commit(self.top, self.o.ref_late) else f"--ref-late {self.o.ref_late} — 이 머신 저장소에 그런 브랜치가 없다"
        ref = self.o.ref
        if not REF_RE.fullmatch(ref):
            return f"--ref 는 16진 소문자 7~40자 커밋 sha 다: {ref}"
        self.snap = _commit(self.top, ref)
        return "" if self.snap else f"--ref {ref} — 이 머신 저장소에 그런 커밋이 없다"

    def fix_commit(self):
        """`--ref-late` 의 커밋을 정한다 — 자리를 얻은 뒤 돌거나 보내기 바로 앞에서만 부른다(못 얻은 부름이 정하면 다른 몫이 묵은 커밋을 잰다).
        한 번 정하면 줄로 돌아갔다 와도 그대로다. 원장의 `sha` 도 고친다."""
        if self.o.ref_late and self.snap is None:
            self.snap = pin_commit(self.o.pin, self.o.ref_late, self.top)
            self.say(f"PC-RUN 잴 커밋 {self.snap['sha'][:10]} — {self.o.ref_late}, {self.o.pin}")
            self.ledger(sha=self.snap["sha"])

    def ref_here(self, where):
        """`--ref` 실행이 타워 자리·부른 자리에 닿았다 — 그 커밋을 이 머신에서 돌 길은 없다. 원장은 `failed`, 사용법(머지면 69)."""
        self.finish("failed")
        return self.usage(f"--ref 는 PC 에만 보낸다 — {where}에서는 그 커밋을 돌 수 없다")

    def usage(self, why):
        if self.o.priority == "merge":
            self.say(infra_line(f"사용법 — {why}"))
            return INFRA_RC
        self.say(f"PC-RUN 사용법 — {why}")
        return 2

    def console_down(self, why):
        """콘솔에 못 닿음 — 원장 행은 못 남긴다. 머지는 69, 배치는 타워 자리, 세션은 여기서."""
        self.say(f"PC-RUN 콘솔에 못 닿음 — {why}")
        if self.o.priority == "merge":
            self.say(infra_line(f"콘솔에 못 닿음 — {why}"))
            return INFRA_RC
        if self.o.priority == "batch" and not self.tower_ok:      # 타워 자리를 안 쓰는 종류 — 부른 쪽이 타워 로컬을 고른다
            self.say(infra_line(f"콘솔에 못 닿음 — {why}"))
            return INFRA_RC
        if self.o.priority == "batch":
            try:
                return self.tower_wait(TOWER_DEFAULT_SLOTS, "")
            except _Deadline as exc:
                return self.deadline_hit(exc)
        try:
            return self.here(f"콘솔에 못 닿음 — {why}")
        except _Deadline as exc:                      # `here_lock` 을 마감 안에 못 잡음
            return self.deadline_hit(exc)

    def open_row(self):
        """원장 행을 연다 — 실패는 그대로 던진다."""
        if self.by_commit and self.snap:
            sha = self.snap["sha"]
        else:                              # `--ref-late` 는 아직 안 정했다 — 지금 커밋을 적어 두고 `fix_commit` 이 고친다
            sha = _git_out(self.top, "rev-parse", "--verify", "-q", self.o.ref_late or "HEAD")
        form = {"root": self.root, "kind": self.o.kind, "caller": self.o.priority,
                "label": self.o.label[:_LABEL_MAX], "sha": sha}
        if self.same:
            form["same"] = self.same
        got = self.api("run-begin", form)
        self.lid = int(got["id"])
        self.repo = self.repo or got.get("repo") or ""
        self.runs = [r for r in self.runs if r.get("id") != self.lid]

    def begin(self):
        """원장 행을 연다. 원격으로 못 가는 까닭(저장소 키·사이트 설정·원격 끔)을 미리 가른다."""
        try:
            self.open_row()
        except Exception as exc:          # 원장 없이도 돈다
            self.say(f"PC-RUN 경고 — 원장 행을 못 열었다({type(exc).__name__}: {exc})")
        self.block_remote()

    def block_remote(self):
        why = self.remote_blocker()
        if why:
            self.remote_off = why
            self.say(f"PC-RUN 원격 안 감 — {why}")
            self.note(f"원격 안 감 — {why}")

    def remote_blocker(self):
        if self.o.only_here:
            return "이 머신의 차례만 받는다(--only-here)"
        return remote_blocker(self.spec, self.repo, self.site)

    # ── 고리 ──

    def loop(self):
        while True:
            got = self.pick_once()
            if got is not None:
                return got
            if self.o.priority == "merge":
                if self.ask_room():
                    continue
                why = ", ".join(self.notes) or "받는 PC 가 없다"
                self.finish("failed")
                self.say(infra_line(f"PC 자리 없음 — {why}"))
                return INFRA_RC
            if self.o.priority == "batch" and not self.tower_ok:
                if self.wait_room():
                    continue
                full = self.waited and self.waited >= self.batch_wait
                why = ", ".join(self.notes) or ("빈 자리가 없다" if full else "받는 PC 가 없다")       # 타워 자리를 안 쓰는 종류 — 부른 쪽이 타워 로컬을 고른다
                if self.waited >= 60:
                    why = f"{int(self.waited // 60)}분 기다렸다, {why}"
                self.finish("failed")
                self.say(infra_line(f"PC 자리 없음 — {why}"))
                return INFRA_RC
            if self.o.priority == "batch":
                if self.tower_over() and self.wait_room():
                    continue
                tower = self.tower_row()
                slots = tower["slots"] if tower else TOWER_DEFAULT_SLOTS
                return self.tower_wait(slots, tower["name"] if tower else "")
            waitable = [p for p in self.board if p.get("takes") and not seatless(p) and p.get("name") not in self.skip
                        and (p.get("ssh") == "local" and self.tower_ok
                             or p.get("ssh") != "local" and not self.remote_off)]
            if waitable and self.clock() - self.t0 < SESSION_WAIT_S:
                self.mark_wait(next((p["name"] for p in waitable if self.has_env(p["name"])), ""))
                self.sleep(POLL_S)
                self.refresh()
                continue
            self.mark_wait("")
            why = self.remote_off or ", ".join(self.notes) or (
                "받는 PC 가 없다" if not waitable else KEPT if all(self.kept(p) for p in waitable) else "빈 자리가 없다")
            return self.here(why)

    def has_env(self, name):
        """종류가 쓰는 사이트 값이 그 PC 에 다 있나 — 없으면 자리가 나도 못 간다."""
        return not resolve_env(self.spec["env"], self.site("pcrun.env", {}), name)[1]

    def mark_wait(self, name):
        """원장에 그 PC 의 자리를 기다린다고 적는다 — 매번 다시 적는다(콘솔이 다시 뜨는 중이면 한 번은 사라진다). 빈 이름이면 적은 것을 거둔다."""
        if name:
            self.ledger(pc=name, state="queued")
        elif self.wait_pc:
            self.ledger(pc="")
        self.wait_pc = name

    def room(self):
        """자리만 나면 이 실행이 갈 PC 이름들 — `--pc` 로 집은 것, 그다음 등록부 차례. 거절한 PC 는 메모리·자리 때문일 때만 든다.
        과부하만으로 안 받는 PC 도 든다 — 지금 도는 시험이 낸 부하라 그 시험이 끝나면 풀린다."""
        if self.remote_off:
            return []

        def stays(p):
            codes = {r.get("code") for r in p.get("reasons") or []}
            if codes != {"down"}:
                self.gone.pop(p["name"], None)
            elif p["name"] in self.awaited:
                return self.clock() - self.gone.setdefault(p["name"], self.clock()) < DOWN_GRACE_S
            return p.get("takes") or bool(codes) and codes <= (PASSING if p["name"] in self.awaited else {"busy"})
        got = [p for p in self.board if p.get("ssh") != "local" and not seatless(p) and stays(p) and self.has_env(p["name"])
               and (p["name"] not in self.skip or p["name"] in self.refused)]
        got.sort(key=lambda p: (p["name"] != self.o.pick, p.get("rank") or 0))
        return [p["name"] for p in got]

    def wait_room(self):
        """배치가 PC 자리를 기다린다(이슈 #20631) → 다시 고르나. 실행 하나에 통틀어 `batch_wait` 초까지이고, 넘거나 기다릴 PC 가 없어지면
        표지를 거두고 거짓. 등록부를 못 읽는 동안은 앞 값으로 이어 간다. 타워에서도 도는 종류는 타워가 과부하일 때만 여기 오고, `GATE_WAIT_S`
        를 넘기지 않으며, 타워의 과부하가 풀리면 바로 다시 고른다(이슈 #20687)."""
        limit = min(self.batch_wait, GATE_WAIT_S) if self.tower_ok else self.batch_wait
        while True:
            names, left = self.room(), limit - self.waited
            if not names or left <= 0:
                self.mark_wait("")
                return False
            self.awaited = set(names)
            t = self.clock()                      # 표지를 적느라 걸린 시간도 기다린 시간이다 — 콘솔이 매달리면 마감을 먹는다
            self.mark_wait(names[0])
            if self.wait_told != names[0]:
                self.wait_told = names[0]
                self.say(f"PC-RUN {names[0]} 자리를 기다린다 — {-int(-left // 60)}분까지")
            self.sleep(min(POLL_S, left))
            self.refresh()
            self.waited += self.clock() - t
            for name, (at, ran) in list(self.refused.items()):
                if self.running_on(name) != ran or self.clock() - at >= TIGHT_RETRY_S:
                    del self.refused[name]
                    self.skip.discard(name)
            if self.choices() or self.tower_ok and not self.tower_over():
                return True

    def running_on(self, name):
        return {r.get("id") for r in self.runs if r.get("pc") == name and r.get("state") == "running"}

    def ask_room(self):
        """메모리로 거절한 PC 에서 비켜 줄 실행(콘솔이 실은 `yields`)이 돌면 원장에 그 PC 를 기다린다고 적고 다시 고를 때까지 쉰다
        → 다시 고르나. 통틀어 `YIELD_WAIT_S` 까지다 — 넘으면 표시를 거두고 거짓."""
        if self.lid is None:                      # 원장 행이 없으면 기다린다고 말할 길이 없다
            return False
        if not self.asked:
            self.asked = next((r["pc"] for r in self.runs if r.get("yields") and r.get("state") == "running"
                               and r.get("pc") in self.tight), "")
            if not self.asked:
                return False
            self.ask_end = self.clock() + YIELD_WAIT_S
            self.ledger(pc=self.asked)
            self.say(f"PC-RUN {self.asked} 의 전체 시험이 비켜 주기를 기다린다 — {YIELD_WAIT_S}초까지")
        while self.clock() < self.ask_end:
            self.check_deadline()
            self.sleep(POLL_S)
            self.ledger(pc=self.asked)            # 매번 다시 적는다 — 콘솔이 다시 뜨는 중이면 한 번은 사라진다
            if self.refresh() and not any(r.get("yields") and r.get("state") == "running" and r.get("pc") == self.asked
                                          for r in self.runs):
                self.skip.discard(self.asked)
                return True
        self.ledger(pc="")
        return False

    def pick_once(self):
        """후보를 차례로 써 본다 → 끝난 rc, 받은 곳이 없으면 None."""
        tried = set()
        while True:
            self.check_deadline()
            left = [p for p in self.choices() if p["name"] not in tried]
            if not left:
                return None
            pc = left[0]
            tried.add(pc["name"])
            if pc.get("ssh") == "local":
                if self.o.priority == "batch" and gate_on():
                    continue                      # 다른 PC 가 없으면 `tower_wait` 가 게이트 끝을 기다린다
                f = tower_slot(self.o.priority, pc.get("slots") or 0, wait_s=0, clock=self.clock, sleep=self.sleep)
                if f is None:
                    continue
                return self.run_local(f, pc["name"], pc["name"], low_prio=True, why="타워 자리")
            if not self.ensure_snapshot():
                continue
            got = self.remote(pc)
            if got is not None:
                return got
            self.refresh()

    def ensure_snapshot(self):
        """첫 원격 후보에서 한 번 — 못 만들거나 폴백이면 원격 후보를 모두 뺀다. `--ref-late` 는 `send` 가 정한다."""
        if self.snap is not None or self.o.ref_late:
            return True
        try:
            snap = pcsnap.make(self.top)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            snap = {"sha": None, "fallback": f"{type(exc).__name__}: {exc}", "warnings": []}
        for w in snap.get("warnings") or []:
            self.say(f"PC-RUN 스냅숏 — {w}")
        if snap.get("fallback") or not snap.get("sha"):
            why = f"스냅숏을 못 싣는다 — {snap.get('fallback') or 'sha 없음'}"
            self.remote_off = why
            self.say(f"PC-RUN 원격 안 감 — {why}")
            self.note(f"원격 안 감 — {why}")
            return False
        self.snap = snap
        return True

    # ── 한 줄(이슈 #20701) ── 옛 고리(`loop`·`wait_room`·`ask_room`·`pick_once`·`tower_wait`·`here`)와 섞지 않는다.
    # 종류 명령이 시작되는 자리는 셋뿐이다 — `line_run` 의 타워와 PC(둘 다 `run-turn` 이 부른 뒤 — 차례표는 부른 쪽이 받았다),
    # `line_blind`(`heavy.lock` 을 쥔 뒤).

    def ticket_run(self, lid, name):
        """머지 워커·배치가 자리를 받아 둔 행 `lid` 로 불린 PC `name`(빈 글이면 등록부에 없는 이 머신)에서 돈다 → 끝난 rc. 거기서 못 돌면 행을 줄로 되돌린다.
        머지는 75 로 끝나고(워커는 기다리지 않는다), 나머지는 이 프로세스가 이어 붙어 기다린다."""
        self.lid, self.line = lid, True
        since = self.clock()
        down = self.ticket_board()
        if down and owner.worker():     # 작업자에는 콘솔의 표가 없고 표의 `local` 은 관제소 PC 다 — 제 PC 인지는 이름으로 안다(이슈 #20676)
            self.board = [{"name": name, "ssh": "local"}] if name == owner.pc_name() else []
        elif down:      # 콘솔이 마지막으로 적어 둔 표에서 그 이름이 이 머신인지만 본다 — 다른 PC 로는 저장소 키가 없어 못 보낸다
            rows = (pcs.read_state() or {}).get("pcs") or []
            self.board = [p for p in rows if p.get("name") == name and p.get("ssh") == "local"]
        else:
            self.block_remote()
        if down and name and not self.board:
            self.back_why = f"콘솔에 못 닿음 — {down}"
        else:
            got = self.line_run(name, since)
            if got is not None:
                return got
        if not self.give_back() or self.o.priority == "merge":
            self.say(f"PC-RUN 줄로 돌아간다 — {self.back_why}")
            return BACK_RC
        if down and self.refresh():
            self.block_remote()
        return self.line_loop()

    def ticket_board(self):
        """등록부를 읽는다 → 빈 글. `TICKET_WAIT_S` 동안 다시 읽어도 못 닿으면 그 까닭."""
        start = self.clock()
        while True:
            try:
                self.read_board()
                return ""
            except ApiDown as exc:
                if self.clock() - start >= TICKET_WAIT_S:
                    return str(exc)
            self.check_deadline()
            self.sleep(TICKET_RETRY_S)

    def give_back(self):
        """행을 줄로 되돌린다 → 알림이 갔나. 못 갔으면 `BACK_TRIES` 번 다시 보낸다 — 그래도 안 가면 부름 한도가 지난 뒤 콘솔이 다시 부른다."""
        for i in range(1 + BACK_TRIES):
            if i:
                self.sleep(TICKET_RETRY_S)
            try:
                self.api("run-update", {"id": str(self.lid), "state": "queued", "pc": ""})
                self.owed = {}
                return True
            except Exception:       # `ledger` 와 같다 — 어떤 실패도 던지지 않는다
                pass
        return False

    def line_loop(self):
        """줄에 서서 차례를 기다리고, 불린 PC 에서 돈다 → 끝난 rc. 기다린 시간은 마감에서 뺀다(`waited`).
        불린 PC 가 거절하거나 도는 중에 빠지면 온 때를 지닌 채 줄로 돌아간다. 콘솔에 못 닿으면 자리를 지키며 다시 묻는다."""
        down = gone = None                    # 콘솔에 못 닿기 시작한 때 / 갈 PC 가 하나도 없기 시작한 때
        while True:
            self.check_deadline()
            t = self.clock()
            why = ""
            try:
                turn = self.line_ask()
                down = None
                if turn.get("rides"):
                    got = self.take_result(turn)
                    if got is not None:
                        return got
                elif turn["pc"]:
                    gone = None
                    got = self.line_run(turn["pc"], t)
                    if got is not None:
                        return got
                    self.line_back = True
                    self.drop_copy()
                    continue
                else:
                    why = turn["why"]
                    self.line_say(why, f"PC-RUN 줄에서 기다린다 — 앞에 {turn['ahead']}개, {why}")
            except _LineOff:
                return self.line_leave()
            except _NoLine as exc:
                return self.line_blind(str(exc))
            except ApiDown as exc:
                if down is None:
                    down = t
                    self.say(f"PC-RUN 콘솔에 못 닿음 — {exc}. 줄의 자리를 지키며 다시 묻는다")
                elif self.clock() - down >= LINE_BLIND_S:
                    return self.line_blind(f"콘솔에 못 닿음 — {exc}")
            if why != NO_PC:
                gone = None
            elif gone is None:
                gone = t
            elif self.clock() - gone >= DOWN_GRACE_S:
                if self.o.priority != "merge" and self.line_tower:      # 이 머신도 안 받는다(등록부에 없거나 빼 뒀다) — 기다려도 차례가 없다
                    return self.line_blind(NO_PC)
                self.finish("failed")
                self.say(infra_line(f"PC 자리 없음 — {', '.join(self.notes) or NO_PC}"))
                return INFRA_RC
            self.sleep(POLL_S)
            self.waited += self.clock() - t

    def take_result(self, turn):
        """앞 호출에 매였다 → 그 결과를 받았으면 rc, 더 기다려야 하면 None. 출력을 다 읽은 뒤에만 찍는다 — 못 읽으면 다음 물음이 콘솔에 알려
        제 차례로 줄에 선다."""
        front, rc = turn["rides"], turn.get("rc")
        if turn.get("state") != "done" or rc not in pcs.RESULT_RCS:
            self.line_say(f"rides:{front}", f"PC-RUN 앞 호출(#{front})과 같은 시험이다 — 돌지 않고 그 결과를 기다린다")
            return None
        try:
            with open(copy_path(front), "rb") as f:
                data = f.read()
        except OSError as exc:
            self.unread = front
            self.say(f"PC-RUN 앞 호출(#{front})의 출력을 못 읽었다({type(exc).__name__}) — 제 차례로 줄에 선다")
            return None
        self.write(data)
        self.say(f"PC-RUN 앞 호출(#{front})의 결과를 받았다")
        self.finish("done", rc)
        return rc

    def fix_source(self):
        """이제부터 코드를 읽는다 — 스냅숏을 뜨거나 이 머신에서 시작하기 **바로 앞**에 콘솔에 알린다. 콘솔은 그때 줄에서 기다리던 같은 시험을 이 실행에
        매고(`pcs.run_fix`), 매인 호출이 있으면 출력 사본을 남긴다. 줄로 돌아갔다 다시 불린 시도에 매인 호출이 있으면 코드를 다시 읽는다 — 앞서 뜬
        스냅숏을 보내면 그 뒤에 온 호출이 제 코드가 빠진 결과를 받는다. 없으면 앞서 뜬 것을 그대로 보낸다.
        알림의 답을 못 받으면 이 실행은 끝까지 사본을 안 남긴다 — 늦게 처리된 알림이 스냅숏 뒤에 온 호출을 맬 수 있고, 사본이 없으면 그 호출은
        제 차례로 돈다."""
        if not self.same or self.lid is None:
            return
        try:
            riders = self.api("run-fix", {"id": str(self.lid)}).get("riders")
        except Exception:                 # `ledger` 와 같다 — 어떤 실패도 실행을 막지 않는다
            self.same = ""
            return
        if riders:
            self.snap = None
            self.packs.clear()
            self.copy = _Copy(copy_path(self.lid))

    def drop_copy(self):
        """결과가 못 된 시도의 사본을 버린다."""
        with self.out_lock:
            copy, self.copy = self.copy, None
            if copy is not None:
                copy.drop()

    def relay(self, data):
        """이 머신에서 도는 명령의 출력 한 토막(`local` 의 `sink`). None 은 끝을 다 못 받았다는 뜻이다 — 잘린 출력은 넘기지 않는다."""
        if data is None:
            self.drop_copy()
        else:
            self.write(data)

    def line_leave(self):
        """기다리는 사이 줄이 꺼졌다 — 옛 고르기로 넘어간다. 줄에 남으면 옛 방식 실행이 `heavy.lock` 을 이어 쥐어 끝내 못 돈다.
        줄에서 기다린 시간은 마감 셈에서 빼 둔 채 옛 고리의 기다림(`batch_wait`)은 처음부터 센다. 줄에서만 되는 실행은 여기서 끝난다."""
        if self.needs_line:
            return self.line_refuse()
        self.say("PC-RUN 한 줄이 꺼졌다 — 줄에서 나와 다시 고른다")
        self.line = self.line_back = False
        self.same = ""
        self.owed = {}
        self.t0 += self.waited
        self.waited = 0
        self.skip -= set(self.refused)            # 줄에서 잠깐 뺀 PC — 옛 고리는 배치가 기다릴 때 말고는 되돌리지 않는다
        self.refused.clear()
        self.refresh()
        return self.loop()

    def line_refuse(self, why=""):
        """줄에서만 되는 실행(`needs_line`)인데 줄이 꺼졌다 — 옛 고르기로 넘기지 않는다. 옛 길은 부른 쪽이 안다."""
        self.finish("failed")
        self.say(infra_line(LINE_OFF + (f"(콘솔에 못 닿음 — {why})" if why else "")))
        return INFRA_RC

    def line_say(self, key, text):
        """기다리는 까닭(`key`)이 바뀔 때만 한 줄."""
        if key != self.line_told:
            self.line_told = key
            self.say(text)

    @property
    def line_tower(self):
        """타워에서도 도나 — 세션은 종류 선언이 `tower = false` 여도 된다(부른 자리가 이 머신이다). 커밋을 정해 부른 실행은 그 커밋을
        여기서 돌 명령(`here_cmd`)이 있을 때만이고, 그때는 선언의 `tower` 를 안 본다 — 그 칸은 작업본을 도는 `cmd` 의 것이다."""
        if self.by_commit or self.o.only_here:
            return bool(self.spec["here_cmd"])
        return self.spec["tower"] or self.o.priority == "session"

    def line_ask(self):
        """차례를 묻는다 → `run-turn` 의 답. 행이 없거나 사라졌으면 새로 연다. 못 닿으면 `ApiDown`."""
        if self.lid is None:
            self.line_open()
        else:
            self.refresh()
        try:
            turn = self.line_turn()
        except ApiDown as exc:
            # 동작을 모르는 콘솔(옛 판으로 되돌아감)의 404 는 행이 사라진 것이 아니다 — 물을 때마다 새 행을 열게 된다
            if not str(exc).startswith("HTTP 404") or "모르는 동작" in str(exc):
                raise
            self.lid, self.line_back = None, False
            self.line_open()
            turn = self.line_turn()
        if isinstance(turn, dict) and turn.get("off"):
            raise _LineOff()
        if not isinstance(turn, dict) or not isinstance(turn.get("pc"), str) or not (turn["pc"] or turn.get("why") or turn.get("rides")):
            raise ApiDown("콘솔 답의 꼴이 맞지 않는다")
        return turn

    def line_open(self):
        """등록부를 읽고 원장 행을 연다. 못 닿으면 `ApiDown`, 등록 안 된 저장소면 `_NoLine`."""
        self.read_board()
        if not self.repo:
            raise _NoLine("등록 안 된 저장소다")
        try:
            self.open_row()
        except (KeyError, TypeError, ValueError) as exc:
            raise ApiDown(f"콘솔 답의 꼴이 맞지 않는다({type(exc).__name__})") from None
        if not self.remote_off:
            self.block_remote()

    def line_turn(self):
        """줄로 되돌릴 행이면 먼저 되돌리고 `run-turn` 한 번. 되돌리지 못한 채 물으면 콘솔은 그 행이 아직 그 PC 에 있는 것으로 안다."""
        if self.line_back:
            self.api("run-update", {"id": str(self.lid), "state": "queued", "pc": ""})
            self.line_back, self.owed = False, {}
        for name, (at, _ran) in list(self.refused.items()):          # 잠깐 못 받는 PC(메모리·자리·안 닿음)는 잠깐만 뺀다
            if self.clock() - at >= TIGHT_RETRY_S:
                del self.refused[name]
                self.skip.discard(name)
        far = [p for p in self.board if p.get("ssh") != "local"]
        flags = line_flags(self.spec, self.board, self.repo, self.site, tower=self.line_tower, blocked=self.remote_off)
        opened = set(heavyline.open_pcs(self.board))
        skip, remote = self.skip | set(flags["skip"]), flags["remote"]
        self.line_far = remote and any(p["name"] in opened - skip and not self.running_on(p["name"]) for p in far)
        if self.o.pick:                   # 집은 PC 를 쓸 수 있으면 그것만 기다리고, 못 쓰면 옛 고르기처럼 말하고 차례에 맡긴다
            names = {p["name"] for p in self.board}
            usable = opened - skip - ({p["name"] for p in far} if not remote else set())
            if not self.line_tower:
                usable -= names - {p["name"] for p in far}
            if self.o.pick in usable:
                skip |= names - {self.o.pick}
            elif not self.pick_told:
                self.pick_told = True
                self.say(f"PC-RUN 집은 PC {self.o.pick} — 지금 못 쓴다 — 줄의 차례가 PC 를 정한다")
        turn = self.api("run-turn", {"id": str(self.lid), "tower": str(int(self.line_tower)), "remote": str(int(remote)),
                                     "skip": ",".join(sorted(skip)), **({"unread": str(self.unread)} if self.unread else {})})
        self.unread = 0
        return turn

    def line_run(self, name, since):
        """불린 PC 에서 돈다 → 끝난 rc, 줄로 돌아가야 하면 None. `since` 는 차례를 물은 때다(부름의 한도를 여기서부터 센다)."""
        if name and not any(p["name"] == name for p in self.board):
            self.refresh()                    # 방금 등록된 PC 다
        pc = next((p for p in self.board if p["name"] == name), None) if name else {"name": "", "ssh": "local"}
        shown = name or "타워"
        if pc is None:
            self.back_why = f"{name} 등록에서 빠졌다"
            self.sleep(POLL_S)
            self.waited += POLL_S
            return None
        if pc.get("ssh") == "local":
            if self.by_commit and not self.spec["here_cmd"]:      # 줄에는 `tower=0` 으로 묻는다 — 여기 오는 것은 차례표뿐이다
                self.back_why = f"{'--ref' if self.o.ref else '--ref-late'} 는 PC 에만 보낸다 — {shown} 에서는 그 커밋을 돌 수 없다"
                return None
            t = self.clock()
            f = heavy_slot(wait_s=LINE_LOCK_S, clock=self.clock, sleep=self.sleep)
            if f is None:
                self.waited += self.clock() - t
                text = f"PC-RUN {shown} 에 줄 밖에서 시작한 시험이 돌고 있다 — 줄로 돌아간다"
                self.line_say(text, text)
                self.back_why = f"{shown} 에 줄 밖에서 시작한 시험이 돌고 있다"
                if self.line_far and self.o.pick != name:      # 빈 다른 PC 가 있으면 타워를 잠깐 뺀다 — 안 빼면 그 PC 를 두고 타워로만 불린다
                    self.skip.add(name)
                    self.refused[name] = (self.clock(), 0)
                return None
            return self.run_local(f, name, shown, low_prio=True, why="줄에서 차례를 받았다" if name else "차례 없이")
        with self.beating(lambda: self.line_keep(name, since)):
            if not self.remote_off:
                self.fix_source()
            rid = self.send(pc) if not self.remote_off and self.ensure_snapshot() else None
        if rid is None and self.remote_off:
            self.back_why = self.remote_off
        return None if rid is None else self.follow(pc, rid)

    def line_keep(self, name, since):
        """보낼 채비를 하는 동안의 소식 — 부른 한도가 다해 가면 `running` 으로 적어 부름을 지킨다. 안 그러면 소스를 싣는 사이 그 PC 가
        뒤의 것에 넘어간다. 처음부터 적지 않는 까닭은 PC 가 곧 거절할 수 있어서다(원장의 시작 시각이 그때로 남는다)."""
        if self.clock() - since >= heavyline.CALL_S - LINE_KEEP_S:
            self.ledger(pc=name, state="running")
        else:
            self.ledger()

    def line_blind(self, why):
        """차례를 받을 길이 없다 — 타워에서 돌 수 있으면 `heavy.lock` 만 마감까지 기다려 돌고, 아니면 69.
        기다리는 동안 소식을 보내지 않는다: 묻지 않는 행이 줄 앞에 살아 있으면 콘솔이 돌아온 뒤 남의 차례를 막는다."""
        if not self.line_tower:
            self.finish("failed")
            self.say(infra_line(why))
            return INFRA_RC
        self.say(f"PC-RUN {why} — 차례 없이 이 머신의 시험이 끝나기만 기다려 돈다")
        left = self.deadline_left()
        f = heavy_slot(wait_s=DEADLINE_DEFAULT_S if left is None else max(0, left), clock=self.clock, sleep=self.sleep)
        if f is None:
            raise _Deadline("이 머신에서 도는 시험이 마감 안에 안 끝났다")
        name = (self.tower_row() or {}).get("name") or ""
        return self.run_local(f, name, name or "타워", low_prio=True, why="차례 없이")

    # ── 로컬 ──

    def local_argv(self):
        """이 머신에서 돌 명령 — `cmd` 는 도는 자리의 작업본을 재므로, 커밋을 정해 부른 실행은 `here_cmd` 다."""
        return [*self.spec["here_cmd" if self.by_commit else "cmd"], *self.o.extra]

    def run_local(self, slot, pc, shown, *, low_prio, why, note=""):
        """자리(있으면)를 쥔 채 종류 명령을 이 머신에서 돈다 — 도는 동안 beat, 끝 상태는 beat 를 멈춘 뒤.
        `pc` 는 원장에 적을 등록 이름(모르면 빈 글), `shown` 은 줄에 쓸 이름. 명령은 작업본 뿌리에서 돈다(종류 명령은
        저장소 상대 경로다 — PC 에서도 워크트리 뿌리에서 돈다). `--out` 이 있으면 그 자리를 만들어 `WATCHDOG_PCRUN_OUT`
        으로 넘긴다 — 여기서 돌면 캡처가 그 자리에 바로 쓰인다. 커밋을 정해 부른 실행은 그 커밋을 `REF_ENV` 로 넘긴다."""
        try:
            self.fix_commit()
            self.fix_source()
        except BaseException:
            if slot is not None:
                slot.close()
            raise
        env = dict(self.env, WATCHDOG_PCRUN_INSIDE="1")
        for key in (TICKET_ENV, STEP_ENV, JOB_ENV, REF_ENV):       # 시험 안의 `pc-run` 이 남의 자리나 바깥 실행의 커밋을 쓰지 않게
            env.pop(key, None)
        if self.by_commit:
            env[REF_ENV] = self.snap["sha"]
        if self.o.out:
            os.makedirs(self.o.out, exist_ok=True)
            env["WATCHDOG_PCRUN_OUT"] = self.o.out
        self.attempt_start()
        self.say(f"PC-RUN {shown} 에서 돈다 — {why}")
        self.ledger(pc=pc, state="running", **({"note": note[:_NOTE_MAX]} if note else {}))
        start = self.clock()
        try:
            with self.beating():
                rc = self.local(self.local_argv(), self.top, env, low_prio=low_prio, **({"sink": self.relay} if self.copy else {}))
        finally:
            if slot is not None:
                slot.close()
        return self.ended(shown, rc, start)

    def tower_wait(self, slots, name):
        """타워 자리가 날 때까지(남은 마감까지) 기다렸다가 돈다 — 기다리는 동안도 beat."""
        if self.o.ref:
            return self.ref_here("타워 자리")
        left = self.deadline_left()
        if left is not None and left <= 0:
            raise _Deadline()
        if int(slots) <= 1:                       # 자리 1 = 머지 몫뿐 — 기다려도 안 난다
            raise _Deadline("타워에 배치 자리가 없다(자리 1 은 머지 몫)")
        wait_s = DEADLINE_DEFAULT_S if left is None else left
        self.say("PC-RUN 타워 자리를 기다린다")
        self.ledger(pc="", state="queued")        # PC 에서 비켜 온 행이 그 PC 에서 도는 것으로 남지 않게
        with self.beating():
            if gate_on():
                self.say("PC-RUN 타워에서 도는 머지 게이트 전체 시험이 끝나기를 기다린다")
                t = self.clock()
                while gate_on() and self.clock() - t < min(GATE_WAIT_S, wait_s - RUN_SHARE_S):
                    self.sleep(POLL_S)
                wait_s = max(0, wait_s - (self.clock() - t))
            f = tower_slot(self.o.priority, slots, wait_s=wait_s, clock=self.clock, sleep=self.sleep)
        if f is None:
            raise _Deadline(f"타워 자리를 {int(wait_s)}초 안에 못 잡았다")
        return self.run_local(f, name, name or "타워", low_prio=True, why="타워 자리")

    def here_slot(self):
        """「여기서」 도는 동안 쥘 잠금을 기다려 돌려준다(`close()` 로 풀림) — `heavy.lock` 을 함께 쥐고, 종류 선언에 `here_lock`
        이 있으면 `here-<이름>.lock` 도 혼자 쥔다. 둘 가운데 하나만 잡히면 놓고 다시 본다. 기다리는 동안도 beat — 까닭마다
        한 줄, 마감을 넘기면 `_Deadline`. `heavy.lock` 파일을 못 열면 그것 없이 돈다(전부터 잠금 없이 돌던 길이다)."""
        name = self.spec["here_lock"]
        heavy = None
        with contextlib.suppress(OSError):
            os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
            heavy = open(slot_path("heavy"), "a+")
        mine = None
        try:
            if name:
                os.makedirs(config.PCRUN_SLOT_DIR, exist_ok=True)
                mine = open(slot_path(f"here-{name}"), "a+")
            waits = [w for w in ((heavy, fcntl.LOCK_SH, "PC-RUN 줄에서 차례를 받은 실행이 끝나기를 기다린다",
                                  "줄에서 차례를 받은 실행이 마감 안에 안 끝났다"),
                                 (mine, fcntl.LOCK_EX, f"PC-RUN 여기서 도는 자리를 기다린다 — {name}",
                                  f"여기서 도는 자리({name})를 마감 안에 못 잡았다")) if w[0] is not None]

            def take():
                """모두 쥐면 None, 하나라도 남이 쥐면 다 놓고 그 칸."""
                for i, w in enumerate(waits):
                    try:
                        fcntl.flock(w[0], w[1] | fcntl.LOCK_NB)
                    except OSError:
                        for f, *_rest in waits[:i]:
                            fcntl.flock(f, fcntl.LOCK_UN)
                        return w
                return None

            busy = take()
            if busy is not None:
                told = set()
                with self.beating():
                    while busy is not None:
                        _f, _mode, said, late = busy
                        if said not in told:
                            told.add(said)
                            self.say(said)
                        left = self.deadline_left()
                        if left is not None and left <= 0:
                            raise _Deadline(late)
                        self.sleep(1)
                        busy = take()
            return _Held(heavy, mine)
        except BaseException:
            _Held(heavy, mine).close()
            raise

    def here(self, why):
        """「여기서 돈다」 — 부른 자리에서 우선순위 그대로. `here_slot` 의 잠금을 쥐고 돈다."""
        if self.o.ref:
            return self.ref_here("부른 자리")
        slot = self.here_slot()
        self.say(f"PC-RUN 여기서 돈다 — {why}")
        return self.run_local(slot, "", "여기", low_prio=False, why="부른 자리", note=f"여기서 돈다 — {why}")

    def ended(self, name, rc, start):
        text = f"PC-RUN 끝 — {name} rc={rc} {(self.clock() - start) / 60:.1f}분"
        if self.copy is not None:         # 매인 호출은 원장의 `done` 을 보고 사본을 읽는다 — 끝 줄까지 다 쓴 뒤에 알린다
            self.say(text)
            self.copy.publish()
            self.copy = None
            self.finish("done", rc)
        else:
            self.finish("done", rc)
            self.say(text)
        if self.o.priority == "merge" and rc not in (0, 1, 2):
            self.say(infra_line(f"{name} 의 종류 명령이 rc={rc} 로 끝났다"))
            return INFRA_RC
        return rc

    # ── 원격 ──

    def drop(self, name, why):
        self.skip.add(name)
        self.back_why = f"{name} {why}"
        if self.line and why == "닿지 않음":           # 줄에서는 잠깐만 뺀다 — 정말 꺼진 PC 는 등록부가 안 받는다고 말한다
            self.refused[name] = (self.clock(), 0)
        if f"{name} {why}" not in self.notes:         # 비켜 주기를 기다리며 같은 거절을 여러 번 받는다
            self.note(f"{name} {why}")

    def pack(self, name):
        if name not in self.packs:
            path = os.path.expanduser((self.site("pcrun.sync", {}) or {})[name])
            try:
                self.packs[name] = pcsnap.pack(path, name)
            except (ValueError, OSError) as exc:
                self.packs[name] = exc
        return self.packs[name]

    def sync_to(self, pc):
        """종류의 `sync` 묶음을 그 PC 에 맞춘다 → 됐나. 안 되면 그 PC 만 버린다."""
        for name in self.spec["sync"]:
            got = self.pack(name)
            if isinstance(got, Exception):
                self.drop(pc["name"], f"sync {name} 묶기 실패 — {got}")
                return False
            data, digest = got
            has = self.ssh(pc["ssh"], ["sync-has", self.repo, name, digest])
            if has.kind != "ok":
                self.drop(pc["name"], "닿지 않음" if has.kind in ("resolve", "conn", "timeout") else has.kind)
                return False
            if has.data.get("same"):
                continue
            rc, _out, err = self.ssh(pc["ssh"], ["sync-put", self.repo, name, digest], input=data, raw=True)
            if rc != 0:
                self.drop(pc["name"], f"sync-put {name} 실패 — {(err or '').strip()[-120:] or f'rc {rc}'}")
                return False
        return True

    def seeded(self, pc):
        """그 PC 의 받는 저장소에 이 머신에도 있는 커밋을 가리키는 ref(씨앗·실행 ref)가 있나 → 보내도 되나. 없으면 그 PC 를
        버린다 — 씨앗이 없거나 이 머신에 없는 커밋만 가리키면 push 가 저장소 전체를 보내다 시한을 넘긴다. 판정은
        `bin/pc check` 와 같은 `pcs.seed_verdict` 다. 낡은 PC 쪽 프로그램이 `seed-has` 를 모르면(`bad-request` 거절)
        묻지 못한 것이라 예전처럼 push 해 본다. 그 밖의 거절은 그 까닭으로 버린다."""
        name = pc["name"]
        has = self.ssh(pc["ssh"], ["seed-has", self.repo])
        data = has.data if isinstance(has.data, dict) else {}
        if has.kind == "agent" and data.get("code") == "bad-request":
            return True
        if has.kind != "ok":
            if has.kind == "agent":
                why = f"씨앗을 못 물었다 — {data.get('code') or 'agent'} {data.get('reason') or has.err or ''}".strip()
            else:
                why = "닿지 않음" if has.kind in ("resolve", "conn", "timeout") else has.kind
            self.drop(name, why)
            return False
        shas = pcs.seed_shas(data)
        verdict = pcs.seed_verdict(data, pcsnap.local_commits(self.top, shas) if shas else set())
        if verdict in ("seeded", "unknown"):          # 못 대조했으면 예전처럼 push 해 본다
            return True
        why = f"{'씨앗 없음' if verdict == 'none' else pcs.SEED_FOREIGN} — {config.CLI_BIN}/pc seed {name}"
        self.say(f"PC-RUN {name} {why}")
        self.drop(name, why)
        return False

    def send(self, pc):
        """한 PC 에 맞추고(`sync`·씨앗·스냅숏) submit 까지 → PC 의 실행 id, 그 PC 를 버렸으면 None."""
        name, target = pc["name"], pc["ssh"]
        env, missing = resolve_env(self.spec["env"], self.site("pcrun.env", {}), name)
        if missing:
            why = f"안 보낸다 — {env_gap(name, missing)}"
            self.say(f"PC-RUN {name} 에는 {why}")
            self.drop(name, why)
            return None
        if not self.sync_to(pc) or not self.seeded(pc):
            return None
        self.fix_commit()
        rid = _new_rid()
        ok, why = pcsnap.push(self.top, target, self.repo, rid, self.snap["sha"], head=self.snap.get("head"),
                              key=config.PC_SSH_KEY, ssh_bin=config.PC_SSH_BIN)
        if not ok:
            self.say(f"PC-RUN {name} push 실패 — {why}")
            self.drop(name, why or "push 실패")
            return None
        if why:                                   # 실행 ref 는 갔고 씨앗만 못 바꿨다 — 실행은 그대로 간다
            self.say(f"PC-RUN 경고 — {name} {why}")
        left = self.deadline_left()
        if left is not None and left < DEADLINE_MIN_S:
            raise _Deadline()
        req = {"proto": 1, "id": rid, "repo": self.repo, "kind": self.o.kind, "priority": self.o.priority,
               "sha": self.snap["sha"], "tree": self.snap["tree"], "cmd": list(self.spec["cmd"]), "pc_name": name,
               "args": list(self.o.extra), "env": env, "mem_mb": self.spec["mem_mb"],
               "slots": int(pc.get("slots") or 1), "needs": list(self.spec["needs"]), "sync": list(self.spec["sync"]),
               "cond": {"power": bool(pc.get("only_on_power")), "net": pc.get("only_on_net") or ""},
               "label": self.o.label[:_LABEL_MAX],
               "deadline_s": DEADLINE_DEFAULT_S if left is None else min(int(left), DEADLINE_MAX_S)}
        if self.line:                    # PC 를 통째로 쓴다 — PC 쪽 프로그램이 도는 것이 있으면 거절한다
            req.update(line=True, slots=1)
        reply = self.ssh(target, ["submit", _b64(req)])
        if reply.kind != "ok":
            if reply.kind == "timeout":          # 받았는지 모른다 — 떠 있으면 내린다
                self.cancel(target, rid)
            if reply.kind == "agent" and isinstance(reply.data, dict) and reply.data.get("code"):
                code, text = reply.data["code"], reply.data.get("reason") or ""
            elif reply.kind in ("resolve", "conn", "timeout"):
                code, text = "닿지 않음", reply.err
            else:
                code, text = reply.kind, reply.err
            self.say(f"PC-RUN {name} 거절 — {code}" + (f"({text.strip()[-120:]})" if text and text.strip() else ""))
            self.drop(name, f"needs({' '.join(text.split())[:80]})" if code == "needs" and text else code)      # 원장이 무엇이 없었는지 든다(`pcgoes`)
            if code == "memory":
                self.tight.add(name)
            if code in ("memory", "busy"):
                self.refused[name] = (self.clock(), self.running_on(name))
            return None
        return rid

    def remote(self, pc):
        """한 PC 에 보내고 끝까지 기다린다 → 끝난 rc, 그 PC 를 버렸으면 None."""
        rid = self.send(pc)
        return None if rid is None else self.follow(pc, rid)

    def follow(self, pc, rid):
        """PC 가 받은 실행을 원장에 적고 끝까지 기다린다 → 끝난 rc, 그 PC 를 버렸으면 None."""
        name, target = pc["name"], pc["ssh"]
        self.ledger(pc=name, run_id=rid, state="running")
        self.attempt_start()
        self.say(f"PC-RUN {name} 에서 돈다 — {rid}")
        self.active = (target, rid)
        got = self.wait_remote(pc, rid)
        self.active = None              # 정상으로 돌아올 때만 비운다 — 끊김이면 `abort` 가 이 실행에 cancel 을 보낸다
        return got

    def cancel(self, target, rid):
        try:
            self.ssh(target, ["cancel", rid])
        except Exception:                 # 한 번만 보낸다 — 못 보내도 PC 쪽 RuntimeMaxSec 가 끝낸다
            pass

    def drain(self, target, rid, offset):
        rc, data, _err = self.ssh(target, ["log", rid, str(offset)], raw=True)
        if rc != 0 or not data:
            return offset, rc == 0
        self.write(data)
        self.relayed = True
        return offset + len(data), True

    def final_drain(self, target, rid, offset):
        """끝난 뒤 출력 끝을 받는다 — 빠른 일의 출력을 잃지 않게 한 번 더, ssh 가 실패하면 `DRAIN_GAP_S` 쉬고 다시
        (모두 `DRAIN_TRIES` 번) → 받았나. 빈 출력에 rc 0 이면 받은 것이다."""
        for i in range(DRAIN_TRIES):
            if i:
                self.sleep(DRAIN_GAP_S)
            offset, got = self.drain(target, rid, offset)
            if got:
                return True
        return False

    def fetch_results(self, target, rid):
        """끝난 원격 실행의 캡처 묶음을 받아 `--out` 에 푼다 → 받았나. ssh 가 rc 0 이 아니면 `DRAIN_GAP_S` 쉬고 다시(모두
        `DRAIN_TRIES` 번) — rc 0 이 아닌 답의 표준 출력은 풀지 않는다(거절·반쯤 쓴 묶음). 풀기 실패는 다시 받지 않는다."""
        why = ""
        for i in range(DRAIN_TRIES):
            if i:
                self.sleep(DRAIN_GAP_S)
            rc, data, err = self.ssh(target, ["results", rid], raw=True, timeout=RESULTS_TIMEOUT_S)
            if rc != 0:
                why = " ".join((err or "").split())[-120:] or f"rc {rc}"
                continue
            try:
                n = unpack_results(data, self.o.out)
            except (pcagent.Refusal, tarfile.TarError, EOFError, zlib.error, OSError) as exc:
                self.say(f"PC-RUN 경고 — 캡처를 못 풀었다({type(exc).__name__}: {exc})")
                return False
            self.say(f"PC-RUN 캡처 {n}개 — {self.o.out}")
            return True
        self.say(f"PC-RUN 경고 — 캡처를 못 받았다(results {DRAIN_TRIES}번 실패 — {why})")
        return False

    def wait_remote(self, pc, rid):
        name, target = pc["name"], pc["ssh"]
        start = last_ok = self.clock()
        next_board = start + BOARD_S
        offset = 0
        while True:
            left = self.deadline_left()
            if left is not None and left <= 0:
                self.cancel(target, rid)
                self.drain(target, rid, offset)
                self.note(f"{name} 마감")
                raise _Deadline()
            self.sleep(POLL_S if left is None else max(0, min(POLL_S, left)))
            reply = self.ssh(target, ["poll", rid])
            offset, _ = self.drain(target, rid, offset)
            if reply.kind == "ok":
                last_ok = self.clock()
                state = reply.data.get("state")
                if state == "done":
                    got = self.final_drain(target, rid, offset)
                    rc = reply.data.get("rc")
                    if not _is_rc(rc):
                        self.drop(name, "rc 없이 끝남")
                        return None
                    if not got:
                        self.say(f"PC-RUN 경고 — {name} 의 출력을 다 못 받았다(log {DRAIN_TRIES}번 실패)")
                        self.drop_copy()          # 매인 호출은 반쪽 출력을 받지 않고 제 차례로 돈다
                    fetched = self.fetch_results(target, rid) if self.spec["results"] else True
                    code = self.ended(name, rc, start)
                    if not fetched:
                        # 캡처 없이 rc 만 넘기면 부른 쪽이 빈 자리를 결과로 읽는다 — rc 는 원장과 끝 줄에 남는다
                        self.say(infra_line(f"{name} 의 캡처를 못 받았다 — rc={rc}"))
                        return INFRA_RC
                    if not got and self.o.priority == "merge" and code != INFRA_RC:
                        # 마크가 빠진 rc 를 넘기면 워커가 빨강으로 읽는다 — 끝 줄이 없을 뿐 판정할 출력이 아니다
                        self.say(infra_line(f"{name} 의 출력을 다 못 받았다"))
                        return INFRA_RC
                    return code
                if state != "running":
                    why = reply.data.get("end_reason")
                    self.say(f"PC-RUN {name} {state}" + (f" — {why}" if why else ""))
                    self.drop(name, f"{state}({why})" if why else str(state))
                    return None
            elif self.clock() - last_ok > CONN_RETRY_S:
                self.cancel(target, rid)
                self.say(f"PC-RUN {name} 닿지 않음 — {CONN_RETRY_S}초 넘게 poll 이 안 닿았다")
                self.drop(name, "닿지 않음")
                return None
            if self.clock() >= next_board:
                next_board = self.clock() + BOARD_S
                self.ledger()
                if self.refresh():
                    taken = self.taken_out(name)
                    if taken:
                        self.cancel(target, rid)
                        self.say(f"PC-RUN {name} 안 받는다({taken}) — 다른 PC 로")
                        self.skip.add(name)
                        self.note(f"{name} 안 받는다({taken}) — 다른 PC 로")
                        self.back_why = f"{name} 안 받는다({taken})"
                        return None
                    if not self.line and self.merge_waits(name):      # 줄에서는 머지가 PC 의 차례를 기다린다 — 도는 것을 안 멈춘다
                        self.cancel(target, rid)
                        import repo_state       # 함수 안 — 조사 도우미만 쓴다
                        who = repo_state.josa(name, "을", "를")
                        self.say(f"PC-RUN {who} 머지 게이트에 비켜 준다 — 처음부터 다시 돈다")
                        self.skip.add(name)
                        self.ledger(pc="", state="queued", note=f"{who} 머지 게이트에 비켜 줬다")
                        return None

    def merge_waits(self, name):
        """비켜 줄 때인가 — 타워에서도 도는 종류를 부른 쪽이 머지가 아니고, 메모리로 거절된 머지가 원장에서 이 PC 를 기다린다."""
        return self.tower_ok and self.o.priority != "merge" and any(
            r.get("caller") == "merge" and r.get("state") == "queued" and r.get("pc") == name for r in self.runs)

    def taken_out(self, name):
        """그 PC 가 사람·조건으로 빠졌으면 까닭 글, 아니면 빈 글. 등록부에서 사라져도 빠진 것이다."""
        row = next((p for p in self.board if p.get("name") == name), None)
        if row is None:
            return "등록에서 빠졌다"
        hit = [r for r in row.get("reasons") or [] if r.get("code") in TAKEN_OUT]
        return (hit[0].get("text") or hit[0]["code"]) if hit else ""

    # ── 끝 ──

    def deadline_hit(self, exc):
        self.finish("failed")
        self.say(infra_line(str(exc) or f"마감 {self.o.deadline}초에 닿았다"))
        return INFRA_RC

    def abort(self, exc):
        """끊김(SIGTERM 을 받은 `bin/pc-run`·Ctrl+C)이나 버그 — 도는 원격 실행에 cancel 한 번, 원장 끝 상태."""
        if self.active:
            self.cancel(*self.active)
        self.finish("cancelled" if isinstance(exc, (KeyboardInterrupt, SystemExit)) else "failed")


def run(opts, *, cwd, env, api, ssh, local, out, clock=time.monotonic, sleep=time.sleep, site=sitecfg.get):
    """무거운 실행 한 번 → 종료 코드(종류 명령의 rc, `INFRA_RC` 기반 실패, 2 사용법 — 머지면 사용법도 69).
    `out` 은 바이트 스트림(원격 출력은 받은 그대로, 지은 줄은 `plain`)."""
    one = _Run(opts, cwd=cwd, env=env, api=api, ssh=ssh, local=local, out=out, clock=clock, sleep=sleep, site=site)
    try:
        return one.go()
    except NoName as exc:
        one.say(infra_line(str(exc)))
        return INFRA_RC
