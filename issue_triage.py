"""이슈 분류기(이슈 #703 spec §8) — 미판정 이슈에 크기·담당·선행조건을 **제안**한다.

`issue_summary`(#552) 의 레일 위에 얹는다. 입력 조립(`snapshot`·
`summary_input`)·출력 파싱(`parse_output`)이 거기 다 있어서 여기서 새로
만드는 것은 프롬프트와 분류 파싱, 그리고 "제안을 어디에 쓰는가" 뿐이다.
**새 AI 호출 경로를 만들지 않는다.**

층은 셋이다.
- 순수: `candidates`·`parse_suggestion` — 입력만 보고 답한다. 그물이 여기를 잰다.
- 실행: `build_argv`·`_run`(호출) → `run_job`(스냅샷→호출→적용, 이슈 한 건) →
  `_run_all`(후보 순회, 자식 프로세스의 진입 루프) → `_spawn`/`run_batch`(카탈로그
  진입점).
- 적용: `apply` — 제안을 `owner_hint`·`issue_dep.proposed=1`·로그 한 줄로 앉힌다.

**제안이지 확정이 아니다.** owner 는 owner_hint 로, dep 은 proposed=1 로
들어간다. 「안 함」도 제안이다 — `owner_hint='drop'` 은 이슈 상세의
「Claude 제안」 카드를 세울 뿐, 이슈를 닫는 것은 사람 클릭뿐이다(이슈 #710). `apply` 는 후보 선별(`candidates`)의 조건(state='open' · owner='' ·
owner_hint='')을 다시 한번 본다 — AI 호출이 최대 180초라 그 틈에 사람이
먼저 담당을 정하거나 이슈를 닫을 수 있고, 그때 size 만 얹혀도 "AI 가 이
이슈에 뭘 했는지"를 사람이 반쪽만 보게 된다.

**issue.updated 를 건드리지 않는다** — 요약 작업과 같은 규약이다. 분류가
updated 를 밀면 이슈가 자기 자신 때문에 낡은 것으로 보인다. 예외는 근거를
남기는 `[분류 제안]`/`[분류 실패]` 로그뿐이고, `tracker.add_log` 는 updated
를 안 올린다.

**스레드가 아니라 `systemd-run --user --collect` 로 띄운 detached 자식
유닛을 쓴다 — 이 모듈에서 가장 중요한 결정이라 여기 적는다(컨트롤러
룰링, 2026-09-20).** `issue_summary._spawn` 은 데몬 스레드로 백그라운드
작업을 띄우는데, 그게 맞는 이유는 호출자가 콘솔(상주 프로세스,
`console.service`)이라 스레드가 프로세스 수명 내내 살기 때문이다 —
**그리고 `issue_summary` 를 부르는 것은 `console.py`(와 그 아래
`issues.py`)뿐, `batch.py` 는 이 모듈이 생기기 전엔 그 파일을
아예 안 불렀다**(전 저장소 grep 으로 확인). 브리프가 "issue_summary 의
스레드 방식을 그대로 따르라"고 한 것은, 애초에 `batch.py` 아래서 한 번도
돌아 본 적 없는 패턴을 그 자리에 처음 옮기라는 지시였던 셈이다.

이 모듈의 `run_batch` 는 `batch.RUNNERS` 를 통해 **두 갈래**에서 불린다 —
① `batch.py` 의 10분 tick(`run_due`) ② 콘솔의 「지금 실행」(`run_one`,
`_launch`). ①은 `systemd/batch.service.in` 실측으로 `Type=oneshot` 이다:
`run_due()` 가 돌아오면 그 tick 의 파이썬 프로세스가 곧 끝난다. 데몬
스레드는 부모(메인 스레드)가 끝나면 즉시 함께 죽는 것이 파이썬 표준
동작이라, 여기서 스레드를 쓰면 ssh 호출을 시작하기도 전에 스레드가
죽는다 — 테스트는 `_spawn` 을 스텁해서 전부 초록인데, 실서비스에서는
스케줄러가 도는 08:10 마다 아무 일도 안 하는 기능이 된다.

**1차로는 `merge_queue.spawn_worker`(setsid + `subprocess.Popen`)를 옮겼는데,
이것도 ①에서 안 통한다 — `systemctl --user show batch.service` 실측
(`KillMode=control-group`+`RemainAfterExit=no`)으로 확인했다.** `setsid` 는
**세션**(터미널 job-control 단위)을 옮길 뿐 **cgroup**(systemd 가 유닛
수명으로 추적하는 단위)은 안 옮긴다 — 별개의 커널 개념이다. `batch.py`
프로세스가 끝나면 systemd 는 그 유닛을 즉시 정지 절차에 넣고,
`KillMode=control-group` 은 유닛의 cgroup 에 남은 프로세스를 전부(=setsid
로 세션만 뗀 자식도 포함) `TimeoutStopSec`(30초) 안에 SIGTERM→SIGKILL 한다
— sonnet 호출 한 건(최대 180초)도 못 끝낼 시간이다. `merge_queue.
spawn_worker` 가 안전한 진짜 이유는 "setsid 라서"가 아니라 호출자
(`console.service`)가 평소엔 멈추지 않는 상주 유닛이라 그 cgroup 이 안
뜯기기 때문이다(콘솔이 재시작하면 그쪽도 같이 죽는다 — `merge-worker.
timer` 가 5분 안전망으로 도는 이유가 그것).

**최종: 옛 `nightly.kick`(당시 nightly.py:417 — 야간 트랙은 143 으로 옮겨 #742 에서
걷었다)이 쓰던 처방을 그대로 옮긴다** —
`systemd-run --user --unit=<이름> --collect` 로 호출자와 **별개의 유닛·
cgroup** 을 새로 판다. 이 유닛은 batch.py 가 죽어도 안 죽는다(부모-자식이
아니라 형제 관계). 이 처방을 고른 근거 셋: ① 이 저장소의 기존 선례를
그대로 쓴다(spec §11, 새 서브시스템을 안 만든다) ② 그 선례 자신의 문서가
정확히 이 실패 모양을 이미 겪었다고 적고 있다 — "setsid 로도 대개는
살지만 실측에서 레인 도중 흔적 없이 사라진 적이 있다"(당시 nightly.py:424)
③ `batch.service` 유닛 파일을 안 건드린다 — `KillMode=process` 로 바꾸는
대안은 이 서비스가 도는 **다른 모든 command 잡**(판정 당시 nightly·docs-stale·
ci-check)의 종료 시멘틱까지 바꿔 블라스트 반경이 이 모듈 하나로 안 끝난다.

**이미 도는 중이면 새로 안 띄운다** — `merge_worker.py` 의 「즉시 발사가
슬롯을 뺏겼을 때」와 같은 이유로, 콘솔의 「지금 실행」이 08:10 tick 과
겹치면 같은 유닛 이름으로 두 번 뜨려다 "unit already exists" 로 죽는다.
`_spawn` 이 `systemctl --user is-active`/`reset-failed` 로 이 경합을 지킨다.

`journalctl --user` 가 이 장비에서 권한으로 막혀 있어(옛 `nightly.kick` 문서와
같은 사정) 로그는 파일로 받는다(`LOG_PATH`, `~/.watchdog/issue-triage.log`)
— `--property=StandardOutput=append:…`/`StandardError=append:…` 로 유닛에
직접 건다. transient 유닛은 `batch.service` 의 자식이 아니라 형제라 환경을
안 물려받으므로, `WATCHDOG_TRACKER_DB` 를 `--setenv` 로 명시한다(지금은
안 줘도 기본값이 라이브 DB 와 같지만, 나중에 `batch.service` 쪽에 이
변수가 생기면 명시 안 한 자식만 조용히 낡은 기본값을 본다) —
`--working-directory` 는 `batch.service`·`console.service` 가 이미 쓰는 값
(배포 사본 자리)과 같게 맞춘다.

자식 프로세스는 이 파일 자신을 `python3 issue_triage.py --ids <id...>` 로
다시 실행한다(`merge_worker.py --drain` 과 같은 모양). transient 유닛도
`WATCHDOG_BATCH_JOB` env 를 안 심으므로(②(console.service) 갈래와 같은
사정), 로그 출처를 두 갈래에서 동일하게 `batch` 로 세우는 일은 env 유도에
기대지 않고 `run_job` 이 `tracker.set_src` 로 직접 한다(그 함수 문서 참고).

**컨트롤러가 직접 분류 품질을 볼 때 쓸 진입점**: `run_job(iid)` 가 배치·
발사 층을 모두 건너뛰고 스냅샷→호출→적용을 한 이슈에 대해 동기로 끝까지
돈다 — `WATCHDOG_TRACKER_DB=<사본 경로> python3 -c "import issue_triage;
issue_triage.run_job(<이슈번호>)"` 를 `tools/watchdog/` 에서 실행하면 된다
(`run=None` 기본값이 진짜 `_run` 이라 실제로 sonnet 을 부른다)."""
import fcntl
import functools
import json
import os
import re
import shlex
import subprocess
import sys

import claude_run
import defaults
import driver
import issue_summary
import pcpick
import tracker
import config
from config import CLAUDE_BIN
import wdhome

MAX_PER_RUN = 15          # 회당 상한 — 예산과 tick 시간이 정하는 값이다

SYSTEM_PROMPT = """너는 이슈 하나를 읽고 분류만 한다. 본문을 고치지 않는다.

JSON 하나만 출력해라. 설명을 붙이지 마라.

{"size": "S|M|L", "owner_hint": "claude|me|drop", "deps": [이슈번호…], "reason": "한 줄"}

- size: S=반나절 · M=하루 · L=이틀+
- owner_hint: 사람 판단·승인·외부 연락이 필요하면 "me", 코드·문서 작업이면 "claude",
  **이 일을 이제 안 해도 된다고 볼 근거가 본문에 있으면 "drop"**.
  drop 은 근거가 본문에 있을 때만이다 — 부모 이슈가 목적을 이미 흡수했다고
  적혀 있거나, 전제가 사라졌다고 적혀 있거나, 다른 이슈로 옮겼다고 적혀
  있는 경우다. **"별로 중요해 보이지 않는다" 는 근거가 아니다** — 값어치
  판단은 사람 몫이고, 너는 본문이 말하는 것만 읽는다. 애매하면 claude 나
  me 를 골라라.
- deps: 본문이 "#367 머지 뒤", "부모가 끝난 뒤" 처럼 **명시한** 선행 이슈 번호만.
  계보(부모 이슈)는 선행조건이 아니다 — 부모 번호를 자동으로 넣지 마라.
- reason: 왜 그렇게 봤는지 한 줄. 사람이 이 줄만 읽고 제안을 받아들일지 정한다.
"""


# ── 순수 층 ────────────────────────────────────────────────────────────

def candidates(conn, limit=MAX_PER_RUN):
    """분류할 이슈들. state='open' · owner='' · owner_hint='' · kind<>'idea'
    (`issue_task` 뷰가 kind 를 가린다).

    hold 를 빼는 조건이 SQL 에 따로 없는 이유는 `state='open'` 자체가 이미
    hold 를 뺴기 때문이다(hold 행은 open 이 아니다) — 후보가 "명시적으로
    hold 를 제외한다"는 것은 이 쿼리의 동작이지 이 SQL 안에 별도 절이
    있다는 뜻은 아니다. 실측 12건이 전부 owner='' 라 owner 조건만으로는
    안 걸러진다: hold 는 이미 사람 차례로 서 있는 상태라(triage_chip 규칙
    1 과 같은 논거) 분류해 봐야 판정 큐만 부푼다.

    오래된 것부터 — 적체를 줄이는 것이 목적이다.

    조정 이슈와 그 조각(부모가 태그 `조정` 을 단 이슈)은 후보가 아니다(이슈 #841 최종 리뷰 I-1) — 조각의 담당은
    분류가 아니라 조정자의 원장이 정하고, 조정 이슈는 조정자가 맡는다. 분류기가 조각에 `owner_hint` 와
    `[분류 제안]` 을 쓰면 사람이 정할 일이 아닌 이슈에 제안만 남는다. 거르는 일은 SQL 이 하므로 `LIMIT` 은 남은
    후보에서 센다."""
    # 보관 중인 것은 분류하지 않는다(이슈 #712). 여기가 이 판에서 가장 센
    # 누수였다: 가리지 않으면 분류기가 보관 건에 `owner_hint` 와 `[분류 제안]`
    # 로그를 계속 쓰고, 보관 건이 분류 제안을 단 채 쌓여, 기한부 보관이
    # 막으려는 누수가 이 한 자리로 샌다.
    arch, arch_day = tracker.archive_visible()
    tree, tree_args = tracker.without_coord_clause(coords=True)
    # 팀 이슈는 담당이 나인 것만(이슈 #2294 판 C 3.9) — 남의 담당·담당 없음은 어느 PC 도 분류하지 않는다. 같은 계정으로 붙은 PC 가
    # 여럿이면 팀 이슈를 자동으로 맡는 PC 만 분류한다(이슈 #20690).
    # 담당자에게 보낸 화면 보내기 요청도 사람이 손대기 전에는 모델에 안 넣는다(이슈 #20110 판단 47).
    mine = (" AND " + tracker.auto_clause(conn, "issue_task.id")
            + " AND NOT " + tracker.by_hand_clause(conn, "issue_task.id"))
    return conn.execute(
        "SELECT * FROM issue_task WHERE state='open' AND owner='' "
        "AND owner_hint='' AND is_req=0" + arch + tree + mine + " ORDER BY created ASC, id ASC LIMIT ?",
        (arch_day, *tree_args, int(limit))).fetchall()


def parse_suggestion(text):
    """모델 출력 → 제안 dict. 못 읽으면 None(그 이슈는 건너뛴다).

    허용 목록 밖 값은 통째로 버린다 — 반만 맞는 제안을 반만 적용하면
    사람이 화면에서 무엇이 제안이고 무엇이 잡음인지 못 가른다.

    `deps` 원소는 `isinstance(x, int) and not isinstance(x, bool)` 로 본다
    (issue_summary._as_int 와 같은 관용구) — 파이썬은 `bool` 이 `int` 의
    서브클래스라 `isinstance(True, int)` 가 참이다. 이 관용구가 없으면
    `"deps": [true]` 가 이슈 #1 을 가리키는 정수 1 로 둔갑해 통과한다."""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
    try:
        d = json.loads(raw)
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict):
        return None
    size = d.get("size") or ""
    hint = d.get("owner_hint") or ""
    deps = d.get("deps")
    if size not in tracker.SIZES:
        return None
    if hint not in ("",) + tracker.HINTS:
        # `OWNERS`(확정 owner 의 목록)가 아니라 `HINTS` 를 본다(이슈 #710) —
        # 제안에만 있는 'drop' 을 받아야 하고, 반대로 owner 쪽에 'drop' 이
        # 새면 안 된다. 빈 문자열은 종전처럼 통과시킨다(아래 `if
        # sug["owner_hint"]:` 가 그때 제안을 건너뛴다).
        return None
    if not isinstance(deps, list) or not all(
            isinstance(x, int) and not isinstance(x, bool) for x in deps):
        return None
    return {"size": size, "owner_hint": hint, "deps": deps,
            "reason": str(d.get("reason") or "")[:500]}


# ── 적용 층 ────────────────────────────────────────────────────────────

def apply(conn, iid, sug):
    """제안을 세 갈래로 쓴다(spec §8 표). 돌려주는 것은 로그 한 줄이다.

    **맨 위에서 candidates() 의 조건을 다시 본다.** 후보 선별과 이 호출
    사이엔 AI 호출 최대 180초의 틈이 있고, 그 틈에 사람이 담당을 정하거나
    이슈를 닫을 수 있다 — Task 6 이 고친 낡은 폼 문제와 같은 모양이다.
    `owner_hint`(아래 `set_owner_hint`)·`deps`(아래 `add_dep`)는 각자 자기
    조건을 다시 검증해 주지만, `size` 는 무조건 UPDATE 라 그 보호가 전혀
    없다 — 그래서 여기서 한 번, 통째로 본다. 조건이 깨졌으면 size 를
    포함해 아무것도 안 쓰고 버린다: size 만이라도 반영되면 사람이 "AI 가
    이 이슈에 뭘 했는지"를 반쪽만 보게 된다."""
    row = tracker.get(conn, iid)
    if row is None:
        return "버림 — 이슈가 사라졌다"
    if row["state"] != "open" or row["owner"] != "" or row["owner_hint"] != "":
        note = "[분류 제안] 버림 — 그새 후보 조건이 깨졌다(사람이 먼저 처리)"
        tracker.add_log(conn, iid, note)
        return note

    parts = []
    if sug["size"]:
        # size 는 직접 쓴다 — 틀려도 정렬이 조금 어긋날 뿐이다(브리프 원안
        # 그대로). update() 를 쓰면 updated 가 밀리므로 여기만 직접 UPDATE
        # 한다 — add_issue_tag 가 같은 이유로 같은 패턴을 쓴다.
        conn.execute("UPDATE issue SET size=? WHERE id=?", (sug["size"], iid))
        parts.append(f"크기 {sug['size']}")

    if sug["owner_hint"]:
        # 직접 UPDATE 가 아니라 tracker.set_owner_hint 를 쓴다(컨트롤러
        # 룰링 R11) — 이 함수를 읽어 보면 없는 이슈·done 이슈·이미
        # owner!='' 인 이슈를 거절하고 updated 를 안 건드린다. 위에서
        # 이미 owner==''·state=='open' 을 확인했으니 정상 경로에서 이
        # 거절은 안 뜨지만, 그 틈(이 함수의 두 쿼리 사이)에 다른 쓰기가
        # 끼어드는 경우까지 대비하는 두 번째 그물이다 — 거절 사유를
        # 버리면 "왜 제안이 안 붙었지" 를 사람이 못 캔다.
        reason = tracker.set_owner_hint(conn, iid, sug["owner_hint"])
        if reason is None:
            parts.append(f"담당 제안 {sug['owner_hint']}")
        else:
            parts.append(f"담당 제안 반려 — {reason}")

    for dep in sug["deps"]:
        # tracker.add_dep 은 성공 None · 거절은 사유 문자열이다(docstring
        # 의 계약 — set_parent 와 같다). 원안(`if ... is None: continue`)은
        # 이 계약을 반대로 읽어 **성공한 모든 dep 를 건너뛰는** 꼴이었다
        # (컨트롤러 룰링 R10) — 뒤집는다.
        #
        # `add_dep` 은 INSERT OR IGNORE 라 이미 있는 관계엔 손을 안 대고도
        # None 을 돌려준다 — 그래서 호출 **전에** 관계가 이미 있었는지 먼저
        # 본다. 없이 무조건 `proposed=1` 을 얹으면, 사람이 이미 proposed=0
        # (확정)으로 걸어 둔 선행을 AI 가 같은 dep_id 로 다시 제안하는
        # 순간 그 확정을 도로 미확정으로 되돌린다 — owner_hint 를 지키는
        # R11 과 같은 경계다.
        existed = conn.execute(
            "SELECT 1 FROM issue_dep WHERE issue_id=? AND dep_id=?",
            (iid, dep)).fetchone() is not None
        reason = tracker.add_dep(conn, iid, dep)
        if reason is not None:
            # 순환·자기참조·done·없는 이슈 — add_dep 이 거절한 사유를
            # 삼키지 않는다(R10): "왜 선행이 안 붙었지" 는 사람이 이슈
            # 화면에서 알고 싶어 하는 정보다.
            parts.append(f"선행 #{dep} 반려 — {reason}")
            continue
        if existed:
            # 관계엔 손 안 대지만(이탈 5 의 다운그레이드 방지), 그렇다고
            # 로그에서까지 사라지면 안 된다 — 이 dep 가 제안의 전부였다면
            # parts 가 비어 note 가 "없음"으로 접혀, 사람이 "분류기가 아무것도
            # 안 봤다"로 오독한다(리뷰 지적). 이미 있던 관계도 "봤다"는
            # 정보이지 "못 봤다"의 침묵이 아니다.
            parts.append(f"선행 #{dep} 이미 걸려 있음")
            continue
        conn.execute(
            "UPDATE issue_dep SET proposed=1 WHERE issue_id=? AND dep_id=?",
            (iid, dep))
        parts.append(f"선행 #{dep}")

    conn.commit()
    note = "[분류 제안] " + (" · ".join(parts) or "없음")
    if sug["reason"]:
        note += f" — {sug['reason']}"
    tracker.add_log(conn, iid, note)
    return note


# ── 실행 층 ────────────────────────────────────────────────────────────

def build_argv(model, effort=""):
    """분류 호출 argv — `issue_summary.build_argv` 와 같은 모양, `--system-prompt`
    값만 이 모듈의 SYSTEM_PROMPT 로 바뀐다.

    원격 명령을 **문자열 하나**로 만들고 `shlex.join` 으로 인용하는 이유,
    빈 문자열 인자(`--setting-sources ""`·`--tools ""`)를 지우면 안 되는
    이유(phone-say 워커 auto-sync 커밋 사고)는 `issue_summary.build_argv`
    문서를 그대로 따른다 — 같은 위험이라 중복 설명하지 않는다."""
    if model not in claude_run.SHORT_MODELS:
        raise ValueError(f"model 값이 아니다: {model!r}")
    args = ["-p", "--model", model, *claude_run.effort_args(effort), "--output-format", "json",
            "--no-session-persistence", "--setting-sources", "", "--tools", "",
            "--max-budget-usd", claude_run.short_budget(issue_summary.MAX_BUDGET_USD, model),
            "--system-prompt", SYSTEM_PROMPT]
    return claude_run.SSH + [f"{CLAUDE_BIN} {shlex.join(args)}"]


def _as_text(v):
    return v.decode("utf-8", "replace") if isinstance(v, bytes) else (v or "")


def _run(argv, stdin_text, limit=issue_summary.TIMEOUT_SEC):
    """실제 호출 — (rc, stdout, stderr). `limit` 은 시한(초)이다. `issue_summary._run` 과 같은 모양
    (테스트는 conftest 가 fail-closed 로 막는다 — `run_job(..., run=...)`
    을 넘겨라)."""
    p = subprocess.run(argv, input=stdin_text, capture_output=True,
                       encoding="utf-8", errors="replace",
                       timeout=limit)
    return p.returncode, p.stdout, p.stderr


# 이 이슈가 아니라 이 관제소의 사정으로 진 호출 — 다음 이슈를 불러도 똑같이 진다. 글은 실측 둘(12-10~24 의 54건·8건)과
# `transcript.LOGIN_PREFIX`·`LIMIT_RE` 의 같은 말이다.
_STOP_RE = re.compile(r"Failed to authenticate|Please run /login|You've hit your [\w ]*limit")
_STOP_RC = (126, 127, 255)      # claude 를 못 부름(실행 불가·없음)과 ssh 연결 실패


def _one_line(text):
    return text.split("\n", 1)[0][:200]


def stop_reason(rc, error):
    """회차를 멈출 실패면 까닭 한 줄, 이 이슈만의 실패면 `""`(이슈 #20690)."""
    return _one_line(error) if rc in _STOP_RC or _STOP_RE.search(error) else ""


def run_job(iid, run=None):
    """후보 하나 — 스냅샷 → 호출 → 제안 적용. 예외를 밖으로 내지 않는다
    (`_run_all` 이 최대 15건을 순회하는 도중 한 건의 죽음이 나머지를
    삼키면 안 된다 — `issue_summary.run_job` 의 '마지막 그물'과 같은 이유).

    스냅샷·입력 조립은 `issue_summary.snapshot`·`issue_summary.summary_input`
    을 그대로 재사용한다(새 AI 호출 경로를 만들지 않는다). 출력 봉투 파싱도
    `issue_summary.parse_output` 을 재사용하고, 그 결과의 `body`(모델이 낸
    `result` 문자열)만 이 모듈의 `parse_suggestion` 에 먹인다.

    **호출(ssh 왕복) 동안 DB 커넥션을 들고 있지 않는다** — 스냅샷을 뜨고
    닫은 뒤 호출하고, 결과를 쓸 때 새로 연다. 몇 분짜리 외부 호출
    동안 SQLite 커넥션을 쥐고 있으면 다른 쓰기가 busy_timeout 에 걸린다.

    **실패도 흔적을 남긴다**(#477 교훈 — run_job 의 마지막 그물이 실패를
    삼키면 안 된다는 issue_summary 자신의 문서와 같은 결론). 이 모듈엔
    issue_summary 같은 이력 표가 없으므로(브리프가 새로 만들지 말라고
    못박은 자리) `[분류 실패]` 로그 한 줄이 유일한 기록이다. `add_log` 는
    updated 를 안 올리므로 실패 기록도 이슈를 낡게 만들지 않는다.

    **새 세션이 Claude 로 가지 않는 관제소면 같은 글을 그 구동기에 준다**(`driver.short_route`·`issue_summary.short_call`,
    이슈 #20643). 구동기를 고르지 못한 것과 구동기가 `stop` 으로 말한 것은 아래 「이 관제소의 사정」이다.

    **로그인 끊김·계정 한도처럼 이 관제소의 사정으로 진 것은 이슈에 안 남긴다**(`stop_reason`, 이슈 #20690) — 팀 이슈면 그
    줄이 남이 못 고치는 오류로 모두에게 보인다. 그 까닭을 돌려주고, `_run_all` 이 회차를 멈추며 배치 이력에 한 줄로 남긴다.
    그 밖에는 `""` 를 돌려준다. 후보 조건이 그대로라 다음 회차가 같은 이슈를 다시 고른다.

    **`tracker.set_src("batch", ...)` 를 이 함수가 직접 심는다.** 환경변수
    유도(`WATCHDOG_BATCH_JOB`)는 `batch.service`(오늘 tick)가 심어 줘서
    되지만, 콘솔의 「지금 실행」 경로(`console.service`)는 그 환경변수를
    **안 심는다** — 그 갈래로 뜬 자식 프로세스는 `_src_now()` 가 `direct`
    로 떨어져 이 함수가 남기는 로그 줄마다 화면에 「⚠ 직접」 경고가 붙는다
    (설계가 피하려던 바로 그 거짓 양성). 어느 갈래로 떴든 이 함수가 남기는
    로그는 항상 배치 분류 결과이므로, 스레드 로컬에 직접 심어 두 경로를
    한 값으로 통일한다."""
    tracker.set_src("batch", "issue-triage")
    try:
        conn = tracker.connect()
        try:
            snap = issue_summary.snapshot(conn, iid)
            model = defaults.get_or_factory("triage.model", conn)
            effort = defaults.get_or_factory("triage.effort", conn)
            far = pcpick.short_pcs(conn)
        finally:
            conn.close()
        if snap is None:
            return ""  # 그새 이슈가 사라졌다 — 붙일 곳이 없으니 조용히 건너뛴다
        text, _basis = issue_summary.summary_input(snap)
        limit = claude_run.short_limit(issue_summary.TIMEOUT_SEC, effort)
        try:
            name, model, effort = driver.short_route(model, effort)
        except (driver.DriverError, driver.Refused) as e:
            return _one_line(str(e))
        if name == driver.CLAUDE:
            run = run or (functools.partial(_run, limit=limit) if far is None else issue_summary.far_run(far, "triage", model, effort, limit))
            try:
                rc, out, err = run(build_argv(model, effort), text)
            except subprocess.TimeoutExpired as e:
                # issue_summary.run_job 과 같은 실측: encoding= 을 줘도
                # TimeoutExpired.stderr 는 bytes 다.
                rc, out, err = None, "", _as_text(e.stderr)
            res = issue_summary.parse_output(rc, out, err, limit)
            why = stop_reason(rc, res["error"])
        else:
            res = issue_summary.short_call(name, SYSTEM_PROMPT, text, what="triage", model=model, effort=effort, limit=limit)
            why = _one_line(res["stop"])
        if res["state"] != "done" and why:
            return why

        conn = tracker.connect()
        try:
            if res["state"] != "done":
                tracker.add_log(conn, iid, f"[분류 실패] {res['error'][:300]}")
                return ""
            sug = parse_suggestion(res["body"])
            if sug is None:
                tracker.add_log(
                    conn, iid,
                    f"[분류 실패] 출력을 못 읽었다 — {res['body'][:200]!r}")
                return ""
            apply(conn, iid, sug)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 자식 프로세스의 마지막 그물
        try:
            conn = tracker.connect()
            try:
                tracker.add_log(
                    conn, iid,
                    (f"[분류 실패] 처리 중 죽었다 — "
                     f"{e.__class__.__name__}: {e}")[:300])
            finally:
                conn.close()
        except Exception:  # noqa: BLE001 — DB 도 못 쓰면 정말 손을 놓는다
            pass
    finally:
        tracker.clear_src()
    return ""


def _note_stop(why, done, left):
    """멈춘 회차를 배치 잡 「이슈 분류 제안」의 실패 한 줄로 남긴다 — 배치 화면의 「지금도 실패」와 브리핑이 이 행을 읽는다.
    못 남기면 로그 파일(stderr)에만 선다."""
    text = f"분류 멈춤 — {why} · {done}건 하고 {left}건 남김(다음 회차가 다시 고른다)"
    print(f"issue_triage: {text}", file=sys.stderr, flush=True)
    try:
        import batch  # 지연 import — batch 가 이 모듈을 싣는다. 배치 표는 batch 와 tracker 만 안다(`test_batch_eff_net`)
        batch.note_child_run("issue-triage", False, text)
    except Exception as e:  # noqa: BLE001 — 기록 실패가 자식을 트레이스백으로 죽이지 않게
        print(f"issue_triage: 멈춤을 이력에 못 남겼다 — {e!r}", file=sys.stderr, flush=True)


def _run_all(ids):
    """자식 프로세스의 진입 루프 — 후보를 순서대로(오래된 것부터) 돈다.

    병렬이 아니라 순차인 이유는 candidates() 의 15건 상한과 같다 — 원격이
    동시에 여러 sonnet 호출을 받으면 예산·자원이 한 번에 튄다.

    로그인·한도처럼 이 관제소의 사정으로 지면 거기서 멈춘다(`run_job` 의 반환, 이슈 #20690)."""
    ids = list(ids)
    for n, iid in enumerate(ids):
        why = run_job(iid)
        if why:
            _note_stop(why, n, len(ids) - n)
            return


UNIT = config.unit_name("watchdog-issue-triage")   # systemd --user 유닛 이름 — 이름 있는 벌은 접미(이슈 #20204)
LOG_PATH = wdhome.path("issue-triage.log")
# systemd 사용자 인스턴스가 없는 자리(이슈 #20097)의 「이미 도는 중」 판별 — 유닛 상태를 물을 매니저가 없어서
# 자식이 이 파일에 flock 을 쥐고 돈다. 띄우는 쪽은 잠금이 풀려 있는지만 본다.
LOCK_PATH = wdhome.path("issue-triage.lock")


def _is_active(unit):
    """`systemctl --user is-active <unit>` 의 마지막 줄이 'active' 인지 —
    옛 `nightly._ssh("systemctl --user is-active ...")`(#742 에서 걷었다)와 같은
    판정 방식이다
    (마지막 줄만 본다 — 경고 줄이 앞에 섞여도 안전)."""
    p = subprocess.run(["systemctl", "--user", "is-active", unit],
                       capture_output=True, text=True, timeout=30)
    return (p.stdout or "").strip().splitlines()[-1:] == ["active"]


def _spawn(ids):
    """detached 자식 **유닛** 하나 — 옛 `nightly.kick`(143 으로 옮겨 #742 에서
    걷었다)과 같은 처방(`systemd-run --user --collect`). 왜 스레드도 setsid+Popen 도
    아닌지는 모듈 머리말 참고 — 둘 다 `batch.service`(oneshot, `KillMode=
    control-group`)의 cgroup 정리에 함께 죽는다. `(ok, 사유)` 를 돌려준다
    (옛 `nightly.kick` 과 같은 계약).

    **먼저 이미 도는 중인지 본다** — `merge_worker.py` 의 「즉시 발사가
    슬롯을 뺏겼을 때」와 같은 이유로, 콘솔의 「지금 실행」이 08:10 tick 과
    겹치면 같은 유닛 이름으로 두 번 뜨려다 죽는다. `reset-failed` 를 먼저
    부르는 이유는 지난 회차가 실패로 끝나 남긴 잔재가 새 `--unit=` 등록을
    막을 수 있어서다(최선노력 — 실패해도 무시하고 진행한다).

    자식은 이 파일을 `--ids <id...>` 로 다시 실행한다(`merge_worker.py
    --drain` 과 같은 모양) — `sys.executable` 로 같은 인터프리터를 쓰고,
    `os.path.abspath(__file__)` 라 워크트리·배포본 어느 쪽에서 불려도
    자기 자신을 정확히 가리킨다.

    **transient 유닛은 `batch.service` 의 자식이 아니라 형제라 환경을 안
    물려받는다** — `WATCHDOG_TRACKER_DB` 를 `--setenv` 로 명시한다(지금은
    안 줘도 기본값이 라이브 DB 와 같지만, 나중에 `batch.service` 쪽에
    이 변수가 생기면 명시하지 않은 자식만 조용히 낡은 기본값을 본다).
    `--working-directory` 는 `batch.service`·`console.service` 가 이미 쓰는
    값(배포 사본 자리)과 같게 맞춘다. `journalctl --user` 가 이 장비에서
    권한으로 막혀 있어(옛 `nightly.kick` 문서와 같은 사정) 로그는 파일로
    받는다(`LOG_PATH`) — 안 받으면 실패해도 사후에 원인을 캘 곳이 없다.

    세 `subprocess.run` 호출 전부 `timeout=30` 을 준다(옛 `nightly._run` 의
    기본값과 같은 값) — 없으면 systemd 사용자 매니저가 멎었을 때 이 함수가
    영원히 막혀 `batch.py` 자신이 `TimeoutStartSec`(3분)에 걸릴 때까지 그
    tick 의 나머지 잡을 전부 물고 간다."""
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    if not claude_run.systemd_user_ok():
        return _spawn_detached(ids)
    subprocess.run(["systemctl", "--user", "reset-failed", UNIT],
                   capture_output=True, timeout=30)  # 실패해도 무시 — 최선노력
    if _is_active(UNIT):
        return False, f"이미 도는 중이다 — 유닛 {UNIT}(이번 기동은 건너뛴다)"
    workdir = os.path.dirname(os.path.abspath(__file__))
    db_path = os.environ.get("WATCHDOG_TRACKER_DB", tracker.DB_PATH)
    argv = [
        "systemd-run", "--user", f"--unit={UNIT}", "--collect",
        f"--property=StandardOutput=append:{LOG_PATH}",
        f"--property=StandardError=append:{LOG_PATH}",
        f"--setenv=WATCHDOG_TRACKER_DB={db_path}",
        *([f"--setenv=WATCHDOG_HOME={os.environ['WATCHDOG_HOME']}"] if os.environ.get("WATCHDOG_HOME") else []),
        # 어느 구동기로 부를지 자식이 고른다 — 플러그인 목록을 못 받으면 API 구동기를 못 찾아 멈춘다
        *[f"--setenv={k}={os.environ[k]}" for k in ("WATCHDOG_SITE", "WATCHDOG_PLUGIN_PATH", "WATCHDOG_PLUGINS") if k in os.environ],
        f"--working-directory={workdir}",
        "--",
        sys.executable, os.path.abspath(__file__),
        "--ids", *[str(int(i)) for i in ids],
    ]
    p = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    if p.returncode != 0:
        detail = (p.stderr or p.stdout or "").strip()[:150]
        return False, f"유닛 기동 실패(rc={p.returncode}): {detail}"
    return True, f"유닛 {UNIT} 기동"


def _try_lock():
    """`LOCK_PATH` 의 배타 잠금을 기다리지 않고 잡는다 → 열린 파일(쥔 동안 연 채로 둔다) 또는 None(남이 쥐었다)."""
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    f = open(LOCK_PATH, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _spawn_detached(ids):
    """systemd 사용자 인스턴스가 없는 자리의 `_spawn`(이슈 #20097) — 머지 일꾼과 같은 판별
    (`claude_run.systemd_user_ok()`)과 같은 길(`merge_queue._spawn_detached`)로 떼어 띄운다.

    그 자리의 부모는 콘솔 스레드가 돌린 `batch.py`(`timerless`)나 콘솔 자신이고, 자식을 거둘 cgroup 이 없어서
    `start_new_session` 으로 세션만 떼면 부모가 끝나도 산다(모듈 머리말의 cgroup 사정은 systemd 자리의 것이다).
    「이미 도는 중」은 유닛 상태 대신 자식이 쥐는 `LOCK_PATH` 잠금으로 잰다. 출력은 같은 `LOG_PATH`.
    환경은 부모 것을 통째로 물려받으니 `WATCHDOG_TRACKER_DB` 도 그대로 간다."""
    import merge_queue  # 지연 import — merge_queue 가 batch 를 거쳐 이 모듈에 닿는다
    held = _try_lock()
    if held is None:
        return False, f"이미 도는 중이다 — 잠금 {LOCK_PATH}(이번 기동은 건너뛴다)"
    held.close()        # 살펴보기만 했다 — 자식이 다시 쥔다
    workdir = os.path.dirname(os.path.abspath(__file__))
    argv = [sys.executable, os.path.abspath(__file__), "--ids", *[str(int(i)) for i in ids]]
    if not merge_queue._spawn_detached(workdir, argv, log_path=LOG_PATH, who="issue_triage._spawn"):
        return False, "떼어 띄우기 실패(systemd 사용자 인스턴스 없음) — 사유는 콘솔 stderr"
    return True, "떼어 띄움(systemd 사용자 인스턴스 없음)"


def run_batch():
    """카탈로그 진입점(`batch.RUNNERS["issue_triage"]`, 08:10 평일) — 후보를
    걷어 자식 유닛에 넘기고 즉시 반환한다.

    **짧게 끝나야 한다** — tick 은 10분 timer 라 오래 물면 뒤 잡이 밀린다.
    여기서 하는 일은 후보 조회(색인 걸린 SELECT 하나) + `systemctl`/
    `systemd-run` 호출 몇 개(전부 유닛 등록·기동만, `--wait` 없이 즉시
    반환)뿐 — ssh 호출은 전혀 안 한다."""
    conn = tracker.connect()
    try:
        rows = candidates(conn)
    finally:
        conn.close()
    ids = [r["id"] for r in rows]
    if not ids:
        return True, "분류 0건 시작"
    try:
        ok, detail = _spawn(ids)
    except Exception as e:  # noqa: BLE001 — 자원 고갈 등 유닛 기동 실패
        return False, f"작업 유닛을 못 띄웠다: {e}"
    if not ok:
        return False, detail
    return True, f"분류 {len(ids)}건 시작"


def _main():
    """`python3 issue_triage.py --ids <id...>` — `_spawn` 이 띄우는 자식의
    진입점. argv 파싱만 하고 실제 루프는 `_run_all` 에 맡긴다(테스트가
    argv 파싱과 처리 루프를 따로 재도록)."""
    if len(sys.argv) >= 3 and sys.argv[1] == "--ids":
        held = _try_lock()      # 두 길 모두 쥔다 — systemd 없는 자리의 「이미 도는 중」 판별이 이것이다(#20097)
        if held is None:
            print("issue_triage: 이미 도는 회차가 있다 — 끝낸다", file=sys.stderr)
            return
        try:
            _run_all(int(x) for x in sys.argv[2:])
        finally:
            held.close()


if __name__ == "__main__":
    _main()
